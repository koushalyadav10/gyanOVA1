"""
High-Performance Telegram Vault Cloner.
Bypasses channel forward restrictions ('noforwards' / protected content)
by stream-downloading and uploading directly to the user's private channel.
Tracks cloned items in SQLite 'vault_cloned_items' so it can resume anytime without duplicates.
Takes 0 MB of permanent laptop disk space (temp buffers are wiped immediately).
"""

import os
import sys
import time
import io
import re
import asyncio
import sqlite3
import datetime
import threading
from pathlib import Path
from typing import Optional, Dict, Any, Callable, List

from telethon import TelegramClient, functions
from telethon.tl.functions.channels import CreateChannelRequest
from telethon.tl.functions.messages import CreateForumTopicRequest
from telethon.tl.types import (
    ChatInviteAlready,
    ChatInvite,
    DocumentAttributeVideo,
    DocumentAttributeFilename,
    MessageActionTopicCreate,
)
from telethon.errors import (
    FloodWaitError,
    UserAlreadyParticipantError,
    ChatForwardsRestrictedError,
    MessageNotModifiedError,
)

from config.settings import settings, DATA_DIR
from utils.logger import setup_logger

logger = setup_logger("vault_cloner")

SOURCE_CHANNEL_ID = -1004454195218
SELECTION_3_CHANNEL_ID = -1004447308942
SELECTION_3_MIRROR_DEST = -1005994968690
DEFAULT_PRIVATE_VAULT_ID = -1004307229976
DEFAULT_PRIVATE_VAULT_INVITE = "https://t.me/+ykQtAaUbaeI2MjU9"
VAULT_TEMP_DIR = DATA_DIR / "vault_temp"
VAULT_TEMP_DIR.mkdir(parents=True, exist_ok=True)


class VaultCloner:
    def __init__(self, db_path: Optional[Path] = None):
        self.db_path = db_path or (DATA_DIR / "courses.db")
        self._ensure_table()
        self.stop_requested = False
        self.is_running = False
        self.state: Dict[str, Any] = {
            "is_running": False,
            "status": "idle",
            "completed": 0,
            "total": 0,
            "percentage": 0.0,
            "current_file": "",
            "channel_title": "",
            "error": None,
            "started_at": None,
            "speed_info": ""
        }

    def _ensure_table(self):
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.execute("""
                CREATE TABLE IF NOT EXISTS vault_cloned_items (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_channel_id INTEGER NOT NULL,
                    source_message_id INTEGER NOT NULL,
                    dest_channel_id INTEGER NOT NULL,
                    dest_message_id INTEGER NOT NULL,
                    file_name TEXT,
                    media_type TEXT,
                    file_size INTEGER,
                    cloned_at TEXT,
                    UNIQUE(source_channel_id, source_message_id, dest_channel_id)
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS vault_config (
                    key TEXT PRIMARY KEY,
                    value TEXT
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS vault_topics (
                    vault_id INTEGER NOT NULL,
                    subject TEXT NOT NULL,
                    topic_id INTEGER NOT NULL,
                    topic_title TEXT,
                    directory_msg_id INTEGER,
                    PRIMARY KEY (vault_id, subject)
                );
            """)
            conn.execute("""
                CREATE TABLE IF NOT EXISTS vault_chapter_indexes (
                    vault_id INTEGER NOT NULL,
                    subject TEXT NOT NULL,
                    chapter TEXT NOT NULL,
                    part_index INTEGER NOT NULL DEFAULT 1,
                    msg_id INTEGER NOT NULL,
                    PRIMARY KEY (vault_id, subject, chapter, part_index)
                );
            """)
            conn.commit()

    def get_config(self, key: str, default: Optional[str] = None) -> Optional[str]:
        with sqlite3.connect(str(self.db_path)) as conn:
            row = conn.execute("SELECT value FROM vault_config WHERE key = ?", (key,)).fetchone()
            return row[0] if row else default

    def set_config(self, key: str, value: str):
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.execute(
                "INSERT INTO vault_config (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value))
            )
            conn.commit()

    def get_active_vault_id(self) -> int:
        val = self.get_config("structured_vault_id")
        if val:
            try:
                return int(val)
            except ValueError:
                pass
        return DEFAULT_PRIVATE_VAULT_ID

    def get_active_vault_title(self) -> str:
        return self.get_config("structured_vault_title") or "Sweet Suman 1.0"

    @staticmethod
    def _extract_lec_num_and_stem(filename: str, seq_idx: int) -> tuple:
        """Extracts (lecture_number, normalized_stem) so Videos & their PDFs pair and sort cleanly."""
        name = (filename or "").strip()
        m = re.match(r"^(\d+)\s*[-–._]\s*(.+)$", name)
        lec_num = int(m.group(1)) if m else int(seq_idx or 9999)
        body = m.group(2) if m else name
        # Strip extension & PDF markers for pairing
        stem = re.sub(r"\.(mp4|mkv|webm|pdf)$", "", body, flags=re.IGNORECASE)
        stem = re.sub(r"\b(pdf\s*\d*|class\s*notes|notes|solution|practice\s*sheet)\b", "", stem, flags=re.IGNORECASE)
        stem = re.sub(r"[^a-zA-Z0-9]+", " ", stem).strip().lower()
        return lec_num, stem

    async def ensure_structured_vault(self, client: TelegramClient) -> Optional[int]:
        """Creates (once) a Private Forum Supergroup with Subject Topics for structured backup."""
        existing = self.get_config("structured_vault_id")
        if existing:
            return int(existing)

        if not client.is_connected():
            await client.connect()

        title = "Prahaar 4.0 — Structured Vault"
        about = "Subject-wise & Chapter-wise Structured Backup (Sequence Videos + Paired PDFs)"
        res = await client(CreateChannelRequest(
            title=title,
            about=about,
            megagroup=True,
            forum=True,
        ))
        chat = res.chats[0]
        vault_id = int(f"-100{chat.id}") if not str(chat.id).startswith("-100") else int(chat.id)
        self.set_config("structured_vault_id", str(vault_id))
        self.set_config("structured_vault_title", title)
        logger.info(f"✅ Created Private Forum Supergroup '{title}' (ID: {vault_id})")

        try:
            welcome = (
                "📚 **PRAHAAR 4.0 — STRUCTURED VAULT**\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "Har Subject ka apna dedicated **Topic (Folder)** hai:\n"
                "• 📐 **Mathematics**\n"
                "• 🧠 **Reasoning**\n"
                "• 📖 **English**\n"
                "• 🌍 **General Studies**\n\n"
                "Har Topic ke andar **Pinned Chapter Index** hai jisme har Lecture Video aur uski PDF **ek saath sequence-wise** linked rehti hai.\n"
                "Naye videos & PDFs S3 se complete hote hi automatically apne Subject Topic aur Index me judte jaate hain."
            )
            msg = await client.send_message(vault_id, welcome)
            await client.pin_message(vault_id, msg.id, notify=False)
        except Exception as ex:
            logger.debug(f"Welcome post note: {ex}")

        return vault_id

    async def ensure_subject_topic(self, client: TelegramClient, vault_id: int, vault_entity, subject: str) -> Optional[int]:
        """Gets or creates a Forum Topic for the given Subject inside the Structured Vault."""
        subj = (subject or "General").strip() or "General"
        with sqlite3.connect(str(self.db_path)) as conn:
            row = conn.execute(
                "SELECT topic_id FROM vault_topics WHERE vault_id = ? AND subject = ?",
                (vault_id, subj)
            ).fetchone()
            if row:
                return int(row[0])

        topic_meta = {
            "Mathematics": ("📐 Mathematics", 0x6FB9F0),
            "Reasoning": ("🧠 Reasoning", 0xFFD67E),
            "English": ("📖 English", 0xCB86DB),
            "General Studies": ("🌍 General Studies", 0x8EEE98),
        }
        topic_title, icon_color = topic_meta.get(subj, (f"📚 {subj}", 0x6FB9F0))

        try:
            updates = await client(CreateForumTopicRequest(
                peer=vault_entity,
                title=topic_title,
                icon_color=icon_color,
            ))
            topic_id = None
            for u in getattr(updates, "updates", []):
                msg = getattr(u, "message", None)
                if msg and isinstance(getattr(msg, "action", None), MessageActionTopicCreate):
                    topic_id = msg.id
                    break
            if topic_id is None:
                for u in getattr(updates, "updates", []):
                    msg = getattr(u, "message", None)
                    if msg and getattr(msg, "id", None):
                        topic_id = msg.id
                        break
                    if getattr(u, "id", None):
                        topic_id = u.id
                        break
            if topic_id:
                with sqlite3.connect(str(self.db_path)) as conn:
                    conn.execute(
                        "INSERT OR REPLACE INTO vault_topics (vault_id, subject, topic_id, topic_title) VALUES (?, ?, ?, ?)",
                        (vault_id, subj, int(topic_id), topic_title)
                    )
                    conn.commit()
                logger.info(f"📁 Created Forum Topic '{topic_title}' (topic_id={topic_id}) for subject '{subj}'")
                return int(topic_id)
        except FloodWaitError as fwe:
            await asyncio.sleep(fwe.seconds + 2)
            return await self.ensure_subject_topic(client, vault_id, vault_entity, subj)
        except Exception as ex:
            logger.warning(f"Could not create forum topic for '{subj}': {ex}")
        return None

    async def update_chapter_index(
        self,
        client: TelegramClient,
        vault_id: int,
        vault_entity,
        subject: str,
        chapter: str,
        topic_id: Optional[int]
    ):
        """Builds & pins/edits an auto-updating Chapter Index pairing every Video with its PDF(s) in exact sequence."""
        subj = (subject or "General").strip() or "General"
        chap = (chapter or "General").strip() or "General"

        with sqlite3.connect(str(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            cloned_rows = conn.execute("""
                SELECT vci.source_message_id, vci.dest_message_id, vci.file_name, vci.media_type,
                       COALESCE(v.sequence_index, 9999) AS seq_idx
                FROM vault_cloned_items vci
                LEFT JOIN videos v ON v.channel_id = vci.source_channel_id AND v.message_id = vci.source_message_id
                WHERE vci.source_channel_id = ? AND vci.dest_channel_id = ?
                  AND COALESCE(v.subject, 'General') = ? AND COALESCE(v.chapter, 'General') = ?
                ORDER BY seq_idx ASC, vci.source_message_id ASC
            """, (SOURCE_CHANNEL_ID, vault_id, subj, chap)).fetchall()

            total_expected = conn.execute("""
                SELECT COUNT(*) FROM videos
                WHERE channel_id = ? AND COALESCE(subject, 'General') = ? AND COALESCE(chapter, 'General') = ?
            """, (SOURCE_CHANNEL_ID, subj, chap)).fetchone()[0] or 0

        if not cloned_rows:
            return

        raw_cid = str(vault_id).replace("-100", "")
        def _msg_link(mid: int) -> str:
            if topic_id:
                return f"https://t.me/c/{raw_cid}/{topic_id}/{mid}"
            return f"https://t.me/c/{raw_cid}/{mid}"

        # Pair videos and PDFs into lecture slots
        videos_list = []
        pdfs_list = []
        for r in cloned_rows:
            fname = r["file_name"] or f"file_{r['source_message_id']}"
            lec_num, stem = self._extract_lec_num_and_stem(fname, r["seq_idx"])
            entry = {
                "src_id": r["source_message_id"],
                "dest_id": r["dest_message_id"],
                "name": fname,
                "seq_idx": r["seq_idx"],
                "lec_num": lec_num,
                "stem": stem,
                "pdfs": [],
            }
            if r["media_type"] == "pdf":
                pdfs_list.append(entry)
            else:
                videos_list.append(entry)

        # Match each PDF to its best-matching Video by stem or lecture number
        unmatched_pdfs = []
        for pdf in pdfs_list:
            matched = None
            # 1. Exact/substring stem match
            for v in videos_list:
                if pdf["stem"] and v["stem"] and (pdf["stem"] == v["stem"] or pdf["stem"] in v["stem"] or v["stem"] in pdf["stem"]):
                    matched = v
                    break
            # 2. Same lecture number fallback
            if not matched:
                for v in videos_list:
                    if v["lec_num"] == pdf["lec_num"]:
                        matched = v
                        break
            if matched:
                matched["pdfs"].append(pdf)
            else:
                unmatched_pdfs.append(pdf)

        # Combine into ordered display items
        rows_for_display = []
        for v in videos_list:
            clean_title = re.sub(r"\.(mp4|mkv|webm)$", "", v["name"], flags=re.IGNORECASE)
            clean_title = re.sub(r"^\d+\s*[-–._]\s*", "", clean_title).strip() or v["name"]
            if len(clean_title) > 48:
                clean_title = clean_title[:45] + "..."
            links = [f"[🎬 Video]({_msg_link(v['dest_id'])})"]
            for idx_p, p in enumerate(v["pdfs"], 1):
                lbl = "📄 PDF" if len(v["pdfs"]) == 1 else f"📄 PDF {idx_p}"
                links.append(f"[{lbl}]({_msg_link(p['dest_id'])})")
            rows_for_display.append((v["lec_num"], v["seq_idx"], f"`{v['lec_num']:02d}.` **{clean_title}** — " + " • ".join(links)))

        for p in unmatched_pdfs:
            clean_title = re.sub(r"\.pdf$", "", p["name"], flags=re.IGNORECASE)
            clean_title = re.sub(r"^\d+\s*[-–._]\s*", "", clean_title).strip() or p["name"]
            if len(clean_title) > 48:
                clean_title = clean_title[:45] + "..."
            rows_for_display.append((p["lec_num"], p["seq_idx"], f"`{p['lec_num']:02d}.` **{clean_title}** — [📄 PDF]({_msg_link(p['dest_id'])})"))

        rows_for_display.sort(key=lambda x: (x[0], x[1]))
        lines = [item[2] for item in rows_for_display]

        # Split into Telegram-safe chunks (<= 3500 chars)
        chunks = []
        curr = []
        curr_len = 0
        for line in lines:
            if curr_len + len(line) + 1 > 3400 and curr:
                chunks.append(curr)
                curr = [line]
                curr_len = len(line)
            else:
                curr.append(line)
                curr_len += len(line) + 1
        if curr:
            chunks.append(curr)

        synced_cnt = len(cloned_rows)
        status_line = f"✅ **{synced_cnt} / {total_expected}** files synced" if synced_cnt < total_expected else f"✅ **Complete ({synced_cnt}/{total_expected})**"

        for part_idx, chunk_lines in enumerate(chunks, 1):
            part_tag = f" (Part {part_idx}/{len(chunks)})" if len(chunks) > 1 else ""
            header = f"📁 **Chapter: {chap}{part_tag}**\n{status_line}\n━━━━━━━━━━━━━━━━━━━━\n"
            text = header + "\n".join(chunk_lines)

            with sqlite3.connect(str(self.db_path)) as conn:
                row = conn.execute(
                    "SELECT msg_id FROM vault_chapter_indexes WHERE vault_id = ? AND subject = ? AND chapter = ? AND part_index = ?",
                    (vault_id, subj, chap, part_idx)
                ).fetchone()

            try:
                if row:
                    try:
                        await client.edit_message(vault_entity, int(row[0]), text, link_preview=False)
                    except MessageNotModifiedError:
                        pass
                else:
                    sent = await client.send_message(vault_entity, text, reply_to=topic_id, link_preview=False)
                    try:
                        await client.pin_message(vault_entity, sent.id, notify=False)
                    except Exception:
                        pass
                    with sqlite3.connect(str(self.db_path)) as conn:
                        conn.execute(
                            "INSERT OR REPLACE INTO vault_chapter_indexes (vault_id, subject, chapter, part_index, msg_id) VALUES (?, ?, ?, ?, ?)",
                            (vault_id, subj, chap, part_idx, sent.id)
                        )
                        conn.commit()
                await asyncio.sleep(0.35)
            except FloodWaitError as fwe:
                await asyncio.sleep(fwe.seconds + 2)
            except Exception as ex:
                logger.debug(f"Index update note for {subj}/{chap}: {ex}")

    async def migrate_legacy_to_structured(self, client: TelegramClient) -> int:
        """Copies already-cloned files from Sweet Suman 1.0 into Subject Topics in exact sequence (0 MB S3 egress)."""
        vault_id = await self.ensure_structured_vault(client)
        if not vault_id:
            return 0
        vault_entity = await client.get_entity(vault_id)

        with sqlite3.connect(str(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            rows = conn.execute("""
                SELECT legacy.source_message_id, legacy.dest_message_id AS legacy_dest_id,
                       legacy.file_name, legacy.media_type, legacy.file_size,
                       COALESCE(v.subject, 'General') AS subject,
                       COALESCE(v.chapter, 'General') AS chapter,
                       COALESCE(v.sequence_index, 9999) AS seq_idx,
                       v.duration_seconds, v.mime_type, b.s3_key
                FROM vault_cloned_items legacy
                LEFT JOIN videos v ON v.channel_id = legacy.source_channel_id AND v.message_id = legacy.source_message_id
                LEFT JOIN backup_jobs b ON b.channel_id = legacy.source_channel_id AND b.message_id = legacy.source_message_id
                WHERE legacy.source_channel_id = ?
                  AND legacy.dest_channel_id = ?
                  AND legacy.source_message_id NOT IN (
                      SELECT source_message_id FROM vault_cloned_items
                      WHERE source_channel_id = ? AND dest_channel_id = ?
                  )
            """, (SOURCE_CHANNEL_ID, DEFAULT_PRIVATE_VAULT_ID, SOURCE_CHANNEL_ID, vault_id)).fetchall()

        if not rows:
            return 0

        items = []
        for r in rows:
            fname = r["file_name"] or f"file_{r['source_message_id']}"
            is_pdf = r["media_type"] == "pdf" or fname.lower().endswith(".pdf")
            lec_num, _ = self._extract_lec_num_and_stem(fname, r["seq_idx"])
            items.append({
                "message_id": r["source_message_id"],
                "legacy_dest_id": r["legacy_dest_id"],
                "filename": fname,
                "is_pdf": is_pdf,
                "file_size": r["file_size"] or 0,
                "subject": r["subject"],
                "chapter": r["chapter"],
                "sequence_index": r["seq_idx"],
                "lec_num": lec_num,
                "duration_seconds": r["duration_seconds"] or 0,
                "mime_type": r["mime_type"] or ("application/pdf" if is_pdf else "video/mp4"),
                "s3_key": r["s3_key"],
            })

        # Sort cleanly: Subject -> Chapter -> Lecture Number -> Video before PDF -> Message ID
        items.sort(key=lambda x: (x["subject"], x["chapter"], x["lec_num"], 1 if x["is_pdf"] else 0, x["message_id"]))
        logger.info(f"🗂️ Migrating {len(items)} existing vault files into Subject Topics (zero S3 download)...")

        self.is_running = True
        self.state["is_running"] = True
        self.state["status"] = "organizing"
        self.state["channel_title"] = self.get_active_vault_title()
        self.state["total"] = len(items)
        self.state["completed"] = 0

        migrated = 0
        touched_chapters = set()
        from core.stream_engine import is_video_stream_active

        try:
            for item in items:
                if self.stop_requested:
                    break
                while is_video_stream_active():
                    await asyncio.sleep(2.0)
                    if self.stop_requested:
                        break

                subj = item["subject"]
                chap = item["chapter"]
                topic_id = await self.ensure_subject_topic(client, vault_id, vault_entity, subj)
                icon = "📄" if item["is_pdf"] else "🎬"
                caption = f"{icon} {item['filename']}\n📚 Subject: {subj} › 📁 Chapter: {chap}\n☁️ Prahaar 4.0 Structured Vault"
                self.state["current_file"] = item["filename"]

                dest_msg_id = None
                for attempt in range(3):
                    try:
                        legacy_msg = await client.get_messages(DEFAULT_PRIVATE_VAULT_ID, ids=item["legacy_dest_id"])
                        if legacy_msg and legacy_msg.media:
                            sent = await client.send_file(
                                vault_entity,
                                file=legacy_msg.media,
                                caption=caption,
                                reply_to=topic_id,
                                supports_streaming=not item["is_pdf"],
                                force_document=item["is_pdf"],
                            )
                            dest_msg_id = sent.id
                        else:
                            dest_msg_id = await self.clone_single_file(client, vault_entity, item, reply_to=topic_id)
                        break
                    except FloodWaitError as fwe:
                        await asyncio.sleep(fwe.seconds + 2)
                    except Exception as ex:
                        logger.warning(f"Migrate item {item['message_id']} attempt {attempt+1}: {ex}")
                        await asyncio.sleep(1.5)

                if dest_msg_id:
                    self.record_cloned_item(
                        source_msg_id=item["message_id"],
                        dest_channel_id=vault_id,
                        dest_msg_id=dest_msg_id,
                        file_name=item["filename"],
                        media_type="pdf" if item["is_pdf"] else "video",
                        file_size=item["file_size"],
                    )
                    migrated += 1
                    self.state["completed"] = migrated
                    self.state["percentage"] = round((migrated / max(len(items), 1)) * 100, 1)
                    touched_chapters.add((subj, chap, topic_id))

                await asyncio.sleep(0.45)

            for subj, chap, topic_id in sorted(touched_chapters):
                await self.update_chapter_index(client, vault_id, vault_entity, subj, chap, topic_id)
        finally:
            self.is_running = False
            self.state["is_running"] = False
            self.state["status"] = "completed" if not self.stop_requested else "paused"

        logger.info(f"✅ Migrated {migrated}/{len(items)} files into Subject Topics & updated {len(touched_chapters)} Chapter Indexes.")
        return migrated

    def get_cloned_message_ids(self, dest_channel_id: int) -> set:
        with sqlite3.connect(str(self.db_path)) as conn:
            cur = conn.cursor()
            cur.execute("""
                SELECT source_message_id FROM vault_cloned_items
                WHERE source_channel_id = ? AND dest_channel_id = ?
            """, (SOURCE_CHANNEL_ID, dest_channel_id))
            return {row[0] for row in cur.fetchall()}

    def record_cloned_item(
        self,
        source_msg_id: int,
        dest_channel_id: int,
        dest_msg_id: int,
        file_name: str,
        media_type: str,
        file_size: int,
        source_channel_id: int = SOURCE_CHANNEL_ID,
    ):
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.execute("""
                INSERT OR REPLACE INTO vault_cloned_items 
                (source_channel_id, source_message_id, dest_channel_id, dest_message_id, file_name, media_type, file_size, cloned_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                source_channel_id,
                source_msg_id,
                dest_channel_id,
                dest_msg_id,
                file_name,
                media_type,
                file_size,
                datetime.datetime.now().isoformat()
            ))
            conn.commit()

    async def resolve_destination(self, client: TelegramClient, target_input: str):
        """Resolves target private channel via invite link, channel ID, or dialogs."""
        if not client.is_connected():
            await client.connect()
        # 1. If numeric channel ID (e.g. -1004307229976)
        clean_target = str(target_input).strip()
        if re.match(r'^-?\d+$', clean_target):
            try:
                ch_id = int(clean_target)
                return await client.get_entity(ch_id)
            except Exception as e:
                logger.debug(f"Direct ID resolution note: {e}")

        # 2. Check for invite link hash (+ykQtAaUbaeI2MjU9 or joinchat)
        invite_hash = None
        if "+" in clean_target:
            invite_hash = clean_target.split("+")[-1].split("/")[0].split("?")[0]
        elif "joinchat/" in clean_target:
            invite_hash = clean_target.split("joinchat/")[-1].split("/")[0].split("?")[0]

        if invite_hash:
            logger.info(f"Resolving private invite link hash: '{invite_hash}'...")
            try:
                res = await client(functions.messages.CheckChatInviteRequest(hash=invite_hash))
                if isinstance(res, ChatInviteAlready):
                    return res.chat
                elif isinstance(res, ChatInvite):
                    logger.info(f"Joining private channel '{res.title}'...")
                    upd = await client(functions.messages.ImportChatInviteRequest(hash=invite_hash))
                    if upd.chats:
                        return upd.chats[0]
            except UserAlreadyParticipantError:
                pass
            except Exception as e:
                logger.warning(f"Invite check note: {e}")

        # 3. Check dialogs for matching title or ID
        async for dialog in client.iter_dialogs(limit=100):
            if dialog.is_channel:
                if str(dialog.id) == clean_target or dialog.title.lower() == clean_target.lower():
                    return dialog.entity
                if "sweet" in dialog.title.lower() or "suman" in dialog.title.lower():
                    return dialog.entity

        # 4. Fallback direct entity get
        try:
            return await client.get_entity(clean_target)
        except Exception:
            return None

    def get_items_to_clone(self, dest_channel_id: int, mode: str = "all", s3_only: bool = True) -> List[Dict[str, Any]]:
        cloned_ids = self.get_cloned_message_ids(dest_channel_id)
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            cur = conn.cursor()
            if s3_only:
                cur.execute("""
                    SELECT v.id, v.message_id, v.original_filename, v.resolved_filename, v.original_caption,
                           v.mime_type, v.file_size, v.duration_seconds, v.subject, v.chapter, v.sequence_index,
                           b.s3_key
                    FROM videos v
                    JOIN backup_jobs b ON v.channel_id = b.channel_id AND v.message_id = b.message_id
                    WHERE v.channel_id = ? AND b.status = 'completed' AND b.s3_key IS NOT NULL
                    ORDER BY 
                        v.subject ASC,
                        v.chapter ASC,
                        v.sequence_index ASC,
                        CASE WHEN v.original_filename LIKE '%.pdf' THEN 1 ELSE 0 END ASC,
                        v.message_id ASC
                """, (SOURCE_CHANNEL_ID,))
            else:
                cur.execute("""
                    SELECT v.id, v.message_id, v.original_filename, v.resolved_filename, v.original_caption,
                           v.mime_type, v.file_size, v.duration_seconds, v.subject, v.chapter, v.sequence_index,
                           b.s3_key
                    FROM videos v
                    LEFT JOIN backup_jobs b ON v.channel_id = b.channel_id AND v.message_id = b.message_id AND b.status = 'completed'
                    WHERE v.channel_id = ?
                    ORDER BY 
                        v.subject ASC,
                        v.chapter ASC,
                        v.sequence_index ASC,
                        CASE WHEN v.original_filename LIKE '%.pdf' THEN 1 ELSE 0 END ASC,
                        v.message_id ASC
                """, (SOURCE_CHANNEL_ID,))
            all_rows = cur.fetchall()

        pending = []
        for r in all_rows:
            msg_id = r["message_id"]
            if msg_id in cloned_ids:
                continue

            fname = r["resolved_filename"] or r["original_filename"] or f"file_{msg_id}"
            is_pdf = bool(fname.lower().endswith(".pdf") or (r["mime_type"] and "pdf" in r["mime_type"].lower()))

            if mode == "pdfs" and not is_pdf:
                continue
            if mode == "videos" and is_pdf:
                continue

            pending.append({
                "message_id": msg_id,
                "filename": fname,
                "caption": r["original_caption"] or "",
                "mime_type": r["mime_type"] or ("application/pdf" if is_pdf else "video/mp4"),
                "file_size": r["file_size"] or 0,
                "duration_seconds": r["duration_seconds"] or 0,
                "subject": r["subject"] or "Course",
                "chapter": r["chapter"] or "General",
                "sequence_index": r["sequence_index"] or 1,
                "lec_num": self._extract_lec_num_and_stem(fname, r["sequence_index"] or 1)[0],
                "is_pdf": is_pdf,
                "is_html": False,
                "s3_key": r["s3_key"]
            })

        # Also include .html Practice Quizzes so they clone sequentially to Private Channel right after their video/PDF
        if mode in ("all", "pdfs", "html"):
            try:
                with sqlite3.connect(str(self.db_path)) as conn:
                    conn.row_factory = sqlite3.Row
                    has_hq = conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='html_quizzes'").fetchone()
                    if has_hq:
                        hq_rows = conn.execute(
                            "SELECT message_id, original_filename, original_caption, subject, chapter, lec_num, raw_html_path "
                            "FROM html_quizzes WHERE channel_id = ?",
                            (SOURCE_CHANNEL_ID,),
                        ).fetchall()
                        for hr in hq_rows:
                            h_mid = hr["message_id"]
                            if h_mid in cloned_ids:
                                continue
                            h_fname = hr["original_filename"] or f"quiz_{h_mid}.html"
                            h_size = os.path.getsize(hr["raw_html_path"]) if (hr["raw_html_path"] and os.path.exists(hr["raw_html_path"])) else 130000
                            pending.append({
                                "message_id": h_mid,
                                "filename": h_fname,
                                "caption": hr["original_caption"] or "",
                                "mime_type": "text/html",
                                "file_size": h_size,
                                "duration_seconds": 0,
                                "subject": hr["subject"] or "Course",
                                "chapter": hr["chapter"] or "General",
                                "sequence_index": hr["lec_num"] or 1,
                                "lec_num": hr["lec_num"] or 1,
                                "is_pdf": False,
                                "is_html": True,
                                "raw_html_path": hr["raw_html_path"] or "",
                                "s3_key": None,
                            })
            except Exception as hq_ex:
                logger.debug(f"html_quizzes clone lookup note: {hq_ex}")

        pending.sort(key=lambda x: (
            x["subject"],
            x["chapter"],
            x["lec_num"],
            2 if x.get("is_html") else (1 if x["is_pdf"] else 0),
            x["message_id"]
        ))
        return pending

    async def clone_single_file(
        self,
        client: TelegramClient,
        dest_entity,
        item: Dict[str, Any],
        reply_to: Optional[int] = None
    ) -> Optional[int]:
        """Downloads directly from AWS S3 Vault (fallback Telegram) and uploads to target private vault."""
        if not client.is_connected():
            await client.connect()
        msg_id = item["message_id"]
        filename = item["filename"]
        is_pdf = item["is_pdf"]
        is_html = item.get("is_html", False)
        subject = item["subject"]
        chapter = item["chapter"]
        seq_idx = item.get("sequence_index", 1)
        file_size = item["file_size"]
        s3_key = item.get("s3_key")

        # Build clean structured caption
        icon = "📝" if is_html else ("📄" if is_pdf else "🎬")
        batch_lbl = item.get("batch_label") or "Prahaar 4.0 Structured Vault"
        caption = f"{icon} {filename}\n📚 Subject: {subject} › 📁 Chapter: {chapter}\n☁️ {batch_lbl}"

        from cloud.s3_vault import s3_vault
        from config.settings import APP_DIR
        target_bucket = item.get("s3_bucket") or s3_vault.bucket
        source_ch = item.get("source_channel_id") or SOURCE_CHANNEL_ID

        # 1. HTML quizzes, PDFs & Small files (< 20 MB) -> In-memory / local cache transfer for instant speed
        if is_html or is_pdf or file_size < 20 * 1024 * 1024:
            buf = io.BytesIO()
            downloaded_from_s3 = False
            if is_html and item.get("raw_html_path") and os.path.exists(item["raw_html_path"]):
                with open(item["raw_html_path"], "rb") as hf:
                    buf.write(hf.read())
                downloaded_from_s3 = buf.tell() > 0
            elif s3_key:
                try:
                    await asyncio.to_thread(s3_vault.client.download_fileobj, target_bucket, s3_key, buf)
                    downloaded_from_s3 = buf.tell() > 0
                except Exception as s3_ex:
                    logger.debug(f"S3 download_fileobj fallback for {msg_id}: {s3_ex}")
                    buf = io.BytesIO()

            if not downloaded_from_s3:
                src_msg = await client.get_messages(source_ch, ids=msg_id)
                if not src_msg or not src_msg.media:
                    logger.warning(f"Message {msg_id} has no media in source channel.")
                    return None
                await client.download_media(src_msg, file=buf)

            buf.seek(0)
            buf.name = filename

            sent = await client.send_file(
                dest_entity,
                file=buf,
                caption=caption,
                force_document=(is_pdf or is_html),
                reply_to=reply_to
            )
            return sent.id

        # 2. Videos (> 20 MB) -> Stream from S3 to temp file, upload to private channel, purge temp
        from core.stream_engine import is_video_stream_active
        if is_video_stream_active() or self.stop_requested:
            logger.info("Video streaming is active or stop requested. Skipping large file clone for now.")
            return None

        safe_base = re.sub(r'[\\/*?:"<>|]', '_', filename)
        temp_file = VAULT_TEMP_DIR / f"vault_{msg_id}_{safe_base}"
        thumb_file = VAULT_TEMP_DIR / f"thumb_{msg_id}.jpg"

        try:
            downloaded_from_s3 = False
            if s3_key:
                try:
                    logger.info(f"S3 -> Private Vault ({target_bucket}): Fetching {s3_key} ({round(file_size/(1024*1024),1)} MB)...")
                    await asyncio.to_thread(s3_vault.client.download_file, target_bucket, s3_key, str(temp_file))
                    downloaded_from_s3 = temp_file.exists() and temp_file.stat().st_size > 0
                except Exception as s3_ex:
                    logger.warning(f"S3 download_file fallback for {msg_id}: {s3_ex}")

            src_msg = None
            if not downloaded_from_s3:
                src_msg = await client.get_messages(source_ch, ids=msg_id)
                if not src_msg or not src_msg.media:
                    logger.warning(f"Message {msg_id} has no media in source channel.")
                    return None
                await client.download_media(src_msg, file=str(temp_file))

            if not temp_file.exists() or temp_file.stat().st_size == 0:
                logger.warning(f"Downloaded temp file for {msg_id} is empty.")
                return None

            # Use local cached thumbnail if available, else extract from Telegram if src_msg loaded
            thumb_path = None
            local_thumb = APP_DIR / "cache" / "thumbs" / f"{msg_id}.jpg"
            if local_thumb.exists() and local_thumb.stat().st_size > 500:
                thumb_path = str(local_thumb)
            elif src_msg:
                doc = getattr(src_msg, "document", None)
                if doc and getattr(doc, "thumbs", None):
                    try:
                        await client.download_media(doc.thumbs[0], file=str(thumb_file))
                        if thumb_file.exists() and thumb_file.stat().st_size > 0:
                            thumb_path = str(thumb_file)
                    except Exception:
                        pass

            # Build Telethon video attributes
            attrs = [
                DocumentAttributeVideo(
                    duration=int(item["duration_seconds"] or 0),
                    w=1280,
                    h=720,
                    supports_streaming=True
                ),
                DocumentAttributeFilename(file_name=filename)
            ]

            sent = await client.send_file(
                dest_entity,
                file=str(temp_file),
                caption=caption,
                thumb=thumb_path,
                attributes=attrs,
                supports_streaming=True,
                reply_to=reply_to
            )
            return sent.id

        finally:
            # Always delete temporary files immediately (0 MB permanent disk space used)
            temp_file.unlink(missing_ok=True)
            if thumb_file.exists():
                thumb_file.unlink(missing_ok=True)

    async def run_clone_loop(
        self,
        client: TelegramClient,
        dest_channel_input: str,
        mode: str = "all",
        progress_cb: Optional[Callable[[Dict[str, Any]], None]] = None
    ):
        """Orchestrates copying all materials into the destination private channel."""
        if not client.is_connected():
            await client.connect()
        self.is_running = True
        self.stop_requested = False
        self.state["is_running"] = True
        self.state["status"] = "connecting"
        self.state["error"] = None
        self.state["started_at"] = datetime.datetime.now().isoformat()

        if progress_cb:
            progress_cb(self.state)

        # 1. Resolve destination channel
        dest_entity = await self.resolve_destination(client, dest_channel_input)
        if not dest_entity:
            err_msg = f"Could not connect to target vault: '{dest_channel_input}'. Please check the invite link."
            self.state["status"] = "error"
            self.state["error"] = err_msg
            self.state["is_running"] = False
            self.is_running = False
            if progress_cb:
                progress_cb(self.state)
            return False

        dest_title = getattr(dest_entity, "title", "Private Course Vault")
        dest_id = dest_entity.id
        # Telethon channel/supergroup ID standardization
        if not str(dest_id).startswith("-100") and (
            getattr(dest_entity, "broadcast", False) or getattr(dest_entity, "megagroup", False)
        ):
            dest_id = int(f"-100{dest_id}")
        is_forum = bool(getattr(dest_entity, "forum", False))

        self.state["channel_title"] = dest_title
        self.state["status"] = "cloning"

        # 2. Get pending items
        pending_items = self.get_items_to_clone(dest_id, mode=mode)
        total_items = len(pending_items)
        cloned_already = len(self.get_cloned_message_ids(dest_id))

        self.state["total"] = total_items + cloned_already
        self.state["completed"] = cloned_already
        if self.state["total"] > 0:
            self.state["percentage"] = round((self.state["completed"] / self.state["total"]) * 100, 1)

        logger.info(f"Starting Vault Backup to '{dest_title}' (ID: {dest_id}). Pending: {total_items}, Already: {cloned_already}")

        if progress_cb:
            progress_cb(self.state)

        if total_items == 0:
            self.state["status"] = "completed"
            self.state["percentage"] = 100.0
            self.state["is_running"] = False
            self.is_running = False
            if progress_cb:
                progress_cb(self.state)
            return True

        from core.stream_engine import is_video_stream_active
        last_subject = None
        last_chapter = None
        last_topic_id = None
        dirty_chapters = set()

        for idx, item in enumerate(pending_items):
            if self.stop_requested:
                logger.info("Vault cloning paused/stopped by user request.")
                self.state["status"] = "paused"
                break

            # If user is actively watching a video, pause cloner to guarantee 100% bandwidth to video playback
            was_paused = False
            while is_video_stream_active():
                if not was_paused:
                    logger.info("🎬 User is watching a lecture video. Pausing vault cloner to prioritize buffer-free video...")
                    self.state["speed_info"] = "⏸️ Paused (Prioritizing smooth video playback for you)"
                    if progress_cb: progress_cb(self.state)
                    was_paused = True
                await asyncio.sleep(2.0)
                if self.stop_requested:
                    break

            if was_paused:
                logger.info("▶️ Video playback idle. Resuming vault backup...")
                self.state["speed_info"] = ""

            subj = item.get("subject") or "General"
            chap = item.get("chapter") or "General"
            topic_id = None

            if is_forum:
                # Flush previous chapter's pinned index when transitioning to a new chapter
                if (last_subject, last_chapter) != (subj, chap) and (last_subject, last_chapter, last_topic_id) in dirty_chapters:
                    await self.update_chapter_index(client, dest_id, dest_entity, last_subject, last_chapter, last_topic_id)
                    dirty_chapters.discard((last_subject, last_chapter, last_topic_id))
                topic_id = await self.ensure_subject_topic(client, dest_id, dest_entity, subj)
                last_subject = subj
                last_chapter = chap
                last_topic_id = topic_id
            else:
                # Post clean Subject & Chapter structured headers when transitioning in flat broadcast channels
                try:
                    if subj != last_subject:
                        await client.send_message(
                            dest_entity,
                            f"━━━━━━━━━━━━━━━━━━━━\n📚 **SUBJECT: {subj.upper()}**\n━━━━━━━━━━━━━━━━━━━━"
                        )
                        last_subject = subj
                        last_chapter = None
                    if chap != last_chapter:
                        await client.send_message(dest_entity, f"📁 **Chapter: {chap}**")
                        last_chapter = chap
                except FloodWaitError as fwe:
                    await asyncio.sleep(fwe.seconds + 2)
                except Exception as hdr_ex:
                    logger.debug(f"Header post note: {hdr_ex}")

            fname = item["filename"]
            msg_id = item["message_id"]
            self.state["current_file"] = fname
            if progress_cb:
                progress_cb(self.state)

            success = False
            for retry in range(3):
                try:
                    dest_msg_id = await self.clone_single_file(client, dest_entity, item, reply_to=topic_id)
                    if dest_msg_id:
                        self.record_cloned_item(
                            source_msg_id=msg_id,
                            dest_channel_id=dest_id,
                            dest_msg_id=dest_msg_id,
                            file_name=fname,
                            media_type="html" if item.get("is_html") else ("pdf" if item["is_pdf"] else "video"),
                            file_size=item["file_size"]
                        )
                        self.state["completed"] += 1
                        self.state["percentage"] = round((self.state["completed"] / self.state["total"]) * 100, 1)
                        if is_forum:
                            dirty_chapters.add((subj, chap, topic_id))
                        success = True
                        break
                except FloodWaitError as fwe:
                    wait_secs = fwe.seconds + 2
                    logger.warning(f"Telegram FloodWait: Pausing for {wait_secs} seconds...")
                    self.state["speed_info"] = f"FloodWait: sleeping {wait_secs}s"
                    if progress_cb:
                        progress_cb(self.state)
                    await asyncio.sleep(wait_secs)
                except Exception as ex:
                    logger.warning(f"Error copying item {msg_id} ({fname}) [Attempt {retry+1}/3]: {ex}")
                    await asyncio.sleep(2.0)

            if not success:
                logger.error(f"Failed to copy item {msg_id} ({fname}) after 3 attempts.")

            # Safe interval to avoid flood limit
            await asyncio.sleep(1.5)

        if is_forum and dirty_chapters:
            for d_subj, d_chap, d_tid in sorted(dirty_chapters):
                await self.update_chapter_index(client, dest_id, dest_entity, d_subj, d_chap, d_tid)

        self.state["is_running"] = False
        self.is_running = False
        if not self.stop_requested:
            self.state["status"] = "completed"
            self.state["percentage"] = 100.0

        if progress_cb:
            progress_cb(self.state)

        return True

    async def mirror_selection3_cycle(self, client: TelegramClient):
        """
        Mirrors S3-verified Selection 3.0 (-1004447308942) items from Selection 3.0's S3 bucket
        into the 'Selection 3.0 — Gagan Sir' Forum Topic inside -1005994968690 (PDFs first, then Videos).
        """
        from cloud.s3_vault import s3_vault
        try:
            dest_entity = await client.get_entity(SELECTION_3_MIRROR_DEST)
        except Exception as ex:
            logger.debug(f"Selection 3.0 mirror destination {SELECTION_3_MIRROR_DEST} resolve note: {ex}")
            return
        if not dest_entity:
            return

        dest_id = SELECTION_3_MIRROR_DEST
        is_forum = getattr(dest_entity, "forum", False)
        topic_id = None
        if is_forum:
            topic_id = await self.ensure_subject_topic(client, dest_id, dest_entity, "Selection 3.0 — Gagan Sir")

        sel3_bucket = s3_vault.get_bucket(SELECTION_3_CHANNEL_ID)
        with sqlite3.connect(str(self.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            cloned_rows = conn.execute(
                "SELECT source_message_id FROM vault_cloned_items WHERE source_channel_id = ? AND dest_channel_id = ?",
                (SELECTION_3_CHANNEL_ID, dest_id),
            ).fetchall()
            cloned_ids = {int(r[0]) for r in cloned_rows}

            rows = conn.execute("""
                SELECT v.id, v.message_id, v.original_filename, v.resolved_filename, v.original_caption,
                       v.mime_type, v.file_size, v.duration_seconds, v.subject, v.chapter, v.sequence_index,
                       b.s3_key
                FROM videos v
                JOIN backup_jobs b ON v.channel_id = b.channel_id AND v.message_id = b.message_id
                WHERE v.channel_id = ? AND b.status = 'completed' AND b.s3_key IS NOT NULL
                ORDER BY
                    v.chapter ASC,
                    CASE WHEN (v.mime_type = 'application/pdf' OR v.original_filename LIKE '%.pdf') THEN 0 ELSE 1 END ASC,
                    v.sequence_index ASC,
                    v.message_id ASC
            """, (SELECTION_3_CHANNEL_ID,)).fetchall()

        pending = []
        for r in rows:
            if int(r["message_id"]) in cloned_ids:
                continue
            fname = r["resolved_filename"] or r["original_filename"] or f"file_{r['message_id']}"
            is_pdf = bool(fname.lower().endswith(".pdf") or (r["mime_type"] and "pdf" in r["mime_type"].lower()))
            pending.append({
                "message_id": int(r["message_id"]),
                "source_channel_id": SELECTION_3_CHANNEL_ID,
                "s3_bucket": sel3_bucket,
                "batch_label": "Selection 3.0 — Gagan Sir Vault",
                "filename": fname,
                "caption": r["original_caption"] or "",
                "mime_type": r["mime_type"] or ("application/pdf" if is_pdf else "video/mp4"),
                "file_size": r["file_size"] or 0,
                "duration_seconds": r["duration_seconds"] or 0,
                "subject": "Gagan Sir • Selection 3.0",
                "chapter": r["chapter"] or "General",
                "sequence_index": r["sequence_index"] or 1,
                "lec_num": self._extract_lec_num_and_stem(fname, r["sequence_index"] or 1)[0],
                "is_pdf": is_pdf,
                "is_html": False,
                "s3_key": r["s3_key"],
            })

        if not pending:
            return

        logger.info(f"🚀 Mirroring {len(pending)} S3-backed Selection 3.0 (Gagan Sir) files to {dest_id} (topic={topic_id})...")
        last_chapter = None
        last_section = None
        for item in pending:
            if self.stop_requested:
                break
            chap = item["chapter"]
            section = "📄 PDFs & Notes" if item["is_pdf"] else "🎬 Video Lectures"
            try:
                if chap != last_chapter:
                    await client.send_message(
                        dest_entity,
                        f"━━━━━━━━━━━━━━━━━━━━\n📐 **Gagan Sir — Selection 3.0**\n📁 **Chapter: {chap}**\n━━━━━━━━━━━━━━━━━━━━",
                        reply_to=topic_id,
                    )
                    last_chapter = chap
                    last_section = None
                if section != last_section:
                    await client.send_message(dest_entity, f"**{section}**", reply_to=topic_id)
                    last_section = section
            except FloodWaitError as fwe:
                await asyncio.sleep(fwe.seconds + 2)
            except Exception:
                pass

            try:
                dest_msg_id = await self.clone_single_file(client, dest_entity, item, reply_to=topic_id)
                if dest_msg_id:
                    self.record_cloned_item(
                        source_msg_id=item["message_id"],
                        dest_channel_id=dest_id,
                        dest_msg_id=dest_msg_id,
                        file_name=item["filename"],
                        media_type="pdf" if item["is_pdf"] else "video",
                        file_size=item["file_size"],
                        source_channel_id=SELECTION_3_CHANNEL_ID,
                    )
            except FloodWaitError as fwe:
                await asyncio.sleep(fwe.seconds + 2)
            except Exception as ex:
                logger.warning(f"Selection 3.0 mirror note for msg {item['message_id']}: {ex}")
            await asyncio.sleep(1.5)

    def start_auto_mirror_daemon(self, auth_manager):
        """Starts an autonomous 24/7 background thread that mirrors S3-completed Prahaar files to Private Telegram Channel."""
        import shutil
        from core.telegram_client import _async_bridge

        def _mirror_loop():
            logger.info("📡 S3-to-Private-Telegram Auto-Mirror Daemon initialized.")
            time.sleep(8)
            migration_checked = False
            while True:
                try:
                    if not self.is_running and not self.stop_requested:
                        # Check disk safety (at least 2.5 GB free)
                        _, _, free_b = shutil.disk_usage(str(VAULT_TEMP_DIR))
                        if free_b < int(2.5 * 1024 * 1024 * 1024):
                            logger.warning("Auto-mirror paused: low disk space (<2.5GB free).")
                            time.sleep(60)
                            continue

                        if not migration_checked:
                            client = auth_manager.ensure_connected(timeout=20.0)
                            if client:
                                async def _do_migrate():
                                    try:
                                        await self.migrate_legacy_to_structured(client)
                                    except Exception as ex:
                                        logger.warning(f"Structured vault migration note: {ex}")
                                _async_bridge.run_coro(_do_migrate(), timeout=None)
                                migration_checked = True

                        target_vault_id = self.get_active_vault_id()
                        pending = self.get_items_to_clone(target_vault_id, mode="all", s3_only=True)
                        if pending:
                            client = auth_manager.ensure_connected(timeout=20.0)
                            if client:
                                logger.info(f"🚀 Auto-Mirroring {len(pending)} S3-backed Prahaar files to Structured Vault {target_vault_id}...")
                                async def _do_mirror():
                                    try:
                                        await self.run_clone_loop(client, str(target_vault_id), mode="all")
                                    except Exception as ex:
                                        logger.warning(f"Auto-mirror cycle note: {ex}")
                                _async_bridge.run_coro(_do_mirror(), timeout=None)

                        # Also mirror S3-backed Selection 3.0 (Gagan Sir) items to 5797451145
                        client = auth_manager.ensure_connected(timeout=20.0)
                        if client:
                            async def _do_sel3_mirror():
                                try:
                                    await self.mirror_selection3_cycle(client)
                                except Exception as ex:
                                    logger.warning(f"Selection 3.0 mirror note: {ex}")
                            _async_bridge.run_coro(_do_sel3_mirror(), timeout=None)
                except Exception as loop_ex:
                    logger.warning(f"Auto-mirror daemon loop note: {loop_ex}")
                time.sleep(30)

        t = threading.Thread(target=_mirror_loop, name="S3ToPrivateTelegramMirror", daemon=True)
        t.start()


# Global Singleton Instance
vault_cloner = VaultCloner()

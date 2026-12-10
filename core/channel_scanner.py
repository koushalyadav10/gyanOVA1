"""
Channel Scanner and Link Resolution Engine.
Parses various Telegram channel links (Telegram Web A/K/Z, t.me/c/, public handles),
resolves entities from user dialogs, and scans message history chronologically.
"""

import asyncio
import re
from datetime import datetime
from typing import Optional, Dict, Any, List, Tuple, Callable, Union

from telethon import TelegramClient
from telethon.tl.types import (
    Channel,
    Chat,
    Message,
    MessageMediaDocument,
    DocumentAttributeVideo,
    DocumentAttributeFilename
)
from telethon.errors import FloodWaitError, ChannelPrivateError

from core.telegram_client import _async_bridge
from database.models import ChannelInfo, VideoRecord, DownloadStatus
from database.db_manager import DatabaseManager
from config.settings import (
    SUPPORTED_VIDEO_EXTENSIONS,
    SUPPORTED_VIDEO_MIMES,
    SUPPORTED_DOCUMENT_EXTENSIONS,
    SUPPORTED_DOCUMENT_MIMES,
    SUPPORTED_ALL_EXTENSIONS,
    settings
)
from utils.logger import setup_logger

logger = setup_logger("channel_scanner")


class TelegramLinkParser:
    """
    Parses and normalizes varied Telegram channel links and message URLs.
    Handles:
    - https://web.telegram.org/a/#-1004454195218_521
    - https://web.telegram.org/k/#-1004454195218_521
    - https://web.telegram.org/z/#-1004454195218_521
    - https://t.me/c/4454195218/521
    - https://t.me/channel_username/521
    - https://t.me/channel_username
    - -1004454195218
    - 4454195218
    """

    @classmethod
    def parse(cls, input_str: str) -> Dict[str, Any]:
        raw = input_str.strip()
        result: Dict[str, Any] = {
            "channel_id": None,
            "username": None,
            "message_id": None,
            "raw_input": raw,
            "is_valid": False
        }

        if not raw:
            return result

        # 1. Telegram Web format: #?(-100\d+|\d+)(?:_(\d+))?
        # e.g., https://web.telegram.org/a/#-1004454195218_521
        web_match = re.search(r'web\.telegram\.org/[akz]/#(-?\d+)(?:_(\d+))?', raw, re.IGNORECASE)
        if web_match:
            peer_str, msg_id_str = web_match.groups()
            peer_int = int(peer_str)
            result["channel_id"] = peer_int
            if msg_id_str:
                result["message_id"] = int(msg_id_str)
            result["is_valid"] = True
            return result

        # 2. t.me/c/<channel_id>/<message_id> (Private channel link)
        # Note: in t.me/c/ links, Telegram strips the -100 prefix, e.g. t.me/c/1445419521/521
        c_match = re.search(r't\.me/c/(\d+)(?:/(\d+))?', raw, re.IGNORECASE)
        if c_match:
            cid_str, msg_id_str = c_match.groups()
            # Standardize channel ID to -100 prefix format if needed
            cid_int = int(cid_str)
            full_cid = int(f"-100{cid_int}") if not str(cid_int).startswith("-100") else cid_int
            result["channel_id"] = full_cid
            if msg_id_str:
                result["message_id"] = int(msg_id_str)
            result["is_valid"] = True
            return result

        # 3. Private Invite Link: t.me/+<hash> or t.me/joinchat/<hash>
        invite_match = re.search(r't\.me/(?:\+|joinchat/)([a-zA-Z0-9_\-]+)', raw, re.IGNORECASE)
        if invite_match:
            result["invite_hash"] = invite_match.group(1)
            result["is_valid"] = True
            return result

        # 4. t.me/<username>/<message_id> or t.me/<username>
        tme_match = re.search(r't\.me/([a-zA-Z0-9_]{4,})(?:/(\d+))?', raw, re.IGNORECASE)
        if tme_match:
            username, msg_id_str = tme_match.groups()
            if username.lower() not in ("c", "a", "k", "z", "joinchat"):
                result["username"] = username
                if msg_id_str:
                    result["message_id"] = int(msg_id_str)
                result["is_valid"] = True
                return result

        # 5. Raw @username
        if raw.startswith("@") and len(raw) > 2:
            result["username"] = raw[1:]
            result["is_valid"] = True
            return result

        # 6. Direct numeric ID (e.g., -1004454195218 or 4454195218)
        num_clean = raw.replace(" ", "")
        if re.match(r'^-?\d+$', num_clean):
            peer_int = int(num_clean)
            if not str(peer_int).startswith("-100") and peer_int > 0:
                peer_int = int(f"-100{peer_int}")
            result["channel_id"] = peer_int
            result["is_valid"] = True
            return result

        return result


class ChannelScanner:
    """
    Scans accessible channel message history, extracts media details,
    and stores scanned videos into SQLite.
    """

    def __init__(self, client: TelegramClient, db_manager: DatabaseManager):
        self.client = client
        self.db_manager = db_manager
        self.is_scanning = False
        self._cancel_requested = False

    def cancel_scan(self):
        """Signals the running scan to stop."""
        self._cancel_requested = True

    async def resolve_channel_entity(self, parsed_info: Dict[str, Any]) -> Tuple[Any, ChannelInfo]:
        """
        Resolves the Telegram entity using the client and accessible dialogs.
        Handles private channel access hash resolution automatically.
        """
        target_id = parsed_info.get("channel_id")
        target_username = parsed_info.get("username")

        # 1. If username is given, try direct get_entity
        if target_username:
            try:
                entity = await self.client.get_entity(target_username)
                ch_info = self._extract_channel_info(entity)
                return entity, ch_info
            except Exception as e:
                logger.warning(f"Could not resolve username {target_username} directly: {e}")

        # 2. Try resolving by numeric target_id directly
        if target_id is not None:
            # Try variations: -100ID, raw positive ID, abs(target_id)
            variations = [target_id]
            if str(target_id).startswith("-100"):
                variations.append(int(str(target_id)[4:]))
            elif target_id > 0:
                variations.append(int(f"-100{target_id}"))

            for var in variations:
                try:
                    entity = await self.client.get_entity(var)
                    ch_info = self._extract_channel_info(entity)
                    return entity, ch_info
                except Exception:
                    pass

        # 3. Fallback: Search user's joined dialogs to match channel ID or title
        logger.info("Iterating accessible dialogs to find channel entity...")
        async for dialog in self.client.iter_dialogs(limit=300):
            entity = dialog.entity
            d_id = dialog.id
            # Dialog id could match target_id or variations
            if target_id is not None:
                d_variations = [d_id, abs(d_id)]
                if str(d_id).startswith("-100"):
                    d_variations.append(int(str(d_id)[4:]))
                if target_id in d_variations:
                    ch_info = self._extract_channel_info(entity)
                    return entity, ch_info

            if target_username and getattr(entity, "username", "").lower() == target_username.lower():
                ch_info = self._extract_channel_info(entity)
                return entity, ch_info

        raise ValueError(
            f"Unable to access or find the channel in your joined Telegram dialogs. "
            f"Please verify that your logged-in account has joined this channel, "
            f"or select the channel manually from the Dialogs list."
        )

    def scan_channel_sync(
        self,
        entity: Any,
        channel_info: ChannelInfo,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
        incremental: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Synchronous wrapper that executes scan on the background async event loop.
        """
        self._cancel_requested = False
        return _async_bridge.run_coro(
            self.scan_channel_async(entity, channel_info, progress_callback, incremental),
            timeout=None
        )

    async def scan_channel_async(
        self,
        entity: Any,
        channel_info: ChannelInfo,
        progress_callback: Optional[Callable[[int, int, str], None]] = None,
        incremental: bool = True
    ) -> List[Dict[str, Any]]:
        """
        Asynchronously iterates over messages in chronological order (oldest to newest).
        Detects video posts, extracts captions and titles, associates surrounding chapter context,
        and records messages in the database.
        """
        self.is_scanning = True
        self._cancel_requested = False

        min_id = 0
        if incremental:
            if channel_info.last_scanned_message_id and channel_info.last_scanned_message_id > 0:
                min_id = channel_info.last_scanned_message_id
            else:
                existing = self.db_manager.get_channel(channel_info.channel_id)
                if existing and existing.last_scanned_message_id > 0:
                    min_id = existing.last_scanned_message_id
            logger.info(f"Incremental scan starting after message ID: {min_id}")

        scanned_messages_count = 0
        videos_found: List[Dict[str, Any]] = []
        recent_text_announcements: List[Tuple[int, str]] = []  # [(message_id, text)]

        try:
            # Save or update channel in DB
            self.db_manager.upsert_channel(channel_info)

            logger.info(f"Starting chronological scan for channel: {channel_info.title} (ID: {channel_info.channel_id})")

            # Note: iter_messages with reverse=True returns messages from oldest to newest!
            # This ensures videos follow chapter announcements in true chronological order.
            max_scanned_id = min_id

            messages_to_process = []
            if incremental and min_id > 0:
                logger.info(f"Fetching new messages after message ID: {min_id} (newest first)...")
                async for m in self.client.iter_messages(entity, min_id=min_id):
                    messages_to_process.append(m)
                messages_to_process.reverse()
                logger.info(f"Discovered {len(messages_to_process)} raw new messages since message {min_id}.")

            async def _msg_stream():
                if incremental and min_id > 0:
                    for m in messages_to_process:
                        yield m
                else:
                    async for m in self.client.iter_messages(entity, min_id=min_id, reverse=True):
                        yield m

            async for message in _msg_stream():
                if self._cancel_requested:
                    logger.info("Channel scan cancelled by user.")
                    break

                scanned_messages_count += 1
                msg_id = message.id
                if msg_id > max_scanned_id:
                    max_scanned_id = msg_id

                text_content = (message.text or message.message or "").strip()

                # Check if this message is a chapter or topic announcement text
                if text_content and not message.media:
                    # Keep track of recent text posts (last 10)
                    recent_text_announcements.append((msg_id, text_content))
                    if len(recent_text_announcements) > 10:
                        recent_text_announcements.pop(0)

                # Check if message contains video or playable media
                is_video, media_info = self._detect_video_media(message)

                if is_video:
                    # Nearby context: look at the most recent announcement within the configured grouping window
                    nearby_context = ""
                    for ann_id, ann_text in reversed(recent_text_announcements):
                        if (msg_id - ann_id) <= settings.grouping_window:
                            nearby_context = ann_text
                            break

                    msg_date_str = message.date.isoformat() if message.date else datetime.now().isoformat()

                    raw_item = {
                        "channel_id": channel_info.channel_id,
                        "message_id": msg_id,
                        "message_date": msg_date_str,
                        "original_caption": text_content,
                        "original_filename": media_info.get("filename", f"video_{msg_id}.mp4"),
                        "mime_type": media_info.get("mime_type", "video/mp4"),
                        "file_size": media_info.get("size", 0),
                        "duration_seconds": media_info.get("duration", 0),
                        "nearby_context": nearby_context,
                        "raw_message": message
                    }
                    videos_found.append(raw_item)

                # Notify GUI callback periodically
                if progress_callback and (scanned_messages_count % 20 == 0 or is_video):
                    status_text = f"Scanned {scanned_messages_count} messages | Found {len(videos_found)} videos"
                    progress_callback(scanned_messages_count, len(videos_found), status_text)

                # Short yield to keep event loop responsive
                if scanned_messages_count % 100 == 0:
                    await asyncio.sleep(0.01)

            # Update channel record with latest message ID and count
            channel_info.last_scanned_message_id = max_scanned_id
            channel_info.total_messages_scanned = scanned_messages_count
            channel_info.last_scanned_at = datetime.now().isoformat()
            self.db_manager.upsert_channel(channel_info)

            logger.info(f"Scan complete: {scanned_messages_count} messages scanned, {len(videos_found)} videos discovered.")
            if progress_callback:
                progress_callback(scanned_messages_count, len(videos_found), "Scan completed.")

            return videos_found

        except FloodWaitError as e:
            logger.warning(f"Telegram FloodWait during scan: wait {e.seconds} seconds.")
            if progress_callback:
                progress_callback(scanned_messages_count, len(videos_found), f"Telegram rate limit: wait {e.seconds}s")
            raise
        except Exception as e:
            logger.error(f"Error during channel scan: {e}")
            raise
        finally:
            self.is_scanning = False

    def _detect_video_media(self, message: Message) -> Tuple[bool, Dict[str, Any]]:
        """
        Inspects message media attributes to detect videos, PDFs, DPPs, tests, and course documents.
        """
        info: Dict[str, Any] = {
            "filename": "",
            "mime_type": "video/mp4",
            "size": 0,
            "duration": 0,
            "media_type": "video"
        }

        if not message.media:
            return False, info

        # 1. Direct video document
        if message.video:
            doc = message.video
            info["size"] = getattr(doc, "size", 0)
            info["mime_type"] = getattr(doc, "mime_type", "video/mp4")
            info["media_type"] = "video"
            for attr in getattr(doc, "attributes", []):
                if isinstance(attr, DocumentAttributeVideo):
                    info["duration"] = getattr(attr, "duration", 0)
                elif isinstance(attr, DocumentAttributeFilename):
                    info["filename"] = attr.file_name

            if not info["filename"]:
                ext = ".mp4"
                if "matroska" in info["mime_type"]:
                    ext = ".mkv"
                info["filename"] = f"video_{message.id}{ext}"
            return True, info

        # 2. Document (videos sent as document, PDFs, DPPs, Test papers, or archives)
        if isinstance(message.media, MessageMediaDocument) and message.document:
            doc = message.document
            mime = getattr(doc, "mime_type", "").lower()
            size = getattr(doc, "size", 0)
            filename = ""
            duration = 0

            for attr in getattr(doc, "attributes", []):
                if isinstance(attr, DocumentAttributeFilename):
                    filename = attr.file_name
                elif isinstance(attr, DocumentAttributeVideo):
                    duration = getattr(attr, "duration", 0)

            ext = ("." + filename.rsplit(".", 1)[-1].lower()) if "." in filename else ""

            # Check if video
            is_vid = (mime in SUPPORTED_VIDEO_MIMES or 
                      mime.startswith("video/") or 
                      ext in SUPPORTED_VIDEO_EXTENSIONS)

            # Check if PDF / course document / DPP / test
            is_doc = (mime in SUPPORTED_DOCUMENT_MIMES or
                      "pdf" in mime or
                      ext in SUPPORTED_DOCUMENT_EXTENSIONS)

            if is_vid:
                info["size"] = size
                info["mime_type"] = mime or "video/mp4"
                info["duration"] = duration
                info["filename"] = filename or f"video_{message.id}.mp4"
                info["media_type"] = "video"
                return True, info
            elif is_doc:
                info["size"] = size
                info["mime_type"] = mime or "application/pdf"
                info["duration"] = 0
                info["filename"] = filename or f"document_{message.id}.pdf"
                info["media_type"] = "document"
                return True, info

        return False, info

    @staticmethod
    def _extract_channel_info(entity: Any) -> ChannelInfo:
        c_id = getattr(entity, "id", 0)
        # Ensure supergroup/channel ID has -100 prefix in standard format
        if not str(c_id).startswith("-100") and isinstance(entity, Channel):
            c_id = int(f"-100{c_id}")

        title = getattr(entity, "title", None) or getattr(entity, "first_name", "Untitled Channel")
        username = getattr(entity, "username", None)
        access_hash = getattr(entity, "access_hash", None)

        return ChannelInfo(
            channel_id=c_id,
            title=title,
            username=username,
            access_hash=access_hash
        )

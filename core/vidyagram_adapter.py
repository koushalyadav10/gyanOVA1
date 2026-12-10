"""
Vidyagram Source Adapter for Prahaar 4.0 Multi-Source Video Backup Pipeline.

Supports authorized content synchronization through:
1. Official API (when explicitly configured with api_base_url + api_token)
2. Official Webhook (HMAC-SHA256 verified)
3. Owner-authorized course JSON/manifest export
4. Authorized media export URLs
5. Admin-provided media files and metadata

Strictly avoids bypassing DRM, paywalls, CAPTCHAs, or undocumented endpoints.
When no authorized media is available, stores metadata cleanly as 'awaiting_authorized_media'.
"""

import hashlib
import hmac
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from database.db_manager import DatabaseManager
from database.migrations_v5_vidyagram import (
    DEFAULT_VIDYAGRAM_CHANNEL_ID,
    DEFAULT_VIDYAGRAM_COURSE_ID,
    run_migration_v5,
)
from utils.logger import setup_logger

logger = setup_logger("vidyagram_adapter")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sanitize_segment(value: str, fallback: str) -> str:
    cleaned = re.sub(r'[\\/*?:"<>|]+', "_", (value or "").strip())
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    return cleaned or fallback


@dataclass
class VidyagramLectureRecord:
    lecture_id: str
    lecture_title: str
    subject: str = "General"
    chapter: str = "General"
    sequence_index: int = 1
    video_duration: int = 0
    thumbnail_ref: Optional[str] = None
    media_url: Optional[str] = None
    mime_type: str = "video/mp4"
    file_ext: str = ".mp4"
    is_deleted: bool = False
    is_access_denied: bool = False
    access_reason: Optional[str] = None
    raw_metadata: Dict[str, Any] = field(default_factory=dict)

    def fingerprint(self) -> str:
        payload = json.dumps(
            {
                "id": self.lecture_id,
                "title": self.lecture_title,
                "subject": self.subject,
                "chapter": self.chapter,
                "duration": int(self.video_duration or 0),
                "thumb": self.thumbnail_ref or "",
                "media_url": self.media_url or "",
                "deleted": bool(self.is_deleted),
            },
            sort_keys=True,
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()


@dataclass
class VidyagramSyncSummary:
    course_id: str
    status: str
    discovered: int = 0
    queued: int = 0
    awaiting_media: int = 0
    updated: int = 0
    skipped: int = 0
    deleted: int = 0
    message: str = ""


class VidyagramSourceAdapter:
    """Authorized Vidyagram content synchronization and metadata adapter."""

    def __init__(self, db_manager: DatabaseManager):
        self.db = db_manager
        run_migration_v5(self.db.db_path)

    @staticmethod
    def build_s3_key(
        subject: str,
        chapter: str,
        lecture_title: str,
        file_ext: str = ".mp4",
        lecture_id: Optional[str] = None,
    ) -> str:
        """
        Build canonical private S3 key:
        vidyagram/prahaar-4.0/<subject>/<chapter>/<lecture>.<ext>
        """
        safe_subject = _sanitize_segment(subject, "General")
        safe_chapter = _sanitize_segment(chapter, "General")
        safe_title = _sanitize_segment(lecture_title, lecture_id or "lecture")
        ext = (file_ext or ".mp4").strip().lower()
        if not ext.startswith("."):
            ext = f".{ext}"
        if not safe_title.lower().endswith(ext):
            filename = f"{safe_title}{ext}"
        else:
            filename = safe_title
        return f"vidyagram/prahaar-4.0/{safe_subject}/{safe_chapter}/{filename}"

    @staticmethod
    def verify_webhook_signature(raw_body: bytes, signature_header: Optional[str], secret: Optional[str]) -> bool:
        """Constant-time HMAC-SHA256 verification for official webhook payloads."""
        if not secret:
            return False
        if not signature_header:
            return False
        provided = signature_header.strip()
        if provided.lower().startswith("sha256="):
            provided = provided[7:].strip()
        expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
        return hmac.compare_digest(expected.lower(), provided.lower())

    @staticmethod
    def _infer_ext_and_mime(media_url: Optional[str], mime_type: Optional[str]) -> Tuple[str, str]:
        mime = (mime_type or "").strip().lower()
        url_path = (media_url or "").split("?")[0].lower()
        for ext, default_mime in (
            (".mp4", "video/mp4"),
            (".mkv", "video/x-matroska"),
            (".webm", "video/webm"),
            (".mov", "video/quicktime"),
            (".m4v", "video/x-m4v"),
            (".pdf", "application/pdf"),
        ):
            if url_path.endswith(ext):
                return ext, mime or default_mime
        if "pdf" in mime:
            return ".pdf", mime
        if "webm" in mime:
            return ".webm", mime
        if "matroska" in mime:
            return ".mkv", mime
        return ".mp4", mime or "video/mp4"

    def parse_course_payload(
        self,
        payload: Dict[str, Any],
        default_course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID,
    ) -> Tuple[str, str, List[VidyagramLectureRecord]]:
        """
        Parse official API, webhook, or owner-exported course JSON into normalized records.
        Supports:
          - {course_id, course_name, subjects: [{name, chapters: [{name, lectures: [...]}]}]}
          - {course_id, course_name, lectures: [...]}
          - {event, lecture: {...}}
        """
        data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
        course_id = str(data.get("course_id") or payload.get("course_id") or default_course_id).strip()
        course_name = str(data.get("course_name") or payload.get("course_name") or "Prahaar 4.0 (Vidyagram)").strip()

        records: List[VidyagramLectureRecord] = []
        seen_ids = set()

        def _append_lecture(item: Dict[str, Any], subj: str, chap: str, idx: int) -> None:
            lec_id = str(item.get("lecture_id") or item.get("id") or item.get("_id") or "").strip()
            title = str(item.get("lecture_title") or item.get("title") or item.get("name") or "").strip()
            if not lec_id or not title or lec_id in seen_ids:
                return
            seen_ids.add(lec_id)
            media_url = item.get("media_url") or item.get("authorized_url") or item.get("download_url") or item.get("file_path")
            if isinstance(media_url, str):
                media_url = media_url.strip() or None
            ext, mime = self._infer_ext_and_mime(media_url, item.get("mime_type"))
            records.append(
                VidyagramLectureRecord(
                    lecture_id=lec_id,
                    lecture_title=title,
                    subject=str(item.get("subject") or subj or "General").strip(),
                    chapter=str(item.get("chapter") or chap or "General").strip(),
                    sequence_index=int(item.get("sequence_index") or item.get("order") or idx),
                    video_duration=int(item.get("video_duration") or item.get("duration") or item.get("duration_seconds") or 0),
                    thumbnail_ref=item.get("thumbnail_ref") or item.get("thumbnail") or item.get("thumbnail_url"),
                    media_url=media_url,
                    mime_type=mime,
                    file_ext=ext,
                    is_deleted=bool(item.get("is_deleted") or item.get("deleted") or payload.get("event") == "lecture.deleted"),
                    is_access_denied=bool(item.get("is_access_denied") or item.get("access_denied")),
                    access_reason=item.get("access_reason"),
                    raw_metadata=item,
                )
            )

        subjects = data.get("subjects")
        if isinstance(subjects, list):
            for subj_obj in subjects:
                if not isinstance(subj_obj, dict):
                    continue
                subj_name = str(subj_obj.get("name") or subj_obj.get("subject") or "General").strip()
                chapters = subj_obj.get("chapters") or []
                for chap_obj in chapters:
                    if not isinstance(chap_obj, dict):
                        continue
                    chap_name = str(chap_obj.get("name") or chap_obj.get("chapter") or "General").strip()
                    lectures = chap_obj.get("lectures") or chap_obj.get("videos") or []
                    for idx, lec in enumerate(lectures, start=1):
                        if isinstance(lec, dict):
                            _append_lecture(lec, subj_name, chap_name, idx)

        flat_lectures = data.get("lectures") or data.get("items") or []
        if isinstance(flat_lectures, list):
            for idx, lec in enumerate(flat_lectures, start=1):
                if isinstance(lec, dict):
                    _append_lecture(
                        lec,
                        str(lec.get("subject") or "General"),
                        str(lec.get("chapter") or "General"),
                        idx,
                    )

        single = data.get("lecture") or payload.get("lecture")
        if isinstance(single, dict):
            _append_lecture(
                single,
                str(single.get("subject") or "General"),
                str(single.get("chapter") or "General"),
                int(single.get("sequence_index") or 1),
            )

        return course_id, course_name, records

    def _http_json(
        self,
        url: str,
        method: str = "GET",
        body: Optional[Dict[str, Any]] = None,
        api_token: Optional[str] = None,
        timeout: int = 15,
        retries: int = 2,
    ) -> Tuple[Optional[Dict[str, Any]], int, Optional[str]]:
        headers = {
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "Prahaar-LMS-BackupSync/1.0",
        }
        if api_token and api_token.strip():
            headers["Authorization"] = f"Bearer {api_token.strip()}"
        raw_body = json.dumps(body).encode("utf-8") if body is not None else None

        for attempt in range(retries + 1):
            req = urllib.request.Request(url, data=raw_body, headers=headers, method=method)
            try:
                with urllib.request.urlopen(req, timeout=timeout) as resp:
                    parsed = json.loads(resp.read().decode("utf-8", errors="replace"))
                    if not isinstance(parsed, dict):
                        return None, resp.status, "API returned non-object JSON payload."
                    return parsed, resp.status, None
            except urllib.error.HTTPError as he:
                if he.code in (429, 500, 502, 503, 504) and attempt < retries:
                    time.sleep(1.5 * (2 ** attempt))
                    continue
                return None, he.code, f"HTTP {he.code}: {he.reason}"
            except Exception as ex:
                if attempt < retries:
                    time.sleep(1.0 * (2 ** attempt))
                    continue
                return None, 0, f"Request failed: {ex}"
        return None, 0, "Request failed after retries."

    def test_vidyagram_connection(
        self,
        course_id: str,
        api_base_url: Optional[str],
        api_token: Optional[str] = None,
        user_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Test connectivity & authorization against backend.vidyagramar.com/api/courses/by-id-2."""
        if not api_base_url or not api_base_url.strip():
            return {"ok": False, "status_code": 0, "message": "API Base URL is not configured."}
        base = api_base_url.strip().rstrip("/")
        if not base.endswith("/api"):
            api_root = f"{base}/api" if "vidyagramar.com" in base else base
        else:
            api_root = base

        if "vidyagramar.com" in base:
            payload, code, err = self._http_json(
                f"{api_root}/courses/by-id-2",
                method="POST",
                body={"userId": (user_id or "0").strip() or "0", "id": course_id},
                api_token=api_token,
            )
            if not payload:
                return {"ok": False, "status_code": code, "message": err or "Connection failed"}
            data = payload.get("data") or {}
            return {
                "ok": True,
                "status_code": code,
                "course_title": data.get("title") or "Vidyagram Course",
                "recorded_classes": data.get("recordedClassesCount"),
                "live_classes": data.get("liveClassesCount"),
                "has_token": bool(api_token and api_token.strip()),
                "message": payload.get("message") or "Connected to Vidyagram backend API.",
            }

        payload, code, err = self._http_json(
            base if course_id in base else f"{base}/courses/{course_id}",
            method="GET",
            api_token=api_token,
        )
        return {
            "ok": payload is not None,
            "status_code": code,
            "message": "Connected to official API." if payload else (err or "Failed"),
        }

    def discover_vidyagramar_course(
        self,
        course_id: str,
        api_base_url: str,
        api_token: Optional[str] = None,
        user_id: Optional[str] = None,
        max_depth: int = 4,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        Traverse backend.vidyagramar.com/api/courses/{courseId}/folder recursively
        to discover subjects, chapters, and classes with lock/access status.
        """
        base = api_base_url.strip().rstrip("/")
        api_root = base if base.endswith("/api") else f"{base}/api"
        uid = (user_id or "0").strip() or "0"

        course_meta, code, err = self._http_json(
            f"{api_root}/courses/by-id-2",
            method="POST",
            body={"userId": uid, "id": course_id},
            api_token=api_token,
        )
        course_name = ((course_meta or {}).get("data") or {}).get("title") or "Prahaar 4.0 (Vidyagram)"

        lectures: List[Dict[str, Any]] = []
        visited_paths = set()

        def _walk(path_list: List[str], inherited_locked: bool, depth: int) -> Optional[str]:
            if depth > max_depth:
                return None
            key = tuple(path_list)
            if key in visited_paths:
                return None
            visited_paths.add(key)

            params = {"userId": uid}
            if path_list:
                params["path"] = json.dumps(path_list, ensure_ascii=False)
            qs = urllib.parse.urlencode(params)
            url = f"{api_root}/courses/{course_id}/folder?{qs}"

            resp, f_code, f_err = self._http_json(url, method="GET", api_token=api_token)
            if resp is None:
                if f_code in (401, 403):
                    return f"Authentication required or expired ({f_err}). Please update your Vidyagram Bearer token."
                return f_err

            data = resp.get("data") or {}
            classes = data.get("classes") or []
            subj = path_list[0] if len(path_list) >= 1 else "General"
            chap = path_list[1] if len(path_list) >= 2 else "General"

            for idx, cls in enumerate(classes, start=1):
                if not isinstance(cls, dict):
                    continue
                class_id = str(cls.get("classId") or cls.get("_id") or "").strip()
                title = str(cls.get("title") or "").strip()
                if not class_id or not title:
                    continue
                is_free = bool(cls.get("isFree"))
                accessible = (not inherited_locked) or is_free
                raw_mc = cls.get("mainCategory")
                raw_cat = cls.get("category") or cls.get("topic")
                mc_name = raw_mc.get("mainCategoryName") if isinstance(raw_mc, dict) else (raw_mc if isinstance(raw_mc, str) else None)
                cat_name = raw_cat.get("categoryName") if isinstance(raw_cat, dict) else (raw_cat if isinstance(raw_cat, str) else None)
                resolved_subj = (subj if subj and subj != "General" else None) or mc_name or "General"
                resolved_chap = (chap if chap and chap != "General" else None) or cat_name or "General"
                lectures.append(
                    {
                        "lecture_id": class_id,
                        "lecture_title": title,
                        "subject": str(resolved_subj).strip(),
                        "chapter": str(resolved_chap).strip(),
                        "sequence_index": int(cls.get("priority") or idx),
                        "video_duration": int(cls.get("duration") or 0),
                        "thumbnail_ref": cls.get("image"),
                        "media_url": f"vidyagram://class/{class_id}" if accessible else None,
                        "mime_type": "video/mp4",
                        "is_access_denied": not accessible,
                        "access_reason": None if accessible else "Locked: lecture requires active course purchase or unlocked access.",
                    }
                )

            folders = sorted(
                [f for f in (data.get("folders") or []) if isinstance(f, dict)],
                key=lambda x: int(x.get("position") or 0),
            )
            for folder in folders:
                fname = str(folder.get("name") or "").strip()
                if not fname:
                    continue
                f_locked = inherited_locked or bool(folder.get("locked"))
                time.sleep(0.15)  # Polite rate limiting
                walk_err = _walk(path_list + [fname], f_locked, depth + 1)
                if walk_err and not lectures:
                    return walk_err
            return None

        walk_err = _walk([], False, 0)
        if walk_err and not lectures:
            return None, walk_err

        return {
            "course_id": course_id,
            "course_name": course_name,
            "is_full_sync": True,
            "lectures": lectures,
        }, None

    def fetch_from_official_api(
        self,
        course_id: str,
        api_base_url: Optional[str],
        api_token: Optional[str] = None,
        user_id: Optional[str] = None,
        timeout: int = 15,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        Fetch course metadata from an explicitly configured Vidyagram API endpoint.
        Returns (payload_dict, error_message). Never scrapes or bypasses auth/DRM.
        """
        if not api_base_url or not api_base_url.strip():
            return None, "No official Vidyagram API endpoint configured; awaiting authorized manifest, webhook, or media export."

        if "vidyagramar.com" in api_base_url:
            return self.discover_vidyagramar_course(
                course_id=course_id,
                api_base_url=api_base_url,
                api_token=api_token,
                user_id=user_id,
            )

        base = api_base_url.strip().rstrip("/")
        url = base if course_id in base else f"{base}/courses/{course_id}"
        payload, _, err = self._http_json(url, method="GET", api_token=api_token, timeout=timeout)
        return payload, err

    def sync_course_manifest(
        self,
        payload: Dict[str, Any],
        trigger_type: str = "manifest",
        is_full_sync: bool = True,
        default_course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID,
    ) -> VidyagramSyncSummary:
        """
        Transactionally synchronize parsed lectures into vidyagram_lectures and record audit log.
        """
        course_id, course_name, records = self.parse_course_payload(payload, default_course_id=default_course_id)
        now = _utc_now_iso()
        conn = self.db._get_connection()
        cur = conn.cursor()

        try:
            conn.execute("BEGIN IMMEDIATE;")
            src_row = cur.execute(
                "SELECT id, prahaar_channel_id FROM vidyagram_sources WHERE course_id = ? LIMIT 1",
                (course_id,),
            ).fetchone()

            if not src_row:
                cur.execute(
                    """
                    INSERT INTO vidyagram_sources (
                        source_type, course_id, course_name, prahaar_channel_id,
                        sync_interval_seconds, is_enabled, is_paused,
                        last_sync_at, last_sync_status, created_at, updated_at
                    ) VALUES ('vidyagram', ?, ?, ?, 900, 1, 0, ?, 'running', ?, ?);
                    """,
                    (course_id, course_name, DEFAULT_VIDYAGRAM_CHANNEL_ID, now, now, now),
                )
                source_id = cur.lastrowid
                channel_id = DEFAULT_VIDYAGRAM_CHANNEL_ID
            else:
                source_id = int(src_row[0])
                channel_id = int(src_row[1] or DEFAULT_VIDYAGRAM_CHANNEL_ID)
                cur.execute(
                    "UPDATE vidyagram_sources SET course_name = ?, updated_at = ? WHERE id = ?",
                    (course_name, now, source_id),
                )

            cur.execute(
                "INSERT OR IGNORE INTO channels (channel_id, title) VALUES (?, ?)",
                (channel_id, f"Vidyagram — {course_name}"),
            )

            summary = VidyagramSyncSummary(course_id=course_id, status="completed", discovered=len(records))
            active_lecture_ids = set()

            for rec in records:
                active_lecture_ids.add(rec.lecture_id)
                fp = rec.fingerprint()
                existing = cur.execute(
                    """
                    SELECT id, import_status, content_fingerprint, is_deleted
                    FROM vidyagram_lectures
                    WHERE course_id = ? AND lecture_id = ?
                    LIMIT 1
                    """,
                    (course_id, rec.lecture_id),
                ).fetchone()

                if rec.is_deleted:
                    if existing:
                        cur.execute(
                            """
                            UPDATE vidyagram_lectures
                            SET is_deleted = 1, sync_timestamp = ?, updated_at = ?
                            WHERE id = ?
                            """,
                            (now, now, existing[0]),
                        )
                        summary.deleted += 1
                    continue

                if rec.is_access_denied:
                    desired_status = "access_denied"
                elif rec.media_url:
                    desired_status = "queued"
                else:
                    desired_status = "awaiting_authorized_media"

                if not existing:
                    cur.execute(
                        """
                        INSERT INTO vidyagram_lectures (
                            source_id, source_type, course_id, course_name,
                            subject, chapter, lecture_id, lecture_title,
                            sequence_index, video_duration, thumbnail_ref,
                            media_url, mime_type, file_ext, content_fingerprint,
                            sync_timestamp, import_status, error_info, prahaar_channel_id,
                            is_deleted, created_at, updated_at
                        ) VALUES (?, 'vidyagram', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
                        """,
                        (
                            source_id, course_id, course_name,
                            rec.subject, rec.chapter, rec.lecture_id, rec.lecture_title,
                            rec.sequence_index, rec.video_duration, rec.thumbnail_ref,
                            rec.media_url, rec.mime_type, rec.file_ext, fp,
                            now, desired_status, rec.access_reason if rec.is_access_denied else None,
                            channel_id, now, now,
                        ),
                    )
                    if desired_status == "queued":
                        summary.queued += 1
                    else:
                        summary.awaiting_media += 1
                else:
                    lec_pk, prev_status, prev_fp, prev_deleted = existing
                    if prev_fp == fp and not prev_deleted:
                        # Already discovered/processed and unchanged
                        if prev_status == "awaiting_authorized_media" and rec.media_url:
                            cur.execute(
                                """
                                UPDATE vidyagram_lectures
                                SET media_url = ?, import_status = 'queued', sync_timestamp = ?, updated_at = ?
                                WHERE id = ?
                                """,
                                (rec.media_url, now, now, lec_pk),
                            )
                            summary.queued += 1
                        else:
                            cur.execute(
                                "UPDATE vidyagram_lectures SET sync_timestamp = ? WHERE id = ?",
                                (now, lec_pk),
                            )
                            summary.skipped += 1
                    else:
                        # Metadata or authorized media updated
                        next_status = prev_status
                        if rec.is_access_denied:
                            next_status = "access_denied"
                        elif rec.media_url and prev_status in ("awaiting_authorized_media", "discovered", "failed", "access_denied"):
                            next_status = "queued"
                            summary.queued += 1
                        elif not rec.media_url and prev_status in ("discovered",):
                            next_status = "awaiting_authorized_media"
                            summary.awaiting_media += 1
                        else:
                            summary.updated += 1
                        cur.execute(
                            """
                            UPDATE vidyagram_lectures
                            SET course_name = ?, subject = ?, chapter = ?, lecture_title = ?,
                                sequence_index = ?, video_duration = ?, thumbnail_ref = ?,
                                media_url = COALESCE(?, media_url), mime_type = ?, file_ext = ?,
                                content_fingerprint = ?, import_status = ?, sync_timestamp = ?,
                                is_deleted = 0, error_info = NULL, updated_at = ?
                            WHERE id = ?
                            """,
                            (
                                course_name, rec.subject, rec.chapter, rec.lecture_title,
                                rec.sequence_index, rec.video_duration, rec.thumbnail_ref,
                                rec.media_url, rec.mime_type, rec.file_ext,
                                fp, next_status, now, now, lec_pk,
                            ),
                        )

            if is_full_sync and active_lecture_ids:
                placeholders = ",".join("?" for _ in active_lecture_ids)
                cur.execute(
                    f"""
                    UPDATE vidyagram_lectures
                    SET is_deleted = 1, sync_timestamp = ?, updated_at = ?
                    WHERE course_id = ? AND is_deleted = 0 AND lecture_id NOT IN ({placeholders})
                    """,
                    [now, now, course_id, *sorted(active_lecture_ids)],
                )
                summary.deleted += cur.rowcount

            sync_status = "completed"
            if summary.discovered > 0 and summary.queued == 0 and summary.awaiting_media > 0:
                sync_status = "awaiting_authorized_media"
            summary.status = sync_status
            summary.message = (
                f"Discovered={summary.discovered}, Queued={summary.queued}, "
                f"AwaitingMedia={summary.awaiting_media}, Updated={summary.updated}, "
                f"Skipped={summary.skipped}, Deleted={summary.deleted}"
            )

            cur.execute(
                """
                UPDATE vidyagram_sources
                SET last_sync_at = ?, last_sync_status = ?, last_error = NULL, updated_at = ?
                WHERE id = ?
                """,
                (now, sync_status, now, source_id),
            )
            cur.execute(
                """
                INSERT INTO vidyagram_sync_logs (
                    source_id, course_id, trigger_type, status,
                    discovered_count, queued_count, skipped_count,
                    message, started_at, completed_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    source_id, course_id, trigger_type, sync_status,
                    summary.discovered, summary.queued, summary.skipped,
                    summary.message, now, now,
                ),
            )
            conn.commit()
            logger.info(f"Vidyagram sync [{trigger_type}] for {course_id}: {summary.message}")
            return summary
        except Exception as ex:
            conn.rollback()
            logger.error(f"Vidyagram sync failed for {course_id}: {ex}")
            raise

    def import_authorized_media(
        self,
        course_id: str,
        lecture_id: str,
        media_location: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Register an admin-provided media file or authorized URL and queue it for backup."""
        meta = dict(metadata or {})
        meta["lecture_id"] = lecture_id
        meta["lecture_title"] = meta.get("lecture_title") or meta.get("title") or lecture_id
        meta["media_url"] = media_location
        summary = self.sync_course_manifest(
            {"course_id": course_id, "lectures": [meta]},
            trigger_type="upload",
            is_full_sync=False,
            default_course_id=course_id,
        )
        return {
            "course_id": course_id,
            "lecture_id": lecture_id,
            "queued": summary.queued,
            "status": summary.status,
            "message": summary.message,
        }

    def record_sync_note(self, course_id: str, trigger_type: str, status: str, message: str) -> None:
        now = _utc_now_iso()
        conn = self.db._get_connection()
        cur = conn.cursor()
        src = cur.execute("SELECT id FROM vidyagram_sources WHERE course_id = ? LIMIT 1", (course_id,)).fetchone()
        src_id = int(src[0]) if src else None
        if src_id:
            cur.execute(
                "UPDATE vidyagram_sources SET last_sync_at = ?, last_sync_status = ?, last_error = ?, updated_at = ? WHERE id = ?",
                (now, status, message if status == "failed" else None, now, src_id),
            )
        cur.execute(
            """
            INSERT INTO vidyagram_sync_logs (
                source_id, course_id, trigger_type, status, message, started_at, completed_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (src_id, course_id, trigger_type, status, message, now, now),
        )
        conn.commit()

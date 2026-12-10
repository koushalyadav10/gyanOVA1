"""
Vidyagram Backup Worker for Prahaar 4.0 Multi-Source Video Backup Pipeline.

Processes queued Vidyagram lectures:
- Downloads or reads authorized media files
- Validates file integrity and computes SHA-256 content hash
- Detects content duplicates before S3 upload
- Uploads via existing S3VaultManager multipart upload (private objects only)
- Verifies S3 object via head_object (ContentLength + SHA-256 metadata)
- Publishes verified lectures into Prahaar's videos + backup_jobs tables
- Handles exponential retries and interrupted-upload recovery
"""

import json
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from cloud.s3_vault import S3VaultManager, s3_vault as default_s3_vault
from core.stream_engine import is_video_stream_active
from core.vidyagram_adapter import VidyagramSourceAdapter
from database.db_manager import DatabaseManager
from database.migrations_v5_vidyagram import (
    DEFAULT_VIDYAGRAM_CHANNEL_ID,
    VIDYAGRAM_MESSAGE_ID_BASE,
    run_migration_v5,
)
from utils.logger import setup_logger

logger = setup_logger("vidyagram_worker")

TEMP_VIDYAGRAM_DIR = Path("cache/vidyagram_temp")
TEMP_VIDYAGRAM_DIR.mkdir(parents=True, exist_ok=True)
MIN_FREE_DISK_BYTES = 1 * 1024 * 1024 * 1024  # 1.0 GB safety threshold


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_now_iso() -> str:
    return _utc_now().isoformat()


class VidyagramBackupWorker:
    """Autonomous background worker for Vidyagram -> S3 -> Prahaar LMS publishing."""

    def __init__(
        self,
        db_manager: DatabaseManager,
        vault: Optional[S3VaultManager] = None,
    ):
        self.db = db_manager
        self.vault = vault or default_s3_vault
        run_migration_v5(self.db.db_path)
        self.is_running = False
        self.is_paused = False
        self._worker_thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._active_job: Optional[Dict[str, Any]] = None

    def start(self) -> None:
        if self.is_running:
            return
        self._reset_orphaned_jobs()
        self._stop_event.clear()
        self.is_running = True
        self.is_paused = False
        self._worker_thread = threading.Thread(
            target=self._run_loop, name="VidyagramBackupWorkerLoop", daemon=True
        )
        self._worker_thread.start()
        logger.info("Vidyagram Backup Worker started.")

    def stop(self) -> None:
        self.is_running = False
        self._stop_event.set()
        logger.info("Vidyagram Backup Worker stopped.")

    def pause(self) -> None:
        self.is_paused = True
        logger.info("Vidyagram Backup Worker paused.")

    def resume(self) -> None:
        self.is_paused = False
        logger.info("Vidyagram Backup Worker resumed.")

    def get_status(self) -> Dict[str, Any]:
        return {
            "is_running": self.is_running,
            "is_paused": self.is_paused,
            "active_job": self._active_job,
        }

    def _reset_orphaned_jobs(self) -> int:
        """Recover lectures left in 'processing' or 'uploaded' after a crash/restart."""
        conn = self.db._get_connection()
        cur = conn.cursor()
        now = _utc_now_iso()
        cur.execute(
            """
            UPDATE vidyagram_lectures
            SET import_status = 'queued', updated_at = ?
            WHERE import_status IN ('processing', 'uploaded') AND is_deleted = 0
            """,
            (now,),
        )
        reset_count = cur.rowcount
        conn.commit()
        for tmp in TEMP_VIDYAGRAM_DIR.glob("*.tmp"):
            try:
                tmp.unlink()
            except Exception:
                pass
        if reset_count > 0:
            logger.info(f"Recovered {reset_count} interrupted Vidyagram jobs back to 'queued'.")
        return reset_count

    def retry_failed(self, course_id: Optional[str] = None) -> int:
        conn = self.db._get_connection()
        cur = conn.cursor()
        now = _utc_now_iso()
        if course_id:
            cur.execute(
                """
                UPDATE vidyagram_lectures
                SET import_status = 'queued', attempt_count = 0, next_retry_at = NULL,
                    error_info = NULL, updated_at = ?
                WHERE course_id = ? AND import_status = 'failed' AND media_url IS NOT NULL AND is_deleted = 0
                """,
                (now, course_id),
            )
        else:
            cur.execute(
                """
                UPDATE vidyagram_lectures
                SET import_status = 'queued', attempt_count = 0, next_retry_at = NULL,
                    error_info = NULL, updated_at = ?
                WHERE import_status = 'failed' AND media_url IS NOT NULL AND is_deleted = 0
                """,
                (now,),
            )
        count = cur.rowcount
        conn.commit()
        return count

    def _run_loop(self) -> None:
        while self.is_running and not self._stop_event.is_set():
            try:
                if self.is_paused:
                    self._stop_event.wait(timeout=3.0)
                    continue
                if is_video_stream_active():
                    self._stop_event.wait(timeout=2.0)
                    continue
                try:
                    free_bytes = shutil.disk_usage(str(TEMP_VIDYAGRAM_DIR)).free
                    if free_bytes < MIN_FREE_DISK_BYTES:
                        logger.warning("Low disk space; Vidyagram worker yielding.")
                        self._stop_event.wait(timeout=20.0)
                        continue
                except Exception:
                    pass

                worked = self.process_next_job()
                if not worked:
                    self._stop_event.wait(timeout=5.0)
            except Exception as ex:
                logger.error(f"VidyagramBackupWorker loop error: {ex}")
                self._stop_event.wait(timeout=5.0)

    def _fetch_next_job(self) -> Optional[Dict[str, Any]]:
        conn = self.db._get_connection()
        now = _utc_now_iso()
        row = conn.execute(
            """
            SELECT id, source_id, course_id, course_name, subject, chapter,
                   lecture_id, lecture_title, sequence_index, video_duration,
                   thumbnail_ref, media_url, mime_type, file_ext, attempt_count,
                   max_attempts, prahaar_channel_id
            FROM vidyagram_lectures
            WHERE is_deleted = 0
              AND media_url IS NOT NULL
              AND (
                  import_status = 'queued'
                  OR (
                      import_status = 'failed'
                      AND attempt_count < max_attempts
                      AND (next_retry_at IS NULL OR next_retry_at <= ?)
                  )
              )
            ORDER BY
                CASE WHEN import_status = 'queued' THEN 0 ELSE 1 END,
                sequence_index ASC,
                id ASC
            LIMIT 1
            """,
            (now,),
        ).fetchone()
        if not row:
            return None
        keys = (
            "id", "source_id", "course_id", "course_name", "subject", "chapter",
            "lecture_id", "lecture_title", "sequence_index", "video_duration",
            "thumbnail_ref", "media_url", "mime_type", "file_ext", "attempt_count",
            "max_attempts", "prahaar_channel_id",
        )
        return dict(zip(keys, row))

    def process_next_job(self) -> bool:
        """Fetch and process one queued/retryable Vidyagram lecture. Returns True if a job ran."""
        job = self._fetch_next_job()
        if not job:
            return False
        self._process_job(job)
        return True

    def _resolve_vidyagram_playback_url(self, class_id: str, course_id: str) -> str:
        """Resolve short-lived authorized playback URL just-in-time from Vidyagram backend."""
        conn = self.db._get_connection()
        row = conn.execute(
            "SELECT api_base_url, api_token_enc FROM vidyagram_sources WHERE course_id = ? LIMIT 1",
            (course_id,),
        ).fetchone()
        api_base = (row[0] if row and row[0] else "https://backend.vidyagramar.com").strip().rstrip("/")
        api_token = row[1] if row else None
        if not api_token or not api_token.strip():
            raise PermissionError("Vidyagram Bearer token is not configured for playback acquisition.")

        api_root = api_base if api_base.endswith("/api") else f"{api_base}/api"
        url = f"{api_root}/classes/{class_id}/playback"
        req = urllib.request.Request(
            url,
            headers={
                "Accept": "application/json",
                "Authorization": f"Bearer {api_token.strip()}",
                "User-Agent": "Prahaar-LMS-BackupWorker/1.0",
            },
            method="GET",
        )
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                parsed = json.loads(resp.read().decode("utf-8", errors="replace"))
        except urllib.error.HTTPError as he:
            if he.code in (401, 403):
                raise PermissionError(f"Access denied by Vidyagram playback API (HTTP {he.code}).")
            raise RuntimeError(f"Playback API HTTP {he.code}: {he.reason}")

        playback_url = ((parsed or {}).get("data") or {}).get("url")
        if not playback_url or not isinstance(playback_url, str):
            msg = (parsed or {}).get("msg") or (parsed or {}).get("message") or "Playback URL missing"
            raise PermissionError(f"No authorized playback URL returned: {msg}")
        return playback_url.strip()

    def _download_hls_to_mp4(self, m3u8_url: str, temp_file: Path) -> None:
        """Remux authorized HLS (.m3u8) stream to seekable MP4 via ffmpeg without re-encoding."""
        ffmpeg_bin = shutil.which("ffmpeg")
        if not ffmpeg_bin:
            raise RuntimeError("ffmpeg is required on host to remux HLS (.m3u8) streams into MP4.")
        mp4_tmp = temp_file.with_suffix(".mp4")
        cmd = [
            ffmpeg_bin,
            "-y",
            "-loglevel", "error",
            "-i", m3u8_url,
            "-c", "copy",
            "-movflags", "+faststart",
            str(mp4_tmp),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if res.returncode != 0 or not mp4_tmp.exists() or mp4_tmp.stat().st_size == 0:
            if mp4_tmp.exists():
                try:
                    mp4_tmp.unlink()
                except Exception:
                    pass
            raise RuntimeError(f"HLS remux failed (exit={res.returncode}).")
        mp4_tmp.replace(temp_file)

    def _acquire_media(self, media_url: str, temp_file: Path, course_id: Optional[str] = None) -> None:
        """Download authorized URL/HLS stream or copy local file into temp_file."""
        raw = media_url.strip()
        if raw.startswith("vidyagram://class/"):
            class_id = raw.split("vidyagram://class/", 1)[1].strip()
            raw = self._resolve_vidyagram_playback_url(class_id, course_id or "")

        if raw.startswith("http://") or raw.startswith("https://"):
            url_path = raw.split("?")[0].lower()
            if url_path.endswith(".m3u8"):
                self._download_hls_to_mp4(raw, temp_file)
                return

            req = urllib.request.Request(
                raw, headers={"User-Agent": "Prahaar-LMS-BackupWorker/1.0"}
            )
            with urllib.request.urlopen(req, timeout=120) as resp, open(temp_file, "wb") as out:
                ct = (resp.headers.get("Content-Type") or "").lower()
                if "text/html" in ct:
                    raise PermissionError("Source returned HTML login/error page instead of media.")
                while True:
                    chunk = resp.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(chunk)
            return

        if raw.startswith("file://"):
            local_path = Path(raw[7:])
        else:
            local_path = Path(raw)

        if not local_path.exists() or not local_path.is_file():
            raise FileNotFoundError(f"Authorized local media not found: {local_path}")
        shutil.copy2(local_path, temp_file)

    @staticmethod
    def _validate_media_file(temp_file: Path, file_ext: str) -> int:
        if not temp_file.exists():
            raise RuntimeError("Temp media file missing after acquisition.")
        size = temp_file.stat().st_size
        if size <= 0:
            raise ValueError("Media file is empty (0 bytes).")
        if file_ext == ".pdf":
            with open(temp_file, "rb") as f:
                header = f.read(5)
            if not header.startswith(b"%PDF-"):
                raise ValueError("Invalid PDF header.")
        return size

    def _publish_to_prahaar(
        self,
        job: Dict[str, Any],
        s3_key: str,
        content_hash: str,
        file_size: int,
    ) -> int:
        """Insert/update verified lecture in Prahaar videos + backup_jobs tables."""
        conn = self.db._get_connection()
        cur = conn.cursor()
        now = _utc_now_iso()
        channel_id = int(job.get("prahaar_channel_id") or DEFAULT_VIDYAGRAM_CHANNEL_ID)
        message_id = VIDYAGRAM_MESSAGE_ID_BASE + int(job["id"])
        safe_title = job["lecture_title"]
        ext = job.get("file_ext") or ".mp4"
        resolved_fn = safe_title if safe_title.lower().endswith(ext) else f"{safe_title}{ext}"

        cur.execute(
            "INSERT OR IGNORE INTO channels (channel_id, title) VALUES (?, ?)",
            (channel_id, f"Vidyagram — {job['course_name']}"),
        )

        cur.execute(
            """
            INSERT INTO videos (
                channel_id, message_id, message_date, original_caption, original_filename,
                mime_type, file_size, duration_seconds, subject, chapter, sequence_index,
                resolved_filename, download_status, downloaded_bytes, download_timestamp,
                is_classified, confidence_score, is_new
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?, ?, 1, 1.0, 1)
            ON CONFLICT(channel_id, message_id) DO UPDATE SET
                original_caption = excluded.original_caption,
                original_filename = excluded.original_filename,
                mime_type = excluded.mime_type,
                file_size = excluded.file_size,
                duration_seconds = excluded.duration_seconds,
                subject = excluded.subject,
                chapter = excluded.chapter,
                sequence_index = excluded.sequence_index,
                resolved_filename = excluded.resolved_filename,
                download_status = 'completed',
                downloaded_bytes = excluded.downloaded_bytes,
                download_timestamp = excluded.download_timestamp
            """,
            (
                channel_id, message_id, now, safe_title, resolved_fn,
                job.get("mime_type") or "video/mp4", file_size,
                int(job.get("video_duration") or 0),
                job["subject"], job["chapter"], int(job.get("sequence_index") or 1),
                resolved_fn, file_size, now,
            ),
        )

        cur.execute(
            """
            INSERT INTO backup_jobs (
                channel_id, message_id, job_type, status, file_size, bytes_processed,
                s3_key, sha256_hash, completed_at, created_at, updated_at
            ) VALUES (?, ?, 'vidyagram_backup', 'completed', ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(channel_id, message_id) DO UPDATE SET
                file_size = excluded.file_size,
                status = 'completed',
                bytes_processed = excluded.bytes_processed,
                s3_key = excluded.s3_key,
                sha256_hash = excluded.sha256_hash,
                completed_at = excluded.completed_at,
                updated_at = excluded.updated_at,
                error_message = NULL
            """,
            (
                channel_id, message_id, file_size, file_size,
                s3_key, content_hash, now, now, now,
            ),
        )
        conn.commit()
        return message_id

    def _process_job(self, job: Dict[str, Any]) -> None:
        lec_pk = int(job["id"])
        conn = self.db._get_connection()
        now = _utc_now_iso()
        temp_file = TEMP_VIDYAGRAM_DIR / f"vg_{lec_pk}_{job['lecture_id']}.tmp"

        self._active_job = {
            "id": lec_pk,
            "lecture_id": job["lecture_id"],
            "lecture_title": job["lecture_title"],
            "subject": job["subject"],
            "chapter": job["chapter"],
            "status": "processing",
        }

        conn.execute(
            "UPDATE vidyagram_lectures SET import_status = 'processing', error_info = NULL, updated_at = ? WHERE id = ?",
            (now, lec_pk),
        )
        conn.commit()

        try:
            # 1. Acquire authorized media
            self._acquire_media(job["media_url"], temp_file, course_id=job.get("course_id"))
            file_size = self._validate_media_file(temp_file, job.get("file_ext") or ".mp4")
            content_hash = self.vault.compute_sha256(temp_file)

            # 2. Content-hash duplicate detection
            dup_row = conn.execute(
                """
                SELECT id, s3_key, prahaar_message_id
                FROM vidyagram_lectures
                WHERE content_hash = ?
                  AND id != ?
                  AND import_status IN ('verified', 'published')
                  AND s3_key IS NOT NULL
                  AND is_deleted = 0
                LIMIT 1
                """,
                (content_hash, lec_pk),
            ).fetchone()

            if dup_row and self.vault.exists(dup_row[1]):
                existing_s3_key = dup_row[1]
                conn.execute(
                    """
                    UPDATE vidyagram_lectures
                    SET s3_key = ?, file_size = ?, content_hash = ?,
                        import_status = 'duplicate', backup_timestamp = ?, updated_at = ?
                    WHERE id = ?
                    """,
                    (existing_s3_key, file_size, content_hash, _utc_now_iso(), _utc_now_iso(), lec_pk),
                )
                conn.commit()
                logger.info(
                    f"Duplicate content detected for Vidyagram lecture {job['lecture_id']} "
                    f"(matches lecture #{dup_row[0]}, s3_key={existing_s3_key})."
                )
                return

            # 3. Build private S3 key & upload if not already verified
            s3_key = VidyagramSourceAdapter.build_s3_key(
                subject=job["subject"],
                chapter=job["chapter"],
                lecture_title=job["lecture_title"],
                file_ext=job.get("file_ext") or ".mp4",
                lecture_id=job["lecture_id"],
            )

            already_ok = self.vault.exists(s3_key) and self.vault.verify_uploaded_object(
                s3_key, file_size, content_hash
            )
            if not already_ok:
                self._active_job["status"] = "uploading"
                upload_ok, uploaded_hash, uploaded_size = self.vault.upload_file_multipart(
                    source_path=temp_file,
                    key=s3_key,
                    content_type=job.get("mime_type") or "video/mp4",
                )
                if not upload_ok:
                    raise RuntimeError(f"S3 multipart upload failed for {s3_key}")
                content_hash = uploaded_hash or content_hash
                file_size = uploaded_size or file_size

            conn.execute(
                """
                UPDATE vidyagram_lectures
                SET s3_key = ?, file_size = ?, content_hash = ?,
                    import_status = 'uploaded', updated_at = ?
                WHERE id = ?
                """,
                (s3_key, file_size, content_hash, _utc_now_iso(), lec_pk),
            )
            conn.commit()

            # 4. Strict S3 verification before marking backed up / published
            self._active_job["status"] = "verifying"
            if not self.vault.verify_uploaded_object(s3_key, file_size, content_hash):
                raise RuntimeError(f"S3 head_object verification failed for {s3_key}")

            verified_at = _utc_now_iso()
            conn.execute(
                """
                UPDATE vidyagram_lectures
                SET import_status = 'verified', backup_timestamp = ?, updated_at = ?
                WHERE id = ?
                """,
                (verified_at, verified_at, lec_pk),
            )
            conn.commit()

            # 5. Publish to Prahaar LMS tables
            prahaar_msg_id = self._publish_to_prahaar(job, s3_key, content_hash, file_size)
            conn.execute(
                """
                UPDATE vidyagram_lectures
                SET import_status = 'published', prahaar_message_id = ?, updated_at = ?
                WHERE id = ?
                """,
                (prahaar_msg_id, _utc_now_iso(), lec_pk),
            )
            conn.commit()
            logger.info(
                f"Vidyagram lecture '{job['lecture_title']}' verified & published -> "
                f"s3://{self.vault.bucket}/{s3_key} (msg_id={prahaar_msg_id})"
            )

        except PermissionError as pe:
            err = str(pe) or "Access denied"
            conn.execute(
                """
                UPDATE vidyagram_lectures
                SET import_status = 'access_denied',
                    error_info = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (err, _utc_now_iso(), lec_pk),
            )
            conn.commit()
            logger.warning(f"Vidyagram lecture '{job['lecture_title']}' access_denied: {err}")

        except Exception as ex:
            err = str(ex) or repr(ex)
            attempt = int(job.get("attempt_count") or 0) + 1
            delay = min(15 * (2 ** (attempt - 1)), 300)
            next_retry = (_utc_now() + timedelta(seconds=delay)).isoformat()
            conn.execute(
                """
                UPDATE vidyagram_lectures
                SET import_status = 'failed',
                    attempt_count = ?,
                    next_retry_at = ?,
                    error_info = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (attempt, next_retry, err, _utc_now_iso(), lec_pk),
            )
            conn.commit()
            logger.error(
                f"Vidyagram lecture '{job['lecture_title']}' failed (attempt {attempt}): {err}"
            )
        finally:
            self._active_job = None
            if temp_file.exists():
                try:
                    temp_file.unlink()
                except Exception:
                    pass

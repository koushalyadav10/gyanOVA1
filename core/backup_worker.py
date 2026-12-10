"""
Automated Telegram-to-AWS S3 Background Backup Worker for Prahaar 4.0 LMS.
Monitors authorized channels, downloads media sequentially with disk/RAM safety guards,
uploads to permanent S3 Cloud Vault with SHA-256 verification, and triggers chapter completion alerts.
"""

import os
import shutil
import time
import threading
from pathlib import Path
from typing import Optional, Dict, Any
from telethon.errors import FloodWaitError

from config.settings import settings
from database.db_manager import DatabaseManager
from core.telegram_client import TelegramAuthManager, telegram_auth, _async_bridge
from core.stream_engine import is_video_stream_active
from cloud.s3_vault import s3_vault
from cloud.notifier import notifier
from core.chapter_exporter import ChapterExporter
from utils.logger import setup_logger

logger = setup_logger("backup_worker")

TEMP_BACKUP_DIR = Path("cache/temp_backups")
TEMP_BACKUP_DIR.mkdir(parents=True, exist_ok=True)

# Minimum 2.0 GB free disk required on host before starting a download
MIN_FREE_DISK_BYTES = 2 * 1024 * 1024 * 1024


class BackupWorker:
    """Autonomous background worker executing resilient Telegram -> S3 backup pipeline."""

    def __init__(self, db_manager: DatabaseManager, auth_manager: Optional[TelegramAuthManager] = None):
        self.db = db_manager
        self.auth_manager = auth_manager or telegram_auth
        self.exporter = ChapterExporter(db_manager)
        self.is_running = False
        self.is_paused = False
        self._worker_thread: Optional[threading.Thread] = None
        self._active_job: Optional[Dict[str, Any]] = None

    def start(self):
        """Starts the background worker thread."""
        if self.is_running:
            return
        self._reset_orphaned_jobs()
        self.is_running = True
        self.is_paused = False
        self._worker_thread = threading.Thread(target=self._run_loop, name="BackupWorkerLoop", daemon=True)
        self._worker_thread.start()
        logger.info("Automated Telegram-to-S3 Backup Worker started.")

    def _reset_orphaned_jobs(self):
        """Self-healing: Resets any jobs stuck in 'downloading' or 'uploading' from a previous interrupted run back to 'pending' and purges stale .tmp files."""
        try:
            conn = self.db._get_connection()
            cur = conn.cursor()
            cur.execute("""
                UPDATE backup_jobs 
                SET status = 'pending', bytes_processed = 0 
                WHERE status IN ('downloading', 'uploading');
            """)
            conn.commit()
            if cur.rowcount > 0:
                logger.info(f"Self-Healing: Reset {cur.rowcount} interrupted jobs back to 'pending' queue for clean retry.")
            # Purge any orphaned .tmp files left behind from interrupted runs
            for tmp in TEMP_BACKUP_DIR.glob("*.tmp"):
                try:
                    tmp.unlink()
                except Exception:
                    pass
        except Exception as e:
            logger.warning(f"Note resetting orphaned jobs: {e}")

    def stop(self):
        """Stops the worker cleanly."""
        self.is_running = False
        logger.info("Stopping Backup Worker...")

    def pause(self):
        self.is_paused = True
        logger.info("Backup Worker paused by user.")

    def resume(self):
        self.is_paused = False
        logger.info("Backup Worker resumed.")

    def get_status(self) -> Dict[str, Any]:
        """Returns live status of the backup pipeline."""
        return {
            "is_running": self.is_running,
            "is_paused": self.is_paused,
            "active_job": self._active_job
        }

    def _run_loop(self):
        """Main daemon processing loop."""
        while self.is_running:
            try:
                if self.is_paused:
                    time.sleep(3)
                    continue

                # 0. User Streaming Priority Check
                if is_video_stream_active():
                    logger.debug("User actively streaming/reading in LMS. Yielding connection priority.")
                    time.sleep(2)
                    continue

                # 1. Disk Space Safety Guard
                total_b, used_b, free_b = shutil.disk_usage(str(TEMP_BACKUP_DIR))
                if free_b < MIN_FREE_DISK_BYTES:
                    logger.warning(
                        f"Host disk low ({free_b / (1024*1024):.0f} MB free < 2048 MB required). "
                        f"Pausing downloads for 60 seconds to prevent disk overflow."
                    )
                    time.sleep(60)
                    continue

                # 2. Get next pending job from SQLite queue
                job = self.db.get_next_backup_job()
                if not job:
                    # No pending jobs, sleep before checking again
                    time.sleep(8)
                    continue

                self._process_single_job(job)
                # Gentle cooldown between files to prevent Telegram FloodWait & stay within AWS Free Tier burst limits
                time.sleep(6)

            except Exception as e:
                logger.error(f"Error in backup worker daemon loop: {e}", exc_info=True)
                time.sleep(5)

    def _process_single_job(self, job: Dict[str, Any]):
        """Processes one backup job: Check -> Download -> Hash -> Upload -> Verify -> Purge -> Notify."""
        job_id = job["id"]
        channel_id = job["channel_id"]
        message_id = job["message_id"]
        expected_size = job["file_size"] or 0
        raw_fn = job.get("resolved_filename") or job.get("original_filename") or f"file_{message_id}"
        subject = job.get("subject") or "General"
        chapter = job.get("chapter") or "General"
        mime_type = job.get("mime_type") or "application/octet-stream"
        caption = job.get("original_caption") or ""

        # Construct target S3 Key & isolated S3 Bucket per batch/channel
        target_bucket = s3_vault.get_bucket(channel_id)
        s3_vault.ensure_bucket_exists(target_bucket)
        batch_label = "Selection-3.0" if int(channel_id) == -1004447308942 else "Batch 4.0"
        s3_key = s3_vault.build_s3_key(
            batch=batch_label,
            subject=subject,
            chapter=chapter,
            filename=raw_fn,
            mime_type=mime_type,
            caption=caption
        )

        self._active_job = {
            "job_id": job_id,
            "message_id": message_id,
            "filename": raw_fn,
            "subject": subject,
            "chapter": chapter,
            "file_size": expected_size,
            "status": "starting"
        }

        logger.info(f"Processing backup job #{job_id} (Msg {message_id}): '{raw_fn}' ({expected_size} bytes)")

        # Step 1: Pre-check if already uploaded & verified in S3
        if s3_vault.exists(s3_key, bucket=target_bucket):
            if s3_vault.verify_uploaded_object(s3_key, expected_size, bucket=target_bucket):
                logger.info(f"Asset already verified in S3 vault ({target_bucket}): {s3_key}. Marking completed.")
                self.db.mark_backup_job_completed(job_id, s3_key, "ALREADY_VERIFIED", expected_size)
                self._post_job_success(channel_id, message_id, subject, chapter, raw_fn, expected_size, s3_key, "ALREADY_VERIFIED")
                self._active_job = None
                return

        # Also check legacy key locations (only for Prahaar 4.0 legacy bucket)
        if target_bucket == s3_vault.bucket:
            legacy_key = s3_vault.find_media_key(message_id)
            if legacy_key and s3_vault.verify_uploaded_object(legacy_key, expected_size, bucket=target_bucket):
                logger.info(f"Asset found in legacy S3 key: {legacy_key}. Marking completed.")
                self.db.mark_backup_job_completed(job_id, legacy_key, "LEGACY_VERIFIED", expected_size)
                self._post_job_success(channel_id, message_id, subject, chapter, raw_fn, expected_size, legacy_key, "LEGACY_VERIFIED")
                self._active_job = None
                return

        # Step 1.5: Content-level S3 deduplication guard (videos, PDFs, DPPs, tests)
        try:
            import re as _re
            def _norm_s3_name(s: str) -> str:
                s = (s or "").lower().strip()
                s = _re.sub(r'\.[a-z0-9]{2,4}$', '', s)
                s = _re.sub(r'^\d+\s*[-_.]\s*', '', s)
                s = s.replace('&', ' ')
                s = _re.sub(r'\band\b', ' ', s)
                s = _re.sub(r'[^a-z0-9]+', ' ', s).strip()
                return _re.sub(r'\s+pdf$', '', s).strip()

            cur_nt = _norm_s3_name(raw_fn)
            cur_dur = int(job.get("duration_seconds") or 0)
            is_vid = cur_dur > 0 or str(raw_fn).lower().endswith((".mp4", ".mkv", ".webm"))
            with self.db._get_connection() as _conn:
                _rows = _conn.execute(
                    """
                    SELECT bj.s3_key, bj.sha256_hash, bj.file_size, v.resolved_filename, v.original_filename, v.duration_seconds, v.subject
                    FROM backup_jobs bj
                    JOIN videos v ON v.channel_id = bj.channel_id AND v.message_id = bj.message_id
                    WHERE bj.channel_id = ? AND bj.status = 'completed' AND COALESCE(bj.s3_key, '') != '' AND bj.message_id != ?
                    """,
                    (channel_id, message_id),
                ).fetchall()
            for _r in _rows:
                if (_r["subject"] or "").lower() != (subject or "").lower():
                    continue
                e_nt = _norm_s3_name(_r["resolved_filename"] or _r["original_filename"])
                e_dur = int(_r["duration_seconds"] or 0)
                e_sz = int(_r["file_size"] or 0)
                matched = False
                if is_vid:
                    if cur_nt and e_nt == cur_nt and ((cur_dur > 0 and e_dur > 0 and abs(cur_dur - e_dur) <= 2) or (expected_size > 0 and e_sz == expected_size)):
                        matched = True
                else:
                    if expected_size > 0 and e_sz == expected_size and (not cur_nt or not e_nt or cur_nt == e_nt):
                        matched = True
                if matched and s3_vault.exists(_r["s3_key"], bucket=target_bucket):
                    logger.info(f"Content-matched S3 duplicate avoided (Msg {message_id} -> existing {_r['s3_key']}). Skipping Telegram/S3.")
                    self.db.mark_backup_job_completed(job_id, _r["s3_key"], _r["sha256_hash"] or "DEDUP_VERIFIED", e_sz or expected_size)
                    self._post_job_success(channel_id, message_id, subject, chapter, raw_fn, e_sz or expected_size, _r["s3_key"], _r["sha256_hash"] or "DEDUP_VERIFIED")
                    self._active_job = None
                    return
        except Exception as _dedup_err:
            logger.debug(f"S3 content dedup pre-check skipped: {_dedup_err}")

        # Step 2: Download media from Telegram to temporary disk file
        temp_file = TEMP_BACKUP_DIR / f"{message_id}_{job_id}.tmp"
        self.db.mark_backup_job_started(job_id, str(temp_file))
        self._active_job["status"] = "downloading"

        download_aborted = threading.Event()
        last_progress_ts = [0.0]

        try:
            from core.telegram_client import get_telegram_auth_for_channel
            tg_channel_id = channel_id
            try:
                with self.db._get_connection() as vconn:
                    sr = vconn.execute(
                        "SELECT source_channel_id FROM videos WHERE channel_id = ? AND message_id = ? LIMIT 1",
                        (channel_id, message_id),
                    ).fetchone()
                    if sr and sr[0]:
                        tg_channel_id = int(sr[0])
            except Exception:
                pass

            client = get_telegram_auth_for_channel(tg_channel_id, default=self.auth_manager).ensure_connected(timeout=20.0)
            if not client:
                raise RuntimeError("Telegram client failed to connect.")

            # Resolve Telegram message entity
            msg = None
            async def _get_msg():
                return await client.get_messages(tg_channel_id, ids=message_id)
            msg = _async_bridge.run_coro(_get_msg(), timeout=25.0)

            if not msg or not msg.media:
                raise FileNotFoundError(f"Telegram message {message_id} has no downloadable media.")

            # Progress tracking callback (throttled + safe bandwidth cap for Telegram & AWS Free Tier)
            last_throttle_bytes = [0]
            def _dl_progress(cur, tot):
                if download_aborted.is_set():
                    return
                now_t = time.time()
                if now_t - last_progress_ts[0] >= 2.0 or cur >= tot:
                    last_progress_ts[0] = now_t
                    self.db.update_backup_job_progress(job_id, "downloading", bytes_processed=cur)
                # Gentle rate limit (~3-5 MB/s) so Telegram never triggers flood-wait/account block
                if cur - last_throttle_bytes[0] >= 1024 * 1024:
                    last_throttle_bytes[0] = cur
                    time.sleep(0.22)
                if is_video_stream_active():
                    # Yield CPU and MTProto sockets to user's live streaming/reading
                    time.sleep(0.5)

            async def _download_asset():
                return await client.download_media(
                    msg.media,
                    file=str(temp_file),
                    progress_callback=_dl_progress
                )

            logger.info(f"Downloading Msg {message_id} from Telegram to {temp_file.name}...")
            # 90-minute timeout so even 1.2GB-2GB+ lectures never time out mid-download
            _async_bridge.run_coro(_download_asset(), timeout=5400.0)

            if not temp_file.exists() or temp_file.stat().st_size == 0:
                raise RuntimeError(f"Downloaded temp file is empty or missing: {temp_file}")

            actual_downloaded_size = temp_file.stat().st_size
            logger.info(f"Download complete: {temp_file.name} ({actual_downloaded_size} bytes)")

            # Step 3: Compute streaming SHA-256 Checksum
            self._active_job["status"] = "computing_sha256"
            sha256_hash = s3_vault.compute_sha256(temp_file)
            logger.info(f"Computed SHA-256 for Msg {message_id}: {sha256_hash}")

            # Step 4: Multipart Upload to AWS S3 with SHA-256 metadata
            self._active_job["status"] = "uploading_s3"
            self.db.update_backup_job_progress(job_id, "uploading", bytes_processed=actual_downloaded_size)

            def _ul_progress(bytes_sent):
                pass  # S3 multipart progress tracking

            logger.info(f"Uploading to S3: s3://{target_bucket}/{s3_key}...")
            upload_ok, uploaded_key, _ = s3_vault.upload_file_multipart(
                source_path=temp_file,
                key=s3_key,
                content_type=mime_type,
                progress_callback=_ul_progress,
                bucket=target_bucket
            )

            if not upload_ok:
                raise RuntimeError(f"S3 Multipart upload returned failure for {s3_key}")

            # Step 5: Integrity Verification on AWS S3
            self._active_job["status"] = "verifying_s3"
            if not s3_vault.verify_uploaded_object(s3_key, actual_downloaded_size, sha256_hash, bucket=target_bucket):
                raise RuntimeError(f"S3 object verification failed for {s3_key}")

            # Step 6: CRITICAL DISK SAFETY - Immediately purge local temp file
            try:
                temp_file.unlink()
                logger.info(f"Purged local temporary file: {temp_file.name}")
            except Exception as e:
                logger.warning(f"Note purging temp file {temp_file.name}: {e}")

            # Step 7: Mark job completed in DB and record history
            self.db.mark_backup_job_completed(job_id, s3_key, sha256_hash, actual_downloaded_size)
            self._post_job_success(channel_id, message_id, subject, chapter, raw_fn, actual_downloaded_size, s3_key, sha256_hash)
            logger.info(f"Successfully completed backup of Msg {message_id} -> s3://{s3_vault.bucket}/{s3_key}")

        except FloodWaitError as fe:
            download_aborted.set()
            logger.warning(f"Telegram FloodWait encountered for job #{job_id}: sleeping {fe.seconds} seconds")
            if temp_file.exists():
                try: temp_file.unlink()
                except Exception: pass
            self.db.mark_backup_job_failed(job_id, f"FloodWaitError: {fe.seconds}s", retry_delay_seconds=fe.seconds + 5)
            time.sleep(fe.seconds)

        except Exception as ex:
            download_aborted.set()
            err_str = str(ex) or repr(ex)
            logger.error(f"Backup job #{job_id} failed: {err_str}")
            if temp_file.exists():
                try: temp_file.unlink()
                except Exception: pass
            # Exponential backoff based on attempt_count
            attempt = job.get("attempt_count", 0) + 1
            delay = min(15 * (2 ** (attempt - 1)), 300)
            self.db.mark_backup_job_failed(job_id, err_str, retry_delay_seconds=delay)

        finally:
            self._active_job = None

    def _post_job_success(
        self,
        channel_id: int,
        message_id: int,
        subject: str,
        chapter: str,
        filename: str,
        file_size: int,
        s3_key: str,
        sha256_hash: str
    ):
        """Updates chapter statistics, logs daily history, and triggers completion notification if chapter is complete."""
        # 1. Log in daily history log
        now_iso = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        file_type = s3_vault.categorize_asset(filename)
        self.db.log_backup_history(
            channel_id=channel_id,
            message_id=message_id,
            telegram_date=now_iso,
            detected_at=now_iso,
            download_completed_at=now_iso,
            s3_uploaded_at=now_iso,
            verified_at=now_iso,
            original_filename=filename,
            file_size=file_size,
            file_type=file_type,
            subject=subject,
            chapter=chapter,
            s3_key=s3_key,
            sha256_hash=sha256_hash,
            status="completed"
        )

        # 2. Re-calculate chapter completion status
        ch_stats = self.db.sync_chapter_backup_stats(channel_id, subject, chapter)

        # 3. If chapter is fully completed and notification hasn't been sent:
        if ch_stats.get("status") == "COMPLETED" and not ch_stats.get("notification_sent"):
            logger.info(f"Chapter '{chapter}' ({subject}) reached 100% completion! Sending notification (skipping local ZIP export to preserve disk).")
            try:
                # Skip multi-GB local ZIP creation on small cloud disk so workers never stall or run out of space
                download_token = None

                # Breakdown counts
                items = self.db.get_items_filtered(channel_id=channel_id, subject=subject, chapter=chapter)
                breakdown = {"Videos": 0, "PDFs": 0, "Notes": 0, "DPPs": 0, "Other": 0}
                for it in items:
                    cat = s3_vault.categorize_asset(it.resolved_filename or it.original_filename or "")
                    breakdown[cat] = breakdown.get(cat, 0) + 1

                # Send email notification
                sent = notifier.send_chapter_completed_notification(
                    batch_name="Batch 4.0",
                    subject=subject,
                    chapter_name=chapter,
                    total_files=ch_stats.get("total_files", 0),
                    breakdown=breakdown,
                    total_bytes=ch_stats.get("total_bytes", 0),
                    download_token=download_token
                )

                # Mark notification sent in chapter_backups
                conn = self.db._get_connection()
                cur = conn.cursor()
                cur.execute("""
                    UPDATE chapter_backups
                    SET notification_sent = ?, notification_id = ?
                    WHERE channel_id = ? AND subject = ? AND chapter_name = ?;
                """, (1 if sent else 0, "SES_SENT" if sent else "SES_PENDING_VERIFY", channel_id, subject, chapter))
                conn.commit()

            except Exception as e:
                logger.error(f"Error generating chapter export/notification for '{chapter}': {e}")

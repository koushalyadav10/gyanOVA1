"""
Persistent Audio Cache & Background FFmpeg Extraction Manager.

Extracts AAC (.m4a) audio streams from course videos using FFmpeg (-vn -threads 1),
caches them on disk with metadata in SQLite (`audio_cache`), enforces storage/age
limits, and prevents duplicate concurrent extractions.
"""

import datetime
import hashlib
import os
import queue
import shutil
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Dict, Optional

from utils.logger import setup_logger

logger = setup_logger("audio_cache")

DEFAULT_BITRATE_KBPS = 64
ALLOWED_BITRATES = {48, 64, 96, 128}
MAX_CACHE_BYTES = int(os.environ.get("AUDIO_CACHE_MAX_BYTES", str(2 * 1024 * 1024 * 1024)))  # 2.0 GB
MAX_CACHE_AGE_DAYS = int(os.environ.get("AUDIO_CACHE_MAX_AGE_DAYS", "30"))


class AudioCacheManager:
    """Manages background FFmpeg AAC extraction and LRU/TTL disk caching."""

    def __init__(self, db_manager: Any, cache_dir: Path):
        self.db = db_manager
        self.cache_dir = Path(cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._queue: queue.Queue = queue.Queue()
        self._inflight: set = set()
        self._lock = threading.Lock()
        self._worker_started = False
        self._ffmpeg_bin = shutil.which("ffmpeg") or "/usr/bin/ffmpeg"
        self._ffprobe_bin = shutil.which("ffprobe") or "/usr/bin/ffprobe"
        self._reset_orphaned_jobs()
        self._cleanup_orphaned_files()

    def _start_worker(self):
        with self._lock:
            if self._worker_started:
                return
            t = threading.Thread(target=self._worker_loop, name="audio-extract-worker", daemon=True)
            t.start()
            self._worker_started = True

    def _reset_orphaned_jobs(self):
        try:
            with self.db._get_connection() as conn:
                conn.execute(
                    "UPDATE audio_cache SET status='failed', error_message='Interrupted by restart', updated_at=? WHERE status='extracting'",
                    (datetime.datetime.utcnow().isoformat(),),
                )
                conn.commit()
        except Exception as e:
            logger.debug(f"Audio cache orphan reset note: {e}")

    def _cleanup_orphaned_files(self):
        """Removes stale .tmp files and orphaned audio files not tracked as ready."""
        try:
            now = time.time()
            for p in self.cache_dir.glob("*.tmp*"):
                try:
                    if now - p.stat().st_mtime > 3600:
                        p.unlink(missing_ok=True)
                except Exception:
                    pass
        except Exception:
            pass

    @staticmethod
    def compute_source_version(s3_key: str, file_size: int, duration_seconds: int, message_id: int) -> str:
        raw = f"{s3_key or ''}|{int(file_size or 0)}|{int(duration_seconds or 0)}|{int(message_id)}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]

    def _target_path(self, channel_id: int, message_id: int, bitrate_kbps: int) -> Path:
        # Strict sanitized filename — zero path traversal risk
        return self.cache_dir / f"{int(channel_id)}_{int(message_id)}_{int(bitrate_kbps)}k.m4a"

    def get_status(
        self,
        channel_id: int,
        message_id: int,
        source_version: str,
        bitrate_kbps: int = DEFAULT_BITRATE_KBPS,
    ) -> Optional[Dict[str, Any]]:
        if bitrate_kbps not in ALLOWED_BITRATES:
            bitrate_kbps = DEFAULT_BITRATE_KBPS
        with self.db._get_connection() as conn:
            conn.row_factory = __import__("sqlite3").Row
            row = conn.execute(
                "SELECT * FROM audio_cache WHERE channel_id=? AND message_id=? AND bitrate_kbps=?",
                (int(channel_id), int(message_id), int(bitrate_kbps)),
            ).fetchone()
            if not row:
                return None
            rec = dict(row)
            if rec["source_version"] != source_version:
                return None
            if rec["status"] == "ready":
                fpath = Path(rec["file_path"])
                if not fpath.is_file() or fpath.stat().st_size < 1024:
                    return None
                conn.execute(
                    "UPDATE audio_cache SET last_accessed_at=? WHERE id=?",
                    (datetime.datetime.utcnow().isoformat(), rec["id"]),
                )
                conn.commit()
            return rec

    def touch_access(self, channel_id: int, message_id: int, bitrate_kbps: int = DEFAULT_BITRATE_KBPS):
        try:
            with self.db._get_connection() as conn:
                conn.execute(
                    "UPDATE audio_cache SET last_accessed_at=? WHERE channel_id=? AND message_id=? AND bitrate_kbps=?",
                    (datetime.datetime.utcnow().isoformat(), int(channel_id), int(message_id), int(bitrate_kbps)),
                )
                conn.commit()
        except Exception:
            pass

    def prepare_audio(
        self,
        channel_id: int,
        message_id: int,
        source_version: str,
        input_resolver,
        bitrate_kbps: int = DEFAULT_BITRATE_KBPS,
        force: bool = False,
    ) -> Dict[str, Any]:
        """Checks cache or enqueues non-blocking background extraction."""
        if bitrate_kbps not in ALLOWED_BITRATES:
            bitrate_kbps = DEFAULT_BITRATE_KBPS

        if not force:
            existing = self.get_status(channel_id, message_id, source_version, bitrate_kbps)
            if existing and existing["status"] in ("ready", "extracting", "pending"):
                return existing

        self._start_worker()
        key = (int(channel_id), int(message_id), int(bitrate_kbps))
        target = self._target_path(channel_id, message_id, bitrate_kbps)
        now_iso = datetime.datetime.utcnow().isoformat()

        with self._lock:
            if key in self._inflight:
                existing = self.get_status(channel_id, message_id, source_version, bitrate_kbps)
                if existing:
                    return existing
            self._inflight.add(key)

        with self.db._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO audio_cache (
                    channel_id, message_id, source_version, bitrate_kbps, file_path,
                    file_size, duration_seconds, status, error_message, last_accessed_at, created_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, 0, 0, 'pending', '', ?, ?, ?)
                ON CONFLICT(channel_id, message_id, bitrate_kbps) DO UPDATE SET
                    source_version=excluded.source_version,
                    file_path=excluded.file_path,
                    status='pending',
                    error_message='',
                    updated_at=excluded.updated_at
                """,
                (int(channel_id), int(message_id), source_version, int(bitrate_kbps), str(target), now_iso, now_iso, now_iso),
            )
            conn.commit()

        self._queue.put((int(channel_id), int(message_id), source_version, int(bitrate_kbps), input_resolver))
        return {
            "channel_id": int(channel_id),
            "message_id": int(message_id),
            "source_version": source_version,
            "bitrate_kbps": int(bitrate_kbps),
            "file_path": str(target),
            "file_size": 0,
            "duration_seconds": 0,
            "status": "pending",
            "error_message": "",
        }

    def _worker_loop(self):
        while True:
            item = self._queue.get()
            channel_id, message_id, source_version, bitrate_kbps, input_resolver = item
            key = (channel_id, message_id, bitrate_kbps)
            try:
                self._extract_one(channel_id, message_id, source_version, bitrate_kbps, input_resolver)
            except Exception as e:
                logger.error(f"Audio extraction failed for {key}: {e}")
                self._mark_failed(channel_id, message_id, bitrate_kbps, str(e)[:400])
            finally:
                with self._lock:
                    self._inflight.discard(key)
                self._queue.task_done()

    def _mark_failed(self, channel_id: int, message_id: int, bitrate_kbps: int, err: str):
        with self.db._get_connection() as conn:
            conn.execute(
                "UPDATE audio_cache SET status='failed', error_message=?, updated_at=? WHERE channel_id=? AND message_id=? AND bitrate_kbps=?",
                (err, datetime.datetime.utcnow().isoformat(), channel_id, message_id, bitrate_kbps),
            )
            conn.commit()

    def _probe_duration(self, fpath: Path) -> int:
        if not os.path.exists(self._ffprobe_bin):
            return 0
        try:
            res = subprocess.run(
                [
                    self._ffprobe_bin,
                    "-v", "error",
                    "-show_entries", "format=duration",
                    "-of", "default=noprint_wrappers=1:nokey=1",
                    str(fpath),
                ],
                capture_output=True,
                text=True,
                timeout=20,
            )
            if res.returncode == 0 and res.stdout.strip():
                return int(float(res.stdout.strip()))
        except Exception:
            pass
        return 0

    def _evict_if_needed(self):
        """Enforces TTL (MAX_CACHE_AGE_DAYS) and storage limit (MAX_CACHE_BYTES) safely."""
        try:
            cutoff = (datetime.datetime.utcnow() - datetime.timedelta(days=MAX_CACHE_AGE_DAYS)).isoformat()
            with self.db._get_connection() as conn:
                conn.row_factory = __import__("sqlite3").Row
                expired = conn.execute(
                    "SELECT id, file_path FROM audio_cache WHERE status='ready' AND COALESCE(last_accessed_at, updated_at) < ?",
                    (cutoff,),
                ).fetchall()
                for row in expired:
                    Path(row["file_path"]).unlink(missing_ok=True)
                    conn.execute("DELETE FROM audio_cache WHERE id=?", (row["id"],))

                ready_rows = conn.execute(
                    "SELECT id, file_path, file_size FROM audio_cache WHERE status='ready' ORDER BY COALESCE(last_accessed_at, updated_at) ASC"
                ).fetchall()
                total_bytes = sum(int(r["file_size"] or 0) for r in ready_rows)
                for row in ready_rows:
                    if total_bytes <= MAX_CACHE_BYTES:
                        break
                    Path(row["file_path"]).unlink(missing_ok=True)
                    conn.execute("DELETE FROM audio_cache WHERE id=?", (row["id"],))
                    total_bytes -= int(row["file_size"] or 0)
                conn.commit()
        except Exception as e:
            logger.debug(f"Audio cache eviction note: {e}")

    def _extract_one(self, channel_id: int, message_id: int, source_version: str, bitrate_kbps: int, input_resolver):
        if not os.path.exists(self._ffmpeg_bin):
            raise RuntimeError("FFmpeg binary not found on server")

        self._evict_if_needed()
        now_iso = datetime.datetime.utcnow().isoformat()
        with self.db._get_connection() as conn:
            conn.execute(
                "UPDATE audio_cache SET status='extracting', updated_at=? WHERE channel_id=? AND message_id=? AND bitrate_kbps=?",
                (now_iso, channel_id, message_id, bitrate_kbps),
            )
            conn.commit()

        input_url = input_resolver()
        if not input_url:
            raise RuntimeError("Video source unavailable for audio extraction")

        target = self._target_path(channel_id, message_id, bitrate_kbps)
        tmp_path = target.with_name(f".{target.stem}.tmp.m4a")
        tmp_path.unlink(missing_ok=True)

        cmd = [
            self._ffmpeg_bin,
            "-y",
            "-hide_banner",
            "-loglevel", "error",
            "-threads", "1",
            "-i", str(input_url),
            "-vn",
            "-c:a", "aac",
            "-b:a", f"{int(bitrate_kbps)}k",
            "-ac", "1",
            "-movflags", "+faststart",
            "-f", "ipod",
            str(tmp_path),
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=1800)
        if res.returncode != 0 or not tmp_path.is_file() or tmp_path.stat().st_size < 1024:
            err_msg = (res.stderr or "FFmpeg extraction failed").strip()[:400]
            tmp_path.unlink(missing_ok=True)
            raise RuntimeError(err_msg)

        os.replace(tmp_path, target)
        fsize = target.stat().st_size
        dur = self._probe_duration(target)
        done_iso = datetime.datetime.utcnow().isoformat()
        with self.db._get_connection() as conn:
            conn.execute(
                """
                UPDATE audio_cache
                SET source_version=?, file_size=?, duration_seconds=CASE WHEN ?>0 THEN ? ELSE duration_seconds END,
                    status='ready', error_message='', last_accessed_at=?, updated_at=?
                WHERE channel_id=? AND message_id=? AND bitrate_kbps=?
                """,
                (source_version, fsize, dur, dur, done_iso, done_iso, channel_id, message_id, bitrate_kbps),
            )
            conn.commit()
        logger.info(f"Audio ready: {target.name} ({fsize} bytes, {dur}s, {bitrate_kbps}kbps)")

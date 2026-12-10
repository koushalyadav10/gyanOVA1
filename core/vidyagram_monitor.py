"""
Vidyagram Background Content Monitoring Service.
Runs at configurable intervals, detects new/updated content via VidyagramSourceAdapter,
persists last synchronization state in SQLite, and recovers cleanly after restarts.
"""

import threading
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

from core.vidyagram_adapter import VidyagramSourceAdapter
from database.db_manager import DatabaseManager
from database.migrations_v5_vidyagram import DEFAULT_VIDYAGRAM_COURSE_ID
from utils.logger import setup_logger

logger = setup_logger("vidyagram_monitor")


def _parse_iso(ts: Optional[str]) -> Optional[datetime]:
    if not ts:
        return None
    try:
        dt = datetime.fromisoformat(ts)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return dt
    except Exception:
        return None


class VidyagramMonitorService:
    """Autonomous scheduler + manual trigger for Vidyagram course synchronization."""

    def __init__(
        self,
        db_manager: DatabaseManager,
        adapter: Optional[VidyagramSourceAdapter] = None,
        worker: Optional[Any] = None,
    ):
        self.db = db_manager
        self.adapter = adapter or VidyagramSourceAdapter(db_manager)
        self.worker = worker
        self.is_running = False
        self.is_paused = False
        self._thread: Optional[threading.Thread] = None
        self._stop_event = threading.Event()
        self._sync_lock = threading.Lock()

    def start(self) -> None:
        if self.is_running:
            return
        self._stop_event.clear()
        self.is_running = True
        self.is_paused = False
        if self.worker:
            self.worker.start()
        self._thread = threading.Thread(
            target=self._run_loop, name="VidyagramMonitorLoop", daemon=True
        )
        self._thread.start()
        logger.info("Vidyagram Background Monitor Service started.")

    def stop(self) -> None:
        self.is_running = False
        self._stop_event.set()
        if self.worker:
            self.worker.stop()
        logger.info("Vidyagram Background Monitor Service stopped.")

    def pause(self) -> None:
        self.is_paused = True
        conn = self.db._get_connection()
        conn.execute("UPDATE vidyagram_sources SET is_paused = 1")
        conn.commit()
        if self.worker:
            self.worker.pause()
        logger.info("Vidyagram Monitor paused.")

    def resume(self) -> None:
        self.is_paused = False
        conn = self.db._get_connection()
        conn.execute("UPDATE vidyagram_sources SET is_paused = 0")
        conn.commit()
        if self.worker:
            self.worker.resume()
        logger.info("Vidyagram Monitor resumed.")

    def _run_loop(self) -> None:
        while self.is_running and not self._stop_event.is_set():
            try:
                if not self.is_paused:
                    self._check_due_sources()
            except Exception as ex:
                logger.error(f"VidyagramMonitor loop error: {ex}")
            self._stop_event.wait(timeout=10.0)

    def _check_due_sources(self) -> None:
        conn = self.db._get_connection()
        rows = conn.execute(
            """
            SELECT course_id, api_base_url, api_token_enc, sync_interval_seconds,
                   last_sync_at, is_enabled, is_paused
            FROM vidyagram_sources
            WHERE is_enabled = 1 AND is_paused = 0
            """
        ).fetchall()
        now = datetime.now(timezone.utc)
        for row in rows:
            course_id, api_url, api_token, interval_s, last_sync_at, _, _ = row
            if not api_url:
                continue  # Avoid unnecessary network requests when no official API URL is configured
            interval = max(10, int(interval_s or 900))
            last_dt = _parse_iso(last_sync_at)
            if last_dt is None or (now - last_dt).total_seconds() >= interval:
                self.run_sync_once(course_id=course_id, trigger_type="scheduled")

    def run_sync_once(
        self,
        course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID,
        trigger_type: str = "manual",
        manifest_payload: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """Run one synchronization cycle (from manifest payload or configured official API)."""
        with self._sync_lock:
            if manifest_payload is not None:
                summary = self.adapter.sync_course_manifest(
                    manifest_payload,
                    trigger_type=trigger_type,
                    is_full_sync=bool(manifest_payload.get("is_full_sync", True)),
                    default_course_id=course_id,
                )
                return {
                    "ok": True,
                    "course_id": summary.course_id,
                    "status": summary.status,
                    "discovered": summary.discovered,
                    "queued": summary.queued,
                    "awaiting_media": summary.awaiting_media,
                    "updated": summary.updated,
                    "skipped": summary.skipped,
                    "deleted": summary.deleted,
                    "message": summary.message,
                }

            conn = self.db._get_connection()
            src = conn.execute(
                "SELECT api_base_url, api_token_enc, vidyagram_user_id FROM vidyagram_sources WHERE course_id = ? LIMIT 1",
                (course_id,),
            ).fetchone()
            api_url = src[0] if src else None
            api_token = src[1] if src else None
            vg_user_id = src[2] if src else None

            payload, err = self.adapter.fetch_from_official_api(
                course_id, api_url, api_token, user_id=vg_user_id
            )
            if payload is None:
                status = "awaiting_authorized_media" if not api_url else "failed"
                self.adapter.record_sync_note(course_id, trigger_type, status, err or "No payload")
                return {
                    "ok": status != "failed",
                    "course_id": course_id,
                    "status": status,
                    "message": err or "Awaiting authorized export or API configuration.",
                }

            summary = self.adapter.sync_course_manifest(
                payload, trigger_type=trigger_type, is_full_sync=True, default_course_id=course_id
            )
            return {
                "ok": True,
                "course_id": summary.course_id,
                "status": summary.status,
                "discovered": summary.discovered,
                "queued": summary.queued,
                "awaiting_media": summary.awaiting_media,
                "updated": summary.updated,
                "skipped": summary.skipped,
                "deleted": summary.deleted,
                "message": summary.message,
            }

    def get_status(self, course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID) -> Dict[str, Any]:
        conn = self.db._get_connection()
        src = conn.execute(
            """
            SELECT course_id, course_name, course_url, api_base_url, api_token_enc,
                   webhook_secret, vidyagram_user_id, sync_interval_seconds, is_enabled, is_paused,
                   last_sync_at, last_sync_status, last_error, prahaar_channel_id
            FROM vidyagram_sources WHERE course_id = ? LIMIT 1
            """,
            (course_id,),
        ).fetchone()

        counts_rows = conn.execute(
            """
            SELECT import_status, COUNT(*)
            FROM vidyagram_lectures
            WHERE course_id = ? AND is_deleted = 0
            GROUP BY import_status
            """,
            (course_id,),
        ).fetchall()
        counts = {row[0]: int(row[1]) for row in counts_rows}

        logs_rows = conn.execute(
            """
            SELECT id, trigger_type, status, discovered_count, queued_count,
                   uploaded_count, skipped_count, failed_count, message, started_at, completed_at
            FROM vidyagram_sync_logs
            WHERE course_id = ?
            ORDER BY id DESC LIMIT 20
            """,
            (course_id,),
        ).fetchall()

        return {
            "monitor_running": self.is_running,
            "monitor_paused": self.is_paused,
            "worker": self.worker.get_status() if self.worker else None,
            "source": {
                "course_id": src[0] if src else course_id,
                "course_name": src[1] if src else "Prahaar 4.0 (Vidyagram)",
                "course_url": src[2] if src else "",
                "api_base_url": src[3] if src else None,
                "has_official_api": bool(src and src[3]),
                "has_api_token": bool(src and src[4]),
                "has_webhook_secret": bool(src and src[5]),
                "vidyagram_user_id": src[6] if src else None,
                "sync_interval_seconds": int(src[7]) if src else 900,
                "is_enabled": bool(src[8]) if src else True,
                "is_paused": bool(src[9]) if src else False,
                "last_sync_at": src[10] if src else None,
                "last_sync_status": src[11] if src else "idle",
                "last_error": src[12] if src else None,
                "prahaar_channel_id": int(src[13]) if src else -900000001,
            },
            "status_counts": counts,
            "total_lectures": sum(counts.values()),
            "recent_logs": [
                {
                    "id": r[0],
                    "trigger_type": r[1],
                    "status": r[2],
                    "discovered": r[3],
                    "queued": r[4],
                    "uploaded": r[5],
                    "skipped": r[6],
                    "failed": r[7],
                    "message": r[8],
                    "started_at": r[9],
                    "completed_at": r[10],
                }
                for r in logs_rows
            ],
        }

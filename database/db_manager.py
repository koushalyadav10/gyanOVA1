"""
Thread-safe SQLite Database Manager for Telegram Course Downloader.
Handles schema migrations, incremental scanning records, and download progress tracking.
"""

import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import List, Optional, Dict, Any, Tuple

from database.models import ChannelInfo, VideoRecord, DownloadStatus, WatchStatus, QuizRecord
from utils.logger import setup_logger

logger = setup_logger("database_manager")


class DatabaseManager:
    """Manages SQLite persistence with thread-safety and WAL mode enabled."""

    _instance = None
    _lock = threading.Lock()

    def __init__(self, db_path: Path):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._local = threading.local()
        self._init_db()

    def _get_connection(self) -> sqlite3.Connection:
        if not hasattr(self._local, "conn") or self._local.conn is None:
            self._local.conn = sqlite3.connect(
                str(self.db_path),
                timeout=30.0,
                check_same_thread=False
            )
            self._local.conn.row_factory = sqlite3.Row
            # Enable WAL mode for high concurrency
            self._local.conn.execute("PRAGMA journal_mode=WAL;")
            self._local.conn.execute("PRAGMA synchronous=NORMAL;")
            self._local.conn.execute("PRAGMA foreign_keys=ON;")
        return self._local.conn

    def _init_db(self):
        """Initializes database tables and indexes."""
        with self._lock:
            conn = self._get_connection()
            cursor = conn.cursor()

            # Channels table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS channels (
                    channel_id INTEGER PRIMARY KEY,
                    title TEXT NOT NULL,
                    username TEXT,
                    access_hash INTEGER,
                    last_scanned_message_id INTEGER DEFAULT 0,
                    total_messages_scanned INTEGER DEFAULT 0,
                    last_scanned_at TEXT
                );
            """)

            # Videos table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS videos (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    message_date TEXT NOT NULL,
                    original_caption TEXT,
                    original_filename TEXT,
                    mime_type TEXT,
                    file_size INTEGER DEFAULT 0,
                    duration_seconds INTEGER DEFAULT 0,
                    subject TEXT DEFAULT 'Unclassified',
                    chapter TEXT DEFAULT 'General',
                    sequence_index INTEGER DEFAULT 1,
                    resolved_filename TEXT,
                    local_file_path TEXT,
                    download_status TEXT DEFAULT 'pending',
                    downloaded_bytes INTEGER DEFAULT 0,
                    error_message TEXT,
                    download_timestamp TEXT,
                    is_classified INTEGER DEFAULT 0,
                    confidence_score REAL DEFAULT 0.0,
                    watch_status TEXT DEFAULT 'unwatched',
                    watch_count INTEGER DEFAULT 0,
                    last_watched_at TEXT,
                    watch_progress_secs INTEGER DEFAULT 0,
                    is_new INTEGER DEFAULT 0,
                    UNIQUE(channel_id, message_id),
                    FOREIGN KEY(channel_id) REFERENCES channels(channel_id) ON DELETE CASCADE
                );
            """)

            # Safe migrations: Check if columns exist in existing videos table and add if missing
            cursor.execute("PRAGMA table_info(videos);")
            columns = [info[1] for info in cursor.fetchall()]
            column_defs = {
                "watch_status": "TEXT DEFAULT 'unwatched'",
                "watch_count": "INTEGER DEFAULT 0",
                "last_watched_at": "TEXT",
                "watch_progress_secs": "INTEGER DEFAULT 0",
                "is_new": "INTEGER DEFAULT 0",
            }
            for col_name, col_type in column_defs.items():
                if col_name not in columns:
                    cursor.execute(f"ALTER TABLE videos ADD COLUMN {col_name} {col_type};")

            # Folder overrides table for user customizations
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS folder_overrides (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id INTEGER NOT NULL,
                    pattern TEXT NOT NULL,
                    target_subject TEXT NOT NULL,
                    target_chapter TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
            """)

            # Quiz & Test Reports table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS quiz_reports (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    title TEXT NOT NULL,
                    subject TEXT NOT NULL,
                    chapter TEXT NOT NULL,
                    score_obtained REAL DEFAULT 0.0,
                    max_score REAL DEFAULT 20.0,
                    attempt_count INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'unattempted',
                    notes TEXT DEFAULT '',
                    last_attempted_at TEXT,
                    UNIQUE(channel_id, message_id),
                    FOREIGN KEY(channel_id) REFERENCES channels(channel_id) ON DELETE CASCADE
                );
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS audio_cache (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    channel_id INTEGER NOT NULL,
                    message_id INTEGER NOT NULL,
                    source_version TEXT NOT NULL,
                    bitrate_kbps INTEGER NOT NULL DEFAULT 64,
                    file_path TEXT NOT NULL,
                    file_size INTEGER DEFAULT 0,
                    duration_seconds INTEGER DEFAULT 0,
                    status TEXT NOT NULL DEFAULT 'pending',
                    error_message TEXT DEFAULT '',
                    last_accessed_at TEXT,
                    created_at TEXT,
                    updated_at TEXT,
                    UNIQUE(channel_id, message_id, bitrate_kbps)
                );
            """)

            cursor.execute("""
                CREATE TABLE IF NOT EXISTS cbt_solutions (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    doc_id INTEGER NOT NULL,
                    q_num INTEGER NOT NULL,
                    question_id INTEGER,
                    question_hash TEXT NOT NULL,
                    correct_answer TEXT NOT NULL,
                    subject TEXT DEFAULT '',
                    concept_tags TEXT DEFAULT '',
                    core_concept TEXT DEFAULT '',
                    formula_rule TEXT DEFAULT '',
                    short_trick TEXT DEFAULT '',
                    basic_method TEXT DEFAULT '',
                    step_by_step TEXT DEFAULT '',
                    common_mistake TEXT DEFAULT '',
                    difficulty TEXT DEFAULT 'medium',
                    question_understanding TEXT DEFAULT '',
                    final_verified_answer TEXT DEFAULT '',
                    ai_provider TEXT DEFAULT 'gemini',
                    ai_model TEXT DEFAULT 'gemini-2.5-flash',
                    status TEXT NOT NULL DEFAULT 'pending',
                    validation_status TEXT DEFAULT 'pending',
                    error_message TEXT DEFAULT '',
                    created_at TEXT,
                    updated_at TEXT,
                    UNIQUE(doc_id, q_num)
                );
            """)

            # Indexes for fast querying
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_videos_channel_status ON videos(channel_id, download_status);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_videos_subject_chapter ON videos(channel_id, subject, chapter);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_videos_msg_id ON videos(channel_id, message_id);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_videos_watch_status ON videos(channel_id, watch_status);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_quiz_channel_msg ON quiz_reports(channel_id, message_id);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_audio_cache_status_access ON audio_cache(status, last_accessed_at);")
            cursor.execute("CREATE INDEX IF NOT EXISTS idx_cbt_solutions_lookup ON cbt_solutions(doc_id, q_num, status);")

            conn.commit()

    def upsert_channel(self, channel: ChannelInfo):
        """Inserts or updates channel metadata."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO channels (
                channel_id, title, username, access_hash, 
                last_scanned_message_id, total_messages_scanned, last_scanned_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(channel_id) DO UPDATE SET
                title = excluded.title,
                username = excluded.username,
                access_hash = COALESCE(excluded.access_hash, channels.access_hash),
                last_scanned_message_id = MAX(channels.last_scanned_message_id, excluded.last_scanned_message_id),
                total_messages_scanned = channels.total_messages_scanned + excluded.total_messages_scanned,
                last_scanned_at = excluded.last_scanned_at;
        """, (
            channel.channel_id,
            channel.title,
            channel.username,
            channel.access_hash,
            channel.last_scanned_message_id,
            channel.total_messages_scanned,
            channel.last_scanned_at or datetime.now().isoformat()
        ))
        conn.commit()

    def get_channel(self, channel_id: int) -> Optional[ChannelInfo]:
        """Retrieves channel info by ID."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM channels WHERE channel_id = ?;", (channel_id,))
        row = cursor.fetchone()
        if row:
            return ChannelInfo(
                channel_id=row["channel_id"],
                title=row["title"],
                username=row["username"],
                access_hash=row["access_hash"],
                last_scanned_message_id=row["last_scanned_message_id"],
                total_messages_scanned=row["total_messages_scanned"],
                last_scanned_at=row["last_scanned_at"]
            )
        return None

    def upsert_video(self, video: VideoRecord) -> int:
        """Inserts a new video or updates classification and metadata without overwriting completed download state."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            INSERT INTO videos (
                channel_id, message_id, message_date, original_caption,
                original_filename, mime_type, file_size, duration_seconds,
                subject, chapter, sequence_index, resolved_filename,
                local_file_path, download_status, downloaded_bytes,
                error_message, download_timestamp, is_classified, confidence_score
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(channel_id, message_id) DO UPDATE SET
                original_caption = excluded.original_caption,
                original_filename = excluded.original_filename,
                file_size = excluded.file_size,
                duration_seconds = excluded.duration_seconds,
                subject = CASE WHEN videos.download_status = 'completed' THEN videos.subject ELSE excluded.subject END,
                chapter = CASE WHEN videos.download_status = 'completed' THEN videos.chapter ELSE excluded.chapter END,
                sequence_index = excluded.sequence_index,
                resolved_filename = CASE WHEN videos.download_status = 'completed' THEN videos.resolved_filename ELSE excluded.resolved_filename END,
                is_classified = excluded.is_classified,
                confidence_score = excluded.confidence_score
            RETURNING id;
        """, (
            video.channel_id, video.message_id, video.message_date, video.original_caption,
            video.original_filename, video.mime_type, video.file_size, video.duration_seconds,
            video.subject, video.chapter, video.sequence_index, video.resolved_filename,
            video.local_file_path, video.download_status, video.downloaded_bytes,
            video.error_message, video.download_timestamp, int(video.is_classified), video.confidence_score
        ))
        row = cursor.fetchone()
        conn.commit()
        return row[0] if row else 0

    def batch_upsert_videos(self, videos: List[VideoRecord]):
        """Efficiently batch-inserts or updates videos."""
        if not videos:
            return
        conn = self._get_connection()
        cursor = conn.cursor()
        for v in videos:
            cursor.execute("""
                INSERT INTO videos (
                    channel_id, message_id, message_date, original_caption,
                    original_filename, mime_type, file_size, duration_seconds,
                    subject, chapter, sequence_index, resolved_filename,
                    local_file_path, download_status, downloaded_bytes,
                    error_message, download_timestamp, is_classified, confidence_score
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(channel_id, message_id) DO UPDATE SET
                    original_caption = excluded.original_caption,
                    original_filename = excluded.original_filename,
                    file_size = excluded.file_size,
                    duration_seconds = excluded.duration_seconds,
                    subject = CASE WHEN videos.download_status = 'completed' THEN videos.subject ELSE excluded.subject END,
                    chapter = CASE WHEN videos.download_status = 'completed' THEN videos.chapter ELSE excluded.chapter END,
                    sequence_index = excluded.sequence_index,
                    resolved_filename = CASE WHEN videos.download_status = 'completed' THEN videos.resolved_filename ELSE excluded.resolved_filename END,
                    is_classified = excluded.is_classified,
                    confidence_score = excluded.confidence_score;
            """, (
                v.channel_id, v.message_id, v.message_date, v.original_caption,
                v.original_filename, v.mime_type, v.file_size, v.duration_seconds,
                v.subject, v.chapter, v.sequence_index, v.resolved_filename,
                v.local_file_path, v.download_status, v.downloaded_bytes,
                v.error_message, v.download_timestamp, int(v.is_classified), v.confidence_score
            ))
        conn.commit()

    def get_video_by_message_id(self, channel_id: int, message_id: int) -> Optional[VideoRecord]:
        """Retrieves a single video by channel_id and message_id."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM videos WHERE channel_id = ? AND message_id = ?;", (channel_id, message_id))
        row = cursor.fetchone()
        return self._row_to_video_record(row) if row else None

    def get_videos_by_channel(self, channel_id: int, status: Optional[str] = None) -> List[VideoRecord]:
        """Retrieves all videos for a channel, optionally filtered by status, ordered chronologically."""
        conn = self._get_connection()
        cursor = conn.cursor()
        if status:
            cursor.execute(
                "SELECT * FROM videos WHERE channel_id = ? AND download_status = ? ORDER BY message_id ASC;",
                (channel_id, status)
            )
        else:
            cursor.execute(
                "SELECT * FROM videos WHERE channel_id = ? ORDER BY message_id ASC;",
                (channel_id,)
            )
        return [self._row_to_video_record(r) for r in cursor.fetchall()]

    def update_download_progress(
        self,
        channel_id: int,
        message_id: int,
        downloaded_bytes: int,
        status: str,
        local_file_path: Optional[str] = None,
        error_message: Optional[str] = None
    ):
        """Updates download status, bytes downloaded, and local file path."""
        conn = self._get_connection()
        cursor = conn.cursor()
        timestamp = datetime.now().isoformat() if status == DownloadStatus.COMPLETED.value else None

        if local_file_path and timestamp:
            cursor.execute("""
                UPDATE videos 
                SET downloaded_bytes = ?, download_status = ?, local_file_path = ?, 
                    error_message = ?, download_timestamp = ?
                WHERE channel_id = ? AND message_id = ?;
            """, (downloaded_bytes, status, local_file_path, error_message, timestamp, channel_id, message_id))
        elif local_file_path:
            cursor.execute("""
                UPDATE videos 
                SET downloaded_bytes = ?, download_status = ?, local_file_path = ?, error_message = ?
                WHERE channel_id = ? AND message_id = ?;
            """, (downloaded_bytes, status, local_file_path, error_message, channel_id, message_id))
        else:
            cursor.execute("""
                UPDATE videos 
                SET downloaded_bytes = ?, download_status = ?, error_message = ?
                WHERE channel_id = ? AND message_id = ?;
            """, (downloaded_bytes, status, error_message, channel_id, message_id))
        conn.commit()

    def update_classification(
        self,
        channel_id: int,
        message_id: int,
        subject: str,
        chapter: str,
        resolved_filename: str,
        local_file_path: Optional[str] = None
    ):
        """Updates classification for a video record (e.g. from organizer or user edit)."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE videos
            SET subject = ?, chapter = ?, resolved_filename = ?, 
                local_file_path = COALESCE(?, local_file_path), is_classified = 1
            WHERE channel_id = ? AND message_id = ?;
        """, (subject, chapter, resolved_filename, local_file_path, channel_id, message_id))
        conn.commit()

    def apply_folder_rename(
        self,
        channel_id: int,
        old_subject: str,
        new_subject: str,
        old_chapter: Optional[str] = None,
        new_chapter: Optional[str] = None
    ) -> int:
        """Renames or merges subjects/chapters across video records in the channel."""
        conn = self._get_connection()
        cursor = conn.cursor()
        if old_chapter and new_chapter:
            cursor.execute("""
                UPDATE videos
                SET subject = ?, chapter = ?
                WHERE channel_id = ? AND subject = ? AND chapter = ?;
            """, (new_subject, new_chapter, channel_id, old_subject, old_chapter))
        else:
            cursor.execute("""
                UPDATE videos
                SET subject = ?
                WHERE channel_id = ? AND subject = ?;
            """, (new_subject, channel_id, old_subject))
        conn.commit()
        return cursor.rowcount

    def retry_failed_videos(self, channel_id: int) -> int:
        """Resets all 'failed' and 'paused' videos back to 'pending' for retry."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE videos 
            SET download_status = 'pending', error_message = NULL
            WHERE channel_id = ? AND download_status IN ('failed', 'paused');
        """, (channel_id,))
        conn.commit()
        return cursor.rowcount

    def mark_all_pending(self, channel_id: int) -> int:
        """Marks non-completed videos as pending."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            UPDATE videos
            SET download_status = 'pending', error_message = NULL
            WHERE channel_id = ? AND download_status != 'completed';
        """, (channel_id,))
        conn.commit()
        return cursor.rowcount

    def get_channel_stats(self, channel_id: int) -> Dict[str, Any]:
        """Calculates dashboard statistics for a given channel."""
        conn = self._get_connection()
        cursor = conn.cursor()

        # Scanned messages from channel
        cursor.execute("SELECT total_messages_scanned FROM channels WHERE channel_id = ?;", (channel_id,))
        ch_row = cursor.fetchone()
        total_scanned = ch_row["total_messages_scanned"] if ch_row else 0

        # Video counts by status
        cursor.execute("""
            SELECT 
                COUNT(*) as total_videos,
                SUM(CASE WHEN download_status = 'completed' THEN 1 ELSE 0 END) as completed_videos,
                SUM(CASE WHEN download_status = 'pending' THEN 1 ELSE 0 END) as pending_videos,
                SUM(CASE WHEN download_status = 'downloading' THEN 1 ELSE 0 END) as downloading_videos,
                SUM(CASE WHEN download_status = 'failed' THEN 1 ELSE 0 END) as failed_videos,
                SUM(CASE WHEN download_status = 'paused' THEN 1 ELSE 0 END) as paused_videos,
                SUM(file_size) as total_bytes,
                SUM(downloaded_bytes) as downloaded_bytes
            FROM videos 
            WHERE channel_id = ?;
        """, (channel_id,))
        stats_row = cursor.fetchone()

        return {
            "total_messages_scanned": total_scanned,
            "total_videos": stats_row["total_videos"] or 0,
            "completed_videos": stats_row["completed_videos"] or 0,
            "pending_videos": (stats_row["pending_videos"] or 0) + (stats_row["downloading_videos"] or 0),
            "failed_videos": stats_row["failed_videos"] or 0,
            "paused_videos": stats_row["paused_videos"] or 0,
            "total_bytes": stats_row["total_bytes"] or 0,
            "downloaded_bytes": stats_row["downloaded_bytes"] or 0,
        }

    def close(self):
        """Closes thread-local connection."""
        if hasattr(self._local, "conn") and self._local.conn is not None:
            try:
                self._local.conn.close()
            except Exception:
                pass
            self._local.conn = None

    def _row_to_video_record(self, row: sqlite3.Row) -> VideoRecord:
        keys = row.keys()
        return VideoRecord(
            id=row["id"],
            channel_id=row["channel_id"],
            message_id=row["message_id"],
            message_date=row["message_date"],
            original_caption=row["original_caption"] or "",
            original_filename=row["original_filename"] or "",
            mime_type=row["mime_type"] or "video/mp4",
            file_size=row["file_size"] or 0,
            duration_seconds=row["duration_seconds"] or 0,
            subject=row["subject"] or "Unclassified",
            chapter=row["chapter"] or "General",
            sequence_index=row["sequence_index"] or 1,
            resolved_filename=row["resolved_filename"] or "",
            local_file_path=row["local_file_path"] or "",
            download_status=row["download_status"] or DownloadStatus.PENDING.value,
            downloaded_bytes=row["downloaded_bytes"] or 0,
            error_message=row["error_message"],
            download_timestamp=row["download_timestamp"],
            is_classified=bool(row["is_classified"]),
            confidence_score=row["confidence_score"] or 0.0,
            watch_status=row["watch_status"] if "watch_status" in keys and row["watch_status"] else WatchStatus.UNWATCHED.value,
            watch_count=row["watch_count"] if "watch_count" in keys and row["watch_count"] is not None else 0,
            last_watched_at=row["last_watched_at"] if "last_watched_at" in keys else None,
            watch_progress_secs=row["watch_progress_secs"] if "watch_progress_secs" in keys and row["watch_progress_secs"] is not None else 0,
            is_new=bool(row["is_new"]) if "is_new" in keys and row["is_new"] else False,
        )

    def _row_to_quiz_record(self, row: sqlite3.Row) -> QuizRecord:
        return QuizRecord(
            id=row["id"],
            channel_id=row["channel_id"],
            message_id=row["message_id"],
            title=row["title"],
            subject=row["subject"],
            chapter=row["chapter"],
            score_obtained=row["score_obtained"] or 0.0,
            max_score=row["max_score"] or 20.0,
            attempt_count=row["attempt_count"] or 0,
            status=row["status"] or "unattempted",
            notes=row["notes"] or "",
            last_attempted_at=row["last_attempted_at"],
        )

    def update_watch_progress(
        self,
        channel_id: int,
        message_id: int,
        progress_secs: int,
        duration_seconds: int = 0
    ) -> Dict[str, Any]:
        """
        Updates playback progress. Automatically transitions status to 'watched'
        and increments watch_count when 80%+ is reached or when explicitly finished.
        """
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT watch_status, watch_count, duration_seconds FROM videos WHERE channel_id = ? AND message_id = ?;", (channel_id, message_id))
        row = cursor.fetchone()
        if not row:
            return {"success": False, "error": "Video not found"}

        current_status = row["watch_status"] or WatchStatus.UNWATCHED.value
        current_count = row["watch_count"] or 0
        total_duration = duration_seconds if duration_seconds > 0 else (row["duration_seconds"] or 0)

        # Threshold: if progress >= 80% of total duration (or > 600s if duration unknown)
        threshold = max(60, int(total_duration * 0.8)) if total_duration > 0 else 600
        is_completed = progress_secs >= threshold

        now_str = datetime.now(timezone.utc).isoformat()
        if is_completed:
            new_status = WatchStatus.WATCHED.value
            # Increment watch count if it was not already watched or if rewatching
            new_count = current_count + 1 if current_status != WatchStatus.WATCHED.value else max(1, current_count)
        elif current_status == WatchStatus.WATCHED.value:
            # NEVER downgrade an already-watched lecture back to 'watching' on replay/resume
            new_status = WatchStatus.WATCHED.value
            new_count = max(1, current_count)
        else:
            new_status = WatchStatus.WATCHING.value
            new_count = current_count

        cursor.execute("""
            UPDATE videos
            SET watch_status = ?,
                watch_count = ?,
                watch_progress_secs = ?,
                last_watched_at = ?,
                duration_seconds = CASE WHEN ? > 0 THEN ? ELSE duration_seconds END
            WHERE channel_id = ? AND message_id = ?;
        """, (new_status, new_count, progress_secs, now_str, total_duration, total_duration, channel_id, message_id))
        conn.commit()

        return {
            "success": True,
            "watch_status": new_status,
            "watch_count": new_count,
            "watch_progress_secs": progress_secs,
            "last_watched_at": now_str,
        }

    def mark_as_watched(self, channel_id: int, message_id: int, status: str = WatchStatus.WATCHED.value) -> bool:
        """Manually mark video as watched, unwatched, or watching across channels."""
        conn = self._get_connection()
        cursor = conn.cursor()
        now_str = datetime.now(timezone.utc).isoformat() if status == WatchStatus.WATCHED.value else None
        
        if channel_id and channel_id != 0:
            cursor.execute("SELECT channel_id, watch_count FROM videos WHERE channel_id = ? AND message_id = ?;", (channel_id, message_id))
        else:
            cursor.execute("SELECT channel_id, watch_count FROM videos WHERE message_id = ?;", (message_id,))
        row = cursor.fetchone()
        
        actual_chan = row["channel_id"] if row else (channel_id or 0)
        current_count = row["watch_count"] if row and row["watch_count"] else 0
        
        if status == WatchStatus.WATCHED.value:
            new_count = max(1, current_count + 1)
        elif status == WatchStatus.UNWATCHED.value:
            new_count = 0
        else:
            new_count = current_count

        cursor.execute("""
            UPDATE videos
            SET watch_status = ?, watch_count = ?, last_watched_at = ?
            WHERE (channel_id = ? OR ? = 0) AND message_id = ?;
        """, (status, new_count, now_str, actual_chan, actual_chan, message_id))
        conn.commit()
        return cursor.rowcount > 0

    def mark_all_seen(self, channel_id: int):
        """Clears the 'is_new' badge for all videos in a channel."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("UPDATE videos SET is_new = 0 WHERE channel_id = ?;", (channel_id,))
        conn.commit()

    def get_watch_reports(self, channel_id: int) -> Dict[str, Any]:
        """Returns comprehensive watch analytics and subject progress."""
        conn = self._get_connection()
        cursor = conn.cursor()

        # Overall numbers
        cursor.execute("""
            SELECT 
                COUNT(*) as total_items,
                SUM(CASE WHEN watch_status = 'watched' THEN 1 ELSE 0 END) as watched_count,
                SUM(CASE WHEN watch_status = 'watching' THEN 1 ELSE 0 END) as watching_count,
                SUM(CASE WHEN watch_status = 'unwatched' OR watch_status IS NULL THEN 1 ELSE 0 END) as unwatched_count,
                SUM(watch_count) as total_views,
                SUM(watch_progress_secs) as total_watch_time_secs
            FROM videos
            WHERE channel_id = ?;
        """, (channel_id,))
        overall = cursor.fetchone()

        # Per-subject breakdown
        cursor.execute("""
            SELECT 
                subject,
                COUNT(*) as total_lectures,
                SUM(CASE WHEN watch_status = 'watched' THEN 1 ELSE 0 END) as watched_lectures,
                SUM(watch_progress_secs) as subject_watch_time
            FROM videos
            WHERE channel_id = ?
            GROUP BY subject
            ORDER BY subject ASC;
        """, (channel_id,))
        subject_stats = []
        for r in cursor.fetchall():
            tot = r["total_lectures"] or 0
            w = r["watched_lectures"] or 0
            pct = round((w / tot) * 100.0, 1) if tot > 0 else 0.0
            subject_stats.append({
                "subject": r["subject"],
                "total": tot,
                "watched": w,
                "percentage": pct,
                "watch_time_secs": r["subject_watch_time"] or 0,
            })

        return {
            "total_items": overall["total_items"] or 0,
            "watched_count": overall["watched_count"] or 0,
            "watching_count": overall["watching_count"] or 0,
            "unwatched_count": overall["unwatched_count"] or 0,
            "total_views": overall["total_views"] or 0,
            "total_watch_time_secs": overall["total_watch_time_secs"] or 0,
            "subject_breakdown": subject_stats,
        }

    def upsert_quiz_record(self, quiz: QuizRecord) -> int:
        """Logs or updates a test/quiz attempt with score and notes."""
        conn = self._get_connection()
        cursor = conn.cursor()
        now_str = datetime.now(timezone.utc).isoformat()
        cursor.execute("""
            INSERT INTO quiz_reports (
                channel_id, message_id, title, subject, chapter,
                score_obtained, max_score, attempt_count, status, notes, last_attempted_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, 'attempted', ?, ?)
            ON CONFLICT(channel_id, message_id) DO UPDATE SET
                score_obtained = excluded.score_obtained,
                max_score = excluded.max_score,
                attempt_count = quiz_reports.attempt_count + 1,
                status = 'attempted',
                notes = excluded.notes,
                last_attempted_at = excluded.last_attempted_at
            RETURNING id;
        """, (
            quiz.channel_id, quiz.message_id, quiz.title, quiz.subject, quiz.chapter,
            quiz.score_obtained, quiz.max_score, quiz.notes, now_str
        ))
        row = cursor.fetchone()
        conn.commit()
        return row[0] if row else 0

    def get_quiz_records(self, channel_id: int) -> List[QuizRecord]:
        """Retrieves all quiz and test score records for a channel."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM quiz_reports 
            WHERE channel_id = ? 
            ORDER BY last_attempted_at DESC;
        """, (channel_id,))
        return [self._row_to_quiz_record(r) for r in cursor.fetchall()]

    def get_quiz_by_message(self, channel_id: int, message_id: int) -> Optional[QuizRecord]:
        """Retrieves quiz record for a specific message if attempted."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("SELECT * FROM quiz_reports WHERE channel_id = ? AND message_id = ?;", (channel_id, message_id))
        row = cursor.fetchone()
        return self._row_to_quiz_record(row) if row else None

    def get_subjects_and_chapters(self, channel_id: int) -> Dict[str, List[str]]:
        """Returns ordered dict of subjects mapped to their unique chapters."""
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT DISTINCT subject, chapter 
            FROM videos 
            WHERE channel_id = ? 
            ORDER BY subject ASC, chapter ASC;
        """, (channel_id,))
        hierarchy: Dict[str, List[str]] = {}
        for r in cursor.fetchall():
            sub = r["subject"] or "Unclassified"
            chap = r["chapter"] or "General"
            if sub not in hierarchy:
                hierarchy[sub] = []
            if chap not in hierarchy[sub]:
                hierarchy[sub].append(chap)
        return hierarchy

    def get_items_filtered(
        self,
        channel_id: int,
        query: Optional[str] = None,
        subject: Optional[str] = None,
        chapter: Optional[str] = None,
        media_type: Optional[str] = None,
        watch_status: Optional[str] = None,
        is_new_only: bool = False
    ) -> List[VideoRecord]:
        """Flexible filter query for web search, subject/chapter navigation, and watch filters."""
        conn = self._get_connection()
        cursor = conn.cursor()

        if channel_id and channel_id != 0:
            sql = "SELECT * FROM videos WHERE channel_id = ?"
            params: List[Any] = [channel_id]
        else:
            sql = "SELECT * FROM videos WHERE 1=1"
            params: List[Any] = []

        if subject:
            sql += " AND subject = ?"
            params.append(subject)
        if chapter:
            sql += " AND chapter = ?"
            params.append(chapter)
        if watch_status:
            sql += " AND watch_status = ?"
            params.append(watch_status)
        if is_new_only:
            sql += " AND is_new = 1"
        if query:
            sql += " AND (resolved_filename LIKE ? OR original_caption LIKE ? OR original_filename LIKE ?)"
            wildcard = f"%{query}%"
            params.extend([wildcard, wildcard, wildcard])

        sql += " ORDER BY message_id ASC;"
        cursor.execute(sql, params)
        records = [self._row_to_video_record(r) for r in cursor.fetchall()]

        # Filter in python for complex properties like media_type (video vs pdf vs dpp vs test)
        if media_type:
            media_type = media_type.lower()
            if media_type == "video":
                records = [r for r in records if not r.is_pdf]
            elif media_type == "pdf":
                records = [r for r in records if r.is_pdf]
            elif media_type == "dpp":
                records = [r for r in records if r.is_dpp]
            elif media_type == "test":
                records = [r for r in records if r.is_test]

        return records

    # -------------------------------------------------------------
    # Backup Jobs & Cloud Vault Methods (Migration v3)
    # -------------------------------------------------------------
    def populate_backup_jobs(self, channel_id: int) -> int:
        """Populates backup_jobs queue from existing videos table without duplicates."""
        conn = self._get_connection()
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        cursor.execute("""
            INSERT OR IGNORE INTO backup_jobs (
                channel_id, message_id, job_type, status, file_size, created_at, updated_at
            )
            SELECT 
                channel_id, message_id, 'backup', 'pending', file_size, ?, ?
            FROM videos
            WHERE channel_id = ?;
        """, (now, now, channel_id))
        conn.commit()
        return cursor.rowcount

    def get_backup_job(self, channel_id: int, message_id: int) -> Optional[Dict[str, Any]]:
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM backup_jobs WHERE channel_id = ? AND message_id = ?;
        """, (channel_id, message_id))
        row = cursor.fetchone()
        return dict(row) if row else None

    def get_next_backup_job(self, channel_id: Optional[int] = None) -> Optional[Dict[str, Any]]:
        """Picks next pending or retryable backup job ordered by priority."""
        conn = self._get_connection()
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        sql = """
            SELECT j.*, v.resolved_filename, v.original_filename, v.original_caption, 
                   v.subject, v.chapter, v.mime_type
            FROM backup_jobs j
            JOIN videos v ON j.channel_id = v.channel_id AND j.message_id = v.message_id
            WHERE j.status IN ('pending', 'failed')
              AND j.attempt_count < j.max_attempts
              AND (j.next_retry_at IS NULL OR j.next_retry_at <= ?)
        """
        params = [now]
        if channel_id:
            sql += " AND j.channel_id = ?"
            params.append(channel_id)
        else:
            # Backup both Prahaar 4.0 and Selection 3.0 channels
            sql += " AND j.channel_id IN (-1004454195218, -1004447308942)"
        # Priority order:
        # 1. Active/recently viewed chapters by user get immediate first-priority S3 backup!
        # 2. Educational PDFs prioritized first (lightweight, completes instantly for instant browser opening)!
        # 3. Sequential Subject -> Chapter -> Sequence so Videos & PDFs complete together!
        sql += """ 
            ORDER BY 
                CASE WHEN v.last_watched_at IS NOT NULL THEN 0 ELSE 1 END,
                v.last_watched_at DESC,
                CASE WHEN (v.mime_type = 'application/pdf' OR v.resolved_filename LIKE '%.pdf') THEN 0 ELSE 1 END,
                j.attempt_count ASC, 
                v.subject ASC, 
                v.chapter ASC, 
                v.sequence_index ASC, 
                j.file_size ASC 
            LIMIT 1;
        """
        cursor.execute(sql, params)
        row = cursor.fetchone()
        return dict(row) if row else None

    def update_backup_job_progress(self, job_id: int, status: str, bytes_processed: int = 0, error_message: Optional[str] = None):
        conn = self._get_connection()
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        cursor.execute("""
            UPDATE backup_jobs
            SET status = ?, bytes_processed = ?, error_message = ?, updated_at = ?
            WHERE id = ?;
        """, (status, bytes_processed, error_message, now, job_id))
        conn.commit()

    def mark_backup_job_started(self, job_id: int, local_temp_path: str):
        conn = self._get_connection()
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        cursor.execute("""
            UPDATE backup_jobs
            SET status = 'downloading', attempt_count = attempt_count + 1,
                local_temp_path = ?, started_at = ?, updated_at = ?
            WHERE id = ?;
        """, (local_temp_path, now, now, job_id))
        conn.commit()

    def mark_backup_job_completed(self, job_id: int, s3_key: str, sha256_hash: str, file_size: int):
        conn = self._get_connection()
        cursor = conn.cursor()
        now = datetime.now().isoformat()
        cursor.execute("""
            UPDATE backup_jobs
            SET status = 'completed', s3_key = ?, sha256_hash = ?, file_size = ?,
                bytes_processed = ?, completed_at = ?, updated_at = ?, error_message = NULL
            WHERE id = ?;
        """, (s3_key, sha256_hash, file_size, file_size, now, now, job_id))
        conn.commit()

    def mark_backup_job_failed(self, job_id: int, error_message: str, retry_delay_seconds: int = 60):
        conn = self._get_connection()
        cursor = conn.cursor()
        now = datetime.now()
        next_retry = (now + timedelta(seconds=retry_delay_seconds)).isoformat()
        cursor.execute("""
            UPDATE backup_jobs
            SET status = 'failed', error_message = ?, next_retry_at = ?, updated_at = ?
            WHERE id = ?;
        """, (error_message, next_retry, now.isoformat(), job_id))
        conn.commit()

    def sync_chapter_backup_stats(self, channel_id: int, subject: str, chapter: str) -> Dict[str, Any]:
        """Calculates file counts and bytes for a chapter, updating chapter_backups."""
        conn = self._get_connection()
        cursor = conn.cursor()
        now = datetime.now().isoformat()

        cursor.execute("""
            SELECT 
                COUNT(*) as total_files,
                SUM(CASE WHEN j.status = 'completed' THEN 1 ELSE 0 END) as completed_files,
                SUM(CASE WHEN j.status = 'failed' AND j.attempt_count >= j.max_attempts THEN 1 ELSE 0 END) as failed_files,
                SUM(v.file_size) as total_bytes,
                SUM(CASE WHEN j.status = 'completed' THEN v.file_size ELSE 0 END) as backed_up_bytes
            FROM videos v
            LEFT JOIN backup_jobs j ON v.channel_id = j.channel_id AND v.message_id = j.message_id
            WHERE v.channel_id = ? AND v.subject = ? AND v.chapter = ?;
        """, (channel_id, subject, chapter))
        row = cursor.fetchone()

        total = row["total_files"] or 0
        completed = row["completed_files"] or 0
        failed = row["failed_files"] or 0
        tot_bytes = row["total_bytes"] or 0
        backed_bytes = row["backed_up_bytes"] or 0

        if total > 0 and completed == total:
            status = "COMPLETED"
            verification = "VERIFIED"
            completed_at = now
        elif completed > 0:
            status = "PARTIAL"
            verification = "UNVERIFIED"
            completed_at = None
        else:
            status = "PENDING"
            verification = "UNVERIFIED"
            completed_at = None

        cursor.execute("""
            INSERT INTO chapter_backups (
                channel_id, batch_name, subject, chapter_name, total_files,
                completed_files, failed_files, total_bytes, backed_up_bytes,
                status, verification_status, completed_at, last_updated_at
            ) VALUES (?, 'Batch 4.0', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(channel_id, subject, chapter_name) DO UPDATE SET
                total_files = excluded.total_files,
                completed_files = excluded.completed_files,
                failed_files = excluded.failed_files,
                total_bytes = excluded.total_bytes,
                backed_up_bytes = excluded.backed_up_bytes,
                status = excluded.status,
                verification_status = excluded.verification_status,
                completed_at = CASE WHEN excluded.status = 'COMPLETED' THEN COALESCE(chapter_backups.completed_at, excluded.completed_at) ELSE NULL END,
                last_updated_at = excluded.last_updated_at;
        """, (channel_id, subject, chapter, total, completed, failed, tot_bytes, backed_bytes,
              status, verification, completed_at, now))
        conn.commit()

        cursor.execute("""
            SELECT * FROM chapter_backups WHERE channel_id = ? AND subject = ? AND chapter_name = ?;
        """, (channel_id, subject, chapter))
        ch_row = cursor.fetchone()
        return dict(ch_row) if ch_row else {}

    def get_all_chapter_backups(self, channel_id: int) -> List[Dict[str, Any]]:
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT * FROM chapter_backups WHERE channel_id = ? ORDER BY subject ASC, chapter_name ASC;
        """, (channel_id,))
        return [dict(r) for r in cursor.fetchall()]

    def log_backup_history(
        self,
        channel_id: int,
        message_id: int,
        telegram_date: str,
        detected_at: str,
        download_completed_at: str,
        s3_uploaded_at: str,
        verified_at: str,
        original_filename: str,
        file_size: int,
        file_type: str,
        subject: str,
        chapter: str,
        s3_key: str,
        sha256_hash: str,
        status: str = "completed"
    ):
        from zoneinfo import ZoneInfo
        conn = self._get_connection()
        cursor = conn.cursor()
        now_ist = datetime.now(ZoneInfo("Asia/Kolkata"))
        created_date_ist = now_ist.strftime("%Y-%m-%d")

        cursor.execute("""
            INSERT INTO backup_history_log (
                message_id, telegram_date, detected_at, download_completed_at,
                s3_uploaded_at, verified_at, original_filename, file_size,
                file_type, subject, chapter, s3_key, sha256_hash, status, created_date_ist
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """, (
            message_id, telegram_date, detected_at, download_completed_at,
            s3_uploaded_at, verified_at, original_filename, file_size,
            file_type, subject, chapter, s3_key, sha256_hash, status, created_date_ist
        ))
        conn.commit()

    def get_backup_history_daily(self, channel_id: int, limit_days: int = 30) -> List[Dict[str, Any]]:
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT 
                created_date_ist,
                COUNT(*) as files_backed_up,
                SUM(file_size) as bytes_backed_up,
                COUNT(DISTINCT chapter) as chapters_touched,
                GROUP_CONCAT(DISTINCT subject) as subjects
            FROM backup_history_log
            GROUP BY created_date_ist
            ORDER BY created_date_ist DESC
            LIMIT ?;
        """, (limit_days,))
        return [dict(r) for r in cursor.fetchall()]

    def get_backup_vault_summary(self, channel_id: int) -> Dict[str, Any]:
        conn = self._get_connection()
        cursor = conn.cursor()
        cursor.execute("""
            SELECT 
                (SELECT COUNT(*) FROM videos WHERE channel_id = ?) as total_detected,
                (SELECT COUNT(*) FROM backup_jobs WHERE channel_id = ? AND status = 'completed') as s3_completed_files,
                (SELECT COUNT(*) FROM backup_jobs WHERE channel_id = ? AND status IN ('pending', 'downloading', 'uploading')) as pending_files,
                (SELECT COUNT(*) FROM backup_jobs WHERE channel_id = ? AND status = 'failed' AND attempt_count >= max_attempts) as failed_files,
                (SELECT COALESCE(SUM(file_size), 0) FROM backup_jobs WHERE channel_id = ? AND status = 'completed') as s3_backed_up_bytes,
                (SELECT COUNT(*) FROM chapter_backups WHERE channel_id = ?) as total_chapters,
                (SELECT COUNT(*) FROM chapter_backups WHERE channel_id = ? AND status = 'COMPLETED') as completed_chapters,
                (SELECT COUNT(*) FROM chapter_backups WHERE channel_id = ? AND status IN ('PENDING', 'PARTIAL')) as pending_chapters
        """, (channel_id, channel_id, channel_id, channel_id, channel_id, channel_id, channel_id, channel_id))
        row = cursor.fetchone()
        return dict(row) if row else {}

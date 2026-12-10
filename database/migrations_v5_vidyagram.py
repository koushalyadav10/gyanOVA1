"""
Idempotent Database Migration v5: Vidyagram Multi-Source Automated Video Backup Pipeline.
Safely extends the existing Prahaar SQLite database without altering or deleting Telegram data.
"""

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from utils.logger import setup_logger

logger = setup_logger("migrations_v5_vidyagram")

DEFAULT_VIDYAGRAM_COURSE_ID = "6ad5faa0308a95d039c38b1f"
DEFAULT_VIDYAGRAM_COURSE_URL = "https://www.vidyagram.online/user/courses/6ad5faa0308a95d039c38b1f"
DEFAULT_VIDYAGRAM_CHANNEL_ID = -900000001
VIDYAGRAM_MESSAGE_ID_BASE = 900000000

VALID_VIDYAGRAM_STATUSES = (
    "discovered",
    "awaiting_authorized_media",
    "queued",
    "processing",
    "uploaded",
    "verified",
    "published",
    "duplicate",
    "failed",
    "access_denied",
)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def run_migration_v5(db_path: str | Path) -> None:
    """Apply non-destructive Vidyagram schema migration and seed default source."""
    db_file = Path(db_path)
    db_file.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(db_file), timeout=30.0)
    try:
        conn.execute("PRAGMA foreign_keys = ON;")
        conn.execute("PRAGMA journal_mode = WAL;")
        cur = conn.cursor()

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS vidyagram_sources (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_type TEXT NOT NULL DEFAULT 'vidyagram',
                course_id TEXT NOT NULL UNIQUE,
                course_name TEXT NOT NULL DEFAULT 'Prahaar 4.0 (Vidyagram)',
                course_url TEXT,
                api_base_url TEXT,
                api_token_enc TEXT,
                webhook_secret TEXT,
                vidyagram_user_id TEXT,
                prahaar_channel_id INTEGER NOT NULL DEFAULT -900000001,
                sync_interval_seconds INTEGER NOT NULL DEFAULT 900,
                is_enabled INTEGER NOT NULL DEFAULT 1,
                is_paused INTEGER NOT NULL DEFAULT 0,
                last_sync_at TEXT,
                last_sync_status TEXT DEFAULT 'idle',
                last_error TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS vidyagram_lectures (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER NOT NULL,
                source_type TEXT NOT NULL DEFAULT 'vidyagram',
                course_id TEXT NOT NULL,
                course_name TEXT NOT NULL,
                subject TEXT NOT NULL DEFAULT 'General',
                chapter TEXT NOT NULL DEFAULT 'General',
                lecture_id TEXT NOT NULL,
                lecture_title TEXT NOT NULL,
                sequence_index INTEGER NOT NULL DEFAULT 1,
                video_duration INTEGER NOT NULL DEFAULT 0,
                thumbnail_ref TEXT,
                media_url TEXT,
                mime_type TEXT DEFAULT 'video/mp4',
                file_ext TEXT DEFAULT '.mp4',
                s3_key TEXT,
                file_size INTEGER NOT NULL DEFAULT 0,
                content_hash TEXT,
                content_fingerprint TEXT,
                backup_timestamp TEXT,
                sync_timestamp TEXT,
                import_status TEXT NOT NULL DEFAULT 'discovered'
                    CHECK (import_status IN (
                        'discovered',
                        'awaiting_authorized_media',
                        'queued',
                        'processing',
                        'uploaded',
                        'verified',
                        'published',
                        'duplicate',
                        'failed',
                        'access_denied'
                    )),
                attempt_count INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 5,
                next_retry_at TEXT,
                error_info TEXT,
                prahaar_channel_id INTEGER,
                prahaar_message_id INTEGER,
                is_deleted INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(course_id, lecture_id),
                FOREIGN KEY(source_id) REFERENCES vidyagram_sources(id) ON DELETE CASCADE
            );
            """
        )

        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_vg_lectures_status
            ON vidyagram_lectures(import_status, is_deleted, next_retry_at);
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_vg_lectures_hash
            ON vidyagram_lectures(content_hash);
            """
        )
        cur.execute(
            """
            CREATE INDEX IF NOT EXISTS idx_vg_lectures_msg
            ON vidyagram_lectures(prahaar_message_id);
            """
        )

        cur.execute(
            """
            CREATE TABLE IF NOT EXISTS vidyagram_sync_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                source_id INTEGER,
                course_id TEXT NOT NULL,
                trigger_type TEXT NOT NULL,
                status TEXT NOT NULL,
                discovered_count INTEGER NOT NULL DEFAULT 0,
                queued_count INTEGER NOT NULL DEFAULT 0,
                uploaded_count INTEGER NOT NULL DEFAULT 0,
                skipped_count INTEGER NOT NULL DEFAULT 0,
                failed_count INTEGER NOT NULL DEFAULT 0,
                message TEXT,
                started_at TEXT NOT NULL,
                completed_at TEXT,
                FOREIGN KEY(source_id) REFERENCES vidyagram_sources(id) ON DELETE CASCADE
            );
            """
        )

        now = _utc_now_iso()

        # Safe column migration for vidyagram_sources.vidyagram_user_id
        src_cols = [r[1] for r in cur.execute("PRAGMA table_info(vidyagram_sources);").fetchall()]
        if "vidyagram_user_id" not in src_cols:
            cur.execute("ALTER TABLE vidyagram_sources ADD COLUMN vidyagram_user_id TEXT;")

        # Safe CHECK-constraint upgrade if vidyagram_lectures was created without 'access_denied'
        tbl_sql_row = cur.execute(
            "SELECT sql FROM sqlite_master WHERE type='table' AND name='vidyagram_lectures';"
        ).fetchone()
        if tbl_sql_row and "access_denied" not in (tbl_sql_row[0] or ""):
            cur.execute("PRAGMA foreign_keys = OFF;")
            cur.execute("ALTER TABLE vidyagram_lectures RENAME TO vidyagram_lectures_old;")
            cur.execute(
                """
                CREATE TABLE vidyagram_lectures (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    source_id INTEGER NOT NULL,
                    source_type TEXT NOT NULL DEFAULT 'vidyagram',
                    course_id TEXT NOT NULL,
                    course_name TEXT NOT NULL,
                    subject TEXT NOT NULL DEFAULT 'General',
                    chapter TEXT NOT NULL DEFAULT 'General',
                    lecture_id TEXT NOT NULL,
                    lecture_title TEXT NOT NULL,
                    sequence_index INTEGER NOT NULL DEFAULT 1,
                    video_duration INTEGER NOT NULL DEFAULT 0,
                    thumbnail_ref TEXT,
                    media_url TEXT,
                    mime_type TEXT DEFAULT 'video/mp4',
                    file_ext TEXT DEFAULT '.mp4',
                    s3_key TEXT,
                    file_size INTEGER NOT NULL DEFAULT 0,
                    content_hash TEXT,
                    content_fingerprint TEXT,
                    backup_timestamp TEXT,
                    sync_timestamp TEXT,
                    import_status TEXT NOT NULL DEFAULT 'discovered'
                        CHECK (import_status IN (
                            'discovered',
                            'awaiting_authorized_media',
                            'queued',
                            'processing',
                            'uploaded',
                            'verified',
                            'published',
                            'duplicate',
                            'failed',
                            'access_denied'
                        )),
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    max_attempts INTEGER NOT NULL DEFAULT 5,
                    next_retry_at TEXT,
                    error_info TEXT,
                    prahaar_channel_id INTEGER,
                    prahaar_message_id INTEGER,
                    is_deleted INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    UNIQUE(course_id, lecture_id),
                    FOREIGN KEY(source_id) REFERENCES vidyagram_sources(id) ON DELETE CASCADE
                );
                """
            )
            cur.execute("INSERT INTO vidyagram_lectures SELECT * FROM vidyagram_lectures_old;")
            cur.execute("DROP TABLE vidyagram_lectures_old;")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_vg_lectures_status ON vidyagram_lectures(import_status, is_deleted, next_retry_at);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_vg_lectures_hash ON vidyagram_lectures(content_hash);")
            cur.execute("CREATE INDEX IF NOT EXISTS idx_vg_lectures_msg ON vidyagram_lectures(prahaar_message_id);")
            cur.execute("PRAGMA foreign_keys = ON;")

        # Ensure channels table exists (in case migration runs standalone in unit tests)
        cur.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='channels';"
        )
        if cur.fetchone():
            cur.execute(
                """
                INSERT OR IGNORE INTO channels (channel_id, title)
                VALUES (?, ?);
                """,
                (DEFAULT_VIDYAGRAM_CHANNEL_ID, "Vidyagram — Prahaar 4.0"),
            )

        cur.execute(
            """
            INSERT OR IGNORE INTO vidyagram_sources (
                source_type, course_id, course_name, course_url,
                prahaar_channel_id, sync_interval_seconds, is_enabled, is_paused,
                last_sync_status, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, 1, 0, 'idle', ?, ?);
            """,
            (
                "vidyagram",
                DEFAULT_VIDYAGRAM_COURSE_ID,
                "Prahaar 4.0 (Vidyagram)",
                DEFAULT_VIDYAGRAM_COURSE_URL,
                DEFAULT_VIDYAGRAM_CHANNEL_ID,
                900,
                now,
                now,
            ),
        )

        conn.commit()
        logger.info("Migration v5 (Vidyagram pipeline) verified successfully.")
    finally:
        conn.close()


def get_vidyagram_channel_id(conn: sqlite3.Connection, course_id: Optional[str] = None) -> int:
    cid = course_id or DEFAULT_VIDYAGRAM_COURSE_ID
    row = conn.execute(
        "SELECT prahaar_channel_id FROM vidyagram_sources WHERE course_id = ? LIMIT 1",
        (cid,),
    ).fetchone()
    return int(row[0]) if row and row[0] is not None else DEFAULT_VIDYAGRAM_CHANNEL_ID

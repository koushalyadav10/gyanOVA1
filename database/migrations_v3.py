"""
Database Schema Migration v3 for Prahaar 4.0.
Adds tables for Automated Telegram-to-AWS S3 Backup, Chapter Completion Tracking,
and Asia/Kolkata Daily Import History.
Zero impact on existing tables (videos, channels, quiz_reports).
"""

import sqlite3
import sys
from pathlib import Path

# Add project root to path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from utils.logger import setup_logger

logger = setup_logger("database_migration_v3")


def run_migration_v3(db_path: Path):
    logger.info(f"Applying Database Migration v3 to {db_path}...")
    with sqlite3.connect(str(db_path)) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA busy_timeout=60000;")
        cursor = conn.cursor()

        # 1. Persistent background backup job queue
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS backup_jobs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id INTEGER NOT NULL,
                message_id INTEGER NOT NULL,
                job_type TEXT DEFAULT 'backup',
                status TEXT DEFAULT 'pending',
                attempt_count INTEGER DEFAULT 0,
                max_attempts INTEGER DEFAULT 5,
                next_retry_at TEXT,
                error_message TEXT,
                local_temp_path TEXT,
                s3_key TEXT,
                sha256_hash TEXT,
                file_size INTEGER DEFAULT 0,
                bytes_processed INTEGER DEFAULT 0,
                started_at TEXT,
                completed_at TEXT,
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(channel_id, message_id)
            );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_backup_jobs_status ON backup_jobs(status);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_backup_jobs_channel_msg ON backup_jobs(channel_id, message_id);")

        # 2. Chapter Completion & Export Tracking Registry
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS chapter_backups (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id INTEGER NOT NULL,
                batch_name TEXT NOT NULL DEFAULT 'Batch 4.0',
                subject TEXT NOT NULL,
                chapter_name TEXT NOT NULL,
                total_files INTEGER DEFAULT 0,
                completed_files INTEGER DEFAULT 0,
                failed_files INTEGER DEFAULT 0,
                total_bytes INTEGER DEFAULT 0,
                backed_up_bytes INTEGER DEFAULT 0,
                status TEXT DEFAULT 'PENDING',
                verification_status TEXT DEFAULT 'UNVERIFIED',
                completed_at TEXT,
                last_updated_at TEXT,
                zip_s3_key TEXT,
                zip_size INTEGER DEFAULT 0,
                zip_generated_at TEXT,
                zip_download_token TEXT,
                token_expires_at TEXT,
                notification_sent INTEGER DEFAULT 0,
                notification_id TEXT,
                UNIQUE(channel_id, subject, chapter_name)
            );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chapter_backups_status ON chapter_backups(status);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_chapter_backups_sub_chap ON chapter_backups(subject, chapter_name);")

        # 3. Asia/Kolkata Daily Timeline & History Log
        cursor.execute("""
            CREATE TABLE IF NOT EXISTS backup_history_log (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                message_id INTEGER NOT NULL,
                telegram_date TEXT,
                detected_at TEXT NOT NULL,
                download_completed_at TEXT,
                s3_uploaded_at TEXT,
                verified_at TEXT,
                original_filename TEXT,
                file_size INTEGER,
                file_type TEXT,
                subject TEXT,
                chapter TEXT,
                s3_key TEXT,
                sha256_hash TEXT,
                status TEXT DEFAULT 'completed',
                created_date_ist TEXT NOT NULL
            );
        """)
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_history_date_ist ON backup_history_log(created_date_ist);")
        cursor.execute("CREATE INDEX IF NOT EXISTS idx_history_msg_id ON backup_history_log(message_id);")

        conn.commit()
    logger.info("Migration v3 applied successfully.")


if __name__ == "__main__":
    db_file = Path("data/courses.db")
    if db_file.exists():
        run_migration_v3(db_file)
        print("Migration v3 successfully executed on local data/courses.db")

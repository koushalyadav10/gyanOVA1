"""
Database Schema Migration v4 (Multi-User, RBAC, Session Revocation & Audit Logging) for Prahaar 4.0.
Preserves all existing tables and data (videos, channels, cbt_attempts, html_quizzes, backup_jobs, etc.).
"""

import sqlite3
import datetime
from pathlib import Path
from typing import Optional


def run_migration_v4(db_path: Path) -> None:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(str(db_path), timeout=30.0) as conn:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("PRAGMA busy_timeout=60000;")
        cur = conn.cursor()

        # 1. Roles
        cur.execute("""
            CREATE TABLE IF NOT EXISTS roles (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                description TEXT DEFAULT ''
            );
        """)
        for rname, rdesc in [
            ("super_owner", "Full unrestricted platform owner"),
            ("sub_admin", "Delegated admin with explicit permissions"),
            ("student", "Student with batch/individual content permissions"),
        ]:
            cur.execute("INSERT OR IGNORE INTO roles (name, description) VALUES (?, ?)", (rname, rdesc))

        # 2. Batches
        cur.execute("""
            CREATE TABLE IF NOT EXISTS batches (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                course_name TEXT NOT NULL DEFAULT 'Prahaar 4.0',
                channel_id INTEGER DEFAULT -1004454195218,
                description TEXT DEFAULT '',
                is_active INTEGER NOT NULL DEFAULT 1,
                created_at TEXT NOT NULL
            );
        """)
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        cur.execute(
            "INSERT OR IGNORE INTO batches (id, name, course_name, channel_id, description, is_active, created_at) "
            "VALUES (1, 'Prahaar 4.0 Main', 'Prahaar 4.0', -1004454195218, 'Default Prahaar 4.0 Batch', 1, ?)",
            (now_iso,),
        )

        # 3. Users (Owner, Sub-Admins, Students)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                student_code TEXT UNIQUE,
                name TEXT NOT NULL,
                mobile TEXT NOT NULL UNIQUE,
                email TEXT DEFAULT '',
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'student',
                course_name TEXT DEFAULT 'Prahaar 4.0',
                batch_id INTEGER DEFAULT NULL REFERENCES batches(id) ON DELETE SET NULL,
                status TEXT NOT NULL DEFAULT 'active',
                access_start_at TEXT DEFAULT '',
                access_expires_at TEXT DEFAULT '',
                session_version INTEGER NOT NULL DEFAULT 1,
                notes TEXT DEFAULT '',
                allowed_channel_ids TEXT DEFAULT '-1004454195218',
                last_login_at TEXT DEFAULT '',
                last_activity_at TEXT DEFAULT '',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL
            );
        """)
        user_cols = {r[1] for r in cur.execute("PRAGMA table_info(users)").fetchall()}
        if "allowed_channel_ids" not in user_cols:
            cur.execute("ALTER TABLE users ADD COLUMN allowed_channel_ids TEXT DEFAULT '-1004454195218';")

        vid_cols = {r[1] for r in cur.execute("PRAGMA table_info(videos)").fetchall()}
        if vid_cols and "source_channel_id" not in vid_cols:
            cur.execute("ALTER TABLE videos ADD COLUMN source_channel_id INTEGER DEFAULT NULL;")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_users_mobile ON users(mobile);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_users_role_status ON users(role, status);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_users_batch ON users(batch_id);")

        # 4. Sub-Admin Explicit Permissions
        cur.execute("""
            CREATE TABLE IF NOT EXISTS subadmin_permissions (
                user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                permissions_json TEXT NOT NULL DEFAULT '{}'
            );
        """)

        # 5. Server-Side Sessions & Devices
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                session_version INTEGER NOT NULL,
                device_category TEXT DEFAULT 'Desktop',
                browser TEXT DEFAULT 'Browser',
                user_agent TEXT DEFAULT '',
                ip_address TEXT DEFAULT '',
                is_revoked INTEGER NOT NULL DEFAULT 0,
                created_at TEXT NOT NULL,
                last_active_at TEXT NOT NULL,
                expires_at TEXT NOT NULL
            );
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_user_sessions_sid ON user_sessions(session_id);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_user_sessions_uid ON user_sessions(user_id, is_revoked);")

        # 6. Hybrid RBAC + Resource-Level Content Permissions & Overrides
        cur.execute("""
            CREATE TABLE IF NOT EXISTS content_permissions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scope_type TEXT NOT NULL,
                scope_id TEXT NOT NULL,
                resource_type TEXT NOT NULL,
                resource_key TEXT NOT NULL,
                effect TEXT NOT NULL DEFAULT 'deny',
                updated_by INTEGER DEFAULT NULL,
                updated_at TEXT NOT NULL,
                UNIQUE(scope_type, scope_id, resource_type, resource_key)
            );
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cp_scope ON content_permissions(scope_type, scope_id);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_cp_res ON content_permissions(resource_type, resource_key);")

        # 7. Per-User Watch Progress & Viewing Sessions
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_watch_progress (
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                message_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL DEFAULT -1004454195218,
                watch_status TEXT NOT NULL DEFAULT 'not_started',
                watch_progress_secs INTEGER NOT NULL DEFAULT 0,
                duration_seconds INTEGER NOT NULL DEFAULT 0,
                total_watch_secs INTEGER NOT NULL DEFAULT 0,
                view_sessions INTEGER NOT NULL DEFAULT 0,
                first_watched_at TEXT DEFAULT '',
                last_watched_at TEXT DEFAULT '',
                PRIMARY KEY(user_id, channel_id, message_id)
            );
        """)
        # Non-destructively upgrade legacy PK(user_id, message_id) -> PK(user_id, channel_id, message_id)
        uwp_info = cur.execute("PRAGMA table_info(user_watch_progress)").fetchall()
        pk_cols = [r[1] for r in uwp_info if r[5] > 0]
        if set(pk_cols) == {"user_id", "message_id"}:
            cur.execute("""
                CREATE TABLE user_watch_progress_v5 (
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    message_id INTEGER NOT NULL,
                    channel_id INTEGER NOT NULL DEFAULT -1004454195218,
                    watch_status TEXT NOT NULL DEFAULT 'not_started',
                    watch_progress_secs INTEGER NOT NULL DEFAULT 0,
                    duration_seconds INTEGER NOT NULL DEFAULT 0,
                    total_watch_secs INTEGER NOT NULL DEFAULT 0,
                    view_sessions INTEGER NOT NULL DEFAULT 0,
                    first_watched_at TEXT DEFAULT '',
                    last_watched_at TEXT DEFAULT '',
                    PRIMARY KEY(user_id, channel_id, message_id)
                );
            """)
            cur.execute("""
                INSERT OR IGNORE INTO user_watch_progress_v5
                (user_id, message_id, channel_id, watch_status, watch_progress_secs,
                 duration_seconds, total_watch_secs, view_sessions, first_watched_at, last_watched_at)
                SELECT user_id, message_id, COALESCE(channel_id, -1004454195218), watch_status,
                       watch_progress_secs, duration_seconds, total_watch_secs, view_sessions,
                       first_watched_at, last_watched_at
                FROM user_watch_progress;
            """)
            cur.execute("DROP TABLE user_watch_progress;")
            cur.execute("ALTER TABLE user_watch_progress_v5 RENAME TO user_watch_progress;")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_uwp_user ON user_watch_progress(user_id, last_watched_at);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_uwp_user_chan ON user_watch_progress(user_id, channel_id, last_watched_at);")

        # 8. Per-User Activity Events (PDF opens, Video starts, Quiz/CBT submits, Logins)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_activity_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                event_type TEXT NOT NULL,
                resource_type TEXT DEFAULT '',
                resource_id TEXT DEFAULT '',
                title TEXT DEFAULT '',
                subject TEXT DEFAULT '',
                chapter TEXT DEFAULT '',
                meta_json TEXT DEFAULT '{}',
                created_at TEXT NOT NULL
            );
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_uae_user_time ON user_activity_events(user_id, created_at);")

        # 9. Per-User Goals (daily goal, target exam)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS user_goals_v2 (
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                PRIMARY KEY(user_id, key)
            );
        """)

        # 10. Immutable Audit Logs
        cur.execute("""
            CREATE TABLE IF NOT EXISTS audit_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                actor_user_id INTEGER DEFAULT NULL,
                actor_name TEXT DEFAULT '',
                target_user_id INTEGER DEFAULT NULL,
                operation TEXT NOT NULL,
                before_json TEXT DEFAULT '{}',
                after_json TEXT DEFAULT '{}',
                ip_address TEXT DEFAULT '',
                created_at TEXT NOT NULL
            );
        """)
        cur.execute("CREATE INDEX IF NOT EXISTS idx_audit_time ON audit_logs(created_at);")
        cur.execute("CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_logs(target_user_id);")

        # 11. Ensure cbt_attempts & quiz_reports exist and include user_id for multi-user isolation
        cur.execute("""
            CREATE TABLE IF NOT EXISTS cbt_attempts (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                pdf_message_id INTEGER NOT NULL,
                video_message_id INTEGER DEFAULT NULL,
                quiz_key TEXT DEFAULT '',
                title TEXT NOT NULL,
                subject TEXT DEFAULT '',
                chapter TEXT DEFAULT '',
                total_questions INTEGER DEFAULT 0,
                correct INTEGER DEFAULT 0,
                wrong INTEGER DEFAULT 0,
                skipped INTEGER DEFAULT 0,
                score REAL DEFAULT 0.0,
                max_score REAL DEFAULT 0.0,
                accuracy REAL DEFAULT 0.0,
                total_time_secs INTEGER DEFAULT 0,
                details_json TEXT DEFAULT '[]',
                created_at TEXT NOT NULL,
                user_id INTEGER DEFAULT NULL
            );
        """)
        for tbl in ("cbt_attempts", "quiz_reports"):
            exists = cur.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (tbl,)
            ).fetchone()
            if exists:
                cols = {r[1] for r in cur.execute(f"PRAGMA table_info({tbl})").fetchall()}
                if "user_id" not in cols:
                    cur.execute(f"ALTER TABLE {tbl} ADD COLUMN user_id INTEGER DEFAULT NULL;")
                if tbl == "cbt_attempts":
                    if "video_message_id" not in cols:
                        cur.execute("ALTER TABLE cbt_attempts ADD COLUMN video_message_id INTEGER DEFAULT NULL;")
                    if "quiz_key" not in cols:
                        cur.execute("ALTER TABLE cbt_attempts ADD COLUMN quiz_key TEXT DEFAULT '';")

        # 12. Per-User Paused CBT Sessions (Cross-device / Multi-day Resume)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS cbt_paused_sessions (
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                message_id INTEGER NOT NULL,
                channel_id INTEGER NOT NULL DEFAULT -1004454195218,
                state_json TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                PRIMARY KEY(user_id, message_id)
            );
        """)

        conn.commit()

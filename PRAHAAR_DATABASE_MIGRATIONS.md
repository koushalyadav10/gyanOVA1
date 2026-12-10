# PRAHAAR 4.0 — Database Migrations & Schema Documentation

## 1. Pre-Migration Verified Backups
- **Production Server Backup:** `/opt/prahaar_lms/data/courses.db.bak_pre_multiuser` (`7.9 MB`, created via Python `sqlite3.Connection.backup()` in WAL mode).
- **Local Backup:** `data/courses.db.bak_20261128_233223`.

## 2. Migration v4 (`database/migrations_v4_multiuser.py`)
Non-destructive, idempotent migration preserving all 17 existing tables (`videos`, `channels`, `backup_jobs`, `html_quizzes`, `cbt_documents`, `cbt_questions`, `cbt_attempts`, etc.):
- **New Tables:**
  - `roles` (`super_owner`, `sub_admin`, `student`)
  - `batches` (default batch `1: Prahaar 4.0 Main`)
  - `users` (`student_code`, `name`, `mobile` UNIQUE, `password_hash`, `role`, `batch_id`, `status`, `access_start_at`, `access_expires_at`, `session_version`, `last_login_at`, `last_activity_at`)
  - `subadmin_permissions` (`user_id`, `permissions_json`)
  - `user_sessions` (`session_id`, `user_id`, `session_version`, `device_category`, `browser`, `ip_address`, `is_revoked`, `expires_at`)
  - `content_permissions` (`scope_type`, `scope_id`, `resource_type`, `resource_key`, `effect`)
  - `user_watch_progress` (`PRIMARY KEY(user_id, message_id)`, `watch_status`, `watch_progress_secs`, `total_watch_secs`, `view_sessions`, `first_watched_at`, `last_watched_at`)
  - `user_activity_events` (`user_id`, `event_type`, `resource_type`, `resource_id`, `created_at`)
  - `user_goals_v2` (`PRIMARY KEY(user_id, key)`)
  - `audit_logs` (`actor_user_id`, `target_user_id`, `operation`, `before_json`, `after_json`, `ip_address`, `created_at`)
- **Existing Table Extensions:** Added `user_id INTEGER DEFAULT NULL` to `cbt_attempts` and `quiz_reports`.

## 3. Rollback Instructions
1. Stop service: `sudo systemctl stop prahaar-lms`
2. Restore backup: `sudo cp /opt/prahaar_lms/data/courses.db.bak_pre_multiuser /opt/prahaar_lms/data/courses.db`
3. Start service: `sudo systemctl start prahaar-lms`

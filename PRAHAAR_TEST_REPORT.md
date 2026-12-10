# PRAHAAR 4.0 — Automated Acceptance Test Report

## Test Suite: `tests/test_multiuser_acceptance.py`
Executed via `pytest tests/test_multiuser_acceptance.py -v` using FastAPI `TestClient` against an isolated migrated SQLite WAL database.

### Results: `5 passed, 2 warnings in 8.26s`

| Test | Acceptance Criteria Verified | Result |
| :--- | :--- | :---: |
| `test_01_public_routes_blocked_and_no_signup_forgot_pw` | Unauthenticated `/api/*` → `401`; `/` → `302 /login`; `/api/auth/register` & `/api/auth/forgot-password` unavailable; `/login` → `200` | **PASSED** |
| `test_02_owner_creates_students_and_no_otp_login` | Owner mobile+password login (no OTP); `/owner` → `200`; create Student A & B; `/owner/student/{id}` & `/detail` → `200`; CSV & PDF reports export → `200` | **PASSED** |
| `test_03_student_isolation_and_telegram_owner_only` | Student mobile+password login; `/api/owner/*`, `/api/auth/status`, `/api/auth/request_otp`, `/api/vault/status`, `/api/backup/summary` → `403`; 5s watch = `in_progress` (not completed); Student B cannot see Student A's watch progress or CBT attempts | **PASSED** |
| `test_04_streaming_range_pdf_html_quizzes_and_permissions` | Authorized `Range: bytes=0-99` → `206` (100 bytes); PDF → `200`; HTML video & chapter quizzes → `200`; individual student `deny` overrides block `/api/stream/*`, `/api/pdf/*`, and `/api/items` with `403` | **PASSED** |
| `test_05_password_reset_suspend_revoke_and_expiry_immediate_invalidation` | Password reset immediately invalidates old password & active sessions (`401`); suspend immediately invalidates session (`401`) & blocks login (`403`); reactivate restores login; past `access_expires_at` blocks access; `audit_logs` records all actions | **PASSED** |

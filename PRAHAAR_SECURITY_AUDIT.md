# PRAHAAR 4.0 — Security Audit & Hardening Report

## Implemented Security Controls
1. **Argon2id Password Hashing (`core/auth_security.py`):** Uses `argon2.PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2, type=Argon2Type.ID)`. Plaintext passwords are never stored or logged.
2. **Immediate Session & Password Revocation:** Every token encodes `session_id`, `user_id`, `session_version`, and `exp`, signed with HMAC-SHA256. Password reset, suspension, or revocation increments `users.session_version` and sets `user_sessions.is_revoked = 1`, invalidating all active devices immediately.
3. **HttpOnly + SameSite=Lax + Secure Cookies:** `prahaar_session` cookie is `HttpOnly`, `SameSite=Lax`, and `Secure` over HTTPS.
4. **Brute-Force & Rate Limiting:** Sliding-window limiter (`8` failed logins per IP/mobile within `300s` → HTTP `429`).
5. **No Public Registration / No OTP / No Forgot Password:** Only Owner-created accounts can log in.
6. **Immediate-Revocation S3 Streaming Gateway:** Streams Range chunks directly from S3 via backend (`Cache-Control: no-store, private`) after verifying auth and RBAC on every request, eliminating long-lived presigned URL leaks.
7. **Removed Hardcoded AWS Fallback Keys (`cloud/s3_vault.py`):** Credentials now load strictly from `/opt/prahaar_lms/.env` (`chmod 600`) via `python-dotenv`.
8. **Telegram & Vault Isolation:** All Telegram OTP, session status, and private vault endpoints return `403 Forbidden` for students and sub-admins.
9. **Immutable Audit Logging (`audit_logs`):** Records actor, target, operation, before/after JSON, IP, and UTC timestamp; inaccessible to students.
10. **Security Headers:** `X-Content-Type-Options: nosniff` and `X-Frame-Options: SAMEORIGIN` added by `multiuser_auth_guard`.

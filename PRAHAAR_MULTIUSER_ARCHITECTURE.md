# PRAHAAR 4.0 — Multi-User System Architecture

## 1. Overview
Prahaar 4.0 has been transformed from a single-user LMS into a **centrally managed, multi-user educational streaming platform** controlled exclusively by the Platform Owner.

## 2. Core Components
- **Authentication & Session Revocation (`core/auth_security.py`, `web/auth_routes.py`):**
  - Mobile-number + password login only (no OTP, no public signup, no forgot-password).
  - Argon2id (`argon2-cffi`) password hashing.
  - HMAC-SHA256 signed `HttpOnly` cookie (`prahaar_session`) backed by server-side `user_sessions` and `users.session_version`.
  - Sliding-window rate limiting (`8` failed attempts / `300s` → HTTP `429`).
- **Hybrid RBAC + Resource-Level Permissions (`core/rbac.py`):**
  - Roles: `super_owner`, `sub_admin`, `student`.
  - Precedence: `super_owner` → Individual Student Override (`user`) → Batch Permission (`batch`) → Platform-Wide Visibility (`platform`).
- **Immediate-Revocation S3 Streaming Gateway (`web/server.py`):**
  - Replaces long-lived `307 Redirect` S3 presigned URLs with an authenticated streaming proxy (`s3_vault.client.get_object` in `512 KB` chunks) that verifies `users.status`, `session_version`, `access_expires_at`, and `check_content_access()` on **every HTTP Range request**, with `Cache-Control: no-store, private`.
- **Owner Control Console (`web/owner_routes.py`, `web/templates/owner_console.html`, `web/templates/owner_student_detail.html`):**
  - Full student CRUD, password reset, suspension/reactivation/revocation, batch management, content visibility manager, immutable audit logs, and individual student analytics in a new browser tab with CSV/PDF report exports.
- **Per-User Data Isolation:**
  - `user_watch_progress`, `user_activity_events`, `user_goals_v2`, and `cbt_attempts.user_id` ensure complete isolation between students.
- **Owner-Only Telegram & Vault Isolation:**
  - `/api/auth/request_otp`, `/api/auth/submit_otp`, `/api/auth/submit_2fa`, `/api/auth/status`, and `/api/vault/*` are restricted strictly to `super_owner`.

```mermaid
flowchart LR
    B["Student / Owner Browser"] -->|HTTPS :443| N["Nginx + Let's Encrypt"]
    N --> G["AuthGuardMiddleware\n(Cookie + session_version + status + expiry)"]
    G -->|"/login, /api/auth/login"| A["auth_routes.py\n(Argon2id + Rate Limiter)"]
    G -->|"/owner, /api/owner/*"| O["owner_routes.py\n(Owner/Sub-Admin RBAC)"]
    G -->|"/api/stream/{id}, /api/pdf/{id}"| R["RBAC check_content_access\n+ S3 Streaming Gateway (512KB Range)"]
    R --> S3[("AWS S3 Vault")]
    G --> DB[("SQLite WAL\ncourses.db")]
```

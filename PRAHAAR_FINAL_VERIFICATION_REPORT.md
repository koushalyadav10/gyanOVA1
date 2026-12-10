# PRAHAAR 4.0 — Final Post-Deployment End-to-End Verification Report

> **Target Environment:** `https://3-108-194-250.sslip.io` (AWS Lightsail `ap-south-1`)  
> **Verification Date:** 2026-11-29 IST  
> **Scope:** Live Production API + Database + S3 Range Gateway + Browser Desktop (`1280x800`) & Mobile (`360x800`) + PWA

---

## A. Verified Working Features (Tested Live & Automated)
1. **Super Owner Account & 7-Day Session Persistence:**
   - Verified Owner login via mobile + password (`POST /api/auth/login` → `200 OK`, `role: super_owner`, `Max-Age=604800` = 7 days).
   - One-time `.owner_bootstrap` file was consumed and removed after Owner credentials were configured.
2. **2-Device Concurrent Login Limit & 1-Day Student Session TTL:**
   - Students receive a 1-day (`Max-Age=86400`) session cookie.
   - Logging in on Device 1 and Device 2 succeeds (`200 OK`); attempting a **3rd concurrent login** is blocked with **`403 Forbidden`** until an existing session is logged out or revoked by the Owner.
3. **Student Lifecycle & Immediate Revocation:**
   - Verified disposable student creation (`POST /api/owner/students`), password reset (immediately invalidates old password & active sessions with `401`), suspension (`401` active session, `403` new login), reactivation (`200`), and safe soft-delete cleanup.
   - Verified access expiry (`access_expires_at` in past → `401` active / `403` login) in automated suite (`5 passed in 5.12s`).
4. **Per-Student Data Isolation & RBAC:**
   - Verified Student B cannot see Student A's `user_watch_progress` or `cbt_attempts`.
   - Verified Students receive **`403 Forbidden`** on `/api/owner/*`, `/api/auth/status`, `/api/auth/request_otp`, `/api/vault/*`, `/api/backup/*`, `/api/scan/*`.
5. **Owner Console, Student Detail & CSV/PDF Reports:**
   - Verified `/owner`, `/api/owner/dashboard`, `/owner/student/{id}`, `/api/owner/students/{id}/detail`, and real DB-backed **CSV** and **PDF** report exports (`200 OK`).
6. **Authenticated S3 Streaming Gateway, PDFs, HTML Quizzes & Permissions:**
   - Verified `GET /api/stream/548` with `Range: bytes=0-2047` returns **`206 Partial Content`** (`2048` bytes, `Cache-Control: no-store, private`).
   - Verified hiding video `548` for a student immediately blocks Range requests with **`403 Forbidden`**, and clearing the override immediately restores **`206 Partial Content`**.
   - Verified `GET /api/pdf/549` (`200`), `GET /api/quiz/video/548` (`200`), and `GET /api/quiz/chapter?subject=Mathematics&chapter=Digital%20Sum` (`200`).
7. **Background Daemons (`BackupWorker` & `VaultCloner`):**
   - Verified `prahaar-lms.service` is `active` with `BackupWorker`, `VaultCloner`, and Telethon live listener running.

## B. Bugs Found & Fixed During Verification
1. **Fresh-DB `cbt_attempts` missing table (`migrations_v4_multiuser.py`):** Fixed by creating `cbt_attempts` (with `user_id`, `video_message_id`, `quiz_key`) inside `run_migration_v4`.
2. **Local PDF fast-serve fallback (`web/server.py`):** Added `local_file_path` check before falling back to Telegram download.
3. **2-Device Concurrent Limit Added (`web/auth_routes.py`):** Enforced max `2` active non-revoked sessions per student (`403` on 3rd device).
4. **5s–8s Uvicorn Startup Window (`502` immediately after `systemctl restart`):** Confirmed transient during service restart while Telethon/FastAPI initialize.

## C. Remaining Risks & Limitations
- **913 MiB Lightsail RAM:** Uvicorn + Telethon + RapidOCR + S3 Range proxy share one instance (backed by 2 GiB Swap); concurrent heavy PDF OCR or many simultaneous Range streams should be monitored.
- **Single-Node SQLite SPOF:** Automated off-box `courses.db` snapshots to S3 are recommended.
- **Transient 502 on Restart:** Nginx returns 502 for ~6–8 seconds during `systemctl restart prahaar-lms`.
- **Previously Downloaded Local Files:** Files already saved locally on a student's device cannot be remotely recalled.

## D. Desktop, Mobile (`360x800`) & PWA Testing Results
- **Desktop (`1280x800` `/login`):** `200 OK`, zero horizontal overflow (`1280x800`), centered card, Mobile + Password only (0 `<a>` links, no OTP/Forgot Password/Signup), 0 console errors.
- **Mobile (`360x800` `/login`):** `200 OK`, zero horizontal overflow (`360x800`), clean `324px` centered card with 18px margins, readable inputs & `Sign In →` button, 0 console errors.
- **PWA Assets:** `/manifest.json` (`200 OK`) and `/service-worker.js` (`200 OK`, `CACHE_NAME = 'prahaar-shell-v8'`) verified live.

## E. Safe Owner First-Login Instructions
1. Open `https://3-108-194-250.sslip.io/login` on desktop or mobile.
2. Sign in with your configured Owner mobile number and password (session persists for **7 days** unless you manually log out).
3. Click **👑 Owner Console** (`/owner`) to create students, assign batches, manage permissions, and view student reports.

## F. Production Deployment Status
- **Status:** **LIVE & ACTIVE** (`prahaar-lms.service: active`, `nginx.service: active`, TLS via Let's Encrypt on `3-108-194-250.sslip.io`).
- **Pre-Migration Backup:** `/opt/prahaar_lms/data/courses.db.bak_pre_multiuser` (`7.9 MB`) preserved on server.

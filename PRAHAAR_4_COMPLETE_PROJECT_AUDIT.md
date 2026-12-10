# PRAHAAR 4.0 — Complete Project Discovery & Technical Audit

> **Audit Mode:** Strictly Read-Only Discovery & Documentation  
> **Live Production Host:** `https://3-108-194-250.sslip.io` (AWS Lightsail `ap-south-1`, `3.108.194.250`)  
> **Repository Root:** `C:\Users\hp\.gemini\antigravity\scratch\telegram_course_downloader` (`/opt/prahaar_lms` on server)

---

## 1. Project Overview

**Prahaar 4.0** (branded in the UI as **PrahaarTube**) is a self-hosted, YouTube-style educational video streaming, cloud backup, and Computer-Based Test (CBT) practice platform built around Vidyagram's competitive-exam course content (Mathematics, Reasoning, English, General Studies, Science, Static GK, Computer).

It combines:
- A **Telegram MTProto ingestion engine** (Telethon) that discovers lectures, PDFs, DPPs, and `.html` quiz sheets from private/source Telegram channels (`-1004454195218` *Prahaar 4.0*, plus 2 additional indexed channels).
- An **AWS S3 Cloud Vault** (`prahaar-course-vault-324200381281` in `ap-south-1`) with presigned HTTP 307 streaming and fallback **Telegram MTProto HTTP Range streaming**.
- A **FastAPI + Vanilla JS PWA web portal** (`web/server.py`, `web/templates/index.html`, `web/templates/quiz_runner.html`) plus an optional **PySide6 desktop GUI** (`app.py`, `gui/`).
- A **Private Telegram Vault Cloner** (`core/vault_cloner.py`) that mirrors videos, PDFs, and HTML quizzes into a structured Telegram forum supergroup with pinned chapter indexes.

---

## 2. Project Purpose & Objectives

1. **Zero-Friction Course Consumption:** Turn messy, chronological Telegram channel feeds into a structured Subject → Chapter → Lecture YouTube-like LMS.
2. **Instant Seeking & Low-Bandwidth Playback:** Stream large MKV/MP4 lectures (`300 MB–1+ GB`) directly via AWS S3 presigned URLs or 512 KB MTProto Range chunks without downloading entire courses to phone/PC storage.
3. **Integrated Notes & CBT Practice:** Pair every lecture with its Class Notes/DPP PDFs (Split-Screen Reader + PDF-to-CBT OCR Exam Engine) and Telegram `.html` Practice Quizzes (`Practice That Video` + merged `Whole Chapter Practice Sheet`).
4. **Permanent Cloud & Telegram Redundancy:** Back up all Telegram assets to AWS S3 (`115.10 GB` / `984` objects currently) and clone them sequentially into a private Telegram supergroup.

---

## 3. Complete Technology Stack

| Layer | Technology / Library | Verified Version / Details |
| :--- | :--- | :--- |
| **Backend Web Framework** | **FastAPI** + **Starlette** + **Uvicorn** | `fastapi>=0.110.0`, `uvicorn[standard]>=0.28.0`, `GZipMiddleware` |
| **Database** | **SQLite 3** (`WAL` mode) | `PRAGMA journal_mode=WAL`, `synchronous=NORMAL`, `17` tables |
| **Telegram Client** | **Telethon** (MTProto API) | `telethon>=1.36.0`, custom `AsyncLoopThread` + WAL-patched `SQLiteSession` |
| **Cloud Object Storage** | **AWS S3** (`boto3>=1.34.0`) | Bucket `prahaar-course-vault-324200381281` (`ap-south-1`), presigned URLs |
| **PDF & OCR Engine** | **PyMuPDF (`fitz`)**, **RapidOCR (`rapidocr-onnxruntime`)**, **Pillow** | `PyMuPDF>=1.24.0`, `rapidocr-onnxruntime>=1.3.0`, `Pillow>=10.0.0` |
| **Frontend Web / PWA** | **Vanilla HTML5 / CSS3 / ES6 JS** + **MathJax v3** | Single-page shell (`index.html`), dedicated `quiz_runner.html`, `manifest.json`, `service-worker.js` |
| **Desktop GUI (Optional)** | **PySide6** | `gui/` (`MainWindow`, `dashboard.py`, `login_dialog.py`) |
| **Reverse Proxy & TLS** | **Nginx** + **Let's Encrypt (Certbot)** | HTTP/2 on `:443` → `127.0.0.1:8080`, `client_max_body_size 500M` |
| **Process Manager & Hosting** | **AWS Lightsail** (Ubuntu) + **systemd** | `prahaar-lms.service`, `913 MiB` RAM + `2.0 GiB` Swap, `39 GB` disk (`25%` used) |

---

## 4. Complete Folder Structure

```text
telegram_course_downloader/
├── app.py                        # Desktop PySide6 entry point (or headless `--web` mode)
├── requirements.txt              # Python dependencies (FastAPI, Uvicorn, Telethon, boto3, PyMuPDF, RapidOCR, Pillow)
├── config/
│   ├── settings.py               # AppSettings, paths, supported video/doc extensions & MIME types
│   └── user_config.json          # Local Telegram API ID/hash & runtime preferences (sensitive)
├── core/
│   ├── telegram_client.py        # TelegramAuthManager (OTP, 2FA, WAL session patch, AsyncLoopThread)
│   ├── channel_scanner.py        # ChannelScanner & TelegramLinkParser (incremental/full message scan)
│   ├── classifier.py             # Content classification (Subject, Chapter, Sequence)
│   ├── organizer.py              # Filename resolution & folder organization
│   ├── stream_engine.py          # StreamEngine (HTTP Range streaming, 512KB MTProto chunk cache, prewarm)
│   ├── backup_worker.py          # Background S3 backup worker (Telegram -> temp -> SHA-256 -> S3)
│   ├── vault_cloner.py           # Private Telegram Forum Supergroup cloner + Pinned Chapter Indexer
│   ├── pdf_cbt_parser.py         # PyMuPDF + RapidOCR PDF-to-CBT question/option cropper & parser
│   ├── cbt_validator.py          # Validation rules for OCR-parsed CBT questions
│   ├── html_quiz_manager.py      # Telegram .html quiz parser (UNIVERSAL_DATA/testData), video matcher, chapter merger
│   ├── document_ingestor.py      # Document ingestion & classification helper
│   ├── chapter_exporter.py       # Chapter ZIP export generator & S3 upload
│   ├── media_downloader.py       # Local media downloader for desktop mode
│   └── share_tunnel.py           # Cloudflare quick-tunnel manager for local sharing
├── cloud/
│   ├── s3_vault.py               # S3VaultManager (presigned URLs, multipart upload, SHA-256)
│   ├── s3_vault_sync.py          # S3 sync utilities
│   ├── notifier.py               # Chapter completion notifications
│   ├── remote_exec.py            # Lightsail SSH execution helper
│   ├── aws_deployer.py / deploy_update.py / setup_https.py / launch_lightsail.py
├── database/
│   ├── db_manager.py             # Thread-safe DatabaseManager (SQLite WAL, CRUD, analytics queries)
│   ├── migrations_v3.py          # v3 schema migration (backup_jobs, chapter_backups, backup_history_log)
│   └── models.py                 # Dataclasses/Enums (ChannelInfo, VideoRecord, DownloadStatus, WatchStatus, QuizRecord)
├── web/
│   ├── server.py                 # FastAPI application (72 routes, real-time Telegram listener, startup tasks)
│   ├── server_runner.py          # Background Uvicorn launcher for desktop app
│   ├── static/                   # PWA manifest.json, service-worker.js, icons (192/512/maskable/favicon)
│   └── templates/
│       ├── index.html            # Main YouTube-style SPA (browse, watch, split PDF, CBT modal, analytics, vault)
│       └── quiz_runner.html      # Dedicated HTML Quiz Runner (Timed CBT + Instant Practice + MathJax)
├── gui/                          # PySide6 desktop GUI (main_window.py, dashboard.py, login_dialog.py, etc.)
├── utils/                        # filename_utils.py, logger.py, thumbnail_generator.py
├── deploy_lightsail/             # Dockerfile, docker-compose.yml, setup_lightsail.sh, LIGHTSAIL_DEPLOYMENT_GUIDE.md
└── tests/                        # Pytest suite (database, classifier, parser, stream_engine, web_api)
```

---

## 5. System Architecture & Diagrams

### 5.1 High-Level System Architecture

```mermaid
flowchart LR
    TG["Telegram Channels\n(-1004454195218 Prahaar 4.0)"] -->|Telethon MTProto\nLive Listener + Scan| BE["FastAPI Backend\n(Uvicorn :8080)"]
    BE -->|WAL Read/Write| DB[("SQLite WAL\ncourses.db\n17 Tables")]
    BE -->|Background BackupWorker| S3[("AWS S3 Vault\nprahaar-course-vault\n115.10 GB")]
    BE -->|VaultCloner| PV["Private Telegram\nForum Supergroup"]
    User["Student Browser / PWA"] -->|HTTPS :443| NX["Nginx Reverse Proxy\n(Let's Encrypt TLS)"]
    NX --> BE
    User -->|HTTP 307 Presigned Redirect\nRange Bytes| S3
```

### 5.2 Video Import Pipeline

```mermaid
flowchart TD
    A["Telegram Post Detected\n(Live NewMessage / Incremental Scan)"] --> B["ChannelScanner._detect_video_media"]
    B -->|Video / PDF| C["ContentOrganizer + Classifier\n(Subject, Chapter, Sequence)"]
    B -->|.html Quiz| H["html_quiz_manager.upsert_html_quiz\nParse JSON & Match to Video"]
    C --> D["Insert/Update `videos` table"]
    D --> E["populate_backup_jobs -> `backup_jobs` (pending)"]
    E --> F["BackupWorker: Download -> SHA-256 -> S3 Upload"]
    F --> G["Update `backup_jobs` (completed + s3_key)\n& `backup_history_log`"]
    G --> I["VaultCloner: Clone sequentially to Private Channel\n(Video -> PDF -> HTML Quiz) + Pin Index"]
```

### 5.3 Video Playback Pipeline

```mermaid
flowchart TD
    U["User Clicks Lecture Card"] --> W["openVideoTheater(item)"]
    W --> S["GET /api/stream/{message_id}\n(Optional Study Pass check)"]
    S -->|1. In-Memory Presigned Cache Hit| R["307 Redirect -> S3 Presigned URL\n(Direct Browser Range Requests)"]
    S -->|2. DB backup_jobs/history s3_key Hit| P["Generate 2h S3 Presigned URL -> Cache 1h -> 307"]
    S -->|3. Not in S3 yet| T["StreamEngine.prepare_stream_response\nLocal Cache or Telethon 512KB MTProto Chunks"]
    W --> Q["GET /api/quiz/video/{message_id}\nLoad 'Practice That Video' + 'Whole Chapter Sheet'"]
```

### 5.4 Database Entity Relationships

```mermaid
erDiagram
    channels ||--o{ videos : "channel_id"
    channels ||--o{ backup_jobs : "channel_id"
    channels ||--o{ chapter_backups : "channel_id"
    channels ||--o{ quiz_reports : "channel_id"
    videos ||--o| backup_jobs : "channel_id + message_id"
    videos ||--o{ html_quizzes : "matched_video_message_id"
    videos ||--o{ cbt_attempts : "video_message_id / pdf_message_id"
    cbt_documents ||--o{ cbt_questions : "doc_id"
    vault_topics ||--o{ vault_chapter_indexes : "vault_id + subject"
```

### 5.5 Telegram Authentication Flow

```mermaid
flowchart LR
    A["POST /api/auth/request_otp"] --> B["TelegramClient.send_code_request"]
    B --> C["User enters OTP"]
    C --> D["POST /api/auth/submit_otp"]
    D -->|Success| F["Authorized Session\nsessions/telegram_downloader_user.session"]
    D -->|SessionPasswordNeededError| E["POST /api/auth/submit_2fa"]
    E --> F
```

---

## 6. Feature-by-Feature Inventory & Status

| # | Feature | Frontend Component (`index.html` / `quiz_runner.html`) | Backend API (`web/server.py`) | Storage / DB | Status |
| :--- | :--- | :--- | :--- | :--- | :--- |
| 1 | **Homepage & Continue Learning** | `browseFeedView`, `renderContinueLearning()`, `renderMainGrid()` | `GET /api/items`, `GET /api/watch_states` | `videos` | **Fully Implemented & Working** |
| 2 | **Navigation Bar & Sidebar** | Top header, collapsible `mainSidebar`, subject subscriptions, mobile quick bar | `GET /api/channels/list`, `GET /api/courses` | `channels`, `videos` | **Fully Implemented & Working** |
| 3 | **Subject & Chapter Organization** | `chaptersView`, `renderChaptersGrid()`, `chapterBreadcrumbBar` | `GET /api/items` (client-side grouping) | `videos` | **Fully Implemented & Working** |
| 4 | **Search & Filtering** | `mainSearchContainer`, filter chips (`All`, `Videos`, `PDFs`, `Unwatched`, `Watched`) | Client-side filtering on loaded `allItems` | `videos` | **Fully Implemented & Working** |
| 5 | **Video Player & Theater Mode** | `watchModeView`, HTML5 `<video>`, 2x speed, Vocal Clarity (WebAudio), PIP, Fullscreen, Resume | `GET /api/stream/{message_id}`, `POST /api/watch/{message_id}` | S3 Presigned / `StreamEngine`, `videos` | **Fully Implemented & Working** |
| 6 | **Attached PDFs & Split View** | `notesPane`, `splitPdfContainer`, `pdfModal`, Dark Mode invert | `GET /api/pdf/{message_id}` | S3 Presigned / `cache/pdfs` | **Fully Implemented & Working** |
| 7 | **PDF-to-CBT Exam Engine** | `cbtExamModal` (mobile Vivo 360x800 + desktop), `cbtCalcDrawer`, `cbtNoteDrawer` | `GET /api/cbt/pdf/{id}`, `/api/cbt/image/...`, `/api/cbt/attempts` | `cbt_documents`, `cbt_questions`, `cbt_attempts` | **Fully Implemented & Working** |
| 8 | **HTML Video Quizzes (`Practice That Video`)** | `btnPracticeVideoQuick`, `videoHtmlQuizStrip`, `quiz_runner.html` | `GET /api/quiz/video/{id}`, `GET /quiz/video/{id}`, `POST /api/cbt/attempts` | `html_quizzes`, `cbt_attempts` | **Fully Implemented & Working** |
| 9 | **Whole Chapter Practice Sheet** | `wholeChapterPracticePlaylistCard` at end of `playlistItemsList` | `GET /api/quiz/chapter`, `GET /quiz/chapter` | `html_quizzes`, `cbt_attempts` | **Fully Implemented & Working** |
| 10 | **Watch History & Progress** | `historyView`, `historyGroupedContainer`, `watchStatusPill` | `GET /api/history`, `POST /api/watch/{id}`, `POST /api/watch_status/{id}` | `videos` | **Fully Implemented & Working** |
| 11 | **Analytics, Streak & Daily Goal** | `analyticsDashboardView`, `streakModal`, `goalEditModal`, `targetExamModal` | `GET /api/analytics/summary`, `/api/stats/streak`, `POST /api/analytics/goal` | `videos`, `cbt_attempts`, `user_goals` | **Fully Implemented & Working** |
| 12 | **Cloud Vault & History-Sync** | `syncHistoryView`, `syncTimelineContainer`, `vaultModal` | `GET /api/sync/timeline`, `/api/backup/summary`, `/api/vault/*` | `backup_jobs`, `backup_history_log`, `vault_*` | **Fully Implemented & Working** |
| 13 | **Share & Study Pass** | `shareModal`, `studyPassModal` | `POST /api/study_pass/create`, `/verify/{token}`, `/revoke/{token}` | `study_passes` | **Implemented (Auth enforcement partial — see Phase 9)** |
| 14 | **Telegram Account Auth Modal** | `authModal` | `GET /api/auth/status`, `POST /api/auth/request_otp`, `/submit_otp`, `/submit_2fa` | `sessions/*.session` | **Fully Implemented & Working** |
| 15 | **User Accounts / Multi-User Login** | None (single-tenant candidate UI) | None | None | **Not Implemented (Single-User Design)** |
| 16 | **Separate Admin Dashboard** | None (admin/sync/vault controls live in main sidebar) | `/api/backup/*`, `/api/vault/*`, `/api/scan/*` | `backup_jobs`, `vault_*` | **Partially Implemented (No RBAC/Admin auth)** |
| 17 | **Chapter ZIP Export** | Triggered via backup/chapter controls | `POST /api/backup/export/generate`, `GET /api/backup/export/{token}` | `chapter_backups`, S3 `exports/` | **Implemented but Not Verified end-to-end in this audit** |
| 18 | **Legacy Manual Quiz (`quiz_reports`)** | `Log Manual Test Score` in `quizPane` | `GET /api/quiz/{id}`, `POST /api/quiz/{id}` | `quiz_reports` (1 row) | **Fully Implemented & Working (legacy alongside `cbt_attempts`)** |

---

## 7. Video Streaming & Storage Architecture

1. **Primary Path (S3 Presigned Redirect — 941+ Prahaar 4.0 objects in S3):**
   - `GET/HEAD /api/stream/{message_id}` checks an in-memory 1-hour presigned cache (`_stream_presigned_cache`), then queries `backup_jobs` / `backup_history_log` for `s3_key`.
   - Generates a **2-hour AWS S3 presigned URL** via `s3_vault.generate_presigned_url()` and returns **`HTTP 307 Redirect`** with CORS headers.
   - The browser's `<video>` element handles **HTTP `Range: bytes=...` requests directly against AWS S3**, enabling instant seeking, scrubbing, and zero bandwidth load on the 913 MiB Lightsail VPS.
   - At 85%+ playback progress, the frontend calls `/api/stream/warm_url/{next_message_id}` to pre-populate the next lecture's presigned URL.
2. **Fallback Path (Local Cache / Live Telegram MTProto):**
   - If not yet backed up to S3, `StreamEngine.prepare_stream_response()` streams `512 KB` chunks (`CHUNK_SIZE = 524288`, matching Telegram MTProto's max RPC part limit) via `GetFileRequest` serialized by `_mtproto_lock`, with a background `StreamPrefetcher` daemon caching header/tail `moov` atoms into `cache/chunks/`.
3. **Adaptive Bitrate / HLS:** **Not implemented** — videos are served as raw progressive MP4/MKV files via byte-range requests.
4. **Thumbnails:** `GET /api/thumbnail/{message_id}` checks S3 `thumbs/{message_id}.jpg`, local `cache/thumbs/`, or extracts Telegram `thumb=-1`, falling back to `generate_card_svg()` (`utils/thumbnail_generator.py`).

---

## 8. Telegram Integration

- **Client & Concurrency:** `core/telegram_client.py` wraps Telethon (`DEFAULT_PORT = 443`) on a dedicated `AsyncLoopThread` (`TelethonAsyncLoop`) and monkey-patches `SQLiteSession._cursor` to enable `PRAGMA journal_mode=WAL` and `busy_timeout=60000` so multi-threaded FastAPI/workers avoid `database is locked`.
- **Discovery & Ingestion:**
  - `web/server.py` registers `@client.on(events.NewMessage(chats=AUTO_SYNC_CHANNELS))` for instant ingestion of new videos, PDFs, and `.html` quizzes.
  - `ChannelScanner.scan_channel_async(..., incremental=True)` resumes from `channels.last_scanned_message_id` and deduplicates via `UNIQUE(channel_id, message_id)` in `videos` and `UNIQUE(message_id)` in `html_quizzes`.
- **Private Vault Cloner (`core/vault_cloner.py`):** Clones items sequentially (`Video → PDF → HTML Quiz`) into a Telegram forum supergroup (`vault_topics`, `vault_cloned_items`, `vault_chapter_indexes`), reading small files/PDFs from S3 in-memory and streaming large videos via temp files only when `is_video_stream_active()` is false.
- **Independence from Telegram:** Already-synced videos (`1,169` completed `backup_jobs`), PDFs, and all `134` `html_quizzes` (stored in `courses.db` + `cache/html_quizzes/`) **work 100% independently of Telegram** via S3 presigned URLs and local SQLite.

---

## 9. Database Schema (Live Production SQLite WAL — 17 Tables)

| Table | Rows | Key Columns & Purpose |
| :--- | :---: | :--- |
| `channels` | `3` | `channel_id` (PK), `title`, `username`, `last_scanned_message_id`, `last_scanned_at` |
| `videos` | `1,827` | `id` (PK), `channel_id` (FK), `message_id`, `subject`, `chapter`, `sequence_index`, `mime_type`, `file_size`, `duration_seconds`, `watch_status`, `watch_progress_secs` |
| `backup_jobs` | `1,826` | `id` (PK), `channel_id`, `message_id`, `status` (`completed`: 1169, `paused`: 599, `pending`: 54, `failed`: 3, `downloading`: 1), `s3_key`, `sha256_hash` |
| `backup_history_log` | `1,169` | Audit log of completed S3 backups with `s3_key`, `sha256_hash`, `created_date_ist` |
| `chapter_backups` | `49` | Chapter-level backup completion counts, `zip_s3_key`, `zip_download_token` |
| `html_quizzes` | `134` | `message_id` (UNIQUE), `matched_video_message_id`, `subject`, `chapter`, `quiz_label`, `lec_num`, `quiz_num`, `questions_json`, `raw_html_path` |
| `cbt_documents` | `41` | OCR-parsed PDF test metadata (`doc_id` PK, `total_questions`, `valid_count`, `needs_review_count`) |
| `cbt_questions` | `1,099` | Parsed PDF question bounding boxes (`rect_json`, `option_rects_json`, `answer`, `confidence`) |
| `cbt_attempts` | `17` | Unified CBT & HTML quiz attempt history (`pdf_message_id`, `video_message_id`, `quiz_key`, `score`, `max_score`, `accuracy`, `details_json`, `created_at`) |
| `quiz_reports` | `1` | Legacy manual quiz scores per `(channel_id, message_id)` |
| `study_passes` | `13` | Time-limited share tokens (`token` PK, `expires_at`, `is_revoked`, `target_message_id`) |
| `user_goals` | `4` | Key-value store for daily study goal & target exam countdown |
| `vault_config` | `2` | Active private vault channel ID & title |
| `vault_topics` | `5` | Subject → Telegram forum `topic_id` mapping |
| `vault_cloned_items` | `1,139` | `source_message_id` → `dest_message_id`, `media_type` (`video`, `pdf`, `html`) |
| `vault_chapter_indexes` | `32` | Pinned index message IDs per `(vault_id, subject, chapter, part_index)` |
| `folder_overrides` | `0` | Custom `(subject, chapter)` regex/pattern overrides |

---

## 10. Backend & API Architecture (`web/server.py` — 72 Endpoints)

- **Core Pages & PWA:** `/`, `/quiz/video/{video_message_id}`, `/quiz/chapter`, `/manifest.json`, `/service-worker.js`, `/favicon.*`, `/icon-*.png`.
- **Content & Streaming:** `/api/courses`, `/api/items`, `/api/stream/{message_id}`, `/api/stream/warmup/{message_id}`, `/api/stream/warm_url/{message_id}`, `/api/pdf/{message_id}`, `/api/thumbnail/{message_id}`.
- **CBT & HTML Quizzes:** `/api/cbt/upload`, `/api/cbt/status/{doc_id}`, `/api/cbt/review/{doc_id}`, `/api/cbt/question/{doc_id}/{q_num}`, `/api/cbt/pdf/{message_id}`, `/api/cbt/image/{message_id}/{q_num}`, `/api/cbt/opt_image/{message_id}/{q_num}/{opt}`, `/api/cbt/preload/{message_id}`, `/api/cbt/attempts` (GET/POST), `/api/quiz/video/{video_message_id}`, `/api/quiz/chapter`, `/api/quiz/{message_id}` (legacy).
- **Watch & Analytics:** `/api/watch/{message_id}`, `/api/watch_status/{message_id}`, `/api/watch_states`, `/api/history` (+ `/clear`, `/remove/{id}`, `/log_open/{id}`), `/api/analytics`, `/api/analytics/summary`, `/api/analytics/goal`, `/api/analytics/target_exam`, `/api/stats/streak`, `/api/notifications`, `/api/mark_all_seen`.
- **Telegram, Sync, Backup & Vault:** `/api/auth/*`, `/api/channels/list`, `/api/scan/debug`, `/api/scan/refresh`, `/api/scan/recent_report`, `/api/sync/timeline`, `/api/sync/trigger`, `/api/backup/*`, `/api/vault/*`, `/api/study_pass/*`, `/api/share_info`.

---

## 11. Cloud Infrastructure & Deployment (Verified Live)

- **Host:** AWS Lightsail Ubuntu (`3.108.194.250`, `913 MiB` RAM + `2.0 GiB` Swap, `39 GB` root disk with `9.5 GB` used / `30 GB` free; `/opt/prahaar_lms` = `2.8 GB`).
- **Services:**
  - `nginx.service` (**active**): Listens on `:80` and `:443` (HTTP/2, Let's Encrypt cert for `3-108-194-250.sslip.io`), proxies to `http://127.0.0.1:8080`, `client_max_body_size 500M`.
  - `prahaar-lms.service` (**active**): Runs `/usr/bin/python3 /usr/local/bin/uvicorn web.server:app --host 0.0.0.0 --port 8080` (~`538.7 MB` RSS).
  - `caddy.service`: `inactive`.
- **Logs observed in `journalctl`:** Active traffic from client IP (`GET /api/watch_states`, `GET /api/cbt/attempts`), plus minor `HEAD /null 404` when an uninitialized `<video>` or `<img>` resolves `null`.

---

## 12. Bugs, Risks & Missing Features (Audit Findings)

### A. Existing Bugs & Broken / Risky Functionality
1. **Unauthenticated Open Endpoints (Critical Security Risk):** There is **no user login or admin authentication middleware** on FastAPI routes. Anyone with `https://3-108-194-250.sslip.io` can call `/api/auth/status`, `/api/vault/*`, `/api/backup/*`, `/api/cbt/attempts`, or `/api/stream/{id}` directly (Study Pass check only triggers when `?pass=` or `X-Study-Pass` header is supplied).
2. **Hardcoded Fallback AWS Credentials in Source (`cloud/s3_vault.py`, `cloud/remote_exec.py`):** `s3_vault.py` contains default fallback AWS credentials in code rather than strictly requiring `.env` / IAM roles.
3. **Aggressive Client Polling:** Live `journalctl` shows repeated `GET /api/watch_states?channel_id=-1004454195218` requests every few seconds and occasional `HEAD /null 404` requests.
4. **Upstream Extractor Credentials Expired:** In Telegram channel `-1004454195218`, the upstream extractor bot (`MSG 3286`, `28 Nov 2026 02:30 AM IST`) reported `credentials are invalid or expired`, pausing new daily upstream posts until refreshed.

### B. Partially Implemented / Incomplete Features
1. **Study Pass Access Control:** Token creation/verification/revocation exists, but normal portal access without a token is not blocked, so Study Pass does not enforce paywall/guest isolation.
2. **Paused / Pending Backup Queue:** `backup_jobs` has `599` `paused` and `54` `pending` jobs alongside `1,169` `completed` jobs across all 3 indexed channels.
3. **Folder Overrides (`folder_overrides` table):** Table exists (`0` rows), but no full UI management workflow is exposed in `index.html`.
4. **Chapter ZIP Exports:** Implemented in `chapter_exporter.py` and `server.py`, not runtime-verified end-to-end during this audit.

### C. Missing Features
1. **Multi-User Auth / RBAC:** No student accounts, passwords/JWT, or separate Admin-only panel.
2. **Adaptive Bitrate Streaming (HLS/DASH):** Only single-file progressive MP4/MKV streaming via Range requests.
3. **Automated Tests for Live HTML Quiz Routes:** `tests/` covers legacy modules (`test_web_api.py`, `test_pdf_cbt_parser.py`, etc.), not the newly added `/api/quiz/*` routes.

### D. Architectural & Scalability Risks
- **1 GB RAM Constraint:** Uvicorn + Telethon + RapidOCR/PyMuPDF + `BackupWorker` all share one `913 MiB` RAM process (`538.7 MB` RSS already used, relying on `2 GiB` swap). Concurrent heavy PDF OCR jobs can risk OOM if not rate-limited.
- **Single-Node SQLite SPOF:** All state lives in `/opt/prahaar_lms/data/courses.db` on a single Lightsail instance without automated off-box DB backups to S3.
- **Monolithic `web/server.py` (3,242 lines) & `web/templates/index.html` (9,050+ lines):** High coupling makes maintenance and automated frontend testing harder.

---

## 13. Overall Project Health Assessment

**Status: Production-Active & Feature-Rich MVP (Single-Tenant Personal LMS)**  
The core learning loop—Telegram ingestion → S3 cloud vault → instant presigned video streaming → split-screen PDFs → OCR CBT & HTML Practice Quizzes → score/progress tracking—is **genuinely implemented and working live**. The highest-priority next steps for hardening are: (1) adding authentication/session protection on the web portal, (2) moving hardcoded AWS fallback credentials solely to environment variables/IAM, (3) automating daily `courses.db` snapshots to S3, and (4) modularizing `web/server.py` and `index.html`.

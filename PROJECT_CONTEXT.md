# PROJECT_CONTEXT.md — PrahaarTube LMS (Complete Reference)

> **Last Updated:** 2026-11-26  
> **Server:** `3.108.194.250` (AWS Lightsail, Ubuntu)  
> **Live URL:** `https://3-108-194-250.sslip.io`  
> **Local Root:** `C:\Users\hp\.gemini\antigravity\scratch\telegram_course_downloader\`

---

## 1. Project Overview

**PrahaarTube LMS** is a full-stack, self-hosted Learning Management System built for competitive exam preparation (SSC, Railway, Banking, Police). It:

- Streams educational videos from a private Telegram channel (Prahaar 4.0) directly in the browser — no download needed
- Automatically syncs and backs up video content to AWS S3
- Converts PDF / PPT / PPTX practice sheets into a full **TCS iON–style CBT (Computer Based Test)** exam interface
- Tracks watch progress, quiz scores, and analytics per student

---

## 2. Architecture Overview

```
┌────────────────────────────────────────────────────┐
│                   BROWSER CLIENT                    │
│  Single-Page App (index.html + service-worker.js)  │
│  PWA with offline support, PiP, speed controls     │
└──────────────────────┬─────────────────────────────┘
                       │ HTTPS (nginx reverse proxy)
┌──────────────────────▼─────────────────────────────┐
│          FastAPI / Uvicorn  (port 8080)             │
│              web/server.py                          │
│  REST API + HTML serving + SSE + File streaming    │
└────┬──────────┬──────────┬──────────────┬──────────┘
     │          │          │              │
 Telegram    SQLite     AWS S3        PDF/CBT
  (Telethon)  (DB)     (boto3)       (PyMuPDF)
     │          │          │              │
 stream_engine db_manager s3_vault  pdf_cbt_parser
 channel_scanner          vault_cloner document_ingestor
 backup_worker                       cbt_validator
```

---

## 3. Directory Structure

```
telegram_course_downloader/
├── web/
│   ├── server.py              # FastAPI server — ALL routes
│   ├── server_runner.py       # Uvicorn launch helper
│   ├── templates/
│   │   └── index.html         # Full SPA (video player + CBT modal)
│   └── static/
│       ├── service-worker.js  # PWA offline caching
│       ├── manifest.json      # PWA manifest
│       └── favicon.*          # Icons
│
├── core/
│   ├── pdf_cbt_parser.py      # ⭐ PDF→CBT question extractor (parser_version: 10)
│   ├── document_ingestor.py   # PPT/PPTX conversion + RapidOCR engine
│   ├── cbt_validator.py       # Question validation + confidence scoring
│   ├── stream_engine.py       # S3/Telegram video streaming + chunk cache
│   ├── telegram_client.py     # Telethon auth + session management
│   ├── channel_scanner.py     # Telegram message scanning + classification
│   ├── backup_worker.py       # Telegram→S3 background backup daemon
│   ├── vault_cloner.py        # S3→Private Telegram mirror daemon
│   ├── classifier.py          # Subject/chapter ML classifier
│   ├── organizer.py           # Folder structure builder
│   ├── media_downloader.py    # Chunk-based video downloader
│   ├── share_tunnel.py        # Sharable link manager
│   └── chapter_exporter.py   # Chapter export utility
│
├── database/
│   ├── db_manager.py          # SQLite DB manager (all CRUD)
│   ├── models.py              # WatchStatus, QuizRecord enums/dataclasses
│   └── migrations_v3.py       # DB schema migrations
│
├── cloud/
│   ├── s3_vault.py            # AWS S3 upload/download/presigned URLs
│   ├── s3_vault_sync.py       # S3 sync utilities
│   ├── remote_exec.py         # SSH remote command runner (120s timeout)
│   ├── aws_deployer.py        # AWS deployment automation
│   └── launch_lightsail.py    # Lightsail instance provisioner
│
├── config/
│   ├── settings.py            # App settings (from .env)
│   └── user_config.json       # Telegram API credentials
│
├── gui/                       # Desktop GUI (PySide6) — not used in server mode
│   ├── main_window.py
│   ├── dashboard.py
│   └── ...
│
├── utils/
│   ├── logger.py              # Structured logger with credential redacting
│   ├── filename_utils.py      # Safe filename sanitizer
│   └── thumbnail_generator.py
│
├── tests/
│   ├── test_pdf_cbt_parser.py # 6 regression tests (all passing)
│   ├── test_database.py
│   ├── test_stream_engine.py
│   ├── test_web_api.py
│   └── ...
│
├── assets/posters/            # Subject thumbnail images
├── cache/                     # Runtime cache (NOT committed)
│   ├── pdfs/{message_id}.pdf  # Locally cached PDFs
│   ├── cbt/{message_id}/      # CBT manifests + cropped question images
│   │   ├── manifest.json
│   │   ├── q{n}.png
│   │   └── opt_{n}_{k}.png
│   ├── uploads/{doc_id}.pdf   # User-uploaded docs
│   └── chunks/                # Video streaming chunk cache
│
├── requirements.txt
├── .env.example
├── run_web.py                 # Simple server launcher
└── PROJECT_CONTEXT.md         # This file
```

---

## 4. Key Files — What Each Does

### `web/server.py`
Central FastAPI application. All API routes + HTML serving. Key routes:

| Route | Method | Purpose |
|---|---|---|
| `/` | GET | Serves the SPA (index.html) |
| `/api/items` | GET | Lists all videos for a channel |
| `/api/stream/{message_id}` | GET | Streams video (S3 presigned redirect or chunked Telegram proxy) |
| `/api/watch_states` | GET/POST | Track watched/unwatched per video |
| `/api/cbt/pdf/{message_id}` | GET | **Parse PDF→CBT manifest** (async, cached) |
| `/api/cbt/image/{message_id}/{q_num}` | GET | Cropped question image PNG |
| `/api/cbt/opt_image/{message_id}/{q_num}/{opt}` | GET | Math option image PNG (√, fractions etc.) |
| `/api/cbt/upload` | POST | Upload PDF/PPT/PPTX → CBT |
| `/api/cbt/review/{doc_id}` | GET | Questions flagged for review |
| `/api/cbt/question/{doc_id}/{q_num}` | PATCH | Manual question correction |
| `/api/cbt/attempt` | POST | Save completed exam attempt |
| `/api/analytics/summary` | GET | Watch + quiz analytics |
| `/api/backup/status` | GET | S3 backup status |

**Important helper functions:**
- `_find_uploaded_doc(doc_id)` — finds uploaded file in `cache/uploads/`
- `_ensure_local_pdf(message_id)` — downloads PDF from S3 or Telegram to `cache/pdfs/`
- `_ensure_cbt_bank_tables(conn)` — creates `cbt_documents` + `cbt_questions` SQLite tables
- `_persist_manifest_to_db(doc_id, manifest)` — saves manifest to SQLite
- `_build_manifest_response(...)` — builds standard JSON response with question list + image URLs
- `_get_cbt_parse_lock(message_id)` — per-doc asyncio.Lock to prevent duplicate parses

---

### `core/pdf_cbt_parser.py` ⭐
**Parser version 10.** The heart of the CBT system.

**Entry Points:**
- `parse_document_for_cbt(path, cache_dir, title)` — unified entry for `.pdf`, `.ppt`, `.pptx`
- `parse_pdf_for_cbt(path, cache_dir)` — full PDF parsing pipeline

**Pipeline Steps:**
1. PyMuPDF text + word extraction per page
2. OCR fallback for scanned pages via `document_ingestor.ocr_page_words()` (smart early-exit: `ocr_attempts < 3 or len(questions_raw) > 0`)
3. `_is_answer_key_page()` — strips answer-pair lines before classifying; preserves Vidyagram standalone-option pages (`has_standalone_opt` requires all 3 of a, b, c)
4. `_extract_options_spatial()` — layout-aware 2D option extractor using word + vector-drawing coordinates
5. `_SYMBOL_TRANS` — private-use Unicode → real math symbol map (`\uf0d6` → `√`, etc.)
6. Cross-page/cross-column `pending_q` stitching with Pillow vertical image merging
7. `(section_idx, q_num)` deduplication for multi-section sheets
8. `validate_cbt_manifest()` — adds confidence + needs_review flags
9. Writes `manifest.json` to cache

**Render Functions:**
- `render_cbt_question_image(pdf, cache, q_num)` — 2.5× crop of question box
- `render_cbt_option_image(pdf, cache, q_num, opt)` — 2.5× crop of math option (supports cross-page options via `continuation_page`)
- `prerender_cbt_images(pdf, cache, start, count)` — background pre-render

---

### `core/document_ingestor.py`
- `find_soffice()` — locates LibreOffice binary for PPT conversion
- `extract_pptx_notes(pptx_path)` — speaker notes (slide index → text) for answer extraction
- `_fallback_pptx_to_pdf(pptx_path, pdf_out)` — pure-Python PPTX→PDF via python-pptx + PyMuPDF when LibreOffice absent
- `convert_ppt_to_pdf(src, cache_dir)` — tries LibreOffice first, falls back to `_fallback_pptx_to_pdf`
- `ocr_page_words(page, scale=2.0)` — RapidOCR singleton on a 2× pixmap → PyMuPDF-compatible word tuples `(x0, y0, x1, y1, word, block_no, line_no, word_no)`

---

### `core/cbt_validator.py`
- `validate_cbt_manifest(manifest)` — computes per-question `validation: {status, confidence, issues}` and document-level `validation_summary: {total, valid_count, needs_review_count, avg_confidence, cross_page_count, ocr_pages}`

---

### `core/stream_engine.py`
Video delivery in priority order:
1. **Fast path**: S3 presigned URL redirect (instant, CDN-quality)
2. **Fallback**: Chunked Telegram proxy with 512 KB chunk cache on disk

---

### `core/backup_worker.py`
Background daemon thread running inside uvicorn:
- Polls for pending backup jobs
- Downloads video from Telegram → uploads to S3 (`prahaar-course-vault-324200381281`)
- Self-heals interrupted jobs on restart

---

### `web/templates/index.html`
Single-file SPA (~9000+ lines). Contains:
- **Video player**: HLS-compatible, speed control (0.25×–2×), vocal clarity toggle, Picture-in-Picture, mini-player, continue-watching strip
- **Subject/Chapter sidebar** with hierarchical navigation and back-navigation
- **CBT Exam Modal** (`#cbtExamModal`):
  - Setup screen: PDF name + "Start CBT Exam" button + local upload picker (`uploadDocToCbt()`)
  - `renderCbtQuestion()`: tries `option_images[k]` (math PNG) → `opts[k]` (text) → "Option X" fallback
  - Timer, question palette (Answered/Marked/Not Visited), mark-for-review
  - Keyboard shortcuts: 1–4 / A–D (select option), Enter (save & next), R (mark review), ← → (navigate)
  - `⚠️ Needs Review` badge on questions flagged by validator
  - Result screen with score, accuracy, correct/wrong/skipped, section-wise breakdown
- **Watch history sync** and analytics dashboard

---

## 5. Database Schema (SQLite)

**Server path:** `/opt/prahaar_lms/cache/lms_data.db`

| Table | Key Columns | Purpose |
|---|---|---|
| `videos` | message_id, title, subject, chapter, filename, duration, s3_key | All scanned Telegram videos |
| `watch_states` | message_id, channel_id, status, progress_pct | Per-video watched/unwatched |
| `backup_jobs` | message_id, status, s3_key, file_size | S3 backup queue |
| `quiz_records` | video_id, score, total, created_at | Quiz results |
| `cbt_attempts` | pdf_message_id, title, correct, wrong, skipped, score, accuracy, details_json | Full CBT exam attempts |
| `cbt_documents` | doc_id, title, source_type, total_questions, valid_count, needs_review_count, avg_confidence | Uploaded/parsed documents |
| `cbt_questions` | doc_id, q_num, section, page, options_json, answer, confidence, validation_status | Per-question CBT data |

---

## 6. CBT System — End-to-End Flow

```
PDF / PPT / PPTX
      │
      ▼
document_ingestor.convert_ppt_to_pdf()     ← PPTX only
      │
      ▼
pdf_cbt_parser.parse_pdf_for_cbt()
      ├── PyMuPDF text extraction (words + drawings)
      ├── RapidOCR fallback for scanned pages
      ├── Answer-key page detection & stripping
      ├── Question boundary detection (_Q_NUM_RE)
      ├── Cross-page pending_q stitching
      ├── _extract_options_spatial() → text options + option_rects
      ├── Vector-path drawing bbox → option_rects (for √, fractions)
      └── manifest.json → cache/cbt/{doc_id}/
            │
            ▼
      cbt_validator.validate_cbt_manifest()
            │  confidence scoring, needs_review flagging
            ▼
      _persist_manifest_to_db()
            │
            ▼
      _build_manifest_response() → JSON to browser
            │
            ▼
      Browser: renderCbtQuestion()
            ├── Question image: GET /api/cbt/image/{id}/{q}  → q{n}.png (2.5× crop)
            └── Option buttons:
                  ├── Math/vector: GET /api/cbt/opt_image/{id}/{q}/{opt} → opt_{q}_{k}.png
                  └── Text: displayed from options{}
```

---

## 7. Deployment

### Server Details

| Item | Value |
|---|---|
| Provider | AWS Lightsail |
| OS | Ubuntu 22.04 |
| RAM | 913 MB physical + **2 GB swap** (`/swapfile`) |
| Disk | 39 GB (22 GB used) |
| IP | `3.108.194.250` |
| App path | `/opt/prahaar_lms/` |
| Service | `prahaar-lms.service` (systemd, auto-restart) |
| Process | `uvicorn web.server:app --host 0.0.0.0 --port 8080` |
| Reverse proxy | nginx (443 → 8080, SSL via sslip.io wildcard cert) |

### Deploy Steps
```bash
# From local machine — run:
python brain/.../scratch/deploy_fast.py

# What it does:
# 1. Zips: core/, web/, database/, cloud/, utils/, config/
# 2. Uploads zip to S3 bucket
# 3. SSH: downloads zip → unzip to /opt/prahaar_lms → restart service
```

### Useful Server Commands
```bash
sudo systemctl status prahaar-lms
sudo systemctl restart prahaar-lms
sudo journalctl -u prahaar-lms -n 50 --no-pager
sudo dmesg -T | grep -i oom      # check OOM kills
free -m && swapon --show         # check memory + swap
ls /opt/prahaar_lms/cache/cbt/   # check cached manifests
cat /opt/prahaar_lms/cache/cbt/3146/manifest.json | python3 -m json.tool | head -30
```

---

## 8. Python Dependencies

```
fastapi>=0.110.0           Web framework
uvicorn[standard]>=0.28.0  ASGI server
telethon>=1.36.0           Telegram MTProto client
python-multipart>=0.0.9    File upload support
jinja2>=3.1.3              HTML templating
python-dotenv>=1.0.0       .env config loading
requests>=2.31.0           HTTP client
boto3>=1.34.0              AWS S3
PyMuPDF>=1.24.0            PDF parsing + rendering
python-pptx>=0.6.23        PPTX reading + fallback PDF conversion
rapidocr-onnxruntime>=1.3.0  Local OCR for scanned PDFs (CPU)
Pillow>=10.0.0             Image processing (vertical stitch, PNG)
```

**Server-side only** (installed with `sudo pip3 install`):
- `opencv-python-headless` — required by `rapidocr-onnxruntime` on headless Ubuntu (use headless variant — regular `opencv-python` fails without `libGL.so.1`)

---

## 9. CBT Features & Status

| Feature | Status | Notes |
|---|---|---|
| Text-based PDF parsing | ✅ Working | PyMuPDF word extraction |
| Scanned PDF OCR | ✅ Working | RapidOCR fallback, smart early-exit |
| Math symbol extraction (√ ± × ÷) | ✅ Working | Private-use Unicode map + vector bbox images |
| Answer-key false-positive prevention | ✅ Fixed | Strips ans-pairs before page classification |
| Cross-page question stitching | ✅ Working | `pending_q` + Pillow vertical merge |
| Multi-section deduplication | ✅ Working | `(section_idx, q_num)` key |
| PPTX ingestion | ✅ Working | python-pptx fallback (LibreOffice absent) |
| Legacy .ppt ingestion | ⚠️ Needs LibreOffice | `sudo apt install libreoffice-impress` on server |
| Confidence-based validation | ✅ Working | `needs_review` badge in UI |
| Upload endpoint | ✅ Working | `POST /api/cbt/upload` |
| Async parse (non-blocking) | ✅ Fixed | `run_in_executor` + per-doc asyncio lock + fast cache path |
| Math option images in UI | ✅ Working | `option_images[k]` → `<img>` in option buttons |
| Mobile-responsive CBT UI | ✅ Working | |
| Question palette | ✅ Working | Answered / Marked / Not Visited colors |
| Keyboard shortcuts | ✅ Working | 1–4, A–D, Enter, R, arrow keys |

---

## 10. Known Issues & Remaining Work

| Issue | Severity | Recommended Fix |
|---|---|---|
| `.ppt` (binary) not supported | Medium | `sudo apt install libreoffice-impress` |
| First parse of 100+ page PDFs takes >60s | Low | Pre-warm cache; subsequent loads instant |
| OOM risk on heavy concurrent load | Low | 2 GB swap added; consider upgrading to 2 GB RAM instance |
| `gpu device discovery failed` in RapidOCR logs | Cosmetic | ONNX CPU warning only; inference works fine |
| SSH `run_remote()` has hardcoded 120s timeout | Low | Long operations (pip install) may timeout |

---

## 11. Environment Variables (`.env`)

```env
TELEGRAM_API_ID=...
TELEGRAM_API_HASH=...
TELEGRAM_PHONE=...
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
AWS_DEFAULT_REGION=ap-south-1
S3_BUCKET_NAME=prahaar-course-vault-324200381281
SECRET_KEY=...
```

---

## 12. Test Suite Results

```
python -m pytest tests/test_pdf_cbt_parser.py -v
─────────────────────────────────────────────────────
PASSED  test_pro_3146_vector_math_and_text_options
PASSED  test_classroom_quad_no_answer_key_false_positives
PASSED  test_all_existing_real_pdfs_regression
PASSED  test_cross_page_question_and_option_stitching
PASSED  test_multi_section_restart_and_pptx_ingestion
PASSED  test_scanned_pdf_ocr_fallback
─────────────────────────────────────────────────────
6 passed in 86.64s
```

---

## 13. Verified Live Endpoints (2026-11-26)

| Endpoint | Result |
|---|---|
| `GET /` | 200 — SPA loads |
| `GET /api/cbt/pdf/3146` | 200 — 50 questions, avg_confidence 1.0 |
| `GET /api/cbt/pdf/552` | 200 — 35 questions, OCR pages [0, 8] |
| `GET /api/cbt/pdf/2515` | 200 — 318 questions |
| `GET /api/cbt/opt_image/3146/3/a?v=10` | 200 — PNG 2557 bytes (renders 372√6) |
| `GET /api/cbt/review/3146` | 200 — 0 flagged questions |
| `POST /api/cbt/upload` (.pptx) | 200 — source_type: pptx, 1 question extracted |
| `GET /api/stream/{id}` | 307 → S3 presigned URL |

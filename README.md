# PrahaarTube LMS (`prahar4.0L`)

A self-hosted Learning Management System (LMS) and **TCS iON–style CBT (Computer Based Test) Platform** built with **FastAPI**, **PyMuPDF**, **RapidOCR**, **python-pptx**, **Telethon**, **AWS S3**, and **SQLite**.

> Full A-to-Z architecture, database schema, deployment topology, and verified endpoints are documented in [`PROJECT_CONTEXT.md`](./PROJECT_CONTEXT.md).

---

## Key Capabilities

1. **Telegram Course Streaming & S3 Vault**
   - Streams course videos from private Telegram channels via **AWS S3 presigned URLs** (with HTTP `206` Range support) or chunked Telegram proxy fallback.
   - Background daemons for Telegram-to-S3 backup (`core/backup_worker.py`) and S3-to-Telegram mirroring (`core/vault_cloner.py`).
   - Watch progress tracking, resume playback, speed controls, PiP, and analytics.

2. **Unified PDF / PPT / PPTX → CBT Engine (`parser_version: 10`)**
   - **Pre-validation (`core/document_ingestor.py`)**: Fast immediate classification into `valid_questions`, `scanned_pdf`, `notes_only`, `pptx_presentation`, `unsupported_ppt`, or `corrupted_or_encrypted`.
   - **Async Background Parsing (`web/server.py`)**: Non-blocking `run_in_executor` + `/api/cbt/status/{doc_id}` progress polling + `manifest.json` disk cache.
   - **Layout-Aware Extraction (`core/pdf_cbt_parser.py`)**:
     - Multi-column clustering, cross-page/cross-column `pending_q` stitching, and multi-section `(section, q_num)` deduplication.
     - Mathematical expression preservation (`√`, `∛`, fractions, vector paths via `2.5×` option image crops at `/api/cbt/opt_image/...`).
     - Scanned & smartboard image-only PDF support via local **RapidOCR** (`rapidocr-onnxruntime`), 2×2 option grid recovery, teacher red/green checkmark answer detection, and stem-only question cropping.
     - PPTX ingestion via LibreOffice headless (`soffice`) with pure-Python `python-pptx` + PyMuPDF fallback and speaker-note answer extraction.
   - **Confidence Validation (`core/cbt_validator.py`)**: Per-question confidence scoring (`valid` / `needs_review`), review queue (`GET /api/cbt/review/{doc_id}`), and manual patch endpoint (`PATCH /api/cbt/question/{doc_id}/{q_num}`).

3. **TCS iON–Style CBT Interface (`web/templates/index.html`)**
   - Question palette, timer, marking schemes, keyboard shortcuts (`1–4`, `A–D`, `Enter`, `R`, arrows), local PDF/PPT/PPTX upload, and mobile-responsive layout.
   - PWA shell (`web/static/service-worker.js`) that bypasses non-GET, `/api/stream`, `/api/pdf`, `/api/cbt/upload`, `/api/cbt/status`, and HTTP `Range` requests.

---

## Tech Stack & Dependencies

Install Python dependencies:

```bash
pip install -r requirements.txt
```

Core packages (`requirements.txt`):
- `fastapi>=0.110.0`, `uvicorn[standard]>=0.28.0`, `python-multipart>=0.0.9`, `jinja2>=3.1.3`
- `telethon>=1.36.0`, `boto3>=1.34.0`, `requests>=2.31.0`, `python-dotenv>=1.0.0`
- `PyMuPDF>=1.24.0`, `python-pptx>=0.6.23`, `rapidocr-onnxruntime>=1.3.0`, `Pillow>=10.0.0`

**Linux Server Requirements (Ubuntu):**
- `opencv-python-headless` (for `rapidocr-onnxruntime` without `libGL.so.1`)
- **Swap space** (recommended 2 GB `/swapfile` on 1 GB RAM instances)
- **Optional (for legacy `.ppt` binary conversion)**:
  ```bash
  sudo apt-get update && sudo apt-get install -y libreoffice-impress
  ```

---

## Setup & Running Locally

1. Copy `.env.example` to `.env` and fill in your Telegram API, AWS S3, and app credentials.
2. Start the web server:
   ```bash
   python run_web.py
   ```
3. Run the CBT regression test suite:
   ```bash
   python -m pytest tests/test_pdf_cbt_parser.py -v
   ```

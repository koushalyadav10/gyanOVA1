"""
FastAPI LMS Web Portal Server for Telegram Course Video Downloader & Smart Organizer.
Provides a YouTube/Netflix style on-demand streaming experience, watch tracking, and quiz reporting.
"""

from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple
from fastapi import FastAPI, Request, HTTPException, Query, File, UploadFile, Form
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import HTMLResponse, StreamingResponse, JSONResponse, Response, FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from config.settings import settings
from database.db_manager import DatabaseManager
from database.models import WatchStatus, QuizRecord
from core.telegram_client import TelegramAuthManager, telegram_auth, _async_bridge
from core.channel_scanner import TelegramLinkParser
from core.vault_cloner import vault_cloner
from telethon import functions, events
from telethon.tl.types import ChatInviteAlready, ChatInvite
import asyncio
import os
import threading
import time
import re
import sqlite3
import datetime
import secrets
from core.stream_engine import StreamEngine
from core.share_tunnel import share_manager
from utils.logger import setup_logger
from database.migrations_v4_multiuser import run_migration_v4
from database.migrations_v5_vidyagram import (
    DEFAULT_VIDYAGRAM_CHANNEL_ID,
    run_migration_v5,
)
from core.auth_security import (
    authenticate_request,
    ensure_owner_account,
    require_user,
    require_owner_or_admin,
)
from core.rbac import check_content_access, filter_items_for_user
from web.auth_routes import router as auth_router
from web.owner_routes import router as owner_router
from web.vidyagram_routes import (
    init_vidyagram_pipeline,
    router as vidyagram_router,
)

logger = setup_logger("web_server")

app = FastAPI(title="Telegram Course LMS Streaming Portal", version="2.0.0")
app.add_middleware(GZipMiddleware, minimum_size=1000)

_PUBLIC_EXACT_PATHS = {
    "/login",
    "/api/auth/login",
    "/api/auth/logout",
    "/api/auth/me",
    "/favicon.ico",
    "/favicon.svg",
    "/apple-touch-icon.png",
    "/manifest.json",
    "/service-worker.js",
    "/api/vidyagram/webhook",
}
_PUBLIC_PREFIXES = ("/static/", "/icon-", "/api/study_pass/verify/")
_SUPER_OWNER_PREFIXES = (
    "/api/auth/request_otp",
    "/api/auth/submit_otp",
    "/api/auth/submit_2fa",
    "/api/auth/status",
    "/api/vault/",
)
_ADMIN_PREFIXES = (
    "/api/backup/",
    "/api/autosync/",
    "/api/scan/",
    "/api/sync/",
    "/api/channels/",
    "/api/study_pass/create",
    "/api/study_pass/list",
    "/api/study_pass/revoke/",
    "/api/owner/vidyagram/",
)


def _is_valid_study_pass(conn: sqlite3.Connection, request: Request) -> bool:
    token = request.query_params.get("pass") or request.headers.get("X-Study-Pass")
    if not token:
        return False
    row = conn.execute("SELECT is_revoked, expires_at FROM study_passes WHERE token = ?", (token,)).fetchone()
    if not row or row[0] == 1:
        return False
    if row[1] and row[1] < datetime.datetime.now().isoformat():
        return False
    return True


@app.middleware("http")
async def multiuser_auth_guard(request: Request, call_next):
    path = request.url.path
    if path in _PUBLIC_EXACT_PATHS or any(path.startswith(p) for p in _PUBLIC_PREFIXES):
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        return resp

    db = get_db()
    auth_conn = sqlite3.connect(str(db.db_path), timeout=30.0)
    auth_conn.row_factory = sqlite3.Row
    try:
        # Ensure v4 multi-user tables & default Super Owner exist even in TestClient/headless runs
        if not getattr(app.state, "_v4_migrated", False):
            run_migration_v4(db.db_path)
            ensure_owner_account(auth_conn)
            app.state._v4_migrated = True

        user = authenticate_request(request, auth_conn)
        valid_pass = False
        if not user and (
            path == "/" or path == "/api/items" or path.startswith("/api/stream/") or path.startswith("/api/audio/") or path.startswith("/api/pdf/")
        ):
            valid_pass = _is_valid_study_pass(auth_conn, request)
    finally:
        auth_conn.close()

    # Allow valid Study Pass only on read-only share routes (/, /api/items, /api/stream/, /api/pdf/)
    if not user and valid_pass:
        resp = await call_next(request)
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        return resp

    if not user:
        if path.startswith("/api/"):
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        return RedirectResponse("/login", status_code=302)

    # Telegram & Vault endpoints remain strictly Super Owner only
    if any(path.startswith(p) for p in _SUPER_OWNER_PREFIXES):
        if user["role"] != "super_owner":
            return JSONResponse({"detail": "Super Owner access required. Telegram & Vault are owner-only."}, status_code=403)

    # Backup / Scan / Sync / Channel / Study-Pass management require Owner or Sub-Admin
    if any(path.startswith(p) for p in _ADMIN_PREFIXES):
        if user["role"] not in ("super_owner", "sub_admin"):
            return JSONResponse({"detail": "Owner/Admin access required."}, status_code=403)

    request.state.user = user
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    return resp


app.include_router(auth_router)
app.include_router(owner_router)
app.include_router(vidyagram_router)

# Static files setup
BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
TEMPLATES_DIR = BASE_DIR / "templates"
STATIC_DIR.mkdir(parents=True, exist_ok=True)
TEMPLATES_DIR.mkdir(parents=True, exist_ok=True)


def _render_error_page(status_code: int, badge: str, lottie_src: str, title: str, message: str, cta_href: str = "/", cta_label: str = "Go to Home") -> HTMLResponse:
    import html as _html
    tpl_path = TEMPLATES_DIR / "error_page.html"
    if not tpl_path.exists():
        return HTMLResponse(f"<h2>{_html.escape(title)}</h2><p>{_html.escape(message)}</p>", status_code=status_code)
    content = tpl_path.read_text(encoding="utf-8")
    for k, v in (
        ("{{ badge }}", _html.escape(badge)),
        ("{{ lottie_src }}", _html.escape(lottie_src)),
        ("{{ title }}", _html.escape(title)),
        ("{{ message }}", _html.escape(message)),
        ("{{ cta_href }}", _html.escape(cta_href)),
        ("{{ cta_label }}", _html.escape(cta_label)),
    ):
        content = content.replace(k, v)
    return HTMLResponse(content, status_code=status_code)


@app.exception_handler(404)
async def custom_404_handler(request: Request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": getattr(exc, "detail", "Not found")}, status_code=404)
    return _render_error_page(
        404,
        "404 • NOT FOUND",
        "/static/lottie/err_404.lottie",
        "Access Unavailable",
        "Your access to this platform has been removed. Please contact the administrator for further assistance..",
    )


@app.exception_handler(403)
async def custom_403_handler(request: Request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": getattr(exc, "detail", "Access denied")}, status_code=403)
    return _render_error_page(
        403,
        "403 • ACCESS RESTRICTED",
        "/static/lottie/err_403_warn.lottie",
        "Access Restricted",
        getattr(exc, "detail", "You do not have permission to view this resource. Please contact the administrator."),
    )


@app.exception_handler(500)
async def custom_500_handler(request: Request, exc):
    if request.url.path.startswith("/api/"):
        return JSONResponse({"detail": "Internal server error"}, status_code=500)
    return _render_error_page(
        500,
        "500 • SERVER ERROR",
        "/static/lottie/err_500.lottie",
        "Service Temporarily Unavailable",
        "Something went wrong on the server. Please refresh or try again in a few moments.",
    )

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

@app.get("/favicon.ico", include_in_schema=False)
async def favicon_ico():
    ico_path = STATIC_DIR / "favicon.ico"
    if ico_path.exists():
        return FileResponse(str(ico_path), media_type="image/x-icon", headers={"Cache-Control": "public, max-age=604800"})
    return Response(status_code=404)

@app.get("/favicon.svg", include_in_schema=False)
async def favicon_svg():
    svg_path = STATIC_DIR / "favicon.svg"
    if svg_path.exists():
        return FileResponse(str(svg_path), media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=604800"})
    return Response(status_code=404)

@app.get("/apple-touch-icon.png", include_in_schema=False)
async def apple_touch_icon():
    p = STATIC_DIR / "apple-touch-icon.png"
    if p.exists():
        return FileResponse(str(p), media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})
    return Response(status_code=404)

@app.get("/icon-{size}.png", include_in_schema=False)
async def get_icon(size: str):
    p = STATIC_DIR / f"icon-{size}.png"
    if p.exists():
        return FileResponse(str(p), media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})
    return Response(status_code=404)

@app.get("/icon-maskable-{size}.png", include_in_schema=False)
async def get_icon_maskable(size: str):
    p = STATIC_DIR / f"icon-maskable-{size}.png"
    if p.exists():
        return FileResponse(str(p), media_type="image/png", headers={"Cache-Control": "public, max-age=604800"})
    return Response(status_code=404)

@app.get("/manifest.json", include_in_schema=False)
async def get_manifest():
    p = STATIC_DIR / "manifest.json"
    if p.exists():
        return FileResponse(str(p), media_type="application/manifest+json", headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0"
        })
    return Response(status_code=404)

@app.get("/service-worker.js", include_in_schema=False)
async def get_service_worker():
    p = STATIC_DIR / "service-worker.js"
    if p.exists():
        return FileResponse(str(p), media_type="application/javascript", headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
            "Service-Worker-Allowed": "/"
        })
    return Response(status_code=404)

# Shared state initialized on startup
db_manager: Optional[DatabaseManager] = None
auth_manager: Optional[TelegramAuthManager] = None
stream_engine: Optional[StreamEngine] = None
active_channel_id: int = -1004454195218


def get_db() -> DatabaseManager:
    global db_manager
    if db_manager is None:
        db_path = Path("data/courses.db")
        db_manager = DatabaseManager(db_path)
    return db_manager


def get_stream_engine() -> StreamEngine:
    global stream_engine
    if stream_engine is None:
        db = get_db()
        # Ensure the shared global singleton client is authorized
        if not telegram_auth.is_authorized:
            telegram_auth.check_existing_session(settings.api_id, settings.api_hash)
        stream_engine = StreamEngine(telegram_auth, db)
    return stream_engine


async def telegram_keepalive_worker():
    """Keeps the Telegram MTProto TCP connection alive 24/7 forever so it never sleeps or idles out."""
    logger.info("Telegram 24/7 Keep-Alive Heartbeat started.")
    while True:
        try:
            await asyncio.sleep(30)
            engine = get_stream_engine()
            client = engine.auth_manager.client
            if client is not None:
                if not client.is_connected():
                    logger.info("Keep-alive detected disconnected client. Auto-reconnecting...")
                    await client.connect()
                else:
                    # Lightweight ping to keep socket alive and active
                    await client.get_me()
        except Exception as e:
            logger.debug(f"Keep-alive heartbeat ping note: {e}")
            await asyncio.sleep(5)


PRAHAAR_4_CHANNEL_ID = -1004454195218
SELECTION_3_CHANNEL_ID = int(os.environ.get("SELECTION_3_CHANNEL_ID", "-1004447308942"))
AUTO_SYNC_CHANNELS = [PRAHAAR_4_CHANNEL_ID, SELECTION_3_CHANNEL_ID]


async def run_channel_sync_for_id(channel_id: int):
    """Scans a given channel, classifies any new media, and queues jobs for backup."""
    client = telegram_auth.client
    if not client or not client.is_connected():
        return
    db = get_db()
    from core.channel_scanner import ChannelScanner
    from core.organizer import ContentOrganizer
    from database.models import ChannelInfo

    try:
        scanner = ChannelScanner(client, db)
        entity = await client.get_entity(channel_id)
        title = getattr(entity, 'title', str(entity))

        ch_info = db.get_channel(channel_id)
        if not ch_info:
            ch_info = ChannelInfo(
                channel_id=channel_id,
                title=title,
                username=getattr(entity, 'username', None)
            )

        raw_items = await scanner.scan_channel_async(entity, ch_info, incremental=True)
        if raw_items:
            organizer = ContentOrganizer(db, settings.download_dir)
            organizer.process_and_classify_scanned_items(raw_items, channel_id)
            added = db.populate_backup_jobs(channel_id)
            worker = get_backup_worker()
            worker.start()
            worker.resume()
            logger.info(f"Auto-Sync: Ingested {len(raw_items)} new items for '{title}' (ID: {channel_id}), added {added} backup jobs.")

        # Also sync any newly posted .html quiz sheets in this channel
        await sync_channel_html_quizzes(client, db, channel_id, limit=250)
    except Exception as e:
        logger.warning(f"Auto-Sync check for channel {channel_id} note: {e}")


async def _ingest_html_quiz_message(client, db, msg) -> bool:
    """Downloads, parses, and links a Telegram .html quiz message to its lecture video."""
    try:
        from telethon.tl.types import DocumentAttributeFilename
        from core.html_quiz_manager import upsert_html_quiz
        if not msg or not msg.document:
            return False
        fn = ""
        for attr in (msg.document.attributes or []):
            if isinstance(attr, DocumentAttributeFilename):
                fn = attr.file_name or ""
                break
        if not fn.lower().endswith(".html"):
            return False
        conn = db._get_connection()
        exists = conn.execute("SELECT 1 FROM html_quizzes WHERE message_id = ?", (msg.id,)).fetchone() if conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name='html_quizzes'"
        ).fetchone() else None
        if exists:
            return False
        raw_bytes = await client.download_media(msg, file=bytes)
        if not raw_bytes:
            return False
        html_text = raw_bytes.decode("utf-8", errors="replace")
        dt_str = msg.date.isoformat() if msg.date else datetime.datetime.now(datetime.timezone.utc).isoformat()
        upsert_html_quiz(
            conn=conn,
            channel_id=msg.chat_id,
            message_id=msg.id,
            message_date=dt_str,
            original_filename=fn,
            original_caption=(msg.text or msg.message or "").strip(),
            html_text=html_text,
        )
        logger.info(f"📝 Ingested HTML Quiz #{msg.id}: {fn}")
        return True
    except Exception as e:
        logger.warning(f"HTML Quiz ingest note for msg #{getattr(msg, 'id', '?')}: {e}")
        return False


async def sync_channel_html_quizzes(client, db, channel_id: int, limit: int = 250) -> int:
    """Scans recent messages in channel for any unindexed .html quiz sheets."""
    from telethon.tl.types import DocumentAttributeFilename
    from core.html_quiz_manager import ensure_html_quiz_tables
    conn = db._get_connection()
    ensure_html_quiz_tables(conn)
    existing = {r[0] for r in conn.execute("SELECT message_id FROM html_quizzes WHERE channel_id = ?", (channel_id,)).fetchall()}
    entity = await client.get_entity(channel_id)
    added = 0
    async for msg in client.iter_messages(entity, limit=limit):
        if msg.id in existing or not msg.document:
            continue
        fn = ""
        for attr in (msg.document.attributes or []):
            if isinstance(attr, DocumentAttributeFilename):
                fn = attr.file_name or ""
                break
        if fn.lower().endswith(".html"):
            if await _ingest_html_quiz_message(client, db, msg):
                added += 1
    return added


def register_live_telegram_listeners():
    """Registers real-time Telegram MTProto event handlers for instant ingestion."""
    client = telegram_auth.client
    if not client:
        return

    try:
        @client.on(events.NewMessage(chats=AUTO_SYNC_CHANNELS))
        async def _on_new_post(event):
            msg = event.message
            if not msg or not msg.media:
                return
            logger.info(f"⚡ REAL-TIME POST DETECTED in channel {msg.chat_id}: Msg #{msg.id}")
            db = get_db()
            from core.channel_scanner import ChannelScanner
            from core.organizer import ContentOrganizer

            scanner = ChannelScanner(client, db)
            await _ingest_html_quiz_message(client, db, msg)
            is_video, media_info = scanner._detect_video_media(msg)
            if is_video:
                raw_item = {
                    "channel_id": msg.chat_id,
                    "message_id": msg.id,
                    "message_date": msg.date.isoformat() if msg.date else datetime.datetime.now().isoformat(),
                    "original_caption": (msg.text or msg.message or "").strip(),
                    "original_filename": media_info.get("filename", f"file_{msg.id}.mp4"),
                    "mime_type": media_info.get("mime_type", "video/mp4"),
                    "file_size": media_info.get("size", 0),
                    "duration_seconds": media_info.get("duration", 0),
                    "nearby_context": "",
                    "raw_message": msg
                }
                organizer = ContentOrganizer(db, settings.download_dir)
                organizer.process_and_classify_scanned_items([raw_item], msg.chat_id)
                db.populate_backup_jobs(msg.chat_id)
                worker = get_backup_worker()
                worker.start()
                worker.resume()
                logger.info(f"⚡ Ingested real-time Msg #{msg.id} ({raw_item['original_filename']}) to DB & enqueued to S3!")
        logger.info(f"⚡ Real-time Telegram live event listener registered successfully for channels: {AUTO_SYNC_CHANNELS}")
    except Exception as e:
        logger.warning(f"Failed to register real-time live listener: {e}")


async def auto_sync_daemon():
    """Autonomous 24/7 background scheduler: sweeps monitored channels every 20 minutes for new content."""
    logger.info("Autonomous 24/7 Course Channel Auto-Sync Daemon active (every 20 mins).")
    await asyncio.sleep(60)  # Initial 1-minute grace after server boot
    while True:
        try:
            for cid in AUTO_SYNC_CHANNELS:
                def _do_sweep(target_cid=cid):
                    return _async_bridge.run_coro(run_channel_sync_for_id(target_cid), timeout=180.0)
                await asyncio.to_thread(_do_sweep)
        except Exception as e:
            logger.warning(f"Periodic auto-sync daemon error: {e}")
        await asyncio.sleep(1200)  # 20 minutes


@app.on_event("startup")
async def on_startup():
    """Startup initialization: auto-connect Telegram, start 24/7 keep-alive heartbeat daemon, and launch S3 backup worker."""
    logger.info("Initializing Prahaar 4.0 LMS Server...")
    try:
        engine = get_stream_engine()
        engine.auth_manager.ensure_connected(timeout=15.0)
        from core.telegram_client import secondary_telegram_auth
        if secondary_telegram_auth.session_path.exists():
            secondary_telegram_auth.ensure_connected(timeout=15.0)
            logger.info("Secondary Telegram session (Maths Mania) connected alongside primary session.")
    except Exception as e:
        logger.warning(f"Startup initial connect note: {e}")
    asyncio.create_task(telegram_keepalive_worker())
    logger.info("24/7 Telegram Keep-Alive Heartbeat daemon launched.")

    # Register Real-Time Telegram Event Listeners
    try:
        register_live_telegram_listeners()
    except Exception as e:
        logger.warning(f"Live listener registration note: {e}")

    # Launch 24/7 Autonomous Auto-Sync Daemon (20-min intervals)
    asyncio.create_task(auto_sync_daemon())
    logger.info("24/7 Background Auto-Sync Daemon successfully scheduled.")

    # Initialize Automated S3 Backup Queue and Chapter Stats
    try:
        db = get_db()
        for cid in AUTO_SYNC_CHANNELS:
            db.populate_backup_jobs(cid)
        subjects_dict = db.get_subjects_and_chapters(active_channel_id)
        for subj, chaps in subjects_dict.items():
            for chap in chaps:
                db.sync_chapter_backup_stats(active_channel_id, subj, chap)
        worker = get_backup_worker()
        worker.start()
        logger.info("Autonomous S3 Background Backup Worker successfully started.")
        vault_cloner.start_auto_mirror_daemon(telegram_auth)
        logger.info("Autonomous S3-to-Private-Telegram Auto-Mirror Daemon started.")
    except Exception as e:
        logger.warning(f"Backup worker startup note: {e}")

    # Initialize Independent Vidyagram Multi-Source Backup Pipeline
    try:
        db = get_db()
        run_migration_v5(db.db_path)
        vg_monitor = init_vidyagram_pipeline(db)
        vg_monitor.start()
        logger.info("Vidyagram Multi-Source Backup Pipeline started.")
    except Exception as e:
        logger.warning(f"Vidyagram pipeline startup note: {e}")


# Request models
class WatchProgressRequest(BaseModel):
    progress_secs: int
    duration_seconds: int = 0
    channel_id: Optional[int] = None


class WatchStatusRequest(BaseModel):
    status: str


class QuizSubmitRequest(BaseModel):
    score_obtained: float
    max_score: float = 20.0
    notes: str = ""


class OTPRequestModel(BaseModel):
    phone: str


class OTPVerifyModel(BaseModel):
    code: str


class TwoFactorModel(BaseModel):
    password: str


class VaultCloneRequest(BaseModel):
    channel_link: str
    mode: Optional[str] = "all"


class CreatePassRequest(BaseModel):
    label: str = "Student Guest Pass"
    duration_hours: int = 168 # 0 means Ultimate / Unlimited
    target_message_id: Optional[int] = None
    target_title: Optional[str] = None


class GoalUpdateRequest(BaseModel):
    goal_type: str = "minutes"
    target_value: int = 120


class ExamTargetRequest(BaseModel):
    exam_name: str = "SSC CGL Tier-1"
    exam_date: str = "2027-07-15"


vault_clone_state: Dict[str, Any] = {
    "is_running": False,
    "total": 0,
    "completed": 0,
    "percentage": 0.0,
    "status": "idle",
    "channel_title": "",
    "error": None
}


@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def serve_index():
    index_file = TEMPLATES_DIR / "index.html"
    if not index_file.exists():
        return HTMLResponse("<h2>Course Streaming Portal is loading...</h2>", status_code=200)
    return HTMLResponse(
        index_file.read_text(encoding="utf-8"),
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0"
        }
    )


@app.get("/api/courses")
async def get_course_info():
    db = get_db()
    ch_info = db.get_channel(active_channel_id)
    subjects_dict = db.get_subjects_and_chapters(active_channel_id)
    stats = db.get_channel_stats(active_channel_id)
    reports = db.get_watch_reports(active_channel_id)

    return {
        "channel_id": active_channel_id,
        "channel_title": ch_info.title if ch_info else "Prahaar 4.0 Course",
        "total_messages": stats.get("total_messages_scanned", 0),
        "total_items": stats.get("total_videos", 0),
        "subjects": subjects_dict,
        "watch_analytics": reports,
    }


@app.get("/api/subjects")
def get_subjects_summary(request: Request, channel_id: Optional[int] = None):
    """Returns ONLY subject-level cards (no individual videos) with RBAC + per-user progress."""
    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    user = getattr(request.state, "user", None)
    effective_chan = channel_id if channel_id is not None else -1004454195218

    rows = conn.execute(
        """
        SELECT v.message_id, v.subject, v.chapter, v.mime_type, v.resolved_filename
        FROM videos v
        WHERE v.channel_id = ?
        ORDER BY v.subject ASC, v.chapter ASC, v.sequence_index ASC, v.message_id ASC
        """,
        (effective_chan,),
    ).fetchall()

    prog_map = {}
    if user:
        for pr in conn.execute(
            "SELECT message_id, watch_status FROM user_watch_progress WHERE user_id = ? AND channel_id = ?",
            (user["id"], effective_chan),
        ).fetchall():
            prog_map[pr["message_id"]] = pr["watch_status"]

    subj_agg: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        subj = (r["subject"] or "").strip() or "Unassigned"
        chap = (r["chapter"] or "").strip() or "General"
        is_pdf = bool((r["mime_type"] or "") == "application/pdf" or (r["resolved_filename"] or "").lower().endswith(".pdf"))
        rtype = "pdf" if is_pdf else "video"
        if user and not check_content_access(conn, user, rtype, str(r["message_id"]), subject=subj, chapter=chap):
            continue

        entry = subj_agg.setdefault(subj, {
            "subject": subj,
            "chapters": set(),
            "total_lectures": 0,
            "total_pdfs": 0,
            "completed_lectures": 0,
            "in_progress_lectures": 0,
            "sample_message_id": None,
        })
        entry["chapters"].add(chap)
        if is_pdf:
            entry["total_pdfs"] += 1
        else:
            entry["total_lectures"] += 1
            if entry["sample_message_id"] is None:
                entry["sample_message_id"] = r["message_id"]
            st = prog_map.get(r["message_id"], "not_started")
            if st == "completed":
                entry["completed_lectures"] += 1
            elif st == "in_progress":
                entry["in_progress_lectures"] += 1

    subjects = []
    for subj, d in sorted(subj_agg.items()):
        tot = d["total_lectures"]
        comp = d["completed_lectures"]
        subjects.append({
            "subject": subj,
            "total_chapters": len(d["chapters"]),
            "total_lectures": tot,
            "total_pdfs": d["total_pdfs"],
            "completed_lectures": comp,
            "in_progress_lectures": d["in_progress_lectures"],
            "completion_pct": round((comp / tot) * 100, 1) if tot > 0 else 0.0,
            "sample_message_id": d["sample_message_id"],
        })
    return {"status": "success", "subjects": subjects}


@app.get("/api/chapters")
def get_chapters_summary(request: Request, subject: str = Query(...), channel_id: Optional[int] = None):
    """Returns ONLY chapter-level cards for a selected subject (no individual videos)."""
    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    user = getattr(request.state, "user", None)
    effective_chan = channel_id if channel_id is not None else -1004454195218

    rows = conn.execute(
        """
        SELECT v.message_id, v.subject, v.chapter, v.mime_type, v.resolved_filename
        FROM videos v
        WHERE v.channel_id = ? AND lower(COALESCE(v.subject, 'Unassigned')) = lower(?)
        ORDER BY v.chapter ASC, v.sequence_index ASC, v.message_id ASC
        """,
        (effective_chan, subject.strip()),
    ).fetchall()

    prog_map = {}
    if user:
        for pr in conn.execute(
            "SELECT message_id, watch_status, last_watched_at FROM user_watch_progress WHERE user_id = ? AND channel_id = ?",
            (user["id"], effective_chan),
        ).fetchall():
            prog_map[pr["message_id"]] = pr

    chap_agg: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        subj = (r["subject"] or "").strip() or "Unassigned"
        chap = (r["chapter"] or "").strip() or "General"
        is_pdf = bool((r["mime_type"] or "") == "application/pdf" or (r["resolved_filename"] or "").lower().endswith(".pdf"))
        rtype = "pdf" if is_pdf else "video"
        if user and not check_content_access(conn, user, rtype, str(r["message_id"]), subject=subj, chapter=chap):
            continue

        entry = chap_agg.setdefault(chap, {
            "chapter": chap,
            "subject": subj,
            "total_lectures": 0,
            "total_pdfs": 0,
            "completed_lectures": 0,
            "in_progress_lectures": 0,
            "last_watched_at": "",
            "sample_message_id": None,
        })
        if is_pdf:
            entry["total_pdfs"] += 1
        else:
            entry["total_lectures"] += 1
            if entry["sample_message_id"] is None:
                entry["sample_message_id"] = r["message_id"]
            pr = prog_map.get(r["message_id"])
            if pr:
                if pr["watch_status"] == "completed":
                    entry["completed_lectures"] += 1
                elif pr["watch_status"] == "in_progress":
                    entry["in_progress_lectures"] += 1
                lw = pr["last_watched_at"] or ""
                if lw > entry["last_watched_at"]:
                    entry["last_watched_at"] = lw

    chapters = []
    for chap, d in chap_agg.items():
        tot = d["total_lectures"]
        comp = d["completed_lectures"]
        chapters.append({
            **d,
            "completion_pct": round((comp / tot) * 100, 1) if tot > 0 else 0.0,
        })
    return {"status": "success", "subject": subject, "chapters": chapters}


# Short-TTL in-memory caches to eliminate redundant DB/Telegram roundtrips on page refresh & tab switches
_items_cache: Dict[int, Tuple[List[Dict[str, Any]], float]] = {}
_items_cache_lock = threading.Lock()
_ITEMS_CACHE_TTL = 15.0


def get_user_allowed_channels(conn: sqlite3.Connection, user: Optional[Dict[str, Any]]) -> Optional[set]:
    """Returns allowed channel IDs for students, or None (unrestricted) for owner/sub_admin."""
    if not user:
        return None
    role = (user.get("role") or "student").lower()
    if role in ("super_owner", "admin", "sub_admin"):
        return None
    raw = user.get("allowed_channel_ids")
    if raw is None:
        try:
            row = conn.execute("SELECT allowed_channel_ids FROM users WHERE id = ?", (user["id"],)).fetchone()
            raw = row[0] if row else None
        except Exception:
            raw = None
    if not raw or not str(raw).strip():
        return {PRAHAAR_4_CHANNEL_ID}
    allowed = set()
    for part in str(raw).split(","):
        part = part.strip()
        if part:
            try:
                allowed.add(int(part))
            except ValueError:
                pass
    if not allowed:
        allowed = {PRAHAAR_4_CHANNEL_ID}
    if PRAHAAR_4_CHANNEL_ID in allowed:
        allowed.add(-1003532578283)  # Vidyagram lectures under Prahaar 4.0
    return allowed


@app.get("/api/items")
def get_items(
    request: Request,
    channel_id: Optional[int] = None,
    query: Optional[str] = None,
    subject: Optional[str] = None,
    chapter: Optional[str] = None,
    media_type: Optional[str] = None,
    watch_status: Optional[str] = None,
    is_new_only: bool = False,
    pass_token: Optional[str] = Query(None, alias="pass"),
):
    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    user = getattr(request.state, "user", None)

    # Check if guest pass restriction applies
    single_message_id = None
    if pass_token:
        c = conn.cursor()
        c.execute("SELECT is_revoked, expires_at, target_message_id FROM study_passes WHERE token = ?", (pass_token,))
        p = c.fetchone()
        if p:
            if p[0] == 1 or (p[1] and p[1] < datetime.datetime.now().isoformat()):
                return [] # Pass revoked or expired
            if p[2]:
                single_message_id = p[2]

    # Default to Prahaar 4.0 channel for complete batch isolation
    effective_channel_id = channel_id if channel_id is not None else -1004454195218
    allowed_channels = get_user_allowed_channels(conn, user)
    if allowed_channels is not None and effective_channel_id not in allowed_channels:
        raise HTTPException(status_code=403, detail="Access to this batch is not assigned to your account.")
    is_unfiltered = not any([query, subject, chapter, media_type, watch_status, is_new_only, single_message_id])
    now_ts = time.monotonic()

    base_items = None
    if is_unfiltered:
        with _items_cache_lock:
            cached = _items_cache.get(effective_channel_id)
            if cached and (now_ts - cached[1]) < _ITEMS_CACHE_TTL:
                base_items = [dict(x) for x in cached[0]]

    if base_items is None:
        records = db.get_items_filtered(
            channel_id=effective_channel_id,
            query=query,
            subject=subject,
            chapter=chapter,
            media_type=media_type,
            watch_status=watch_status,
            is_new_only=is_new_only,
        )
        if channel_id is None:
            vg_records = [
                r for r in db.get_items_filtered(
                    channel_id=DEFAULT_VIDYAGRAM_CHANNEL_ID,
                    query=query,
                    subject=subject,
                    chapter=chapter,
                    media_type=media_type,
                    watch_status=watch_status,
                    is_new_only=is_new_only,
                )
                if getattr(r, "download_status", None) == "completed"
            ]
            records.extend(vg_records)

        if single_message_id:
            records = [r for r in records if r.message_id == single_message_id]

        base_items = [
            {
                "id": r.id,
                "channel_id": r.channel_id,
                "message_id": r.message_id,
                "message_date": r.message_date,
                "original_caption": "" if r.resolved_filename else (r.original_caption or "")[:140],
                "original_filename": r.original_filename,
                "mime_type": r.mime_type,
                "file_size": r.file_size,
                "duration_seconds": r.duration_seconds,
                "subject": r.subject,
                "chapter": r.chapter,
                "sequence_index": r.sequence_index,
                "resolved_filename": r.resolved_filename,
                "is_pdf": r.is_pdf,
                "is_dpp": r.is_dpp,
                "is_test": r.is_test,
                "watch_status": "unwatched",
                "watch_count": 0,
                "watch_progress_secs": 0,
                "last_watched_at": None,
                "is_new": True,
                "has_local_file": bool(r.local_file_path),
            }
            for r in records
        ]

        if is_unfiltered:
            with _items_cache_lock:
                _items_cache[effective_channel_id] = ([dict(x) for x in base_items], now_ts)

    # Overlay per-user watch progress and apply RBAC + Resource-level filtering
    if user:
        prog_rows = conn.execute(
            "SELECT message_id, watch_status, watch_progress_secs, view_sessions, last_watched_at FROM user_watch_progress WHERE user_id = ?",
            (user["id"],),
        ).fetchall()
        prog_map = {pr["message_id"]: pr for pr in prog_rows}
        for it in base_items:
            pr = prog_map.get(it["message_id"])
            if pr:
                ws = "watched" if pr["watch_status"] in ("completed", "watched") else "unwatched"
                it["watch_status"] = ws
                it["watch_progress_secs"] = pr["watch_progress_secs"] or 0
                it["watch_count"] = pr["view_sessions"] or 0
                it["last_watched_at"] = pr["last_watched_at"]
                it["is_new"] = (ws != "watched")
        base_items = filter_items_for_user(conn, user, base_items)

    return base_items


# In-memory fast presigned URL cache to eliminate duplicate queries and S3 calls
_stream_presigned_cache: Dict[int, Tuple[str, float]] = {}

_s3_key_cache: Dict[Tuple[int, int], str] = {}


def _resolve_s3_key(c, db, target_channel_id: int, message_id: int, extensions=None) -> Optional[str]:
    cache_key = (target_channel_id, message_id)
    cached = _s3_key_cache.get(cache_key)
    if cached:
        return cached
    c.execute(
        "SELECT s3_key FROM backup_jobs WHERE channel_id = ? AND message_id = ? AND status = 'completed' AND s3_key IS NOT NULL LIMIT 1",
        (target_channel_id, message_id),
    )
    s3_row = c.fetchone()
    if not s3_row:
        c.execute(
            "SELECT s3_key FROM backup_history_log WHERE channel_id = ? AND message_id = ? AND s3_key IS NOT NULL LIMIT 1",
            (target_channel_id, message_id),
        )
        s3_row = c.fetchone()
    s3_key = s3_row[0] if (s3_row and s3_row[0]) else None
    if not s3_key and extensions:
        from cloud.s3_vault import s3_vault
        s3_key = s3_vault.find_media_key(message_id, extensions=extensions)
    if s3_key:
        if len(_s3_key_cache) > 5000:
            _s3_key_cache.clear()
        _s3_key_cache[cache_key] = s3_key
    return s3_key


@app.api_route("/api/stream/{message_id}", methods=["GET", "HEAD"])
def stream_media(message_id: int, request: Request, channel_id: Optional[int] = None, pass_token: Optional[str] = Query(None, alias="pass")):
    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    user = getattr(request.state, "user", None)

    # Pass validation if accessed with pass token or header
    token = pass_token or request.headers.get("X-Study-Pass")
    if token:
        c.execute("SELECT expires_at, is_revoked, target_message_id FROM study_passes WHERE token = ?", (token,))
        p_row = c.fetchone()
        if not p_row:
            raise HTTPException(status_code=403, detail="Invalid study pass token")
        if p_row[1] == 1:
            raise HTTPException(status_code=403, detail="This study pass has been revoked")
        if p_row[0]:
            now_iso = datetime.datetime.now().isoformat()
            if p_row[0] < now_iso:
                raise HTTPException(status_code=403, detail="This study pass has expired")
        if p_row[2] and p_row[2] != message_id:
            raise HTTPException(status_code=403, detail="This study pass only grants access to its assigned lecture")
    elif not user:
        raise HTTPException(status_code=401, detail="Authentication required")

    if channel_id is not None:
        c.execute("SELECT channel_id, subject, chapter, mime_type, file_size, source_channel_id FROM videos WHERE channel_id = ? AND message_id = ? LIMIT 1", (channel_id, message_id))
    else:
        c.execute("SELECT channel_id, subject, chapter, mime_type, file_size, source_channel_id FROM videos WHERE message_id = ? LIMIT 1", (message_id,))
    row = c.fetchone()
    target_channel_id = row["channel_id"] if (row and row["channel_id"]) else (channel_id or active_channel_id)
    tg_channel_id = row["source_channel_id"] if (row and row["source_channel_id"]) else target_channel_id
    subj = row["subject"] if row else ""
    chap = row["chapter"] if row else ""
    mime = row["mime_type"] if (row and row["mime_type"]) else "video/mp4"

    # Enforce batch assignment & RBAC on EVERY Range request for immediate revocation
    allowed_channels = get_user_allowed_channels(conn, user)
    if target_channel_id in (PRAHAAR_4_CHANNEL_ID, SELECTION_3_CHANNEL_ID) and allowed_channels is not None and target_channel_id not in allowed_channels:
        raise HTTPException(status_code=403, detail="Access to this batch is not assigned to your account.")
    if user and not check_content_access(conn, user, "video", str(message_id), subject=subj, chapter=chap):
        raise HTTPException(status_code=403, detail="Access to this video is restricted by the platform owner.")

    cors_headers = {
        "Access-Control-Allow-Origin": "*",
        "Access-Control-Expose-Headers": "Content-Range, Accept-Ranges, Content-Length",
        "Cache-Control": "no-store, private",
    }

    # 1. Authenticated S3 Streaming Gateway (checks auth on EVERY Range chunk, zero long-lived URLs)
    range_header = request.headers.get("Range")
    try:
        s3_key = _resolve_s3_key(c, db, target_channel_id, message_id)
        if s3_key:
            from cloud.s3_vault import s3_vault
            s3_bucket = s3_vault.get_bucket(target_channel_id)
            if request.method == "HEAD":
                head_obj = s3_vault.client.head_object(Bucket=s3_bucket, Key=s3_key)
                total_len = int(head_obj.get("ContentLength", row["file_size"] if row else 0))
                return Response(
                    status_code=200,
                    headers={
                        **cors_headers,
                        "Accept-Ranges": "bytes",
                        "Content-Length": str(total_len),
                        "Content-Type": mime,
                    },
                )

            get_kwargs: Dict[str, Any] = {"Bucket": s3_bucket, "Key": s3_key}
            if range_header and range_header.startswith("bytes="):
                get_kwargs["Range"] = range_header
            s3_resp = s3_vault.client.get_object(**get_kwargs)
            body = s3_resp["Body"]
            content_len = int(s3_resp["ContentLength"])
            content_range = s3_resp.get("ContentRange")
            status_code = 206 if content_range else 200
            resp_headers = {
                **cors_headers,
                "Accept-Ranges": "bytes",
                "Content-Length": str(content_len),
                "Content-Type": s3_resp.get("ContentType") or mime,
            }
            if content_range:
                resp_headers["Content-Range"] = content_range

            def _iter_s3_chunks():
                try:
                    for chunk in body.iter_chunks(chunk_size=524288):
                        if chunk:
                            yield chunk
                finally:
                    body.close()

            return StreamingResponse(_iter_s3_chunks(), status_code=status_code, headers=resp_headers)
    except Exception as ex:
        logger.debug(f"S3 gateway fallback note for {message_id}: {ex}")

    # 2. Local cache or Telegram live MTProto streaming
    engine = get_stream_engine()
    try:
        gen, status_code, headers = engine.prepare_stream_response(
            target_channel_id, message_id, range_header, tg_channel_id=tg_channel_id
        )
        headers.update(cors_headers)
        if request.method == "HEAD":
            return Response(status_code=status_code, headers=headers)
        return StreamingResponse(gen, status_code=status_code, headers=headers)
    except FileNotFoundError:
        raise HTTPException(status_code=404, detail="Lecture media not found")
    except Exception as e:
        logger.error(f"Error streaming message {message_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


_audio_cache_manager = None


def _get_audio_manager():
    global _audio_cache_manager
    if _audio_cache_manager is None:
        from core.audio_cache import AudioCacheManager
        db = get_db()
        cache_dir = Path(db.db_path).parent / "audio_cache"
        _audio_cache_manager = AudioCacheManager(db, cache_dir)
    return _audio_cache_manager


def _authorize_and_resolve_video(message_id: int, request: Request, channel_id: Optional[int], pass_token: Optional[str]):
    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    c = conn.cursor()
    user = getattr(request.state, "user", None)

    token = pass_token or request.headers.get("X-Study-Pass")
    if token:
        c.execute("SELECT expires_at, is_revoked, target_message_id FROM study_passes WHERE token = ?", (token,))
        p_row = c.fetchone()
        if not p_row:
            raise HTTPException(status_code=403, detail="Invalid study pass token")
        if p_row[1] == 1:
            raise HTTPException(status_code=403, detail="This study pass has been revoked")
        if p_row[0] and p_row[0] < datetime.datetime.now().isoformat():
            raise HTTPException(status_code=403, detail="This study pass has expired")
        if p_row[2] and p_row[2] != message_id:
            raise HTTPException(status_code=403, detail="This study pass only grants access to its assigned lecture")
    elif not user:
        raise HTTPException(status_code=401, detail="Authentication required")

    if channel_id is not None:
        c.execute(
            "SELECT channel_id, subject, chapter, mime_type, file_size, duration_seconds, local_file_path, resolved_filename, source_channel_id FROM videos WHERE channel_id = ? AND message_id = ? LIMIT 1",
            (channel_id, message_id),
        )
    else:
        c.execute(
            "SELECT channel_id, subject, chapter, mime_type, file_size, duration_seconds, local_file_path, resolved_filename, source_channel_id FROM videos WHERE message_id = ? LIMIT 1",
            (message_id,),
        )
    row = c.fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Lecture not found")

    target_channel_id = row["channel_id"] or channel_id or active_channel_id
    subj = row["subject"] or ""
    chap = row["chapter"] or ""

    allowed_channels = get_user_allowed_channels(conn, user)
    if target_channel_id in (PRAHAAR_4_CHANNEL_ID, SELECTION_3_CHANNEL_ID) and allowed_channels is not None and target_channel_id not in allowed_channels:
        raise HTTPException(status_code=403, detail="Access to this batch is not assigned to your account.")
    if user and not check_content_access(conn, user, "video", str(message_id), subject=subj, chapter=chap):
        raise HTTPException(status_code=403, detail="Access to this video is restricted by the platform owner.")

    try:
        s3_key = _resolve_s3_key(c, db, target_channel_id, message_id)
    except Exception:
        s3_key = None
    return db, dict(row), target_channel_id, s3_key


@app.post("/api/audio/prepare/{message_id}")
@app.get("/api/audio/prepare/{message_id}")
def prepare_audio_stream(
    message_id: int,
    request: Request,
    channel_id: Optional[int] = None,
    bitrate: int = Query(64),
    pass_token: Optional[str] = Query(None, alias="pass"),
):
    """Checks or starts background AAC extraction for a lecture video (non-blocking)."""
    from core.audio_cache import ALLOWED_BITRATES, DEFAULT_BITRATE_KBPS
    if bitrate not in ALLOWED_BITRATES:
        bitrate = DEFAULT_BITRATE_KBPS

    db, row, target_channel_id, s3_key = _authorize_and_resolve_video(message_id, request, channel_id, pass_token)
    mgr = _get_audio_manager()
    src_ver = mgr.compute_source_version(s3_key or "", row.get("file_size") or 0, row.get("duration_seconds") or 0, message_id)

    def _resolve_input():
        if s3_key:
            from cloud.s3_vault import s3_vault
            bucket = s3_vault.get_bucket(target_channel_id)
            return s3_vault.client.generate_presigned_url(
                "get_object", Params={"Bucket": bucket, "Key": s3_key}, ExpiresIn=1800
            )
        local_p = row.get("local_file_path") or ""
        if local_p and os.path.isfile(local_p):
            return local_p
        # Telegram-only fallback: mint a short-lived internal study pass for local port 8080 FFmpeg stream
        try:
            import secrets as _sec
            internal_tok = "int_aud_" + _sec.token_urlsafe(16)
            exp_iso = (datetime.datetime.now() + datetime.timedelta(minutes=30)).isoformat()
            with db._get_connection() as _c:
                _c.execute(
                    "INSERT INTO study_passes (token, target_message_id, expires_at, is_revoked, created_at) VALUES (?, ?, ?, 0, ?)",
                    (internal_tok, int(message_id), exp_iso, datetime.datetime.now().isoformat()),
                )
                _c.commit()
            port = int(os.environ.get("PORT", "8080"))
            return f"http://127.0.0.1:{port}/api/stream/{message_id}?pass={internal_tok}&channel_id={target_channel_id}"
        except Exception as _e:
            logger.warning(f"Telegram audio stream fallback error: {_e}")
            return None

    rec = mgr.prepare_audio(target_channel_id, message_id, src_ver, _resolve_input, bitrate_kbps=bitrate)
    q_parts = [f"channel_id={target_channel_id}", f"bitrate={bitrate}"]
    if pass_token:
        q_parts.append(f"pass={pass_token}")
    return {
        "status": rec.get("status", "pending"),
        "message_id": message_id,
        "channel_id": target_channel_id,
        "bitrate_kbps": bitrate,
        "file_size": int(rec.get("file_size") or 0),
        "duration_seconds": int(rec.get("duration_seconds") or row.get("duration_seconds") or 0),
        "error_message": rec.get("error_message") or "",
        "audio_url": f"/api/audio/stream/{message_id}?{'&'.join(q_parts)}",
    }


@app.api_route("/api/audio/stream/{message_id}", methods=["GET", "HEAD"])
def stream_audio_file(
    message_id: int,
    request: Request,
    channel_id: Optional[int] = None,
    bitrate: int = Query(64),
    pass_token: Optional[str] = Query(None, alias="pass"),
):
    """Streams cached M4A audio with proper HTTP 200/206 Range support & 64KB chunks."""
    from core.audio_cache import ALLOWED_BITRATES, DEFAULT_BITRATE_KBPS
    if bitrate not in ALLOWED_BITRATES:
        bitrate = DEFAULT_BITRATE_KBPS

    db, row, target_channel_id, s3_key = _authorize_and_resolve_video(message_id, request, channel_id, pass_token)
    mgr = _get_audio_manager()
    src_ver = mgr.compute_source_version(s3_key or "", row.get("file_size") or 0, row.get("duration_seconds") or 0, message_id)
    rec = mgr.get_status(target_channel_id, message_id, src_ver, bitrate_kbps=bitrate)
    if not rec or rec.get("status") != "ready":
        raise HTTPException(status_code=404, detail="Audio not ready yet")

    fpath = Path(rec["file_path"])
    if not fpath.is_file():
        raise HTTPException(status_code=404, detail="Audio cache file missing")

    total_size = fpath.stat().st_size
    if total_size < 1024:
        raise HTTPException(status_code=500, detail="Cached audio file is incomplete or corrupted")

    mgr.touch_access(target_channel_id, message_id, bitrate)
    base_headers = {
        "Accept-Ranges": "bytes",
        "Content-Type": "audio/mp4",
        "Cache-Control": "no-store, private",
    }

    if request.method == "HEAD":
        return Response(status_code=200, headers={**base_headers, "Content-Length": str(total_size)})

    range_header = request.headers.get("Range")
    start = 0
    end = total_size - 1
    status_code = 200
    if range_header:
        m = re.match(r"^bytes=(\d*)-(\d*)$", range_header.strip())
        if not m:
            raise HTTPException(status_code=416, detail="Invalid Range header", headers={"Content-Range": f"bytes */{total_size}"})
        s_str, e_str = m.group(1), m.group(2)
        if not s_str and not e_str:
            raise HTTPException(status_code=416, detail="Empty Range", headers={"Content-Range": f"bytes */{total_size}"})
        if s_str:
            start = int(s_str)
            end = int(e_str) if e_str else total_size - 1
        else:
            suffix = int(e_str)
            start = max(0, total_size - suffix)
            end = total_size - 1
        if start < 0 or start >= total_size or end < start:
            raise HTTPException(status_code=416, detail="Range Not Satisfiable", headers={"Content-Range": f"bytes */{total_size}"})
        end = min(end, total_size - 1)
        status_code = 206
        base_headers["Content-Range"] = f"bytes {start}-{end}/{total_size}"

    content_length = (end - start) + 1
    base_headers["Content-Length"] = str(content_length)

    def _iter_audio_chunks():
        remaining = content_length
        with open(fpath, "rb") as f:
            f.seek(start)
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk

    return StreamingResponse(_iter_audio_chunks(), status_code=status_code, media_type="audio/mp4", headers=base_headers)


@app.get("/api/stream/warmup/{message_id}")
async def warmup_stream(message_id: int):
    """Pre-caches video header and moov atom in RAM/disk for sub-second startup."""
    try:
        engine = get_stream_engine()
        engine.prewarm_video(active_channel_id, message_id)
        return {"status": "warming", "message_id": message_id}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/stream/warm_url/{message_id}")
async def warm_presigned_url(message_id: int):
    """Pre-caches only the S3 presigned URL in memory when user reaches 85%+ of current lecture."""
    now_ts = time.time()
    if message_id in _stream_presigned_cache and now_ts < _stream_presigned_cache[message_id][1]:
        return {"status": "cached", "message_id": message_id}
    try:
        db = get_db()
        conn = db._get_connection()
        c = conn.cursor()
        c.execute("""
            SELECT s3_key FROM backup_jobs
            WHERE message_id = ? AND status = 'completed' AND s3_key IS NOT NULL
            LIMIT 1
        """, (message_id,))
        s3_row = c.fetchone()
        if not s3_row:
            c.execute("""
                SELECT s3_key FROM backup_history_log
                WHERE message_id = ? AND s3_key IS NOT NULL
                LIMIT 1
            """, (message_id,))
            s3_row = c.fetchone()
        if s3_row and s3_row[0]:
            from cloud.s3_vault import s3_vault
            presigned_url = s3_vault.generate_presigned_url(s3_row[0], expires_in=7200)
            if presigned_url:
                _stream_presigned_cache[message_id] = (presigned_url, now_ts + 3600)
                return {"status": "warmed", "message_id": message_id}
        return {"status": "not_in_s3", "message_id": message_id}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.api_route("/api/pdf/{message_id}", methods=["GET", "HEAD"])
def view_pdf(message_id: int, request: Request, download: bool = Query(False), channel_id: Optional[int] = None):
    """Authenticated PDF viewer & direct-download gateway with RBAC permission enforcement."""
    from core.stream_engine import record_stream_activity
    record_stream_activity()

    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    user = getattr(request.state, "user", None)
    c = conn.cursor()
    if channel_id is not None:
        c.execute("SELECT channel_id, source_channel_id FROM videos WHERE channel_id = ? AND message_id = ? LIMIT 1", (channel_id, message_id))
    else:
        c.execute("SELECT channel_id, source_channel_id FROM videos WHERE message_id = ? LIMIT 1", (message_id,))
    row = c.fetchone()
    target_channel_id = row[0] if (row and row[0]) else (channel_id or active_channel_id)
    tg_channel_id = row[1] if (row and len(row) > 1 and row[1]) else target_channel_id

    allowed_channels = get_user_allowed_channels(conn, user)
    if target_channel_id in (PRAHAAR_4_CHANNEL_ID, SELECTION_3_CHANNEL_ID) and allowed_channels is not None and target_channel_id not in allowed_channels:
        raise HTTPException(status_code=403, detail="Access to this batch is not assigned to your account.")

    item = db.get_video_by_message_id(target_channel_id, message_id)
    if user:
        subj = item.subject if item else ""
        chap = item.chapter if item else ""
        if not check_content_access(conn, user, "pdf", str(message_id), subject=subj, chapter=chap):
            raise HTTPException(status_code=403, detail="Access to this PDF is restricted by the platform owner.")
        if request.method == "GET":
            try:
                conn.execute(
                    "INSERT INTO user_activity_events (user_id, event_type, resource_type, resource_id, title, subject, chapter, created_at) VALUES (?, 'pdf_open', 'pdf', ?, ?, ?, ?, ?)",
                    (user["id"], str(message_id), (item.resolved_filename if item else "document.pdf"), subj, chap, datetime.datetime.now(datetime.timezone.utc).isoformat()),
                )
                conn.commit()
            except Exception:
                pass

    import urllib.parse
    raw_name = item.resolved_filename or item.original_filename or "document.pdf" if item else "document.pdf"
    clean_name = re.sub(r'["\r\n]', '', raw_name)
    ascii_name = clean_name.encode('ascii', 'ignore').decode('ascii').strip() or "document.pdf"
    encoded_name = urllib.parse.quote(clean_name)

    disposition_type = "attachment" if download else "inline"

    # 1. Authenticated S3 proxy stream with Range support & cached s3_key
    range_header = request.headers.get("Range")
    try:
        from cloud.s3_vault import s3_vault
        s3_key = _resolve_s3_key(c, db, target_channel_id, message_id, extensions=[".pdf"])
        if s3_key:
            s3_bucket = s3_vault.get_bucket(target_channel_id)
            if request.method == "HEAD":
                head_obj = s3_vault.client.head_object(Bucket=s3_bucket, Key=s3_key)
                return Response(
                    status_code=200,
                    media_type="application/pdf",
                    headers={
                        "Content-Disposition": f'{disposition_type}; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded_name}',
                        "Accept-Ranges": "bytes",
                        "Cache-Control": "private, max-age=300",
                        "Content-Length": str(head_obj.get("ContentLength", 0)),
                    },
                )
            get_kwargs: Dict[str, Any] = {"Bucket": s3_bucket, "Key": s3_key}
            if range_header and range_header.startswith("bytes="):
                get_kwargs["Range"] = range_header
            s3_resp = s3_vault.client.get_object(**get_kwargs)
            body = s3_resp["Body"]
            content_range = s3_resp.get("ContentRange")
            status_code = 206 if content_range else 200
            pdf_headers = {
                "Content-Disposition": f'{disposition_type}; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded_name}',
                "Accept-Ranges": "bytes",
                "Cache-Control": "private, max-age=300",
                "Content-Length": str(s3_resp.get("ContentLength", 0)),
            }
            if content_range:
                pdf_headers["Content-Range"] = content_range

            def _iter_pdf():
                try:
                    for ch in body.iter_chunks(chunk_size=524288):
                        if ch:
                            yield ch
                finally:
                    body.close()
            return StreamingResponse(
                _iter_pdf(),
                status_code=status_code,
                media_type="application/pdf",
                headers=pdf_headers,
            )
    except Exception as ex:
        logger.debug(f"S3 PDF check note for {message_id}: {ex}")

    # 1b. Local file path fast-serve (if already downloaded/local)
    if item and item.local_file_path and Path(item.local_file_path).exists():
        return FileResponse(
            path=str(item.local_file_path),
            media_type="application/pdf",
            filename=ascii_name,
            headers={
                "Content-Disposition": f'{disposition_type}; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded_name}',
                "Cache-Control": "no-store, private",
            },
        )

    # 2. Local cache or Telegram fast download
    engine = get_stream_engine()
    try:
        cache_file = engine.get_or_cache_pdf(target_channel_id, message_id, tg_channel_id=tg_channel_id)
        if cache_file and cache_file.exists() and cache_file.stat().st_size > 0:
            if request.method == "HEAD":
                return Response(status_code=200, media_type="application/pdf", headers={
                    "Content-Disposition": f'{disposition_type}; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded_name}',
                    "Cache-Control": "public, max-age=604800",
                    "Content-Length": str(cache_file.stat().st_size)
                })
            return FileResponse(
                path=str(cache_file),
                media_type="application/pdf",
                filename=ascii_name,
                headers={
                    "Content-Disposition": f'{disposition_type}; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded_name}',
                    "Cache-Control": "public, max-age=604800"
                }
            )
    except Exception as e:
        logger.warning(f"Fast-cache PDF error for {message_id}: {e}, falling back to stream")

    range_header = request.headers.get("Range")
    try:
        gen, status_code, headers = engine.prepare_stream_response(
            active_channel_id, message_id, range_header
        )
        if download:
            headers["Content-Disposition"] = f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded_name}'
        if request.method == "HEAD":
            return Response(status_code=status_code, headers=headers)
        return StreamingResponse(gen, status_code=status_code, headers=headers)
    except Exception as e:
        logger.error(f"Error viewing PDF {message_id}: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _ensure_local_pdf(message_id: int, channel_id: Optional[int] = None) -> Tuple[Path, Any]:
    """Ensures a PDF is cached locally under cache/pdfs/{channel_id}_{message_id}.pdf for fast CBT parsing."""
    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()
    if channel_id is not None:
        c.execute("SELECT channel_id, source_channel_id FROM videos WHERE channel_id = ? AND message_id = ? LIMIT 1", (channel_id, message_id))
    else:
        c.execute("SELECT channel_id, source_channel_id FROM videos WHERE message_id = ? LIMIT 1", (message_id,))
    row = c.fetchone()
    target_channel_id = row[0] if (row and row[0]) else (channel_id or active_channel_id)
    tg_channel_id = row[1] if (row and len(row) > 1 and row[1]) else target_channel_id
    item = db.get_video_by_message_id(target_channel_id, message_id)

    if item and item.local_file_path and Path(item.local_file_path).exists() and Path(item.local_file_path).stat().st_size > 0:
        return Path(item.local_file_path), item

    pdf_cache_dir = Path("cache/pdfs")
    pdf_cache_dir.mkdir(parents=True, exist_ok=True)
    local_pdf = pdf_cache_dir / f"{target_channel_id}_{message_id}.pdf"

    if local_pdf.exists() and local_pdf.stat().st_size > 1000:
        return local_pdf, item

    # Try S3 direct download first (fast!)
    try:
        import urllib.request
        from cloud.s3_vault import s3_vault
        target_bucket = s3_vault.get_bucket(target_channel_id)
        job = db.get_backup_job(target_channel_id, message_id)
        s3_key = job.get("s3_key") if job and job.get("status") == "completed" else None
        if not s3_key:
            s3_key = s3_vault.find_media_key(message_id, extensions=[".pdf"])
        if s3_key:
            url = s3_vault.generate_presigned_url(key=s3_key, filename=f"{message_id}.pdf", disposition="inline", content_type="application/pdf", bucket=target_bucket)
            if url:
                tmp_path = pdf_cache_dir / f"{target_channel_id}_{message_id}.pdf.tmp"
                urllib.request.urlretrieve(url, str(tmp_path))
                if tmp_path.exists() and tmp_path.stat().st_size > 1000:
                    tmp_path.replace(local_pdf)
                    return local_pdf, item
    except Exception as ex:
        logger.warning(f"S3 fetch for CBT PDF {message_id} failed, trying Telegram cache: {ex}")

    engine = get_stream_engine()
    cache_file = engine.get_or_cache_pdf(target_channel_id, message_id, tg_channel_id=tg_channel_id)
    if cache_file and cache_file.exists() and cache_file.stat().st_size > 0:
        if cache_file != local_pdf:
            import shutil
            shutil.copy2(str(cache_file), str(local_pdf))
        return local_pdf, item

    raise HTTPException(status_code=404, detail="PDF file could not be loaded for CBT simulation")


def _find_uploaded_doc(doc_id: int) -> Optional[Path]:
    up_dir = Path("cache/uploads")
    if not up_dir.exists():
        return None
    for ext in (".pdf", ".pptx", ".ppt"):
        p = up_dir / f"{doc_id}{ext}"
        if p.exists() and p.stat().st_size > 100:
            return p
    return None


def _ensure_cbt_bank_tables(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cbt_documents (
            doc_id INTEGER PRIMARY KEY,
            title TEXT NOT NULL,
            source_type TEXT DEFAULT 'pdf',
            total_questions INTEGER DEFAULT 0,
            valid_count INTEGER DEFAULT 0,
            needs_review_count INTEGER DEFAULT 0,
            avg_confidence REAL DEFAULT 0.0,
            updated_at TEXT NOT NULL
        );
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cbt_questions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doc_id INTEGER NOT NULL,
            q_num INTEGER NOT NULL,
            section INTEGER DEFAULT 0,
            page INTEGER DEFAULT 0,
            rect_json TEXT DEFAULT '[]',
            options_json TEXT DEFAULT '{}',
            option_rects_json TEXT DEFAULT '{}',
            answer TEXT DEFAULT '',
            confidence REAL DEFAULT 1.0,
            validation_status TEXT DEFAULT 'valid',
            issues_json TEXT DEFAULT '[]',
            UNIQUE(doc_id, section, q_num)
        );
    """)


def _persist_manifest_to_db(doc_id: int, manifest: Dict[str, Any]) -> None:
    import json
    try:
        db = get_db()
        conn = db._get_connection()
        _ensure_cbt_bank_tables(conn)
        vs = manifest.get("validation_summary") or {}
        now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
        conn.execute("""
            INSERT INTO cbt_documents (doc_id, title, source_type, total_questions, valid_count, needs_review_count, avg_confidence, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(doc_id) DO UPDATE SET
                title=excluded.title,
                source_type=excluded.source_type,
                total_questions=excluded.total_questions,
                valid_count=excluded.valid_count,
                needs_review_count=excluded.needs_review_count,
                avg_confidence=excluded.avg_confidence,
                updated_at=excluded.updated_at
        """, (
            doc_id,
            manifest.get("title", f"Document {doc_id}"),
            manifest.get("source_type", "pdf"),
            manifest.get("total_questions", 0),
            vs.get("valid_count", 0),
            vs.get("needs_review_count", 0),
            vs.get("avg_confidence", 0.0),
            now_iso,
        ))
        conn.execute("DELETE FROM cbt_questions WHERE doc_id = ?", (doc_id,))
        for q in manifest.get("questions", []):
            val = q.get("validation") or {}
            conn.execute("""
                INSERT OR REPLACE INTO cbt_questions (
                    doc_id, q_num, section, page, rect_json, options_json, option_rects_json,
                    answer, confidence, validation_status, issues_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                doc_id,
                q["q_num"],
                q.get("section", 0),
                q.get("page", 0),
                json.dumps(q.get("rect", [])),
                json.dumps(q.get("options", {}), ensure_ascii=False),
                json.dumps(q.get("option_rects", {})),
                q.get("answer", ""),
                val.get("confidence", 1.0),
                val.get("status", "valid"),
                json.dumps(val.get("issues", [])),
            ))
        conn.commit()
    except Exception as ex:
        logger.warning(f"CBT DB persist note for {doc_id}: {ex}")


def _build_manifest_response(doc_id: int, manifest: Dict[str, Any], subject: str, chapter: str, title: str) -> Dict[str, Any]:
    return {
        "status": "success",
        "mode": manifest.get("mode", "questions"),
        "source_type": manifest.get("source_type", "pdf"),
        "message_id": doc_id,
        "title": manifest.get("title", title),
        "subject": subject,
        "chapter": chapter,
        "total_questions": manifest.get("total_questions", 0),
        "has_answer_key": manifest.get("has_answer_key", False),
        "answered_count": manifest.get("answered_count", 0),
        "validation_summary": manifest.get("validation_summary", {}),
        "questions": [
            {
                "q_num": q["q_num"],
                "section": q.get("section", 0),
                "answer": q.get("answer", ""),
                "options": q.get("options", {}),
                "option_images": {
                    k: f"/api/cbt/opt_image/{doc_id}/{q['q_num']}/{k}?v=14"
                    for k in (q.get("option_rects") or {}).keys()
                },
                "options_meta": q.get("options_meta", {}),
                "validation": q.get("validation", {}),
                "image_url": f"/api/cbt/image/{doc_id}/{q['q_num']}?v=14",
            }
            for q in manifest.get("questions", [])
        ],
    }


_cbt_job_status: Dict[int, Dict[str, Any]] = {}
_cbt_job_lock = threading.Lock()
MAX_CBT_UPLOAD_BYTES = 250 * 1024 * 1024  # 250 MB safety limit


def _start_cbt_parse_job(
    doc_id: int,
    doc_path: Path,
    cache_dir: Path,
    title: str,
    subject: str,
    chapter: str,
    initial_meta: Optional[Dict[str, Any]] = None,
) -> None:
    """Starts a single deduplicated background thread to parse a CBT document with live progress."""
    with _cbt_job_lock:
        existing = _cbt_job_status.get(doc_id)
        if existing and existing.get("status") == "processing":
            return
        meta = initial_meta or {}
        _cbt_job_status[doc_id] = {
            "status": "processing",
            "stage": "starting",
            "current_page": 0,
            "total_pages": meta.get("total_pages", 0),
            "classification": meta.get("classification", "valid_questions"),
            "requires_ocr": meta.get("requires_ocr", False),
            "message": meta.get("message", "Preparing your CBT exam..."),
            "title": title,
            "subject": subject,
            "chapter": chapter,
            "error": None,
        }

    def _progress_cb(cur: int, tot: int, stage: str) -> None:
        with _cbt_job_lock:
            st = _cbt_job_status.get(doc_id)
            if st is not None:
                st["current_page"] = cur
                st["total_pages"] = tot
                st["stage"] = stage

    def _worker() -> None:
        try:
            from core.pdf_cbt_parser import parse_document_for_cbt, prerender_cbt_images
            manifest = parse_document_for_cbt(doc_path, cache_dir, title=title, progress_cb=_progress_cb)
            _persist_manifest_to_db(doc_id, manifest)
            threading.Thread(target=prerender_cbt_images, args=(doc_path, cache_dir, 0, 5), daemon=True).start()
            with _cbt_job_lock:
                st = _cbt_job_status.get(doc_id)
                if st is not None:
                    st["status"] = "ready"
                    st["stage"] = "ready"
                    st["total_questions"] = manifest.get("total_questions", 0)
        except Exception as ex:
            logger.error(f"Background CBT parse failed for {doc_id}: {ex}")
            with _cbt_job_lock:
                st = _cbt_job_status.get(doc_id)
                if st is not None:
                    st["status"] = "error"
                    st["stage"] = "error"
                    st["error"] = str(ex)

    threading.Thread(target=_worker, name=f"CbtParse-{doc_id}", daemon=True).start()


@app.post("/api/cbt/upload")
async def upload_document_for_cbt(
    file: UploadFile = File(...),
    subject: str = Query("Uploaded"),
    chapter: str = Query("Custom CBT"),
    async_mode: bool = Query(False),
):
    """Uploads a PDF, PPT, or PPTX file, pre-validates it, and converts it into a CBT question bank."""
    from core.document_ingestor import prevalidate_document
    from core.pdf_cbt_parser import parse_document_for_cbt, prerender_cbt_images

    fname = file.filename or "upload.pdf"
    ext = Path(fname).suffix.lower()
    if ext not in (".pdf", ".ppt", ".pptx"):
        return JSONResponse(
            status_code=400,
            content={"status": "rejected", "classification": "unsupported", "detail": "Only .pdf, .ppt, and .pptx files are supported.", "message": "Only .pdf, .ppt, and .pptx files are supported."},
        )

    doc_id = int(time.time() * 1000) % 900000000 + 100000000
    up_dir = Path("cache/uploads")
    up_dir.mkdir(parents=True, exist_ok=True)
    dest = up_dir / f"{doc_id}{ext}"

    # Stream upload to disk in 256 KB chunks to avoid RAM spikes on 1 GB server
    total_bytes = 0
    try:
        with open(dest, "wb") as out_f:
            while True:
                chunk = await file.read(262144)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > MAX_CBT_UPLOAD_BYTES:
                    out_f.close()
                    dest.unlink(missing_ok=True)
                    raise HTTPException(status_code=413, detail="File exceeds 250 MB upload limit.")
                out_f.write(chunk)
    except HTTPException:
        raise
    except Exception as ex:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"Failed to receive uploaded file: {ex}")

    if total_bytes < 64:
        dest.unlink(missing_ok=True)
        return JSONResponse(
            status_code=400,
            content={"status": "rejected", "classification": "corrupted_or_encrypted", "detail": "Uploaded file is empty or invalid.", "message": "Uploaded file is empty or invalid."},
        )

    loop = asyncio.get_event_loop()
    pre = await loop.run_in_executor(None, lambda: prevalidate_document(dest, title=fname))
    if not pre.get("supported"):
        dest.unlink(missing_ok=True)
        return {
            "status": "rejected",
            "message_id": doc_id,
            "title": fname,
            "classification": pre.get("classification"),
            "source_type": pre.get("source_type"),
            "total_pages": pre.get("total_pages", 0),
            "message": pre.get("message", "Document cannot be converted into CBT."),
        }

    cache_dir = Path("cache/cbt") / str(doc_id)
    if async_mode:
        _start_cbt_parse_job(doc_id, dest, cache_dir, fname, subject, chapter, initial_meta=pre)
        return {
            "status": "processing",
            "message_id": doc_id,
            "doc_id": doc_id,
            "title": fname,
            "classification": pre.get("classification"),
            "requires_ocr": pre.get("requires_ocr", False),
            "total_pages": pre.get("total_pages", 0),
            "message": pre.get("message", "Preparing your CBT exam..."),
        }

    manifest = await loop.run_in_executor(None, lambda: parse_document_for_cbt(dest, cache_dir, title=fname))
    _persist_manifest_to_db(doc_id, manifest)
    threading.Thread(target=prerender_cbt_images, args=(dest, cache_dir, 0, 5), daemon=True).start()
    resp = _build_manifest_response(doc_id, manifest, subject, chapter, fname)
    resp["classification"] = pre.get("classification")
    resp["prevalidation_message"] = pre.get("message")
    return resp


@app.get("/api/cbt/status/{doc_id}")
async def get_cbt_parse_status(doc_id: int, include_manifest: bool = Query(True)):
    """Returns live background CBT parsing progress and manifest once ready."""
    import json as _json
    cache_dir = Path("cache/cbt") / str(doc_id)
    manifest_path = cache_dir / "manifest.json"

    with _cbt_job_lock:
        job = dict(_cbt_job_status.get(doc_id) or {})

    if job.get("status") == "error":
        return {"status": "error", "message_id": doc_id, "error": job.get("error", "Parsing failed")}

    if manifest_path.exists() and job.get("status") != "processing":
        if not include_manifest:
            return {"status": "ready", "message_id": doc_id}
        try:
            manifest = _json.loads(manifest_path.read_text(encoding="utf-8"))
            title = job.get("title") or manifest.get("title") or f"Sheet {doc_id}"
            subject = job.get("subject") or "Practice"
            chapter = job.get("chapter") or "Custom CBT"
            return {
                "status": "ready",
                "message_id": doc_id,
                "classification": job.get("classification"),
                "manifest": _build_manifest_response(doc_id, manifest, subject, chapter, title),
            }
        except Exception as ex:
            return {"status": "error", "message_id": doc_id, "error": str(ex)}

    if job:
        return {
            "status": job.get("status", "processing"),
            "message_id": doc_id,
            "stage": job.get("stage", "parsing"),
            "current_page": job.get("current_page", 0),
            "total_pages": job.get("total_pages", 0),
            "classification": job.get("classification"),
            "requires_ocr": job.get("requires_ocr", False),
            "message": job.get("message", "Preparing your CBT exam..."),
        }

    raise HTTPException(status_code=404, detail="CBT job not found")


@app.get("/api/cbt/review/{doc_id}")
def get_cbt_review_queue(doc_id: int):
    """Returns validation summary and questions flagged for manual review."""
    import json
    cache_dir = Path("cache/cbt") / str(doc_id)
    manifest_path = cache_dir / "manifest.json"
    if not manifest_path.exists():
        raise HTTPException(status_code=404, detail="CBT manifest not found")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    flagged = [
        {
            "q_num": q["q_num"],
            "answer": q.get("answer", ""),
            "options": q.get("options", {}),
            "validation": q.get("validation", {}),
            "image_url": f"/api/cbt/image/{doc_id}/{q['q_num']}?v=14",
        }
        for q in manifest.get("questions", [])
        if (q.get("validation") or {}).get("status") == "needs_review"
    ]
    return {"doc_id": doc_id, "validation_summary": manifest.get("validation_summary", {}), "flagged": flagged}


class CbtQuestionPatchModel(BaseModel):
    answer: Optional[str] = None
    options: Optional[Dict[str, str]] = None
    validation_status: Optional[str] = None


@app.patch("/api/cbt/question/{doc_id}/{q_num}")
def patch_cbt_question(doc_id: int, q_num: int, req: CbtQuestionPatchModel):
    """Updates an option, answer, or review status for a flagged CBT question."""
    import json
    from core.cbt_validator import validate_cbt_manifest
    manifest_path = Path("cache/cbt") / str(doc_id) / "manifest.json"
    if not manifest_path.exists():
        raise HTTPException(status_code=404, detail="CBT manifest not found")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    found = None
    for q in manifest.get("questions", []):
        if q["q_num"] == q_num:
            if req.answer is not None:
                q["answer"] = req.answer.lower().strip()
            if req.options is not None:
                q["options"] = req.options
                q["options_meta"] = {"status": "complete" if len(req.options) >= 4 else "partial", "mode": "text", "extracted_count": len(req.options)}
            found = q
            break
    if not found:
        raise HTTPException(status_code=404, detail="Question not found")
    manifest = validate_cbt_manifest(manifest)
    if req.validation_status in ("valid", "needs_review"):
        found["validation"]["status"] = req.validation_status
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
    _persist_manifest_to_db(doc_id, manifest)
    return {"status": "updated", "question": found, "validation_summary": manifest.get("validation_summary", {})}


_cbt_parse_locks: Dict[int, asyncio.Lock] = {}


def _get_cbt_parse_lock(message_id: int) -> asyncio.Lock:
    if message_id not in _cbt_parse_locks:
        _cbt_parse_locks[message_id] = asyncio.Lock()
    return _cbt_parse_locks[message_id]


@app.get("/api/cbt/pdf/{message_id}")
async def get_cbt_pdf_manifest(message_id: int, request: Request, async_mode: bool = Query(False), channel_id: Optional[int] = None):
    """Parses a PDF/PPT/PPTX document into visual CBT question crops, options, and answer keys."""
    import json as _json
    from core.pdf_cbt_parser import parse_document_for_cbt, prerender_cbt_images
    from core.document_ingestor import prevalidate_document

    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    user = getattr(request.state, "user", None)
    if channel_id is not None:
        vrow = conn.execute("SELECT channel_id, subject, chapter FROM videos WHERE channel_id = ? AND message_id = ? LIMIT 1", (channel_id, message_id)).fetchone()
    else:
        vrow = conn.execute("SELECT channel_id, subject, chapter FROM videos WHERE message_id = ? LIMIT 1", (message_id,)).fetchone()
    target_chan = vrow["channel_id"] if (vrow and vrow["channel_id"]) else (channel_id or active_channel_id)
    if user:
        allowed_channels = get_user_allowed_channels(conn, user)
        if target_chan in (PRAHAAR_4_CHANNEL_ID, SELECTION_3_CHANNEL_ID) and allowed_channels is not None and target_chan not in allowed_channels:
            raise HTTPException(status_code=403, detail="Access to this batch is not assigned to your account.")
        subj = vrow["subject"] if vrow else ""
        chap = vrow["chapter"] if vrow else ""
        if not check_content_access(conn, user, "cbt_doc", str(message_id), subject=subj, chapter=chap):
            raise HTTPException(status_code=403, detail="Access to this CBT exam is restricted by the platform owner.")

    uploaded = _find_uploaded_doc(message_id)
    if uploaded:
        local_doc = uploaded
        item = None
        title = uploaded.name
    else:
        local_doc, item = _ensure_local_pdf(message_id, channel_id=target_chan)
        title = (item.resolved_filename or item.original_filename) if item else f"Sheet {message_id}"

    cache_dir = Path("cache/cbt") / str(message_id)
    manifest_path = cache_dir / "manifest.json"
    subject = item.subject if item else "Practice"
    chapter = item.chapter if item else "Custom CBT"

    # Fast path: return cached manifest without re-parsing
    if manifest_path.exists():
        try:
            manifest = _json.loads(manifest_path.read_text(encoding="utf-8"))
            return _build_manifest_response(message_id, manifest, subject, chapter, title)
        except Exception:
            pass

    if async_mode:
        loop = asyncio.get_event_loop()
        pre = await loop.run_in_executor(None, lambda: prevalidate_document(local_doc, title=title))
        if not pre.get("supported"):
            return {
                "status": "rejected",
                "mode": "notes_only" if pre.get("classification") == "notes_only" else "unsupported",
                "message_id": message_id,
                "title": title,
                "classification": pre.get("classification"),
                "message": pre.get("message"),
                "questions": [],
            }
        _start_cbt_parse_job(message_id, local_doc, cache_dir, title, subject, chapter, initial_meta=pre)
        return {
            "status": "processing",
            "message_id": message_id,
            "title": title,
            "classification": pre.get("classification"),
            "requires_ocr": pre.get("requires_ocr", False),
            "total_pages": pre.get("total_pages", 0),
            "message": pre.get("message", "Preparing your CBT exam..."),
        }

    # Slow path: parse in a thread so the event loop isn't blocked
    lock = _get_cbt_parse_lock(message_id)
    async with lock:
        # Double-check cache after acquiring lock
        if manifest_path.exists():
            try:
                manifest = _json.loads(manifest_path.read_text(encoding="utf-8"))
                return _build_manifest_response(message_id, manifest, subject, chapter, title)
            except Exception:
                pass

        loop = asyncio.get_event_loop()
        manifest = await loop.run_in_executor(
            None, lambda: parse_document_for_cbt(local_doc, cache_dir, title=title)
        )
        _persist_manifest_to_db(message_id, manifest)
        threading.Thread(target=prerender_cbt_images, args=(local_doc, cache_dir, 0, 5), daemon=True).start()

    return _build_manifest_response(message_id, manifest, subject, chapter, title)


@app.get("/api/cbt/image/{message_id}/{q_num}")
async def get_cbt_question_image(message_id: int, q_num: int):
    """Returns cropped PNG/JPEG image for a single CBT question (cached on disk)."""
    from core.pdf_cbt_parser import render_cbt_question_image
    cache_dir = Path("cache/cbt") / str(message_id)
    for ext, mtype in (("jpg", "image/jpeg"), ("png", "image/png")):
        cached = cache_dir / f"q_{q_num}.{ext}"
        if cached.exists():
            return FileResponse(str(cached), media_type=mtype, headers={"Cache-Control": "public, max-age=3600"})

    local_pdf = _find_uploaded_doc(message_id) or (Path("cache/pdfs") / f"{message_id}.pdf")
    if not local_pdf.exists():
        local_pdf, _ = _ensure_local_pdf(message_id)
    loop = asyncio.get_event_loop()
    img_path = await loop.run_in_executor(None, lambda: render_cbt_question_image(local_pdf, cache_dir, q_num))
    if not img_path or not img_path.exists():
        raise HTTPException(status_code=404, detail="Question image not found")
    mtype = "image/jpeg" if img_path.suffix.lower() == ".jpg" else "image/png"
    return FileResponse(str(img_path), media_type=mtype, headers={"Cache-Control": "public, max-age=3600"})


@app.get("/api/cbt/opt_image/{message_id}/{q_num}/{opt}")
async def get_cbt_option_image(message_id: int, q_num: int, opt: str):
    """Returns high-res cropped PNG image for a mathematical/vector CBT option."""
    from core.pdf_cbt_parser import render_cbt_option_image
    cache_dir = Path("cache/cbt") / str(message_id)
    opt_clean = opt.lower().strip()
    cached = cache_dir / f"opt_{q_num}_{opt_clean}.png"
    if cached.exists():
        return FileResponse(str(cached), media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})

    local_pdf = _find_uploaded_doc(message_id) or (Path("cache/pdfs") / f"{message_id}.pdf")
    if not local_pdf.exists():
        local_pdf, _ = _ensure_local_pdf(message_id)
    loop = asyncio.get_event_loop()
    img_path = await loop.run_in_executor(None, lambda: render_cbt_option_image(local_pdf, cache_dir, q_num, opt))
    if not img_path or not img_path.exists():
        raise HTTPException(status_code=404, detail="Option image not found")
    return FileResponse(str(img_path), media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})


@app.post("/api/cbt/preload/{message_id}")
def preload_cbt_set(message_id: int, start: int = 0, count: int = 25):
    """Pre-renders a selected question set in the background so switching questions is instant."""
    from core.pdf_cbt_parser import prerender_cbt_images
    local_pdf = _find_uploaded_doc(message_id) or (Path("cache/pdfs") / f"{message_id}.pdf")
    if local_pdf.exists():
        cache_dir = Path("cache/cbt") / str(message_id)
        threading.Thread(target=prerender_cbt_images, args=(local_pdf, cache_dir, max(0, start), min(30, max(1, count))), daemon=True).start()
    return {"status": "ok"}


def _ensure_cbt_attempts_table(conn: sqlite3.Connection) -> None:
    conn.execute("""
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
            created_at TEXT NOT NULL
        );
    """)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(cbt_attempts)").fetchall()}
    if "video_message_id" not in cols:
        conn.execute("ALTER TABLE cbt_attempts ADD COLUMN video_message_id INTEGER DEFAULT NULL;")
    if "quiz_key" not in cols:
        conn.execute("ALTER TABLE cbt_attempts ADD COLUMN quiz_key TEXT DEFAULT '';")


class CbtExplainRequest(BaseModel):
    doc_id: int
    q_num: int
    force_refresh: bool = False


_cbt_ai_solver = None
_cbt_explain_rate: Dict[str, List[float]] = {}
_cbt_explain_rate_lock = threading.Lock()


def _get_cbt_solver():
    global _cbt_ai_solver
    if _cbt_ai_solver is None:
        from core.cbt_ai_solver import CbtAiSolver
        _cbt_ai_solver = CbtAiSolver(get_db())
    return _cbt_ai_solver


@app.post("/api/cbt/explain")
def explain_cbt_question(req: CbtExplainRequest, request: Request):
    """Generates or returns cached Hinglish step-by-step AI solution for a CBT question."""
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")

    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    vid = conn.execute(
        "SELECT channel_id, subject, chapter FROM videos WHERE message_id = ? LIMIT 1",
        (int(req.doc_id),),
    ).fetchone()
    if vid:
        allowed_channels = get_user_allowed_channels(conn, user)
        if vid["channel_id"] in (PRAHAAR_4_CHANNEL_ID, SELECTION_3_CHANNEL_ID) and allowed_channels is not None and vid["channel_id"] not in allowed_channels:
            raise HTTPException(status_code=403, detail="Access to this batch is not assigned to your account.")
        if not check_content_access(conn, user, "pdf", str(req.doc_id), subject=vid["subject"] or "", chapter=vid["chapter"] or ""):
            raise HTTPException(status_code=403, detail="Access to this test is restricted.")

    # Simple per-user rate limit (max 25 requests per 60s)
    uid_key = str(user.get("id") or "anon")
    now_ts = time.time()
    with _cbt_explain_rate_lock:
        hist = [t for t in _cbt_explain_rate.get(uid_key, []) if now_ts - t < 60.0]
        if len(hist) >= 25:
            raise HTTPException(status_code=429, detail="Rate limit exceeded. Please wait a few seconds.")
        hist.append(now_ts)
        _cbt_explain_rate[uid_key] = hist

    def _ensure_pdf_for_solver(doc_id_val: int):
        local_pdf = _find_uploaded_doc(doc_id_val) or (Path("cache/pdfs") / f"{doc_id_val}.pdf")
        if not local_pdf.exists():
            local_pdf, _ = _ensure_local_pdf(doc_id_val)
        return local_pdf

    solver = _get_cbt_solver()
    try:
        res = solver.explain_question(
            int(req.doc_id),
            int(req.q_num),
            ensure_pdf_fn=_ensure_pdf_for_solver,
            force_refresh=bool(req.force_refresh and user.get("role") == "super_owner"),
        )
        sol = res["solution"]
        return {
            "status": sol.get("status", "ready"),
            "validation_status": sol.get("validation_status", "verified"),
            "cached": bool(res.get("cached")),
            "error_message": sol.get("error_message") or "",
            "solution": {
                "doc_id": sol["doc_id"],
                "q_num": sol["q_num"],
                "correct_answer": sol.get("correct_answer") or "",
                "difficulty": sol.get("difficulty") or "medium",
                "concept_tags": sol.get("concept_tags") or "",
                "question_understanding": sol.get("question_understanding") or "",
                "core_concept": sol.get("core_concept") or "",
                "formula_rule": sol.get("formula_rule") or "",
                "short_trick": sol.get("short_trick") or "",
                "basic_method": sol.get("basic_method") or "",
                "step_by_step": sol.get("step_by_step") or "",
                "common_mistake": sol.get("common_mistake") or "",
                "final_verified_answer": sol.get("final_verified_answer") or "",
                "ai_model": sol.get("ai_model") or "",
            },
        }
    except ValueError as ve:
        raise HTTPException(status_code=404, detail=str(ve))
    except RuntimeError as re_err:
        raise HTTPException(status_code=503, detail=str(re_err))
    except Exception as e:
        logger.error(f"CBT explain error ({req.doc_id} Q.{req.q_num}): {e}")
        raise HTTPException(status_code=500, detail="Unable to generate explanation right now.")


@app.post("/api/owner/upload-media")
async def owner_upload_media(
    request: Request,
    channel_id: int = Form(...),
    subject: str = Form(...),
    chapter: str = Form(...),
    title: str = Form(...),
    file: UploadFile = File(...),
):
    """Allows Owner/Sub-Admin to dynamically upload a Video or PDF directly into a Batch -> Subject -> Chapter."""
    user = getattr(request.state, "user", None)
    if not user or user.get("role") not in ("super_owner", "sub_admin"):
        raise HTTPException(status_code=403, detail="Owner or Admin access required")

    from utils.filename_utils import sanitize_filename
    orig_fn = (file.filename or "upload.bin").strip()
    ext = ("." + orig_fn.rsplit(".", 1)[1].lower()) if "." in orig_fn else ""
    if ext not in (".mp4", ".mkv", ".webm", ".pdf"):
        raise HTTPException(status_code=400, detail="Only .mp4, .mkv, .webm videos or .pdf files are supported")

    clean_subj = sanitize_filename(subject.strip() or "General", max_length=60)
    clean_chap = sanitize_filename(chapter.strip() or "General", max_length=60)
    clean_title = sanitize_filename(title.strip() or orig_fn.rsplit(".", 1)[0], max_length=120)

    db = get_db()
    uploads_dir = Path(db.db_path).parent / "uploads"
    uploads_dir.mkdir(parents=True, exist_ok=True)

    with db._get_connection() as conn:
        row_min = conn.execute("SELECT MIN(message_id) FROM videos").fetchone()
        next_neg_id = min(-100000, (int(row_min[0]) if row_min and row_min[0] is not None else 0) - 1)
        row_seq = conn.execute(
            "SELECT COALESCE(MAX(sequence_index), 0) FROM videos WHERE channel_id=? AND subject=? AND chapter=?",
            (int(channel_id), clean_subj, clean_chap),
        ).fetchone()
        next_seq = int(row_seq[0] or 0) + 1

    resolved_fn = f"{next_seq:02d} - {clean_title}{ext}"
    safe_disk_name = f"{int(channel_id)}_{abs(next_neg_id)}_{sanitize_filename(clean_title, max_length=60)}{ext}"
    dest_path = uploads_dir / safe_disk_name

    total_bytes = 0
    try:
        with open(dest_path, "wb") as out_f:
            while True:
                chunk = await file.read(65536)
                if not chunk:
                    break
                out_f.write(chunk)
                total_bytes += len(chunk)
    except Exception as e:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=500, detail=f"Upload write failed: {e}")

    if total_bytes < 128:
        dest_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded file is empty")

    is_pdf = (ext == ".pdf")
    mime_type = "application/pdf" if is_pdf else "video/mp4"
    dur_secs = 0
    if not is_pdf:
        try:
            import subprocess, shutil
            ffprobe_bin = shutil.which("ffprobe") or "/usr/bin/ffprobe"
            if os.path.exists(ffprobe_bin):
                pr = subprocess.run(
                    [ffprobe_bin, "-v", "error", "-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1", str(dest_path)],
                    capture_output=True, text=True, timeout=15,
                )
                if pr.returncode == 0 and pr.stdout.strip():
                    dur_secs = int(float(pr.stdout.strip()))
        except Exception:
            pass

    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    s3_key = None
    try:
        from cloud.s3_vault import s3_vault
        target_bucket = s3_vault.get_bucket(int(channel_id))
        cand_key = s3_vault.build_s3_key(clean_subj, clean_chap, resolved_fn, is_pdf=is_pdf, channel_id=int(channel_id))
        ok, up_key, _ = s3_vault.upload_file_multipart(str(dest_path), cand_key, bucket=target_bucket)
        if ok:
            s3_key = up_key
    except Exception as s3_err:
        logger.warning(f"Direct upload S3 sync note (serving from local disk): {s3_err}")

    with db._get_connection() as conn:
        conn.execute(
            """
            INSERT INTO videos (
                channel_id, message_id, message_date, original_caption, original_filename,
                mime_type, file_size, duration_seconds, subject, chapter, sequence_index,
                resolved_filename, local_file_path, download_status, downloaded_bytes,
                is_classified, confidence_score, is_new
            ) VALUES (?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?, 'completed', ?, 1, 1.0, 1)
            """,
            (
                int(channel_id), next_neg_id, now_iso, orig_fn, mime_type, total_bytes,
                dur_secs, clean_subj, clean_chap, next_seq, resolved_fn, str(dest_path), total_bytes,
            ),
        )
        if s3_key:
            conn.execute(
                """
                INSERT INTO backup_jobs (
                    channel_id, message_id, job_type, status, s3_key, file_size, bytes_processed,
                    completed_at, created_at, updated_at
                ) VALUES (?, ?, 's3_upload', 'completed', ?, ?, ?, ?, ?, ?)
                ON CONFLICT(channel_id, message_id) DO UPDATE SET status='completed', s3_key=excluded.s3_key, updated_at=excluded.updated_at
                """,
                (int(channel_id), next_neg_id, s3_key, total_bytes, total_bytes, now_iso, now_iso, now_iso),
            )
        conn.commit()

    return {
        "status": "success",
        "item": {
            "channel_id": int(channel_id),
            "message_id": next_neg_id,
            "message_date": now_iso,
            "original_filename": orig_fn,
            "resolved_filename": resolved_fn,
            "subject": clean_subj,
            "chapter": clean_chap,
            "sequence_index": next_seq,
            "file_size": total_bytes,
            "duration_seconds": dur_secs,
            "is_pdf": is_pdf,
            "mime_type": mime_type,
            "s3_backed": bool(s3_key),
        },
    }


_study_guide_pdf_cache: Dict[tuple, bytes] = {}


@app.get("/api/study-guide/data")
def get_live_study_guide_data(request: Request, channel_id: Optional[int] = None):
    """Returns live, auto-updated chapter & lecture study order for the active batch."""
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")

    cid = int(channel_id or active_channel_id or PRAHAAR_4_CHANNEL_ID)
    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    allowed_channels = get_user_allowed_channels(conn, user)
    if cid in (PRAHAAR_4_CHANNEL_ID, SELECTION_3_CHANNEL_ID) and allowed_channels is not None and cid not in allowed_channels:
        raise HTTPException(status_code=403, detail="Access to this batch is not assigned to your account.")

    rows = conn.execute(
        """
        SELECT message_id, subject, chapter, resolved_filename, mime_type, duration_seconds, message_date, sequence_index
        FROM videos
        WHERE channel_id = ?
        ORDER BY message_date ASC, message_id ASC
        """,
        (cid,),
    ).fetchall()

    CHAPTER_ORDER = {
        "Mathematics": ["Introduction", "Calculation Videos", "Digital Sum", "Algebra", "Quadratic Equation", "Profit And Loss"],
        "English": ["Introduction", "Grammar", "Vocabulary", "Article"],
        "Reasoning": ["Introduction", "Calendar", "Figure Counting", "Word Formation", "Alphanumeric Series", "Order And Ranking", "Maths Operators", "Address Based Questions"],
        "General Studies": ["Batch Planner", "Gs By Deepak Sir", "Gs By Himanshu Sir", "Polity", "Geography", "Static Gk By Shubham Maam", "Current Affairs", "Lmc Series"],
        "Science": ["DEMO Class Only", "Science By Pushpendra Sir", "Biology", "Physics", "Chemistry"],
    }
    SUBJECT_ORDER = ["General Studies", "Science", "Mathematics", "English", "Reasoning"]

    grouped: Dict[str, Dict[str, Dict[str, Any]]] = {}
    for r in rows:
        subj = r["subject"] or "General"
        chap = r["chapter"] or "General"
        is_vid = (r["mime_type"] or "").startswith("video") or (r["duration_seconds"] or 0) > 0
        s_map = grouped.setdefault(subj, {})
        c_obj = s_map.setdefault(chap, {"videos": [], "pdf_count": 0})
        if is_vid:
            dur = int(r["duration_seconds"] or 0)
            m, sec = divmod(dur, 60)
            h, m = divmod(m, 60)
            dstr = f"{h}:{m:02d}:{sec:02d}" if h else f"{m}:{sec:02d}"
            c_obj["videos"].append({
                "message_id": r["message_id"],
                "seq": len(c_obj["videos"]) + 1,
                "title": r["resolved_filename"],
                "date": (r["message_date"] or "")[:10],
                "duration": dstr,
            })
        else:
            c_obj["pdf_count"] += 1

    ordered_subjects = [s for s in SUBJECT_ORDER if s in grouped] + sorted([s for s in grouped if s not in SUBJECT_ORDER])
    result = []
    for subj in ordered_subjects:
        chaps = grouped[subj]
        pref = CHAPTER_ORDER.get(subj, [])
        ordered_chaps = [c for c in pref if c in chaps] + sorted([c for c in chaps if c not in pref])
        chap_list = []
        for ch in ordered_chaps:
            info = chaps[ch]
            chap_list.append({
                "chapter": ch,
                "video_count": len(info["videos"]),
                "pdf_count": info["pdf_count"],
                "videos": info["videos"],
            })
        result.append({"subject": subj, "chapters": chap_list})

    return {"channel_id": cid, "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "subjects": result}


@app.get("/api/study-guide/pdf")
def get_live_study_guide_pdf(request: Request, channel_id: Optional[int] = None):
    """Dynamically generates & caches a styled Study Order Guide PDF from live DB state."""
    data = get_live_study_guide_data(request, channel_id=channel_id)
    cid = data["channel_id"]
    total_v = sum(c["video_count"] for s in data["subjects"] for c in s["chapters"])
    total_p = sum(c["pdf_count"] for s in data["subjects"] for c in s["chapters"])
    cache_key = (cid, total_v, total_p)

    if cache_key not in _study_guide_pdf_cache:
        import fitz
        doc = fitz.open()
        W, H, M = 595, 842, 36
        page = doc.new_page(width=W, height=H)
        y = 42

        def _np():
            nonlocal page, y
            page = doc.new_page(width=W, height=H)
            y = 40

        def _need(h_req):
            if y + h_req > H - 36:
                _np()

        # Title Banner
        page.draw_rect(fitz.Rect(M, 24, W - M, 78), color=None, fill=(0.06, 0.11, 0.25))
        batch_label = "Prahaar 4.0" if cid == PRAHAAR_4_CHANNEL_ID else "Selection 3.0"
        page.insert_text((M + 14, 46), f"{batch_label} — Live Study Order Guide", fontsize=15, fontname="helv", color=(0.22, 0.74, 0.97))
        page.insert_text(
            (M + 14, 64),
            f"Auto-Updated: {datetime.datetime.now().strftime('%d %b %Y, %I:%M %p')}  |  {total_v} Videos  •  {total_p} PDFs",
            fontsize=9, fontname="helv", color=(0.8, 0.86, 0.94),
        )
        y = 96

        for s_obj in data["subjects"]:
            subj = s_obj["subject"]
            _need(44)
            page.draw_rect(fitz.Rect(M, y - 12, W - M, y + 8), color=None, fill=(0.12, 0.23, 0.54))
            page.insert_text((M + 10, y + 2), f"SUBJECT: {subj.upper()}", fontsize=10.5, fontname="helv", color=(1, 1, 1))
            y += 18

            roadmap = " -> ".join(f"{i}. {c['chapter']}" for i, c in enumerate(s_obj["chapters"], 1))
            line = "Order: "
            for w in roadmap.split():
                if len(line) + len(w) + 1 > 94:
                    _need(13)
                    page.insert_text((M + 2, y), line, fontsize=8.3, fontname="helv", color=(0.06, 0.42, 0.28))
                    y += 11.5
                    line = "   " + w
                else:
                    line += (" " if line.strip() else "") + w
            if line.strip():
                _need(13)
                page.insert_text((M + 2, y), line, fontsize=8.3, fontname="helv", color=(0.06, 0.42, 0.28))
                y += 15

            for c_obj in s_obj["chapters"]:
                _need(26)
                page.draw_rect(fitz.Rect(M, y - 10, W - M, y + 5), color=None, fill=(0.94, 0.96, 0.99))
                page.insert_text(
                    (M + 6, y + 1),
                    f"{c_obj['chapter']}  ({c_obj['video_count']} Videos • {c_obj['pdf_count']} PDFs)",
                    fontsize=9.5, fontname="helv", color=(0.08, 0.25, 0.58),
                )
                y += 15
                for v in c_obj["videos"]:
                    _need(13)
                    txt = f"  {v['title']}   [{v['date']} | {v['duration']}]"
                    if len(txt) > 98:
                        txt = txt[:95] + "..."
                    page.insert_text((M + 8, y), txt, fontsize=8.0, fontname="helv", color=(0.15, 0.18, 0.23))
                    y += 11.2
                y += 6

        _study_guide_pdf_cache.clear()
        _study_guide_pdf_cache[cache_key] = doc.tobytes()

    return Response(
        content=_study_guide_pdf_cache[cache_key],
        media_type="application/pdf",
        headers={
            "Content-Disposition": "inline; filename=Prahaar_Study_Order_Guide.pdf",
            "Cache-Control": "no-store",
        },
    )


class CbtAttemptModel(BaseModel):
    pdf_message_id: int
    video_message_id: Optional[int] = None
    quiz_key: str = ""
    title: str
    subject: str = ""
    chapter: str = ""
    total_questions: int = 0
    correct: int = 0
    wrong: int = 0
    skipped: int = 0
    score: float = 0.0
    max_score: float = 0.0
    accuracy: float = 0.0
    total_time_secs: int = 0
    details: List[Dict[str, Any]] = []


@app.post("/api/cbt/attempts")
def save_cbt_attempt(req: CbtAttemptModel, request: Request):
    import json
    db = get_db()
    conn = db._get_connection()
    _ensure_cbt_attempts_table(conn)
    user = getattr(request.state, "user", None)
    uid = user["id"] if user else None
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    cur = conn.cursor()
    cur.execute("""
        INSERT INTO cbt_attempts (
            pdf_message_id, video_message_id, quiz_key, title, subject, chapter, total_questions,
            correct, wrong, skipped, score, max_score, accuracy,
            total_time_secs, details_json, created_at, user_id
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    """, (
        req.pdf_message_id, req.video_message_id, req.quiz_key, req.title, req.subject, req.chapter, req.total_questions,
        req.correct, req.wrong, req.skipped, req.score, req.max_score, req.accuracy,
        req.total_time_secs, json.dumps(req.details, ensure_ascii=False), now_iso, uid
    ))
    if uid:
        ev_type = "quiz_submit" if (req.quiz_key or req.video_message_id) else "cbt_submit"
        cur.execute(
            "INSERT INTO user_activity_events (user_id, event_type, resource_type, resource_id, title, subject, chapter, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (uid, ev_type, "test", str(req.pdf_message_id), req.title, req.subject, req.chapter, now_iso),
        )
    conn.commit()
    return {"status": "success", "attempt_id": cur.lastrowid}


@app.get("/api/cbt/attempts")
def list_cbt_attempts(
    request: Request,
    subject: Optional[str] = None,
    chapter: Optional[str] = None,
    pdf_message_id: Optional[int] = None,
    video_message_id: Optional[int] = None,
    quiz_key: Optional[str] = None,
):
    import json
    db = get_db()
    conn = db._get_connection()
    _ensure_cbt_attempts_table(conn)
    user = getattr(request.state, "user", None)
    sql = "SELECT * FROM cbt_attempts WHERE 1=1"
    params: List[Any] = []
    if user and user["role"] == "student":
        sql += " AND user_id = ?"
        params.append(user["id"])
    if quiz_key:
        sql += " AND quiz_key = ?"
        params.append(quiz_key)
    elif video_message_id:
        sql += " AND video_message_id = ?"
        params.append(video_message_id)
    elif pdf_message_id:
        sql += " AND pdf_message_id = ?"
        params.append(pdf_message_id)
    elif subject and chapter:
        sql += " AND subject = ? AND chapter = ?"
        params.extend([subject, chapter])
    sql += " ORDER BY id DESC LIMIT 50"
    rows = conn.execute(sql, params).fetchall()
    attempts = []
    for r in rows:
        try:
            details = json.loads(r["details_json"] or "[]")
        except Exception:
            details = []
        attempts.append({
            "id": r["id"],
            "pdf_message_id": r["pdf_message_id"],
            "video_message_id": r["video_message_id"] if "video_message_id" in r.keys() else None,
            "quiz_key": r["quiz_key"] if "quiz_key" in r.keys() else "",
            "title": r["title"],
            "subject": r["subject"],
            "chapter": r["chapter"],
            "total_questions": r["total_questions"],
            "correct": r["correct"],
            "wrong": r["wrong"],
            "skipped": r["skipped"],
            "score": r["score"],
            "max_score": r["max_score"],
            "accuracy": r["accuracy"],
            "total_time_secs": r["total_time_secs"],
            "created_at": r["created_at"],
            "details": details,
        })
    return {"status": "success", "attempts": attempts}


def _ensure_cbt_paused_table(conn: sqlite3.Connection) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cbt_paused_sessions (
            user_id INTEGER NOT NULL,
            message_id INTEGER NOT NULL,
            channel_id INTEGER NOT NULL DEFAULT -1004454195218,
            state_json TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY(user_id, message_id)
        )
    """)


@app.get("/api/cbt/pause/{message_id}")
def get_cbt_paused_session(message_id: int, request: Request):
    import json
    user = getattr(request.state, "user", None)
    if not user:
        return {"status": "none"}
    db = get_db()
    conn = db._get_connection()
    _ensure_cbt_paused_table(conn)
    row = conn.execute(
        "SELECT state_json, updated_at FROM cbt_paused_sessions WHERE user_id = ? AND message_id = ?",
        (user["id"], message_id),
    ).fetchone()
    if not row:
        return {"status": "none"}
    try:
        return {"status": "found", "session": json.loads(row[0]), "updated_at": row[1]}
    except Exception:
        return {"status": "none"}


@app.post("/api/cbt/pause/{message_id}")
async def save_cbt_paused_session(message_id: int, request: Request):
    import json
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    body = await request.json()
    channel_id = int(body.get("channel_id") or active_channel_id)
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    db = get_db()
    conn = db._get_connection()
    _ensure_cbt_paused_table(conn)
    conn.execute(
        """
        INSERT INTO cbt_paused_sessions (user_id, message_id, channel_id, state_json, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(user_id, message_id) DO UPDATE SET
            channel_id = excluded.channel_id,
            state_json = excluded.state_json,
            updated_at = excluded.updated_at
        """,
        (user["id"], message_id, channel_id, json.dumps(body, ensure_ascii=False), now_iso),
    )
    conn.commit()
    return {"status": "paused", "updated_at": now_iso}


@app.delete("/api/cbt/pause/{message_id}")
def delete_cbt_paused_session(message_id: int, request: Request):
    user = getattr(request.state, "user", None)
    if not user:
        return {"status": "ok"}
    db = get_db()
    conn = db._get_connection()
    _ensure_cbt_paused_table(conn)
    conn.execute(
        "DELETE FROM cbt_paused_sessions WHERE user_id = ? AND message_id = ?",
        (user["id"], message_id),
    )
    conn.commit()
    return {"status": "deleted"}


@app.get("/api/results/attempts")
def list_all_results_attempts(
    request: Request,
    user_id: Optional[int] = None,
    q: Optional[str] = None,
):
    """Returns date-ordered CBT & Quiz results. Students see only their own; Owner/Admin sees all or filtered by student."""
    import json
    user = getattr(request.state, "user", None)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")

    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    _ensure_cbt_attempts_table(conn)

    role = (user.get("role") or "student").lower()
    is_admin = role in ("super_owner", "admin", "sub_admin")

    sql = """
        SELECT ca.*,
               COALESCE(u.name, 'Owner / Legacy') AS student_name,
               COALESCE(u.mobile, '') AS student_mobile,
               COALESCE(u.student_code, '') AS student_code,
               COALESCE(u.role, '') AS user_role
        FROM cbt_attempts ca
        LEFT JOIN users u ON u.id = ca.user_id
        WHERE 1=1
    """
    params: List[Any] = []
    if not is_admin:
        sql += " AND ca.user_id = ?"
        params.append(user["id"])
    elif user_id is not None:
        sql += " AND ca.user_id = ?"
        params.append(user_id)

    if q and q.strip():
        like = f"%{q.strip()}%"
        sql += " AND (ca.title LIKE ? OR ca.subject LIKE ? OR ca.chapter LIKE ? OR u.name LIKE ? OR u.mobile LIKE ?)"
        params.extend([like, like, like, like, like])

    sql += " ORDER BY ca.created_at DESC, ca.id DESC LIMIT 200"
    rows = conn.execute(sql, params).fetchall()
    attempts = []
    for r in rows:
        try:
            details = json.loads(r["details_json"] or "[]")
        except Exception:
            details = []
        attempts.append({
            "id": r["id"],
            "user_id": r["user_id"],
            "student_name": r["student_name"],
            "student_mobile": r["student_mobile"],
            "student_code": r["student_code"],
            "user_role": r["user_role"],
            "pdf_message_id": r["pdf_message_id"],
            "video_message_id": r["video_message_id"] if "video_message_id" in r.keys() else None,
            "quiz_key": r["quiz_key"] if "quiz_key" in r.keys() else "",
            "title": r["title"],
            "subject": r["subject"],
            "chapter": r["chapter"],
            "total_questions": r["total_questions"],
            "correct": r["correct"],
            "wrong": r["wrong"],
            "skipped": r["skipped"],
            "score": r["score"],
            "max_score": r["max_score"],
            "accuracy": r["accuracy"],
            "total_time_secs": r["total_time_secs"],
            "created_at": r["created_at"],
            "details": details,
        })

    students = []
    if is_admin:
        srows = conn.execute(
            "SELECT id, name, mobile, role FROM users WHERE status != 'deleted' ORDER BY role DESC, name ASC"
        ).fetchall()
        students = [dict(sr) for sr in srows]

    return {
        "status": "success",
        "is_admin": is_admin,
        "attempts": attempts,
        "students": students,
    }


def _render_quiz_runner_html(mode: str, video_message_id: Optional[int] = None, subject: str = "", chapter: str = "", quiz_id: Optional[int] = None) -> HTMLResponse:
    import json
    runner_file = TEMPLATES_DIR / "quiz_runner.html"
    if not runner_file.exists():
        return HTMLResponse("<h2>Quiz Runner not found</h2>", status_code=404)
    html_src = runner_file.read_text(encoding="utf-8")
    html_src = html_src.replace("{{ mode | tojson }}", json.dumps(mode))
    html_src = html_src.replace("{{ video_message_id | tojson }}", json.dumps(video_message_id))
    html_src = html_src.replace("{{ subject | tojson }}", json.dumps(subject))
    html_src = html_src.replace("{{ chapter | tojson }}", json.dumps(chapter))
    html_src = html_src.replace("{{ quiz_id | tojson }}", json.dumps(quiz_id))
    return HTMLResponse(html_src, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@app.get("/quiz/video/{video_message_id}", response_class=HTMLResponse)
def open_video_quiz_page(video_message_id: int, quiz_id: Optional[int] = Query(None)):
    return _render_quiz_runner_html("video", video_message_id=video_message_id, quiz_id=quiz_id)


@app.get("/quiz/chapter", response_class=HTMLResponse)
def open_chapter_quiz_page(subject: str = Query(...), chapter: str = Query(...)):
    return _render_quiz_runner_html("chapter", subject=subject, chapter=chapter)


_quiz_tables_ready = False


@app.get("/api/quiz/video/{video_message_id}")
def get_video_quizzes(video_message_id: int, request: Request, include_questions: bool = Query(False)):
    global _quiz_tables_ready
    import json
    from core.html_quiz_manager import ensure_html_quiz_tables, chapter_quiz_numeric_id
    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    if not _quiz_tables_ready:
        ensure_html_quiz_tables(conn)
        _ensure_cbt_attempts_table(conn)
        _quiz_tables_ready = True
    user = getattr(request.state, "user", None)

    vrow = conn.execute(
        "SELECT subject, chapter, resolved_filename FROM videos WHERE message_id = ? LIMIT 1",
        (video_message_id,),
    ).fetchone()
    subj = vrow["subject"] if vrow else ""
    chap = vrow["chapter"] if vrow else ""
    if user and not check_content_access(conn, user, "video", str(video_message_id), subject=subj, chapter=chap):
        raise HTTPException(status_code=403, detail="Access to this video quiz is restricted.")

    q_cols = (
        "message_id, original_filename, subject, chapter, quiz_label, lec_num, quiz_num, "
        "time_seconds, total_questions, has_bilingual"
        + (", questions_json" if include_questions else "")
    )
    qrows = conn.execute(
        f"""
        SELECT {q_cols}
        FROM html_quizzes
        WHERE matched_video_message_id = ?
        ORDER BY quiz_num ASC, message_id ASC
        """,
        (video_message_id,),
    ).fetchall()

    quizzes = []
    q_mids = []
    for r in qrows:
        if user and not check_content_access(conn, user, "html_quiz", str(r["message_id"]), subject=r["subject"], chapter=r["chapter"]):
            continue
        q_mids.append(r["message_id"])
        item_dict = {
            "message_id": r["message_id"],
            "original_filename": r["original_filename"],
            "subject": r["subject"],
            "chapter": r["chapter"],
            "quiz_label": r["quiz_label"],
            "lec_num": r["lec_num"],
            "quiz_num": r["quiz_num"],
            "time_seconds": r["time_seconds"],
            "total_questions": r["total_questions"],
            "has_bilingual": bool(r["has_bilingual"]),
        }
        if include_questions:
            try:
                item_dict["questions"] = json.loads(r["questions_json"] or "[]")
            except Exception:
                item_dict["questions"] = []
        quizzes.append(item_dict)

    # Fetch attempts isolated per student
    attempts = []
    uid_filter = " AND user_id = ?" if (user and user["role"] == "student") else ""
    uid_param = [user["id"]] if (user and user["role"] == "student") else []
    if q_mids:
        placeholders = ",".join("?" for _ in q_mids)
        arows = conn.execute(
            f"SELECT id, pdf_message_id, video_message_id, quiz_key, title, total_questions, correct, wrong, skipped, score, max_score, accuracy, total_time_secs, created_at FROM cbt_attempts WHERE (video_message_id = ? OR pdf_message_id IN ({placeholders})){uid_filter} ORDER BY id DESC LIMIT 30",
            [video_message_id] + q_mids + uid_param,
        ).fetchall()
    else:
        arows = conn.execute(
            f"SELECT id, pdf_message_id, video_message_id, quiz_key, title, total_questions, correct, wrong, skipped, score, max_score, accuracy, total_time_secs, created_at FROM cbt_attempts WHERE video_message_id = ?{uid_filter} ORDER BY id DESC LIMIT 30",
            [video_message_id] + uid_param,
        ).fetchall()
    for a in arows:
        attempts.append(dict(a))

    # Fast SQL summary for Whole Chapter Practice Sheet
    chapter_sheet = None
    if subj and chap and (not user or check_content_access(conn, user, "chapter", f"{subj}::{chap}", subject=subj, chapter=chap)):
        agg = conn.execute(
            "SELECT COUNT(*), COALESCE(SUM(total_questions), 0), COALESCE(SUM(time_seconds), 0) FROM html_quizzes WHERE subject = ? AND chapter = ?",
            (subj, chap),
        ).fetchone()
        if agg and agg[0] > 0:
            ckey = f"chapter::{subj}::{chap}"
            cid = chapter_quiz_numeric_id(subj, chap)
            ch_att = conn.execute(
                f"SELECT id, score, max_score, accuracy, correct, wrong, total_questions, created_at FROM cbt_attempts WHERE (quiz_key = ? OR pdf_message_id = ?){uid_filter} ORDER BY id DESC LIMIT 5",
                [ckey, cid] + uid_param,
            ).fetchall()
            chapter_sheet = {
                "title": f"{chap} — Whole Chapter Practice Sheet",
                "subject": subj,
                "chapter": chap,
                "quiz_count": agg[0],
                "total_questions": agg[1],
                "time_seconds": agg[2],
                "attempts": [dict(x) for x in ch_att],
            }

    return {
        "status": "success",
        "video_message_id": video_message_id,
        "subject": subj,
        "chapter": chap,
        "quizzes": quizzes,
        "attempts": attempts,
        "chapter_sheet": chapter_sheet,
    }


@app.get("/api/quiz/chapter")
def get_chapter_quiz_api(request: Request, subject: str = Query(...), chapter: str = Query(...)):
    from core.html_quiz_manager import get_chapter_merged_quiz
    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    _ensure_cbt_attempts_table(conn)
    user = getattr(request.state, "user", None)
    if user and not check_content_access(conn, user, "chapter", f"{subject}::{chapter}", subject=subject, chapter=chapter):
        raise HTTPException(status_code=403, detail="Access to this chapter quiz is restricted.")
    merged = get_chapter_merged_quiz(conn, subject, chapter)
    if not merged:
        return {"status": "error", "message": f"No HTML quizzes found for {subject} › {chapter}."}
    if user and user["role"] == "student":
        arows = conn.execute(
            "SELECT id, pdf_message_id, quiz_key, title, total_questions, correct, wrong, skipped, score, max_score, accuracy, total_time_secs, created_at FROM cbt_attempts WHERE (quiz_key = ? OR pdf_message_id = ?) AND user_id = ? ORDER BY id DESC LIMIT 20",
            (merged["quiz_key"], merged["quiz_id"], user["id"]),
        ).fetchall()
    else:
        arows = conn.execute(
            "SELECT id, pdf_message_id, quiz_key, title, total_questions, correct, wrong, skipped, score, max_score, accuracy, total_time_secs, created_at FROM cbt_attempts WHERE quiz_key = ? OR pdf_message_id = ? ORDER BY id DESC LIMIT 20",
            (merged["quiz_key"], merged["quiz_id"]),
        ).fetchall()
    return {
        "status": "success",
        "quiz": merged,
        "attempts": [dict(a) for a in arows],
    }


def generate_card_svg(subject: str, chapter: str, seq: int) -> str:
    """Generates a high-aesthetic 16:9 YouTube-style thumbnail SVG with VIDEO XX badges and faculty branding."""
    sub_lower = subject.lower()
    if "math" in sub_lower:
        c1, c2, accent, glow, icon = "#09152e", "#030712", "#38bdf8", "#0284c7", "📐"
        teacher = "Aditya Ranjan Sir"
    elif "reasoning" in sub_lower:
        c1, c2, accent, glow, icon = "#1e0d3b", "#05020a", "#c084fc", "#7e22ce", "🧠"
        teacher = "Vikramjeet Sir"
    elif "english" in sub_lower:
        c1, c2, accent, glow, icon = "#2e0b1f", "#070105", "#f43f5e", "#be123c", "📖"
        teacher = "Neetu Singh Ma'am"
    elif "general" in sub_lower or "science" in sub_lower or "gk" in sub_lower:
        c1, c2, accent, glow, icon = "#06261d", "#010805", "#34d399", "#059669", "🌍"
        teacher = "Deepak Sir (GS)"
    else:
        c1, c2, accent, glow, icon = "#18181b", "#09090b", "#e4e4e7", "#52525b", "▶"
        teacher = "Prahaar Faculty"

    safe_sub = subject[:22].upper()
    safe_chap = chapter[:30]

    return f"""<svg xmlns="http://www.w3.org/2000/svg" width="640" height="360" viewBox="0 0 640 360">
      <defs>
        <linearGradient id="bg" x1="0%" y1="0%" x2="100%" y2="100%">
          <stop offset="0%" stop-color="{c1}" />
          <stop offset="100%" stop-color="{c2}" />
        </linearGradient>
        <radialGradient id="centerGlow" cx="50%" cy="45%" r="50%">
          <stop offset="0%" stop-color="{accent}" stop-opacity="0.35" />
          <stop offset="100%" stop-color="{glow}" stop-opacity="0" />
        </radialGradient>
      </defs>
      
      <!-- Base Background -->
      <rect width="640" height="360" fill="url(#bg)" />
      <circle cx="320" cy="155" r="160" fill="url(#centerGlow)" />

      <!-- Top Left: Subject & Faculty Badge -->
      <rect x="28" y="24" rx="14" ry="14" width="220" height="28" fill="rgba(0,0,0,0.65)" stroke="{accent}" stroke-width="1.2" />
      <text x="40" y="43" font-family="'Segoe UI', Roboto, sans-serif" font-size="11" font-weight="700" fill="{accent}">{icon} {safe_sub}</text>

      <!-- Top Right: Big 'VIDEO XX' Badge -->
      <rect x="490" y="24" rx="14" ry="14" width="122" height="28" fill="{accent}" />
      <text x="551" y="43" text-anchor="middle" font-family="'Segoe UI', Roboto, sans-serif" font-size="12" font-weight="800" fill="#000000">VIDEO {seq:02d}</text>

      <!-- Center Play Button with Glowing Rings -->
      <circle cx="320" cy="155" r="44" fill="rgba(0,0,0,0.7)" stroke="{accent}" stroke-width="2.5" />
      <circle cx="320" cy="155" r="36" fill="{accent}" fill-opacity="0.15" />
      <polygon points="313,141 336,155 313,169" fill="#ffffff" />

      <!-- Bottom Glassmorphism Title Panel -->
      <rect x="24" y="246" rx="12" ry="12" width="592" height="90" fill="rgba(0,0,0,0.65)" stroke="rgba(255,255,255,0.08)" stroke-width="1" />
      <text x="44" y="282" font-family="'Segoe UI', Roboto, sans-serif" font-size="20" font-weight="800" fill="#ffffff">{safe_chap}</text>
      <text x="44" y="312" font-family="'Segoe UI', Roboto, sans-serif" font-size="13" font-weight="600" fill="{accent}">Lecture {seq:02d} • {teacher} • Full HD</text>
    </svg>"""


@app.get("/api/thumbnail/{message_id}")
async def get_video_thumbnail(message_id: int):
    """Serves high-aesthetic HD thumbnail instantly with dynamic badging."""
    db = get_db()
    item = db.get_video_by_message_id(active_channel_id, message_id)
    if item:
        try:
            from utils.thumbnail_generator import ensure_thumbnail_for_item
            hd_thumb = ensure_thumbnail_for_item(item.to_dict())
            if hd_thumb.exists() and hd_thumb.stat().st_size > 0:
                return Response(content=hd_thumb.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=604800"})
        except Exception as ex:
            logger.debug(f"Dynamic thumbnail error for {message_id}: {ex}")

    from core.stream_engine import THUMB_CACHE_DIR
    cache_file = THUMB_CACHE_DIR / f"{message_id}.jpg"
    if cache_file.exists() and cache_file.stat().st_size > 1000:
        return Response(content=cache_file.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "public, max-age=604800"})

    sub = item.subject if item else "Course"
    chap = item.chapter if item else "General"
    seq = item.sequence_index if item else 1

    svg_content = generate_card_svg(sub, chap, seq)
    return Response(content=svg_content, media_type="image/svg+xml", headers={"Cache-Control": "public, max-age=86400"})



@app.post("/api/watch/{message_id}")
async def update_watch_progress(message_id: int, req: WatchProgressRequest, request: Request, channel_id: Optional[int] = None):
    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    user = getattr(request.state, "user", None)
    chan_hint = req.channel_id if req.channel_id is not None else channel_id
    if chan_hint is not None:
        r = conn.execute("SELECT channel_id, subject, chapter, resolved_filename, duration_seconds FROM videos WHERE channel_id = ? AND message_id = ? LIMIT 1", (chan_hint, message_id)).fetchone()
    else:
        r = conn.execute("SELECT channel_id, subject, chapter, resolved_filename, duration_seconds FROM videos WHERE message_id = ? LIMIT 1", (message_id,)).fetchone()
    chan = r["channel_id"] if (r and r["channel_id"]) else (chan_hint or active_channel_id)
    dur = req.duration_seconds or (r["duration_seconds"] if r else 0) or 0
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

    if user:
        uid = user["id"]
        old = conn.execute("SELECT * FROM user_watch_progress WHERE user_id = ? AND channel_id = ? AND message_id = ?", (uid, chan, message_id)).fetchone()
        is_completed = bool(dur > 0 and req.progress_secs >= dur * 0.90)
        new_status = "completed" if is_completed else ("in_progress" if req.progress_secs > 0 else "not_started")
        if old and old["watch_status"] == "completed":
            new_status = "completed"
        if old:
            delta = max(0, req.progress_secs - (old["watch_progress_secs"] or 0))
            if delta > 120:
                delta = 15
            total_play = (old["total_watch_secs"] or 0) + delta
            sessions = (old["view_sessions"] or 0) + (1 if req.progress_secs < 15 and (old["watch_progress_secs"] or 0) > 60 else 0)
            conn.execute(
                """
                UPDATE user_watch_progress
                SET watch_status = ?, watch_progress_secs = ?, duration_seconds = ?,
                    total_watch_secs = ?, view_sessions = ?, last_watched_at = ?
                WHERE user_id = ? AND channel_id = ? AND message_id = ?
                """,
                (new_status, req.progress_secs, dur, total_play, sessions, now_iso, uid, chan, message_id),
            )
        else:
            conn.execute(
                """
                INSERT INTO user_watch_progress (
                    user_id, message_id, channel_id, watch_status, watch_progress_secs,
                    duration_seconds, total_watch_secs, view_sessions, first_watched_at, last_watched_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                """,
                (uid, message_id, chan, new_status, req.progress_secs, dur, min(req.progress_secs, 30), now_iso, now_iso),
            )
        conn.commit()
        return {"status": "success", "watch_status": new_status, "progress_secs": req.progress_secs, "channel_id": chan}

    res = db.update_watch_progress(
        channel_id=chan,
        message_id=message_id,
        progress_secs=req.progress_secs,
        duration_seconds=dur
    )
    return res


@app.post("/api/watch_status/{message_id}")
async def set_watch_status(message_id: int, req: WatchStatusRequest, request: Request, channel_id: Optional[int] = None):
    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    user = getattr(request.state, "user", None)
    if channel_id is not None:
        r = conn.execute("SELECT channel_id, duration_seconds FROM videos WHERE channel_id = ? AND message_id = ? LIMIT 1", (channel_id, message_id)).fetchone()
    else:
        r = conn.execute("SELECT channel_id, duration_seconds FROM videos WHERE message_id = ? LIMIT 1", (message_id,)).fetchone()
    actual_chan = r["channel_id"] if (r and r["channel_id"]) else (channel_id or active_channel_id)
    dur = (r["duration_seconds"] if r else 0) or 0
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()

    if user:
        uid = user["id"]
        st = "completed" if req.status == "watched" else "not_started"
        conn.execute(
            """
            INSERT INTO user_watch_progress (
                user_id, message_id, channel_id, watch_status, watch_progress_secs,
                duration_seconds, total_watch_secs, view_sessions, first_watched_at, last_watched_at
            ) VALUES (?, ?, ?, ?, 0, ?, 0, 1, ?, ?)
            ON CONFLICT(user_id, channel_id, message_id) DO UPDATE SET
                watch_status = excluded.watch_status,
                last_watched_at = excluded.last_watched_at
            """,
            (uid, message_id, actual_chan, st, dur, now_iso, now_iso),
        )
        conn.commit()
        return {"success": True, "message_id": message_id, "status": req.status, "channel_id": actual_chan}

    success = db.mark_as_watched(actual_chan, message_id, status=req.status)
    return {"success": success, "message_id": message_id, "status": req.status, "channel_id": actual_chan}


@app.get("/api/watch_states")
async def get_watch_states(request: Request, channel_id: Optional[int] = None):
    """Returns per-user watched/in-progress message IDs for real-time cross-device sync."""
    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    user = getattr(request.state, "user", None)
    effective_chan = channel_id if channel_id is not None else -1004454195218
    states = {}
    if user:
        rows = conn.execute(
            "SELECT message_id, watch_status, view_sessions, watch_progress_secs, last_watched_at FROM user_watch_progress WHERE user_id = ? AND channel_id = ?",
            (user["id"], effective_chan),
        ).fetchall()
        for r in rows:
            states[r["message_id"]] = {
                "watch_status": "watched" if r["watch_status"] == "completed" else "unwatched",
                "watch_count": r["view_sessions"] or 0,
                "watch_progress_secs": r["watch_progress_secs"] or 0,
                "last_watched_at": r["last_watched_at"],
            }
    return {"status": "success", "count": len(states), "states": states}


@app.get("/api/history")
def get_watch_history(request: Request, channel_id: Optional[int] = None):
    """Returns per-user day-wise organized watch history isolated by batch/channel."""
    db = get_db()
    conn = db._get_connection()
    conn.row_factory = sqlite3.Row
    user = getattr(request.state, "user", None)
    if not user:
        return {"history": []}
    effective_chan = channel_id if channel_id is not None else active_channel_id
    rows = conn.execute(
        """
        SELECT v.id, v.channel_id, v.message_id, v.original_filename, v.resolved_filename,
               v.mime_type, v.file_size, v.duration_seconds, v.subject,
               v.chapter, uwp.watch_status, uwp.view_sessions AS watch_count,
               uwp.watch_progress_secs, uwp.last_watched_at
        FROM user_watch_progress uwp
        JOIN videos v ON v.message_id = uwp.message_id AND v.channel_id = uwp.channel_id
        WHERE uwp.user_id = ? AND uwp.channel_id = ? AND uwp.last_watched_at != ''
        ORDER BY uwp.last_watched_at DESC
        """,
        (user["id"], effective_chan),
    ).fetchall()

    items = [
        {
            "id": r["id"],
            "channel_id": r["channel_id"],
            "message_id": r["message_id"],
            "resolved_filename": r["resolved_filename"] or r["original_filename"],
            "subject": r["subject"],
            "chapter": r["chapter"],
            "duration_seconds": r["duration_seconds"] or 0,
            "watch_progress_secs": r["watch_progress_secs"] or 0,
            "watch_status": "watched" if r["watch_status"] == "completed" else "unwatched",
            "watch_count": r["watch_count"] or 1,
            "last_watched_at": r["last_watched_at"],
            "file_size": r["file_size"] or 0,
            "is_pdf": bool(
                (r["original_filename"] and r["original_filename"].endswith(".pdf")) or
                (r["mime_type"] and "pdf" in r["mime_type"].lower())
            ),
        }
        for r in rows
    ]
    items = filter_items_for_user(conn, user, items)
    return {"history": items}


@app.post("/api/history/clear")
async def clear_watch_history(request: Request, channel_id: Optional[int] = None):
    db = get_db()
    user = getattr(request.state, "user", None)
    effective_chan = channel_id if channel_id is not None else active_channel_id
    with sqlite3.connect(str(db.db_path)) as conn:
        if user:
            conn.execute(
                "DELETE FROM user_watch_progress WHERE user_id = ? AND channel_id = ?",
                (user["id"], effective_chan),
            )
        else:
            conn.execute("""
                UPDATE videos 
                SET last_watched_at = NULL, watch_progress_secs = 0, watch_status = 'unwatched', watch_count = 0
                WHERE channel_id = ?
            """, (effective_chan,))
        conn.commit()
    return {"status": "cleared"}


@app.post("/api/history/remove/{message_id}")
async def remove_from_history(message_id: int, request: Request, channel_id: Optional[int] = None):
    db = get_db()
    user = getattr(request.state, "user", None)
    effective_chan = channel_id if channel_id is not None else active_channel_id
    with sqlite3.connect(str(db.db_path)) as conn:
        if user:
            conn.execute(
                "DELETE FROM user_watch_progress WHERE user_id = ? AND channel_id = ? AND message_id = ?",
                (user["id"], effective_chan, message_id),
            )
        else:
            conn.execute("""
                UPDATE videos 
                SET last_watched_at = NULL, watch_progress_secs = 0, watch_status = 'unwatched'
                WHERE channel_id = ? AND message_id = ?
            """, (effective_chan, message_id))
        conn.commit()
    return {"status": "removed", "message_id": message_id}


@app.post("/api/history/log_open/{message_id}")
async def log_item_opened(message_id: int, request: Request, channel_id: Optional[int] = None):
    """Logs when a lecture or study note is opened by the user with UTC timestamp."""
    db = get_db()
    user = getattr(request.state, "user", None)
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with sqlite3.connect(str(db.db_path)) as conn:
        conn.row_factory = sqlite3.Row
        if channel_id is not None:
            r = conn.execute("SELECT channel_id, duration_seconds FROM videos WHERE channel_id = ? AND message_id = ? LIMIT 1", (channel_id, message_id)).fetchone()
        else:
            r = conn.execute("SELECT channel_id, duration_seconds FROM videos WHERE message_id = ? LIMIT 1", (message_id,)).fetchone()
        target_chan = r["channel_id"] if (r and r["channel_id"]) else (channel_id or active_channel_id)
        dur = (r["duration_seconds"] if r else 0) or 0
        if user:
            conn.execute(
                """
                INSERT INTO user_watch_progress (
                    user_id, message_id, channel_id, watch_status, watch_progress_secs,
                    duration_seconds, total_watch_secs, view_sessions, first_watched_at, last_watched_at
                ) VALUES (?, ?, ?, 'in_progress', 0, ?, 0, 1, ?, ?)
                ON CONFLICT(user_id, channel_id, message_id) DO UPDATE SET
                    last_watched_at = excluded.last_watched_at,
                    view_sessions = user_watch_progress.view_sessions + 1
                """,
                (user["id"], message_id, target_chan, dur, now, now),
            )
        conn.execute("""
            UPDATE videos 
            SET last_watched_at = ?, watch_count = COALESCE(watch_count, 0) + 1
            WHERE channel_id = ? AND message_id = ?
        """, (now, target_chan, message_id))
        conn.commit()
    return {"status": "logged", "message_id": message_id, "channel_id": target_chan, "timestamp": now}


@app.get("/api/quiz/{message_id}")
async def get_quiz(message_id: int):
    db = get_db()
    record = db.get_quiz_by_message(active_channel_id, message_id)
    return record.to_dict() if record else None


@app.post("/api/quiz/{message_id}")
async def submit_quiz(message_id: int, req: QuizSubmitRequest):
    db = get_db()
    video_rec = db.get_video_by_message_id(active_channel_id, message_id)
    if not video_rec:
        raise HTTPException(status_code=404, detail="Item not found")

    quiz_rec = QuizRecord(
        channel_id=active_channel_id,
        message_id=message_id,
        title=video_rec.resolved_filename,
        subject=video_rec.subject,
        chapter=video_rec.chapter,
        score_obtained=req.score_obtained,
        max_score=req.max_score,
        notes=req.notes,
    )
    record_id = db.upsert_quiz_record(quiz_rec)
    return {"success": True, "quiz_id": record_id, "percentage": quiz_rec.score_percentage}


@app.get("/api/analytics")
async def get_analytics():
    db = get_db()
    watch_reports = db.get_watch_reports(active_channel_id)
    quiz_reports = [q.to_dict() for q in db.get_quiz_records(active_channel_id)]
    return {
        "watch_reports": watch_reports,
        "quiz_reports": quiz_reports,
    }


@app.get("/api/notifications")
async def get_recent_notifications():
    """Returns recent backup sync events and new course materials for the top notification dropdown."""
    db = get_db()
    notifications = []
    try:
        with sqlite3.connect(str(db.db_path)) as conn:
            conn.row_factory = sqlite3.Row
            # Check backup_jobs table
            has_jobs = conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='backup_jobs'").fetchone()
            if has_jobs:
                rows = conn.execute("""
                    SELECT b.message_id, b.channel_id, b.job_type, b.file_size, COALESCE(b.completed_at, b.updated_at, '') as completed_at, v.subject, v.chapter, v.resolved_filename, v.sequence_index
                    FROM backup_jobs b
                    LEFT JOIN videos v ON b.message_id = v.message_id AND b.channel_id = v.channel_id
                    WHERE b.status = 'completed'
                    ORDER BY b.id DESC LIMIT 15
                """).fetchall()
                for r in rows:
                    mid = r["message_id"]
                    fn = r["resolved_filename"] or f"Lecture {mid}"
                    jtype = (r["job_type"] or "").lower()
                    is_pdf = ("pdf" in jtype) or (fn and fn.lower().endswith(".pdf"))
                    notifications.append({
                        "id": mid,
                        "message_id": mid,
                        "channel_id": r["channel_id"],
                        "title": fn,
                        "subject": r["subject"] or "Mathematics",
                        "chapter": r["chapter"] or "General",
                        "type": "pdf" if is_pdf else "video",
                        "completed_at": r["completed_at"] or "",
                        "text": f"🎉 {'PDF Study Sheet' if is_pdf else 'HD Lecture'} backed up to S3 Vault"
                    })

            if not notifications:
                rows = conn.execute("""
                    SELECT message_id, subject, chapter, resolved_filename, mime_type, message_date
                    FROM videos
                    ORDER BY message_id DESC LIMIT 10
                """).fetchall()
                for r in rows:
                    mid = r["message_id"]
                    fn = r["resolved_filename"] or f"Lecture {mid}"
                    mime = r["mime_type"] or ""
                    is_pdf = ("pdf" in mime.lower()) or (fn and fn.lower().endswith(".pdf"))
                    notifications.append({
                        "id": mid,
                        "message_id": mid,
                        "title": fn,
                        "subject": r["subject"] or "Mathematics",
                        "chapter": r["chapter"] or "General",
                        "type": "pdf" if is_pdf else "video",
                        "completed_at": r["message_date"] or "",
                        "text": f"📥 {'PDF Document' if is_pdf else 'Lecture Video'} available in Vault"
                    })
    except Exception as ex:
        logger.debug(f"Notifications fetch note: {ex}")

    return {
        "success": True,
        "notifications": notifications,
        "unread_count": min(len(notifications), 9)
    }


@app.get("/api/stats/streak")
async def get_study_streak(request: Request):
    """Calculates per-user study habit stats, daily streak, and total learning minutes."""
    db = get_db()
    user = getattr(request.state, "user", None)
    uid = user["id"] if user else None
    try:
        with sqlite3.connect(str(db.db_path)) as conn:
            allowed_channels = get_user_allowed_channels(conn, user)
            if allowed_channels is not None:
                placeholders = ",".join("?" for _ in allowed_channels)
                chan_filter = f"AND channel_id IN ({placeholders})"
                chan_params = list(allowed_channels)
            else:
                chan_filter = ""
                chan_params = []

            if uid is not None:
                watched_count = conn.execute(
                    f"SELECT COUNT(*) FROM user_watch_progress WHERE user_id = ? AND watch_status = 'completed' {chan_filter}",
                    [uid] + chan_params,
                ).fetchone()[0]
                if allowed_channels is not None:
                    placeholders = ",".join("?" for _ in allowed_channels)
                    total_count = conn.execute(
                        f"SELECT COUNT(*) FROM videos WHERE (mime_type LIKE '%video%' OR resolved_filename LIKE '%.mp4') AND channel_id IN ({placeholders})",
                        chan_params,
                    ).fetchone()[0]
                else:
                    total_count = conn.execute(
                        "SELECT COUNT(*) FROM videos WHERE mime_type LIKE '%video%' OR resolved_filename LIKE '%.mp4'"
                    ).fetchone()[0]
                total_watch_secs = conn.execute(
                    f"SELECT COALESCE(SUM(total_watch_secs), 0) FROM user_watch_progress WHERE user_id = ? AND total_watch_secs > 0 {chan_filter}",
                    [uid] + chan_params,
                ).fetchone()[0] or 0
                date_rows = conn.execute(
                    f"""
                    SELECT DISTINCT SUBSTR(last_watched_at, 1, 10)
                    FROM user_watch_progress
                    WHERE user_id = ? AND last_watched_at IS NOT NULL AND last_watched_at != ''
                      AND (watch_status = 'completed' OR watch_progress_secs > 0 OR total_watch_secs > 0) {chan_filter}
                    ORDER BY SUBSTR(last_watched_at, 1, 10) DESC
                    """,
                    [uid] + chan_params,
                ).fetchall()
            else:
                watched_count = conn.execute("SELECT COUNT(*) FROM videos WHERE watch_status = 'watched'").fetchone()[0]
                total_count = conn.execute("SELECT COUNT(*) FROM videos WHERE mime_type LIKE '%video%' OR resolved_filename LIKE '%.mp4'").fetchone()[0]
                total_watch_secs = conn.execute("SELECT SUM(watch_progress_secs) FROM videos WHERE watch_progress_secs > 0").fetchone()[0] or 0
                date_rows = conn.execute("""
                    SELECT DISTINCT SUBSTR(last_watched_at, 1, 10) 
                    FROM videos 
                    WHERE last_watched_at IS NOT NULL AND (watch_status = 'watched' OR watch_progress_secs > 0)
                    ORDER BY SUBSTR(last_watched_at, 1, 10) DESC
                """).fetchall()

            active_dates = set()
            for r in date_rows:
                if r[0]:
                    try:
                        active_dates.add(datetime.date.fromisoformat(str(r[0])))
                    except Exception:
                        pass

            today = datetime.date.today()
            streak_days = 0
            check_d = today
            if check_d not in active_dates:
                check_d = today - datetime.timedelta(days=1)

            while check_d in active_dates:
                streak_days += 1
                check_d -= datetime.timedelta(days=1)

            if streak_days == 0 and (len(active_dates) > 0 or watched_count > 0):
                streak_days = 1
    except Exception as ex:
        logger.debug(f"Stats streak note: {ex}")
        watched_count = 0
        total_count = 100
        total_watch_secs = 0
        streak_days = 0

    return {
        "success": True,
        "watched_lectures": watched_count,
        "total_lectures": max(total_count, 1),
        "total_watch_minutes": int(total_watch_secs // 60),
        "completion_rate_percent": round((watched_count / max(total_count, 1)) * 100, 1),
        "suggested_streak_days": max(1, streak_days)
    }


@app.post("/api/mark_all_seen")
async def mark_all_seen():
    db = get_db()
    db.mark_all_seen(active_channel_id)
    return {"success": True}


@app.get("/api/share_info")
async def get_share_info():
    return share_manager.get_share_info()


_auth_status_cache: Dict[str, Any] = {"data": None, "ts": 0.0}
_AUTH_CACHE_TTL = 60.0

@app.get("/api/auth/status")
def get_auth_status():
    now_ts = time.monotonic()
    if _auth_status_cache["data"] and (now_ts - _auth_status_cache["ts"]) < _AUTH_CACHE_TTL:
        return _auth_status_cache["data"]

    is_auth = telegram_auth.is_authorized
    uinfo = None
    if not is_auth:
        is_auth, uinfo = telegram_auth.check_existing_session(settings.api_id, settings.api_hash)
    elif telegram_auth.client:
        try:
            me = _async_bridge.run_coro(telegram_auth.client.get_me(), timeout=5.0)
            uinfo = telegram_auth._format_user_info(me) if me else None
        except Exception:
            uinfo = {"name": "Telegram User"}
    res = {"is_authorized": bool(is_auth), "user": uinfo}
    if is_auth:
        _auth_status_cache["data"] = res
        _auth_status_cache["ts"] = now_ts
    return res


@app.post("/api/auth/request_otp")
async def request_otp_api(req: OTPRequestModel):
    res = telegram_auth.request_otp(settings.api_id, settings.api_hash, req.phone)
    return res


@app.post("/api/auth/submit_otp")
async def submit_otp_api(req: OTPVerifyModel):
    res = telegram_auth.submit_otp(req.code)
    return res


@app.post("/api/auth/submit_2fa")
async def submit_2fa_api(req: TwoFactorModel):
    res = telegram_auth.submit_2fa(req.password)
    return res


@app.get("/api/vault/status")
async def get_vault_clone_status():
    return vault_cloner.state


@app.get("/api/vault/history")
async def get_vault_mirror_history(limit: int = 80, channel_id: Optional[int] = None):
    """Returns genuine Private Telegram Channel mirror stats, live percentage, and transfer history isolated by batch."""
    from core.vault_cloner import SOURCE_CHANNEL_ID, SELECTION_3_CHANNEL_ID, SELECTION_3_MIRROR_DEST
    source_ch = channel_id if channel_id is not None else SOURCE_CHANNEL_ID
    if int(source_ch) == SELECTION_3_CHANNEL_ID:
        active_vault_id = SELECTION_3_MIRROR_DEST
        vault_title = "Selection 3.0 — Gagan Sir (Topic in -1005994968690)"
    else:
        active_vault_id = vault_cloner.get_active_vault_id()
        vault_title = vault_cloner.state.get("channel_title") or vault_cloner.get_active_vault_title()

    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()

    c.execute("""
        SELECT COUNT(*), ROUND(COALESCE(SUM(file_size), 0) / (1024.0 * 1024 * 1024), 2)
        FROM vault_cloned_items
        WHERE source_channel_id = ? AND dest_channel_id = ?
    """, (source_ch, active_vault_id))
    cloned_cnt, cloned_gb = c.fetchone()
    cloned_cnt = cloned_cnt or 0
    cloned_gb = cloned_gb or 0.0

    c.execute("SELECT COUNT(*) FROM backup_jobs WHERE channel_id = ? AND status = 'completed'", (source_ch,))
    s3_ready_cnt = c.fetchone()[0] or 0

    c.execute("SELECT COUNT(*) FROM videos WHERE channel_id = ?", (source_ch,))
    total_batch_cnt = c.fetchone()[0] or 1

    pct_of_s3 = round((cloned_cnt / max(s3_ready_cnt, 1)) * 100, 1)
    pct_of_batch = round((cloned_cnt / max(total_batch_cnt, 1)) * 100, 1)

    c.execute("""
        SELECT vci.source_message_id, vci.file_name, vci.media_type,
               ROUND(COALESCE(vci.file_size, 0) / (1024.0 * 1024.0), 2) as size_mb,
               vci.cloned_at, COALESCE(v.subject, 'General'), COALESCE(v.chapter, 'General')
        FROM vault_cloned_items vci
        LEFT JOIN videos v ON v.channel_id = vci.source_channel_id AND v.message_id = vci.source_message_id
        WHERE vci.source_channel_id = ? AND vci.dest_channel_id = ?
        ORDER BY vci.id DESC
        LIMIT ?
    """, (source_ch, active_vault_id, limit))
    history_rows = [{
        "message_id": r[0],
        "filename": r[1],
        "type": r[2],
        "size_mb": r[3] or 0.0,
        "cloned_at": r[4],
        "subject": r[5],
        "chapter": r[6]
    } for r in c.fetchall()]

    return {
        "status": "success",
        "channel_title": vault_title,
        "dest_channel_id": active_vault_id,
        "cloned_count": cloned_cnt,
        "cloned_gb": cloned_gb,
        "s3_ready_count": s3_ready_cnt,
        "total_batch_count": total_batch_cnt,
        "pct_of_s3": min(100.0, pct_of_s3),
        "pct_of_batch": min(100.0, pct_of_batch),
        "is_running": vault_cloner.is_running,
        "current_file": vault_cloner.state.get("current_file", ""),
        "speed_info": vault_cloner.state.get("speed_info", ""),
        "history": history_rows
    }


@app.get("/api/autosync/status")
def get_autosync_status():
    worker = get_backup_worker()
    return {
        "paused": bool(worker.is_paused and vault_cloner.stop_requested),
        "backup_paused": bool(worker.is_paused),
        "mirror_stopped": bool(vault_cloner.stop_requested),
    }


@app.post("/api/autosync/pause")
def pause_all_autosync():
    worker = get_backup_worker()
    worker.pause()
    vault_cloner.stop_requested = True
    try:
        from web.vidyagram_routes import get_vidyagram_services
        _, _, _, vg_monitor = get_vidyagram_services()
        if vg_monitor:
            vg_monitor.pause()
    except Exception:
        pass
    return {"status": "paused", "paused": True, "message": "All background auto-sync, S3 backup, and Telegram mirror paused."}


@app.post("/api/autosync/resume")
def resume_all_autosync():
    worker = get_backup_worker()
    worker.resume()
    vault_cloner.stop_requested = False
    try:
        from web.vidyagram_routes import get_vidyagram_services
        _, _, _, vg_monitor = get_vidyagram_services()
        if vg_monitor:
            vg_monitor.resume()
    except Exception:
        pass
    return {"status": "resumed", "paused": False, "message": "All background auto-sync, S3 backup, and Telegram mirror resumed."}


@app.post("/api/vault/start_clone")
async def start_vault_clone(req: VaultCloneRequest):
    if vault_cloner.is_running:
        return {"status": "already_running", "message": "Backup is already running."}

    if not telegram_auth.is_authorized:
        is_auth, _ = telegram_auth.check_existing_session(settings.api_id, settings.api_hash)
        if not is_auth:
            raise HTTPException(status_code=401, detail="Telegram account not connected. Please login first.")

    def _run_clone(link: str):
        async def _async_task():
            client = telegram_auth.client
            if not client.is_connected():
                await client.connect()
            await vault_cloner.run_clone_loop(
                client=client,
                dest_channel_input=link,
                mode=req.mode or "all"
            )

        _async_bridge.run_coro(_async_task(), timeout=None)

    t = threading.Thread(target=_run_clone, args=(req.channel_link,), name="VaultCloneThread", daemon=True)
    t.start()
    return {"status": "started", "message": "Private vault cloud backup started via secure stream-upload"}


@app.post("/api/vault/stop_clone")
async def stop_vault_clone():
    vault_cloner.stop_requested = True
    return {"status": "stopping", "message": "Vault backup stop requested"}


def _precache_worker():
    """Gentle on-demand thumbnail worker (inactive to keep MTProto connection 100% dedicated to video streaming)."""
    pass

# -----------------------------------------------------------------------------
# Automated S3 Backup & Chapter Export Routes (Migration v3)
# -----------------------------------------------------------------------------
from core.backup_worker import BackupWorker
from core.chapter_exporter import ChapterExporter

backup_worker: Optional[BackupWorker] = None
chapter_exporter: Optional[ChapterExporter] = None


def get_backup_worker() -> BackupWorker:
    global backup_worker
    if backup_worker is None:
        db = get_db()
        backup_worker = BackupWorker(db, telegram_auth)
    return backup_worker


def get_chapter_exporter() -> ChapterExporter:
    global chapter_exporter
    if chapter_exporter is None:
        db = get_db()
        chapter_exporter = ChapterExporter(db)
    return chapter_exporter


class ChapterExportRequest(BaseModel):
    subject: str
    chapter: str


@app.get("/api/backup/summary")
async def get_backup_summary(channel_id: Optional[int] = None):
    """Returns high-level statistics for the Backup Vault dashboard isolated by batch/channel."""
    db = get_db()
    effective_chan = channel_id if channel_id is not None else active_channel_id
    summary = db.get_backup_vault_summary(effective_chan)
    worker = get_backup_worker()
    status = worker.get_status()
    return {
        "metrics": summary,
        "worker": status
    }


@app.get("/api/backup/chapters")
async def get_backup_chapters(channel_id: Optional[int] = None):
    """Returns list of all chapters with backup and export status isolated by batch/channel."""
    db = get_db()
    effective_chan = channel_id if channel_id is not None else active_channel_id
    chapters = db.get_all_chapter_backups(effective_chan)
    return chapters


@app.get("/api/backup/history")
async def get_backup_history(limit_days: int = 30, channel_id: Optional[int] = None):
    """Returns daily backup import timeline in Asia/Kolkata timezone isolated by batch/channel."""
    db = get_db()
    effective_chan = channel_id if channel_id is not None else active_channel_id
    return db.get_backup_history_daily(effective_chan, limit_days=limit_days)


@app.get("/api/scan/debug")
async def scan_debug():
    """Inspects top messages in the active channel and available dialogs."""
    client = telegram_auth.client
    if not client or not client.is_connected():
        return {"status": "error", "message": "Telegram not connected"}

    try:
        async def _debug():
            entity = await client.get_entity(active_channel_id)
            title = getattr(entity, 'title', str(entity))

            latest_msgs = []
            async for m in client.iter_messages(entity, limit=20):
                latest_msgs.append({
                    "id": m.id,
                    "date": str(m.date),
                    "has_media": bool(m.media),
                    "media_type": type(m.media).__name__ if m.media else None,
                    "text": (m.message or '')[:80]
                })

            min_id_msgs = []
            async for m in client.iter_messages(entity, min_id=3073):
                min_id_msgs.append(m.id)

            return {
                "active_channel": {"id": active_channel_id, "title": title},
                "count_limit_20": len(latest_msgs),
                "count_min_id_3073": len(min_id_msgs),
                "min_id_ids": min_id_msgs,
                "latest_messages": latest_msgs
            }

        return _async_bridge.run_coro(_debug(), timeout=30.0)
    except Exception as e:
        logger.error(f"Debug route error: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}


class RefreshScanRequest(BaseModel):
    channel_id: Optional[int] = None


@app.post("/api/scan/refresh")
async def trigger_channel_refresh(req: Optional[RefreshScanRequest] = None):
    """Scans the configured Telegram channel for any new messages and queues them for backup."""
    client = telegram_auth.client
    if not client or not client.is_connected():
        return {"status": "error", "message": "Telegram client not connected"}

    target_channel_id = req.channel_id if (req and req.channel_id) else active_channel_id
    db = get_db()
    from core.channel_scanner import ChannelScanner
    from core.organizer import ContentOrganizer
    from database.models import ChannelInfo

    try:
        async def _do_scan():
            scanner = ChannelScanner(client, db)
            entity = await client.get_entity(target_channel_id)
            title = getattr(entity, 'title', str(entity))

            ch_info = db.get_channel(target_channel_id)
            if not ch_info:
                ch_info = ChannelInfo(
                    channel_id=target_channel_id,
                    title=title,
                    username=getattr(entity, 'username', None)
                )

            # Rewind last_scanned_message_id if it got ahead of recorded videos in DB
            conn = db._get_connection()
            c = conn.cursor()
            c.execute("SELECT MAX(message_id) FROM videos WHERE channel_id = ?", (target_channel_id,))
            row = c.fetchone()
            max_vid_id = row[0] if (row and row[0]) else 0

            if ch_info.last_scanned_message_id > max_vid_id and max_vid_id > 0:
                logger.info(f"Rewinding channel last_scanned_message_id from {ch_info.last_scanned_message_id} to {max_vid_id}")
                c.execute("UPDATE channels SET last_scanned_message_id = ? WHERE channel_id = ?", (max_vid_id, target_channel_id))
                conn.commit()
                ch_info.last_scanned_message_id = max_vid_id

            raw_items = await scanner.scan_channel_async(entity, ch_info, incremental=True)
            scanned_raw_count = len(raw_items) if isinstance(raw_items, list) else 0

            classified_count = 0
            if raw_items:
                organizer = ContentOrganizer(db, settings.download_dir)
                classified_records = organizer.process_and_classify_scanned_items(raw_items, target_channel_id)
                classified_count = len(classified_records)

            added_jobs = db.populate_backup_jobs(target_channel_id)

            worker = get_backup_worker()
            worker.start()
            worker.resume()

            return {
                "status": "success",
                "channel_title": title,
                "channel_id": target_channel_id,
                "scanned_raw_count": scanned_raw_count,
                "classified_records_count": classified_count,
                "new_backup_jobs": added_jobs
            }

        result = _async_bridge.run_coro(_do_scan(), timeout=180.0)
        return result
    except Exception as e:
        logger.error(f"Channel refresh scan error: {e}", exc_info=True)
        return {"status": "error", "message": str(e)}


@app.get("/api/scan/recent_report")
async def get_recent_report(channel_id: Optional[int] = None, since_date: str = "2026-11-23"):
    """Returns a detailed list of all content items ingested since a given date or recent messages."""
    target_id = channel_id or active_channel_id
    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT v.message_id, v.message_date, v.subject, v.chapter, v.resolved_filename,
               CASE WHEN v.mime_type = 'application/pdf' THEN 'PDF' ELSE 'VIDEO' END as type,
               v.file_size,
               COALESCE(b.status, 'pending') as backup_status,
               COALESCE(b.s3_key, '') as s3_key,
               COALESCE(b.error_message, '') as error_msg
        FROM videos v
        LEFT JOIN backup_jobs b ON v.channel_id = b.channel_id AND v.message_id = b.message_id
        WHERE v.channel_id = ? AND (v.message_date >= ? OR v.message_id >= 3074)
        ORDER BY v.message_id DESC
    """, (target_id, since_date))
    rows = c.fetchall()

    items = []
    video_count = 0
    pdf_count = 0
    completed_count = 0

    for r in rows:
        item_type = r[5]
        if item_type == "VIDEO":
            video_count += 1
        else:
            pdf_count += 1
        if r[7] == "completed":
            completed_count += 1

        items.append({
            "message_id": r[0],
            "date": r[1],
            "subject": r[2],
            "chapter": r[3],
            "filename": r[4],
            "type": item_type,
            "size_mb": round(r[6] / (1024 * 1024), 2),
            "backup_status": r[7],
            "s3_key": r[8],
            "error": r[9]
        })

    return {
        "status": "success",
        "channel_id": target_id,
        "total_items": len(items),
        "video_count": video_count,
        "pdf_count": pdf_count,
        "completed_backup_count": completed_count,
        "items": items
    }


_sync_timeline_cache: Dict[Tuple[Optional[int], int], Tuple[Dict[str, Any], float]] = {}
_sync_timeline_lock = threading.Lock()
_SYNC_TIMELINE_TTL = 10.0

@app.get("/api/sync/timeline")
def get_sync_timeline(channel_id: Optional[int] = None, limit_days: int = 30):
    """Returns a comprehensive, genuine day-wise sync timeline of all Telegram content and its S3 backup status."""
    cache_key = (channel_id, limit_days)
    now_ts = time.monotonic()
    with _sync_timeline_lock:
        cached = _sync_timeline_cache.get(cache_key)
        if cached and (now_ts - cached[1]) < _SYNC_TIMELINE_TTL:
            return cached[0]

    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()

    params = []
    where_clauses = []
    if channel_id:
        where_clauses.append("v.channel_id = ?")
        params.append(channel_id)

    where_str = ("WHERE " + " AND ".join(where_clauses)) if where_clauses else ""

    # Overall counts
    c.execute(f"""
        SELECT 
            COUNT(*) as total_items,
            SUM(CASE WHEN v.mime_type = 'application/pdf' THEN 1 ELSE 0 END) as pdf_count,
            SUM(CASE WHEN v.mime_type != 'application/pdf' THEN 1 ELSE 0 END) as video_count,
            ROUND(SUM(v.file_size) / (1024.0 * 1024 * 1024), 2) as total_size_gb
        FROM videos v
        {where_str}
    """, params)
    totals_row = c.fetchone()
    total_items = totals_row[0] or 0
    pdf_count = totals_row[1] or 0
    video_count = totals_row[2] or 0
    total_size_gb = totals_row[3] or 0.0

    # S3 stats + real uploaded & pending GB
    c.execute(f"""
        SELECT 
            SUM(CASE WHEN b.status = 'completed' THEN 1 ELSE 0 END) as s3_completed,
            SUM(CASE WHEN b.status = 'downloading' THEN 1 ELSE 0 END) as s3_active,
            SUM(CASE WHEN b.status = 'pending' THEN 1 ELSE 0 END) as s3_pending,
            ROUND(COALESCE(SUM(CASE WHEN b.status = 'completed' THEN b.file_size ELSE 0 END), 0) / (1024.0 * 1024 * 1024), 2) as uploaded_gb,
            ROUND(COALESCE(SUM(CASE WHEN b.status IN ('pending', 'downloading') THEN b.file_size ELSE 0 END), 0) / (1024.0 * 1024 * 1024), 2) as pending_gb
        FROM backup_jobs b
        {"WHERE b.channel_id = ?" if channel_id else ""}
    """, [channel_id] if channel_id else [])
    s3_row = c.fetchone()
    s3_completed = s3_row[0] or 0
    s3_active = s3_row[1] or 0
    s3_pending = s3_row[2] or 0
    s3_uploaded_gb = s3_row[3] or 0.0
    s3_pending_gb = s3_row[4] or 0.0

    # Active transfer right now
    active_transfer = None
    c.execute(f"""
        SELECT v.message_id, v.resolved_filename, v.subject, v.chapter, b.bytes_processed, b.file_size, b.updated_at
        FROM backup_jobs b
        JOIN videos v ON b.channel_id = v.channel_id AND b.message_id = v.message_id
        WHERE b.status = 'downloading' {"AND b.channel_id = ?" if channel_id else ""}
        ORDER BY b.updated_at DESC LIMIT 1
    """, [channel_id] if channel_id else [])
    act_row = c.fetchone()
    if act_row:
        tot_b = act_row[5] or 1
        proc_b = act_row[4] or 0
        active_transfer = {
            "message_id": act_row[0],
            "filename": act_row[1],
            "subject": act_row[2] or "General",
            "chapter": act_row[3] or "General",
            "processed_mb": round(proc_b / (1024 * 1024), 1),
            "total_mb": round(tot_b / (1024 * 1024), 1),
            "percent": min(100, round((proc_b / tot_b) * 100, 1)) if tot_b > 0 else 0,
            "updated_at": act_row[6]
        }

    # Latest Telegram message timestamp in DB
    c.execute(f"SELECT MAX(message_date) FROM videos v {where_str}", params)
    last_tg_row = c.fetchone()
    last_telegram_post = last_tg_row[0] if last_tg_row else None

    # Fetch items ordered by Telegram message_date descending
    c.execute(f"""
        SELECT 
            v.message_id,
            v.channel_id,
            COALESCE(ch.title, 'Course Channel') as channel_title,
            v.message_date,
            v.subject,
            v.chapter,
            v.resolved_filename,
            v.original_filename,
            CASE WHEN v.mime_type = 'application/pdf' THEN 'pdf' ELSE 'video' END as type,
            ROUND(v.file_size / (1024.0 * 1024.0), 2) as file_size_mb,
            v.duration_seconds,
            COALESCE(b.status, 'pending') as s3_status,
            COALESCE(b.s3_key, '') as s3_key,
            COALESCE(b.completed_at, '') as completed_at,
            COALESCE(b.updated_at, '') as updated_at
        FROM videos v
        LEFT JOIN channels ch ON v.channel_id = ch.channel_id
        LEFT JOIN backup_jobs b ON v.channel_id = b.channel_id AND v.message_id = b.message_id
        {where_str}
        ORDER BY v.message_date DESC
    """, params)
    rows = c.fetchall()

    from collections import OrderedDict
    timeline_map = OrderedDict()
    s3_date_map = OrderedDict()
    ist_tz = datetime.timezone(datetime.timedelta(hours=5, minutes=30))

    def to_ist_date_key(iso_s: str) -> str:
        if not iso_s:
            return ""
        try:
            s = iso_s.strip()
            if not s.endswith("Z") and "+" not in s and not ("-" in s[10:]):
                s += "+00:00"
            dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
            return dt.astimezone(ist_tz).date().isoformat()
        except Exception:
            return iso_s[:10] if len(iso_s) >= 10 else ""

    completed_items_list = []
    for r in rows:
        msg_date_str = r[3] or ""
        date_key = to_ist_date_key(msg_date_str) or "Earlier"

        if date_key not in timeline_map:
            timeline_map[date_key] = []

        item_type = r[8]
        try:
            sec = int(float(r[10])) if r[10] else 0
        except Exception:
            sec = 0
        duration_fmt = ""
        if item_type == "video" and sec > 0:
            m, s = divmod(sec, 60)
            h, m = divmod(m, 60)
            duration_fmt = f"{h}:{m:02d}:{s:02d}" if h > 0 else f"{m}:{s:02d}"

        synced_raw = r[13] or r[14] or ""
        item_obj = {
            "message_id": r[0],
            "channel_id": r[1],
            "channel_title": r[2],
            "telegram_timestamp": r[3],
            "subject": r[4] or "General",
            "chapter": r[5] or "General",
            "filename": r[6] or r[7] or f"Item {r[0]}",
            "type": item_type,
            "size_mb": r[9] or 0.0,
            "duration": duration_fmt,
            "s3_status": r[11],
            "s3_key": r[12],
            "synced_at": synced_raw,
            "playable": True
        }
        timeline_map[date_key].append(item_obj)
        if r[11] == "completed" and synced_raw:
            completed_items_list.append(item_obj)

    # Group completed items by REAL S3 Synced Date (IST), newest synced first!
    completed_items_list.sort(key=lambda x: x["synced_at"], reverse=True)
    for item_obj in completed_items_list:
        s3_dkey = to_ist_date_key(item_obj["synced_at"]) or "Earlier"
        if s3_dkey not in s3_date_map:
            s3_date_map[s3_dkey] = []
        s3_date_map[s3_dkey].append(item_obj)

    ist_today = datetime.datetime.now(ist_tz).date()
    today_str = ist_today.isoformat()
    yesterday_str = (ist_today - datetime.timedelta(days=1)).isoformat()

    def build_groups(g_map):
        out_groups = []
        for d_key, items in g_map.items():
            if d_key == today_str:
                disp = f"Today, {datetime.datetime.strptime(d_key, '%Y-%m-%d').strftime('%d %B %Y')}"
            elif d_key == yesterday_str:
                disp = f"Yesterday, {datetime.datetime.strptime(d_key, '%Y-%m-%d').strftime('%d %B %Y')}"
            elif d_key != "Earlier":
                try:
                    disp = datetime.datetime.strptime(d_key, '%Y-%m-%d').strftime('%A, %d %B %Y')
                except Exception:
                    disp = d_key
            else:
                disp = "Earlier Materials"
            out_groups.append({
                "date": d_key,
                "display_date": disp,
                "items_count": len(items),
                "items": items
            })
        return out_groups

    timeline_groups = build_groups(timeline_map)
    s3_sync_groups = build_groups(s3_date_map)

    # Pending queue preview (top 25 in exact worker priority)
    c.execute(f"""
        SELECT v.message_id, v.channel_id, v.subject, v.chapter, v.resolved_filename,
               ROUND(b.file_size / (1024.0 * 1024.0), 1) as size_mb, b.status
        FROM backup_jobs b
        JOIN videos v ON b.channel_id = v.channel_id AND b.message_id = v.message_id
        WHERE b.status IN ('pending', 'downloading') {"AND b.channel_id = ?" if channel_id else ""}
        ORDER BY
            CASE WHEN b.status = 'downloading' THEN 0 ELSE 1 END,
            CASE WHEN v.last_watched_at IS NOT NULL THEN 0 ELSE 1 END,
            v.subject ASC, v.chapter ASC, v.sequence_index ASC, b.file_size ASC
        LIMIT 25
    """, [channel_id] if channel_id else [])
    pending_queue = [{
        "message_id": pr[0],
        "channel_id": pr[1],
        "subject": pr[2] or "General",
        "chapter": pr[3] or "General",
        "filename": pr[4],
        "size_mb": pr[5] or 0.0,
        "status": pr[6]
    } for pr in c.fetchall()]

    # Real ETA estimate (~2.2 GB/hr avg Telegram+S3 throughput on Lightsail)
    estimated_hours_left = round(s3_pending_gb / 2.2, 1) if s3_pending_gb > 0 else 0.0

    payload = {
        "status": "success",
        "total_items": total_items,
        "total_videos": video_count,
        "total_pdfs": pdf_count,
        "total_size_gb": total_size_gb,
        "s3_uploaded_gb": s3_uploaded_gb,
        "s3_pending_gb": s3_pending_gb,
        "s3_completed": s3_completed,
        "s3_active": s3_active,
        "s3_pending": s3_pending,
        "active_transfer": active_transfer,
        "estimated_hours_left": estimated_hours_left,
        "last_telegram_post": last_telegram_post,
        "s3_sync_timeline": s3_sync_groups[:limit_days],
        "pending_queue": pending_queue,
        "timeline": timeline_groups[:limit_days]
    }
    with _sync_timeline_lock:
        _sync_timeline_cache[cache_key] = (payload, time.monotonic())
    return payload


@app.post("/api/sync/trigger")
async def trigger_manual_sync(channel_id: Optional[int] = None):
    """Manual sync trigger: immediately scans specified channel (or all monitored channels) and resumes S3 worker."""
    results = []
    target_cids = [channel_id] if channel_id else AUTO_SYNC_CHANNELS
    for cid in target_cids:
        try:
            def _sync_cid(target_cid=cid):
                return _async_bridge.run_coro(run_channel_sync_for_id(target_cid), timeout=180.0)
            await asyncio.to_thread(_sync_cid)
            results.append({"channel_id": cid, "status": "synced"})
        except Exception as e:
            logger.warning(f"Manual sync error for {cid}: {e}")
            results.append({"channel_id": cid, "status": "error", "error": str(e)})

    # Resume backup worker and populate jobs
    try:
        db = get_db()
        for cid in target_cids:
            db.populate_backup_jobs(cid)
        worker = get_backup_worker()
        worker.start()
        worker.resume()
    except Exception as ex:
        logger.warning(f"Manual sync backup worker resume note: {ex}")

    return {"status": "success", "results": results}


@app.get("/api/batches/available")
async def get_available_batches(request: Request):
    """Returns strictly isolated course batches (Prahaar 4.0 and Selection 3.0) filtered by user's assigned batches."""
    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()
    user = getattr(request.state, "user", None)
    allowed_channels = get_user_allowed_channels(conn, user)

    def _batch_stats(cid: int):
        row = c.execute(
            """
            SELECT
                COUNT(message_id) as total_items,
                SUM(CASE WHEN mime_type = 'application/pdf' THEN 1 ELSE 0 END) as pdf_count,
                SUM(CASE WHEN mime_type != 'application/pdf' THEN 1 ELSE 0 END) as video_count
            FROM videos
            WHERE channel_id = ?
            """,
            (cid,),
        ).fetchone()
        return {
            "total_items": int(row[0] or 0) if row else 0,
            "pdf_count": int(row[1] or 0) if row else 0,
            "video_count": int(row[2] or 0) if row else 0,
        }

    # Check if custom teacher overrides exist in batch_teacher_config table
    sel3_teachers = {
        "Mathematics": {"name": "Gagan Pratap Sir", "avatar": "📐", "bg": "#0f766e"},
        "Reasoning": {"name": "Maths Mania", "avatar": "🧠", "bg": "#7c3aed"},
    }
    has_cfg = c.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='batch_teacher_config'"
    ).fetchone()
    if has_cfg:
        for trow in c.execute(
            "SELECT subject, teacher_name, avatar, bg FROM batch_teacher_config WHERE channel_id = ?",
            (SELECTION_3_CHANNEL_ID,),
        ).fetchall():
            sel3_teachers[trow[0]] = {
                "name": trow[1],
                "avatar": trow[2] or "🎓",
                "bg": trow[3] or "#0f766e",
            }

    p_stats = _batch_stats(PRAHAAR_4_CHANNEL_ID)
    s_stats = _batch_stats(SELECTION_3_CHANNEL_ID)

    all_batches = [
            {
                "channel_id": PRAHAAR_4_CHANNEL_ID,
                "key": "prahaar4",
                "title": "Prahaar 4.0",
                "icon": "⚡",
                "color": "#38bdf8",
                "configured": True,
                **p_stats,
                "teachers": {
                    "Mathematics": {"name": "Aditya Ranjan Sir", "avatar": "📐", "bg": "#1e3a8a"},
                    "English": {"name": "Neetu Singh Ma'am", "avatar": "📖", "bg": "#831843"},
                    "Reasoning": {"name": "Vikramjeet Sir", "avatar": "🧠", "bg": "#4c1d95"},
                    "General Studies": {"name": "Deepak Sir (GS)", "avatar": "🌍", "bg": "#065f46"},
                    "Science": {"name": "Pushpendra Sir", "avatar": "🔬", "bg": "#0284c7"},
                },
            },
            {
                "channel_id": SELECTION_3_CHANNEL_ID,
                "key": "selection3",
                "title": "Selection 3.0",
                "icon": "🏆",
                "color": "#10b981",
                "configured": SELECTION_3_CHANNEL_ID != -1009993000001 or s_stats["total_items"] > 0,
                **s_stats,
                "teachers": sel3_teachers,
            },
    ]
    if allowed_channels is not None:
        all_batches = [b for b in all_batches if b["channel_id"] in allowed_channels]

    return {
        "status": "success",
        "batches": all_batches,
    }


@app.get("/api/channels/list")
async def get_channels_list():
    """Returns all monitored batches/channels with exact counts of videos, PDFs, and S3 status."""
    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()
    c.execute("""
        SELECT 
            ch.channel_id,
            COALESCE(ch.title, 'Batch ' || ch.channel_id) as title,
            COUNT(v.message_id) as total_items,
            SUM(CASE WHEN v.mime_type = 'application/pdf' THEN 1 ELSE 0 END) as pdf_count,
            SUM(CASE WHEN v.mime_type != 'application/pdf' THEN 1 ELSE 0 END) as video_count,
            ROUND(SUM(v.file_size) / (1024.0 * 1024.0 * 1024.0), 2) as total_gb
        FROM channels ch
        LEFT JOIN videos v ON ch.channel_id = v.channel_id
        GROUP BY ch.channel_id, ch.title
        ORDER BY total_items DESC
    """)
    rows = c.fetchall()
    channels = []
    for r in rows:
        channels.append({
            "channel_id": r[0],
            "title": r[1],
            "total_items": r[2] or 0,
            "pdf_count": r[3] or 0,
            "video_count": r[4] or 0,
            "total_gb": r[5] or 0.0
        })
    return {"status": "success", "channels": channels}


@app.post("/api/study_pass/create")
async def create_study_pass(req: CreatePassRequest):
    """Creates a time-limited or single-lecture guest study pass token."""
    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()
    c.execute("""
        CREATE TABLE IF NOT EXISTS study_passes (
            token TEXT PRIMARY KEY,
            label TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            expires_at TIMESTAMP,
            duration_hours INTEGER,
            is_revoked INTEGER DEFAULT 0,
            target_message_id INTEGER DEFAULT NULL,
            target_title TEXT DEFAULT NULL
        )
    """)
    try:
        c.execute("ALTER TABLE study_passes ADD COLUMN target_message_id INTEGER DEFAULT NULL")
    except Exception:
        pass
    try:
        c.execute("ALTER TABLE study_passes ADD COLUMN target_title TEXT DEFAULT NULL")
    except Exception:
        pass

    token = f"pass_{secrets.token_hex(16)}"
    now = datetime.datetime.now()
    if req.duration_hours > 0:
        expires_at = now + datetime.timedelta(hours=req.duration_hours)
        expires_iso = expires_at.isoformat()
        expires_formatted = expires_at.strftime("%d %B %Y, %I:%M %p")
    else:
        # 0 means Ultimate / Unlimited (Lifetime)
        expires_iso = None
        expires_formatted = "♾️ Lifetime / Unlimited (No Expiry)"

    c.execute("""
        INSERT INTO study_passes (token, label, created_at, expires_at, duration_hours, is_revoked, target_message_id, target_title)
        VALUES (?, ?, ?, ?, ?, 0, ?, ?)
    """, (token, req.label, now.isoformat(), expires_iso, req.duration_hours, req.target_message_id, req.target_title))
    conn.commit()

    pass_url = f"/?pass={token}"
    if req.target_message_id:
        pass_url += f"&v={req.target_message_id}"

    return {
        "status": "success",
        "token": token,
        "label": req.label,
        "expires_at": expires_iso,
        "expires_at_formatted": expires_formatted,
        "duration_hours": req.duration_hours,
        "target_message_id": req.target_message_id,
        "target_title": req.target_title,
        "pass_url": pass_url
    }


@app.get("/api/study_pass/list")
async def list_study_passes():
    """Lists all generated guest passes with target lecture info."""
    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()
    try:
        c.execute("ALTER TABLE study_passes ADD COLUMN target_message_id INTEGER DEFAULT NULL")
    except Exception:
        pass
    try:
        c.execute("ALTER TABLE study_passes ADD COLUMN target_title TEXT DEFAULT NULL")
    except Exception:
        pass

    c.execute("""
        SELECT token, label, created_at, expires_at, duration_hours, is_revoked, target_message_id, target_title 
        FROM study_passes 
        ORDER BY created_at DESC
    """)
    rows = c.fetchall()
    now_iso = datetime.datetime.now().isoformat()
    passes = []
    for r in rows:
        exp = r[3]
        is_expired = (exp < now_iso) if exp else False
        is_active = (r[5] == 0) and not is_expired
        pass_url = f"/?pass={r[0]}"
        if r[6]:
            pass_url += f"&v={r[6]}"
        passes.append({
            "token": r[0],
            "label": r[1],
            "created_at": r[2],
            "expires_at": exp,
            "expires_at_formatted": (datetime.datetime.fromisoformat(exp).strftime("%d %b %Y, %I:%M %p") if exp else "♾️ Lifetime / Unlimited"),
            "duration_hours": r[4],
            "is_revoked": bool(r[5]),
            "is_expired": is_expired,
            "is_active": is_active,
            "target_message_id": r[6],
            "target_title": r[7],
            "pass_url": pass_url
        })
    return {"status": "success", "passes": passes}


@app.post("/api/study_pass/revoke/{token}")
async def revoke_study_pass(token: str):
    """Revokes a guest pass token immediately."""
    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()
    c.execute("UPDATE study_passes SET is_revoked = 1 WHERE token = ?", (token,))
    conn.commit()
    return {"status": "success", "message": "Study pass revoked"}


@app.get("/api/study_pass/verify/{token}")
async def verify_study_pass(token: str):
    """Verifies whether a token is valid, active, and not revoked."""
    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()
    try:
        c.execute("ALTER TABLE study_passes ADD COLUMN target_message_id INTEGER DEFAULT NULL")
    except Exception:
        pass
    try:
        c.execute("ALTER TABLE study_passes ADD COLUMN target_title TEXT DEFAULT NULL")
    except Exception:
        pass

    c.execute("""
        SELECT token, label, expires_at, is_revoked, target_message_id, target_title 
        FROM study_passes 
        WHERE token = ?
    """, (token,))
    row = c.fetchone()
    if not row:
        return {"valid": False, "reason": "Invalid pass token"}
    if row[3] == 1:
        return {"valid": False, "reason": "This study pass was revoked by administrator"}
    if row[2]:
        now_iso = datetime.datetime.now().isoformat()
        if row[2] < now_iso:
            return {"valid": False, "reason": "This study pass has expired"}
    return {
        "valid": True,
        "label": row[1],
        "expires_at": row[2],
        "target_message_id": row[4],
        "target_title": row[5]
    }


@app.get("/api/analytics/summary")
async def get_analytics_summary(request: Request, channel_id: Optional[int] = None):
    """Returns per-user subject-wise syllabus progress, study watch time, streak, and exam countdown."""
    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()
    user = getattr(request.state, "user", None)
    uid = user["id"] if user else None

    # 1. Fetch user goal & target exam (per-user via user_goals_v2 when logged in)
    if uid is not None:
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_goals_v2 (
                user_id INTEGER NOT NULL,
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                PRIMARY KEY(user_id, key)
            )
        """)
        c.execute("SELECT key, value FROM user_goals_v2 WHERE user_id = ?", (uid,))
        pref_map = dict(c.fetchall())
    else:
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_goals (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        c.execute("SELECT key, value FROM user_goals")
        pref_map = dict(c.fetchall())

    daily_goal_type = pref_map.get("goal_type", "minutes")
    try:
        daily_goal_val = int(pref_map.get("goal_target", "120"))
    except Exception:
        daily_goal_val = 120
    target_exam_name = pref_map.get("exam_name", "SSC CGL Tier-1")
    target_exam_date = pref_map.get("exam_date", "2027-07-15")

    # 2. Subject Syllabus Breakdown (isolated per user + batch)
    allowed_channels = get_user_allowed_channels(conn, user)
    if channel_id is not None:
        if allowed_channels is not None and channel_id not in allowed_channels:
            raise HTTPException(status_code=403, detail="Access to this batch is not assigned to your account.")
        where_chan = "WHERE v.channel_id = ?"
        params_chan = [channel_id]
    elif allowed_channels is not None:
        placeholders = ",".join("?" for _ in allowed_channels)
        where_chan = f"WHERE v.channel_id IN ({placeholders})"
        params_chan = list(allowed_channels)
    else:
        where_chan = ""
        params_chan = []

    if uid is not None:
        c.execute(f"""
            SELECT 
                v.subject,
                COUNT(*) as total_items,
                SUM(CASE WHEN uwp.watch_status = 'completed' THEN 1 ELSE 0 END) as watched_items,
                SUM(CASE WHEN v.mime_type = 'application/pdf' THEN 1 ELSE 0 END) as pdfs,
                SUM(CASE WHEN v.mime_type != 'application/pdf' THEN 1 ELSE 0 END) as videos,
                SUM(CASE WHEN uwp.watch_status = 'completed' AND v.mime_type != 'application/pdf' THEN 1 ELSE 0 END) as watched_videos
            FROM videos v
            LEFT JOIN user_watch_progress uwp
              ON uwp.user_id = ? AND uwp.channel_id = v.channel_id AND uwp.message_id = v.message_id
            {where_chan}
            GROUP BY v.subject
            ORDER BY total_items DESC
        """, [uid] + params_chan)
    else:
        c.execute(f"""
            SELECT 
                v.subject,
                COUNT(*) as total_items,
                SUM(CASE WHEN v.watch_status = 'watched' THEN 1 ELSE 0 END) as watched_items,
                SUM(CASE WHEN v.mime_type = 'application/pdf' THEN 1 ELSE 0 END) as pdfs,
                SUM(CASE WHEN v.mime_type != 'application/pdf' THEN 1 ELSE 0 END) as videos,
                SUM(CASE WHEN v.watch_status = 'watched' AND v.mime_type != 'application/pdf' THEN 1 ELSE 0 END) as watched_videos
            FROM videos v
            {where_chan}
            GROUP BY v.subject
            ORDER BY total_items DESC
        """, params_chan)
    subj_rows = c.fetchall()

    subjects_progress = []
    total_course_videos = 0
    total_watched_videos = 0

    for r in subj_rows:
        subj = r[0] or "General"
        tot = r[1]
        wat = r[2] or 0
        vids = r[4] or 0
        wat_vids = r[5] or 0
        total_course_videos += vids
        total_watched_videos += wat_vids
        pct = round((wat / tot * 100), 1) if tot > 0 else 0.0
        subjects_progress.append({
            "subject": subj,
            "total_items": tot,
            "watched_items": wat,
            "video_count": vids,
            "watched_videos": wat_vids,
            "pdf_count": r[3] or 0,
            "completion_percentage": pct
        })

    overall_percentage = round((total_watched_videos / total_course_videos * 100), 1) if total_course_videos > 0 else 0.0

    # 3. Real Study Time Today (Per-user when logged in)
    today_date = datetime.date.today().isoformat()
    if uid is not None:
        c.execute("""
            SELECT COALESCE(SUM(total_watch_secs), 0)
            FROM user_watch_progress
            WHERE user_id = ? AND DATE(last_watched_at) = ?
        """, (uid, today_date))
        today_secs = c.fetchone()[0] or 0
        c.execute("""
            SELECT COUNT(DISTINCT message_id || ':' || channel_id)
            FROM user_watch_progress
            WHERE user_id = ? AND DATE(last_watched_at) = ? AND watch_status = 'completed'
        """, (uid, today_date))
        today_completed_lectures = c.fetchone()[0] or 0
    else:
        c.execute("""
            SELECT COALESCE(SUM(watch_progress_secs), 0)
            FROM videos
            WHERE DATE(last_watched_at) = ?
        """, (today_date,))
        today_secs = c.fetchone()[0] or 0
        c.execute("""
            SELECT COUNT(DISTINCT message_id)
            FROM videos
            WHERE DATE(last_watched_at) = ? AND watch_status = 'watched'
        """, (today_date,))
        today_completed_lectures = c.fetchone()[0] or 0
    today_minutes = round(today_secs / 60)

    # Weekly breakdown (last 7 days)
    weekly_history = []
    for i in range(6, -1, -1):
        day_d = (datetime.date.today() - datetime.timedelta(days=i)).isoformat()
        day_name = (datetime.date.today() - datetime.timedelta(days=i)).strftime("%a")
        if uid is not None:
            c.execute("SELECT COALESCE(SUM(total_watch_secs), 0) FROM user_watch_progress WHERE user_id = ? AND DATE(last_watched_at) = ?", (uid, day_d))
        else:
            c.execute("SELECT COALESCE(SUM(watch_progress_secs), 0) FROM videos WHERE DATE(last_watched_at) = ?", (day_d,))
        sec = c.fetchone()[0] or 0
        weekly_history.append({
            "date": day_d,
            "day": day_name,
            "minutes": round(sec / 60)
        })

    # 4. Exam Countdown & Pacing Calculation
    try:
        exam_dt = datetime.datetime.strptime(target_exam_date, "%Y-%m-%d").date()
    except Exception:
        exam_dt = datetime.date.today() + datetime.timedelta(days=90)
        target_exam_date = exam_dt.isoformat()

    days_left = max(1, (exam_dt - datetime.date.today()).days)
    unwatched_lectures = max(0, total_course_videos - total_watched_videos)
    # Target to finish 10 days before exam for final revision
    target_prep_days = max(1, days_left - 10)
    required_daily_pace = round(unwatched_lectures / target_prep_days, 1)

    # Goal Progress
    if daily_goal_type == "minutes":
        goal_current = today_minutes
        goal_target = daily_goal_val
    else:
        goal_current = today_completed_lectures
        goal_target = daily_goal_val

    goal_percentage = min(100, round((goal_current / goal_target * 100))) if goal_target > 0 else 0
    goal_achieved = goal_current >= goal_target

    # 5. Chapter Backlog Breakdown per Subject
    if uid is not None:
        c.execute(f"""
            SELECT
                v.subject,
                v.chapter,
                SUM(CASE WHEN v.mime_type != 'application/pdf' THEN 1 ELSE 0 END) as total_videos,
                SUM(CASE WHEN uwp.watch_status = 'completed' AND v.mime_type != 'application/pdf' THEN 1 ELSE 0 END) as watched_videos,
                SUM(CASE WHEN v.mime_type = 'application/pdf' THEN 1 ELSE 0 END) as pdf_count
            FROM videos v
            LEFT JOIN user_watch_progress uwp
              ON uwp.user_id = ? AND uwp.channel_id = v.channel_id AND uwp.message_id = v.message_id
            {where_chan}
            GROUP BY v.subject, v.chapter
            ORDER BY total_videos DESC
        """, [uid] + params_chan)
    else:
        c.execute(f"""
            SELECT
                v.subject,
                v.chapter,
                SUM(CASE WHEN v.mime_type != 'application/pdf' THEN 1 ELSE 0 END) as total_videos,
                SUM(CASE WHEN v.watch_status = 'watched' AND v.mime_type != 'application/pdf' THEN 1 ELSE 0 END) as watched_videos,
                SUM(CASE WHEN v.mime_type = 'application/pdf' THEN 1 ELSE 0 END) as pdf_count
            FROM videos v
            {where_chan}
            GROUP BY v.subject, v.chapter
            ORDER BY total_videos DESC
        """, params_chan)
    chapter_backlog: Dict[str, List[Dict[str, Any]]] = {}
    for cr in c.fetchall():
        s_name = cr[0] or "General"
        ch_name = cr[1] or "General"
        t_vids = cr[2] or 0
        w_vids = cr[3] or 0
        rem_vids = max(0, t_vids - w_vids)
        p_cnt = cr[4] or 0
        chapter_backlog.setdefault(s_name, []).append({
            "chapter": ch_name,
            "total_videos": t_vids,
            "watched_videos": w_vids,
            "remaining_videos": rem_vids,
            "pdf_count": p_cnt
        })
    for s_name in chapter_backlog:
        chapter_backlog[s_name].sort(key=lambda x: (-x["remaining_videos"], x["chapter"]))

    # 6. 30-Day Study Consistency Heatmap & Per-User Streak
    if uid is not None:
        c.execute("""
            SELECT
                DATE(last_watched_at) as dt,
                COALESCE(SUM(total_watch_secs), 0) as secs,
                SUM(CASE WHEN watch_status = 'completed' THEN 1 ELSE 0 END) as watched_cnt,
                SUM(CASE WHEN watch_progress_secs > 0 OR total_watch_secs > 0 THEN 1 ELSE 0 END) as active_cnt
            FROM user_watch_progress
            WHERE user_id = ?
              AND last_watched_at IS NOT NULL AND last_watched_at != ''
              AND DATE(last_watched_at) >= DATE('now', '-29 days')
            GROUP BY DATE(last_watched_at)
        """, (uid,))
    else:
        c.execute("""
            SELECT
                DATE(last_watched_at) as dt,
                COALESCE(SUM(watch_progress_secs), 0) as secs,
                SUM(CASE WHEN watch_status = 'watched' THEN 1 ELSE 0 END) as watched_cnt,
                SUM(CASE WHEN watch_progress_secs > 0 THEN 1 ELSE 0 END) as active_cnt
            FROM videos
            WHERE last_watched_at IS NOT NULL
              AND DATE(last_watched_at) >= DATE('now', '-29 days')
            GROUP BY DATE(last_watched_at)
        """)
    heatmap_map = {row[0]: {"minutes": round((row[1] or 0) / 60), "lectures": row[2] or 0, "active": row[3] or 0} for row in c.fetchall() if row[0]}
    heatmap_30d = []
    for i in range(29, -1, -1):
        d_str = (datetime.date.today() - datetime.timedelta(days=i)).isoformat()
        info = heatmap_map.get(d_str, {"minutes": 0, "lectures": 0, "active": 0})
        heatmap_30d.append({
            "date": d_str,
            "minutes": info["minutes"],
            "lectures": info["lectures"]
        })

    # Compute consecutive active study streak ending today (or yesterday)
    streak_days = 0
    for offset in range(30):
        d_chk = (datetime.date.today() - datetime.timedelta(days=offset)).isoformat()
        day_info = heatmap_map.get(d_chk)
        if day_info and (day_info["minutes"] > 0 or day_info["lectures"] > 0 or day_info["active"] > 0):
            streak_days += 1
        elif offset == 0:
            # Today not studied yet -> check if yesterday started an active streak
            continue
        else:
            break

    # 7. Quiz & DPP Score Tracker Summary
    quiz_summary = {
        "total_attempts": 0,
        "avg_percentage": 0.0,
        "best_subject": "N/A",
        "weakest_chapter": "N/A",
        "recent_scores": []
    }
    try:
        q_where = "WHERE channel_id = ? AND attempt_count > 0" if channel_id else "WHERE attempt_count > 0"
        c.execute(f"""
            SELECT title, subject, chapter, score_obtained, max_score, last_attempted_at
            FROM quiz_reports
            {q_where}
            ORDER BY last_attempted_at DESC
            LIMIT 20
        """, params_chan)
        q_rows = c.fetchall()
        if q_rows:
            pcts = []
            subj_scores: Dict[str, List[float]] = {}
            chap_scores: Dict[str, List[float]] = {}
            recent_list = []
            for qr in q_rows:
                max_s = qr[4] or 20.0
                pct_val = round(((qr[3] or 0.0) / max_s) * 100.0, 1) if max_s > 0 else 0.0
                pcts.append(pct_val)
                subj_scores.setdefault(qr[1] or "General", []).append(pct_val)
                chap_scores.setdefault(qr[2] or "General", []).append(pct_val)
                if len(recent_list) < 5:
                    recent_list.append({
                        "title": qr[0],
                        "subject": qr[1] or "General",
                        "chapter": qr[2] or "General",
                        "score": qr[3] or 0.0,
                        "max_score": max_s,
                        "percentage": pct_val
                    })
            best_subj = max(subj_scores.items(), key=lambda kv: sum(kv[1]) / len(kv[1]))[0]
            weak_chap = min(chap_scores.items(), key=lambda kv: sum(kv[1]) / len(kv[1]))[0]
            quiz_summary = {
                "total_attempts": len(q_rows),
                "avg_percentage": round(sum(pcts) / len(pcts), 1),
                "best_subject": best_subj,
                "weakest_chapter": weak_chap,
                "recent_scores": recent_list
            }
    except Exception as qex:
        logger.debug(f"Quiz summary note: {qex}")

    # 8. Backlog & Pace Status Gauge
    delta_lectures = round(today_completed_lectures - required_daily_pace, 1)
    if unwatched_lectures == 0 and total_course_videos > 0:
        pace_label = "🎉 Syllabus 100% Complete! Revision mode active."
        pace_tone = "ahead"
    elif delta_lectures >= 0:
        pace_label = f"🚀 Aap aaj ke daily pace ({required_daily_pace}/day) se {delta_lectures} lectures aage hain!"
        pace_tone = "ahead"
    else:
        needed = round(abs(delta_lectures), 1)
        pace_label = f"⏳ Aaj ke target me {needed} lectures baaki hain ({today_completed_lectures}/{required_daily_pace} done)"
        pace_tone = "behind"

    return {
        "status": "success",
        "exam_countdown": {
            "exam_name": target_exam_name,
            "exam_date": target_exam_date,
            "days_left": days_left,
            "total_lectures": total_course_videos,
            "watched_lectures": total_watched_videos,
            "unwatched_lectures": unwatched_lectures,
            "required_daily_pace": required_daily_pace,
            "target_prep_days": target_prep_days,
            "overall_completion_percentage": overall_percentage
        },
        "daily_goal": {
            "type": daily_goal_type,
            "target": goal_target,
            "current": goal_current,
            "percentage": goal_percentage,
            "achieved": goal_achieved,
            "today_minutes": today_minutes,
            "today_lectures": today_completed_lectures
        },
        "subjects": subjects_progress,
        "chapter_backlog": chapter_backlog,
        "heatmap_30d": heatmap_30d,
        "quiz_summary": quiz_summary,
        "pace_status": {
            "today_lectures": today_completed_lectures,
            "required_daily_pace": required_daily_pace,
            "delta_lectures": delta_lectures,
            "tone": pace_tone,
            "label": pace_label
        },
        "streak_days": streak_days,
        "weekly_activity": weekly_history
    }


@app.post("/api/analytics/goal")
async def save_daily_goal(req: GoalUpdateRequest, request: Request):
    """Saves per-user daily study goal."""
    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()
    user = getattr(request.state, "user", None)
    if user:
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_goals_v2 (
                user_id INTEGER NOT NULL,
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                PRIMARY KEY(user_id, key)
            )
        """)
        c.execute("INSERT OR REPLACE INTO user_goals_v2 (user_id, key, value) VALUES (?, 'goal_type', ?)", (user["id"], req.goal_type))
        c.execute("INSERT OR REPLACE INTO user_goals_v2 (user_id, key, value) VALUES (?, 'goal_target', ?)", (user["id"], str(req.target_value)))
    else:
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_goals (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        c.execute("INSERT OR REPLACE INTO user_goals (key, value) VALUES ('goal_type', ?)", (req.goal_type,))
        c.execute("INSERT OR REPLACE INTO user_goals (key, value) VALUES ('goal_target', ?)", (str(req.target_value),))
    conn.commit()
    return {"status": "success", "message": "Goal updated"}


@app.post("/api/analytics/target_exam")
async def save_target_exam(req: ExamTargetRequest, request: Request):
    """Saves per-user custom target exam details."""
    db = get_db()
    conn = db._get_connection()
    c = conn.cursor()
    user = getattr(request.state, "user", None)
    if user:
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_goals_v2 (
                user_id INTEGER NOT NULL,
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                PRIMARY KEY(user_id, key)
            )
        """)
        c.execute("INSERT OR REPLACE INTO user_goals_v2 (user_id, key, value) VALUES (?, 'exam_name', ?)", (user["id"], req.exam_name))
        c.execute("INSERT OR REPLACE INTO user_goals_v2 (user_id, key, value) VALUES (?, 'exam_date', ?)", (user["id"], req.exam_date))
    else:
        c.execute("""
            CREATE TABLE IF NOT EXISTS user_goals (
                key TEXT PRIMARY KEY,
                value TEXT
            )
        """)
        c.execute("INSERT OR REPLACE INTO user_goals (key, value) VALUES ('exam_name', ?)", (req.exam_name,))
        c.execute("INSERT OR REPLACE INTO user_goals (key, value) VALUES ('exam_date', ?)", (req.exam_date,))
    conn.commit()
    return {"status": "success", "message": "Target exam updated"}


@app.post("/api/backup/start")
async def start_backup_queue():
    """Starts or resumes the autonomous background backup worker."""
    db = get_db()
    db.populate_backup_jobs(active_channel_id)
    worker = get_backup_worker()
    worker.start()
    worker.resume()
    return {"status": "started", "message": "Automated S3 background backup worker is running"}


@app.post("/api/backup/pause")
async def pause_backup_queue():
    """Pauses the backup worker."""
    worker = get_backup_worker()
    worker.pause()
    return {"status": "paused", "message": "Backup worker paused"}


@app.post("/api/backup/retry_failed")
async def retry_failed_backup_jobs():
    """Resets failed jobs back to pending for retry."""
    db = get_db()
    conn = db._get_connection()
    cur = conn.cursor()
    cur.execute("""
        UPDATE backup_jobs
        SET status = 'pending', attempt_count = 0, error_message = NULL, next_retry_at = NULL
        WHERE channel_id = ? AND status = 'failed';
    """, (active_channel_id,))
    conn.commit()
    retried = cur.rowcount
    worker = get_backup_worker()
    worker.start()
    worker.resume()
    return {"status": "retried", "count": retried}


@app.post("/api/backup/export/generate")
async def generate_chapter_export(req: ChapterExportRequest):
    """Generates a secure chapter ZIP export and returns download link."""
    exporter = get_chapter_exporter()
    try:
        res = exporter.generate_chapter_export(active_channel_id, req.subject, req.chapter)
        download_url = f"/api/backup/export/{res['token']}"
        return {
            "status": "success",
            "token": res["token"],
            "download_url": download_url,
            "filename": res["filename"],
            "size_bytes": res["zip_size"],
            "expires_at_ist": res["expires_at_ist"],
            "total_files": res["total_files"]
        }
    except Exception as e:
        logger.error(f"Error generating chapter export: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@app.get("/api/backup/export/{token}")
async def download_chapter_export(token: str):
    """Serves the generated chapter ZIP backup file directly for browser download."""
    exporter = get_chapter_exporter()
    zip_path = exporter.get_export_by_token(token)
    if not zip_path or not zip_path.exists():
        raise HTTPException(status_code=404, detail="Chapter export link has expired or is invalid.")

    return FileResponse(
        path=str(zip_path),
        media_type="application/zip",
        filename=zip_path.name,
        headers={
            "Content-Disposition": f'attachment; filename="{zip_path.name}"',
            "Cache-Control": "no-cache"
        }
    )






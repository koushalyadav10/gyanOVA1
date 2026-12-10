"""
Owner-only Vidyagram Backup Pipeline API Routes + HMAC-Verified Official Webhook.
"""

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel

from core.auth_security import require_owner_or_admin
from core.vidyagram_adapter import VidyagramSourceAdapter
from core.vidyagram_monitor import VidyagramMonitorService
from core.vidyagram_worker import VidyagramBackupWorker
from database.db_manager import DatabaseManager
from database.migrations_v5_vidyagram import DEFAULT_VIDYAGRAM_COURSE_ID
from utils.logger import setup_logger

logger = setup_logger("vidyagram_routes")

router = APIRouter(tags=["Vidyagram Backup Pipeline"])

_ADMIN_UPLOAD_DIR = Path("cache/vidyagram_uploads")
_ADMIN_UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

_db_instance: Optional[DatabaseManager] = None
_adapter_instance: Optional[VidyagramSourceAdapter] = None
_worker_instance: Optional[VidyagramBackupWorker] = None
_monitor_instance: Optional[VidyagramMonitorService] = None


def init_vidyagram_pipeline(db_manager: DatabaseManager) -> VidyagramMonitorService:
    global _db_instance, _adapter_instance, _worker_instance, _monitor_instance
    if _monitor_instance is None:
        _db_instance = db_manager
        _adapter_instance = VidyagramSourceAdapter(db_manager)
        _worker_instance = VidyagramBackupWorker(db_manager)
        _monitor_instance = VidyagramMonitorService(
            db_manager, adapter=_adapter_instance, worker=_worker_instance
        )
    return _monitor_instance


def get_vidyagram_services():
    if _monitor_instance is None:
        db = DatabaseManager()
        init_vidyagram_pipeline(db)
    return _db_instance, _adapter_instance, _worker_instance, _monitor_instance


def _require_owner_dep(request: Request) -> Dict[str, Any]:
    db, _, _, _ = get_vidyagram_services()
    return require_owner_or_admin(request, db._get_connection())


class VidyagramConfigModel(BaseModel):
    course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID
    api_base_url: Optional[str] = None
    api_token: Optional[str] = None
    webhook_secret: Optional[str] = None
    vidyagram_user_id: Optional[str] = None
    sync_interval_seconds: int = 900
    is_enabled: bool = True


class VidyagramManualSyncModel(BaseModel):
    course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID
    manifest: Optional[Dict[str, Any]] = None


class VidyagramMediaUrlModel(BaseModel):
    course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID
    lecture_id: str
    lecture_title: str
    subject: str = "General"
    chapter: str = "General"
    video_duration: int = 0
    media_url: str
    mime_type: str = "video/mp4"


@router.get("/api/owner/vidyagram/status")
def vidyagram_status(
    course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID,
    user: Dict[str, Any] = Depends(_require_owner_dep),
):
    _, _, _, monitor = get_vidyagram_services()
    return monitor.get_status(course_id=course_id)


@router.get("/api/owner/vidyagram/lectures")
def vidyagram_lectures(
    course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID,
    status: Optional[str] = None,
    subject: Optional[str] = None,
    search: Optional[str] = None,
    user: Dict[str, Any] = Depends(_require_owner_dep),
):
    db, _, _, _ = get_vidyagram_services()
    conn = db._get_connection()
    sql = """
        SELECT id, course_id, subject, chapter, lecture_id, lecture_title,
               sequence_index, video_duration, thumbnail_ref, s3_key, file_size,
               content_hash, import_status, attempt_count, error_info,
               prahaar_message_id, backup_timestamp, sync_timestamp, is_deleted
        FROM vidyagram_lectures
        WHERE course_id = ?
    """
    params: list[Any] = [course_id]
    if status:
        sql += " AND import_status = ?"
        params.append(status)
    if subject:
        sql += " AND subject = ?"
        params.append(subject)
    if search:
        sql += " AND (lecture_title LIKE ? OR chapter LIKE ? OR lecture_id LIKE ?)"
        like = f"%{search}%"
        params.extend([like, like, like])
    sql += " ORDER BY is_deleted ASC, subject ASC, chapter ASC, sequence_index ASC, id ASC"
    rows = conn.execute(sql, params).fetchall()
    return {
        "lectures": [
            {
                "id": r[0],
                "course_id": r[1],
                "subject": r[2],
                "chapter": r[3],
                "lecture_id": r[4],
                "lecture_title": r[5],
                "sequence_index": r[6],
                "video_duration": r[7],
                "thumbnail_ref": r[8],
                "s3_key": r[9],
                "file_size": r[10],
                "content_hash": r[11],
                "import_status": r[12],
                "attempt_count": r[13],
                "error_info": r[14],
                "prahaar_message_id": r[15],
                "backup_timestamp": r[16],
                "sync_timestamp": r[17],
                "is_deleted": bool(r[18]),
            }
            for r in rows
        ]
    }


@router.post("/api/owner/vidyagram/sync")
def vidyagram_manual_sync(
    body: Optional[VidyagramManualSyncModel] = None,
    user: Dict[str, Any] = Depends(_require_owner_dep),
):
    _, _, _, monitor = get_vidyagram_services()
    cid = body.course_id if body else DEFAULT_VIDYAGRAM_COURSE_ID
    manifest = body.manifest if body else None
    return monitor.run_sync_once(course_id=cid, trigger_type="manual", manifest_payload=manifest)


@router.post("/api/owner/vidyagram/config")
def vidyagram_update_config(
    body: VidyagramConfigModel,
    user: Dict[str, Any] = Depends(_require_owner_dep),
):
    db, _, _, _ = get_vidyagram_services()
    conn = db._get_connection()
    now = datetime.now(timezone.utc).isoformat()
    interval = max(10, int(body.sync_interval_seconds))
    conn.execute(
        """
        UPDATE vidyagram_sources
        SET api_base_url = COALESCE(?, api_base_url),
            api_token_enc = COALESCE(?, api_token_enc),
            webhook_secret = COALESCE(?, webhook_secret),
            vidyagram_user_id = COALESCE(?, vidyagram_user_id),
            sync_interval_seconds = ?,
            is_enabled = ?,
            updated_at = ?
        WHERE course_id = ?
        """,
        (
            body.api_base_url,
            body.api_token,
            body.webhook_secret,
            body.vidyagram_user_id,
            interval,
            1 if body.is_enabled else 0,
            now,
            body.course_id,
        ),
    )
    conn.commit()
    return {"ok": True, "course_id": body.course_id, "sync_interval_seconds": interval}


@router.post("/api/owner/vidyagram/test-connection")
def vidyagram_test_connection(
    course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID,
    user: Dict[str, Any] = Depends(_require_owner_dep),
):
    db, adapter, _, _ = get_vidyagram_services()
    row = db._get_connection().execute(
        "SELECT api_base_url, api_token_enc, vidyagram_user_id FROM vidyagram_sources WHERE course_id = ? LIMIT 1",
        (course_id,),
    ).fetchone()
    if not row:
        raise HTTPException(status_code=404, detail="Vidyagram source not found")
    return adapter.test_vidyagram_connection(
        course_id=course_id,
        api_base_url=row[0],
        api_token=row[1],
        user_id=row[2],
    )


@router.post("/api/owner/vidyagram/discover")
def vidyagram_discover_course(
    course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID,
    user: Dict[str, Any] = Depends(_require_owner_dep),
):
    _, _, _, monitor = get_vidyagram_services()
    return monitor.run_sync_once(course_id=course_id, trigger_type="manual")


@router.get("/api/owner/vidyagram/report")
def vidyagram_export_report(
    course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID,
    user: Dict[str, Any] = Depends(_require_owner_dep),
):
    db, _, _, monitor = get_vidyagram_services()
    status = monitor.get_status(course_id=course_id)
    rows = db._get_connection().execute(
        """
        SELECT subject, chapter, lecture_id, lecture_title, video_duration,
               import_status, s3_key, file_size, content_hash, prahaar_message_id,
               backup_timestamp, sync_timestamp, error_info
        FROM vidyagram_lectures
        WHERE course_id = ? AND is_deleted = 0
        ORDER BY subject ASC, chapter ASC, sequence_index ASC, id ASC
        """,
        (course_id,),
    ).fetchall()
    return {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "source": status.get("source"),
        "status_counts": status.get("status_counts"),
        "lectures": [
            {
                "subject": r[0],
                "chapter": r[1],
                "lecture_id": r[2],
                "lecture_title": r[3],
                "video_duration": r[4],
                "import_status": r[5],
                "s3_key": r[6],
                "file_size": r[7],
                "content_hash": r[8],
                "prahaar_message_id": r[9],
                "backup_timestamp": r[10],
                "sync_timestamp": r[11],
                "error_info": r[12],
            }
            for r in rows
        ],
    }


@router.post("/api/owner/vidyagram/pause")
def vidyagram_pause(user: Dict[str, Any] = Depends(_require_owner_dep)):
    _, _, _, monitor = get_vidyagram_services()
    monitor.pause()
    return {"ok": True, "paused": True}


@router.post("/api/owner/vidyagram/resume")
def vidyagram_resume(user: Dict[str, Any] = Depends(_require_owner_dep)):
    _, _, _, monitor = get_vidyagram_services()
    monitor.resume()
    return {"ok": True, "paused": False}


@router.post("/api/owner/vidyagram/retry-failed")
def vidyagram_retry_failed(
    course_id: str = DEFAULT_VIDYAGRAM_COURSE_ID,
    user: Dict[str, Any] = Depends(_require_owner_dep),
):
    _, _, worker, _ = get_vidyagram_services()
    count = worker.retry_failed(course_id=course_id)
    return {"ok": True, "requeued": count}


@router.post("/api/owner/vidyagram/import-media-url")
def vidyagram_import_media_url(
    body: VidyagramMediaUrlModel,
    user: Dict[str, Any] = Depends(_require_owner_dep),
):
    _, adapter, _, _ = get_vidyagram_services()
    return adapter.import_authorized_media(
        course_id=body.course_id,
        lecture_id=body.lecture_id,
        media_location=body.media_url,
        metadata={
            "lecture_title": body.lecture_title,
            "subject": body.subject,
            "chapter": body.chapter,
            "video_duration": body.video_duration,
            "mime_type": body.mime_type,
        },
    )


@router.post("/api/owner/vidyagram/upload-media")
async def vidyagram_upload_media(
    course_id: str = Form(DEFAULT_VIDYAGRAM_COURSE_ID),
    lecture_id: str = Form(...),
    lecture_title: str = Form(...),
    subject: str = Form("General"),
    chapter: str = Form("General"),
    video_duration: int = Form(0),
    file: UploadFile = File(...),
    user: Dict[str, Any] = Depends(_require_owner_dep),
):
    _, adapter, _, _ = get_vidyagram_services()
    safe_name = Path(file.filename or f"{lecture_id}.mp4").name
    dest = _ADMIN_UPLOAD_DIR / f"{lecture_id}_{safe_name}"
    with open(dest, "wb") as out:
        shutil.copyfileobj(file.file, out)
    return adapter.import_authorized_media(
        course_id=course_id,
        lecture_id=lecture_id,
        media_location=str(dest.resolve()),
        metadata={
            "lecture_title": lecture_title,
            "subject": subject,
            "chapter": chapter,
            "video_duration": video_duration,
            "mime_type": file.content_type or "video/mp4",
        },
    )


@router.post("/api/vidyagram/webhook")
async def vidyagram_official_webhook(request: Request):
    """Receive HMAC-SHA256 signed official Vidyagram course/lecture webhook events."""
    db, adapter, _, _ = get_vidyagram_services()
    raw_body = await request.body()
    sig = request.headers.get("X-Vidyagram-Signature") or request.headers.get("X-Hub-Signature-256")

    try:
        payload = json.loads(raw_body.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON payload")

    course_id = str(payload.get("course_id") or DEFAULT_VIDYAGRAM_COURSE_ID)
    conn = db._get_connection()
    row = conn.execute(
        "SELECT webhook_secret FROM vidyagram_sources WHERE course_id = ? LIMIT 1",
        (course_id,),
    ).fetchone()
    secret = row[0] if row else None

    if not adapter.verify_webhook_signature(raw_body, sig, secret):
        raise HTTPException(status_code=401, detail="Invalid or missing webhook signature")

    summary = adapter.sync_course_manifest(
        payload,
        trigger_type="webhook",
        is_full_sync=bool(payload.get("is_full_sync", False)),
        default_course_id=course_id,
    )
    return {
        "ok": True,
        "course_id": summary.course_id,
        "status": summary.status,
        "discovered": summary.discovered,
        "queued": summary.queued,
        "message": summary.message,
    }

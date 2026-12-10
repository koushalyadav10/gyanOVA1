"""
Owner Console, Student Lifecycle, RBAC Permissions, Analytics & CSV/PDF Reports Router
for Prahaar 4.0 Multi-User Platform.
"""

import io
import csv
import json
import sqlite3
import datetime
from pathlib import Path
from typing import Optional, Dict, Any, List
from fastapi import APIRouter, Request, HTTPException, Query
from fastapi.responses import HTMLResponse, StreamingResponse, RedirectResponse
from pydantic import BaseModel

from core.auth_security import (
    normalize_mobile,
    hash_password,
    require_owner_or_admin,
    revoke_all_user_sessions,
    log_audit,
    _now_iso,
)

router = APIRouter()
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def _get_conn() -> sqlite3.Connection:
    from web.server import get_db
    conn = get_db()._get_connection()
    conn.row_factory = sqlite3.Row
    return conn


def _client_ip(request: Request) -> str:
    return request.client.host if request.client else ""


# ------------------------------------------------------------------
# HTML Pages (Owner Console + Individual Student Detail in New Tab)
# ------------------------------------------------------------------
@router.get("/owner", response_class=HTMLResponse)
def owner_console_page(request: Request):
    conn = _get_conn()
    try:
        require_owner_or_admin(request, conn)
    except HTTPException as ex:
        if ex.status_code == 401:
            return RedirectResponse("/login", status_code=302)
        return HTMLResponse("<h2>403 Forbidden — Owner Access Required</h2>", status_code=403)
    f = TEMPLATES_DIR / "owner_console.html"
    return HTMLResponse(f.read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@router.get("/owner/student/{user_id}", response_class=HTMLResponse)
def owner_student_detail_page(user_id: int, request: Request):
    conn = _get_conn()
    try:
        require_owner_or_admin(request, conn, "can_view_students")
    except HTTPException as ex:
        if ex.status_code == 401:
            return RedirectResponse("/login", status_code=302)
        return HTMLResponse("<h2>403 Forbidden — Owner Access Required</h2>", status_code=403)
    f = TEMPLATES_DIR / "owner_student_detail.html"
    html_src = f.read_text(encoding="utf-8").replace("__STUDENT_USER_ID__", str(user_id))
    return HTMLResponse(html_src, headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


# ------------------------------------------------------------------
# 1. Owner Dashboard Metrics
# ------------------------------------------------------------------
@router.get("/api/owner/dashboard")
def owner_dashboard(request: Request):
    conn = _get_conn()
    require_owner_or_admin(request, conn)
    now_iso = _now_iso()
    active_15m_iso = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(minutes=15)).isoformat()

    total_students = conn.execute("SELECT COUNT(*) FROM users WHERE role='student' AND status!='deleted'").fetchone()[0]
    active_students = conn.execute(
        "SELECT COUNT(*) FROM users WHERE role='student' AND status='active' AND (access_expires_at='' OR access_expires_at>?)",
        (now_iso,),
    ).fetchone()[0]
    suspended_students = conn.execute("SELECT COUNT(*) FROM users WHERE role='student' AND status='suspended'").fetchone()[0]
    revoked_students = conn.execute("SELECT COUNT(*) FROM users WHERE role='student' AND status='revoked'").fetchone()[0]
    expired_students = conn.execute(
        "SELECT COUNT(*) FROM users WHERE role='student' AND status='active' AND access_expires_at!='' AND access_expires_at<=?",
        (now_iso,),
    ).fetchone()[0]
    currently_active = conn.execute(
        "SELECT COUNT(*) FROM users WHERE role='student' AND status='active' AND last_activity_at>=?",
        (active_15m_iso,),
    ).fetchone()[0]

    watch_agg = conn.execute(
        "SELECT COUNT(*), COALESCE(SUM(total_watch_secs),0), SUM(CASE WHEN watch_status='completed' THEN 1 ELSE 0 END) FROM user_watch_progress"
    ).fetchone()
    test_agg = conn.execute(
        "SELECT COUNT(*), COALESCE(AVG(accuracy), 0) FROM cbt_attempts WHERE user_id IS NOT NULL"
    ).fetchone()

    batch_perf = [
        dict(r)
        for r in conn.execute("""
            SELECT b.id, b.name, b.course_name,
                   COUNT(DISTINCT u.id) AS student_count,
                   COUNT(DISTINCT a.id) AS total_tests,
                   ROUND(COALESCE(AVG(a.accuracy), 0), 1) AS avg_accuracy
            FROM batches b
            LEFT JOIN users u ON u.batch_id = b.id AND u.role = 'student' AND u.status != 'deleted'
            LEFT JOIN cbt_attempts a ON a.user_id = u.id
            GROUP BY b.id
            ORDER BY b.id ASC
        """).fetchall()
    ]

    recent_students = [
        dict(r)
        for r in conn.execute("""
            SELECT id, student_code, name, mobile, status, last_login_at, last_activity_at
            FROM users
            WHERE role='student' AND status!='deleted'
            ORDER BY CASE WHEN last_activity_at='' THEN 1 ELSE 0 END, last_activity_at DESC, id DESC
            LIMIT 10
        """).fetchall()
    ]

    return {
        "status": "success",
        "metrics": {
            "total_students": total_students,
            "active_students": active_students,
            "suspended_students": suspended_students,
            "revoked_students": revoked_students,
            "expired_students": expired_students,
            "currently_active": currently_active,
            "total_watch_records": watch_agg[0] or 0,
            "total_watch_hours": round((watch_agg[1] or 0) / 3600.0, 2),
            "completed_lectures_total": watch_agg[2] or 0,
            "total_tests_attempted": test_agg[0] or 0,
            "avg_test_accuracy": round(test_agg[1] or 0, 1),
        },
        "batch_performance": batch_perf,
        "recent_students": recent_students,
    }


# ------------------------------------------------------------------
# 2. Batches Management
# ------------------------------------------------------------------
class BatchModel(BaseModel):
    name: str
    course_name: str = "Prahaar 4.0"
    description: str = ""
    is_active: bool = True


@router.get("/api/owner/batches")
def list_batches(request: Request):
    conn = _get_conn()
    require_owner_or_admin(request, conn)
    rows = conn.execute("SELECT * FROM batches ORDER BY id ASC").fetchall()
    return {"status": "success", "batches": [dict(r) for r in rows]}


@router.post("/api/owner/batches")
def create_batch(req: BatchModel, request: Request):
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn, "can_manage_content")
    try:
        cur = conn.execute(
            "INSERT INTO batches (name, course_name, description, is_active, created_at) VALUES (?, ?, ?, ?, ?)",
            (req.name.strip(), req.course_name.strip(), req.description.strip(), 1 if req.is_active else 0, _now_iso()),
        )
        conn.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=400, detail="Batch name already exists.")
    log_audit(conn, actor, None, "create_batch", {}, {"id": cur.lastrowid, "name": req.name}, _client_ip(request))
    return {"status": "success", "batch_id": cur.lastrowid}


@router.patch("/api/owner/batches/{batch_id}")
def update_batch(batch_id: int, req: BatchModel, request: Request):
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn, "can_manage_content")
    old = conn.execute("SELECT * FROM batches WHERE id = ?", (batch_id,)).fetchone()
    if not old:
        raise HTTPException(status_code=404, detail="Batch not found")
    conn.execute(
        "UPDATE batches SET name=?, course_name=?, description=?, is_active=? WHERE id=?",
        (req.name.strip(), req.course_name.strip(), req.description.strip(), 1 if req.is_active else 0, batch_id),
    )
    conn.commit()
    log_audit(conn, actor, None, "update_batch", dict(old), req.model_dump(), _client_ip(request))
    return {"status": "success"}


# ------------------------------------------------------------------
# 3. Student Management (Create, Edit, Password Reset, Suspend, Revoke)
# ------------------------------------------------------------------
_BATCH_CHANNEL_MAP = {
    "prahaar4": "-1004454195218",
    "selection3": "-1004447308942",
    "both": "-1004454195218,-1004447308942",
}


def _resolve_allowed_channel_ids(allowed_batches: Optional[str]) -> str:
    key = (allowed_batches or "prahaar4").strip().lower()
    return _BATCH_CHANNEL_MAP.get(key, "-1004454195218")


class CreateStudentModel(BaseModel):
    name: str
    mobile: str
    password: str
    email: str = ""
    student_code: Optional[str] = None
    role: str = "student"
    course_name: str = "Prahaar 4.0"
    batch_id: Optional[int] = 1
    allowed_batches: Optional[str] = "prahaar4"
    access_start_at: str = ""
    access_expires_at: str = ""
    status: str = "active"
    notes: str = ""
    subadmin_permissions: Dict[str, bool] = {}


class UpdateStudentModel(BaseModel):
    name: Optional[str] = None
    mobile: Optional[str] = None
    email: Optional[str] = None
    student_code: Optional[str] = None
    course_name: Optional[str] = None
    batch_id: Optional[int] = None
    allowed_batches: Optional[str] = None
    access_start_at: Optional[str] = None
    access_expires_at: Optional[str] = None
    status: Optional[str] = None
    notes: Optional[str] = None
    subadmin_permissions: Optional[Dict[str, bool]] = None


class ResetPasswordModel(BaseModel):
    new_password: str


@router.get("/api/owner/students")
def list_students(
    request: Request,
    q: str = "",
    batch_id: Optional[int] = None,
    status: str = "",
    expiry: str = "",
    sort: str = "newest",
):
    conn = _get_conn()
    require_owner_or_admin(request, conn, "can_view_students")
    now_iso = _now_iso()

    sql = """
        SELECT u.id, u.student_code, u.name, u.mobile, u.email, u.role, u.course_name,
               u.batch_id, b.name AS batch_name, u.status, u.access_start_at, u.access_expires_at,
               u.notes, COALESCE(u.allowed_channel_ids, '-1004454195218') AS allowed_channel_ids,
               u.last_login_at, u.last_activity_at, u.created_at
        FROM users u
        LEFT JOIN batches b ON u.batch_id = b.id
        WHERE u.role != 'super_owner' AND u.status != 'deleted'
    """
    params: List[Any] = []
    if q.strip():
        like = f"%{q.strip()}%"
        sql += " AND (u.name LIKE ? OR u.mobile LIKE ? OR u.student_code LIKE ?)"
        params.extend([like, like, like])
    if batch_id is not None:
        sql += " AND u.batch_id = ?"
        params.append(batch_id)
    if status.strip():
        sql += " AND u.status = ?"
        params.append(status.strip())
    if expiry == "expired":
        sql += " AND u.access_expires_at != '' AND u.access_expires_at <= ?"
        params.append(now_iso)
    elif expiry == "active":
        sql += " AND (u.access_expires_at = '' OR u.access_expires_at > ?)"
        params.append(now_iso)

    order_map = {
        "newest": "u.id DESC",
        "name": "u.name ASC",
        "active": "u.last_activity_at DESC",
        "expiry": "u.access_expires_at ASC",
    }
    sql += " ORDER BY " + order_map.get(sort, "u.id DESC")
    rows = conn.execute(sql, params).fetchall()
    return {"status": "success", "students": [dict(r) for r in rows]}


@router.post("/api/owner/students")
def create_student(req: CreateStudentModel, request: Request):
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn, "can_create_students")
    role = req.role if req.role in ("student", "sub_admin") else "student"
    if role == "sub_admin" and actor["role"] != "super_owner":
        raise HTTPException(status_code=403, detail="Only Super Owner can create Sub-Admins.")

    mobile = normalize_mobile(req.mobile)
    if not mobile or len(mobile) < 6:
        raise HTTPException(status_code=400, detail="Valid mobile number required.")
    if not req.password or len(req.password) < 4:
        raise HTTPException(status_code=400, detail="Password must be at least 4 characters.")

    now_iso = _now_iso()
    code = (req.student_code or "").strip() or f"STU-{int(datetime.datetime.now().timestamp()) % 1000000}"
    allowed_cids = _resolve_allowed_channel_ids(req.allowed_batches)
    try:
        cur = conn.execute(
            """
            INSERT INTO users (
                student_code, name, mobile, email, password_hash, role, course_name, batch_id,
                status, access_start_at, access_expires_at, session_version, notes, allowed_channel_ids, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?, ?)
            """,
            (
                code,
                req.name.strip(),
                mobile,
                req.email.strip(),
                hash_password(req.password),
                role,
                req.course_name.strip(),
                req.batch_id,
                req.status if req.status in ("active", "suspended", "revoked") else "active",
                req.access_start_at.strip(),
                req.access_expires_at.strip(),
                req.notes.strip(),
                allowed_cids,
                now_iso,
                now_iso,
            ),
        )
        uid = cur.lastrowid
        if role == "sub_admin":
            conn.execute(
                "INSERT OR REPLACE INTO subadmin_permissions (user_id, permissions_json) VALUES (?, ?)",
                (uid, json.dumps(req.subadmin_permissions or {})),
            )
        conn.commit()
    except sqlite3.IntegrityError as ex:
        raise HTTPException(status_code=400, detail=f"Mobile number or Student ID already exists ({ex}).")

    log_audit(
        conn, actor, uid, "create_student", {},
        {"id": uid, "name": req.name, "mobile": mobile, "student_code": code, "role": role, "batch_id": req.batch_id},
        _client_ip(request),
    )
    return {"status": "success", "user_id": uid, "student_code": code, "mobile": mobile}


@router.patch("/api/owner/students/{user_id}")
def update_student(user_id: int, req: UpdateStudentModel, request: Request):
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn, "can_edit_students")
    old = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not old:
        raise HTTPException(status_code=404, detail="Student not found")
    if old["role"] == "super_owner":
        raise HTTPException(status_code=403, detail="Cannot modify Super Owner here.")

    updates = {}
    if req.name is not None:
        updates["name"] = req.name.strip()
    if req.mobile is not None:
        mob = normalize_mobile(req.mobile)
        if not mob or len(mob) < 6:
            raise HTTPException(status_code=400, detail="Invalid mobile number.")
        updates["mobile"] = mob
    if req.email is not None:
        updates["email"] = req.email.strip()
    if req.student_code is not None:
        updates["student_code"] = req.student_code.strip()
    if req.course_name is not None:
        updates["course_name"] = req.course_name.strip()
    if req.batch_id is not None:
        updates["batch_id"] = req.batch_id
    if req.allowed_batches is not None:
        updates["allowed_channel_ids"] = _resolve_allowed_channel_ids(req.allowed_batches)
    if req.access_start_at is not None:
        updates["access_start_at"] = req.access_start_at.strip()
    if req.access_expires_at is not None:
        updates["access_expires_at"] = req.access_expires_at.strip()
    if req.notes is not None:
        updates["notes"] = req.notes.strip()
    if req.status is not None and req.status in ("active", "suspended", "revoked"):
        updates["status"] = req.status

    if updates:
        updates["updated_at"] = _now_iso()
        cols = ", ".join(f"{k}=?" for k in updates)
        try:
            conn.execute(f"UPDATE users SET {cols} WHERE id=?", list(updates.values()) + [user_id])
            conn.commit()
        except sqlite3.IntegrityError:
            raise HTTPException(status_code=400, detail="Mobile number or Student ID already in use.")

    if req.subadmin_permissions is not None and old["role"] == "sub_admin" and actor["role"] == "super_owner":
        conn.execute(
            "INSERT OR REPLACE INTO subadmin_permissions (user_id, permissions_json) VALUES (?, ?)",
            (user_id, json.dumps(req.subadmin_permissions)),
        )
        conn.commit()

    if updates.get("status") in ("suspended", "revoked"):
        revoke_all_user_sessions(conn, user_id)

    before_safe = {k: old[k] for k in old.keys() if k != "password_hash"}
    log_audit(conn, actor, user_id, "edit_student", before_safe, updates, _client_ip(request))
    return {"status": "success"}


@router.post("/api/owner/students/{user_id}/reset-password")
def reset_student_password(user_id: int, req: ResetPasswordModel, request: Request):
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn, "can_edit_students")
    old = conn.execute("SELECT id, name, mobile, role, session_version FROM users WHERE id = ?", (user_id,)).fetchone()
    if not old:
        raise HTTPException(status_code=404, detail="User not found")
    if old["role"] == "super_owner" and actor["role"] != "super_owner":
        raise HTTPException(status_code=403, detail="Cannot reset Super Owner password.")
    if not req.new_password or len(req.new_password) < 4:
        raise HTTPException(status_code=400, detail="Password must be at least 4 characters.")

    conn.execute(
        "UPDATE users SET password_hash = ?, updated_at = ? WHERE id = ?",
        (hash_password(req.new_password), _now_iso(), user_id),
    )
    revoke_all_user_sessions(conn, user_id)
    log_audit(
        conn, actor, user_id, "reset_password",
        {"session_version": old["session_version"]},
        {"session_version": old["session_version"] + 1, "sessions_revoked": True},
        _client_ip(request),
    )
    return {"status": "success", "message": "Password reset and all active sessions revoked immediately."}


@router.post("/api/owner/students/{user_id}/suspend")
def suspend_student(user_id: int, request: Request):
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn, "can_suspend_students")
    old = conn.execute("SELECT id, status, role FROM users WHERE id = ?", (user_id,)).fetchone()
    if not old or old["role"] == "super_owner":
        raise HTTPException(status_code=404, detail="Student not found")
    conn.execute("UPDATE users SET status = 'suspended', updated_at = ? WHERE id = ?", (_now_iso(), user_id))
    revoke_all_user_sessions(conn, user_id)
    log_audit(conn, actor, user_id, "suspend_student", {"status": old["status"]}, {"status": "suspended"}, _client_ip(request))
    return {"status": "success"}


@router.post("/api/owner/students/{user_id}/reactivate")
def reactivate_student(user_id: int, request: Request):
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn, "can_suspend_students")
    old = conn.execute("SELECT id, status, role FROM users WHERE id = ?", (user_id,)).fetchone()
    if not old or old["role"] == "super_owner":
        raise HTTPException(status_code=404, detail="Student not found")
    conn.execute("UPDATE users SET status = 'active', updated_at = ? WHERE id = ?", (_now_iso(), user_id))
    conn.commit()
    log_audit(conn, actor, user_id, "reactivate_student", {"status": old["status"]}, {"status": "active"}, _client_ip(request))
    return {"status": "success"}


@router.post("/api/owner/students/{user_id}/revoke")
def revoke_student(user_id: int, request: Request):
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn, "can_suspend_students")
    old = conn.execute("SELECT id, status, role FROM users WHERE id = ?", (user_id,)).fetchone()
    if not old or old["role"] == "super_owner":
        raise HTTPException(status_code=404, detail="Student not found")
    conn.execute("UPDATE users SET status = 'revoked', updated_at = ? WHERE id = ?", (_now_iso(), user_id))
    revoke_all_user_sessions(conn, user_id)
    log_audit(conn, actor, user_id, "revoke_access", {"status": old["status"]}, {"status": "revoked"}, _client_ip(request))
    return {"status": "success"}


@router.delete("/api/owner/students/{user_id}")
def delete_student(user_id: int, request: Request):
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn, "can_edit_students")
    old = conn.execute("SELECT id, name, mobile, status, role FROM users WHERE id = ?", (user_id,)).fetchone()
    if not old or old["role"] == "super_owner":
        raise HTTPException(status_code=404, detail="Student not found")
    # Safe data-retention soft-delete (preserves watch & test audit records)
    archived_mobile = f"deleted_{user_id}_{old['mobile']}"
    conn.execute(
        "UPDATE users SET status = 'deleted', mobile = ?, updated_at = ? WHERE id = ?",
        (archived_mobile, _now_iso(), user_id),
    )
    revoke_all_user_sessions(conn, user_id)
    log_audit(conn, actor, user_id, "delete_student_safe", dict(old), {"status": "deleted"}, _client_ip(request))
    return {"status": "success"}


# ------------------------------------------------------------------
# 4. Individual Student Detail, Sessions & Reports
# ------------------------------------------------------------------
def _build_student_analytics(conn: sqlite3.Connection, user_id: int) -> Dict[str, Any]:
    u = conn.execute(
        """
        SELECT u.id, u.student_code, u.name, u.mobile, u.email, u.role, u.course_name,
               u.batch_id, b.name AS batch_name, u.status, u.access_start_at, u.access_expires_at,
               u.notes, u.last_login_at, u.last_activity_at, u.created_at
        FROM users u
        LEFT JOIN batches b ON u.batch_id = b.id
        WHERE u.id = ?
        """,
        (user_id,),
    ).fetchone()
    if not u:
        raise HTTPException(status_code=404, detail="Student not found")

    all_vids = conn.execute(
        """
        SELECT message_id, resolved_filename, subject, chapter, duration_seconds
        FROM videos
        WHERE channel_id = -1004454195218 AND mime_type LIKE 'video/%'
        ORDER BY subject ASC, chapter ASC, sequence_index ASC, message_id ASC
        """
    ).fetchall()

    prog_rows = conn.execute("SELECT * FROM user_watch_progress WHERE user_id = ?", (user_id,)).fetchall()
    prog_map = {r["message_id"]: dict(r) for r in prog_rows}

    video_activity = []
    completed_lectures = 0
    in_progress_lectures = 0
    not_started_lectures = 0
    chapter_totals: Dict[str, Dict[str, int]] = {}

    for v in all_vids:
        mid = v["message_id"]
        p = prog_map.get(mid)
        dur = (p["duration_seconds"] if p and p["duration_seconds"] > 0 else v["duration_seconds"]) or 0
        pos = p["watch_progress_secs"] if p else 0
        total_play = p["total_watch_secs"] if p else 0
        pct = min(100, round((pos / dur) * 100, 1)) if dur > 0 else 0.0
        st = p["watch_status"] if p else "not_started"
        if st == "completed":
            completed_lectures += 1
        elif st == "in_progress":
            in_progress_lectures += 1
        else:
            not_started_lectures += 1

        ckey = f"{v['subject']} › {v['chapter']}"
        ch_d = chapter_totals.setdefault(ckey, {"total": 0, "completed": 0})
        ch_d["total"] += 1
        if st == "completed":
            ch_d["completed"] += 1

        video_activity.append({
            "message_id": mid,
            "title": v["resolved_filename"],
            "subject": v["subject"],
            "chapter": v["chapter"],
            "first_watched_at": p["first_watched_at"] if p else "",
            "last_watched_at": p["last_watched_at"] if p else "",
            "total_watch_secs": total_play,
            "view_sessions": p["view_sessions"] if p else 0,
            "last_position_secs": pos,
            "duration_seconds": dur,
            "completion_pct": pct,
            "status": st,
        })

    completed_chapters = sum(1 for c in chapter_totals.values() if c["total"] > 0 and c["completed"] >= c["total"])
    pending_chapters = len(chapter_totals) - completed_chapters

    test_attempts = [
        dict(r)
        for r in conn.execute(
            """
            SELECT id, pdf_message_id, video_message_id, quiz_key, title, subject, chapter,
                   total_questions, correct, wrong, skipped, score, max_score, accuracy,
                   total_time_secs, details_json, created_at
            FROM cbt_attempts
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (user_id,),
        ).fetchall()
    ]
    for t in test_attempts:
        try:
            t["details"] = json.loads(t.pop("details_json") or "[]")
        except Exception:
            t["details"] = []

    pdfs_accessed = [
        dict(r)
        for r in conn.execute(
            "SELECT resource_id, title, subject, chapter, created_at FROM user_activity_events WHERE user_id = ? AND event_type = 'pdf_open' ORDER BY id DESC LIMIT 100",
            (user_id,),
        ).fetchall()
    ]

    daily_activity = [
        dict(r)
        for r in conn.execute(
            "SELECT substr(created_at, 1, 10) AS day, COUNT(*) AS events FROM user_activity_events WHERE user_id = ? GROUP BY day ORDER BY day DESC LIMIT 30",
            (user_id,),
        ).fetchall()
    ]

    sessions = [
        dict(r)
        for r in conn.execute(
            "SELECT session_id, device_category, browser, ip_address, is_revoked, created_at, last_active_at, expires_at FROM user_sessions WHERE user_id = ? ORDER BY id DESC LIMIT 30",
            (user_id,),
        ).fetchall()
    ]

    goals = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM user_goals_v2 WHERE user_id = ?", (user_id,)).fetchall()}

    return {
        "profile": dict(u),
        "learning_progress": {
            "total_lectures": len(all_vids),
            "completed_lectures": completed_lectures,
            "in_progress_lectures": in_progress_lectures,
            "pending_lectures": len(all_vids) - completed_lectures,
            "completed_chapters": completed_chapters,
            "pending_chapters": pending_chapters,
            "pdfs_accessed_count": len(pdfs_accessed),
            "test_attempts_count": len(test_attempts),
            "goals": goals,
        },
        "video_activity": video_activity,
        "test_attempts": test_attempts,
        "pdfs_accessed": pdfs_accessed,
        "daily_activity": daily_activity,
        "sessions": sessions,
    }


@router.get("/api/owner/students/{user_id}/detail")
def get_student_detail(user_id: int, request: Request):
    conn = _get_conn()
    require_owner_or_admin(request, conn, "can_view_students")
    return {"status": "success", **_build_student_analytics(conn, user_id)}


@router.get("/api/owner/students/{user_id}/summary")
def get_student_hierarchical_summary(user_id: int, request: Request):
    """Fast Subject-level summary for Owner Student Dashboard (no flat 300+ video dump)."""
    conn = _get_conn()
    require_owner_or_admin(request, conn, "can_view_students")
    u = conn.execute(
        """
        SELECT u.id, u.student_code, u.name, u.mobile, u.email, u.role, u.course_name,
               u.batch_id, b.name AS batch_name, u.status, u.access_start_at, u.access_expires_at,
               u.notes, u.last_login_at, u.last_activity_at, u.created_at
        FROM users u LEFT JOIN batches b ON u.batch_id = b.id WHERE u.id = ?
        """,
        (user_id,),
    ).fetchone()
    if not u:
        raise HTTPException(status_code=404, detail="Student not found")

    all_vids = conn.execute(
        "SELECT message_id, subject, chapter, duration_seconds FROM videos WHERE channel_id = -1004454195218 AND mime_type LIKE 'video/%'"
    ).fetchall()
    prog_map = {
        r["message_id"]: dict(r)
        for r in conn.execute("SELECT * FROM user_watch_progress WHERE user_id = ?", (user_id,)).fetchall()
    }

    subj_map: Dict[str, Dict[str, Any]] = {}
    tot_comp = tot_prog = tot_pend = tot_watch_secs = 0
    for v in all_vids:
        subj = (v["subject"] or "").strip() or "Unassigned"
        chap = (v["chapter"] or "").strip() or "General"
        p = prog_map.get(v["message_id"])
        st = p["watch_status"] if p else "not_started"
        wsecs = (p["total_watch_secs"] or 0) if p else 0
        tot_watch_secs += wsecs
        if st == "completed":
            tot_comp += 1
        elif st == "in_progress":
            tot_prog += 1
        else:
            tot_pend += 1

        sd = subj_map.setdefault(subj, {
            "subject": subj, "chapters": set(), "total_lectures": 0,
            "completed": 0, "in_progress": 0, "pending": 0, "total_watch_secs": 0,
        })
        sd["chapters"].add(chap)
        sd["total_lectures"] += 1
        sd["total_watch_secs"] += wsecs
        if st == "completed":
            sd["completed"] += 1
        elif st == "in_progress":
            sd["in_progress"] += 1
        else:
            sd["pending"] += 1

    subjects = []
    for subj, sd in sorted(subj_map.items()):
        t = sd["total_lectures"]
        subjects.append({
            "subject": subj,
            "total_chapters": len(sd["chapters"]),
            "total_lectures": t,
            "completed": sd["completed"],
            "in_progress": sd["in_progress"],
            "pending": sd["pending"],
            "completion_pct": round((sd["completed"] / t) * 100, 1) if t > 0 else 0.0,
            "total_watch_secs": sd["total_watch_secs"],
        })

    tot_all = len(all_vids)
    test_attempts = [
        dict(r)
        for r in conn.execute(
            "SELECT id, title, subject, chapter, total_questions, correct, wrong, skipped, score, max_score, accuracy, total_time_secs, created_at FROM cbt_attempts WHERE user_id = ? ORDER BY id DESC LIMIT 50",
            (user_id,),
        ).fetchall()
    ]
    sessions = [
        dict(r)
        for r in conn.execute(
            "SELECT session_id, device_category, browser, ip_address, is_revoked, created_at, last_active_at, expires_at FROM user_sessions WHERE user_id = ? ORDER BY id DESC LIMIT 30",
            (user_id,),
        ).fetchall()
    ]

    return {
        "status": "success",
        "profile": dict(u),
        "summary": {
            "total_lectures": tot_all,
            "completed": tot_comp,
            "in_progress": tot_prog,
            "pending": tot_pend,
            "total_watch_secs": tot_watch_secs,
            "overall_completion_pct": round((tot_comp / tot_all) * 100, 1) if tot_all > 0 else 0.0,
            "test_attempts_count": len(test_attempts),
        },
        "subjects": subjects,
        "test_attempts": test_attempts,
        "sessions": sessions,
    }


@router.get("/api/owner/students/{user_id}/chapters")
def get_student_subject_chapters(user_id: int, request: Request, subject: str = Query(...)):
    conn = _get_conn()
    require_owner_or_admin(request, conn, "can_view_students")
    rows = conn.execute(
        "SELECT message_id, chapter FROM videos WHERE channel_id = -1004454195218 AND mime_type LIKE 'video/%' AND lower(COALESCE(subject,'Unassigned')) = lower(?) ORDER BY sequence_index ASC, message_id ASC",
        (subject.strip(),),
    ).fetchall()
    prog_map = {
        r["message_id"]: dict(r)
        for r in conn.execute("SELECT * FROM user_watch_progress WHERE user_id = ?", (user_id,)).fetchall()
    }

    cmap: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        chap = (r["chapter"] or "").strip() or "General"
        p = prog_map.get(r["message_id"])
        st = p["watch_status"] if p else "not_started"
        wsecs = (p["total_watch_secs"] or 0) if p else 0
        lw = (p["last_watched_at"] or "") if p else ""
        cd = cmap.setdefault(chap, {
            "chapter": chap, "subject": subject, "total_lectures": 0,
            "completed": 0, "in_progress": 0, "pending": 0, "total_watch_secs": 0, "last_watched_at": "",
        })
        cd["total_lectures"] += 1
        cd["total_watch_secs"] += wsecs
        if st == "completed":
            cd["completed"] += 1
        elif st == "in_progress":
            cd["in_progress"] += 1
        else:
            cd["pending"] += 1
        if lw > cd["last_watched_at"]:
            cd["last_watched_at"] = lw

    chapters = []
    for chap, cd in cmap.items():
        t = cd["total_lectures"]
        chapters.append({**cd, "completion_pct": round((cd["completed"] / t) * 100, 1) if t > 0 else 0.0})
    def _is_demo_chap(name: str) -> int:
        s = (name or "").lower()
        return 1 if any(k in s for k in ("demo", "orientation", "announcement", "gs by deepak", "gs by himanshu", "science by pushpendra", "science by arti")) or s == "introduction" else 0
    chapters.sort(key=lambda x: (_is_demo_chap(x["chapter"]), x["chapter"].lower()))
    return {"status": "success", "subject": subject, "chapters": chapters}


@router.get("/api/owner/students/{user_id}/videos")
def get_student_chapter_videos(
    user_id: int,
    request: Request,
    subject: str = "",
    chapter: str = "",
    q: str = "",
    status: str = "",
    sort: str = "default",
):
    conn = _get_conn()
    require_owner_or_admin(request, conn, "can_view_students")
    sql = "SELECT message_id, resolved_filename, subject, chapter, duration_seconds, sequence_index FROM videos WHERE channel_id = -1004454195218 AND mime_type LIKE 'video/%'"
    params: List[Any] = []
    if subject.strip():
        sql += " AND lower(COALESCE(subject,'Unassigned')) = lower(?)"
        params.append(subject.strip())
    if chapter.strip():
        sql += " AND lower(COALESCE(chapter,'General')) = lower(?)"
        params.append(chapter.strip())
    if q.strip():
        like = f"%{q.strip()}%"
        sql += " AND (resolved_filename LIKE ? OR chapter LIKE ? OR subject LIKE ?)"
        params.extend([like, like, like])
    sql += " ORDER BY subject ASC, chapter ASC, sequence_index ASC, message_id ASC"
    rows = conn.execute(sql, params).fetchall()

    prog_map = {
        r["message_id"]: dict(r)
        for r in conn.execute("SELECT * FROM user_watch_progress WHERE user_id = ?", (user_id,)).fetchall()
    }

    videos = []
    for r in rows:
        p = prog_map.get(r["message_id"])
        dur = (p["duration_seconds"] if p and p["duration_seconds"] > 0 else r["duration_seconds"]) or 0
        pos = (p["watch_progress_secs"] or 0) if p else 0
        wsecs = (p["total_watch_secs"] or 0) if p else 0
        pct = min(100.0, round((pos / dur) * 100, 1)) if dur > 0 else 0.0
        st = p["watch_status"] if p else "not_started"
        if status.strip() and st != status.strip():
            continue
        videos.append({
            "message_id": r["message_id"],
            "title": r["resolved_filename"],
            "subject": r["subject"] or "Unassigned",
            "chapter": r["chapter"] or "General",
            "status": st,
            "completion_pct": pct,
            "total_watch_secs": wsecs,
            "view_sessions": (p["view_sessions"] or 0) if p else 0,
            "last_watched_at": (p["last_watched_at"] or "") if p else "",
        })

    if sort == "last_watched":
        videos.sort(key=lambda x: x["last_watched_at"], reverse=True)
    elif sort == "watch_time":
        videos.sort(key=lambda x: x["total_watch_secs"], reverse=True)
    elif sort == "completion":
        videos.sort(key=lambda x: x["completion_pct"], reverse=True)

    return {"status": "success", "videos": videos}


@router.post("/api/owner/students/{user_id}/sessions/{session_id}/revoke")
def revoke_single_session(user_id: int, session_id: str, request: Request):
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn, "can_suspend_students")
    conn.execute("UPDATE user_sessions SET is_revoked = 1 WHERE user_id = ? AND session_id = ?", (user_id, session_id))
    conn.commit()
    log_audit(conn, actor, user_id, "revoke_session", {}, {"session_id": session_id}, _client_ip(request))
    return {"status": "success"}


@router.post("/api/owner/students/{user_id}/sessions/revoke-all")
def revoke_all_sessions_api(user_id: int, request: Request):
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn, "can_suspend_students")
    revoke_all_user_sessions(conn, user_id)
    log_audit(conn, actor, user_id, "revoke_all_sessions", {}, {"revoked": True}, _client_ip(request))
    return {"status": "success"}


@router.get("/api/owner/students/{user_id}/report")
def export_student_report(
    user_id: int,
    request: Request,
    report_type: str = Query("complete"),
    fmt: str = Query("csv", alias="format"),
):
    conn = _get_conn()
    require_owner_or_admin(request, conn, "can_view_reports")
    data = _build_student_analytics(conn, user_id)
    prof = data["profile"]

    cutoff_iso = ""
    if report_type == "daily":
        cutoff_iso = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)).isoformat()
    elif report_type == "weekly":
        cutoff_iso = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=7)).isoformat()
    elif report_type == "monthly":
        cutoff_iso = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=30)).isoformat()

    rows: List[List[Any]] = []
    if report_type == "test_performance":
        headers = ["Test Name", "Subject", "Chapter", "Date", "Score", "Max", "Correct", "Wrong", "Skipped", "Accuracy %", "Time (s)"]
        for t in data["test_attempts"]:
            rows.append([t["title"], t["subject"], t["chapter"], t["created_at"], t["score"], t["max_score"], t["correct"], t["wrong"], t["skipped"], t["accuracy"], t["total_time_secs"]])
    elif report_type == "pending_lectures":
        headers = ["Subject", "Chapter", "Video Title", "Status", "Completion %", "Last Position (s)"]
        for v in data["video_activity"]:
            if v["status"] != "completed":
                rows.append([v["subject"], v["chapter"], v["title"], v["status"], v["completion_pct"], v["last_position_secs"]])
    elif report_type == "video_completion":
        headers = ["Subject", "Chapter", "Video Title", "Status", "Completion %", "Total Play (s)", "Sessions", "Last Watched"]
        for v in data["video_activity"]:
            rows.append([v["subject"], v["chapter"], v["title"], v["status"], v["completion_pct"], v["total_watch_secs"], v["view_sessions"], v["last_watched_at"]])
    else:
        headers = ["Category", "Subject", "Chapter", "Item / Event", "Status / Score", "Timestamp"]
        for v in data["video_activity"]:
            if v["status"] != "not_started" and (not cutoff_iso or v["last_watched_at"] >= cutoff_iso):
                rows.append(["Video", v["subject"], v["chapter"], v["title"], f"{v['status']} ({v['completion_pct']}%)", v["last_watched_at"]])
        for t in data["test_attempts"]:
            if not cutoff_iso or t["created_at"] >= cutoff_iso:
                rows.append(["Test", t["subject"], t["chapter"], t["title"], f"{t['score']}/{t['max_score']} ({t['accuracy']}%)", t["created_at"]])

    safe_name = f"prahaar_{prof['student_code'] or user_id}_{report_type}"
    if fmt.lower() == "pdf":
        import pymupdf
        doc = pymupdf.open()
        page = doc.new_page()
        y = 40
        page.insert_text((40, y), f"Prahaar 4.0 Student Report ({report_type.upper()})", fontsize=14)
        y += 22
        page.insert_text((40, y), f"Student: {prof['name']} ({prof['mobile']}) | Batch: {prof.get('batch_name') or '-'} | Status: {prof['status']}", fontsize=10)
        y += 20
        page.insert_text((40, y), " | ".join(headers), fontsize=8)
        y += 14
        for r in rows[:300]:
            if y > 780:
                page = doc.new_page()
                y = 40
            line = " | ".join(str(x)[:32] for x in r)
            page.insert_text((40, y), line[:115], fontsize=7.5)
            y += 12
        pdf_bytes = doc.tobytes()
        doc.close()
        return StreamingResponse(
            io.BytesIO(pdf_bytes),
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="{safe_name}.pdf"'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    writer.writerows(rows)
    return StreamingResponse(
        io.BytesIO(buf.getvalue().encode("utf-8")),
        media_type="text/csv",
        headers={"Content-Disposition": f'attachment; filename="{safe_name}.csv"'},
    )


# ------------------------------------------------------------------
# 5. Content Visibility & Granular RBAC Permissions Manager
# ------------------------------------------------------------------
class PermissionRuleModel(BaseModel):
    scope_type: str  # 'platform' | 'batch' | 'user'
    scope_id: str    # 'all' | str(batch_id) | str(user_id)
    resource_type: str  # 'course' | 'batch' | 'subject' | 'chapter' | 'video' | 'pdf' | 'html_quiz' | 'cbt_doc'
    resource_key: str
    effect: str      # 'allow' | 'deny' | 'clear'


@router.get("/api/owner/content-catalog")
def owner_content_catalog(request: Request, channel_id: Optional[int] = None):
    conn = _get_conn()
    require_owner_or_admin(request, conn, "can_manage_content")
    eff_chan = channel_id if channel_id is not None else -1004454195218
    subjects = [r[0] for r in conn.execute("SELECT DISTINCT subject FROM videos WHERE channel_id=? ORDER BY subject", (eff_chan,)).fetchall()]
    chapters = [
        {"subject": r[0], "chapter": r[1], "count": r[2]}
        for r in conn.execute("SELECT subject, chapter, COUNT(*) FROM videos WHERE channel_id=? GROUP BY subject, chapter ORDER BY subject, chapter", (eff_chan,)).fetchall()
    ]
    items = [
        dict(r)
        for r in conn.execute(
            "SELECT message_id, resolved_filename, subject, chapter, mime_type FROM videos WHERE channel_id=? ORDER BY subject, chapter, sequence_index, message_id",
            (eff_chan,),
        ).fetchall()
    ]
    html_quizzes = [
        dict(r)
        for r in conn.execute(
            "SELECT message_id, quiz_label, subject, chapter, matched_video_message_id FROM html_quizzes WHERE channel_id=? ORDER BY subject, chapter, lec_num, quiz_num",
            (eff_chan,),
        ).fetchall()
    ]
    cbt_docs = [
        dict(r)
        for r in conn.execute("SELECT doc_id, title, total_questions FROM cbt_documents ORDER BY doc_id DESC").fetchall()
    ]
    return {
        "status": "success",
        "channel_id": eff_chan,
        "subjects": subjects,
        "chapters": chapters,
        "items": items,
        "html_quizzes": html_quizzes,
        "cbt_docs": cbt_docs,
    }


@router.get("/api/owner/permissions")
def list_permissions(request: Request, scope_type: Optional[str] = None, scope_id: Optional[str] = None):
    conn = _get_conn()
    require_owner_or_admin(request, conn, "can_manage_content")
    sql = "SELECT * FROM content_permissions WHERE 1=1"
    params: List[Any] = []
    if scope_type:
        sql += " AND scope_type = ?"
        params.append(scope_type)
    if scope_id:
        sql += " AND scope_id = ?"
        params.append(scope_id)
    sql += " ORDER BY id DESC LIMIT 500"
    rows = conn.execute(sql, params).fetchall()
    return {"status": "success", "permissions": [dict(r) for r in rows]}


@router.post("/api/owner/permissions")
def set_permission(req: PermissionRuleModel, request: Request):
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn, "can_manage_content")
    if req.scope_type not in ("platform", "batch", "user"):
        raise HTTPException(status_code=400, detail="Invalid scope_type")
    if req.effect not in ("allow", "deny", "clear"):
        raise HTTPException(status_code=400, detail="Invalid effect")

    if req.effect == "clear":
        conn.execute(
            "DELETE FROM content_permissions WHERE scope_type=? AND scope_id=? AND resource_type=? AND resource_key=?",
            (req.scope_type, req.scope_id, req.resource_type, req.resource_key),
        )
    else:
        conn.execute(
            """
            INSERT INTO content_permissions (scope_type, scope_id, resource_type, resource_key, effect, updated_by, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(scope_type, scope_id, resource_type, resource_key) DO UPDATE SET
                effect = excluded.effect,
                updated_by = excluded.updated_by,
                updated_at = excluded.updated_at
            """,
            (req.scope_type, req.scope_id, req.resource_type, req.resource_key, req.effect, actor["id"], _now_iso()),
        )
    conn.commit()
    log_audit(conn, actor, int(req.scope_id) if req.scope_type == "user" and req.scope_id.isdigit() else None, "set_permission", {}, req.model_dump(), _client_ip(request))
    return {"status": "success"}


# ------------------------------------------------------------------
# 6. Audit Logs
# ------------------------------------------------------------------
@router.get("/api/owner/audit-logs")
def get_audit_logs(request: Request, limit: int = Query(100, le=500)):
    conn = _get_conn()
    require_owner_or_admin(request, conn, "can_view_reports")
    rows = conn.execute("SELECT * FROM audit_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return {"status": "success", "logs": [dict(r) for r in rows]}


# ------------------------------------------------------------------
# 7. AI Doubt Solver Config (Super Owner only, masked secret)
# ------------------------------------------------------------------
@router.get("/api/owner/ai-config")
def get_owner_ai_config(request: Request):
    import os
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn)
    if actor.get("role") != "super_owner":
        raise HTTPException(status_code=403, detail="Super Owner access required")
    from core.cbt_ai_solver import get_gemini_api_key, mask_api_key, DEFAULT_GEMINI_MODEL
    key = get_gemini_api_key()
    return {
        "status": "success",
        "configured": bool(key),
        "masked_key": mask_api_key(key),
        "model": os.environ.get("GEMINI_CBT_MODEL", DEFAULT_GEMINI_MODEL),
    }


@router.post("/api/owner/ai-config")
async def save_owner_ai_config(request: Request):
    import os
    from pathlib import Path
    conn = _get_conn()
    actor = require_owner_or_admin(request, conn)
    if actor.get("role") != "super_owner":
        raise HTTPException(status_code=403, detail="Super Owner access required")
    body = await request.json()
    new_key = (body.get("api_key") or "").strip()
    new_model = (body.get("model") or "gemini-3.5-flash-lite").strip()

    from core.cbt_ai_solver import get_gemini_api_key, mask_api_key
    if new_key:
        os.environ["GEMINI_API_KEY"] = new_key
    os.environ["GEMINI_CBT_MODEL"] = new_model

    env_path = Path("/opt/prahaar_lms/.env") if Path("/opt/prahaar_lms").is_dir() else Path(".env")
    try:
        lines = []
        if env_path.is_file():
            lines = [
                ln for ln in env_path.read_text(encoding="utf-8", errors="ignore").splitlines()
                if not ln.startswith("GEMINI_API_KEY=") and not ln.startswith("GEMINI_CBT_MODEL=")
            ]
        final_key = new_key or get_gemini_api_key()
        if final_key:
            lines.append(f"GEMINI_API_KEY={final_key}")
        lines.append(f"GEMINI_CBT_MODEL={new_model}")
        env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        try:
            os.chmod(env_path, 0o600)
        except Exception:
            pass
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to persist AI config: {e}")

    log_audit(conn, actor["id"], "update_ai_config", "system", "gemini", {"model": new_model, "key_updated": bool(new_key)})
    conn.commit()
    return {
        "status": "success",
        "configured": bool(get_gemini_api_key()),
        "masked_key": mask_api_key(get_gemini_api_key()),
        "model": new_model,
    }

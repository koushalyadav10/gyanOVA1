"""
Authentication Routes (Mobile + Password ONLY, No OTP, No Public Signup, No Forgot Password)
for Prahaar 4.0 Multi-User Platform.
"""

import sqlite3
import datetime
from pathlib import Path
from typing import Optional
from fastapi import APIRouter, Request, Response, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from core.auth_security import (
    COOKIE_NAME,
    normalize_mobile,
    verify_password,
    check_login_rate_limit,
    record_login_failure,
    clear_login_failures,
    create_user_session,
    authenticate_request,
    _is_within_access_window,
    _now_iso,
)

router = APIRouter()
TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def _get_conn() -> sqlite3.Connection:
    from web.server import get_db
    conn = get_db()._get_connection()
    conn.row_factory = sqlite3.Row
    return conn


class LoginModel(BaseModel):
    mobile: str
    password: str
    force_replace: bool = False
    replace_session_id: Optional[str] = None


@router.get("/login", response_class=HTMLResponse)
def login_page():
    f = TEMPLATES_DIR / "login.html"
    if not f.exists():
        return HTMLResponse("<h2>Login page missing</h2>", status_code=404)
    return HTMLResponse(f.read_text(encoding="utf-8"), headers={"Cache-Control": "no-cache, no-store, must-revalidate"})


@router.post("/api/auth/login")
def api_login(req: LoginModel, request: Request, response: Response):
    mobile = normalize_mobile(req.mobile)
    if not mobile or len(mobile) < 6:
        raise HTTPException(status_code=400, detail="Enter a valid registered mobile number.")

    client_ip = request.client.host if request.client else "unknown"
    check_login_rate_limit(client_ip, mobile)

    conn = _get_conn()
    user_row = conn.execute("SELECT * FROM users WHERE mobile = ? LIMIT 1", (mobile,)).fetchone()
    if not user_row or not verify_password(req.password, user_row["password_hash"]):
        record_login_failure(client_ip, mobile)
        raise HTTPException(status_code=401, detail="Invalid mobile number or password.")

    if user_row["status"] != "active":
        raise HTTPException(status_code=403, detail=f"Account is {user_row['status']}. Contact the platform owner.")

    ok_win, win_msg = _is_within_access_window(user_row)
    if not ok_win:
        raise HTTPException(status_code=403, detail=win_msg)

    # Enforce max 2 concurrent active sessions (e.g., 1 Mobile + 1 Laptop) for students,
    # with interactive confirmation to replace an older device session.
    if user_row["role"] == "student":
        now_iso = _now_iso()
        active_rows = conn.execute(
            """
            SELECT session_id, device_category, browser, last_active_at, created_at
            FROM user_sessions
            WHERE user_id = ? AND is_revoked = 0 AND session_version = ? AND expires_at > ?
            ORDER BY last_active_at ASC, created_at ASC
            """,
            (user_row["id"], user_row["session_version"], now_iso),
        ).fetchall()
        if len(active_rows) >= 2:
            if not req.force_replace:
                return JSONResponse(
                    status_code=409,
                    content={
                        "code": "DEVICE_LIMIT_REACHED",
                        "detail": "You are already logged in on 2 devices. Do you want to login on this device and logout from an older device?",
                        "active_devices": [
                            {
                                "session_id": r["session_id"],
                                "device_category": r["device_category"] or "Device",
                                "browser": r["browser"] or "Browser",
                                "last_active_at": r["last_active_at"] or r["created_at"] or "",
                            }
                            for r in active_rows
                        ],
                    },
                )
            # Revoke selected session (or oldest active sessions so new login leaves <= 2 active)
            valid_ids = [r["session_id"] for r in active_rows]
            to_revoke = []
            if req.replace_session_id and req.replace_session_id in valid_ids:
                to_revoke.append(req.replace_session_id)
            else:
                to_revoke.append(valid_ids[0])
            remaining = len(valid_ids) - len(to_revoke)
            for sid in valid_ids:
                if remaining < 2:
                    break
                if sid not in to_revoke:
                    to_revoke.append(sid)
                    remaining -= 1
            for sid in to_revoke:
                conn.execute("UPDATE user_sessions SET is_revoked = 1 WHERE session_id = ? AND user_id = ?", (sid, user_row["id"]))
            conn.commit()

    clear_login_failures(client_ip, mobile)
    token = create_user_session(conn, user_row, request, response)

    # Record login activity event
    conn.execute(
        """
        INSERT INTO user_activity_events (user_id, event_type, resource_type, resource_id, title, created_at)
        VALUES (?, 'login', 'session', ?, 'User Logged In', ?)
        """,
        (user_row["id"], user_row["mobile"], _now_iso()),
    )
    conn.commit()

    return {
        "status": "success",
        "token": token,
        "user": {
            "id": user_row["id"],
            "student_code": user_row["student_code"],
            "name": user_row["name"],
            "mobile": user_row["mobile"],
            "role": user_row["role"],
            "course_name": user_row["course_name"],
            "batch_id": user_row["batch_id"],
        },
    }


@router.post("/api/auth/logout")
def api_logout(request: Request, response: Response):
    conn = _get_conn()
    user = authenticate_request(request, conn)
    if user and user.get("session_id"):
        conn.execute("UPDATE user_sessions SET is_revoked = 1 WHERE session_id = ?", (user["session_id"],))
        conn.commit()
    response.delete_cookie(COOKIE_NAME, path="/")
    return {"status": "success"}


@router.get("/api/auth/me")
def api_me(request: Request):
    conn = _get_conn()
    user = authenticate_request(request, conn)
    if not user:
        raise HTTPException(status_code=401, detail="Not authenticated")
    batch_name = ""
    if user.get("batch_id"):
        b = conn.execute("SELECT name FROM batches WHERE id = ?", (user["batch_id"],)).fetchone()
        if b:
            batch_name = b["name"]
    return {
        "status": "success",
        "user": {
            **user,
            "batch_name": batch_name,
        },
    }

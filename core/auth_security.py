"""
Authentication, Argon2id Password Hashing, Session Revocation, Rate Limiting,
and Audit Logging for Prahaar 4.0 Multi-User Platform.
"""

import os
import re
import hmac
import json
import time
import base64
import hashlib
import secrets
import sqlite3
import datetime
import threading
from pathlib import Path
from typing import Optional, Dict, Any, Tuple
from fastapi import Request, HTTPException, Response

try:
    from argon2 import PasswordHasher, Type as Argon2Type
    from argon2.exceptions import VerifyMismatchError
    _ARGON2_HASHER = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2, type=Argon2Type.ID)
except Exception:
    _ARGON2_HASHER = None
    VerifyMismatchError = Exception

from config.settings import DATA_DIR

COOKIE_NAME = "prahaar_session"
OWNER_SESSION_TTL_HOURS = 24 * 7   # 7 days for Owner/Admin unless manually logged out
STUDENT_SESSION_TTL_HOURS = 24     # 1 day for Students

_SECRET_CACHE: Optional[bytes] = None
_SECRET_LOCK = threading.Lock()
_LAST_ACTIVE_TOUCH: Dict[str, float] = {}

# Sliding-window login rate limiter: key -> list of failed timestamps
_LOGIN_FAILS: Dict[str, list] = {}
_RATE_LOCK = threading.Lock()
MAX_LOGIN_ATTEMPTS = 8
RATE_WINDOW_SECS = 300


def get_auth_secret() -> bytes:
    """Returns HMAC signing secret from env or persistent local secret file (0600)."""
    global _SECRET_CACHE
    with _SECRET_LOCK:
        if _SECRET_CACHE is not None:
            return _SECRET_CACHE
        env_sec = os.getenv("PRAHAAR_AUTH_SECRET", "").strip()
        if env_sec and len(env_sec) >= 32:
            _SECRET_CACHE = env_sec.encode("utf-8")
            return _SECRET_CACHE
        sec_file = DATA_DIR / ".auth_secret"
        if sec_file.exists():
            raw = sec_file.read_text(encoding="utf-8").strip()
            if len(raw) >= 32:
                _SECRET_CACHE = raw.encode("utf-8")
                return _SECRET_CACHE
        generated = secrets.token_hex(32)
        sec_file.parent.mkdir(parents=True, exist_ok=True)
        sec_file.write_text(generated, encoding="utf-8")
        try:
            os.chmod(sec_file, 0o600)
        except Exception:
            pass
        _SECRET_CACHE = generated.encode("utf-8")
        return _SECRET_CACHE


def normalize_mobile(mobile: str) -> str:
    """Normalizes mobile number to digits (strips +91 / leading 0 for 10-digit Indian numbers)."""
    digits = re.sub(r"\D", "", str(mobile or ""))
    if len(digits) == 12 and digits.startswith("91"):
        digits = digits[2:]
    elif len(digits) == 11 and digits.startswith("0"):
        digits = digits[1:]
    return digits


def hash_password(password: str) -> str:
    """Hashes password using Argon2id (or scrypt fallback if argon2-cffi unavailable)."""
    if not password or len(password) < 4:
        raise ValueError("Password must be at least 4 characters.")
    if _ARGON2_HASHER is not None:
        return _ARGON2_HASHER.hash(password)
    salt = secrets.token_bytes(16)
    dk = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
    return "scrypt$" + base64.b64encode(salt).decode("ascii") + "$" + base64.b64encode(dk).decode("ascii")


def verify_password(password: str, stored_hash: str) -> bool:
    """Verifies password against Argon2id or scrypt hash."""
    if not password or not stored_hash:
        return False
    if stored_hash.startswith("$argon2") and _ARGON2_HASHER is not None:
        try:
            return _ARGON2_HASHER.verify(stored_hash, password)
        except Exception:
            return False
    if stored_hash.startswith("scrypt$"):
        try:
            _, salt_b64, dk_b64 = stored_hash.split("$", 2)
            salt = base64.b64decode(salt_b64)
            expected = base64.b64decode(dk_b64)
            actual = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=16384, r=8, p=1, dklen=32)
            return hmac.compare_digest(actual, expected)
        except Exception:
            return False
    return False


def sign_session_token(session_id: str, user_id: int, session_version: int, exp_ts: int) -> str:
    payload = f"{session_id}.{user_id}.{session_version}.{exp_ts}"
    sig = hmac.new(get_auth_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    raw = f"{payload}.{sig}".encode("utf-8")
    return base64.urlsafe_b64encode(raw).decode("ascii")


def verify_session_token(token: str) -> Optional[Tuple[str, int, int, int]]:
    try:
        raw = base64.urlsafe_b64decode(token.encode("ascii")).decode("utf-8")
        session_id, uid_s, sv_s, exp_s, sig = raw.rsplit(".", 4)
        payload = f"{session_id}.{uid_s}.{sv_s}.{exp_s}"
        expected_sig = hmac.new(get_auth_secret(), payload.encode("utf-8"), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(sig, expected_sig):
            return None
        exp_ts = int(exp_s)
        if time.time() > exp_ts:
            return None
        return session_id, int(uid_s), int(sv_s), exp_ts
    except Exception:
        return None


def parse_device_info(user_agent: str) -> Tuple[str, str]:
    ua = (user_agent or "").lower()
    if any(k in ua for k in ("iphone", "android", "mobile")):
        device = "Mobile"
    elif any(k in ua for k in ("ipad", "tablet")):
        device = "Tablet"
    else:
        device = "Desktop"

    if "edg" in ua:
        browser = "Edge"
    elif "chrome" in ua and "chromium" not in ua:
        browser = "Chrome"
    elif "firefox" in ua:
        browser = "Firefox"
    elif "safari" in ua:
        browser = "Safari"
    else:
        browser = "Browser"
    return device, browser


def check_login_rate_limit(client_ip: str, mobile: str) -> None:
    now = time.time()
    cutoff = now - RATE_WINDOW_SECS
    with _RATE_LOCK:
        for key in (f"ip:{client_ip}", f"mob:{mobile}"):
            hist = [t for t in _LOGIN_FAILS.get(key, []) if t > cutoff]
            _LOGIN_FAILS[key] = hist
            if len(hist) >= MAX_LOGIN_ATTEMPTS:
                raise HTTPException(
                    status_code=429,
                    detail="Too many failed login attempts. Please wait 5 minutes or contact the platform owner.",
                )


def record_login_failure(client_ip: str, mobile: str) -> None:
    now = time.time()
    with _RATE_LOCK:
        for key in (f"ip:{client_ip}", f"mob:{mobile}"):
            _LOGIN_FAILS.setdefault(key, []).append(now)


def clear_login_failures(client_ip: str, mobile: str) -> None:
    with _RATE_LOCK:
        _LOGIN_FAILS.pop(f"mob:{mobile}", None)


def _now_iso() -> str:
    return datetime.datetime.now(datetime.timezone.utc).isoformat()


def _is_within_access_window(user_row: sqlite3.Row) -> Tuple[bool, str]:
    now_iso = _now_iso()
    start_at = (user_row["access_start_at"] or "").strip()
    expires_at = (user_row["access_expires_at"] or "").strip()
    if start_at and now_iso < start_at:
        return False, "Account access has not started yet."
    if expires_at and now_iso > expires_at:
        return False, "Account access has expired. Contact the platform owner."
    return True, ""


def create_user_session(
    conn: sqlite3.Connection,
    user_row: sqlite3.Row,
    request: Request,
    response: Response,
) -> str:
    session_id = secrets.token_urlsafe(24)
    now = datetime.datetime.now(datetime.timezone.utc)
    now_iso = now.isoformat()
    ttl_hours = OWNER_SESSION_TTL_HOURS if user_row["role"] in ("super_owner", "sub_admin") else STUDENT_SESSION_TTL_HOURS
    exp = now + datetime.timedelta(hours=ttl_hours)
    exp_iso = exp.isoformat()
    exp_ts = int(exp.timestamp())

    ua = request.headers.get("user-agent", "")
    device, browser = parse_device_info(ua)
    ip = request.client.host if request.client else ""

    conn.execute(
        """
        INSERT INTO user_sessions (
            session_id, user_id, session_version, device_category, browser,
            user_agent, ip_address, is_revoked, created_at, last_active_at, expires_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
        """,
        (
            session_id,
            user_row["id"],
            user_row["session_version"],
            device,
            browser,
            ua[:300],
            ip,
            now_iso,
            now_iso,
            exp_iso,
        ),
    )
    conn.execute(
        "UPDATE users SET last_login_at = ?, last_activity_at = ?, updated_at = ? WHERE id = ?",
        (now_iso, now_iso, now_iso, user_row["id"]),
    )
    conn.commit()

    token = sign_session_token(session_id, user_row["id"], user_row["session_version"], exp_ts)
    is_https = request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        secure=is_https,
        samesite="lax",
        max_age=ttl_hours * 3600,
        path="/",
    )
    return token


def revoke_all_user_sessions(conn: sqlite3.Connection, user_id: int) -> None:
    """Increments session_version and marks all user_sessions revoked for instant global logout."""
    now_iso = _now_iso()
    conn.execute(
        "UPDATE users SET session_version = session_version + 1, updated_at = ? WHERE id = ?",
        (now_iso, user_id),
    )
    conn.execute("UPDATE user_sessions SET is_revoked = 1 WHERE user_id = ?", (user_id,))
    conn.commit()


def authenticate_request(request: Request, conn: sqlite3.Connection) -> Optional[Dict[str, Any]]:
    """
    Validates session cookie or Authorization Bearer token against DB user status,
    access window, session_version, and user_sessions.is_revoked.
    Returns user dict or None.
    """
    token = request.cookies.get(COOKIE_NAME)
    if not token:
        auth_hdr = request.headers.get("authorization", "")
        if auth_hdr.lower().startswith("bearer "):
            token = auth_hdr[7:].strip()
    if not token:
        return None

    parsed = verify_session_token(token)
    if not parsed:
        return None
    session_id, user_id, token_sv, _ = parsed

    conn.row_factory = sqlite3.Row
    u = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
    if not u:
        return None
    if u["status"] != "active":
        return None
    if int(u["session_version"]) != int(token_sv):
        return None
    ok_win, _ = _is_within_access_window(u)
    if not ok_win:
        return None

    s = conn.execute(
        "SELECT is_revoked, expires_at, session_version FROM user_sessions WHERE session_id = ? AND user_id = ?",
        (session_id, user_id),
    ).fetchone()
    if not s or int(s["is_revoked"]) == 1:
        return None
    if int(s["session_version"]) != int(u["session_version"]):
        return None
    if s["expires_at"] and _now_iso() > s["expires_at"]:
        return None

    # Throttled last_active_at touch (every 60s) to avoid SQLite write contention during video Range bursts
    now_ts = time.time()
    if now_ts - _LAST_ACTIVE_TOUCH.get(session_id, 0.0) >= 60.0:
        _LAST_ACTIVE_TOUCH[session_id] = now_ts
        now_iso = _now_iso()
        try:
            conn.execute("UPDATE user_sessions SET last_active_at = ? WHERE session_id = ?", (now_iso, session_id))
            conn.execute("UPDATE users SET last_activity_at = ? WHERE id = ?", (now_iso, user_id))
            conn.commit()
        except Exception:
            pass

    sub_perms = {}
    if u["role"] == "sub_admin":
        sp = conn.execute("SELECT permissions_json FROM subadmin_permissions WHERE user_id = ?", (user_id,)).fetchone()
        if sp:
            try:
                sub_perms = json.loads(sp["permissions_json"] or "{}")
            except Exception:
                sub_perms = {}

    return {
        "id": u["id"],
        "student_code": u["student_code"],
        "name": u["name"],
        "mobile": u["mobile"],
        "email": u["email"],
        "role": u["role"],
        "course_name": u["course_name"],
        "batch_id": u["batch_id"],
        "status": u["status"],
        "access_start_at": u["access_start_at"],
        "access_expires_at": u["access_expires_at"],
        "session_id": session_id,
        "session_version": u["session_version"],
        "subadmin_permissions": sub_perms,
    }


def require_user(request: Request, conn: sqlite3.Connection) -> Dict[str, Any]:
    user = authenticate_request(request, conn)
    if not user:
        raise HTTPException(status_code=401, detail="Authentication required")
    return user


def require_owner_or_admin(request: Request, conn: sqlite3.Connection, required_perm: Optional[str] = None) -> Dict[str, Any]:
    user = require_user(request, conn)
    if user["role"] == "super_owner":
        return user
    if user["role"] == "sub_admin":
        if not required_perm or user.get("subadmin_permissions", {}).get(required_perm) is True:
            return user
        raise HTTPException(status_code=403, detail=f"Missing sub-admin permission: {required_perm}")
    raise HTTPException(status_code=403, detail="Owner access required")


def log_audit(
    conn: sqlite3.Connection,
    actor: Optional[Dict[str, Any]],
    target_user_id: Optional[int],
    operation: str,
    before_obj: Any = None,
    after_obj: Any = None,
    ip_address: str = "",
) -> None:
    conn.execute(
        """
        INSERT INTO audit_logs (
            actor_user_id, actor_name, target_user_id, operation,
            before_json, after_json, ip_address, created_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            actor["id"] if actor else None,
            actor["name"] if actor else "system",
            target_user_id,
            operation,
            json.dumps(before_obj or {}, ensure_ascii=False, default=str),
            json.dumps(after_obj or {}, ensure_ascii=False, default=str),
            ip_address,
            _now_iso(),
        ),
    )
    conn.commit()


def ensure_owner_account(conn: sqlite3.Connection) -> None:
    """Ensures at least one super_owner exists on startup."""
    row = conn.execute("SELECT id FROM users WHERE role = 'super_owner' LIMIT 1").fetchone()
    if row:
        return
    owner_mobile = normalize_mobile(os.getenv("PRAHAAR_OWNER_MOBILE", "9999999999"))
    owner_pass = os.getenv("PRAHAAR_OWNER_PASSWORD", "").strip()
    generated = False
    if not owner_pass:
        owner_pass = secrets.token_urlsafe(12)
        generated = True

    now_iso = _now_iso()
    conn.execute(
        """
        INSERT INTO users (
            student_code, name, mobile, email, password_hash, role,
            course_name, batch_id, status, session_version, created_at, updated_at
        ) VALUES ('OWNER-01', 'Platform Owner', ?, '', ?, 'super_owner', 'Prahaar 4.0', 1, 'active', 1, ?, ?)
        """,
        (owner_mobile, hash_password(owner_pass), now_iso, now_iso),
    )
    conn.commit()

    if generated:
        boot_file = DATA_DIR / ".owner_bootstrap"
        boot_file.write_text(f"mobile={owner_mobile}\npassword={owner_pass}\n", encoding="utf-8")
        try:
            os.chmod(boot_file, 0o600)
        except Exception:
            pass

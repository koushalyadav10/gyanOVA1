"""
Hybrid RBAC + Resource-Level Content Permissions & Overrides Engine for Prahaar 4.0.
Precedence:
  1. Super Owner -> Always allowed
  2. Individual Student Override (item -> chapter -> subject -> course)
  3. Batch Permission (item -> chapter -> subject -> course)
  4. Platform-wide Visibility (item -> chapter -> subject -> course)
"""

import sqlite3
from typing import Dict, Any, List, Optional, Tuple


def _load_perm_map(conn: sqlite3.Connection, scope_type: str, scope_id: str) -> Dict[Tuple[str, str], str]:
    rows = conn.execute(
        "SELECT resource_type, resource_key, effect FROM content_permissions WHERE scope_type = ? AND scope_id = ?",
        (scope_type, str(scope_id)),
    ).fetchall()
    return {(r[0], r[1]): r[2] for r in rows}


def check_content_access(
    conn: sqlite3.Connection,
    user: Dict[str, Any],
    resource_type: str,
    resource_key: str,
    subject: str = "",
    chapter: str = "",
    course: str = "Prahaar 4.0",
) -> bool:
    """Evaluates whether `user` is permitted to access the given resource."""
    role = user.get("role", "student")
    if role == "super_owner":
        return True

    user_id = str(user.get("id", ""))
    batch_id = str(user.get("batch_id") or "")

    user_map = _load_perm_map(conn, "user", user_id) if user_id else {}
    batch_map = _load_perm_map(conn, "batch", batch_id) if batch_id else {}
    plat_map = _load_perm_map(conn, "platform", "all")

    chap_key = f"{subject}::{chapter}" if (subject and chapter) else chapter
    checks = [
        (resource_type, str(resource_key)),
    ]
    if chap_key:
        checks.append(("chapter", chap_key))
    if subject:
        checks.append(("subject", subject))
    if course:
        checks.append(("course", course))

    # 1. Individual student override (highest precedence)
    for rtype, rkey in checks:
        eff = user_map.get((rtype, rkey))
        if eff == "deny":
            return False
        if eff == "allow":
            return True

    # 2. Batch permissions
    if batch_map:
        for rtype, rkey in checks:
            eff = batch_map.get((rtype, rkey))
            if eff == "deny":
                return False
            if eff == "allow":
                return True

        # If batch defines explicit allow-list on subject/chapter/course, deny unlisted items
        has_allow_rules = any(v == "allow" for v in batch_map.values())
        if has_allow_rules:
            return False

    # 3. Platform-wide hiding
    for rtype, rkey in checks:
        if plat_map.get((rtype, rkey)) == "deny":
            return False

    return True


def filter_items_for_user(conn: sqlite3.Connection, user: Dict[str, Any], items: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Filters an `/api/items` list according to RBAC + batch/student/platform content permissions."""
    if user.get("role") == "super_owner":
        return items

    user_id = str(user.get("id", ""))
    batch_id = str(user.get("batch_id") or "")
    user_map = _load_perm_map(conn, "user", user_id) if user_id else {}
    batch_map = _load_perm_map(conn, "batch", batch_id) if batch_id else {}
    plat_map = _load_perm_map(conn, "platform", "all")
    batch_has_allows = any(v == "allow" for v in batch_map.values())

    filtered = []
    for it in items:
        rtype = "pdf" if it.get("is_pdf") else "video"
        rkey = str(it.get("message_id"))
        subj = it.get("subject") or ""
        chap = it.get("chapter") or ""
        chap_key = f"{subj}::{chap}" if (subj and chap) else chap
        checks = [(rtype, rkey)]
        if chap_key:
            checks.append(("chapter", chap_key))
        if subj:
            checks.append(("subject", subj))
        checks.append(("course", "Prahaar 4.0"))

        decision: Optional[bool] = None
        for rt, rk in checks:
            eff = user_map.get((rt, rk))
            if eff == "deny":
                decision = False
                break
            if eff == "allow":
                decision = True
                break

        if decision is None and batch_map:
            for rt, rk in checks:
                eff = batch_map.get((rt, rk))
                if eff == "deny":
                    decision = False
                    break
                if eff == "allow":
                    decision = True
                    break
            if decision is None and batch_has_allows:
                decision = False

        if decision is None:
            for rt, rk in checks:
                if plat_map.get((rt, rk)) == "deny":
                    decision = False
                    break

        if decision is not False:
            filtered.append(it)

    return filtered

import os
import json
import sqlite3
import tempfile
import datetime
from pathlib import Path
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def multiuser_client():
    tmp_dir = Path(tempfile.mkdtemp(prefix="prahaar_mu_test_"))
    test_db_path = tmp_dir / "test_courses.db"

    os.environ["PRAHAAR_OWNER_MOBILE"] = "9999999999"
    os.environ["PRAHAAR_OWNER_PASSWORD"] = "OwnerSecret#2026"
    os.environ["PRAHAAR_AUTH_SECRET"] = "test_secret_key_for_prahaar_multiuser_acceptance_tests_32bytes"

    from database.db_manager import DatabaseManager
    from database.migrations_v4_multiuser import run_migration_v4
    from core.auth_security import ensure_owner_account
    from core.html_quiz_manager import ensure_html_quiz_tables
    import web.server as srv

    db = DatabaseManager(test_db_path)
    run_migration_v4(test_db_path)
    conn = db._get_connection()
    ensure_owner_account(conn)
    ensure_html_quiz_tables(conn)

    # Seed sample course content: 1 channel, 2 videos, 1 PDF, 1 HTML quiz, 1 local temp video/pdf
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    conn.execute("INSERT OR IGNORE INTO channels (channel_id, title) VALUES (-1004454195218, 'Prahaar 4.0')")
    vid1_file = tmp_dir / "vid1.mp4"
    vid1_file.write_bytes(b"0123456789" * 200)  # 2000 bytes for Range test
    pdf1_file = tmp_dir / "notes1.pdf"
    pdf1_file.write_bytes(b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF")

    conn.execute(
        """
        INSERT OR IGNORE INTO videos (
            channel_id, message_id, message_date, original_filename, resolved_filename,
            mime_type, file_size, duration_seconds, subject, chapter, sequence_index, local_file_path
        ) VALUES
        (-1004454195218, 1001, ?, '01 - Algebra 01.mp4', '01 - Algebra 01.mp4', 'video/mp4', 2000, 1000, 'Mathematics', 'Algebra', 1, ?),
        (-1004454195218, 1002, ?, '02 - Geometry 01.mp4', '02 - Geometry 01.mp4', 'video/mp4', 2000, 1000, 'Mathematics', 'Geometry', 1, ?),
        (-1004454195218, 1003, ?, '01 - Algebra Notes.pdf', '01 - Algebra Notes.pdf', 'application/pdf', 45, 0, 'Mathematics', 'Algebra', 1, ?)
        """,
        (now_iso, str(vid1_file), now_iso, str(vid1_file), now_iso, str(pdf1_file)),
    )
    conn.execute(
        """
        INSERT OR IGNORE INTO html_quizzes (
            channel_id, message_id, message_date, original_filename, subject, chapter,
            quiz_label, lec_num, quiz_num, matched_video_message_id, time_seconds, total_questions, questions_json, created_at
        ) VALUES (-1004454195218, 2001, ?, 'Algebra 01 QUIZ 1.html', 'Mathematics', 'Algebra', 'Algebra 01 QUIZ 1', 1, 1, 1001, 300, 1, ?, ?)
        """,
        (now_iso, json.dumps([{"id": 1, "question_en": "2+2=?", "options": ["3", "4", "5", "6"], "answer": "2", "positive_marks": 1, "negative_marks": 0}]), now_iso),
    )
    conn.commit()

    # Point web.server singleton DB to test DB
    srv.db_manager = db
    srv.app.state._v4_migrated = True

    client = TestClient(srv.app)
    yield client


def test_01_public_routes_blocked_and_no_signup_forgot_pw(multiuser_client):
    c = multiuser_client
    # Unauthenticated API blocked
    assert c.get("/api/items").status_code == 401
    assert c.get("/api/owner/dashboard").status_code == 401
    # Unauthenticated HTML redirects to /login
    r = c.get("/", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/login"
    # Public registration and forgot password do not exist (either 401 from auth guard or 404/405)
    assert c.post("/api/auth/register", json={"mobile": "9111111111", "password": "abc"}).status_code in (401, 404, 405)
    assert c.post("/api/auth/forgot-password", json={"mobile": "9111111111"}).status_code in (401, 404, 405)
    # Login page renders
    assert c.get("/login").status_code == 200


def test_02_owner_creates_students_and_no_otp_login(multiuser_client):
    c = multiuser_client
    # Owner login (mobile + password only, no OTP)
    r = c.post("/api/auth/login", json={"mobile": "9999999999", "password": "OwnerSecret#2026"})
    assert r.status_code == 200
    assert r.json()["user"]["role"] == "super_owner"

    # Owner console renders
    assert c.get("/owner").status_code == 200

    # Create Student A & Student B
    r_a = c.post("/api/owner/students", json={
        "name": "Student Alpha", "mobile": "9876543210", "password": "PassA@123",
        "student_code": "STU-A", "batch_id": 1
    })
    assert r_a.status_code == 200
    uid_a = r_a.json()["user_id"]

    r_b = c.post("/api/owner/students", json={
        "name": "Student Beta", "mobile": "9876543211", "password": "PassB@123",
        "student_code": "STU-B", "batch_id": 1
    })
    assert r_b.status_code == 200

    # Open Student A dashboard in new tab using Owner session
    assert c.get(f"/owner/student/{uid_a}").status_code == 200
    assert c.get(f"/api/owner/students/{uid_a}/detail").status_code == 200

    # CSV & PDF reports work
    csv_r = c.get(f"/api/owner/students/{uid_a}/report?report_type=complete&format=csv")
    assert csv_r.status_code == 200 and "text/csv" in csv_r.headers["content-type"]
    pdf_r = c.get(f"/api/owner/students/{uid_a}/report?report_type=complete&format=pdf")
    assert pdf_r.status_code == 200 and "application/pdf" in pdf_r.headers["content-type"]


def test_03_student_isolation_and_telegram_owner_only(multiuser_client):
    from web.server import app
    c_a = TestClient(app)
    c_b = TestClient(app)

    assert c_a.post("/api/auth/login", json={"mobile": "9876543210", "password": "PassA@123"}).status_code == 200
    assert c_b.post("/api/auth/login", json={"mobile": "9876543211", "password": "PassB@123"}).status_code == 200

    # Students cannot access owner, telegram OTP, or vault APIs
    assert c_a.get("/api/owner/dashboard").status_code == 403
    assert c_a.get("/api/auth/status").status_code == 403
    assert c_a.post("/api/auth/request_otp", json={"phone": "+919876543210"}).status_code == 403
    assert c_a.get("/api/vault/status").status_code == 403
    assert c_a.get("/api/backup/summary").status_code == 403

    # Student A records watch progress (merely opening 5s -> in_progress, NOT completed) & test attempt
    w_res = c_a.post("/api/watch/1001", json={"progress_secs": 5, "duration_seconds": 1000})
    assert w_res.status_code == 200 and w_res.json()["watch_status"] == "in_progress"

    att_res = c_a.post("/api/cbt/attempts", json={
        "pdf_message_id": 2001, "video_message_id": 1001, "quiz_key": "video_quiz::2001",
        "title": "Algebra 01 QUIZ 1", "subject": "Mathematics", "chapter": "Algebra",
        "total_questions": 1, "correct": 1, "wrong": 0, "skipped": 0,
        "score": 1.0, "max_score": 1.0, "accuracy": 100.0, "total_time_secs": 10, "details": []
    })
    assert att_res.status_code == 200

    # Student B must NOT see Student A's watch state or CBT attempts
    st_b = c_b.get("/api/watch_states").json()
    assert 1001 not in st_b["states"] and "1001" not in st_b["states"]
    att_b = c_b.get("/api/cbt/attempts").json()
    assert len(att_b["attempts"]) == 0


def test_04_streaming_range_pdf_html_quizzes_and_permissions(multiuser_client):
    c_owner = multiuser_client
    from web.server import app
    c_a = TestClient(app)
    assert c_a.post("/api/auth/login", json={"mobile": "9876543210", "password": "PassA@123"}).status_code == 200

    # Authorized Range streaming works (206 Partial Content)
    r_range = c_a.get("/api/stream/1001", headers={"Range": "bytes=0-99"})
    assert r_range.status_code == 206 and len(r_range.content) == 100

    # Authorized PDF download works
    assert c_a.get("/api/pdf/1003").status_code == 200

    # Authorized HTML Quiz works
    assert c_a.get("/api/quiz/video/1001").status_code == 200
    assert c_a.get("/api/quiz/chapter?subject=Mathematics&chapter=Algebra").status_code == 200
    assert c_a.get("/quiz/video/1001").status_code == 200

    # Owner hides Video 1002 & PDF 1003 & Chapter Algebra for Student A (individual override)
    uid_a = [s["id"] for s in c_owner.get("/api/owner/students?q=9876543210").json()["students"]][0]
    assert c_owner.post("/api/owner/permissions", json={
        "scope_type": "user", "scope_id": str(uid_a), "resource_type": "video", "resource_key": "1002", "effect": "deny"
    }).status_code == 200
    assert c_owner.post("/api/owner/permissions", json={
        "scope_type": "user", "scope_id": str(uid_a), "resource_type": "pdf", "resource_key": "1003", "effect": "deny"
    }).status_code == 200

    assert c_a.get("/api/stream/1002", headers={"Range": "bytes=0-99"}).status_code == 403
    assert c_a.get("/api/pdf/1003").status_code == 403
    items_a = [x["message_id"] for x in c_a.get("/api/items").json()]
    assert 1002 not in items_a and 1003 not in items_a

    # Clear overrides
    c_owner.post("/api/owner/permissions", json={
        "scope_type": "user", "scope_id": str(uid_a), "resource_type": "video", "resource_key": "1002", "effect": "clear"
    })
    c_owner.post("/api/owner/permissions", json={
        "scope_type": "user", "scope_id": str(uid_a), "resource_type": "pdf", "resource_key": "1003", "effect": "clear"
    })


def test_05_password_reset_suspend_revoke_and_expiry_immediate_invalidation(multiuser_client):
    c_owner = multiuser_client
    from web.server import app
    uid_a = [s["id"] for s in c_owner.get("/api/owner/students?q=9876543210").json()["students"]][0]
    c_owner.post(f"/api/owner/students/{uid_a}/sessions/revoke-all")
    c_a = TestClient(app)
    assert c_a.post("/api/auth/login", json={"mobile": "9876543210", "password": "PassA@123"}).status_code == 200
    assert c_a.get("/api/items").status_code == 200

    # 1. Owner resets password -> old session invalidated immediately & old password fails
    assert c_owner.post(f"/api/owner/students/{uid_a}/reset-password", json={"new_password": "NewPassA@999"}).status_code == 200
    assert c_a.get("/api/items").status_code == 401
    assert c_a.get("/api/stream/1001", headers={"Range": "bytes=0-9"}).status_code == 401
    assert c_a.post("/api/auth/login", json={"mobile": "9876543210", "password": "PassA@123"}).status_code == 401

    # Login with new password works
    assert c_a.post("/api/auth/login", json={"mobile": "9876543210", "password": "NewPassA@999"}).status_code == 200

    # 2. Suspend immediately invalidates active session & blocks login
    assert c_owner.post(f"/api/owner/students/{uid_a}/suspend").status_code == 200
    assert c_a.get("/api/items").status_code == 401
    assert c_a.post("/api/auth/login", json={"mobile": "9876543210", "password": "NewPassA@999"}).status_code == 403

    # 3. Reactivate allows login again
    assert c_owner.post(f"/api/owner/students/{uid_a}/reactivate").status_code == 200
    assert c_a.post("/api/auth/login", json={"mobile": "9876543210", "password": "NewPassA@999"}).status_code == 200

    # 4. Access expiry in the past blocks access immediately
    past_iso = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=1)).isoformat()
    assert c_owner.patch(f"/api/owner/students/{uid_a}", json={"access_expires_at": past_iso}).status_code == 200
    assert c_a.get("/api/items").status_code == 401
    assert c_a.post("/api/auth/login", json={"mobile": "9876543210", "password": "NewPassA@999"}).status_code == 403

    # Restore expiry & verify audit logs recorded
    c_owner.patch(f"/api/owner/students/{uid_a}", json={"access_expires_at": ""})
    c_owner.post(f"/api/owner/students/{uid_a}/sessions/revoke-all")

    # 5. Enforce max 2 concurrent devices for students (3rd login blocked until logout/revoke)
    c_dev1 = TestClient(app)
    c_dev2 = TestClient(app)
    c_dev3 = TestClient(app)
    assert c_dev1.post("/api/auth/login", json={"mobile": "9876543210", "password": "NewPassA@999"}).status_code == 200
    assert c_dev2.post("/api/auth/login", json={"mobile": "9876543210", "password": "NewPassA@999"}).status_code == 200
    r_dev3 = c_dev3.post("/api/auth/login", json={"mobile": "9876543210", "password": "NewPassA@999"})
    assert r_dev3.status_code == 409
    # Logout device 1 frees a slot so device 3 can log in
    assert c_dev1.post("/api/auth/logout").status_code == 200
    assert c_dev3.post("/api/auth/login", json={"mobile": "9876543210", "password": "NewPassA@999"}).status_code == 200

    logs = c_owner.get("/api/owner/audit-logs?limit=20").json()["logs"]
    ops = {l["operation"] for l in logs}
    assert {"create_student", "reset_password", "suspend_student", "reactivate_student"}.issubset(ops)


def test_06_hierarchical_subject_chapter_video_and_owner_drilldown(multiuser_client):
    c_owner = multiuser_client
    from web.server import app
    uid_a = [s["id"] for s in c_owner.get("/api/owner/students?q=9876543210").json()["students"]][0]
    c_owner.post(f"/api/owner/students/{uid_a}/sessions/revoke-all")

    c_a = TestClient(app)
    assert c_a.post("/api/auth/login", json={"mobile": "9876543210", "password": "NewPassA@999"}).status_code == 200

    # 1. ALL -> only subject cards
    r_sub = c_a.get("/api/subjects")
    assert r_sub.status_code == 200
    subjects = r_sub.json()["subjects"]
    assert len(subjects) == 1 and subjects[0]["subject"] == "Mathematics"
    assert subjects[0]["total_chapters"] == 2 and subjects[0]["total_lectures"] == 2

    # 2. Subject -> only chapter cards
    r_chap = c_a.get("/api/chapters?subject=Mathematics")
    assert r_chap.status_code == 200
    chaps = {c["chapter"]: c for c in r_chap.json()["chapters"]}
    assert set(chaps.keys()) == {"Algebra", "Geometry"}

    # 3. Chapter -> only that chapter's items
    r_items = c_a.get("/api/items?subject=Mathematics&chapter=Algebra")
    assert r_items.status_code == 200
    mids = [i["message_id"] for i in r_items.json()]
    assert 1001 in mids and 1003 in mids and 1002 not in mids

    # 4. Owner Student Dashboard Subject -> Chapter -> Video hierarchy
    r_osum = c_owner.get(f"/api/owner/students/{uid_a}/summary")
    assert r_osum.status_code == 200
    assert "subjects" in r_osum.json() and "video_activity" not in r_osum.json()
    r_ochap = c_owner.get(f"/api/owner/students/{uid_a}/chapters?subject=Mathematics")
    assert r_ochap.status_code == 200 and len(r_ochap.json()["chapters"]) == 2
    r_ovid = c_owner.get(f"/api/owner/students/{uid_a}/videos?subject=Mathematics&chapter=Algebra")
    assert r_ovid.status_code == 200 and len(r_ovid.json()["videos"]) == 1
    assert r_ovid.json()["videos"][0]["title"] == "01 - Algebra 01.mp4"


def test_07_device_limit_confirmation_and_replacement(multiuser_client):
    c_owner = multiuser_client
    from web.server import app
    assert c_owner.post("/api/auth/login", json={"mobile": "9999999999", "password": "OwnerSecret#2026"}).status_code == 200

    # Create a fresh student for 2-device replacement test
    r_new = c_owner.post(
        "/api/owner/students",
        json={"name": "Device Test Student", "mobile": "9111222333", "password": "DevPass#123", "batch_id": 1},
    )
    assert r_new.status_code == 200

    # Device 1 & Device 2 login cleanly
    d1 = TestClient(app)
    d2 = TestClient(app)
    d3 = TestClient(app)
    assert d1.post("/api/auth/login", json={"mobile": "9111222333", "password": "DevPass#123"}).status_code == 200
    assert d2.post("/api/auth/login", json={"mobile": "9111222333", "password": "DevPass#123"}).status_code == 200

    # Device 3 without force_replace -> 409 DEVICE_LIMIT_REACHED with 2 active devices
    r_d3 = d3.post("/api/auth/login", json={"mobile": "9111222333", "password": "DevPass#123"})
    assert r_d3.status_code == 409
    body = r_d3.json()
    assert body["code"] == "DEVICE_LIMIT_REACHED"
    assert len(body["active_devices"]) == 2
    first_sid = body["active_devices"][0]["session_id"]

    # Cancel scenario: Device 1 and Device 2 remain active
    assert d1.get("/api/auth/me").status_code == 200
    assert d2.get("/api/auth/me").status_code == 200

    # Confirm replacement: Device 3 replaces Device 1
    r_d3_force = d3.post(
        "/api/auth/login",
        json={"mobile": "9111222333", "password": "DevPass#123", "force_replace": True, "replace_session_id": first_sid},
    )
    assert r_d3_force.status_code == 200

    # Device 1 is immediately logged out (401), while Device 2 and Device 3 remain active (200)
    assert d1.get("/api/auth/me").status_code == 401
    assert d2.get("/api/auth/me").status_code == 200
    assert d3.get("/api/auth/me").status_code == 200


def test_08_multibatch_history_streak_and_batch_rbac(multiuser_client):
    c_owner = multiuser_client
    from web.server import app, get_db, PRAHAAR_4_CHANNEL_ID, SELECTION_3_CHANNEL_ID
    assert c_owner.post("/api/auth/login", json={"mobile": "9999999999", "password": "OwnerSecret#2026"}).status_code == 200

    # Seed overlapping message_id = 1001 in Selection 3.0 channel
    db = get_db()
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    with sqlite3.connect(str(db.db_path)) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO channels (channel_id, title) VALUES (?, 'Selection 3.0')
            """,
            (SELECTION_3_CHANNEL_ID,),
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO videos (
                channel_id, message_id, message_date, original_filename, resolved_filename,
                mime_type, file_size, duration_seconds, subject, chapter, sequence_index
            ) VALUES (?, 1001, ?, 'sel3_alg.mp4', '01 - Selection3 Algebra.mp4', 'video/mp4', 500000, 1200, 'Mathematics', 'Algebra', 1)
            """,
            (SELECTION_3_CHANNEL_ID, now_iso),
        )
        conn.commit()

    # 1. Owner creates a Selection 3.0 Only student
    r_create = c_owner.post(
        "/api/owner/students",
        json={
            "name": "Sel3 Student",
            "mobile": "9222333444",
            "password": "SelPass#123",
            "batch_id": 1,
            "allowed_batches": "selection3",
        },
    )
    assert r_create.status_code == 200
    sel_uid = r_create.json()["user_id"]

    c_stu = TestClient(app)
    assert c_stu.post("/api/auth/login", json={"mobile": "9222333444", "password": "SelPass#123"}).status_code == 200

    # Student only sees Selection 3.0 in /api/batches/available and gets 403 on Prahaar 4.0
    r_batches = c_stu.get("/api/batches/available")
    assert r_batches.status_code == 200
    keys = [b["key"] for b in r_batches.json()["batches"]]
    assert keys == ["selection3"]
    assert c_stu.get(f"/api/items?channel_id={PRAHAAR_4_CHANNEL_ID}").status_code == 403
    assert c_stu.get(f"/api/items?channel_id={SELECTION_3_CHANNEL_ID}").status_code == 200

    # 2. Student opens & watches overlapping message_id=1001 in Selection 3.0
    r_open = c_stu.post(f"/api/history/log_open/1001?channel_id={SELECTION_3_CHANNEL_ID}")
    assert r_open.status_code == 200
    r_prog = c_stu.post(
        "/api/watch/1001",
        json={"progress_secs": 360, "duration_seconds": 1200, "channel_id": SELECTION_3_CHANNEL_ID},
    )
    assert r_prog.status_code == 200

    # History in Selection 3.0 contains it; Prahaar 4.0 history remains empty
    r_hist_s = c_stu.get(f"/api/history?channel_id={SELECTION_3_CHANNEL_ID}")
    assert r_hist_s.status_code == 200
    assert any(h["message_id"] == 1001 and h["channel_id"] == SELECTION_3_CHANNEL_ID for h in r_hist_s.json()["history"])
    r_hist_p = c_stu.get(f"/api/history?channel_id={PRAHAAR_4_CHANNEL_ID}")
    assert r_hist_p.status_code == 200
    assert len(r_hist_p.json()["history"]) == 0

    # 3. Per-user streak & analytics isolation (fresh user has 0 streak / 0 watched, sel_uid has 1-day streak)
    r_streak_s = c_stu.get("/api/stats/streak")
    assert r_streak_s.status_code == 200
    assert r_streak_s.json()["suggested_streak_days"] >= 1

    r_ana_s = c_stu.get(f"/api/analytics/summary?channel_id={SELECTION_3_CHANNEL_ID}")
    assert r_ana_s.status_code == 200
    assert r_ana_s.json()["streak_days"] >= 1

    # 4. Owner updates student to Both Batches -> now Prahaar 4.0 is also accessible
    assert c_owner.patch(f"/api/owner/students/{sel_uid}", json={"allowed_batches": "both"}).status_code == 200
    r_batches2 = c_stu.get("/api/batches/available")
    assert sorted(b["key"] for b in r_batches2.json()["batches"]) == ["prahaar4", "selection3"]
    assert c_stu.get(f"/api/items?channel_id={PRAHAAR_4_CHANNEL_ID}").status_code == 200


def test_09_cbt_multibatch_and_full_rbac_matrix(multiuser_client):
    c_owner = multiuser_client
    from web.server import app, get_db, PRAHAAR_4_CHANNEL_ID, SELECTION_3_CHANNEL_ID
    assert c_owner.post("/api/auth/login", json={"mobile": "9999999999", "password": "OwnerSecret#2026"}).status_code == 200

    # Seed Selection 3.0 Reasoning (Maths Mania) video & local PDF
    db = get_db()
    now_iso = datetime.datetime.now(datetime.timezone.utc).isoformat()
    tmp_pdf = Path(tempfile.mkdtemp(prefix="prahaar_cbt_")) / "mm_notes.pdf"
    tmp_pdf.write_bytes(b"%PDF-1.4\n1 0 obj<<>>endobj\ntrailer<<>>\n%%EOF")
    with sqlite3.connect(str(db.db_path)) as conn:
        conn.execute(
            """
            INSERT OR IGNORE INTO videos (
                channel_id, message_id, message_date, original_filename, resolved_filename,
                mime_type, file_size, duration_seconds, subject, chapter, sequence_index,
                local_file_path, source_channel_id
            ) VALUES (?, 2985, ?, 'Statement_Notes.pdf', '04 - Statement & Conclusion Annotated File.pdf',
                      'application/pdf', 45, 0, 'Reasoning', 'Foundation', 4, ?, -1003506586961)
            """,
            (SELECTION_3_CHANNEL_ID, now_iso, str(tmp_pdf)),
        )
        conn.commit()

    # Create a fresh Prahaar-only student -> must be blocked (403) from Selection 3.0 CBT & PDF
    r_p = c_owner.post(
        "/api/owner/students",
        json={"name": "Prahaar CBT Stu", "mobile": "9333444555", "password": "PraPass#123", "batch_id": 1, "allowed_batches": "prahaar4"},
    )
    assert r_p.status_code == 200
    c_prahaar = TestClient(app)
    assert c_prahaar.post("/api/auth/login", json={"mobile": "9333444555", "password": "PraPass#123"}).status_code == 200
    assert c_prahaar.get(f"/api/cbt/pdf/2985?async_mode=true&channel_id={SELECTION_3_CHANNEL_ID}").status_code == 403
    assert c_prahaar.get(f"/api/pdf/2985?channel_id={SELECTION_3_CHANNEL_ID}").status_code == 403

    # Owner & Both-batch student can access Selection 3.0 Reasoning PDF & CBT without 500
    r_pdf = c_owner.get(f"/api/pdf/2985?channel_id={SELECTION_3_CHANNEL_ID}")
    assert r_pdf.status_code == 200 and r_pdf.content.startswith(b"%PDF-")
    r_cbt = c_owner.get(f"/api/cbt/pdf/2985?async_mode=true&channel_id={SELECTION_3_CHANNEL_ID}")
    assert r_cbt.status_code == 200
    assert r_cbt.json()["status"] in ("processing", "rejected", "ready", "success")

    # Owner dashboard & autosync RBAC remain strictly blocked for students
    assert c_prahaar.get("/api/owner/dashboard").status_code == 403
    assert c_prahaar.post("/api/autosync/pause").status_code == 403


def test_10_cbt_pause_resume_persistence(multiuser_client):
    c_owner = multiuser_client
    from web.server import app, PRAHAAR_4_CHANNEL_ID
    assert c_owner.post("/api/auth/login", json={"mobile": "9999999999", "password": "OwnerSecret#2026"}).status_code == 200

    c_stu = TestClient(app)
    assert c_stu.post("/api/auth/login", json={"mobile": "9333444555", "password": "PraPass#123", "force_replace": True}).status_code == 200

    # Student pauses a CBT exam with custom range 0:100 and activeSecsElapsed=145
    payload = {
        "channel_id": PRAHAAR_4_CHANNEL_ID,
        "rangeKey": "0:100",
        "idx": 12,
        "answers": {"1": "a", "2": "c"},
        "status": {"1": "answered", "2": "answered-marked"},
        "totalSecsLeft": 4800,
        "activeSecsElapsed": 145,
    }
    r_save = c_stu.post("/api/cbt/pause/2985", json=payload)
    assert r_save.status_code == 200 and r_save.json()["status"] == "paused"

    # Student can resume days/hours later; Owner has separate isolated state
    r_get = c_stu.get("/api/cbt/pause/2985")
    assert r_get.status_code == 200 and r_get.json()["status"] == "found"
    assert r_get.json()["session"]["activeSecsElapsed"] == 145
    assert r_get.json()["session"]["answers"] == {"1": "a", "2": "c"}
    assert c_owner.get("/api/cbt/pause/2985").json()["status"] == "none"

    # Deleting paused session on final submit or Start New Test clears it
    assert c_stu.delete("/api/cbt/pause/2985").status_code == 200
    assert c_stu.get("/api/cbt/pause/2985").json()["status"] == "none"


def test_11_results_tab_and_owner_filter(multiuser_client):
    c_owner = multiuser_client
    from web.server import app
    assert c_owner.post("/api/auth/login", json={"mobile": "9999999999", "password": "OwnerSecret#2026"}).status_code == 200

    c_stu = TestClient(app)
    assert c_stu.post("/api/auth/login", json={"mobile": "9333444555", "password": "PraPass#123", "force_replace": True}).status_code == 200

    # Student submits a CBT attempt
    r_sub = c_stu.post("/api/cbt/attempts", json={
        "pdf_message_id": 2985,
        "title": "Algebra Pro Sheet Test",
        "subject": "Mathematics",
        "chapter": "Algebra",
        "total_questions": 10,
        "correct": 7,
        "wrong": 2,
        "skipped": 1,
        "score": 13.0,
        "max_score": 20.0,
        "accuracy": 77.8,
        "total_time_secs": 240,
        "details": [{"q_num": 1, "user_ans": "a", "real_ans": "a", "time_secs": 20}],
    })
    assert r_sub.status_code == 200

    # Student sees only their own attempts via /api/results/attempts (is_admin=False)
    r_stu = c_stu.get("/api/results/attempts")
    assert r_stu.status_code == 200 and r_stu.json()["is_admin"] is False
    assert any(a["title"] == "Algebra Pro Sheet Test" for a in r_stu.json()["attempts"])

    # Owner sees is_admin=True, students list, and can filter by user_id
    r_own = c_owner.get("/api/results/attempts")
    assert r_own.status_code == 200 and r_own.json()["is_admin"] is True
    assert len(r_own.json()["students"]) >= 1
    assert any(a["title"] == "Algebra Pro Sheet Test" and a["student_mobile"] == "9333444555" for a in r_own.json()["attempts"])

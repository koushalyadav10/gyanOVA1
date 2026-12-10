import json
import os
import shutil
import sqlite3
import subprocess
import tempfile
import threading
import time
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

from core.audio_cache import AudioCacheManager
from core.cbt_ai_solver import CbtAiSolver, mask_api_key
from database.db_manager import DatabaseManager
from web.server import app


def _make_temp_db(tmp_path: Path) -> DatabaseManager:
    db_file = tmp_path / "test_courses.db"
    return DatabaseManager(db_file)


def test_audio_cache_manager_extract_reuse_and_invalidation(tmp_path):
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        pytest.skip("FFmpeg not installed locally")

    # Generate a real 2-second MP4 with sine wave audio
    src_mp4 = tmp_path / "sample_lecture.mp4"
    subprocess.run(
        [
            ffmpeg, "-y", "-f", "lavfi", "-i", "color=c=black:s=320x240:d=2",
            "-f", "lavfi", "-i", "sine=frequency=440:duration=2",
            "-c:v", "libx264", "-c:a", "aac", "-shortest", str(src_mp4),
        ],
        check=True,
        capture_output=True,
    )

    db = _make_temp_db(tmp_path)
    mgr = AudioCacheManager(db, tmp_path / "audio_cache")
    ver1 = mgr.compute_source_version("s3/test.mp4", src_mp4.stat().st_size, 2, 101)

    rec = mgr.prepare_audio(-1004454195218, 101, ver1, lambda: str(src_mp4), bitrate_kbps=64)
    assert rec["status"] in ("pending", "extracting", "ready")

    # Wait for background worker to finish
    for _ in range(40):
        st = mgr.get_status(-1004454195218, 101, ver1, bitrate_kbps=64)
        if st and st["status"] == "ready":
            break
        time.sleep(0.25)

    st = mgr.get_status(-1004454195218, 101, ver1, bitrate_kbps=64)
    assert st is not None
    assert st["status"] == "ready"
    assert st["file_size"] > 1024
    assert Path(st["file_path"]).is_file()

    # Cache reuse: second prepare returns ready immediately without re-encoding
    calls = {"n": 0}
    def _should_not_call():
        calls["n"] += 1
        return str(src_mp4)
    reused = mgr.prepare_audio(-1004454195218, 101, ver1, _should_not_call, bitrate_kbps=64)
    assert reused["status"] == "ready"
    assert calls["n"] == 0

    # Source version invalidation
    ver2 = mgr.compute_source_version("s3/test_v2.mp4", src_mp4.stat().st_size + 99, 2, 101)
    assert mgr.get_status(-1004454195218, 101, ver2, bitrate_kbps=64) is None


def test_cbt_solver_cache_concurrency_conflict_and_invalidation(tmp_path):
    db = _make_temp_db(tmp_path)
    with db._get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cbt_documents (
                doc_id INTEGER PRIMARY KEY, subject TEXT, title TEXT
            )
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS cbt_questions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_id INTEGER NOT NULL,
                q_num INTEGER NOT NULL,
                section TEXT DEFAULT '',
                page INTEGER DEFAULT 1,
                rect_json TEXT DEFAULT '{}',
                options_json TEXT DEFAULT '{}',
                option_rects_json TEXT DEFAULT '{}',
                answer TEXT DEFAULT '',
                confidence REAL DEFAULT 1.0,
                validation_status TEXT DEFAULT 'ok',
                issues_json TEXT DEFAULT '[]'
            )
        """)
        conn.execute("INSERT INTO cbt_documents (doc_id, subject, title) VALUES (9001, 'Mathematics', 'Algebra Sheet')")
        conn.execute(
            "INSERT INTO cbt_questions (doc_id, q_num, section, options_json, answer) VALUES (?, ?, ?, ?, ?)",
            (9001, 1, "Mathematics", json.dumps({"a": "10", "b": "12", "c": "14", "d": "16"}), "b"),
        )
        conn.commit()

    solver = CbtAiSolver(db)
    ai_calls = {"count": 0}

    def fake_gemini(ctx, api_key):
        ai_calls["count"] += 1
        time.sleep(0.15)
        return {
            "image_readable": True,
            "ai_final_answer": "b",
            "difficulty": "easy",
            "concept_tags": "Algebra, Identities",
            "question_understanding": "x + 1/x diya hai aur x^2 + 1/x^2 nikalna hai.",
            "core_concept": "Algebraic identity (a+b)^2",
            "formula_rule": "k^2 - 2",
            "short_trick": "Seedha 4^2 - 2 = 14 ya matching trick lagao.",
            "basic_method": "Dono taraf square karne par...",
            "step_by_step": "Step 1: Square both sides\nStep 2: Subtract 2",
            "common_mistake": "+2 add kar dena instead of -2.",
        }

    with patch.dict(os.environ, {"GEMINI_API_KEY": "test_secret_key_1234"}):
        with patch.object(solver, "_call_gemini", side_effect=fake_gemini):
            # 1. Simultaneous concurrent requests -> only 1 AI call
            results = []
            def _worker():
                results.append(solver.explain_question(9001, 1))
            t1 = threading.Thread(target=_worker)
            t2 = threading.Thread(target=_worker)
            t1.start(); t2.start()
            t1.join(); t2.join()
            assert len(results) == 2
            assert ai_calls["count"] == 1
            assert any(r["cached"] is False for r in results)
            assert any(r["cached"] is True for r in results)

            # 2. Repeated request -> cached immediately
            r3 = solver.explain_question(9001, 1)
            assert r3["cached"] is True
            assert ai_calls["count"] == 1

            # 3. Changed official answer key -> invalidates cache
            with db._get_connection() as conn:
                conn.execute("UPDATE cbt_questions SET answer='c' WHERE doc_id=9001 AND q_num=1")
                conn.commit()
            # AI still returns 'b' while official key is now 'c' -> answer_conflict!
            r4 = solver.explain_question(9001, 1)
            assert ai_calls["count"] == 2
            assert r4["solution"]["validation_status"] == "answer_conflict"
            assert r4["solution"]["status"] == "needs_review"

    # 4. Invalid question ID -> ValueError
    with pytest.raises(ValueError):
        solver.explain_question(9001, 999)


def test_mask_api_key():
    assert mask_api_key("AQ.TEST_DUMMY_KEY_FOR_UNIT_TEST_6Y1Q") == "AQ.T...6Y1Q"
    assert mask_api_key("") == ""


def test_unauthorized_audio_and_cbt_routes():
    client = TestClient(app)
    r1 = client.post("/api/audio/prepare/537")
    assert r1.status_code == 401
    r2 = client.get("/api/audio/stream/537")
    assert r2.status_code == 401
    r3 = client.post("/api/cbt/explain", json={"doc_id": 537, "q_num": 1})
    assert r3.status_code == 401
    r4 = client.get("/api/owner/ai-config")
    assert r4.status_code == 401

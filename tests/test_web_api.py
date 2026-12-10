"""
Integration tests for FastAPI Web API endpoints.
"""

import pytest
from starlette.testclient import TestClient
from web.server import app


@pytest.fixture(scope="module")
def client():
    with TestClient(app) as c:
        yield c


def test_serve_index(client):
    res = client.get("/")
    assert res.status_code == 200
    assert "Prahaar 4.0" in res.text or "Course Streaming Portal" in res.text


def test_get_courses_metadata(client):
    res = client.get("/api/courses")
    assert res.status_code == 200
    data = res.json()
    assert "channel_title" in data
    assert "subjects" in data
    assert "watch_analytics" in data


def test_get_items_filtered(client):
    res = client.get("/api/items")
    assert res.status_code == 200
    items = res.json()
    assert isinstance(items, list)
    assert len(items) > 0

    # Test filtering by media_type=video
    res_vids = client.get("/api/items?media_type=video")
    assert res_vids.status_code == 200
    vids = res_vids.json()
    assert all(not v["is_pdf"] for v in vids)

    # Test filtering by query
    res_search = client.get("/api/items?query=Digital")
    assert res_search.status_code == 200
    results = res_search.json()
    assert any("digital" in (r["resolved_filename"] or "").lower() for r in results)


def test_watch_progress_and_status(client):
    # Update watch progress for message 537
    res = client.post("/api/watch/537", json={"progress_secs": 120, "duration_seconds": 600})
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True

    # Mark as watched
    res_status = client.post("/api/watch_status/537", json={"status": "watched"})
    assert res_status.status_code == 200
    assert res_status.json()["status"] == "watched"


def test_quiz_submit_and_retrieve(client):
    # Submit quiz score for message 537
    res = client.post("/api/quiz/537", json={
        "score_obtained": 18.5,
        "max_score": 20.0,
        "notes": "Good attempt, revise formula 3"
    })
    assert res.status_code == 200
    data = res.json()
    assert data["success"] is True
    assert data["percentage"] == 92.5

    # Retrieve quiz score
    res_get = client.get("/api/quiz/537")
    assert res_get.status_code == 200
    quiz_data = res_get.json()
    assert quiz_data["score_obtained"] == 18.5
    assert quiz_data["max_score"] == 20.0


def test_get_analytics(client):
    res = client.get("/api/analytics")
    assert res.status_code == 200
    data = res.json()
    assert "watch_reports" in data
    assert "quiz_reports" in data
    assert len(data["quiz_reports"]) >= 1


def test_get_share_info(client):
    res = client.get("/api/share_info")
    assert res.status_code == 200
    data = res.json()
    assert "local_url" in data
    assert "port" in data


def test_auth_and_vault_endpoints(client):
    # Test Auth status endpoint
    res_auth = client.get("/api/auth/status")
    assert res_auth.status_code == 200
    data_auth = res_auth.json()
    assert "is_authorized" in data_auth

    # Test Vault status endpoint
    res_vault = client.get("/api/vault/status")
    assert res_vault.status_code == 200
    data_vault = res_vault.json()
    assert "is_running" in data_vault
    assert "percentage" in data_vault

    # Test Thumbnail generation endpoint
    res_thumb = client.get("/api/thumbnail/537")
    assert res_thumb.status_code == 200
    assert "image" in res_thumb.headers.get("content-type", "")


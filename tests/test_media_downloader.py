"""
Tests for MediaDownloader, Safe Test Mode, and Utilities.
"""

import tempfile
import asyncio
from pathlib import Path
import pytest

from core.media_downloader import MediaDownloader
from database.models import ChannelInfo, VideoRecord, DownloadStatus
from database.db_manager import DatabaseManager
from utils.filename_utils import (
    sanitize_filename,
    generate_sequential_filename,
    get_non_colliding_path,
    format_bytes,
    format_speed
)
from utils.logger import SanitizingFilter


def test_filename_sanitization():
    # Test prohibited Windows characters: \ / : * ? " < > |
    raw = 'Lecture 01: What is Math? / How "To" Solve <Problems> * | test'
    clean = sanitize_filename(raw)
    assert ":" not in clean
    assert "/" not in clean
    assert "?" not in clean
    assert '"' not in clean
    assert "<" not in clean
    assert ">" not in clean
    assert "*" not in clean
    assert "|" not in clean

    # Test reserved names
    assert sanitize_filename("CON.mp4").startswith("_CON")
    assert sanitize_filename("NUL").startswith("_NUL")


def test_non_colliding_path():
    with tempfile.TemporaryDirectory() as tmpdir:
        folder = Path(tmpdir)
        file1 = folder / "video.mp4"
        file1.write_text("dummy")

        candidate = get_non_colliding_path(file1)
        assert candidate != file1
        assert candidate.name == "video_1.mp4"

        file2 = folder / "video_1.mp4"
        file2.write_text("dummy 2")
        candidate2 = get_non_colliding_path(file1)
        assert candidate2.name == "video_2.mp4"


def test_credential_sanitization():
    filter_obj = SanitizingFilter()

    log_msg = "User logged in with phone +12345678901 and api_hash: 0123456789abcdef0123456789abcdef"
    sanitized = filter_obj.sanitize(log_msg)

    assert "0123456789abcdef0123456789abcdef" not in sanitized
    assert "[REDACTED_HASH]" in sanitized
    assert "+***REDACTED" in sanitized

    pwd_log = "password = mySecretCloudPassword123"
    sanitized_pwd = filter_obj.sanitize(pwd_log)
    assert "mySecretCloudPassword123" not in sanitized_pwd
    assert "[REDACTED_PASSWORD]" in sanitized_pwd


def test_safe_test_mode_download():
    """Verifies that Safe Test Mode does not perform network operations or create media files."""
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test.db"
        db_mgr = DatabaseManager(db_path)
        try:
            downloader = MediaDownloader(client=None, db_manager=db_mgr)
            db_mgr.upsert_channel(ChannelInfo(channel_id=-1001, title="Test Channel"))

            target_file = Path(tmpdir) / "downloads" / "Maths" / "01 - Test.mp4"

            v = VideoRecord(
                channel_id=-1001,
                message_id=999,
                message_date="2026-11-20",
                original_filename="sample.mp4",
                file_size=25000000,
                subject="Maths",
                chapter="Algebra",
                resolved_filename="01 - Test.mp4",
                local_file_path=str(target_file)
            )
            db_mgr.upsert_video(v)

            callbacks_received = []

            def _cb(data):
                callbacks_received.append(data)

            # Run with test_mode=True
            success = asyncio.run(downloader.download_single_video(v, progress_callback=_cb, test_mode=True))

            assert success is True
            assert len(callbacks_received) > 0
            assert callbacks_received[0]["status"] == "tested"
            # Verify the actual media file was NOT created (saving bandwidth & storage)
            assert not target_file.exists()
        finally:
            db_mgr.close()

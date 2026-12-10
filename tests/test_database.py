"""
Unit and integration tests for SQLite DatabaseManager.
"""

import tempfile
from pathlib import Path
import pytest

from database.models import ChannelInfo, VideoRecord, DownloadStatus
from database.db_manager import DatabaseManager


@pytest.fixture
def temp_db():
    with tempfile.TemporaryDirectory() as tmpdir:
        db_path = Path(tmpdir) / "test_courses.db"
        manager = DatabaseManager(db_path)
        try:
            yield manager
        finally:
            manager.close()


def test_channel_upsert_and_retrieve(temp_db):
    ch = ChannelInfo(
        channel_id=-1004454195218,
        title="Mathematics Masterclass",
        username="maths_course",
        last_scanned_message_id=150,
        total_messages_scanned=150
    )
    temp_db.upsert_channel(ch)

    fetched = temp_db.get_channel(-1004454195218)
    assert fetched is not None
    assert fetched.channel_id == -1004454195218
    assert fetched.title == "Mathematics Masterclass"
    assert fetched.last_scanned_message_id == 150

    # Test incremental update
    ch.last_scanned_message_id = 300
    ch.total_messages_scanned = 150
    temp_db.upsert_channel(ch)

    updated = temp_db.get_channel(-1004454195218)
    assert updated.last_scanned_message_id == 300
    assert updated.total_messages_scanned == 300


def test_video_upsert_and_duplicate_prevention(temp_db):
    ch = ChannelInfo(channel_id=-1001, title="Test Channel")
    temp_db.upsert_channel(ch)

    v1 = VideoRecord(
        channel_id=-1001,
        message_id=50,
        message_date="2026-11-20T10:00:00",
        original_caption="Profit and Loss Class 1",
        original_filename="vid_50.mp4",
        file_size=104857600,
        subject="Mathematics",
        chapter="Profit and Loss",
        sequence_index=1,
        resolved_filename="01 - Profit and Loss Class 1.mp4",
        local_file_path="/downloads/Mathematics/Profit and Loss/01 - Profit and Loss Class 1.mp4"
    )
    temp_db.upsert_video(v1)

    # Fetch
    v_fetched = temp_db.get_video_by_message_id(-1001, 50)
    assert v_fetched is not None
    assert v_fetched.subject == "Mathematics"
    assert v_fetched.chapter == "Profit and Loss"
    assert v_fetched.download_status == DownloadStatus.PENDING.value

    # Insert again with updated caption; should NOT create a duplicate record
    v1.original_caption = "Profit and Loss Class 1 (Updated)"
    temp_db.upsert_video(v1)

    videos = temp_db.get_videos_by_channel(-1001)
    assert len(videos) == 1
    assert videos[0].original_caption == "Profit and Loss Class 1 (Updated)"


def test_download_progress_and_stats(temp_db):
    ch = ChannelInfo(channel_id=-1002, title="GK Channel", total_messages_scanned=20)
    temp_db.upsert_channel(ch)

    v1 = VideoRecord(
        channel_id=-1002,
        message_id=1,
        message_date="2026-11-20",
        file_size=5000,
        subject="GK",
        chapter="History"
    )
    v2 = VideoRecord(
        channel_id=-1002,
        message_id=2,
        message_date="2026-11-20",
        file_size=7000,
        subject="GK",
        chapter="History"
    )
    temp_db.batch_upsert_videos([v1, v2])

    stats_before = temp_db.get_channel_stats(-1002)
    assert stats_before["total_videos"] == 2
    assert stats_before["pending_videos"] == 2
    assert stats_before["completed_videos"] == 0

    # Mark v1 completed
    temp_db.update_download_progress(
        channel_id=-1002,
        message_id=1,
        downloaded_bytes=5000,
        status=DownloadStatus.COMPLETED.value,
        local_file_path="/path/to/v1.mp4"
    )

    # Mark v2 failed
    temp_db.update_download_progress(
        channel_id=-1002,
        message_id=2,
        downloaded_bytes=1000,
        status=DownloadStatus.FAILED.value,
        error_message="Network timeout"
    )

    stats_after = temp_db.get_channel_stats(-1002)
    assert stats_after["completed_videos"] == 1
    assert stats_after["failed_videos"] == 1
    assert stats_after["pending_videos"] == 0

    # Test retry failed
    retried = temp_db.retry_failed_videos(-1002)
    assert retried == 1

    stats_retried = temp_db.get_channel_stats(-1002)
    assert stats_retried["pending_videos"] == 1
    assert stats_retried["failed_videos"] == 0


def test_folder_rename_and_merge(temp_db):
    ch = ChannelInfo(channel_id=-1003, title="English Channel")
    temp_db.upsert_channel(ch)

    v1 = VideoRecord(channel_id=-1003, message_id=10, message_date="2026-11-20", subject="English", chapter="Grammer")
    v2 = VideoRecord(channel_id=-1003, message_id=11, message_date="2026-11-20", subject="English", chapter="Grammer")
    temp_db.batch_upsert_videos([v1, v2])

    # Fix typo 'Grammer' -> 'Grammar'
    count = temp_db.apply_folder_rename(-1003, "English", "English", "Grammer", "Grammar")
    assert count == 2

    videos = temp_db.get_videos_by_channel(-1003)
    assert all(v.chapter == "Grammar" for v in videos)

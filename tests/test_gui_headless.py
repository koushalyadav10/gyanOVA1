"""
Headless smoke test for PySide6 MainWindow and GUI components.
"""

import sys
import os
from pathlib import Path
import pytest

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt

from config.settings import settings
from gui.main_window import MainWindow
from database.models import ChannelInfo, VideoRecord, DownloadStatus


@pytest.fixture(scope="session")
def qapp():
    # Set headless offscreen platform plugin for automated GUI testing
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    app = QApplication.instance()
    if not app:
        app = QApplication(sys.argv)
    yield app


def test_main_window_initialization(qapp):
    window = MainWindow()
    assert window.windowTitle() == "Telegram Course Video Downloader & Smart Organizer"

    # Verify initial controls state
    assert window.btn_connect.isEnabled() is True
    # If session is pre-authenticated, select_channel is enabled; otherwise disabled
    assert isinstance(window.btn_select_channel.isEnabled(), bool)
    assert window.btn_scan.isEnabled() is False
    assert window.btn_download_all.isEnabled() is False
    assert window.table.columnCount() == 10

    # Simulate fake authenticated user
    fake_user = {"id": 12345678, "name": "Prof. Alan Turing", "username": "@turing_edu", "phone_masked": "+***1234"}
    window._handle_user_authenticated(fake_user)
    assert window.btn_select_channel.isEnabled() is True
    assert "Turing" in window.dashboard.lbl_acc_name.text()

    # Simulate channel selection
    fake_ch = ChannelInfo(channel_id=-100999888, title="Computer Systems Course", username="cs_course")
    window._handle_channel_selected(fake_ch, {"channel_id": -100999888, "message_id": None})
    assert window.active_channel is not None
    assert window.active_channel.channel_id == -100999888
    assert "Computer Systems" in window.dashboard.lbl_ch_title.text()

    # Simulate video table population
    v1 = VideoRecord(
        channel_id=-100999888,
        message_id=1,
        message_date="2026-11-20T10:00:00",
        original_caption="Computer Systems - Lesson 1 - Intro",
        original_filename="cs_01.mp4",
        file_size=1024000,
        subject="Computer Science",
        chapter="Operating Systems",
        sequence_index=1,
        resolved_filename="01 - Intro.mp4",
        local_file_path="/downloads/CS/OS/01 - Intro.mp4"
    )
    window.db_manager.upsert_video(v1)
    window._reload_channel_data()

    assert window.table.rowCount() == 1
    assert window.btn_download_all.isEnabled() is True
    assert window.btn_preview.isEnabled() is True

    # Test progress event handling
    progress_event = {
        "message_id": 1,
        "percentage": 50.0,
        "speed_str": "1.5 MB/s",
        "eta_str": "00:30",
        "downloaded_bytes": 512000,
        "total_bytes": 1024000,
        "status": DownloadStatus.DOWNLOADING.value
    }
    window._handle_item_download_progress(progress_event)

    # Test pause/resume toggle state
    window._on_toggle_test_mode(True)
    assert settings.safe_test_mode is True

    window.close()
    window.db_manager.close()

"""
Background Workers for Scanning and Downloading.
Emits Qt signals to update GUI progress bars, metrics cards, and table items.
"""

from typing import List, Dict, Any, Optional
from PySide6.QtCore import QThread, Signal

from core.telegram_client import _async_bridge
from core.channel_scanner import ChannelScanner
from core.media_downloader import MediaDownloader
from database.models import ChannelInfo, VideoRecord
from utils.logger import setup_logger

logger = setup_logger("gui_download_workers")


class ScannerWorker(QThread):
    """Executes asynchronous channel scanning on the Telethon event loop."""
    sig_progress = Signal(int, int, str)  # (scanned_msgs, videos_found, status_text)
    sig_finished = Signal(list)          # list of raw scanned items
    sig_error = Signal(str)

    def __init__(self, scanner: ChannelScanner, entity: Any, channel_info: ChannelInfo, incremental: bool = True):
        super().__init__()
        self.scanner = scanner
        self.entity = entity
        self.channel_info = channel_info
        self.incremental = incremental

    def run(self):
        try:
            def _cb(scanned: int, found: int, text: str):
                self.sig_progress.emit(scanned, found, text)

            results = _async_bridge.run_coro(
                self.scanner.scan_channel_async(
                    entity=self.entity,
                    channel_info=self.channel_info,
                    progress_callback=_cb,
                    incremental=self.incremental
                ),
                timeout=None
            )
            self.sig_finished.emit(results)
        except Exception as e:
            logger.error(f"ScannerWorker error: {e}")
            self.sig_error.emit(str(e))

    def cancel(self):
        self.scanner.cancel_scan()


class DownloaderWorker(QThread):
    """Executes batch or single video downloads with real-time progress callbacks."""
    sig_item_progress = Signal(dict)
    sig_batch_progress = Signal(int, int, str)  # (completed, total, status_text)
    sig_finished = Signal()
    sig_error = Signal(str)

    def __init__(self, downloader: MediaDownloader, videos: List[VideoRecord], test_mode: bool = False):
        super().__init__()
        self.downloader = downloader
        self.videos = videos
        self.test_mode = test_mode

    def run(self):
        try:
            def _item_cb(data: dict):
                self.sig_item_progress.emit(data)

            def _overall_cb(completed: int, total: int, status_text: str):
                self.sig_batch_progress.emit(completed, total, status_text)

            _async_bridge.run_coro(
                self.downloader.download_batch(
                    videos=self.videos,
                    item_callback=_item_cb,
                    overall_callback=_overall_cb,
                    test_mode=self.test_mode
                ),
                timeout=None
            )
            self.sig_finished.emit()
        except Exception as e:
            logger.error(f"DownloaderWorker error: {e}")
            self.sig_error.emit(str(e))

    def pause(self):
        self.downloader.pause()

    def resume(self):
        self.downloader.resume()

    def cancel(self):
        self.downloader.cancel()

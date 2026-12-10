"""
Main Window for Telegram Course Video Downloader & Smart Organizer.
Coordinates authentication, channel resolution, scanning, folder organization,
download queueing, and real-time UI synchronization.
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import Optional, List, Dict, Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import (
    QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QHeaderView,
    QProgressBar, QMessageBox, QFileDialog, QTabWidget,
    QTextEdit, QCheckBox, QFrame, QAbstractItemView
)

from config.settings import settings, DATABASE_PATH, LOGS_DIR
from database.db_manager import DatabaseManager
from database.models import ChannelInfo, VideoRecord, DownloadStatus
from core.telegram_client import telegram_auth, _async_bridge
from core.channel_scanner import ChannelScanner
from core.organizer import ContentOrganizer
from core.media_downloader import MediaDownloader
from utils.filename_utils import format_bytes
from utils.logger import setup_logger

from gui.dashboard import DashboardView
from gui.login_dialog import LoginDialog
from gui.channel_dialog import ChannelDialog
from gui.preview_dialog import PreviewDialog
from gui.share_dialog import ShareDialog
from gui.download_manager import ScannerWorker, DownloaderWorker
import webbrowser
from web.server_runner import ensure_web_server_running

logger = setup_logger("main_window", log_dir=LOGS_DIR)


class MainWindow(QMainWindow):
    """Main desktop application window."""

    def __init__(self):
        super().__init__()
        self.setWindowTitle("Telegram Course Video Downloader & Smart Organizer")
        self.resize(1180, 780)
        self.setMinimumSize(960, 640)

        # Initialize core components
        self.db_manager = DatabaseManager(DATABASE_PATH)
        self.organizer = ContentOrganizer(self.db_manager, settings.download_dir)
        self.downloader: Optional[MediaDownloader] = None
        self.scanner: Optional[ChannelScanner] = None

        # State
        self.active_channel: Optional[ChannelInfo] = None
        self.active_entity: Any = None
        self.scan_worker: Optional[ScannerWorker] = None
        self.dl_worker: Optional[DownloaderWorker] = None
        self.is_download_paused = False

        self._init_ui()
        self._check_auto_reconnect()

    def _init_ui(self):
        central_widget = QWidget()
        self.setCentralWidget(central_widget)
        main_layout = QVBoxLayout(central_widget)
        main_layout.setContentsMargins(16, 16, 16, 16)
        main_layout.setSpacing(12)

        # Top Bar: App Title & Destination Folder Selector
        top_bar = QHBoxLayout()
        title_lbl = QLabel("📚 Telegram Course Video Downloader")
        title_lbl.setStyleSheet("font-size: 18px; font-weight: 700; color: #F8FAFC;")
        top_bar.addWidget(title_lbl)

        top_bar.addStretch()

        # Destination Folder Selector
        folder_layout = QHBoxLayout()
        folder_layout.setSpacing(6)
        lbl_dir = QLabel("Download Folder:")
        lbl_dir.setStyleSheet("color: #94A3B8; font-weight: 500;")
        self.lbl_folder_path = QLabel(str(settings.download_dir))
        self.lbl_folder_path.setStyleSheet("color: #38BDF8; font-weight: 600; text-decoration: underline;")

        self.btn_change_folder = QPushButton("Change Folder")
        self.btn_change_folder.clicked.connect(self._on_change_folder)

        folder_layout.addWidget(lbl_dir)
        folder_layout.addWidget(self.lbl_folder_path)
        folder_layout.addWidget(self.btn_change_folder)
        top_bar.addLayout(folder_layout)

        main_layout.addLayout(top_bar)

        # Dashboard View (Cards & Progress)
        self.dashboard = DashboardView()
        main_layout.addWidget(self.dashboard)

        # Main Action Controls Bar
        controls_card = QFrame()
        controls_card.setProperty("class", "metric-card")
        ctrl_layout = QHBoxLayout(controls_card)
        ctrl_layout.setContentsMargins(10, 8, 10, 8)
        ctrl_layout.setSpacing(10)

        # Telegram Account Connect Button
        self.btn_connect = QPushButton("Connect Telegram")
        self.btn_connect.setProperty("class", "primary-btn")
        self.btn_connect.clicked.connect(self._on_open_login_dialog)
        ctrl_layout.addWidget(self.btn_connect)

        # Select Channel Button
        self.btn_select_channel = QPushButton("Select Channel")
        self.btn_select_channel.setEnabled(False)
        self.btn_select_channel.clicked.connect(self._on_open_channel_dialog)
        ctrl_layout.addWidget(self.btn_select_channel)

        # Scan Channel Button
        self.btn_scan = QPushButton("Scan Channel")
        self.btn_scan.setEnabled(False)
        self.btn_scan.clicked.connect(self._on_start_channel_scan)
        ctrl_layout.addWidget(self.btn_scan)

        # Folder Preview Button
        self.btn_preview = QPushButton("Preview Folder Structure")
        self.btn_preview.setEnabled(False)
        self.btn_preview.clicked.connect(self._on_open_preview_dialog)
        ctrl_layout.addWidget(self.btn_preview)

        ctrl_layout.addSpacing(10)

        # Download Controls
        self.btn_download_all = QPushButton("Download All")
        self.btn_download_all.setProperty("class", "success-btn")
        self.btn_download_all.setEnabled(False)
        self.btn_download_all.clicked.connect(self._on_start_download_all)
        ctrl_layout.addWidget(self.btn_download_all)

        self.btn_pause_resume = QPushButton("Pause")
        self.btn_pause_resume.setEnabled(False)
        self.btn_pause_resume.clicked.connect(self._on_toggle_pause_resume)
        ctrl_layout.addWidget(self.btn_pause_resume)

        self.btn_retry_failed = QPushButton("Retry Failed")
        self.btn_retry_failed.setProperty("class", "warning-btn")
        self.btn_retry_failed.setEnabled(False)
        self.btn_retry_failed.clicked.connect(self._on_retry_failed)
        ctrl_layout.addWidget(self.btn_retry_failed)

        self.btn_open_folder = QPushButton("Open Folder")
        self.btn_open_folder.clicked.connect(self._on_open_download_folder)
        ctrl_layout.addWidget(self.btn_open_folder)

        ctrl_layout.addSpacing(6)

        # Web Streaming LMS Portal Button
        self.btn_web_portal = QPushButton("🌐 Open Web Streaming Portal")
        self.btn_web_portal.setStyleSheet("background-color: #e50914; color: white; font-weight: bold; padding: 6px 14px; border-radius: 6px;")
        self.btn_web_portal.clicked.connect(self._on_open_web_portal)
        ctrl_layout.addWidget(self.btn_web_portal)

        # Share Link Button
        self.btn_share_link = QPushButton("🔗 Share LMS Link")
        self.btn_share_link.setStyleSheet("background-color: #0284c7; color: white; font-weight: bold; padding: 6px 14px; border-radius: 6px;")
        self.btn_share_link.clicked.connect(self._on_open_share_dialog)
        ctrl_layout.addWidget(self.btn_share_link)

        ctrl_layout.addStretch()

        # Safe Test Mode Checkbox
        self.chk_test_mode = QCheckBox("Safe Test Mode (No Download)")
        self.chk_test_mode.setChecked(settings.safe_test_mode)
        self.chk_test_mode.toggled.connect(self._on_toggle_test_mode)
        ctrl_layout.addWidget(self.chk_test_mode)

        main_layout.addWidget(controls_card)

        # Central Tabs: Videos Table & Activity Logs
        tabs = QTabWidget()

        # Tab 1: Video Table
        tab_vids = QWidget()
        vids_layout = QVBoxLayout(tab_vids)
        vids_layout.setContentsMargins(6, 6, 6, 6)

        self.table = QTableWidget()
        self.table.setColumnCount(10)
        self.table.setHorizontalHeaderLabels([
            "Msg ID", "Type", "Subject", "Chapter", "Sequential Filename",
            "Size", "Original Caption", "Status", "Progress", "Path"
        ])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)

        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(3, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(5, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(6, QHeaderView.ResizeMode.Interactive)
        header.setSectionResizeMode(7, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(8, QHeaderView.ResizeMode.Fixed)
        self.table.setColumnWidth(8, 100)
        header.setSectionResizeMode(9, QHeaderView.ResizeMode.Stretch)

        vids_layout.addWidget(self.table)
        tabs.addTab(tab_vids, "Videos & Chapters")

        # Tab 2: Activity Logs
        tab_logs = QWidget()
        logs_layout = QVBoxLayout(tab_logs)
        logs_layout.setContentsMargins(6, 6, 6, 6)

        self.txt_logs = QTextEdit()
        self.txt_logs.setReadOnly(True)
        self.txt_logs.setStyleSheet("font-family: Consolas, monospace; font-size: 11px;")
        logs_layout.addWidget(self.txt_logs)
        tabs.addTab(tab_logs, "Activity Logs")

        main_layout.addWidget(tabs, stretch=1)

        # Status Bar
        self.statusBar().showMessage("Ready.")

        # Log polling timer to update Activity Logs tab smoothly
        self.log_timer = QTimer(self)
        self.log_timer.timeout.connect(self._refresh_log_view)
        self.log_timer.start(2000)

    def _check_auto_reconnect(self):
        """Attempts to reconnect to saved Telegram session on startup if API credentials exist."""
        if settings.api_id and settings.api_hash:
            self.statusBar().showMessage("Verifying existing Telegram session...")
            is_auth, user_info = telegram_auth.check_existing_session(settings.api_id, settings.api_hash)
            if is_auth and user_info:
                self._handle_user_authenticated(user_info)
            else:
                self.statusBar().showMessage("Telegram session not connected. Please connect.")

    def _handle_user_authenticated(self, user_info: Dict[str, Any]):
        self.dashboard.update_account(user_info)
        self.btn_connect.setText("Connected: " + user_info.get("name", "User"))
        self.btn_select_channel.setEnabled(True)
        self.statusBar().showMessage(f"Authenticated as {user_info.get('name')}")
        logger.info(f"User authenticated: {user_info.get('name')}")

    def _on_open_login_dialog(self):
        dlg = LoginDialog(self)
        dlg.authenticated.connect(self._handle_user_authenticated)
        dlg.exec()

    def _on_open_channel_dialog(self):
        dlg = ChannelDialog(self.db_manager, self)
        dlg.channel_selected.connect(self._handle_channel_selected)
        dlg.exec()

    def _handle_channel_selected(self, channel_info: ChannelInfo, parsed_meta: Dict[str, Any]):
        self.active_channel = channel_info
        self.db_manager.upsert_channel(channel_info)
        self.dashboard.update_channel(channel_info.title, channel_info.channel_id, channel_info.username)
        self.btn_scan.setEnabled(True)
        self.btn_preview.setEnabled(True)
        self.statusBar().showMessage(f"Selected channel: {channel_info.title}")

        # Instantiate scanner and downloader with client
        if telegram_auth.client:
            self.scanner = ChannelScanner(telegram_auth.client, self.db_manager)
            self.downloader = MediaDownloader(telegram_auth.client, self.db_manager)

        # Load existing videos from DB if previously scanned
        self._reload_channel_data()

    def _reload_channel_data(self):
        if not self.active_channel:
            return
        cid = self.active_channel.channel_id
        videos = self.db_manager.get_videos_by_channel(cid)
        stats = self.db_manager.get_channel_stats(cid)

        self.dashboard.update_statistics(stats)
        self._populate_video_table(videos)

        has_videos = len(videos) > 0
        self.btn_download_all.setEnabled(has_videos)
        self.btn_preview.setEnabled(has_videos)
        self.btn_retry_failed.setEnabled(stats.get("failed_videos", 0) > 0)

    def _populate_video_table(self, videos: List[VideoRecord]):
        self.table.setRowCount(len(videos))
        for row, v in enumerate(videos):
            # Msg ID
            item_id = QTableWidgetItem(str(v.message_id))
            item_id.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 0, item_id)

            # Type badge (🎥 Video, 📄 PDF, 📝 DPP/Test)
            caption_lower = (v.original_caption or "").lower()
            fname_lower = (v.original_filename or "").lower()
            if "dpp" in caption_lower or "dpp" in fname_lower:
                type_str = "📝 DPP"
            elif "test" in caption_lower or "practice" in caption_lower or "quiz" in caption_lower:
                type_str = "🎯 Test"
            elif "pdf" in v.mime_type or fname_lower.endswith(".pdf"):
                type_str = "📄 PDF"
            else:
                type_str = "🎥 Video"
            type_item = QTableWidgetItem(type_str)
            type_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            self.table.setItem(row, 1, type_item)

            # Subject
            self.table.setItem(row, 2, QTableWidgetItem(v.subject))

            # Chapter
            self.table.setItem(row, 3, QTableWidgetItem(v.chapter))

            # Sequential Filename
            self.table.setItem(row, 4, QTableWidgetItem(v.resolved_filename))

            # Size
            size_item = QTableWidgetItem(format_bytes(v.file_size))
            size_item.setTextAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
            self.table.setItem(row, 5, size_item)

            # Caption
            self.table.setItem(row, 6, QTableWidgetItem(v.original_caption.replace("\n", " ")[:60]))

            # Status
            status_item = QTableWidgetItem(v.download_status.upper())
            status_item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            if v.download_status == DownloadStatus.COMPLETED.value:
                status_item.setForeground(Qt.GlobalColor.green)
            elif v.download_status == DownloadStatus.FAILED.value:
                status_item.setForeground(Qt.GlobalColor.red)
            elif v.download_status == DownloadStatus.DOWNLOADING.value:
                status_item.setForeground(Qt.GlobalColor.cyan)
            self.table.setItem(row, 7, status_item)

            # Progress Bar
            pbar = QProgressBar()
            pbar.setRange(0, 100)
            pbar.setValue(int(v.progress_percentage))
            pbar.setTextVisible(True)
            self.table.setCellWidget(row, 8, pbar)

            # Path
            self.table.setItem(row, 9, QTableWidgetItem(v.local_file_path))

    def _on_start_channel_scan(self):
        if not self.active_channel or not self.scanner:
            QMessageBox.warning(self, "Channel Not Selected", "Please select a channel first.")
            return

        reply = QMessageBox.question(
            self,
            "Scan Mode",
            "Do you want to run a Complete Channel Scan?\n\n"
            "• Yes: Scans ALL lessons, videos, PDFs, DPPs, and tests from the beginning (Recommended to include all DPPs & notes)\n"
            "• No: Incremental scan (only scans new messages since previous scan)",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes
        )
        is_incremental = (reply == QMessageBox.StandardButton.No)

        self.btn_scan.setEnabled(False)
        self.statusBar().showMessage("Scanning channel message history in chronological order...")

        # Resolve entity first asynchronously if not cached
        async def _get_ent():
            return await telegram_auth.client.get_entity(self.active_channel.channel_id)

        try:
            entity = _async_bridge.run_coro(_get_ent(), timeout=20.0)
        except Exception:
            entity = self.active_channel.channel_id

        self.scan_worker = ScannerWorker(
            scanner=self.scanner,
            entity=entity,
            channel_info=self.active_channel,
            incremental=is_incremental
        )
        self.scan_worker.sig_progress.connect(self._handle_scan_progress)
        self.scan_worker.sig_finished.connect(self._handle_scan_finished)
        self.scan_worker.sig_error.connect(self._handle_scan_error)
        self.scan_worker.start()

    def _handle_scan_progress(self, scanned: int, found: int, status_text: str):
        self.statusBar().showMessage(status_text)
        self.dashboard.card_scanned.set_value(scanned)
        self.dashboard.card_total_vids.set_value(found)

    def _handle_scan_finished(self, raw_items: list):
        self.btn_scan.setEnabled(True)
        self.statusBar().showMessage(f"Scan completed. Discovered {len(raw_items)} videos.")
        logger.info(f"Scan finished. Processing and classifying {len(raw_items)} raw videos.")

        # Organize and classify videos
        self.organizer.process_and_classify_scanned_items(raw_items, self.active_channel.channel_id)
        self._reload_channel_data()

        QMessageBox.information(
            self,
            "Scan Completed",
            f"Successfully scanned channel history!\nDiscovered and classified {len(raw_items)} educational videos.\n"
            f"You can now review the folder structure or begin downloading."
        )

    def _handle_scan_error(self, err: str):
        self.btn_scan.setEnabled(True)
        self.statusBar().showMessage(f"Scan error: {err}")
        QMessageBox.critical(self, "Scan Error", f"An error occurred while scanning:\n{err}")

    def _on_open_preview_dialog(self):
        if not self.active_channel:
            return
        dlg = PreviewDialog(self.active_channel.channel_id, self.organizer, self.db_manager, self)
        dlg.structure_updated.connect(self._reload_channel_data)
        dlg.exec()

    def _on_start_download_all(self):
        if not self.active_channel or not self.downloader:
            return

        videos = self.db_manager.get_videos_by_channel(self.active_channel.channel_id)
        # Filter for pending or failed
        queue = [v for v in videos if v.download_status != DownloadStatus.COMPLETED.value]
        if not queue:
            QMessageBox.information(self, "All Completed", "All videos in this channel have already been downloaded!")
            return

        self.btn_download_all.setEnabled(False)
        self.btn_pause_resume.setEnabled(True)
        self.btn_pause_resume.setText("Pause")
        self.is_download_paused = False

        self.dl_worker = DownloaderWorker(
            downloader=self.downloader,
            videos=queue,
            test_mode=self.chk_test_mode.isChecked()
        )
        self.dl_worker.sig_item_progress.connect(self._handle_item_download_progress)
        self.dl_worker.sig_batch_progress.connect(self._handle_batch_download_progress)
        self.dl_worker.sig_finished.connect(self._handle_download_finished)
        self.dl_worker.sig_error.connect(self._handle_download_error)
        self.dl_worker.start()

    def _handle_item_download_progress(self, data: dict):
        msg_id = data.get("message_id")
        pct = data.get("percentage", 0.0)
        speed = data.get("speed_str", "")
        eta = data.get("eta_str", "")
        dl_bytes = data.get("downloaded_bytes", 0)
        tot_bytes = data.get("total_bytes", 0)
        status = data.get("status", "")

        self.dashboard.update_progress_metrics(speed, eta, dl_bytes, tot_bytes)

        # Update matching row in table
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).text() == str(msg_id):
                status_item = self.table.item(row, 7)
                if status_item:
                    status_item.setText(status.upper())
                    if status == DownloadStatus.COMPLETED.value:
                        status_item.setForeground(Qt.GlobalColor.green)
                    elif status == DownloadStatus.FAILED.value:
                        status_item.setForeground(Qt.GlobalColor.red)
                    elif status == DownloadStatus.DOWNLOADING.value:
                        status_item.setForeground(Qt.GlobalColor.cyan)

                pbar = self.table.cellWidget(row, 8)
                if isinstance(pbar, QProgressBar):
                    pbar.setValue(int(pct))
                break

    def _handle_batch_download_progress(self, completed: int, total: int, status_text: str):
        self.dashboard.lbl_batch_status.setText(status_text)
        self.statusBar().showMessage(status_text)
        if self.active_channel:
            stats = self.db_manager.get_channel_stats(self.active_channel.channel_id)
            self.dashboard.update_statistics(stats)

    def _handle_download_finished(self):
        self.btn_download_all.setEnabled(True)
        self.btn_pause_resume.setEnabled(False)
        self.statusBar().showMessage("Download queue completed.")
        self.dashboard.lbl_batch_status.setText("All downloads finished.")
        self._reload_channel_data()
        QMessageBox.information(self, "Completed", "Video download queue has finished!")

    def _handle_download_error(self, err: str):
        self.btn_download_all.setEnabled(True)
        self.btn_pause_resume.setEnabled(False)
        self.statusBar().showMessage(f"Download error: {err}")
        QMessageBox.critical(self, "Download Error", f"An error occurred during download:\n{err}")

    def _on_toggle_pause_resume(self):
        if not self.dl_worker:
            return
        if not self.is_download_paused:
            self.dl_worker.pause()
            self.is_download_paused = True
            self.btn_pause_resume.setText("Resume")
            self.statusBar().showMessage("Downloads paused.")
        else:
            self.dl_worker.resume()
            self.is_download_paused = False
            self.btn_pause_resume.setText("Pause")
            self.statusBar().showMessage("Downloads resumed.")

    def _on_retry_failed(self):
        if not self.active_channel:
            return
        count = self.db_manager.retry_failed_videos(self.active_channel.channel_id)
        self._reload_channel_data()
        self.statusBar().showMessage(f"Reset {count} failed videos to pending.")
        self._on_start_download_all()

    def _on_change_folder(self):
        selected_dir = QFileDialog.getExistingDirectory(
            self,
            "Select Course Download Directory",
            str(settings.download_dir)
        )
        if selected_dir:
            new_path = Path(selected_dir).resolve()
            settings.download_dir = new_path
            settings.save()
            self.lbl_folder_path.setText(str(new_path))
            self.organizer.set_base_download_dir(new_path)
            if self.active_channel:
                self.organizer.recompute_folder_paths(self.active_channel.channel_id)
                self._reload_channel_data()
            logger.info(f"Download folder changed to: {new_path}")

    def _on_open_download_folder(self):
        folder = settings.download_dir
        folder.mkdir(parents=True, exist_ok=True)
        if sys.platform == "win32":
            os.startfile(str(folder))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(folder)])
        else:
            subprocess.Popen(["xdg-open", str(folder)])

    def _on_toggle_test_mode(self, checked: bool):
        settings.safe_test_mode = checked
        settings.save()
        logger.info(f"Safe test mode toggled: {checked}")

    def _on_open_web_portal(self):
        """Starts the streaming web server and opens the YouTube/Netflix portal in browser."""
        ensure_web_server_running()
        webbrowser.open("http://localhost:8080")
        self.statusBar().showMessage("Web Streaming Portal opened in browser (http://localhost:8080)")

    def _on_open_share_dialog(self):
        """Displays multi-device shareable link dialog."""
        ensure_web_server_running()
        dlg = ShareDialog(self)
        dlg.exec_()

    def _refresh_log_view(self):
        log_file = LOGS_DIR / "app.log"
        if log_file.exists():
            try:
                # Read last 80 lines
                with open(log_file, "r", encoding="utf-8", errors="replace") as f:
                    lines = f.readlines()
                    last_lines = "".join(lines[-80:])
                    if self.txt_logs.toPlainText() != last_lines:
                        self.txt_logs.setPlainText(last_lines)
                        self.txt_logs.verticalScrollBar().setValue(
                            self.txt_logs.verticalScrollBar().maximum()
                        )
            except Exception:
                pass

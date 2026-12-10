"""
Dashboard and Statistics Widgets for the GUI.
Renders metrics cards, progress meters, and dynamic status indicators.
"""

from typing import Dict, Any, Optional
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QFrame,
    QProgressBar, QGridLayout
)
from utils.filename_utils import format_bytes


class MetricCard(QFrame):
    """Clean metric card widget for summary statistics."""

    def __init__(self, title: str, initial_value: str = "0", value_color: str = "#F8FAFC", parent=None):
        super().__init__(parent)
        self.setProperty("class", "metric-card")
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(4)

        self.lbl_title = QLabel(title)
        self.lbl_title.setProperty("class", "metric-title")

        self.lbl_value = QLabel(initial_value)
        self.lbl_value.setProperty("class", "metric-value")
        if value_color:
            self.lbl_value.setStyleSheet(f"color: {value_color};")

        layout.addWidget(self.lbl_title)
        layout.addWidget(self.lbl_value)

    def set_value(self, value: Any):
        self.lbl_value.setText(str(value))


class DashboardView(QWidget):
    """Main dashboard displaying account, channel, metrics, and download progress."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._init_ui()

    def _init_ui(self):
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(12)

        # Top row: Account & Channel Cards
        top_row = QHBoxLayout()
        top_row.setSpacing(12)

        # Account Info Card
        self.card_account = QFrame()
        self.card_account.setProperty("class", "metric-card")
        acc_layout = QVBoxLayout(self.card_account)
        acc_layout.setContentsMargins(12, 10, 12, 10)
        acc_layout.setSpacing(4)

        acc_title = QLabel("Connected Account")
        acc_title.setProperty("class", "metric-title")
        self.lbl_acc_name = QLabel("Not Connected")
        self.lbl_acc_name.setStyleSheet("font-size: 14px; font-weight: 700; color: #F8FAFC;")
        self.lbl_acc_phone = QLabel("Please connect Telegram")
        self.lbl_acc_phone.setStyleSheet("color: #94A3B8; font-size: 11px;")

        acc_layout.addWidget(acc_title)
        acc_layout.addWidget(self.lbl_acc_name)
        acc_layout.addWidget(self.lbl_acc_phone)
        top_row.addWidget(self.card_account, stretch=1)

        # Channel Info Card
        self.card_channel = QFrame()
        self.card_channel.setProperty("class", "metric-card")
        ch_layout = QVBoxLayout(self.card_channel)
        ch_layout.setContentsMargins(12, 10, 12, 10)
        ch_layout.setSpacing(4)

        ch_title = QLabel("Selected Channel")
        ch_title.setProperty("class", "metric-title")
        self.lbl_ch_title = QLabel("None Selected")
        self.lbl_ch_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #38BDF8;")
        self.lbl_ch_meta = QLabel("Use 'Select Channel' to set up")
        self.lbl_ch_meta.setStyleSheet("color: #94A3B8; font-size: 11px;")

        ch_layout.addWidget(ch_title)
        ch_layout.addWidget(self.lbl_ch_title)
        ch_layout.addWidget(self.lbl_ch_meta)
        top_row.addWidget(self.card_channel, stretch=2)

        main_layout.addLayout(top_row)

        # Second row: Statistics Metrics Cards
        metrics_layout = QHBoxLayout()
        metrics_layout.setSpacing(10)

        self.card_scanned = MetricCard("Messages Scanned", "0", "#94A3B8")
        self.card_total_vids = MetricCard("Total Videos", "0", "#38BDF8")
        self.card_completed = MetricCard("Downloaded", "0", "#10B981")
        self.card_pending = MetricCard("Pending", "0", "#F59E0B")
        self.card_failed = MetricCard("Failed", "0", "#EF4444")

        metrics_layout.addWidget(self.card_scanned)
        metrics_layout.addWidget(self.card_total_vids)
        metrics_layout.addWidget(self.card_completed)
        metrics_layout.addWidget(self.card_pending)
        metrics_layout.addWidget(self.card_failed)

        main_layout.addLayout(metrics_layout)

        # Third row: Overall Download Progress Bar and Speed / ETA stats
        progress_card = QFrame()
        progress_card.setProperty("class", "metric-card")
        p_layout = QVBoxLayout(progress_card)
        p_layout.setContentsMargins(12, 10, 12, 10)
        p_layout.setSpacing(8)

        # Labels above bar
        p_info_layout = QHBoxLayout()
        self.lbl_batch_status = QLabel("Ready")
        self.lbl_batch_status.setStyleSheet("font-weight: 600; color: #E2E8F0;")
        p_info_layout.addWidget(self.lbl_batch_status)

        p_info_layout.addStretch()

        self.lbl_speed_eta = QLabel("Speed: 0 B/s | ETA: --:--")
        self.lbl_speed_eta.setStyleSheet("color: #94A3B8; font-size: 12px; font-weight: 500;")
        p_info_layout.addWidget(self.lbl_speed_eta)
        p_layout.addLayout(p_info_layout)

        # Progress bar
        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 100)
        self.progress_bar.setValue(0)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p%")
        p_layout.addWidget(self.progress_bar)

        main_layout.addWidget(progress_card)

    def update_account(self, user_info: Optional[Dict[str, Any]]):
        if user_info:
            self.lbl_acc_name.setText(user_info.get("name", "Telegram User"))
            uname = user_info.get("username", "")
            phone = user_info.get("phone_masked", "")
            self.lbl_acc_phone.setText(f"{uname} • {phone}")
        else:
            self.lbl_acc_name.setText("Not Connected")
            self.lbl_acc_phone.setText("Please connect Telegram")

    def update_channel(self, title: str, channel_id: Optional[int], username: Optional[str] = None):
        if channel_id:
            self.lbl_ch_title.setText(title)
            user_part = f"@{username}" if username else "Private"
            self.lbl_ch_meta.setText(f"Channel ID: {channel_id} • {user_part}")
        else:
            self.lbl_ch_title.setText("None Selected")
            self.lbl_ch_meta.setText("Use 'Select Channel' to set up")

    def update_statistics(self, stats: Dict[str, Any]):
        self.card_scanned.set_value(stats.get("total_messages_scanned", 0))
        self.card_total_vids.set_value(stats.get("total_videos", 0))
        self.card_completed.set_value(stats.get("completed_videos", 0))
        self.card_pending.set_value(stats.get("pending_videos", 0))
        self.card_failed.set_value(stats.get("failed_videos", 0))

        tot = stats.get("total_videos", 0)
        comp = stats.get("completed_videos", 0)
        if tot > 0:
            pct = int((comp / tot) * 100)
            self.progress_bar.setValue(pct)
        else:
            self.progress_bar.setValue(0)

    def update_progress_metrics(self, speed_str: str, eta_str: str, downloaded_bytes: int, total_bytes: int):
        dl_str = format_bytes(downloaded_bytes)
        tot_str = format_bytes(total_bytes)
        self.lbl_speed_eta.setText(f"{dl_str} / {tot_str} • {speed_str} • ETA: {eta_str}")

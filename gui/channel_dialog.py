"""
Channel Configuration and Selection Dialog.
Supports URL resolution (Web A/K/Z, t.me/c, public usernames) and interactive dialog browsing.
"""

from typing import Optional, List, Dict, Any
from PySide6.QtCore import Qt, Signal, QThread
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QGroupBox, QListWidget, QListWidgetItem,
    QMessageBox, QTabWidget, QWidget, QFrame
)

from core.telegram_client import telegram_auth, _async_bridge
from core.channel_scanner import TelegramLinkParser, ChannelScanner
from database.models import ChannelInfo
from database.db_manager import DatabaseManager
from utils.logger import setup_logger

logger = setup_logger("channel_dialog")


class ChannelWorker(QThread):
    sig_resolved = Signal(dict)
    sig_dialogs_loaded = Signal(list)
    sig_error = Signal(str)

    def __init__(self, action: str, db_manager: DatabaseManager, **kwargs):
        super().__init__()
        self.action = action
        self.db_manager = db_manager
        self.kwargs = kwargs

    def run(self):
        try:
            if not telegram_auth.client or not telegram_auth.client.is_connected():
                self.sig_error.emit("Telegram client is not connected. Please connect your account first.")
                return

            if self.action == "resolve_link":
                url_str = self.kwargs["url"]
                parsed = TelegramLinkParser.parse(url_str)
                if not parsed["is_valid"]:
                    self.sig_error.emit("Invalid Telegram link or channel identifier format.")
                    return

                scanner = ChannelScanner(telegram_auth.client, self.db_manager)
                entity, ch_info = _async_bridge.run_coro(scanner.resolve_channel_entity(parsed), timeout=30.0)

                self.sig_resolved.emit({
                    "channel_info": ch_info,
                    "parsed": parsed,
                    "entity": entity
                })

            elif self.action == "fetch_dialogs":
                dialogs = telegram_auth.get_user_dialogs(limit=250)
                self.sig_dialogs_loaded.emit(dialogs)

        except Exception as e:
            logger.error(f"ChannelWorker error ({self.action}): {e}")
            self.sig_error.emit(str(e))


class ChannelDialog(QDialog):
    """Dialog allowing users to enter channel links or pick from joined dialogs."""
    channel_selected = Signal(object, dict)  # (ChannelInfo, parsed_info)

    def __init__(self, db_manager: DatabaseManager, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Select Telegram Channel")
        self.resize(540, 520)
        self.setModal(True)
        self.db_manager = db_manager

        self._resolved_ch_info: Optional[ChannelInfo] = None
        self._parsed_meta: Dict[str, Any] = {}
        self._all_dialogs: List[Dict[str, Any]] = []

        self._init_ui()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.setContentsMargins(18, 18, 18, 18)

        # Tab widget for Link Resolution vs Dialog Browser
        tabs = QTabWidget()

        # Tab 1: Direct Link Input
        tab_link = QWidget()
        link_layout = QVBoxLayout(tab_link)
        link_layout.setSpacing(10)

        lbl_desc = QLabel(
            "Paste your channel link, Web Telegram link, or numeric ID:\n"
            "Examples:\n"
            "• https://web.telegram.org/a/#-1004454195218_521\n"
            "• https://t.me/c/4454195218/521\n"
            "• https://t.me/your_channel_name\n"
            "• -1004454195218"
        )
        lbl_desc.setWordWrap(True)
        lbl_desc.setStyleSheet("color: #94A3B8; font-size: 11px;")
        link_layout.addWidget(lbl_desc)

        self.txt_url = QLineEdit()
        self.txt_url.setPlaceholderText("https://web.telegram.org/a/#-1004454195218_521")
        link_layout.addWidget(QLabel("Channel Link or ID:"))
        link_layout.addWidget(self.txt_url)

        self.btn_resolve = QPushButton("Resolve Channel")
        self.btn_resolve.setProperty("class", "primary-btn")
        self.btn_resolve.clicked.connect(self._on_resolve_link)
        link_layout.addWidget(self.btn_resolve)

        # Result card
        self.result_card = QFrame()
        self.result_card.setProperty("class", "metric-card")
        self.result_card.setVisible(False)
        res_layout = QVBoxLayout(self.result_card)

        self.lbl_res_title = QLabel("Channel: -")
        self.lbl_res_title.setStyleSheet("font-size: 14px; font-weight: 700; color: #38BDF8;")
        self.lbl_res_id = QLabel("ID: -")
        self.lbl_res_msg_id = QLabel("Starting Message ID: -")

        res_layout.addWidget(self.lbl_res_title)
        res_layout.addWidget(self.lbl_res_id)
        res_layout.addWidget(self.lbl_res_msg_id)
        link_layout.addWidget(self.result_card)

        link_layout.addStretch()
        tabs.addTab(tab_link, "Direct Channel Link")

        # Tab 2: Browse Joined Dialogs
        tab_browse = QWidget()
        browse_layout = QVBoxLayout(tab_browse)
        browse_layout.setSpacing(8)

        top_browse = QHBoxLayout()
        self.txt_filter = QLineEdit()
        self.txt_filter.setPlaceholderText("Search joined channels...")
        self.txt_filter.textChanged.connect(self._filter_dialogs)
        top_browse.addWidget(self.txt_filter)

        self.btn_fetch_dialogs = QPushButton("Refresh Channels")
        self.btn_fetch_dialogs.clicked.connect(self._on_fetch_dialogs)
        top_browse.addWidget(self.btn_fetch_dialogs)
        browse_layout.addLayout(top_browse)

        self.list_dialogs = QListWidget()
        self.list_dialogs.itemClicked.connect(self._on_dialog_item_clicked)
        browse_layout.addWidget(self.list_dialogs)

        tabs.addTab(tab_browse, "Browse Joined Channels")
        layout.addWidget(tabs)

        # Status text
        self.lbl_status = QLabel("")
        self.lbl_status.setStyleSheet("color: #38BDF8; font-size: 11px;")
        layout.addWidget(self.lbl_status)

        # Bottom buttons
        btn_box = QHBoxLayout()
        btn_box.addStretch()

        self.btn_select = QPushButton("Select Channel")
        self.btn_select.setProperty("class", "success-btn")
        self.btn_select.setEnabled(False)
        self.btn_select.clicked.connect(self._on_confirm_selection)
        btn_box.addWidget(self.btn_select)

        self.btn_close = QPushButton("Cancel")
        self.btn_close.clicked.connect(self.reject)
        btn_box.addWidget(self.btn_close)

        layout.addLayout(btn_box)

    def _on_resolve_link(self):
        url = self.txt_url.text().strip()
        if not url:
            QMessageBox.warning(self, "Input Required", "Please enter a valid channel link or ID.")
            return

        self.lbl_status.setText("Resolving channel entity with Telegram API...")
        self.btn_resolve.setEnabled(False)

        self._worker = ChannelWorker("resolve_link", self.db_manager, url=url)
        self._worker.sig_resolved.connect(self._on_resolved_success)
        self._worker.sig_error.connect(self._on_worker_error)
        self._worker.start()

    def _on_fetch_dialogs(self):
        self.lbl_status.setText("Fetching your joined channels and groups...")
        self.btn_fetch_dialogs.setEnabled(False)

        self._worker = ChannelWorker("fetch_dialogs", self.db_manager)
        self._worker.sig_dialogs_loaded.connect(self._on_dialogs_loaded)
        self._worker.sig_error.connect(self._on_worker_error)
        self._worker.start()

    def _on_resolved_success(self, data: dict):
        self.btn_resolve.setEnabled(True)
        ch_info: ChannelInfo = data["channel_info"]
        parsed = data["parsed"]

        self._resolved_ch_info = ch_info
        self._parsed_meta = parsed

        self.lbl_res_title.setText(f"Channel: {ch_info.title}")
        self.lbl_res_id.setText(f"Channel ID: {ch_info.channel_id} (Username: {ch_info.username or 'Private'})")
        msg_id_text = f"Message ID: {parsed.get('message_id')}" if parsed.get('message_id') else "Message ID: Full Channel"
        self.lbl_res_msg_id.setText(msg_id_text)

        self.result_card.setVisible(True)
        self.btn_select.setEnabled(True)
        self.lbl_status.setText("Channel resolved successfully!")

    def _on_dialogs_loaded(self, dialogs: list):
        self.btn_fetch_dialogs.setEnabled(True)
        self._all_dialogs = dialogs
        self.lbl_status.setText(f"Loaded {len(dialogs)} accessible channels/groups.")
        self._populate_dialog_list(dialogs)

    def _populate_dialog_list(self, dialogs: list):
        self.list_dialogs.clear()
        for d in dialogs:
            title = d["title"]
            cid = d["id"]
            user = f"@{d['username']}" if d.get("username") else "Private"
            item = QListWidgetItem(f"📁 {title} ({user}) [ID: {cid}]")
            item.setData(Qt.ItemDataRole.UserRole, d)
            self.list_dialogs.addItem(item)

    def _filter_dialogs(self, query: str):
        q = query.strip().lower()
        if not q:
            self._populate_dialog_list(self._all_dialogs)
            return
        filtered = [
            d for d in self._all_dialogs
            if q in d["title"].lower() or (d.get("username") and q in d["username"].lower()) or q in str(d["id"])
        ]
        self._populate_dialog_list(filtered)

    def _on_dialog_item_clicked(self, item: QListWidgetItem):
        d = item.data(Qt.ItemDataRole.UserRole)
        if not d:
            return
        ch_info = ChannelInfo(
            channel_id=d["id"],
            title=d["title"],
            username=d.get("username")
        )
        self._resolved_ch_info = ch_info
        self._parsed_meta = {"channel_id": d["id"], "username": d.get("username"), "message_id": None}
        self.btn_select.setEnabled(True)
        self.lbl_status.setText(f"Selected: {ch_info.title}")

    def _on_worker_error(self, err: str):
        self.btn_resolve.setEnabled(True)
        self.btn_fetch_dialogs.setEnabled(True)
        self.lbl_status.setText(f"Error: {err}")
        QMessageBox.warning(self, "Resolution Error", err)

    def _on_confirm_selection(self):
        if self._resolved_ch_info:
            self.channel_selected.emit(self._resolved_ch_info, self._parsed_meta)
            self.accept()

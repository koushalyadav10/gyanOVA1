"""
Share Dialog for Desktop GUI.
Displays Local Wi-Fi (LAN) and Public Cloudflare HTTPS streaming links
with one-click clipboard copying.
"""

import webbrowser
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QFrame, QApplication, QMessageBox
)
from PySide6.QtCore import Qt, QTimer
from core.share_tunnel import share_manager


class ShareDialog(QDialog):
    """Modern dark theme share dialog."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Share LMS Portal (Mobile, Tablet & Laptop)")
        self.setFixedSize(540, 420)
        self._init_ui()
        self._start_refresh_timer()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(24, 20, 24, 20)
        layout.setSpacing(16)

        # Title
        title = QLabel("🌐 Share Online LMS Streaming Portal")
        title.setStyleSheet("font-size: 16px; font-weight: bold; color: #f8fafc;")
        layout.addWidget(title)

        desc = QLabel(
            "Access and watch all 755 course videos and PDFs on any mobile phone, tablet, "
            "or laptop without downloading large files to your hard drive."
        )
        desc.setWordWrap(True)
        desc.setStyleSheet("font-size: 12px; color: #94a3b8;")
        layout.addWidget(desc)

        # 1. Local LAN card
        card_local = QFrame()
        card_local.setStyleSheet("background: #1e1e2d; border-radius: 8px; border: 1px solid rgba(255,255,255,0.08);")
        card_local_layout = QVBoxLayout(card_local)
        card_local_layout.setContentsMargins(14, 12, 14, 12)
        card_local_layout.setSpacing(8)

        lbl_loc = QLabel("📱 1. Local Wi-Fi Link (Same Network)")
        lbl_loc.setStyleSheet("font-weight: bold; color: #38bdf8; font-size: 13px;")
        card_local_layout.addWidget(lbl_loc)

        lbl_loc_desc = QLabel("Connect your phone/tablet to the same Wi-Fi and open this link:")
        lbl_loc_desc.setStyleSheet("color: #94a3b8; font-size: 11px;")
        card_local_layout.addWidget(lbl_loc_desc)

        row_loc = QHBoxLayout()
        self.txt_local = QLineEdit(share_manager.local_url)
        self.txt_local.setReadOnly(True)
        self.txt_local.setStyleSheet("background: #000; color: #38bdf8; padding: 6px 10px; border-radius: 4px; font-family: monospace;")
        row_loc.addWidget(self.txt_local)

        btn_copy_loc = QPushButton("Copy")
        btn_copy_loc.clicked.connect(lambda: self._copy_to_clip(self.txt_local.text()))
        row_loc.addWidget(btn_copy_loc)
        card_local_layout.addLayout(row_loc)
        layout.addWidget(card_local)

        # 2. Public Cloudflare Tunnel card
        card_pub = QFrame()
        card_pub.setStyleSheet("background: #1e1e2d; border-radius: 8px; border: 1px solid rgba(255,255,255,0.08);")
        card_pub_layout = QVBoxLayout(card_pub)
        card_pub_layout.setContentsMargins(14, 12, 14, 12)
        card_pub_layout.setSpacing(8)

        lbl_pub = QLabel("🌐 2. Public Cloudflare Link (Anywhere in the World)")
        lbl_pub.setStyleSheet("font-weight: bold; color: #f59e0b; font-size: 13px;")
        card_pub_layout.addWidget(lbl_pub)

        lbl_pub_desc = QLabel("Open from anywhere over Mobile 4G/5G or external Wi-Fi:")
        lbl_pub_desc.setStyleSheet("color: #94a3b8; font-size: 11px;")
        card_pub_layout.addWidget(lbl_pub_desc)

        row_pub = QHBoxLayout()
        self.txt_pub = QLineEdit(share_manager.public_url or "Creating tunnel... (fetching)")
        self.txt_pub.setReadOnly(True)
        self.txt_pub.setStyleSheet("background: #000; color: #f59e0b; padding: 6px 10px; border-radius: 4px; font-family: monospace;")
        row_pub.addWidget(self.txt_pub)

        btn_copy_pub = QPushButton("Copy")
        btn_copy_pub.clicked.connect(lambda: self._copy_to_clip(self.txt_pub.text()))
        row_pub.addWidget(btn_copy_pub)
        card_pub_layout.addLayout(row_pub)
        layout.addWidget(card_pub)

        # Bottom Buttons
        bottom_row = QHBoxLayout()
        btn_open = QPushButton("▶ Open Web Portal in Browser")
        btn_open.setStyleSheet("background: #e50914; color: white; font-weight: bold; padding: 8px 16px; border-radius: 6px;")
        btn_open.clicked.connect(lambda: webbrowser.open("http://localhost:8080"))
        bottom_row.addWidget(btn_open)

        bottom_row.addStretch()

        btn_close = QPushButton("Close")
        btn_close.clicked.connect(self.accept)
        bottom_row.addWidget(btn_close)
        layout.addLayout(bottom_row)

    def _start_refresh_timer(self):
        self.timer = QTimer(self)
        self.timer.timeout.connect(self._update_urls)
        self.timer.start(2000)

    def _update_urls(self):
        info = share_manager.get_share_info()
        self.txt_local.setText(info["local_url"])
        if info["public_url"] and not info["public_url"].startswith("Creating"):
            self.txt_pub.setText(info["public_url"])

    def _copy_to_clip(self, text: str):
        if not text or text.startswith("Creating"):
            return
        QApplication.clipboard().setText(text)
        QMessageBox.information(self, "Copied!", f"Link copied to clipboard:\n{text}")

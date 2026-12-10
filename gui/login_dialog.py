"""
Telegram Authentication Dialog.
Handles API credentials input, Phone OTP verification, and Two-Step Verification (2FA).
"""

from PySide6.QtCore import Qt, Signal, QThread
from PySide6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QGroupBox, QMessageBox, QFrame
)

from core.telegram_client import telegram_auth
from config.settings import settings
from utils.logger import setup_logger

logger = setup_logger("login_dialog")


class AuthWorker(QThread):
    """Background worker for non-blocking Telegram authentication operations."""
    sig_result = Signal(dict)

    def __init__(self, action: str, **kwargs):
        super().__init__()
        self.action = action
        self.kwargs = kwargs

    def run(self):
        try:
            if self.action == "request_otp":
                res = telegram_auth.request_otp(
                    api_id=self.kwargs["api_id"],
                    api_hash=self.kwargs["api_hash"],
                    phone=self.kwargs["phone"]
                )
                self.sig_result.emit({"action": "request_otp", "data": res})

            elif self.action == "submit_otp":
                res = telegram_auth.submit_otp(code=self.kwargs["code"])
                self.sig_result.emit({"action": "submit_otp", "data": res})

            elif self.action == "submit_2fa":
                res = telegram_auth.submit_2fa_password(password=self.kwargs["password"])
                self.sig_result.emit({"action": "submit_2fa", "data": res})

            elif self.action == "check_session":
                is_auth, user_info = telegram_auth.check_existing_session(
                    api_id=self.kwargs["api_id"],
                    api_hash=self.kwargs["api_hash"]
                )
                self.sig_result.emit({
                    "action": "check_session",
                    "data": {"status": "success" if is_auth else "unauthorized", "user": user_info}
                })
        except Exception as e:
            logger.error(f"AuthWorker error ({self.action}): {e}")
            self.sig_result.emit({"action": self.action, "data": {"status": "error", "message": str(e)}})


class LoginDialog(QDialog):
    """Modal dialog for logging into Telegram and managing account sessions."""
    authenticated = Signal(dict)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Telegram Account Authentication")
        self.resize(460, 480)
        self.setModal(True)

        self._worker: AuthWorker = None
        self._init_ui()
        self._load_saved_creds()

    def _init_ui(self):
        layout = QVBoxLayout(self)
        layout.setSpacing(14)
        layout.setContentsMargins(20, 20, 20, 20)

        # Header info
        header_lbl = QLabel("Connect Telegram Account")
        header_lbl.setStyleSheet("font-size: 16px; font-weight: 700; color: #F8FAFC;")
        layout.addWidget(header_lbl)

        info_lbl = QLabel(
            "Enter your Telegram API credentials (from my.telegram.org) and phone number to authenticate."
        )
        info_lbl.setWordWrap(True)
        info_lbl.setStyleSheet("color: #94A3B8; font-size: 12px;")
        layout.addWidget(info_lbl)

        # 1. API Credentials Group
        cred_group = QGroupBox("1. API Credentials")
        cred_layout = QVBoxLayout(cred_group)
        cred_layout.setSpacing(8)

        # API ID
        self.txt_api_id = QLineEdit()
        self.txt_api_id.setPlaceholderText("API ID (e.g. 1234567)")
        cred_layout.addWidget(QLabel("Telegram API ID:"))
        cred_layout.addWidget(self.txt_api_id)

        # API Hash
        self.txt_api_hash = QLineEdit()
        self.txt_api_hash.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_api_hash.setPlaceholderText("API Hash (e.g. 0123456789abcdef0123456789abcdef)")
        cred_layout.addWidget(QLabel("Telegram API Hash:"))
        cred_layout.addWidget(self.txt_api_hash)

        layout.addWidget(cred_group)

        # 2. Phone & OTP Group
        auth_group = QGroupBox("2. Authentication")
        auth_layout = QVBoxLayout(auth_group)
        auth_layout.setSpacing(8)

        # Phone Number
        self.txt_phone = QLineEdit()
        self.txt_phone.setPlaceholderText("+1234567890 (with country code)")
        auth_layout.addWidget(QLabel("Phone Number:"))
        
        phone_btn_layout = QHBoxLayout()
        phone_btn_layout.addWidget(self.txt_phone)
        self.btn_send_otp = QPushButton("Send OTP")
        self.btn_send_otp.setProperty("class", "primary-btn")
        self.btn_send_otp.clicked.connect(self._on_send_otp)
        phone_btn_layout.addWidget(self.btn_send_otp)
        auth_layout.addLayout(phone_btn_layout)

        # OTP Code
        self.txt_otp = QLineEdit()
        self.txt_otp.setPlaceholderText("Enter 5-digit Telegram code")
        self.txt_otp.setEnabled(False)
        auth_layout.addWidget(QLabel("Verification Code (OTP):"))

        otp_btn_layout = QHBoxLayout()
        otp_btn_layout.addWidget(self.txt_otp)
        self.btn_verify_otp = QPushButton("Verify Code")
        self.btn_verify_otp.setEnabled(False)
        self.btn_verify_otp.clicked.connect(self._on_verify_otp)
        otp_btn_layout.addWidget(self.btn_verify_otp)
        auth_layout.addLayout(otp_btn_layout)

        # 2FA Password
        self.lbl_2fa = QLabel("Two-Step Verification Password (if enabled):")
        self.lbl_2fa.setVisible(False)
        self.txt_2fa = QLineEdit()
        self.txt_2fa.setEchoMode(QLineEdit.EchoMode.Password)
        self.txt_2fa.setPlaceholderText("Enter your 2FA cloud password")
        self.txt_2fa.setVisible(False)
        self.btn_verify_2fa = QPushButton("Submit 2FA Password")
        self.btn_verify_2fa.setProperty("class", "primary-btn")
        self.btn_verify_2fa.setVisible(False)
        self.btn_verify_2fa.clicked.connect(self._on_verify_2fa)

        auth_layout.addWidget(self.lbl_2fa)
        auth_layout.addWidget(self.txt_2fa)
        auth_layout.addWidget(self.btn_verify_2fa)

        layout.addWidget(auth_group)

        # Status Label
        self.lbl_status = QLabel("")
        self.lbl_status.setWordWrap(True)
        self.lbl_status.setStyleSheet("color: #38BDF8; font-weight: 500;")
        layout.addWidget(self.lbl_status)

        # Bottom Buttons
        btn_box = QHBoxLayout()
        self.btn_check_saved = QPushButton("Reconnect Saved Session")
        self.btn_check_saved.clicked.connect(self._on_check_saved_session)
        btn_box.addWidget(self.btn_check_saved)

        btn_box.addStretch()

        self.btn_cancel = QPushButton("Close")
        self.btn_cancel.clicked.connect(self.reject)
        btn_box.addWidget(self.btn_cancel)

        layout.addLayout(btn_box)

    def _load_saved_creds(self):
        if settings.api_id:
            self.txt_api_id.setText(str(settings.api_id))
        if settings.api_hash:
            self.txt_api_hash.setText(settings.api_hash)

    def _validate_api_creds(self) -> bool:
        api_id_text = self.txt_api_id.text().strip()
        api_hash = self.txt_api_hash.text().strip()

        if not api_id_text.isdigit():
            QMessageBox.warning(self, "Invalid API ID", "API ID must be a numeric integer.")
            return False
        if not api_hash or len(api_hash) < 16:
            QMessageBox.warning(self, "Invalid API Hash", "Please enter a valid Telegram API Hash string.")
            return False

        # Save to runtime settings
        settings.api_id = int(api_id_text)
        settings.api_hash = api_hash
        settings.save()
        return True

    def _on_send_otp(self):
        if not self._validate_api_creds():
            return

        phone = self.txt_phone.text().strip()
        if not phone or len(phone) < 7:
            QMessageBox.warning(self, "Invalid Phone", "Please enter your phone number with country code (e.g. +1234567890).")
            return

        self.lbl_status.setText("Sending verification code request...")
        self.btn_send_otp.setEnabled(False)

        self._worker = AuthWorker("request_otp", api_id=settings.api_id, api_hash=settings.api_hash, phone=phone)
        self._worker.sig_result.connect(self._handle_auth_result)
        self._worker.start()

    def _on_verify_otp(self):
        code = self.txt_otp.text().strip()
        if not code:
            QMessageBox.warning(self, "Missing Code", "Please enter the verification code you received.")
            return

        self.lbl_status.setText("Verifying OTP code...")
        self.btn_verify_otp.setEnabled(False)

        self._worker = AuthWorker("submit_otp", code=code)
        self._worker.sig_result.connect(self._handle_auth_result)
        self._worker.start()

    def _on_verify_2fa(self):
        pwd = self.txt_2fa.text()
        if not pwd:
            QMessageBox.warning(self, "Missing Password", "Please enter your 2-Step Verification password.")
            return

        self.lbl_status.setText("Verifying 2FA password...")
        self.btn_verify_2fa.setEnabled(False)

        self._worker = AuthWorker("submit_2fa", password=pwd)
        self._worker.sig_result.connect(self._handle_auth_result)
        self._worker.start()

    def _on_check_saved_session(self):
        if not self._validate_api_creds():
            return

        self.lbl_status.setText("Connecting to saved Telegram session...")
        self.btn_check_saved.setEnabled(False)

        self._worker = AuthWorker("check_session", api_id=settings.api_id, api_hash=settings.api_hash)
        self._worker.sig_result.connect(self._handle_auth_result)
        self._worker.start()

    def _handle_auth_result(self, result: dict):
        action = result.get("action")
        data = result.get("data", {})
        status = data.get("status")

        self.btn_send_otp.setEnabled(True)
        self.btn_verify_otp.setEnabled(True)
        self.btn_verify_2fa.setEnabled(True)
        self.btn_check_saved.setEnabled(True)

        if action == "request_otp":
            if status == "ok":
                self.lbl_status.setText("Code sent! Check your Telegram app or SMS.")
                self.txt_otp.setEnabled(True)
                self.btn_verify_otp.setEnabled(True)
                self.txt_otp.setFocus()
            elif status == "flood_wait":
                self.lbl_status.setText(f"Telegram FloodWait: wait {data.get('seconds', 60)}s.")
                QMessageBox.warning(self, "Rate Limited", data.get("message", "Too many attempts."))
            else:
                self.lbl_status.setText(f"Error: {data.get('message', 'Failed to send OTP')}")
                QMessageBox.critical(self, "Error", data.get("message", "Failed to send OTP"))

        elif action == "submit_otp":
            if status == "success":
                user = data.get("user", {})
                self.lbl_status.setText(f"Authenticated as {user.get('name')} ({user.get('username')})")
                QMessageBox.information(self, "Success", f"Logged in successfully as {user.get('name')}!")
                self.authenticated.emit(user)
                self.accept()
            elif status == "2fa_required":
                self.lbl_status.setText("Two-Step Verification password required.")
                self.lbl_2fa.setVisible(True)
                self.txt_2fa.setVisible(True)
                self.btn_verify_2fa.setVisible(True)
                self.txt_2fa.setFocus()
            else:
                self.lbl_status.setText(f"Error: {data.get('message', 'Invalid code')}")
                QMessageBox.warning(self, "Auth Failed", data.get("message", "Invalid code"))

        elif action == "submit_2fa":
            if status == "success":
                user = data.get("user", {})
                self.lbl_status.setText(f"Authenticated as {user.get('name')}")
                QMessageBox.information(self, "Success", f"Logged in successfully as {user.get('name')}!")
                self.authenticated.emit(user)
                self.accept()
            else:
                self.lbl_status.setText(f"2FA Error: {data.get('message', 'Incorrect password')}")
                QMessageBox.warning(self, "2FA Failed", data.get("message", "Incorrect password"))

        elif action == "check_session":
            if status == "success":
                user = data.get("user", {})
                self.lbl_status.setText(f"Session valid: {user.get('name')} ({user.get('username')})")
                QMessageBox.information(self, "Session Connected", f"Reconnected as {user.get('name')} without OTP login.")
                self.authenticated.emit(user)
                self.accept()
            else:
                self.lbl_status.setText("No saved session or session expired. Please send OTP.")
                QMessageBox.information(self, "Notice", "No active session found. Please enter phone number and click Send OTP.")

"""
Telegram Course Video Downloader & Smart Organizer
Application Entry Point.
"""

import sys
import os
from pathlib import Path

# Add project root to sys.path
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from PySide6.QtWidgets import QApplication
from PySide6.QtCore import Qt
from PySide6.QtGui import QIcon

from config.settings import settings, LOGS_DIR
from utils.logger import setup_logger
from gui.main_window import MainWindow
from gui.styles import DARK_THEME_QSS
from core.telegram_client import telegram_auth, _async_bridge
from web.server_runner import ensure_web_server_running
from core.share_tunnel import share_manager

logger = setup_logger("app_main", log_dir=LOGS_DIR)


def main():
    if "--web" in sys.argv:
        import uvicorn
        logger.info("Starting headless web portal...")
        share_manager.start_public_tunnel_async()
        uvicorn.run("web.server:app", host="0.0.0.0", port=8080, log_level="info")
        return

    logger.info("Initializing Telegram Course Video Downloader & Streaming LMS...")
    # Start web streaming portal in background
    ensure_web_server_running()

    # Enable high-DPI scaling
    QApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough
    )

    app = QApplication(sys.argv)
    app.setApplicationName("Telegram Course Video Downloader")
    app.setOrganizationName("EduCourse")
    app.setStyleSheet(DARK_THEME_QSS)

    window = MainWindow()
    window.show()

    try:
        exit_code = app.exec()
    finally:
        logger.info("Application shutting down. Disconnecting Telegram client...")
        try:
            telegram_auth.disconnect()
            _async_bridge.stop()
        except Exception as e:
            logger.warning(f"Shutdown cleanup warning: {e}")

    sys.exit(exit_code)


if __name__ == "__main__":
    main()

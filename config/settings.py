"""
Global configuration and environment settings for Telegram Course Video Downloader.
Handles path resolution, Telegram API defaults, concurrency limits, and persistence.
"""

import os
import json
from pathlib import Path
from typing import Dict, Any, Optional
from dotenv import load_dotenv

# Base paths
APP_DIR = Path(__file__).resolve().parent.parent
CONFIG_DIR = APP_DIR / "config"
DATA_DIR = APP_DIR / "data"
SESSIONS_DIR = APP_DIR / "sessions"
LOGS_DIR = APP_DIR / "logs"
DEFAULT_DOWNLOAD_DIR = APP_DIR / "Telegram_Courses"
DATABASE_PATH = DATA_DIR / "courses.db"
CONFIG_FILE = CONFIG_DIR / "user_config.json"

# Ensure runtime directories exist
for folder in [CONFIG_DIR, DATA_DIR, SESSIONS_DIR, LOGS_DIR, DEFAULT_DOWNLOAD_DIR]:
    folder.mkdir(parents=True, exist_ok=True)

# Load environment variables if .env exists
ENV_FILE = APP_DIR / ".env"
if ENV_FILE.exists():
    load_dotenv(ENV_FILE)

# Supported media extensions
SUPPORTED_VIDEO_EXTENSIONS = {
    ".mp4", ".mkv", ".avi", ".mov", ".flv", ".wmv", ".webm", ".ts", ".m4v"
}

SUPPORTED_DOCUMENT_EXTENSIONS = {
    ".pdf", ".zip", ".doc", ".docx", ".epub"
}

SUPPORTED_ALL_EXTENSIONS = SUPPORTED_VIDEO_EXTENSIONS | SUPPORTED_DOCUMENT_EXTENSIONS

SUPPORTED_VIDEO_MIMES = {
    "video/mp4",
    "video/x-matroska",
    "video/quicktime",
    "video/x-msvideo",
    "video/webm",
    "video/mp2t",
    "video/x-flv"
}

SUPPORTED_DOCUMENT_MIMES = {
    "application/pdf",
    "application/zip",
    "application/x-zip-compressed",
    "application/msword",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
}


class AppSettings:
    """Application runtime settings with persistent JSON storage."""

    def __init__(self):
        self.api_id: Optional[int] = None
        self.api_hash: Optional[str] = None
        self.download_dir: Path = DEFAULT_DOWNLOAD_DIR
        self.max_concurrent_downloads: int = 1
        self.chunk_size: int = 512 * 1024  # 512 KB
        self.safe_test_mode: bool = False
        self.grouping_window: int = 5  # Max preceding messages to search for chapter titles
        self.flood_wait_threshold: int = 60  # Auto wait up to 60s
        self.session_name: str = "telegram_downloader_user"

        # Load from environment or json config
        self._load_from_sources()

    def _load_from_sources(self):
        # 1. From environment variables
        env_api_id = os.getenv("TELEGRAM_API_ID")
        if env_api_id and env_api_id.isdigit():
            self.api_id = int(env_api_id)
        self.api_hash = os.getenv("TELEGRAM_API_HASH") or None

        env_dl_dir = os.getenv("DOWNLOAD_DIR")
        if env_dl_dir:
            self.download_dir = Path(env_dl_dir).resolve()

        # 2. From user_config.json
        if CONFIG_FILE.exists():
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    if data.get("api_id"):
                        self.api_id = int(data["api_id"])
                    if data.get("api_hash"):
                        self.api_hash = str(data["api_hash"]).strip()
                    if data.get("download_dir"):
                        self.download_dir = Path(data["download_dir"]).resolve()
                    if "max_concurrent_downloads" in data:
                        self.max_concurrent_downloads = max(1, min(5, int(data["max_concurrent_downloads"])))
                    if "safe_test_mode" in data:
                        self.safe_test_mode = bool(data["safe_test_mode"])
                    if "grouping_window" in data:
                        self.grouping_window = int(data["grouping_window"])
            except Exception:
                pass

    def save(self):
        """Persists user configuration."""
        data = {
            "api_id": self.api_id,
            "api_hash": self.api_hash,
            "download_dir": str(self.download_dir),
            "max_concurrent_downloads": self.max_concurrent_downloads,
            "safe_test_mode": self.safe_test_mode,
            "grouping_window": self.grouping_window
        }
        try:
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception:
            pass

    @property
    def session_path(self) -> Path:
        """Full path to SQLite session file used by Telethon."""
        return SESSIONS_DIR / self.session_name


# Global singleton settings instance
settings = AppSettings()

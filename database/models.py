"""
Data models and dataclasses for Telegram Course Downloader & Streaming LMS Portal.
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from typing import Optional, Dict, Any, List


class DownloadStatus(str, Enum):
    PENDING = "pending"
    DOWNLOADING = "downloading"
    COMPLETED = "completed"
    PAUSED = "paused"
    FAILED = "failed"
    SKIPPED = "skipped"


class WatchStatus(str, Enum):
    UNWATCHED = "unwatched"
    WATCHING = "watching"
    WATCHED = "watched"


@dataclass
class ChannelInfo:
    channel_id: int
    title: str
    username: Optional[str] = None
    access_hash: Optional[int] = None
    last_scanned_message_id: int = 0
    total_messages_scanned: int = 0
    last_scanned_at: Optional[str] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class VideoRecord:
    channel_id: int
    message_id: int
    message_date: str
    original_caption: str = ""
    original_filename: str = ""
    mime_type: str = "video/mp4"
    file_size: int = 0
    duration_seconds: int = 0
    subject: str = "Unclassified"
    chapter: str = "General"
    sequence_index: int = 1
    resolved_filename: str = ""
    local_file_path: str = ""
    download_status: str = DownloadStatus.PENDING.value
    downloaded_bytes: int = 0
    error_message: Optional[str] = None
    download_timestamp: Optional[str] = None
    is_classified: bool = False
    confidence_score: float = 0.0
    # LMS & Streaming Extensions
    watch_status: str = WatchStatus.UNWATCHED.value
    watch_count: int = 0
    last_watched_at: Optional[str] = None
    watch_progress_secs: int = 0
    is_new: bool = False
    id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @property
    def is_pdf(self) -> bool:
        return "pdf" in self.mime_type.lower() or self.original_filename.lower().endswith(".pdf")

    @property
    def is_dpp(self) -> bool:
        combined = f"{self.original_caption} {self.original_filename} {self.resolved_filename}".lower()
        return "dpp" in combined or "practice sheet" in combined

    @property
    def is_test(self) -> bool:
        combined = f"{self.original_caption} {self.original_filename} {self.resolved_filename}".lower()
        return any(k in combined for k in ["test", "quiz", "practice set", "mock"])

    @property
    def progress_percentage(self) -> float:
        if self.file_size <= 0:
            return 100.0 if self.download_status == DownloadStatus.COMPLETED.value else 0.0
        return min(100.0, max(0.0, (self.downloaded_bytes / self.file_size) * 100.0))


@dataclass
class QuizRecord:
    channel_id: int
    message_id: int
    title: str
    subject: str
    chapter: str
    score_obtained: float = 0.0
    max_score: float = 20.0
    attempt_count: int = 0
    status: str = "unattempted"
    notes: str = ""
    last_attempted_at: Optional[str] = None
    id: Optional[int] = None

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    @property
    def score_percentage(self) -> float:
        if self.max_score <= 0:
            return 0.0
        return round((self.score_obtained / self.max_score) * 100.0, 1)


@dataclass
class FolderNode:
    """Represents a virtual or materialized folder node in the organization preview."""
    name: str
    path: str
    is_subject: bool = False
    is_chapter: bool = False
    video_count: int = 0
    children: Dict[str, "FolderNode"] = field(default_factory=dict)
    videos: list = field(default_factory=list)

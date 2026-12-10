"""
Utility functions for file path sanitization, size/speed formatting, and sequential video naming.
Ensures full compatibility with Windows path naming conventions and prevents file collisions.
"""

import os
import re
from pathlib import Path
from typing import Optional, Tuple

# Characters prohibited in Windows file and directory names
# \ / : * ? " < > |
WINDOWS_INVALID_CHARS_REGEX = re.compile(r'[\\/:*?"<>|\r\n\t]+')
RESERVED_NAMES = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


def sanitize_filename(name: str, max_length: int = 180, default: str = "untitled") -> str:
    """
    Sanitizes a string to make it safe for use as a Windows file or folder name.
    - Strips invalid characters
    - Trims whitespace and trailing dots
    - Avoids reserved Windows names
    - Enforces length limits
    """
    if not name or not isinstance(name, str):
        return default

    # Replace invalid characters with underscore or dash
    cleaned = WINDOWS_INVALID_CHARS_REGEX.sub(" ", name)
    # Collapse multiple spaces
    cleaned = re.sub(r'\s+', ' ', cleaned).strip(" .")

    if not cleaned:
        cleaned = default

    # Check for reserved filenames in Windows (case-insensitive)
    base_check = cleaned.split(".")[0].upper()
    if base_check in RESERVED_NAMES:
        cleaned = f"_{cleaned}"

    # Truncate if exceeds max length while preserving extension if present
    if len(cleaned) > max_length:
        parts = cleaned.rsplit(".", 1)
        if len(parts) == 2 and len(parts[1]) <= 6:
            stem, ext = parts
            allowed_stem_len = max_length - len(ext) - 1
            cleaned = f"{stem[:allowed_stem_len].rstrip(' .')}.{ext}"
        else:
            cleaned = cleaned[:max_length].rstrip(" .")

    return cleaned or default


def format_bytes(size_bytes: Optional[int]) -> str:
    """Formats raw byte count into a human-readable string (KB, MB, GB)."""
    if size_bytes is None or size_bytes < 0:
        return "0 B"
    units = ["B", "KB", "MB", "GB", "TB"]
    size = float(size_bytes)
    idx = 0
    while size >= 1024.0 and idx < len(units) - 1:
        size /= 1024.0
        idx += 1
    return f"{size:.2f} {units[idx]}"


def format_speed(bytes_per_sec: float) -> str:
    """Formats download speed in bytes/sec into human-readable string."""
    return f"{format_bytes(int(bytes_per_sec))}/s"


def format_eta(seconds: Optional[float]) -> str:
    """Formats remaining seconds into HH:MM:SS or MM:SS."""
    if seconds is None or seconds < 0 or seconds > 86400 * 7:
        return "--:--"
    secs = int(seconds)
    hours, rem = divmod(secs, 3600)
    minutes, seconds = divmod(rem, 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{seconds:02d}"
    return f"{minutes:02d}:{seconds:02d}"


def generate_sequential_filename(
    index: int,
    title: str,
    original_filename: Optional[str] = None,
    preferred_ext: str = ".mp4"
) -> str:
    """
    Generates a sequential filename following format:
    '01 - Original Telegram Title.mp4'
    Preserves original extension if available, otherwise defaults to preferred_ext.
    """
    # Determine extension
    ext = preferred_ext
    if original_filename and "." in original_filename:
        ext = "." + original_filename.rsplit(".", 1)[1].lower()
    elif preferred_ext and not preferred_ext.startswith("."):
        ext = f".{preferred_ext}"

    # Clean title
    clean_title = sanitize_filename(title, max_length=150)
    # If title already contains the extension, remove it before appending
    if clean_title.lower().endswith(ext.lower()):
        clean_title = clean_title[:-len(ext)].strip()

    # Form sequential prefix '01 - '
    prefix = f"{index:02d} - "
    return f"{prefix}{clean_title}{ext}"


def get_non_colliding_path(target_path: Path) -> Path:
    """
    Returns target_path if it doesn't exist.
    If it exists, appends _1, _2, etc., before the suffix to prevent overwriting.
    """
    if not target_path.exists():
        return target_path

    parent = target_path.parent
    stem = target_path.stem
    suffix = target_path.suffix

    counter = 1
    while True:
        candidate = parent / f"{stem}_{counter}{suffix}"
        if not candidate.exists():
            return candidate
        counter += 1

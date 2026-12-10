"""
Logger utility with credential sanitization and thread-safe logging.
Ensures sensitive Telegram authentication credentials are never exposed in log outputs.
"""

import logging
import os
import re
import sys
from pathlib import Path
from typing import Optional

# Sensitive patterns to redact
SENSITIVE_PATTERNS = [
    (re.compile(r'(api_hash["\']?\s*[:=]\s*["\']?)([a-fA-F0-9]{20,40})(["\']?)', re.IGNORECASE), r'\1[REDACTED_HASH]\3'),
    (re.compile(r'(password["\']?\s*[:=]\s*["\']?)([^"\'\s,]+)(["\']?)', re.IGNORECASE), r'\1[REDACTED_PASSWORD]\3'),
    (re.compile(r'(code["\']?\s*[:=]\s*["\']?)(\d{4,6})(["\']?)', re.IGNORECASE), r'\1[REDACTED_OTP]\3'),
    (re.compile(r'(phone["\']?\s*[:=]\s*["\']?)\+?(\d{8,15})(["\']?)', re.IGNORECASE), r'\1+***REDACTED***\3'),
    (re.compile(r'(\b\+?[1-9]\d{1,14}\b)'), r'+***REDACTED_PHONE***'),
    (re.compile(r'(session[_\w]*["\']?\s*[:=]\s*["\']?)(1[0-9a-zA-Z\-_=]{40,})(["\']?)', re.IGNORECASE), r'\1[REDACTED_SESSION]\3'),
]


class SanitizingFilter(logging.Filter):
    """Filter that strips out sensitive tokens, credentials, and passwords."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.sanitize(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: self.sanitize(str(v)) if isinstance(v, str) else v for k, v in record.args.items()}
            elif isinstance(record.args, tuple):
                record.args = tuple(self.sanitize(str(v)) if isinstance(v, str) else v for v in record.args)
        return True

    @staticmethod
    def sanitize(text: str) -> str:
        for pattern, replacement in SENSITIVE_PATTERNS:
            text = pattern.sub(replacement, text)
        return text


_loggers = {}


def setup_logger(name: str = "telegram_downloader", log_dir: Optional[Path] = None, level: int = logging.INFO) -> logging.Logger:
    """Configures and returns a thread-safe logger with sanitizing filter."""
    if name in _loggers:
        return _loggers[name]

    logger = logging.getLogger(name)
    logger.setLevel(level)
    logger.propagate = False

    # Prevent duplicate handlers
    if not logger.handlers:
        formatter = logging.Formatter(
            fmt="%(asctime)s [%(levelname)s] [%(name)s] %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S"
        )
        sanitizer = SanitizingFilter()

        # Console handler
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(level)
        console_handler.setFormatter(formatter)
        console_handler.addFilter(sanitizer)
        logger.addHandler(console_handler)

        # File handler (if directory specified)
        if log_dir:
            log_dir.mkdir(parents=True, exist_ok=True)
            log_file = log_dir / "app.log"
            file_handler = logging.FileHandler(str(log_file), encoding="utf-8")
            file_handler.setLevel(logging.DEBUG)
            file_handler.setFormatter(formatter)
            file_handler.addFilter(sanitizer)
            logger.addHandler(file_handler)

    _loggers[name] = logger
    return logger

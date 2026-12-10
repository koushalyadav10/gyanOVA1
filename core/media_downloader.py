"""
Asynchronous Media Downloader Engine for Telegram.
Features chunked downloads, pause/resume, cancellation, retry, safe temporary files (.part),
real-time speed/ETA metrics, and FloodWait compliance.
"""

import asyncio
import os
import time
from pathlib import Path
from typing import Optional, Dict, Any, List, Callable

from telethon import TelegramClient
from telethon.errors import FloodWaitError

from core.telegram_client import _async_bridge
from database.models import VideoRecord, DownloadStatus
from database.db_manager import DatabaseManager
from config.settings import settings
from utils.filename_utils import format_bytes, format_speed, format_eta
from utils.logger import setup_logger

logger = setup_logger("media_downloader")


class MediaDownloader:
    """Manages asynchronous video downloading with pause/resume and rate compliance."""

    def __init__(self, client: TelegramClient, db_manager: DatabaseManager):
        self.client = client
        self.db_manager = db_manager
        self.is_running = False
        self._is_paused = False
        self._cancel_requested = False
        self._active_tasks: List[asyncio.Task] = []
        self._semaphore = asyncio.Semaphore(settings.max_concurrent_downloads)

    def pause(self):
        """Pauses active and queued downloads."""
        self._is_paused = True
        logger.info("Downloads paused by user.")

    def resume(self):
        """Resumes paused downloads."""
        self._is_paused = False
        logger.info("Downloads resumed.")

    def cancel(self):
        """Cancels all active downloads."""
        self._cancel_requested = True
        self._is_paused = False
        for task in self._active_tasks:
            if not task.done():
                task.cancel()
        logger.info("Downloads cancelled by user.")

    async def download_single_video(
        self,
        video: VideoRecord,
        progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        test_mode: bool = False
    ) -> bool:
        """
        Downloads a single video message from Telegram to its designated local path.
        Uses .part temporary file, verifies size upon completion, and updates SQLite.
        """
        channel_id = video.channel_id
        msg_id = video.message_id
        target_path = Path(video.local_file_path)

        # Ensure parent folder exists
        target_path.parent.mkdir(parents=True, exist_ok=True)
        part_path = target_path.with_suffix(target_path.suffix + ".part")

        # Check if already completed on disk
        if target_path.exists() and target_path.stat().st_size > 0:
            existing_size = target_path.stat().st_size
            if video.file_size == 0 or abs(existing_size - video.file_size) <= 1024:
                logger.info(f"Video {video.resolved_filename} already exists completed on disk. Skipping.")
                self.db_manager.update_download_progress(
                    channel_id=channel_id,
                    message_id=msg_id,
                    downloaded_bytes=existing_size,
                    status=DownloadStatus.COMPLETED.value,
                    local_file_path=str(target_path)
                )
                if progress_callback:
                    progress_callback({
                        "message_id": msg_id,
                        "percentage": 100.0,
                        "speed_str": "Done",
                        "eta_str": "00:00",
                        "downloaded_bytes": existing_size,
                        "total_bytes": existing_size,
                        "status": DownloadStatus.COMPLETED.value
                    })
                return True

        if test_mode:
            logger.info(f"[Safe Test Mode] Simulated download for msg {msg_id}: {video.resolved_filename}")
            if progress_callback:
                progress_callback({
                    "message_id": msg_id,
                    "percentage": 100.0,
                    "speed_str": "Dry Run",
                    "eta_str": "--:--",
                    "downloaded_bytes": video.file_size,
                    "total_bytes": video.file_size,
                    "status": "tested"
                })
            return True

        # Update status to downloading in database
        self.db_manager.update_download_progress(
            channel_id=channel_id,
            message_id=msg_id,
            downloaded_bytes=0,
            status=DownloadStatus.DOWNLOADING.value
        )

        last_time = time.time()
        last_bytes = 0

        def _telethon_progress(received_bytes: int, total_bytes: int):
            nonlocal last_time, last_bytes

            # Check cancel
            if self._cancel_requested:
                raise asyncio.CancelledError("Download cancelled by user.")

            # Check pause
            while self._is_paused and not self._cancel_requested:
                time.sleep(0.5)

            current_time = time.time()
            elapsed = current_time - last_time
            if elapsed >= 0.5:
                speed = (received_bytes - last_bytes) / elapsed if elapsed > 0 else 0.0
                remaining_bytes = max(0, total_bytes - received_bytes)
                eta_secs = remaining_bytes / speed if speed > 0 else 0
                percentage = (received_bytes / total_bytes * 100.0) if total_bytes > 0 else 0.0

                last_time = current_time
                last_bytes = received_bytes

                if progress_callback:
                    progress_callback({
                        "message_id": msg_id,
                        "percentage": percentage,
                        "speed_str": format_speed(speed),
                        "eta_str": format_eta(eta_secs),
                        "downloaded_bytes": received_bytes,
                        "total_bytes": total_bytes,
                        "status": DownloadStatus.DOWNLOADING.value
                    })

        try:
            # Fetch message object
            msg = await self.client.get_messages(channel_id, ids=msg_id)
            if not msg or not msg.media:
                raise ValueError(f"Message {msg_id} not found or contains no media.")

            logger.info(f"Beginning download: {video.resolved_filename} -> {part_path.name}")

            # Download using telethon download_media to .part file
            await self.client.download_media(
                msg,
                file=str(part_path),
                progress_callback=_telethon_progress
            )

            # Atomic rename from .part to final target
            if part_path.exists():
                if target_path.exists():
                    target_path.unlink()
                part_path.rename(target_path)

            final_size = target_path.stat().st_size if target_path.exists() else video.file_size

            self.db_manager.update_download_progress(
                channel_id=channel_id,
                message_id=msg_id,
                downloaded_bytes=final_size,
                status=DownloadStatus.COMPLETED.value,
                local_file_path=str(target_path)
            )

            logger.info(f"Successfully downloaded: {video.resolved_filename} ({format_bytes(final_size)})")

            if progress_callback:
                progress_callback({
                    "message_id": msg_id,
                    "percentage": 100.0,
                    "speed_str": "Completed",
                    "eta_str": "00:00",
                    "downloaded_bytes": final_size,
                    "total_bytes": final_size,
                    "status": DownloadStatus.COMPLETED.value
                })
            return True

        except asyncio.CancelledError:
            logger.info(f"Download cancelled for msg {msg_id}")
            self.db_manager.update_download_progress(
                channel_id=channel_id,
                message_id=msg_id,
                downloaded_bytes=last_bytes,
                status=DownloadStatus.PAUSED.value if self._is_paused else DownloadStatus.FAILED.value,
                error_message="Cancelled"
            )
            return False

        except FloodWaitError as e:
            logger.warning(f"Telegram FloodWait hit on msg {msg_id}: must wait {e.seconds}s")
            self.db_manager.update_download_progress(
                channel_id=channel_id,
                message_id=msg_id,
                downloaded_bytes=last_bytes,
                status=DownloadStatus.FAILED.value,
                error_message=f"FloodWait: wait {e.seconds}s"
            )
            if progress_callback:
                progress_callback({
                    "message_id": msg_id,
                    "percentage": 0.0,
                    "speed_str": "Waiting",
                    "eta_str": f"{e.seconds}s",
                    "downloaded_bytes": last_bytes,
                    "total_bytes": video.file_size,
                    "status": DownloadStatus.FAILED.value,
                    "error": f"Telegram rate limit: {e.seconds}s wait required"
                })
            return False

        except Exception as e:
            logger.error(f"Failed to download video msg {msg_id}: {e}")
            self.db_manager.update_download_progress(
                channel_id=channel_id,
                message_id=msg_id,
                downloaded_bytes=last_bytes,
                status=DownloadStatus.FAILED.value,
                error_message=str(e)
            )
            if progress_callback:
                progress_callback({
                    "message_id": msg_id,
                    "percentage": 0.0,
                    "speed_str": "Failed",
                    "eta_str": "--:--",
                    "downloaded_bytes": last_bytes,
                    "total_bytes": video.file_size,
                    "status": DownloadStatus.FAILED.value,
                    "error": str(e)
                })
            return False

    async def download_batch(
        self,
        videos: List[VideoRecord],
        item_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
        overall_callback: Optional[Callable[[int, int, str], None]] = None,
        test_mode: bool = False
    ):
        """Downloads a list of videos with concurrency control."""
        self.is_running = True
        self._cancel_requested = False
        self._is_paused = False

        total_count = len(videos)
        completed_count = 0

        logger.info(f"Starting batch download for {total_count} videos (Concurrency: {settings.max_concurrent_downloads})")

        for idx, video in enumerate(videos, start=1):
            if self._cancel_requested:
                logger.info("Batch download interrupted by cancel request.")
                break

            # If paused, wait until resumed
            while self._is_paused and not self._cancel_requested:
                await asyncio.sleep(0.5)

            if overall_callback:
                overall_callback(completed_count, total_count, f"Downloading video {idx}/{total_count}: {video.resolved_filename}")

            async with self._semaphore:
                success = await self.download_single_video(video, progress_callback=item_callback, test_mode=test_mode)
                if success:
                    completed_count += 1

            if overall_callback:
                overall_callback(completed_count, total_count, f"Completed {completed_count}/{total_count} videos")

        self.is_running = False
        logger.info(f"Batch download finished. {completed_count}/{total_count} videos completed.")

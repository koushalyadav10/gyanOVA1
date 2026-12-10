"""
Stream Engine for On-Demand Video & Document Streaming directly from Telegram.
Optimized with 256KB chunking, in-memory video prefetch caching, and local PDF fast-cache.
"""

import os
import re
import time
import queue
import threading
from pathlib import Path
from typing import Optional, Tuple, Generator, Dict, Any

from core.telegram_client import TelegramAuthManager, _async_bridge
from telethon.tl.functions.upload import GetFileRequest
from telethon.tl.types import InputDocumentFileLocation
from database.db_manager import DatabaseManager
from database.models import VideoRecord
from utils.logger import setup_logger

logger = setup_logger("stream_engine")

# 512 KB chunk size matching native Telegram MTProto maximum RPC part limit (524288 bytes)
CHUNK_SIZE = 512 * 1024
PDF_CACHE_DIR = Path("cache/pdfs")
PDF_CACHE_DIR.mkdir(parents=True, exist_ok=True)
THUMB_CACHE_DIR = Path("cache/thumbs")
THUMB_CACHE_DIR.mkdir(parents=True, exist_ok=True)
CHUNK_CACHE_DIR = Path("cache/chunks")
CHUNK_CACHE_DIR.mkdir(parents=True, exist_ok=True)

# Module-level streaming activity tracking for priority contention management
_last_stream_activity: float = 0.0

def record_stream_activity():
    global _last_stream_activity
    _last_stream_activity = time.time()

def is_video_stream_active() -> bool:
    global _last_stream_activity
    # Return True if a video chunk was requested/served in the last 5 seconds
    return (time.time() - _last_stream_activity) < 5.0


class StreamEngine:
    """
    On-demand streaming server engine.
    Streams media directly from Telegram without requiring local storage.
    Optimized with memory prefetch for video headers and fast-cache for PDFs.
    """

    def __init__(self, auth_manager: TelegramAuthManager, db_manager: DatabaseManager):
        self.auth_manager = auth_manager
        self.db_manager = db_manager
        self.db = db_manager
        self._message_cache: Dict[Tuple[int, int], Any] = {}
        self._pdf_locks: Dict[int, threading.Lock] = {}
        # In-memory chunk cache for instant retrieval
        self._chunk_cache: Dict[Tuple[int, int, int], bytes] = {}
        # Priority queue for chunk tasks: (priority, (channel_id, message_id, offset, file_size))
        self._prefetch_queue: queue.PriorityQueue = queue.PriorityQueue(maxsize=150)
        # Mutex lock to serialize MTProto RPC calls and prevent TCP socket drops/resets
        self._mtproto_lock = threading.Lock()
        self._prefetch_thread = threading.Thread(target=self._prefetch_worker, name="StreamPrefetcher", daemon=True)
        self._prefetch_thread.start()

    def get_video_record(self, channel_id: int, message_id: int) -> Optional[VideoRecord]:
        return self.db_manager.get_video_by_message_id(channel_id, message_id)

    @staticmethod
    def parse_range_header(range_header: Optional[str], file_size: int) -> Tuple[int, int]:
        """
        Parses HTTP Range header (e.g. 'bytes=1048576-' or 'bytes=0-1023').
        Returns (start_byte, end_byte).
        """
        if not range_header or not range_header.startswith("bytes="):
            return 0, max(0, file_size - 1)

        start = 0
        end = file_size - 1

        if range_header:
            range_val = range_header.replace("bytes=", "").strip()
            parts = range_val.split("-")
            try:
                start = int(parts[0]) if parts[0] else 0
                if len(parts) > 1 and parts[1]:
                    end = int(parts[1])
                else:
                    end = file_size - 1
            except ValueError:
                return 0, max(0, file_size - 1)

        start = max(0, min(start, file_size - 1))
        end = max(start, min(end, file_size - 1))
        return start, end

    def stream_local_file(self, file_path: str, start: int, end: int) -> Generator[bytes, None, None]:
        """Streams a slice of a local file in chunks."""
        with open(file_path, "rb") as f:
            f.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                read_len = min(remaining, CHUNK_SIZE)
                data = f.read(read_len)
                if not data:
                    break
                remaining -= len(data)
                yield data

    def _resolve_telegram_message(self, channel_id: int, message_id: int):
        """Fetches and caches the Telegram message media descriptor with auto-reconnect."""
        cache_key = (channel_id, message_id)
        if cache_key in self._message_cache:
            return self._message_cache[cache_key]

        last_err = None
        for attempt in range(3):
            try:
                from core.telegram_client import get_telegram_auth_for_channel
                client = get_telegram_auth_for_channel(channel_id, default=self.auth_manager).ensure_connected(timeout=15.0)
                if not client:
                    raise RuntimeError("Telegram client unavailable.")

                async def _fetch():
                    return await client.get_messages(channel_id, ids=message_id)

                msg = _async_bridge.run_coro(_fetch(), timeout=20.0)
                if not msg or not msg.media:
                    raise ValueError(f"No media found for message {message_id} in channel {channel_id}")

                self._message_cache[cache_key] = msg
                return msg
            except Exception as e:
                last_err = e
                logger.warning(f"Attempt {attempt + 1}/3 resolving Telegram message {message_id}: {e}")
                time.sleep(0.5)

        raise RuntimeError(f"Failed to resolve message {message_id} in channel {channel_id}: {last_err}")

    def get_or_cache_pdf(self, channel_id: int, message_id: int, tg_channel_id: Optional[int] = None) -> Path:
        """
        Fast-caches educational PDF documents from Amazon S3 Cloud Vault or Telegram.
        Ensures zero-lag, instant inline rendering in browser iframes and tabs with full integrity verification.
        """
        fetch_chan = tg_channel_id or channel_id
        rec = self.db.get_video_by_message_id(channel_id, message_id)
        expected_size = rec.file_size if rec else 0

        cache_file = PDF_CACHE_DIR / f"{channel_id}_{message_id}.pdf"
        if cache_file.exists():
            actual_size = cache_file.stat().st_size
            if expected_size > 0 and actual_size < expected_size:
                logger.warning(f"Purging truncated PDF cache for {message_id}: {actual_size}/{expected_size} bytes")
                try:
                    cache_file.unlink()
                except Exception:
                    pass
            elif actual_size > 0:
                return cache_file

        # 1. Try downloading from S3 Cloud Vault first (instant 0.2s download, 0 Telegram session needed)
        try:
            from cloud.s3_vault import s3_vault
            candidate_keys = []
            job = self.db.get_backup_job(channel_id, message_id)
            if job and job.get("s3_key"):
                candidate_keys.append(job["s3_key"])
            if rec:
                built_key = s3_vault.build_s3_key(
                    batch="Batch 4.0",
                    subject=rec.subject or "General",
                    chapter=rec.chapter or "General",
                    filename=rec.resolved_filename or rec.original_filename or f"{message_id}.pdf",
                    mime_type=rec.mime_type or "application/pdf"
                )
                candidate_keys.append(built_key)
            candidate_keys.extend([
                f"media/{message_id}.pdf",
                f"pdfs/{channel_id}_{message_id}.pdf",
                f"pdfs/{message_id}.pdf"
            ])

            target_bucket = s3_vault.get_bucket(channel_id)
            for key in candidate_keys:
                if s3_vault.exists(key, bucket=target_bucket):
                    logger.info(f"Fetching PDF {message_id} from Amazon S3 Vault ({key})...")
                    if s3_vault.download_file(key, cache_file, bucket=target_bucket):
                        if cache_file.exists():
                            actual_size = cache_file.stat().st_size
                            if expected_size > 0 and actual_size < expected_size:
                                cache_file.unlink()
                            elif actual_size > 0:
                                logger.info(f"Retrieved valid PDF {message_id} from S3 Vault ({actual_size} bytes)")
                                return cache_file
        except Exception as ex:
            logger.warning(f"S3 PDF lookup note for {message_id}: {ex}")

        # 2. Concurrency Lock: Prevent multiple requests from downloading the same PDF simultaneously!
        lock = self._pdf_locks.setdefault(message_id, threading.Lock())
        with lock:
            if cache_file.exists() and cache_file.stat().st_size > 0:
                return cache_file

            # Pause background worker briefly so user gets 100% of Telegram bandwidth immediately
            worker = None
            try:
                from web.server import get_backup_worker
                worker = get_backup_worker()
                worker.pause()
            except Exception:
                pass

            try:
                from core.telegram_client import get_telegram_auth_for_channel
                msg = self._resolve_telegram_message(fetch_chan, message_id)
                client = get_telegram_auth_for_channel(fetch_chan, default=self.auth_manager).ensure_connected(timeout=15.0)

                async def _download_pdf():
                    await client.download_media(msg.media, file=str(cache_file))

                logger.info(f"Downloading on-demand PDF from Telegram: {cache_file.name}")
                _async_bridge.run_coro(_download_pdf(), timeout=60.0)
            finally:
                if worker:
                    worker.resume()

            return cache_file

    def get_thumbnail(self, channel_id: int, message_id: int) -> Optional[Tuple[bytes, str]]:
        """
        Retrieves or fast-caches the video's cover thumbnail from S3 or Telegram.
        Returns (image_bytes, mime_type).
        """
        cache_file = THUMB_CACHE_DIR / f"{message_id}.jpg"
        if cache_file.exists() and cache_file.stat().st_size > 0:
            return cache_file.read_bytes(), "image/jpeg"

        # 1. Try S3 Vault first
        try:
            from cloud.s3_vault import s3_vault
            key = f"thumbs/{message_id}.jpg"
            if s3_vault.exists(key):
                if s3_vault.download_file(key, cache_file):
                    if cache_file.exists() and cache_file.stat().st_size > 0:
                        return cache_file.read_bytes(), "image/jpeg"
        except Exception:
            pass

        # 2. Fallback to Telegram MTProto
        try:
            msg = self._resolve_telegram_message(channel_id, message_id)
            doc = getattr(msg, "document", None) or getattr(getattr(msg, "media", None), "document", None)
            has_thumb = bool((doc and getattr(doc, "thumbs", None)) or getattr(msg, "photo", None))
            if has_thumb:
                from core.telegram_client import get_telegram_auth_for_channel
                client = get_telegram_auth_for_channel(channel_id, default=self.auth_manager).ensure_connected(timeout=15.0)

                async def _download_thumb():
                    # In Telethon, downloading the thumbnail requires passing msg and thumb=-1
                    await client.download_media(msg, file=str(cache_file), thumb=-1)

                _async_bridge.run_coro(_download_thumb(), timeout=12.0)
                if cache_file.exists() and cache_file.stat().st_size > 0:
                    # Upload to S3 in background
                    try:
                        from cloud.s3_vault import s3_vault
                        threading.Thread(
                            target=s3_vault.upload_file,
                            args=(cache_file, f"thumbs/{message_id}.jpg", "image/jpeg"),
                            daemon=True
                        ).start()
                    except Exception:
                        pass
                    return cache_file.read_bytes(), "image/jpeg"
        except Exception as e:
            logger.debug(f"Could not fetch telegram thumb for {message_id}: {e}")

        return None

    def prewarm_video(self, channel_id: int, message_id: int):
        """
        Pre-caches the first 2 MB (header/ftyp) and tail 2 MB (moov atom)
        into RAM and disk cache so when the video is opened, playback starts instantly (< 0.5s).
        """
        if not hasattr(self, "_warmed_videos"):
            self._warmed_videos = set()
        if message_id in self._warmed_videos:
            return
        self._warmed_videos.add(message_id)

        record_stream_activity()
        rec = self.get_video_record(channel_id, message_id)
        file_size = rec.file_size if rec else 0

        # Queue header chunks (Priority 1)
        for i in range(4):
            off = i * CHUNK_SIZE
            if file_size == 0 or off < file_size:
                try:
                    self._prefetch_queue.put_nowait((1, (channel_id, message_id, off, file_size)))
                except queue.Full:
                    pass

        # Queue tail chunks for moov atom (Priority 2)
        if file_size > 2 * 1024 * 1024:
            last_aligned = ((file_size - 1) // CHUNK_SIZE) * CHUNK_SIZE
            for i in range(4):
                tail_off = max(0, last_aligned - (i * CHUNK_SIZE))
                try:
                    self._prefetch_queue.put_nowait((2, (channel_id, message_id, tail_off, file_size)))
                except queue.Full:
                    pass

    def _prefetch_worker(self):
        """Background worker that continuously pulls upcoming chunks ahead of video playback."""
        while True:
            try:
                item = self._prefetch_queue.get(timeout=2.0)
            except queue.Empty:
                continue

            if not item:
                continue

            # item is (priority, (channel_id, message_id, offset, file_size))
            if isinstance(item, tuple) and len(item) == 2 and isinstance(item[1], tuple):
                _, task = item
            else:
                task = item

            channel_id, message_id, offset, file_size = task
            try:
                # If user stopped streaming for > 15s, pause prefetching to conserve bandwidth
                if not is_video_stream_active():
                    time.sleep(0.5)
                    continue

                chunk_dir = CHUNK_CACHE_DIR / f"{channel_id}_{message_id}"
                chunk_file = chunk_dir / f"{offset}.bin"
                if chunk_file.exists() and chunk_file.stat().st_size > 0:
                    continue

                self._fetch_and_store_chunk(channel_id, message_id, offset, file_size)
            except Exception as e:
                logger.debug(f"Prefetch chunk note at {offset}: {e}")

    def _fetch_and_store_chunk(self, channel_id: int, message_id: int, offset: int, file_size: int) -> Optional[bytes]:
        cache_key = (channel_id, message_id, offset)
        if cache_key in self._chunk_cache:
            return self._chunk_cache[cache_key]

        chunk_dir = CHUNK_CACHE_DIR / f"{channel_id}_{message_id}"
        chunk_file = chunk_dir / f"{offset}.bin"
        if chunk_file.exists() and chunk_file.stat().st_size > 0:
            data = chunk_file.read_bytes()
            if len(self._chunk_cache) < 600:
                self._chunk_cache[cache_key] = data
            return data

        with self._mtproto_lock:
            # Re-check cache inside lock
            if cache_key in self._chunk_cache:
                return self._chunk_cache[cache_key]
            if chunk_file.exists() and chunk_file.stat().st_size > 0:
                data = chunk_file.read_bytes()
                if len(self._chunk_cache) < 600:
                    self._chunk_cache[cache_key] = data
                return data

            from core.telegram_client import get_telegram_auth_for_channel
            msg = self._resolve_telegram_message(channel_id, message_id)
            client = get_telegram_auth_for_channel(channel_id, default=self.auth_manager).ensure_connected(timeout=15.0)
            if not client:
                return None

            async def _fetch_part(cur_off: int, req_size: int) -> bytes:
                doc = getattr(msg, "document", None) or getattr(getattr(msg, "media", None), "document", None)
                if doc and getattr(doc, "id", None) and getattr(doc, "access_hash", None):
                    try:
                        loc = InputDocumentFileLocation(
                            id=doc.id,
                            access_hash=doc.access_hash,
                            file_reference=doc.file_reference,
                            thumb_size=""
                        )
                        res = await client(GetFileRequest(
                            location=loc,
                            offset=cur_off,
                            limit=min(req_size, 524288),
                            precise=True
                        ))
                        if res and hasattr(res, "bytes"):
                            return res.bytes
                    except Exception as ex:
                        logger.debug(f"Direct GetFileRequest fallback: {ex}")

                buf = bytearray()
                async for part in client.iter_download(
                    msg.media,
                    offset=cur_off,
                    chunk_size=min(req_size, 524288),
                    request_size=min(req_size, 524288)
                ):
                    buf.extend(part)
                    if len(buf) >= req_size:
                        break
                return bytes(buf)

            chunk = None
            for attempt in range(3):
                try:
                    if not client.is_connected():
                        _async_bridge.run_coro(client.connect(), timeout=5.0)
                    chunk = _async_bridge.run_coro(
                        _fetch_part(offset, CHUNK_SIZE),
                        timeout=18.0
                    )
                    if chunk and len(chunk) > 0:
                        break
                except Exception as e:
                    logger.warning(f"Retry {attempt+1}/3 chunk at offset {offset}: {e}")
                    time.sleep(0.2)

            if chunk and len(chunk) > 0:
                try:
                    chunk_dir.mkdir(parents=True, exist_ok=True)
                    chunk_file.write_bytes(chunk)
                except Exception:
                    pass
                if len(self._chunk_cache) < 600:
                    self._chunk_cache[cache_key] = chunk
                return chunk

            return None

    def stream_telegram_media(
        self,
        channel_id: int,
        message_id: int,
        start: int,
        end: int,
        file_size: int = 0
    ) -> Generator[bytes, None, None]:
        """
        Streams a byte range of media directly from Telegram MTProto.
        Uses 512KB chunks, progressive on-disk cache, and ahead-of-time prefetching.
        """
        record_stream_activity()

        # Align start to CHUNK_SIZE
        aligned_start = (start // CHUNK_SIZE) * CHUNK_SIZE
        offset_trim = start - aligned_start
        current_offset = aligned_start
        bytes_needed = end - start + 1

        first_chunk = True
        while bytes_needed > 0 and current_offset <= end:
            record_stream_activity()

            # Lightweight 1-chunk lookahead only when queue is clear (avoids thread congestion)
            if self._prefetch_queue.qsize() < 2:
                next_off = current_offset + CHUNK_SIZE
                if file_size == 0 or next_off < file_size:
                    try:
                        self._prefetch_queue.put_nowait((3, (channel_id, message_id, next_off, file_size)))
                    except queue.Full:
                        pass

            chunk = self._fetch_and_store_chunk(channel_id, message_id, current_offset, file_size)

            if not chunk:
                # Do NOT yield corrupted zero bytes! If network drops, break cleanly so player retries.
                logger.warning(f"Aborting stream segment at {current_offset} due to network timeout.")
                break

            # Handle non-aligned start boundary
            if first_chunk and offset_trim > 0:
                chunk_slice = chunk[offset_trim:]
                first_chunk = False
            else:
                chunk_slice = chunk
                first_chunk = False

            # Handle end boundary
            if len(chunk_slice) > bytes_needed:
                chunk_slice = chunk_slice[:bytes_needed]

            if not chunk_slice:
                break

            bytes_needed -= len(chunk_slice)
            current_offset += CHUNK_SIZE
            try:
                yield chunk_slice
            except (GeneratorExit, ConnectionResetError, BrokenPipeError):
                break

    def prepare_stream_response(
        self,
        channel_id: int,
        message_id: int,
        range_header: Optional[str] = None,
        tg_channel_id: Optional[int] = None,
    ) -> Tuple[Generator[bytes, None, None], int, Dict[str, str]]:
        """
        Builds generator and HTTP headers for streaming a video or document.
        Returns: (generator, http_status_code, response_headers).
        """
        fetch_chan = tg_channel_id or channel_id
        rec = self.get_video_record(channel_id, message_id)
        if not rec:
            raise FileNotFoundError(f"Record not found for message {message_id}")

        file_size = rec.file_size
        mime_type = rec.mime_type or "video/mp4"

        # Check if local file exists or if it's a PDF that can be fast-cached
        local_path = rec.local_file_path
        has_local = bool(local_path and Path(local_path).exists() and Path(local_path).stat().st_size > 0)

        if not has_local and rec.is_pdf:
            try:
                cached_pdf = self.get_or_cache_pdf(channel_id, message_id, tg_channel_id=fetch_chan)
                local_path = str(cached_pdf)
                has_local = True
            except Exception as e:
                logger.warning(f"Could not fast-cache PDF {message_id}: {e}")

        if has_local:
            file_size = Path(local_path).stat().st_size

        start, end = self.parse_range_header(range_header, file_size)
        content_length = max(0, end - start + 1)

        headers = {
            "Content-Type": mime_type,
            "Accept-Ranges": "bytes",
            "Content-Length": str(content_length),
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Cache-Control": "public, max-age=86400",
        }

        # If PDF or document, specify filename for inline display (RFC 5987 Unicode safe)
        if rec.is_pdf:
            import urllib.parse
            clean_name = re.sub(r'["\r\n]', '', rec.resolved_filename or rec.original_filename or "document.pdf")
            ascii_name = clean_name.encode('ascii', 'ignore').decode('ascii').strip() or "document.pdf"
            encoded_name = urllib.parse.quote(clean_name)
            headers["Content-Disposition"] = f'inline; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded_name}'

        status_code = 206 if range_header else 200
        if not range_header:
            headers.pop("Content-Range", None)

        if has_local:
            gen = self.stream_local_file(local_path, start, end)
        else:
            # Trigger prewarming of header and moov atom in background
            self.prewarm_video(fetch_chan, message_id)
            gen = self.stream_telegram_media(fetch_chan, message_id, start, end, file_size)

        return gen, status_code, headers

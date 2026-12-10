"""
Automated S3 Private Cloud Vault Synchronizer.
Backs up Prahaar 4.0 Course videos, PDFs, and DPP sheets directly into Amazon S3 Vault
(s3://prahaar-course-vault-324200381281) in Mumbai (ap-south-1).
Enables instant zero-buffer CDN streaming on AWS Lightsail without Telegram session dependencies.
"""

import sys
import os
import time
import asyncio
from pathlib import Path

# Add project root to path
BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from config.settings import settings
from database.db_manager import DatabaseManager
from core.telegram_client import telegram_auth, _async_bridge
from core.stream_engine import PDF_CACHE_DIR, THUMB_CACHE_DIR
from cloud.s3_vault import s3_vault
from utils.logger import setup_logger

logger = setup_logger("s3_vault_sync")


def sync_all_to_s3(max_items: int = 500, media_types: str = "all"):
    """
    Syncs course media from local cache and Telegram to Amazon S3.
    media_types: 'all', 'pdfs', or 'videos'
    """
    db_path = BASE_DIR / "data" / "courses.db"
    db = DatabaseManager(db_path)
    channel_id = -1004454195218
    records = db.get_videos_by_channel(channel_id)
    total = len(records)
    print(f"📊 Total items found in database: {total}")

    # Ensure Telegram auth is checked
    if not telegram_auth.is_authorized:
        is_auth, uinfo = telegram_auth.check_existing_session(settings.api_id, settings.api_hash)
        if is_auth and uinfo:
            print(f"✅ Telegram Client Authorized: {uinfo.get('name')} ({uinfo.get('phone_masked')})")
        else:
            print("⚠️ Telegram Client not authorized yet.")

    # Prioritize PDFs first (small & fast, instant victory for user)
    pdf_records = [r for r in records if r.is_pdf]
    video_records = [r for r in records if not r.is_pdf]

    target_queue = []
    if media_types in ("all", "pdfs"):
        target_queue.extend(pdf_records)
    if media_types in ("all", "videos"):
        target_queue.extend(video_records)

    synced_count = 0
    skipped_count = 0

    print(f"🚀 Starting S3 Cloud Vault Synchronization ({len(target_queue)} items in queue)...")
    print(f"📦 Target S3 Vault: s3://{s3_vault.bucket} (ap-south-1 Mumbai)")
    print("=" * 65)

    for idx, rec in enumerate(target_queue[:max_items], 1):
        ext = ".pdf" if rec.is_pdf else ".mp4"
        s3_key = f"media/{rec.message_id}{ext}"
        title = rec.resolved_filename or rec.original_filename or f"Lecture_{rec.message_id}"

        # 1. Check if already uploaded to S3
        if s3_vault.exists(s3_key):
            print(f"[{idx}/{len(target_queue)}] ⚡ Already in S3: {title} ({s3_key})")
            skipped_count += 1
            continue

        # 2. Check if local cache has it
        local_file = None
        if rec.is_pdf:
            test_pdf = PDF_CACHE_DIR / f"{channel_id}_{rec.message_id}.pdf"
            if test_pdf.exists() and test_pdf.stat().st_size > 0:
                local_file = test_pdf
        elif rec.local_file_path and Path(rec.local_file_path).exists():
            local_file = Path(rec.local_file_path)

        # 3. If local file exists, upload to S3 directly
        if local_file and local_file.exists():
            ctype = "application/pdf" if rec.is_pdf else "video/mp4"
            print(f"[{idx}/{len(target_queue)}] ⬆️ Uploading from cache: {title} ({local_file.stat().st_size / 1024:.1f} KB)...")
            if s3_vault.upload_file(local_file, s3_key, content_type=ctype):
                synced_count += 1
                print(f"      ✅ Synced -> s3://{s3_vault.bucket}/{s3_key}")
            continue

        # 4. If not in local cache, download from Telegram if authorized
        if telegram_auth.is_authorized:
            try:
                msg = _async_bridge.run_coro(telegram_auth.client.get_messages(channel_id, ids=rec.message_id), timeout=15.0)
                if msg and msg.media:
                    temp_dest = PDF_CACHE_DIR / f"{channel_id}_{rec.message_id}.pdf" if rec.is_pdf else Path(f"cache/{rec.message_id}.mp4")
                    print(f"[{idx}/{len(target_queue)}] 📥 Downloading from Telegram: {title}...")
                    _async_bridge.run_coro(telegram_auth.client.download_media(msg.media, file=str(temp_dest)), timeout=60.0)
                    if temp_dest.exists() and temp_dest.stat().st_size > 0:
                        ctype = "application/pdf" if rec.is_pdf else "video/mp4"
                        s3_vault.upload_file(temp_dest, s3_key, content_type=ctype)
                        synced_count += 1
                        print(f"      ✅ Synced -> s3://{s3_vault.bucket}/{s3_key}")
            except Exception as e:
                logger.error(f"Failed to sync {title}: {e}")

    print("=" * 65)
    print(f"🎉 S3 Vault Synchronization Summary: {synced_count} newly synced, {skipped_count} already existed.")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "pdfs"
    sync_all_to_s3(media_types=mode)

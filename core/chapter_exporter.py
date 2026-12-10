"""
Chapter ZIP Streaming Exporter for Prahaar 4.0 LMS.
Packages verified chapter media and documents from AWS S3 / local cache into
structured ZIP archives with manifest.json and tokenized expiring secure download links.
"""

import os
import re
import json
import uuid
import zipfile
import datetime
from pathlib import Path
from typing import Dict, Any, Optional, List
from zoneinfo import ZoneInfo

from database.db_manager import DatabaseManager
from cloud.s3_vault import s3_vault
from utils.logger import setup_logger

logger = setup_logger("chapter_exporter")

EXPORTS_DIR = Path("cache/exports")
EXPORTS_DIR.mkdir(parents=True, exist_ok=True)


class ChapterExporter:
    """Creates disk-backed, memory-safe ZIP archives of completed chapters."""

    def __init__(self, db_manager: DatabaseManager):
        self.db = db_manager

    def generate_chapter_export(
        self,
        channel_id: int,
        subject: str,
        chapter_name: str,
        token_valid_hours: int = 24
    ) -> Dict[str, Any]:
        """
        Creates a ZIP archive containing all files in the chapter organized by folder,
        plus a verified manifest.json.
        Returns a dict containing the download token, zip path, size, and expiration time.
        """
        records = self.db.get_items_filtered(
            channel_id=channel_id,
            subject=subject,
            chapter=chapter_name
        )

        if not records:
            raise ValueError(f"No records found for chapter '{chapter_name}' in subject '{subject}'")

        token = uuid.uuid4().hex
        safe_subject = re.sub(r'[\\/*?:"<>|]', '_', subject).strip()
        safe_chapter = re.sub(r'[\\/*?:"<>|]', '_', chapter_name).strip()
        zip_filename = f"{safe_subject}_{safe_chapter}_{token[:8]}.zip"
        zip_path = EXPORTS_DIR / zip_filename

        now_ist = datetime.datetime.now(ZoneInfo("Asia/Kolkata"))
        expires_at = now_ist + datetime.timedelta(hours=token_valid_hours)

        logger.info(f"Generating export ZIP for '{chapter_name}' ({len(records)} items) -> {zip_path.name}")

        manifest = {
            "batch": "Batch 4.0",
            "subject": subject,
            "chapter": chapter_name,
            "exported_at_ist": now_ist.isoformat(),
            "token": token,
            "expires_at_ist": expires_at.isoformat(),
            "total_files": len(records),
            "files": []
        }

        total_bytes = 0

        with zipfile.ZipFile(str(zip_path), "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            for rec in records:
                # Find file either locally, in temp backup, or fetch from S3
                job = self.db.get_backup_job(channel_id, rec.message_id)
                s3_key = job.get("s3_key") if job else None
                sha256 = job.get("sha256_hash") if job else None

                # Subfolder category
                category = s3_vault.categorize_asset(
                    rec.resolved_filename or rec.original_filename or "doc",
                    rec.mime_type or "",
                    rec.original_caption or ""
                )

                file_display_name = rec.resolved_filename or rec.original_filename or f"file_{rec.message_id}"
                zip_internal_path = f"{safe_chapter}/{category}/{file_display_name}"

                # Retrieve file contents (try local cache first, then S3)
                temp_extract: Optional[Path] = None
                source_file_path: Optional[Path] = None

                # 1. Check local file path if present
                if rec.local_file_path and Path(rec.local_file_path).exists():
                    source_file_path = Path(rec.local_file_path)
                # 2. Check PDF cache
                elif rec.is_pdf:
                    p = Path("cache/pdfs") / f"{channel_id}_{rec.message_id}.pdf"
                    if p.exists():
                        source_file_path = p

                # 3. Download from S3 if needed
                if not source_file_path or not source_file_path.exists():
                    lookup_key = s3_key or s3_vault.find_media_key(rec.message_id)
                    if lookup_key:
                        temp_extract = EXPORTS_DIR / f"temp_{token}_{rec.message_id}.tmp"
                        if s3_vault.download_file(lookup_key, temp_extract):
                            source_file_path = temp_extract

                if source_file_path and source_file_path.exists():
                    zf.write(str(source_file_path), arcname=zip_internal_path)
                    f_size = source_file_path.stat().st_size
                    total_bytes += f_size
                    manifest["files"].append({
                        "message_id": rec.message_id,
                        "filename": file_display_name,
                        "category": category,
                        "size_bytes": f_size,
                        "sha256": sha256 or "",
                        "s3_key": s3_key or ""
                    })

                # Cleanup temporary extracted file
                if temp_extract and temp_extract.exists():
                    try:
                        temp_extract.unlink()
                    except Exception:
                        pass

            # Write manifest.json inside ZIP root
            manifest_bytes = json.dumps(manifest, indent=2, ensure_ascii=False).encode("utf-8")
            zf.writestr(f"{safe_chapter}/manifest.json", manifest_bytes)

        actual_zip_size = zip_path.stat().st_size if zip_path.exists() else 0
        logger.info(f"Chapter ZIP export generated: {zip_path.name} ({actual_zip_size} bytes)")

        # Save token & metadata in database
        conn = self.db._get_connection()
        cur = conn.cursor()
        cur.execute("""
            UPDATE chapter_backups
            SET zip_download_token = ?,
                token_expires_at = ?,
                zip_size = ?,
                zip_generated_at = ?,
                last_updated_at = ?
            WHERE channel_id = ? AND subject = ? AND chapter_name = ?;
        """, (
            token,
            expires_at.isoformat(),
            actual_zip_size,
            now_ist.isoformat(),
            now_ist.isoformat(),
            channel_id,
            subject,
            chapter_name
        ))
        conn.commit()

        return {
            "token": token,
            "zip_path": str(zip_path),
            "filename": zip_filename,
            "zip_size": actual_zip_size,
            "expires_at_ist": expires_at.isoformat(),
            "total_files": len(manifest["files"])
        }

    def get_export_by_token(self, token: str) -> Optional[Path]:
        """Resolves an active export token to its physical ZIP file if unexpired."""
        conn = self.db._get_connection()
        cur = conn.cursor()
        cur.execute("""
            SELECT zip_download_token, token_expires_at, subject, chapter_name
            FROM chapter_backups
            WHERE zip_download_token = ?;
        """, (token,))
        row = cur.fetchone()
        if not row:
            return None

        # Check expiration
        expires_at_str = row["token_expires_at"]
        if expires_at_str:
            now_ist = datetime.datetime.now(ZoneInfo("Asia/Kolkata"))
            exp = datetime.datetime.fromisoformat(expires_at_str)
            if now_ist > exp:
                logger.warning(f"Export token {token} has expired (expired at {expires_at_str})")
                return None

        # Find file in EXPORTS_DIR matching token prefix
        for p in EXPORTS_DIR.glob(f"*_{token[:8]}.zip"):
            if p.exists():
                return p
        return None

    def purge_expired_exports(self):
        """Housekeeping worker: deletes export files older than 24 hours to conserve disk."""
        now = datetime.datetime.now()
        for p in EXPORTS_DIR.glob("*.zip"):
            try:
                mtime = datetime.datetime.fromtimestamp(p.stat().st_mtime)
                if (now - mtime).total_seconds() > 86400:
                    logger.info(f"Purging expired export file: {p.name}")
                    p.unlink()
            except Exception as e:
                logger.debug(f"Error purging export {p.name}: {e}")

"""
S3 Cloud Vault Manager for Prahaar 4.0 LMS.
Manages secure cloud storage, presigned direct CDN streaming,
and fast media synchronization for videos, PDFs, DPPs, and thumbnails.
"""

import os
import re
import hashlib
import boto3
from botocore.config import Config as BotoConfig
from botocore.exceptions import ClientError
from boto3.s3.transfer import TransferConfig
from pathlib import Path
from typing import Optional, Dict, Any, Tuple, Callable

from dotenv import load_dotenv
from utils.logger import setup_logger

load_dotenv()
logger = setup_logger("s3_vault")

AWS_ACCESS_KEY_ID = os.getenv("AWS_ACCESS_KEY_ID", "")
AWS_SECRET_ACCESS_KEY = os.getenv("AWS_SECRET_ACCESS_KEY", "")
AWS_REGION = os.getenv("AWS_DEFAULT_REGION", "ap-south-1")
VAULT_BUCKET = os.getenv("AWS_S3_VAULT_BUCKET", "prahaar-course-vault-324200381281")
SELECTION_3_BUCKET = os.getenv("AWS_S3_SELECTION3_BUCKET", "selection-3-course-vault-324200381281")
SELECTION_3_CHANNEL_ID = -1004447308942


class S3VaultManager:
    def __init__(self):
        self.bucket = VAULT_BUCKET
        self.selection3_bucket = SELECTION_3_BUCKET
        self.region = AWS_REGION
        self._s3_client = None
        # Conservative transfer config: 8MB chunks, 2 threads max to preserve 1GB RAM on Lightsail
        self.transfer_config = TransferConfig(
            multipart_threshold=8 * 1024 * 1024,
            max_concurrency=2,
            multipart_chunksize=8 * 1024 * 1024,
            use_threads=True,
        )

    def get_bucket(self, channel_id: Optional[int] = None) -> str:
        """Return the isolated S3 bucket for a given Telegram channel_id."""
        if channel_id is not None and int(channel_id) == SELECTION_3_CHANNEL_ID:
            return self.selection3_bucket
        return self.bucket

    def ensure_bucket_exists(self, bucket_name: Optional[str] = None) -> bool:
        """Create the private S3 bucket in ap-south-1 if it does not already exist."""
        target = bucket_name or self.bucket
        try:
            self.client.head_bucket(Bucket=target)
            return True
        except ClientError:
            try:
                if self.region == "us-east-1":
                    self.client.create_bucket(Bucket=target)
                else:
                    self.client.create_bucket(
                        Bucket=target,
                        CreateBucketConfiguration={"LocationConstraint": self.region},
                    )
                self.client.put_public_access_block(
                    Bucket=target,
                    PublicAccessBlockConfiguration={
                        "BlockPublicAcls": True,
                        "IgnorePublicAcls": True,
                        "BlockPublicPolicy": True,
                        "RestrictPublicBuckets": True,
                    },
                )
                logger.info(f"Created private S3 bucket: {target} ({self.region})")
                return True
            except Exception as ex:
                logger.error(f"Failed to create S3 bucket {target}: {ex}")
                return False
        # Conservative transfer config: 8MB chunks, 2 threads max to preserve 1GB RAM on Lightsail
        self.transfer_config = TransferConfig(
            multipart_threshold=8 * 1024 * 1024,
            max_concurrency=2,
            multipart_chunksize=8 * 1024 * 1024,
            use_threads=True
        )

    @property
    def client(self):
        if not self._s3_client:
            self._s3_client = boto3.client(
                "s3",
                aws_access_key_id=AWS_ACCESS_KEY_ID,
                aws_secret_access_key=AWS_SECRET_ACCESS_KEY,
                region_name=self.region,
                config=BotoConfig(
                    max_pool_connections=50,
                    tcp_keepalive=True,
                    connect_timeout=5,
                    read_timeout=30,
                ),
            )
        return self._s3_client

    @staticmethod
    def compute_sha256(file_path: Path) -> str:
        """Computes SHA-256 hash using streaming 64KB blocks to keep memory under 1 MB."""
        sha256 = hashlib.sha256()
        with open(file_path, "rb") as f:
            while True:
                chunk = f.read(65536)
                if not chunk:
                    break
                sha256.update(chunk)
        return sha256.hexdigest()

    @staticmethod
    def categorize_asset(filename: str, mime_type: str = "", caption: str = "") -> str:
        """Determines the S3 subfolder category: Videos, DPPs, Notes, PDFs, Other."""
        fn = (filename or "").lower()
        cap = (caption or "").lower()
        mime = (mime_type or "").lower()
        combined = f"{fn} {cap}"

        if "video" in mime or any(fn.endswith(ext) for ext in [".mp4", ".mkv", ".webm", ".mov", ".avi"]):
            return "Videos"
        if "dpp" in combined or "practice sheet" in combined or "classroom sheet" in combined:
            return "DPPs"
        if "class notes" in combined or "handwritten" in combined or "notes" in combined:
            return "Notes"
        if "pdf" in mime or fn.endswith(".pdf"):
            return "PDFs"
        return "Other"

    @staticmethod
    def build_s3_key(batch: str, subject: str, chapter: str, filename: str, mime_type: str = "", caption: str = "") -> str:
        """
        Builds the strict hierarchy key:
        Prahaar-4.0/{Batch}/{Subject}/{Chapter}/{Category}/{Filename}
        """
        def _clean(val: str, fallback: str) -> str:
            cleaned = re.sub(r'[\\/*?:"<>|]', '_', val or fallback).strip()
            return cleaned or fallback

        safe_batch = _clean(batch, "Batch 4.0")
        safe_sub = _clean(subject, "General")
        safe_chap = _clean(chapter, "General")
        safe_fn = _clean(filename, "unnamed_asset")
        category = S3VaultManager.categorize_asset(safe_fn, mime_type, caption)
        return f"Prahaar-4.0/{safe_batch}/{safe_sub}/{safe_chap}/{category}/{safe_fn}"

    def exists(self, key: str, bucket: Optional[str] = None) -> bool:
        """Checks if an object exists in the S3 vault."""
        target_bucket = bucket or self.bucket
        try:
            self.client.head_object(Bucket=target_bucket, Key=key)
            return True
        except ClientError as e:
            if e.response.get("Error", {}).get("Code") in ("404", "NoSuchKey"):
                return False
            logger.debug(f"S3 head_object error for {key}: {e}")
            return False
        except Exception:
            return False

    def generate_presigned_url(
        self,
        key: str,
        expires_in: int = 86400,
        filename: Optional[str] = None,
        disposition: str = "inline",
        content_type: Optional[str] = None
    ) -> Optional[str]:
        """Generates a secure presigned URL for direct high-speed client streaming or downloading."""
        try:
            params = {"Bucket": self.bucket, "Key": key}
            if filename:
                safe_name = re.sub(r'["\r\n]', '', filename)
                params["ResponseContentDisposition"] = f'{disposition}; filename="{safe_name}"'
            elif disposition == "attachment":
                params["ResponseContentDisposition"] = "attachment"

            if content_type:
                params["ResponseContentType"] = content_type

            url = self.client.generate_presigned_url(
                "get_object",
                Params=params,
                ExpiresIn=expires_in
            )
            return url
        except Exception as e:
            logger.error(f"Failed to generate presigned URL for {key}: {e}")
            return None

    def download_file(self, key: str, target_path: Path, bucket: Optional[str] = None) -> bool:
        """Downloads a cloud object from S3 to local disk cache."""
        target_bucket = bucket or self.bucket
        try:
            target_path.parent.mkdir(parents=True, exist_ok=True)
            self.client.download_file(target_bucket, key, str(target_path))
            return True
        except Exception as e:
            logger.error(f"Failed to download s3://{target_bucket}/{key} to {target_path}: {e}")
            return False

    def upload_file_multipart(
        self,
        source_path: Path,
        key: str,
        content_type: Optional[str] = None,
        progress_callback: Optional[Callable[[int], None]] = None,
        bucket: Optional[str] = None
    ) -> Tuple[bool, str, int]:
        """
        Uploads a local file using memory-bounded multipart upload with SHA-256 calculation.
        Returns (success, sha256_hash, file_size).
        """
        target_bucket = bucket or self.bucket
        if not source_path.exists():
            return False, "", 0

        file_size = source_path.stat().st_size
        sha256_hash = self.compute_sha256(source_path)

        extra_args = {
            "CacheControl": "public, max-age=31536000",
            "Metadata": {
                "sha256": sha256_hash,
                "original-size": str(file_size)
            }
        }
        if content_type:
            extra_args["ContentType"] = content_type

        try:
            logger.info(f"Starting S3 Multipart Upload: {source_path.name} ({file_size} bytes) -> s3://{target_bucket}/{key}")
            self.client.upload_file(
                str(source_path),
                target_bucket,
                key,
                ExtraArgs=extra_args,
                Config=self.transfer_config,
                Callback=progress_callback
            )

            # Verification
            if self.verify_uploaded_object(key, file_size, sha256_hash, bucket=target_bucket):
                logger.info(f"S3 Upload & Verification Succeeded: {key} (SHA-256: {sha256_hash[:12]}...)")
                return True, sha256_hash, file_size
            else:
                logger.error(f"S3 Upload Verification Failed for {key}")
                return False, sha256_hash, file_size
        except Exception as e:
            logger.error(f"Failed to upload {source_path} to S3: {e}")
            return False, sha256_hash, file_size

    def verify_uploaded_object(self, key: str, expected_size: int, expected_sha256: Optional[str] = None, bucket: Optional[str] = None) -> bool:
        """Verifies S3 object existence, ContentLength, and metadata SHA-256."""
        target_bucket = bucket or self.bucket
        try:
            head = self.client.head_object(Bucket=target_bucket, Key=key)
            actual_size = head.get("ContentLength", 0)
            if actual_size != expected_size:
                logger.warning(f"S3 size mismatch for {key}: expected {expected_size}, got {actual_size}")
                return False

            if expected_sha256:
                meta = head.get("Metadata", {})
                actual_sha = meta.get("sha256")
                if actual_sha and actual_sha != expected_sha256:
                    logger.warning(f"S3 SHA-256 mismatch for {key}: expected {expected_sha256}, got {actual_sha}")
                    return False

            return True
        except Exception as e:
            logger.error(f"S3 verification error for {key}: {e}")
            return False

    def upload_file(self, source_path: Path, key: str, content_type: Optional[str] = None) -> bool:
        """Convenience fallback wrapper for simple uploads."""
        success, _, _ = self.upload_file_multipart(source_path, key, content_type)
        return success

    def find_media_key(self, message_id: int, extensions: list = None) -> Optional[str]:
        """Finds any matching media key for message_id in S3 (supports legacy and new hierarchy)."""
        if extensions is None:
            extensions = [".mp4", ".pdf", ".mkv", ".webm"]
        for ext in extensions:
            test_keys = [
                f"media/{message_id}{ext}",
                f"videos/{message_id}{ext}",
                f"pdfs/{message_id}{ext}"
            ]
            for k in test_keys:
                if self.exists(k):
                    return k
        return None


# Global singleton instance
s3_vault = S3VaultManager()

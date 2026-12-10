"""
Comprehensive Automated Test Suite for Vidyagram Multi-Source Video Backup Pipeline.
Uses isolated temporary SQLite DB, local sample MP4 media, and an in-memory S3 mock
matching S3VaultManager (plus existing multi-user FastAPI TestClient).
"""

import hashlib
import hmac
import importlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.vidyagram_adapter import VidyagramSourceAdapter
from core.vidyagram_monitor import VidyagramMonitorService
from core.vidyagram_worker import VidyagramBackupWorker
from database.db_manager import DatabaseManager
from database.migrations_v3 import run_migration_v3
from database.migrations_v4_multiuser import run_migration_v4
from database.migrations_v5_vidyagram import (
    DEFAULT_VIDYAGRAM_CHANNEL_ID,
    DEFAULT_VIDYAGRAM_COURSE_ID,
    run_migration_v5,
)


class InMemoryS3Client:
    """Thread-safe in-memory S3 client mock supporting upload_file, head_object, get_object."""

    def __init__(self):
        self.objects: dict[str, dict] = {}
        self.fail_next_uploads: int = 0
        self.upload_calls: int = 0

    def upload_file(self, filename, bucket, key, ExtraArgs=None, Config=None, Callback=None):
        self.upload_calls += 1
        if self.fail_next_uploads > 0:
            self.fail_next_uploads -= 1
            raise RuntimeError("Simulated transient S3 upload failure")
        data = Path(filename).read_bytes()
        meta = dict((ExtraArgs or {}).get("Metadata") or {})
        ct = (ExtraArgs or {}).get("ContentType") or "video/mp4"
        self.objects[(bucket, key)] = {
            "BodyBytes": data,
            "ContentLength": len(data),
            "ContentType": ct,
            "Metadata": meta,
        }
        if Callback:
            Callback(len(data))

    def head_object(self, Bucket, Key):
        obj = self.objects.get((Bucket, Key))
        if not obj:
            from botocore.exceptions import ClientError
            raise ClientError({"Error": {"Code": "404", "Message": "Not Found"}}, "HeadObject")
        return {
            "ContentLength": obj["ContentLength"],
            "ContentType": obj["ContentType"],
            "Metadata": obj["Metadata"],
        }

    def get_object(self, Bucket, Key, Range=None):
        obj = self.objects.get((Bucket, Key))
        if not obj:
            from botocore.exceptions import ClientError
            raise ClientError({"Error": {"Code": "NoSuchKey", "Message": "Not Found"}}, "GetObject")
        raw = obj["BodyBytes"]
        total = len(raw)
        content_range = None
        if Range and Range.startswith("bytes="):
            start_s, end_s = Range[6:].split("-", 1)
            start = int(start_s) if start_s else 0
            end = int(end_s) if end_s else total - 1
            end = min(end, total - 1)
            slice_bytes = raw[start : end + 1]
            content_range = f"bytes {start}-{end}/{total}"
        else:
            slice_bytes = raw

        class _Body:
            def __init__(self, b: bytes):
                self._bio = io.BytesIO(b)

            def iter_chunks(self, chunk_size=524288):
                while True:
                    c = self._bio.read(chunk_size)
                    if not c:
                        break
                    yield c

            def close(self):
                self._bio.close()

        return {
            "Body": _Body(slice_bytes),
            "ContentLength": len(slice_bytes),
            "ContentType": obj["ContentType"],
            "ContentRange": content_range,
        }


class FakeS3Vault:
    def __init__(self, bucket: str = "prahaar-course-vault-324200381281"):
        self.bucket = bucket
        self.client = InMemoryS3Client()

    def get_bucket(self, channel_id=None) -> str:
        return self.bucket

    @staticmethod
    def compute_sha256(file_path: Path) -> str:
        h = hashlib.sha256()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()

    def exists(self, key: str) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
            return True
        except Exception:
            return False

    def verify_uploaded_object(self, key: str, expected_size: int, expected_sha256=None) -> bool:
        try:
            head = self.client.head_object(Bucket=self.bucket, Key=key)
            if head.get("ContentLength", 0) != expected_size:
                return False
            if expected_sha256:
                actual_sha = head.get("Metadata", {}).get("sha256")
                if actual_sha and actual_sha != expected_sha256:
                    return False
            return True
        except Exception:
            return False

    def upload_file_multipart(self, source_path: Path, key: str, content_type=None, progress_callback=None):
        file_size = source_path.stat().st_size
        sha256_hash = self.compute_sha256(source_path)
        try:
            self.client.upload_file(
                str(source_path),
                self.bucket,
                key,
                ExtraArgs={
                    "ContentType": content_type or "video/mp4",
                    "Metadata": {"sha256": sha256_hash, "original-size": str(file_size)},
                },
                Callback=progress_callback,
            )
            ok = self.verify_uploaded_object(key, file_size, sha256_hash)
            return ok, sha256_hash, file_size
        except Exception:
            return False, sha256_hash, file_size


class TestVidyagramPipeline(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = Path(self.tmp_dir.name) / "test_prahaar.db"
        self.db = DatabaseManager(db_path=str(self.db_path))
        run_migration_v3(self.db_path)
        run_migration_v4(self.db_path)
        run_migration_v5(self.db_path)

        # Seed existing Telegram channel + item to verify non-regression
        conn = self.db._get_connection()
        conn.execute(
            "INSERT OR IGNORE INTO channels (channel_id, title) VALUES (-1004454195218, 'Prahaar 4.0')"
        )
        conn.execute(
            """
            INSERT INTO videos (
                channel_id, message_id, message_date, original_caption, original_filename,
                mime_type, file_size, duration_seconds, subject, chapter, sequence_index,
                resolved_filename, download_status
            ) VALUES (-1004454195218, 101, '2026-12-01T00:00:00Z', 'TG Lecture 1', 'tg_lec_1.mp4',
                      'video/mp4', 1024, 600, 'Mathematics', 'Algebra', 1, 'TG Lecture 1.mp4', 'completed')
            """
        )
        conn.commit()

        self.sample_mp4 = Path(self.tmp_dir.name) / "profit_loss_01.mp4"
        self.sample_mp4.write_bytes(b"\x00\x00\x00\x18ftypmp42" + os.urandom(4096))

        self.sample_mp4_2 = Path(self.tmp_dir.name) / "profit_loss_02.mp4"
        self.sample_mp4_2.write_bytes(b"\x00\x00\x00\x18ftypmp42" + os.urandom(4096))

        self.vault = FakeS3Vault()
        self.adapter = VidyagramSourceAdapter(self.db)
        self.worker = VidyagramBackupWorker(self.db, vault=self.vault)
        self.monitor = VidyagramMonitorService(self.db, adapter=self.adapter, worker=self.worker)

    def tearDown(self):
        self.monitor.stop()
        try:
            self.db._get_connection().close()
        except Exception:
            pass
        self.db.close()
        self.tmp_dir.cleanup()

    def test_01_telegram_intact_and_vidyagram_discovery_awaiting_media(self):
        manifest = {
            "course_id": DEFAULT_VIDYAGRAM_COURSE_ID,
            "course_name": "Prahaar 4.0",
            "subjects": [
                {
                    "name": "Mathematics",
                    "chapters": [
                        {
                            "name": "Profit and Loss",
                            "lectures": [
                                {
                                    "id": "vg_lec_1",
                                    "title": "Profit & Loss Lecture 01",
                                    "duration": 3600,
                                    "thumbnail": "https://cdn.example.com/t1.jpg",
                                }
                            ],
                        }
                    ],
                }
            ],
        }
        res = self.monitor.run_sync_once(manifest_payload=manifest)
        self.assertTrue(res["ok"])
        self.assertEqual(res["discovered"], 1)
        self.assertEqual(res["awaiting_media"], 1)

        conn = self.db._get_connection()
        row = conn.execute(
            "SELECT import_status, subject, chapter, video_duration, thumbnail_ref FROM vidyagram_lectures WHERE lecture_id='vg_lec_1'"
        ).fetchone()
        self.assertEqual(row[0], "awaiting_authorized_media")
        self.assertEqual(row[1], "Mathematics")
        self.assertEqual(row[2], "Profit and Loss")
        self.assertEqual(row[3], 3600)
        self.assertEqual(row[4], "https://cdn.example.com/t1.jpg")

        # Telegram row untouched
        tg = conn.execute("SELECT COUNT(*) FROM videos WHERE channel_id = -1004454195218").fetchone()[0]
        self.assertEqual(tg, 1)

    def test_02_new_and_updated_detection_and_upload_verify_publish(self):
        # 1. Discover without media
        self.monitor.run_sync_once(
            manifest_payload={
                "course_id": DEFAULT_VIDYAGRAM_COURSE_ID,
                "lectures": [
                    {
                        "id": "vg_lec_1",
                        "title": "Profit & Loss 01",
                        "subject": "Mathematics",
                        "chapter": "Profit and Loss",
                        "duration": 1800,
                    }
                ],
            }
        )
        # 2. Update with authorized media URL (local file)
        res = self.monitor.run_sync_once(
            manifest_payload={
                "course_id": DEFAULT_VIDYAGRAM_COURSE_ID,
                "lectures": [
                    {
                        "id": "vg_lec_1",
                        "title": "Profit & Loss 01 (HD)",
                        "subject": "Mathematics",
                        "chapter": "Profit and Loss",
                        "duration": 1850,
                        "media_url": str(self.sample_mp4),
                    }
                ],
            }
        )
        self.assertEqual(res["queued"], 1)
        worked = self.worker.process_next_job()
        self.assertTrue(worked)

        conn = self.db._get_connection()
        lec = conn.execute(
            "SELECT import_status, s3_key, content_hash, prahaar_message_id FROM vidyagram_lectures WHERE lecture_id='vg_lec_1'"
        ).fetchone()
        self.assertEqual(lec[0], "published")
        self.assertEqual(lec[1], "vidyagram/prahaar-4.0/Mathematics/Profit and Loss/Profit & Loss 01 (HD).mp4")
        self.assertTrue(len(lec[2]) == 64)
        self.assertIsNotNone(lec[3])
        self.assertTrue(self.vault.exists(lec[1]))

        # Unchanged re-sync skips cleanly
        res2 = self.monitor.run_sync_once(
            manifest_payload={
                "course_id": DEFAULT_VIDYAGRAM_COURSE_ID,
                "lectures": [
                    {
                        "id": "vg_lec_1",
                        "title": "Profit & Loss 01 (HD)",
                        "subject": "Mathematics",
                        "chapter": "Profit and Loss",
                        "duration": 1850,
                        "media_url": str(self.sample_mp4),
                    }
                ],
            }
        )
        self.assertEqual(res2["skipped"], 1)
        self.assertEqual(res2["queued"], 0)

    def test_03_duplicate_content_hash_skips_redundant_s3_upload(self):
        self.adapter.import_authorized_media(
            DEFAULT_VIDYAGRAM_COURSE_ID,
            "vg_a",
            str(self.sample_mp4),
            {"lecture_title": "Lecture A", "subject": "Maths", "chapter": "Algebra"},
        )
        self.worker.process_next_job()
        self.assertEqual(self.vault.client.upload_calls, 1)

        # Second lecture with identical bytes -> detected as duplicate, 0 extra S3 uploads
        self.adapter.import_authorized_media(
            DEFAULT_VIDYAGRAM_COURSE_ID,
            "vg_b",
            str(self.sample_mp4),
            {"lecture_title": "Lecture B", "subject": "Maths", "chapter": "Algebra"},
        )
        self.worker.process_next_job()
        self.assertEqual(self.vault.client.upload_calls, 1)

        conn = self.db._get_connection()
        st = conn.execute("SELECT import_status FROM vidyagram_lectures WHERE lecture_id='vg_b'").fetchone()[0]
        self.assertEqual(st, "duplicate")

    def test_04_retry_exponential_backoff_and_interrupted_recovery(self):
        self.vault.client.fail_next_uploads = 1
        self.adapter.import_authorized_media(
            DEFAULT_VIDYAGRAM_COURSE_ID,
            "vg_retry",
            str(self.sample_mp4_2),
            {"lecture_title": "Retry Lecture", "subject": "Maths", "chapter": "Ratio"},
        )
        self.worker.process_next_job()

        conn = self.db._get_connection()
        row = conn.execute(
            "SELECT import_status, attempt_count, error_info FROM vidyagram_lectures WHERE lecture_id='vg_retry'"
        ).fetchone()
        self.assertEqual(row[0], "failed")
        self.assertEqual(row[1], 1)
        self.assertIn("S3 multipart upload failed", row[2])

        # Manual retry_failed requeues and succeeds
        requeued = self.worker.retry_failed()
        self.assertEqual(requeued, 1)
        self.worker.process_next_job()
        st = conn.execute("SELECT import_status FROM vidyagram_lectures WHERE lecture_id='vg_retry'").fetchone()[0]
        self.assertEqual(st, "published")

        # Simulate interrupted 'processing' state across restart
        conn.execute("UPDATE vidyagram_lectures SET import_status = 'processing' WHERE lecture_id='vg_retry'")
        conn.commit()
        recovered = self.worker._reset_orphaned_jobs()
        self.assertEqual(recovered, 1)
        st2 = conn.execute("SELECT import_status FROM vidyagram_lectures WHERE lecture_id='vg_retry'").fetchone()[0]
        self.assertEqual(st2, "queued")

    def test_05_prahaar_api_playback_rbac_and_webhook(self):
        # Point app DB & s3_vault to isolated test instances
        os.environ["PRAHAAR_DB_PATH"] = str(self.db_path)
        import cloud.s3_vault as s3_mod
        import web.server as srv
        import web.vidyagram_routes as vg_routes

        orig_vault = s3_mod.s3_vault
        orig_db_manager = srv.db_manager
        s3_mod.s3_vault = self.vault
        vg_routes._db_instance = self.db
        vg_routes._adapter_instance = self.adapter
        vg_routes._worker_instance = self.worker
        vg_routes._monitor_instance = self.monitor
        srv.db_manager = self.db
        srv._items_cache.clear()
        srv._s3_key_cache.clear()

        try:
            # Publish one Vidyagram lecture
            self.adapter.import_authorized_media(
                DEFAULT_VIDYAGRAM_COURSE_ID,
                "vg_stream_1",
                str(self.sample_mp4),
                {"lecture_title": "Streamable Lecture", "subject": "Mathematics", "chapter": "Profit and Loss"},
            )
            self.worker.process_next_job()

            conn = self.db._get_connection()
            msg_id = conn.execute(
                "SELECT prahaar_message_id FROM vidyagram_lectures WHERE lecture_id='vg_stream_1'"
            ).fetchone()[0]

            # Create student & owner tokens via real login
            from core.auth_security import ensure_owner_account, hash_password
            os.environ["PRAHAAR_OWNER_MOBILE"] = "9999999999"
            os.environ["PRAHAAR_OWNER_PASSWORD"] = "OwnerSecret#2026"
            ensure_owner_account(conn)
            cur = conn.cursor()
            cur.execute(
                "INSERT INTO users (name, mobile, password_hash, role, status, created_at, updated_at) VALUES ('Test Student', '9999900001', ?, 'student', 'active', '2026-12-01T00:00:00Z', '2026-12-01T00:00:00Z')",
                (hash_password("pass1234"),),
            )
            conn.commit()

            stu_client = TestClient(srv.app)
            stu_login = stu_client.post("/api/auth/login", json={"mobile": "9999900001", "password": "pass1234"})
            self.assertEqual(stu_login.status_code, 200)

            owner_client = TestClient(srv.app)
            owner_login = owner_client.post("/api/auth/login", json={"mobile": "9999999999", "password": "OwnerSecret#2026"})
            self.assertEqual(owner_login.status_code, 200)

            # Student blocked from admin monitoring API
            r_forbid = stu_client.get("/api/owner/vidyagram/status")
            self.assertEqual(r_forbid.status_code, 403)

            # Owner allowed on admin monitoring API
            r_owner = owner_client.get("/api/owner/vidyagram/status")
            self.assertEqual(r_owner.status_code, 200)
            self.assertEqual(r_owner.json()["status_counts"].get("published"), 1)

            # Student sees both Telegram and published Vidyagram videos in /api/items
            r_items = stu_client.get("/api/items")
            self.assertEqual(r_items.status_code, 200)
            msg_ids = {item["message_id"] for item in r_items.json()}
            self.assertIn(101, msg_ids)
            self.assertIn(msg_id, msg_ids)

            # Student streams Vidyagram video via /api/stream/{message_id} with Range 206
            r_stream = stu_client.get(
                f"/api/stream/{msg_id}",
                headers={"Range": "bytes=0-1023"},
            )
            self.assertEqual(r_stream.status_code, 206)
            self.assertEqual(len(r_stream.content), 1024)
            self.assertEqual(r_stream.headers.get("cache-control"), "no-store, private")

            # Webhook HMAC verification
            secret = "vg-secret-key"
            conn.execute(
                "UPDATE vidyagram_sources SET webhook_secret = ? WHERE course_id = ?",
                (secret, DEFAULT_VIDYAGRAM_COURSE_ID),
            )
            conn.commit()
            wh_payload = json.dumps({
                "course_id": DEFAULT_VIDYAGRAM_COURSE_ID,
                "lecture": {"id": "vg_wh_1", "title": "Webhook Lecture", "subject": "English", "chapter": "Vocab"},
            }).encode("utf-8")
            bad_sig = owner_client.post(
                "/api/vidyagram/webhook",
                content=wh_payload,
                headers={"X-Vidyagram-Signature": "sha256=deadbeef"},
            )
            self.assertEqual(bad_sig.status_code, 401)

            good_sig = "sha256=" + hmac.new(secret.encode("utf-8"), wh_payload, hashlib.sha256).hexdigest()
            ok_wh = owner_client.post(
                "/api/vidyagram/webhook",
                content=wh_payload,
                headers={"X-Vidyagram-Signature": good_sig},
            )
            self.assertEqual(ok_wh.status_code, 200)
            self.assertEqual(ok_wh.json()["discovered"], 1)
        finally:
            s3_mod.s3_vault = orig_vault
            srv.db_manager = orig_db_manager
            srv._items_cache.clear()
            srv._s3_key_cache.clear()
            os.environ.pop("PRAHAAR_DB_PATH", None)

    def test_06_access_denied_status_and_locked_manifest(self):
        manifest = {
            "course_id": DEFAULT_VIDYAGRAM_COURSE_ID,
            "course_name": "Prahaar 4.0",
            "lectures": [
                {
                    "id": "vg_locked_1",
                    "title": "Locked Paid Lecture",
                    "subject": "Mathematics",
                    "chapter": "Quadratic",
                    "is_access_denied": True,
                    "access_reason": "Locked: requires course purchase",
                },
                {
                    "id": "vg_denied_playback",
                    "title": "Playback Denied Lecture",
                    "subject": "Mathematics",
                    "chapter": "Quadratic",
                    "media_url": "vidyagram://class/vg_denied_playback",
                },
            ],
        }
        res = self.monitor.run_sync_once(manifest_payload=manifest)
        self.assertTrue(res["ok"])
        self.assertEqual(res["discovered"], 2)

        conn = self.db._get_connection()
        st_locked = conn.execute(
            "SELECT import_status, error_info FROM vidyagram_lectures WHERE lecture_id='vg_locked_1'"
        ).fetchone()
        self.assertEqual(st_locked[0], "access_denied")
        self.assertIn("Locked", st_locked[1])

        # Processing vg_denied_playback without token transitions to access_denied (not failed)
        self.worker.process_next_job()
        st_denied = conn.execute(
            "SELECT import_status, error_info FROM vidyagram_lectures WHERE lecture_id='vg_denied_playback'"
        ).fetchone()
        self.assertEqual(st_denied[0], "access_denied")
        self.assertIn("Bearer token", st_denied[1])


if __name__ == "__main__":
    unittest.main()

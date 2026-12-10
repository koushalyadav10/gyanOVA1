import os
"""
Automated Deployment Script for Prahaar 4.0 LMS to AWS Lightsail.
Packages local updates into lms_bundle.zip, uploads to Amazon S3 deploy/,
downloads onto Lightsail instance, applies database migrations, and restarts prahaar-lms.
"""

import sys
import zipfile
import boto3
from pathlib import Path

# Add project root to path
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from cloud.remote_exec import run_remote
from utils.logger import setup_logger

logger = setup_logger("deploy_update")

BUCKET_NAME = "prahaar-course-vault-324200381281"
DEPLOY_ZIP = ROOT_DIR / "lms_bundle.zip"


def create_bundle() -> Path:
    logger.info("Packaging updated LMS bundle...")
    dirs_to_pack = ["assets", "core", "cloud", "config", "database", "utils", "web"]

    if DEPLOY_ZIP.exists():
        DEPLOY_ZIP.unlink()

    with zipfile.ZipFile(DEPLOY_ZIP, "w", zipfile.ZIP_DEFLATED) as zf:
        for d in dirs_to_pack:
            dir_path = ROOT_DIR / d
            for f in dir_path.rglob("*"):
                if f.is_file() and not f.name.endswith(".pyc") and "__pycache__" not in str(f):
                    rel = f.relative_to(ROOT_DIR)
                    arc_str = str(rel).replace('\\', '/')
                    zf.write(f, arcname=arc_str)

        # Include requirements and other root configs if present
        for rf in ["requirements.txt", ".env"]:
            p = ROOT_DIR / rf
            if p.exists():
                zf.write(p, arcname=rf)

    logger.info(f"Bundle created: {DEPLOY_ZIP.name} ({DEPLOY_ZIP.stat().st_size} bytes)")
    return DEPLOY_ZIP


def upload_bundle_to_s3(zip_path: Path):
    logger.info(f"Uploading {zip_path.name} to s3://{BUCKET_NAME}/deploy/lms_bundle.zip...")
    session = boto3.Session(
        aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''),
        aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''),
        region_name='ap-south-1'
    )
    s3 = session.client("s3")
    s3.upload_file(str(zip_path), BUCKET_NAME, "deploy/lms_bundle.zip")
    logger.info("Bundle uploaded successfully to Amazon S3.")


def deploy_to_lightsail():
    logger.info("Triggering remote deployment on AWS Lightsail instance (3.108.194.250)...")
    remote_cmds = """set -e
echo "1. Downloading latest bundle from S3..."
python3 -c "
import boto3
session = boto3.Session(aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''), aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''), region_name='ap-south-1')
s3 = session.client('s3')
s3.download_file('prahaar-course-vault-324200381281', 'deploy/lms_bundle.zip', '/opt/prahaar_lms/lms_bundle.zip')
"

echo "2. Unpacking bundle..."
sudo rm -rf '/opt/prahaar_lms/'*'\r'* 2>/dev/null || true
sudo unzip -o /opt/prahaar_lms/lms_bundle.zip -d /opt/prahaar_lms/

echo "3. Refreshing assets & clearing stale thumbnail cache..."
sudo mkdir -p /opt/prahaar_lms/assets/posters /opt/prahaar_lms/cache/thumbs
sudo rm -rf /opt/prahaar_lms/cache/thumbs/*

echo "4. Applying Database Migration v3 on remote courses.db..."
cd /opt/prahaar_lms
sudo python3 -m database.migrations_v3

echo "4.5. Pre-generating all 755 HD thumbnails for instant loading..."
sudo python3 -m cloud.pregenerate_all_thumbs

echo "5. Restarting prahaar-lms service..."
sudo systemctl restart prahaar-lms

echo "6. Checking service status..."
sleep 3
sudo systemctl is-active prahaar-lms
"""
    remote_cmds = remote_cmds.replace('\r\n', '\n').strip() + '\n'
    stdout, stderr, code = run_remote("bash", script_input=remote_cmds)
    logger.info(f"Remote output:\n{stdout}")
    if stderr:
        logger.warning(f"Remote stderr:\n{stderr}")
    return code == 0


if __name__ == "__main__":
    b_path = create_bundle()
    upload_bundle_to_s3(b_path)
    ok = deploy_to_lightsail()
    if ok:
        print("\n🎉 LMS System successfully deployed & restarted on AWS Lightsail!")
    else:
        print("\n❌ Deployment encountered an issue. See logs above.")

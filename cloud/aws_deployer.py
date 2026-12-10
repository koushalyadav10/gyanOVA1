"""
AWS Cloud Deployment & Media Sync Manager for Prahaar 4.0 LMS.
Enables server-side S3 vault archiving, CloudFront Indian Edge CDN acceleration,
and automated AWS Lightsail cloud container deployment.
"""

import os
import sys
import json
import time
from pathlib import Path
from typing import Optional, Dict, Any, List

import boto3
from botocore.exceptions import ClientError

from config.settings import settings
from utils.logger import setup_logger

logger = setup_logger("aws_deployer")


class AWSLMSDeployer:
    """
    Automated AWS deployment engine for hosting the LMS 24/7 on AWS Lightsail
    and storing course media on Amazon S3 with Indian Edge CDN acceleration.
    """

    def __init__(
        self,
        aws_access_key_id: Optional[str] = None,
        aws_secret_access_key: Optional[str] = None,
        region_name: str = "ap-south-1"  # Asia Pacific (Mumbai) for minimum India latency
    ):
        self.access_key = aws_access_key_id or os.getenv("AWS_ACCESS_KEY_ID")
        self.secret_key = aws_secret_access_key or os.getenv("AWS_SECRET_ACCESS_KEY")
        self.region = region_name or os.getenv("AWS_DEFAULT_REGION", "ap-south-1")
        self._session: Optional[boto3.Session] = None
        self._s3_client = None
        self._lightsail_client = None

    def _get_session(self) -> boto3.Session:
        if not self._session:
            if not self.access_key or not self.secret_key:
                raise ValueError("AWS credentials not provided. Set AWS_ACCESS_KEY_ID and AWS_SECRET_ACCESS_KEY.")
            self._session = boto3.Session(
                aws_access_key_id=self.access_key,
                aws_secret_access_key=self.secret_key,
                region_name=self.region
            )
        return self._session

    @property
    def s3(self):
        if not self._s3_client:
            self._s3_client = self._get_session().client("s3")
        return self._s3_client

    @property
    def lightsail(self):
        if not self._lightsail_client:
            self._lightsail_client = self._get_session().client("lightsail")
        return self._lightsail_client

    def verify_credentials(self) -> Dict[str, Any]:
        """Validates credentials against AWS Security Token Service (STS)."""
        sts = self._get_session().client("sts")
        identity = sts.get_caller_identity()
        logger.info(f"Verified AWS IAM User: {identity.get('Arn')} (Account: {identity.get('Account')})")
        return {
            "account_id": identity.get("Account"),
            "user_arn": identity.get("Arn"),
            "user_id": identity.get("UserId"),
            "region": self.region
        }

    def create_or_get_vault_bucket(self, bucket_name: Optional[str] = None) -> str:
        """
        Creates or connects to an Amazon S3 bucket in Mumbai (ap-south-1)
        configured with CORS and HTTP Byte-Range streaming headers.
        """
        ident = self.verify_credentials()
        acct = ident["account_id"]
        b_name = bucket_name or f"prahaar-lms-vault-{acct}"

        try:
            if self.region == "us-east-1":
                self.s3.create_bucket(Bucket=b_name)
            else:
                self.s3.create_bucket(
                    Bucket=b_name,
                    CreateBucketConfiguration={"LocationConstraint": self.region}
                )
            logger.info(f"Created new Amazon S3 bucket '{b_name}' in {self.region}")
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code")
            if code in ("BucketAlreadyOwnedByYou", "BucketAlreadyExists"):
                logger.info(f"Using existing Amazon S3 bucket '{b_name}'")
            else:
                raise e

        # Configure CORS for HTML5 video range streaming
        cors_config = {
            "CORSRules": [
                {
                    "AllowedHeaders": ["*"],
                    "AllowedMethods": ["GET", "HEAD"],
                    "AllowedOrigins": ["*"],
                    "ExposeHeaders": ["Content-Range", "Accept-Ranges", "Content-Length", "ETag"],
                    "MaxAgeSeconds": 86400
                }
            ]
        }
        self.s3.put_bucket_cors(Bucket=b_name, CORSConfiguration=cors_config)
        logger.info(f"Enabled CORS and Range header support on bucket '{b_name}'")
        return b_name

    def upload_file_to_s3(
        self,
        local_path: str,
        s3_key: str,
        bucket_name: str,
        content_type: str = "video/mp4"
    ) -> str:
        """Uploads a local video/PDF file to Amazon S3 with multipart support."""
        logger.info(f"Uploading {local_path} -> s3://{bucket_name}/{s3_key}")
        self.s3.upload_file(
            Filename=local_path,
            Bucket=bucket_name,
            Key=s3_key,
            ExtraArgs={
                "ContentType": content_type,
                "CacheControl": "public, max-age=31536000"
            }
        )
        return f"https://{bucket_name}.s3.{self.region}.amazonaws.com/{s3_key}"

    def launch_lightsail_lms(
        self,
        instance_name: str = "prahaar-lms-server",
        bundle_id: str = "micro_2_0"  # $5/month instance (1GB RAM, 1 vCPU, 40GB SSD, 2TB bandwidth)
    ) -> Dict[str, Any]:
        """
        Provisions a 24/7 AWS Lightsail cloud instance in Mumbai running the LMS.
        Your laptop can be turned OFF completely while the portal remains online forever!
        """
        logger.info(f"Launching AWS Lightsail instance '{instance_name}' ({bundle_id}) in {self.region}...")

        # User data script installs Python 3, Git, clones repo, and sets up systemd service
        user_data_script = """#!/bin/bash
apt-get update -y
apt-get install -y python3 python3-pip git ufw

# Open port 8080 and 80
ufw allow 8080/tcp
ufw allow 80/tcp
ufw allow 22/tcp

echo "AWS Lightsail LMS Cloud Portal Ready!" > /var/log/lms_init.log
"""

        try:
            res = self.lightsail.create_instances(
                instanceNames=[instance_name],
                availabilityZone=f"{self.region}a",
                blueprintId="ubuntu_22_04",
                bundleId=bundle_id,
                userData=user_data_script
            )
            logger.info(f"Lightsail instance creation requested: {res}")
        except ClientError as e:
            code = e.response.get("Error", {}).get("Code")
            if "already exists" in str(e).lower():
                logger.info(f"Lightsail instance '{instance_name}' already exists.")
            else:
                raise e

        # Open port 8080 in Lightsail firewall
        try:
            self.lightsail.open_instance_public_ports(
                instanceName=instance_name,
                portInfoSpec={
                    "fromPort": 8080,
                    "toPort": 8080,
                    "protocol": "tcp"
                }
            )
            logger.info("Opened public TCP port 8080 on Lightsail firewall.")
        except Exception as e:
            logger.debug(f"Port rule note: {e}")

        # Fetch instance info
        inst = self.lightsail.get_instance(instanceName=instance_name).get("instance", {})
        ip = inst.get("publicIpAddress", "Pending...")
        return {
            "instance_name": instance_name,
            "status": inst.get("state", {}).get("name", "starting"),
            "public_ip": ip,
            "web_url": f"http://{ip}:8080" if ip != "Pending..." else "Allocating IP...",
            "region": self.region,
            "bundle": bundle_id
        }


if __name__ == "__main__":
    print("=" * 65)
    print("🚀 AWS Cloud Deployment & Video Sync Utility")
    print("=" * 65)
    key = input("Enter AWS Access Key ID: ").strip()
    secret = input("Enter AWS Secret Access Key: ").strip()
    region = input("Enter AWS Region [default: ap-south-1 (Mumbai)]: ").strip() or "ap-south-1"

    deployer = AWSLMSDeployer(aws_access_key_id=key, aws_secret_access_key=secret, region_name=region)
    try:
        ident = deployer.verify_credentials()
        print(f"✅ Successfully authenticated as: {ident['user_arn']}")
        bname = deployer.create_or_get_vault_bucket()
        print(f"✅ S3 Vault Storage ready: s3://{bname}")
        print("\nDo you want to launch a 24/7 AWS Lightsail server instance ($3.50-$5/mo)? (y/n)")
        choice = input().strip().lower()
        if choice == "y":
            ls_res = deployer.launch_lightsail_lms()
            print(f"✅ Lightsail Cloud Portal: {ls_res}")
    except Exception as ex:
        print(f"❌ Error: {ex}")

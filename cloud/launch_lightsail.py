import os
import time
import boto3

session = boto3.Session(
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''),
    region_name='ap-south-1'
)
ls = session.client('lightsail')
instance_name = 'prahaar-lms-server'

print("Terminating stale instance to deploy clean setup...")
try:
    ls.delete_instance(instanceName=instance_name)
    print("Instance deletion requested.")
    time.sleep(8)
except Exception as e:
    print("Delete note:", e)

user_data = """#!/bin/bash
exec > /var/log/user_data_lms.log 2>&1
echo "=== Starting Prahaar LMS Automated Cloud Deployment ==="
export DEBIAN_FRONTEND=noninteractive

apt-get update -y
apt-get install -y python3 python3-pip python3-venv unzip curl ufw

ufw allow 80/tcp
ufw allow 8080/tcp
ufw allow 22/tcp

mkdir -p /opt/prahaar_lms
cd /opt/prahaar_lms

python3 -m pip install boto3

cat << 'EOF' > /opt/prahaar_lms/get_bundle.py
import boto3
session = boto3.Session(
    aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''),
    aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''),
    region_name='ap-south-1'
)
s3 = session.client('s3')
s3.download_file('prahaar-course-vault-324200381281', 'deploy/lms_bundle.zip', '/opt/prahaar_lms/lms_bundle.zip')
print('Downloaded bundle successfully.')
EOF

python3 /opt/prahaar_lms/get_bundle.py
unzip -o /opt/prahaar_lms/lms_bundle.zip -d /opt/prahaar_lms/

python3 -m pip install fastapi "uvicorn[standard]" telethon jinja2 python-multipart python-dotenv requests boto3

cat << 'EOF' > /etc/systemd/system/prahaar-lms.service
[Unit]
Description=Prahaar 4.0 Streaming LMS Portal
After=network.target

[Service]
Type=simple
User=root
WorkingDirectory=/opt/prahaar_lms
ExecStart=/usr/local/bin/uvicorn web.server:app --host 0.0.0.0 --port 8080
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable prahaar-lms
systemctl start prahaar-lms

echo "=== Prahaar LMS Cloud Portal Successfully Started ==="
"""

print("Provisioning fresh Lightsail instance...")
res = ls.create_instances(
    instanceNames=[instance_name],
    availabilityZone='ap-south-1a',
    blueprintId='ubuntu_22_04',
    bundleId='micro_3_1',
    userData=user_data
)
print("Instance creation submitted successfully.")

time.sleep(3)

for p in [8080, 80]:
    try:
        ls.open_instance_public_ports(
            instanceName=instance_name,
            portInfo={'fromPort': p, 'toPort': p, 'protocol': 'tcp'}
        )
        print(f"Port {p} opened in Lightsail firewall.")
    except Exception as e:
        print(f"Port {p} note: {e}")

time.sleep(2)
inst = ls.get_instance(instanceName=instance_name).get('instance', {})
ip = inst.get('publicIpAddress', 'Allocating IP...')
print(f"State: {inst.get('state', {}).get('name')}")
print(f"Public IP Address: {ip}")
print(f"Web LMS URL: http://{ip}:8080")

import os
import boto3, subprocess

print("Refreshing AWS Lightsail SSH credentials...")
session = boto3.Session(aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''), aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''), region_name='ap-south-1')
ls = session.client('lightsail')
details = ls.get_instance_access_details(instanceName='prahaar-lms-server')['accessDetails']
with open('cloud/lightsail_key.pem', 'w') as f:
    f.write(details['privateKey'])
with open('cloud/lightsail_key.pem-cert.pub', 'w') as f:
    f.write(details['certKey'])

files = [
    ('core/telegram_client.py', '/opt/prahaar_lms/core/telegram_client.py'),
    ('core/stream_engine.py', '/opt/prahaar_lms/core/stream_engine.py'),
    ('web/server.py', '/opt/prahaar_lms/web/server.py'),
]

for src, dst in files:
    print(f"Uploading {src} -> {dst}...")
    scp_cmd = [
        'scp', '-i', 'cloud/lightsail_key.pem',
        '-o', 'CertificateFile=cloud/lightsail_key.pem-cert.pub',
        '-o', 'StrictHostKeyChecking=no',
        src, f'ubuntu@3.108.194.250:{dst}'
    ]
    res = subprocess.run(scp_cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"SCP Error on {src}:", res.stderr)
    else:
        print(f"Uploaded {src} successfully.")

print("Restarting prahaar-lms systemd service...")
restart_cmd = [
    'ssh', '-i', 'cloud/lightsail_key.pem',
    '-o', 'CertificateFile=cloud/lightsail_key.pem-cert.pub',
    '-o', 'StrictHostKeyChecking=no',
    'ubuntu@3.108.194.250',
    'sudo systemctl restart prahaar-lms && sleep 2 && systemctl status prahaar-lms --no-pager'
]
res = subprocess.run(restart_cmd, capture_output=True, text=True)
print(res.stdout)
print(res.stderr)

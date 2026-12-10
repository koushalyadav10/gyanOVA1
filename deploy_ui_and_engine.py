import os
import boto3
import subprocess

session = boto3.Session(aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''), aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''), region_name='ap-south-1')
ls = session.client('lightsail')
details = ls.get_instance_access_details(instanceName='prahaar-lms-server')['accessDetails']
with open('cloud/lightsail_key.pem', 'w') as f:
    f.write(details['privateKey'])
with open('cloud/lightsail_key.pem-cert.pub', 'w') as f:
    f.write(details['certKey'])

files = [
    ('core/stream_engine.py', '/opt/prahaar_lms/core/stream_engine.py'),
    ('web/templates/index.html', '/opt/prahaar_lms/web/templates/index.html'),
]

for src, dst in files:
    scp_cmd = [
        'scp', '-i', 'cloud/lightsail_key.pem',
        '-o', 'CertificateFile=cloud/lightsail_key.pem-cert.pub',
        '-o', 'StrictHostKeyChecking=no',
        src, f'ubuntu@3.108.194.250:{dst}'
    ]
    res = subprocess.run(scp_cmd, capture_output=True, text=True)
    if res.returncode == 0:
        print(f"Uploaded {src} -> {dst}")
    else:
        print(f"Error uploading {src}:", res.stderr)

# Restart service
restart_cmd = [
    'ssh', '-i', 'cloud/lightsail_key.pem',
    '-o', 'CertificateFile=cloud/lightsail_key.pem-cert.pub',
    '-o', 'StrictHostKeyChecking=no',
    'ubuntu@3.108.194.250',
    'sudo systemctl restart prahaar-lms && sleep 1 && systemctl status prahaar-lms --no-pager'
]
res = subprocess.run(restart_cmd, capture_output=True, text=True)
print("Restart output:\n", res.stdout)
if res.stderr:
    print("Restart stderr:\n", res.stderr)

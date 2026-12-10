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

scp_cmd = [
    'scp', '-i', 'cloud/lightsail_key.pem',
    '-o', 'CertificateFile=cloud/lightsail_key.pem-cert.pub',
    '-o', 'StrictHostKeyChecking=no',
    'database/migrations_v3.py',
    'ubuntu@3.108.194.250:/opt/prahaar_lms/database/migrations_v3.py'
]
subprocess.run(scp_cmd, check=True)

ssh_cmd = [
    'ssh', '-i', 'cloud/lightsail_key.pem',
    '-o', 'CertificateFile=cloud/lightsail_key.pem-cert.pub',
    '-o', 'StrictHostKeyChecking=no',
    'ubuntu@3.108.194.250',
    'cd /opt/prahaar_lms && python3 database/migrations_v3.py'
]
res = subprocess.run(ssh_cmd, capture_output=True, text=True)
print("STDOUT:", res.stdout)
print("STDERR:", res.stderr)

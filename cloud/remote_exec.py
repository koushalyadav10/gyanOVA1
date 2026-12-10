import os
from pathlib import Path
import boto3
import subprocess
import sys

DIR = Path(__file__).parent

def run_remote(cmd: str, script_input: str = None):
    session = boto3.Session(aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''), aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''), region_name='ap-south-1')
    ls = session.client('lightsail')
    details = ls.get_instance_access_details(instanceName='prahaar-lms-server')['accessDetails']
    key_path = DIR / 'lightsail_key.pem'
    cert_path = DIR / 'lightsail_key.pem-cert.pub'
    with open(key_path, 'w', encoding='utf-8') as f:
        f.write(details['privateKey'])
    with open(cert_path, 'w', encoding='utf-8') as f:
        f.write(details['certKey'])

    ssh_cmd = [
        'ssh', '-i', str(key_path),
        '-o', f'CertificateFile={cert_path}',
        '-o', 'StrictHostKeyChecking=no',
        '-o', 'BatchMode=yes',
        '-o', 'ConnectTimeout=10',
        'ubuntu@3.108.194.250',
        cmd
    ]
    input_bytes = script_input.replace('\r\n', '\n').encode('utf-8') if script_input else None
    res = subprocess.run(
        ssh_cmd,
        input=input_bytes,
        stdin=subprocess.DEVNULL if input_bytes is None else None,
        capture_output=True,
        timeout=120
    )
    out = res.stdout.decode('utf-8', errors='replace')
    err = res.stderr.decode('utf-8', errors='replace')
    return out, err, res.returncode

if __name__ == "__main__":
    c = sys.argv[1] if len(sys.argv) > 1 else "journalctl -u prahaar-lms --no-pager -n 40"
    out, err, code = run_remote(c)
    print("STDOUT:\n", out)
    if err:
        print("STDERR:\n", err)

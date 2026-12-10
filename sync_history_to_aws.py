import os
import sqlite3
import subprocess
import boto3
import json

local_conn = sqlite3.connect('data/courses.db')
local_conn.row_factory = sqlite3.Row
cur = local_conn.cursor()
cur.execute("""
    SELECT message_id, last_watched_at, watch_status, watch_count, watch_progress_secs
    FROM videos
    WHERE last_watched_at IS NOT NULL AND last_watched_at != ''
""")
rows = [dict(r) for r in cur.fetchall()]
print(f"Exported {len(rows)} watched records.")

with open('cloud/history_payload.json', 'w') as f:
    json.dump(rows, f)

# Refresh SSH
session = boto3.Session(aws_access_key_id=os.getenv('AWS_ACCESS_KEY_ID', ''), aws_secret_access_key=os.getenv('AWS_SECRET_ACCESS_KEY', ''), region_name='ap-south-1')
ls = session.client('lightsail')
details = ls.get_instance_access_details(instanceName='prahaar-lms-server')['accessDetails']
with open('cloud/lightsail_key.pem', 'w') as f:
    f.write(details['privateKey'])
with open('cloud/lightsail_key.pem-cert.pub', 'w') as f:
    f.write(details['certKey'])

# Copy JSON payload to Lightsail
scp_cmd = [
    'scp', '-i', 'cloud/lightsail_key.pem',
    '-o', 'CertificateFile=cloud/lightsail_key.pem-cert.pub',
    '-o', 'StrictHostKeyChecking=no',
    'cloud/history_payload.json',
    'ubuntu@3.108.194.250:/opt/prahaar_lms/data/history_payload.json'
]
subprocess.run(scp_cmd, check=True)

# Run importer on Lightsail
remote_code = """
import sqlite3, json
with open('/opt/prahaar_lms/data/history_payload.json') as f:
    items = json.load(f)
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
for item in items:
    c.execute('''
        UPDATE videos
        SET last_watched_at = ?, watch_status = ?, watch_count = ?, watch_progress_secs = ?
        WHERE message_id = ?
    ''', (item['last_watched_at'], item['watch_status'] or 'watched', item['watch_count'] or 1, item['watch_progress_secs'] or 0, item['message_id']))
conn.commit()
c.execute('SELECT COUNT(*) FROM videos WHERE last_watched_at IS NOT NULL')
print('Imported! Total watched count on AWS:', c.fetchone()[0])
"""

ssh_cmd = [
    'ssh', '-i', 'cloud/lightsail_key.pem',
    '-o', 'CertificateFile=cloud/lightsail_key.pem-cert.pub',
    '-o', 'StrictHostKeyChecking=no',
    'ubuntu@3.108.194.250',
    f'python3 -c "{remote_code}"'
]
res = subprocess.run(ssh_cmd, capture_output=True, text=True)
print("STDOUT:", res.stdout)
print("STDERR:", res.stderr)

from cloud.remote_exec import run_remote

test_script = """python3 -c "
import urllib.request
import json
import sqlite3

def test_get(url):
    req = urllib.request.urlopen(url)
    data = json.loads(req.read().decode('utf-8'))
    return data

def test_post(url, payload):
    req = urllib.request.Request(url, data=json.dumps(payload).encode('utf-8'), headers={'Content-Type': 'application/json'})
    res = urllib.request.urlopen(req)
    return json.loads(res.read().decode('utf-8'))

print('=== 1. /api/channels/list ===')
chans = test_get('http://127.0.0.1:8080/api/channels/list')
print(json.dumps(chans, indent=2))

print('=== 2. /api/analytics/summary ===')
summary = test_get('http://127.0.0.1:8080/api/analytics/summary')
print(json.dumps(summary, indent=2))

print('=== 3. /api/study_pass/create ===')
pass_obj = test_post('http://127.0.0.1:8080/api/study_pass/create', {'label': 'Brother Laptop Pass', 'duration_hours': 48})
print(json.dumps(pass_obj, indent=2))
token = pass_obj['token']

print('=== 4. /api/study_pass/verify ===')
v = test_get(f'http://127.0.0.1:8080/api/study_pass/verify/{token}')
print(json.dumps(v, indent=2))

print('=== 5. S3 Backup Jobs & Health Check in courses.db ===')
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
cur = conn.cursor()
cur.execute('SELECT status, count(*) FROM backup_jobs GROUP BY status')
print('Backup jobs status:', cur.fetchall())

cur.execute('SELECT COUNT(*) FROM backup_jobs WHERE status = \\'failed\\'')
print('Failed backup jobs count:', cur.fetchone()[0])

cur.execute('SELECT id, message_id, job_type, s3_key, file_size, updated_at FROM backup_jobs WHERE status = \\'completed\\' ORDER BY updated_at DESC LIMIT 5')
print('Latest 5 backed up items in S3:')
for r in cur.fetchall():
    print(' ', r)

cur.execute('SELECT count(*) FROM backup_history_log')
print('Total backup history log entries:', cur.fetchone()[0])
"
"""

out, err, code = run_remote("bash", script_input=test_script)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)

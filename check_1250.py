from cloud.remote_exec import run_remote

cmd = """python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
c.execute('SELECT message_id, resolved_filename, mime_type, file_size FROM videos WHERE message_id IN (1250, 1251)')
print('videos:', c.fetchall())
try:
    c.execute('SELECT message_id, s3_key, status FROM backup_jobs WHERE message_id IN (1250, 1251)')
    print('backup_jobs:', c.fetchall())
except Exception as e:
    print('backup_jobs err:', e)
"
"""
stdout, stderr, code = run_remote(cmd)
print("Remote STDOUT:\n", stdout)
if stderr:
    print("Remote STDERR:\n", stderr)

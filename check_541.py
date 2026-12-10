from cloud.remote_exec import run_remote

cmd = """python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
c.execute('SELECT id, message_id, status, attempt_count, file_size, s3_key FROM backup_jobs WHERE message_id = 541')
print('Job 541:', c.fetchone())
"
"""
out, err, code = run_remote(cmd)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)

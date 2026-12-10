from cloud.remote_exec import run_remote

script = """python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

c.execute('SELECT status, COUNT(*) FROM backup_jobs GROUP BY status')
print('=== BACKUP JOBS BY STATUS ===')
for row in c.fetchall():
    print(f'{row[0]}: {row[1]}')

c.execute('SELECT COUNT(*) FROM videos')
total_vids = c.fetchone()[0]
print(f'Total materials indexed: {total_vids}')

c.execute(\\"SELECT id, message_id, job_type, status, error_message, updated_at FROM backup_jobs WHERE status = 'downloading' LIMIT 5\\")
print('=== CURRENT ACTIVE TRANSFERS ===')
for r in c.fetchall():
    print(r)

c.execute(\\"SELECT id, message_id, job_type, error_message, updated_at FROM backup_jobs WHERE status = 'failed' LIMIT 5\\")
failed = c.fetchall()
print(f'Failed jobs count: {len(failed)}')
for r in failed:
    print(r)

c.execute(\\"SELECT id, message_id, job_type, s3_key, completed_at FROM backup_jobs WHERE status = 'completed' ORDER BY id DESC LIMIT 5\\")
print('=== LATEST COMPLETED S3 BACKUPS ===')
for r in c.fetchall():
    print(r)
"
"""

out, err, code = run_remote("bash", script_input=script)
print(out)
if err:
    print("Stderr:", err)

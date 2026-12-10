from cloud.remote_exec import run_remote

script = """
import sqlite3, subprocess

print("=== 1. SERVICE STATUS & DISK ===")
print(subprocess.check_output("systemctl is-active prahaar-lms && df -h /", shell=True, text=True))

print("=== 2. BACKUP WORKER LOGS (ERRORS / COMPLETIONS) ===")
logs = subprocess.check_output("journalctl -u prahaar-lms -n 150 --no-pager | grep -E 'backup_worker|ERROR|WARNING|Exception|Completed|Downloading|Uploading|FloodWait|S3' | tail -n 50", shell=True, text=True)
print(logs)

conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

print("\\n=== 3. PRAHAAR 4.0 BACKUP STATUS ===")
for r in c.execute("SELECT status, COUNT(*), ROUND(COALESCE(SUM(file_size),0)/(1024.0*1024*1024), 2) FROM backup_jobs WHERE channel_id=-1004454195218 GROUP BY status").fetchall():
    print(r)

print("\\n=== 4. FAILED OR DOWNLOADING JOBS ===")
for r in c.execute('''
    SELECT j.id, v.resolved_filename, j.status, j.attempt_count, j.bytes_processed, j.file_size, j.error_message, j.updated_at
    FROM backup_jobs j
    JOIN videos v ON j.channel_id=v.channel_id AND j.message_id=v.message_id
    WHERE j.channel_id=-1004454195218 AND j.status IN ('downloading', 'failed')
''').fetchall():
    print(r)

print("\\n=== 5. LAST 10 COMPLETED VIDEOS (PRAHAAR) ===")
for r in c.execute('''
    SELECT j.id, v.resolved_filename, ROUND(j.file_size/(1024.0*1024),1), COALESCE(j.completed_at, j.updated_at)
    FROM backup_jobs j
    JOIN videos v ON j.channel_id=v.channel_id AND j.message_id=v.message_id
    WHERE j.channel_id=-1004454195218 AND j.status='completed' AND v.mime_type != 'application/pdf'
    ORDER BY COALESCE(j.completed_at, j.updated_at) DESC LIMIT 10
''').fetchall():
    print(r)
"""

out, err, code = run_remote("python3", script_input=script)
print(out)
if err: print("ERR:", err)

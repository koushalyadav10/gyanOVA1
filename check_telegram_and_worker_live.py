from cloud.remote_exec import run_remote

script = """
import sqlite3, subprocess

print("=== 1. RECENT SERVICE LOGS ===")
logs = subprocess.check_output("journalctl -u prahaar-lms -n 50 --no-pager", shell=True, text=True)
print(logs[-3000:])

conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

print("\\n=== 2. PRAHAAR 4.0 LATEST MESSAGES IN DB ===")
for r in c.execute("SELECT message_id, message_date, resolved_filename, subject FROM videos WHERE channel_id = -1004454195218 ORDER BY message_id DESC LIMIT 10").fetchall():
    print(r)

print("\\n=== 3. ACTIVE / RECENT BACKUP JOBS ===")
for r in c.execute("SELECT j.id, j.message_id, v.resolved_filename, j.status, j.bytes_processed, j.file_size, j.updated_at FROM backup_jobs j JOIN videos v ON j.channel_id=v.channel_id AND j.message_id=v.message_id WHERE j.channel_id=-1004454195218 AND j.status IN ('downloading','completed','failed') ORDER BY j.updated_at DESC LIMIT 10").fetchall():
    print(r)

print("\\n=== 4. ACTUAL S3 UPLOADED SIZE VS PENDING SIZE (PRAHAAR 4.0) ===")
done_bytes = c.execute("SELECT COALESCE(SUM(file_size),0), COUNT(*) FROM backup_jobs WHERE channel_id=-1004454195218 AND status='completed'").fetchone()
pend_bytes = c.execute("SELECT COALESCE(SUM(file_size),0), COUNT(*) FROM backup_jobs WHERE channel_id=-1004454195218 AND status IN ('pending','downloading')").fetchone()
print(f"Completed: {done_bytes[1]} files, {done_bytes[0]/(1024**3):.2f} GB")
print(f"Pending:   {pend_bytes[1]} files, {pend_bytes[0]/(1024**3):.2f} GB")
"""

out, err, code = run_remote("python3", script_input=script)
print(out)
if err: print("ERR:", err)

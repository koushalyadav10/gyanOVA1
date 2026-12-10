from cloud.remote_exec import run_remote

script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

c.execute("SELECT id, message_id, status, file_size, bytes_processed FROM backup_jobs WHERE status IN ('downloading', 'uploading')")
rows = c.fetchall()
print(f"Stuck downloading/uploading jobs: {len(rows)}")
for r in rows[:10]:
    print(r)

# Reset them to pending
c.execute("UPDATE backup_jobs SET status = 'pending', bytes_processed = 0 WHERE status IN ('downloading', 'uploading')")
conn.commit()
print(f"Reset {c.rowcount} stuck jobs to 'pending'!")

c.execute("SELECT status, COUNT(*) FROM backup_jobs GROUP BY status")
print("New status breakdown:", c.fetchall())
"""
out, err, code = run_remote("python3", script_input=script)
print("=== REMOTE FIX OUTPUT ===")
print(out)
if err:
    print("Stderr:", err)

from cloud.remote_exec import run_remote

out, err, code = run_remote("df -h /")
print("=== DISK SPACE ===")
print(out)

out2, err2, code2 = run_remote("python3 -c \"import sqlite3; conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db'); c = conn.cursor(); c.execute('SELECT COUNT(*), status FROM backup_jobs GROUP BY status'); print(c.fetchall())\"")
print("=== JOB STATUS ===")
print(out2)

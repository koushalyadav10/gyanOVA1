from cloud.remote_exec import run_remote

script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
c.execute('''
SELECT 
    status,
    COUNT(*),
    ROUND(SUM(file_size)/(1024*1024), 2) as total_mb
FROM backup_jobs
GROUP BY status
''')
for r in c.fetchall():
    print(r)
"""
stdout, stderr, code = run_remote("python3", script_input=script)
print("Backup Progress Status:\n", stdout)

from cloud.remote_exec import run_remote

script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
c.execute('''
SELECT 
    CASE WHEN v.mime_type = 'application/pdf' THEN 'PDF' ELSE 'VIDEO' END as kind,
    b.status,
    COUNT(*),
    ROUND(SUM(b.file_size)/(1024*1024), 2) as total_mb
FROM backup_jobs b
LEFT JOIN videos v ON b.channel_id = v.channel_id AND b.message_id = v.message_id
GROUP BY kind, b.status
''')
for r in c.fetchall():
    print(r)
"""
stdout, stderr, code = run_remote("python3", script_input=script)
print("Backup Jobs Summary:\n", stdout)
if stderr:
    print("Stderr:\n", stderr)

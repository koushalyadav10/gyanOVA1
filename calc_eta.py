from cloud.remote_exec import run_remote

script = """
import sqlite3
from datetime import datetime

conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

# 1. Total remaining video size and count
c.execute('''
SELECT 
    COUNT(*), 
    ROUND(SUM(b.file_size)/(1024*1024*1024), 2) as total_gb,
    ROUND(AVG(b.file_size)/(1024*1024), 2) as avg_mb
FROM backup_jobs b
JOIN videos v ON b.channel_id = v.channel_id AND b.message_id = v.message_id
WHERE b.status IN ('pending', 'failed', 'retry') AND v.mime_type = 'video/mp4'
''')
rem_vids = c.fetchone()
print(f"Remaining Videos: {rem_vids[0]} videos, {rem_vids[1]} GB (Avg size: {rem_vids[2]} MB/video)")

# 2. Total remaining PDF size and count
c.execute('''
SELECT 
    COUNT(*), 
    ROUND(SUM(b.file_size)/(1024*1024), 2) as total_mb
FROM backup_jobs b
JOIN videos v ON b.channel_id = v.channel_id AND b.message_id = v.message_id
WHERE b.status IN ('pending', 'failed', 'retry') AND v.mime_type = 'application/pdf'
''')
rem_pdfs = c.fetchone()
print(f"Remaining PDFs: {rem_pdfs[0]} PDFs, {rem_pdfs[1]} MB")

# 3. Overall completed counts
c.execute('''
SELECT 
    CASE WHEN v.mime_type = 'application/pdf' THEN 'PDF' ELSE 'VIDEO' END as kind,
    COUNT(*),
    ROUND(SUM(b.file_size)/(1024*1024*1024), 2) as gb
FROM backup_jobs b
JOIN videos v ON b.channel_id = v.channel_id AND b.message_id = v.message_id
WHERE b.status = 'completed'
GROUP BY kind
''')
for r in c.fetchall():
    print(f"Completed {r[0]}: {r[1]} files, {r[2]} GB")

# 4. Recent completed jobs with duration
c.execute('''
SELECT b.message_id, v.resolved_filename, v.mime_type, ROUND(b.file_size/(1024*1024), 2) as mb,
       b.started_at, b.completed_at
FROM backup_jobs b
JOIN videos v ON b.channel_id = v.channel_id AND b.message_id = v.message_id
WHERE b.status = 'completed' AND b.started_at IS NOT NULL AND b.completed_at IS NOT NULL
ORDER BY b.completed_at DESC
LIMIT 12
''')
print("\\nRecent Completed Jobs:")
for j in c.fetchall():
    print(j)
"""

stdout, stderr, code = run_remote("python3", script_input=script)
print(stdout)
if stderr:
    print("Stderr:", stderr)

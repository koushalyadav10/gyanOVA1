from cloud.remote_exec import run_remote

script = """
import sqlite3

conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

c.execute('''
SELECT 
    v.message_id,
    v.channel_id,
    COALESCE(ch.title, 'Course Channel') as channel_title,
    v.message_date,
    v.subject,
    v.chapter,
    v.resolved_filename,
    CASE WHEN v.mime_type = 'application/pdf' THEN 'pdf' ELSE 'video' END as type,
    ROUND(v.file_size / (1024.0 * 1024.0), 2) as file_size_mb,
    v.duration_seconds,
    COALESCE(b.status, 'pending') as s3_status,
    COALESCE(b.s3_key, '') as s3_key,
    COALESCE(b.completed_at, '') as synced_at
FROM videos v
LEFT JOIN channels ch ON v.channel_id = ch.channel_id
LEFT JOIN backup_jobs b ON v.channel_id = b.channel_id AND v.message_id = b.message_id
ORDER BY v.message_date DESC
LIMIT 10
''')
rows = c.fetchall()
print(f'Sample top 10 rows from courses.db:')
for r in rows:
    print(r)
"""

out, err, code = run_remote("python3", script_input=script)
print(out)
if err:
    print("Stderr:", err)

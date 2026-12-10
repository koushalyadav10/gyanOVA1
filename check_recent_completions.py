from cloud.remote_exec import run_remote

script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

print('=== RECENTLY COMPLETED VIDEOS ===')
c.execute('''
    SELECT b.message_id, v.subject, v.chapter, v.resolved_filename, ROUND(b.file_size/(1024*1024), 1) as mb, b.completed_at
    FROM backup_jobs b
    JOIN videos v ON b.channel_id = v.channel_id AND b.message_id = v.message_id
    WHERE b.status = 'completed' AND v.mime_type != 'application/pdf'
    ORDER BY b.completed_at DESC
    LIMIT 10
''')
for r in c.fetchall():
    print(r)

print('\\n=== FAILED JOBS CHECK ===')
c.execute('SELECT COUNT(*) FROM backup_jobs WHERE status = \"failed\"')
print('Failed count:', c.fetchone()[0])

print('\\n=== CURRENT BREAKDOWN ===')
c.execute('''
    SELECT 
        CASE WHEN v.mime_type = 'application/pdf' THEN 'PDF' ELSE 'VIDEO' END as kind,
        b.status,
        COUNT(*),
        ROUND(SUM(b.file_size)/(1024*1024*1024), 2) as total_gb
    FROM backup_jobs b
    LEFT JOIN videos v ON b.channel_id = v.channel_id AND b.message_id = v.message_id
    GROUP BY kind, b.status
''')
for r in c.fetchall():
    print(r)
"""
out, err, code = run_remote("python3", script_input=script)
print(out)
if err:
    print("Stderr:", err)

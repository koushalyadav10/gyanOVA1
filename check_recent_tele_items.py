from cloud.remote_exec import run_remote

script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

print('=== DATES DISTRIBUTION IN VIDEOS TABLE ===')
c.execute('''
    SELECT substr(message_date, 1, 10) as dt, 
           COUNT(*) as total,
           SUM(CASE WHEN mime_type = 'application/pdf' THEN 1 ELSE 0 END) as pdfs,
           SUM(CASE WHEN mime_type != 'application/pdf' THEN 1 ELSE 0 END) as videos
    FROM videos
    GROUP BY dt
    ORDER BY dt DESC
''')
for r in c.fetchall():
    print(r)

print('\\n=== ITEMS FROM 2026-11-23 AND 2026-11-24 ===')
c.execute('''
    SELECT v.message_id, v.message_date, v.subject, v.chapter, v.resolved_filename, 
           CASE WHEN v.mime_type = 'application/pdf' THEN 'PDF' ELSE 'VIDEO' END as type,
           ROUND(v.file_size/(1024*1024), 2) as mb,
           COALESCE(b.status, 'NOT_IN_QUEUE') as backup_status
    FROM videos v
    LEFT JOIN backup_jobs b ON v.channel_id = b.channel_id AND v.message_id = b.message_id
    WHERE v.message_date >= '2026-11-23'
    ORDER BY v.message_date DESC, v.message_id DESC
''')
recent_items = c.fetchall()
print(f'Total items with message_date >= 2026-11-23: {len(recent_items)}')
for item in recent_items:
    print(item)

print('\\n=== ITEMS DETECTED/ADDED YESTERDAY/TODAY (BY ID RANGE OR RECENT) ===')
c.execute('SELECT MAX(message_id), MIN(message_id) FROM videos')
print('Message ID Range in DB:', c.fetchone())

# Also check newest 25 message_ids in videos table
c.execute('''
    SELECT v.message_id, v.message_date, v.subject, v.chapter, v.resolved_filename,
           CASE WHEN v.mime_type = 'application/pdf' THEN 'PDF' ELSE 'VIDEO' END as type,
           COALESCE(b.status, 'NO_JOB') as backup_status
    FROM videos v
    LEFT JOIN backup_jobs b ON v.channel_id = b.channel_id AND v.message_id = b.message_id
    ORDER BY v.message_id DESC
    LIMIT 25
''')
for r in c.fetchall():
    print(r)
"""
out, err, code = run_remote("python3", script_input=script)
print(out)
if err:
    print("Stderr:", err)

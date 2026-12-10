from cloud.remote_exec import run_remote

script = """
import sqlite3

conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

c.execute('''
SELECT v.channel_id, ch.title as channel_title, v.message_id, v.message_date, v.subject, v.chapter, v.resolved_filename,
       CASE WHEN v.mime_type = 'application/pdf' THEN 'PDF' ELSE 'VIDEO' END as type,
       ROUND(v.file_size / (1024*1024.0), 2) as size_mb,
       COALESCE(b.status, 'pending') as backup_status,
       COALESCE(b.s3_key, '') as s3_key
FROM videos v
LEFT JOIN channels ch ON v.channel_id = ch.channel_id
LEFT JOIN backup_jobs b ON v.channel_id = b.channel_id AND v.message_id = b.message_id
WHERE v.message_date >= '2026-11-23'
ORDER BY v.channel_id, v.message_date DESC
''')
rows = c.fetchall()
print(f'Total items from 23 Nov & 24 Nov: {len(rows)}')
for r in rows:
    print(f'Channel: {r[1]} | Msg: {r[2]} | Date: {r[3][:16]} | [{r[7]}] {r[4]} > {r[5]} | {r[6]} ({r[8]} MB) -> Backup: {r[9]}')

c.execute('''
SELECT status, COUNT(*), ROUND(SUM(file_size)/(1024*1024*1024.0), 2) as gb
FROM backup_jobs
GROUP BY status
''')
print('\\n=== BACKUP JOBS SUMMARY ===')
for r in c.fetchall():
    print(f'Status: {r[0]:12} | Count: {r[1]:4} | Size: {r[2]} GB')
"""

out, err, code = run_remote("python3", script_input=script)
print(out)
if err:
    print("Stderr:", err)

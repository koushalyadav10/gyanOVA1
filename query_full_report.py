from cloud.remote_exec import run_remote

script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

print('=== BACKUP STATUS SUMMARY ===')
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

print('=== TOTAL OVERALL STATS ===')
c.execute('SELECT COUNT(*) FROM videos')
total_videos_table = c.fetchone()[0]

c.execute('SELECT COUNT(*) FROM backup_jobs WHERE status = "completed"')
completed_jobs = c.fetchone()[0]

c.execute('SELECT ROUND(SUM(file_size)/(1024*1024*1024), 2) FROM backup_jobs WHERE status = "completed"')
completed_gb = c.fetchone()[0]

print(f'Total Items in Database: {total_videos_table}')
print(f'Total Completed in Amazon S3: {completed_jobs} files ({completed_gb} GB)')

print('=== CHAPTER COMPLETIONS ===')
c.execute('''
SELECT subject, chapter, COUNT(*) as total_items,
       SUM(CASE WHEN b.status = 'completed' THEN 1 ELSE 0 END) as completed_items
FROM videos v
LEFT JOIN backup_jobs b ON v.channel_id = b.channel_id AND v.message_id = b.message_id
GROUP BY subject, chapter
ORDER BY subject, chapter
''')
for r in c.fetchall():
    pct = round((r[3]/r[2])*100, 1) if r[2] > 0 else 0
    print(f'{r[0]} | {r[1]} : {r[3]}/{r[2]} ({pct}%)')
"""

stdout, stderr, code = run_remote("python3", script_input=script)
print(stdout)
if stderr:
    print("Stderr:", stderr)

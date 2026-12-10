from cloud.remote_exec import run_remote

script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
print('=== LAST 8 COMPLETED PRAHAAR VIDEOS ===')
for r in c.execute('''
    SELECT j.id, v.resolved_filename, j.file_size, j.updated_at
    FROM backup_jobs j
    JOIN videos v ON j.channel_id=v.channel_id AND j.message_id=v.message_id
    WHERE j.channel_id=-1004454195218 AND j.status='completed' AND v.mime_type != 'application/pdf'
    ORDER BY j.updated_at DESC LIMIT 8
''').fetchall():
    print(r[0], r[1], round((r[2] or 0)/(1024*1024), 1), 'MB | updated:', r[3])

print('\\n=== NEXT 10 PENDING PRAHAAR VIDEOS ===')
for r in c.execute('''
    SELECT j.id, v.subject, v.chapter, v.resolved_filename, j.file_size
    FROM backup_jobs j
    JOIN videos v ON j.channel_id=v.channel_id AND j.message_id=v.message_id
    WHERE j.channel_id=-1004454195218 AND j.status IN ('pending', 'downloading')
    ORDER BY
        CASE WHEN j.status='downloading' THEN 0 ELSE 1 END,
        CASE WHEN v.last_watched_at IS NOT NULL THEN 0 ELSE 1 END,
        v.subject ASC, v.chapter ASC, v.sequence_index ASC, j.file_size ASC
    LIMIT 10
''').fetchall():
    print(r[0], '|', r[1], '|', r[2], '|', r[3], '|', round((r[4] or 0)/(1024*1024), 1), 'MB')
"""

out, err, code = run_remote("python3", script_input=script)
print(out)
if err: print("ERR:", err)

from cloud.remote_exec import run_remote

script = """
import sqlite3
from datetime import datetime

conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

c.execute('''
SELECT b.message_id, v.resolved_filename, ROUND(b.file_size/(1024*1024), 2) as mb,
       b.started_at, b.completed_at
FROM backup_jobs b
JOIN videos v ON b.channel_id = v.channel_id AND b.message_id = v.message_id
WHERE b.status = 'completed' AND v.mime_type = 'video/mp4'
ORDER BY b.completed_at DESC
''')
vids = c.fetchall()
print(f"Total Completed Videos: {len(vids)}")
for v in vids:
    if v[3] and v[4]:
        t1 = datetime.fromisoformat(v[3])
        t2 = datetime.fromisoformat(v[4])
        dur = (t2 - t1).total_seconds()
        mb = v[2]
        rate = round(mb / dur, 2) if dur > 0 else 0
        print(f"Msg {v[0]}: {v[1][:30]} | {mb} MB in {dur:.0f}s ({rate} MB/s) | {v[4]}")
    else:
        print(f"Msg {v[0]}: {v[1][:30]} | {v[2]} MB | {v[4]}")
"""

stdout, stderr, code = run_remote("python3", script_input=script)
print(stdout)

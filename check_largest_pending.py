from cloud.remote_exec import run_remote
script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
for r in conn.execute("SELECT v.resolved_filename, ROUND(b.file_size/(1024.0*1024),1) FROM backup_jobs b JOIN videos v ON b.channel_id=v.channel_id AND b.message_id=v.message_id WHERE b.channel_id=-1004454195218 AND b.status != 'completed' ORDER BY b.file_size DESC LIMIT 5").fetchall():
    print(r)
"""
out, err, code = run_remote("python3", script_input=script)
print(out)

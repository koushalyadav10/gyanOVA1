from cloud.remote_exec import run_remote
script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
for r in conn.execute("SELECT j.id, v.message_id, v.subject, v.chapter, v.resolved_filename, ROUND(j.file_size/(1024.0*1024),1), ROUND(j.bytes_processed/(1024.0*1024),1), j.status FROM backup_jobs j JOIN videos v ON b_cid=v.channel_id WHERE 0").fetchall():
    pass
for r in conn.execute("SELECT j.id, v.message_id, v.subject, v.chapter, v.resolved_filename, ROUND(j.file_size/(1024.0*1024),1), ROUND(j.bytes_processed/(1024.0*1024),1), j.status FROM backup_jobs j JOIN videos v ON j.channel_id=v.channel_id AND j.message_id=v.message_id WHERE j.status='downloading'").fetchall():
    print(r)
"""
out, err, code = run_remote("python3", script_input=script)
print(out)

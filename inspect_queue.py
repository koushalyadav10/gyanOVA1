from cloud.remote_exec import run_remote

cmd = """python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
c.execute('''
    SELECT j.id, j.message_id, v.subject, v.chapter, v.sequence_index, j.file_size, j.status, v.resolved_filename
    FROM backup_jobs j
    LEFT JOIN videos v ON j.channel_id = v.channel_id AND j.message_id = v.message_id
    WHERE j.status IN ('pending', 'downloading', 'uploading')
    ORDER BY j.attempt_count ASC, v.subject ASC, v.chapter ASC, v.sequence_index ASC, j.file_size ASC
    LIMIT 15
''')
for r in c.fetchall():
    print(r)
" """

out, err, code = run_remote(cmd)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)

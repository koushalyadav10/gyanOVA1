from cloud.remote_exec import run_remote

cmd = """python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
c.execute('SELECT message_id, original_filename, resolved_filename, mime_type, file_size FROM videos WHERE message_id IN (541, 542, 548, 549, 1250, 1251)')
for r in c.fetchall():
    print(r)
" """

out, err, code = run_remote(cmd)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)

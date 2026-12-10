from cloud.remote_exec import run_remote

cmd = """python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
c.execute('SELECT COUNT(*), COUNT(last_watched_at) FROM videos WHERE last_watched_at IS NOT NULL')
print('Watched count:', c.fetchone())
c.execute('SELECT message_id, resolved_filename, last_watched_at, watch_count, watch_progress_secs FROM videos WHERE last_watched_at IS NOT NULL ORDER BY last_watched_at DESC LIMIT 10')
for row in c.fetchall():
    print(row)
" """

out, err, code = run_remote(cmd)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)

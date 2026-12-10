from cloud.remote_exec import run_remote

script = """python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
tables = [t[0] for t in c.execute('SELECT name FROM sqlite_master WHERE type=\\'table\\'').fetchall()]
print('Tables:', tables)
cols = [col[1] for col in c.execute('PRAGMA table_info(videos)').fetchall()]
print('Videos cols:', cols)

dates = c.execute('SELECT DISTINCT DATE(last_watched_at) FROM videos WHERE last_watched_at IS NOT NULL').fetchall()
print('Distinct watch dates in videos:', dates)
"
"""

out, err, code = run_remote('bash', script_input=script)
print(out)
if err: print('ERR:', err)

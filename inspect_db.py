from cloud.remote_exec import run_remote

script = """python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
cur = conn.cursor()
cur.execute(\\"SELECT name FROM sqlite_master WHERE type='table'\\")
tables = [t[0] for t in cur.fetchall()]
print('Tables in courses.db:', tables)

for t in tables:
    cur.execute(f'PRAGMA table_info({t})')
    cols = [c[1] for c in cur.fetchall()]
    print(f'Table {t} columns:', cols)
"
"""

out, err, code = run_remote("bash", script_input=script)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)

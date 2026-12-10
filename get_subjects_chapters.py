from cloud.remote_exec import run_remote

cmd = """python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
c.execute('SELECT subject, chapter, COUNT(*) FROM videos GROUP BY subject, chapter ORDER BY subject, chapter')
for row in c.fetchall():
    print(f'{row[0]} | {row[1]} | {row[2]} items')
"
"""
stdout, stderr, code = run_remote(cmd)
print("Remote Subjects & Chapters:\n", stdout)

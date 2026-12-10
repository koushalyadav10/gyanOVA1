from cloud.remote_exec import run_remote

script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
c.execute("SELECT chapter, message_id, sequence_index, resolved_filename, mime_type FROM videos WHERE chapter IN ('Calculation Videos', 'Quadratic Equation', 'Profit And Loss', 'Digital Sum') AND mime_type = 'video/mp4' GROUP BY chapter")
for r in c.fetchall():
    print(r)
"""
stdout, stderr, code = run_remote("python3", script_input=script)
print(stdout)

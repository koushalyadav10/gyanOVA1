from cloud.remote_exec import run_remote

script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
c.execute("SELECT message_id, sequence_index, resolved_filename, mime_type FROM videos WHERE chapter LIKE '%Algebra%' ORDER BY sequence_index LIMIT 10")
for r in c.fetchall():
    print(r)
"""
stdout, stderr, code = run_remote("python3", script_input=script)
print("Remote Algebra videos:\n", stdout)
if stderr:
    print("Stderr:\n", stderr)

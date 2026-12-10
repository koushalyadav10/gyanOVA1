from cloud.remote_exec import run_remote
script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
print("vault_cloned_items:", conn.execute("SELECT dest_channel_id, COUNT(*) FROM vault_cloned_items GROUP BY dest_channel_id").fetchall())
print("user_goals:", conn.execute("SELECT key, value FROM user_goals").fetchall())
"""
out, err, code = run_remote("python3", script_input=script)
print(out)

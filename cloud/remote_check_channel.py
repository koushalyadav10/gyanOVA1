import sys
from pathlib import Path
ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

from cloud.remote_exec import run_remote

script = """
python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
cursor = conn.cursor()
cursor.execute('SELECT DISTINCT channel_id, COUNT(*) FROM videos GROUP BY channel_id')
print('Channels in videos table:', cursor.fetchall())

cursor.execute('SELECT channel_id, message_id, resolved_filename FROM videos WHERE message_id = 2675')
print('Row for 2675:', cursor.fetchall())
"
"""

stdout, stderr, code = run_remote("bash", script_input=script)
print("STDOUT:\n", stdout)
if stderr:
    print("STDERR:\n", stderr)

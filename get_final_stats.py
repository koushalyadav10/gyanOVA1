from cloud.remote_exec import run_remote

script = """python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
cur = conn.cursor()
cur.execute('SELECT status, count(*) FROM backup_jobs GROUP BY status')
print('Backup jobs:', dict(cur.fetchall()))
cur.execute('SELECT count(*) FROM backup_jobs WHERE status = \"failed\"')
print('Failed jobs:', cur.fetchone()[0])
cur.execute('SELECT job_type, count(*) FROM backup_jobs WHERE status = \"completed\" GROUP BY job_type')
print('Completed by type:', dict(cur.fetchall()))
"
"""

out, err, code = run_remote("bash", script_input=script)
print("STDOUT:\n", out)

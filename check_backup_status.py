from cloud.remote_exec import run_remote

cmd = """python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()
c.execute('SELECT status, count(*) FROM backup_jobs GROUP BY status')
print('Backup Jobs Status:', c.fetchall())

c.execute('SELECT count(*) FROM chapter_backups WHERE completion_status = \\'COMPLETED\\'')
print('Completed Chapters in S3 Vault:', c.fetchone()[0])
" """

out, err, code = run_remote(cmd)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)

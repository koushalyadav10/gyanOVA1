from cloud.remote_exec import run_remote

script = """
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

# Prahaar 4.0 channel_id = -1004454195218
# Videos specifically (excluding PDFs)
total_vids = c.execute(\"\"\"
    SELECT COUNT(*) FROM videos 
    WHERE channel_id = -1004454195218 
      AND (mime_type != 'application/pdf' AND resolved_filename NOT LIKE '%.pdf')
\"\"\").fetchone()[0]

vids_completed = c.execute(\"\"\"
    SELECT COUNT(*) FROM backup_jobs j
    JOIN videos v ON j.channel_id = v.channel_id AND j.message_id = v.message_id
    WHERE j.channel_id = -1004454195218 
      AND j.status = 'completed'
      AND (v.mime_type != 'application/pdf' AND v.resolved_filename NOT LIKE '%.pdf')
\"\"\").fetchone()[0]

vids_pending = c.execute(\"\"\"
    SELECT COUNT(*) FROM backup_jobs j
    JOIN videos v ON j.channel_id = v.channel_id AND j.message_id = v.message_id
    WHERE j.channel_id = -1004454195218 
      AND j.status IN ('pending', 'downloading')
      AND (v.mime_type != 'application/pdf' AND v.resolved_filename NOT LIKE '%.pdf')
\"\"\").fetchone()[0]

# All Prahaar 4.0 files (Videos + PDFs)
total_all = c.execute('SELECT COUNT(*) FROM videos WHERE channel_id = -1004454195218').fetchone()[0]
all_completed = c.execute(\"SELECT COUNT(*) FROM backup_jobs WHERE channel_id = -1004454195218 AND status = 'completed'\").fetchone()[0]
all_pending = c.execute(\"SELECT COUNT(*) FROM backup_jobs WHERE channel_id = -1004454195218 AND status IN ('pending', 'downloading')\").fetchone()[0]
all_failed = c.execute(\"SELECT COUNT(*) FROM backup_jobs WHERE channel_id = -1004454195218 AND status = 'failed'\").fetchone()[0]

# Active job right now
active = c.execute(\"\"\"
    SELECT j.id, v.resolved_filename, j.bytes_processed, j.file_size, j.status 
    FROM backup_jobs j 
    JOIN videos v ON j.channel_id = v.channel_id AND j.message_id = v.message_id
    WHERE j.status = 'downloading'
\"\"\").fetchall()

print(f'PRAHAAR_VIDEOS_TOTAL={total_vids}')
print(f'PRAHAAR_VIDEOS_COMPLETED={vids_completed}')
print(f'PRAHAAR_VIDEOS_PENDING={vids_pending}')
print(f'PRAHAAR_ALL_TOTAL={total_all}')
print(f'PRAHAAR_ALL_COMPLETED={all_completed}')
print(f'PRAHAAR_ALL_PENDING={all_pending}')
print(f'PRAHAAR_ALL_FAILED={all_failed}')
print(f'ACTIVE_JOB={active}')
"""

out, err, code = run_remote('python3', script_input=script)
print(out)
if err: print('ERR:', err)

from cloud.remote_exec import run_remote

script = """
import sqlite3

conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

# 1. Pause Vidyagram backup jobs
c.execute("UPDATE backup_jobs SET status = 'paused' WHERE channel_id = -1004392328261 AND status IN ('pending', 'downloading')")
conn.commit()
print('Paused Vidyagram jobs.')

# 2. Query Detailed Stats
print('=== BACKUP JOBS DETAILED SUMMARY ===')
for row in c.execute("SELECT channel_id, status, count(*) FROM backup_jobs GROUP BY channel_id, status ORDER BY channel_id DESC, status ASC").fetchall():
    print(row)

print('\\n=== PRAHAAR 4.0 BREAKDOWN ===')
p_total = c.execute('SELECT COUNT(*) FROM videos WHERE channel_id = -1004454195218').fetchone()[0]
p_vids = c.execute("SELECT COUNT(*) FROM videos WHERE channel_id = -1004454195218 AND (mime_type != 'application/pdf' AND resolved_filename NOT LIKE '%.pdf')").fetchone()[0]
p_pdfs = c.execute("SELECT COUNT(*) FROM videos WHERE channel_id = -1004454195218 AND (mime_type = 'application/pdf' OR resolved_filename LIKE '%.pdf')").fetchone()[0]
p_s3_done = c.execute("SELECT COUNT(*) FROM backup_jobs WHERE channel_id = -1004454195218 AND status = 'completed'").fetchone()[0]
p_s3_pending = c.execute("SELECT COUNT(*) FROM backup_jobs WHERE channel_id = -1004454195218 AND status IN ('pending', 'downloading')").fetchone()[0]
p_s3_failed = c.execute("SELECT COUNT(*) FROM backup_jobs WHERE channel_id = -1004454195218 AND status = 'failed'").fetchone()[0]
print(f'Prahaar 4.0: Total={p_total} (Videos={p_vids}, PDFs={p_pdfs}) | S3 Completed={p_s3_done}, Pending={p_s3_pending}, Failed={p_s3_failed}')

print('\\n=== VIDYAGRAM BREAKDOWN ===')
v_total = c.execute('SELECT COUNT(*) FROM videos WHERE channel_id = -1004392328261').fetchone()[0]
v_vids = c.execute("SELECT COUNT(*) FROM videos WHERE channel_id = -1004392328261 AND (mime_type != 'application/pdf' AND resolved_filename NOT LIKE '%.pdf')").fetchone()[0]
v_pdfs = c.execute("SELECT COUNT(*) FROM videos WHERE channel_id = -1004392328261 AND (mime_type = 'application/pdf' OR resolved_filename LIKE '%.pdf')").fetchone()[0]
v_s3_done = c.execute("SELECT COUNT(*) FROM backup_jobs WHERE channel_id = -1004392328261 AND status = 'completed'").fetchone()[0]
v_s3_paused = c.execute("SELECT COUNT(*) FROM backup_jobs WHERE channel_id = -1004392328261 AND status = 'paused'").fetchone()[0]
v_s3_failed = c.execute("SELECT COUNT(*) FROM backup_jobs WHERE channel_id = -1004392328261 AND status = 'failed'").fetchone()[0]
print(f'Vidyagram: Total={v_total} (Videos={v_vids}, PDFs={v_pdfs}) | S3 Completed={v_s3_done}, Paused={v_s3_paused}, Failed={v_s3_failed}')
"""

out, err, code = run_remote('python3', script_input=script)
print(out)
if err: print('ERR:', err)

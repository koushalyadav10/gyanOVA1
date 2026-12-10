from cloud.remote_exec import run_remote

cmd = """python3 -c "
import sqlite3
conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

c.execute(\\"SELECT count(*) FROM backup_jobs WHERE status = 'completed'\\")
total_completed = c.fetchone()[0]

c.execute(\\"\\"\\"
    SELECT count(*) FROM backup_jobs j 
    JOIN videos v ON j.channel_id = v.channel_id AND j.message_id = v.message_id 
    WHERE j.status = 'completed' AND v.mime_type = 'video/mp4'
\\"\\"\\")
videos_completed = c.fetchone()[0]

c.execute(\\"\\"\\"
    SELECT count(*) FROM backup_jobs j 
    JOIN videos v ON j.channel_id = v.channel_id AND j.message_id = v.message_id 
    WHERE j.status = 'completed' AND v.mime_type != 'video/mp4'
\\"\\"\\")
pdfs_completed = c.fetchone()[0]

c.execute(\\"SELECT SUM(file_size) FROM backup_jobs WHERE status = 'completed'\\")
total_bytes = c.fetchone()[0] or 0

c.execute(\\"SELECT count(*) FROM backup_jobs\\")
total_jobs = c.fetchone()[0]

c.execute(\\"\\"\\"
    SELECT j.id, j.message_id, j.status, j.file_size, j.bytes_processed, v.resolved_filename 
    FROM backup_jobs j
    LEFT JOIN videos v ON j.channel_id = v.channel_id AND j.message_id = v.message_id
    WHERE j.status IN ('downloading', 'uploading', 'starting')
\\"\\"\\")
active = c.fetchall()

print(f'Total Completed: {total_completed} / {total_jobs}')
print(f'Videos Completed: {videos_completed}')
print(f'PDFs Completed: {pdfs_completed}')
print(f'Total Size in S3: {total_bytes / (1024*1024*1024):.2f} GB')
print('Active Jobs:', active)
" """

out, err, code = run_remote(cmd)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)

from cloud.remote_exec import run_remote

script = """
import sqlite3, datetime

conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
c = conn.cursor()

# 12:00 AM IST on 2026-11-25 = 2026-11-24T18:30:00 UTC
cutoff_utc = '2026-11-24T18:30:00'

print('=== COMPLETED AFTER 12:00 AM IST (25 NOV 2026) ===')
rows = c.execute('''
    SELECT j.id, j.channel_id, v.subject, v.chapter, v.resolved_filename, v.mime_type, j.file_size, COALESCE(j.completed_at, j.updated_at) as done_at
    FROM backup_jobs j
    JOIN videos v ON j.channel_id = v.channel_id AND j.message_id = v.message_id
    WHERE j.status = 'completed'
      AND COALESCE(j.completed_at, j.updated_at) >= ?
    ORDER BY done_at DESC
''', (cutoff_utc,)).fetchall()

ist_tz = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
for r in rows:
    s = r[7]
    try:
        dt = datetime.datetime.fromisoformat(s.replace('Z', '+00:00'))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=datetime.timezone.utc)
        ist_str = dt.astimezone(ist_tz).strftime('%d %b %I:%M:%S %p IST')
    except Exception:
        ist_str = s
    ftype = 'PDF' if (r[5] == 'application/pdf' or (r[4] or '').lower().endswith('.pdf')) else 'VIDEO'
    print(f"{r[0]} | {ftype} | {r[2]} | {r[4]} | {round((r[6] or 0)/(1024*1024), 2)} MB | {ist_str}")

print(f'TOTAL_COMPLETED_AFTER_MIDNIGHT={len(rows)}')

print('\\n=== CURRENTLY ACTIVE / DOWNLOADING ===')
for r in c.execute('''
    SELECT j.id, v.subject, v.chapter, v.resolved_filename, j.bytes_processed, j.file_size, j.updated_at
    FROM backup_jobs j
    JOIN videos v ON j.channel_id = v.channel_id AND j.message_id = v.message_id
    WHERE j.status = 'downloading'
''').fetchall():
    pct = round(((r[4] or 0) / (r[5] or 1)) * 100, 1)
    print(f"{r[0]} | {r[1]} - {r[2]} | {r[3]} | {round((r[4] or 0)/(1024*1024),1)} / {round((r[5] or 0)/(1024*1024),1)} MB ({pct}%)")

print('\\n=== PRAHAAR 4.0 OVERALL ===')
tot_done = c.execute("SELECT COUNT(*) FROM backup_jobs WHERE channel_id=-1004454195218 AND status='completed'").fetchone()[0]
tot_pend = c.execute("SELECT COUNT(*) FROM backup_jobs WHERE channel_id=-1004454195218 AND status IN ('pending','downloading')").fetchone()[0]
print(f"Prahaar Completed={tot_done}, Pending={tot_pend}")
"""

out, err, code = run_remote("python3", script_input=script)
print(out)
if err: print("ERR:", err)

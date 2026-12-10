from cloud.remote_exec import run_remote

script = """
import sqlite3, subprocess
print("=== LIVE MIRROR LOGS ===")
logs = subprocess.check_output("journalctl -u prahaar-lms -n 50 --no-pager | grep -E 'vault_cloner|Auto-Mirror|S3|backup_worker' | tail -n 25", shell=True, text=True)
print(logs)

conn = sqlite3.connect('/opt/prahaar_lms/data/courses.db')
cnt = conn.execute('SELECT COUNT(*) FROM vault_cloned_items WHERE dest_channel_id=-1004307229976').fetchone()[0]
print('CLONED_COUNT:', cnt)
for r in conn.execute('SELECT file_name, media_type, cloned_at FROM vault_cloned_items WHERE dest_channel_id=-1004307229976 ORDER BY id DESC LIMIT 6').fetchall():
    print('RECENT_CLONED:', r)
"""

out, err, code = run_remote("python3", script_input=script)
print(out)
if err: print("ERR:", err)

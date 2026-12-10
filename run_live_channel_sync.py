from cloud.remote_exec import run_remote

script = """
import sys
sys.path.insert(0, '/opt/prahaar_lms')

from database.db_manager import DatabaseManager
from core.telegram_client import telegram_auth, _async_bridge
from core.channel_scanner import ChannelScanner
from database.models import ChannelInfo

CHANNEL_ID = -1004454195218

db = DatabaseManager('/opt/prahaar_lms/data/courses.db')

async def do_sync():
    client = telegram_auth.ensure_connected()
    if not client.is_connected():
        print("Telegram not connected!")
        return

    scanner = ChannelScanner(client, db)
    entity = await client.get_entity(CHANNEL_ID)
    title = getattr(entity, 'title', str(entity))
    print(f"Scanning channel: {title} (ID: {CHANNEL_ID})...")

    ch_info = ChannelInfo(
        id=CHANNEL_ID,
        title=title,
        username=getattr(entity, 'username', None),
        is_megagroup=getattr(entity, 'megagroup', False)
    )

    def progress(current, total, filename):
        if current % 10 == 0 or current == total:
            print(f"Scan progress: {current}/{total} - {filename}")

    # Run incremental scan
    res = await scanner.scan_channel_async(entity, ch_info, progress_callback=progress, incremental=True)
    print(f"\\nScan finished! Result: {res.scanned_count} new media items saved to database.")

    # Populate backup jobs for new items
    added_jobs = db.populate_backup_jobs(CHANNEL_ID)
    print(f"Added {added_jobs} new jobs to backup queue.")

    # Now query the new items from 2026-11-23 and 2026-11-24
    conn = db._get_connection()
    c = conn.cursor()
    c.execute('''
        SELECT v.message_id, v.message_date, v.subject, v.chapter, v.resolved_filename,
               CASE WHEN v.mime_type = 'application/pdf' THEN 'PDF' ELSE 'VIDEO' END as type,
               ROUND(v.file_size/(1024*1024), 2) as mb,
               COALESCE(b.status, 'pending') as backup_status
        FROM videos v
        LEFT JOIN backup_jobs b ON v.channel_id = b.channel_id AND v.message_id = b.message_id
        WHERE v.message_date >= '2026-11-23' OR v.message_id > 3073
        ORDER BY v.message_id DESC
    ''')
    rows = c.fetchall()
    print(f"\\nTotal items from yesterday/today in DB: {len(rows)}")
    for r in rows:
        print(f"  [{r[5]}] ID:{r[0]} | Date:{r[1][:16]} | {r[2]} > {r[3]} | '{r[4]}' ({r[6]} MB) -> Status: {r[7]}")

_async_bridge.run_coro(do_sync())
"""
out, err, code = run_remote("python3", script_input=script)
print("=== LIVE SYNC OUTPUT ===")
print(out)
if err:
    print("Stderr:", err)

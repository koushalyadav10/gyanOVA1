from cloud.remote_exec import run_remote

cmd = """python3 -c '
import asyncio, time
from telethon import TelegramClient
from pathlib import Path

cache_dir = Path("/opt/prahaar_lms/cache/pdfs")
cache_dir.mkdir(parents=True, exist_ok=True)
target = cache_dir / "-1004454195218_542.pdf"

c = TelegramClient("/opt/prahaar_lms/sessions/telegram_downloader_user", 37091455, "0516bf4306498af3f20fcd8663ce8ef7")
async def dl():
    t0 = time.time()
    await c.connect()
    m = await c.get_messages(-1004454195218, ids=542)
    print("Found message 542, expected size:", m.file.size)
    await c.download_media(m.media, file=str(target))
    t1 = time.time()
    print(f"Downloaded 542 in {t1-t0:.2f}s, actual size: {target.stat().st_size} bytes")
    data = target.read_bytes()
    print("Start:", data[:20])
    print("End:", data[-30:])
    await c.disconnect()
asyncio.run(dl())
' """

out, err, code = run_remote(cmd)
print("STDOUT:\n", out)
if err:
    print("STDERR:\n", err)

from cloud.remote_exec import run_remote

cmd = """python3 -c '
import asyncio
from telethon import TelegramClient

c = TelegramClient("/opt/prahaar_lms/sessions/telegram_downloader_user", 37091455, "0516bf4306498af3f20fcd8663ce8ef7")
async def t():
    await c.connect()
    m = await c.get_messages(-1004454195218, ids=542)
    print("TG Msg 542:", m.file.name, "Real Size:", m.file.size)
    await c.disconnect()
asyncio.run(t())
' """

out, err, code = run_remote(cmd)
print(out)
if err:
    print("ERR:", err)

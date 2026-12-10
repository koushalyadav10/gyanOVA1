from cloud.remote_exec import run_remote

script = """
import sys
sys.path.insert(0, '/opt/prahaar_lms')

from core.telegram_client import telegram_auth, _async_bridge

client = telegram_auth.ensure_connected()

async def check():
    prahaar_entity = await client.get_entity(-1004454195218)
    print(f"Checking newest 30 messages in {prahaar_entity.title} (-1004454195218)...")
    async for msg in client.iter_messages(prahaar_entity, limit=30):
        fn = getattr(msg.file, 'name', None) if msg.file else None
        txt = (msg.text or '')[:60].replace('\\n', ' ')
        print(f"id={msg.id} | date={msg.date} | media={bool(msg.media)} | file={fn} | txt={txt}")

_async_bridge.run_coro(check())
"""
out, err, code = run_remote("python3", script_input=script)
print("=== PRAHAAR 4.0 CHANNEL SCAN ===")
print(out)
if err:
    print("Stderr:", err)

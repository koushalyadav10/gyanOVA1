from cloud.remote_exec import run_remote

script = """
import sys
sys.path.insert(0, '/opt/prahaar_lms')

from core.telegram_client import telegram_auth, _async_bridge

client = telegram_auth.ensure_connected()

async def check():
    print("Telegram client is connected:", client.is_connected())
    dialogs = await client.get_dialogs(limit=25)
    print("Available Dialogs:")
    target_entity = None
    for d in dialogs:
        print(f" - {d.name} (id: {d.id})")
        if 'prahaar' in d.name.lower() or 'batch' in d.name.lower() or d.id == -1004454195218 or d.id == -1002264627448:
            target_entity = d.entity

    if target_entity:
        title = getattr(target_entity, 'title', str(target_entity))
        print(f"\\nChecking newest 30 messages in {title}...")
        newest = []
        async for msg in client.iter_messages(target_entity, limit=30):
            fn = getattr(msg.file, 'name', None) if msg.file else None
            txt = (msg.text or '')[:60].replace('\\n', ' ')
            newest.append((msg.id, str(msg.date), bool(msg.media), fn, txt))
        for m in newest:
            print(m)
    else:
        print("Target entity not found in recent dialogs.")

_async_bridge.run_coro(check())
"""
out, err, code = run_remote("python3", script_input=script)
print("=== TELEGRAM CHANNEL SCAN ===")
print(out)
if err:
    print("Stderr:", err)

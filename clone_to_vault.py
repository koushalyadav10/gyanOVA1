"""
Telegram Private Vault Auto-Cloner CLI.
Clones course videos, PDFs, and study materials into your private Telegram channel.
Works seamlessly on protected channels ('noforwards' enabled) with 0 MB disk wasted.
Tracks progress in SQLite and can be paused/resumed anytime.
"""

import sys
import time
import asyncio
from pathlib import Path

# Add project root to sys.path
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from telethon import TelegramClient
from config.settings import settings
from core.telegram_client import telegram_auth, _async_bridge
from core.vault_cloner import vault_cloner, SOURCE_CHANNEL_ID
from utils.logger import setup_logger

logger = setup_logger("vault_cloner_cli")


def ensure_authenticated() -> bool:
    """Verifies Telegram authentication or prompts the user interactively for OTP."""
    print("🔒 Checking Telegram account authorization...")
    is_auth, uinfo = telegram_auth.check_existing_session(settings.api_id, settings.api_hash)
    if is_auth and uinfo:
        print(f"✅ Authenticated as: {uinfo.get('name')} ({uinfo.get('phone_masked')})")
        return True

    print("\n" + "=" * 65)
    print("📲 TELEGRAM ONE-TIME LOGIN REQUIRED")
    print("=" * 65)
    print("Your Telegram account is not authorized or session expired.")
    phone = input("Enter your phone number (e.g. +919555235625): ").strip()
    if not phone:
        print("❌ Phone number cannot be empty.")
        return False

    print("Sending login OTP to your Telegram app...")
    req_res = telegram_auth.request_otp(settings.api_id, settings.api_hash, phone)
    if req_res.get("status") != "ok":
        print(f"❌ Failed to send OTP: {req_res.get('message')}")
        return False

    otp = input("Enter the 5-digit OTP sent to your Telegram app: ").strip()
    sub_res = telegram_auth.submit_otp(otp)
    if sub_res.get("status") == "2fa_required":
        pwd = input("Enter your Two-Step Verification (2FA) password: ").strip()
        sub_res = telegram_auth.submit_2fa(pwd)

    if sub_res.get("status") == "success":
        uinfo = sub_res.get("user", {})
        print(f"✅ Login Successful! Welcome {uinfo.get('name', 'User')}")
        return True
    else:
        print(f"❌ Login failed: {sub_res.get('message')}")
        return False


async def main():
    print("=" * 65)
    print("🚀 TELEGRAM PRIVATE VAULT AUTO-CLONER")
    print("=" * 65)

    # 1. Parse arguments
    target_link = "https://t.me/+ykQtAaUbaeI2MjU9"
    mode = "all"

    for arg in sys.argv[1:]:
        if arg.startswith("--mode="):
            mode = arg.split("=")[1].strip()
        elif arg in ("--pdfs", "-p"):
            mode = "pdfs"
        elif arg in ("--videos", "-v"):
            mode = "videos"
        elif not arg.startswith("-"):
            target_link = arg.strip()

    if not ensure_authenticated():
        return

    client = telegram_auth.client
    if not client.is_connected():
        await client.connect()

    def print_progress(state: dict):
        status = state.get("status", "")
        completed = state.get("completed", 0)
        total = state.get("total", 0)
        pct = state.get("percentage", 0.0)
        curr = state.get("current_file", "")
        ch = state.get("channel_title", "")
        if curr:
            short_curr = (curr[:45] + '..') if len(curr) > 47 else curr
            print(f"  [✓] [{pct}%] ({completed}/{total}) -> {short_curr}", flush=True)

    print(f"\n⚡ Mode: '{mode.upper()}' | Target Channel: '{target_link}'")
    print("Starting secure stream transfer (0 MB disk space used)...\n")

    success = await vault_cloner.run_clone_loop(
        client=client,
        dest_channel_input=target_link,
        mode=mode,
        progress_cb=print_progress
    )

    if success:
        ch_title = vault_cloner.state.get("channel_title", "Your Private Vault")
        done = vault_cloner.state.get("completed", 0)
        tot = vault_cloner.state.get("total", 0)
        print("\n" + "=" * 65)
        print(f"🎉 VAULT BACKUP COMPLETED: {done}/{tot} items saved in '{ch_title}'!")
        print("🔒 All materials are permanently stored in your private Telegram vault.")
        print("Even if the original channel is deleted, your course remains 100% accessible forever.")
        print("=" * 65)
    else:
        print(f"\n❌ Backup ended with issue: {vault_cloner.state.get('error')}")


if __name__ == "__main__":
    _async_bridge.run_coro(main(), timeout=None)

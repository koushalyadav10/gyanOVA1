"""
Telegram Client and Authentication Manager.
Provides secure session handling, OTP, and 2FA authentication using Telethon.
Manages a dedicated background asyncio event loop for thread-safe Telegram API communication.
"""

import asyncio
import re
import threading
from pathlib import Path
from typing import Optional, Dict, Any, List, Tuple

import telethon.client.telegrambaseclient
from telethon import TelegramClient
from telethon.client.telegrambaseclient import TelegramBaseClient
from telethon.tl.types import User, Channel, Chat
from telethon.sessions.sqlite import SQLiteSession
import sqlite3

# Standard MTProto port (443):
telethon.client.telegrambaseclient.DEFAULT_PORT = 443

# Fix for SQLite session database lock in multi-threaded environments:
_orig_sqlite_cursor = SQLiteSession._cursor
def _patched_sqlite_cursor(self):
    if self._conn is None:
        self._conn = sqlite3.connect(
            self.filename,
            timeout=60.0,
            check_same_thread=False
        )
        try:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA busy_timeout=60000;")
        except Exception:
            pass
    return self._conn.cursor()
SQLiteSession._cursor = _patched_sqlite_cursor
from telethon.errors import (
    SessionPasswordNeededError,
    PhoneCodeInvalidError,
    PhoneCodeExpiredError,
    PhoneNumberInvalidError,
    FloodWaitError,
    PasswordHashInvalidError,
    AuthKeyUnregisteredError
)

from config.settings import settings, SESSIONS_DIR
from utils.logger import setup_logger

logger = setup_logger("telegram_client")


class AsyncLoopThread:
    """Dedicated background thread hosting an asyncio event loop for Telethon."""

    def __init__(self):
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._ready_event = threading.Event()

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._ready_event.clear()
        self._thread = threading.Thread(target=self._run_loop, name="TelethonAsyncLoop", daemon=True)
        self._thread.start()
        self._ready_event.wait(timeout=5.0)

    def _run_loop(self):
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._ready_event.set()
        try:
            self._loop.run_forever()
        finally:
            self._loop.close()

    @property
    def loop(self) -> asyncio.AbstractEventLoop:
        if self._loop is None or not self._ready_event.is_set():
            self.start()
        return self._loop

    def run_coro(self, coro, timeout: Optional[float] = 60.0):
        """Schedules a coroutine onto the loop and waits for the result thread-safely."""
        future = asyncio.run_coroutine_threadsafe(coro, self.loop)
        return future.result(timeout=timeout)

    def stop(self):
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(self._loop.stop)
        if self._thread:
            self._thread.join(timeout=3.0)


# Global loop instance
_async_bridge = AsyncLoopThread()
_async_bridge.start()


class TelegramAuthManager:
    """
    Manages Telegram connection, login lifecycle (OTP, 2FA), and session persistence.
    Thread-safe and suitable for integration with Qt GUI.
    """

    def __init__(self, session_path: Optional[Path] = None):
        self.session_path = session_path or settings.session_path
        self.client: Optional[TelegramClient] = None
        self._phone: Optional[str] = None
        self._phone_code_hash: Optional[str] = None
        self._is_authorized: bool = False
        self._lock = threading.RLock()

    @property
    def is_authorized(self) -> bool:
        if self._is_authorized and self.client is not None:
            if not self.client.is_connected():
                try:
                    _async_bridge.run_coro(self.client.connect(), timeout=5.0)
                except Exception:
                    pass
            return bool(self.client.is_connected())
        return False

    def _ensure_client(self, api_id: int, api_hash: str) -> TelegramClient:
        with self._lock:
            if self.client is not None:
                # If credentials changed, recreate client
                if getattr(self.client, 'api_id', None) != api_id or getattr(self.client, 'api_hash', None) != api_hash:
                    try:
                        if self.client.is_connected():
                            _async_bridge.run_coro(self.client.disconnect(), timeout=3.0)
                    except Exception:
                        pass
                    self.client = None

            if self.client is None:
                # Telethon uses the path string without '.session' extension
                session_str = str(self.session_path)
                if session_str.endswith(".session"):
                    session_str = session_str[:-8]

                self.client = TelegramClient(
                    session_str,
                    api_id=api_id,
                    api_hash=api_hash,
                    loop=_async_bridge.loop
                )
                # Enforce standard HTTPS port 443 for zero ISP throttling and instant DC handshakes
                try:
                    self.client.session.port = 443
                    if hasattr(self.client.session, '_cursor'):
                        c = self.client.session._cursor()
                        c.execute("UPDATE sessions SET port = 443 WHERE port != 443")
                except Exception:
                    pass
            return self.client

    def ensure_connected(self, timeout: float = 15.0) -> TelegramClient:
        """
        Ensures TelegramClient is initialized, connected, and authorized.
        If disconnected, auto-reconnects transparently without throwing. Thread-safe.
        """
        with self._lock:
            client = self._ensure_client(settings.api_id, settings.api_hash)

            async def _connect_and_verify():
                if not client.is_connected():
                    logger.info("Auto-reconnecting Telegram MTProto client...")
                    await client.connect()
                if await client.is_user_authorized():
                    self._is_authorized = True
                return client

            try:
                return _async_bridge.run_coro(_connect_and_verify(), timeout=timeout)
            except Exception as e:
                logger.warning(f"Failed to auto-reconnect Telegram client: {e}. Retrying once...")
                try:
                    _async_bridge.run_coro(client.connect(), timeout=timeout)
                    return client
                except Exception as ex:
                    logger.error(f"Telegram reconnect error: {ex}")
                    return client

    def check_existing_session(self, api_id: int, api_hash: str) -> Tuple[bool, Optional[Dict[str, Any]]]:
        """
        Attempts to connect and verify if a saved session is already authorized.
        Returns (is_authorized, user_info_dict).
        """
        try:
            client = self._ensure_client(api_id, api_hash)

            async def _check():
                if not client.is_connected():
                    await client.connect()
                if await client.is_user_authorized():
                    me = await client.get_me()
                    return True, self._format_user_info(me)
                return False, None

            is_auth, user_info = _async_bridge.run_coro(_check(), timeout=30.0)
            self._is_authorized = bool(is_auth)
            if is_auth:
                logger.info("Existing Telegram session verified and authorized.")
            else:
                logger.info("Existing session is not authorized or expired.")
            return is_auth, user_info
        except Exception as e:
            self._is_authorized = False
            logger.warning(f"Error checking existing Telegram session: {e}")
            return False, None

    def request_otp(self, api_id: int, api_hash: str, phone: str) -> Dict[str, Any]:
        """
        Sends an authentication code request to the user's phone or Telegram app.
        Returns dict with status: 'ok', 'error', or 'flood_wait'.
        """
        clean_phone = re.sub(r'[\s\-\(\)]', '', phone.strip())
        if not clean_phone.startswith("+"):
            clean_phone = f"+{clean_phone}"

        self._phone = clean_phone
        client = self._ensure_client(api_id, api_hash)

        async def _send():
            if not client.is_connected():
                await client.connect()
            res = await client.send_code_request(clean_phone)
            return res.phone_code_hash

        try:
            self._phone_code_hash = _async_bridge.run_coro(_send(), timeout=30.0)
            logger.info("OTP request sent successfully to Telegram account.")
            return {"status": "ok", "message": "Code sent successfully"}
        except PhoneNumberInvalidError:
            logger.error("The provided phone number is invalid.")
            return {"status": "error", "message": "The phone number is invalid. Please check the country code."}
        except FloodWaitError as e:
            logger.warning(f"FloodWait error during OTP request: {e.seconds}s")
            return {"status": "flood_wait", "seconds": e.seconds, "message": f"Too many requests. Please wait {e.seconds} seconds."}
        except Exception as e:
            logger.error(f"Failed to send code request: {e}")
            return {"status": "error", "message": str(e)}

    def submit_otp(self, code: str) -> Dict[str, Any]:
        """
        Submits the OTP code.
        Returns dict with status: 'success', '2fa_required', or 'error'.
        """
        if not self.client or not self._phone:
            return {"status": "error", "message": "No active OTP request. Please request OTP first."}

        clean_code = code.strip().replace(" ", "").replace("-", "")

        async def _sign_in():
            try:
                user = await self.client.sign_in(
                    phone=self._phone,
                    code=clean_code,
                    phone_code_hash=self._phone_code_hash
                )
                return "success", self._format_user_info(user)
            except SessionPasswordNeededError:
                return "2fa_required", None

        try:
            status, user_info = _async_bridge.run_coro(_sign_in(), timeout=30.0)
            if status == "success":
                self._is_authorized = True
                logger.info("User successfully authenticated with OTP.")
                return {"status": "success", "user": user_info}
            else:
                logger.info("2-Step Verification password required.")
                return {"status": "2fa_required", "message": "Two-step verification password is required."}
        except PhoneCodeInvalidError:
            logger.error("Invalid OTP entered.")
            return {"status": "error", "message": "Invalid code. Please verify the code sent to Telegram or SMS."}
        except PhoneCodeExpiredError:
            logger.error("OTP expired.")
            return {"status": "error", "message": "Code has expired. Please request a new code."}
        except FloodWaitError as e:
            return {"status": "flood_wait", "seconds": e.seconds, "message": f"Telegram FloodWait: wait {e.seconds}s"}
        except Exception as e:
            logger.error(f"Error signing in with OTP: {e}")
            return {"status": "error", "message": str(e)}

    def submit_2fa_password(self, password: str) -> Dict[str, Any]:
        """
        Completes authentication using the two-step verification password.
        """
        if not self.client:
            return {"status": "error", "message": "Client not initialized."}

        async def _sign_in_password():
            user = await self.client.sign_in(password=password)
            return self._format_user_info(user)

        try:
            user_info = _async_bridge.run_coro(_sign_in_password(), timeout=30.0)
            self._is_authorized = True
            logger.info("2-Step Verification successful.")
            return {"status": "success", "user": user_info}
        except PasswordHashInvalidError:
            logger.error("Invalid 2FA password provided.")
            return {"status": "error", "message": "Incorrect 2-Step Verification password."}
        except FloodWaitError as e:
            return {"status": "flood_wait", "seconds": e.seconds, "message": f"Telegram FloodWait: wait {e.seconds}s"}
        except Exception as e:
            logger.error(f"Error submitting 2FA password: {e}")
            return {"status": "error", "message": str(e)}

    def get_user_dialogs(self, limit: int = 200) -> List[Dict[str, Any]]:
        """
        Fetches accessible dialogs (channels and groups) for the user to manually pick from.
        """
        if not self.client:
            return []

        async def _fetch():
            dialogs = []
            async for d in self.client.iter_dialogs(limit=limit):
                entity = d.entity
                # Filter for channels and supergroups
                is_channel = isinstance(entity, Channel)
                is_group = isinstance(entity, Chat) or (isinstance(entity, Channel) and getattr(entity, 'megagroup', False))
                if is_channel or is_group:
                    dialogs.append({
                        "id": d.id,
                        "title": d.name or "Untitled",
                        "username": getattr(entity, "username", None),
                        "is_channel": is_channel and not getattr(entity, 'megagroup', False),
                        "is_group": is_group,
                        "unread_count": d.unread_count
                    })
            return dialogs

        try:
            return _async_bridge.run_coro(_fetch(), timeout=40.0)
        except Exception as e:
            logger.error(f"Error fetching user dialogs: {e}")
            return []

    def disconnect(self):
        """Disconnects the client without deleting the session."""
        if self.client:
            async def _disc():
                if self.client.is_connected():
                    await self.client.disconnect()
            try:
                _async_bridge.run_coro(_disc(), timeout=10.0)
                logger.info("Telegram client disconnected.")
            except Exception as e:
                logger.warning(f"Disconnect error: {e}")

    def logout(self) -> bool:
        """Logs out from Telegram and deletes the local session file."""
        if self.client:
            async def _out():
                if self.client.is_connected():
                    await self.client.log_out()
            try:
                _async_bridge.run_coro(_out(), timeout=15.0)
            except Exception as e:
                logger.warning(f"Error during remote log_out: {e}")
            finally:
                self.client = None
                # Delete session file on disk
                for f in SESSIONS_DIR.glob(f"{settings.session_name}.*"):
                    try:
                        f.unlink()
                    except Exception:
                        pass
                logger.info("Telegram session logged out and cleared.")
                return True
        return False

    @staticmethod
    def _format_user_info(user) -> Dict[str, Any]:
        first_name = getattr(user, 'first_name', '') or ''
        last_name = getattr(user, 'last_name', '') or ''
        full_name = f"{first_name} {last_name}".strip() or "Telegram User"
        phone = getattr(user, 'phone', '') or ''
        masked_phone = f"+***{phone[-4:]}" if len(phone) >= 4 else "Hidden"
        username = getattr(user, 'username', None)
        return {
            "id": getattr(user, 'id', 0),
            "name": full_name,
            "username": f"@{username}" if username else "No username",
            "phone_masked": masked_phone
        }


# Global singleton auth managers (Primary + Secondary Maths Mania account)
telegram_auth = TelegramAuthManager()
MATHS_MANIA_SOURCE_CHANNEL_ID = -1003506586961
secondary_telegram_auth = TelegramAuthManager(
    session_path=SESSIONS_DIR / "telegram_secondary_maths_mania.session"
)


def get_telegram_auth_for_channel(channel_id: Optional[int], default: Optional[TelegramAuthManager] = None) -> TelegramAuthManager:
    """Routes Maths Mania channel (-1003506586961) to the permanently connected secondary Telegram session."""
    if channel_id is not None and int(channel_id) == MATHS_MANIA_SOURCE_CHANNEL_ID:
        return secondary_telegram_auth
    return default or telegram_auth

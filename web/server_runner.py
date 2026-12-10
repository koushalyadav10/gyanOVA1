"""
Background server runner for FastAPI LMS Streaming Portal.
Starts Uvicorn and Cloudflare tunnel in daemon background threads.
"""

import threading
import time
import os
import socket
import subprocess
import uvicorn
from core.share_tunnel import share_manager
from utils.logger import setup_logger

logger = setup_logger("server_runner")

_server_thread: threading.Thread = None
_is_started = False
_lock = threading.Lock()


def free_port(port: int = 8080):
    """Checks if port is occupied and terminates the occupying process so bind succeeds."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(('127.0.0.1', port)) != 0:
                return  # Port is free
    except Exception:
        return

    logger.info(f"Port {port} is occupied by another process. Auto-freeing port for LMS...")
    try:
        current_pid = os.getpid()
        if os.name == 'nt':
            out = subprocess.check_output(f"netstat -ano | findstr :{port}", shell=True, text=True)
            for line in out.strip().splitlines():
                parts = line.split()
                if len(parts) >= 5 and "LISTENING" in line.upper():
                    pid = int(parts[-1])
                    if pid != current_pid and pid > 0:
                        subprocess.run(f"taskkill /F /PID {pid}", shell=True, capture_output=True)
                        logger.info(f"Terminated orphan process PID {pid} occupying port {port}")
        else:
            subprocess.run(f"fuser -k {port}/tcp", shell=True, capture_output=True)
        time.sleep(0.6)
    except Exception as e:
        logger.warning(f"Note on port check: {e}")


def _run_uvicorn():
    try:
        free_port(8080)
        from web.server import app
        config = uvicorn.Config(
            app=app,
            host="0.0.0.0",
            port=8080,
            log_level="warning",
            access_log=False,
        )
        server = uvicorn.Server(config)
        server.run()
    except Exception as e:
        logger.error(f"Uvicorn server error: {e}")


def ensure_web_server_running(port: int = 8080):
    """Starts Uvicorn web server and Cloudflare tunnel if not already active."""
    global _server_thread, _is_started
    with _lock:
        if _is_started and _server_thread and _server_thread.is_alive():
            return

        free_port(port)
        logger.info(f"Launching LMS Web Portal on http://0.0.0.0:{port}...")
        _server_thread = threading.Thread(target=_run_uvicorn, name="FastAPIUvicornServer", daemon=True)
        _server_thread.start()
        _is_started = True

        # Start Cloudflare public tunnel in background
        share_manager.port = port
        share_manager.start_public_tunnel_async()
        time.sleep(0.5)


def get_share_urls():
    return share_manager.get_share_info()

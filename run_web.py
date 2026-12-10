"""
Standalone Web Portal Runner for Telegram Course Downloader & LMS Portal.
Run:
    python run_web.py
"""

import sys
import time
from pathlib import Path

# Add project root to sys.path
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import uvicorn
from core.share_tunnel import share_manager
from web.server_runner import ensure_web_server_running
from utils.logger import setup_logger

logger = setup_logger("run_web")

if __name__ == "__main__":
    print("=" * 65)
    print("🚀 Starting Telegram Course Streaming LMS Portal")
    print("=" * 65)

    from web.server_runner import free_port
    free_port(8080)

    share_manager.start_public_tunnel_async()
    time.sleep(1.0)
    info = share_manager.get_share_info()

    print(f"📱 Local Wi-Fi (LAN) Streaming Link:  {info['local_url']}")
    print(f"💻 Local Browser Streaming Link:     http://localhost:8080")
    print(f"🌐 Public Cloudflare HTTPS Link:     Creating tunnel... (fetching)")
    print("=" * 65)
    print("Press Ctrl+C to stop the server.\n")

    uvicorn.run("web.server:app", host="0.0.0.0", port=8080, log_level="info")

"""
Multi-Device Share & Tunnel Manager.
Enables instant streaming access across mobile phones, tablets, and other laptops
via Local Wi-Fi (LAN) IP and free Cloudflare HTTPS public tunnel.
"""

import socket
import threading
from typing import Optional, Dict, Any

from utils.logger import setup_logger

logger = setup_logger("share_tunnel")


class ShareTunnelManager:
    """Manages Local LAN IP resolution and Cloudflare public tunnel lifecycle."""

    def __init__(self, port: int = 8080):
        self.port = port
        self.local_ip: str = self._resolve_local_lan_ip()
        self.local_url: str = f"http://{self.local_ip}:{self.port}"
        self.public_url: Optional[str] = None
        self._tunnel_process = None
        self._thread: Optional[threading.Thread] = None

    @staticmethod
    def _resolve_local_lan_ip() -> str:
        """Resolves local network IP using UDP socket connection."""
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            s.close()
            return ip
        except Exception:
            return "127.0.0.1"

    def start_public_tunnel_async(self):
        """Starts Cloudflare public tunnel in a background thread."""
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run_tunnel, name="CloudflareTunnelThread", daemon=True)
        self._thread.start()

    def _run_tunnel(self):
        try:
            logger.info(f"Starting Cloudflare public tunnel for port {self.port}...")
            import pycloudflared
            urls = pycloudflared.try_cloudflare(port=self.port, verbose=False)
            self.public_url = urls.tunnel
            self._tunnel_process = urls.process
            logger.info(f"Cloudflare public tunnel active: {self.public_url}")
        except Exception as e:
            logger.warning(f"Could not establish Cloudflare public tunnel: {e}")

    def get_share_info(self) -> Dict[str, Any]:
        return {
            "local_url": self.local_url,
            "public_url": self.public_url or "Creating tunnel... (recheck in a few seconds)",
            "port": self.port,
            "local_ip": self.local_ip,
        }

    def stop(self):
        if self._tunnel_process:
            try:
                self._tunnel_process.terminate()
            except Exception:
                pass
            self._tunnel_process = None


# Global singleton instance
share_manager = ShareTunnelManager(port=8080)

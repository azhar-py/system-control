"""Shared constants and helpers for the Agent and the Controller."""
import json
import os
import socket
import sys
from pathlib import Path

APP_NAME = "SystemControl"
VERSION = "0.5.0"
DEFAULT_PORT = 8765
SERVICE_TYPE = "_syscontrol._tcp.local."
FRAME_SCREEN = 1  # binary WebSocket frames: type byte + JPEG (agent -> controller)
MAX_MESSAGE = 64 * 1024 * 1024  # full-resolution screenshots are sent as base64 inside one message


def resource_path(rel: str) -> str:
    """Path to a bundled file (works from source and inside the PyInstaller .exe)."""
    base = getattr(sys, "_MEIPASS", None) or str(Path(__file__).resolve().parent.parent)
    return str(Path(base) / rel)


def config_dir() -> Path:
    base = os.environ.get("APPDATA") or os.path.join(Path.home(), ".config")
    path = Path(base) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


def load_json(path: Path, default):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def save_json(path: Path, data) -> None:
    tmp = Path(str(path) + ".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    os.replace(tmp, path)


def local_ip() -> str:
    """Best guess of this machine's LAN address (no packets are actually sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()

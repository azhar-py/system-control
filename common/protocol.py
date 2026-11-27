"""Shared constants and helpers for the Agent and the Controller."""
import json
import os
import socket
from pathlib import Path

APP_NAME = "SystemControl"
VERSION = "0.1.0"
DEFAULT_PORT = 8765
SERVICE_TYPE = "_syscontrol._tcp.local."
MAX_MESSAGE = 64 * 1024 * 1024  # wallpapers are sent as base64 inside one message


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

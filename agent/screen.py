"""Screen capture -> JPEG bytes. mss handles are per-thread, so keep them thread-local."""
import io
import threading

import mss
from PIL import Image

_local = threading.local()


def capture_jpeg(quality: int = 60, scale: float = 0.5, monitor: int = 1) -> bytes:
    sct = getattr(_local, "sct", None)
    if sct is None:
        sct = _local.sct = mss.mss()
    monitors = sct.monitors  # index 0 = all screens combined
    idx = monitor if 0 < monitor < len(monitors) else (1 if len(monitors) > 1 else 0)
    shot = sct.grab(monitors[idx])
    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    if scale < 1:
        img = img.resize((max(1, int(img.width * scale)), max(1, int(img.height * scale))), Image.BILINEAR)
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=quality)
    return buf.getvalue()


_rect_cache = {"t": 0.0, "v": None}


def monitor_rect(monitor: int = 1):
    """(left, top, width, height) of the captured monitor in physical pixels, cached briefly."""
    import time
    now = time.monotonic()
    if _rect_cache["v"] is None or now - _rect_cache["t"] > 5:
        with mss.mss() as sct:
            mons = sct.monitors
            m = mons[monitor] if 0 < monitor < len(mons) else mons[0]
            _rect_cache["v"] = (m["left"], m["top"], m["width"], m["height"])
        _rect_cache["t"] = now
    return _rect_cache["v"]

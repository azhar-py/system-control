"""Screen capture -> JPEG/PNG bytes. mss handles are per-thread, so keep them thread-local."""
import io
import threading

import mss
from PIL import Image

_local = threading.local()


def _grab(monitor: int = 1) -> Image.Image:
    sct = getattr(_local, "sct", None)
    if sct is None:
        sct = _local.sct = mss.mss()
    monitors = sct.monitors  # index 0 = all screens combined
    idx = monitor if 0 < monitor < len(monitors) else (1 if len(monitors) > 1 else 0)
    shot = sct.grab(monitors[idx])
    return Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")


def capture_jpeg(quality: int = 60, scale: float = 0.5, monitor: int = 1) -> bytes:
    img = _grab(monitor)
    if scale < 1:
        size = (max(1, int(img.width * scale)), max(1, int(img.height * scale)))
        # BICUBIC keeps text readable when shrinking; reducing_gap makes it nearly as fast as bilinear.
        img = img.resize(size, Image.BICUBIC, reducing_gap=3.0)
    buf = io.BytesIO()
    # 4:2:0 chroma subsampling smears coloured text; turn it off for the sharp presets.
    img.save(buf, "JPEG", quality=quality, subsampling=0 if quality >= 80 else 2)
    return buf.getvalue()


def capture_png(monitor: int = 1) -> bytes:
    """Full-resolution, lossless screenshot."""
    buf = io.BytesIO()
    _grab(monitor).save(buf, "PNG", compress_level=1)  # level 1: fast, still far smaller than raw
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

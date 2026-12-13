"""SystemControl Controller: keeps a list of your PCs, shows who is online/offline,
reconnects automatically, and lets you control the selected one."""
import base64
import binascii
import html
import json
import socket
import sys
import threading
import time

from PyQt6.QtCore import QObject, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QIcon, QPainter, QPixmap
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFileDialog, QFrame,
                             QGridLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                             QMainWindow, QMenu, QMessageBox, QPushButton, QScrollArea, QSizePolicy, QSplitter,
                             QStackedWidget, QVBoxLayout, QWidget)
from websockets.sync.client import connect
from zeroconf import IPVersion, ServiceBrowser, ServiceStateChange, Zeroconf

from common.audio import (FRAME_SCREEN, FRAME_VOICE, SOURCE_FRAME, AudioError, Capture, Player)
from common.protocol import (DEFAULT_PORT, MAX_MESSAGE, SERVICE_TYPE, VERSION, config_dir, load_json, resource_path,
                             save_json)

QUALITY = {  # label -> (fps, jpeg quality, scale of the remote screen)
    "Low (fast)": (6, 40, 0.35),
    "Medium": (8, 60, 0.5),
    "High": (10, 80, 0.75),
    "Full HD (sharpest)": (12, 90, 1.0),
}
DEFAULT_QUALITY = "High"
THUMB = (3, 50, 0.3)  # live tiles on "All computers": small and light so many PCs can stream at once
OFFLINE, UNPAIRED, ONLINE = "offline", "unpaired", "online"
STATE_COLOR = {OFFLINE: "#9ca3af", UNPAIRED: "#f59e0b", ONLINE: "#22c55e"}
POWER_NOTE = {"shutdown": "Shut down", "restart": "Restarting...", "sleep": "Asleep"}
RETRY_MS = 4000  # how often offline devices are retried


def fit_pixmap(data: bytes, target: QWidget):
    """Decode a JPEG and scale it to fill `target`, at the screen's real pixel density (sharp on HiDPI)."""
    pm = QPixmap()
    if not data or not pm.loadFromData(data):
        return None
    dpr = target.devicePixelRatioF()
    pm = pm.scaled(int(target.width() * dpr), int(target.height() * dpr), Qt.AspectRatioMode.KeepAspectRatio,
                   Qt.TransformationMode.SmoothTransformation)
    pm.setDevicePixelRatio(dpr)
    return pm


def dot_icon(color: str) -> QIcon:
    pm = QPixmap(16, 16)
    pm.fill(Qt.GlobalColor.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.setBrush(QColor(color))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawEllipse(2, 2, 12, 12)
    p.end()
    return QIcon(pm)


# ------------------------------------------------------------------ discovery
class Discovery(QObject):
    found = pyqtSignal(dict)

    def __init__(self):
        super().__init__()
        self.zc = Zeroconf(ip_version=IPVersion.V4Only)
        self.browser = ServiceBrowser(self.zc, SERVICE_TYPE, handlers=[self._on_change])

    def _on_change(self, zeroconf, service_type, name, state_change):
        if state_change is not ServiceStateChange.Removed:
            threading.Thread(target=self._resolve, args=(name,), daemon=True).start()

    def _resolve(self, name):
        info = self.zc.get_service_info(SERVICE_TYPE, name, timeout=3000)
        addrs = info.parsed_addresses() if info else []
        if not addrs:
            return
        props = {k.decode(): (v or b"").decode() for k, v in info.properties.items()}
        self.found.emit({"id": props.get("id", ""), "host": addrs[0], "port": info.port,
                         "name": props.get("name", name), "os": props.get("os", "")})

    def close(self):
        self.zc.close()


# ------------------------------------------------------------------ connection (one thread per device)
class Connection(QThread):
    message = pyqtSignal(dict)
    frame_ready = pyqtSignal()
    closed = pyqtSignal(str)

    def __init__(self, host: str, port: int):
        super().__init__()
        self.host, self.port = host, port
        self.ws = None
        self._lock = threading.Lock()
        self._latest = None
        self._pending = False
        self.on_audio = None  # callable(frame_type, pcm) run on this thread

    def run(self):
        try:
            # proxy=None: LAN traffic must never go through a system proxy.
            # Short ping interval so a PC that loses power is noticed within seconds.
            self.ws = connect(f"ws://{self.host}:{self.port}", max_size=MAX_MESSAGE, open_timeout=3,
                              ping_interval=4, ping_timeout=6, proxy=None, legacy=True)
            for msg in self.ws:
                if isinstance(msg, bytes):
                    if msg[:1] == bytes([FRAME_SCREEN]):  # screen frame: keep only the newest, never queue up
                        with self._lock:
                            self._latest = msg[1:]
                            was_pending, self._pending = self._pending, True
                        if not was_pending:
                            self.frame_ready.emit()
                    elif msg and self.on_audio:
                        self.on_audio(msg[0], msg[1:])
                else:
                    self.message.emit(json.loads(msg))
            self.closed.emit("")
        except Exception as e:
            self.closed.emit(str(e) or e.__class__.__name__)

    def take_frame(self):
        with self._lock:
            frame, self._pending = self._latest, False
        return frame

    def send(self, obj: dict) -> bool:
        try:
            self.ws.send(json.dumps(obj))
            return True
        except Exception:
            return False

    def send_binary(self, data: bytes) -> bool:
        try:
            self.ws.send(data)
            return True
        except Exception:
            return False

    def close(self):
        if self.ws:
            try:
                self.ws.close()
            except Exception:
                pass
        self.wait(1500)


# ------------------------------------------------------------------ one managed PC
class Device(QObject):
    state_changed = pyqtSignal(str, str)  # old, new
    info_changed = pyqtSignal()
    result = pyqtSignal(str, bool, str)  # command, ok, detail
    audio_failed = pyqtSignal(str)  # "system" | "mic" | "voice": the agent refused or could not start it
    alert = pyqtSignal(str, str)  # security alert from the PC: (kind, text)
    frame_ready = pyqtSignal()
    screenshot = pyqtSignal(bytes)  # full-resolution PNG from the PC

    def __init__(self, main, data: dict):
        super().__init__()
        self.main = main
        self.id = data.get("id", "")
        self.name = data.get("name") or data["host"]  # the PC's own computer name
        self.alias = data.get("alias", "")  # your name for it in this controller (Rename...)
        self.host, self.port = data["host"], int(data.get("port", DEFAULT_PORT))
        self.os = data.get("os", "")
        self.state = OFFLINE
        self.note = ""  # e.g. "Shut down" after a power command
        self.conn: Connection | None = None
        self._live: set = set()  # threads still running; referenced so Python never frees a running QThread
        self.streaming = False  # full screen view in the device page
        self.thumb = False  # small live tile on "All computers"
        self.players: dict[int, Player] = {}  # frame type -> player for sound coming from the PC
        self.voice: Capture | None = None  # our microphone, being sent to the PC

    @property
    def key(self) -> str:
        return self.id or f"{self.host}:{self.port}"

    @property
    def display_name(self) -> str:
        return self.alias or self.name

    def data(self) -> dict:
        d = {"id": self.id, "name": self.name, "host": self.host, "port": self.port, "os": self.os}
        if self.alias:
            d["alias"] = self.alias
        return d

    def status_text(self) -> str:
        if self.state == ONLINE:
            return "Connected"
        if self.state == UNPAIRED:
            return "Not paired - click to pair"
        return self.note or "Offline"

    def _set_state(self, new: str):
        old, self.state = self.state, new
        if new == ONLINE:
            self.note = ""
        if old != new:
            self.state_changed.emit(old, new)

    # -- connection lifecycle
    def connect_now(self):
        if self.conn is not None:
            return
        c = self.conn = Connection(self.host, self.port)
        self._live.add(c)
        c.finished.connect(lambda c=c: self._live.discard(c))
        c.message.connect(lambda m, c=c: self._on_message(c, m))
        c.frame_ready.connect(lambda c=c: c is self.conn and self.frame_ready.emit())
        c.closed.connect(lambda err, c=c: self._on_closed(c))
        c.start()

    def close(self):
        conn, self.conn = self.conn, None
        self.streaming = self.thumb = False
        self.stop_audio()
        if conn:
            conn.close()

    # -- audio: hear the PC's sound/microphone, talk to the PC
    def _route_audio(self, kind: int, pcm: bytes):  # connection thread
        player = self.players.get(kind)
        if player:
            player.feed(pcm)

    def audio_start(self, source: str) -> bool:
        ft = SOURCE_FRAME[source]
        if not self.conn or self.state != ONLINE:
            return False
        player = Player(ft)
        try:
            player.open()
        except AudioError as e:
            self.result.emit("audio", False, f"cannot play sound on this PC: {e}")
            return False
        old = self.players.pop(ft, None)
        if old:
            old.stop()
        self.players[ft] = player
        self.conn.on_audio = self._route_audio
        return self.send({"cmd": "audio_start", "source": source})

    def audio_stop(self, source: str):
        player = self.players.pop(SOURCE_FRAME[source], None)
        if player:
            player.stop()
        self.send({"cmd": "audio_stop", "source": source})

    def talk_start(self) -> bool:
        if not self.conn or self.state != ONLINE:
            return False
        conn = self.conn
        cap = Capture("mic", lambda pcm: conn.send_binary(bytes([FRAME_VOICE]) + pcm))
        try:
            cap.open()
        except AudioError as e:
            self.result.emit("voice", False, f"cannot use your microphone: {e}")
            return False
        self.voice = cap
        return self.send({"cmd": "voice_start"})

    def talk_stop(self):
        cap, self.voice = self.voice, None
        if cap:
            cap.stop()
        self.send({"cmd": "voice_stop"})

    def stop_audio(self, send: bool = False):
        """Stop everything locally (and, with send=True, tell the PC to stop too)."""
        for ft, player in list(self.players.items()):
            player.stop()
            if send:
                self.send({"cmd": "audio_stop", "source": "system" if ft == SOURCE_FRAME["system"] else "mic"})
        self.players.clear()
        if self.voice:
            self.voice.stop()
            self.voice = None
            if send:
                self.send({"cmd": "voice_stop"})

    def wait_threads(self, ms: int = 4000):
        for c in list(self._live):
            c.wait(ms)

    def send(self, obj: dict) -> bool:
        return bool(self.conn) and self.state == ONLINE and self.conn.send(obj)

    def take_frame(self):
        return self.conn.take_frame() if self.conn else None

    def start_screen(self, fps: int, quality: int, scale: float) -> bool:
        self.take_frame()  # drop any unclaimed frame so the next one is signalled again
        return self.send({"cmd": "screen_start", "fps": fps, "quality": quality, "scale": scale})

    def request_screenshot(self) -> bool:
        return self.send({"cmd": "screenshot"})

    def pair(self, pin: str):
        if self.conn:
            self.conn.send({"cmd": "pair", "pin": pin.strip(), "name": socket.gethostname()})

    def _on_closed(self, conn):
        if conn is not self.conn:
            return
        self.conn = None
        self.streaming = self.thumb = False
        self.stop_audio()
        self._set_state(OFFLINE)

    def _on_message(self, conn, m: dict):
        if conn is not self.conn:
            return
        t = m.get("type")
        if t == "hello":
            self.id, self.os = m.get("id", self.id), m.get("os", self.os)
            self.name = m.get("name", self.name)
            self.main.device_identified(self)
            self.info_changed.emit()
            token = self.main.tokens.get(self.id)
            if token:
                conn.send({"cmd": "auth", "token": token, "name": socket.gethostname()})
            else:
                self._set_state(UNPAIRED)
        elif t in ("auth_ok", "paired"):
            if t == "paired":
                self.main.tokens[self.id] = m["token"]
                self.main.persist()
            self._set_state(ONLINE)
        elif t == "auth_failed":
            reason = m.get("reason", "")
            if reason == "Not paired":  # stored token no longer valid (agent pairing was reset)
                self.main.tokens.pop(self.id, None)
                self.main.persist()
            else:
                self.result.emit("pair", False, reason)
            self._set_state(UNPAIRED)
        elif t == "alert":
            self.alert.emit(m.get("kind", "warning"), m.get("text", ""))
        elif t == "result":
            if m.get("ok") and m.get("cmd") in POWER_NOTE:
                self.note = POWER_NOTE[m["cmd"]]
            cmd, ok = m.get("cmd", ""), bool(m.get("ok"))
            if ok and cmd == "screenshot":
                try:
                    self.screenshot.emit(base64.b64decode(m.get("png", ""), validate=True))
                except (binascii.Error, ValueError):
                    ok, m["detail"] = False, "the PC sent an invalid image"
            if not ok and cmd in ("audio_start", "voice_start"):
                src = m.get("source") if cmd == "audio_start" else "voice"
                if src in ("system", "mic"):
                    player = self.players.pop(SOURCE_FRAME[src], None)
                    player and player.stop()
                elif src == "voice" and self.voice:
                    self.voice.stop()
                    self.voice = None
                self.audio_failed.emit(src or "")
            self.result.emit(cmd, ok, m.get("detail", ""))


# ------------------------------------------------------------------ remote screen widget
QT_SPECIAL = {
    Qt.Key.Key_Return: "enter", Qt.Key.Key_Enter: "enter", Qt.Key.Key_Backspace: "backspace",
    Qt.Key.Key_Tab: "tab", Qt.Key.Key_Escape: "esc", Qt.Key.Key_Space: "space", Qt.Key.Key_Delete: "delete",
    Qt.Key.Key_Home: "home", Qt.Key.Key_End: "end", Qt.Key.Key_PageUp: "page_up", Qt.Key.Key_PageDown: "page_down",
    Qt.Key.Key_Left: "left", Qt.Key.Key_Right: "right", Qt.Key.Key_Up: "up", Qt.Key.Key_Down: "down",
    Qt.Key.Key_Insert: "insert",
    **{getattr(Qt.Key, f"Key_F{i}"): f"f{i}" for i in range(1, 13)},
}
QT_BUTTONS = {Qt.MouseButton.LeftButton: "left", Qt.MouseButton.RightButton: "right",
              Qt.MouseButton.MiddleButton: "middle"}


class ScreenLabel(QLabel):
    """Shows the remote screen; when remote control is on, turns mouse/keyboard events into commands."""
    command = pyqtSignal(dict)

    def __init__(self):
        super().__init__("Screen view will appear here")
        self.remote = False
        self._last_move = 0.0
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def set_remote(self, on: bool):
        self.remote = on
        self.setMouseTracking(on)
        if on:
            self.setFocus()

    def _norm(self, pos):
        """Map a widget position to 0..1 of the remote screen (None if outside the picture)."""
        pm = self.pixmap()
        if pm is None or pm.isNull():
            return None
        size = pm.deviceIndependentSize()  # logical size: the pixmap is sharper than 1:1 on HiDPI screens
        w, h = size.width(), size.height()
        if w <= 0 or h <= 0:
            return None
        ox, oy = (self.width() - w) / 2, (self.height() - h) / 2
        x, y = (pos.x() - ox) / w, (pos.y() - oy) / h
        return (x, y) if 0 <= x <= 1 and 0 <= y <= 1 else None

    def _mouse(self, action, e, button="left"):
        p = self._norm(e.position())
        if self.remote and p:
            self.command.emit({"cmd": "mouse", "action": action, "x": p[0], "y": p[1], "button": button})

    def mouseMoveEvent(self, e):
        now = time.monotonic()
        if self.remote and now - self._last_move > 0.035:  # ~30 moves/second is plenty
            self._last_move = now
            self._mouse("move", e)

    def mousePressEvent(self, e):
        self.setFocus()
        if b := QT_BUTTONS.get(e.button()):
            self._mouse("down", e, b)

    mouseDoubleClickEvent = mousePressEvent  # the OS recognises double-clicks from two quick presses

    def mouseReleaseEvent(self, e):
        if b := QT_BUTTONS.get(e.button()):
            self._mouse("up", e, b)

    def wheelEvent(self, e):
        p = self._norm(e.position())
        steps = round(e.angleDelta().y() / 120)
        if self.remote and p and steps:
            self.command.emit({"cmd": "mouse", "action": "scroll", "x": p[0], "y": p[1], "dy": steps})

    def focusNextPrevChild(self, nxt):  # keep Tab for the remote PC while controlling it
        return False if self.remote else super().focusNextPrevChild(nxt)

    def keyPressEvent(self, e):
        if not self.remote:
            return super().keyPressEvent(e)
        mods = e.modifiers()
        held = [n for flag, n in ((Qt.KeyboardModifier.ControlModifier, "ctrl"), (Qt.KeyboardModifier.AltModifier, "alt"),
                                  (Qt.KeyboardModifier.MetaModifier, "cmd")) if mods & flag]
        special = QT_SPECIAL.get(e.key())
        text = e.text()
        if held:  # shortcut such as Ctrl+C: send as key + modifiers
            if mods & Qt.KeyboardModifier.ShiftModifier:
                held.append("shift")
            name = special or (chr(e.key()).lower() if 32 < e.key() < 127 else None)
            if name:
                self.command.emit({"cmd": "key", "key": name, "mods": held})
        elif special:
            shift = ["shift"] if mods & Qt.KeyboardModifier.ShiftModifier else []
            self.command.emit({"cmd": "key", "key": special, "mods": shift})
        elif text and text.isprintable():
            self.command.emit({"cmd": "type", "text": text})
        e.accept()


# ------------------------------------------------------------------ right-hand overview of all PCs
TILE_W, SHOT_H = 300, 169  # 16:9 live picture
STATE_ORDER = {ONLINE: 0, UNPAIRED: 1, OFFLINE: 2}


class Tile(QFrame):
    """One PC on the overview: a live picture of its screen plus name and status. Click to open."""
    clicked = pyqtSignal(object)  # Device
    menu_requested = pyqtSignal(object, object)  # Device, global position

    def __init__(self, dev):
        super().__init__()
        self.dev = dev
        self.setFixedWidth(TILE_W + 16)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.shot = QLabel()
        self.shot.setFixedSize(TILE_W, SHOT_H)
        self.shot.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.shot.setStyleSheet("background:#111; color:#888; border-radius:6px;")
        self.text = QLabel()
        self.text.setTextFormat(Qt.TextFormat.RichText)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(8, 8, 8, 8)
        lay.addWidget(self.shot)
        lay.addWidget(self.text)
        dev.frame_ready.connect(self.on_frame)
        self.update_info()

    def update_info(self):
        d = self.dev
        color = STATE_COLOR[d.state]
        self.text.setText(f"<span style='color:{color}'>●</span> <b>{html.escape(d.display_name)}</b><br>"
                          f"<span style='color:#888'>{html.escape(d.host)}  •  {d.status_text()}</span>")
        self.setStyleSheet(f"Tile {{ border:2px solid {color}; border-radius:10px; }}"
                           f"Tile:hover {{ background: rgba(127,127,127,0.15); }}")
        self.setToolTip("Open " + d.display_name)
        if d.state != ONLINE:
            self.shot.clear()
            self.shot.setText("Not paired - click to pair" if d.state == UNPAIRED else d.status_text())
        elif self.shot.pixmap() is None or self.shot.pixmap().isNull():
            self.shot.setText("Waiting for screen...")

    def on_frame(self):
        if not self.isVisible():  # the device page has the screen now: leave the frame for it
            return
        pm = fit_pixmap(self.dev.take_frame(), self.shot)
        if pm is not None:
            self.shot.setPixmap(pm)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self.clicked.emit(self.dev)
        elif e.button() == Qt.MouseButton.RightButton:
            self.menu_requested.emit(self.dev, e.globalPosition().toPoint())


class DeviceGrid(QWidget):
    """Live tiles for every PC (connected ones first). Clicking a tile opens it in the same window.

    Tiles live as long as their device, so their live pictures keep updating; only the order is redone.
    """
    opened = pyqtSignal(str)  # device key
    menu_requested = pyqtSignal(object, object)  # Device, global position

    def __init__(self):
        super().__init__()
        self.heading = QLabel("All computers")
        self.heading.setStyleSheet("font-size: 18px; font-weight: bold;")
        self.hint = QLabel("Live view of every connected computer. Click one to open it, right-click to rename.")
        self.hint.setStyleSheet("color:#888;")
        self.inner = QWidget()
        self.grid = QGridLayout(self.inner)
        self.grid.setSpacing(12)
        self.grid.setAlignment(Qt.AlignmentFlag.AlignTop | Qt.AlignmentFlag.AlignLeft)
        self.empty = QLabel("No computers yet. Waiting for PCs on your network, or use \"Add by IP...\".")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(self.inner)
        lay = QVBoxLayout(self)
        lay.addWidget(self.heading)
        lay.addWidget(self.hint)
        lay.addWidget(scroll, 1)
        self.tiles: dict = {}  # Device -> Tile
        self._order: list = []
        self._cols = 0

    def set_devices(self, devices):
        devices = sorted(devices, key=lambda d: (STATE_ORDER.get(d.state, 3), d.display_name.lower()))
        for dev in [d for d in self.tiles if d not in devices]:  # removed PCs
            tile = self.tiles.pop(dev)
            tile.hide()
            tile.setParent(None)
            tile.deleteLater()
        for dev in devices:
            tile = self.tiles.get(dev)
            if tile is None:
                tile = self.tiles[dev] = Tile(dev)
                tile.clicked.connect(lambda d: self.opened.emit(d.key))
                tile.menu_requested.connect(self.menu_requested)
            tile.update_info()
        online = sum(d.state == ONLINE for d in devices)
        self.heading.setText(f"All computers  ({online} connected / {len(devices)})")
        if devices != self._order or self._columns() != self._cols:
            self._order = devices
            self._relayout()

    def _columns(self) -> int:
        return max(1, (self.width() - 24) // (TILE_W + 16 + 12))

    def resizeEvent(self, e):
        super().resizeEvent(e)
        if self._columns() != self._cols:
            self._relayout()

    def _relayout(self):
        while self.grid.count():  # take items out of the layout; the tiles themselves are kept
            self.grid.takeAt(0)
        self._cols = self._columns()
        self.empty.setVisible(not self._order)
        if not self._order:
            self.grid.addWidget(self.empty, 0, 0)
            return
        for i, dev in enumerate(self._order):
            self.grid.addWidget(self.tiles[dev], i // self._cols, i % self._cols)


# ------------------------------------------------------------------ right-hand panel
class DevicePanel(QWidget):
    """Controls for the currently selected device."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.dev: Device | None = None

        self.btn_back = QPushButton("← All computers")
        self.btn_back.clicked.connect(lambda _=False: self.main.show_overview())
        self.title = QLabel("Select a device")
        self.title.setStyleSheet("font-size: 18px; font-weight: bold;")
        self.state = QLabel("")
        self.btn_pair = QPushButton("Pair with PIN...")
        self.btn_pair.clicked.connect(lambda _=False: self.pair())
        self.btn_rename = QPushButton("✎ Rename...")
        self.btn_rename.setToolTip("Give this computer your own name (only in this controller)")
        self.btn_rename.clicked.connect(lambda _=False: self.dev and self.main.rename_device(self.dev))
        self.screen = ScreenLabel()
        self.screen.command.connect(lambda c: self.dev and self.dev.send(c))
        self.screen.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screen.setStyleSheet("background:#111; color:#888; border-radius:6px;")
        self.screen.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.screen.setMinimumSize(320, 180)

        self.btn_view = QPushButton("Start screen view")
        self.btn_view.setCheckable(True)
        self.btn_view.toggled.connect(self.toggle_view)
        self.quality = QComboBox()
        self.quality.addItems(QUALITY)
        self.quality.setCurrentText(DEFAULT_QUALITY)
        self.quality.currentTextChanged.connect(lambda _: self.btn_view.isChecked() and self.start_view())
        self.chk_remote = QCheckBox("Remote control (mouse + keyboard)")
        self.chk_remote.toggled.connect(self.toggle_remote)
        self.btn_snd = QPushButton("🔊 Hear PC sound")
        self.btn_mic = QPushButton("🎤 Hear PC microphone")
        self.btn_talk = QPushButton("🗣 Talk to PC")
        for b in (self.btn_snd, self.btn_mic, self.btn_talk):
            b.setCheckable(True)
        self.btn_snd.toggled.connect(lambda on: self.toggle_audio("system", on))
        self.btn_mic.toggled.connect(lambda on: self.toggle_audio("mic", on))
        self.btn_talk.toggled.connect(self.toggle_talk)
        b_shot = QPushButton("📷 Screenshot")
        b_shot.setToolTip("Save a full-resolution picture of the PC's screen")
        b_shot.clicked.connect(lambda: self.dev and self.main.take_screenshot(self.dev))
        b_msg = QPushButton("Send message")
        b_msg.clicked.connect(self.send_message)
        b_lock = QPushButton("Lock")
        b_lock.clicked.connect(lambda: self.simple("lock"))
        b_sleep = QPushButton("Sleep")
        b_sleep.clicked.connect(lambda: self.simple("sleep", confirm=True))
        b_restart = QPushButton("Restart")
        b_restart.clicked.connect(lambda: self.simple("restart", confirm=True))
        b_off = QPushButton("Shut down")
        b_off.clicked.connect(lambda: self.simple("shutdown", confirm=True))
        self.controls = [self.btn_view, self.quality, self.chk_remote, self.btn_snd, self.btn_mic, self.btn_talk, b_shot, b_msg, b_lock, b_sleep, b_restart, b_off]

        row1, row2, row3 = QHBoxLayout(), QHBoxLayout(), QHBoxLayout()
        for w in (self.btn_snd, self.btn_mic, self.btn_talk):
            row3.addWidget(w)
        row3.addStretch()
        for w in (self.btn_view, self.quality, self.chk_remote):
            row1.addWidget(w)
        row1.addStretch()
        for w in (b_shot, b_msg, b_lock, b_sleep, b_restart, b_off):
            row2.addWidget(w)
        row2.addStretch()
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(self.btn_back)
        top.addWidget(self.title, 1)
        top.addWidget(self.btn_rename)
        lay.addLayout(top)
        lay.addWidget(self.state)
        lay.addWidget(self.btn_pair)
        lay.addLayout(row1)
        lay.addLayout(row3)
        lay.addLayout(row2)
        lay.addWidget(self.screen, 1)
        self.refresh()

    # -- binding to a device
    def bind(self, dev: "Device | None"):
        if self.dev:
            if self.dev.streaming:
                self.dev.send({"cmd": "screen_stop"})
                self.dev.streaming = False
            self.dev.stop_audio(send=True)
            for sig, slot in ((self.dev.state_changed, self.on_state), (self.dev.info_changed, self.refresh),
                              (self.dev.result, self.on_result), (self.dev.frame_ready, self.on_frame),
                             (self.dev.audio_failed, self.on_audio_failed)):
                try:
                    sig.disconnect(slot)
                except TypeError:
                    pass
        self.dev = dev
        self.reset_view()
        if dev:
            dev.state_changed.connect(self.on_state)
            dev.info_changed.connect(self.refresh)
            dev.result.connect(self.on_result)
            dev.frame_ready.connect(self.on_frame)
            dev.audio_failed.connect(self.on_audio_failed)
        self.refresh()

    def reset_view(self):
        self.chk_remote.setChecked(False)
        self.btn_view.blockSignals(True)
        self.btn_view.setChecked(False)
        self.btn_view.setText("Start screen view")
        self.btn_view.blockSignals(False)
        for b in (self.btn_snd, self.btn_mic, self.btn_talk):
            b.blockSignals(True)
            b.setChecked(False)
            b.blockSignals(False)
        self.screen.clear()

    def on_state(self, old, new):
        if new != ONLINE:
            self.reset_view()
        self.refresh()

    def refresh(self):
        d = self.dev
        self.btn_pair.setVisible(bool(d) and d.state == UNPAIRED)
        self.btn_rename.setVisible(bool(d))
        for w in self.controls:
            w.setEnabled(bool(d) and d.state == ONLINE)
        if not d:
            self.title.setText("Select a device")
            self.state.setText("")
            self.screen.setText("Screen view will appear here")
            return
        self.title.setTextFormat(Qt.TextFormat.RichText)
        self.title.setText(html.escape(d.display_name) + (
            f"   <span style='color:#888; font-size:12px; font-weight:normal'>({html.escape(d.name)})</span>"
            if d.alias else ""))
        self.state.setText(f"{d.host}  •  {d.os}  •  {d.status_text()}")
        if d.state == ONLINE:
            pm = self.screen.pixmap()
            if pm is None or pm.isNull():
                self.screen.setText("Screen view will appear here")
        else:
            self.screen.setText({UNPAIRED: "Enter the PIN shown on that PC to pair"}.get(d.state, f"{d.display_name} is {d.status_text().lower()}"))

    # -- commands
    def pair(self, prompt="Enter the PIN shown on the remote PC:"):
        if not self.dev or self.dev.state != UNPAIRED:
            return
        pin, ok = QInputDialog.getText(self, "Pair with " + self.dev.display_name, prompt, QLineEdit.EchoMode.Normal)
        if ok and pin.strip():
            self.dev.pair(pin)

    def on_result(self, cmd, ok, detail):
        if cmd == "pair" and not ok:
            self.main.statusBar().showMessage(f"Pairing failed: {detail}", 8000)
            if "PIN" in detail:
                QTimer.singleShot(0, lambda: self.pair("Wrong PIN, try again:"))
            return
        self.main.statusBar().showMessage(f"{cmd}: {detail}" if ok else f"{cmd} failed: {detail}", 8000)
        if not ok and cmd == "screen_start":
            self.btn_view.setChecked(False)

    def toggle_view(self, on: bool):
        self.btn_view.setText("Stop screen view" if on else "Start screen view")
        if on:
            self.start_view()
        elif self.dev:
            self.dev.send({"cmd": "screen_stop"})
            self.dev.streaming = False

    def start_view(self):
        if self.dev and self.dev.start_screen(*QUALITY[self.quality.currentText()]):
            self.dev.streaming = True

    def _uncheck(self, btn):
        btn.blockSignals(True)
        btn.setChecked(False)
        btn.blockSignals(False)

    def toggle_audio(self, source: str, on: bool):
        btn = self.btn_snd if source == "system" else self.btn_mic
        if not self.dev:
            return
        if on:
            if not self.dev.audio_start(source):
                self._uncheck(btn)
            else:
                what = "the PC's sound" if source == "system" else "the PC's microphone"
                self.main.statusBar().showMessage(f"Listening to {what}...", 5000)
        else:
            self.dev.audio_stop(source)

    def toggle_talk(self, on: bool):
        if not self.dev:
            return
        if on:
            if not self.dev.talk_start():
                self._uncheck(self.btn_talk)
            else:
                self.main.statusBar().showMessage("Your voice is going to the PC's speakers", 5000)
        else:
            self.dev.talk_stop()

    def on_audio_failed(self, which: str):
        self._uncheck({"system": self.btn_snd, "mic": self.btn_mic, "voice": self.btn_talk}.get(which, self.btn_snd))

    def toggle_remote(self, on: bool):
        self.screen.set_remote(on)
        if on and not self.btn_view.isChecked():
            self.btn_view.setChecked(True)  # you need to see the screen to control it
        if on:
            self.main.statusBar().showMessage("Remote control ON: your mouse and keys now go to the remote PC", 6000)

    def on_frame(self):
        if not self.isVisible():
            return
        pm = fit_pixmap(self.dev.take_frame() if self.dev else None, self.screen)
        if pm is not None:
            self.screen.setPixmap(pm)

    def simple(self, cmd, confirm=False):
        if confirm and QMessageBox.question(self, "Confirm", f"{cmd.title()} {self.dev.display_name}?") != QMessageBox.StandardButton.Yes:
            return
        self.dev.send({"cmd": cmd})

    def send_message(self):
        text, ok = QInputDialog.getText(self, "Send message", "Message to show on the remote PC:")
        if ok and text.strip():
            self.dev.send({"cmd": "message", "text": text.strip()})


# ------------------------------------------------------------------ main window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"SystemControl Controller  v{VERSION}")
        self.resize(1100, 700)
        self.store_path = config_dir() / "controller.json"
        stored = load_json(self.store_path, {})
        self.tokens: dict = stored.get("tokens", {}) if isinstance(stored, dict) else {}
        self.devices: dict[str, Device] = {}
        self.items: dict[str, QListWidgetItem] = {}

        self.alerts: list = []  # (time, device, kind, text), newest first
        self.tray = self._make_tray()
        self.count = QLabel("Devices")
        self.list = QListWidget()
        # Click focus only: with tab/window focus Qt would pick the first PC and open it by itself.
        self.list.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.list.currentItemChanged.connect(self.on_select)
        self.list.itemClicked.connect(self.on_click)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._list_menu)
        add = QPushButton("Add by IP...")
        add.clicked.connect(self.add_manual)
        rem = QPushButton("Unlink")
        rem.clicked.connect(self.remove_selected)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.addWidget(self.count)
        ll.addWidget(self.list, 1)
        row = QHBoxLayout()
        row.addWidget(add)
        row.addWidget(rem)
        ll.addLayout(row)
        self.alerts_btn = QPushButton("⚠ Security alerts")
        self.alerts_btn.clicked.connect(self.show_alerts)
        ll.addWidget(self.alerts_btn)
        self.panel = DevicePanel(self)
        self.grid = DeviceGrid()
        self.grid.opened.connect(self.open_device)
        self.grid.menu_requested.connect(self.device_menu)
        self.stack = QStackedWidget()  # right side: overview of all PCs, or the opened PC
        self.stack.addWidget(self.grid)
        self.stack.addWidget(self.panel)
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.stack)
        split.setStretchFactor(1, 1)
        split.setSizes([280, 820])
        self.setCentralWidget(split)
        self.statusBar().showMessage("Searching for devices...")

        for data in (stored.get("devices", []) if isinstance(stored, dict) else []):  # remembered PCs, offline until seen
            self.add_device(data)

        self.discovery = Discovery()
        self.discovery.found.connect(self.on_found)
        self.timer = QTimer(self)  # keep trying offline devices so they connect the moment they appear
        self.timer.timeout.connect(self.retry_offline)
        self.timer.start(RETRY_MS)
        QTimer.singleShot(0, self.retry_offline)

    # -- persistence
    def persist(self):
        save_json(self.store_path, {"tokens": self.tokens, "devices": [d.data() for d in self.devices.values()]})

    # -- device list management
    def add_device(self, data: dict) -> Device:
        dev = Device(self, data)
        self.devices[dev.key] = dev
        item = QListWidgetItem()
        item.setData(Qt.ItemDataRole.UserRole, dev.key)
        self.items[dev.key] = item
        current = self.list.currentItem()
        self.list.blockSignals(True)  # Qt auto-selects the first item added; don't open it by itself
        self.list.addItem(item)
        self.list.setCurrentItem(current)
        if current is None:
            self.list.clearSelection()
        self.list.blockSignals(False)
        dev.state_changed.connect(lambda old, new, d=dev: self.on_state(d, old, new))
        dev.info_changed.connect(lambda d=dev: self.refresh_item(d))
        dev.alert.connect(lambda kind, text, d=dev: self.on_alert(d, kind, text))
        # deferred: the save dialog must not run inside the network message handler
        dev.screenshot.connect(lambda png, d=dev: QTimer.singleShot(0, lambda: self.save_screenshot(d, png)))
        self.refresh_item(dev)
        self.update_count()
        return dev

    def refresh_item(self, dev: Device):
        item = self.items.get(dev.key)
        if item:
            item.setText(f"{dev.display_name}\n{dev.host}  •  {dev.status_text()}")
            item.setIcon(dot_icon(STATE_COLOR[dev.state]))
        self.refresh_grid()

    def update_count(self):
        online = sum(d.state == ONLINE for d in self.devices.values())
        self.count.setText(f"Devices on your network  ({online} online / {len(self.devices)})")
        self.refresh_grid()

    def refresh_grid(self):
        if hasattr(self, "grid"):
            self.grid.set_devices(list(self.devices.values()))
            self.update_live_wall()

    # -- live pictures on "All computers": stream small frames only while that page is showing
    def wall_visible(self) -> bool:
        return hasattr(self, "stack") and self.stack.currentWidget() is self.grid

    def update_live_wall(self):
        show = self.wall_visible()
        for dev in self.devices.values():
            if show and dev.state == ONLINE and not dev.thumb and not dev.streaming:
                dev.thumb = dev.start_screen(*THUMB)
            elif not show and dev.thumb:
                dev.thumb = False
                dev.send({"cmd": "screen_stop"})

    # -- rename / screenshot / per-device menu
    def rename_device(self, dev: Device):
        text, ok = QInputDialog.getText(
            self, "Rename computer",
            f"Name to show for this computer.\nIts own computer name is \"{dev.name}\". Leave empty to use it.",
            QLineEdit.EchoMode.Normal, dev.alias or dev.name)
        if not ok:
            return
        text = text.strip()[:60]
        dev.alias = "" if text == dev.name else text
        self.persist()
        self.refresh_item(dev)
        if self.panel.dev is dev:
            self.panel.refresh()
        self.statusBar().showMessage(f"Renamed to {dev.display_name}", 5000)

    def take_screenshot(self, dev: Device):
        if dev.request_screenshot():
            self.statusBar().showMessage(f"Taking a screenshot of {dev.display_name}...", 8000)

    def save_screenshot(self, dev: Device, png: bytes):
        from PyQt6.QtCore import QStandardPaths
        folder = QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation) or ""
        safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in dev.display_name).strip() or "screen"
        default = f"{folder}/{safe} {time.strftime('%Y-%m-%d %H-%M-%S')}.png" if folder else f"{safe}.png"
        path, _ = QFileDialog.getSaveFileName(self, f"Save screenshot of {dev.display_name}", default, "PNG image (*.png)")
        if not path:
            return
        try:
            with open(path, "wb") as f:
                f.write(png)
            self.statusBar().showMessage(f"Screenshot saved: {path}", 8000)
        except OSError as e:
            QMessageBox.warning(self, "Screenshot", f"Could not save the screenshot:\n{e}")

    def device_menu(self, dev: Device, pos):
        menu = QMenu(self)
        menu.addAction("Open", lambda: self.open_device(dev.key))
        menu.addAction("✎ Rename...", lambda: self.rename_device(dev))
        shot = menu.addAction("📷 Screenshot", lambda: self.take_screenshot(dev))
        shot.setEnabled(dev.state == ONLINE)
        menu.addSeparator()
        menu.addAction("Unlink...", lambda: self.confirm_unlink(dev))
        menu.exec(pos)

    def _list_menu(self, pos):
        item = self.list.itemAt(pos)
        dev = self.devices.get(item.data(Qt.ItemDataRole.UserRole)) if item else None
        if dev:
            self.device_menu(dev, self.list.viewport().mapToGlobal(pos))

    # -- right side: overview of all PCs <-> one opened PC, in the same window
    def open_device(self, key: str):
        dev = self.devices.get(key)
        item = self.items.get(key)
        if not dev or not item:
            return
        if self.list.currentItem() is item:
            self.on_select(item, None)  # already selected: currentItemChanged won't fire
        else:
            self.list.setCurrentItem(item)  # -> on_select binds it and shows its page
        if dev.state == UNPAIRED:
            self.panel.pair()

    def show_overview(self):
        self.list.blockSignals(True)
        self.list.setCurrentItem(None)
        self.list.clearSelection()
        self.list.blockSignals(False)
        self.panel.bind(None)
        self.stack.setCurrentWidget(self.grid)
        self.refresh_grid()  # also starts the live pictures

    def _make_tray(self):
        try:
            from PyQt6.QtWidgets import QSystemTrayIcon
            if not QSystemTrayIcon.isSystemTrayAvailable():
                return None
            tray = QSystemTrayIcon(QIcon(resource_path("assets/control.ico")), self)
            tray.setToolTip("SystemControl")
            tray.show()
            return tray
        except Exception:
            return None

    def on_alert(self, dev: Device, kind: str, text: str):
        stamp = time.strftime("%H:%M:%S")
        self.alerts.insert(0, (stamp, dev.display_name, kind, text))
        del self.alerts[200:]
        self.alerts_btn.setText(f"⚠ Security alerts ({len(self.alerts)})")
        self.statusBar().showMessage(f"⚠ {dev.display_name}: {text}", 15000)
        item = self.items.get(dev.key)
        if item:
            item.setToolTip(f"Last alert {stamp}: {text}")
        if self.tray:
            try:
                from PyQt6.QtWidgets import QSystemTrayIcon
                self.tray.showMessage(f"⚠ {dev.display_name} - unusual activity", text,
                                      QSystemTrayIcon.MessageIcon.Warning, 12000)
            except Exception:
                pass

    def show_alerts(self):
        dlg = QDialog(self)
        dlg.setWindowTitle("Security alerts")
        dlg.resize(560, 420)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("Unusual activity reported by your PCs (newest first):"))
        lst = QListWidget()
        if self.alerts:
            for stamp, name, kind, text in self.alerts:
                lst.addItem(f"{stamp}  [{name}]  {text}")
        else:
            lst.addItem("No alerts yet.")
        lay.addWidget(lst, 1)
        buttons = QDialogButtonBox()
        clear = buttons.addButton("Clear", QDialogButtonBox.ButtonRole.ResetRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Close)
        buttons.rejected.connect(dlg.reject)
        buttons.button(QDialogButtonBox.StandardButton.Close).clicked.connect(dlg.accept)
        clear.clicked.connect(lambda: (self.alerts.clear(), self.alerts_btn.setText("⚠ Security alerts"), dlg.accept()))
        lay.addWidget(buttons)
        dlg.exec()

    def on_state(self, dev: Device, old: str, new: str):
        self.refresh_item(dev)
        self.update_count()
        if new == ONLINE:
            self.statusBar().showMessage(f"{dev.display_name} is online and connected", 6000)
        elif new == OFFLINE and old != OFFLINE:
            self.statusBar().showMessage(f"{dev.display_name}: {dev.status_text().lower()}", 8000)
        elif new == UNPAIRED:
            self.statusBar().showMessage(f"{dev.display_name} found - click it and enter its PIN to pair", 8000)

    def device_identified(self, dev: Device):
        """A device told us its id: merge duplicates and re-key manually added entries."""
        old_key = next((k for k, d in self.devices.items() if d is dev), dev.key)
        if old_key != dev.key:
            dup = self.devices.get(dev.key)
            if dup is not None and dup is not dev:  # same PC was also discovered/added another way
                self.remove_device(dup)
            self.devices.pop(old_key, None)
            self.devices[dev.key] = dev
            item = self.items.pop(old_key, None)
            if item:
                item.setData(Qt.ItemDataRole.UserRole, dev.key)
                self.items[dev.key] = item
        self.persist()

    def on_found(self, info: dict):
        dev = self.devices.get(info["id"]) if info["id"] else None
        if dev is None:  # maybe it was added by IP before we knew its id
            dev = next((d for d in self.devices.values() if not d.id and d.host == info["host"] and d.port == info["port"]), None)
            if dev is not None:
                dev.id = info["id"]
                self.device_identified(dev)
        if dev is None:
            dev = self.add_device(info)
            self.persist()
            self.statusBar().showMessage(f"Found {dev.display_name}", 5000)
        else:
            if (dev.host, dev.port) != (info["host"], info["port"]) and dev.conn is None:
                dev.host, dev.port = info["host"], info["port"]  # PC got a new IP address
                self.persist()
            dev.name = info["name"] or dev.name
            self.refresh_item(dev)
        if dev.conn is None:
            dev.connect_now()  # it just appeared: connect immediately

    def retry_offline(self):
        for dev in list(self.devices.values()):
            if dev.conn is None:
                dev.connect_now()

    def add_manual(self):
        text, ok = QInputDialog.getText(self, "Add device", "IP address (optionally ip:port):")
        if not ok or not text.strip():
            return
        host, _, port = text.strip().partition(":")
        port = int(port) if port.isdigit() else DEFAULT_PORT
        key = f"{host}:{port}"
        if key not in self.devices and not any(d.host == host and d.port == port for d in self.devices.values()):
            dev = self.add_device({"host": host, "port": port, "name": host})
            self.persist()
            dev.connect_now()

    def selected(self) -> "Device | None":
        item = self.list.currentItem()
        return self.devices.get(item.data(Qt.ItemDataRole.UserRole)) if item else None

    def remove_selected(self):
        dev = self.selected()
        if dev:
            self.confirm_unlink(dev)

    def confirm_unlink(self, dev: Device):
        note = ("\n\nThe PC will also forget this controller." if dev.state == ONLINE else
                "\n\nThe PC is offline, so it keeps trusting this controller until you reset its PIN.")
        if QMessageBox.question(self, "Unlink", f"Unlink {dev.display_name} and remove it from the list?{note}") \
                == QMessageBox.StandardButton.Yes:
            self.unlink_device(dev)

    def unlink_device(self, dev: Device, delay_ms: int = 700):
        """Tell the PC to forget this controller (if reachable), then drop it from the list."""
        dev_id, name = dev.id, dev.display_name
        if dev.state == ONLINE and dev.send({"cmd": "unpair"}):
            self.statusBar().showMessage(f"Unlinking {name}...", 5000)
        else:
            delay_ms = 0

        def finish():
            if dev in self.devices.values():
                self.remove_device(dev)
            self.tokens.pop(dev_id, None)
            self.persist()
            self.statusBar().showMessage(f"{name} unlinked", 6000)
        QTimer.singleShot(delay_ms, finish) if delay_ms else finish()

    def remove_device(self, dev: Device):
        if self.panel.dev is dev:
            self.show_overview()
        dev.close()
        key = next((k for k, d in self.devices.items() if d is dev), None)
        if key is not None:
            self.devices.pop(key)
            item = self.items.pop(key, None)
            if item:
                self.list.takeItem(self.list.row(item))
        self.update_count()

    def on_select(self, item, _prev):
        dev = self.devices.get(item.data(Qt.ItemDataRole.UserRole)) if item else None
        if dev is None:
            self.show_overview()
            return
        if self.panel.dev is not dev:
            self.stack.setCurrentWidget(self.panel)
            self.update_live_wall()  # stop the small pictures before the full view may start
            self.panel.bind(dev)
        self.stack.setCurrentWidget(self.panel)

    def on_click(self, item):
        dev = self.devices.get(item.data(Qt.ItemDataRole.UserRole))
        if dev and dev.state == UNPAIRED:  # clicking a not-yet-paired device asks for its PIN
            self.panel.pair()

    def closeEvent(self, e):
        self.timer.stop()
        self.panel.bind(None)
        devs = list(self.devices.values())
        for dev in devs:
            dev.close()
        for dev in devs:
            dev.wait_threads()
        self.discovery.close()
        super().closeEvent(e)


def selftest() -> int:
    """Used by CI on the built .exe: build the main window without showing it."""
    import numpy  # noqa: F401  (bundled for audio)
    import soundcard  # noqa: F401
    app = QApplication(sys.argv)
    win = MainWindow()
    app.processEvents()
    win.close()
    (config_dir() / "controller-selftest.txt").write_text("ok", encoding="utf-8")
    print("controller selftest ok")
    return 0


def main():
    if "--selftest" in sys.argv:
        sys.exit(selftest())
    app = QApplication(sys.argv)
    app.setWindowIcon(QIcon(resource_path("assets/control.ico")))
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

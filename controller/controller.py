"""SystemControl Controller: lists agents on the LAN and controls them."""
import base64
import json
import sys
import threading
import time

from PyQt6.QtCore import QObject, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QPixmap
from PyQt6.QtWidgets import (QApplication, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QInputDialog, QLabel, QLineEdit,
                             QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QPushButton, QSizePolicy,
                             QSplitter, QVBoxLayout, QWidget)
from websockets.sync.client import connect
from zeroconf import IPVersion, ServiceBrowser, Zeroconf

from common.protocol import DEFAULT_PORT, MAX_MESSAGE, SERVICE_TYPE, config_dir, load_json, save_json

QUALITY = {  # label -> (fps, jpeg quality, scale)
    "Low (fast)": (6, 40, 0.35),
    "Medium": (8, 55, 0.5),
    "High": (10, 75, 0.8),
}


# ------------------------------------------------------------------ discovery
class Discovery(QObject):
    found = pyqtSignal(dict)
    lost = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.zc = Zeroconf(ip_version=IPVersion.V4Only)
        self.names: dict[str, str] = {}  # mdns name -> "host:port"
        self.browser = ServiceBrowser(self.zc, SERVICE_TYPE, handlers=[self._on_change])

    def _on_change(self, zeroconf, service_type, name, state_change):
        from zeroconf import ServiceStateChange
        if state_change is ServiceStateChange.Removed:
            key = self.names.pop(name, None)
            if key:
                self.lost.emit(key)
            return
        threading.Thread(target=self._resolve, args=(name,), daemon=True).start()

    def _resolve(self, name):
        info = self.zc.get_service_info(SERVICE_TYPE, name, timeout=3000)
        if not info:
            return
        addrs = info.parsed_addresses()
        if not addrs:
            return
        props = {k.decode(): (v or b"").decode() for k, v in info.properties.items()}
        key = f"{addrs[0]}:{info.port}"
        self.names[name] = key
        self.found.emit({"key": key, "host": addrs[0], "port": info.port, "name": props.get("name", name),
                         "os": props.get("os", ""), "id": props.get("id", "")})

    def close(self):
        self.zc.close()


# ------------------------------------------------------------------ connection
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

    def run(self):
        try:
            # proxy=None: LAN traffic must never go through a system proxy
            self.ws = connect(f"ws://{self.host}:{self.port}", max_size=MAX_MESSAGE, open_timeout=5,
                              proxy=None, legacy=True)
            for msg in self.ws:
                if isinstance(msg, bytes):  # screen frame: keep only the newest, never queue up
                    with self._lock:
                        self._latest = msg
                        was_pending, self._pending = self._pending, True
                    if not was_pending:
                        self.frame_ready.emit()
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

    def close(self):
        if self.ws:
            try:
                self.ws.close()
            except Exception:
                pass
        self.wait(1500)


# ------------------------------------------------------------------ UI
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
        if pm is None or pm.isNull() or pm.width() == 0 or pm.height() == 0:
            return None
        ox, oy = (self.width() - pm.width()) / 2, (self.height() - pm.height()) / 2
        x, y = (pos.x() - ox) / pm.width(), (pos.y() - oy) / pm.height()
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


class DevicePanel(QWidget):
    """Controls for the currently selected device."""

    def __init__(self, main):
        super().__init__()
        self.main = main
        self.conn: Connection | None = None
        self.device: dict | None = None
        self.agent_id = ""
        self.authed = False

        self.title = QLabel("Select a device")
        self.title.setStyleSheet("font-size: 18px; font-weight: bold;")
        self.state = QLabel("")
        self.screen = ScreenLabel()
        self.screen.command.connect(lambda c: self.conn and self.authed and self.conn.send(c))
        self.screen.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.screen.setStyleSheet("background:#111; color:#888; border-radius:6px;")
        self.screen.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.screen.setMinimumSize(320, 180)

        self.btn_view = QPushButton("Start screen view")
        self.btn_view.setCheckable(True)
        self.btn_view.toggled.connect(self.toggle_view)
        self.quality = QComboBox()
        self.quality.addItems(QUALITY)
        self.quality.setCurrentText("Medium")
        self.quality.currentTextChanged.connect(lambda _: self.btn_view.isChecked() and self.start_view())
        self.chk_remote = QCheckBox("Remote control (mouse + keyboard)")
        self.chk_remote.toggled.connect(self.toggle_remote)
        b_wall = QPushButton("Change wallpaper")
        b_wall.clicked.connect(self.change_wallpaper)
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
        self.controls = [self.btn_view, self.quality, self.chk_remote, b_wall, b_msg, b_lock, b_sleep, b_restart, b_off]

        row1, row2 = QHBoxLayout(), QHBoxLayout()
        for w in (self.btn_view, self.quality, self.chk_remote):
            row1.addWidget(w)
        row1.addStretch()
        for w in (b_wall, b_msg, b_lock, b_sleep, b_restart, b_off):
            row2.addWidget(w)
        row2.addStretch()
        lay = QVBoxLayout(self)
        for w in (self.title, self.state):
            lay.addWidget(w)
        lay.addLayout(row1)
        lay.addLayout(row2)
        lay.addWidget(self.screen, 1)
        self.set_enabled(False)

    def set_enabled(self, on: bool):
        for w in self.controls:
            w.setEnabled(on)

    # -- connection lifecycle
    def open(self, device: dict):
        self.disconnect_device()
        self.device = device
        self.title.setText(device["name"])
        self.state.setText(f"{device['host']}  •  {device.get('os', '')}  •  connecting...")
        self.conn = Connection(device["host"], device["port"])
        self.conn.message.connect(self.on_message)
        self.conn.frame_ready.connect(self.on_frame)
        self.conn.closed.connect(self.on_closed)
        self.conn.start()

    def disconnect_device(self):
        if self.conn:
            conn, self.conn = self.conn, None
            for s in (conn.message, conn.frame_ready, conn.closed):
                s.disconnect()
            conn.close()
        self.authed = False
        self.chk_remote.setChecked(False)
        self.btn_view.blockSignals(True)
        self.btn_view.setChecked(False)
        self.btn_view.setText("Start screen view")
        self.btn_view.blockSignals(False)
        self.screen.clear()
        self.screen.setText("Screen view will appear here")
        self.set_enabled(False)

    def on_closed(self, err):
        self.authed = False
        self.set_enabled(False)
        self.state.setText("Disconnected" + (f": {err}" if err else ""))

    # -- protocol
    def on_message(self, m: dict):
        t = m.get("type")
        if t == "hello":
            self.agent_id = m.get("id", "")
            token = self.main.tokens.get(self.agent_id)
            if token:
                self.conn.send({"cmd": "auth", "token": token})
            else:
                self.ask_pin()
        elif t in ("auth_ok", "paired"):
            if t == "paired":
                self.main.tokens[self.agent_id] = m["token"]
                self.main.save_tokens()
            self.authed = True
            self.state.setText(f"{self.device['host']}  •  {m['info'].get('os', '')}  •  connected")
            self.set_enabled(True)
        elif t == "auth_failed":
            reason = m.get("reason", "")
            if reason == "Not paired":  # stored token no longer valid (agent reset)
                self.main.tokens.pop(self.agent_id, None)
                self.main.save_tokens()
                self.ask_pin()
            else:
                self.state.setText(f"Authentication failed: {reason}")
                if "PIN" in reason:
                    self.ask_pin("Wrong PIN, try again:")
        elif t == "result":
            self.main.statusBar().showMessage(
                f"{m.get('cmd')}: {m.get('detail')}" if m.get("ok") else f"{m.get('cmd')} failed: {m.get('detail')}", 8000)
            if not m.get("ok") and m.get("cmd") == "screen_start":
                self.btn_view.setChecked(False)

    def ask_pin(self, prompt="Enter the PIN shown on the remote PC:"):
        pin, ok = QInputDialog.getText(self, "Pair with " + self.device["name"], prompt, QLineEdit.EchoMode.Normal)
        if ok and pin.strip():
            self.conn.send({"cmd": "pair", "pin": pin.strip(), "name": "controller"})
        else:
            self.state.setText("Not paired (PIN needed). Select the device again to retry.")

    # -- commands
    def toggle_view(self, on: bool):
        self.btn_view.setText("Stop screen view" if on else "Start screen view")
        if on:
            self.start_view()
        else:
            self.conn and self.conn.send({"cmd": "screen_stop"})

    def toggle_remote(self, on: bool):
        self.screen.set_remote(on)
        if on and not self.btn_view.isChecked():
            self.btn_view.setChecked(True)  # you need to see the screen to control it
        self.main.statusBar().showMessage(
            "Remote control ON: your mouse and keys now go to the remote PC" if on else "Remote control off", 6000)

    def start_view(self):
        fps, quality, scale = QUALITY[self.quality.currentText()]
        self.conn.send({"cmd": "screen_start", "fps": fps, "quality": quality, "scale": scale})

    def on_frame(self):
        if not self.conn:
            return
        data = self.conn.take_frame()
        pm = QPixmap()
        if data and pm.loadFromData(data):
            self.screen.setPixmap(pm.scaled(self.screen.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                            Qt.TransformationMode.SmoothTransformation))

    def simple(self, cmd, confirm=False):
        if confirm and QMessageBox.question(self, "Confirm", f"{cmd.title()} {self.device['name']}?") != QMessageBox.StandardButton.Yes:
            return
        self.conn.send({"cmd": cmd})

    def change_wallpaper(self):
        path, _ = QFileDialog.getOpenFileName(self, "Choose wallpaper", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)")
        if not path:
            return
        with open(path, "rb") as f:
            raw = f.read()
        if len(raw) > 30 * 1024 * 1024:
            QMessageBox.warning(self, "Too large", "Please choose an image under 30 MB.")
            return
        self.conn.send({"cmd": "set_wallpaper", "name": path, "data": base64.b64encode(raw).decode()})
        self.main.statusBar().showMessage("Uploading wallpaper...", 5000)

    def send_message(self):
        text, ok = QInputDialog.getText(self, "Send message", "Message to show on the remote PC:")
        if ok and text.strip():
            self.conn.send({"cmd": "message", "text": text.strip()})


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("SystemControl")
        self.resize(1100, 700)
        self.tokens_path = config_dir() / "controller.json"
        self.tokens: dict = load_json(self.tokens_path, {})
        self.devices: dict[str, dict] = {}

        self.list = QListWidget()
        self.list.currentItemChanged.connect(self.on_select)
        add = QPushButton("Add by IP...")
        add.clicked.connect(self.add_manual)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.addWidget(QLabel("Devices on your network"))
        ll.addWidget(self.list, 1)
        ll.addWidget(add)
        self.panel = DevicePanel(self)
        split = QSplitter()
        split.addWidget(left)
        split.addWidget(self.panel)
        split.setStretchFactor(1, 1)
        split.setSizes([260, 840])
        self.setCentralWidget(split)
        self.statusBar().showMessage("Searching for devices...")

        self.discovery = Discovery()
        self.discovery.found.connect(self.add_device)
        self.discovery.lost.connect(self.remove_device)

    def save_tokens(self):
        save_json(self.tokens_path, self.tokens)

    def add_device(self, dev: dict):
        key = dev["key"]
        if key in self.devices:
            self.devices[key].update(dev)
            return
        self.devices[key] = dev
        item = QListWidgetItem(f"{dev['name']}\n{dev['host']}  •  {dev.get('os', '')}")
        item.setData(Qt.ItemDataRole.UserRole, key)
        self.list.addItem(item)
        self.statusBar().showMessage(f"{len(self.devices)} device(s) found")

    def remove_device(self, key: str):
        self.devices.pop(key, None)
        for i in range(self.list.count()):
            if self.list.item(i).data(Qt.ItemDataRole.UserRole) == key:
                self.list.takeItem(i)
                break

    def add_manual(self):
        text, ok = QInputDialog.getText(self, "Add device", "IP address (optionally ip:port):")
        if not ok or not text.strip():
            return
        host, _, port = text.strip().partition(":")
        port = int(port) if port.isdigit() else DEFAULT_PORT
        self.add_device({"key": f"{host}:{port}", "host": host, "port": port, "name": host, "os": "manual", "id": ""})

    def on_select(self, item, _prev):
        if item:
            self.panel.open(self.devices[item.data(Qt.ItemDataRole.UserRole)])

    def closeEvent(self, e):
        self.panel.disconnect_device()
        self.discovery.close()
        super().closeEvent(e)


def main():
    app = QApplication(sys.argv)
    win = MainWindow()
    win.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()

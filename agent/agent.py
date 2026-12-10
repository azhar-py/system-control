"""SystemControl Agent: runs on every PC you want to manage.

- advertises itself on the LAN (mDNS) so the Controller can list it
- pairs with a controller using a PIN, then trusts it with a token
- streams the screen and executes commands (wallpaper, lock, power, message)
"""
import argparse
import asyncio
import base64
import binascii
import hashlib
import hmac
import io
import json
import logging
import platform
import queue
import secrets
import socket
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import websockets
from PIL import Image
from zeroconf import IPVersion, ServiceInfo
from zeroconf.asyncio import AsyncZeroconf

from common.audio import FRAME_SCREEN, FRAME_VOICE, SOURCE_FRAME, AudioError, Capture, Player
from common.protocol import (DEFAULT_PORT, MAX_MESSAGE, SERVICE_TYPE, VERSION, config_dir, load_json,
                             local_ip, save_json)

from .actions import Actions, set_autostart
from .inputctl import InputController
from .screen import capture_jpeg

log = logging.getLogger("agent")

MAX_FAILS = 5
LOCKOUT_SECONDS = 60
MAX_FAILS_ALL = 15  # wrong PINs from all addresses together within LOCKOUT_SECONDS before pairing pauses
MAX_WALLPAPER_BYTES = 40 * 1024 * 1024


class Agent:
    def __init__(self, port: int = DEFAULT_PORT, dry_run: bool = False, allow_input: bool = True,
                 allow_audio: bool = True):
        self.port = port
        self.cfg_path = config_dir() / "agent.json"
        self.cfg = load_json(self.cfg_path, {})
        changed = False
        if "id" not in self.cfg:
            self.cfg["id"] = str(uuid.uuid4())
            changed = True
        if "pin" not in self.cfg:
            self.cfg["pin"] = f"{secrets.randbelow(10**6):06d}"
            changed = True
        self.cfg.setdefault("tokens", [])
        self.cfg.setdefault("allow_mic", True)
        self.allow_audio = allow_audio
        if changed:
            save_json(self.cfg_path, self.cfg)
        self.name = socket.gethostname()
        self.actions = Actions(dry_run=dry_run, log=log.info)
        self.input = InputController(dry_run=dry_run, log=log.info, enabled=allow_input)
        self.capture_pool = ThreadPoolExecutor(max_workers=1)
        self.failures: dict[str, tuple[int, float]] = {}  # ip -> (count, locked_until)
        self.recent_fails: list[float] = []  # times of wrong PINs from any address (stops guessing from many IPs)
        self.azc = None
        self._ip = ""
        self.loop = None
        self.events: queue.Queue = queue.Queue()  # consumed by the UI: ("log", time, text) / ("sessions", [..])
        self.notify_cb = None  # set by the UI: callable(title, text) -> Windows notification
        self.sessions: dict[int, dict] = {}  # id(ws) -> {"ws", "ip", "name", "input"}
        self._saved_fp = self._fp(self.cfg)  # fingerprint of pin+tokens as last written by us
        self.alerts: list = []  # recent security alerts (also sent to connected controllers)

    # ---------------------------------------------------------------- events / notifications
    def emit(self, text: str, notify: bool = False, title: str = "SystemControl Agent") -> None:
        log.info(text)
        self.events.put(("log", time.strftime("%H:%M:%S"), text))
        if notify and self.notify_cb:
            try:
                self.notify_cb(title, text)
            except Exception:
                log.exception("notification failed")

    def _publish_sessions(self) -> None:
        self.events.put(("sessions", [f"{s['name']}  ({s['ip']})" for s in self.sessions.values()]))

    def save_cfg(self) -> None:
        save_json(self.cfg_path, self.cfg)
        self._saved_fp = self._fp(self.cfg)

    def reset_pairing(self) -> None:
        """New PIN, forget every paired controller and disconnect them."""
        self.cfg["pin"] = f"{secrets.randbelow(10**6):06d}"
        self.cfg["tokens"] = []
        self.save_cfg()
        if self.loop:
            asyncio.run_coroutine_threadsafe(self._kick_all(), self.loop)
        self.events.put(("pin", self.pin))
        self.emit("Pairing reset: new PIN created, controllers must pair again", notify=True)

    async def _kick_all(self):
        for sess in list(self.sessions.values()):
            try:
                await sess["ws"].close(code=1008, reason="pairing reset")
            except Exception:
                pass

    # ---------------------------------------------------------------- security alerts
    @staticmethod
    def _fp(cfg: dict) -> str:
        """Fingerprint of the sensitive parts of the config (PIN + trust tokens)."""
        raw = json.dumps({"pin": cfg.get("pin"), "tokens": sorted(cfg.get("tokens", []))}, sort_keys=True)
        return hashlib.sha256(raw.encode()).hexdigest()

    def security_alert(self, text: str, kind: str = "warning", notify: bool = True) -> None:
        """Flag suspicious use of the agent itself, and tell every connected controller."""
        stamp = time.strftime("%H:%M:%S")
        self.alerts.insert(0, (stamp, kind, text))
        del self.alerts[200:]
        self.emit(f"⚠ SECURITY: {text}", notify=notify, title="SystemControl security alert")
        if self.loop:
            try:
                asyncio.run_coroutine_threadsafe(self._broadcast_alert(kind, text, stamp), self.loop)
            except Exception:
                log.exception("could not broadcast security alert")

    async def _broadcast_alert(self, kind: str, text: str, stamp: str) -> None:
        msg = json.dumps({"type": "alert", "kind": kind, "text": text, "agent": self.name, "time": stamp})
        for sess in list(self.sessions.values()):
            try:
                await sess["ws"].send(msg)
            except Exception:
                pass

    def _config_changed_on_disk(self):
        """Return the on-disk config if its PIN/tokens differ from what we last wrote, else None."""
        disk = load_json(self.cfg_path, None)
        if not isinstance(disk, dict):
            return None
        return disk if self._fp(disk) != self._saved_fp else None

    async def _watch_config(self):
        """Detect edits to the trust file made outside the app (e.g. a planted backdoor token)."""
        while True:
            await asyncio.sleep(15)
            try:
                disk = self._config_changed_on_disk()
                if disk is None:
                    continue
                added = set(disk.get("tokens", [])) - set(self.cfg.get("tokens", []))
                pin_changed = disk.get("pin") != self.cfg.get("pin")
                self.cfg = disk  # reflect reality so the agent and the file agree
                self._saved_fp = self._fp(disk)
                if added:
                    self.security_alert("Trust file changed outside the app: a new controller key was added. "
                                        "If this was not you, reset the PIN now.", kind="tamper")
                elif pin_changed:
                    self.security_alert("The PIN was changed outside the app.", kind="tamper")
                else:
                    self.security_alert("The trust file was changed outside the app.", kind="tamper")
            except Exception:
                log.exception("config watch failed")

    # ---------------------------------------------------------------- audio
    def set_allow_mic(self, allowed: bool) -> None:
        self.cfg["allow_mic"] = bool(allowed)
        self.save_cfg()
        if not allowed:  # cut off anyone currently listening
            for sess in list(self.sessions.values()):
                cap = sess["audio"].pop("mic", None)
                if cap:
                    cap.stop()
        self.emit("Microphone listening is " + ("allowed" if allowed else "turned off"))

    def _audio_sender(self, ws, frame_type: int):
        """Callback for a capture thread: send a chunk to the controller, dropping it if the network is behind."""
        pending = [0]
        prefix = bytes([frame_type])

        def done(_):
            pending[0] -= 1

        def send(chunk: bytes):
            if pending[0] > 8 or self.loop is None:
                return
            pending[0] += 1
            asyncio.run_coroutine_threadsafe(ws.send(prefix + chunk), self.loop).add_done_callback(done)
        return send

    async def _audio_start(self, ws, source: str, sess: dict) -> str:
        if not self.allow_audio:
            raise ValueError("audio is disabled on this PC (--no-audio)")
        if source not in SOURCE_FRAME:
            raise ValueError("unknown audio source")
        if source == "mic" and not self.cfg.get("allow_mic", True):
            raise ValueError("listening to the microphone is turned off on this PC")
        old = sess["audio"].pop(source, None)
        if old:
            old.stop()
        cap = Capture(source, self._audio_sender(ws, SOURCE_FRAME[source]))
        try:
            await asyncio.get_running_loop().run_in_executor(None, cap.open)
        except AudioError as e:
            raise ValueError(f"cannot open the {'sound' if source == 'system' else 'microphone'}: {e}")
        sess["audio"][source] = cap
        what = "sound (e.g. YouTube)" if source == "system" else "microphone"
        self.emit(f"{sess['name']} is listening to this PC's {what}", notify=True)
        return f"listening to PC {what}"

    async def _voice_start(self, sess: dict) -> str:
        if not self.allow_audio:
            raise ValueError("audio is disabled on this PC (--no-audio)")
        if sess["voice"]:
            sess["voice"].stop()
        player = Player(FRAME_VOICE)
        try:
            await asyncio.get_running_loop().run_in_executor(None, player.open)
        except AudioError as e:
            raise ValueError(f"cannot play on this PC's speakers: {e}")
        sess["voice"] = player
        self.emit(f"{sess['name']} is speaking to this PC", notify=True)
        return "voice channel open"

    def _stop_audio(self, sess: dict) -> None:
        for cap in sess["audio"].values():
            cap.stop()
        sess["audio"].clear()
        if sess["voice"]:
            sess["voice"].stop()
            sess["voice"] = None

    # ---------------------------------------------------------------- info
    @property
    def pin(self) -> str:
        return self.cfg["pin"]

    def info(self) -> dict:
        return {"id": self.cfg["id"], "name": self.name, "os": f"{platform.system()} {platform.release()}",
                "version": VERSION}

    # ---------------------------------------------------------------- auth
    def _prune_failures(self) -> None:
        now = time.monotonic()
        self.recent_fails = [t for t in self.recent_fails if now - t < LOCKOUT_SECONDS]
        for ip, (_, until) in list(self.failures.items()):
            if now >= until:  # quiet for a full lockout period: forget this address
                del self.failures[ip]

    def _locked(self, ip: str, pairing: bool = False) -> bool:
        self._prune_failures()
        if pairing and len(self.recent_fails) >= MAX_FAILS_ALL:  # paired controllers still get in
            return True
        count, until = self.failures.get(ip, (0, 0.0))
        return count >= MAX_FAILS and time.monotonic() < until

    def _record_failure(self, ip: str) -> None:
        self._prune_failures()
        self.recent_fails.append(time.monotonic())
        if len(self.recent_fails) == MAX_FAILS_ALL:
            self.security_alert(f"{MAX_FAILS_ALL} wrong PIN attempts in a minute from different addresses - "
                                f"pairing is paused for a minute.", kind="bruteforce")
        count, until = self.failures.get(ip, (0, 0.0))
        if time.monotonic() >= until and count >= MAX_FAILS:
            count = 0
        count += 1
        self.failures[ip] = (count, time.monotonic() + LOCKOUT_SECONDS)
        log.warning("failed auth from %s (%d/%d)", ip, count, MAX_FAILS)
        if count >= MAX_FAILS:
            self.security_alert(f"{ip} was locked out after {count} wrong PIN attempts - someone may be "
                                f"trying to break in.", kind="bruteforce")
        elif count == 3:
            self.security_alert(f"{count} wrong PIN attempts from {ip}.", kind="bruteforce")

    def _token_ok(self, token: str) -> bool:
        ok = False
        for t in self.cfg["tokens"]:  # compare against all, no early exit
            ok |= hmac.compare_digest(t, token)
        return ok

    async def _authenticate(self, ws, ip: str, data: dict):
        """Returns (controller name, token) when authenticated, else None."""
        cmd = data.get("cmd")
        if cmd not in ("auth", "pair"):
            await ws.send(json.dumps({"type": "auth_required"}))
            return None
        if self._locked(ip, pairing=cmd == "pair"):
            await ws.send(json.dumps({"type": "auth_failed", "reason": "Too many attempts, try again in a minute"}))
            return None
        if cmd == "auth":
            token = str(data.get("token", ""))
            if token and self._token_ok(token):
                await ws.send(json.dumps({"type": "auth_ok", "info": self.info()}))
                return str(data.get("name") or ip)[:60], token
            await ws.send(json.dumps({"type": "auth_failed", "reason": "Not paired"}))
            return None
        # cmd == "pair"
        if hmac.compare_digest(str(data.get("pin", "")), self.pin):
            token = secrets.token_urlsafe(32)
            self.cfg["tokens"].append(token)
            # A PIN works only once: anyone who saw it can't use it later to pair another controller.
            self.cfg["pin"] = f"{secrets.randbelow(10**6):06d}"
            self.save_cfg()  # not save_json: the tamper watch must know this change was ours
            self.events.put(("pin", self.pin))
            self.failures.pop(ip, None)
            name = str(data.get("name") or ip)[:60]
            self.emit(f"Paired with new controller: {name} ({ip})", notify=True)
            self.security_alert(f"A new controller '{name}' ({ip}) just paired with this PC.",
                                kind="new_pair", notify=False)
            await ws.send(json.dumps({"type": "paired", "token": token, "info": self.info()}))
            return name, token
        self._record_failure(ip)
        self.emit(f"Wrong PIN attempt from {ip}", notify=True)
        await ws.send(json.dumps({"type": "auth_failed", "reason": "Wrong PIN"}))
        return None

    # ---------------------------------------------------------------- connection
    async def handler(self, ws):
        ip = ws.remote_address[0] if ws.remote_address else "?"
        log.info("connection from %s", ip)
        stream_task = None
        sess = None
        try:
            await ws.send(json.dumps({"type": "hello", **self.info()}))
            async for raw in ws:
                if isinstance(raw, bytes):
                    if sess and sess["voice"] and raw[:1] == bytes([FRAME_VOICE]):
                        sess["voice"].feed(raw[1:])  # controller's voice -> this PC's speakers
                    continue
                try:
                    data = json.loads(raw)
                    if not isinstance(data, dict):
                        raise ValueError
                except ValueError:
                    continue
                if sess is None:
                    auth = await self._authenticate(ws, ip, data)
                    if auth is not None:
                        name, token = auth
                        sess = {"ws": ws, "ip": ip, "name": name, "token": token, "input": False, "audio": {},
                                "voice": None}
                        self.sessions[id(ws)] = sess
                        self.emit(f"Controller connected: {name} ({ip})", notify=True)
                        self._publish_sessions()
                    continue
                stream_task = await self._command(ws, data, stream_task, sess)
        except websockets.ConnectionClosed:
            pass
        finally:
            if stream_task:
                stream_task.cancel()
            if sess:
                self._stop_audio(sess)
                self.sessions.pop(id(ws), None)
                self.emit(f"Controller disconnected: {sess['name']} ({ip})", notify=True)
                self._publish_sessions()
            log.info("disconnected %s", ip)

    async def _reply(self, ws, cmd, ok=True, detail="", **extra):
        await ws.send(json.dumps({"type": "result", "cmd": cmd, "ok": ok, "detail": detail, **extra}))

    async def _command(self, ws, data: dict, stream_task, sess: dict):
        cmd = data.get("cmd")
        who = sess["name"]
        try:
            if cmd == "info":
                await ws.send(json.dumps({"type": "info", "info": self.info()}))
            elif cmd == "screen_start":
                if stream_task:
                    stream_task.cancel()
                fps = min(max(int(data.get("fps", 8)), 1), 30)
                quality = min(max(int(data.get("quality", 55)), 20), 95)
                scale = min(max(float(data.get("scale", 0.5)), 0.1), 1.0)
                stream_task = asyncio.create_task(self._stream(ws, fps, quality, scale))
                self.emit(f"{who} is viewing this screen", notify=True)
            elif cmd == "screen_stop":
                if stream_task:
                    stream_task.cancel()
                    stream_task = None
                    self.emit(f"{who} stopped viewing this screen")
            elif cmd in ("mouse", "key", "type"):  # high frequency: no reply on success
                if cmd == "mouse":
                    self.input.mouse(data)
                elif cmd == "key":
                    self.input.key(data)
                else:
                    self.input.type_text(data.get("text", ""))
                if not sess["input"]:
                    sess["input"] = True
                    self.emit(f"{who} is controlling this PC (mouse/keyboard)", notify=True)
            elif cmd == "unpair":  # the controller removes this PC: forget its token and disconnect
                if sess["token"] in self.cfg["tokens"]:
                    self.cfg["tokens"].remove(sess["token"])
                    self.save_cfg()
                self.emit(f"{who} unlinked itself from this PC", notify=True)
                await self._reply(ws, cmd, detail="unlinked")
                await ws.close(code=1000, reason="unlinked")
            elif cmd == "audio_start":
                detail = await self._audio_start(ws, str(data.get("source")), sess)
                await self._reply(ws, cmd, detail=detail)
            elif cmd == "audio_stop":
                cap = sess["audio"].pop(str(data.get("source")), None)
                if cap:
                    cap.stop()
                    self.emit(f"{who} stopped listening")
            elif cmd == "voice_start":
                await self._reply(ws, cmd, detail=await self._voice_start(sess))
            elif cmd == "voice_stop":
                player, sess["voice"] = sess["voice"], None
                if player:
                    player.stop()
                    self.emit(f"{who} stopped speaking")
                    await self._reply(ws, cmd, detail=f"voice closed ({player.received_bytes // 1024} KB received)")
            elif cmd == "set_wallpaper":
                await self._wallpaper(data)
                self.emit(f"Wallpaper changed by {who}", notify=True)
                await self._reply(ws, cmd, detail="Wallpaper changed")
            elif cmd == "message":
                text = str(data.get("text", ""))[:500]
                if not text:
                    raise ValueError("empty message")
                self.emit(f"Message from {who}: {text}")
                self.actions.message(text)
                await self._reply(ws, cmd, detail="Message shown")
            elif cmd in ("lock", "shutdown", "restart", "sleep"):
                self.emit(f"{who} requested: {cmd}", notify=True)
                await self._reply(ws, cmd, detail=f"{cmd} requested")  # reply first: the PC may go down
                getattr(self.actions, cmd)()
            else:
                await self._reply(ws, str(cmd), ok=False, detail="Unknown command")
        except websockets.ConnectionClosed:
            raise
        except Exception as e:  # report to controller instead of dropping the connection
            log.exception("command %s failed", cmd)
            extra = {"source": str(data.get("source"))} if cmd == "audio_start" else {}
            await self._reply(ws, str(cmd), ok=False, detail=str(e), **extra)
        return stream_task

    async def _stream(self, ws, fps, quality, scale):
        loop = asyncio.get_running_loop()
        interval = 1 / fps
        try:
            while True:
                t0 = time.monotonic()
                frame = await loop.run_in_executor(self.capture_pool, capture_jpeg, quality, scale)
                await ws.send(bytes([FRAME_SCREEN]) + frame)
                await asyncio.sleep(max(0.0, interval - (time.monotonic() - t0)))
        except asyncio.CancelledError:
            raise
        except websockets.ConnectionClosed:
            pass
        except Exception as e:
            log.exception("screen capture failed")
            try:
                await self._reply(ws, "screen_start", ok=False, detail=f"Screen capture failed: {e}")
            except websockets.ConnectionClosed:
                pass

    async def _wallpaper(self, data: dict):
        try:
            raw = base64.b64decode(data.get("data", ""), validate=True)
        except (binascii.Error, ValueError):
            raise ValueError("invalid image data")
        if not raw or len(raw) > MAX_WALLPAPER_BYTES:
            raise ValueError("image missing or too large")
        loop = asyncio.get_running_loop()
        out = config_dir() / "wallpapers"
        out.mkdir(exist_ok=True)
        path = out / f"{uuid.uuid4().hex}.jpg"

        def convert():  # validates it is a real image and normalises to JPEG
            img = Image.open(io.BytesIO(raw))
            img.convert("RGB").save(path, "JPEG", quality=95)

        await loop.run_in_executor(None, convert)
        self.actions.set_wallpaper(str(path))
        for old in sorted(out.glob("*.jpg"), key=lambda p: p.stat().st_mtime)[:-5]:
            old.unlink(missing_ok=True)  # keep only the latest few

    # ---------------------------------------------------------------- discovery + run
    def _service_info(self, ip: str) -> ServiceInfo:
        host = self.name.replace(".", "-")
        return ServiceInfo(
            SERVICE_TYPE,
            f"{host}-{self.cfg['id'][:6]}.{SERVICE_TYPE}",
            addresses=[socket.inet_aton(ip)],
            port=self.port,
            properties={"id": self.cfg["id"], "name": self.name, "os": platform.system(), "v": VERSION},
            server=f"{host}.local.",
        )

    async def _advertise(self):
        self._ip = local_ip()
        self.azc = AsyncZeroconf(ip_version=IPVersion.V4Only)
        await self.azc.async_register_service(self._service_info(self._ip))
        log.info("advertising %s on %s:%d", self.name, self._ip, self.port)

    async def _watch_network(self):
        """After a reboot the WiFi may connect late, or the PC may get a new address: re-announce when it changes."""
        while True:
            await asyncio.sleep(10)
            try:
                ip = local_ip()
                if ip != self._ip:
                    await self.azc.async_update_service(self._service_info(ip))
                    log.info("network address changed %s -> %s, re-advertised", self._ip, ip)
                    self._ip = ip
            except Exception:
                log.exception("could not re-advertise")

    async def run(self):
        self.loop = asyncio.get_running_loop()
        async with websockets.serve(self.handler, "0.0.0.0", self.port, max_size=MAX_MESSAGE):
            await self._advertise()
            self.emit(f"Agent started: visible on the network as '{self.name}'")
            watcher = asyncio.create_task(self._watch_network())
            cfg_watch = asyncio.create_task(self._watch_config())
            try:
                await asyncio.Future()
            finally:
                watcher.cancel()
                cfg_watch.cancel()
                await self.azc.async_close()


def _setup_logging():
    handlers = [logging.FileHandler(config_dir() / "agent.log", encoding="utf-8")]
    if sys.stderr is not None:  # windowless .exe has no console
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)


def _selftest() -> int:
    """Used by CI on the built .exe: checks every dependency was bundled and the window can open."""
    lines, ok = [], True
    for mod in ("websockets", "zeroconf", "mss", "PIL", "pynput.mouse", "pynput.keyboard", "pystray", "tkinter", "numpy", "soundcard"):
        try:
            __import__(mod)
            lines.append(f"ok   {mod}")
        except Exception as e:
            ok = False
            lines.append(f"FAIL {mod}: {e}")
    try:
        import tkinter
        root = tkinter.Tk()
        root.destroy()
        lines.append("ok   tk window")
        from .screen import capture_jpeg
        lines.append(f"ok   screen capture ({len(capture_jpeg())} bytes)")
    except Exception as e:
        ok = False
        lines.append(f"FAIL gui/screen: {e}")
    text = "\n".join(lines)
    (config_dir() / "selftest.txt").write_text(text, encoding="utf-8")
    print(text)
    return 0 if ok else 1


def main():
    p = argparse.ArgumentParser(description="SystemControl Agent")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--dry-run", action="store_true", help="log power/wallpaper actions instead of doing them")
    p.add_argument("--background", action="store_true", help="start hidden in the system tray")
    p.add_argument("--no-gui", action="store_true", help="headless: no window, no tray")
    p.add_argument("--no-input", action="store_true", help="refuse remote mouse/keyboard control")
    p.add_argument("--no-audio", action="store_true", help="refuse listening to sound/microphone and playing voice")
    p.add_argument("--install-startup", action="store_true", help="run the agent at Windows login")
    p.add_argument("--remove-startup", action="store_true")
    p.add_argument("--selftest", action="store_true", help=argparse.SUPPRESS)
    args = p.parse_args()
    _setup_logging()

    if args.selftest:
        sys.exit(_selftest())
    if args.install_startup or args.remove_startup:
        set_autostart(args.install_startup)
        print("Startup entry", "added" if args.install_startup else "removed")
        return

    if sys.platform == "win32":  # make mouse coordinates match real pixels on scaled (125%/150%) displays
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except Exception:
            pass

    agent = Agent(port=args.port, dry_run=args.dry_run, allow_input=not args.no_input, allow_audio=not args.no_audio)
    print(f"\n  SystemControl Agent '{agent.name}'  |  pairing PIN: {agent.pin}\n", flush=True)

    ui = None
    if not args.no_gui:
        try:
            from .ui import AgentUI
            ui = AgentUI(agent, start_hidden=args.background)
        except Exception:
            log.exception("could not start the agent window; running headless")

    def serve():
        try:
            asyncio.run(agent.run())
        except Exception as e:
            log.exception("agent stopped")
            agent.events.put(("fatal", f"The agent could not run: {e}\n\nIs another copy already running?"))

    if ui:
        threading.Thread(target=serve, daemon=True).start()
        ui.run()
    else:
        try:
            serve()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

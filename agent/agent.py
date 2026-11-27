"""SystemControl Agent: runs on every PC you want to manage.

- advertises itself on the LAN (mDNS) so the Controller can list it
- pairs with a controller using a PIN, then trusts it with a token
- streams the screen and executes commands (wallpaper, lock, power, message)
"""
import argparse
import asyncio
import base64
import binascii
import hmac
import io
import json
import logging
import platform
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

from common.protocol import (DEFAULT_PORT, MAX_MESSAGE, SERVICE_TYPE, VERSION, config_dir, load_json,
                             local_ip, save_json)

from .actions import Actions, set_autostart
from .inputctl import InputController
from .screen import capture_jpeg

log = logging.getLogger("agent")

MAX_FAILS = 5
LOCKOUT_SECONDS = 60
MAX_WALLPAPER_BYTES = 40 * 1024 * 1024


class Agent:
    def __init__(self, port: int = DEFAULT_PORT, dry_run: bool = False, allow_input: bool = True):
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
        if changed:
            save_json(self.cfg_path, self.cfg)
        self.name = socket.gethostname()
        self.actions = Actions(dry_run=dry_run, log=log.info)
        self.input = InputController(dry_run=dry_run, log=log.info, enabled=allow_input)
        self.capture_pool = ThreadPoolExecutor(max_workers=1)
        self.failures: dict[str, tuple[int, float]] = {}  # ip -> (count, locked_until)
        self.azc = None

    # ---------------------------------------------------------------- info
    @property
    def pin(self) -> str:
        return self.cfg["pin"]

    def info(self) -> dict:
        return {"id": self.cfg["id"], "name": self.name, "os": f"{platform.system()} {platform.release()}",
                "version": VERSION}

    # ---------------------------------------------------------------- auth
    def _locked(self, ip: str) -> bool:
        count, until = self.failures.get(ip, (0, 0.0))
        return count >= MAX_FAILS and time.monotonic() < until

    def _record_failure(self, ip: str) -> None:
        count, until = self.failures.get(ip, (0, 0.0))
        if time.monotonic() >= until and count >= MAX_FAILS:
            count = 0
        count += 1
        self.failures[ip] = (count, time.monotonic() + LOCKOUT_SECONDS)
        log.warning("failed auth from %s (%d/%d)", ip, count, MAX_FAILS)

    def _token_ok(self, token: str) -> bool:
        ok = False
        for t in self.cfg["tokens"]:  # compare against all, no early exit
            ok |= hmac.compare_digest(t, token)
        return ok

    async def _authenticate(self, ws, ip: str, data: dict) -> bool:
        cmd = data.get("cmd")
        if cmd not in ("auth", "pair"):
            await ws.send(json.dumps({"type": "auth_required"}))
            return False
        if self._locked(ip):
            await ws.send(json.dumps({"type": "auth_failed", "reason": "Too many attempts, try again in a minute"}))
            return False
        if cmd == "auth":
            token = str(data.get("token", ""))
            if token and self._token_ok(token):
                await ws.send(json.dumps({"type": "auth_ok", "info": self.info()}))
                return True
            await ws.send(json.dumps({"type": "auth_failed", "reason": "Not paired"}))
            return False
        # cmd == "pair"
        if hmac.compare_digest(str(data.get("pin", "")), self.pin):
            token = secrets.token_urlsafe(32)
            self.cfg["tokens"].append(token)
            save_json(self.cfg_path, self.cfg)
            self.failures.pop(ip, None)
            log.info("paired new controller %s (%s)", data.get("name", "?"), ip)
            await ws.send(json.dumps({"type": "paired", "token": token, "info": self.info()}))
            return True
        self._record_failure(ip)
        await ws.send(json.dumps({"type": "auth_failed", "reason": "Wrong PIN"}))
        return False

    # ---------------------------------------------------------------- connection
    async def handler(self, ws):
        ip = ws.remote_address[0] if ws.remote_address else "?"
        log.info("connection from %s", ip)
        stream_task = None
        authed = False
        try:
            await ws.send(json.dumps({"type": "hello", **self.info()}))
            async for raw in ws:
                if isinstance(raw, bytes):
                    continue
                try:
                    data = json.loads(raw)
                    if not isinstance(data, dict):
                        raise ValueError
                except ValueError:
                    continue
                if not authed:
                    authed = await self._authenticate(ws, ip, data)
                    continue
                stream_task = await self._command(ws, data, stream_task)
        except websockets.ConnectionClosed:
            pass
        finally:
            if stream_task:
                stream_task.cancel()
            log.info("disconnected %s", ip)

    async def _reply(self, ws, cmd, ok=True, detail=""):
        await ws.send(json.dumps({"type": "result", "cmd": cmd, "ok": ok, "detail": detail}))

    async def _command(self, ws, data: dict, stream_task):
        cmd = data.get("cmd")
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
            elif cmd == "screen_stop":
                if stream_task:
                    stream_task.cancel()
                    stream_task = None
            elif cmd == "mouse":  # high frequency: no reply on success
                self.input.mouse(data)
            elif cmd == "key":
                self.input.key(data)
            elif cmd == "type":
                self.input.type_text(data.get("text", ""))
            elif cmd == "set_wallpaper":
                await self._wallpaper(data)
                await self._reply(ws, cmd, detail="Wallpaper changed")
            elif cmd == "message":
                text = str(data.get("text", ""))[:500]
                if not text:
                    raise ValueError("empty message")
                self.actions.message(text)
                await self._reply(ws, cmd, detail="Message shown")
            elif cmd in ("lock", "shutdown", "restart", "sleep"):
                await self._reply(ws, cmd, detail=f"{cmd} requested")  # reply first: the PC may go down
                getattr(self.actions, cmd)()
            else:
                await self._reply(ws, str(cmd), ok=False, detail="Unknown command")
        except websockets.ConnectionClosed:
            raise
        except Exception as e:  # report to controller instead of dropping the connection
            log.exception("command %s failed", cmd)
            await self._reply(ws, str(cmd), ok=False, detail=str(e))
        return stream_task

    async def _stream(self, ws, fps, quality, scale):
        loop = asyncio.get_running_loop()
        interval = 1 / fps
        try:
            while True:
                t0 = time.monotonic()
                frame = await loop.run_in_executor(self.capture_pool, capture_jpeg, quality, scale)
                await ws.send(frame)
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
    async def _advertise(self):
        ip = local_ip()
        host = self.name.replace(".", "-")
        info = ServiceInfo(
            SERVICE_TYPE,
            f"{host}-{self.cfg['id'][:6]}.{SERVICE_TYPE}",
            addresses=[socket.inet_aton(ip)],
            port=self.port,
            properties={"id": self.cfg["id"], "name": self.name, "os": platform.system(), "v": VERSION},
            server=f"{host}.local.",
        )
        self.azc = AsyncZeroconf(ip_version=IPVersion.V4Only)
        await self.azc.async_register_service(info)
        log.info("advertising %s on %s:%d", self.name, ip, self.port)

    async def run(self):
        async with websockets.serve(self.handler, "0.0.0.0", self.port, max_size=MAX_MESSAGE):
            await self._advertise()
            try:
                await asyncio.Future()
            finally:
                await self.azc.async_close()


def _show_pin_window(pin: str, name: str):
    """Small window so the PIN is visible even when running as a windowless .exe."""
    try:
        import os
        import tkinter as tk
    except ImportError:
        return

    def build():
        root = tk.Tk()
        root.title("SystemControl Agent")
        root.geometry("320x190")
        tk.Label(root, text=f"Agent running on {name}", font=("Segoe UI", 11)).pack(pady=(14, 2))
        tk.Label(root, text="Pairing PIN", font=("Segoe UI", 9)).pack()
        tk.Label(root, text=pin, font=("Consolas", 30, "bold")).pack()
        tk.Label(root, text="Closing this window keeps the agent running.", font=("Segoe UI", 8)).pack(pady=4)
        tk.Button(root, text="Quit agent", command=lambda: os._exit(0)).pack()
        root.protocol("WM_DELETE_WINDOW", root.iconify)
        root.mainloop()

    threading.Thread(target=build, daemon=True).start()


def main():
    p = argparse.ArgumentParser(description="SystemControl Agent")
    p.add_argument("--port", type=int, default=DEFAULT_PORT)
    p.add_argument("--dry-run", action="store_true", help="log power/wallpaper actions instead of doing them")
    p.add_argument("--background", action="store_true", help="do not show the PIN window")
    p.add_argument("--no-input", action="store_true", help="refuse remote mouse/keyboard control")
    p.add_argument("--install-startup", action="store_true", help="run the agent at Windows login")
    p.add_argument("--remove-startup", action="store_true")
    args = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")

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

    agent = Agent(port=args.port, dry_run=args.dry_run, allow_input=not args.no_input)
    print(f"\n  SystemControl Agent '{agent.name}'  |  pairing PIN: {agent.pin}\n")
    if not args.background:
        _show_pin_window(agent.pin, agent.name)
    try:
        asyncio.run(agent.run())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()

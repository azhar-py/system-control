"""End-to-end check: starts an agent in dry-run mode and drives it like a controller."""
import base64, io, json, subprocess, sys, time, os, tempfile
from PIL import Image
from websockets.sync.client import connect

port = 18765
env = dict(os.environ, APPDATA=tempfile.mkdtemp())
agent = subprocess.Popen([sys.executable, "-u", "run_agent.py", "--dry-run", "--background", "--port", str(port)],
                         env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
try:
    pin = None
    for line in agent.stdout:
        if "pairing PIN" in line:
            pin = line.split("PIN:")[1].strip(); break
    assert pin, "agent did not start"
    time.sleep(1)

    def recv(ws): return json.loads(ws.recv(timeout=5))
    ws = connect(f"ws://127.0.0.1:{port}", proxy=None, legacy=True)
    hello = recv(ws); assert hello["type"] == "hello", hello
    ws.send(json.dumps({"cmd": "lock"})); assert recv(ws)["type"] == "auth_required"
    ws.send(json.dumps({"cmd": "pair", "pin": "000000"})); assert recv(ws)["type"] == "auth_failed"
    ws.send(json.dumps({"cmd": "pair", "pin": pin})); m = recv(ws); assert m["type"] == "paired"; token = m["token"]
    print("pair ok")

    ws2 = connect(f"ws://127.0.0.1:{port}", proxy=None, legacy=True); recv(ws2)
    ws2.send(json.dumps({"cmd": "auth", "token": token})); assert recv(ws2)["type"] == "auth_ok"
    ws2.send(json.dumps({"cmd": "bogus"})); assert not recv(ws2)["ok"]  # unknown command is rejected
    print("token auth ok")

    buf = io.BytesIO(); Image.new("RGB", (64, 64), "red").save(buf, "PNG")
    ws2.send(json.dumps({"cmd": "set_wallpaper", "data": base64.b64encode(buf.getvalue()).decode()}))
    r = recv(ws2); assert r["ok"], r; print("wallpaper ok")
    ws2.send(json.dumps({"cmd": "set_wallpaper", "data": base64.b64encode(b"notanimage").decode()}))
    r = recv(ws2); assert not r["ok"]; print("bad wallpaper rejected ok")
    for c in ("lock", "sleep", "restart", "shutdown"):
        ws2.send(json.dumps({"cmd": c})); r = recv(ws2); assert r["ok"], r
    ws2.send(json.dumps({"cmd": "message", "text": "hi"})); assert recv(ws2)["ok"]
    print("commands ok (dry-run)")

    for c in ({"cmd": "mouse", "action": "move", "x": 0.5, "y": 0.5},
              {"cmd": "mouse", "action": "down", "x": 2, "y": -1, "button": "right"},
              {"cmd": "mouse", "action": "scroll", "x": 0.1, "y": 0.1, "dy": 3},
              {"cmd": "key", "key": "c", "mods": ["ctrl"]}, {"cmd": "key", "key": "enter"},
              {"cmd": "type", "text": "hello"}):
        ws2.send(json.dumps(c))  # successful input commands send no reply
    for bad in ({"cmd": "mouse", "action": "explode"}, {"cmd": "key", "key": "notakey"},
                {"cmd": "key", "key": "a", "mods": ["win"]}, {"cmd": "type", "text": ""}):
        ws2.send(json.dumps(bad)); r = recv(ws2); assert not r["ok"], (bad, r)
    ws2.send(json.dumps({"cmd": "info"})); assert recv(ws2)["type"] == "info"  # connection still healthy
    print("input commands ok (dry-run)")

    ws2.send(json.dumps({"cmd": "screen_start", "fps": 5, "scale": 0.3}))
    msg = ws2.recv(timeout=8)
    if isinstance(msg, bytes):
        Image.open(io.BytesIO(msg)).verify(); print("screen frame ok", len(msg), "bytes")
    else:
        print("screen not available here:", msg)
    print("ALL PASSED")
finally:
    agent.terminate()

"""End-to-end check: starts an agent in dry-run mode and drives it like a controller."""
import base64, io, json, subprocess, sys, time, os, tempfile
from PIL import Image
from websockets.sync.client import connect

port = 18765
env = dict(os.environ, APPDATA=tempfile.mkdtemp(), SYSTEMCONTROL_FAKE_AUDIO="1")
agent = subprocess.Popen([sys.executable, "-u", "run_agent.py", "--dry-run", "--no-gui", "--port", str(port)],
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

    ws2.send(json.dumps({"cmd": "set_wallpaper", "data": ""}))  # removed feature: now an unknown command
    r = recv(ws2); assert not r["ok"] and r["detail"] == "Unknown command", r; print("wallpaper removed ok")
    ws2.send(json.dumps({"cmd": "screenshot"})); r = recv(ws2)
    if r["ok"]:
        img = Image.open(io.BytesIO(base64.b64decode(r["png"]))); assert img.format == "PNG", img.format
        print("screenshot ok", img.size)
    else:
        print("screenshot not available here:", r["detail"])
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

    # ---- audio (fake sine-wave backend)
    for source, ftype, size in (("system", 2, 4096), ("mic", 4, 1280)):
        ws2.send(json.dumps({"cmd": "audio_start", "source": source}))
        got, deadline = [], time.time() + 8
        ok = None
        while time.time() < deadline and (ok is None or len(got) < 5):
            m = ws2.recv(timeout=5)
            if isinstance(m, bytes):
                assert m[0] == ftype and len(m) == size + 1, (m[0], len(m)); got.append(m)
            else:
                ok = json.loads(m); assert ok["ok"], ok
        assert len(got) >= 5, "no audio frames"
        ws2.send(json.dumps({"cmd": "audio_stop", "source": source}))
        time.sleep(0.4)
        while True:  # drain frames still in flight
            try: ws2.recv(timeout=0.5)
            except TimeoutError: break
        print(f"audio '{source}' ok ({len(got)} frames of {size} bytes)")
    ws2.send(json.dumps({"cmd": "audio_start", "source": "bogus"})); r = recv(ws2); assert not r["ok"] and r["source"] == "bogus"
    ws2.send(json.dumps({"cmd": "voice_start"})); r = recv(ws2); assert r["ok"], r
    for _ in range(10): ws2.send(bytes([3]) + b"\x00" * 1280)
    time.sleep(0.5)
    ws2.send(json.dumps({"cmd": "voice_stop"})); r = recv(ws2); assert r["ok"] and "KB" in r["detail"], r
    print("voice to PC ok:", r["detail"])

    # ---- security alerts: a brute-force attempt is reported to the paired controller (ws2)
    for _ in range(3):
        bad = connect(f"ws://127.0.0.1:{port}", proxy=None, legacy=True)
        recv(bad)  # hello
        bad.send(json.dumps({"cmd": "pair", "pin": "111111"})); recv(bad)  # auth_failed
        bad.close()
    alert = None
    deadline = time.time() + 8
    while time.time() < deadline:
        try:
            m = ws2.recv(timeout=5)
        except TimeoutError:
            break
        if not isinstance(m, bytes):
            m = json.loads(m)
            if m.get("type") == "alert":
                alert = m; break
    assert alert and alert["kind"] == "bruteforce" and "PIN" in alert["text"], alert
    print("security alert ok:", alert["text"])

    ws2.send(json.dumps({"cmd": "screen_start", "fps": 5, "scale": 0.3}))
    msg = ws2.recv(timeout=8)
    if isinstance(msg, bytes):
        assert msg[0] == 1; Image.open(io.BytesIO(msg[1:])).verify(); print("screen frame ok", len(msg), "bytes")
    else:
        print("screen not available here:", msg)
    # ---- unlink: the agent forgets this controller and refuses its token afterwards
    ws2.send(json.dumps({"cmd": "screen_stop"})); time.sleep(0.4)
    ws2.send(json.dumps({"cmd": "unpair"}))
    while True:
        m = ws2.recv(timeout=5)
        if not isinstance(m, bytes):
            m = json.loads(m)
            if m.get("cmd") == "unpair": assert m["ok"]; break
    ws3 = connect(f"ws://127.0.0.1:{port}", proxy=None, legacy=True); recv(ws3)
    ws3.send(json.dumps({"cmd": "auth", "token": token})); r = recv(ws3)
    assert r["type"] == "auth_failed" and r["reason"] == "Not paired", r
    print("unlink ok: agent forgot the controller")
    print("ALL PASSED")
finally:
    agent.terminate()

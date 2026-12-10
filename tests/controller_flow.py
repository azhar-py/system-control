"""Headless check of the controller's main flow against a real agent process:
pair -> online -> agent stops -> offline -> agent starts again -> online automatically (no PIN)."""
import os, subprocess, sys, tempfile, time

os.environ["QT_QPA_PLATFORM"] = "offscreen"
appdata = tempfile.mkdtemp()
os.environ["APPDATA"] = appdata
os.environ["SYSTEMCONTROL_FAKE_AUDIO"] = "1"
from PyQt6.QtWidgets import QApplication
from controller.controller import MainWindow, OFFLINE, ONLINE, UNPAIRED

PORT = 18767
def start_agent():
    p = subprocess.Popen([sys.executable, "-u", "run_agent.py", "--no-gui", "--dry-run", "--port", str(PORT)],
                         env=dict(os.environ), stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True)
    for line in p.stdout:
        if "pairing PIN" in line:
            return p, line.split("PIN:")[1].strip()
    raise SystemExit("agent did not start")

app = QApplication([])
def pump(secs):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents(); time.sleep(0.05)

def wait(cond, secs, what):
    end = time.time() + secs
    while time.time() < end:
        app.processEvents(); time.sleep(0.05)
        if cond(): return
    print(f"TIMEOUT waiting for: {what}", flush=True)
    os._exit(1)

agent, pin = start_agent()
win = MainWindow(); win.show()
dev = win.add_device({"host": "127.0.0.1", "port": PORT, "name": "127.0.0.1"}); dev.connect_now()
win.list.currentItemChanged.disconnect(); win.panel.bind(None)  # headless: no modal PIN dialogs
wait(lambda: dev.state == UNPAIRED, 10, "device reachable but unpaired")
print("1. found, unpaired ok  (list text:", repr(win.items[dev.key].text().replace("\n", " | ")), ")")
dev.pair("000000"); pump(1); assert dev.state == UNPAIRED
dev.pair(pin); wait(lambda: dev.state == ONLINE, 10, "online after pairing")
print("2. paired and online ok; id re-keyed:", dev.key == dev.id and dev.id != "")

agent.terminate(); agent.wait()
wait(lambda: dev.state == OFFLINE, 15, "offline after agent stopped")
print("3. agent stopped -> device shows:", dev.status_text())

agent, pin2 = start_agent()          # same config dir -> same trusted token
assert pin2 != pin, "PIN must change after it was used to pair"
wait(lambda: dev.state == ONLINE, 20, "automatic reconnect")
print("4. agent started again -> reconnected automatically with no PIN ok")

# controller receives security alerts in the background
got_alerts = []
dev.alert.connect(lambda kind, text: got_alerts.append((kind, text)))
for _ in range(3):
    bad = __import__("websockets.sync.client", fromlist=["connect"]).connect(
        f"ws://127.0.0.1:{PORT}", proxy=None, legacy=True)
    bad.recv(timeout=5)
    bad.send(__import__("json").dumps({"cmd": "pair", "pin": "999999"})); bad.recv(timeout=5)
    bad.close()
wait(lambda: any(k == "bruteforce" for k, t in got_alerts), 8, "brute-force alert at controller")
win.on_alert(dev, *got_alerts[0])
assert win.alerts and win.alerts[0][1] == dev.name
print("5b. controller got security alert:", got_alerts[0][1])

results = []
dev.result.connect(lambda c, ok, d: results.append((c, ok, d)))
assert dev.audio_start("system")
wait(lambda: dev.players and next(iter(dev.players.values())).received_bytes > 20000, 8, "sound arriving from the PC")
print("4b. hearing PC sound ok:", next(iter(dev.players.values())).received_bytes, "bytes received")
assert dev.audio_start("mic"); pump(0.6); assert len(dev.players) == 2
dev.audio_stop("system"); dev.audio_stop("mic"); assert not dev.players
assert dev.talk_start(); pump(0.8); dev.talk_stop()
wait(lambda: any(c == "voice_stop" and ok for c, ok, d in results), 5, "voice_stop result")
print("4c. talking to PC ok:", [d for c, ok, d in results if c == "voice_stop"][0])
failed = []
dev.audio_failed.connect(failed.append)
dev.send({"cmd": "audio_start", "source": "bogus"}); wait(lambda: failed == ["bogus"], 5, "audio_failed signal")
dev.send({"cmd": "shutdown"}); wait(lambda: dev.note == "Shut down", 5, "shutdown note")
print("5. shutdown command -> note:", dev.note)
agent.terminate(); agent.wait()
wait(lambda: dev.state == OFFLINE, 15, "offline after shutdown")
print("   list shows:", repr(win.items[dev.key].text().replace("\n", " | ")))
agent, _ = start_agent()             # unlink from the controller while the PC is online
wait(lambda: dev.state == ONLINE, 20, "online again before unlink")
import json
cfg = os.path.join(appdata, "SystemControl", "agent.json")
assert json.load(open(cfg))["tokens"], "agent should trust the controller before unlink"
dev_id = dev.id
win.unlink_device(dev, delay_ms=500)
wait(lambda: dev.key not in win.devices, 8, "device removed from the list")
assert dev_id not in win.tokens
wait(lambda: json.load(open(cfg))["tokens"] == [], 5, "agent forgot the controller")
print("6. unlink ok: removed from list, controller token dropped, agent forgot the controller")
agent.terminate(); agent.wait()
win.close()
print("FLOW PASSED")

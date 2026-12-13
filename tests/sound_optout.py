"""In-process check of the agent's sound opt-out: the "Allow others to listen" checkbox and --no-sound."""
import asyncio, json, os, sys, tempfile, time

os.environ["APPDATA"] = tempfile.mkdtemp()
os.environ["SYSTEMCONTROL_FAKE_AUDIO"] = "1"
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from agent.agent import Agent  # noqa: E402


class FakeWS:
    def __init__(self):
        self.sent = []

    async def send(self, m):
        self.sent.append(m)

    def replies(self):
        return [json.loads(m) for m in self.sent if isinstance(m, str)]

    def sound_frames(self):
        return [m for m in self.sent if isinstance(m, bytes)]


async def start(agent, ws, sess):
    await agent._command(ws, {"cmd": "audio_start", "source": "system"}, None, sess)
    return ws.replies()[-1]


async def main():
    agent = Agent(dry_run=True)
    agent.loop = asyncio.get_running_loop()
    ws = FakeWS()
    sess = {"ws": ws, "ip": "127.0.0.1", "name": "test", "token": "t", "input": False, "viewed": False, "sound": None}
    agent.sessions[id(ws)] = sess

    assert agent.cfg["allow_sound"] is True, "listening is allowed by default"
    r = await start(agent, ws, sess)
    assert r["ok"], r
    await asyncio.sleep(0.3)
    assert ws.sound_frames(), "no sound sent while allowed"
    print("allowed by default ok:", len(ws.sound_frames()), "frames")

    # untick the checkbox (UI thread) while someone is listening: they are cut off and told so
    await agent.loop.run_in_executor(None, agent.set_allow_sound, False)
    await asyncio.sleep(0.2)
    assert sess["sound"] is None, "capture still running after turning listening off"
    r = ws.replies()[-1]
    assert r["cmd"] == "audio_start" and not r["ok"] and r["source"] == "system", r
    n = len(ws.sound_frames())
    await asyncio.sleep(0.3)
    assert len(ws.sound_frames()) <= n + 1, "sound kept flowing after cut-off"
    print("checkbox off cuts the listener off ok:", r["detail"])

    r = await start(agent, ws, sess)
    assert not r["ok"] and "turned off" in r["detail"], r
    assert agent.cfg["allow_sound"] is False
    print("refused while off ok")

    agent.set_allow_sound(True)
    r = await start(agent, ws, sess)
    assert r["ok"], r
    agent._sound_stop(sess)
    print("allowed again ok")

    strict = Agent(dry_run=True, allow_sound=False)  # --no-sound wins over the (ticked) checkbox
    strict.loop = agent.loop
    ws2 = FakeWS()
    sess2 = dict(sess, ws=ws2, sound=None)
    r = await start(strict, ws2, sess2)
    assert not r["ok"] and "--no-sound" in r["detail"] and not strict.sound_allowed(), r
    print("--no-sound refused ok")
    print("SOUND OPT-OUT PASSED")


asyncio.run(main())
time.sleep(0.1)

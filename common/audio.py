"""Audio capture/playback shared by Agent and Controller.

Binary WebSocket frames start with one type byte:
  1 = screen JPEG (agent -> controller)      2 = PC system sound (agent -> controller, 44.1 kHz stereo)
  4 = PC microphone (agent -> controller)    3 = controller voice (controller -> agent, 16 kHz mono)
Samples are signed 16-bit little-endian PCM.
Set SYSTEMCONTROL_FAKE_AUDIO=1 to use a sine-wave source and a silent sink (for tests / no sound card).
"""
import math
import os
import queue
import struct
import threading
import time

FRAME_SCREEN, FRAME_SYSTEM, FRAME_VOICE, FRAME_MIC = 1, 2, 3, 4
# frame type -> (sample rate, channels, frames per chunk)
FORMATS = {FRAME_SYSTEM: (44100, 2, 1024), FRAME_MIC: (16000, 1, 640), FRAME_VOICE: (16000, 1, 640)}
SOURCE_FRAME = {"system": FRAME_SYSTEM, "mic": FRAME_MIC}


class AudioError(Exception):
    pass


def fake() -> bool:
    return os.environ.get("SYSTEMCONTROL_FAKE_AUDIO") == "1"


def _sine(freq: float, rate: int, channels: int, frames: int, phase: float):
    out = bytearray()
    for i in range(frames):
        v = int(8000 * math.sin(phase + 2 * math.pi * freq * i / rate))
        out += struct.pack("<h", v) * channels
    return bytes(out), phase + 2 * math.pi * freq * frames / rate


class _Worker(threading.Thread):
    """Thread that opens a device, reports readiness (or the error), then loops until stopped."""

    def __init__(self):
        super().__init__(daemon=True)
        self._stop_evt = threading.Event()
        self._ready = threading.Event()
        self.error: Exception | None = None

    def open(self, timeout: float = 6.0):
        """Start and wait until the device is open. Raises AudioError on failure."""
        self.start()
        self._ready.wait(timeout)
        if self.error:
            raise AudioError(str(self.error))
        if not self._ready.is_set():
            self.stop()
            raise AudioError("audio device did not respond")

    def stop(self):
        self._stop_evt.set()

    def run(self):
        try:
            self._loop()
        except Exception as e:  # device missing, in use, no permission...
            self.error = e
        finally:
            self._ready.set()

    def _loop(self):
        raise NotImplementedError


def _loopback_device(sc):
    """The 'microphone' that records what the default speakers are playing."""
    speaker = sc.default_speaker()
    loopbacks = [m for m in sc.all_microphones(include_loopback=True) if getattr(m, "isloopback", False)]
    for m in loopbacks:  # same device name as the speaker (Windows WASAPI, PulseAudio "<name> Monitor")
        if m.name == speaker.name or speaker.name in m.name or str(speaker.id) in str(m.id):
            return m
    if loopbacks:
        return loopbacks[0]
    raise AudioError("this PC has no loopback device to record its sound")


class Capture(_Worker):
    """Records the PC's system sound ("system", loopback) or microphone ("mic"); calls on_chunk(pcm bytes)."""

    def __init__(self, source: str, on_chunk, rate=None, channels=None, block=None):
        super().__init__()
        if source not in SOURCE_FRAME:
            raise AudioError("unknown audio source")
        r, c, b = FORMATS[SOURCE_FRAME[source]]
        self.source, self.on_chunk = source, on_chunk
        self.rate, self.channels, self.block = rate or r, channels or c, block or b

    def _loop(self):
        if fake():
            phase, step = 0.0, self.block / self.rate
            self._ready.set()
            nxt = time.monotonic()
            while not self._stop_evt.is_set():
                pcm, phase = _sine(440 if self.source == "system" else 880, self.rate, self.channels, self.block, phase)
                self.on_chunk(pcm)
                nxt += step
                time.sleep(max(0.0, nxt - time.monotonic()))
            return
        import numpy as np
        import soundcard as sc
        if self.source == "system":
            dev = _loopback_device(sc)  # what the PC is playing (YouTube etc.)
        else:
            dev = sc.default_microphone()
        with dev.recorder(samplerate=self.rate, channels=self.channels, blocksize=self.block) as rec:
            self._ready.set()
            while not self._stop_evt.is_set():
                data = rec.record(numframes=self.block)
                self.on_chunk((np.clip(data, -1.0, 1.0) * 32767).astype("<i2").tobytes())


class Player(_Worker):
    """Plays PCM chunks fed with feed() on the default speakers, with a small jitter buffer."""

    PREBUFFER = 3  # chunks to collect before starting, smooths out network jitter

    def __init__(self, frame_type: int):
        super().__init__()
        self.rate, self.channels, self.block = FORMATS[frame_type]
        self.q: queue.Queue = queue.Queue(maxsize=40)
        self.received_bytes = 0

    def feed(self, pcm: bytes):
        self.received_bytes += len(pcm)
        try:
            self.q.put_nowait(pcm)
        except queue.Full:  # falling behind: drop the oldest audio to stay close to real time
            try:
                self.q.get_nowait()
                self.q.put_nowait(pcm)
            except (queue.Empty, queue.Full):
                pass

    def _loop(self):
        if fake():
            self._ready.set()
            while not self._stop_evt.is_set():
                try:
                    self.q.get(timeout=0.2)
                except queue.Empty:
                    pass
            return
        import numpy as np
        import soundcard as sc
        speaker = sc.default_speaker()
        with speaker.player(samplerate=self.rate, channels=self.channels, blocksize=self.block) as out:
            self._ready.set()
            started = False
            while not self._stop_evt.is_set():
                if not started and self.q.qsize() < self.PREBUFFER:
                    time.sleep(0.01)
                    continue
                started = True
                try:
                    pcm = self.q.get(timeout=0.2)
                except queue.Empty:
                    started = False  # underrun: re-buffer
                    continue
                samples = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
                out.play(samples.reshape(-1, self.channels))

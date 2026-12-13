"""PC sound streaming: the Agent records what its speakers play, the Controller plays it back.

Sound travels as binary WebSocket frames: type byte FRAME_SOUND + signed 16-bit little-endian PCM,
44.1 kHz stereo. Set SYSTEMCONTROL_FAKE_AUDIO=1 to use a sine-wave source and a silent sink
(for tests / machines without a sound card).
"""
import math
import os
import queue
import struct
import threading
import time

FRAME_SOUND = 2
RATE, CHANNELS, BLOCK = 44100, 2, 1024  # BLOCK frames per chunk (~23 ms)
# Size of the Windows audio buffer itself (soundcard's "blocksize"). It must outlast any pause in our
# Python threads (GIL, screen decoding, network): at one BLOCK (23 ms) every hiccup was an audible
# crackle (player ran dry) or a lost slice of sound (recorder overflowed). 200 ms absorbs those.
DEVICE_BUFFER = RATE // 5


class AudioError(Exception):
    pass


def fake() -> bool:
    return os.environ.get("SYSTEMCONTROL_FAKE_AUDIO") == "1"


def _com_init():
    """Windows audio (WASAPI) is COM: every thread that touches it must initialise COM first, or calls
    fail with 0x800401F0 (CO_E_NOTINITIALIZED). soundcard only does this for the thread that imports it,
    so each worker thread does it for itself. Returns ole32 when CoUninitialize is owed, else None."""
    if os.name != "nt" or fake():
        return None
    # Import soundcard BEFORE initialising COM here: its first import calls CoInitializeEx itself and
    # treats S_FALSE ("this thread already has COM") as a fatal error.
    import soundcard  # noqa: F401
    import ctypes
    ole32 = ctypes.windll.ole32
    hr = ole32.CoInitializeEx(None, 0x0)  # COINIT_MULTITHREADED, as soundcard uses
    return ole32 if hr >= 0 else None  # S_OK / S_FALSE need balancing; RPC_E_CHANGED_MODE does not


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
        com = None
        try:
            com = _com_init()
            self._loop()
        except Exception as e:  # device missing, in use, no permission...
            self.error = e
        finally:
            self._ready.set()
            if com:
                com.CoUninitialize()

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


class SoundCapture(_Worker):
    """Records what the PC is playing (YouTube, music, calls...) and calls on_chunk(pcm bytes)."""

    def __init__(self, on_chunk):
        super().__init__()
        self.on_chunk = on_chunk

    def _loop(self):
        if fake():
            phase, step = 0.0, BLOCK / RATE
            self._ready.set()
            nxt = time.monotonic()
            while not self._stop_evt.is_set():
                out = bytearray()
                for i in range(BLOCK):
                    out += struct.pack("<h", int(8000 * math.sin(phase + 2 * math.pi * 440 * i / RATE))) * CHANNELS
                phase += 2 * math.pi * 440 * BLOCK / RATE
                self.on_chunk(bytes(out))
                nxt += step
                time.sleep(max(0.0, nxt - time.monotonic()))
            return
        import numpy as np
        import soundcard as sc
        with _loopback_device(sc).recorder(samplerate=RATE, channels=CHANNELS, blocksize=DEVICE_BUFFER) as rec:
            self._ready.set()
            while not self._stop_evt.is_set():
                data = rec.record(numframes=BLOCK)
                self.on_chunk((np.clip(data, -1.0, 1.0) * 32767).astype("<i2").tobytes())


class Player(_Worker):
    """Plays PCM chunks fed with feed() on the default speakers, with a small jitter buffer."""

    # Jitter buffer, in chunks of ~23 ms. Sound shares the connection with the screen stream, so it
    # arrives in bursts: collect ~140 ms before playing, and cap the backlog at ~600 ms (dropping the
    # oldest) so a long stall doesn't leave you listening seconds behind.
    PREBUFFER = 6
    MAX_BACKLOG = 26

    def __init__(self):
        super().__init__()
        self.q: queue.Queue = queue.Queue(maxsize=self.MAX_BACKLOG)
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
        with sc.default_speaker().player(samplerate=RATE, channels=CHANNELS, blocksize=DEVICE_BUFFER) as out:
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
                out.play(samples.reshape(-1, CHANNELS))

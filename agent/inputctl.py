"""Remote mouse and keyboard. Coordinates arrive normalised (0..1) relative to the captured screen."""
from .screen import monitor_rect

SPECIAL_KEYS = {"enter", "backspace", "tab", "esc", "space", "delete", "home", "end", "page_up", "page_down",
                "left", "right", "up", "down", "insert", "caps_lock", "menu", "print_screen",
                *(f"f{i}" for i in range(1, 13))}
MODIFIERS = {"ctrl", "alt", "shift", "cmd"}
BUTTONS = {"left", "right", "middle"}
ACTIONS = {"move", "down", "up", "click", "scroll"}


class InputController:
    def __init__(self, dry_run: bool = False, log=print, enabled: bool = True):
        self.dry_run, self.log, self.enabled = dry_run, log, enabled
        self._mouse = self._kb = None
        self._pynput = None

    def _ensure(self):
        if not self.enabled:
            raise RuntimeError("remote input is disabled on this PC (--no-input)")
        if self.dry_run or self._pynput:
            return
        try:
            from pynput import keyboard, mouse
        except Exception as e:  # e.g. no display server on Linux
            raise RuntimeError(f"input control unavailable: {e}")
        self._pynput = (mouse, keyboard)
        self._mouse, self._kb = mouse.Controller(), keyboard.Controller()

    def mouse(self, data: dict) -> None:
        action, button = data.get("action"), data.get("button", "left")
        if action not in ACTIONS or button not in BUTTONS:
            raise ValueError("bad mouse command")
        self._ensure()
        x = min(max(float(data.get("x", 0)), 0.0), 1.0)
        y = min(max(float(data.get("y", 0)), 0.0), 1.0)
        dy = min(max(int(data.get("dy", 0)), -20), 20)
        left, top, w, h = monitor_rect()
        px, py = left + round(x * (w - 1)), top + round(y * (h - 1))
        if self.dry_run:
            return self.log(f"[dry-run] mouse {action} {button} ({px},{py}) dy={dy}")
        mouse = self._pynput[0]
        self._mouse.position = (px, py)
        b = getattr(mouse.Button, button)
        if action == "down":
            self._mouse.press(b)
        elif action == "up":
            self._mouse.release(b)
        elif action == "click":
            self._mouse.click(b, 1)
        elif action == "scroll":
            self._mouse.scroll(0, dy)

    def key(self, data: dict) -> None:
        name, mods = str(data.get("key", "")), data.get("mods", [])
        if not (name in SPECIAL_KEYS or len(name) == 1):
            raise ValueError("unknown key")
        if not isinstance(mods, list) or not set(mods) <= MODIFIERS:
            raise ValueError("bad modifiers")
        self._ensure()
        if self.dry_run:
            return self.log(f"[dry-run] key {'+'.join(mods + [name])}")
        key = self._pynput[1].Key
        k = getattr(key, name) if name in SPECIAL_KEYS else name
        held = [getattr(key, m) for m in mods]
        for m in held:
            self._kb.press(m)
        try:
            self._kb.tap(k)
        finally:
            for m in reversed(held):
                self._kb.release(m)

    def type_text(self, text: str) -> None:
        text = str(text)[:200]
        if not text:
            raise ValueError("empty text")
        self._ensure()
        if self.dry_run:
            return self.log(f"[dry-run] type {text!r}")
        self._kb.type(text)

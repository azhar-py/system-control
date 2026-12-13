"""Agent window + system-tray icon (tkinter + pystray)."""
import hmac
import logging
import os
import queue
import tkinter as tk
from tkinter import messagebox, simpledialog, ttk

from PIL import Image, ImageDraw

from common.protocol import VERSION, local_ip, resource_path

from .actions import IS_WINDOWS, is_autostart, set_autostart

log = logging.getLogger("agent.ui")
BLUE = (37, 99, 235, 255)


def make_icon(size: int = 64) -> Image.Image:
    try:  # the same artwork as agent.exe
        return Image.open(resource_path("assets/agent.png")).convert("RGBA").resize((size, size))
    except Exception:
        pass
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((4, 8, size - 4, size - 20), 6, fill=BLUE)
    d.rectangle((size // 2 - 4, size - 20, size // 2 + 4, size - 10), fill=BLUE)
    d.rectangle((size // 2 - 14, size - 10, size // 2 + 14, size - 5), fill=BLUE)
    d.ellipse((size // 2 - 6, 18, size // 2 + 6, 30), fill=(255, 255, 255, 255))
    return img


class Tray:
    """System-tray icon (menu to open / quit the agent)."""

    def __init__(self, ui):
        self.icon = None
        self.ui = ui

    def start(self) -> bool:
        try:
            import pystray
            menu = pystray.Menu(
                pystray.MenuItem("Open SystemControl Agent", lambda: self.ui.post("show"), default=True),
                pystray.MenuItem("Quit", lambda: self.ui.post("quit")),
            )
            self.icon = pystray.Icon("SystemControlAgent", make_icon(), f"SystemControl Agent v{VERSION}", menu)
            self.icon.run_detached()
            return True
        except Exception:
            log.exception("system tray unavailable")
            self.icon = None
            return False

    def stop(self) -> None:
        if self.icon:
            try:
                self.icon.stop()
            except Exception:
                pass


class AgentUI:
    def __init__(self, agent, start_hidden: bool = False):
        self.agent = agent
        self.cmds: queue.Queue = queue.Queue()  # tray-thread -> tk-thread requests
        self.root = tk.Tk()
        self.root.title(f"SystemControl Agent  v{VERSION}")
        try:
            self.root.iconbitmap(resource_path("assets/agent.ico"))  # Windows window/taskbar icon
        except Exception:
            pass
        self.root.geometry("470x640")
        self.root.minsize(420, 560)
        self._build()
        self.tray = Tray(self)
        self.tray_ok = self.tray.start()
        self.root.protocol("WM_DELETE_WINDOW", self.hide)
        if start_hidden and self.tray_ok:
            self.root.withdraw()
        self.root.after(250, self.poll)
        self.root.after(900, self._first_run)

    # ------------------------------------------------------------ layout
    def _build(self):
        r = self.root
        pad = {"padx": 14}
        head = ttk.Frame(r)
        head.pack(fill="x", pady=(12, 0), **pad)
        ttk.Label(head, text="SystemControl Agent", font=("Segoe UI", 16, "bold")).pack(side="left")
        ttk.Label(head, text=f"Version {VERSION}", foreground="#6b7280").pack(side="right", anchor="s", pady=(0, 4))
        self.status = ttk.Label(r, text="", foreground="#15803d")
        self.status.pack(anchor="w", **pad)
        self.status.config(text=f"● Running  -  visible as '{self.agent.name}' ({local_ip()})")

        ttk.Label(r, text="Pairing PIN (enter it in the Controller the first time)").pack(anchor="w", pady=(14, 0), **pad)
        self.pin = ttk.Label(r, text=self.agent.pin, font=("Consolas", 32, "bold"))
        self.pin.pack(anchor="w", **pad)
        row = ttk.Frame(r)
        row.pack(anchor="w", pady=2, **pad)
        ttk.Button(row, text="Copy PIN", command=self.copy_pin).pack(side="left")
        ttk.Button(row, text="Reset PIN / forget controllers", command=self.reset).pack(side="left", padx=8)

        ttk.Label(r, text="Connected controllers", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(14, 2), **pad)
        self.ctrl = tk.Listbox(r, height=4, activestyle="none")
        self.ctrl.pack(fill="x", **pad)
        self._set_controllers([])

        ttk.Label(r, text="Activity", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(14, 2), **pad)
        frame = ttk.Frame(r)
        frame.pack(fill="both", expand=True, **pad)
        self.log = tk.Listbox(frame, activestyle="none")
        sb = ttk.Scrollbar(frame, command=self.log.yview)
        self.log.config(yscrollcommand=sb.set)
        self.log.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")

        self.sound = tk.BooleanVar(value=self.agent.sound_allowed())
        snd = ttk.Checkbutton(r, text="Allow others to listen to this PC's sound", variable=self.sound,
                              command=lambda: self.agent.set_allow_sound(self.sound.get()))
        snd.pack(anchor="w", pady=(10, 0), **pad)
        if self.agent.sound_forbidden:  # --no-sound: blocked by the launch command, not changeable here
            snd.state(["disabled"])
        self.auto = tk.BooleanVar(value=is_autostart())
        chk = ttk.Checkbutton(r, text="Start with Windows (runs in the tray)", variable=self.auto, command=self.toggle_auto)
        chk.pack(anchor="w", pady=(4, 0), **pad)
        if not IS_WINDOWS:
            chk.state(["disabled"])
        row = ttk.Frame(r)
        row.pack(fill="x", pady=12, **pad)
        ttk.Button(row, text="Hide to tray", command=self.hide).pack(side="left")
        ttk.Button(row, text="Quit agent (needs PIN)", command=self.request_quit).pack(side="right")

    # ------------------------------------------------------------ actions
    def post(self, cmd: str):  # thread-safe: "show" or "quit"
        self.cmds.put(cmd)

    def show(self):
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()

    def hide(self):
        self.root.withdraw() if self.tray_ok else self.root.iconify()

    def quit(self):
        self.tray.stop()
        os._exit(0)

    def request_quit(self):
        """Stopping the agent needs the pairing PIN, so it cannot be closed by accident or by a passer-by."""
        self.show()
        pin = simpledialog.askstring("Quit agent", "While the agent runs this PC stays reachable from your Controller.\n"
                                     "Enter the pairing PIN to stop it:", show="*", parent=self.root)
        if pin is None:
            return
        if hmac.compare_digest(pin.strip(), self.agent.pin):
            self.quit()
        else:
            messagebox.showerror("Quit agent", "Wrong PIN. The agent keeps running.", parent=self.root)

    def copy_pin(self):
        self.root.clipboard_clear()
        self.root.clipboard_append(self.agent.pin)

    def reset(self):
        if messagebox.askyesno("Reset pairing", "Create a new PIN and disconnect every paired controller?\n"
                               "Controllers will need the new PIN.", parent=self.root):
            self.agent.reset_pairing()

    def toggle_auto(self):
        try:
            set_autostart(self.auto.get())
            self.agent.cfg["autostart"] = bool(self.auto.get())
            self.agent.save_cfg()
            self.agent.emit("Will start with Windows" if self.auto.get() else "Will no longer start with Windows")
        except Exception as e:
            self.auto.set(is_autostart())
            messagebox.showerror("Startup", str(e), parent=self.root)

    def _first_run(self):
        """One-time permission. Afterwards the agent starts silently with Windows and never asks again."""
        if not IS_WINDOWS:
            return
        if self.agent.cfg.get("autostart"):  # already granted: re-register with the current .exe path (self-heal)
            try:
                set_autostart(True)
            except Exception:
                log.exception("could not refresh the startup entry")
            return
        if self.agent.cfg.get("autostart_asked"):
            return
        self.agent.cfg["autostart_asked"] = True
        self.agent.save_cfg()
        if messagebox.askyesno(
                "SystemControl Agent: one-time setup",
                "Allow this PC to be managed from your Controller?\n\n"
                "If you choose Yes, the agent will:\n"
                " - start automatically with Windows, silently in the background (no more questions)\n"
                " - let paired controllers view the screen, use mouse/keyboard, hear its sound,\n"
                "   take screenshots and lock or shut down this PC\n\n"
                "You can change this any time in the agent window.", parent=self.root):
            self.auto.set(True)
            self.toggle_auto()

    # ------------------------------------------------------------ updates from the agent thread
    def _set_controllers(self, items):
        self.ctrl.delete(0, "end")
        for it in items or ["(none connected)"]:
            self.ctrl.insert("end", it)

    def poll(self):
        try:
            while True:
                ev = self.agent.events.get_nowait()
                if ev[0] == "log":
                    self.log.insert(0, f"{ev[1]}   {ev[2]}")
                    if self.log.size() > 200:
                        self.log.delete(200, "end")
                elif ev[0] == "sessions":
                    self._set_controllers(ev[1])
                elif ev[0] == "pin":
                    self.pin.config(text=ev[1])
                elif ev[0] == "fatal":
                    self.status.config(text="● Stopped", foreground="#b91c1c")
                    self.show()
                    messagebox.showerror("SystemControl Agent", ev[1], parent=self.root)
                    self.quit()
        except queue.Empty:
            pass
        try:
            while True:
                cmd = self.cmds.get_nowait()
                if cmd == "show":
                    self.show()
                elif cmd == "quit":
                    self.request_quit()
        except queue.Empty:
            pass
        self.root.after(250, self.poll)

    def run(self):
        self.root.mainloop()

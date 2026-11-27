"""OS-level actions. Windows is the real target; Linux is best-effort for development."""
import subprocess
import sys
import threading

IS_WINDOWS = sys.platform == "win32"


class Actions:
    def __init__(self, dry_run: bool = False, log=print):
        self.dry_run = dry_run
        self.log = log

    def _run(self, args):
        subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def set_wallpaper(self, path: str) -> None:
        if self.dry_run:
            return self.log(f"[dry-run] set wallpaper {path}")
        if IS_WINDOWS:
            import ctypes
            # SPI_SETDESKWALLPAPER=20, SPIF_UPDATEINIFILE|SPIF_SENDCHANGE=3
            if not ctypes.windll.user32.SystemParametersInfoW(20, 0, path, 3):
                raise RuntimeError("SystemParametersInfoW failed")
        elif sys.platform.startswith("linux"):
            uri = "file://" + path
            for key in ("picture-uri", "picture-uri-dark"):
                self._run(["gsettings", "set", "org.gnome.desktop.background", key, uri])
        else:
            raise RuntimeError("wallpaper change not supported on this OS")

    def lock(self) -> None:
        if self.dry_run:
            return self.log("[dry-run] lock")
        if IS_WINDOWS:
            import ctypes
            ctypes.windll.user32.LockWorkStation()
        else:
            self._run(["loginctl", "lock-session"])

    def shutdown(self) -> None:
        if self.dry_run:
            return self.log("[dry-run] shutdown")
        self._run(["shutdown", "/s", "/t", "5"] if IS_WINDOWS else ["systemctl", "poweroff"])

    def restart(self) -> None:
        if self.dry_run:
            return self.log("[dry-run] restart")
        self._run(["shutdown", "/r", "/t", "5"] if IS_WINDOWS else ["systemctl", "reboot"])

    def sleep(self) -> None:
        if self.dry_run:
            return self.log("[dry-run] sleep")
        if IS_WINDOWS:
            self._run(["rundll32.exe", "powrprof.dll,SetSuspendState", "0,1,0"])
        else:
            self._run(["systemctl", "suspend"])

    def message(self, text: str, title: str = "Message from controller") -> None:
        if self.dry_run:
            return self.log(f"[dry-run] message: {text}")
        if IS_WINDOWS:
            import ctypes
            # MessageBox blocks, so run it on its own thread. 0x40 = info icon, 0x1000 = system modal
            threading.Thread(
                target=ctypes.windll.user32.MessageBoxW, args=(0, text, title, 0x40 | 0x1000), daemon=True
            ).start()
        else:
            self._run(["notify-send", title, text])


def set_autostart(enable: bool, extra_args: str = "--background") -> None:
    """Add/remove the agent from Windows startup (HKCU Run key)."""
    if not IS_WINDOWS:
        raise RuntimeError("autostart is only implemented for Windows")
    import os
    import winreg

    name = "SystemControlAgent"
    if getattr(sys, "frozen", False):
        command = f'"{sys.executable}" {extra_args}'
    else:
        command = f'"{sys.executable}" "{os.path.abspath(sys.argv[0])}" {extra_args}'
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE)
    try:
        if enable:
            winreg.SetValueEx(key, name, 0, winreg.REG_SZ, command)
        else:
            try:
                winreg.DeleteValue(key, name)
            except FileNotFoundError:
                pass
    finally:
        winreg.CloseKey(key)


def is_autostart() -> bool:
    if not IS_WINDOWS:
        return False
    import winreg
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ)
        try:
            winreg.QueryValueEx(key, "SystemControlAgent")
            return True
        finally:
            winreg.CloseKey(key)
    except OSError:
        return False

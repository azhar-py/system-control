"""Build the two Windows programs with PyInstaller:  python build.py  ->  dist/agent.exe, dist/control.exe"""
import os
import sys

import PyInstaller.__main__ as pyi

DATA = f"assets{os.pathsep}assets"  # icons are also used inside the app windows
COMMON = ["--noconfirm", "--clean", "--onefile", "--windowed", "--add-data", DATA,
          "--collect-submodules", "zeroconf", "--collect-submodules", "websockets",
          "--collect-all", "soundcard"]  # soundcard ships C header files it needs at runtime

pyi.run(COMMON + ["--name", "agent", "--icon", "assets/agent.ico",
                  "--hidden-import", "pystray._win32",
                  "--hidden-import", "pynput.keyboard._win32", "--hidden-import", "pynput.mouse._win32",
                  "run_agent.py"])
pyi.run(COMMON + ["--name", "control", "--icon", "assets/control.ico", "run_controller.py"])
print("Built: dist/agent.exe and dist/control.exe", file=sys.stderr)

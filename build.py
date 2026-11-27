"""Build the two Windows programs with PyInstaller:  python build.py  ->  dist/SystemControlAgent.exe, dist/SystemControlController.exe"""
import sys

import PyInstaller.__main__ as pyi

COMMON = ["--noconfirm", "--clean", "--onefile", "--windowed", "--collect-submodules", "zeroconf",
          "--collect-submodules", "websockets"]

pyi.run(COMMON + ["--name", "SystemControlAgent",
                  "--hidden-import", "pystray._win32",
                  "--hidden-import", "pynput.keyboard._win32", "--hidden-import", "pynput.mouse._win32",
                  "run_agent.py"])
pyi.run(COMMON + ["--name", "SystemControlController", "run_controller.py"])
print("Built: dist/SystemControlAgent.exe and dist/SystemControlController.exe", file=sys.stderr)

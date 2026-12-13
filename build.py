"""Build the two Windows programs with PyInstaller:  python build.py  ->  dist/agent.exe, dist/control.exe"""
import os
import sys
from pathlib import Path

import PyInstaller.__main__ as pyi

from common.protocol import VERSION

PUBLISHER = "Acelizum Technologies"
DATA = f"assets{os.pathsep}assets"  # icons are also used inside the app windows
COMMON = ["--noconfirm", "--clean", "--onefile", "--windowed", "--add-data", DATA,
          "--collect-submodules", "zeroconf", "--collect-submodules", "websockets",
          "--collect-all", "soundcard"]  # soundcard ships C header files it needs at runtime


def version_file(exe: str, description: str) -> str:
    """Windows version resource: shown in the .exe's Properties -> Details (version, company)."""
    nums = (VERSION.split(".") + ["0", "0", "0", "0"])[:4]
    tup = ", ".join(str(int(n)) if n.isdigit() else "0" for n in nums)
    path = Path("build") / f"version_{exe}.txt"
    path.parent.mkdir(exist_ok=True)
    path.write_text(f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers=({tup}), prodvers=({tup}), mask=0x3f, flags=0x0, OS=0x40004,
                    fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('CompanyName', '{PUBLISHER}'),
      StringStruct('FileDescription', '{description}'),
      StringStruct('FileVersion', '{VERSION}'),
      StringStruct('InternalName', '{exe}'),
      StringStruct('LegalCopyright', 'Copyright (C) {PUBLISHER}'),
      StringStruct('OriginalFilename', '{exe}.exe'),
      StringStruct('ProductName', '{description}'),
      StringStruct('ProductVersion', '{VERSION}')])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)
""", encoding="utf-8")
    return str(path)


pyi.run(COMMON + ["--name", "agent", "--icon", "assets/agent.ico",
                  "--version-file", version_file("agent", "SystemControl Agent"),
                  "--hidden-import", "pystray._win32",
                  "--hidden-import", "pynput.keyboard._win32", "--hidden-import", "pynput.mouse._win32",
                  "run_agent.py"])
pyi.run(COMMON + ["--name", "control", "--icon", "assets/control.ico",
                  "--version-file", version_file("control", "SystemControl Controller"),
                  "run_controller.py"])
print(f"Built v{VERSION}: dist/agent.exe and dist/control.exe", file=sys.stderr)

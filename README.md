# SystemControl

Control Windows PCs on the same WiFi / LAN from one app. Open the **Controller**, see every PC
running the **Agent**, and then:

- 🖥️ view their screen live
- 🖱️ control their mouse and keyboard
- 🖼️ change their desktop wallpaper
- 🔒 lock, sleep, restart or shut them down
- 💬 pop up a message on their screen

> **Use only on PCs you own or have permission to manage.** Remote control is powerful; read the
> [Security](#security) section first.

## How it works

```
 Controller (your PC)  <---- WiFi / LAN ---->  Agent (PC 1)
  device list, screen view, buttons            Agent (PC 2) ...
```

| Part | Where it runs | What it does |
|---|---|---|
| **Agent** (`run_agent.py`) | On every PC you want to manage | Announces itself on the network, shows a pairing PIN, streams the screen, runs commands |
| **Controller** (`run_controller.py`) | On your PC | Finds agents automatically and gives you the controls |

Devices are found with mDNS (zeroconf). Commands travel over a WebSocket on TCP port **8765**.

## Requirements

- Windows 10/11 (Linux works for development, with limits)
- Python 3.10+ (only to run from source or build the `.exe`; built `.exe` files need no Python)
- All PCs on the **same WiFi / network**

## Setup

### Option A: Run from source

```bat
git clone https://github.com/azhar-py/system-control.git
cd system-control
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
```

(Linux/macOS: `source .venv/bin/activate`.)

### Option B: Build standalone `.exe` files (Windows)

```bat
build_windows.bat
```

This creates `dist\SystemControlAgent.exe` and `dist\SystemControlController.exe`.
Copy the Agent `.exe` to each PC you want to manage (USB drive, shared folder, etc.).
PyInstaller can't build Windows `.exe` files from Linux, so run the build on Windows.

## Using the Agent (on each PC to be managed)

```bat
python run_agent.py            :: or double-click SystemControlAgent.exe
```

1. A small window appears with a **6-digit pairing PIN**. Keep it handy.
2. When Windows Firewall asks, allow access on **Private networks**.
3. Closing the window only minimizes it; the agent keeps running. Use **Quit agent** to stop it.

Agent options:

| Flag | Meaning |
|---|---|
| `--background` | Don't show the PIN window (use for auto-start) |
| `--install-startup` | Start the agent automatically when you log in to Windows |
| `--remove-startup` | Remove the auto-start entry |
| `--no-input` | Refuse remote mouse/keyboard control on this PC |
| `--dry-run` | Log actions instead of doing them (for testing) |
| `--port N` | Use a different port (default 8765) |

The PIN and trusted controllers are stored in `%APPDATA%\SystemControl\agent.json`.
To reset pairing, close the agent and delete that file.

## Using the Controller (on your PC)

```bat
python run_controller.py       :: or double-click SystemControlController.exe
```

1. **Find a device.** Agents on your network appear in the left list. If none show up, click
   **Add by IP...** and enter the PC's address (for example `192.168.1.25`).
2. **Pair once.** Click a device and enter the PIN shown on that PC. After this it reconnects
   automatically without a PIN.
3. **Use the controls:**

| Control | What it does |
|---|---|
| **Start screen view** | Live view of the remote screen. Choose Low / Medium / High quality (speed vs sharpness) |
| **Remote control** checkbox | Your mouse and keyboard go to the remote PC while you're over the screen view. Untick to get them back |
| **Change wallpaper** | Pick an image (up to 30 MB) and it becomes the remote desktop background |
| **Send message** | Shows a pop-up with your text on the remote PC |
| **Lock** | Locks the remote PC |
| **Sleep / Restart / Shut down** | Power actions (asks you to confirm first) |

## Troubleshooting

- **No devices listed**: check both PCs are on the same network. Some routers enable
  "client/AP isolation" which blocks PC-to-PC traffic; turn it off or use **Add by IP**.
- **Can't connect**: allow the agent through Windows Firewall (TCP 8765, and UDP 5353 for discovery)
  on the *Private* profile.
- **"Too many attempts"**: 5 wrong PINs lock that address for 60 seconds.
- **Clicks land in the wrong place**: the agent enables DPI awareness automatically; make sure you
  run the latest version. Only the primary monitor is controlled.
- **Remote control doesn't affect some windows**: Windows blocks input to apps running as
  administrator unless the agent is also run as administrator. Ctrl+Alt+Del and the login screen
  can't be controlled.
- **Screen view fails on Linux**: screen capture and input injection need an X11 session; Wayland
  is limited.

## Security

- Pairing needs a PIN shown only on the managed PC, and 5 failed tries lock out the sender.
- After pairing, the controller gets a random token, stored per device.
- **Traffic is not encrypted yet** (no TLS). Use it only on a trusted home or office network,
  never on public WiFi or over the internet.
- Run the agent only on PCs you own or are authorized to manage, and tell their users.
- Don't expose port 8765 to the internet.

## Project layout

```
agent/        agent.py (server, pairing, commands), actions.py (Windows actions),
              screen.py (capture), inputctl.py (mouse/keyboard)
controller/   controller.py (PyQt6 app)
common/       protocol.py (shared constants and helpers)
tests/        e2e.py (end-to-end test, runs the agent in dry-run mode)
run_agent.py, run_controller.py, build_windows.bat, requirements.txt
```

## Development

```bash
python tests/e2e.py     # starts a dry-run agent and drives it like a controller
```

### Protocol (JSON over WebSocket; screen frames are binary JPEG)

Agent sends `hello`, then the controller sends `pair {pin}` (first time) or `auth {token}`.
Commands after login: `info`, `screen_start {fps, quality, scale}`, `screen_stop`,
`set_wallpaper {data}`, `message {text}`, `lock`, `sleep`, `restart`, `shutdown`,
`mouse {action, x, y, button, dy}`, `key {key, mods}`, `type {text}`.

## License

MIT

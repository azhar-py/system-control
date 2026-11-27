# SystemControl

[![Build](https://github.com/azhar-py/system-control/actions/workflows/build.yml/badge.svg)](https://github.com/azhar-py/system-control/actions/workflows/build.yml)

Control Windows PCs on the same WiFi / LAN from one app. Open the **Controller**, see every PC
running the **Agent** (online or offline), and then:

- 🖥️ view their screen live
- 🖱️ control their mouse and keyboard
- 🖼️ change their desktop wallpaper
- 🔒 lock, sleep, restart or shut them down
- 💬 pop up a message on their screen

> **Use only on PCs you own or have permission to manage.** Read [Security](#security) first.

## ⬇️ Download (Windows)

No Python needed. Every push to `main` rebuilds these automatically:

| Program | Put it on | Download |
|---|---|---|
| **SystemControl Agent** | every PC you want to manage | [**SystemControlAgent.exe**](https://github.com/azhar-py/system-control/releases/latest/download/SystemControlAgent.exe) |
| **SystemControl Controller** | your own PC | [**SystemControlController.exe**](https://github.com/azhar-py/system-control/releases/latest/download/SystemControlController.exe) |

All builds and older versions: [Releases page](https://github.com/azhar-py/system-control/releases).

> Windows SmartScreen may warn about an unknown publisher because the programs are not code-signed.
> Click **More info → Run anyway**.

## Quick start

1. **On each PC to manage:** download and run `SystemControlAgent.exe`.
   - Allow the Windows Firewall prompt for **Private networks**.
   - Choose **Yes** when asked to start with Windows (so the PC is always available).
   - Note the **6-digit PIN** shown in its window.
2. **On your PC:** download and run `SystemControlController.exe`.
3. The managed PC appears in the list. Click it, enter the PIN **once**, and you're connected.

After pairing, everything is automatic: when a PC starts, its agent starts and the controller connects by itself.

## How it works

```
 Controller (your PC)  <---- WiFi / LAN ---->  Agent (PC 1)  [tray icon + window]
  device list + status                          Agent (PC 2)  ...
```

- The **Agent** runs in the system tray on each managed PC. It announces itself on the network (mDNS),
  streams the screen and runs commands over a WebSocket on TCP port **8765**.
- The **Controller** remembers your PCs, shows each as 🟢 Connected / 🟠 Not paired / ⚪ Offline, and keeps
  retrying every few seconds so a PC connects the moment it appears.

## The Agent (managed PC)

When started it shows a window and a **tray icon** (bottom-right of the taskbar):

- **Pairing PIN** to enter in the controller the first time (with *Copy PIN*).
- **Connected controllers** list, updated live.
- **Activity log** of everything that happens.
- **Start with Windows** checkbox.
- **Reset PIN / forget controllers** to revoke all access.
- Closing the window only hides it to the tray. Right-click the tray icon → **Quit** to stop the agent.

**Windows notifications** pop up on the managed PC whenever:

| Event | Notification |
|---|---|
| A controller connects / disconnects | "Controller connected: NAME (IP)" |
| Someone starts viewing the screen | "NAME is viewing this screen" |
| Remote mouse/keyboard is used | "NAME is controlling this PC" |
| Wallpaper is changed | "Wallpaper changed by NAME" |
| Lock / sleep / restart / shut down | "NAME requested: shutdown" |
| New pairing or a wrong PIN | "Paired with new controller…" / "Wrong PIN attempt…" |
| A message is sent | A message box with the text |

Agent options (run from a terminal, or add to a shortcut):

| Flag | Meaning |
|---|---|
| `--background` | Start hidden in the tray (used by auto-start) |
| `--no-gui` | Headless: no window or tray |
| `--no-input` | Refuse remote mouse/keyboard control on this PC |
| `--install-startup` / `--remove-startup` | Add / remove the Windows auto-start entry |
| `--dry-run` | Log actions instead of doing them (testing) |
| `--port N` | Use a different port (default 8765) |

Settings and the log live in `%APPDATA%\SystemControl\` (`agent.json`, `agent.log`).

## The Controller (your PC)

| Item | What it does |
|---|---|
| **Device list** | Remembers your PCs between runs. Colored dot + status: *Connected*, *Not paired - click to pair*, *Offline*, *Shut down*, *Restarting...*, *Asleep* |
| **Add by IP...** | Add a PC manually (use it if automatic discovery is blocked by your router) |
| **Remove** | Forget a PC and its pairing |
| **Start screen view** | Live view. Quality: Low / Medium / High (speed vs sharpness) |
| **Remote control** checkbox | Your mouse and keyboard go to the remote PC while over the screen view. Untick to get them back |
| **Change wallpaper** | Pick an image (up to 30 MB) and it becomes the remote desktop background |
| **Send message** | Shows a pop-up with your text on the remote PC |
| **Lock** | Locks the remote PC |
| **Sleep / Restart / Shut down** | Power actions (asks you to confirm first) |

When a PC shuts down, restarts or loses power, its entry turns **Offline** within seconds. When it comes
back (and its agent starts), the controller **reconnects automatically**, with no PIN needed.

## Run from source (developers)

```bash
git clone https://github.com/azhar-py/system-control.git
cd system-control
python -m venv .venv
.venv\Scripts\activate          # Linux/macOS: source .venv/bin/activate
pip install -r requirements.txt
python run_agent.py             # managed PC
python run_controller.py        # your PC
```

### Build the `.exe` files yourself

- **Automatically:** push to `main`. The GitHub Actions workflow in `.github/workflows/build.yml` runs the
  tests, builds both programs on a Windows runner, self-tests them, and publishes them to the
  [`latest` release](https://github.com/azhar-py/system-control/releases/latest). Push a tag like
  `v1.0.0` to publish a versioned release.
- **Manually (on Windows):** run `build_windows.bat`; the files appear in `dist\`.

PyInstaller can't build Windows programs from Linux or macOS.

## Troubleshooting

- **No devices listed**: both PCs must be on the same network. Some routers enable "client/AP isolation",
  which blocks PC-to-PC traffic. Turn it off or use **Add by IP**.
- **Shows Offline but the PC is on**: check the agent is running (tray icon) and Windows Firewall allows
  it (TCP 8765, and UDP 5353 for discovery) on the *Private* profile.
- **"Too many attempts"**: 5 wrong PINs lock that address for 60 seconds.
- **Agent says it could not run**: another copy is already using port 8765.
- **Clicks land in the wrong place**: only the primary monitor is controlled.
- **Remote control doesn't affect some windows**: Windows blocks input to apps running as administrator
  unless the agent is also run as administrator. Ctrl+Alt+Del and the login screen can't be controlled.
- **No notifications**: check Windows *Settings → System → Notifications* and that Focus Assist /
  Do Not Disturb is off.

## Security

- Pairing needs a PIN shown only on the managed PC; 5 failed tries lock out the sender.
- After pairing, the controller gets a random token stored per device. *Reset PIN* revokes all tokens.
- **Traffic is not encrypted yet** (no TLS). Use it only on a trusted home or office network, never on
  public WiFi or over the internet. Don't expose port 8765 to the internet.
- The agent always notifies the PC's user when someone connects, views the screen or takes control.
- Run the agent only on PCs you own or are authorized to manage, and tell their users.

## Project layout

```
agent/        agent.py (server, pairing, commands), ui.py (window, tray, notifications),
              actions.py (Windows actions), screen.py (capture), inputctl.py (mouse/keyboard)
controller/   controller.py (PyQt6 app: device list, auto-reconnect, remote screen)
common/       protocol.py (shared constants and helpers)
tests/        e2e.py (agent protocol), controller_flow.py (pair, offline, auto-reconnect)
build.py, build_windows.bat, .github/workflows/build.yml
```

Tests: `python tests/e2e.py` and (with `PYTHONPATH=.` and `QT_QPA_PLATFORM=offscreen`) `python tests/controller_flow.py`.

### Protocol (JSON over WebSocket; screen frames are binary JPEG)

The agent sends `hello`; the controller replies `pair {pin, name}` (first time) or `auth {token, name}`.
Commands after login: `info`, `screen_start {fps, quality, scale}`, `screen_stop`, `set_wallpaper {data}`,
`message {text}`, `lock`, `sleep`, `restart`, `shutdown`, `mouse {action, x, y, button, dy}`,
`key {key, mods}`, `type {text}`.

## License

MIT

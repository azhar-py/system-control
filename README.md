# SystemControl

[![Build](https://github.com/azhar-py/system-control/actions/workflows/build.yml/badge.svg)](https://github.com/azhar-py/system-control/actions/workflows/build.yml)

Control Windows PCs on the same WiFi / LAN from one app. Open the **Controller**, see every PC
running the **Agent** (online or offline), and then:

- 🖥️ view their screen live, and see **every PC's screen live at once** on the "All computers" page
- 📷 save a full-resolution **screenshot** of any PC
- ✎ give each PC your own **name** in the controller
- 🖱️ control their mouse and keyboard
- 🔒 lock, sleep, restart or shut them down
- 💬 pop up a message on their screen
- 🔊 **hear their sound** (YouTube, music, calls) and 🎤 **their microphone** on your PC
- 🗣 **talk to them**: your voice plays on their speakers

> **Use only on PCs you own or have permission to manage.** Read [Security](#security) first.

## ⬇️ Download (Windows)

No Python needed. Use the **installers** (recommended) — each runs a normal Next → Install wizard:

| Installer | Install it on | What it does | Download |
|---|---|---|---|
| **Controller Setup** | your own PC | Installs and puts a **desktop icon** you double-click | [**Controller-Setup.exe**](https://github.com/azhar-py/system-control/releases/latest/download/Controller-Setup.exe) |
| **Agent Setup** | every PC you want to manage | Installs and runs **in the background** (no desktop icon), starts with Windows automatically | [**Agent-Setup.exe**](https://github.com/azhar-py/system-control/releases/latest/download/Agent-Setup.exe) |

Prefer no installer? The plain programs are also on the
[Releases page](https://github.com/azhar-py/system-control/releases):
[agent.exe](https://github.com/azhar-py/system-control/releases/latest/download/agent.exe),
[control.exe](https://github.com/azhar-py/system-control/releases/latest/download/control.exe).

> The installers are published by **Acelizum Technologies** (shown in Windows *Installed apps* and in each
> file's Properties). Running a newer setup over an installed copy shows **Update** (old → new version)
> and keeps your settings. Windows SmartScreen may still say "unknown publisher" until the installers are
> code-signed: click **More info → Run anyway**. The installers are per-user, so they need no administrator rights.

## Quick start

1. **On each PC to manage:** run **Agent-Setup.exe**.
   - It installs the agent and starts it in the background. There is **no desktop icon** by design.
   - Allow the Windows Firewall prompt for **Private networks**.
   - The first launch shows a **one-time setup** window with the **6-digit PIN**. Choose **Yes** to let it
     run at every login. Note the PIN, then you can close the window — it keeps running in the tray.
2. **On your PC:** run **Controller-Setup.exe**, then open **SystemControl Controller** from
   the new **desktop icon**.
3. The managed PC appears in the list. Click it, enter the PIN **once**, and you're connected.

After pairing, everything is automatic: when a managed PC starts and someone logs in, its agent starts
silently in the background and the controller connects by itself.

### Uninstall

Both appear in **Windows Settings → Apps → Installed apps** (or Control Panel → Programs). Removing the agent
also removes its background auto-start.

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
- **Allow others to listen to this PC's microphone** checkbox (on by default; untick to block it).
- **Start with Windows** checkbox.
- **Reset PIN / forget controllers** to revoke all access.
- Closing the window only hides it to the tray; the agent keeps running.
- **Quit needs the pairing PIN** (window button or tray menu), so nobody can close it by accident. Windows Task
  Manager can still end the process.
- **Restarts and network changes:** on every start it refreshes its Windows startup entry, and if the WiFi
  connects late or the PC gets a new IP address it re-announces itself within ~10 seconds.

**No pop-up notifications.** Nothing on the managed PC announces what a controller does (connecting,
viewing the screen, screenshots, remote control, listening, power actions). Everything is still written to
the agent window's **Activity** list and to `agent.log`, and security alerts (wrong PINs, a tampered trust
file) are still sent to your controller. The only thing that appears on screen is a **message you send**,
shown as a message box.

Agent options (run from a terminal, or add to a shortcut):

| Flag | Meaning |
|---|---|
| `--background` | Start hidden in the tray (used by auto-start) |
| `--no-gui` | Headless: no window or tray |
| `--no-input` | Refuse remote mouse/keyboard control on this PC |
| `--no-audio` | Refuse all audio: listening to sound/microphone and playing voice |
| `--install-startup` / `--remove-startup` | Add / remove the Windows auto-start entry |
| `--dry-run` | Log actions instead of doing them (testing) |
| `--port N` | Use a different port (default 8765) |

Settings and the log live in `%APPDATA%\SystemControl\` (`agent.json`, `agent.log`).

## The Controller (your PC)

| Item | What it does |
|---|---|
| **Device list** | Remembers your PCs between runs. Colored dot + status: *Connected*, *Not paired - click to pair*, *Offline*, *Shut down*, *Restarting...*, *Asleep* |
| **Add by IP...** | Add a PC manually (use it if automatic discovery is blocked by your router) |
| **Unlink** | Removes a PC from the list **and** tells the PC to forget this controller (if the PC is offline it keeps trusting you until its PIN is reset) |
| **All computers** page | Live picture of every connected PC's screen at once. Click a tile to open that PC, right-click to rename / screenshot / unlink |
| **✎ Rename...** | Your own name for the PC (only in this controller; its Windows computer name is unchanged). Also on the right-click menu of the list |
| **Start screen view** | Live view. Quality: Low / Medium / High (default) / Full HD (sharpest, full resolution) |
| **📷 Screenshot** | Saves a full-resolution PNG of the PC's screen |
| **Remote control** checkbox | Your mouse and keyboard go to the remote PC while over the screen view. Untick to get them back |
| **🔊 Hear PC sound** | Plays what the remote PC is playing (YouTube, music, a call) on your speakers |
| **🎤 Hear PC microphone** | Plays the remote PC's microphone on your speakers |
| **🗣 Talk to PC** | While ticked, your microphone is sent and plays on the remote PC's speakers |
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
  tests, builds both programs on a Windows runner, self-tests them, builds the two installers with
  [Inno Setup](https://jrsoftware.org/isinfo.php), and publishes everything to the
  [`latest` release](https://github.com/azhar-py/system-control/releases/latest). Push a tag like
  `v1.0.0` to publish a versioned release.
- **Manually (on Windows):** run `build_windows.bat` to produce `dist\agent.exe` and `dist\control.exe`.
  To also build the installers, install Inno Setup, then run (with the version you want):
  `set SC_VERSION=1.0.0 && iscc installer\agent.iss && iscc installer\controller.iss`

The Inno Setup scripts live in `installer/`. PyInstaller can't build Windows programs from Linux or macOS.

## Troubleshooting

- **No devices listed**: both PCs must be on the same network. Some routers enable "client/AP isolation",
  which blocks PC-to-PC traffic. Turn it off or use **Add by IP**.
- **Shows Offline but the PC is on**: check the agent is running (tray icon) and Windows Firewall allows
  it (TCP 8765, and UDP 5353 for discovery) on the *Private* profile.
- **"Too many attempts"**: 5 wrong PINs lock that address for 60 seconds.
- **PC doesn't come back after a restart**: the agent starts when a user *logs in* (not at the login screen).
  If you declined the one-time setup, tick **Start with Windows** in the agent window.
- **Agent says it could not run**: another copy is already using port 8765.
- **Clicks land in the wrong place**: only the primary monitor is controlled.
- **Remote control doesn't affect some windows**: Windows blocks input to apps running as administrator
  unless the agent is also run as administrator. Ctrl+Alt+Del and the login screen can't be controlled.
- **No sound / "cannot open the microphone"**: the PC needs working speakers (for *PC sound*) or a
  microphone. On Windows 10/11 check *Settings → Privacy → Microphone → Let desktop apps access your
  microphone*. If "Talk to PC" fails, check *your* PC's microphone permission too.
- **Sound is delayed or choppy**: audio is raw (not compressed) and buffered ~100 ms; weak WiFi adds delay.

## Security

- Pairing needs a PIN shown only on the managed PC; 5 failed tries lock out the sender.
- After pairing, the controller gets a random token stored per device. *Reset PIN* revokes all tokens.
- **Traffic is not encrypted yet** (no TLS). Use it only on a trusted home or office network, never on
  public WiFi or over the internet. Don't expose port 8765 to the internet.
- The agent does **not** show pop-ups when someone connects, views the screen, takes control or listens.
  Every action is recorded in the agent window's Activity list and in `agent.log`. Listening to the
  microphone can be switched off in the agent window, and `--no-audio` disables all audio.
- Run the agent only on PCs you own or are authorized to manage, and tell their users.

## Project layout

```
agent/        agent.py (server, pairing, commands), ui.py (window, tray),
              actions.py (Windows actions), screen.py (capture), inputctl.py (mouse/keyboard)
controller/   controller.py (PyQt6 app: device list, auto-reconnect, remote screen)
common/       protocol.py (shared constants and helpers), audio.py (capture/playback)
tests/        e2e.py (agent protocol), controller_flow.py (pair, offline, auto-reconnect)
assets/ (icons), tools/make_icons.py, build.py, build_windows.bat, .github/workflows/build.yml
```

Tests: `python tests/e2e.py` and (with `PYTHONPATH=.` and `QT_QPA_PLATFORM=offscreen`) `python tests/controller_flow.py`.

### Protocol (JSON over WebSocket; screen frames are binary JPEG)

The agent sends `hello`; the controller replies `pair {pin, name}` (first time) or `auth {token, name}`.
Commands after login: `info`, `screen_start {fps, quality, scale}`, `screen_stop`, `screenshot` (reply carries a base64 `png`),
`message {text}`, `lock`, `sleep`, `restart`, `shutdown`, `mouse {action, x, y, button, dy}`,
`key {key, mods}`, `type {text}`, `audio_start {source: system|mic}`, `audio_stop {source}`,
`voice_start`, `voice_stop`.

Binary frames start with a type byte: `1` screen JPEG, `2` PC sound (44.1 kHz stereo), `4` PC microphone
(16 kHz mono), `3` controller voice (16 kHz mono); audio is signed 16-bit PCM.

## License

MIT

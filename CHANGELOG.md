# Changelog

## v0.2.1: New file names and icons
- Programs are now named **`agent.exe`** (managed PC) and **`control.exe`** (your PC).
- Both have their own **icon**: blue monitor for the agent, teal monitor with a pointer for the controller.
  The icons also appear on the program windows and in the agent's tray.

## v0.2.0: Agent window, notifications, auto-reconnect, automatic releases

### Agent (managed PC)
- **Tray icon and window.** The agent runs in the system tray. The window shows the pairing PIN
  (with a Copy button), the connected controllers, and a live activity log.
- **Windows notifications** on the managed PC when a controller connects or disconnects, starts viewing
  the screen, uses the mouse/keyboard, changes the wallpaper, runs lock/sleep/restart/shut down, pairs,
  or enters a wrong PIN.
- **Start with Windows.** Asked on first run, and available as a checkbox and the `--install-startup` flag.
- **Reset PIN / forget controllers** button to revoke all access and disconnect everyone.
- **Hide to tray.** Closing the window keeps the agent running; Quit is in the tray menu.
- **Port-in-use error.** A clear message if another copy of the agent is already running.
- New flags: `--background` (start hidden), `--no-gui` (headless), `--no-input`.
- Log file written to `%APPDATA%\SystemControl\agent.log`.

### Controller (your PC)
- **Remembers your PCs.** The device list is saved and shown at startup.
- **Online / offline status** with a colored dot: Connected, Not paired, Offline.
- **Shutdown awareness.** After a power command the entry shows Shut down, Restarting... or Asleep. A PC
  that loses power turns Offline within seconds.
- **Automatic reconnect.** Offline PCs are retried every few seconds and reconnect on their own when the
  agent starts, with no PIN needed after the first pairing.
- **Click to pair.** Clicking a not-yet-paired PC asks for its PIN. There is also a Pair button.
- **Remove** button to forget a PC and its pairing.
- **Add by IP** entries are merged with automatically discovered ones, and IP address changes are tracked.
- Online count in the list header (for example "2 online / 3").

### Remote control
- Remote mouse (move, click, double-click, drag, right-click, scroll) and keyboard (typing, special keys,
  Ctrl/Alt shortcuts) through a "Remote control" checkbox on the screen view.
- The agent notifies the PC's user when remote control starts.

### Downloads and build
- **GitHub Actions** builds `SystemControlAgent.exe` and `SystemControlController.exe` on every push to `main`.
- **Self-test** of the built programs before publishing, so a broken build is never released.
- **Release downloads.** The newest build is published to the `latest` release. Pushing a `v*` tag publishes a
  versioned release.
- README has direct download links and a build-status badge.
- `build.py` and `build_windows.bat` for building manually on Windows.

### Tests
- `tests/e2e.py`: agent protocol, pairing, commands, input and screen frames.
- `tests/controller_flow.py`: pair, go offline, reconnect automatically, shutdown note.

## v0.1.0: First version
- Controller device list with automatic network discovery.
- PIN pairing with a stored token, and lockout after 5 wrong PINs.
- Live screen view with quality presets.
- Change wallpaper, lock, sleep, restart, shut down, send message.

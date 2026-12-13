# Changelog

## Unreleased
- **Controller: 🔊 Listen** replaces the three sound buttons: one click and what the PC is playing
  (YouTube, music, calls) plays on your speakers; click again to stop. Works with v0.5.0 agents too.
- **Agent: Allow others to listen to this PC's sound** checkbox (on by default). Unticking it refuses
  *Listen* and cuts off anyone listening right now. `--no-sound` (or the old `--no-audio`) blocks it
  whatever the checkbox says.
- **Removed: Hear PC microphone and Talk to PC.** The agent no longer records its microphone or plays
  a controller's voice (`voice_*` commands and the microphone checkbox are gone).

## v0.5.0: Live wall, rename, screenshots, updates
- **Controller: live "All computers" page.** Every connected PC's screen moves live in its tile (small,
  light stream), so you can watch all PCs at once. Opening a PC switches to its full view.
- **Controller: rename computers.** "✎ Rename..." on the PC page, or right-click a PC in the list or on
  a tile. The name is yours (kept in the controller); the PC's own name is shown next to it.
- **Controller: sharper screen.** New *Full HD (sharpest)* quality, *High* is now the default, colour text
  is no longer smeared (no JPEG chroma subsampling at high quality), and the picture is drawn at your
  screen's real pixel density (sharp on 125%/150% displays; mouse mapping adjusted to match).
- **Controller: 📷 Screenshot** saves a full-resolution PNG of the PC's screen.
- **Removed: change wallpaper** (controller button and agent command).
- **Agent: no pop-up notifications.** Controller actions (connect, view, screenshot, remote control,
  listening, power) are no longer announced on the managed PC. They are still recorded in the agent's
  Activity list and `agent.log`, and security alerts still reach the controller. A sent message still
  shows as a message box.
- **Agent: version shown** in the window, title bar and tray tooltip; both programs carry version and
  publisher details in their file properties.
- **Installers: publisher Acelizum Technologies** (http://acelizumtechnologies.com), and running a newer
  setup over an installed copy shows **Update** from the old to the new version (or *Reinstall* for the
  same version). The running program is stopped first so its file can be replaced.
- Non-tag builds now carry the real version number instead of 0.0.0.

- **Controller: "All computers" overview.** The right side shows every PC as a tile (connected first);
  click one to open it in the same window, "← All computers" goes back.
- **Agent: one-time PINs.** After a controller pairs, the agent makes a new PIN, so a PIN someone saw
  earlier can't be used to pair later.
- **Agent: no false alarm after pairing.** Pairing no longer triggers "trust file changed outside the app".
- **Agent: network-wide PIN guessing limit.** 15 wrong PINs within a minute from any mix of addresses
  pauses new pairing for a minute (already-paired controllers still connect).
- Old wrong-PIN records are now cleared, and the apps report the right version number.

## v0.4.2: Shorter installer names
- Installers are now named **Controller-Setup.exe** and **Agent-Setup.exe** (was
  SystemControl-Controller-Setup.exe / SystemControl-Agent-Setup.exe).

## v0.4.1: Windows installers
- Proper **setup programs** built with Inno Setup, so there is a real install step:
  - **SystemControl-Controller-Setup.exe** installs the controller and creates a **desktop icon**.
  - **SystemControl-Agent-Setup.exe** installs the agent to run **silently in the background** with
    auto-start, and deliberately creates **no desktop icon**.
- Both installers are per-user (no administrator rights needed) and show up in Windows "Installed apps"
  for a clean uninstall; removing the agent also removes its auto-start.
- The plain `agent.exe` / `control.exe` are still published for anyone who prefers no installer.
- CI now builds and publishes the installers alongside the programs.

## v0.3.1: Silent background agent, protected Quit, Unlink
- **One-time permission.** The first run asks a single question explaining everything the agent may do. After
  *Yes* the agent starts with Windows silently in the background and never asks again.
- **Self-healing auto-start.** Each start refreshes the Windows startup entry, so moving or updating
  `agent.exe` does not break it.
- **Quit needs the PIN.** The agent can't be closed by accident or by someone at the PC; closing the window
  only hides it.
- **Network changes.** If the WiFi connects late after boot or the PC gets a new IP address, the agent
  re-announces itself within about 10 seconds, so the controller finds it again.
- **Unlink.** The controller's *Unlink* button removes the PC and also makes the agent forget that
  controller. The agent shows a notification.

## v0.3.0: Sound and voice
- **Hear PC sound**: what the managed PC plays (YouTube, music, calls) plays on your PC. It records the
  speakers' output, so no extra hardware or cable is needed.
- **Hear PC microphone**: the managed PC's microphone plays on your PC.
- **Talk to PC**: your microphone is sent and plays on the managed PC's speakers.
- The agent shows a Windows notification when anyone listens or speaks, and logs it in its activity list.
- Agent window checkbox **Allow others to listen to this PC's microphone**, and a `--no-audio` flag to
  refuse all audio.
- Buttons are disabled when the PC is offline, audio stops when you switch PCs or the PC goes offline, and
  a clear message appears if a sound card or microphone is missing.
- Protocol: binary frames now start with a type byte (screen frames included), so the controller and agent
  must both be v0.3.0 or newer.
- New dependencies: `soundcard`, `numpy` (bundled in the .exe files).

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

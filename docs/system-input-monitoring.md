# System-wide input monitoring and background mode

Behavioral verification used to see only keys typed inside the app window. This
change makes it system-wide, and keeps the app running after its window is
closed.

## What it does

- A menu bar entry (macOS) or tray entry (Windows, Linux) stays after the window
  is closed. Closing the window hides it. **Open** shows it again. **Quit**
  stops everything.
- The entry shows the session state and the monitoring state and offers
  **Lock vault** and **Monitor keyboard and mouse timing**.
- When monitoring is on, a separate Python process
  (`apps/desktop/services/input_monitor.py`, using `pynput`) reads key press and
  release times and counts mouse events in every application.
- Timing windows of 100 key presses go to the same verification path as before
  (`live-behavior` bridge, `samples` command). Nothing new is trusted: the
  backend session and the vault still decide, and AI output never grants access.
- The vault idle timer now uses system-wide idle time. Before, only activity in
  the app window counted, so working in a browser for five minutes could lock
  the vault.

## What it never does

- It never records which key was pressed. The key is held in memory only to pair
  a release with its press, and then dropped. Only `dwell_ms`, `down_down_ms` and
  `flight_ms` leave the process. The desktop app rejects any message with other
  fields.
- Mouse events are only counted for an activity signal. Positions are not read.
- It is off until the user turns it on, after a dialog that says the above. The
  choice is remembered in `input-monitor.json` in the user data folder.
- The process stops when the desktop app stops (it exits when its input closes).

## macOS permission

macOS asks for **Input Monitoring**. Accessibility is not needed. If it is
denied the menu says `permission needed` and nothing is captured. Grant it in
System Settings, Privacy and Security, Input Monitoring, for the app that starts
Heisenberg (during development this is the Terminal that runs `npm run
desktop:start`), then turn monitoring off and on again.

`pynput` prints `This process is not trusted` on macOS. This message is
misleading for the Input Monitoring case and can be ignored.

## Limits

- Secure text fields (password boxes) may hide key events from every program.
  Timing from those fields is not available.
- Verification needs a trusted session and an enrolled timing profile. Without
  them monitoring is on but nothing is verified.
- If the window is hidden, Chromium may slow the page's timers. Session checks
  keep working, only slower.
- The tray icon is a black template image. It is clear on macOS and on a light
  taskbar, and hard to see on a dark Windows taskbar.

## Checks

- `python -m pytest tests/unit/test_input_monitor.py`
- In `apps/desktop/ui/app-ui-kit`: `npm run test:input-monitor` and
  `npm run test:background` (needs `npm run build` of the web app).
- By hand: see `apps/browser-extension/TESTING.md`, section 4c.

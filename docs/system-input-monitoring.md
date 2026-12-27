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

## Attention mode

Idle time is system-wide: no key, mouse or scroll event anywhere.

| Idle | What happens |
|---|---|
| under 2 minutes | Normal. Several elevated windows in a row are needed to restrict the session. |
| 2 minutes | The vault locks, before anyone is back at the keyboard. |
| Input returns after that gap | Attention mode. One elevated window is enough to restrict the session (it then follows the normal recovery: fresh fingerprint, three attempts, then revoked). |
| 5 minutes | The vault locks if it is still open, also when monitoring is off. |

While attention mode is on, autofill releases nothing. **It only ends with
evidence, never with time:**

- a window of about 100 keys that matches the owner's typing profile, or
- a fresh fingerprint.

Either way the vault stays locked until the master password is entered.

Asking to fill while attention is on (clicking a login field, or **Verify with
fingerprint now** in the menu bar entry) asks the backend for a step-up
(`POST /v1/sessions/{id}/step-up`). That moves the session to the same
restricted state a behavioral restriction uses, the Heisenberg window comes
forward and the person scans a fingerprint. The existing recovery applies: three
attempts, then the session is revoked. The menu bar entry shows
`Typing check: n/100 keys` while attention is on.

A restriction that happens during attention, or right after a step-up, is
uncertain evidence (one window is enough, and the typing model is sensitive to
typing speed). The person then has a grace period of 30 seconds to scan a
fingerprint before the browser extension signs out the sites it filled. A fingerprint inside
that time changes nothing on those sites. Any other restriction, and sign-out,
revocation or expiry, close the sites at once.

For a demonstration the times can be shortened with environment variables, in
milliseconds (5 000 to 3 600 000, otherwise the default is used). The grace
period accepts up to 600 000:

```sh
HEISENBERG_ATTENTION_IDLE_MS=15000 HEISENBERG_STEPUP_GRACE_MS=20000 npm run desktop:start
```

`HEISENBERG_ATTENTION_MS` from the first version is no longer used.

Limits: attention mode only exists while monitoring is on. A takeover with no
idle gap is caught only by the normal multi-window policy. Someone who only
uses the mouse, or types fewer than about 100 keys, is not judged by the typing
model, but cannot get a password out of the vault without a fingerprint. Sites
that were already open stay open until the grace period ends or the session is
restricted.

## Coming back from a locked screen or sleep

The vault locks as soon as the screen locks or the computer sleeps. The session
stays open meanwhile. When the screen is unlocked, the desktop asks the backend
for the same step-up as above, with or without monitoring: the Heisenberg window
comes forward, autofill releases nothing and the person has the grace period of
30 seconds to scan a fingerprint. In time, the filled sites stay signed in.
Otherwise the extension signs them out. The session itself stays restricted until
a fingerprint is given or it expires.

The operating system password alone is not accepted as proof, because someone
else may know it. If the backend cannot be reached after waking up, the session
ends and the sites are signed out. The vault needs the master password in every
case.

## Ending browser sessions when the session is lost

The browser extension remembers which sites it filled a credential on (origin
and time only, for 24 hours, at most 100). While the browser runs it keeps one
native messaging connection open and asks the desktop for its session status
every two seconds. When the desktop session stops being trusted (restricted by
risk, revoked, expired or signed out) the extension:

1. deletes the cookies of the sites it filled, and
2. reloads their open tabs, so a page that was signed in comes back signed out.

It acts once per new restriction. A first sighting, a restarted desktop app or a
lower counter only update what it remembers. It never reads cookie values, and
never touches a site it did not fill. Cookies belong to a host, not a port, so
on `127.0.0.1` all demo portals share one jar.

This needs three extra extension permissions: `cookies`, `storage` and `alarms`
(the last one reconnects the watch after the browser stops the worker). Limits:
sites that keep their session in page storage or tokens instead of cookies are
reloaded but not signed out, and a session that the browser did not record a
fill for is not closed.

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
- In `apps/desktop/ui/app-ui-kit`: `npm run test:input-monitor`,
  `npm run test:background` and `npm run test:screen-lock:desktop` (the last two
  need `npm run build` of the web app, the last one also a free backend port).
- By hand: see `apps/browser-extension/TESTING.md`, section 4c.

### Unplugging the box (simulator)

The box is simulated in software, so the menu bar entry has **Unplug box (simulator)**.
Unplugging ends the signed-in session, locks the vault and counts a new restriction
at once, without the grace period used for uncertain behavioral evidence, so the
extension signs out the sites it filled. While unplugged, sign-in, enrollment,
reauthentication, vault access and autofill are refused. Plugging it back in does
not sign anyone in: it takes the fingerprint and master password again. The switch
is not stored, so the app starts with the box plugged in. Nothing here detects real
hardware. A physical box would call the same path when its connection drops.

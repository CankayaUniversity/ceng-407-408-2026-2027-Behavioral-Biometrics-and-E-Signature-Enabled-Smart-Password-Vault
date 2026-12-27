# Manual test of browser autofill (FILL-01, FILL-02)

A teammate should reach a working fill in under 10 minutes on a Mac with Chrome
or Edge. Use synthetic data only. Every command runs from the repository root
unless it says otherwise.

## Before you start

- macOS with Chrome or Edge, opened at least once by your user.
- Python 3.11+ and Node 24. The backend and desktop app are set up as in the
  [README quick start](../../README.md#quick-start).
- Port 8000 (backend), 8765 and 8766 (demo sites) are free.

## 1. Start the app (about 3 minutes)

1. Start the backend and the desktop app as in the quick start. Leave both
   running.
2. In Heisenberg choose **Enrollment**, create an account, sign in with the
   simulated fingerprint, and open **Vault**. Create a vault and unlock it.
3. Add one entry. Title `Demo account`, **Website** `http://127.0.0.1:8765/`,
   a synthetic username and password.

If Login shows a failure and the backend log shows `403` for
`/v1/auth/challenges`, the app remembers a device that this backend does not
know (for example after the backend database was recreated). Quit the app, move
`simulator-device.v1.enc` and `behavioral-profiles` out of
`~/Library/Application Support/Electron/`, start it again and enroll anew.

## 2. Install the browser pieces (about 2 minutes)

```sh
python3 apps/browser-extension/install_host.py
```

It registers the host for every browser you have and prints the extension ID.
The ID is the same on every machine because the manifest pins a public key.

1. Open `chrome://extensions` (or `edge://extensions`), switch **Developer mode**
   on, choose **Load unpacked** and select `apps/browser-extension/chromium`.
2. The card must read **Heisenberg Vault Autofill 0.2.0** and show the ID that
   the script printed. A different ID means another copy of the extension is
   loaded. Remove it and load this folder.
3. Check the setup:

```sh
python3 apps/browser-extension/install_host.py --check
```

Every line must start with `ok`. A line `note ... desktop app is not running`
means the desktop app is closed. Fix any `FAIL` line before going on. It tells
you what to do.

## 3. Start the demo sites (1 minute)

```sh
python3 apps/browser-extension/demo/serve.py
```

It serves the same pages on two different origins: `http://127.0.0.1:8765/`
(has the saved login) and `http://127.0.0.1:8766/` (does not).

## 4. Checks

Open each page in the browser where you loaded the extension. Reload a page after
loading or reloading the extension. Do not submit forms.

| # | Do | Expect |
|---|---|---|
| 1 | Open `http://127.0.0.1:8765/`. Click **Username**. | A small list under the field shows `Demo account`. No password is shown. |
| 2 | Press the down arrow, then Enter. | Both fields fill with your synthetic values. The list closes. |
| 3 | Reload. Click **Password**. Click `Demo account` with the mouse. | The list sits under the password field. Both fields fill. |
| 4 | Reload. Click **Username**, then press Escape. | The list closes. Nothing is filled. |
| 5 | Open `http://127.0.0.1:8766/` and click **Username**. | Nothing appears. This origin has no saved login. |
| 6 | Open `http://127.0.0.1:8765/decoy.html` and click **Username**. | Nothing appears. The form sends its data to another origin. |
| 7 | Open `http://127.0.0.1:8766/decoy.html` and click **Username**. | Nothing appears. |
| 8 | In Heisenberg lock the vault. On the demo page reload and click **Username**. | A notice says Heisenberg is locked. Nothing is filled. Unlock again before going on. |
| 9 | On the demo page click **Username** so the list shows. In Heisenberg lock the vault. Then press the down arrow and Enter in the browser. | If the list is still open, a locked notice appears. If it already closed, nothing happens. Either way nothing is filled. Unlock again. |
| 10 | Quit the desktop app. On the demo page click **Username**. | Nothing appears and the page is unaffected. Start the app again, unlock the vault. |
| 11 | Click the toolbar icon of the extension on the demo page. | The popup lists `Demo account`. Choosing it fills the form. |
| 12 | If you can raise a suspicious-activity restriction in **Security Status**, click **Username** while it is restricted. | A locked notice. Nothing is filled. Skip this one if you cannot trigger it. The automated tests cover it. |

A wrong result in any row is a bug. Write down the row, what you saw, and the
last lines of the backend log.

## 4b. Demo portals (sign-in and takeover demo)

Three fictional portals for the presentation scenario: a campus mail
(`Kampüs Posta`), a student portal (`Webonline`) and a student information system
(`SQL Öğrenci Bilgi Sistemi`). Each is its own origin with a real login and a session
cookie. All data is synthetic and nothing leaves this machine.

```sh
python3 apps/browser-extension/demo/serve_portals.py
```

The script prints the three addresses and the username for each. The synthetic
username and password of each portal are in
`apps/browser-extension/demo/portal_accounts.json`. The script never prints
them.
Save one vault entry per portal in Heisenberg, with **Website** set to the
printed address (for example `http://127.0.0.1:8771`). Use `serve_portals.py
PORT1 PORT2 PORT3` if a port is taken, and save the entries with the matching
addresses.

| # | Do | Expect |
|---|---|---|
| P1 | Open each portal and click **Username**. | The list shows that portal's entry. |
| P2 | Choose it with the arrow keys and Enter, then press **Giriş yap**. | Both fields fill. The portal opens and shows `Oturum açık`. |
| P3 | Click **Çıkış**. | You land on the login page with `Çıkış yaptınız`. |
| P4 | Sign in again, then delete the portal's session cookie in the browser developer tools. | Within about 2 seconds the page shows `Oturum sonlandırıldı` and returns to the login page with a notice. |

Open sessions check themselves every 2 seconds, so a session that is ended from
outside is visible at once. This is what the risk response will use later.

## 4c. Background mode and system-wide monitoring

Start the desktop app from `apps/desktop/ui/app-ui-kit` with
`HEISENBERG_PYTHON=<repo>/.venv/bin/python npm run desktop:start`. Install the
Python dependencies first (`pip install -r requirements.txt`). Sign in and unlock
the vault as usual.

| # | Do | Expect |
|---|---|---|
| M1 | Look at the macOS menu bar. | A small circle icon with a keyhole. Its menu shows `Session: trusted` and `Input monitoring: off`. |
| M2 | Close the app window with the red button. | The window goes away. The icon stays. Browser autofill still works. |
| M3 | Click the icon, then **Open Heisenberg Vault**. | The same window returns, still signed in. |
| M4 | Choose **Monitor keyboard and mouse timing**. | A dialog explains that only timings are read. Choose **Turn on**. The menu now says `Input monitoring: on`. If macOS asks for Input Monitoring, allow it, turn monitoring off and on again. |
| M5 | Work in the browser for more than 5 minutes without touching the app window. | The vault stays unlocked while you keep working (system-wide idle). It locks about 2 minutes after you stop, or 5 minutes with monitoring off. |
| M6 | Choose **Lock vault** in the menu. | The vault locks. Autofill refuses. |
| M7 | Choose **Quit**. | The app and the icon disappear. `pgrep -f input_monitor` prints nothing. |

Details are in `docs/system-input-monitoring.md`.


## 4d. Attention mode (demo timing)

Start the desktop app with short times and turn monitoring on (section 4c):

```sh
HEISENBERG_ATTENTION_IDLE_MS=15000 HEISENBERG_STEPUP_GRACE_MS=20000 HEISENBERG_PYTHON=<repo>/.venv/bin/python npm run desktop:start
```

| # | Do | Expect |
|---|---|---|
| A1 | Do not touch the keyboard or mouse for 20 seconds. | The vault locks after about 15 seconds. The session stays trusted and the portals stay signed in. |
| A2 | Move the mouse. Open a demo portal and click **Username**. | A notice asks you to scan your fingerprint. Nothing is filled. The Heisenberg window comes forward and asks for a fingerprint. The menu shows `Attention: confirming it is you` and `Typing check: n/100 keys`. |
| A3 | Scan the fingerprint, unlock the vault with the master password, click **Username** again. | Autofill works. The open portals stayed signed in. |
| A4 | Repeat A1. Type about 100 keys with your normal rhythm in any app (no fingerprint), then unlock the vault with the master password and try autofill. | A match ends attention. Autofill works once the vault is unlocked. |
| A5 | Repeat A1. Wait a long time (a minute or more) with mouse movement only, then click **Username**. | Time alone does not end attention: the fingerprint is still asked for. |
| A6 | Repeat A1. Let someone else type about 100 keys. | The session becomes restricted and the app asks for a fresh fingerprint. The portals are signed out only after the grace period (20 seconds here) if nobody scans. Needs an enrolled timing profile. |
| A7 | At A2, do not scan and wait. | After the grace period the portal tabs reload and show their login page. |
| A8 | Choose **Verify with fingerprint now** in the menu bar entry while trusted. | The same fingerprint request starts. |

## 4e. Ending portal sessions on risk

Start the portals (section 4b) and the desktop app. Sign in to two portals with
autofill so the extension has filled both.

| # | Do | Expect |
|---|---|---|
| S1 | Keep both portals open and signed in. Cause a restriction: with attention mode (section 4d) let someone else type, or sign out in Heisenberg. | Within about 5 seconds both portal tabs reload and show their login page with a notice. |
| S2 | Open a site you did not sign in to with Heisenberg, in another tab, before S1. | It stays signed in. |
| S3 | In the browser developer tools, Application, Cookies, check the portal host after S1. | The portal cookies are gone. |
| S4 | Sign in to Heisenberg again and fill a portal. | Autofill works again and the portal opens. |
| B1 | With two portals filled, choose **Unplug box (simulator)** in the menu bar entry. | The Heisenberg window comes forward and is signed out. The menu shows `Box: unplugged (simulator)`. Within about 5 seconds both portal tabs show their login page. |
| B2 | While unplugged, try to sign in and try autofill. | Sign-in is refused with the simulator disconnected message. Nothing is filled. |
| B3 | Choose **Plug box back in (simulator)**, sign in with the fingerprint and master password, fill a portal. | Autofill works again. Plugging in alone does not sign you in. |

## 5. When something does not work

| You see | Try |
|---|---|
| `--check` says `registered for a different extension` | Run `install_host.py` again. You loaded another copy of the extension. |
| `--check` says the host is not registered for Edge or Chrome | Open that browser once, then run `install_host.py` again. |
| No list appears anywhere | Reload the page after reloading the extension. Check the card on the extensions page for errors under **Service worker**. |
| The list says `could not be reached` | Open the desktop app and sign in. |
| Port in use when starting `serve.py` | `serve.py 9001 9002` uses other ports. Save the entry with the matching first URL. |

## 6. Automated tests

In `apps/desktop/ui/app-ui-kit`:

```sh
npm run test:autofill            # desktop bridge: origins, tickets, session, lock, restriction
npm run test:autofill:browser    # extension in Chromium with a disposable host
```

and from the repository root:

```sh
python3 -m pytest tests/unit/test_browser_extension_install.py
```

The browser tests need Playwright Chromium. If your installed Chromium is a
different version, set `HEISENBERG_TEST_CHROMIUM` to its executable.

# FILL-01 / FILL-02 Desktop Browser Autofill

The unpacked extension targets **Chrome and Edge on macOS**. It uses the same
desktop vault and its current backend session checks. Click a username or
password field on a matching site and choose a saved login from the inline
suggestion (FILL-02), or pick it in the toolbar popup (FILL-01). The extension
leaves submission to the user.

## Inline suggestion (FILL-02)

- The list opens only after a real mouse click on the sign-in field of a
  supported form. Page load, script focus and script-made clicks do nothing and
  never contact the desktop. Use the arrow keys and Enter, or click an entry.
  Escape, scrolling, resizing or clicking elsewhere closes it.
- The list shows titles only. The password is requested after you choose an
  entry, and only a real click or key press counts. It goes to the extension's
  isolated script and into the form, never to the page's own scripts before
  that point.
- A site with no saved login shows nothing. A locked vault or an unauthorized
  session shows a short notice and fills nothing.
- The suggestion lives in the browser's top layer inside a closed shadow root,
  so page styles and scripts cannot restyle or read it.
- The extension needs access to HTTPS sites and loopback HTTP because the
  suggestion must work without opening the toolbar popup. It only acts on the
  top-level document, and asks the desktop for the origin the browser reports,
  not one supplied by the page.

## Fingerprint before every fill (optional)

Off by default. **Ask for a fingerprint before every fill** in the desktop menu bar
entry turns it on. Choosing a login then opens a small Heisenberg window, and the
form is filled only after the scan. Submitting the form stays with the user.

- The device signs a fresh local challenge for one fill. The vault stays unlocked,
  the session does not change and the backend records nothing about the fill.
- Cancelling, 30 seconds without an answer, a locked vault or a restricted session
  fill nothing.
- Turning the setting off takes a fingerprint too.
- The toolbar popup closes when another window is clicked, so with the setting on
  it points to the login field instead.
- The scan is simulated: until the physical device exists, anybody at the computer
  can press the button.
- An installed copy of `native_host.py` from before this change waits only 10
  seconds. Run the installer again.

## Signing out filled sites

The extension remembers which sites it filled (origin and time only, for 24
hours). While the browser runs it asks the desktop for the session status. When
the session is restricted, revoked, expired or signed out, it deletes the cookies
of those sites and reloads their tabs. It never reads cookie values and never
touches a site it did not fill. Sites that keep their session in page storage or
tokens are reloaded but stay signed in. This needs the `cookies`, `storage` and
`alarms` permissions. Details are in
[system monitoring](../../docs/system-input-monitoring.md#ending-browser-sessions-when-the-session-is-lost).

## Install for a local demo

The step-by-step test with expected results is in [TESTING.md](TESTING.md).

1. Build and start Heisenberg Electron and its backend as described in
   [the desktop guide](../desktop/README.md).
2. Register the local host for every Chrome or Edge profile you have. The
   extension ID is fixed because the manifest pins a public key, so no ID needs
   copying.

   ```sh
   python3 apps/browser-extension/install_host.py
   ```

   `install_host.py chrome` or `edge` picks one browser. Pass an extension ID as
   a second argument only for a copy of the extension that has another key.
   `--check` reports what is registered and whether the desktop app answers.
   `--uninstall` removes the registration. The installer writes the executable and
   the user-level host manifest.
3. Open `chrome://extensions` or `edge://extensions`, enable Developer mode, and
   use **Load unpacked** with the `chromium` directory next to this document.
4. Start the demo sites from the repository root. They serve the same pages on
   two origins, the second one with no saved login.

   ```sh
   python3 apps/browser-extension/demo/serve.py
   ```

5. Sign in and open **Vault** in Heisenberg. Save a synthetic username and password
   with **Website** set to `http://127.0.0.1:8765/`, and keep the vault unlocked.
   Open that address in the browser and click the username field, or use the
   toolbar popup. Both fields should fill. Lock the vault to confirm the
   extension refuses another attempt. `http://127.0.0.1:8765/decoy.html` and the
   `8766` origin must show no suggestion.
6. For the presentation, `python3 apps/browser-extension/demo/serve_portals.py`
   starts three fictional portals (mail, student portal, student information system) with real
   login sessions. `TESTING.md` section 4b lists the checks.

## Supported forms and security

- The browser grants access to the current tab when the user invokes the
  extension. Only the current top-level document is eligible. The extension
  rechecks the document and site before filling. Iframes, ambiguous forms,
  cross-origin form actions, hidden fields, and new-password forms are outside this demo.
- The desktop matches the scheme, hostname and port of the saved Website URL.
  HTTPS sites and loopback HTTP demo sites are supported. The demo fills a
  same-origin POST form with one recognizable username and password field.
- The browser's host allowlist permits the installed extension ID. The host
  contacts Electron through a user-private Unix socket. This interface assumes
  the OS account and other processes running as that user are trusted.
- The list returns titles and record IDs. A short-lived, one-use selection is
  tied to the selected site and vault generation. The desktop validates the
  live session, vault state and credential site again before delivery. Lock or
  restriction while the read is pending discards the result. A password already
  placed in a web form is under that site's control.
- The selected username and password travel locally from Electron to the
  installed extension and into the target form. They are not sent to the
  backend, written to extension storage, or logged.

## Other browsers

Safari needs a containing macOS app and a signed Safari Web Extension with a
native message handler. That packaging and transport are separate work. Firefox
also needs its own host registration and browser testing. The current release
has no Safari or Firefox installer. Windows and Linux desktop host packaging is
outside this macOS demo.

- [Chrome native messaging](https://developer.chrome.com/docs/extensions/develop/concepts/native-messaging)
- [Edge native messaging](https://learn.microsoft.com/en-us/microsoft-edge/extensions/developer-guide/native-messaging)
- [Safari Web Extension native messaging](https://developer.apple.com/documentation/safariservices/messaging-between-the-app-and-javascript-in-a-safari-web-extension)

## Verification

The inline suggestion has browser tests that use a disposable native host
instead of the desktop app. In `apps/desktop/ui/app-ui-kit`, run
`npm run test:autofill:inline`. It needs Playwright Chromium. If your installed
Chromium version differs, set `HEISENBERG_TEST_CHROMIUM` to its executable.
The tests cover a real and a synthetic click, keyboard selection, wrong site,
hidden password field, cross-origin form action, iframe, locked vault, expired
credential and the toolbar flow.

In `apps/desktop/ui/app-ui-kit`, run `npm run test:autofill` for the local host
and origin/selection tests, including expiry, restriction and lock handling.
`npm run test:autofill:browser` runs the browser tests against a disposable host.
`python3 -m pytest tests/unit/test_browser_extension_install.py` tests the installer. With Playwright Chromium and the backend Python
requirements installed, run `HEISENBERG_TEST_AUTOFILL=1 npm run test:vault:desktop`
after the web build. The smoke test uses a separate browser profile, host
registration, socket, backend database and vault. Set `HEISENBERG_LOCAL_BACKEND_PORT`
if the default test port is occupied.

# FILL-01 Desktop Browser Autofill

The unpacked extension targets **Chrome and Edge on macOS**. It uses the same
desktop vault and its current backend session checks. Select a matching stored
login in the toolbar popup to fill the page. The extension leaves submission to
the user.

## Install for a local demo

1. Build and start Heisenberg Electron and its backend as described in
   [the desktop guide](../desktop/README.md).
2. Open `chrome://extensions` or `edge://extensions`, enable Developer mode, and
   use **Load unpacked** with the `chromium` directory next to this document.
   Copy the **Heisenberg Vault Autofill** extension ID shown by that browser.
3. From the repository root, register the local host. For Edge, replace
   `chrome` with `edge` and use the ID shown in Edge.

   ```sh
   python3 apps/browser-extension/install_host.py chrome EXTENSION_ID
   ```

   The installer writes the executable and that browser's user-level host
   manifest. Re-run it with the new ID if the unpacked extension is moved.

4. Start the included test page from the repository root.

   ```sh
   python3 -m http.server 8765 --bind 127.0.0.1 --directory apps/browser-extension/demo
   ```

5. Sign in and open **Vault** in Heisenberg. Save a synthetic username and password
   with **Website** set to `http://127.0.0.1:8765/`, and keep the vault unlocked.
   Open that address in the browser, click **Heisenberg Vault Autofill**, and select
   the saved login. Both fields should fill. Lock the vault to confirm the
   extension rejects another attempt after reloading the test page.

## Supported forms and security

- The browser grants access to the current tab when the user invokes the
  extension. Only the current top-level document is eligible. The extension
  rechecks the document and site before filling. Iframes, ambiguous forms,
  cross-origin form actions, and new-password forms are outside this demo.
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

In `apps/desktop/ui/app-ui-kit`, run `npm run test:autofill` for the local host
and origin/selection tests. With Playwright Chromium and the backend Python
requirements installed, run `HEISENBERG_TEST_AUTOFILL=1 npm run test:vault:desktop`
after the web build. The smoke test uses a separate browser profile, host
registration, socket, backend database and vault. Set `HEISENBERG_LOCAL_BACKEND_PORT`
if the default test port is occupied.

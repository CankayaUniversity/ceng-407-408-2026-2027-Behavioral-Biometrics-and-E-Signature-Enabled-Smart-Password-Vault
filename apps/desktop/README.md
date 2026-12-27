# Heisenberg Vault Desktop

The Electron and React desktop app of Heisenberg Vault: simulated-device sign-in,
the local password vault, continuous keystroke verification, browser autofill and
the phone link. For a first run of the whole system, start with the
[main README](../../README.md).

## What it covers

- Local user and device enrollment, and separate deterministic UI mock scenarios.
- Sign-in with a fresh challenge signed by the simulated fingerprint device, and
  reauthentication after a restriction.
- A password vault with its own master password ([APP-04](#app-04-password-vault)).
- Keystroke enrollment and live verification, in the app or, after opt-in,
  system-wide, with an attention mode after idle time
  ([system monitoring](../../docs/system-input-monitoring.md)).
- A menu bar or tray entry. Closing the window hides it; **Quit** stops the app.
- [Browser autofill](../browser-extension/README.md) and the
  [phone copy of the vault](../../docs/vault-sync.md).
- A software switch that simulates unplugging the box.

Scans and the box are simulated. No physical fingerprint sensor is used.

## Rehearsal

On macOS run `bash scripts/demo-rehearsal.sh` from the repository root.
See the [demo script](../../docs/demo-script.md) for the walk and recovery
steps and the [rehearsal log](../../docs/results/demo-rehearsal.md) for results.

## Architecture Decision

React and Electron replace the original Qt desktop UI proposal so the existing
React UI kit can be reused. Python workers hold the device key, the vault and the
behavioral model behind private bridges. The PySide6 data-collection prototype
remains independent.

## Install

Run from the repository root:

```bash
cd apps/desktop/ui/app-ui-kit
npm ci
```

## Development

From the UI kit directory, start Vite:

```bash
npm run dev --workspace=web -- --host 127.0.0.1 --port 5173 --strictPort
```

In a second terminal, from the same directory:

```bash
npm run desktop:dev
```

## Run Without Vite

From the UI kit directory:

```bash
npm run build --workspace=web
npm run desktop:start
```

Rebuild after source changes to update the local-build version.

## Source Layout

- `ui/app-ui-kit/electron/main.cjs`: Electron application lifecycle.
- `ui/app-ui-kit/electron/*.cjs`: bridges for enrollment, behavior, vault,
  autofill, tray, input monitor, sync and the simulated box.
- `services/`: Python workers started by Electron.
- `ui/app-ui-kit/apps/web/src/App.tsx`: application shell.
- `ui/app-ui-kit/apps/web/src/controllers/`: navigation state.
- `ui/app-ui-kit/apps/web/src/pages/`: screen components.
- `ui/app-ui-kit/packages/ui/`: shared UI components and theme.

## Electron Boundaries

- Node integration is disabled in the renderer.
- Context isolation and renderer sandboxing are enabled.
- New windows and external page navigation are blocked.
- Permission requests are denied.
- The preload exposes a fixed set of named operations for enrollment, sign-in,
  reauthentication, behavior and the vault. There is no generic IPC access.
- IPC accepts only the application's main frame and expected local page.
- Python owns device private keys and pairing credentials; neither is returned
  to the renderer. Requests target only the loopback backend (port 8000 by default)
  and ignore proxies.

These settings are an initial boundary, not a completed security review.

## Manual Acceptance Checks

- Application opens in development mode.
- Application opens from a local build with Vite stopped.
- Login, Dashboard, and Security Status screens are reachable.
- Demo workspace action opens Dashboard.
- Page titles match the selected navigation item.
- Demo labeling remains visible.
- Closing the window keeps the menu bar entry; **Quit** ends the process.
- Keyboard navigation and visible focus work.

## Platform Validation

Windows, macOS, and Linux are target platforms.

Local startup has currently been verified on macOS.
Windows/Linux validation, installers, signing, and distribution
remain pending.

## APP-02: Run Enrollment

For a standalone demo, open Enrollment and choose **Independent mock demo**.
The browser preview supports mocks only; it cannot call local services.
Mock results are explicitly labeled and never authorize access.

For real local registration, prepare Python 3.11+ from the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m services.backend.app.database.init_db
.venv/bin/python -m uvicorn services.backend.app.main:app --host 127.0.0.1 --port 8000
```

On Windows use `.venv\Scripts\python.exe` instead of `.venv/bin/python`.
Launch Electron in another terminal using the development or built mode above.
Choose **Local backend + Python simulator** in Enrollment (the Electron default).
The bridge uses the repository's `.venv` if available; set `HEISENBERG_PYTHON` to an
absolute Python executable path before launching Electron to override it.
No additional JavaScript dependencies were introduced for enrollment.

Registration accepts only a display name, trimmed to 1–100 characters.
Device IDs are 1–36 characters. All ten `FingerSlot` values are supported.
The backend's five-minute single-use pairing code is used internally.
The simulator enrolls the selected slot and exports its Ed25519 public key for
pairing. Successful registration/pairing retains the backend's `PENDING` status.

### Failure and lifecycle behavior

- Double submit is ignored. A safe retry resumes the failed device step without
  creating another user, re-enrolling a finger or changing the device key.
- Timeout, transport interruption after sending, malformed success and unexpected
  server errors have an uncertain outcome; automatic write retries are disabled.
- Duplicate device IDs never overwrite another device. Expired pairing cannot be
  refreshed through the current API. Review pending backend records before restarting.
- Cancellation invalidates late UI responses and stops the Python worker. Requests
  already sent may still complete. No backend rollback/delete endpoint exists.
- Navigation within the app retains the wizard and ongoing operation.
- On macOS and Windows, completed enrollment saves the simulated device for
  subsequent launches. Pending enrollment is kept in memory. Cancelling discards
  the pending local attempt and leaves any completed backend writes intact.
- Linux retains memory-only simulated devices. See ACC-01 for platform scope.
- Login/session authentication belongs to APP-03; vault access belongs to APP-04.

### Tests

From the UI kit directory (Node 24.4.1, per `.nvmrc`):

```bash
npm run test:enrollment
npm run lint
npm run typecheck
npm run build
npm run test:desktop
```

`test:enrollment` checks controller races, stale responses and deterministic mocks.
`test:desktop` launches the built Electron app, Python worker and a temporary
backend database, completes real registration/pairing, checks that exactly one
user/device exists, and exercises UI validation, retry and cancellation.
It requires a graphical session, Python backend dependencies and **port 8000 free**.
It fails without using an existing server if that port is occupied. It deletes
the test database and prints a temporary screenshot path. It does not use `backend.db`.

From the repository root, with the Python environment activated:

```bash
python -m pytest tests/integration/test_desktop_enrollment.py tests/integration/test_device_pairing.py tests/unit/test_fingerprint_model.py -q
```

These tests use disposable databases and cover real registration/pairing, input
validation, duplicate ownership, expiration, simulator rejection, safe retry,
key stability, secret redaction and uncertain-write handling.


## Behavioral verification (AI-05)

Complete local device enrollment, then open Security Status for signed simulator
sign-in, consented scoped timing collection, profile enrollment from at least two
recordings and live claimed-user verification. More recordings give a steadier profile. Synthetic playback is a separate demonstration.
Behavioral observations never authenticate a user or unlock a vault. See [AI-05 setup and limitations](../../docs/ai-05-realtime-verification.md).

From `ui/app-ui-kit`, run `npm run test:behavior` for the real Python bridge
and `npm run test:behavior:desktop` after building for the isolated Electron
smoke test. No public datasets are needed for these tests.


## Device Pairing Continuity (DEV-09)

The desktop application reuses the same simulated fingerprint
device instance throughout enrollment and login.

### Device Identity Lifecycle

- The Ed25519 key pair is generated during device registration.
- The backend stores the paired public key.
- The private key is handled by the Python worker and the private Electron main
  process. The renderer and backend never receive it.
- Login uses the original signing key, including when the simulator is restored.
- A new key pair is never silently generated for an existing
  paired device during login.

### Desktop Integration

The Electron main process can request a signed login response
through:

`enrollment.signLoginChallenge(challenge, scanSuccess)`

The worker validates the challenge version, purpose, expiration,
user identity, and device identity before signing the simulated
fingerprint verification result.

The signed response must be submitted to the backend verification
endpoint. A signed response alone does not establish an authorized
session or unlock the vault.

### ACC-01 — Restart and key loss

On macOS and Windows, Electron encrypts a single paired simulator identity
with [safeStorage](https://www.electronjs.org/docs/latest/api/safe-storage)
(Keychain or DPAPI) and atomically publishes ciphertext in the app's user data
folder. The saved record contains the account ID, device ID, simulated finger
slot and signing key. Session tokens, pairing codes and vault secrets stay out
of this record. Linux continues using the memory-only flow.

After a full exit or reload, choose **Login → Begin sign-in**. The worker restores
the saved simulator, requests a fresh challenge and verifies it with the backend.
A revoked, missing or mismatched device cannot obtain a new session. Vault unlock
still requires the master password. Older memory-only enrollments whose key has
already been lost cannot be recovered by ACC-01.

If protected local storage fails after pairing, keep Enrollment open and retry
the failed step. The retry uses the same worker and does not register or pair
again. Backend pairing and local storage use separate transactions. If the
process exits before the protected save, an administrator must review any
remaining backend device record. A saved identity that fails decryption is kept
for recovery. Entering new enrollment does not replace a saved device or reset
the old vault.

### Security Limitations

- Fingerprint verification is simulated.
- No real biometric templates are collected.
- Hardware-isolated key storage is not implemented.
- Only encrypted device identity is persisted on supported platforms.
- Persistence uses the operating system account's protection. It does not add
  a real biometric or hardware presence check to the simulator.
- Backend verification remains the authentication authority.
- Reauthentication integration is outside DEV-09 scope.

### Validation

The DEV-09 implementation was validated using 58 selected Python
tests and 3 JavaScript bridge tests.

The tests cover device identity continuity, backend signature
verification, invalid challenge rejection, and worker lifecycle
behavior.

Full graphical desktop login integration and restart notification
now use the shared APP-03 desktop session; see the APP-03 guide for tested flows and limits.

For the new isolated live integration smoke test, build the web app and run
`npm run test:behavior:live-desktop` from `ui/app-ui-kit`, with `HEISENBERG_PYTHON`
pointing to an environment containing backend dependencies. It starts a disposable
backend on port 8000, uses a temporary database/app data directory, and exercises
real keyboard events in the practice area. Port 8000 must be free. The backend
log-in credential is kept in Python; no secrets or raw text reach the renderer.

## APP-03 login

After local enrollment, open Login, choose **Begin sign-in**, then select a
simulated successful or failed finger scan. Successful verification opens the
authenticated dashboard. Begin a fresh attempt after failure or expiry. Use
**Sign out of application** to discard local credentials and attempt backend
revocation. Moving between Dashboard and Security Status preserves the same
session; leaving the timing page only pauses collection.

From `ui/app-ui-kit`, run `npm run test:login` for controller/native bridge tests,
and `npm run test:login:desktop` after building for isolated real Electron/backend
coverage. Set `HEISENBERG_PYTHON` to a Python environment with backend requirements.
The smoke test uses a disposable database and app-data directory. Set
`HEISENBERG_LOCAL_BACKEND_PORT` to use another local port when 8000 is occupied.

## APP-04 password vault

For local Chrome or Edge autofill setup on macOS, see the
[FILL-01 browser extension guide](../browser-extension/README.md).

Start the backend and built Electron app as above. Complete local device
enrollment and sign in. Under **Vault**, check the vault status, create a vault
with a master password, and then unlock it. Add an entry, reveal it on demand,
edit it, or delete it with confirmation. Leaving Vault, selecting **Lock vault**,
or signing out clears the view and locks the worker. The next visit requires
the master password again.

The encrypted file lives in the desktop app's private data directory, with a
separate file per backend user. On macOS and Windows, sign in again with the
saved ACC-01 identity after restarting to reach the same vault. An authorized
sign-in still leaves the vault locked until the master password is supplied.

The native host privately obtains the authenticated APP-03 session binding and
starts the existing VLT-05 worker. APP-03 credentials never reach the renderer
through the vault API. Master passwords and entry details travel only via local
IPC and are excluded from backend requests and application logs. The worker
checks session validity during vault operations and polls the bound backend
session every five seconds while idle. Restriction, expiry, revocation, an
invalid status response or loss of backend connectivity retire the worker
binding and lock the vault. Recovery requires a currently trusted session and
the master password.

Five minutes without keyboard or mouse input anywhere on the computer locks the
vault. While input monitoring is on, the shorter gap that starts attention mode
(two minutes by default) locks it already. Screen lock, suspend, sign-out, unplugging the simulated box and worker
loss also retire the active vault worker. After a screen lock or sleep the session needs a fresh fingerprint as well. Closing the window does not. Local lock invalidates pending replies immediately.
The worker drops its active key reference and the renderer clears displayed
credentials and pending forms. A write already committed to disk may survive
a late restriction.

Run `npm run test:vault` in the UI kit for native checks. Run
`npm run test:vault:desktop` after the web build for real Electron and backend
coverage. The latter uses synthetic credentials, a temporary database and
app directory, with port 8000 free and `HEISENBERG_PYTHON` set if needed.

### Optional simulated three-finger recovery (DEV-11)

During initial device enrollment, select **Use simulated three-finger recovery**.
The simulator enrolls the right index, middle and ring slots for recovery in
that order. The selected login slot still handles ordinary sign-in. This mode
is stored with the paired device identity. Existing single-slot identities
continue using their original policy. Changing the mode requires enrolling
a new device identity.

After starting recovery, choose three simulated slots and submit them before
the backend challenge expires. Each submission consumes the local attempt.
A partial, repeated or out-of-order sequence produces a signed failed outcome.
Cancel, expiry and retry discard pending input. Retry starts a fresh challenge.
The desktop simulates selections and does not capture physical fingerprints.

# Aegis Vault Desktop

Cross-platform desktop application skeleton using Electron,
React, TypeScript, and the existing shared UI kit.

## Current scope — APP-01 / APP-02 / APP-03 / AI-05

- Local user/device enrollment and separate deterministic UI mock scenarios.
- Real desktop login: fresh challenge, enrolled simulator signature, backend
  verification and private session confirmation.
- Login states for pending, trusted, failed, expired and unavailable attempts.
- Dashboard navigation requires a fresh confirmed session; demo preview is a
  separate page and grants no authority.
- Application sign-out, session status refresh, worker-loss invalidation and
  stale-response protection.
- Consented scoped keyboard enrollment/verification using the same session.
- Development-server and local-build startup modes.

Simulator scans are explicitly labeled; no physical fingerprint sensor is used.
APP-04 provides local password vault operations after login. See the
No vault operation is exposed yet. APP-04 remains separate. See the
[APP-03 guide](../../docs/app-03-desktop-login.md) for setup, tests and limits.

## Architecture Decision

React and Electron replace the original Qt desktop UI proposal so
the existing React UI kit can be reused directly.

Python behavioral AI and cryptography modules remain separate.
The enrollment simulator is connected through a limited private bridge.
Behavioral AI is connected through the same private session; vault integration remains separate.

The existing PySide6 data-collection prototype remains independent.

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
- `ui/app-ui-kit/apps/web/src/App.tsx`: application shell.
- `ui/app-ui-kit/apps/web/src/controllers/`: navigation state.
- `ui/app-ui-kit/apps/web/src/pages/`: screen components.
- `ui/app-ui-kit/packages/ui/`: shared UI components and theme.

## Electron Boundaries

- Node integration is disabled in the renderer.
- Context isolation and renderer sandboxing are enabled.
- New windows and external page navigation are blocked.
- Permission requests are denied.
- The preload exposes only enrollment register/complete/cancel operations.
- IPC accepts only the application's main frame and expected local page.
- Python owns device private keys and pairing credentials; neither is returned
  to the renderer. Requests target only `http://127.0.0.1:8000` and ignore proxies.

These settings are an initial boundary, not a completed security review.

## Manual Acceptance Checks

- Application opens in development mode.
- Application opens from a local build with Vite stopped.
- Login, Dashboard, and Security Status screens are reachable.
- Demo workspace action opens Dashboard.
- Page titles match the selected navigation item.
- Demo labeling remains visible.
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
The bridge uses the repository's `.venv` if available; set `AEGIS_PYTHON` to an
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
- Device keys and enrolled fingers are **memory-only**, matching the current
  simulator. Cancelling, starting another attempt, reloading or closing the window
  discards them; backend records remain. Durable device storage and resuming an
  existing device after restart are not implemented in APP-02.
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
sign-in, consented scoped timing collection, two-recording profile enrollment and
live claimed-user verification. Synthetic playback is a separate demonstration.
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
- The private key remains inside the Python enrollment worker.
- Login uses the original device instance and signing key.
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

### Restart and Key Loss

Device keys and fingerprint enrollment data are memory-only.

Closing the application, reloading the renderer, cancelling
enrollment, or terminating the Python worker results in the loss
of the in-memory device identity.

Login without the original device identity returns
`RE_ENROLLMENT_REQUIRED`.

An existing backend device record must not be overwritten with
a newly generated public key. A new authorized enrollment and
pairing flow is required. Recovery of the old device identity
is not supported by the current implementation.

### Security Limitations

- Fingerprint verification is simulated.
- No real biometric templates are collected.
- Hardware-isolated key storage is not implemented.
- Private keys are not persisted to disk.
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
`npm run test:behavior:live-desktop` from `ui/app-ui-kit`, with `AEGIS_PYTHON`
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
coverage. Set `AEGIS_PYTHON` to a Python environment with backend requirements.
The smoke test requires a free port 8000 and uses a disposable database/app data.

## APP-04 password vault

Start the backend and built Electron app as above. Complete local device
enrollment and sign in. Under **Vault**, check the vault status, create a vault
with a master password, and then unlock it. Add an entry, reveal it on demand,
edit it, or delete it with confirmation. Leaving Vault, selecting **Lock vault**,
or signing out clears the view and locks the worker. The next visit requires
the master password again.

The encrypted file lives in the desktop app's private data directory, with a
separate file per backend user. Simulator enrollment is memory-only. A new
registration after app restart receives a new user ID and therefore a separate
vault. Persisted entries are available after relocking or signing in again as
the same user while the enrolled simulator is still available.

The native host privately obtains the authenticated APP-03 session binding and
starts the existing VLT-05 worker. APP-03 credentials never reach the renderer
through the vault API. Master passwords and entry details travel only via local
IPC and are excluded from backend requests and application logs. The worker
checks session validity during vault operations. Remote restrictions are also
detected by APP-03 polling. Local lock and sign-out invalidate pending replies
immediately. A write already committed to disk may survive a late restriction.

Run `npm run test:vault` in the UI kit for native checks. Run
`npm run test:vault:desktop` after the web build for real Electron and backend
coverage. The latter uses synthetic credentials, a temporary database and
app directory, with port 8000 free and `AEGIS_PYTHON` set if needed.

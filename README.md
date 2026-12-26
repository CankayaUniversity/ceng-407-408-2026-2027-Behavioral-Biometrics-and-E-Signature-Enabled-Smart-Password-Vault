# Heisenberg Vault

A password vault that keeps checking that it is still you.

Signing in once is not enough to stay trusted. Heisenberg Vault combines a
device-signed login, an encrypted local vault and continuous verification of
keystroke timing. When typing stops matching the owner, the session is
restricted: the vault locks, autofill stops, the sites it filled are signed out,
and a fresh fingerprint is required.

CENG 407/408 graduation project, Çankaya University. MVP v0.1, demonstrated on
macOS. The fingerprint "box" is **simulated in software**.

[Demo script](docs/demo-script.md) · [Architecture](docs/architecture.md) ·
[MVP scope](docs/mvp-scope.md) · [Threat model](docs/threat-model.md) ·
[Project Plan (Wiki)](https://github.com/CankayaUniversity/ceng-407-408-2026-2027-Behavioral-Biometrics-and-E-Signature-Enabled-Smart-Password-Vault/wiki/Project-Plan)

## What it does

| Area | Behavior |
|---|---|
| Sign-in | The simulated fingerprint device signs a fresh backend challenge. Pairing survives a restart on macOS and Windows. |
| Vault | Envelope encryption (Argon2id and AES-GCM) under a master password, with its own lock, separate from the session. |
| Autofill | A Chrome/Edge extension suggests a saved login on the matching site. A locked vault or restricted session releases nothing. |
| Continuous verification | Keystroke timing in the app or, after opt-in, system-wide. Behavior can restrict a session and never grants access. |
| Attention mode | After an idle gap, the vault locks and autofill waits until typing matches the owner or a fingerprint is scanned. |
| Takeover response | The extension signs out and reloads the sites it filled when the session is lost. |
| Box unplug | Unplugging the simulated box ends the session at once. |
| Background mode | The app stays in the menu bar or tray after its window is closed. |
| Phone | An iOS app pairs with the desktop and reads an encrypted copy of the vault, kept current by the desktop. |

## How it works

```mermaid
flowchart LR
    B[Chrome / Edge extension] -->|native messaging| D[Desktop app<br/>Electron + React]
    M[Input monitor<br/>opt-in] -->|timing only| D
    D --> W[Python workers<br/>device, vault, behavior]
    W --> V[(Encrypted vault file)]
    D <--> S[FastAPI + SQLite<br/>sessions, risk, audit]
    P[iOS app] -->|HTTPS| S
```

- The backend decides whether a session is trusted. A good behavior score cannot
  create or restore one.
- A trusted session is needed to use the vault, but never replaces the master
  password.
- The master password and the vault file stay on the desktop. The phone copy is
  encrypted before it leaves, and the server stores it as an opaque blob.
- The input monitor reports key timings and counts mouse activity. It does not
  record which keys were pressed.

## Repository layout

| Path | Contents |
|---|---|
| [`apps/desktop`](apps/desktop/README.md) | Electron + React desktop app and its Python workers |
| [`apps/browser-extension`](apps/browser-extension/README.md) | Chrome/Edge extension, native host and demo sites |
| [`apps/mobile`](apps/mobile/README.md) | iOS app, Android diagnostics and phone link page |
| [`services/backend`](services/backend/README.md) | FastAPI backend |
| [`packages/behavioral_ai`](packages/behavioral_ai/README.md) | Timing features, model, policy and evaluation |
| `packages/device_protocol`, `packages/security` | Device simulator and protocol, vault cryptography |
| [`contracts`](contracts/) | API and protocol specifications |
| [`docs`](docs/) | Design notes, reviews, test reports and guides |
| `tests` | Unit, integration and security tests |

## Getting started

You need macOS, Python 3.11 or newer and Node 24
(see [`.nvmrc`](apps/desktop/ui/app-ui-kit/.nvmrc)).

### 1. Install

From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m services.backend.app.database.init_db
(cd apps/desktop/ui/app-ui-kit && npm ci && npm run build --workspace=web)
```

### 2. Run

Backend, in the first terminal:

```bash
AI07_POLICY_MODE=multi-window .venv/bin/python -m uvicorn services.backend.app.main:app --host 127.0.0.1 --port 8000
```

Desktop app, in the second:

```bash
BEHAVIORAL_CALIBRATION_REPORT="$PWD/config/behavioral-demo.json" npm --prefix apps/desktop/ui/app-ui-kit run desktop:start
```

Without `BEHAVIORAL_CALIBRATION_REPORT`, typing can be verified on screen but no
risk reaches the backend, so nothing is ever restricted.

### 3. First use

1. **Enrollment**, then **Login**: register and sign in with the simulated scan.
2. **Vault**: create a vault and add an entry.
3. **Security Status**, under live behavioral verification: record your typing profile (several recordings of 100 key
   presses each), save it and try live verification. Leave the system-wide
   monitor off while recording, or keys are counted twice.
4. Turn on **Monitor keyboard and mouse timing** in the menu bar entry. macOS
   asks for the Input Monitoring permission.

### 4. Browser autofill

```bash
python3 apps/browser-extension/install_host.py
```

Then open `chrome://extensions`, enable Developer mode and **Load unpacked**
the `apps/browser-extension/chromium` folder. Three fictional campus portals for
trying it are started with:

```bash
python3 apps/browser-extension/demo/serve_portals.py
```

They run on <http://127.0.0.1:8771>, `:8772` and `:8773`, with synthetic
accounts from [`portal_accounts.json`](apps/browser-extension/demo/portal_accounts.json).
Save them in the vault with the matching address. The step-by-step check is in
[TESTING.md](apps/browser-extension/TESTING.md).

### 5. Phone (optional)

Follow the [iOS guide](apps/mobile/ios/Heisenberg/README.md) and
[pairing](docs/mobile-pairing.md). The phone needs an HTTPS address for the
backend. After the first publication (`Cmd+Shift+Y`), the desktop keeps the
phone copy [current on its own](docs/vault-sync.md).

### Settings

| Variable | Default | Meaning |
|---|---|---|
| `BEHAVIORAL_CALIBRATION_REPORT` | unset | Threshold file that enables live risk reporting |
| `AI07_POLICY_MODE` (backend) | `legacy` | `legacy` restricts on one elevated window, `multi-window` needs 3 within 90 s |
| `HEISENBERG_ATTENTION_IDLE_MS` | 120000 | Idle time that locks the vault and starts attention mode |
| `HEISENBERG_STEPUP_GRACE_MS` | 30000 | Time to scan a fingerprint before filled sites are signed out |
| `HEISENBERG_PYTHON` | `.venv` | Python used by the desktop app |
| `HEISENBERG_LOCAL_BACKEND_PORT` | 8000 | Backend port used by the desktop app |

## Tests

```bash
.venv/bin/python -m pytest tests packages/behavioral_ai/tests
cd apps/desktop/ui/app-ui-kit
npm run typecheck && npm run lint
npm run test:login && npm run test:vault && npm run test:behavior
npm run test:input-monitor && npm run test:autofill && npm run test:lockdown
npm run test:enrollment && npm run test:app05
```

## Behavioral model

Keystroke timing is compared with the owner's profile over windows of 100 key
presses. In the offline evaluation at the development threshold, single windows
gave **8.3% false rejects and 8.5% false accepts** (EER 8.4%) on a public
free-text dataset. Typing speed and a small profile raise false rejects. These
figures describe the development model, not production accuracy. Details:
[evaluation report](docs/ai-evaluation-report.md).

## Known limits

- The fingerprint box is a simulator. There is no sensor, liveness check or
  hardware key protection.
- The mouse is only used to tell that someone is active. A person who uses only
  the mouse is not recognized as a stranger, though during attention mode no
  password is released without a fingerprint.
- A takeover with no idle gap is caught only after several elevated windows.
- Signing sites out removes cookies. Sites that keep sessions in tokens or page
  storage are reloaded but stay signed in.
- The extension is tested on Chrome and Edge for macOS. Safari and Firefox are
  not supported.
- System-wide AutoFill on iPhone needs a paid Apple Developer team. With a free
  team the app offers copying after Face ID instead. Entries added on the phone
  do not reach the desktop. Android has a diagnostics app only.
- Only macOS has been verified for the desktop app.

## More documentation

- Security: [cryptography](docs/cryptography.md), [vault format](docs/vault-format.md),
  [key management](docs/key-management-and-recovery.md),
  [review](docs/SEC-08_CROSS_MODULE_SECURITY_REVIEW.md)
- Sessions: [state machine](docs/session-state-machine.md),
  [reauthentication](docs/APP-05_REAUTHENTICATION.md),
  [system monitoring](docs/system-input-monitoring.md)
- Release: [master plan index](docs/master-plan.md),
  [release checklist](docs/release-checklist.md),
  [hardware roadmap](docs/hardware-roadmap.md)

## Team

Doğukan ([@dogukanogan](https://github.com/dogukanogan)) ·
Kaan ([@kaankaramannn](https://github.com/kaankaramannn)) ·
Oğuz Arda ([@oguzardaorhan](https://github.com/oguzardaorhan)) ·
Görkem ([@gorkemclk](https://github.com/gorkemclk))

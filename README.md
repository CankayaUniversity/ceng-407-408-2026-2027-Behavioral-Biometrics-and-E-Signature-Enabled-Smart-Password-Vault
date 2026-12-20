# Heisenberg Vault

A password vault that keeps checking that it is still you.

Heisenberg Vault combines a device-signed login, an encrypted local vault and
continuous behavioral verification (keystroke timing). If typing stops matching
the owner, the session is restricted, the vault locks, and nothing can be
filled or read until the user verifies again.

CENG 407/408 graduation project, Çankaya University. MVP v0.1.

[Master Plan](docs/master-plan.md) · [MVP scope](docs/mvp-scope.md) · [Architecture](docs/architecture.md) · [Release checklist](docs/release-checklist.md)

## What it does

- **Device-bound sign-in.** A simulated fingerprint device signs a fresh
  backend challenge. The paired simulator can be restored on macOS and Windows after restart.
- **Encrypted vault.** Envelope encryption with a master password. The vault
  locks automatically and has its own lock, separate from the session.
- **Behavioral risk.** Live keystroke-timing verification feeds a risk policy
  that can restrict a session. Behavior never grants access by itself.
- **Controlled recovery.** A restricted session is restored only by a fresh
  device proof, and the vault still needs the master password.
- **Browser autofill.** A Chrome/Edge extension fills a saved login. It refuses
  other sites, a locked vault and a restricted session.
- **Mobile (in progress).** Phone pairing, a portable encrypted vault, encrypted
  sync and an iOS app with Password AutoFill.

## How it fits together

```text
Desktop app (Electron + React) ──► Python workers (device, vault, behavior)
        │                                   │
        └────────────── FastAPI backend ◄───┘   sessions, risk, audit, vault sync
Browser extension ─► desktop app        iOS / Android apps ─► backend (HTTPS)
```

| Path | Contents |
|---|---|
| `apps/desktop` | Electron + React desktop app and its Python workers |
| `apps/browser-extension` | Chrome/Edge autofill extension and native host |
| `apps/mobile` | iOS and Android apps, phone link page |
| `services/backend` | FastAPI + SQLite backend |
| `packages/` | Behavioral AI, device protocol, vault and security code |
| `contracts/` | API and protocol specifications |
| `docs/` | Design notes, threat model, reviews and how-tos |
| `tests/` | Unit, integration and security tests |

## Quick start

Requires Python 3.11+ and Node 24 (see `.nvmrc`). Verified on macOS.

```bash
# 1. Backend
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m services.backend.app.database.init_db
.venv/bin/python -m uvicorn services.backend.app.main:app --host 127.0.0.1 --port 8000

# 2. Desktop app (second terminal)
cd apps/desktop/ui/app-ui-kit
npm ci
npm run build --workspace=web
npm run desktop:start
```

Then in the app: **Enrollment** → **Login** → **Vault** (create a vault and add an
entry) → **Security Status** (record a behavioral profile and try live
verification). The simulated fingerprint scan is clearly labeled in the UI.

More detail: [desktop](apps/desktop/README.md) ·
[backend](services/backend/README.md) ·
[browser extension](apps/browser-extension/README.md) ·
[mobile](apps/mobile/README.md).

## Tests

```bash
python -m pytest -q --ignore=packages/behavioral_ai/tests/test_collector.py   # Python, repo root
cd apps/desktop/ui/app-ui-kit
npm run typecheck && npm run lint        # UI checks
npm run test:app05 && npm run test:vault # UI unit tests
npm run test:vault:desktop               # real Electron + backend smoke test
```

## Documentation

- [Threat model](docs/threat-model.md) · [Cryptography](docs/cryptography.md) ·
  [Vault format](docs/vault-format.md)
- [Session state machine](docs/session-state-machine.md) ·
  [Reauthentication](docs/APP-05_REAUTHENTICATION.md)
- [Cross-module security review](docs/SEC-08_CROSS_MODULE_SECURITY_REVIEW.md)
- [Mobile pairing](docs/mobile-pairing.md) · [Vault sync](docs/vault-sync.md)
- [API contracts](contracts/)

## Known limits

- The fingerprint device is a **simulator**. There is no physical sensor yet.
- Behavioral thresholds are development values. Real false-accept and
  false-reject rates still need a separate evaluation.
- Autofill works in Chrome and Edge on macOS, as an inline suggestion on
  a sign-in field or from the extension popup. Safari is not implemented.
- The iOS app has not yet been verified on a physical device. Android has a
  diagnostics app only.
- Only macOS has been verified for the desktop app.

## Team

Doğukan ([@dogukanogan](https://github.com/dogukanogan)) ·
Kaan ([@kaankaramannn](https://github.com/kaankaramannn)) ·
Oğuz Arda ([@oguzardaorhan](https://github.com/oguzardaorhan)) ·
Görkem ([@gorkemclk](https://github.com/gorkemclk))

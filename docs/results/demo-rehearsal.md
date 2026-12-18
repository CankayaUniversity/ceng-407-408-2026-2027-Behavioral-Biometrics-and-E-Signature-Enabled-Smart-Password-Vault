# APP-07 / ACC-01 rehearsal log

[Walkthrough and recovery](../demo-script.md) · Issue #137

Acceptance requires two consecutive successful macOS Electron walks on one build.
Read the latest dated attempt. A failed or interrupted attempt resets the count.
A setup check, unit test or browser fixture cannot count as a walk.

## Findings and regression coverage

| Finding | Fix | Check |
| --- | --- | --- |
| Before the Python worker started, status reported a connection error even when a saved device existed. The sidebar implied the user needed to enroll again. | Check for the encrypted record without decrypting it. Stay signed out until a fresh login. | Cold status test in `device-pairing.test.cjs` covers saved, missing and unreadable storage. The Electron walk checks the saved-device prompt after full exit. |
| Enrollment and Login incorrectly described all keys as memory-only. | Explain OS storage, Linux limits and mock isolation. | The Electron walk checks both screens, then compares the account, record and vault after restart. |

## Attempts

The first two attempts below failed because of the sandboxed environment
(no package index access, no Electron download, no loopback socket). They
were environment failures, not product defects. The Windows keychain path is
untested; the walk covers macOS only. `npm run test:device-pairing` starts a
real Python worker, so it needs `HEISENBERG_PYTHON` to point at a virtual
environment with the project requirements. Without it one test reports
`BRIDGE_UNAVAILABLE`.

### 2026-12-18 06:14:52 UTC · macOS 26.7.3 (arm64)

Base `af9e4352a70ef0ed9940b8d22246fb62dd6d6f4d` · tracked UI patch SHA-256 `ed2e45c313f480b61cfd64a3e11e2230577de85e382b49816f1b036789ad4eb6` · Python 3.14.0 · Node v24.13.1 · npm 11.8.0

- Fresh virtual environment — PASS
- Python dependencies — FAILED. Acceptance incomplete. Start a new pair after recovery.

### 2026-12-18 08:08:18 UTC · macOS 26.7.3 (arm64)

Base `af9e4352a70ef0ed9940b8d22246fb62dd6d6f4d` · tracked UI patch SHA-256 `6f147dd8958b66cdc9729c436d2b5926a12f286c0c92e528f10b9b987ad2b585` · Python 3.14.0 · Node v24.13.1 · npm 11.8.0

- Fresh virtual environment — PASS
- Python dependencies — FAILED. Acceptance incomplete. Start a new pair after recovery.

The installer could not resolve FastAPI in the restricted environment. Separate
checks found that the Electron 45.3.2 download failed and binding a loopback
socket returned EPERM. No Electron walk or Keychain round trip was completed.

#### Supplemental checks on the local clone

- Existing Python environment, isolated temporary SQLite databases and vaults.
  `python -m pytest -q tests/integration/test_desktop_demo.py` passed twice in
  separate invocations. The test restores an exported simulator identity in a
  new worker, checks the same account and encrypted record, triggers synthetic
  risk and verifies that signed reauthentication still requires vault unlock.
  The test uses FastAPI TestClient and transfers identity in memory.
- `python -m pytest -q tests/integration` passed 314 tests with one TestClient
  deprecation warning.
- Cached npm install with lifecycle scripts disabled and web build passed.
  Of 69 Node tests, 68 passed including all six device pairing tests. The
  autofill native messaging test could not listen on a Unix socket (EPERM).
- **ACC-01 pending** — run the full script on an unrestricted macOS desktop
  with package access. Both Electron walks must pass in one invocation.

### 2026-12-18 08:11:11 UTC · macOS 26.7.3 (arm64)

Base `af9e4352a70ef0ed9940b8d22246fb62dd6d6f4d` · tracked UI patch SHA-256 `6f147dd8958b66cdc9729c436d2b5926a12f286c0c92e528f10b9b987ad2b585` · Python 3.14.0 · Node v24.13.1 · npm 11.8.0

- Fresh virtual environment — PASS
- Python dependencies — PASS
- Desktop service continuity — PASS
- Locked npm install — PASS
- Electron executable — PASS
- Web build — PASS
- Device regression tests — PASS
- Electron walk 1 (restart, account, vault, risk, reauth, sign-out) — PASS
- Electron walk 2 (restart, account, vault, risk, reauth, sign-out) — PASS

**PASS — two consecutive isolated Electron walks.**

### 2026-12-18 15:32:49 UTC · macOS 27.3 (arm64)

Base `745cf0066ec9dd026ef989b4e4dea441221baf36` · tracked UI patch SHA-256 `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855` · Python 3.14.5 · Node v24.18.0 · npm 11.16.0

- Fresh virtual environment — PASS
- Python dependencies — PASS
- Desktop service continuity — PASS
- Locked npm install — PASS
- Electron executable — PASS
- Web build — PASS
- Device regression tests — PASS
- Electron walk 1 (restart, account, vault, risk, reauth, sign-out) — PASS
- Electron walk 2 (restart, account, vault, risk, reauth, sign-out) — PASS

**PASS — two consecutive isolated Electron walks.**

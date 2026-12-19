# SEC-13 — Desktop cryptographic integration review

Issue #135 · 2026-12-19 · Local v1 JSON vault

**Release decision — pending.** This review records the checks performed on
the branch. Independent review and end-to-end evidence for the integrated
revision are still required before release approval.

## Revision and scope

| Reference | Revision | What was compared |
|---|---|---|
| Branch under review | `1ecc8721628d81e10722208c011cb10e630dff9f` | Clean Windows checkout of `SEC-09-13-VLT-07`. Only `docs/security-test-report.md` was added since the SEC-11 test run. |
| Fetched main | `3d62c7a9ab90d04ff62dd294343d876b9fbddd11` | Five commits were unique to the branch and six to main. The branch tests exclude the subsequent background input monitor and demo portal changes on main. |

The #135 changes added negative tests, aligned the dependency
floor, changed snapshot and lock handling in VLT-07 and documented the
key and recovery boundaries. No recovery implementation was added.
The team targets 21 December for feature freeze. Compare again at the
freeze and after integration.

Git blob IDs from the Windows checkout matched the inspected Linux
reference for all six Python files in `packages/security/crypto`, seven
in `packages/security/vault` excluding `portable.py`, and the Python
vault worker. The Electron bridge differs and the reference lacks the
portable module. The Windows tests supply behavioral evidence for those
paths. No full portable-format or mobile source review is claimed.

The merge preview returned tree `44f4e933be507320d6ecaa411e2450ca2914c3d7`
without a reported conflict. A tree ID identifies the proposed file contents.
It supplies no runtime result or merge commit. In the paths checked, main
changed the input monitor, tray, Electron main process, `pyproject.toml` and
`requirements.txt`. Before release, review monitor start/stop and consent,
check that vault data stays out of input telemetry and portal logs, and
repeat lock, restriction and reauthentication tests with background mode.
No change to `packages/security` or `services/backend/app` appeared in the
main-side comparison.

## What the application protects

| Boundary | Review result | Evidence |
|---|---|---|
| Master password and keys | The local worker uses the password to derive the wrapping key. The encrypted file contains the salt, parameters and wrapped data key. The worker uses a separate random data key for the records. The session client sends the bearer to the session endpoint. Its request does not include the master password, vault keys or credential fields. | [Vault service](../packages/security/vault/service.py), [session client](../packages/security/vault/session_authority.py), [key lifecycle](key-management-and-recovery.md) |
| Credential release | A list returns summaries without credential passwords or notes. An authorized individual read can return the password and notes. The access check covers both execution and delivery. A restored session still needs a new local unlock. A stale or restricted request must receive no protected result. | [Adapter](../packages/security/vault/adapter.py), [authorization gate](../packages/security/vault/lifecycle.py), [delivery tests](security-test-report.md#authorization-and-desktop-delivery-sec-07) |
| Encrypted format | The desktop creates a 32-byte data key and a 32-byte wrapping key. AES-GCM authenticates the key envelope and each record separately. The envelope binds the algorithm, format, KDF metadata and vault identity. Record context binds vault ID, record ID and version. | [Format contract](SEC-10_VAULT_REVIEW.md#format-contract), [record encoding](../packages/security/vault/credential.py), [primitive tests](security-test-report.md#primitives-and-record-binding) |
| Local files | The storage layer checks private regular files under a trusted parent. Windows checks ownership, access rules and reparse points. POSIX checks include ownership, mode and symlinks. Cooperating writers compare the expected snapshot under a lock, sync a temporary file and replace the destination. | [Storage](../packages/security/vault/storage.py), [platform results](security-test-report.md#tested-revisions) |
| Uncertain writes | VLT-07 locks after an update error. A failed replace left the original intact in the test. A failure after replacement left the new value visible. The caller must reopen and inspect the file before retrying. Electron retires the worker on a storage error. | [VLT-07](VLT-07_VAULT_STATE.md), [bridge tests](../apps/desktop/ui/app-ui-kit/tests/vault.test.cjs) |

These checks cover local worker behavior, selected test secrets in file
bytes, captured logs and errors, and the inspected session request.
They do not establish that every process, crash dump or external system
is free of secret copies.

## Dependency recheck

The [SEC-10 inventory](SEC-10_VAULT_REVIEW.md#dependencies-and-advisories)
covers six Windows packages. The branch configuration and preview tree both retain
`cryptography>=50.0.0` in [project metadata](../pyproject.toml),
[root requirements](../requirements.txt) and the
[vault workflow](../.github/workflows/vault-windows.yml). Upstream lists
50.0.0 as patched for [GHSA-g6cj-pr64-35w5](https://github.com/pyca/cryptography/security/advisories/GHSA-g6cj-pr64-35w5).
The desktop v1 implementation uses the
[AESGCM API](https://cryptography.io/en/latest/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM).

On Windows AMD64, Python 3.11.9, `pip check` reported no broken
requirements. At 2026-12-19 19:20:29 UTC the collector returned
`none_listed` and no advisory IDs for each installed release below.
All six versions matched SEC-10.

| Component | Version | Component | Version |
|---|---|---|---|
| cryptography | 51.0.1 | argon2-cffi | 25.1.0 |
| argon2-cffi-bindings | 26.2.0 | cffi | 2.0.0 |
| httpx | 0.28.1 | pywin32 | 312 |

The [PyPI release API](https://docs.pypi.org/api/json/#known-vulnerabilities)
reports known entries for the queried package versions. A clean response
cannot rule out unpublished issues, other installed packages, native
libraries or Electron dependencies. Recheck after resolving dependencies
on a different machine. A missing package or unavailable response is an
incomplete check.

The default Argon2id profile uses 65,536 KiB, three passes and four lanes
with a 16-byte salt and 32-byte output. This matches the second option in
[RFC 9106 section 4](https://www.rfc-editor.org/rfc/rfc9106.html#section-4).
Ten serial derivations after warm-up on the Windows candidate took
49.53–55.21 ms with a median of 50.92 ms. This excludes file I/O and
backend checks. The [test settings](security-test-report.md#argon2id-settings)
are smaller.
The reader limits of 262,144 KiB, six passes and eight lanes bound incoming
parameters and are separate from creation settings.

## Regression evidence

[SEC-11](security-test-report.md#tested-revisions) identifies Windows
revision `aa0da09bc266ff5ac168f5aa53bbc2e22126c057`. It recorded 422
Python passes, four POSIX skips and one AnyIO deprecation warning. Node
reported eight bridge, 16 reauthentication and nine autofill passes.
One native messaging socket test was skipped. These counts do not include
any of the reruns below.

### Windows candidate

The focused rerun on `1ecc872` passed **164 tests in 30.65 seconds** with
no failures or skips. The two deprecation warnings came from the AnyIO
pytest plugin and Starlette TestClient. These are maintenance items.
The run includes overlapping SEC-11 cases. Do not add these counts together.

| Area | What the rerun covered |
|---|---|
| SEC-09, SEC-10, VLT-07 | Wrong password, corrupted or truncated files, format downgrade, stale snapshots, conflicting writers, failed writes and dependency collector error cases. |
| Linked devices, portable vault and sync | The Python suites for these interfaces passed. No claim about physical devices, cross-platform recovery or mobile rollout follows from this run. |
| Device proof, risk and reauthentication | Device pairing, risk event intake, desktop session policy and reauthentication suites. The [SEC-11 evidence](security-test-report.md#authorization-and-desktop-delivery-sec-07) also covers direct calls and delayed credential replies. |

The TypeScript and Vite web build passed in 6.12 seconds. The optional autofill run
stopped before launching Electron. With `HEISENBERG_TEST_AUTOFILL=1`,
`tests/vault.smoke.mjs` tried to create a directory under `/tmp` and
reported `ENOENT` at line 15 on Windows. No browser assertion ran.
The separate native messaging framing test explicitly skips Windows.
Neither result establishes an authorization failure or a successful fill.

The [standard Electron run](../apps/desktop/ui/app-ui-kit/tests/vault.smoke.mjs)
passed with the autofill flag removed, `AI07_POLICY_MODE=multi-window`
and loopback port 18047. The harness used temporary application data,
SQLite, a real backend and the enrolled simulator.

| Scenario | Observed result |
|---|---|
| APP-04 | Create, unlock, credential CRUD, encrypted storage, lock and logout passed. |
| ACC-01 | A full Electron restart preserved the same owner and encrypted entry. The vault reopened locked. Login with a revoked device was denied. |
| DEV-12 | Reauthentication restored the session. The vault still required a fresh unlock. |

The standard smoke establishes a process restart for the Windows branch.
It does not cover the browser steps from the failed optional run. The
[autofill bridge](../apps/desktop/ui/app-ui-kit/electron/autofill.cjs)
uses a POSIX-style default path and user ID. Changing only the test's
temporary path would leave transport compatibility unverified.

### Complementary Linux checks

The SEC-11 Linux reference base `14453bc` with the #135 patches through
SEC-11 passed 423 Python security cases with three Windows-only skips,
91 device, risk and session cases with one Starlette deprecation warning,
and eight Node vault bridge cases. The Linux package consistency check
passed. These results cannot certify the newer Windows checkout.

A separate local exercise used a disposable SQLite database, a loopback
Uvicorn server, the simulated device and three successive Python vault
worker processes. It used the reference backend's single-window risk
policy and default desktop KDF. It did not launch Electron or a browser.

1. A signed login allowed creation, separate unlock, add, read and update.
   The synthetic password, credential secret and bearer were absent from
   the resulting vault file in their literal form.
2. A new worker denied a read until unlock and then returned the saved edit.
   An elevated risk event changed the session to `SUSPICIOUS`. A direct
   credential request returned `UNAUTHORIZED_SESSION`.
3. Signed reauthentication restored `TRUSTED`. A fresh worker still
   returned `VAULT_LOCKED` until the master password was supplied. Delete
   and list then succeeded. After the server stopped, list returned
   `UNAUTHORIZED_SESSION`.

The local exercise used a temporary harness outside the branch. The
[device pairing suite](../tests/integration/test_device_pairing.py)
covers the signed proof and the fresh unlock requirement in process.
The separate process observations apply only to the Linux reference.

## Reproduce the Windows checks

From the repository root, record the revision before running the checks.
The advisory flag submits package names and versions to PyPI.

```powershell
git status --short --branch
git rev-parse HEAD
git diff --name-status aa0da09 1ecc872
git rev-list --left-right --count HEAD...origin/main
git diff --name-only HEAD...origin/main
$preview = git merge-tree --write-tree 1ecc872 3d62c7a
if ($LASTEXITCODE -eq 0) {
    git --no-pager grep -n -i -E 'argon2|cryptography' $preview -- requirements.txt pyproject.toml .github/workflows/vault-windows.yml
}
python -m pip check
python -m scripts.sec10_review --advisories
$cases = @(
    'tests/integration/security/test_sec09_vault.py'
    'tests/integration/security/test_vlt07_vault.py'
    'tests/unit/security/test_sec10_review.py'
    'tests/unit/test_portable.py'
    'tests/integration/test_vault_sync.py'
    'tests/integration/test_linked_devices.py'
    'tests/integration/test_device_pairing.py'
    'tests/integration/test_behavioral_risk_api.py'
    'tests/unit/test_desktop_session.py'
    'tests/unit/test_reauthentication.py'
)
python -m pytest -q -rs --tb=short @cases
```

See [SEC-11](security-test-report.md#rerun-from-the-repository-root)
for the full security, reauthentication and Node commands.

### Desktop rehearsal

Run the standard desktop case first in a fresh PowerShell terminal
with the desktop dependencies and a free loopback port. The harness
uses a temporary SQLite database. Close the terminal after the run
to discard the test environment.

```powershell
$ui = 'apps/desktop/ui/app-ui-kit'
$env:HEISENBERG_PYTHON = (Get-Command python).Source
$env:HEISENBERG_LOCAL_BACKEND_PORT = '18047'
$env:AI07_POLICY_MODE = 'multi-window'
Remove-Item Env:HEISENBERG_TEST_AUTOFILL -ErrorAction SilentlyContinue
npm.cmd --prefix $ui run build --workspace=web
if ($LASTEXITCODE -eq 0) { npm.cmd --prefix $ui run test:vault:desktop }
git status --short --branch
```

Record the optional browser run separately on a supported host such as
macOS. Install
Playwright Chromium, check that the private socket is available and build the web app.
The following commands assume a POSIX shell in the repository root.

```sh
HEISENBERG_PYTHON="$(command -v python)" HEISENBERG_LOCAL_BACKEND_PORT=18047 \
  AI07_POLICY_MODE=multi-window HEISENBERG_TEST_AUTOFILL=1 \
  npm --prefix apps/desktop/ui/app-ui-kit run test:vault:desktop
```

## Findings and decisions

| Item | Disposition | Remaining work |
|---|---|---|
| SEC08-01 · restricted autofill | P0 verification pending | Confirm denial while restricted and during reauthentication, then successful fill only after native acknowledgement and a separate password unlock. |
| SEC08-02 · vault architecture | Desktop decisions recorded 2026-12-19 | [ADR-0007](decisions/ADR-0007-vault-security-architecture.md) contains eight accepted decisions including scoped assumptions and five rejections. No open proposal remains. Independent review is tracked below. |
| SEC08-03 · risk settings | Demo scope only | The [cross-module review](SEC-08_CROSS_MODULE_SECURITY_REVIEW.md#findings-and-decisions) documents the scope. A risk signal can restrict a session. A low score cannot authorize a credential read. No production threshold approval is implied. |
| SEC08-04 · platform and recovery | Residual risk documented for the desktop demo | Trust in the local account and host processes remains necessary. The simulator gives no hardware biometric assurance. Locking releases references without guaranteeing erasure. A fresh unlock cannot establish local snapshot freshness or recover a deleted file. |
| Storage and rollback | VLT-07 regression checks passed within one unlock | Preserve the limits on independent rollback detection, already committed writes and power-loss durability. The [recovery design](key-management-and-recovery.md#future-design-only) adds no restore capability. |

## Release evidence and reviewers

**Release blockers.** Independent review, integrated SEC08-01 evidence
and matching BE-19 results remain open. No additional key exposure or
loss of committed data was observed in the reported scenarios.

The tracked paths in the branch and fetched main contained no
`docs/backend-test-report.md` or file matching `BE-19` at review time.
This leaves the BE-19 evidence for #134 unverified. A separate
branch or PR may contain relevant results. Obtain its tested SHA, target OS, commands and
results from Oğuz Arda. Check enrollment, signed login, vault CRUD and
reopen, risk restriction, fresh proof and unlock, cross-owner denial,
expiry and backend or worker failure against the integrated revision.
Any unresolved access-control, key-exposure or data-loss blocker keeps
release approval pending.

| Responsibility | Assigned reviewer or owner | Evidence status |
|---|---|---|
| Session policy and coordination of #135 | Kaan | Branch owner. Cannot supply independent approval of this work. |
| Cryptographic boundary, file handling and key lifecycle | Oğuz Arda | Independent decision pending. |
| Desktop authorization, reauthentication and autofill | Doğukan | Independent decision pending. |
| Simulator and platform assumptions | Görkem | Platform review requested by SEC-08. No approval recorded here. |

For each independent review, record the reviewer, date, full candidate SHA,
decision, unresolved findings and evidence link on the PR. Compare the
actual frozen revision with the reviewed branch. Rerun tests for changed
boundaries, reconcile BE-19 with the same source revision and confirm the
final CI result before recording a release decision.

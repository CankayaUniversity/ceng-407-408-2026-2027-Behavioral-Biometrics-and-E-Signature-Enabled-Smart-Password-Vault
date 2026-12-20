# Heisenberg Vault desktop demo · APP-07 / ACC-01

Issue #137 targets a logged-in macOS desktop with an unlocked login Keychain.
The fingerprint and timing samples are simulated. The Python signer, local
backend, session restrictions, Keychain-backed device storage and encrypted
vault run through the application. No physical sensor or participant data is used.

## Clean rehearsal

Use Python 3.11+ with venv, Git, Node 24 and npm 11. Allow package downloads
and local loopback connections. Close any earlier rehearsal. From the repository root run

```bash
bash scripts/demo-rehearsal.sh
```

The script clones local HEAD into a temporary directory and applies the tracked
UI kit diff so a pre-commit candidate can be tested. It also copies the candidate service test from
`tests/integration/test_desktop_demo.py`. It excludes other untracked
files, existing dependencies, app profiles and databases. For a release
rehearsal use a clean checkout of the exact revision being presented.
It creates a venv, installs requirements and runs the service test with an
in-process backend. It then installs locked npm packages, checks Electron,
builds the web workspace and runs the device tests. Playwright controls Electron twice
on the same build. Let it operate the windows. Each walk gets its own SQLite
database, simulator, vault and Electron profile. Only the in-walk restart
reuses that profile and backend. No separate Vite or backend process is needed.

Check the latest entry in [the rehearsal log](results/demo-rehearsal.md).
Only two consecutive walks marked PASS count. Record the same base revision
and patch digest in the presentation notes. An interrupted run is incomplete.

## Presenter cues and expected screens

The automation performs the following actions. The risk step uses the test
harness, so a manual click-through alone cannot reproduce that step.

| Step | Action and synthetic inputs | Expected result |
| --- | --- | --- |
| 1 | Select **Vault** before signing in. Choose **Create user and enroll device** and keep **Local backend + Python simulator**. | Login blocks vault access. Enrollment shows the local backend label. |
| 2 | Enter **APP04 smoke**, Continue, device **app04-smoke-device**, finger **right index**. Leave three-finger recovery off. Continue and **Start enrollment**. | Enrollment steps completed, backend PENDING. No session yet. |
| 3 | **Login → Begin sign-in → Simulate successful finger scan**. Open **Vault → Check vault status**. | Dashboard appears after verification. Vault says **No vault yet.** |
| 4 | Enter `test-master-only-for-smoke` twice. **Create vault**. Try `wrong-password`, then use the correct master password and **Unlock vault**. | Creation leaves it locked. The wrong password fails. The correct password opens it. |
| 5 | **Add entry** with title `Test website`, username `smoke-user`, password `synthetic-entry-secret` and notes `synthetic-recovery-notes`. **Save entry → Reveal**. Lock, check status and unlock again. Edit the password to `updated-entry-secret`, save and reveal. | The summary omits the password. Lock hides it. Reveal now shows the edited value. |
| 6 | Quit Electron fully (⌘Q for a manual run, not the red window button). Reopen with the same profile and backend. Do not enroll again. | Login shows **Saved simulator found**. No session or vault access survives exit. |
| 7 | Repeat only the sign-in and vault status actions from step 3. Unlock with the same master password and reveal. | A new session belongs to the original account. The same vault starts locked. The original record contains the edited password and notes. |
| 8 | The harness submits two synthetic enrollment windows and one elevated verification window through the live behavior bridge. It uses the legacy single-window policy and a disposable threshold of 2. | Security Status shows **Suspicious activity**. Password and notes disappear. A direct record read returns `UNAUTHORIZED_SESSION`. |
| 9 | **Start verification → Confirm simulated fingerprint**. Open **Vault → Check vault status**. | **Session authorization restored**. A fresh signed challenge restores the same session and preserves its deadline. The vault remains locked. |
| 10 | Unlock again, reveal the edited password, then **Sign out of application**. | The saved value returns only after unlock. Login shows **SIGNED_OUT** and vault access is denied. |

Never enter personal credentials. **Independent mock demo** and **Explore demo
workspace** cannot demonstrate authorization. Synthetic risk demonstrates the
restriction path only. It does not measure biometric accuracy.

## Recovery and reset

- **Install or build stops** — Check network access to PyPI, npm and Electron downloads, then check Python and Node versions. Run the command again from the repository root.
- **Backend startup fails** — Check loopback permission. If port 18047 is occupied, run `HEISENBERG_LOCAL_BACKEND_PORT=18048 bash scripts/demo-rehearsal.sh`. Leave other services running.
- **Device cannot be saved or restored** — Unlock Keychain. During manual enrollment use **Retry failed step** before quitting. If the saved device or entry is missing after restart, fail that walk. Preserve the original profile and database. Never re-enroll to claim continuity.
- **Restriction does not appear** — Check that the demo command ran with the local backend and the synthetic calibration fixture. Do not edit session state or substitute preview screens.
- **Challenge expires** — In a manual demonstration use **Retry verification** for a fresh challenge. If the session expired, sign in again and restart the walk. A master password is still required after recovery.
- **Any failed walk** — Note the last visible step and sanitized error in the log. Add a regression test or explain why one is unavailable. Run the whole command again for a new pair. The runner disposes of temporary data on normal exit. Never delete the regular application profile or repository database to reset the demo.

## Device demonstration · DEV-19

Use a disposable profile and synthetic entries only. The scan control supplies
a simulated result. The worker uses the paired key to sign a new challenge and
the backend decides whether to authorize the session.

1. Run the [clean rehearsal](#clean-rehearsal) for the success path. Point out
   the new session after restart and the unchanged encrypted record. After risk,
   explain why successful recovery still leaves the vault locked.
2. From the repository root run the following negative controls with the test
   environment installed. Each case creates an isolated fixture.

```bash
.venv/bin/python -m pytest -v tests/integration/test_device_acceptance.py -k 'failed_scan or disconnect or device_loss or lost_reauth'
(cd apps/desktop/ui/app-ui-kit && node --test tests/device-disconnect.test.cjs)
```

3. A failed scan returns 401. A simulated device removal between challenge and
   confirmation clears the old attempt. Reconnect alone cannot authorize a read.
   The worker tests also show cancellation and rejection of a delayed success.
   Compare the session and vault states with the [test results](results/device-protocol-attacks.md).
4. For a fresh demonstration rerun the script. Its temporary profile, local
   database and vault are discarded together. During one walk macOS restores
   the OS-protected device record. Linux has no equivalent persistence in this
   flow. Do not delete the regular profile or copy its keys into test fixtures.

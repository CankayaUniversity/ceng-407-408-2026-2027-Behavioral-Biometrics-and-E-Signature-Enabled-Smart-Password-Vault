# Device protocol test results · DEV-14, DEV-15 and DEV-17

19 December 2026 · macOS 26.7.3 arm64 · Python 3.14.0 · Node 24.13.1

Local candidate based on `3d62c7a9ab90d04ff62dd294343d876b9fbddd11` plus the
uncommitted #138 changes. These results do not certify a later merged revision.
Run from the repository root after [setup](../../README.md#quick-start).

```bash
.venv/bin/python -m pytest -v tests/integration/test_device_acceptance.py
.venv/bin/python -m pytest -q tests/integration/test_desktop_demo.py
cd apps/desktop/ui/app-ui-kit
node --test tests/device-disconnect.test.cjs
```

The [Python suite](../../tests/integration/test_device_acceptance.py) passed
**25/25**. The [worker suite](../../apps/desktop/ui/app-ui-kit/tests/device-disconnect.test.cjs)
passed **2/2**. FastAPI TestClient runs in process with fresh SQLite state, a
synthetic right-index slot and a temporary vault path. A fixture marks the
session suspicious to isolate recovery. The separate desktop demo test drives
risk through synthetic timing windows. No network target or physical reader is used.

## Proof rejection matrix

Each row runs twice in `test_rejected_proof`. The last two columns are observed
results. Every rejection returned no access token. The login session remained
`AUTH_PENDING` without a token hash. Recovery remained `REAUTH_REQUIRED` without
a new reauthentication timestamp. The vault rejected credential listing in both cases.

| Case | Input | Expected HTTP and code | Login | Recovery |
| --- | --- | --- | --- | --- |
| `forged_success` | Change signed false to true | 401 INVALID_SIGNATURE | PASS | PASS |
| `unsigned` | Remove signature | 422 VALIDATION_ERROR | PASS | PASS |
| `wrong_key` | Another simulator key with the same ID | 401 INVALID_SIGNATURE | PASS | PASS |
| `wrong_device` | Other device ID | 401 DEVICE_MISMATCH | PASS | PASS |
| `wrong_purpose` | Exchange login and recovery purpose | 401 REQUEST_MISMATCH | PASS | PASS |
| `expired` | Server deadline in the past | 401 EXPIRED_CHALLENGE | PASS | PASS |
| `failed_scan` | Authentic negative result | 401 VERIFICATION_FAILED | PASS | PASS |

## Lifecycle, replay and controls

| Test | Runs | Expected and observed outcome |
| --- | ---: | --- |
| `test_concurrent_duplicate_and_replay` | 2 | Login and recovery each produced one 200 and one 409 in a race. Later replay returned 409. Only the winner established server trust. Direct submission gave the desktop no vault access. |
| `test_replaced_attempt_and_fresh_control` | 1 | Replaced proof returned 409. The fresh proof restored the same session. Protected status reported no vault created. |
| `test_other_session_cannot_authorize_recovery` | 1 | Missing bearer and another session's bearer each returned 401. The correct bearer returned 200. Polling alone still could not open the vault. |
| `test_disconnect_requires_fresh_login` | 2 | Disconnect during login or recovery discarded the local attempt. Reconnecting could not resume it. A new challenge and scan created a different trusted session. |
| `test_device_loss_locks_open_vault` | 1 | Device loss blocked a read from an unlocked vault. Reconnect alone failed. Fresh login left the vault locked. |
| `test_verify_error_does_not_retry` | 3 | Lost reply after server success and HTTP 503 gave OUTCOME_UNKNOWN. Malformed 401 gave INVALID_LOGIN_RESPONSE. One submission each, no credential retained, no vault access. A fresh login succeeded. |
| `test_lost_reauth_reply_revokes_without_resubmission` | 1 | Lost recovery reply triggered one successful revoke in this fixture. No proof retry or vault access. |

The Node tests stop a real Python worker with a pending request and separately
inject a delayed success into the bridge after invalidation. The first returns
a non-retryable error. The second discards the stale result. Neither test
claims a physical cable was removed.

## Regression run

- Final macOS run of `.venv/bin/python -m pytest tests packages/behavioral_ai/tests -q`
  completed in 12.85 seconds with **1008 passed, 3 skipped, 1 warning**.
  The skips cover Windows ACL checks. Starlette reported a TestClient
  deprecation warning. Qt used the offscreen platform with an explicit plugin path.
- The full run included the 19 demo portal tests that could not bind loopback
  sockets in the earlier restricted environment. No setup errors remained.
- 58 focused Node checks passed across device pairing, disconnect, vault, login,
  live behavior, input monitoring and reauthentication. Web lint and build passed.
- The first run exposed inconsistent disconnect responses and unhandled malformed
  errors. The corrected cases are in the table above. See the
  [release checklist](../release-checklist.md) for independent reruns and limits.

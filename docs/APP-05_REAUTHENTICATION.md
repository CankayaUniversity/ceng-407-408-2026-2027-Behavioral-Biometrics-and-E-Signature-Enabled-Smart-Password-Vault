# APP-05 Security Status and reauthentication UI

[Issue #91](https://github.com/CankayaUniversity/ceng-407-408-2026-2027-Behavioral-Biometrics-and-E-Signature-Enabled-Smart-Password-Vault/issues/91) adds security alerts and an attempt-scoped recovery interface to the existing Security Status page.

## State and access

| Session snapshot | Presentation |
| --- | --- |
| `TRUSTED` | Session verified. The Vault still has its own master-password lock. |
| `SUSPICIOUS` | Suspicious activity. Protected navigation and credential access are blocked. |
| `REAUTH_REQUIRED` | Verification required. Protected access stays blocked. |
| `LOCKED` | The backend session is locked. This is separate from a locked local Vault. |
| `EXPIRED` and `REVOKED` | Terminal when reported. Start a fresh sign-in. |
| `FAILED` | Authorization could not be confirmed. Start a fresh sign-in. |
| `UNAVAILABLE` | Check the desktop and backend connection, then check session status. |

The trusted Python session bridge passes through recognized backend restrictions, retains the original session binding and bearer privately for `SUSPICIOUS` and `REAUTH_REQUIRED`, and clears active monitoring on entry. Status stays live across those states, while protected operations remain denied. Logout can still revoke that binding. The bridge discards the credential on expiry, rejection, device loss, or an unavailable backend. A later trusted status alone cannot promote a restricted binding in the desktop host. An ambiguous backend 401 is shown as rejection. It cannot distinguish revocation from server-side expiry. The renderer uses fixed copy and keeps backend diagnostics out of alerts.

Electron main uses the existing sender and frame checks. An unauthorized vault reply retires its worker and sends the existing `vault:invalidated` and `auth:invalidated` events. A denying auth status also retires the worker. The renderer drops protected pages and clears panels, fields and entries on invalidation. Each pending vault response and any follow-up read must still match the current generation and trusted UI snapshot. The Python vault worker separately rechecks backend authorization around protected operations. The renderer is a display and delivery safeguard.

## BE-12 contract and DEV-12 handoff

BE-12 (PR #109) is on main. Fresh, elevated scored scoped-input reports sent to `POST /v1/sessions/{session_id}/behavioral-risk-events` can change `TRUSTED` to `SUSPICIOUS` and invalidate pending recovery challenges. APP-05 reads the actual backend state using the existing desktop status path. The browser receives the sanitized snapshot through `auth:status`. This change does not add a behavioral-risk producer or a preload method.

- The trusted host requests `POST /v1/auth/challenges` with the existing bearer and `purpose: "reauthentication"`, `session_id`, `user_id`, and the original login `device_id`. Only `SUSPICIOUS` and `REAUTH_REQUIRED` are eligible. A successful 201 contains `session_id` and a versioned `challenge` with `challenge_id`, `request_id`, `user_id`, `device_id`, `purpose`, `nonce`, and `expires_at`. The challenge is single-use, valid for at most 60 seconds and bounded by session expiry. Issuance changes the same session to `REAUTH_REQUIRED`. A retry replaces the old challenge.
- The trusted host posts `version`, `challenge_id`, `device_id`, `payload`, and the device signature to `POST /v1/auth/verify` with the same bearer. The payload contains `request_id`, `user_id`, `purpose`, `nonce`, and the signed `verified` flag. A valid current success returns `{session}` and records `last_reauth_at`, preserving the bearer and original deadline. A signed failed scan consumes the attempt and leaves the session restricted. `EXPIRED_CHALLENGE`, `VERIFICATION_FAILED`, `REPLAY_DETECTED`, and `SESSION_STATE_CONFLICT` are meaningful only when returned explicitly. A generic 401 only indicates rejection.
- DEV-12 owns challenge issuance, matching the enrolled simulator identity, signing, native request and response validation, and trusted completion. The renderer-facing `ReauthenticationAPI` remains injectable. No production path issues a challenge that the desktop cannot complete or submits a simulated proof. The unavailable notice explains the desktop bridge dependency. The legitimate `SUSPICIOUS → REAUTH_REQUIRED` transition keeps the current renderer attempt alive. A backend `LOCKED` session offers fresh sign-in.
- The renderer uses an opaque attempt handle and a 15-second response timeout bounded by challenge expiry during verification. Cancel and timeout abandon the local attempt. BE-12 has no standalone challenge-cancel endpoint. DEV-12 must discard stale native replies and handle any already-transmitted proof without treating it as current. A retry invalidates its predecessor server-side. A verified result must be followed by a fresh authorized status read for the same active attempt, before accepting restoration. The existing master-password Vault unlock remains a separate operation.

| Dependency | Required integration |
| --- | --- |
| DEV-12 (#99) | Implement the trusted device and backend exchange. Confirm the still-current proof and same session before promoting the host binding. Expose narrowly scoped calls with safe attempt handles. |
| BE-13 (#94) | Deliver authoritative restriction reliably. Verify consistent authorization and stale-result rejection across backend and local Vault paths. |
| VLT-06 (#95) | Connect risk, expiration, inactivity and disconnect triggers to automatic Vault lock and binding retirement. |

Frontend cancellation cannot undo a transmitted proof or a committed filesystem write. Current remote restriction detection uses status polling and on-demand checks. End-to-end signed desktop recovery remains open.

## Validation

From `apps/desktop/ui/app-ui-kit` run `npm run test:app05` for deterministic attempt tests, then `npm run build` and `npm run test:app05:browser` for the rendered security states and delayed credential race. The browser test uses Playwright Chromium by default. Set `PLAYWRIGHT_CHROMIUM_CHANNEL=chrome` to use local Google Chrome. It uses simulated preload responses without creating a backend or changing the Vite port. It exercises keyboard activation, disabled controls, preview isolation and a separate master-password form after a fixture sign-in.

From the repository root, run `python -m pytest -q tests/unit/test_desktop_session.py` for the trusted status projection test. The existing login, vault and behavior test commands cover their respective regressions. The Python integration test `test_desktop_observes_be12_restriction_until_trusted_attempt_handoff` exercises risk, challenge issuance, signed verification, and logout against the real BE-12 routes. Its test harness submits the proof directly, so it is not a DEV-12 or Electron recovery test.

Part 2 local results on macOS were 13 APP-05 controller cases and one rendered Chrome case. The login, Vault, enrollment and behavior Node suites passed 9, 2, 10 and 13 cases respectively. Lint, type checking and build passed. Both `AEGIS_LOCAL_BACKEND_PORT=18047 npm run test:login:desktop` and `AEGIS_LOCAL_BACKEND_PORT=18047 npm run test:vault:desktop` passed against a disposable backend.

```sh
python -m pytest -q tests/unit/test_desktop_session.py tests/unit/test_reauthentication.py tests/integration/test_device_pairing.py tests/integration/test_behavioral_risk_api.py tests/unit/security tests/integration/security tests/security
```

The Python run passed 334 cases and skipped three Windows-only storage cases.

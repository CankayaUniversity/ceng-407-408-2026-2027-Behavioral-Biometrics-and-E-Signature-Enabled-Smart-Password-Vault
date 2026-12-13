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

## BE-12 contract and DEV-12 integration

BE-12 (PR #109) accepts elevated, scored, scoped-input risk reports that can restrict a trusted session and invalidate pending recovery challenges. APP-05 reports the actual backend state through the sanitized desktop status path.

Electron exposes a narrow `desktopReauth` interface. The renderer sees opaque attempt handles, a deadline and coarse outcomes. The Python worker obtains a BE-12 challenge using the existing bearer, validates the user/device/session context, signs it through the DEV-10 simulator, and checks the verification receipt against a fresh backend status read on the same session and expiry.

- The trusted host requests `POST /v1/auth/challenges` with the existing bearer and `purpose: "reauthentication"`, `session_id`, `user_id`, and the original login `device_id`. Only `SUSPICIOUS` and `REAUTH_REQUIRED` are eligible. A successful 201 contains `session_id` and a versioned `challenge` with `challenge_id`, `request_id`, `user_id`, `device_id`, `purpose`, `nonce`, and `expires_at`. The challenge is single-use, valid for at most 60 seconds and bounded by session expiry. Issuance changes the same session to `REAUTH_REQUIRED`. A retry replaces the old challenge.
- The trusted host posts `version`, `challenge_id`, `device_id`, `payload`, and the device signature to `POST /v1/auth/verify` with the same bearer. The payload contains `request_id`, `user_id`, `purpose`, `nonce`, and the signed `verified` flag. A valid current success returns `{session}` and records `last_reauth_at`, preserving the bearer and original deadline. A signed failed scan consumes the attempt and leaves the session restricted. `EXPIRED_CHALLENGE`, `VERIFICATION_FAILED`, `REPLAY_DETECTED`, and `SESSION_STATE_CONFLICT` are meaningful only when returned explicitly. A generic 401 only indicates rejection.
- The renderer uses a 15-second response timeout, bounded by challenge expiry during verification. `SUSPICIOUS → REAUTH_REQUIRED` keeps the current attempt alive. A backend `LOCKED` session offers fresh sign-in.

DEV-12 (PR #114) owns challenge signing and proof submission. A proof is insufficient on its own. APP-05 waits for a fresh backend status and the matching native completion acknowledgement before publishing `TRUSTED`. A rejected or stale acknowledgement leaves protected navigation blocked. Native challenge-service unavailability appears as a service error. BE-13 independently checks the private binding before returning Vault results. VLT-06 retires the old Vault worker on observed restriction and idle expiry. The renderer receives the same invalidation events used by ordinary Vault locking.

A cancelled attempt is removed from the native flow immediately and from the Python worker when its queued cancellation is processed. A new attempt obtains a fresh challenge and BE-12 invalidates the previous challenge. If cancellation occurs after the worker sent a proof that may have succeeded, the worker discards its credential and attempts backend revocation. If revocation cannot be confirmed, local access still stays denied and the user needs a fresh sign-in. Authorization restoration does not unlock the vault.

## Validation

From `apps/desktop/ui/app-ui-kit` run `npm run test:app05` for deterministic attempt tests, then `npm run build` and `npm run test:app05:browser` for the rendered security states and delayed credential race. The browser test uses Playwright Chromium by default. Set `PLAYWRIGHT_CHROMIUM_CHANNEL=chrome` to use local Google Chrome. It uses simulated preload responses without creating a backend or changing the Vite port. It exercises keyboard activation, disabled controls, preview isolation and a separate master-password form after a fixture sign-in.

Run the real Electron Vault and login smoke tests from the same workspace after building. Set `HEISENBERG_LOCAL_BACKEND_PORT` to a free port. The Vault smoke uses an isolated database and app profile. It enrolls a simulator, feeds synthetic timing windows through the existing desktop behavioral bridge, and lets the worker submit a qualifying event to the authenticated BE-11 endpoint. It verifies the alert, clearance of previously displayed password and notes, and denial of a direct Reveal call. It cancels one challenge, expires a second in the disposable backend, and completes a fresh challenge using DEV-12. The original session returns to `TRUSTED` with its original expiry. A fresh master-password unlock is still required. The same smoke advances the existing native idle clock to exercise VLT-06.

```sh
HEISENBERG_LOCAL_BACKEND_PORT=18047 npm run test:vault:desktop
HEISENBERG_LOCAL_BACKEND_PORT=18047 npm run test:login:desktop
```

### DEV-13 retry and timeout policy

The backend permits three issued reauthentication challenges per restriction
episode. An issued challenge uses a slot even if the user cancels, replaces it,
lets it expire, or submits a failed scan. Previously issued challenges are
recorded in the database, so restarting the UI does not reset the budget. A
successful signed proof resets the budget for a later restriction. A fresh
sign-in goes through the existing authentication flow and creates a new session.

A fourth issuance returns HTTP 429 with `REAUTH_ATTEMPT_LIMIT_REACHED`. The
last issued challenge can still be completed before its deadline. Once the
budget is exhausted and there is no usable challenge, the restricted session
remains ineligible for vault access. The desktop prompts for a fresh sign-in
and the vault still requires the master password.

The server's UTC clock determines the challenge deadline, which is at most 60
seconds after issuance and cannot exceed the session deadline. A proof at the
deadline is expired. The 15-second desktop request timeout bounds how long the
UI waits for a response. Retry invalidates the previous handle and challenge
while preserving session, user, device and purpose binding.

### APP-05 final verification

The Python tests cover rejection of another device's key, replaced proofs, newer risk, failed scans, revocation and expiry using the backend. Fixture tests cover logout during pending verification, unavailability and delayed renderer replies. These races are tested at their individual boundaries. The Electron smoke exercises successful recovery, cancellation before proof submission and backend rejection of an expired challenge. Remote restriction is detected at a live check or poll, plus backend response time.

From the repository root the macOS verification command was:

```sh
python -m pytest -q --ignore=packages/behavioral_ai/tests/test_collector.py tests packages/behavioral_ai/tests
```

Final macOS validation passed 819 Python tests with three Windows-only skips. The Qt collector file was outside this run. Node passed 15 APP-05, nine login, seven Vault, ten enrollment, five device-pairing, and 13 behavior cases. The local Chrome APP-05 test and both real Electron smoke scripts passed, along with lint, typecheck and build. The verification outage test injects an HTTP transport failure at proof submission and checks that local access is denied and reachable backend revocation succeeds.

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

The trusted Python session bridge preserves the original bearer privately in `SUSPICIOUS` and `REAUTH_REQUIRED` for recovery and logout. Protected operations remain denied. Terminal states clear the bearer. An ambiguous backend 401 is shown as rejection. The renderer uses fixed copy and keeps backend diagnostics out of alerts.

Electron main uses the existing sender and frame checks. An unauthorized vault reply retires its worker and sends the existing `vault:invalidated` and `auth:invalidated` events. A denying auth status also retires the worker. The renderer drops protected pages and clears panels, fields and entries on invalidation. Each pending vault response and any follow-up read must still match the current generation and trusted UI snapshot. The Python vault worker separately rechecks backend authorization around protected operations. The renderer is a display and delivery safeguard.

## Attempt lifecycle and handoff

Electron exposes a narrow `desktopReauth` interface. The renderer sees opaque attempt handles, a deadline and coarse outcomes. The Python worker obtains a BE-12 challenge using the existing bearer, validates the user/device/session context, signs it through the DEV-10 simulator, and checks the verification receipt against a fresh backend status read on the same session and expiry.

Each start or retry calls `begin` for a fresh opaque attempt handle and challenge deadline. Confirming the simulated fingerprint submits that handle to `verify`. Requests and verification have a 15-second UI response timeout, bounded by the challenge expiry during verification. Cancel, timeout, expiry, session changes, and unmount invalidate the local attempt and abort its signal. Late results cannot bypass the current-attempt check. A verified result triggers a separate current backend status read before restoring protected navigation. Ordinary polls cannot restore a locally restricted session. Explicit fresh sign-in uses the existing login flow. Both paths leave the Vault subject to a separate unlock.

| Dependency | Required integration |
| --- | --- |
| BE-12 (#93) | Issue and consume a fresh, purpose-bound challenge for the authenticated restricted session. Enforce its deadline, attempt replacement and terminal state rules transactionally. |
| DEV-12 (#99) | Own device signing and correlation in the trusted host. Keep session identity, proofs, credentials and device keys out of the renderer. Hold vault operations until the current UI attempt confirms the backend state. |
| BE-13 (#94) | Confirm consistent authorization and stale-result rejection across the backend and local vault paths. Deliver authoritative restrictions to the trusted host. |
| VLT-06 (#95) | Wire policy, expiry, inactivity and disconnect triggers into automatic vault lock and binding retirement, including failure cases. |

A cancelled attempt is removed from the native flow immediately and from the Python worker when its queued cancellation is processed. A new attempt obtains a fresh challenge and BE-12 invalidates the previous challenge. If cancellation occurs after the worker sent a proof that may have succeeded, the worker discards its credential and attempts backend revocation. If revocation cannot be confirmed, local access still stays denied and the user needs a fresh sign-in. Authorization restoration does not unlock the vault.

## Validation

From `apps/desktop/ui/app-ui-kit` run `npm run test:app05` for deterministic attempt tests, then `npm run build` and `npm run test:app05:browser` for the rendered security states and delayed credential race. The browser test uses Playwright Chromium by default. Set `PLAYWRIGHT_CHROMIUM_CHANNEL=chrome` to use local Google Chrome. It uses simulated preload responses without creating a backend or changing the Vite port. It exercises keyboard activation, disabled controls, preview isolation and a separate master-password form after a fixture sign-in.

From the repository root, run `python -m pytest -q tests/unit/test_desktop_session.py tests/integration/test_live_behavior.py`. The desktop Vault smoke test also exercises real Electron recovery against the real backend with a simulator. It explicitly seeds a restricted test session, cancels one attempt, completes a fresh challenge and requires the master password before restoring credential access.

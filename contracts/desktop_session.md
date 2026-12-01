# Private desktop session bridge — v1

No new HTTP endpoint is added. The private worker uses existing challenge,
verification, session-status and revocation endpoints from `auth_api.md`.

`window.desktopAuth` exposes only:

- `begin()` — issue a fresh challenge for the actual enrolled device.
- `complete(scanSuccess: boolean)` — sign and verify the pending simulated scan.
- `status()` — revalidate the private session credential, if one exists.
- `logout()` — clear local state, attempt server revocation.
- `onInvalidated(callback)` — subscribe to worker/session loss; returns unsubscribe.

Worker replies contain `schema_version: 1`, a lifecycle `state`, an
`authenticated` boolean consistent with that state, a fixed `reason` code,
`device_ready`, an ISO aware `expires_at` or null, and `mode: simulator`.
The native gate can also return a status-only busy/cancelled/bridge-error result;
such replies never establish authority. The UI ignores busy polls and fails
closed for invalid authentication responses.

No user/session IDs, challenge, nonce, signature, access token, private key,
backend URL or profile path are accepted from the renderer or returned in this
API. IDs visible in existing enrollment snapshots are not authorization.

`AUTH_PENDING` is based on validated backend challenge issuance. `TRUSTED`
requires a matching verification response and a fresh credential-authenticated
status check. A local `authenticated` flag is a display value, not a capability.
Dashboard visibility is guarded; future vault commands must independently check
private session authority as part of APP-04 and the security package contract.

APP-03 shares `DesktopSession` with AI-05. A behavioral match cannot mutate it to
trusted. Pending login attempts are single-use locally; retries use new
challenges. Sign-out cancels stale generations and is not dropped by later pause
commands. A reload or worker loss never recreates an enrolled device/session.

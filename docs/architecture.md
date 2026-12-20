# System architecture

The desktop uses Electron and React. FastAPI owns session decisions. A separate
local worker controls access to the encrypted vault. A trusted session is
necessary for vault use and never supplies the master password.

## Components and trust boundaries

| Component | Responsibility and data boundary |
| --- | --- |
| [Renderer and Electron host](../apps/desktop/ui/app-ui-kit/electron/main.cjs) | React requests actions through preload. The host validates the sender, gates protected calls during recovery and retires workers on invalidation. The renderer receives display state and requested entry data, never the signing key or session bearer. |
| [Enrollment worker](../apps/desktop/services/enrollment_worker.py) and [desktop authority](../apps/desktop/services/desktop_session.py) | Pair the simulated device, hold challenge context and bearer privately and confirm current backend status. Only an authorized worker can supply the private vault binding. |
| [Device protocol](../contracts/device_protocol.md) | Signs version, challenge ID, device ID and a payload containing request ID, user, purpose, nonce and result. The server stores the session association and expiration. |
| [Behavior service](../apps/desktop/services/live_behavior.py) | Processes timing samples from the app or the optional system monitor locally and reports risk events to the backend. A favorable score cannot create or restore a session. |
| [FastAPI and SQLite](../services/backend/app/api/) | Store user and device bindings, challenges, session state, audit events and risk data. The backend verifies proofs and enforces expiry and one-time use. |
| [Vault worker](../apps/desktop/services/vault_worker.py) | Checks authorization and the unlock generation. Argon2id derives the key that protects the local data key. AES-GCM protects records. Master passwords and plaintext vault records stay outside backend requests. |
| [Browser extension](../apps/browser-extension/README.md) | Requests an origin-matched fill through the native host. The desktop checks the current session, vault and selection before releasing a credential. |

The optional [system input monitor](system-input-monitoring.md) runs in a
separate process after opt-in. It reports keyboard timing and counts mouse
activity. Closing the window can leave the application running in the menu
bar or tray. Use **Quit** to terminate the desktop process during restart tests.

## From enrollment to recovery

1. The worker registers the user and pairs a public key with a one-time code.
   A saved simulator identity allows another sign-in after restart. Its presence
   grants no session. The backend pairing label can remain `PENDING`.
2. `POST /v1/auth/challenges` creates a login challenge and an `AUTH_PENDING`
   session. `POST /v1/auth/verify` verifies a positive proof and atomically
   promotes that session. The worker checks the returned bearer against
   `GET /v1/sessions/{session_id}` before treating it as `TRUSTED`.
3. The user unlocks the local vault separately. Protected results require
   current authorization. A changed authorization generation invalidates the
   previous unlock even if a restriction and recovery occur between polls.
4. Accepted risk evidence can move the session to `SUSPICIOUS`. Recovery uses
   a bearer-bound challenge for the same session in `REAUTH_REQUIRED`.
   A replacement invalidates the former attempt. Successful recovery updates
   `last_reauth_at` while preserving the original expiry. Native acknowledgement
   and a new vault unlock are still required.
5. Device loss clears local authorization when observed. Worker termination
   cancels outstanding work. A lost reply can leave a server-side change in
   place. Restart requires fresh sign-in and cannot resume an old attempt.

See [session enforcement](BE-13_SESSION_AUTHORIZATION.md),
[recovery](APP-05_REAUTHENTICATION.md), [review findings](SEC-08_CROSS_MODULE_SECURITY_REVIEW.md)
and [protocol results](results/device-protocol-attacks.md).

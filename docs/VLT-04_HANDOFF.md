# VLT-04: Security / Backend / Desktop Handoff

## Scope delivered by Security

- `packages/security/vault/lifecycle.py`: `AuthorizedVault` facade gates encrypted credential CRUD, creation and unlocking behind current session authorization. It checks authorization after operations and invalidates outstanding work when `restrict_session()` or `shutdown()` is called.
- `packages/security/vault/session_authority.py`: `BackendSessionAuthority` checks `GET /v1/sessions/{session_id}` using a Bearer credential kept inside the trusted process, requiring a matching `TRUSTED` session and unexpired time limit. Backend unavailability denies access.
- Unit and mocked-HTTP integration tests in `tests/unit/security/` and `tests/integration/security/`.

## Required desktop integration (not implemented here)

The trusted host (not React renderer) owns the backend session token and the only instance of `AuthorizedVault`. The renderer may request specific operations but must not provide authorization flags, backend tokens, or its own session identifiers, and must not get direct access to raw `VaultService`.

1. After a successful signed device authentication, construct `BackendSessionAuthority` from the trusted authentication result and create a *new* `AuthorizedVault` bound to that authority.
2. Send every credential read/list/create/update/delete and unlock request through that `AuthorizedVault` facade. Confirm that no IPC route can directly call the underlying `VaultService`.
3. On logout, risk restriction, expiration, session revocation or user-triggered lock: revoke/drop session eligibility and call `vault.restrict_session()` before allowing any more requests. Close the authority. On app shutdown call `vault.shutdown()` and close authority/HTTP client. Clear plaintext from renderer state, clipboard (where applicable), and pending responses as best effort.
4. A newly authenticated session needs a new authority/facade and an explicit master-password unlock. Never re-enable an old facade just because its session status becomes TRUSTED again.
5. Backend communication must use HTTPS except trusted loopback HTTP. A timeout or API failure denies access. Only accept the backend-verified session; frontend 'success' booleans are never trusted.

## Backend review requirements

- Confirm `/v1/sessions/{session_id}` continues to authenticate the Bearer credential, returns the correct owner/session, current state, `expires_at`, `created_at`, `last_reauth_at`, and `revoked_at`.
- Approve a monotonic session authorization revision or equivalent event/lease contract. A timestamp/identity fingerprint cannot prove the session did not transition away from TRUSTED and back between checks.
- Define delivery of restriction/revocation events to the trusted host. Polling alone cannot guarantee immediate key release.
- Review atomicity of persisted write operations: backend authorization checks and local file writes cannot be one transaction. Already-committed writes cannot be undone by a late denial.

## Acceptance evidence and limitations

- Local isolated tests cover correct password, wrong password, LOCKED/SUSPICIOUS/REAUTH_REQUIRED/EXPIRED/REVOKED, connectivity failures, logout, service restarts, and in-flight unlock restrictions.
- MockTransport responses do not constitute a full live FastAPI + Electron end-to-end test. Those acceptance checks remain open and should run on supported operating systems.
- Python dropping DEK references is *best effort* and does not guarantee wiping immutable bytes/strings from memory.

## CI

`.github/workflows/vault-windows.yml` runs security unit tests plus SEC-05 and VLT-04 integration tests on Ubuntu, macOS and Windows. It installs `httpx` as a test dependency and `pywin32` on Windows only. All OS jobs must pass before merge; `fail-fast: false` does not ignore failing jobs.

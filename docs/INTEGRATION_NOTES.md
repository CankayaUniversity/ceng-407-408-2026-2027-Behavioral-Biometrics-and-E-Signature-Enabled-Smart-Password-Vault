# VLT-04 integration notes

The `AuthorizedVault` class is a security gate in front of the existing `VaultService`. The underlying `VaultService` is not modified.

## Integration contract

- Construct **one** `AuthorizedVault` per active desktop/backend vault context.
- Pass a `session_permitted()` callback that consults current authoritative session policy. It must return `True` only when vault access is explicitly permitted. Do not derive this from cached UI login status.
- Route **all** vault create/unlock/credential methods through `AuthorizedVault`; do not expose the underlying service to UI callers.
- On logout, session invalidation, risk-based restriction or timeout: revoke the session in the authoritative session store **first**, then invoke `restrict_session()` immediately.
- On desktop/backend application shutdown, call `shutdown()`.
- On a subsequent authorized session, require a fresh master-password unlock.
- Ensure long-running operations are not allowed to expose a decrypted result after revocation. The facade checks authorization before and after operations.

## Session generation and concurrent logout

The facade now tracks an internal revocation epoch. `restrict_session()` and
`shutdown()` bump that epoch **before** waiting for an in-flight vault operation.
An old unlock/read result is rejected even if the user signs in again before the
original operation returns. Use a backend-provided, monotonically changing
`session_generation()` callback too; it catches identity changes when an
application event is accidentally missed. The generation must change on every
session replacement or permission-revocation transition, not just on login.

**Backend wiring contract (not yet connected):**

```python
vault = AuthorizedVault(
    backend=VaultService(storage),
    session_permitted=lambda: session_authority.current_vault_permission(),
    session_generation=lambda: session_authority.current_generation(),
)
# On backend logout/risk restriction:
session_authority.revoke_current_session()  # authoritative state FIRST
vault.restrict_session()                    # invalidate in-flight work
# On application shutdown:
vault.shutdown()
```

`session_authority` is illustrative: adapt to the real backend API and never use
UI state or a client-supplied flag as authoritative permission. Use this guarded
interface for **every** protected API route; direct calls to the raw
`VaultService` would bypass it. Session generation and permission checks must
have consistent ordering in the actual backend; consider an atomic session
snapshot to avoid a check/use race between separately sampled callbacks.

The facade cannot stop an already-running write from reaching disk before it
observes revocation. It prevents protected responses after revocation, and
serializes `restrict_session()` with completion, but request cancellation and
transaction-level policy for in-flight mutations require the application/backend
integration. Do not claim instantaneous secure memory erasure.

## Memory limitation

Locking drops Python references to the unwrapped DEK and metadata in `VaultService`; it cannot guarantee zeroization of immutable Python bytes, strings, copies, caches or memory dumps. Avoid holding or logging decrypted credentials beyond the request lifetime.

## Test commands

From the repository root (where all project dependencies and contracts are installed):

```bash
python -m pytest tests/unit/security/test_vault_lifecycle.py tests/integration/security/test_vault_lifecycle_integration.py -v
```

The tests use a lightweight test session callback, not the actual backend session store. Real session/event integration and Windows/macOS CI verification are still pending.

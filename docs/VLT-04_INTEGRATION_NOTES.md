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

## Important concurrency caveat

The existing facade serializes protected operations with an `RLock`. An in-flight unlock holds the lock; `restrict_session()` cannot acquire it until the unlock completes. The immediate revocation guarantee therefore relies on the authoritative session callback reflecting invalidation when the operation finishes. If permissions can be revoked and restored while a request is in flight, use an explicit session generation/epoch binding and verify it at completion before calling the integration production-ready. Do not treat this facade as a substitute for centralized authorization at every protected API boundary.

## Memory limitation

Locking drops Python references to the unwrapped DEK and metadata in `VaultService`; it cannot guarantee zeroization of immutable Python bytes, strings, copies, caches or memory dumps. Avoid holding or logging decrypted credentials beyond the request lifetime.

## Test commands

From the repository root (where all project dependencies and contracts are installed):

```bash
python -m pytest tests/unit/security/test_vault_lifecycle.py tests/integration/security/test_vault_lifecycle_integration.py -v
```

The tests use a lightweight test session callback, not the actual backend session store. Real session/event integration and Windows/macOS CI verification are still pending.

# VLT-04 — Backend session authorization adapter (stage 4)

## Files

- `packages/security/vault/session_authority.py` — `BackendSessionAuthority`
- `tests/unit/security/test_session_authority.py` — deny-by-default HTTP/session tests

## How the desktop host wires it

Only a **trusted** desktop/backend integration process may construct this object after
real signed device authentication succeeds and the backend issues an authenticated
session token. Do not construct it with data from React, Electron renderer IPC, or a
mock success flag.

```python

import httpx

from pathlib import Path
from packages.security.vault.lifecycle import AuthorizedVault
from packages.security.vault.session_authority import BackendSessionAuthority
from packages.security.vault.service import VaultService
from packages.security.vault.storage import JsonVaultStorage

# Example values only.
# Real values must come from trusted authentication.

trusted_session_id = "example-session-id"
trusted_user_id = "example-user-id"
trusted_bearer_token = "example-token"
private_vault_path = Path("/path/to/private/vault.json")

client = httpx.Client(
    base_url="http://127.0.0.1:8000",
    timeout=2.0,
)

authority = BackendSessionAuthority(
    client=client,
    session_id=trusted_session_id,
    user_id=trusted_user_id,
    bearer_token=trusted_bearer_token,
)

vault = AuthorizedVault(
    VaultService(JsonVaultStorage(private_vault_path)),
    authority.permitted,
    vault_exists=True,
    session_generation=authority.generation,
)

```

On logout, timeout, risk restriction or app shutdown, the trusted host MUST call
`vault.restrict_session()` (or `vault.shutdown()` on shutdown), close `authority`, and
revoke/expire the backend session as appropriate. New login => new authority and new
vault facade. Do not make raw `VaultService` available through renderer IPC.

## Important limitations / handoff

1. `BackendSessionAuthority` makes a fresh authorized `GET /v1/sessions/{session_id}`;
   it requires `TRUSTED`, the expected user/session IDs, nonexpired timezone-aware
   timestamps and no revocation. HTTP errors or backend unavailability deny access. It
   does not grant trust from a session ID alone.
2. The server token is used only inside the trusted process. HTTPS is required except
   for loopback HTTP. Do not log it or persist it in browser storage.
3. `session_generation` uses `session_id`, `created_at`, and `last_reauth_at`. This is
   not a monotonic backend state revision; if a session transitions away from `TRUSTED`
   and back between polls without a revision change, the adapter cannot prove the
   transition occurred. Backend event delivery (calling `restrict_session`) and an
   authoritative monotonic session revision or authorization lease are needed for a
   stronger race guarantee. Discuss this interface with BE-04/BE-09 owners before merge.
4. A synchronous live check around a Python operation cannot guarantee atomic
   authorization of an already-started persistent write. API permission changes and file
   writes are not part of one transaction. Denial of *returned data* is enforced at
   checkpoints, but any write already committed may remain; do not claim otherwise.
5. Python can release references to DEK and plaintext, but cannot guarantee zeroization
   of strings or immutable bytes.
6. This stage supplies an **HTTP adapter**, not the Electron IPC or logout integration.
   Desktop/backend owners must wire it in and test with a running service.

## Test

```bash
python -m pytest tests/unit/security/test_session_authority.py -v
```

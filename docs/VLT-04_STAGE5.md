# VLT-04 - Backend authorization / real vault integration tests (stage 5)

## Added file

- `tests/integration/security/test_vault_backend_authority_integration.py`

## Scope

This suite combines `BackendSessionAuthority`, `AuthorizedVault`, real
`VaultService`, Argon2id, AES-GCM, and `JsonVaultStorage`. The backend HTTP
contract is simulated with `httpx.MockTransport`; no FastAPI server or
Electron process is started. Secrets in tests are synthetic.

Covered scenarios:

- TRUSTED backend session plus correct master password required.
- Incorrect master password cannot unlock the vault.
- Non-TRUSTED backend states deny access and lock an unlocked vault.
- An offline backend denies access and does not unlock on reconnection.
- Logout/session authority closing invalidates old operations.
- Expired session denies access.
- Reauthentication/restriction requires an explicit re-unlock.

## Run

```bash
python -m pytest \
  tests/unit/security/test_vault_lifecycle.py \
  tests/unit/security/test_session_authority.py \
  tests/integration/security/test_vault_lifecycle_integration.py \
  tests/integration/security/test_vault_backend_authority_integration.py -v
```

## Integration handoff (not implemented in this stage)

- Desktop trusted process must construct the authority after successful
  signed login, keep the Bearer token outside renderer IPC, and provide
  a vault API that never exposes the raw `VaultService`.
- Logout, risk restrictions, token expiration and app exit must promptly
  invalidate authorization and invoke `restrict_session()` / `shutdown()`.
- Backend needs a reviewed monotonic session revision or explicit
  revocation notification for stronger concurrent authorization guarantees.
- An already committed filesystem write cannot be undone by later denial.
- Run tests against the actual FastAPI app and test Electron IPC/shutdown
  behavior before claiming complete end-to-end VLT-04 integration.

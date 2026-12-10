# BE-13 authorization during session restriction

[Issue #94](https://github.com/CankayaUniversity/ceng-407-408-2026-2027-Behavioral-Biometrics-and-E-Signature-Enabled-Smart-Password-Vault/issues/94) applies the BE-12 session policy to protected backend and local Vault operations.

## Enforcement

- The backend's existing bearer lookup checks the stored token hash and current owner/session record. Only known nonterminal states can use the authenticated status and revocation paths. Audit reads additionally require `TRUSTED`. Risk reporting and reauthentication retain their own BE-11 and BE-12 eligibility checks. Credential storage and CRUD are local.
- Electron main validates the sender, frame, and origin before routing the allowlisted Vault IPC. The bridge requests a current private binding before each operation and again before forwarding a successful result. The worker and reply must match the session, owner, bearer, and last reauthentication timestamp. A failed or changed binding denies access. If the private session worker is busy, the Vault bridge returns a retryable busy outcome without returning the protected result. Neither the binding nor backend diagnostics are exposed to the renderer.
- The private Vault adapter uses `AuthorizedVault` and `BackendSessionAuthority` for creation, status, unlock, listing, detail, add, update, and delete. These operations require an owner-matching, currently valid `TRUSTED` session. Unknown states, malformed replies, outages, timeouts, expiry and revocation deny access. Listing returns summaries. Copying a secret requires obtaining the currently authorized detail. Emergency lock, logout and worker shutdown can run without successful backend authorization.
- The unlocked key is associated with the authorization generation at unlock. A changed generation requires a new master-password unlock. In-flight requests recheck live authorization and the local restriction epoch before returning. An epoch change during a backend generation query is also rejected.

## Recovery and notification

`SUSPICIOUS` and `REAUTH_REQUIRED` retain a private desktop bearer for status, logout and future DEV-12 recovery. The desktop status path cannot promote that binding on its own. Existing native denial and retirement paths send the sanitized `vault:invalidated` event and, on authorization denial, `auth:invalidated`. APP-05 clears visible credentials and cancels pending delivery. DEV-12 still owns the trusted proof exchange. Its completion must confirm the active attempt before promoting desktop authorization.

VLT-06 (#95) owns automatic lock across all lifecycle triggers and the timing of remote restriction delivery. On notification, the host must invalidate the existing generation and retire the bound worker before delivering further results. BE-13 protects on-demand operations and return checkpoints even if that notification has not arrived. It cannot guarantee immediate idle lock for an unobserved backend change, retract previously delivered secrets, or roll back an already committed local write. Continuous delivery and complete lifecycle locking remain separate work.

## Validation

The Python security suites cover every protected operation across restricted states, invalid responses and outages, including a delayed decrypted read during restriction and a delayed unlock during logout. The real backend tests cover restricted audit access, cross-owner bearer rejection, and newer risk invalidating a prior reauthentication challenge.

```sh
python -m pytest -q tests/unit/test_desktop_session.py tests/unit/test_reauthentication.py tests/integration/test_device_pairing.py tests/integration/test_behavioral_risk_api.py tests/unit/security tests/integration/security tests/security
```

From `apps/desktop/ui/app-ui-kit`, run `npm run test:app05`, `npm run test:login` and `npm run test:vault`. The graphical `npm run test:vault:desktop` test uses an isolated real backend and Electron profile. Its restriction case projects a database state change, calls Reveal directly through preload, and verifies that emergency locking and a fresh password unlock still work. Set `AEGIS_LOCAL_BACKEND_PORT` to an unused port if the default 8000 is busy.

# SEC-12 — Desktop vault keys and recovery

Issue #135 · 2026-12-19 · Local JSON vault v1 · VLT-07 baseline `b36a21e`

**A verified session lets the owner request an unlock.** The desktop still
needs the master password and the matching vault file. Once the vault locks,
an owner who has lost the password has no supported way to decrypt the
entries in v1. An email check, a new device or a successful reauthentication
cannot supply the missing key.

## What each action restores

| Action | Result | What the owner still needs |
|---|---|---|
| Sign in or complete a permitted reauthentication | The backend can authorize a session for the owner. | A fresh local unlock after the authorization changes. |
| Pair or replace a device | An authorized device can participate in future proofs. | Separate authorization to access the vault and the original unlock material. |
| Unlock the local vault | The worker can use the data key while unlocked under the same authorization. | All records must pass validation before the operation can return entries. |
| Recover a lost vault key | No such action exists in the desktop v1 design. | An independent recovery method arranged before the loss would be necessary. |

A behavioral alert can restrict access. A low score cannot grant access.
The simulator demonstrates device proof without physical biometric assurance.
The desktop assumes a trusted OS account and local processes, as recorded in
[ADR-0007](decisions/ADR-0007-vault-security-architecture.md).

## How desktop v1 protects the keys

| Material | Origin and use | Local lifetime and storage |
|---|---|---|
| Master password | The owner enters it locally. The worker uses its UTF-8 bytes without implicit normalization. | The file contains neither the password nor a plaintext copy of either key. The backend does not receive the password. |
| Salt and derivation settings | Creation generates a fresh 16-byte salt. The desktop defaults to Argon2id with 65,536 KiB of memory, three passes and four lanes. | The file stores the salt and parameters. Unlock validates the stored settings against the reader limits before deriving a key. |
| Key encryption key (KEK) | Argon2id derives 32 bytes from the password, salt and settings. The KEK protects the data key. | The service uses it only during creation or unlock and retains no KEK in its unlocked state. |
| Data encryption key (DEK) | Creation generates an independent random 32-byte key for this vault. It protects credential records. | The file stores the wrapped DEK in `key_envelope`. The worker retains the unwrapped DEK during unlocked use and releases its reference on lock. |

The [vault service](../packages/security/vault/service.py) wraps the DEK
with AES-256-GCM and leaves a newly created vault locked. At unlock it
authenticates the envelope and checks that the snapshot stayed stable during
derivation. Each [credential](../packages/security/vault/credential.py) has
its own encrypted payload. The [encryption helper](../packages/security/crypto/aead.py)
generates a fresh random 12-byte nonce for each encryption and stores the
authentication tag with the ciphertext. The [format contract](SEC-10_VAULT_REVIEW.md#format-contract)
lists the metadata authenticated at each layer.

The service checks every record before returning a credential list, releasing
one entry or changing the file. One damaged record blocks the operation.
The [session gate](../packages/security/vault/lifecycle.py) checks the
authorization again before returning protected results. A changed session
generation invalidates the previous unlock even if the session is trusted again.
Locking releases references on a best-effort basis. Python cannot guarantee
that every memory copy has been erased.

## What happens after loss or failure

| Situation | Desktop v1 outcome |
|---|---|
| Lost device, failed proof or unavailable backend | Access stays blocked while authorization cannot be confirmed. Restoring authorized access still requires a separate local unlock. |
| Forgotten password, including after an account reset | Once locked, the existing vault cannot be reopened through the app without the correct password. Creating a different vault cannot recover old entries. |
| Missing file, deleted entries or reformatted computer | A password cannot recreate ciphertext. Without an intact copy containing those entries, the missing data is unrecoverable. |
| Damaged envelope, salt or records | The affected unlock or credential operation fails. Preserve the original file. The app offers no automatic repair or partial export. |
| File changes during unlocked use | The next affected operation rejects the stale snapshot and locks. After a fresh unlock there is no independent history proving that a valid file is the newest one. |
| Write reports a storage error | Replacement may already have succeeded. Reopen the current file and check the entries before retrying to avoid a duplicate change. |

[VLT-07](VLT-07_VAULT_STATE.md) tracks file changes only within an unlock.
The [sync review](SEC-08_CROSS_MODULE_SECURITY_REVIEW.md#access-decisions-and-evidence)
describes opaque snapshots and revision checks on writes. These checks give
no guarantee of backup retention, local freshness after restart or recovery
of the password. This document makes no claim that a portable or mobile
snapshot can replace the desktop file.

## Future design only

**SEC-12 documents a design only.** The project plan defers SEC-14 recovery
work until after the demo. Account recovery remains a separate P1/P2 decision.
Vault-key recovery is P2. All actions below are unimplemented and require a
separate format and security review before any UI or API work.

1. **Prepare while access is healthy.** Require current owner authorization
   and a fresh unlock. A future client could generate a high-entropy recovery
   key locally, show it once and require the owner to confirm offline storage
   separate from the backup. Email could help verify account ownership only.
2. **Protect a copy.** A versioned backup would contain the encrypted records,
   original envelope and a separate recovery envelope wrapping the same DEK
   under the recovery key. Authenticate the backup contents, vault identity,
   format, revision and envelope purpose together. Keep the recovery key out
   of the backup, backend, logs, analytics and support requests.
3. **Restore into a separate location.** Require account authorization and
   explicit device approval where needed. Verify the recovery envelope,
   backup identity and all records locally before publishing anything.
   Reject mismatched, incomplete or altered copies without replacing the live
   file. Show the backup revision and warn when freshness cannot be verified.
4. **Return to normal use.** Require a new master password and fresh salt,
   wrap the recovered DEK locally and verify the replacement before switching.
   End locked and require a normal unlock. Keep the original copy intact
   until the owner verifies the restored entries.
5. **Handle loss or exposure.** Losing both unlock paths leaves the backup
   inaccessible. Treat disclosure of the recovery key together with its
   backup as exposure of the saved credentials. Plan for a new DEK, new
   recovery material, re-encryption and rotation of affected site passwords.
   Revoking a device cannot invalidate a copy already held elsewhere.

No recovery phrase format, server escrow, support override, automatic
backup schedule or cross-device restore protocol is selected here. Before
shipping, test wrong keys, mixed vaults, interrupted restores, stale copies
and changed authorization using disposable data.

## Evidence for current behavior

- [SEC-09](../tests/integration/security/test_sec09_vault.py) checks wrong
  passwords, damaged data and restricted access after file replacement.
- [VLT-07](../tests/integration/security/test_vlt07_vault.py) checks live
  snapshot changes, failed writes and lock state after reauthentication.
- [Adapter tests](../tests/integration/security/test_vault_adapter.py) check
  that a new authorization generation cannot inherit an unlocked vault.

These tests exercise the existing desktop controls. The future design has
no recovery test results. The design review draws on OWASP guidance for
[key separation](https://cheatsheetseries.owasp.org/cheatsheets/Cryptographic_Storage_Cheat_Sheet.html#encrypting-stored-keys)
and [key compromise](https://cheatsheetseries.owasp.org/cheatsheets/Key_Management_Cheat_Sheet.html#key-compromise-and-recovery).

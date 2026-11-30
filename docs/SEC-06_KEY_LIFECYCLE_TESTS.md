# SEC-06 encryption key lifecycle tests

Issue #75 extends the existing vault suites. The session tests use VLT-04 as merged into main in `f2dce63`. The independent vault integration module has no VLT-04 imports. The existing vault workflow already runs the modified test files on Windows, macOS, and Linux.

## Coverage matrix

The unit paths below are relative to `tests/unit/security`. The integration paths are relative to `tests/integration/security`.

| Requirement | Existing coverage | SEC-06 additions | VLT-04 dependency |
| --- | --- | --- | --- |
| Key availability and repeated locks | `test_vault.py::test_unlock_with_correct_password` and `test_credential_crud.py::test_locked_operations_rejected` | `test_vault_integrity.py::test_repeated_lock_releases_dek_and_reunlock_recovers_same_key` checks construction, creation, two lock calls, blocked reads, and recovery of the same DEK and credential after password unlock. | None |
| Wrong password and malformed envelope | `test_vault.py` already covers wrong passwords, envelope metadata, vault identity/version, KDF tampering, and resource caps. | `test_vault_integrity.py::test_failed_unlock_releases_dek_preserves_disk_and_redacts_errors` covers locked, previously unlocked, and reopened services. `test_modified_envelope_cannot_unlock` adds nonce corruption. `test_invalid_kdf_during_reunlock_discards_previous_dek` checks cleanup after an invalid cost. These tests check blocked access and disk preservation. | None |
| Record integrity and key cleanup | `test_vault_integrity.py::test_modified_record_fails_closed_after_reopen` and `test_record_metadata_tampering_detected_on_reopen` cover nonce, ciphertext, identity, and version. `test_credential_security.py::test_envelope_change_invalidates_unlocked_state` covers a changed cached header. | `test_vault_integrity.py::test_integrity_failure_prevents_writes_and_preserves_disk` now checks DEK release and confirms that restoring intact bytes still requires an explicit password unlock. | None |
| Plaintext, key, and error exposure | `test_vault_integrity.py::test_crud_persists_across_service_instances_without_plaintext` checks disk secrecy and password-free listing. | `test_failed_unlock_releases_dek_preserves_disk_and_redacts_errors` checks known synthetic secrets and the live DEK and derived KEK in hex and Base64 against persisted JSON, failed-unlock and blocked-read messages, and captured Python logs. | None |
| Logout, shutdown, expiration, and reauthentication | `test_vault_backend_authority_integration.py::test_restricted_backend_state_locks_unlocked_real_vault`, `test_expired_or_wrong_identity_cannot_read`, and `test_reauth_generation_change_requires_reunlock` exercise the session-authority adapter. | `test_vault_lifecycle_integration.py::test_logout_revokes_credential_access_until_fresh_unlock` and `test_shutdown_clears_access_but_not_encrypted_file` now assert release of the service's DEK reference. | Merged |
| Delayed unlock and read results | `test_vault_lifecycle.py` covers stale results with a fake vault. `test_vault_lifecycle_integration.py` covers synchronous changes during real unlock. | `test_vault_backend_authority_integration.py::test_inflight_crypto_rechecks_backend_before_return` covers logout during the derivation call, logout after credential decryption, a changed backend session generation, and a backend outage. Every case checks denial at the return checkpoint, key cleanup, disk preservation, and no automatic unlock when authority is available again. | Merged |

## Test boundaries

- Repeated lock and unlock use the same service. The reopen cases construct a fresh service against the same file in the same Python process. An OS process restart and Electron lifecycle integration remain untested.
- Threaded tests use events to pause the real vault operation before Argon2id runs or after authenticated credential decryption. The HTTP transport simulates the backend. A signal after local revocation records when the invalidation epoch has advanced. Local logout still depends on the application calling the facade with the authoritative session transition.
- Session revocation can invalidate a pending result at the facade's return checkpoint. A filesystem write already committed by that operation remains committed. AES-GCM detects tampering of the authenticated ciphertext and associated data. Rollback to a valid old snapshot, record deletion, and replacement with a complete previously authenticated snapshot are outside that guarantee.
- The private DEK check establishes that the service drops its reference on lock. Python cannot guarantee memory zeroization, erase immutable bytes or strings, remove every copy of plaintext, or provide physical RAM erasure. A compromised OS can inspect process memory. The leakage checks cover the selected files, exception messages, and Python logs.

## Validation

Local validation used Python 3.12 on macOS. The full security suite passed 204 cases and skipped three Windows-only storage cases. The GitHub Actions matrix has yet to run for these local changes.

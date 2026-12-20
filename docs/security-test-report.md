# SEC-11 — Desktop vault security test report

Issue #135 · 2026-12-19 · Local v1 JSON vault

**Result.** Windows recorded **422 Python passes and 33 Node passes** with
zero failures. Four Python cases and one Node case were skipped. Under the
tested conditions, the vault denied access after a wrong password, record
damage or loss of authorization. VLT-07 also rejected changes to the file
while the vault was unlocked.
A fresh unlock cannot establish whether an otherwise valid file is the
latest copy.

## Tested revisions

- Clean Windows checkout on `SEC-09-13-VLT-07` — `aa0da09bc266ff5ac168f5aa53bbc2e22126c057`.
  This includes SEC-09 `3ff2e7c`, SEC-10 `be8b9cb`, VLT-07 `b36a21e`
  and SEC-12 `aa0da09`. The report does not certify a later merge.
- Linux reference — `14453bc617712c75ba585c70dd847a4ae5c64a29` with
  the SEC-09, SEC-10 (including Windows evidence), VLT-07 and SEC-12
  patches applied locally. This older base supplies complementary POSIX
  evidence. Only Windows results refer to the candidate checkout.

| Run | Passed | Failed | Skipped | Duration |
|---|---:|---:|---:|---:|
| Windows candidate · Python security suites | 422 | 0 | 4 | 24.45 s |
| Windows candidate · Node vault bridge | 8 | 0 | 0 | 75.97 ms |
| Windows candidate · APP-05 reauthentication | 16 | 0 | 0 | 171.76 ms |
| Windows candidate · Autofill | 9 | 0 | 1 | 113.04 ms |
| Linux reference · Python security suites | 423 | 0 | 3 | 5.91 s |
| Linux reference · Node vault bridge | 8 | 0 | 0 | 83.02 ms |

Windows AMD64 used Python 3.11.9, pytest 9.2.0 and Node 24.4.1.
The single Windows pytest warning came from AnyIO importing the deprecated
`CallSpec2` alias.
Linux x86_64 used Python 3.12.16, pytest 9.2.0 and Node 24.24.0.
The Linux pytest run excluded HTTP, HTTPS and ALL proxy variables. Results
overlap across platforms. Each full Python run includes the 21 SEC-09
cases, nine SEC-10 collector cases and 18 VLT-07 cases.

**Platform skips.** Windows skipped the four POSIX tests in
[test_vault.py](../tests/unit/security/test_vault.py) for symlinks,
world-readable files, non-regular files and owner-only creation.
Linux ran those checks and skipped the three [Windows storage tests](../tests/unit/security/test_storage_windows.py)
for creation and atomic updates, non-private ACLs and reparse points.
The Windows run reported no skips in that module.

The Windows autofill run skipped `native messaging framing reaches the
desktop through a private socket`. SEC-13 confirmed that the test explicitly
skips `process.platform === "win32"`. This transport remains unverified
by that run. No macOS or hosted CI result is attributed to this candidate.

## Evidence by boundary

The integration fixtures use disposable files, synthetic credentials and
real local encryption. The desktop adapter receives session responses through
`httpx.MockTransport`. Concurrency tests pause work at defined checkpoints
or insert a cooperating writer at a specific point. These are controlled
interleavings, without a claim of exhaustive scheduler coverage.

### Primitives and record binding

| Test source | Observed behavior |
|---|---|
| [Argon2id](../tests/unit/security/test_kdf.py) · `test_derive_key_is_deterministic` and salt/password variants | The same inputs reproduce the key. The chosen alternate inputs produce different keys. Invalid inputs are rejected. |
| [AES-GCM](../tests/unit/security/test_aead.py) · `test_round_trip`, `test_wrong_aad_rejected`, `test_wrong_key_rejected` | Round trips preserve the input and check nonce and tag lengths. Changed associated data, ciphertext and the wrong key fail authentication. |
| [Credential encryption](../tests/security/test_credential_crypto.py) · `test_record_id_swap_rejected`, `test_other_vault_rejected` | Moving ciphertext to a different record or vault fails. The update test observes distinct nonces in two encryptions. |

### Persistence and integrity

| Test source | Observed behavior |
|---|---|
| [SEC-09](../tests/integration/security/test_sec09_vault.py) · `test_invalid_file_rejected_on_unlock` | Altered wrapped keys and envelope nonces return `UNLOCK_FAILED`. Truncated JSON, malformed records, format version zero, unsupported KDF and excessive cost return `INTEGRITY_FAILURE` before derivation. The damaged bytes remain unchanged. |
| [SEC-09](../tests/integration/security/test_sec09_vault.py) · `test_damaged_second_record_blocks_entire_operation` | A bad ciphertext, nonce or version in the second record blocks get, list and update, including requests targeting the intact first entry. |
| [Integrity suite](../tests/integration/security/test_vault_integrity.py) · `test_crud_persists_across_service_instances_without_plaintext` | A new service reads the committed edit and observes the deletion. Selected synthetic values are absent from the file. This reopen occurs inside one Python process. |
| [VLT-07](../tests/integration/security/test_vlt07_vault.py) · `test_previous_snapshot_invalidates_live_access` | Replaying an earlier file during an unlock blocks get, list, add, update and delete. Restoring the latest bytes still requires a fresh unlock. |
| [VLT-07](../tests/integration/security/test_vlt07_vault.py) · `test_second_writer_requires_refresh_without_losing_first_edit` and read/unlock races | A stale writer cannot overwrite the first commit. The injected changes during derivation and protected reads prevent delivery of the stale result. |
| [VLT-07](../tests/integration/security/test_vlt07_vault.py) · `test_replace_denied_locks_and_keeps_original` and `test_directory_sync_failure_after_replace_requires_fresh_read` | Both injected failures lock the vault. Refusing replacement preserves the original. After replacement the new entry can already be visible, so inspect the file before retrying. |

### Key lifecycle

- [SEC-09](../tests/integration/security/test_sec09_vault.py) exercises a
  wrong password on locked and unlocked services. The service releases its previous data key reference.
  Subsequent credential operations fail, disk bytes stay unchanged and the
  correct password restores access under the still-trusted test session.
- [SEC-06 integrity tests](../tests/integration/security/test_vault_integrity.py)
  cover repeated lock, re-unlock, failed unlock and selected secret checks
  in file bytes, error text and captured Python logs. The checks include
  hex and Base64 representations of the test data key and wrapping key.
- [Lifecycle integration](../tests/integration/security/test_vault_lifecycle_integration.py)
  covers logout, shutdown and revocation during unlock. A new authorization
  generation requires another explicit unlock. The service releases its data
  key reference. These checks cannot establish memory erasure.

### Authorization and desktop delivery (SEC-07)

- [Direct adapter calls](../tests/integration/security/test_vault_adapter.py)
  exercise eight protected operations against 15 denial conditions, including
  the wrong owner, restricted states, expiry, timeout and malformed responses.
  A renderer claim of trust is rejected. The positive control requires both
  current authorization and a separate successful unlock.
- [Backend authority tests](../tests/integration/security/test_vault_backend_authority_integration.py)
  and `test_pending_operation_is_denied_at_return_checkpoint` in the adapter
  suite withhold delayed results after a session change or an outage.
  A separate [SEC-09 replay case](../tests/integration/security/test_sec09_vault.py)
  verifies that restoring an old file cannot authorize a restricted session.
- [Node bridge tests](../apps/desktop/ui/app-ui-kit/tests/vault.test.cjs)
  cover an idle deadline, changed bindings and late replies. On
  `STORAGE_FAILURE` the bridge detaches the test worker and issues an
  invalidation callback. The test does not inspect rendered pixels or the DOM.
  The adapter's `test_subprocess_framing` starts a Python worker and checks
  pipe handling. Neither test establishes a full Electron restart.
- [APP-05](../apps/desktop/ui/app-ui-kit/tests/reauthentication.test.mjs)
  discards late success after cancellation, retry, expiry, logout or
  disconnection. Failed native acknowledgement prevents publication of
  restored authorization.
- [Autofill](../apps/desktop/ui/app-ui-kit/tests/autofill.test.cjs)
  rejects a foreign origin and denies reuse of a consumed or expired
  selection. A risk restriction blocks new requests. A lock or session
  expiry during a read prevents release. These checks run under Node
  without a live browser.

## Argon2id settings

| Use | Memory (KiB) | Passes | Lanes |
|---|---:|---:|---:|
| KDF unit fixture | 64 | 1 | 1 |
| Local vault integration fixtures including SEC-09 and VLT-07 | 8,192 | 1 | 1 |
| Desktop creation defaults and SEC-10 benchmark | 65,536 | 3 | 4 |
| Default reader upper bounds | 262,144 | 6 | 8 |

The [desktop worker](../apps/desktop/services/vault_worker.py) uses the
[creation defaults](../packages/security/crypto/config.py) with a fresh
16-byte salt and 32-byte output. Existing vaults supply their stored costs
subject to [reader checks](../packages/security/vault/service.py). Reduced
test costs keep the suite fast. The separate [SEC-10 measurement](SEC-10_VAULT_REVIEW.md#measurement-and-reproduction)
used the creation profile for timing. Its Windows median was 48.51 ms for
ten derivations after warm-up. That figure excludes storage, session checks
and UI work. The [collector tests](../tests/unit/security/test_sec10_review.py)
use simulated package responses. They cannot establish current advisory status.

## Do the new tests detect regressions?

The following checks ran separately in disposable Linux reference copies.
Expected failures here are excluded from the normal pass counts.

| Control | Observed result |
|---|---|
| VLT-07 tests on the earlier service, lifecycle and Electron bridge | All 18 new Python cases failed. The new Node case failed because the worker remained attached after a storage error. The other seven Node cases passed. With VLT-07 applied, all 18 Python and eight Node cases passed. |
| SEC-09 test doubles | Twenty tests failed when the test harness presented a synthetic success in place of a rejected request. The remaining stale-writer test failed when a test double suppressed the expected conflict exception. |
| SEC-10 collector doubles | All nine tests failed under the corresponding simulated error. One emitted a test marker, seven reported the wrong exit status and one reported a missing dependency as clear. |

The first comparison exercises the original implementation. The other
two used temporary pytest doubles outside the candidate tree. They check
that the assertions detect wrong outcomes at their interfaces.
They do not establish that every individual internal guard was removed
and retested. No control modified a real vault or production installation.

## Rerun from the repository root

Use the project's installed test dependencies, including `pywin32` on
Windows. Record the revision and any local changes before running the tests.
Use `npm.cmd` in Windows PowerShell if needed.

```sh
git status --short --branch
git rev-parse HEAD
python --version
python -m pytest --version
node --version
python -m pytest tests/unit/security tests/integration/security tests/security -q -rs
npm --prefix apps/desktop/ui/app-ui-kit run test:vault
```

Run the two additional Windows suites from the same revision.

```sh
npm --prefix apps/desktop/ui/app-ui-kit run test:app05
node --test apps/desktop/ui/app-ui-kit/tests/autofill.test.cjs
```

For the 48 Python cases added under #135, run this subset for individual test IDs.

```sh
python -m pytest -v tests/integration/security/test_sec09_vault.py tests/unit/security/test_sec10_review.py tests/integration/security/test_vlt07_vault.py
```

To repeat the VLT-07 comparison on the project branch, use a disposable
checkout of `be8b9cb`. Copy only the two test files from `b36a21e` into
it and run the focused commands below. Repeat the same commands in a
clean checkout of `b36a21e`. The Linux comparison used the corresponding
before/after sources on the reference base.

```sh
python -m pytest -q tests/integration/security/test_vlt07_vault.py
node --test apps/desktop/ui/app-ui-kit/tests/vault.test.cjs
```

## Limits and handoff

- [VLT-07](VLT-07_VAULT_STATE.md) keeps a snapshot digest during one
  unlock. There is no independent local revision history after locking or
  restarting. A valid older file or removed records may escape detection
  after reopening. File deletion can destroy the only copy. See the
  [recovery design](key-management-and-recovery.md).
- An already committed write can survive a lost reply. Injected I/O errors
  do not simulate a power cut. Locking cannot recall a previously delivered
  secret. The [desktop trust model](decisions/ADR-0007-vault-security-architecture.md)
  assumes a trusted host and provides no hardware biometric assurance.
- The [SEC-13 review](SEC-13_CRYPTOGRAPHIC_INTEGRATION_REVIEW.md) tracks the final SHA, BE-19
  integration evidence, [SEC-08 review items](SEC-08_CROSS_MODULE_SECURITY_REVIEW.md#findings-and-decisions)
  and independent reviewer decisions. Its additional runs have separate scopes.

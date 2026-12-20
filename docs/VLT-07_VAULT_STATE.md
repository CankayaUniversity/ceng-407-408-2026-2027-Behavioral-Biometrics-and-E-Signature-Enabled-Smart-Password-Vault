# VLT-07 — Local vault state and failed writes

Issue #135 · Desktop v1 JSON vault · SEC-10 handoff `be8b9cb`

## What the desktop enforces

| Event | Result |
|---|---|
| The file changes during key derivation | Unlock fails before the worker publishes an unlocked state. |
| An open client reads a different snapshot, including another client's valid commit | The operation fails, the worker drops the key and the caller must reopen the current file. A stale client cannot silently merge or overwrite that commit. |
| The file changes while credentials are being read | The final read check rejects the old result. Writers still compare the expected file under the storage writer lock. |
| An update fails before replacement | The previous file remains in place in the permission-denied test. The service locks and the temporary file is removed. |
| Replacement succeeds but the directory sync fails | The update reports failure and locks. The new contents may already be visible. Reopen and inspect the current entries before retrying. |
| Authorization changes or an unlock attempt fails | Drop the old unlock checkpoint. A reported unlocked state requires current session authorization. |
| A second worker encounters an already-created vault | Report an existing locked vault. Never overwrite the file during creation. |

Electron retires the worker and sends an invalidation notification on
`STORAGE_FAILURE`. A new request must obtain a fresh worker binding.
The bridge test checks the notification and detachment, without running
the graphical renderer.

## Compatibility and limits

The service keeps a SHA-256 digest of the parsed encrypted JSON in memory
during an unlock. Sorted object keys and compact serialization make
whitespace and key order irrelevant. The baseline advances only on successful
writes by that service and is discarded on lock. The digest is a change
detector. Existing authenticated encryption and metadata checks remain in
place. No on-disk fields, key parameters or migration steps change.

The checks run at operation boundaries. They do not continuously watch files.
A different valid file requires an explicit reopen, even when a legitimate
second writer saved it. Once locked, the service has no independent trusted
history of file revisions. A fresh unlock cannot establish that a valid
snapshot is the newest one. See [ADR-0007](decisions/ADR-0007-vault-security-architecture.md#platform-and-recovery-limits).
There is no automatic recovery, persistent rollback protection or sync
protocol change in this patch.

## Regression checks

Run at repository root with the project's Python and Node dependencies.

```sh
python -m pytest tests/integration/security/test_vlt07_vault.py -q
python -m pytest tests/unit/security tests/integration/security tests/security -q -rs
npm --prefix apps/desktop/ui/app-ui-kit run test:vault
```

The Python tests use temporary encrypted vaults, simulated HTTP sessions and
deterministic I/O failures. The directory-sync test injects a failure after
replacement on every platform. It makes no assertion about power-loss durability.
The Node check uses a test worker and verifies the invalidation callback.

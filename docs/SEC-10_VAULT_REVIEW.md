# SEC-10 — Desktop vault dependency and design review

Review date 2026-12-19 · Issue #135 · Windows baseline `3ff2e7c`

## Evidence and scope

Windows AMD64, Python 3.11.9 and pytest 9.2.0. The post-update run used
the SEC-10 working tree on top of `3ff2e7c` before the SEC-10 commit.

| Windows check | Passed | Failed | Skipped | Duration |
|---|---:|---:|---:|---:|
| Security suites before SEC-10, including the 21 [SEC-09 cases](../tests/integration/security/test_sec09_vault.py) | 395 | 0 | 4 | 20.18 s |
| [SEC-10 collector tests](../tests/unit/security/test_sec10_review.py) alone | 9 | 0 | 0 | 0.12 s |
| Security suites after the upgrade, including SEC-09 and SEC-10 | 404 | 0 | 4 | 19.29 s |

The nine collector cases are included in the 404 passes. The four skips
cover POSIX permissions and symbolic links in `test_vault.py`. The one
warning came from AnyIO's pytest plugin using the deprecated `CallSpec2`
alias. The SEC-09 adapter tests use encrypted temporary files and a
simulated HTTP session. Electron and live backend behavior require separate checks.

The Windows inventory and source search confirmed the primary packages,
configuration and limits. The source review and Linux timing used the
available `14453bc` checkout with the SEC-09 tests. Recheck the integrated
revision before release, including the separate portable format.

## Dependencies and advisories

The Windows installation moved from `cryptography` 49.0.0 to 51.0.1.
After the upgrade, `python -m pip check` reported no broken requirements.
At 2026-12-19 18:51:25 UTC the release-specific PyPI query returned
`none_listed` and an empty advisory ID list for each of these six releases.

| Component | Windows version | Role |
|---|---|---|
| cryptography | 51.0.1 | Vault AESGCM and backend Ed25519 |
| argon2-cffi | 25.1.0 | Argon2id API |
| argon2-cffi-bindings | 26.2.0 | Native Argon2 bindings |
| cffi | 2.0.0 | Native interface |
| httpx | 0.28.1 | Session status transport |
| pywin32 | 312 | Windows file owner and ACL checks |

[GHSA-g6cj-pr64-35w5](https://github.com/pyca/cryptography/security/advisories/GHSA-g6cj-pr64-35w5)
covered 49.0.0. No PKCS#7 decryption call was identified in the inspected
paths. The project metadata, root requirements and vault CI job now require
[50.0.0](https://pypi.org/project/cryptography/50.0.0/) or later. The tested
Windows installation meets that floor. Both observed versions also exceed
the 48.0.1 fix listed in the [earlier wheel advisory](https://github.com/pyca/cryptography/security/advisories/GHSA-537c-gmf6-5ccf).

The query covers these releases at the recorded time. It cannot establish
that every dependency or bundled native library is free of vulnerabilities.
The version floor permits different installations to resolve different releases.

## Format contract

- [Key derivation](../packages/security/crypto/kdf.py) consumes the UTF-8
  password and the stored salt. The creation profile in [ADR-0007](decisions/ADR-0007-vault-security-architecture.md)
  matches the lower-memory option in [RFC 9106 section 4](https://www.rfc-editor.org/rfc/rfc9106.html#section-4).
  The reader limits bound individual requests. They are not creation targets.
- [Encryption](../packages/security/crypto/aead.py) generates a random
  12-byte nonce for each operation. The AESGCM API appends a 16-byte tag.
  [The library contract](https://cryptography.io/en/latest/hazmat/primitives/aead/#cryptography.hazmat.primitives.ciphers.aead.AESGCM)
  requires nonce uniqueness under a key. Random sampling does not prove uniqueness.
- [Envelope AAD](../packages/security/vault/service.py) includes `algorithm`,
  `format_version`, the full `kdf` object and the stored `vault_id`.
  [Record AAD](../packages/security/vault/credential.py) includes `algorithm`,
  `vault_id`, `record_id` and `version` with UUIDs rendered by `str(UUID)`.
  Both use `json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")`.
- Unlock validates the envelope. The service checks all records before a
  list, read or mutation. A wrong password or failed authentication must
  never put protected values in a failure reply.

## Persistence and residual risk

[Local storage](../packages/security/vault/storage.py) requires a trusted parent
directory. On POSIX it checks ownership and excludes group/other permissions.
On Windows it checks the owner and DACL and rejects reparse points. The
writer lock coordinates participating writers. Updates compare the expected
snapshot, flush and sync a private temporary file, then replace the destination.
Directory sync is POSIX-specific. A failure before replacement preserves the
previous file in the tested case. A failure after replacement may leave the
new file visible. Do not infer a durable rollback from an error response.

The stale-writer test covers concurrent changes. The old-file test verifies
that restoring a snapshot cannot authorize a restricted session. Neither
test proves detection of an older valid file after a fresh authorized unlock.
Keep that limit explicit for VLT-07 and SEC-12. Key reference cleanup,
simulator trust and recovery limits are recorded in [ADR-0007](decisions/ADR-0007-vault-security-architecture.md#platform-and-recovery-limits).

## Measurement and reproduction

The collector measured ten serial Argon2id derivations after one untimed
warm-up with a synthetic password and one random 16-byte salt per run.
The creation profile used 65,536 KiB, three passes, four lanes and a 32-byte
output. The Windows reader reported caps of 262,144 KiB, six passes and
eight lanes. The benchmark used the creation profile.

| Platform | Python | Minimum | Median | Maximum |
|---|---|---:|---:|---:|
| Windows AMD64 | 3.11.9 | 45.70 ms | **48.51 ms** | 53.24 ms |
| Linux x86_64 reference | 3.12.16 | 48.55 ms | 66.17 ms | 91.38 ms |

Both runs used argon2-cffi 25.1.0, argon2-cffi-bindings 26.2.0 and
cryptography 51.0.1. Timings exclude disk access and session checks.
They describe the individual test environments. No production latency
budget or team sign-off is assumed.

From the repository root, run these in the interpreter used for the demo.

```sh
python -m pip check
python -m scripts.sec10_review --advisories
python -m pytest tests/unit/security/test_sec10_review.py -v
python -m pytest tests/unit/security tests/integration/security tests/security -q -rs
```

Without the flag the inventory and timing run offline. With the flag, the
script sends the listed public package names and versions to the
[PyPI release API](https://docs.pypi.org/api/json/). It reads no vault,
user password, profile or token. The output contains the runtime, versions,
advisory IDs, configured limits and timing summary.

- Exit 0 means the requested checks completed with no outstanding IDs.
  Offline entries say `not_checked`. Online `none_listed` applies only to that feed and release.
- Exit 1 means review the reported IDs for affected usage and available fixes.
- Exit 2 means the inventory or feed query was incomplete. Recheck missing
  dependencies and unavailable results before claiming coverage.

Link this evidence and record independent reviewer decisions on the PR for
#135. SEC-13 must recheck the actual release dependencies and platforms.

# ADR-0007 — Vault Security Architecture and Trust Boundaries

- **Decision date** 2026-12-19
- **Status** Desktop MVP decisions recorded for #135. Team sign-off remains separate.
- **Scope** Local v1 JSON vault, desktop simulator and session authorization
- **Related work** [ADR-0006](ADR-0006-vault-data-format.md), [SEC-08](../SEC-08_CROSS_MODULE_SECURITY_REVIEW.md), [SEC-10](../SEC-10_VAULT_REVIEW.md)

The dispositions below define the desktop implementation contract. They record
the changes submitted for review without attributing approval to any reviewer.
The date above applies to each accepted or rejected choice.

## Session and key boundary

| Choice | Decision | Required behavior |
|---|---|---|
| Private desktop binding | Accepted | The host binds the worker to the signed-in user, session and bearer. The worker checks the backend for that owner, a trusted state and current validity. Keep the bearer out of renderer payloads. |
| Authorization based on the renderer, the model or a cached success | Rejected | A risk report may restrict a session. A low score, simulated scan or UI flag cannot independently authorize a credential operation. Deny access if current authorization cannot be confirmed. |
| Initial unlock | Accepted | Authenticate the device-bound session and separately supply the master password locally. Creating a vault leaves it locked. The backend receives neither the master password nor unwrapped vault keys. |
| Automatic reopening after recovery | Rejected | A restored session still requires a fresh master-password unlock. Check the authorization generation before releasing a protected result. Drop stale replies after restriction, logout or a changed generation. |
| Local key lifetime | Accepted | Keep the unwrapped data key in the worker only during unlocked use. On lock discard key references and deny further reads. Clear displayed secrets on restriction. Python does not guarantee erasure of all memory copies. |

## Local format and storage

| Choice | Decision | Required behavior |
|---|---|---|
| Existing v1 envelope and record format | Accepted | Use ADR-0006. Generate a per-vault 32-byte data key. Derive a separate 32-byte wrapping key locally. Use AES-256-GCM with a fresh random 12-byte nonce per encryption. Keep credential content encrypted on disk. |
| Desktop Argon2id profile | Accepted for the demo | Use a fresh 16-byte salt, 65,536 KiB, three passes and four lanes. The default v1 reader caps memory at 262,144 KiB, passes at six and lanes at eight, subject to the additional type and range checks in the implementation. Reject out-of-policy parameters before derivation. Do not reinterpret a stored profile as the default. |
| Authenticated metadata encoding | Accepted | Follow the exact [v1 field lists and serialization](../SEC-10_VAULT_REVIEW.md#format-contract). Incompatible changes require versioning and compatibility tests. |
| Local file and updates | Accepted | The host selects a per-user file in the application data vault directory. Require a user-controlled parent directory and private regular files. Cooperating writers lock, compare the expected snapshot and replace from a synced temporary file in that directory. Never silently recreate a damaged file. |
| Partial disclosure or repair after a failed integrity check | Rejected | Return a sanitized error, discard unlocked state on integrity failure and withhold the entire requested result. An authentication error during record access must block the operation even if the envelope opened successfully. |

## Platform and recovery limits

| Choice | Decision | Consequence |
|---|---|---|
| Trusted desktop account, host processes and local browser bridge | Accepted as an MVP assumption | Treat malicious local processes and a compromised host as outside the assurance boundary. The simulator provides no hardware or physical biometric assurance. |
| Guaranteed memory wiping, power-loss durability on every OS or protection from valid-file rollback and deletion | Rejected | File authentication and stale-writer checks provide no independent record of the newest valid local file. A sync revision check has a separate scope. |
| Automatic backups or reset-based decryption | Rejected for v1 | No new backup, escrow or recovery mechanism. Restoring session access, resetting an account or registering another device cannot replace the original master password and needed vault data. [SEC-12](../key-management-and-recovery.md) covers recovery design only. |

## Review record

SEC08-02 now has an explicit access and key boundary. SEC08-04 retains a
documented platform risk with narrower claims. Record independent review of
the session, vault and platform decisions on the PR for #135. Production,
mobile and sync assurance require separate evidence. This ADR does not
approve those deployments or change SEC08-01 or SEC08-03.

See the [threat model](../threat-model.md) and the [vault format](../vault-format.md).
The decisions above settle the earlier desktop v1 implementation questions
where historical design notes still describe them as open.

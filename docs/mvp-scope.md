# MVP scope

Heisenberg Vault v0.1 demonstrates a local desktop password vault on macOS.
The acceptance question is whether a returning user can recover the same
encrypted record, lose access on a risk signal and regain access only after
both a fresh device check and a separate vault unlock.

## What runs in the demonstration

| Step | Implemented behavior | Simulated input |
| --- | --- | --- |
| Enrollment | FastAPI creates an account and accepts a single-use pairing code and public key. | A synthetic user selects a named finger slot. No fingerprint image or template exists. |
| Sign-in | The desktop signer signs a new challenge. The backend verifies the registered key and context before issuing a session credential. | A button supplies the scan result. The optional three-finger sequence checks slot order in software. |
| Vault | A master password unlocks an encrypted local file. Restart preserves the file and, on macOS, the OS-protected simulator identity. Login and unlock must be repeated. | Demo entries and passwords are disposable. Encryption and disk I/O run normally. |
| Risk | Timing features and policy run through the behavior service. A restriction blocks protected operations. | The scripted demonstration uses generated timing windows and a demonstration threshold. |
| Recovery | The backend checks a new signed response for the restricted session. The original session deadline remains. The vault stays locked. | The fingerprint confirmation uses the simulator again. |

[Desktop rehearsal](demo-script.md) covers this path. Browser autofill has
[separate extension tests](../apps/browser-extension/README.md). Mobile pairing,
portable vaults and encrypted sync have separate [mobile](../apps/mobile/README.md)
and [sync](vault-sync.md) work. A desktop pass gives no release verdict on them.

The optional [background monitor](system-input-monitoring.md) can supply
system-wide timing after opt-in. The scripted risk fixture does not require
that permission. See the [offline evaluation](ai-evaluation-report.md) for the
separate development measurements.

## Outside this release

- Physical readers, on-device matching, liveness, spoof resistance, certified key
  isolation, FIDO2 certification and legally qualified electronic signatures.
- Production biometric accuracy or behavioral false-accept and false-reject rates.
- Protection from a compromised host, guaranteed memory erasure, rollback of
  valid old files, deleted-vault recovery and public network deployment.
- A hardware box PIN. Its purpose and recovery policy remain [open](hardware-roadmap.md).

See the [architecture](architecture.md), [trust limits](device-protocol-limitations.md)
and [release checklist](release-checklist.md) for the evidence required before release.

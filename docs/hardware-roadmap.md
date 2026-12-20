# Hardware integration roadmap · DEV-18

Physical integration is post-MVP. Keep the [simulator](device-protocol-limitations.md)
as a deterministic test fixture and label the selected adapter in the UI.

## Open decision · Does the box require a PIN?

No box PIN is implemented or approved. The team must decide whether a PIN
authorizes enrollment, normal signing, recovery, or none of them. Compare
sensor-only operation with a local PIN plus sensor. A PIN entered on the host
would inherit host compromise risk. A keypad on the box adds cost and requires
accessible input, retry limits, persistent lockout and a lost-PIN recovery path.

Before choosing, document who can reset the PIN, what happens to existing
keys, whether failed attempts survive power loss and how a lost box is revoked.
Reject any recovery design that silently bypasses device verification or
replaces the vault master password. Record the decision and reviewers in an ADR.

## Integration sequence

| Stage | Design work | Evidence before moving on |
| --- | --- | --- |
| 1. Adapter | Define discover, pair, enroll, sign challenge, cancel and disconnect operations. Carry opaque request IDs and typed outcomes. Preserve the [v1 signed bytes](../contracts/device_protocol.md). | Run the same valid and negative fixtures through simulator and adapter. Confirm byte-level interoperability. |
| 2. Transport | Evaluate USB HID versus serial framing. Specify version, bounded length, correlation ID, authenticated channel, deadlines and cancellation. Drop truncated, duplicate and late frames. | Exercise unplug during enrollment, scan and reply, partial frames, reconnect and power loss. Require fresh authorization after loss. |
| 3. Key lifecycle | Generate a non-exportable key on the device. Review secure boot, firmware updates, device provenance and public-key confirmation during pairing. Plan rotation, loss, revocation and factory reset. | Verify old keys stop working after replacement. Inspect backup, debug and reset behavior. |
| 4. Sensor path | Keep templates and matching inside the trusted device boundary. Couple each signed result to a fresh local match and the current challenge. | Evaluate presentation attacks, liveness, false accepts and rejects, accessibility and consent on real hardware. |
| 5. Release review | Revisit threat model, privacy, PIN choice, transport and firmware recovery with independent reviewers. | Repeat [protocol tests](results/device-protocol-attacks.md), restart and vault-lock checks on target devices. Record hardware models, firmware, failures and residual risks. |

No adapter should return raw fingerprint material or private keys to the desktop.
Hardware assurance and standards certification require their own review and evidence.

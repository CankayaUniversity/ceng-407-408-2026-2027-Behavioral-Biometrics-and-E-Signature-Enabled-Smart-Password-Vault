# Device protocol limitations · DEV-16

A successful verification establishes that the registered key signed the
reported result for the server's challenge. The program supplying the scan
result runs on the same computer as the signer. It can report success without
a human touching a sensor.

| Boundary | Current assumption | Residual risk |
| --- | --- | --- |
| Pairing | A single-use code authorizes registration of the device public key for a user. | Possession of the code does not establish physical device provenance or a person's legal identity. |
| Device identity | macOS and Windows use [Electron safe storage](../apps/desktop/ui/app-ui-kit/electron/device-identity.cjs) for the simulator record. Linux uses process memory in this desktop flow. | The host can access the key during use. An unlocked or compromised OS account is outside the trust boundary. Losing the record may require recovery. |
| Scan | The simulator checks enrolled slots, a synthetic outcome and optionally an ordered sequence. | There is no physical match, template security, presentation-attack detection or liveness measurement. |
| Freshness | The server checks the stored challenge, purpose, device, request, nonce and expiry. Successful use consumes the challenge atomically. | The scheme depends on authoritative storage and time. Restoring older database or profile snapshots is outside the replay tests. |
| Recovery | A restricted bearer and a new signed proof are both required. A status poll alone cannot restore the restricted desktop binding. | A lost reply may follow a committed change. The client denies access and never automatically resends the proof. |
| Disconnect | On observed loss the desktop drops its local authority and blocks reads. Reconnecting requires new sign-in. | Worker death cannot guarantee remote revocation. A server session may survive until expiry or explicit revocation. Previously delivered data cannot be recalled. |
| Transport | The demonstration uses a local backend and private worker pipes. | Local isolation assumes a trusted host. Remote deployment requires authenticated TLS and separate review of endpoint identity and pairing. |

A failed signed login and a failed recovery have different consumption rules.
The login verifier rejects a negative result before consuming the challenge.
The desktop discards its pending attempt. A signed negative recovery consumes
the attempt without restoring trust. Invalid signatures never grant access.

This custom Ed25519 exchange has no FIDO2, WebAuthn, hardware attestation or
qualified e-signature certification. Read the [measured results](results/device-protocol-attacks.md),
[SEC08-04 review](SEC-08_CROSS_MODULE_SECURITY_REVIEW.md), [hardware decisions](hardware-roadmap.md)
and [release tasks](release-checklist.md) before extending the claims.

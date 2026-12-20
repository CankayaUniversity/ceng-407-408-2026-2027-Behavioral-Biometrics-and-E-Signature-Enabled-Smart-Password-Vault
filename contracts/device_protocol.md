# Device Protocol Specification

## DEV-04 — Secure Challenge-Response Protocol

**Status:** Implemented v1 · [release evidence](../docs/results/device-protocol-attacks.md)
**Version:** 1  
**Owner:** Member 4 — Device Protocol

## 1. Overview

This document defines the challenge-response protocol between the fingerprint device simulator and the backend authentication service.

The protocol uses Ed25519 digital signatures to authenticate device responses and binds each response to a specific authentication request.

The fingerprint device is simulated. No real biometric templates are collected or transmitted.

## 2. Protocol Participants

**Backend Authentication Service**
- Generates authentication challenges.
- Maintains challenge state.
- Stores registered device public keys.
- Verifies device signatures and request bindings.
- Enforces expiration and replay prevention.

**Fingerprint Device Simulator**
- Receives authentication challenges.
- Simulates fingerprint verification.
- Constructs signed authentication responses.
- Uses its Ed25519 private key to sign response messages.

## 3. Challenge Message

The backend generates a challenge with the following structure:

```json
{
  "version": 1,
  "challenge_id": "550e8400-e29b-41d4-a716-446655440000",
  "request_id": "login-request-123",
  "user_id": "user_01",
  "device_id": "device_01",
  "purpose": "login",
  "nonce": "base64url-encoded-32-random-bytes",
  "expires_at": "2026-11-14T19:00:30Z"
}
```

### Challenge Fields

| Field | Description |
|---|---|
| version | Protocol version |
| challenge_id | Unique identifier for the challenge |
| request_id | Identifier of the original authentication request |
| user_id | User being authenticated |
| device_id | Expected authentication device |
| purpose | Authentication operation, such as `login` or `reauthentication` |
| nonce | Cryptographically secure random value |
| expires_at | Challenge expiration timestamp in UTC |

### Challenge Rules

- Each challenge must have a unique identifier.
- The nonce must contain at least 128 bits of cryptographically secure randomness. The implementation uses 256 bits.
- A challenge is valid for up to 60 seconds.
- A challenge is associated with one user, device, request, and purpose.
- The backend must maintain authoritative challenge state.
- Challenge expiration must be enforced using the backend clock.
- Each challenge is single-use.

## 4. Authentication Response

After simulated fingerprint verification, the device constructs a response:

```json
{
  "version": 1,
  "challenge_id": "550e8400-e29b-41d4-a716-446655440000",
  "device_id": "device_01",
  "payload": {
    "request_id": "login-request-123",
    "user_id": "user_01",
    "purpose": "login",
    "nonce": "base64url-encoded-32-random-bytes",
    "verified": true
  },
  "signature": "base64url-encoded-ed25519-signature"
}
```

The signature covers the complete response except the signature field itself, using a deterministic serialization format.

The signed data includes:

- Protocol version
- Challenge ID
- Device ID
- Request ID
- User ID
- Authentication purpose
- Challenge nonce
- Fingerprint verification result

The response must match the original challenge stored by the backend.

## 5. Message Signing

The device signs the canonical representation of the response payload using its Ed25519 private key.

The backend verifies the signature using the public key previously registered for the corresponding device.

**Serialization requirement:** Both components must use exactly the same canonical byte representation before signing or verification.

For the prototype, the representation is UTF-8 JSON with:

- Sorted object keys
- No unnecessary whitespace
- Fixed field names and value types
- No floating-point values in signed fields

The signature is encoded using unpadded Base64url.

Implementations must not sign one representation and verify another.

### Signed Message Format

The Ed25519 signature is calculated over the following byte sequence:

`b"DEVICE_AUTH_V1\x00" + canonical_json_bytes`

The canonical JSON object contains:

- `version`
- `challenge_id`
- `device_id`
- `payload`

The `signature` field is excluded.

For the prototype, JSON serialization uses UTF-8 encoding, sorted keys, compact separators (`","` and `":"`), and Python's default JSON ASCII escaping behavior.

The signature is encoded using unpadded Base64url.

The `DEVICE_AUTH_V1` prefix provides domain separation to distinguish device authentication signatures from signatures used for other purposes.

Both the device and backend must use the exact same serialization rules. The production contract should specify language-independent canonicalization before cross-language integration.

## 6. Backend Verification Workflow

The backend must perform the following checks:

1. Validate the response structure and protocol version.
2. Locate the stored challenge using `challenge_id`.
3. Confirm the challenge exists and is pending.
4. Verify that the challenge has not expired.
5. Verify that the response matches the stored user, device, request, purpose, and nonce.
6. Retrieve the trusted registered public key for the expected device.
7. Verify the Ed25519 signature over the canonical response data.
8. Atomically consume the challenge so it cannot be reused.
9. Accept authentication only if the signed verification result is `true` and all other authentication policies are satisfied.

If any validation fails, authentication must be rejected.

The desktop discards each submitted login attempt. The server rejects a signed negative login before consumption. A signed negative reauthentication consumes its challenge. A rejected signature cannot authorize the session.

## 7. Replay Prevention

Replay attacks are prevented through a combination of:

- Unique challenge identifiers.
- Cryptographically random nonces.
- Short expiration periods.
- Backend-controlled challenge state.
- Single-use challenge consumption.
- Atomic state transitions.
- Binding signed responses to the original authentication request.

A previously accepted response must not be accepted again.

Challenge consumption must be concurrency-safe to prevent two simultaneous requests from successfully using the same challenge.

## 8. Error Handling

Backend error categories include the following.

| Error | Meaning |
|---|---|
| INVALID_CHALLENGE | Challenge does not exist or is malformed |
| EXPIRED_CHALLENGE | Challenge validity period has ended |
| REPLAY_DETECTED | Challenge has already been consumed |
| INVALID_SIGNATURE | Signature verification failed |
| DEVICE_MISMATCH | Response does not match the registered device |
| REQUEST_MISMATCH | Response fields do not match the original request |
| VERIFICATION_FAILED | Simulated fingerprint verification was unsuccessful |

Error messages must not disclose private keys, biometric material, or other sensitive authentication details.

See the [verification route](../services/backend/app/api/verification.py) and [observed error codes](../docs/results/device-protocol-attacks.md).

## 9. Security Assumptions and Limitations

- The device private key is assumed to remain secret.
- The backend must already possess an authenticated association between user, device, and public key.
- A valid Ed25519 signature proves possession of the corresponding private key, not a real biometric match.
- The current software simulator does not provide hardware-backed key protection.
- Public key registration and device pairing are separate protocol requirements.
- Secure transport is required when communication extends beyond trusted local development.
- Authentication success must not directly unlock encrypted vault contents without the agreed vault key policy.
- Replay prevention is enforced by the backend, not solely by the signature algorithm.

## 10. Integration Responsibilities

| Responsibility | Owner |
|---|---|
| Device response model and signing | Member 4 |
| Challenge generation and storage | Member 2 |
| Signature verification integration | Members 2 and 4 |
| Private key security review | Members 3 and 4 |
| Device registration and pairing | Members 2 and 4 |
| Authentication and vault access policy | All members |

## 11. Open Decisions for Review

Review device replacement, lost-key recovery and any future hardware box PIN
in the [hardware roadmap](../docs/hardware-roadmap.md). The current desktop
trust assumptions are in [DEV-16](../docs/device-protocol-limitations.md).

## 12. Implementation references

The desktop uses `POST /v1/auth/challenges` and `POST /v1/auth/verify` for both
purposes. See the [architecture](../docs/architecture.md) and [Master Plan](../docs/master-plan.md)
for the session, simulator and release checks.

## Reauthentication Challenge Support (DEV-10)

### Reauthentication Context

Reauthentication attempts are associated with an existing session,
user, device, challenge ID, and request ID.

The ReauthenticationAttempt model validates:

- Protocol version and authentication purpose.
- Session, user, and device identity.
- Active challenge and request identifiers.
- Challenge expiration.

### Attempt Lifecycle

ReauthenticationContext manages the local attempt lifecycle.

- Only one attempt can be active within a context.
- A new attempt invalidates the previous attempt.
- Duplicate challenge and request identifiers are rejected.
- Expired attempts cannot be consumed.
- An active attempt can be consumed only once.
- Timeout and cancellation can invalidate an active attempt.
- Retry requires a fresh challenge and request identifier.

### Device Signing

Reauthentication responses use the original enrolled device
and its existing Ed25519 signing key.

Login and reauthentication signing methods are separated.
The authentication purpose is included in the signed payload.

Both successful and unsuccessful simulated fingerprint
verification results can be signed.

### Protocol Compatibility

The existing version 1 challenge and response formats
remain unchanged.

Session identity is maintained in the local context.
The backend must associate the signed challenge and request
identifiers with the correct session.

### Security Boundaries

- Local attempt validation does not authorize a session.
- Device signatures do not independently unlock the vault.
- The desktop persists the simulator identity using OS-protected storage on macOS and Windows. Linux uses process memory in this flow.
- Local attempt consumption does not replace server-side
  replay protection.
- Context data must originate from the trusted session authority.

### Integrated verification

[Desktop recovery](../docs/APP-05_REAUTHENTICATION.md) binds a restricted
session to a new challenge. Retry replaces the active attempt. The server
checks the bearer, device proof and deadline. The desktop confirms current
status before allowing a separate vault unlock. [DEV-17](../docs/results/device-protocol-attacks.md)
records negative cases and valid controls for this integration.

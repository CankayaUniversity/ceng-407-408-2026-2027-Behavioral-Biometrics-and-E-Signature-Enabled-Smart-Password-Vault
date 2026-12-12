# VLT-08 · Portable snapshot v1

Use a separate random 32-byte transfer key per account. Provision it through
a trusted independent channel. Never upload the key or reuse the desktop DEK.
Pairing alone cannot open a snapshot. The desktop's Argon2id file stays local.

Bytes are ASCII AV01, 12 fresh random nonce bytes, AES-256-GCM ciphertext and
16 tag bytes. AAD is ASCII AV01:<lowercase account UUID>:<positive decimal revision>.
The complete body is at most 1 MiB. The payload is a UTF-8 JSON array of
records with unique canonical record_id UUIDs and string title, username,
password, url and notes. Titles must be nonblank. Native codecs operate on
bytes. Callers must validate records before use and recheck session authorization.

Python export_snapshot expects the authorized, unlocked lifecycle facade.
Use open_snapshot for review before applying any edits. Never replace the
desktop vault file with this transfer format. The browser uses portable.mjs.
iOS offers opt-in Keychain storage bound to current biometrics. Android passes
a Keystore cipher to BiometricPrompt for each wrapping or unwrapping operation.
Keep only the wrapped key and IV on Android. Require fresh enrollment after
invalidation. No background unlock or automatic key distribution is provided.

Run python -m pytest tests/unit/test_portable.py with a JDK and Node 22+.
The test covers Python → Java → WebCrypto → Python with synthetic data.
Native UI, on-device biometrics and iOS interoperability need device validation.

# ACC-02 · Link a phone to an existing account

Use test accounts on a private network. Keep the desktop backend on loopback.
Provide a trusted HTTPS reverse proxy to that same backend for the phone.
Limit proxy access to the test devices and the /phone/ assets, login challenge,
verification, inventory and session logout routes. Never expose a development
backend publicly. No database migration or external identity service is needed.

1. Sign in on the desktop. Open the backend's /phone/ URL on a private phone
   with WebCrypto Ed25519, IndexedDB and HTTPS support.
2. Transfer only the displayed public key to the desktop clipboard. In the
   desktop app press Cmd+Shift+D or Ctrl+Shift+D. Choose Read public key.
   Compare every character of the device ID on both screens before approving.
   Decline unknown keys. Approval registers a new sign-in factor.
3. Enter the desktop account UUID on the phone and choose Sign in. The page
   signs a fresh login challenge, checks its device in the account inventory
   and closes the test session. Refresh and repeat to check persistence.
4. Open the shortcut again, review the list and confirm revocation for that
   phone. Its pending and active login sessions are revoked. Retry sign-in
   and expect rejection. The desktop stays signed in.

The account owner directly approves the phone public key. Initial registration
still uses its original one-use code. A phone ID is the first 16 bytes of the
SHA-256 digest of the raw key, formatted as a UUID. Reusing the same key
cannot overwrite a registration. PENDING is the existing protocol's eligible
device status. A login still needs a valid signature. The desktop bearer stays
inside the Python authority. The new routes under /v1/sessions/{session_id}/devices
require a TRUSTED owner bearer for GET inventory, POST approval and
POST /{device_id}/revoke. Only the original enrollment can approve or revoke devices. No vault key, password or ciphertext is transferred.

This is a browser-based test client, separate from the native MOB-01 probes.
The browser profile holds a non-exportable signing key in IndexedDB and the
account ID in local storage. Site scripts and anyone controlling the unlocked
profile can use this key. There is no hardware-backed user presence check.
Revoke before clearing site data or changing origin. Use a new key after revocation.
Server revocation does not erase local data. Native protected storage, vault
unlock, sync, recovery and approving desktop login requests are separate work.

Run from the repository root with the backend test dependencies and Node 22+:

```sh
python -m pytest tests/integration/test_linked_devices.py
node --test apps/desktop/ui/app-ui-kit/tests/linked-devices.test.mjs
```

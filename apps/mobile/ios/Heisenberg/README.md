# Heisenberg for iPhone · MOB-02

This XcodeGen project sits alongside the original diagnostics probe and reuses
its AV01 cipher. Use synthetic records and a dedicated private HTTPS endpoint.
The app requires iOS 16+, a passcode, enrolled biometrics and an online backend.

## Build and sign

1. Install Xcode and XcodeGen. From apps/mobile/ios/Heisenberg run
   `xcodegen generate && open Heisenberg.xcodeproj`.
2. Set VAULT_ID to a unique reverse-DNS identifier in the project settings.
   Select the same signing team for both targets. Verify Keychain Sharing
   for both targets with the same expanded prefix and group, and AutoFill
   Credential Provider for HeisenbergPasswords. Use matching provisioning profiles.
3. Run Heisenberg on the phone. Enable HeisenbergPasswords under system AutoFill settings.
   Test signed hardware before merging. Do not use production credentials.

Without a paid team the extension cannot be signed (see docs/mobile-status.md).
Generate `project.local.yml` from `project.yml` without the HeisenbergPasswords
target and its dependency, set your own VAULT_ID and DEVELOPMENT_TEAM, and use
the copy buttons in the list instead of AutoFill.

## Pair and synchronize

Follow docs/mobile-pairing.md and docs/vault-sync.md to initialize the backend
and publish a nonempty test snapshot via Cmd/Ctrl+Shift+Y. The private HTTPS
proxy must allow POST /v1/auth/challenges and /v1/auth/verify, GET on
/v1/sessions/{id}, POST on its /revoke route and GET/PUT on its /vault route.
Keep X-Vault-Version and Authorization intact. Redirects are refused.

Leave the iPhone pairing view open. Transfer the public key to the desktop
clipboard. Press Cmd/Ctrl+Shift+D, compare every device ID character and approve.
Enter the HTTPS origin, account UUID and private Base64 transfer key from
desktop on the phone. Approve biometrics. Pairing is saved only after a verified
download. Restarting before completion generates a new device ID. Revoke the
abandoned registration on desktop. Revoke before removing local pairing too.

Unlock to fetch current records. Search, add, edit and delete operate on the
encrypted shared snapshot. A conflict closes the vault without retrying. Reopen
and reapply the edit. After the first publication the desktop keeps the snapshot
current on its own, so its new, changed and deleted records appear at the next
unlock. In the other direction only confirmed title changes are imported; records
added or deleted on the phone do not reach the desktop vault. See
[vault sync](../../../../docs/vault-sync.md). Never treat this prototype as your
sole password store.

## Device checks

- Copy fallback: with the vault unlocked, tap the key button on a row and confirm
  Face ID. The message says the password clears in 30 seconds. Paste it in Safari.
  Cancel Face ID and nothing is copied. After 30 seconds the paste is empty.
  Swipe a row left for the username. Lock the vault: the buttons disappear.

- Verify cancellation, wrong key, revoked phone and offline behavior. Confirm
  backgrounding clears the app view. Session checks run every ten seconds
  during use with a two-minute nominal lifetime. Manual Lock cancels fill access.
- Add a synthetic entry for an exact HTTPS host. Tap Allow one AutoFill.
  Switch to Safari within 60 seconds, choose the provider, authenticate and
  select a matching account. Repeat with an app associated to the same domain.
  The explicit one-use permission survives switching apps. No passwords are
  indexed. A new signed session is required, and selection rechecks the record.
- Verify no fill after cancellation, expiry, manual lock, revocation, record
  changes or on a sibling host. Test parallel saves and recovery from a conflict.
- Run `python -m apps.mobile.ios.Heisenberg.Tests.interop` at repository root on
  macOS with Swift and project Python dependencies. This checks encoding and
  matching, not signing, UI, entitlements or biometric prompts.

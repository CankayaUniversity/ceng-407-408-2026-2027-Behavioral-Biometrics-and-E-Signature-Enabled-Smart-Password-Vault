# Heisenberg mobile verification · #136 · 2026-12-20

**Simulator checks passed.** The iPhone 17 Pro ran the app on iOS 26.2. A Python fixture performed primary approval and snapshot review. Physical-device and live Electron checks remain separate.

Base dff626621836850e571dbda6d57fd2212b17090b includes mobile foundation #121, AV01 #122, sync #123, iOS app #127 and rename #128. Host was macOS 27.3 arm64 with Swift 6.4.4, Python 3.12.16, Node 24.4.1 and JDK 17.0.17.

## Evidence recorded on 2026-12-20

| Feature | Environment | Status | Evidence | Notes |
|---|---|---|---|---|
| iOS build | Xcode 27.3 (27C47) | Verified | [Build excerpts](results/mobile/simulator-build.txt) | Debug, Simulator SDK 27.3, app and embedded provider. |
| Install and launch | iPhone 17 Pro | Verified | [Launch](results/mobile/ios-launch.png) | Interactive pairing form. No crash observed during the exercise. |
| Pairing | Simulator + real backend | Verified | [Empty input](results/mobile/ios-pairing-validation.png), [API trace](results/mobile/simulator-api.txt) | Empty form rejected. Primary approved the displayed key and matched the full device ID. |
| Signed login | Simulated Face ID + HTTPS | Verified | [API trace](results/mobile/simulator-api.txt) | Challenge 201, signature verification 200, Vault GET 200. Repeated after manual lock. |
| Encrypted listing | Simulator | Verified | [Revision 1](results/mobile/ios-vault-list.png) | Library and Mail with synthetic usernames. No password values visible. |
| Title synchronization | Simulator → FastAPI → Python | Verified | [Revision 2](results/mobile/ios-title-sync.png), [API trace](results/mobile/simulator-api.txt) | Saved Campus Library, independently authenticated the snapshot and reopened it after unlocking. |
| Revocation | Simulator | Verified | [Locked view](results/mobile/ios-revoked.png), [API trace](results/mobile/simulator-api.txt) | Primary revoked the device. Rows disappeared and a fresh challenge returned 403. |
| AV01 interoperability | macOS command line | Verified | [Regression log](results/mobile/regression.txt), [Interop](../apps/mobile/ios/Heisenberg/Tests/interop.py), [portable tests](../tests/unit/test_portable.py) | Python → Swift → Python and Python → Java → WebCrypto → Python passed. |
| Wrong transfer key | Python and Swift | Verified | [Regression log](results/mobile/regression.txt), [File tests](../tests/unit/test_portable_rejection.py), [Swift smoke](../apps/mobile/ios/Heisenberg/Tests/Smoke.swift) | InvalidTag and CryptoKit authenticationFailure. |
| Corrupted record | Python and Swift | Verified | Same tests | Ciphertext bit flipped before tag. Entire snapshot rejected. |
| Touch ID / Face ID and key protection | Physical iPhone | Untested | None | Real enrollment, invalidation and hardware behavior need a device. |
| AutoFill and provisioning | Physical iPhone | Blocked | Xcode signing error, see below | A free Apple ID team cannot sign the AutoFill extension. The app itself runs on the phone. See the AutoFill limit below. |
| Android Vault UI | Android | Scaffold only | [Sources](../apps/mobile/android/src/main/java/edu/cankaya/vault) | Diagnostics, Portable and ProtectedKey exist. No full Vault app found. Only the Java codec ran. |

## Simulator run

The [earlier toolchain log](results/mobile/toolchain.txt) predates Xcode installation. Active developer directory was now /Applications/Xcode.app/Contents/Developer. XcodeGen was missing from PATH. The official [2.49.1 archive](https://github.com/yonaskolb/XcodeGen/releases/download/2.49.1/xcodegen.zip) was extracted under /tmp after verifying its release SHA-256. No global installation was made.

The first build compiled, but installation failed because HeisenbergPasswords.appex lacked a nonempty CFBundleDisplayName. Added Heisenberg Passwords to the [generator spec](../apps/mobile/ios/Heisenberg/project.yml), regenerated and rebuilt. Signing, shared Keychain and AutoFill capabilities stayed intact. Initial compiler diagnostics include the provider switch warning for .app. Its existing unknown-case fallback returns nil. AppIntents metadata extraction was skipped. No XCTest target is declared.

Commands from repository root with the temporary paths used in this run

```sh
d=/tmp/heis136.31Zo5i
id=E71D09AE-0EBD-40E9-A65B-6A98A681C40A
$d/xcodegen/bin/xcodegen generate --spec apps/mobile/ios/Heisenberg/project.yml
xcodebuild -list -project apps/mobile/ios/Heisenberg/Heisenberg.xcodeproj
xcodebuild -project apps/mobile/ios/Heisenberg/Heisenberg.xcodeproj -scheme Heisenberg -configuration Debug -destination 'platform=iOS Simulator,id=E71D09AE-0EBD-40E9-A65B-6A98A681C40A' -derivedDataPath /tmp/heis136.31Zo5i/DD build
xcrun simctl install $id "$d/DD/Build/Products/Debug-iphonesimulator/Heisenberg.app"
xcrun simctl launch $id edu.cankaya.heisenberg
xcrun simctl io $id screenshot $d/initial.png
```

The requested device was already booted. Device Hub provided UI input and simulated Face ID. Screenshots came directly from simctl. The launch and validation images show a disposable public key and device ID. The backend used the existing sync and owner fixtures, temporary SQLite and Uvicorn on https://127.0.0.1:18436. A one-day self-signed localhost certificate with CA disabled was trusted only in this Simulator. The app used its normal TLS checks.

To repeat, follow the [pairing guide](../apps/mobile/ios/Heisenberg/README.md) with a disposable primary account. Approve the displayed public key via the primary session devices route, check the device ID and publish a two-record AV01 snapshot at revision 1. Enter the origin, account and transfer key in the app and authorize simulated Face ID. Edit Library to Campus Library and save. Read revision 2 through the primary session and compare records by ID. In this run all non-title fields were unchanged. Lock, unlock, check revision 2 and revoke the linked device through the primary session. Retry unlock. The [trace](results/mobile/simulator-api.txt) records selected route suffixes and statuses from this manual run. The post-revocation 401 was a logout attempt. The 403 was the new login challenge.

The disposable server stopped, its TLS private key was deleted, the local synthetic pairing was removed and simulated Face ID was restored to unenrolled. The certificate expires after one day. No Keychain reset was performed.

## Regression commands

Run from the repository root with backend dependencies, cryptography, argon2-cffi, pytest and httpx installed.

```sh
source /tmp/be134-minimal/bin/activate
python -m pytest -q -ra apps/mobile/ios/Heisenberg/Tests/client_integration.py tests/unit/test_portable.py tests/unit/test_portable_rejection.py tests/integration/test_device_pairing.py tests/integration/test_linked_devices.py tests/integration/test_vault_sync.py tests/unit/security/test_vault.py tests/unit/security/test_vault_lifecycle.py tests/unit/security/test_credential_security.py
python -m apps.mobile.ios.Heisenberg.Tests.interop
node --test apps/desktop/ui/app-ui-kit/tests/vault-sync.test.mjs
```

[Current output](results/mobile/regression.txt) shows 104 pytest passes in 20.97 seconds with one Starlette TestClient deprecation warning, one Swift round trip and one Node pass. Zero failures, skips or blocked cases. The [prior run](results/mobile/tests.txt) is retained. The interactive Simulator exercise is separate from these counts.

## What the tests establish

The [app](../apps/mobile/ios/Heisenberg/App/Heisenberg.swift) displays titles and usernames and supports editing full records. Pairing uses manual desktop approval of a phone public key and device ID, then a separate account UUID, HTTPS origin and transfer key. The app saves a profile after download. [Secrets.swift](../apps/mobile/ios/Heisenberg/Shared/Secrets.swift) specifies a passcode-bound Keychain item tied to current biometrics. These are source observations.

The standalone macOS integration test generated a temporary signing key in Python, passed the profile via stdin and used the unmodified [Swift client](../apps/mobile/ios/Heisenberg/Shared/Client.swift) against Uvicorn over loopback HTTP with temporary SQLite. It exercised the login challenge, signature verification, trusted bearer, encrypted read, conditional write, logout and fresh login. It did not exercise the app's HTTPS setup or real network. Backend tests also cover account isolation, duplicate links and revocation. Invalid, expired and replayed pairing codes return 401 on the primary enrollment API. The phone linking route uses desktop approval instead of that code.

[AV01](portable-vault.md) uses a separate 32-byte transfer key, a 12-byte nonce and AES-256-GCM with a 16-byte tag. Account UUID and revision are authenticated. UTF-8 JSON carries record IDs, titles, usernames, passwords, URLs and notes. The desktop master key stays local. Wrong owner and revision fail. The two-record file tests check that no partial rows escape, errors have no message arguments, both encrypted files remain byte-identical and the valid original still opens. The codec operates on bytes. These tests do not exercise a disk replacement transaction.

An encrypted empty array decoded successfully. A missing snapshot is HTTP 204, mapped to Problem.missing by the client. The [Node test](../apps/desktop/ui/app-ui-kit/tests/vault-sync.test.mjs) uses mocked transport and desktop storage with the web phone implementation. Desktop sync is manual and reviews title changes for existing IDs. No automatic import of other fields or live Electron-to-iPhone exchange was demonstrated.

## Remaining checks

A provisioned iPhone is required for actual sensor behavior, enrollment invalidation, hardware-backed key protection, signing, AutoFill entitlements and real network conditions. The empty collection was checked at codec level. Live Electron approval and import were outside this Simulator run. Android was unchanged.

## AutoFill limit on a free Apple ID

On 21 December 2026 the full project (app plus `HeisenbergPasswords`) was built for a physical iPhone 17 Pro Max with a free personal team. Xcode refused to sign the extension:

- `Failed to add AutoFill Credential Provider to bundle ID "com.dogukan.heisenberg.passwords"`
- `Provisioning profile ... doesn't include the com.apple.developer.authentication-services.autofill-credential-provider entitlement`

The granted profile held only `keychain-access-groups`. The code was not the cause. The extension needs a paid Apple Developer team, so system-wide AutoFill on the phone is untested on hardware.

The app signed with the same team and without the extension (`project.local.yml`) installs and runs. Until a paid team is available, the list has a copy fallback. The key button copies the password after a fresh Face ID check, and a left swipe copies the username. The pasteboard item is local to the iPhone (no Universal Clipboard) and expires after 30 seconds for a password and 120 seconds for a username. Leaving the app does not clear it, so the value can be pasted into Safari. This is not AutoFill: the user pastes it, and any app that reads the pasteboard in that time can see it.

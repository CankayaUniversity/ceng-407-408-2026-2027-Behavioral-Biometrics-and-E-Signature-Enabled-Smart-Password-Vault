# Mobile

- **iPhone app:** [`ios/Heisenberg`](ios/Heisenberg/README.md) pairs with the
  desktop and reads the encrypted vault copy. Verification results and the
  AutoFill signing limit are in [mobile status](../../docs/mobile-status.md).
- **Phone link page:** `link/` holds the portable codec and the browser client.
- **Android:** diagnostics only. There is no vault app yet.

## MOB-01 · Mobile diagnostics

Two native probes check platform integration before vault work. Neither app stores
credentials, authorizes sessions, reads form contents or releases passwords.
A successful biometric prompt is local feedback only.

### Run with a test backend

Serve the existing FastAPI app through a trusted HTTPS endpoint reachable from
the phone. Enter the origin including any port, without a path or credentials.
Check connection calls GET /health and expects HTTP 200 with both status and
database equal to "ok". Check an unreachable host too. No TLS bypass is needed.

#### iOS 16+

Install XcodeGen and Xcode. Run `cd ios && xcodegen generate && open VaultProbe.xcodeproj`.
Choose a signing team and unique matching app and extension bundle IDs. Enable the
AutoFill Credential Provider capability for the extension. Run VaultProbe on
an enrolled device. Test biometric success and cancellation. Enable the provider
in system AutoFill settings and select it from a login form. Expect the provider
screen, then Close with no credentials returned. The generated plist, entitlement
and project files are disposable. Keep changes in project.yml.

#### Android 11+

With JDK 17, Gradle 8.9 and Android SDK 35 installed, set ANDROID_HOME,
run `cd android && gradle assembleDebug` and install with
`adb install -r build/outputs/apk/debug/*.apk` (use the actual APK
name under build/outputs/apk/debug if different). Test biometric success,
cancellation and missing enrollment. Enable the test service on a test phone.
Focus an autofill-enabled login field. Expect "Autofill service invoked" in
`adb logcat -s VaultProbe:I` and no suggestions. Restore the previous provider.

Run the SDK-independent URL tests from apps/mobile with
```sh
out=$(mktemp -d)
javac -d "$out" android/src/main/java/edu/cankaya/vault/Endpoint.java tests/EndpointTest.java
java -ea -cp "$out" edu.cankaya.vault.EndpointTest
```

### Evidence to collect

Record OS version, device model, build and signing outcome, health result,
biometric approval/cancel and provider invocation separately for each platform.
Do not mark installation or device checks complete based on source checks.
Actual credential filling, key release and encrypted synchronization remain separate tasks.

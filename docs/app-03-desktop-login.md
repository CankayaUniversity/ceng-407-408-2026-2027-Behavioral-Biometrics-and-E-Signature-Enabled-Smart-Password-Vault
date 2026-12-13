# APP-03 — desktop login integration

Implemented locally on 2026-11-30 in `feature/APP-03-desktop-login`, based on
`84c009b` (the completed AI-05 branch). Fetched `origin/main` is `715c73a` and does
not yet include that final AI-05 commit. APP-03 therefore includes that dependency;
merge AI-05 first or use a stacked review base to avoid reviewing it twice. The
working tree was clean at branch creation. No existing changes were discarded.

## Delivered flow

The Login page now runs the actual backend challenge/signature/session flow.
It does not infer authority from enrollment success, preview navigation,
`scanSuccess`, a renderer flag or behavioral model acceptance.

1. Local enrollment creates a user and pairs its simulated device. The actual
   device instance and signing key stay in the existing private Python worker.
2. **Begin sign-in** requests a new login challenge. Only a validated successful
   challenge issuance yields `AUTH_PENDING`; requesting/verifying are separate
   UI progress indicators, not claims of backend authorization.
3. **Simulate successful/failed finger scan** uses that pending challenge and
   DEV-09's enrolled-device signer. The backend verifies the signed response.
   A scan boolean controls the explicitly labeled simulator only.
4. `DesktopSession` validates the returned user/session context, credential type,
   trusted state, revocation flag and expiry, then independently confirms the
   private bearer credential through the session-status endpoint. Only then is
   the reply `TRUSTED` and dashboard navigation allowed.
5. A failed, expired, used or mismatched attempt never opens the dashboard. Each
   retry requests a fresh challenge. Local completion consumes an attempt once;
   a second completion cannot reuse it.

`DesktopSession` is now the single private session authority for desktop login
and AI-05. `LiveBehaviorSession` reuses it rather than creating a second session.
Both share the same worker, enrolled simulator and user identity. Moving between
Dashboard and Security Status preserves the session. Leaving the timing page
pauses collection; application sign-out is separate. Existing consent withdrawal
still signs out, clears pending enrollment and disables collection.

## States and boundaries

Sanitized auth replies are version 1 with `state`, `authenticated`, `reason`,
`device_ready`, `expires_at` and `mode: simulator`. They contain no IDs, nonce,
signature, token or private key. Existing enrollment snapshots can still display
registered user/device identifiers; knowing those identifiers grants no access.

The renderer cannot supply a user/session, backend URL, credential or challenge
to the new auth API. Electron checks sender/frame/URL and allowlists
`begin`, `complete`, `status` and `logout`; the only completion argument is a
strict boolean for the simulated scan. Session/profile identity stays private.
Unexpected errors become fixed reason codes rather than HTTP/exception strings.

States include `SIGNED_OUT`, `AUTH_PENDING`, `TRUSTED`, `FAILED`, `EXPIRED`,
`REVOKED`, `REAUTH_REQUIRED` and `UNAVAILABLE`. Known challenge/session expiry is
reported as `EXPIRED`. A status HTTP 401 is a generic session rejection: it cannot
prove whether revocation or server-side expiry caused rejection, so the client
does not invent an authoritative revoked state. Restricted explicit backend
states, owner/context mismatches, malformed replies and network failures disable
authority and clear behavioral collection.

Dashboard navigation requires a fresh session check. The view disappears on
sign-out, locally known expiry, rejected status or worker invalidation. Status
refresh runs approximately every five seconds; known deadlines are checked every
second. Behavioral batches continue to validate the same private session. A
renderer view guard is only presentation: it is not future vault authorization.
No credential/vault IPC or backend risk-policy action is exposed in this task.

**Explore demo workspace** opens a separate, labeled preview page. Mock enrollment
creates no local signing device and cannot authenticate. Browser-only mode
reports the desktop connection unavailable rather than fabricating success.

## Cancellation and lifecycle

Requests are serialized through the existing native command gate. Generations
reject late login/status replies after logout, cancellation, a new request or
worker loss. Leaving Login during a pending attempt cancels it; navigation
generations prevent an earlier dashboard check from replacing a newer route. Logout is a terminal queued action: a subsequent timing-panel pause
cannot cancel its server revocation. Auth status checks preserve active timing
rather than accidentally disabling its native gate. Timing rejection notifies
the shared UI when a previously authenticated session is lost.

Sign-out immediately hides the protected view and disables timing locally before
network completion. The worker clears credentials and behavioral state before
attempting server revocation. Failure to confirm revocation is shown explicitly;
the app does not keep its credential. Cancelling a pending login drops its local
challenge. Without a bearer credential the app cannot revoke an `AUTH_PENDING`
server record; it expires naturally. A timed-out verification can have an unknown
server outcome, but never yields local authority or automatic replay/retry.

Reload, window close, worker exit and enrollment cancellation invalidate local
session state. Graceful worker shutdown attempts revocation; forced termination
cannot guarantee it. Tokens and simulated signing keys are not persisted.
DEV-09 deliberately requires device enrollment again after a full worker/app
restart. APP-03 does not invent restored login or silently create another device.
Python reference clearing does not promise secure memory erasure.

## Manual test

Start the existing backend on `127.0.0.1:8000` with its normal development setup.
From `apps/desktop/ui/app-ui-kit`:

```sh
npm run build --workspace=web
npm run desktop:start
```

Set `HEISENBERG_PYTHON` if the repository `.venv` lacks the backend requirements.

- Try Dashboard or demo navigation before signing in: no protected dashboard.
- Complete Enrollment using the local service, return to Login, and begin.
- Try a failed scan, then a fresh successful attempt. Pending/failed/trusted states
  are visible and only successful verification opens Dashboard.
- Move to Security Status and back: the shared session remains confirmed.
- Sign out: dashboard access disappears. Restart: reenrollment is required.

## Validation

- Real backend integration tests cover coherent device/key continuity, private
  pending/trusted state, failed scan, fresh retry, expiry, replay, wrong
  user/device/version, mismatched success response, cancellation, backend loss,
  ambiguous 401 and backend errors. Existing AI-05 tests still exercise restricted
  sessions, profile lifecycle, timing validation and owner binding.
- Node tests cover pending/failed/expired/unavailable states, duplicate submit,
  stale login and poll replies, worker invalidation, native logout ordering,
  active-timing preservation, shared invalidation and sandboxed preload wiring.
- The isolated Electron test uses a disposable backend database and app directory.
  It tests preview/dashboard denial, missing enrollment, failed scan, backend
  challenge expiry, successful login, shared AI-05 session, logout, real backend
  revocation and reload. No real user's database, keys or typing fields are used.
- The AI-05 Electron keyboard smoke is updated to enter through the real Login
  page and continues through enrollment, verification, deletion and sign-out.

Commands from the UI kit: `npm run test:login`, `npm run test:login:desktop`,
`npm run test:behavior`, `npm run test:behavior:live-desktop`. UI CI includes the
new login tests; Python CI discovers the integration tests automatically.
Local results: **354 backend/security/integration tests passed, 3 platform skips**;
**219 AI package tests passed**; **30 Node tests passed** (9 login, 8 behavioral,
10 enrollment and 3 device continuity). Web build, lint, typecheck and diff checks
passed. The real login Electron smoke and updated AI-05 keyboard smoke passed.
One existing Starlette/httpx deprecation warning remains. Cross-platform remote
CI has not been run for this local change.

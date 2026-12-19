# SEC-08 — Cross-module security review

Review date: 2026-12-13

Baseline: `main` at `48c2989`

Scope: desktop sign-in, behavioral risk, reauthentication, vault, browser autofill, and the linked-device and encrypted-sync boundaries that share desktop authorization. Issue #97 tracks this review.

## Access decisions and evidence

| Boundary | Access decision | Verification |
|---|---|---|
| [Device proof](../services/backend/app/api/verification.py) | The backend checks the challenge, registered device and signature before promoting the session. Reauthentication also requires the bearer bound to that session. | Device tests cover invalid proof, stale attempts, failed scans, expiry, revocation and concurrent state changes. |
| [Session and audit](../services/backend/app/api/sessions.py) | Session lookup binds the bearer to a specific session. Audit reads require a current trusted session and scope returned events to its owner. | Session and device-pairing tests cover wrong owners, revoked or expired sessions, and restricted audit access. |
| [Behavioral risk](../services/backend/app/behavioral_risk_service.py) | Validated risk events can restrict access. The backend evaluates session-bound evidence and invalidates outstanding recovery proofs when policy requires it. AI output confers no authorization. | Risk API tests cover quality outcomes, duplicate and stale windows, wrong sessions and multi-window policy. Audit entries keep fixed reasons and bounded metadata. |
| [Desktop recovery](../apps/desktop/services/desktop_session.py) and [Electron bridge](../apps/desktop/ui/app-ui-kit/electron/main.cjs) | A restricted bearer remains private so the worker can request a fresh check. A matching proof and current backend status are required. Electron requires native acknowledgement before the UI publishes the restored session. | Python and renderer tests cover polling, replaced or cancelled attempts, network failure and gated restoration. |
| [Vault lifecycle](../packages/security/vault/lifecycle.py) | Protected vault operations require current authorization and a separately unlocked vault. The worker checks the authorization generation before returning sensitive results. | Adapter and lifecycle tests cover wrong passwords, cross-session denial and expiry or revocation while work is pending. |
| [Browser autofill](../apps/browser-extension/README.md) | The desktop filters on the saved origin, binds a one-use selection to the vault generation and checks access before release. The browser targets the original top-level document. | FILL-01 tests cover foreign origins, stale documents and lock/restriction. See SEC08-01 for the pending recovery boundary. |
| [Linked devices](../services/backend/app/api/linked_devices.py) and [snapshot sync](../services/backend/app/api/vault_sync.py) | Device changes use authorized owner context. Sync stores opaque encrypted snapshots and uses a revision check on writes. | Integration tests cover device revocation, owner separation, restricted sessions and racing sync writers. Deployment and mobile rollout are outside this desktop sign-off. |

## Findings and decisions

| ID | Priority and disposition | Owner and follow-up |
|---|---|---|
| SEC08-01 | **P0 — fix tested, merge and independent review pending.** At this baseline, the renderer vault and browser autofill use different conditions for an active recovery flow. SEC-07 commit `6209573` makes them share the native authorization gate through acknowledgement. Its isolated Electron and Chromium smoke test passed. | Desktop implementer and SEC-07 owner. Verify browser refusal during recovery and the regular fill path after a separate master-password unlock on the integrated revision. See #96. |
| SEC08-02 | **P1 — architecture approval pending.** The code implements a private session-to-vault binding, proof plus separate master-password unlock, and a generation check. ADR-0007 still marks the architecture and several implementation decisions as proposed. | Oğuz Arda reviews the vault/key boundary. Kaan reviews session policy and approved re-unlock behavior. Record the outcome and date in ADR-0007. |
| SEC08-03 | **P1 — demo settings frozen, production policy unapproved.** The opt-in [demo configuration](../config/behavioral-demo.json) pairs the development threshold with AI-07 multi-window evidence. Normal startup retains legacy policy. | See [AI-10 results and demo commands](ai-evaluation-report.md#sec08-03-demo-decision). Independent reproduction and live rehearsal remain pending. Kaan and Doğukan should review changes before making reliability claims. |
| SEC08-04 | **P1 — platform trust limit.** The browser socket assumes the local OS account and its processes are trusted. The simulator has no physical biometric assurance. The vault releases in-memory key references on lock. The review has no evidence for protection against a compromised host, verified memory erasure or recovery from deletion of the local vault. | Görkem reviews simulator and deployment assumptions. Oğuz Arda reviews key lifecycle and recovery claims before expanding beyond the desktop demo. |

## Sign-off status

Implementation and regression evidence reviewed. This document records the review findings. Team approval remains pending. The vault and backend reviewers should independently verify SEC08-01 on the integrated revision and record their approval on the PR. The release claims are limited to the tested desktop and development policy.

The mobile and sync routes were inspected at their shared authorization boundaries. Real phone biometrics, mobile autofill, recovery and deployment require separate evidence on the target devices. See [the mobile plan in the repository](../apps/mobile/README.md).

## Reproduce the focused review checks

The baseline run passed **324 focused Python tests**. It included the desktop,
backend authorization, risk, linked-device and sync integration suites.

```sh
python -m pytest -q tests/integration/test_device_pairing.py tests/integration/test_live_behavior.py tests/integration/test_behavioral_risk_api.py tests/integration/test_linked_devices.py tests/integration/test_vault_sync.py tests/integration/security tests/unit/security/test_vault_lifecycle.py tests/unit/test_reauthentication.py tests/unit/test_desktop_session.py tests/unit/test_portable.py
```

From the desktop UI workspace after building, run `npm run test:app05`,
`npm run test:vault` and `npm run test:autofill`. For real Electron and
Chromium coverage, run `AI07_POLICY_MODE=multi-window HEISENBERG_TEST_AUTOFILL=1 npm run test:vault:desktop`
with an installed Playwright Chromium and an isolated backend port.

# BE-13 authorization and VLT-06 automatic locking

[BE-13 #94](https://github.com/CankayaUniversity/ceng-407-408-2026-2027-Behavioral-Biometrics-and-E-Signature-Enabled-Smart-Password-Vault/issues/94) and VLT-06 work together. BE-13 decides whether protected work can proceed and whether its result can be delivered. VLT-06 retires the local worker when it observes a restriction or local lock trigger.

## Backend and worker enforcement

- The backend verifies the bearer against the current owner and session record. Audit reads require `TRUSTED`. Status, logout and reauthentication retain their specifically authorized paths. The desktop keeps the binding for `SUSPICIOUS` or `REAUTH_REQUIRED` privately so recovery and logout remain possible. A status poll cannot promote a restricted desktop binding.
- Vault status, creation, unlock and credential reads or writes require a current, owner-matching, unexpired and unrevoked `TRUSTED` session. Unknown states, malformed replies, timeouts and transport failures deny access. Emergency lock, logout and shutdown remain available for cleanup.
- VLT-06 polls from the worker at a five-second interval. It now checks the live authorization generation against the one that unlocked the key. This catches a restriction followed by successful reauthentication between polls. Denial or generation change invalidates delivery, closes the worker's authority, emits `session_invalidated` on the private pipe, and releases the key reference when the operation gate becomes available.
- Electron keeps the existing sender validation and per-operation private binding checks before the request and before delivering success. The final check also reevaluates the native idle and power policy. Retiring the worker invalidates outstanding callbacks and uses the existing `vault:invalidated` and `auth:invalidated` notifications to clear APP-05 views. No preload API change is required.

## Local triggers and limits

The existing VLT-06 timer locks after five minutes without window input, evaluated by a one-second native timer and at protected-operation boundaries. Screen lock, suspend, logout, renderer loss, and worker loss also retire the worker. Unlock-screen or a resumed session cannot restore a prior decrypted key. A new session or a new authorization generation requires explicit master-password unlock. Key cleanup releases references on a best-effort basis.

Remote restriction is detected at live checks or the next worker poll, plus backend response time and scheduling. There is no immediate remote push guarantee. A write already committed remains committed. Data already delivered cannot be recalled. BE-12 signed recovery was verified with the real backend test harness. Live desktop proof submission remains with DEV-12 #99. APP-05 Part 2 PR #110 can consume the existing invalidation contract and stays outside this integration.

## Validation on macOS

```sh
python -m pytest -q tests/unit/test_desktop_session.py tests/unit/test_reauthentication.py tests/integration/test_device_pairing.py tests/integration/test_behavioral_risk_api.py tests/unit/security tests/integration/security tests/security packages/behavioral_ai/tests/test_risk_events.py
```

Python passed 359 tests and skipped three Windows-only storage tests. The existing authenticated HTTP intake tests verify the behavioral risk route. The signed-proof test verifies that backend authorization can be restored while the previous Vault key remains unusable. Worker tests cover outage, restricted states, generation change, repeated retirement, and overlap with reads and unlocks.

From `apps/desktop/ui/app-ui-kit`, run `npm run test:app05`, `npm run test:login`, `npm run test:vault`, and `npm run test:behavior`. These passed 11, 9, 7, and 13 cases respectively. The APP-05 browser test, lint, typecheck, and build passed. Both graphical smoke tests passed with `HEISENBERG_LOCAL_BACKEND_PORT=18047`. The Vault smoke advances the real native monotonic clock, invokes the actual BE-12 intake service against the disposable backend database, and asserts cleared views and denied direct Reveal through Electron IPC. The authenticated HTTP intake is exercised separately in Python.

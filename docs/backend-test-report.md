# Backend validation · Issue #134 · BE-14 through BE-19

Run on 2026-12-20 against origin/main dff626621836850e571dbda6d57fd2212b17090b
plus the uncommitted tests, contract and runner on feature/BE-14-BE-19.
This base includes BE-11 #102, BE-12 #109, BE-13 #111, AI-07 #113,
DEV-12 #114, security #148, DEV-14 #147 and attention/step-up #149 and #151.

## Reproduction and results

Follow [installation](../services/backend/README.md#install), then run from the root.

```sh
python scripts/verify_backend.py
```

The final run exited 0. Selected output follows.

```text
Database tables created.
INFO:     Uvicorn running on socket ('127.0.0.1', 52153) (Press CTRL+C to quit)
INFO:     127.0.0.1:52154 - "GET /health HTTP/1.1" 200 OK
INFO:     Application shutdown complete.
342 passed, 1 warning in 5.82s
```

| Selection | Passed | Failed | Skipped | Blocked |
|---|---:|---:|---:|---:|
| Full backend runner | 342 | 0 | 0 | 0 |
| README focused integration command | 93 | 0 | 0 | 0 |
| Signed recovery alone | 2 | 0 | 0 | 0 |
| OpenAPI checks | 2 | 0 | 0 | 0 |

Subsets overlap. Starlette warned that TestClient use of httpx is deprecated
in favor of httpx2. Ruff 0.17.8 passed on the three changed Python files.
No Python type checker is configured in pyproject.toml.

The host ran macOS 27.3 arm64, CPython 3.12.16, SQLite 3.54.1 and Node
24.4.1. The reused /tmp/be134-minimal environment used FastAPI 0.168.3, Starlette
1.11.2, Uvicorn 0.58.0, Pydantic 2.14.4, SQLAlchemy 2.1.10, cryptography
51.0.1, argon2-cffi 25.1.0, httpx 0.29.0, pytest 9.2.0 and PyYAML 6.0.5.

The runner disabled dotenv, overrode DATABASE_URL with a temporary SQLite
file and initialized the actual schema. The child used an inherited loopback
socket. Only health ran over TCP. Pytest exercised the application in process
with separate temporary SQLite fixtures. The process exited and the runner
removed its temporary directory. No external database or persistent credentials
were used.

A separate run with an intentionally invalid pytest option returned exit code 4.
The temporary parent directory was empty after shutdown. This diagnostic is
excluded from the passing test totals.

## Endpoint inventory

S expands to `/v1/sessions/{session_id}`. Owner means a matching nonterminal
session bearer. Trusted additionally requires TRUSTED. Primary means a trusted
session signed in through the primary enrollment. Recovery uses the original
bearer and login device. Request and response names refer to the
[OpenAPI schemas](../contracts/auth.openapi.yaml). Errors list declared HTTP
statuses, including FastAPI validation where generated. Passing a row means
the named behavior passed, without implying every error branch was injected.

| Method and path | Purpose and authorization | Input → success | Errors | Representative pytest function | Result |
|---|---|---|---|---|---|
| GET /health | Public database readiness | none → 200 status and database | 503 | test_health_returns_ok, test_health_returns_503_when_database_unavailable | Pass |
| POST /v1/users | Public registration | UserCreateRequest → 201 UserRegistrationResponse | 422,500 | test_signed_recovery | Pass |
| POST /v1/devices/pair | Enroll with one-use pairing bearer | DevicePairRequest → 201 DevicePairResponse | 401,409,422,500 | test_pairing_code_can_only_be_used_once | Pass |
| POST /v1/auth/challenges | Issue login (public) or recovery (owner) | AuthChallengeCreateRequest → 201 AuthChallengeCreateResponse | 401,403,409,422,429,500 | test_reauth_retry_replaces_challenge_and_preserves_session_expiry | Pass |
| POST /v1/auth/verify | Signed login or signed recovery with bearer | AuthVerifyRequest → 200 AuthLoginResponse or AuthVerifyResponse | 400,401,403,409,422,500 | test_signed_recovery, test_rejected_proof | Pass |
| GET S | Owner status | path → 200 SessionResponse | 401,422,500 | test_session_controls_require_a_valid_token | Pass |
| POST S/revoke | Owner logout | path → 200 SessionResponse | 401,422,500 | test_inflight_recovery | Pass |
| POST S/step-up | Owner requests restriction | path → 200 SessionResponse | 401,422,500 | test_a_trusted_session_is_moved_to_suspicious_and_audited | Pass |
| POST S/behavioral-risk-events | Owner reports in TRUSTED, SUSPICIOUS or REAUTH_REQUIRED | BehavioralRiskEventRequest → 202 BehavioralRiskEventResponse | 401,409,422,500 | test_signed_recovery, test_concurrent_duplicate_delivery_commits_once | Pass |
| GET S/audit-events | Trusted owner history | limit 1–100 → 200 AuditEventResponse array | 401,422,500 | test_audit_events_are_visible_only_to_their_owner | Pass |
| GET S/vault | Trusted snapshot read | path → 200 binary with X-Vault-Version or 204 empty | 401,422,500 | test_racing_writers | Pass |
| PUT S/vault | Trusted conditional write | X-Vault-Version and AV01 binary → 200 revision | 401,409,413,415,422,500 | test_racing_writers, test_limits | Pass |
| GET S/devices | Trusted inventory | path → 200 user_id and devices | 401,422,500 | test_link_login_inventory_and_revocation | Pass |
| POST S/devices | Primary approves phone | PhoneKey → 201 user_id and device_id | 401,409,422,500 | test_device_management_audit | Pass |
| POST S/devices/{device_id}/revoke | Primary removes another factor | UUID path → 200 device_id and revoked | 401,404,409,422,500 | test_link_login_inventory_and_revocation, test_error_envelopes | Pass |

Public support routes outside the API schema also passed. test_documentation_routes
checks GET /openapi.json, /docs, /docs/oauth2-redirect and /redoc. test_phone_client
checks the static /phone/ mount, its framing policy and /phone/protocol.mjs.
It does not exercise every asset or render a mobile browser.

The former YAML listed six operations. Existing tests already covered each API
in isolation. The main gaps were the uninterrupted two-policy flow, cross-purpose
and same-owner session isolation, competing writes during proof processing,
ordered audit evidence, sanitized internal errors and schema drift.

## Signed workflow and authorization

test_signed_recovery reuses signed_login_with_device to register a synthetic user,
enroll the simulator's right index, pair its Ed25519 public key and sign a new
login challenge. Verification returns the bearer. GET confirms the original
TRUSTED session. The legacy policy restricts on one elevated scored window.
With the default multi-window policy the first two stay TRUSTED and the third
sets SUSPICIOUS. Separate attention tests cover scoped-input escalation, quality
and cooldown. No detector or production policy changed.

Audit reads return 401 during restriction. A fresh challenge moves the session
to REAUTH_REQUIRED. A real device signature restores TRUSTED. The original
bearer still works, no new token is issued, and every session field except
last_reauth_at is unchanged, including expires_at. Logout returns REVOKED.
The Python Vault authority tests require explicit local unlock after a generation
change. Snapshot sync only moves opaque bytes.

- test_proofs_cannot_cross_purposes_or_sessions swaps live challenge IDs in
  both directions and checks REQUEST_MISMATCH. A second token for the same
  owner cannot recover the first session. Recovery leaves the second restricted.
- Device acceptance covers altered payloads, incorrect keys, wrong devices,
  missing signatures, expired challenges and failed scans for both purposes.
  Pairing and session tests cover other owners, missing and invalid bearers,
  expired and revoked sessions, attempt limits and denied protected operations.
  Existing deadline fixtures deliberately backdate records. The new flow
  performs every transition through the API.
- test_concurrent_duplicate_and_replay synchronizes two submissions with a
  barrier. Exactly one returns 200, the other and a later replay return 409.
  Duplicate risk deliveries return 202 and 409 with one stored event.
  Stale timestamps, old sequences and reused windows cannot add evidence.
- test_inflight_recovery pauses after challenge lookup, before authorization.
  New risk or replacement commits first and the old proof returns 409. Only
  the replacement succeeds. Logout wins with 401 on the pending verification
  and subsequent status. During original development, the first harness attempt paused after signature
  verification and produced three failures because SQLite's expiry UPDATE
  already held the writer lock. Moving the synchronization point earlier
  allowed a real competing commit without changing backend code or timeouts.
  The tests do not demonstrate parallel writers inside that locked section.

## Audit and errors

The workflow checks timestamp order, source, severity presence, session linkage,
permitted metadata keys and login/recovery reasons for DEVICE_PAIRING_SUCCEEDED,
DEVICE_VERIFICATION_SUCCEEDED, SESSION_MARKED_SUSPICIOUS,
BEHAVIORAL_RISK_EVENT_ACCEPTED, SESSION_ACCESS_REJECTED and SESSION_REVOKED.
The restriction is recorded before the final accepted-window audit entry.
Access rejection has no attributed session. Additional tests check
DEVICE_VERIFICATION_REJECTED, DEVICE_PAIRING_REJECTED, DEVICE_LINKED,
DEVICE_REVOKED, SESSION_EXPIRED and SESSION_STEP_UP_REQUIRED. Owner filtering
and restricted access are tested. Registration and issuance have no independent
audit events in this implementation. The checks cover stored records and API
projections, not external logs or every possible rejection.

Versioned errors use `{"error":{"code":"…","message":"…"}}`. Tests cover 400
unknown challenge, 401 invalid proof or bearer, 403 ineligible device, 404
absent active device, 409 conflict or replay, 422 invalid input, 429 attempt
budget and a simulated SQLAlchemy failure with a fixed 500 message. Health
uses `{"detail":"Database unavailable"}` at 503. Dependency failures and
malformed authority responses deny local protected access.

PyYAML parsing, local reference resolution and comparison with app.openapi()
passed for methods, paths, parameters, generated bodies, security schemes,
typed successes and model properties. The contract adds conditional login
security, state values, actual error envelopes, untyped device responses,
binary sync and health details. FastAPI's generic validation model is replaced
by the handler's error schema. No independent OpenAPI conformance validator ran.

## Limits

Only the selected backend and Python client suites ran. Excluded work includes
Electron UI, browser extension, operating-system input capture, live phones,
physical fingerprint hardware, AI training, the full Vault suite, load tests,
remote deployments and migrations from historical databases. Windows and Linux
were untested. Node 22+ is needed for WebCrypto interoperability. The runner
requires loopback permission and POSIX descriptor passing. No live biometric
data, production accounts or third-party services are needed.

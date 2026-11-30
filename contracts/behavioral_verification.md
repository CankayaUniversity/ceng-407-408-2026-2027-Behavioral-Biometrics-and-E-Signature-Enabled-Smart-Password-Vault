# Local behavioral observation contract — v1

This is local worker output, not an authorization or backend risk-event API.
It reuses AI-03 distance semantics and does not implement Sprint 4 risk policy.

Successful runtime replies contain:

| Field | Meaning |
|---|---|
| `schema_version` | `1` |
| `feature_version` | `timing-summary-v2` |
| `model_version` | `standardized-rms-v1` |
| `score_semantics` | `lower_distance_is_closer_uncalibrated` |
| `window_size` | `100` |
| `source` | `synthetic-playback`, `keyrecs-free`, `scoped-input`, or null without context |
| `status` | Lifecycle/quality outcome; `verified` means inference ran, including mismatches |
| `model_ready` | Whether a profile is loaded; never authentication state |
| `buffered_samples` | Count only, 0–99 between completed windows |
| `enrollment_windows`, `enrollment_sessions` | Pending enrollment counts, reset after save |
| `quality` | Null or down-down/flight coverage in [0,1] and counts in [0,99] |
| `verification` | Null without inference; otherwise AI-03 `accepted`, `reason`, `distance`, `threshold` |

A finite nonnegative distance is lower for behavior closer to the claimed user's
profile. Thresholds must be explicit. The UI/CLI use 3.0 for demonstration only;
no confidence percentage, calibrated risk score or security guarantee is implied.
`verification.accepted` never grants access. Quality/version/user mismatches,
missing profiles, insufficient data and invalid input do not yield acceptance.
`verification` can contain a failed AI-03 precondition with null distance/threshold.

The transport also returns status-only replies for busy, unavailable, timeout,
cancelled, pause and stop. These replies have **no verification payload** and
must clear any previous score from display. The UI clears the prior result on
request and ignores replies from a cancelled generation.

Lifecycle statuses include `consent_required`, `permission_denied`, `no_context`,
`model_not_ready`, `profile_unavailable`, `insufficient_data`,
`insufficient_coverage`, `invalid_samples`, `invalid_features`, `invalid_score`,
`enrollment_session_reuse`, `enrollment_limit`, `insufficient_enrollment`,
`enrollment_recorded`, `ready`, `verified`, `paused`, `stopped`, `deleted`.
Worker/transport errors expose fixed codes and no exception text.

Worker replies contain no user/session IDs, raw key events, key codes, typed text,
feature vectors, profile path, secrets or traceback. The scoped collector pairs
key codes temporarily in renderer memory; only the three timing fields are sent
to Python. Public dataset identity/provenance
stays within the local adapter/runtime. The live integration binds trusted session context inside the private enrollment worker. A separate
risk-event contract is required before sending observations to a backend.

## Authenticated scoped-input bridge

The `liveBehavior` API exposes `login(scanSuccess)`, `status()`,
`start(mode, consent)`, `samples(timingSamples)`, `pause()`, `finish()`, `logout()`
and `deleteProfile()`. Login's `scanSuccess` explicitly controls a simulated scan;
it cannot bypass backend signature verification. User IDs, session IDs, tokens,
thresholds and paths are never accepted from the renderer.

Results add `authenticated` and `capture_active` booleans to the observation.
These describe the backend-verified simulator session and collector lifecycle;
`verification.accepted` does not change either authorization or vault state.
Missing/restricted credentials return `session_required`, a missing enrolled
simulator returns `re_enrollment_required`, and invalid signed login returns
`login_failed`. The native gate also returns `busy`, `cancelled`, `paused` or
`bridge_error` without an observation; consumers must not restore a previous
score from these replies. Unexpected worker failures expose `worker_error`.

Every live timing batch and lifecycle action (except login/logout) rechecks the
private backend session. Idle status checks run about every five seconds; revoke
or expiry is observed on the next check/batch. Logout drops local timing,
profile references and credentials before revocation. An unreachable backend
returns `stopped_revoke_unconfirmed`, without enabling local collection.

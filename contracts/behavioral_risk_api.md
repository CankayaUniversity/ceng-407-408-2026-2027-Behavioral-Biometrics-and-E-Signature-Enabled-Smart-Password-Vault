# Behavioral risk event API · v1

`POST /v1/sessions/{session_id}/behavioral-risk-events` accepts a report from
the private desktop worker using the existing session bearer credential.
The credential must match the exact URL session, and the claimed user must
match its backend owner. Reporting is available for unexpired, non-revoked
`TRUSTED`, `SUSPICIOUS` and `REAUTH_REQUIRED` sessions.

```json
{
  "schema_version": 1,
  "claimed_user_id": "f30247d0-ddfe-4ee9-8125-0016cb820db6",
  "window_id": "147ad727-0ace-49f5-964e-6ce6ef65593e",
  "profile_id": "8023c38f-239d-4e7a-a63f-8c5ce20a943d",
  "sequence": 1,
  "observed_at": "2026-12-04T15:00:00Z",
  "source": "scoped-input",
  "quality": "scored",
  "risk_level": "elevated"
}
```

- Generate an opaque UUID for each observation and use an opaque UUID for each
  profile. Reuse the same window ID and sequence when retrying a delivery.
  Sequence starts at 1 and increases within the authenticated session.
  Gaps are allowed. Reports cannot move observation time backwards.
- Supply the actual observation time as an RFC 3339 timestamp with a timezone.
  Reports must be observed
  on or after session creation, at most two minutes old, and no more than five
  seconds ahead of server time.
- `source` is `scoped-input` or `deterministic-playback`. Preserve this distinction
  when evaluating evidence. The bearer authenticates the session caller.
  Source and risk claims remain caller-reported.
- `quality` is `scored`, `insufficient_data`, `collector_error`, or
  `profile_unavailable`. A scored report requires a profile ID and a
  `low` or `elevated` risk level. Other reports omit or null the risk level.
  AI-06 determines the risk level from its versioned, calibrated score.
  Distances, thresholds, typed text, raw timings, feature vectors and credentials
  are excluded from the event body.

| Status | Meaning |
|---|---|
| 202 | `{"status":"accepted","sequence":1}` confirms durable intake. |
| 401 | Caller, claimed owner, or active session authorization check failed. |
| 409 | `OUT_OF_ORDER` or `DUPLICATE_WINDOW`. No new event was written. |
| 422 | `VALIDATION_ERROR` or `STALE_TIMESTAMP`. |
| 500 | The transaction could not be completed. |

BE-12 can read accepted `behavioral_risk_events` by `session_id` and ascending
`sequence`. The event and its audit entry are committed together. The audit
entry stores the session and a fixed scored/unscored reason. Before applying an
event, policy must recheck the current session, report freshness and source.
BE-11 does not evaluate policy or change session eligibility. A low-risk report
never grants authorization or unlocks the vault.

Run `python -m services.backend.app.database.init_db` once against an existing
backend database before using the route. This adds the event table without
changing existing session rows.

## Attention mode

A scoped-input report may carry an optional `"attention": true` (a strict
boolean, default false). The desktop sets it for windows observed in the first
minutes after a long idle gap. When the AI-07 policy is on, one fresh scored
elevated window with a profile then restricts a trusted session instead of a
sustained sequence. The same cooldown applies. The audit entry
`SESSION_MARKED_SUSPICIOUS` records `ATTENTION_MODE_BEHAVIORAL_MISMATCH` with one
valid window. The flag can only make the decision stricter: low, unscored and
playback reports are unaffected, and `deterministic-playback` with the flag is
rejected. See [system input monitoring](../docs/system-input-monitoring.md).

## Step-up

`POST /v1/sessions/{session_id}/step-up` (session bearer, no body) asks for a
fresh fingerprint. A trusted session becomes `SUSPICIOUS`, outstanding
reauthentication proofs are invalidated and `SESSION_STEP_UP_REQUIRED` is
recorded with `STEP_UP_REQUESTED`. Recovery is the normal BE-12 reauthentication.
A session that is already restricted is returned unchanged. The call can only
restrict: expired, revoked or unauthenticated sessions get `401`. It is not a
behavioral restriction and does not start the risk cooldown.

## BE-12 session policy

By default, an accepted fresh, scored, elevated scoped-input report restricts a
trusted session. With the backend's development-only AI-07 policy enabled,
accepted reports stay unchanged and a sustained sequence is required for that
transition. A fresh scored elevated scoped-input report still retires any
outstanding reauthentication attempt in both modes. Playback and low or unscored
reports leave authorization unchanged. See [AI-07 policy and configuration](../docs/AI-07_SUSPICIOUS_ACTIVITY.md).
The session bearer and
the original login device are required to issue a reauthentication challenge.
Starting from SUSPICIOUS or retrying from REAUTH_REQUIRED sets REAUTH_REQUIRED.
Only one challenge is current. Each retry replaces it with a fresh challenge
valid for up to 60 seconds, bounded by the original session deadline.

Submit the signed response to POST /v1/auth/verify with the same session bearer.
A signed failed scan consumes the attempt. Retry requires a new challenge.
A current successful proof restores TRUSTED and records last_reauth_at.
The response contains the session snapshot. Its bearer and expiry are preserved.
Expired or revoked sessions require a new login.

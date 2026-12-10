# AI-07 suspicious activity detection

[Issue #90](https://github.com/CankayaUniversity/ceng-407-408-2026-2027-Behavioral-Biometrics-and-E-Signature-Enabled-Smart-Password-Vault/issues/90) adds multi-window evidence to the backend decision point. AI-06 still computes standardized RMS distance. A distance at or below the compatible calibration threshold is low risk. A higher distance is elevated. The trusted desktop worker still needs `BEHAVIORAL_CALIBRATION_REPORT` to send live events. No calibration file or API schema changes are required.

BE-11 authenticates the bearer and session owner, checks timestamps and ordering, rejects duplicate windows, and preserves each accepted raw v1 report. The backend evaluates the latest bounded tail inside that same intake transaction. BE-12 still conditionally applies the restriction and owns reauthentication. A newer qualifying elevated report continues to invalidate outstanding recovery proofs even with the detector enabled. A low or unscored report never restores session authorization.

## Development policy

Select `AI07_POLICY_MODE=multi-window` on the backend before startup. The default `legacy` mode preserves BE-12's existing single-window trigger while the owners review the new policy. Invalid mode or multi-window settings fail at startup.

| Backend setting | Development default | Valid range |
| --- | ---: | ---: |
| `AI07_REQUIRED_WINDOWS` | 3 consecutive windows | 2–20 |
| `AI07_WINDOW_SECONDS` | 90 seconds | 1–120 |
| `AI07_COOLDOWN_SECONDS` | 30 seconds | 0–120 |

Three windows make an isolated or immediately repeated elevation insufficient. The time bound limits how long old evidence can contribute. The cooldown prevents rapid repeated alerts in the same session, including after recovery. These are development choices for repeatable tests. The approval and calibration of their real operating values are open.

- Evidence must come from contiguous, fresh, scored, elevated scoped-input windows for the same server-authenticated session and profile UUID. The existing database rows provide bounded state across worker restarts. New profile training generates a new profile UUID. Evidence from before session creation or the most recent successful reauthentication is excluded.
- Low, unscored, playback, profile changes, and sequence gaps break the qualifying tail. Rejected duplicates, stale reports and reordered reports never enter the tail. A pause that produces no completed report contributes no evidence. The age bound limits the effect of a silent pause. An explicit insufficient-data report breaks the tail.
- One transition records one alert. During cooldown, new reports still enter telemetry. After cooldown a fresh qualifying tail can restrict a trusted session again. A new session has its own evidence and cooldown. Use cooldown zero to disable the additional rate limit.

## Metrics and evaluation

A successful multi-window restriction stores `valid_windows`, `sequence`, and `evidence_elapsed_ms` in the existing sanitized security audit record. The duration is the difference between the first and last observations in the qualifying evidence, in milliseconds. It measures evidence span, including when evaluation occurs after a cooldown. It is not processing latency or real-world takeover time. Scenario tests record whether detection occurred through explicit positive and negative assertions. No raw keystrokes, biometrics, secrets, or identity scores are added to the audit payload.

The deterministic takeover test uses the existing synthetic timing generator, AI-06 scoring, actual authenticated BE-11 intake, BE-12 policy, and the vault's backend authority. The genuine, isolated, interrupted, insufficient-data, collector-error and unavailable-profile cases are synthetic. Slow and one-handed scenarios are retained as labeled hypothetical risk sequences for later evaluation. Genuine human scores and FAR/FRR remain unmeasured by these fixtures. Owner review and suitable consented evaluation data are required before enabling this as a production policy.

## Validation commands

```sh
python -m pytest -q --ignore=packages/behavioral_ai/tests/test_collector.py packages/behavioral_ai/tests tests/integration/test_behavioral_risk_api.py tests/integration/test_device_pairing.py tests/unit/test_reauthentication.py tests/unit/security tests/integration/security tests/security
```

From `apps/desktop/ui/app-ui-kit` run `npm run test:behavior`, `npm run test:login`, `npm run lint`, `npm run typecheck`, and `npm run build`. The Python takeover test runs without a graphical desktop and uses a disposable SQLite database.

Local macOS results were 572 passed and three Windows-only skips for the command above. The four Qt collector tests were blocked by platform initialization in both offscreen and Cocoa runs. The Node behavior and login suites passed 13 and 9 cases respectively. Lint, typecheck, build and the standalone Electron behavior playback smoke passed. The networked live Electron smoke was not run because its fixed backend port 8000 was occupied.

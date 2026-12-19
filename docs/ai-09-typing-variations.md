# AI-09 · Typing variation and false alarms

Run from the repository root with the [AI-08 inputs](ai-08-evaluation.md).

```shell
python -m packages.behavioral_ai.evaluation --keyrecs dataset/free-text.csv --variations
```

For an offline pipeline check use `--synthetic` in place of the CSV argument.
Append `--output packages/behavioral_ai/legacy/data/reports/ai09.json` to
save the full AI-08 report plus the aggregate `variations` section locally.
Choose a new filename on each run. The full file contains session and
participant aliases and trial distances. Keep it out of version control.

## Paired observations

The command reuses AI-08 training profiles and its development-only calibration
procedure. Each condition uses the same threshold, the same test recordings
from enrolled users and independent copies of the timing samples. Baseline
scored windows and mismatches must match the AI-08 run exactly. Compare
the split, input hashes and threshold against the earlier report before
comparing runs. A new calibration or changed input requires a new baseline.

| Condition | Change to each recording |
| --- | --- |
| baseline | Replay original timing samples. |
| slower | Increase known press-to-press intervals by 25%. |
| serial_proxy | Delay overlapping presses until the prior key is released. This models serial typing only. |
| pauses | Add 1 second before presses 21, 41, 61 and so on, when the incoming interval is known. |
| short_activity | Retain the first 50 samples of each recording. |

Synthetic edits leave key dwell unchanged and shift the incoming flight time
by the same delay. Transitions over the extractor limit become missing.
Incomplete tails and low-coverage windows are counted separately. Unscored
windows contribute no decision and break consecutive evidence. A condition
without scored windows has undefined rates (JSON null, CLI N/A).

## Counting rules

- Window FRR counts mismatches among all scored genuine windows, including
  later windows after a hypothetical alarm. The minimum and maximum FRR
  across scorable sessions describe between-session variation.
- Legacy mode counts sessions with any elevated window. Multi-window mode
  uses the project's [AI-07 detector](AI-07_SUSPICIOUS_ACTIVITY.md) with
  its development defaults, independent of environment settings. Three
  consecutive elevated windows must span at most 90 seconds. Each replay
  starts with empty history and ends surveillance at the first alarm.
  There is no recovery trace, so the 30-second cooldown cannot affect
  the first alarm. Repeated restrictions after recovery are unmeasured.
- Multi-window alarm rate divides alerted sessions by scorable sessions.
  Alarms per hour divide the same count by total time at risk across
  scorable recordings, through detection or the end of the recording.
  The replay clock sums known inter-press intervals and inserted delays.
  Unknown gaps contribute no time. This can shorten detection delays,
  compress evidence and inflate hourly estimates relative to wall time.
- For takeover simulations the wrong typist starts at the recording boundary.
  Every AI-08 test recording and non-matching profile pair forms one stream.
  Report enrolled and unknown sources separately. Detection delay runs from
  the first press to the end of the first qualifying window sequence.
  The median uses detected streams only. Report misses alongside the median.
  Window indices retain gaps from unusable intervals.
- The offline detector receives in-memory hypothetical scoped observations
  only. No report is submitted to a backend, and no live policy, session
  authorization or vault state is changed.

These development measurements cannot establish a human false-accept rate.
The variations are simulations. Actual one-handed input, keyboard switches
and language changes lack verified labels. Repeated windows and streams
share participants and profiles. Counts are correlated, and the observed
session range is descriptive. It is not a population confidence interval.

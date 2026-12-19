# AI-11 · Behavioral verification figures

Run this command from the repository root with the local
[KeyRecs free-text input](ai-05-realtime-verification.md).

```shell
python -m packages.behavioral_ai.evaluation --keyrecs dataset/free-text.csv --figures docs/results/ai
```

The command fits training profiles, selects the threshold on development
sessions, evaluates held-out sessions, and runs the paired variations.
It writes five standalone SVGs and [summary.json](results/ai/summary.json).
Rerunning replaces those six files. No plotting packages are required.
Use a separate directory for synthetic checks. Keep the private trial report
and the input CSV out of the published directory and version control.

| Figure | Interpretation |
| --- | --- |
| [ROC](results/ai/roc.svg) | True acceptance against false acceptance. The marker uses the development threshold. The diagonal is the chance reference. |
| [Threshold sweep](results/ai/threshold-sweep.svg) | FAR and FRR at 201 evenly spaced distances plus the exact operating threshold. EER uses all tied distance groups. |
| [Distance distributions](results/ai/score-distributions.svg) | Genuine and impostor windows use separate denominators. Lower distances indicate closer matches. |
| [False alarms](results/ai/false-alarms.svg) | Compare single-window and sustained alerts among scorable genuine sessions. Each replay contributes at most one alarm per policy. |
| [Detection delay](results/ai/detection-latency.svg) | Median time to first multi-window alarm and the middle 50% of detected replays, alongside detection counts and misses. |

## Reading the exports

- The test split and policy follow [AI-08](ai-08-evaluation.md) and
  [AI-09](ai-09-typing-variations.md). These are development results.
  The controlled edits and takeover replays do not measure live human
  false-accept rates. Timing excludes gaps with unknown duration.
- Each ROC pair is FAR followed by true acceptance. Plot coordinates are
  rounded to three decimals, collapsing consecutive equal points. Counts,
  EER and the operating point use the original scores.
- The distance axis covers at least 110% of the selected threshold and
  extends beyond both groups' nearest-rank 99th percentiles. Histogram
  arrays contain 40 equal-width bins followed by an overflow count for
  values at or above the limit. Overflow is included in the denominator.
- Short or low-coverage intervals cannot produce identity decisions.
  Rates without observations are null in JSON and N/A on the charts.
  The serial proxy removes key overlap. No actual one-handed use,
  language change or keyboard change is inferred.
- The summary records the session FRR range. Detection quartiles use
  inclusive interpolation with at least two detections. These describe
  spread. Shared windows, profiles and participants limit independence.
  The quartiles do not establish population confidence bounds.
- The input digest covers canonical session hashes, split membership and
  available quality metadata. The public files contain aggregate results.
  Raw samples, session aliases, profile vectors and individual trial
  distances stay local. Machine-dependent execution timings are excluded.

# AI-08 · Offline verification measurements

These are development checks. They establish no human false-accept rate.
Keep raw data, split manifests and trial-level JSON local. The JSON contains
participant and session identifiers. Do not use a synthetic threshold for
live risk reporting.

## Reproduce from the repository root

Run the built-in deterministic playback check without downloading any data.

```shell
python -m packages.behavioral_ai.evaluation --synthetic --latency
```

The synthetic-playback-v1 fixture uses ten separate seeded recordings.
Two profiles each have two enrollment recordings. Each evaluation partition
has one recording per enrolled identity and one distinct unknown identity.
Expected test counts are 2 genuine accepts, 0 false rejects, 4 correct
rejections and 0 false accepts (2 enrolled impostor and 2 unknown trials).
The interpolated EER is zero on this deliberately small fixture. These six
comparisons exercise the pipeline only.

For a local KeyRecs free-text CSV, use the existing
[adapter and dataset attribution](ai-05-realtime-verification.md).

```shell
python -m packages.behavioral_ai.evaluation --keyrecs dataset/free-text.csv --latency
```

The offline keyrecs-free-v2 split sorts participant aliases starting at rank
1. Every fifth participant stays unknown. Odd ranks supply development probes
and even ranks supply test probes. For each enrolled participant the first
recording by sorted session ID supplies all training windows and the second
supplies probes. Both recordings of an unknown participant stay together.
The offline trainer needs two usable windows per enrolled identity. This
protocol cannot measure the live two-recording enrollment flow from only two
recordings per person. No original recording is divided across partitions.

KeyRecs assigns roles before checking quality. An unusable probe contributes
no trials and leaves the training profile intact. If training provides fewer
than two usable windows, its paired probe is also excluded to prevent it from
becoming an unknown-user trial. The remaining participants keep their original
roles. See `keyrecs_quality` in the private report for rejected row counts,
excluded recordings, reasons, window counts and input digests. Rates are
conditional on scorable recordings. Empty partitions and missing genuine or
impostor trials still stop evaluation. Explicit JSON splits remain strict.

For separately collected sessions, use the existing
[JSON manifest workflow](../packages/behavioral_ai/README.md#session-based-training-and-evaluation)
with consent and whole, distinct sessions. Missing inputs or insufficient
trials cause an error. There is no automatic fallback to synthetic data.

Append `--output packages/behavioral_ai/legacy/data/reports/ai08.json`
to create a private report with a new filename. It includes the source,
model, window settings, session assignments, canonical session hashes,
trial scores and exact threshold. Record the Git revision with the run.
Use identical inputs and the same revision to reproduce it.

## Reading the numbers

- Fit profiles on training data only. Minimize mean development FAR and FRR
  with the smaller threshold winning ties. Freeze this value before testing.
- Compare each usable 100-sample window with each enrolled profile. Accept
  distances at or below the threshold. Windows need 70% transition coverage.
  Incomplete tails and low-coverage windows contribute no trials.
- FRR divides false rejects by genuine comparisons. FAR divides false accepts
  by all impostor comparisons. Enrolled impostors and unknown sources are
  disjoint subsets. Each subgroup uses its own denominator. A missing
  subgroup yields N/A on screen and null in JSON.
- Test EER describes the full score sweep. Start at reject-all, process equal
  distances together and interpolate linearly where FAR meets FRR. This
  estimate never changes the operating threshold.
- Optional latency is wall time for one verify_window call per usable test
  window, including extraction. Use the genuine profile when available and
  the first sorted profile otherwise. Median and nearest-rank p95 are printed
  in milliseconds. Training, sample collection, IPC and network time are
  excluded. Machine-dependent timings stay outside the deterministic JSON.

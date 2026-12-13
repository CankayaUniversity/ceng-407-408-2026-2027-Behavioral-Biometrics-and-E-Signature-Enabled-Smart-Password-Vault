# AI-05 — real-time behavioral verification

Updated: 2026-11-30. APP-03 follow-up: login now lives on the Login page and
uses a shared private desktop session; see [APP-03](app-03-desktop-login.md).
 Branch: `feature/AI-05-realtime-verification`.
Continuation base: `715c73a` (fetched main, including the original AI-05 PR #80,
DEV-09 simulator continuity, VLT-04 and SEC-06). The original playback commit is
`5984211`. The branch was clean before a fast-forward to this base. No existing
work was discarded and no history was rewritten.

## Delivered behavior

The desktop **Security Status** page now supports consented **scoped keyboard
input bound to a real backend-authorized simulator session**. The original
synthetic playback is retained in a separate, collapsed demonstration panel.
No global keyboard listener, OS input permission, other application, password
field, mouse capture, risk aggregation or automatic vault lock is involved.

This completes the AI-05 integration path from the November 24 revision of
`AGILE_SPRINT_PLAN(1).md`: enrollment/consent, model readiness, separate recording
sessions, shared features/verifier, sanitized diagnostics, insufficient input,
profile deletion and logout. Blueprint v0.1's trust boundary is retained:
behavioral similarity never creates authority or unlocks a vault. The minimal
signed-session connection needed by AI-05 is included; this is not a claim that
all APP-03 screens, restart behavior or APP-04 vault integration are complete.

## Architecture and private session binding

`LiveBehaviorSession` runs beside `EnrollmentWorker` in its existing private
Python process, so it reuses the actual enrolled simulator instance and DEV-09's
challenge signing. Sign-in issues a backend login challenge, signs it using the
enrolled device and submits the signature to `/v1/auth/verify`. A failed scan,
wrong device, expired challenge or missing enrollment never enables collection.
The Login page explicitly labels successful/failed finger scans as simulated.

The session's user ID, session ID, bearer token, simulator keys and profile path
stay in Python for the live flow. Live commands do not accept or return those
values. Existing enrollment snapshots still identify the registered user/device;
those IDs never establish authorization. A profile is selected
only by the user confirmed in the backend session. The renderer receives a
sanitized authenticated state and behavioral observation. Every start, sample
batch, save, pause, delete and status check revalidates the private session
credential against `/v1/sessions/{id}`. Only `TRUSTED`, unexpired, unrevoked,
matching-user responses are accepted. Network errors and restricted/revoked/
expired sessions clear collection and pending enrollment. Idle heartbeat checks
run approximately every five seconds, while input batches recheck immediately.
The small interval between a server change and its observation is not a
continuous security guarantee.

Electron validates the sender/frame/URL and allowlists commands and timing fields.
The native live gate disables collection immediately on control actions, orders
control requests behind any current response, drops stale generations and allows
one bounded batch in flight. Python work and HTTP requests never run on the UI
thread. The existing bridge has a 12-second timeout; HTTP requests time out after
five seconds. A stopped worker cannot be silently replaced to restore device
enrollment or authenticated state.

## Collection and enrollment lifecycle

The practice area measures `performance.now()` press/release timing. It reads
physical key codes only to pair held keys, emits in press order (including
rollover), and never reads event text, inserts text into the DOM or sends key
identities across the bridge. The pending collector has fixed bounds, ignores
repeat events, excludes shortcuts/composition and resets after long gaps or lost
releases. Shift is unmeasured and does not interrupt ordinary uppercase typing.
Tab/focus loss, window blur, hidden page, paste and composition pause collection.
Incomplete samples/windows are cleared so separate recordings cannot join.

Explicit consent is required before each recording. Each click on **Start
enrollment recording** obtains a fresh Python-generated recording ID and
contributes one usable 100-sample window, then automatically pauses. At least
two separate recording IDs are required before **Save profile** succeeds. These
are deliberately separate in-app recording attempts, not a claim of independent
days or independent authentication sessions. Formal evaluation should use
separate sessions/days as described by AI-04. Live verification starts another
recording ID and never reuses stored enrollment IDs.

AI-02's exact `timing-summary-v2` extractor (100 nonoverlapping samples, at least
70% transition coverage and 13 features) and AI-03's claimed-user verifier are
reused. No alternative live feature definition or closed-set classifier was
introduced. The explicit distance threshold is 3.0 for development and remains
**uncalibrated**. Lower distance means closer to the profile, not a probability.
Insufficient input, invalid samples, incompatible versions or missing profiles
never emit identity acceptance. AI-04's calibration/evaluation tooling remains
the path for proper threshold experiments; Sprint 4 risk policy is separate.

Live summaries are saved under Electron's
`app.getPath("userData")/behavioral-profiles`; synthetic summaries use the separate
`behavioral-demo-profiles` directory. Only JSON center/scale, model/feature
versions, window counts and recording provenance are stored. Raw timing samples
and typed text are never persisted by the new runtime. Atomic files are private
(mode 0600, new directory 0700 on POSIX); they are **not encrypted at rest**.
Profile derivatives are biometric data and remain local. Python reference
clearing does not guarantee memory erasure or deletion of backups.

Pause clears partial input while retaining complete pending enrollment vectors.
Consent withdrawal stops collection, clears pending enrollment and signs out.
With APP-03, leaving Security Status pauses collection while preserving the shared
application session; use application sign-out to terminate that session. Logout clears local credentials before attempting
backend revocation; failed revocation is reported as
`stopped_revoke_unconfirmed`, with local collection still disabled. EOF/graceful
worker termination also attempts logout; forced process termination cannot
promise server revocation. Reload, enrollment cancellation and window close
clear the native gate and stop the worker. Saved profiles remain until **Delete
my behavioral profile** removes the selected user's summary and interrupted
atomic writes, leaving other users' profiles untouched. Deletion also clears
in-memory input/enrollment and model readiness.

DEV-09's simulated device is memory-only. After a full restart or enrollment
worker cancellation it must be enrolled again; AI-05 does not persist private
simulator keys or invent a remembered authenticated session. Profile summaries
can be reloaded after sign-out/sign-in while the enrolled device instance still
exists. Durable account/device recovery and full login-screen integration remain
separate desktop work.

## Manual verification

Start the local backend from the repository root with an environment containing
`requirements.txt` dependencies. Initialize a development database if needed:

```sh
python -m services.backend.app.database.init_db
python -m uvicorn services.backend.app.main:app --host 127.0.0.1 --port 8000
```

In another terminal, from `apps/desktop/ui/app-ui-kit`:

```sh
npm run build --workspace=web
npm run desktop:start
```

Set `HEISENBERG_PYTHON` to the backend-capable Python executable if the repository's
`.venv` lacks its dependencies. Then:

1. Complete **Enrollment** using the local service, not the UI mock service.
2. Open **Login**, select **Begin sign-in**, then **Simulate successful finger scan**.
   After the dashboard opens, navigate to **Security Status**.
3. Consent, start an enrollment recording and type normally in the practice area
   until 100 valid presses complete. No text is displayed. Repeat for a second
   recording, then **Save profile**.
4. **Start live verification** and type at least another 100 valid presses.
   A finite match/mismatch observation and coverage appear. Neither unlocks a vault.
5. Move focus outside the area: capture pauses and partial input is discarded.
   Delete the profile: readiness clears and live verification is disabled.
6. Uncheck consent or sign out: collection stops and backend revocation is attempted.

Synthetic playback remains available by expanding **Synthetic playback
demonstration**. Public KeyRecs playback remains a separate CLI:

```sh
.venv/bin/python -m packages.behavioral_ai.datasets /Users/dogukanogan/Desktop/dataset/free-text.csv
```

It enrolls the first usable window in each of `p001`'s two original recordings and
compares at most three windows from `p002`. This is explicitly impostor-only:
there is no third independent genuine recording after the two-session enrollment
rule. It uses a temporary profile directory and is a plumbing demonstration,
not a performance benchmark or a source for live account profiles.

## Dataset inventory and compatibility

Local root: `/Users/dogukanogan/Desktop/dataset`. None of these source files or
profiles are tracked. The ignore rules also cover local dataset/profile folders
and pickle/joblib artifacts. Supply external paths instead of copying raw data
into source directories.

| Source | Local evidence | Compatibility / disposition |
|---|---|---|
| KeyRecs free-text | 562,583 CSV rows; 99 participants; 198 participant/session pairs; sessions 1 and 2 for every participant | P0 adapter and runtime playback implemented. Digraph timings are seconds. Discard key labels after checking continuity. |
| KeyRecs fixed-text | 19,772 rows; 99 participants; two sessions each; repetition field; duplicate column names for repeated keys | Inventoried only. Wide password-retype features are not concatenated or silently mixed with free-text. Needs positional parsing and repetition boundaries in a future adapter. |
| Aalto | 168,595 local text files, 18,854,241,824 bytes; sampled file has 784 key rows across 15 `TEST_SECTION_ID` values | P1, no adapter yet. Tab-separated participant/test-section IDs, press/release milliseconds and raw sentence/input/key columns. Derive hold/DD/flight after sorting presses and pair by source IDs. Test sections are transcription trials, not evidence of separate collection days. Full corpus was not parsed or trained. |
| CMU Free vs Transcribed | 20 subjects; 80 subject/session pairs in each timing table; 158,513 hold rows and 158,433 DD rows; session map has 80 records | P1, no adapter yet. Whitespace tables: subject, sessionIndex, screenIndex, index, key(s), seconds. Hold and DD must be joined with audited adjacent-key indices inside a screen; flight can only be derived as DD minus the preceding hold after validating the join. The session map labels free/transcribed tasks. No invented flight or blind row zip. |

KeyRecs free-text rows describe key1 → key2. The adapter constructs the current
key2 sample as `dwell = DU(key1,key2) - DD(key1,key2)`, incoming
`down_down = DD(key1,key2)`, incoming `flight = UD(key1,key2)`, multiplied by
1,000. Using key1 dwell with outgoing transitions would violate live parity.
Continuity requires adjacent key labels, valid DD bounds and consistency of
`UD ≈ DD - key1_dwell` within 3 ms for rounded source values. Unusable dwell rows
are dropped and transition continuity reset. Negative DD (modifier ordering),
long pauses or broken continuity keep a valid dwell but null the transition.
Session starts always have null transitions. No crossing of participant/session
boundaries or mixing with other sources occurs.

Observed free-text preprocessing: **8,297 rejected rows; 5,432 usable windows**
under the shared extractor. Default playback enrolled two source sessions and
produced three finite `behavior_mismatch` observations on the other participant.
These observations do not establish FAR, FRR or generalization.

### Provenance and use terms checked on 2026-11-26

- [KeyRecs, Zenodo 7886743](https://zenodo.org/records/7886743): CC BY 4.0;
  cite Dias et al., *KeyRecs: A keystroke dynamics and typing pattern recognition
  dataset*, DOI [10.1016/j.dib.2023.109509](https://doi.org/10.1016/j.dib.2023.109509).
  Local MD5 values match the published files:
  free-text `a5ca6fcb0970cfdcd8eb958b3fe9f22a`, fixed-text
  `f3c2ef3a42625f4df7183ea36d4543db`. The landing page describes a 100-person
  study; these two timing files contain 99 unique participant IDs.
- [Aalto 136M](https://userinterfaces.aalto.fi/136Mkeystrokes/): publisher permits
  research and noncommercial use with attribution. Cite Dhakal et al., CHI 2018,
  DOI [10.1145/3173574.3174220](https://doi.org/10.1145/3173574.3174220).
  No local readme/license was present beside the extracted files; retain/check
  the original archive terms before any redistribution or broader use.
- [CMU LASER 2012 supplement](https://www.cs.cmu.edu/~keystroke/laser-2012/):
  research/reproducibility materials and author citation are published. No
  explicit standard redistribution license was found in the inspected local
  files or supplement. Treat redistribution rights as unresolved; keep local
  for inspection. Cite Killourhy and Maxion, *Free vs. Transcribed Text for
  Keystroke-Dynamics Evaluations*, LASER 2012.

## Validation and scope limits

Checks on this continuation:

| Check | Result |
|---|---|
| AI package tests in repository `.venv` | 219 passed |
| Existing and new integration/security/backend tests in workspace `.review-venv` | 343 passed, 3 platform skips; existing Starlette/httpx deprecation warning |
| Behavioral bridge/collector/controller tests | 8 passed |
| DEV-09 device continuity tests | 3 passed |
| Existing enrollment controller tests | 10 passed |
| Real Electron + backend + signed simulator + scoped keyboard smoke | Passed; saved screenshot inspected |
| Existing synthetic Electron playback smoke | Passed |
| Build, typecheck, lint and diff checks | Passed locally; no remote CI claim |

The seven new backend integration cases exercise signed login/failed scan,
consent, profile readiness, private identity/credential binding, enrollment and
verification, revoked/expired/restricted sessions, backend loss, pause, deletion,
reload and backend logout. The frontend/native tests cover rollover pairing,
repeat/lost events, long gaps, consent, focus interruption, bounded sending and
stale results after logout. The new live tests run in the existing behavioral CI
command. The isolated desktop smoke uses its own database and app data directory
and never types into a real user's fields.

No FAR, FRR, EER or production-readiness result is established by automated typing
or three public-data windows. Keyboard/language/day variation and multiple-human
measurements remain evaluation tasks. Aalto/CMU adapters and full account restart
flows remain out of scope. APP-04 vault integration and Sprint 4 risk decisions
are not implemented here. Cross-platform remote CI must still validate the push.

"""Offline, paired typing variations at the unchanged AI-08 operating point."""

from collections import Counter, defaultdict
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from statistics import median, quantiles

from packages.behavioral_ai.features import WINDOW_SIZE
from packages.behavioral_ai.features.config import MAX_DOWN_DOWN_MS
from packages.behavioral_ai.inference.verifier import verify_window
from packages.behavioral_ai.realtime.suspicious_activity import (
    EvidencePolicy,
    RiskWindow,
    detect_sustained_risk,
)
from packages.behavioral_ai.training.profiles import train_profiles


POLICY = EvidencePolicy()
START = datetime(2000, 1, 1, tzinfo=timezone.utc)
CONDITIONS = ("baseline", "slower", "serial_proxy", "pauses", "short_activity")
SLOW_FACTOR = 1.25
PAUSE_EVERY = 20
PAUSE_MS = 1000
SHORT_LENGTH = WINDOW_SIZE // 2


def replay_windows(samples, condition):
    """Yield an independent window and cumulative known inter-press time in ms."""
    if condition not in CONDITIONS:
        raise ValueError("Unknown typing condition.")
    if condition == "short_activity":
        samples = samples[:SHORT_LENGTH]

    elapsed = 0.0
    for start in range(0, len(samples), WINDOW_SIZE):
        window = []
        for index, original in enumerate(samples[start:start + WINDOW_SIZE], start):
            sample = original.copy()
            window.append(sample)
            dd = sample["down_down_ms"]
            flight = sample["flight_ms"]
            if index == 0 or dd is None:
                continue

            delay = 0.0
            if condition == "slower":
                delay = dd * (SLOW_FACTOR - 1)
            elif condition == "serial_proxy" and flight is not None:
                delay = max(0.0, -flight)
            elif condition == "pauses" and index % PAUSE_EVERY == 0:
                delay = PAUSE_MS

            elapsed += dd + delay
            if delay:
                # Keep dwell unchanged and move the incoming transition together.
                if dd + delay > MAX_DOWN_DOWN_MS:
                    sample["down_down_ms"] = sample["flight_ms"] = None
                else:
                    sample["down_down_ms"] = dd + delay
                    if flight is not None:
                        sample["flight_ms"] = flight + delay
        yield window, elapsed


def first_alarm_ms(observations, policy=POLICY):
    """Use the AI-07 pure detector in isolation. No reauthentication is simulated."""
    tail = []
    for sequence, (elapsed, level) in enumerate(observations, start=1):
        now = START + timedelta(milliseconds=elapsed)
        # Hypothetical scoped observations exist only inside this local replay.
        window = RiskWindow(
            sequence=sequence, window_id=str(sequence), profile_id="offline",
            observed_at=now, source="scoped-input",
            quality="scored" if level else "insufficient_data", risk_level=level,
        )
        tail = [window, *tail[:policy.required_windows - 1]]
        if detect_sustained_risk(tail, policy, not_before=START, now=now):
            return elapsed
    return None


def genuine_summary(recordings, profiles, threshold, condition):
    """Compare per-window mistakes with the first multi-window alert per session."""
    counts = Counter()
    rates = []
    exposure_ms = 0.0
    for session in recordings:
        user = session["participant_id"]
        stream = []
        for window, elapsed in replay_windows(session["samples"], condition):
            level = None
            if len(window) < WINDOW_SIZE:
                counts["incomplete"] += 1
            else:
                result = verify_window(user, window, profiles[user], threshold=threshold)
                if result.reason == "insufficient_coverage":
                    counts["low_coverage"] += 1
                elif result.distance is None:
                    raise ValueError(f"Invalid variation window: {result.reason}")
                else:
                    level = "low" if result.accepted else "elevated"
            stream.append((elapsed, level))

        scored = sum(level is not None for _, level in stream)
        elevated = sum(level == "elevated" for _, level in stream)
        if scored:
            rates.append(elevated / scored)
            counts["scored"] += scored
            counts["elevated"] += elevated
            counts["legacy"] += int(elevated > 0)
            alarm = first_alarm_ms(stream)
            counts["alarms"] += int(alarm is not None)
            exposure_ms += stream[-1][0] if alarm is None else alarm

    hours = exposure_ms / 3_600_000
    return {
        "participants": len({s["participant_id"] for s in recordings}),
        "sessions": len(recordings),
        "scorable_sessions": len(rates),
        "scored_windows": counts["scored"],
        "incomplete_intervals": counts["incomplete"],
        "low_coverage_intervals": counts["low_coverage"],
        "insufficient_intervals": counts["low_coverage"] + counts["incomplete"],
        "elevated_windows": counts["elevated"],
        "window_frr": counts["elevated"] / counts["scored"] if rates else None,
        "session_frr_range": [min(rates), max(rates)] if rates else None,
        "legacy_alert_sessions": counts["legacy"],
        "multi_alert_sessions": counts["alarms"],
        "multi_alert_rate": counts["alarms"] / len(rates) if rates else None,
        "hours_at_risk": hours,
        "multi_alerts_per_hour": counts["alarms"] / hours if hours else None,
    }


def takeover_summary(sessions, experiment):
    """Use all wrong claims, starting each stream with empty evidence."""
    threshold = experiment.calibration.threshold
    times = {
        sid: [ms for _, ms in replay_windows(sessions[sid]["samples"], "baseline")]
        for sid in experiment.split.test_ids
    }
    streams = defaultdict(dict)
    for trial in experiment.test_trials:
        if not trial.is_genuine:
            levels = streams[trial.session_id, trial.claimed_user_id]
            levels[trial.window_index] = "elevated" if trial.distance > threshold else "low"

    summaries = {}
    for name, enrolled in (("enrolled", True), ("unknown", False)):
        detections = []
        session_ids = set()
        total = legacy = insufficient = 0
        for (sid, _), levels in streams.items():
            if (sessions[sid]["participant_id"] in experiment.enrolled_user_ids) != enrolled:
                continue
            session_ids.add(sid)
            total += 1
            legacy += int("elevated" in levels.values())
            insufficient += len(times[sid]) - len(levels)
            # Missing indices break consecutive evidence, including low coverage.
            alarm = first_alarm_ms((ms, levels.get(i)) for i, ms in enumerate(times[sid]))
            if alarm is not None:
                detections.append(alarm / 1000)
        quartiles = quantiles(detections, n=4, method="inclusive") if len(detections) >= 2 else None
        summaries[name] = {
            "middle_half_seconds": [quartiles[0], quartiles[2]] if quartiles else None,
            "participants": len({sessions[s]["participant_id"] for s in session_ids}),
            "sessions": len(session_ids),
            "streams": total,
            "insufficient_stream_intervals": insufficient,
            "legacy_detected": legacy,
            "multi_detected": len(detections),
            "multi_undetected": total - len(detections),
            "median_multi_seconds": median(detections) if detections else None,
        }
    return summaries


def analyze_variations(sessions, experiment):
    """Run paired scenarios without fitting on or recalibrating against test data."""
    profiles = train_profiles(sessions, experiment.split)
    genuine = [
        sessions[sid] for sid in experiment.split.test_ids
        if sessions[sid]["participant_id"] in profiles
    ]
    threshold = experiment.calibration.threshold
    conditions = {
        name: genuine_summary(genuine, profiles, threshold, name)
        for name in CONDITIONS
    }
    baseline = conditions["baseline"]
    metrics = experiment.test_metrics
    if (baseline["scored_windows"], baseline["elevated_windows"]) != (
        metrics.genuine_trials, metrics.false_rejections
    ):
        raise ValueError("Baseline replay disagrees with AI-08.")

    return {
        "version": 1,
        "threshold": threshold,
        "policy": asdict(POLICY),
        "alert_unit": "first qualifying alert per independent replay",
        "clock": "sum of known inter-press intervals plus imposed delays",
        "parameters": {
            "slow_factor": SLOW_FACTOR,
            "pause_every": PAUSE_EVERY,
            "pause_ms": PAUSE_MS,
            "short_samples": SHORT_LENGTH,
        },
        "unmeasured": ["actual_one_handed", "keyboard_change", "language_change"],
        "conditions": conditions,
        "takeover": takeover_summary(sessions, experiment),
    }


def print_variations(report):
    print("AI-09 | Offline replay, first alarm per session")
    print(f"AI-07 development policy: {report['policy']}")
    for name, row in report["conditions"].items():
        rate = row["window_frr"]
        hourly = row["multi_alerts_per_hour"]
        percent = f"{rate:.2%}" if rate is not None else "N/A"
        per_hour = f"{hourly:.2f}" if hourly is not None else "N/A"
        print(
            f"{name}: FRR={row['elevated_windows']}/{row['scored_windows']} ({percent}), "
            f"insufficient={row['insufficient_intervals']}, "
            f"participants={row['participants']}, sessions={row['sessions']}, "
            f"scorable={row['scorable_sessions']}, legacy={row['legacy_alert_sessions']}, "
            f"multi={row['multi_alert_sessions']}, hours={row['hours_at_risk']:.4f}, "
            f"multi/hour={per_hour}"
        )
    for name, row in report["takeover"].items():
        delay = row["median_multi_seconds"]
        text = f"{delay:.3f} s" if delay is not None else "N/A"
        print(
            f"Takeover replay ({name}): streams={row['streams']}, "
            f"legacy={row['legacy_detected']}, multi={row['multi_detected']}, "
            f"median multi detection={text}"
        )
    print("Unmeasured: " + ", ".join(report["unmeasured"]))

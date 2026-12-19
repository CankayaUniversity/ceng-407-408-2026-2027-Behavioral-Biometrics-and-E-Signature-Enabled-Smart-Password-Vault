"""Optional wall-clock measurements kept out of reproducible reports."""

from math import ceil
from statistics import median
from time import perf_counter_ns

from packages.behavioral_ai.features import WINDOW_SIZE
from packages.behavioral_ai.inference.verifier import verify_window
from packages.behavioral_ai.training.profiles import train_profiles


def verification_latency(sessions, result):
    """Time a single claimed-user verification per usable held-out window."""
    profiles = train_profiles(sessions, result.split)
    fallback = result.enrolled_user_ids[0]
    times = []
    previous = None
    # score_sessions groups all profile comparisons for a window together.
    for trial in result.test_trials:
        key = (trial.session_id, trial.window_index)
        if key == previous:
            continue
        previous = key
        start = trial.window_index * WINDOW_SIZE
        samples = sessions[trial.session_id]["samples"][start:start + WINDOW_SIZE]
        user = trial.source_user_id if trial.source_enrolled else fallback
        profile = profiles[user]
        before = perf_counter_ns()
        decision = verify_window(
            user, samples, profile, threshold=result.calibration.threshold
        )
        times.append((perf_counter_ns() - before) / 1_000_000)
        if decision.distance is None:
            raise ValueError("Timed window did not produce a score.")

    times.sort()
    return {
        "windows": len(times),
        "median_ms": median(times),
        "p95_ms": times[ceil(0.95 * len(times)) - 1],
    }

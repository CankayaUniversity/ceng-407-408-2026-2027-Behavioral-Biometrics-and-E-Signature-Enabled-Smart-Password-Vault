"""Summarize window-level behavioral verification trials."""

import math
from dataclasses import dataclass
from itertools import groupby


@dataclass(frozen=True)
class VerificationMetrics:
    threshold: float
    genuine_trials: int
    false_rejections: int
    impostor_trials: int
    false_acceptances: int
    unknown_trials: int
    unknown_false_acceptances: int

    @property
    def false_rejection_rate(self):
        if self.genuine_trials == 0:
            return None
        return self.false_rejections / self.genuine_trials

    @property
    def false_acceptance_rate(self):
        if self.impostor_trials == 0:
            return None
        return self.false_acceptances / self.impostor_trials

    @property
    def unknown_false_acceptance_rate(self):
        if self.unknown_trials == 0:
            return None
        return self.unknown_false_acceptances / self.unknown_trials


def summarize_trials(trials, *, threshold):
    """Apply one fixed threshold and count verification errors.

    Unknown-individual trials are a subset of impostor trials.
    A distance equal to the threshold is accepted, matching AI-03.
    """
    if (
        isinstance(threshold, bool)
        or not isinstance(threshold, (int, float))
        or not math.isfinite(threshold)
        or threshold < 0
    ):
        raise ValueError("Threshold must be a finite, non-negative number.")

    genuine = 0
    false_rejections = 0
    impostor = 0
    false_acceptances = 0
    unknown = 0
    unknown_false_acceptances = 0

    for trial in trials:
        if (
            isinstance(trial.distance, bool)
            or not isinstance(trial.distance, (int, float))
            or not math.isfinite(trial.distance)
            or trial.distance < 0
        ):
            raise ValueError("Trial distances must be finite and non-negative.")

        if trial.is_genuine and not trial.source_enrolled:
            raise ValueError("A genuine trial must come from an enrolled user.")

        accepted = trial.distance <= threshold

        if trial.is_genuine:
            genuine += 1
            false_rejections += int(not accepted)
        else:
            impostor += 1
            false_acceptances += int(accepted)

            if not trial.source_enrolled:
                unknown += 1
                unknown_false_acceptances += int(accepted)

    if genuine + impostor == 0:
        raise ValueError("At least one verification trial is required.")

    return VerificationMetrics(
        threshold=threshold,
        genuine_trials=genuine,
        false_rejections=false_rejections,
        impostor_trials=impostor,
        false_acceptances=false_acceptances,
        unknown_trials=unknown,
        unknown_false_acceptances=unknown_false_acceptances,
    )


def error_curve(trials):
    """Yield (threshold, FAR, FRR) for all distinct distances, including ties.

    None is the conceptual reject-all endpoint, even when distances include
    zero. It is never used as a calibration candidate.
    """
    ordered = sorted(trials, key=lambda trial: trial.distance)
    if not ordered:
        return
    counts = summarize_trials(ordered, threshold=0.0)
    if not counts.genuine_trials or not counts.impostor_trials:
        return

    yield None, 0.0, 1.0
    false_accepts = 0
    false_rejects = counts.genuine_trials
    for distance, tied in groupby(ordered, key=lambda trial: trial.distance):
        for trial in tied:
            if trial.is_genuine:
                false_rejects -= 1
            else:
                false_accepts += 1
        yield (
            distance,
            false_accepts / counts.impostor_trials,
            false_rejects / counts.genuine_trials,
        )


def equal_error_rate(trials):
    """Interpolate the FAR = FRR crossing. Never select a live threshold."""
    previous_far, previous_gap = 0.0, -1.0
    for _, far, frr in error_curve(trials):
        gap = far - frr
        if gap >= 0:
            weight = -previous_gap / (gap - previous_gap)
            return previous_far + weight * (far - previous_far)
        previous_far, previous_gap = far, gap
    return None

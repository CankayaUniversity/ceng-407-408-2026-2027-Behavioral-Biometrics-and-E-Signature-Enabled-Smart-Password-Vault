"""Build JSON-compatible experiment reports."""

import hashlib
import json
from dataclasses import asdict

from packages.behavioral_ai.evaluation.metrics import equal_error_rate
from packages.behavioral_ai.features import FEATURE_NAMES, WINDOW_SIZE
from packages.behavioral_ai.features.config import MIN_TRANSITION_COVERAGE
from packages.behavioral_ai.models.profile import SCALE_FLOORS


def metrics_dict(metrics):
    """Include calculated rates alongside their underlying counts."""
    enrolled = metrics.impostor_trials - metrics.unknown_trials
    enrolled_fa = metrics.false_acceptances - metrics.unknown_false_acceptances
    return {
        **asdict(metrics),
        "true_acceptances": metrics.genuine_trials - metrics.false_rejections,
        "true_rejections": metrics.impostor_trials - metrics.false_acceptances,
        "enrolled_impostor_trials": enrolled,
        "enrolled_false_acceptances": enrolled_fa,
        "enrolled_false_acceptance_rate": enrolled_fa / enrolled if enrolled else None,
        "false_rejection_rate": metrics.false_rejection_rate,
        "false_acceptance_rate": metrics.false_acceptance_rate,
        "unknown_false_acceptance_rate": (
            metrics.unknown_false_acceptance_rate
        ),
    }


def session_digest(session):
    """Hash canonical JSON content without including it in the report."""
    content = json.dumps(
        session,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        allow_nan=False,
    ).encode("utf-8")

    return hashlib.sha256(content).hexdigest()


def build_report(result, sessions, *, source="session-json"):
    """Return a deterministic report for the supplied experiment."""
    split = result.split
    session_ids = sorted(
        (*split.train_ids, *split.development_ids, *split.test_ids)
    )

    return {
        "report_version": 1,
        "data_source": source,
        "scope": "Development evaluation only. No human false-accept claim.",
        "feature_version": result.feature_version,
        "model": {
            "name": "standardized-rms-baseline-v1",
            "feature_names": list(FEATURE_NAMES),
            "scale_floors": list(SCALE_FLOORS),
        },
        "protocol": {
            "window_size": WINDOW_SIZE,
            "min_transition_coverage": MIN_TRANSITION_COVERAGE,
            "eer_method": "linear interpolation over tied distance groups",
            "trial_unit": "window-profile comparison",
            "comparison_rule": "each window against every enrolled profile",
            "acceptance_rule": "distance <= threshold",
            "calibration_objective": "minimum mean development FAR and FRR",
            "threshold_tie_break": "lower threshold",
            "unknown_definition": "source user absent from training profiles",
        },
        "enrolled_user_ids": list(result.enrolled_user_ids),
        "split": asdict(split),
        "session_content_sha256": {
            session_id: session_digest(sessions[session_id])
            for session_id in session_ids
        },
        "calibration": {
            "threshold": result.calibration.threshold,
            "balanced_error_rate": result.calibration.balanced_error_rate,
            "development_metrics": metrics_dict(
                result.calibration.development_metrics
            ),
        },
        "test_metrics": {
            **metrics_dict(result.test_metrics),
            "equal_error_rate": equal_error_rate(result.test_trials),
        },
        "development_trials": [
            asdict(trial) for trial in result.development_trials
        ],
        "test_trials": [
            asdict(trial) for trial in result.test_trials
        ],
    }

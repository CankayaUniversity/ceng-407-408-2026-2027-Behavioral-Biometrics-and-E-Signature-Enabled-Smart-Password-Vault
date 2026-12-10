"""AI-07 evidence policy over accepted, single-session risk windows."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from os import environ


@dataclass(frozen=True, slots=True)
class EvidencePolicy:
    required_windows: int = 3
    window_seconds: int = 90
    cooldown_seconds: int = 30

    def __post_init__(self):
        for value, minimum, maximum in (
            (self.required_windows, 2, 20),
            (self.window_seconds, 1, 120),
            (self.cooldown_seconds, 0, 120),
        ):
            if type(value) is not int or not minimum <= value <= maximum:
                raise ValueError("Invalid AI-07 development evidence policy")

    @classmethod
    def from_environment(cls):
        mode = environ.get("AI07_POLICY_MODE", "legacy")
        if mode == "legacy":
            return None
        if mode != "multi-window":
            raise ValueError("Invalid AI-07 policy mode")
        try:
            return cls(
                required_windows=int(environ.get("AI07_REQUIRED_WINDOWS", "3")),
                window_seconds=int(environ.get("AI07_WINDOW_SECONDS", "90")),
                cooldown_seconds=int(environ.get("AI07_COOLDOWN_SECONDS", "30")),
            )
        except ValueError:
            raise ValueError("Invalid AI-07 development evidence policy") from None


@dataclass(frozen=True, slots=True)
class RiskWindow:
    sequence: int
    window_id: str
    profile_id: str | None
    observed_at: datetime
    source: str
    quality: str
    risk_level: str | None


@dataclass(frozen=True, slots=True)
class Detection:
    valid_windows: int
    sequence: int
    evidence_elapsed_ms: int


def detect_sustained_risk(
    windows: list[RiskWindow],
    policy: EvidencePolicy,
    *,
    not_before: datetime,
    now: datetime,
    last_detection: datetime | None = None,
) -> Detection | None:
    """Evaluate the newest-first accepted prefix for one authenticated session."""
    evidence = windows[:policy.required_windows]
    if len(evidence) != policy.required_windows:
        return None
    if last_detection is not None and now < last_detection + timedelta(seconds=policy.cooldown_seconds):
        return None

    latest = evidence[0]
    earliest = max(not_before, latest.observed_at - timedelta(seconds=policy.window_seconds))
    observed_at = latest.observed_at
    seen = set()
    for offset, window in enumerate(evidence):
        if (
            window.sequence != latest.sequence - offset
            or window.window_id in seen
            or window.source != "scoped-input"
            or window.quality != "scored"
            or window.risk_level != "elevated"
            or not window.profile_id
            or window.profile_id != latest.profile_id
            or not earliest <= window.observed_at <= observed_at
        ):
            return None
        seen.add(window.window_id)
        observed_at = window.observed_at

    elapsed = latest.observed_at - observed_at
    return Detection(len(evidence), latest.sequence, elapsed // timedelta(milliseconds=1))

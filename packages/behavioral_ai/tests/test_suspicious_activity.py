from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from packages.behavioral_ai.realtime.suspicious_activity import (
    Detection,
    EvidencePolicy,
    RiskWindow,
    detect_sustained_risk,
)

START = datetime(2026, 12, 10, tzinfo=timezone.utc)
POLICY = EvidencePolicy()


def stream(*outcomes):
    return [
        RiskWindow(
            index, f"window-{index}", "profile-a", START + timedelta(seconds=index * 5),
            "scoped-input", "scored" if outcome in {"low", "elevated"} else outcome,
            outcome if outcome in {"low", "elevated"} else None,
        )
        for index, outcome in enumerate(outcomes, start=1)
    ]


def detect(events, *, not_before=START, last_detection=None, now=START + timedelta(minutes=1)):
    return detect_sustained_risk(
        list(reversed(events)), POLICY, not_before=not_before, now=now,
        last_detection=last_detection,
    )


@pytest.mark.parametrize("outcomes", [
    ("low", "low", "low"),
    ("low", "elevated", "low"),
    ("elevated", "low", "elevated", "elevated"),
    ("elevated", "insufficient_data", "elevated", "elevated"),
    ("elevated", "collector_error", "elevated", "elevated"),
    ("elevated", "profile_unavailable", "elevated", "elevated"),
], ids=["genuine", "isolated", "interrupted", "pause", "collector", "missing-profile"])
def test_synthetic_non_detection_scenarios(outcomes):
    assert detect(stream(*outcomes)) is None


@pytest.mark.parametrize("scenario,outcomes", [
    ("slow legitimate typing", ("elevated", "low", "elevated", "low")),
    ("one-handed legitimate typing", ("low", "elevated", "elevated", "low")),
], ids=["assumed-slow", "assumed-one-handed"])
def test_retained_false_alarm_scenarios(scenario, outcomes):
    # Hypothetical risk inputs for future consented evaluation, not measured scores.
    events = stream(*outcomes)
    assert all(detect(events[:end]) is None for end in range(1, len(events) + 1)), scenario


def test_sustained_evidence_records_threshold_sequence_and_latency():
    events = stream("low", "elevated", "elevated", "elevated")
    assert detect(events[:-1]) is None
    assert detect(events) == Detection(valid_windows=3, sequence=4, evidence_elapsed_ms=10_000)


@pytest.mark.parametrize("change", [
    {"window_id": "window-2"},
    {"sequence": 4},
    {"profile_id": "profile-b"},
    {"source": "deterministic-playback"},
    {"observed_at": START + timedelta(seconds=8)},
    {"observed_at": START + timedelta(seconds=120)},
])
def test_mixed_or_nonconsecutive_evidence_is_rejected(change):
    events = stream(*["elevated"] * 3)
    events[2] = replace(events[2], **change)
    assert detect(events) is None


def test_cooldown_and_reauthentication_cutoff_are_deterministic():
    events = stream(*["elevated"] * 6)
    assert detect(events[:3], now=START + timedelta(seconds=20), last_detection=START) is None
    assert detect(events[:3], now=START + timedelta(seconds=30), last_detection=START)
    recovery = START + timedelta(seconds=17)
    assert detect(events[:5], not_before=recovery) is None
    assert detect(events, not_before=recovery) == Detection(3, 6, 10_000)


@pytest.mark.parametrize("configuration", [
    {"required_windows": 1}, {"required_windows": 21}, {"window_seconds": 0},
    {"cooldown_seconds": -1}, {"required_windows": True}, {"cooldown_seconds": 2.5},
])
def test_invalid_configuration_is_rejected(configuration):
    with pytest.raises(ValueError):
        EvidencePolicy(**configuration)


def test_environment_requires_explicit_mode(monkeypatch):
    monkeypatch.delenv("AI07_POLICY_MODE", raising=False)
    assert EvidencePolicy.from_environment() is None
    monkeypatch.setenv("AI07_POLICY_MODE", "multi-window")
    monkeypatch.setenv("AI07_REQUIRED_WINDOWS", "4")
    assert EvidencePolicy.from_environment() == EvidencePolicy(required_windows=4)
    monkeypatch.setenv("AI07_REQUIRED_WINDOWS", "unsafe")
    with pytest.raises(ValueError):
        EvidencePolicy.from_environment()

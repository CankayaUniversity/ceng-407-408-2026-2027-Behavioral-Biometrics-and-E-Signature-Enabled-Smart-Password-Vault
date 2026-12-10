from datetime import datetime, timezone
from uuid import uuid4

from packages.behavioral_ai.realtime.risk_events import RiskEventBuilder


def test_risk_events_keep_scored_and_unscored_observations_separate():
    builder = RiskEventBuilder(
        str(uuid4()), str(uuid4()), source="deterministic-playback"
    )
    profile_id = str(uuid4())
    observed_at = datetime(2026, 12, 9, 12, 0, tzinfo=timezone.utc)
    mismatch = {
        "status": "verified",
        "verification": {
            "reason": "behavior_mismatch",
            "accepted": False,
            "distance": 4.0,
            "threshold": 2.0,
        },
    }

    first = builder.build(mismatch, observed_at=observed_at, profile_id=profile_id)
    second = builder.build(mismatch, observed_at=observed_at, profile_id=profile_id)
    unknown = builder.build(
        {"status": "verified", "verification": {"reason": "unknown_user"}},
        observed_at=observed_at,
    )
    insufficient = builder.build(
        {"status": "insufficient_coverage"},
        observed_at=observed_at,
    )

    assert first["risk_level"] == second["risk_level"] == "elevated"
    assert first["profile_id"] == second["profile_id"] == profile_id
    assert first["source"] == "deterministic-playback"
    assert [event["sequence"] for event in (first, second, unknown, insufficient)] == [
        1, 2, 3, 4
    ]
    assert first["window_id"] != second["window_id"]
    assert {"distance", "threshold", "verification"}.isdisjoint(first)
    assert unknown["quality"] == "profile_unavailable"
    assert "risk_level" not in unknown
    assert insufficient["quality"] == "insufficient_data"
    assert "risk_level" not in insufficient
from datetime import datetime, timezone
from uuid import uuid4

from sqlalchemy import select

from packages.behavioral_ai.realtime.risk_events import RiskEventBuilder
from packages.behavioral_ai.realtime.suspicious_activity import EvidencePolicy
from services.backend.app import behavioral_risk_service
from services.backend.app.models import SecurityEvent, Session
from tests.integration.test_behavioral_risk_api import risk_api, seed_session  # noqa: F401


def state_of(factory):
    with factory() as db:
        return db.scalars(select(Session)).one().state


def multi_window(monkeypatch):
    monkeypatch.setattr(behavioral_risk_service, "EVIDENCE_POLICY", EvidencePolicy())


def test_one_elevated_window_is_not_enough_in_normal_mode(risk_api, monkeypatch):
    multi_window(monkeypatch)
    client, factory = risk_api
    url, headers, report = seed_session(factory)
    assert client.post(url, headers=headers, json=report | {"risk_level": "elevated"}).status_code == 202
    assert state_of(factory) == "TRUSTED"


def test_one_elevated_window_after_an_idle_gap_restricts_the_session(risk_api, monkeypatch):
    multi_window(monkeypatch)
    client, factory = risk_api
    url, headers, report = seed_session(factory)
    response = client.post(url, headers=headers, json=report | {"risk_level": "elevated", "attention": True})
    assert response.status_code == 202, response.text
    assert state_of(factory) == "SUSPICIOUS"
    with factory() as db:
        event = db.scalars(select(SecurityEvent).where(
            SecurityEvent.event_type == "SESSION_MARKED_SUSPICIOUS")).one()
        assert event.sanitized_metadata == {
            "reason_code": "ATTENTION_MODE_BEHAVIORAL_MISMATCH",
            "valid_windows": 1, "sequence": 1, "evidence_elapsed_ms": 0,
        }


def test_a_matching_window_in_attention_mode_changes_nothing(risk_api, monkeypatch):
    multi_window(monkeypatch)
    client, factory = risk_api
    url, headers, report = seed_session(factory)
    assert client.post(url, headers=headers, json=report | {"attention": True}).status_code == 202
    assert state_of(factory) == "TRUSTED"


def test_unscored_windows_cannot_restrict_in_attention_mode(risk_api, monkeypatch):
    multi_window(monkeypatch)
    client, factory = risk_api
    url, headers, report = seed_session(factory)
    unscored = {k: v for k, v in report.items() if k not in ("risk_level", "profile_id")}
    response = client.post(url, headers=headers, json=unscored | {"quality": "insufficient_data", "attention": True})
    assert response.status_code == 202
    assert state_of(factory) == "TRUSTED"


def test_attention_mode_respects_the_cooldown(risk_api, monkeypatch):
    multi_window(monkeypatch)
    client, factory = risk_api
    url, headers, report = seed_session(factory)
    with factory.begin() as db:
        session = db.scalars(select(Session)).one()
        db.add(SecurityEvent(
            event_type="SESSION_MARKED_SUSPICIOUS", severity="WARNING", source="backend",
            session_id=session.session_id, timestamp=datetime.now(timezone.utc),
            sanitized_metadata={"reason_code": "SUSTAINED_BEHAVIORAL_RISK"},
        ))
    response = client.post(url, headers=headers, json=report | {"risk_level": "elevated", "attention": True})
    assert response.status_code == 202
    assert state_of(factory) == "TRUSTED"


def test_attention_flag_is_validated(risk_api, monkeypatch):
    multi_window(monkeypatch)
    client, factory = risk_api
    url, headers, report = seed_session(factory)
    for bad in ({"attention": "yes"}, {"attention": 1}, {"attention": True, "source": "deterministic-playback"}):
        response = client.post(url, headers=headers, json=report | {"risk_level": "elevated"} | bad | {"window_id": str(uuid4())})
        assert response.status_code == 422, bad
    assert state_of(factory) == "TRUSTED"


def test_builder_sets_the_flag_only_when_asked():
    builder = RiskEventBuilder(str(uuid4()), str(uuid4()), source="scoped-input")
    verified = {"status": "verified", "verification": {"reason": "behavior_mismatch"}}
    now = datetime.now(timezone.utc)
    plain = builder.build(verified, observed_at=now, profile_id=str(uuid4()))
    flagged = builder.build(verified, observed_at=now, profile_id=str(uuid4()), attention=True)
    assert "attention" not in plain
    assert flagged["attention"] is True

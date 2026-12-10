from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from services.backend.app import main
from services.backend.app.api import sessions
from services.backend.app.database.base import Base
from services.backend.app.models import BehavioralRiskEvent, SecurityEvent, Session, User
from types import SimpleNamespace

from apps.desktop.services.live_behavior import LiveBehaviorSession
from packages.behavioral_ai.realtime.playback import synthetic_window


@pytest.fixture
def risk_api(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'risk.db'}")
    Base.metadata.create_all(engine)
    factory = sessionmaker(engine)
    monkeypatch.setattr(main, "engine", engine)
    monkeypatch.setattr(sessions, "SessionLocal", factory)
    with TestClient(main.app) as client:
        yield client, factory


def seed_session(factory, *, state="TRUSTED", expires_in=900, user_id=None):
    token = token_urlsafe()
    now = datetime.now(timezone.utc)
    with factory.begin() as db:
        if user_id is None:
            user_id = str(uuid4())
            db.add(User(user_id=user_id, display_name="Risk API test user"))
        session_id = str(uuid4())
        db.add(
            Session(
                session_id=session_id,
                user_id=user_id,
                state=state,
                created_at=now - timedelta(minutes=5),
                expires_at=now + timedelta(seconds=expires_in),
                access_token_hash=sha256(token.encode()).hexdigest(),
                revoked_at=now if state == "REVOKED" else None,
            )
        )
    return (
        f"/v1/sessions/{session_id}/behavioral-risk-events",
        {"Authorization": f"Bearer {token}"},
        {
            "schema_version": 1,
            "claimed_user_id": user_id,
            "window_id": str(uuid4()),
            "profile_id": str(uuid4()),
            "sequence": 1,
            "observed_at": now.isoformat(),
            "source": "scoped-input",
            "quality": "scored",
            "risk_level": "low",
        },
    )


def test_scored_and_quality_reports_reach_policy_storage_without_changing_session(risk_api):
    client, factory = risk_api
    url, headers, report = seed_session(factory, state="REAUTH_REQUIRED")
    scored = client.post(url, headers=headers, json=report)
    assert scored.status_code == 202
    assert scored.json() == {"status": "accepted", "sequence": 1}
    unscored = client.post(
        url, headers=headers,
        json=dict(
            report, sequence=2, window_id=str(uuid4()), source="deterministic-playback",
            quality="insufficient_data", risk_level=None, profile_id=None,
        ),
    )
    assert unscored.status_code == 202

    with factory() as db:
        events = db.scalars(select(BehavioralRiskEvent).order_by(BehavioralRiskEvent.sequence)).all()
        assert [(row.quality, row.risk_level, row.source) for row in events] == [
            ("scored", "low", "scoped-input"),
            ("insufficient_data", None, "deterministic-playback"),
        ]
        assert events[0].profile_id == report["profile_id"]
        session = db.get(Session, events[0].session_id)
        assert session.state == "REAUTH_REQUIRED"
        assert session.last_reauth_at is None
        audit = db.scalars(
            select(SecurityEvent).where(SecurityEvent.event_type == "BEHAVIORAL_RISK_EVENT_ACCEPTED")
        ).all()
        assert {event.sanitized_metadata["reason_code"] for event in audit} == {
            "BEHAVIORAL_REPORT_SCORED", "BEHAVIORAL_REPORT_UNSCORED",
        }
        assert all(set(event.sanitized_metadata) == {"reason_code"} for event in audit)


def test_rejects_missing_wrong_session_and_wrong_owner_credentials(risk_api):
    client, factory = risk_api
    url, headers, report = seed_session(factory)
    same_owner_url, _, _ = seed_session(factory, user_id=report["claimed_user_id"])
    _, _, other = seed_session(factory)
    assert client.post(url, json=report).status_code == 401
    assert client.post(same_owner_url, headers=headers, json=report).status_code == 401
    assert client.post(
        url, headers=headers, json=dict(report, claimed_user_id=other["claimed_user_id"])
    ).status_code == 401
    with factory() as db:
        assert db.scalars(select(BehavioralRiskEvent)).all() == []


@pytest.mark.parametrize(
    ("state", "expires_in"),
    [("AUTH_PENDING", 900), ("REVOKED", 900), ("TRUSTED", -1)],
)
def test_inactive_session_cannot_report(risk_api, state, expires_in):
    client, factory = risk_api
    url, headers, report = seed_session(factory, state=state, expires_in=expires_in)
    assert client.post(url, headers=headers, json=report).status_code == 401


@pytest.mark.parametrize(
    "overrides",
    [
        {"schema_version": 2},
        {"schema_version": True},
        {"sequence": "1"},
        {"quality": "insufficient_data"},
        {"risk_level": None},
        {"profile_id": None},
        {"observed_at": 1_800_000_000},
        {"observed_at": "1800000000"},
        {"observed_at": "2026-12-04T12:00:00"},
        {"raw_text": "unexpected"},
    ],
)
def test_invalid_schema_returns_sanitized_error(risk_api, overrides):
    client, factory = risk_api
    url, headers, report = seed_session(factory)
    response = client.post(url, headers=headers, json=report | overrides)
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"
    assert "unexpected" not in response.text


def test_rejects_duplicate_windows_old_sequences_and_stale_timestamps(risk_api):
    client, factory = risk_api
    url, headers, report = seed_session(factory)
    assert client.post(url, headers=headers, json=dict(report, sequence=3)).status_code == 202
    for changes, status, reason in (
        ({"window_id": str(uuid4()), "sequence": 2}, 409, "OUT_OF_ORDER"),
        ({"sequence": 4}, 409, "DUPLICATE_WINDOW"),
        ({"observed_at": (datetime.now(timezone.utc) - timedelta(minutes=3)).isoformat()}, 422, "STALE_TIMESTAMP"),
        ({"observed_at": (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()}, 422, "STALE_TIMESTAMP"),
    ):
        response = client.post(url, headers=headers, json=report | changes)
        assert response.status_code == status
        assert response.json()["error"]["code"] == reason
    with factory() as db:
        assert len(db.scalars(select(BehavioralRiskEvent)).all()) == 1


def test_concurrent_duplicate_delivery_commits_once(risk_api):
    client, factory = risk_api
    url, headers, report = seed_session(factory)
    with ThreadPoolExecutor(max_workers=2) as workers:
        requests = [workers.submit(client.post, url, headers=headers, json=report) for _ in range(2)]
        assert sorted(request.result().status_code for request in requests) == [202, 409]
    with factory() as db:
        assert len(db.scalars(select(BehavioralRiskEvent)).all()) == 1
        assert len(db.scalars(select(SecurityEvent)).all()) == 1

def test_desktop_sends_completed_windows_to_be11(
    risk_api, tmp_path, monkeypatch
):
    client, factory = risk_api
    url, headers, report = seed_session(factory)
    session_url = url.removesuffix("/behavioral-risk-events")

    session_response = client.get(session_url, headers=headers)
    assert session_response.status_code == 200
    session = session_response.json()

    enrollment = SimpleNamespace(
        paired=True,
        enrolled=True,
        uncertain=False,
        device=object(),
        registration={"user_id": report["claimed_user_id"]},
        slot=object(),
    )
    live = LiveBehaviorSession(
        enrollment,
        client,
        tmp_path / "profiles",
        risk_threshold=2.0,
    )
    live.authority.session = session
    live.authority.token = headers["Authorization"].removeprefix("Bearer ")

    receipts = []
    original_post = client.post

    def capture_post(path, **kwargs):
        response = original_post(path, **kwargs)
        if path == url:
            receipts.append((response.status_code, response.json()))
        return response

    monkeypatch.setattr(client, "post", capture_post)

    window = synthetic_window(3)
    for _ in range(2):
        live.handle("start", {"mode": "enroll", "consent": True})
        result = live.handle("samples", {"samples": window})
        assert result["status"] == "enrollment_recorded"

    assert live.handle("finish")["status"] == "ready"
    assert live.service.profile_id is not None
    assert receipts == []

    live.handle("start", {"mode": "verify", "consent": True})
    partial = live.handle("samples", {"samples": window[:1]})
    assert partial["status"] == "insufficient_data"
    assert receipts == []

    first = live.handle("samples", {"samples": window[1:]})
    second = live.handle("samples", {"samples": window})
    assert first["status"] == second["status"] == "verified"
    assert receipts == [
        (202, {"status": "accepted", "sequence": 1}),
        (202, {"status": "accepted", "sequence": 2}),
    ]

    with factory() as db:
        events = db.scalars(
            select(BehavioralRiskEvent)
            .where(BehavioralRiskEvent.session_id == session["session_id"])
            .order_by(BehavioralRiskEvent.sequence)
        ).all()

        assert [event.sequence for event in events] == [1, 2]
        assert events[0].window_id != events[1].window_id
        assert all(event.profile_id == live.service.profile_id for event in events)
        assert all(event.quality == "scored" for event in events)
        assert all(event.risk_level == "low" for event in events)
        
def test_elevated_risk_marks_session_suspicious_and_preserves_expiry(risk_api):
    client, factory = risk_api
    url, headers, report = seed_session(factory)

    with factory() as db:
        session = db.scalars(select(Session)).one()
        session_id = session.session_id
        original_expiry = session.expires_at

    response = client.post(url, headers=headers, json=report | {"risk_level": "elevated"})
    assert response.status_code == 202, response.text

    with factory() as db:
        session = db.get(Session, session_id)
        assert session.state == "SUSPICIOUS"
        assert session.expires_at == original_expiry
        assert session.last_reauth_at is None

        event = db.scalars(
            select(SecurityEvent).where(
                SecurityEvent.session_id == session_id,
                SecurityEvent.event_type == "SESSION_MARKED_SUSPICIOUS",
            )
        ).one()
        assert event.sanitized_metadata["reason_code"] == "ELEVATED_BEHAVIORAL_RISK"


def test_duplicate_elevated_window_leaves_session_trusted(risk_api):
    client, factory = risk_api
    url, headers, report = seed_session(factory)

    accepted = client.post(url, headers=headers, json=report)
    assert accepted.status_code == 202, accepted.text

    # Keep the accepted window ID but advance the sequence to reach the duplicate check.
    duplicate = report | {"sequence": 2, "risk_level": "elevated"}
    rejected = client.post(url, headers=headers, json=duplicate)
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()["error"]["code"] == "DUPLICATE_WINDOW"

    with factory() as db:
        assert db.scalars(select(Session)).one().state == "TRUSTED"
        stored = db.scalars(select(BehavioralRiskEvent)).one()
        assert (stored.sequence, stored.risk_level) == (1, "low")
        restriction = db.scalar(
            select(SecurityEvent).where(
                SecurityEvent.event_type == "SESSION_MARKED_SUSPICIOUS"
            )
        )
        assert restriction is None

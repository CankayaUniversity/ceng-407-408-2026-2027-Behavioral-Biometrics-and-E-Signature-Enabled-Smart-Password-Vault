from sqlalchemy import select

from services.backend.app.models import AuthChallenge, SecurityEvent, Session
from tests.integration.test_behavioral_risk_api import risk_api, seed_session  # noqa: F401


def step_up_url(url):
    return url.replace("/behavioral-risk-events", "/step-up")


def state_of(factory):
    with factory() as db:
        return db.scalars(select(Session)).one().state


def test_a_trusted_session_is_moved_to_suspicious_and_audited(risk_api):
    client, factory = risk_api
    url, headers, _ = seed_session(factory)
    response = client.post(step_up_url(url), headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["state"] == "SUSPICIOUS"
    assert state_of(factory) == "SUSPICIOUS"
    with factory() as db:
        event = db.scalars(select(SecurityEvent).where(
            SecurityEvent.event_type == "SESSION_STEP_UP_REQUIRED")).one()
        assert event.sanitized_metadata["reason_code"] == "STEP_UP_REQUESTED"
        # It must not count as a behavioral restriction (that starts a cooldown).
        assert db.scalars(select(SecurityEvent).where(
            SecurityEvent.event_type == "SESSION_MARKED_SUSPICIOUS")).first() is None


def test_asking_twice_changes_nothing_more(risk_api):
    client, factory = risk_api
    url, headers, _ = seed_session(factory)
    assert client.post(step_up_url(url), headers=headers).status_code == 200
    assert client.post(step_up_url(url), headers=headers).status_code == 200
    with factory() as db:
        assert len(db.scalars(select(SecurityEvent).where(
            SecurityEvent.event_type == "SESSION_STEP_UP_REQUIRED")).all()) == 1


def test_a_restricted_session_keeps_its_state(risk_api):
    client, factory = risk_api
    url, headers, _ = seed_session(factory, state="REAUTH_REQUIRED")
    assert client.post(step_up_url(url), headers=headers).json()["state"] == "REAUTH_REQUIRED"
    assert state_of(factory) == "REAUTH_REQUIRED"


def test_a_missing_or_wrong_credential_is_rejected(risk_api):
    client, factory = risk_api
    url, headers, _ = seed_session(factory)
    assert client.post(step_up_url(url)).status_code == 401
    assert client.post(step_up_url(url), headers={"Authorization": "Bearer nope"}).status_code == 401
    assert state_of(factory) == "TRUSTED"


def test_a_revoked_or_expired_session_cannot_be_stepped_up(risk_api):
    client, factory = risk_api
    url, headers, _ = seed_session(factory, state="REVOKED")
    assert client.post(step_up_url(url), headers=headers).status_code == 401
    url, headers, _ = seed_session(factory, expires_in=-5)
    assert client.post(step_up_url(url), headers=headers).status_code == 401


def test_the_session_can_no_longer_report_trusted_state_after_step_up(risk_api):
    client, factory = risk_api
    url, headers, report = seed_session(factory)
    client.post(step_up_url(url), headers=headers)
    # Risk reports are still accepted in SUSPICIOUS, but never put it back to TRUSTED.
    assert client.post(url, headers=headers, json=report).status_code == 202
    assert state_of(factory) == "SUSPICIOUS"

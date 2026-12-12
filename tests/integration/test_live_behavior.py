"""Real signed device login + session authorization + behavioral runtime."""
from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest

from apps.desktop.services.enrollment_worker import EnrollmentWorker
from apps.desktop.services.live_behavior import LiveBehaviorSession
from tests.integration.test_desktop_enrollment import enrollment_api, INPUT
from packages.behavioral_ai.realtime.playback import synthetic_window
from services.backend.app.api import sessions
from services.backend.app.models import AuthChallenge, Session


@pytest.fixture
def live(enrollment_api, tmp_path, monkeypatch):
    client, factory = enrollment_api
    monkeypatch.setattr(sessions, "SessionLocal", factory)
    worker = EnrollmentWorker(client)
    assert worker.register(INPUT)["error"] is None
    assert worker.complete()["error"] is None
    instance = LiveBehaviorSession(worker, client, tmp_path / "profiles")
    yield instance, factory
    instance.logout()


def sign_in(instance):
    result = instance.handle("login", {"scanSuccess": True})
    assert result["authenticated"] and not result["capture_active"]
    assert instance.session["state"] == "TRUSTED"


def enroll(instance):
    for index in (1, 2):
        start = instance.handle("start", {"mode": "enroll", "consent": True})
        assert start["capture_active"]
        result = instance.handle("samples", {"samples": synthetic_window(index)})
        assert result["status"] == "enrollment_recorded" and not result["capture_active"]
    assert instance.handle("finish")["model_ready"]


def test_signed_login_enrollment_holdout_and_private_credentials(live):
    instance, _ = live
    assert instance.handle("start", {"mode": "enroll", "consent": True})["status"] == "session_required"
    assert not instance.handle("login", {"scanSuccess": False})["authenticated"]
    sign_in(instance)
    assert instance.handle("start", {"mode": "verify", "consent": True})["status"] == "model_not_ready"
    assert instance.handle("start", {"mode": "enroll", "consent": False})["status"] == "consent_required"
    enroll(instance)
    instance.handle("start", {"mode": "verify", "consent": True, "user_id": "attacker"})
    result = instance.handle("samples", {"samples": synthetic_window(3)})
    assert result["verification"]["reason"] == "match"
    assert result["source"] == "scoped-input"
    assert instance.service.user == instance.enrollment.registration["user_id"]
    for secret in (instance.token, instance.session["session_id"], instance.session["user_id"], "access_token", "dwell_ms"):
        assert secret not in json.dumps(result)


@pytest.mark.parametrize("restriction", ["REVOKED", "EXPIRED", "SUSPICIOUS", "REAUTH_REQUIRED"])
def test_restricted_session_stops_input_and_drops_pending_enrollment(live, restriction):
    instance, factory = live
    sign_in(instance)
    original_token = instance.token
    session_id = instance.session["session_id"]
    instance.handle("start", {"mode": "enroll", "consent": True})
    instance.handle("samples", {"samples": synthetic_window(1)[:50]})
    with factory.begin() as db:
        session = db.get(Session, session_id)
        if restriction == "EXPIRED":
            session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        else:
            session.state = restriction
    result = instance.handle("samples", {"samples": synthetic_window(1)[50:]})
    assert result["status"] == "session_required"
    assert not result["authenticated"] and not result["capture_active"]
    assert not instance.service.samples and not instance.service.vectors
    assert instance.service.user is None
    if restriction in {"SUSPICIOUS", "REAUTH_REQUIRED"}:
        assert original_token is not None
        assert instance.token == original_token
        assert original_token not in json.dumps(result)
        assert instance.session["session_id"] == session_id
        assert instance.authorized() is False
        assert instance.handle("logout")["status"] == "stopped"
        with factory() as db:
            assert db.get(Session, session_id).state == "REVOKED"
    assert instance.token is None


def test_device_reauthentication_keeps_session_and_rejects_replaced_attempt(live):
    instance, factory = live
    sign_in(instance)
    authority = instance.authority
    session_id, expiry = authority.session["session_id"], authority.session["expires_at"]
    with factory.begin() as db:
        db.get(Session, session_id).state = "SUSPICIOUS"

    assert authority.status()["state"] == "SUSPICIOUS"
    first = authority.reauth_begin()
    assert set(first) == {"attemptId", "expiresAt"}
    authority.reauth_cancel()
    assert authority.reauth_verify(first["attemptId"]) == {"result": "failed"}
    second = authority.reauth_begin()
    assert second["attemptId"] != first["attemptId"]
    assert authority.reauth_verify(first["attemptId"]) == {"result": "failed"}
    assert authority.reauth_verify(second["attemptId"]) == {"result": "verified"}
    assert authority.status()["authenticated"]
    assert authority.session["session_id"] == session_id
    assert authority.session["expires_at"] == expiry
    assert not instance.service.active
    assert authority.reauth_verify(second["attemptId"]) == {"result": "failed"}

    # An abandoned verification that already committed must lose authorization.
    assert authority.reauth_cancel()["state"] == "SIGNED_OUT"
    with factory() as db:
        assert db.get(Session, session_id).state == "REVOKED"


def test_device_reauthentication_fails_closed_when_verification_transport_is_unavailable(live, monkeypatch):
    instance, factory = live
    sign_in(instance)
    authority = instance.authority
    session_id = authority.session["session_id"]
    with factory.begin() as db:
        db.get(Session, session_id).state = "SUSPICIOUS"

    challenge = authority.reauth_begin()
    original_post = authority.client.post

    def post(path, **kwargs):
        if path == "/v1/auth/verify":
            raise httpx.ConnectError("synthetic transport outage")
        return original_post(path, **kwargs)

    monkeypatch.setattr(authority.client, "post", post)
    assert authority.reauth_verify(challenge["attemptId"]) == {"result": "unavailable"}
    assert authority.token is None
    assert not authority.authorized()
    assert authority.status()["state"] == "SIGNED_OUT"
    with factory() as db:
        assert db.get(Session, session_id).state == "REVOKED"


def test_logout_revokes_backend_and_profile_reload_delete(live):
    instance, factory = live
    sign_in(instance)
    enroll(instance)
    user, sid = instance.service.user, instance.session["session_id"]
    assert instance.handle("logout")["status"] == "stopped"
    with factory() as db:
        assert db.get(Session, sid).state == "REVOKED"
    assert instance.token is None and instance.service.user is None
    sign_in(instance)
    assert instance.service.profile is not None
    assert instance.handle("delete")["status"] == "deleted"
    assert not instance.service.store.path(user).exists()
    assert instance.handle("start", {"mode": "verify", "consent": True})["status"] == "model_not_ready"


def test_backend_loss_fails_closed_even_with_a_loaded_profile(live):
    instance, _ = live
    sign_in(instance)
    enroll(instance)
    instance.handle("start", {"mode": "verify", "consent": True})
    class Offline:
        def get(self, *args, **kwargs):
            raise httpx.ConnectError("sensitive backend detail")
    original = instance.client
    instance.client = Offline()
    result = instance.handle("samples", {"samples": synthetic_window(3)})
    instance.client = original
    assert result["status"] == "session_required"
    assert result["verification"] is None and not result["capture_active"]
    assert "sensitive" not in json.dumps(result)


def test_profile_deletion_and_pause_drop_partial_windows(live):
    instance, _ = live
    sign_in(instance)
    instance.handle("start", {"mode": "enroll", "consent": True})
    instance.handle("samples", {"samples": synthetic_window(1)[:99]})
    instance.handle("pause")
    instance.handle("start", {"mode": "enroll", "consent": True})
    result = instance.handle("samples", {"samples": synthetic_window(2)[:1]})
    assert result["buffered_samples"] == 1 and not instance.service.vectors
    instance.handle("delete")
    assert not instance.service.samples and not instance.service.active
    result = instance.handle("samples", {"samples": synthetic_window(3)})
    assert result["status"] == "paused" and result["verification"] is None


@pytest.mark.parametrize("invalid", [
    [], ["right_index"], ["right_ring", "right_middle", "right_index"],
    ["right_index"] * 3, None,
])
def test_simulated_sequence_requires_fresh_complete_order(enrollment_api, tmp_path, monkeypatch, invalid):
    client, factory = enrollment_api
    monkeypatch.setattr(sessions, "SessionLocal", factory)
    worker = EnrollmentWorker(client)
    assert worker.register(INPUT | {"threeFinger": True})["error"] is None
    assert worker.complete()["error"] is None
    restored = EnrollmentWorker(client)
    identity = worker.export_device_identity()["identity"]
    assert restored.restore_device_identity(identity)["error"] is None
    instance = LiveBehaviorSession(restored, client, tmp_path / "profiles")
    order = ["right_index", "right_middle", "right_ring"]
    try:
        sign_in(instance)
        authority = instance.authority
        with factory.begin() as db:
            db.get(Session, authority.session["session_id"]).state = "SUSPICIOUS"
        first = authority.reauth_begin()
        assert first["threeFinger"] is True
        assert authority.reauth_verify(first["attemptId"], invalid)["result"] == "failed"
        expired = authority.reauth_begin()
        challenge_id = authority.reauth_context.active.challenge.challenge_id
        with factory.begin() as db:
            db.get(AuthChallenge, challenge_id).expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)
        assert authority.reauth_verify(expired["attemptId"], order)["result"] == "expired"
        assert not authority.status()["authenticated"]
        second = authority.reauth_begin()
        assert authority.reauth_verify(first["attemptId"], order)["result"] == "failed"
        assert authority.reauth_verify(second["attemptId"], order)["result"] == "verified"
        assert authority.reauth_verify(second["attemptId"], order)["result"] == "failed"
    finally:
        instance.logout()

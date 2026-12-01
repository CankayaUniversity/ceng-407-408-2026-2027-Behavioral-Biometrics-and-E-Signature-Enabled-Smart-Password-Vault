"""APP-03: real challenge/signature/session flow, never renderer authority."""
from dataclasses import replace, asdict
from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest

from tests.integration.test_live_behavior import live, enrollment_api
from services.backend.app.models import Session


def test_pending_trusted_logout_and_coherent_device(live):
    behavior, factory = live
    auth = behavior.authority
    key = behavior.enrollment.device.export_public_key()
    assert auth.begin()["state"] == "AUTH_PENDING"
    assert auth.session is None and auth.token is None
    pending = auth.pending_session_id
    challenge = auth.challenge
    encoded = json.dumps(auth.snapshot())
    for secret in (pending, challenge.challenge_id, challenge.user_id, challenge.nonce):
        assert secret not in encoded
    assert auth.complete(True)["state"] == "TRUSTED"
    assert auth.status()["authenticated"]
    assert behavior.enrollment.device.export_public_key() == key
    assert auth.session["session_id"] == pending
    token = auth.token
    assert token not in json.dumps(auth.snapshot())
    auth.logout()
    with factory() as db:
        assert db.get(Session, pending).state == "REVOKED"
    assert not auth.status()["authenticated"]


def test_failed_scan_consumes_attempt_and_retry_requires_new_challenge(live):
    behavior, _ = live
    auth = behavior.authority
    auth.begin()
    old = auth.challenge.challenge_id
    result = auth.complete(False)
    assert result["state"] == "FAILED" and result["reason"] == "SCAN_REJECTED"
    assert auth.complete(True)["reason"] == "NO_PENDING_LOGIN"
    assert auth.begin()["state"] == "AUTH_PENDING"
    assert auth.challenge.challenge_id != old
    assert auth.complete(True)["authenticated"]


def test_expired_pending_attempt_cannot_promote_backend_session(live):
    behavior, factory = live
    auth = behavior.authority
    auth.begin()
    pending = auth.pending_session_id
    expired = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    auth.challenge = replace(auth.challenge, expires_at=expired)
    auth.expires_at = expired
    result = auth.complete(True)
    assert result["state"] == "EXPIRED" and not result["authenticated"]
    with factory() as db:
        assert db.get(Session, pending).state == "AUTH_PENDING"


def test_backend_replay_rejected_and_no_credential_exposed(live):
    behavior, _ = live
    auth = behavior.authority
    auth.begin()
    signed = behavior.enrollment.sign_login_challenge(auth.challenge, scan_success=True)
    # Consume this exact challenge through the real backend before completion.
    assert auth.client.post("/v1/auth/verify", json=asdict(signed)).status_code == 200
    result = auth.complete(True)
    assert result["state"] == "FAILED" and result["reason"] == "REPLAY_REJECTED"
    assert auth.token is None and not result["authenticated"]


@pytest.mark.parametrize("field,value", [("device_id", "wrong-device"), ("user_id", "wrong-owner"), ("version", True)])
def test_wrong_challenge_context_never_reaches_signing(live, field, value):
    behavior, _ = live
    auth = behavior.authority
    client = auth.client
    class Tampered:
        def post(self, path, **kwargs):
            response = client.post(path, **kwargs)
            data = response.json()
            data["challenge"][field] = value
            return httpx.Response(response.status_code, json=data)
    auth.client = Tampered()
    result = auth.begin()
    auth.client = client
    assert result["state"] == "FAILED" and auth.challenge is None
    assert not result["authenticated"]


def test_wrong_owner_in_success_response_and_late_success_are_not_trusted(live):
    behavior, _ = live
    auth = behavior.authority
    client = auth.client
    auth.begin()
    class Tampered:
        def post(self, path, **kwargs):
            response = client.post(path, **kwargs)
            data = response.json()
            if path == "/v1/auth/verify":
                data["session"]["user_id"] = "wrong-owner"
            return httpx.Response(response.status_code, json=data)
    auth.client = Tampered()
    result = auth.complete(True)
    auth.client = client
    assert result["state"] == "FAILED" and auth.token is None
    assert result["reason"] == "INVALID_LOGIN_RESPONSE"
    auth.begin()
    auth.logout()
    assert auth.complete(True)["reason"] == "NO_PENDING_LOGIN"


def test_backend_loss_and_cancel_never_restore_trusted_state(live):
    behavior, _ = live
    auth = behavior.authority
    client = auth.client
    class Offline:
        def post(self, *_args, **_kwargs):
            raise httpx.ConnectError("private connection info")
    auth.client = Offline()
    result = auth.begin()
    auth.client = client
    assert result["state"] == "UNAVAILABLE" and not result["authenticated"]
    assert "private" not in json.dumps(result)
    auth.begin()
    auth.logout()
    assert auth.challenge is None and auth.token is None
    assert auth.snapshot()["state"] == "SIGNED_OUT"


@pytest.mark.parametrize("status,state", [(401, "FAILED"), (503, "UNAVAILABLE")])
def test_status_http_failure_does_not_invent_revocation_or_keep_credentials(live, status, state):
    behavior, _ = live
    auth = behavior.authority
    assert auth.login(True)["authenticated"]
    client = auth.client
    class Rejected:
        def get(self, *_args, **_kwargs):
            return httpx.Response(status, json={"error": {"code": "UNAUTHORIZED"}})
    auth.client = Rejected()
    result = auth.status()
    auth.client = client
    assert result["state"] == state and not result["authenticated"]
    assert auth.token is None

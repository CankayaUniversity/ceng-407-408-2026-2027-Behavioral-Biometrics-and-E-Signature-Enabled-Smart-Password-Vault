"""DEV-14/15. Only in-process FastAPI, temporary SQLite and synthetic devices."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from threading import Barrier

import httpx
import pytest

from apps.desktop.services.desktop_session import DesktopSession
from packages.device_protocol.simulator.mock_device import MockFingerprintDevice
from packages.security.vault.lifecycle import AuthorizedVault, SessionNotAuthorized, VaultState
from packages.security.vault.service import VaultService
from packages.security.vault.storage import JsonVaultStorage
from services.backend.app.models import AuthChallenge, Session
from tests.integration.test_live_behavior import enrollment_api, live


@pytest.fixture
def vault(live, tmp_path):
    behavior, _ = live
    service = VaultService(JsonVaultStorage(tmp_path / "synthetic.json"))
    gate = AuthorizedVault(service, behavior.authorized, vault_exists=False)
    yield gate
    gate.shutdown()


def denied(vault):
    with pytest.raises(SessionNotAuthorized):
        vault.list_credentials()


def issue(auth, factory, purpose):
    if purpose == "login":
        assert auth.begin()["state"] == "AUTH_PENDING"
        return auth.pending_session_id, auth.challenge, {}
    assert auth.login(True)["authenticated"]
    sid = auth.session["session_id"]
    with factory.begin() as db:
        db.get(Session, sid).state = "SUSPICIOUS"
    assert "attemptId" in auth.reauth_begin()
    return sid, auth.reauth_context.active.challenge, {"Authorization": f"Bearer {auth.token}"}


@pytest.mark.parametrize("purpose", ["login", "reauthentication"])
@pytest.mark.parametrize("case,status,code", [
    ("forged_success", 401, "INVALID_SIGNATURE"),
    ("unsigned", 422, "VALIDATION_ERROR"),
    ("wrong_key", 401, "INVALID_SIGNATURE"),
    ("wrong_device", 401, "DEVICE_MISMATCH"),
    ("wrong_purpose", 401, "REQUEST_MISMATCH"),
    ("expired", 401, "EXPIRED_CHALLENGE"),
    ("failed_scan", 401, "VERIFICATION_FAILED"),
])
def test_rejected_proof(live, vault, purpose, case, status, code):
    behavior, factory = live
    auth, worker = behavior.authority, behavior.enrollment
    sid, challenge, headers = issue(auth, factory, purpose)
    device = worker.device
    if case == "wrong_key":
        device = MockFingerprintDevice(device.device_id)
        device.enroll(challenge.user_id)
        device.enroll_finger(challenge.user_id, worker.slot)
    proof = asdict(device.respond_to_challenge(
        challenge, worker.slot, scan_success=case not in {"failed_scan", "forged_success"}
    ))
    if case == "forged_success":
        assert proof["payload"]["verified"] is False
        proof["payload"]["verified"] = True
    elif case == "unsigned":
        del proof["signature"]
    elif case == "wrong_device":
        proof["device_id"] = "other-simulator"
    elif case == "wrong_purpose":
        proof["payload"]["purpose"] = "login" if headers else "reauthentication"
    elif case == "expired":
        with factory.begin() as db:
            db.get(AuthChallenge, challenge.challenge_id).expires_at = (
                datetime.now(timezone.utc) - timedelta(seconds=1)
            )
    response = auth.client.post("/v1/auth/verify", json=proof, headers=headers)
    assert response.status_code == status
    assert response.json()["error"]["code"] == code
    assert "access_token" not in response.json()
    with factory() as db:
        session = db.get(Session, sid)
        assert session.state == ("REAUTH_REQUIRED" if headers else "AUTH_PENDING")
        assert session.last_reauth_at is None
        if not headers:
            assert session.access_token_hash is None
    denied(vault)


@pytest.mark.parametrize("purpose", ["login", "reauthentication"])
def test_concurrent_duplicate_and_replay(live, vault, purpose):
    behavior, factory = live
    auth, worker = behavior.authority, behavior.enrollment
    sid, challenge, headers = issue(auth, factory, purpose)
    proof = asdict(worker.device.respond_to_challenge(challenge, worker.slot, scan_success=True))
    barrier = Barrier(2, timeout=5)

    def submit():
        barrier.wait()
        return auth.client.post("/v1/auth/verify", json=proof, headers=headers)

    with ThreadPoolExecutor(max_workers=2) as pool:
        futures = [pool.submit(submit) for _ in range(2)]
        accepted, rejected = sorted((f.result() for f in futures), key=lambda r: r.status_code)
    assert accepted.status_code == 200
    assert accepted.json()["session"]["session_id"] == sid
    assert accepted.json()["session"]["state"] == "TRUSTED"
    replay = auth.client.post("/v1/auth/verify", json=proof, headers=headers)
    for error in (rejected, replay):
        assert error.status_code == 409
        assert error.json()["error"]["code"] in {"VERIFICATION_CONFLICT", "REPLAY_DETECTED"}
        assert "access_token" not in error.json()
    # Direct API success was never handed to the desktop authority.
    denied(vault)


def test_replaced_attempt_and_fresh_control(live, vault):
    behavior, factory = live
    auth, worker = behavior.authority, behavior.enrollment
    sid, old, headers = issue(auth, factory, "reauthentication")
    proof = asdict(worker.device.respond_to_challenge(old, worker.slot, scan_success=True))
    fresh = auth.reauth_begin()["attemptId"]
    assert auth.reauth_context.active.challenge.challenge_id != old.challenge_id
    assert auth.client.post("/v1/auth/verify", json=proof, headers=headers).status_code == 409
    assert auth.status()["state"] == "REAUTH_REQUIRED"
    denied(vault)
    assert auth.reauth_verify(fresh)["result"] == "verified"
    assert auth.session["session_id"] == sid
    assert vault.protected_status() == VaultState.NOT_CREATED


@pytest.mark.parametrize("purpose", ["login", "reauthentication"])
def test_disconnect_requires_fresh_login(live, vault, purpose):
    behavior, factory = live
    auth, worker = behavior.authority, behavior.enrollment
    sid, challenge, _ = issue(auth, factory, purpose)
    handle = auth.reauth_handle
    device, worker.device = worker.device, None
    if handle:
        assert auth.reauth_verify(handle)["result"] == "unavailable"
    else:
        assert auth.complete(True)["reason"] == "DEVICE_UNAVAILABLE"
    assert auth.status()["reason"] == "DEVICE_UNAVAILABLE"
    assert auth.token is auth.challenge is auth.session is auth.reauth_handle is None
    worker.device = device
    if handle:
        assert auth.reauth_verify(handle)["result"] == "failed"
    else:
        assert auth.complete(True)["reason"] == "NO_PENDING_LOGIN"
    denied(vault)
    with factory() as db:
        assert db.get(Session, sid).state == ("REAUTH_REQUIRED" if handle else "AUTH_PENDING")
    assert auth.begin()["state"] == "AUTH_PENDING"
    assert auth.challenge.challenge_id != challenge.challenge_id
    assert auth.complete(True)["authenticated"]
    assert auth.session["session_id"] != sid


def test_device_loss_locks_open_vault(live, vault):
    behavior, _ = live
    auth, worker = behavior.authority, behavior.enrollment
    assert auth.login(True)["authenticated"]
    vault.create_vault("demo-master-only")
    vault.unlock_vault("demo-master-only")
    assert vault.protected_status() == VaultState.UNLOCKED
    device, worker.device = worker.device, None
    denied(vault)
    assert auth.token is None
    worker.device = device
    denied(vault)
    assert auth.login(True)["authenticated"]
    assert vault.protected_status() == VaultState.LOCKED


@pytest.mark.parametrize("fault,reason", [
    ("timeout", "OUTCOME_UNKNOWN"),
    ("malformed", "INVALID_LOGIN_RESPONSE"),
    ("server_error", "OUTCOME_UNKNOWN"),
])
def test_verify_error_does_not_retry(live, vault, monkeypatch, fault, reason):
    behavior, _ = live
    auth = behavior.authority
    assert auth.begin()["state"] == "AUTH_PENDING"
    post = auth.client.post
    calls = []

    def interrupted(path, **kwargs):
        calls.append(path)
        if fault == "timeout":
            assert post(path, **kwargs).status_code == 200
            raise httpx.ReadTimeout("synthetic private detail")
        return httpx.Response(503 if fault == "server_error" else 401, json={"error": None})

    with monkeypatch.context() as patch:
        patch.setattr(auth.client, "post", interrupted)
        reply = auth.complete(True)
        assert reply["reason"] == reason
        assert "synthetic private detail" not in str(reply)
        assert auth.token is auth.challenge is auth.session is None
        assert auth.complete(True)["reason"] == "NO_PENDING_LOGIN"
        assert calls == ["/v1/auth/verify"]
        denied(vault)
    assert auth.login(True)["authenticated"]


def test_lost_reauth_reply_revokes_without_resubmission(live, vault, monkeypatch):
    behavior, factory = live
    auth = behavior.authority
    sid, _, _ = issue(auth, factory, "reauthentication")
    handle, post = auth.reauth_handle, auth.client.post
    calls = []

    def lose_reply(path, **kwargs):
        calls.append(path)
        response = post(path, **kwargs)
        if path == "/v1/auth/verify":
            assert response.status_code == 200
            raise httpx.ReadTimeout("lost reply")
        return response

    with monkeypatch.context() as patch:
        patch.setattr(auth.client, "post", lose_reply)
        assert auth.reauth_verify(handle)["result"] == "unavailable"
        assert auth.reauth_verify(handle)["result"] == "failed"
    assert calls == ["/v1/auth/verify", f"/v1/sessions/{sid}/revoke"]
    assert auth.token is auth.session is None
    with factory() as db:
        assert db.get(Session, sid).state == "REVOKED"
    denied(vault)


def test_other_session_cannot_authorize_recovery(live, vault):
    behavior, factory = live
    auth, worker = behavior.authority, behavior.enrollment
    sid, challenge, headers = issue(auth, factory, "reauthentication")
    proof = asdict(worker.device.respond_to_challenge(challenge, worker.slot, scan_success=True))

    other = DesktopSession(worker, auth.client)
    try:
        assert other.login(True)["authenticated"]
        assert other.session["session_id"] != sid
        wrong = {"Authorization": f"Bearer {other.token}"}
        for supplied in ({}, wrong):
            response = auth.client.post("/v1/auth/verify", json=proof, headers=supplied)
            assert response.status_code == 401
            assert "access_token" not in response.json()
            assert auth.status()["state"] == "REAUTH_REQUIRED"
            denied(vault)
        assert auth.client.post("/v1/auth/verify", json=proof, headers=headers).status_code == 200
        denied(vault)
    finally:
        other.logout()

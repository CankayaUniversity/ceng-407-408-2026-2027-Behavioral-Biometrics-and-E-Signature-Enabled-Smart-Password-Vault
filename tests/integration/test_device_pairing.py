from base64 import urlsafe_b64encode
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from apps.desktop.services.desktop_session import DesktopSession
from packages.device_protocol.fingerprint.models import FingerSlot
from packages.device_protocol.protocol.challenge import AuthenticationChallenge
from packages.device_protocol.simulator.mock_device import MockFingerprintDevice
from services.backend.app import main as backend
from services.backend.app.api import challenges, devices, users, verification
from services.backend.app.database.base import Base
from services.backend.app.models import AuthChallenge, PairingCode, Session
from services.backend.app.api import sessions
from services.backend.app.session_service import (
    get_session_for_user,
    revoke_session_for_user,
)
from hashlib import sha256
from secrets import token_urlsafe
from sqlalchemy import select
from services.backend.app.models.security_event import SecurityEvent

@pytest.fixture
def pairing_api(tmp_path, monkeypatch):
    database = tmp_path / "pairing-test.db"
    engine = create_engine(f"sqlite:///{database.as_posix()}")
    session_factory = sessionmaker(bind=engine)
    Base.metadata.create_all(bind=engine)

    monkeypatch.setattr(backend, "engine", engine)
    monkeypatch.setattr(users, "SessionLocal", session_factory)
    monkeypatch.setattr(devices, "SessionLocal", session_factory)
    monkeypatch.setattr(challenges, "SessionLocal", session_factory)
    monkeypatch.setattr(verification, "SessionLocal", session_factory)
    monkeypatch.setattr(sessions, "SessionLocal", session_factory)

    with TestClient(backend.app) as client:
        yield client, session_factory


def register_user(client):
    response = client.post("/v1/users", json={"display_name": "Pairing Test"})
    assert response.status_code == 201
    return response.json()


def pair_device(client, registration, *, user_id=None, device_id=None):
    key = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    public_key = urlsafe_b64encode(key).decode("ascii").rstrip("=")

    return client.post(
        "/v1/devices/pair",
        headers={"Authorization": f"Bearer {registration['pairing_code']}"},
        json={
            "user_id": user_id or registration["user_id"],
            "device_id": device_id or str(uuid4()),
            "public_key": public_key,
        },
    )


def assert_unauthorized(response):
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "UNAUTHORIZED"
    assert response.headers["WWW-Authenticate"] == "Bearer"


def test_pairing_code_can_only_be_used_once(pairing_api):
    client, session_factory = pairing_api
    registration = register_user(client)

    first = pair_device(client, registration)

    assert first.status_code == 201
    assert first.json()["pairing_status"] == "PENDING"
    assert first.json()["user_id"] == registration["user_id"]
    assert_unauthorized(pair_device(client, registration))

    with session_factory() as db:
        success = db.scalars(
            select(SecurityEvent).where(
                SecurityEvent.event_type == "DEVICE_PAIRING_SUCCEEDED"
            )
        ).one()
        assert success.sanitized_metadata == {
            "reason_code": "PAIRING_CODE_ACCEPTED",
            "actor_user_id": registration["user_id"],
            "device_id": first.json()["device_id"],
        }

        rejection = db.scalars(
            select(SecurityEvent).where(
                SecurityEvent.event_type == "DEVICE_PAIRING_REJECTED"
            )
        ).one()
        assert rejection.session_id is None
        assert rejection.sanitized_metadata == {
            "reason_code": "PAIRING_CODE_REJECTED",
        }

def test_expired_pairing_code_is_rejected(pairing_api):
    client, session_factory = pairing_api
    registration = register_user(client)

    with session_factory.begin() as db:
        code = db.get(PairingCode, registration["user_id"])
        assert code is not None
        code.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    assert_unauthorized(pair_device(client, registration))


def test_pairing_code_cannot_be_used_for_another_user(pairing_api):
    client, _ = pairing_api
    owner = register_user(client)
    other_user = register_user(client)

    response = pair_device(client, owner, user_id=other_user["user_id"])

    assert_unauthorized(response)
    assert pair_device(client, owner).status_code == 201


def test_duplicate_device_does_not_consume_pairing_code(pairing_api):
    client, _ = pairing_api
    first_user = register_user(client)
    second_user = register_user(client)
    device_id = str(uuid4())

    assert pair_device(client, first_user, device_id=device_id).status_code == 201

    duplicate = pair_device(client, second_user, device_id=device_id)

    assert duplicate.status_code == 409
    assert duplicate.json()["error"]["code"] == "DEVICE_ALREADY_REGISTERED"
    assert pair_device(client, second_user).status_code == 201

def test_login_challenge_is_saved_with_pending_session(pairing_api):
    client, session_factory = pairing_api
    owner = register_user(client)
    pairing = pair_device(client, owner)
    assert pairing.status_code == 201
    device_id = pairing.json()["device_id"]

    response = client.post(
        "/v1/auth/challenges",
        json={
            "user_id": owner["user_id"],
            "device_id": device_id,
            "purpose": "login",
        },
    )

    assert response.status_code == 201
    body = response.json()
    challenge = body["challenge"]

    with session_factory() as db:
        session = db.get(Session, body["session_id"])
        saved = db.get(AuthChallenge, challenge["challenge_id"])

        assert session is not None
        assert session.user_id == owner["user_id"]
        assert session.state == "AUTH_PENDING"

        assert saved is not None
        assert saved.session_id == session.session_id
        assert saved.user_id == owner["user_id"]
        assert saved.device_id == device_id
        assert saved.protocol_version == challenge["version"] == 1
        assert saved.request_id == challenge["request_id"]
        assert saved.nonce == challenge["nonce"]
        assert saved.purpose == "login"
        assert saved.consumed_at is None
        assert saved.expires_at == datetime.fromisoformat(challenge["expires_at"])
        assert saved.expires_at < session.expires_at


def test_login_challenge_rejects_device_owned_by_another_user(pairing_api):
    client, _ = pairing_api
    owner = register_user(client)
    other_user = register_user(client)
    pairing = pair_device(client, owner)
    assert pairing.status_code == 201

    response = client.post(
        "/v1/auth/challenges",
        json={
            "user_id": other_user["user_id"],
            "device_id": pairing.json()["device_id"],
            "purpose": "login",
        },
    )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "FORBIDDEN"

@pytest.fixture
def pending_login(pairing_api):
    client, session_factory = pairing_api
    owner_id = register_user(client)["user_id"]
    registration = register_user(client)
    pairing = pair_device(client, registration)
    assert pairing.status_code == 201

    response = client.post(
        "/v1/auth/challenges",
        json={
            "user_id": registration["user_id"],
            "device_id": pairing.json()["device_id"],
            "purpose": "login",
        },
    )
    assert response.status_code == 201
    body = response.json()

    return (
        session_factory,
        registration["user_id"],
        owner_id,
        body["session_id"],
        body["challenge"]["challenge_id"],
    )


def test_expiration_takes_priority_over_revocation(pending_login):
    session_factory, owner_id, _, session_id, challenge_id = pending_login

    with session_factory.begin() as db:
        session = db.get(Session, session_id)
        assert session is not None
        session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    with session_factory.begin() as db:
        session = revoke_session_for_user(
            db, session_id=session_id, owner_id=owner_id
        )
        assert session is not None
        assert session.state == "EXPIRED"
        assert session.revoked_at is None

    with session_factory() as db:
        challenge = db.get(AuthChallenge, challenge_id)
        assert challenge is not None
        assert challenge.consumed_at is not None
        event = db.scalars(
            select(SecurityEvent).where(
                SecurityEvent.session_id == session_id,
                SecurityEvent.event_type == "SESSION_EXPIRED",
            )
        ).one()
        assert event.sanitized_metadata == {
            "reason_code": "SESSION_DEADLINE_REACHED",
        }


def test_repeated_revocation_preserves_original_timestamp(pending_login):
    session_factory, owner_id, _, session_id, challenge_id = pending_login

    with session_factory.begin() as db:
        session = revoke_session_for_user(
            db, session_id=session_id, owner_id=owner_id
        )
        assert session is not None
        assert session.state == "REVOKED"
        first_revoked_at = session.revoked_at
        assert first_revoked_at is not None

    with session_factory.begin() as db:
        session = revoke_session_for_user(
            db, session_id=session_id, owner_id=owner_id
        )
        assert session is not None
        assert session.state == "REVOKED"
        assert session.revoked_at == first_revoked_at

        challenge = db.get(AuthChallenge, challenge_id)
        assert challenge is not None
        assert challenge.consumed_at == first_revoked_at

        event = db.scalars(
            select(SecurityEvent).where(
                SecurityEvent.session_id == session_id,
                SecurityEvent.event_type == "SESSION_REVOKED",
            )
        ).one()
        assert event.sanitized_metadata == {
            "reason_code": "OWNER_REVOKED_SESSION",
            "actor_user_id": owner_id,
        }


def test_other_user_cannot_read_or_revoke_session(pending_login):
    session_factory, _, other_user_id, session_id, challenge_id = pending_login

    with session_factory.begin() as db:
        assert get_session_for_user(
            db, session_id=session_id, owner_id=other_user_id
        ) is None
        assert revoke_session_for_user(
            db, session_id=session_id, owner_id=other_user_id
        ) is None

    with session_factory() as db:
        session = db.get(Session, session_id)
        challenge = db.get(AuthChallenge, challenge_id)
        assert session is not None
        assert session.state == "AUTH_PENDING"
        assert session.revoked_at is None
        assert challenge is not None
        assert challenge.consumed_at is None

@pytest.fixture
def signed_login_with_device(pairing_api):
    client, session_factory = pairing_api
    registration = register_user(client)
    user_id = registration["user_id"]

    device = MockFingerprintDevice(str(uuid4()))
    device.enroll(user_id)
    device.enroll_finger(user_id, FingerSlot.RIGHT_INDEX)

    public_key = (
        urlsafe_b64encode(device.export_public_key()).decode("ascii").rstrip("=")
    )
    pairing = client.post(
        "/v1/devices/pair",
        headers={"Authorization": f"Bearer {registration['pairing_code']}"},
        json={
            "user_id": user_id,
            "device_id": device.device_id,
            "public_key": public_key,
        },
    )
    assert pairing.status_code == 201

    issuance = client.post(
        "/v1/auth/challenges",
        json={
            "user_id": user_id,
            "device_id": device.device_id,
            "purpose": "login",
        },
    )
    assert issuance.status_code == 201
    body = issuance.json()

    challenge = AuthenticationChallenge(**body["challenge"])
    signed_response = device.respond_to_challenge(
        challenge, FingerSlot.RIGHT_INDEX, scan_success=True
    )

    return client, session_factory, body["session_id"], asdict(signed_response), device


@pytest.fixture
def signed_login(signed_login_with_device):
    client, factory, session_id, proof, _ = signed_login_with_device
    return client, factory, session_id, proof


def test_signed_login_succeeds_only_once(signed_login):
    client, session_factory, session_id, signed_response = signed_login

    response = client.post("/v1/auth/verify", json=signed_response)

    assert response.status_code == 200
    assert response.json()["session"]["session_id"] == session_id
    assert response.json()["session"]["state"] == "TRUSTED"

    repeated = client.post("/v1/auth/verify", json=signed_response)

    assert repeated.status_code == 409
    assert repeated.json()["error"]["code"] == "REPLAY_DETECTED"

    with session_factory() as db:
        challenge = db.get(AuthChallenge, signed_response["challenge_id"])
        assert challenge is not None
        assert challenge.consumed_at is not None
        event = db.scalars(
            select(SecurityEvent).where(
                SecurityEvent.session_id == session_id,
                SecurityEvent.event_type == "DEVICE_VERIFICATION_SUCCEEDED",
            )
        ).one()

        assert event.severity == "INFO"
        assert event.sanitized_metadata == {
            "reason_code": "SIGNED_LOGIN_ACCEPTED",
            "actor_user_id": response.json()["session"]["user_id"],
            "device_id": signed_response["device_id"],
        }


def test_signed_login_rejects_expired_challenge(signed_login):
    client, session_factory, session_id, signed_response = signed_login

    with session_factory.begin() as db:
        challenge = db.get(AuthChallenge, signed_response["challenge_id"])
        assert challenge is not None
        challenge.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    response = client.post("/v1/auth/verify", json=signed_response)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "EXPIRED_CHALLENGE"

    with session_factory() as db:
        session = db.get(Session, session_id)
        assert session is not None
        assert session.state == "AUTH_PENDING"
        event = db.scalars(
            select(SecurityEvent).where(
                SecurityEvent.session_id == session_id,
            )
        ).one()

        assert event.event_type == "DEVICE_VERIFICATION_REJECTED"
        assert event.severity == "WARNING"
        assert event.sanitized_metadata == {
            "reason_code": "EXPIRED_CHALLENGE",
            "device_id": signed_response["device_id"],
        }


def test_signed_login_rejects_tampered_verification_result(signed_login):
    client, _, _, signed_response = signed_login
    tampered_response = {
        **signed_response,
        "payload": {**signed_response["payload"], "verified": False},
    }

    response = client.post("/v1/auth/verify", json=tampered_response)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_SIGNATURE"

    original = client.post("/v1/auth/verify", json=signed_response)
    assert original.status_code == 200


def test_signed_login_rejects_mismatched_challenge_context(signed_login):
    client, session_factory, session_id, signed_response = signed_login
    challenge_id = signed_response["challenge_id"]

    with session_factory.begin() as db:
        challenge = db.get(AuthChallenge, challenge_id)
        assert challenge is not None
        challenge.nonce = "different-" + challenge.nonce

    response = client.post("/v1/auth/verify", json=signed_response)

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "REQUEST_MISMATCH"

    with session_factory() as db:
        challenge = db.get(AuthChallenge, challenge_id)
        session = db.get(Session, session_id)
        assert challenge is not None
        assert session is not None
        assert challenge.consumed_at is None
        assert session.state == "AUTH_PENDING"

def test_session_controls_require_a_valid_token(signed_login):
    client, session_factory, session_id, signed_response = signed_login

    login = client.post("/v1/auth/verify", json=signed_response)
    assert login.status_code == 200
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    session_url = f"/v1/sessions/{session_id}"

    # Knowing the session ID alone permits neither operation.
    assert client.get(session_url).status_code == 401
    assert client.post(f"{session_url}/revoke").status_code == 401

    invalid_headers = {"Authorization": "Bearer invalid-token"}
    assert client.get(session_url, headers=invalid_headers).status_code == 401
    assert (
        client.post(f"{session_url}/revoke", headers=invalid_headers).status_code
        == 401
    )

    status = client.get(session_url, headers=headers)
    assert status.status_code == 200
    assert status.json()["session_id"] == session_id
    assert status.json()["state"] == "TRUSTED"

    revoked = client.post(f"{session_url}/revoke", headers=headers)
    assert revoked.status_code == 200
    assert revoked.json()["state"] == "REVOKED"

    assert client.get(session_url, headers=headers).status_code == 401
    assert client.post(f"{session_url}/revoke", headers=headers).status_code == 401

    with session_factory() as db:
        rejections = db.scalars(
            select(SecurityEvent).where(
                SecurityEvent.event_type == "SESSION_ACCESS_REJECTED",
            )
        ).all()

        assert len(rejections) == 6
        for event in rejections:
            assert event.session_id is None
            assert event.sanitized_metadata == {
                "reason_code": "SESSION_AUTHORIZATION_FAILED",
            }


def test_expired_session_rejects_its_token(signed_login):
    client, session_factory, session_id, signed_response = signed_login

    login = client.post("/v1/auth/verify", json=signed_response)
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

    with session_factory.begin() as db:
        session = db.get(Session, session_id)
        assert session is not None
        session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

    session_url = f"/v1/sessions/{session_id}"
    assert client.get(session_url, headers=headers).status_code == 401
    assert client.post(f"{session_url}/revoke", headers=headers).status_code == 401

    with session_factory() as db:
        session = db.get(Session, session_id)
        assert session is not None
        assert session.state == "EXPIRED"

def test_session_token_cannot_access_another_users_session(
    signed_login, pending_login
):
    client, session_factory, source_id, signed_response = signed_login
    _, _, _, target_id, _ = pending_login

    login = client.post("/v1/auth/verify", json=signed_response)
    assert login.status_code == 200
    source_headers = {
        "Authorization": f"Bearer {login.json()['access_token']}"
    }

    target_token = token_urlsafe(32)
    with session_factory.begin() as db:
        target = db.get(Session, target_id)
        assert target is not None
        target.state = "TRUSTED"
        target.access_token_hash = sha256(target_token.encode("ascii")).hexdigest()

    source_url = f"/v1/sessions/{source_id}"
    target_url = f"/v1/sessions/{target_id}"
    target_headers = {"Authorization": f"Bearer {target_token}"}

    assert client.get(source_url, headers=source_headers).status_code == 200
    assert client.get(target_url, headers=source_headers).status_code == 401
    assert client.post(f"{target_url}/revoke", headers=source_headers).status_code == 401

    target_status = client.get(target_url, headers=target_headers)
    assert target_status.status_code == 200
    assert target_status.json()["state"] == "TRUSTED"

def test_audit_events_are_visible_only_to_their_owner(signed_login, pending_login):
    client, session_factory, session_id, signed_response = signed_login
    _, other_owner_id, _, other_session_id, _ = pending_login

    login = client.post("/v1/auth/verify", json=signed_response)
    assert login.status_code == 200

    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    audit_url = f"/v1/sessions/{session_id}/audit-events"

    # Create a real session expiration event for the other user.
    with session_factory.begin() as db:
        other_session = db.get(Session, other_session_id)
        assert other_session is not None
        other_session.expires_at = datetime.now(timezone.utc) - timedelta(seconds=1)

        expired = get_session_for_user(
            db, session_id=other_session_id, owner_id=other_owner_id
        )
        assert expired is not None
        assert expired.state == "EXPIRED"

    assert client.get(audit_url).status_code == 401

    with session_factory() as db:
        pairing_events = db.scalars(
            select(SecurityEvent).where(
                SecurityEvent.event_type == "DEVICE_PAIRING_SUCCEEDED"
            )
        ).all()
        assert len(pairing_events) == 2

        owner_id = login.json()["session"]["user_id"]
        own_pairing_id = next(
            event.event_id
            for event in pairing_events
            if event.sanitized_metadata["actor_user_id"] == owner_id
        )

    response = client.get(audit_url, headers=headers)
    assert response.status_code == 200

    events = response.json()
    assert len(events) == 2
    assert {
        (event["event_type"], event["session_id"]) for event in events
    } == {
        ("DEVICE_PAIRING_SUCCEEDED", None),
        ("DEVICE_VERIFICATION_SUCCEEDED", session_id),
    }
    assert any(event["event_id"] == own_pairing_id for event in events)
    assert all("sanitized_metadata" not in event for event in events)

    limited = client.get(audit_url, headers=headers, params={"limit": 1})
    assert limited.status_code == 200
    assert limited.json() == events[:1]

def test_reauth_retry_replaces_challenge_and_preserves_session_expiry(signed_login):
    client, session_factory, session_id, signed_response = signed_login

    login = client.post("/v1/auth/verify", json=signed_response)
    assert login.status_code == 200, login.text
    body = login.json()
    headers = {"Authorization": f"Bearer {body['access_token']}"}
    user_id = body["session"]["user_id"]
    device_id = signed_response["device_id"]

    with session_factory() as db:
        original_expiry = db.get(Session, session_id).expires_at

    risk = client.post(
        f"/v1/sessions/{session_id}/behavioral-risk-events",
        headers=headers,
        json={
            "schema_version": 1,
            "claimed_user_id": user_id,
            "window_id": str(uuid4()),
            "profile_id": str(uuid4()),
            "sequence": 1,
            "observed_at": datetime.now(timezone.utc).isoformat(),
            "source": "scoped-input",
            "quality": "scored",
            "risk_level": "elevated",
        },
    )
    assert risk.status_code == 202, risk.text
    with session_factory() as db:
        assert db.get(Session, session_id).state == "SUSPICIOUS"

    request = {
        "purpose": "reauthentication",
        "session_id": session_id,
        "user_id": user_id,
        "device_id": device_id,
    }
    first = client.post("/v1/auth/challenges", headers=headers, json=request)
    assert first.status_code == 201, first.text
    assert first.json()["session_id"] == session_id
    first_challenge = first.json()["challenge"]

    with session_factory() as db:
        assert db.get(Session, session_id).state == "REAUTH_REQUIRED"
        assert db.get(AuthChallenge, first_challenge["challenge_id"]).consumed_at is None

    retry = client.post("/v1/auth/challenges", headers=headers, json=request)
    assert retry.status_code == 201, retry.text
    assert retry.json()["session_id"] == session_id
    second_challenge = retry.json()["challenge"]

    for field in ("challenge_id", "request_id", "nonce"):
        assert second_challenge[field] != first_challenge[field], field

    with session_factory() as db:
        previous = db.get(AuthChallenge, first_challenge["challenge_id"])
        current = db.get(AuthChallenge, second_challenge["challenge_id"])
        session = db.get(Session, session_id)

        assert previous.consumed_at is not None
        assert current.consumed_at is None
        assert current.purpose == "reauthentication"
        assert current.session_id == session_id
        assert current.user_id == user_id
        assert current.device_id == device_id
        assert current.expires_at <= original_expiry
        assert session.state == "REAUTH_REQUIRED"
        assert session.expires_at == original_expiry


@pytest.mark.parametrize("event", [
    "success", "failed_scan", "retry", "new_risk", "new_risk_multi_window",
    "revoked", "expired", "challenge_timeout",
])
def test_reauth_proof_obeys_current_session_policy(
    signed_login_with_device, event, monkeypatch, tmp_path
):
    if event == "new_risk_multi_window":
        from packages.behavioral_ai.realtime.suspicious_activity import EvidencePolicy
        from services.backend.app import behavioral_risk_service

        monkeypatch.setattr(behavioral_risk_service, "EVIDENCE_POLICY", EvidencePolicy())
    client, factory, sid, login_proof, device = signed_login_with_device
    login = client.post("/v1/auth/verify", json=login_proof)
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    url = f"/v1/sessions/{sid}"
    if event == "success":
        from packages.security.crypto.config import Argon2Config
        from packages.security.vault.lifecycle import AuthorizedVault, VaultState
        from packages.security.vault.service import VaultLockedError, VaultService
        from packages.security.vault.session_authority import BackendSessionAuthority
        from packages.security.vault.storage import JsonVaultStorage

        client.base_url = "https://testserver"
        authority = BackendSessionAuthority(
            client=client, session_id=sid, user_id=login.json()["session"]["user_id"],
            bearer_token=login.json()["access_token"],
        )
        backend = VaultService(
            JsonVaultStorage(tmp_path / "vault.json"),
            Argon2Config(memory_cost_kib=8192, time_cost=1, parallelism=1),
        )
        vault = AuthorizedVault(
            backend, authority.permitted, vault_exists=False, session_generation=authority.generation,
        )
        vault.create_vault("synthetic-master-password")
        vault.unlock_vault("synthetic-master-password")
        assert backend.is_unlocked
    with factory.begin() as db:
        session = db.get(Session, sid)
        expiry = session.expires_at
        user_id = session.user_id
        session.state = "SUSPICIOUS"

    request = dict(purpose="reauthentication", session_id=sid, user_id=user_id,
                   device_id=device.device_id)
    issued = client.post("/v1/auth/challenges", headers=headers, json=request)
    assert issued.status_code == 201, issued.text
    challenge = AuthenticationChallenge(**issued.json()["challenge"])
    proof = asdict(device.respond_to_challenge(
        challenge, FingerSlot.RIGHT_INDEX, scan_success=event != "failed_scan"
    ))
    assert client.post("/v1/auth/verify", json=proof).status_code == 401

    if event == "retry":
        assert client.post("/v1/auth/challenges", headers=headers, json=request).status_code == 201
    elif event in {"new_risk", "new_risk_multi_window"}:
        report = dict(schema_version=1, claimed_user_id=user_id, sequence=1,
                      window_id=str(uuid4()), profile_id=str(uuid4()), quality="scored",
                      observed_at=datetime.now(timezone.utc).isoformat(),
                      source="scoped-input", risk_level="elevated")
        assert client.post(f"{url}/behavioral-risk-events", headers=headers, json=report).status_code == 202
    elif event == "revoked":
        assert client.post(f"{url}/revoke", headers=headers).status_code == 200
    elif event in ("expired", "challenge_timeout"):
        past = datetime.now(timezone.utc) - timedelta(seconds=1)
        with factory.begin() as db:
            if event == "expired":
                db.get(Session, sid).expires_at = expiry = past
            else:
                db.get(AuthChallenge, challenge.challenge_id).expires_at = past

    result = client.post("/v1/auth/verify", headers=headers, json=proof)
    expected = {"success": 200, "retry": 409, "new_risk": 409, "new_risk_multi_window": 409}
    assert result.status_code == expected.get(event, 401), result.text
    if event == "success":
        assert result.json()["session"]["session_id"] == sid
        assert "access_token" not in result.json()
        assert client.get(url, headers=headers).json()["state"] == "TRUSTED"
        assert not vault.unlocked_generation_matches(authority.generation())
        assert vault.protected_status() is VaultState.LOCKED
        assert not backend.is_unlocked
        with pytest.raises(VaultLockedError):
            vault.list_credentials()
        vault.unlock_vault("synthetic-master-password")
        assert vault.list_credentials() == []
    if event in ("success", "failed_scan"):
        assert client.post("/v1/auth/verify", headers=headers, json=proof).status_code == 409
    with factory() as db:
        session = db.get(Session, sid)
        states = {"success": "TRUSTED", "expired": "EXPIRED", "revoked": "REVOKED"}
        assert session.state == states.get(event, "REAUTH_REQUIRED")
        assert session.expires_at == expiry
        assert (session.last_reauth_at is not None) == (event == "success")


def test_desktop_observes_be12_restriction_until_trusted_attempt_handoff(signed_login_with_device):
    client, _, session_id, login_proof, device = signed_login_with_device
    login = client.post("/v1/auth/verify", json=login_proof)
    assert login.status_code == 200
    body = login.json()
    snapshot = body["session"]
    user_id = snapshot["user_id"]
    token = body["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    url = f"/v1/sessions/{session_id}"
    enrollment = SimpleNamespace(
        paired=True, enrolled=True, uncertain=False, device=device,
        registration={"user_id": user_id}, slot=FingerSlot.RIGHT_INDEX,
    )
    desktop = DesktopSession(enrollment, client)
    desktop.session, desktop.token = snapshot, token
    assert desktop.authorized()

    report = dict(
        schema_version=1, claimed_user_id=user_id, sequence=1, window_id=str(uuid4()),
        profile_id=str(uuid4()), quality="scored", source="scoped-input",
        observed_at=datetime.now(timezone.utc).isoformat(), risk_level="elevated",
    )
    assert client.post(f"{url}/behavioral-risk-events", headers=headers, json=report).status_code == 202
    restricted = desktop.status()
    assert restricted["state"] == "SUSPICIOUS"
    assert restricted["authenticated"] is False
    assert restricted["expires_at"] == snapshot["expires_at"]
    assert "access_token" not in restricted and "session_id" not in restricted

    # The test drives the real BE-12 API on behalf of a future trusted caller.
    issued = client.post("/v1/auth/challenges", headers=headers, json=dict(
        purpose="reauthentication", session_id=session_id, user_id=user_id, device_id=device.device_id,
    ))
    assert issued.status_code == 201
    assert desktop.status()["state"] == "REAUTH_REQUIRED"
    assert not desktop.authorized()
    challenge = AuthenticationChallenge(**issued.json()["challenge"])
    proof = asdict(device.respond_to_challenge(challenge, FingerSlot.RIGHT_INDEX, scan_success=True))
    wrong_device = client.post("/v1/auth/verify", headers=headers, json={
        **proof, "device_id": "different-test-device",
    })
    assert wrong_device.status_code == 401
    assert wrong_device.json()["error"]["code"] == "DEVICE_MISMATCH"
    other_signer = MockFingerprintDevice(device.device_id)
    other_signer.enroll(user_id)
    other_signer.enroll_finger(user_id, FingerSlot.RIGHT_INDEX)
    wrong_key = client.post("/v1/auth/verify", headers=headers, json=asdict(
        other_signer.respond_to_challenge(challenge, FingerSlot.RIGHT_INDEX, scan_success=True)
    ))
    assert wrong_key.status_code == 401
    assert wrong_key.json()["error"]["code"] == "INVALID_SIGNATURE"
    assert client.get(url, headers=headers).json()["state"] == "REAUTH_REQUIRED"
    result = client.post("/v1/auth/verify", headers=headers, json=proof)
    assert result.status_code == 200
    assert client.get(url, headers=headers).json()["state"] == "TRUSTED"

    # The APP-05 status path cannot substitute for DEV-12's completion.
    assert desktop.status()["state"] == "REAUTH_REQUIRED"
    assert not desktop.authorized()
    assert desktop.logout()["state"] == "SIGNED_OUT"
    assert client.get(url, headers=headers).status_code == 401


@pytest.mark.parametrize("state", ["SUSPICIOUS", "REAUTH_REQUIRED", "LOCKED", "UNKNOWN"])
def test_audit_api_refuses_restricted_sessions_but_allows_recoverable_status(signed_login, state):
    client, factory, sid, proof = signed_login
    login = client.post("/v1/auth/verify", json=proof)
    assert login.status_code == 200
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    with factory.begin() as db:
        db.get(Session, sid).state = state
    url = f"/v1/sessions/{sid}"
    denied = client.get(f"{url}/audit-events", headers=headers)
    assert denied.status_code == 401
    assert denied.json()["error"]["code"] == "UNAUTHORIZED"
    assert client.get(url, headers=headers).status_code == (401 if state == "UNKNOWN" else 200)
    if state in {"SUSPICIOUS", "REAUTH_REQUIRED"}:
        assert client.post(f"{url}/revoke", headers=headers).status_code == 200


@pytest.mark.parametrize("final_scan_success", [False, True])
def test_reauth_issuance_budget_survives_reconnect_and_resets_only_on_success(
    signed_login_with_device, final_scan_success
):
    client, factory, session_id, login_proof, device = signed_login_with_device
    login = client.post("/v1/auth/verify", json=login_proof)
    assert login.status_code == 200, login.text
    snapshot = login.json()["session"]
    token = login.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    request = dict(
        purpose="reauthentication", session_id=session_id,
        user_id=snapshot["user_id"], device_id=device.device_id,
    )

    with factory.begin() as db:
        db.get(Session, session_id).state = "SUSPICIOUS"

    def issue():
        result = client.post("/v1/auth/challenges", headers=headers, json=request)
        assert result.status_code == 201, result.text
        return AuthenticationChallenge(**result.json()["challenge"])

    def proof(challenge, *, scan_success=True):
        return asdict(device.respond_to_challenge(
            challenge, FingerSlot.RIGHT_INDEX, scan_success=scan_success
        ))

    first = issue()
    first_proof = proof(first)
    second = issue()
    second_proof = proof(second)
    first_result = client.post("/v1/auth/verify", headers=headers, json=first_proof)
    assert first_result.status_code == 409
    with factory.begin() as db:
        db.get(AuthChallenge, second.challenge_id).expires_at = datetime.now(timezone.utc)
    late = client.post("/v1/auth/verify", headers=headers, json=second_proof)
    assert late.status_code == 401
    assert late.json()["error"]["code"] == "EXPIRED_CHALLENGE"

    with ThreadPoolExecutor(max_workers=2) as executor:
        requests = [
            executor.submit(client.post, "/v1/auth/challenges", headers=headers, json=request)
            for _ in range(2)
        ]
        results = sorted((pending.result() for pending in requests), key=lambda reply: reply.status_code)
    assert [reply.status_code for reply in results] == [201, 429]
    third = AuthenticationChallenge(**results[0].json()["challenge"])
    enrollment = SimpleNamespace(
        paired=True, enrolled=True, uncertain=False, device=device,
        registration={"user_id": snapshot["user_id"]}, slot=FingerSlot.RIGHT_INDEX,
    )
    restarted = DesktopSession(enrollment, client)
    restarted.session, restarted.token = snapshot, token
    assert restarted.reauth_begin() == {"result": "limit_reached"}

    limit = client.post("/v1/auth/challenges", headers=headers, json=request)
    assert limit.status_code == 429
    assert limit.json()["error"]["code"] == "REAUTH_ATTEMPT_LIMIT_REACHED"
    final = client.post(
        "/v1/auth/verify", headers=headers,
        json=proof(third, scan_success=final_scan_success),
    )
    assert final.status_code == (200 if final_scan_success else 401), final.text

    with factory.begin() as db:
        session = db.get(Session, session_id)
        assert session.state == ("TRUSTED" if final_scan_success else "REAUTH_REQUIRED")
        issued_ids = db.scalars(select(AuthChallenge.challenge_id).where(
            AuthChallenge.session_id == session_id,
            AuthChallenge.purpose == "reauthentication",
        )).all()
        assert set(issued_ids) == {first.challenge_id, second.challenge_id, third.challenge_id}
        if final_scan_success:
            session.state = "SUSPICIOUS"

    if final_scan_success:
        issue()
    else:
        assert client.post("/v1/auth/challenges", headers=headers, json=request).status_code == 429


@pytest.mark.parametrize(("offset_us", "status_code"), [(-1, 200), (0, 401), (1, 401)])
def test_reauth_uses_server_clock_at_challenge_deadline(
    signed_login_with_device, monkeypatch, offset_us, status_code
):
    client, factory, session_id, login_proof, device = signed_login_with_device
    login = client.post("/v1/auth/verify", json=login_proof)
    assert login.status_code == 200, login.text
    headers = {"Authorization": f"Bearer {login.json()['access_token']}"}
    user_id = login.json()["session"]["user_id"]
    with factory.begin() as db:
        db.get(Session, session_id).state = "SUSPICIOUS"
    issued = client.post("/v1/auth/challenges", headers=headers, json={
        "session_id": session_id, "user_id": user_id,
        "device_id": device.device_id, "purpose": "reauthentication",
    })
    assert issued.status_code == 201, issued.text
    challenge = AuthenticationChallenge(**issued.json()["challenge"])
    proof = asdict(device.respond_to_challenge(challenge, FingerSlot.RIGHT_INDEX, scan_success=True))
    deadline = datetime.fromisoformat(challenge.expires_at.replace("Z", "+00:00"))

    class ServerClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return deadline + timedelta(microseconds=offset_us)

    monkeypatch.setattr(verification, "datetime", ServerClock)
    result = client.post("/v1/auth/verify", headers=headers, json=proof)
    assert result.status_code == status_code, result.text
    with factory() as db:
        session = db.get(Session, session_id)
        if status_code == 401:
            assert result.json()["error"]["code"] == "EXPIRED_CHALLENGE"
            assert session.state == "REAUTH_REQUIRED"
            assert session.last_reauth_at is None
        else:
            assert session.state == "TRUSTED"

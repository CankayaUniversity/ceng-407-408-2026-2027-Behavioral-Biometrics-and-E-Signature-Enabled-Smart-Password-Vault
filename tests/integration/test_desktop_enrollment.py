from datetime import datetime, timedelta, timezone
import json

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select, func
from sqlalchemy.orm import sessionmaker

from apps.desktop.services.enrollment_worker import EnrollmentWorker
from packages.device_protocol.fingerprint.models import FingerSlot
from services.backend.app import main as backend
from services.backend.app.api import devices, users, challenges, verification
from services.backend.app.database.base import Base
from services.backend.app.models import Device, User

from dataclasses import asdict, replace
from packages.device_protocol.protocol.challenge import AuthenticationChallenge


INPUT = {"displayName": "Desktop Test", "deviceId": "desktop-test-device", "fingerSlot": "right_index"}



@pytest.fixture
def enrollment_api(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'desktop-test.db'}")
    factory = sessionmaker(bind=engine)
    Base.metadata.create_all(engine)

    monkeypatch.setattr(backend, "engine", engine)
    monkeypatch.setattr(users, "SessionLocal", factory)
    monkeypatch.setattr(devices, "SessionLocal", factory)
    monkeypatch.setattr(challenges, "SessionLocal", factory)
    monkeypatch.setattr(verification, "SessionLocal", factory)

    with TestClient(backend.app) as client:
        yield client, factory



def test_real_registration_simulated_enrollment_and_pairing(enrollment_api):
    client, factory = enrollment_api
    worker = EnrollmentWorker(client)
    registration = worker.register(INPUT)
    assert registration["error"] is None
    assert registration["snapshot"]["registered"] is True
    assert registration["snapshot"]["paired"] is False
    result = worker.complete()
    assert result["error"] is None
    assert result["snapshot"]["pairingStatus"] == "PENDING"
    assert worker.device.verify_finger(worker.registration["user_id"], FingerSlot.RIGHT_INDEX, scan_success=True)
    assert worker.complete() == result
    assert worker.register(INPUT)["error"] == "ALREADY_STARTED"
    encoded = json.dumps(result)
    assert "pairing_code" not in encoded
    assert "private_key" not in encoded
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1
        assert db.scalar(select(func.count()).select_from(Device)) == 1


def test_saved_identity_restores_the_registered_key_and_slot(enrollment_api):
    client, factory = enrollment_api
    original = EnrollmentWorker(client)
    assert original.register(INPUT)["error"] is None
    assert "identity" not in original.export_device_identity()
    assert original.complete()["error"] is None
    saved = original.export_device_identity()["identity"]

    restored = EnrollmentWorker(client)
    assert restored.restore_device_identity(saved | {"private_key": "bad"})["error"] == "DEVICE_IDENTITY_UNREADABLE"
    assert restored.device is None
    result = restored.restore_device_identity(saved)
    assert result["error"] is None
    assert result["snapshot"] == original.snapshot()
    assert "private_key" not in json.dumps(result)
    assert restored.restore_device_identity(saved)["error"] == "ALREADY_STARTED"
    assert restored.device.export_public_key() == original.device.export_public_key()
    assert restored.device.verify_finger(saved["user_id"], FingerSlot.RIGHT_INDEX, scan_success=True)
    assert not restored.device.verify_finger(saved["user_id"], FingerSlot.LEFT_INDEX, scan_success=True)
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1
        assert db.scalar(select(func.count()).select_from(Device)) == 1


@pytest.mark.parametrize("override", [{"displayName": " "}, {"displayName": "x" * 101}, {"deviceId": ""}, {"deviceId": "x" * 37}, {"fingerSlot": "unknown"}])
def test_invalid_input_does_not_create_backend_user(enrollment_api, override):
    client, factory = enrollment_api
    worker = EnrollmentWorker(client)
    assert worker.register(INPUT | override)["error"] == "VALIDATION_ERROR"
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 0


def test_duplicate_device_preserves_partial_registration(enrollment_api):
    client, factory = enrollment_api
    first = EnrollmentWorker(client)
    first.register(INPUT)
    assert first.complete()["error"] is None
    second = EnrollmentWorker(client)
    second.register(INPUT)
    result = second.complete()
    assert result["error"] == "DEVICE_ALREADY_REGISTERED"
    assert result["snapshot"]["registered"] and result["snapshot"]["enrolled"]
    assert not result["snapshot"]["paired"]
    with factory() as db:
        assert db.get(Device, INPUT["deviceId"]).user_id == first.registration["user_id"]


def test_expired_pairing_does_not_enroll_finger(enrollment_api):
    client, _ = enrollment_api
    worker = EnrollmentWorker(client)
    worker.register(INPUT)
    worker.registration["pairing_code_expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    assert worker.complete()["error"] == "PAIRING_EXPIRED"
    assert not worker.enrolled


def test_connection_failure_retries_pairing_without_recreating_user(enrollment_api):
    client, factory = enrollment_api
    worker = EnrollmentWorker(client)
    worker.register(INPUT)
    class Disconnected:
        def post(self, *args, **kwargs):
            raise httpx.ConnectError("Do not expose this string")
    worker.client = Disconnected()
    assert worker.complete()["retryable"]
    key = worker.device.export_public_key()
    worker.client = client
    assert worker.complete()["snapshot"]["paired"]
    assert worker.device.export_public_key() == key
    with factory() as db:
        assert db.scalar(select(func.count()).select_from(User)) == 1


def test_write_timeout_is_not_retried(enrollment_api):
    client, _ = enrollment_api
    worker = EnrollmentWorker(client)
    worker.register(INPUT)
    class Timeout:
        calls = 0
        def post(self, *args, **kwargs):
            self.calls += 1
            raise httpx.ReadTimeout("secret pairing credential")
    timeout = Timeout()
    worker.client = timeout
    result = worker.complete()
    assert result["error"] == "OUTCOME_UNKNOWN"
    assert not result["retryable"]
    assert "secret" not in json.dumps(result)
    worker.complete()
    assert timeout.calls == 1


def test_device_rejection_does_not_pair(enrollment_api, monkeypatch):
    client, _ = enrollment_api
    worker = EnrollmentWorker(client)
    worker.register(INPUT)
    monkeypatch.setattr(worker.device, "enroll_finger", lambda *args: False)
    result = worker.complete()
    assert result["error"] == "DEVICE_REJECTED"
    assert result["retryable"]
    assert not result["snapshot"]["paired"]


def test_login_preserves_paired_device_identity(enrollment_api):
    client, factory = enrollment_api
    worker = EnrollmentWorker(client)

    assert worker.register(INPUT)["error"] is None

    original_device = worker.device
    original_key = worker.device.export_public_key()

    assert worker.complete()["error"] is None

    user_id = worker.registration["user_id"]
    device_id = worker.device.device_id

    challenge_result = client.post(
        "/v1/auth/challenges",
        json={
            "user_id": user_id,
            "device_id": device_id,
            "purpose": "login",
        },
    )

    assert challenge_result.status_code == 201

    challenge_data = challenge_result.json()
    challenge = AuthenticationChallenge(
        **challenge_data["challenge"]
    )

    response = worker.sign_login_challenge(
        challenge,
        scan_success=True,
    )

    assert worker.device is original_device
    assert worker.device.export_public_key() == original_key

    verification_result = client.post(
        "/v1/auth/verify",
        json=asdict(response),
    )

    assert verification_result.status_code == 200

    result = verification_result.json()

    assert result["session"]["state"] == "TRUSTED"
    assert result["session"]["session_id"] == challenge_data["session_id"]
    assert result["session"]["user_id"] == user_id
    assert result["access_token"]


@pytest.mark.parametrize(
    "override",
    [
        {"user_id": "another-user"},
        {"device_id": "another-device"},
    ],
)
def test_login_rejects_wrong_context(enrollment_api, override):
    client, _ = enrollment_api
    worker = EnrollmentWorker(client)

    assert worker.register(INPUT)["error"] is None
    assert worker.complete()["error"] is None

    challenge = AuthenticationChallenge.create(
        request_id="test-request",
        user_id=worker.registration["user_id"],
        device_id=worker.device.device_id,
    )

    challenge = replace(challenge, **override)

    with pytest.raises(
        ValueError,
        match="CHALLENGE_CONTEXT_MISMATCH",
    ):
        worker.sign_login_challenge(
            challenge,
            scan_success=True,
        )


def test_restarted_worker_requires_re_enrollment(enrollment_api):
    client, _ = enrollment_api
    worker = EnrollmentWorker(client)

    assert worker.register(INPUT)["error"] is None
    assert worker.complete()["error"] is None

    challenge = AuthenticationChallenge.create(
        request_id="restart-test",
        user_id=worker.registration["user_id"],
        device_id=worker.device.device_id,
    )

    restarted_worker = EnrollmentWorker(client)

    assert restarted_worker.device is None

    with pytest.raises(
        ValueError,
        match="RE_ENROLLMENT_REQUIRED",
    ):
        restarted_worker.sign_login_challenge(
            challenge,
            scan_success=True,
        )

    assert restarted_worker.device is None


@pytest.mark.parametrize("scan_success, expected_status", [
    (True, 200),
    (False, 401),
])
def test_bridge_signed_login(
    enrollment_api, scan_success, expected_status
):
    client, _ = enrollment_api
    worker = EnrollmentWorker(client)

    assert worker.register(INPUT)["error"] is None
    assert worker.complete()["error"] is None

    original_key = worker.device.export_public_key()

    challenge_result = client.post(
        "/v1/auth/challenges",
        json={
            "user_id": worker.registration["user_id"],
            "device_id": worker.device.device_id,
            "purpose": "login",
        },
    )

    assert challenge_result.status_code == 201

    result = worker.sign_login_request({
        "challenge": challenge_result.json()["challenge"],
        "scanSuccess": scan_success,
    })

    assert result["error"] is None
    assert result["response"]["payload"]["verified"] is scan_success
    assert worker.device.export_public_key() == original_key

    verification = client.post(
        "/v1/auth/verify",
        json=result["response"],
    )

    assert verification.status_code == expected_status


def test_bridge_rejects_login_after_restart(enrollment_api):
    client, _ = enrollment_api
    worker = EnrollmentWorker(client)

    assert worker.register(INPUT)["error"] is None
    assert worker.complete()["error"] is None

    challenge = AuthenticationChallenge.create(
        request_id="restart-test",
        user_id=worker.registration["user_id"],
        device_id=worker.device.device_id,
    )

    restarted_worker = EnrollmentWorker(client)

    result = restarted_worker.sign_login_request({
        "challenge": asdict(challenge),
        "scanSuccess": True,
    })

    assert result["error"] == "RE_ENROLLMENT_REQUIRED"
    assert "response" not in result
    assert restarted_worker.device is None


@pytest.mark.parametrize("field, value, expected_error", [
    ("version", True, "INVALID_CHALLENGE"),
    ("nonce", "", "INVALID_CHALLENGE"),
    ("purpose", "reauthentication", "INVALID_CHALLENGE"),
    ("expires_at", "invalid-date", "INVALID_CHALLENGE"),
])
def test_bridge_rejects_invalid_challenge(
    enrollment_api, field, value, expected_error
):
    client, _ = enrollment_api
    worker = EnrollmentWorker(client)

    assert worker.register(INPUT)["error"] is None
    assert worker.complete()["error"] is None

    challenge = AuthenticationChallenge.create(
        request_id="invalid-test",
        user_id=worker.registration["user_id"],
        device_id=worker.device.device_id,
    )

    challenge_data = asdict(challenge)
    challenge_data[field] = value

    result = worker.sign_login_request({
        "challenge": challenge_data,
        "scanSuccess": True,
    })

    assert result["error"] == expected_error
    assert "response" not in result

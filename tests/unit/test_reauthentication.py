
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest

from packages.device_protocol.protocol.challenge import AuthenticationChallenge
from packages.device_protocol.protocol.reauthentication import ReauthenticationAttempt

from apps.desktop.services.enrollment_worker import EnrollmentWorker
from packages.device_protocol.fingerprint.models import FingerSlot
from packages.device_protocol.simulator.mock_device import MockFingerprintDevice
from packages.device_protocol.simulator.enrollment_service import FingerprintEnrollmentService
from packages.device_protocol.protocol.reauthentication import ReauthenticationContext

from base64 import urlsafe_b64decode

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from packages.device_protocol.protocol.response import build_signed_message


NOW = datetime(2026, 12, 4, 12, 0, tzinfo=timezone.utc)


@pytest.fixture
def attempt():
    challenge = AuthenticationChallenge.create(
        request_id="request-01",
        user_id="user-01",
        device_id="device-01",
        purpose="reauthentication",
    )

    challenge = replace(
        challenge,
        expires_at=(NOW + timedelta(seconds=60)).isoformat(),
    )

    return ReauthenticationAttempt(
        session_id="session-01",
        challenge=challenge,
    )


def context(attempt):
    return {
        "session_id": "session-01",
        "user_id": "user-01",
        "device_id": "device-01",
        "active_challenge_id": attempt.challenge.challenge_id,
        "active_request_id": "request-01",
        "now": NOW,
    }


def test_valid_reauthentication_attempt(attempt):
    attempt.validate_for(**context(attempt))


def test_login_challenge_is_rejected(attempt):
    invalid = replace(
        attempt,
        challenge=replace(attempt.challenge, purpose="login"),
    )

    with pytest.raises(ValueError, match="INVALID_CHALLENGE"):
        invalid.validate_for(**context(attempt))


@pytest.mark.parametrize("field, value, error", [
    ("session_id", "another-session", "SESSION_MISMATCH"),
    ("user_id", "another-user", "CHALLENGE_CONTEXT_MISMATCH"),
    ("device_id", "another-device", "CHALLENGE_CONTEXT_MISMATCH"),
    ("active_challenge_id", "new-challenge", "STALE_ATTEMPT"),
    ("active_request_id", "new-request", "STALE_ATTEMPT"),
])
def test_reauthentication_context_mismatch(
    attempt, field, value, error
):
    expected = context(attempt)
    expected[field] = value

    with pytest.raises(ValueError, match=error):
        attempt.validate_for(**expected)


@pytest.mark.parametrize("seconds", [60, 61])
def test_expired_reauthentication_attempt(attempt, seconds):
    expected = context(attempt)
    expected["now"] = NOW + timedelta(seconds=seconds)

    with pytest.raises(ValueError, match="EXPIRED_CHALLENGE"):
        attempt.validate_for(**expected)
        

@pytest.fixture
def paired_worker():
    worker = EnrollmentWorker(None)

    worker.device = MockFingerprintDevice("device-01")
    worker.registration = {"user_id": "user-01"}
    worker.slot = FingerSlot("right_index")

    worker.enrolled = FingerprintEnrollmentService(
        worker.device
    ).enroll_finger("user-01", worker.slot.value)

    assert worker.enrolled is True

    worker.paired = True
    worker.started = True

    return worker


@pytest.fixture
def live_attempt():
    challenge = AuthenticationChallenge.create(
        request_id="request-01",
        user_id="user-01",
        device_id="device-01",
        purpose="reauthentication",
    )

    return ReauthenticationAttempt(
        session_id="session-01",
        challenge=challenge,
    )


def signing_context(attempt):
    return {
        "session_id": "session-01",
        "active_challenge_id": attempt.challenge.challenge_id,
        "active_request_id": "request-01",
        "scan_success": True,
    }


@pytest.mark.parametrize("scan_success", [True, False])
def test_sign_reauthentication(
    paired_worker, live_attempt, scan_success
):
    original_key = paired_worker.device.export_public_key()

    expected = signing_context(live_attempt)
    expected["scan_success"] = scan_success

    response = paired_worker.sign_reauthentication_challenge(
        live_attempt,
        **expected,
    )

    assert response.payload["purpose"] == "reauthentication"
    assert response.payload["verified"] is scan_success
    assert response.payload["request_id"] == "request-01"
    assert response.payload["user_id"] == "user-01"
    assert response.challenge_id == live_attempt.challenge.challenge_id
    assert response.device_id == "device-01"
    assert response.signature

    assert paired_worker.device.export_public_key() == original_key


def test_reauthentication_requires_existing_device(live_attempt):
    worker = EnrollmentWorker(None)

    with pytest.raises(
        ValueError, match="RE_ENROLLMENT_REQUIRED"
    ):
        worker.sign_reauthentication_challenge(
            live_attempt,
            **signing_context(live_attempt),
        )

    assert worker.device is None


@pytest.mark.parametrize("field, value, error", [
    ("session_id", "wrong-session", "SESSION_MISMATCH"),
    ("active_challenge_id", "new-challenge", "STALE_ATTEMPT"),
    ("active_request_id", "new-request", "STALE_ATTEMPT"),
    ("scan_success", "true", "VALIDATION_ERROR"),
])
def test_reauthentication_signing_context(
    paired_worker, live_attempt, field, value, error
):
    expected = signing_context(live_attempt)
    expected[field] = value

    with pytest.raises(ValueError, match=error):
        paired_worker.sign_reauthentication_challenge(
            live_attempt,
            **expected,
        )


def test_login_method_rejects_reauthentication(
    paired_worker, live_attempt
):
    with pytest.raises(ValueError, match="INVALID_CHALLENGE"):
        paired_worker.sign_login_challenge(
            live_attempt.challenge,
            scan_success=True,
        )


def test_reauthentication_method_rejects_login(
    paired_worker, live_attempt
):
    invalid = replace(
        live_attempt,
        challenge=replace(
            live_attempt.challenge,
            purpose="login",
        ),
    )

    with pytest.raises(ValueError, match="INVALID_CHALLENGE"):
        paired_worker.sign_reauthentication_challenge(
            invalid,
            **signing_context(invalid),
        )


@pytest.fixture
def reauth_context():
    return ReauthenticationContext(
        session_id="session-01",
        user_id="user-01",
        device_id="device-01",
    )


def test_attempt_consumed_only_once(reauth_context, attempt):
    reauth_context.activate(attempt, now=NOW)

    identifiers = {
        "challenge_id": attempt.challenge.challenge_id,
        "request_id": attempt.challenge.request_id,
        "now": NOW,
    }

    assert reauth_context.consume(**identifiers) == attempt
    assert reauth_context.active is None

    with pytest.raises(ValueError, match="NO_ACTIVE_ATTEMPT"):
        reauth_context.consume(**identifiers)


def test_new_attempt_replaces_old_attempt(
    reauth_context, attempt
):
    reauth_context.activate(attempt, now=NOW)

    new_attempt = replace(
        attempt,
        challenge=replace(
            attempt.challenge,
            challenge_id="challenge-02",
            request_id="request-02",
            nonce="new-nonce",
        ),
    )

    reauth_context.activate(new_attempt, now=NOW)

    with pytest.raises(ValueError, match="STALE_ATTEMPT"):
        reauth_context.consume(
            challenge_id=attempt.challenge.challenge_id,
            request_id=attempt.challenge.request_id,
            now=NOW,
        )

    assert reauth_context.active == new_attempt

    assert reauth_context.consume(
        challenge_id="challenge-02",
        request_id="request-02",
        now=NOW,
    ) == new_attempt


@pytest.mark.parametrize("duplicate_field", [
    "challenge_id",
    "request_id",
])
def test_duplicate_attempt_rejected(
    reauth_context, attempt, duplicate_field
):
    reauth_context.activate(attempt, now=NOW)
    reauth_context.invalidate()

    fields = {
        "challenge_id": "challenge-02",
        "request_id": "request-02",
    }

    fields[duplicate_field] = getattr(
        attempt.challenge, duplicate_field
    )

    duplicate = replace(
        attempt,
        challenge=replace(attempt.challenge, **fields),
    )

    with pytest.raises(ValueError, match="STALE_ATTEMPT"):
        reauth_context.activate(duplicate, now=NOW)

    assert reauth_context.active is None


def test_timeout_invalidates_attempt(
    reauth_context, attempt
):
    reauth_context.activate(attempt, now=NOW)
    reauth_context.invalidate()

    with pytest.raises(ValueError, match="NO_ACTIVE_ATTEMPT"):
        reauth_context.consume(
            challenge_id=attempt.challenge.challenge_id,
            request_id=attempt.challenge.request_id,
            now=NOW,
        )


def test_expired_active_attempt_is_removed(
    reauth_context, attempt
):
    reauth_context.activate(attempt, now=NOW)

    with pytest.raises(ValueError, match="EXPIRED_CHALLENGE"):
        reauth_context.consume(
            challenge_id=attempt.challenge.challenge_id,
            request_id=attempt.challenge.request_id,
            now=NOW + timedelta(seconds=60),
        )

    assert reauth_context.active is None


def test_context_rejects_wrong_session(
    reauth_context, attempt
):
    invalid = replace(
        attempt,
        session_id="wrong-session",
    )

    with pytest.raises(ValueError, match="SESSION_MISMATCH"):
        reauth_context.activate(invalid, now=NOW)

    assert reauth_context.active is None


def test_active_attempt_can_be_signed(
    reauth_context, paired_worker, live_attempt
):
    reauth_context.activate(live_attempt)

    attempt = reauth_context.consume(
        challenge_id=live_attempt.challenge.challenge_id,
        request_id=live_attempt.challenge.request_id,
    )

    response = paired_worker.sign_reauthentication_challenge(
        attempt,
        session_id=reauth_context.session_id,
        active_challenge_id=attempt.challenge.challenge_id,
        active_request_id=attempt.challenge.request_id,
        scan_success=True,
    )

    assert response.payload["verified"] is True
    assert response.payload["purpose"] == "reauthentication"
    assert reauth_context.active is None
    

def verify_signed_response(public_key, response):
    verifier = Ed25519PublicKey.from_public_bytes(public_key)

    signature = urlsafe_b64decode(
        response.signature + "=" * (-len(response.signature) % 4)
    )

    message = build_signed_message(
        version=response.version,
        challenge_id=response.challenge_id,
        device_id=response.device_id,
        payload=response.payload,
    )

    verifier.verify(signature, message)


def test_reauthentication_uses_original_signing_key(
    paired_worker, live_attempt
):
    original_key = paired_worker.device.export_public_key()

    response = paired_worker.sign_reauthentication_challenge(
        live_attempt,
        **signing_context(live_attempt),
    )

    verify_signed_response(original_key, response)


def test_different_device_key_cannot_verify(
    paired_worker, live_attempt
):
    response = paired_worker.sign_reauthentication_challenge(
        live_attempt,
        **signing_context(live_attempt),
    )

    another_device = MockFingerprintDevice("device-02")

    with pytest.raises(InvalidSignature):
        verify_signed_response(
            another_device.export_public_key(),
            response,
        )


@pytest.mark.parametrize("field, value", [
    ("purpose", "login"),
    ("request_id", "another-request"),
    ("user_id", "another-user"),
    ("nonce", "another-nonce"),
    ("verified", False),
])
def test_modified_reauthentication_payload_rejected(
    paired_worker, live_attempt, field, value
):
    response = paired_worker.sign_reauthentication_challenge(
        live_attempt,
        **signing_context(live_attempt),
    )

    modified = replace(
        response,
        payload={**response.payload, field: value},
    )

    with pytest.raises(InvalidSignature):
        verify_signed_response(
            paired_worker.device.export_public_key(),
            modified,
        )


@pytest.mark.parametrize("field, value", [
    ("challenge_id", "another-challenge"),
    ("device_id", "another-device"),
    ("version", 2),
])
def test_modified_reauthentication_envelope_rejected(
    paired_worker, live_attempt, field, value
):
    response = paired_worker.sign_reauthentication_challenge(
        live_attempt,
        **signing_context(live_attempt),
    )

    modified = replace(response, **{field: value})

    with pytest.raises(InvalidSignature):
        verify_signed_response(
            paired_worker.device.export_public_key(),
            modified,
        )


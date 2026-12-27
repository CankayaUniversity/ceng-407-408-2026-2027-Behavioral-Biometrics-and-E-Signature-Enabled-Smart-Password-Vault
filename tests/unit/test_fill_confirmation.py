from datetime import datetime, timedelta, timezone

import httpx
import pytest

from apps.desktop.services.desktop_session import DesktopSession
from apps.desktop.services.enrollment_worker import EnrollmentWorker, enroll_slots
from packages.device_protocol.fingerprint.models import FingerSlot
from packages.device_protocol.protocol.challenge import AuthenticationChallenge
from packages.device_protocol.simulator.mock_device import MockFingerprintDevice


@pytest.fixture
def signed_in():
    """A trusted session on a paired simulator. Records every backend request."""
    calls = []
    session = {
        "session_id": "fixture-session",
        "user_id": "fixture-user",
        "state": "TRUSTED",
        "expires_at": (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat(),
    }

    def backend(request):
        calls.append((request.method, request.url.path))
        return httpx.Response(200, json=session)

    client = httpx.Client(base_url="http://fixture.test", transport=httpx.MockTransport(backend))
    worker = EnrollmentWorker(client)
    worker.device = MockFingerprintDevice("fixture-device")
    worker.device.enroll("fixture-user")
    worker.registration = {"user_id": "fixture-user"}
    worker.slot = FingerSlot.RIGHT_INDEX
    assert enroll_slots(worker.device, "fixture-user", worker.slot, False)
    worker.enrolled = worker.paired = True
    authority = DesktopSession(worker, client)
    authority.session, authority.token, authority.state = dict(session), "fixture-credential", "TRUSTED"
    yield authority, worker, session, calls
    client.close()


def test_a_scan_confirms_one_fill_and_leaves_the_session_alone(signed_in):
    authority, _, _, calls = signed_in
    assert authority.handle("confirm_fill", {"scanSuccess": True}) == {"result": "confirmed"}
    assert authority.state == "TRUSTED"
    assert authority.token == "fixture-credential"
    # Only the normal session check reached the backend: no step-up, no new challenge.
    assert calls == [("GET", "/v1/sessions/fixture-session")]


@pytest.mark.parametrize("data", [{"scanSuccess": False}, {"scanSuccess": 1}, {}, None])
def test_anything_but_a_successful_scan_is_refused(signed_in, data):
    authority, *_ = signed_in
    assert authority.handle("confirm_fill", data)["result"] in {"failed", "unavailable"}
    assert authority.state == "TRUSTED"


def test_a_restricted_session_cannot_confirm_a_fill(signed_in):
    authority, _, session, _ = signed_in
    session["state"] = "SUSPICIOUS"
    assert authority.handle("confirm_fill", {"scanSuccess": True}) == {"result": "unavailable"}


def test_a_signature_from_another_device_or_an_old_answer_is_refused(signed_in, monkeypatch):
    authority, worker, *_ = signed_in
    genuine = worker.sign_autofill_challenge
    other = MockFingerprintDevice("fixture-device")
    other.enroll("fixture-user")
    enroll_slots(other, "fixture-user", worker.slot, False)
    monkeypatch.setattr(worker, "sign_autofill_challenge", lambda challenge, scan_success:
                        other.respond_to_challenge(challenge, worker.slot, scan_success=scan_success))
    assert authority.confirm_fill(True) == {"result": "failed"}

    old = genuine(AuthenticationChallenge.create("old", "fixture-user", "fixture-device", "autofill"),
                  scan_success=True)
    monkeypatch.setattr(worker, "sign_autofill_challenge", lambda challenge, scan_success: old)
    assert authority.confirm_fill(True) == {"result": "failed"}


@pytest.mark.parametrize("purpose", ["login", "reauthentication"])
def test_the_autofill_signer_never_signs_a_sign_in(signed_in, purpose):
    _, worker, *_ = signed_in
    challenge = AuthenticationChallenge.create("request", "fixture-user", "fixture-device", purpose)
    with pytest.raises(ValueError, match="INVALID_CHALLENGE"):
        worker.sign_autofill_challenge(challenge, scan_success=True)

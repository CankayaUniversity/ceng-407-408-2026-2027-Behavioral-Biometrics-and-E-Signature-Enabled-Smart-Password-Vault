from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import httpx
import pytest

from apps.desktop.services.desktop_session import DesktopSession


@pytest.mark.parametrize(
    ("status", "backend_state", "expected"),
    [
        (200, "SUSPICIOUS", "SUSPICIOUS"),
        (200, "LOCKED", "LOCKED"),
        (200, "REAUTH_REQUIRED", "REAUTH_REQUIRED"),
        (401, None, "FAILED"),
        (503, None, "UNAVAILABLE"),
    ],
)
def test_restricted_session_status_never_preserves_vault_authorization(status, backend_state, expected):
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
    result = {"session_id": "fixture-session", "user_id": "fixture-user", "expires_at": expires_at}
    enrollment = SimpleNamespace(
        paired=True, enrolled=True, uncertain=False, device=object(), registration={}, slot=0
    )

    def backend(request):
        assert request.headers["Authorization"] == "Bearer fixture-credential"
        return httpx.Response(status, json={**result, "state": backend_state})

    with httpx.Client(base_url="http://fixture.test", transport=httpx.MockTransport(backend)) as client:
        session = DesktopSession(enrollment, client)
        session.session = result
        session.token = "fixture-credential"
        cleared = []
        session.on_clear = lambda: cleared.append(True)
        reply = session.status()

    assert reply["state"] == expected
    assert reply["authenticated"] is False
    assert reply["expires_at"] == (expires_at if status == 200 else None)
    recoverable = expected in {"SUSPICIOUS", "REAUTH_REQUIRED"}
    assert (session.session is not None) == recoverable
    assert session.token == ("fixture-credential" if recoverable else None)
    assert "fixture-credential" not in str(reply)
    if recoverable:
        assert session.session["state"] == expected
    assert cleared == [True]


def _stepping_session(handler):
    expires_at = (datetime.now(timezone.utc) + timedelta(minutes=1)).isoformat()
    result = {"session_id": "fixture-session", "user_id": "fixture-user", "expires_at": expires_at}
    enrollment = SimpleNamespace(
        paired=True, enrolled=True, uncertain=False, device=object(), registration={}, slot=0
    )
    client = httpx.Client(base_url="http://fixture.test", transport=httpx.MockTransport(handler(result)))
    session = DesktopSession(enrollment, client)
    session.session, session.token = result, "fixture-credential"
    session.state = "TRUSTED"
    return session, client


def test_step_up_restricts_the_session_and_reads_the_state_back():
    calls = []

    def handler(result):
        state = {"value": "TRUSTED"}

        def backend(request):
            calls.append((request.method, request.url.path))
            assert request.headers["Authorization"] == "Bearer fixture-credential"
            if request.url.path.endswith("/step-up"):
                state["value"] = "SUSPICIOUS"
            return httpx.Response(200, json={**result, "state": state["value"]})
        return backend

    session, client = _stepping_session(handler)
    with client:
        reply = session.handle("step_up")
    assert reply["state"] == "SUSPICIOUS" and reply["authenticated"] is False
    assert ("POST", "/v1/sessions/fixture-session/step-up") in calls
    assert session.token == "fixture-credential"  # kept for the fingerprint recovery


def test_step_up_never_asks_when_the_session_is_already_gone():
    calls = []

    def handler(result):
        def backend(request):
            calls.append(request.url.path)
            return httpx.Response(401, json={"error": {"code": "UNAUTHORIZED"}})
        return backend

    session, client = _stepping_session(handler)
    with client:
        reply = session.handle("step_up")
    assert reply["authenticated"] is False
    assert all(not path.endswith("/step-up") for path in calls)


def test_step_up_with_an_unreachable_backend_signs_the_session_out_of_trust():
    def handler(result):
        def backend(request):
            if request.url.path.endswith("/step-up"):
                raise httpx.ConnectError("down")
            return httpx.Response(200, json={**result, "state": "TRUSTED"})
        return backend

    session, client = _stepping_session(handler)
    with client:
        reply = session.handle("step_up")
    assert reply["authenticated"] is False and reply["state"] == "UNAVAILABLE"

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

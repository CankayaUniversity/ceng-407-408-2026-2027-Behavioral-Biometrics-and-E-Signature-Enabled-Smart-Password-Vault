"""VLT-04: backend session checks use an authenticated authoritative GET."""

from datetime import datetime, timedelta, timezone

import httpx
import pytest

from packages.security.vault.session_authority import BackendSessionAuthority


NOW = datetime.now(timezone.utc)


def _payload(**overrides):
    payload = {
        "session_id": "session-1",
        "user_id": "owner-1",
        "state": "TRUSTED",
        "created_at": (NOW - timedelta(minutes=1)).isoformat(),
        "expires_at": (NOW + timedelta(minutes=10)).isoformat(),
        "revoked_at": None,
        "last_reauth_at": None,
    }
    payload.update(overrides)
    return payload


def _authority(payload, *, status=200):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(status, json=payload)

    client = httpx.Client(base_url="http://localhost:8000", transport=httpx.MockTransport(handler))
    return BackendSessionAuthority(client=client, session_id="session-1", user_id="owner-1", bearer_token="private-token"), requests


def test_trusted_unexpired_session_is_allowed():
    authority, requests = _authority(_payload())
    assert authority.permitted()
    assert authority.generation()[0] == "session-1"
    assert requests[0].headers["authorization"] == "Bearer private-token"
    assert requests[0].url.path == "/v1/sessions/session-1"


@pytest.mark.parametrize("changes", [
    {"state": "LOCKED"},
    {"state": "SUSPICIOUS"},
    {"state": "REAUTH_REQUIRED"},
    {"state": "REVOKED"},
    {"state": "EXPIRED"},
    {"revoked_at": NOW.isoformat()},
    {"expires_at": (NOW - timedelta(seconds=1)).isoformat()},
    {"expires_at": "2026-01-01T00:00:00"},
    {"user_id": "other-user"},
    {"session_id": "other-session"},
])
def test_deny_nontrusted_or_invalid_session(changes):
    authority, _ = _authority(_payload(**changes))
    assert not authority.permitted()
    with pytest.raises(PermissionError):
        authority.generation()


@pytest.mark.parametrize("status", [401, 403, 404, 500, 302])
def test_deny_failed_http_status(status):
    authority, _ = _authority(_payload(), status=status)
    assert not authority.permitted()


def test_deny_backend_connection_error():
    def offline(_request):
        raise httpx.ConnectError("offline")
    with httpx.Client(base_url="http://localhost:8000", transport=httpx.MockTransport(offline)) as client:
        authority = BackendSessionAuthority(client=client, session_id="session-1", user_id="owner-1", bearer_token="token")
        assert not authority.permitted()


def test_reauthentication_changes_generation():
    payload = _payload()
    authority, _ = _authority(payload)
    original = authority.generation()
    payload["last_reauth_at"] = NOW.isoformat()
    assert authority.generation() != original


def test_close_releases_token_reference_and_denies():
    authority, _ = _authority(_payload())
    authority.close()
    assert not authority.permitted()


def test_refuse_insecure_remote_session_api():
    with httpx.Client(base_url="http://example.com") as client:
        with pytest.raises(ValueError, match="HTTPS or loopback"):
            BackendSessionAuthority(client=client, session_id="session-1", user_id="owner-1", bearer_token="secret")

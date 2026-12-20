"""BE-14–19. All transitions go through HTTP, including initial enrollment."""

from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from datetime import UTC, datetime
from threading import Event
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from packages.device_protocol.fingerprint.models import FingerSlot
from packages.device_protocol.protocol.challenge import AuthenticationChallenge
from services.backend.app import behavioral_risk_service as risk
from services.backend.app.api import linked_devices, sessions, verification
from services.backend.app.models import SecurityEvent
from services.backend.app.schemas.error import ErrorResponse

pytest_plugins = ["tests.integration.test_device_pairing"]

VERIFY = "/v1/auth/verify"
ISSUE = "/v1/auth/challenges"


def error(response, status, code):
    assert response.status_code == status
    detail = ErrorResponse.model_validate(response.json()).error
    assert detail.code == code and detail.message
    assert "Traceback" not in response.text


def report(user, profile, sequence):
    return {
        "schema_version": 1,
        "claimed_user_id": user,
        "profile_id": profile,
        "sequence": sequence,
        "window_id": str(uuid4()),
        "source": "scoped-input",
        "observed_at": datetime.now(UTC).isoformat(),
        "quality": "scored",
        "risk_level": "elevated",
    }


def recover(client, url, headers, device, user):
    request = {
        "purpose": "reauthentication",
        "session_id": url.split("/")[-1],
        "user_id": user,
        "device_id": device.device_id,
    }
    response = client.post(ISSUE, headers=headers, json=request)
    assert response.status_code == 201
    challenge = AuthenticationChallenge(**response.json()["challenge"])
    return asdict(
        device.respond_to_challenge(
            challenge, FingerSlot.RIGHT_INDEX, scan_success=True
        )
    )


@pytest.mark.parametrize("mode", ["legacy", "multi-window"])
def test_signed_recovery(signed_login_with_device, monkeypatch, mode):
    client, factory, sid, login, device = signed_login_with_device
    policy = risk.EvidencePolicy() if mode == "multi-window" else None
    monkeypatch.setattr(risk, "EVIDENCE_POLICY", policy)
    count = policy.required_windows if policy else 1
    result = client.post(VERIFY, json=login)
    assert result.status_code == 200
    token = result.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}
    url = f"/v1/sessions/{sid}"
    original = client.get(url, headers=headers).json()
    assert original == result.json()["session"]
    assert original["state"] == "TRUSTED" and original["session_id"] == sid
    user = original["user_id"]
    profile = str(uuid4())
    for sequence in range(1, count + 1):
        window = report(user, profile, sequence)
        accepted = client.post(
            url + "/behavioral-risk-events", headers=headers, json=window
        )
        assert accepted.status_code == 202
        assert accepted.json() == {"status": "accepted", "sequence": sequence}
        state = client.get(url, headers=headers).json()["state"]
        assert state == ("TRUSTED" if sequence < count else "SUSPICIOUS")
    error(client.get(url + "/audit-events", headers=headers), 401, "UNAUTHORIZED")
    proof = recover(client, url, headers, device, user)
    assert proof["challenge_id"] != login["challenge_id"]
    assert client.get(url, headers=headers).json()["state"] == "REAUTH_REQUIRED"
    restored = client.post(VERIFY, headers=headers, json=proof)
    assert restored.status_code == 200
    current = client.get(url, headers=headers).json()
    assert restored.json() == {"session": current}
    assert current == {**original, "last_reauth_at": current["last_reauth_at"]}
    assert current["last_reauth_at"]
    assert client.get(url + "/audit-events", headers=headers).status_code == 200
    assert client.post(url + "/revoke", headers=headers).json()["state"] == "REVOKED"

    with factory() as db:
        events = list(
            db.scalars(select(SecurityEvent).order_by(SecurityEvent.timestamp))
        )
        assert [e.event_type for e in events] == [
            "DEVICE_PAIRING_SUCCEEDED",
            "DEVICE_VERIFICATION_SUCCEEDED",
            *(["BEHAVIORAL_RISK_EVENT_ACCEPTED"] * (count - 1)),
            "SESSION_MARKED_SUSPICIOUS",
            "BEHAVIORAL_RISK_EVENT_ACCEPTED",
            "SESSION_ACCESS_REJECTED",
            "DEVICE_VERIFICATION_SUCCEEDED",
            "SESSION_REVOKED",
        ]
        for event in events:
            assert (
                event.timestamp.tzinfo and event.source == "backend" and event.severity
            )
            metadata = event.sanitized_metadata
            assert metadata["reason_code"]
            assert set(metadata) <= {
                "reason_code",
                "actor_user_id",
                "device_id",
                "valid_windows",
                "sequence",
                "evidence_elapsed_ms",
            }
            assert metadata.get("actor_user_id", user) == user
            assert metadata.get("device_id", device.device_id) == device.device_id
            assert token not in str(metadata)
            anonymous = event.event_type in {
                "DEVICE_PAIRING_SUCCEEDED",
                "SESSION_ACCESS_REJECTED",
            }
            assert event.session_id == (None if anonymous else sid)
        assert events[1].sanitized_metadata["reason_code"] == "SIGNED_LOGIN_ACCEPTED"
        assert events[-2].sanitized_metadata["reason_code"] == "SIGNED_REAUTH_ACCEPTED"


@pytest.mark.parametrize("interrupt", ["risk", "revoke", "retry"])
def test_inflight_recovery(signed_login_with_device, monkeypatch, interrupt):
    client, _, sid, login, device = signed_login_with_device
    session = client.post(VERIFY, json=login).json()
    user = session["session"]["user_id"]
    headers = {"Authorization": "Bearer " + session["access_token"]}
    url = f"/v1/sessions/{sid}"
    assert (
        client.post(url + "/step-up", headers=headers).json()["state"] == "SUSPICIOUS"
    )
    proof = recover(client, url, headers, device, user)
    loaded, release = Event(), Event()
    # The challenge is loaded. Authorization's expiry UPDATE takes SQLite's
    # writer lock even when no rows expire, so let the competing writer win here.
    authorize = verification.authorized_session

    def pause(*args):
        loaded.set()
        assert release.wait(10)
        return authorize(*args)

    monkeypatch.setattr(verification, "authorized_session", pause)
    with ThreadPoolExecutor(1) as pool:
        pending = pool.submit(client.post, VERIFY, headers=headers, json=proof)
        try:
            assert loaded.wait(10)
            if interrupt == "risk":
                response = client.post(
                    url + "/behavioral-risk-events",
                    headers=headers,
                    json=report(user, str(uuid4()), 1),
                )
                assert response.status_code == 202
            elif interrupt == "retry":
                fresh = recover(client, url, headers, device, user)
            else:
                assert (
                    client.post(url + "/revoke", headers=headers).json()["state"]
                    == "REVOKED"
                )
        finally:
            release.set()
        if interrupt == "revoke":
            error(pending.result(), 401, "UNAUTHORIZED")
        else:
            error(pending.result(), 409, "REPLAY_DETECTED")
    status = client.get(url, headers=headers)
    if interrupt == "revoke":
        error(status, 401, "UNAUTHORIZED")
    else:
        assert status.json()["state"] == "REAUTH_REQUIRED"
        if interrupt == "retry":
            assert (
                client.post(VERIFY, headers=headers, json=fresh).json()["session"][
                    "state"
                ]
                == "TRUSTED"
            )


def test_error_envelopes(signed_login_with_device, monkeypatch):
    client, factory, sid, login, device = signed_login_with_device
    monkeypatch.setattr(linked_devices, "SessionLocal", factory)
    error(client.post(VERIFY, json={}), 422, "VALIDATION_ERROR")
    error(
        client.post(VERIFY, json={**login, "challenge_id": str(uuid4())}),
        400,
        "INVALID_CHALLENGE",
    )
    error(
        client.post(VERIFY, json={**login, "signature": "invalid"}),
        401,
        "INVALID_SIGNATURE",
    )
    result = client.post(VERIFY, json=login).json()
    headers = {"Authorization": "Bearer " + result["access_token"]}
    url = f"/v1/sessions/{sid}"
    request = {
        "user_id": result["session"]["user_id"],
        "device_id": device.device_id,
        "purpose": "reauthentication",
        "session_id": sid,
    }
    error(
        client.post(ISSUE, headers=headers, json=request), 409, "SESSION_STATE_CONFLICT"
    )
    error(
        client.post(
            ISSUE, headers=headers, json={**request, "device_id": str(uuid4())}
        ),
        403,
        "FORBIDDEN",
    )
    error(
        client.post(f"{url}/devices/{uuid4()}/revoke", headers=headers),
        404,
        "NOT_FOUND",
    )
    with factory() as db:
        failures = db.scalars(
            select(SecurityEvent)
            .filter_by(event_type="DEVICE_VERIFICATION_REJECTED")
            .order_by(SecurityEvent.timestamp)
        ).all()
        assert [e.sanitized_metadata for e in failures] == [
            {"reason_code": "INVALID_CHALLENGE"},
            {"reason_code": "INVALID_SIGNATURE", "device_id": device.device_id},
        ]
        assert [e.session_id for e in failures] == [None, sid]

    def unavailable(*args, **kwargs):
        raise SQLAlchemyError("private database details")

    monkeypatch.setattr(sessions, "authorized_session", unavailable)
    response = client.get(url, headers=headers)
    error(response, 500, "INTERNAL_ERROR")
    assert (
        response.json()["error"]["message"]
        == "Unable to complete the session operation."
    )


def test_documentation_routes(pairing_api):
    client, _ = pairing_api
    for path in ("/docs", "/docs/oauth2-redirect", "/redoc"):
        response = client.get(path)
        assert (
            response.status_code == 200
            and "text/html" in response.headers["content-type"]
        )
    assert "/v1/auth/verify" in client.get("/openapi.json").json()["paths"]


def test_device_management_audit(signed_login_with_device, monkeypatch):
    from base64 import urlsafe_b64encode

    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

    client, factory, sid, login, _ = signed_login_with_device
    monkeypatch.setattr(linked_devices, "SessionLocal", factory)
    result = client.post(VERIFY, json=login).json()
    headers = {"Authorization": "Bearer " + result["access_token"]}
    url = f"/v1/sessions/{sid}/devices"
    key = Ed25519PrivateKey.generate().public_key().public_bytes_raw()
    body = {"public_key": urlsafe_b64encode(key).decode().rstrip("=")}
    error(client.post(url, json=body), 401, "UNAUTHORIZED")
    linked = client.post(url, json=body, headers=headers)
    assert linked.status_code == 201
    target = linked.json()["device_id"]
    revoke = f"{url}/{target}/revoke"
    error(client.post(revoke), 401, "UNAUTHORIZED")
    assert client.post(revoke, headers=headers).json() == {
        "device_id": target,
        "revoked": True,
    }
    with factory() as db:
        events = db.scalars(
            select(SecurityEvent)
            .filter_by(session_id=sid)
            .order_by(SecurityEvent.timestamp)
        ).all()
        for event, (name, reason) in zip(
            events[1:],
            [
                ("DEVICE_LINKED", "OWNER_APPROVED_KEY"),
                ("DEVICE_REVOKED", "OWNER_REVOKED_DEVICE"),
            ],
            strict=True,
        ):
            assert event.event_type == name and event.timestamp.tzinfo
            assert event.sanitized_metadata == {
                "reason_code": reason,
                "device_id": target,
                "actor_user_id": result["session"]["user_id"],
            }


def test_proofs_cannot_cross_purposes_or_sessions(signed_login_with_device):
    client, _, sid, login, device = signed_login_with_device
    first = client.post(VERIFY, json=login).json()
    user = first["session"]["user_id"]
    headers = {"Authorization": "Bearer " + first["access_token"]}
    url = f"/v1/sessions/{sid}"
    assert client.post(url + "/step-up", headers=headers).status_code == 200
    recovery = recover(client, url, headers, device, user)
    pending = client.post(
        ISSUE,
        json={
            "user_id": user,
            "device_id": device.device_id,
            "purpose": "login",
        },
    ).json()
    challenge = AuthenticationChallenge(**pending["challenge"])
    new_login = asdict(
        device.respond_to_challenge(
            challenge, FingerSlot.RIGHT_INDEX, scan_success=True
        )
    )
    for proof, target, auth in [
        (new_login, recovery, headers),
        (recovery, new_login, {}),
    ]:
        swapped = {**proof, "challenge_id": target["challenge_id"]}
        error(client.post(VERIFY, json=swapped, headers=auth), 401, "REQUEST_MISMATCH")
    second = client.post(VERIFY, json=new_login).json()
    other = {"Authorization": "Bearer " + second["access_token"]}
    second_url = "/v1/sessions/" + pending["session_id"]
    assert second_url != url
    assert client.post(second_url + "/step-up", headers=other).status_code == 200
    error(client.post(VERIFY, json=recovery, headers=other), 401, "UNAUTHORIZED")
    assert client.get(url, headers=headers).json()["state"] == "REAUTH_REQUIRED"
    assert (
        client.post(VERIFY, json=recovery, headers=headers).json()["session"]["state"]
        == "TRUSTED"
    )
    assert client.get(second_url, headers=other).json()["state"] == "SUSPICIOUS"

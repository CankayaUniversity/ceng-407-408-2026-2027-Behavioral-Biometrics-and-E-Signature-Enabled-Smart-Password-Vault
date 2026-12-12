from base64 import urlsafe_b64encode
from datetime import datetime, timezone
from hashlib import sha256
from uuid import UUID, uuid4

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from packages.device_protocol.protocol.response import build_signed_message
from services.backend.app.api import linked_devices
from services.backend.app.models import Device, Session
from tests.integration.test_device_pairing import (
    pairing_api, signed_login_with_device, signed_login, register_user, pair_device,
)


def encode(data):
    return urlsafe_b64encode(data).decode().rstrip("=")


@pytest.fixture
def owner(signed_login, monkeypatch):
    client, db, sid, proof = signed_login
    monkeypatch.setattr(linked_devices, "SessionLocal", db)
    token = client.post("/v1/auth/verify", json=proof).json()["access_token"]
    return client, db, sid, {"Authorization": f"Bearer {token}"}


def test_link_login_inventory_and_revocation(owner):
    client, db, sid, auth = owner
    path = f"/v1/sessions/{sid}/devices"
    key = Ed25519PrivateKey.generate()
    raw = key.public_key().public_bytes_raw()
    data = {"public_key": encode(raw)}
    result = client.post(path, headers=auth, json=data)
    assert result.status_code == 201
    phone = result.json()
    assert phone["device_id"] == str(UUID(bytes=sha256(raw).digest()[:16]))
    assert client.post(path, headers=auth, json=data).status_code == 409
    listing = client.get(path, headers=auth).json()
    assert listing["user_id"] == phone["user_id"]
    assert len(listing["devices"]) == 2
    assert "public_key" not in str(listing)
    request = {**phone, "purpose": "login"}
    issued = client.post("/v1/auth/challenges", json=request).json()
    c = issued["challenge"]
    payload = {k: c[k] for k in ("nonce", "request_id", "purpose", "user_id")}
    payload["verified"] = True
    proof = dict(version=1, device_id=c["device_id"], challenge_id=c["challenge_id"],
                 payload=payload)
    proof["signature"] = encode(key.sign(build_signed_message(**proof)))
    token = client.post("/v1/auth/verify", json=proof).json()["access_token"]
    access = {"Authorization": "Bearer " + token}
    session = "/v1/sessions/" + issued["session_id"]
    assert client.get(session + "/devices", headers=access).status_code == 200
    desktop = next(d["device_id"] for d in listing["devices"] if d["current"])
    assert client.post(f"{session}/devices/{desktop}/revoke", headers=access).status_code == 401
    assert client.post(session + "/devices", headers=access, json=data).status_code == 401
    pending = client.post("/v1/auth/challenges", json=request).json()
    revoke = path + "/" + phone["device_id"] + "/revoke"
    assert client.post(revoke, headers=auth).status_code == 200
    assert client.get(session, headers=access).status_code == 401
    with db() as transaction:
        assert transaction.get(Session, pending["session_id"]).state == "REVOKED"
    assert client.post("/v1/auth/challenges", json=request).status_code == 403
    assert client.post(path, headers=auth, json=data).status_code == 409
    assert client.get(path, headers=auth).status_code == 200


@pytest.mark.parametrize("state", ["SUSPICIOUS", "REAUTH_REQUIRED", "LOCKED", "expired"])
def test_restricted_owner(owner, state):
    client, db, sid, auth = owner
    with db.begin() as transaction:
        session = transaction.get(Session, sid)
        if state == "expired":
            session.expires_at = datetime.now(timezone.utc)
        else:
            session.state = state
    path = f"/v1/sessions/{sid}/devices"
    assert client.get(path, headers=auth).status_code == 401
    assert client.post(path, headers=auth, json={"public_key": "A"*43}).status_code == 401
    assert client.post(f"{path}/{uuid4()}/revoke", headers=auth).status_code == 401


def test_account_isolation(owner):
    client, db, sid, auth = owner
    other = pair_device(client, register_user(client)).json()["device_id"]
    path = f"/v1/sessions/{sid}/devices"
    assert client.get(path).status_code == 401
    listing = client.get(path, headers=auth).json()["devices"]
    assert len(listing) == 1 and listing[0]["current"]
    current = listing[0]["device_id"]
    assert client.post(f"{path}/{current}/revoke", headers=auth).status_code == 409
    assert client.post(f"{path}/{other}/revoke", headers=auth).status_code == 404
    with db() as transaction:
        assert transaction.get(Device, other).revoked_at is None
    assert client.post(path, headers=auth, json={"public_key": "!"*43}).status_code == 422
    assert client.post(path, headers=auth, json={"public_key": "A"*43, "user_id": other}).status_code == 422


def test_phone_client(pairing_api):
    client, _ = pairing_api
    page = client.get("/phone/")
    assert page.status_code == 200
    assert "frame-ancestors 'none'" in page.headers["content-security-policy"]
    assert client.get("/phone/protocol.mjs").status_code == 200


def test_browser_signature_works_with_backend(owner):
    import json
    import shutil
    import subprocess
    from pathlib import Path

    node = shutil.which("node")
    if not node or int(subprocess.check_output([node, "-p", "process.versions.node.split('.')[0]"])) < 22:
        pytest.skip("Node 22+ required for WebCrypto interoperability")
    client, _, sid, auth = owner
    directory = Path(__file__).resolve().parents[2] / "apps/mobile/link"
    script = """
    import { identity, loginProof } from './protocol.mjs'
    import { createInterface } from 'node:readline/promises'
    const keys = await crypto.subtle.generateKey("Ed25519", false, ["sign", "verify"])
    const phone = await identity(keys)
    const input = createInterface({input: process.stdin})
    console.log(JSON.stringify(phone))
    const c = JSON.parse(await input.question(""))
    console.log(JSON.stringify(await loginProof(c, c.user_id, phone.device_id, keys.privateKey)))
    input.close()
    """
    with subprocess.Popen(
        [node, "--input-type=module", "-e", script],
        cwd=directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
    ) as process:
        try:
            phone = json.loads(process.stdout.readline())
            result = client.post(f"/v1/sessions/{sid}/devices", headers=auth,
                                 json={"public_key": phone["public_key"]})
            device = result.json()
            assert device["device_id"] == phone["device_id"]
            issued = client.post("/v1/auth/challenges", json={**device, "purpose": "login"})
            proof, _ = process.communicate(json.dumps(issued.json()["challenge"]) + "\n", timeout=10)
            response = client.post("/v1/auth/verify", json=json.loads(proof))
            assert response.json()["session"]["state"] == "TRUSTED"
        finally:
            if process.poll() is None:
                process.kill()

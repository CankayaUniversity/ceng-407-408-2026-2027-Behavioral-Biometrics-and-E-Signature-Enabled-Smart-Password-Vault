from concurrent.futures import ThreadPoolExecutor
from secrets import token_bytes

import pytest

from services.backend.app.api import vault_sync
from services.backend.app.models import Session
from tests.integration.test_linked_devices import owner, pairing_api, signed_login, signed_login_with_device


@pytest.fixture
def sync(owner, monkeypatch):
    client, db, sid, auth = owner
    monkeypatch.setattr(vault_sync, "SessionLocal", db)
    path = f"/v1/sessions/{sid}/vault"

    def put(version, blob):
        return client.put(path, content=blob, headers={
            **auth, "Content-Type": "application/octet-stream", "X-Vault-Version": str(version),
        })
    return client, path, auth, put


def test_racing_writers(sync):
    client, path, auth, put = sync
    assert client.get(path, headers=auth).status_code == 204
    a, b = [b"AV01" + token_bytes(64) for _ in range(2)]
    for revision in (0, 1):
        with ThreadPoolExecutor(2) as pool:
            status = list(pool.map(lambda body: put(revision, body).status_code, (a, b)))
        assert sorted(status) == [200, 409]
        result = client.get(path, headers=auth)
        assert result.content == (a, b)[status.index(200)]
        assert result.headers["X-Vault-Version"] == str(revision + 1)
        assert result.headers["Cache-Control"] == "no-store"


def test_limits(sync):
    client, path, auth, put = sync
    assert client.get(path).status_code == 401
    assert put(0, b"plaintext").status_code == 422
    assert put(0, b"AV01" + bytes(1048576)).status_code == 413
    assert put(-1, b"AV01" + bytes(64)).status_code == 422


@pytest.mark.parametrize("state", ["LOCKED", "SUSPICIOUS", "REAUTH_REQUIRED", "REVOKED"])
def test_restricted(sync, owner, state):
    client, path, auth, put = sync
    _, db, sid, _ = owner
    with db.begin() as tx:
        tx.get(Session, sid).state = state
    assert client.get(path, headers=auth).status_code == 401
    assert put(0, b"AV01" + bytes(64)).status_code == 401

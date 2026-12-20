"""Opt-in macOS Swift client against the real FastAPI routes on loopback."""

import base64
import json
import secrets
import socket
import subprocess
import sys
from pathlib import Path
from threading import Thread
from uuid import UUID, uuid4

import pytest
import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from packages.security.vault.portable import open_snapshot, seal
from services.backend.app.main import app

pytest_plugins = ["tests.integration.test_vault_sync"]


@pytest.mark.skipif(
    sys.platform != "darwin", reason="Requires macOS Swift and CryptoKit"
)
def test_ios_client(tmp_path, sync):
    client, path, auth, put = sync
    root = Path("apps/mobile/ios")
    binary = tmp_path / "client"
    subprocess.run(
        [
            "swiftc",
            root / "Heisenberg/Shared/Client.swift",
            root / "App/Portable.swift",
            root / "Heisenberg/Tests/ClientSmoke.swift",
            "-o",
            binary,
        ],
        check=True,
    )
    signing = Ed25519PrivateKey.generate()
    public = (
        base64.urlsafe_b64encode(signing.public_key().public_bytes_raw())
        .decode()
        .rstrip("=")
    )
    devices = path.removesuffix("/vault") + "/devices"
    link = client.post(devices, headers=auth, json={"public_key": public})
    assert link.status_code == 201
    account = UUID(link.json()["user_id"])
    key = secrets.token_bytes(32)
    rows = [
        {
            "record_id": str(uuid4()),
            "title": t,
            "username": "demo",
            "password": "synthetic",
            "url": "",
            "notes": "",
        }
        for t in ("Şifre", "Second")
    ]
    assert put(0, seal(rows, key, account, 1)).status_code == 200
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        sock.listen()
        server = uvicorn.Server(uvicorn.Config(app, lifespan="off", access_log=False))
        worker = Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
        worker.start()
        try:
            profile = {
                "origin": f"http://127.0.0.1:{sock.getsockname()[1]}",
                "owner": str(account),
                "signing": base64.b64encode(signing.private_bytes_raw()).decode(),
                "key": base64.b64encode(key).decode(),
            }
            subprocess.run(
                [binary], input=json.dumps(profile).encode(), check=True, timeout=30
            )
        finally:
            server.should_exit = True
            worker.join(timeout=5)
            assert not worker.is_alive()
    result = client.get(path, headers=auth)
    rows[0]["title"] = "Updated ✓"
    assert open_snapshot(result.content, key, account, 2) == rows


def test_invalid_pairing_code(pairing_api):
    from tests.integration.test_device_pairing import (
        assert_unauthorized,
        pair_device,
        register_user,
    )

    client, _ = pairing_api
    registration = register_user(client)
    invalid = {**registration, "pairing_code": secrets.token_urlsafe(32)}
    assert_unauthorized(pair_device(client, invalid))
    assert pair_device(client, registration).status_code == 201

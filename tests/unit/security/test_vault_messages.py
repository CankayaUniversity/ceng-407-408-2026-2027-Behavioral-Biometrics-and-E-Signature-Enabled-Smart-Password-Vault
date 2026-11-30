import json
from uuid import UUID

import pytest

from contracts.vault_messages import MAX_REQUEST_BYTES, InvalidRequest, parse_request
from contracts.vault_service import CredentialCreate, CredentialUpdate

RECORD_ID = "00000000-0000-0000-0000-000000000001"


def message(operation, payload, **overrides):
    fields = {"version": 1, "id": "req-1", "operation": operation, "payload": payload}
    return json.dumps(fields | overrides).encode()


def test_credential_dtos_and_uuid():
    credential = {"title": "Mail", "username": "alice", "password": "synthetic!"}
    assert parse_request(message("add_credential", credential)).credential == CredentialCreate(**credential)
    updated = parse_request(message("update_credential", {**credential, "record_id": RECORD_ID}))
    assert updated.record_id == UUID(RECORD_ID)
    assert updated.credential == CredentialUpdate(**credential)
    assert credential["password"] not in repr(updated)


@pytest.mark.parametrize(("raw", "code"), [
    (b"{", "INVALID_REQUEST"),
    (b"[]", "INVALID_REQUEST"),
    (b"\xff", "INVALID_REQUEST"),
    (b"{" + b" " * MAX_REQUEST_BYTES, "REQUEST_TOO_LARGE"),
    (b'{"version":1,"version":1}', "INVALID_REQUEST"),
    (b'{"x":NaN}', "INVALID_REQUEST"),
    (message("execute", {"command": "synthetic"}), "UNSUPPORTED_OPERATION"),
    (message("read_file", {}), "UNSUPPORTED_OPERATION"),
    (message("lock_vault", {}, version=2), "UNSUPPORTED_VERSION"),
    (message("lock_vault", {}, version=True), "UNSUPPORTED_VERSION"),
    (message("lock_vault", {}, session_id="fake"), "INVALID_REQUEST"),
    (message("list_credentials", {"trusted": True}), "INVALID_REQUEST"),
    (message("lock_vault", {}, id="contains spaces"), "INVALID_REQUEST"),
    (message("unlock_vault", {}), "INVALID_REQUEST"),
    (message("unlock_vault", {"master_password": 1}), "INVALID_REQUEST"),
    (message("unlock_vault", {"master_password": "é" * 2049}), "INVALID_REQUEST"),
    (message("unlock_vault", {"master_password": "\ud800"}), "INVALID_REQUEST"),
    (message("create_vault", {"master_password": "synthetic!", "path": "other.json"}), "INVALID_REQUEST"),
    (message("add_credential", {"title": "mail", "username": "alice"}), "INVALID_REQUEST"),
    (message("add_credential", {"title": " ", "username": "", "password": ""}), "INVALID_REQUEST"),
    (message("get_credential", {"record_id": 1}), "INVALID_REQUEST"),
    (message("get_credential", {"record_id": "invalid"}), "INVALID_REQUEST"),
    (message("get_credential", {"record_id": RECORD_ID, "key": "synthetic"}), "INVALID_REQUEST"),
    (message("shutdown", []), "INVALID_REQUEST"),
])
def test_invalid_message(raw, code):
    with pytest.raises(InvalidRequest) as exc:
        parse_request(raw)
    assert exc.value.code == code

"""SEC-09 regression tests for the desktop adapter with real local vault I/O.

The shared fixture supplies a synthetic session through HTTP MockTransport.
Only files in pytest's temporary directory are used.
"""

import base64
import json
import logging
import os
from pathlib import Path

import pytest

from packages.security.vault import service as vault_service
from packages.security.vault.storage import JsonVaultStorage
from tests.integration.security.test_vault_adapter import (
    CREDENTIAL,
    MASTER,
    PASSWORD,
    TOKEN,
    assert_error,
    call,
    create_and_unlock,
    environment as environment,
)

WRONG = "sec09-wrong-master-only"
NEW_PASSWORD = "sec09-replacement-only"
UNLOCK = {"master_password": MASTER}


@pytest.fixture
def seeded(environment, caplog):
    open_adapter, _, _, path = environment
    adapter, service = open_adapter()
    create_and_unlock(adapter)
    ref = call(adapter, "add_credential", CREDENTIAL)["result"]
    assert call(adapter, "get_credential", ref)["result"]["password"] == PASSWORD

    caplog.clear()
    caplog.set_level(logging.DEBUG)
    yield adapter, service, path, ref
    # Teardown has a separate log buffer. Inspect the actual test call.
    logs = "\n".join(caplog.handler.format(record) for record in caplog.get_records("call"))
    disk = path.read_bytes()
    for value in (MASTER, WRONG, PASSWORD, NEW_PASSWORD, TOKEN, CREDENTIAL["notes"]):
        assert value not in logs
        assert value.encode() not in disk


def assert_locked(adapter, service, ref):
    # Check before another request could lock the vault as a side effect.
    assert not service.is_unlocked
    assert service._dek is None
    assert call(adapter, "get_vault_status")["result"] == {"state": "locked"}
    assert_error(call(adapter, "get_credential", ref), "VAULT_LOCKED")
    assert_error(call(adapter, "list_credentials"), "VAULT_LOCKED")
    assert_error(call(adapter, "delete_credential", ref), "VAULT_LOCKED")


def change_byte(record, field):
    # Keep the encoded length and syntax valid for the integrity check.
    data = bytearray(base64.b64decode(record[field], validate=True))
    data[-1] ^= 1
    record[field] = base64.b64encode(data).decode("ascii")


@pytest.mark.parametrize("initially_locked", [True, False], ids=["locked", "unlocked"])
def test_wrong_master_never_retains_previous_access(seeded, initially_locked):
    adapter, service, path, ref = seeded
    if initially_locked:
        assert call(adapter, "lock_vault")["ok"]
    original = path.read_bytes()
    assert_error(call(adapter, "unlock_vault", {"master_password": WRONG}), "UNLOCK_FAILED")
    assert_locked(adapter, service, ref)
    assert path.read_bytes() == original
    assert call(adapter, "unlock_vault", UNLOCK)["ok"]
    assert call(adapter, "get_credential", ref)["result"]["password"] == PASSWORD


@pytest.mark.parametrize("case", [
    "wrapped_dek", "nonce", "truncated_json", "malformed", "format_downgrade",
    "unsupported_kdf", "excessive_cost",
])
def test_invalid_file_rejected_on_unlock(seeded, case, monkeypatch):
    adapter, service, path, ref = seeded
    assert call(adapter, "lock_vault")["ok"]
    original = path.read_bytes()
    stored = json.loads(original)
    expected = "INTEGRITY_FAILURE"
    if case in ("wrapped_dek", "nonce"):
        change_byte(stored["key_envelope"], case)
        expected = "UNLOCK_FAILED"
    elif case == "format_downgrade":
        stored["format_version"] = 0
    elif case == "unsupported_kdf":
        stored["kdf"]["algorithm"] = "unsupported"
    elif case == "excessive_cost":
        stored["kdf"]["parameters"]["memory_cost_kib"] = (
            vault_service.VaultKdfLimits().max_memory_cost_kib + 1
        )
    elif case == "malformed":
        stored["records"] = {}
    damaged = original[:-1] if case == "truncated_json" else json.dumps(stored).encode()
    path.write_bytes(damaged)

    if expected == "INTEGRITY_FAILURE":
        def unexpected_derivation(*args, **kwargs):
            pytest.fail("Invalid structure or cost must be rejected before key derivation")

        monkeypatch.setattr(vault_service, "derive_key", unexpected_derivation)

    assert_error(call(adapter, "unlock_vault", UNLOCK), expected)
    assert_locked(adapter, service, ref)
    assert path.read_bytes() == damaged


@pytest.mark.parametrize("field", ["ciphertext", "nonce", "version"])
@pytest.mark.parametrize("operation", ["get_credential", "list_credentials", "update_credential"])
def test_damaged_second_record_blocks_entire_operation(seeded, field, operation):
    adapter, service, path, ref = seeded
    assert call(adapter, "add_credential", CREDENTIAL | {"title": "Second"})["ok"]
    stored = json.loads(path.read_bytes())
    second = stored["records"][1]
    if field == "version":
        second[field] = 0
    else:
        change_byte(second, field)
    damaged = json.dumps(stored).encode()
    path.write_bytes(damaged)

    # Even a request targeting the intact first record must not return partial data.
    payload = {
        "get_credential": ref,
        "list_credentials": None,
        "update_credential": ref | CREDENTIAL | {"password": NEW_PASSWORD},
    }[operation]
    assert_error(call(adapter, operation, payload), "INTEGRITY_FAILURE")
    assert_locked(adapter, service, ref)
    assert path.read_bytes() == damaged


def test_failed_replacement_preserves_last_committed_record(seeded, environment, monkeypatch):
    adapter, _, path, ref = seeded
    original = path.read_bytes()
    staged = []

    def fail_replace(source, destination):
        assert Path(destination) == path
        staged.append(Path(source))
        raise OSError("synthetic write failure")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", fail_replace)
        reply = call(adapter, "update_credential", ref | CREDENTIAL | {"password": NEW_PASSWORD})

    assert_error(reply, "STORAGE_FAILURE")
    assert len(staged) == 1 and not staged[0].exists()
    assert path.read_bytes() == original
    assert call(adapter, "lock_vault")["ok"]
    open_adapter, _, _, _ = environment
    reader, _ = open_adapter()
    assert call(reader, "unlock_vault", UNLOCK)["ok"]
    assert call(reader, "get_credential", ref)["result"]["password"] == PASSWORD


def test_stale_writer_cannot_replace_a_newer_commit(seeded):
    adapter, _, path, ref = seeded
    storage = JsonVaultStorage(path)
    old = storage.read()
    assert call(adapter, "update_credential", ref | CREDENTIAL | {"password": NEW_PASSWORD})["ok"]
    latest = path.read_bytes()
    assert json.loads(latest) != old

    with pytest.raises(RuntimeError, match="Vault changed"):
        storage.update(old, old)
    assert path.read_bytes() == latest
    assert call(adapter, "get_credential", ref)["result"]["password"] == NEW_PASSWORD


def test_old_file_cannot_restore_restricted_access(seeded, environment):
    """Exercise the session boundary, without assuming persistent rollback detection."""
    adapter, service, path, ref = seeded
    _, session, _, _ = environment
    old = path.read_bytes()
    assert call(adapter, "update_credential", ref | CREDENTIAL | {"password": NEW_PASSWORD})["ok"]
    assert path.read_bytes() != old
    session["state"] = "SUSPICIOUS"
    path.write_bytes(old)
    assert_error(call(adapter, "get_credential", ref), "UNAUTHORIZED_SESSION")
    assert not service.is_unlocked
    assert_error(call(adapter, "unlock_vault", UNLOCK), "UNAUTHORIZED_SESSION")
    session["state"] = "TRUSTED"
    assert_locked(adapter, service, ref)
    assert path.read_bytes() == old

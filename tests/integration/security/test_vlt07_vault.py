"""VLT-07 regression cases using temporary, synthetic v1 vaults."""

import json
import os
from datetime import datetime, timezone
from uuid import UUID

import pytest

from contracts.vault_service import CredentialUpdate
from packages.security.vault import service as vault_service
from packages.security.vault.lifecycle import VaultState
from packages.security.vault.service import VaultLockedError
from tests.integration.security.test_vault_adapter import (
    CREDENTIAL,
    MASTER,
    PASSWORD,
    assert_error,
    call,
    create_and_unlock,
    environment as environment,
)

UNLOCK = {"master_password": MASTER}
EDIT = CREDENTIAL | {"password": "vlt07-new-test-value"}


@pytest.fixture
def populated(environment):
    open_adapter, _, _, path = environment
    adapter, service = open_adapter()
    create_and_unlock(adapter)
    ref = call(adapter, "add_credential", CREDENTIAL)["result"]
    return adapter, service, path, ref


def check_locked(adapter, service, ref):
    assert not service.is_unlocked
    assert service._dek is None
    assert call(adapter, "get_vault_status")["result"] == {"state": "locked"}
    assert_error(call(adapter, "get_credential", ref), "VAULT_LOCKED")


@pytest.mark.parametrize("operation", [
    "get_credential", "list_credentials", "add_credential", "update_credential", "delete_credential",
])
def test_previous_snapshot_invalidates_live_access(populated, operation):
    adapter, service, path, ref = populated
    earlier = path.read_bytes()
    assert call(adapter, "update_credential", ref | EDIT)["ok"]
    current = path.read_bytes()
    assert call(adapter, "get_credential", ref)["result"]["password"] == EDIT["password"]
    path.write_bytes(earlier)
    payload = {
        "get_credential": ref, "list_credentials": None, "add_credential": CREDENTIAL,
        "update_credential": ref | CREDENTIAL, "delete_credential": ref,
    }[operation]
    assert_error(call(adapter, operation, payload), "INTEGRITY_FAILURE")
    check_locked(adapter, service, ref)
    assert path.read_bytes() == earlier
    path.write_bytes(current)
    assert_error(call(adapter, "get_credential", ref), "VAULT_LOCKED")
    assert call(adapter, "unlock_vault", UNLOCK)["ok"]
    assert call(adapter, "get_credential", ref)["result"]["password"] == EDIT["password"]


def test_second_writer_requires_refresh_without_losing_first_edit(populated, environment):
    first, _, path, ref = populated
    open_adapter, _, _, _ = environment
    second, stale = open_adapter()
    assert call(second, "unlock_vault", UNLOCK)["ok"]
    assert call(first, "update_credential", ref | EDIT)["ok"]
    committed = path.read_bytes()
    assert_error(call(second, "update_credential", ref | CREDENTIAL), "INTEGRITY_FAILURE")
    check_locked(second, stale, ref)
    assert path.read_bytes() == committed
    assert call(second, "unlock_vault", UNLOCK)["ok"]
    assert call(second, "get_credential", ref)["result"]["password"] == EDIT["password"]


def test_changed_file_during_unlock_never_publishes_stale_state(populated, environment, monkeypatch):
    writer, _, _, ref = populated
    open_adapter, _, _, _ = environment
    reader, service = open_adapter()
    derive = vault_service.derive_key

    def derive_while_writer_commits(*args, **kwargs):
        result = derive(*args, **kwargs)
        assert call(writer, "update_credential", ref | EDIT)["ok"]
        return result

    with monkeypatch.context() as patch:
        patch.setattr(vault_service, "derive_key", derive_while_writer_commits)
        assert_error(call(reader, "unlock_vault", UNLOCK), "INTEGRITY_FAILURE")
    check_locked(reader, service, ref)
    assert call(reader, "unlock_vault", UNLOCK)["ok"]
    assert call(reader, "get_credential", ref)["result"]["password"] == EDIT["password"]


@pytest.mark.parametrize("operation", ["add_credential", "update_credential", "delete_credential"])
def test_replace_denied_locks_and_keeps_original(populated, monkeypatch, operation):
    adapter, service, path, ref = populated
    before = path.read_bytes()
    payload = {"add_credential": EDIT, "update_credential": ref | EDIT, "delete_credential": ref}

    def denied(*args):
        raise PermissionError("synthetic storage failure")

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", denied)
        assert_error(call(adapter, operation, payload[operation]), "STORAGE_FAILURE")
    check_locked(adapter, service, ref)
    assert path.read_bytes() == before
    assert not list(path.parent.glob(".vault-*.tmp"))
    assert call(adapter, "unlock_vault", UNLOCK)["ok"]
    assert call(adapter, "get_credential", ref)["result"]["password"] == PASSWORD


def test_directory_sync_failure_after_replace_requires_fresh_read(populated, environment, monkeypatch):
    adapter, service, path, ref = populated
    before = path.read_bytes()

    def failed_sync():
        raise OSError("simulated post-replace failure")

    monkeypatch.setattr(service._storage, "_sync_directory", failed_sync)
    assert_error(call(adapter, "update_credential", ref | EDIT), "STORAGE_FAILURE")
    check_locked(adapter, service, ref)
    assert path.read_bytes() != before
    assert not list(path.parent.glob(".vault-*.tmp"))
    open_adapter, _, _, _ = environment
    reader, _ = open_adapter()
    assert call(reader, "unlock_vault", UNLOCK)["ok"]
    assert call(reader, "get_credential", ref)["result"]["password"] == EDIT["password"]


def test_conflict_inside_storage_update_locks_direct_service(populated, environment, monkeypatch):
    _, service, _, ref = populated
    open_adapter, _, _, _ = environment
    winner, _ = open_adapter()
    assert call(winner, "unlock_vault", UNLOCK)["ok"]
    update = service._storage.update

    def concurrent_commit(expected, replacement):
        assert call(winner, "update_credential", ref | EDIT)["ok"]
        update(expected, replacement)

    monkeypatch.setattr(service._storage, "update", concurrent_commit)
    with pytest.raises(RuntimeError, match="Vault changed"):
        service.update_credential(UUID(ref["record_id"]), CredentialUpdate("Lost", "writer", "test"))
    assert not service.is_unlocked
    with pytest.raises(VaultLockedError):
        service.list_credentials()
    assert call(winner, "get_credential", ref)["result"]["password"] == EDIT["password"]


def test_state_does_not_report_stale_unlock_after_reauthentication(populated, environment):
    adapter, service, _, ref = populated
    _, session, _, _ = environment
    assert adapter._vault.state == VaultState.UNLOCKED
    session["last_reauth_at"] = datetime.now(timezone.utc).isoformat()
    assert adapter._vault.state == VaultState.LOCKED
    check_locked(adapter, service, ref)


def test_worker_started_before_creation_recognizes_existing_vault(environment):
    open_adapter, _, _, path = environment
    creator, _ = open_adapter()
    other, _ = open_adapter()
    create_and_unlock(creator)
    before = path.read_bytes()
    assert_error(call(other, "create_vault", UNLOCK), "VAULT_ALREADY_EXISTS")
    assert call(other, "get_vault_status")["result"] == {"state": "locked"}
    assert call(other, "unlock_vault", UNLOCK)["ok"]
    assert call(other, "get_vault_status")["result"] == {"state": "unlocked"}
    assert path.read_bytes() == before


def test_reformatting_json_does_not_change_a_snapshot(populated):
    adapter, _, path, ref = populated
    record = json.loads(path.read_bytes())
    path.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    assert call(adapter, "get_credential", ref)["result"]["password"] == PASSWORD
    record["records"] = []
    path.write_text(json.dumps(record, indent=2, sort_keys=True), encoding="utf-8")
    assert_error(call(adapter, "list_credentials"), "INTEGRITY_FAILURE")


@pytest.mark.parametrize("operation", ["get_credential", "list_credentials"])
def test_update_during_read_discards_old_result(populated, environment, monkeypatch, operation):
    reader, service, _, ref = populated
    open_adapter, _, _, _ = environment
    writer, _ = open_adapter()
    assert call(writer, "unlock_vault", UNLOCK)["ok"]
    decrypt = vault_service.decrypt_credential

    def update_before_return(*args):
        item = decrypt(*args)
        monkeypatch.setattr(vault_service, "decrypt_credential", decrypt)
        assert call(writer, "update_credential", ref | EDIT)["ok"]
        return item

    monkeypatch.setattr(vault_service, "decrypt_credential", update_before_return)
    payload = ref if operation == "get_credential" else None
    assert_error(call(reader, operation, payload), "INTEGRITY_FAILURE")
    check_locked(reader, service, ref)
    assert call(writer, "get_credential", ref)["result"]["password"] == EDIT["password"]


def test_failed_reunlock_clears_previous_generation(populated, environment):
    adapter, service, _, ref = populated
    _, session, _, _ = environment
    assert_error(call(adapter, "unlock_vault", {"master_password": "wrong-test"}), "UNLOCK_FAILED")
    session["last_reauth_at"] = datetime.now(timezone.utc).isoformat()
    # No key remains tied to the old generation. A fresh unlock is still mandatory.
    assert adapter.idle_policy_permitted()
    check_locked(adapter, service, ref)

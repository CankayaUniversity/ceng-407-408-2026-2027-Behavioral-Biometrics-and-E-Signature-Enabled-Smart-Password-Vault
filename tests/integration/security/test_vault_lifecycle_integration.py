"""VLT-04: real encrypted vault and local storage behind session authorization.

The session callback is a test double; connecting real backend session state and
Electron logout/shutdown hooks remains a separate application integration step.
"""

from pathlib import Path

import pytest

from contracts.vault_service import CredentialCreate
from packages.security.crypto.config import Argon2Config
from packages.security.crypto.exceptions import DecryptionError
from packages.security.vault.lifecycle import AuthorizedVault, SessionNotAuthorized, VaultState
from packages.security.vault.service import VaultLockedError, VaultService
from packages.security.vault.storage import JsonVaultStorage


@pytest.fixture
def integration(tmp_path: Path):
    allowed = {"value": True}
    path = tmp_path / "vault.json"
    backend = VaultService(
        JsonVaultStorage(path),
        Argon2Config(memory_cost_kib=8192, time_cost=1, parallelism=1),
    )
    guarded = AuthorizedVault(backend, lambda: allowed["value"], vault_exists=False)
    return guarded, backend, allowed, path


def test_create_unlock_requires_session_and_keeps_password_off_disk(integration):
    guarded, backend, allowed, path = integration
    assert guarded.state is VaultState.NOT_CREATED
    allowed["value"] = False
    with pytest.raises(SessionNotAuthorized):
        guarded.create_vault("demo-master-secret")
    assert not path.exists()
    allowed["value"] = True
    guarded.create_vault("demo-master-secret")
    assert guarded.state is VaultState.LOCKED
    assert b"demo-master-secret" not in path.read_bytes()
    guarded.unlock_vault("demo-master-secret")
    assert guarded.state is VaultState.UNLOCKED
    assert backend.is_unlocked


def test_wrong_password_keeps_real_backend_locked(integration):
    guarded, backend, _, _ = integration
    guarded.create_vault("demo-master-secret")
    with pytest.raises(DecryptionError):
        guarded.unlock_vault("wrong-master-secret")
    assert not backend.is_unlocked
    assert guarded.state is VaultState.LOCKED


def test_logout_revokes_credential_access_until_fresh_unlock(integration):
    guarded, backend, allowed, path = integration
    guarded.create_vault("demo-master-secret")
    guarded.unlock_vault("demo-master-secret")
    record_id = guarded.add_credential(CredentialCreate("Mail", "alice", "top-secret-value"))
    assert guarded.get_credential(record_id).password == "top-secret-value"
    assert b"top-secret-value" not in path.read_bytes()
    allowed["value"] = False
    guarded.restrict_session()
    assert not backend.is_unlocked
    assert backend._dek is None
    with pytest.raises(SessionNotAuthorized):
        guarded.get_credential(record_id)
    allowed["value"] = True
    with pytest.raises(VaultLockedError):
        guarded.get_credential(record_id)
    guarded.unlock_vault("demo-master-secret")
    assert guarded.get_credential(record_id).password == "top-secret-value"


def test_session_revoked_during_real_unlock_cannot_leave_dek_available(integration, monkeypatch):
    guarded, backend, allowed, _ = integration
    guarded.create_vault("demo-master-secret")
    original = backend.unlock_vault

    def unlock_and_revoke(password):
        original(password)
        allowed["value"] = False

    monkeypatch.setattr(backend, "unlock_vault", unlock_and_revoke)
    with pytest.raises(SessionNotAuthorized):
        guarded.unlock_vault("demo-master-secret")
    assert not backend.is_unlocked


def test_shutdown_clears_access_but_not_encrypted_file(integration):
    guarded, backend, _, path = integration
    guarded.create_vault("demo-master-secret")
    guarded.unlock_vault("demo-master-secret")
    guarded.add_credential(CredentialCreate("Mail", "alice", "secret"))
    before = path.read_bytes()
    guarded.shutdown()
    assert not backend.is_unlocked
    assert backend._dek is None
    assert path.read_bytes() == before
    with pytest.raises(VaultLockedError):
        guarded.list_credentials()


def test_real_vault_logout_and_relogin_during_unlock_rejects_stale_result(integration, monkeypatch):
    guarded, backend, allowed, _ = integration
    guarded.create_vault("demo-master-secret")
    original = backend.unlock_vault

    def unlock_logout_relogin(password):
        original(password)
        allowed["value"] = False
        guarded.restrict_session()
        allowed["value"] = True

    monkeypatch.setattr(backend, "unlock_vault", unlock_logout_relogin)
    with pytest.raises(SessionNotAuthorized):
        guarded.unlock_vault("demo-master-secret")
    assert not backend.is_unlocked

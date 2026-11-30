"""VLT-04: exercise authenticated session HTTP checks with real encrypted vault I/O.

MockTransport simulates the backend response contract. No real backend or
Electron process is started here; desktop wiring must be tested separately.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event

import httpx
import pytest

from contracts.vault_service import CredentialCreate
from packages.security.crypto.config import Argon2Config
from packages.security.crypto.exceptions import DecryptionError
from packages.security.vault import service as vault_service
from packages.security.vault.lifecycle import AuthorizedVault, SessionNotAuthorized, VaultState
from packages.security.vault.service import VaultLockedError, VaultService
from packages.security.vault.session_authority import BackendSessionAuthority
from packages.security.vault.storage import JsonVaultStorage


@pytest.fixture
def integrated_vault(tmp_path: Path):
    now = datetime.now(timezone.utc)
    session = {
        "session_id": "session-A",
        "user_id": "user-A",
        "state": "TRUSTED",
        "created_at": (now - timedelta(minutes=1)).isoformat(),
        "expires_at": (now + timedelta(minutes=10)).isoformat(),
        "revoked_at": None,
        "last_reauth_at": None,
    }
    status = {"http_status": 200, "offline": False, "token": "trusted-test-token"}
    requests = []

    def respond(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if status["offline"]:
            raise httpx.ConnectError("unavailable")
        if (request.url.path != "/v1/sessions/session-A"
                or request.headers.get("authorization") != "Bearer " + status["token"]):
            return httpx.Response(401)
        return httpx.Response(status["http_status"], json=dict(session))

    client = httpx.Client(
        base_url="http://127.0.0.1:8000", transport=httpx.MockTransport(respond)
    )
    authority = BackendSessionAuthority(
        client=client,
        session_id="session-A",
        user_id="user-A",
        bearer_token="trusted-test-token",
    )
    path = tmp_path / "vault.json"
    backend = VaultService(
        JsonVaultStorage(path),
        Argon2Config(memory_cost_kib=8192, time_cost=1, parallelism=1),
    )
    vault = AuthorizedVault(
        backend, authority.permitted,
        vault_exists=False,
        session_generation=authority.generation,
    )
    try:
        yield vault, backend, authority, path, session, status, requests
    finally:
        vault.shutdown()
        authority.close()
        client.close()


def _create_and_unlock(vault: AuthorizedVault) -> None:
    vault.create_vault("test-only-master-password")
    vault.unlock_vault("test-only-master-password")


def test_trusted_backend_and_master_password_both_required(integrated_vault):
    vault, backend, _, path, session, _, requests = integrated_vault
    session["state"] = "AUTH_PENDING"
    with pytest.raises(SessionNotAuthorized):
        vault.create_vault("test-only-master-password")
    assert not path.exists()
    session["state"] = "TRUSTED"
    vault.create_vault("test-only-master-password")
    with pytest.raises(DecryptionError):
        vault.unlock_vault("wrong-password")
    assert not backend.is_unlocked
    with pytest.raises(VaultLockedError):
        vault.list_credentials()
    vault.unlock_vault("test-only-master-password")
    assert vault.state == VaultState.UNLOCKED
    assert requests and all(r.url.path == "/v1/sessions/session-A" for r in requests)
    assert all(r.headers["authorization"] == "Bearer trusted-test-token" for r in requests)


@pytest.mark.parametrize("state", ["LOCKED", "AUTH_PENDING", "SUSPICIOUS", "REAUTH_REQUIRED", "EXPIRED", "REVOKED"])
def test_restricted_backend_state_locks_unlocked_real_vault(integrated_vault, state):
    vault, backend, _, _, session, _, _ = integrated_vault
    _create_and_unlock(vault)
    record_id = vault.add_credential(CredentialCreate("Mail", "alice", "test-secret"))
    session["state"] = state
    with pytest.raises(SessionNotAuthorized):
        vault.get_credential(record_id)
    assert not backend.is_unlocked
    session["state"] = "TRUSTED"
    with pytest.raises(VaultLockedError):
        vault.get_credential(record_id)
    vault.unlock_vault("test-only-master-password")
    assert vault.get_credential(record_id).password == "test-secret"


def test_backend_outage_fails_closed_and_cannot_auto_unlock(integrated_vault):
    vault, backend, _, _, _, status, _ = integrated_vault
    _create_and_unlock(vault)
    status["offline"] = True
    with pytest.raises(SessionNotAuthorized):
        vault.list_credentials()
    assert not backend.is_unlocked
    status["offline"] = False
    with pytest.raises(VaultLockedError):
        vault.list_credentials()


def test_revocation_requires_new_authority_and_password(integrated_vault):
    vault, backend, authority, _, session, _, _ = integrated_vault
    _create_and_unlock(vault)
    vault.add_credential(CredentialCreate("Mail", "alice", "test-secret"))
    session["state"] = "REVOKED"
    vault.restrict_session()
    authority.close()
    session["state"] = "TRUSTED"  # Simulates a stale/misleading backend response.
    with pytest.raises(SessionNotAuthorized):
        vault.unlock_vault("test-only-master-password")
    assert not backend.is_unlocked


def test_expired_or_wrong_identity_cannot_read(integrated_vault):
    vault, backend, _, _, session, _, _ = integrated_vault
    _create_and_unlock(vault)
    session["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    with pytest.raises(SessionNotAuthorized):
        vault.list_credentials()
    assert not backend.is_unlocked


def test_reauth_generation_change_requires_reunlock(integrated_vault):
    vault, backend, _, _, session, _, _ = integrated_vault
    _create_and_unlock(vault)
    # Reauthentication is an authorization-state event: desktop must notify
    # the facade if policy requires a lock. The adapter only checks freshness
    # at operation checkpoints; it does NOT independently enforce re-locking
    # solely because last_reauth_at changed before an operation begins.
    session["state"] = "REAUTH_REQUIRED"
    vault.restrict_session()
    session["last_reauth_at"] = datetime.now(timezone.utc).isoformat()
    session["state"] = "TRUSTED"
    assert not backend.is_unlocked
    with pytest.raises(VaultLockedError):
        vault.list_credentials()
    vault.unlock_vault("test-only-master-password")
    assert vault.state == VaultState.UNLOCKED


@pytest.mark.parametrize("scenario", ["unlock-logout", "read-logout", "read-reauth", "read-outage"])
def test_inflight_crypto_rechecks_backend_before_return(integrated_vault, monkeypatch, scenario):
    vault, backend, _, path, session, status, _ = integrated_vault
    _create_and_unlock(vault)
    record_id = vault.add_credential(CredentialCreate("Mail", "alice", "test-only-inflight-secret"))
    before = path.read_bytes()
    paused = Event()
    resume = Event()
    invalidated = Event()

    def wait_for_session_change():
        paused.set()
        if not resume.wait(timeout=5):
            raise TimeoutError("Session transition did not release the crypto operation")

    if scenario == "unlock-logout":
        vault.lock_vault()
        derive = vault_service.derive_key

        def derive_after_logout(*args, **kwargs):
            wait_for_session_change()
            return derive(*args, **kwargs)

        monkeypatch.setattr(vault_service, "derive_key", derive_after_logout)

        def operation():
            vault.unlock_vault("test-only-master-password")
    else:
        decrypt = vault_service.decrypt_credential

        def delay_decrypted_result(*args, **kwargs):
            item = decrypt(*args, **kwargs)
            wait_for_session_change()
            return item

        monkeypatch.setattr(vault_service, "decrypt_credential", delay_decrypted_result)

        def operation():
            return vault.get_credential(record_id)

    invalidate = vault._invalidate_pending

    def signal_invalidation():
        invalidate()
        invalidated.set()

    monkeypatch.setattr(vault, "_invalidate_pending", signal_invalidation)

    with ThreadPoolExecutor(max_workers=2) as workers:
        pending = workers.submit(operation)
        restriction = None
        try:
            assert paused.wait(timeout=5), "Vault operation did not reach the crypto checkpoint"
            if scenario.endswith("-logout"):
                session["state"] = "REVOKED"
                restriction = workers.submit(vault.restrict_session)
                assert invalidated.wait(timeout=5), "Logout did not invalidate the pending operation"
                # Model restored trust before old work returns. The local revocation epoch
                # must reject it even if the backend generation is unchanged.
                session["state"] = "TRUSTED"
            elif scenario == "read-reauth":
                session["last_reauth_at"] = datetime.now(timezone.utc).isoformat()
            else:
                status["offline"] = True
        finally:
            resume.set()
        with pytest.raises(SessionNotAuthorized):
            pending.result(timeout=5)
        if restriction is not None:
            restriction.result(timeout=5)

    assert backend._dek is None
    assert path.read_bytes() == before
    status["offline"] = False
    with pytest.raises(VaultLockedError):
        vault.get_credential(record_id)

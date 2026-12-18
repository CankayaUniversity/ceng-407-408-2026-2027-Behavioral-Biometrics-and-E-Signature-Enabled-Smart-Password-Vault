"""APP-07 service-level rehearsal. Electron and OS storage are covered separately."""
import pytest

from apps.desktop.services.enrollment_worker import EnrollmentWorker
from apps.desktop.services.live_behavior import LiveBehaviorSession
from contracts.vault_service import CredentialCreate
from packages.behavioral_ai.realtime.playback import synthetic_window
from packages.security.vault.lifecycle import AuthorizedVault, SessionNotAuthorized, VaultState
from packages.security.vault.service import VaultLockedError, VaultService
from packages.security.vault.storage import JsonVaultStorage
from services.backend.app.api import sessions
from tests.integration.test_desktop_enrollment import INPUT, enrollment_api
from tests.integration.test_live_behavior import enroll, sign_in


def test_restart_risk_and_fresh_fingerprint(enrollment_api, tmp_path, monkeypatch):
    client, factory = enrollment_api
    monkeypatch.setattr(sessions, "SessionLocal", factory)
    monkeypatch.setenv("AI07_POLICY_MODE", "legacy")
    master = "test-master-only-for-smoke"
    entry = CredentialCreate("Test website", "smoke-user", "synthetic-entry-secret")

    def open_vault(session):
        path = tmp_path / (session.session["user_id"] + ".json")
        return AuthorizedVault(
            VaultService(JsonVaultStorage(path)), session.authorized, vault_exists=path.exists()
        )

    worker = EnrollmentWorker(client)
    assert worker.register(INPUT)["error"] is None
    assert worker.complete()["error"] is None
    identity = worker.export_device_identity()["identity"]
    first = LiveBehaviorSession(worker, client, tmp_path / "profiles")
    sign_in(first)
    owner, previous = first.session["user_id"], first.session["session_id"]
    vault = open_vault(first)
    vault.create_vault(master)
    vault.unlock_vault(master)
    record = vault.add_credential(entry)
    vault.shutdown()
    first.logout()

    # Only the simulator identity crosses the worker boundary in this test.
    restored = EnrollmentWorker(client)
    assert restored.restore_device_identity(identity)["error"] is None
    current = LiveBehaviorSession(restored, client, tmp_path / "profiles", risk_threshold=2)
    assert not current.authorized()
    sign_in(current)
    assert current.session["user_id"] == owner
    session_id, expiry = current.session["session_id"], current.session["expires_at"]
    assert session_id != previous
    vault = open_vault(current)
    try:
        assert vault.state == VaultState.LOCKED
        vault.unlock_vault(master)
        assert vault.get_credential(record).password == entry.password
        enroll(current)
        assert current.handle("start", {"mode": "verify", "consent": True})["capture_active"]
        current.handle("samples", {"samples": synthetic_window(3, impostor=True)})
        auth = current.authority
        assert auth.status()["state"] == "SUSPICIOUS"
        with pytest.raises(SessionNotAuthorized):
            vault.get_credential(record)
        attempt = auth.reauth_begin()["attemptId"]
        assert auth.reauth_verify(attempt)["result"] == "verified"
        assert auth.status()["state"] == "TRUSTED"
        assert current.session["session_id"] == session_id
        assert current.session["expires_at"] == expiry
        with pytest.raises(VaultLockedError):
            vault.get_credential(record)
        vault.unlock_vault(master)
        assert vault.get_credential(record).password == entry.password
        current.logout()
        with pytest.raises(SessionNotAuthorized):
            vault.list_credentials()
    finally:
        vault.shutdown()
        current.logout()

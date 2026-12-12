"""Unit tests for VLT-04 session-gated vault lifecycle."""

from uuid import uuid4

import pytest

from contracts.vault_service import CredentialCreate
from packages.security.vault.lifecycle import AuthorizedVault, SessionNotAuthorized, VaultState
from packages.security.vault.service import VaultLockedError


class FakeVault:
    def __init__(self):
        self.is_unlocked = False
        self.on_unlock = None
        self.on_read = None
        self.records = []

    def create_vault(self, master_password):
        return uuid4()

    def unlock_vault(self, master_password):
        if master_password != "correct":
            raise ValueError("wrong password")
        self.is_unlocked = True
        if self.on_unlock:
            self.on_unlock()

    def lock_vault(self):
        self.is_unlocked = False

    def add_credential(self, data):
        self.records.append(data)
        return uuid4()

    def get_credential(self, record_id):
        if self.on_read:
            self.on_read()
        return "sensitive result"

    def list_credentials(self):
        return []

    def update_credential(self, record_id, data):
        return None

    def delete_credential(self, record_id):
        return None


def configured():
    session = {"allowed": True}
    backend = FakeVault()
    vault = AuthorizedVault(backend, lambda: session["allowed"])
    return session, backend, vault


def test_requires_session_even_with_correct_password():
    session, backend, vault = configured()
    session["allowed"] = False
    with pytest.raises(SessionNotAuthorized):
        vault.unlock_vault("correct")
    assert not backend.is_unlocked


def test_unlock_rechecks_revoked_session_before_success():
    session, backend, vault = configured()
    backend.on_unlock = lambda: session.update(allowed=False)
    with pytest.raises(SessionNotAuthorized):
        vault.unlock_vault("correct")
    assert not backend.is_unlocked


def test_delayed_read_result_is_not_returned_after_revocation():
    session, backend, vault = configured()
    vault.unlock_vault("correct")
    backend.on_read = lambda: session.update(allowed=False)
    with pytest.raises(SessionNotAuthorized):
        vault.get_credential(uuid4())
    assert vault.state == VaultState.LOCKED


def test_logout_blocks_protected_operations():
    session, backend, vault = configured()
    vault.unlock_vault("correct")
    session["allowed"] = False
    vault.restrict_session()
    with pytest.raises(SessionNotAuthorized):
        vault.add_credential(CredentialCreate("Mail", "u", "p"))
    assert not backend.is_unlocked


def test_manual_lock_and_shutdown():
    _, backend, vault = configured()
    vault.unlock_vault("correct")
    assert vault.state == VaultState.UNLOCKED
    vault.lock_vault()
    with pytest.raises(VaultLockedError):
        vault.list_credentials()
    vault.unlock_vault("correct")
    vault.shutdown()
    assert not backend.is_unlocked


def test_wrong_password_stays_locked():
    _, backend, vault = configured()
    with pytest.raises(ValueError, match="wrong password"):
        vault.unlock_vault("wrong")
    assert not backend.is_unlocked


def test_create_state_transition():
    _, _, vault = configured()
    new_vault = AuthorizedVault(vault._backend, lambda: True, vault_exists=False)
    assert new_vault.state == VaultState.NOT_CREATED
    new_vault.create_vault("correct")
    assert new_vault.state == VaultState.LOCKED


def test_logout_and_fast_relogin_during_unlock_does_not_revive_old_request():
    """A logout event invalidates the old unlock, even if login becomes true."""
    session, backend, vault = configured()

    def logout_and_relogin():
        session["allowed"] = False
        vault.restrict_session()
        session["allowed"] = True

    backend.on_unlock = logout_and_relogin
    with pytest.raises(SessionNotAuthorized, match="Session changed"):
        vault.unlock_vault("correct")
    assert not backend.is_unlocked


def test_session_generation_detects_relogin_without_explicit_notification():
    """Backend session version defends against missed lifecycle events."""
    session = {"allowed": True, "generation": 10}
    backend = FakeVault()
    vault = AuthorizedVault(
        backend,
        lambda: session["allowed"],
        session_generation=lambda: session["generation"],
    )

    def session_changes():
        session["allowed"] = False
        session["generation"] += 1
        session["allowed"] = True

    backend.on_unlock = session_changes
    with pytest.raises(SessionNotAuthorized, match="Session changed"):
        vault.unlock_vault("correct")
    assert not backend.is_unlocked


def test_logout_during_delayed_read_rejects_result_after_relogin():
    session, backend, vault = configured()
    vault.unlock_vault("correct")

    def logout_and_relogin():
        session["allowed"] = False
        vault.restrict_session()
        session["allowed"] = True

    backend.on_read = logout_and_relogin
    with pytest.raises(SessionNotAuthorized):
        vault.get_credential(uuid4())
    assert not backend.is_unlocked


def test_concurrent_logout_invalidates_inflight_unlock():
    """A logout from another thread invalidates work even while _gate is held."""
    from threading import Event, Thread

    session, backend, vault = configured()
    started = Event()
    resume = Event()
    failures = []

    def delayed_unlock():
        started.set()
        if not resume.wait(timeout=5):
            raise TimeoutError("test unlock was not released")

    backend.on_unlock = delayed_unlock

    def worker():
        try:
            vault.unlock_vault("correct")
        except BaseException as exc:
            failures.append(exc)

    thread = Thread(target=worker)
    thread.start()
    try:
        assert started.wait(timeout=5)
        session["allowed"] = False
        # Logout notification begins on its own thread and must bump epoch
        # before waiting for the in-progress unlock to release _gate.
        logout = Thread(target=vault.restrict_session)
        logout.start()
        # Wait until the epoch is incremented (without sleeps).
        # The test avoids touching private state by observing lock acquisition:
        # use the epoch as a synchronization checkpoint here.
        with vault._epoch_gate:
            pass
        # Ensure the logout thread has made progress through invalidate.
        # It is not guaranteed to have run merely because it was started.
        from time import monotonic
        deadline = monotonic() + 5
        while True:
            with vault._epoch_gate:
                if vault._epoch > 0:
                    break
            if monotonic() >= deadline:
                pytest.fail("logout did not invalidate pending work")
        session["allowed"] = True
        resume.set()
        thread.join(timeout=5)
        logout.join(timeout=5)
        assert not thread.is_alive()
        assert not logout.is_alive()
        assert len(failures) == 1
        assert isinstance(failures[0], SessionNotAuthorized)
        assert not backend.is_unlocked
    finally:
        resume.set()
        thread.join(timeout=5)


def test_restriction_during_final_generation_query_discards_plaintext():
    backend = FakeVault()
    check = 0
    reading = False

    def generation():
        nonlocal check
        if reading:
            check += 1
            if check == 2:
                vault.restrict_session()
        return "same-backend-generation"

    vault = AuthorizedVault(backend, lambda: True, session_generation=generation)
    vault.unlock_vault("correct")
    reading = True
    with pytest.raises(SessionNotAuthorized):
        vault.get_credential(uuid4())
    assert not backend.is_unlocked

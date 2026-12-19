"""VLT-04: session-gated vault lifecycle.

The owner of the application session must call restrict_session() immediately
when logout, timeout, or a risk-policy restriction occurs. All protected vault
operations must use this facade rather than the underlying VaultService.
"""

from __future__ import annotations

from enum import Enum
from threading import Lock, RLock
from typing import Callable, Hashable, Protocol, TypeVar
from uuid import UUID

from contracts.vault_service import CredentialCreate, CredentialItem, CredentialSummary, CredentialUpdate
from packages.security.vault.service import VaultLockedError

T = TypeVar("T")


class SessionNotAuthorized(PermissionError):
    """Session does not currently permit protected vault access."""


class VaultState(str, Enum):
    NOT_CREATED = "not_created"
    LOCKED = "locked"
    UNLOCKED = "unlocked"


class VaultBackend(Protocol):
    @property
    def is_unlocked(self) -> bool: ...
    def create_vault(self, master_password: str) -> UUID: ...
    def unlock_vault(self, master_password: str) -> None: ...
    def lock_vault(self) -> None: ...
    def add_credential(self, data: CredentialCreate) -> UUID: ...
    def get_credential(self, record_id: UUID) -> CredentialItem: ...
    def update_credential(self, record_id: UUID, data: CredentialUpdate) -> None: ...
    def delete_credential(self, record_id: UUID) -> None: ...
    def list_credentials(self) -> list[CredentialSummary]: ...


class AuthorizedVault:
    """Serializes vault operations and validates live session authorization.

    `session_permitted` must read the authoritative session state, not a cached
    login boolean. If available, pass a monotonic `session_generation` from the
    backend to prevent revoke/re-authorize ABA races even without callbacks. Never expose the underlying backend to desktop callers.
    """

    def __init__(
        self,
        backend: VaultBackend,
        session_permitted: Callable[[], bool],
        *,
        vault_exists: bool = True,
        session_generation: Callable[[], Hashable] | None = None,
    ) -> None:
        self._backend = backend
        self._session_permitted = session_permitted
        self._created = vault_exists
        self._gate = RLock()
        # A separate lock lets logout invalidate in-flight KDF/read work even
        # when the operation holds _gate.
        self._epoch_gate = Lock()
        self._epoch = 0
        self._session_generation = session_generation
        self._unlock_checkpoint: tuple[int, Hashable | None] | None = None

    @property
    def state(self) -> VaultState:
        with self._gate:
            if not self._created:
                return VaultState.NOT_CREATED
            if not self._backend.is_unlocked:
                return VaultState.LOCKED
            try:
                return self.protected_status()
            except SessionNotAuthorized:
                return VaultState.LOCKED

    def _is_allowed(self) -> bool:
        try:
            return self._session_permitted() is True
        except Exception:
            return False

    def _checkpoint(self) -> tuple[int, Hashable | None]:
        """Capture the revocation epoch and (optionally) backend session version."""
        with self._epoch_gate:
            epoch = self._epoch
        generation = None
        try:
            if self._session_generation is not None:
                generation = self._session_generation()
                hash(generation)
        except Exception as exc:
            self.lock_vault()
            raise SessionNotAuthorized("Cannot verify session identity") from exc
        # A logout can advance the epoch while the remote generation check waits.
        with self._epoch_gate:
            changed = self._epoch != epoch
        if changed:
            self.lock_vault()
            raise SessionNotAuthorized("Session changed during authorization")
        return epoch, generation

    def _authorize_checkpoint(self, expected: tuple[int, Hashable | None]) -> None:
        # Read authorization and generation under a consistent revocation epoch.
        # If the session was logged out and logged in during an operation,
        # a boolean-only check would incorrectly accept the new session.
        if not self._is_allowed() or self._checkpoint() != expected:
            self.lock_vault()
            raise SessionNotAuthorized("Session changed or no longer permits vault access")

    def _invalidate_pending(self) -> None:
        with self._epoch_gate:
            self._epoch += 1

    def unlocked_generation_matches(self, generation: Hashable) -> bool:
        """Check the key's generation without waiting behind an in-flight operation."""
        checkpoint = self._unlock_checkpoint
        return checkpoint is None or checkpoint[1] == generation

    def _authorize(self) -> None:
        if not self._is_allowed():
            self.lock_vault()
            raise SessionNotAuthorized("A permitted session is required")

    def _protected(self, operation: Callable[[], T]) -> T:
        with self._gate:
            self._authorize()
            checkpoint = self._checkpoint()
            if not self._backend.is_unlocked:
                raise VaultLockedError("Vault must be unlocked")
            if checkpoint != self._unlock_checkpoint:
                self.lock_vault()
                raise VaultLockedError("The session changed; unlock the vault again")
            try:
                result = operation()
            except BaseException:
                if not self._backend.is_unlocked or not self._is_allowed():
                    self.lock_vault()
                raise
            # Do not expose delayed decrypted results after revocation.
            self._authorize_checkpoint(checkpoint)
            return result

    def protected_status(self) -> VaultState:
        with self._gate:
            self._authorize()
            checkpoint = self._checkpoint()
            if self._backend.is_unlocked and checkpoint != self._unlock_checkpoint:
                self.lock_vault()
            state = (
                VaultState.NOT_CREATED if not self._created else
                VaultState.UNLOCKED if self._backend.is_unlocked else VaultState.LOCKED
            )
            self._authorize_checkpoint(checkpoint)
            return state

    def create_vault(self, master_password: str) -> UUID:
        with self._gate:
            self._authorize()
            checkpoint = self._checkpoint()
            try:
                vault_id = self._backend.create_vault(master_password)
            except FileExistsError:
                # Another worker may have created the file since startup.
                self._created = True
                self.lock_vault()
                raise
            self._created = True
            self._authorize_checkpoint(checkpoint)
            return vault_id

    def unlock_vault(self, master_password: str) -> None:
        with self._gate:
            self._authorize()
            checkpoint = self._checkpoint()
            try:
                self._backend.unlock_vault(master_password)
            except BaseException:
                self.lock_vault()
                raise
            # KDF may take time. A new login must not revive the old attempt.
            self._authorize_checkpoint(checkpoint)
            self._created = True
            self._unlock_checkpoint = checkpoint

    def lock_vault(self) -> None:
        with self._gate:
            self._backend.lock_vault()
            self._unlock_checkpoint = None

    def restrict_session(self) -> None:
        """Invalidate immediately, then wait for any in-flight vault work to finish.

        Call from authoritative logout/timeout/risk-policy transitions. The
        session authority must revoke permission before (or atomically with)
        this notification; a cached login boolean is not sufficient.
        """
        self._invalidate_pending()
        self.lock_vault()

    def shutdown(self) -> None:
        self._invalidate_pending()
        self.lock_vault()

    def add_credential(self, data: CredentialCreate) -> UUID:
        return self._protected(lambda: self._backend.add_credential(data))

    def get_credential(self, record_id: UUID) -> CredentialItem:
        return self._protected(lambda: self._backend.get_credential(record_id))

    def update_credential(self, record_id: UUID, data: CredentialUpdate) -> None:
        self._protected(lambda: self._backend.update_credential(record_id, data))

    def delete_credential(self, record_id: UUID) -> None:
        self._protected(lambda: self._backend.delete_credential(record_id))

    def list_credentials(self) -> list[CredentialSummary]:
        return self._protected(self._backend.list_credentials)

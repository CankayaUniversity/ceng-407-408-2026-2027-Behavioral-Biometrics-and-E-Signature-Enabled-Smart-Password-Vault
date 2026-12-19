"""VLT-02 vault creation and unlocking (storage is injected)."""

import base64
import binascii
import json
from dataclasses import dataclass
from hashlib import sha256
from typing import Protocol
from uuid import UUID, uuid4

from contracts.vault_service import (CredentialCreate, CredentialUpdate, CredentialItem, CredentialSummary)
from packages.security.vault.credential import (encrypt_credential, decrypt_credential, CredentialFormatError)

from packages.security.crypto.aead import decrypt, encrypt
from packages.security.crypto.config import AES_GCM_KEY_LENGTH, Argon2Config
from packages.security.crypto.exceptions import DecryptionError
from packages.security.crypto.kdf import derive_key
from packages.security.crypto.random import generate_dek, generate_salt


class VaultStorage(Protocol):
    """Storage contract; implemented separately in storage.py."""

    def create(self, vault: dict) -> None: ...
    def read(self) -> dict: ...
    def update(self, expected: dict, vault: dict) -> None: ...


class VaultLockedError(RuntimeError):
    """An operation requires an unlocked vault."""


class VaultFormatError(ValueError):
    """The stored vault has invalid or unsupported metadata."""


def _snapshot_id(vault: dict) -> bytes:
    """Compare parsed v1 data during one unlock. This value is never persisted."""
    encoded = json.dumps(vault, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return sha256(encoded.encode("ascii")).digest()


def _aad(vault_id: str, version: int, kdf: dict) -> bytes:
    """Canonical AAD binds the encrypted DEK to the vault's KDF metadata."""
    data = {
        "vault_id": vault_id,
        "format_version": version,
        "kdf": kdf,
        "algorithm": "AES-256-GCM",
    }
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("utf-8")


def _decode(value: str) -> bytes:
    if not isinstance(value, str):
        raise VaultFormatError("Expected a base64 string")
    try:
        return base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error) as exc:
        raise VaultFormatError("Invalid base64 metadata") from exc


def _encode(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


@dataclass(frozen=True, slots=True)
class VaultKdfLimits:
    """Vault-specific unlock caps, independent of SEC-03 algorithm limits.

    Provisional MVP policy: benchmark and approve before production rollout.
    Limits must never be below the settings used for newly created vaults.
    """

    max_memory_cost_kib: int = 262144  # 256 MiB
    max_time_cost: int = 6
    max_parallelism: int = 8

    def __post_init__(self) -> None:
        if type(self.max_memory_cost_kib) is not int or not 8 <= self.max_memory_cost_kib <= 1048576:
            raise ValueError("Invalid vault memory policy")
        if type(self.max_time_cost) is not int or not 1 <= self.max_time_cost <= 10:
            raise ValueError("Invalid vault time policy")
        if type(self.max_parallelism) is not int or not 1 <= self.max_parallelism <= 16:
            raise ValueError("Invalid vault parallelism policy")

    def validate(self, config: Argon2Config) -> None:
        if (config.memory_cost_kib > self.max_memory_cost_kib
                or config.time_cost > self.max_time_cost
                or config.parallelism > self.max_parallelism):
            raise VaultFormatError("Vault KDF parameters exceed resource policy")


class VaultService:
    """Encrypted vault lifecycle and credential operations."""

    def __init__(
        self,
        storage: VaultStorage,
        config: Argon2Config | None = None,
        *,
        kdf_limits: VaultKdfLimits | None = None,
    ):
        self._storage = storage
        self._config = config if config is not None else Argon2Config()
        if self._config.key_length != AES_GCM_KEY_LENGTH:
            raise ValueError("Vault KEK must be 32 bytes")
        self._kdf_limits = kdf_limits if kdf_limits is not None else VaultKdfLimits()
        self._kdf_limits.validate(self._config)
        self._dek: bytes | None = None
        self._header: dict | None = None
        self._snapshot: bytes | None = None

    def create_vault(self, master_password: str) -> UUID:
        self.lock_vault()
        vault_id = uuid4()
        salt = generate_salt()
        dek = generate_dek()
        params = self._config.to_dict()
        params.pop("key_length")  # VLT-01 format stores only KDF cost parameters.
        kdf = {"algorithm": "argon2id", "salt": _encode(salt), "parameters": params}
        kek = derive_key(master_password, salt, self._config)
        nonce, wrapped_dek = encrypt(kek, dek, _aad(str(vault_id), 1, kdf))
        vault = {
            "format_version": 1,
            "vault_id": str(vault_id),
            "kdf": kdf,
            "key_envelope": {
                "algorithm": "AES-256-GCM",
                "nonce": _encode(nonce),
                "wrapped_dek": _encode(wrapped_dek),
            },
            "records": [],
        }
        self._storage.create(vault)  # Must refuse overwriting an existing vault.
        return vault_id

    def unlock_vault(self, master_password: str) -> None:
        self.lock_vault()
        vault = self._storage.read()
        try:
            if not isinstance(vault, dict) or set(vault) != {
                "format_version", "vault_id", "kdf", "key_envelope", "records"
            } or type(vault["format_version"]) is not int or vault["format_version"] != 1:
                raise VaultFormatError("Unsupported vault structure or version")
            UUID(vault["vault_id"])
            kdf = vault["kdf"]
            envelope = vault["key_envelope"]
            if not isinstance(kdf, dict) or set(kdf) != {"algorithm", "salt", "parameters"}:
                raise VaultFormatError("Invalid KDF metadata")
            if kdf["algorithm"] != "argon2id":
                raise VaultFormatError("Unsupported KDF")
            if not isinstance(envelope, dict) or set(envelope) != {"algorithm", "nonce", "wrapped_dek"}:
                raise VaultFormatError("Invalid key envelope")
            if envelope["algorithm"] != "AES-256-GCM" or not isinstance(vault["records"], list):
                raise VaultFormatError("Unsupported encryption or records format")
            params = kdf["parameters"]
            if not isinstance(params, dict) or set(params) != {"memory_cost_kib", "time_cost", "parallelism"}:
                raise VaultFormatError("Invalid KDF parameters")
            config = Argon2Config(**params, key_length=AES_GCM_KEY_LENGTH)
            # Reject expensive untrusted metadata before running Argon2id.
            self._kdf_limits.validate(config)
            salt = _decode(kdf["salt"])
            nonce = _decode(envelope["nonce"])
            wrapped_dek = _decode(envelope["wrapped_dek"])
            kek = derive_key(master_password, salt, config)
            dek = decrypt(kek, nonce, wrapped_dek, _aad(vault["vault_id"], 1, kdf))
            if len(dek) != AES_GCM_KEY_LENGTH:
                raise VaultFormatError("Invalid data key length")
        except (KeyError, TypeError, AttributeError, ValueError) as exc:
            if isinstance(exc, DecryptionError):
                raise
            raise VaultFormatError("Invalid vault metadata") from exc
        # A cooperating writer can commit while the master key is being derived.
        snapshot = _snapshot_id(vault)
        if _snapshot_id(self._storage.read()) != snapshot:
            raise VaultFormatError("Vault changed during unlock")
        self._snapshot = snapshot
        self._dek = dek
        self._header = {k: vault[k] for k in ("format_version", "vault_id", "kdf", "key_envelope")}

    def lock_vault(self) -> None:
        """Best-effort key reference cleanup; Python cannot guarantee zeroization."""
        self._dek = None
        self._header = None
        self._snapshot = None

    def _load_records(self, *, for_write: bool = False) -> tuple[dict, UUID, list[CredentialItem]]:
        if self._dek is None or self._header is None:
            raise VaultLockedError("Vault must be unlocked")
        try:
            # Read and validate while the fail-closed guard is active.
            vault = self._storage.read()
            if not isinstance(vault, dict) or set(vault) != {*self._header, "records"}:
                raise VaultFormatError("Invalid vault structure")
            if any(vault[k] != value for k, value in self._header.items()):
                raise VaultFormatError("Vault identity or key envelope changed")
            if not isinstance(vault["records"], list):
                raise VaultFormatError("Invalid records")
            vault_id = UUID(self._header["vault_id"])
            items: list[CredentialItem] = []
            seen: set[UUID] = set()
            for record in vault["records"]:
                item = decrypt_credential(self._dek, vault_id, record)
                if item.record_id in seen:
                    raise VaultFormatError("Duplicate record ID")
                seen.add(item.record_id)
                items.append(item)
            # Preserve specific record validation errors. Even a valid replacement
            # must not silently change the records used by an open client.
            if _snapshot_id(vault) != self._snapshot:
                raise VaultFormatError("Vault changed outside this unlock")
            # Writers compare again under the storage lock. Readers need their
            # own final check if a different worker committed during decryption.
            if not for_write and self._storage.read() != vault:
                raise VaultFormatError("Vault changed during read")
        except Exception:
            # Also covers platform-specific errors raised by the Windows file API.
            self.lock_vault()
            raise
        return vault, vault_id, items

    def _commit_records(self, vault: dict, updated: dict) -> None:
        try:
            snapshot = _snapshot_id(updated)
            self._storage.update(vault, updated)
        except Exception:
            # Replacement may already have happened. Do not retry or roll back
            # from memory. Require a fresh unlock of the actual file instead.
            self.lock_vault()
            raise
        self._snapshot = snapshot

    def add_credential(self, data: CredentialCreate) -> UUID:
        vault, vault_id, _ = self._load_records(for_write=True)
        record_id = uuid4()
        record = encrypt_credential(self._dek, vault_id, record_id, data)
        updated = {**vault, "records": [*vault["records"], record]}
        self._commit_records(vault, updated)
        return record_id

    def get_credential(self, record_id: UUID) -> CredentialItem:
        _, _, items = self._load_records()
        for item in items:
            if item.record_id == record_id:
                return item
        raise KeyError("Credential not found")

    def update_credential(self, record_id: UUID, data: CredentialUpdate) -> None:
        vault, vault_id, items = self._load_records(for_write=True)
        if not any(item.record_id == record_id for item in items):
            raise KeyError("Credential not found")
        replacement = encrypt_credential(self._dek, vault_id, record_id, data)
        updated = {**vault, "records": [
            replacement if UUID(record["record_id"]) == record_id else record
            for record in vault["records"]
        ]}
        self._commit_records(vault, updated)

    def delete_credential(self, record_id: UUID) -> None:
        vault, _, items = self._load_records(for_write=True)
        if not any(item.record_id == record_id for item in items):
            raise KeyError("Credential not found")
        updated = {**vault, "records": [
            record for record in vault["records"]
            if UUID(record["record_id"]) != record_id
        ]}
        self._commit_records(vault, updated)

    def list_credentials(self) -> list[CredentialSummary]:
        _, _, items = self._load_records()
        return [CredentialSummary(
            record_id=item.record_id, title=item.title,
            username=item.username, url=item.url,
        ) for item in items]

    @property
    def is_unlocked(self) -> bool:
        return self._dek is not None

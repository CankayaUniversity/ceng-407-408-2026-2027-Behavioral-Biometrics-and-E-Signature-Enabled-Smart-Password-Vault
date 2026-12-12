"""Account and revision bound snapshots. Never export the local vault DEK."""
import json
from dataclasses import asdict
from uuid import UUID

from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from secrets import token_bytes

from contracts.vault_service import CredentialItem

MAGIC = b"AV01"
LIMIT = 2**20


def context(owner: UUID, version: int) -> bytes:
    if type(version) is not int or not 1 <= version <= 2**53 - 1:
        raise ValueError("Invalid revision")
    return f"AV01:{UUID(str(owner))}:{version}".encode("ascii")


def validate(rows):
    if not isinstance(rows, list):
        raise ValueError("Invalid collection")
    seen = set()
    for row in rows:
        if (not isinstance(row, dict) or set(row) != set(CredentialItem.__annotations__)
                or not all(isinstance(v, str) for v in row.values())
                or not row["title"].strip() or row["record_id"] in seen
                or str(UUID(row["record_id"])) != row["record_id"]):
            raise ValueError("Invalid credential")
        seen.add(row["record_id"])
    return rows


def seal(rows, key: bytes, owner: UUID, version: int) -> bytes:
    if len(key) != 32:
        raise ValueError("Expected a 256-bit transfer key")
    data = json.dumps(validate(rows), ensure_ascii=False, separators=(",", ":")).encode()
    if len(data) + 32 > LIMIT:
        raise ValueError("Snapshot too large")
    nonce = token_bytes(12)
    return MAGIC + nonce + AESGCM(key).encrypt(nonce, data, context(owner, version))


def open_snapshot(blob: bytes, key: bytes, owner: UUID, version: int):
    if len(key) != 32 or not 34 <= len(blob) <= LIMIT or not blob.startswith(MAGIC):
        raise ValueError("Invalid snapshot")
    data = AESGCM(key).decrypt(blob[4:16], blob[16:], context(owner, version))
    return validate(json.loads(data.decode()))


def export_snapshot(vault, key: bytes, owner: UUID, version: int):
    rows = []
    for summary in vault.list_credentials():
        row = asdict(vault.get_credential(summary.record_id))
        row["record_id"] = str(row["record_id"])
        rows.append(row)
    return seal(rows, key, owner, version)

"""Version 1 messages on the private desktop Vault worker pipes."""

import json
import re
from dataclasses import dataclass, field
from typing import Any
from uuid import UUID

from contracts.vault_service import CredentialCreate, CredentialUpdate

VERSION = 1
MAX_REQUEST_BYTES = 64 * 1024
CONTROL_OPERATIONS = frozenset({"restrict_session", "logout", "shutdown"})
_EMPTY = frozenset({"get_vault_status", "lock_vault", "list_credentials"}) | CONTROL_OPERATIONS
_PASSWORD = frozenset({"create_vault", "unlock_vault"})
_CREDENTIAL_FIELDS = {"title": 512, "username": 1024, "password": 4096, "url": 2048, "notes": 8192}
_OPERATIONS = _EMPTY | _PASSWORD | {
    "add_credential", "get_credential", "update_credential", "delete_credential",
}
_REQUEST_ID = re.compile(r"[A-Za-z0-9_-]{1,64}")


class InvalidRequest(ValueError):
    def __init__(self, code: str = "INVALID_REQUEST", request_id: str | None = None):
        super().__init__(code)
        self.code = code
        self.request_id = request_id


@dataclass(frozen=True)
class VaultRequest:
    request_id: str
    operation: str
    record_id: UUID | None = None
    credential: CredentialCreate | CredentialUpdate | None = field(default=None, repr=False)
    master_password: str | None = field(default=None, repr=False)


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise InvalidRequest()
        result[key] = value
    return result


def _invalid_constant(_value: str) -> None:
    raise InvalidRequest()


def decode_object(raw: bytes) -> dict:
    if len(raw) > MAX_REQUEST_BYTES:
        raise InvalidRequest("REQUEST_TOO_LARGE")
    try:
        value = json.loads(
            raw.decode("utf-8"), object_pairs_hook=_unique_object, parse_constant=_invalid_constant
        )
    except (ValueError, RecursionError):
        raise InvalidRequest() from None
    if not isinstance(value, dict):
        raise InvalidRequest()
    return value


def _valid_text(value: object, limit: int) -> bool:
    if not isinstance(value, str):
        return False
    try:
        return len(value.encode("utf-8")) <= limit
    except UnicodeError:
        return False


def _parse_payload(request_id: str, operation: str, payload: dict) -> VaultRequest:
    if operation in _EMPTY and not payload:
        return VaultRequest(request_id, operation)
    if operation in _PASSWORD and payload.keys() == {"master_password"}:
        password = payload["master_password"]
        if _valid_text(password, 4096) and password:
            return VaultRequest(request_id, operation, master_password=password)

    record_id = None
    if operation in {"get_credential", "update_credential", "delete_credential"}:
        raw_id = payload.pop("record_id", None)
        if not isinstance(raw_id, str) or len(raw_id) != 36:
            raise InvalidRequest()
        try:
            record_id = UUID(raw_id)
        except ValueError:
            raise InvalidRequest() from None
        if str(record_id) != raw_id:
            raise InvalidRequest()
        if operation != "update_credential" and not payload:
            return VaultRequest(request_id, operation, record_id=record_id)

    if operation in {"add_credential", "update_credential"}:
        if (
            {"title", "username", "password"} <= payload.keys() <= _CREDENTIAL_FIELDS.keys()
            and all(_valid_text(value, _CREDENTIAL_FIELDS[key]) for key, value in payload.items())
            and payload["title"].strip()
        ):
            dto = CredentialCreate if operation == "add_credential" else CredentialUpdate
            return VaultRequest(request_id, operation, record_id=record_id, credential=dto(**payload))
    raise InvalidRequest()


def parse_request(raw: bytes) -> VaultRequest:
    value = decode_object(raw)
    request_id = value.get("id")
    if not isinstance(request_id, str) or not _REQUEST_ID.fullmatch(request_id):
        raise InvalidRequest()
    if value.keys() != {"version", "id", "operation", "payload"}:
        raise InvalidRequest(request_id=request_id)
    if type(value["version"]) is not int or value["version"] != VERSION:
        raise InvalidRequest("UNSUPPORTED_VERSION", request_id)
    operation = value["operation"]
    if not isinstance(operation, str):
        raise InvalidRequest(request_id=request_id)
    if operation not in _OPERATIONS:
        raise InvalidRequest("UNSUPPORTED_OPERATION", request_id)
    if not isinstance(value["payload"], dict):
        raise InvalidRequest(request_id=request_id)
    try:
        return _parse_payload(request_id, operation, value["payload"])
    except InvalidRequest:
        raise InvalidRequest(request_id=request_id) from None


def success(request_id: str | None, result: Any = None) -> dict:
    return {"version": VERSION, "id": request_id, "ok": True, "result": result}


def failure(request_id: str | None, code: str) -> dict:
    return {"version": VERSION, "id": request_id, "ok": False, "error": {"code": code}}

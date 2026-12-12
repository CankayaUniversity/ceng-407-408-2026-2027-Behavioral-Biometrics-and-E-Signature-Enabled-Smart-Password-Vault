"""Vault worker dispatch with a fixed backend session and safe wire results."""

from threading import Event

from contracts.vault_messages import CONTROL_OPERATIONS, VaultRequest, failure, success
from contracts.vault_service import CredentialItem, CredentialSummary
from packages.security.crypto.exceptions import DecryptionError
from packages.security.vault.credential import CredentialFormatError
from packages.security.vault.lifecycle import AuthorizedVault, SessionNotAuthorized
from packages.security.vault.service import VaultFormatError, VaultLockedError, VaultService
from packages.security.vault.session_authority import BackendSessionAuthority


def _summary(item: CredentialSummary | CredentialItem) -> dict:
    return {
        "record_id": str(item.record_id), "title": item.title,
        "username": item.username, "url": item.url,
    }


class VaultAdapter:
    """Accept only validated requests on a host-owned, session-bound channel."""

    def __init__(self, service: VaultService, authority: BackendSessionAuthority, *, vault_exists: bool):
        self._retired = Event()
        self._authority = authority
        self._vault = AuthorizedVault(
            service, self.session_permitted, vault_exists=vault_exists, session_generation=authority.generation,
        )

    @property
    def retired(self) -> bool:
        return self._retired.is_set()

    def session_permitted(self) -> bool:
        return not self.retired and self._authority.permitted()

    def idle_policy_permitted(self) -> bool:
        if self.retired:
            return False
        generation = self._authority.generation()
        return not self.retired and self._vault.unlocked_generation_matches(generation)

    def invalidate_session(self) -> None:
        self._retired.set()
        self._authority.close()

    def retire(self, *, shutdown: bool = False) -> None:
        self.invalidate_session()
        if shutdown:
            self._vault.shutdown()
        else:
            self._vault.restrict_session()

    def dispatch(self, request: VaultRequest) -> dict:
        if self.retired:
            return failure(request.request_id, "UNAUTHORIZED_SESSION")
        try:
            result = self._execute(request)
            if self.retired and request.operation not in CONTROL_OPERATIONS:
                return failure(request.request_id, "UNAUTHORIZED_SESSION")
            return success(request.request_id, result)
        except SessionNotAuthorized:
            code = "UNAUTHORIZED_SESSION"
        except VaultLockedError:
            code = "VAULT_LOCKED"
        except FileExistsError:
            code = "VAULT_ALREADY_EXISTS" if request.operation == "create_vault" else "STORAGE_FAILURE"
        except OSError:
            code = "STORAGE_FAILURE"
        except DecryptionError:
            code = "UNLOCK_FAILED" if request.operation == "unlock_vault" else "INTEGRITY_FAILURE"
        except (VaultFormatError, CredentialFormatError, ValueError):
            self._vault.lock_vault()
            code = "INTEGRITY_FAILURE"
        except KeyError as exc:
            if exc.args == ("Credential not found",):
                code = "CREDENTIAL_NOT_FOUND"
            else:
                self._vault.lock_vault()
                code = "INTERNAL_ERROR"
        except Exception:
            self._vault.lock_vault()
            code = "INTERNAL_ERROR"
        return failure(request.request_id, "UNAUTHORIZED_SESSION" if self.retired else code)

    def _execute(self, request: VaultRequest):
        vault = self._vault
        match request.operation:
            case "create_vault":
                return {"vault_id": str(vault.create_vault(request.master_password))}
            case "unlock_vault":
                vault.unlock_vault(request.master_password)
            case "lock_vault":
                vault.lock_vault()
            case "get_vault_status":
                return {"state": vault.protected_status().value}
            case "add_credential":
                return {"record_id": str(vault.add_credential(request.credential))}
            case "get_credential":
                item = vault.get_credential(request.record_id)
                return {**_summary(item), "password": item.password, "notes": item.notes}
            case "update_credential":
                vault.update_credential(request.record_id, request.credential)
            case "delete_credential":
                vault.delete_credential(request.record_id)
            case "list_credentials":
                return [_summary(item) for item in vault.list_credentials()]
            case "restrict_session" | "logout" | "shutdown":
                self.retire(shutdown=request.operation == "shutdown")
            case _:
                raise ValueError("Unvalidated operation")
        return None

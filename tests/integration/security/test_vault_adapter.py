import json
import logging
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from queue import Queue
from threading import Event
from uuid import UUID

import httpx
import pytest

from apps.desktop.services.vault_worker import serve
from contracts.vault_messages import InvalidRequest, MAX_REQUEST_BYTES, parse_request
from packages.security.crypto.config import Argon2Config
from packages.security.vault import service as vault_service
from packages.security.vault.adapter import VaultAdapter
from packages.security.vault.service import VaultService
from packages.security.vault.session_authority import BackendSessionAuthority
from packages.security.vault.storage import JsonVaultStorage

MASTER = "vlt05-synthetic-master!"
PASSWORD = "vlt05-synthetic-credential!"
TOKEN = "vlt05-synthetic-token"
BINDING = {"session_id": "session-a", "user_id": "user-a", "bearer_token": TOKEN}
CREDENTIAL = {"title": "Mail", "username": "alice", "password": PASSWORD, "notes": "private note"}


def frame(operation, payload=None, id_="req-1"):
    return json.dumps({"version": 1, "id": id_, "operation": operation, "payload": payload or {}}).encode()


def call(adapter, operation, payload=None):
    return adapter.dispatch(parse_request(frame(operation, payload)))


def assert_error(reply, code):
    assert reply == {"version": 1, "id": "req-1", "ok": False, "error": {"code": code}}


@pytest.fixture
def environment(tmp_path):
    now = datetime.now(timezone.utc)
    snapshot = {
        "session_id": "session-a", "user_id": "user-a", "state": "TRUSTED",
        "created_at": (now - timedelta(minutes=1)).isoformat(),
        "expires_at": (now + timedelta(minutes=10)).isoformat(),
        "revoked_at": None, "last_reauth_at": None,
    }
    network = {"online": True}
    path = tmp_path / "vault.json"
    adapters = []

    def respond(request):
        if not network["online"]:
            raise httpx.ConnectError("synthetic network failure", request=request)
        if network.get("timeout"):
            raise httpx.ReadTimeout("synthetic timeout", request=request)
        if "status" in network:
            return httpx.Response(network["status"])
        if network.get("malformed"):
            return httpx.Response(200, content=b"{")
        if (request.url.path != "/v1/sessions/" + snapshot["session_id"]
                or request.headers.get("Authorization") != "Bearer " + TOKEN):
            return httpx.Response(401)
        return httpx.Response(200, json=snapshot)

    with httpx.Client(base_url="http://127.0.0.1:8000", transport=httpx.MockTransport(respond)) as client:
        def open_adapter():
            service = VaultService(
                JsonVaultStorage(path),
                Argon2Config(memory_cost_kib=8192, time_cost=1, parallelism=1),
            )
            authority = BackendSessionAuthority(client=client, **(BINDING | {"session_id": snapshot["session_id"]}))
            adapter = VaultAdapter(service, authority, vault_exists=path.exists())
            adapters.append(adapter)
            return adapter, service

        yield open_adapter, snapshot, network, path
        for adapter in adapters:
            adapter.retire(shutdown=True)


def create_and_unlock(adapter):
    assert UUID(call(adapter, "create_vault", {"master_password": MASTER})["result"]["vault_id"])
    assert call(adapter, "unlock_vault", {"master_password": MASTER})["ok"]


def test_lifecycle_crud_and_reopen(environment, caplog):
    caplog.set_level(logging.DEBUG)
    open_adapter, _, _, path = environment
    adapter, service = open_adapter()
    assert call(adapter, "get_vault_status")["result"] == {"state": "not_created"}
    assert call(adapter, "create_vault", {"master_password": MASTER})["ok"]
    assert_error(call(adapter, "create_vault", {"master_password": MASTER}), "VAULT_ALREADY_EXISTS")
    assert call(adapter, "get_vault_status")["result"] == {"state": "locked"}
    assert_error(call(adapter, "add_credential", CREDENTIAL), "VAULT_LOCKED")
    assert_error(call(adapter, "unlock_vault", {"master_password": "synthetic-wrong!"}), "UNLOCK_FAILED")
    reply = call(adapter, "unlock_vault", {"master_password": MASTER})
    assert reply == {"version": 1, "id": "req-1", "ok": True, "result": None}
    assert call(adapter, "get_vault_status")["result"] == {"state": "unlocked"}

    record_id = call(adapter, "add_credential", CREDENTIAL)["result"]["record_id"]
    ref = {"record_id": record_id}
    assert call(adapter, "get_credential", ref)["result"] == {**CREDENTIAL, **ref, "url": ""}
    listed = call(adapter, "list_credentials")
    assert listed["result"] == [{**ref, "title": "Mail", "username": "alice", "url": ""}]
    assert call(adapter, "update_credential", CREDENTIAL | ref | {"title": "Work"})["ok"]
    assert call(adapter, "lock_vault")["ok"]
    assert service._dek is None
    assert_error(call(adapter, "get_credential", ref), "VAULT_LOCKED")
    assert call(adapter, "shutdown")["ok"]

    reopened, _ = open_adapter()
    assert_error(call(reopened, "get_credential", ref), "VAULT_LOCKED")
    assert call(reopened, "unlock_vault", {"master_password": MASTER})["ok"]
    assert call(reopened, "get_credential", ref)["result"]["title"] == "Work"
    assert call(reopened, "delete_credential", ref)["ok"]
    assert_error(call(reopened, "get_credential", ref), "CREDENTIAL_NOT_FOUND")
    assert call(reopened, "list_credentials")["result"] == []
    for secret in (MASTER, PASSWORD, TOKEN):
        assert secret not in path.read_text(encoding="utf-8")
        assert secret not in caplog.text


@pytest.mark.parametrize("restriction", [
    "LOCKED", "AUTH_PENDING", "SUSPICIOUS", "REAUTH_REQUIRED", "REVOKED", "EXPIRED",
    "unknown", "expired", "revoked", "offline", "timeout", "401", "403", "malformed", "owner",
])
@pytest.mark.parametrize("operation", [
    "get_vault_status", "create_vault", "unlock_vault", "list_credentials",
    "get_credential", "add_credential", "update_credential", "delete_credential",
])
def test_backend_restrictions_deny_all_protected_operations(environment, restriction, operation):
    open_adapter, snapshot, network, path = environment
    adapter, service = open_adapter()
    create_and_unlock(adapter)
    ref = call(adapter, "add_credential", CREDENTIAL)["result"]
    before = path.read_bytes()
    if restriction == "expired":
        snapshot["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    elif restriction == "revoked":
        snapshot["revoked_at"] = datetime.now(timezone.utc).isoformat()
    elif restriction == "offline":
        network["online"] = False
    elif restriction in {"timeout", "malformed"}:
        network[restriction] = True
    elif restriction in {"401", "403"}:
        network["status"] = int(restriction)
    elif restriction == "owner":
        snapshot["user_id"] = "different-owner"
    else:
        snapshot["state"] = restriction
    payloads = {
        "get_credential": ref, "get_vault_status": None, "list_credentials": None,
        "create_vault": {"master_password": MASTER}, "unlock_vault": {"master_password": MASTER},
        "add_credential": CREDENTIAL, "update_credential": CREDENTIAL | ref,
        "delete_credential": ref,
    }
    # Each operation is the first direct request against a still-unlocked vault.
    assert service.is_unlocked
    assert_error(call(adapter, operation, payloads[operation]), "UNAUTHORIZED_SESSION")
    assert service._dek is None
    assert path.read_bytes() == before
    assert call(adapter, "lock_vault")["ok"]
    assert call(adapter, "logout")["ok"]


def test_renderer_trust_claim_cannot_restore_restricted_read(environment):
    open_adapter, snapshot, _, _ = environment
    adapter, _ = open_adapter()
    create_and_unlock(adapter)
    ref = call(adapter, "add_credential", CREDENTIAL)["result"]
    assert call(adapter, "get_credential", ref)["result"]["password"] == PASSWORD
    snapshot["state"] = "REAUTH_REQUIRED"

    with pytest.raises(InvalidRequest) as rejected:
        call(adapter, "get_credential", ref | {"state": "TRUSTED", "authenticated": True})
    assert rejected.value.code == "INVALID_REQUEST"
    assert_error(call(adapter, "get_credential", ref), "UNAUTHORIZED_SESSION")


def test_new_reauthentication_generation_cannot_inherit_unlocked_vault(environment):
    open_adapter, snapshot, _, _ = environment
    adapter, service = open_adapter()
    create_and_unlock(adapter)
    ref = call(adapter, "add_credential", CREDENTIAL)["result"]
    snapshot["last_reauth_at"] = datetime.now(timezone.utc).isoformat()
    assert_error(call(adapter, "get_credential", ref), "VAULT_LOCKED")
    assert service._dek is None
    assert call(adapter, "get_vault_status")["result"] == {"state": "locked"}
    assert_error(call(adapter, "unlock_vault", {"master_password": "incorrect"}), "UNLOCK_FAILED")
    assert call(adapter, "unlock_vault", {"master_password": MASTER})["ok"]
    assert call(adapter, "get_credential", ref)["result"]["password"] == PASSWORD


def test_untrusted_create_and_logout_are_fail_closed(environment):
    open_adapter, snapshot, _, path = environment
    adapter, _ = open_adapter()
    snapshot["state"] = "AUTH_PENDING"
    assert_error(call(adapter, "create_vault", {"master_password": MASTER}), "UNAUTHORIZED_SESSION")
    assert not path.exists()
    snapshot["state"] = "TRUSTED"
    create_and_unlock(adapter)
    assert call(adapter, "logout")["ok"]
    assert_error(call(adapter, "unlock_vault", {"master_password": MASTER}), "UNAUTHORIZED_SESSION")


@pytest.mark.parametrize("operation", ["restrict_session", "shutdown"])
def test_host_control_locks_and_retires_active_binding(environment, operation):
    open_adapter, _, _, path = environment
    adapter, service = open_adapter()
    create_and_unlock(adapter)
    saved = path.read_bytes()
    assert call(adapter, operation)["ok"]
    assert service._dek is None
    assert path.read_bytes() == saved
    assert_error(call(adapter, "list_credentials"), "UNAUTHORIZED_SESSION")


@pytest.mark.parametrize(("problem", "code"), [
    (OSError, "STORAGE_FAILURE"),
    (vault_service.VaultFormatError, "INTEGRITY_FAILURE"),
    (RuntimeError, "INTERNAL_ERROR"),
])
def test_errors_never_return_exception_text(environment, monkeypatch, caplog, problem, code):
    open_adapter, _, _, _ = environment
    adapter, service = open_adapter()
    create_and_unlock(adapter)

    def fail():
        raise problem(f"{MASTER} {PASSWORD} {TOKEN} /private/vault.json")

    monkeypatch.setattr(service, "list_credentials", fail)
    assert_error(call(adapter, "list_credentials"), code)
    assert caplog.text == ""


@pytest.mark.parametrize("scenario", [
    "unlock-logout", "read-expiry", "read-revoke", "read-restriction", "read-outage", "read-new-login",
])
def test_pending_operation_is_denied_at_return_checkpoint(environment, monkeypatch, scenario):
    open_adapter, snapshot, network, _ = environment
    adapter, service = open_adapter()
    create_and_unlock(adapter)
    ref = call(adapter, "add_credential", CREDENTIAL)["result"]
    paused, resume, invalidated = Event(), Event(), Event()
    target = "derive_key" if scenario == "unlock-logout" else "decrypt_credential"
    crypto = getattr(vault_service, target)

    def delayed(*args, **kwargs):
        result = crypto(*args, **kwargs)
        paused.set()
        if not resume.wait(timeout=5):
            raise TimeoutError("Test operation was not released")
        return result

    monkeypatch.setattr(vault_service, target, delayed)
    close = adapter._authority.close

    def signal_close():
        close()
        invalidated.set()

    monkeypatch.setattr(adapter._authority, "close", signal_close)
    with ThreadPoolExecutor(max_workers=2) as executor:
        if scenario == "unlock-logout":
            old_result = executor.submit(call, adapter, "unlock_vault", {"master_password": MASTER})
        else:
            old_result = executor.submit(call, adapter, "get_credential", ref)
        try:
            assert paused.wait(timeout=5)
            if scenario == "read-revoke":
                snapshot["state"] = "REVOKED"
            elif scenario == "read-expiry":
                snapshot["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
            elif scenario == "read-restriction":
                snapshot["state"] = "REAUTH_REQUIRED"
            elif scenario == "read-outage":
                network["online"] = False
            else:
                logout = executor.submit(call, adapter, "logout")
                assert invalidated.wait(timeout=5)
                if scenario == "read-new-login":
                    snapshot["session_id"] = "session-b"
                    new_adapter, _ = open_adapter()
                    assert_error(call(new_adapter, "get_credential", ref), "VAULT_LOCKED")
        finally:
            resume.set()
        assert_error(old_result.result(timeout=5), "UNAUTHORIZED_SESSION")
        if scenario in {"unlock-logout", "read-new-login"}:
            assert logout.result(timeout=5)["ok"]
    assert service._dek is None


def test_pipe_logout_interrupts_pending_unlock(environment, monkeypatch):
    open_adapter, _, _, _ = environment
    adapter, service = open_adapter()
    create_and_unlock(adapter)
    paused, resume, retired = Event(), Event(), Event()
    derive = vault_service.derive_key
    discard_token = adapter._authority.close
    requests, responses = Queue(), Queue()

    def delay_derivation(*args):
        paused.set()
        if not resume.wait(timeout=5):
            raise TimeoutError("The pipe test did not release Argon2id")
        return derive(*args)

    def signal_retirement():
        discard_token()
        retired.set()

    class Source:
        def readline(self, size):
            return requests.get(timeout=5)[:size]

    class Sink:
        def write(self, data):
            responses.put(json.loads(data))

        def flush(self):
            pass

    monkeypatch.setattr(vault_service, "derive_key", delay_derivation)
    monkeypatch.setattr(adapter._authority, "close", signal_retirement)
    with ThreadPoolExecutor(max_workers=1) as executor:
        worker = executor.submit(serve, adapter, Source(), Sink())
        requests.put(frame("unlock_vault", {"master_password": MASTER}, "old") + b"\n")
        try:
            assert paused.wait(timeout=5)
            requests.put(frame("list_credentials", id_="overlap") + b"\n")
            assert responses.get(timeout=5)["error"]["code"] == "BUSY"
            requests.put(frame("logout", id_="logout") + b"\n")
            assert retired.wait(timeout=5)
        finally:
            resume.set()
            requests.put(b"")
        worker.result(timeout=5)

    replies = {reply["id"]: reply for reply in (responses.get_nowait(), responses.get_nowait())}
    assert replies["old"]["error"]["code"] == "UNAUTHORIZED_SESSION"
    assert replies["logout"]["ok"]
    assert service._dek is None


@pytest.mark.parametrize("oversized", [False, True])
def test_subprocess_framing(tmp_path, oversized):
    process = subprocess.Popen(
        [sys.executable, "-u", "-m", "apps.desktop.services.vault_worker",
         str(tmp_path / "vault.json"), "http://127.0.0.1:8000"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    with process, ThreadPoolExecutor(max_workers=1) as executor:
        def exchange(raw):
            process.stdin.write(raw + b"\n")
            process.stdin.flush()
            return json.loads(process.stdout.readline())

        def receive(raw):
            return executor.submit(exchange, raw).result(timeout=10)

        try:
            assert receive(json.dumps({"version": 1, **BINDING}).encode()) == {
                "version": 1, "id": None, "ok": True, "result": None,
            }
            assert receive(frame("lock_vault"))["ok"]
            assert receive(b"{")["error"]["code"] == "INVALID_REQUEST"
            if oversized:
                assert receive(b"x" * (MAX_REQUEST_BYTES + 1))["error"]["code"] == "REQUEST_TOO_LARGE"
            else:
                assert receive(frame("shutdown"))["ok"]
            assert process.wait(timeout=10) == 0
            assert process.stderr.read() == b""
        finally:
            if process.poll() is None:
                process.kill()


@pytest.mark.parametrize("restriction", [
    "SUSPICIOUS", "LOCKED", "REAUTH_REQUIRED", "REVOKED", "expired", "offline", "recovered-generation",
])
def test_idle_worker_locks_without_a_vault_request(environment, restriction):
    open_adapter, snapshot, network, _ = environment
    adapter, service = open_adapter()
    create_and_unlock(adapter)
    requests, responses = Queue(), Queue()

    class Source:
        def readline(self, size):
            return requests.get(timeout=5)[:size]

    class Sink:
        def write(self, data):
            responses.put(json.loads(data))

        def flush(self):
            pass

    with ThreadPoolExecutor(max_workers=1) as executor:
        worker = executor.submit(serve, adapter, Source(), Sink(), policy_interval=0.01)
        try:
            if restriction == "offline":
                network["online"] = False
            elif restriction == "expired":
                snapshot["expires_at"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
            elif restriction == "recovered-generation":
                snapshot["last_reauth_at"] = datetime.now(timezone.utc).isoformat()
            else:
                snapshot["state"] = restriction

            assert responses.get(timeout=5) == {"version": 1, "event": "session_invalidated"}
            assert_error(call(adapter, "list_credentials"), "UNAUTHORIZED_SESSION")
        finally:
            requests.put(b"")
        worker.result(timeout=5)

    adapter.retire(shutdown=True)
    adapter.retire(shutdown=True)
    assert service._dek is None
    network["online"] = True
    snapshot["state"] = "TRUSTED"
    assert_error(call(adapter, "unlock_vault", {"master_password": MASTER}), "UNAUTHORIZED_SESSION")

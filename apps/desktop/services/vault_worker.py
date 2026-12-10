"""Private stdio worker. Launch with a trusted vault path and backend origin."""

import json
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event, Lock, Thread
from typing import BinaryIO

import httpx

from contracts.vault_messages import (
    CONTROL_OPERATIONS,
    MAX_REQUEST_BYTES,
    VERSION,
    InvalidRequest,
    VaultRequest,
    decode_object,
    failure,
    parse_request,
    success,
)
from packages.security.vault.adapter import VaultAdapter
from packages.security.vault.service import VaultService
from packages.security.vault.session_authority import BackendSessionAuthority
from packages.security.vault.storage import JsonVaultStorage


def _read_frame(source: BinaryIO) -> bytes | None:
    line = source.readline(MAX_REQUEST_BYTES + 2)
    if not line:
        return None
    if len(line) > MAX_REQUEST_BYTES + 1:
        raise InvalidRequest("REQUEST_TOO_LARGE")
    if not line.endswith(b"\n"):
        raise InvalidRequest()
    return line[:-1]


def _write_response(sink: BinaryIO, response: dict) -> None:
    sink.write(json.dumps(response, ensure_ascii=True, separators=(",", ":")).encode("ascii") + b"\n")
    sink.flush()


def _session_binding(source: BinaryIO) -> dict:
    raw = _read_frame(source)
    if raw is None:
        raise InvalidRequest()
    data = decode_object(raw)
    if data.keys() != {"version", "session_id", "user_id", "bearer_token"}:
        raise InvalidRequest()
    if type(data["version"]) is not int or data.pop("version") != VERSION:
        raise InvalidRequest("UNSUPPORTED_VERSION")
    for key, value in data.items():
        limit = 4096 if key == "bearer_token" else 128
        if not isinstance(value, str) or not re.fullmatch(rf"[!-~]{{1,{limit}}}", value):
            raise InvalidRequest()
    if not re.fullmatch(r"[A-Za-z0-9_-]+", data["session_id"]):
        raise InvalidRequest()
    return data


def serve(
    adapter: VaultAdapter, source: BinaryIO, sink: BinaryIO, *, policy_interval: float = 5,
) -> None:
    """Read control messages and check policy even while the vault is idle."""
    output = Lock()
    stopped = Event()
    busy = False

    def watch_policy() -> None:
        while not stopped.wait(policy_interval):
            try:
                permitted = adapter.idle_policy_permitted()
            except Exception:
                permitted = False
            if permitted:
                continue
            invalidated = False
            try:
                with output:
                    if stopped.is_set() or adapter.retired:
                        return
                    adapter.invalidate_session()
                    invalidated = True
                    _write_response(sink, {"version": VERSION, "event": "session_invalidated"})
            except OSError:
                # A disconnected native host cannot receive the event.
                pass
            finally:
                if invalidated:
                    adapter.retire(shutdown=True)
            return

    def send(response: dict, *, operation_finished: bool = False) -> None:
        nonlocal busy
        with output:
            if adapter.retired:
                response = failure(response["id"], "UNAUTHORIZED_SESSION")
            if operation_finished:
                busy = False
            _write_response(sink, response)

    def run(request: VaultRequest) -> None:
        send(adapter.dispatch(request), operation_finished=True)

    watcher = Thread(target=watch_policy, name="vault-policy")
    watcher.start()
    with ThreadPoolExecutor(max_workers=1) as executor:
        try:
            while True:
                try:
                    raw = _read_frame(source)
                except InvalidRequest as exc:
                    # An invalid frame can leave unread bytes. Retire the channel.
                    adapter.retire(shutdown=True)
                    with output:
                        _write_response(sink, failure(None, exc.code))
                    return
                if raw is None:
                    return
                try:
                    request = parse_request(raw)
                except InvalidRequest as exc:
                    send(failure(exc.request_id, exc.code))
                    continue
                if request.operation in CONTROL_OPERATIONS:
                    response = adapter.dispatch(request)
                    with output:
                        _write_response(sink, response)
                    return
                with output:
                    available = not busy
                    if available:
                        busy = True
                if available:
                    executor.submit(run, request)
                else:
                    send(failure(request.request_id, "BUSY"))
        finally:
            stopped.set()
            if not adapter.retired:
                adapter.retire(shutdown=True)
            watcher.join()


def main() -> int:
    source, sink = sys.stdin.buffer, sys.stdout.buffer
    try:
        if len(sys.argv) != 3:
            raise InvalidRequest()
        path = Path(sys.argv[1])
        origin = httpx.URL(sys.argv[2])
        if (
            not path.is_absolute() or not origin.host or origin.userinfo
            or origin.query or origin.fragment or origin.path != "/"
        ):
            raise InvalidRequest()
        with httpx.Client(base_url=origin, timeout=5, trust_env=False) as client:
            authority = BackendSessionAuthority(client=client, **_session_binding(source))
            try:
                path.lstat()
                exists = True
            except FileNotFoundError:
                exists = False
            adapter = VaultAdapter(VaultService(JsonVaultStorage(path)), authority, vault_exists=exists)
            _write_response(sink, success(None))
            serve(adapter, source, sink)
    except InvalidRequest as exc:
        code = exc.code
    except BrokenPipeError:
        return 1
    except Exception:
        code = "INTERNAL_ERROR"
    else:
        return 0
    try:
        _write_response(sink, failure(None, code))
    except BrokenPipeError:
        pass
    return 1


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Disposable Native Messaging host for browser tests. Not the real desktop bridge.

State comes from the JSON file named by HEISENBERG_FAKE_HOST_STATE:
  {"locked": false, "logins": {"<origin>": [{"record_id": "r1", "title": "...", "username": "...", "password": "..."}]}}
Optional keys: "session_expired" (UNAUTHORIZED_SESSION), "restricted" (risk restriction, reported
as VAULT_LOCKED like the desktop does), "bridge_down" (BRIDGE_UNAVAILABLE, as when the app is closed), "fill_delay_ms" (wait before a fill is answered, and read
the state only after the wait so a test can change it while the request is in flight), "confirm"
(every fill needs a fingerprint), "fill_code" (refuse every fill with this code).
Every request is appended to HEISENBERG_FAKE_HOST_LOG so tests can prove what the page flow asked for.
"""

import json
import os
import struct
import sys
import time


def main() -> None:
    # Like the real host: answer every request until the input closes.
    while True:
        header = sys.stdin.buffer.read(4)
        if len(header) != 4:
            return
        request = json.loads(sys.stdin.buffer.read(struct.unpack("=I", header)[0]))
        answer(request)


def answer(request: dict) -> None:
    if request.get("action") == "status":
        with open(os.environ["HEISENBERG_FAKE_HOST_STATE"], encoding="utf-8") as state_file:
            state = json.load(state_file)
        data = json.dumps({"ok": True, **state.get("session", {"state": "trusted", "restrictionId": 0, "epoch": "test"})}).encode()
        sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
        sys.stdout.buffer.flush()
        return
    with open(os.environ["HEISENBERG_FAKE_HOST_LOG"], "a", encoding="utf-8") as log:
        log.write(json.dumps({"action": request.get("action"), "origin": request.get("origin")}) + "\n")
    def read_state() -> dict:
        with open(os.environ["HEISENBERG_FAKE_HOST_STATE"], encoding="utf-8") as state_file:
            return json.load(state_file)

    if request.get("action") == "fill":
        time.sleep(read_state().get("fill_delay_ms", 0) / 1000)
    state = read_state()
    origin = request.get("origin")
    logins = state["logins"].get(origin, [])
    if state.get("bridge_down"):
        reply = {"ok": False, "code": "BRIDGE_UNAVAILABLE"}
    elif state.get("session_expired"):
        reply = {"ok": False, "code": "UNAUTHORIZED_SESSION"}
    elif state.get("locked") or state.get("restricted"):
        reply = {"ok": False, "code": "VAULT_LOCKED"}
    elif request.get("action") == "fill" and state.get("fill_code"):
        reply = {"ok": False, "code": state["fill_code"]}
    elif request.get("action") == "list":
        reply = {"ok": True, "entries": []} if not logins else {
            "ok": True, "ticket": f"ticket-{origin}",
            "entries": [{"record_id": item["record_id"], "title": item["title"]} for item in logins],
            **({"confirm": True} if state.get("confirm") else {}),
        }
    elif request.get("action") == "fill" and request.get("ticket") == f"ticket-{origin}":
        match = next((item for item in logins if item["record_id"] == request.get("record_id")), None)
        reply = {"ok": False, "code": "SELECTION_EXPIRED"} if not match else {
            "ok": True, "username": match["username"], "password": match["password"],
            "expiresAt": int(state.get("now_ms", 0)) or 9_999_999_999_999,
        }
    else:
        reply = {"ok": False, "code": "INVALID_REQUEST"}
    data = json.dumps(reply).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(data)) + data)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()

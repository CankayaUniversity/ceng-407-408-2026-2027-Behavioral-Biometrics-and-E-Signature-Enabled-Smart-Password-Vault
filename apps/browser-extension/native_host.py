#!/usr/bin/env python3
"""Chromium Native Messaging host for the user's local Heisenberg desktop socket.

It answers every request it receives until its input closes."""

import json
import os
from pathlib import Path
import re
import socket
import stat
import struct
import sys


MAX_REQUEST = 8191
MAX_RESPONSE = 1_000_000


def exchange(message: dict) -> dict:
    # A private local socket requires both owner checks and Unix socket support.
    if not hasattr(os, "getuid") or not hasattr(socket, "AF_UNIX"):
        return {"ok": False, "code": "BRIDGE_UNAVAILABLE"}
    directory = Path(os.environ.get("HEISENBERG_AUTOFILL_DIRECTORY", f"/tmp/heisenberg-autofill-{os.getuid()}"))
    info = directory.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise ValueError("Unsafe local endpoint")
    with (directory / "active").open(encoding="ascii") as pointer:
        name = pointer.read(17)
    if not re.fullmatch(r"[0-9a-f]{16}", name):
        raise ValueError("Invalid local endpoint")
    payload = json.dumps(message, ensure_ascii=False).encode()
    if len(payload) > MAX_REQUEST:
        return {"ok": False, "code": "INVALID_REQUEST"}
    with socket.socket(socket.AF_UNIX) as client:
        # A fill can wait for the person to scan a finger.
        client.settimeout(45 if message.get("action") == "fill" else 10)
        client.connect(str(directory / name))
        client.sendall(payload + b"\n")
        with client.makefile("rb") as stream:
            response = stream.readline(MAX_RESPONSE + 1)
    if len(response) > MAX_RESPONSE or not response.endswith(b"\n"):
        raise ValueError("Invalid local response")
    data = json.loads(response)
    if not isinstance(data, dict):
        raise ValueError("Invalid local response")
    return data


def reply_to(message: dict) -> dict:
    try:
        return exchange(message)
    except (OSError, ValueError, TypeError):
        return {"ok": False, "code": "BRIDGE_UNAVAILABLE"}


def send(result: dict) -> None:
    reply = json.dumps(result, ensure_ascii=False).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(reply)) + reply)
    sys.stdout.buffer.flush()


def main() -> None:
    # sendNativeMessage ends the host after one reply (stdin closes). A port
    # opened with connectNative keeps it running, so the extension can ask for
    # the session status again and again over one process.
    stream = sys.stdin.buffer
    while True:
        header = stream.read(4)
        if len(header) != 4:
            return
        size = struct.unpack("=I", header)[0]
        if not 0 < size <= MAX_REQUEST:
            # The stream cannot be resynchronised after a bad length.
            send({"ok": False, "code": "BRIDGE_UNAVAILABLE"})
            return
        payload = stream.read(size)
        if len(payload) != size:
            send({"ok": False, "code": "BRIDGE_UNAVAILABLE"})
            return
        try:
            message = json.loads(payload)
            result = reply_to(message) if isinstance(message, dict) else {"ok": False, "code": "BRIDGE_UNAVAILABLE"}
        except (ValueError, TypeError):
            result = {"ok": False, "code": "BRIDGE_UNAVAILABLE"}
        send(result)


if __name__ == "__main__":
    main()

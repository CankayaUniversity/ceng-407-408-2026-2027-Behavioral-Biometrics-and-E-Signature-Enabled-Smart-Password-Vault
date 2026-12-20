#!/usr/bin/env python3
"""Chromium Native Messaging host for the user's local Heisenberg desktop socket."""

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
        client.settimeout(10)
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


def main() -> None:
    stream = sys.stdin.buffer
    try:
        header = stream.read(4)
        if len(header) != 4:
            return
        size = struct.unpack("=I", header)[0]
        if not 0 < size <= MAX_REQUEST:
            raise ValueError("Invalid request size")
        payload = stream.read(size)
        if len(payload) != size:
            raise ValueError("Incomplete request")
        message = json.loads(payload)
        if not isinstance(message, dict):
            raise ValueError("Invalid request")
        result = exchange(message)
    except (OSError, ValueError, TypeError):
        result = {"ok": False, "code": "BRIDGE_UNAVAILABLE"}
    reply = json.dumps(result, ensure_ascii=False).encode()
    sys.stdout.buffer.write(struct.pack("=I", len(reply)) + reply)
    sys.stdout.buffer.flush()


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""Serve the demo pages on two loopback origins for the autofill checks.

Port 8765 is the site that has the saved login. Port 8766 is a different origin
with the same pages, so Heisenberg must stay silent there. Stop with Ctrl+C.
Other ports: python3 serve.py FIRST_PORT SECOND_PORT
"""

from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import socketserver
import sys
import threading

HOST = "127.0.0.1"
DEFAULT_PORTS = (8765, 8766)


class LoopbackServer(ThreadingHTTPServer):
    def server_bind(self) -> None:
        # The stock bind does a reverse DNS lookup that can stall for a long time.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = HOST, self.server_address[1]


def main(argv: list[str]) -> int:
    try:
        ports = tuple(int(value) for value in argv) or DEFAULT_PORTS
        if len(ports) != 2 or len(set(ports)) != 2 or not all(1024 <= port <= 65535 for port in ports):
            raise ValueError
    except ValueError:
        print("Usage: serve.py [FIRST_PORT SECOND_PORT] with two different ports from 1024 to 65535.", file=sys.stderr)
        return 2
    handler = partial(SimpleHTTPRequestHandler, directory=str(Path(__file__).resolve().parent))
    servers = []
    try:
        for port in ports:
            servers.append(LoopbackServer((HOST, port), handler))
    except OSError as error:
        for server in servers:
            server.server_close()
        print(f"Cannot listen on {HOST}:{port} ({error.strerror}). Stop whatever uses it and try again.", file=sys.stderr)
        return 2
    for server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"Saved-login site:  http://{HOST}:{ports[0]}/")
    print(f"Decoy form:        http://{HOST}:{ports[0]}/decoy.html")
    print(f"Different origin:  http://{HOST}:{ports[1]}/  (no suggestion expected)")
    print("Press Ctrl+C to stop.")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

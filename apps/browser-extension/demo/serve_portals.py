#!/usr/bin/env python3
"""Three fictional campus portals on loopback, for the sign-in and takeover demo.

Each portal is its own origin (its own port) with a real session cookie, so the
browser extension treats them as three different sites and a cleared cookie
really ends the session. Everything is synthetic. Nothing leaves this machine.

Run:    python3 serve_portals.py
Ports:  python3 serve_portals.py MAIL_PORT WEBONLINE_PORT SQL_PORT
Stop with Ctrl+C.
"""

from dataclasses import dataclass
from html import escape
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_urlsafe
from urllib.parse import parse_qs, urlsplit
import json
import socketserver
import sys
import threading

HOST = "127.0.0.1"
ROOT = Path(__file__).resolve().parent / "portal_pages"
ACCOUNTS = Path(__file__).resolve().parent / "portal_accounts.json"
MAX_BODY = 4096
SHARED_STATIC = {"portal.js": "text/javascript; charset=utf-8"}


@dataclass(frozen=True)
class Portal:
    key: str
    title: str
    port: int
    username: str
    password: str  # Synthetic, read from portal_accounts.json. Never printed.
    cookie: str


def portals(ports):
    accounts = json.loads(ACCOUNTS.read_text(encoding="utf-8"))["portals"]
    spec = (
        ("mail", "Kampüs Posta", "demo_mail_sid"),
        ("webonline", "Webonline", "demo_webonline_sid"),
        ("sql", "SQL Öğrenci Bilgi Sistemi", "demo_sql_sid"),
    )
    return tuple(
        Portal(key, title, port, accounts[key]["username"], accounts[key]["password"], cookie)
        for (key, title, cookie), port in zip(spec, ports)
    )


class LoopbackServer(ThreadingHTTPServer):
    daemon_threads = True

    def server_bind(self) -> None:
        # The stock bind does a reverse DNS lookup that can stall for a long time.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = HOST, self.server_address[1]


class PortalHandler(BaseHTTPRequestHandler):
    portal: Portal
    sessions: dict
    server_version = "HeisenbergDemoPortal"
    sys_version = ""

    # -- helpers -----------------------------------------------------------
    def log_message(self, fmt, *args):  # Never log request bodies or cookies.
        return

    def page(self, name):
        return (ROOT / self.portal.key / name).read_text(encoding="utf-8")

    def session_user(self):
        header = self.headers.get("Cookie")
        if not header:
            return None
        try:
            jar = SimpleCookie(header)
        except Exception:
            return None
        morsel = jar.get(self.portal.cookie)
        return self.sessions.get(morsel.value) if morsel else None

    def send(self, status, body, content_type="text/html; charset=utf-8", headers=()):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            "default-src 'self'; style-src 'self'; script-src 'self'; "
            "frame-ancestors 'none'; form-action 'self'",
        )
        for name, value in headers:
            self.send_header(name, value)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(data)

    def redirect(self, location, headers=()):
        self.send(303, "", headers=(("Location", location), *headers))

    def cookie_header(self, value, expire=False):
        parts = [f"{self.portal.cookie}={value}", "Path=/", "HttpOnly", "SameSite=Lax"]
        if expire:
            parts += ["Max-Age=0", "Expires=Thu, 01 Jan 1970 00:00:00 GMT"]
        return ("Set-Cookie", "; ".join(parts))

    def render(self, name, user="", notice="", status=200):
        html = (
            self.page(name)
            .replace("{{user}}", escape(user))
            .replace("{{initial}}", escape(user[:1].upper()))
            .replace("{{notice}}", notice)
        )
        self.send(status, html)

    # -- routes ------------------------------------------------------------
    def do_GET(self):
        url = urlsplit(self.path)
        if url.path in ("/", "/login"):
            if self.session_user():
                return self.redirect("/home")
            notice = ""
            query = parse_qs(url.query)
            if query.get("expired") == ["1"]:
                notice = '<p class="notice warn" role="alert">Oturumunuz güvenlik nedeniyle sonlandırıldı. Lütfen yeniden doğrulayın.</p>'
            elif query.get("out") == ["1"]:
                notice = '<p class="notice ok" role="status">Çıkış yaptınız.</p>'
            return self.render("login.html", notice=notice)
        if url.path == "/home":
            user = self.session_user()
            return self.render("home.html", user=user) if user else self.redirect("/login")
        if url.path == "/session":
            if self.session_user():
                return self.send(200, '{"active":true}', "application/json")
            return self.send(401, '{"active":false}', "application/json")
        if url.path.startswith("/static/"):
            return self.static(url.path.removeprefix("/static/"))
        self.send(404, "Bulunamadı", "text/plain; charset=utf-8")

    do_HEAD = do_GET

    def static(self, name):
        if name in SHARED_STATIC:
            body = (ROOT / name).read_bytes()
            return self.send(200, body, SHARED_STATIC[name], (("Cache-Control", "no-cache"),))
        allowed = {"portal.css": "text/css; charset=utf-8", "portal-page.js": "text/javascript; charset=utf-8"}
        if name in allowed and (ROOT / self.portal.key / name).is_file():
            body = (ROOT / self.portal.key / name).read_bytes()
            return self.send(200, body, allowed[name])
        self.send(404, "Bulunamadı", "text/plain; charset=utf-8")

    def do_POST(self):
        path = urlsplit(self.path).path
        if path == "/logout":
            header = self.headers.get("Cookie", "")
            try:
                morsel = SimpleCookie(header).get(self.portal.cookie)
            except Exception:
                morsel = None
            if morsel:
                self.sessions.pop(morsel.value, None)
            return self.redirect("/login?out=1", (self.cookie_header("", expire=True),))
        if path != "/login":
            return self.send(404, "Bulunamadı", "text/plain; charset=utf-8")
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = -1
        if not 0 <= length <= MAX_BODY:
            return self.send(413, "Çok büyük", "text/plain; charset=utf-8")
        fields = parse_qs(self.rfile.read(length).decode("utf-8", "replace"))
        username = (fields.get("username") or [""])[0]
        password = (fields.get("password") or [""])[0]
        if username == self.portal.username and password == self.portal.password:
            token = token_urlsafe(24)
            self.sessions[token] = username
            return self.redirect("/home", (self.cookie_header(token),))
        notice = '<p class="notice err" role="alert">Kullanıcı adı veya parola hatalı.</p>'
        self.render("login.html", notice=notice, status=401)


def make_server(portal: Portal, port: int | None = None) -> LoopbackServer:
    handler = type(
        "Handler",
        (PortalHandler,),
        {"portal": portal, "sessions": {}},
    )
    return LoopbackServer((HOST, portal.port if port is None else port), handler)


def parse_ports(argv):
    ports = tuple(int(value) for value in argv) or (8771, 8772, 8773)
    if len(ports) != 3 or len(set(ports)) != 3 or not all(1024 <= port <= 65535 for port in ports):
        raise ValueError
    return ports


def main(argv: list[str]) -> int:
    try:
        ports = parse_ports(argv)
    except ValueError:
        print("Usage: serve_portals.py [MAIL_PORT WEBONLINE_PORT SQL_PORT] with three different ports from 1024 to 65535.", file=sys.stderr)
        return 2
    servers = []
    try:
        for portal in portals(ports):
            servers.append((portal, make_server(portal)))
    except OSError as error:
        for _, server in servers:
            server.server_close()
        print(f"Cannot listen on {HOST} ({error.strerror}). Stop whatever uses the port and try again.", file=sys.stderr)
        return 2
    for _, server in servers:
        threading.Thread(target=server.serve_forever, daemon=True).start()
    print("Demo portals (synthetic data, loopback only)\n")
    for portal, _ in servers:
        print(f"  {portal.title:<20} http://{HOST}:{portal.port}/")
    print("\nAdd one vault entry per portal (see TESTING.md). Username and password")
    print(f"are in {ACCOUNTS.name}, next to this script:\n")
    print(f"  {'Title':<20} {'Website':<26} Username")
    for portal, _ in servers:
        print(f"  {portal.title:<20} {'http://' + HOST + ':' + str(portal.port):<26} {portal.username}")
    print("\nPress Ctrl+C to stop.")
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        for _, server in servers:
            server.shutdown()
            server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

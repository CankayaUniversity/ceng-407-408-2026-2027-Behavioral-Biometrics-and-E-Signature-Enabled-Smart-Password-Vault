"""Tests for the three demo portals used in the sign-in and takeover demo."""

from html.parser import HTMLParser
import http.client
import importlib.util
from pathlib import Path
import re
import threading

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "apps/browser-extension/demo/serve_portals.py"
spec = importlib.util.spec_from_file_location("serve_portals", SCRIPT)
serve_portals = importlib.util.module_from_spec(spec)
spec.loader.exec_module(serve_portals)


@pytest.fixture
def running():
    """Start all three portals on free ports. Yield {key: (portal, port)}."""
    started = {}
    servers = []
    for portal in serve_portals.portals((1024, 1025, 1026)):
        server = serve_portals.make_server(portal, port=0)
        threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        servers.append(server)
        started[portal.key] = (portal, server.server_address[1])
    yield started
    for server in servers:
        server.shutdown()
        server.server_close()


def call(port, method, path, body=None, cookie=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {}
    if cookie:
        headers["Cookie"] = cookie
    if body is not None:
        headers["Content-Type"] = "application/x-www-form-urlencoded"
    connection.request(method, path, body=body, headers=headers)
    response = connection.getresponse()
    data = response.read().decode("utf-8")
    result = (response.status, {k.lower(): v for k, v in response.getheaders()}, data)
    connection.close()
    return result


def sign_in(portal, port):
    status, headers, _ = call(
        port, "POST", "/login", f"username={portal.username}&password={portal.password}"
    )
    assert status == 303 and headers["location"] == "/home"
    return headers["set-cookie"].split(";")[0]


class FormParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.forms, self.inputs, self.resources = [], [], []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "form":
            self.forms.append(attrs)
        elif tag == "input":
            self.inputs.append(attrs)
        elif tag == "link" and attrs.get("href"):
            self.resources.append(attrs["href"])
        elif tag == "script" and attrs.get("src"):
            self.resources.append(attrs["src"])


@pytest.mark.parametrize("key", ["mail", "webonline", "sql"])
def test_login_form_is_one_post_form_the_extension_can_fill(running, key):
    portal, port = running[key]
    status, _, html = call(port, "GET", "/login")
    parsed = FormParser()
    parsed.feed(html)
    assert status == 200
    assert [(f.get("method", "").lower(), f.get("action")) for f in parsed.forms] == [("post", "/login")]
    assert [i.get("autocomplete") for i in parsed.inputs] == ["username", "current-password"]
    assert [i.get("type") for i in parsed.inputs] == [None, "password"]


@pytest.mark.parametrize("key", ["mail", "webonline", "sql"])
def test_pages_only_load_files_the_portal_serves(running, key):
    portal, port = running[key]
    for path in ("/login",):
        _, _, html = call(port, "GET", path)
        parsed = FormParser()
        parsed.feed(html)
        for resource in parsed.resources:
            assert resource.startswith("/static/"), resource
            assert call(port, "GET", resource)[0] == 200
    cookie = sign_in(portal, port)
    _, _, html = call(port, "GET", "/home", cookie=cookie)
    parsed = FormParser()
    parsed.feed(html)
    for resource in parsed.resources:
        assert resource.startswith("/static/"), resource
        assert call(port, "GET", resource, cookie=cookie)[0] == 200


@pytest.mark.parametrize("key", ["mail", "webonline", "sql"])
def test_session_lifecycle(running, key):
    portal, port = running[key]
    status, headers, _ = call(port, "GET", "/home")
    assert (status, headers["location"]) == (303, "/login")
    assert call(port, "GET", "/session")[0] == 401

    cookie = sign_in(portal, port)
    status, headers, html = call(port, "GET", "/home", cookie=cookie)
    assert status == 200 and portal.username in html and "{{" not in html
    assert call(port, "GET", "/session", cookie=cookie)[0] == 200
    # A signed-in visitor who opens the login page goes straight to the portal.
    assert call(port, "GET", "/login", cookie=cookie)[1]["location"] == "/home"

    status, headers, _ = call(port, "POST", "/logout", "", cookie=cookie)
    assert (status, headers["location"]) == (303, "/login?out=1")
    assert "Max-Age=0" in headers["set-cookie"]
    # The old token is dead on the server, not only removed from the browser.
    assert call(port, "GET", "/session", cookie=cookie)[0] == 401
    assert call(port, "GET", "/home", cookie=cookie)[0] == 303


def test_cookie_is_http_only_and_same_site(running):
    portal, port = running["mail"]
    _, headers, _ = call(port, "POST", "/login", f"username={portal.username}&password={portal.password}")
    cookie = headers["set-cookie"]
    assert cookie.startswith(portal.cookie + "=")
    assert "HttpOnly" in cookie and "SameSite=Lax" in cookie and "Path=/" in cookie


@pytest.mark.parametrize("fields", [
    "username=dogukan.ogan&password=wrong",
    "username=someone&password=Posta-Demo-4821",
    "username=&password=",
    "",
])
def test_wrong_credentials_are_refused_without_a_cookie(running, fields):
    _, port = running["mail"]
    status, headers, html = call(port, "POST", "/login", fields)
    assert status == 401
    assert "set-cookie" not in headers
    assert "hatalı" in html and "<form" in html


def test_submitted_text_is_never_echoed(running):
    _, port = running["mail"]
    _, _, html = call(port, "POST", "/login", "username=%3Cscript%3Ealert(1)%3C%2Fscript%3E&password=x")
    assert "alert(1)" not in html


def test_each_portal_keeps_its_own_session(running):
    mail, mail_port = running["mail"]
    sql, sql_port = running["sql"]
    cookie = sign_in(mail, mail_port)
    assert mail.cookie != sql.cookie
    # Sending the mail cookie to the SQL panel does not sign anyone in.
    assert call(sql_port, "GET", "/session", cookie=cookie)[0] == 401
    # Another portal's credentials do not work here.
    status, _, _ = call(mail_port, "POST", "/login", f"username={sql.username}&password={sql.password}")
    assert status == 401


def test_oversized_login_is_rejected(running):
    _, port = running["mail"]
    assert call(port, "POST", "/login", "username=" + "a" * 10000)[0] == 413


def test_only_listed_files_are_served(running):
    _, port = running["mail"]
    for path in ("/static/../serve_portals.py", "/static/home.html", "/static/%2e%2e/serve_portals.py", "/nope"):
        assert call(port, "GET", path)[0] == 404, path


def test_pages_carry_restrictive_headers(running):
    _, port = running["mail"]
    _, headers, _ = call(port, "GET", "/login")
    assert headers["cache-control"] == "no-store"
    assert headers["x-content-type-options"] == "nosniff"
    csp = headers["content-security-policy"]
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "form-action 'self'" in csp


def test_demo_accounts_look_synthetic_and_are_not_shared():
    portals = serve_portals.portals((1024, 1025, 1026))
    assert len({p.password for p in portals}) == 3
    assert len({p.cookie for p in portals}) == 3
    assert all("Demo" in p.password for p in portals)


def test_ports_must_be_three_different_values():
    assert serve_portals.parse_ports([]) == (8771, 8772, 8773)
    for bad in (["8771", "8772"], ["8771", "8771", "8772"], ["80", "8772", "8773"], ["x", "y", "z"]):
        with pytest.raises(ValueError):
            serve_portals.parse_ports(bad)


def test_templates_are_complete():
    for key in ("mail", "webonline", "sql"):
        for name in ("login.html", "home.html", "portal.css"):
            text = (serve_portals.ROOT / key / name).read_text(encoding="utf-8")
            assert text.strip()
        for name in ("login.html", "home.html"):
            text = (serve_portals.ROOT / key / name).read_text(encoding="utf-8")
            assert set(re.findall(r"{{(\w+)}}", text)) <= {"user", "initial", "notice"}


def test_accounts_come_from_the_example_file_and_are_never_printed():
    source = SCRIPT.read_text(encoding="utf-8")
    assert ".password" not in source.split("def main", 1)[1]
    accounts = serve_portals.ACCOUNTS.read_text(encoding="utf-8")
    assert all(p.password in accounts and p.username in accounts for p in serve_portals.portals((1024, 1025, 1026)))

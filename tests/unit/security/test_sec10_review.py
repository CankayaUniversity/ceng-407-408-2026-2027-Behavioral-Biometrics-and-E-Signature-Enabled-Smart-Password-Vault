"""Offline checks for the SEC-10 evidence collector."""

import io
import json
import sys
from importlib.metadata import PackageNotFoundError

import pytest

from scripts import sec10_review as review


def test_inventory_is_local_by_default(monkeypatch, capsys):
    monkeypatch.setattr(sys, "argv", ["sec10_review"])
    monkeypatch.setattr(review, "urlopen", lambda *a, **kw: pytest.fail("unexpected network call"))
    monkeypatch.setattr(review, "version", lambda name: "1.0")
    monkeypatch.setattr(review, "derive_key", lambda *args: b"test-only-secret")
    assert review.main() == 0
    raw = capsys.readouterr().out
    assert "test-only-secret" not in raw and "synthetic benchmark" not in raw
    report = json.loads(raw)
    assert report["argon2id"]["samples"] == 10
    assert all(row["status"] == "not_checked" for row in report["packages"].values())


@pytest.mark.parametrize(("payload", "expected", "code"), [
    ({"vulnerabilities": []}, "none_listed", 0),
    ({"vulnerabilities": [{"id": "test-1", "withdrawn": "2026-01-01"}]}, "none_listed", 0),
    ({"vulnerabilities": [{"id": "test-2"}]}, "review", 1),
    ({"vulnerabilities": [{}]}, "unavailable", 2),
    ({"vulnerabilities": None}, "unavailable", 2),
    ({"info": {"version": "other"}, "vulnerabilities": []}, "unavailable", 2),
    ({}, "unavailable", 2),
])
def test_release_lookup(monkeypatch, capsys, payload, expected, code):
    def fetch(url, timeout):
        assert url.startswith("https://pypi.org/pypi/") and url.endswith("/1.0/json")
        return io.BytesIO(json.dumps({"info": {"version": "1.0"}} | payload).encode())

    monkeypatch.setattr(sys, "argv", ["sec10_review", "--advisories"])
    monkeypatch.setattr(review, "urlopen", fetch)
    monkeypatch.setattr(review, "version", lambda name: "1.0")
    monkeypatch.setattr(review, "measure_default", lambda: {})
    assert review.main() == code
    rows = json.loads(capsys.readouterr().out)["packages"]
    assert all(row["status"] == expected for row in rows.values())


def test_missing_package_and_timeout_are_explicit(monkeypatch):
    def installed(name):
        if name == "httpx":
            raise PackageNotFoundError(name)
        return "1.0"

    def offline(url, timeout):
        raise TimeoutError("private path")

    monkeypatch.setattr(review, "version", installed)
    monkeypatch.setattr(review, "urlopen", offline)
    rows = review.inventory(True)
    assert rows["httpx"] == {"status": "missing"}
    assert rows["cryptography"] == {"version": "1.0", "status": "unavailable", "error": "TimeoutError"}

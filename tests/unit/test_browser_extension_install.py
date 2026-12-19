"""Tests for the browser extension's native host installer."""

import base64
import hashlib
import importlib.util
import json
from pathlib import Path
import stat
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[2] / "apps" / "browser-extension" / "install_host.py"
spec = importlib.util.spec_from_file_location("install_host", SCRIPT)
install_host = importlib.util.module_from_spec(spec)
spec.loader.exec_module(install_host)


def run(home: Path, *argv: str) -> int:
    return install_host.main(list(argv), home=home)


def make_browser(home: Path, name: str) -> None:
    (home / "Library" / "Application Support" / install_host.BROWSER_DIRECTORIES[name]).mkdir(parents=True)


def manifest_path(home: Path, name: str) -> Path:
    return install_host.Layout(home).manifest(name)


def test_extension_id_comes_from_the_pinned_manifest_key():
    manifest = json.loads((SCRIPT.parent / "chromium" / "manifest.json").read_text())
    digest = hashlib.sha256(base64.b64decode(manifest["key"])).hexdigest()[:32]
    expected = "".join(chr(ord("a") + int(character, 16)) for character in digest)
    assert install_host.extension_id_from_manifest() == expected
    assert len(expected) == 32 and set(expected) <= set("abcdefghijklmnop")


def test_installs_for_every_browser_that_has_a_profile(tmp_path, capsys):
    make_browser(tmp_path, "chrome")
    make_browser(tmp_path, "edge")
    assert run(tmp_path) == 0
    extension_id = install_host.extension_id_from_manifest()
    for browser in ("chrome", "edge"):
        config = json.loads(manifest_path(tmp_path, browser).read_text())
        assert config["name"] == install_host.HOST
        assert config["allowed_origins"] == [f"chrome-extension://{extension_id}/"]
        if sys.platform != "win32":  # Windows has no POSIX permission bits.
            assert stat.S_IMODE(manifest_path(tmp_path, browser).stat().st_mode) == 0o600
    executable = install_host.Layout(tmp_path).executable
    if sys.platform != "win32":
        assert stat.S_IMODE(executable.stat().st_mode) == 0o700
    assert json.loads(manifest_path(tmp_path, "chrome").read_text())["path"] == str(executable)
    assert "Registered" in capsys.readouterr().out


def test_only_the_installed_browser_is_registered(tmp_path):
    make_browser(tmp_path, "chrome")
    assert run(tmp_path) == 0
    assert manifest_path(tmp_path, "chrome").is_file()
    assert not manifest_path(tmp_path, "edge").exists()


def test_single_browser_and_explicit_id(tmp_path):
    other = "a" * 32
    assert run(tmp_path, "edge", other) == 0
    config = json.loads(manifest_path(tmp_path, "edge").read_text())
    assert config["allowed_origins"] == [f"chrome-extension://{other}/"]
    assert not manifest_path(tmp_path, "chrome").exists()


def test_no_browser_profile_gives_a_clear_error(tmp_path, capsys):
    assert run(tmp_path) == 2
    assert "Open the browser once" in capsys.readouterr().err


@pytest.mark.parametrize("bad", ["short", "Z" * 32, "q" * 32, "a" * 33])
def test_a_malformed_extension_id_is_rejected(tmp_path, capsys, bad):
    assert run(tmp_path, "chrome", bad) == 2
    assert "32 letters" in capsys.readouterr().err
    assert not manifest_path(tmp_path, "chrome").exists()


def test_reinstall_replaces_the_registration(tmp_path):
    make_browser(tmp_path, "chrome")
    assert run(tmp_path, "chrome", "b" * 32) == 0
    assert run(tmp_path) == 0
    config = json.loads(manifest_path(tmp_path, "chrome").read_text())
    assert config["allowed_origins"] == [f"chrome-extension://{install_host.extension_id_from_manifest()}/"]


def test_unwritable_support_folder_is_reported_without_a_traceback(tmp_path, capsys):
    blocker = tmp_path / "Library"
    blocker.write_text("not a folder")
    assert run(tmp_path, "chrome") == 2
    assert "Could not write" in capsys.readouterr().err


def test_check_reports_a_missing_setup_then_a_good_one(tmp_path, capsys, monkeypatch):
    make_browser(tmp_path, "chrome")
    assert run(tmp_path, "--check") == 1
    assert "FAIL" in capsys.readouterr().out
    assert run(tmp_path) == 0
    capsys.readouterr()
    # A desktop that is not running is a note, not a failure of the registration.
    monkeypatch.setenv("HEISENBERG_AUTOFILL_DIRECTORY", str(tmp_path / "no-desktop"))
    assert run(tmp_path, "--check") == 0
    out = capsys.readouterr().out
    assert "host registered for extension" in out
    assert "desktop app is not running" in out
    assert "FAIL" not in out


def test_check_notices_a_registration_for_another_extension(tmp_path, capsys):
    make_browser(tmp_path, "chrome")
    assert run(tmp_path, "chrome", "c" * 32) == 0
    capsys.readouterr()
    assert run(tmp_path, "--check") == 1
    assert "different extension" in capsys.readouterr().out


def test_uninstall_removes_everything_it_wrote(tmp_path, capsys):
    make_browser(tmp_path, "chrome")
    make_browser(tmp_path, "edge")
    assert run(tmp_path) == 0
    assert run(tmp_path, "--uninstall") == 0
    assert not manifest_path(tmp_path, "chrome").exists()
    assert not manifest_path(tmp_path, "edge").exists()
    assert not install_host.Layout(tmp_path).executable.exists()
    assert run(tmp_path, "--uninstall") == 0
    assert "Nothing was registered" in capsys.readouterr().out

#!/usr/bin/env python3
"""Register the Heisenberg Native Messaging host for Chrome and Edge on macOS.

The unpacked extension has a fixed ID because its manifest pins a public key,
so this works without copying an ID:

    python3 apps/browser-extension/install_host.py            # every installed browser
    python3 apps/browser-extension/install_host.py chrome     # one browser
    python3 apps/browser-extension/install_host.py --check    # diagnose a setup
    python3 apps/browser-extension/install_host.py --uninstall
"""

import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import struct
import subprocess
import sys
from tempfile import NamedTemporaryFile


HOST = "com.heisenberg.vault"
BROWSER_DIRECTORIES = {
    "chrome": "Google/Chrome",
    "edge": "Microsoft Edge",
}
BROWSER_NAMES = {"chrome": "Chrome", "edge": "Edge"}
HERE = Path(__file__).resolve().parent


class SetupError(Exception):
    """A problem the user can fix, reported without a traceback."""


def extension_id_from_manifest(manifest_path: Path = HERE / "chromium" / "manifest.json") -> str:
    try:
        key = json.loads(manifest_path.read_text(encoding="utf-8"))["key"]
        der = base64.b64decode(key, validate=True)
    except (OSError, KeyError, ValueError) as error:
        raise SetupError(
            f"Cannot read the extension key from {manifest_path}. "
            "Pass the extension ID shown on the browser's extensions page instead."
        ) from error
    digest = hashlib.sha256(der).hexdigest()[:32]
    return "".join(chr(ord("a") + int(character, 16)) for character in digest)


def install_file(destination: Path, data: bytes, mode: int) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    staged = NamedTemporaryFile(dir=destination.parent, delete=False)
    temp = Path(staged.name)
    try:
        # Close before replacing: Windows cannot replace or delete an open file.
        with staged:
            staged.write(data)
        temp.chmod(mode)
        temp.replace(destination)
    finally:
        temp.unlink(missing_ok=True)


class Layout:
    """Where the host and the per-browser manifests live for one user."""

    def __init__(self, home: Path):
        self.support = home / "Library" / "Application Support"
        self.executable = self.support / "Heisenberg Autofill" / "native_host.py"

    def manifest(self, browser: str) -> Path:
        return self.support / BROWSER_DIRECTORIES[browser] / "NativeMessagingHosts" / f"{HOST}.json"

    def present(self, browser: str) -> bool:
        return (self.support / BROWSER_DIRECTORIES[browser]).is_dir()


def install(layout: Layout, browsers: list[str], extension_id: str) -> list[str]:
    source = HERE / "native_host.py"
    if not source.is_file():
        raise SetupError(f"The host program is missing: {source}")
    try:
        install_file(layout.executable, source.read_bytes(), 0o700)
        done = []
        for browser in browsers:
            config = {
                "name": HOST,
                "description": "Heisenberg Vault local autofill",
                "path": str(layout.executable),
                "type": "stdio",
                "allowed_origins": [f"chrome-extension://{extension_id}/"],
            }
            install_file(layout.manifest(browser), (json.dumps(config, indent=2) + "\n").encode(), 0o600)
            done.append(browser)
    except OSError as error:
        raise SetupError(f"Could not write the host files ({error.strerror or error}). Check the permissions of {layout.support}.") from error
    return done


def uninstall(layout: Layout) -> list[str]:
    removed = []
    for browser in BROWSER_DIRECTORIES:
        path = layout.manifest(browser)
        if path.is_file():
            path.unlink()
            removed.append(browser)
    layout.executable.unlink(missing_ok=True)
    return removed


def ping_host(executable: Path) -> dict:
    """Send the host one framed request, the way the browser does."""
    payload = json.dumps({"version": 1, "action": "list", "origin": "http://127.0.0.1:1"}).encode()
    result = subprocess.run(
        [sys.executable, str(executable)],
        input=struct.pack("=I", len(payload)) + payload,
        capture_output=True,
        timeout=15,
        check=False,
    )
    if len(result.stdout) < 4 or struct.unpack("=I", result.stdout[:4])[0] != len(result.stdout) - 4:
        raise SetupError("The host program did not answer correctly.")
    return json.loads(result.stdout[4:])


def check(layout: Layout, extension_id: str) -> tuple[list[str], bool]:
    """Return human-readable lines and whether the setup is complete."""
    lines, good = [], True

    def report(ok: bool, text: str) -> None:
        nonlocal good
        good = good and ok
        lines.append(("ok   " if ok else "FAIL ") + text)

    report(layout.executable.is_file(), f"host program installed at {layout.executable}")
    registered = installed = 0
    for browser in BROWSER_DIRECTORIES:
        path = layout.manifest(browser)
        if not layout.present(browser):
            lines.append(f"skip {BROWSER_NAMES[browser]} is not installed for this user")
            continue
        installed += 1
        try:
            allowed = json.loads(path.read_text(encoding="utf-8"))["allowed_origins"]
        except (OSError, KeyError, ValueError):
            report(False, f"{BROWSER_NAMES[browser]}: host not registered. Run this script without --check.")
            continue
        matches = f"chrome-extension://{extension_id}/" in allowed
        report(matches, f"{BROWSER_NAMES[browser]}: host registered for extension {extension_id}"
               if matches else f"{BROWSER_NAMES[browser]}: registered for a different extension. Run this script again.")
        registered += matches
    if not installed:
        report(False, "neither Chrome nor Edge has a profile folder for this user")
    if layout.executable.is_file():
        try:
            reply = ping_host(layout.executable)
        except (SetupError, subprocess.SubprocessError, ValueError) as error:
            report(False, f"host program does not run: {error}")
        else:
            if reply.get("code") == "BRIDGE_UNAVAILABLE":
                lines.append("note the Heisenberg desktop app is not running or its autofill bridge is off")
            else:
                report(True, "the host reached the Heisenberg desktop app")
    return lines, good


def main(argv: list[str] | None = None, home: Path | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("browser", nargs="?", choices=[*BROWSER_DIRECTORIES, "all"], default="all")
    parser.add_argument("extension_id", nargs="?", help="Only needed if you load a copy of the extension with another key.")
    parser.add_argument("--check", action="store_true", help="Report what is registered and whether the desktop app answers.")
    parser.add_argument("--uninstall", action="store_true", help="Remove the host registration for every browser.")
    args = parser.parse_args(argv)
    try:
        if sys.platform != "darwin" and home is None:
            raise SetupError("The native host setup is provided for macOS only.")
        layout = Layout(home or Path.home())
        extension_id = args.extension_id or extension_id_from_manifest()
        if not re.fullmatch(r"[a-p]{32}", extension_id):
            raise SetupError("The extension ID must be 32 letters from a to p, as shown on the extensions page.")

        if args.uninstall:
            removed = uninstall(layout)
            print("Removed the host for: " + ", ".join(removed) if removed else "Nothing was registered.")
            return 0
        if args.check:
            lines, good = check(layout, extension_id)
            print("\n".join(lines))
            return 0 if good else 1

        browsers = [name for name in BROWSER_DIRECTORIES if layout.present(name)] if args.browser == "all" else [args.browser]
        if not browsers:
            raise SetupError("Neither Chrome nor Edge has a profile folder for this user. Open the browser once, then run this again.")
        done = install(layout, browsers, extension_id)
        for browser in done:
            print(f"Registered {HOST} for {BROWSER_NAMES[browser]}.")
        print(f"Extension ID: {extension_id}")
        print("Next: load apps/browser-extension/chromium with Load unpacked, then run this script with --check.")
        return 0
    except SetupError as error:
        print(f"Error: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

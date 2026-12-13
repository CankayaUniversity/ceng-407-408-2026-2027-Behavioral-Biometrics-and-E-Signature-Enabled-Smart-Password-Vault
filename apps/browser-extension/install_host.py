"""Register the checked-in Native Messaging host for a chosen extension ID."""

import argparse
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile


HOST = "com.heisenberg.vault"
BROWSER_DIRECTORIES = {
    "chrome": "Google/Chrome",
    "edge": "Microsoft Edge",
}


def install_file(destination: Path, data: bytes, mode: int) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as staged:
        temp = Path(staged.name)
        try:
            staged.write(data)
            staged.flush()
            temp.chmod(mode)
            temp.replace(destination)
        finally:
            temp.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("browser", choices=BROWSER_DIRECTORIES)
    parser.add_argument("extension_id")
    args = parser.parse_args()
    if sys.platform != "darwin":
        parser.error("The FILL-01 native host is currently provided for macOS.")
    if not re.fullmatch(r"[a-p]{32}", args.extension_id):
        parser.error("Enter the extension ID shown by Chrome or Edge.")
    app_support = Path.home() / "Library" / "Application Support"
    executable = app_support / "Heisenberg Autofill" / "native_host.py"
    manifest = app_support / BROWSER_DIRECTORIES[args.browser] / "NativeMessagingHosts" / f"{HOST}.json"
    install_file(executable, Path(__file__).with_name("native_host.py").read_bytes(), 0o700)
    config = {
        "name": HOST,
        "description": "Heisenberg Vault local autofill",
        "path": str(executable),
        "type": "stdio",
        "allowed_origins": [f"chrome-extension://{args.extension_id}/"],
    }
    install_file(manifest, (json.dumps(config, indent=2) + "\n").encode(), 0o600)
    print(f"Registered {HOST} for {args.browser}.")


if __name__ == "__main__":
    main()

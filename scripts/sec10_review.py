"""Collect local SEC-10 inventory and Argon2id timing evidence.

Run as python -m scripts.sec10_review. --advisories also requests public
release metadata from PyPI for the named installed packages.
"""

import argparse
import json
import platform
import sys
from dataclasses import asdict
from datetime import datetime, timezone
from http.client import HTTPException
from importlib.metadata import PackageNotFoundError, version
from statistics import median
from time import perf_counter_ns
from urllib.parse import quote
from urllib.request import urlopen

from packages.security.crypto.config import Argon2Config
from packages.security.crypto.kdf import derive_key
from packages.security.crypto.random import generate_salt
from packages.security.vault.service import VaultKdfLimits

PACKAGES = ("argon2-cffi", "argon2-cffi-bindings", "cryptography", "cffi", "httpx")


def measure_default():
    config = Argon2Config()
    salt = generate_salt()
    password = "SEC-10 synthetic benchmark only"
    derive_key(password, salt, config)  # One untimed warm-up.
    samples = []
    for _ in range(10):
        start = perf_counter_ns()
        derive_key(password, salt, config)
        samples.append((perf_counter_ns() - start) / 1_000_000)
    return {
        "config": asdict(config),
        "salt_bytes": len(salt),
        "samples": len(samples),
        "median_ms": round(median(samples), 2),
        "min_ms": round(min(samples), 2),
        "max_ms": round(max(samples), 2),
    }


def advisory_ids(package, installed):
    url = f"https://pypi.org/pypi/{package}/{quote(installed, safe='')}/json"
    with urlopen(url, timeout=10) as response:
        data = json.load(response)
    if data["info"]["version"] != installed or not isinstance(data["vulnerabilities"], list):
        raise ValueError("Invalid release metadata")
    ids = []
    for item in data["vulnerabilities"]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"]:
            raise ValueError("Invalid advisory entry")
        if not item.get("withdrawn"):
            ids.append(item["id"])
    return sorted(ids)


def inventory(check):
    packages = PACKAGES + (("pywin32",) if sys.platform == "win32" else ())
    results = {}
    for name in packages:
        try:
            installed = version(name)
        except PackageNotFoundError:
            results[name] = {"status": "missing"}
            continue
        entry = {"version": installed, "status": "not_checked"}
        results[name] = entry
        if check:
            try:
                ids = advisory_ids(name, installed)
            except (OSError, HTTPException, KeyError, ValueError, TypeError) as error:
                entry.update(status="unavailable", error=type(error).__name__)
            else:
                entry.update(status="review" if ids else "none_listed", advisory_ids=ids)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--advisories", action="store_true", help="Query PyPI by package and version")
    args = parser.parse_args()
    packages = inventory(args.advisories)
    print(json.dumps({
        "utc": datetime.now(timezone.utc).isoformat(),
        "platform": platform.system(),
        "architecture": platform.machine(),
        "python": platform.python_version(),
        "packages": packages,
        "argon2id": measure_default(),
        "vault_limits": asdict(VaultKdfLimits()),
    }, indent=2))
    if any(item["status"] in {"missing", "unavailable"} for item in packages.values()):
        return 2
    return int(any(item["status"] == "review" for item in packages.values()))


if __name__ == "__main__":
    raise SystemExit(main())

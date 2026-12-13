"""Run from repository root with python -m apps.mobile.ios.Heisenberg.Tests.interop."""
from pathlib import Path
from subprocess import check_output, run
from tempfile import TemporaryDirectory
from uuid import UUID

from packages.security.vault.portable import seal, open_snapshot

root = Path(__file__).resolve().parents[1]
with TemporaryDirectory() as tmp:
    binary = Path(tmp) / "smoke"
    run(["swiftc", *sorted((root / "Shared").glob("*.swift")),
         root.parent / "App/Portable.swift", root / "Tests/Smoke.swift", "-o", binary], check=True)
    owner = UUID(int=1)
    key = bytes(range(32))
    item = dict(record_id=str(UUID(int=2)), username="demo", title="Şifre", password="synthetic",
                notes="🔐", url="https://example.com")
    result = check_output([binary], input=seal([item], key, owner, 1))
    assert open_snapshot(result, key, owner, 2) == [dict(item, title="iOS ✓")]
    print("AV01 Python -> Swift -> Python passed")

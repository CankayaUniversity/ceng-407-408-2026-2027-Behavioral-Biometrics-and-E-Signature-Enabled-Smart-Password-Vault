"""AV01 authentication must fail before any record is released."""

from uuid import uuid4

import pytest
from cryptography.exceptions import InvalidTag

from packages.security.vault.portable import open_snapshot, seal


@pytest.mark.parametrize("fault", ["wrong_key", "corrupt_record"])
def test_snapshot_rejection(tmp_path, fault):
    owner = uuid4()
    key = bytes(range(32))
    rows = [
        {
            "record_id": str(uuid4()),
            "title": title,
            "username": "demo",
            "password": "synthetic",
            "url": "",
            "notes": "",
        }
        for title in ("First", "Second")
    ]
    original = seal(rows, key, owner, 1)
    saved = tmp_path / "saved.av01"
    saved.write_bytes(original)
    candidate = bytearray(original)
    supplied = key
    if fault == "wrong_key":
        supplied = bytes(32)
    else:
        # Flip ciphertext near the end of the second record, before the 16-byte tag.
        candidate[-21] ^= 1
    incoming = tmp_path / "incoming.av01"
    incoming.write_bytes(candidate)

    released = []
    with pytest.raises(InvalidTag) as rejection:
        released.extend(open_snapshot(incoming.read_bytes(), supplied, owner, 1))
    assert not released
    assert not rejection.value.args
    assert incoming.read_bytes() == candidate
    assert saved.read_bytes() == original
    assert open_snapshot(saved.read_bytes(), key, owner, 1) == rows

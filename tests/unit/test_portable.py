import shutil
import subprocess
from pathlib import Path
from uuid import UUID

import pytest
from cryptography.exceptions import InvalidTag
from packages.security.vault.portable import open_snapshot, seal

OWNER = UUID(int=1)
KEY = bytes(range(32))
ROWS = [dict(record_id=str(UUID(int=2)), title="Şifre", username="demo",
             password="synthetic-only", url="", notes="🔒")]
ROOT = Path(__file__).resolve().parents[2] / "apps/mobile"


def test_integrity():
    blob = seal(ROWS, KEY, OWNER, 1)
    assert blob != seal(ROWS, KEY, OWNER, 1)
    assert b"synthetic-only" not in blob
    for key, owner, rev in [(KEY, OWNER, 2), (KEY, UUID(int=3), 1), (bytes(32), OWNER, 1)]:
        with pytest.raises(InvalidTag):
            open_snapshot(blob, key, owner, rev)
    with pytest.raises(InvalidTag):
        open_snapshot(blob[:-1] + bytes([blob[-1] ^ 1]), KEY, OWNER, 1)
    with pytest.raises(ValueError):
        seal(ROWS * 2, KEY, OWNER, 1)


@pytest.mark.skipif(not shutil.which("javac") or not shutil.which("node"), reason="JDK and Node required")
def test_cross_platform(tmp_path):
    if int(subprocess.check_output(["node", "-p", "process.versions.node.split('.')[0]"])) < 20:
        pytest.skip("Requires WebCrypto")
    source = tmp_path / "RoundTrip.java"
    source.write_text("""
import edu.cankaya.vault.Portable;
import java.util.UUID;
class RoundTrip {
    public static void main(String[] args) throws Exception {
        byte[] key = new byte[32];
        for (byte i=0; i<32; i++) key[i]=i;
        UUID owner = new UUID(0,1);
        byte[] data = Portable.transform(false,System.in.readAllBytes(),key,owner,1);
        System.out.write(Portable.transform(true,data,key,owner,2));
        System.out.flush();
    }
}
""")
    subprocess.run(["javac", "-d", tmp_path, source,
                    ROOT / "android/src/main/java/edu/cankaya/vault/Portable.java"], check=True)
    java = subprocess.check_output(["java", "-cp", tmp_path, "RoundTrip"],
                                   input=seal(ROWS, KEY, OWNER, 1))
    js = """
import { openSnapshot, seal, transferKey } from './portable.mjs'
import { readFileSync } from 'node:fs'
const key = await transferKey(Uint8Array.from({length:32}, (_,i)=>i))
const rows = await openSnapshot(readFileSync(0), key, process.argv[1], 2)
rows[0].notes += " edited"
process.stdout.write(await seal(rows, key, process.argv[1], 3))
"""
    result = subprocess.check_output(["node", "--input-type=module", "-e", js, str(OWNER)],
                                     cwd=ROOT / "link", input=java)
    assert open_snapshot(result, KEY, OWNER, 3) == [dict(ROWS[0], notes="🔒 edited")]

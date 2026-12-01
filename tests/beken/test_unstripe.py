"""unstripe.py, the script: a raw striped dump in, its logical image out."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "beken" / "unstripe.py"

from tools.beken.rebuild_dump import crc16  # noqa: E402


def stripe(logical):
    return b"".join(logical[i:i + 32] + crc16(logical[i:i + 32]).to_bytes(2, "big")
                    for i in range(0, len(logical), 32))


class UnstripeScriptTests(unittest.TestCase):
    LOGICAL = bytes((i * 7 + 3) & 0xFF for i in range(32 * 5))

    def run_script(self, physical):
        with tempfile.TemporaryDirectory() as tmp:
            raw, out = Path(tmp, "raw.bin"), Path(tmp, "logical.bin")
            raw.write_bytes(physical)
            done = subprocess.run([sys.executable, "-I", str(SCRIPT), str(raw), str(out)],
                                  capture_output=True, text=True, timeout=60, cwd=tmp,
                                  env={k: v for k, v in os.environ.items() if not k.startswith("AUTOFLASH_")})
            self.assertEqual(done.returncode, 0, done.stderr)
            return out.read_bytes(), done.stdout

    def test_a_striped_dump_gives_its_logical_image_and_every_crc_checks(self):
        logical, said = self.run_script(stripe(self.LOGICAL))
        self.assertEqual(logical, self.LOGICAL)
        self.assertIn("(5/5 blocks CRC-valid)", said)

    def test_a_block_whose_crc_is_wrong_is_counted_out_but_its_data_kept(self):
        physical = bytearray(stripe(self.LOGICAL))
        physical[34 + 32] ^= 0xFF
        logical, said = self.run_script(bytes(physical))
        self.assertEqual(logical, self.LOGICAL)
        self.assertIn("(4/5 blocks CRC-valid)", said)

    def test_a_trailing_partial_block_is_dropped(self):
        logical, said = self.run_script(stripe(self.LOGICAL) + b"\x01" * 20)
        self.assertEqual(logical, self.LOGICAL)
        self.assertIn("(5/5 blocks CRC-valid)", said)


if __name__ == "__main__":
    unittest.main()

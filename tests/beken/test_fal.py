"""The stock bootloader's FAL table, read from a made-up bootloader striped as
the S61's is: no firmware is here."""
import hashlib
import struct
import unittest
import zlib

from tools.beken import fal, layouts
from tools.beken.rebuild_dump import stripe

TABLE_4M = (("bootloader", "beken_onchip_crc", 0, 0x10000), ("app", "beken_onchip_crc", 0x10000, 0x250000),
            ("download", "beken_onchip", 0x286000, 0x15A000))


def entry(name, device, offset, length, crc_ok=True):
    body = (fal.MAGIC + name.encode().ljust(24, b"\0") + device.encode().ljust(24, b"\0")
            + struct.pack("<II", offset, length))
    return body + struct.pack("<I", zlib.crc32(body) ^ (0 if crc_ok else 1))


def bootloader(table=TABLE_4M, logical_at=0xD2EC, before=b""):
    """A bootloader's partition, striped as the flash holds it, with these
    entries at `logical_at` of its own space (the S61's are at 0xD2EC: the
    sector at 0xE000 of the flash), and `before` ahead of them."""
    logical = bytearray(b"\x5a" * 0x10000)
    entries = before + b"".join(entry(*row) for row in table)
    logical[logical_at - len(before):logical_at + len(entries) - len(before)] = entries
    return stripe(bytes(logical))[:fal.BOOTLOADER_END]


class TableTests(unittest.TestCase):
    def test_the_entries_are_read_through_the_stripes_and_their_sector_hashed(self):
        flash = bootloader()
        found = fal.table(flash)
        self.assertEqual([(p.name, p.device, p.offset, p.length) for p in found.partitions.values()],
                         list(TABLE_4M))
        self.assertEqual(found.sector_at, 0xE000)
        self.assertEqual(found.sha256, hashlib.sha256(flash[0xE000:0xF000]).hexdigest())
        self.assertEqual(found.download, (0x286000, 0x15A000))
        # The app partition, on the CRC device, counts in logical bytes.
        self.assertEqual(found.partitions["app"].physical(0x20), 0x10000 // 32 * 34 + 34)
        fal.check(found, layouts.BEKEN_4M)

    def test_magic_in_a_string_or_an_entry_whose_crc_fails_is_no_entry(self):
        # The S61's bootloader has "01PE" in a message, ahead of its table.
        found = fal.table(bootloader(before=b"01PEInitialize failed! No memory"))
        self.assertEqual(list(found.partitions), ["bootloader", "app", "download"])
        spoilt = TABLE_4M[:2] + ((*TABLE_4M[2], False),)
        with self.assertRaisesRegex(fal.FalError, "no table with a download partition"):
            fal.table(bootloader(spoilt))

    def test_a_table_across_two_sectors_is_none(self):
        # The flash's 0xF000 is logical 0xE1E2: these entries reach across it.
        with self.assertRaisesRegex(fal.FalError, "not in one sector"):
            fal.table(bootloader(logical_at=0xE170))

    def test_a_bootloader_installing_from_elsewhere_is_refused(self):
        moved = TABLE_4M[:2] + (("download", "beken_onchip", 0x132000, 0xAE000),)
        with self.assertRaisesRegex(fal.FalError, "installs from 0x132000\\+0xae000, not the download slot"):
            fal.check(fal.table(bootloader(moved)), layouts.BEKEN_4M)
        self.assertEqual(fal.download_slot(layouts.BEKEN_4M), (0x286000, 0x15A000))

    def test_a_bootloader_keeping_its_app_elsewhere_is_refused(self):
        # The app ends where the slot begins, or short of it; nothing else is
        # the partition the helper runs from (layout_libretiny.c's app_ours).
        for app, taken in ((("app", "beken_onchip_crc", 0x10000, 0x250000), True),
                           (("app", "beken_onchip_crc", 0x10000, 0x200000), True),
                           (("app", "beken_onchip_crc", 0x10000, 0x250001), False),
                           (("app", "beken_onchip_crc", 0x20000, 0x200000), False),
                           (("app", "beken_onchip", 0x11000, 0x250000), False),
                           (("apps", "beken_onchip_crc", 0x10000, 0x250000), False)):
            with self.subTest(app=app):
                found = fal.table(bootloader((TABLE_4M[0], app, TABLE_4M[2])))
                if taken:
                    fal.check(found, layouts.BEKEN_4M)
                else:
                    with self.assertRaisesRegex(fal.FalError, "not one from 0x11000 ending by 0x286000"):
                        fal.check(found, layouts.BEKEN_4M)

    def test_main_says_the_table_and_its_sector(self):
        import tempfile
        from contextlib import redirect_stdout
        from io import StringIO
        from pathlib import Path
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "dump.bin"
            path.write_bytes(bootloader() + b"\xff" * 0x1000)
            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(fal.main([str(path)]), 0)
            self.assertIn("download beken_onchip 0x286000+0x15a000", out.getvalue())
            self.assertIn("in the sector at 0xe000", out.getvalue())
            path.write_bytes(b"\xff" * 0x12000)
            with redirect_stdout(StringIO()):
                self.assertEqual(fal.main([str(path)]), 1)


if __name__ == "__main__":
    unittest.main()

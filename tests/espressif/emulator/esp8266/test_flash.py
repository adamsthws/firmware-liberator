"""The ESP8266 emulator's flash, built from a donor's dump and an app: the
app in user1, the donor's identity made up. Synthetic files: nothing fetched."""

import unittest
from unittest import mock

from tools.espressif.emulator.esp8266 import flash

# A made-up donor identity (leak-scan-allow's, a maker's prefix, so its soft
# AP's MAC differs from it as a real one's does), replaced by another.
DONOR_MAC = bytes.fromhex("58cf79010203")


def donor(mac: bytes = DONOR_MAC, live: int = 0) -> bytes:
    """A 1 MB flash with the SDK parameters where NONOS SDK 2.2 keeps them,
    the live copy chosen by `live` (0 the first)."""
    out = bytearray(b"\xff" * flash.FLASH_SIZE)
    out[0:4] = b"\xe9\x03\x03\x20"                       # boot.bin's header
    out[flash.USER1:flash.USER1 + 8] = b"\xea\x04\x00\x01" + b"old!"   # the donor's own app
    out[0x6F000:0x6F004] = b"tail"                     # the end of the donor's app
    out[0x78000:0x78004] = b"\x01\xe9\xad\x20"           # its first store, kept
    for at in flash.PARAMS:
        out[at + flash.PARAMS_STATION_MAC:at + flash.PARAMS_STATION_MAC + 6] = mac
        name = f"ESP_{mac[3:].hex().upper()}\0".encode()
        out[at + flash.PARAMS_AP_SSID:at + flash.PARAMS_AP_SSID + len(name)] = name
    out[flash.PARAMS_FLAG] = 0 if live == 0 else 1
    # The soft AP's MAC too, elsewhere, as the stores might hold it.
    out[0x80010:0x80016] = bytes([mac[0] | 2]) + mac[1:]
    return bytes(out)


APP = b"\xea\x04\x00\x01" + b"new app " * 100


class BuiltTests(unittest.TestCase):
    def test_the_app_is_in_user1_and_the_rest_of_the_slot_erased(self):
        out = flash.built(donor(), APP)
        self.assertEqual(len(out), flash.FLASH_SIZE)
        self.assertEqual(out[flash.USER1:flash.USER1 + len(APP)], APP)
        self.assertEqual(out[flash.USER1 + len(APP):flash.USER1 + flash.SLOT_LIMIT],
                         b"\xff" * (flash.SLOT_LIMIT - len(APP)))
        self.assertEqual(out[:4], b"\xe9\x03\x03\x20")
        self.assertEqual(out[0x78000:0x78004], b"\x01\xe9\xad\x20")

    def test_the_donors_identity_is_made_up_throughout(self):
        made_up = flash.made_up_mac()
        out = flash.built(donor(), APP)
        self.assertNotIn(DONOR_MAC, out)
        self.assertNotIn(bytes([DONOR_MAC[0] | 2]) + DONOR_MAC[1:], out)
        self.assertNotIn(b"ESP_010203", out)
        for at in flash.PARAMS:
            self.assertEqual(out[at + flash.PARAMS_STATION_MAC:at + flash.PARAMS_STATION_MAC + 6], made_up)
        self.assertIn(f"ESP_{made_up[3:].hex().upper()}\0".encode(), out)
        self.assertEqual(out[0x80010:0x80016], bytes([made_up[0] | 2]) + made_up[1:])
        self.assertEqual(flash.donor_mac(out), made_up)

    def test_the_made_up_mac_is_nobodys(self):
        made_up = flash.made_up_mac()
        self.assertTrue(made_up[0] & 2, "locally administered")
        self.assertFalse(made_up[0] & 1, "unicast")
        self.assertNotEqual(made_up, flash.made_up_mac(1))   # not an ESP32 donor's

    def test_the_live_copy_is_read(self):
        both = bytearray(donor(live=1))
        first = flash.PARAMS[0] + flash.PARAMS_STATION_MAC
        both[first:first + 6] = b"\xff" * 6                  # only the second is sound
        self.assertEqual(flash.donor_mac(bytes(both)), DONOR_MAC)

    def test_params_not_where_expected_stop_it(self):
        other = bytearray(donor())
        at = flash.PARAMS[0] + flash.PARAMS_AP_SSID
        other[at:at + 4] = b"XXXX"
        with self.assertRaisesRegex(SystemExit, "not anonymised"):
            flash.built(bytes(other), APP)

    def test_not_a_user1_app_or_a_1mb_donor(self):
        with self.assertRaisesRegex(SystemExit, "not an app"):
            flash.built(donor(), b"\xe9" + APP)
        with self.assertRaisesRegex(SystemExit, "not an app"):
            flash.built(donor(), b"\xea" + b"\0" * flash.SLOT_LIMIT)
        with self.assertRaisesRegex(SystemExit, "not a 1 MB flash"):
            flash.built(donor()[:0x80000], APP)


class MainTests(unittest.TestCase):
    def test_it_writes_the_built_flash_from_the_fetched_files(self):
        import tempfile
        from pathlib import Path
        fetched = {flash.DONOR.file: donor(), flash.STOCK_USER1.file: APP}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(flash.public_dump, "fetched", side_effect=lambda f: fetched[f.file]), \
                mock.patch("sys.stdout"):
            out = Path(directory) / "esp8266" / "flash.bin"
            self.assertEqual(flash.main([str(out)]), 0)
            self.assertEqual(out.read_bytes(), flash.built(donor(), APP))

    def test_the_pinned_files_are_flashdumps_at_public_dumps_commit(self):
        for published in (flash.DONOR, flash.STOCK_USER1):
            self.assertIn(flash.public_dump.COMMIT, published.url)
            self.assertTrue(published.url.endswith(published.file))
            self.assertRegex(published.sha256, r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()

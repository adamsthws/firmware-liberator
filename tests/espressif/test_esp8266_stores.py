"""Sonoff's ESP8266 stores, read and written as its firmware does: a record's
CRC, its encryption under the key the app carries, and that key found in the
app. A made-up app and records: no firmware."""

import hashlib
import struct
import unittest

from tools.espressif import esp8266_stores as stores

# A made-up key, not the firmware's.
KEY = bytes(range(32))
SETTINGS = {"staSsid": "home-wifi", "staPwd": "made-up-password", "distorHost": "", "distorPort": 0,
            "lanPwd": "00000000-1111-2222-3333-444444444444", "sapSsid": "ITEAD-10000ab001"}


def app(key: bytes = KEY) -> bytes:
    """An ea image: its IROM part, then an e9 image with an IRAM segment and
    a data segment holding `key` among other words."""
    irom = b"\x00" * 64
    iram = b"\x11" * 32
    data = b"\x22" * 20 + key + b"\x33" * 12
    e9 = (b"\xe9\x02\x00\x20" + struct.pack("<I", 0x40100004) +
          struct.pack("<II", 0x40100000, len(iram)) + iram + struct.pack("<II", 0x3FFE8B20, len(data)) + data)
    return b"\xea\x04\x00\x01" + struct.pack("<I", 0x40100004) + struct.pack("<II", 0, len(irom)) + irom + e9


class StoresTests(unittest.TestCase):
    def test_the_crc_is_kermits(self):
        self.assertEqual(stores.crc16_kermit(b"123456789"), 0x2189)   # the published check value

    def test_a_record_is_written_as_the_firmware_writes_it(self):
        sector = stores.written(SETTINGS, KEY)
        present, crc, length = struct.unpack_from("<BHI", sector)
        body = sector[7:7 + length]
        self.assertEqual((present, len(sector), length % 16), (1, stores.SECTOR, 0))
        self.assertEqual(crc, stores.crc16_kermit(body))
        self.assertEqual(sector[7 + length:8 + length], b"\0")
        self.assertEqual(set(sector[8 + length:]), {0xFF})
        self.assertNotIn(b"home-wifi", sector)                          # encrypted
        self.assertEqual(stores.read(sector, KEY), SETTINGS)

    def test_a_sector_with_no_sound_record_is_refused(self):
        sector = bytearray(stores.written(SETTINGS, KEY))
        sector[20] ^= 1
        with self.assertRaisesRegex(ValueError, "no sound record"):
            stores.read(bytes(sector), KEY)
        with self.assertRaisesRegex(ValueError, "no sound record"):
            stores.read(b"\xff" * stores.SECTOR, KEY)

    def test_the_second_copy_is_read_where_it_is_sound_else_the_first(self):
        other = dict(SETTINGS, staSsid="other-wifi")
        flash = bytearray(b"\xff" * 0x80000)
        first, second = stores.SETTINGS
        flash[first:first + stores.SECTOR] = stores.written(SETTINGS, KEY)
        flash[second:second + stores.SECTOR] = stores.written(other, KEY)
        self.assertEqual(stores.read(stores.current(bytes(flash), stores.SETTINGS), KEY), other)
        flash[second + 20] ^= 1
        self.assertEqual(stores.read(stores.current(bytes(flash), stores.SETTINGS), KEY), SETTINGS)

    def test_the_key_is_found_in_the_apps_data(self):
        self.assertEqual(stores.data_segments(app()), [b"\x22" * 20 + KEY + b"\x33" * 12])
        self.assertEqual(stores.find_key(app(), stores.written(SETTINGS, KEY)), KEY)

    def test_an_app_without_the_key_says_so(self):
        with self.assertRaisesRegex(ValueError, "holds no key"):
            stores.find_key(app(bytes(32)), stores.written(SETTINGS, KEY))
        with self.assertRaisesRegex(ValueError, "not an ea image"):
            stores.data_segments(b"\xe9" + app()[1:])

    def test_with_no_record_to_check_it_against_the_key_is_known_by_its_hash(self):
        known = (hashlib.sha256(KEY).hexdigest(),)
        self.assertEqual(stores.key_in(app(), known), KEY)
        with self.assertRaisesRegex(ValueError, "no key this tool knows"):
            stores.key_in(app(bytes(32)), known)
        self.assertRegex(stores.KNOWN_KEYS[0], r"^[0-9a-f]{64}$")   # a hash: the key is never here


if __name__ == "__main__":
    unittest.main()

"""Sonoff's earlier settings record, read and written as its ESP8266 firmware
laid it out up to 3.0.1; and which a flash keeps, the record or the stores. A
made-up record and app: no firmware."""

import struct
import unittest

from tests.espressif.test_esp8266_stores import FALSE_KEY, KEY, SETTINGS, app
from tools.espressif import esp8266_record as record, esp8266_stores as stores

FIELDS = {"staSsid": "home-wifi", "staPwd": "made-up-password", "device_model": "PSF-BLB-GL",
          "deviceid": "1000abcdef", "factory_apikey": "00000000-1111-2222-3333-444444444444",
          "sapSsid": "ITEAD-1000abcdef", "sapPwd": "12345678", "distorHost": "disp.example.test",
          "staBssid": "12:34:56:0f:0e:0d", "sta_mac": "12:34:56:ab:cd:ef", "sap_mac": "16:34:56:ab:cd:ef",
          "staBssidSet": 1, "sapIpAddr": 17238538, "sapNetmaskAddr": 16777215, "sapGwAddr": 17238538,
          "sapSsidLen": 16, "sapChannel": 7, "sapAuthMode": 4, "sapSsidHidden": 0, "sapMaxConn": 4,
          "sapBeaconInterval": 0, "distorPort": 443, "distorLastIp": 0}


def flash_of(first: bytes = b"", second: bytes = b"", flag: int = 0xFF) -> bytes:
    """A megabyte erased but for the settings' two sectors and the flag."""
    out = bytearray(b"\xff" * 0x100000)
    for at, sector in zip(record.COPIES, (first, second)):
        out[at:at + len(sector)] = sector
    out[record.FLAG] = flag
    return bytes(out)


class RecordTests(unittest.TestCase):
    def test_a_record_is_read_and_written_again_byte_for_byte(self):
        sector = record.written(FIELDS)
        self.assertEqual(len(sector), record.SECTOR)
        self.assertEqual(record.read(sector), FIELDS)
        self.assertEqual(record.written(record.read(sector)), sector)

    def test_its_fields_are_where_the_firmware_has_them(self):
        # docs/espressif-research.md, "Sonoff's earlier record", read from the firmware's code.
        sector = record.written(FIELDS)
        for at, value in ((0, b"home-wifi\0"), (32, b"made-up-password\0"), (103, b"PSF-BLB-GL\0"),
                          (124, b"1000abcdef\0"), (135, FIELDS["factory_apikey"].encode() + b"\0"),
                          (172, bytes.fromhex("123456abcdef163456abcdef")), (184, bytes([10, 10, 7, 1])),
                          (196, b"ITEAD-1000abcdef\0"), (228, b"12345678\0"), (0x130, struct.pack("<I", 0x17EAD000)),
                          (0x134, b"disp.example.test\0"), (0x168, struct.pack("<I", 443))):
            with self.subTest(at=hex(at)):
                self.assertEqual(sector[at:at + len(value)], value)
        self.assertEqual(sector[record.SIZE:], b"\xff" * (record.SECTOR - record.SIZE))

    def test_what_is_not_understood_is_not_written_again(self):
        sector = bytearray(record.written(FIELDS))
        sector[0x170:0x174] = b"what"
        sector[record.SIZE:record.SIZE + 4] = b"more"
        self.assertEqual(record.read(bytes(sector)), FIELDS)
        self.assertEqual(record.written(record.read(bytes(sector))), record.written(FIELDS))

    def test_what_it_holds_beside_its_fields_is_told_wherever_it_is(self):
        self.assertEqual(record.rest(record.written(FIELDS)).strip(b"\0\xff"), b"")
        sector = bytearray(record.written(FIELDS))
        for at, left in ((20, b"older"), (123, b"!"), (0x170, b"what"), (0x1E2, b"more"), (record.SECTOR - 4, b"last")):
            sector[at:at + len(left)] = left
            self.assertEqual(record.rest(bytes(sector))[at:at + len(left)], left)

    def test_a_sector_without_the_word_is_refused(self):
        sector = bytearray(record.written(FIELDS))
        sector[record.WORD_AT] ^= 1
        for refused in (bytes(sector), b"\xff" * record.SECTOR, stores.written(SETTINGS, KEY), b""):
            with self.subTest(refused=refused[:4]), self.assertRaisesRegex(ValueError, "no earlier settings record"):
                record.read(refused)

    def test_the_live_copy_is_the_one_the_flag_names(self):
        first, second = record.written(FIELDS), record.written({**FIELDS, "staSsid": "other-wifi"})
        self.assertEqual(record.live(flash_of(first, second, flag=0)), first)
        for flag in (1, 0xFF):
            self.assertEqual(record.live(flash_of(first, second, flag=flag)), second)

    def test_the_wifi_may_fill_its_fields_and_need_not_be_utf_8(self):
        fields = {**FIELDS, "staSsid": "n" * 31 + "\udce9", "staPwd": "f" * 64}
        sector = record.written(fields)
        self.assertEqual(sector[31:96], b"\xe9" + b"f" * 64)
        self.assertEqual(record.read(sector), fields)

    def test_a_field_that_does_not_fit_is_refused(self):
        for name, value in (("staSsid", "n" * 33), ("device_model", "M" * 21), ("deviceid", "1000abcdef0"),
                            ("staPwd", "cut\0short"), ("sta_mac", "12:34:56"), ("sapChannel", 256)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                record.written({**FIELDS, name: value})

    def test_other_fields_the_stores_have_are_left_out(self):
        self.assertEqual(record.written({**FIELDS, "otaFlag": "0"}), record.written(FIELDS))


class KeptTests(unittest.TestCase):
    """Which of the two a flash keeps, by what it holds."""
    RECORD = record.written(FIELDS)
    STORE = stores.written(SETTINGS, KEY)

    def test_the_stores_where_an_app_carries_the_key_they_read_under(self):
        flash = flash_of(self.STORE, self.STORE)
        self.assertEqual(record.kept(flash, [app(bytes(32)), app()]), record.STORES)
        self.assertFalse(record.holds(flash))

    def test_the_record_where_the_live_copy_is_one(self):
        flash = flash_of(self.RECORD, flag=0)
        self.assertEqual(record.kept(flash, [app(FALSE_KEY)]), record.RECORD)
        self.assertEqual(record.kept(flash, []), record.RECORD)

    def test_neither_where_neither_reads(self):
        stale = flash_of(self.RECORD, flag=1)   # the live copy is erased
        self.assertFalse(record.holds(stale))
        # Stores with no app that reads them: one whose only match is no key, or none.
        unread = flash_of(self.STORE, self.STORE)
        for flash, apps in ((stale, [app()]), (unread, [app(FALSE_KEY)]), (unread, []), (flash_of(), [app()])):
            with self.subTest(apps=len(apps)):
                self.assertIsNone(record.kept(flash, apps))


if __name__ == "__main__":
    unittest.main()

"""What names someone in a firmware's settings, told by its field or its shape."""
import json
import struct
import unittest

from tools.autoflash import scrub_shapes


def ssid_blob(name: bytes) -> bytes:
    """A network's name as ESP-IDF keeps it: its length, then 32 bytes."""
    return struct.pack("<I", len(name)) + name.ljust(32, b"\0")


class ShapeTests(unittest.TestCase):
    def test_a_value_shaped_as_one_that_names_someone_is_found(self):
        for what, value in (
                ("a key", b"00000000-1111-2222-3333-444444444444"), ("a key", b"5a" * 16), ("a key", b"5A" * 10), ("a token", b"aB3" * 8),
                ("a device id", b"1000abcdef"), ("a device id", b"id=1000abcdef;"),
                ("a MAC", b"0a:1b:2c:3d:4e:5f"), ("a MAC", b"0A-1B-2C-3D-4E-5F"),
                ("an email address", b"someone@example.org"), ("a phone number", b"+447700900123"),
                ("an internet address", b"192.0.2.7"), ("a server", b"home.example.org"),
                ("a place", b"Europe/London"), ("a time", b"1733000000123"),
                ("a Wi-Fi network's name", ssid_blob(b"ExampleNet")),
                ("a Wi-Fi network's name", b"\1\2" + ssid_blob(b"Hm")),
                ("a router's MAC", b'{"bssid":"x"}'), ("a time zone", b'{"timeZone":8}'),
                ("the owner's account key", b'{"userApikey":"abc"}'), ("a location", b'{"lat":51.5}'),
                ("the device's key", b'{"devicekey" : "abc'), ("timers", b'{"timers":[1]}')):
            with self.subTest(what, value=value):
                self.assertIn(what, set(scrub_shapes.left_in(value)))

    def test_each_field_that_holds_something_is_found(self):
        names = {"the owner's account key": ("finalUserApikey", "userApikey"), "the device id": ("deviceid",),
                 "the device's key": ("apikey", "encrypt_key", "devicekey"), "the device's license hash": ("sha256",),
                 "the device's cipher key": ("flashCipher",), "its product number": ("PID",),
                 "a Wi-Fi network's name": ("ssid",), "a Wi-Fi password": ("passwd",), "a router's MAC": ("bssid",),
                 "a time zone": ("timeZone",), "timers": ("timers",), "a location": ("lat", "lon", "lng", "city"),
                 "a time": ("upgradeSequence", "lastUpdateTime"), "a password": ("newpassword", "newPassword"),
                 "a tariff": ("tariff",), "a name given it": ("label",)}
        self.assertEqual({name.encode() for some in names.values() for name in some}, set(scrub_shapes.FIELDS))
        for what, some in names.items():
            for name in some:
                with self.subTest(name):
                    self.assertEqual(set(scrub_shapes.left_in(f'{{"{name}":"a 7"}}'.encode())), {what})

    def test_a_made_up_or_plain_value_is_not(self):
        for value in (b"10000000-0000-0000-0000-000000000000", b"1000000000", b"5" + b"0" * 63, b"12:34:56:ab:cd:ef", b"123456ABCDEF", b"*" * 36,
                      ssid_blob(b"*" * 9), b"eu-disp.coolkit.cc", b"SN-ESP32C3-BASICR4-01", b"\xaa\x55\1\0\1" + bytes(63),
                      b'{"pulse0time":500,"thresholdP1":3680000,"model":"E32-2SW-P0"}'):
            with self.subTest(value):
                self.assertEqual(set(scrub_shapes.left_in(value)), set())


class PlacesTests(unittest.TestCase):
    def test_each_place_that_differs_is_counted_once(self):
        before = bytes(0x2100)
        after = bytearray(before)
        for at in (0, 31, 32, 0xFFF, 0x1000, 0x20FF):
            after[at] = 1
        self.assertEqual(scrub_shapes.places_changed(before, bytes(after)), 5)
        self.assertEqual(scrub_shapes.places_changed(before, before), 0)


class PlainTests(unittest.TestCase):
    def test_a_number_and_a_yes_or_no_stay_and_nothing_else(self):
        for value in (True, False, "on", "false", 0, -5, 230.22, 999_999_999):
            self.assertIs(scrub_shapes.plain(value), value)
        for value in ("Kitchen", "07:30", 1_733_000_000, -1e12, None, [], {"on": 1}):
            self.assertIsNone(scrub_shapes.plain(value))

    def test_the_firmwares_words_are_a_fields_name_and_a_plain_value(self):
        value = json.dumps({"mode": "on", "n": 12, "name": "Kitchen"}, separators=(",", ":")).encode()
        self.assertEqual([found[0] for found in scrub_shapes.WORDS.finditer(value)],
                         [b'"mode":"on"', b'"n":12', b'"name":'])


if __name__ == "__main__":
    unittest.main()

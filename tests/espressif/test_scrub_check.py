"""The search of a scrubbed copy finds by itself each thing the scrub should
have taken out: by its place, by its shape, and by its not being known."""
import re
import unittest
from unittest import mock

from tests.espressif import test_scrub as made
from tests.espressif.test_inspect_stock_nvs import entry, page, variable
from tests.espressif.test_nvs_store import erased
from tools.autoflash import anonymise
from tools.espressif import flashmap, scrub, scrub_check

UNKNOWN, UNUSED = "a setting the tool does not know", "a setting no longer in use"


def left(image: bytes) -> set[str]:
    return set(scrub_check.left(image))


def in_a_kept_setting(value: bytes) -> bytes:
    """A flash with `value` in a setting the scrub keeps as it is."""
    return made.whole(made.settings("outlets", variable(1, 0x21, "conf", value)))


class PlaceTests(unittest.TestCase):
    def test_a_scrubbed_copy_holds_nothing(self):
        for space, key, value, _secrets in made.HOLDS:
            for state, image in made.states(space, key, value):
                with self.subTest(f"{space}/{key}", state=state):
                    self.assertEqual(left(scrub.scrub(image)[0]), set())
        self.assertEqual(left(scrub.scrub(made.flash())[0]), set())

    def test_each_is_found_where_the_scrubs_own_step_for_it_leaves_it(self):
        for space, key, value, _secrets in made.HOLDS:
            image = made.whole(made.settings(space, variable(1, 0x21, key, value)))
            kept = scrub.RULES.get((space, re.sub(r"\d+\Z", "N", key)))
            # By its place alone: no shape helps.
            with self.subTest(f"{space}/{key}"), mock.patch.object(scrub_check, "SHAPES", ()), \
                    mock.patch.object(scrub_check, "_named_with_length", return_value=False), \
                    mock.patch.object(scrub, "rule_for", lambda *_name: lambda data, _to: data), \
                    mock.patch.object(scrub, "RULES", {(space, key): None}), mock.patch.object(scrub, "_noted"):
                found = left(scrub.scrub(image)[0])
                self.assertTrue(found - {UNKNOWN} if kept else found >= {UNKNOWN}, found)

    def test_a_copy_with_any_left_is_never_sent(self):
        for space, key, value, _secrets in made.HOLDS:
            with self.subTest(f"{space}/{key}"):
                taken = anonymise.Taken(checks=[scrub_check.left])
                with self.assertRaises(anonymise.Missed):
                    anonymise.check({"flash.bin": made.whole(made.settings(space, variable(1, 0x21, key, value)))}, taken)

    def test_every_field_of_a_record_is_looked_at(self):
        clean = scrub.scrub(made.whole(made.settings("factory", variable(1, 0x21, "info", made.FACTORY))))[0]
        at = clean.index(b"SN-ESP32C3-BASICR4-01") - 20
        self.assertEqual(left(clean), set())
        for name, place, value in (("chip_mac", 4, b"0A1B2C3D4E5F"), ("deviceid", 52, b"1000abcdee"),
                                   ("factory_apikey", 68, made.APIKEY), ("sta_mac", 108, b"0A:1B:2C:3D:4E:5F"),
                                   ("sap_mac", 126, b"0A:1B:2C:3D:4E:5F")):
            with self.subTest(name):
                spoilt = clean[:at + place] + value + clean[at + place + len(value):]
                self.assertIn("the factory record's identity", left(spoilt))
        for layout, places in (((1, 142), (38, 71, 136)), ((1, 110), (38, 71, 104)), ((2, 176), (71, 104, 169))):
            clean = scrub.scrub(made.whole(made.settings("pair", variable(1, 0x21, "info", made.paired(layout=layout)))))[0]
            at = clean.index(b"eu-disp.coolkit.cc") - 6
            self.assertEqual(left(clean), set())
            for place in places:
                with self.subTest(layout, place=place):
                    self.assertIn("the pair record's network", left(clean[:at + place] + b"x" + clean[at + place + 1:]))
                    # Past a field's first 0, too.
                    self.assertIn("the pair record's network",
                                  left(clean[:at + place + 3] + b"\0xy" + clean[at + place + 6:]) if place != places[2]
                                  else left(clean[:at + place + 2] + b"x" + clean[at + place + 3:]))

    def test_every_network_of_before_is_looked_at(self):
        for one in range(5):
            for at in (4, 36, 101, 107):
                info = bytearray(b"\xff" * 700)
                info[one * 140 + at] = 0x41
                self.assertIn("the networks it was on before", left(made.whole(made.settings(
                    "nvs.net80211", variable(1, 0x21, "sta.apinfo", bytes(info))))))

    def test_what_a_field_cleared_by_its_first_byte_still_holds_is_found(self):
        for key, value, what in (("sta.ssid", bytes(5) + b"ldNetwork", "a Wi-Fi network's name"),
                                 ("sta.pswd", b"\0lder-secret", "a Wi-Fi password")):
            self.assertIn(what, left(made.whole(made.settings("nvs.net80211", variable(1, 0x21, key, value)))))

    def test_an_entry_no_longer_in_use_is_found_whatever_it_is(self):
        row = variable(1, 0x21, "conf", b"\1\2\3\4")
        image = made.settings("outlets", row)
        self.assertEqual(left(made.whole(image)), set())
        self.assertIn(UNUSED, left(made.whole(erased(image, 1, 2))))
        self.assertIn(UNUSED, left(made.whole(image[:-32] + b"secret" + image[-26:])))
        row[1] = b"\1\2\3\4secret".ljust(32, b"\xff")
        self.assertIn("something past a setting's end", left(made.whole(made.settings("outlets", row))))

    def test_a_setting_not_known_is_found_by_its_name_alone(self):
        for space, key in (("somebody", "n"), ("nvs.net80211", "sta.new")):
            self.assertIn(UNKNOWN, left(made.whole(made.settings(space, [entry(1, 0x01, key, data=b"\1")]))))
        self.assertIn(UNKNOWN, left(made.whole(page([entry(7, 0x01, "stray", data=b"\1")]))))


class ShapeTests(unittest.TestCase):
    def test_a_value_shaped_as_one_that_names_someone_is_found_under_any_key(self):
        for what, value in (
                ("a key", made.ACCOUNT), ("a key", b"5a" * 16), ("a key", b"5A" * 10), ("a token", b"aB3" * 8),
                ("a device id", b"1000abcdef"), ("a device id", b"id=1000abcdef;"),
                ("a MAC", b"0a:1b:2c:3d:4e:5f"), ("a MAC", b"0A-1B-2C-3D-4E-5F"),
                ("an email address", b"someone@example.org"), ("a phone number", b"+447700900123"),
                ("an internet address", b"192.0.2.7"), ("a server", b"home.example.org"),
                ("a place", b"Europe/London"), ("a time", b"1733000000123"),
                ("a Wi-Fi network's name", made.ssid_blob(made.SSID)),
                ("a Wi-Fi network's name", b"\1\2" + made.ssid_blob(b"Hm")),
                ("a router's MAC", b'{"bssid":"x"}'), ("a time zone", b'{"timeZone":8}'),
                ("the owner's account key", b'{"userApikey":"abc"}'), ("a location", b'{"lat":51.5}'),
                ("the device's key", b'{"devicekey" : "abc'), ("timers", b'{"timers":[1]}')):
            with self.subTest(what, value=value):
                self.assertIn(what, left(in_a_kept_setting(value)))

    def test_each_field_that_holds_something_is_found_in_any_setting(self):
        names = {"the owner's account key": ("finalUserApikey", "userApikey"), "the device id": ("deviceid",),
                 "the device's key": ("apikey", "encrypt_key", "devicekey"), "the device's license hash": ("sha256",),
                 "the device's cipher key": ("flashCipher",), "its product number": ("PID",),
                 "a Wi-Fi network's name": ("ssid",), "a Wi-Fi password": ("passwd",), "a router's MAC": ("bssid",),
                 "a time zone": ("timeZone",), "timers": ("timers",), "a location": ("lat", "lon", "lng", "city"),
                 "a time": ("upgradeSequence", "lastUpdateTime")}
        self.assertEqual({name.encode() for some in names.values() for name in some}, set(scrub_check.FIELDS))
        for what, some in names.items():
            for name in some:
                with self.subTest(name):
                    self.assertEqual(left(in_a_kept_setting(f'{{"{name}":"a 7"}}'.encode())), {what})

    def test_a_made_up_or_plain_value_is_not(self):
        for value in (made.MADE_KEY, b"1000000000", b"5" + b"0" * 63, b"12:34:56:ab:cd:ef", b"123456ABCDEF", b"*" * 36,
                      made.ssid_blob(b"*" * 9), b"eu-disp.coolkit.cc", b"SN-ESP32C3-BASICR4-01", b"\xaa\x55\1\0\1" + bytes(63),
                      b'{"pulse0time":500,"thresholdP1":3680000,"model":"E32-2SW-P0"}',
                      b'{"calib_coefficient0":"1,2,[0.970000,-1234567890,3],[1.012345,1000123456,-1733000000]"}'):
            with self.subTest(value):
                self.assertEqual(left(in_a_kept_setting(value)), set())


class OutsideTests(unittest.TestCase):
    def test_anything_beside_the_firmware_is_found_with_where(self):
        after = made.APP_AT + len(made.firmware())
        self.assertEqual(left(made.whole()), set())
        for at, where in ((0x4000, "no partition"), (flashmap.TABLE_AT + 0x800, "no partition"), (0x19000, "reserve"),
                          (0x1D004, "otadata"), (0x1D800, "otadata"), (0x1F000, "phy_init"), (after, "ota_0"),
                          (made.SPARE_AT, "ota_1"), (made.STORAGE_AT, "storage"), (made.PAST_AT, "no partition")):
            with self.subTest(hex(at)):
                self.assertEqual(left(made.whole(b"", (at, b"x"))), {f"something the tool does not know, in {where}"})

    def test_an_efuse_file_with_anything_of_the_chips_alone_is_found(self):
        for efuse in (flashmap.esp32c3_efuse(anonymise.MADE_UP_MAC, 3), flashmap.esp32_efuse(anonymise.MADE_UP_MAC)):
            self.assertEqual(list(scrub_check.left_in_efuse(efuse)), [])
            places = (0x30, 0x3F, 0x50, 0x70) if len(efuse) > 124 else (28, 60, 103, 108, 123)
            for at in places:
                self.assertEqual(list(scrub_check.left_in_efuse(efuse[:at] + b"\1" + efuse[at + 1:])),
                                 ["the chip's unique number or a key"], at)
            self.assertEqual(list(scrub_check.left_in_efuse(flashmap.efuse_with_mac(efuse, "0a:1b:2c:3d:4e:5f"))), ["a MAC"])


if __name__ == "__main__":
    unittest.main()

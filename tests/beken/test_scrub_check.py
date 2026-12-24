"""The search of a scrubbed Beken copy finds by itself each thing the scrub
should have taken out: by its place, by its shape, and by its not being known."""
import unittest
from unittest import mock

from tests.beken import test_scrub as made
from tools.autoflash import anonymise, scrub_shapes
from tools.beken import ef40, rbl, scrub, scrub_check
from tools.beken.rebuild_dump import stripe

UNKNOWN, UNUSED = "a setting the tool does not know", "a setting no longer in use"


def left(image: bytes) -> set[str]:
    return set(scrub_check.left(image))


def clean(values: dict[bytes, bytes], *after: bytes) -> bytes:
    """A flash with nothing in it but these values, as they are."""
    return scrub.scrub(made.whole(made.store({})))[0][:scrub.STORE.start] + made.store(values, *after) + scrub.scrub(
        made.whole(made.store({})))[0][scrub.STORE.stop:]


class PlaceTests(unittest.TestCase):
    def test_a_scrubbed_copy_holds_nothing(self):
        for name, value, _secrets in made.HOLDS:
            for state, image in made.states(name, value):
                with self.subTest(name, state=state):
                    self.assertEqual(left(scrub.scrub(image)[0]), set())
        self.assertEqual(left(scrub.scrub(made.flash())[0]), set())
        update = (scrub.DOWNLOAD.start, rbl.pack(b"\x06" * 500, version="1.1.0"))
        self.assertEqual(left(scrub.scrub(made.whole(made.store({}), update, (34 * 1000, stripe(b"\x09" * 64))))[0]), set())

    def test_each_is_found_where_the_scrubs_own_step_for_it_leaves_it(self):
        for name, value, _secrets in made.HOLDS:
            with self.subTest(name), mock.patch.object(scrub, "RULES", {name: scrub.whole}), \
                    mock.patch.object(scrub, "_noted"):
                self.assertTrue(left(scrub.scrub(made.whole(made.store({name: value})))[0]))

    def test_what_is_known_is_found_by_its_place_alone(self):
        for name, what in ((b"wifi-ssid", "a Wi-Fi network's name"), (b"wifi-pass", "a Wi-Fi password"),
                           (b"ssid", "a Wi-Fi network's name"), (b"pass", "a Wi-Fi password"),
                           (b"apiKey", "the owner's account key"), (b"app-apikey", "the device's key"),
                           (b"secureCertSha256", "the device's certificate")):
            with self.subTest(name), mock.patch.object(scrub_shapes, "SHAPES", ()):
                self.assertIn(what, left(clean({name: b"A7"})))

    def test_a_copy_with_any_left_is_never_sent(self):
        for name, value, _secrets in made.HOLDS:
            with self.subTest(name), self.assertRaises(anonymise.Missed):
                anonymise.check({"flash.bin": clean({name: value})}, anonymise.Taken(checks=[scrub_check.left]))

    def test_a_node_no_longer_in_use_is_found_whatever_it_is(self):
        self.assertEqual(left(clean({b"RecoverFlag": bytes(4)})), set())
        for status in (ef40.UNWRITTEN, ef40.BEGUN, ef40.BEING_REPLACED, ef40.DELETED):
            with self.subTest(status):
                self.assertEqual(left(clean({b"RecoverFlag": bytes(4)}, made.node(b"RecoverFlag", bytes(4), status))), {UNUSED})
        self.assertEqual(left(clean({b"RecoverFlag": bytes(4)}, b"Kitchen lamp")), {UNUSED})
        image = bytearray(clean({}))
        image[scrub.STORE.start + 0x1000 + 14] = 0x41   # a sector's spare bytes
        self.assertEqual(left(bytes(image)), {UNUSED})

    def test_a_setting_not_known_is_found_by_its_name_alone(self):
        self.assertEqual(left(clean({b"nickname": b"\1"})), {UNKNOWN})

    def test_anything_of_matters_is_found(self):
        image = made.whole(made.store({}), matter=ef40.build({b"g/fidx": b"\1"}, len(scrub.MATTER_STORE)))
        self.assertIn("Matter's settings", left(image))
        for at in (8, 0x14, 0x3F, 0x14D):
            image = bytearray(clean({}))
            image[scrub.MATTER_FACTORY.start + at] = 0x42
            with self.subTest(hex(at)):
                self.assertEqual(left(bytes(image)), {"Matter's pairing code or serial number"})

    def test_a_value_shaped_as_one_that_names_someone_is_found_in_a_setting_that_is_kept(self):
        self.assertEqual(left(clean({b"outlet&info": b'{"id":"1000abcdef"}'})), {"a device id"})
        self.assertEqual(left(clean({b"elecCalibCoef": b"1000abcdef", b"factory": made.APIKEY})), set())


class OutsideTests(unittest.TestCase):
    def test_anything_beside_the_firmware_is_found_with_where(self):
        after = scrub.APP.start + len(made.app()[0][1])
        self.assertEqual(left(clean({})), set())
        for at in (after, 0x1E5000, scrub.DOWNLOAD.start, scrub.FACTORY.start + 0x200, 0x3E1000, 0x3EE000, 0x3FE000,
                   0x3FF15C):
            with self.subTest(hex(at)):
                image = bytearray(clean({}))
                image[at] = 0x41
                self.assertEqual(left(bytes(image)), {scrub_check.UNKNOWN.format(at)})
        for at in (0x5000, 0x10FFF):   # in the bootloader's space, by its block of 34 bytes
            image = bytearray(clean({}))
            image[at] = 0x41
            self.assertEqual(len(left(bytes(image))), 1, hex(at))


if __name__ == "__main__":
    unittest.main()

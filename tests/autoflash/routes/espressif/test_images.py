"""The images an Espressif device is given: routes/espressif/images.py."""
import unittest
from pathlib import Path
from unittest import mock

from tests.autoflash.routes.espressif.test_espressif import RouteTestCase
from tools.autoflash import kinds
from tools.autoflash.routes import update
from tools.autoflash.routes.espressif import images
from tools.espressif import chips


class MotorImageTests(RouteTestCase):
    """A Dual R3 that drives a motor given ESPHome's build for it, whose outputs
    are interlocked in the build itself (devices/sonoff-dualr3/esphome-motor.yaml);
    one in relay mode given its own, as before."""

    def image(self, drives, own=None):
        ctx = self.ctx(device_kind="sonoff-dualr3")
        ctx.esphome_firmware = own
        with mock.patch.object(images.motor, "drives", return_value=drives), \
                mock.patch.object(images.imprint, "imprint", side_effect=lambda image, ssid, password: image):
            return images.esphome_image(ctx, "Home", "pw")

    def test_a_device_that_drives_a_motor_is_given_the_motors_build(self):
        pin = images.PINS["sonoff-dualr3"][kinds.MOTOR_ESPHOME]
        self.assertEqual(pin["config"], "devices/sonoff-dualr3/esphome-motor.yaml")
        self.assertEqual(self.image(True), images.published_image(kinds.SONOFF_DUALR3, motor=True))

    def test_one_in_relay_mode_is_given_its_own_as_before(self):
        self.assertEqual(self.image(False), images.published_image(kinds.SONOFF_DUALR3))
        self.assertNotEqual(images.published_image(kinds.SONOFF_DUALR3),
                            images.published_image(kinds.SONOFF_DUALR3, motor=True))

    def test_the_persons_own_build_is_theirs_whatever_the_mode(self):
        with mock.patch.object(images, "image_for", return_value=b"own") as made:
            ctx = self.ctx(device_kind="sonoff-dualr3")
            ctx.esphome_firmware = Path("own.bin")
            with mock.patch.object(images.motor, "drives", return_value=True):
                images.esphome_image(ctx, "Home", "pw")
        self.assertEqual(made.call_args.kwargs["own"], Path("own.bin"))

    def test_a_kind_with_no_motor_build_has_none(self):
        with self.assertRaisesRegex(images.ImageError, "for a motor"):
            images.image_pin(kinds.SONOFF_S60, motor=True)

    def test_the_motors_builds_are_this_projects_too(self):
        section = images.PINS["sonoff-dualr3"]
        builds = update.published_builds(kinds.SONOFF_DUALR3)
        self.assertIn(section[kinds.MOTOR_ESPHOME]["built"], builds)
        self.assertIn(section["esphome"]["built"], builds)

    def test_both_builds_are_one_release(self):
        # The device answers its release alike whichever it runs (report.check_release).
        section = images.PINS["sonoff-dualr3"]
        self.assertEqual(section[kinds.MOTOR_ESPHOME]["version"], section["esphome"]["version"])



class BootloaderOrderTests(unittest.TestCase):
    """What an update takes as newer (images.bootloader_newer)."""

    def test_only_one_published_before_the_pinned_one_is_older(self):
        from tools.espressif import chips
        for chip in chips.ALL:
            pinned = images.bootloaders(chip)[-1][0]
            self.assertNotIn(pinned, [digest for digest, _ in images.EARLIER_BOOTLOADERS[chip.key]])
            with mock.patch.dict(images.EARLIER_BOOTLOADERS, {chip.key: (("0" * 64, 0x5000), ("2" * 64, 0x5000))}):
                self.assertTrue(images.bootloader_newer(chip, "0" * 64))
                self.assertTrue(images.bootloader_newer(chip, "2" * 64))
                for found in (pinned, "1" * 64, None):   # this one, Sonoff's or another's, or none known
                    self.assertFalse(images.bootloader_newer(chip, found))


class Esp8266AppTests(unittest.TestCase):
    """An ESP8266's ESPHome checked as what it is (images.check_app): eboot
    then the app, intact, with no ESP-IDF app description to look for."""

    def setUp(self):
        from tests.autoflash.test_imprint import placeholder_payload
        from tests.espressif.test_esp8266_image import elf2bin
        self.image = elf2bin(app_rodata=placeholder_payload())

    def test_eboot_then_an_intact_app_is_taken(self):
        images.check_app(self.image, "esphome.bin", chips.ESP8266)

    def test_one_not_intact_is_refused(self):
        changed = bytearray(self.image)
        changed[-40] ^= 0xFF
        with self.assertRaisesRegex(images.ImageError, "fails its own integrity check"):
            images.check_app(bytes(changed), "esphome.bin", chips.ESP8266)

    def test_an_esp32_image_is_refused_for_it_and_it_for_an_esp32(self):
        from tests.autoflash.test_imprint import build_image
        with self.assertRaisesRegex(images.ImageError, "not eboot's sector then an app"):
            images.check_app(build_image(b"x" * 0x3000), "esphome.bin", chips.ESP8266)
        with self.assertRaises(images.ImageError):
            images.check_app(self.image, "esphome.bin", chips.ESP32C3)

    def test_the_s20s_published_image_is_taken_and_imprinted_as_it_is(self):
        from tools.autoflash import imprint
        from tools.espressif import esp8266_image
        published = images.published_image(kinds.SONOFF_S20)
        imprinted = images.image_for("Home", "a-password", kind=kinds.SONOFF_S20)
        self.assertTrue(esp8266_image.intact(imprinted))
        self.assertTrue(imprint.derived_from(imprinted, published))
        self.assertEqual(imprint.imprinted_ssid(imprinted, published), "Home")

    def test_anything_else_with_eboots_magic_is_refused(self):
        other = bytearray(self.image)
        other[4:8] = (0x40080000).to_bytes(4, "little")   # eboot's entry an ESP32's
        with self.assertRaisesRegex(images.ImageError, "esphome.bin is not eboot's sector then an app"):
            images.check_app(bytes(other), "esphome.bin", chips.ESP8266)


if __name__ == "__main__":
    unittest.main()

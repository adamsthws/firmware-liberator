"""The images an Espressif device is given: routes/espressif/images.py."""
import unittest
from pathlib import Path
from unittest import mock

from tests.autoflash.routes.espressif.test_espressif import RouteTestCase
from tools.autoflash import kinds
from tools.autoflash.routes import update
from tools.autoflash.routes.espressif import images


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


if __name__ == "__main__":
    unittest.main()

"""The ESP8266 routes: the steps from Sonoff's firmware built so far, and
what the runner is told of them."""
import unittest

from tools.autoflash.routes import esp8266


class RouteTests(unittest.TestCase):
    def test_to_tasmota_it_goes_through_the_installer_and_on_to_tasmota_set_up(self):
        self.assertEqual([step for step, _, _ in esp8266.steps_for("tasmota", "sonoff")],
                         ["A5", "B1", "B2", "N1", "B4", "L1", "W1", "W2", "F4"])
        self.assertIs(dict((step, run) for step, _, run in esp8266.steps_for("tasmota"))["F4"],
                      esp8266.tasmota.step_configure, "set up as every Tasmota the tool installs, then lite's "
                      "SetOption65 undone (test_tasmota.ConfigureTests)")

    def test_to_esphome_its_image_is_checked_then_written_by_the_installer_and_found(self):
        self.assertEqual([step for step, _, _ in esp8266.steps_for("esphome", "sonoff")],
                         ["A5", "B1", "B2", "N1", "B4", "L1", "I1", "I2"])
        self.assertIs(dict((step, run) for step, _, run in esp8266.steps_for("esphome"))["I2"],
                      esp8266.arrived.step_esphome_check, "found as on every Espressif device")

    def test_the_tasmota_it_installs_is_the_release_pinned_for_the_esp8266(self):
        from tools.autoflash import kinds
        from tools.espressif import chips
        self.assertEqual(esp8266.published_version(kinds.SONOFF_S20, "tasmota"),
                         chips.ESP8266.pin("tasmota")["version"])
        self.assertEqual(esp8266.published_version(kinds.SONOFF_S20, "esphome"),
                         esp8266.espressif_images.image_pin(kinds.SONOFF_S20)["version"])

    def test_there_is_no_route_from_a_converted_device_yet(self):
        self.assertEqual(esp8266.SOURCES, ("sonoff",))
        with self.assertRaises(ValueError):
            esp8266.steps_for("tasmota", "esphome")
        self.assertEqual(esp8266.steps_for("tasmota", "tasmota"), [])

    def test_what_writes_and_what_only_reads(self):
        self.assertEqual(esp8266.DESTRUCTIVE_STEPS, {"B2", "L1", "W1", "W2", "F4", "I1"})
        steps = {step for firmware in esp8266.FIRMWARES for step, _, _ in esp8266.steps_for(firmware)}
        self.assertEqual(esp8266.READ_ONLY_STEPS & steps, {"A5", "B1"})
        self.assertEqual(steps - set(esp8266.STAGE_NAMES), set())
        self.assertEqual(steps - set(esp8266.PLAIN_DESCRIPTION), set())
        self.assertIn(esp8266.POINT_OF_NO_RETURN, esp8266.ATTEMPTED_EVIDENCE)


if __name__ == "__main__":
    unittest.main()

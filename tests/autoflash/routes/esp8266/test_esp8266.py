"""The ESP8266 routes: the steps from Sonoff's firmware built so far, and
what the runner is told of them."""
import unittest

from tools.autoflash.routes import esp8266


class RouteTests(unittest.TestCase):
    def test_from_sonoff_it_goes_through_the_installer_and_stops_where_writing_the_firmware_is_not_built(self):
        for firmware in esp8266.FIRMWARES:
            with self.subTest(firmware=firmware):
                self.assertEqual([step for step, _, _ in esp8266.steps_for(firmware, "sonoff")],
                                 ["B1", "B2", "N1", "B4", "L1", "W0"])

    def test_there_is_no_route_from_a_converted_device_yet(self):
        self.assertEqual(esp8266.SOURCES, ("sonoff",))
        with self.assertRaises(ValueError):
            esp8266.steps_for("tasmota", "esphome")
        self.assertEqual(esp8266.steps_for("tasmota", "tasmota"), [])

    def test_what_writes_and_what_only_reads(self):
        self.assertEqual(esp8266.DESTRUCTIVE_STEPS, {"B2", "L1"})
        self.assertLessEqual(esp8266.READ_ONLY_STEPS & {"B1", "B2", "N1", "B4", "L1", "W0"}, {"B1"})
        self.assertIn(esp8266.POINT_OF_NO_RETURN, esp8266.ATTEMPTED_EVIDENCE)


if __name__ == "__main__":
    unittest.main()

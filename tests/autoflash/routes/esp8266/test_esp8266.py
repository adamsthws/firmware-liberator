"""The ESP8266 routes: the steps from Sonoff's firmware built so far, and
what the runner is told of them."""
import unittest

from tools.autoflash import errors, failures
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

    def test_from_the_installer_as_from_sonoffs_firmware_less_what_put_it_there(self):
        # A run stopped part way left it there: N1, B4 and L1 again, as W1
        # and I1 read L1's choice from the run; back to Sonoff's, no N1, A5
        # first, as on every route: what it fetches, fetched before the
        # installer's own network is joined (sonoff.step_files).
        self.assertEqual([step for step, _, _ in esp8266.steps_for("tasmota", "installer")],
                         ["A5", "N1", "B4", "L1", "W1", "W2", "F4"])
        self.assertEqual([step for step, _, _ in esp8266.steps_for("esphome", "installer")],
                         ["A5", "N1", "B4", "L1", "I1", "I2"])
        self.assertEqual([step for step, _, _ in esp8266.steps_for("sonoff", "installer")], ["A5", "B4", "R1", "R2"])
        self.assertIs(dict((step, run) for step, _, run in esp8266.steps_for("sonoff", "installer"))["A5"],
                      esp8266.sonoff.step_files)

    def test_from_a_tasmota_without_its_template_on_as_from_tasmota(self):
        self.assertEqual([step for step, _, _ in esp8266.steps_for("tasmota", "untemplated")], ["A5", "W2", "F4"])
        self.assertEqual([step for step, _, _ in esp8266.steps_for("sonoff", "untemplated")], ["A5", "L2", "R1", "R2"])
        self.assertEqual(esp8266.steps_for("esphome", "untemplated"), [esp8266.MOVE_NOT_BUILT])

    def test_from_a_converted_device_back_to_sonoff_through_the_installer_and_no_move_yet(self):
        self.assertEqual(esp8266.SOURCES, ("sonoff", "tasmota", "esphome", "installer", "untemplated"))
        self.assertEqual([step for step, _, _ in esp8266.steps_for("sonoff", "tasmota")], ["A5", "L2", "R1", "R2"])
        self.assertEqual([step for step, _, _ in esp8266.steps_for("sonoff", "esphome")], ["A5", "X3", "R1", "R2"])
        self.assertEqual(esp8266.steps_for("esphome", "tasmota"), [esp8266.MOVE_NOT_BUILT])
        self.assertEqual(esp8266.steps_for("tasmota", "esphome"), [esp8266.MOVE_NOT_BUILT])
        with self.assertRaisesRegex(errors.NothingWritten, "not built yet") as stopped:
            esp8266.step_move_not_built(None)
        self.assertEqual(failures.class_of(stopped.exception), "unsupported-device")
        self.assertEqual(esp8266.steps_for("tasmota", "tasmota"), [])

    def test_what_writes_and_what_only_reads(self):
        self.assertEqual(esp8266.DESTRUCTIVE_STEPS, {"B2", "L1", "W1", "W2", "F4", "I1", "L2", "X3", "R1"})
        steps = {step for source in esp8266.SOURCES for firmware in esp8266.FIRMWARES
                 for step, _, _ in (esp8266.steps_for(firmware, source) if firmware != "sonoff" or source != "sonoff"
                                    else [])}
        self.assertEqual(esp8266.READ_ONLY_STEPS & steps, {"A5", "B1"})
        self.assertEqual(steps - set(esp8266.STAGE_NAMES), set())
        self.assertEqual(steps - set(esp8266.PLAIN_DESCRIPTION), set())
        self.assertIn(esp8266.POINT_OF_NO_RETURN, esp8266.ATTEMPTED_EVIDENCE)


if __name__ == "__main__":
    unittest.main()

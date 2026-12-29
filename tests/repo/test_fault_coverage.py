"""tools/repo/fault_coverage.py: the fault suites' scenarios named as the
situations and cells tools/repo/suite_coverage.py checks."""

import unittest

from tools.repo import fault_coverage


class SituationTests(unittest.TestCase):
    def test_a_situation_is_its_fault_and_the_kind_its_argument_names(self):
        def named(fault, arg):
            return fault_coverage.situation({"fault": fault, "arg": arg})
        self.assertEqual(named("outage", 30), "outage")
        self.assertEqual(named("cancel", "new"), "cancel-new")
        self.assertEqual(named("double", "outage-30"), "double-outage")
        self.assertEqual(named("legacy", "v2.0.2+U5off"), "legacy")
        self.assertEqual(fault_coverage.cell("beken", {"route": "sonoff>readout-all"}), ("readout", "beken"))
        self.assertEqual(fault_coverage.cell("espressif", {"route": "tasmota>esphome"}),
                         ("conversion", "espressif"))


    def test_a_fault_inside_the_end_of_run_check_is_its_own_situation_not_the_steps(self):
        """An outage tried at an ESP8266's steps once counted as its check's, which none was tried in."""
        self.assertEqual(fault_coverage.situation({"fault": "outage", "arg": 30, "step": "end"}), "end-check-outage")
        self.assertEqual(fault_coverage.situation({"fault": "outage", "arg": 30, "step": "F4"}), "outage")
        tried = fault_coverage.tried()
        self.assertEqual(tried["end-check-outage"], {("conversion", "espressif"), ("conversion", "beken")})
        self.assertEqual(tried["end-check-deviceoff"], {("conversion", "esp8266")})


    def test_a_fault_at_the_read_of_sonoffs_settings_is_its_own_situation_and_a_setting_changed_after_it(self):
        def named(**more):
            return fault_coverage.situation({"step": "B4", "fault": "crash", "arg": 1, "at": "settings-read", **more})
        self.assertEqual(named(), "settings-crash")
        self.assertEqual(named(fault="ctrlc", arg="once"), "settings-ctrlc-once")
        self.assertEqual(named(at="settings-kept", then="changed"), "settings-changed")
        self.assertEqual(named(at=40), "crash")
        tried = fault_coverage.tried()
        self.assertEqual(tried["settings-changed"], {("conversion", "espressif"), ("conversion", "esp8266")})
        self.assertIn(("conversion", "beken"), fault_coverage.NOT_IN["settings-changed"])
        for name in (name for name in tried if name.startswith("settings-")):
            self.assertEqual(fault_coverage.NOT_EVERYWHERE[name][0], ("conversion",), name)


class SuitesTests(unittest.TestCase):
    def test_every_familys_fault_suite_is_counted(self):
        from tools.repo import suite_coverage
        self.assertEqual(set(fault_coverage.suites()), set(suite_coverage.FAMILIES))


class ReasonsTests(unittest.TestCase):
    """Each ESP8266 cell left out for a fact of the code, held to it."""

    def test_an_esp8266s_routes_find_a_tasmota_without_its_template_so_its_cell_is_to_come(self):
        from tools.autoflash.routes import beken, esp8266, espressif
        self.assertIn("untemplated", espressif.SOURCES)
        self.assertIn("untemplated", esp8266.SOURCES)
        self.assertNotIn("untemplated", beken.SOURCES)
        self.assertEqual(fault_coverage.NOT_EVERYWHERE["notemplate-generic"][0], ("conversion",))
        self.assertIn(("conversion", "beken"), fault_coverage.NOT_IN["notemplate-generic"])
        self.assertIn(("conversion", "esp8266"), fault_coverage.NOT_YET["notemplate-generic"])

    def test_an_esp8266s_record_outlasts_the_way_back_so_its_stale_cells_are_to_come(self):
        from tools.autoflash.routes.esp8266 import images, sonoff
        kept = sonoff.restore_ranges((0x81000, 0xD1000), 0xFB000)
        self.assertFalse([span for span in kept if span[0] < images.RECORD_AT + 0x1000 and images.RECORD_AT < span[1]])
        for status in ("complete", "running"):
            self.assertEqual(fault_coverage.NOT_YET[f"stale-{status}"], (("conversion", "esp8266"),))

    def test_no_esp8266_route_fails_its_record_as_asked(self):
        # --simulate-record-failure fails D5's write (routes/espressif/helper.py)
        # alone: an ESP8266's record goes through helper_steps.keep_record.
        from pathlib import Path
        from tools.autoflash.routes import esp8266
        for path in Path(esp8266.__file__).parent.glob("*.py"):
            self.assertNotIn("SIMULATED_RECORD_FAILURES", path.read_text(encoding="utf-8"), path.name)


if __name__ == "__main__":
    unittest.main()

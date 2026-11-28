"""wifi_security: which firmware joins a network offering WPA3 alone, and the
run stopped before writing one that does not."""

from __future__ import annotations

import copy
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import helper_protocol, kinds, prompts, routes, wifi_security
from tools.autoflash.errors import Abort
from tools.autoflash.routes import beken, espressif
from tools.autoflash.state import DONE, FAILED, PENDING, RunState

PINS = json.loads(wifi_security.FIRMWARE_JSON.read_text(encoding="utf-8"))


class TableTests(unittest.TestCase):
    def test_every_firmware_a_kind_goes_to_is_in_the_table(self):
        # Sonoff's own keeps the Wi-Fi it saved, so it is not.
        families = {"espressif": espressif.FIRMWARES, "beken": beken.FIRMWARES}
        for kind in kinds.ALL:
            for firmware in families[kind.family]:
                if firmware != "sonoff":
                    with self.subTest(kind=kind.key, firmware=firmware):
                        self.assertIn((firmware, kind.chip), wifi_security.JOINS_WPA3_ONLY)
                        self.assertIn(firmware, wifi_security.NAMES)

    def test_not_known_is_none(self):
        self.assertTrue(wifi_security.joins_wpa3_only("esphome", "esp32c3"))
        self.assertIs(wifi_security.joins_wpa3_only("tasmota", "esp32c3"), False)
        self.assertIsNone(wifi_security.joins_wpa3_only("openbeken", "bk7238"))
        self.assertIsNone(wifi_security.joins_wpa3_only("esphome", "a chip never seen"))


class CheckedAgainstTests(unittest.TestCase):
    """Each entry says the release it was read for: one firmware.json pins
    past it is to be read again."""

    def test_every_entry_was_checked_against_the_release_firmware_json_pins(self):
        self.assertEqual(wifi_security.unchecked(PINS), [],
                         "a pin moved past what the WPA3 table was checked against: check each entry named again")

    def test_every_pinned_firmware_is_followed_by_its_entry(self):
        # Each entry's field names what its chip's pins carry, but where the
        # route is still to come (ESPHome on the ESP8266). Tasmota on the
        # ESP8266 is pinned with the rest, so its entry follows the release.
        for (firmware, chip), entry in wifi_security.JOINS_WPA3_ONLY.items():
            if (firmware, chip) != ("esphome", "esp8266"):
                with self.subTest(firmware=firmware, chip=chip):
                    self.assertTrue(wifi_security.pinned(PINS, firmware, chip, entry.field))

    def test_a_pin_moved_past_its_entry_says_to_check_it_again(self):
        moved = copy.deepcopy(PINS)
        moved["espressif"]["esp32c3"]["tasmota"]["version"] = "16.1.0"
        moved["beken"]["sonoff-s61"]["openbeken"]["version"] = "1.18.321-1"
        said = wifi_security.unchecked(moved)
        self.assertEqual(len(said), 2, said)
        self.assertIn("Tasmota on the esp32c3: the WPA3 table (tools/autoflash/wifi_security.py, JOINS_WPA3_ONLY) "
                      "was checked against version 16.0.0, and artifacts/firmware.json now pins 16.1.0", said[0])
        self.assertIn("OpenBeken on the bk7238", said[1])
        # A build of this project's of the same release is no new release.
        moved["beken"]["sonoff-s61"]["openbeken"]["version"] = "1.18.320-9"
        self.assertEqual(len(wifi_security.unchecked(moved)), 1)


class RefusalTests(unittest.TestCase):
    def test_only_wpa3_alone_is_in_the_way_of_a_firmware_that_cannot_join_it(self):
        for security in (None, *helper_protocol.SECURITIES):
            with self.subTest(security=security):
                refused = wifi_security.refusal("tasmota", "esp32c3", security, "Sonoff S60")
                self.assertEqual(refused is not None, security == helper_protocol.WPA3_ONLY)
        self.assertIsNone(wifi_security.refusal("esphome", "esp32c3", helper_protocol.WPA3_ONLY, "Sonoff S60"))
        self.assertIsNone(wifi_security.refusal("sonoff", "esp32c3", helper_protocol.WPA3_ONLY, "Sonoff S60"))

    def test_it_says_why_and_what_to_do(self):
        self.assertEqual(
            wifi_security.refusal("tasmota", "esp32c3", helper_protocol.WPA3_ONLY, "Sonoff S60"),
            "your Wi-Fi offers WPA3 alone, which Tasmota on the Sonoff S60 cannot join. Nothing of Tasmota has "
            "been written, and the device stays on its installer. Set your router to accept WPA2 too (often "
            "called WPA2/WPA3 or transition mode) and run this again; or run this again and choose ESPHome, "
            "which joins it")
        # A move, whose firmware the next run would not ask for: --new does.
        self.assertIn("; or run this again with --new and choose ESPHome",
                      wifi_security.refusal("tasmota", "esp32c3", helper_protocol.WPA3_ONLY, "Sonoff S60", "esphome"))
        said = wifi_security.refusal("openbeken", "bk7238", helper_protocol.WPA3_ONLY, "Sonoff S61")
        self.assertIn("which OpenBeken on the Sonoff S61 is not known to join", said)
        self.assertNotIn("choose", said)   # none on the BK7238 is known to


class RequireJoinableTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.state = RunState.open(Path(self.directory.name))
        self.ctx = SimpleNamespace(state=self.state, running_step="D5")
        self.addCleanup(setattr, prompts, "UNATTENDED", prompts.UNATTENDED)

    def check(self, firmware: str, securities, kind: str = "sonoff-s60", source: str = "sonoff") -> dict:
        """What the run keeps for its report, once it has gone on."""
        self.state.set_input("device_kind", kind)
        self.state.set_input("firmware", firmware)
        self.state.set_input("source", source)
        helper = mock.Mock(securities=mock.Mock(side_effect=securities if isinstance(securities, Exception)
                                                else lambda: securities))
        wifi_security.require_joinable(self.ctx, helper)
        return self.state.input(wifi_security.HOME_WIFI)

    def test_the_network_joined_or_where_none_is_the_last_given_stops_a_firmware_that_cannot_join_it(self):
        for securities in (("wpa3-only", None), (None, "wpa3-only")):
            with self.subTest(securities=securities), self.assertRaisesRegex(Abort, "offers WPA3 alone"):
                self.check("tasmota", securities)

    def test_anything_else_goes_on(self):
        self.check("esphome", ("wpa3-only", None))
        self.check("tasmota", ("wpa2/wpa3", None))
        self.check("tasmota", (None, None))   # a helper that says nothing of it
        self.check("sonoff", ("wpa3-only", None))
        self.check("tasmota", helper_protocol.NoAnswer("gone"))

    def test_what_the_helper_said_is_kept_for_the_report_with_whether_the_run_stopped_for_it(self):
        self.assertEqual(self.check("tasmota", ("wpa2/wpa3", None)), {"security": "wpa2/wpa3", "refused": False})
        self.assertEqual(self.check("esphome", (None, "wpa3-only")), {"security": "wpa3-only", "refused": False})
        self.assertEqual(self.check("tasmota", helper_protocol.NoAnswer("gone")),
                         {"security": wifi_security.UNKNOWN, "refused": False})
        self.assertEqual(self.check("tasmota", (None, None)), {"security": wifi_security.UNKNOWN, "refused": False})
        with self.assertRaises(Abort):
            self.check("tasmota", ("wpa3-only", None))
        self.assertEqual(self.state.input(wifi_security.HOME_WIFI), {"security": "wpa3-only", "refused": True})

    def test_a_firmware_not_known_to_join_is_asked_about_when_attended(self):
        prompts.UNATTENDED = False
        for answer, refused in ((True, False), (False, True)):
            with self.subTest(answer=answer), \
                    mock.patch.object(wifi_security.prompts, "ask_yes_no", return_value=answer) as asked, \
                    mock.patch.object(wifi_security.prompts, "warning_box") as warned:
                if refused:
                    with self.assertRaisesRegex(Abort, "is not known to join"):
                        self.check("openbeken", ("wpa3-only", None), kind="sonoff-s61")
                else:
                    self.check("openbeken", ("wpa3-only", None), kind="sonoff-s61")
                asked.assert_called_once_with("Go on with OpenBeken all the same", default=False)
                warned.assert_called_once()
                self.assertEqual(self.state.input(wifi_security.HOME_WIFI)["refused"], refused)

    def test_a_firmware_not_known_to_join_stops_an_unattended_run(self):
        prompts.UNATTENDED = True
        with mock.patch.object(prompts.output, "show"), self.assertRaisesRegex(Abort, "is not known to join"):
            self.check("esphome", ("wpa3-only", None), kind="sonoff-s61")

    def test_one_known_not_to_join_is_refused_without_asking(self):
        prompts.UNATTENDED = False
        with mock.patch.object(wifi_security.prompts, "ask_yes_no") as asked, self.assertRaises(Abort):
            self.check("tasmota", ("wpa3-only", None))
        asked.assert_not_called()


class ChoiceForgottenTests(unittest.TestCase):
    """A refusal writes nothing of the firmware: the next run asks which."""

    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.state = RunState.open(Path(self.directory.name))
        for key, value in (("device_kind", "sonoff-s60"), ("firmware", "tasmota"), ("source", "sonoff")):
            self.state.set_input(key, value)
        for step in ("A0", "A1", "A3", "A5", "A2", "C2", "C3"):
            self.state.mark(step, DONE)
        self.ctx = SimpleNamespace(state=self.state, running_step="D5", firmware_given=None, firmware_choice=None)
        # The route tables step_choose's apply_target leaves behind are the
        # test's to put back.
        self.addCleanup(routes.apply_target, "tasmota", "sonoff")

    def refuse(self):
        helper = mock.Mock(securities=mock.Mock(return_value=("wpa3-only", None)))
        with self.assertRaises(Abort):
            wifi_security.require_joinable(self.ctx, helper)

    def test_a_refusal_forgets_the_firmware_and_the_next_run_can_choose_esphome(self):
        self.refuse()
        self.assertIsNone(self.state.input("firmware"))
        self.assertEqual(self.state.status("A3"), PENDING)
        self.assertEqual(self.state.status("C3"), DONE, "what was done for every firmware stays done")
        # The next run, its record read again: nothing kept to hold it to Tasmota.
        state = RunState.open(Path(self.directory.name))
        ctx = SimpleNamespace(state=state, firmware_given="esphome", firmware_choice=None)
        self.assertEqual(routes.settle_route(ctx), (None, "sonoff"))
        self.assertEqual([step for step, _, _ in routes.steps_of(state)], ["A0", "A1", "A3"])
        with mock.patch.object(routes.output, "say"):
            self.assertEqual(routes.step_choose(ctx), {"firmware": "esphome", "asked": False})
        self.assertEqual(state.input("firmware"), "esphome")
        self.assertIn("I1", [step for step, _, _ in routes.steps_of(state)])

    def test_a_firmware_begun_is_kept(self):
        # S1 begun once, a write of it maybe made: never chosen again part way.
        self.state.mark("S1", FAILED, error="cut off")
        self.refuse()
        self.assertEqual(self.state.input("firmware"), "tasmota")
        self.assertEqual(self.state.status("A3"), DONE)

    def test_a_refusal_in_a_step_of_the_firmwares_own_keeps_it(self):
        self.ctx.running_step = "S1"
        self.refuse()
        self.assertEqual(self.state.input("firmware"), "tasmota")

    def test_a_move_keeps_it(self):
        # Chosen at its start, from what the device ran: --new chooses again.
        self.state.set_input("source", "esphome")
        self.refuse()
        self.assertEqual(self.state.input("firmware"), "tasmota")


if __name__ == "__main__":
    unittest.main()

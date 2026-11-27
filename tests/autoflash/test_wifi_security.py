"""wifi_security: which firmware joins a network offering WPA3 alone, and the
run stopped before writing one that does not."""

from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import helper_protocol, kinds, wifi_security
from tools.autoflash.errors import Abort
from tools.autoflash.routes import beken, espressif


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

    def test_not_known_is_no(self):
        self.assertTrue(wifi_security.joins_wpa3_only("esphome", "esp32c3"))
        self.assertFalse(wifi_security.joins_wpa3_only("tasmota", "esp32c3"))
        self.assertIsNone(wifi_security.JOINS_WPA3_ONLY[("openbeken", "bk7238")])
        self.assertFalse(wifi_security.joins_wpa3_only("openbeken", "bk7238"))
        self.assertFalse(wifi_security.joins_wpa3_only("esphome", "a chip never seen"))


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
            "been written, and the device stays on its installer: set your router to accept WPA2 too (often "
            "called WPA2/WPA3 or transition mode), or choose ESPHome, which joins it, then run this again")
        said = wifi_security.refusal("openbeken", "bk7238", helper_protocol.WPA3_ONLY, "Sonoff S61")
        self.assertIn("which OpenBeken on the Sonoff S61 is not known to join", said)
        self.assertNotIn("or choose", said)   # none on the BK7238 is known to


class RequireJoinableTests(unittest.TestCase):
    def check(self, firmware: str, securities, kind: str = "sonoff-s60") -> None:
        state = SimpleNamespace()
        ctx = SimpleNamespace(state=state)
        helper = mock.Mock(securities=mock.Mock(side_effect=securities if isinstance(securities, Exception)
                                                else lambda: securities))
        with mock.patch.object(wifi_security.kinds, "of_run", return_value=kinds.by_key(kind)), \
                mock.patch.object(wifi_security.runs, "run_firmware", return_value=firmware):
            wifi_security.require_joinable(ctx, helper)

    def test_the_network_joined_or_the_last_given_stops_a_firmware_that_cannot_join_it(self):
        for securities in (("wpa3-only", None), (None, "wpa3-only"), ("wpa2", "wpa3-only")):
            with self.subTest(securities=securities), self.assertRaisesRegex(Abort, "offers WPA3 alone"):
                self.check("tasmota", securities)

    def test_anything_else_goes_on(self):
        self.check("esphome", ("wpa3-only", "wpa3-only"))
        self.check("tasmota", ("wpa2/wpa3", None))
        self.check("tasmota", (None, None))   # a helper that says nothing of it
        self.check("sonoff", ("wpa3-only", None))
        self.check("tasmota", helper_protocol.NoAnswer("gone"))


if __name__ == "__main__":
    unittest.main()

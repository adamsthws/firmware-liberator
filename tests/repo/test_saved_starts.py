"""The saved starting devices' names, one way for both fault suites."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import kinds
from tools.beken.emulator import fault_suite as beken_suite
from tools.espressif.emulator import attended_suite
from tools.espressif.emulator import fault_suite as espressif_suite
from tools.repo import saved_starts

MAC = "12:34:56:ab:cd:ef"


class NameTests(unittest.TestCase):
    def test_a_start_is_named_for_its_device(self):
        self.assertEqual(saved_starts.name("suite-tasmota", kinds.SONOFF_DUALR3, MAC),
                         "suite-tasmota@sonoff-dualr3-cdef")
        self.assertEqual(saved_starts.name("openbeken", kinds.SONOFF_S61), "openbeken@sonoff-s61")
        self.assertEqual(saved_starts.device(kinds.SONOFF_S60, "12-34-56-AB-CD-EF"), "sonoff-s60-cdef")

    def test_two_devices_never_share_one(self):
        names = {saved_starts.name("suite-tasmota", kind, mac)
                 for kind, mac in ((kinds.SONOFF_POW_ELITE, "12:34:56:e3:2d:01"), (kinds.SONOFF_DUALR3, "12:34:56:e3:2d:07"),
                                   (kinds.SONOFF_S60, "12:34:56:e3:2d:f0"), (kinds.SONOFF_S60, "12:34:56:e3:2d:f1"))}
        self.assertEqual(len(names), 4)

    def test_both_suites_and_the_attended_one_name_them_through_it(self):
        # One helper, not one each: the families' names cannot drift apart.
        with mock.patch.object(espressif_suite, "DEVICE", kinds.SONOFF_DUALR3), \
                mock.patch.object(espressif_suite, "MAC", MAC), mock.patch.object(espressif_suite, "STUB_CLOUD", True):
            self.assertEqual(espressif_suite.saved("suite-esphome"),
                             saved_starts.name("stub-suite-esphome", kinds.SONOFF_DUALR3, MAC))
        with mock.patch.object(beken_suite, "STATS_DEVICE", kinds.SONOFF_BASIC_1GS):
            self.assertEqual(beken_suite.saved("esphome"),
                             beken_suite.SAVED / saved_starts.name("esphome", kinds.SONOFF_BASIC_1GS))
        with mock.patch.object(attended_suite, "device_of", return_value=kinds.SONOFF_S60):
            self.assertEqual(attended_suite.saved_start("espressif", "stub-suite-tasmota", MAC),
                             "stub-suite-tasmota@sonoff-s60-cdef")
        self.assertEqual(attended_suite.saved_start("beken", "openbeken", None), "openbeken@sonoff-s61")


class NamedBeforeTests(unittest.TestCase):
    def named_before(self, folders, mac=MAC):
        with tempfile.TemporaryDirectory() as saved:
            for folder in folders:
                Path(saved, folder).mkdir()
            return saved_starts.named_before(Path(saved), ["suite-tasmota", "suite-tasmota-nobackup"],
                                             kinds.SONOFF_S60, mac)

    def test_a_start_under_the_name_before_is_found(self):
        self.assertEqual(self.named_before(["suite-tasmota"]), ["suite-tasmota"])
        self.assertEqual(self.named_before(["suite-tasmota-cdef"]), ["suite-tasmota-cdef"])
        self.assertEqual(self.named_before(["suite-tasmota"], mac=None), ["suite-tasmota"])

    def test_once_made_again_or_another_devices_it_is_let_be(self):
        self.assertEqual(self.named_before(["suite-tasmota", "suite-tasmota@sonoff-s60-cdef"]), [])
        self.assertEqual(self.named_before(["suite-tasmota-1122"]), [])
        # Another start's name is not taken for it.
        self.assertEqual(self.named_before(["suite-tasmota-nobackup@sonoff-s60-cdef"]), [])

    def test_a_beken_batch_refuses_one(self):
        with tempfile.TemporaryDirectory() as saved, mock.patch.object(beken_suite, "SAVED", Path(saved)), \
                mock.patch.object(beken_suite, "scenarios", side_effect=AssertionError("a scenario was listed")):
            Path(saved, "openbeken").mkdir()
            with self.assertRaisesRegex(SystemExit, r"as before.*: openbeken\. .*Run prep again"):
                beken_suite.batch()


class OfKindTests(unittest.TestCase):
    def test_every_device_of_the_kind_and_no_other(self):
        with tempfile.TemporaryDirectory() as saved:
            for folder in ("stub-suite-esphome@sonoff-s60-2df0", "stub-suite-esphome@sonoff-s60-2df1",
                           "stub-suite-esphome@sonoff-s61", "stub-suite-esphome-earlier@sonoff-s60-2df0",
                           "stub-suite-esphome"):
                Path(saved, folder).mkdir()
            found = saved_starts.of_kind(Path(saved), "stub-suite-esphome", kinds.SONOFF_S60)
        self.assertEqual([path.name for path in found],
                         ["stub-suite-esphome@sonoff-s60-2df0", "stub-suite-esphome@sonoff-s60-2df1"])


class ResultsTests(unittest.TestCase):
    def test_the_first_device_keeps_the_folder_and_any_other_has_its_own(self):
        out = Path("/x/suite-stub")
        self.assertEqual(saved_starts.results(out, kinds.SONOFF_S60, kinds.SONOFF_S60), out)
        self.assertEqual(saved_starts.results(out, kinds.SONOFF_S60, kinds.SONOFF_S60, "ota0"),
                         Path("/x/suite-stub-ota0"))
        self.assertEqual(saved_starts.results(out, kinds.SONOFF_DUALR3, kinds.SONOFF_S60),
                         Path("/x/suite-stub-sonoff-dualr3"))
        self.assertEqual(saved_starts.results(Path("/x/suite"), kinds.SONOFF_BASIC_1GS, kinds.SONOFF_S61),
                         Path("/x/suite-sonoff-basic-1gs"))


if __name__ == "__main__":
    unittest.main()

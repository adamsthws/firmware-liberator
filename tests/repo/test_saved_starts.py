"""The saved starting devices' names, one way for both fault suites."""

import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import kinds, records
from tools.beken.emulator import fault_suite as beken_suite
from tools.beken.emulator import attended_engine as beken_engine
from tools.espressif.emulator import attended_engine as espressif_engine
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
        with mock.patch.object(beken_suite, "STATS_DEVICE", kinds.SONOFF_BASIC_1GS), \
                mock.patch.object(beken_suite, "device_mac", return_value=MAC):
            self.assertEqual(beken_suite.saved("esphome"),
                             beken_suite.SAVED / saved_starts.name("esphome", kinds.SONOFF_BASIC_1GS, MAC))
            self.assertEqual(beken_engine.saved_start("openbeken", None), "openbeken@sonoff-basic-1gs-cdef")
        with mock.patch.object(espressif_engine, "device", return_value=kinds.SONOFF_S60):
            self.assertEqual(espressif_engine.saved_start("stub-suite-tasmota", MAC),
                             "stub-suite-tasmota@sonoff-s60-cdef")

    def test_a_beken_device_is_told_apart_by_its_flashs_mac_as_an_espressif_one_by_its_own(self):
        """Two flashes of one kind (AUTOFLASH_BEKEN_EMU_FLASH) never share a start."""
        names = set()
        for mac in ("12:34:56:e3:2d:01", "12:34:56:e3:2d:02"):
            with mock.patch.object(beken_suite, "device_mac", return_value=mac):
                names.add(beken_suite.saved("openbeken").name)
        self.assertEqual(len(names), 2)


class BekenMacTests(unittest.TestCase):
    def test_a_beken_devices_mac_is_its_flashs_and_without_one_it_is_refused(self):
        mac = bytes.fromhex("123456abcdef")
        region = b"TLV\x00" + struct.pack("<I", 14) + b"\x02\x11\x11\x11" + struct.pack("<I", 6) + mac
        device_mac = beken_suite.device_mac.__wrapped__   # not read once for every test
        with tempfile.TemporaryDirectory() as tmp:
            flash = Path(tmp, "flash.bin")
            with open(flash, "wb") as out:
                out.seek(records.BEKEN_REGION[0])
                out.write(region)
            with mock.patch.dict(os.environ, {"AUTOFLASH_BEKEN_EMU_FLASH": str(flash)}):
                self.assertEqual(device_mac(), MAC)
            flash.write_bytes(b"\xff" * 0x400000)
            with mock.patch.dict(os.environ, {"AUTOFLASH_BEKEN_EMU_FLASH": str(flash)}), \
                    self.assertRaisesRegex(SystemExit, "No MAC"):
                device_mac()
            with mock.patch.dict(os.environ, {"AUTOFLASH_BEKEN_EMU_FLASH": str(Path(tmp, "none.bin"))}), \
                    self.assertRaisesRegex(SystemExit, "dump fetches"):
                device_mac()


class DeviceKindTests(unittest.TestCase):
    """saved_starts.device_kind: the one way every suite tells the kind of the
    device it runs, refusing one it cannot tell rather than taking it for an
    S60 or an S61."""

    def kind(self, record=None, **given):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(records, "DEVICES", Path(tmp)):
            if record is not None:
                records.device_dir(MAC).mkdir(parents=True)
                (records.device_dir(MAC) / records.DEVICE_FILE).write_text(record, encoding="utf-8")
            return saved_starts.device_kind(**({"mac": MAC} | given))

    def test_an_espressif_device_by_its_records_product_model(self):
        self.assertIs(self.kind('{"product_model": "THR320D"}'), kinds.SONOFF_TH_ELITE)
        self.assertIs(self.kind('{"product_model": "S60TPF"}'), kinds.SONOFF_S60)

    def test_a_device_with_no_record_or_no_model_known_is_refused(self):
        for record in (None, "{}", '{"product_model": "MADE-UP-1"}'):
            with self.subTest(record), self.assertRaisesRegex(SystemExit, f"(?s){MAC}.*no model"):
                self.kind(record)
        with self.assertRaisesRegex(SystemExit, "no device"):
            saved_starts.device_kind()

    def test_a_beken_device_by_its_kinds_key(self):
        self.assertIs(saved_starts.device_kind(key="sonoff-basic-1gs"), kinds.SONOFF_BASIC_1GS)
        with self.assertRaisesRegex(SystemExit, "AUTOFLASH_BEKEN_EMU_FLASH_DEVICE.*sonoff-made-up"):
            saved_starts.device_kind(key="sonoff-made-up")
        # An ESP8266 device's, by the setting that gave it.
        with self.assertRaisesRegex(SystemExit, "AUTOFLASH_ESP8266_EMU_FLASH_DEVICE.*sonoff-made-up"):
            saved_starts.device_kind(key="sonoff-made-up", setting="AUTOFLASH_ESP8266_EMU_FLASH_DEVICE")

    def test_every_suite_asks_it(self):
        with mock.patch.object(saved_starts, "device_kind", return_value=kinds.SONOFF_DUALR3) as asked:
            self.assertIs(espressif_suite.device_kind(MAC), kinds.SONOFF_DUALR3)
            self.assertIs(espressif_engine.device(MAC), kinds.SONOFF_DUALR3)
        asked.assert_called_with(MAC)
        with mock.patch.dict("os.environ", {"AUTOFLASH_BEKEN_EMU_FLASH_DEVICE": "sonoff-made-up"}), \
                self.assertRaisesRegex(SystemExit, "sonoff-made-up"):
            beken_suite.suite_device()
        self.assertIs(beken_engine.device(None), beken_suite.STATS_DEVICE)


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
            with self.assertRaisesRegex(SystemExit, r"as before.*: openbeken\. .*Run prep again"), \
                    mock.patch.object(beken_suite, "device_mac", return_value=MAC):
                beken_suite.batch()

    def test_a_start_named_for_its_kind_alone_is_one_before_too(self):
        """The Beken suite's names before they carried the MAC: any flash of the kind's."""
        self.assertEqual(self.named_before(["suite-tasmota@sonoff-s60"]), ["suite-tasmota@sonoff-s60"])
        self.assertEqual(self.named_before(["suite-tasmota@sonoff-s60"], mac=None), [])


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

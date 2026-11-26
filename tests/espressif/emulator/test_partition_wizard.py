"""A device on Tasmota as its Partition Wizard leaves it
(tools/espressif/emulator/partition_wizard.py)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.autoflash.test_plans import tasmota_table
from tools.autoflash import plans
from tools.autoflash.routes.espressif import identity
from tools.espressif import layouts, sonoff_identity, tasmota_release
from tools.espressif.emulator import partition_wizard

# As far into app0 as official Tasmota's app reaches (firmware.json).
APP_END = layouts.TASMOTA_APP0 + 0x221FA0


class ResizedTests(unittest.TestCase):
    def test_the_identitys_partition_goes_and_the_filesystem_covers_its_sector(self):
        table = partition_wizard.resized(tasmota_table(), 0xC0000, APP_END)
        rows = layouts.entries(table)
        self.assertEqual(rows[:3], tasmota_release.OFFICIAL_PARTITIONS[:3])   # settings, selection, safeboot
        self.assertEqual(rows[3:], (("app0", 0, 0x10, 0xE0000, 0x260000, 0), ("spiffs", 1, 0x82, 0x340000, 0xC0000, 0)))
        self.assertEqual(table, tasmota_release.partition_sector(rows))   # its MD5 record, as partition_core.be's
        self.assertTrue(layouts.tasmota_layout(table))
        self.assertNotIn(plans.sha256(table), layouts.TASMOTA_TABLES)

    def test_to_max_alone_it_is_tasmotas_own(self):
        rows = layouts.entries(tasmota_table())
        self.assertEqual(plans.sha256(partition_wizard.resized(tasmota_table(), rows[4][4] + 0x1000, APP_END)),
                         layouts.TASMOTA_OFFICIAL_TABLE_SHA256)

    def test_it_refuses_what_the_wizard_refuses(self):
        for size in (0x8000, 0x400000 - 0x310000 + 0x10000):   # too small; reaching into Tasmota's app
            with self.subTest(size=hex(size)), self.assertRaises(ValueError):
                partition_wizard.resized(tasmota_table(), size, APP_END)
        partition_wizard.resized(tasmota_table(), 0x400000 - 0x310000, APP_END)


class ApplyTests(unittest.TestCase):
    def test_a_saved_device_on_tasmota_is_given_it(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "flash.bin"
            flash = bytearray(b"\xff" * 0x400000)
            flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR] = tasmota_table()
            flash[sonoff_identity.SECTOR_AT:] = sonoff_identity.to_sector(
                sonoff_identity.from_account({"deviceid": "10000e32ab", "devicekey": "made-up-key",
                                              "extra": {"model": "SN-ESP32C3-S60-01", "uiid": 190}},
                                             ("eu-disp.coolkit.cc", 443), encrypted=False))
            path.write_bytes(flash)
            with mock.patch.object(plans, "app_length", return_value=APP_END - layouts.TASMOTA_APP0):
                said = partition_wizard.apply(path, 0xC0000)
            done = path.read_bytes()
        self.assertIn("0x340000", said)
        self.assertEqual(done[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR],
                         partition_wizard.resized(tasmota_table(), 0xC0000, APP_END))
        self.assertEqual((done[0x340000], done[0x341000]), (0, 0))   # unformatted: Tasmota formats it
        self.assertEqual(done[sonoff_identity.SECTOR_AT:], partition_wizard.littlefs_block())
        self.assertIsNone(identity.in_sector(lambda at, length: done[at:at + length]))
        self.assertEqual(len(done), 0x400000)

    def test_a_device_not_on_tasmota_is_left_alone(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "flash.bin"
            flash = bytearray(b"\xff" * 0x400000)
            flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR] = layouts.SONOFF_DUAL_OTA.table
            path.write_bytes(flash)
            with self.assertRaises(ValueError):
                partition_wizard.apply(path, 0xC0000)
            self.assertEqual(path.read_bytes(), flash)


if __name__ == "__main__":
    unittest.main()

"""The device helper_check.py starts the helper on, and what it holds the
helper to: the checks themselves run against the helper in the emulator."""

from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import plans
from tools.espressif import chips, flashmap
from tools.espressif.emulator import helper_check

LAYOUT = helper_check.LAYOUT


class FlashTests(unittest.TestCase):
    """A device as Sonoff left it, but for the helper in ota_1, selected."""

    def test_each_chip_starts_the_helper_on_sonoffs_table(self):
        for chip in chips.ALL:
            with self.subTest(chip=chip.key):
                flash = helper_check.flash_for(chip)
                self.assertEqual(len(flash), 0x400000)
                bootloader = chip.file("bootloader").read_bytes()
                self.assertEqual(flash[chip.bootloader_at:chip.bootloader_at + len(bootloader)], bootloader)
                table = flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR]
                self.assertTrue(table.startswith(flashmap.ENTRY_MAGIC))
                selection = plans.otadata_selecting(1)
                self.assertEqual(flash[LAYOUT.otadata:LAYOUT.otadata + len(selection)], selection)
                app = chip.bridge_app()
                self.assertEqual(flash[LAYOUT.ota[1]:LAYOUT.ota[1] + len(app)], app)
                self.assertEqual(set(flash[LAYOUT.ota[0]:LAYOUT.ota[1]]), {0xFF})   # no fallback yet

    def test_its_saved_wifi_is_the_emulators_own_network(self):
        flash = helper_check.flash_for(chips.ESP32C3)
        nvs = flash[LAYOUT.nvs:LAYOUT.otadata]
        self.assertIn(b"nvs.net80211", nvs)
        self.assertIn(helper_check.QEMU_NETWORK.ljust(32, b"\0"), nvs)

    def test_its_network_reaches_this_computer_only_by_the_port_forwarded(self):
        with mock.patch.object(helper_check.subprocess, "run") as ran, \
                mock.patch.object(helper_check, "Device") as device:
            device.return_value.ask.return_value = (200, b"")
            with helper_check.emulator(chips.ESP32C3, Path("/nowhere")):
                pass
        started = ran.call_args_list[0].args[0]
        self.assertTrue(any(part.startswith("user,restrict=on,hostfwd=tcp:127.0.0.1:") for part in started))


if __name__ == "__main__":
    unittest.main()

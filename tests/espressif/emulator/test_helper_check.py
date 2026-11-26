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


class TimingTests(unittest.TestCase):

    def test_details_taken_back_are_looked_for_once_the_helper_keeps_them_no_longer(self):
        from tools.autoflash.routes.espressif import installer
        self.assertGreater(helper_check.UNHEARD, installer.GIVEN_WAIT)

    def test_the_wifi_checks_emulator_outlasts_their_waits(self):
        # Seen: the waits alone came to about 825 s, past a fixed 600.
        waits = 2 * helper_check.BACK_WITHIN + helper_check.UNHEARD + 15
        self.assertGreater(helper_check.WIFI_WITHIN, waits + 4 * helper_check.ASK_WITHIN)
        with mock.patch.object(helper_check.subprocess, "run") as ran, \
                mock.patch.object(helper_check, "Device") as device:
            device.return_value.ask.return_value = (200, b"")
            with helper_check.emulator(chips.ESP32C3, Path("/nowhere"), helper_check.WIFI_WITHIN):
                pass
        started = ran.call_args_list[0].args[0]
        lasts = started[started.index(helper_check.IMAGE) + 1]
        self.assertEqual(int(lasts), int(helper_check.STARTS_WITHIN + helper_check.WIFI_WITHIN))


class LogTests(unittest.TestCase):

    def test_a_password_is_looked_for_as_sent_too(self):
        secret = "a made-up password"
        self.assertFalse(helper_check.logged(b"I (1) nothing of it\n", secret))
        for form in (b"a made-up password", b"a+made-up+password", b"a%20made-up%20password"):
            self.assertTrue(helper_check.logged(b"I (1) got " + form + b"\n", secret), form)

    def test_its_own_network_counts_only_once_the_details_did_not_join(self):
        start = b"I (1) AP ready: autoflash-recovery-cdef\n"
        self.assertFalse(helper_check.raised_after(start, helper_check.NOT_JOINED))
        self.assertFalse(helper_check.raised_after(start + helper_check.NOT_JOINED, helper_check.NOT_JOINED))
        self.assertTrue(helper_check.raised_after(start + helper_check.NOT_JOINED + b" (reason 201)\n" + start,
                                                  helper_check.NOT_JOINED))
        # From the first time they did not join; at the log's very start too.
        self.assertTrue(helper_check.raised_after(helper_check.NOT_JOINED + b"\n" + start + helper_check.NOT_JOINED,
                                                  helper_check.NOT_JOINED))

    def test_the_not_joined_line_is_the_helpers(self):
        main = (helper_check.ROOT / "firmware/helper/core/helper_core.c").read_text(encoding="utf-8")
        self.assertIn(f'"{helper_check.NOT_JOINED.decode()} (reason %u)', main)


if __name__ == "__main__":
    unittest.main()

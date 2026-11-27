"""esp8266_tasmota.py: a Tasmota update waits until Tasmota's quick-power-
cycle erase, in the area the update is staged in, has passed."""

import unittest

from tools.espressif import esp8266_tasmota as tasmota


class UpdateWaitTests(unittest.TestCase):
    def test_an_update_waits_by_the_uptime_tasmota_reports(self):
        # The emulator's run: Tasmota lite updating itself as Wi-Fi joined,
        # about 4 s after boot, was damaged by the erase at 8 s. UptimeSec
        # can read 9 while Tasmota's own count is still at 7.
        for uptimesec in (0, 4, 8, 9):
            with self.subTest(uptimesec=uptimesec):
                self.assertGreater(tasmota.update_wait(uptimesec), 0)
        self.assertEqual(tasmota.update_wait(4), tasmota.UPDATE_EARLIEST_UPTIMESEC - 4)

    def test_no_wait_once_the_erase_is_well_past(self):
        for uptimesec in (tasmota.UPDATE_EARLIEST_UPTIMESEC, 3600):
            self.assertEqual(tasmota.update_wait(uptimesec), 0)


if __name__ == "__main__":
    unittest.main()

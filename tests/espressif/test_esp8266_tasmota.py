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


class UpgradeSpanTests(unittest.TestCase):
    """Where an update Tasmota fetches from a URL is staged: up to its
    settings, whatever runs."""

    def test_an_update_is_staged_in_whole_sectors_up_to_the_settings(self):
        # The pinned files, as seen in the emulator's flash journals
        # (docs/espressif-research.md): L2's installer, W2's tasmota.bin.gz.
        self.assertEqual(tasmota.upgrade_span(307_200), (0xB0000, 0xFB000))
        self.assertEqual(tasmota.upgrade_span(469_152), (0x88000, 0xFB000))
        self.assertEqual(tasmota.upgrade_span(1), (tasmota.UPGRADE_END - tasmota.UPGRADE_ROUND, tasmota.UPGRADE_END))

    def test_the_room_is_from_the_apps_end_rounded_up(self):
        # Official 16.0.0 builds: tasmota.bin ends at 0xA3000 rounded,
        # tasmota-minimal.bin at 0x5C000. What Tasmota says as Free, 352 KB
        # and 280 KB on tasmota-sensors (739,088 bytes), is the same.
        self.assertEqual(tasmota.upgrade_room(667_056), 352 * 1024)
        self.assertEqual(tasmota.upgrade_room(739_088), 280 * 1024)
        self.assertEqual(tasmota.upgrade_room(0xA3001), tasmota.upgrade_room(0xA3000) - tasmota.UPGRADE_ROUND)

    def test_an_update_as_long_as_the_room_is_staged_just_past_the_app(self):
        for app_size in (373_376, 667_056, 0xA3000, 0xA3001):
            with self.subTest(app_size=app_size):
                room = tasmota.upgrade_room(app_size)
                self.assertGreaterEqual(tasmota.upgrade_span(room)[0], app_size)
                self.assertLess(tasmota.upgrade_span(room + 1)[0], app_size)


if __name__ == "__main__":
    unittest.main()

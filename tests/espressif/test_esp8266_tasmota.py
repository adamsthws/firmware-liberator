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


class UploadRoomTests(unittest.TestCase):
    def test_an_upload_has_from_a_sector_past_the_apps_end_to_fs_start(self):
        # Official 16.0.0 builds (docs/espressif-research.md): tasmota.bin
        # ends at 0xA3000 rounded, tasmota-minimal.bin at 0x5C000.
        self.assertEqual(tasmota.upload_room(667_056), 356_352)
        self.assertEqual(tasmota.upload_room(373_376), 647_168)
        self.assertEqual(tasmota.upload_room(0xA3000), 356_352)
        self.assertEqual(tasmota.upload_room(0xA3001), 356_352 - 0x1000)


class UploadSpanTests(unittest.TestCase):
    def test_an_upload_is_staged_from_a_sector_past_the_apps_end_in_whole_sectors(self):
        # The pinned 16.0.0 tasmota.bin, ending at 0xA3000 rounded, and the
        # pinned installer's 307,200-byte upload (docs/espressif-research.md).
        self.assertEqual(tasmota.upload_span(667_056, 307_200), (0xA4000, 0xEF000))
        self.assertEqual(tasmota.upload_span(0xA3000, 1), (0xA4000, 0xA4000 + tasmota.UPLOAD_ROUND))
        self.assertEqual(tasmota.upload_span(0xA3001, 0), (0xA5000, 0xA5000))

    def test_the_room_is_what_reaches_upload_end_from_the_spans_start(self):
        for app_size in (373_376, 667_056, 0xA3000, 0xA3001):
            with self.subTest(app_size=app_size):
                room = tasmota.upload_room(app_size)
                self.assertEqual(tasmota.upload_span(app_size, room), (tasmota.UPLOAD_END - room, tasmota.UPLOAD_END))
                self.assertGreater(tasmota.upload_span(app_size, room + 1)[1], tasmota.UPLOAD_END)


if __name__ == "__main__":
    unittest.main()

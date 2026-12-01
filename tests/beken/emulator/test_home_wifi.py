"""home_wifi.py: the Beken emulator's home Wi-Fi, one pair of values for all
that use it."""

import importlib
import os
import sys
import unittest
from pathlib import Path
from unittest import mock

from tools.beken.emulator import home_wifi


class HomeWifiTests(unittest.TestCase):
    def test_the_checks_and_the_device_take_the_same_home_wifi(self):
        from tools.beken.emulator import helper_check
        self.assertEqual((helper_check.HOME_SSID, helper_check.HOME_PASSWORD), (home_wifi.SSID, home_wifi.PASSWORD))

    def test_the_devices_cloud_takes_the_same_home_wifi(self):
        # stock_cloud, which the device's hooks and its stub read,
        # keeps no copy of the name and password of its own.
        environ = {key: value for key, value in os.environ.items() if key not in ("SSID", "PASS")}
        with mock.patch.dict(os.environ, environ, clear=True):
            sys.modules.pop("tools.beken.emulator.stock_cloud", None)
            stock_cloud = importlib.import_module("tools.beken.emulator.stock_cloud")
        self.addCleanup(sys.modules.pop, "tools.beken.emulator.stock_cloud", None)
        self.assertEqual((stock_cloud.SSID, stock_cloud.PW), (home_wifi.SSID.encode(), home_wifi.PASSWORD.encode()))
        source = Path(stock_cloud.__file__).read_text(encoding="utf-8")
        self.assertNotIn(home_wifi.SSID, source)
        self.assertNotIn(home_wifi.PASSWORD, source)


if __name__ == "__main__":
    unittest.main()

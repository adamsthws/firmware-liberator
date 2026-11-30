"""home_wifi.py: the Beken emulator's home Wi-Fi, one pair of values for all
that use it."""

import importlib
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.beken.emulator import home_wifi


class HomeWifiTests(unittest.TestCase):
    def test_the_checks_and_the_device_take_the_same_home_wifi(self):
        from tools.beken.emulator import helper_check
        self.assertEqual((helper_check.HOME_SSID, helper_check.HOME_PASSWORD), (home_wifi.SSID, home_wifi.PASSWORD))
        # cloud_online, its emulator's own imports made up: only its defaults are read.
        regs = SimpleNamespace(**{f"UC_ARM_REG_{name}": index for index, name in enumerate(
            "R0 R1 R2 R3 R4 R5 R6 R7 R8 R9 R10 R11 R12 SP LR PC CPSR".split())})
        fakes = {"src": SimpleNamespace(), "src.main": SimpleNamespace(build_emulator=None),
                 "unicorn": SimpleNamespace(UC_HOOK_CODE=4), "unicorn.arm_const": regs}
        environ = {key: value for key, value in os.environ.items() if key not in ("SSID", "PASS")}
        with mock.patch.dict(sys.modules, fakes), mock.patch.dict(os.environ, environ, clear=True):
            # cloud_online takes them from stock_cloud: both read afresh.
            sys.modules.pop("cloud_online", None)
            sys.modules.pop("stock_cloud", None)
            import cloud_online
        self.addCleanup(sys.modules.pop, "cloud_online", None)
        self.addCleanup(sys.modules.pop, "stock_cloud", None)
        self.assertEqual((cloud_online.SSID, cloud_online.PW), (home_wifi.SSID.encode(), home_wifi.PASSWORD.encode()))

    def test_the_bekensim_engines_cloud_takes_the_same_home_wifi(self):
        # stock_cloud, which both engines' hooks and the device's stub read,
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

    def test_the_checks_do_not_need_the_emulators_own_imports(self):
        # helper_check reads its home Wi-Fi without Unicorn, which a computer
        # running only the checks has not got.
        source = Path(home_wifi.__file__).with_name("helper_check.py").read_text(encoding="utf-8")
        self.assertNotIn("cloud_online", source)


if __name__ == "__main__":
    unittest.main()

"""device_state.py, the emulated Beken device's state folder and what a boot
follows there: its board's kind, its power and router switches, and why a
boot ends."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3] / "tools" / "beken" / "emulator"))


class DeviceStateTests(unittest.TestCase):

    def module(self):
        with mock.patch.dict("os.environ", {"SSID": "net", "PASS": "password"}):
            for name in ("device_state", "stock_cloud"):
                sys.modules.pop(name, None)
            import device_state
        self.addCleanup(sys.modules.pop, "device_state", None)
        self.addCleanup(sys.modules.pop, "stock_cloud", None)
        return device_state

    def device(self, tmp):
        module = self.module()

        class Device(module.Device):
            """A boot's hooks, each a stand-in the test sets."""
            reset, alive = False, True

            def switch_router(self, on, password, renewed):
                pass

            def station_join(self, joining, again):
                pass

            def heard(self):
                return None

            def reset_seen(self):
                return self.reset

            def still_running(self):
                return self.alive
        self.loaded = module
        return Device(Path(tmp), "tap0", "tap1")

    def test_the_board_is_the_s61s_or_the_one_of_the_device_whose_flash_it_runs(self):
        with mock.patch.dict("os.environ", {"AUTOFLASH_BEKEN_EMU_FLASH_DEVICE": ""}):
            self.assertEqual(self.module().KIND, "sonoff-s61")
        with mock.patch.dict("os.environ", {"AUTOFLASH_BEKEN_EMU_FLASH_DEVICE": "sonoff-basic-1gs"}):
            self.assertEqual(self.module().KIND, "sonoff-basic-1gs")

    def test_the_router_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            device = self.device(tmp)
            self.assertEqual(device.router(), (True, "password"))   # no switch yet: on, as provisioned
            for written, read in (("off\n", (False, "password")), ("on\n", (True, "password")),
                                  ("on new-pass-1\n", (True, "new-pass-1"))):
                (Path(tmp) / "router").write_text(written, encoding="utf-8")
                self.assertEqual(device.router(), read)

    def test_the_power_switch(self):
        with tempfile.TemporaryDirectory() as tmp:
            device = self.device(tmp)
            self.assertTrue(device.powered())                   # no switch yet: on
            (Path(tmp) / "power").write_text("off\n", encoding="utf-8")
            self.assertFalse(device.powered())
            (Path(tmp) / "power").write_text("on\n", encoding="utf-8")
            self.assertTrue(device.powered())

    def test_a_boot_ends_for_the_first_reason_in_its_order(self):
        # The container stopping, then the power, a restart, a halt - so a
        # restart in the boot a stop ends is a stop, as the fault verdicts read it.
        with tempfile.TemporaryDirectory() as tmp:
            device = self.device(tmp)
            device.air.mkdir()
            for stopping, power, reset, alive, why in ((True, "off", True, False, "stopped"),
                                                       (False, "off", True, False, "switched off"),
                                                       (False, "on", True, False, "restarted"),
                                                       (False, "on", False, False, "halted")):
                (Path(tmp) / "power").write_text(power, encoding="utf-8")
                device.stopping, device.reset, device.alive = stopping, reset, alive
                with mock.patch.object(self.loaded, "LOOK_EVERY", 0):
                    self.assertEqual(device.watch(), why)


if __name__ == "__main__":
    unittest.main()

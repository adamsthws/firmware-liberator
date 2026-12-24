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

    def test_another_emulators_home_wifi_is_the_one_it_begins_with(self):
        # The ESP8266 emulator's, given (tools/espressif/emulator/esp8266/device.py).
        module = self.module()
        with tempfile.TemporaryDirectory() as tmp:
            class Device(module.Device):
                switch_router = station_join = lambda *_: None
            device = Device(Path(tmp), "tap0", None, ("home-wifi", "made-up-password"))
            device.air.mkdir()
            self.assertEqual(device.router(), (True, "made-up-password"))
            (Path(tmp) / "router").write_text("on new-pass-1\n", encoding="utf-8")
            self.assertEqual(device.router(), (True, "new-pass-1"))
            device.follow_router()
            self.assertEqual((device.air / "home").read_text(encoding="utf-8"), "home-wifi\n")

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

    def test_the_networks_put_out_kept_from_the_emulators_start(self):
        # As long as its router's DHCP log, which starts afresh with the
        # emulator: a saved device's copy, or an earlier start's, never judged.
        with tempfile.TemporaryDirectory() as tmp:
            device = self.device(tmp)
            device.air.mkdir()
            (device.air / "networks_put_out").write_text("0 openbeken-abcdef\n", encoding="utf-8")
            device.stopping = True
            with mock.patch.object(device, "prepare"), mock.patch.object(device, "run_once", create=True) as run_once:
                device.run()
            run_once.assert_not_called()
            self.assertEqual(device.networks.read(), [])
            device.heard = lambda: "autoflash-recovery-CDEF"
            device.follow_air()
            self.assertEqual(device.networks.read(), ["autoflash-recovery-CDEF"])
            self.assertEqual((device.air / "network").read_text(encoding="utf-8"), "autoflash-recovery-CDEF\n")

    def test_a_network_up_as_the_device_is_switched_off_is_heard_by_the_last_look(self):
        # It comes on the air and the power goes off between two looks: the
        # look that ends the boot hears it first, while the boot still runs.
        with tempfile.TemporaryDirectory() as tmp:
            device = self.device(tmp)
            device.air.mkdir()
            (Path(tmp) / "power").write_text("on", encoding="utf-8")
            on_air = []
            device.heard = lambda: on_air[-1] if on_air else None

            def between_looks(seconds):
                on_air.append("autoflash-recovery-CDEF")
                (Path(tmp) / "power").write_text("off", encoding="utf-8")
            with mock.patch.object(self.loaded.time, "sleep", side_effect=between_looks):
                self.assertEqual(device.watch(), "switched off")
            self.assertEqual(device.networks.read(), ["autoflash-recovery-CDEF"])


if __name__ == "__main__":
    unittest.main()

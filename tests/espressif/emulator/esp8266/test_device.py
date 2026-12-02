"""device.py, the emulated ESP8266 device: the Beken emulator's supervisor
(device_bekensim.py) given the ESP8266's bekensim."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tools" / "espressif" / "emulator" / "esp8266"))

HOME = ("home-wifi", "made-up-password")
MAC = "12:34:56:e3:8e:04"


class Esp8266DeviceTests(unittest.TestCase):

    def module(self):
        for name in ("device", "device_bekensim", "device_state", "stock_hooks", "stock_cloud"):
            sys.modules.pop(name, None)
        import device
        for name in ("device", "device_bekensim", "device_state"):
            self.addCleanup(sys.modules.pop, name, None)
        return device

    def emulated(self, tmp, **options):
        return self.module().Device(Path(tmp), Path(tmp) / "flash.bin", HOME, MAC, 7000, own_tap="tap1", **options)

    def test_a_boot_is_the_esp8266s_bekensim_on_its_flash(self):
        with tempfile.TemporaryDirectory() as tmp:
            emulated = self.emulated(tmp)
            (Path(tmp) / "router").write_text("on another-password\n", encoding="utf-8")
            command = emulated.command(7000)
            self.assertEqual(command[1], str(Path(tmp) / "flash.bin"))
            for option, value in (("-chip", "ESP8266"), ("--wifi-ssid", "home-wifi"),
                                  ("--wifi-pass", "another-password"), ("--net-tap", "tap0"), ("--own-tap", "tap1"),
                                  ("--control", "7000"), ("--otp-mac", MAC),
                                  ("--flash-journal", str(Path(tmp) / "flash.journal"))):
                self.assertEqual(command[command.index(option) + 1], value, option)
            for flag in ("--with-boot", "--only-uart", "--flash-persist", "--wifi", "--hold-clock"):
                self.assertIn(flag, command)
            # An ESP8266 restarts in its run (bekensim refuses --end-at-reset for
            # it), and Sonoff's firmware needs no hooks, nor its board a meter.
            for flag in ("--end-at-reset", "--hooks", "--board", "--wifi-security"):
                self.assertNotIn(flag, command)
            emulated.write_hooks()
            emulated.write_board()
            self.assertFalse((Path(tmp) / "hooks.json").exists())
            self.assertFalse((Path(tmp) / "board.json").exists())

    def test_its_access_point_advertises_the_kind_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            command = self.emulated(tmp, wifi_security="wpa3").command(7000)
            self.assertEqual(command[command.index("--wifi-security") + 1], "wpa3")

    def test_every_boot_is_on_the_one_control_port(self):
        # Where esp8266-emu.sh control and its stub reach it, not a free one each boot.
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.emulated(tmp).boot_port(), 7000)

    def test_its_button_idles_high_and_is_let_go_high(self):
        # bekensim reads a pin let go, or never driven, as low on an ESP8266:
        # the board pulls it up, from power-on.
        module = self.module()
        with tempfile.TemporaryDirectory() as tmp:
            emulated = self.emulated(tmp)
            command = emulated.command(7000)
            self.assertEqual(command[command.index("--gpio-input") + 1], "0:1")
            asked = []
            control = mock.Mock(ask=asked.append)
            follower = module.device_bekensim.emulator_buttons.Follower(Path(tmp) / "buttons")
            emulated.follow_buttons(control, follower, 100.0)
            (Path(tmp) / "buttons").write_text("0\n", encoding="utf-8")
            emulated.follow_buttons(control, follower, 101.0)
            (Path(tmp) / "buttons").write_text("", encoding="utf-8")
            emulated.follow_buttons(control, follower, 102.0)
            self.assertEqual(asked, ["gpio 0 0", "gpio 0 1"])

    def test_its_flash_is_put_in_place_for_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            emulated = self.emulated(tmp)
            with self.assertRaises(SystemExit):
                emulated.prepare()
            (Path(tmp) / "flash.bin").write_bytes(b"flash")
            emulated.prepare()
            self.assertEqual((Path(tmp) / "flash.bin").read_bytes(), b"flash")

    def test_its_state_folder_is_followed_as_the_beken_devices_is(self):
        module = self.module()
        self.assertTrue(issubclass(module.Device, module.device_bekensim.Device))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(module.device_bekensim.Device, "run") as run:
            module.main(["--state", tmp, "--flash", str(Path(tmp) / "flash.bin"), "--ssid", HOME[0],
                         "--password", HOME[1], "--otp-mac", MAC, "--control-port", "7000", "--own-tap", "tap1"])
        run.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()

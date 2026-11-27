"""device_bekensim.py, the emulated Beken device on bekensim."""

import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

HERE = Path(__file__).resolve()
sys.path.insert(0, str(HERE.parents[3] / "tools" / "beken" / "emulator"))


class FakeControl:
    """bekensim's control port: each command asked, and its answers; or gone
    (`lost`), every command refused as a closed port's."""

    def __init__(self, station="ok joining=1 mac=02:53:36:30:00:09 network=", lost=False):
        self.asked, self.station, self.lost = [], station, lost
        self.closed = False

    def ask(self, command):
        self.asked.append(command)
        if self.lost:
            raise OSError("bekensim's control port closed")
        if command == "station":
            return self.station
        if command == "status":
            return "ok instructions=1 us=2500000 resets=0"
        return "ok"

    def close(self):
        self.closed = True


class FakeBoot:
    """A bekensim process: running until it ends with `returncode`."""

    def __init__(self, ends_after=None, returncode=0):
        self.polls, self.ends_after, self.code, self.returncode = 0, ends_after, returncode, None

    def poll(self):
        self.polls += 1
        if self.ends_after is not None and self.polls > self.ends_after:
            self.returncode = self.code
        return self.returncode

    def wait(self, timeout=None):
        self.returncode = self.code if self.returncode is None else self.returncode
        return self.returncode

    def kill(self):
        pass


class DeviceBekensimTests(unittest.TestCase):
    """The supervisor's own decisions (tools/beken/emulator/device_bekensim.py)."""

    def module(self):
        fakes = {"cloud_online": SimpleNamespace(SSID=b"net", PW=b"password"), "src": SimpleNamespace(),
                 "src.emulator": SimpleNamespace(SLOW_TICK_INSNS=10000, SLOW_TICK_MS=2),
                 "src.main": SimpleNamespace(build_emulator=None), "unicorn": SimpleNamespace(UC_HOOK_CODE=4),
                 "unicorn.arm_const": SimpleNamespace(UC_ARM_REG_LR=14, UC_ARM_REG_R0=0, UC_ARM_REG_R1=1,
                                                      UC_ARM_REG_R2=2, UC_ARM_REG_R3=3)}
        with mock.patch.dict(sys.modules, fakes):
            for name in ("device", "device_bekensim"):
                sys.modules.pop(name, None)
            import device_bekensim
        self.addCleanup(sys.modules.pop, "device_bekensim", None)
        self.addCleanup(sys.modules.pop, "device", None)
        return device_bekensim

    def emulated(self, tmp, own_tap="tap1"):
        module = self.module()
        emulated = module.Device(Path(tmp), "tap0", own_tap)
        emulated.air.mkdir()
        return module, emulated

    def test_a_boot_is_bekensim_on_the_flash_with_the_state_folders_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            (Path(tmp) / "router").write_text("on another-password\n", encoding="utf-8")
            with mock.patch.dict("os.environ", {"DEVICE_TRACE": "10000,0x29c3c"}):
                command = emulated.command(4321)
            self.assertEqual(command[:2], [module.BEKENSIM, str(Path(tmp) / "flash.bin")])
            for option, value in (("-chip", "BK7238"), ("--wifi-ssid", "net"), ("--wifi-pass", "another-password"),
                                  ("--net-tap", "tap0"), ("--own-tap", "tap1"), ("--control", "4321"),
                                  ("--net-log", str(Path(tmp) / "net.log"))):
                self.assertEqual(command[command.index(option) + 1], value, option)
            for flag in ("--with-boot", "--only-uart", "--flash-persist", "--end-at-reset", "--hold-clock"):
                self.assertIn(flag, command)
            self.assertEqual([command[i + 1] for i, word in enumerate(command) if word == "--trace-pc"],
                             ["0x10000", "0x29c3c"])

    def test_its_time_runs_free_where_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            with mock.patch.object(module.device, "WALL_CLOCK", False):
                self.assertNotIn("--hold-clock", emulated.command(1))

    def test_the_router_follows_its_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            emulated.control = FakeControl()
            router = Path(tmp) / "router"
            emulated.follow_router()
            self.assertEqual(emulated.control.asked, ["router on password"])
            self.assertEqual((emulated.air / "home").read_text(encoding="utf-8"), "net\n")
            emulated.follow_router()
            self.assertEqual(emulated.control.asked, ["router on password"], "unchanged: nothing asked")
            router.write_text("off\n", encoding="utf-8")
            emulated.follow_router()
            self.assertEqual(emulated.control.asked[-1], "router off")
            self.assertFalse((emulated.air / "home").exists())
            router.write_text("on a-new-password\n", encoding="utf-8")
            emulated.follow_router()
            self.assertEqual(emulated.control.asked[-1], "router on a-new-password")

    def test_a_router_switched_on_again_has_its_starting_password_as_on_the_python_engine(self):
        # bekensim's plain `router on` keeps the last password it was given, where
        # DIR/router's plain "on" is the router as it began (device.Device.router).
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            emulated.control = FakeControl()
            router = Path(tmp) / "router"
            for written in ("on another-password\n", "off\n", "on\n"):
                router.write_text(written, encoding="utf-8")
                emulated.follow_router()
            self.assertEqual(emulated.control.asked,
                             ["router on another-password", "router off", "router on password"])

    def test_what_the_device_follows_is_the_python_engines_own(self):
        # One loop for both engines (device.Device), each with its own hooks,
        # so the two cannot drift apart.
        module = self.module()
        for name in ("follow_router", "follow_air", "watch"):
            self.assertIn(name, vars(module.device.Device), name)
            self.assertNotIn(name, vars(module.Device), name)

    def test_the_station_joins_while_the_computer_does_and_says_what_it_hears(self):
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            emulated.control = FakeControl("ok joining=1 mac=02:53:36:30:00:09 network=autoflash-recovery-1EC8")
            joins = Path(tmp) / "joins"
            joins.write_text("", encoding="utf-8")
            emulated.follow_air()
            self.assertEqual(emulated.control.asked, ["station leave", "station"])
            self.assertEqual((emulated.air / "network").read_text(encoding="utf-8"), "autoflash-recovery-1EC8\n")
            joins.write_text("join autoflash-recovery-1EC8\n", encoding="utf-8")
            emulated.follow_air()
            self.assertEqual(emulated.control.asked[-2:], ["station join", "station"])
            emulated.control.station = "ok joining=1 mac=02:53:36:30:00:09 network="
            emulated.follow_air()
            self.assertEqual(emulated.control.asked[-1], "station", "the same join: not asked again")
            self.assertFalse((emulated.air / "network").exists(), "nothing heard: no network")

    def test_no_station_without_its_tap(self):
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp, own_tap=None)
            emulated.control = FakeControl()
            emulated.follow_air()
            self.assertEqual(emulated.control.asked, [])
            self.assertNotIn("--own-tap", emulated.command(1))

    def boot(self, tmp, boot, control=None, **power):
        module, emulated = self.emulated(tmp)
        control = control or FakeControl()
        if power:
            (Path(tmp) / "power").write_text(power["power"], encoding="utf-8")
        with mock.patch.object(module.subprocess, "Popen", return_value=boot), \
                mock.patch.object(module, "Control", return_value=control), \
                mock.patch.object(module, "free_port", return_value=4321), \
                mock.patch.object(module.device, "LOOK_EVERY", 0), \
                mock.patch.object(module.time, "sleep"), \
                mock.patch("builtins.print") as printed:
            emulated.run_once()
        return control, [call.args[0] for call in printed.call_args_list]

    def test_a_restart_ends_the_boot_and_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            control, said = self.boot(tmp, FakeBoot(ends_after=2, returncode=3))
            self.assertEqual(said, ["[device] restarted; its flash is kept"])
            self.assertNotIn("power off", control.asked, "ended by itself: not switched off")
            # The MAC the station takes, as bekensim's control port says it.
            self.assertEqual((Path(tmp) / "air" / "station").read_text(encoding="utf-8"), "02:53:36:30:00:09\n")

    def test_a_crash_is_a_halt(self):
        with tempfile.TemporaryDirectory() as tmp:
            control, said = self.boot(tmp, FakeBoot(ends_after=1, returncode=1))
            self.assertEqual(said, ["[device] halted; its flash is kept"])

    def test_switched_off_the_boot_is_powered_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            control, said = self.boot(tmp, FakeBoot(), power="off\n")
            self.assertEqual(said, ["[device] switched off; its flash is kept"])
            self.assertIn("power off", control.asked)
            self.assertTrue(control.closed)

    def test_a_control_port_lost_ends_the_boot_and_says_why(self):
        with tempfile.TemporaryDirectory() as tmp:
            control, said = self.boot(tmp, FakeBoot(), control=FakeControl(lost=True))
            self.assertEqual(said, ["[device] lost (bekensim's control port closed); its flash is kept"])
            self.assertTrue(control.closed)

    def test_or_a_restart_where_bekensim_had_ended_at_the_chips_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, said = self.boot(tmp, FakeBoot(ends_after=0, returncode=3), control=FakeControl(lost=True))
            self.assertEqual(said, ["[device] restarted; its flash is kept"])


if __name__ == "__main__":
    unittest.main()

"""device_bekensim.py, the emulated Beken device on bekensim."""

import json
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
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
    """A bekensim process: running until it ends with `returncode`, by itself
    or told to; one `stuck` ends only killed."""

    def __init__(self, ends_after=None, returncode=0, stuck=False):
        self.polls, self.ends_after, self.code, self.returncode = 0, ends_after, returncode, None
        self.stuck = stuck

    def poll(self):
        self.polls += 1
        if self.ends_after is not None and self.polls > self.ends_after:
            self.returncode = self.code
        return self.returncode

    def wait(self, timeout=None):
        if self.stuck and self.returncode is None:
            raise subprocess.TimeoutExpired("bekensim", timeout)
        self.returncode = self.code if self.returncode is None else self.returncode
        return self.returncode

    def kill(self):
        self.returncode = -9


class DeviceBekensimTests(unittest.TestCase):
    """The supervisor's own decisions (tools/beken/emulator/device_bekensim.py)."""

    def module(self):
        with mock.patch.dict("os.environ", {"SSID": "net", "PASS": "password"}):
            for name in ("device_state", "device_bekensim", "stock_hooks", "stock_cloud"):
                sys.modules.pop(name, None)
            import device_bekensim
        self.addCleanup(sys.modules.pop, "device_bekensim", None)
        self.addCleanup(sys.modules.pop, "device_state", None)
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

    def test_its_home_access_point_advertises_the_kind_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            module = self.module()
            emulated = module.Device(Path(tmp), "tap0", "tap1", wifi_security="mixed")
            command = emulated.command(1)
            self.assertEqual(command[command.index("--wifi-security") + 1], "mixed")
            self.assertNotIn("--wifi-security", module.Device(Path(tmp), "tap0").command(1))

    def test_each_boot_has_the_hooks_its_flash_needs(self):
        # Made afresh from the flash as this boot starts it (stock_hooks.py),
        # the stub's CA the trust anchor.
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            (Path(tmp) / "flash.bin").write_bytes(b"the flash")
            (Path(tmp) / "ca.crt").write_bytes(b"the stub's CA")
            with mock.patch.object(module.stock_hooks, "hook_file",
                                   return_value=({"rules": []}, ["gate: not found"])) as made:
                emulated.write_hooks()
            made.assert_called_once_with(b"the flash", ca_pem=b"the stub's CA")
            self.assertIn(" [device] no help for this app: gate: not found\n",
                          (Path(tmp) / "net.log").read_text(encoding="utf-8"), "why it gets none, as device_bekensim.py says")
            self.assertEqual(json.loads((Path(tmp) / "hooks.json").read_text(encoding="utf-8")), {"rules": []})
            command = emulated.command(1)
            self.assertEqual(command[command.index("--hooks") + 1], str(Path(tmp) / "hooks.json"))

    def test_each_boot_has_its_boards_meter(self):
        # board.py's wiring and calibration for the kind it runs (the S61's
        # unless AUTOFLASH_BEKEN_EMU_FLASH_DEVICE says), as device_bekensim.py's.
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            emulated.write_board()
            self.assertEqual(json.loads((Path(tmp) / "board.json").read_text(encoding="utf-8")),
                             module.board.spec("sonoff-s61"))
            command = emulated.command(1)
            self.assertEqual(command[command.index("--board") + 1], str(Path(tmp) / "board.json"))
            with mock.patch.object(module.device_state, "KIND", "sonoff-s60"):
                (Path(tmp) / "board.json").unlink()
                emulated.write_board()
                self.assertFalse((Path(tmp) / "board.json").exists())
                self.assertNotIn("--board", emulated.command(1))

    def test_its_buttons_pressed_as_the_file_holds_them(self):
        # Over the control port, as board.py presses them.
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            control = FakeControl()
            follower = module.emulator_buttons.Follower(Path(tmp) / "buttons")
            (Path(tmp) / "buttons").write_text("9\n", encoding="utf-8")
            emulated.follow_buttons(control, follower, 100.0)
            (Path(tmp) / "buttons").write_text("", encoding="utf-8")
            emulated.follow_buttons(control, follower, 100.01)   # within POLL: not looked at
            emulated.follow_buttons(control, follower, 100.1)
            self.assertEqual(control.asked, ["gpio 9 0", "gpio 9 -"])

    def listening(self):
        """A control port of a bekensim's: listening, to be accepted."""
        server = socket.create_server(("127.0.0.1", 0))
        server.settimeout(5)
        self.addCleanup(server.close)
        return server, server.getsockname()[1]

    def closed_by_the_thread(self, conn, closes):
        """Whether the thread closed its connection: its Control's close(),
        not a socket the garbage collector happened to close."""
        conn.settimeout(5)
        with conn:
            return conn.recv(64) == b"" and closes == [True]

    def counting_closes(self, module):
        closes = []

        class Counted(module.Control):
            def close(self):
                closes.append(True)
                super().close()
        patched = mock.patch.object(module, "Control", Counted)
        patched.start()
        self.addCleanup(patched.stop)
        return closes

    def test_the_buttons_thread_stops_when_its_boot_is_done_and_closes_its_connection(self):
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            closes = self.counting_closes(module)
            server, port = self.listening()
            done = emulated.start_buttons(port, FakeBoot())
            conn, _ = server.accept()
            done.set()
            self.assertTrue(self.closed_by_the_thread(conn, closes))

    def test_or_when_bekensim_ends(self):
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            closes = self.counting_closes(module)
            server, port = self.listening()
            done = emulated.start_buttons(port, FakeBoot(ends_after=3))
            conn, _ = server.accept()
            self.assertTrue(self.closed_by_the_thread(conn, closes))
            self.assertFalse(done.is_set(), "ended by itself")

    def test_a_control_port_never_answering_or_lost_ends_the_thread_quietly(self):
        # Neither raises out of the thread: the boot's own watch says why it ended.
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            raised = []
            with mock.patch.object(threading, "excepthook", raised.append):
                thread = threading.Thread(target=emulated.press_buttons,
                                          args=(module.free_port(), FakeBoot(ends_after=0), threading.Event()))   # bekensim gone
                thread.start()
                thread.join(5)
                self.assertFalse(thread.is_alive())
                server, port = self.listening()   # answering, then gone as a button is pressed
                (Path(tmp) / "buttons").write_text("9\n", encoding="utf-8")
                thread = threading.Thread(target=emulated.press_buttons, args=(port, FakeBoot(), threading.Event()))
                thread.start()
                server.accept()[0].close()
                thread.join(5)
                self.assertFalse(thread.is_alive())
            self.assertEqual(raised, [])

    def test_its_time_runs_free_where_asked(self):
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            with mock.patch.object(module.device_state, "WALL_CLOCK", False):
                self.assertNotIn("--hold-clock", emulated.command(1))

    def test_its_time_is_read_as_the_stub_reads_it(self):
        """One reader of the status line's us= (stub_server.device_time): None,
        never 0 s or an error, for an answer without it."""
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            emulated.control = FakeControl()
            self.assertEqual(emulated.device_seconds(), 2.5)
            for answer in ("ok instructions=1 resets=0", "ok us=abc", "error"):
                emulated.control.ask = lambda command, answer=answer: answer
                self.assertIsNone(emulated.device_seconds(), answer)
            emulated.control = None
            self.assertIsNone(emulated.device_seconds())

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

    def test_a_router_switched_on_again_has_its_starting_password(self):
        # bekensim's plain `router on` keeps the last password it was given, where
        # DIR/router's plain "on" is the router as it began (device_state.Device.router).
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            emulated.control = FakeControl()
            router = Path(tmp) / "router"
            for written in ("on another-password\n", "off\n", "on\n"):
                router.write_text(written, encoding="utf-8")
                emulated.follow_router()
            self.assertEqual(emulated.control.asked,
                             ["router on another-password", "router off", "router on password"])

    def test_what_the_device_follows_is_device_states(self):
        # The state folder's loop (device_state.Device), bekensim's control
        # port its hooks.
        module = self.module()
        for name in ("follow_router", "follow_air", "watch"):
            self.assertIn(name, vars(module.device_state.Device), name)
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
            # Each network it put out, kept though it is gone again
            # (access_point.NetworksPutOut), for the fault suite to judge.
            self.assertEqual(emulated.networks.read(), ["autoflash-recovery-1EC8"])
            self.assertEqual(emulated.networks.path, emulated.air / "networks_put_out")

    def test_no_station_without_its_tap(self):
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp, own_tap=None)
            emulated.control = FakeControl()
            emulated.follow_air()
            self.assertEqual(emulated.control.asked, [])
            self.assertNotIn("--own-tap", emulated.command(1))

    def boot(self, tmp, boot, control=None, unanswered=False, **power):
        """One boot of BOOT, its control port CONTROL, or one that never
        answers (`unanswered`, Control raising as it does then)."""
        module, emulated = self.emulated(tmp)
        control = control or FakeControl()
        if power:
            (Path(tmp) / "power").write_text(power["power"], encoding="utf-8")
        answers = {"side_effect": OSError("bekensim ended before its control port answered")} if unanswered \
            else {"return_value": control}
        with mock.patch.object(module.subprocess, "Popen", return_value=boot), \
                mock.patch.object(emulated, "write_hooks"), \
                mock.patch.object(emulated, "write_board"), \
                mock.patch.object(emulated, "start_buttons", return_value=module.threading.Event()), \
                mock.patch.object(module, "Control", **answers), \
                mock.patch.object(module, "free_port", return_value=4321), \
                mock.patch.object(module.device_state, "LOOK_EVERY", 0), \
                mock.patch.object(module.time, "sleep"), \
                mock.patch("builtins.print") as printed:
            self.printed = printed.call_args_list
            self.emulated_device = emulated
            emulated.run_once()
        return control, [call.args[0] for call in printed.call_args_list]

    def test_a_boot_ends_with_nothing_on_the_air(self):
        # Its network heard as it ran, then off the air with it: kept once, and
        # kept again should the next boot put it out once more.
        with tempfile.TemporaryDirectory() as tmp:
            heard = FakeControl("ok joining=0 mac=02:53:36:30:00:09 network=autoflash-recovery-1EC8")
            self.boot(tmp, FakeBoot(ends_after=2, returncode=3), heard)
            networks = self.emulated_device.networks
            self.assertEqual(networks.read(), ["autoflash-recovery-1EC8"])
            self.assertIsNone(networks.last)
            self.assertFalse((Path(tmp) / "air" / "network").exists())
            networks.heard("autoflash-recovery-1EC8")
            self.assertEqual(networks.read(), ["autoflash-recovery-1EC8"] * 2)

    def test_a_restart_ends_the_boot_and_says_so(self):
        with tempfile.TemporaryDirectory() as tmp:
            control, said = self.boot(tmp, FakeBoot(ends_after=2, returncode=3))
            self.assertEqual(said, ["[device] restarted; its flash is kept"])
            self.assertNotIn("power off", control.asked, "ended by itself: not switched off")
            # The MAC the station takes, as bekensim's control port says it.
            self.assertEqual((Path(tmp) / "air" / "station").read_text(encoding="utf-8"), "02:53:36:30:00:09\n")

    def test_its_control_port_is_named_in_the_state_folder_while_it_runs(self):
        """Where the stub asks the device's time (cloud_stub.control_port)."""
        with tempfile.TemporaryDirectory() as tmp:
            named = []

            class Noting(FakeControl):
                def ask(self, command):
                    path = Path(tmp) / "control-port"
                    named.append(path.read_text(encoding="utf-8") if path.exists() else None)
                    return super().ask(command)
            self.boot(tmp, FakeBoot(ends_after=2, returncode=3), control=Noting())
            self.assertEqual(set(named), {"4321\n"})
            self.assertFalse((Path(tmp) / "control-port").exists(), "gone with its boot")

    def test_a_crash_is_a_halt(self):
        with tempfile.TemporaryDirectory() as tmp:
            control, said = self.boot(tmp, FakeBoot(ends_after=1, returncode=1))
            self.assertEqual(said, ["[device] halted (exit status 1); its flash is kept"])

    def test_told_to_end_on_its_control_port_it_halts_with_no_exit_status(self):
        # As a fault inside the emulator switches it off (fault_points' switch-off): no stop of its own.
        with tempfile.TemporaryDirectory() as tmp:
            _, said = self.boot(tmp, FakeBoot(ends_after=1, returncode=0))
            self.assertEqual(said, ["[device] halted; its flash is kept"])

    def test_a_crash_in_the_moment_it_is_switched_off_is_still_a_halt(self):
        # The look that finds the power off comes before the one that finds bekensim gone.
        with tempfile.TemporaryDirectory() as tmp:
            _, said = self.boot(tmp, FakeBoot(ends_after=0, returncode=1), power="off\n")
            self.assertEqual(said, ["[device] halted (exit status 1); its flash is kept"])

    def test_switched_off_the_boot_is_powered_off(self):
        with tempfile.TemporaryDirectory() as tmp:
            control, said = self.boot(tmp, FakeBoot(), power="off\n")
            self.assertEqual(said, ["[device] switched off; its flash is kept"])
            self.assertIn("power off", control.asked)
            self.assertTrue(control.closed)

    def test_switched_off_as_it_restarts_is_said(self):
        """Power off landing as the firmware restarts (ESPHome, once updated):
        the boot ends as restarted, the device stays off, and that is said, as
        the fault suites wait for it (fault_suite.cut_power) - a cut that fired
        was once judged NOT-FIRED. Said once, and not for a device off from
        the start."""
        with tempfile.TemporaryDirectory() as tmp:
            module, emulated = self.emulated(tmp)
            power = Path(tmp) / "power"
            power.write_text("off\n", encoding="utf-8")

            def boot():
                power.write_text("off\n", encoding="utf-8")   # written just after it ended
                return "restarted"

            sleeps = []

            def sleep(_):
                sleeps.append(1)
                if len(sleeps) == 2:
                    power.write_text("on\n", encoding="utf-8")
                if len(sleeps) == 5:
                    emulated.stopping = True
            with mock.patch.object(emulated, "prepare"), \
                    mock.patch.object(emulated, "run_once", side_effect=boot) as booted, \
                    mock.patch.object(module.device_state.time, "sleep", side_effect=sleep), \
                    mock.patch("builtins.print") as printed:
                emulated.run()
            self.assertEqual(booted.call_count, 1)
            self.assertEqual([call.args[0] for call in printed.call_args_list],
                             ["[device] switched off; its flash is kept"])

    def test_options_bekensim_refuses_end_the_device_saying_so(self):
        # A --wifi-security kind it has none of, say: passed through as given,
        # bekensim's own check its only one (wifi_security_kind, before it).
        with tempfile.TemporaryDirectory() as tmp:
            module = self.module()
            with mock.patch.object(module, "Device") as made:
                self.assertEqual(module.main(["--state", tmp, "--wifi-security", "wep", "--prepare"]), 0)
            made.assert_called_once_with(Path(tmp), "tap0", None, "wep")
            emulated = module.Device(Path(tmp), "tap0", "tap1", wifi_security="wep")
            command = emulated.command(1)
            self.assertEqual(command[command.index("--wifi-security") + 1], "wep")
            with self.assertRaises(SystemExit) as ended:
                self.boot(tmp, FakeBoot(ends_after=0, returncode=1), unanswered=True)
            self.assertEqual(ended.exception.code, 2)
            self.assertIn("bekensim refused how it was started (exit status 1)", str(self.printed))

    def test_a_control_port_lost_ends_the_boot_and_says_why(self):
        with tempfile.TemporaryDirectory() as tmp:
            control, said = self.boot(tmp, FakeBoot(stuck=True), control=FakeControl(lost=True))
            self.assertEqual(said, ["[device] lost (bekensim's control port closed); its flash is kept"])
            self.assertTrue(control.closed)

    def test_or_a_restart_where_bekensim_had_ended_at_the_chips_reset(self):
        with tempfile.TemporaryDirectory() as tmp:
            _, said = self.boot(tmp, FakeBoot(ends_after=0, returncode=3), control=FakeControl(lost=True))
            self.assertEqual(said, ["[device] restarted; its flash is kept"])

    def test_or_how_it_ended_where_its_port_closed_a_moment_before(self):
        # Seen: 45 boots said lost, bekensim restarting (3) but not yet gone when asked, and one cut.
        for status, how in ((3, "restarted"), (1, "halted (exit status 1)"), (-11, "halted (exit status -11)")):
            with self.subTest(status), tempfile.TemporaryDirectory() as tmp:
                _, said = self.boot(tmp, FakeBoot(returncode=status), control=FakeControl(lost=True))
                self.assertEqual(said, [f"[device] {how}; its flash is kept"])


if __name__ == "__main__":
    unittest.main()

"""Where a fault lands: points found by what the run and the device say
(tools/repo/fault_points.py)."""
import contextlib
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tools.repo import fault_points

HELPER = "I (100) autoflash_bridge: "


class Run:
    """A run's folder under an emulated computer's captures/, written to as a
    run writes it, and the device's serial log beside it."""

    def __init__(self, root):
        self.captures = Path(root) / "captures"
        self.folder = self.captures / "devices/12-34-56-ab-cd-ef/runs/20261124-120000"
        self.folder.mkdir(parents=True)
        self.serial = Path(root) / "uart.log"
        self.serial.write_text("", encoding="utf-8")

    def event(self, name, at=100.0, **fields):
        with open(self.folder / "events.jsonl", "a", encoding="utf-8") as events:
            events.write(json.dumps({"at": at, "event": name, **fields}) + "\n")

    def said(self, text):
        with open(self.serial, "a", encoding="utf-8") as serial:
            serial.write(text + "\n")

    def log(self, text):
        with open(self.folder / "run.log", "a", encoding="utf-8") as log:
            log.write(text + "\n")

    def watch(self, marks, unless=(), since=50.0, **options):
        return fault_points.Watch(marks, str(self.captures), str(self.serial), since, list(unless), **options)


class WatchTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.run_ = Run(tmp.name)

    def test_a_share_of_the_steps_data_after_it_begins(self):
        watch = self.run_.watch([{"event": "began", "step": "S1"}, {"moved": 40}], [{"event": "done", "step": "S1"}])
        self.run_.event("moved", what="earlier", percent=90)   # before the step: not its share
        self.run_.event("began", step="S1")
        self.run_.event("moved", what="tasmota", percent=35)
        self.assertEqual(watch.poll(), "waiting")
        self.run_.event("moved", what="tasmota", percent=40)
        self.assertEqual(watch.poll(), "reached")
        self.assertEqual(watch.found, ["event began (step S1)", "40% moved"])

    def test_the_step_ending_first_misses_the_point(self):
        watch = self.run_.watch([{"event": "began", "step": "S1"}, {"moved": 90}], [{"event": "done", "step": "S1"}])
        self.run_.event("began", step="S1")
        self.run_.event("moved", percent=85)
        self.run_.event("done", step="S1")
        self.assertEqual(watch.poll(), "missed")

    def test_the_run_ending_first_misses_the_point(self):
        watch = self.run_.watch([{"event": "began", "step": "S1"}])
        self.run_.event("ended")
        self.assertEqual(watch.poll(), "missed")
        self.assertEqual(self.run_.watch([{"event": "began", "step": "S1"}], within_run=False).poll(), "waiting")

    def test_what_came_before_the_watch_counts_for_nothing(self):
        self.run_.event("began", step="S1", at=10.0)
        self.run_.said("APP: Restarting")
        watch = self.run_.watch([{"event": "began", "step": "S1"}, {"serial": "APP: Restarting"}])
        self.assertEqual(watch.poll(), "waiting")
        self.run_.event("began", step="S1")
        self.assertEqual(watch.poll(), "waiting")
        self.run_.said("APP: Restarting")
        self.assertEqual(watch.poll(), "reached")

    def test_serial_output_in_the_same_look_as_its_event_counts(self):
        # The device may answer a request within the moment between the run's
        # event and the watch's next look.
        watch = self.run_.watch([{"event": "phase", "phase": "bootloader-bootloader"},
                                 {"serial": "autoflash_bridge: erased 0x"}])
        self.run_.event("phase", phase="bootloader-bootloader")
        self.run_.said(HELPER + "writing 0x0+0x6000")
        self.run_.said(HELPER + "erased 0x0")
        self.assertEqual(watch.poll(), "reached")
        self.assertIsNotNone(watch.serial_at_first)

    def test_where_the_point_began_is_its_byte_in_serial_output_that_is_not_utf8(self):
        # Seen: ESPHome's commands to a DualR3's or POWCT's CSE7761 on UART0,
        # each byte not UTF-8 counted as three, put the point past the write
        # it began at, and the cut was taken for one before it (MISTIMED).
        self.run_.said("ESP-ROM:esp32c3-api1-20210207")
        watch = self.run_.watch([{"serial": "APP: ready"}])
        meter = bytes([0xA5, 0xFA, 0x8F, 0xC1]) * 15
        with open(self.run_.serial, "ab") as serial:
            serial.write(meter + "\nchip at 41\u00b0C\nAPP: ready\n".encode("utf-8"))
        self.run_.said(HELPER + "writing 0x10000+0x1000")
        self.assertEqual(watch.poll(), "reached")
        written = self.run_.serial.read_bytes()
        self.assertEqual(watch.serial_at_first, written.index(b"APP: ready") + len(b"APP: ready"))
        self.assertEqual(fault_points.where_cut(written[watch.serial_at_first:].decode("utf-8", "replace")),
                         "during")

    def test_a_share_the_device_says_on_its_serial_port(self):
        watch = self.run_.watch([{"serial_moved": r"COMMIT: copied (\d+)/(\d+) bytes", "percent": 40}])
        self.run_.said("AUTOFLASH COMMIT: copied 65536/815104 bytes")
        self.assertEqual(watch.poll(), "waiting")
        self.run_.said("AUTOFLASH COMMIT: copied 393216/815104 bytes")
        self.assertEqual(watch.poll(), "reached")

    def test_whichever_comes_first(self):
        watch = self.run_.watch([{"event": "phase", "phase": "esphome-identity"},
                                 {"any": [{"event": "phase"}, {"event": "done", "step": "I1"}]}])
        self.run_.event("phase", phase="esphome-identity")
        self.assertEqual(watch.poll(), "waiting")
        self.run_.event("done", step="I1")
        self.assertEqual(watch.poll(), "reached")

    def test_an_earlier_releases_run_by_its_words(self):
        self.run_.log("[10:00:00] C3  Backing up")
        watch = self.run_.watch([{"said": r"\] D4  "}])
        self.assertEqual(watch.poll(), "waiting")
        self.run_.log("[10:01:00] D4  Preparing memory layout")
        self.assertEqual(watch.poll(), "reached")

    def test_a_share_of_one_transfer_alone(self):
        watch = self.run_.watch([{"event": "began", "step": "S1"}, {"moved": 10, "what": "tasmota"}])
        self.run_.event("began", step="S1")
        self.run_.event("moved", what="helper", percent=50)   # the helper's move first: not the plan's
        self.assertEqual(watch.poll(), "waiting")
        self.run_.event("moved", what="tasmota", percent=10)
        self.assertEqual(watch.poll(), "reached")
        self.assertEqual(watch.found[-1], "10% of tasmota moved")

    def test_a_run_filed_again_under_its_device_is_read_once(self):
        watch = self.run_.watch([{"event": "began", "step": "A1"}, {"event": "began", "step": "A2"}])
        self.run_.event("began", step="A1")
        self.assertEqual(watch.poll(), "waiting")
        moved = self.run_.captures / "devices/12-34-56-ab-cd-01/runs/20261124-120000"
        moved.parent.mkdir(parents=True)
        self.run_.folder.rename(moved)
        self.run_.folder = moved
        with mock.patch.object(fault_points, "RESCAN", 0):
            self.assertEqual(watch.poll(), "waiting")   # A1 again in the copy: not a second A1
            self.run_.event("began", step="A2")
            self.assertEqual(watch.poll(), "reached")

    def test_events_given_by_the_suite_from_the_watchs_start(self):
        # A run just started is not the newest yet: the run before's events,
        # its read and its share moved, were taken for the next's.
        events = [{"at": 10.0, "event": "phase", "phase": "read"}, {"at": 11.0, "event": "moved", "percent": 40}]
        watch = fault_points.Watch([{"event": "phase", "phase": "read"}, {"moved": 40}], None, since=50.0,
                                   events_of=lambda: events)
        self.assertEqual(watch.poll(), "waiting")
        events[:] = [{"at": 60.0, "event": "phase", "phase": "read"}, {"at": 61.0, "event": "moved", "percent": 40}]
        self.assertEqual(watch.poll(), "reached")

    def test_events_given_by_the_suite(self):
        events = [{"event": "began", "step": "B2"}]
        watch = fault_points.Watch([{"event": "began", "step": "B2"}, {"moved": 10}], None, events_of=lambda: events)
        self.assertEqual(watch.poll(), "waiting")
        events.append({"event": "moved", "percent": 10})
        self.assertEqual(watch.poll(), "reached")

    def test_described_for_a_results_notes(self):
        self.assertEqual(fault_points.describe([{"event": "began", "step": "R2"}, {"moved": 40},
                                                {"serial": "APP: Restarting"}]),
                         "event began (step R2) then 40% moved then serial 'APP: Restarting'")


class MovingAgainTests(unittest.TestCase):
    """A double's second fault: the transfer the first landed in, moving again
    by data that moved after the first was over (moving_again)."""

    BACK = 1000.0

    def reached(self, events, before=990.0):
        mark = fault_points.moving_again(events, before, self.BACK)
        watch = fault_points.Watch([mark], None, since=self.BACK, events_of=lambda: events)
        return watch.poll()

    def test_the_transfer_the_first_landed_in_told_moving_after_the_fault(self):
        events = [{"at": 980.0, "event": "moved", "what": "esphome", "percent": 40},
                  {"at": 1010.0, "event": "moved", "what": "esphome", "percent": 45}]
        self.assertEqual(self.reached(events), "reached")

    def test_a_share_told_just_after_the_fault_may_be_of_data_from_before_it(self):
        # Seen: onward's fetch counts what the device asked for, and tells it
        # at its next look, up to output.MOVED_POLL later: told 0.3 s after
        # the device was back, the share was of what it fetched before the
        # cut, and the second came in OpenBeken's start, nothing fetched again.
        from tools.autoflash import output
        events = [{"at": 980.0, "event": "moved", "what": "esphome", "percent": 40},
                  {"at": self.BACK + 0.3, "event": "moved", "what": "esphome", "percent": 45}]
        self.assertEqual(self.reached(events), "waiting")
        for told in (self.BACK + output.MOVED_POLL, self.BACK + 2 * output.MOVED_POLL):
            events[1]["at"] = told
            self.assertEqual(self.reached(events), "waiting", told)
        events[1]["at"] = self.BACK + 2 * output.MOVED_POLL + 0.1
        self.assertEqual(self.reached(events), "reached")

    def test_another_transfer_told_as_the_fault_lasted_is_not_the_one_it_landed_in(self):
        # A readout's reader's own download, past the share, as the device
        # was off: its moving again is not the read going on.
        events = [{"at": 980.0, "event": "moved", "what": "read", "percent": 40},
                  {"at": 995.0, "event": "moved", "what": "download", "percent": 90}]
        self.assertEqual(fault_points.moving_again(events, 990.0, self.BACK)["what"], "read")
        events.append({"at": 1010.0, "event": "moved", "what": "download", "percent": 95})
        self.assertEqual(self.reached(events), "waiting")
        events.append({"at": 1011.0, "event": "moved", "what": "read", "percent": 5})
        self.assertEqual(self.reached(events), "reached")   # read again from its start, say

    def test_with_nothing_moved_before_any_transfer_counts(self):
        mark = fault_points.moving_again([], 990.0, self.BACK)
        self.assertNotIn("what", mark)
        self.assertEqual(self.reached([{"at": 1010.0, "event": "moved", "what": "x", "percent": 5}]), "reached")

    def test_an_event_mark_after_a_moment(self):
        mark = {"event": "phase", "phase": "template", "after": 1000.0}
        self.assertFalse(fault_points.matches(mark, {"at": 999.0, "event": "phase", "phase": "template"}))
        self.assertTrue(fault_points.matches(mark, {"at": 1001.0, "event": "phase", "phase": "template"}))
        self.assertTrue(fault_points.describe([mark]).startswith("event phase (phase template) after "))

    def test_a_moved_mark_after_a_moment_says_so(self):
        # In a NOT-REACHED's notes: only data told after the moment counted.
        mark = fault_points.moving_again([{"at": 980.0, "event": "moved", "what": "esphome", "percent": 40}],
                                         990.0, self.BACK)
        self.assertRegex(fault_points.describe([mark]), r"^0% of esphome moved after \d\d:\d\d:\d\d$")
        self.assertRegex(fault_points.describe([{"moved": 0, "after": self.BACK}]), r"^0% moved after ")


class InEmulatorTests(unittest.TestCase):
    """The watch run by the emulator's own Python, acting at its point itself."""

    def test_run_alone_it_cuts_the_power_at_the_point_and_says_where(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            power = Path(tmp, "run")
            power.mkdir()
            sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            self.addCleanup(sleeper.kill)
            (power / "qemu.pid").write_text(str(sleeper.pid), encoding="utf-8")
            run.event("phase", phase="tasmota-table", at=1e12)
            run.said(HELPER + "writing 0x8000+0x1000")
            run.said(HELPER + "erased 0x8000")
            spec = {"marks": [{"event": "phase", "phase": "tasmota-table"},
                              {"serial": "autoflash_bridge: erased 0x"}],
                    "captures": str(run.captures), "serial": str(run.serial), "serial_from": 0, "since": 0,
                    "stop": str(Path(tmp, "stop")), "action": "power-off", "limit": 30}
            source = Path(fault_points.__file__).read_text(encoding="utf-8").replace(
                'POWER_DIR = "/run/autoflash-emu"', f"POWER_DIR = {str(power)!r}")
            said = subprocess.run([sys.executable, "-I", "-", json.dumps(spec)], input=source, text=True,
                                  capture_output=True, timeout=60, check=True)
            sleeper.wait(timeout=10)
            found = json.loads(said.stdout)
            self.assertEqual(found["state"], "reached")
            self.assertEqual(found["serial_at_first"], 0)
            self.assertEqual((power / "power").read_text(encoding="utf-8"), "off\n")
            self.assertTrue((power / "power-cut").exists())
            self.assertEqual(sleeper.returncode, -9)

    def test_a_crash_kills_the_tool_never_the_watch(self):
        # The watch's own command line names what it kills: seen, pkill -f
        # killed the watch first, and every crash at a point was NOT-FIRED.
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            victim = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "the-tool-marker"])
            self.addCleanup(victim.kill)
            run.event("began", step="S1", at=1e12)
            spec = {"marks": [{"event": "began", "step": "S1"}], "captures": str(run.captures),
                    "serial": str(run.serial), "since": 0, "stop": str(Path(tmp, "stop")), "action": "signal",
                    "signal": "KILL", "patterns": ["the-tool-marker"], "limit": 30}
            said = subprocess.run([sys.executable, "-I", "-", json.dumps(spec)],
                                  input=Path(fault_points.__file__).read_text(encoding="utf-8"), text=True,
                                  capture_output=True, timeout=60)
            victim.wait(timeout=10)
        self.assertEqual(json.loads(said.stdout)["state"], "reached")
        self.assertEqual(victim.returncode, -9)

    def test_a_short_write_is_watched_with_the_device_held_between_looks(self):
        # A table's one sector was written whole before a look could see its
        # first line: the device now runs a moment at a time once its point
        # has begun, and is let go at the end.
        with tempfile.TemporaryDirectory() as tmp:
            sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
            self.addCleanup(sleeper.kill)
            Path(tmp, "qemu.pid").write_text(str(sleeper.pid), encoding="utf-8")

            def state():
                return Path(f"/proc/{sleeper.pid}/stat").read_text(encoding="utf-8").rsplit(")", 1)[1].split()[0]

            def settled(stopped):
                # A signal takes the process as it is next scheduled: on a busy
                # computer, a moment after kill() returns (seen: 'R').
                for _ in range(200):
                    if (state() == "T") == stopped:
                        return True
                    time.sleep(0.01)
                return False
            with mock.patch.object(fault_points, "POWER_DIR", tmp):
                slowed = fault_points.Slowed()
                slowed.step()
                self.assertTrue(settled(True), state())
                slowed.end()
            self.assertTrue(settled(False), state())

    def test_when_its_action_took_hold_is_said_and_never_before_it_has(self):
        with tempfile.TemporaryDirectory() as tmp:
            run, did = Run(tmp), Path(tmp, "did")
            spec = {"marks": [], "captures": str(run.captures), "stop": str(Path(tmp, "stop"))}
            slow = ["sh", "-c", f"sleep 0.2; date +%s.%N > {did}"]
            before = time.time()
            acted_at = fault_points.in_emulator({**spec, "action": "router-off", "router": slow})["acted_at"]
            self.assertGreater(float(did.read_text(encoding="utf-8")), before)
            self.assertGreaterEqual(acted_at, float(did.read_text(encoding="utf-8")))
            self.assertIsNotNone(fault_points.in_emulator({**spec, "action": ["commands"], "commands": []})["acted_at"])
            # One that did not take hold, or a watch with none, says no time.
            self.assertIsNone(fault_points.in_emulator({**spec, "action": "router-off", "router": ["false"]})["acted_at"])
            self.assertIsNone(fault_points.in_emulator(dict(spec))["acted_at"])

    def test_a_signal_that_reaches_no_run_is_said(self):
        marker = f"no-process-has-this-{os.getpid()}"
        self.assertTrue(fault_points.send_signal({"signal": "INT", "patterns": [marker]}).startswith("error: INT"))
        victim = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", marker])
        self.addCleanup(victim.kill)
        self.assertEqual(fault_points.send_signal({"signal": "TERM", "patterns": ["nor-this", marker]}), "ok")
        self.assertEqual(victim.wait(timeout=10), -15)

    def test_commands_run_in_turn_until_one_fails_which_is_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            did, leases = Path(tmp, "did"), Path(tmp, "leases")
            leases.write_text("50 12:34:56:AB:CD:EF 192.0.2.50 device *\n90 12:34:56:ab:cd:ef 192.0.2.55 device *\n"
                              "99 12:34:56:ab:cd:01 192.0.2.9 other *\n", encoding="utf-8")
            device = {"leases": str(leases), "mac": "12:34:56:ab:cd:ef", "else": "192.0.2.7"}

            def say(word):
                return ["sh", "-c", f"echo {word} >> {did}"]
            self.assertEqual(fault_points.run_commands([say("one"), say("{device}")], device), "ok")
            self.assertEqual(did.read_text(encoding="utf-8").split(), ["one", "192.0.2.55"])   # its newest lease
            self.assertEqual(fault_points.leased({**device, "mac": "12:34:56:ab:cd:02"}), "192.0.2.7")
            did.unlink()
            said = fault_points.run_commands([say("one"), ["ls", "/not-there"], say("two")])
            self.assertTrue(said.startswith("error: ls /not-there: "), said)
            self.assertEqual(did.read_text(encoding="utf-8").split(), ["one"])
            # No lease file, or one that hangs: said, never an answer lost.
            self.assertIn("error", fault_points.run_commands([say("{device}")], {**device, "leases": f"{tmp}/none"}))
            with mock.patch.object(fault_points, "COMMANDS_WITHIN", 0.2):
                self.assertIn("error", fault_points.run_commands([["sleep", "30"]]))

    def test_several_actions_are_done_in_turn_until_one_fails(self):
        done = []

        def action(name, answer):
            return lambda spec: done.append(name) or answer
        with mock.patch.dict(fault_points.ACTIONS, {"commands": action("commands", "ok"),
                                                    "signal": action("signal", "error: no run")}):
            self.assertEqual(fault_points.act({"action": ["commands", "signal", "commands"]}), "error: no run")
            self.assertEqual(done, ["commands", "signal"])
            self.assertEqual(fault_points.act({"action": "commands"}), "ok")
        self.assertIsNone(fault_points.act({"action": []}))
        self.assertIsNone(fault_points.act({}))

    def test_told_to_stop_it_does_nothing_more(self):
        # Its answer lost, what it did is undone by the suite: what it did after that, nothing undid.
        with tempfile.TemporaryDirectory() as tmp:
            stop, did = Path(tmp, "stop"), Path(tmp, "did")
            spec = {"stop": str(stop), "action": ["commands", "signal"], "signal": "INT",
                    "patterns": [f"no-process-has-this-{os.getpid()}"],
                    "commands": [["touch", str(did)], ["touch", str(stop)], ["rm", str(did)]]}
            self.assertEqual(fault_points.act(spec), fault_points.TOLD_TO_STOP)   # part way through its commands
            self.assertTrue(did.exists())
            stop.unlink()
            with mock.patch.dict(fault_points.ACTIONS, {"signal": mock.Mock(return_value="ok")}):
                self.assertEqual(fault_points.act({**spec, "commands": spec["commands"][:2]}), fault_points.TOLD_TO_STOP)
                fault_points.ACTIONS["signal"].assert_not_called()   # between two actions

            def poll(watch):   # told as its point comes
                stop.touch()
                return "reached"
            stop.unlink()
            with mock.patch.object(fault_points.Watch, "poll", poll), \
                    mock.patch.dict(fault_points.ACTIONS, {"signal": mock.Mock(return_value="ok")}):
                found = fault_points.in_emulator({**spec, "marks": [], "captures": tmp, "action": "signal"})
                fault_points.ACTIONS["signal"].assert_not_called()
            self.assertEqual((found["state"], found["armed"], found["acted_at"]), ("stopped", None, None))

    def test_what_the_device_had_said_as_it_acted_is_taken_before_a_held_one_goes_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            run.serial.write_bytes(b"writing\n")

            def end(slowed):
                with open(run.serial, "ab") as serial:
                    serial.write(b"wrote\n")
            with mock.patch.object(fault_points.Slowed, "end", end):
                found = fault_points.in_emulator({"marks": [], "captures": str(run.captures), "slow": True,
                                                  "serial": str(run.serial)})
        self.assertEqual(found["serial_at"], len(b"writing\n"))

    def test_it_stops_when_told(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            Path(tmp, "stop").touch()
            found = fault_points.in_emulator({"marks": [{"event": "began", "step": "S1"}],
                                              "captures": str(run.captures), "serial": str(run.serial),
                                              "stop": str(Path(tmp, "stop"))})
        self.assertEqual(found["state"], "stopped")


class CutAtTests(unittest.TestCase):
    """A power cut armed at a flash write from inside the emulator (the
    cut-at action): bekensim's `cut-at` on the device's control port."""

    def control_port(self, answer="ok"):
        """A made-up control port on this computer's loopback, answering
        `answer`, named by DEVICE_CONTROL_PORT as the container names its
        own: its port, and the lines it was sent."""
        import socket
        heard = []
        server = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(server.close)

        def serve():
            connection, _ = server.accept()
            with connection:
                heard.append(connection.makefile("r", encoding="utf-8").readline().strip())
                connection.sendall((answer + "\n").encode("utf-8"))
        threading.Thread(target=serve, daemon=True).start()
        port = server.getsockname()[1]
        named = mock.patch.dict(os.environ, {"DEVICE_CONTROL_PORT": str(port)})
        named.start()
        self.addCleanup(named.stop)
        return port, heard

    @staticmethod
    def named_by_state(path):
        """The port named by the state's file at `path` alone (CONTROL_PORT_FILE),
        none by the container."""
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.dict(os.environ))
        os.environ.pop("DEVICE_CONTROL_PORT", None)
        stack.enter_context(mock.patch.object(fault_points, "CONTROL_PORT_FILE", str(path)))
        return stack

    def test_the_cut_is_armed_the_moment_its_point_comes(self):
        port, heard = self.control_port()
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            run.event("began", step="L1")
            run.event("phase", phase="user1_start-parameter_copy")
            found = fault_points.in_emulator({"marks": [{"event": "phase", "phase": "user1_start-parameter_copy"}],
                                              "captures": str(run.captures), "serial": str(run.serial),
                                              "stop": str(Path(tmp, "stop")), "action": "cut-at",
                                              "cut": "erase:0x3fc000:1"})
        self.assertEqual((found["state"], found["armed"]), ("reached", "ok"))
        self.assertEqual(heard, ["cut-at erase:0x3fc000:1"])

    def test_no_marks_arm_it_at_once_on_the_port_the_container_or_its_state_names(self):
        for where in ("environment", "state"):
            with self.subTest(where), tempfile.TemporaryDirectory() as tmp:
                port, heard = self.control_port()
                named = Path(tmp, "control-port")
                named.write_text(f"{port}\n", encoding="utf-8")
                run = Run(tmp)
                spec = {"marks": [], "captures": str(run.captures), "stop": str(Path(tmp, "stop")),
                        "action": "cut-at", "cut": "program:0xff000"}
                with (self.named_by_state(named) if where == "state" else
                      mock.patch.object(fault_points, "CONTROL_PORT_FILE", str(Path(tmp, "none")))):
                    found = fault_points.in_emulator(spec)
                self.assertEqual(found["armed"], "ok")
                self.assertEqual(heard, ["cut-at program:0xff000"])

    def test_a_refusal_or_no_port_is_said_never_taken_for_armed(self):
        port, _ = self.control_port("error --cut-at takes erase:ADDRESS[:N] or program:ADDRESS[:N]")
        self.assertTrue(fault_points.cut_at({"cut": "write:0x0"}).startswith("error --cut-at"))
        with tempfile.TemporaryDirectory() as tmp, self.named_by_state(Path(tmp, "none")):
            said = fault_points.cut_at({"cut": "erase:0x0"})
        self.assertTrue(said.startswith("error: "), said)

    def test_a_parameter_copy_is_chosen_from_the_flag_as_the_cut_is_armed(self):
        # An ESP8266's SDK parameters: the copy its flag does not name, read from the flash then.
        port, heard = self.control_port()
        with tempfile.TemporaryDirectory() as tmp:
            flash = Path(tmp, "flash.bin")
            flash.write_bytes(b"\xff" * 0x100000)
            run = Run(tmp)
            found = fault_points.in_emulator({"marks": [], "captures": str(run.captures),
                                              "stop": str(Path(tmp, "stop")), "action": "cut-at",
                                              "cut": "program:{at}:1",
                                              "choose": {"flash": str(flash), "flag": 0xFF000,
                                                         "copies": [0xFD000, 0xFE000]}})
            self.assertEqual((found["armed"], found["armed_cut"]), ("ok", "program:0x0fd000:1"))
            self.assertEqual(heard, ["cut-at program:0x0fd000:1"])
            flash.write_bytes(b"\xff" * 0xFF000 + b"\x00" + b"\xff" * 0xFFF)
            self.assertEqual(fault_points.chosen_cut({"cut": "erase:{at}:1", "choose": {
                "flash": str(flash), "flag": 0xFF000, "copies": [0xFD000, 0xFE000]}}), "erase:0x0fe000:1")
            said = fault_points.cut_at({"cut": "erase:{at}:1",
                                        "choose": {"flash": str(Path(tmp, "none")), "flag": 0, "copies": [0, 0]}})
        self.assertTrue(said.startswith("error: "), said)

    def test_a_device_is_switched_off_as_its_point_comes(self):
        _, heard = self.control_port()
        with tempfile.TemporaryDirectory() as tmp:
            found = fault_points.in_emulator({"marks": [], "captures": str(Run(tmp).captures),
                                              "stop": str(Path(tmp, "stop")), "action": "switch-off"})
        self.assertEqual((found["state"], found["armed"]), ("reached", "ok"))
        self.assertEqual(heard, ["power off"])

    def test_a_watch_with_no_action_arms_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = Run(tmp)
            found = fault_points.in_emulator({"marks": [], "captures": str(run.captures),
                                              "stop": str(Path(tmp, "stop"))})
        self.assertEqual((found["state"], found["armed"]), ("reached", None))


class WhereCutTests(unittest.TestCase):
    """Where a power cut landed in the helper's writes, by its serial output."""

    def test_each_place(self):
        writing, erased, wrote = HELPER + "writing 0x0+0x6000\n", HELPER + "erased 0x0\n", HELPER + "wrote 0x0+0x6000\n"
        self.assertEqual(fault_points.where_cut(""), "before")
        self.assertEqual(fault_points.where_cut(writing), "during")
        self.assertEqual(fault_points.where_cut(writing + erased), "inside")
        self.assertEqual(fault_points.where_cut(writing + erased + wrote), "after")
        self.assertEqual(fault_points.where_cut(HELPER + "uploading 0x9f000 into ota_1\n"), "during")
        self.assertEqual(fault_points.where_cut(HELPER + "uploading 0x9f000 into ota_1\n"
                                                + HELPER + "uploaded into ota_1\n"), "after")

    def test_only_up_to_the_cut(self):
        # The helper started again after the cut writes again: not this cut's.
        self.assertEqual(fault_points.where_cut(HELPER + "writing 0x9000+0x1000\n"
                                                "===== device powered off 2026-11-24 12:00:00 =====\n"
                                                + HELPER + "erased 0x0\n"), "during")

    def test_an_earlier_writes_end_in_the_same_look_is_not_this_ones(self):
        # The run's record written just before the helper's move began, its
        # line read in the same look as the move's event: taken for "after".
        self.assertEqual(fault_points.where_cut(HELPER + "wrote 0xca000+0x1000: 1 of 1 sectors\n"
                                                "===== device powered off 2026-11-25 00:57:09 =====\n"), "before")

    def test_the_next_write_begun_is_where_it_landed(self):
        self.assertEqual(fault_points.where_cut(HELPER + "writing 0x0+0x6000\n" + HELPER + "erased 0x0\n"
                                                + HELPER + "wrote 0x0+0x6000\n" + HELPER + "writing 0x9000+0x1000\n"),
                         "during")


class HelperLinesTests(unittest.TestCase):
    """The lines where_cut reads are the helper's own (firmware/helper/: its
    core's, and its ESP-IDF layer's for an upload), under its log tag."""

    def test_the_helper_says_them(self):
        bridge = Path(__file__).resolve().parents[2] / "firmware/helper"
        core = (bridge / "core/helper_core.c").read_text(encoding="utf-8")
        espidf = (bridge / "espidf/main/platform_espidf.c").read_text(encoding="utf-8")
        for line in ("writing 0x%lx+0x%lx", "erased 0x%lx", "wrote 0x%lx+0x%lx"):
            self.assertIn(f'log_info("{line}', core)
        for line in ("uploading 0x%x into %s", "uploaded into %s"):
            self.assertIn(f'log_info("{line}', espidf)
        log = (bridge / "espidf/main/helper_log.h").read_text(encoding="utf-8")
        self.assertIn('#define LOG_TAG "autoflash_bridge"', log)
        self.assertIn("#define log_info(...) ESP_LOGI(LOG_TAG, __VA_ARGS__)", log)


class MovedInStepTests(unittest.TestCase):
    def test_the_transfer_under_way_is_the_steps_own_last(self):
        before = [{"event": "began", "step": "B4"}, {"event": "moved", "what": "backup", "percent": 100}]
        began = [*before, {"event": "began", "step": "W2"}]
        self.assertIsNone(fault_points.moved_in_step(began))
        moved = {"event": "moved", "what": "tasmota.bin.gz", "percent": 10}
        self.assertEqual(fault_points.moved_in_step([*began, moved, {"event": "phase", "phase": "x"}]), moved)
        self.assertIsNone(fault_points.moved_in_step([]))


class SettingsReadTests(unittest.TestCase):
    """The points of a conversion's read of Sonoff's settings, every suite's."""

    BEGAN, DONE = {"event": "began", "step": "B4"}, {"event": "done", "step": "B4"}
    READ, RECORD = ({"event": "phase", "phase": phase} for phase in ("settings-read", "run-record"))

    def looked(self, at, *events):
        marks, unless = fault_points.settings_point("B4", at)
        return fault_points.Watch(marks, None, unless=unless,
                                  events_of=lambda: [{"at": float(n), **each} for n, each in enumerate(events)]).poll()

    def test_the_point_is_the_reads_own_event_in_the_step_and_once_kept_the_records_after_it(self):
        from tools.autoflash import output
        self.assertEqual(fault_points.SETTINGS_READ, output.SETTINGS_READ)
        read, kept = fault_points.SETTINGS_POINTS
        self.assertEqual(self.looked(read, self.BEGAN, self.RECORD, self.READ), "reached")
        # The record as the installer first answers is not the one that has them.
        self.assertEqual(self.looked(kept, self.BEGAN, self.RECORD, self.READ), "waiting")
        self.assertEqual(self.looked(kept, self.BEGAN, self.RECORD, self.READ, self.RECORD), "reached")
        for at in (read, kept):   # a run that reads none, as with a backup just taken
            self.assertEqual(self.looked(at, self.BEGAN, self.RECORD, self.DONE), "missed")

    def test_a_fault_is_held_to_the_step_as_they_are_read_and_to_the_run_once_kept(self):
        self.assertEqual(fault_points.settings_end("B4", fault_points.SETTINGS_READ), self.DONE)
        self.assertEqual(fault_points.settings_end("B4", fault_points.SETTINGS_KEPT), {"event": "ended"})

    def test_its_faults_are_those_every_suite_tries_at_its_other_steps(self):
        from tools.beken.emulator import fault_suite as beken
        from tools.espressif.emulator import fault_suite as espressif
        from tools.espressif.emulator.esp8266 import fault_suite as esp8266
        shared = set(beken.CORE) & set(espressif.CORE) & set(esp8266.CORE)
        self.assertEqual((set(fault_points.SETTINGS_FAULTS), len(fault_points.SETTINGS_FAULTS)), (shared, len(shared)))

    def test_each_familys_scenarios(self):
        def sid(route, step, fault, arg, at):
            return f"{route}:{step}@{at}:{fault}-{arg}"
        for family, (step, route, changed) in fault_points.SETTINGS_ROUTES.items():
            with self.subTest(family):
                found = fault_points.settings_scenarios(family, sid, False, (5, 180), True)
                self.assertEqual([(sc["fault"], sc["arg"]) for sc in found if sc["at"] == fault_points.SETTINGS_READ],
                                 fault_points.SETTINGS_FAULTS)
                self.assertEqual([sc["id"] for sc in found if sc["at"] == fault_points.SETTINGS_KEPT],
                                 [f"{each}:{step}@settings-kept:crash-1-then-changed" for each in changed])
                self.assertLessEqual({sc["route"] for sc in found}, {route, *changed})
                quick = fault_points.settings_scenarios(family, sid, True, (5, 180), True)
                self.assertEqual({sc["id"] for sc in found} - {sc["id"] for sc in quick},
                                 {f"{route}:{step}@settings-read:outage-{seconds}" for seconds in (15, 30, 120)})
                self.assertEqual(fault_points.settings_scenarios(family, sid, False, (5, 180), False), [])


class EndCheckTests(unittest.TestCase):
    def test_the_point_is_the_checks_own_event_within_the_run(self):
        from tools.autoflash import output
        marks, unless = fault_points.end_check()
        watch = fault_points.Watch(marks, None, events_of=lambda: [
            {"at": 1.0, "event": "done", "step": "I2"}, {"at": 2.0, "event": "phase", "phase": output.END_CHECK}])
        self.assertEqual((watch.poll(), unless), ("reached", []))
        ended = fault_points.Watch(marks, None, events_of=lambda: [{"at": 1.0, "event": "ended"}])
        self.assertEqual(ended.poll(), "missed")

    def test_each_familys_scenarios_are_its_routes_by_every_fault_a_full_runs_alone(self):
        def sid(*parts):
            return ":".join(map(str, parts))
        for family, routes in fault_points.END_CHECK_ROUTES.items():
            with self.subTest(family):
                found = fault_points.end_check_scenarios(family, sid, False, (5, 180))
                self.assertEqual([(sc["route"], sc["fault"], sc["arg"]) for sc in found],
                                 [(route, *fault) for route in routes for fault in fault_points.END_CHECK_FAULTS
                                  + fault_points.END_CHECK_FAMILY_FAULTS.get(family, [])])
                self.assertTrue(all(sc["step"] == fault_points.END_CHECK_STEP for sc in found))
                self.assertEqual(fault_points.end_check_scenarios(family, sid, True, (5, 180)), [])
                # A device whose check switches no relay never comes to the point.
                self.assertEqual(fault_points.end_check_scenarios(family, sid, False, (5, 180), switches=False), [])
                self.assertLessEqual({sc["fault"] for sc in found}, set(fault_points.FIRST_MOMENT))

    def test_a_step_is_over_once_its_run_is_but_for_a_fault_that_ends_the_run(self):
        end = {"event": "done", "step": "B4"}
        for marks in (end, {"any": [end]}):
            for events, at, fault, over in (([{"at": 5.0, **end}], 6.0, "hangup", True),
                                            ([{"at": 5.0, "event": "ended"}], 6.0, "outage", True),
                                            ([{"at": 5.0, "event": "ended"}], 6.0, None, True),
                                            ([{"at": 5.0, "event": "ended"}], 4.0, "outage", False),
                                            ([{"at": 5.0, "event": "ended"}], 6.0, "hangup", False),
                                            ([], 6.0, None, False)):
                with self.subTest(marks=marks, events=events, at=at, fault=fault):
                    self.assertEqual(fault_points.over_by(events, marks, at, fault), over)

    def test_a_fault_is_held_to_its_step_by_when_it_took_hold(self):
        end, ended = {"event": "done", "step": "B4"}, {"event": "ended"}
        for events, at, fault, late in (([{"at": 5.0, **end}], 4.9, "outage", False),
                                        ([{"at": 5.0, **end}], 5.0, "outage", True),   # equal: called late, never in time
                                        ([{"at": 5.0, **end}], 5.1, "outage", True),
                                        ([{"at": 5.0, **end}], 5.1, "cancel", True),
                                        ([{"at": 5.0, **ended}], 5.1, "outage", True),
                                        ([{"at": 5.0, **ended}], 5.1, "crash", False),   # done to the run itself
                                        ([], 5.1, "outage", False)):
            landing, notes = fault_points.Landing(), {}
            landing.took(at)
            landing()   # the fault going on: the first alone counts
            landing.note(notes, events, end, fault)
            with self.subTest(events=events, at=at, fault=fault):
                self.assertEqual(notes["took_hold"], [at])
                self.assertEqual("mistimed" in notes, late)
        fault_points.Landing().note(notes := {}, [{"at": 5.0, **end}], end, "outage")
        self.assertEqual(notes, {})   # it says no time

    def test_two_faults_of_a_scenario_are_each_held_and_one_late_is_enough(self):
        end, notes = {"event": "done", "step": "B4"}, {}
        for at in (4.0, 6.0):
            landing = fault_points.Landing()
            landing.took(at)
            landing.note(notes, [{"at": 5.0, **end}], end, "deviceoff")
        self.assertEqual(notes, {"took_hold": [4.0, 6.0], "mistimed": "deviceoff took hold only once its step was over"})

    def test_the_router_goes_off_where_the_point_is_followed_by_the_emulators_own_way(self):
        """From outside, the outage came once a check of 0.2 s was over, on every family's device with no meter."""
        marks, unless = fault_points.end_check()
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp, "devices/x/runs/1")
            run.mkdir(parents=True)
            (run / "events.jsonl").write_text(json.dumps({"at": 1.0, "event": "phase", "phase": "end-check"}) + "\n",
                                              encoding="utf-8")
            spec = {"marks": marks, "unless": unless, "captures": tmp, "stop": f"{tmp}/stop", "action": "router-off"}
            with mock.patch.object(fault_points, "control", return_value="ok") as control:
                self.assertEqual(fault_points.in_emulator(dict(spec))["armed"], "ok")
                control.assert_called_once_with("router off")   # a bekensim device's
                off = Path(tmp, "off")
                self.assertEqual(fault_points.in_emulator({**spec, "router": ["touch", str(off)]})["armed"], "ok")
                self.assertTrue(off.exists())
                control.assert_called_once()
                self.assertIn("error", fault_points.in_emulator({**spec, "router": ["false"]})["armed"])
                with mock.patch.object(fault_points.subprocess, "run",
                                       side_effect=fault_points.subprocess.TimeoutExpired("router", 30)):
                    self.assertIn("error", fault_points.in_emulator({**spec, "router": ["slow"]})["armed"])


if __name__ == "__main__":
    unittest.main()

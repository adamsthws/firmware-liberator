"""The attended suite's engine for a device on bekensim
(tools/repo/attended_bekensim.py), with a made-up emulator: how a scenario's
device is started, waited for and made ready, the tool run on its computer,
its `again`, and the emulator stopped after. The S61's own:
tests/beken/emulator/test_attended_engine.py."""
import io
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import kinds
from tools.repo import attended_bekensim, attended_common, emulator_harness


class MadeUp(attended_bekensim.Bekensim):
    """An engine whose own pieces say what they were asked."""

    FRESH = ("fresh", "other-fresh")
    SETTINGS = {"MADE_UP_CHIP": "0"}

    def __init__(self, suite, came_up=True, prepared=True, made=True):
        super().__init__(suite)
        self.did: list = []
        self.came_up, self.prepared, self.made = came_up, prepared, made

    def fresh(self, n, start, log, environment):
        self.did.append(("fresh", start, environment.get("FROM_THE_RUN")))
        return self.made

    def up(self, n, scenario):
        self.did.append(("up", scenario.get("start", "fresh")))
        return self.came_up

    def prepare(self, n, scenario, log):
        self.did.append(("prepare",))
        return self.prepared


class EngineTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        saved = self.tmp / "saved"
        (saved / "on-made-up@kind-cdef").mkdir(parents=True)
        (saved / "on-made-up@kind-cdef/flash.bin").write_bytes(b"saved")
        states = self.tmp

        class Instance:
            CONTAINER_STEM = "made-up-emu"

            def __init__(self, n):
                self.n, self.state = n, states / f"state-{n}"

            def command(self, *args):
                return ["made-up-emu.sh", "--instance", str(self.n), *args]
        self.suite = SimpleNamespace(Instance=Instance, STATS_DEVICE=kinds.SONOFF_S20,
                                     saved=lambda start: saved / f"{start}@kind-cdef")
        self.folder = self.tmp / "scenario"
        self.folder.mkdir()
        self.calls, self.stopped = [], []
        patches = [mock.patch.object(attended_bekensim.subprocess, "call",
                                     side_effect=lambda command, **how: self.calls.append((command, how["env"])) or 0),
                   mock.patch.object(attended_common, "run_logged",
                                     side_effect=lambda command, log, env: self.calls.append((command, env)) or (0, "")),
                   mock.patch.object(attended_common, "stop", side_effect=lambda *names: self.stopped.append(names))]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def engine(self, **how):
        return MadeUp(self.suite, **how)


class RunTests(EngineTestCase):
    def test_a_fresh_start_is_the_engines_own_then_waited_for_and_made_ready_before_the_tool_runs(self):
        engine = self.engine()
        code, recording = engine.run(61, {"answers": [], "start": "other-fresh"}, self.folder, None,
                                     {"FROM_THE_RUN": "yes"})
        self.assertEqual(engine.did, [("fresh", "other-fresh", "yes"), ("up", "other-fresh"), ("prepare",)])
        self.assertEqual((code, recording), (0, self.tmp / "state-61/work/captures/unattended/attended"))
        self.assertEqual(self.stopped, [("made-up-emu-61", "made-up-emu-61-api")], "no again: stopped after")

    def test_a_fresh_start_that_could_not_be_made_is_the_harnesss_and_runs_nothing(self):
        # Seen possible: a test flash whose build failed, the device started from the one built before.
        engine = self.engine(made=False)
        code, recording = engine.run(61, {"answers": [], "start": "fresh"}, self.folder, None, {})
        self.assertEqual((code, recording), (125, None))
        self.assertEqual(engine.did, [("fresh", "fresh", None)])
        self.assertEqual(self.calls, [], "the tool never run")
        self.assertEqual(self.stopped, [("made-up-emu-61", "made-up-emu-61-api")])
        self.assertIn("HARNESS: the device could not be made afresh as fresh",
                      (self.folder / "harness.log").read_text(encoding="utf-8"))

    def test_a_saved_start_is_copied_in_afresh_and_its_device_started_with_the_runs_environment(self):
        engine = self.engine()
        left = self.tmp / "state-61/left-over"
        left.mkdir(parents=True)
        engine.run(61, {"answers": [], "start": "on-made-up"}, self.folder, None, {"FROM_THE_RUN": "yes"})
        self.assertFalse(left.exists(), "a state left by the last scenario is cleared")
        self.assertEqual((self.tmp / "state-61/flash.bin").read_bytes(), b"saved")
        self.assertEqual(self.stopped[0], ("made-up-emu-61", "made-up-emu-61-api"), "stopped before it is cleared")
        device, env = self.calls[0]
        self.assertEqual(device, ["made-up-emu.sh", "--instance", "61", "device"])
        self.assertEqual((env["FROM_THE_RUN"], env["MADE_UP_CHIP"]), ("yes", "0"))
        self.assertEqual(engine.did, [("up", "on-made-up"), ("prepare",)])

    def test_the_tool_runs_attended_on_the_computer_with_the_runs_environment_and_answers(self):
        self.engine().run(61, {"answers": [{"when": "x", "type": "y", "shows": ["z"]}], "args": ["--firmware", "a"],
                               "command": "readout", "api_down": True},
                          self.folder, None, {"FROM_THE_RUN": "yes"})
        command, env = self.calls[-1]
        self.assertEqual(command[:5], ["made-up-emu.sh", "--instance", "61", "--no-api", "computer"])
        self.assertEqual(command[command.index("--"):], ["--", "--new", "--firmware", "a"])
        self.assertIn("--attended", command)
        self.assertEqual(command[command.index("--command") + 1], "readout")
        self.assertEqual((env["FROM_THE_RUN"], env["MADE_UP_CHIP"]), ("yes", "0"))
        given = json.loads((self.tmp / "state-61/work/captures/answers-given.json").read_text(encoding="utf-8"))
        self.assertEqual(given, [{"when": "x", "type": "y"}], "the judge's keys are not the recorder's")

    def test_a_device_that_never_came_up_is_the_harnesss_and_runs_nothing(self):
        # An ESP8266's device script returns as its container starts: only up() says it came online.
        for start in ("fresh", "on-made-up"):
            with self.subTest(start):
                self.calls.clear(), self.stopped.clear()
                engine = self.engine(came_up=False)
                code = engine.run(61, {"answers": [], "start": start, "again": {"answers": []}}, self.folder, None, {})
                self.assertEqual(code, (125, None))
                self.assertNotIn("prepare", [did[0] for did in engine.did])
                self.assertNotIn("computer", [word for command, _ in self.calls for word in command])
                self.assertEqual(self.stopped[-1], ("made-up-emu-61", "made-up-emu-61-api"), "stopped, again or not")
                self.assertIn("HARNESS: the device did not come up",
                              (self.folder / "harness.log").read_text(encoding="utf-8"))

    def test_a_saved_start_whose_device_script_failed_is_the_harnesss_and_runs_nothing(self):
        failing = mock.patch.object(attended_bekensim.subprocess, "call",
                                    side_effect=lambda command, **how: self.calls.append((command, how["env"])) or 1)
        engine = self.engine()
        with failing:
            code = engine.run(61, {"answers": [], "start": "on-made-up", "again": {"answers": []}}, self.folder,
                              None, {})
        self.assertEqual(code, (125, None))
        self.assertEqual(engine.did, [], "never waited for, nor made ready")
        self.assertEqual([command for command, _ in self.calls], [["made-up-emu.sh", "--instance", "61", "device"]])
        self.assertEqual(self.stopped[-1], ("made-up-emu-61", "made-up-emu-61-api"))
        self.assertIn("HARNESS: the saved device on-made-up could not be started (exit 1)",
                      (self.folder / "harness.log").read_text(encoding="utf-8"))

    def test_a_prep_that_cannot_be_done_runs_no_tool_and_stops_the_device(self):
        engine = self.engine(prepared=False)
        self.assertEqual(engine.run(61, {"answers": [], "again": {"answers": []}}, self.folder, None, {}), (125, None))
        self.assertNotIn("computer", [word for command, _ in self.calls for word in command])
        self.assertEqual(self.stopped, [("made-up-emu-61", "made-up-emu-61-api")])

    def test_the_device_is_left_running_only_for_an_again(self):
        engine = self.engine()
        engine.run(61, {"answers": [], "again": {"answers": []}}, self.folder, None, {})
        self.assertEqual(self.stopped, [])


class AgainTests(EngineTestCase):
    def test_it_runs_on_the_device_as_left_with_no_new_then_stops_it(self):
        with mock.patch.object(attended_common, "docker") as docker:
            self.engine().run_again(61, {"answers": [], "again": {"answers": [], "args": ["--x"]}}, self.folder, None, {})
        docker.assert_not_called()   # the API kept: what it has enough of is as it was
        command, _ = self.calls[-1]
        self.assertEqual(command[command.index("--"):], ["--", "--x"])
        self.assertIn("captures/unattended/attended-again", command)
        self.assertEqual(self.stopped, [("made-up-emu-61", "made-up-emu-61-api")])

    def test_the_api_is_started_again_only_where_what_it_has_enough_of_differs(self):
        with mock.patch.object(attended_common, "docker") as docker:
            self.engine().run_again(61, {"answers": [], "api_enough": True, "again": {"answers": []}},
                                    self.folder, None, {})
        docker.assert_called_once_with("rm", "-f", "made-up-emu-61-api")

    def test_the_device_is_stopped_whatever_happened(self):
        with mock.patch.object(attended_common, "docker", side_effect=emulator_harness.DockerSilent("no answer")), \
                self.assertRaises(emulator_harness.DockerSilent):
            self.engine().run_again(61, {"answers": [], "api_enough": True, "again": {"answers": []}},
                                    self.folder, None, {})
        self.assertEqual(self.stopped, [("made-up-emu-61", "made-up-emu-61-api")])


class WhatItIsTests(EngineTestCase):
    def test_its_device_state_and_saved_starts_are_its_fault_suites(self):
        engine = self.engine()
        self.assertIs(engine.device(None), kinds.SONOFF_S20)
        self.assertEqual(engine.product(None), kinds.SONOFF_S20.example_product_model)
        self.assertEqual(engine.state(7), self.tmp / "state-7")
        self.assertEqual(engine.saved_start("on-made-up", None), "on-made-up@kind-cdef")
        self.assertTrue(engine.API_KEPT_BETWEEN_RUNS)
        self.assertFalse(engine.NEEDS_DEVICE)

    def test_its_own_pieces_are_each_familys(self):
        engine = attended_bekensim.Bekensim(self.suite)
        for name, args in (("fresh", (61, "fresh", io.StringIO(), {})), ("up", (61, {})),
                           ("prepare", (61, {}, io.StringIO()))):
            with self.subTest(name), self.assertRaises(NotImplementedError):
                getattr(engine, name)(*args)


if __name__ == "__main__":
    unittest.main()

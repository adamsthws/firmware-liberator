"""The Beken fault suite: its scenarios, and how it tells a device converted."""

import contextlib
import dataclasses
import io
import itertools
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from functools import partial
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.routes.beken.test_helper import MAC, RECORD_AT, BekenStandIn
from tests.autoflash.test_helper_protocol import serve
from tools.autoflash import names, output, run_record
from tools.autoflash.routes import beken
from tools.autoflash.state import RunState
from tools.beken.emulator import fault_suite
from tests.repo.emulator_fakes import STOPPED_SAID, STOPPED_WHY, containers, gone_beside_its_network, never_stopped
from tools.repo import emulator_harness, emulator_stops, fault_verdicts, saved_starts

# The device's MAC, as its flash would give it: the public dump is not
# fetched where the tests run (device_mac itself: tests/repo/test_saved_starts.py).
_MAC = mock.patch.object(fault_suite, "device_mac", return_value=MAC)


def setUpModule():
    _MAC.start()


def tearDownModule():
    _MAC.stop()


def never_happened(fault, notes):
    """Whether `fault` never happened, by the notes this suite's leave (FIRED_NOTE)."""
    return fault_verdicts.not_fired(fault, None, notes, fault_suite.FIRED_NOTE)


def up(n=3):
    """Instance `n`, its device up as a run of the tool finds it (no Docker asked)."""
    instance = fault_suite.Instance(n)
    instance.starts = containers("a")
    return instance


def happened(*items):
    """A run's events (output.EVENTS) as the tool writes them: (name, fields)."""
    return [{"at": 0.0, "event": name, **fields} for name, fields in items]


def write_events(run_dir, *items):
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / output.EVENTS).write_text("".join(json.dumps(item) + "\n" for item in happened(*items)),
                                         encoding="utf-8")


class ScenarioTests(unittest.TestCase):
    def test_every_direction_and_id_once(self):
        found = fault_suite.scenarios()
        ids = [sc["id"] for sc in found]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual({sc["route"] for sc in found},
                         set(fault_suite.ROUTES) | {"sonoff>readout", "openbeken>readout", fault_suite.READOUT_ALL,
                                                    fault_suite.OWN_BUILD_ROUTE})

    def test_the_steps_that_write_are_also_faulted_early_and_late(self):
        ids = {sc["id"] for sc in fault_suite.scenarios()}
        self.assertIn("sonoff>openbeken:B2@10:deviceoff-1", ids)
        self.assertIn("openbeken>sonoff:O2@90:crash-1", ids)
        self.assertNotIn("sonoff>openbeken:K1@10:deviceoff-1", ids)   # a check step: 40% only

    def test_outages_are_as_long_as_the_espressif_suites(self):
        from tools.espressif.emulator import fault_suite as espressif
        lengths = lambda core: sorted(arg for fault, arg in core if fault == "outage")
        self.assertEqual(lengths(fault_suite.CORE), lengths(espressif.CORE))
        ids = {sc["id"] for sc in fault_suite.scenarios()}
        self.assertIn("sonoff>esphome:N1:outage-180", ids)

    def test_a_routine_run_has_the_outages_only_at_their_shortest_and_longest(self):
        from tools.espressif.emulator import fault_suite as espressif
        self.assertEqual(fault_suite.QUICK_OUTAGES, espressif.QUICK_OUTAGES)
        every = {sc["id"] for sc in fault_suite.scenarios()}
        quick = {sc["id"] for sc in fault_suite.scenarios(quick=True)}
        self.assertEqual(every - quick, {i for i in every if any(i.endswith(f":outage-{s}") for s in (15, 30, 120))
                                         and ">readout:" not in i})
        self.assertIn("sonoff>esphome:N1:outage-5", quick)
        self.assertIn("sonoff>esphome:K2:fallback-150", quick)
        self.assertIn("sonoff>readout:read:outage-30", quick)

    def test_found_says_what_each_fault_found_here_and_kept(self):
        with tempfile.TemporaryDirectory() as directory:
            emulation = Path(directory)
            for folder, row in ((emulation / "beken" / "suite", {"id": "a>b:K2:outage-120", "result": "FAIL"}),
                                (emulation / "kept" / "second" / "beken" / "suite",
                                 {"id": "a>b:K2:outage-5", "result": "PASS"})):
                folder.mkdir(parents=True)
                (folder / "results.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
            with mock.patch.object(fault_suite.folders, "migrate", return_value=[]), \
                    mock.patch.object(fault_suite.folders, "EMU", emulation), \
                    mock.patch.object(fault_suite.folders, "BEKEN", emulation / "beken"), \
                    mock.patch("sys.stdout", io.StringIO()) as out:
                self.assertEqual(fault_suite.main(["found"]), 0)
        self.assertEqual([line.split()[:4] for line in out.getvalue().splitlines()],
                         [["outage-5", "1", "run", "0"], ["outage-120", "1", "run", "1"]])

    def test_list_takes_only_what_it_lists(self):
        with mock.patch.object(fault_suite.folders, "migrate", return_value=[]):
            with mock.patch("sys.stdout", io.StringIO()) as out:
                self.assertEqual(fault_suite.main(["list", "quick"]), 0)
            self.assertEqual(out.getvalue().split(), [sc["id"] for sc in fault_suite.scenarios(quick=True)])
            with mock.patch("sys.stderr", io.StringIO()):
                self.assertEqual(fault_suite.main(["list", "quik"]), 2)

    def test_where_esphome_raises_its_own_network_the_router_stays_off_for_it(self):
        found = {sc["id"] for sc in fault_suite.scenarios() if sc["fault"] == "fallback"}
        self.assertEqual(found, {"installer>esphome:K2:fallback-150", "openbeken>esphome:K2:fallback-150",
                                 "sonoff>esphome:K2:fallback-150"})
        # The installer's own network, timed off its own words as it starts.
        marks, _ = fault_suite.point("N1", 40, "ownnet")
        self.assertEqual(marks[1], {"serial": fault_suite.INSTALLER_STARTS})

    def test_on_a_route_begun_on_the_installer_its_own_network_is_brought_as_n1_begins(self):
        # Its saved device runs the installer already: its start-up line came
        # before the run, and was waited for in vain (NOT-REACHED).
        for route in ("installer>esphome", "installer>openbeken", "installer>sonoff"):
            sc = next(sc for sc in fault_suite.scenarios() if sc["id"] == f"{route}:N1:ownnet-given")
            with self.subTest(route=route):
                self.assertEqual(fault_suite.scenario_point(sc),
                                 ([{"event": "began", "step": "N1"}], [{"event": "done", "step": "N1"}]))
        sc = next(sc for sc in fault_suite.scenarios() if sc["id"] == "sonoff>esphome:N1:ownnet-given")
        self.assertEqual(fault_suite.scenario_point(sc)[0][1], {"serial": fault_suite.INSTALLER_STARTS},
                         "where B2 sends it, as it starts")

    def test_the_installer_given_the_wifi_on_its_own_network_at_every_n1(self):
        found = {sc["id"] for sc in fault_suite.scenarios() if sc["fault"] == "ownnet"}
        self.assertEqual(found, {f"{route}:N1:ownnet-given" for route, steps in fault_suite.ROUTES.items()
                                 if "N1" in steps})
        # Never taken for a pass where the Wi-Fi was never given.
        self.assertTrue(never_happened("ownnet", {}))
        self.assertFalse(never_happened("ownnet", {"wifi_given": True}))

    def test_the_router_comes_back_once_the_run_gives_the_wifi(self):
        calls, events = [], [[], [], [("phase", {"phase": "give-wifi"})]]
        instance = SimpleNamespace(router=calls.append,
                                   last_events=lambda: happened(*(events.pop(0) if events else
                                                                  [("phase", {"phase": "give-wifi"})])))
        notes = {}
        with mock.patch.object(fault_suite.time, "sleep"):
            fault_suite.inject(instance, "ownnet", "given", notes)
        self.assertEqual(calls, ["off", "on"])
        self.assertIs(notes["wifi_given"], True)

    def test_each_of_the_installers_writes_is_cut_before_during_and_after(self):
        found = {sc["id"] for sc in fault_suite.scenarios() if sc.get("write")}
        for route in ("sonoff>esphome", "installer>openbeken", "installer>sonoff"):
            step = next(step for step in fault_suite.ROUTES[route] if step in fault_suite.WRITE_STEPS)
            with self.subTest(route=route):
                self.assertEqual({i for i in found if i.startswith(f"{route}:")}, {
                    f"{route}:{step}thc@before:deviceoff-1", f"{route}:{step}thc@after:deviceoff-1",
                    *(f"{route}:{step}{part}@{when}:deviceoff-1" for part in ("tap", "thd")
                      for when in ("before", "during", "after")),
                    f"{route}:{step}tap@during:crash-1", f"{route}:{step}thd@during:crash-1"})
        self.assertFalse({i for i in found if i.startswith(("openbeken>", "esphome>", "outdated>"))})

    def test_a_write_point_is_its_parts_own_event(self):
        began, done = {"event": "began", "step": "N2"}, [{"event": "done", "step": "N2"}]
        self.assertEqual(fault_suite.write_point("N2", "thc", "before"),
                         ([began, {"event": "phase", "phase": "esphome-erase"}], done))
        self.assertEqual(fault_suite.write_point("N2", "thc", "after"),
                         ([began, {"event": "phase", "phase": "esphome-esphome"}], done))
        self.assertEqual(fault_suite.write_point("N3", "tap", "during")[0][2], {"moved": 50})
        self.assertEqual(fault_suite.write_point("N4", "thd", "during")[0][1:],
                         [{"event": "phase", "phase": "sonoff-sonoff_head"}, {"serial": r"writing 0x286000\+"}])
        self.assertEqual(fault_suite.write_point("N4", "thd", "after")[0][1],
                         {"event": "phase", "phase": "sonoff-restart"})
        sc = {"step": "N2", "write": "tap", "at": "after", "fault": "deviceoff"}
        self.assertEqual(fault_suite.scenario_point(sc), fault_suite.write_point("N2", "tap", "after"))
        self.assertEqual(fault_suite.scenario_point({"step": "N2", "at": 40, "fault": "outage"}),
                         fault_suite.point("N2", 40, "outage"))

    def test_each_step_faulted_is_one_its_route_takes(self):
        for route, steps in fault_suite.ROUTES.items():
            source, target = route.split(">")
            self.assertLessEqual(set(steps), {step for step, _, _ in beken.steps_for(target, source)}, route)


class EndChecksTests(unittest.TestCase):
    """A converted device passes only if the report's end-of-run checks did."""

    def result(self, checks, screen=None, release=None, relay=None, kind=None, outcome=None, said="", kept=None,
               events=(), went=None, stub="ws <- the stub's\n", route="sonoff>openbeken", verdict="PASS",
               fault=("deviceoff", 1), seen=None, starts=None, earlier=(), lost=None, person_error=None,
               serial="the device's own\n"):
        """The scenario's outcome; `kept`, a list given, gets what its folder kept; `lost`, raised by
        its run (EmulatorLost) once it wrote its screen, or a step it takes then, given the device
        and the notes, that must raise it, the device never switched nor waited for; `person_error`,
        met by its person."""
        from unittest import mock
        sc = {"id": f"{route}:B2:deviceoff-1", "route": route, "step": "B2",
              "fault": fault[0], "arg": fault[1], "at": 40}
        relay = relay or ("Switches (meter confirms)" if checks == "True" else "Did not switch")
        log = (f"[10:00:00] === run started, tool version 2.3.0 ===\n[10:00:01]     Relay: {relay}\n"
               f"[10:00:02]     Checks passed: {checks}\n[10:00:02]     Result: Converted\n"
               f"[10:00:03] === run ended ===\n")
        # The device's names, its last the route's firmware's (names.firmware_name).
        ended_as = names.firmware_name(MAC, route.split(">")[1], fault_suite.STATS_DEVICE)

        def step_scenario(instance, sc, target, tool_log, notes):
            if screen is not None:
                tool_log.write_text(screen, encoding="utf-8")   # what the run printed
            if callable(lost):
                lost(instance, notes)
                raise AssertionError("the scenario went on at a device lost")
            if lost is not None:
                raise lost
            return {"verdict": verdict, "runs": 1, **({"route": went} if went else {})}
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp, "work/runs/1/run.log")
            write_events(run.parent, ("run", {}), ("began", {"step": "B2"}), *events)
            run.write_text(log, encoding="utf-8")
            (Path(tmp) / "flash.bin").write_bytes(b"\xff" * 0x400000)
            (Path(tmp) / "serial.log").write_text(serial, encoding="utf-8")
            (Path(tmp) / "stub.log").write_text(stub, encoding="utf-8")
            device = SimpleNamespace(kind=fault_suite.STATS_DEVICE,
                                     # None as the scenario begins: its log is written as its device is made.
                                     stops=mock.Mock(wraps=emulator_stops.Stops(lambda: Path(tmp, "serial.log")),
                                                     begin=mock.Mock()),
                                     starts=starts or containers("a", logs=["DHCPACK(br0) 198.18.62.51 12:34:56:ab:cd:ef openbeken-abcdef\n"]),
                                     reset=lambda start: None, account=lambda sc, folder: None, stop=lambda: None,
                                     start=lambda firmware: True, start_failed=None, runs=lambda: [run],
                                     all_events=lambda: output.events(run.parent),
                                     records=lambda: run.parents[2],
                                   dhcp_names=lambda: seen or ["autoflash-recovery-CDEF", ended_as], mac=lambda: MAC,
                                   networks=lambda: ["autoflash-recovery-CDEF"], sonoffs_networks=frozenset,
                                   last_log=lambda: log, state=Path(tmp),
                                   dhcp_log=lambda: "DHCPACK(br0) 198.18.62.51 12:34:56:ab:cd:ef openbeken-abcdef\n",
                                   last_outcome=lambda since: outcome, run_texts=lambda: [said + log],
                                   stub_said=lambda: (Path(tmp) / "stub.log").read_bytes(),
                                   last_state=lambda: {"inputs": {"device_kind": kind}} if kind else {},
                                   power=mock.Mock(side_effect=AssertionError("switched")),
                                   ready=mock.Mock(side_effect=AssertionError("waited for")))
            device.name_problems = partial(fault_suite.Instance.name_problems, device)
            latest = fault_suite.latest(route.split(">")[1])
            # A person that met `person_error` at once, kept for the scenario's end as its own run keeps one.
            person_run = fault_suite.Person.run if person_error is None else \
                (lambda person: person.silence.watching(mock.Mock(side_effect=person_error)))
            Path(tmp, "results.jsonl").write_text(
                "".join(json.dumps({"id": sc["id"], "verdict": verdict}) + "\n" for verdict in earlier), encoding="utf-8")
            with mock.patch.object(fault_suite, "OUT", Path(tmp)), mock.patch.object(fault_suite, "MemoryWatch"), \
                    mock.patch.object(fault_suite, "RESULTS", Path(tmp, "results.jsonl")), \
                    mock.patch.object(fault_suite, "step_scenario", side_effect=step_scenario), \
                    mock.patch.object(fault_suite, "readout_scenario",
                                      side_effect=lambda instance, sc, tool_log, notes:
                                      step_scenario(instance, sc, "readout", tool_log, notes)), \
                    mock.patch.object(fault_suite, "release_of", return_value=release or latest), \
                    mock.patch.object(fault_suite.Person, "run", person_run):
                outcome = fault_suite.run_scenario(device, sc)
            if kept is not None:
                folder = Path(tmp, f"logs/{route.replace('>', '-')}_B2_deviceoff-1")
                kept.extend(sorted((path.name, path.read_text(encoding="utf-8")) for path in folder.iterdir()
                                   if path.name.startswith(("run-", "dhcp", "serial", "stub"))))
                kept.extend(("evidence", str(path.relative_to(folder))) for path in sorted(folder.rglob("*"))
                            if "evidence" in path.parts and path.is_file())
            return outcome

    def test_a_scenario_whose_emulator_was_started_again_from_outside_is_not_judged_on_the_device(self):
        # As the Espressif suite: the router's DHCP record went with the
        # container, so the names the device asked for are only partly known.
        starts = containers("a", "b")   # seen once started, and again at the end
        outcome = self.result("True", starts=starts, seen=["tasmota-abcdef"])
        self.assertEqual(outcome["verdict"], fault_verdicts.EMULATOR_RESTARTED)
        # What it would have been: the partial record, judged, was BAD-NAME.
        self.assertEqual((outcome["notes"]["emulator_restarted"], outcome["notes"]["verdict_before_restart"]),
                         (True, "BAD-NAME"))
        self.assertEqual(self.result("True", starts=containers("a"))["verdict"], "PASS")
        # Lost again after a rerun: done, and no verdict on the device, so a batch ends.
        outcome = self.result("True", starts=containers("a", "b"), earlier=[fault_verdicts.EMULATOR_RESTARTED])
        self.assertEqual(outcome["verdict"], fault_verdicts.EMULATOR_LOST_AGAIN)
        self.assertEqual(outcome["notes"]["verdict_before_restart"], "PASS")

    def test_a_scenario_whose_emulator_stopped_by_itself_does_not_pass(self):
        # Seen: two of 578 passes, their device started again 5 s later as if switched off and on.
        kept = []
        for fault in (("deviceoff", 1), ("crash", 1)):
            outcome = self.result("True", serial=STOPPED_SAID, fault=fault, kept=kept)
            self.assertEqual(outcome["verdict"], fault_verdicts.EMULATOR_STOPPED)
            self.assertEqual((outcome["notes"]["emulator_stops"], outcome["notes"]["verdict_before_stop"]),
                             ([STOPPED_WHY], "PASS"))
        self.assertIn(STOPPED_WHY, dict(item for item in kept if item[0] == "serial.log")["serial.log"])

    def test_a_scenario_begins_with_no_stop_of_the_one_before_and_keeps_its_own_past_a_new_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            instance = fault_suite.Instance(81)
            instance.state = Path(tmp, "state-81")
            instance.state.mkdir()
            log = instance.state / "serial.log"
            log.write_text(STOPPED_SAID, encoding="utf-8")   # the scenario before's
            instance.stops.begin()
            with mock.patch.object(instance, "stop"):
                instance.reset("sonoff")
                self.assertEqual(instance.stops.look(), [])
                log.write_text(STOPPED_SAID, encoding="utf-8")
                instance.reset("sonoff")
            self.assertFalse(log.exists())
            self.assertEqual(instance.stops.look(), [STOPPED_WHY])

    def test_a_router_log_that_could_not_be_read_is_the_harness_error_in_the_end(self):
        starts = containers("a", "b", logs=[None])
        starts.starting()
        outcome = self.result("True", starts=starts)
        self.assertEqual((outcome["verdict"], outcome["notes"]["dhcp_log_unread"]), ("HARNESS-ERROR", True))

    def test_a_device_switched_to_the_other_firmware_is_judged_on_that(self):
        # cancel-switch: converted to ESPHome, it failed for not ending on OpenBeken.
        outcome = self.result("True", went="sonoff>esphome")
        self.assertEqual(outcome["verdict"], "BAD-NAME")
        self.assertIn("not esphome's", " ".join(outcome["notes"]["bad_names"]))

    def test_each_runs_log_and_events_and_the_routers_dhcp_log_are_kept(self):
        kept = []
        self.result("True", kept=kept)
        self.assertEqual([name for name, _ in kept],
                         ["dhcp.log", "run-1.events.jsonl", "run-1.log", "serial.log", "stub.log"])
        self.assertIn("DHCPACK", kept[0][1])
        self.assertIn('"began"', kept[1][1])
        # The device's serial output and the eWeLink stub's log, as the Espressif suite keeps them.
        self.assertEqual(dict(kept[3:]), {"serial.log": "the device's own\n", "stub.log": "ws <- the stub's\n"})

    def test_a_scenario_ended_at_its_device_lost_keeps_its_logs_and_notes_as_any(self):
        # EmulatorStarts.before_run ended it before a run: judged at its end as any scenario, and
        # keeps what says why the device was lost, as the Espressif suite's does.
        kept = []
        outcome = self.result("True", kept=kept, starts=containers("a", "b"),
                              lost=emulator_harness.EmulatorLost("lost"))
        self.assertEqual(outcome["verdict"], fault_verdicts.EMULATOR_RESTARTED)
        self.assertEqual(outcome["notes"]["verdict_before_restart"], "HARNESS-ERROR")
        self.assertIn("EmulatorLost", outcome["notes"]["error"])
        self.assertEqual([name for name, _ in kept if name != "evidence"],
                         ["dhcp.log", "run-1.events.jsonl", "run-1.log", "serial.log", "stub.log"])
        self.assertIn(("evidence", "evidence/runs/1/run.log"), kept)
        # Its memory watch halted (note()), and its notes and time as any scenario's.
        self.assertLessEqual({"memory", "waits"}, set(outcome["notes"]))
        self.assertIn("seconds", outcome)

    def test_a_device_lost_after_a_failed_run_ends_the_scenario_before_it_is_switched_or_waited_for(self):
        # Seen: a device stopped from outside in its first run was switched off and on, and waited
        # for up to 300 s, before the next run's look found it gone. The look comes first (recover).
        starts = containers("a", emulator_harness.GONE)
        with mock.patch.object(fault_suite, "asked_to_switch", return_value=True):
            outcome = self.result("True", starts=starts,
                                  lost=lambda device, notes: fault_suite.recover(device, "openbeken", notes))
        self.assertEqual(outcome["verdict"], fault_verdicts.EMULATOR_RESTARTED)
        self.assertIn("EmulatorLost", outcome["notes"]["error"])
        self.assertNotIn("power_cycles", outcome["notes"])

    def test_a_scenario_lost_whose_person_failed_too_keeps_its_logs_with_the_persons_error_noted(self):
        # The loss is what the scenario is judged by: its person's own error goes to its notes,
        # as the Espressif suite's, and is not raised over it.
        kept = []
        outcome = self.result("True", kept=kept, starts=containers("a", "b"), lost=emulator_harness.EmulatorLost("lost"),
                              person_error=emulator_harness.DockerSilent("the person's exec hung"))
        self.assertEqual(outcome["verdict"], fault_verdicts.EMULATOR_RESTARTED)
        self.assertIn("the person's exec hung", outcome["notes"]["helper_error"])
        self.assertEqual([name for name, _ in kept if name != "evidence"],
                         ["dhcp.log", "run-1.events.jsonl", "run-1.log", "serial.log", "stub.log"])

    def test_the_explained_waits_its_runs_went_through_are_noted(self):
        # One the starting device's own run waited, before the scenario began, is not.
        waits = [("wait", {"wait": "nothing-asked"}), ("wait", {"wait": "fetch-refused", "at": time.time() + 60})]
        self.assertEqual(self.result("True", events=waits)["notes"]["waits"], ["fetch-refused"])

    def test_a_failure_keeps_its_run_records_whole_as_the_espressif_suites_does(self):
        kept = []
        self.assertEqual(self.result("False", kept=kept)["verdict"], "FAIL-CHECKS")
        self.assertIn(("evidence", "evidence/runs/1/run.log"), kept)
        passed = []
        self.result("True", kept=passed)
        self.assertNotIn("evidence", [name for name, _ in passed])

    def test_the_checks_are_read_from_the_runs_own_outcome_where_it_kept_one(self):
        # Its words in the log do not decide: the run judged its checks itself.
        said = {"result": "converted", "stopped": None,
                "checks": {"answer": "failed", "relay": "did not switch", "meter_confirms": False}}
        outcome = self.result("True", outcome=said)
        self.assertEqual((outcome["verdict"], outcome["notes"]["checks"]),
                         ("FAIL-CHECKS", "Checks passed: Fail; Relay: did not switch"))
        unconfirmed = {**said, "checks": {"answer": "passed", "relay": "switches (meter unchanged)",
                                          "meter_confirms": False}}
        self.assertEqual(self.result("True", outcome=unconfirmed)["verdict"], "FAIL-CHECKS")
        confirmed = {**said, "checks": {"answer": "passed", "relay": "switches (meter confirms)",
                                        "meter_confirms": True}}
        self.assertEqual(self.result("False", outcome=confirmed)["verdict"], "PASS")

    def test_a_run_that_met_an_error_nobody_foresaw_fails_though_the_next_converts(self):
        unforeseen = "[09:59:00] FAILED: something unexpected went wrong: OSError: the device fetched 1 of 2 bytes\n"
        self.assertEqual(self.result("True", said=unforeseen)["verdict"], "FAIL-UNEXPECTED")
        # Its own outcome says it too, whatever its words.
        from unittest import mock
        crashed = [{"at": 1.0, "result": "failed", "stopped": {"step": "J2", "error": "crash"}}]
        with mock.patch.object(fault_suite.fault_verdicts, "run_outcomes", return_value=crashed):
            self.assertEqual(self.result("True")["verdict"], "FAIL-UNEXPECTED")
        stopped = [{"at": 1.0, "result": "failed", "stopped": {"step": "J2", "error": "upload-cut"}}]
        with mock.patch.object(fault_suite.fault_verdicts, "run_outcomes", return_value=stopped):
            self.assertEqual(self.result("True")["verdict"], "PASS", "a stop to act on is no bug")

    def test_a_readouts_names_judged_too(self):
        # At the end of every scenario, as the Espressif suite's: a readout's
        # device by the names it should never have.
        self.assertEqual(self.result("True", route="sonoff>readout", seen=["wlan0"])["verdict"], "PASS")
        outcome = self.result("True", route="sonoff>readout", seen=["wlan0", "OpenBK7238_1234"])
        self.assertEqual(outcome["verdict"], "BAD-NAME")
        self.assertEqual(outcome["notes"]["bad_names"], ["a name it should never have: OpenBK7238_1234"])

    def test_names_kept_whatever_the_outcome_a_failure_standing(self):
        outcome = self.result("True", verdict="FAIL", seen=["wlan0", "OpenBK7238_1234"])
        self.assertEqual(outcome["verdict"], "FAIL")
        self.assertEqual(outcome["notes"]["names"], ["wlan0", "OpenBK7238_1234"])
        self.assertNotIn("bad_names", outcome["notes"])

    def test_a_converted_device_whose_relay_switched_passes(self):
        outcome = self.result("True")
        self.assertEqual(outcome["verdict"], "PASS")
        # Its names and the networks it put out kept with it, as the Espressif suite's.
        self.assertEqual((outcome["notes"]["names"], outcome["notes"]["networks"]),
                         (["autoflash-recovery-CDEF", "openbeken-abcdef"], ["autoflash-recovery-CDEF"]))

    def test_a_stage_s_failed_try_left_on_the_screen_is_its_own_failure(self):
        rule = "=" * 72
        screen = (f"{rule}\nThe screen at the end of the run (100x40):\n{rule}\n"
                  "Stage 6 - Sending OpenBeken - Stopped\nStage 6 - Sending OpenBeken - Complete\n"
                  f"{rule}\nExit code 0 - finished\n")
        outcome = self.result("True", screen)
        self.assertEqual(outcome["verdict"], "FAIL-SCREEN")
        self.assertEqual(len(outcome["notes"]["screen"]), 1)
        clean = screen.replace("Stage 6 - Sending OpenBeken - Stopped\n", "")
        self.assertEqual(self.result("True", clean)["verdict"], "PASS")

    def test_a_converted_device_must_be_on_this_releases_firmware(self):
        self.assertEqual(self.result("True")["verdict"], "PASS")
        outcome = self.result("True", release="1.18.300-1")
        self.assertEqual((outcome["verdict"], outcome["notes"]["release"]), ("FAIL-NOT-LATEST", "openbeken 1.18.300-1"))

    def test_the_devices_release_is_what_its_firmware_says(self):
        from unittest import mock
        device = SimpleNamespace(lease=lambda: "192.0.2.50")
        with mock.patch.object(fault_suite.openbeken, "info", return_value={"build": "Build on ... version 1.18.320-2"}):
            self.assertEqual(fault_suite.release_of(device, "openbeken"), "1.18.320-2")
        ours = {"project_name": fault_suite.kinds.SONOFF_S61.esphome_project, "project_version": "2026.10.0-2"}
        with mock.patch.object(fault_suite.esphome, "api_device_info", return_value=ours):
            self.assertEqual(fault_suite.release_of(device, "esphome"), "2026.10.0-2")
        with mock.patch.object(fault_suite.esphome, "api_device_info", return_value=dict(ours, project_name="x.y")):
            self.assertIsNone(fault_suite.release_of(device, "esphome"))

    def test_one_whose_meter_did_not_confirm_the_switch_failed_its_checks(self):
        """The emulated device's meter measures a load while the relay is on
        (tools/beken/emulator/board.py), so a check that saw no change in it
        did not read it."""
        outcome = self.result("True", relay="Switches (meter unchanged)")
        self.assertEqual(outcome["verdict"], "FAIL-CHECKS")
        self.assertEqual(outcome["notes"]["checks"],
                         "the meter did not confirm the switch; Relay: Switches (meter unchanged); "
                         "Power meter: not said")

    def test_only_a_device_with_a_meter_needs_it_to_confirm_the_switch(self):
        """The Basic Gen5 has no meter: its check says the relay switched with
        the meter unchanged, and passes. The S61's must still confirm it."""
        unchanged = "Switches (meter unchanged)"
        self.assertEqual(self.result("True", relay=unchanged, kind="sonoff-basic-1gs")["verdict"], "PASS")
        self.assertEqual(self.result("True", relay=unchanged, kind="sonoff-s61")["verdict"], "FAIL-CHECKS")

    def test_the_meter_is_demanded_as_the_kind_run_says(self):
        for kind in fault_suite.kinds.EVERY:   # a kind not ready yet too
            for firmware in ("openbeken", "esphome", "sonoff"):
                self.assertEqual(fault_suite.meter_demand({"inputs": {"device_kind": kind.key}}, firmware),
                                 fault_verdicts.meter_demand(kind, firmware), kind.key)
        self.assertEqual(fault_suite.meter_demand({"inputs": {"device_kind": "sonoff-s61"}}, "openbeken"),
                         fault_verdicts.CONFIRMS)
        self.assertIsNone(fault_suite.meter_demand({"inputs": {"device_kind": "sonoff-basic-1gs"}}, "esphome"))
        # A kind not ready yet is known to the run's record all the same: the
        # S20's, with no meter, is not held to the S61's.
        self.assertFalse(fault_suite.kinds.SONOFF_S20.ready)
        self.assertIsNone(fault_suite.meter_demand({"inputs": {"device_kind": "sonoff-s20"}}, "esphome"))
        # A run that stopped before it knew the kind: held to the S61's meter.
        self.assertEqual(fault_suite.meter_demand({}, "esphome"), fault_verdicts.CONFIRMS)
        self.assertEqual(fault_suite.meter_demand({"inputs": {}}, "esphome"), fault_verdicts.CONFIRMS)

    def test_back_on_sonoffs_firmware_its_meter_must_confirm_the_switch_too(self):
        """Read through the stub's eWeLink: the S61's firmware reads 0 W about
        5 s after a switch off since bekensim's Timer 5 counts its period."""
        unchanged = "Switches (meter unchanged)"
        self.assertEqual(self.result("True", relay=unchanged, route="openbeken>sonoff")["verdict"], "FAIL-CHECKS")
        self.assertEqual(self.result("True", route="openbeken>sonoff")["verdict"], "PASS")

    def test_its_tls_handshakes_keep_their_margin_of_the_firmwares_20_s(self):
        def stub(*seconds):
            return "".join(["10:00:00.000 198.18.62.51:1025 -> GET /dispatch/device HTTP/1.1\n",
                            *(f"10:00:0{n}.000 198.18.62.51:{1026 + n} TLS handshake {s} s of the device's time\n"
                              for n, s in enumerate(seconds))])
        outcome = self.result("True", stub=stub(8.7, 9.0))
        self.assertEqual(outcome["verdict"], "PASS")
        self.assertEqual(outcome["notes"]["handshakes"],
                         {"finished": 2, "ended": 0, "clock": "device", "shortest": 8.7, "longest": 9.0})
        self.assertNotIn("handshake_warning", outcome["notes"])
        outcome = self.result("True", stub=stub(13.0))
        self.assertEqual(outcome["verdict"], "PASS")
        self.assertIn("13.0 s", outcome["notes"]["handshake_warning"])
        outcome = self.result("True", stub=stub(18.7))
        self.assertEqual(outcome["verdict"], fault_verdicts.HANDSHAKE_SLOW)
        self.assertIn("18.7 s", outcome["notes"]["handshake_slow"])
        self.assertEqual(self.result("False", stub=stub(18.7))["verdict"], "FAIL-CHECKS", "its own failure first")
        self.assertNotIn("handshakes", self.result("True")["notes"])
        # A suite whose firmware's limit is not known (HANDSHAKES_JUDGED, the ESP8266's) notes them alone.
        with mock.patch.object(fault_suite, "HANDSHAKES_JUDGED", False):
            outcome = self.result("True", stub=stub(18.7))
        self.assertEqual(outcome["verdict"], "PASS")
        self.assertEqual(outcome["notes"]["handshakes"]["shortest"], 18.7)
        self.assertNotIn("handshake_slow", outcome["notes"])

    def test_handshakes_all_ended_slow_name_the_cause_of_a_device_never_online(self):
        def stub(*lines):
            return "".join(["10:00:00.000 198.18.62.51:1025 -> GET /dispatch/device HTTP/1.1\n", *(
                f"10:00:0{n}.000 198.18.62.51:{1026 + n} TLS handshake {line} s of the {clock}'s time\n"
                for n, (line, clock) in enumerate(lines))])
        slow = stub(("ended after 20.3", "device"))
        outcome = self.result("True", stub=slow, verdict="FAIL")
        self.assertEqual(outcome["verdict"], fault_verdicts.HANDSHAKE_SLOW)
        self.assertIn("20.3 s", outcome["notes"]["handshake_slow"])
        self.assertEqual(self.result("True", stub=stub(("ended after 5.0", "device")), verdict="FAIL")["verdict"], "FAIL")
        self.assertEqual(self.result("True", stub=slow, verdict="BRICK")["verdict"], "BRICK", "another class stands")
        # A weak network could have ended them: a plain FAIL, the notes saying why.
        outcome = self.result("True", stub=slow, verdict="FAIL", fault=("weak", 60))
        self.assertEqual(outcome["verdict"], "FAIL")
        self.assertIn("the scenario's weak", outcome["notes"]["handshake_warning"])
        self.assertNotIn("handshake_slow", outcome["notes"])
        # A slow try then a fast one: converted, warned.
        outcome = self.result("True", stub=stub(("ended after 19.0", "device"), ("8.9", "device")))
        self.assertEqual(outcome["verdict"], "PASS")
        self.assertIn("19.0 s", outcome["notes"]["handshake_warning"])
        # Wall-timed: noted, never judged.
        outcome = self.result("True", stub=stub(("25.0", "wall")))
        self.assertEqual(outcome["verdict"], "PASS")
        self.assertIn("wall", outcome["notes"]["handshake_wall"])

    def test_one_whose_checks_failed_is_its_own_failure_saying_what_they_found(self):
        outcome = self.result("False")
        self.assertEqual(outcome["verdict"], "FAIL-CHECKS")
        self.assertEqual(outcome["notes"]["checks"], "Checks passed: False; Relay: Did not switch")


class EarlierAttemptTests(unittest.TestCase):
    def test_a_scenario_run_again_keeps_its_earlier_attempts_logs(self):
        # As the Espressif suite's: a second attempt wrote over the first's.
        from unittest import mock
        sc = {"id": "sonoff>openbeken:B2:deviceoff-1", "route": "sonoff>openbeken", "step": "B2"}
        device = mock.Mock(start=mock.Mock(return_value=False), start_failed=None, stops=never_stopped())   # a device that never starts: back at once
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "OUT", Path(tmp)), \
                mock.patch.object(fault_suite, "MemoryWatch"):
            folder = Path(tmp) / "logs" / "sonoff-openbeken_B2_deviceoff-1"
            for attempt in ("first", "second"):
                fault_suite.run_scenario(device, sc)
                (folder / "tool.log").write_text(attempt, encoding="utf-8")
            self.assertEqual((folder.with_name(folder.name + ".1") / "tool.log").read_text(encoding="utf-8"), "first")
            self.assertEqual((folder / "tool.log").read_text(encoding="utf-8"), "second")


class UpdateScenarioTests(unittest.TestCase):
    def test_each_firmware_built_here_has_an_update_with_its_own_faults(self):
        ids = {sc["id"] for sc in fault_suite.scenarios()}
        for wanted in ("outdated>openbeken:U3:deviceoff-1", "outdated>openbeken:U3@90:crash-1",
                       "outdated>openbeken:U4:outage-30", "outdated>openbeken:apply@50:deviceoff-1",
                       "outdated>esphome:U1:deviceoff-1", "outdated>esphome:U1@10:crash-1",
                       "outdated>esphome:U2:crash-1", "outdated>esphome:apply@90:deviceoff-1"):
            self.assertIn(wanted, ids)

    def test_an_update_starts_from_the_device_saved_for_its_firmware(self):
        self.assertEqual(fault_suite.start_of("outdated>openbeken"), "outdated-openbeken")
        self.assertEqual(fault_suite.start_of("outdated>esphome"), "outdated-esphome")
        self.assertEqual(fault_suite.start_of("esphome>openbeken"), "esphome")


def saved_starts_kept_apart(test: unittest.TestCase) -> None:
    """The suite's saved starts, and the lock a batch or a prep takes on them,
    in a folder of `test`'s own, not this checkout's."""
    tmp = tempfile.TemporaryDirectory()
    test.addCleanup(tmp.cleanup)
    patcher = mock.patch.object(fault_suite, "SAVED", Path(tmp.name))
    patcher.start()
    test.addCleanup(patcher.stop)
    test.addCleanup(lambda: [saved_starts.HELD.pop(path).close() for path in list(saved_starts.HELD)
                             if path.parent == Path(tmp.name)])


class PrepUpdateTests(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(fault_suite.emulator_instances, "running", return_value=set())
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_prep_update_takes_the_first_instance_as_prep_and_batch_do(self):
        with mock.patch.object(fault_suite.folders, "migrate", return_value=[]), \
                mock.patch.object(fault_suite, "prep_update") as made:
            self.assertEqual(fault_suite.main(["prep-update", "--first-instance", "81"]), 0)
            self.assertEqual(fault_suite.main(["prep-update"]), 0)
        self.assertEqual([call.args for call in made.call_args_list], [(81,), (1,)])

    def test_prep_update_refuses_an_instance_in_use_before_it_makes_anything(self):
        with mock.patch.object(fault_suite.emulator_instances, "running", return_value={81}), \
                mock.patch.object(fault_suite.folders, "clear") as cleared, \
                mock.patch.object(fault_suite.subprocess, "run") as ran:
            with self.assertRaises(SystemExit) as refused:
                fault_suite.prep_update(81)
        self.assertIn("--first-instance 1", str(refused.exception))
        cleared.assert_not_called()
        ran.assert_not_called()

    def prep_update(self, run=None, code=0, mac=MAC, only=None):
        """prep_update(81) in a tree of its own, with what it runs stood in for: `run`, for the
        commands outside the crew (git, tar, docker), and the earlier release's prep, which the
        crew runs, ending with `code` (or raising it). The crew, with what prep_update raised
        (`raised`) and the trees it cleared (`trees`)."""
        with tempfile.TemporaryDirectory() as tmp:
            crew = mock.MagicMock()
            if isinstance(code, BaseException):
                crew.run_group.side_effect = code
            else:
                crew.run_group.return_value = code
            crew.defer_if_cut_off.return_value = False
            trees = []
            real_clear = fault_suite.folders.clear
            with mock.patch.object(fault_suite.subprocess, "run",
                                   side_effect=run or (lambda command, **options: SimpleNamespace(stdout=b"", returncode=0))), \
                    mock.patch.object(fault_suite.folders, "LEGACY", Path(tmp, "legacy")), \
                    mock.patch.object(fault_suite.folders, "clear", side_effect=lambda tree: trees.append(tree) or real_clear(tree)), \
                    mock.patch.object(fault_suite, "SAVED", Path(tmp, "saved")), mock.patch.object(fault_suite, "OUT", Path(tmp, "suite")), \
                    mock.patch.object(fault_suite, "device_mac", return_value=mac), \
                    mock.patch.object(fault_suite, "earlier_on"), mock.patch.object(fault_suite.saved_starts, "replace"), \
                    mock.patch.object(fault_suite.shutil, "copytree"), mock.patch.object(fault_suite, "print", create=True), \
                    mock.patch.object(fault_suite.time, "sleep"):
                try:
                    fault_suite.prep_update(81, crew=crew, only=only)
                    crew.raised = None
                except SystemExit as exc:
                    crew.raised = exc
            crew.trees = trees
        return crew

    def test_the_earlier_releases_prep_never_moves_the_shared_image_tag(self):
        # Seen: left to its default, that release's bk-emu.sh tagged the shared
        # autoflash-beken-emu as its own older image, under every other suite.
        with mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_IMAGE": "autoflash-beken-emu"}):
            crew = self.prep_update()
        crew.run_group.assert_called_once()
        self.assertEqual(crew.run_group.call_args.args[0][-1:], ["prep"])
        image = crew.run_group.call_args.kwargs["env"]["AUTOFLASH_BEKEN_IMAGE"]
        self.assertEqual(image, f"autoflash-beken-emu-{fault_suite.EARLIER_RELEASE}")
        self.assertNotEqual(image.split(":")[0], "autoflash-beken-emu")

    def test_the_earlier_releases_prep_is_the_batchs_to_stop_and_never_runs_for_ever(self):
        # It ran outside the batch's crew, with no limit: told to stop, the batch left it and its emulator running.
        containers = [name.format(n=81) for name in fault_suite.EARLIER_CONTAINERS]
        for code in (0, 1):
            with self.subTest(code=code):
                crew = self.prep_update(code=code)
                self.assertEqual(crew.run_group.call_args.args[1], fault_suite.EARLIER_PREP_LIMIT)
                crew.register.assert_called_once_with(*containers)
                crew.stop_containers.assert_called_once_with(*containers)   # after it, whatever it did
                crew.guard.assert_called_once_with()
                self.assertEqual(crew.raised is not None, bool(code))
        over = fault_suite.process_group.OverLimit(["prep"], fault_suite.EARLIER_PREP_LIMIT, True)
        self.assertRegex(str(self.prep_update(code=over).raised), "did not finish.*over its limit")

    def test_two_devices_prep_updates_each_have_a_tree_of_their_own(self):
        # One tree for every device: two side by side cleared each other's earlier release mid-run.
        trees = [{tree.relative_to(tree.parent.parent) for tree in self.prep_update(mac=mac).trees}
                 for mac in (MAC, "12:34:56:ab:cd:01")]
        for found in trees:
            self.assertEqual(len(found), 1)   # cleared before and after, the same one
        self.assertNotEqual(trees[0], trees[1])

    def docker_network(self, attached, prep_fails=False):
        """prep_update(81), docker stubbed: the earlier release's network
        there with `attached` containers at each look (None: not there). The
        docker commands run on networks, and whether prep_update raised."""
        looks = list(attached)
        networks = []

        def run(command, **options):
            if command[:2] == ["docker", "network"]:
                networks.append(command)
                if command[2] == "inspect":
                    now = looks.pop(0) if len(looks) > 1 else looks[0]
                    return SimpleNamespace(stdout="" if now is None else f"{now}\n",
                                           returncode=1 if now is None else 0)
                return SimpleNamespace(stdout="", returncode=0)
            return SimpleNamespace(stdout=b"", returncode=0)
        crew = self.prep_update(run, code=1 if prep_fails else 0)
        return networks, crew.raised is not None

    def test_the_earlier_releases_network_is_removed_once_nothing_is_on_it(self):
        # Seen twice on a test machine: v2.3.0's prep left autoflash-beken-81 behind.
        removed = ["docker", "network", "rm", "autoflash-beken-81"]
        networks, _ = self.docker_network([0])
        self.assertEqual(networks[-1], removed)
        self.assertTrue(all(command[-1] == "autoflash-beken-81" for command in networks))   # by its exact name
        # Its containers still going a moment: removed once they are gone.
        networks, _ = self.docker_network([2, 1, 0])
        self.assertEqual((networks[-1], len(networks)), (removed, 4))
        # Even where its prep failed.
        networks, raised = self.docker_network([0], prep_fails=True)
        self.assertEqual((networks[-1], raised), (removed, True))

    def test_the_earlier_releases_network_in_use_or_gone_is_left_alone(self):
        for attached in ([1], [None]):
            networks, _ = self.docker_network(attached)
            self.assertTrue(networks, attached)
            self.assertFalse([command for command in networks if command[2] == "rm"], attached)

    def test_the_earlier_releases_prep_runs_on_the_instance_given(self):
        # That release's prep, as it chooses its instance (EARLIER_PREP_INSTANCE).
        with tempfile.TemporaryDirectory() as tmp:
            suite = Path(tmp, "fault_suite.py")
            suite.write_text(f"def prep():\n    {fault_suite.EARLIER_PREP_INSTANCE}\n", encoding="utf-8")
            fault_suite.earlier_on(suite, 81)
            self.assertEqual(suite.read_text(encoding="utf-8"), "def prep():\n    instance = Instance(81)\n")
            # Not as expected: refused, never run on instance 1 beside another's.
            with self.assertRaises(SystemExit):
                fault_suite.earlier_on(suite, 82)


class SavedStartsTests(unittest.TestCase):
    """The starting devices a batch needs are made before it runs (saved_starts.ensure)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.saved = Path(tmp.name)
        for patch in (mock.patch.object(fault_suite, "SAVED", self.saved),
                      mock.patch.object(fault_suite.emulator_instances, "running", return_value=set()),
                      mock.patch.object(fault_suite, "dump_absent", return_value=None),
                      mock.patch.object(saved_starts, "POLL", 0.01), mock.patch("builtins.print")):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(lambda: [saved_starts.HELD.pop(path).close() for path in list(saved_starts.HELD)])
        self.addCleanup(saved_starts.LOCKED.clear)
        self.made = []
        self.only = []

    def route_rows(self, *routes):
        return [{"id": f"{route}:U1:deviceoff-1", "route": route, "step": "U1", "fault": "deviceoff", "arg": 1,
                 "at": 40} for route in routes]

    def make(self, start):
        folder = fault_suite.saved(start)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "flash.bin").write_bytes(b"\0")
        recipe = fault_suite.recipe_of(start)
        if recipe is not None:
            saved_starts.write_recipe(folder, recipe)

    def makers(self):
        def prep(first=1, slot=None, crew=None, only=None, count=1):
            self.made.append(("prep", first, slot))
            self.only.append(only)
            for start in ("installer", "openbeken", "esphome"):
                self.make(start)

        def prep_update(first=1, slot=None, crew=None, only=None):
            self.made.append(("prep-update", first, slot))
            self.only.append(only)
            for start in ("outdated-openbeken", "outdated-esphome"):
                self.make(start)
        return mock.patch.multiple(fault_suite, prep=prep, prep_update=prep_update, prep_crew=mock.DEFAULT)

    def test_every_route_begins_from_a_start_a_command_makes_or_from_sonoffs_firmware(self):
        for sc in fault_suite.scenarios():
            start = fault_suite.start_of(sc["route"])
            self.assertTrue(start == "sonoff" or start in fault_suite.STARTS, sc["id"])
        self.assertEqual(set(fault_suite.STARTS.values()), {"prep", "prep-update"})

    def test_a_scenario_needs_the_start_of_its_route_and_the_command_that_makes_it(self):
        todo = self.route_rows("outdated>esphome", "esphome>openbeken", "sonoff>esphome", "outdated>esphome")
        self.assertEqual(fault_suite.needed_starts(todo), {"esphome": "prep", "outdated-esphome": "prep-update"})
        self.assertEqual(fault_suite.needed_starts(self.route_rows("sonoff>openbeken")), {})

    def test_a_tree_with_no_starts_has_them_made_in_the_commands_order_before_a_scenario_runs(self):
        rows = self.route_rows("outdated>esphome", "installer>esphome")
        with self.makers(), mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fault_suite, "Instance"), mock.patch.object(fault_suite, "record"), \
                mock.patch.object(fault_suite, "run_scenario",
                                  side_effect=lambda instance, sc: self.made.append(("ran", sc["id"], None)) or {"verdict": "PASS"}), \
                mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                mock.patch.object(fault_suite.cpu_load, "wait_for_room"), \
                mock.patch.object(fault_suite.emulator_stats, "fault_run"), \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": "1"}), \
                mock.patch("builtins.print") as said:
            fault_suite.batch(first=81)
        made = [step for step in self.made if step[0] != "ran"]
        self.assertEqual([step[0] for step in made], ["prep", "prep-update"])
        # On the batch's first instance, with the slot a batch's makers take: released as they end.
        self.assertEqual([step[1] for step in made], [81, 81])
        for step in made:
            self.assertIs(step[2], saved_starts.admitted)   # a bounded wait for room
        self.assertEqual([step[0] for step in self.made], ["prep", "prep-update", "ran", "ran"],
                         "made before any scenario ran")
        self.assertTrue(any("making prep's saved starts" in str(call.args[0]) for call in said.call_args_list if call.args))

    def test_no_prep_refuses_with_the_command_and_no_scenario_runs(self):
        self.make("installer")
        rows = self.route_rows("outdated>esphome")
        with self.makers(), mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fault_suite, "Instance") as instance, mock.patch.object(fault_suite, "record") as recorded, \
                mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                self.assertRaises(SystemExit) as refused:
            fault_suite.batch(prep_missing=False)
        self.assertIn("outdated-esphome@", str(refused.exception))
        self.assertIn("tools/beken/emulator/fault_suite.py prep-update", str(refused.exception))
        self.assertEqual(self.made, [])
        instance.assert_not_called()
        recorded.assert_not_called()

    def test_no_prep_and_check_look_at_no_flash_and_fetch_nothing_where_the_dump_is_not_here(self):
        rows = self.route_rows("esphome>openbeken", "outdated>esphome")
        with mock.patch.object(fault_suite, "dump_absent", return_value="no dump here"), \
                mock.patch.object(fault_suite, "device_mac", side_effect=AssertionError("looked at the flash")), \
                mock.patch.object(fault_suite.subprocess, "run", side_effect=AssertionError("fetched")):
            with self.assertRaisesRegex(SystemExit, r"esphome \(no dump here\), outdated-esphome \(no dump here\).*"
                                                    r"prep; .*prep-update"):
                saved_starts.ensure(fault_suite.needs(81), rows, build=False)
            with mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                    self.assertRaisesRegex(SystemExit, "no dump here"):
                fault_suite.starts(None, 81, again=False, check=True)

    def test_where_the_dump_is_not_here_and_cannot_be_fetched_the_making_is_refused_at_once(self):
        rows = self.route_rows("esphome>openbeken")
        with mock.patch.object(fault_suite, "dump_absent", return_value="no dump here"), \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_EMU_NO_CLOUD": "1"}), self.makers(), \
                self.assertRaisesRegex(SystemExit, r"esphome cannot be made on this computer: the public dump is "
                                                   r"fetched from GitHub.*NO_CLOUD=1.*fault_suite.py prep\."):
            saved_starts.ensure(fault_suite.needs(81), rows)
        self.assertEqual(self.made, [])

    def test_a_prep_on_its_own_takes_the_lock_on_the_starts_as_a_batchs_makers_do(self):
        import ast
        tree = ast.parse(Path(fault_suite.__file__).read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.FunctionDef) and node.name in ("prep", "prep_update"):
                with self.subTest(node.name):
                    calls = [ast.unparse(call.func) for call in ast.walk(node) if isinstance(call, ast.Call)]
                    self.assertIn("making_lock", calls)
        with mock.patch.object(fault_suite.saved_starts, "exclusive") as lock:
            fault_suite.making_lock()
        lock.assert_called_once_with(self.saved, saved_starts.device(fault_suite.STATS_DEVICE, MAC))

    def test_the_makers_of_one_command_share_one_crew_and_so_one_stopper(self):
        crews, given = [], []
        with mock.patch.object(fault_suite, "prep_crew", side_effect=lambda: crews.append(object()) or crews[-1]), \
                mock.patch.object(fault_suite, "prep", side_effect=lambda n, slot, crew, only, count: given.append(crew)), \
                mock.patch.object(fault_suite, "prep_update", side_effect=lambda n, slot, crew, only: given.append(crew)):
            needs = fault_suite.needs(81)
            needs.makers["prep"](set())
            needs.makers["prep-update"](set())
        self.assertEqual(len(crews), 1)
        self.assertEqual(given, [crews[0], crews[0]])

    def test_a_maker_is_given_the_names_it_is_to_make_only_so_a_ready_start_is_not_lost_to_it(self):
        self.make("installer")
        self.make("openbeken")
        rows = self.route_rows("outdated>esphome", "installer>esphome", "openbeken>esphome", "esphome>openbeken")
        with self.makers():
            saved_starts.ensure(fault_suite.needs(81), rows)
        self.assertEqual(self.only, [{"esphome"}, {"outdated-esphome"}])

    def test_save_puts_the_device_in_place_whole_where_wanted_and_leaves_a_ready_start_when_it_fails(self):
        instance = SimpleNamespace(state=self.saved / "state", stop=lambda: None, stops=never_stopped())
        instance.state.mkdir()
        (instance.state / "flash.bin").write_bytes(b"new")
        self.make("esphome")
        fault_suite.save(instance, "esphome", only={"openbeken"})   # not wanted: untouched
        self.assertEqual((fault_suite.saved("esphome") / "flash.bin").read_bytes(), b"\0")
        with mock.patch.object(fault_suite.shutil, "copytree", side_effect=OSError("disk full")), \
                self.assertRaises(OSError):
            fault_suite.save(instance, "esphome")
        self.assertEqual((fault_suite.saved("esphome") / "flash.bin").read_bytes(), b"\0")
        fault_suite.save(instance, "esphome")
        self.assertEqual((fault_suite.saved("esphome") / "flash.bin").read_bytes(), b"new")
        self.assertIsNone(fault_suite.start_problem("esphome"))

    def test_a_start_whose_emulator_stopped_by_itself_as_it_was_made_is_not_saved(self):
        self.make("esphome")
        state = self.saved / "state"
        state.mkdir()
        (state / "serial.log").write_text(STOPPED_SAID, encoding="utf-8")
        instance = SimpleNamespace(state=state, stop=lambda: None,
                                   stops=emulator_stops.Stops(lambda: state / "serial.log"))
        with self.assertRaisesRegex(SystemExit, "stopped by itself as the start esphome was made: .*0x40101d7e"):
            fault_suite.save(instance, "esphome")
        self.assertEqual((fault_suite.saved("esphome") / "flash.bin").read_bytes(), b"\0", "the one before left")

    def test_a_start_made_with_other_firmware_is_made_again_and_one_with_the_pins_is_not(self):
        for start in ("installer", "openbeken", "esphome", "outdated-openbeken", "outdated-esphome"):
            self.make(start)
        rows = self.route_rows("esphome>openbeken", "outdated>esphome")
        self.assertEqual(fault_suite.start_problem("esphome"), None)
        with self.makers():
            saved_starts.ensure(fault_suite.needs(81), rows)
            self.assertEqual(self.made, [])
            # The pin moved since: the converted start holds the earlier one.
            pinned = fault_suite.latest
            with mock.patch.object(fault_suite, "latest",
                                   lambda firmware: "0.0.0-made-up" if firmware == "esphome" else pinned(firmware)):
                self.assertRegex(fault_suite.start_problem("esphome"), "other firmware")
                saved_starts.ensure(fault_suite.needs(81), rows)
            self.assertEqual([step[0] for step in self.made], ["prep"])
            # The earlier release moved: the update's start was made by another.
            with mock.patch.object(fault_suite, "EARLIER_RELEASE", "v0.0.1"):
                saved_starts.ensure(fault_suite.needs(81), rows)
            self.assertEqual([step[0] for step in self.made], ["prep", "prep", "prep-update"])

    def test_a_share_claims_no_more_instances_than_the_chains_it_runs(self):
        """`starts --only` claims one instance a chain of PREP_CHAINS that makes a start it asks for; prep,
        given more, takes no more than its chains."""
        for only, count in (([], 2), (["openbeken"], 1), (["installer", "esphome"], 2), (["outdated-esphome"], 1)):
            with self.subTest(only=only), mock.patch.object(fault_suite.emulator_cap, "take",
                                                            return_value=range(81, 83)) as take, \
                    mock.patch.object(saved_starts, "starts"), mock.patch.object(fault_suite, "needs") as needs, \
                    mock.patch.dict(fault_suite.os.environ, {fault_suite.WORKERS: "8"}):
                fault_suite.starts(None, 81, False, False, only=only)
            self.assertEqual(take.call_args.args, ("beken", 81, count))
            self.assertEqual(needs.call_args.kwargs["count"], count)
        taken = []
        with mock.patch.object(fault_suite.emulator_cap, "take",
                               side_effect=lambda family, first, count: taken.append(count) or range(first, first + count)), \
                mock.patch.object(fault_suite, "making_lock", return_value=contextlib.nullcontext()), \
                mock.patch.object(saved_starts, "make_chains"), mock.patch.object(fault_suite, "OUT", self.saved), \
                mock.patch.object(fault_suite.prune_captures, "suggest"):
            fault_suite.prep(81, crew=mock.Mock(guard=contextlib.nullcontext), only={"openbeken"}, count=8)
        self.assertEqual(taken, [1])

    def test_a_copy_from_another_tree_is_looked_at_where_it_is_checked(self):
        """saved_starts.read checks a copy beside its place, before it takes it (saved_starts.at)."""
        self.make("esphome")
        copy = fault_suite.saved("esphome").with_name("copy")
        copy.mkdir()
        saved_starts.write_recipe(copy, {"esphome": "0.0.0-made-up"})
        with saved_starts.looking_at({fault_suite.saved("esphome"): copy}):
            self.assertRegex(fault_suite.start_problem("esphome"), "other firmware")
        self.assertIsNone(fault_suite.start_problem("esphome"))

    def test_a_start_with_no_record_of_its_firmware_is_made_again(self):
        self.make("esphome")
        (fault_suite.saved("esphome") / saved_starts.RECIPE_FILE).unlink()
        self.assertRegex(fault_suite.start_problem("esphome"), "no record")

    def test_the_start_on_the_installer_is_made_again_when_the_helpers_pin_moves(self):
        # It recorded nothing, so a scenario from it ran the helper as it was and passed.
        self.make("installer")
        self.assertIsNone(fault_suite.start_problem("installer"))
        pinned = fault_suite.beken_images.PINS[fault_suite.DEVICE.chip]["bridge"]
        with mock.patch.dict(fault_suite.beken_images.PINS[fault_suite.DEVICE.chip],
                             {"bridge": {**pinned, "version": "0.0.0-made-up"}}):
            self.assertRegex(fault_suite.start_problem("installer"), "other firmware")

    def test_starts_check_says_what_is_not_ready_and_makes_nothing(self):
        rows = self.route_rows("outdated>openbeken", "esphome>openbeken")
        with self.makers(), mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                self.assertRaisesRegex(SystemExit, "esphome@.*outdated-openbeken@"), \
                mock.patch.object(fault_suite, "device_mac", return_value=MAC):
            fault_suite.starts(None, 81, again=False, check=True)
        self.assertEqual(self.made, [])

    def test_starts_makes_those_a_file_needs_and_again_makes_every_one_anew(self):
        rows = self.route_rows("outdated>openbeken", "esphome>openbeken")
        ids = self.saved / "ids.txt"
        ids.write_text(rows[0]["id"] + "\n", encoding="utf-8")
        with self.makers(), mock.patch.object(fault_suite, "scenarios", return_value=rows):
            fault_suite.starts(str(ids), 81, again=False, check=False)
            self.assertEqual([step[0] for step in self.made], ["prep-update"])
            fault_suite.starts(None, 81, again=False, check=False)
            self.assertEqual([step[0] for step in self.made], ["prep-update", "prep"])
            fault_suite.starts(None, 81, again=True, check=False)
        self.assertEqual([step[0] for step in self.made], ["prep-update", "prep", "prep", "prep-update"])

    def test_the_commands_take_the_options(self):
        with mock.patch.object(fault_suite.folders, "migrate", return_value=[]), \
                mock.patch.object(fault_suite, "batch") as batch, mock.patch.object(fault_suite, "starts") as starts, \
                mock.patch.object(fault_suite, "all_passed", return_value=True):
            fault_suite.main(["batch", "--no-prep", "--first-instance", "81"])
            fault_suite.main(["starts", "ids", "--again", "--check"])
        batch.assert_called_once_with(None, 81, False)
        starts.assert_called_once_with("ids", 1, True, True, only=[], groups=False, pack=None, unpack=None)


class StatusTests(unittest.TestCase):
    def test_status_reads_the_results_given_as_the_espressif_suite_does(self):
        with mock.patch.object(fault_suite.folders, "migrate", return_value=[]), \
                mock.patch.object(fault_suite.fault_status, "main", return_value=0) as status:
            self.assertEqual(fault_suite.main(["status", "two/suite", "--ids", "beken.txt"]), 0)
        argv, every, root, _ = status.call_args.args
        self.assertEqual((argv, root), (["two/suite", "--ids", "beken.txt"], fault_suite.folders.BEKEN))
        self.assertEqual([sc["id"] for sc in every], [sc["id"] for sc in fault_suite.scenarios()])


class BatchResultTests(unittest.TestCase):
    def setUp(self):
        # No other run's emulators here, whatever this computer runs.
        patcher = mock.patch.object(fault_suite.emulator_instances, "running", return_value=set())
        patcher.start()
        self.addCleanup(patcher.stop)
        saved_starts_kept_apart(self)
        # Not a SIGTERM handler for the test run itself.
        self.stop_on_signals_patch = mock.patch.object(fault_suite.batch_workers.Workers, "stop_on_signals")
        self.stop_on_signals = self.stop_on_signals_patch.start()
        self.addCleanup(self.stop_on_signals_patch.stop)

    def told_to_stop(self, doing):
        """What `doing` (a call of the suite's, as a TERM arrives in the middle of it) did: the order
        of what was stopped, what was reported and the exit, under the real stopper."""
        import signal
        self.stop_on_signals_patch.stop()
        handlers, events = [], []
        patches = [mock.patch.object(fault_suite.batch_workers.signal, "signal",
                                     side_effect=lambda number, handler: handlers.append(handler)),
                   mock.patch.object(fault_suite.batch_workers.os, "_exit",
                                     side_effect=lambda status: events.append(("exit", status))),
                   mock.patch.object(fault_suite.batch_workers, "SETTLE", 0.05),
                   mock.patch.object(fault_suite.emulator_harness, "stop",
                                     side_effect=lambda *names, **_: events.append(("stop", names)) or True)]
        for patcher in patches:
            patcher.start()
            self.addCleanup(patcher.stop)

        def term():
            handlers[0](signal.SIGTERM, None)
        doing(term, lambda what: events.append((what,)))
        return events

    def test_a_batch_told_to_stop_ends_the_containers_it_has_started_and_gives_them_to_its_instances(self):
        rows = [{"id": "a", "route": "sonoff>openbeken", "step": "B2", "fault": "deviceoff", "arg": 1}]
        with mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fault_suite, "Instance") as instance, mock.patch.object(fault_suite, "record"), \
                mock.patch.object(fault_suite, "run_scenario", return_value={"verdict": "PASS"}), \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": "2"}), \
                mock.patch.object(fault_suite.cpu_load.os, "cpu_count", return_value=8), \
                mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                mock.patch.object(fault_suite.cpu_load, "wait_for_room"), mock.patch("builtins.print"), \
                tempfile.TemporaryDirectory() as out, mock.patch.object(fault_suite, "OUT", Path(out)), \
                mock.patch.object(fault_suite.emulator_cap, "take", return_value=[81, 82]), \
                mock.patch.object(fault_suite.emulator_stats, "began"), mock.patch.object(fault_suite.emulator_stats, "fault_run"), \
                mock.patch.object(fault_suite.emulator_stats, "send", return_value=""):   # nothing real: no claim, no stats
            instance.return_value.state = Path(out)
            fault_suite.batch(first=81)
        self.stop_on_signals.assert_called_once_with()   # the harness's stop and grace, its own defaults
        crews = {call.args[1] for call in instance.call_args_list}
        self.assertEqual(len(crews), 1, "one batch, one registry")

    def one_scenario(self, run_scenario, cut_off=False, finish=None, send=lambda *a: "", admission=None,
                     stops=False, stop=None):
        """A batch of one scenario on one emulator, as `run_scenario` goes: what
        it recorded and printed."""
        rows = [{"id": "a", "route": "sonoff>openbeken", "step": "B2", "fault": "deviceoff", "arg": 1}]
        crews = []
        real = fault_suite.batch_workers.Workers

        def workers(*args, **kwargs):
            crew = real(*args, **kwargs)
            if cut_off:
                crew.terminated.set()
            crews.append(crew)
            return crew
        with mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fault_suite, "Instance") as instance, mock.patch.object(fault_suite, "record") as record, \
                mock.patch.object(fault_suite, "run_scenario", side_effect=run_scenario), \
                mock.patch.object(fault_suite.batch_workers, "Workers", workers), \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": "1"}), \
                mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                mock.patch.object(fault_suite.cpu_load, "wait_for_room"), mock.patch("builtins.print") as printed, \
                tempfile.TemporaryDirectory() as out, mock.patch.object(fault_suite, "OUT", Path(out)), \
                mock.patch.object(fault_suite.emulator_cap, "take", return_value=[81]), \
                mock.patch.object(fault_suite.emulator_cap, "admitted", side_effect=admission) if admission else \
                contextlib.nullcontext(), \
                mock.patch.object(fault_suite.emulator_stats, "began"), mock.patch.object(fault_suite.emulator_stats, "fault_run"), \
                mock.patch.object(fault_suite.emulator_stats, "send", side_effect=send):   # nothing real: no claim, no stats
            instance.return_value.finish.side_effect = finish
            instance.return_value.stop.side_effect = stop
            instance.return_value.state = Path(out)
            instance.return_value.stops = never_stopped()
            instance.return_value.starts = containers("a")
            instance.return_value.starts.seen()   # its emulator as it ran: nothing outside
            if stops:   # a batch that stopped before its end exits non-zero, saying why
                with self.assertRaises(SystemExit) as self.ended:
                    fault_suite.batch(first=81)
            else:
                fault_suite.batch(first=81)
        return record, printed

    def test_a_scenario_whose_last_emulator_could_not_be_stopped_is_a_harness_error_not_an_error(self):
        silent = fault_suite.emulator_harness.DockerSilent("Docker did not answer stopping x")
        record, _ = self.one_scenario(silent)
        self.assertEqual(record.call_args.args[1]["verdict"], "HARNESS-ERROR")

    def test_a_helpers_error_that_is_no_exception_is_one_row_not_a_worker_that_died(self):
        silence = fault_suite.emulator_harness.Silence()
        silence.watching(lambda: (_ for _ in ()).throw(SystemExit(3)))
        with self.assertRaises(RuntimeError) as kept:
            silence.raise_if()
        record, printed = self.one_scenario(kept.exception)
        self.assertEqual(record.call_count, 1)
        self.assertEqual(record.call_args.args[1]["verdict"], "ERROR")
        self.assertFalse(any("a worker died" in str(call.args) for call in printed.call_args_list))

    def test_docker_silent_as_a_slot_is_waited_for_is_a_harness_error_row_and_the_batch_stops_saying_why(self):
        silent = fault_suite.emulator_harness.DockerSilent("Docker has not answered for 10 minutes")
        run = mock.Mock()
        record, printed = self.one_scenario(run, admission=silent, stops=True)
        self.assertIn("Docker has not answered for 10 minutes", str(self.ended.exception))
        run.assert_not_called()
        self.assertEqual(record.call_count, 1)
        self.assertEqual(record.call_args.args[1]["verdict"], "HARNESS-ERROR")
        self.assertIn("no slot was taken", record.call_args.args[1]["notes"]["admission"])
        said = " ".join(str(call.args) for call in printed.call_args_list)
        self.assertIn("batch: stopping - Docker has not answered for 10 minutes", said)

    def test_a_scenario_cut_off_by_the_batch_being_told_to_stop_is_not_recorded(self):
        record, printed = self.one_scenario(OSError("its emulator was stopped under it"), cut_off=True)
        record.assert_not_called()
        self.assertFalse(any("ERROR" in str(call.args) for call in printed.call_args_list))

    def test_an_emulator_that_cannot_be_stopped_at_the_end_is_said_and_never_kills_the_worker(self):
        silent = fault_suite.emulator_harness.DockerSilent("Docker did not answer stopping x")
        record, printed = self.one_scenario([{"verdict": "PASS"}], finish=silent)
        self.assertEqual(record.call_args.args[1]["verdict"], "PASS")
        self.assertTrue(any("did not answer stopping" in str(call.args) for call in printed.call_args_list))

    def test_a_device_that_cannot_be_stopped_inside_its_slot_stops_the_batch_but_keeps_the_result(self):
        # Its slot is not a free one: the device may be up, and the next scenario on the instance
        # would collide with it.
        silent = fault_suite.emulator_harness.DockerSilent("a-1 still there after a stop")
        record, printed = self.one_scenario([{"verdict": "PASS"}], stop=silent, stops=True)
        self.assertEqual(record.call_args.args[1]["verdict"], "PASS")
        self.assertIn("its emulator could not be stopped", str(self.ended.exception))
        self.assertIn("a-1 still there after a stop", str(self.ended.exception))
        self.assertTrue(any("batch: stopping - instance 81: its emulator could not be stopped (a-1 still there" in str(call.args)
                            for call in printed.call_args_list))

    def test_stats_that_cannot_be_sent_are_said_and_the_batch_still_ends(self):
        def fails(*args):
            raise OSError("no network")
        record, printed = self.one_scenario([{"verdict": "PASS"}], send=fails)
        self.assertEqual(record.call_args.args[1]["verdict"], "PASS")
        self.assertTrue(any("clean-up failed" in str(call.args) for call in printed.call_args_list))

    def test_a_batch_told_to_stop_while_it_sends_its_stats_returns_only_after_the_stopper_has_exited(self):
        import signal
        rows = [{"id": "a", "route": "sonoff>openbeken", "step": "B2", "fault": "deviceoff", "arg": 1}]

        def doing(term, note):
            with mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                    mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                    mock.patch.object(fault_suite, "Instance") as instance, mock.patch.object(fault_suite, "record"), \
                    mock.patch.object(fault_suite, "run_scenario", return_value={"verdict": "PASS"}), \
                    mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": "1"}), \
                    mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                    mock.patch.object(fault_suite.cpu_load, "wait_for_room"), mock.patch("builtins.print"), \
                    tempfile.TemporaryDirectory() as out, mock.patch.object(fault_suite, "OUT", Path(out)), \
                    mock.patch.object(fault_suite.emulator_cap, "take", return_value=[81]), \
                    mock.patch.object(fault_suite.emulator_stats, "began"), \
                    mock.patch.object(fault_suite.emulator_stats, "fault_run"), \
                    mock.patch.object(fault_suite.emulator_stats, "send", side_effect=lambda *a: term() or ""):
                instance.return_value.state = Path(out)
                instance.return_value.starts = containers("a")
                instance.return_value.starts.seen()
                fault_suite.batch(first=81)
            note("returned")
        events = self.told_to_stop(doing)
        self.assertLess(events.index(("exit", 128 + signal.SIGTERM)), events.index(("returned",)))

    def test_a_batch_told_to_stop_mid_run_exits_143_only_after_the_stopper_has_stopped_its_containers(self):
        # Else the main thread reports and ends with SystemExit, and the stopper - a daemon thread -
        # dies with the interpreter before the containers are stopped.
        import signal
        rows = [{"id": "a", "route": "sonoff>openbeken", "step": "B2", "fault": "deviceoff", "arg": 1}]

        def doing(term, note):
            crews = []

            def run(instance, sc):
                crews[0].register("autoflash-beken-emu-81")   # what the device's start registered
                term()                                         # TERM, in the middle of the scenario
                return {"verdict": "PASS"}
            with mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                    mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                    mock.patch.object(fault_suite, "Instance") as instance, mock.patch.object(fault_suite, "record"), \
                    mock.patch.object(fault_suite, "run_scenario", side_effect=run), \
                    mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": "1"}), \
                    mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                    mock.patch.object(fault_suite.cpu_load, "wait_for_room"), mock.patch("builtins.print"), \
                    tempfile.TemporaryDirectory() as out, mock.patch.object(fault_suite, "OUT", Path(out)), \
                    mock.patch.object(fault_suite.emulator_cap, "take", return_value=[81]), \
                    mock.patch.object(fault_suite.emulator_stats, "began"), \
                    mock.patch.object(fault_suite.emulator_stats, "fault_run"), \
                    mock.patch.object(fault_suite.emulator_stats, "send", side_effect=lambda *a: note("report") or ""):
                instance.return_value.state = Path(out)
                instance.side_effect = lambda n, crew: crews.append(crew) or instance.return_value
                fault_suite.batch(first=81)
        events = self.told_to_stop(doing)
        stops, leaving = events.index(("stop", ("autoflash-beken-emu-81",))), events.index(("exit", 128 + signal.SIGTERM))
        self.assertLess(stops, leaving)
        self.assertLess(leaving, events.index(("report",)), "nothing is reported before the stopper has exited")

    def test_a_prep_told_to_stop_that_would_exit_on_its_own_waits_for_the_stopper_first(self):
        import signal

        def doing(term, note):
            crews = []

            def starting(firmware):
                crews[0].register("autoflash-beken-emu-81")
                term()
                return False   # the run it was cut off did not get there: prep raises SystemExit
            with mock.patch.object(fault_suite, "Instance") as instance, \
                    mock.patch.object(fault_suite.emulator_cap, "take", return_value=[81]), \
                    mock.patch.object(fault_suite.emulator_cap, "hold"), mock.patch("builtins.print"):
                instance.side_effect = lambda n, crew: crews.append(crew) or instance.return_value
                instance.return_value.start = starting
                try:
                    fault_suite.prep(first=81)
                except SystemExit:
                    note("system-exit")
        events = self.told_to_stop(doing)
        self.assertLess(events.index(("exit", 128 + signal.SIGTERM)), events.index(("system-exit",)),
                        "its SystemExit is not raised before the stopper has exited")
        self.assertIn(("stop", ("autoflash-beken-emu-81",)), events)

    def test_a_batch_has_passed_only_when_every_scenario_has(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as temp:
            ids = Path(temp) / "ids"
            ids.write_text("a\nb\n", encoding="utf-8")
            with mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={"a": {"verdict": "PASS", "points": True}, "b": {"verdict": "NOT-REACHED", "points": True}}):
                self.assertFalse(fault_suite.all_passed(str(ids)))
            with mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={"a": {"verdict": "PASS", "points": True}, "b": {"verdict": "PASS", "points": True}}):
                self.assertTrue(fault_suite.all_passed(str(ids)))
            # A packet to change that the step never sent: done, as on the Espressif suite.
            with mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={"a": {"verdict": "PASS", "points": True}, "b": {"verdict": "NO-TRAFFIC", "points": True}}):
                self.assertTrue(fault_suite.all_passed(str(ids)))

    def test_a_result_is_recorded_as_the_espressif_suites_and_older_ones_still_read(self):
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp) / "results.jsonl"
            # A pass as this suite recorded it before 2026-11-19, under "result":
            # read, though from before faults came at points, so run again.
            results.write_text('{"id": "a", "result": "PASS"}\n', encoding="utf-8")
            ids = Path(temp) / "ids"
            ids.write_text("a\nb\n", encoding="utf-8")
            with mock.patch.object(fault_suite, "RESULTS", results), mock.patch.object(fault_suite, "OUT", Path(temp)):
                fault_suite.record({"id": "b"}, {"verdict": "PASS", "runs": 1})
                self.assertFalse(fault_suite.all_passed(str(ids)))
                self.assertEqual(fault_suite.fault_verdicts.latest(results)["a"]["verdict"], "PASS")
                fault_suite.record({"id": "a"}, {"verdict": "PASS", "runs": 1})
                self.assertTrue(fault_suite.all_passed(str(ids)))
            self.assertEqual(json.loads(results.read_text(encoding="utf-8").splitlines()[-1])["verdict"], "PASS")

    def test_a_result_says_which_engine_and_image_ran_it(self):
        # What a parity gate's comparison (tools/repo/fault_compare.py) says of each side.
        with tempfile.TemporaryDirectory() as temp:
            results = Path(temp) / "results.jsonl"
            with mock.patch.object(fault_suite, "RESULTS", results), \
                    mock.patch.object(fault_suite.emulator_stats, "image", return_value="0123abcd") as image:
                fault_suite.record({"id": "b"}, {"verdict": "PASS", "runs": 1})
            row = json.loads(results.read_text(encoding="utf-8"))
            self.assertEqual((row["engine"], row["image"]), ("bekensim", "0123abcd"))
            image.assert_called_with("beken")

    def test_share_writes_each_machines_share(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as directory:
            ids = Path(directory) / "beken.txt"
            ids.write_text("a\nb\n", encoding="utf-8")
            emulation = Path(directory, "emulation")
            Path(emulation, "kept", "second").mkdir(parents=True)
            with mock.patch.object(fault_suite, "scenarios", return_value=[{"id": "a"}, {"id": "b"}]), \
                    mock.patch.object(fault_suite.folders, "migrate", return_value=[]), \
                    mock.patch.object(fault_suite.folders, "EMU", emulation), \
                    mock.patch.object(fault_suite.folders, "BEKEN", emulation / "beken"), \
                    mock.patch.object(fault_suite.scenario_times, "times", return_value={}) as took, \
                    mock.patch("builtins.print"):
                self.assertEqual(fault_suite.main(["share", str(ids), "1", "1"]), 0)
            # Its own folders, and those kept from another machine.
            self.assertEqual(took.call_args.args, (emulation / "beken", emulation / "kept" / "second" / "beken"))
            self.assertEqual([Path(f"{ids}.{n}").read_text(encoding="utf-8") for n in (1, 2)], ["a\n", "b\n"])

    def test_a_batch_starts_the_longest_first(self):
        from unittest import mock
        rows = [{"id": i, "route": "sonoff>openbeken", "step": "B2", "fault": "deviceoff", "arg": 1} for i in "abc"]
        ran = []

        def run(instance, sc):
            ran.append(sc["id"])
            return {"verdict": "PASS"}
        with mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fault_suite, "Instance"), mock.patch.object(fault_suite, "record"), \
                mock.patch.object(fault_suite, "run_scenario", side_effect=run), \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": "1"}), \
                mock.patch.object(fault_suite.scenario_times, "times", return_value={"a": 60, "b": 1800, "c": 300}) as took, \
                mock.patch.object(fault_suite.cpu_load, "wait_for_room"), \
                mock.patch.object(fault_suite, "suite_roots", return_value=[Path("here"), Path("kept")]), \
                mock.patch("builtins.print"):
            fault_suite.batch()
        self.assertEqual(ran, ["b", "c", "a"])
        self.assertEqual(took.call_args.args, (Path("here"), Path("kept")))

    def test_a_batch_says_which_scenarios_are_retired_as_lost_again_and_does_not_run_them(self):
        from unittest import mock
        rows = [{"id": i, "route": "sonoff>openbeken", "step": "B2", "fault": "deviceoff", "arg": 1} for i in "ab"]
        ran = []
        retired = {"a": {"id": "a", "verdict": "EMULATOR-LOST-AGAIN"}}
        with mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value=retired), \
                mock.patch.object(fault_suite, "Instance"), mock.patch.object(fault_suite, "record"), \
                mock.patch.object(fault_suite, "run_scenario",
                                  side_effect=lambda instance, sc: ran.append(sc["id"]) or {"verdict": "PASS"}), \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": "1"}), \
                mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                mock.patch.object(fault_suite.cpu_load, "wait_for_room"), \
                mock.patch.object(fault_suite, "suite_roots", return_value=[Path("here")]), \
                mock.patch("builtins.print") as printed:
            fault_suite.batch()
        self.assertEqual(ran, ["b"])
        said = [call.args[0] for call in printed.call_args_list if call.args]
        self.assertEqual(sum("EMULATOR-LOST-AGAIN" in line and ": a." in line for line in said), 1)

    def test_a_batch_numbers_its_emulators_from_the_first_instance_given(self):
        from unittest import mock
        rows = [{"id": i, "route": "sonoff>openbeken", "step": "B2", "fault": "deviceoff", "arg": 1} for i in "abc"]
        with mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fault_suite, "Instance") as instance, mock.patch.object(fault_suite, "record"), \
                mock.patch.object(fault_suite, "run_scenario", return_value={"verdict": "PASS"}), \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": "2"}), \
                mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                mock.patch.object(fault_suite.cpu_load, "wait_for_room"), \
                mock.patch("builtins.print"):
            fault_suite.batch(first=81)
        self.assertEqual(sorted(call.args[0] for call in instance.call_args_list), [81, 82])

    def test_a_batch_runs_as_many_as_the_cores_hold_and_says_so_of_more_asked_for(self):
        from unittest import mock
        rows = [{"id": i, "route": "sonoff>openbeken", "step": "B2", "fault": "deviceoff", "arg": 1} for i in "abc"]
        for environ, cores, used, short in (({}, 1, [81], False), ({}, 8, [81, 82], False),
                                            ({"AUTOFLASH_BEKEN_EMU_WORKERS": "3"}, 2, [81, 82, 83], True)):
            with self.subTest(environ=environ, cores=cores), mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                    mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                    mock.patch.object(fault_suite, "Instance") as instance, mock.patch.object(fault_suite, "record"), \
                    mock.patch.object(fault_suite, "run_scenario", return_value={"verdict": "PASS"}), \
                    mock.patch.dict(fault_suite.os.environ, environ), \
                    mock.patch.object(fault_suite.cpu_load.os, "cpu_count", return_value=cores), \
                    mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                    mock.patch.object(fault_suite.cpu_load, "wait_for_room"), \
                    mock.patch("builtins.print") as printed:
                if not environ:
                    fault_suite.os.environ.pop("AUTOFLASH_BEKEN_EMU_WORKERS", None)
                fault_suite.batch(first=81)
            self.assertEqual(sorted(call.args[0] for call in instance.call_args_list), used)
            said = " ".join(str(call.args[0]) for call in printed.call_args_list if call.args)
            self.assertEqual("3 emulators at once need 3 cores" in said, short)

    def test_a_batch_below_its_worker_count_stops_each_device_before_its_slot_goes(self):
        # Seen as a hang: a worker's device left up after its scenario counted against
        # the computer's emulators, so the others' slots never came.
        from tools.repo import emulator_cap, emulator_instances
        rows = [{"id": i, "route": "sonoff>openbeken", "step": "B2", "fault": "deviceoff", "arg": 1} for i in "abcd"]
        up, ran = set(), []

        def run(instance, sc):
            up.add(instance.n)
            ran.append(sc["id"])
            return {"verdict": "PASS"}

        def instance(n, crew=None):
            return mock.MagicMock(n=n, stop=lambda: up.discard(n), finish=lambda: up.discard(n))
        done = []
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(emulator_instances, "LOCKS", Path(folder)), \
                mock.patch.object(emulator_cap, "ADMISSION_ON", True), \
                mock.patch.object(emulator_cap, "SLOT_POLL", 0.01), \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_EMU_NO_CLAIMS": "1", "AUTOFLASH_BEKEN_EMU_WORKERS": "2"}), \
                mock.patch.object(emulator_cap, "limit", return_value=1), \
                mock.patch.object(emulator_cap, "POLL", 0.01), \
                mock.patch.object(emulator_cap, "running_devices",
                                  side_effect=lambda: {("beken", n): f"autoflash-beken-emu-{n}" for n in up}), \
                mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fault_suite, "Instance", side_effect=instance), mock.patch.object(fault_suite, "record"), \
                mock.patch.object(fault_suite, "run_scenario", side_effect=run), \
                mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                mock.patch.object(fault_suite.cpu_load, "wait_for_room"), \
                mock.patch.object(fault_suite.fault_verdicts, "run_outcomes", return_value=[]), \
                mock.patch("builtins.print"):
            batch = threading.Thread(target=lambda: (fault_suite.batch(first=81), done.append(True)), daemon=True)
            batch.start()
            batch.join(30)
        self.assertEqual(done, [True], "the batch ended rather than waiting on a device left up")
        self.assertEqual(sorted(ran), list("abcd"))

    def test_a_batch_says_each_verdict_as_the_espressif_suite_does(self):
        rows = [{"id": "a", "route": "sonoff>openbeken", "step": "B2", "fault": "deviceoff", "arg": 1}]
        with mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fault_suite, "Instance"), mock.patch.object(fault_suite, "record"), \
                mock.patch.object(fault_suite, "run_scenario", return_value={"verdict": "FAIL", "notes": {}}), \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": "1"}), \
                mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                mock.patch.object(fault_suite.cpu_load, "wait_for_room"), \
                mock.patch.object(fault_suite.fault_verdicts, "batch_line", return_value="the line") as line, \
                mock.patch("builtins.print") as printed:
            fault_suite.batch(first=81)
        line.assert_called_once_with(81, "FAIL", "a", {})
        printed.assert_any_call("the line", flush=True)

    def test_a_batch_refuses_instances_another_run_has(self):
        with mock.patch.object(fault_suite.emulator_instances, "running", return_value={2}), \
                mock.patch.object(fault_suite, "scenarios", return_value=[]), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fault_suite, "Instance") as instance, \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": "2"}):
            with self.assertRaises(SystemExit) as refused:
                fault_suite.batch()
        self.assertIn("--first-instance 3", str(refused.exception))
        instance.assert_not_called()

    def test_a_scenario_waits_for_room_before_it_starts(self):
        from unittest import mock
        events = []
        with mock.patch.object(fault_suite, "scenarios", return_value=[{"id": "a", "arg": 1, "route": "sonoff>openbeken"}]), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fault_suite, "Instance"), mock.patch.object(fault_suite, "record"), \
                mock.patch.object(fault_suite, "run_scenario",
                                  side_effect=lambda *a: events.append("run") or {"verdict": "PASS"}), \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": "1"}), \
                mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                mock.patch.object(fault_suite.cpu_load, "wait_for_room", side_effect=lambda *a: events.append("wait")), \
                mock.patch("builtins.print"):
            fault_suite.batch()
        self.assertEqual(events, ["wait", "run"])


    def batch_of(self, rows, workers="2", **patches):
        """What a batch of `rows` ran, said, and exited with (None: ended whole)."""
        from unittest import mock
        ran, said = [], []
        patches.setdefault("run_scenario", lambda instance, sc: ran.append(sc["id"]) or {"verdict": "PASS"})
        with mock.patch.object(fault_suite, "scenarios", return_value=rows), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fault_suite, "Instance"), \
                mock.patch.multiple(fault_suite, **{"record": mock.DEFAULT, **patches}), \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": workers}), \
                mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                mock.patch.object(fault_suite.cpu_load, "wait_for_room"), \
                mock.patch.object(fault_suite.emulator_stats, "fault_run"), \
                mock.patch.object(fault_suite.emulator_instances, "take",
                                  side_effect=lambda family, first, count, option: range(first, first + count)), \
                mock.patch("builtins.print", side_effect=lambda *a, **k: said.append(" ".join(map(str, a)))):
            try:
                fault_suite.batch()
                code = None
            except SystemExit as stopped:
                code = stopped.code
        return ran, said, code

    def test_a_worker_that_dies_stops_the_batch_loudly(self):
        from unittest import mock
        rows = [{"id": i, "arg": 1, "route": "sonoff>openbeken"} for i in "abcdef"]
        ran, said, code = self.batch_of(rows, record=mock.Mock(side_effect=OSError(28, "No space left on device")))
        self.assertIn("No space left on device", code)
        self.assertTrue(any("batch: stopping - a worker died" in line for line in said))
        # Each worker finished the scenario it had, and took no other.
        self.assertIn(len(ran), (1, 2))

    def test_a_disk_that_stays_full_stops_the_batch_before_any_scenario(self):
        from unittest import mock
        ran, said, code = self.batch_of([{"id": "a", "arg": 1, "route": "sonoff>openbeken"}],
                                        disk_space=mock.Mock(wait_for_room=mock.Mock(return_value=False),
                                                             stop_reason=mock.Mock(return_value="disk full")))
        self.assertEqual((ran, code), ([], "batch stopped before its end: disk full"))

    def test_a_scenario_its_skip_file_names_is_left_out_as_the_batch_runs(self):
        with tempfile.TemporaryDirectory() as out:
            Path(out, "skip.txt").write_text("a\n", encoding="utf-8")
            ran, _, _ = self.batch_of([{"id": i, "arg": 1, "route": "sonoff>openbeken"} for i in "ab"], workers="1", OUT=Path(out))
        self.assertEqual(ran, ["b"])

    def raised(self, starts, error=None):
        """The outcome recorded of a scenario that raises `error`, on an emulator `starts` watched."""
        def run(instance, sc):
            raise error or FileNotFoundError(2, "No such file or directory")
        with mock.patch.object(fault_suite, "scenarios", return_value=[{"id": "a", "arg": 1, "route": "sonoff>openbeken"}]), \
                mock.patch.object(fault_suite.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fault_suite, "Instance", return_value=mock.Mock(starts=starts, stops=never_stopped(), state=Path("/nonexistent"))), \
                mock.patch.object(fault_suite, "record") as record, \
                mock.patch.object(fault_suite, "run_scenario", side_effect=run), \
                mock.patch.dict(fault_suite.os.environ, {"AUTOFLASH_BEKEN_EMU_WORKERS": "1"}), \
                mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                mock.patch.object(fault_suite.cpu_load, "wait_for_room"), \
                tempfile.TemporaryDirectory() as out, mock.patch.object(fault_suite, "OUT", Path(out)), \
                mock.patch.object(fault_suite, "RESULTS", Path(out, "results.jsonl")), \
                mock.patch.object(fault_suite.emulator_cap, "take", return_value=[1]), \
                mock.patch.object(fault_suite.emulator_stats, "began"), \
                mock.patch.object(fault_suite.emulator_stats, "fault_run"), \
                mock.patch.object(fault_suite.emulator_stats, "send", return_value=""), \
                mock.patch("builtins.print"):
            fault_suite.batch()
        return record.call_args.args[1]

    def test_a_scenario_that_raises_is_recorded_with_where(self):
        starts = containers("a")
        starts.seen()
        outcome = self.raised(starts)
        self.assertEqual(outcome["verdict"], "ERROR")
        self.assertIn("FileNotFoundError", outcome["notes"]["error"])
        self.assertIn("in run", outcome["notes"]["trace"])

    def test_docker_not_saying_a_container_was_stopped_is_the_harness_error_judged_as_any_other_is(self):
        # Before the scenario's emulator started, or after it was lost: its own record says which.
        silent = fault_suite.emulator_harness.DockerSilent("Docker did not answer stopping x")
        starts = containers(fault_suite.emulator_harness.GONE)
        outcome = self.raised(starts, silent)
        self.assertEqual(outcome["verdict"], "HARNESS-ERROR")
        self.assertTrue(outcome["notes"]["emulator_never_up"])
        starts = containers("a", "b")
        starts.seen()
        outcome = self.raised(starts, silent)
        self.assertEqual(outcome["verdict"], fault_verdicts.EMULATOR_RESTARTED)

    def test_a_scenario_that_raises_with_its_emulator_started_again_is_judged_as_any_other_is(self):
        # Else an emulator that is lost every time would be run again for ever, as an error.
        starts = containers("a", "b")
        starts.seen()
        outcome = self.raised(starts)
        self.assertEqual(outcome["verdict"], fault_verdicts.EMULATOR_RESTARTED)
        self.assertEqual(outcome["notes"]["verdict_before_restart"], "ERROR")


class StepPointTests(unittest.TestCase):
    """A fault lands at a point of its step, never after a time (fault_points)."""

    def test_the_routes_say_no_lengths(self):
        for steps in fault_suite.ROUTES.values():
            self.assertTrue(all(isinstance(step, str) for step in steps), steps)

    def test_a_step_that_moves_data_at_a_share_of_it_one_that_moves_none_as_it_starts(self):
        self.assertEqual(fault_suite.point("J2", 90), ([{"event": "began", "step": "J2"}, {"moved": 90}],
                                                       [{"event": "done", "step": "J2"}]))
        self.assertEqual(fault_suite.point("K3", 40)[0], [{"event": "began", "step": "K3"}])
        self.assertEqual(fault_suite.point("back", 10)[0], [{"event": "phase", "phase": "back"}, {"moved": 10}])

    def test_the_home_network_goes_as_esphome_starts_where_it_raises_its_own(self):
        # At K2's start the router came back before ESPHome had given up on it:
        # no own network, NOT-FIRED.
        marks, _ = fault_suite.point("K2", 40, "fallback")
        self.assertEqual(marks[0], {"event": "began", "step": "K2"})
        self.assertRegex("\x1b[0;32m[I][app:073]: Running through setup()\x1b[0m", marks[1]["serial"])

    def test_the_point_is_found_in_the_runs_events_as_they_come(self):
        events = [("began", {"step": "B2"}), ("moved", {"what": "firmware", "percent": 35})]
        instance = SimpleNamespace(last_events=lambda: happened(*events), state=Path("/nonexistent"))
        run = SimpleNamespace(poll=lambda: None)
        with mock_sleep(lambda: events.append(("moved", {"what": "firmware", "percent": 40}))):
            self.assertEqual(fault_suite.at_point(instance, *fault_suite.point("B2", 40), run, 0, limit=5),
                             "reached")
        events[:] = [("began", {"step": "B2"}), ("done", {"step": "B2"})]
        self.assertEqual(fault_suite.at_point(instance, *fault_suite.point("B2", 40), run, 0, limit=5), "missed")


def mock_sleep(then):
    """time.sleep in the suite doing `then` instead, once."""
    from unittest import mock
    done = []

    def sleep(_):
        if not done:
            done.append(then())
    return mock.patch.object(fault_suite.time, "sleep", side_effect=sleep)


class CheckTests(unittest.TestCase):
    def setUp(self):
        # No other run's emulators here, whatever this computer runs.
        # What is carried across is not looked for but where a test asks for it (carried_way).
        for patcher in (mock.patch.object(fault_suite.emulator_instances, "running", return_value=set()),
                        mock.patch.object(fault_suite, "CARRIED", "")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_each_final_firmware_is_installed_then_the_device_taken_to_the_other_and_back(self):
        # One read out first, as a person's is, then converted to the firmware a readout's own is a build of.
        (readout, *first), second = fault_suite.CHECK_WAYS
        self.assertEqual((readout, first[0]), ("sonoff>readout", "sonoff>openbeken"))
        for way in (first, second):
            self.assertEqual((way[0].split(">")[0], way[-1].split(">")[1]), ("sonoff", "sonoff"))
            for before, after in zip(way, way[1:]):
                self.assertEqual(after.split(">")[0], before.split(">")[1], "each starts from the device the one before made")
            self.assertEqual({route.split(">")[1] for route in way[:-1]}, {"openbeken", "esphome"})
        self.assertEqual({way[0].split(">")[1] for way in (first, second)}, {"openbeken", "esphome"})

    def test_a_device_only_read_out_is_read_out_and_turned_down(self):
        self.assertIs(fault_suite.CHECK_WAYS, fault_suite.CONVERTED_WAYS)   # the S61's
        code = "from tools.beken.emulator import fault_suite as s; print(s.CHECK_WAYS is s.READ_OUT_WAYS)"
        done = subprocess.run([sys.executable, "-c", code], cwd=fault_suite.REPO, capture_output=True, text=True, check=True,
                              env={**os.environ, "AUTOFLASH_BEKEN_EMU_FLASH_DEVICE": "sonoff-ws01tpe-e"})
        self.assertEqual(done.stdout.strip(), "True")

    NONE_CONVERTED = f"[10:00:00] -- {fault_suite.account.NO_SUPPORTED_DEVICE} <email>\n"

    def refused_way(self, exit_status=130, log=None, button=None, steps=("A0", fault_suite.ACCOUNT_STEP)):
        """check_way's refusal, the run ending with `exit_status` and `log`, having begun `steps`."""
        import io
        from contextlib import redirect_stdout
        log = f"{self.NONE_CONVERTED}[10:00:00]     - '<device-name>' (WS01TPE-E)\n" if log is None else log
        device = mock.Mock(stops=never_stopped(), all_runs=list, last_state=dict, last_log=lambda: log, name_problems=mock.Mock(return_value=[]),
                           kind=fault_suite.kinds.SONOFF_WS01_TYPE_E,
                           last_events=lambda: [{"event": "began", "step": step} for step in steps] + [{"event": "ended"}])
        device.tool.return_value.returncode = exit_status
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "OUT", Path(tmp)), \
                mock.patch.object(fault_suite, "Instance", return_value=device), \
                mock.patch.object(fault_suite, "inputs_problem", return_value=button) as pressed, \
                redirect_stdout(io.StringIO()) as out:
            status = fault_suite.check_way(1, ("sonoff>refused",))
        return status, out.getvalue(), device, pressed

    def test_a_refusal_leaves_the_device_working_on_sonoffs_firmware(self):
        status, said, device, pressed = self.refused_way()
        self.assertEqual((status, said), (0, "PASS  sonoff>refused\nPASS  sonoff>refused, its button: "
                                             "each press switched its relay\n"))
        device.name_problems.assert_called_once_with("sonoff")
        self.assertEqual(device.start.call_args_list, [mock.call("sonoff")] * 2)
        pressed.assert_called_once_with(device, "sonoff")

    def test_a_refusal_way_fails_on_a_run_that_went_on_or_stopped_elsewhere(self):
        for given, why in (({"exit_status": 0}, "the run ended with no failure"),
                           ({"log": "[10:00:00] eWeLink could not be reached\n"},
                            "not turned down at the account's devices"),
                           ({"steps": ("A0", "A1", "B2")}, "not turned down at the account's devices"),
                           ({"log": self.NONE_CONVERTED + "[10:00:00]     It has no devices.\n"},
                            "no WS01TPE-E among the account's devices"),
                           ({"button": "relay 1 stayed off"}, "its button: relay 1 stayed off")):
            with self.subTest(why):
                status, said, _, _ = self.refused_way(**given)
                self.assertEqual(status, 1)
                self.assertIn(why, said)

    def test_on_sonoffs_firmware_the_button_is_judged_by_what_the_stub_heard(self):
        from tools.repo import emulator_check
        device = SimpleNamespace(lease=lambda: "192.0.2.50", state=Path("/nowhere"))
        with mock.patch.object(emulator_check.SonoffDevice, "answers", return_value=True), \
                mock.patch.object(emulator_check.SonoffDevice, "inputs_problem", return_value="stayed off") as judged:
            self.assertEqual(fault_suite.inputs_problem(device, "sonoff"), "stayed off")
        judged.assert_called_once()

    def test_a_way_that_raises_has_failed_and_says_why(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        with mock.patch.object(fault_suite, "check_way", side_effect=RuntimeError("the device did not start")), \
                redirect_stdout(io.StringIO()) as out:
            self.assertEqual(fault_suite.check([1, 2]), 1)
        self.assertIn("FAIL", out.getvalue())
        self.assertIn("the device did not start", out.getvalue())

    def test_only_ways_that_got_to_their_end_pass(self):
        from unittest import mock
        with mock.patch.object(fault_suite, "check_way", return_value=0):
            self.assertEqual(fault_suite.check([1, 2]), 0)

    def test_each_way_runs_on_the_emulator_asked_for(self):
        # So two devices' checks run side by side on one computer (emulator_check.py --instances).
        from unittest import mock
        with mock.patch.object(fault_suite.folders, "migrate", return_value=[]):
            with mock.patch.object(fault_suite, "check_way", return_value=0) as way:
                self.assertEqual(fault_suite.main(["check", "--instances", "3,4"]), 0)
            self.assertEqual(sorted(call.args for call in way.call_args_list),
                             sorted(zip((3, 4), fault_suite.CHECK_WAYS)))
            with mock.patch.object(fault_suite, "check_way", return_value=0) as way, \
                    mock.patch.object(fault_suite.emulator_instances, "running", return_value={1, 3}):
                self.assertEqual(fault_suite.main(["check"]), 0)
        # None asked for: the first free here, not 1 and 2 beside another suite's.
        self.assertEqual(sorted(call.args[0] for call in way.call_args_list), [2, 4])

    def test_emulators_asked_for_that_another_runs_are_refused(self):
        from unittest import mock
        with mock.patch.object(fault_suite.folders, "migrate", return_value=[]), \
                mock.patch.object(fault_suite.emulator_instances, "running", return_value={3}), \
                mock.patch.object(fault_suite, "check_way") as way, self.assertRaises(SystemExit) as refused:
            fault_suite.main(["check", "--instances", "3,4"])
        way.assert_not_called()
        self.assertIn("beken emulator instance 3 already running here: give --instances 1,2", str(refused.exception))

    def test_one_emulator_for_two_ways_is_refused(self):
        import io
        from contextlib import redirect_stderr
        from unittest import mock
        with mock.patch.object(fault_suite.folders, "migrate", return_value=[]), \
                redirect_stderr(io.StringIO()) as said, self.assertRaises(SystemExit):
            fault_suite.main(["check", "--instances", "3"])
        self.assertIn("--instances needs 2 numbers", said.getvalue())

    def test_a_way_whose_end_of_run_checks_failed_has_failed(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        device = mock.Mock(stops=never_stopped(), all_runs=list, last_state=dict, dhcp_names=lambda: ["autoflash-recovery-CDEF", "openbeken-abcdef"],
                           mac=lambda: MAC, networks=list, name_problems=lambda target: [],
                         last_log=lambda: "[10:00:00] === run started ===\n[10:00:01]     Checks passed: False\n")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "OUT", Path(tmp)), \
                mock.patch.object(fault_suite, "Instance", return_value=device), \
                mock.patch.object(fault_suite, "converted", return_value=True), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(fault_suite.check_way(1, ("sonoff>openbeken",)), 1)
        self.assertIn("FAIL  sonoff>openbeken: Checks passed: False", out.getvalue())

    def way_with_meter_unchanged(self, kind, button=None, route="sonoff>openbeken"):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        log = ("[10:00:00] === run started ===\n[10:00:01]     Relay: Switches (meter unchanged)\n"
               "[10:00:02]     Checks passed: True\n")
        device = mock.Mock(stops=never_stopped(), all_runs=list, last_state=lambda: {"inputs": {"device_kind": kind}},
                           dhcp_names=lambda: ["autoflash-recovery-CDEF", "openbeken-abcdef"], last_log=lambda: log,
                           name_problems=lambda target: [])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "OUT", Path(tmp)), \
                mock.patch.object(fault_suite, "Instance", return_value=device), \
                mock.patch.object(fault_suite, "inputs_problem", return_value=button) as pressed, \
                mock.patch.object(fault_suite, "set_up_problem", return_value=None), \
                mock.patch.object(fault_suite, "converted", return_value=True), redirect_stdout(io.StringIO()) as out:
            found = fault_suite.check_way(1, (route,)), out.getvalue()
        if found[0] == 0:
            pressed.assert_called_once_with(device, route.split(">")[1])
        return found

    def test_a_way_on_a_device_without_a_meter_passes_with_it_unchanged(self):
        self.assertEqual(self.way_with_meter_unchanged("sonoff-basic-1gs"),
                         (0, "PASS  sonoff>openbeken\nPASS  sonoff>openbeken, its button: each press switched its relay\n"
                             f"PASS  sonoff>openbeken, set up by its driver: {fault_suite.SET_UP}\n"))
        self.assertEqual(self.way_with_meter_unchanged("sonoff-basic-1gs", route="sonoff>esphome"),
                         (0, "PASS  sonoff>esphome\nPASS  sonoff>esphome, its button: each press switched its relay\n"))
        status, said = self.way_with_meter_unchanged("sonoff-s61")
        self.assertEqual(status, 1)
        self.assertIn("FAIL  sonoff>openbeken: the meter did not confirm the switch", said)

    def test_a_way_whose_firmware_did_not_follow_its_button_has_failed(self):
        status, said = self.way_with_meter_unchanged("sonoff-basic-1gs", "relay 1 stayed off with its button pressed",
                                                     "sonoff>esphome")
        self.assertEqual(status, 1)
        self.assertIn("FAIL  sonoff>esphome, its button: relay 1 stayed off with its button pressed", said)

    def test_another_emulators_device_on_bekensim_is_checked_through_its_own_names(self):
        # The ESP8266 emulator's (tools/espressif/emulator/esp8266/check.py): its
        # Instance, logs, kind, names, meter and button, this check's steps.
        import io
        import types
        from contextlib import redirect_stdout
        from unittest import mock
        from tools.autoflash import kinds
        log = "[10:00:00] === run started ===\n[10:00:02]     Checks passed: True\n"
        device = mock.Mock(stops=never_stopped(), all_runs=list, last_state=dict, name_problems=mock.Mock(return_value=[]),
                           last_log=lambda: log)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "converted", return_value=True), \
                mock.patch.object(fault_suite.emulator_stats, "check_run") as recorded, \
                redirect_stdout(io.StringIO()) as out:
            suite = types.SimpleNamespace(
                Instance=mock.Mock(return_value=device), OUT=Path(tmp), STATS_DEVICE=kinds.SONOFF_S20,
                meter_demand=mock.Mock(return_value=None), identity_problem=mock.Mock(return_value=None),
                board_inputs=lambda kind: {"buttons": (0,), "switches": ()},
                inputs_problem=mock.Mock(return_value=None), CARRIED="")
            self.assertEqual(fault_suite.check_way(5, ("sonoff>tasmota", "tasmota>sonoff"), suite=suite), 0)
            self.assertEqual(device.tool.call_args_list[0].args[:2], ("tasmota", Path(tmp, "check-sonoff-tasmota.log")))
        suite.Instance.assert_called_once_with(5)
        self.assertEqual(device.starts.starting.call_count, 2, "its own restart, as each route's is")
        self.assertEqual([call.args for call in device.name_problems.call_args_list], [("tasmota",), ("sonoff",)])
        self.assertEqual([call.args[1] for call in suite.inputs_problem.call_args_list], ["tasmota", "sonoff"])
        self.assertEqual([call.args for call in suite.identity_problem.call_args_list],
                         [({}, "tasmota"), ({}, "sonoff")])
        self.assertEqual({call.kwargs["device"] for call in recorded.call_args_list}, {"sonoff-s20"})
        self.assertIn("PASS  tasmota>sonoff, its button: each press switched its relay", out.getvalue())

    def test_a_meter_its_emulator_cannot_be_is_said_not_asked_as_its_way_passes(self):
        # Each conversion's way: neither failed for it nor passed as if read.
        note = f"its meter: {fault_verdicts.METER_NOT_EMULATED}"
        status, said, _, _ = self.fan_way(has_meter=True)
        self.assertEqual(status, 0, said)
        self.assertEqual([line for line in said.splitlines() if "meter" in line],
                         [f"NOTE  sonoff>tasmota, {note}", f"NOTE  tasmota>sonoff, {note}"])
        self.assertNotIn("meter", self.fan_way()[1])

    def test_a_way_whose_emulator_stopped_by_itself_has_failed(self):
        # In its first route; and once every route's line is said, as it was started again and looked at.
        for when, route_line in ((1, f"FAIL  sonoff>tasmota: the emulator stopped by itself: {STOPPED_WHY}"),
                                 (None, f"FAIL  sonoff>tasmota then tasmota>sonoff: the emulator stopped by itself: "
                                        f"{STOPPED_WHY}")):
            with self.subTest(when), tempfile.TemporaryDirectory() as tmp:
                log, stops = Path(tmp, "serial.log"), never_stopped()
                stops.path = lambda log=log: log

                def stopped(*_args, log=log, **_kwargs):
                    log.write_text(STOPPED_SAID, encoding="utf-8")
                    return mock.Mock()
                status, said, _, _ = self.fan_way(stops=stops, **({"tool": stopped} if when else {"finish": stopped}))
                self.assertEqual(status, 1)
                self.assertEqual(said.count("the emulator stopped by itself"), 1, said)
                self.assertIn(route_line, said.splitlines())

    def test_a_way_that_raised_says_its_emulator_stopped_by_itself(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()) as said:
            log, stops = Path(tmp, "serial.log"), never_stopped()
            stops.path = lambda: log

            def raises(*_args, **_kwargs):
                log.write_text(STOPPED_SAID, encoding="utf-8")
                raise RuntimeError("the device did not answer")
            with self.assertRaisesRegex(RuntimeError, "did not answer"):
                fault_suite.check_way(5, ("sonoff>tasmota",), suite=SimpleNamespace(
                    Instance=mock.Mock(return_value=mock.Mock(stops=stops, start=raises)), OUT=Path(tmp)))
        self.assertIn(f"FAIL  sonoff>tasmota: the emulator stopped by itself: {STOPPED_WHY}", said.getvalue())

    def fan_way(self, fan=None, stops=None, tool=None, finish=None, **own):
        """The ESP8266 check's two routes of a way on a kind with a fan, but
        for what `own` gives its kind, its suite's fan_problem finding `fan`
        (nothing wrong by default), its emulator's `stops`, its runs `tool`
        and its end `finish`."""
        import dataclasses
        import io
        import types
        from contextlib import redirect_stdout
        from tools.autoflash import kinds
        log = "[10:00:00] === run started ===\n[10:00:02]     Checks passed: True\n"
        device = mock.Mock(stops=stops or never_stopped(), all_runs=list, last_state=dict, name_problems=mock.Mock(return_value=[]),
                           last_log=lambda: log)
        device.tool.side_effect, device.finish.side_effect = tool, finish
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "converted", return_value=True), \
                mock.patch.object(fault_suite.emulator_stats, "check_run"), redirect_stdout(io.StringIO()) as out:
            suite = types.SimpleNamespace(
                Instance=mock.Mock(return_value=device), OUT=Path(tmp),
                STATS_DEVICE=dataclasses.replace(kinds.SONOFF_4CHPROR3, fan_speeds=((), (2,), (2, 3), (2, 4)), **own),
                meter_demand=mock.Mock(return_value=None), identity_problem=mock.Mock(return_value=None),
                board_inputs=lambda kind: {"buttons": (0,), "switches": ()},
                inputs_problem=mock.Mock(return_value=None), CARRIED="", FAN_FIRMWARES=("tasmota", "esphome"),
                fan_problem=mock.Mock(return_value=fan))
            status = fault_suite.check_way(5, ("sonoff>tasmota", "tasmota>sonoff"), suite=suite)
        return status, out.getvalue(), device, suite

    def test_a_fans_speeds_are_set_after_its_button_on_the_firmwares_that_have_them(self):
        status, said, device, suite = self.fan_way()
        self.assertEqual(status, 0, said)
        # On Tasmota, not on Sonoff's firmware back again.
        suite.fan_problem.assert_called_once_with(device, "tasmota")
        self.assertEqual(said.splitlines(), ["PASS  sonoff>tasmota", "PASS  sonoff>tasmota, its button: each press "
                                             "switched its relay", "PASS  sonoff>tasmota, its fan: each speed switched "
                                             "its relays", "PASS  tasmota>sonoff", "PASS  tasmota>sonoff, its button: "
                                             "each press switched its relay"])

    def test_a_way_whose_fan_did_not_follow_its_speeds_has_failed(self):
        status, said, device, suite = self.fan_way("set to speed 2, the fan said speed 2, relays 2, 4 on")
        self.assertEqual(status, 1)
        self.assertTrue(said.endswith("FAIL  sonoff>tasmota, its fan: set to speed 2, the fan said speed 2, "
                                      "relays 2, 4 on\n"), said)
        self.assertEqual(device.tool.call_count, 1, "the way stops there")

    def carried_way(self, routes=("sonoff>readout", "sonoff>tasmota", "tasmota>sonoff"), taken=None, looked=lambda on: None,
                    anew=None, back=True, backups=None, carried="inching"):
        """The ESP8266 check's way along `routes` on a kind whose inching is
        carried across: `taken`, what is wrong with setting it, `anew`, with
        setting it again after a readout, and `looked`, with what the firmware
        it ends on has; `back`: its way back writes the backup's (BACK_AS_BACKED_UP);
        `backups`, the backup's files each time they are looked at; `carried`:
        what is, "" for a kind whose Sonoff firmware has nothing to."""
        import types
        from contextlib import redirect_stdout
        from tools.autoflash import kinds
        log = "[10:00:00] === run started ===\n[10:00:02]     Checks passed: True\n"
        device = mock.Mock(stops=never_stopped(), all_runs=list, last_state=dict, name_problems=mock.Mock(return_value=[]),
                           last_log=lambda: log)
        steps, backups = [], list(backups or [{"a/flash.bin": "as read out"}])
        device.tool.side_effect = lambda target, *_args, **_named: steps.append(target) or mock.Mock()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "converted", return_value=True), \
                mock.patch.object(fault_suite, "readout_way_problems", side_effect=lambda *_: steps.append("readout") or []), \
                mock.patch.object(fault_suite.emulator_stats, "check_run"), redirect_stdout(io.StringIO()) as out:
            suite = types.SimpleNamespace(
                Instance=mock.Mock(return_value=device), OUT=Path(tmp), STATS_DEVICE=kinds.SONOFF_S20,
                meter_demand=mock.Mock(return_value=None), identity_problem=mock.Mock(return_value=None),
                board_inputs=lambda kind: {"buttons": (0,), "switches": ()}, copy_problem=mock.Mock(return_value=None),
                inputs_problem=mock.Mock(return_value=None), CARRIED=carried, BACK_AS_BACKED_UP=back)

            def look(_instance, route, then, _suite, backed_up):
                on = "sonoff" if route.endswith("readout") else route.split(">")[1]
                steps.append(f"looked {on}" + " as backed up" * backed_up + f", then {then}" * bool(then))
                return looked(on)

            def given(_instance, _suite, backed_up=False):
                again = any(step.startswith("set") for step in steps)
                steps.append("set to be backed up" if backed_up else "set")
                return anew if again else taken
            with mock.patch.object(fault_suite, "set_in_app", side_effect=given), \
                    mock.patch.object(fault_suite, "carried_problem", side_effect=look), \
                    mock.patch.object(fault_suite.fault_verdicts, "backup_files",
                                      side_effect=lambda _: backups.pop(0) if len(backups) > 1 else backups[0]):
                status = fault_suite.check_way(5, routes, suite=suite)
        return status, out.getvalue().splitlines(), steps

    def test_a_way_read_out_first_is_given_another_setting_after_which_its_conversion_must_carry(self):
        for back in (True, False):   # an ESP8266's way back, and a Beken device's
            status, said, steps = self.carried_way(back=back)
            self.assertEqual((status, steps), (0, [
                "set to be backed up", "readout", "looked sonoff as backed up, then sonoff>tasmota", "set", "tasmota",
                "looked tasmota, then tasmota>sonoff", "sonoff", "looked sonoff" + " as backed up" * back]))
            for route, on_sonoffs in (("sonoff>readout", True), ("sonoff>tasmota", False), ("tasmota>sonoff", True)):
                self.assertIn(f"PASS  {route}, its inching: {fault_suite.CARRIED_DONE['inching', on_sonoffs]}", said)
            self.assertIn("PASS  sonoff>readout, then its inching set anew in Sonoff's firmware", said)
            self.assertEqual(said[-1], "PASS  sonoff>readout then sonoff>tasmota then tasmota>sonoff: its Sonoff backup is "
                                       "as the readout left it")

    def test_a_way_with_no_readout_and_a_device_only_read_out_have_the_one_setting(self):
        status, said, steps = self.carried_way(("sonoff>tasmota", "tasmota>sonoff"))
        self.assertEqual((status, steps), (0, ["set", "tasmota", "looked tasmota, then tasmota>sonoff", "sonoff",
                                               "looked sonoff"]))
        self.assertFalse([line for line in said if "backup" in line])
        self.assertEqual(self.carried_way(("sonoff>readout",))[2], ["set", "readout", "looked sonoff"])

    def test_a_kind_with_nothing_to_carry_is_read_out_and_asked_nothing_of_it(self):
        status, said, steps = self.carried_way(carried="", backups=[{}])
        self.assertEqual((status, steps), (0, ["readout", "tasmota", "sonoff"]))
        self.assertFalse([line for line in said if "inching" in line or "backup" in line])

    def test_a_backup_changed_after_the_readout_fails_the_way_at_its_end(self):
        for backups, why in ((({"a/flash.bin": "as read out"}, {"a/flash.bin": "other"}), "is not as it was taken: flash.bin"),
                             (({},), "")):
            status, said, _ = self.carried_way(backups=backups)
            self.assertEqual(status, 1)
            self.assertEqual(said[-1], "FAIL  sonoff>readout then sonoff>tasmota then tasmota>sonoff: "
                             + (f"its Sonoff backup {why}" if why else "no Sonoff backup was kept"))

    def test_a_way_whose_setting_was_not_taken_or_not_carried_has_failed(self):
        status, said, steps = self.carried_way(taken="it was not taken (400)")
        self.assertEqual((status, steps), (1, ["set to be backed up"]))
        self.assertEqual(said[-1], "FAIL  sonoff>readout, its inching set in Sonoff's firmware: it was not taken (400)")
        status, said, steps = self.carried_way(anew="it was not taken (400)")
        self.assertEqual((status, steps[-1]), (1, "set"))
        self.assertEqual(said[-1], "FAIL  sonoff>readout, then its inching set anew in Sonoff's firmware: it was not "
                                   "taken (400)")
        for wrong, count in (("tasmota", 6), ("sonoff", 3)):
            status, said, steps = self.carried_way(looked=lambda on, wrong=wrong: "none" if on == wrong else None)
            self.assertEqual((status, len(steps)), (1, count))
            self.assertEqual(said[-1], f"FAIL  sonoff>{'readout' if wrong == 'sonoff' else wrong}, its inching: none")

    def test_no_beken_kind_has_a_fan_to_set(self):
        from tools.autoflash import kinds
        self.assertEqual(fault_suite.FAN_FIRMWARES, ())
        self.assertFalse([kind.key for kind in kinds.EVERY if kind.family == "beken" and kind.fan_speeds])

    def radio_way(self, radio=None, light=None, **own):
        """The ESP8266 check's two routes of a way on a kind with no relay and
        a radio chip on its serial line, but for what `own` gives its kind;
        its suite's radio_problem finding `radio` (nothing wrong by default),
        its light_problem `light`, and its button's as a relay that is not there."""
        import dataclasses
        import io
        import types
        from contextlib import redirect_stdout
        from tools.autoflash import kinds
        log = "[10:00:00] === run started ===\n[10:00:02]     Checks passed: True\n"
        device = mock.Mock(stops=never_stopped(), all_runs=list, last_state=dict, name_problems=mock.Mock(return_value=[]),
                           last_log=lambda: log)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "converted", return_value=True), \
                mock.patch.object(fault_suite.emulator_stats, "check_run"), redirect_stdout(io.StringIO()) as out:
            suite = types.SimpleNamespace(
                Instance=mock.Mock(return_value=device), OUT=Path(tmp),
                STATS_DEVICE=dataclasses.replace(kinds.SONOFF_S20, **{"has_relay": False, "serial_radio": True, **own}),
                meter_demand=mock.Mock(return_value=None), identity_problem=mock.Mock(return_value=None),
                board_inputs=lambda kind: {"buttons": (0,), "switches": ()},
                inputs_problem=mock.Mock(return_value="relay 1 could not be read before its button pressed"),
                CARRIED="", RADIO_FIRMWARES=("tasmota", "esphome"), radio_problem=mock.Mock(return_value=radio),
                LIGHT_FIRMWARES=("sonoff", "tasmota", "esphome"), light_problem=mock.Mock(return_value=light))
            status = fault_suite.check_way(5, ("sonoff>tasmota", "tasmota>sonoff"), suite=suite)
        return status, out.getvalue(), device, suite

    def test_a_device_with_no_relay_is_asked_to_learn_a_code_and_its_button_left_alone(self):
        status, said, device, suite = self.radio_way()
        self.assertEqual(status, 0, said)
        suite.inputs_problem.assert_not_called()
        # On Tasmota, not on Sonoff's firmware back again.
        suite.radio_problem.assert_called_once_with(device, "tasmota")
        self.assertEqual(said.splitlines(), ["PASS  sonoff>tasmota", "PASS  sonoff>tasmota, its radio chip: asked on "
                                             "its serial line to learn a code", "PASS  tasmota>sonoff"])

    def test_a_button_pressed_for_a_relay_that_is_not_there_would_fail(self):
        status, said, _, _ = self.radio_way(has_relay=True)
        self.assertEqual(status, 1)
        self.assertIn("its button: relay 1 could not be read", said)

    def test_a_device_with_no_radio_chip_is_not_asked(self):
        status, _, _, suite = self.radio_way(serial_radio=False)
        self.assertEqual(status, 0)
        suite.radio_problem.assert_not_called()

    def test_a_way_whose_radio_chip_was_not_told_to_learn_has_failed(self):
        status, said, device, _ = self.radio_way("asked to learn a code, it sent no aa a1 55 on its serial line")
        self.assertEqual(status, 1)
        self.assertTrue(said.endswith("FAIL  sonoff>tasmota, its radio chip: asked to learn a code, it sent no "
                                      "aa a1 55 on its serial line\n"), said)
        self.assertEqual(device.tool.call_count, 1, "the way stops there")

    def test_no_beken_kind_has_a_radio_chip_to_ask(self):
        from tools.autoflash import kinds
        self.assertEqual(fault_suite.RADIO_FIRMWARES, ())
        self.assertFalse([kind.key for kind in kinds.EVERY if kind.family == "beken" and kind.serial_radio])

    def test_a_light_a_chip_on_its_serial_line_drives_is_switched_on_every_firmware(self):
        status, said, device, suite = self.radio_way(serial_radio=False, serial_light=True)
        self.assertEqual(status, 0, said)
        self.assertEqual(suite.light_problem.call_args_list, [mock.call(device, "tasmota"), mock.call(device, "sonoff")])
        told = "its light: its chip told on its serial line of each switch"
        self.assertEqual(said.splitlines(), ["PASS  sonoff>tasmota", f"PASS  sonoff>tasmota, {told}",
                                             "PASS  tasmota>sonoff", f"PASS  tasmota>sonoff, {told}"])
        status, said, device, _ = self.radio_way(serial_radio=False, serial_light=True, light="it was told nothing")
        self.assertEqual(status, 1)
        self.assertTrue(said.endswith("FAIL  sonoff>tasmota, its light: it was told nothing\n"), said)
        self.assertEqual(device.tool.call_count, 1, "the way stops there")
        self.radio_way()[3].light_problem.assert_not_called()

    def test_no_beken_kind_has_such_a_light(self):
        from tools.autoflash import kinds
        self.assertEqual(fault_suite.LIGHT_FIRMWARES, ())
        self.assertFalse([kind.key for kind in kinds.EVERY if kind.family == "beken" and kind.serial_light])

    def test_a_way_whose_report_says_the_identity_was_not_kept_has_failed(self):
        import io
        import types
        from contextlib import redirect_stdout
        from unittest import mock
        from tools.autoflash import kinds
        log = "[10:00:00] === run started ===\n[10:00:02]     Checks passed: True\n"
        device = mock.Mock(stops=never_stopped(), all_runs=list, last_state=dict, name_problems=mock.Mock(return_value=[]),
                           last_log=lambda: log)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "converted", return_value=True), \
                mock.patch.object(fault_suite.emulator_stats, "check_run"), redirect_stdout(io.StringIO()) as out:
            suite = types.SimpleNamespace(
                Instance=mock.Mock(return_value=device), OUT=Path(tmp), STATS_DEVICE=kinds.SONOFF_S20,
                meter_demand=mock.Mock(return_value=None),
                identity_problem=mock.Mock(return_value="the Sonoff identity not kept (W1 said so)"),
                board_inputs=lambda kind: {"buttons": (0,), "switches": ()},
                inputs_problem=mock.Mock(return_value=None), CARRIED="")
            self.assertEqual(fault_suite.check_way(5, ("sonoff>tasmota", "tasmota>sonoff"), suite=suite), 1)
        self.assertIn("FAIL  sonoff>tasmota: the Sonoff identity not kept (W1 said so)", out.getvalue())
        suite.inputs_problem.assert_not_called()

    def test_the_beken_route_keeps_no_identity_to_judge(self):
        self.assertIsNone(fault_suite.identity_problem({"steps": {"W1": {"result": {"identity_kept": False}}}},
                                                       "openbeken"))

    def readout_way(self, kept, read_as, exit_status=0, online=True, copy=None):
        """check_way's readout of the ESP8266 emulator's S20: readout_problems
        finding `kept`, the run recording the kind `read_as` and ending with
        `exit_status`, the device then `online` on Sonoff's firmware or not,
        and its suite's copy_problem `copy` (none found wrong by default)."""
        import io
        import types
        from contextlib import redirect_stdout
        from tools.autoflash import kinds
        device = mock.Mock(stops=never_stopped(), all_runs=list, last_state=lambda: {"inputs": {"device_kind": read_as}},
                           name_problems=mock.Mock(return_value=[]), kind=kinds.SONOFF_S20,
                           stub_said=lambda: b"before the readout", online=mock.Mock(return_value=online))
        device.tool.return_value.returncode = exit_status
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "readout_problems",
                                                                     return_value=kept) as judged, \
                mock.patch.object(fault_suite, "ONLINE_WITHIN", 0), \
                mock.patch.object(fault_suite, "converted") as converted, \
                mock.patch.object(fault_suite.emulator_stats, "check_run"), redirect_stdout(io.StringIO()) as out:
            suite = types.SimpleNamespace(
                Instance=mock.Mock(return_value=device), OUT=Path(tmp), STATS_DEVICE=kinds.SONOFF_S20,
                meter_demand=mock.Mock(return_value=None),
                board_inputs=lambda kind: {"buttons": (0,), "switches": ()},
                inputs_problem=mock.Mock(return_value=None), copy_problem=copy or mock.Mock(return_value=None),
                CARRIED="")
            status = fault_suite.check_way(5, ("sonoff>readout",), suite=suite)
            self.assertEqual(device.tool.call_args_list,
                             [mock.call("readout", Path(tmp, "check-sonoff-readout.log"), new=True)])
        judged.assert_called_once_with(device)
        # Online since the readout began: the stub's log as long as it was then.
        self.assertEqual(device.online.call_args_list[0], mock.call(len(b"before the readout")))
        converted.assert_not_called()   # a readout converts nothing: no conversion's end-of-run checks
        device.name_problems.assert_called_once_with("readout")
        return status, out.getvalue(), device, suite

    def test_a_readout_way_keeps_a_whole_readout_of_the_device_and_leaves_it_on_sonoffs(self):
        status, said, device, suite = self.readout_way([], "sonoff-s20")
        self.assertEqual(status, 0, said)
        # Started, then switched off and on, back on Sonoff's firmware.
        self.assertEqual(device.start.call_args_list, [mock.call("sonoff")] * 2)
        suite.inputs_problem.assert_called_once_with(device, "sonoff")
        self.assertEqual(said, "PASS  sonoff>readout\nPASS  sonoff>readout, its button: each press switched its relay\n")

    def test_a_readout_ways_kept_copy_is_judged_with_the_device_off(self):
        # The ESP8266's (check.py copy_problem): between the device's stop and its start again.
        self.assertIsNone(fault_suite.copy_problem(mock.Mock()), "a Beken copy is not bound to its chip")
        seen = []   # how often the device was stopped and started as its copy ran
        copy = mock.Mock(side_effect=lambda device: seen.append((device.stop.call_count, device.start.call_count)))
        status, said, device, _ = self.readout_way([], "sonoff-s20", copy=copy)
        self.assertEqual(status, 0, said)
        copy.assert_called_once_with(device)
        self.assertEqual(seen, [(1, 1)])
        self.assertNotIn("its kept copy", said)   # nothing wrong with it
        status, said, device, _ = self.readout_way([], "sonoff-s20", copy=mock.Mock(return_value="it looped"))
        self.assertEqual(status, 1)
        self.assertTrue(said.endswith("FAIL  sonoff>readout, its kept copy: it looped\n"), said)
        device.start.assert_called_once_with("sonoff")   # not again

    def test_a_readout_way_fails_on_a_readout_lacking_kept_none_or_read_as_another_device(self):
        for kept, read_as, why in ((["no info.txt"], "sonoff-s20", "no info.txt"),
                                   (None, "sonoff-s20", "no readout kept"),
                                   ([], "sonoff-s60", "read out as sonoff-s60, not sonoff-s20"),
                                   ([], None, "read out as no kind, not sonoff-s20")):
            with self.subTest(why):
                status, said, device, _ = self.readout_way(kept, read_as)
                self.assertEqual(status, 1)
                self.assertEqual(said, f"FAIL  sonoff>readout: {why}\n")
                device.start.assert_called_once_with("sonoff")   # not again

    def test_a_readout_that_records_no_kind_is_judged_by_the_product_model_read_out(self):
        # A Beken device's: its reader needs no kind.
        for product, problems in (("WS01TPE-E", []), ("WS01TPF-E", ["read out as sonoff-ws01tpf-e, not sonoff-ws01tpe-e"])):
            with self.subTest(product):
                device = mock.Mock(kind=fault_suite.kinds.SONOFF_WS01_TYPE_E, stub_said=lambda: b"",
                                   last_state=lambda product=product: {"inputs": {"product_model": product}})
                device.tool.return_value.returncode = 0
                with mock.patch.object(fault_suite, "readout_problems", return_value=[]):
                    self.assertEqual(fault_suite.readout_way_problems(device, Path("readout.log")), problems)

    def test_an_esp8266s_readout_that_records_no_kind_fails_whatever_its_product_model(self):
        # Its reader goes by the kind, so one not recorded is a fault.
        s20 = fault_suite.kinds.SONOFF_S20
        device = mock.Mock(kind=s20, stub_said=lambda: b"",
                           last_state=lambda: {"inputs": {"product_model": s20.example_product_model}})
        device.tool.return_value.returncode = 0
        with mock.patch.object(fault_suite, "readout_problems", return_value=[]):
            self.assertEqual(fault_suite.readout_way_problems(device, Path("readout.log")),
                             [f"read out as no kind, not {s20.key}"])

    def test_a_readout_way_fails_on_a_run_that_failed_or_a_device_not_back_on_sonoffs_by_itself(self):
        # Judged before the check switches it off and on, which would bring it back whatever the run left.
        for exit_status, online, why in ((1, True, "the readout ended with exit status 1"),
                                         (0, False, "not back online on Sonoff's firmware after the readout")):
            with self.subTest(why):
                status, said, device, _ = self.readout_way([], "sonoff-s20", exit_status, online)
                self.assertEqual(status, 1)
                self.assertEqual(said, f"FAIL  sonoff>readout: {why}\n")
                device.start.assert_called_once_with("sonoff")   # not again

    def test_a_readout_is_judged_as_its_devices_familys(self):
        # An ESP8266's 1 MB, through the same judge as the Beken device's 4 MB.
        from tools.autoflash import kinds
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "run.log"
            (Path(tmp) / fault_suite.READOUT).write_bytes(b"tar")
            for kind in (kinds.SONOFF_S20, kinds.SONOFF_S61):
                with mock.patch.object(fault_suite.fault_verdicts, "readout_problems", return_value=[]) as judged:
                    instance = SimpleNamespace(kind=kind, runs=lambda: [run])
                    self.assertEqual(fault_suite.readout_problems(instance), [])
                judged.assert_called_once_with(b"tar", kind.family)

    def test_the_button_pressed_is_the_one_on_the_board_of_the_device_emulated(self):
        from tools.autoflash import kinds
        self.assertEqual(fault_suite.board_inputs(kinds.find("sonoff-s61"))["buttons"], (9,))
        self.assertEqual(fault_suite.board_inputs(kinds.find("sonoff-basic-1gs"))["buttons"], (6,))

    def test_a_device_with_no_board_has_no_button_pressed(self):
        import io
        from contextlib import redirect_stdout
        from unittest import mock
        log = ("[10:00:00] === run started ===\n[10:00:01]     Relay: Switches (meter unchanged)\n"
               "[10:00:02]     Checks passed: True\n")
        device = mock.Mock(stops=never_stopped(), all_runs=list, last_state=lambda: {"inputs": {"device_kind": "sonoff-basic-1gs"}},
                           dhcp_names=lambda: ["autoflash-recovery-CDEF", "esphome-abcdef"], last_log=lambda: log,
                           name_problems=lambda target: [])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "OUT", Path(tmp)), \
                mock.patch.object(fault_suite, "Instance", return_value=device), \
                mock.patch.object(fault_suite, "board_inputs", return_value={"buttons": (), "switches": ()}), \
                mock.patch.object(fault_suite, "inputs_problem") as pressed, \
                mock.patch.object(fault_suite, "converted", return_value=True), redirect_stdout(io.StringIO()) as out:
            self.assertEqual(fault_suite.check_way(1, ("sonoff>esphome",)), 0)
        pressed.assert_not_called()
        self.assertEqual(out.getvalue(), "PASS  sonoff>esphome\n")

    def test_each_of_its_routes_is_one_the_tool_has(self):
        for way in fault_suite.CHECK_WAYS:
            for route in way:
                source, target = route.split(">")
                if target != "readout":   # a command of its own
                    self.assertTrue(beken.steps_for(target, source), route)


class CarriedTests(unittest.TestCase):
    """Inching set in Sonoff's firmware and looked for on each firmware after:
    what the ESP8266's check has of its own is tested with it."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.instance = fault_suite.Instance(4)
        self.instance.state = Path(tmp.name)
        self.instance.lease = lambda: "192.0.2.53"
        self.instance.sh = mock.Mock(return_value=mock.Mock(stdout="ok high=0x4000000 enabled=0x4000000"))
        for patch in (mock.patch.object(fault_suite, "OUT", Path(tmp.name)), mock.patch.object(fault_suite, "SAVED_AFTER", 0.0),
                      mock.patch.object(fault_suite, "REPORTS_WITHIN", 0.0)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_every_kind_whose_inching_is_carried_has_it_set(self):
        self.assertEqual(fault_suite.CARRIED, "inching")   # the S61's
        code = "from tools.beken.emulator import fault_suite as s; print(s.STATS_DEVICE.key, s.CARRIED)"
        for kind in fault_suite.kinds.EVERY:
            if kind.family == "beken":
                done = subprocess.run([sys.executable, "-c", code], cwd=fault_suite.REPO, capture_output=True, text=True,
                                      check=True, env={**os.environ, "AUTOFLASH_BEKEN_EMU_FLASH_DEVICE": kind.key})
                self.assertEqual(done.stdout.split(), [kind.key, *(["inching"] if kind.inching else [])])
                # Interlock's no Beken kind's, so this check has no way to ask for it.
                self.assertFalse(kind.interlock, kind.key)

    def test_it_is_set_at_the_stub_on_the_devices_own_router(self):
        from tools.repo import emulator_check
        (self.instance.state / "stub-reported.json").write_text('{"1000abcdef": {"params": {}}}', encoding="utf-8")
        for said in (None, "it was not taken (400)"):
            with mock.patch.object(emulator_check, "taken_in_app", return_value=said) as taken:
                self.assertEqual(fault_suite.set_in_app(self.instance, fault_suite), said)
            container, checkout, env, deviceid, params, _ = taken.call_args.args
            self.assertEqual((container, checkout, deviceid), (self.instance.device, "/work", "1000abcdef"))
            self.assertEqual(env, {"SSL_CERT_FILE": "/state/ca.crt", "AUTOFLASH_EWELINK_API_BASE": "https://192.0.2.1"})
            self.assertEqual(params, ({"pulses": [{"outlet": 0, "pulse": "on", "switch": "off",
                                                   "width": emulator_check.GOES_OFF}]},))
        self.instance.lease = lambda: None
        self.assertEqual(fault_suite.set_in_app(self.instance, fault_suite), "the device has no address")

    def test_back_on_sonoffs_firmware_it_must_report_it_as_it_was_set(self):
        wanted = fault_suite.carried_params(fault_suite)
        said = {"action": "update", "userAgent": "device", "params": {"offBrightness": 50}}

        def told(pulses):
            return f"01:18:30.872 192.0.2.53:62637 ws <- {json.dumps({**said, 'params': {**said['params'], **pulses}})}\n".encode()
        other = {"pulses": [{**wanted["pulses"][0], "width": 500}]}
        self.instance.since = len(told(wanted))
        for since, problem in ((wanted, None), (other, other), ({}, {})):
            self.instance.stub_said = lambda since=since: told(wanted) + told(since)
            for route in ("openbeken>sonoff", "sonoff>readout", "sonoff>refused"):
                self.assertEqual(fault_suite.carried_problem(self.instance, route, "", fault_suite), problem if problem is None
                                 else f"it reports {json.dumps(problem)}, not {json.dumps(wanted)}")

    def test_as_backed_up_it_is_another_time_or_no_interlock(self):
        from tools.repo import emulator_check
        now, backed_up = (fault_suite.carried_params(fault_suite, then) for then in (False, True))
        self.assertEqual([each["pulses"][0]["width"] for each in (now, backed_up)],
                         [emulator_check.GOES_OFF, emulator_check.BEFORE_READOUT])
        self.assertEqual(len({emulator_check.GOES_OFF, emulator_check.BEFORE_READOUT, emulator_check.MOVED_INCHING}), 3)
        with mock.patch.object(fault_suite, "CARRIED", "interlock"):
            self.assertEqual([fault_suite.carried_params(fault_suite, then) for then in (False, True)],
                             [{"lock": 1}, {"lock": 0}])
        with mock.patch.object(fault_suite, "params_in_app", return_value=None) as given:
            fault_suite.set_in_app(self.instance, fault_suite, backed_up=True)
        self.assertEqual(given.call_args.args[3], backed_up)
        # Sonoff's firmware with the time before the readout, where the one after is wanted, or the other way round.
        self.instance.stub_said = lambda: b"01:18:30.872 192.0.2.53:62637 ws <- " + json.dumps(
            {"action": "update", "userAgent": "device", "params": backed_up}).encode() + b"\n"
        self.assertIsNone(fault_suite.carried_problem(self.instance, "sonoff>readout", "", fault_suite, True))
        self.assertEqual(fault_suite.carried_problem(self.instance, "esphome>sonoff", "", fault_suite),
                         f"it reports {json.dumps(backed_up)}, not {json.dumps(now)}")

    def looked(self, route, then, answers=True):
        """The device carried_problem judges, and what it is asked."""
        from tools.repo import emulator_check
        judged = []

        def look(device, *asked, **named):
            self.look_at(device.changes, 1)
            judged.append((device, asked, named))
            return "what it finds"
        with mock.patch.object(emulator_check.Device, "answers", return_value=answers), \
                mock.patch.object(emulator_check.InchingDevice, "problem", look):
            found = fault_suite.carried_problem(self.instance, route, then, fault_suite)
        return found, *(judged[0] if judged else ())

    def test_each_firmware_must_have_what_the_one_before_it_was_left_with(self):
        # A move's: another time than the backup's, which must not be taken for it.
        from tools.repo import emulator_check
        self.assertNotEqual(emulator_check.GOES_OFF, emulator_check.MOVED_INCHING)
        for way in fault_suite.CONVERTED_WAYS:
            has = emulator_check.GOES_OFF
            for route, then in zip(way, way[1:]):
                if route == "sonoff>readout":
                    continue   # left on Sonoff's firmware (below)
                with self.subTest(route):
                    left = 0 if then.endswith(">sonoff") else emulator_check.MOVED_INCHING
                    found, device, asked, named = self.looked(route, then)
                    self.assertEqual((found, asked, named), ("what it finds", ([1], has), {"timed": True, "left": left}))
                    self.assertEqual((device.address, device.firmware, device.pins, device.way),
                                     ("192.0.2.53", route.split(">")[1], {"1": 26}, True))
                    self.assertEqual({pins for _, pins in device.changes()}, {1 << 26})
                    log = fault_suite.OUT / f"check-{route.replace('>', '-')}-inching.log"
                    self.assertIn("looks at the pins", log.read_text(encoding="utf-8"))
                    has = left
        self.assertFalse([thread for thread in threading.enumerate() if isinstance(thread, fault_suite.PinLooks)])

    def test_a_device_with_no_address_or_no_answer_fails(self):
        self.assertEqual(self.looked("sonoff>openbeken", "", answers=False), ("the device did not answer",))
        self.instance.lease = lambda: None
        self.assertEqual(self.looked("sonoff>openbeken", ""), ("the device has no address",))

    def look_at(self, changes, count):
        """Until `changes` has `count` looks, a few milliseconds' work here."""
        deadline = time.monotonic() + 30
        while len(changes()) < count:
            self.assertLess(time.monotonic(), deadline, "the pins are no longer looked at")
            time.sleep(0.01)

    def test_the_output_pins_are_read_on_the_control_port(self):
        instance = fault_suite.Instance(4)
        for said, levels in (("ok high=0x8030 enabled=0x9030", 0x8030), ("no answer", None)):
            with self.subTest(said):
                instance.sh = mock.Mock(return_value=mock.Mock(stdout=said))
                self.assertEqual(fault_suite.output_levels(instance), levels)
        instance.sh.assert_called_with("control", "outputs", timeout=60)

    def test_a_look_that_reads_nothing_or_too_late_is_none(self):
        said = iter([None, subprocess.TimeoutExpired("control", 60), 0x20])

        def levels(_instance):
            found = next(said, 0x20)
            if isinstance(found, Exception):
                raise found
            return found
        with mock.patch.object(fault_suite, "output_levels", side_effect=levels), \
                fault_suite.PinLooks(self.instance) as looks:
            self.look_at(looks.seen, 2)
        self.assertEqual({pins for _, pins in looks.seen()}, {0x20})

    def test_how_far_apart_the_looks_were_is_said(self):
        looks = fault_suite.PinLooks(self.instance)
        self.assertEqual(looks.apart(), "0 looks at the pins, none after another")
        looks.looks = [(10.0, 0), (10.1, 0), (10.25, 0), (14.0, 0)]
        self.assertEqual(looks.apart(),
                         "4 looks at the pins, half of them within 0.15 s of the last, the longest 3.75 s")


class SetUpTests(unittest.TestCase):
    """What OpenBeken's driver set up (set_up_problem), as a readout's build
    of an earlier release left its settings, which the driver took for good."""

    def found(self, kind, calibration="stock store", start=-1, lease="192.0.2.53"):
        settings = bytearray(0x1000)
        at = fault_suite.START_VALUES + 2 * fault_suite.RELAY_CHANNEL
        settings[at:at + 2] = start.to_bytes(2, "little", signed=True)
        instance = SimpleNamespace(lease=lambda: lease)
        with mock.patch.object(fault_suite, "STATS_DEVICE", kind), \
                mock.patch.object(fault_suite.openbeken, "calibration_state", return_value=calibration), \
                mock.patch.object(fault_suite.openbeken, "read_flash", return_value=bytes(settings)) as read:
            problem = fault_suite.set_up_problem(instance)
            if isinstance(start, int) and not problem:
                read.assert_called_once_with("192.0.2.53", fault_suite.OPENBEKEN_SETTINGS, 0x1000)
            read.side_effect = ConnectionResetError("gone")
            self.assertIsNotNone(fault_suite.set_up_problem(instance))
        return problem

    def test_the_stock_calibration_and_a_relay_that_comes_back_as_it_was_are_right(self):
        s61, basic = fault_suite.kinds.SONOFF_S61, fault_suite.kinds.SONOFF_BASIC_1GS
        self.assertIsNone(self.found(s61))
        self.assertIsNone(self.found(basic, calibration=None))   # no meter
        self.assertEqual(self.found(s61, start=0), "its relay starts at 0, not as it was (-1)")
        for said in ("not the stock store's", "missing", None):
            self.assertEqual(self.found(s61, calibration=said),
                             f"its meter's calibration is {said or 'not said'}, not the stock store's")
        self.assertEqual(self.found(s61, lease=None), "the device has no address")

    def test_a_way_whose_openbeken_was_not_set_up_has_failed(self):
        device = mock.Mock(stops=never_stopped(), all_runs=list, last_state=dict, name_problems=lambda target: [],
                           last_log=lambda: "[10:00:00] === run started ===\n[10:00:02]     Checks passed: True\n")
        for problem in ("wrong", None):
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "OUT", Path(tmp)), \
                    mock.patch.object(fault_suite, "Instance", return_value=device), \
                    mock.patch.object(fault_suite, "CARRIED", ""), \
                    mock.patch.object(fault_suite, "inputs_problem", return_value=None), \
                    mock.patch.object(fault_suite, "meter_demand", return_value=None), \
                    mock.patch.object(fault_suite, "converted", return_value=True), \
                    mock.patch.object(fault_suite.emulator_stats, "check_run"), \
                    mock.patch.object(fault_suite, "set_up_problem", return_value=problem) as looked, \
                    contextlib.redirect_stdout(io.StringIO()) as out:
                status = fault_suite.check_way(4, ("sonoff>openbeken", "openbeken>esphome"))
            self.assertEqual((status, looked.call_count), (1 if problem else 0, 1))
            self.assertIn(f"{'FAIL' if problem else 'PASS'}  sonoff>openbeken, set up by its driver", out.getvalue())


class TwoPinRelayTests(unittest.TestCase):
    """A relay two pins drive (board.py's pull_in), held to Sonoff's steps on
    its pins."""
    BASIC = fault_suite.kinds.SONOFF_BASIC_1GS

    def way(self, kind, routes, found=None):
        """What the check of `kind` says along `routes`, and what it looked at
        the two pins for: `found`, what is wrong on the firmware it names."""
        log = "[10:00:00] === run started ===\n[10:00:02]     Checks passed: True\n"
        device = mock.Mock(stops=never_stopped(), all_runs=list, last_state=lambda: {"inputs": {"device_kind": kind.key}}, last_log=lambda: log,
                           name_problems=lambda target: [])
        looked = []

        def look(_instance, name):
            looked.append(name)
            return "wrong" if name.split("-")[-1] == found else None
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "OUT", Path(tmp)), \
                mock.patch.object(fault_suite, "Instance", return_value=device), \
                mock.patch.object(fault_suite, "STATS_DEVICE", kind), mock.patch.object(fault_suite, "CARRIED", ""), \
                mock.patch.object(fault_suite, "inputs_problem", return_value=None), \
                mock.patch.object(fault_suite, "converted", return_value=True), \
                mock.patch.object(fault_suite, "meter_demand", return_value=None), \
                mock.patch.object(fault_suite, "pull_in_problem", side_effect=look), \
                mock.patch.object(fault_suite, "set_up_problem", return_value=None), \
                mock.patch.object(fault_suite, "readout_way_problems", return_value=[]), \
                mock.patch.object(fault_suite, "copy_problem", return_value=None), \
                contextlib.redirect_stdout(io.StringIO()) as out:
            status = fault_suite.check_way(4, routes)
        return status, out.getvalue().splitlines(), looked

    def test_sonoffs_firmware_is_looked_at_before_the_first_conversion_and_every_firmware_after(self):
        for routes in fault_suite.CONVERTED_WAYS:
            status, said, looked = self.way(self.BASIC, routes)
            self.assertEqual(status, 0, said)
            self.assertEqual(looked, ["4-sonoff", *(route.replace(">", "-").replace("readout", "sonoff") for route in routes)])
            right = f"its relay's two pins: {fault_suite.PULLED_IN}"
            self.assertEqual([line for line in said if line.endswith(right)],
                             [f"PASS  {what}, {right}" for what in (f"{routes[0]}, before it", *routes)])

    def test_a_way_whose_firmware_drives_them_otherwise_has_failed(self):
        status, said, looked = self.way(self.BASIC, ("sonoff>openbeken",), found="sonoff")
        self.assertEqual((status, said, looked),
                         (1, ["FAIL  sonoff>openbeken, before it, its relay's two pins: wrong"], ["4-sonoff"]))
        status, said, looked = self.way(self.BASIC, ("sonoff>openbeken", "openbeken>esphome"), found="openbeken")
        self.assertEqual((status, said[-1], looked), (1, "FAIL  sonoff>openbeken, its relay's two pins: wrong",
                                                      ["4-sonoff", "sonoff-openbeken"]))

    def test_a_relay_one_pin_drives_is_not_looked_at(self):
        for kind in fault_suite.kinds.EVERY:
            self.assertEqual(fault_suite.pull_in_pins(kind), (26, 24) if kind is self.BASIC else None, kind.key)
        self.assertEqual(self.way(fault_suite.kinds.SONOFF_S61, ("sonoff>openbeken",))[2], [])
        self.assertEqual(fault_suite.relay_pins(self.BASIC), {1: 24}, "the pin that shows it")
        self.assertEqual(fault_suite.relay_pins(fault_suite.kinds.SONOFF_S61), {1: 26})

    def looked(self, firmware, taken=None, answers=True, back=True, found=None):
        """pull_in_problem's own work, and the PullInDevice it asks, with the
        params the app sent as it is told on, off, and the power cut."""
        from tools.beken.emulator import pin_trace
        from tools.repo import emulator_check
        sent, devices = [], []

        def judge(device, press, power_cut):
            devices.append(device)
            if firmware == "sonoff":
                device.ask(True, False)
            press()
            power_cut()
            return found
        with tempfile.TemporaryDirectory() as tmp:
            instance = fault_suite.Instance(4)
            instance.state = Path(tmp)
            instance.lease, instance.deviceid = (lambda: "192.0.2.53"), (lambda: "1000abcdef")
            (instance.state / "stub.log").write_bytes(b"12345")
            (instance.state / "stub-reported.json").write_text(
                '{"1000abcdef": {"params": {"switches": [{"outlet": 0, "switch": "on"}]}}}', encoding="utf-8")
            with mock.patch.object(fault_suite, "OUT", Path(tmp)), \
                    mock.patch.object(fault_suite, "STATS_DEVICE", self.BASIC), \
                    mock.patch.object(pin_trace, "Trace") as trace, \
                    mock.patch.object(fault_suite, "cut_power") as cut, \
                    mock.patch.object(instance, "ready", return_value=back), \
                    mock.patch.object(emulator_check, "taken_in_app",
                                      side_effect=lambda *given: sent.append(given[4]) or taken), \
                    mock.patch.object(emulator_check.Device, "answers", return_value=answers), \
                    mock.patch.object(emulator_check.Device, "press") as pressed, \
                    mock.patch.object(emulator_check.PullInDevice, "problem", judge):
                said = fault_suite.pull_in_problem(instance, f"openbeken-{firmware}")
            self.assertTrue(Path(tmp, f"check-openbeken-{firmware}-pins.log").is_file())
        trace.assert_called_once_with("autoflash-beken-emu-4")
        if devices:
            device, = devices
            self.assertIs(device.trace, trace.return_value.__enter__.return_value)
            self.assertEqual((device.pins, device.firmware), ((26, 24), firmware))
            self.assertEqual([call.args[1] for call in pressed.call_args_list], [6])
            cut.assert_called_once_with(instance, fault_suite.OFF_FOR)
            self.assertEqual(instance.since, 5, "online once it says so after the cut")
        return said, sent, devices

    def test_sonoffs_is_switched_as_the_app_does_with_its_state_kept_over_the_power_cut(self):
        said, sent, (device,) = self.looked("sonoff")
        self.assertIsNone(said)
        self.assertEqual(sent, [(fault_suite.KEEPS_ITS_STATE,),
                                tuple({"switches": [{"switch": on, "outlet": 0}]} for on in ("on", "off"))])

    def test_the_others_through_their_pages(self):
        for firmware in ("openbeken", "esphome"):
            said, sent, (device,) = self.looked(firmware)
            self.assertEqual((said, sent, device.ask), (None, [], device.switch))

    def test_what_is_wrong_is_said_and_a_device_that_does_not_answer_or_come_back_fails(self):
        self.assertEqual(self.looked("openbeken", found="left on")[0], "left on")
        self.assertEqual(self.looked("openbeken", back=False)[0], "the device did not come back after a power cut")
        self.assertEqual(self.looked("openbeken", answers=False)[::2], ("the device did not answer", []))
        self.assertEqual(self.looked("sonoff", taken="it was not taken (504)")[::2],
                         ("its power-on state set: it was not taken (504)", []))


class BadImageScenarioTests(unittest.TestCase):
    def test_each_step_that_sends_an_image_the_bootloader_installs_has_one_it_refuses(self):
        found = {sc["id"] for sc in fault_suite.scenarios() if sc["fault"] == "badimage" and sc["arg"] == "once"}
        self.assertEqual(found, {"sonoff>openbeken:B2:badimage-once", "sonoff>esphome:B2:badimage-once",
                                 "sonoff>openbeken:N3:badimage-once", "sonoff>esphome:N2:badimage-once",
                                 "installer>openbeken:N3:badimage-once", "installer>esphome:N2:badimage-once",
                                 "installer>sonoff:N4:badimage-once", "openbeken>esphome:O1:badimage-once",
                                 "sonoff>readout:start:badimage-once"})

    def outcome(self, arg, *events, said="", step="B2"):
        sc = {"id": "x", "route": "sonoff>openbeken", "step": step, "fault": "badimage", "arg": arg, "at": 40}
        instance = SimpleNamespace(tool=lambda *a, **k: None, last_state=dict, all_events=lambda: happened(*events),
                                   run_texts=lambda: [said])
        with mock.patch.object(fault_suite, "finish"), mock.patch.object(fault_suite, "converted", return_value=True):
            return fault_suite.bad_image_scenario(instance, sc, "openbeken", Path("tool.log"), {})["verdict"]

    def test_it_hears_the_run_send_the_image_again(self):
        # The run's own word that it went back to the step (runner.execute, output.EVENTS).
        self.assertEqual(self.outcome("once", ("began", {"step": "B2"})), "FAIL")
        self.assertEqual(self.outcome("once", ("again", {"step": "B4", "restarted": False})), "FAIL")
        self.assertEqual(self.outcome("once", ("again", {"step": "B2", "restarted": False})), "PASS")
        # Restarted by the run itself, where that is what is tested.
        self.assertEqual(self.outcome("restart", ("again", {"step": "B2", "restarted": False})), "FAIL")
        self.assertEqual(self.outcome("restart", ("again", {"step": "B2", "restarted": False}),
                                      ("again", {"step": "B2", "restarted": True})), "PASS")

    def test_at_b2_the_installer_sent_again_back_on_sonoffs_firmware_is_sent_again(self):
        said = "    Back on its Sonoff firmware: sending the installer again (attempt 1 of 3)."
        self.assertEqual(self.outcome("once", said=said), "PASS")
        self.assertEqual(self.outcome("once", said=said, step="N3"), "FAIL")
        from tools.autoflash.routes.espressif import installer
        import inspect
        self.assertIn(fault_suite.INSTALLER_AGAIN, inspect.getsource(installer.resend_if_gone_back))


class NamedRunTests(unittest.TestCase):
    """A run names the device it is for (--device-mac) only where its
    scenario says so (`named`), on either engine: a person's usually names
    none. A readout never does."""

    def args(self, target="esphome", **given):
        instance = fault_suite.Instance(3, fault_suite.batch_workers.Workers(say=lambda line: None))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "look_before_run"), \
                mock.patch.object(fault_suite.subprocess, "Popen") as popen, \
                mock.patch.object(instance, "mac", return_value="12:34:56:ab:cd:ef"):
            instance.named = given.pop("named_instance", False)
            instance.tool(target, Path(tmp, "tool.log"), **given)
        return popen.call_args.args[0]

    def test_a_run_names_its_device_only_where_asked(self):
        self.assertNotIn("--device-mac", self.args())
        self.assertEqual(self.args(named=True)[-2:], ["--device-mac", "12:34:56:ab:cd:ef"])
        self.assertEqual(self.args(named_instance=True)[-2:], ["--device-mac", "12:34:56:ab:cd:ef"])
        self.assertNotIn("--device-mac", self.args(named_instance=True, named=False))
        self.assertNotIn("--device-mac", self.args("readout", named=True))

    def test_a_scenario_names_its_runs_device_only_where_it_says_so(self):
        for sc, named in (({}, False), ({"named": True}, True)):
            device = SimpleNamespace(stops=never_stopped(), reset=lambda start: None, account=lambda sc, folder: None,
                                     starts=containers("a"), start=lambda firmware: False, start_failed=None,
                                     dhcp_log=lambda: "", named=None, own_network_start=None)
            with self.subTest(sc=sc), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(fault_suite, "OUT", Path(tmp)), mock.patch.object(fault_suite, "MemoryWatch"), \
                    mock.patch.object(fault_suite, "RESULTS", Path(tmp, "results.jsonl")):
                fault_suite.run_scenario(device, {"id": "sonoff>esphome:B2:deviceoff-1", "route": "sonoff>esphome",
                                                  "step": "B2", "fault": "deviceoff", "arg": 1, "at": 40, **sc})
            self.assertIs(device.named, named)
            self.assertIs(device.own_network_start, False)   # no start of the Beken suite's is so


class UnnamedScenarioTests(unittest.TestCase):
    """A run unattended begun anew on a device left on the installer, up on
    its own network, naming no device: it stops, nothing filed, and the run
    named after converts it."""

    STOP = ("STOPPED: nothing was found on your network, ... Nothing has been done: this\n"
            "run may be for another device. To carry on with that one, run this again with --device-mac")

    def outcome(self, said, filed=(), converted=True):
        names = []
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "tool.log")
            log.write_text(said, encoding="utf-8")
            instance = SimpleNamespace(tool=lambda target, log, new, named: names.append((new, named)),
                                       runs=lambda: [Path(path) for path in filed],
                                       mac=lambda: "12:34:56:ab:cd:ef")
            with mock.patch.object(fault_suite, "finish"), \
                    mock.patch.object(fault_suite, "converted", return_value=converted):
                outcome = fault_suite.unnamed_scenario(instance, "sonoff", log, notes := {})
        return outcome["verdict"], names, notes

    def test_it_stops_then_named_it_converts(self):
        # Its stopped run filed as unidentified, as seen: not under the device.
        verdict, names, notes = self.outcome(self.STOP, ("devices/unidentified/runs/1/run.log",))
        self.assertEqual((verdict, names), ("PASS", [(True, False), (True, True)]))
        self.assertEqual(notes, {"stopped_unnamed": True, "filed_unnamed": 0})
        self.assertEqual(self.outcome(self.STOP, converted=False)[0], "FAIL")

    def test_one_that_went_on_or_filed_a_run_did_not_stop(self):
        for said, filed in (("Converted", ()), (self.STOP, ("devices/12-34-56-ab-cd-ef/runs/1/run.log",))):
            with self.subTest(said=said):
                verdict, names, _ = self.outcome(said, filed)
                self.assertEqual((verdict, names), ("FAIL-NOT-STOPPED", [(True, False)]))


class SafeModeScenarioTests(unittest.TestCase):
    """safemode-ten: ESPHome cut at each start until it is in safe mode, then
    the tool - which must find it so and wait it out, as on an S60."""

    def test_each_route_from_esphome_has_one_as_the_espressif_suites(self):
        found = {sc["id"] for sc in fault_suite.scenarios() if sc["fault"] == "safemode"}
        self.assertEqual(found, {"esphome>openbeken:start:safemode-ten", "esphome>sonoff:start:safemode-ten"})

    def outcome(self, starts, said, converted=True):
        """`starts`: the ports open at each start's looks; `said`: the first run's words."""
        looks = iter(starts)
        cycled = []
        instance = SimpleNamespace(power=cycled.append, lease=lambda: "192.0.2.60", tool=lambda *a, **k: None,
                                   last_state=dict, run_texts=lambda: [said])
        with mock.patch.object(fault_suite, "ports_open", side_effect=lambda host, *ports: next(looks) & set(ports)), \
                mock.patch.object(fault_suite.time, "sleep"), mock.patch.object(fault_suite, "finish"), \
                mock.patch.object(fault_suite, "recover"), \
                mock.patch.object(fault_suite, "converted", return_value=converted):
            notes = {}
            result = fault_suite.safe_mode_scenario(
                instance, {"id": "x", "route": "esphome>openbeken", "step": "start", "fault": "safemode",
                           "arg": "ten", "at": 40}, "openbeken", Path("tool.log"), notes)["verdict"]
        return result, len(cycled), notes

    # Each start: its update service answers, then a look for its page.
    NORMAL = [{8892}, {80, 8892}]
    SAFE = [{8892}, {8892}, {8892}]

    def test_safe_mode_seen_and_waited_out_passes(self):
        result, cuts, notes = self.outcome(self.NORMAL * 2 + self.SAFE, "ESPHome in safe mode, after starting")
        self.assertEqual((result, cuts, notes["safemode_cuts"]), ("PASS", 3, 3))

    def test_a_run_that_took_it_for_sonoffs_firmware_fails(self):
        self.assertEqual(self.outcome(self.SAFE, "on Sonoff's firmware: asking eWeLink")[0], "FAIL-TAKEN-FOR-SONOFF")

    def test_a_run_that_found_esphome_itself_again_came_too_late(self):
        # The emulator's safe mode lasts about a minute: its clock runs ahead.
        said = "This run is for the device at 192.0.2.60 (esphome-7a1ec8), running ESPHome."
        self.assertEqual(self.outcome(self.SAFE, said)[0], "MISTIMED")

    def test_never_in_safe_mode_is_not_fired(self):
        self.assertEqual(self.outcome(self.NORMAL * fault_suite.SAFE_MODE_CUTS, "")[0], "NOT-FIRED")


class OwnBuildScenarioTests(unittest.TestCase):
    """ownbuild-replaced: a build of its own put on the device, as a builder
    that adopted it would; then the tool, as the Espressif suite has it."""

    def test_one_from_esphome_as_the_espressif_suites(self):
        self.assertEqual([sc["id"] for sc in fault_suite.scenarios() if sc["fault"] == "ownbuild"],
                         ["esphome>esphome:start:ownbuild-replaced"])

    def outcome(self, builds, said="It is a build of its own, adopted into an ESPHome builder", converted=True):
        """`builds`: what the device says it was built at, each time it is asked."""
        published = fault_suite.beken_images.pin(fault_suite.STATS_DEVICE, "esphome")["built"]
        own = "2000-01-01 01:00:00 +0000"
        builds = iter([published, *(own if build == "own" else published for build in builds)])
        runs = []
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "tool.log")

            def tool(target, log_path, new=False, more=()):
                runs.append(more)
                with open(log_path, "a", encoding="utf-8") as out:
                    out.write(said if not more else "Update complete!")
            instance = SimpleNamespace(tool=tool, lease=lambda: "192.0.2.60")
            with mock.patch.object(fault_suite.own_build, "beken", return_value=(b"uf2", own)), \
                    mock.patch.object(fault_suite.esphome_ota, "upload") as upload, \
                    mock.patch.object(fault_suite, "esphome_now",
                                      side_effect=lambda _: (next(builds), "stock store")), \
                    mock.patch.object(fault_suite.time, "sleep"), mock.patch.object(fault_suite, "finish"), \
                    mock.patch.object(fault_suite.time, "monotonic", side_effect=itertools.count(0, 10)), \
                    mock.patch.object(fault_suite, "recover"), \
                    mock.patch.object(fault_suite, "converted", return_value=converted):
                notes = {}
                outcome = fault_suite.own_build_scenario(instance, log, notes)
        return outcome, runs, notes, upload

    def test_left_be_then_replaced_passes_judged_as_an_update(self):
        outcome, runs, notes, upload = self.outcome(["own", "own", "published"])
        self.assertEqual((outcome["verdict"], outcome["route"]), ("PASS", "outdated>esphome"))
        self.assertEqual(runs, [(), ("--replace-own-build",)])
        self.assertEqual(upload.call_args.kwargs["port"], 8892)
        self.assertTrue(notes["refused"])

    def test_not_said_to_be_its_own_fails(self):
        outcome = self.outcome(["own", "own", "published"], said="nothing to convert.")[0]
        self.assertEqual(outcome["verdict"], "FAIL-NOT-REFUSED")

    def test_still_its_own_after_the_replace_fails(self):
        self.assertEqual(self.outcome(["own", "own", "own"])[0]["verdict"], "FAIL-NOT-REPLACED")

    def test_a_build_of_its_own_that_never_started_is_not_fired(self):
        outcome, runs, _, _ = self.outcome(["published"] * 200)
        self.assertEqual((outcome["verdict"], runs), ("NOT-FIRED", []))


class AnotherDeviceTests(unittest.TestCase):
    """A Beken device's flash other than the S61's (AUTOFLASH_BEKEN_EMU_FLASH_DEVICE)
    is judged as that device: the release it must end on, the ESPHome that is
    this project's, the build of its own and the stale record planted. The
    update scenarios still start from the S61's conversions by an earlier
    release (EARLIER_SAVED), which had no other Beken kind."""

    KIND = fault_suite.kinds.SONOFF_BASIC_1GS

    def setUp(self):
        patched = mock.patch.object(fault_suite, "STATS_DEVICE", self.KIND)
        patched.start()
        self.addCleanup(patched.stop)

    def test_it_must_end_on_its_own_release(self):
        for firmware in fault_suite.BUILT_HERE:
            with self.subTest(firmware=firmware):
                own = beken.published_version(self.KIND, firmware)
                self.assertEqual(fault_suite.latest(firmware), own)
                self.assertNotEqual(own, beken.published_version(fault_suite.kinds.SONOFF_S61, firmware))

    def test_its_own_esphome_is_this_projects(self):
        device = SimpleNamespace(lease=lambda: "192.0.2.50")
        ours = {"project_name": self.KIND.esphome_project, "project_version": "2026.10.0-3"}
        with mock.patch.object(fault_suite.esphome, "api_device_info", return_value=ours):
            self.assertEqual(fault_suite.release_of(device, "esphome"), "2026.10.0-3")
        s61 = dict(ours, project_name=fault_suite.kinds.SONOFF_S61.esphome_project)
        with mock.patch.object(fault_suite.esphome, "api_device_info", return_value=s61), \
                mock.patch.object(fault_suite.time, "sleep"):
            self.assertIsNone(fault_suite.release_of(device, "esphome"))

    def test_its_build_of_its_own_is_made_from_its_published_esphome(self):
        pin = fault_suite.beken_images.pin(self.KIND, "esphome")
        with mock.patch.object(fault_suite, "esphome_now", return_value=(pin["built"], "stock store")), \
                mock.patch.object(fault_suite.own_build, "beken", return_value=(b"uf2", "own")) as made, \
                mock.patch.object(fault_suite.esphome_ota, "upload", side_effect=OSError("off")):
            outcome = fault_suite.own_build_scenario(SimpleNamespace(lease=lambda: "192.0.2.60"), Path("tool.log"), {})
        self.assertEqual(outcome["verdict"], "NOT-FIRED")
        image, built, name = made.call_args.args
        self.assertEqual((image, built, name),
                         ((fault_suite.REPO / pin["file"]).read_bytes(), pin["built"], f"esphome-{self.KIND.key}"))

    def test_the_stale_record_planted_is_its_own(self):
        sc = next(sc for sc in fault_suite.scenarios() if sc["fault"] == fault_suite.STALE)
        self.assertEqual(fault_suite.stale_record(sc, {}, MAC).kind, self.KIND.key)


class DoubleCutTests(unittest.TestCase):
    """A double's second fault, in the run under way, as its step's data moves
    again after the first (second_cut)."""

    def cut(self, before, after, ended_after=None, arg="deviceoff-1", step="N2", ends=None, during=(), stale=()):
        """`before`, the run's events up to the first fault; `during`, those
        as it lasted; `stale`, those told just after it was over, of data
        counted before it (onward's fetch, output.MOVED_POLL); `after`, those
        once it is over, each as (name, fields)."""
        from unittest import mock
        now = time.time()
        earlier = ([dict(item, at=now - 10) for item in happened(*before)]
                   + [dict(item, at=now - 2) for item in happened(*during)])
        later = ([dict(item, at=now + 0.3) for item in happened(*stale)]
                 + [dict(item, at=now + 3600) for item in happened(*after)])
        looks = [0]

        def last_events():
            looks[0] += 1
            return earlier if looks[0] == 1 else earlier + later

        def poll():
            return 0 if ended_after is not None and looks[0] > ended_after else None
        instance = SimpleNamespace(last_events=last_events, state=Path("/nonexistent"))
        notes = {}
        sc = {"route": "sonoff>openbeken", "step": step, "at": 40, "fault": "double", "arg": arg}
        with mock.patch.object(fault_suite, "inject") as injected, mock.patch.object(fault_suite.time, "sleep"):
            done = fault_suite.second_cut(instance, SimpleNamespace(poll=poll), sc, notes, now - 5,
                                          ends or {"event": "done", "step": step})
        return done, notes, injected

    FIRST = [("began", {"step": "N2"}), ("moved", {"what": "esphome", "percent": 40})]

    def test_the_second_comes_as_the_data_moves_again_with_nothing_sent_again(self):
        # Seen: the installer's write rode out the first cut, nothing sent
        # again, and the step was over before a resend waited for a minute
        # would have been given up: no second cut, NOT-FIRED.
        done, notes, injected = self.cut(self.FIRST, [("moved", {"what": "esphome", "percent": 45}),
                                                      ("done", {"step": "N2"})])
        self.assertTrue(done)
        self.assertTrue(notes["second_cut"])
        injected.assert_called_once()
        self.assertEqual(injected.call_args.args[1:3], ("deviceoff", 1))

    def test_one_sent_again_gets_the_second_as_it_is_fetched_again(self):
        first = [("began", {"step": "B2"}), ("moved", {"what": "firmware", "percent": 40})]
        done, notes, injected = self.cut(first, [("resent", {"attempt": 2}),
                                                 ("moved", {"what": "firmware", "percent": 5})], step="B2")
        self.assertTrue(done)
        injected.assert_called_once()

    def test_an_outage_gets_the_second_as_the_device_fetches_on(self):
        done, _, injected = self.cut(self.FIRST, [("moved", {"what": "esphome", "percent": 45})], arg="outage-30")
        self.assertTrue(done)
        self.assertEqual(injected.call_args.args[1:3], ("outage", 30))

    def test_another_transfer_moving_is_not_the_step_going_on(self):
        # Seen: a readout's reader's own download taking the second at once,
        # the device still off.
        first = [("phase", {"phase": "read"}), ("moved", {"what": "read", "percent": 40})]
        done, _, injected = self.cut(first, [("moved", {"what": "download", "percent": 90}),
                                             ("phase", {"phase": "back"})],
                                     step="read", ends={"event": "phase", "phase": "back"})
        self.assertFalse(done)
        injected.assert_not_called()

    def test_moved_before_the_first_was_over_is_not_the_step_going_on(self):
        # A share told as the power went, say: from the moment it is back.
        done, _, injected = self.cut(self.FIRST, [("done", {"step": "N2"})],
                                     during=[("moved", {"what": "esphome", "percent": 45})])
        self.assertFalse(done)
        injected.assert_not_called()

    def test_a_share_told_just_after_the_fault_of_data_from_before_it_is_not_the_step_going_on(self):
        # Seen at openbeken>esphome:O1:double-deviceoff-1: onward's fetch
        # tells what the device fetched at its next look, 2 s on, and the
        # share it fetched before the cut, told 0.3 s into OpenBeken's start,
        # took the second though nothing had been fetched again.
        first = [("began", {"step": "O1"}), ("moved", {"what": "ESPHome", "percent": 40})]
        done, notes, injected = self.cut(first, [("done", {"step": "O1"})], step="O1",
                                         stale=[("moved", {"what": "ESPHome", "percent": 45})])
        self.assertFalse(done)
        self.assertNotIn("second_cut", notes)
        injected.assert_not_called()
        # Fetched again, and told later: the step going on.
        done, _, injected = self.cut(first, [("moved", {"what": "ESPHome", "percent": 50})], step="O1",
                                     stale=[("moved", {"what": "ESPHome", "percent": 45})])
        self.assertTrue(done)

    def test_another_transfer_told_as_the_first_lasted_is_not_the_one_it_landed_in(self):
        # The reader's own download, its share told as the device was off:
        # not the transfer the first landed in, whose moving again counts.
        first = [("phase", {"phase": "read"}), ("moved", {"what": "read", "percent": 40})]
        done, _, injected = self.cut(first, [("moved", {"what": "download", "percent": 95}),
                                             ("phase", {"phase": "back"})],
                                     during=[("moved", {"what": "download", "percent": 90})],
                                     step="read", ends={"event": "phase", "phase": "back"})
        self.assertFalse(done)
        injected.assert_not_called()

    def test_a_step_that_moves_no_data_gets_the_second_as_it_goes_on_to_its_own_moment(self):
        # Seen at unprobed>tasmota:L1:double-deviceoff-1 on the ESP8266: L1
        # moves no data, and the last transfer before it was B4's backup,
        # which never moved again - the second never came, NOT-FIRED. A
        # still step's second is its suite's AGAIN_AT, never that transfer.
        from unittest import mock
        first = [("moved", {"what": "backup", "percent": 100}), ("began", {"step": "N1"})]
        again = {("sonoff>openbeken", "N1", "deviceoff-1"): {"moved": 0, "what": "firmware"}}
        with mock.patch.object(fault_suite, "AGAIN_AT", again):
            done, notes, injected = self.cut(first, [("moved", {"what": "firmware", "percent": 5})], step="N1")
            self.assertTrue(done)
            self.assertTrue(notes["second_cut"])
            done, _, injected = self.cut(first, [("moved", {"what": "backup", "percent": 5}),
                                                 ("done", {"step": "N1"})], step="N1")
            self.assertFalse(done)
            injected.assert_not_called()
        # With none for it, a still step's double is never brought in its run.
        done, notes, injected = self.cut(first, [("moved", {"what": "backup", "percent": 5})], step="N1")
        self.assertFalse(done)
        self.assertNotIn("second_cut", notes)
        injected.assert_not_called()

    def test_the_step_over_first_leaves_it_to_the_next_run(self):
        done, notes, injected = self.cut(self.FIRST, [("done", {"step": "N2"})])
        self.assertFalse(done)
        self.assertNotIn("second_cut", notes)
        injected.assert_not_called()

    def test_the_step_done_as_the_first_lasted_leaves_it_to_the_next_run(self):
        # Its end told before the first was over is looked for too: data told
        # moving after is not the step going on.
        done, notes, injected = self.cut(self.FIRST, [("moved", {"what": "esphome", "percent": 45})],
                                         during=[("done", {"step": "N2"})])
        self.assertFalse(done)
        self.assertNotIn("second_cut", notes)
        injected.assert_not_called()

    def test_data_told_moving_after_the_run_ended_is_not_its_step_going_on(self):
        # Both in one look, the run's end told first: the share is not this
        # run's step going on, and the second would land after its run.
        done, notes, injected = self.cut(self.FIRST, [("ended", {}), ("moved", {"what": "esphome", "percent": 45})])
        self.assertFalse(done)
        self.assertNotIn("second_cut", notes)
        injected.assert_not_called()

    def test_a_run_that_ends_first_leaves_it_to_the_next(self):
        done, notes, injected = self.cut(self.FIRST, [], ended_after=3)
        self.assertFalse(done)
        self.assertNotIn("second_cut", notes)
        injected.assert_not_called()


class DoubleStepTests(unittest.TestCase):
    """A double at a conversion's step: its second looked for in the run under
    way until the step ends (second_cut), else brought in the run after."""

    def outcome(self, brought, later="reached", converts=True):
        """The scenario's outcome, its second brought in the run under way or
        not; `later`, its point in the run after; `converts`, whether a run
        after the first converts it."""
        from unittest import mock
        sc = {"id": "x", "route": "sonoff>esphome", "step": "N2", "fault": "double", "arg": "deviceoff-1", "at": 40}
        order = []
        instance = SimpleNamespace(tool=lambda *a, **k: order.append("run") or SimpleNamespace(poll=lambda: None),
                                   last_state=lambda: {}, last_log=lambda: "", runs=lambda: [], run_texts=list,
                                   last_events=list)
        converted = iter([False, True] if converts else [])

        def second(instance, run, sc, notes, cut_at, ends):
            order.append(("second_cut", ends))
            if brought:
                notes["second_cut"] = True
            return brought
        points = iter(["reached"])
        with mock.patch.object(fault_suite, "wait_for_step", return_value=True), \
                mock.patch.object(fault_suite, "at_point", side_effect=lambda *a, **k: next(points, later)), \
                mock.patch.object(fault_suite, "inject", side_effect=lambda *a, **k: order.append("fault")), \
                mock.patch.object(fault_suite, "second_cut", side_effect=second), \
                mock.patch.object(fault_suite, "finish"), mock.patch.object(fault_suite, "recover"), \
                mock.patch.object(fault_suite.time, "sleep"), \
                mock.patch.object(fault_suite, "converted", side_effect=lambda log: next(converted, converts)):
            notes = {}
            outcome = fault_suite.step_scenario(instance, sc, "esphome", Path("tool.log"), notes)
        return outcome, order, notes

    def test_the_second_is_looked_for_in_the_run_under_way_until_its_step_is_done(self):
        outcome, order, notes = self.outcome(brought=True)
        self.assertEqual(order, ["run", "fault", ("second_cut", {"event": "done", "step": "N2"}), "run"])
        self.assertTrue(notes["second_cut"])
        self.assertEqual(outcome["verdict"], "PASS")

    def test_the_step_over_first_the_run_after_brings_it(self):
        outcome, order, notes = self.outcome(brought=False)
        self.assertEqual(order, ["run", "fault", ("second_cut", {"event": "done", "step": "N2"}), "run", "fault"])
        self.assertTrue(notes["second_cut"])

    def test_a_second_never_come_is_not_fired_unless_the_run_failed(self):
        # It tried one fault, not two; a failure stands all the same.
        from unittest import mock
        outcome, _, notes = self.outcome(brought=False, later="missed")
        self.assertNotIn("second_cut", notes)
        self.assertEqual(outcome["verdict"], "NOT-FIRED")
        with mock.patch.object(fault_suite, "handling_verdict", return_value="FAIL-STOPPED"):
            self.assertEqual(self.outcome(brought=False, later="missed")[0]["verdict"], "FAIL-STOPPED")

    def test_a_second_never_come_in_a_run_that_never_converted_is_a_failure(self):
        # Nothing the tool's handling got wrong, and still never converted:
        # one fault tried, not two, but a failure stands.
        from unittest import mock
        with mock.patch.object(fault_suite, "handling_verdict", return_value=None):
            outcome, _, notes = self.outcome(brought=False, later="missed", converts=False)
        self.assertNotIn("second_cut", notes)
        self.assertEqual(outcome["verdict"], "FAIL")


class NotReadyTests(unittest.TestCase):
    """A device that never came online, judged as any other scenario is as to its emulator."""

    def not_ready(self, starts):
        sc = {"id": "sonoff>openbeken:B2:deviceoff-1", "route": "sonoff>openbeken", "step": "B2",
              "fault": "deviceoff", "arg": 1, "at": 40}
        with tempfile.TemporaryDirectory() as tmp:
            device = SimpleNamespace(stops=never_stopped(), reset=lambda start: None, account=lambda sc, folder: None, starts=starts,
                                     start=lambda firmware: False, start_failed=None, dhcp_log=lambda: "")
            with mock.patch.object(fault_suite, "OUT", Path(tmp)), mock.patch.object(fault_suite, "MemoryWatch"), \
                    mock.patch.object(fault_suite, "RESULTS", Path(tmp, "results.jsonl")):
                return fault_suite.run_scenario(device, sc)

    def test_one_whose_container_is_up_stays_not_ready(self):
        self.assertEqual(self.not_ready(containers("a"))["verdict"], "NOT-READY")

    def test_one_whose_container_never_came_up_is_the_harness_error_with_it_said(self):
        outcome = self.not_ready(containers(emulator_harness.GONE))
        self.assertEqual(outcome["verdict"], "HARNESS-ERROR")
        self.assertTrue(outcome["notes"]["emulator_never_up"])

    def test_one_whose_container_was_started_again_while_it_was_waited_for_is_not_judged_on_the_device(self):
        starts = containers("a", "b")
        starts.seen()   # as it came up, in start()
        outcome = self.not_ready(starts)
        self.assertEqual(outcome["verdict"], fault_verdicts.EMULATOR_RESTARTED)
        self.assertEqual(outcome["notes"]["verdict_before_restart"], "NOT-READY")


class NewRecordTests(unittest.TestCase):
    """A scenario begins with a record of its own: what an earlier one's
    emulator did is not held against it."""

    def test_a_reset_forgets_an_earlier_scenarios_restart_and_its_router_log(self):
        instance = fault_suite.Instance(2)
        instance.starts = containers("a", "b")
        instance.starts.seen()
        instance.starts.seen()
        self.assertTrue(instance.starts.outside)
        with mock.patch.object(instance, "stop"), mock.patch.object(fault_suite.folders, "clear"), \
                mock.patch.object(fault_suite.shutil, "copytree"), mock.patch.object(instance, "all_runs", return_value=[]), \
                mock.patch.object(Path, "mkdir"), mock.patch.object(Path, "write_text"):
            instance.reset("sonoff")
        self.assertFalse(instance.starts.outside)
        # The container's own log now is another run's, where one is up on this computer.
        with mock.patch.object(fault_suite.emulator_harness, "container_file", return_value=""):
            self.assertEqual(instance.starts.dhcp_log().count("\n"), 0)

    def test_a_reset_whose_stop_fails_is_judged_a_stop_not_confirmed_not_a_device_never_up(self):
        # A fresh scenario whose own stop Docker did not confirm, the device gone at the look at the end: through
        # the harness's one method for the suite's own stops, and the verdict names the stop.
        instance = fault_suite.Instance(2)
        silent = emulator_harness.DockerSilent("Docker did not answer stopping x")
        notes: dict = {}
        with mock.patch.object(instance, "stop", side_effect=silent) as stop, \
                mock.patch.object(fault_suite.emulator_harness, "container_identity", return_value=emulator_harness.GONE), \
                mock.patch.object(fault_suite.emulator_harness, "container_file", return_value=""), \
                mock.patch.object(emulator_harness.EmulatorStarts, "stopped_by_suite", autospec=True,
                                  side_effect=emulator_harness.EmulatorStarts.stopped_by_suite) as own_stop, \
                self.assertRaises(emulator_harness.DockerSilent) as raised:
            instance.reset("sonoff")
        own_stop.assert_called_once_with(instance.starts, stop)
        with mock.patch.object(fault_suite.emulator_harness, "container_identity", return_value=emulator_harness.GONE), \
                mock.patch.object(fault_suite.emulator_harness, "container_file", return_value=""), \
                tempfile.TemporaryDirectory() as tmp:
            verdict = fault_suite.fault_verdicts.judged_error(instance.starts, "a", raised.exception, notes,
                                                              Path(tmp, "results.jsonl"), "ERROR")
        self.assertEqual(verdict, "HARNESS-ERROR")
        self.assertTrue(notes["emulator_stop_unconfirmed"])
        self.assertNotIn("emulator_never_up", notes)

    def test_a_bug_of_the_suites_own_before_its_device_came_up_is_an_error_not_a_device_never_up(self):
        # The batch's catch-all with no look made yet: no emulator_never_up, and not a HARNESS-ERROR.
        instance = fault_suite.Instance(2)
        notes: dict = {}
        with mock.patch.object(fault_suite.emulator_harness, "container_identity",
                               return_value=emulator_harness.GONE), \
                mock.patch.object(fault_suite.emulator_harness, "container_file", return_value=""), \
                tempfile.TemporaryDirectory() as tmp:
            verdict = fault_suite.fault_verdicts.judged_error(instance.starts, "a", KeyError("a bug"), notes,
                                                              Path(tmp, "results.jsonl"), "ERROR")
        self.assertEqual(verdict, "ERROR")
        self.assertNotIn("emulator_never_up", notes)

    def test_a_device_script_that_fails_keeps_why_and_the_scenario_raises_it_as_the_harnesss(self):
        for failure in (subprocess.CalledProcessError(3, ["beken-emu.sh", "device"], stderr="no such image\n"),
                        subprocess.TimeoutExpired(["beken-emu.sh", "device"], 600)):
            with self.subTest(failure=failure):
                instance = fault_suite.Instance(2)
                with mock.patch.object(instance, "sh", side_effect=failure), \
                        mock.patch.object(instance.crew, "register"), \
                        mock.patch.object(instance, "ready") as ready:
                    self.assertFalse(instance.start("sonoff"))
                ready.assert_not_called()
                self.assertIn("beken-emu.sh device failed", instance.start_failed)
                self.assertIn("no such image" if isinstance(failure, subprocess.CalledProcessError) else "600",
                              instance.start_failed)
                # Through run_scenario's raise to the batch's catch-all: HARNESS-ERROR, the reason in its notes.
                sc = {"id": "a", "route": "sonoff>readout", "step": "read", "fault": "none", "arg": 0}
                with tempfile.TemporaryDirectory() as tmp, \
                        mock.patch.object(fault_suite, "OUT", Path(tmp)), mock.patch.object(fault_suite, "MemoryWatch"), \
                        mock.patch.object(instance, "reset"), mock.patch.object(instance, "account"), \
                        mock.patch.object(instance, "start", return_value=False), \
                        self.assertRaises(emulator_harness.DockerSilent) as raised:
                    fault_suite.run_scenario(instance, sc)
                self.assertIn("beken-emu.sh device failed", str(raised.exception))
                notes: dict = {}
                with tempfile.TemporaryDirectory() as tmp:
                    verdict = fault_suite.fault_verdicts.judged_error(containers("a"), "a", raised.exception, notes,
                                                                      Path(tmp, "results.jsonl"), "ERROR")
                self.assertEqual(verdict, "HARNESS-ERROR")
                self.assertIn("beken-emu.sh device failed", notes["error"])

    def test_a_device_script_that_works_leaves_no_reason(self):
        instance = fault_suite.Instance(2)
        instance.start_failed = "an earlier start's"
        with mock.patch.object(instance, "sh"), mock.patch.object(instance.crew, "register"), \
                mock.patch.object(instance, "ready", return_value=True):
            self.assertTrue(instance.start("sonoff"))
        self.assertIsNone(instance.start_failed)

    def test_it_reads_its_containers_identity_and_router_log_through_the_shared_harness(self):
        instance = fault_suite.Instance(2)
        with mock.patch.object(fault_suite.emulator_harness, "container_identity", return_value="a") as ident, \
                mock.patch.object(fault_suite.emulator_harness, "container_file", return_value="log\n") as read:
            instance.starts.seen()
            self.assertEqual(instance.dhcp_log(), "log\n")
        ident.assert_called_with("autoflash-beken-emu-2")
        read.assert_called_with("autoflash-beken-emu-2", "/run/autoflash-beken-emu/dnsmasq.log")


class LeaseTests(unittest.TestCase):
    """Where the device is: its router's lease, or - released while it goes on
    using the address, as ESPHome does on rejoining after its network went -
    the last address the router gave it."""

    def lease(self, leases, log):
        instance = fault_suite.Instance.__new__(fault_suite.Instance)
        instance.device = "a-device"
        instance.starts = emulator_harness.EmulatorStarts(lambda: "a", lambda: log)
        files = {"leases": leases}
        with mock.patch.object(fault_suite.emulator_harness, "container_file",
                               side_effect=lambda container, path: files[path.rsplit("/", 1)[-1]]) as read:
            found = instance.lease()
        read.assert_called_with("a-device", "/run/autoflash-beken-emu/leases")
        return found

    def test_the_lease_where_there_is_one(self):
        self.assertEqual(self.lease("1 12:34:56:ab:cd:ef 198.18.61.52 esphome-abcdef *\n", ""), "198.18.61.52")

    def test_where_docker_did_not_say_what_the_leases_are_the_address_is_not_known(self):
        instance = fault_suite.Instance.__new__(fault_suite.Instance)
        instance.device = "a-device"
        reads = []
        instance.starts = emulator_harness.EmulatorStarts(
            lambda: "a", lambda: reads.append("log") or "DHCPACK(br0) 198.18.61.51 12:34:56:ab:cd:ef x\n")
        with mock.patch.object(fault_suite.emulator_harness, "container_file", return_value=None), \
                self.assertRaises(fault_suite.emulator_harness.DockerSilent):
            instance.lease()   # not "no lease": the device is not known to be away
        self.assertEqual(reads, [], "the router's log is not read where the leases were not said")

    def test_where_the_routers_log_could_not_be_read_the_address_is_not_known_either(self):
        instance = fault_suite.Instance.__new__(fault_suite.Instance)
        instance.device = "a-device"
        instance.starts = containers("a", logs=[None])
        with mock.patch.object(fault_suite.emulator_harness, "container_file", return_value="1 x 198.18.61.52 y *\n"), \
                self.assertRaises(fault_suite.emulator_harness.DockerSilent):
            instance.lease()

    def test_the_last_address_given_where_it_was_released(self):
        log = ("dnsmasq-dhcp[33]: 1 DHCPACK(br0) 198.18.61.50 12:34:56:ab:cd:ef openbeken-abcdef\n"
               "dnsmasq-dhcp[33]: 2 DHCPACK(br0) 198.18.61.51 12:34:56:ab:cd:ef esphome-abcdef\n"
               "dnsmasq-dhcp[33]: 3 DHCPRELEASE(br0) 198.18.61.51 12:34:56:ab:cd:ef\n")
        self.assertEqual(self.lease("", log), "198.18.61.51")
        self.assertIsNone(self.lease("", ""))


class BoundedDockerTests(unittest.TestCase):
    """The calls that bring a fault on the computer's container go through the
    harness's bounded one: no answer is a DockerSilent - a HARNESS-ERROR in the
    scenario's own step - never a hang, and never a fault taken as brought."""

    def run_docker(self, **answer):
        return mock.patch.object(fault_suite.emulator_harness.subprocess, "run", **answer)

    def test_a_command_that_starts_a_fault_is_bounded_and_noted_where_docker_refuses_it(self):
        notes = {}
        with self.run_docker(return_value=SimpleNamespace(returncode=1, stdout="", stderr="no")) as run:
            fault_suite.must(notes, "kill", "a-computer")
        self.assertEqual(run.call_args.kwargs["timeout"], fault_suite.emulator_harness.DOCKER_TIMEOUT)
        self.assertEqual(notes, {"not_applied": ["docker kill a-computer"]})

    def test_one_that_docker_does_not_answer_raises_and_is_no_fault_brought(self):
        timed_out = subprocess.TimeoutExpired("docker", 60)
        instance = SimpleNamespace(computer="a-computer", network="a-net")
        for call in (lambda: fault_suite.must({}, "network", "disconnect", "a-net", "a-computer"),
                     lambda: fault_suite.computer_address(instance, {}),
                     lambda: fault_suite.computer_back(instance, "10.0.0.2", {}),
                     lambda: fault_suite.signal_tool(instance, "INT", {}),
                     lambda: fault_suite.as_you(instance, "true"),
                     lambda: fault_suite.as_root(instance, "true")):
            with self.subTest(call=call), self.run_docker(side_effect=timed_out), \
                    self.assertRaises(fault_suite.emulator_harness.DockerSilent):
                call()

    def test_the_run_of_a_second_window_that_docker_never_answered_is_not_an_empty_answer(self):
        timed_out = subprocess.TimeoutExpired("docker", 200)
        notes = {}
        with self.run_docker(side_effect=timed_out), self.assertRaises(fault_suite.emulator_harness.DockerSilent):
            fault_suite.second_run(SimpleNamespace(computer="a-computer"), "esphome", notes)
        self.assertNotIn("second_refused", notes)


class PersonTests(unittest.TestCase):
    """The person at the computer joins the device's own network when the run
    says to, again while it still waits, and goes home when told."""

    def watch(self, looks_at, joins_take=True):
        """What the person did, looking once at the run's events as each of
        `looks_at` has them, 20 s apart."""
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "run.log")
            notes, did, clock = {}, [], [100.0]
            instance = SimpleNamespace(runs=lambda: [log], computer="a-computer",
                                       power=lambda how: did.append(f"power {how}"))
            person = fault_suite.Person(instance, notes, Path(tmp, "scenario.log"))
            person.wifi = lambda *args: did.append(" ".join(args)) or joins_take or args[0] != "join"
            with mock.patch.object(fault_suite.time, "monotonic", side_effect=lambda: clock[0]), \
                    mock.patch.dict(fault_suite.fault_verdicts.SWITCH_TAKES, switch_now=0.0, readout_switch=0.0):
                for events in looks_at:
                    write_events(log.parent, *events)
                    person.look()
                    clock[0] += 20
            return did, notes

    def person(self, tmp):
        instance = SimpleNamespace(computer="a-computer")
        return fault_suite.Person(instance, {}, Path(tmp, "scenario.log"))

    def test_a_join_that_docker_never_delivered_ends_the_person_and_is_kept_not_taken_for_a_join_not_asked(self):
        timed_out = subprocess.TimeoutExpired("docker", 120)
        with tempfile.TemporaryDirectory() as tmp:
            person = self.person(tmp)
            with mock.patch.object(fault_suite.emulator_harness.subprocess, "run", side_effect=timed_out), \
                    self.assertRaises(fault_suite.emulator_harness.DockerSilent):
                person.wifi("join")
            with mock.patch.object(person, "look", side_effect=lambda: person.wifi("home")), \
                    mock.patch.object(fault_suite.emulator_harness.subprocess, "run", side_effect=timed_out), \
                    mock.patch.object(person.done, "wait", return_value=False):
                person.run()   # ends at the first, instead of looping on
            self.assertIsInstance(person.silence.error, fault_suite.emulator_harness.DockerSilent)

    def test_a_join_that_docker_delivered_leaves_no_silence(self):
        with tempfile.TemporaryDirectory() as tmp:
            person = self.person(tmp)
            with mock.patch.object(fault_suite.emulator_harness.subprocess, "run",
                                   return_value=SimpleNamespace(returncode=0, stdout="", stderr="")):
                self.assertTrue(person.wifi("join"))
            self.assertIsNone(person.silence.error)

    def scenario_with(self, person, step=None):
        sc = {"id": "a", "route": "sonoff>readout", "step": "read", "fault": "none", "arg": 0}
        with tempfile.TemporaryDirectory() as tmp:
            device = SimpleNamespace(stops=never_stopped(), reset=lambda start: None, account=lambda sc, folder: None, starts=containers("a"),
                                     start=lambda firmware: True, start_failed=None, runs=lambda: [], state=Path(tmp),
                                     all_events=list, run_texts=lambda: [], dhcp_log=lambda: "", stub_said=bytes,
                                     name_problems=lambda target, notes: [], last_log=lambda: "")
            with mock.patch.object(fault_suite, "OUT", Path(tmp)), mock.patch.object(fault_suite, "MemoryWatch"), \
                    mock.patch.object(fault_suite, "Person", return_value=person), \
                    mock.patch.object(fault_suite.emulator_harness, "PERSON_ENDS", 0.05), \
                    mock.patch.object(fault_suite, "readout_scenario", side_effect=step,
                                      return_value={"verdict": "PASS", "runs": 1}):
                return fault_suite.run_scenario(device, sc)

    def test_a_scenario_whose_person_met_a_silent_docker_is_not_judged_on_the_device(self):
        # It raises, so the batch's catch-all gives HARNESS-ERROR, before any row.
        silence = fault_suite.emulator_harness.Silence()
        silence.error = fault_suite.emulator_harness.DockerSilent("Docker did not answer in 120 s: docker exec x")
        person = mock.Mock(silence=silence, is_alive=lambda: False)
        with self.assertRaises(fault_suite.emulator_harness.DockerSilent):
            self.scenario_with(person)

    def test_a_person_still_at_a_call_when_the_scenario_ends_is_not_taken_for_one_that_met_nothing(self):
        # person.join(timeout) returns with the thread alive: its wifi may fail after, unseen.
        person = mock.Mock(silence=fault_suite.emulator_harness.Silence(), is_alive=lambda: True)
        with self.assertRaisesRegex(fault_suite.emulator_harness.DockerSilent, "still at a call"):
            self.scenario_with(person)

    def test_a_step_that_raises_leaves_no_person_running_into_the_next_scenario(self):
        class Looping(threading.Thread):
            def __init__(self):
                super().__init__(daemon=True)
                self.done, self.silence = threading.Event(), fault_suite.emulator_harness.Silence()

            def run(self):
                self.done.wait(30)

            def say(self, text):
                pass
        person = Looping()
        with self.assertRaises(KeyError):
            self.scenario_with(person, step=KeyError("a step failed"))
        self.assertTrue(person.done.is_set())
        self.assertFalse(person.is_alive())

    def test_a_person_who_ended_with_nothing_met_leaves_the_verdict_alone(self):
        person = mock.Mock(silence=fault_suite.emulator_harness.Silence(), is_alive=lambda: False)
        self.assertEqual(self.scenario_with(person)["verdict"], "PASS")

    def test_a_person_whose_look_fails_on_docker_ends_and_keeps_it_for_the_scenario(self):
        for failure in (subprocess.CalledProcessError(1, ["bk-emu.sh", "power"]),
                        subprocess.TimeoutExpired(["bk-emu.sh", "power"], 60),
                        fault_suite.emulator_harness.DockerSilent("no answer")):
            with self.subTest(failure=failure), tempfile.TemporaryDirectory() as tmp:
                person = fault_suite.Person(SimpleNamespace(computer="a-computer"), {}, Path(tmp, "s.log"))
                with mock.patch.object(person, "look", side_effect=failure), \
                        mock.patch.object(person.done, "wait", return_value=False):
                    person.run()   # returns at the first failure, instead of dying with a traceback
                self.assertIsInstance(person.silence.error, fault_suite.emulator_harness.DockerSilent)

    def test_a_person_whose_look_fails_for_another_reason_ends_and_keeps_it_for_the_scenario(self):
        with tempfile.TemporaryDirectory() as tmp:
            person = fault_suite.Person(SimpleNamespace(computer="a-computer"), {}, Path(tmp, "s.log"))
            bug = KeyError("a bug")
            with mock.patch.object(person, "look", side_effect=bug), \
                    mock.patch.object(person.done, "wait", return_value=False):
                person.run()
            self.assertIs(person.silence.error, bug)
            with self.assertRaises(KeyError):
                person.silence.raise_if()

    ASKED = [("run", {}), ("join", {"network": "esphome-abcdef"})]
    JOINED = ASKED + [("joined", {"network": "esphome-abcdef"})]

    def test_joined_when_asked_and_home_when_told(self):
        did, notes = self.watch([self.ASKED, self.JOINED, self.JOINED + [("home", {})]])
        self.assertEqual(did, ["join", "home"])
        self.assertEqual(notes, {"joined_own_network": 1})

    def test_a_join_that_did_not_take_is_tried_again_while_the_run_asks(self):
        did, notes = self.watch([self.ASKED, self.ASKED, self.JOINED], joins_take=False)
        self.assertEqual(did, ["join", "join"])
        self.assertNotIn("joined_own_network", notes)

    def test_asked_again_after_a_join_it_is_joined_again(self):
        did, _ = self.watch([self.JOINED, self.JOINED + self.ASKED[1:]])
        self.assertEqual(did, ["join"])

    def test_the_device_is_switched_off_and_on_when_a_run_asks_as_it_waits_once_each_ask(self):
        # As the Espressif suite's person (fault_verdicts.Switching).
        asked = [("run", {}), ("switch", {"now": True})]
        did, notes = self.watch([asked, asked, asked + [("switch", {"now": True, "key": True})],
                                 asked + [("switch", {"now": True, "key": True}), ("switch", {})]])
        self.assertEqual(did, ["power cycle", "power cycle"])
        self.assertEqual(notes, {"switched": 2})

    def test_nothing_is_done_unasked(self):
        did, _ = self.watch([[("run", {}), ("began", {"step": "K2"})]])
        self.assertEqual(did, [])


class NewScenarioTests(unittest.TestCase):
    def test_every_route_that_writes_has_its_apply_cut_and_the_writing_steps_their_double_and_readdress(self):
        ids = {sc["id"] for sc in fault_suite.scenarios()}
        for route, steps in fault_suite.ROUTES.items():
            if not set(steps) & fault_suite.beken.DESTRUCTIVE_STEPS:
                continue
            for at in (10, 50, 90):
                self.assertIn(f"{route}:apply@{at}:deviceoff-1", ids)
            for step in set(steps) & fault_suite.beken.DESTRUCTIVE_STEPS:
                self.assertIn(f"{route}:{step}:double-deviceoff-1", ids)
                self.assertIn(f"{route}:{step}:readdress-new", ids)


class ApplyCutTests(unittest.TestCase):
    """The cut while the bootloader writes the image in, timed off its output."""

    def watch(self, lines, at, *, reads=None):
        """What the cut did as `lines` came out one at a time - or, with
        `reads`, in those groups of lines, each taken in by one read."""
        with tempfile.TemporaryDirectory() as tmp:
            switched = []
            serial = Path(tmp, "serial.log")
            serial.write_bytes(b"")

            def power(how):
                switched.append(how)
                if how == "off":
                    with serial.open("ab") as out:
                        out.write(fault_suite.SWITCHED_OFF + b"; its flash is kept\n")
            instance = SimpleNamespace(state=Path(tmp), power=power)
            cut = fault_suite.ApplyCut(instance, at)
            cut.start()
            for group in reads or [[line] for line in lines]:
                with serial.open("ab") as out:
                    out.write(b"".join(line + b"\n" for line in group))
                time.sleep(0.5 if reads else 0.05)
            deadline = time.monotonic() + 3
            while cut.is_alive() and time.monotonic() < deadline:
                time.sleep(0.05)
            cut.done.set()
            cut.join(2)
            return cut.fired, switched

    def write(self, *percents):
        return [b"[I/OTA] OTA Write: [" + b"=" * p + b">] %d%%" % p for p in percents]

    def test_cut_at_its_share_of_the_bootloaders_write(self):
        lines = [b"[I/OTA] OTA firmware(app) upgrade(1.0.2->1.0.0) startup."] + self.write(5, 30, 49, 52, 80)
        self.assertEqual(self.watch(lines, 50), (52, ["off", "on"]))

    def test_progress_before_an_apply_begins_is_not_it(self):
        # The firmware's own download prints no such line; a stray one is ignored.
        self.assertEqual(self.watch(self.write(60, 70), 50), (None, []))

    def test_an_apply_over_before_its_moment_waits_for_the_next(self):
        lines = ([b"OTA firmware(app) upgrade(a->b) startup."] + self.write(10, 20)
                 + [b"[E/OTA] (ota_erase_dl_rbl:32) ota_erase_dl_rbl erase:286000"]
                 + [b"OTA firmware(app) upgrade(a->b) startup."] + self.write(95))
        self.assertEqual(self.watch(lines, 90), (95, ["off", "on"]))
        # One read taking in the first's end and the next's start, as a busy computer's may.
        self.assertEqual(self.watch(lines, 90, reads=[lines[:-1], lines[-1:]]), (95, ["off", "on"]))


class FaultAppliedTests(unittest.TestCase):
    """A fault that never happened is not a pass (fault_suite.not_fired)."""

    def instance(self, tmp, says_off=True):
        serial = Path(tmp, "serial.log")
        serial.write_bytes(b"[device] switched off; an earlier cut\n")

        def power(how):
            self.switched.append(how)
            if how == "off" and says_off:
                with serial.open("ab") as out:
                    out.write(fault_suite.SWITCHED_OFF + b"; its flash is kept\n")
        self.switched = []
        self.order = []   # the router switched, and Docker asked, in turn
        return SimpleNamespace(state=Path(tmp), power=power, network="a-network", computer="a-computer",
                               device="a-device", lease=lambda: "198.18.62.51",
                               router=lambda how: self.order.append(f"router {how}"))

    def test_a_device_seen_to_stop_is_a_cut(self):
        with tempfile.TemporaryDirectory() as tmp:
            notes = {}
            fault_suite.inject(self.instance(tmp), "deviceoff", 0, notes)
        self.assertEqual(self.switched, ["off", "on"])
        self.assertNotIn("not_applied", notes)

    def test_a_device_that_never_says_it_stopped_is_not(self):
        # Only a line since the switch counts: an earlier cut's is in the log already.
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(fault_suite.cut_power(self.instance(tmp, says_off=False), 0, wait=0.5))
        self.assertEqual(self.switched, ["off", "on"])

    def test_the_apply_cut_does_not_fire_on_a_device_that_stayed_on(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            serial = Path(tmp, "serial.log")
            instance = self.instance(tmp)
            serial.write_bytes(b"OTA firmware(app) upgrade(a->b) startup.\nOTA Write: [=>] 60%\n")
            cut = fault_suite.ApplyCut(instance, 50)
            with mock.patch.object(fault_suite, "cut_power", return_value=False):
                cut.start()
                cut.join(3)
        self.assertIsNone(cut.fired)

    def docker(self, fault, arg, codes):
        from unittest import mock
        notes = {}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(fault_suite.time, "sleep"), \
                mock.patch.object(fault_suite.subprocess, "run",
                                  side_effect=[SimpleNamespace(returncode=c, stdout="198.18.62.2\n") for c in codes]):
            if fault == "readdress":
                fault_suite.readdress(self.instance(tmp), notes)
            else:
                fault_suite.inject(self.instance(tmp), fault, arg, notes)
        return notes

    def test_each_docker_command_that_fails_is_noted(self):
        for fault, arg, codes in (("outage", 0, [0, 1, 0]), ("crash", 1, [1]),
                                  ("ctrlc", "once", [1]), ("readdress", None, [1])):
            with self.subTest(fault=fault, codes=codes):
                self.assertTrue(self.docker(fault, arg, codes).get("not_applied"))

    def test_each_docker_command_that_works_is_not(self):
        for fault, arg, codes in (("outage", 0, [0, 0, 0]), ("crash", 1, [0]), ("ctrlc", "once", [0]),
                                  ("readdress", None, [0])):
            with self.subTest(fault=fault):
                self.assertNotIn("not_applied", self.docker(fault, arg, codes))

    def outage_ending(self, computer_running):
        from unittest import mock
        answers = [SimpleNamespace(returncode=0, stdout="198.18.62.2\n"), SimpleNamespace(returncode=0, stdout=""),
                   SimpleNamespace(returncode=1, stdout=""),
                   SimpleNamespace(returncode=0, stdout="true\n" if computer_running else "false\n")]
        notes = {}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite.time, "sleep"), \
                mock.patch.object(fault_suite.subprocess, "run", side_effect=answers):
            fault_suite.inject(self.instance(tmp), "outage", 0, notes)
        return notes

    def test_an_outage_is_the_router_off_for_the_device_and_the_computer(self):
        # As the Espressif suite's: the network gone, not only this computer off it.
        from unittest import mock

        def docker(command, **_):
            self.order.append(" ".join(command[1:3]))
            return SimpleNamespace(returncode=0, stdout="198.18.62.2\n")
        notes = {}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite.time, "sleep"), \
                mock.patch.object(fault_suite.subprocess, "run", side_effect=docker):
            fault_suite.inject(self.instance(tmp), "outage", 30, notes)
        self.assertEqual(self.order, ["inspect --type", "router off", "network disconnect", "router on", "network connect"])
        self.assertNotIn("not_applied", notes)

    def test_a_router_that_would_not_switch_is_noted(self):
        from unittest import mock
        notes = {}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite.time, "sleep"), \
                mock.patch.object(fault_suite.subprocess, "run",
                                  return_value=SimpleNamespace(returncode=0, stdout="198.18.62.2\n")):
            instance = self.instance(tmp)
            instance.router = mock.Mock(side_effect=fault_suite.subprocess.CalledProcessError(1, "router"))
            fault_suite.inject(instance, "outage", 30, notes)
        self.assertEqual(notes["not_applied"], ["the router switched off", "the router switched on again"])

    def test_an_outage_outlasting_the_run_still_happened(self):
        self.assertNotIn("not_applied", self.outage_ending(computer_running=False))

    def test_a_computer_still_running_and_not_brought_back_is_noted(self):
        self.assertTrue(self.outage_ending(computer_running=True)["not_applied"])

    def test_a_container_gone_beside_a_network_of_its_name_is_not_running(self):
        with mock.patch.object(fault_suite.subprocess, "run", side_effect=gone_beside_its_network) as run:
            self.assertFalse(fault_suite.running("autoflash-beken-emu-1"))
        self.assertEqual(run.call_args.args[0][:4], ["docker", "inspect", "--type", "container"])

    def test_docker_not_answering_whether_the_computer_runs_is_unknown_not_a_fault_unapplied(self):
        from unittest import mock
        # Silence taken for "not running" would be "no computer to bring back"; taken for running,
        # a fault that was not applied. Neither: the scenario is the harness's error.
        silent = fault_suite.subprocess.TimeoutExpired(["docker", "inspect"], 60)
        with mock.patch.object(fault_suite.subprocess, "run", side_effect=silent), \
                self.assertRaises(fault_suite.emulator_harness.DockerSilent):
            fault_suite.running("a-computer")
        answers = [SimpleNamespace(returncode=1, stdout="", stderr="no"), silent]
        notes = {}
        with mock.patch.object(fault_suite.subprocess, "run", side_effect=answers), \
                self.assertRaises(fault_suite.emulator_harness.DockerSilent):
            fault_suite.computer_back(SimpleNamespace(network="n", computer="a-computer"), "198.18.62.2", notes)
        self.assertNotIn("not_applied", notes)

    def test_a_run_over_its_limit_whose_kill_docker_does_not_answer_is_the_harnesss_error(self):
        from unittest import mock
        # Left alive, it would be judged as a run that ended.
        run = mock.Mock(wait=mock.Mock(side_effect=fault_suite.subprocess.TimeoutExpired("run", 1)))
        silent = fault_suite.subprocess.TimeoutExpired(["docker", "kill"], 60)
        with mock.patch.object(fault_suite.subprocess, "run", side_effect=silent), \
                self.assertRaises(fault_suite.emulator_harness.DockerSilent):
            fault_suite.finish(run, SimpleNamespace(computer="a-computer"))
        with mock.patch.object(fault_suite.subprocess, "run",
                               return_value=SimpleNamespace(returncode=0, stdout="")) as killed:
            fault_suite.finish(run, SimpleNamespace(computer="a-computer"))
        self.assertEqual(killed.call_args.args[0], ["docker", "kill", "a-computer"])

    def test_an_outage_with_no_address_to_come_back_to_is_not_started(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(fault_suite.subprocess, "run",
                                  return_value=SimpleNamespace(returncode=0, stdout="\n")) as run:
            notes = {}
            fault_suite.inject(self.instance(tmp), "outage", 0, notes)
        self.assertEqual(run.call_count, 1)
        self.assertTrue(notes["not_applied"])
        self.assertEqual(self.order, ["router on"])   # off already, in the end-of-run check

    def test_a_fallback_is_the_router_alone_off_long_enough(self):
        from unittest import mock
        notes = {}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite.time, "sleep") as slept, \
                mock.patch.object(fault_suite.subprocess, "run") as docker:
            fault_suite.inject(self.instance(tmp), "fallback", 150, notes)
        self.assertEqual(self.order, ["router off", "router on"])
        slept.assert_called_once_with(150)
        docker.assert_not_called()   # the computer stays on the network
        self.assertNotIn("not_applied", notes)

    def test_a_fallback_the_person_never_joined_for_proves_nothing(self):
        self.assertTrue(never_happened("fallback", {}))
        self.assertFalse(never_happened("fallback", {"joined_own_network": 1}))

    def test_a_readdress_leaves_the_devices_address_out_of_the_new_pool(self):
        # Seen: an S20 at .57 given .57 again from a pool of .50 to .59.
        for address, pool in (("198.18.61.50", ("55", "59")), ("198.18.61.54", ("55", "59")),
                              ("198.18.61.55", ("50", "54")), ("198.18.61.57", ("50", "54")), ("", ("55", "59"))):
            with self.subTest(address=address):
                first, last = map(int, fault_suite.new_pool(address))
                self.assertEqual(fault_suite.new_pool(address), pool)
                if address:
                    self.assertFalse(first <= int(address.rsplit(".", 1)[1]) <= last)

    def test_what_never_happened_proves_nothing(self):
        self.assertFalse(never_happened("deviceoff", {}))
        self.assertTrue(never_happened("deviceoff", {"not_applied": ["x"]}))
        # A double's second never come is judged once all else has passed
        # (fault_verdicts.one_fault_of_two): a failure stands.
        self.assertFalse(never_happened("double", {}))
        self.assertTrue(never_happened("readdress", {"moved_from": "a", "moved_to": "a"}))
        self.assertTrue(never_happened("readdress", {"moved_from": "", "moved_to": "a"}))
        self.assertFalse(never_happened("readdress", {"moved_from": "a", "moved_to": "b"}))
        self.assertTrue(never_happened("ctrlc", {"ctrlc_seen": False}))
        self.assertFalse(never_happened("ctrlc", {"ctrlc_seen": True}))

    def test_a_device_that_stayed_on_is_noted(self):
        from unittest import mock
        notes = {}
        with mock.patch.object(fault_suite, "cut_power", return_value=False):
            fault_suite.inject(None, "deviceoff", 1, notes)
        self.assertTrue(notes["not_applied"])

    def step_result(self, *, is_converted):
        from unittest import mock
        sc = next(sc for sc in fault_suite.scenarios() if sc["fault"] == "ctrlc")
        instance = SimpleNamespace(tool=lambda *a, **k: None, last_state=lambda: {}, last_log=lambda: "",
                                   runs=lambda: [], run_texts=list, last_events=list)
        with mock.patch.object(fault_suite, "wait_for_step", return_value=True), \
                mock.patch.object(fault_suite, "at_point", return_value="reached"), \
                mock.patch.object(fault_suite, "inject"), mock.patch.object(fault_suite, "finish"), \
                mock.patch.object(fault_suite, "recover"), mock.patch.object(fault_suite.time, "sleep"), \
                mock.patch.object(fault_suite, "converted", return_value=is_converted):
            return fault_suite.step_scenario(instance, sc, "esphome", Path("unused"), {})["verdict"]

    def test_converted_without_its_fault_is_not_fired_and_a_failure_stands(self):
        self.assertEqual(self.step_result(is_converted=True), "NOT-FIRED")
        self.assertEqual(self.step_result(is_converted=False), "FAIL")


class ElsewhereScenarioTests(unittest.TestCase):
    """A conversion cut off while the installer runs, carried on with this
    computer's records of the device's runs taken away, as on another
    computer, and given no firmware: as the Espressif suite's."""

    def test_cut_at_n1_once_the_record_is_on_the_device(self):
        # As N1 begins there is no record yet: a run carried on then is
        # rightly asked which firmware.
        sc = next(sc for sc in fault_suite.scenarios() if sc.get("then") == fault_suite.ELSEWHERE and sc["step"] == "N1")
        marks, unless = fault_suite.scenario_point(sc)
        self.assertEqual(marks, [{"event": "began", "step": "N1"}, {"event": "phase", "phase": "run-record"}])
        b4 = next(sc for sc in fault_suite.scenarios() if sc.get("then") == fault_suite.ELSEWHERE and sc["step"] == "B4")
        self.assertEqual(fault_suite.scenario_point(b4), fault_suite.point("B4", 40, "crash"))

    def test_at_each_step_the_installer_runs(self):
        found = [sc["id"] for sc in fault_suite.scenarios() if sc.get("then") == fault_suite.ELSEWHERE]
        self.assertEqual(found, [f"sonoff>{target}:{step}:crash-1-then-elsewhere"
                                 for target, last in (("esphome", "N2"), ("openbeken", "N3"))
                                 for step in ("N1", "B4", last)])

    def run_elsewhere(self, judged=None, converts=True, starts=None):
        from unittest import mock
        sc = next(sc for sc in fault_suite.scenarios() if sc.get("then") == fault_suite.ELSEWHERE)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        log = Path(tmp.name) / "tool.log"
        log.write_text("the first run\n")
        runs = []

        def tool(target, log_, new=False, firmware=True, **_):
            runs.append(firmware)
            if len(runs) > 1:
                with open(log_, "a", encoding="utf-8") as out:
                    out.write("a run after\n")
            return SimpleNamespace(wait=lambda timeout=None: 0)
        # The installer up, as its serial output says: not before.
        serial = Path(tmp.name) / "serial.log"
        serial.write_text("I [   1.000] joining the home network; own network only if that fails\n", encoding="utf-8")
        looked = []

        def sleep(_):
            looked.append(True)
            serial.write_text("I [   1.000] joining the home network; own network only if that fails\n"
                              "I [   4.200] joined the home network: 198.18.0.50\n", encoding="utf-8")
        instance = SimpleNamespace(tool=tool, last_state=lambda: {}, last_log=lambda: "", runs=lambda: [],
                                   run_texts=list, last_events=list, records=lambda: Path(tmp.name) / "devices",
                                   state=Path(tmp.name), starts=starts or containers("a"))
        self.looked, self.runs = looked, runs
        with mock.patch.object(fault_suite, "wait_for_step", return_value=True), \
                mock.patch.object(fault_suite, "at_point", return_value="reached"), \
                mock.patch.object(fault_suite, "inject"), mock.patch.object(fault_suite, "finish"), \
                mock.patch.object(fault_suite, "recover"), mock.patch.object(fault_suite.time, "sleep", side_effect=sleep), \
                mock.patch.object(fault_suite, "converted", side_effect=[False, converts, converts, converts]), \
                mock.patch.object(fault_suite.fault_verdicts, "as_on_another_computer", return_value=["x/runs"]) \
                as taken, \
                mock.patch.object(fault_suite.fault_verdicts, "elsewhere_problem", return_value=judged) as judge:
            outcome = fault_suite.step_scenario(instance, sc, "esphome", log, notes := {})
        return outcome, runs, taken, judge, notes

    def test_a_device_lost_in_the_first_run_is_not_waited_for_to_carry_on_elsewhere(self):
        starts = containers("a", emulator_harness.GONE)
        starts.seen()
        with self.assertRaises(emulator_harness.EmulatorLost), \
                mock.patch.object(fault_suite.fault_points, "Watch") as installer_watched:
            installer_watched.return_value.poll.return_value = "reached"
            self.run_elsewhere(starts=starts)
        installer_watched.assert_not_called()   # no wait for its installer
        self.assertEqual(self.runs, [True], "no run after")

    def test_the_records_go_then_runs_without_the_firmware_judged_from_there(self):
        outcome, runs, taken, judge, notes = self.run_elsewhere()
        self.assertEqual(outcome["verdict"], "PASS")
        self.assertEqual(runs, [True, False])
        taken.assert_called_once()
        self.assertEqual(notes["elsewhere"], ["x/runs"])
        self.assertEqual(judge.call_args.args[:2], ("a run after\n", "esphome"))
        self.assertEqual(judge.call_args.args[3], "N1")   # where it was cut: whether a whole backup is wanted
        # Carried on once the installer was up, not before.
        self.assertTrue(self.looked)

    def test_what_the_runs_after_did_wrong_is_the_verdict(self):
        self.assertEqual(self.run_elsewhere("FAIL-ASKED-FIRMWARE")[0]["verdict"], "FAIL-ASKED-FIRMWARE")


class StaleScenarioTests(unittest.TestCase):
    """A stale record of a run planted on a device on the installer, then a
    fresh run to ESPHome from a computer with no records of it: neither an
    earlier run's complete record nor another run's under way may be carried
    on or merged into the run's own."""

    def setUp(self):
        self.device = BekenStandIn()
        server, self.host = serve(self.device)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.scenarios = {sc["arg"]: sc for sc in fault_suite.scenarios() if sc["fault"] == fault_suite.STALE}

    def test_one_of_each_from_a_device_on_the_installer(self):
        self.assertEqual([sc["id"] for sc in self.scenarios.values()],
                         ["installer>esphome:start:stale-complete", "installer>esphome:start:stale-running"])
        self.assertEqual(fault_suite.start_of(fault_suite.STALE_ROUTE), "installer")

    def test_planted_through_the_installer_as_this_devices_record(self):
        from tools.autoflash.routes.beken import helper
        with mock.patch.object(output, "log_only"), mock.patch.object(output, "tell"):
            for status, sc in self.scenarios.items():
                at, planted = fault_suite.plant_record(self.host, sc)
                self.assertEqual(run_record.latest(bytes(self.device.flash[at:at + run_record.SIZE]))[2], planted)
                self.assertEqual((at, planted.status, planted.run, planted.backup_taken),
                                 (RECORD_AT, status, fault_suite.STALE_RUN, True))
                # This device's, in all a record is checked by: only being over
                # keeps it from being carried on, or another firmware asked.
                self.assertIsNone(run_record.mismatch(planted, chip="bk7238", flash_size=0x400000, mac=MAC,
                                                      table=self.device.table()))
                self.assertEqual(helper.record_of(self.host), None if status == run_record.COMPLETE else planted)
        complete, running = (fault_suite.stale_record(self.scenarios[status], {}, MAC) for status in self.scenarios)
        self.assertEqual((complete.firmware, complete.sonoff_whole), ("esphome", True))
        self.assertEqual((running.firmware, running.sonoff_whole), ("openbeken", False))

    def test_one_that_cannot_be_planted_is_not_fired(self):
        self.device.fail = [("/write", fault_suite.helper_protocol.UNSAFE)] * 10
        instance = SimpleNamespace(records=lambda: Path("devices"), lease=lambda: self.host)
        with mock.patch.object(fault_suite.fault_verdicts, "go_elsewhere", return_value=[]), \
                mock.patch.object(fault_suite.helper_protocol, "TRY_AGAIN_AFTER", 0):
            outcome = fault_suite.stale_scenario(instance, self.scenarios["running"], "esphome", Path("x/tool.log"),
                                                 notes := {})
        self.assertEqual(outcome["verdict"], "NOT-FIRED")
        self.assertIn("not planted", notes["planted"])

    OWN_RUN = "fedcba987654"

    def judged(self, planted_as, said=None, backed_up=True, **after):
        """stale_problem's verdict of a run that said `said` (else what
        STALE_SAID wants of the record planted, `planted_as`), leaving the
        device its own record but for `after`."""
        planted = fault_suite.stale_record(self.scenarios[planted_as], {"chip": "bk7238"}, MAC)
        own = dataclasses.replace(planted, **{"run": self.OWN_RUN, "begun": "2026-11-26", "firmware": "esphome",
                                              "backup_taken": True, "sonoff_whole": True,
                                              "status": run_record.COMPLETE, **after})
        return fault_suite.stale_problem(planted, fault_suite.STALE_SAID[planted_as] if said is None else said, own,
                                         {self.OWN_RUN}, "esphome", backed_up)

    def test_its_own_record_after_and_said_why_passes(self):
        for status in self.scenarios:
            self.assertIsNone(self.judged(status), status)

    def test_carried_on_or_left_out_unsaid_fails(self):
        carried = f"{fault_verdicts.CARRIED_BY_RECORD}: to OpenBeken, begun 2026-01-01 on another computer."
        self.assertEqual(self.judged("running", said=carried), "FAIL-STALE-CARRIED")
        self.assertEqual(self.judged("complete", said="nothing of it"), "FAIL-STALE-UNSAID")
        # Each said its own way: a run that is over is never "left out".
        self.assertEqual(self.judged("complete", said=run_record.LEFT_OUT), "FAIL-STALE-UNSAID")

    def test_the_planted_record_left_or_merged_into_the_runs_own_fails(self):
        for after in ({"run": fault_suite.STALE_RUN}, {"run": "aaaaaaaaaaaa"}, {"sonoff_whole": False},
                      {"backup_taken": False}, {"firmware": "openbeken"}, {"status": run_record.RUNNING}):
            self.assertEqual(self.judged("running", **after), "FAIL-STALE-MERGED", after)
        planted = fault_suite.stale_record(self.scenarios["running"], {"chip": "bk7238"}, MAC)
        self.assertEqual(fault_suite.stale_problem(planted, run_record.LEFT_OUT, None, set(), "esphome", True),
                         "FAIL-STALE-MERGED")   # none read back

    def test_no_backup_here_fails(self):
        self.assertEqual(self.judged("complete", backed_up=False), "FAIL-NO-BACKUP")

    def test_the_tool_run_given_the_firmware_until_it_converts_then_judged(self):
        runs = []
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "tool.log")
            instance = SimpleNamespace(records=lambda: Path(tmp, "devices"), lease=lambda: self.host,
                                       tool=lambda target, log_, **options: runs.append((target, options)),
                                       run_texts=lambda: ["words"], runs=list, state=Path(tmp))
            with mock.patch.object(fault_suite.fault_verdicts, "go_elsewhere", return_value=["x/runs"]) as taken, \
                    mock.patch.object(fault_suite, "finish"), mock.patch.object(fault_suite, "recover"), \
                    mock.patch.object(fault_suite, "converted", side_effect=[False, False, True, True]), \
                    mock.patch.object(fault_suite, "backup_held", return_value=True), \
                    mock.patch.object(fault_suite, "stale_problem", return_value=None) as judge:
                outcome = fault_suite.stale_scenario(instance, self.scenarios["running"], "esphome", log, notes := {})
        self.assertEqual(outcome, {"verdict": "PASS", "runs": 2})
        self.assertEqual(runs, [("esphome", {})] * 2)   # given the firmware, never --new
        taken.assert_called_once()
        self.assertEqual(notes["elsewhere"], ["x/runs"])
        self.assertEqual(judge.call_args.args[1:], ("words", None, set(), "esphome", True))
        self.assertIn("running, to openbeken", notes["planted"])


class RecoverTests(unittest.TestCase):
    def test_the_device_is_switched_off_and_on_only_where_the_run_said_to(self):
        # As it stopped: advice in a step the run went on from is not for the person now.
        for events, cycles in (([("began", {"step": "B2"}), ("switch", {})], 1),
                               ([("began", {"step": "B2"})], 0),
                               ([("switch", {}), ("began", {"step": "B4"})], 0),
                               ([("began", {"step": "B4"}), ("switch", {"now": True})], 0)):
            powered = []
            instance = SimpleNamespace(last_events=lambda events=events: happened(*events), power=powered.append,
                                       ready=lambda firmware, wait=0: True, starts=containers("a"))
            notes = {}
            fault_suite.recover(instance, "esphome", notes)
            self.assertEqual((powered, notes.get("power_cycles", 0)), (["cycle"] * cycles, cycles), events)

    def recovered(self, starts):
        """recover() after a run that asked for the device switched off and on, `starts` its
        device's emulator (looked at once, as start() does): whether it switched it and waited."""
        instance = up()
        instance.starts = starts
        with mock.patch.object(fault_suite, "asked_to_switch", return_value=True), \
                mock.patch.object(instance, "power") as power, mock.patch.object(instance, "ready") as ready:
            fault_suite.recover(instance, "openbeken", {})
        return power.called and ready.called

    def test_a_recovery_goes_on_after_the_suites_own_restart_and_where_docker_does_not_answer(self):
        starts = containers("a", "a", "b")
        starts.seen()
        starts.starting()   # the suite's own stop and start, as a check's
        starts.seen()
        self.assertTrue(self.recovered(starts))
        self.assertFalse(starts.outside)
        starts = containers("a", None)
        starts.seen()
        self.assertTrue(self.recovered(starts))

    def test_a_step_is_seen_starting_from_the_runs_own_event(self):
        events = [("began", {"step": "O3"})]
        instance = SimpleNamespace(last_events=lambda: happened(*events))
        run = SimpleNamespace(poll=lambda: None)
        threading.Timer(0.3, lambda: events.append(("began", {"step": "O1"}))).start()
        self.assertTrue(fault_suite.wait_for_step(instance, "O1", run, limit=5))
        self.assertFalse(fault_suite.wait_for_step(SimpleNamespace(last_events=lambda: happened(events[0])), "O1",
                                                   SimpleNamespace(poll=lambda: None), limit=0.6))

    def test_the_newest_runs_events_are_from_its_start(self):
        with tempfile.TemporaryDirectory() as tmp:
            instance = fault_suite.Instance(3)
            older, newer = Path(tmp, "1/run.log"), Path(tmp, "2/run.log")
            write_events(older.parent, ("run", {}), ("began", {"step": "B2"}))
            write_events(newer.parent, ("run", {}), ("began", {"step": "B2"}), ("ended", {}), ("run", {}),
                         ("began", {"step": "B4"}))
            with mock.patch.object(fault_suite.Instance, "runs", return_value=[older, newer]):
                self.assertEqual([e.get("step") for e in instance.last_events()], [None, "B4"])
                self.assertEqual(len(instance.all_events()), 7)


class InstallerTests(unittest.TestCase):
    def test_a_new_openbeken_is_checked_with_scenarios_the_suite_has(self):
        self.assertLessEqual(set(fault_suite.OPENBEKEN_CHECK), {sc["id"] for sc in fault_suite.scenarios()})

    def test_every_way_from_the_installer(self):
        self.assertLessEqual({"installer>esphome", "installer>openbeken", "installer>sonoff"}, set(fault_suite.ROUTES))
        self.assertFalse({route for route in fault_suite.ROUTES if route.startswith("interim>")})

    def judged(self, route, names, networks=(), recorded=True):
        """What Instance.name_problems finds of a scenario on `route`, its
        one run recorded as the tool records its route (autoflash-state.json),
        unless not `recorded`."""
        source, target = route.split(">")
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "devices" / "12-34-56-ab-cd-ef" / "runs" / "1"
            if recorded:
                state = RunState.open(run)
                for key, value in (("device_kind", "sonoff-s61"), ("source", source), ("firmware", target)):
                    state.set_input(key, value)
                for step, _, _ in beken.steps_for(target, source):
                    state.mark(step, "done")   # the run got through its route
            instance = fault_suite.Instance(3)
            instance.mac, instance.runs = (lambda: MAC), (lambda: [run / "run.log"])
            instance.dhcp_names, instance.networks = (lambda: list(names)), (lambda: list(networks))
            notes = {}
            problems = instance.name_problems(target, notes)
        self.assertEqual((notes["names"], notes["networks"]), (list(names), list(networks)))
        return problems

    def test_through_the_installer_by_its_own_name_then_the_firmwares(self):
        # Judged as every suite judges names (fault_verdicts.names_judged,
        # its own tests there): here, only which routes ran the installer,
        # as each run recorded its route (routes.run_through_installer).
        for route in ("sonoff>esphome", "installer>esphome"):
            with self.subTest(route=route):
                self.assertEqual(self.judged(route, ["wlan0", "autoflash-recovery-CDEF", "esphome-abcdef"],
                                             ["autoflash-recovery-CDEF", "esphome-abcdef"]), [])
        self.assertEqual(self.judged("sonoff>openbeken", ["esphome-abcdef"]),
                         ["never asked DHCP as autoflash-recovery-CDEF, the interim firmware's name",
                          "its last name was esphome-abcdef, not openbeken's (openbeken-abcdef)"])
        # A run that left no record of its route asks nothing of it.
        self.assertEqual(self.judged("sonoff>openbeken", ["wlan0", "openbeken-abcdef"], recorded=False), [])

    def test_routes_that_never_run_it_ask_nothing_of_it(self):
        self.assertEqual(self.judged("esphome>openbeken", ["esphome-abcdef", "openbeken-abcdef"]), [])
        # Back on Sonoff's firmware, by its own name.
        self.assertEqual(self.judged("openbeken>sonoff", ["openbeken-abcdef", "wlan0"]), [])

    def test_the_networks_it_put_out_judged_too(self):
        names = ["wlan0", "autoflash-recovery-CDEF", "openbeken-abcdef"]
        self.assertEqual(self.judged("sonoff>openbeken", names, ["OpenBK7238_1234"]),
                         ["a name it should never have: OpenBK7238_1234"])
        # The radio's default name only where Tasmota ran, which no Beken device does.
        self.assertEqual(self.judged("sonoff>openbeken", names, ["ESP_ABCDEF"]),
                         ["a name it should never have: ESP_ABCDEF"])

    def test_the_networks_it_put_out_from_its_record(self):
        # As device_state.py keeps them (access_point.NetworksPutOut), repeats folded.
        with tempfile.TemporaryDirectory() as tmp:
            instance = fault_suite.Instance(3)
            instance.state = Path(tmp)
            self.assertEqual(instance.networks(), [])
            (Path(tmp) / "air").mkdir()
            (Path(tmp) / "air" / "networks_put_out").write_text(
                "0 autoflash-recovery-CDEF\n70 autoflash-recovery-CDEF\n900 openbeken-abcdef\n", encoding="utf-8")
            self.assertEqual(instance.networks(), ["autoflash-recovery-CDEF", "openbeken-abcdef"])

    def test_its_mac_is_its_flashs_factory_records_read_once_a_scenario(self):
        with tempfile.TemporaryDirectory() as tmp:
            instance = fault_suite.Instance(3)
            instance.state = Path(tmp)
            self.assertIsNone(instance.mac())
            (Path(tmp) / "flash.bin").write_bytes(b"\xff" * 0x400000)
            self.assertIsNone(instance.mac())
            with mock.patch.object(fault_suite.backup, "factory_mac", return_value=MAC) as read:
                self.assertEqual((instance.mac(), instance.mac()), (MAC, MAC))
            read.assert_called_once()
            self.assertEqual(read.call_args[0][0], b"\xff" * fault_suite.backup.plans.SECTOR)
            # Read again once the next scenario starts.
            with mock.patch.object(instance, "stop"), mock.patch.object(fault_suite.folders, "clear"), \
                    mock.patch.object(fault_suite, "ACCOUNT", ""):
                instance.reset("sonoff")
            self.assertIsNone(instance.mac())


class ConvertedTests(unittest.TestCase):
    """Judged by the last run's own word, as the Espressif suite judges it (fault_verdicts.run_result)."""

    def judged(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "tool.log")
            if text is not None:
                log.write_text(text, encoding="utf-8")
            return fault_suite.converted(log)

    def test_converted_when_the_last_run_says_so(self):
        self.assertTrue(self.judged("--- computer\nResult: Converted\nExit code 0 - finished\n"))
        self.assertTrue(self.judged("--- computer\nResult: Updated\nExit code 0 - finished\n"))

    def test_not_while_the_last_run_stopped_or_before_any(self):
        self.assertFalse(self.judged("--- computer\nResult: Converted\n--- computer\nExit code 2 - failed\n"))
        self.assertFalse(self.judged(None))

    def test_a_conversion_finished_by_a_run_started_anew_is_converted(self):
        # sonoff>esphome:N2:cancel-new: run 1 stopped at N2, run 2 started anew
        # from the installer and converted. Its record held only the
        # steps it did: judged by the records, the scenario needed them merged.
        self.assertTrue(self.judged("--- computer --firmware esphome --new\nExit code 130 - stopped\n"
                                    "--- computer --firmware esphome --new\n"
                                    "[10:21:20]     Result: Converted\nExit code 0 - finished\n"))

    def test_a_device_found_on_its_firmware_already_is_converted(self):
        self.assertTrue(self.judged("--- computer\nThe device already runs OpenBeken: there is nothing to convert.\n"))

    def tried(self, starts):
        """The runs a scenario's retries made (bad_image_scenario's, as each suite's tries
        again), its device's emulator `starts` (looked at once, as start() does): how many,
        and whether it ended on EmulatorLost."""
        instance = up()
        instance.starts = starts
        sc = {"id": "x", "route": "sonoff>openbeken", "step": "B2", "fault": "badimage", "arg": "once"}
        with mock.patch.object(fault_suite.subprocess, "Popen") as popen, mock.patch.object(fault_suite, "finish"), \
                mock.patch.object(fault_suite, "converted", return_value=False), \
                mock.patch.object(fault_suite, "recover"), mock.patch.object(instance, "all_events", return_value=[]), \
                mock.patch.object(instance, "run_texts", return_value=[]), tempfile.TemporaryDirectory() as tmp:
            try:
                fault_suite.bad_image_scenario(instance, sc, "openbeken", Path(tmp, "tool.log"), {})
            except fault_suite.emulator_harness.EmulatorLost:
                return popen.call_count, True
        return popen.call_count, False

    def test_a_scenario_whose_device_is_stopped_from_outside_tries_its_runs_no_more(self):
        # Seen: a device docker-stopped from outside was run at RECOVERY_RUNS times more, some
        # 15 minutes each. The first run goes; the stop comes in it.
        starts = containers("a", "a", emulator_harness.GONE)
        starts.seen()
        self.assertEqual(self.tried(starts), (1, True))

    def test_the_runs_go_on_after_the_suites_own_restart_and_where_docker_does_not_answer(self):
        starts = containers("a", "a", "b")
        starts.seen()
        starts.starting()   # the suite's own stop and start, as a check's
        starts.seen()
        self.assertEqual(self.tried(starts), (fault_suite.RECOVERY_RUNS + 1, False))
        starts = containers("a", None)
        starts.seen()
        self.assertEqual(self.tried(starts), (fault_suite.RECOVERY_RUNS + 1, False))

    def test_each_run_is_marked_in_the_log_as_the_espressif_suite_marks_it(self):
        instance = up(81)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite.subprocess, "Popen") as popen:
            log = Path(tmp, "tool.log")
            instance.tool("esphome", log, new=True)
            popen.call_args.kwargs["stdout"].close()
            text = log.read_text(encoding="utf-8")
        self.assertTrue(text.startswith(fault_suite.fault_verdicts.RUN_MARK))
        self.assertIn("--firmware esphome --new", text)


class RouteAfterTests(unittest.TestCase):
    def test_a_switch_is_judged_as_a_conversion_to_the_other_firmware(self):
        self.assertEqual(fault_suite.route_after("sonoff>esphome", False), "sonoff>esphome")
        self.assertEqual(fault_suite.route_after("sonoff>esphome", True), "sonoff>openbeken")
        # An update's device switched part way is converted from the firmware it
        # ran: judged as outdated>openbeken, it waited for U3 and U4, which no
        # conversion takes, and failed converted (outdated>esphome:U1:cancel-switch).
        self.assertEqual(fault_suite.route_after("outdated>esphome", True), "esphome>openbeken")
        self.assertEqual(fault_suite.route_after("outdated>openbeken", True), "openbeken>esphome")
        self.assertEqual(fault_suite.route_after("outdated>esphome", False), "outdated>esphome")



class SavingTests(unittest.TestCase):
    def test_a_saved_device_keeps_its_flash_and_its_runs_captures_only(self):
        self.assertEqual(fault_suite.keep_for_saving("/x/work", ["captures", "tools", "README.md"]),
                         ["tools", "README.md"])
        self.assertEqual(fault_suite.keep_for_saving("/x/state-1",
                                                     ["flash.bin", "serial.log", "power", "buttons", "ca.crt"]),
                         ["serial.log", "power", "buttons", "ca.crt"])
        self.assertEqual(fault_suite.keep_for_saving("/x/devices/12-34-56-ab-cd-ef", ["device.json", "sonoff-backup"]),
                         ["sonoff-backup"])

    def test_a_saved_device_leaves_out_a_boot_s_control_port(self):
        """A supervisor killed outright leaves its boot's port named
        (device_state.CONTROL_PORT): saved, the next scenario's stub would ask
        a port that is gone, or another emulator's, for the device's time."""
        import sys
        from unittest import mock
        with mock.patch.object(sys, "path", list(sys.path)):
            from tools.beken.emulator import device_state
        self.assertEqual(fault_suite.keep_for_saving("/x/state-1", ["flash.bin", device_state.CONTROL_PORT]),
                         [device_state.CONTROL_PORT])


class ReadoutAllTests(unittest.TestCase):
    """A readout of every device in each made-up account, as the Espressif
    suite's: the same scenarios, the API's side judged, run again until one
    finishes."""

    def test_the_same_scenarios_as_the_espressif_suites(self):
        from tools.espressif.emulator import fault_suite as espressif
        mine = {sc["id"] for sc in fault_suite.scenarios() if sc["route"] == fault_suite.READOUT_ALL}
        theirs = {sc["id"] for sc in espressif.scenarios() if sc["route"] == espressif.READOUT_ALL}
        self.assertEqual(mine, theirs)
        self.assertEqual(fault_suite.READOUT_ALL, espressif.READOUT_ALL)

    def test_one_that_passed_meets_no_conversions_checks(self):
        # Seen in the suite's first run of them: every one an ERROR, looking up
        # the steps of a conversion to "readout-all" once it had passed.
        from types import SimpleNamespace
        from unittest import mock
        sc = {"id": "sonoff>readout-all:start:none-mixed", "route": fault_suite.READOUT_ALL, "step": "start",
              "fault": "none", "arg": "mixed", "at": 40, "account": "mixed"}
        with tempfile.TemporaryDirectory() as tmp:
            device = SimpleNamespace(stops=never_stopped(), reset=lambda start: None, account=lambda sc, folder: None,
                                     starts=containers("a"),
                                     start=lambda firmware: True, start_failed=None, runs=lambda: [], state=Path(tmp),
                                     all_events=list, run_texts=lambda: [], dhcp_log=lambda: "", stub_said=bytes,
                                     name_problems=lambda target, notes: [],
                                     last_log=mock.Mock(side_effect=AssertionError("a conversion's check")))
            with mock.patch.object(fault_suite, "OUT", Path(tmp)), mock.patch.object(fault_suite, "MemoryWatch"), \
                    mock.patch.object(fault_suite, "Person", return_value=mock.Mock(
                        silence=fault_suite.emulator_harness.Silence(), is_alive=lambda: False)), \
                    mock.patch.object(fault_suite, "readout_all_scenario", return_value={"verdict": "PASS", "runs": 1}):
                outcome = fault_suite.run_scenario(device, sc)
        self.assertEqual(outcome["verdict"], "PASS")

    def test_the_api_is_asked_of_the_product_of_the_device_the_suite_runs(self):
        # Another device's rebuilt flash is offered by the stub as that device
        # (cloud_stub.device), so its readout reaches the API as it.
        instance = fault_suite.Instance(3)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(fault_suite, "STATS_DEVICE", fault_suite.kinds.SONOFF_BASIC_1GS), \
                mock.patch.object(fault_suite.fault_verdicts, "readout_api_problems",
                                  return_value=([], {})) as judged, \
                mock.patch.object(fault_suite.fault_verdicts, "last_run", return_value=""):
            instance.account({"account": "enough"}, Path(tmp))
            self.assertEqual(instance.env["AUTOFLASH_API_ENOUGH"].split(",")[0], "BASIC-1GS")
            (Path(tmp) / "run.log").write_text("", encoding="utf-8")
            device = mock.Mock(state=Path(tmp), runs=lambda: [Path(tmp) / "run.log"])
            self.assertEqual(fault_suite.api_problems(device, Path(tmp) / "scenario.log"), [])
        self.assertEqual(judged.call_args.args[4], "BASIC-1GS")

    def test_each_account_reaches_the_stub_and_the_api_and_none_lingers(self):
        from tools.ewelink.stub_cloud import accounts
        instance = fault_suite.Instance(3)
        with tempfile.TemporaryDirectory() as tmp:
            instance.account({"account": "many"}, Path(tmp))
            self.assertEqual(json.loads(Path(instance.env["AUTOFLASH_EMU_STUB_OTHERS"]).read_text(encoding="utf-8")),
                             accounts.ACCOUNTS["many"])
            self.assertEqual(instance.env["AUTOFLASH_LOCAL_READOUT_LIMIT"], "1")
            instance.account({"account": "enough"}, Path(tmp))
            self.assertNotIn("AUTOFLASH_LOCAL_READOUT_LIMIT", instance.env)
            self.assertIn(accounts.ACCOUNTS["enough"][0]["productModel"], instance.env["AUTOFLASH_API_ENOUGH"])
            self.assertIn(fault_suite.STATS_DEVICE.example_product_model, instance.env["AUTOFLASH_API_ENOUGH"])
            instance.account({}, Path(tmp))
            self.assertFalse({"AUTOFLASH_EMU_STUB_OTHERS", "AUTOFLASH_API_ENOUGH"} & set(instance.env))

    WANTED = '2026-11-17T10:00:01.000Z POST /v1/wanted 140 -> 200 {"wanted":true,"held":[]}'

    def outcome(self, codes, requests, stored=True, fault="none", point_found="reached"):
        """readout_all_scenario with no fault, or `fault` in the read, its point
        `point_found`; each run ending with `codes` in turn, the API asked
        `requests` (lines) by each."""
        from types import SimpleNamespace
        from unittest import mock
        digest = "a" * 64
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp, "state")
            (state / "api").mkdir(parents=True)
            run = state / "work/runs/1/run.log"
            run.parent.mkdir(parents=True)
            run.write_text("[10:00:00] === run started ===\n" + "".join(
                f"[10:00:0{n}] Reading out 'Device {n}' (X) ({n} of 3)...\n" for n in (1, 2, 3)), encoding="utf-8")
            if stored:
                (state / f"api/readouts__2026-11-17__{digest[:24]}.tar").write_bytes(b"tar")
            pending = list(zip(codes, requests))

            def tool(target, log, **options):
                code, lines = pending.pop(0)
                with open(state / "api/requests.log", "a", encoding="utf-8") as out:
                    out.write("".join(line + "\n" for line in lines))
                return SimpleNamespace(returncode=code, wait=lambda timeout=None: code)
            instance = SimpleNamespace(state=state, tool=tool, runs=lambda: [run], all_events=list)
            sc = {"id": "x", "route": fault_suite.READOUT_ALL, "step": "start" if fault == "none" else "read",
                  "fault": fault, "arg": "mixed" if fault == "none" else 1, "at": 40, "account": "mixed"}
            with mock.patch.object(fault_suite, "finish"), mock.patch.object(fault_suite, "recover"), \
                    mock.patch.object(fault_suite, "at_point", return_value=point_found), \
                    mock.patch.object(fault_suite, "bring"), \
                    mock.patch.object(fault_suite, "sonoff_works", return_value=True), \
                    mock.patch.object(fault_suite.fault_verdicts, "readout_problems", return_value=[]):
                found = fault_suite.readout_all_scenario(instance, sc, Path(tmp, "tool.log"), notes := {})
            # Each run's own part of the API's log, kept beside the scenario's.
            kept = [Path(tmp, f"tool-api-{n}/requests.log").read_text(encoding="utf-8") for n in
                    range(1, len(notes["runs"]) + 1)]
        return found, kept

    def taken(self, digest="a" * 64):
        return f'2026-11-17T10:00:10.000Z POST /v1/readout 9000 -> 201 {{"id":"2026-11-17-{digest[:12]}"}}'

    def test_every_device_asked_and_the_device_taken_whole_passes(self):
        held = '2026-11-17T10:00:21.000Z POST /v1/wanted 140 -> 200 {"wanted":false,"why":"held","held":[]}'
        found, _ = self.outcome([0], [[held, held, self.WANTED, self.taken()]])
        self.assertEqual(found["verdict"], "PASS")

    def test_one_whose_fault_never_came_proves_nothing_but_hides_no_failure(self):
        held = '2026-11-17T10:00:21.000Z POST /v1/wanted 140 -> 200 {"wanted":false,"why":"held","held":[]}'
        whole = [held, held, self.WANTED, self.taken()]
        for found, stored, said in (("missed", True, "NOT-REACHED"), ("missed", False, "FAIL-NOT-STORED"),
                                    ("reached", True, "PASS")):
            with self.subTest(found=found, stored=stored):
                outcome, _ = self.outcome([0], [whole], stored, fault="deviceoff", point_found=found)
                self.assertEqual(outcome["verdict"], said)

    def test_run_again_until_one_finishes_each_judged_by_its_own_requests(self):
        held = '2026-11-17T10:00:21.000Z POST /v1/wanted 140 -> 200 {"wanted":false,"why":"held","held":[]}'
        found, kept = self.outcome([1, 0], [[held, held, self.WANTED], [held, held, self.WANTED, self.taken()]])
        self.assertEqual((found["verdict"], found["runs"]), ("PASS", 2))
        self.assertEqual(kept[1].count("/v1/wanted"), 3)   # the second run's alone

    def test_one_the_api_did_not_keep_fails_as_it_says(self):
        held = '2026-11-17T10:00:21.000Z POST /v1/wanted 140 -> 200 {"wanted":false,"why":"held","held":[]}'
        found, _ = self.outcome([0], [[held, held, self.WANTED, self.taken()]], stored=False)
        self.assertEqual(found["verdict"], "FAIL-NOT-STORED")


class InstanceTests(unittest.TestCase):
    def test_each_instance_is_beken_emu_shs_own(self):
        instance = fault_suite.Instance(3)
        self.assertEqual(instance.command("power", "on"),
                         [str(fault_suite.BK_EMU), "--instance", "3", "power", "on"])
        self.assertEqual((instance.device, instance.network, instance.computer),
                         ("autoflash-beken-emu-3", "autoflash-beken-emu-3", "autoflash-beken-emu-computer-3"))
        self.assertEqual(instance.state, fault_suite.REPO / "captures/emulation/beken/state-3")

    def test_stopping_takes_the_api_beside_it_away_too(self):
        # Else its watcher takes it away only after the device has gone, and the
        # next scenario's computer could find it, keeping what it is sent in a
        # state reset() has cleared.
        from unittest import mock
        with mock.patch.object(fault_suite.emulator_harness, "stop") as stop, \
                mock.patch.object(fault_suite.emulator_harness, "remove") as remove:
            fault_suite.Instance(3).stop()
        stop.assert_called_once_with("autoflash-beken-emu-computer-3", "autoflash-beken-emu-3")
        remove.assert_called_once_with("autoflash-beken-emu-3-api")

    def test_finishing_stops_the_containers_and_then_the_home_network_whatever_the_first_did(self):
        instance = fault_suite.Instance(3)
        silent = fault_suite.emulator_harness.DockerSilent("no answer")
        said = []
        with mock.patch.object(instance, "stop", side_effect=silent), mock.patch.object(instance, "sh") as sh, \
                mock.patch("builtins.print", side_effect=lambda *a, **k: said.append(a)):
            instance.finish()
        sh.assert_called_once_with("stop", timeout=120)
        self.assertEqual(len(said), 1)

    def test_a_stop_docker_did_not_answer_raises_and_the_next_start_is_not_made(self):
        silent = fault_suite.emulator_harness.DockerSilent("no answer")
        with mock.patch.object(fault_suite.emulator_harness, "stop", side_effect=silent), \
                self.assertRaises(fault_suite.emulator_harness.DockerSilent):
            fault_suite.Instance(3).stop()

    def test_a_device_that_will_not_start_is_judged_as_its_container_is_and_not_an_error(self):
        instance = fault_suite.Instance(3)
        instance.starts = containers(emulator_harness.GONE)
        failed = fault_suite.subprocess.CalledProcessError(1, "beken-emu.sh device")
        with mock.patch.object(instance, "sh", side_effect=failed), \
                mock.patch.object(instance, "ready") as ready:
            self.assertFalse(instance.start("sonoff"))
        ready.assert_not_called()
        self.assertFalse(instance.starts.ever_up)

    def test_no_device_is_started_once_the_batch_is_told_to_stop_and_what_is_started_is_in_its_registry(self):
        crew = fault_suite.batch_workers.Workers(say=lambda line: None)
        instance = fault_suite.Instance(3, crew)
        instance.starts = containers("a")
        with mock.patch.object(instance, "sh") as sh, mock.patch.object(instance, "ready", return_value=True):
            instance.start("sonoff")
        sh.assert_called_once()
        self.assertEqual(crew._containers, {"autoflash-beken-emu-3", "autoflash-beken-emu-computer-3"})   # no API beside it
        crew.terminated.set()
        with mock.patch.object(instance, "sh") as sh, self.assertRaises(fault_suite.batch_workers.BatchStopping):
            instance.start("sonoff")
        sh.assert_not_called()

    def test_no_run_is_started_after_a_ctrl_c_though_its_scenario_would_try_again(self):
        # As in the Espressif suite: a scenario that runs again after its run was stopped starts none.
        import signal
        crew = fault_suite.batch_workers.Workers(say=lambda line: None, leave=lambda status: None)
        instance = fault_suite.Instance(3, crew)
        with mock.patch.object(fault_suite.batch_workers.signal, "signal") as install:
            crew.stop_on_signals(lambda name: True, 0)
        install.call_args.args[1](signal.SIGINT, None)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite.subprocess, "Popen") as popen, \
                self.assertRaises(fault_suite.batch_workers.BatchStopping):
            instance.tool("esphome", Path(tmp, "tool.log"))
        popen.assert_not_called()



class EarlierRecordsTests(unittest.TestCase):
    def test_runs_a_saved_device_came_with_are_not_this_scenarios_once_their_folder_is_renamed(self):
        """A device saved by a release before 3.0.0 has its runs under
        captures/plugs/; this checkout's tool renames that as it starts."""
        with tempfile.TemporaryDirectory() as tmp:
            instance = fault_suite.Instance(3)
            instance.state = Path(tmp)
            earlier = instance.state / "work/captures/plugs/12-34-56-ab-cd-ef/runs/20261013-031500"
            earlier.mkdir(parents=True)
            (earlier / "run.log").write_text("converted\n", encoding="utf-8")
            instance.before = {fault_suite.fault_verdicts.filed_as(path) for path in instance.all_runs()}
            self.assertEqual(len(instance.before), 1)
            (instance.state / "work/captures/plugs").rename(instance.state / "work/captures/devices")
            self.assertEqual(instance.runs(), [])
            new = instance.state / "work/captures/devices/12-34-56-ab-cd-ef/runs/20261110-120000"
            new.mkdir(parents=True)
            (new / "run.log").write_text("updated\n", encoding="utf-8")
            self.assertEqual(instance.runs(), [new / "run.log"])

    def test_a_run_filed_away_as_its_runs_are_listed_is_left_out(self):
        # Seen in a whole run (ERROR): the tool moved a run from unidentified/
        # to its device's folder between the listing and the look at its time.
        with tempfile.TemporaryDirectory() as tmp:
            instance = fault_suite.Instance(3)
            instance.state = Path(tmp)
            kept = instance.state / "work/captures/devices/12-34-56-ab-cd-ef/runs/20261114-094916/run.log"
            kept.parent.mkdir(parents=True)
            kept.write_text("converting\n", encoding="utf-8")
            moved = instance.state / "work/captures/devices/unidentified/runs/20261114-094916/run.log"
            with mock.patch.object(Path, "glob", return_value=iter([moved, kept])):
                self.assertEqual(instance.all_runs(), [kept])
            with mock.patch.object(fault_suite.Instance, "runs", return_value=[moved]):
                self.assertEqual(instance.last_log(), "")


class ReadoutScenarioTests(unittest.TestCase):
    """Readouts (cli.py readout): of a stock device, faulted where it matters
    most, and of a device on OpenBeken, which must be refused."""

    def test_the_readouts_listed(self):
        self.assertEqual([sc["id"] for sc in fault_suite.scenarios() if sc["route"].endswith(">readout")], [
            "sonoff>readout:start:none-unattended", "sonoff>readout:read:deviceoff-1", "sonoff>readout:read:outage-30",
            "sonoff>readout:read:crash-1", "sonoff>readout:back@10:deviceoff-1", "sonoff>readout:back@10:outage-30",
            # In the read, as a conversion's steps that write have them.
            *(f"sonoff>readout:read:{fault}-{arg}" for fault, arg in
              fault_suite.READOUT_HANDLING + fault_suite.NETWORK + [("ctrlc", "once"), ("token", "login"),
                                                               ("readdress", "new")]),
            "sonoff>readout:read:diskfull-once",
            "sonoff>readout:start:badimage-once", "openbeken>readout:start:none-first-stage"])

    def test_a_readout_is_run_as_one_found_by_itself(self):
        from unittest import mock
        with mock.patch.object(fault_suite.subprocess, "Popen") as popen, tempfile.TemporaryDirectory() as tmp:
            up().tool("readout", Path(tmp, "tool.log"))
            up().tool("sonoff", Path(tmp, "tool.log"), new=True)
        readout, conversion = (c.args[0][3:] for c in popen.call_args_list)
        # No --device-ip: a Beken device answers no discovery, and is found by its hardware address (a9f1a13).
        # On a terminal of its own, its screen kept (unattended_run.py adds --unattended); the
        # readout kept unsent, for readout_problems, not sent to the API beside the device.
        self.assertEqual(readout, ["--no-api", "computer", "tools/repo/unattended_run.py", "--command", "readout",
                                   "--", "--env-file", "captures/tool.env"])
        self.assertEqual(conversion[:2], ["--no-api", "computer"])
        self.assertEqual(conversion[2:4] + conversion[-3:],
                         ["tools/repo/unattended_run.py", "--", "--firmware", "sonoff", "--new"])

    def test_the_api_container_is_registered_only_where_a_run_starts_one(self):
        from unittest import mock
        for target, api, expected in (("sonoff", False, {"autoflash-beken-emu-computer-3"}),
                                   ("readout", False, {"autoflash-beken-emu-computer-3"}),
                                   ("readout", True, {"autoflash-beken-emu-computer-3", "autoflash-beken-emu-3-api"})):
            with self.subTest(target=target, api=api), mock.patch.object(fault_suite.subprocess, "Popen"), \
                    tempfile.TemporaryDirectory() as tmp:
                instance = up()
                instance.tool(target, Path(tmp, "tool.log"), api=api)
                self.assertEqual(instance.crew._containers - {instance.device}, expected)

    def test_each_phase_is_timed_from_what_the_readout_does(self):
        from unittest import mock
        from tools.autoflash import readout_beken
        said = []
        with mock.patch.object(output, "event", side_effect=lambda name, **f: said.append(f.get("phase"))), \
                mock.patch.object(output, "say"), mock.patch.object(output, "progress"), \
                mock.patch.object(output, "progress_clear"), \
                mock.patch.object(readout_beken.openbeken, "read_flash", return_value=b"\xff" * readout_beken.WHOLE_FLASH), \
                mock.patch.object(readout_beken.onward, "serve_to_device"), \
                mock.patch("tools.ewelink.relay.answers", return_value=True):
            readout_beken.read_whole_flash(mock.Mock(), "192.0.2.50")
            readout_beken.revert_to_sonoff(mock.Mock(), "192.0.2.50", mock.Mock())
            ctx = mock.Mock(account_devices=lambda: [{"deviceid": "1000abcdef", "online": True}],
                            ewelink_env=lambda: {"EWELINK_PASSWORD": "made-up"})
            readout_beken.wait_for_sonoff(ctx, "1000abcdef")
        for phase, (begins, ends) in fault_suite.READOUT_PHASES.items():
            self.assertLess(said.index(begins), said.index(ends), phase)
            self.assertLessEqual({begins, ends}, output.PHASES)

    def instance(self, tmp, kept=None, answering=False):
        """A device whose runs kept `kept` (a readout.tar's bytes, or None)."""
        run = Path(tmp, "runs/1/run.log")
        run.parent.mkdir(parents=True, exist_ok=True)
        run.write_text("[10:00:00] === run started ===\n", encoding="utf-8")
        if kept is not None:
            (run.parent / fault_suite.READOUT).write_bytes(kept)
        return SimpleNamespace(kind=fault_suite.STATS_DEVICE, runs=lambda: [run], answering=lambda: answering,
                               last_log=lambda: "",
                               last_events=list, stub_said=lambda: b"", run_texts=list,
                               tool=lambda target, log, **options: SimpleNamespace(target=target))

    def outcome(self, sc, instance, kept_after=None, works=True, later=None):
        """`later`: the point in the runs after the first, where not as in it."""
        from unittest import mock
        points = iter([self.reached])
        notes = {}
        tools = []

        def run(target, log, **options):
            tools.append(target)
            if kept_after is not None and len(tools) == kept_after:
                (instance.runs()[0].parent / fault_suite.READOUT).write_bytes(b"whole")
            return SimpleNamespace(wait=lambda timeout=None: 0)
        instance.tool = run
        with mock.patch.object(fault_suite, "finish"), \
                mock.patch.object(fault_suite, "at_point",
                                  side_effect=lambda *a, **k: next(points, later or self.reached)), \
                mock.patch.object(fault_suite, "inject"), mock.patch.object(fault_suite, "recover"), \
                mock.patch.object(fault_suite, "second_cut", return_value=False), \
                mock.patch.object(fault_suite, "settle"), mock.patch.object(fault_suite.time, "sleep"), \
                mock.patch.object(fault_suite, "sonoff_works", return_value=works), \
                mock.patch.object(fault_suite.fault_verdicts, "readout_problems",
                                  side_effect=lambda data, family: [] if data == b"whole" else ["no info.txt"]):
            return fault_suite.readout_scenario(instance, sc, Path("tool.log"), notes), tools, notes

    SC = {"id": "x", "route": "sonoff>readout", "step": "read", "fault": "crash", "arg": 1, "at": 40}
    reached = "reached"

    def test_a_whole_readout_kept_and_sonoff_working_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            outcome, tools, _ = self.outcome({**self.SC, "fault": "outage"}, self.instance(tmp), kept_after=1)
            unhurt, _, _ = self.outcome(self.SC, self.instance(tmp), kept_after=1)
        self.assertEqual((outcome["verdict"], tools), ("PASS", ["readout"]))
        self.assertEqual(unhurt["verdict"], "NOT-FIRED")   # by the run its crash ends

    def test_a_device_left_on_openbeken_is_put_back_on_sonoff_then_read_out_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            instance = self.instance(tmp, answering=True)
            outcome, tools, notes = self.outcome(self.SC, instance, kept_after=3)
        # Still answering as OpenBeken after the conversion, in this stand-in: sent to Sonoff again.
        self.assertEqual(tools[:2], ["readout", "sonoff"])
        self.assertEqual(notes["then"][0], "sonoff")
        self.assertEqual(outcome["verdict"], "PASS")

    def test_none_kept_whole_or_sonoff_not_working_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            outcome, tools, notes = self.outcome(self.SC, self.instance(tmp, kept=b"part"))
        self.assertEqual(outcome["verdict"], "FAIL-READOUT")
        self.assertEqual(len(tools), 1 + fault_suite.RECOVERY_RUNS)
        self.assertEqual(notes["readout"], ["no info.txt"])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.outcome(self.SC, self.instance(tmp), kept_after=1, works=False)[0]["verdict"],
                             "FAIL-NOT-SONOFF")

    def test_a_fault_whose_point_never_came_hides_no_readout_that_failed(self):
        for given, said in (({"kept_after": 1}, "NOT-REACHED"), ({}, "FAIL-READOUT"),
                            ({"kept_after": 1, "works": False}, "FAIL-NOT-SONOFF")):
            with self.subTest(given), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(self, "reached", "missed"):
                outcome, _, notes = self.outcome(self.SC, self.instance(tmp), **given)
                self.assertEqual(outcome["verdict"], said)
                self.assertIn("not_reached", notes)

    def test_a_double_whose_second_never_came_is_not_fired_unless_the_readout_failed(self):
        # It tried one fault, not two. A first that lost the readout, or left
        # the device off Sonoff's firmware, says so all the same.
        sc = dict(self.SC, fault="double", arg="outage-30")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.outcome(sc, self.instance(tmp), kept_after=1)[0]["verdict"], "NOT-FIRED")
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(self.outcome(sc, self.instance(tmp), kept_after=1, works=False)[0]["verdict"],
                             "FAIL-NOT-SONOFF")
        with tempfile.TemporaryDirectory() as tmp:
            outcome, _, notes = self.outcome(sc, self.instance(tmp, kept=b"part"), later="missed")
        self.assertNotIn("second_cut", notes)
        self.assertEqual(outcome["verdict"], "FAIL-READOUT")

    def test_a_doubles_second_waits_for_a_run_still_going(self):
        # Brought once the first run had ended, its computer gone: not applied,
        # NOT-FIRED. The next readout gets it, as it reads again.
        from unittest import mock
        sc = dict(self.SC, fault="double", arg="deviceoff-1")
        with tempfile.TemporaryDirectory() as tmp:
            instance = self.instance(tmp)

            happened_in_order = []

            def run(target, log, **options):
                happened_in_order.append(target)
                return SimpleNamespace(wait=lambda timeout=None: 0, poll=lambda: 0)
            instance.tool = run
            with mock.patch.object(fault_suite, "finish"), \
                    mock.patch.object(fault_suite, "at_point", return_value="reached"), \
                    mock.patch.object(fault_suite, "inject", side_effect=lambda *a, **k: happened_in_order.append(
                        "fault")) as injected, mock.patch.object(fault_suite, "recover"), \
                    mock.patch.object(fault_suite, "settle"), mock.patch.object(fault_suite.time, "sleep"), \
                    mock.patch.object(fault_suite, "sonoff_works", return_value=True), \
                    mock.patch.object(fault_suite.fault_verdicts, "readout_problems", return_value=["no info.txt"]):
                notes = {}
                fault_suite.readout_scenario(instance, sc, Path("tool.log"), notes)
        self.assertEqual(injected.call_count, 2)
        self.assertEqual(happened_in_order[:4], ["readout", "fault", "readout", "fault"])   # the second in the next
        self.assertTrue(notes["second_cut"])

    def test_a_doubles_second_is_looked_for_in_the_read_until_it_ends(self):
        # The read's end, the phase the read ends with: not its start, nor
        # another phase's (a second looked for past it would land elsewhere).
        from unittest import mock
        sc = dict(self.SC, fault="double", arg="outage-30")
        with tempfile.TemporaryDirectory() as tmp:
            instance = self.instance(tmp)
            instance.tool = lambda target, log, **options: SimpleNamespace(wait=lambda timeout=None: 0,
                                                                           poll=lambda: None)

            def brought(instance, run, sc, notes, cut_at, ends):
                notes["second_cut"] = True
                return True
            with mock.patch.object(fault_suite, "finish"), \
                    mock.patch.object(fault_suite, "at_point", return_value="reached"), \
                    mock.patch.object(fault_suite, "inject") as injected, \
                    mock.patch.object(fault_suite, "second_cut", side_effect=brought) as second, \
                    mock.patch.object(fault_suite, "recover"), mock.patch.object(fault_suite, "settle"), \
                    mock.patch.object(fault_suite.time, "sleep"), \
                    mock.patch.object(fault_suite, "sonoff_works", return_value=True), \
                    mock.patch.object(fault_suite.fault_verdicts, "readout_problems",
                                      side_effect=[["no info.txt"], [], [], []]):
                notes = {}
                fault_suite.readout_scenario(instance, sc, Path("tool.log"), notes)
        second.assert_called_once()
        self.assertEqual(second.call_args.args[5], {"event": "phase", "phase": fault_suite.READOUT_PHASES["read"][1]})
        self.assertEqual(second.call_args.args[5], {"event": "phase", "phase": "read-done"})
        self.assertEqual(injected.call_count, 1)   # brought in the read: none in the run after
        self.assertTrue(notes["second_cut"])

    def test_a_point_that_never_came_is_not_reached(self):
        # The read over before 40% of it moved, say: what it waited for kept.
        self.reached = "missed"
        with tempfile.TemporaryDirectory() as tmp:
            outcome, _, notes = self.outcome(self.SC, self.instance(tmp), kept_after=1)
        self.assertEqual(outcome["verdict"], "NOT-REACHED")
        self.assertEqual(notes["not_reached"], "read at 40: event phase (phase read) then 40% moved")

    PLAIN = {"id": "x", "route": "sonoff>readout", "step": "start", "fault": "none", "arg": "unattended", "at": 0}
    DIGEST = "a" * 64

    def sent(self, *, stored=True, whole=True):
        """The readout with no fault, sent to the API beside the device: its
        verdict, and how the tool was run."""
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp, "state/work/runs/1/run.log")
            run.parent.mkdir(parents=True)
            run.write_text("[10:00:00] === run started ===\n", encoding="utf-8")
            api = Path(tmp, "state/api")
            api.mkdir()
            (api / "requests.log").write_text(
                '2026-11-17T10:00:01.000Z POST /v1/wanted 140 -> 200 {"wanted":true,"held":[]}\n'
                f'2026-11-17T10:00:10.000Z POST /v1/readout 9000 -> 201 {{"id":"2026-11-17-{self.DIGEST[:12]}"}}\n',
                encoding="utf-8")
            if stored:
                (api / f"readouts__2026-11-17__{self.DIGEST[:24]}.tar").write_bytes(b"tar")
            runs = []
            instance = SimpleNamespace(kind=fault_suite.STATS_DEVICE, state=Path(tmp, "state"), runs=lambda: [run],
                                       answering=lambda: False,
                                       last_log=lambda: "", last_events=list, stub_said=lambda: b"", run_texts=list,
                                       tool=lambda target, log, **options: runs.append((target, options)))
            with mock.patch.object(fault_suite, "finish"), mock.patch.object(fault_suite, "recover"), \
                    mock.patch.object(fault_suite, "settle"), \
                    mock.patch.object(fault_suite, "sonoff_works", return_value=True), \
                    mock.patch.object(fault_suite.fault_verdicts, "readout_problems",
                                      return_value=[] if whole else ["no info.txt"]):
                outcome = fault_suite.readout_scenario(instance, self.PLAIN, Path(tmp, "x.log"), {})
            self.assertTrue(Path(tmp, "x-api/requests.log").exists())   # what the API was asked, kept
        return outcome["verdict"], runs

    def test_the_readout_with_no_fault_is_sent_to_the_api_and_judged_there(self):
        result, runs = self.sent()
        self.assertEqual((result, runs), ("PASS", [("readout", {"api": True})]))
        self.assertTrue(fault_suite.to_api(self.PLAIN))
        self.assertFalse(fault_suite.to_api(self.SC))

    def test_one_the_api_did_not_keep_whole_fails_as_the_api_says(self):
        self.assertEqual(self.sent(stored=False)[0], "FAIL-NOT-STORED")
        self.assertEqual(self.sent(whole=False)[0], "FAIL-READOUT")

    def test_a_readout_sent_to_the_api_runs_the_computer_with_it(self):
        from unittest import mock
        with mock.patch.object(fault_suite.subprocess, "Popen") as popen, tempfile.TemporaryDirectory() as tmp:
            up().tool("readout", Path(tmp, "tool.log"), api=True)
        self.assertEqual(popen.call_args.args[0][3:5], ["computer", "tools/repo/unattended_run.py"])

    def converted(self, code, said="", answering=True, kept=b"tar", events=()):
        from unittest import mock
        sc = {"id": "x", "route": "openbeken>readout", "step": "start", "fault": "none", "arg": "first-stage", "at": 40}
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "runs/1/run.log")
            log.parent.mkdir(parents=True)
            if kept is not None:
                (log.parent / fault_suite.READOUT).write_bytes(kept)
            instance = SimpleNamespace(tool=lambda target, log, **options: SimpleNamespace(returncode=code),
                                       last_log=lambda: said, answering=lambda: answering, runs=lambda: [log],
                                       last_events=lambda: happened(*events))
            with mock.patch.object(fault_suite, "finish"), \
                    mock.patch.object(fault_suite.fault_verdicts, "first_stage_problems",
                                      side_effect=lambda data, runs: [] if (data, runs) == (b"tar", "openbeken")
                                      else ["wrong"]):
                return fault_suite.readout_scenario(instance, sc, Path("tool.log"), {})["verdict"]

    def test_a_readout_of_a_device_on_openbeken_reads_its_first_stage_alone_leaving_it_as_it_was(self):
        self.assertEqual(self.converted(0), "PASS")
        self.assertEqual(self.converted(1, "[10:00:00] FAILED: Device is offline in eWeLink"), "FAIL-EXIT")
        self.assertEqual(self.converted(0, kept=None), "FAIL-READOUT")
        self.assertEqual(self.converted(0, kept=b"a whole one"), "FAIL-READOUT")
        self.assertEqual(self.converted(0, events=[("phase", {"phase": "serving"})]), "FAIL-SENT")
        self.assertEqual(self.converted(0, answering=False), "FAIL-DISTURBED")

    def test_sonoff_online_is_told_from_the_stub_since_a_moment(self):
        with tempfile.TemporaryDirectory() as tmp:
            instance = fault_suite.Instance(3)
            instance.state = Path(tmp)
            (Path(tmp) / "stub.log").write_bytes(b'{"TZ":{"x":1}}\nlater\n')
            self.assertTrue(instance.online())
            self.assertFalse(instance.online(since=10))

    def test_a_device_started_again_is_not_online_by_what_it_said_before(self):
        with tempfile.TemporaryDirectory() as tmp:
            instance = fault_suite.Instance(3, crew=mock.Mock())
            instance.state, instance.starts = Path(tmp), mock.Mock()
            log = Path(tmp) / "stub.log"
            log.write_bytes(b'{"TZ":{"x":1}}\n')
            with mock.patch.object(instance, "sh"), mock.patch.object(fault_suite.time, "sleep"):
                self.assertFalse(instance.start("sonoff", wait=0.01))
                with mock.patch.object(instance, "sh", side_effect=lambda *_, **__: log.write_bytes(
                        log.read_bytes() + b'{"TZ":{"x":2}}\n')):
                    self.assertTrue(instance.start("sonoff", wait=5))



class RestartImageTests(unittest.TestCase):
    """badimage-restart: an image refused past the times a run sends it again,
    so the run restarts the device (on OpenBeken or the installer) and sends
    it whole."""

    def test_spoilt_once_past_the_runs_limit(self):
        from tools.autoflash import runner
        self.assertEqual(fault_suite.SPOILT_PAST_LIMIT, runner.GO_BACK_LIMIT + 1)

    def test_listed_where_the_device_refusing_it_is_on_openbeken_or_the_installer(self):
        # Not B2's: refused, the device is on Sonoff's firmware, which has no restart.
        ids = {sc["id"] for sc in fault_suite.scenarios() if sc["arg"] == "restart"}
        self.assertEqual(ids, {"openbeken>esphome:O1:badimage-restart", "sonoff>openbeken:N3:badimage-restart",
                               "sonoff>esphome:N2:badimage-restart", "installer>esphome:N2:badimage-restart",
                               "installer>openbeken:N3:badimage-restart", "installer>sonoff:N4:badimage-restart"})



class HandlingScenarioTests(unittest.TestCase):
    """The tool's own handling and the network spoilt, as the Espressif suite tries them."""

    def test_each_step_that_writes_has_them_and_the_readouts_read(self):
        ids = {sc["id"] for sc in fault_suite.scenarios()}
        for fault, arg in fault_suite.OWN_HANDLING + fault_suite.NETWORK:
            with self.subTest(fault=fault, arg=arg):
                self.assertIn(f"sonoff>openbeken:B2:{fault}-{arg}", ids)
                self.assertIn(f"openbeken>sonoff:O2:{fault}-{arg}", ids)
                self.assertNotIn(f"sonoff>openbeken:K1:{fault}-{arg}", ids)   # a check step
                if (fault, arg) != ("ctrlc", "countdown"):   # a readout counts down to no question
                    self.assertIn(f"sonoff>readout:read:{fault}-{arg}", ids)

    def test_named_as_the_espressif_suite_names_them(self):
        from tools.espressif.emulator import fault_suite as espressif
        theirs = {(sc["fault"], sc["arg"] if isinstance(sc["arg"], str) else 0) for sc in espressif.scenarios()}
        for fault, arg in fault_suite.OWN_HANDLING + fault_suite.NETWORK + [("cancel", "switch"), ("token", "login"),
                                                                           ("diskfull", "once")]:
            with self.subTest(fault=fault, arg=arg):
                self.assertIn((fault, arg if isinstance(arg, str) else 0), theirs)

    def test_switched_only_where_there_is_another_firmware_and_signed_in_again_where_ewelink_sends(self):
        ids = {sc["id"] for sc in fault_suite.scenarios()}
        self.assertIn("sonoff>esphome:N2:cancel-switch", ids)
        self.assertNotIn("openbeken>sonoff:O2:cancel-switch", ids)
        self.assertEqual({i for i in ids if i.endswith(":token-login") and ">readout" not in i},
                         {"sonoff>openbeken:B2:token-login", "sonoff>esphome:B2:token-login"})
        self.assertIn("sonoff>openbeken:B4:diskfull-once", ids)


class HandlingFaultTests(unittest.TestCase):
    """What each fault does to the computer, as Docker is asked it."""

    def inject(self, fault, arg, outputs=None, log="", events=(), **given):
        from unittest import mock
        asked, notes = [], {}

        def run(command, **_):
            asked.append(command)
            return SimpleNamespace(returncode=0, stdout=(outputs or {}).get(command[-1], ""), stderr="")
        instance = SimpleNamespace(network="net", computer="pc", last_log=lambda: log, last_events=lambda: list(events))
        with mock.patch.object(fault_suite.time, "sleep"), \
                mock.patch.object(fault_suite.subprocess, "run", side_effect=run):
            fault_suite.inject(instance, fault, arg, notes, target="openbeken", **given)
        return asked, notes

    def test_ctrl_c_and_the_window_closed_reach_the_tool_itself(self):
        # Not the recorder around it: a second Ctrl-C there would end the recorder.
        asked, notes = self.inject("cancel", "continue")
        self.assertEqual(asked, [["docker", "exec", "pc", "pkill", "-INT", "-f", fault_suite.TOOL]] * 2)
        self.assertNotIn("not_applied", notes)
        asked, _ = self.inject("hangup", "continue")
        self.assertEqual(asked, [["docker", "exec", "pc", "pkill", "-HUP", "-f", fault_suite.TOOL]])
        # Once too: sent to the computer's own process, its shell, it never
        # reached the tool (ctrlc-once NOT-FIRED on both suites).
        asked, notes = self.inject("ctrlc", "once")
        self.assertEqual(asked, [["docker", "exec", "pc", "pkill", "-INT", "-f", fault_suite.TOOL]])
        self.assertNotIn("not_applied", notes)

    def test_the_second_ctrl_c_lands_in_the_countdown_the_first_asks(self):
        asked, notes = self.inject("ctrlc", "countdown", log="-- You pressed Ctrl-C\n")
        self.assertEqual([command[4] for command in asked], ["-INT", "-INT"])
        self.assertTrue(notes["countdown_pressed"])

    def test_asleep_the_computer_is_off_the_network_and_stopped_then_all_back(self):
        asked, notes = self.inject("sleep", 600, outputs={"pc": "198.18.62.2\n"})
        self.assertEqual([list(command[1:3]) for command in asked],
                         [["inspect", "--type"], ["network", "disconnect"], ["pause", "pc"], ["unpause", "pc"],
                          ["network", "connect"]])
        asked, _ = self.inject("pcoff", 30, outputs={"pc": "198.18.62.2\n"})
        self.assertNotIn(["pause", "pc"], [list(command[1:3]) for command in asked])

    def test_a_weak_network_is_lossy_both_ways_and_then_taken_off(self):
        asked, _ = self.inject("weak", 60)
        self.assertEqual([command[-1] for command in asked], [fault_suite.WEAK_ON, fault_suite.WEAK_OFF])
        self.assertTrue(all(command[:4] == ["docker", "exec", "-u", "0"] for command in asked))
        self.assertEqual(fault_suite.WEAK_ON.split(" && "), [
            "tc qdisc add dev eth0 root netem delay 150ms 100ms loss 10%",
            "tc qdisc add dev eth0 handle ffff: ingress",
            "tc filter add dev eth0 parent ffff: protocol ip u32 match u32 0 0 action gact ok random netrand drop 10"])

    def test_packets_are_changed_until_one_has_been(self):
        shown = "filter pref 10 ... action order 2: pedit ... Sent 1200 bytes 3 pkt\n"
        asked, notes = self.inject("corrupt", "once", outputs={self.LOOK: shown})
        self.assertEqual(notes["corrupted_packets"], 3)
        self.assertEqual(asked[-1][-1], "tc qdisc del dev eth0 clsact")

    LOOK = fault_verdicts.corrupt_look("eth0", fault_suite.CORRUPT_OFF)

    def test_a_packet_changed_once_the_step_was_over_is_mistimed(self):
        """The step ended between two looks, and the filters took one of the next step's: a PASS."""
        events = [{"at": 1.0, "event": "began", "step": "E1"}, {"at": 1.5, "event": "moved", "what": "OpenBeken", "percent": 5},
                  {"at": 5.0, "event": "done", "step": "E1"}, {"at": 5.1, "event": "began", "step": "K1"}]
        for looked, late in ((4.9, False), (5.2, True)):
            shown = f"filter pref 12 u32\n pedit\n Sent 1500 bytes 1 pkt\nlooked {looked}\n"
            _, notes = self.inject("corrupt", "once", events=events, outputs={self.LOOK: shown},
                                   end={"event": "done", "step": "E1"})
            with self.subTest(looked=looked):
                self.assertEqual(notes.get("mistimed", False), late)

    def test_two_ctrl_c_apart_are_two_the_run_saw(self):
        for arg, times, seen in (("once", 1, True), ("apart", 1, False), ("apart", 2, True)):
            instance, notes = SimpleNamespace(run_texts=lambda times=times: [output.CTRL_C_LOGGED] * times), {}
            fault_suite.note_said(instance, {"fault": "ctrlc", "arg": arg}, notes)
            with self.subTest(arg=arg, times=times):
                self.assertEqual(notes["ctrlc_seen"], seen)

    def test_a_run_that_obeyed_neither_of_two_ctrl_c_is_noted_whatever_came_after(self):
        pressed = f"[10:00:00] {output.CTRL_C_LOGGED}\n"
        for texts, ignored in (([pressed * 2], True), ([pressed * 2, "Converted"], True), ([pressed, pressed], False)):
            with self.subTest(texts=texts):
                fault_suite.note_said(SimpleNamespace(run_texts=lambda texts=texts: texts),
                                      {"fault": "cancel", "arg": "new"}, notes := {})
                self.assertEqual("ctrl_c_ignored" in notes, ignored)

    def test_a_fault_that_took_hold_once_its_step_was_over_is_mistimed(self):
        end = {"event": "done", "step": "B4"}
        for ended_at, late in ((None, False), (time.time() + 60, False), (time.time() - 1, True)):
            events = [{"at": 1.0, "event": "began", "step": "B4"}] + ([{"at": ended_at, **end}] if ended_at else [])
            for fault, arg in (("outage", 30), ("pcoff", 30), ("weak", 60), ("crash", 1), ("ctrlc", "once"),
                               ("cancel", "new"), ("hangup", "continue")):
                notes = {}
                instance = SimpleNamespace(network="net", computer="pc", last_events=lambda events=events: events,
                                           router=lambda how: None)
                with mock.patch.object(fault_suite.time, "sleep"), \
                        mock.patch.object(fault_suite, "computer_address", return_value="198.18.62.2"), \
                        mock.patch.object(fault_suite.subprocess, "run",
                                          return_value=SimpleNamespace(returncode=0, stdout="", stderr="")):
                    fault_suite.bring(instance, fault, arg, notes, mock.Mock(), end)
                with self.subTest(fault=fault, ended_at=ended_at):
                    self.assertEqual("mistimed" in notes, late)
                    self.assertAlmostEqual(notes["took_hold"][0], time.time(), delta=30)

    def test_a_power_cut_that_took_hold_once_its_step_was_over_is_mistimed(self):
        """Seen at E1@90, done half a second after its point: the time is taken as the device is seen off."""
        end = {"event": "done", "step": "E1"}
        for ended_at, late in ((time.time() + 60, False), (time.time() - 1, True)):
            with tempfile.TemporaryDirectory() as tmp:
                serial = Path(tmp, "serial.log")
                serial.write_bytes(b"booted\n")
                instance = SimpleNamespace(state=Path(tmp),
                                           last_events=lambda ended_at=ended_at: [{"at": ended_at, **end}],
                                           power=lambda how, serial=serial: serial.write_bytes(
                                               b"booted\n" + fault_suite.SWITCHED_OFF))
                with mock.patch.object(fault_suite.time, "sleep"):
                    fault_suite.bring(instance, "deviceoff", 1, notes := {}, mock.Mock(), end)
            with self.subTest(late=late):
                self.assertNotIn("not_applied", notes)
                self.assertEqual("mistimed" in notes, late)

    def test_the_packet_changed_is_of_what_the_step_moves_and_the_result_says_so(self):
        """Seen at an ESP8266's W2: the packet changed was an answer of Tasmota's uptime, before the upload."""
        shown = ("filter protocol ip pref 13 u32 chain 0 fh 800::800\n action order 2: pedit action pipe\n"
                 "  Sent 1476 bytes 1 pkt\n")
        upload = [{"event": "began", "step": "E1"}, {"event": "moved", "what": "OpenBeken", "percent": 5}]
        backup = [{"event": "began", "step": "B4"}, {"event": "moved", "what": "backup", "percent": 5}]
        still = [{"event": "moved", "what": "backup", "percent": 100}, {"event": "began", "step": "W2"}]
        for events, ways in ((upload, {"egress"}), (backup, {"ingress"}), (still, {"egress", "ingress"})):
            with self.subTest(events=events):
                asked, notes = self.inject("corrupt", "once", events=events, outputs={self.LOOK: shown})
                added = [words for words in asked[0][-1].split("; ") if words.startswith("tc filter add")]
                self.assertEqual({words.split()[5] for words in added}, ways)
                self.assertEqual({words.split()[words.split().index("pipe") + 1] for words in added},
                                 {"2" if events is still else "20"})
                self.assertEqual(any("0x0080 0xff80" in words for words in added), events is still)
        _, notes = self.inject("corrupt", "once", events=upload, outputs={self.LOOK: shown})
        self.assertEqual(notes["corrupted"],
                         "1 packet(s), 1476 bytes, to the device, of OpenBeken, 5% of it told as moved")

    def test_a_second_run_beside_it_must_be_refused(self):
        from unittest import mock
        refused = "Stopped: another run is converting this device (12:34:56:ab:cd:ef) right now"
        for target, said, wanted in (("openbeken", refused, True), ("openbeken", "Converted", False),
                                     ("readout", refused, True)):
            with self.subTest(target=target, said=said), mock.patch.object(
                    fault_suite, "as_you", return_value=SimpleNamespace(returncode=1, stdout=said, stderr="")) as beside:
                notes = {}
                fault_suite.second_run(SimpleNamespace(), target, notes)
                self.assertEqual(notes["second_refused"], wanted)
                self.assertIn("readout" if target == "readout" else "--firmware", beside.call_args.args)

    def test_the_disk_fills_for_the_tools_own_files_then_is_freed(self):
        asked, notes = self.inject("diskfull", "once", outputs={fault_suite.TOOL: "321\n"})
        limits = [command[-1] for command in asked if "prlimit" in command]
        self.assertEqual(limits, [f"--fsize={fault_verdicts.DISKFULL_LIMIT}:", "--fsize=unlimited:"])
        self.assertEqual(notes["diskfull_pid"], "321")

    def test_the_disk_stays_full_until_the_run_says_a_file_did_not_fit(self):
        """A readout is written two minutes after its read ends, the disk long freed: PASS, nothing refused."""
        logs, limits = iter(["", "", "OSError: [Errno 27] File too large"]), []
        instance = SimpleNamespace(computer="pc", last_log=lambda: next(logs))
        with mock.patch.object(fault_suite.time, "sleep") as slept, mock.patch.object(fault_suite, "running", return_value=True), \
                mock.patch.object(fault_suite, "as_you", side_effect=lambda _i, *command, **_: limits.append(
                    (command[-1], slept.call_count)) or SimpleNamespace(returncode=0)), \
                mock.patch.object(fault_suite.emulator_harness, "answered", return_value=SimpleNamespace(stdout="321\n")):
            fault_suite.fill_disk(instance, {})
        self.assertEqual(limits, [(f"--fsize={fault_verdicts.DISKFULL_LIMIT}:", 0), ("--fsize=unlimited:", 2)])

    def test_a_disk_that_refused_no_file_proves_nothing(self):
        sc = {"route": "sonoff>openbeken", "step": "B4", "fault": "diskfull", "arg": "once"}
        for text, said in (("Backed up", "NOT-FIRED"), ("OSError: [Errno 27] File too large", None)):
            instance, notes = SimpleNamespace(run_texts=lambda text=text: [text]), {}
            fault_suite.note_said(instance, sc, notes)
            self.assertEqual(fault_suite.untried(instance, sc, notes, 1), said)
        # Less than a Beken backup's largest file, which fitted: nothing was refused, and it passed.
        self.assertLess(fault_verdicts.DISKFULL_LIMIT, 131_072)

    def test_no_run_to_fill_the_disk_for_is_not_applied(self):
        _, notes = self.inject("diskfull", "once")
        self.assertTrue(notes["not_applied"])


class HandlingVerdictTests(unittest.TestCase):
    def verdict(self, fault, arg, notes=None, ok=True, runs=1, texts=()):
        return fault_suite.handling_verdict({"fault": fault, "arg": arg}, notes or {}, ok, runs, lambda: list(texts))

    def test_as_the_espressif_suite_judges_them(self):
        self.assertEqual(self.verdict("ctrlc", "once", runs=2), "FAIL-STOPPED")
        self.assertEqual(self.verdict("ctrlc", "apart", runs=2), "FAIL-STOPPED")
        self.assertIsNone(self.verdict("ctrlc", "apart"))
        self.assertEqual(self.verdict("ctrlc", "countdown", {"countdown_pressed": True}), "FAIL-NOT-STOPPED")
        self.assertIsNone(self.verdict("ctrlc", "countdown", {"countdown_pressed": True}, runs=2))
        self.assertEqual(self.verdict("hangup", "continue"), "FAIL-NOT-STOPPED")
        self.assertEqual(self.verdict("hangup", "continue", runs=2), "FAIL-NO-NOTE")
        self.assertIsNone(self.verdict("hangup", "continue", runs=2, texts=["it stopped when its window\n was closed"]))
        # Closed once the run had ended, the next finds nothing to convert;
        # closed part way, a run that then finds nothing to convert still fails.
        nothing = "The device already runs ESPHome: there is nothing to convert."
        self.assertIsNone(self.verdict("hangup", "continue", runs=2, texts=["Conversion complete!", nothing]))
        self.assertEqual(self.verdict("hangup", "continue", runs=2, texts=["Stage 6 - Underway", nothing]),
                         "FAIL-NO-NOTE")
        # A readout is never carried on, so the next says nothing of the last.
        self.assertIsNone(fault_suite.handling_verdict({"fault": "hangup", "arg": "continue",
                                                        "route": "sonoff>readout"}, {}, True, 2, list))
        self.assertEqual(self.verdict("second", "run"), "FAIL-NOT-REFUSED")
        self.assertEqual(self.verdict("second", "run", {"second_refused": True}, runs=2), "FAIL-DISTURBED")
        self.assertIsNone(self.verdict("second", "run", {"second_refused": True}))

    def test_a_backup_is_whole_when_every_file_is_as_its_manifest_says(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            backup = Path(tmp, "work/captures/devices/12-34-56-ab-cd-ef/sonoff-backup")
            backup.mkdir(parents=True)
            instance = SimpleNamespace(state=Path(tmp))
            self.assertFalse(fault_suite.backup_whole(instance))   # none taken
            (backup / "config.bin").write_bytes(b"data")
            (backup / "backup.json").write_text(json.dumps({"regions": {"config.bin": {
                "sha256": hashlib.sha256(b"data").hexdigest()}}}), encoding="utf-8")
            self.assertTrue(fault_suite.backup_whole(instance))
            (backup / "config.bin").write_bytes(b"da")
            self.assertFalse(fault_suite.backup_whole(instance))

    def test_a_backup_is_judged_by_the_suite_the_device_runs_in(self):
        # Each family files its own manifest: an ESP8266's has no regions.
        asked = []
        suite = SimpleNamespace(backup_whole=lambda instance: asked.append(instance) or False)
        device = type("Device", (), {"suite": suite})()
        self.assertFalse(fault_suite.backup_held(device))
        self.assertEqual(asked, [device])
        with mock.patch.object(fault_suite, "backup_whole", return_value=True) as beken:
            self.assertTrue(fault_suite.backup_held(SimpleNamespace(state=None)))
        beken.assert_called_once()


class CancelRunsTests(unittest.TestCase):
    def runs(self, arg, target="openbeken", said=("",), converts_after=1):
        from unittest import mock
        sc = {"route": f"sonoff>{target}", "step": "B2", "fault": "cancel", "arg": arg, "at": 40}
        made, judged = [], []
        done = iter([False] * converts_after + [True])
        words = iter(said)
        instance = SimpleNamespace(tool=lambda target, log, **options: made.append((target, options)),
                                   last_state=lambda: {}, run_texts=lambda: [output.CTRL_C_LOGGED], last_events=list,
                                   last_log=lambda: next(words, ""))

        def converted(log):
            judged.append(log)
            return next(done, True)
        with mock.patch.object(fault_suite, "wait_for_step", return_value=True), \
                mock.patch.object(fault_suite, "at_point", return_value="reached"), \
                mock.patch.object(fault_suite, "inject"), mock.patch.object(fault_suite, "finish"), \
                mock.patch.object(fault_suite, "recover"), mock.patch.object(fault_suite.time, "sleep"), \
                mock.patch.object(fault_suite, "happened", return_value=False), \
                mock.patch.object(fault_suite, "converted", side_effect=converted):
            outcome = fault_suite.step_scenario(instance, sc, target, Path("tool.log"), {})
        self.assertEqual(set(judged), {Path("tool.log")}, "judged by the scenario's own log")
        # The route run_scenario's end checks judge the device on.
        return outcome["verdict"], made, outcome["route"]

    def test_after_ctrl_c_twice_a_person_carries_on_starts_afresh_or_switches(self):
        result, made, _ = self.runs("continue")
        self.assertEqual(result, "PASS")
        self.assertEqual(made[1], ("openbeken", {"new": False, "firmware": True}))
        _, made, _ = self.runs("new")
        self.assertEqual(made[1], ("openbeken", {"new": True, "firmware": True}))
        _, made, route = self.runs("switch")
        self.assertEqual(made[1], ("esphome", {"new": False, "firmware": True}))
        self.assertEqual(route, "sonoff>esphome")   # converted to the other firmware

    def test_a_switch_refused_part_way_is_started_again_with_new_as_the_run_says(self):
        refused = f"The device {fault_suite.SWITCH_REFUSED} ESPHome part way. Start again with --new."
        _, made, route = self.runs("switch", said=(refused,), converts_after=2)
        self.assertEqual(made[1:], [("esphome", {"new": False, "firmware": True}),
                                    ("esphome", {"new": True, "firmware": True})])
        self.assertEqual(route, "sonoff>esphome")


class PrepTests(unittest.TestCase):
    def setUp(self):
        saved_starts_kept_apart(self)

    def test_two_kinds_prepped_in_one_tree_keep_their_own_saved_devices(self):
        # As two Espressif kinds' preps in one tree once took the same names:
        # an S61's and a Basic 1GS's device on OpenBeken, each kept.
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "SAVED", Path(tmp, "saved")):
            for kind in (fault_suite.kinds.SONOFF_S61, fault_suite.kinds.SONOFF_BASIC_1GS):
                state = Path(tmp, kind.key)
                (state / "flash.bin").parent.mkdir(parents=True)
                (state / "flash.bin").write_text(kind.key, encoding="utf-8")
                instance = SimpleNamespace(state=state, stop=lambda: None, stops=never_stopped())
                with mock.patch.object(fault_suite, "STATS_DEVICE", kind), mock.patch("builtins.print"):
                    fault_suite.save(instance, "openbeken")
            kept = sorted((path / "flash.bin").read_text(encoding="utf-8") for path in Path(tmp, "saved").iterdir())
        self.assertEqual(kept, sorted([fault_suite.kinds.SONOFF_S61.key, fault_suite.kinds.SONOFF_BASIC_1GS.key]))

    def test_a_prep_saying_its_own_restarts_makes_each_conversion_through_to_esphome(self):
        # Its device saved on OpenBeken and started again: unsaid, that restart would look like one
        # from outside, and the conversion to ESPHome would end at its first run (EmulatorLost).
        instance = fault_suite.Instance(81)
        container = [0]   # the device's container now: a new one at each start

        def sh(*args, **kwargs):
            container[0] += args[0] == "device"
            return subprocess.CompletedProcess(args, 0, "", "")

        def reset(start):
            instance.starts = emulator_harness.EmulatorStarts(lambda: f"c{container[0]}", lambda: "")
        saved, runs = [], []

        def popen(command, **kwargs):
            kwargs["stdout"].close()
            runs.append(command)
            return mock.Mock()
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "OUT", Path(tmp)), \
                mock.patch.object(fault_suite.batch_workers.Workers, "stop_on_signals"), \
                mock.patch.object(fault_suite, "Instance", return_value=instance), \
                mock.patch.object(fault_suite.emulator_cap, "take", return_value=[81]), \
                mock.patch.object(fault_suite.emulator_cap, "hold"), \
                mock.patch.object(instance, "sh", side_effect=sh), mock.patch.object(instance, "reset", reset), \
                mock.patch.object(instance, "ready", return_value=True), mock.patch.object(instance, "finish"), \
                mock.patch.object(fault_suite.subprocess, "Popen", side_effect=popen), \
                mock.patch.object(fault_suite, "wait_for_step", return_value=True), \
                mock.patch.object(fault_suite.emulator_harness, "answered"), \
                mock.patch.object(fault_suite, "converted", return_value=True), \
                mock.patch.object(fault_suite, "save", side_effect=lambda instance, firmware, only=None: saved.append(firmware)), \
                mock.patch.object(fault_suite.prune_captures, "suggest"), mock.patch("builtins.print"):
            fault_suite.prep(first=81)
        self.assertEqual(saved, ["installer", "openbeken", "esphome"])
        self.assertEqual(len(runs), 3)
        self.assertFalse(instance.starts.outside)

    def chains(self, only=None, fails=False):
        """prep(81, count=2, only) with each instance's device stood in for: each (instance, start saved), and what
        it raised (None)."""
        saved, raised = [], None
        lock = threading.Lock()

        def instance(n, crew):
            made = mock.MagicMock(n=n, state=Path(f"state-{n}"))
            made.start.side_effect = lambda firmware: not (fails and firmware == "sonoff" and n == 81)
            return made

        def keep(instance, firmware, only=None):
            with lock:
                saved.append((instance.n, firmware))
        with mock.patch.object(fault_suite, "Instance", side_effect=instance), \
                mock.patch.object(fault_suite.emulator_cap, "take",
                                  side_effect=lambda family, first, count: range(first, first + count)), \
                mock.patch.object(fault_suite, "making_lock", return_value=contextlib.nullcontext()), \
                mock.patch.object(fault_suite, "wait_for_step", return_value=True), \
                mock.patch.object(fault_suite.emulator_harness, "answered"), \
                mock.patch.object(fault_suite, "converted", return_value=True), \
                mock.patch.object(fault_suite, "save", side_effect=keep), \
                mock.patch.object(fault_suite.prune_captures, "suggest"), mock.patch("builtins.print"), \
                mock.patch.object(fault_suite.saved_starts, "say"), tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(fault_suite, "OUT", Path(tmp)):
            try:
                fault_suite.prep(81, crew=mock.Mock(guard=contextlib.nullcontext), only=only, count=2)
            except SystemExit as exc:
                raised = exc
        return saved, raised

    def test_prep_makes_its_two_chains_each_on_an_instance_of_its_own(self):
        saved, raised = self.chains()
        self.assertIsNone(raised)
        self.assertEqual(sorted(firmware for _, firmware in saved), ["esphome", "installer", "openbeken"])
        on = {firmware: n for n, firmware in saved}
        self.assertNotEqual(on["installer"], on["openbeken"])
        self.assertEqual(on["openbeken"], on["esphome"], "ESPHome is made from the device on OpenBeken")
        self.assertLess([firmware for _, firmware in saved].index("openbeken"),
                        [firmware for _, firmware in saved].index("esphome"))

    def test_prep_runs_only_the_chain_of_the_starts_given_and_names_one_that_fails(self):
        saved, _ = self.chains(only={"installer"})
        self.assertEqual([firmware for _, firmware in saved], ["installer"])
        saved, raised = self.chains(fails=True)
        self.assertEqual(len(saved) + 1, 3, "the other chain made its starts")
        self.assertRegex(str(raised), "(installer|converted): the device did not come online")

    def test_prep_says_how_to_clear_old_trees_and_images(self):
        # As the Espressif suite's prep does: one line, where there is much to clear.
        import inspect
        self.assertIn("prune_captures.suggest()", inspect.getsource(fault_suite.prep))


class OtherSuiteTests(unittest.TestCase):
    """The runner run with another emulator's suite (fault_suite.suite_of):
    a module of the same names, whose scenarios, devices, starts and results
    are its own, run as this module runs its own."""

    def made_up(self, tmp: str):
        """A made-up suite of an ESP8266 device, its files in `tmp`: two
        scenarios, one start its prep makes, and a device that records what
        is asked of it."""
        import types
        suite = types.ModuleType("made_up_suite", "made-up suite: its usage")
        made = self.made = []

        class Instance(fault_suite.Instance):
            def __init__(self, n, crew=None):
                self.n, self.crew, self.computer = n, crew, f"made-up-computer-{n}"
                self.state, self.starts = Path(tmp, f"state-{n}"), containers("a")
                self.stops = never_stopped()
                made.append(("instance", n))

            def reset(self, start):
                made.append(("reset", start))

            def start(self, firmware, wait=0):
                made.append(("start", firmware))
                return True

            def tool(self, target, log, new=False, **_):
                made.append(("tool", target, Path(log).name))
                return SimpleNamespace(wait=lambda timeout=None: made.append(("waited", timeout)))

            def stop(self):
                made.append(("stop",))

            def finish(self):
                made.append(("finish",))
        Instance.suite = suite
        rows = [{"id": f"sonoff>tasmota:L1:deviceoff-{arg}", "route": "sonoff>tasmota", "step": "L1",
                 "fault": "deviceoff", "arg": arg, "at": 40} for arg in (1, 30)]
        suite.__dict__.update(
            Instance=Instance, DEVICE=fault_suite.kinds.SONOFF_S20, STATS_DEVICE=fault_suite.kinds.SONOFF_S20,
            OUT=Path(tmp, "suite"), RESULTS=Path(tmp, "suite/results.jsonl"), SAVED=Path(tmp, "saved"),
            WORKERS="MADE_UP_WORKERS", RUN_LIMIT=77, ROUTES={"sonoff>tasmota": ("L1",)}, STILL_STEPS=set(),
            OTHER={}, BUILT_HERE=("esphome",), STARTS={"tasmota": "prep"}, NAMED_LISTS={}, prep_at_once=lambda only=(): 1,
            MADE_TOGETHER=(), kept_with=lambda start: [],
            scenarios=lambda quick=False: rows[:1] if quick else list(rows),
            scenario_point=lambda sc: ([{"event": "began", "step": sc["step"]}], []),
            start_of=lambda route: route.split(">")[0], needed_starts=lambda todo: {},
            saved=lambda start: Path(tmp, "saved", start), whose=lambda: "made-up", recipe_of=lambda start: None,
            start_problem=lambda start: None, prep_command=lambda maker: f"made_up.py {maker}",
            cannot_make=lambda start, maker: None, dump_absent=lambda: None,
            keep_for_saving=fault_suite.keep_for_saving, suite_roots=lambda: [Path(tmp, "suite")],
            migrate=lambda: ["moved nothing"], start_held=lambda instance, sc: None, NOT_YET={},
            spoilt_firmware=lambda instance, target, sc: None,
            bricked=mock.Mock(return_value=False),
            latest=lambda firmware: "2026.1.0", release_of=lambda instance, firmware: "2025.12.0",
            meter_demand=mock.Mock(return_value=None), prep=mock.Mock())
        return suite

    def test_suite_of_is_the_devices_own_and_this_module_for_anything_else(self):
        with tempfile.TemporaryDirectory() as tmp:
            suite = self.made_up(tmp)
            self.assertIs(fault_suite.suite_of(suite.Instance(81)), suite)
        self.assertIs(fault_suite.suite_of(fault_suite.Instance(81)), fault_suite)
        for stand_in in (SimpleNamespace(), mock.Mock(), mock.MagicMock()):
            self.assertIs(fault_suite.suite_of(stand_in), fault_suite)

    def test_a_batch_runs_the_suites_scenarios_on_its_devices_and_records_them_as_its_familys(self):
        ran = []
        with tempfile.TemporaryDirectory() as tmp:
            suite = self.made_up(tmp)
            with mock.patch.object(fault_suite, "run_scenario",
                                   side_effect=lambda instance, sc: ran.append((instance.suite, instance.n, sc["id"]))
                                   or {"verdict": "PASS"}), \
                    mock.patch.dict(fault_suite.os.environ, {"MADE_UP_WORKERS": "1"}), \
                    mock.patch.object(fault_suite.emulator_cap, "take", return_value=[81]) as took, \
                    mock.patch.object(fault_suite.emulator_stats, "engine", side_effect=lambda family: f"{family}-engine"), \
                    mock.patch.object(fault_suite.emulator_stats, "image", side_effect=lambda family: f"{family}-image"), \
                    mock.patch.object(fault_suite.emulator_stats, "began") as began, \
                    mock.patch.object(fault_suite.emulator_stats, "fault_run"), \
                    mock.patch.object(fault_suite.emulator_stats, "send", return_value=""), \
                    mock.patch.object(fault_suite.cpu_load, "wait_for_room"), \
                    mock.patch.object(fault_suite.scenario_times, "times", return_value={}), \
                    mock.patch("builtins.print"):
                fault_suite.batch(first=81, suite=suite)
                rows = [json.loads(line) for line in suite.RESULTS.read_text(encoding="utf-8").splitlines()]
                passed = fault_suite.all_passed(suite=suite)
        self.assertEqual(sorted(ran), [(suite, 81, sc["id"]) for sc in suite.scenarios()])
        self.assertEqual(took.call_args.args[:3], ("esp8266", 81, 1))
        self.assertEqual({(row["engine"], row["image"]) for row in rows}, {("esp8266-engine", "esp8266-image")})
        self.assertEqual(sorted(row["id"] for row in rows), sorted(sc["id"] for sc in suite.scenarios()))
        self.assertEqual((began.call_args.args[0], began.call_args.kwargs["family"]), (suite.OUT, "esp8266"))
        self.assertTrue(passed)

    def test_its_starts_are_made_by_its_own_makers(self):
        with tempfile.TemporaryDirectory() as tmp:
            suite = self.made_up(tmp)
            needs = fault_suite.needs(81, crew="its crew", suite=suite)
            self.assertEqual(list(needs.makers), ["prep"])
            needs.makers["prep"]({"tasmota"})
            self.assertEqual(suite.prep.call_args.args, (81, saved_starts.admitted, "its crew", {"tasmota"}))
            self.assertEqual((needs.saved, needs.command("prep")), (suite.SAVED, "made_up.py prep"))

    def test_a_run_is_given_its_suites_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            instance = self.made_up(tmp).Instance(81)
        waited = []
        fault_suite.finish(SimpleNamespace(wait=lambda timeout: waited.append(timeout)), instance)
        fault_suite.finish(SimpleNamespace(wait=lambda timeout: waited.append(timeout)), SimpleNamespace())
        self.assertEqual(waited, [77, fault_suite.RUN_LIMIT])

    def judging(self, tmp, starts=None):
        """A made-up suite's device, to run run_scenario on (its scenario's body
        given by each test), with `starts` (a device's container that stays,
        else)."""
        suite = self.made_up(tmp)
        instance = suite.Instance(81)
        instance.starts = starts or containers("a")
        instance.account = lambda sc, folder: None
        for name, value in (("runs", list), ("all_events", list), ("run_texts", list), ("stub_said", bytes),
                            ("dhcp_log", str), ("last_log", str), ("last_state", dict),
                            ("last_outcome", lambda since: None), ("records", lambda: Path(tmp, "records")),
                            ("name_problems", lambda target, notes: [])):
            setattr(instance, name, value)
        return suite, instance

    def run_judged(self, instance, sc, body):
        with mock.patch.object(fault_suite, "MemoryWatch"), \
                mock.patch.object(fault_suite, "Person", return_value=mock.Mock(
                    silence=fault_suite.emulator_harness.Silence(), is_alive=lambda: False)), \
                mock.patch.object(fault_suite, "step_scenario", side_effect=body), \
                mock.patch.object(fault_suite.fault_verdicts, "checks_problem", return_value=None), \
                mock.patch("builtins.print"):
            return fault_suite.run_scenario(instance, sc)

    def test_a_scenario_is_kept_and_judged_where_its_suite_says(self):
        with tempfile.TemporaryDirectory() as tmp:
            suite, instance = self.judging(tmp)
            sc = suite.scenarios()[0]

            def ended(verdict):
                return lambda *_: {"verdict": verdict, "runs": 1}
            outcome = self.run_judged(instance, sc, ended("PASS"))
            kept = (suite.OUT / "logs").is_dir()
            # Converted to a firmware built here, but not on this checkout's release (its suite's latest).
            built = self.run_judged(instance, dict(sc, route="sonoff>esphome"), ended("PASS"))
            # A fault in the end-of-run check, which no run waited for the device in.
            suite.spoilt_firmware = lambda instance, target, sc: "not the pinned one"
            spoilt = self.run_judged(instance, sc, ended("PASS"))
            suite.spoilt_firmware = lambda instance, target, sc: None
            suite.start_held = lambda instance, sc: "the route went another way"
            # Its start not held: what would count as done is NOT-FIRED - a brick in its window too,
            # which came on another route's write of the same span - and a failure stands.
            not_held = {verdict: self.run_judged(instance, sc, ended(verdict))
                        for verdict in ("PASS", "EXPECTED-BRICK", "NO-TRAFFIC", "FAIL", "BRICK")}
        self.assertEqual(self.made[1], ("reset", "sonoff"))
        self.assertTrue(kept)
        self.assertEqual(outcome["verdict"], "PASS")
        self.assertEqual((built["verdict"], built["notes"]["release"]), ("FAIL-NOT-LATEST", "esphome 2025.12.0"))
        self.assertEqual((spoilt["verdict"], spoilt["notes"]["spoilt_firmware"]),
                         ("FAIL-SPOILT-FIRMWARE", "not the pinned one"))
        suite.meter_demand.assert_any_call({}, "esphome")
        self.assertEqual({verdict: row["verdict"] for verdict, row in not_held.items()},
                         {"PASS": "NOT-FIRED", "EXPECTED-BRICK": "NOT-FIRED", "NO-TRAFFIC": "NOT-FIRED",
                          "FAIL": "FAIL", "BRICK": "BRICK"})
        self.assertEqual(not_held["EXPECTED-BRICK"]["notes"]["start_not_held"], "the route went another way")

    def test_a_fault_never_tried_hides_no_failure(self):
        """An end check its fault missed was NOT-FIRED before its screens and handshakes were looked at."""
        def ended(verdict, result="Converted"):
            def body(instance, sc, target, log, notes):
                log.write_text(f"--- computer\nResult: {result}\nExit code 0 - finished\n", encoding="utf-8")
                return {"verdict": verdict, "runs": 1}
            return body
        with tempfile.TemporaryDirectory() as tmp:
            suite, instance = self.judging(tmp)
            sc = suite.scenarios()[0]
            for nothing in sorted(fault_verdicts.UNTRIED):
                with self.subTest(nothing):
                    self.assertEqual(self.run_judged(instance, sc, ended(nothing))["verdict"], nothing)
                    with mock.patch.object(fault_suite.fault_verdicts, "screen_problems", return_value=["shown twice"]):
                        self.assertEqual(self.run_judged(instance, sc, ended(nothing))["verdict"], "FAIL-SCREEN")
                    # Not converted by the run it made: the tool's failure, whatever became of the fault.
                    self.assertEqual(self.run_judged(instance, sc, ended(nothing, "Stopped"))["verdict"], "FAIL")

    def test_a_device_any_fault_bricked_whose_container_went_is_a_brick_never_lost_from_outside(self):
        # A timed deviceoff, no write cut, that left a flash bekensim's loader refuses: the supervisor
        # stops, its container with it. The look before the person's next run (recover) took that for
        # an emulator lost from outside: EMULATOR-RESTARTED, then EMULATOR-LOST-AGAIN - done.
        looks = []
        starts = emulator_harness.EmulatorStarts(
            lambda: looks.append(1) or ("container-1" if len(looks) == 1 else emulator_harness.GONE), lambda: "")
        ran = []
        with tempfile.TemporaryDirectory() as tmp:
            suite, instance = self.judging(tmp, starts)
            suite.bricked.return_value = True

            def body(instance, sc, target, log, notes):   # the first run bricked it; the person tries again
                ran.append(1)
                fault_suite.recover(instance, target, notes)
                ran.append(2)
                return {"verdict": "FAIL", "runs": 2}
            outcome = self.run_judged(instance, suite.scenarios()[0], body)
        self.assertEqual(ran, [1], "no run more is made at it")
        self.assertEqual(outcome["verdict"], "BRICK")
        self.assertTrue(outcome["notes"]["bricked"])
        self.assertEqual(suite.bricked.call_count, 1)

    def test_a_device_any_fault_bricked_with_its_container_there_is_a_brick_once_its_runs_are_done(self):
        # eboot looping, the container standing: the runs' FAIL was the brick's, never accepted.
        with tempfile.TemporaryDirectory() as tmp:
            suite, instance = self.judging(tmp)
            suite.bricked.return_value = True
            bricked = self.run_judged(instance, suite.scenarios()[0], lambda *_: {"verdict": "FAIL", "runs": 4})
            suite.bricked.reset_mock()
            passed = self.run_judged(instance, suite.scenarios()[0], lambda *_: {"verdict": "PASS", "runs": 1})
        self.assertEqual(bricked["verdict"], "BRICK")
        self.assertEqual(passed["verdict"], "PASS")
        suite.bricked.assert_not_called()   # a converted device is not asked

    def test_a_device_bricked_though_its_write_cut_never_came_is_a_brick(self):
        # Judged by its write cut alone, which had none to judge: a plain FAIL.
        with tempfile.TemporaryDirectory() as tmp:
            suite, instance = self.judging(tmp)
            suite.bricked.return_value = True
            sc = dict(suite.scenarios()[0], part="table")
            for said, cut, verdict in (("NOT-REACHED", None, "BRICK"), ("FAIL", None, "BRICK"),
                                       ("EXPECTED-BRICK", "erase 0x0", "EXPECTED-BRICK"), ("FAIL", "erase 0x0", "FAIL")):
                def body(instance, sc, target, log, notes, said=said, cut=cut):
                    notes.update({"cut": cut} if cut else {})
                    return {"verdict": said, "runs": 4}
                with self.subTest(said=said, cut=cut), \
                        mock.patch.object(fault_suite, "write_cut_scenario", side_effect=body):
                    self.assertEqual(self.run_judged(instance, sc, None)["verdict"], verdict)

    def test_a_run_stopped_by_an_error_not_foreseen_is_said_whatever_its_scenario_found_wrong(self):
        with tempfile.TemporaryDirectory() as tmp:
            suite, instance = self.judging(tmp)
            with mock.patch.object(fault_suite.fault_verdicts, "unexpected", return_value=True):
                for ended, verdict in (("FAIL-EXIT", "FAIL-UNEXPECTED"), ("FAIL-DISTURBED", "FAIL-UNEXPECTED"),
                                       ("EXPECTED-BRICK", "FAIL-UNEXPECTED"), ("BRICK", "BRICK")):
                    with self.subTest(ended=ended):
                        row = self.run_judged(instance, suite.scenarios()[0],
                                              lambda *_, ended=ended: {"verdict": ended, "runs": 1})
                        self.assertEqual(row["verdict"], verdict)

    def test_its_command_line_is_its_own(self):
        with tempfile.TemporaryDirectory() as tmp:
            suite = self.made_up(tmp)
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                listed = fault_suite.main(["list"], suite)
                quick = fault_suite.main(["list", "quick"], suite)
                openbeken = fault_suite.main(["list", "openbeken"], suite)
                update = fault_suite.main(["prep-update"], suite)
            with mock.patch.object(fault_suite, "batch") as batch, \
                    mock.patch.object(fault_suite.emulator_instances, "running", return_value=set()), \
                    mock.patch.object(fault_suite, "all_passed", return_value=True) as passed, \
                    mock.patch.object(fault_suite.fault_status, "main", return_value=0) as status, \
                    mock.patch("builtins.print"):
                fault_suite.main(["batch", "--first-instance", "81"], suite)
                fault_suite.main(["status"], suite)
        ids = [sc["id"] for sc in suite.scenarios()]
        self.assertEqual((listed, quick, openbeken, update), (0, 0, 2, 2))
        self.assertEqual(out.getvalue().split("\n")[:3], [*ids, ids[0]])
        # No list nor command of the Beken suite's own: its usage, its own.
        self.assertIn("list takes quick or gate", err.getvalue())
        self.assertIn("made-up suite: its usage", out.getvalue())
        self.assertIn("moved nothing", err.getvalue())
        batch.assert_called_once_with(None, 81, True, suite=suite)
        passed.assert_called_once_with(None, suite=suite)
        self.assertEqual(status.call_args.args[2], suite.OUT)


class WriteCutTests(unittest.TestCase):
    """A power cut at a flash write (write_cut_scenario), with a made-up suite
    that names one, a made-up device's serial output and journal: where the
    cut landed, and how the device ended."""

    FLAG = (0x3FC000, 0x3FD000)
    CUT = {"cut": "erase:0x3fc000:1", "span": FLAG, "event": "user1_start-parameter_flag",
           "keep_off": "program:0x0ff000"}
    SC = {"id": "sonoff>tasmota:L1user1_start-parameter_flag@erased:deviceoff-5", "route": "sonoff>tasmota",
          "step": "L1", "fault": "deviceoff", "arg": 5, "at": "erased", "write": "flag",
          "part": "user1_start-parameter_flag"}
    LINE = "[ESP] power cut at erase 0x3fc000 (change #41)\n"

    @staticmethod
    def phases(*names, step="L1", done=False):
        return happened(("began", {"step": step}), *(("phase", {"phase": name}) for name in names),
                        *((("done", {"step": step}),) if done else ()))

    def fired(self, *names, address=0x3FC000, **more):
        return {"kind": "erase", "address": address, "change": 41, "events": self.phases(*names, **more)}

    def test_a_cut_in_its_parts_write_landed(self):
        self.assertIsNone(fault_suite.cut_landing(
            self.fired("user1_start-parameter_copy", "user1_start-parameter_flag"), self.CUT, "L1"))

    def test_a_cut_before_its_parts_event_or_after_the_next_is_mistimed(self):
        before = fault_suite.cut_landing(self.fired("user1_start-parameter_copy"), self.CUT, "L1")
        after = fault_suite.cut_landing(self.fired("user1_start-parameter_flag", "user1_start-restart"), self.CUT, "L1")
        self.assertEqual(before, "in phase user1_start-parameter_copy, not user1_start-parameter_flag")
        self.assertEqual(after, "in phase user1_start-restart, not user1_start-parameter_flag")
        self.assertEqual(fault_suite.cut_landing(self.fired(), self.CUT, "L1"),
                         "in phase none, not user1_start-parameter_flag")

    def test_a_cut_outside_its_parts_addresses_is_mistimed_whatever_the_phase(self):
        self.assertEqual(fault_suite.cut_landing(self.fired("user1_start-parameter_flag", address=0x3FB000),
                                                 self.CUT, "L1"),
                         "at erase 0x3fb000, not in its part's 0x3fc000-0x3fd000")

    def test_a_write_with_no_event_of_its_own_landed_with_its_step_begun_and_not_done(self):
        cut = dict(self.CUT, event=None)
        self.assertIsNone(fault_suite.cut_landing(self.fired("anything"), cut, "L1"))
        self.assertEqual(fault_suite.cut_landing(self.fired(done=True), cut, "L1"), "after L1 was done")
        self.assertEqual(fault_suite.cut_landing(self.fired(step="B2"), cut, "L1"), "before L1 began")

    def verdict(self, fired=True, mistimed=None, done=True, window=None, bricked=False, revive=False, notes=None,
                runs=1):
        notes = {} if notes is None else notes
        return fault_suite.write_cut_verdict(fired, mistimed, done, window, lambda: bricked, revive, notes, runs), notes

    def test_each_verdict_of_a_cut(self):
        self.assertEqual(self.verdict(fired=False, done=True)[0], "NOT-FIRED")
        self.assertEqual(self.verdict(fired=False, done=False)[0], "FAIL")   # no cut to blame it on
        self.assertEqual(self.verdict(mistimed="in phase x, not y"), ("MISTIMED", {"mistimed": "in phase x, not y"}))
        # Elsewhere than its point: a brick there is in no window, and hidden by nothing.
        elsewhere = {"mistimed": "in phase x, not y", "done": False, "window": "sector0"}
        self.assertEqual(self.verdict(**elsewhere)[0], "FAIL")
        self.assertEqual(self.verdict(**elsewhere, bricked=True)[0], "BRICK")
        self.assertEqual(self.verdict(), ("PASS", {}))
        self.assertEqual(self.verdict(done=False)[0], "FAIL")
        # A device that cannot start: expected only in a brick window, never accepted elsewhere.
        self.assertEqual(self.verdict(done=False, window="sector0", bricked=True)[0], "EXPECTED-BRICK")
        self.assertEqual(self.verdict(done=False, bricked=True)[0], "BRICK")
        self.assertEqual(self.verdict(done=False, window="sector0")[0], "FAIL")
        self.assertEqual(self.verdict(window="sector0"), ("PASS", {"window": "sector0: in the window, recovered"}))
        self.assertIn("BRICK", fault_verdicts.VERDICT_ORDER[4])
        self.assertIn("EXPECTED-BRICK", fault_verdicts.DONE)

    def test_a_revive_passes_only_asked_for_and_converted_by_that_run(self):
        self.assertEqual(self.verdict(revive=True, notes={"revive_asked": True})[0], "PASS")
        self.assertEqual(self.verdict(revive=True)[0], "FAIL-NOT-REVIVED")
        self.assertEqual(self.verdict(revive=True, notes={"revive_asked": True}, runs=2)[0], "FAIL-NOT-REVIVED")
        self.assertEqual(self.verdict(revive=True, done=False)[0], "FAIL-NOT-REVIVED")
        self.assertEqual(self.verdict(revive=True, done=False, notes={"revive_asked": True})[0], "FAIL")

    def kept_off(self, events, stop_after=None):
        """off_until_asked after a cut at 100, the run's events `events`, its
        run ending after `stop_after` looks (None: not ending); time passes
        only as it waits. Its notes, what it switched, how long it waited, and
        what it said."""
        clock, powered, looks = [100.0], [], [0]

        class Stop:
            def is_set(self):
                return stop_after is not None and looks[0] >= stop_after

            def wait(self, seconds):
                looks[0] += 1
                clock[0] += seconds
        notes = {}
        instance = SimpleNamespace(all_events=lambda: events, power=powered.append)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite.time, "time",
                                                                     side_effect=lambda: clock[0]):
            fault_suite.off_until_asked(instance, 100.0, Stop(), notes, Path(tmp, "tool.log"))
            said = Path(tmp, "tool.log").read_text(encoding="utf-8")
        return notes, powered, clock[0] - 100.0, said

    def test_kept_off_the_device_is_switched_on_once_the_run_asks(self):
        asked = [{"at": 50.0, "event": "switch", "now": True}, {"at": 400.0, "event": "switch", "now": True}]
        notes, powered, waited, said = self.kept_off(asked)
        self.assertEqual((notes, powered), ({"revive_asked": True}, ["on"]))
        self.assertLess(waited, fault_verdicts.UNSEEN_OFF)
        self.assertIn("the run asked", said)

    def test_never_asked_it_is_switched_on_unasked_at_the_limit_or_the_runs_end(self):
        before = [{"at": 50.0, "event": "switch", "now": True}, {"at": 300.0, "event": "switch"}]
        for stop_after, longest in ((3, 10), (None, fault_verdicts.UNSEEN_OFF)):
            with self.subTest(stop_after=stop_after):
                notes, powered, waited, said = self.kept_off(before, stop_after)
                self.assertEqual((notes, powered), ({}, ["on"]))
                self.assertLessEqual(waited, longest)
                self.assertIn("switched on unasked", said)
        self.assertGreaterEqual(self.kept_off(before)[2], fault_verdicts.UNSEEN_OFF)

    def device(self, tmp, suite, events, line=None):
        """A made-up device of `suite`: its events `events`; arming its cut
        prints `line` in its serial output, as bekensim does once the write comes."""
        calls = []

        class Device(fault_suite.Instance):
            def __init__(self):
                self.state = Path(tmp, "state")
                self.starts = mock.Mock(device_ended=False)
                self.starts.ended_by_device.side_effect = lambda: setattr(self.starts, "device_ended", True)
                self.state.mkdir()
                (self.state / "serial.log").write_text("booted\n", encoding="utf-8")
                (self.state / "flash.journal").write_text("#41 erase 0x3fc000 4096 power cut after it\n",
                                                          encoding="utf-8")

            def in_emulator(self, spec, run=None):
                calls.append(("armed", spec["cut"], spec["marks"]))
                if line:
                    with open(self.state / "serial.log", "a", encoding="utf-8") as serial:
                        serial.write(line)
                return {"state": "reached", "armed": "ok"}

            def cut_at(self, spec):
                calls.append(("cut_at", spec))
                return "ok"

            def last_events(self):
                return list(events)

            def all_events(self):
                return list(events)

            def power(self, how):
                calls.append(("power", how))

            def tool(self, target, log, **_):
                calls.append(("run",))
                return SimpleNamespace(poll=lambda: 0)
        Device.suite = suite
        return Device(), calls

    def cut(self, events, line=LINE, converted=(True,), window=None, bricked=False, cut=CUT, sc=SC, starts=None):
        """write_cut_scenario with a made-up suite naming `cut` (its part in
        `window`, its device `bricked` or not), the device's events `events`
        and serial line `line`; each run converting the device or not in turn
        (`converted`, the last for every run after). With `starts`, the
        device's EmulatorStarts is that, and recover the real one. Its
        outcome, notes, what the device was asked, and whether its journal
        was kept."""
        import types
        suite = types.ModuleType("made_up_cuts")
        suite.__dict__.update(cut_of=lambda instance, sc: cut, window_of=lambda sc: window,
                              bricked=mock.Mock(return_value=bricked), RUN_LIMIT=60,
                              scenario_point=lambda sc: ([{"event": "phase", "phase": "user1_start-parameter_copy"}],
                                                         [{"event": "done", "step": sc["step"]}]))
        results = list(converted)
        ran = []

        def is_converted(log):   # asked once a run has ended: the last answer for every run after
            return results[min(len(ran), len(results)) - 1]
        with tempfile.TemporaryDirectory() as tmp:
            instance, calls = self.device(tmp, suite, events, line)
            if starts is not None:
                instance.starts = starts
            self.ended = getattr(instance.starts, "ended_by_device", None)
            log = Path(tmp, "scenario/tool.log")
            log.parent.mkdir()
            recovering = (contextlib.nullcontext() if starts is not None else mock.patch.object(fault_suite, "recover"))
            with mock.patch.object(fault_suite, "run_to_step",
                                   return_value=(SimpleNamespace(poll=lambda: None), time.time())), \
                    mock.patch.object(fault_suite, "finish", side_effect=lambda run, instance, *_: ran.append(run)), \
                    recovering, \
                    mock.patch.object(fault_suite, "converted", side_effect=is_converted), \
                    mock.patch.object(fault_suite, "end_if_bricked") as self.ended_early, \
                    mock.patch("builtins.print"):
                outcome = fault_suite.write_cut_scenario(instance, sc, "tasmota", log, notes := {})
            kept = (log.parent / "flash.journal").is_file()
        return outcome, notes, calls, kept, suite.bricked

    def test_a_cut_that_landed_and_a_device_converted_passes_its_journal_kept(self):
        outcome, notes, calls, kept, _ = self.cut(self.phases("user1_start-parameter_copy",
                                                              "user1_start-parameter_flag"))
        self.assertEqual(outcome, {"verdict": "PASS", "runs": 1})
        self.assertEqual(calls[0], ("armed", "erase:0x3fc000:1",
                                    [{"event": "phase", "phase": "user1_start-parameter_copy"}]))
        self.assertEqual((notes["cut_at"], notes["cut"], notes["armed"]),
                         ("erase:0x3fc000:1", "erase 0x3fc000 (change #41)", "ok"))
        self.assertTrue(kept)

    def test_a_cut_that_never_came_is_not_fired_and_kept_off_the_steps_after(self):
        outcome, notes, calls, _, _ = self.cut(self.phases("user1_start-parameter_flag", done=True), line=None)
        self.assertEqual(outcome["verdict"], "NOT-FIRED")
        self.assertIn(("cut_at", "program:0x0ff000"), calls)
        self.assertEqual(notes["kept_off"], "program:0x0ff000: ok")

    def test_a_cut_that_came_in_the_next_parts_write_is_mistimed(self):
        outcome, notes, _, _, _ = self.cut(self.phases("user1_start-parameter_flag", "user1_start-restart"))
        self.assertEqual(outcome["verdict"], "MISTIMED")
        self.assertEqual(notes["mistimed"], "in phase user1_start-restart, not user1_start-parameter_flag")

    def test_a_window_part_bricked_is_expected_and_run_no_more(self):
        events = self.phases("user1_start-parameter_flag")
        outcome, notes, calls, _, bricked = self.cut(events, converted=(False,), window="sector0", bricked=True)
        self.assertEqual(outcome, {"verdict": "EXPECTED-BRICK", "runs": 1})
        self.assertNotIn(("run",), calls)
        self.assertTrue(notes["bricked"])
        self.assertEqual(bricked.call_count, 1)
        # Its container gone with it, as an ESP8266's when its loader refuses the flash, is its own end.
        self.assertEqual(self.ended.call_count, 1)

    def test_a_run_whose_cut_came_is_ended_once_the_device_is_bricked_in_a_window_or_not(self):
        # Seen: W1's sector 0 cut erased, the run left to wait out RUN_LIMIT for a device that never came.
        for window in ("sector0", None):
            self.cut(self.phases("user1_start-parameter_flag"), converted=(False,), window=window, bricked=True)
            self.assertEqual(self.ended_early.call_count, 1)
        polls = iter([None, None, None, 0])
        run, notes = SimpleNamespace(poll=lambda: next(polls)), {}
        watch = SimpleNamespace(fired=None, settled=threading.Event())
        bricked = mock.Mock(return_value=True)
        device = SimpleNamespace(computer="computer-1")
        with mock.patch.object(fault_suite, "BRICK_LOOK", 0), \
                mock.patch.object(fault_suite.emulator_harness, "answered") as answered:
            fault_suite.end_if_bricked(device, run, watch, bricked, notes, time.time())   # no cut yet: run left to end
            answered.assert_not_called()
            bricked.assert_not_called()
            watch.fired = {"kind": "erase"}
            polls = iter([None, None, 0])
            # A revive's device, kept off until its watch has settled, is not taken for bricked meanwhile.
            fault_suite.end_if_bricked(device, run, watch, bricked, notes, time.time())
            bricked.assert_not_called()
            watch.settled.set()
            fault_suite.end_if_bricked(device, SimpleNamespace(poll=lambda: None), watch, bricked, notes, time.time())
        answered.assert_called_once_with("kill", "computer-1")
        self.assertTrue(notes["run_ended_bricked"])

    def test_a_run_that_never_ends_is_looked_at_for_a_brick_no_longer_than_run_limit(self):
        suite = SimpleNamespace(RUN_LIMIT=60)
        device = type("Device", (), {"suite": suite, "computer": "computer-1"})()
        watch = SimpleNamespace(fired={"kind": "erase"}, settled=threading.Event())
        watch.settled.set()
        clock = [1000.0]

        def sleep(seconds):
            clock[0] += seconds
        looks = []
        with mock.patch.object(fault_suite.time, "time", side_effect=lambda: clock[0]), \
                mock.patch.object(fault_suite.time, "sleep", side_effect=sleep), \
                mock.patch.object(fault_suite.emulator_harness, "answered") as answered:
            fault_suite.end_if_bricked(device, SimpleNamespace(poll=lambda: None), watch,
                                       lambda within=None: looks.append(within) or False, {}, 1000.0)
        self.assertGreaterEqual(clock[0], 1060.0)
        self.assertLess(clock[0], 1060.0 + fault_suite.BRICK_LOOK + 1)
        answered.assert_not_called()   # finish() ends it
        # Each look for a brick (an ESP8266's may wait BRICK_WAIT) is given no more than the time left.
        self.assertTrue(looks)
        self.assertTrue(all(within is not None and 0 < within <= 60 for within in looks), looks)
        self.assertLessEqual(looks[-1], fault_suite.BRICK_LOOK)

    def test_another_part_bricked_is_a_brick_and_run_no_more(self):
        outcome, notes, calls, _, _ = self.cut(self.phases("user1_start-parameter_flag"), converted=(False,),
                                               bricked=True)
        self.assertEqual(outcome, {"verdict": "BRICK", "runs": 1})
        self.assertNotIn(("run",), calls)
        self.assertTrue(notes["bricked"])

    def gone_after_the_cut(self):
        """A real EmulatorStarts whose container is there as the scenario
        begins and gone after: the device's supervisor stopped with it."""
        looks = []
        starts = emulator_harness.EmulatorStarts(
            lambda: looks.append(1) or ("container-1" if len(looks) == 1 else emulator_harness.GONE), lambda: "")
        starts.seen()   # as run_scenario looks once the device is started
        return starts

    def test_a_device_bricked_by_a_cut_whose_container_went_is_judged_never_lost_from_outside(self):
        # A cut outside a window, or one that landed elsewhere, that left a flash bekensim's loader
        # refuses: its container goes with it. Judged EMULATOR-RESTARTED, then EMULATOR-LOST-AGAIN - done -
        # as the real recover's look before a run took it for an emulator lost from outside.
        verdict = "BRICK"
        for phases in (("user1_start-parameter_flag",), ("user1_start-parameter_flag", "user1_start-restart")):
            with self.subTest(phases), tempfile.TemporaryDirectory() as tmp:
                starts = self.gone_after_the_cut()
                outcome, _, calls, _, _ = self.cut(self.phases(*phases), converted=(False,), bricked=True,
                                                   starts=starts)
                self.assertEqual(outcome["verdict"], verdict)
                self.assertNotIn(("run",), calls)
                judged, _ = fault_verdicts.judged_after_restarts(starts, self.SC["id"], outcome["verdict"], {},
                                                                 Path(tmp, "results.jsonl"))
                self.assertEqual(judged, verdict)

    def test_a_window_part_converted_passes_noted_as_recovered(self):
        outcome, notes, _, _, bricked = self.cut(self.phases("user1_start-parameter_flag"), converted=(False, True),
                                                 window="sector0")
        self.assertEqual(outcome, {"verdict": "PASS", "runs": 2})
        self.assertEqual(notes["window"], "sector0: in the window, recovered")

    def test_a_revive_is_kept_off_from_the_cut_and_on_again_once_its_run_has_ended(self):
        sc = dict(self.SC, arg=fault_verdicts.UNSEEN_OFF)
        outcome, notes, calls, _, _ = self.cut(self.phases("user1_start-parameter_flag"), sc=sc)
        self.assertEqual([call for call in calls if call[0] == "power"], [("power", "off"), ("power", "on")])
        self.assertEqual(outcome["verdict"], "FAIL-NOT-REVIVED")   # never asked for, though converted

    def test_a_mark_that_never_came_is_not_reached(self):
        import types
        with tempfile.TemporaryDirectory() as tmp:
            suite = types.ModuleType("made_up_cuts")
            suite.__dict__.update(cut_of=lambda instance, sc: self.CUT, window_of=lambda sc: None, RUN_LIMIT=60,
                                  scenario_point=lambda sc: ([{"event": "phase", "phase": "x"}], []))
            instance, _ = self.device(tmp, suite, [])
            instance.in_emulator = lambda spec, run=None: {"state": "missed"}
            log = Path(tmp, "tool.log")
            with mock.patch.object(fault_suite, "run_to_step", return_value=(SimpleNamespace(poll=lambda: 0), 0.0)), \
                    mock.patch.object(fault_suite, "converted", side_effect=[False, True]), \
                    mock.patch.object(fault_suite, "recover") as again, \
                    mock.patch.object(fault_suite, "finish"), mock.patch("builtins.print"):
                outcome = fault_suite.write_cut_scenario(instance, self.SC, "tasmota", log, notes := {})
        self.assertEqual(outcome, {"verdict": "NOT-REACHED", "runs": 2})
        again.assert_called_once()   # run again as any not converted, to be judged on what it comes to
        self.assertEqual(notes["not_reached"], "event phase (phase x), to arm erase:0x3fc000:1")

    def test_the_beken_suite_names_no_write_cut_no_window_and_no_brick(self):
        self.assertIsNone(fault_suite.cut_of(None, self.SC))
        self.assertIsNone(fault_suite.window_of(self.SC))
        self.assertFalse(fault_suite.bricked(None))
        self.assertFalse([sc for sc in fault_suite.scenarios() if sc.get("part")])

    def test_a_scenario_with_a_part_is_run_as_a_write_cut(self):
        import inspect
        source = inspect.getsource(fault_suite.run_scenario)
        self.assertLess(source.index('sc.get("part")'), source.index('sc["step"] == "apply"'))

    def test_a_cut_that_never_comes_in_a_run_that_never_ends_is_looked_for_no_longer_than_run_limit(self):
        # A run stalled in its step (a prompt nobody answers): the wait ends at its RUN_LIMIT, and
        # finish() kills the run then, not RUN_LIMIT after.
        suite = SimpleNamespace(RUN_LIMIT=60)
        instance = type("Device", (), {"suite": suite, "computer": "computer-1"})()
        run = SimpleNamespace(poll=lambda: None)
        clock = [1000.0]

        def sleep(seconds):
            clock[0] += seconds
        with mock.patch.object(fault_suite, "happened", return_value=False), \
                mock.patch.object(fault_suite.time, "time", side_effect=lambda: clock[0]), \
                mock.patch.object(fault_suite.time, "sleep", side_effect=sleep):
            fault_suite.keep_cut_off(instance, self.SC, self.CUT, run, SimpleNamespace(fired=None), {}, 1000.0)
            self.assertGreaterEqual(clock[0], 1060.0)
            self.assertLess(clock[0], 1061.0)
            waited = mock.Mock(side_effect=subprocess.TimeoutExpired("run", 0))
            with mock.patch.object(fault_suite.emulator_harness, "answered") as answered:
                fault_suite.finish(SimpleNamespace(wait=waited), instance, 1000.0)
        self.assertEqual(waited.call_args.kwargs["timeout"], 0.0)
        answered.assert_called_once_with("kill", "computer-1")

    def test_an_arming_the_device_refused_is_noted(self):
        instance = SimpleNamespace(in_emulator=lambda spec, run: {"state": "reached", "armed": "error: no port"})
        notes = {}
        self.assertEqual(fault_suite.arm_cut(instance, self.CUT, [], [], None, 0.0, notes), "failed")
        self.assertEqual(notes["not_applied"], ["the cut armed at erase:0x3fc000:1: error: no port"])


class InEmulatorTests(unittest.TestCase):
    """A point followed inside the device's container (Instance.in_emulator)."""

    def test_the_watch_runs_in_the_devices_container_and_is_stopped_when_the_run_ends(self):
        started = []

        class Watching:
            def __init__(self, command, **options):
                started.append((command, options["stdin"].name))
                self.looks = 0

            def poll(self):
                self.looks += 1
                stop = Path(json.loads(started[0][0][-1])["stop"].replace("/state", str(instance.state), 1))
                return 0 if stop.exists() else None

            def communicate(self, timeout=None):
                return '{"state": "stopped", "armed": null}\n', ""
        with tempfile.TemporaryDirectory() as tmp:
            instance = fault_suite.Instance(3)
            instance.state = Path(tmp)
            with mock.patch.object(fault_suite.subprocess, "Popen", side_effect=Watching):
                found = instance.in_emulator({"marks": [{"event": "began", "step": "L1"}], "action": "cut-at",
                                              "cut": "erase:0x0"}, run=SimpleNamespace(poll=lambda: 0))
            left = list(Path(tmp).iterdir())
        command, source = started[0]
        self.assertEqual(command[:7], ["docker", "exec", "-i", "autoflash-beken-emu-3", "python3", "-I", "-"])
        self.assertEqual(source, fault_suite.fault_points.__file__)
        spec = json.loads(command[-1])
        self.assertEqual((spec["captures"], spec["serial"], spec["cut"]),
                         ("/state/work/captures", "/state/serial.log", "erase:0x0"))
        self.assertEqual(found["state"], "stopped")
        self.assertEqual(left, [], "its stop file taken away")

    def test_a_cut_armed_now_is_a_watch_with_no_marks(self):
        instance = fault_suite.Instance(3)
        with mock.patch.object(instance, "in_emulator", return_value={"state": "reached", "armed": "ok"}) as watched:
            self.assertEqual(instance.cut_at("program:0x0ff000"), "ok")
        watched.assert_called_once_with({"marks": [], "action": "cut-at", "cut": "program:0x0ff000",
                                         "limit": fault_suite.CUT_AT_LIMIT})
        with mock.patch.object(instance, "in_emulator", return_value={"state": "failed", "error": "no python3"}):
            self.assertEqual(instance.cut_at("program:0x0ff000"), "error: no python3")

    def test_an_exec_that_never_ends_with_no_run_to_end_it_is_dockers_silence_past_its_limit(self):
        # A Docker that does not answer the exec: the cut armed as a step ends (keep_cut_off) waited for no longer.
        killed, clock = [], iter(range(0, 10_000, 7))

        class Hung:
            def __init__(self, command, **options):
                self.looks = 0

            def poll(self):
                self.looks += 1
                return None if self.looks < 1000 else 0   # never spun for ever, whatever the code under test

            def kill(self):
                killed.append(True)

            def communicate(self, timeout=None):
                raise fault_suite.subprocess.TimeoutExpired("docker", timeout)
        with tempfile.TemporaryDirectory() as tmp:
            instance = fault_suite.Instance(3)
            instance.state = Path(tmp)
            with mock.patch.object(fault_suite.subprocess, "Popen", side_effect=Hung), \
                    mock.patch.object(fault_suite.time, "monotonic", side_effect=lambda: next(clock)), \
                    mock.patch.object(fault_suite.time, "sleep"), \
                    self.assertRaisesRegex(fault_suite.emulator_harness.DockerSilent, "autoflash-beken-emu-3"):
                instance.cut_at("program:0x0ff000")
            left = list(Path(tmp).iterdir())
        self.assertEqual(killed, [True])
        self.assertEqual(len(left), 1, "its stop file left, for a watch that did start")
        self.assertLess(next(clock), 7 * (fault_suite.CUT_AT_LIMIT + fault_suite.IN_EMULATOR_MARGIN), "not let run on")

    def test_a_watch_whose_answer_was_lost_is_left_its_stop_file(self):
        # Taken away, a watch still going switched the router off once nothing was to switch it on.
        with tempfile.TemporaryDirectory() as tmp:
            instance = fault_suite.Instance(3)
            instance.state = Path(tmp)
            with mock.patch.object(fault_suite.subprocess, "Popen", return_value=mock.Mock(
                    poll=lambda: 0, communicate=lambda timeout=None: ("", "Killed"))):
                self.assertEqual(instance.in_emulator({"marks": [], "action": "router-off"})["state"], "failed")
            self.assertEqual([path.name.startswith("point-stop-") for path in Path(tmp).iterdir()], [True])


class EndCheckScenarioTests(unittest.TestCase):
    def test_each_route_ending_on_a_firmware_checked_on_the_device_has_its_end_check_faulted(self):
        found = [sc for sc in fault_suite.scenarios() if sc["step"] == fault_suite.END_CHECK_STEP]
        self.assertEqual({sc["route"].split(">")[1] for sc in found}, {"esphome", "openbeken"})
        for sc in found:
            with self.subTest(sc["id"]):
                self.assertEqual(fault_suite.scenario_point(sc), fault_suite.fault_points.end_check())

    def test_its_run_is_followed_from_the_routes_last_step(self):
        # No step is named "end": the check follows the route's last.
        sc = next(sc for sc in fault_suite.scenarios() if sc["step"] == fault_suite.END_CHECK_STEP)
        waited = []
        with mock.patch.object(fault_suite, "wait_for_step", side_effect=lambda instance, step, run: waited.append(step)), \
                mock.patch.object(fault_suite, "converted", return_value=True):
            instance = SimpleNamespace(tool=lambda target, log, new=False: SimpleNamespace(wait=lambda timeout: 0))
            outcome = fault_suite.step_scenario(instance, sc, "esphome", Path("run.log"), {})
        self.assertEqual(waited, [fault_suite.ROUTES[sc["route"]][-1]])
        self.assertEqual(outcome["verdict"], "NOT-REACHED")

    def test_none_where_the_device_has_no_relay_to_check(self):
        with mock.patch.object(fault_suite, "STATS_DEVICE", dataclasses.replace(fault_suite.STATS_DEVICE, has_relay=False)):
            self.assertFalse([sc for sc in fault_suite.scenarios() if sc["step"] == fault_suite.END_CHECK_STEP])

    def test_each_fault_comes_in_it_from_inside_the_emulator_and_is_then_kept_on(self):
        """From here the switch came after a check of 0.2 s was over."""
        check = {"event": "phase", "phase": output.END_CHECK}
        for fault, action, state, events, said in (
                ("deviceoff", "switch-off", "reached", [check, {"event": "answered", "seconds": 9}], "PASS"),
                ("outage", "router-off", "reached", [check, {"event": "answered", "seconds": 9}], "PASS"),
                ("outage", "router-off", "reached", [check], "NOT-FIRED"),
                ("deviceoff", "switch-off", "missed", [], "NOT-REACHED"),
                ("outage", "router-off", "failed", [], "NOT-FIRED"),
                ("deviceoff", "switch-off", "failed", [], "NOT-FIRED")):
            sc = {"id": "x", "route": "esphome>openbeken", "step": fault_suite.END_CHECK_STEP, "fault": fault,
                  "arg": 30, "at": 40}
            faults = [(fault, 30)] if state == "reached" else []
            asked, brought, switched, notes = [], [], [], {}
            instance = SimpleNamespace(router=lambda how, on=switched: on.append(("outage", how)), power=lambda how, on=switched: on.append(("deviceoff", how)), run_texts=list, last_events=list, all_events=lambda events=events: events, in_emulator=lambda spec, run, asked=asked, state=state: (
                asked.append(spec) or {"state": state}))
            with mock.patch.object(fault_suite, "run_to_step", return_value=(mock.Mock(), 5.0)), \
                    mock.patch.object(fault_suite, "at_point", side_effect=AssertionError("followed from here")), \
                    mock.patch.object(fault_suite, "inject",
                                      side_effect=lambda _i, fault, arg, *a, **k: brought.append((fault, arg))), \
                    mock.patch.object(fault_suite, "finish"), \
                    mock.patch.object(fault_suite, "converted", return_value=True):
                outcome = fault_suite.step_scenario(instance, sc, "openbeken", Path("run.log"), notes)
            with self.subTest(fault=fault, state=state, said=said):
                # Its answer lost: on again, as nothing after does it, and said to be the harness's.
                self.assertEqual(switched, [(fault, "on")] if state == "failed" else [])
                self.assertEqual("not_applied" in notes, state == "failed")
                self.assertEqual([(spec["action"], spec["since"], spec["marks"]) for spec in asked],
                                 [(action, 5.0, fault_suite.fault_points.end_check()[0])])
                self.assertEqual(brought, faults)
                self.assertEqual(outcome["verdict"], said)


class SettingsScenarioTests(unittest.TestCase):
    """The read of Sonoff's settings cut off (settings_scenario): the device
    read out first and given a setting since, which it must end with."""

    READ = next(sc for sc in fault_suite.scenarios() if sc["at"] == fault_suite.fault_points.SETTINGS_READ)
    CHANGED = {**READ, "at": fault_suite.fault_points.SETTINGS_KEPT, "fault": "crash", "arg": 1,
               "then": fault_suite.fault_points.CHANGED}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name) / "tool.log"
        self.steps = []

    def device(self, code=0, starts=True, online=True, taken=None):
        steps = self.steps
        self.taken = taken
        return SimpleNamespace(
            tool=lambda target, log, new=False: steps.append((target, log.name, new)) or mock.Mock(returncode=code),
            records=lambda: self.log.parent, all_runs=lambda: [Path("/d/mac/runs/1/run.log")], before=set(), since=0,
            starts=mock.Mock(starting=lambda: steps.append("its own restart")), stop=lambda: steps.append("off"),
            start=lambda firmware: steps.append(f"on {firmware}") or starts, stub_said=lambda: b"said before",
            ready=lambda firmware: steps.append(f"ready {firmware}") or online, lease=lambda: "192.0.2.53")

    def tried(self, sc=READ, outcome="PASS", converted=True, setting=None, backups=("a", "a", "a"), **device):
        from tools.repo import emulator_check
        instance, notes, backups = self.device(**device), {}, list(backups)

        def files(_records):
            found = backups.pop(0)
            return {"d/flash.bin": found} if found else {}
        with mock.patch.object(fault_suite, "finish"), \
                mock.patch.object(fault_suite.fault_verdicts, "backup_files", side_effect=files), \
                mock.patch.object(fault_suite, "params_in_app", side_effect=lambda _i, _s, _out, params: self.steps.append(
                    params["pulses"][0]["width"]) or self.taken), \
                mock.patch.object(fault_suite, "SAVED_AFTER", 0), \
                mock.patch.object(fault_suite, "step_scenario", side_effect=lambda *_: self.steps.append("tried") or {
                    "verdict": outcome, "runs": 1, "route": sc["route"]}), \
                mock.patch.object(fault_suite, "converted", return_value=converted), \
                mock.patch.object(emulator_check, "setting_problem", return_value=setting) as asked:
            found = fault_suite.settings_scenario(instance, sc, "esphome", self.log, notes)
        self.asked = asked.call_args
        return found["verdict"], notes

    def test_it_is_read_out_given_a_setting_since_then_tried(self):
        from tools.repo import emulator_check
        setup = [("readout", "readout.log", True), "its own restart", "off", "on sonoff"]
        for sc, width in ((self.READ, emulator_check.GOES_OFF), (self.CHANGED, emulator_check.MOVED_INCHING)):
            self.steps.clear()
            self.assertEqual(self.tried(sc), ("PASS", {}))
            self.assertEqual(self.steps, [*setup, width, "tried"])
            self.assertEqual(self.asked.args[:3], (fault_suite.STATS_DEVICE, "192.0.2.53", "esphome"))

    def test_the_backups_setting_is_a_failure_by_its_own_name_whatever_became_of_the_fault(self):
        old = "relay 1 is to go off after 3599.5 s, and has no time set"
        for outcome in ("PASS", *fault_suite.fault_verdicts.UNTRIED):
            self.assertEqual(self.tried(outcome=outcome, setting=old), (fault_suite.fault_verdicts.OLD_SETTINGS,
                                                                        {"settings": old}))
            self.assertEqual(self.tried(outcome=outcome, backups=("a", "a", "b"))[0], "FAIL-BAD-BACKUP")
        # Another failure stands, and a fault never tried is said of a device with the right one.
        self.assertEqual(self.tried(outcome="FAIL-STOPPED", setting=old)[0], "FAIL-STOPPED")
        self.assertEqual(self.tried(outcome="NOT-FIRED")[0], "NOT-FIRED")
        self.assertEqual(self.tried(outcome="FAIL", converted=False, setting=old), ("FAIL", {}))

    def test_a_device_that_could_not_be_set_up_tried_nothing(self):
        for why, wrong in (("exit status 1", {"code": 1}), ("kept no backup", {"backups": [""]}),
                           ("did not start again", {"starts": False}), ("not taken", {"taken": "it was not taken (504)"})):
            with self.subTest(why):
                verdict, notes = self.tried(**wrong)
                self.assertEqual(verdict, "NOT-FIRED")
                self.assertIn(why, notes["set_up"])
                self.assertNotIn("tried", self.steps)

    def test_the_setting_is_changed_on_sonoffs_firmware_started_again_by_a_power_cut(self):
        from tools.repo import emulator_check
        for wrong, said in (({}, None), ({"off": False}, "the power cut"), ({"online": False}, "Sonoff's firmware back"),
                            ({"taken": "it was not taken (504)"}, "it was not taken (504)")):
            with self.subTest(said):
                self.steps.clear()
                off, notes = wrong.pop("off", True), {}
                instance = self.device(**wrong)
                with mock.patch.object(fault_suite, "look_before_run"), \
                        mock.patch.object(fault_suite, "cut_power", return_value=off), \
                        mock.patch.object(fault_suite, "SAVED_AFTER", 0), \
                        mock.patch.object(fault_suite, "params_in_app", side_effect=lambda _i, _s, _out, params:
                                          self.steps.append(params["pulses"][0]["width"]) or self.taken):
                    fault_suite.changed_between(instance, self.log, notes)
                self.assertEqual(instance.since, len(b"said before"), "online before the cut is not online since")
                if said:
                    self.assertIn(said, notes["not_applied"][0])
                    self.assertTrue(fault_suite.fault_verdicts.not_fired("crash", 1, notes, {}))
                else:
                    self.assertEqual((self.steps, notes), (["ready sonoff", emulator_check.GOES_OFF], {}))

    def stepped(self, sc, state="reached", ended=False):
        """step_scenario at the read: what was asked in the emulator, what of the
        suite, and whether the setting was then changed."""
        inside, outside, brought, changed = [], [], [], []
        instance = SimpleNamespace(run_texts=list, last_events=list, all_events=list,
                                   in_emulator=lambda spec, run: inside.append(spec["action"]) or {"state": state})
        with mock.patch.object(fault_suite, "run_to_step", return_value=(mock.Mock(), 5.0)), \
                mock.patch.object(fault_suite, "at_point", side_effect=lambda *_: outside.append(1) or state), \
                mock.patch.object(fault_suite, "bring", side_effect=lambda *a, **_: brought.append((a[1], a[5]))), \
                mock.patch.object(fault_suite, "changed_between", side_effect=lambda *_: changed.append(1)), \
                mock.patch.object(fault_suite, "finish"), mock.patch.object(fault_suite.time, "sleep"), \
                mock.patch.object(fault_suite, "converted", return_value=True):
            fault_suite.step_scenario(instance, sc, "esphome", self.log, {})
        return inside, len(outside), brought, len(changed)

    def test_the_power_and_the_router_go_from_inside_the_emulator_as_the_read_is_short(self):
        done, ended = {"event": "done", "step": "B4"}, {"event": "ended"}
        for fault, arg, action in (("deviceoff", 1, "switch-off"), ("outage", 30, "router-off")):
            self.assertEqual(self.stepped({**self.READ, "fault": fault, "arg": arg}), ([action], 0, [(fault, done)], 0))
        self.assertEqual(self.stepped({**self.READ, "fault": "crash"}), ([], 1, [("crash", done)], 0))
        self.assertEqual(self.stepped(self.CHANGED), ([], 1, [("crash", ended)], 1))
        self.assertEqual(self.stepped(self.CHANGED, state="missed"), ([], 1, [], 0))
        # At any other point as before.
        self.assertEqual(self.stepped({**self.READ, "at": 40, "fault": "outage"}), ([], 1, [("outage", done)], 0))

    def test_a_scenario_at_the_read_runs_as_one_and_its_point_is_the_shared_one(self):
        for sc in (self.READ, self.CHANGED):
            self.assertEqual(fault_suite.scenario_point(sc), fault_suite.fault_points.settings_point("B4", sc["at"]))
        self.assertFalse([sc for sc in fault_suite.scenarios() if sc.get("then") == fault_suite.fault_points.CHANGED],
                         "a Beken device's Sonoff firmware does not come back at a power cut")
        with mock.patch.object(fault_suite, "STATS_DEVICE", dataclasses.replace(fault_suite.STATS_DEVICE, inching="")):
            self.assertFalse([sc for sc in fault_suite.scenarios() if sc["at"] == fault_suite.fault_points.SETTINGS_READ])


if __name__ == "__main__":
    unittest.main()

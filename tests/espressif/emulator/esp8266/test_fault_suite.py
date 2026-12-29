"""The ESP8266 fault suite (tools/espressif/emulator/esp8266/fault_suite.py):
its tables, held to the routes it runs and the plans they write by, and what
it judges differently from the Beken suite whose runner it runs through."""

import contextlib
import dataclasses
import hashlib
import io
import json
import re
import socket
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.repo.emulator_fakes import STOPPED_WHY, never_stopped
from tools.autoflash import kinds, plans, run_record
from tools.autoflash.routes import esp8266 as routes
from tools.autoflash.routes.esp8266 import images, own_update
from tools.beken.emulator import fault_suite as runner
from tools.espressif.emulator.esp8266 import check, fault_suite as suite
from tools.repo import fault_gate, fault_points, fault_verdicts

ROOT = Path(__file__).resolve().parents[4]
SECTOR = plans.SECTOR


def writes_of(route=None):
    return [sc for sc in suite.scenarios() if sc.get("part") and (route is None or sc["route"] == route)]


class RouteTests(unittest.TestCase):

    def test_each_routes_steps_are_those_routes_esp8266_runs_less_the_read_only_ones(self):
        for route in ("sonoff>tasmota", "sonoff>esphome", "tasmota>sonoff", "esphome>sonoff"):
            source, target = route.split(">")
            with self.subTest(route):
                self.assertEqual(suite.ROUTES[route], tuple(
                    step for step, _, _ in routes.steps_for(target, source) if step not in routes.READ_ONLY_STEPS))

    def test_a_route_from_a_start_of_the_tests_own_has_the_steps_that_differ_there_in_order(self):
        for route, steps in {**{r: s for r, s in suite.ROUTES.items() if r.startswith("unprobed")},
                             **suite.CUT_ROUTES}.items():
            source, target = route.split(">")
            whole = [step for step, _, _ in routes.steps_for(target, suite.FIRMWARE_OF.get(source, source))]
            with self.subTest(route):
                self.assertEqual(list(steps), [step for step in whole if step in steps])

    def test_every_destructive_step_has_the_timing_and_handling_faults_and_no_other_does(self):
        for route, steps in suite.ROUTES.items():
            for step in steps:
                timed = {sc["id"] for sc in suite.scenarios() if sc["route"] == route and sc["step"] == step
                         and sc["at"] in (10, 90)}
                with self.subTest(route=route, step=step):
                    self.assertEqual(bool(timed), step in routes.DESTRUCTIVE_STEPS)

    def test_no_move_between_converted_firmwares_is_tried(self):
        self.assertFalse([route for route in suite.ROUTES if route in ("tasmota>esphome", "esphome>tasmota")])

    def test_a_cancel_switch_is_tried_up_to_the_routes_first_write_of_its_own(self):
        # Past B2 the device runs the installer, from which either firmware
        # is built; past W1 or I1 Tasmota or ESPHome, between which no move
        # is (MOVE_NOT_BUILT). At the steps the suite faults (ROUTES).
        self.assertEqual(routes.steps_for("esphome", "tasmota"), [routes.MOVE_NOT_BUILT])
        self.assertTrue(routes.steps_for("esphome", "installer"))
        expected = {("sonoff>tasmota", "B2"), ("sonoff>tasmota", "L1"), ("sonoff>tasmota", "W1"),
                    ("sonoff>esphome", "B2"), ("sonoff>esphome", "L1"), ("sonoff>esphome", "I1"),
                    ("unprobed>tasmota", "L1"), ("unprobed>tasmota", "W1"),
                    ("unprobed>esphome", "L1"), ("unprobed>esphome", "I1")}
        for quick in (False, True):
            found = {(sc["route"], sc["step"]) for sc in suite.scenarios(quick) if sc["fault"] == "cancel"
                     and sc["arg"] == "switch"}
            with self.subTest(quick=quick):
                self.assertEqual(found, expected)

    def test_the_end_of_run_check_is_tried_where_a_route_ends_on_tasmota_or_esphome(self):
        self.assertEqual(fault_points.END_CHECK_ROUTES["esp8266"], ("sonoff>tasmota", "sonoff>esphome"))
        with mock.patch.object(suite, "NOT_YET", {}):
            end = [sc for sc in suite.scenarios() if sc["step"] == fault_points.END_CHECK_STEP]
        self.assertEqual({(sc["route"], sc["fault"], sc["arg"]) for sc in end},
                         {(route, *fault) for route in fault_points.END_CHECK_ROUTES["esp8266"]
                          for fault in (("outage", 30), ("outage", 120), ("deviceoff", 30))})
        # The outages not yet (fw-liberator-f41), so left out of the list; the device off is in it.
        self.assertEqual({sc["id"] for sc in end if sc["id"] in suite.NOT_YET},
                         {sc["id"] for sc in end if sc["fault"] == "outage"})
        listed = [sc for sc in suite.scenarios() if sc["step"] == fault_points.END_CHECK_STEP]
        self.assertEqual({sc["id"] for sc in listed},
                         {"sonoff>tasmota:end:deviceoff-30", "sonoff>esphome:end:deviceoff-30"})
        self.assertLessEqual({sc["id"] for sc in listed},
                             {sc["id"] for sc in fault_gate.gate_scenarios(suite.scenarios, wide=True)})

    def test_a_kind_with_no_relay_has_no_end_of_run_check_to_fault(self):
        """The RF Bridge 433 and the L1: their end-check event never comes, so each was NOT-REACHED, always."""
        with mock.patch.object(suite, "STATS_DEVICE", dataclasses.replace(suite.STATS_DEVICE, has_relay=False)):
            listed = {sc["step"] for sc in suite.scenarios()}
        self.assertNotIn(fault_points.END_CHECK_STEP, listed)
        self.assertIn("F4", listed)

    def test_a_bad_image_is_tried_where_the_device_checks_it(self):
        found = {sc["step"] for sc in suite.scenarios() if sc["fault"] == "badimage"}
        # Sonoff's updater's digest, each step whose writes the tool sends
        # spoilt where asked (routes/esp8266/helper.py SPOILT_WRITES), and
        # Tasmota's own update, held to its MD5.
        self.assertEqual(found, {"B2", *suite.helper.SPOILT_WRITES, "L2", "W2"})
        self.assertNotIn("X3", found, "ESPHome on an ESP8266 takes a spoilt installer")
        # W2 sends nothing on the direct route: only lite takes the full build.
        for fault in ("badimage", suite.OWN_UPDATE):
            self.assertEqual([sc["route"] for sc in suite.scenarios() if sc["fault"] == fault and sc["step"] == "W2"],
                             ["unprobed>tasmota"] * (1 if fault == "badimage" else 2))
        # Stopped as it still tries, only where there is an address of the person's to be fetched from.
        self.assertEqual([sc["route"] for sc in suite.scenarios() if sc["arg"] == suite.STOPPED_TRYING],
                         ["tasmota>sonoff"])


class BadImageJudgedTests(unittest.TestCase):
    """A bad image at the installer's writes, judged by the runner through
    this suite's sent_again: the installer refuses the spoilt block and the
    run's own Helper.write sends it again, telling no "again" event."""

    REFUSED = (b"I (14530) autoflash_bridge: pinned 0xad000 as the next start\n"
               b"W (14549) autoflash_bridge: The bytes arrived as " + b"c4" * 32 + b", not " + b"30" * 32
               + b". Nothing was written.\n\nI (16582) autoflash_bridge: writing 0x2000+0x1000\n")

    def verdict(self, step, serial, runs_needed=1, events=None):
        events = [{"event": "began", "step": step}] if events is None else events
        class Device:
            pass
        Device.suite = suite
        sc = {"id": "x", "route": "sonoff>tasmota", "step": step, "fault": "badimage", "arg": "once", "at": 40}
        conversions = iter([False] * (runs_needed - 1) + [True] * 10)
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "serial.log").write_bytes(b"early lines\n" + serial)
            instance = Device()
            instance.state, instance.serial_from = Path(tmp), len(b"early lines\n")
            instance.tool = lambda *a, **k: None
            instance.all_events = lambda: list(events)
            instance.run_texts = lambda: ["    The image is spoilt, as asked (--simulate-bad-image W1)"]
            with mock.patch.object(runner, "finish"), mock.patch.object(runner, "recover"), \
                    mock.patch.object(runner, "converted", side_effect=lambda log: next(conversions)):
                notes = {}
                return runner.bad_image_scenario(instance, sc, "tasmota", Path(tmp, "tool.log"), notes)["verdict"]

    def test_the_installers_refusal_and_the_run_converting_is_sent_again(self):
        # Seen at each of W1, I1 and R1: one refusal, the same address written
        # next, converted in that run - FAIL by the Beken rule alone.
        for step in suite.helper.SPOILT_WRITES:
            with self.subTest(step):
                self.assertEqual(self.verdict(step, self.REFUSED), "PASS")

    def test_no_refusal_since_it_started_or_another_run_needed_is_not(self):
        self.assertEqual(self.verdict("W1", b"I (16582) autoflash_bridge: writing 0x2000+0x1000\n"), "FAIL")
        self.assertEqual(self.verdict("W1", self.REFUSED, runs_needed=2), "FAIL")

    def test_a_block_refused_and_never_written_again_in_its_step_is_not(self):
        """Sent again because the runner did the whole step again, not by the write that was refused."""
        refused = self.REFUSED[:self.REFUSED.index(b"I (16582)")]
        self.assertEqual(self.verdict("W1", refused), "FAIL")
        begun = {"event": "began", "step": "W1"}
        self.assertEqual(self.verdict("W1", self.REFUSED, events=[begun, {"event": "again", "step": "W1"}, begun]),
                         "FAIL")

    def test_at_tasmotas_own_update_by_the_refusal_and_the_second_send(self):
        serving = {"event": "phase", "phase": "serving"}
        for step in own_update.STEPS:
            begun = {"event": "began", "step": step}
            for refused, events, runs, verdict in (
                    (1, [begun, serving, serving], 1, "PASS"),
                    (0, [begun, serving], 1, "FAIL"),   # it took the spoilt one, and the device lived all the same
                    (1, [begun, serving], 1, "FAIL"),
                    (1, [begun, serving, serving], 2, "FAIL")):
                states = [{"inputs": {own_update.UPDATES: {"step": step, "refused": refused, "never_fetched": 0}}}]
                with self.subTest(step=step, refused=refused, events=events, runs=runs), \
                        mock.patch.object(suite, "run_states", return_value=states):
                    self.assertEqual(self.verdict(step, b"", runs_needed=runs, events=events), verdict)

    def test_at_b2_it_is_judged_as_the_beken_suite_judges_it(self):
        self.assertEqual(self.verdict("B2", self.REFUSED), "FAIL")
        self.assertEqual(self.verdict("B2", b"", events=[{"event": "again", "step": "B2"}]), "PASS")


class CorruptTests(unittest.TestCase):

    def test_a_packet_is_changed_once_the_steps_data_moves_and_at_a_still_step_from_its_start(self):
        """From a step's start, W2's changed packet was an answer of Tasmota's uptime, asked before the
        upload: PASS, the upload never touched."""
        found = [sc for sc in suite.scenarios() if sc["fault"] == "corrupt"]
        self.assertLessEqual({("unprobed>tasmota", "W2"), ("tasmota>sonoff", "L2")},
                             {(sc["route"], sc["step"]) for sc in found})
        for sc in found:
            points = []

            class Device:
                all_events = staticmethod(list)
            Device.suite = suite
            with mock.patch.object(runner, "run_to_step", return_value=(mock.Mock(), 0.0)), \
                    mock.patch.object(runner, "at_point",
                                      side_effect=lambda _i, marks, unless, *_: points.append((marks, unless))), \
                    mock.patch.object(runner, "finish"), mock.patch.object(runner, "converted", return_value=True):
                runner.step_scenario(Device(), sc, sc["route"].split(">")[1], Path("tool.log"), {})
            still = sc["step"] in suite.STILL_STEPS | suite.STILL_ON.get(sc["route"], set())
            began = {"event": "began", "step": sc["step"]}
            with self.subTest(sc["id"]):
                self.assertEqual(points, [([began] if still else [began, {"moved": 0}],
                                           [{"event": "done", "step": sc["step"]}])])


class SpoiltFirmwareTests(unittest.TestCase):
    CRASHED = {"fault": "crash", "step": "W2", "route": "unprobed>tasmota"}

    def test_a_changed_packet_tasmota_refused_nothing_for_was_taken(self):
        """Seen: an installer with a byte wrong, sent with no MD5, started and converted the device."""
        def judged(refused, step="L2", route="tasmota>sonoff"):
            states = [{"inputs": {own_update.UPDATES: {"step": "L2", "refused": refused, "never_fetched": 0}}}, {}]
            with mock.patch.object(suite, "run_states", return_value=states):
                return suite.spoilt_firmware(mock.Mock(), "sonoff", {"fault": "corrupt", "step": step, "route": route})
        self.assertIn("refused no send", judged(0))
        self.assertIsNone(judged(1))
        self.assertIsNone(judged(0, "R1"))   # the installer's checked blocks
        self.assertIsNone(judged(0, "W2", "sonoff>tasmota"))   # nothing sent there

    def test_a_converted_tasmota_must_be_the_pinned_one_to_the_byte(self):
        """Seen at W2: one byte of the app wrong, from a packet changed in the upload lite took, and PASS."""
        app = bytes(range(256)) * 64
        pin = {"files": {"app": {"name": "tasmota.bin", "size": len(app),
                                 "sha256": hashlib.sha256(app).hexdigest()}}}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(suite.tasmota_release, "tasmota_pin", return_value=pin):
            instance = mock.Mock(state=Path(tmp))
            flash = Path(tmp, "flash.bin")
            flash.write_bytes(app + b"settings after it")
            self.assertIsNone(suite.spoilt_firmware(instance, "tasmota", self.CRASHED))
            flash.write_bytes(app[:0xb85] + b"\0" + app[0xb86:] + b"settings after it")
            self.assertIn("not the pinned tasmota.bin", suite.spoilt_firmware(instance, "tasmota", self.CRASHED))
            self.assertIsNone(suite.spoilt_firmware(instance, "esphome", self.CRASHED))
            self.assertIsNone(suite.spoilt_firmware(instance, "sonoff", self.CRASHED))
            flash.unlink()
            self.assertIn("could not be read", suite.spoilt_firmware(instance, "tasmota", self.CRASHED))


class DoubleStillTests(unittest.TestCase):
    """A double at a step that moves no data (STILL_STEPS, STILL_ON): its
    second at its own next work (AGAIN_AT), or not tried (DOUBLE_NOT_AT)."""

    def test_each_double_at_a_still_step_has_its_second_moment_or_is_left_out_with_why(self):
        doubles = [sc for sc in suite.scenarios() if sc["fault"] == "double"]
        for sc in doubles:
            marks, _ = suite.scenario_point(sc)
            if "moved" not in marks[-1]:
                with self.subTest(sc["id"]):
                    self.assertIn((sc["route"], sc["step"], sc["arg"]), suite.AGAIN_AT)
        ids = {sc["id"] for sc in doubles}
        for route, step, arg in suite.DOUBLE_NOT_AT:
            self.assertNotIn(f"{route}:{step}:double-{arg}", ids)
            self.assertTrue(suite.DOUBLE_NOT_AT[(route, step, arg)])
        # The seven seen NOT-FIRED: one left out with its reason, six with a
        # moment of their own.
        for i in ("sonoff>tasmota:W2:double-deviceoff-1", "sonoff>tasmota:W2:double-outage-30", "sonoff>tasmota:F4:double-deviceoff-1", "sonoff>tasmota:F4:double-outage-30",
                  "unprobed>tasmota:L1:double-deviceoff-1", "unprobed>esphome:L1:double-deviceoff-1"):
            self.assertIn(i, ids)


class ReaddressTests(unittest.TestCase):

    def test_a_readdress_is_tried_where_the_device_asks_its_router_again_after_the_step(self):
        # Seen: the pool changed as F4 ended, and Tasmota, running on through
        # the end-of-run check, asked its router nothing: NOT-FIRED.
        ids = {sc["id"] for sc in suite.scenarios() if sc["fault"] == "readdress"}
        self.assertNotIn("sonoff>tasmota:F4:readdress-new", ids)
        self.assertTrue(suite.READDRESS_NOT_AT[("sonoff>tasmota", "F4")])
        for route, steps in suite.ROUTES.items():
            for step in steps:
                if step in routes.DESTRUCTIVE_STEPS and (route, step) not in suite.READDRESS_NOT_AT:
                    self.assertIn(f"{route}:{step}:readdress-new", ids)


class OwnUpdateGivenUpTests(unittest.TestCase):
    """Tasmota's own update given up (own_update_scenario): the run stops,
    Tasmota's update address as it was and never asked for anything."""


    def outcome(self, step="L2", arg="spoilt", *, converts=(False, True), counted=1, left=None, fetched=(),
                reaches=True, blocked=0):
        """The scenario's outcome: whether each run converts, how many sends the first gave up, the address
        Tasmota has after it, what is asked of the person's meanwhile."""
        route = {"L2": "tasmota>sonoff", "W2": "unprobed>tasmota"}[step]
        sc = {"id": "x", "route": route, "step": step, "fault": suite.OWN_UPDATE, "arg": arg, "at": 40}
        ran, asked, url = [], [], [suite.sonoff.OFFICIAL_OTA_URL]
        kept = {own_update.UPDATES: {"step": step, "refused": counted if arg == "spoilt" else 0,
                                     "never_fetched": counted if arg == "unreachable" else 0}}

        def says(_instance, command):
            name, _, value = command.partition(" ")
            if name == "WebSend":
                asked.extend([suite.PROBE] if reaches else [])
                return {"WebSend": "Done"}
            url[0] = value or url[0]
            return {"OtaUrl": url[0]}

        def finish(*_args):
            if len(ran) == 1:
                asked.extend(fetched)
                url[0] = left or url[0]
        instance = mock.Mock(device="device", state=Path("/nonexistent"))
        instance.lease.return_value = "198.18.63.57"
        instance.tool.side_effect = lambda target, log, new=False, more=(): ran.append((new, tuple(more)))
        self.ran, self.notes = ran, {}
        answered = mock.Mock(returncode=0, stderr="")
        with mock.patch.object(suite, "tasmota_says", says), mock.patch.object(suite.time, "sleep"), \
                mock.patch.object(suite, "owners_asked", lambda _instance: list(asked)), \
                mock.patch.object(suite, "run_states", return_value=[{"inputs": kept}]), \
                mock.patch.object(runner, "must", return_value=answered), \
                mock.patch.object(runner, "as_root", return_value=mock.Mock(returncode=blocked, stderr="")) as self.root, \
                mock.patch.object(runner, "at_point", return_value="reached"), \
                mock.patch.object(suite, "served", return_value=counted), \
                mock.patch.object(runner, "inject") as self.injected, \
                mock.patch.object(runner, "finish", side_effect=finish), mock.patch.object(runner, "recover"), \
                mock.patch.object(runner, "converted", side_effect=lambda log: bool(ran) and converts[len(ran) - 1]):
            return suite.own_update_scenario(instance, sc, route.split(">")[1], Path("tool.log"), self.notes)["verdict"]

    def test_stopped_and_left_as_it_was_then_converted_passes(self):
        for step in own_update.STEPS:
            for arg in suite.GIVEN_UP:
                with self.subTest(step=step, arg=arg):
                    self.assertEqual(self.outcome(step, arg), "PASS")
                    spoil = ("--simulate-bad-image", f"{step}:{runner.SPOILT_PAST_LIMIT}")
                    self.assertEqual(self.ran, [(True, spoil if arg == "spoilt" else ()), (False, ())])
                    self.assertEqual(self.root.call_count, arg != "spoilt")
                    self.assertEqual([call.args[1:3] for call in self.injected.call_args_list],
                                     [("cancel", "new")] if arg == suite.STOPPED_TRYING else [])

    def test_what_is_at_the_address_put_back_fetched_is_put_back_too_early(self):
        self.assertEqual(self.outcome(fetched=[suite.OWNERS_PATH]), "FAIL-OTA-URL")
        self.assertEqual(self.notes["asked_there"], [suite.OWNERS_PATH])

    def test_another_address_left_is_not_as_it_was(self):
        for step in own_update.STEPS:
            with self.subTest(step):
                self.assertEqual(self.outcome(step, left="http://198.18.63.129:8088/autoflash/0a/x.bin"), "FAIL-OTA-URL")

    def test_a_run_that_goes_on_or_never_gave_up_a_send_is_not_that(self):
        self.assertEqual(self.outcome(converts=(True,)), "FAIL-NOT-STOPPED")
        self.assertEqual(self.outcome(counted=0), "NOT-FIRED")
        self.assertEqual(self.outcome(arg="unreachable", blocked=1), "NOT-FIRED")
        self.assertEqual(self.outcome(reaches=False), "NOT-FIRED")

    def test_never_converted_after_is_a_failure(self):
        self.assertEqual(self.outcome(converts=(False,) * 9), "FAIL")

    def test_the_owners_server_writes_down_what_asks(self):
        import subprocess
        import urllib.error
        import urllib.request
        with tempfile.TemporaryDirectory() as tmp:
            with socket.socket() as free:
                free.bind(("127.0.0.1", 0))
                port = free.getsockname()[1]
            asked = Path(tmp, "asked")
            serving = subprocess.Popen([sys.executable, "-I", "-c", suite.OWNERS_SERVER, str(port), str(asked)])
            try:
                deadline = time.monotonic() + 20
                while time.monotonic() < deadline:
                    try:
                        urllib.request.urlopen(f"http://127.0.0.1:{port}{suite.OWNERS_PATH}", timeout=5)
                    except urllib.error.HTTPError as refused:
                        self.assertEqual(refused.code, 404)
                        refused.close()
                        break
                    except OSError:
                        time.sleep(0.05)
                self.assertEqual(suite.owners_asked(mock.Mock(state=Path(tmp))), [])
                self.assertEqual(asked.read_text(encoding="utf-8").splitlines(), [suite.OWNERS_PATH])
            finally:
                serving.kill()
                serving.wait()


class AfterCommitTests(unittest.TestCase):
    """A power cut after a commit, its step over as it came: judged by the
    device's serial output (after_commit_scenario). The lines are as the
    emulator showed them (December 2026)."""

    RESTARTS = (b"I (18843) autoflash_bridge: Wi-Fi details cleared at 0xf7000\n"
                b"I (18843) autoflash_bridge: Restarting on the new partition table.\n\n")
    OFF = b"[POWER] off\n[device] switched off; its flash is kept\n"
    EBOOT = b"v3969889e\n~ld\n[ROM] PHY table slot 43 called, returns 0\n"
    ESPHOME = b"SDK ver: 2.2.2-dev(38a443e) compiled @ Jul  3 2019 15:53:05\n"
    TASMOTA = b"00:00:00.028 Project tasmota - Tasmota Version 16.0.0(release-tasmota)-2.7.8(2026-10-16T07:29:08)\n"
    CUTS = ("sonoff>esphome:I1@esphome-restart:deviceoff-5", "sonoff>tasmota:W1@tasmota-restart:deviceoff-5")

    def outcome(self, serial, i=CUTS[0], verdict="MISTIMED", **notes):
        """What the scenario `i` comes to, step_scenario having come to `verdict`, and its notes; its serial
        output that of the start before it, then `serial`."""
        sc = next(sc for sc in suite.scenarios() if sc["id"] == i)
        before = self.RESTARTS + self.OFF
        notes = {**({"mistimed": "late"} if verdict == "MISTIMED" else {}), **notes}
        came_to = {"verdict": verdict, "runs": 1, "route": sc["route"]}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(runner, "step_scenario", return_value=dict(came_to)) as ran:
            Path(tmp, "serial.log").write_bytes(before + serial)
            instance = mock.Mock(state=Path(tmp), serial_from=len(before))
            target = sc["route"].split(">")[1]
            outcome = suite.OWN_SCENARIOS[sc["fault"]](instance, sc, target, Path(tmp, "tool.log"), notes)
        ran.assert_called_once_with(instance, sc, target, Path(tmp, "tool.log"), notes)
        self.assertEqual({**outcome, "verdict": verdict}, came_to)
        return outcome["verdict"], notes

    def test_a_cut_before_the_new_firmware_started_counts(self):
        started = b"2nd boot version : 1.7(5d6f877)\nI (28) autoflash_bridge: started by a software restart\n"
        for i in self.CUTS:
            for serial in (self.RESTARTS + self.OFF + self.EBOOT + self.ESPHOME,
                           self.RESTARTS + self.OFF + self.EBOOT + self.TASMOTA,
                           # An earlier restart of the installer's, into its own link, whose start is not the new firmware's.
                           b"I (31445) autoflash_bridge: Restarting into this helper at 0x000ac000.\n" + started
                           + self.RESTARTS + self.OFF):
                with self.subTest(i=i, serial=serial):
                    verdict, notes = self.outcome(serial, i)
                    self.assertEqual(verdict, "PASS")
                    self.assertNotIn("mistimed", notes)
                    self.assertIn("before what the installer restarted into had started", notes["landed"])

    def test_one_the_serial_output_does_not_show_so_stays_mistimed(self):
        for why, serial in (("eboot had handed over", self.RESTARTS + b"v3969889e\n~ld\n" + self.OFF),
                            ("an app had started, not named yet", self.RESTARTS + self.EBOOT + self.OFF),
                            ("ESPHome had started", self.RESTARTS + self.EBOOT + self.ESPHOME + self.OFF),
                            ("Tasmota had started", self.RESTARTS + self.EBOOT + self.TASMOTA + self.OFF),
                            # As at L1 and R1, by way of Sonoff's loader, which prints no `~ld`.
                            ("Sonoff's loader had started", self.RESTARTS + b"2nd boot version : 1.7(5d6f877)\n" + self.OFF),
                            ("no restart", self.OFF + self.EBOOT),
                            ("a restart only after the cut", self.OFF + self.RESTARTS + self.OFF),
                            ("power never lost", self.RESTARTS + self.EBOOT),
                            ("nothing at all", b"")):
            with self.subTest(why):
                self.assertEqual(self.outcome(serial), ("MISTIMED", {"mistimed": "late"}))

    def test_any_other_verdict_is_left_as_it_was(self):
        for verdict in ("PASS", "FAIL", "NOT-REACHED", "NOT-FIRED"):
            with self.subTest(verdict):
                self.assertEqual(self.outcome(self.RESTARTS + self.OFF, verdict=verdict), (verdict, {}))

    def test_a_cut_that_counts_still_proves_nothing_where_the_fault_was_not_applied_whole(self):
        verdict, _ = self.outcome(self.RESTARTS + self.OFF, not_applied=["the device switched off"])
        self.assertEqual(verdict, "NOT-FIRED")

    def test_a_cut_not_after_a_commit_stays_mistimed(self):
        for i in ("sonoff>esphome:I1:deviceoff-1", "sonoff>tasmota:W1@90:deviceoff-1"):
            with self.subTest(i):
                self.assertEqual(self.outcome(self.RESTARTS + self.OFF, i), ("MISTIMED", {"mistimed": "late"}))


class NotYetTests(unittest.TestCase):

    def test_the_scenarios_that_cannot_pass_yet_are_left_out_each_naming_its_issue(self):
        rejoin = {"sonoff>tasmota:end:outage-30", "sonoff>tasmota:end:outage-120", "sonoff>esphome:end:outage-30",
                  "sonoff>esphome:end:outage-120", "sonoff>tasmota:F4:outage-5"}
        self.assertEqual(set(suite.NOT_YET),
                         rejoin)
        for i, why in suite.NOT_YET.items():
            with self.subTest(i):
                self.assertTrue(why.startswith("fw-liberator-f41: "))
        for quick in (True, False):
            listed = {sc["id"] for sc in suite.scenarios(quick)}
            with mock.patch.object(suite, "NOT_YET", {}):
                every = {sc["id"] for sc in suite.scenarios(quick)}
            self.assertEqual(every - listed, set(suite.NOT_YET) & every, "only these left out")
        self.assertLessEqual(set(suite.NOT_YET), every, "each one a scenario the full list would have")
        # Their neighbours stay: the other outages there, and L2's other faults.
        for i in ("sonoff>tasmota:F4:outage-15", "sonoff>tasmota:F4:outage-30", "tasmota>sonoff:L2:outage-30",
                  "tasmota>sonoff:R1:corrupt-once"):
            self.assertIn(i, {sc["id"] for sc in suite.scenarios()})


class ScenarioTests(unittest.TestCase):

    def test_ids_are_unique_and_named_as_the_plan_names_them(self):
        ids = [sc["id"] for sc in suite.scenarios()]
        self.assertEqual(len(ids), len(set(ids)))
        for i in ("sonoff>tasmota:L1user1_start-parameter_flag@erased:deviceoff-5",
                  "sonoff>tasmota:L1@high-restart:deviceoff-5", "tasmota>sonoff:L2stage@during:deviceoff-600",
                  "unprobed>tasmota:W2stage@during:deviceoff-600", "sonoff>readout:start:none-unattended",
                  "sonoff>tasmota:B4:diskfull-once", "sonoff>esphome:B2:token-login",
                  "sonoff>tasmota:F4:outage-120", "sonoff>esphome:N1:ownnet-given"):
            self.assertIn(i, ids)

    def test_a_routine_run_is_a_part_of_the_full_list_and_keeps_its_commits_and_windows_edges(self):
        full = {sc["id"] for sc in suite.scenarios()}
        quick = suite.scenarios(quick=True)
        self.assertLessEqual({sc["id"] for sc in quick}, full)
        cuts = [sc for sc in quick if sc.get("part")]
        self.assertTrue({"flag", "pin", "link-head", "app-head", "stage", suite.SECTOR0, suite.COPY}
                        <= {sc["write"] for sc in cuts})
        self.assertFalse([sc for sc in cuts if sc["write"] in ("link-body", "app-body", "settings", "clear")])
        for window in suite.WINDOWS:
            for route in {sc["route"] for sc in writes_of() if suite.window_of(sc) == window}:
                parts = [sc["part"] for sc in writes_of(route) if suite.window_of(sc) == window]
                with self.subTest(window=window, route=route):
                    self.assertTrue({sc["part"] for sc in cuts if sc["route"] == route
                                     and suite.window_of(sc) == window} & {parts[0], parts[-1]})

    def test_each_write_cut_says_its_part_and_class_and_is_a_deviceoff_of_five_seconds_or_a_revive(self):
        for sc in writes_of():
            self.assertEqual((sc["fault"], sc["arg"] in (5, fault_verdicts.UNSEEN_OFF)), ("deviceoff", True))
            self.assertIn(sc["at"], suite.KINDS)
            self.assertTrue(sc["write"] and sc["part"])
        self.assertEqual({sc["step"] for sc in writes_of() if sc["arg"] == fault_verdicts.UNSEEN_OFF},
                         suite.REVIVE_STEPS)

    def test_each_cut_after_a_commit_is_at_the_restart_of_a_plan_its_step_writes(self):
        # The tool says each as "<plan>-restart" (routes/esp8266/helper.py, routes/helper_steps.py):
        # a name typed wrong here would leave its scenarios NOT-REACHED for ever.
        made = {}
        for step, parts in suite.sequences().values():
            made.setdefault(step, set()).update(part.event.split("-")[0] for part in parts if part.event)
        for route, steps in suite.AFTER_COMMIT.items():
            for step, events in steps.items():
                for event in events:
                    with self.subTest(route=route, event=event):
                        self.assertIn(step, {**suite.ROUTES, **suite.CUT_ROUTES}[route])
                        self.assertRegex(event, r"-restart$")
                        self.assertIn(event.removesuffix("-restart"), made[step])

    def test_the_gate_takes_a_write_cut_by_its_class_not_its_part(self):
        small = fault_gate.gate_scenarios(suite.scenarios, wide=False)
        full = suite.scenarios()
        self.assertEqual({fault_gate.variant(sc) for sc in small}, {fault_gate.variant(sc) for sc in full})
        self.assertLess(len([sc for sc in small if sc.get("part")]), len(writes_of()) / 2)


class WriteTableTests(unittest.TestCase):

    def test_every_plan_a_route_step_makes_is_in_the_table(self):
        names = {part.name.split("-")[0] for _, parts in suite.sequences().values() for part in parts}
        for plan in ("user1", "user1_start", "high", "high_start", "user2", "user2_start", "tasmota", "esphome",
                     "sonoff", "sonoff_start", "boot_bin"):
            self.assertIn(plan, names)

    def test_each_sequence_is_cut_on_one_route_and_every_one_is_cut(self):
        # Each part on its sequence's one route, but where it is cut on a
        # route that writes it (CUT_ON).
        cut = {}
        for sc in writes_of():
            if sc["arg"] == 5:
                sequence, part = suite.part_of(sc)
                if (sequence, part.name) in suite.CUT_ON:
                    self.assertEqual(sc["route"], suite.CUT_ON[(sequence, part.name)])
                    continue
                cut.setdefault(sequence, set()).add(sc["route"])
        self.assertTrue(all(len(found) == 1 for found in cut.values()), cut)
        self.assertEqual(set(cut), {key for key, (_, parts) in suite.sequences().items()
                                    if any(part.kinds for part in parts)})

    def test_every_part_is_inside_the_flash_and_where_the_plans_and_layout_put_it(self):
        layout = suite.LAYOUT
        for key, (_, parts) in suite.sequences().items():
            for part in parts:
                with self.subTest(key=key, part=part.name):
                    start, end = part.span
                    self.assertTrue(0 <= start < end <= layout.size)
                    self.assertEqual((start % SECTOR, end % SECTOR), (0, 0))
                    if part.cls in ("flag", "pin"):
                        self.assertEqual(part.span, (layout.flag, layout.flag + SECTOR))
                    if part.cls == "parameters":
                        self.assertEqual(part.span, (layout.params[0], layout.params[1] + SECTOR))
                    if part.window == suite.SECTOR0:
                        self.assertEqual(part.span, (0, SECTOR))

    def test_the_staged_uploads_lie_where_the_emulator_saw_them(self):
        # Seen in the flash journals of fault-free runs (December 2026): Tasmota staged the installer at
        # 0xB0000-0xFB000, lite the full build at 0x88000-0xFB000, ESPHome the installer compressed at
        # 0xC6000-0xFB000; cuts proved by hand at 0xE0000 (L2) and 0xF0000 (X3, and W2 from lite) land in them.
        spans = {key: next(part for part in parts if part.cls == "stage").span
                 for key, (_, parts) in suite.sequences().items() if any(part.cls == "stage" for part in parts)}
        self.assertEqual(spans["tasmota-stage"], (0xB0000, 0xFB000))
        self.assertEqual(spans["lite-stage"], (0x88000, 0xFB000))
        self.assertEqual(spans["esphome-stage"], (0xC6000, 0xFB000))
        for key, proven in (("tasmota-stage", 0xE0000), ("esphome-stage", 0xF0000), ("lite-stage", 0xF0000)):
            self.assertTrue(spans[key][0] <= proven < spans[key][1], key)

    def test_the_brick_windows_are_sector_0_and_eboots_copy(self):
        for key, (_, parts) in suite.sequences().items():
            for part in parts:
                with self.subTest(key=key, part=part.name):
                    self.assertEqual(part.window is not None,
                                     part.cls in (suite.SECTOR0, suite.COPY))
        self.assertEqual(set(suite.WINDOWS), {suite.SECTOR0, suite.COPY})

    def test_a_commit_sector_is_cut_erased_and_half_written_and_sector_0_at_its_first_bytes(self):
        for key, (_, parts) in suite.sequences().items():
            for part in parts:
                with self.subTest(key=key, part=part.name):
                    if part.cls in ("flag", "link-head", "app-head") and part.kinds:
                        self.assertLessEqual({"erased", "during"}, set(part.kinds))
                    if part.cls == suite.SECTOR0:
                        self.assertEqual(part.kinds, ("erased", "during", "last"))
                    if part.cls in ("link-body", "app-body", "settings", "updater-body", "stage") and \
                            not (part.optional and not part.kinds):   # a body the same already: left
                        self.assertEqual(part.kinds, ("during",))

    def test_the_table_is_the_emulated_devices_whatever_esp8266_kind_it_is(self):
        # A device's ESPHome is its own build (espressif_images.published_image), so I1's parts its.
        asked, real = [], suite.espressif_images.published_image
        suite.sequences.cache_clear()
        self.addCleanup(suite.sequences.cache_clear)
        with mock.patch.object(suite, "STATS_DEVICE", kinds.SONOFF_S26), \
                mock.patch.object(suite.espressif_images, "published_image",
                                  side_effect=lambda kind: asked.append(kind) or real(kind)):
            suite.sequences()
        self.assertEqual(asked, [kinds.SONOFF_S26])
        self.assertIs(suite.LAYOUT, images.LAYOUTS[suite.STATS_DEVICE.layout])

    def test_no_address_is_typed_for_a_write(self):
        source = (ROOT / "tools/espressif/emulator/esp8266/fault_suite.py").read_text(encoding="utf-8")
        table = source[source.index("def sequences()"):source.index("ROUTE_WRITES = {")]
        code = [line for line in table.split('"""')[2].splitlines() if not line.strip().startswith("#")]
        self.assertFalse(re.findall(r"0x[0-9a-fA-F]+", "\n".join(code)))

    def test_the_research_documents_cut_table_names_each_part_and_each_row_a_part(self):
        text = (ROOT / "docs/espressif-research.md").read_text(encoding="utf-8")
        table = text[text.index("| Moving | Cut at | What starts | Scenario |"):]
        rows = [line for line in table.split("\n\n")[0].splitlines()[2:]]
        named = set()
        for row in rows:
            found = re.findall(r"`([^`]+)`", row.split("|")[4])
            with self.subTest(row=row):
                self.assertTrue(found, "every row names its scenario")
            named |= set(found)
        cut = {f"{sc['route']}:{sc['step']}{sc['part']}" for sc in writes_of()}
        self.assertEqual(cut - named, set(), "every part cut is in the table")
        self.assertEqual(named - cut, set(), "every scenario named is one of the suite's")


def made_up_journal(route, leave_out=None, add=None, right=(), length=SECTOR):
    """A journal as a fault-free run of `route` would leave it, by the table:
    each sector of each part erased and written, its first part's sector last
    where it is a commit; a part left out, or a change added after it. A
    part that may not come is left out but where it is cut on the route. Of
    a long part the first two sectors, the middle one and the last two, as
    the walk reads any of it, less those `right` already; `length` bytes
    programmed of each."""
    lines, number = [], 0
    cut_here = {(sc["sequence"], sc["part"]) for sc in suite.writes() if sc["route"] == route}
    for _, key, part in suite.route_parts(route):
        if part.name == leave_out or part.optional and not (part.kinds and (key, part.name) in cut_here):
            continue
        sectors = range(part.span[0], part.span[1], SECTOR)
        for at in sorted({*sectors[:2], *sectors[len(sectors) // 2:][:1], *sectors[-2:]} - set(right)):
            for change, size in (("erase", SECTOR), ("program", length)):
                number += 1
                lines.append(f"#{number} {change} 0x{at:06x} {size}")
        if part.name == add:
            number += 1
            lines.append(f"#{number} program 0x{suite.LAYOUT.init_data:06x} 64")
    return "\n".join(lines) + "\n"


class WalkTests(unittest.TestCase):
    """The write table held to a fault-free run's flash journal (walk)."""

    def test_a_run_as_the_table_says_holds_it_on_every_route(self):
        for route in suite.ROUTE_WRITES:
            with self.subTest(route):
                self.assertEqual(suite.walk(route, made_up_journal(route)), [])

    def test_a_firmwares_own_writes_anywhere_are_passed_over(self):
        journal = made_up_journal("sonoff>tasmota").splitlines()
        journal.insert(3, "#999 erase 0x078000 4096")
        journal.insert(40, "#998 program 0x0f5000 64")   # the installer's record
        self.assertEqual(suite.walk("sonoff>tasmota", "\n".join(journal)), [])

    def test_a_write_the_table_does_not_list_is_named_where_it_came(self):
        found = suite.walk("sonoff>tasmota", made_up_journal("sonoff>tasmota", add="high-high"))
        self.assertEqual(len(found), 1)
        self.assertIn(f"program at 0x{suite.LAYOUT.init_data:06x}", found[0])
        self.assertIn("after L1 high-high", found[0])

    def test_a_part_never_written_is_named(self):
        found = suite.walk("sonoff>tasmota", made_up_journal("sonoff>tasmota", leave_out="tasmota-settings"))
        self.assertEqual(len(found), 1)
        self.assertTrue(found[0].startswith("W1 tasmota-settings (0x0fb000-0x0fc000) never written"), found)

    def test_a_part_cut_on_a_route_its_run_never_writes_is_named(self):
        # Sonoff's parameter copy after R1's restore from user1 is right
        # already on stopped2-user1>sonoff (its prep's journal: the flag
        # alone), so its cut there never came: it is cut where it is written.
        ids = {sc["id"] for sc in writes_of()}
        self.assertIn("stopped2-high>sonoff:R1sonoff_start-parameters@during:deviceoff-5", ids)
        self.assertNotIn("stopped2-user1>sonoff:R1sonoff_start-parameters@during:deviceoff-5", ids)
        route = "stopped2-high>sonoff"
        found = suite.walk(route, made_up_journal(route, leave_out="sonoff_start-parameters"))
        self.assertEqual(len(found), 1, found)
        self.assertIn("sonoff_start-parameters", found[0])
        self.assertIn("its cut is on this route", found[0])
        with mock.patch.dict(suite.CUT_ON, clear=True):
            suite.writes.cache_clear()
            try:
                route = "stopped2-user1>sonoff"
                found = suite.walk(route, made_up_journal(route, leave_out="sonoff_start-parameters"))
            finally:
                suite.writes.cache_clear()
        self.assertTrue(found and "its cut is on this route" in found[0], found)

    def test_a_cut_whose_moment_its_part_never_comes_to_is_named(self):
        # Each part written, but no more of a sector than its first bytes: no cut half way into one comes.
        found = suite.walk("tasmota>sonoff", made_up_journal("tasmota>sonoff", length=64))
        self.assertEqual(len(found), 1, found)
        self.assertRegex(found[0], r"^L2 stage .* without the program at 0x[0-9a-f]{6} its cut @during waits for")

    def test_a_sector_written_twice_by_two_parts_is_two_writes(self):
        # The SDK's flag at B2, then the installer's pin of it: one sector, two parts.
        journal = made_up_journal("sonoff>tasmota", leave_out="start_pin-flag")
        self.assertTrue(suite.walk("sonoff>tasmota", journal))

    def test_a_routes_kept_journal_stale_makes_its_start_unready(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "OUT", Path(tmp)), \
                mock.patch.object(suite.saved_starts, "recipe_problem", return_value=None):
            self.assertIn("no fault-free journal", suite.start_problem("esphome"))
            suite.journal_of("x>y").parent.mkdir(parents=True)
            for route in suite.chain_routes("esphome"):
                suite.journal_of(route).write_text(made_up_journal(route), encoding="utf-8")
            self.assertIsNone(suite.start_problem("esphome"))
            suite.journal_of("sonoff>esphome").write_text(made_up_journal("sonoff>esphome", leave_out="esphome-eboot"),
                                                          encoding="utf-8")
            self.assertIn("write table is stale", suite.start_problem("esphome"))

    def test_a_copy_from_another_tree_is_looked_at_where_it_is_checked(self):
        """saved_starts.read checks a copy beside its place, before it takes it: start_problem looks at the
        copy's recipe and journals there (saved_starts.at), not at what is in place."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "OUT", Path(tmp) / "out"), \
                mock.patch.object(suite, "SAVED", Path(tmp) / "saved"), \
                mock.patch.object(suite, "recipe_of", return_value={"ca": "this"}):
            suite.journal_of("x>y").parent.mkdir(parents=True)
            final, copy = suite.saved("esphome"), Path(tmp) / "copy"
            for folder, ca in ((final, "this"), (copy, "other")):
                folder.mkdir(parents=True)
                suite.saved_starts.write_recipe(folder, {"ca": ca})
            places = {final: copy}
            for route in suite.chain_routes("esphome"):
                suite.journal_of(route).write_text(made_up_journal(route), encoding="utf-8")
                places[suite.journal_of(route)] = Path(tmp) / f"{route.replace('>', '-')}.copy"
                places[suite.journal_of(route)].write_text(made_up_journal(route), encoding="utf-8")
            self.assertIsNone(suite.start_problem("esphome"))
            with suite.saved_starts.looking_at(places):
                self.assertIn("other firmware", suite.start_problem("esphome"))
            suite.saved_starts.write_recipe(copy, {"ca": "this"})
            route = "sonoff>esphome"
            places[suite.journal_of(route)].write_text(made_up_journal(route, leave_out="esphome-eboot"),
                                                       encoding="utf-8")
            with suite.saved_starts.looking_at(places):
                self.assertIn("write table is stale", suite.start_problem("esphome"))
            self.assertIsNone(suite.start_problem("esphome"), "what is in place is looked at again after")


class Device:
    """A stand-in instance: its state folder."""

    def __init__(self, state):
        self.state = Path(state)


class CutTests(unittest.TestCase):

    def cut(self, i, flash=b"", right=(), journal=True):
        sc = next(sc for sc in suite.scenarios() if sc["id"] == i)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "OUT", Path(tmp)):
            suite.journal_of("x>y").parent.mkdir(parents=True)
            if journal:
                suite.journal_of(sc["route"]).write_text(made_up_journal(sc["route"], right=right), encoding="utf-8")
            if flash:
                Path(tmp, "flash.bin").write_bytes(flash)
            return sc, suite.cut_of(Device(tmp), sc)

    def test_a_restore_is_cut_in_the_range_the_run_surely_writes_again(self):
        # From user1 into user2, the range below Sonoff's app is the backup's
        # already (seen: a cut there never came): the high link the stopped
        # run wrote is cut instead, though every range is a `sonoff-backup`.
        high = suite.build().links[images.HIGH]
        sc, cut = self.cut("stopped2-user1>sonoff:R1sonoff-backup@during:deviceoff-5",
                           right=range(suite.LAYOUT.user2 + SECTOR, high.at, SECTOR))
        address = int(cut["cut"].split(":")[1], 16)
        self.assertTrue(high.at <= address < suite.build().links_end, hex(address))
        _, part = suite.part_of(sc)
        self.assertEqual((part.kinds, part.optional), (("during",), False))

    def test_every_write_cut_names_a_change_in_its_part(self):
        for listed in writes_of():
            with self.subTest(listed["id"]):
                sc, cut = self.cut(listed["id"])
                change, address, _ = cut["cut"].split(":")
                self.assertEqual(change, "erase" if sc["at"] == "erased" else "program")
                if "choose" not in cut:
                    start, end = suite.part_of(sc)[1].span
                    self.assertTrue(start <= int(address, 16) < end, cut)

    def test_a_long_write_is_cut_in_a_sector_its_run_writes(self):
        # tasmota>sonoff's R1 leaves the middle of the user2 link as it is: B2 put the installer there, and
        # Tasmota's own update is staged above it (seen: the cut at the span's middle never came).
        i = "tasmota>sonoff:R1user2-user2@during:deviceoff-5"
        sc, cut = self.cut(i)
        start, end = suite.part_of(sc)[1].span
        middle = start + (end - start) // SECTOR // 2 * SECTOR
        self.assertEqual(cut["cut"], f"program:0x{middle + SECTOR // 2:06x}:1")
        _, cut = self.cut(i, right=(middle,))
        self.assertIn(int(cut["cut"].split(":")[1], 16) - SECTOR // 2,
                      (start, start + SECTOR, end - 2 * SECTOR, end - SECTOR))
        self.assertIsNone(self.cut(i, journal=False)[1], "with no journal kept, no write to cut is known")

    def test_a_write_with_an_event_is_cut_at_its_first_change_after_it(self):
        sc, cut = self.cut("sonoff>tasmota:L1high-high_head@erased:deviceoff-5")
        high = suite.build().links[images.HIGH].at
        self.assertEqual(cut["cut"], f"erase:0x{high:06x}:1")
        self.assertEqual(suite.scenario_point(sc)[0][-1], {"event": "phase", "phase": "high-high_head"})
        self.assertEqual(cut["event"], "high-high_head")
        _, cut = self.cut("sonoff>tasmota:L1high-high_head@during:deviceoff-5")
        self.assertEqual(cut["cut"], f"program:0x{high + SECTOR // 2:06x}:1")

    def test_sector_0_is_cut_erased_in_its_body_and_at_its_first_bytes_written_last(self):
        found = {kind: self.cut(f"sonoff>tasmota:W1tasmota-eboot@{kind}:deviceoff-5")[1]["cut"]
                 for kind in ("erased", "during", "last")}
        self.assertEqual(found, {"erased": "erase:0x000000:1", "during": "program:0x000800:1",
                                 "last": "program:0x000000:1"})

    def test_the_installers_pin_at_b2_is_the_second_change_of_the_flag_after_the_sdks(self):
        flag = suite.LAYOUT.flag
        sc, cut = self.cut("sonoff>tasmota:B2start_pin-flag@erased:deviceoff-5")
        self.assertEqual(cut["cut"], f"erase:0x{flag:06x}:2")
        self.assertEqual(suite.scenario_point(sc)[0], [{"event": "began", "step": "B2"}])
        self.assertIsNone(cut["event"])
        self.assertEqual(self.cut("sonoff>tasmota:B2start_pin-flag@last:deviceoff-5")[1]["cut"],
                         f"program:0x{flag:06x}:2")
        self.assertEqual(self.cut("sonoff>tasmota:B2updater-flag@during:deviceoff-5")[1]["cut"],
                         f"program:0x{flag:06x}:1")

    def test_a_parameter_copy_is_the_one_the_flag_does_not_name_as_the_cut_is_armed(self):
        _, cut = self.cut("sonoff>tasmota:L1high_start-parameters@during:deviceoff-5")
        self.assertEqual(cut["cut"], "program:{at}:1")
        first, second = suite.LAYOUT.params
        with tempfile.TemporaryDirectory() as tmp:
            flash = bytearray(b"\xff" * suite.LAYOUT.size)
            Path(tmp, "flash.bin").write_bytes(bytes(flash))
            choose = {**cut["choose"], "flash": str(Path(tmp, "flash.bin"))}
            self.assertEqual(fault_points.chosen_cut({**cut, "choose": choose}), f"program:0x{first:06x}:1")
            flash[suite.LAYOUT.flag] = 0
            Path(tmp, "flash.bin").write_bytes(bytes(flash))
            self.assertEqual(fault_points.chosen_cut({**cut, "choose": choose}), f"program:0x{second:06x}:1")

    def test_a_parameter_copy_is_cut_where_sonoffs_sdk_programs_it_too(self):
        # Sonoff's updater at B2 programs only its parameters' 1180 bytes, from
        # the copy's first byte (its journal): a cut half way into the sector
        # never came (NOT-FIRED). Each kind is at the copy's first byte.
        first = suite.LAYOUT.params[0]
        for i in ("sonoff>tasmota:B2updater-parameters@during:deviceoff-5",
                  "sonoff>tasmota:L1high_start-parameters@during:deviceoff-5"):
            with self.subTest(i):
                _, cut = self.cut(i)
                with tempfile.TemporaryDirectory() as tmp:
                    Path(tmp, "flash.bin").write_bytes(b"\xff" * suite.LAYOUT.size)   # the flag names the second
                    at = int(fault_points.chosen_cut({**cut, "choose": {**cut["choose"],
                                                                         "flash": str(Path(tmp, "flash.bin"))}})
                             .split(":")[1], 16)
                self.assertTrue(first <= at < first + 1180, hex(at))

    def test_the_record_is_cut_in_the_place_not_holding_the_latest_as_its_step_begins(self):
        flash = bytearray(b"\xff" * suite.LAYOUT.size)
        record = run_record.Record(kind="sonoff-s20", firmware="tasmota", chip="esp8266", flash_size=suite.LAYOUT.size,
                                   mac_sha256="0" * 64, run="0123456789ab", begun="2026-01-01")
        place, data = run_record.next_write(b"\xff" * run_record.SIZE, record)
        flash[images.RECORD_AT + place:images.RECORD_AT + place + SECTOR] = data
        _, cut = self.cut("sonoff>tasmota:N1record@during:deviceoff-5", bytes(flash))
        self.assertEqual(cut["cut"], f"program:0x{images.RECORD_AT + SECTOR + SECTOR // 2:06x}:1")
        self.assertEqual(cut["span"], (images.RECORD_AT + SECTOR, images.RECORD_AT + 2 * SECTOR))
        _, cut = self.cut("sonoff>tasmota:N1record@during:deviceoff-5", b"\xff" * suite.LAYOUT.size)
        self.assertEqual(cut["cut"], f"program:0x{images.RECORD_AT + SECTOR // 2:06x}:1")

    def test_a_cut_not_come_by_its_steps_end_is_moved_where_no_run_changes(self):
        # Against every part's span, the optional ones too: the only one over it is R1's restore of
        # Sonoff's backup, which writes only a sector not already right, and no firmware writes it.
        address = int(suite.KEEP_OFF.split(":")[1], 16)
        over = {part.name for _, parts in suite.sequences().values() for part in parts
                if part.span[0] <= address < part.span[1]}
        self.assertEqual(over, {"sonoff-backup"})
        self.assertFalse([firmware for firmware, spans in suite.OWN_WRITES.items()
                          for start, end in spans if start <= address < end])

    def test_the_windows_cuts_are_named_by_it(self):
        self.assertEqual(suite.window_of({"route": "sonoff>tasmota", "step": "W1", "part": "tasmota-eboot"}),
                         suite.SECTOR0)
        self.assertEqual(suite.window_of({"route": "tasmota>sonoff", "step": "L2", "part": "copy-sector0"}), suite.COPY)
        self.assertIsNone(suite.window_of({"route": "tasmota>sonoff", "step": "L2", "part": "stage"}))
        self.assertIsNone(suite.window_of({"route": "tasmota>sonoff", "step": "L2", "fault": "deviceoff"}))


class BrickedTests(unittest.TestCase):

    def bricked(self, serial):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "BRICK_WAIT", 0):
            Path(tmp, "serial.log").write_bytes(serial)
            return suite.bricked(Device(tmp))

    def test_nothing_starting_after_the_cut_is_bricked(self):
        cut = b"[!] power cut at erase 0x000000 (change #12)\n"
        self.assertTrue(self.bricked(b"2nd boot version : 1.7(5d6f877)\n" + cut + b"\n ets Jan  8 2013,rst cause:2\n"))

    def test_a_flash_the_loader_refuses_is_bricked_at_once(self):
        # As the emulator showed it, sector 0 cut erased at W1 (December 2026).
        serial = (b"[!] power cut at erase 0x000000 (change #25951)\n[device] halted; its flash is kept\n"
                  b"invalid ESP image magic\n[device] bekensim refused how it was started (exit status 1): the line "
                  b"above says why\n")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "BRICK_WAIT", 600):
            Path(tmp, "serial.log").write_bytes(serial)
            self.assertTrue(suite.bricked(Device(tmp)))

    def test_eboot_finding_nothing_to_start_over_its_boots_is_bricked(self):
        # As the emulator showed it, X3's eboot copy cut as it erased 0x1000 (December 2026):
        # eboot, its copy's command gone, printing its error over and over, nothing started.
        serial = (b"[!] power cut at erase 0x001000 (change #105)\n[device] halted; its flash is kept\n"
                  b"[CONTROL] 127.0.0.1:7000\n" + b"vffffffff\n~ld\ne:3\n" * 40)
        self.assertTrue(self.bricked(serial))

    def test_a_loader_or_an_app_starting_after_it_is_not(self):
        cut = b"[!] power cut at program 0x001800 (change #12)\n"
        for started in (b"2nd boot version : 1.7(5d6f877)\n", b"jump to run user2 @ 81000\n",
                        b"[I][app:029]: Running through setup()\n", b"autoflash_bridge: joined the home network\n",
                        # Tasmota's own, eboot saying nothing before it: its name in lower case.
                        b"00:00:00.040 Project tasmota - tasmota-e38e00 Version 16.0.0(release-tasmota)-2.7.8\n"):
            with self.subTest(started):
                self.assertFalse(self.bricked(cut + started))
        self.assertFalse(self.bricked(b"no cut at all\n"))

    def test_after_any_fault_it_is_judged_from_the_devices_last_switch_off(self):
        # A timed deviceoff, not a write cut: the runner asks after any fault (bricked_now).
        off = b"[device] switched off; its flash is kept\n"
        started = b"2nd boot version : 1.7(5d6f877)\n"
        self.assertTrue(self.bricked(started + off + b" ets Jan  8 2013,rst cause:2\n~ld\n"))
        self.assertFalse(self.bricked(started + off + started))
        # The last loss of power counts: a cut, then the device switched off and on, started.
        cut = b"[!] power cut at erase 0x001000 (change #105)\n"
        self.assertFalse(self.bricked(cut + off + started))
        self.assertTrue(self.bricked(started + cut + started + off + b"~ld\n"))

    def test_a_flash_the_loader_refuses_is_bricked_without_a_cut_or_a_switch_off(self):
        # A software brick: the firmware wrote a sector 0 its loader refuses as it restarted, the boot
        # halted, and the next refused outright. Its container goes with it: the runner must hear it
        # before its next look (look_before_run).
        refused = (b"2nd boot version : 1.7(5d6f877)\ninvalid ESP image magic\n[device] halted; its flash is kept\n"
                   b"invalid ESP image magic\n[device] bekensim refused how it was started (exit status 1): "
                   b"the line above says why\n")
        self.assertTrue(self.bricked(refused))

    def test_a_look_given_less_time_than_brick_wait_says_not_known_as_not_bricked(self):
        # The runner's end_if_bricked has only its RUN_LIMIT left: undecided by then is no brick.
        cut = b"[!] power cut at erase 0x001000 (change #105)\n[device] halted; its flash is kept\n"
        clock = [0.0]
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "BRICK_WAIT", 120.0), \
                mock.patch.object(suite.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(suite.time, "sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)):
            Path(tmp, "serial.log").write_bytes(cut)
            self.assertFalse(suite.bricked(Device(tmp), within=12))
            self.assertLess(clock[0], 20)
            self.assertTrue(suite.bricked(Device(tmp)), "given BRICK_WAIT, nothing started is a brick")
            self.assertGreaterEqual(clock[0], 120)

    def test_each_look_reads_on_from_the_last_and_finds_a_line_split_between_two(self):
        cut = b"[!] power cut at erase 0x001000 (change #105)\n"
        noise = b"~ld\n" * 20_000
        taken = []
        take = suite.SerialLook.take
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "BRICK_WAIT", 0), \
                mock.patch.object(suite.SerialLook, "take", autospec=True,
                                  side_effect=lambda look, chunk, at: taken.append(len(chunk)) or take(look, chunk, at)):
            serial = Path(tmp, "serial.log")
            serial.write_bytes(noise + cut[:20])
            self.assertFalse(suite.bricked(Device(tmp)), "no power lost yet")
            with serial.open("ab") as more:
                more.write(cut[20:] + b"2nd boot version : 1.7(5d6f877)\n")
            self.assertFalse(suite.bricked(Device(tmp)), "the cut split between two looks, then a start")
            with serial.open("ab") as more:
                more.write(cut + noise)
            self.assertTrue(suite.bricked(Device(tmp)))
        self.assertEqual(taken[0], len(noise) + 20)
        self.assertLess(max(taken[1:]), len(noise) + len(cut) + suite.SERIAL_OVERLAP + 1, "never all of it again")

    def test_bekensim_refusing_its_options_is_no_brick(self):
        # The supervisor says so of any option refused: a harness's misstart, never the device bricked.
        misstart = (b"bad --wifi-security (open, wpa2, mixed or wpa3)\n"
                    b"[device] bekensim refused how it was started (exit status 1): the line above says why\n")
        self.assertFalse(self.bricked(misstart))
        self.assertFalse(self.bricked(b"2nd boot version : 1.7(5d6f877)\n" + misstart))


class ListsTests(unittest.TestCase):
    def test_a_fault_at_the_read_of_sonoffs_settings_lands_at_the_shared_point(self):
        found = [sc for sc in suite.scenarios() if sc["at"] in fault_points.SETTINGS_POINTS]
        self.assertEqual({sc["route"] for sc in found if sc.get("then")}, {"sonoff>tasmota", "sonoff>esphome"})
        for sc in found:
            self.assertEqual(suite.scenario_point(sc), fault_points.settings_point("B4", sc["at"]), sc["id"])
        self.assertEqual((suite.CARRIED, suite.STUB_TRUST), (check.CARRIED, check.STUB_TRUST))   # settings_scenario's

    def test_each_list_counts_as_its_tables_make_it(self):
        # 8 cancel-switch scenarios came with the route from the installer, 47
        # write cuts and 4 after commits with the way back from where a stopped
        # conversion left it, and one run there naming no device.
        # Less 2 doubles at still steps with no second moment (DOUBLE_NOT_AT),
        # and F4's readdress (READDRESS_NOT_AT), and those not yet (NOT_YET:
        # one of them in a routine run). 7 more with Tasmota's own update
        # refused or given up (badimage, OWN_UPDATE). 12 at the read of Sonoff's
        # settings, 3 of them outages a routine run has not.
        self.assertEqual((len(suite.scenarios()), len(suite.scenarios(quick=True))), (786, 630))
        self.assertEqual(len([sc for sc in writes_of() if sc["arg"] == 5]), 186)
        self.assertEqual(len([sc for sc in writes_of() if sc["route"].split(">")[0] in
                              (*suite.STOPPED, *suite.LIVE)]), 47)


class BackupWholeTests(unittest.TestCase):
    """The runner judges a run's backup by its suite (backup_held): an
    ESP8266's manifest holds the flash's size and SHA-256, no regions."""

    def test_a_backup_is_whole_where_its_flash_is_as_its_manifest_says(self):
        import hashlib
        with tempfile.TemporaryDirectory() as tmp:
            instance = mock.Mock(state=Path(tmp))
            self.assertFalse(runner.backup_held(type("Device", (), {"suite": suite, "state": Path(tmp)})()))
            backup = Path(tmp, "work/captures/devices/12-34-56-ab-cd-ef/sonoff-backup")
            backup.mkdir(parents=True)
            (backup / "flash.bin").write_bytes(b"made-up flash")
            self.assertFalse(suite.backup_whole(instance), "no manifest")
            (backup / "backup.json").write_text(json.dumps({"size": 13, "sha256": hashlib.sha256(
                b"made-up flash").hexdigest()}), encoding="utf-8")
            self.assertTrue(suite.backup_whole(instance))
            self.assertTrue(runner.backup_held(type("Device", (), {"suite": suite, "state": Path(tmp)})()))
            (backup / "flash.bin").write_bytes(b"made-up flasH")
            self.assertFalse(suite.backup_whole(instance), "one byte changed")
            (backup / "flash.bin").unlink()
            self.assertFalse(suite.backup_whole(instance), "its flash gone")


class StartHeldTests(unittest.TestCase):

    def held(self, route, state=None, phases=()):
        instance = mock.Mock()
        log = mock.Mock()
        instance.runs.return_value = [log]
        instance.all_events.return_value = [{"event": "phase", "phase": phase} for phase in phases]
        with mock.patch.object(suite, "run_states", return_value=[state or {}]):
            return suite.start_held(instance, {"route": route})

    def test_unprobed_must_go_by_option_a_and_lite(self):
        state = {"inputs": {"esp8266_boot": {"plan": "option-a"}, "esp8266_tasmota": {"route": "via-lite"}}}
        self.assertIsNone(self.held("unprobed>tasmota", state))
        self.assertIn("not option A", self.held("unprobed>tasmota", {"inputs": {"esp8266_boot": {"plan": "high"}}}))
        self.assertIn("not by way of lite",
                      self.held("unprobed>tasmota", {"inputs": {"esp8266_tasmota": {"route": "direct"}}}))

    def test_sonoffs_firmware_in_user2_moves_no_installer_into_user1(self):
        self.assertIsNone(self.held("sonoff2>tasmota", phases=("high-high",)))
        self.assertIn("not in user2", self.held("sonoff2>tasmota", phases=("user1-user1",)))
        self.assertIn("into user2", self.held("unprobed2>tasmota", {"steps": {"W1": {"result": {}}}}))

    def test_the_way_back_from_tasmota2_writes_sonoffs_firmware_into_user2(self):
        self.assertIsNone(self.held("tasmota2>sonoff", {"steps": {"R1": {"result": {"stock_in": "0x81000"}}}}))
        self.assertIn("not user2", self.held("tasmota2>sonoff", {"steps": {"R1": {"result": {"stock_in": "0x1000"}}}}))

    def r1(self, loader, installer, into, stages):
        return {"steps": {"R1": {"result": {"read": {"loader": loader, "installer": installer, "sonoff_into": into},
                                            "stages": list(stages)}}}}

    def test_a_stopped_start_is_held_to_the_layout_it_leaves_and_those_r1_leaves_it_in(self):
        for start, layouts in suite.LEFT_BY.items():
            for layout in layouts:
                with self.subTest(start=start, layout=layout):
                    self.assertIsNone(self.held(f"{start}>sonoff", self.r1(*layout)))
        boot_bin, back = suite.BOOT_BIN, ("restore", "parameter")
        self.assertIn("not the layout stopped-user1 leaves",
                      self.held("stopped-user1>sonoff", self.r1(boot_bin, "high", "0x1000", back)))
        self.assertIn("not the layout written-high leaves",
                      self.held("written-high>sonoff", self.r1(suite.EBOOT, "user1", "0x1000", back)))
        # Sonoff's firmware found whole and next to start: R1 read nothing to judge.
        self.assertIsNone(self.held("stopped-high>sonoff", {"steps": {"R1": {"result": {"restarted": True}}}}))

    def test_each_stopped_layout_is_one_r1_lists(self):
        # Held to sonoff.back_stages: each start's first layout is what R1 plans from it.
        high = suite.build().links[images.HIGH].at
        links = {"user1": 0x1000, "user2": suite.LAYOUT.user2, "high": high}
        own = {0x1000: (0x1000, 0x1000 + images.LINK_MOST), suite.LAYOUT.user2: (suite.LAYOUT.user2,
               suite.LAYOUT.user2 + images.LINK_MOST), high: (high, images.RECORD_AT)}
        for start, layouts in suite.LEFT_BY.items():
            for loader, installer, into, stages in layouts:
                running = links[installer]
                with self.subTest(start=start, installer=installer):
                    self.assertEqual(routes.sonoff.back_stages(loader == suite.EBOOT, running, own[running], running,
                                                               int(into, 16), suite.LAYOUT, high), stages)

    def test_a_start_of_sonoffs_own_firmware_has_no_premise(self):
        self.assertIsNone(self.held("sonoff>tasmota", {"inputs": {"esp8266_boot": {"plan": "option-a"}}}))


class StartsTests(unittest.TestCase):

    def test_each_saved_start_is_made_by_prep_and_each_fresh_one_built(self):
        self.assertEqual(set(suite.STARTS.values()), {"prep"})
        self.assertEqual(suite.needed_starts([{"route": route} for route in {**suite.ROUTES, **suite.CUT_ROUTES}]),
                         {start: "prep" for start in ("esphome", "tasmota", "tasmota2", *suite.STOPPED)})
        self.assertEqual(set(suite.FRESH) | set(suite.STARTS) | set(suite.LIVE),
                         {suite.start_of(route) for route in {**suite.ROUTES, **suite.CUT_ROUTES}})

    def test_a_live_start_needs_the_saved_one_it_is_made_from_and_its_prep_walks_its_route(self):
        self.assertEqual(suite.needed_starts([{"route": "written-high>sonoff"}]), {"stopped-high": "prep"})
        self.assertEqual(suite.needed_starts([{"route": "written-user2>sonoff"}]), {}, "made from a fresh one")
        self.assertEqual(suite.needed_starts(writes_of("written-user2>sonoff")), {"tasmota": "prep"})
        self.assertEqual(suite.chain_routes("stopped-high"), ["stopped-high>sonoff", "written-high>sonoff"])
        self.assertEqual(suite.walked_by("written-user2>sonoff"), "tasmota")
        self.assertEqual({start: suite.base_of(start) for start in suite.LIVE},
                         {"written-high": "stopped-high", "written-user2": "unprobed"})

    def test_the_installer_on_its_own_network_is_a_saved_start(self):
        # By option A, W1 part written: saved and started again, its installer
        # raises its own network, where a run begun anew finds it.
        self.assertIn("stopped-user2", suite.STOPPED)
        self.assertNotIn("stopped-user2", suite.LIVE)
        self.assertEqual(suite.PREP["stopped-user2"][0][0], "unprobed")
        self.assertEqual(suite.chain_routes("stopped-user2"), ["stopped-user2>sonoff"])
        self.assertEqual(suite.needed_starts([{"route": "stopped-user2>sonoff"}]), {"stopped-user2": "prep"})

    def test_a_stopped_run_is_never_walked_nor_its_journal_kept(self):
        # Its route's journal is the whole run's, kept by the start that runs it whole.
        for start in suite.STOPPED:
            with self.subTest(start):
                self.assertNotIn(f"{suite.PREP[start][0][0]}>tasmota", suite.chain_routes(start))
                self.assertIn(f"{start}>sonoff", suite.chain_routes(start))

    def test_a_write_cut_from_a_fresh_device_needs_the_start_whose_prep_walks_its_route(self):
        # Its write table held to its route's journal (start_problem), though it begins from no saved start.
        for sc in writes_of():
            with self.subTest(sc["route"]):
                self.assertIn(suite.walked_by(sc["route"]), suite.needed_starts([sc]))
        self.assertEqual(suite.needed_starts(writes_of("unprobed>esphome")), {"esphome": "prep"})
        self.assertEqual(suite.needed_starts([{"route": "unprobed>esphome"}]), {})

    def test_prep_runs_every_route_with_no_fault_once(self):
        ran = [route for start in suite.PREP for route in suite.chain_routes(start)]
        self.assertEqual(sorted(ran), sorted(suite.ROUTE_WRITES))

    def test_a_fresh_start_is_its_test_flash_built_so(self):
        instance = suite.Instance(4)
        self.assertEqual(instance.env[suite.CHIP_SETTING], str(suite.CHIP))
        for start, options in suite.FRESH.items():
            with self.subTest(start), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(check.public_dump, "fetched", side_effect=lambda f: b"x"):
                instance.state = Path(tmp) / "state-4"
                with mock.patch.object(instance, "stop"), mock.patch.object(instance, "sh") as sh:
                    instance.reset(start)
                self.assertEqual(sh.call_args.args, ("flash", *options))
        with self.assertRaises(ValueError):
            instance.reset("openbeken")

    def test_an_earlier_app_named_is_built_into_each_fresh_start_but_one_on_user2(self):
        # A start on user2 is the device after Sonoff's own update to its release.
        instance = suite.Instance(4)
        for start, options in suite.FRESH.items():
            with self.subTest(start), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.dict("os.environ", {check.STOCK_APP_SETTING: "/apps/earlier.bin"}), \
                    mock.patch.object(check.public_dump, "fetched", side_effect=lambda f: b"x"):
                instance.state = Path(tmp) / "state-4"
                with mock.patch.object(instance, "stop"), mock.patch.object(instance, "sh") as sh:
                    instance.reset(start)
                app = () if "--user2" in options else ("--app", "/apps/earlier.bin")
                self.assertEqual(sh.call_args.args, ("flash", *options, *app))

    def test_a_start_of_the_suites_own_is_waited_for_on_the_firmware_it_runs(self):
        # Seen: `unprobed` and `sonoff2` waited for as answering on port 80, as a
        # converted device is, and NOT-READY though online at the stub.
        instance = suite.Instance(4)
        for start, firmware in (("unprobed", "sonoff"), ("sonoff2", "sonoff"), ("tasmota2", "tasmota"),
                                ("sonoff", "sonoff"), *((start, "installer") for start in suite.STOPPED)):
            with self.subTest(start), mock.patch.object(check.Instance, "start", return_value=True) as started:
                instance.start(start)
            self.assertEqual(started.call_args.args[0], firmware)

    def test_only_the_runs_from_the_installer_on_its_own_network_name_the_device(self):
        # A run unattended carries on from there (stopped-user2) only so
        # (source.installer_on_its_network); every other runs as a person's
        # usually does, naming none - and one there too, which must stop.
        full = suite.scenarios()
        self.assertEqual({suite.start_of(sc["route"]) for sc in full if sc.get("named")} - suite.NAMED_STARTS,
                         set())
        # Each of a named start's would be named: stopped-user2 has none but UNNAMED_ROUTE's, its writes
        # cut on another route, so a start with scenarios stands in.
        with mock.patch.object(suite, "NAMED_STARTS", {"stopped-user1"}):
            named = [sc for sc in suite.scenarios() if sc.get("named")]
        self.assertTrue(named)
        self.assertEqual({suite.start_of(sc["route"]) for sc in named}, {"stopped-user1"})
        unnamed = [sc for sc in full if sc["fault"] == runner.UNNAMED]
        self.assertEqual([(sc["route"], sc.get("named")) for sc in unnamed], [(suite.UNNAMED_ROUTE, None)])
        self.assertIn(suite.start_of(suite.UNNAMED_ROUTE), suite.NAMED_STARTS)
        self.assertFalse([sc for sc in full if not sc.get("named") and sc["fault"] != runner.UNNAMED
                          and suite.start_of(sc["route"]) in suite.NAMED_STARTS])
        self.assertNotIn("tool", vars(suite.Instance))   # the runner's own, as the Beken engine's

    def test_a_saved_start_is_copied_and_its_runs_are_not_the_scenarios(self):
        instance = suite.Instance(4)
        with tempfile.TemporaryDirectory() as tmp:
            saved = Path(tmp, "saved")
            (saved / "work/captures/devices/x/runs/1").mkdir(parents=True)
            (saved / "work/captures/devices/x/runs/1/run.log").write_text("ran", encoding="utf-8")
            (saved / "flash.bin").write_bytes(b"\xff")
            instance.state = Path(tmp) / "state-4"
            with mock.patch.object(suite, "saved", return_value=saved), mock.patch.object(instance, "stop"), \
                    mock.patch.object(instance, "sh") as sh:
                instance.reset("tasmota")
            sh.assert_not_called()
            self.assertEqual((instance.state / "flash.bin").read_bytes(), b"\xff")
            self.assertEqual(instance.runs(), [])

    def test_what_a_saved_start_keeps_and_leaves_out(self):
        self.assertEqual(suite.keep_for_saving("/state", ["flash.bin", "serial.log", "flash.journal", "power",
                                                          "stub-update", "work", "control-port"]),
                         ["serial.log", "flash.journal", "power", "control-port"])
        self.assertEqual(suite.keep_for_saving("/state/work", ["captures", "tools"]), ["tools"])

    def test_a_stopped_run_is_stopped_at_its_point_or_prep_says_where_it_never_came(self):
        instance, run = mock.Mock(computer="computer-4"), mock.Mock()
        marks = suite.STOPPED["stopped-high"]
        for reached in ("reached", "missed"):
            with self.subTest(reached), mock.patch.object(runner, "at_point", return_value=reached) as watched, \
                    mock.patch.object(suite.emulator_harness, "answered") as docker:
                if reached == "reached":
                    suite.stop_at(instance, run, marks, Path("prep.log"))
                else:
                    with self.assertRaisesRegex(SystemExit, r"never reached event done \(step L1\), where it is stopped"):
                        suite.stop_at(instance, run, marks, Path("prep.log"))
            self.assertEqual(watched.call_args.args[1], marks)
            docker.assert_called_once_with("kill", "computer-4")   # killed either way: no run lives on

    def test_each_prep_run_has_a_person_at_the_computer(self):
        # The way back from stopped-user2 begins on the installer's own network,
        # and asks this computer to join it: seen, with no one to, it waited 15 minutes.
        helping = []

        class Person:
            def __init__(self, instance, notes, log):
                self.done, self.say = mock.Mock(), mock.Mock()
                self.silence = mock.Mock(helping=lambda *args, **kwargs: helped())

        @contextlib.contextmanager
        def helped():
            helping.append(True)
            yield
            helping.pop()

        runs = []
        with tempfile.TemporaryDirectory() as tmp:
            instance = mock.MagicMock(stops=never_stopped(), state=Path(tmp))
            Path(tmp, "flash.journal").write_text("", encoding="utf-8")
            instance.all_runs.return_value = []
            instance.tool.side_effect = lambda target, log, new, named: runs.append(
                (target, bool(helping), named)) or mock.Mock()
            with mock.patch.object(suite, "Instance", return_value=instance), \
                    mock.patch.object(suite, "OUT", Path(tmp, "suite")), \
                    mock.patch.object(suite.emulator_cap, "take", return_value=[4]), \
                    mock.patch.object(runner, "making_lock", return_value=contextlib.nullcontext()), \
                    mock.patch.object(runner, "Person", Person), \
                    mock.patch.object(runner, "converted", return_value=True), \
                    mock.patch.object(runner, "save"), mock.patch.object(suite, "stop_at"), \
                    mock.patch.object(suite, "walk", return_value=[]), mock.patch.object(suite.time, "sleep"), \
                    mock.patch("builtins.print"):
                suite.prep(4, slot=lambda *_: contextlib.nullcontext(), crew=mock.MagicMock(), only={"stopped-user2"})
        # The run from the installer on its own network names the device; the one that left it there, none.
        self.assertEqual(runs, [("tasmota", True, False), ("sonoff", True, True)])

    def test_the_installer_is_ready_on_its_own_network_too_since_it_last_started(self):
        # By option A, W1 wrote over the Sonoff firmware whose settings gave it the Wi-Fi.
        instance = suite.Instance(4)
        with tempfile.TemporaryDirectory() as tmp:
            instance.state = Path(tmp)
            (instance.state / "serial.log").write_bytes(b"I (1) AP ready: ITEAD-made-up\n")
            instance.serial_from = suite.serial_size(instance)
            with mock.patch.object(instance, "answering", return_value=False), \
                    mock.patch.object(suite.time, "sleep"), mock.patch.object(suite.time, "monotonic",
                                                                         side_effect=[0, 0, 1, 1, 9]):
                self.assertFalse(instance.ready("installer", wait=5), "an earlier start's network is none of this one's")
            with (instance.state / "serial.log").open("ab") as serial:
                serial.write(b"I (2) AP ready: ITEAD-made-up\n")
            with mock.patch.object(instance, "answering", return_value=False), mock.patch.object(suite.time, "sleep"):
                self.assertTrue(instance.ready("installer", wait=5))

    def test_a_live_start_is_made_from_its_saved_one_by_a_run_whose_restart_at_w1_is_never_sent(self):
        instance = suite.Instance(4)
        run = mock.Mock()
        with mock.patch.object(check.Instance, "start", return_value=True) as started, \
                mock.patch.object(instance, "tool", return_value=run) as tool, \
                mock.patch.object(runner, "at_point", return_value="reached") as watched, \
                mock.patch.object(suite.emulator_harness, "answered") as docker, \
                mock.patch.object(instance, "all_runs", return_value=[Path("x/runs/1/run.log")]):
            self.assertTrue(instance.start("written-high"))
        self.assertEqual(started.call_args.args[0], "installer")
        self.assertEqual(tool.call_args.args[0], "tasmota")
        # Begun anew, found as any run finds it, wherever the device is now.
        self.assertEqual(tool.call_args.kwargs, {"new": True, "more": ("--simulate-lost-restart", "W1")})
        self.assertEqual(watched.call_args.args[1], suite.MADE_LIVE)
        docker.assert_called_once_with("kill", instance.computer)
        self.assertEqual(instance.before, {fault_verdicts.filed_as(Path("x/runs/1/run.log"))}, "none of the scenario's")
        with mock.patch.object(check.Instance, "start", return_value=True), \
                mock.patch.object(instance, "tool", return_value=run), \
                mock.patch.object(runner, "at_point", return_value="missed"), \
                mock.patch.object(suite.emulator_harness, "answered"), mock.patch.object(instance, "all_runs",
                                                                                         return_value=[]):
            self.assertFalse(instance.start("written-user2"))

    def test_a_live_start_from_a_fresh_device_is_reset_to_it(self):
        instance = suite.Instance(4)
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(check, "fresh_flash") as built, \
                mock.patch.object(instance, "stop"):
            instance.state = Path(tmp) / "state-4"
            instance.reset("written-user2")
        self.assertEqual(built.call_args.args[1], suite.FRESH["unprobed"])

    def test_its_recipe_names_what_it_was_made_with(self):
        for start in ("stopped2-user1", "stopped2-high", "stopped2-user2"):
            self.assertEqual(suite.recipe_of(start)["slot"], "user2", start)
        self.assertEqual(suite.recipe_of("stopped-high")["slot"], "user1")
        recipe = suite.recipe_of("tasmota2")
        self.assertEqual(recipe["slot"], "user2")
        self.assertEqual(recipe["tasmota"], routes.published_version(kinds.SONOFF_S20, "tasmota"))
        self.assertEqual(suite.recipe_of("tasmota")["slot"], "user1")

    def test_a_start_made_before_a_rebuild_under_the_same_version_is_stale(self):
        links = suite.tasmota.CHIP.pin("bridge")["files"]
        self.assertLessEqual({images.USER1, images.USER2, images.HIGH}, links.keys())
        rebuilt = [(pin, name) for name, pin in links.items()]
        rebuilt.append((suite.espressif_images.image_pin(suite.STATS_DEVICE), "ESPHome"))
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "SAVED", Path(tmp)), \
                mock.patch.object(suite, "walk_problem", return_value=None):
            for start in ("tasmota", "esphome", "stopped-high"):
                folder = suite.saved(start)
                folder.mkdir(parents=True)
                suite.saved_starts.write_recipe(folder, suite.recipe_of(start))
                self.assertIsNone(suite.start_problem(start))
                for pin, name in rebuilt:
                    with self.subTest(start=start, rebuilt=name), mock.patch.dict(pin, sha256="0" * 64):
                        self.assertIn("other firmware", suite.start_problem(start))
                self.assertIsNone(suite.start_problem(start))


class PrepTests(unittest.TestCase):
    """prep: each chain of PREP on an instance of its own, side by side."""

    def prep(self, count, only=None, fails=(), stops=()):
        """prep(81, count) with every run stood in for, each run's device on an instance of its own: the
        (instance, chain's first start) of each tool run, and what prep raised (None); the emulator of a
        device fresh as one of `stops` stopping by itself as it runs."""
        lock, ran, live = threading.Lock(), [], {}
        most, pause = [0], time.sleep   # time.sleep itself is stood in for below
        self.taken = []
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)

        def instance(n, crew):
            made = mock.MagicMock(n=n, stops=never_stopped(), state=Path(tmp.name, f"state-{n}"))
            made.state.mkdir(exist_ok=True)
            (made.state / "flash.journal").write_text("", encoding="utf-8")
            made.all_runs.return_value = []

            def reset(start):
                made.fresh = start
            made.reset.side_effect = reset
            made.start.side_effect = lambda start: start not in fails

            def tool(target, log, new, named):
                if made.fresh in stops:
                    made.stops = mock.Mock(look=lambda: [STOPPED_WHY])
                with lock:
                    live[n] = True
                    most[0] = max(most[0], len(live))
                    ran.append((n, made.fresh, target))
                pause(0.02)
                with lock:
                    live.pop(n)
                return mock.Mock()
            made.tool.side_effect = tool
            return made
        raised = None
        with mock.patch.object(suite, "Instance", side_effect=instance), \
                mock.patch.object(suite, "OUT", Path(tmp.name, "suite")), \
                mock.patch.object(suite.emulator_cap, "take",
                                  side_effect=lambda family, first, count: self.taken.append(count)
                                  or range(first, first + count)), \
                mock.patch.object(runner, "making_lock", return_value=contextlib.nullcontext()), \
                mock.patch.object(runner, "Person"), mock.patch.object(runner, "converted", return_value=True), \
                mock.patch.object(runner, "save"), mock.patch.object(suite, "stop_at"), \
                mock.patch.object(suite, "walk", return_value=[]), mock.patch.object(suite.time, "sleep"), \
                mock.patch("builtins.print"), mock.patch.object(suite.saved_starts, "say"):
            try:
                suite.prep(81, slot=lambda *_: contextlib.nullcontext(), crew=mock.Mock(guard=contextlib.nullcontext),
                           only=only, count=count)
            except SystemExit as exc:
                raised = exc
        return ran, most[0], raised

    def test_each_chain_runs_on_an_instance_of_its_own_as_many_at_once_as_it_is_given(self):
        ran, most, raised = self.prep(4)
        self.assertIsNone(raised)
        self.assertEqual({n for n, _, _ in ran}, {81, 82, 83, 84})
        self.assertGreater(most, 1)
        self.assertLessEqual(most, 4)
        # Every chain, each once: the runs of PREP, whichever instance took them.
        self.assertEqual(sorted((fresh, target) for _, fresh, target in ran),
                         sorted((fresh, target) for start in suite.PREP for fresh, steps in suite.PREP[start]
                                for target, _ in steps))

    def test_a_live_starts_chain_waits_for_the_chain_that_saves_the_start_it_is_made_from(self):
        chains = {name: after for name, _, _, after in suite.prep_chains()}
        self.assertEqual(chains["stopped-high: written-high>sonoff"], ("stopped-high: sonoff>tasmota>sonoff",))
        self.assertEqual({name for name, after in chains.items() if after}, {"stopped-high: written-high>sonoff"})
        self.assertEqual(len(chains), suite.prep_at_once())
        self.assertEqual(set(suite.prep_chains({"stopped-high"})[1][3]), {"stopped-high: sonoff>tasmota>sonoff"})

    def test_a_chain_that_fails_is_named_and_the_others_are_made(self):
        ran, _, raised = self.prep(3, fails={"sonoff2"})
        self.assertIsNotNone(raised)
        self.assertIn("tasmota2: sonoff2>tasmota>sonoff: the device on sonoff2 did not come online", str(raised))
        self.assertIn("stopped2-user1: sonoff2>tasmota>sonoff: the device on sonoff2", str(raised))
        self.assertIn(("unprobed2", "tasmota"), [(fresh, target) for _, fresh, target in ran], "the others ran")

    def test_a_chain_whose_emulator_stopped_by_itself_fails_naming_why(self):
        _, _, raised = self.prep(3, stops={"sonoff2"})
        for chain, made in (("tasmota2: sonoff2>tasmota>sonoff", "tasmota2"),
                            ("stopped2-user1: sonoff2>tasmota>sonoff", "stopped2-user1")):
            self.assertIn(f"{chain}: the emulator stopped by itself as {made} was made: {STOPPED_WHY}", str(raised))

    def test_only_the_chains_of_the_starts_given_run(self):
        ran, _, raised = self.prep(2, only={"stopped-high"})
        self.assertIsNone(raised)
        self.assertEqual(self.taken, [2])
        self.assertEqual(sorted((fresh, target) for _, fresh, target in ran),
                         [("sonoff", "sonoff"), ("sonoff", "tasmota"), ("written-high", "sonoff")])

    def test_a_share_claims_no_more_instances_than_the_chains_it_runs(self):
        """A `starts --only` share on a machine of many cores: its prep and its `starts` claim one instance a
        chain of the starts asked for, not the suite's every chain, nor the cores."""
        chains = len(suite.prep_chains({"stopped-high"}))
        self.assertLess(chains, 14)
        _, _, raised = self.prep(14, only={"stopped-high"})
        self.assertIsNone(raised)
        self.assertEqual(self.taken, [chains])
        self.assertEqual(suite.prep_at_once({"stopped-high"}), chains)
        self.assertEqual(suite.prep_at_once(), len(suite.prep_chains()))
        with mock.patch.object(suite.emulator_cap, "take", return_value=range(81, 81 + chains)) as take, \
                mock.patch.object(suite.saved_starts, "starts"), mock.patch.object(runner, "needs") as needs, \
                mock.patch.dict(suite.os.environ, {suite.WORKERS: "8"}):
            runner.starts(None, 81, False, False, suite=suite, only=["stopped-high"])
        self.assertEqual(take.call_args.args, (suite.DEVICE.family, 81, chains))
        self.assertEqual(needs.call_args.kwargs["count"], chains)

    def test_the_journals_of_its_routes_go_with_a_start(self):
        self.assertEqual(suite.kept_with("stopped-high"),
                         [suite.journal_of("stopped-high>sonoff"), suite.journal_of("written-high>sonoff")])
        self.assertTrue(all(path.is_relative_to(suite.SAVED.parent) for start in suite.PREP
                            for path in suite.kept_with(start)))

    def test_a_start_made_trusting_another_stub_ca_is_not_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            ca = Path(tmp, "ca.crt")
            with mock.patch.object(suite, "STUB_CA", ca):
                self.assertIsNone(suite.recipe_of("tasmota")["ca"])
                ca.write_text("one CA", encoding="utf-8")
                first = suite.recipe_of("tasmota")
                ca.write_text("another", encoding="utf-8")
                self.assertNotEqual(suite.recipe_of("tasmota"), first)


class GateTests(unittest.TestCase):

    def test_it_declares_the_s20_as_its_wide_gate_device(self):
        self.assertEqual((suite.GATE.family, suite.GATE.wide, suite.GATE.samples), ("esp8266", kinds.SONOFF_S20, ()))
        self.assertEqual(suite.gate_run(kinds.SONOFF_S20), ((), {}))
        other = next(kind for kind in kinds.EVERY if kind.family == "esp8266" and kind is not kinds.SONOFF_S20)
        self.assertEqual(suite.gate_run(other), ((), {suite.DEVICE_SETTING: other.key}))

    def test_its_command_line_is_the_runners_with_its_usage(self):
        for word in ("prep", "starts", "check", "list", "batch", "report", "status", "found", "share"):
            self.assertIn(f"fault_suite.py {word}", suite.__doc__)
        self.assertNotIn("prep-update", suite.__doc__)
        with mock.patch("builtins.print") as printed:
            self.assertEqual(suite.main(["list", "gate", "small"]), 0)
        self.assertTrue(printed.call_args_list)
        with contextlib.redirect_stderr(io.StringIO()), mock.patch("builtins.print"):
            self.assertEqual(suite.main(["list", "openbeken"]), 2)
            self.assertEqual(suite.main(["nothing"]), 2)

    def test_its_main_is_one_call(self):
        source = (ROOT / "tools/espressif/emulator/esp8266/fault_suite.py").read_text(encoding="utf-8")
        self.assertIn("def main(argv: list[str]) -> int:\n    return runner.main(argv, THIS)\n", source)

    def test_its_handshakes_are_noted_and_not_judged(self):
        self.assertFalse(suite.HANDSHAKES_JUDGED)
        self.assertTrue(runner.HANDSHAKES_JUDGED)


class ReportTests(unittest.TestCase):

    def test_each_windows_cuts_are_said_with_the_writes_beside_them(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(suite, "RESULTS", Path(tmp, "results.jsonl")):
            Path(tmp, "results.jsonl").write_text(json.dumps(
                {"id": "sonoff>tasmota:W1tasmota-eboot@erased:deviceoff-5", "verdict": "EXPECTED-BRICK",
                 fault_verdicts.POINTS: True}) + "\n", encoding="utf-8")
            lines = suite.window_report()
        self.assertIn(suite.SECTOR0, lines[0])
        mine = [line for line in lines if "W1tasmota-eboot@erased" in line]
        self.assertTrue(mine and "EXPECTED-BRICK" in mine[0], lines)
        self.assertTrue([line for line in lines if "beside it" in line and "tasmota_head" in line])

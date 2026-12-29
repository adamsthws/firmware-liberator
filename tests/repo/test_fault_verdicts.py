"""What both fault suites judge a run by beyond its steps: the report's
end-of-run checks, and the readout a readout keeps."""

import contextlib
import dataclasses
import hashlib
import io
import json
import os
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock
from pathlib import Path

from tests.repo.emulator_fakes import containers
from tools.autoflash import kinds, names as device_names, output, prompts, readout, report, report_upload, routes
from tools.autoflash.state import RunState
from tools.ewelink.offered_firmware import Offered
from tools.ewelink.stub_cloud import handshake_log
from tools.repo import emulator_harness, fault_verdicts
from tools.repo.emulator_harness import GONE


def run_log(*lines, before=""):
    """A run log as the tool writes one: each line with its time first."""
    return before + "".join(f"[10:00:0{n}] {line}\n" for n, line in
                            enumerate(["=== run started, tool version 2.3.0 ===", *lines, "=== run ended ==="]))


class EndChecksTests(unittest.TestCase):
    def test_a_relay_that_switched_passes_on_every_firmware(self):
        log = run_log("    Relay: Switches (meter confirms)", "    Checks passed: True")
        for firmware in ("tasmota", "esphome", "openbeken", "sonoff"):
            self.assertIsNone(fault_verdicts.checks_problem(log, firmware), firmware)

    def test_checks_that_failed_say_what_the_relay_check_said(self):
        # As every Espressif run back to Sonoff's firmware ended before 83c517d:
        # the relay asked through eWeLink before the device was there.
        log = run_log("    Relay: Could not be checked", "    Device model:   S60TPG", "    Checks passed: False")
        self.assertEqual(fault_verdicts.checks_problem(log, "sonoff"),
                         "Checks passed: False; Relay: Could not be checked")

    def test_checks_never_run_fail_only_where_the_emulator_can_run_them(self):
        log = run_log("    Checks passed: Not run")
        self.assertIsNone(fault_verdicts.checks_problem(log, "sonoff"))   # no eWeLink device id kept
        # Never tried, so its meter was never read: no demand of it to fail.
        unread = run_log("    Relay: not checked", "    Power meter: not checked", "    Checks passed: Not run")
        for demand in (fault_verdicts.CONFIRMS, fault_verdicts.READS):
            self.assertIsNone(fault_verdicts.checks_problem(unread, "sonoff", demand), demand)
        for firmware in ("tasmota", "esphome", "openbeken"):
            self.assertEqual(fault_verdicts.checks_problem(log, firmware),
                             "Checks passed: Not run; Relay: not said", firmware)

    def test_a_metered_device_needs_its_meter_to_confirm_the_switch(self):
        """Each family's emulated board measures a load while the relay is on
        (tools/espressif/emulator/board.py, tools/beken/emulator/board.py)."""
        unchanged = run_log("    Relay: Switches (meter unchanged)", "    Power meter: No readings",
                            "    Checks passed: True")
        for firmware in ("tasmota", "esphome", "openbeken"):
            self.assertIsNone(fault_verdicts.checks_problem(unchanged, firmware), firmware)
            self.assertEqual(fault_verdicts.checks_problem(unchanged, firmware, fault_verdicts.CONFIRMS),
                             "the meter did not confirm the switch; Relay: Switches (meter unchanged); "
                             "Power meter: No readings")
        confirms = run_log("    Relay: Switches (meter confirms)", "    Checks passed: True")
        self.assertIsNone(fault_verdicts.checks_problem(confirms, "openbeken", fault_verdicts.CONFIRMS))
        # Back on Sonoff's firmware the relay is switched, and the meter read, through
        # eWeLink: held to the switch as on the others.
        self.assertIsNone(fault_verdicts.checks_problem(confirms, "sonoff", fault_verdicts.CONFIRMS))
        self.assertEqual(fault_verdicts.checks_problem(unchanged, "sonoff", fault_verdicts.CONFIRMS),
                         "the meter did not confirm the switch; Relay: Switches (meter unchanged); "
                         "Power meter: No readings")

    def test_a_device_that_drives_a_motor_is_not_switched_so_its_meter_shows_no_switch(self):
        # report.check_motor: over and back, the motor would run both ways.
        motor = run_log("    Relay: Motor mode", "    Power meter: Not checked", "    Checks passed: True")
        for firmware in ("tasmota", "esphome"):
            self.assertIsNone(fault_verdicts.checks_problem(motor, firmware, fault_verdicts.CONFIRMS), firmware)
        free = run_log("    Relay: Not set up for its motor", "    Power meter: Not checked",
                       "    Checks passed: Fail")
        self.assertEqual(fault_verdicts.checks_problem(free, "tasmota", fault_verdicts.CONFIRMS),
                         "Checks passed: Fail; Relay: Not set up for its motor")

    def test_a_clamp_needs_readings_though_they_cannot_confirm_the_switch(self):
        def log(meter):
            return run_log("    Relay: Switches (meter unchanged)", f"    Power meter: {meter}", "    Checks passed: Pass")
        read = log("On: 230 V, 100 W; off: 230 V, 100 W")
        self.assertIsNone(fault_verdicts.checks_problem(read, "esphome", fault_verdicts.READS))
        for unread in ("No readings", "On: no reading; off: 230 V, 100 W", "Could not be checked"):
            self.assertEqual(fault_verdicts.checks_problem(log(unread), "tasmota", fault_verdicts.READS),
                             f"the meter had no readings; Relay: Switches (meter unchanged); Power meter: {unread}")
        self.assertEqual(fault_verdicts.checks_problem(run_log("    Relay: Switches", "    Checks passed: Pass"),
                                                       "tasmota", fault_verdicts.READS),
                         "the meter had no readings; Relay: Switches; Power meter: not said")

    def test_tasmota_missing_its_cse7761_is_named_as_the_emulator_miss_it_is(self):
        """tools/espressif/emulator/README.md#when-tasmota-misses-the-cse7761"""
        boot = "00:00:00.737 NRG: Init driver 19\n00:00:01.100 WIF: Connecting\n"
        found = boot + "00:00:04.651 C61: CSE7761 found\n"
        missed = fault_verdicts.CSE7761_MISSED
        self.assertEqual(fault_verdicts.known_miss(kinds.SONOFF_DUALR3, "tasmota", boot), missed)
        self.assertEqual(fault_verdicts.known_miss(kinds.SONOFF_POWCT, "tasmota", boot), missed)  # its own CSE7761
        self.assertEqual(fault_verdicts.known_miss(kinds.SONOFF_DUALR3, "tasmota", found + boot), missed)  # last boot
        self.assertIsNone(fault_verdicts.known_miss(kinds.SONOFF_DUALR3, "tasmota", found))
        self.assertIsNone(fault_verdicts.known_miss(kinds.SONOFF_DUALR3, "tasmota", ""))
        self.assertIsNone(fault_verdicts.known_miss(kinds.SONOFF_DUALR3, "esphome", boot))
        self.assertIsNone(fault_verdicts.known_miss(kinds.SONOFF_S60, "tasmota", boot))  # a CSE7766
        self.assertIsNone(fault_verdicts.known_miss(kinds.SONOFF_TH_ELITE, "tasmota", boot))  # no meter
        self.assertIsNone(fault_verdicts.known_miss(kinds.SONOFF_S61, "tasmota", boot))  # a Beken
        self.assertIsNone(fault_verdicts.known_miss(None, "tasmota", boot))

        unchanged = run_log("    Relay: Switches (meter unchanged)", "    Power meter: No readings",
                            "    Checks passed: Pass")
        self.assertEqual(fault_verdicts.checks_problem(unchanged, "tasmota", fault_verdicts.CONFIRMS, miss=missed),
                         "the meter did not confirm the switch; Relay: Switches (meter unchanged); "
                         f"Power meter: No readings\n    {missed}")
        # Said only beside the meter's failure: any other reads as it did.
        confirms = run_log("    Relay: Switches (meter confirms)", "    Checks passed: Pass")
        self.assertIsNone(fault_verdicts.checks_problem(confirms, "tasmota", fault_verdicts.CONFIRMS, miss=missed))
        failed = run_log("    Relay: Did not switch", "    Checks passed: Fail")
        self.assertEqual(fault_verdicts.checks_problem(failed, "tasmota", fault_verdicts.CONFIRMS, miss=missed),
                         "Checks passed: Fail; Relay: Did not switch")

    def test_a_meter_the_emulator_cannot_be_is_asked_nothing_of_on_any_firmware(self):
        # An ESP8266's, whichever its kind: here the S20's, given one.
        metered = dataclasses.replace(kinds.SONOFF_S20, has_meter=True)
        for firmware in ("tasmota", "esphome", "sonoff"):
            self.assertIsNone(fault_verdicts.meter_demand(metered, firmware))
        self.assertEqual({kind.family for kind in kinds.EVERY if not fault_verdicts.meter_emulated(kind)}, {"esp8266"})

    def test_each_kind_with_a_meter_is_held_to_it(self):
        for kind in kinds.EVERY:
            demand = fault_verdicts.meter_demand(kind, "esphome")
            if not kind.has_meter or not fault_verdicts.meter_emulated(kind):
                self.assertIsNone(demand, kind.key)
            elif kind is kinds.SONOFF_POWCT:   # its clamp is not behind its relay
                self.assertEqual(demand, fault_verdicts.READS)
            else:
                self.assertEqual(demand, fault_verdicts.CONFIRMS, kind.key)
        self.assertIsNone(fault_verdicts.meter_demand(None, "esphome"))

    def test_the_meter_back_on_sonoffs_firmware_is_left_out_only_for_the_kinds_listed(self):
        """SONOFF_METER_LEFT_OUT: the Dual R3 alone."""
        self.assertEqual(fault_verdicts.meter_demand(kinds.SONOFF_S61, "sonoff"), fault_verdicts.CONFIRMS)
        self.assertEqual(fault_verdicts.meter_demand(kinds.SONOFF_S60, "sonoff"), fault_verdicts.CONFIRMS)
        # The Dual R3's Sonoff firmware refuses to be asked for its readings.
        self.assertIsNone(fault_verdicts.meter_demand(kinds.SONOFF_DUALR3, "sonoff"))
        self.assertEqual(fault_verdicts.meter_demand(kinds.SONOFF_DUALR3, "esphome"), fault_verdicts.CONFIRMS)
        # The other meters are held to their demand.
        self.assertEqual(fault_verdicts.meter_demand(kinds.SONOFF_POW_ELITE, "sonoff"), fault_verdicts.CONFIRMS)
        self.assertEqual(fault_verdicts.meter_demand(kinds.SONOFF_POWCT, "sonoff"), fault_verdicts.READS)
        self.assertEqual(fault_verdicts.meter_demand(kinds.SONOFF_S60, "tasmota"), fault_verdicts.CONFIRMS)
        self.assertEqual(fault_verdicts.meter_demand(kinds.SONOFF_POWCT, "esphome"), fault_verdicts.READS)

    def test_a_run_that_kept_its_checks_is_judged_by_them_not_its_words(self):
        reported = run_log("    Relay: Switches (meter confirms)", "    Checks passed: Pass",
                           "    Result: Converted")
        def outcome(answer, relay="switches (meter confirms)", confirms=True, **more):
            return {"result": "converted", "checks": {"answer": answer, "relay": relay, "meter_confirms": confirms,
                                                      **more}}
        self.assertEqual(fault_verdicts.checks_problem(reported, "esphome", outcome=outcome("failed", "did not switch")),
                         "Checks passed: Fail; Relay: did not switch")
        self.assertIsNone(fault_verdicts.checks_problem(reported, "sonoff", fault_verdicts.CONFIRMS,
                                                        outcome=outcome("not-run", None, None)),
                          "back on Sonoff's with no device id kept, as by the words, its meter never read")
        self.assertEqual(fault_verdicts.checks_problem(reported, "openbeken", fault_verdicts.CONFIRMS,
                                                       outcome=outcome("passed", "switches (meter unchanged)", False,
                                                                       meter="no readings")),
                         "the meter did not confirm the switch; Relay: switches (meter unchanged); "
                         "Power meter: no readings")
        self.assertIsNone(fault_verdicts.checks_problem(reported, "openbeken", fault_verdicts.CONFIRMS,
                                                        outcome=outcome("passed")))
        # The meter's line from the outcome where the run kept one, from its words where it kept none.
        unread = outcome("passed", "switches (meter unchanged)", False, meter="no readings")
        self.assertEqual(fault_verdicts.checks_problem(reported, "esphome", fault_verdicts.READS, outcome=unread),
                         "the meter had no readings; Relay: switches (meter unchanged); Power meter: no readings")
        read = run_log("    Relay: Switches (meter unchanged)", "    Power meter: On: 230 V, 100 W; off: 230 V, 100 W",
                       "    Checks passed: Pass", "    Result: Converted")
        self.assertIsNone(fault_verdicts.checks_problem(read, "esphome", fault_verdicts.READS,
                                                        outcome=outcome("passed", "switches (meter unchanged)", False)))
        # A run that made no report wrote no outcome of its own: an earlier one's is not it.
        self.assertIsNone(fault_verdicts.checks_problem(run_log("    Stage 9 - Checking ESPHome"), "esphome",
                                                        outcome=outcome("failed")))

    def test_only_the_last_run_counts(self):
        earlier = run_log("    Relay: Did not switch", "    Checks passed: False")
        self.assertIsNone(fault_verdicts.checks_problem(
            run_log("    Checks passed: True", before=earlier), "tasmota"))
        self.assertIsNotNone(fault_verdicts.checks_problem(
            run_log("    Checks passed: False", before=run_log("    Checks passed: True")), "tasmota"))

    def test_the_report_is_read_as_the_tool_lays_it_out(self):
        fields = [("Result", "Converted"), ("Device Wi-Fi signal", "-60 dBm"), ("Checks passed", "False")]
        log = run_log("    Relay: Did not switch", *report.report_screen(fields))
        self.assertEqual(fault_verdicts.checks_problem(log, "tasmota"), "Checks passed: False; Relay: Did not switch")

    def test_a_run_with_no_report_has_nothing_to_judge(self):
        self.assertIsNone(fault_verdicts.checks_problem(run_log("Nothing to convert."), "tasmota"))
        self.assertIsNone(fault_verdicts.checks_problem("", "tasmota"))


FLASH = b"\xff" * fault_verdicts.WHOLE_FLASH["beken"]
OFFERED = [Offered("user1.bin", "1.2.0", b"stock app")]


def kept(family, flash=None, files=None, updates=OFFERED, matches=True, **manifest):
    """A readout.tar as the tool packs one (readout.package) for `family`,
    of its whole flash unless `flash` is given; `matches`, an ESP32's or an
    ESP8266's read checked against the device's own hash (a Beken's, None)."""
    layout = manifest.setdefault("layout", "esp8266-1m" if family == "esp8266" else None)
    flash = b"\xff" * fault_verdicts.whole_flash(family, layout) if flash is None else flash
    whole = {"espressif": {"flash.bin": flash, "efuse.bin": b"efuse", "info.txt": b"info", "report.json": b"{}"},
             "beken": {"flash.bin": flash, "info.txt": b"{}"},
             "esp8266": {"flash.bin": flash, "info.txt": b"{}"}}[family]
    flash_entry = {"size": len(flash), "sha256": "ab", "matches_device": matches if family != "beken" else None}
    return readout.package({"format": 1, "read": True, "flash": flash_entry, **manifest},
                           whole if files is None else files, updates)


def stub_log(*lines):
    """A stub's log as stub_server.log writes it: each line its time first."""
    return "".join(f"10:00:0{n}.000 {line}\n" for n, line in enumerate(lines))


class HandshakeTests(unittest.TestCase):
    DEVICE, COMPUTER = "192.168.60.50", "192.168.60.20"

    def said(self, peer, seconds, clock="device", ended=False):
        text = handshake_log.HANDSHAKE_ENDED if ended else handshake_log.HANDSHAKE
        return f"{peer}:4{len(peer)} " + text.format(seconds=seconds, clock=clock)

    def test_the_devices_are_those_from_the_address_that_asked_its_dispatch(self):
        log = stub_log(f"{self.DEVICE}:1025 -> GET /dispatch/device HTTP/1.1",
                       self.said(self.DEVICE, 8.7), self.said(self.COMPUTER, 0.0),
                       self.said(self.DEVICE, 9.1), self.said(self.DEVICE, 30.0, "wall", ended=True))
        self.assertEqual(fault_verdicts.handshakes(log), {"finished": 2, "ended": 1, "clock": "wall",
                                                          "shortest": 8.7, "longest": 9.1, "wall": 1})
        self.assertIsNone(fault_verdicts.handshakes(stub_log(self.said(self.COMPUTER, 0.1))), "the tool's alone")
        # An ESP8266 POSTs its dispatch, over TLS: its first handshake is before it.
        log = stub_log(self.said(self.DEVICE, 0.3), f"{self.DEVICE}:1025 -> POST /dispatch/device HTTP/1.1")
        self.assertEqual(fault_verdicts.handshakes(log)["shortest"], 0.3)
        self.assertIsNone(fault_verdicts.handshakes(""))

    def test_its_quickest_finished_handshake_is_judged_against_the_firmwares_20_s(self):
        def margin(*seconds, ended=()):
            log = stub_log(f"{self.DEVICE}:1025 -> POST /dispatch/device HTTP/1.1",
                           *(self.said(self.DEVICE, s) for s in seconds),
                           *(self.said(self.DEVICE, s, ended=True) for s in ended))
            return fault_verdicts.handshake_margin(fault_verdicts.handshakes(log))
        self.assertEqual(margin(8.7, 18.0), (None, None), "an outage slowed one")
        self.assertEqual(margin(12.0), (None, None))
        warning, failure = margin(12.1)
        self.assertIsNone(failure)
        self.assertIn("12.1 s of the device's time", warning)
        self.assertEqual(margin(16.0)[1], None)
        warning, failure = margin(16.1, 18.7)
        self.assertIsNone(warning)
        self.assertIn("16.1 s", failure)
        self.assertEqual(margin(ended=(12.9,)), (None, None), "short of the line: the run's own verdict says why")
        self.assertEqual(fault_verdicts.handshake_margin(None), (None, None))
        self.assertTrue(fault_verdicts.HANDSHAKE_WARN < fault_verdicts.HANDSHAKE_FAIL < 20)


    def seen(self, *finished, ended=(), wall=()):
        """handshakes() of a log with these device-timed handshakes finished and
        ended, and these wall-timed (finished) ones."""
        return fault_verdicts.handshakes(stub_log(
            f"{self.DEVICE}:1025 -> POST /dispatch/device HTTP/1.1",
            *(self.said(self.DEVICE, s) for s in finished),
            *(self.said(self.DEVICE, s, ended=True) for s in ended),
            *(self.said(self.DEVICE, s, "wall") for s in wall)))

    def test_an_ended_handshake_past_the_fail_line_is_slow_too(self):
        """Every handshake ending at about 20 s is a CPU too slow, not a device never online."""
        warning, failure = fault_verdicts.handshake_margin(self.seen(ended=(19.8, 20.1)))
        self.assertIsNone(warning)
        self.assertIn("20.1 s", failure)
        self.assertEqual(fault_verdicts.handshake_margin(self.seen(ended=(15.9,))), (None, None), "short of it")
        self.assertIsNotNone(fault_verdicts.handshake_margin(self.seen(ended=(16.0,)))[1])

    def test_a_slow_ended_try_warns_though_a_later_one_finished(self):
        warning, failure = fault_verdicts.handshake_margin(self.seen(8.9, ended=(19.8,)))
        self.assertIsNone(failure)
        self.assertIn("19.8 s", warning)

    def test_only_every_ended_handshake_past_the_line_is_a_cpu_too_slow(self):
        """One ended short of the line shows the CPU kept pace: the slow one
        was something else's, so it warns and never fails."""
        warning, failure = fault_verdicts.handshake_margin(self.seen(ended=(5.0, 20.1)))
        self.assertIsNone(failure)
        self.assertIn("20.1 s", warning)

    def test_a_fault_that_holds_up_the_network_could_have_ended_them(self):
        """A weak or corrupted network, or an outage, stalls a handshake until
        the stub gives up on it: no CPU is blamed, and the notes say why."""
        slow = self.seen(ended=(19.8, 30.0))
        for fault, arg in (("weak", 60), ("corrupt", "once"), ("outage", 30), ("double", "outage-30")):
            stalls = fault_verdicts.network_stall(fault, arg)
            warning, failure = fault_verdicts.handshake_margin(slow, stalls)
            self.assertIsNone(failure, fault)
            self.assertIn("30.0 s", warning)
            self.assertIn(f"the scenario's {stalls}", warning)
        # A power cut starts the device's time again: the stub times that
        # handshake by the wall, so it never stalls a judged one.
        for fault, arg in (("deviceoff", 1), ("double", "deviceoff-1"), ("crash", 1)):
            self.assertIsNone(fault_verdicts.network_stall(fault, arg), fault)
        self.assertIsNotNone(fault_verdicts.handshake_margin(slow, None)[1])

    def test_the_quickest_finished_is_said_in_the_device_time_it_was_judged_by(self):
        warning, failure = fault_verdicts.handshake_margin(self.seen(13.0, wall=(25.0,)))
        self.assertIsNone(failure)
        self.assertIn("13.0 s of the device's time", warning)
        self.assertNotIn("wall", warning)

    def test_a_slow_quickest_and_a_slow_ended_try_are_both_warned_of(self):
        warning, failure = fault_verdicts.handshake_margin(self.seen(13.0, ended=(19.8,)))
        self.assertIsNone(failure)
        self.assertIn("13.0 s", warning)
        self.assertIn("19.8 s", warning)

    def test_wall_timed_handshakes_are_left_out_of_the_verdict(self):
        """A failed status read falls back to the wall's seconds, longer than the device's on a loaded host."""
        seen = self.seen(8.9, wall=(25.0,))
        self.assertEqual((seen["shortest"], seen["longest"], seen["wall"]), (8.9, 8.9, 1))
        self.assertEqual(fault_verdicts.handshake_margin(seen), (None, None))
        only = self.seen(wall=(25.0,))
        self.assertEqual(fault_verdicts.handshake_margin(only), (None, None))
        self.assertIn("1 handshake", fault_verdicts.handshake_wall_note(only))
        self.assertIsNone(fault_verdicts.handshake_wall_note(self.seen(8.9)))
        self.assertIsNone(fault_verdicts.handshake_wall_note(None))


class RunEventsTests(unittest.TestCase):
    """A run followed by its events (output.EVENTS), as both suites follow it."""

    @staticmethod
    def events(*names):
        """Events by name; "switch-now" an ask to switch the device off and on then."""
        return [{"event": "switch", "now": True} if name == "switch-now" else {"event": name} for name in names]

    def test_the_last_runs_events_are_from_its_start(self):
        found = self.events("run", "began", "ended", "run", "began")
        self.assertEqual(fault_verdicts.last_run_events(found), found[3:])
        self.assertEqual(fault_verdicts.last_run_events(found[1:2]), found[1:2])   # its start not kept
        self.assertEqual(fault_verdicts.last_run_events([]), [])

    def test_advice_to_switch_counts_as_the_run_stopped_and_not_asked_for_then(self):
        self.assertTrue(fault_verdicts.advised_to_switch(self.events("run", "began", "switch", "ended")))
        self.assertTrue(fault_verdicts.advised_to_switch(self.events("run", "switch")))   # a readout: no steps
        self.assertFalse(fault_verdicts.advised_to_switch(self.events("run", "switch", "began", "ended")))
        self.assertFalse(fault_verdicts.advised_to_switch(self.events("run", "began", "switch-now")))


class DoubleTests(unittest.TestCase):
    def test_a_double_whose_second_never_came_tried_one_fault(self):
        self.assertTrue(fault_verdicts.one_fault_of_two("double", {}))
        self.assertFalse(fault_verdicts.one_fault_of_two("double", {fault_verdicts.SECOND_CUT: True}))
        self.assertFalse(fault_verdicts.one_fault_of_two("deviceoff", {}))   # one fault is all it is

    def test_each_of_a_doubles_faults_is_its_arg(self):
        self.assertEqual(fault_verdicts.doubled("deviceoff-1"), ("deviceoff", 1))
        self.assertEqual(fault_verdicts.doubled("outage-30"), ("outage", 30))


class SwitchOfferedTests(unittest.TestCase):
    """Where a cancel-switch can convert, by a family's routes' own tables."""

    @staticmethod
    def family(moves, from_installer=True):
        """A routes module: from Sonoff's firmware, to `a` by R0, P1 (its point
        of no return), X1 (the installer's, shared) then A1, A2; to `b` by
        R0, P1, X1 then B1. From the installer each again, where
        `from_installer`; between `a` and `b` M1, a write where `moves`, else
        M0, a stop that writes nothing."""
        def handler(ctx):
            return {}

        def steps_for(firmware, source="sonoff"):
            ahead = {"a": ("A1", "A2"), "b": ("B1",)}[firmware]
            if source == "sonoff":
                return [(name, "", handler) for name in ("R0", "P1", "X1", *ahead)]
            if source == "installer" and from_installer:
                return [(name, "", handler) for name in ("X1", *ahead)]
            if source in ("a", "b"):
                return [("M1" if moves else "M0", "", handler)]
            raise ValueError(f"no route from {source}")
        return SimpleNamespace(steps_for=steps_for, DESTRUCTIVE_STEPS={"P1", "X1", "A1", "A2", "B1", "M1"},
                               POINT_OF_NO_RETURN="P1", FIRMWARES={"a": "A", "b": "B"},
                               OWN_NETWORK_STEPS={handler})

    def offered(self, family, route, steps, **how):
        return [step for step in steps
                if fault_verdicts.switch_offered(family, route, step, {"a": "b", "b": "a"}, **how)]

    def test_with_every_route_built_it_is_offered_at_every_step(self):
        self.assertEqual(self.offered(self.family(moves=True), "sonoff>a", ("P1", "X1", "A1", "A2")),
                         ["P1", "X1", "A1", "A2"])

    def test_with_no_move_only_up_to_the_routes_first_write_of_its_own(self):
        self.assertEqual(self.offered(self.family(moves=False), "sonoff>a", ("P1", "X1", "A1", "A2")),
                         ["P1", "X1", "A1"])
        self.assertEqual(self.offered(self.family(moves=False), "sonoff>b", ("P1", "X1", "B1")), ["P1", "X1", "B1"])

    def test_with_no_route_from_the_installer_only_up_to_the_point_of_no_return(self):
        family = self.family(moves=False, from_installer=False)
        self.assertEqual(self.offered(family, "sonoff>a", ("R0", "P1", "X1", "A1", "A2")), ["R0", "P1"])

    def test_a_suites_start_is_read_as_the_routes_name_it_and_a_target_with_no_other_never(self):
        family = self.family(moves=False, from_installer=False)
        self.assertEqual(self.offered(family, "fresh>a", ("P1", "X1"), source="sonoff"), ["P1"])
        self.assertFalse(fault_verdicts.switch_offered(family, "a>sonoff", "M1", {"a": "b"}))
        # A move's start is the firmware switched to: before the move writes, the device is on it.
        self.assertEqual(self.offered(family, "b>a", ("M0",)), ["M0"])
        # A start or step the routes do not name is offered, as every suite had it.
        self.assertEqual(self.offered(family, "fresh>a", ("P1", "X1")), ["P1", "X1"])
        self.assertEqual(self.offered(family, "sonoff>a", ("P1fb",)), ["P1fb"])

    def test_the_real_families_have_it_where_they_build_the_routes(self):
        from tools.autoflash.routes import beken, esp8266, espressif
        other = {"tasmota": "esphome", "esphome": "tasmota"}
        self.assertTrue(fault_verdicts.switch_offered(espressif, "sonoff>tasmota", "F4", other))
        self.assertTrue(fault_verdicts.switch_offered(espressif, "sonoff>tasmota", "S1", other))
        self.assertTrue(fault_verdicts.switch_offered(beken, "sonoff>openbeken", "N3",
                                                      {"openbeken": "esphome", "esphome": "openbeken"}))
        # On an ESP8266, from the installer to the other firmware up to the
        # route's first write of its own (W1, I1), and no move between
        # Tasmota and ESPHome past it (MOVE_NOT_BUILT).
        self.assertEqual([step for step in ("B2", "N1", "B4", "L1", "W1", "W2", "F4")
                          if fault_verdicts.switch_offered(esp8266, "sonoff>tasmota", step, other)],
                         ["B2", "N1", "B4", "L1", "W1"])
        self.assertEqual([step for step in ("B2", "N1", "B4", "L1", "I1", "I2")
                          if fault_verdicts.switch_offered(esp8266, "sonoff>esphome", step, other)],
                         ["B2", "N1", "B4", "L1", "I1"])
        self.assertFalse(fault_verdicts.switch_offered(esp8266, "tasmota>sonoff", "R1", other))


class SwitchingTests(unittest.TestCase):
    """Both fault suites' person switching the device off and on as a run asks."""

    NOW, READOUT, ADVICE = ({"event": "switch", "now": True}, {"event": "switch", "now": True, "key": True},
                            {"event": "switch"})

    def test_a_conversions_asks_and_a_readouts_are_counted_apart_never_advice_as_it_stops(self):
        self.assertEqual(fault_verdicts.switches_asked([{"event": "run"}, self.NOW, self.READOUT, self.ADVICE, self.NOW]),
                         {"switch_now": 2, "readout_switch": 1})

    def test_each_ask_is_acted_on_once_after_a_persons_moment_history_never(self):
        did, said, notes = [], [], {}
        switching = fault_verdicts.Switching(lambda: did.append("switched"), said.append, notes)
        stop = mock.Mock(is_set=lambda: False)
        switching.there_before("old.log", fault_verdicts.switches_asked([self.NOW]))
        switching.act("old.log", fault_verdicts.switches_asked([self.NOW]), stop)
        self.assertEqual(did, [], "there before the person looked")
        for events in ([self.NOW], [self.NOW], [self.NOW, self.READOUT]):
            switching.act("new.log", fault_verdicts.switches_asked(events), stop)
        self.assertEqual(did, ["switched", "switched"])
        self.assertEqual([call.args for call in stop.wait.call_args_list],
                         [(fault_verdicts.SWITCH_TAKES["switch_now"],), (fault_verdicts.SWITCH_TAKES["readout_switch"],)])
        self.assertEqual(said, ["PERSON: switched the device off and on, as the run said",
                                "PERSON: switched the device off and on, as the readout said"])
        self.assertEqual(notes, {"switched": 2})

    def test_not_done_once_the_scenario_is_over(self):
        did = []
        switching = fault_verdicts.Switching(lambda: did.append("switched"), lambda text: None, {})
        switching.act("run.log", {"switch_now": 1, "readout_switch": 0}, mock.Mock(is_set=lambda: True))
        self.assertEqual(did, [])


class UnexpectedTests(unittest.TestCase):
    def test_an_error_nobody_foresaw_by_its_words_or_its_runs_own_outcome(self):
        said = "[10:00:00] FAILED: something unexpected went wrong: KeyError: 'safeboot'\n"
        self.assertTrue(fault_verdicts.unexpected([said], []))
        self.assertTrue(fault_verdicts.unexpected(["reworded"], [{"stopped": {"step": "K2", "error": "crash"}}]))
        self.assertFalse(fault_verdicts.unexpected(["[10:00:00] FAILED: the delivery stopped part way"],
                                                   [{"stopped": {"step": "J2", "error": "upload-cut"}},
                                                    {"stopped": None}]))


class RunOutcomesTests(unittest.TestCase):
    def test_each_runs_outcome_since_the_scenario_began_oldest_first(self):
        with tempfile.TemporaryDirectory() as tmp:
            captures = Path(tmp)
            for folder, lines in (("devices/12-34-56-ab-cd-ef/runs/20261114-180016",
                                   ['{"at": 50.0, "result": "converted", "stopped": null}',
                                    '{"at": 100.0, "result": "failed", "stopped": {"step": "K2", "error": "network-join"}}',
                                    "not json", '{"at": 300.0, "result": "converted", "stopped": null}']),
                                  ("devices/unidentified/runs/20261114-181000",
                                   ['{"at": 200.0, "result": "crashed", "stopped": {"step": "K2", "error": "crash"}}'])):
                (captures / folder).mkdir(parents=True)
                (captures / folder / report_upload.OUTCOMES).write_text("\n".join(lines) + "\n", encoding="utf-8")
            self.assertEqual([said["result"] for said in fault_verdicts.run_outcomes(captures, since=60.0)],
                             ["failed", "crashed", "converted"], "the saved device's own run, before it, left out")
            self.assertEqual(fault_verdicts.run_outcomes(captures / "none", since=0), [])


class ReadoutTests(unittest.TestCase):
    def test_a_whole_readout_of_each_family_lacks_nothing(self):
        for family in fault_verdicts.READOUT_FILES:
            self.assertEqual(fault_verdicts.readout_problems(kept(family), family), [], family)

    def test_each_file_docs_readouts_lists_must_be_there(self):
        self.assertEqual(fault_verdicts.readout_problems(kept("espressif", files={"flash.bin": FLASH}), "espressif"),
                         ["no efuse.bin.xz", "no info.txt", "no report.json"])
        self.assertEqual(fault_verdicts.readout_problems(kept("beken", updates=()), "beken"),
                         ["no offered firmware"])

    def test_the_whole_flash_read(self):
        part = kept("beken", flash=FLASH[:0x100000])
        self.assertEqual(fault_verdicts.readout_problems(part, "beken"),
                         ["flash.bin is 1,048,576 bytes, the manifest says 1048576: not the whole 4,194,304"])
        for family in ("espressif", "esp8266"):
            for matches in (None, False):
                self.assertEqual(fault_verdicts.readout_problems(kept(family, matches=matches), family),
                                 ["the flash read does not match the device's own hash"], (family, matches))
        # An ESP8266's whole flash is its layout's, 1 MB or 4 MB, and none's where the tool has no such layout.
        self.assertEqual(fault_verdicts.readout_problems(kept("esp8266"), "beken"),
                         ["flash.bin is 1,048,576 bytes, the manifest says 1048576: not the whole 4,194,304"])
        self.assertEqual(fault_verdicts.readout_problems(kept("esp8266", flash=FLASH), "esp8266"),
                         ["flash.bin is 4,194,304 bytes, the manifest says 4194304: not the whole 1,048,576"])
        self.assertEqual(fault_verdicts.readout_problems(kept("esp8266", layout="esp8266-4m"), "esp8266"), [])
        self.assertEqual(fault_verdicts.readout_problems(
            kept("esp8266", flash=FLASH[:0x100000], layout="esp8266-4m"), "esp8266"),
            ["flash.bin is 1,048,576 bytes, the manifest says 1048576: not the whole 4,194,304"])
        self.assertEqual(fault_verdicts.readout_problems(kept("esp8266", flash=FLASH, layout=None), "esp8266"),
                         ["flash.bin is 4,194,304 bytes, the manifest says 4194304: not the whole 0"])

    def test_read_unsent_and_with_no_contact(self):
        self.assertEqual(fault_verdicts.readout_problems(kept("beken", read=False), "beken"),
                         ["the manifest says the memory was not read"])
        self.assertEqual(fault_verdicts.readout_problems(
            readout.package({"format": 1, "read": True, "flash": {"size": len(FLASH)},
                             "contact": {"email": "someone@example.com"}},
                            {"flash.bin": FLASH, "info.txt": b"{}"}, OFFERED),
            "beken"), ["a contact in it, from an unattended run"])

    def test_the_manifest_first_as_the_api_reads_it(self):
        buffer = io.BytesIO()
        with tarfile.open(fileobj=io.BytesIO(kept("beken"))) as tar, tarfile.open(fileobj=buffer, mode="w") as out:
            for member in reversed(tar.getmembers()):
                out.addfile(member, tar.extractfile(member))
        self.assertEqual(fault_verdicts.readout_problems(buffer.getvalue(), "beken"), ["manifest.json is not first"])

    def test_where_the_api_takes_links_the_offered_firmware_is_named_by_link_or_as_held(self):
        for entry in ({"file": None, "version": "1.2.0", "sha256": "a" * 64, "link": "/ota/rom/x/user1.bin"},
                      {"file": None, "version": "1.2.0", "sha256": "a" * 64, "held": True}):
            with self.subTest(entry=entry):
                self.assertEqual(fault_verdicts.readout_problems(kept("espressif", updates=(), offered=[entry]),
                                                                 "espressif"), [])
        self.assertEqual(fault_verdicts.readout_problems(kept("espressif", updates=(), offered=[
            {"file": None, "version": "1.2.0", "sha256": "a" * 64}]), "espressif"), ["no offered firmware"])
        self.assertEqual(fault_verdicts.readout_problems(kept("espressif", offered=[
            {"file": "offered/user2.bin", "version": "1.2.0", "sha256": "a" * 64}]), "espressif"),
            ["offered/user2.bin named, not in it"])

    def test_something_not_a_readout_says_so(self):
        self.assertTrue(fault_verdicts.readout_problems(b"not a tar", "beken")[0].startswith("not a tar"))


class OwnOfferTests(unittest.TestCase):
    """A readout sent after the offer its run sent of the device, the API
    taking links (the attended suite's api_links): judged by the API's own
    answers and store (own_offer_problems)."""

    FILE = b"the stub's offered file"
    SHA = hashlib.sha256(FILE).hexdigest()
    ASKED = '2026-11-18T10:00:00.000Z POST /v1/offers 101 -> 200 {"send":"links","offers":[]}'
    TAKEN = '2026-11-18T10:00:02.000Z POST /v1/offers 455 -> 200 {"send":"links","offers":[{"result":"taken"}]}'
    HAVE = '2026-11-18T10:00:02.000Z POST /v1/offers 455 -> 200 {"send":"links","offers":[{"result":"have"}]}'
    WANTED = '2026-11-18T10:00:30.000Z POST /v1/wanted 306 -> 200 {"wanted":true,"held":[],"send":"links"}'
    HELD = '2026-11-18T10:00:30.000Z POST /v1/wanted 306 -> 200 {"wanted":false,"why":"held","held":[],"send":"links"}'
    SENT = '2026-11-18T10:01:00.000Z POST /v1/readout 9000 -> 201 {"id":"2026-11-18-0123456789ab"}'

    def problems(self, requests, offer=True, model="S60TPF", held=FILE, readout_sha=None):
        """own_offer_problems' verdicts, the store holding the offer (`offer`,
        of `model`), its file as `held` (None for not fetched) and, with
        `readout_sha`, a whole readout naming that file too."""
        with tempfile.TemporaryDirectory() as tmp:
            api = Path(tmp)
            (api / "requests.log").write_text("".join(line + "\n" for line in requests), encoding="utf-8")
            if offer:
                (api / "readouts__2026-11-18__900a1374a6e679bc71fb0396.json").write_text(json.dumps(
                    {"format": 1, "cloud": "ewelink", "model": model, "read": False, "offered": [
                        {"name": "user1.bin", "version": "1.2.0", "sha256": self.SHA, "link": "/ota/rom/x/user1.bin"}]}),
                    encoding="utf-8")
                (api / "readouts__2026-11-18__900a1374a6e679bc71fb0396.json.meta.json").write_text("{}", encoding="utf-8")
            if held is not None:
                (api / f"readouts__firmware__{self.SHA}").write_bytes(held)
            if readout_sha:
                (api / "readouts__2026-11-18__0123456789abcdef01234567.tar").write_bytes(kept("espressif", offered=[
                    {"file": None, "version": "1.2.0", "sha256": readout_sha, "link": "/ota/rom/y/user2.bin"}]))
            return [verdict for verdict, _ in fault_verdicts.own_offer_problems(api, "S60TPF")]

    def test_the_offer_taken_and_fetched_first_then_the_readout_wanted_passes(self):
        self.assertEqual(self.problems([self.ASKED, self.TAKEN, self.WANTED, self.SENT]), [])
        self.assertEqual(self.problems([self.ASKED, self.TAKEN, self.WANTED, self.SENT], model="s60tpf"), [])

    def test_an_offer_not_sent_or_not_taken(self):
        self.assertEqual(self.problems([self.WANTED, self.SENT], offer=False, held=None), ["FAIL-OFFER"])
        self.assertEqual(self.problems([self.ASKED, self.HAVE, self.WANTED, self.SENT], offer=False, held=None),
                         ["FAIL-OFFER"])

    def test_an_offer_sent_after_the_readout_asked_has_not_tried_the_case(self):
        # Not fired, as a fault that never happened: the offer's own checks left out.
        self.assertEqual(self.problems([self.ASKED, self.WANTED, self.TAKEN, self.SENT]), ["NOT-FIRED"])
        self.assertEqual(self.problems([self.ASKED, self.WANTED, self.SENT, self.HAVE], offer=False, held=None),
                         ["NOT-FIRED"])
        # The empty question whether to send links, asked first, is no offer.
        self.assertEqual(self.problems([self.ASKED, self.WANTED, self.SENT]), ["FAIL-OFFER"])

    def test_the_readout_not_wanted_after_its_own_offer(self):
        # As THEIRS once took the sender's own first stage for a repeat.
        self.assertEqual(self.problems([self.ASKED, self.TAKEN, self.HELD]), ["FAIL-NOT-WANTED"])
        failed = '2026-11-18T10:00:30.000Z POST /v1/wanted 306 -> 500 {"error":"x"}'
        self.assertEqual(self.problems([self.ASKED, self.TAKEN, failed]), ["FAIL-NOT-WANTED"])

    def test_the_offer_not_in_the_store_or_of_another_device(self):
        self.assertEqual(self.problems([self.ASKED, self.TAKEN, self.WANTED, self.SENT], offer=False), ["FAIL-OFFER"])
        self.assertEqual(self.problems([self.ASKED, self.TAKEN, self.WANTED, self.SENT], model="S61STPF"),
                         ["FAIL-OFFER"])

    def test_each_file_the_offer_or_the_readout_names_is_fetched_and_is_that_file(self):
        requests = [self.ASKED, self.TAKEN, self.WANTED, self.SENT]
        self.assertEqual(self.problems(requests, held=None), ["FAIL-OFFER"])
        self.assertEqual(self.problems(requests, held=b"another file"), ["FAIL-OFFER"])
        self.assertEqual(self.problems(requests, readout_sha=self.SHA), [])
        self.assertEqual(self.problems(requests, readout_sha="b" * 64), ["FAIL-OFFER"])


class ReadoutApiTests(unittest.TestCase):
    """What a readout sent to the API beside the emulator did, judged by what
    the API was asked and kept (requests.log, its store): a readout of every
    device in the account, or of the device alone."""

    DEVICE = "BASICR4"
    RUN = ("[10:00:00] Reading out 'Test device 1' (TESTLIGHT) (1 of 3)...\n"
           "[10:00:20] Reading out 'Test device 2' (TESTLIGHT) (2 of 3)...\n"
           "[10:00:30] Reading out 'Device (stub)' (BASICR4) (3 of 3)...\n")
    WANTED = '2026-11-09T10:00:01.000Z POST /v1/wanted 140 -> 200 {"wanted":true,"held":[]}'
    HELD = '2026-11-09T10:00:21.000Z POST /v1/wanted 140 -> 200 {"wanted":false,"why":"held","held":[]}'
    LIMITED = '2026-11-09T10:00:40.000Z POST /v1/readout 9000 -> 429 {"error":"too many readouts at once"}'

    def taken(self, digest):
        return f'2026-11-09T10:00:10.000Z POST /v1/readout 9000 -> 201 {{"id":"2026-11-09-{digest[:12]}"}}'

    def problems(self, requests, run=RUN, finished=True, stored=(), whole=(), kept=(), account=3,
                 family="espressif"):
        """readout_api_problems' verdicts of one run, the API's store holding
        `stored` (digests), the device's readout lacking `whole`."""
        with tempfile.TemporaryDirectory() as tmp:
            api = Path(tmp)
            (api / "requests.log").write_text("".join(line + "\n" for line in requests), encoding="utf-8")
            for digest in stored:
                (api / f"readouts__2026-11-09__{digest[:24]}.tar").write_bytes(b"tar")
            with mock.patch.object(fault_verdicts, "readout_problems", return_value=list(whole)) as judged:
                problems, summary = fault_verdicts.readout_api_problems(run, finished, api, account, self.DEVICE,
                                                                        family, kept)
            self.judged = [call.args[1] for call in judged.call_args_list]
        return [verdict for verdict, _ in problems], summary

    A, B = "a" * 64, "b" * 64

    def test_every_device_asked_each_wanted_one_taken_and_kept(self):
        verdicts, summary = self.problems([self.WANTED, self.taken(self.A), self.HELD, self.WANTED, self.LIMITED,
                                           self.LIMITED, self.taken(self.B)], stored=(self.A, self.B))
        self.assertEqual(verdicts, [])
        self.assertEqual((summary["asked"], summary["wanted"], summary["taken"], summary["429"]), (3, 2, 2, 2))
        self.assertTrue(summary["device_whole"])

    def test_a_device_not_asked(self):
        self.assertEqual(self.problems([self.WANTED, self.taken(self.A), self.HELD], stored=(self.A,))[0],
                         ["FAIL-NOT-ASKED"])
        # Nor read out at all: the account's three, two of them.
        run = self.RUN.rsplit("[10:00:30]", 1)[0]
        self.assertEqual(self.problems([self.WANTED, self.taken(self.A), self.HELD], run=run, stored=(self.A,))[0],
                         ["FAIL-NOT-ASKED"])

    def test_a_device_not_wanted_but_sent(self):
        verdicts, _ = self.problems([self.WANTED, self.taken(self.A), self.HELD, self.taken(self.B), self.WANTED,
                                     self.taken(self.B)], stored=(self.A, self.B))
        self.assertEqual(verdicts, ["FAIL-SENT-UNWANTED"])

    def test_a_wanted_device_never_sent_or_never_taken(self):
        self.assertEqual(self.problems([self.WANTED, self.HELD, self.WANTED, self.taken(self.B)],
                                       stored=(self.B,))[0], ["FAIL-NOT-SENT"])
        self.assertEqual(self.problems([self.WANTED, self.taken(self.A), self.HELD, self.WANTED] + [self.LIMITED] * 7,
                                       stored=(self.A,))[0], ["FAIL-NOT-SENT"])

    def test_a_stopped_run_is_let_off_the_device_it_stopped_on(self):
        requests = [self.WANTED, self.taken(self.A), self.HELD, self.WANTED]
        self.assertEqual(self.problems(requests, finished=False, stored=(self.A,))[0], [])
        self.assertEqual(self.problems(requests, finished=True, stored=(self.A,))[0], ["FAIL-NOT-SENT"])

    def test_an_answer_the_tool_could_not_read_is_wanted(self):
        failed = '2026-11-09T10:00:01.000Z POST /v1/wanted 140 -> 500 {"error":"x"}'
        self.assertEqual(self.problems([failed, self.HELD, self.WANTED, self.taken(self.B)], stored=(self.B,))[0],
                         ["FAIL-NOT-SENT"])

    def test_one_taken_but_not_in_the_store_or_the_devices_not_whole(self):
        requests = [self.WANTED, self.taken(self.A), self.HELD, self.WANTED, self.taken(self.B)]
        self.assertEqual(self.problems(requests, stored=(self.A,))[0], ["FAIL-NOT-STORED"])
        self.assertEqual(self.problems(requests, stored=(self.A, self.B), whole=["no efuse.bin.xz"])[0],
                         ["FAIL-READOUT"])

    def test_one_kept_unsent(self):
        requests = [self.WANTED, self.taken(self.A), self.HELD, self.WANTED, self.taken(self.B)]
        self.assertEqual(self.problems(requests, stored=(self.A, self.B), kept=["readout-1000000002.tar"])[0],
                         ["FAIL-KEPT-UNSENT"])

    def test_a_converted_devices_readout_is_judged_as_its_first_stage_alone(self):
        with tempfile.TemporaryDirectory() as tmp:
            api = Path(tmp)
            (api / "requests.log").write_text(f"{self.WANTED}\n{self.taken(self.A)}\n", encoding="utf-8")
            (api / f"readouts__2026-11-09__{self.A[:24]}.tar").write_bytes(b"tar")
            with mock.patch.object(fault_verdicts, "readout_problems", return_value=["not whole"]), \
                    mock.patch.object(fault_verdicts, "first_stage_problems", return_value=[]) as first:
                problems, _ = fault_verdicts.readout_api_problems("", True, api, 1, self.DEVICE, "espressif",
                                                                  runs="tasmota")
        self.assertEqual(problems, [])
        self.assertEqual(first.call_args.args, (b"tar", "tasmota"))

    def test_a_readout_of_the_device_alone_is_judged_as_the_one_device(self):
        # The attended suite's, and each fault suite's readout sent to the API:
        # no "Reading out" line names it, and the device is the one judged whole.
        for family in ("espressif", "beken"):
            with self.subTest(family=family):
                verdicts, summary = self.problems([self.WANTED, self.taken(self.A)], run="", stored=(self.A,),
                                                  account=1, family=family)
                self.assertEqual(verdicts, [])
                self.assertTrue(summary["device_whole"])
                self.assertEqual(self.judged, [family])
        self.assertEqual(self.problems([self.WANTED, self.taken(self.A)], run="", stored=(self.A,), account=1,
                                       whole=["no flash.bin.xz"])[0], ["FAIL-READOUT"])
        self.assertEqual(self.problems([], run="", account=1)[0], ["FAIL-NOT-ASKED"])
        self.assertEqual(self.problems([], run="", account=1, finished=False)[0], [])
        # Not needed (the API has enough of it): asked, and rightly not sent.
        self.assertEqual(self.problems([self.HELD], run="", account=1)[0], [])
        self.assertEqual(self.problems([self.HELD, self.taken(self.A)], run="", stored=(self.A,), account=1)[0],
                         ["FAIL-SENT-UNWANTED"])


class FirstStageTests(unittest.TestCase):
    """A readout of a device on another firmware: its first stage alone."""

    def first(self, files=None, updates=OFFERED, **manifest):
        return readout.package({"format": 1, "read": False, "runs": "tasmota", **manifest}, files, updates)

    def test_the_offered_firmware_alone_lacks_nothing(self):
        self.assertEqual(fault_verdicts.first_stage_problems(self.first(), "tasmota"), [])

    def test_a_memory_read_or_another_firmware_named_is_wrong(self):
        self.assertEqual(fault_verdicts.first_stage_problems(kept("espressif", runs="tasmota"), "tasmota"), [
            "flash.bin.xz in it, from a device not on Sonoff's firmware",
            "efuse.bin.xz in it, from a device not on Sonoff's firmware",
            "info.txt in it, from a device not on Sonoff's firmware",
            "report.json in it, from a device not on Sonoff's firmware",
            "the manifest does not say the memory was not read"])
        self.assertEqual(fault_verdicts.first_stage_problems(self.first(runs="esphome"), "tasmota"),
                         ["the manifest says it runs esphome, not tasmota"])
        self.assertEqual(fault_verdicts.first_stage_problems(self.first(updates=()), "tasmota"),
                         ["no offered firmware"])

    def test_something_not_a_readout_says_so(self):
        self.assertTrue(fault_verdicts.first_stage_problems(b"not a tar", "tasmota")[0].startswith("not a tar"))


class ScreenTests(unittest.TestCase):
    """Each run's screen, as the fault suites keep it, is looked at."""

    RULE = "=" * 72

    def recorded(self, *rows):
        return (f"--- run\nThe emulated device is up; converting it unattended...\n{self.RULE}\n"
                f"The screen at the end of the run (100x40):\n{self.RULE}\n" + "".join(f"{row}\n" for row in rows)
                + f"{self.RULE}\nExit code 0 - finished\n")

    def test_every_run_s_screen_is_looked_at_colours_and_all(self):
        clean = self.recorded("\x1b[0m\x1b[32mStage 1\x1b[0m - Checking - \x1b[32mComplete\x1b[0m")
        left = self.recorded("Stage 1 - Checking - Stopped", "Stage 1 - Checking - Complete")
        self.assertEqual(fault_verdicts.screen_problems(clean), [])
        self.assertEqual(len(fault_verdicts.screen_problems(clean + left)), 1)

    def test_output_with_no_screen_has_nothing_to_judge(self):
        self.assertEqual(fault_verdicts.screen_problems("Stage 1 - Checking - Stopped\nStage 1 - Checking - Complete\n"), [])


class RecordsTests(unittest.TestCase):
    """Where both families' suites find the tool's records in an emulator."""

    def test_an_earlier_releases_records_are_found_until_renamed(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            self.assertEqual(fault_verdicts.records_under(work), work / "captures/devices")
            (work / "captures/plugs").mkdir(parents=True)
            self.assertEqual(fault_verdicts.records_under(work), work / "captures/plugs")
            (work / "captures/plugs").rename(work / "captures/devices")
            self.assertEqual(fault_verdicts.records_under(work), work / "captures/devices")

    def test_a_run_is_filed_as_alike_under_either_name(self):
        for records in ("captures/devices", "captures/plugs"):
            log = Path("/state/work") / records / "12-34-56-ab-cd-ef/runs/20261118-120000/run.log"
            self.assertEqual(fault_verdicts.filed_as(log), Path("12-34-56-ab-cd-ef/runs/20261118-120000/run.log"))


class WaitsTests(unittest.TestCase):
    def test_each_explained_wait_since_the_scenario_began_is_named_once(self):
        events = [{"at": 5, "event": "wait", "wait": "stopped-step"},
                  {"at": 20, "event": "wait", "wait": "fetch-refused"}, {"at": 21, "event": "began", "step": "J2"},
                  {"at": 30, "event": "wait", "wait": "fetch-refused"}, {"at": 31, "event": "wait", "wait": "nothing-asked"}]
        self.assertEqual(fault_verdicts.waits(events, since=10), ["fetch-refused", "nothing-asked"])
        self.assertEqual(fault_verdicts.waits([], since=0), [])


class WindowNoteTests(unittest.TestCase):
    """hangup: the run after the window was closed says why the last stopped,
    as the tool says it, where there was something to carry on."""

    def test_the_note_is_in_the_tools_own_words(self):
        cli = Path(__file__).resolve().parents[2] / "tools/autoflash/cli.py"
        self.assertIn(f'"{fault_verdicts.WINDOW_CLOSED}"', cli.read_text(encoding="utf-8"))

    def test_a_run_carried_on_must_say_why_the_last_stopped(self):
        self.assertTrue(fault_verdicts.window_note_missing(["Stage 9 - Underway", "Stage 10 - Complete"]))
        self.assertFalse(fault_verdicts.window_note_missing(["", "the device (stopped 10:00 today, carries on at "
                                                                 "stage 9, when its window\n was closed)"]))

    def test_one_closed_once_the_run_had_ended_has_nothing_to_carry_on(self):
        # Seen in the fault suite: update>tasmota:U6:hangup-continue on a
        # BASICR4, its window closed after "Update complete!", FAIL-NO-NOTE.
        nothing = "The device already runs Tasmota: there is nothing\nto convert."
        self.assertFalse(fault_verdicts.window_note_missing(["Stage 9 - Underway\nUpdate complete!", nothing]))
        self.assertFalse(fault_verdicts.window_note_missing(["Liberator: 3.3.0\nResult:  Converted   ", nothing]))
        self.assertTrue(fault_verdicts.window_note_missing(
            ["The device already runs Tasmota: there is nothing to convert.", "Stage 9 - Underway"]))

    def test_one_closed_part_way_then_taken_for_nothing_to_convert_still_needs_the_note(self):
        # The device already on the firmware asked for, its run stopped with
        # a step still to do: dropping that run and finding nothing to convert
        # says nothing of the window either, and must not pass for it.
        nothing = "The device already runs Tasmota: there is nothing to convert."
        for stopped in ("Stage 9 - Underway", "Result:  Stopped at stage 9   "):
            with self.subTest(stopped):
                self.assertTrue(fault_verdicts.window_note_missing([stopped, nothing]))
        self.assertTrue(fault_verdicts.window_note_missing([nothing]))

    def test_a_run_done_is_said_in_the_tools_own_words(self):
        runner = (Path(__file__).resolve().parents[2] / "tools/autoflash/runner.py").read_text(encoding="utf-8")
        for said in ("Update complete!", "Conversion complete!"):
            self.assertIn(f'"{said}"', runner)
            self.assertTrue(fault_verdicts.RUN_DONE.search(said))


class RunResultTests(unittest.TestCase):
    """How both suites read the last run in a scenario's log, and judge a device converted."""

    def no_report(self, screen):
        return fault_verdicts.run_result("--- run\n" + screen)

    def test_a_run_with_no_report_says_where_it_stopped_and_why(self):
        # Seen: "no report" ten times on the real cloud, and why only on screen -
        # once this computer's own way to eWeLink failing, not the device.
        self.assertEqual(self.no_report(
            " Stage  2 - Discovering the device       - Underway\n"
            "     eWeLink is unreachable (eWeLink connection failed: [Errno -2] Name or service not known):\n"
            "     listing every device that answers.\n"
            " Stage  2 - Discovering the device       - Stopped\n"
            " Stopped as asked. Run this again to carry on.\n"
            "Exit code 130 - stopped at a question, or by Ctrl-C\n"),
            "no report (stopped at stage 2, Discovering the device: eWeLink is unreachable (eWeLink connection"
            " failed: [Errno -2] Name or service not known): listing every device that answers.; exit 130)")

    def test_a_question_an_unattended_run_cannot_answer_is_named(self):
        self.assertEqual(self.no_report(
            " Stage  3 of 15 - Discovering the device        - Underway 22s\n\n"
            " -- Your S60 did not answer on this network\n"
            "     - 'S60TPG': eWeLink shows it offline - check it is switched on at the wall.\n"
            "     1. Look again\n     4. Quit - stop here\n\n"
            " ! An unattended run cannot answer this, so it stops here:\n     What now\n"
            " Stage  3 of 15 - Discovering the device        - Stopped\n"),
            "no report (stopped at stage 3, Discovering the device: Your S60 did not answer on this network "
            "'S60TPG': eWeLink shows it offline - check it is switched on at the wall. What now)")

    def test_an_update_counts_as_converted(self):
        result = fault_verdicts.run_result("--- run\n     Result:               Updated\n")
        self.assertEqual(result, "Converted (updated)")
        self.assertTrue(fault_verdicts.converted(result))

    def test_a_device_put_back_on_the_firmware_it_came_from_is_done(self):
        # Seen in the fault suite: Tasmota put back where Sonoff's firmware
        # could not be, and the next run, given no firmware, asked which.
        result = fault_verdicts.run_result("--- run\n     Result:               Put back on Tasmota\n")
        self.assertEqual(result, "Put back on Tasmota")
        self.assertTrue(fault_verdicts.converted(result))

    def test_a_device_already_on_its_firmware_counts_as_converted(self):
        result = fault_verdicts.run_result("--- run\nThe device already runs ESPHome: there is nothing to convert.\n")
        self.assertTrue(fault_verdicts.converted(result))

    def test_the_result_is_read_up_to_the_column_beside_it(self):
        self.assertEqual(fault_verdicts.run_result(
            "--- run\n    Result:        Converted                        Firmware: Tasmota\n"), "Converted")

    def test_the_result_is_the_one_the_harness_says_from_the_runs_log(self):
        # The screen says how it ended above the report, which has no Result;
        # unattended_run says the log's, in full.
        result = fault_verdicts.run_result("--- run\n FAILED: it went quiet\n========\n"
                                           "Result: Stopped at stage 6 of 15 (Installing Tasmota): it went quiet\n"
                                           "Exit code 2 - failed\n")
        self.assertEqual(result, "Stopped at stage 6 of 15 (Installing Tasmota): it went quiet")
        self.assertFalse(fault_verdicts.converted(result))

    def test_only_the_last_run_counts(self):
        # A conversion a later run of the scenario did not end with: judged on the later one.
        log = "--- run\nResult: Converted\nExit code 0 - finished\n--- run --new\nExit code 2 - failed\n"
        self.assertEqual(fault_verdicts.run_result(log), "no report (exit 2)")
        self.assertTrue(fault_verdicts.converted(fault_verdicts.run_result(log.rsplit("--- ", 1)[0])))


class ResultsTests(unittest.TestCase):
    def test_each_scenarios_newest_row_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "results.jsonl"
            self.assertEqual(fault_verdicts.latest(results), {})
            results.write_text('{"id": "a", "verdict": "FAIL"}\n\n{"id": "a", "verdict": "PASS"}\n', encoding="utf-8")
            self.assertEqual(fault_verdicts.latest(results), {"a": {"id": "a", "verdict": "PASS"}})

    def test_a_row_from_before_the_verdict_key_is_read_as_one(self):
        # The Beken suite's rows kept their verdict as "result" until 2026-11-19.
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "results.jsonl"
            results.write_text('{"id": "a", "result": "PASS"}\n{"id": "b", "notes": {}}\n', encoding="utf-8")
            found = fault_verdicts.latest(results)
        self.assertEqual((found["a"]["verdict"], found["b"]["verdict"]), ("PASS", "HARNESS-ERROR"))
        self.assertEqual(fault_verdicts.verdict({"verdict": "FAIL", "result": "PASS"}), "FAIL")

    def test_a_batch_line_is_alike_from_both_suites(self):
        at = time.mktime((2026, 11, 19, 14, 5, 9, 0, 0, -1))
        self.assertEqual(fault_verdicts.batch_line(81, "PASS", "sonoff>esphome:J2:cancel-new", {}, at),
                         "14:05:09 [81] PASS             sonoff>esphome:J2:cancel-new")
        self.assertTrue(fault_verdicts.batch_line(3, "FAIL", "x", {"memory": {"starved": True}}, at)
                        .endswith("x  (memory-starved)"))
        self.assertTrue(fault_verdicts.batch_line(3, "EMULATOR-STOPPED", "x", {"emulator_stops": ["[!] why"]}, at)
                        .endswith("x  ([!] why)"))

    def test_a_row_cut_short_is_passed_over_not_every_row_after_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "results.jsonl"
            results.write_text('{"id": "a", "result": "PASS"}\n{"id": "b", "res\n{"id": "c", "result": "FAIL"}\n'
                               '[1]\n{"id": "d", "res', encoding="utf-8")
            self.assertEqual(set(fault_verdicts.latest(results)), {"a", "c"})

    def test_a_row_is_written_whole_and_after_a_line_left_unended(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "sub" / "results.jsonl"
            fault_verdicts.append_row(results, {"id": "a", "result": "PASS"})
            with results.open("a", encoding="utf-8") as file:
                file.write('{"id": "b", "res')
            fault_verdicts.append_row(results, {"id": "c", "result": "FAIL"})
            self.assertEqual(set(fault_verdicts.latest(results)), {"a", "c"})
            self.assertTrue(results.read_text(encoding="utf-8").endswith('"FAIL"}\n'))

    def test_a_write_failing_part_way_leaves_the_file_as_it_was(self):
        real_open = open

        class FullDisk:
            """The file, filling after half the row: a short write, then ENOSPC."""
            def __init__(self, *args, **kwargs):
                self.file = real_open(*args, **kwargs)
                self.writes = 0

            def __getattr__(self, name):
                return getattr(self.file, name)

            def __enter__(self):
                return self

            def __exit__(self, *exc):
                self.file.close()

            def write(self, data):
                self.writes += 1
                if self.writes > 1:
                    raise OSError(28, "No space left on device")
                return self.file.write(data[:len(data) // 2])

        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp) / "results.jsonl"
            fault_verdicts.append_row(results, {"id": "a", "result": "PASS"})
            before = results.read_bytes()
            with mock.patch("tools.repo.fault_verdicts.open", FullDisk, create=True), \
                    self.assertRaises(OSError):
                fault_verdicts.append_row(results, {"id": "b", "result": "FAIL"})
            self.assertEqual(results.read_bytes(), before)

    def test_only_a_failure_is_labelled_starved(self):
        starved = {"memory": {"starved": True}}
        self.assertIn("memory-starved", fault_verdicts.starved_label("FAIL", starved))
        self.assertEqual(fault_verdicts.starved_label("PASS", starved), "")
        self.assertEqual(fault_verdicts.starved_label("ERROR", {"error": "x"}), "")
        self.assertEqual(fault_verdicts.starved_label(None, {}), "")


class ScenarioFolderTests(unittest.TestCase):
    """Both suites keep a scenario's logs alike: a folder each, its runs in it."""

    def test_a_scenario_is_named_alike_in_both_suites(self):
        from pathlib import Path
        self.assertEqual(fault_verdicts.scenario_folder(Path("logs"), "sonoff>esphome:J2@10:crash-1"),
                         Path("logs/sonoff-esphome_J2@10_crash-1"))

    def test_each_run_log_and_its_events_are_kept_numbered_from_where_the_scenario_began(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            root, folder = Path(directory), Path(directory) / "logs/s"
            first, second = root / "runs/1/run.log", root / "runs/2/run.log"
            for log, text in ((first, "saved\nours\n"), (second, "second\n")):
                log.parent.mkdir(parents=True)
                log.write_text(text, encoding="utf-8")
            (first.parent / "events.jsonl").write_text('{"saved": 1}\n{"ours": 1}\n', encoding="utf-8")
            before = {first: len("saved\n"), first.parent / "events.jsonl": len('{"saved": 1}\n')}
            fault_verdicts.keep_runs([first, second], folder, lambda path: before.get(path, 0))
            self.assertEqual((folder / "run-1.log").read_text(encoding="utf-8"), "ours\n")
            self.assertEqual((folder / "run-1.events.jsonl").read_text(encoding="utf-8"), '{"ours": 1}\n')
            self.assertEqual((folder / "run-2.log").read_text(encoding="utf-8"), "second\n")
            self.assertFalse((folder / "run-2.events.jsonl").exists())   # it wrote none

    def test_the_routers_dhcp_log_is_kept_by_both_suites_alike(self):
        # Every address the router gave the device: the Espressif suite kept
        # none, though its router logs them as the Beken one's does.
        with tempfile.TemporaryDirectory() as directory:
            folder = Path(directory) / "logs/s"
            fault_verdicts.keep_dhcp_log("DHCPACK(br0) 192.168.60.55 12:34:56:ab:cd:ef sonoff\n", folder)
            self.assertIn("192.168.60.55", (folder / "dhcp.log").read_text(encoding="utf-8"))
        root = Path(fault_verdicts.__file__).resolve().parents[2]
        for suite in ("tools/espressif/emulator/fault_suite.py", "tools/beken/emulator/fault_suite.py"):
            with self.subTest(suite=suite):
                text = (root / suite).read_text(encoding="utf-8")
                self.assertIn("fault_verdicts.keep_dhcp_log(", text)
                self.assertNotIn('"dhcp.log"', text, "through keep_dhcp_log, which both suites share")

    def test_the_devices_address_is_found_by_both_suites_alike(self):
        mac = "12:34:56:AB:CD:EF"
        leases = ("9 12:34:56:00:00:01 192.168.60.120 laptop *\n"
                  "7 12:34:56:ab:cd:ef 192.168.60.50 sonoff *\n8 12:34:56:ab:cd:ef 192.168.60.55 sonoff *\n")
        self.assertEqual(fault_verdicts.device_address(leases, "", mac), "192.168.60.55")   # its newest
        self.assertEqual(fault_verdicts.device_address(leases, ""), "192.168.60.120")       # any, without a MAC
        log = ("dnsmasq-dhcp[9]: 1 DHCPACK(br0) 198.18.61.50 12:34:56:ab:cd:ef openbeken-abcdef\n"
               "dnsmasq-dhcp[9]: 2 DHCPACK(br0) 198.18.61.120 12:34:56:00:00:01 laptop\n"
               "dnsmasq-dhcp[9]: 3 DHCPACK(br0) 198.18.61.51 12:34:56:ab:cd:ef esphome-abcdef\n"
               "dnsmasq-dhcp[9]: 4 DHCPRELEASE(br0) 198.18.61.51 12:34:56:ab:cd:ef\n")
        # No lease - forgotten, or given back and still used: the last given.
        self.assertEqual(fault_verdicts.device_address("", log, mac), "198.18.61.51")
        self.assertEqual(fault_verdicts.dhcp_addresses(log, mac), ["198.18.61.50", "198.18.61.51"])
        self.assertIsNone(fault_verdicts.device_address("", "", mac))
        root = Path(fault_verdicts.__file__).resolve().parents[2]
        for suite in ("tools/espressif/emulator/fault_suite.py", "tools/beken/emulator/fault_suite.py"):
            with self.subTest(suite=suite):
                self.assertIn("fault_verdicts.device_address(", (root / suite).read_text(encoding="utf-8"))


class NameTests(unittest.TestCase):
    """A device's names judged alike by every suite, each made from its MAC by
    tools/autoflash/names.py (docs/device-names.md)."""

    MAC = "12:34:56:ab:cd:ef"   # made up

    def judged(self, names, networks=(), target="tasmota", kind=kinds.SONOFF_S60, mac=MAC, source=None,
               own_network=False, events=(), sonoffs=(), **inputs):
        """name_problems' verdict, with one run - where `source` is given -
        that recorded its route as the tool does (autoflash-state.json's
        source, firmware `target`, the kind and any other `inputs`), every
        step of it done."""
        with tempfile.TemporaryDirectory() as tmp:
            runs = []
            if source is not None:
                state = RunState.open(Path(tmp) / "runs" / "1")
                for key, value in {"device_kind": kind.key, "source": source, "firmware": target, **inputs}.items():
                    state.set_input(key, value)
                family = routes.FAMILIES[kind.family]
                if target in family.FIRMWARES:   # (a readout has no route) the run got through it
                    for step, _, _ in family.steps_for(target, routes.route_source(state)):
                        state.mark(step, "done")
                for event in events:   # as the run wrote them (output.events)
                    with (state.path.parent / output.EVENTS).open("a", encoding="utf-8") as written:
                        written.write(json.dumps(event) + "\n")
                runs.append(state.path.parent)
            return fault_verdicts.name_problems(mac, kind, list(names), list(networks), target, runs, own_network,
                                                sonoffs)

    @staticmethod
    def never(*names):
        return [f"a name it should never have: {name}" for name in names]

    def test_the_names_a_device_asked_dhcp_for_by_its_mac(self):
        log = ("Nov  3 10:00:01 dnsmasq-dhcp[7]: 3126 DHCPACK(br0) 198.18.0.50 12:34:56:ab:cd:ef\n"
               "Nov  3 10:00:02 dnsmasq-dhcp[7]: 3127 DHCPACK(br0) 198.18.0.50 12:34:56:ab:cd:ef wlan0\n"
               "Nov  3 10:00:03 dnsmasq-dhcp[7]: 3128 DHCPACK(br0) 198.18.0.50 12:34:56:ab:cd:ef wlan0\n"
               "Nov  3 10:00:04 dnsmasq-dhcp[7]: 3129 DHCPACK(br0) 198.18.0.120 12:34:56:00:00:01 laptop\n"
               "Nov  3 10:01:02 dnsmasq-dhcp[7]: 3130 DHCPACK(br0) 198.18.0.51 12:34:56:AB:CD:EF "
               "autoflash-recovery-CDEF\n")
        # However the MAC is written.
        for mac in (self.MAC, "12-34-56-AB-CD-EF", "123456abcdef"):
            with self.subTest(mac=mac):
                self.assertEqual(fault_verdicts.dhcp_names(log, mac), ["wlan0", "autoflash-recovery-CDEF"])
        # Without the device's MAC, none: another device's would be taken for its own.
        for mac in (None, "", "12:34"):
            with self.subTest(mac=mac):
                self.assertEqual(fault_verdicts.dhcp_names(log, mac), [])

    def test_each_familys_own_names(self):
        for kind, names in ((kinds.SONOFF_S60, ["espressif", "autoflash-recovery-CDEF", "tasmota-abcdef",
                                                "esphome-abcdef"]),
                            (kinds.SONOFF_S61, ["wlan0", "autoflash-recovery-CDEF", "openbeken-abcdef",
                                                "esphome-abcdef"]),
                            # An ESP8266's Sonoff firmware goes by its SDK's default.
                            (kinds.SONOFF_S20, ["ESP_ABCDEF", "autoflash-recovery-CDEF", "tasmota-abcdef",
                                                "esphome-abcdef"])):
            with self.subTest(kind=kind.key):
                self.assertEqual(self.judged(names, target="esphome", kind=kind), [])
        # A Beken device never runs Tasmota, nor an Espressif one OpenBeken;
        # nor goes by its family's earlier names, of which a Beken one has none.
        self.assertEqual(self.judged(["tasmota-abcdef", "Sonoff-Setup-CDEF", "openbeken-abcdef"],
                                     target="openbeken", kind=kinds.SONOFF_S61),
                         self.never("tasmota-abcdef", "Sonoff-Setup-CDEF"))
        self.assertEqual(self.judged(["openbeken-abcdef", "wlan0", "espressif"], target="sonoff"),
                         self.never("openbeken-abcdef", "wlan0"))
        # Nor an ESP8266 the ESP32's Sonoff name.
        self.assertEqual(self.judged(["espressif", "ESP_ABCDEF"], target="sonoff", kind=kinds.SONOFF_S20),
                         self.never("espressif"))
        # A kind whose Sonoff firmware names itself, its own and not its
        # family's: the Orb Socket's 1.0.4, as the emulator's DHCP log showed it.
        ws01 = "sonoffws01-123456abcdef"
        for source, target, names in (("sonoff", "openbeken", [ws01, "autoflash-recovery-CDEF", "openbeken-abcdef"]),
                                      ("sonoff", "esphome", [ws01, "autoflash-recovery-CDEF", "esphome-abcdef"]),
                                      ("openbeken", "sonoff", ["openbeken-abcdef", ws01])):
            with self.subTest(route=f"{source}>{target}"):
                self.assertEqual(self.judged(names, target=target, kind=kinds.SONOFF_WS01, source=source), [])
        self.assertEqual(self.judged(["openbeken-abcdef", "wlan0"], target="sonoff", kind=kinds.SONOFF_WS01),
                         self.never("wlan0") + [f"its last name was wlan0, not sonoff's ({ws01})"])
        self.assertEqual(self.judged([ws01, "openbeken-abcdef"], target="openbeken", kind=kinds.SONOFF_S61),
                         self.never(ws01))

    def test_a_conversion_under_the_names_it_should_have(self):
        self.assertEqual(self.judged(["espressif", "autoflash-recovery-CDEF", "tasmota-ABCDEF-1234",
                                      "tasmota-abcdef"], ["autoflash-recovery-CDEF", "ESP_ABCDF0"]), [])
        self.assertEqual(self.judged(["tasmota-abcdef", "autoflash-recovery-CDEF", "esphome-abcdef"],
                                     target="esphome"), [])
        self.assertEqual(self.judged(["esphome-abcdef", "autoflash-recovery-CDEF", "espressif"], target="sonoff"),
                         [])

    def test_esp_idf_default_network_name_follows_the_chip(self):
        # An ESP32-C3's is from its access-point MAC (the Wi-Fi MAC plus one);
        # a classic ESP32's, from its Wi-Fi MAC.
        for kind, ok, wrong in ((kinds.SONOFF_S60, "ESP_ABCDF0", "ESP_ABCDEF"),
                                (kinds.SONOFF_POWCT, "ESP_ABCDEF", "ESP_ABCDF0")):
            with self.subTest(kind=kind.key):
                self.assertEqual(self.judged(["tasmota-abcdef"], [ok], kind=kind), [])
                self.assertEqual(self.judged(["tasmota-abcdef"], [wrong], kind=kind), self.never(wrong))
                self.assertEqual(device_names.default_network(self.MAC, kind.chip), ok)

    def test_the_default_network_name_only_from_tasmota(self):
        # Official Tasmota's setup network goes out under the radio's default
        # name for a moment (Tasmota #25169); nothing else the tool installs
        # does, so on a device that never ran Tasmota, or as a hostname, it
        # is a name the device should never have had.
        self.assertEqual(self.judged(["esphome-abcdef", "autoflash-recovery-CDEF", "espressif"],
                                     ["ESP_ABCDF0", "autoflash-recovery-CDEF"], "sonoff"), self.never("ESP_ABCDF0"))
        self.assertEqual(self.judged(["espressif", "ESP_ABCDF0", "autoflash-recovery-CDEF", "tasmota-abcdef"]),
                         self.never("ESP_ABCDF0"))
        self.assertEqual(self.judged(["esphome-abcdef", "autoflash-recovery-CDEF", "tasmota-abcdef"],
                                     ["ESP_ABCDF0", "tasmota-ABCDEF-1234"]), [])
        # A hostname as well as a network, on a device that ran Tasmota: still a hostname.
        self.assertEqual(self.judged(["espressif", "ESP_ABCDF0", "tasmota-abcdef"], ["ESP_ABCDF0"]),
                         self.never("ESP_ABCDF0"))

    def test_sonoffs_setup_network_only_as_a_network_its_suite_saw_sonoffs_put_out(self):
        names, setup = ["ESP_ABCDEF", "autoflash-recovery-CDEF", "tasmota-abcdef"], "ITEAD-10000ab001"
        s20 = {"kind": kinds.SONOFF_S20}
        self.assertEqual(self.judged(names, [setup, "autoflash-recovery-CDEF"], sonoffs={setup}, **s20), [])
        self.assertEqual(self.judged(names, [setup], **s20), self.never(setup))
        self.assertEqual(self.judged(names, ["ITEAD-10000ab002"], sonoffs={setup}, **s20),
                         self.never("ITEAD-10000ab002"))
        # As a hostname, whatever put it out as a network.
        self.assertEqual(self.judged([setup, *names], [setup], sonoffs={setup}, **s20), self.never(setup))

    def test_a_name_this_device_should_never_have(self):
        self.assertEqual(self.judged(["autoflash-recovery-1234", "tasmota-abcdef"], ["tasmota"]),
                         self.never("autoflash-recovery-1234", "tasmota"))

    def test_names_of_earlier_releases_are_allowed(self):
        names = ["sonoff-s60-abcdef", "s60-ota-bridge", "s60-recovery-0042", "x0042", "sonoff-s60-mover-abcdef",
                 "tasmota-abcdef"]
        self.assertEqual(self.judged(names, ["Sonoff-Setup-CDEF", "S60-OTA-Bridge-CDEF"]), [])

    def test_earlier_releases_names_are_the_tools(self):
        # Taken from tools/autoflash/names.py, never written out again here:
        # a name it no longer gives is one the device should never have.
        with mock.patch.object(device_names, "legacy_names", return_value=frozenset({"made-up-legacy"})), \
                mock.patch.object(device_names, "numbered_prefixes", return_value=("made-up-",)):
            self.assertEqual(self.judged(["made-up-legacy", "made-up-0042", "Sonoff-Setup-CDEF",
                                          "s60-recovery-0042", "tasmota-abcdef"]),
                             self.never("Sonoff-Setup-CDEF", "s60-recovery-0042"))

    def test_its_last_name_its_firmwares(self):
        self.assertEqual(self.judged(["autoflash-recovery-CDEF", "tasmota-ABCDEF-1234"]),
                         ["its last name was tasmota-ABCDEF-1234, not tasmota's (tasmota-abcdef)"])
        self.assertEqual(self.judged(["wlan0", "openbeken-abcdef"], target="sonoff", kind=kinds.SONOFF_S61),
                         ["its last name was openbeken-abcdef, not sonoff's (wlan0)"])
        self.assertEqual(self.judged(["openbeken-abcdef", "wlan0"], target="sonoff", kind=kinds.SONOFF_S61), [])
        self.assertEqual(self.judged(["tasmota-abcdef"], target="sonoff", kind=kinds.SONOFF_S20),
                         ["its last name was tasmota-abcdef, not sonoff's (ESP_ABCDEF)"])
        # No name at all is none of its firmware's either.
        self.assertEqual(self.judged([], target="openbeken", kind=kinds.SONOFF_S61),
                         ["its last name was none, not openbeken's (openbeken-abcdef)"])
        # A readout is no firmware: no last name to have.
        self.assertEqual(self.judged(["wlan0"], target="readout", kind=kinds.SONOFF_S61), [])
        self.assertEqual(self.judged([], target="readout", kind=kinds.SONOFF_S61), [])

    def test_through_the_interim_firmware_by_its_name(self):
        missing = ["never asked DHCP as autoflash-recovery-CDEF, the interim firmware's name"]
        # Every family's routes through the installer, asked alike
        # (routes.through_installer): from Sonoff's firmware, and an
        # Espressif device's moves, which go through the helper.
        for kind, source, target, before, after in (
                (kinds.SONOFF_S61, "sonoff", "esphome", "wlan0", "esphome-abcdef"),
                (kinds.SONOFF_S61, "installer", "sonoff", "autoflash-recovery-CDEF", "wlan0"),
                (kinds.SONOFF_S60, "sonoff", "tasmota", "espressif", "tasmota-abcdef"),
                (kinds.SONOFF_S60, "tasmota", "esphome", "tasmota-abcdef", "esphome-abcdef"),
                (kinds.SONOFF_S60, "esphome", "sonoff", "esphome-abcdef", "espressif")):
            with self.subTest(kind=kind.key, route=f"{source}>{target}"):
                self.assertEqual(self.judged([before, "autoflash-recovery-CDEF", after], target=target, kind=kind,
                                             source=source), [])
                if before != "autoflash-recovery-CDEF":
                    self.assertEqual(self.judged([before, after], target=target, kind=kind, source=source), missing)
                # A network of its name is not the name it asked DHCP for.
                self.assertEqual(self.judged([after], ["autoflash-recovery-CDEF"], target=target, kind=kind,
                                             source=source), missing)
                # But where the start is the installer up on its own network, its Wi-Fi
                # unread, it never asks DHCP: its network's name is its interim one.
                self.assertEqual(self.judged([after], ["autoflash-recovery-CDEF"], target=target, kind=kind,
                                             source=source, own_network=True), [])
                self.assertEqual(self.judged([after], target=target, kind=kind, source=source,
                                             own_network=True), missing)
                # Once given the Wi-Fi there, and joined to the home network, it asks DHCP as anywhere.
                self.assertEqual(self.judged([after], ["autoflash-recovery-CDEF"], target=target, kind=kind,
                                             source=source, own_network=True,
                                             events=[{"event": "phase", "phase": "given-joined"}]), missing)
                self.assertEqual(self.judged([after], ["autoflash-recovery-CDEF"], target=target, kind=kind,
                                             source=source, own_network=True,
                                             events=[{"event": "phase", "phase": "give-wifi"}]), [])
        # As the runner settles the route (routes.route_source), from what the
        # run recorded: an update a newer bootloader sends through the helper
        # (update.BOOTLOADER, once firmware.json's bootloader is newer than one
        # the device has: images.EARLIER_BOOTLOADERS), a move put back onto the
        # firmware it came from, and one handed back to Tasmota's safeboot.
        for source, target, inputs in (("outdated", "esphome", {"update_bootloader": True}),
                                       ("outdated", "tasmota", {"update_bootloader": True}),
                                       ("tasmota", "tasmota", {"put_back": {"came_from": "tasmota"}}),
                                       ("tasmota", "tasmota", {"put_back": {"by": "hand-back"}})):
            with self.subTest(route=f"{source}>{target}", **inputs):
                after = device_names.firmware_name(self.MAC, target, kinds.SONOFF_S60)
                self.assertEqual(self.judged([after], target=target, source=source, **inputs), missing)
                self.assertEqual(self.judged(["autoflash-recovery-CDEF", after], target=target, source=source,
                                             **inputs), [])
        self.assertEqual(self.judged(["esphome-abcdef"], target="esphome", source="outdated",
                                     update_bootloader=False), [])
        # Only where the route ran it: a Beken device's moves between
        # converted firmwares, an update, Tasmota taken back from its own
        # safeboot; and with no route to ask, as for a readout.
        for kind, source, target, names in (
                (kinds.SONOFF_S61, "esphome", "openbeken", ["esphome-abcdef", "openbeken-abcdef"]),
                (kinds.SONOFF_S61, "openbeken", "sonoff", ["openbeken-abcdef", "wlan0"]),
                (kinds.SONOFF_S60, "outdated", "esphome", ["esphome-abcdef"]),
                (kinds.SONOFF_S60, "safeboot", "tasmota", ["tasmota-abcdef"]),
                (kinds.SONOFF_S61, None, "esphome", ["wlan0", "esphome-abcdef"]),
                (kinds.SONOFF_S61, "sonoff", "readout", ["wlan0"])):
            with self.subTest(kind=kind.key, route=f"{source}>{target}"):
                self.assertEqual(self.judged(names, target=target, kind=kind, source=source), [])

    def stopped(self, tmp, name, source, firmware, kind=kinds.SONOFF_S60, done=(), attempted=(), failed=(),
                began=()):
        """A run folder as the tool left it: its inputs, `done` steps,
        `attempted` ones as a destructive step is marked before it writes,
        `failed` ones after a write, and the "began" events of `began`."""
        state = RunState.open(Path(tmp) / "runs" / name)
        for key, value in {"device_kind": kind.key, "source": source, "firmware": firmware}.items():
            state.set_input(key, value)
        for step in done:
            state.mark(step, "done")
        for step in attempted:
            state.mark(step, "attempted", nothing_written=False)
        for step in failed:
            state.mark(step, "failed", error="made up")
        for step in began:
            output.write_event(state.path.parent / output.EVENTS, "began", step=step)
        return state.path.parent

    def test_a_run_stopped_while_sending_the_installer_is_not_taken_to_have_run_it(self):
        # Recorded as the tool did, run in the emulator: Tasmota to ESPHome,
        # Ctrl-C while L2 sent the installer (attempted, nothing more); the
        # device stayed on Tasmota, which every run after only put back.
        # Its one name is Tasmota's: no interim name to ask of it. Not shown
        # to have run it is all the record tells (the blind spot: a send that
        # did boot it, then was stopped), so the judge does not ask.
        tasmota = device_names.firmware_name(self.MAC, "tasmota", kinds.SONOFF_S60)
        interim = ["never asked DHCP as autoflash-recovery-CDEF, the interim firmware's name"]
        cases = (   # kind, source, firmware, sender, a step on the installer
            (kinds.SONOFF_S60, "tasmota", "esphome", "L2", "D5"),
            (kinds.SONOFF_S60, "esphome", "tasmota", "X3", "D5"),
            (kinds.SONOFF_S60, "sonoff", "tasmota", "C2", "C3"),
            (kinds.SONOFF_S20, "sonoff", "tasmota", "B2", "N1"),
            (kinds.SONOFF_S20, "tasmota", "sonoff", "L2", "R1"),
            (kinds.SONOFF_S20, "esphome", "sonoff", "X3", "R1"),
            (kinds.SONOFF_S61, "sonoff", "esphome", "B2", "N1"),
        )
        for kind, source, firmware, sender, after in cases:
            family = routes.FAMILIES[kind.family]
            route = [step for step, _, _ in family.steps_for(firmware, source)]
            self.assertIn(sender, route)
            before = route[:route.index(sender)]
            for how in ("attempted", "failed after a write", "done", "begun on it", "from it"):
                if how == "from it" and "installer" not in family.SOURCES:
                    continue   # the ESP8266 family has no route from the installer
                with self.subTest(kind=kind.key, route=f"{source}>{firmware}", how=how), \
                        tempfile.TemporaryDirectory() as tmp:
                    run = self.stopped(
                        tmp, "1", "installer" if how == "from it" else source, firmware, kind,
                        done=before + ([sender] if how == "done" else []),
                        attempted=[sender] if how == "attempted" else [],
                        failed=[sender] if how == "failed after a write" else [],
                        began=[after] if how == "begun on it" else [])
                    # The other run is a put-back, which began nothing on it.
                    other = self.stopped(tmp, "2", "safeboot" if kind.family == "espressif" else "sonoff",
                                         "tasmota" if kind.family == "espressif" else "sonoff", kind,
                                         done=("A0", "A5"))
                    reached = how in ("done", "begun on it", "from it")
                    self.assertEqual(fault_verdicts.ran_installer([run, other], kind), reached)
                    if kind is kinds.SONOFF_S60 and firmware == "esphome":
                        # What the suite judges: Tasmota's name was the only one.
                        self.assertEqual(fault_verdicts.name_problems(
                            self.MAC, kind, [tasmota], [], "tasmota", [run, other]), interim if reached else [])

    def test_a_run_with_no_route_recorded_ran_no_installer(self):
        # Gone, unreadable, or stopped before it chose a firmware.
        with tempfile.TemporaryDirectory() as tmp:
            runs = [Path(tmp) / name for name in ("gone", "spoilt", "unchosen")]
            (runs[1]).mkdir()
            (runs[1] / "autoflash-state.json").write_text("{", encoding="utf-8")
            RunState.open(runs[2]).set_input("device_kind", "sonoff-s60")
            self.assertFalse(fault_verdicts.ran_installer(runs, kinds.SONOFF_S60))
            RunState.open(runs[2]).set_input("firmware", "tasmota")
            self.assertFalse(fault_verdicts.ran_installer(runs, kinds.SONOFF_S60), "none of it done yet")
            RunState.open(runs[2]).mark("C2", "done")
            self.assertTrue(fault_verdicts.ran_installer(runs, kinds.SONOFF_S60), "from Sonoff's, by default")

    def test_the_names_kept_in_the_scenarios_notes(self):
        notes = {}
        self.assertEqual(fault_verdicts.names_judged(notes, self.MAC, kinds.SONOFF_S60, ["espressif"], ["x"], "tasmota"),
                         self.never("x") + ["its last name was espressif, not tasmota's (tasmota-abcdef)"])
        self.assertEqual(notes, {"names": ["espressif"], "networks": ["x"]})

    def test_repeats_in_a_row_folded(self):
        self.assertEqual(fault_verdicts.folded(["a", "a", "b", "a", "a"]), ["a", "b", "a"])
        self.assertEqual(fault_verdicts.folded(iter(())), [])

    def test_without_its_mac_nothing_judged_which_is_a_problem(self):
        for mac in (None, "", "12:34"):
            with self.subTest(mac=mac):
                self.assertEqual(self.judged(["anything"], target="openbeken", kind=kinds.SONOFF_S61, mac=mac),
                                 ["its MAC unknown, so none of its names judged"])
        # However it is written.
        for mac in ("12-34-56-AB-CD-EF", "123456ABCDEF"):
            with self.subTest(mac=mac):
                self.assertEqual(self.judged(["tasmota-abcdef"], mac=mac), [])

    def test_every_suite_judges_names_here(self):
        root = Path(fault_verdicts.__file__).resolve().parents[2]
        for suite in ("tools/espressif/emulator/fault_suite.py", "tools/beken/emulator/fault_suite.py"):
            with self.subTest(suite=suite):
                text = (root / suite).read_text(encoding="utf-8")
                self.assertIn("fault_verdicts.names_judged(", text)
                self.assertIn("fault_verdicts.dhcp_names(", text)


class KeepLogTests(unittest.TestCase):
    """A log the emulator adds to across scenarios, kept with the scenario's own part."""

    def kept(self, text, start=0, most=None, there=True):
        with tempfile.TemporaryDirectory() as tmp:
            source, kept = Path(tmp, "stub.log"), Path(tmp, "folder", "stub.log")
            if there:
                source.write_bytes(text)
            fault_verdicts.keep_log(source, kept, start, most)
            return kept.read_bytes() if kept.exists() else None

    def test_from_where_the_scenario_began(self):
        self.assertEqual(self.kept(b"before\nours\n", start=7), b"ours\n")

    def test_all_of_a_log_begun_again(self):
        self.assertEqual(self.kept(b"new\n", start=100), b"new\n")

    def test_at_most_its_end(self):
        self.assertEqual(self.kept(b"0123456789", start=2, most=3), b"789")

    def test_nothing_for_a_log_not_there(self):
        self.assertIsNone(self.kept(b"", there=False))


class EvidenceTests(unittest.TestCase):
    def test_a_failures_records_are_kept_whole_but_its_firmware_images(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            records, folder = Path(directory) / "devices", Path(directory) / "logs/s"
            backup = records / "12-34-56-ab-cd-ef/sonoff-backup"
            backup.mkdir(parents=True)
            for name in ("backup.json", "flash.bin", "stock-app-1.0.2.rbl"):
                (backup / name).write_text("x", encoding="utf-8")
            fault_verdicts.keep_evidence(records, folder)
            self.assertEqual(sorted(path.name for path in (folder / "evidence").rglob("*") if path.is_file()),
                             ["backup.json"])


class ElsewhereTests(unittest.TestCase):
    """A device taken elsewhere: this computer's records of its runs taken
    away (as_on_another_computer), and the run that carries it on judged
    (elsewhere_problem)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.records = self.root / "devices"
        device = self.records / "12-34-56-ab-cd-ef"
        (device / "runs" / "1").mkdir(parents=True)
        (device / "runs" / "1" / "run.log").write_text("a run\n")
        (device / "sonoff-backup").mkdir()
        (device / "sonoff-backup" / "flash.bin").write_bytes(b"F" * 64)
        (device / "sonoff-backup" / "flash.bin").chmod(0o400)
        (device / "device.json").write_text("{}")

    def test_runs_and_backups_are_kept_then_taken_away(self):
        kept = self.root / "kept"
        taken = fault_verdicts.as_on_another_computer(self.records, kept)
        self.assertEqual(sorted(taken), ["12-34-56-ab-cd-ef/device.json", "12-34-56-ab-cd-ef/runs",
                                         "12-34-56-ab-cd-ef/sonoff-backup"])
        self.assertEqual((kept / "12-34-56-ab-cd-ef/sonoff-backup/flash.bin").read_bytes(), b"F" * 64)
        self.assertEqual((kept / "12-34-56-ab-cd-ef/runs/1/run.log").read_text(), "a run\n")
        # The device's record too (its eWeLink identity, model, stock version): the
        # computer carrying on must find its own, not the first one's.
        self.assertEqual((kept / "12-34-56-ab-cd-ef/device.json").read_text(), "{}")
        device = self.records / "12-34-56-ab-cd-ef"
        self.assertEqual(list(device.iterdir()), [])

    def test_each_rule_is_closed_as_it_was_opened(self):
        # A Windows rule by the name it was added under, a macOS one by its program.
        from tools.autoflash import hostsys
        rules = [hostsys.FirewallRule("windows", "192.0.2.50", [8088], {"name": "autoflash-x"}),
                 hostsys.FirewallRule("macos", "192.0.2.50", [8088], {"program": "/usr/bin/python3.12"})]
        state = self.records / "12-34-56-ab-cd-ef" / "runs" / "1" / "autoflash-state.json"
        state.write_text(json.dumps({"inputs": {"firewall_rules": [rule.to_json() for rule in rules]}}),
                         encoding="utf-8")
        closed = []
        fault_verdicts.go_elsewhere(self.records, self.root / "kept", closed.append)
        self.assertEqual(closed, [["netsh", "advfirewall", "firewall", "delete", "rule", "name=autoflash-x 192.0.2.50"],
                                  ["/usr/libexec/ApplicationFirewall/socketfilterfw", "--remove",
                                   "/usr/bin/python3.12"]])

    def test_a_device_with_nothing_but_its_record_has_it_kept(self):
        device = self.records / "12-34-56-ab-cd-00"
        device.mkdir()
        (device / "device.json").write_text('{"model": "x"}')
        fault_verdicts.as_on_another_computer(self.records, self.root / "kept")
        self.assertEqual((self.root / "kept/12-34-56-ab-cd-00/device.json").read_text(), '{"model": "x"}')

    def test_a_first_computers_record_left_behind_is_an_error(self):
        real = shutil.rmtree
        with mock.patch.object(fault_verdicts.shutil, "rmtree", side_effect=lambda path: None
                               if Path(path).name == "runs" else real(path)), \
                self.assertRaisesRegex(OSError, "still there: 12-34-56-ab-cd-ef/runs"):
            fault_verdicts.as_on_another_computer(self.records, self.root / "kept")

    def test_going_elsewhere_closes_the_rules_left_open_first(self):
        from tools.autoflash.hostsys import FirewallRule
        rule = FirewallRule("ufw", "192.0.2.50", [8088], {"name": "autoflash"})
        state = self.records / "12-34-56-ab-cd-ef" / "runs" / "1" / "autoflash-state.json"
        state.write_text(json.dumps({"inputs": {"firewall_rules": [rule.to_json()]}}), encoding="utf-8")
        closed = []
        taken = fault_verdicts.go_elsewhere(self.records, self.root / "kept", closed.append)
        self.assertEqual(closed, [["ufw", "delete", "allow", "from", "192.0.2.50", "to", "any", "port", "8088",
                                   "proto", "tcp"]])
        self.assertIn("12-34-56-ab-cd-ef/runs", taken)
        # A computer that cannot close them is said, its records left where they are.
        state = self.records / "12-34-56-ab-cd-ef" / "runs" / "2" / "autoflash-state.json"
        state.parent.mkdir(parents=True)
        state.write_text(json.dumps({"inputs": {"firewall_rules": [rule.to_json()]}}), encoding="utf-8")
        with self.assertRaisesRegex(OSError, "nothing to close them"):
            fault_verdicts.go_elsewhere(self.records, self.root / "kept", None)
        self.assertTrue(state.is_file())

    def test_a_device_with_no_runs_here_has_its_backup_taken_all_the_same(self):
        # And taken away again: kept beside what an earlier time kept.
        kept = self.root / "kept"
        other = self.records / "12-34-56-ab-cd-00" / "sonoff-backup"
        other.mkdir(parents=True)
        (other / "flash.bin").write_bytes(b"O")
        (self.records / "12-34-56-ab-cd-00" / "runs").touch()   # not a folder: passed over
        (kept / "12-34-56-ab-cd-00" / "sonoff-backup").mkdir(parents=True)
        taken = fault_verdicts.as_on_another_computer(self.records, kept)
        self.assertIn("12-34-56-ab-cd-00/sonoff-backup", taken)
        self.assertIn("12-34-56-ab-cd-ef/sonoff-backup", taken)
        self.assertEqual((kept / "12-34-56-ab-cd-00/sonoff-backup/flash.bin").read_bytes(), b"O")

    def test_the_firewall_rules_runs_left_open_are_found(self):
        from tools.autoflash.hostsys import FirewallRule
        rule = FirewallRule("ufw", "192.0.2.50", [8088, 8089], {"name": "autoflash"})
        state = self.records / "12-34-56-ab-cd-ef" / "runs" / "1" / "autoflash-state.json"
        state.write_text(json.dumps({"inputs": {"firewall_rules": [rule.to_json()]}}), encoding="utf-8")
        (self.records / "12-34-56-ab-cd-ef" / "runs" / "2").mkdir()
        (self.records / "12-34-56-ab-cd-ef" / "runs" / "2" / "autoflash-state.json").write_text("{", encoding="utf-8")
        self.assertEqual(fault_verdicts.open_firewall_rules(self.records), [rule])

    def test_a_backup_not_copied_whole_is_never_taken_away(self):
        real = shutil.copytree

        def spoilt(source, target, *args, **kwargs):
            real(source, target, *args, **kwargs)
            for path in Path(target).rglob("flash.bin"):
                path.chmod(0o600)
                path.write_bytes(b"spoilt")
        with mock.patch.object(fault_verdicts.shutil, "copytree", side_effect=spoilt), \
                self.assertRaisesRegex(OSError, "not copied whole"):
            fault_verdicts.as_on_another_computer(self.records, self.root / "kept")
        self.assertTrue((self.records / "12-34-56-ab-cd-ef/sonoff-backup/flash.bin").is_file())

    def judge(self, text, target="esphome", step="I1"):
        return fault_verdicts.elsewhere_problem(text, target, self.records, step)

    def test_a_whole_backup_is_wanted_where_sonoffs_firmware_was_still_whole(self):
        from tools.autoflash import run_record
        said = f"    {fault_verdicts.CARRIED_BY_RECORD}: to ESPHome\nFirmware:   ESPHome    From: x\n"
        fault_verdicts.as_on_another_computer(self.records, self.root / "kept")
        (self.records / "12-34-56-ab-cd-ef" / "partial-backup-20261124-120000").mkdir(parents=True)
        self.assertIsNone(self.judge(said))   # past D5, the record saying it written over
        self.assertEqual(self.judge(said, step="C3"), "FAIL-NO-BACKUP")
        self.assertEqual(self.judge(said + f"    {run_record.WHOLE_HERE}\n", step="D5"), "FAIL-NO-BACKUP")
        (self.records / "12-34-56-ab-cd-ef" / "sonoff-backup").mkdir()
        self.assertIsNone(self.judge(said, step="C3"))
        self.assertIsNone(self.judge(said + f"    {run_record.WHOLE_HERE}\n", step="D5"))

    def test_a_run_carried_on_to_its_firmware_with_a_backup_passes(self):
        said = f"    {fault_verdicts.CARRIED_BY_RECORD}: to ESPHome\nFirmware:   ESPHome    From: x\n"
        self.assertIsNone(self.judge(said))
        partial = self.records / "12-34-56-ab-cd-ef" / "partial-backup-20261124-120000"
        fault_verdicts.as_on_another_computer(self.records, self.root / "kept")
        self.assertEqual(self.judge(said), "FAIL-NO-BACKUP")
        partial.mkdir()
        self.assertIsNone(self.judge(said))

    def test_asked_not_carried_or_on_another_firmware_fails(self):
        carried = f"{fault_verdicts.CARRIED_BY_RECORD}: to ESPHome\n"
        self.assertEqual(self.judge(carried + "? Which firmware should the device have"), "FAIL-ASKED-FIRMWARE")
        self.assertEqual(self.judge("an unattended run needs to be told which firmware"), "FAIL-ASKED-FIRMWARE")
        self.assertEqual(self.judge("Firmware:   ESPHome\n"), "FAIL-NOT-CARRIED")
        self.assertEqual(self.judge(carried + "Firmware:   Tasmota\n"), "FAIL-WRONG-FIRMWARE")
        # As a recording has the report: its colours left out.
        self.assertEqual(self.judge(carried + "\x1b[1mFirmware:\x1b[0m   \x1b[32mTasmota\x1b[0m   From: x\n"),
                         "FAIL-WRONG-FIRMWARE")


class RecordingTests(unittest.TestCase):
    def test_each_runs_recording_is_kept_beside_the_scenario(self):
        # The emulator's own copies go when its next scenario begins: seen,
        # only the last scenario's recording was left to replay.
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as directory:
            work, kept = Path(directory) / "work", Path(directory) / "logs/scenario-screens"
            for name, drawn in (("20261109-000339", b"first run"), ("20261109-000607", b"second run")):
                (work / "captures/unattended" / name).mkdir(parents=True)
                (work / "captures/unattended" / name / "screen.raw").write_bytes(drawn)
            output = ("--- run\nKept in captures/unattended/20261109-000339/: screen.ansi (cat it), screen.txt, screen.raw\n"
                      "--- run\nKept in /work/captures/unattended/20261109-000607/: screen.ansi (cat it), screen.txt, "
                      "screen.raw\n--- run\nKept in captures/unattended/gone/: screen.ansi (cat it)\n")
            found = fault_verdicts.keep_recordings(output, work, kept)
            self.assertEqual([path.name for path in found], ["run-1.raw", "run-2.raw"])
            self.assertEqual((kept / "run-2.raw").read_bytes(), b"second run")


class ReportLabelTests(unittest.TestCase):
    def test_the_checks_are_read_however_the_report_said_them(self):
        # Shorter, and in two columns, since 3.0.0; an earlier release's runs
        # (the legacy scenarios) say it as before.
        for log, said in (("[10:00:02]     Checks passed: False\n", "False"),
                          ("[10:00:02]     Setup network: No                      Checks:   False\n", "False"),
                          ("[10:00:02]     Setup network: No                      Checks:   Fail\n", "Fail")):
            with self.subTest(log=log):
                self.assertEqual(fault_verdicts.checks_problem(log, "tasmota"),
                                 f"Checks passed: {said}; Relay: not said")
        # Pass, as 3.0.0 says it, as True did before.
        self.assertIsNone(fault_verdicts.checks_problem(
            "[10:00:02]     Setup network: No                      Checks:   Pass\n", "tasmota"))


class VerdictOrderTests(unittest.TestCase):
    def test_verdicts_rank_from_a_pass_to_a_scenario_that_tested_nothing(self):
        ranked = ["PASS", "NO-TRAFFIC", "FAIL-SCREEN", "FAIL-UNEXPECTED", "BRICK", "NOT-FIRED", "HARNESS-ERROR"]
        ranks = [fault_verdicts.verdict_rank(verdict) for verdict in ranked]
        self.assertEqual(ranks, sorted(ranks))
        self.assertEqual(len(set(ranks)), len(ranks))

    def test_a_verdict_not_in_the_order_ranks_as_a_failure(self):
        self.assertEqual(fault_verdicts.verdict_rank("FAIL-SOMETHING-NEW"), fault_verdicts.verdict_rank("FAIL"))
        self.assertEqual(fault_verdicts.verdict_rank("LEFTOVER"), fault_verdicts.verdict_rank("FAIL"))
        self.assertEqual(fault_verdicts.verdict_rank("FAIL-SCREEN: shown twice"),
                         fault_verdicts.verdict_rank("FAIL-SCREEN"))

    def test_the_gate_sets_name_verdicts_in_the_order_and_never_overlap(self):
        named = {name for names in fault_verdicts.VERDICT_ORDER for name in names}
        self.assertEqual(fault_verdicts.NEVER_ACCEPTED, {"BRICK", "FAIL-UNEXPECTED"})
        self.assertLessEqual(fault_verdicts.NEVER_ACCEPTED | fault_verdicts.TESTED_NOTHING, named)
        self.assertFalse(fault_verdicts.NEVER_ACCEPTED & fault_verdicts.TESTED_NOTHING)
        for name in ("NOT-REACHED", "MISTIMED", "NOT-FIRED", "NO-STEP", "NO-INTERNET", "NOT-READY",
                     "HARNESS-ERROR", "ERROR", "OOM-KILLED", "OOM-CAP-TOO-LOW", fault_verdicts.EMULATOR_RESTARTED,
                     fault_verdicts.EMULATOR_LOST_AGAIN, fault_verdicts.EMULATOR_STOPPED):
            self.assertIn(name, fault_verdicts.TESTED_NOTHING)

    def test_an_emulator_killed_for_its_memory_cap_or_lost_tested_nothing(self):
        # What followed the kill was the cap's doing: no better than the
        # suite's own error, and never taken for a failure of the tool's.
        for name in ("OOM-KILLED", "OOM-CAP-TOO-LOW", fault_verdicts.EMULATOR_RESTARTED, fault_verdicts.EMULATOR_LOST_AGAIN,
                     fault_verdicts.EMULATOR_STOPPED):
            self.assertEqual(fault_verdicts.verdict_rank(name), fault_verdicts.verdict_rank("HARNESS-ERROR"))
            self.assertGreater(fault_verdicts.verdict_rank(name), fault_verdicts.verdict_rank("BRICK"))
            self.assertTrue(fault_verdicts.verdict_in(name, fault_verdicts.TESTED_NOTHING))
            self.assertFalse(fault_verdicts.verdict_in(name, fault_verdicts.NEVER_ACCEPTED))

    def test_a_verdict_is_in_a_gate_set_by_its_first_word(self):
        self.assertTrue(fault_verdicts.verdict_in("BRICK: no boot", fault_verdicts.NEVER_ACCEPTED))
        self.assertTrue(fault_verdicts.verdict_in("not-fired", fault_verdicts.TESTED_NOTHING))
        self.assertFalse(fault_verdicts.verdict_in("EXPECTED-BRICK", fault_verdicts.NEVER_ACCEPTED))
        self.assertFalse(fault_verdicts.verdict_in(None, fault_verdicts.TESTED_NOTHING))

    def test_the_done_verdicts_rank_with_a_pass_or_just_after(self):
        # But for one done only because a run again would test nothing again
        # (OOM-CAP-TOO-LOW, waiting for its cap to be raised; EMULATOR-LOST-AGAIN,
        # an emulator lost twice in a row).
        for verdict in fault_verdicts.DONE - fault_verdicts.TESTED_NOTHING:
            self.assertLessEqual(fault_verdicts.verdict_rank(verdict), fault_verdicts.verdict_rank("NO-TRAFFIC"))
        self.assertEqual(fault_verdicts.DONE & fault_verdicts.TESTED_NOTHING, {"OOM-CAP-TOO-LOW", "EMULATOR-LOST-AGAIN"})


class DoneTests(unittest.TestCase):
    def test_a_pass_from_before_faults_came_at_points_is_run_again(self):
        # Timed by a share of a step's usual length, it may have landed
        # elsewhere than its name says.
        self.assertFalse(fault_verdicts.done({"id": "a>b:C3:outage-5", "verdict": "PASS"}))
        self.assertTrue(fault_verdicts.done({"id": "a>b:C3:outage-5", "verdict": "PASS", fault_verdicts.POINTS: True}))
        self.assertTrue(fault_verdicts.done({"id": "x", "verdict": "NO-TRAFFIC", fault_verdicts.POINTS: True}))
        self.assertFalse(fault_verdicts.done({"id": "x", "verdict": "NOT-REACHED", fault_verdicts.POINTS: True}))
        # A cut that landed inside the bootloader's write: right, and done.
        self.assertTrue(fault_verdicts.done({"id": "x", "verdict": "EXPECTED-BRICK", fault_verdicts.POINTS: True}))

    def test_a_brick_is_done_only_inside_a_window(self):
        self.assertIn(fault_verdicts.brick_verdict(True), fault_verdicts.DONE)
        self.assertIn(fault_verdicts.brick_verdict(False), fault_verdicts.NEVER_ACCEPTED)
        self.assertNotIn(fault_verdicts.brick_verdict(False), fault_verdicts.DONE)


class FaultsJudgedAlikeTests(unittest.TestCase):
    """What both suites share of a fault: not_fired, handling_problem, the
    corrupt filters and the meter a run's kind demands."""

    def test_a_fault_never_applied_or_never_seen_is_not_fired(self):
        notes_of = {"fallback": "joined_own_network"}
        self.assertTrue(fault_verdicts.not_fired("outage", 60, {"not_applied": ["x"]}, notes_of))
        self.assertFalse(fault_verdicts.not_fired("outage", 60, {}, notes_of))
        self.assertTrue(fault_verdicts.not_fired("fallback", None, {}, notes_of))
        self.assertFalse(fault_verdicts.not_fired("fallback", None, {"joined_own_network": 1}, notes_of))
        # A note named for the fault and its argument beats one for the fault.
        both = {("ownnet", "cut"): "cut_after_upload", "ownnet": "wifi_given"}
        self.assertTrue(fault_verdicts.not_fired("ownnet", "cut", {"wifi_given": True}, both))

    def test_a_readdress_fired_only_once_the_device_was_given_another_address(self):
        moved = {"moved_from": "10.0.0.50", "moved_to": "10.0.0.55"}
        self.assertFalse(fault_verdicts.not_fired("readdress", "new", moved, {}))
        for notes in ({}, {"moved_from": "10.0.0.50"}, {"moved_to": "10.0.0.55"},
                      {**moved, "moved_to": "10.0.0.50"}, {**moved, "not_applied": ["x"]}):
            self.assertTrue(fault_verdicts.not_fired("readdress", "new", notes, {}), notes)

    def handling(self, fault, arg, notes=None, done=True, runs=1, readout=False, texts=()):
        return fault_verdicts.handling_problem(fault, arg, notes or {}, done, runs, readout, lambda: list(texts))

    def test_the_handling_of_each_fault(self):
        self.assertEqual(self.handling("ctrlc", "once", runs=2), "FAIL-STOPPED")
        self.assertIsNone(self.handling("ctrlc", "once", runs=1))
        self.assertEqual(self.handling("ctrlc", "countdown", {"countdown_pressed": True}), "FAIL-NOT-STOPPED")
        self.assertIsNone(self.handling("ctrlc", "countdown", {"countdown_pressed": True}, runs=2))
        self.assertEqual(self.handling("hangup", "continue", readout=True), "FAIL-NOT-STOPPED")
        self.assertEqual(self.handling("second", "run"), "FAIL-NOT-REFUSED")
        self.assertEqual(self.handling("second", "run", {"second_refused": 1}, runs=2), "FAIL-DISTURBED")
        self.assertIsNone(self.handling("second", "run", {"second_refused": 1}, done=False, runs=2))

    def test_a_hangup_carried_on_must_say_why_it_stopped_but_a_readout_never_is(self):
        said = [run_log("one"), run_log("two")]
        self.assertEqual(self.handling("hangup", "continue", runs=2, texts=said), "FAIL-NO-NOTE")
        self.assertIsNone(self.handling("hangup", "continue", runs=2, texts=said, readout=True))
        noted = [run_log("one"), run_log(f"carrying on: stopped {fault_verdicts.WINDOW_CLOSED}")]
        self.assertIsNone(self.handling("hangup", "continue", runs=2, texts=noted))

    def test_a_corrupt_filter_changes_a_packet_of_its_length_band_in_every(self):
        words = fault_verdicts.corrupt_filter("0x0080", "0xff80", 7)
        self.assertIn("0x0080", words)
        self.assertEqual(words[words.index("determ") + 2], "7")
        self.assertEqual(len(fault_verdicts.LENGTHS), 9)

    def test_the_packets_the_filters_changed_are_counted_from_both_ways(self):
        shown = ("filter parent ffff: protocol ip pref 10 u32\n action order 1: pedit action pipe\n"
                 " Sent 4096 bytes 3 pkt (dropped 0)\n"
                 "filter parent ffff: protocol ip pref 20 u32\n action order 1: pedit action pipe\n"
                 " Sent 100 bytes 2 pkt (dropped 0)\n")
        self.assertEqual(fault_verdicts.corrupted_packets(shown), 5)
        self.assertEqual(fault_verdicts.corrupted_packets(""), 0)
        self.assertEqual(fault_verdicts.corrupted_note(shown, None), "3 packet(s), 4096 bytes, to the device; "
                                                                     "2 packet(s), 100 bytes, from the device, "
                                                                     "of any the step sent")
        self.assertEqual(fault_verdicts.corrupted_note("", {"what": "backup", "percent": 5}), "nothing")

    def test_the_note_says_what_the_packets_were_chosen_from_not_what_moved_meanwhile(self):
        """Seen at D5: packets from the device said to be of the bootloader sent to it, told only once the
        filters, which took any packet, were on."""
        shown = "filter protocol ip pref 21 u32\n pedit\n Sent 634 bytes 1 pkt"
        said = "1 packet(s), 634 bytes, from the device, of "
        bootloader = {"what": "bootloader", "percent": 100}
        backup = {"what": "backup", "percent": 5}
        for chosen, last, of in ((None, bootloader, "any the step sent"),
                                 (backup, {"what": "backup", "percent": 25}, "backup, 25% of it told as moved"),
                                 (backup, bootloader, "backup, 5% of it told as moved"),
                                 ({**backup, "port": 8088}, None, "backup from port 8088, 5% of it told as moved")):
            with self.subTest(chosen=chosen, last=last):
                self.assertEqual(fault_verdicts.corrupted_note(shown, chosen, last), said + of)

    BEGAN, DONE = {"at": 1.0, "event": "began", "step": "X3"}, {"at": 9.0, "event": "done", "step": "X3"}
    MOVED = {"at": 2.0, "event": "moved", "what": "helper", "percent": 5}

    def corrupted(self, shown, events, chosen=None):
        """What a corrupt fault notes of a step, and what the scenario comes to of it."""
        notes = {}
        fault_verdicts.note_corrupted(notes, shown, chosen, events, {"event": "done", "step": "X3"})
        return fault_verdicts.untried({"fault": "corrupt", "arg": "once", "step": "X3"}, notes, {}, list)

    def test_a_packet_changed_once_the_step_was_over_never_counts(self):
        """The filters stayed on the next step's packets till the next look, and one changed there passed."""
        changed = "pref 12 u32\n pedit\n Sent 1500 bytes 1 pkt\nlooked {}\n"
        after = {"at": 9.1, "event": "began", "step": "R1"}
        events = [self.BEGAN, self.MOVED, self.DONE, after]
        self.assertIsNone(self.corrupted(changed.format(8.9), events, self.MOVED))
        self.assertEqual(self.corrupted(changed.format(9.05), events, self.MOVED), "MISTIMED")
        self.assertIsNone(self.corrupted(changed.format(9.05), [self.BEGAN, self.MOVED], self.MOVED))

    def test_a_step_whose_data_went_by_untouched_is_run_again_and_one_that_moves_none_is_done(self):
        """Its data over before the filters were on, a step that moved some was NO-TRAFFIC, done for good."""
        nothing = "looked 5.0\n"
        self.assertEqual(self.corrupted(nothing, [self.BEGAN, self.MOVED, self.DONE], self.MOVED), "NOT-FIRED")
        # Told only once the filters were on.
        self.assertEqual(self.corrupted(nothing, [self.BEGAN, self.MOVED, self.DONE]), "NOT-FIRED")
        self.assertEqual(self.corrupted(nothing, [self.BEGAN, self.DONE]), "NO-TRAFFIC")
        self.assertEqual(self.corrupted(nothing, [
            self.BEGAN, self.DONE, {"at": 9.1, "event": "began", "step": "R1"}, {**self.MOVED, "at": 9.2}]), "NO-TRAFFIC")
        self.assertNotIn("NOT-FIRED", fault_verdicts.DONE)

    def test_the_filters_are_looked_at_from_inside_and_taken_off_as_one_has_changed_a_packet(self):
        with tempfile.TemporaryDirectory() as tmp:
            tc, calls = Path(tmp, "tc"), Path(tmp, "calls")
            tc.write_text(f"""#!/bin/sh
echo "$*" >> {calls}
[ "$(grep -c show {calls})" -ge 5 ] && [ "$6" = egress ] || exit 0
printf 'filter protocol ip pref 12 u32\\n action order 1: gact\\n Sent 9000 bytes 7 pkt\\n'
printf ' action order 2: pedit action pipe\\n Sent 1500 bytes 1 pkt (dropped 0)\\n'
""", encoding="utf-8")
            tc.chmod(0o755)
            began = time.time()
            shown = subprocess.run(["sh", "-c", fault_verdicts.corrupt_look("tap0", "tc off")], text=True, check=True,
                                   capture_output=True, env={**os.environ, "PATH": f"{tmp}:{os.environ['PATH']}"}).stdout
            asked = calls.read_text(encoding="utf-8").splitlines()
        self.assertEqual(asked[-1], "off")
        self.assertEqual(asked.count("off"), 1)
        self.assertEqual(fault_verdicts.corrupted_packets(shown), 1)
        self.assertTrue(began <= float(fault_verdicts.LOOKED.search(shown)[1]) <= time.time())

    def test_a_fault_in_the_end_of_run_check_that_no_run_waited_out_missed_it(self):
        """Seen on a device with no meter: its check over in 0.2 s, the device off once its run had ended, PASS."""
        check, answered = {"event": "phase", "phase": output.END_CHECK}, {"event": "answered", "seconds": 25}
        run, ended = {"event": "run"}, {"event": "ended"}
        for name, events, missed in (
                ("waited for in it", [run, check, answered, ended], False),
                ("waited for in no run", [run, check, ended], True),
                ("no run", [], True),
                # Seen: 1 s to answer the check's first ask, before the point the fault comes by.
                ("slow to answer before it", [run, answered, check, ended], True),
                ("slow in the next run, before its check", [run, check, ended, run, answered, ended], True)):
            with self.subTest(name):
                self.assertEqual(fault_verdicts.end_check_missed(events), missed)
        for step, said in (("end", "NOT-FIRED"), ("F4", None)):
            self.assertEqual(fault_verdicts.untried({"fault": "outage", "arg": 30, "step": step}, {}, {},
                                                    lambda: [run, check, ended]), said)

    def test_why_a_scenario_proves_nothing(self):
        for fault, arg, notes, said in (
                ("outage", 30, {}, None), ("outage", 30, {"not_applied": ["x"]}, "NOT-FIRED"),
                ("outage", 30, {"not_reached": "B2 at 40"}, "NOT-REACHED"), ("outage", 30, {"mistimed": "late"}, "MISTIMED"),
                ("double", "outage-30", {}, "NOT-FIRED"),
                ("double", "outage-30", {fault_verdicts.SECOND_CUT: True}, None),
                ("ctrlc", "countdown", {}, "NOT-FIRED"), ("ctrlc", "countdown", {"countdown_pressed": True}, None),
                ("corrupt", "once", {"corrupted_packets": 2}, None)):
            with self.subTest(fault=fault, arg=arg, notes=notes):
                self.assertEqual(fault_verdicts.untried({"fault": fault, "arg": arg, "step": "B2"}, notes, {}, list), said)

    def test_a_device_converted_by_the_run_its_fault_ends_had_no_fault(self):
        """Seen: E1:cancel-continue, Ctrl-C twice as the run finished, passed in one run."""
        for fault, runs, said in (("cancel", 1, "NOT-FIRED"), ("cancel", 2, None), ("crash", 1, "NOT-FIRED"),
                                  ("crash", None, None), ("outage", 1, None)):
            with self.subTest(fault=fault, runs=runs):
                self.assertEqual(fault_verdicts.untried({"fault": fault, "arg": 1, "step": "B2"}, {}, {}, list, runs), said)

    def test_a_run_that_obeyed_neither_of_two_ctrl_c_is_a_failure_and_one_that_answered_the_first_is_not(self):
        """Seen: the first at a stage's end, answered there, the second a first again: a run to make again."""
        pressed = "[23:59:{}] " + output.CTRL_C_LOGGED + "\n"
        # As it answers the first, its heading as it is forgotten, and its end some lines later.
        asked = f"[23:59:59] -- {prompts.AFTER_CTRL_C}\n"
        carried_on = f"{asked}[23:59:59] Carrying on after K1: {output.CTRL_C_NOT_CONFIRMED}.\n"
        started = "=== run started\n"
        rule_left = "[00:00:01] The temporary firewall rule was not removed (Ctrl-C); remove it with:\n"
        report_cut = "[00:00:01] Ctrl-C again as the report was put together: what it waited for was cut short.\n"
        first, second = pressed.format(58), "[00:00:00] " + output.CTRL_C_LOGGED + "\n"
        sc = {"fault": "cancel", "arg": "continue", "step": "B2"}
        for log, runs, untried, wrong in (
                (first + second, 1, None, "FAIL-NOT-STOPPED"),
                (first + second + carried_on, 1, None, "FAIL-NOT-STOPPED"),   # taken for one, asked about after both
                (first + carried_on + second, 1, "NOT-FIRED", None),
                (first + asked + second + carried_on[len(asked):], 1, "NOT-FIRED", None),   # forgotten: a first again
                (first + second + rule_left, 1, "NOT-FIRED", None),           # taken on its way out
                # It went on, and stopped for another reason: the next run converted the device.
                (first + second + started + "Converted\n", 2, None, "FAIL-NOT-STOPPED"),
                (first + started + second, 2, None, None),                    # one in each of two runs
                (first + second + report_cut, 1, "NOT-FIRED", None),          # the device converted already
                (first + second + "[00:00:00] Stopped with Ctrl-C.\n", 1, "NOT-FIRED", None),
                (pressed.format(40) + second, 1, "NOT-FIRED", None),          # too far apart to be two
                (first, 1, "NOT-FIRED", None), (first + second, 2, None, "FAIL-NOT-STOPPED")):
            with self.subTest(log=log, runs=runs):
                fault_verdicts.note_ctrl_c_ignored("cancel", notes := {}, [log])
                self.assertEqual(fault_verdicts.untried(sc, notes, {}, list, runs), untried)
                self.assertEqual(None if untried else fault_verdicts.handling_problem(
                    "cancel", "continue", notes, True, runs, False, list), wrong)
        late = {"ctrl_c_ignored": True, "mistimed": "late"}
        self.assertIsNone(fault_verdicts.untried(sc, late, {}, list, 1))   # wherever they came, it obeyed neither

    def test_the_words_a_second_ctrl_c_is_known_taken_by_are_the_tools(self):
        root = Path(fault_verdicts.__file__).parents[1] / "autoflash"
        left = (root / "firewall.py").read_text(encoding="utf-8")   # its words in two pieces, the second for a Ctrl-C
        self.assertRegex(left, r'was not removed"\s+\+ \(" \(Ctrl-C\)" if isinstance\(exc, KeyboardInterrupt\)')
        self.assertTrue(fault_verdicts.CTRL_C_TAKEN.search("was not removed (Ctrl-C)"))
        for said, name in (("Stopped with Ctrl-C", "cli.py"), ("Stopped with Ctrl-C", "readout.py"),
                           ("Ctrl-C again as the report", "report.py")):
            with self.subTest(name):
                self.assertIn(said, (root / name).read_text(encoding="utf-8"))
                self.assertTrue(fault_verdicts.CTRL_C_TAKEN.search(said))

    def test_the_disk_stays_full_until_the_run_says_so_or_is_over_its_last_words_counted(self):
        full = f"OSError: [Errno 27] {fault_verdicts.NO_ROOM}"
        for said, over, refused in ((["", full], [False, False], True), (["", ""], [False, True], False),
                                    ([full], [True], True)):
            words, ends = iter(said), iter(over)
            with self.subTest(said=said, over=over), mock.patch.object(fault_verdicts.time, "sleep"):
                self.assertEqual(fault_verdicts.until_refused(lambda: next(words), lambda: next(ends)), refused)

    def test_a_disk_no_file_was_refused_on_is_let_go_after_its_limit(self):
        now = [1000.0]
        with mock.patch.object(fault_verdicts.time, "monotonic", side_effect=lambda: now[0]), \
                mock.patch.object(fault_verdicts.time, "sleep", side_effect=lambda s: now.__setitem__(0, now[0] + s)):
            self.assertFalse(fault_verdicts.until_refused(lambda: "", lambda: now[0] > 1e6))
        self.assertEqual(now[0], 1000.0 + fault_verdicts.DISKFULL_WAIT)

    def test_a_transfers_packets_alone_are_changed_its_own_way_and_a_still_steps_either_way(self):
        def ways(what):
            return {way for way, _, _ in fault_verdicts.corrupt_filters(what and {"what": what, "percent": 5})}
        self.assertEqual([ways("tasmota.bin.gz"), ways("backup"), ways("read"), ways(None)],
                         [{"egress"}, {"ingress"}, {"ingress"}, {"egress", "ingress"}])
        # A request, or a small answer, is shorter than 512 bytes.
        shortest = [words for _, _, words in fault_verdicts.corrupt_filters({"what": "tasmota.bin.gz", "percent": 5})]
        self.assertFalse([words for words in shortest if "0x0080" in words or "0x0100 0xff00" in words])
        self.assertIn("0x0200 0xfe00", shortest[0])
        self.assertFalse([words for words in shortest if "sport" in words])
        # One the device fetches: those from the port it is served from, no other the computer sends it.
        served = fault_verdicts.corrupt_filters({"what": "firmware", "percent": 5, "port": 8090})
        self.assertTrue(all("match ip sport 8090 0xffff action" in words for _, _, words in served))

    def test_the_meter_demanded_is_of_the_kind_the_run_converted(self):
        state = {"inputs": {"device_kind": kinds.SONOFF_S60.key}}
        self.assertEqual(fault_verdicts.run_meter_demand(state, "tasmota", kinds.SONOFF_S20), fault_verdicts.CONFIRMS)
        # A run that stopped before it knew the kind: the suite's device's.
        self.assertIsNone(fault_verdicts.run_meter_demand({}, "tasmota", kinds.SONOFF_S20))
        self.assertEqual(fault_verdicts.run_meter_demand({"inputs": {}}, "tasmota", kinds.SONOFF_S60),
                         fault_verdicts.CONFIRMS)

class ReviveTests(unittest.TestCase):
    """A device cut off part way and kept off until its run asks for it to be
    switched off and on (revive_problem), as every suite judges one."""

    def test_asked_and_converted_by_the_same_run_passes(self):
        self.assertIsNone(fault_verdicts.revive_problem({"revive_asked": True}, True, 1))

    def test_converted_only_by_a_later_run_is_not_revived(self):
        self.assertEqual(fault_verdicts.revive_problem({"revive_asked": True}, True, 2), "FAIL-NOT-REVIVED")

    def test_never_asked_for_is_not_revived_however_it_ended(self):
        # Switched on unasked: proves nothing of the run's own ask.
        for done, runs in ((True, 1), (True, 3), (False, 1)):
            with self.subTest(done=done, runs=runs):
                self.assertEqual(fault_verdicts.revive_problem({}, done, runs), "FAIL-NOT-REVIVED")

    def test_asked_but_not_converted_is_left_to_the_scenarios_own_verdict(self):
        self.assertIsNone(fault_verdicts.revive_problem({"revive_asked": True}, False, 4))

    def test_the_espressif_suite_keeps_a_device_off_as_long_as_the_shared_rule_says(self):
        from tools.espressif.emulator import fault_suite
        self.assertEqual(fault_suite.UNSEEN_OFF, fault_verdicts.UNSEEN_OFF)


class FaultStatsTests(unittest.TestCase):
    """The emulator stats of a scenario that has its row, for both suites."""

    def made(self, row):
        with mock.patch.object(fault_verdicts.emulator_stats, "fault_run") as run, \
                mock.patch.object(fault_verdicts, "run_outcomes", return_value=["outcome"]) as outcomes:
            fault_verdicts.fault_stats(Path("out"), family="espressif", device="s60", sc={"id": "x"}, row=row,
                                       started=time.time() - 5, captures=Path("c"), cloud="stub", workers=2,
                                       rerun=True)
        return run, outcomes

    def test_a_rows_verdict_runs_error_and_memory_starving_are_its_stats(self):
        run, outcomes = self.made({"verdict": "HARNESS-ERROR", "runs": 2, "error": "OSError('disk')",
                                   "notes": {"memory": {"starved": True}}})
        outcomes.assert_called_once()
        self.assertEqual(run.call_args.args, (Path("out"),))
        kwargs = run.call_args.kwargs
        self.assertEqual((kwargs["verdict"], kwargs["tries"], kwargs["error"], kwargs["starved"], kwargs["outcomes"]),
                         ("HARNESS-ERROR", 2, "OSError('disk')", True, ["outcome"]))
        self.assertEqual((kwargs["cloud"], kwargs["workers"], kwargs["rerun"], kwargs["scenario"]),
                         ("stub", 2, True, {"id": "x"}))
        self.assertIn(kwargs["seconds"], (5, 6))

    def test_an_error_kept_only_in_the_notes_is_the_stats_too(self):
        run, _ = self.made({"verdict": "ERROR", "notes": {"error": "KeyError('a')"}})
        self.assertEqual(run.call_args.kwargs["error"], "KeyError('a')")
        self.assertFalse(run.call_args.kwargs["starved"])

    def test_stats_that_cannot_be_made_are_said_and_never_raised(self):
        with mock.patch.object(fault_verdicts.emulator_stats, "fault_run", side_effect=OSError("full")), \
                mock.patch.object(fault_verdicts, "run_outcomes", return_value=[]), \
                mock.patch("builtins.print") as said:
            fault_verdicts.fault_stats(Path("out"), family="beken", device="s61", sc={"id": "x"},
                                       row={"verdict": "PASS"}, started=0, captures=Path("c"), cloud="stub",
                                       workers=1, rerun=False)
        self.assertIn("full", str(said.call_args))


class RestartedVerdictTests(unittest.TestCase):
    """The verdict of a scenario whose emulator was started again from outside."""

    def verdict(self, *ids, again=False, logs=None, verdict="BAD-NAME"):
        starts = containers(*ids, logs=logs)
        starts.seen()
        starts.seen()
        notes: dict = {}
        return fault_verdicts.restarted_verdict(starts, verdict, notes, again), notes

    def test_an_emulator_not_started_again_leaves_the_verdict_and_notes_alone(self):
        self.assertEqual(self.verdict("a"), ("BAD-NAME", {}))

    def test_one_started_again_from_outside_is_told_apart_with_what_it_would_have_been(self):
        verdict, notes = self.verdict("a", "b")
        self.assertEqual(verdict, fault_verdicts.EMULATOR_RESTARTED)
        self.assertEqual(notes, {"emulator_restarted": True, "verdict_before_restart": "BAD-NAME"})

    def test_one_that_never_came_up_says_so_and_not_that_it_was_restarted(self):
        # A scenario that tested nothing, to run again - never the done EMULATOR-LOST-AGAIN.
        verdict, notes = self.verdict(GONE)
        self.assertEqual(verdict, "HARNESS-ERROR")
        self.assertEqual(notes, {"emulator_never_up": True, "verdict_before_restart": "BAD-NAME"})
        self.assertEqual(self.verdict(GONE, again=True)[0], "HARNESS-ERROR")

    def test_a_scenario_that_ended_on_an_error_of_the_suites_own_with_no_emulator_up_keeps_its_verdict(self):
        # A bug raised before the emulator came up is that bug, not an emulator that never did.
        starts = containers(GONE)
        starts.seen()
        notes: dict = {}
        self.assertEqual(fault_verdicts.restarted_verdict(starts, "ERROR", notes, False, own_error=True), "ERROR")
        self.assertEqual(notes, {})

    def test_one_lost_again_is_done_and_tests_nothing_so_a_batch_ends_and_no_verdict_is_on_the_device(self):
        # An emulator that crashes (a Beken device's supervisor ends its container) is lost
        # every time: run again each time, with a device verdict each time, a batch never ends.
        verdict, notes = self.verdict("a", "b", again=True)
        self.assertEqual(verdict, fault_verdicts.EMULATOR_LOST_AGAIN)
        self.assertEqual(notes["verdict_before_restart"], "BAD-NAME")
        row = {"verdict": verdict, fault_verdicts.POINTS: True}
        self.assertTrue(fault_verdicts.done(row))
        # Done by itself: no fault was brought, so no mark that one was.
        self.assertTrue(fault_verdicts.done({"verdict": verdict}))
        self.assertFalse(fault_verdicts.done({"verdict": "PASS"}))
        self.assertTrue(fault_verdicts.verdict_in(verdict, fault_verdicts.TESTED_NOTHING))
        self.assertEqual(fault_verdicts.verdict_rank(verdict), fault_verdicts.verdict_rank("HARNESS-ERROR"))
        self.assertFalse(fault_verdicts.done({"verdict": fault_verdicts.EMULATOR_RESTARTED, fault_verdicts.POINTS: True}))

    def test_a_log_that_could_not_be_read_is_the_harness_error_never_judged_on_an_empty_record(self):
        starts = containers("a", "b", logs=[None])
        starts.starting()
        starts.seen()
        notes: dict = {}
        self.assertEqual(fault_verdicts.restarted_verdict(starts, "BAD-NAME", notes, False), "HARNESS-ERROR")
        self.assertEqual(notes, {"dhcp_log_unread": True, "verdict_before_restart": "BAD-NAME"})

    def test_a_start_of_the_suites_own_that_never_came_is_the_harness_error_not_a_restart_from_outside(self):
        # A failed restart (emu.sh exiting, a tool that does not start the emulator) judged as one
        # from outside would be EMULATOR-RESTARTED, then EMULATOR-LOST-AGAIN: done, never run again.
        # Gone after the suite's stop: a start that failed. Standing as it was: a tool that
        # refused before its own stop, a run that never reached its start - its own note.
        for ids, note in ((("a", "a", GONE), "emulator_start_unseen"), (("a", "a", "a"), "emulator_run_never_started")):
            for again in (False, True):
                with self.subTest(ids=ids, again=again):
                    starts = containers(*ids)
                    starts.seen()
                    starts.starting()
                    starts.seen()
                    notes: dict = {}
                    self.assertEqual(fault_verdicts.restarted_verdict(starts, "PASS", notes, again), "HARNESS-ERROR")
                    self.assertEqual(notes, {note: True, "verdict_before_restart": "PASS"})

    def test_a_look_at_the_end_that_got_no_answer_is_the_harness_error_never_the_verdict_standing(self):
        # PASS included: whether the emulator is as it was is not known.
        for ended in ("PASS", "BAD-NAME"):
            with self.subTest(ended=ended):
                starts = containers("a", None, logs=["x\n"])
                starts.seen()
                starts.seen()
                notes: dict = {}
                self.assertEqual(fault_verdicts.restarted_verdict(starts, ended, notes, False), "HARNESS-ERROR")
                self.assertEqual(notes, {"emulator_end_unseen": True, "verdict_before_restart": ended})

    def test_no_look_answered_at_all_is_an_end_unseen_not_a_claim_that_none_ever_came_up(self):
        # Beken reset() whose stop raised DockerSilent: Docker never said, so nothing is known of it.
        starts = containers(None)
        starts.seen()
        notes: dict = {}
        self.assertEqual(fault_verdicts.restarted_verdict(starts, "ERROR", notes, False), "HARNESS-ERROR")
        self.assertEqual(notes, {"emulator_end_unseen": True, "verdict_before_restart": "ERROR"})

    def test_a_plain_run_that_was_to_start_the_emulator_and_started_none_is_a_never_up(self):
        # Its tool refusing before its start and its start failing are not told apart: neither is an
        # outside restart, and with no container ever seen it is said as that, not as a start unseen.
        starts = containers(GONE)
        starts.seen(starting=True)
        starts.seen()
        notes: dict = {}
        self.assertEqual(fault_verdicts.restarted_verdict(starts, "PASS", notes, False), "HARNESS-ERROR")
        self.assertEqual(notes, {"emulator_never_up": True, "verdict_before_restart": "PASS"})

    def test_a_stop_not_confirmed_is_the_harness_error_whether_the_container_is_there_or_gone(self):
        for ids in (("a", "a", "a"), ("a", "a", GONE)):
            for again in (False, True):
                with self.subTest(ids=ids, again=again):
                    starts = containers(*ids)
                    starts.seen()
                    starts.starting()
                    starts.not_started()
                    starts.seen()
                    notes: dict = {}
                    self.assertEqual(fault_verdicts.restarted_verdict(starts, "PASS", notes, again), "HARNESS-ERROR")
                    self.assertEqual(notes, {"emulator_stop_unconfirmed": True, "verdict_before_restart": "PASS"})

    def test_a_stop_not_confirmed_outranks_no_container_ever_up(self):
        # A fresh scenario (the Beken reset) whose own stop failed, the device gone at the look at the end:
        # the stop is the cause, not "no container ever came up".
        for again in (False, True):
            with self.subTest(again=again):
                starts = containers(GONE)
                with self.assertRaises(emulator_harness.DockerSilent):
                    starts.stopped_by_suite(self.silent_stop)
                starts.seen()
                self.assertFalse(starts.ever_up)
                notes: dict = {}
                self.assertEqual(fault_verdicts.restarted_verdict(starts, "PASS", notes, again), "HARNESS-ERROR")
                self.assertEqual(notes, {"emulator_stop_unconfirmed": True, "verdict_before_restart": "PASS"})

    def test_a_suites_own_bug_before_any_emulator_came_up_keeps_its_verdict_and_skips_the_other_checks(self):
        # A bug of the suite's coinciding with a look at the end Docker never answered is that bug,
        # not a no-information HARNESS-ERROR over it: the silence is only said.
        starts = containers(GONE)
        starts.stop_unconfirmed = True
        starts.start_unseen = True
        starts.end_unseen = True
        notes: dict = {}
        self.assertEqual(fault_verdicts.restarted_verdict(starts, "ERROR", notes, False, own_error=True), "ERROR")
        self.assertEqual(notes, {"emulator_end_unseen": True})

    @staticmethod
    def silent_stop():
        raise emulator_harness.DockerSilent("Docker did not answer stopping x")

    def test_a_watch_that_died_is_the_harness_error_restarts_in_its_run_being_unknown(self):
        starts = containers("a", logs=["x\n"])
        starts.seen()
        starts.watch_failed = RuntimeError("inspect broke")
        notes: dict = {}
        self.assertEqual(fault_verdicts.restarted_verdict(starts, "PASS", notes, False), "HARNESS-ERROR")
        self.assertEqual(notes, {"emulator_watch_failed": "RuntimeError('inspect broke')",
                                 "verdict_before_restart": "PASS"})

    def test_a_scenario_is_judged_the_same_however_it_ended_with_its_log_read_once_whole(self):
        reads = []
        starts = containers("a", "b", logs=["asked\n"])
        starts.seen()
        starts.dhcp_log = lambda: reads.append(1) or "asked\n"
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp, "results.jsonl")
            results.write_text(json.dumps({"id": "x", "verdict": "EMULATOR-RESTARTED"}) + "\n", encoding="utf-8")
            notes: dict = {}
            verdict, dhcp = fault_verdicts.judged_after_restarts(starts, "x", "HARNESS-ERROR", notes, results)
        self.assertEqual((verdict, dhcp, len(reads)), (fault_verdicts.EMULATOR_LOST_AGAIN, "asked\n", 1))
        self.assertEqual(notes["verdict_before_restart"], "HARNESS-ERROR")

    def judged(self, error, as_verdict="ERROR", notes=None):
        starts = containers("a")
        starts.seen()
        with tempfile.TemporaryDirectory() as tmp:
            return fault_verdicts.judged_error(starts, "x", error, {} if notes is None else notes,
                                               Path(tmp, "results.jsonl"), as_verdict)

    def test_an_error_is_the_suites_verdict_unless_docker_would_not_say_which_is_noted(self):
        for error, judged in ((OSError("disk"), "ERROR"), (emulator_harness.DockerSilent("no answer"), "HARNESS-ERROR")):
            with self.subTest(error=error):
                notes: dict = {}
                self.assertEqual(self.judged(error, notes=notes), judged)
                self.assertEqual(bool(notes.get("docker_failure")), judged == "HARNESS-ERROR")

    def test_a_scenario_ended_before_a_run_at_an_emulator_lost_from_outside_is_judged_restarted_at_its_end(self):
        # EmulatorStarts.before_run raised it: no bug of the suite's, and both suites end it as any scenario.
        for again, judged in ((False, fault_verdicts.EMULATOR_RESTARTED), (True, fault_verdicts.EMULATOR_LOST_AGAIN)):
            with self.subTest(again=again), tempfile.TemporaryDirectory() as tmp:
                starts = containers("a", GONE)
                starts.seen()
                notes: dict = {}
                try:
                    starts.before_run()
                except emulator_harness.EmulatorLost as lost:
                    ended = fault_verdicts.lost_verdict(lost, notes)   # called in the except, as the suites do
                else:
                    self.fail("an emulator gone is lost")
                results = Path(tmp, "results.jsonl")
                if again:
                    results.write_text(json.dumps({"id": "x", "verdict": fault_verdicts.EMULATOR_RESTARTED}) + "\n",
                                       encoding="utf-8")
                self.assertEqual(fault_verdicts.judged_after_restarts(starts, "x", ended, notes, results)[0], judged)
                self.assertEqual(notes["verdict_before_restart"], "HARNESS-ERROR")
                self.assertIn("EmulatorLost", notes["error"])
                self.assertIn("before_run", notes["trace"])

    def test_a_scenario_whose_emulator_stopped_by_itself_is_never_done_and_says_why(self):
        for ended in ("PASS", "FAIL", "NOT-FIRED", "NOT-READY", "EXPECTED-BRICK", "NO-TRAFFIC", "FAIL-SCREEN"):
            notes: dict = {}
            verdict = fault_verdicts.stopped_verdict(ended, ["[!] why"], notes)
            self.assertEqual((verdict, notes), (fault_verdicts.EMULATOR_STOPPED,
                                                {"emulator_stops": ["[!] why"], "verdict_before_stop": ended}))
            self.assertFalse(fault_verdicts.done({"verdict": verdict, fault_verdicts.POINTS: True}))
            self.assertEqual(fault_verdicts.stopped_verdict(ended, [], {}), ended)

    def test_what_says_more_than_a_stop_stands_the_stop_noted(self):
        for ended in ("BRICK", "FAIL-UNEXPECTED", "HARNESS-ERROR", "ERROR", fault_verdicts.EMULATOR_RESTARTED):
            notes: dict = {}
            self.assertEqual(fault_verdicts.stopped_verdict(ended, ["[!] why"], notes), ended)
            self.assertEqual(notes, {"emulator_stops": ["[!] why"]})

    def test_a_scenario_is_judged_by_its_stops_after_its_restarts(self):
        with tempfile.TemporaryDirectory() as tmp:
            for ids, judged in ((("a",), fault_verdicts.EMULATOR_STOPPED),
                                (("a", "b"), fault_verdicts.EMULATOR_RESTARTED)):
                starts, notes = containers(*ids), {}
                starts.seen()
                self.assertEqual(fault_verdicts.judged_after_restarts(
                    starts, "x", "PASS", notes, Path(tmp, "results.jsonl"), stops=["[!] why"])[0], judged)
                self.assertEqual(notes["emulator_stops"], ["[!] why"])

    def judged_unseen(self, error, as_verdict, notes=None):
        # No seen() first, as the suites' catch-alls have it where the scenario raised before any look.
        notes = {} if notes is None else notes
        with tempfile.TemporaryDirectory() as tmp:
            return fault_verdicts.judged_error(containers(GONE), "x", error, notes, Path(tmp, "results.jsonl"),
                                               as_verdict), notes

    def test_a_bug_of_the_suites_own_before_any_emulator_came_up_keeps_its_verdict_and_says_nothing_of_one(self):
        # The Espressif suite's HARNESS-ERROR and the Beken suite's ERROR alike.
        for as_verdict in ("ERROR", "HARNESS-ERROR"):
            with self.subTest(as_verdict=as_verdict):
                verdict, notes = self.judged_unseen(KeyError("a bug"), as_verdict)
                self.assertEqual(verdict, as_verdict)
                self.assertNotIn("emulator_never_up", notes)
                self.assertIn("KeyError", notes["error"])

    def test_a_docker_failure_before_any_emulator_came_up_is_one_that_never_came_up(self):
        for error in (emulator_harness.DockerSilent("no answer"),
                      subprocess.TimeoutExpired(["docker", "inspect"], 60)):
            with self.subTest(error=error):
                verdict, notes = self.judged_unseen(error, "ERROR")
                self.assertEqual(verdict, "HARNESS-ERROR")
                self.assertTrue(notes["emulator_never_up"])
                self.assertTrue(notes["docker_failure"])

    def test_an_error_after_an_emulator_was_lost_is_still_judged_as_lost(self):
        starts = containers("a", "b")
        starts.seen()   # the emulator as the scenario's start found it
        notes: dict = {}
        with tempfile.TemporaryDirectory() as tmp:
            verdict = fault_verdicts.judged_error(starts, "x", KeyError("a bug"), notes, Path(tmp, "results.jsonl"),
                                                  "ERROR")
        self.assertEqual(verdict, fault_verdicts.EMULATOR_RESTARTED)
        self.assertEqual(notes["verdict_before_restart"], "ERROR")

    def test_which_harness_errors_say_nothing_of_the_cloud(self):
        no_info = fault_verdicts.no_information
        for verdict in fault_verdicts.NO_INFORMATION:
            self.assertTrue(no_info({"verdict": verdict}), verdict)
        for verdict in ("OOM-KILLED", "OOM-CAP-TOO-LOW"):   # a machine short of memory fails all sorts of ways
            self.assertFalse(no_info({"verdict": verdict}), verdict)
        for cause in fault_verdicts.HARNESS_CAUSES:
            self.assertTrue(no_info({"verdict": "HARNESS-ERROR", "notes": {cause: True}}), cause)
        self.assertFalse(no_info({"verdict": "HARNESS-ERROR", "notes": {"error": "KeyError('x')"}}))
        self.assertFalse(no_info({"verdict": "HARNESS-ERROR"}))
        self.assertFalse(no_info({"verdict": "FAIL", "notes": {"docker_failure": True}}))

    def test_a_helpers_later_docker_failure_is_in_the_notes_of_the_error_that_came_first(self):
        starts = containers("a")
        starts.seen()
        error = KeyError("a bug in the helper")
        error.helper_later_error = "DockerSilent('then Docker')"
        notes: dict = {}
        with tempfile.TemporaryDirectory() as tmp:
            verdict = fault_verdicts.judged_error(starts, "x", error, notes, Path(tmp, "results.jsonl"), "ERROR")
        self.assertEqual((verdict, notes["helper_later_error"]), ("ERROR", "DockerSilent('then Docker')"))

    def refused(self, cut_off=False):
        from tools.repo import batch_workers
        crew, written = batch_workers.Workers(say=lambda line: None), []
        if cut_off:
            crew.terminated.set()
        error = emulator_harness.DockerSilent("Docker has not answered for 10 minutes")
        with mock.patch("builtins.print") as printed, \
                mock.patch.object(fault_verdicts.emulator_cap, "admitted", side_effect=error), \
                fault_verdicts.admitted(crew, "espressif", 3, "esp32c3", "a", threading.Lock(), written.append) as slot:
            self.assertIsNone(slot)
        return crew, written, printed

    def test_a_refused_admission_is_one_row_a_line_and_a_batch_that_stops_saying_why(self):
        crew, written, printed = self.refused()
        self.assertEqual(len(written), 1)
        self.assertIn("no slot was taken", written[0]["admission"])
        self.assertIn("Traceback", written[0]["trace"])
        # A cause in Docker: no information on the cloud (the Espressif tuner's).
        self.assertTrue(fault_verdicts.no_information({"verdict": "HARNESS-ERROR", "notes": written[0]}))
        self.assertIn("HARNESS-ERROR", printed.call_args.args[0])
        self.assertEqual(crew.why, "Docker has not answered for 10 minutes")

    def test_a_refused_admission_of_a_batch_told_to_stop_writes_and_says_nothing(self):
        crew, written, printed = self.refused(cut_off=True)
        self.assertEqual((written, crew.why), ([], None))
        printed.assert_not_called()

    def test_a_docker_call_of_the_suites_own_that_timed_out_is_a_harness_error_too(self):
        for cmd in (["docker", "exec", "x", "true"], "docker exec x true"):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.judged(subprocess.TimeoutExpired(cmd, 60)), "HARNESS-ERROR")
        # Not Docker's silence: a tool that ran over its time.
        self.assertEqual(self.judged(subprocess.TimeoutExpired(["tar", "x"], 60)), "ERROR")

    def test_it_reads_the_scenarios_newest_result_for_whether_it_was_lost_last_time(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp, "results.jsonl")
            results.write_text("".join(json.dumps({"id": i, "verdict": v}) + "\n" for i, v in [
                ("a", "EMULATOR-RESTARTED"), ("b", "EMULATOR-RESTARTED"), ("b", "PASS")]), encoding="utf-8")
            self.assertTrue(fault_verdicts.lost_last_time(results, "a"))
            self.assertFalse(fault_verdicts.lost_last_time(results, "b"), "its newest result is a pass")
            self.assertFalse(fault_verdicts.lost_last_time(results, "c"))
            self.assertFalse(fault_verdicts.lost_last_time(Path(tmp, "none.jsonl"), "a"))

    def test_a_batch_names_the_scenarios_retired_as_lost_again_and_how_to_run_them_again(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp, "results.jsonl")
            results.write_text("".join(json.dumps({"id": i, "verdict": v}) + "\n" for i, v in [
                ("a", "EMULATOR-RESTARTED"), ("a", "EMULATOR-LOST-AGAIN"), ("b", "PASS"),
                ("c", "EMULATOR-LOST-AGAIN"), ("d", "EMULATOR-LOST-AGAIN"), ("c", "PASS")]), encoding="utf-8")
            line = fault_verdicts.lost_again_line(results, ["a", "b", "c", "e"])
            self.assertIn("1 scenario(s) retired as EMULATOR-LOST-AGAIN", line)   # d is not asked for, c passed since
            self.assertIn(": a.", line)
            self.assertIn(f"delete their rows from {results}", line)
            self.assertIsNone(fault_verdicts.lost_again_line(results, ["b", "e"]))
            self.assertIsNone(fault_verdicts.lost_again_line(Path(tmp, "none.jsonl"), ["a"]))
            with contextlib.redirect_stdout(io.StringIO()) as said:
                fault_verdicts.say_lost_again(results, ["a"])
                fault_verdicts.say_lost_again(results, ["b"])   # none retired: nothing said
            self.assertEqual(said.getvalue(), line + "\n")

    def test_a_long_list_of_retired_scenarios_is_cut_and_counted(self):
        with tempfile.TemporaryDirectory() as tmp:
            results = Path(tmp, "results.jsonl")
            ids = [f"s{i}" for i in range(fault_verdicts.LOST_AGAIN_NAMED + 3)]
            results.write_text("".join(json.dumps({"id": i, "verdict": "EMULATOR-LOST-AGAIN"}) + "\n" for i in ids),
                               encoding="utf-8")
            line = fault_verdicts.lost_again_line(results, ids)
            self.assertIn(f"{len(ids)} scenario(s)", line)
            self.assertIn("and 3 more", line)
            self.assertNotIn(ids[-1], line)



class BackupKeptTests(unittest.TestCase):
    """A Sonoff backup held to how it was once taken (backup_files, backup_changed)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.records = Path(tmp.name)
        self.backup = self.records / "12-34-56-ab-cd-ef/sonoff-backup"
        self.backup.mkdir(parents=True)
        (self.backup / "flash.bin").write_bytes(bytes(4096))
        (self.backup / "manifest.json").write_text("{}", encoding="utf-8")
        (self.backup.parent / "device.json").write_text("{}", encoding="utf-8")

    def test_one_left_as_it_was_is_right_whatever_else_the_device_has_since(self):
        taken = fault_verdicts.backup_files(self.records)
        self.assertEqual(sorted(taken), [f"12-34-56-ab-cd-ef/sonoff-backup/{name}" for name in ("flash.bin", "manifest.json")])
        (self.backup.parent / "device.json").write_text('{"sonoff_motor": 1}', encoding="utf-8")
        self.assertIsNone(fault_verdicts.backup_changed(self.records, taken))

    def test_one_byte_changed_a_file_gone_or_one_added_is_said_by_the_files_name(self):
        taken = fault_verdicts.backup_files(self.records)
        said = "its Sonoff backup is not as it was taken: "
        with open(self.backup / "flash.bin", "r+b") as flash:
            flash.seek(2048)
            flash.write(b"\x01")
        self.assertEqual(fault_verdicts.backup_changed(self.records, taken), said + "flash.bin")
        (self.backup / "manifest.json").unlink()
        (self.backup / "new").write_bytes(b"")
        self.assertEqual(fault_verdicts.backup_changed(self.records, taken), said + "flash.bin, manifest.json, new")

    def test_a_conversion_with_another_setting_or_a_backup_changed_is_a_failure_by_its_own_name(self):
        taken, notes = fault_verdicts.backup_files(self.records), {}
        self.assertIsNone(fault_verdicts.settings_verdict(None, self.records, taken, notes))
        self.assertEqual(notes, {})
        self.assertEqual(fault_verdicts.settings_verdict("relay 1 has no time set", self.records, taken, notes),
                         "FAIL-OLD-SETTINGS")
        (self.backup / "flash.bin").write_bytes(b"other")
        self.assertEqual(fault_verdicts.settings_verdict(None, self.records, taken, notes), "FAIL-BAD-BACKUP")
        self.assertEqual(notes, {"settings": "relay 1 has no time set",
                                 "backup": "its Sonoff backup is not as it was taken: flash.bin"})
        self.assertFalse({"FAIL-OLD-SETTINGS", "FAIL-BAD-BACKUP"} & (fault_verdicts.DONE | fault_verdicts.UNTRIED))
        self.assertEqual(fault_verdicts.verdict_rank("FAIL-OLD-SETTINGS"), fault_verdicts.verdict_rank("FAIL"))

    def test_none_taken_is_never_taken_for_one_left_alone(self):
        self.assertEqual(fault_verdicts.backup_changed(self.records / "none", {}), "no Sonoff backup was kept")


if __name__ == "__main__":
    unittest.main()


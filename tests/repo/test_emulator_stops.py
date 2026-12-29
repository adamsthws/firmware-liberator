"""tools/repo/emulator_stops.py: an emulator that stopped by itself told from
a planned power cut, by lines as runs' serial output had them."""
from __future__ import annotations

import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.repo import emulator_stops, helper_checks

# Sonoff's firmware on an ESP8266 as it started back at R1, after an outage: a
# write to no memory, and the device started again 5 s later. The scenario passed.
RUNNING = b"factory?\r\nadd if1\ndhcp server start:(ip:10.10.7.1,mask:255.255.255.0\n"
STOP = RUNNING + b"[!] unsupported memory write at 0x00000000 (PC 0x40101d7e)\n"
STARTED_AGAIN = (b"[CONTROL] 127.0.0.1:7000\n[NET] the device's Ethernet is bridged to the host's tap0\n\n"
                 b"2nd boot version : 1.7(5d6f877)\nSPI Speed : 40MHz\n")
HALTED = b"[device] halted (exit status 1); its flash is kept\n"
STOPPED = STOP + HALTED + STARTED_AGAIN
WHY = "[!] unsupported memory write at 0x00000000 (PC 0x40101d7e)"
# A power cut armed at a write (W2stage@during), kept off as it came.
CUT = (b"00:00:30.247 UPL: File tasmota.bin.gz (469152 bytes)\r\n\n[!] power cut at program 0x0b9000 (change #11085)\n"
       + HALTED + b"[device] switched off; its flash is kept\n" + STARTED_AGAIN)
# The device switched off inside the emulator, at the end-of-run check (end:deviceoff-30).
SWITCHED_OFF = (b"[POWER] off\n[device] halted; its flash is kept\n[device] switched off; its flash is kept\n"
                + STARTED_AGAIN)
# Tasmota's own crash where its upload page's sender was killed (L2:crash-1, before it fetched its images itself).
UPLOAD_CRASH = (b"00:00:29.460 UPL: File autoflash-installer.bin (307200 bytes)\r\n\n"
                b"[!] unsupported memory read at 0x00000000 (PC 0x40201a62)\n" + HALTED + STARTED_AGAIN)
RESTARTS = b"Done.\n[device] restarted; its flash is kept\n" + STARTED_AGAIN


class BekensimTests(unittest.TestCase):
    def of(self, serial):
        return emulator_stops.of_bekensim(serial)

    def test_a_stop_alone_is_told_with_its_line(self):
        self.assertEqual(self.of(STOPPED), [WHY])

    def test_none_where_every_boot_ended_as_it_was_told_to_or_restarted(self):
        self.assertEqual(self.of(b""), [])
        self.assertEqual(self.of(RUNNING), [])
        self.assertEqual(self.of(RESTARTS + b"[device] switched off; its flash is kept\n" + STARTED_AGAIN
                                 + b"[device] stopped; its flash is kept\n"), [])

    def test_a_planned_cut_is_none(self):
        self.assertEqual(self.of(CUT), [])
        self.assertEqual(self.of(CUT * 2), [], "nor a double's")
        self.assertEqual(self.of(SWITCHED_OFF), [])
        # As the supervisor said it before it waited for bekensim to end (N1record@during).
        self.assertEqual(self.of(b"\n[!] power cut at program 0x0f5800 (change #308)\n[device] lost ([Errno 104] "
                                 b"Connection reset by peer); its flash is kept\n" + STARTED_AGAIN), [])

    def test_a_stop_beside_a_planned_cut_is_told(self):
        for serial in (STOPPED + CUT, CUT + STOPPED, SWITCHED_OFF + STOPPED + CUT):
            self.assertEqual(self.of(serial), [WHY])

    def test_a_firmwares_crash_is_one_in_a_scenario_whose_tool_is_killed_too(self):
        crash = "[!] unsupported memory read at 0x00000000 (PC 0x40201a62)"
        self.assertEqual(self.of(UPLOAD_CRASH), [crash])
        self.assertEqual(self.of(UPLOAD_CRASH + STOPPED), [crash, WHY], "and each besides")

    def test_every_stop_is_told_each_time(self):
        self.assertEqual(self.of(STOPPED * 3), [WHY] * 3)

    def test_one_is_told_before_the_supervisor_has_said_so(self):
        self.assertEqual(self.of(RESTARTS + STOP), [WHY])

    def test_one_as_the_device_was_switched_off_or_stopped_is_told(self):
        for how in (b"switched off", b"stopped", b"lost (bekensim's control port closed)"):
            self.assertEqual(self.of(STOP + b"[device] " + how + b"; its flash is kept\n"), [WHY], how)

    def test_bekensim_ended_with_nothing_said_is_told_by_its_exit_status(self):
        # A crash of its own, or killed: no last line, and nothing on a line of its own.
        self.assertEqual(self.of(b"factory? half a li[device] halted (exit status -11); its flash is kept\n"),
                         ["halted (exit status -11), bekensim saying nothing"])
        self.assertEqual(self.of(b"[device] lost (timed out); its flash is kept\n"),
                         ["lost (timed out), bekensim saying nothing"])

    def test_the_supervisor_says_what_is_looked_for(self):
        from tools.beken.emulator import device_bekensim
        for status, stops in ((0, 0), (1, 1), (-11, 1)):
            line = b"[device] %s; its flash is kept\n" % device_bekensim.halted(status).encode()
            self.assertEqual(len(self.of(line)), stops, line)


class QemuTests(unittest.TestCase):
    NOTE = b"I (40453) esp_ota_ops: ota daboard: QEMU was killed by %s, not a restart of the device's own%s\n"
    CAP = b": the container over its memory cap (emu.sh), most likely"

    def test_a_power_cut_or_the_devices_restart_is_none(self):
        self.assertEqual(emulator_stops.of_qemu(
            self.NOTE % (b"SIGKILL", self.CAP) + b"===== device powered off 2026-12-29 03:00:00 =====\n"
            b"===== device powered on 2026-12-29 03:00:01 =====\nboot\n"
            b"===== device restarted itself 2026-12-29 03:01:00 =====\n"), [])

    def test_qemu_that_crashed_is_told_from_the_devices_restart(self):
        self.assertEqual(emulator_stops.of_qemu(
            self.NOTE % (b"SIGSEGV", b"") + b"===== device restarted itself 2026-12-29 03:00:00 =====\n"),
            ["QEMU was killed by SIGSEGV, not a restart of the device's own"])


class StopsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.log = Path(tmp.name, "serial.log")
        self.stops = emulator_stops.Stops(lambda: self.log)

    def test_what_ran_there_before_is_not_counted(self):
        self.log.write_bytes(STOPPED)
        self.stops.begin()
        self.assertEqual(self.stops.look(), [])
        self.log.write_bytes(STOPPED * 2)
        self.assertEqual(self.stops.look(), [WHY])

    def test_one_in_the_log_before_a_new_devices_is_not_lost(self):
        self.log.write_bytes(STOPPED)
        self.stops.replaced()
        self.log.unlink()
        self.assertEqual(self.stops.look(), [WHY])
        self.log.write_bytes(RESTARTS)
        self.assertEqual(self.stops.look(), [WHY])
        self.log.write_bytes(CUT + STOPPED)
        self.assertEqual(self.stops.look(), [WHY] * 2)

    def test_the_new_ones_are_given_once(self):
        self.log.write_bytes(STOPPED)
        self.assertEqual((self.stops.new(), self.stops.new()), ([WHY], []))
        self.stops.replaced()
        self.log.write_bytes(STOPPED)
        self.assertEqual((self.stops.new(), self.stops.new(), self.stops.look()), ([WHY], [], [WHY] * 2))

    def test_none_where_there_is_no_log(self):
        self.assertEqual(self.stops.look(), [])


class HelperChecksTests(unittest.TestCase):
    """A group of helper checks on an emulator that stopped by itself, its device made anew within it."""

    def emulated(self, folder):
        class Emulated(helper_checks.Emulated):
            state = Path(folder)

            def stop(self):
                pass
        return Emulated(81)

    def test_a_stop_before_a_new_device_in_the_group_fails_it_and_the_next_does_not_inherit_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "serial.log")

            def makes_two(emulated):
                emulated.stops.replaced()
                log.write_bytes(STOPPED)
                emulated.stops.replaced()
                log.write_bytes(RESTARTS)
                return [("fine", True, "")]

            def makes_one(emulated):
                emulated.stops.replaced()
                log.write_bytes(CUT)
                return [("fine", True, "")]
            for groups, passed in ((["two", "one"], False), (["one"], True)):
                with contextlib.redirect_stdout(io.StringIO()) as said:
                    self.assertIs(helper_checks.run_groups("chip", {"two": makes_two, "one": makes_one}, groups,
                                                           self.emulated(tmp), (), contextlib.nullcontext), passed)
                self.assertEqual(said.getvalue().count(f"FAIL  the emulator stopped by itself: {WHY}"), not passed)

    def test_a_new_device_of_either_familys_keeps_the_stops_before_it(self):
        from tools.beken.emulator import helper_check as beken
        from tools.espressif.emulator.esp8266 import helper_check as esp8266
        for module, fresh in ((beken, lambda emulated: emulated.fresh(b"flash")),
                              (esp8266, lambda emulated: emulated.fresh())):
            with self.subTest(module.__name__), tempfile.TemporaryDirectory() as tmp:
                emulated = module.Emulated(81)
                emulated.state = Path(tmp, "state-81")
                emulated.state.mkdir()
                log = emulated.state / "serial.log"
                log.write_bytes(STOPPED)
                with mock.patch.object(emulated, "stop"), \
                        mock.patch.object(emulated, "run", side_effect=lambda *a, log=log, **k: (
                            log.unlink(), mock.Mock(returncode=0, stdout=""))[1]):
                    fresh(emulated)
                self.assertFalse(log.exists())
                self.assertEqual(emulated.stops.look(), [WHY])


if __name__ == "__main__":
    unittest.main()

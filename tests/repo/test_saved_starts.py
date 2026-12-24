"""The saved starting devices' names, one way for both fault suites."""

import argparse
import dataclasses
import fcntl
import io
import os
import shutil
import struct
import subprocess
import tarfile
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import kinds, records, runs
from tools.beken.emulator import fault_suite as beken_suite
from tools.beken.emulator import attended_engine as beken_engine
from tools.espressif.emulator import attended_engine as espressif_engine
from tools.espressif.emulator import fault_suite as espressif_suite
from tools.repo import saved_starts

MAC = "12:34:56:ab:cd:ef"


class NameTests(unittest.TestCase):
    def test_a_start_is_named_for_its_device(self):
        self.assertEqual(saved_starts.name("suite-tasmota", kinds.SONOFF_DUALR3, MAC),
                         "suite-tasmota@sonoff-dualr3-cdef")
        self.assertEqual(saved_starts.name("openbeken", kinds.SONOFF_S61), "openbeken@sonoff-s61")
        self.assertEqual(saved_starts.device(kinds.SONOFF_S60, "12-34-56-AB-CD-EF"), "sonoff-s60-cdef")

    def test_two_devices_never_share_one(self):
        names = {saved_starts.name("suite-tasmota", kind, mac)
                 for kind, mac in ((kinds.SONOFF_POW_ELITE, "12:34:56:e3:2d:01"), (kinds.SONOFF_DUALR3, "12:34:56:e3:2d:07"),
                                   (kinds.SONOFF_S60, "12:34:56:e3:2d:f0"), (kinds.SONOFF_S60, "12:34:56:e3:2d:f1"))}
        self.assertEqual(len(names), 4)

    def test_both_suites_and_the_attended_one_name_them_through_it(self):
        # One helper, not one each: the families' names cannot drift apart.
        with mock.patch.object(espressif_suite, "DEVICE", kinds.SONOFF_DUALR3), \
                mock.patch.object(espressif_suite, "MAC", MAC), mock.patch.object(espressif_suite, "STUB_CLOUD", True):
            self.assertEqual(espressif_suite.saved("suite-esphome"),
                             saved_starts.name("stub-suite-esphome", kinds.SONOFF_DUALR3, MAC))
        with mock.patch.object(beken_suite, "STATS_DEVICE", kinds.SONOFF_BASIC_1GS), \
                mock.patch.object(beken_suite, "device_mac", return_value=MAC):
            self.assertEqual(beken_suite.saved("esphome"),
                             beken_suite.SAVED / saved_starts.name("esphome", kinds.SONOFF_BASIC_1GS, MAC))
            self.assertEqual(beken_engine.saved_start("openbeken", None), "openbeken@sonoff-basic-1gs-cdef")
        with mock.patch.object(espressif_engine, "device", return_value=kinds.SONOFF_S60):
            self.assertEqual(espressif_engine.saved_start("stub-suite-tasmota", MAC),
                             "stub-suite-tasmota@sonoff-s60-cdef")

    def test_a_beken_device_is_told_apart_by_its_flashs_mac_as_an_espressif_one_by_its_own(self):
        """Two flashes of one kind (AUTOFLASH_BEKEN_EMU_FLASH) never share a start."""
        names = set()
        for mac in ("12:34:56:e3:2d:01", "12:34:56:e3:2d:02"):
            with mock.patch.object(beken_suite, "device_mac", return_value=mac):
                names.add(beken_suite.saved("openbeken").name)
        self.assertEqual(len(names), 2)


class BekenMacTests(unittest.TestCase):
    def test_a_beken_devices_mac_is_its_flashs_and_without_one_it_is_refused(self):
        mac = bytes.fromhex("123456abcdef")
        region = b"TLV\x00" + struct.pack("<I", 14) + b"\x02\x11\x11\x11" + struct.pack("<I", 6) + mac
        device_mac = beken_suite.device_mac.__wrapped__   # not read once for every test
        with tempfile.TemporaryDirectory() as tmp:
            flash = Path(tmp, "flash.bin")
            with open(flash, "wb") as out:
                out.seek(records.BEKEN_REGION[0])
                out.write(region)
            with mock.patch.dict(os.environ, {"AUTOFLASH_BEKEN_EMU_FLASH": str(flash)}):
                self.assertEqual(device_mac(), MAC)
            flash.write_bytes(b"\xff" * 0x400000)
            with mock.patch.dict(os.environ, {"AUTOFLASH_BEKEN_EMU_FLASH": str(flash)}), \
                    self.assertRaisesRegex(SystemExit, "No MAC"):
                device_mac()
            with mock.patch.dict(os.environ, {"AUTOFLASH_BEKEN_EMU_FLASH": str(Path(tmp, "none.bin"))}), \
                    mock.patch.object(beken_suite.subprocess, "run") as fetched, \
                    self.assertRaisesRegex(SystemExit, "dump fetches"):
                device_mac()
            fetched.assert_not_called()   # a flash of its own, given, is not the public dump to fetch

    def fetch(self, **result):
        """device_mac in a tree with no public dump, `beken-emu.sh dump` run as `result` says."""
        device_mac = beken_suite.device_mac.__wrapped__
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(beken_suite.folders, "FIRMWARES", Path(tmp)), \
                mock.patch.dict(os.environ), mock.patch.object(beken_suite.subprocess, "run", **result) as fetched:
            os.environ.pop("AUTOFLASH_BEKEN_EMU_FLASH", None)
            try:
                device_mac()
            finally:
                self.fetched = fetched

    def test_the_public_dump_is_fetched_where_a_tree_has_none_yet_within_a_time(self):
        done = subprocess.CompletedProcess([], 0, "", "")
        with self.assertRaisesRegex(SystemExit, "No MAC"):   # (the fetch is stood in for: nothing there after)
            self.fetch(return_value=done)
        self.fetched.assert_called_once()
        self.assertEqual(self.fetched.call_args.args[0], [str(beken_suite.BK_EMU), "dump"])
        self.assertEqual(self.fetched.call_args.kwargs["timeout"], beken_suite.FETCH_LIMIT)

    def test_a_fetch_that_fails_or_takes_too_long_stops_the_run_saying_so(self):
        with self.assertRaisesRegex(SystemExit, r"dump failed \(3\): no network"):
            self.fetch(return_value=subprocess.CompletedProcess([], 3, "", "no network\n"))
        with self.assertRaisesRegex(SystemExit, f"did not finish in {beken_suite.FETCH_LIMIT} s"):
            self.fetch(side_effect=subprocess.TimeoutExpired("dump", 1))


class DeviceKindTests(unittest.TestCase):
    """saved_starts.device_kind: the one way every suite tells the kind of the
    device it runs, refusing one it cannot tell rather than taking it for an
    S60 or an S61."""

    def kind(self, record=None, **given):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(records, "DEVICES", Path(tmp)):
            if record is not None:
                records.device_dir(MAC).mkdir(parents=True)
                (records.device_dir(MAC) / records.DEVICE_FILE).write_text(record, encoding="utf-8")
            return saved_starts.device_kind(**({"mac": MAC} | given))

    def test_an_espressif_device_by_its_records_product_model(self):
        self.assertIs(self.kind('{"product_model": "THR320D"}'), kinds.SONOFF_TH_ELITE)
        self.assertIs(self.kind('{"product_model": "S60TPF"}'), kinds.SONOFF_S60)

    def test_a_device_with_no_record_or_no_model_known_is_refused(self):
        for record in (None, "{}", '{"product_model": "MADE-UP-1"}'):
            with self.subTest(record), self.assertRaisesRegex(SystemExit, f"(?s){MAC}.*no model"):
                self.kind(record)
        with self.assertRaisesRegex(SystemExit, "no device"):
            saved_starts.device_kind()

    def test_a_beken_device_by_its_kinds_key(self):
        self.assertIs(saved_starts.device_kind(key="sonoff-basic-1gs"), kinds.SONOFF_BASIC_1GS)
        with self.assertRaisesRegex(SystemExit, "AUTOFLASH_BEKEN_EMU_FLASH_DEVICE.*sonoff-made-up"):
            saved_starts.device_kind(key="sonoff-made-up")
        # An ESP8266 device's, by the setting that gave it.
        with self.assertRaisesRegex(SystemExit, "AUTOFLASH_ESP8266_EMU_FLASH_DEVICE.*sonoff-made-up"):
            saved_starts.device_kind(key="sonoff-made-up", setting="AUTOFLASH_ESP8266_EMU_FLASH_DEVICE")

    def test_every_suite_asks_it(self):
        with mock.patch.object(saved_starts, "device_kind", return_value=kinds.SONOFF_DUALR3) as asked:
            self.assertIs(espressif_suite.device_kind(MAC), kinds.SONOFF_DUALR3)
            self.assertIs(espressif_engine.device(MAC), kinds.SONOFF_DUALR3)
        asked.assert_called_with(MAC)
        with mock.patch.dict("os.environ", {"AUTOFLASH_BEKEN_EMU_FLASH_DEVICE": "sonoff-made-up"}), \
                self.assertRaisesRegex(SystemExit, "sonoff-made-up"):
            beken_suite.suite_device()
        self.assertIs(beken_engine.device(None), beken_suite.STATS_DEVICE)


class EnsureTests(unittest.TestCase):
    """saved_starts.ensure: the starts a batch needs, made before it runs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.saved = Path(tmp.name) / "saved"
        self.made = []
        self.given = []
        self.said = []
        self.addCleanup(self.let_go)
        patches = (mock.patch.object(saved_starts, "POLL", 0.01), mock.patch.object(saved_starts, "MAKE_WAIT", 0.3),
                   mock.patch.object(saved_starts, "MAKER_WAIT", 0.3),
                   mock.patch.object(saved_starts, "say", self.said.append))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def let_go(self):
        for handle in saved_starts.HELD.values():
            handle.close()
        saved_starts.HELD.clear()

    def start(self, name, recipe=None):
        folder = self.saved / name
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "flash.bin").write_bytes(b"\0")
        if recipe is not None:
            saved_starts.write_recipe(folder, recipe)

    def maker(self, name, *starts):
        def make(mine=None):
            self.made.append(name)
            self.given.append(mine)
            for start in starts:
                self.start(start, "now")
        return make

    def needs(self, needed, makers, problems=lambda starts: {}, **more):
        """The Needs of `needed` ({start: its maker}), each start kept in a folder of its name."""
        return saved_starts.Needs(self.saved, lambda: "dev-1234", lambda todo: needed, str, makers, "make {}".format,
                                  problems, **more)

    def ensure(self, needed, makers, problems=lambda starts: {}, cannot=lambda start, maker: None, **options):
        saved_starts.ensure(self.needs(needed, makers, problems, cannot=cannot), [{}], **options)

    def other(self, mode):
        """Another run's open file on the device's lock, locked as `mode`."""
        self.saved.mkdir(exist_ok=True)
        handle = open(self.saved / saved_starts.LOCK_FILE.format(whose="dev-1234"), "a+", encoding="utf-8")
        self.addCleanup(handle.close)
        fcntl.flock(handle, mode)
        return handle

    def test_nothing_unmade_calls_no_maker(self):
        self.start("a"), self.start("b")
        self.ensure({"a": "prep", "b": "prep-update"}, {"prep": self.maker("prep"), "prep-update": self.maker("prep-update")})
        self.assertEqual(self.made, [])
        self.assertEqual(self.said, [])

    def test_only_the_maker_of_a_missing_start_runs(self):
        self.start("a")
        self.ensure({"a": "prep", "b": "prep-update"},
                    {"prep": self.maker("prep", "a"), "prep-update": self.maker("prep-update", "b")})
        self.assertEqual(self.made, ["prep-update"])
        self.assertTrue((self.saved / "b" / "flash.bin").exists())
        self.assertRegex(self.said[0], r"making prep-update's saved starts: b \(%s\)" % saved_starts.UNMADE)

    def test_the_makers_run_in_their_order_whatever_the_order_of_the_starts(self):
        self.ensure({"b": "prep-update", "a": "prep"},
                    {"prep": self.maker("prep", "a"), "prep-update": self.maker("prep-update", "b")})
        self.assertEqual(self.made, ["prep", "prep-update"])

    def test_a_start_with_a_problem_is_made_again_and_a_folder_with_no_flash_is_not_a_start(self):
        self.start("old")
        (self.saved / "half").mkdir()
        self.ensure({"old": "prep", "half": "prep"}, {"prep": self.maker("prep", "old", "half")},
                    problems=lambda starts: {} if (self.saved / "old" / "firmware.json").exists()
                    else {"old": "made long ago"})
        self.assertEqual(self.made, ["prep"])
        self.assertRegex(self.said[0], r"old \(made long ago\), half \(%s\)" % saved_starts.UNMADE)

    def test_again_makes_every_start_anew_though_none_is_unready(self):
        self.start("a"), self.start("b")
        self.ensure({"a": "prep", "b": "prep-update"},
                    {"prep": self.maker("prep", "a"), "prep-update": self.maker("prep-update", "b")}, again=True)
        self.assertEqual(self.made, ["prep", "prep-update"])

    def test_a_maker_that_does_not_make_the_start_is_an_error(self):
        with self.assertRaisesRegex(SystemExit, r"prep ran, but a \(%s\)" % saved_starts.UNMADE):
            self.ensure({"a": "prep"}, {"prep": self.maker("prep")})

    def test_no_prep_refuses_naming_each_start_why_and_the_command(self):
        self.start("a")
        with self.assertRaises(SystemExit) as refused:
            self.ensure({"a": "prep", "b": "prep-update", "c": "prep-update"},
                        {"prep": self.maker("prep"), "prep-update": self.maker("prep-update")}, build=False,
                        problems=lambda starts: {"a": "stale"})
        text = str(refused.exception)
        for part in ("a (stale)", f"b ({saved_starts.UNMADE})", f"c ({saved_starts.UNMADE})", "make prep", "make prep-update"):
            self.assertIn(part, text)
        self.assertEqual(self.made, [])

    def test_a_start_made_with_other_firmware_or_none_is_a_problem(self):
        self.start("a", {"image": 1})
        self.start("b")
        folder = self.saved / "a"
        self.assertIsNone(saved_starts.recipe_problem(folder, {"image": 1}))
        self.assertRegex(saved_starts.recipe_problem(folder, {"image": 2}), "other firmware")
        self.assertRegex(saved_starts.recipe_problem(self.saved / "b", {"image": 1}), "no record")

    def test_the_lock_is_held_shared_so_a_second_maker_waits_for_the_first_and_finds_it_made(self):
        holder = self.other(fcntl.LOCK_EX)   # another process making the starts
        threading.Timer(0.1, lambda: (self.start("a", "x"), fcntl.flock(holder, fcntl.LOCK_UN))).start()
        self.ensure({"a": "prep"}, {"prep": self.maker("prep", "a")})
        self.assertEqual(self.made, [])
        self.assertIn("waiting", self.said[0])

    def test_a_maker_refuses_where_batches_hold_the_starts_past_the_wait(self):
        self.start("a")
        self.other(fcntl.LOCK_SH)   # a batch reading them
        with self.assertRaisesRegex(SystemExit, r"b \(%s\).*this tree's are in use" % saved_starts.UNMADE):
            self.ensure({"a": "prep", "b": "prep"}, {"prep": self.maker("prep", "b")})
        self.assertEqual(self.made, [])

    def test_a_second_batch_that_finds_the_first_making_what_it_needs_waits_for_it_and_runs(self):
        # Both batches looked under the shared lock and found it missing; the first took the lock to make it.
        first = self.other(fcntl.LOCK_SH)
        making = threading.Event()

        def first_makes():
            fcntl.flock(first, fcntl.LOCK_EX)   # once the second let go of its shared lock to make it too
            time.sleep(saved_starts.MAKE_WAIT * 2)   # longer than the second waits to make it itself
            self.start("a", "now")
            fcntl.flock(first, fcntl.LOCK_SH)
        thread = threading.Thread(target=first_makes)

        def said(line):
            self.said.append(line)
            if "runs using the saved starts" in line and not making.is_set():
                making.set()
                thread.start()
        with mock.patch.object(saved_starts, "say", said), mock.patch.object(saved_starts, "MAKER_WAIT", 30):
            self.ensure({"a": "prep"}, {"prep": self.maker("prep", "a")})
        thread.join()
        self.assertEqual(self.made, [])   # the first's start used, not made again
        # One it still lacks once the other let go is refused, as before (the first now reads them).
        with self.assertRaisesRegex(SystemExit, "this tree's are in use"):
            self.ensure({"a": "prep", "b": "prep"}, {"prep": self.maker("prep", "b")})

    def test_a_batch_that_loses_the_lock_to_another_maker_makes_what_that_did_not_once_it_lets_go(self):
        # A batch reading the starts ends just as this one lets go of its shared lock to make one, and a maker
        # that waited (a prep-update on its own) takes it first, makes other starts past MAKE_WAIT, and exits.
        reader = self.other(fcntl.LOCK_SH)
        maker = open(self.saved / saved_starts.LOCK_FILE.format(whose="dev-1234"), "a+", encoding="utf-8")
        self.addCleanup(maker.close)
        making = threading.Event()

        def said(line):
            self.said.append(line)
            if "runs using the saved starts" in line and not making.is_set():
                making.set()
                reader.close()
                fcntl.flock(maker, fcntl.LOCK_EX)
                threading.Timer(saved_starts.MAKE_WAIT * 2, maker.close).start()
        with mock.patch.object(saved_starts, "say", said), mock.patch.object(saved_starts, "MAKER_WAIT", 30):
            self.ensure({"a": "prep"}, {"prep": self.maker("prep", "a")})
        self.assertEqual(self.made, ["prep"])

    def test_a_refusal_is_said_at_once_though_a_maker_holds_the_lock(self):
        self.other(fcntl.LOCK_EX)
        began = time.monotonic()
        with mock.patch.object(saved_starts, "MAKER_WAIT", 30):
            with self.assertRaisesRegex(SystemExit, "not ready: a"):
                self.ensure({"a": "prep"}, {"prep": self.maker("prep")}, build=False)
            with self.assertRaisesRegex(SystemExit, "a cannot be made on this computer: offline"):
                self.ensure({"a": "prep"}, {"prep": self.maker("prep")}, cannot=lambda start, maker: "offline")
        self.assertLess(time.monotonic() - began, 5)

    def test_a_batch_holds_the_starts_shared_to_its_end_so_a_maker_elsewhere_waits(self):
        self.start("a")
        self.ensure({"a": "prep"}, {"prep": self.maker("prep")})
        other = open(self.saved / saved_starts.LOCK_FILE.format(whose="dev-1234"), "a+", encoding="utf-8")
        with self.assertRaises(BlockingIOError):
            fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.flock(other, fcntl.LOCK_SH | fcntl.LOCK_NB)   # another batch may read
        other.close()

    def test_a_maker_is_given_the_starts_it_is_to_make_only(self):
        self.start("a")
        self.ensure({"a": "prep", "b": "prep", "c": "prep-update"},
                    {"prep": self.maker("prep", "b"), "prep-update": self.maker("prep-update", "c")})
        self.assertEqual(self.given, [{"b"}, {"c"}])

    def test_a_start_whose_maker_the_suite_has_not_is_an_error_not_skipped(self):
        with self.assertRaisesRegex(SystemExit, r"a is to be made by prep-made-up.*prep, prep-update"):
            self.ensure({"a": "prep-made-up"}, {"prep": self.maker("prep"), "prep-update": self.maker("prep-update")})

    def test_a_start_that_cannot_be_made_here_refuses_at_once_with_why_and_the_command(self):
        self.start("a")
        with self.assertRaisesRegex(SystemExit, r"b cannot be made on this computer: no cloud here.*make prep"):
            self.ensure({"a": "prep", "b": "prep"}, {"prep": self.maker("prep", "b")},
                        cannot=lambda start, maker: "no cloud here" if start == "b" else None)
        self.assertEqual(self.made, [])
        # One that is ready is no matter: nothing is made, so nothing is asked of here.
        self.start("b")
        self.ensure({"a": "prep", "b": "prep"}, {"prep": self.maker("prep")}, cannot=lambda start, maker: "never")

    def test_a_batch_waiting_for_a_maker_gives_up_after_its_wait_and_a_check_does_not_wait_at_all(self):
        self.start("a")
        self.other(fcntl.LOCK_EX)
        began = time.monotonic()
        with self.assertRaisesRegex(SystemExit, "is held by it\\), which has not finished"):
            self.ensure({"a": "prep"}, {"prep": self.maker("prep")})
        self.assertGreaterEqual(time.monotonic() - began, 0.3)
        began = time.monotonic()
        with mock.patch.object(saved_starts, "MAKER_WAIT", 30), \
                self.assertRaisesRegex(SystemExit, "which has not finished"):
            self.ensure({"a": "prep"}, {"prep": self.maker("prep")}, build=False, wait=0)
        self.assertLess(time.monotonic() - began, 5)

    def test_the_refusal_does_not_promise_what_check_would_not_do(self):
        with self.assertRaises(SystemExit) as refused:
            self.ensure({"a": "prep"}, {"prep": self.maker("prep")}, build=False)
        self.assertNotIn("--no-prep", str(refused.exception))

    def test_a_ready_batch_looks_at_the_problems_once(self):
        self.start("a")
        looked = []
        self.ensure({"a": "prep"}, {"prep": self.maker("prep")}, problems=lambda starts: looked.append(1) or {})
        self.assertEqual(len(looked), 1)


class ReplaceTests(unittest.TestCase):
    """saved_starts.replace: a start made under another name, then put in place."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.final = Path(tmp.name) / "start@dev"
        self.final.mkdir()
        (self.final / "flash.bin").write_bytes(b"old")

    @staticmethod
    def fill(path):
        path.mkdir()
        (path / "flash.bin").write_bytes(b"new")

    def test_the_new_start_takes_the_place_of_the_old_with_its_recipe(self):
        saved_starts.replace(self.final, self.fill, {"v": 2})
        self.assertEqual((self.final / "flash.bin").read_bytes(), b"new")
        self.assertIsNone(saved_starts.recipe_problem(self.final, {"v": 2}))
        self.assertEqual(sorted(path.name for path in self.final.parent.iterdir()), [self.final.name])

    def test_a_making_that_fails_or_is_stopped_leaves_the_ready_start_as_it_was(self):
        def fails(path, error):
            path.mkdir()
            (path / "flash.bin").write_bytes(b"half")
            raise error("disk full")
        for error in (OSError, KeyboardInterrupt):
            with self.subTest(error=error), self.assertRaises(error):
                saved_starts.replace(self.final, lambda path: fails(path, error))
            self.assertEqual((self.final / "flash.bin").read_bytes(), b"old")
            self.assertEqual(sorted(path.name for path in self.final.parent.iterdir()), [self.final.name])

    def test_a_start_left_part_way_by_a_killed_making_is_cleared_first(self):
        saved_starts.making(self.final).mkdir()
        (saved_starts.making(self.final) / "stray").write_bytes(b"")
        saved_starts.replace(self.final, self.fill)
        self.assertFalse((self.final / "stray").exists())

    def test_where_there_is_none_yet_it_is_made_in_place(self):
        shutil.rmtree(self.final)
        saved_starts.replace(self.final, self.fill)
        self.assertEqual((self.final / "flash.bin").read_bytes(), b"new")


class NeedsTests(unittest.TestCase):
    """What every suite's batch and starts do alike with their Needs."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.saved = Path(tmp.name)
        self.made = []
        self.addCleanup(lambda: [saved_starts.HELD.pop(path).close() for path in list(saved_starts.HELD)])
        for patch in (mock.patch.object(saved_starts, "POLL", 0.01), mock.patch("builtins.print")):
            patch.start()
            self.addCleanup(patch.stop)

    def needs(self, **more):
        def make(mine):
            self.made.append(sorted(mine))
            for start in mine:
                (self.saved / f"{start}@dev").mkdir()
                (self.saved / f"{start}@dev" / "flash.bin").write_bytes(b"")
        return saved_starts.Needs(
            self.saved, lambda: "dev", lambda todo: {sc["start"]: "prep" for sc in todo if sc["start"]},
            lambda start: f"{start}@dev", {"prep": make}, "make {}".format, lambda starts: {}, **more)

    ROWS = [{"id": "a", "start": "x"}, {"id": "b", "start": "y"}, {"id": "c", "start": None}]

    def test_the_starts_the_scenarios_need_are_made_by_the_suites_names_and_kept_in_their_folders(self):
        saved_starts.ensure(self.needs(), self.ROWS)
        self.assertEqual(self.made, [["x", "y"]])
        self.assertTrue((self.saved / "x@dev" / "flash.bin").exists())

    def test_starts_takes_those_of_a_file_and_every_scenario_without_one(self):
        ids = self.saved / "ids.txt"
        ids.write_text("b\nno-such\n", encoding="utf-8")
        saved_starts.starts(self.needs(), self.ROWS, str(ids), again=False, check=False)
        self.assertEqual(self.made, [["y"]])
        saved_starts.starts(self.needs(), self.ROWS, None, again=False, check=False)
        self.assertEqual(self.made, [["y"], ["x"]])

    def test_check_says_what_is_not_ready_and_makes_nothing_and_says_ready_when_it_is(self):
        with self.assertRaisesRegex(SystemExit, "x@dev"):
            saved_starts.starts(self.needs(), self.ROWS, None, again=False, check=True)
        self.assertEqual(self.made, [])
        saved_starts.starts(self.needs(), self.ROWS, None, again=False, check=False)
        with mock.patch("builtins.print") as printed:
            saved_starts.starts(self.needs(), self.ROWS, None, again=False, check=True)
        printed.assert_called_with("saved starts ready")

    def test_a_start_the_suite_cannot_make_here_is_named_by_its_own_name_not_its_folders(self):
        with self.assertRaisesRegex(SystemExit, "x@dev cannot be made.*cloud"):
            saved_starts.ensure(self.needs(cannot=lambda start, maker: f"{start} needs the cloud"), self.ROWS[:1])

    def test_a_batch_waits_for_a_maker_longer_than_any_one_maker_of_either_family_may_take(self):
        for limit in (beken_suite.EARLIER_PREP_LIMIT, beken_suite.RUN_LIMIT, espressif_suite.RUN_LIMIT):
            self.assertGreater(saved_starts.MAKER_WAIT, saved_starts.ADMIT_WAIT + limit)


class OptionTests(unittest.TestCase):
    def parser(self):
        parser = argparse.ArgumentParser()
        parser.add_argument("command", choices=["prep", "batch", "starts"])
        saved_starts.add_options(parser, "batch", "starts")
        return parser

    def test_each_option_is_taken_by_the_command_it_is_for_only(self):
        parser = self.parser()
        for given, ok in ((["batch", "--no-prep"], True), (["starts", "--again", "--check"], True),
                          (["prep", "--again"], False), (["prep", "--check"], False), (["starts", "--no-prep"], False),
                          (["batch", "--check"], False), (["prep"], True), (["starts", "--again", "--only", "x"], True),
                          (["starts", "--again", "--pack", "f"], False), (["starts", "--again", "--groups"], False),
                          (["starts", "--again", "--unpack", "f"], False)):
            with self.subTest(given):
                args = parser.parse_args(given)
                if ok:
                    saved_starts.check_options(parser, args)
                else:
                    with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                        saved_starts.check_options(parser, args)


    def test_every_suites_main_refuses_two_things_asked_of_starts_and_does_neither(self):
        from tools.espressif.emulator.esp8266 import fault_suite as esp8266_suite
        clashes = (["--pack", "a.tar", "--unpack", "b.tar"], ["--check", "--groups"], ["--again", "--pack", "a.tar"])

        def beken(argv):
            return beken_suite.main(argv)

        def esp8266(argv):
            return esp8266_suite.main(argv)

        def espressif(argv):
            with mock.patch("sys.argv", ["fault_suite.py", *argv, "--device", "12:34:56:ab:cd:ef"]):
                return espressif_suite.main()
        for main in (beken, esp8266, espressif):
            for clash in clashes:
                with self.subTest(main=main.__name__, clash=clash), \
                        mock.patch.object(beken_suite.emulator_stats, "mark"), \
                        mock.patch.object(espressif_suite.emulator_stats, "mark"), \
                        mock.patch.object(beken_suite.folders, "migrate", return_value=[]), \
                        mock.patch.object(beken_suite.saved_starts, "starts") as made, \
                        mock.patch.object(beken_suite.saved_starts, "ensure") as ensured, \
                        mock.patch("sys.stderr", io.StringIO()) as err, self.assertRaises(SystemExit) as end:
                    main(["starts", *clash])
                self.assertEqual(end.exception.code, 2)
                self.assertIn("give one", err.getvalue())
                self.assertEqual((made.call_count, ensured.call_count), (0, 0))


class CrashTests(unittest.TestCase):
    """A making killed between its two renames, or a rename failing, loses no ready start."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.saved = Path(tmp.name)
        self.final = self.saved / "start@dev"

    def start(self, folder, text, sealed=False):
        folder.mkdir()
        (folder / "flash.bin").write_text(text, encoding="utf-8")
        if sealed:
            (folder / saved_starts.SEALED).write_text("[]", encoding="utf-8")
            saved_starts.seal_group([saved_starts.final_of(folder)])

    def test_a_kill_after_the_old_one_was_moved_aside_finishes_the_swap_from_the_sealed_new_one(self):
        self.start(saved_starts.old_of(self.final), "old")
        self.start(saved_starts.making(self.final), "new", sealed=True)
        saved_starts.recover(self.saved, "dev")
        self.assertEqual((self.final / "flash.bin").read_text(encoding="utf-8"), "new")
        self.assertEqual(sorted(path.name for path in self.saved.iterdir()), [self.final.name])

    def test_a_kill_with_the_new_one_not_whole_puts_the_old_one_back(self):
        self.start(saved_starts.old_of(self.final), "old")
        self.start(saved_starts.making(self.final), "half")
        saved_starts.recover(self.saved, "dev")
        self.assertEqual((self.final / "flash.bin").read_text(encoding="utf-8"), "old")
        self.assertEqual(sorted(path.name for path in self.saved.iterdir()), [self.final.name])

    def test_what_a_making_left_beside_a_start_that_is_there_is_removed_and_a_sealed_one_taken(self):
        self.start(self.final, "ready")
        self.start(saved_starts.old_of(self.final), "stale")
        self.start(saved_starts.making(self.final), "half")
        saved_starts.recover(self.saved, "dev")
        self.assertEqual((self.final / "flash.bin").read_text(encoding="utf-8"), "ready")
        self.assertEqual(sorted(path.name for path in self.saved.iterdir()), [self.final.name])
        self.start(saved_starts.making(self.final), "whole", sealed=True)
        saved_starts.recover(self.saved, "dev")
        self.assertEqual((self.final / "flash.bin").read_text(encoding="utf-8"), "whole")
        self.assertFalse((self.final / saved_starts.SEALED).exists())

    def test_another_devices_making_is_left_alone_under_its_own_lock(self):
        # Every device's starts are in one folder: one device's making once removed another's half made,
        # and swapped another's sealed one under its maker.
        theirs = self.saved / "start@other-1234"
        self.start(saved_starts.making(theirs), "half")
        self.start(theirs, "ready")
        self.start(saved_starts.old_of(self.saved / "sealed@other-1234"), "old")
        self.start(saved_starts.making(self.saved / "sealed@other-1234"), "whole", sealed=True)
        before = sorted(path.name for path in self.saved.iterdir())
        saved_starts.recover(self.saved, "dev")
        with saved_starts.exclusive(self.saved, "dev"):
            pass
        self.assertEqual(sorted(path.name for path in self.saved.iterdir() if not path.name.endswith(".lock")), before)
        saved_starts.LOCKED.clear()

    def test_a_second_rename_that_fails_puts_the_old_one_back_and_says_so(self):
        self.start(self.final, "old")
        self.start(saved_starts.making(self.final), "new")
        real, failed = os.replace, []

        def replace(source, destination):
            if Path(destination) == self.final and Path(source).name.endswith(saved_starts.MAKING) and not failed:
                failed.append(1)
                raise OSError("disk gone")
            return real(source, destination)
        with mock.patch.object(saved_starts.os, "replace", side_effect=replace), self.assertRaisesRegex(OSError, "gone"):
            saved_starts.put_in_place(self.final)
        self.assertEqual((self.final / "flash.bin").read_text(encoding="utf-8"), "old")

    def test_a_start_is_sealed_before_the_old_one_moves_so_a_kill_in_between_finds_it_whole(self):
        self.start(self.final, "old")
        self.start(saved_starts.making(self.final), "new")
        seen = []
        real = os.replace

        def replace(source, destination):
            if Path(source) in (self.final, saved_starts.making(self.final)):
                seen.append(saved_starts.committed(self.final))
            return real(source, destination)
        with mock.patch.object(saved_starts.os, "replace", side_effect=replace):
            saved_starts.put_in_place(self.final)
        self.assertEqual(seen, [True, True], "sealed, its group too, before either folder moves")
        self.assertEqual(sorted(path.name for path in self.saved.iterdir()), [self.final.name])

    def test_a_sealed_start_whose_group_was_never_sealed_is_removed_not_put_in_place(self):
        """Its group cut off part way through being sealed (read): none of it is taken, so neither is this."""
        self.start(self.final, "ready")
        self.start(saved_starts.making(self.final), "new")
        (saved_starts.making(self.final) / saved_starts.SEALED).write_text("[]", encoding="utf-8")
        saved_starts.seal_group([self.saved / "other@dev"])
        saved_starts.recover(self.saved, "dev")
        self.assertEqual((self.final / "flash.bin").read_text(encoding="utf-8"), "ready")
        self.assertEqual(sorted(path.name for path in self.saved.iterdir()), [self.final.name])

    def test_a_seal_cut_off_as_it_is_written_is_no_seal_and_the_start_there_is_left(self):
        """Stopped between the seal's open and its write, or part way through it (a full disk): no seal is
        there whole, so recover removes the copy rather than take it for one sealed with no moves."""
        for written in ("", '[["kept/a.jou'):
            with self.subTest(written=written):
                self.start(self.final, "ready")
                self.start(saved_starts.making(self.final), "new")
                (saved_starts.making(self.final) / saved_starts.SEALED).write_text(written, encoding="utf-8")
                saved_starts.recover(self.saved, "dev")
                self.assertEqual((self.final / "flash.bin").read_text(encoding="utf-8"), "ready")
                self.assertEqual(sorted(path.name for path in self.saved.iterdir()), [self.final.name])
                shutil.rmtree(self.final)


class ExclusiveTests(unittest.TestCase):
    """The lock on a device's starts, taken by every making."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.saved = Path(tmp.name) / "saved"
        self.said = []
        for patch in (mock.patch.object(saved_starts, "POLL", 0.01), mock.patch.object(saved_starts, "MAKE_WAIT", 0.3),
                      mock.patch.object(saved_starts, "MAKER_WAIT", 0.3),
                      mock.patch.object(saved_starts, "say", self.said.append)):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(lambda: [saved_starts.HELD.pop(path).close() for path in list(saved_starts.HELD)])
        self.addCleanup(saved_starts.LOCKED.clear)

    def other(self, mode):
        """Another run's open file on the lock, locked as `mode`."""
        self.saved.mkdir(exist_ok=True)
        handle = open(self.saved / saved_starts.LOCK_FILE.format(whose="dev"), "a+", encoding="utf-8")
        self.addCleanup(handle.close)
        fcntl.flock(handle, mode)
        return handle

    def test_a_making_on_its_own_waits_for_a_batch_reading_the_starts_then_refuses(self):
        self.other(fcntl.LOCK_SH)   # a batch
        with self.assertRaisesRegex(SystemExit, r"this tree's are in use.*another run"), \
                saved_starts.exclusive(self.saved, "dev", "start@dev (not made)"):
            self.fail("made under a batch")
        self.assertTrue(self.said)

    def test_a_making_on_its_own_takes_the_lock_and_lets_it_go_after(self):
        with saved_starts.exclusive(self.saved, "dev"):
            probe = open(self.saved / saved_starts.LOCK_FILE.format(whose="dev"), "a+", encoding="utf-8")
            self.addCleanup(probe.close)
            with self.assertRaises(BlockingIOError):
                fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
        fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)   # let go

    def test_two_makings_of_one_device_take_turns_and_one_inside_another_takes_no_second(self):
        with saved_starts.exclusive(self.saved, "dev"):
            with saved_starts.exclusive(self.saved, "dev"):   # a maker inside ensure's, or prep inside prep
                pass
            self.assertEqual(len(saved_starts.LOCKED), 1)
        self.assertEqual(saved_starts.LOCKED, set())
        self.other(fcntl.LOCK_EX)   # another making
        with self.assertRaisesRegex(SystemExit, "in use"), saved_starts.exclusive(self.saved, "dev"):
            pass

    def test_a_making_puts_right_what_a_killed_one_left_under_the_lock(self):
        final = self.saved / "start@dev"
        saved_starts.making(final).mkdir(parents=True)
        (saved_starts.making(final) / "stray").write_text("", encoding="utf-8")
        with saved_starts.exclusive(self.saved, "dev"):
            self.assertFalse(saved_starts.making(final).exists())

    def held_shared(self):
        """A batch's lock on the starts, held shared (ensure)."""
        self.saved.mkdir(exist_ok=True)
        path = self.saved / saved_starts.LOCK_FILE.format(whose="dev")
        saved_starts.HELD[path] = open(path, "a+", encoding="utf-8")
        fcntl.flock(saved_starts.HELD[path], fcntl.LOCK_SH)
        return path

    def test_the_shared_lock_a_batch_holds_is_given_back_after_a_making_inside_it(self):
        needs = saved_starts.Needs(self.saved, lambda: "dev", lambda todo: {"a": "prep"}, str,
                                   {"prep": lambda names: self.made(names)}, "make {}".format, lambda starts: {})
        saved_starts.ensure(needs, [{}])
        handle = saved_starts.HELD[self.saved / saved_starts.LOCK_FILE.format(whose="dev")]
        probe = open(handle.name, "a+", encoding="utf-8")
        self.addCleanup(probe.close)
        fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)   # shared still: a batch may read
        with self.assertRaises(BlockingIOError):
            fcntl.flock(probe, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_a_making_that_fails_says_why_at_once_though_the_lock_cannot_be_given_back(self):
        # It once waited up to MAKER_WAIT for the shared lock, then said only that the starts were busy.
        path = self.held_shared()
        real = saved_starts.acquire

        def acquire(handle, mode, wait, what):
            return False if mode == fcntl.LOCK_SH else real(handle, mode, wait, what)   # another maker got in
        with mock.patch.object(saved_starts, "acquire", side_effect=acquire), \
                mock.patch.object(saved_starts, "MAKER_WAIT", 30), self.assertRaisesRegex(ValueError, "disk full"):
            with saved_starts.exclusive(self.saved, "dev"):
                raise ValueError("disk full")
        self.assertNotIn(path, saved_starts.HELD)

    def made(self, names):
        for name in names:
            (self.saved / name).mkdir()
            (self.saved / name / "flash.bin").write_bytes(b"")

    def test_the_wait_for_room_for_the_emulator_under_the_lock_is_bounded(self):
        with mock.patch.object(saved_starts.emulator_cap, "admitted") as admitted:
            admitted.return_value.__enter__.return_value = None   # the halt came first
            with mock.patch.object(saved_starts, "ADMIT_WAIT", 0.01), \
                    self.assertRaisesRegex(SystemExit, r"no room for the emulator.*lock on them is let go"), \
                    saved_starts.admitted("espressif", [1], "esp32c3"):
                self.fail("ran with no slot")
        stopping = admitted.call_args.args[3]
        self.assertIsInstance(stopping, threading.Event)

    def test_a_slot_given_is_held_for_the_block_and_the_timer_cancelled(self):
        with mock.patch.object(saved_starts.emulator_cap, "admitted") as admitted:
            admitted.return_value.__enter__.return_value = object()
            with saved_starts.admitted("espressif", [1], "esp32c3"):
                self.assertFalse(admitted.call_args.args[3].is_set())
            admitted.return_value.__exit__.assert_called_once()


class SourcesTests(unittest.TestCase):
    """A start made from another is made again where that is; nothing is looked at to refuse."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.saved = Path(tmp.name)
        self.made = []
        self.stale = True
        self.addCleanup(lambda: [saved_starts.HELD.pop(path).close() for path in list(saved_starts.HELD)])
        for patch in (mock.patch.object(saved_starts, "POLL", 0.01), mock.patch("builtins.print")):
            patch.start()
            self.addCleanup(patch.stop)

    def needs(self, **more):
        def make(starts):
            self.stale = False
            self.made.append(sorted(starts))
            for start in sorted(starts):   # the base first, as a maker does
                self.keep(start, b"made")
        return saved_starts.Needs(
            self.saved, lambda: "dev", lambda todo: {"copy": "prep", "base": "prep"}, lambda start: f"{start}@dev",
            {"prep": make}, "make {}".format, lambda starts: {"base": "stale"} if self.stale else {},
            sources={"copy": "base"}, **more)

    def keep(self, start, flash):
        """`start` saved with `flash`: the copy as made from the base as it is now."""
        folder = self.saved / f"{start}@dev"
        saved_starts.replace(folder, lambda path: (path.mkdir(), (path / "flash.bin").write_bytes(flash)),
                             source=self.saved / "base@dev" if start == "copy" else None)

    def test_a_copy_of_a_start_made_again_is_made_again_too(self):
        self.keep("base", b"base"), self.keep("copy", b"copy")
        saved_starts.ensure(self.needs(), [{}])
        self.assertEqual(self.made, [["base", "copy"]])

    def test_a_copy_of_a_start_made_again_since_is_made_again_when_next_looked_at(self):
        # A batch that did not need the copy remade the base (a pin moved): the copy held what the base held before.
        self.stale = False
        self.keep("base", b"base"), self.keep("copy", b"copy")
        saved_starts.ensure(self.needs(), [{}])
        self.assertEqual(self.made, [])
        self.keep("base", b"base, made again")
        left = saved_starts.unready(self.needs(), {"copy": "prep", "base": "prep"})
        self.assertEqual(left, {"copy": saved_starts.SOURCE_MOVED.format(source="base@dev")})
        saved_starts.ensure(self.needs(), [{}])
        self.assertEqual(self.made, [["copy"]])
        # One with no record of what it was made from (made before it was kept) is made again too.
        (self.saved / "copy@dev" / saved_starts.SOURCE_FILE).unlink()
        self.assertIn("copy", saved_starts.unready(self.needs(), {"copy": "prep", "base": "prep"}))

    def test_no_start_can_be_ready_yet_refuses_with_the_command_and_looks_at_no_name(self):
        looked = []
        needs = self.needs(absent=lambda: "no dump here")
        needs = dataclasses.replace(needs, name=lambda start: looked.append(start) or f"{start}@dev")
        with self.assertRaisesRegex(SystemExit, r"copy \(no dump here\), base \(no dump here\).*make prep"):
            saved_starts.ensure(needs, [{}], build=False)
        self.assertEqual(looked, [])

    def test_where_it_cannot_be_fetched_it_refuses_before_any_fetch_and_otherwise_goes_on_to_make(self):
        looked = []
        needs = dataclasses.replace(self.needs(absent=lambda: "no dump here"),
                                    cannot=lambda start, maker: "offline", name=lambda start: looked.append(start))
        with self.assertRaisesRegex(SystemExit, "cannot be made on this computer: offline"):
            saved_starts.ensure(needs, [{}])
        self.assertEqual(looked, [])
        saved_starts.ensure(self.needs(absent=lambda: "no dump here"), [{}])
        self.assertEqual(self.made, [["base", "copy"]])


class OfKindTests(unittest.TestCase):
    def test_every_device_of_the_kind_and_no_other(self):
        with tempfile.TemporaryDirectory() as saved:
            for folder in ("stub-suite-esphome@sonoff-s60-2df0", "stub-suite-esphome@sonoff-s60-2df1",
                           "stub-suite-esphome@sonoff-s61", "stub-suite-esphome-earlier@sonoff-s60-2df0",
                           "stub-suite-esphome"):
                Path(saved, folder).mkdir()
            found = saved_starts.of_kind(Path(saved), "stub-suite-esphome", kinds.SONOFF_S60)
        self.assertEqual([path.name for path in found],
                         ["stub-suite-esphome@sonoff-s60-2df0", "stub-suite-esphome@sonoff-s60-2df1"])


class Going:
    """A prep's workers, as make_chains asks them: going until stop()."""

    def __init__(self):
        self.on = True

    def going(self):
        return self.on


class ChainTests(unittest.TestCase):
    """make_chains: a prep's chains side by side, each on an instance of its own."""

    def setUp(self):
        self.said = []
        for patch in (mock.patch.object(saved_starts, "say", self.said.append),
                      mock.patch.object(saved_starts, "CHAIN_POLL", 0.01)):
            patch.start()
            self.addCleanup(patch.stop)
        self.lock = threading.Lock()
        self.running, self.most, self.log = set(), 0, []

    def chain(self, name, after=(), fails=None, hold=0.05):
        def run(n):
            with self.lock:
                self.assertNotIn(n, {m for _, m in self.running}, "one instance, one chain at a time")
                self.running.add((name, n))
                self.most = max(self.most, len(self.running))
                self.log.append(("began", name, n))
            time.sleep(hold)
            with self.lock:
                self.running.discard((name, n))
                self.log.append(("ended", name, n))
            if fails:
                raise SystemExit(fails)
        return saved_starts.Chain(name, run, tuple(after))

    def test_as_many_run_at_once_as_there_are_instances_each_on_its_own(self):
        saved_starts.make_chains([self.chain(f"c{i}") for i in range(7)], [81, 82, 83], Going())
        self.assertEqual(self.most, 3)
        self.assertEqual({n for _, _, n in self.log}, {81, 82, 83})
        self.assertEqual(len([entry for entry in self.log if entry[0] == "ended"]), 7)

    def test_a_chain_made_after_another_begins_once_that_one_has_ended(self):
        chains = [self.chain("live", after=["base"], hold=0.01), self.chain("base", hold=0.1), self.chain("other")]
        saved_starts.make_chains(chains, [1, 2, 3], Going())
        ended = next(i for i, entry in enumerate(self.log) if entry[:2] == ("ended", "base"))
        began = next(i for i, entry in enumerate(self.log) if entry[:2] == ("began", "live"))
        self.assertLess(ended, began)

    def test_a_chain_that_fails_is_named_with_why_the_others_finish_and_what_comes_after_it_does_not_run(self):
        chains = [self.chain("bad", fails="the device did not come online"), self.chain("after-bad", after=["bad"]),
                  self.chain("good")]
        with self.assertRaises(SystemExit) as failed:
            saved_starts.make_chains(chains, [1, 2], Going())
        said = str(failed.exception)
        self.assertIn("2 of 3 prep chains", said)
        self.assertIn("bad: the device did not come online", said)
        self.assertIn("after-bad: not run: it is made after bad, which failed", said)
        self.assertIn(("ended", "good"), [entry[:2] for entry in self.log])
        self.assertNotIn("after-bad", [entry[1] for entry in self.log])
        self.assertIn("prep: bad failed: the device did not come online", self.said, "said at once, too")

    def test_any_error_of_a_chain_is_its_failure_not_the_preps_death(self):
        def broken(n):
            raise FileNotFoundError("no flash.journal")
        with self.assertRaisesRegex(SystemExit, "1 of 2 .*broken: no flash.journal"):
            saved_starts.make_chains([saved_starts.Chain("broken", broken), self.chain("good")], [1], Going())
        self.assertIn(("ended", "good"), [entry[:2] for entry in self.log])

    def test_none_begins_once_the_prep_is_told_to_stop(self):
        crew = Going()

        def stopping(n):
            crew.on = False
        with self.assertRaisesRegex(SystemExit, "later: not run: the prep was stopped first"):
            saved_starts.make_chains([saved_starts.Chain("first", stopping), self.chain("later")], [1], crew)
        self.assertEqual(self.log, [])

    def test_chains_in_a_ring_or_of_one_name_are_refused(self):
        with self.assertRaisesRegex(ValueError, "ring"):
            saved_starts.make_chains([self.chain("a", after=["b"]), self.chain("b", after=["a"])], [1], Going())
        with self.assertRaises(ValueError):
            saved_starts.make_chains([self.chain("a"), self.chain("a")], [1], Going())

    def test_a_chain_made_after_one_this_prep_does_not_make_does_not_wait_for_it(self):
        saved_starts.make_chains([self.chain("live", after=["made-before"])], [1], Going())
        self.assertEqual([entry[:2] for entry in self.log], [("began", "live"), ("ended", "live")])

    def test_how_many_at_once_is_the_suites_setting_or_the_cores_at_most_its_chains(self):
        with mock.patch.dict(os.environ, {"MADE_UP_WORKERS": "3"}):
            self.assertEqual(saved_starts.at_once("MADE_UP_WORKERS", "esp8266", 14), 3)
            self.assertEqual(saved_starts.at_once("MADE_UP_WORKERS", "esp8266", 2), 2)
        with mock.patch.dict(os.environ, {"MADE_UP_WORKERS": ""}), \
                mock.patch.object(saved_starts.cpu_load, "computer_cores", return_value=8):
            self.assertEqual(saved_starts.at_once("MADE_UP_WORKERS", "esp8266", 14), 8)
            self.assertEqual(saved_starts.at_once("MADE_UP_WORKERS", "esp32", 14), 4)
            self.assertEqual(saved_starts.at_once("MADE_UP_WORKERS", "esp8266", 0), 1)

    def test_a_workers_setting_that_is_no_whole_number_is_refused_naming_it(self):
        for given in ("x", "0", "-2", "1.5"):
            with self.subTest(given=given), mock.patch.dict(os.environ, {"MADE_UP_WORKERS": given}), \
                    self.assertRaisesRegex(SystemExit, f"MADE_UP_WORKERS='{given}': a whole number"):
                saved_starts.at_once("MADE_UP_WORKERS", "esp8266", 14)

    def test_chains_and_no_instance_to_run_them_on_are_refused_not_waited_on_for_ever(self):
        raised = []

        def making():
            try:
                saved_starts.make_chains([self.chain("a")], [], Going())
            except ValueError as exc:
                raised.append(exc)
        thread = threading.Thread(target=making, daemon=True)
        thread.start()
        thread.join(2)
        self.assertFalse(thread.is_alive(), "still waiting")
        self.assertEqual(len(raised), 1)
        saved_starts.make_chains([], [], Going())   # nothing to make: nothing to run it on


class ChainsSavingTests(unittest.TestCase):
    """The chains of one prep that save their starts at the same moment: one device's, so one group file."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.saved = Path(tmp.name)
        self.addCleanup(saved_starts.LOCKED.clear)
        for patch in (mock.patch.object(saved_starts, "say"), mock.patch.object(saved_starts, "CHAIN_POLL", 0.01)):
            patch.start()
            self.addCleanup(patch.stop)

    def save(self, start, text):
        def fill(path):
            path.mkdir()
            (path / "flash.bin").write_text(text, encoding="utf-8")
        saved_starts.replace(self.saved / f"{start}@dev", fill)

    def left(self):
        return {path.name: (path / "flash.bin").read_text(encoding="utf-8")
                for path in self.saved.iterdir() if not path.name.endswith(".lock")}

    def test_chains_that_save_at_the_same_moment_each_put_their_start_in_place(self):
        names, rounds = [f"start{i}" for i in range(8)], 25
        together = threading.Barrier(len(names))

        def chain(name):
            def run(n):
                for turn in range(rounds):
                    together.wait(30)
                    self.save(name, f"{name} {turn}")
            return saved_starts.Chain(name, run)
        with saved_starts.exclusive(self.saved, "dev"):
            saved_starts.make_chains([chain(name) for name in names], range(1, 9), Going())
        self.assertEqual(self.left(), {f"{name}@dev": f"{name} {rounds - 1}" for name in names})

    def test_a_prep_killed_as_one_of_two_chains_saves_leaves_each_start_whole(self):
        """Killed at each rename of one chain's start while the other's waits to save: the next making's
        recover finishes the one sealed, and the other's start is there whole, the old or the new."""
        real = os.replace
        for last in range(1, 7):
            for start in ("a", "b"):
                self.save(start, "old")
            child = os.fork()
            if child == 0:
                together, moves = threading.Barrier(2), []

                def killed(source, target):
                    moves.append(1)
                    if len(moves) == last:
                        os._exit(0)
                    real(source, target)

                def chain(name):
                    def run(n):
                        together.wait(30)
                        self.save(name, "new")
                    return saved_starts.Chain(name, run)
                try:
                    with mock.patch.object(saved_starts.os, "replace", killed), \
                            saved_starts.exclusive(self.saved, "dev"):
                        saved_starts.make_chains([chain("a"), chain("b")], [1, 2], Going())
                finally:
                    os._exit(1)
            with self.subTest(killed_at_move=last):
                self.assertEqual(os.waitpid(child, 0)[1], 0)
                sealed = [path.name.removesuffix(saved_starts.MAKING) for path in self.saved.glob("*.making")
                          if saved_starts.committed(saved_starts.final_of(path))]
                with saved_starts.exclusive(self.saved, "dev"):
                    pass
                left = self.left()
                self.assertEqual(set(left), {"a@dev", "b@dev"})
                self.assertLessEqual(set(left.values()), {"old", "new"})
                self.assertTrue(all(left[name] == "new" for name in sealed), (sealed, left))
                if last > 3:   # the first chain's three moves were done: its start is the new one
                    self.assertIn("new", left.values())

    def test_a_chain_that_takes_the_lock_its_prep_holds_puts_nothing_right_of_anothers_making(self):
        """recover is the lock's first taker's alone: a chain's own look (exclusive inside the prep's) leaves
        the start another chain is making, and one it is putting in place."""
        half, looked = threading.Event(), threading.Event()

        def making(n):
            def fill(path):
                path.mkdir()
                half.set()
                self.assertTrue(looked.wait(30))
                (path / "flash.bin").write_text("made", encoding="utf-8")
            saved_starts.replace(self.saved / "a@dev", fill)

        def looking(n):
            self.assertTrue(half.wait(30))
            with saved_starts.exclusive(self.saved, "dev"):
                looked.set()
        with saved_starts.exclusive(self.saved, "dev"):
            saved_starts.make_chains([saved_starts.Chain("a", making), saved_starts.Chain("b", looking)], [1, 2],
                                     Going())
        self.assertEqual(self.left(), {"a@dev": "made"})


class SpreadTests(unittest.TestCase):
    """What a prep spread over machines asks of a tree: its starts' groups, some of them, packed and unpacked."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.addCleanup(lambda: [saved_starts.HELD.pop(path).close() for path in list(saved_starts.HELD)])
        for patch in (mock.patch.object(saved_starts, "POLL", 0.01), mock.patch("builtins.print")):
            patch.start()
            self.addCleanup(patch.stop)

    def needs(self, tree, stale=(), recipe=None, **more):
        """A tree's Needs: starts a, b (made from a), c, d (made with c by one run), e; each with a journal beside it.
        With a `recipe`, a start is ready only where it was made with it, as each suite looks at its own: through
        at(), with its journal, which must say "program" (a suite's walk)."""
        saved = self.root / tree / "saved"

        def kept(start):
            return [saved.parent / "suite/journals" / f"{start}.journal"]

        def problems(starts):
            found = {start: "stale" for start in starts if start in stale}
            for start in starts:
                if recipe is not None and (why := saved_starts.recipe_problem(saved_starts.at(saved / f"{start}@dev"),
                                                                              recipe)):
                    found.setdefault(start, why)
                journal = saved_starts.at(kept(start)[0])
                if recipe is not None and "program" not in (journal.read_text(encoding="utf-8")
                                                            if journal.exists() else ""):
                    found.setdefault(start, "its journal does not walk")
            return found
        return saved_starts.Needs(
            saved, lambda: "dev", lambda todo: {start: "prep" for start in "abcde"}, lambda start: f"{start}@dev",
            {"prep": lambda starts: None}, "make {}".format, problems, sources={"b": "a"},
            together=lambda: [{"c", "d"}], kept=more.pop("kept", kept), **more)

    def make(self, needs, start, flash=b"made", recipe=None, journal="program"):
        def fill(path):
            path.mkdir(parents=True)
            (path / "flash.bin").write_bytes(flash)
            (path / "work/captures").mkdir(parents=True)
            (path / "work/captures/run.log").write_text("a run", encoding="utf-8")
        saved_starts.replace(needs.saved / f"{start}@dev", fill, recipe,
                             source=needs.saved / f"{needs.sources[start]}@dev" if start in needs.sources else None)
        kept = needs.kept(start)[0]
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_text(f"#1 {journal} 0x0 {start}", encoding="utf-8")

    def test_starts_are_grouped_by_what_each_is_made_from_and_with(self):
        needs = self.needs("one")
        self.assertEqual(saved_starts.made_apart(needs, needs.needed([])), [["a", "b"], ["c", "d"], ["e"]])

    def test_only_takes_the_starts_named_and_those_they_are_made_from(self):
        needs = self.needs("one")
        self.assertEqual(list(saved_starts.chosen(needs, needs.needed([]), ["b", "e"])), ["a", "b", "e"])
        self.assertEqual(list(saved_starts.chosen(needs, needs.needed([]), [])), list("abcde"))
        with self.assertRaisesRegex(SystemExit, "no scenario begins from x"):
            saved_starts.chosen(needs, needs.needed([]), ["x"])

    def test_a_start_packed_in_one_tree_is_put_in_place_whole_in_another_with_what_is_kept_beside_it(self):
        one, two = self.needs("one"), self.needs("two")
        for start in "ab":
            self.make(one, start)
        packed = self.root / "starts.tar"
        with open(packed, "wb") as out:
            self.assertEqual(saved_starts.write(one, {"a": "prep", "b": "prep", "c": "prep"}, out), ["a", "b"],
                             "c, not made, is not sent")
        with open(packed, "rb") as source:
            self.assertEqual(saved_starts.read(two, two.needed([]), source), (["a", "b"], {}))
        for start in "ab":
            for name in ("flash.bin", "work/captures/run.log", saved_starts.SOURCE_FILE):
                if name != saved_starts.SOURCE_FILE or start == "b":
                    self.assertEqual((two.saved / f"{start}@dev" / name).read_bytes(),
                                     (one.saved / f"{start}@dev" / name).read_bytes())
            self.assertEqual(two.kept(start)[0].read_text(encoding="utf-8"), f"#1 program 0x0 {start}")
        self.assertEqual(saved_starts.unready(two, {"a": "prep", "b": "prep"}), {}, "ready as if made there")
        self.assertEqual(sorted(path.name for path in two.saved.iterdir() if not path.name.startswith(".")),
                         ["a@dev", "b@dev"], "nothing left half way")

    def test_a_copy_keeps_each_files_and_folders_time_so_its_runs_are_in_the_same_order(self):
        """runs.run_directories orders a device's runs by when each last wrote its state: a copy unpacked with
        every file's time 'now' took the wrong run for the latest (left_on_esphome)."""
        one, two = self.needs("one"), self.needs("two")
        self.make(one, "a")
        runs_at = one.saved / f"a@dev/work/captures/devices/{MAC.replace(':', '')}/{records.RUNS}"
        # The first run by name wrote last, so neither the tar's order nor the names give the latest.
        for name, when in (("run-1", 1_700_000_200.25), ("run-2", 1_700_000_100.5)):
            (runs_at / name).mkdir(parents=True)
            (runs_at / name / "autoflash-state.json").write_text("{}", encoding="utf-8")
            os.utime(runs_at / name / "autoflash-state.json", (when, when))
            os.utime(runs_at / name, (when + 1, when + 1))
        os.utime(one.kept("a")[0], (1_700_000_300, 1_700_000_300))

        def times(needs):
            folder = needs.saved / "a@dev"
            return ({path.relative_to(folder).as_posix(): path.stat().st_mtime for path in folder.rglob("*")},
                    needs.kept("a")[0].stat().st_mtime)

        def latest_first(needs):
            with mock.patch.object(records, "CAPTURES", needs.saved / "a@dev/work/captures"):
                return [path.name for path in reversed(runs.run_directories())]
        packed = self.root / "starts.tar"
        with open(packed, "wb") as out:
            saved_starts.write(one, {"a": "prep"}, out)
        time.sleep(0.05)   # so that a time not kept shows
        with open(packed, "rb") as source:
            self.assertEqual(saved_starts.read(two, {"a": "prep"}, source), (["a"], {}))
        self.assertEqual(times(two), times(one))
        self.assertEqual(latest_first(one), ["run-1", "run-2"])
        self.assertEqual(latest_first(two), latest_first(one))

    def test_a_copy_made_from_another_flash_than_the_trees_is_not_taken_and_the_trees_own_is_left(self):
        """made-from.sha256 holds for a copy: one whose base in this tree differs is not ready, so not taken."""
        one, two = self.needs("one"), self.needs("two")
        for start in "ab":
            self.make(one, start)
        packed = self.root / "starts.tar"
        with open(packed, "wb") as out:
            saved_starts.write(one, {"b": "prep"}, out)
        self.make(two, "a", flash=b"made otherwise")
        self.make(two, "b", flash=b"made here")
        with open(packed, "rb") as source:
            taken, refused = saved_starts.read(two, {"b": "prep"}, source)
        self.assertEqual((taken, list(refused)), ([], [("b", "a")]))
        self.assertIn("b@dev: made from a@dev", refused[("b", "a")])
        self.assertEqual((two.saved / "b@dev/flash.bin").read_bytes(), b"made here")
        self.assertEqual(saved_starts.unready(two, {"a": "prep", "b": "prep"}), {})

    def test_a_copy_not_ready_here_is_checked_before_it_takes_any_place_and_the_ready_start_is_left(self):
        """Another recipe (another CA), or a journal that does not walk here: the copy is refused where it was
        unpacked, the start here and its journal are left as they were, and starts --unpack exits non-zero
        naming it and why; a copy ready here beside it is taken."""
        one, two = self.needs("one"), self.needs("two", recipe="this-ca")
        self.make(one, "c", recipe="other-ca")
        self.make(one, "e", recipe="this-ca")
        self.make(two, "c", flash=b"ready here", recipe="this-ca", journal="program here")
        packed = self.root / "starts.tar"
        with open(packed, "wb") as out:
            self.assertEqual(saved_starts.write(one, {"c": "prep", "e": "prep"}, out), ["c", "e"])
        with open(packed, "rb") as source:
            taken, refused = saved_starts.read(two, {"c": "prep", "e": "prep"}, source)
        self.assertEqual(taken, ["e"])
        self.assertEqual(list(refused), [("c", "d")], "named by its group: c and d are made by one run")
        self.assertIn("c@dev: made with other firmware", refused[("c", "d")])
        self.assertEqual((two.saved / "c@dev/flash.bin").read_bytes(), b"ready here")
        self.assertEqual(two.kept("c")[0].read_text(encoding="utf-8"), "#1 program here 0x0 c")
        self.assertEqual(saved_starts.unready(two, {"c": "prep", "e": "prep"}), {})
        self.assertEqual(sorted(path.name for path in two.saved.iterdir() if not path.name.startswith(".")),
                         ["c@dev", "e@dev"], "no copy left beside them")
        self.assertEqual(sorted(path.name for path in two.kept("c")[0].parent.iterdir()),
                         ["c.journal", "e.journal"])
        with mock.patch("builtins.print"), \
                self.assertRaisesRegex(SystemExit, "not put in place.*c@dev .*other firmware"):
            saved_starts.starts(two, [], None, False, False, only=["c", "e"], unpack=str(packed))
        self.assertEqual((two.saved / "c@dev/flash.bin").read_bytes(), b"ready here")

    def test_a_copy_whose_journal_does_not_walk_here_is_not_taken(self):
        one, two = self.needs("one", recipe="this-ca"), self.needs("two", recipe="this-ca")
        self.make(one, "e", recipe="this-ca")
        packed = self.root / "starts.tar"
        with open(packed, "wb") as out:
            saved_starts.write(one, {"e": "prep"}, out)
        rewritten = io.BytesIO()   # the same start, its journal one this tree's walk does not hold
        with tarfile.open(packed) as tar, tarfile.open(fileobj=rewritten, mode="w") as out:
            for member in tar:
                data = tar.extractfile(member).read() if member.isfile() else None
                if member.name.endswith("e.journal"):
                    data = b"#1 erase 0x0 e"
                    member.size = len(data)
                out.addfile(member, io.BytesIO(data) if data is not None else None)
        rewritten.seek(0)
        self.assertEqual(saved_starts.read(two, {"e": "prep"}, rewritten),
                         ([], {("e",): "e@dev: its journal does not walk"}))
        self.assertFalse((two.saved / "e@dev").exists())
        self.assertFalse(two.kept("e")[0].exists())

    def test_starts_packed_at_another_commit_are_refused_and_nothing_put_in_place(self):
        one, two = self.needs("one"), self.needs("two")
        self.make(one, "e")
        packed = self.root / "starts.tar"
        with open(packed, "wb") as out, mock.patch.object(saved_starts, "commit", return_value="c0ffee" * 6):
            saved_starts.write(one, {"e": "prep"}, out)
        with open(packed, "rb") as source, mock.patch.object(saved_starts, "commit", return_value="beef" * 10), \
                self.assertRaisesRegex(SystemExit, "packed in a tree at c0ffeec0ffee, and this one is at beefbeef"):
            saved_starts.read(two, {"e": "prep"}, source)
        self.assertFalse((two.saved / "e@dev").exists())
        self.assertFalse(saved_starts.making(two.saved / "e@dev").exists())

    def test_files_kept_outside_the_saved_starts_folder_are_refused_with_why(self):
        outside = self.root / "elsewhere/e.journal"
        one = self.needs("one", kept=lambda start: [outside])
        one.saved.mkdir(parents=True)
        for call in (lambda: saved_starts.write(one, {"e": "prep"}, io.BytesIO()),
                     lambda: saved_starts.read(one, {"e": "prep"}, io.BytesIO())):
            with self.subTest(), self.assertRaisesRegex(SystemExit, f"{outside} is kept beside a saved start, but "
                                                                     f"is not under {one.saved.parent}"):
                call()

    def test_a_copy_cut_off_part_way_puts_nothing_in_place_and_leaves_the_start_there(self):
        one, two = self.needs("one"), self.needs("two")
        self.make(one, "a", flash=b"new" * 100000)
        self.make(two, "a", flash=b"old")
        packed = self.root / "starts.tar"
        with open(packed, "wb") as out:
            saved_starts.write(one, {"a": "prep"}, out)
        cut = packed.read_bytes()[:150000]
        with self.assertRaises(tarfile.ReadError):
            saved_starts.read(two, {"a": "prep"}, io.BytesIO(cut))
        self.assertEqual((two.saved / "a@dev/flash.bin").read_bytes(), b"old")
        self.assertFalse(saved_starts.making(two.saved / "a@dev").exists())

    def test_a_source_whose_taking_would_leave_a_ready_start_here_made_from_it_unready_is_refused_naming_it(self):
        """A pack of a alone (as --only a packs it), into a tree with a and b ready: a is not taken, as b
        here, made from a here, would be left unready; nothing here changes, and starts --unpack exits
        non-zero naming the group."""
        one, two = self.needs("one"), self.needs("two")
        self.make(one, "a", flash=b"made in one")
        self.make(two, "a", flash=b"made in two")
        self.make(two, "b")
        packed = self.root / "starts.tar"
        with open(packed, "wb") as out:
            self.assertEqual(saved_starts.write(one, {"a": "prep"}, out), ["a"])
        with open(packed, "rb") as source:
            taken, refused = saved_starts.read(two, two.needed([]), source)
        self.assertEqual((taken, list(refused)), ([], [("a", "b")]))
        self.assertIn("taking them would leave b@dev here, made from one of them, not ready", refused[("a", "b")])
        self.assertEqual((two.saved / "a@dev/flash.bin").read_bytes(), b"made in two")
        self.assertEqual(saved_starts.unready(two, {"a": "prep", "b": "prep"}), {})
        with self.assertRaisesRegex(SystemExit, "not put in place, each group whole .*a@dev b@dev .*b@dev here"):
            saved_starts.starts(two, [], None, False, False, unpack=str(packed))
        self.assertEqual(saved_starts.unready(two, {"a": "prep", "b": "prep"}), {})
        fresh = self.needs("three")   # where no b is ready, a is taken
        with open(packed, "rb") as source:
            self.assertEqual(saved_starts.read(fresh, fresh.needed([]), source), (["a"], {}))

    def test_a_group_one_of_whose_copies_is_not_ready_here_is_not_taken_and_its_starts_here_stay_ready(self):
        """a and b (made from a) both packed, b's copy not ready here (its journal does not walk): a's copy
        would be ready, but taking it alone would leave b here unready, so neither is taken."""
        one, two = self.needs("one"), self.needs("two", recipe={"v": 1})
        self.make(one, "a", flash=b"one a", recipe={"v": 1})
        self.make(one, "b", flash=b"one b", recipe={"v": 1}, journal="garbage")
        self.make(two, "a", flash=b"two a", recipe={"v": 1})
        self.make(two, "b", flash=b"two b", recipe={"v": 1})
        packed = self.root / "starts.tar"
        with open(packed, "wb") as out:
            self.assertEqual(saved_starts.write(one, {"a": "prep", "b": "prep"}, out), ["a", "b"])
        with open(packed, "rb") as source:
            self.assertEqual(saved_starts.read(two, two.needed([]), source),
                             ([], {("a", "b"): "b@dev: its journal does not walk"}))
        self.assertEqual(saved_starts.unready(two, {"a": "prep", "b": "prep"}), {})
        self.assertEqual((two.saved / "a@dev/flash.bin").read_bytes(), b"two a")

    def test_a_group_not_ready_whole_is_not_packed_so_no_tree_is_given_a_source_alone(self):
        """A machine whose b failed packs neither a nor b: every other tree is then left as it was, and
        none refuses (and is named for) a lone a."""
        one = self.needs("one")
        self.make(one, "a")
        self.make(one, "e")
        packed = self.root / "starts.tar"
        with open(packed, "wb") as out, mock.patch("builtins.print") as said:
            self.assertEqual(saved_starts.write(one, {"a": "prep", "b": "prep", "e": "prep"}, out), ["e"])
        self.assertIn("b@dev (not made), a@dev (its group is not ready whole)", said.call_args.args[0])

    def left_over(self, needs):
        """What a copy left beside the starts and their kept files: none of it is a start's or its journal's."""
        return sorted(path.name for folder in (needs.saved, needs.kept("e")[0].parent) for path in folder.iterdir()
                      if path.name.endswith((saved_starts.MAKING, saved_starts.OLD, ".sealed", ".part")))

    def packed_e(self, one, two):
        self.make(one, "e", flash=b"one's", journal="program from one")
        self.make(two, "e", flash=b"two's", journal="program from two")
        packed = self.root / "starts.tar"
        with open(packed, "wb") as out:
            saved_starts.write(one, {"e": "prep"}, out)
        return packed

    def e_of(self, needs):
        return ((needs.saved / "e@dev/flash.bin").read_bytes(), needs.kept("e")[0].read_text(encoding="utf-8"))

    def test_an_unpack_stopped_before_its_start_is_sealed_changes_nothing_and_leaves_nothing(self):
        one, two = self.needs("one"), self.needs("two")
        packed = self.packed_e(one, two)
        with open(packed, "rb") as source, \
                mock.patch.object(saved_starts, "seal", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            saved_starts.read(two, {"e": "prep"}, source)
        self.assertEqual(self.e_of(two), (b"two's", "#1 program from two 0x0 e"))
        self.assertEqual(self.left_over(two), [])

    def test_an_unpack_stopped_part_way_through_its_swap_is_finished_whole_by_the_next_making(self):
        """Its kept file moved, its folder not yet: the sealed copy is left, and recover puts the folder in
        place to match, so the start and its journal are never of two trees."""
        one, two = self.needs("one"), self.needs("two")
        packed = self.packed_e(one, two)
        real = os.replace

        def stopped(source, target):
            if Path(source) == saved_starts.making(two.saved / "e@dev"):
                raise KeyboardInterrupt
            real(source, target)
        with open(packed, "rb") as source, mock.patch.object(saved_starts.os, "replace", side_effect=stopped), \
                self.assertRaises(KeyboardInterrupt):
            saved_starts.read(two, {"e": "prep"}, source)
        self.assertTrue((saved_starts.making(two.saved / "e@dev") / saved_starts.SEALED).exists())
        with saved_starts.exclusive(two.saved, "dev"):
            pass
        self.assertEqual(self.e_of(two), (b"one's", "#1 program from one 0x0 e"))
        self.assertEqual(self.left_over(two), [])

    def test_a_start_left_part_way_through_its_swap_is_not_ready_until_a_making_finishes_it(self):
        """Its journal from the copy, its folder still this tree's: no batch uses it. A batch's ensure takes
        the lock exclusive, whose recover finishes the swap, and runs no maker; --no-prep refuses it."""
        one, two = self.needs("one"), self.needs("two")
        packed = self.packed_e(one, two)
        real = os.replace

        def stopped(source, target):
            if Path(source) == saved_starts.making(two.saved / "e@dev"):
                raise KeyboardInterrupt
            real(source, target)
        with open(packed, "rb") as source, mock.patch.object(saved_starts.os, "replace", side_effect=stopped), \
                self.assertRaises(KeyboardInterrupt):
            saved_starts.read(two, {"e": "prep"}, source)
        self.assertEqual(saved_starts.unready(two, {"e": "prep"}), {"e": saved_starts.MID_SWAP})
        with self.assertRaisesRegex(SystemExit, "e@dev .left part way"):
            saved_starts.ensure(dataclasses.replace(two, needed=lambda todo: {"e": "prep"}), [], build=False)
        maker = mock.Mock()
        saved_starts.ensure(dataclasses.replace(two, needed=lambda todo: {"e": "prep"}, makers={"prep": maker}), [])
        maker.assert_not_called()
        self.assertEqual(self.e_of(two), (b"one's", "#1 program from one 0x0 e"))
        self.assertEqual(saved_starts.unready(two, {"e": "prep"}), {})

    def test_an_unpack_killed_as_it_writes_a_seal_leaves_the_start_there_whole_and_its_own(self):
        """Killed between the seal's open and its write: no finally runs, and the next making's recover finds
        no seal whole, so removes the copy, never taking the copy's folder with this tree's journal."""
        one, two = self.needs("one"), self.needs("two")
        packed = self.packed_e(one, two)
        child = os.fork()
        if child == 0:
            real = Path.write_text

            def killed(path, text, **options):
                if path.name == saved_starts.SEALED:
                    real(path, "", **options)
                    os._exit(0)
                return real(path, text, **options)
            with open(packed, "rb") as source, mock.patch.object(Path, "write_text", killed):
                saved_starts.read(two, {"e": "prep"}, source)
            os._exit(1)
        self.assertEqual(os.waitpid(child, 0)[1], 0)
        with saved_starts.exclusive(two.saved, "dev"):
            pass
        self.assertEqual(self.e_of(two), (b"two's", "#1 program from two 0x0 e"))
        self.assertEqual(saved_starts.unready(two, {"e": "prep"}), {})
        self.assertEqual(self.left_over(two), [])

    def test_a_copy_killed_before_its_seal_is_removed_by_the_next_making_with_its_kept_files(self):
        one, two = self.needs("one"), self.needs("two")
        packed = self.packed_e(one, two)
        child = os.fork()
        if child == 0:   # killed once all is unpacked, before anything is checked: no finally runs
            with open(packed, "rb") as source, mock.patch.object(saved_starts, "unready",
                                                                 side_effect=lambda *_: os._exit(0)):
                saved_starts.read(two, {"e": "prep"}, source)
            os._exit(1)
        self.assertEqual(os.waitpid(child, 0)[1], 0)
        self.assertTrue(saved_starts.making(two.saved / "e@dev").exists())
        with saved_starts.exclusive(two.saved, "dev"):
            pass
        self.assertEqual(self.e_of(two), (b"two's", "#1 program from two 0x0 e"))
        self.assertEqual(self.left_over(two), [])

    def packed_ab(self, one, two):
        """a and b (made from a) ready in both trees, one's packed."""
        for needs in (one, two):
            self.make(needs, "a", flash=needs.saved.parent.name.encode() + b" a")
            self.make(needs, "b", flash=needs.saved.parent.name.encode() + b" b")
        packed = self.root / "starts.tar"
        with open(packed, "wb") as out:
            saved_starts.write(one, {"a": "prep", "b": "prep"}, out)
        return packed

    def ab_of(self, needs):
        return [(needs.saved / f"{start}@dev/flash.bin").read_bytes() for start in "ab"]

    def test_an_unpack_killed_between_two_seals_of_a_group_puts_none_of_it_in_place(self):
        """Killed with a sealed and b not (no finally runs, as for the SIGHUP a spread's lost ssh gives): the
        group was never sealed whole, so the next making removes both copies, and b, ready, stays ready."""
        one, two = self.needs("one"), self.needs("two")
        packed = self.packed_ab(one, two)
        child = os.fork()
        if child == 0:
            real, seals = saved_starts.seal, []

            def killed(*args, **options):
                if seals:
                    os._exit(0)
                seals.append(1)
                return real(*args, **options)
            with open(packed, "rb") as source, mock.patch.object(saved_starts, "seal", killed):
                saved_starts.read(two, {"a": "prep", "b": "prep"}, source)
            os._exit(1)
        self.assertEqual(os.waitpid(child, 0)[1], 0)
        self.assertEqual(saved_starts.unready(two, {"a": "prep", "b": "prep"}), {})
        with saved_starts.exclusive(two.saved, "dev"):
            pass
        self.assertEqual(self.ab_of(two), [b"two a", b"two b"])
        self.assertEqual(saved_starts.unready(two, {"a": "prep", "b": "prep"}), {})
        self.assertEqual(self.left_over(two), [])

    def test_an_unpack_stopped_between_two_seals_of_a_group_removes_the_sealed_copy_too(self):
        one, two = self.needs("one"), self.needs("two")
        packed = self.packed_ab(one, two)
        real, seals = saved_starts.seal, []

        def stopped(*args, **options):
            if seals:
                raise KeyboardInterrupt
            seals.append(1)
            return real(*args, **options)
        with open(packed, "rb") as source, mock.patch.object(saved_starts, "seal", stopped), \
                self.assertRaises(KeyboardInterrupt):
            saved_starts.read(two, {"a": "prep", "b": "prep"}, source)
        self.assertEqual(self.left_over(two), [])
        with saved_starts.exclusive(two.saved, "dev"):
            pass
        self.assertEqual(self.ab_of(two), [b"two a", b"two b"])

    def test_what_is_no_start_of_this_trees_or_no_plain_file_is_refused_and_nothing_put_in_place(self):
        two = self.needs("two")
        for name, kind in (("saved/x@dev/flash.bin", tarfile.REGTYPE), ("saved/a@dev/../../escape", tarfile.REGTYPE),
                           ("saved/a@dev/link", tarfile.SYMTYPE), ("kept/suite/journals/other.journal", tarfile.REGTYPE)):
            with self.subTest(name=name):
                packed = io.BytesIO()
                with tarfile.open(fileobj=packed, mode="w") as tar:
                    made_at = saved_starts.commit().encode()
                    commit = tarfile.TarInfo(saved_starts.COMMIT_PART)
                    commit.size = len(made_at)
                    tar.addfile(commit, io.BytesIO(made_at))
                    good = tarfile.TarInfo("saved/a@dev/flash.bin")
                    good.size = 1
                    tar.addfile(good, io.BytesIO(b"x"))
                    bad = tarfile.TarInfo(name)
                    bad.type, bad.linkname = kind, "/etc/passwd"
                    tar.addfile(bad, io.BytesIO(b""))
                packed.seek(0)
                with self.assertRaisesRegex(SystemExit, "not a start's file this tree takes"):
                    saved_starts.read(two, {"a": "prep"}, packed)
                self.assertFalse((two.saved / "a@dev").exists())
                self.assertFalse(saved_starts.making(two.saved / "a@dev").exists())
                self.assertFalse((self.root / "escape").exists())

    def test_starts_says_the_groups_and_packs_and_unpacks_through_files(self):
        one, two = self.needs("one"), self.needs("two")
        self.make(one, "e")
        packed = self.root / "starts.tar"
        with mock.patch("builtins.print") as said:
            saved_starts.starts(one, [], None, False, False, groups=True)
        self.assertEqual([call.args[0] for call in said.call_args_list], ["group: a b", "group: c d", "group: e"])
        saved_starts.starts(one, [], None, False, False, only=["e"], pack=str(packed))
        saved_starts.starts(two, [], None, False, False, only=["e"], unpack=str(packed))
        self.assertEqual((two.saved / "e@dev/flash.bin").read_bytes(), b"made")

    def test_each_option_is_for_starts_alone_and_none_claims_an_emulator_but_making(self):
        parser = argparse.ArgumentParser()
        parser.add_argument("command")
        saved_starts.add_options(parser, "batch", "starts")
        for given in (["--only", "a"], ["--groups"], ["--pack", "f"], ["--unpack", "f"]):
            with self.subTest(given=given), self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                saved_starts.check_options(parser, parser.parse_args(["batch", *given]))
            args = parser.parse_args(["starts", *given])
            saved_starts.check_options(parser, args)
            self.assertEqual(saved_starts.claims_none(args), given[0] != "--only")

    def test_two_of_check_groups_pack_and_unpack_together_are_refused_not_the_first_done(self):
        parser = argparse.ArgumentParser()
        parser.add_argument("command")
        saved_starts.add_options(parser, "batch", "starts")
        for given in (["--check", "--pack", "f"], ["--pack", "f", "--unpack", "g"], ["--groups", "--check"]):
            with self.subTest(given=given), self.assertRaises(SystemExit), mock.patch("sys.stderr"):
                saved_starts.check_options(parser, parser.parse_args(["starts", *given]))
        saved_starts.check_options(parser, parser.parse_args(["starts", "--again", "--only", "a"]))


class ResultsTests(unittest.TestCase):
    def test_the_first_device_keeps_the_folder_and_any_other_has_its_own(self):
        out = Path("/x/suite-stub")
        self.assertEqual(saved_starts.results(out, kinds.SONOFF_S60, kinds.SONOFF_S60), out)
        self.assertEqual(saved_starts.results(out, kinds.SONOFF_S60, kinds.SONOFF_S60, "ota0"),
                         Path("/x/suite-stub-ota0"))
        self.assertEqual(saved_starts.results(out, kinds.SONOFF_DUALR3, kinds.SONOFF_S60),
                         Path("/x/suite-stub-sonoff-dualr3"))
        self.assertEqual(saved_starts.results(Path("/x/suite"), kinds.SONOFF_BASIC_1GS, kinds.SONOFF_S61),
                         Path("/x/suite-sonoff-basic-1gs"))


if __name__ == "__main__":
    unittest.main()

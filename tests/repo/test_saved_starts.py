"""The saved starting devices' names, one way for both fault suites."""

import argparse
import dataclasses
import fcntl
import os
import shutil
import struct
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import kinds, records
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
                          (["batch", "--check"], False), (["prep"], True)):
            with self.subTest(given):
                args = parser.parse_args(given)
                if ok:
                    saved_starts.check_options(parser, args)
                else:
                    with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                        saved_starts.check_options(parser, args)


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
            (folder / saved_starts.SEALED).write_text("", encoding="utf-8")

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
            seen.append((Path(source).name, (saved_starts.making(self.final) / saved_starts.SEALED).exists()))
            return real(source, destination)
        with mock.patch.object(saved_starts.os, "replace", side_effect=replace):
            saved_starts.put_in_place(self.final)
        self.assertTrue(seen[0][1], "sealed before the first rename")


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


class NamedBeforeTests(unittest.TestCase):
    def named_before(self, folders, mac=MAC):
        with tempfile.TemporaryDirectory() as saved:
            for folder in folders:
                Path(saved, folder).mkdir()
            return saved_starts.named_before(Path(saved), ["suite-tasmota", "suite-tasmota-nobackup"],
                                             kinds.SONOFF_S60, mac)

    def test_a_start_under_the_name_before_is_found(self):
        self.assertEqual(self.named_before(["suite-tasmota"]), ["suite-tasmota"])
        self.assertEqual(self.named_before(["suite-tasmota-cdef"]), ["suite-tasmota-cdef"])
        self.assertEqual(self.named_before(["suite-tasmota"], mac=None), ["suite-tasmota"])

    def test_once_made_again_or_another_devices_it_is_let_be(self):
        self.assertEqual(self.named_before(["suite-tasmota", "suite-tasmota@sonoff-s60-cdef"]), [])
        self.assertEqual(self.named_before(["suite-tasmota-1122"]), [])
        # Another start's name is not taken for it.
        self.assertEqual(self.named_before(["suite-tasmota-nobackup@sonoff-s60-cdef"]), [])

    def test_a_start_named_for_its_kind_alone_is_one_before_too(self):
        """The Beken suite's names before they carried the MAC: any flash of the kind's."""
        self.assertEqual(self.named_before(["suite-tasmota@sonoff-s60"]), ["suite-tasmota@sonoff-s60"])
        self.assertEqual(self.named_before(["suite-tasmota@sonoff-s60"], mac=None), [])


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

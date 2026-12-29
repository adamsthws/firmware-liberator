"""Which devices a change checks, and what each device's check runs."""

import contextlib
import dataclasses
import hashlib
import io
import itertools
import os
import re
import subprocess
import sys
import tempfile
import json
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import kinds
from tools.autoflash.routes import public_copies
from tools.repo import emulator_check as check
from tools.repo import emulator_instances, fault_verdicts

ROOT = Path(__file__).resolve().parents[2]


def setUpModule():
    # No other run's emulators here, whatever this computer runs.
    patch = mock.patch.object(emulator_instances, "running", return_value=set())
    patch.start()
    unittest.addModuleCleanup(patch.stop)


def keys(changed):
    return {job["device"] for job in check.jobs(changed)}


class WhichDevicesTests(unittest.TestCase):
    ALL = {kind.key for kind in kinds.READY} - check.NOTHING_TO_RUN - set(check.OFFICIAL_FILES)
    ESPRESSIF = {key for key in ALL if kinds.chip_maker(kinds.find(key)) == "espressif"}

    def test_a_check_missing_a_package_says_what_to_install_before_it_starts(self):
        # Seen on a machine run with a Python without the NVS generator: the POW
        # Elite's check stopped part way through making its public dump, a traceback.
        pow_elite = next(kind for kind in kinds.READY if kind.key == "sonoff-pow-elite")
        with mock.patch("importlib.util.find_spec", return_value=None), \
                mock.patch.object(check, "check_device") as checked, \
                mock.patch("sys.stderr") as said:
            self.assertEqual(check.main(["sonoff-pow-elite"]), 2)
            self.assertIn("esp_idf_nvs_partition_gen", check.missing_packages(pow_elite))
        checked.assert_not_called()
        told = "".join(call.args[0] for call in said.write.call_args_list)
        self.assertIn("esp_idf_nvs_partition_gen", told)
        self.assertIn("requirements/ci.txt", told)
        s61 = next(kind for kind in kinds.READY if kind.key == "sonoff-s61")
        with mock.patch("importlib.util.find_spec", return_value=None):
            self.assertIsNone(check.missing_packages(s61), "a Beken device's check needs none of them")

    def test_every_device_with_no_change_named(self):
        self.assertEqual(keys(None), self.ALL)

    def test_a_device_that_is_ready_has_a_check_by_being_added(self):
        for kind in kinds.READY:
            self.assertIn(kinds.chip_maker(kind), check.EMULATORS, kind.key)

    def test_the_s61s_own_files_check_the_s61_alone(self):
        self.assertEqual(keys(["devices/sonoff-s61/esphome.yaml"]), {"sonoff-s61"})

    def test_the_basic_gen5_with_no_public_dump_has_a_check_of_its_own(self):
        self.assertIn("sonoff-basic-1gs", keys(None))
        self.assertEqual(keys(["devices/sonoff-basic-1gs/esphome.yaml"]), {"sonoff-basic-1gs"})

    def test_a_device_whose_official_file_is_not_published_has_no_job(self):
        # CI has no copy of its file: its check is run by hand (official_file).
        self.assertNotIn("sonoff-ws01tpf-e", keys(None))
        self.assertEqual(keys(["devices/sonoff-ws01tpf-e/esphome.yaml"]), set())

    def test_each_device_whose_file_is_not_published_has_its_file_pinned(self):
        unpublished = {key for key in public_copies.UNPUBLISHED if kinds.find(key).family == "beken"}
        self.assertEqual(set(check.OFFICIAL_FILES), unpublished)
        for digest in check.OFFICIAL_FILES.values():
            self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_the_beken_tools_check_every_beken_device(self):
        # rebuild_dump.py among them, which makes the Basic Gen5's flash.
        for path in ("tools/beken/rbl.py", "tools/beken/rebuild_dump.py"):
            self.assertEqual(keys([path]), {"sonoff-s61", "sonoff-basic-1gs"}, path)

    def test_bekensim_checks_every_beken_device_which_runs_on_it(self):
        self.assertEqual(keys(["tools/bekensim/patches/0001-esp8266-dma-includes-cstdio.patch"]),
                         {"sonoff-s61", "sonoff-basic-1gs"})
        self.assertEqual({job["image_name"] for job in check.jobs(None) if job["family"] == "beken"},
                         {"autoflash-bekensim-emu"})

    def test_bekensim_is_the_esp8266_devices_emulator_too(self):
        # The S20 is not ready, so in no job yet; once it is, its job waits for bekensim's image.
        self.assertIs(check.EMULATORS["esp8266"], check.EMULATORS["beken"])
        self.assertEqual(check.ENGINE_FOLDERS["esp8266"], check.ENGINE_FOLDERS["beken"])
        self.assertNotIn("sonoff-s20", keys(None))
        with mock.patch.object(check.kinds, "READY", (*kinds.READY, kinds.SONOFF_S20)):
            self.assertIn("sonoff-s20", keys(["tools/bekensim/UPSTREAM"]))
            (job,) = [job for job in check.jobs(None) if job["device"] == "sonoff-s20"]
            self.assertEqual(job["image_name"], "autoflash-bekensim-emu")

    def test_one_devices_config_checks_that_device(self):
        self.assertEqual(keys(["devices/sonoff-powct/esphome.yaml"]), {"sonoff-powct"})

    def test_the_espressif_tools_check_every_espressif_device(self):
        self.assertEqual(keys(["tools/espressif/flashmap.py"]), self.ESPRESSIF)

    def test_what_all_of_them_run_on_checks_all_of_them(self):
        for path in ("tools/autoflash/plans.py", "artifacts/firmware.json", "tools/ewelink/ota_push.py",
                     ".github/workflows/emulator-check.yml", "tools/repo/emulator_check.py",
                     "devices/shared-esphome/base.yaml"):
            self.assertEqual(keys([path]), self.ALL, path)

    def test_a_chips_shared_files_check_the_devices_on_it(self):
        for chip in ("esp32", "esp32c3"):
            found = keys([f"devices/{chip}/shared.yaml"])
            self.assertEqual(found, {kind.key for kind in kinds.READY if kind.chip == chip} - check.NOTHING_TO_RUN, chip)
        self.assertNotIn("sonoff-s60", keys(["devices/esp32/shared.yaml"]))

    def test_a_device_with_a_motor_mode_has_a_job_for_each_motor_copy_beside_its_own(self):
        from tools.espressif.emulator import public_dump
        found = check.jobs(["devices/sonoff-dualr3/esphome.yaml"])
        self.assertEqual([job.get("motor", "") for job in found], ["", *public_dump.MOTOR_COPIES["sonoff-dualr3"]])
        self.assertEqual([job["name"] for job in found], ["sonoff-dualr3", "sonoff-dualr3 motor",
                                                          "sonoff-dualr3 motor calibrated", "sonoff-dualr3 motor one-button"])
        # The workflow runs each as DEVICE --motor COPY: a copy --motor takes.
        with mock.patch.object(check, "missing_packages", return_value=None), \
                mock.patch.object(check, "check_public_dump", return_value=0) as ran:
            for job in found[1:]:
                self.assertEqual(check.main([job["device"], "--motor", job["motor"]]), 0)
                self.assertEqual(ran.call_args.args[2], job["motor"])
        every = check.jobs(None)
        self.assertEqual(len({job["name"] for job in every}), len(every), "each job's logs are kept under its name")
        self.assertFalse([job for job in every if job.get("motor") and not kinds.find(job["device"]).motor_mode])

    def test_a_device_with_interlock_has_a_job_with_it_set_beside_its_own_once_it_is_ready(self):
        self.assertFalse([job["name"] for job in check.jobs(None)
                          if "interlock" in job or kinds.find(job["device"]).family == "esp8266"])
        with mock.patch.object(kinds, "READY", (kinds.SONOFF_4CHR3, kinds.SONOFF_S20)):
            found = check.jobs(None)
        self.assertEqual([(job["name"], bool(job.get("interlock"))) for job in found],
                         [("sonoff-4chr3", False), ("sonoff-4chr3 interlock", True), ("sonoff-s20", False)])
        self.assertEqual(found[1]["device"], "sonoff-4chr3")

    def test_the_workflow_runs_a_motor_or_interlock_job_as_that_under_its_own_name(self):
        workflow = (ROOT / ".github/workflows/emulator-check.yml").read_text(encoding="utf-8")
        self.assertIn('emulator_check.py "$DEVICE" ${MOTOR:+--motor "$MOTOR"} ${INTERLOCK:+--interlock}', workflow)
        self.assertIn("MOTOR: ${{ matrix.motor }}", workflow)
        self.assertIn("INTERLOCK: ${{ matrix.interlock }}", workflow)
        self.assertIn("name: emulator (${{ matrix.name }})", workflow)
        self.assertIn("name: emulator-logs-${{ matrix.name }}", workflow)

    def test_nothing_a_conversion_runs_checks_nothing(self):
        self.assertEqual(keys(["docs/testing.md", "tests/repo/test_layout.py", "website/src/site.mjs"]), set())

    def test_a_commit_git_cannot_compare_with_checks_every_device(self):
        self.assertIsNone(check.changed_since("0" * 40))


class BackTests(unittest.TestCase):
    """Back to Sonoff's firmware: its own partitions behind its app slots as before."""

    def problem(self, flash: bytes, stock: bytes) -> str | None:
        from tools.espressif import layouts
        from tools.espressif.emulator import fault_suite
        with tempfile.TemporaryDirectory() as emu:
            (Path(emu) / "state-91").mkdir()
            (Path(emu) / "state-91" / "flash.bin").write_bytes(flash)
            with mock.patch.object(fault_suite, "EMU", Path(emu)):
                return check.back_problem(stock, 91, layouts.SONOFF_BASICR4)

    def test_fctry_as_the_test_copy_has_it_passes_and_written_over_fails(self):
        stock = bytearray(b"\xff" * 0x400000)
        stock[0x3F0000:0x3F6000] = b"\x5a" * 0x6000
        self.assertIsNone(self.problem(bytes(stock), bytes(stock)))
        over = bytearray(stock)
        over[0x3F0000:0x3F6000] = bytes([check.TASMOTA_WROTE]) * 0x6000
        self.assertEqual(self.problem(bytes(over), bytes(stock)), "fctry not as before")

    def test_only_what_tasmotas_filesystem_left_untouched_is_written_over(self):
        # A sector Tasmota wrote is its LittleFS's: spoilt, Tasmota formats it
        # again and loses its settings, so the device is no longer on the home
        # network to be taken back (a check once failed so).
        from tools.espressif import layouts
        stock = bytearray(b"\xff" * 0x400000)
        stock[0x3F0000:0x3F6000] = b"\x5a" * 0x6000
        on_tasmota = bytearray(stock)
        on_tasmota[0x3F2000:0x3F3000] = b"\x77" * 0x1000   # a block of Tasmota's filesystem
        flash = check.written_over(bytes(on_tasmota), bytes(stock), layouts.SONOFF_BASICR4)
        self.assertEqual(flash[0x3F2000:0x3F3000], b"\x77" * 0x1000)
        mark = bytes([check.TASMOTA_WROTE])
        self.assertEqual(flash[0x3F0000:0x3F2000] + flash[0x3F3000:0x3F6000], mark * 0x5000)
        self.assertEqual(flash[:0x3F0000] + flash[0x3F6000:], bytes(on_tasmota[:0x3F0000] + on_tasmota[0x3F6000:]))
        self.assertEqual(self.problem(flash, bytes(stock)), "fctry not as before")

    def test_only_a_device_with_a_public_dump(self):
        # Refused as a wrong argument, before the packages are looked for: on a
        # computer without them, as without the virtual environment.
        with redirect_stdout(io.StringIO()), self.assertRaises(SystemExit), \
                mock.patch("sys.stderr", io.StringIO()), mock.patch.dict(os.environ), \
                mock.patch.object(check, "missing_packages", return_value="a package is missing"):
            check.main(["sonoff-s61", "--back"])


class WaysTests(unittest.TestCase):
    def test_each_final_firmware_then_the_other_one_way_read_out_first(self):
        self.assertEqual(check.ESPRESSIF_WAYS, ((check.READOUT, "tasmota", "esphome"), ("esphome", "tasmota")))

    def test_every_device_has_something_to_run_from_or_is_named_as_having_nothing(self):
        for kind in kinds.READY:
            self.assertTrue(kind.key in runs_from() or kind.key in check.NOTHING_TO_RUN, kind.key)

    def test_a_device_named_as_having_nothing_to_run_really_has_nothing(self):
        self.assertFalse(check.NOTHING_TO_RUN & runs_from())

    def test_only_a_beken_device_with_no_public_dump_runs_from_a_rebuilt_flash(self):
        self.assertTrue(check.rebuilt(kinds.find("sonoff-basic-1gs")))
        self.assertFalse(check.rebuilt(kinds.find("sonoff-s61")))


def runs_from():
    """Each device that has something for its check to start from."""
    from tools.espressif.emulator import public_dump
    return {*public_dump.DUMPS, *public_dump.UPDATES,
            check.REBUILT_FROM,        # upstream's public dump (beken-emu.sh)
            # a flash rebuilt from the S61's and its official file
            *(kind.key for kind in kinds.EVERY if kind.family == "beken")}


class CoresTests(unittest.TestCase):
    def test_a_check_whose_two_emulators_need_more_cores_than_the_computer_has_runs_saying_so(self):
        for key, cores, short in (("sonoff-dualr3", 3, True), ("sonoff-dualr3", 4, False), ("sonoff-s60", 2, False)):
            with self.subTest(key=key, cores=cores), redirect_stdout(io.StringIO()) as said, \
                    mock.patch.object(check.cpu_load.os, "cpu_count", return_value=cores), \
                    mock.patch.object(check, "check_public_dump", return_value=0) as ran, \
                    mock.patch.object(check.subprocess, "call", return_value=0), \
                    mock.patch.object(check, "ROOT", Path("/nowhere")):
                self.assertEqual(check.check_device(kinds.find(key), [3, 4]), 0)
            self.assertEqual("2 emulators at once need 4 cores" in said.getvalue(), short)
            self.assertTrue(ran.called)   # every Espressif device from its public dump, the S60's too


class InstancesTests(unittest.TestCase):
    """Which emulators a check runs on: those --instances names, else the
    first free here, never 1 and 2 beside another suite's (emulator_instances)."""

    def test_a_check_given_none_runs_on_the_first_free(self):
        with mock.patch.object(emulator_instances, "running", return_value={1, 3}), \
                mock.patch.object(check, "check_public_dump", return_value=0) as ran, redirect_stdout(io.StringIO()) as said:
            self.assertEqual(check.check_device(kinds.find("sonoff-dualr3"), None), 0)
        self.assertEqual(ran.call_args.args[1], [2, 4])
        self.assertIn("Emulator instances 2, 4: the first free here.", said.getvalue())

    def test_one_given_that_another_runs_is_refused_naming_free_ones(self):
        with mock.patch.object(emulator_instances, "running", return_value={1}), \
                mock.patch.object(check, "check_public_dump") as ran, self.assertRaises(SystemExit) as refused:
            check.check_device(kinds.find("sonoff-dualr3"), [1, 2])
        ran.assert_not_called()
        self.assertIn("espressif emulator instance 1 already running here: give --instances 2,3",
                      str(refused.exception))
        self.assertIn("or leave out --instances for free ones", str(refused.exception))

    def test_the_suites_run_for_a_check_given_none_choose_their_own(self):
        # They claim them for as long as they run: a claim here would refuse them.
        with mock.patch.object(check.subprocess, "run"), mock.patch.object(check.subprocess, "call", return_value=0) as call:
            self.assertEqual(check.check_device(kinds.find("sonoff-s61"), None), 0)
        self.assertEqual(call.call_args.args[0][1:], ["check"])

    def test_back_runs_on_one(self):
        with mock.patch.object(check, "missing_packages", return_value=None), \
                mock.patch.object(emulator_instances, "running", return_value={1}), \
                mock.patch.object(check, "check_back", return_value=0) as back, redirect_stdout(io.StringIO()):
            self.assertEqual(check.main(["sonoff-dualr3", "--back"]), 0)
            self.assertEqual(back.call_args.args[1], 2)
            self.assertEqual(check.main(["sonoff-dualr3", "--back", "--instances", "5"]), 0)
            self.assertEqual(back.call_args.args[1], 5)

    def test_as_many_as_it_runs_are_asked_for(self):
        for argv in (["sonoff-dualr3", "--instances", "3"], ["sonoff-dualr3", "--instances", "3,4,5"],
                     ["sonoff-dualr3", "--back", "--instances", "3,4"]):
            with self.subTest(argv), mock.patch("sys.stderr", io.StringIO()) as said, self.assertRaises(SystemExit):
                check.main(argv)
            self.assertIn("--instances needs", said.getvalue())


class BekenCheckTests(unittest.TestCase):
    """A Beken device's check: the fault suite's, on the emulators asked for,
    its logs where an Espressif device's go, from the S61's dump or a flash
    rebuilt for the device."""

    def run_check(self, key, environ=None):
        calls = []

        def call(command, env):
            calls.append((command, env))
            return 0
        flash = Path("/nowhere/sonoff-basic-1gs.bin")
        with mock.patch.dict(os.environ, environ or {}), mock.patch.object(check.subprocess, "run"), \
                mock.patch.object(check.subprocess, "call", side_effect=call), \
                mock.patch.object(check, "rebuilt_flash", return_value=flash) as rebuilt:
            self.assertEqual(check.check_device(kinds.find(key), [3, 4]), 0)
        ((command, env),) = calls
        return command, env, rebuilt

    def test_the_basic_gen5_runs_from_its_rebuilt_flash_on_the_emulators_asked_for(self):
        command, env, rebuilt = self.run_check("sonoff-basic-1gs")
        self.assertEqual(command[1:], ["check", "--instances", "3,4"])
        self.assertEqual(env["AUTOFLASH_BEKEN_EMU_FLASH"], "/nowhere/sonoff-basic-1gs.bin")
        self.assertEqual(env["AUTOFLASH_BEKEN_EMU_SUITE_DIR"], str(check.LOGS / "sonoff-basic-1gs"))
        rebuilt.assert_called_once()

    def test_the_orb_socket_runs_from_the_official_file_it_is_given(self):
        with tempfile.TemporaryDirectory() as tmp:
            given = Path(tmp) / "ws01.bin"
            given.write_bytes(b"official")
            with mock.patch.dict(check.OFFICIAL_FILES, {"sonoff-ws01tpf-e": hashlib.sha256(b"official").hexdigest()}):
                command, env, rebuilt = self.run_check("sonoff-ws01tpf-e", {check.OFFICIAL_SETTING: str(given)})
        self.assertEqual(command[1:], ["check", "--instances", "3,4"])
        self.assertEqual(env["AUTOFLASH_BEKEN_EMU_FLASH_DEVICE"], "sonoff-ws01tpf-e")
        rebuilt.assert_called_once_with(kinds.find("sonoff-ws01tpf-e"), b"official")

    def test_a_beken_device_read_out_only_can_be_checked_by_hand(self):
        type_e = kinds.SONOFF_WS01_TYPE_E
        self.assertFalse(type_e.ready)
        with mock.patch.object(check, "check_device", return_value=0) as ran:
            self.assertEqual(check.main([type_e.key]), 0)
        self.assertIs(ran.call_args.args[0], type_e)
        self.assertNotIn(type_e.key, keys(None))   # no job in CI

    def test_the_orb_socket_stops_before_anything_starts_with_no_file_or_another(self):
        with tempfile.TemporaryDirectory() as tmp:
            other = Path(tmp) / "other.bin"
            other.write_bytes(b"another file")
            for environ, said in (({}, "not published: name your copy of it in AUTOFLASH_BEKEN_EMU_OFFICIAL"),
                                  ({check.OFFICIAL_SETTING: str(other)}, "is not the Sonoff Orb Socket's update file"),
                                  ({check.OFFICIAL_SETTING: str(Path(tmp) / "none.bin")}, "cannot be read")):
                unset = {name: value for name, value in os.environ.items() if name != check.OFFICIAL_SETTING}
                with self.subTest(environ=environ), mock.patch.dict(os.environ, {**unset, **environ}, clear=True), \
                        mock.patch.object(check.subprocess, "run") as run, \
                        mock.patch.object(check.subprocess, "call") as call, \
                        self.assertRaisesRegex(SystemExit, said):
                    check.check_device(kinds.find("sonoff-ws01tpf-e"), [3, 4])
                run.assert_not_called()
                call.assert_not_called()

    def test_the_s61_runs_from_its_public_dump_whatever_flash_was_named(self):
        command, env, rebuilt = self.run_check("sonoff-s61", {"AUTOFLASH_BEKEN_EMU_FLASH": "captures/other.bin"})
        self.assertEqual(command[1:], ["check", "--instances", "3,4"])
        self.assertNotIn("AUTOFLASH_BEKEN_EMU_FLASH", env)
        self.assertEqual(env["AUTOFLASH_BEKEN_EMU_SUITE_DIR"], str(check.LOGS / "sonoff-s61"))
        rebuilt.assert_not_called()


class Esp8266CheckTests(unittest.TestCase):
    """An ESP8266 device, not ready yet, is checked when asked for by its key,
    by its emulator's own check (tools/espressif/emulator/esp8266/check.py)."""

    def test_each_is_checked_by_the_esp8266_check_on_the_emulators_asked_for_as_itself(self):
        for kind in (kind for kind in kinds.EVERY if kind.family == "esp8266"):
            with self.subTest(kind.key), mock.patch.object(check.subprocess, "call", return_value=0) as call:
                self.assertIn(kind, check.CHECKED)
                self.assertEqual(check.main([kind.key, "--instances", "3,4"]), 0)
                (command,), options = call.call_args
                self.assertEqual(command[1:], ["-I", str(ROOT / "tools/espressif/emulator/esp8266/check.py"),
                                               "--instances", "3,4"])
                self.assertEqual(options["env"]["AUTOFLASH_ESP8266_EMU_SUITE_DIR"], str(check.LOGS / kind.key))
                # The device the check emulates, as the Beken suite is told its own.
                self.assertEqual(options["env"]["AUTOFLASH_ESP8266_EMU_FLASH_DEVICE"], kind.key)

    def test_it_needs_no_espressif_package(self):
        with mock.patch("importlib.util.find_spec", return_value=None):
            self.assertIsNone(check.missing_packages(kinds.SONOFF_S20))

    def test_with_interlock_it_is_told_so_and_its_logs_are_kept_apart(self):
        # Told by its environment, one the check of another kind could have been left with.
        for asked, value, folder in (([], "", "sonoff-4chr3"), (["--interlock"], "1", "sonoff-4chr3-interlock")):
            with self.subTest(asked), mock.patch.object(check.subprocess, "call", return_value=0) as call, \
                    mock.patch.dict(os.environ, {"AUTOFLASH_ESP8266_EMU_INTERLOCK": "1"}):
                self.assertEqual(check.main(["sonoff-4chr3", *asked]), 0)
                env = call.call_args.kwargs["env"]
                self.assertEqual((env["AUTOFLASH_ESP8266_EMU_INTERLOCK"], env["AUTOFLASH_ESP8266_EMU_SUITE_DIR"]),
                                 (value, str(check.LOGS / folder)))

    def test_interlock_is_for_a_device_whose_sonoff_firmware_has_it_all_of_them_the_esp8266_checks(self):
        for key in ("sonoff-s20", "sonoff-dualr3", "sonoff-s61"):
            with self.subTest(key), mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                check.main([key, "--interlock"])
        self.assertEqual({kind.family for kind in kinds.EVERY if kind.interlock}, {"esp8266"})

    def test_neither_motor_nor_back_is_for_it(self):
        for option in ("--motor", "--back"):
            with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                check.main(["sonoff-s20", option])


class WhereTheRebuiltFlashIsTests(unittest.TestCase):
    def test_in_the_beken_emulators_folders_in_captures_which_git_never_tracks(self):
        from tools.beken.emulator import folders
        self.assertEqual(folders.REBUILT, ROOT / "captures/emulation/beken/rebuilt")
        self.assertIn("captures/", (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines())


class RebuiltFlashTests(unittest.TestCase):
    """The Basic Gen5's flash, made from the S61's public dump and its official
    file, kept in the Beken emulator's folders under captures/."""

    def setUp(self):
        from tools.beken.emulator import folders
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dumps, self.rebuilt = Path(tmp.name, "firmwares"), Path(tmp.name, "rebuilt")
        self.dumps.mkdir()
        self.dump = b"the S61's dump"
        (self.dumps / check.S61_DUMP[0]).write_bytes(self.dump)
        for patch in (mock.patch.object(folders, "FIRMWARES", self.dumps), mock.patch.object(folders, "REBUILT", self.rebuilt),
                      mock.patch.object(check, "ROOT", Path(tmp.name)),
                      mock.patch.object(check, "S61_DUMP", (check.S61_DUMP[0], hashlib.sha256(self.dump).hexdigest()))):
            patch.start()
            self.addCleanup(patch.stop)

    def test_made_from_the_s61s_dump_and_the_devices_official_file(self):
        import io
        from contextlib import redirect_stdout
        from tools.beken import rebuild_dump
        kind = kinds.find("sonoff-basic-1gs")
        with mock.patch.object(public_copies, "fetch", return_value=b"official") as official, \
                mock.patch.object(rebuild_dump, "rebuild", return_value=b"flash") as rebuild, \
                redirect_stdout(io.StringIO()):
            out = check.rebuilt_flash(kind)
        official.assert_called_once_with(kind)
        rebuild.assert_called_once_with(self.dump, b"official")
        self.assertEqual(out, self.rebuilt / "sonoff-basic-1gs.bin")
        self.assertEqual(out.read_bytes(), b"flash")
        self.assertEqual([path.name for path in self.rebuilt.iterdir()], ["sonoff-basic-1gs.bin"])

    def test_made_from_the_official_file_given_without_fetching_one(self):
        from tools.beken import rebuild_dump
        with mock.patch.object(public_copies, "fetch") as fetch, \
                mock.patch.object(rebuild_dump, "rebuild", return_value=b"flash") as rebuild, \
                redirect_stdout(io.StringIO()):
            out = check.rebuilt_flash(kinds.find("sonoff-ws01tpf-e"), b"official")
        fetch.assert_not_called()
        rebuild.assert_called_once_with(self.dump, b"official")
        self.assertEqual(out, self.rebuilt / "sonoff-ws01tpf-e.bin")

    def test_not_from_a_dump_other_than_the_one_pinned(self):
        (self.dumps / check.S61_DUMP[0]).write_bytes(b"another dump")
        with self.assertRaisesRegex(SystemExit, "not the public dump"):
            check.rebuilt_flash(kinds.find("sonoff-basic-1gs"))
        self.assertFalse(self.rebuilt.exists())

    def test_an_official_file_that_cannot_be_had_stops_the_check_saying_why(self):
        with mock.patch.object(public_copies, "fetch", side_effect=public_copies.Unavailable("could not be fetched")), \
                self.assertRaisesRegex(SystemExit, "could not be fetched"):
            check.rebuilt_flash(kinds.find("sonoff-basic-1gs"))


@contextlib.contextmanager
def read_out_in_relay_mode(kept):
    """A motor copy's readout, and its motor's settings `kept` once given after."""
    from tools.espressif.emulator import public_devices
    with mock.patch.object(check, "on_sonoffs", return_value=None), \
            mock.patch.object(check, "params_in_app", return_value=None), \
            mock.patch.object(check, "motor_in_app", return_value=(None, kept)), \
            mock.patch.object(public_devices, "read_out", return_value=None), \
            mock.patch.object(fault_verdicts, "backup_files", return_value={"flash.bin": "as read out"}):
        yield


class MotorCheckTests(unittest.TestCase):
    """--motor: the test copy that drives a motor, each firmware then shown to
    drive it, its outputs never on together and off after a power cut."""

    def test_only_a_device_with_a_motor_mode_has_one(self):
        with mock.patch("sys.stderr"), self.assertRaises(SystemExit):
            check.main(["sonoff-s60", "--motor"])
        with mock.patch.object(check, "missing_packages", return_value=None), \
                mock.patch.object(check, "check_public_dump", return_value=0) as ran:
            self.assertEqual(check.main(["sonoff-dualr3", "--motor"]), 0)
            self.assertEqual(ran.call_args.args[2], "motor")
            for copy in ("calibrated", "one-button"):
                self.assertEqual(check.main(["sonoff-dualr3", "--motor", copy]), 0)
                self.assertEqual(ran.call_args.args[2], copy)

    def test_every_motor_copy_can_be_checked(self):
        from tools.espressif.emulator import public_dump
        for copy in public_dump.MOTOR_COPIES["sonoff-dualr3"]:
            with self.subTest(copy), mock.patch.object(check, "missing_packages", return_value=None), \
                    mock.patch.object(check, "check_public_dump", return_value=0):
                self.assertEqual(check.main(["sonoff-dualr3", "--motor", copy]), 0)

    def test_each_ways_second_firmware_must_carry_what_its_first_was_set_to(self):

        from tools.espressif.emulator import public_devices, public_dump
        calls = []

        def checked(instance, saved, firmware, stub, log, wanted, then=None, pins=None):
            calls.append((instance, firmware, wanted, then))
            self.assertEqual(pins, {"buttons": (0,), "switches": (32, 33), "pushed": ()})   # pressed too
        copy = SimpleNamespace(mac="12:34:56:ab:cd:ef", deviceid="1000000000", settings='{"deviceMode":2}')
        with read_out_in_relay_mode(json.loads(copy.settings)), mock.patch.object(public_dump, "make"), mock.patch.object(public_dump, "recipe", return_value=copy), \
                mock.patch.object(public_devices, "run", return_value=(True, "Converted")), \
                mock.patch.object(public_devices, "side_by_side", lambda jobs: [job() for job in jobs]), \
                mock.patch.object(check, "emulator_stats"), mock.patch.object(check.subprocess, "run"), \
                mock.patch.object(check, "motor_problem", side_effect=checked), \
                mock.patch.object(check, "owner_rule_problem",
                                  side_effect=lambda instance, saved, stub, log, wanted, pins:
                                  calls.append((instance, "owner's rule", wanted))), \
                mock.patch("builtins.print"):
            self.assertEqual(check.check_public_dump(kinds.find("sonoff-dualr3"), [81, 82], "motor"), 0)
        default = check.motor_setup.DEFAULT
        moved = check.motor_setup.Setup(check.MOVED_TRAVEL, check.MOVED_TRAVEL, True, check.motor_setup.HOLD_TO_RUN,
                                        True)
        # Tasmota, first, then given the owner's rule in Rule1, over the
        # tool's, and run again: its wall switches the backup's again.
        owned = dataclasses.replace(moved, switches=default.switches)
        self.assertEqual(calls, [(81, "tasmota", default, moved), (81, "owner's rule", owned),
                                 (81, "esphome", owned, None),
                                 (82, "esphome", default, moved), (82, "tasmota", moved, None)])

    def test_a_way_whose_emulator_stopped_by_itself_has_failed(self):
        from tools.espressif.emulator import public_devices
        said = (b"board: QEMU was killed by SIGSEGV, not a restart of the device's own\n"
                b"===== device restarted itself 2026-12-29 10:00:00 =====\n")
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "uart.log")
            log.write_bytes(said)   # another run's before

            def stops():
                with open(log, "ab") as out:
                    out.write(said)
                return 0
            with mock.patch.object(public_devices, "serial_log", return_value=log), \
                    mock.patch("builtins.print") as printed:
                self.assertEqual(check.unstopped(kinds.find("sonoff-s60"), 81, lambda: 0), 0)
                printed.assert_not_called()
                self.assertEqual(check.unstopped(kinds.find("sonoff-s60"), 81, stops), 1)
            printed.assert_called_once()
            self.assertIn("stopped by itself: QEMU was killed by SIGSEGV", printed.call_args.args[0])

    def test_the_owners_rule_over_the_tools_has_the_switches_from_the_backup_again(self):

        from tools.espressif.emulator import public_devices, public_dump
        calls = []
        copy = SimpleNamespace(mac="12:34:56:ab:cd:ef", deviceid="1000000000",
                               settings='{"deviceMode":2,"motorSwMode":3}')
        with read_out_in_relay_mode(json.loads(copy.settings)), mock.patch.object(public_dump, "make"), mock.patch.object(public_dump, "recipe", return_value=copy), \
                mock.patch.object(public_devices, "run", return_value=(True, "Converted")), \
                mock.patch.object(public_devices, "side_by_side", lambda jobs: [job() for job in jobs]), \
                mock.patch.object(check, "emulator_stats"), mock.patch.object(check.subprocess, "run"), \
                mock.patch.object(check, "motor_problem",
                                  side_effect=lambda instance, saved, firmware, stub, log, wanted, then=None, pins=None:
                                  calls.append((instance, firmware, wanted))), \
                mock.patch.object(check, "owner_rule_problem",
                                  side_effect=lambda instance, saved, stub, log, wanted, pins:
                                  calls.append((instance, "owner's rule", wanted))), \
                mock.patch("builtins.print"):
            self.assertEqual(check.check_public_dump(kinds.find("sonoff-dualr3"), [81, 82], "motor"), 0)
        # Moved from hold to run to one push-button, its rule written over: hold to run again.
        owned = check.motor_setup.Setup(check.MOVED_TRAVEL, check.MOVED_TRAVEL, True, check.motor_setup.HOLD_TO_RUN,
                                        True)
        self.assertEqual(calls[1:3], [(81, "owner's rule", owned), (81, "esphome", owned)])

    # Outputs 1 and 2 on GPIO27 and GPIO14, as bits.
    ONE, TWO = 1 << 27, 1 << 14

    def test_a_motor_turned_round_fast_must_wait_and_end_as_last_told(self):
        def wrong(*changes, last=27):
            return check.turned_wrong(list(changes), (27, 14), last)
        one, two = self.ONE, self.TWO
        self.assertIsNone(wrong((0, one), (1, 0), (1.5, one)))
        self.assertIsNone(wrong((0, two), (1, 0), (1.1, two), (1.2, 0), (1.7, one)))
        self.assertIsNone(wrong((0, one), (1, 0), last=None))
        # As the interlock's wait left over from the command before had it.
        self.assertIn("GPIO14 was on at the end, not GPIO27",
                      wrong((0, one), (1, 0), (1.2, one), (1.5, 0), (2.0, two)))
        self.assertIn("neither output was on at the end", wrong((0, one), (1, 0)))
        # Nothing seen switched is nothing shown, whatever the end.
        for changes in ((), ((0, 0),)):
            self.assertEqual(wrong(*changes, last=None), "neither output came on")
        self.assertIn("GPIO14 came on 0.40 s after GPIO27 went off", wrong((0, one), (1, 0), (1.4, two), last=14))
        self.assertIn("GPIO27 was on at the end, not neither", wrong((0, one), last=None))
        # Stopped, then turned round at once.
        self.assertIn("GPIO27 came on 0.10 s after GPIO14 went off", wrong((0, two), (1, 0), (1.1, one)))
        self.assertIn("GPIO27 came on 0.00 s after GPIO14 went off", wrong((0, two), (1, one)))
        self.assertIn("both outputs were on together", wrong((0, two), (1, one | two), (1.1, one)))

    def turned(self, reversed=False, late=False, says=None):
        """What turns_problem makes of a motor that ends as it was last told,
        or, `late`, the other way; its cover saying `says`, else that too."""
        pins, now = [(0.0, 0)], [None]
        ways = {"open": self.TWO if reversed else self.ONE, "close": self.ONE if reversed else self.TWO}
        device = check.MotorDevice("127.0.0.1:8081", "esphome", lambda text: None)

        def move(way):
            now[0] = way if way in ways else None
            pins.append((pins[-1][0] + 1, 0))
            if way in ways:
                pins.append((pins[-1][0] + 1, ways[way]))

        def move_at(steps):
            for _, way in steps:
                move(way)
            if late and now[0]:
                other = next(way for way in ways if way != now[0])
                pins.extend([(pins[-1][0] + 1, 0), (pins[-1][0] + 2, ways[other])])
        device.move, device.move_at, device.moving = move, move_at, lambda: says or now[0]
        with mock.patch.object(check.time, "sleep"):
            return device.turns_problem(lambda: list(pins), (27, 14), check.motor_setup.Setup(reversed=reversed))

    def test_another_pin_that_changes_is_none_of_the_outputs(self):
        led = 1 << 13
        self.assertEqual(check.of_outputs([(0, self.ONE | led), (1, self.ONE), (2, led), (3, 0), (4, self.TWO)], (27, 14)),
                         [(0, self.ONE), (2, 0), (4, self.TWO)])

    def test_a_motor_is_moved_by_how_long_each_output_was_on(self):
        self.assertEqual(check.ran_for([(0, self.ONE), (2, 0), (3, self.TWO), (4, 0)], 27), 2)
        self.assertEqual(check.ran_for([(0, self.ONE), (2, 0), (3, self.TWO), (4, 0)], 14), 1)

    # What an ESPHome that does as it should is seen to do in update_problem's
    # three holds: when each output changed, how long the hold lasted from 0.3 s
    # after the last command, and where the cover then says it is, from 0.
    HOLDS = {("stalled", "open"): ([(0, 1 << 27), (5.1, 0)], 0.3, 1.0),
             ("begun", "close"): ([(0, 1 << 14), (0.3, 0)], 0.3, 0.94),
             ("stalled", "close,open"): ([(0, 1 << 14), (1.0, 0)], 1.1, 0.74)}

    def held(self, **unlike):
        """What update_problem makes of HOLDS, those `unlike` says in their place."""
        pins, place, given = [(0.0, 0)], [0.0], self.HOLDS | {tuple(k.split("_")): v for k, v in unlike.items()}
        device = check.MotorDevice("127.0.0.1:8081", "esphome", lambda text: None)

        def hold(how, ways, seconds):
            changes, at, place[0] = given[how, ways]
            start = pins[-1][0] + 10
            pins.extend((start + when, on) for when, on in changes)
            return mock.Mock(returncode=0, stdout=f"{start + at}\n{start + at + float(seconds)}\n")
        device.get, device.moving, device.position = mock.Mock(), lambda: None, lambda: place[0]
        with mock.patch.object(check.time, "sleep"):
            return device.update_problem(hold, lambda: list(pins), (27, 14), check.motor_setup.DEFAULT)

    def test_an_update_held_leaves_no_output_on_past_the_travel_nor_the_cover_wrong(self):
        self.assertIsNone(self.held())
        # As 3.3.0's build had it: on until the connection was let go.
        self.assertIn("GPIO27 was on for 8.40 s of a 5 s travel",
                      self.held(stalled_open=([(0, 1 << 27), (8.4, 0)], 0.3, 1.0)))
        self.assertIn("GPIO14 was on until 4.70 s after it began",
                      self.held(begun_close=([(0, 1 << 14), (5.0, 0)], 0.3, 0.0)))
        # The time held in the wait taken for travel.
        self.assertIn("the cover says it is at 1.0, from 0.94",
                      self.held(**{"stalled_close,open": ([(0, 1 << 14), (1.0, 0)], 1.1, 1.0)}))
        self.assertIn("neither output came on", self.held(stalled_open=([(0, 0)], 0.3, 0.0)))

    def test_an_update_that_could_not_be_begun_is_said(self):
        device = check.MotorDevice("127.0.0.1:8081", "esphome", lambda text: None)
        device.get, device.position = mock.Mock(), lambda: 0.0
        with mock.patch.object(check.time, "sleep"):
            self.assertIn("refused", device.update_problem(lambda *_: mock.Mock(returncode=1, stderr="refused"), list,
                                                           (27, 14), check.motor_setup.DEFAULT))

    def pressed_fast(self, mode, runs_on=False, says=None, ran=4, unseen=0):
        """What presses_problem makes of a Tasmota whose motor each switch's
        last press stops, or, `runs_on`, leaves running, its rule run for
        `ran` of each round's presses; and for 3, leaving it running, in the
        first `unseen` rounds."""
        pins, pressed, asked, rounds = [(0.0, 0)], [], [], [0]
        device = check.MotorDevice("127.0.0.1:8081", "tasmota", lambda text: None)
        setup = dataclasses.replace(check.motor_setup.DEFAULT, switches=mode)

        def let_go(pin):
            pressed.append(pin)
            if len(pressed) % (2 if mode == check.motor_setup.HOLD_TO_RUN else 4) == 0:
                rounds[0] += 1
                start = pins[-1][0] + 5
                pins.extend([(start, 0), (start, self.ONE), (start + 1, 0), (start + 4, self.TWO)]
                            + ([] if runs_on or rounds[0] <= unseen else [(start + 4.01, 0)]))

        def get(path):
            if path == "/cs?c2=0":
                return "17}10}1earlier lines"
            self.assertEqual(path, "/cs?c2=17")
            return "21}10}1" + "00:01 RUL: SWITCH1#STATE=2 performs 'x'\n" * (3 if rounds[0] <= unseen else ran)
        buttons = mock.Mock(release=let_go, press=lambda pin, seconds: let_go(pin))
        device.tasmota, device.moving, device.get = asked.append, lambda: says, get
        with mock.patch.object(check.time, "sleep"):
            found = device.presses_problem(buttons, (32, 33), lambda: list(pins), (27, 14), setup)
        # The wait left as it was found, whatever came of it.
        self.assertEqual((asked[0], asked[-1]), ("ShutterMotorStop 3000", "ShutterMotorStop 500"))
        return found, pressed

    def test_tasmotas_wall_switches_pressed_within_its_wait_must_leave_the_motor_still(self):
        setup = check.motor_setup
        for mode, first in ((setup.PUSH_BUTTONS, [32, 33, 33, 32]), (setup.ONE_BUTTON, [32, 33, 33, 32]),
                            (setup.HOLD_TO_RUN, [32, 33])):
            with self.subTest(mode):
                found, pressed = self.pressed_fast(mode)
                self.assertIsNone(found)
                self.assertEqual(pressed, first + [65 - pin for pin in first])
                # Left running by presses it saw: wrong at once, never tried again.
                found, pressed = self.pressed_fast(mode, runs_on=True)
                self.assertIn("GPIO14 was on at the end, not neither, its rule run for 4 of 4", found)
                self.assertEqual(pressed, first)
                self.assertIn("Tasmota says close", self.pressed_fast(mode, says="close")[0])

    def test_presses_tasmota_never_saw_are_pressed_again_but_not_for_ever(self):
        push = check.motor_setup.PUSH_BUTTONS
        found, pressed = self.pressed_fast(push, unseen=1)
        self.assertIsNone(found)
        self.assertEqual(len(pressed), 3 * 4)
        # As with the rule before: the press undone never ran it.
        found, pressed = self.pressed_fast(push, runs_on=True, ran=3)
        self.assertIn("its rule run for 3 of 4", found)
        self.assertEqual(len(pressed), check.PRESSES * 4)
        # Nor is a motor left still right, by presses it never saw.
        found, pressed = self.pressed_fast(push, ran=3)
        self.assertIn("right, its rule run for 3 of 4", found)
        self.assertEqual(len(pressed), check.PRESSES * 4)

    def restarted(self, on=(), back=False, kept=True, reason="Software reset CPU"):
        """What restart_problem makes of a Tasmota that restarts as its motor
        runs: its output left on by each command of `on`, or, `back`, put on
        again; its place `kept` where it saved it first."""
        clock, pins, place, soft = [100.0], [(0.0, 0)], [20], []
        device = check.MotorDevice("127.0.0.1:8081", "tasmota", lambda text: None)

        def move(way):
            self.assertEqual(way, "open")
            pins.append((clock[0], self.ONE))

        def tasmota(command):
            if command.startswith("Restart"):
                if command not in on:
                    pins.append((clock[0] + 0.5, 0))
                    if back:
                        pins.append((clock[0] + 4, self.ONE))
                if command == "Restart 1" and not kept:
                    place[0] = 5
            return {"StatusPRM": {"RestartReason": reason}} if command == "Status 1" else {}
        device.move, device.tasmota, device.starts = move, tasmota, lambda: "open"
        device.answers, device.shutter_at = lambda: True, lambda: place[0]
        with mock.patch.object(check.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)), \
                mock.patch.object(check.time, "monotonic", side_effect=lambda: clock[0]):
            found = device.restart_problem(soft.append, lambda: list(pins), (27, 14))
        self.assertEqual(soft, [True, False])   # the emulator left as it was
        return found

    def test_a_motor_must_stop_as_tasmota_restarts_by_itself(self):
        self.assertIsNone(self.restarted())
        for command in ("Restart 1", "Restart 99"):
            self.assertIn(f"{command} as the motor ran left an output on", self.restarted(on=(command,)))
        self.assertIn("left an output on", self.restarted(back=True))
        self.assertIn("the shutter at 20 before Restart 1, 5 after", self.restarted(kept=False))
        # A clean power-on turns the pins off by itself, and proves nothing.
        self.assertIn("not by software", self.restarted(reason="Vbat power on reset"))

    def test_each_turn_is_judged_by_its_pins_and_by_what_the_cover_says(self):
        self.assertIsNone(self.turned())
        self.assertIsNone(self.turned(reversed=True))
        self.assertIn("asked open at 0 s, close at 1 s, open at 1.2 s: GPIO14 was on at the end, not GPIO27",
                      self.turned(late=True))
        self.assertIn("the cover says close", self.turned(says="close"))

    def test_what_a_first_firmware_is_set_to_is_unlike_the_copys(self):
        setup = check.motor_setup
        for carried in (setup.DEFAULT, setup.Setup(8.0, 8.0, True, setup.HOLD_TO_RUN, True),
                        setup.Setup(3.0, 3.0, False, setup.ONE_BUTTON, False)):
            moved = check.moved_setup(carried)
            for part in ("open", "reversed", "switches", "swapped"):
                self.assertNotEqual(getattr(moved, part), getattr(carried, part), part)
        # Across the copies, each mode is moved to once.
        copies = [setup.PUSH_BUTTONS, setup.HOLD_TO_RUN, setup.ONE_BUTTON]
        self.assertEqual(sorted(check.moved_setup(setup.Setup(switches=mode)).switches for mode in copies),
                         sorted(copies))

    def test_a_setting_the_firmware_does_not_keep_through_a_power_cut_fails(self):
        moved = check.moved_setup(check.motor_setup.DEFAULT)
        device = check.MotorDevice("127.0.0.1:8081", "esphome")
        device.get = lambda path, post=False: "{}"
        setups = iter([moved] + [check.motor_setup.DEFAULT] * 1000)
        device.setup = lambda known=None: next(setups)
        clock = iter(range(0, 10000, 10))
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check.time, "monotonic", lambda: next(clock)):
            self.assertIn("after a power cut the motor is set to Setup(open=3.0", device.set_to(moved, lambda: None))

    def test_tasmota_is_set_through_its_template_travel_times_and_switches(self):
        moved = check.motor_setup.Setup(7.0, 7.0, True, check.motor_setup.ONE_BUTTON, True)
        device, sent = check.MotorDevice("127.0.0.1:8081", "tasmota"), []
        # Rule1 the owner's: the switches' rule where the tool would put it, in Rule2.
        rules = {name: {"State": "ON" if name == "Rule1" else "OFF", "Rules": "ON System#Boot DO Var1 1 ENDON"
                        if name == "Rule1" else ""} for name in check.tasmota_rules.RULE_SETS}
        device.tasmota = lambda command: {command: rules[command]} if command in rules else sent.append(command) or {}
        device.setup = lambda known=None: moved
        device.answers = lambda within=None: sent.append("answers?") or True
        with mock.patch.object(check.time, "sleep"):
            self.assertIsNone(device.set_to(moved, lambda: None))
        # Its restart for the template waited for, which saves what it was given, before a power cut.
        self.assertEqual(sent[3], "answers?")
        # The template last: Tasmota restarts for it, and a Backlog after it was lost.
        self.assertEqual(sent[0], "Backlog ShutterOpenDuration1 7; ShutterCloseDuration1 7; "
                         + "; ".join(check.motor_setup.tasmota_switch_commands(check.motor_setup.ONE_BUTTON, rules)))
        self.assertIn(f"Rule2 {check.motor_setup.TASMOTA_SWITCHES[check.motor_setup.ONE_BUTTON][1]}", sent[0])
        self.assertEqual(json.loads(sent[1].split(" ", 1)[1])["GPIO"],
                         check.motor_setup.tasmota_gpio(kinds.find("sonoff-dualr3"), True, True))
        self.assertEqual(sent[2], "Module 0")
        # With no rule set free, nothing is set and the check says so.
        rules["Rule2"] = rules["Rule3"] = rules["Rule1"]
        sent.clear()
        self.assertIn("no rule set free", device.set_to(moved, lambda: None))
        self.assertEqual(sent, [])

    def test_esphome_is_set_through_its_settings(self):
        moved = check.motor_setup.Setup(7.0, 7.0, True, check.motor_setup.HOLD_TO_RUN, True)
        device, sent = check.MotorDevice("127.0.0.1:8081", "esphome"), []
        device.get = lambda path, post=False: sent.append(path) or "{}"
        device.setup = lambda known=None: moved
        self.assertIsNone(device.set_to(moved, lambda: None))
        self.assertIn("/select/Wall%20switches/set?option=Hold%20to%20run", sent)
        self.assertIn("/switch/Swap%20wall%20switches/turn_on", sent)
        self.assertIn("/switch/Reverse%20direction/turn_on", sent)

    def device(self, firmware, answers, setup=check.motor_setup.DEFAULT):
        device = check.MotorDevice("127.0.0.1:8081", firmware)
        readings = iter(answers)
        device.driving = lambda way: next(readings)
        device.settled = lambda: next(readings)
        device.answers = lambda within=None: True
        device.get = lambda path, post=False: '{"state": "OPEN", "position": 0.5}'
        device.setup = lambda known=None: setup
        device.set_travel = lambda wanted: None
        settings = {"Interlock": "ON", "ShutterRelay1": 1, "ShutterMode": 1, "PowerOnState": 0, "SetOption0": "OFF"}
        device.tasmota = lambda command: {command: settings[command]} if command in settings else {}
        return device

    def problem(self, firmware, answers, setup=check.motor_setup.DEFAULT, wanted=check.motor_setup.DEFAULT):
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check.time, "monotonic", ticking()):
            return self.device(firmware, answers, setup).problem(lambda: None, wanted)

    def test_a_motor_set_to_other_than_what_was_carried_fails_before_anything_moves(self):
        wanted = check.motor_setup.Setup(8.0, 8.0, True)
        self.assertIn("not Setup(open=8.0", self.problem("esphome", [], wanted=wanted))

    def test_a_reversed_motors_esphome_opens_with_output_2(self):
        reversed_motor = check.motor_setup.Setup(8.0, 8.0, True)
        self.assertIsNone(self.problem("esphome", [(False, True), (True, False), (False, False)],
                                       reversed_motor, reversed_motor))
        self.assertIn("asked to open", self.problem("esphome", [(True, False)], reversed_motor, reversed_motor))

    def test_the_setup_is_read_from_each_firmwares_settings(self):
        device = check.MotorDevice("127.0.0.1:8081", "tasmota")
        template = json.loads(check.motor_setup.tasmota_template(kinds.find("sonoff-dualr3"), True))
        answers = {"ShutterOpenDuration1": {"ShutterOpenDuration1": 60.0},
                   "ShutterCloseDuration1": {"ShutterCloseDuration1": 60.0}, "Template": template}
        device.tasmota = lambda command: answers.get(command, {})
        # Its template says how its wall switches are wired, not how they are read.
        self.assertEqual(device.setup(), check.motor_setup.Setup(60.0, 60.0, True, None, False))

    def test_one_output_at_a_time_and_both_off_after_a_power_cut_passes(self):
        self.assertIsNone(self.problem("tasmota", [(True, False), (False, True), (False, True), (False, False)]))
        self.assertIsNone(self.problem("esphome", [(True, False), (False, True), (False, False)]))

    def test_a_position_a_power_cut_leaves_far_from_where_it_was_fails(self):
        # As it was until the next minute's write: 3 s of the 60 s set is too far.
        for kept, problem in ((0.46, None), (0.4, "the cover at 0.5 before a power cut, 0.4 after")):
            with self.subTest(kept), mock.patch.object(check.time, "sleep"), \
                    mock.patch.object(check.time, "monotonic", ticking()):
                device = self.device("esphome", [(True, False), (False, True), (False, False)])
                device.position = mock.Mock(side_effect=[0.5, kept])
                self.assertEqual(device.problem(lambda: None), problem)

    def test_both_on_together_fails(self):
        self.assertIn("asked to close", self.problem("esphome", [(True, False), (True, True)]))
        self.assertIn("both outputs came on together",
                      self.problem("tasmota", [(True, False), (False, True), (True, True)]))

    def test_outputs_not_read_yet_after_a_power_cut_are_read_again(self):
        # Seen on ESPHome under load: its meter read nothing yet, and the check failed.
        self.assertIsNone(self.problem("esphome", [(True, False), (False, True), None, None, (False, False)]))
        self.assertIn("after a power cut the outputs read None",
                      self.problem("esphome", [(True, False), (False, True), *[None] * 1000]))

    def test_an_output_on_after_a_power_cut_fails(self):
        self.assertIn("after a power cut",
                      self.problem("tasmota", [(True, False), (False, True), (False, True), (True, False)]))

    def test_a_tasmota_not_set_up_fails_before_anything_moves(self):
        device = self.device("tasmota", [])
        device.tasmota = lambda command: {"ShutterMode": 2} if command == "ShutterMode" else {command: None}
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check.time, "monotonic", ticking()):
            self.assertIn("not set up for its motor", device.problem(lambda: None))

    def test_a_setting_tasmota_does_not_answer_for_at_once_is_asked_again(self):
        # Seen just after a start: ShutterMode and PowerOnState unanswered for
        # 10 s, once Interlock and ShutterRelay1 had answered - "not set up".
        device = check.MotorDevice("127.0.0.1:8081", "tasmota")
        settings = {"Interlock": "ON", "ShutterRelay1": 1, "ShutterMode": 1, "PowerOnState": 0, "SetOption0": "OFF"}
        unanswered = {"ShutterMode": 2, "PowerOnState": 2}

        def answer(command):
            if unanswered.get(command):
                unanswered[command] -= 1
                return {}
            return {command: settings[command]}
        device.tasmota = answer
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check.time, "monotonic", ticking()):
            self.assertEqual(device.settings(*settings), settings)

    def test_a_setup_answered_a_setting_at_a_time_is_put_together(self):
        # Seen under load: Tasmota answering one request in three for
        # minutes, never all three settings in one round.
        setup = check.motor_setup.Setup(8.0, 8.0, True)
        device = check.MotorDevice("127.0.0.1:8081", "tasmota")
        rounds = iter([check.motor_setup.Setup(8.0, None, None), check.motor_setup.Setup(None, 8.0, None),
                       check.motor_setup.Setup(None, None, True)])
        device.setup = lambda known=None: next(rounds, check.motor_setup.Setup())
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check.time, "monotonic", ticking()):
            self.assertEqual(device.until_set(setup), setup)

    def test_what_tasmota_has_answered_as_wanted_is_not_asked_again(self):
        # Seen: a slow emulated Tasmota answering a request a minute, its
        # settings set, but too few rounds of all of them to read each once.
        setup = check.motor_setup.Setup(7.0, 7.0, True, check.motor_setup.ONE_BUTTON, True)
        template = {"GPIO": check.motor_setup.tasmota_gpio(kinds.find("sonoff-dualr3"), True, True)}
        answers = {"ShutterOpenDuration1": {"ShutterOpenDuration1": 7.0}, "Template": template,
                   "SwitchMode1": {"SwitchMode1": 4}, "SwitchMode2": {"SwitchMode2": 4},
                   "Rule1": {"Rule1": {"State": "ON", "Rules": check.motor_setup.TASMOTA_SWITCHES[1][1]}},
                   "Rule2": {"Rule2": {"State": "OFF", "Rules": ""}}, "Rule3": {"Rule3": {"State": "OFF", "Rules": ""}}}
        device, asked = check.MotorDevice("127.0.0.1:8081", "tasmota"), []
        # Every setting but the close's travel answers, and only once.
        device.tasmota = lambda command: asked.append(command) or (answers.pop(command, {})
                                                                   if len(asked) < 10 else
                                                                   {"ShutterCloseDuration1": 7.0})
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check.time, "monotonic", ticking()):
            self.assertEqual(device.until_set(setup), setup)
        self.assertEqual(asked[8:], ["ShutterOpenDuration1", "ShutterCloseDuration1"])

    def test_travel_times_not_taken_at_once_are_set_again_until_seen(self):
        device = check.MotorDevice("127.0.0.1:8081", "tasmota")
        # The rest of the setup as carried, its wall switches among it.
        carried = check.motor_setup.Setup(8.0, 8.0, True, check.motor_setup.HOLD_TO_RUN, True)
        travel = dataclasses.replace(carried, open=float(check.TRAVEL_OPEN), close=float(check.TRAVEL_CLOSE))
        sent = []
        device.tasmota = lambda command: sent.append(command) or {}
        device.setup = lambda known=None: travel if len(sent) > 1 else carried
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check.time, "monotonic", ticking()):
            self.assertIsNone(device.set_travel(carried))
        self.assertEqual(len(sent), 2)
        device.setup = lambda known=None: carried
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check.time, "monotonic", ticking()):
            self.assertIn("the motor is set to Setup(open=8.0", device.set_travel(carried))

    def test_a_setup_read_while_the_firmware_does_not_answer_is_read_again(self):
        device = self.device("esphome", [(True, False), (False, True), (False, False)])
        setups = iter([check.motor_setup.Setup(), check.motor_setup.DEFAULT])
        device.setup = lambda known=None: next(setups, check.motor_setup.DEFAULT)
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check.time, "monotonic", ticking()):
            self.assertIsNone(device.problem(lambda: None))

    def test_tasmota_is_read_by_its_relays_states_and_both_on_once_is_both_on(self):
        device = check.MotorDevice("127.0.0.1:8081", "tasmota")
        states = iter([{"POWER1": "ON", "POWER2": "OFF"}, {"POWER1": "ON", "POWER2": "ON"}])
        device.tasmota = lambda command: next(states, {"POWER1": "OFF", "POWER2": "ON"})
        with mock.patch.object(check.time, "sleep"):
            self.assertEqual(device.settled(), (True, True))

    def drive(self, shutter, way):
        """`way` asked of a Tasmota that is `shutter`, on its clock."""
        device = check.MotorDevice("127.0.0.1:8081", "tasmota")
        device.tasmota = shutter.command
        with mock.patch.object(check.time, "sleep", shutter.run), \
                mock.patch.object(check.time, "monotonic", lambda: shutter.now):
            device.move(way)
            return device.driving(way)

    def test_a_close_back_from_near_closed_is_seen_while_it_runs(self):
        # Seen once in a --motor calibrated run: opened for about 5 s of 60, the
        # close back took as long, and a slow look put the check's last one
        # after the motor had stopped - "asked to close, output 1 is off and
        # output 2 off" from a Tasmota that had closed it as asked.
        shutter = FakeShutter()
        shutter.command(f"Backlog ShutterOpenDuration1 {check.TRAVEL_OPEN}; "
                        f"ShutterCloseDuration1 {check.TRAVEL_CLOSE}")
        self.assertEqual(self.drive(shutter, "open"), (True, False))
        shutter.slow_after = shutter.now + 2   # one look during the close takes 2 s
        self.assertEqual(self.drive(shutter, "close"), (False, True))
        self.assertEqual(shutter.direction, -1, "still closing after the last look")

    def test_a_close_that_ends_before_the_last_look_is_seen_while_it_ran(self):
        # The same both ways: the close ends within the looks, which count only
        # while Tasmota says it is closing.
        shutter = FakeShutter()
        self.assertEqual(self.drive(shutter, "open"), (True, False))
        shutter.slow_after = shutter.now + 2
        self.assertEqual(self.drive(shutter, "close"), (False, True))
        self.assertEqual(shutter.direction, 0, "closed before the last look")

    def test_a_tasmota_that_does_not_answer_for_a_while_is_waited_for(self):
        # Seen under load: Power1 ON taken, then Status 10 and Power0 each
        # unanswered for 5 s - "the motor did not start to open".
        shutter = FakeShutter()
        shutter.silent_for = 12
        self.assertEqual(self.drive(shutter, "open"), (True, False))

    def test_a_tasmota_that_never_answers_again_fails_saying_so(self):
        shutter = FakeShutter()
        shutter.silent_for = 10 * check.BACK_WITHIN
        self.assertEqual(self.drive(shutter, "open"), "the firmware stopped answering")

    def test_a_close_tasmota_never_starts_fails(self):
        shutter = FakeShutter(ignores_close=True)
        self.assertEqual(self.drive(shutter, "open"), (True, False))
        self.assertEqual(self.drive(shutter, "close"), "the motor did not start to close")

    def test_an_esphome_cover_that_stops_before_its_meter_shows_fails_saying_so(self):
        device = check.MotorDevice("127.0.0.1:8081", "esphome")
        covers = iter(['{"current_operation": "CLOSING"}', '{"current_operation": "IDLE"}'])
        device.get = lambda path, post=False: next(covers) if path == "/cover/Motor" else '{"value": 0}'
        with mock.patch.object(check.time, "sleep"):
            self.assertEqual(device.driving("close"), "the motor stopped before its outputs could be read")

    def test_each_request_names_the_device_as_a_browser_does(self):
        # Tasmota turns away /cm without it (seen through the emulator's browser port).
        device = check.MotorDevice("127.0.0.1:8081", "tasmota")
        with mock.patch.object(check.urllib.request.OpenerDirector, "open", side_effect=OSError) as opened:
            self.assertIsNone(device.get("/cm?cmnd=Power"))
        self.assertEqual(opened.call_args.args[0].get_header("Referer"), "http://127.0.0.1:8081/")



class FakeShutter:
    """Tasmota's shutter on relays 1 and 2 as the motor check asks it, on a
    clock of its own: Power1 ON opens and Power2 ON closes, the other relay
    off first and the motor started half a second later (ShutterMotorStop),
    both off at its end; each request takes LOOK seconds, or SLOW once after
    `slow_after`. Its travel is 60 s each way until a Backlog sets it."""

    LOOK, SLOW, MOTOR_STOP = 0.1, 2.0, 0.5

    def __init__(self, ignores_close=False):
        self.travel = {1: 60.0, -1: 60.0}
        self.ignores_close = ignores_close
        self.now, self.position, self.direction, self.starts = 0.0, 0.0, 0, 0.0
        self.relays = [False, False]
        self.slow_after = None
        # Seconds after a move it answers Status 10 and Power0 with nothing.
        self.silent_for, self.silent_until = 0.0, 0.0

    def run(self, seconds):
        until = self.now + seconds
        while self.now < until:
            step = min(0.05, until - self.now)
            self.now += step
            if self.direction and self.now >= self.starts:
                self.position += self.direction * step / self.travel[self.direction]
                if not 0 < self.position < 1:
                    self.position = min(max(self.position, 0.0), 1.0)
                    self.direction, self.relays = 0, [False, False]

    def command(self, text):
        slow = self.slow_after is not None and self.now >= self.slow_after
        if slow:
            self.slow_after = None
        self.run(self.SLOW if slow else self.LOOK)
        if text in ("Status 10", "Power0") and self.now < self.silent_until:
            self.run(5.0)   # no answer, after urllib's wait
            return {}
        if text.startswith("Backlog ShutterOpenDuration1"):
            opening, closing = re.findall(r"Duration1 (\d+)", text)
            self.travel = {1: float(opening), -1: float(closing)}
            return {}
        if text in ("Power1 ON", "Power2 ON"):
            way = 1 if text == "Power1 ON" else -1
            self.direction, self.relays = 0, [False, False]
            if way == -1 and self.ignores_close:
                return {}
            self.direction, self.starts, self.relays = way, self.now + self.MOTOR_STOP, [way == 1, way == -1]
            self.silent_until = self.now + self.silent_for
            return {text.split()[0].upper(): "ON"}
        if text == "Power0":
            return {"POWER1": "ON" if self.relays[0] else "OFF", "POWER2": "ON" if self.relays[1] else "OFF"}
        if text == "Status 10":
            return {"StatusSNS": {"Shutter1": {"Position": round(self.position * 100), "Direction": self.direction}}}
        return {}

class Board:
    """The board's buttons file as a check presses it, wired to a firmware
    that switches its relays as `react` says: (pin, now held) -> relay to
    toggle, or None."""
    def __init__(self, react, relays=2):
        self.held, self.react, self.relays = set(), react, [False] * relays
        self.buttons = check.emulator_buttons.Buttons(self.read, self.write)

    def read(self):
        return check.emulator_buttons.text_of(self.held)

    def write(self, text):
        now = check.emulator_buttons.pins_of(text)
        for pin in now ^ self.held:
            relay = self.react(pin, pin in now)
            if relay:
                self.relays[relay - 1] = not self.relays[relay - 1]
        self.held = set(now)


class InputsCheckTests(unittest.TestCase):
    """Each firmware's relays as its button and wall switches change them."""

    def device(self, firmware, board):
        device = check.Device("127.0.0.1:8081", firmware)
        if firmware == "esphome":
            def get(path, post=False):
                n = 2 if path.endswith("Relay%202") else 1
                return json.dumps({"value": board.relays[n - 1]})
            device.get = get
        else:
            device.tasmota = lambda command: {"POWER" if len(board.relays) == 1 else command.upper():
                                              "ON" if board.relays[int(command[-1]) - 1] else "OFF"}
        return device

    def problem(self, firmware, board, pins):
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check.emulator_buttons.time, "sleep"):
            return self.device(firmware, board).inputs_problem(board.buttons, pins)

    def test_the_button_toggles_the_relay_each_press(self):
        s60 = {"buttons": (9,), "switches": ()}
        for firmware in ("tasmota", "openbeken", "esphome"):
            with self.subTest(firmware=firmware):
                self.assertIsNone(self.problem(firmware, Board(lambda pin, held: 1 if held else None, 1), s60))

    def test_openbekens_and_tasmotas_press_is_held_past_its_debounce(self):
        held = []
        board = Board(lambda pin, now: 1 if now else None, 1)
        board.buttons.press = lambda pin, seconds=check.emulator_buttons.PRESS: held.append(seconds)
        # Each firmware's debounce and how often it looks (s).
        for firmware, debounce in (("openbeken", 0.075 + 0.025), ("tasmota", 0.05 + 0.05)):
            with self.subTest(firmware):
                device = self.device(firmware, board)
                device.relay_becomes = lambda n, wanted=None: False if wanted is None else None
                with mock.patch.object(check.time, "sleep"):
                    device.inputs_problem(board.buttons, {"buttons": (9,), "switches": ()})
                self.assertEqual(held, [check.HELD[firmware]])
                # Seen: the POWCT's Tasmota missed every 0.1 s press.
                self.assertGreater(check.HELD[firmware], 2 * debounce, "its debounce and a look, twice over")
                held.clear()
        device = self.device("esphome", board)
        device.relay_becomes = lambda n, wanted=None: False if wanted is None else None
        with mock.patch.object(check.time, "sleep"):
            device.inputs_problem(board.buttons, {"buttons": (9,), "switches": ()})
        self.assertEqual(held, [check.emulator_buttons.PRESS])

    def test_a_button_that_switches_nothing_fails(self):
        found = self.problem("esphome", Board(lambda pin, held: None, 1), {"buttons": (9,), "switches": ()})
        self.assertEqual(found, "relay 1 stayed off with its button pressed (GPIO9)")

    def test_a_press_tasmota_missed_says_how_long_its_loops_take(self):
        # Tasmota acts on a press only from its loop, which lasts its Sleep or its
        # work: LoadAvg is 100 x the work over Sleep (tasmota.ino's loop()).
        board = Board(lambda pin, held: None, 1)
        device = self.device("tasmota", board)
        power = device.tasmota
        for state, said in (({"Sleep": 50, "LoadAvg": 220}, " (Tasmota's LoadAvg 220: loops of about 110 ms)"),
                            (None, "")):
            with self.subTest(state):
                device.tasmota = lambda command: ({"StatusSTS": state} if state else {}) \
                    if command == "Status 11" else power(command)
                with mock.patch.object(check.time, "sleep"), mock.patch.object(check.emulator_buttons.time, "sleep"):
                    found = device.inputs_problem(board.buttons, {"buttons": (9,), "switches": ()})
                self.assertEqual(found, "relay 1 stayed off with its button pressed (GPIO9)" + said)

    def test_each_wall_switch_toggles_its_own_relay_each_change(self):
        dualr3 = {"buttons": (0,), "switches": (32, 33)}
        wired = {0: 1, 32: 1, 33: 2}
        self.assertIsNone(self.problem("tasmota", Board(lambda pin, held: wired[pin] if held or pin else None),
                                       dualr3))
        swapped = {0: 1, 32: 2, 33: 1}
        self.assertIn("wall switch 1 closed (GPIO32)",
                      self.problem("esphome", Board(lambda pin, held: swapped[pin] if held or pin else None), dualr3))
        self.assertIn("wall switch 1 opened (GPIO32)",
                      self.problem("esphome", Board(lambda pin, held: wired[pin] if held else None), dualr3))

    def test_each_push_button_toggles_its_own_relay_once_each_press(self):
        # The Dual R2's header: Tasmota's SwitchMode 3, ESPHome's on_press.
        dualr2 = {"buttons": (10,), "switches": (), "pushed": (0, 9)}
        wired = {10: 1, 0: 1, 9: 2}
        for firmware in ("tasmota", "esphome"):
            with self.subTest(firmware):
                self.assertIsNone(self.problem(firmware, Board(lambda pin, held: wired[pin] if held else None),
                                               dualr2))
        # One that toggles as it is let go too (a switch's SwitchMode 0) ends each press as it began.
        self.assertEqual(self.problem("tasmota", Board(lambda pin, held: wired[pin] if held or pin != 10 else None),
                                      dualr2), "relay 1 stayed off with push button 1 pressed (GPIO0)")
        swapped = {10: 1, 0: 2, 9: 1}
        self.assertIn("push button 1 pressed (GPIO0)",
                      self.problem("esphome", Board(lambda pin, held: swapped[pin] if held else None), dualr2))

    def test_a_push_button_whose_release_switches_its_relay_back_after_its_debounce_fails(self):
        # Tasmota's SwitchMode 0: the press's toggle shows at once, the
        # release's only after its debounce, when the check waits.
        dualr2 = {"buttons": (10,), "switches": (), "pushed": (0, 9)}
        wired, later = {10: 1, 0: 1, 9: 2}, []
        board = Board(lambda pin, held: wired[pin] if held else later.append(wired[pin]) if pin != 10 else None)

        def sleep(seconds):
            while later:
                relay = later.pop()
                board.relays[relay - 1] = not board.relays[relay - 1]
        # One time module: its sleep is the buttons' too.
        with mock.patch.object(check.time, "sleep", side_effect=sleep):
            found = self.device("tasmota", board).inputs_problem(board.buttons, dualr2)
        self.assertEqual(found, "relay 1 switched back as push button 1 was let go (GPIO0)")

    def test_a_relay_that_cannot_be_read_fails(self):
        device = check.Device("127.0.0.1:8081", "tasmota")
        device.tasmota = lambda command: {}
        with mock.patch.object(check.time, "sleep"):
            self.assertEqual(device.inputs_problem(Board(lambda pin, held: None).buttons,
                                                   {"buttons": (9,), "switches": ()}),
                             "relay 1 could not be read before its button pressed")

    def test_a_single_relay_is_power_and_more_are_numbered(self):
        device = check.Device("127.0.0.1:8081", "openbeken")
        device.tasmota = lambda command: {"POWER": "ON"}
        self.assertIs(device.relay(1), True)
        self.assertIsNone(device.relay(2))
        device.tasmota = lambda command: {"POWER2": "OFF"}
        self.assertIs(device.relay(2), False)


# A fan's relays at each speed, off first: the iFan02's (Tasmota's kIFan02Speed),
# on a kind wired as the 4CH Pro R3, relays 2 to 4 its fan's.
FAN_SPEEDS = ((), (2,), (2, 3), (2, 4))
FAN_KIND = dataclasses.replace(kinds.SONOFF_4CHPROR3, fan_speeds=FAN_SPEEDS)


class SonoffDeviceTests(unittest.TestCase):
    """A Beken device's relay on Sonoff's firmware, as its stub last heard it."""

    def relay(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            reported = Path(tmp) / "stub-reported.json"
            if text is not None:
                reported.write_text(text, encoding="utf-8")
            return check.SonoffDevice(reported).relay(1)

    def test_it_is_what_the_device_last_said(self):
        for state, on in (("on", True), ("off", False), ("other", None)):
            with self.subTest(state):
                self.assertIs(self.relay(json.dumps(
                    {"1000abcdef": {"params": {"switches": [{"outlet": 0, "switch": state}]}}})), on)

    def pressed(self, ignored):
        """inputs_problem for a device that takes no notice of its first `ignored` presses."""
        device, presses = check.SonoffDevice(Path("/nowhere")), []
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check, "SHOWS_WITHIN", 1.0), \
                mock.patch.object(device, "press", side_effect=lambda _, pin: presses.append(pin)), \
                mock.patch.object(device, "relay", side_effect=lambda n: max(0, len(presses) - ignored) % 2 == 1):
            return device.inputs_problem(mock.Mock(), {"buttons": (9,), "switches": ()}), presses

    def test_it_is_given_time_to_tell_its_stub_its_relay(self):
        device = check.SonoffDevice(Path("/nowhere"))
        with mock.patch.object(check.time, "sleep") as slept, \
                mock.patch.object(device, "relay_becomes", return_value=False):
            self.assertTrue(device.answers())
        slept.assert_called_once_with(device.SETTLES)

    def test_the_first_press_after_a_start_is_not_counted(self):
        for ignored in (0, 1):
            with self.subTest(ignored=ignored):
                self.assertEqual(self.pressed(ignored), (None, [9, 9, 9]))
        self.assertEqual(self.pressed(2)[0], "relay 1 stayed off with its button pressed (GPIO9)")

    def test_one_that_has_said_nothing_yet_has_none_to_read(self):
        for text in (None, "", "{}", '{"1000abcdef": {"params": {}}}'):
            with self.subTest(text):
                self.assertIsNone(self.relay(text))


class Fan:
    """A firmware's fan and light, as Device asks them through its page, and
    the fan's lines as the emulator reads them: `table` the relays it has on
    at each speed set, `says` the speed it answers once set to one (as set by
    default), `light_follows` whether setting it switches the light too,
    `dropped` how many requests to set it get no answer before one does,
    each after Device.get's 10 s timeout."""

    def __init__(self, table=FAN_SPEEDS, says=None, light_follows=False, dropped=0):
        self.speed, self.light, self.table, self.says, self.light_follows = 0, True, table, says or {}, light_follows
        self.set_to, self.dropped = [], dropped

    def set(self, speed):
        """Whether the request to set it got through."""
        if self.dropped:
            self.dropped -= 1
            check.time.sleep(10)
            return False
        self.speed = speed
        self.set_to.append(speed)
        if self.light_follows:
            self.light = not self.light
        return True

    def said(self):
        return self.says.get(self.speed, self.speed)

    def lines(self):
        return {n: n in self.table[self.speed] for n in (2, 3, 4)}


class FanCheckTests(unittest.TestCase):
    """A fan set to each of its speeds through the firmware's page, its relays
    read at their pins (Device.fan_problem)."""

    def device(self, firmware, fan):
        device = check.Device("127.0.0.1:8081", firmware)
        device.paths = []
        if firmware == "esphome":
            def get(path, post=False, errors=False):
                device.paths.append(path)
                if path.startswith("/fan/Fan/turn_on?speed_level="):
                    return "" if fan.set(int(path.rsplit("=", 1)[1])) else None
                if path == "/fan/Fan/turn_off":
                    return "" if fan.set(0) else None
                if path == "/fan/Fan":
                    said = fan.said()
                    return None if said is None else json.dumps(
                        {"state": "ON" if said else "OFF", "value": bool(said), "speed_level": said or 1})
                if path == "/switch/Relay":
                    return json.dumps({"value": fan.light})
                return ""
        else:
            def get(path, post=False, errors=False):
                command = check.urllib.parse.parse_qs(path.split("?", 1)[1])["cmnd"][0]
                device.paths.append(command)
                if command.startswith("FanSpeed "):
                    return json.dumps({"FanSpeed": fan.said()}) if fan.set(int(command.split()[1])) else None
                if command == "FanSpeed":
                    return "{}" if fan.said() is None else json.dumps({"FanSpeed": fan.said()})
                return json.dumps({"POWER1": "ON" if fan.light else "OFF"} if command == "Power1" else {})
        device.get = get
        return device

    def run_check(self, device, lines):
        """`device`'s fan_problem, on a clock that moves only as it sleeps."""
        clock = [0.0]
        with mock.patch.object(check.time, "sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)), \
                mock.patch.object(check.time, "monotonic", side_effect=lambda: clock[0]):
            return device.fan_problem(FAN_KIND, lines)

    def problem(self, firmware, fan, lines=None):
        return self.run_check(self.device(firmware, fan), lines or fan.lines)

    def test_each_speed_then_off_drives_its_relays_and_leaves_the_light(self):
        for firmware in ("tasmota", "esphome"):
            with self.subTest(firmware):
                fan = Fan()
                self.assertIsNone(self.problem(firmware, fan))
                self.assertEqual(fan.set_to, [1, 2, 3, 0])

    def test_each_firmware_is_set_through_its_own_page(self):
        fan = Fan()
        device = self.device("esphome", fan)
        self.run_check(device, fan.lines)
        self.assertEqual([path for path in device.paths if path.startswith("/fan/Fan/")],
                         ["/fan/Fan/turn_on?speed_level=1", "/fan/Fan/turn_on?speed_level=2",
                          "/fan/Fan/turn_on?speed_level=3", "/fan/Fan/turn_off"])
        fan = Fan()
        device = self.device("tasmota", fan)
        self.run_check(device, fan.lines)
        self.assertEqual([path for path in device.paths if path.startswith("FanSpeed ")],
                         ["FanSpeed 1", "FanSpeed 2", "FanSpeed 3", "FanSpeed 0"])

    def test_a_request_that_did_not_get_through_is_sent_again(self):
        # Each timed out, past any wait for what a firmware shows.
        for firmware in ("tasmota", "esphome"):
            with self.subTest(firmware):
                fan = Fan(dropped=2)
                self.assertIsNone(self.problem(firmware, fan))
                self.assertEqual(fan.set_to, [1, 2, 3, 0])

    def test_one_that_never_gets_through_fails_saying_so(self):
        # Not as a wrong speed: the fan was never asked.
        for firmware in ("tasmota", "esphome"):
            with self.subTest(firmware):
                fan = Fan(dropped=10 ** 6)
                self.assertEqual(self.problem(firmware, fan), "set to speed 1, the request never got through")
                self.assertEqual(fan.set_to, [])

    def test_an_http_error_answered_fails_saying_so_at_once(self):
        # As an ESPHome with no fan named Fan, or a Tasmota with a web
        # password, answers: not taken as no answer, nor sent again.
        fan = Fan()
        device = self.device("esphome", fan)
        get = device.get

        def refusing(path, post=False, errors=False):
            if path.startswith("/fan/Fan/"):
                device.paths.append(path)
                return 404 if errors else None
            return get(path, post, errors)
        device.get = refusing
        self.assertEqual(self.run_check(device, fan.lines), "set to speed 1, the firmware answered HTTP 404")
        self.assertEqual([path for path in device.paths if path.startswith("/fan/Fan/")],
                         ["/fan/Fan/turn_on?speed_level=1"])

    def test_a_tasmota_without_fanspeed_has_answered_and_fails_on_its_speed(self):
        # As one whose template is not on its iFan02 module answers.
        fan = Fan()
        device = self.device("tasmota", fan)
        device.get = lambda path, post=False, errors=False: json.dumps(
            {"POWER1": "ON"} if "Power1" in path else {"Command": "Unknown"})
        self.assertEqual(self.run_check(device, fan.lines), "set to speed 1, the fan said nothing, none of its relays on")

    def test_a_relay_wrong_at_one_speed_fails_naming_it(self):
        # Speeds 2 and 3 swapped, as a build from a wrong table would have them.
        swapped = (FAN_SPEEDS[0], FAN_SPEEDS[1], FAN_SPEEDS[3], FAN_SPEEDS[2])
        for firmware in ("tasmota", "esphome"):
            with self.subTest(firmware):
                self.assertEqual(self.problem(firmware, Fan(table=swapped)),
                                 "set to speed 2, the fan said speed 2, relays 2, 4 on")

    def test_a_fan_saying_another_speed_fails(self):
        self.assertEqual(self.problem("tasmota", Fan(says={3: 2})), "set to speed 3, the fan said speed 2, relays 2, 4 on")
        self.assertEqual(self.problem("esphome", Fan(says={1: 0})),
                         "set to speed 1, the fan said speed 0, relays 2 on")

    def test_a_fan_left_on_when_set_off_fails(self):
        self.assertEqual(self.problem("tasmota", Fan(table=FAN_SPEEDS[:3] + ((2, 4),), says={0: 3})),
                         "set to speed 0, the fan said speed 3, none of its relays on")

    def test_one_that_says_nothing_or_whose_relays_cannot_be_read_fails(self):
        self.assertEqual(self.problem("tasmota", Fan(says={1: None})),
                         "set to speed 1, the fan said nothing, relays 2 on")
        self.assertEqual(self.problem("esphome", Fan(), lines=lambda: None),
                         "set to speed 1, the fan said speed 1, its relays could not be read")

    def test_a_fan_started_at_another_speed_first_is_waited_for(self):
        # As Sonoff's firmware and Tasmota's iFan03 module start one, saying the speed asked for meanwhile.
        for held, wrong in ((5.0, None), (check.FAN_SHOWS_WITHIN + 1, "set to speed 1, the fan said speed 1, relays 2, 3 on")):
            with self.subTest(held=held):
                fan = Fan()
                device, set_at = self.device("tasmota", fan), []
                said = fan.set
                fan.set = lambda speed: set_at.append(check.time.monotonic()) or said(speed)

                def lines():
                    started = set_at and len(set_at) == 1 and check.time.monotonic() - set_at[0] < held
                    return {n: n in (2, 3) for n in (2, 3, 4)} if started else fan.lines()
                self.assertEqual(self.run_check(device, lines), wrong)

    def test_a_slow_fan_is_waited_for(self):
        fan = Fan()
        reads = []

        def lines():
            reads.append(None)
            return fan.lines() if len(reads) > 3 else None
        self.assertIsNone(self.problem("esphome", fan, lines=lines))

    def test_the_light_switched_with_the_fan_fails(self):
        self.assertEqual(self.problem("tasmota", Fan(light_follows=True)),
                         "relay 1 changed as the fan was set to speed 1")

    def test_the_light_is_read_again_until_it_answers(self):
        # A firmware busy with the fan may miss a read: not taken as the
        # light switched.
        fan = Fan()
        device = self.device("tasmota", fan)
        light = itertools.chain([True, None, None], itertools.repeat(True))
        device.relay = lambda n: next(light)
        self.assertIsNone(self.run_check(device, fan.lines))
        fan = Fan()
        device = self.device("tasmota", fan)
        light = itertools.chain([True], itertools.repeat(None))
        device.relay = lambda n: next(light)
        self.assertEqual(self.run_check(device, fan.lines), "relay 1 could not be read as the fan was set to speed 1")

    def test_a_light_that_cannot_be_read_first_fails_before_the_fan_is_set(self):
        fan = Fan()
        device = self.device("tasmota", fan)
        device.relay = lambda n: None
        self.assertEqual(self.run_check(device, fan.lines), "relay 1 could not be read before the fan was set")
        self.assertEqual(fan.set_to, [])

    def test_esphomes_fan_reads_as_its_speed_or_off(self):
        device = check.Device("127.0.0.1:8081", "esphome")
        for body, speed in (('{"state": "OFF", "value": false, "speed_level": 2}', 0),
                            ('{"state": "ON", "value": true, "speed_level": 2}', 2),
                            ('{"state": "ON", "value": true}', None), ("not json", None), (None, None), ("[]", None)):
            with self.subTest(body):
                device.get = lambda path, post=False: body
                self.assertEqual(device.fan(), speed)

    def test_no_esp32_kind_has_a_fan_to_set(self):
        # The ESP32's check (check_public_dump: espressif_inputs_problem) sets
        # no fan; the ESP8266's does (tools/espressif/emulator/esp8266/check.py),
        # and the Beken suite's test says the same of its kinds. An ESP32 kind
        # given one needs its check taught to set it first.
        self.assertFalse([kind.key for kind in kinds.EVERY if kind.family == "espressif" and kind.fan_speeds])


class RadioCheckTests(unittest.TestCase):
    """A device asked to learn a radio code, the frame its radio chip is sent
    read in its serial output (Device.radio_problem)."""

    LEARNS = {"tasmota": '{"RfKey1":"Start learning"}', "esphome": ""}

    def ask(self, firmware, answers, frame=check.RADIO_LEARN, shown_after=1):
        """`firmware` asked, answering `answers` in turn, the last for good,
        and sending `frame`, seen at the read numbered `shown_after` once the
        emulator is told to write out what it holds: what was wrong, and each
        request."""
        device = check.Device("127.0.0.1:8081", firmware)
        requests, reads, clock = [], [], [0.0]
        said = itertools.chain(answers[:-1], itertools.repeat(answers[-1]))

        def get(path, post=False, errors=False):
            self.assertTrue(errors, "an HTTP error is an answer")
            requests.append((path, post))
            clock[0] += 10
            return next(said)
        device.get = get
        shown = []

        def sent():
            reads.append(None)
            return b"HDW: ESP8285\r\n" + (frame if shown and len(reads) >= shown_after else b"")
        with mock.patch.object(check.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)), \
                mock.patch.object(check.time, "monotonic", side_effect=lambda: clock[0]):
            return device.radio_problem(lambda: shown.append(None), sent), requests

    def test_the_learn_frame_is_found_once_the_emulator_writes_it_out(self):
        for firmware, asked in (("tasmota", ("/cm?cmnd=RfKey1+2", False)), ("esphome", ("/button/Learn/press", True))):
            for shown_after in (1, 5):
                with self.subTest(firmware=firmware, shown_after=shown_after):
                    self.assertEqual(self.ask(firmware, [self.LEARNS[firmware]], shown_after=shown_after),
                                     (None, [asked]))

    def test_no_frame_or_another_fails(self):
        for firmware, learns in self.LEARNS.items():
            # Another command's, as Tasmota sends one at each start.
            for frame in (b"", bytes.fromhex("aaa755"), bytes.fromhex("aaa1")):
                with self.subTest(firmware=firmware, frame=frame):
                    self.assertEqual(self.ask(firmware, [learns], frame)[0],
                                     "asked to learn a code, it sent no aa a1 55 on its serial line")

    def test_a_request_that_did_not_get_through_is_sent_again(self):
        for firmware, learns in self.LEARNS.items():
            with self.subTest(firmware):
                problem, requests = self.ask(firmware, [None, None, learns])
                self.assertIsNone(problem)
                self.assertEqual(len(requests), 3)
        # The first got through after all, its answer lost.
        self.assertIsNone(self.ask("tasmota", [None, '{"RfKey1":"Learning active"}'])[0])

    def test_one_that_never_gets_through_fails_saying_so(self):
        for firmware in self.LEARNS:
            with self.subTest(firmware):
                self.assertEqual(self.ask(firmware, [None])[0], "asked to learn a code, the request never got through")

    def test_an_http_error_answered_fails_saying_so_at_once(self):
        # As an ESPHome with no button named Learn, or a Tasmota with a web password.
        for firmware in self.LEARNS:
            with self.subTest(firmware):
                problem, requests = self.ask(firmware, [404])
                self.assertEqual(problem, "asked to learn a code, the firmware answered HTTP 404")
                self.assertEqual(len(requests), 1)

    def test_a_tasmota_off_its_bridge_module_fails_on_its_answer(self):
        self.assertEqual(self.ask("tasmota", ['{"Command":"Unknown","Input":"RFKEY1"}'])[0],
                         'asked to learn a code, Tasmota answered {"Command":"Unknown","Input":"RFKEY1"}')

    def test_no_esp32_kind_has_a_radio_chip_to_ask(self):
        # Nor does the ESP32's check ask one, as FanCheckTests says of a fan.
        self.assertFalse([kind.key for kind in kinds.EVERY if kind.family == "espressif" and kind.serial_radio])


class LightCheckTests(unittest.TestCase):
    """A light a chip on the serial line drives switched, the lines that chip
    is sent read in the serial output (light_problem)."""

    # What each firmware sends, but for the switch: Sonoff's 3.4.3 as seen in
    # the emulator, Tasmota's driver and the L1's esphome.yaml by their code.
    LINES = {"sonoff": 'AT+UPDATE="sequence":"1798101404745","switch":"{}"\x1b',
             "tasmota": 'AT+UPDATE="sequence":"1798101404745","switch":"{}","light_type":1,"colorR":255,"colorG":255,'
                        '"colorB":255,"bright":10,"mode":1\x1b',
             "esphome": 'AT+UPDATE="sequence":"5230","switch":"{}","light_type":1,"colorR":255,"colorG":255,'
                        '"colorB":255,"bright":100,"mode":1\x1b'}

    ASKED = [*check.LIGHT_SWITCHES, *check.LIGHT_QUICK]

    def problem(self, line, was=False, answers=("",), follows=True, quick=lambda lines: lines):
        """What light_problem finds of a firmware that writes `line` as its
        light changes from what it `was`, answering `answers` in turn, the
        last for good; and each switch asked of it. `quick`: which of the
        lines of the changes made with no wait between it sends."""
        state, sent, asked, shown, clock = [was], [], [], [], [0.0]
        said = itertools.chain(answers[:-1], itertools.repeat(answers[-1]))

        def switch(on):
            asked.append(on)
            clock[0] += 10
            answer = next(said)
            if answer == "" and follows and on != state[0]:
                state[0] = on
                sent.append(line.replace("{}", "on" if on else "off").encode())
            return answer
        with mock.patch.object(check.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)), \
                mock.patch.object(check.time, "monotonic", side_effect=lambda: clock[0]):
            slow = -len(check.LIGHT_QUICK)
            return check.light_problem(switch, lambda: shown.append(None), lambda: b"scandone\n" + (
                b"".join(sent[:slow] + quick(sent[slow:])) if shown else b"")), asked

    def test_each_change_told_the_chip_passes_whatever_the_light_was(self):
        for firmware, line in self.LINES.items():
            for was in (False, True):
                with self.subTest(firmware=firmware, was=was):
                    self.assertEqual(self.problem(line, was), (None, self.ASKED))
        self.assertIsNone(self.problem(self.LINES["tasmota"] * 2)[0], "a line sent twice")

    def test_of_changes_made_at_once_the_last_must_be_sent_and_no_other(self):
        line = self.LINES["esphome"]
        self.assertIsNone(self.problem(line, quick=lambda lines: lines[-1:])[0], "only the last")
        for left in (lambda lines: [], lambda lines: lines[:-1]):
            self.assertRegex(self.problem(line, quick=left)[0], " serial line on, off, on(, off, on)?$")

    def test_a_chip_told_nothing_or_something_else_fails(self):
        told = ("its light switched off, on, off and on, then off, on and off at once, "
                "it told the chip on its serial line ")
        for line in ("", 'AT+UPDATE="sequence":"5230","switch":"{}"', 'AT+UPDATE="switch":"{}"\x1b',
                     'AT+UPDATE="sequence":"5230","mode":1\x1b'):   # none, no ESC, no sequence, no switch
            with self.subTest(line):
                self.assertEqual(self.problem(line)[0], told + "nothing")
        self.assertEqual(self.problem(self.LINES["esphome"].replace("{}", "on"))[0], told + "on")
        self.assertEqual(self.problem(self.LINES["esphome"], follows=False)[0], told + "nothing")

    def test_a_request_that_did_not_get_through_is_sent_again(self):
        self.assertEqual(self.problem(self.LINES["esphome"], answers=(None, None, "")),
                         (None, [False, False, *self.ASKED]))
        self.assertEqual(self.problem(self.LINES["esphome"], answers=(None,))[0],
                         "its light switched off, the request never got through")

    def test_an_http_error_answered_fails_saying_so_at_once(self):
        self.assertEqual(self.problem(self.LINES["esphome"], answers=(404,)),
                         ("its light switched off, the firmware answered HTTP 404", [False]))

    def test_each_firmware_is_switched_through_its_page(self):
        for firmware, path, post in (("tasmota", "/cm?cmnd=Power1+off", False), ("esphome", "/light/Light/turn_off", True)):
            device = check.Device("127.0.0.1:8081", firmware)
            with self.subTest(firmware), mock.patch.object(device, "get", return_value="") as get:
                self.assertEqual(device.switch_light(False), "")
                self.assertEqual(get.call_args, mock.call(path, errors=True, **({"post": True} if post else {})))

    def test_no_esp32_kind_has_such_a_light(self):
        # Nor does the ESP32's check switch one, as FanCheckTests says of a fan.
        self.assertFalse([kind.key for kind in kinds.EVERY if kind.family == "espressif" and kind.serial_light])


class FollowedContact:
    """A TH Elite 16A on `firmware`, its relay on GPIO21 and its contact on
    GPIO4 as the tool leaves them, but for `fault`: "apart", the contact never
    follows; "start", not at a start; "stuck", a setting that separates
    nothing; "forgets", separated only until a power cut; "coils", a latching
    relay's two coils driven together; "alone", the contact switched by itself
    stays so, by a double press of Tasmota's button too; "single", a double
    press Tasmota takes for two; "lost", a separated contact that starts the
    other way from how its firmware has it; "overtaken", a latching relay whose
    coil driven last is not its last command's, switched as fast as QUICK's
    second; "held", one whose coil stays on once it is switched on; "swapped",
    one whose coils are the other way round; "undriven", one that drives none.
    `latching` is the 20A's relay, on GPIO22 and GPIO19; with `contact` False
    alone, as the POW Elite 20A's is."""

    def __init__(self, firmware, fault="", latching=False, contact=True):
        self.firmware, self.fault = firmware, fault
        self.latching, self.pulses = latching or fault in ("coils", "held"), []
        self.on, self.contact, self.following = False, False, True
        self.pulse()
        self.device = (check.ContactDevice if contact else check.LatchingDevice)(
            "127.0.0.1:8081", firmware, lambda text: None,
            {"off": 19, "on": 22, **({"3": 4} if contact else {})} if self.latching else {"1": 21, "2": 4}, self.outputs)
        self.device.relay = lambda n: self.on
        self.device.answers = lambda within=None: True
        self.device.switch = self.switch
        self.device.switch_fast = self.switch_fast
        self.device.tasmota, self.doubles = lambda command: {}, 0
        self.device.get = lambda path: "".join(f"00:00:0{n}.000 BTN: Button1 multi-press 2\n"
                                               for n in range(self.doubles))

    def outputs(self):
        coils = 1 << 19 | 1 << 22 if self.fault == "coils" else 0
        held = (self.fault == "held" and self.on) << 22
        return [coils, *self.pulses, held | (not self.latching and self.on) << 21 | self.contact << 4]

    def pulse(self, over=False):
        """The coil for what the relay is, or the other for `over`, driven."""
        if self.latching and self.fault != "undriven":
            self.pulses += [1 << (22 if self.on != (over or self.fault == "swapped") else 19), 0]

    def switch_fast(self, states, times):
        for on in states:
            self.switch("relay", on)
        if self.fault == "overtaken" and times == check.QUICK[1]:
            self.pulse(over=True)

    def follow(self):
        if self.following and self.fault != "apart":
            self.contact = self.on

    def switch(self, what, on):
        if what == "contact":
            self.contact = on
            self.follow_back()
        elif what == "following":
            self.following = on or self.fault == "stuck"
            if self.firmware == "esphome":
                self.follow()
        elif on != self.on:
            self.press() if what == "relay" else None

    def follow_back(self):
        if self.fault != "alone":
            self.follow()

    def press(self):
        self.on = not self.on
        self.pulse()
        self.follow()

    def press_twice(self):
        if self.firmware == "esphome" or self.fault == "single":
            self.press()
            self.press()
        else:
            self.doubles += 1
            self.contact = not self.contact
            self.follow_back()

    def power_cut(self):
        self.pulses = []   # its pins since it started, when it is put as it was
        self.pulse()
        if self.fault == "forgets":
            self.following = True
        if self.firmware == "esphome":
            self.contact = False
        if self.fault == "lost" and not self.following:
            self.contact = not self.contact
        if self.fault != "start":
            self.follow()

    def problem(self):
        clock = iter(range(0, 1000000))
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check.time, "monotonic", lambda: next(clock)):
            return self.device.problem(self.press, self.power_cut, self.press_twice)


class ContactCheckTests(unittest.TestCase):
    """A dry contact followed on its pins, through its firmware's own page."""

    def test_one_that_follows_until_separated_passes(self):
        for firmware in ("tasmota", "esphome"):
            with self.subTest(firmware):
                self.assertIsNone(FollowedContact(firmware).problem())

    def test_each_way_it_can_fail_does(self):
        for fault, said in (("apart", "its button pressed: the relay on (its pin on) and the contact off, not on and on"),
                            ("start", "after a power cut: "),
                            ("stuck", "separated, the relay switched: "),
                            ("alone", "the contact switched by itself: "),
                            ("lost", "separated, after a power cut: "),
                            ("coils", "after the run: both of the latching relay's coils were on together")):
            for firmware in ("tasmota", "esphome"):
                with self.subTest(fault, firmware=firmware):
                    self.assertIn(said, FollowedContact(firmware, fault).problem() or "")

        # Tasmota's contact was on before the cut, and the relay off.
        self.assertIn("separated, after a power cut: ", FollowedContact("tasmota", "forgets").problem())
        self.assertIn("separated, after a power cut its button pressed: ",
                      FollowedContact("esphome", "forgets").problem())

    def test_a_latching_relay_switched_fast_must_end_on_its_last_commands_coil(self):
        for contact in (True, False):
            with self.subTest(contact=contact):
                self.assertIsNone(FollowedContact("esphome", latching=True, contact=contact).problem())
                self.assertIn("switched on, off and on within 0.43 s: the coil driven last was the other one",
                              FollowedContact("esphome", "overtaken", latching=True, contact=contact).problem())
                self.assertIsNone(FollowedContact("tasmota", "overtaken", latching=True, contact=contact).problem())

    def test_each_way_a_latching_relays_coils_can_fail_does(self):
        for fault, said in (("held", "its button pressed: a coil of the latching relay was left on"),
                            ("coils", "after the run: both of the latching relay's coils were on together"),
                            ("swapped", "after the run: the coil driven last was the other one"),
                            ("undriven", "after the run: the coil driven last was not seen")):
            for firmware, contact in itertools.product(("tasmota", "esphome"), (True, False)):
                with self.subTest(fault, firmware=firmware, contact=contact):
                    self.assertEqual(FollowedContact(firmware, fault, latching=True, contact=contact).problem(), said)

    def test_a_latching_relay_is_looked_at_with_or_without_a_contact(self):
        self.assertEqual({kind.key: check.pins_look(kind) for kind in kinds.EVERY if check.pins_look(kind)},
                         {"sonoff-th-elite": "contact", "sonoff-th-elite-16a": "contact",
                          "sonoff-pow-elite-20a": "coils"})

    def test_a_double_press_must_be_one_to_tasmota_and_leave_the_contact_as_the_relay(self):
        self.assertIn("was never a double press", FollowedContact("tasmota", "single").problem())
        followed = FollowedContact("tasmota")
        followed.press_twice = lambda: setattr(followed, "doubles", followed.doubles + 1) \
            or setattr(followed, "contact", not followed.contact)
        self.assertIn("its button pressed twice: the relay on (its pin on) and the contact off", followed.problem())

    def test_a_double_press_taken_for_one_press_is_pressed_again(self):
        # The relay on or off before it: one press switches it over, and what
        # follows must start from the same state all the same.
        for missed in ([True], [True, False]):
            with self.subTest(missed=missed):
                followed = FollowedContact("tasmota")
                twice = followed.press_twice
                followed.press_twice = lambda missed=missed, followed=followed, twice=twice: \
                    followed.press() if missed and missed.pop() else twice()
                self.assertIsNone(followed.problem())
                self.assertEqual(missed, [])
                self.assertGreater(followed.doubles, 1)

    def test_a_press_the_firmware_missed_is_pressed_again(self):
        followed = FollowedContact("tasmota")
        missed, press = [True], followed.press
        followed.press = lambda: missed.pop() if missed else press()
        self.assertIsNone(followed.problem())
        self.assertEqual(missed, [])

    def test_each_is_switched_as_its_firmware_names_it(self):
        esphome = check.ContactDevice("127.0.0.1:8081", "esphome", lambda text: None, {"1": 21, "2": 4}, list)
        esphome.get = mock.Mock()
        esphome.switch("following", False)
        esphome.get.assert_called_once_with("/switch/Dry%20contact%20follows%20relay/turn_off", post=True)
        shared = (ROOT / "devices/shared-esphome/dry-contact.yaml").read_text(encoding="utf-8")
        for what in ("contact", "following"):
            self.assertIn(f'name: "{check.ContactDevice.NAMES[what][0]}"', shared)
        # On Tasmota its rule, in whichever set it is, and no other.
        rule = check.tasmota_rules.written(check.dry_contact.RULE_FEATURE, check.dry_contact.FOLLOWS)
        held, sent = {"Rule1": "ON System#Boot DO Var1 1 ENDON", "Rule2": rule, "Rule3": ""}, []
        tasmota = check.ContactDevice("127.0.0.1:8081", "tasmota", lambda text: None, {"1": 21, "2": 4}, list)
        tasmota.tasmota = lambda command: {command: {"State": "ON", "Rules": held[command]}} if command in held \
            else sent.append(command) or {}
        tasmota.switch("following", False)
        tasmota.switch("contact", True)
        self.assertEqual(sent, ["Rule2 0", "Power2 ON"])

    def test_every_kind_the_tool_reads_out_can_be_checked_and_none_it_does_not_support(self):
        for kind in kinds.EVERY:
            with self.subTest(kind.key):
                self.assertEqual(kind in check.CHECKED, kind.status.reads_out or kind.ready)

    def test_a_kind_can_be_checked_before_it_is_ready_and_is_told_to_the_tool(self):
        for kind in (kinds.SONOFF_TH_ELITE_16A, kinds.SONOFF_THR316):
            with self.subTest(kind.key):
                self.check_before_ready(kind)

    def check_before_ready(self, kind):
        self.assertFalse(kind.ready)
        for runs, asked in (("check_public_dump", []), ("check_back", ["--back"])):
            with mock.patch.dict(os.environ), mock.patch.object(check, "missing_packages", return_value=None), \
                    mock.patch.object(check, runs, return_value=0) as ran, redirect_stdout(io.StringIO()):
                os.environ.pop("AUTOFLASH_NOT_READY_YET", None)
                self.assertEqual(check.main([kind.key, *asked]), 0)
                self.assertEqual(os.environ["AUTOFLASH_NOT_READY_YET"], "1")
            self.assertIs(ran.call_args.args[0], kind)
        self.assertNotIn(kind.key, keys(None))


PULL_IN, HOLD = 26, 24
P, H = 1 << PULL_IN, 1 << HOLD
# Sonoff's 1.0.4 as it was seen switched on, let go 0.3 s later, and switched on
# again (devices/sonoff-basic-1gs/research.md): device seconds, pins high.
SONOFFS = ((103.0, 0), (103.2782, P), (103.3062, P | H), (103.3341, H), (103.5821, 0), (109.8960, P), (109.9284, P | H),
           (109.9561, H))


def seen(changes, until, every=0.004, gaps=()):
    """Looks `every` seconds apart at pins that did `changes`, none within any
    of `gaps` (from, to)."""
    looks, at = [], changes[0][0]
    while at <= until:
        if not any(start < at < end for start, end in gaps):
            looks.append((at, [pins for since, pins in changes if since <= at][-1]))
        at += every
    return looks


class PullInJudgeTests(unittest.TestCase):
    """pull_in_problem, the one judge of a relay's pull-in pin and hold pin."""

    def judged(self, changes, times=(1, 1), on=True, after=1.0, started=False, **how):
        return check.pull_in_problem(seen(changes, changes[-1][0] + after, **how), PULL_IN, HOLD, times, on, started)

    def test_sonoffs_own_steps_pass(self):
        self.assertIsNone(self.judged(SONOFFS, (2, 2)))
        self.assertIsNone(self.judged(SONOFFS[:4]))
        self.assertIsNone(self.judged(SONOFFS[3:5], (0, 0), False))
        self.assertIsNone(self.judged(((5.0, H),), (0, 0)))
        # Off the moment its pull-in is over, and off and on between two looks.
        self.assertIsNone(self.judged(((1.0, 0), (1.1, P), (1.13, P | H), (1.16, 0)), (0, 1), False))
        self.assertIsNone(self.judged(((1.0, H), (1.1, P), (1.13, P | H), (1.16, H))))
        # And from its start, its pins read from the first.
        self.assertIsNone(self.judged(((0.03, 0), (1.36, P), (1.395, P | H), (1.43, H)), started=True))

    def test_each_other_way_of_driving_them_fails_and_says_which(self):
        for why, changes, more in (
                ("the pull-in pin (P26) was left on", ((1.0, 0), (1.1, P)), {}),   # the published template's
                ("the pull-in pin (P26) was on for 14", ((1.0, 0), (1.1, P), (1.15, P | H), (1.25, H)), {}),
                ("the pull-in pin (P26) was on for 2", ((1.0, 0), (1.1, P), (1.11, P | H), (1.12, H)), {}),
                ("the pull-in pin (P26) was left on", ((1.0, 0), (1.1, P), (1.13, P | H)), {}),
                ("the hold pin came on with no pull-in", ((1.0, 0), (1.1, H)), {}),
                ("the hold pin came on with no pull-in", ((1.0, 0), (1.1, H), (1.13, P | H), (1.16, P)), {}),   # swapped
                ("the hold pin came on with the pull-in pin", ((1.0, 0), (1.1, P | H), (1.16, H)), {}),
                ("the hold pin did not come on while", ((1.0, 0), (1.1, P), (1.16, 0)), {"on": False}),
                ("the hold pin did not come on while", ((1.0, 0), (1.1, P), (1.16, H)), {}),
                ("the hold pin went off with the pull-in pin still on", ((1.0, 0), (1.1, P), (1.13, P | H), (1.16, P)), {}),
                ("the pull-in pin came on with the relay held already", ((1.0, H), (1.1, P | H), (1.16, H)), {"times": (0, 0)}),
                ("a pin was on before", ((1.0, P | H), (1.03, H)), {}),
                ("a pin was on before", ((0.03, H), (1.0, H)), {"started": True}),
                ("the relay was left off, not on", (*SONOFFS[:5],), {}),
                ("the relay was left on, not off", (*SONOFFS[:4],), {"on": False}),
                ("the relay was pulled in 2 times, not 1", SONOFFS, {}),
                ("the relay was pulled in 0 times, not 1 to 2", ((1.0, H),), {"times": (1, 2)})):
            with self.subTest(why, changes=changes):
                self.assertIn(why, self.judged(changes, **more) or "nothing wrong")

    def test_what_the_looks_do_not_show_is_no_pass(self):
        steps = SONOFFS[:4]
        for name, gaps in (("the whole pull-in", ((103.27, 103.34),)), ("its start", ((103.25, 103.30),)),
                           ("its end", ((103.32, 103.40),)), ("the hold pin coming on", ((103.28, 103.31),)),
                           ("long after it", ((103.8, 103.84),))):
            with self.subTest(name), self.assertRaises(check.NotSeen):
                self.judged(steps, gaps=gaps)
        for name, changes, more in (("none", ((1.0, 0),), {"after": -1}),
                                    ("the end", steps[:3], {"after": 0.01}),
                                    ("the start's first moments", ((0.5, 0), (1.36, P), (1.39, P | H), (1.42, H)), {"started": True})):
            with self.subTest(name), self.assertRaises(check.NotSeen):
                self.judged(changes, **more)
        # Seen wrong, it is wrong whatever was not seen.
        self.assertIn("left on", self.judged(((1.0, 0), (1.1, P)), gaps=((1.5, 1.9),)))

    def test_looks_as_far_apart_as_a_busy_computers_are_enough(self):
        self.assertIsNone(self.judged(SONOFFS[:4], every=0.008))

    def test_no_wrong_drive_passes_however_the_looks_fall(self):
        # Each fails or is not seen, never a pass, at any spacing and phase.
        wrong = (((1.0, 0), (1.1, P)), ((1.0, 0), (1.1, H)), ((1.0, 0), (1.1, H), (1.13, P | H), (1.16, P)),
                 ((1.0, H), (1.5, P | H), (1.56, H)), ((1.0, 0), (1.1, P), (1.13, P | H)),
                 ((1.0, 0), (1.1, P), (1.13, P | H), (1.3, H)))
        for changes in wrong:
            for every in (0.002, 0.004, 0.01, 0.02, 0.03, 0.05, 0.1):
                for phase in range(10):
                    looks = seen(((1.0 - phase * every / 10, changes[0][1]), *changes[1:]), 3.0, every)
                    try:
                        found = check.pull_in_problem(looks, PULL_IN, HOLD, (0, 9), bool(looks[-1][1] & H))
                    except check.NotSeen:
                        continue
                    self.assertIsNotNone(found, (changes, every, phase))


class PulledIn:
    """A device whose relay two pins drive, as PullInDevice switches it, on a
    clock of its own: in Sonoff's steps, but for `fault`: "held", the pull-in
    pin alone and held; "again", pulled in again as it is told on while on;
    "drops", its pins off a second after; "deaf", its button ignored; "lost", every other request unheard; "blind",
    the looks 50 ms apart, "at first" until the third thing done; "stays", off
    after a power cut; "gone", never seen to start again."""

    def __init__(self, fault=""):
        self.fault, self.now, self.asked, self.on, self.starts = fault, 100.0, 0, False, [[(0.0, 0)]]
        self.zero, self.said, self.looks = 100.0, [], []
        self.device = check.PullInDevice("192.0.2.53", "openbeken", self.said.append, (PULL_IN, HOLD), self, self.ask,
                                         lambda n: self.on)

    def mark(self):
        return len(self.looks) - 1

    def since(self, mark):
        from tools.beken.emulator import pin_trace
        return pin_trace.starts(self.looks[mark:])

    def put(self, on):
        at = self.now - self.zero
        if on and self.on and self.fault == "again":
            self.starts[-1] += [(at, P | H), (at + 0.06, H)]
        elif on and not self.on:
            self.starts[-1] += [(at, P)] if self.fault == "held" else [(at, P), (at + 0.03, P | H), (at + 0.06, H)]
            self.starts[-1] += [(at + 1, 0)] if self.fault == "drops" else []
        elif not on and self.on:
            self.starts[-1].append((at, 0))
        self.on = on

    def ask(self, *states):
        self.asked += 1
        for on in states:
            if not (self.fault == "lost" and self.asked % 2):
                self.put(on)
            self.sleep(0.2)

    def press(self):
        if self.fault != "deaf":
            self.put(not self.on)

    def cut(self):
        self.sleep(0.1)
        if self.fault != "gone":
            self.looks.append(None)
            self.zero, on, self.on = self.now, self.on and self.fault != "stays", False
            self.starts.append([(0.0, 0)])
            self.sleep(0.5)
            self.put(on)

    def sleep(self, seconds):
        apart = 0.05 if self.fault == "blind" or (self.fault == "at first" and self.asked < 3) else 0.004
        end = self.now + seconds
        while self.now < end:
            at = self.now - self.zero
            self.looks.append((at, [pins for since, pins in self.starts[-1] if since <= at][-1]))
            self.now += apart

    def problem(self):
        with mock.patch.object(check.time, "sleep", self.sleep), \
                mock.patch.object(check.time, "monotonic", lambda: self.now):
            self.sleep(0.1)
            return self.device.problem(self.press, self.cut)


class PullInDeviceTests(unittest.TestCase):
    def test_one_in_sonoffs_steps_passes_each_thing_done_once(self):
        device = PulledIn()
        self.assertIsNone(device.problem())
        self.assertTrue(device.on, "left on by the power cut")
        done = [line.split(":")[0] for line in device.said]
        self.assertEqual(done, ["switched on over the network", "told on while on", "switched off over the network",
                                "switched on by its button", "switched off by its button", "switched on, off and on at once",
                                "switched off, on and off at once", "after a power cut", "after a power cut"])
        self.assertRegex(device.said[0], r"none, \d+\.\d+ P26, \d+\.\d+ P26 P24, \d+\.\d+ P24; \d+ looks, half within 4\.0 ms")

    def test_one_that_drives_them_otherwise_fails(self):
        for fault, why in (("held", "switched on over the network: the pull-in pin (P26) was left on"),
                           ("drops", "switched on over the network: the relay was left off, not on"),
                           ("again", "told on while on: the pull-in pin came on"),
                           ("stays", "after a power cut: the relay was left off, not on")):
            with self.subTest(fault):
                self.assertIn(why, PulledIn(fault).problem() or "nothing wrong")

    def test_what_is_not_seen_or_lost_is_done_over_and_is_never_a_pass(self):
        for fault in ("at first", "lost"):
            with self.subTest(fault):
                self.assertIsNone(PulledIn(fault).problem())
        for fault, why in (("blind", "switched on over the network: not seen in 6 tries: "),
                           ("deaf", "switched on by its button: not seen in 6 tries: it was left off, as the firmware says"),
                           ("gone", "after a power cut: not seen in 6 tries: the device was not seen to start again")):
            with self.subTest(fault):
                self.assertIn(why, PulledIn(fault).problem() or "nothing wrong")

    def test_each_firmware_is_asked_as_its_page_takes_it(self):
        device = check.PullInDevice("192.0.2.53", "openbeken", lambda text: None, (PULL_IN, HOLD), None)
        with mock.patch.object(device, "tasmota") as asked:
            device.ask(True, False)
        self.assertEqual([call.args for call in asked.call_args_list], [("Power1 ON",), ("Power1 OFF",)])
        device.firmware = "esphome"
        with mock.patch.object(check.esphome, "set_switch") as asked:
            device.ask(True)
        asked.assert_called_once_with("192.0.2.53", "Relay", True)


class GoesOff:
    """A device on `firmware` whose relays go off by themselves, as
    InchingDevice asks and switches it, on a clock of its own: `given` what
    each relay has (ms), but for `fault`: "stays", never goes off; "late", 8 s
    late; "at once", after 0.2 s; "deaf", takes no time given; "keeps", cannot
    be left with none; "lost", every other request unheard; "dead", its relays
    never come on. `pins` as board.relay_pins gives them."""

    def __init__(self, firmware, given, pins, fault=""):
        self.fault, self.given, self.pins, self.now, self.asked = fault, dict(given), pins, 100.0, 0
        self.on, self.off_at, self.history = {relay: False for relay in given}, {}, [(1.0, 0)]
        self.device = check.InchingDevice("127.0.0.1:8081", firmware, lambda text: None, pins, self.changes)
        self.device.has = lambda relay: check.inching.Inching(self.given[relay])
        self.device.relay = lambda relay: self.on[relay]
        self.device.give, self.device.switch = self.give, self.switch

    def unheard(self):
        self.asked += 1
        return self.fault == "lost" and self.asked % 2 == 1

    def give(self, relay, width):
        if not self.unheard() and self.fault != "deaf" and (width or self.fault != "keeps"):
            self.given[relay] = width

    def switch(self, relay, on):
        if not self.unheard() and on != self.on[relay] and not (on and self.fault == "dead"):
            self.drive(relay, on, self.now)
            width = self.given[relay] / 1000
            if on and width and self.fault != "stays":
                self.off_at[relay] = self.now + {"late": width + 8, "at once": 0.2}.get(self.fault, width)

    def drive(self, relay, on, at):
        self.on[relay] = on
        if "on" in self.pins:   # a pulse of the coil
            self.history += [(at, 1 << self.pins["on" if on else "off"]), (at + 0.05, 0)]
        else:
            self.history.append((at, sum(1 << self.pins[str(n)] for n, is_on in self.on.items() if is_on)))

    def sleep(self, seconds):
        self.now += seconds
        for relay, at in list(self.off_at.items()):
            if self.now >= at:
                del self.off_at[relay]
                self.drive(relay, False, at)

    def changes(self):
        return list(self.history)

    def problem(self, width=check.GOES_OFF, timed=True, left=0):
        with mock.patch.object(check.time, "sleep", self.sleep), \
                mock.patch.object(check.time, "monotonic", lambda: self.now):
            return self.device.problem(list(self.given), width, timed, left)


class Interlocked(GoesOff):
    """GoesOff's device with interlock for its relays, but for `fault`: "none",
    not on; "together", relays switched on stay on together; "both", as one
    comes on, both are for 0.3 s; "back", the relay on comes back on after a
    power cut; "back briefly", for 1 s; "lost by a cut", interlock too; "no cut", it
    never goes off."""

    def __init__(self, firmware, relays, fault=""):
        super().__init__(firmware, dict.fromkeys(relays, 0), {str(n): pin for n, pin in relays.items()}, fault)
        self.relays, self.interlock, plain = list(relays), fault != "none", self.device
        self.device = check.InterlockDevice("127.0.0.1:8081", firmware, lambda text: None, self.pins, self.changes)
        for name in ("has", "relay", "give", "switch"):
            setattr(self.device, name, getattr(plain, name))
        self.device.interlocked = lambda asked: self.interlock and asked == self.relays
        self.device.answers = lambda: True

    def changes(self):
        # A look at the pins as they are now, as PinLooks makes them.
        self.history.append((self.now, self.history[-1][1]))
        return list(self.history)

    def drive(self, relay, on, at):
        others = [n for n, is_on in self.on.items() if on and is_on and n != relay]
        if self.fault != "together":
            for other in others:
                self.on[other] = False
                self.off_at.pop(other, None)
        if self.fault == "both" and others:
            self.history.append((at, 1 << self.pins[str(relay)] | 1 << self.pins[str(others[0])]))
            at += 0.3
        super().drive(relay, on, at)

    def cut(self):
        if self.fault == "no cut":
            return False
        was, self.on, self.off_at = self.history[-1][1], dict.fromkeys(self.on, False), {}
        self.now += 3
        self.interlock = self.fault != "lost by a cut"
        # Its relays as the firmware starts them, just after the power is back.
        self.history += [(self.now + 0.1, was if self.fault.startswith("back") else 0),
                         *([(self.now + 1, 0)] if self.fault == "back briefly" else [])]
        return True

    def problem(self):
        with mock.patch.object(check.time, "sleep", self.sleep), \
                mock.patch.object(check.time, "monotonic", lambda: self.now):
            return self.device.interlock_problem(self.relays, self.cut)


class InterlockCheckTests(unittest.TestCase):
    """Interlock set in Sonoff's firmware, found on each firmware after it."""
    TWO, FOUR = {1: 12, 2: 5}, {1: 12, 2: 5, 3: 4, 4: 15}

    def test_one_relay_on_at_a_time_one_with_a_time_goes_off_and_all_are_off_after_a_power_cut(self):
        for relays, fault in itertools.product((self.TWO, self.FOUR), ("", "lost")):
            with self.subTest(relays=relays, fault=fault):
                device = Interlocked("esphome", relays, fault)
                self.assertIsNone(device.problem())
                self.assertEqual(device.given, dict.fromkeys(relays, 0))
                on = device.device.on(0)
                self.assertEqual([seen for seen in on if seen][:len(relays)], [[n] for n in relays])

    def test_each_way_it_can_fail_does(self):
        for relays, (fault, said) in itertools.product((self.TWO, self.FOUR), (
                ("none", "it has no interlock"), ("together", "relays 1 and 2 were on together"),
                ("both", "relays 1 and 2 were on together"),
                ("dead", "relay 1 switched on, the relays on were then [[]]"),
                ("stays", "relay 2, set to go off after 2 s, was still on 10 s after that"),
                ("deaf", "relay 2 did not take 2 s"),
                ("back", "after a power cut the relays on were [[{last}]]"),
                ("back briefly", "after a power cut the relays on were [[{last}], []]"),
                ("lost by a cut", "after a power cut it has none"),
                ("no cut", "the device could not be switched off for a power cut"))):
            with self.subTest(fault, relays=relays):
                found = Interlocked("tasmota", relays, fault).problem()
                self.assertEqual(found, said.format(last=max(relays)))

    def test_each_firmware_says_whether_it_has_it_for_every_relay(self):
        tasmota = check.InterlockDevice("127.0.0.1:8081", "tasmota", lambda text: None, {}, list)
        for said, has in (({"Interlock": "ON", "Groups": "1,2,3,4"}, True), ({"Interlock": "OFF", "Groups": "1,2,3,4"}, False),
                          ({"Interlock": "ON", "Groups": "1,2 3,4"}, False), ({}, False)):
            tasmota.tasmota = lambda command, said=said: said
            self.assertIs(tasmota.interlocked([1, 2, 3, 4]), has, said)
        esphome = check.InterlockDevice("127.0.0.1:8081", "esphome", lambda text: None, {}, list)
        for said, has in ((True, True), (False, False), (None, False)):
            with mock.patch.object(check.esphome, "entity", return_value=said) as asked:
                self.assertIs(esphome.interlocked([1, 2]), has)
            asked.assert_called_once_with("127.0.0.1:8081", "switch", "Interlock")


class InchingCheckTests(unittest.TestCase):
    """Inching set in Sonoff's firmware, found on each firmware after it."""
    BOARDS = (({1: check.GOES_OFF}, {"1": 4}), ({1: check.GOES_OFF, 2: check.GOES_OFF}, {"1": 27, "2": 14}),
              ({1: check.GOES_OFF}, {"off": 19, "on": 22, "3": 4}))

    def test_each_relay_must_have_its_time_and_go_off_by_itself_and_is_left_with_none(self):
        for (given, pins), fault in itertools.product(self.BOARDS, ("", "lost", "late")):
            with self.subTest(pins=pins, fault=fault):
                device = GoesOff("esphome", given, pins, fault)
                self.assertIsNone(device.problem())
                self.assertEqual(set(device.given.values()), {0})

    def test_it_is_left_with_the_time_a_move_is_to_take(self):
        device = GoesOff("openbeken", *self.BOARDS[0])
        self.assertIsNone(device.problem(left=check.MOVED_INCHING))
        self.assertEqual(device.given, {1: check.MOVED_INCHING})
        self.assertLess(check.SHORT_INCHING, check.MOVED_INCHING)

    def test_only_its_time_is_read_where_another_run_follows(self):
        device = GoesOff("esphome", *self.BOARDS[0], fault="stays")
        self.assertIsNone(device.problem(timed=False))
        self.assertEqual((device.given, device.history), ({1: check.GOES_OFF}, [(1.0, 0)]))

    def test_each_way_it_can_fail_does(self):
        for (given, pins), (fault, said) in itertools.product(self.BOARDS, (
                ("stays", "relay 1, set to go off after 2 s, was still on 10 s after that"),
                ("at once", "relay 1, set to go off after 2 s, did after 0.20 s"),
                ("deaf", "relay 1 did not take 2 s"), ("keeps", "relay 1 did not take 0 s"),
                ("dead", "relay 1 did not come on"))):
            with self.subTest(fault, pins=pins):
                self.assertEqual(GoesOff("tasmota", given, pins, fault).problem(), said)

    def test_a_time_not_carried_across_fails_on_whichever_relay(self):
        self.assertEqual(GoesOff("esphome", {1: check.GOES_OFF, 2: 0}, {"1": 27, "2": 14}).problem(),
                         "relay 2 is to go off after 3599.5 s, and has no time set")
        self.assertEqual(GoesOff("tasmota", {1: check.GOES_OFF}, {"1": 4}).problem(3_599_000),
                         "relay 1 is to go off after 3599 s, and goes off after 3599.5 s")
        silent = GoesOff("tasmota", {1: 0}, {"1": 4})
        silent.device.has = lambda relay: None
        self.assertEqual(silent.problem(), "relay 1 is to go off after 3599.5 s, and the firmware did not say what it has")

    def test_each_firmware_is_asked_and_told_as_it_names_it(self):
        sent, answers = [], {"PulseTime2": {"Set": 3699, "Remaining": 0}, "PowerOnState": 3}
        tasmota = check.InchingDevice("127.0.0.1:8081", "tasmota", lambda text: None, {}, list)
        tasmota.tasmota = lambda command: sent.append(command) or {command: answers.get(command)}
        self.assertEqual(tasmota.has(2), check.inching.Inching(check.INCHING_LONGEST["tasmota"]))
        del sent[:]
        tasmota.give(2, check.SHORT_INCHING)
        tasmota.give(1, 0)
        tasmota.switch(2, True)
        self.assertEqual(sent, ["PulseTime2 20", "PulseTime1 0", "Power2 ON"])
        esphome = check.InchingDevice("127.0.0.1:8081", "esphome", lambda text: None, {}, list)
        with mock.patch.object(check.esphome, "_request") as asked:
            esphome.give(2, check.SHORT_INCHING)
            esphome.switch(1, True)
            esphome.switch(2, False)
        self.assertEqual([call.args[1] for call in asked.call_args_list],
                         ["/number/Relay%202%20inching/set?value=2", "/switch/Relay/turn_on",
                          "/switch/Relay%202/turn_off"])

    def test_openbeken_is_told_in_its_startup_command_and_restarted_to_run_it(self):
        startcmd, sent = [""], []
        device = check.InchingDevice("192.0.2.53", "openbeken", lambda text: None, {}, list)
        device.tasmota = lambda command: sent.append(command) or {}

        def command(host, text):
            sent.append((host, text))
            startcmd[0] = text.partition('"')[2][:-1]
            raise check.openbeken.CommandError("no answer") if len(sent) == 1 else TimeoutError   # taken all the same
        with mock.patch.object(check.openbeken, "command", side_effect=command), \
                mock.patch.object(check.openbeken, "info", side_effect=lambda host: {"startcmd": startcmd[0]}) as asked, \
                mock.patch.object(check.restart, "restart_openbeken", side_effect=lambda host: sent.append(host)):
            for width in (check.SHORT_INCHING, check.GOES_OFF, 0):
                device.give(1, width)
                self.assertEqual(device.has(1), check.inching.Inching(width))
                self.assertEqual(sent, [(device.address, f'StartupCommand "{startcmd[0]}"'), device.address])
                self.assertEqual(bool(startcmd[0]), bool(width))
                del sent[:]
            startcmd[0] = "backlog led_enableAll 1"   # none of the tool's: not taken for one, nor for none
            self.assertIsNone(device.has(1))
        asked.assert_called_with(device.address)
        device.switch(1, True)
        self.assertEqual(sent, ["Power1 ON"])

    def test_an_esphome_with_no_way_is_asked_its_time_alone(self):
        for way, wanted in ((True, None), (False, check.inching.Inching(2000))):
            device = check.InchingDevice("127.0.0.1:8081", "esphome", lambda text: None, {}, list, way)
            with mock.patch.object(check.esphome, "number", return_value=2.0), \
                    mock.patch.object(check.esphome, "entity", return_value=None):
                self.assertEqual(device.has(1), wanted)

    def test_it_is_set_as_each_kinds_sonoff_firmware_takes_it_in_a_time_all_of_them_do(self):
        one = {"pulse": "on", "width": check.GOES_OFF}
        for key, params in (("sonoff-s60", {"pulses": [{"outlet": 0, **one, "switch": "off"}]}),
                            ("sonoff-minir4", {"pulses": [{"outlet": 0, **one, "switch": "off"}]}),
                            ("sonoff-dualr3", {"pulses": [{"outlet": 0, **one}, {"outlet": 1, **one}]}),
                            ("sonoff-th-elite", {"pulseConfig": {"pulse": "on", "pulseWidth": check.GOES_OFF,
                                                                 "switch": "off"}})):
            with self.subTest(key):
                self.assertEqual(check.inching_params(kinds.find(key), check.GOES_OFF), params)
        # An ESP8266's: one relay's two alone, or the four-channel build's
        # whole list, with no way, a channel with no relay here off.
        four = [{"outlet": n, **one} for n in range(4)]
        off = [{"outlet": n, "pulse": "off", "width": 1000} for n in (2, 3)]
        for key, params in (("sonoff-s20", {"pulse": "on", "pulseWidth": check.GOES_OFF}),
                            ("sonoff-th16r2", {"pulse": "on", "pulseWidth": check.GOES_OFF}),
                            ("sonoff-powr2", {"pulse": "on", "pulseWidth": check.GOES_OFF}),
                            ("sonoff-4chr3", {"pulses": four}), ("sonoff-dualr2", {"pulses": four[:2] + off})):
            with self.subTest(key):
                self.assertEqual(check.inching_params(kinds.find(key), check.GOES_OFF), params)
        for name, form in check.inching.FORMS.items():
            with self.subTest(name):
                self.assertEqual(check.inching.understood(form, check.GOES_OFF).width, check.GOES_OFF)
        # An ESP8266's ESPHome keeps it whole.
        self.assertEqual(check.inching.ESPHOME_PACKED.given(check.GOES_OFF), check.GOES_OFF)
        self.assertEqual(check.inching.TASMOTA.given(check.GOES_OFF), check.INCHING_LONGEST["tasmota"])

    def test_what_runs_in_the_emulator_sets_them_by_the_checkout_it_is_told_is_there(self):
        with tempfile.TemporaryDirectory() as tmp:
            package = Path(tmp, "tools/ewelink")
            package.mkdir(parents=True)
            (package / "get_device_key.py").write_text(
                "import sys\nAPI = {'eu': 'https://stub'}\ndef login_session(*asked): return 'eu', {'at': 'token'}\n"
                "def api_json(url, *, timeout, headers, body):\n"
                "    print(url, body.decode(), file=sys.stderr)\n    return {'error': 0}\n", encoding="utf-8")
            ran = subprocess.run([sys.executable, "-c", check.SET_PARAMS, tmp, "1000abcdef", '{"lock": 1}'],
                                 capture_output=True, text=True, cwd=package, check=False)
        self.assertEqual((ran.returncode, ran.stdout), (0, "0\n"), ran.stderr)
        self.assertEqual(ran.stderr, 'https://stub/v2/device/thing/status '
                                     '{"type": 1, "id": "1000abcdef", "params": {"lock": 1}}\n')

    def test_it_is_asked_again_until_the_device_takes_it(self):
        dump = SimpleNamespace(mac="12:34:56:ab:cd:ef", deviceid="1000000000")
        for said, problem in ((["504", "", "0"], None), (["400"] * 999, "it was not taken (400)")):
            clock, answers = iter(range(0, 100000, 10)), iter(said)

            def run(command, answers=answers, **_):
                if command[0] == "docker":
                    self.assertEqual(command[2:4], ["-u", f"{os.getuid()}:{os.getgid()}"])
                    self.assertIn("OPENSSL_CONF=/stub-cloud/openssl.cnf", command)
                    self.assertEqual(command[-7:-4] + command[-3:-1],
                                     ["autoflash-emu-1", "python3", "-c", "/state/work", dump.deviceid])
                    self.assertEqual(json.loads(command[-1]), check.inching_params(kinds.SONOFF_S60, check.GOES_OFF))
                    return SimpleNamespace(returncode=0, stdout=next(answers))
                self.assertTrue(os.access(command[0], os.X_OK), command[0])
                return SimpleNamespace(returncode=0)
            with self.subTest(problem), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(check.subprocess, "run", side_effect=run), \
                    mock.patch.object(check.time, "sleep"), \
                    mock.patch.object(check.time, "monotonic", lambda clock=clock: next(clock)):
                log = Path(tmp) / "x/log"
                self.assertIsNone(check.on_sonoffs(1, dump.mac, log))
                params = check.inching_params(kinds.SONOFF_S60, check.GOES_OFF)
                self.assertEqual(check.params_in_app(1, dump.deviceid, log, params), problem)

    def test_an_emulator_that_does_not_start_is_said(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(check.subprocess, "run", return_value=SimpleNamespace(returncode=1)):
            log = Path(tmp) / "log"
            self.assertEqual(check.on_sonoffs(1, "12:34:56:ab:cd:ef", log), f"its emulator did not start ({log})")

    def test_params_after_one_not_taken_are_not_sent(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(check, "taken_in_app", side_effect=[None, "it was not taken (400)"]) as taken:
            self.assertEqual(check.params_in_app(1, "1000000000", Path(tmp) / "log", {"a": 1}, {"b": 1}, {"c": 1}),
                             "it was not taken (400)")
        self.assertEqual([call.args[4] for call in taken.call_args_list], [[{"a": 1}], [{"b": 1}]])


class MotorInAppTests(unittest.TestCase):
    """A Dual R3 in relay mode set to drive a motor in the app (motor_in_app),
    its firmware keeping `kept`, one after another as it is looked at."""

    def given(self, copy, *kept, wrong=None):
        from tools.autoflash import sonoff_kept
        from tools.espressif.emulator import fault_suite, public_dump
        asked, looks, clock = [], list(kept), itertools.count(0, 10)

        def params(_instance, _deviceid, _log, *each):
            asked.extend(each)
            return "it was not taken (400)" if wrong in each else None

        def on_board(command, **_):
            asked.append(command[-1])
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fault_suite, "EMU", Path(tmp)), \
                mock.patch.object(check, "params_in_app", side_effect=params), \
                mock.patch.object(check.subprocess, "run", side_effect=on_board), \
                mock.patch.object(sonoff_kept, "motor_in",
                                  side_effect=lambda _: looks.pop(0) if len(looks) > 1 else looks[0]), \
                mock.patch.object(check.time, "sleep"), mock.patch.object(check.time, "monotonic", lambda: next(clock)):
            Path(tmp, "state-1").mkdir()
            Path(tmp, "state-1/flash.bin").write_bytes(b"flash")
            found = check.motor_in_app(1, public_dump.recipe("sonoff-dualr3", copy), Path(tmp, "log"))
        return found, asked

    RELAYS = {"deviceMode": 1, "motorCalibrate": False, "motorSwMode": 2}
    CALIBRATED = {"deviceMode": 2, "motorCalibrate": True, "calibrate_time": 7000, "motorDriverReverse": True,
                  "motorSwMode": 3, "motorKeyReverse": True, "limitCurrent": 200}

    def test_a_calibrated_ones_travel_is_timed_on_the_emulated_motor_there_for_that_alone(self):
        found, asked = self.given("calibrated", self.RELAYS, self.CALIBRATED)
        # A second short, as its firmware times it: what it keeps is what is to be carried.
        self.assertEqual(found, (None, self.CALIBRATED))
        self.assertEqual(asked, [{"workMode": 2}, "echo 8 > /run/autoflash-emu/motor", {"calibration": 1},
                                 "rm -f /run/autoflash-emu/motor", {"outputReverse": 1}, {"motorSwMode": 3},
                                 {"motorSwReverse": 1}])

    def test_a_calibration_taken_and_not_done_is_told_again(self):
        # Its clock goes on by 10 s at each look, so these last past the first try's end.
        looks = [self.RELAYS] * (int(check.CALIBRATES_WITHIN / 10) + 2)
        found, asked = self.given("calibrated", *looks, self.CALIBRATED)
        self.assertEqual((found[0], asked.count({"calibration": 1})), (None, 2))

    def test_one_never_calibrated_is_given_the_rest(self):
        kept = {"deviceMode": 2, "motorSwMode": 1}
        self.assertEqual(self.given("one-button", self.RELAYS, kept),
                         ((None, kept), [{"workMode": 2}, {"motorSwMode": 1}]))
        self.assertEqual(self.given("motor", {"deviceMode": 2})[1], [{"workMode": 2}])

    def test_what_was_not_taken_not_calibrated_or_not_kept_is_a_failure(self):
        self.assertEqual(self.given("one-button", self.RELAYS, wrong={"motorSwMode": 1})[0],
                         ("it was not taken (400)", {}))
        (problem, kept), asked = self.given("calibrated", {**self.CALIBRATED, "motorCalibrate": False})
        self.assertIn("it did not calibrate its motor", problem)
        self.assertEqual((kept, asked[-1]), ({}, "rm -f /run/autoflash-emu/motor"))   # taken off all the same
        self.assertEqual(asked.count({"calibration": 1}), check.CALIBRATION_TRIES)
        (problem, _), _ = self.given("one-button", self.RELAYS)
        self.assertEqual(problem, f"it keeps {self.RELAYS}, not {{'deviceMode': 2, 'motorSwMode': 1}}")

    def test_every_motor_copys_settings_have_their_name_in_the_app(self):
        from tools.espressif.emulator import public_dump
        for copy in public_dump.MOTOR_COPIES["sonoff-dualr3"].values():
            self.assertLessEqual(set(json.loads(copy.settings)),
                                 {"init", "deviceMode", "motorCalibrate", "calibrate_time", *check.MOTOR_NAMES})


class PublicDumpInputsTests(unittest.TestCase):
    """A public dump's check presses the inputs of the firmware each way ends
    on, and looks for the inching set in Sonoff's on each firmware first."""

    def check(self, problem, key="sonoff-dualr3", app=None, looked=lambda firmware: None, motor="", read_out=None,
              after=None, backups=None):
        from tools.espressif.emulator import public_devices, public_dump
        runs, self.steps, backups = [], [], list(backups or [{"a/flash.bin": "as read out"}])

        def run(instance, saved, firmware, keep, log, kind, extra):
            runs.append((instance, firmware, keep, "--keep" in extra, "--fresh" in extra))
            self.steps.append((instance, firmware))
            return True, "Converted"

        def given(instance, _deviceid, _log, params):
            first = instance not in [step[0] for step in self.steps]
            self.steps.append((instance, params))
            return app if first else after

        def motor_given(instance, *_):
            self.steps.append((instance, "its motor"))
            return after, {"deviceMode": 2}
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(check, "LOGS", Path(tmp)), \
                mock.patch.object(public_dump, "make"), \
                mock.patch.object(public_dump, "recipe", return_value=SimpleNamespace(
                    mac="12:34:56:ab:cd:ef", deviceid="1000000000")), \
                mock.patch.object(public_devices, "run", side_effect=run), \
                mock.patch.object(public_devices, "read_out", side_effect=lambda instance, *_: self.steps.append(
                    (instance, "readout")) or read_out), \
                mock.patch.object(fault_verdicts, "backup_files",
                                  side_effect=lambda _: backups.pop(0) if len(backups) > 1 else backups[0]), \
                mock.patch.object(check, "on_sonoffs", return_value=None) as self.fresh, \
                mock.patch.object(check, "params_in_app", side_effect=given) as self.set, \
                mock.patch.object(check, "motor_in_app", side_effect=motor_given), \
                mock.patch.object(check, "inching_problem", side_effect=lambda *a: looked(a[2])) as self.looked, \
                mock.patch.object(check, "motor_problem", return_value=None), \
                mock.patch.object(check, "owner_rule_problem", return_value=None), \
                mock.patch.object(check, "espressif_inputs_problem", return_value=problem) as pressed, \
                mock.patch.object(check.emulator_stats, "send", return_value=""), \
                mock.patch.object(check, "power_cut") as self.cut, \
                mock.patch.object(check.subprocess, "run"), redirect_stdout(io.StringIO()) as out:
            code = check.check_public_dump(kinds.find(key), [1, 2], motor)
        return code, sorted(runs, key=str), sorted(call.args[1:] for call in pressed.call_args_list), out.getvalue()

    def test_each_way_ends_left_running_and_pressed(self):
        code, runs, pressed, said = self.check(None)
        self.assertEqual(code, 0)
        self.assertEqual(runs, [(1, "esphome", None, True, False), (1, "tasmota", None, True, False),
                                (2, "esphome", None, True, False), (2, "tasmota", None, True, False)])
        self.assertEqual(sorted(call.args for call in self.cut.call_args_list), [(1,), (2,)])
        self.assertEqual(pressed, [(1, "esphome"), (2, "tasmota")])
        self.assertIn("PASS  sonoff-dualr3 on tasmota follows its button and wall switches: each press and each "
                      "change switched its relay", said)

    def test_a_firmware_that_does_not_follow_them_fails(self):
        code, _, _, said = self.check("relay 2 stayed off with wall switch 2 closed (GPIO33)")
        self.assertEqual(code, 2)
        self.assertIn("FAIL  sonoff-dualr3 on esphome follows its button and wall switches: relay 2 stayed off", said)

    def test_inching_set_in_sonoffs_is_looked_for_on_each_firmware_and_timed_on_each_ways_last(self):
        code, _, _, said = self.check(None)
        self.assertEqual((code, self.fresh.call_count), (0, 2))
        # What ESPHome has after Tasmota is Tasmota's.
        self.assertEqual(sorted(call.args[1:5] for call in self.looked.call_args_list),
                         [(1, "esphome", 3_599_000, True), (1, "tasmota", 3_599_000, False),
                          (2, "esphome", 3_599_500, False), (2, "tasmota", 3_599_000, True)])
        self.assertIn("PASS  sonoff-dualr3 on esphome has its inching: off after 3599.5 s, after a power cut", said)

    def test_inching_wrong_on_a_firmware_or_not_taken_by_sonoffs_ends_the_way(self):
        code, runs, pressed, said = self.check(None, looked=lambda firmware: "none" if firmware == "tasmota" else None)
        self.assertEqual((code, len(runs), pressed), (2, 3, []))
        self.assertIn("FAIL  sonoff-dualr3 on tasmota has its inching: none", said)
        code, runs, _, said = self.check(None, app="it was not taken (504)")
        self.assertEqual((code, runs), (2, []))
        self.assertIn("FAIL  sonoff-dualr3 on Sonoff's given inching: it was not taken (504)", said)

    def way(self, instance=1):
        """What the way on emulator `instance` did, in order."""
        return [step for at, step in self.steps if at == instance]

    def test_the_way_read_out_first_has_another_setting_then_than_the_one_its_conversion_must_carry(self):
        kind = kinds.find("sonoff-dualr3")
        before, after = (check.inching_params(kind, width) for width in (check.BEFORE_READOUT, check.GOES_OFF))
        self.assertNotEqual(before, after)
        code, runs, _, said = self.check(None)
        self.assertEqual((code, self.way()), (0, [before, "readout", after, "tasmota", "esphome"]))
        self.assertEqual(self.way(2), [after, "esphome", "tasmota"])
        self.assertFalse([run for run in runs if run[4]], "a run started the device afresh, its setting gone")
        for line in ("on Sonoff's read out", "on Sonoff's then given another inching"):
            self.assertIn(f"PASS  sonoff-dualr3 {line}\n", said)
        self.assertIn("PASS  sonoff-dualr3: its Sonoff backup is as the readout left it\n", said)
        # A motor copy is read out as relays, then given its motor.
        code, _, _, said = self.check(None, motor="motor")
        self.assertEqual((code, self.way()), (0, [check.RELAYS_PARAMS, "readout", "its motor", "tasmota", "esphome"]))
        self.assertIn("PASS  sonoff-dualr3 on Sonoff's then given a motor, {'deviceMode': 2}\n", said)

    def test_a_readout_or_a_setting_after_it_that_failed_ends_the_way(self):
        after = check.inching_params(kinds.find("sonoff-dualr3"), check.GOES_OFF)
        for wrong, last, line in (
                ({"read_out": "it ended with exit status 1"}, "readout", "read out: it ended with exit status 1"),
                ({"backups": ({},)}, "readout", "read out: no Sonoff backup was kept"),
                ({"after": "it was not taken (400)"}, after, "then given another inching: it was not taken (400)")):
            with self.subTest(line):
                code, _, _, said = self.check(None, **wrong)
                self.assertEqual((code, self.way()[-1]), (1, last))
                self.assertIn(f"FAIL  sonoff-dualr3 on Sonoff's {line}\n", said)

    def test_a_backup_changed_after_the_readout_fails_the_way_at_its_end(self):
        code, runs, _, said = self.check(None, backups=({"a/flash.bin": "as read out"}, {"a/flash.bin": "other"}))
        self.assertEqual((code, len(runs)), (1, 4))
        self.assertIn("FAIL  sonoff-dualr3: its Sonoff backup is not as it was taken: flash.bin\n", said)

    def test_a_device_that_drives_a_motor_or_whose_firmware_keeps_none_is_given_no_inching(self):
        for key, motor in (("sonoff-dualr3", "motor"), ("sonoff-m5-1c", "")):
            with self.subTest(key):
                code, runs, _, _ = self.check(None, key, motor=motor)
                self.assertEqual((code, self.set.call_count, self.looked.call_count), (0, 1 if motor else 0, 0))
                if not motor:   # nothing to carry, so nothing to read out first for
                    self.assertEqual((self.way(), self.way(2)), (["tasmota", "esphome"], ["esphome", "tasmota"]))
                kept = {(1, "tasmota"): f"check-{key}-1-tasmota", (1, "esphome"): f"check-{key}-1-esphome",
                        (2, "tasmota"): f"check-{key}-2-tasmota", (2, "esphome"): f"check-{key}-2-esphome"}
                self.assertEqual([run[2] for run in runs], [kept[run[:2]] if motor else None for run in runs])
                self.assertEqual([run[:2] for run in runs if run[4]],
                                 [(2, "esphome")] if motor else [(1, "tasmota"), (2, "esphome")])


class SwitchedMotor:
    """A firmware's motor as its wall switches S1 (GPIO32) and S2 (GPIO33)
    move it, in `mode`, one of Sonoff's (motor_setup.SWITCH_MODES), S1
    opening unless `swapped`, as Sonoff's firmware was seen to; a push-button
    acting as it is pressed where `on_press`, and never stopped where
    `latched`. Its button (GPIO0) starts it the other way from the last and
    stops it, or, `one_way`, opens it whatever it does but open."""

    def __init__(self, mode, swapped=False, on_press=False, latched=False, button=True, one_way=False):
        self.one_way = one_way
        self.mode, self.swapped, self.on_press, self.latched, self.button = mode, swapped, on_press, latched, button
        self.moving, self.last, self.held = None, "close", set()

    def react(self, pin, held):
        (self.held.add if held else self.held.discard)(pin)
        if pin == 0:
            if held and self.button and self.moving and not (self.one_way and self.moving == "close"):
                self.moving = None
            elif held and self.button:
                self.moving = "close" if self.last == "open" and not self.one_way else "open"
            self.last = self.moving or self.last
            return None
        opener = 33 if self.swapped else 32
        if self.mode == check.motor_setup.HOLD_TO_RUN:
            opening, closing = opener in self.held, (65 - opener) in self.held
            self.moving = None if opening == closing else "open" if opening else "close"
        elif held != self.on_press:
            return None
        elif self.moving:
            self.moving = self.moving if self.latched else None
        elif self.mode == check.motor_setup.PUSH_BUTTONS:
            self.moving = "open" if pin == opener else "close"
        else:
            self.moving = "open" if self.last == "close" else "close"
        self.last = self.moving or self.last
        return None


class MotorInputsTests(unittest.TestCase):
    """A motor's wall switches and button, as MotorDevice.inputs_problem moves
    it: a firmware that moves the motor as `motor` (a SwitchedMotor) does,
    each way driving the outputs `drives` gives."""

    OUTPUTS = {"open": (True, False), "close": (False, True)}
    PUSH, HOLD, ONE = check.motor_setup.PUSH_BUTTONS, check.motor_setup.HOLD_TO_RUN, check.motor_setup.ONE_BUTTON

    def problem(self, motor, drives=None, wanted=check.motor_setup.DEFAULT, firmware="esphome", board=None, state=None):
        device = check.MotorDevice("127.0.0.1:8081", firmware)
        drives = drives or self.OUTPUTS
        device.moving = lambda: motor.moving
        device.driving = lambda way: drives[way] if motor.moving == way else f"the motor did not start to {way}"
        device.settled = lambda: (False, False) if motor.moving is None else drives[motor.moving]
        device.tasmota = lambda command: {"StatusSTS": state} if command == "Status 11" and state else {}
        board = board or Board(motor.react)
        with mock.patch.object(check.time, "sleep"), mock.patch.object(check, "STARTS_WITHIN", 0):
            return device.inputs_problem(board.buttons, {"buttons": (0,), "switches": (32, 33)}, wanted)

    def setup(self, mode, swapped=False, reversed=False):
        return dataclasses.replace(check.motor_setup.DEFAULT, switches=mode, swapped=swapped, reversed=reversed)

    def test_each_mode_its_switches_move_it_and_the_button_moves_and_stops_it(self):
        for mode in check.motor_setup.SWITCH_MODES:
            for firmware in ("esphome", "tasmota"):
                for swapped in (False, True):
                    with self.subTest(mode=mode, firmware=firmware, swapped=swapped):
                        self.assertIsNone(self.problem(SwitchedMotor(mode, swapped),
                                                       wanted=self.setup(mode, swapped), firmware=firmware))

    def test_switches_swapped_or_not_as_wanted_fail(self):
        for mode in (self.PUSH, self.HOLD):
            with self.subTest(mode):
                self.assertIn("to open: the motor did not start to open",
                              self.problem(SwitchedMotor(mode, swapped=True), wanted=self.setup(mode)))
                self.assertIn("S2 (GPIO33)",
                              self.problem(SwitchedMotor(mode), wanted=self.setup(mode, swapped=True)))

    def test_a_reversed_motors_esphome_opens_with_output_2(self):
        reversed_motor = self.setup(self.HOLD, reversed=True)
        self.assertIsNone(self.problem(SwitchedMotor(self.HOLD), drives={"open": (False, True), "close": (True, False)},
                                       wanted=reversed_motor))
        self.assertIn("S1 (GPIO32) held to open", self.problem(SwitchedMotor(self.HOLD), wanted=reversed_motor))

    def test_push_buttons_acting_as_they_are_pressed_fail(self):
        self.assertEqual(self.problem(SwitchedMotor(self.PUSH, on_press=True), wanted=self.setup(self.PUSH)),
                         "S1 (GPIO32) pressed: the motor started to open while it was held, not as it was let go")

    def test_hold_to_run_where_push_buttons_are_wanted_fails(self):
        self.assertIn("S1 (GPIO32) pressed", self.problem(SwitchedMotor(self.HOLD), wanted=self.setup(self.PUSH)))

    def test_push_buttons_where_hold_to_run_is_wanted_fail(self):
        self.assertEqual(self.problem(SwitchedMotor(self.PUSH), wanted=self.setup(self.HOLD)),
                         "S1 (GPIO32) held to open: the motor did not start to open")

    def test_a_switch_that_does_not_stop_it_fails(self):
        self.assertEqual(self.problem(SwitchedMotor(self.PUSH, latched=True), wanted=self.setup(self.PUSH)),
                         "S2 (GPIO33) pressed: the motor did not stop")

    def test_one_push_button_that_does_not_go_the_other_way_fails(self):
        self.assertEqual(self.problem(SwitchedMotor(self.PUSH), wanted=self.setup(self.ONE)),
                         "S1 (GPIO32) pressed: the motor started to open again, not the other way")

    def test_a_button_that_does_nothing_fails(self):
        self.assertEqual(self.problem(SwitchedMotor(self.PUSH, button=False), wanted=self.setup(self.PUSH)),
                         "its button (GPIO0) pressed: the motor did not start")

    def test_a_button_that_only_opens_fails(self):
        # As it switched Tasmota's relay 1, which turned a closing motor round.
        self.assertEqual(self.problem(SwitchedMotor(self.PUSH, one_way=True), wanted=self.setup(self.PUSH)),
                         "its button pressed a third time: the motor started to open again, not the other way")

    def test_its_button_is_held_as_long_as_its_firmware_needs(self):
        # Seen: the POWCT's Tasmota missed every 0.1 s press (HELD).
        for firmware in ("tasmota", "esphome"):
            with self.subTest(firmware):
                motor, held = SwitchedMotor(self.PUSH), []
                board = Board(motor.react)
                press = board.buttons.press
                board.buttons.press = lambda pin, seconds=check.emulator_buttons.PRESS: \
                    held.append(seconds) or press(pin, seconds)
                self.assertIsNone(self.problem(motor, wanted=self.setup(self.PUSH), firmware=firmware, board=board))
                self.assertEqual(held, [check.HELD.get(firmware, check.emulator_buttons.PRESS)] * 4)

    def test_a_press_tasmota_missed_says_how_long_its_loops_take(self):
        found = self.problem(SwitchedMotor(self.PUSH, button=False), wanted=self.setup(self.PUSH), firmware="tasmota",
                             state={"Sleep": 50, "LoadAvg": 240})
        self.assertEqual(found, "its button (GPIO0) pressed: the motor did not start "
                                "(Tasmota's LoadAvg 240: loops of about 120 ms)")

    def test_they_are_pressed_once_the_motor_checks_have_passed(self):
        # The travel the motor checks set first, for their reads while it moves.
        order = []
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(check.subprocess, "run"), \
                mock.patch.object(check.MotorDevice, "answers", return_value=True), \
                mock.patch.object(check.MotorDevice, "problem", side_effect=lambda *_: order.append("motor")), \
                mock.patch.object(check.MotorDevice, "inputs_problem",
                                  side_effect=lambda *_: order.append("inputs") or "stayed off"):
            found = check.motor_problem(1, "kept", "esphome", (), Path(tmp) / "motor.log",
                                        pins={"buttons": (0,), "switches": (32, 33)})
        self.assertEqual((order, found), (["motor", "inputs"], "stayed off"))

    def test_the_owners_rule_must_be_left_as_given_and_running(self):
        setup = check.motor_setup
        wanted = setup.Setup(7.0, 7.0, False, setup.ONE_BUTTON, False)
        theirs = {"State": "ON", "Once": "OFF", "StopOnError": "OFF", "Rules": check.OWNER_RULE}
        ours = {"State": "ON", "Once": "OFF", "StopOnError": "OFF", "Rules": setup.TASMOTA_SWITCHES[setup.ONE_BUTTON][1]}
        # Rule1 as it is given, a request lost first, then after the run.
        for rule1, var1, problem in (([ours, theirs, theirs], "1", None),
                                     ([theirs, ours], "1", "the owner's rule in Rule1 is now"),
                                     ([theirs, dict(theirs, State="OFF")], "1", "the owner's rule in Rule1 is now"),
                                     ([theirs, theirs], "", "the owner's rule did not run"),
                                     ([ours] * 1000, "1", "did not take the owner's rule")):
            with self.subTest(problem=problem, given=rule1[:3]), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(check.time, "monotonic", ticking()), \
                    mock.patch.object(check.subprocess, "run"), mock.patch.object(check, "keep_as"), \
                    mock.patch.object(check.time, "sleep"), \
                    mock.patch.object(check.MotorDevice, "answers", return_value=True), \
                    mock.patch.object(check.MotorDevice, "until_set", return_value=wanted), \
                    mock.patch.object(check.MotorDevice, "set_travel", return_value=None), \
                    mock.patch.object(check.MotorDevice, "inputs_problem", return_value=None), \
                    mock.patch.object(check.MotorDevice, "settings",
                                      side_effect=[{"Rule1": rule, "Rule2": ours, "Rule3": {"Rules": ""}}
                                                   for rule in rule1]), \
                    mock.patch.object(check.MotorDevice, "tasmota", return_value={"Var1": var1}), \
                    mock.patch("tools.espressif.emulator.board.buttons"):
                found = check.owner_rule_problem(1, "kept", (), Path(tmp) / "owner.log", wanted,
                                                 {"buttons": (0,), "switches": (32, 33)})
                if problem is None:
                    self.assertIsNone(found)
                else:
                    self.assertIn(problem, found)


class KeepAsTests(unittest.TestCase):
    def keep(self, answers):
        """The device kept, its status answered from `answers`: what was done, in turn."""
        done, answers = [], iter(answers)

        def run(command, **_):
            done.append(command[-1])
            return mock.Mock(stdout=f"Power:    {next(answers)}\nIts own network: (none)\n"
                             if command[-1] == "status" else "Device switched off.\n")
        with mock.patch.object(check.subprocess, "run", side_effect=run), \
                mock.patch.object(check.time, "sleep"), mock.patch.object(check.time, "monotonic", ticking()), \
                mock.patch.object(check.shutil, "copyfile", side_effect=lambda *_: done.append("copied")):
            try:
                check.keep_as(1, "kept")
            except RuntimeError as exc:
                done.append(str(exc))
        return done

    def test_the_flash_is_copied_only_once_qemu_is_gone(self):
        # Told to end, it may still be writing it.
        self.assertEqual(self.keep(["on", "on", "off"]), ["off", "status", "status", "status", "copied"])

    def test_one_that_stays_on_is_not_copied(self):
        done = self.keep(itertools.repeat("on"))
        self.assertIn("still on", done[-1])
        self.assertNotIn("copied", done)


class SideBySideTests(unittest.TestCase):
    def test_a_job_that_raises_has_failed_and_says_why(self):
        import io
        from contextlib import redirect_stdout
        from tools.espressif.emulator import public_devices

        def broken():
            raise RuntimeError("the emulator did not start")
        with redirect_stdout(io.StringIO()) as out:
            self.assertEqual(public_devices.side_by_side([lambda: 0, broken]), [0, 1])
        self.assertIn("the emulator did not start", out.getvalue())


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.workflow = (ROOT / ".github/workflows/emulator-check.yml").read_text(encoding="utf-8")

    def test_the_required_check_keeps_its_name(self):
        from tools.repo import github_settings
        self.assertIn("emulator", github_settings.REQUIRED_CHECKS)
        self.assertRegex(self.workflow, r"(?m)^  emulator:$")

    def test_only_a_run_on_main_is_given_the_emulator_stats_token(self):
        from tools.repo import emulator_stats
        for name in (emulator_stats.CLIENT_ID, emulator_stats.CLIENT_SECRET):
            uses = re.findall(rf"{name}: (.*)", self.workflow)
            self.assertEqual(uses, [f"${{{{ github.event_name != 'pull_request' && github.ref == 'refs/heads/main' "
                                    f"&& secrets.{name} || '' }}}}"], name)

    def test_each_device_has_its_own_job(self):
        self.assertIn("emulator_check.py list", self.workflow)
        self.assertIn('emulator_check.py "$DEVICE"', self.workflow)

    def test_every_familys_runs_are_kept_for_reading(self):
        # Each family's emulator keeps a device's computer's runs under its own state folders.
        from tools.beken.emulator import folders as beken_folders
        beken = beken_folders.state(1).parent.relative_to(ROOT).as_posix()
        for family in ("captures/emulation", beken):
            with self.subTest(family):
                self.assertIn(f"            {family}/state-*/work/captures/devices/*/runs/*/run.log\n", self.workflow)

    def test_a_release_checks_every_device(self):
        self.assertIn("every_device", self.workflow)


def ticking(step=1.0):
    """A clock for time.monotonic that moves on `step` seconds each time it is read."""
    now = [0.0]

    def tick():
        now[0] += step
        return now[0]
    return tick


class SettingTests(unittest.TestCase):
    """What a converted device says it has of the setting last made in Sonoff's
    firmware (setting_problem), as the fault suites ask it."""

    def said(self, firmware, has, answers=True):
        asked = []

        def esphome(address, relay, way):
            asked.append((address, relay, way))
            return check.inching.Inching(has)
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(check.InchingDevice, "answers", return_value=answers), \
                mock.patch.object(check.inching, "esphome_inching", side_effect=esphome), \
                mock.patch.object(check.inching, "tasmota_running", return_value=check.inching.Inching(has)), \
                mock.patch.object(check, "SHOWS_WITHIN", 0):
            problem = check.setting_problem(kinds.SONOFF_S60, "127.0.0.1:8081", firmware, Path(tmp, "settings.log"))
        return problem, asked

    def test_the_time_last_set_is_right_as_long_as_the_firmware_can_have_it(self):
        self.assertEqual(self.said("esphome", check.GOES_OFF), (None, [("127.0.0.1:8081", 1, True)]))
        self.assertIsNone(self.said("tasmota", check.INCHING_LONGEST["tasmota"])[0])

    def test_the_backups_none_or_a_silent_device_is_not(self):
        for has, why in ((check.MOVED_INCHING, "goes off after 2700 s"), (0, "has no time set")):
            self.assertIn(why, self.said("esphome", has)[0])
        self.assertEqual(self.said("esphome", check.GOES_OFF, answers=False), ("the device did not answer", []))

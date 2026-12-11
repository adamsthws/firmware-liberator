"""The attended suite's ESP8266 engine
(tools/espressif/emulator/esp8266/attended_engine.py): an S20's device built
fresh and offered its release before it starts, its saved starts and the one
without a backup, waited for on its firmware, the suite's one chip, and its
`prep`. The shared engine's own: tests/repo/test_attended_bekensim.py."""
import io
import itertools
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import records
from tools.autoflash.device import DeviceError, NeedsPassword
from tools.espressif.emulator.esp8266 import attended_engine as engine
from tools.espressif.emulator.esp8266 import check, fault_suite as suite
from tools.repo import attended_bekensim, attended_common


class EngineTestCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.did = []
        self.failing = ()   # the script's commands that fail
        state = self.tmp / "state-61"

        def call(command, **how):
            self.did.append((command[3:], how["env"]))
            return 1 if command[3] in self.failing else 0
        patches = [
            mock.patch.object(engine.ENGINE, "state", return_value=state),
            mock.patch.object(attended_bekensim.subprocess, "call", side_effect=call),
            mock.patch.object(check, "offer", side_effect=lambda at, release: self.did.append(("offer", at))),
            mock.patch.object(attended_common, "stop", side_effect=lambda *names: self.did.append(("stop", names))),
            mock.patch.object(attended_common, "run_logged", return_value=(0, "")),
        ]
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        self.state = state

    def run_it(self, scenario, up=True):
        with mock.patch.object(engine.ENGINE, "up", return_value=up) as waited:
            engine.run(61, {"answers": [], **scenario}, self.tmp, None, {"FROM_THE_RUN": "yes"})
        return waited


class FreshTests(EngineTestCase):
    def test_its_flash_is_built_and_its_release_offered_before_the_device_starts(self):
        self.state.mkdir()
        (self.state / "left-over").write_text("x", encoding="utf-8")
        waited = self.run_it({"start": "fresh"})
        commands = [step[0] for step in self.did if isinstance(step[0], list)]
        self.assertEqual(self.did[0][0], "stop", "the last scenario's device stopped first")
        self.assertEqual(commands[:2], [["flash"], ["device"]])
        self.assertEqual([step[0] for step in self.did].index("offer"), 2, "offered between the build and the start")
        self.assertFalse((self.state / "left-over").exists())
        waited.assert_called_once()

    def test_unprobed_is_built_as_the_fault_suite_builds_it(self):
        self.run_it({"start": "unprobed"})
        self.assertEqual(self.did[1][0], ["flash", *suite.FRESH["unprobed"]])

    def test_an_earlier_app_is_built_in_as_the_fault_suite_and_the_check_build_it(self):
        with mock.patch.dict(os.environ, {check.STOCK_APP_SETTING: "/apps/earlier.bin"}):
            self.run_it({"start": "fresh"})
        self.assertEqual(self.did[1][0], ["flash", "--app", "/apps/earlier.bin"])

    def test_a_build_that_failed_starts_no_device_and_is_the_harnesss(self):
        # Its flash would be the last one built for the instance: another scenario's, or another start's.
        self.failing = ("flash",)
        waited = self.run_it({"start": "fresh"})
        self.assertEqual([step[0] for step in self.did if isinstance(step[0], list)], [["flash"]])
        self.assertNotIn("offer", [step[0] for step in self.did])
        waited.assert_not_called()
        attended_common.run_logged.assert_not_called()

    def test_a_device_that_failed_to_start_afresh_is_the_harnesss_and_no_run_is_made(self):
        # As the Beken engine's fresh start: the same failure, the same exit (125), on either engine.
        self.failing = ("device",)
        with mock.patch.object(engine.ENGINE, "up", return_value=True) as waited:
            result = engine.run(61, {"answers": [], "start": "fresh"}, self.tmp, None, {})
        self.assertEqual(result, (125, None))
        self.assertEqual([step[0] for step in self.did if isinstance(step[0], list)], [["flash"], ["device"]])
        waited.assert_not_called()
        attended_common.run_logged.assert_not_called()
        self.assertIn("stop", [step[0] for step in self.did][2:], "the device stopped after")

    def test_a_device_that_never_came_online_is_the_harnesss_and_no_run_is_made(self):
        # esp8266-emu.sh device returns as its container starts: up() alone says the S20 came online.
        for start in ("fresh", "tasmota"):
            with self.subTest(start), mock.patch.object(engine.ENGINE, "place"), \
                    mock.patch.object(engine.ENGINE, "up", return_value=False):
                self.did.clear()
                result = engine.run(61, {"answers": [], "start": start, "again": {"answers": []}}, self.tmp, None, {})
                self.assertEqual(result, (125, None))
                attended_common.run_logged.assert_not_called()
                self.assertEqual(self.did[-1][0], "stop", "the device stopped after")

    def test_every_start_and_run_is_on_the_suites_one_chip_and_device(self):
        self.run_it({"start": "fresh"})
        for command, env in [step for step in self.did if isinstance(step[0], list)]:
            with self.subTest(command=command):
                self.assertEqual(env[suite.CHIP_SETTING], str(suite.CHIP))
                self.assertEqual(env[suite.DEVICE_SETTING], suite.STATS_DEVICE.key)
                self.assertEqual(env["FROM_THE_RUN"], "yes")
        run_env = attended_common.run_logged.call_args.args[2]
        self.assertEqual(run_env[suite.CHIP_SETTING], str(suite.CHIP))


class SavedTests(EngineTestCase):
    def saved(self, with_backup=True):
        saved = self.tmp / "saved/tasmota@sonoff-s20-cdef"
        device = saved / "work/captures/devices/12-34-56-ab-cd-ef"
        device.mkdir(parents=True)
        (device / "device.json").write_text("{}", encoding="utf-8")
        if with_backup:
            (device / records.BACKUP).mkdir()
            (device / records.BACKUP / "flash.bin").write_bytes(b"backup")
        (saved / "flash.bin").write_bytes(b"tasmota")
        return mock.patch.object(suite, "saved", return_value=saved)

    def test_tasmota_nobackup_is_the_saved_tasmota_without_its_backup(self):
        with self.saved():
            self.run_it({"start": engine.NO_BACKUP})
        device = self.state / "work/captures/devices/12-34-56-ab-cd-ef"
        self.assertTrue((device / "device.json").exists())
        self.assertFalse((device / records.BACKUP).exists())
        self.assertEqual((self.state / "flash.bin").read_bytes(), b"tasmota")
        saved = self.tmp / "saved/tasmota@sonoff-s20-cdef/work/captures/devices/12-34-56-ab-cd-ef"
        self.assertTrue((saved / records.BACKUP / "flash.bin").exists(), "the saved start is left as it was")

    def test_one_with_no_backup_to_leave_out_is_refused(self):
        with self.saved(with_backup=False), self.assertRaisesRegex(ValueError, "no backup to leave out"):
            self.run_it({"start": engine.NO_BACKUP})

    def test_a_saved_start_is_copied_as_it_is(self):
        with self.saved():
            self.run_it({"start": "tasmota"})
        self.assertTrue((self.state / f"work/captures/devices/12-34-56-ab-cd-ef/{records.BACKUP}").exists())
        self.assertEqual([step[0] for step in self.did if isinstance(step[0], list)][0], ["device"])


class UpTests(unittest.TestCase):
    def test_it_is_waited_for_on_the_firmware_its_start_runs(self):
        for start, firmware in (("fresh", "sonoff"), ("unprobed", "sonoff"), ("tasmota", "tasmota"),
                                ("esphome", "esphome"), (engine.NO_BACKUP, "tasmota")):
            with self.subTest(start=start), mock.patch.object(suite.Instance, "ready", return_value=False) as ready:
                self.assertFalse(engine.ENGINE.up(61, {"start": start}))
                ready.assert_called_once_with(firmware)


class PrepTests(unittest.TestCase):
    def prepare(self, said, wait=60):
        log = io.StringIO()
        with mock.patch.object(suite.Instance, "lease",
                                  side_effect=itertools.chain([None], itertools.repeat("198.18.62.57"))), \
                mock.patch.object(engine.Device, "command", side_effect=said) as command, \
                mock.patch.object(engine.time, "sleep"):
            done = engine.prepare(61, {"prep": [["tasmota password", "made-up-pw-1"]]}, log, wait=wait)
        return done, log.getvalue(), command

    def test_tasmotas_web_password_is_set_then_seen_asked_for(self):
        done, log, command = self.prepare([{}, NeedsPassword("198.18.62.57", False)])
        self.assertTrue(done)
        self.assertIn("at None: no answer (no lease yet)", log)
        self.assertIn("set, restarting", log)
        self.assertIn("refused for want of it", log)
        self.assertEqual(command.call_args_list[0].args, ("Backlog WebPassword made-up-pw-1; Restart 1",))

    def test_one_never_seen_refusing_is_a_prep_not_done(self):
        done, log, _ = self.prepare(DeviceError("no answer"), wait=0.05)
        self.assertFalse(done)
        self.assertIn("no answer", log)

    def test_no_other_prep_is_done(self):
        with self.assertRaisesRegex(ValueError, "no such prep on an S20: convert"):
            engine.prepare(61, {"prep": [["convert", "tasmota"]]}, io.StringIO())


class WhatItIsTests(unittest.TestCase):
    def test_its_device_and_scenarios_are_the_s20s(self):
        self.assertIs(engine.device(None), suite.STATS_DEVICE)
        self.assertEqual(engine.state(61), check.EMU / "state-61")
        self.assertEqual(engine.SCENARIOS.parent, Path(suite.__file__).parent)
        # The fault suite's starts on the installer where a stopped run left it
        # are its write cuts' alone: no attended situation begins there.
        self.assertEqual(set(engine.RUNS), {*engine.FRESH, *suite.STARTS} - {"tasmota2", *suite.STOPPED}
                         | {engine.NO_BACKUP})
        self.assertLessEqual(set(engine.FRESH.values()), set(suite.FRESH))


if __name__ == "__main__":
    unittest.main()

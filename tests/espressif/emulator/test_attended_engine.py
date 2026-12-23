"""The attended suite's Espressif engine
(tools/espressif/emulator/attended_engine.py): an S60's scenario's run started
as it says, and what `prep` does to the device first. The harness's own:
tests/repo/test_attended_suite.py."""
import io
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.espressif.emulator import attended_engine as engine
from tools.repo import attended_common


class RunTests(unittest.TestCase):
    def test_a_readout_scenario_runs_a_readout(self):
        command = engine.wrapper(61, {"command": "readout"}, "--", "--new", mac="12:34:56:ab:cd:ef")
        self.assertIn("--readout", command[:command.index("--")])
        self.assertNotIn("--readout", engine.wrapper(61, {}, mac="12:34:56:ab:cd:ef"))

    def test_a_readout_where_the_api_is_down_starts_no_api(self):
        command = engine.wrapper(61, {"command": "readout", "api_down": True}, "--", "--new", mac="12:34:56:ab:cd:ef")
        self.assertIn("--no-api", command[:command.index("--")])
        self.assertNotIn("--no-api", engine.wrapper(61, {"command": "readout"}, mac="12:34:56:ab:cd:ef"))


class PrepTests(unittest.TestCase):
    def test_the_run_quit_for_prep_answers_the_question_it_ends_with(self):
        # Seen: it waited at the email question as it ended, eight minutes,
        # until its --timeout, before every scenario with a prep.
        asked = "Get an email as more devices are supported? [Y/n] (q to quit): "
        self.assertTrue(any(re.search(answer["when"], asked) for answer in engine.QUIT_FIRST))

    def test_a_partition_wizard_on_no_tasmota_layout_fails_the_prep_as_any_other(self):
        # Seen by review: its ValueError went up and ended the whole suite.
        # Seen: its stop not stood in for, the test stopped a real emulator 81 running beside it.
        with tempfile.TemporaryDirectory() as folder, \
                mock.patch.object(engine.subprocess, "call", return_value=0), \
                mock.patch.object(attended_common, "docker"), \
                mock.patch.object(engine.emulator_harness, "stop") as stopped, \
                mock.patch.object(engine, "state", return_value=Path(folder)), \
                mock.patch.object(engine.partition_wizard, "apply",
                                  side_effect=ValueError("the device is not on a Tasmota layout")):
            log = io.StringIO()
            done = engine.prepare(81, {"prep": [["partition wizard", 64]]}, Path(folder), log, "12:34:56:ab:cd:ef")
        self.assertIsNone(done)
        stopped.assert_called_once_with("autoflash-emu-81")
        self.assertIn("PREP partition wizard: the device is not on a Tasmota layout", log.getvalue())


class LockedBuildTests(unittest.TestCase):
    def built_from(self, variant):
        """What the build of the locked ESPHome reads (build_locked): its
        config and every file that includes, as the build names them."""
        from tools.autoflash import imprint
        from tools.repo import update_firmware
        read = []

        def build(_, config_path, version, workdir, beside=None):
            folder = beside or config_path.parent
            text = config_path.read_text(encoding="utf-8")
            read.append(text)
            read.extend((folder / name).read_text(encoding="utf-8") for name in update_firmware.included(text))
            return b"app", b"bootloader"
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(attended_common, "RESULTS", Path(directory)), \
                mock.patch.object(update_firmware, "build", side_effect=build), \
                mock.patch.object(imprint, "imprint", side_effect=lambda app, *_: app):
            built = engine.build_locked(variant)
            self.assertEqual(built.read_bytes(), b"app")
        return "\n".join(read)

    def test_the_locked_esphome_is_built_with_its_login_key_and_encrypted_updates(self):
        # Seen: its page answered 200, not 401, the web login and the
        # updates' encryption having moved to devices/shared-esphome/, where
        # the build's edits of the device's config alone never reached.
        login, key = "username: admin\n    password: test-login-1", engine.LOCKED_KEY
        for variant, encrypted in (("login", False), ("login and updates", True)):
            with self.subTest(variant=variant):
                read = self.built_from(variant)
                self.assertIn(login, read)
                self.assertIn(f'encryption:\n    key: "{key}"', read)
                self.assertEqual("- platform: esphome\n    encryption: {}" in read, encrypted)

    def test_a_kept_build_is_taken_again_only_if_made_from_the_same(self):
        # Seen: the unlocked build kept under the release's name was taken again.
        from tools.autoflash import imprint
        from tools.repo import update_firmware
        builder = engine.locked_builder()
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(attended_common, "RESULTS", Path(directory)), \
                mock.patch.object(update_firmware, "build", return_value=(b"app", b"bootloader")) as build, \
                mock.patch.object(imprint, "imprint", side_effect=lambda app, *_: app):
            kept = engine.build_locked("login")
            self.assertEqual(engine.build_locked("login"), kept)
            self.assertEqual(build.call_count, 1)
            for change in (mock.patch.object(engine, "locked_builder", return_value=builder + "-another"),
                           mock.patch.object(engine, "LOCKED_WIFI", ("AnotherWifi", ""))):
                with self.subTest(change=change), change:
                    self.assertNotEqual(engine.build_locked("login"), kept)
            self.assertEqual(build.call_count, 3)

    def test_a_lock_with_nowhere_to_go_stops_the_build(self):
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(engine, "LOCKED_EDITS", (("\nnot_there:\n", "x", False),)), \
                self.assertRaisesRegex(ValueError, "no not_there:"):
            engine.locked_sources("login", Path(directory, "source"))


if __name__ == "__main__":
    unittest.main()

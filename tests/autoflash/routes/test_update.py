"""Updates (tools/autoflash/routes/update.py): replacing a person's own build,
and asking the device its release."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import errors, esphome, kinds, openbeken, prompts
from tools.autoflash.errors import Abort
from tools.autoflash.routes import update
from tools.autoflash.state import RunState
from tests.autoflash.test_unlock import drawn


class ReplaceOwnBuildTests(unittest.TestCase):
    """Its warning and go-ahead leave the screen once agreed, as every other
    go-ahead does, and stay when declined: they say why the run stops."""

    def replace(self, agreed):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        state = RunState.open(Path(directory.name))
        state.set_input("device_ip", "192.0.2.50")
        state.set_input("device_kind", "sonoff-s60")
        ctx = self.ctx = SimpleNamespace(state=state, esphome_key=None)
        info = {"project_name": kinds.SONOFF_S60.esphome_project, "built": "someone's own", "encrypted": True}
        result = {}

        def body(look):
            def answer(word):
                look()
                if not agreed:
                    raise prompts.Declined("q")
                return True
            with mock.patch.object(esphome, "api_device_info", return_value=info), \
                 mock.patch.object(prompts, "require_word", side_effect=answer):
                try:
                    result["replaced"] = update.replace_own_build(ctx, "esphome", "2026.10.0-1")
                except prompts.Declined:
                    result["refused"] = True
        asked, final = drawn(body)
        return asked[0], final, result

    def test_agreed_its_warning_goes(self):
        asked, final, result = self.replace(agreed=True)
        self.assertIn("Replacing your own build", asked)
        self.assertNotIn("Replacing your own build", final)
        self.assertTrue(result["replaced"])
        # Recorded as an update, with the build it replaces: the check after
        # it tells the published build from the one that was there.
        state = self.ctx.state
        self.assertEqual((state.input("replaced_build"), state.input("update_from"), state.input("update_to")),
                         ("someone's own", update.OWN_BUILD, "2026.10.0-1"))

    def test_declined_it_stays_to_say_why(self):
        _, final, result = self.replace(agreed=False)
        self.assertIn("Replacing your own build", final)
        self.assertTrue(result["refused"])


class ReplaceOnlyEsphomeTests(unittest.TestCase):
    """--replace-own-build is for this project's ESPHome alone."""

    def test_a_device_running_another_firmware_is_refused_before_it_is_asked_anything(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        state = RunState.open(Path(directory.name))
        state.set_input("device_ip", "192.0.2.50")
        state.set_input("device_kind", "sonoff-s60")
        ctx = SimpleNamespace(state=state, esphome_key=None)
        with mock.patch.object(esphome, "api_device_info", side_effect=AssertionError("asked")):
            with self.assertRaisesRegex(Abort, "does not answer as that: it runs Tasmota"):
                update.replace_own_build(ctx, "tasmota", "16.0.0")
            # Nor an ESPHome with no build of this project's published for its kind.
            with self.assertRaisesRegex(Abort, "is for this project's ESPHome"):
                update.replace_own_build(ctx, "esphome", None)


class ReleaseAskedTests(unittest.TestCase):
    """Each RELEASE asker tells a device that did not answer (NoAnswer) from one
    that answered as a build not this project's (None); what asks only whether
    an update is due takes either as none."""

    def ctx(self, firmware, version=""):
        state = SimpleNamespace(input={"device_ip": "192.0.2.50", "device_kind": "sonoff-s60",
                                       "firmware": firmware}.get)
        return SimpleNamespace(state=state, esphome_key=None, esphome_firmware=None,
                               device=SimpleNamespace(firmware_version=lambda: version))

    def test_a_silent_device_is_no_answer_on_every_firmware(self):
        with mock.patch.object(esphome, "api_device_info", return_value=None):
            self.assertRaises(update.NoAnswer, update.esphome_release, self.ctx("esphome"))
        with mock.patch.object(openbeken, "info", return_value=None):
            self.assertRaises(update.NoAnswer, update.openbeken_release, self.ctx("openbeken"))
        self.assertRaises(update.NoAnswer, update.tasmota_release, self.ctx("tasmota"))

    def test_another_projects_build_is_none(self):
        info = {"project_name": "someone.else", "built": "x", "encrypted": False, "project_version": "1.0"}
        with mock.patch.object(esphome, "api_device_info", return_value=info):
            self.assertIsNone(update.esphome_release(self.ctx("esphome")))
        with mock.patch.object(openbeken, "info", return_value={"chipset": "BK7238", "build": "x version 1.0"}), \
                mock.patch.object(openbeken, "kind", return_value=None):
            self.assertIsNone(update.openbeken_release(self.ctx("openbeken")))
        self.assertIsNone(update.tasmota_release(self.ctx("tasmota", "16.0.0(someone-own)")))

    def test_official_tasmota_is_read_on_each_chip_but_an_esp8266s_lite_part_way(self):
        for version in ("16.0.0(release-tasmota32)", "16.0.0(release-tasmota)"):
            self.assertEqual(update.tasmota_release(self.ctx("tasmota", version)), "16.0.0", version)
        self.assertIsNone(update.tasmota_release(self.ctx("tasmota", "16.0.0(release-lite)")))

    def test_a_silent_device_is_offered_no_update_and_shows_no_release(self):
        ctx = self.ctx("tasmota")
        self.assertIsNone(update.earlier_release(ctx, "tasmota", "16.0.0"))
        self.assertFalse(update.outdated(ctx, "tasmota", "16.0.0"))
        with mock.patch.object(update.runs, "run_firmware", return_value="tasmota"):
            self.assertIsNone(update.release(ctx))


class WrongKeyWaitTests(unittest.TestCase):
    """A wait for an update refused for a wrong API key is said at once
    (errors.Locked): no wait brings the right one. No key at all, or anything
    asking only what it runs, is no release, as before."""
    ctx = ReleaseAskedTests.ctx

    def test_a_wrong_key_stops_the_wait_at_once(self):
        ctx = self.ctx("esphome")
        ctx.state.set_input = lambda *_: None
        with mock.patch.object(update, "versions", return_value=("1.5.0", "1.6.0")), \
                mock.patch.object(update.runs, "run_firmware", return_value="esphome"), \
                mock.patch.object(update.output, "say"), mock.patch.object(update.join, "wait_for",
                                                                            side_effect=lambda ctx, check, *a, **k:
                                                                            check("192.0.2.50")), \
                mock.patch.object(esphome, "api_device_info",
                                  side_effect=esphome.ApiLocked(wrong=True, host="192.0.2.50")):
            with self.assertRaises(errors.Locked) as stopped:
                update.wait_for_update(ctx)
        self.assertEqual((stopped.exception.secret, stopped.exception.given), (errors.ESPHOME_API_KEY, True))

    def test_no_key_or_a_question_of_what_it_runs_is_still_none(self):
        ctx = self.ctx("esphome")
        with mock.patch.object(update.runs, "run_firmware", return_value="esphome"):
            with mock.patch.object(esphome, "api_device_info", side_effect=esphome.ApiLocked()):
                self.assertIsNone(update.release(ctx, waiting=True))
            with mock.patch.object(esphome, "api_device_info", side_effect=esphome.ApiLocked(wrong=True)):
                self.assertIsNone(update.release(ctx))
                self.assertIsNone(update.esphome_release(ctx))


if __name__ == "__main__":
    unittest.main()

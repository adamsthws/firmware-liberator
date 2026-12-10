"""The firmware bundle (tools/autoflash/routes/espressif/bundle.py): checked
at A5, and built again when this version cannot use it."""
import contextlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import hostsys, output, prompts, safety_locks, state
from tools.autoflash.routes.espressif import bundle
from tools.autoflash.state import RunState


class StartChoiceTests(unittest.TestCase):
    """A5 asks nothing about Wi-Fi, and a run carried on keeps a bundle this
    version can use, or has one built again."""

    @staticmethod
    def locks_in_place():
        """A5 finding the safety lock in place, as this checkout's is - without
        looking in its captures, where the runs that lift them say so."""
        stack = contextlib.ExitStack()
        stack.enter_context(mock.patch.object(safety_locks, "restore_left", return_value=[]))
        stack.enter_context(mock.patch.object(safety_locks, "in_place", return_value=True))
        return stack

    def ctx(self):
        from types import SimpleNamespace
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        ctx = SimpleNamespace(state=RunState.open(root), evidence=root / "live", wifi=lambda: ("Home-2G", "password"))
        ctx.state.set_input("device_kind", "sonoff-s60")
        ctx.manifest_path = bundle.default_manifest(ctx)   # as with no --manifest
        return ctx

    def test_a5_asks_nothing_about_wifi(self):
        # The details are read off the device at E1, so A5 has nothing to ask.
        from unittest import mock
        with mock.patch.object(bundle, "validate_official", return_value={}) as validate, \
             mock.patch.object(hostsys, "check_sha256sums", return_value=[]), \
             mock.patch.object(prompts, "ask_choice") as menu, \
             mock.patch.object(bundle, "make_bundle") as rebuild, \
             self.locks_in_place(), mock.patch.object(output, "say"):
            self.assertEqual(bundle.step_check(self.ctx()), {"mode": "official"})
        menu.assert_not_called()
        rebuild.assert_not_called()
        # A bundle of a release pinned before is no start for a new run.
        self.assertTrue(validate.call_args.kwargs["current_only"])

    def test_a5_on_a_move_back_to_sonoff_with_no_backup_has_its_firmware_to_hand(self):
        # Before X3 or L2 send the helper: R1 put it together with no backup,
        # and one not to be had then sent the device back where it came from.
        from tools.autoflash.routes.espressif import sonoff
        for source, firmware, backup, checked in (("tasmota", "sonoff", None, True), ("esphome", "sonoff", None, True),
                                                  ("tasmota", "sonoff", object(), False),
                                                  ("installer", "sonoff", None, False),
                                                  ("tasmota", "esphome", None, False)):
            with self.subTest(source=source, firmware=firmware, backup=bool(backup)):
                ctx = self.ctx()
                for key, value in (("source", source), ("firmware", firmware), ("device_mac", "12:34:56:ab:cd:ef")):
                    ctx.state.set_input(key, value)
                with mock.patch.object(bundle, "validate_official", return_value={}), \
                        mock.patch.object(hostsys, "check_sha256sums", return_value=[]), \
                        mock.patch.object(bundle.records, "find_backup", return_value=backup) as found, \
                        mock.patch.object(sonoff, "firmware_to_hand") as fetched, \
                        mock.patch.object(sonoff, "fetched_first"), \
                        self.locks_in_place(), mock.patch.object(output, "say"):
                    bundle.step_check(ctx)
                self.assertEqual(fetched.call_args_list, [mock.call(ctx)] if checked else [])
                if found.called:
                    found.assert_called_with("12:34:56:ab:cd:ef")

    def test_a5_on_a_run_begun_on_the_installer_back_to_sonoff_with_no_backup_fetches_first(self):
        # Before C3 or R1 reach the installer, whose own network reaches no
        # internet: what R1 needs is fetched first (sonoff.fetched_first).
        from tools.autoflash.routes.espressif import sonoff
        for source, firmware, backup, address, first in (("installer", "sonoff", None, None, True),
                                                         ("installer", "sonoff", object(), None, False),
                                                         ("installer", "sonoff", None, "192.0.2.52", False),
                                                         ("installer", "esphome", None, None, False),
                                                         ("tasmota", "sonoff", None, None, False)):
            with self.subTest(source=source, firmware=firmware, backup=bool(backup), address=address):
                ctx = self.ctx()
                for key, value in (("source", source), ("firmware", firmware), ("device_mac", "12:34:56:ab:cd:ef"),
                                   ("device_ip", address)):
                    ctx.state.set_input(key, value)
                with mock.patch.object(bundle, "validate_official", return_value={}), \
                        mock.patch.object(hostsys, "check_sha256sums", return_value=[]), \
                        mock.patch.object(bundle.records, "find_backup", return_value=backup), \
                        mock.patch.object(sonoff, "firmware_to_hand"), \
                        mock.patch.object(sonoff, "fetched_first") as fetched, \
                        self.locks_in_place(), mock.patch.object(output, "say"):
                    bundle.step_check(ctx)
                self.assertEqual(fetched.call_args_list, [mock.call(ctx)] if first else [])

    def test_a5_puts_back_a_lock_a_stopped_run_left_aside_before_checking_them(self):
        order = []
        with mock.patch.object(bundle, "validate_official", return_value={"migration_mode": "imprinted"}), \
             mock.patch.object(hostsys, "check_sha256sums", return_value=[]), \
             mock.patch.object(safety_locks, "restore_left_locks", side_effect=lambda root: order.append("restore")), \
             mock.patch.object(safety_locks, "in_place", side_effect=lambda root, lock: order.append(lock) or True), \
             mock.patch.object(output, "say"):
            self.assertEqual(bundle.step_check(self.ctx()), {"mode": "imprinted"})
        self.assertEqual(order, ["restore", *safety_locks.NAMES])

    def test_a5_says_why_a_bundle_there_cannot_be_used_but_not_of_a_missing_one(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        manifest = Path(directory.name) / "manifest.json"
        ctx = self.ctx()
        ctx.manifest_path = manifest
        default = mock.patch.object(bundle, "default_manifest", return_value=manifest)
        default.start()
        self.addCleanup(default.stop)
        for exists, problem in ((False, None), (True, "it is damaged")):
            if exists:
                manifest.write_text("{}", encoding="utf-8")
            with mock.patch.object(bundle, "validate_official", side_effect=ValueError("it is damaged")), \
                 mock.patch.object(bundle, "make_bundle", return_value={}) as rebuild, \
                 mock.patch.object(hostsys, "check_sha256sums", return_value=[]), \
                 self.locks_in_place(), mock.patch.object(output, "say"):
                bundle.step_check(ctx)
            rebuild.assert_called_once_with(ctx, problem=problem)

    def test_a_run_carried_on_leaves_a_bundle_it_was_given_or_one_before_a5_alone(self):
        ctx = self.ctx()
        with mock.patch.object(bundle, "validate_official", side_effect=ValueError("old")) as validate, \
             mock.patch.object(bundle, "make_bundle") as rebuild:
            bundle.bundle_of_this_version(ctx)  # A5 not done
            ctx.state.mark("A5", state.DONE, result={})
            ctx.manifest_path = Path(tempfile.gettempdir()) / "given" / "manifest.json"  # --manifest
            bundle.bundle_of_this_version(ctx)
        validate.assert_not_called()
        rebuild.assert_not_called()

    def test_a_run_carried_on_has_a_bundle_this_version_cannot_use_built_again(self):
        # A run of 2.0.2 left part way, carried on after the firmware the tool
        # installs changed: its bundle names the old release, which every
        # phase server refuses (the fault suite's legacy-v2.0.2, at D5 and G1).
        from unittest import mock
        ctx = self.ctx()
        ctx.state.mark("A5", state.DONE, result={})
        stale = ValueError("manifest official-release identity differs from the reviewed frozen set")
        with mock.patch.object(bundle, "validate_official", side_effect=stale) as validate, \
             mock.patch.object(bundle, "make_bundle") as rebuild:
            bundle.bundle_of_this_version(ctx)
        rebuild.assert_called_once_with(ctx, problem=str(stale))
        self.assertTrue(validate.call_args.kwargs["current_only"])

    def test_a_run_carried_on_past_f2_keeps_a_bundle_of_a_release_pinned_before(self):
        # The device runs the app that bundle holds: G1's Safeboot and H1's
        # check must be that release's too.
        from unittest import mock
        ctx = self.ctx()
        for step in ("A5", "F2"):
            ctx.state.mark(step, state.DONE, result={})
        with mock.patch.object(bundle, "validate_official", return_value={}) as validate, \
             mock.patch.object(bundle, "make_bundle") as rebuild:
            bundle.bundle_of_this_version(ctx)
        self.assertFalse(validate.call_args.kwargs["current_only"])
        rebuild.assert_not_called()

    def test_a_bundle_built_again_past_f2_is_of_the_release_on_the_device(self):
        # 1.2.0's bundle, of the release pinned before, was made from another
        # startup firmware: built again of the release pinned now, H1 found
        # the device's Safeboot and app differing (the fault suite's
        # legacy-v1.2.0 at H1).
        import json
        import tempfile
        from unittest import mock
        from tools.espressif.tasmota_release import OFFICIAL_TASMOTA
        earlier = OFFICIAL_TASMOTA["earlier"][0]
        with tempfile.TemporaryDirectory() as directory:
            manifest = Path(directory) / "manifest.json"
            manifest.write_text(json.dumps({"schema": 1, "artifacts": {
                name: {"size": file["size"], "sha256": file["sha256"]}
                for name, file in earlier["files"].items()}}))
            ctx = self.ctx()
            ctx.manifest_path = manifest
            ctx.state.mark("A5", state.DONE, result={})
            self.assertIsNone(bundle.release_on_the_device(ctx))
            ctx.state.mark("F2", state.DONE, result={})
            self.assertEqual(bundle.release_on_the_device(ctx), earlier)
            with mock.patch.object(bundle, "build_official") as build, \
                 mock.patch.object(bundle, "validate_official"), mock.patch.object(output, "say"):
                bundle.make_bundle(ctx, problem="built from a different startup firmware")
            self.assertEqual(build.call_args.kwargs["release"], earlier)
            manifest.write_text(json.dumps({"schema": 1, "artifacts": {
                name: {"size": file["size"], "sha256": file["sha256"]}
                for name, file in OFFICIAL_TASMOTA["files"].items()}}))
            self.assertIsNone(bundle.release_on_the_device(ctx))

    def test_official_tasmota_found_at_f2_of_a_release_pinned_before_has_its_bundle(self):
        # Seen in the fault suite (legacy-v1.2.0 at F4): a run 1.2.0 left past
        # its F2, taken on with --new, found that release on the device and
        # checked it against the one pinned now at G1, which stopped.
        from unittest import mock
        from tools.espressif.tasmota_release import OFFICIAL_TASMOTA
        earlier = OFFICIAL_TASMOTA["earlier"][0]
        ctx = self.ctx()
        for version, built in ((f"{earlier['version']}(release-tasmota32)", earlier),
                               (f"{OFFICIAL_TASMOTA['version']}(release-tasmota32)", None)):
            with self.subTest(version=version), mock.patch.object(bundle, "build_official") as build, \
                    mock.patch.object(bundle, "load_manifest", side_effect=OSError("none yet")):
                bundle.bundle_of_the_release_running(ctx, version)
            self.assertEqual(build.call_args.kwargs["release"] if build.called else None, built)

    def test_a_run_carried_on_keeps_a_bundle_this_version_can_use(self):
        from unittest import mock
        ctx = self.ctx()
        ctx.state.mark("A5", state.DONE, result={})
        with mock.patch.object(bundle, "validate_official", return_value={}), \
             mock.patch.object(bundle, "make_bundle") as rebuild:
            bundle.bundle_of_this_version(ctx)
        rebuild.assert_not_called()

    def test_a5_builds_a_missing_bundle_without_asking_for_wifi(self):
        # A first run: the bundle is built with no Wi-Fi, which it never holds.
        from unittest import mock
        with mock.patch.object(bundle, "validate_official",
                               side_effect=[ValueError("no manifest"), {}]), \
             mock.patch.object(bundle, "build_official") as build, \
             mock.patch.object(hostsys, "check_sha256sums", return_value=[]), \
             mock.patch.object(prompts, "ask_credentials") as credentials, \
             mock.patch.object(prompts, "ask_secret") as secret, \
             self.locks_in_place(), \
             mock.patch.object(prompts, "section"), mock.patch.object(output, "say"):
            bundle.step_check(self.ctx())
        build.assert_called_once()
        self.assertNotIn("ssid", build.call_args.kwargs)
        self.assertEqual(build.call_args.args, ())
        credentials.assert_not_called()
        secret.assert_not_called()


class EarlierStartupFirmwareTests(unittest.TestCase):
    def test_one_an_earlier_release_left_in_a_bundle_is_deleted_with_your_password(self):
        from tools.espressif import chips
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(bundle.records, "CAPTURES", Path(directory)):
            left = chips.ESP32.bundle_file("tasmota32-safeboot-recovery.bin")
            left.parent.mkdir(parents=True)
            left.write_bytes(b"an image with the Wi-Fi written in")
            kept = chips.ESP32.bundle_file("tasmota32-safeboot.bin")
            kept.write_bytes(b"official Tasmota's")
            self.assertTrue(bundle.forget_earlier_startup_firmware())
            self.assertFalse(left.exists())
            self.assertTrue(kept.exists())
            self.assertFalse(bundle.forget_earlier_startup_firmware())


if __name__ == "__main__":
    unittest.main()

"""The hub's Tasmota steps (tools/autoflash/routes/espressif/commit.py): the
commit and what its evidence says when it is cut off, the Wi-Fi the startup
firmware is proven with, and the restore of official Safeboot (G1)."""
import contextlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import device, errors, hostsys, join, names, output, prompts
from tools.autoflash import safety_locks, wifi
from tools.autoflash.phases import PhaseError
from tools.autoflash.routes.espressif import commit as hub_commit, evidence, hub, tasmota
from tools.autoflash.state import ATTEMPTED, FAILED, RunState
from tools.espressif.safeboot import prepare_imprinted_bundle, safeboot_migration
from tools.espressif.safeboot.safeboot_migration import INTERIM_TABLE_SHA256


class ConversionWifiTests(unittest.TestCase):
    """G1 needs the Wi-Fi the device was converted with, proven against the
    commit's record of the startup firmware - never the bundle's say-so."""

    def setUp(self):
        import hashlib
        import json
        from unittest import mock
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        evidence = Path(directory.name)
        image = lambda ssid, password, chip=None: f"{ssid}/{password}".encode()  # noqa: E731
        (evidence / "commit-report.json").write_text(json.dumps({
            "phase": "commit", "status": "PASS",
            "safeboot_sha256": hashlib.sha256(image("Home", "right")).hexdigest(),
        }))
        self.ctx = SimpleNamespace(evidence=evidence, manifest_path=Path("unused"),
                                   state=SimpleNamespace(input={"device_kind": "sonoff-s60"}.get),
                                   args=SimpleNamespace(wifi=False), held_wifi=lambda: None,
                                   remember_wifi=mock.Mock())
        self.pinned = ("Home", "right")
        self.pin = mock.Mock(side_effect=lambda _, ssid, pw: setattr(self, "pinned", (ssid, pw)))

        def recovery(_, ssid, password):
            if (ssid, password) != self.pinned:
                raise prepare_imprinted_bundle.BundleError("not the pinned one")
            return image(ssid, password)

        # The startup firmware an earlier release published, with details in.
        self.earlier = []
        for patch in (
            mock.patch.object(hub_commit, "startup_image", side_effect=image),
            mock.patch.object(hub_commit, "earlier_startup_images",
                              side_effect=lambda ssid, password, chip=None: [
                                  f"{ssid}/{password} {before}".encode() for before in self.earlier]),
            mock.patch.object(hub_commit, "recovery_image", side_effect=recovery),
            mock.patch.object(hub_commit, "pin_wifi", self.pin),
            mock.patch.object(prompts, "section"),
            mock.patch.object(output, "say"),
            mock.patch.object(output, "tell"),
        ):
            patch.start()
            self.addCleanup(patch.stop)

    def run_with(self, on_device, typed=()):
        from unittest import mock
        answers = iter(typed)
        with mock.patch.object(wifi, "read_wifi_from_device", return_value=on_device), \
             mock.patch.object(prompts, "ask_text", side_effect=lambda *_, **__: next(answers)), \
             mock.patch.object(prompts, "ask_secret", side_effect=lambda *_: next(answers)) as asked:
            self.proven = hub_commit.conversion_wifi(self.ctx)
        return asked

    def committed_by_an_earlier_release(self):
        import hashlib
        import json
        self.earlier = ["3.1.0"]
        (self.ctx.evidence / "commit-report.json").write_text(json.dumps({
            "phase": "commit", "status": "PASS",
            "safeboot_sha256": hashlib.sha256(b"Home/right 3.1.0").hexdigest()}))

    def test_the_startup_firmware_of_an_earlier_release_is_proven_and_not_pinned(self):
        # A run begun by a release whose startup firmware this one replaced,
        # carried on past its commit: the bundle cannot hold that one.
        self.committed_by_an_earlier_release()
        asked = self.run_with(("Home", "right"))
        asked.assert_not_called()
        self.assertIs(self.proven, False)
        self.pin.assert_not_called()
        self.ctx.remember_wifi.assert_not_called()

    def test_details_typed_can_prove_an_earlier_releases_startup_firmware(self):
        self.committed_by_an_earlier_release()
        asked = self.run_with(("NewNet", "new"), typed=["Home", "wrong", "Home", "right"])
        self.assertEqual(asked.call_count, 2)
        self.assertIs(self.proven, False)

    def test_the_current_startup_firmware_is_proven(self):
        self.earlier = ["3.1.0"]
        self.run_with(("Home", "right"))
        self.assertIs(self.proven, True)

    def test_the_devices_own_details_are_used_when_they_match(self):
        asked = self.run_with(("Home", "right"))
        asked.assert_not_called()
        self.pin.assert_not_called()
        self.ctx.remember_wifi.assert_called_once_with("Home", "right", b"Home/right")

    def test_changed_wifi_on_the_device_asks_for_the_conversions(self):
        asked = self.run_with(("NewNet", "new"), typed=["Home", "wrong", "Home", "right"])
        self.assertEqual(asked.call_count, 2)  # a wrong password is asked again
        self.ctx.remember_wifi.assert_called_once_with("Home", "right", b"Home/right")
        self.pin.assert_not_called()  # the bundle was never moved off them

    def test_a_bundle_set_up_for_other_wifi_is_put_back(self):
        self.pinned = ("NewNet", "new")
        self.run_with(("Home", "right"))
        self.pin.assert_called_once_with(Path("unused"), "Home", "right")

    def test_the_devices_new_details_are_never_pinned(self):
        self.run_with(("NewNet", "new"), typed=["Home", "right"])
        for call in self.pin.call_args_list:
            self.assertNotEqual(call.args[1:], ("NewNet", "new"))

    def test_details_typed_earlier_in_the_run_are_used_unasked(self):
        # Seen in the emulator: typed at D5 (--wifi), and asked for again at G1.
        self.ctx.args.wifi = True
        self.ctx.held_wifi = lambda: ("Home", "right")
        with mock.patch.object(wifi, "read_wifi_from_device") as read:
            asked = self.run_with(None)
        asked.assert_not_called()
        read.assert_not_called()
        self.ctx.remember_wifi.assert_called_once_with("Home", "right", b"Home/right")

    def test_details_held_that_match_are_used_and_the_device_is_not_asked(self):
        self.ctx.held_wifi = lambda: ("Home", "right")
        with mock.patch.object(wifi, "read_wifi_from_device") as read:
            asked = self.run_with(None)
        read.assert_not_called()
        asked.assert_not_called()
        self.ctx.remember_wifi.assert_called_once_with("Home", "right", b"Home/right")

    def test_each_password_typed_is_kept_out_of_the_log(self):
        with mock.patch.object(output, "private") as private:
            self.run_with(("NewNet", "new"), typed=["Home", "wrong", "Home", "right"])
        self.assertEqual(private.call_args_list, [mock.call("wrong", "wifi-password"),
                                                  mock.call("right", "wifi-password")])

    def test_details_held_that_do_not_match_go_on_to_the_devices(self):
        self.ctx.held_wifi = lambda: ("NewNet", "new")
        asked = self.run_with(("Home", "right"))
        asked.assert_not_called()
        self.ctx.remember_wifi.assert_called_once_with("Home", "right", b"Home/right")

    def test_with_wifi_typed_and_none_held_they_are_asked(self):
        self.ctx.args.wifi = True
        with mock.patch.object(wifi, "read_wifi_from_device") as read:
            asked = self.run_with(None, typed=["Home", "right"])
        read.assert_not_called()
        self.assertEqual(asked.call_count, 1)

    def test_a_lost_commit_report_falls_back_to_the_staging_record(self):
        import hashlib
        import json
        (self.ctx.evidence / "commit-report.json").unlink()
        (self.ctx.evidence / "stage-report.json").write_text(json.dumps({
            "phase": "stage", "status": "PASS",
            "staged_sha256": hashlib.sha256(b"Home/right").hexdigest()}))
        self.run_with(("Home", "right"))
        self.ctx.remember_wifi.assert_called_once_with("Home", "right", b"Home/right")

    def test_no_commit_record_stops_before_asking(self):
        (self.ctx.evidence / "commit-report.json").unlink()
        with self.assertRaisesRegex(errors.Abort, "no record of the startup firmware"):
            self.run_with(("Home", "right"))


def no_lock_records(root, name):
    """A lock lifted with nothing written where the runs that lift locks say
    so: this checkout's captures - the main checkout's, through a worktree's
    link - where a test's record would count as a real run's."""
    return contextlib.nullcontext()


class CommitEvidenceTests(unittest.TestCase):
    """E3 interrupted after the device reported is finished, not a question."""

    def ctx(self, report):
        import json

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        evidence = Path(directory.name)
        if report is not None:
            (evidence / "commit-report.json").write_text(json.dumps(report))
        return SimpleNamespace(evidence=evidence)

    def test_a_pass_report_means_finished(self):
        finished, _ = evidence.evidence_commit_finished(
            self.ctx({"phase": "commit", "status": "PASS"}))
        self.assertTrue(finished)

    def test_a_fail_report_means_not_finished(self):
        finished, _ = evidence.evidence_commit_finished(
            self.ctx({"phase": "commit", "status": "FAIL"}))
        self.assertIs(finished, False)

    def no_report(self, *, fetched, safeboot=False, slot=None):
        # The emulated device's PASS report lost on its way (the commit with the
        # network cut as it finished): it then restarts into the startup firmware.
        from unittest import mock
        ctx = self.ctx(None)
        if fetched:
            (ctx.evidence / "commit-server.log").write_text(
                '  [10.0.0.63] "GET /berry/commit.be HTTP/1.1" 200 -\n'
                '  [10.0.0.63] "GET /target-table HTTP/1.1" 200 -\n')
        ctx.device = mock.Mock(is_safeboot=mock.Mock(return_value=safeboot),
                               current_ota=mock.Mock(return_value=slot))
        return evidence.evidence_commit_finished(ctx)

    def test_no_report_and_no_table_fetched_means_nothing_written(self):
        finished, _ = self.no_report(fetched=False)
        self.assertIs(finished, False)

    def test_no_report_but_on_the_startup_firmware_means_finished(self):
        finished, reason = self.no_report(fetched=True, safeboot=True)
        self.assertTrue(finished)
        self.assertIn("temporary startup", reason)

    def test_no_report_and_still_on_the_old_layout_means_not_finished(self):
        finished, _ = self.no_report(fetched=True, slot=1)
        self.assertIs(finished, False)

    def test_no_report_and_no_telling_is_left_to_the_operator(self):
        finished, _ = self.no_report(fetched=True, slot=None)
        self.assertIsNone(finished)

    def test_another_phase_report_is_not_taken(self):
        finished, _ = evidence.evidence_commit_finished(
            self.ctx({"phase": "stage", "status": "PASS"}))
        self.assertIsNot(finished, True)  # never taken as the commit's

    def test_a_passed_commit_supersedes_the_high_slot_check(self):
        # After the commit the device runs from slot 0 of the new layout: asking
        # to redo D4 then would put the interim Tasmota back over it.
        from unittest import mock

        ctx = self.ctx({"phase": "commit", "status": "PASS"})
        ctx.state = SimpleNamespace(is_done=lambda step: False)
        ctx.device = mock.Mock()
        self.assertEqual(tasmota.verify_high_slot(ctx), (True, ""))
        ctx.device.current_ota.assert_not_called()

    def test_without_a_report_the_high_slot_is_still_checked(self):
        from unittest import mock

        ctx = self.ctx(None)
        ctx.state = SimpleNamespace(is_done=lambda step: False)
        ctx.device = mock.Mock(current_ota=mock.Mock(return_value=0))
        ok, message = tasmota.verify_high_slot(ctx)
        self.assertFalse(ok)
        self.assertIn("high slot", message)

    def test_on_the_high_slot_the_check_passes(self):
        ctx = self.ctx(None)
        ctx.state = SimpleNamespace(is_done=lambda step: False)
        ctx.device = mock.Mock(current_ota=mock.Mock(return_value=1))
        self.assertEqual(tasmota.verify_high_slot(ctx), (True, ""))

    def test_redoing_a_passed_commit_touches_nothing(self):
        # The startup firmware cannot answer the network check: running it
        # would fail and send the run back to E1 with no way forward.
        from unittest import mock

        ctx = self.ctx({"phase": "commit", "status": "PASS"})
        with mock.patch.object(join, "check_device_network") as network, \
             mock.patch.object(output, "say"):
            result = hub_commit.step_commit(ctx)
        network.assert_not_called()
        self.assertTrue(result["already_written"])

    def test_a_commit_refused_as_changed_sends_the_run_back_to_its_checks(self):
        # After a power cut mid-commit the device's settings and staged copy have
        # changed: the commit, run again as it was, is refused every time.
        import json
        from unittest import mock

        ctx = self.ctx(None)
        manifest = ctx.evidence / "manifest.json"
        manifest.write_text("{}")
        (ctx.evidence / "stage-report.json").write_text(json.dumps(
            {"manifest_sha256": safeboot_migration.sha256_bytes(manifest.read_bytes())}))
        ctx.manifest_path = manifest
        ctx.state = RunState.open(ctx.evidence)
        for step in ("E1", "E2"):
            ctx.state.mark(step, "done")
        refused = 'THE DEVICE SAYS: migration_refused: NVS changed since preflight'
        ctx.phase_runner = lambda: mock.Mock(run=mock.Mock(return_value=(1, refused)))
        with mock.patch.object(join, "check_device_network"), \
             mock.patch.object(hub, "device_back_on_wifi"), \
             mock.patch.object(hub, "sonoff_layout_back"), \
             mock.patch.object(hostsys, "replace_file"), \
             mock.patch.object(safety_locks, "lifted", no_lock_records), \
             mock.patch.object(prompts, "section"), mock.patch.object(output, "say"):
            with self.assertRaises(errors.Abort) as caught:
                hub_commit.commit_once(ctx)
        self.assertIn("Try again: its checks and staging are done again first", str(caught.exception))
        self.assertEqual([ctx.state.status(s) for s in ("E1", "E2")], [FAILED, FAILED])

    def test_a_bundle_changed_since_staging_sends_the_run_back_and_writes_nothing(self):
        import json
        ctx = self.ctx(None)
        manifest = ctx.evidence / "manifest.json"
        manifest.write_text("{}")
        (ctx.evidence / "stage-report.json").write_text(json.dumps(
            {"manifest_sha256": safeboot_migration.sha256_bytes(b'{"rebuilt": true}')}))
        ctx.manifest_path = manifest
        ctx.state = RunState.open(ctx.evidence)
        for step in ("E1", "E2"):
            ctx.state.mark(step, "done")
        runner = mock.Mock(run=mock.Mock(return_value=(0, "")))
        ctx.phase_runner = lambda: runner
        order = []
        with mock.patch.object(join, "check_device_network", side_effect=lambda c: order.append("network")), \
             mock.patch.object(hub, "device_back_on_wifi", side_effect=lambda c: order.append("found")), \
             mock.patch.object(hub, "sonoff_layout_back"), \
             mock.patch.object(prompts, "section"), mock.patch.object(output, "say"):
            with self.assertRaisesRegex(errors.Abort, "the firmware files changed.*Nothing was written"):
                hub_commit.commit_once(ctx)
        self.assertEqual(order, ["found", "network"])   # the device found before it is asked anything
        runner.run.assert_not_called()
        self.assertEqual([ctx.state.status(s) for s in ("E1", "E2")], [FAILED, FAILED])

    def staged_after(self, preflight_manifest, outcomes=((0, ""),)):
        """step_stage, E1's report made with `preflight_manifest`: which steps
        ran, the run's bundle being {}."""
        import json
        from unittest import mock

        ctx = self.ctx(None)
        manifest = ctx.evidence / "manifest.json"
        manifest.write_text("{}")
        (ctx.evidence / "preflight-report.json").write_text(json.dumps(
            {"manifest_sha256": safeboot_migration.sha256_bytes(preflight_manifest)}))
        ctx.manifest_path = manifest
        ctx.state = RunState.open(ctx.evidence)
        ctx.state.mark("E1", "done")
        ran = []
        given = iter(outcomes)
        ctx.phase_runner = lambda: mock.Mock(run=lambda phase: ran.append(phase) or next(given))
        with mock.patch.object(hub_commit, "step_preflight", side_effect=lambda c: ran.append("E1") or {}), \
             mock.patch.object(output, "say"):
            self.assertEqual(hub_commit.step_stage(ctx), {"exit": 0})
        return ran

    def test_a_stage_refused_as_the_settings_changed_since_checks_again_first(self):
        # Seen in the fault suite: E1 made as the device started, before its
        # Tasmota saved its settings; every run after refused E2 the same way.
        refused = (1, "THE DEVICE SAYS: migration_refused: NVS changed since preflight\n")
        self.assertEqual(self.staged_after(b"{}", (refused, (0, ""))), ["stage", "E1", "stage"])

    def test_staging_after_checks_with_this_bundle(self):
        self.assertEqual(self.staged_after(b"{}"), ["stage"])

    def test_staging_after_checks_with_another_bundle_checks_again_first(self):
        # A run of 1.2.0 stopped after E1, carried on by this version, which
        # rebuilt the bundle at A5: the stage server refused E1's report.
        self.assertEqual(self.staged_after(b'{"version": "1.2.0"}'), ["E1", "stage"])

    def commit_tries(self, outcomes, recovered=False):
        """step_commit with each try's outcome given: an exception, or a result."""
        from unittest import mock

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        ctx = SimpleNamespace(evidence=Path(directory.name), state=RunState.open(Path(directory.name)))
        tries = iter(outcomes)

        def once(_):
            outcome = next(tries)
            if isinstance(outcome, Exception):
                raise outcome
            return outcome

        with mock.patch.object(hub_commit, "commit_once", side_effect=once) as commit, \
             mock.patch.object(hub_commit, "commit_recovered", return_value=recovered) as recover, \
             mock.patch.object(output, "tell"), mock.patch.object(output, "say"):
            try:
                result = hub_commit.step_commit(ctx)
            except Exception as exc:  # noqa: BLE001 - what the test looks at
                result = exc
        return result, commit.call_count, recover.call_count, ctx.state

    def test_a_power_cut_in_the_commit_is_recovered_from_and_tried_again(self):
        result, tries, recoveries, state = self.commit_tries(
            [PhaseError("the device stopped the commit without reaching this computer"), {"exit": 0}])
        self.assertEqual((result, tries, recoveries), ({"exit": 0}, 2, 1))
        self.assertEqual(state.data["captures"]["E3.attempts"], 2)
        self.assertEqual(hub_commit.COMMIT_ATTEMPTS, 3)

    def test_a_read_back_that_differed_is_tried_again_and_so_is_a_refusal_as_changed(self):
        result, tries, _, _ = self.commit_tries([
            hub_commit.CommitFailed("commit did not pass: the device says: migration_refused: "
                                   "canonical Safeboot read-back differs at 0x31000",
                                   "AUTOFLASH ROLLBACK PASS: interim layout kept"),
            hub_commit.CommitFailed("commit refused before writing anything - the device says: "
                                   "migration_refused: staged Safeboot SHA-256 differs", ""),
            {"exit": 0}])
        self.assertEqual((result, tries), ({"exit": 0}, 3))

    def test_the_device_refusing_connections_while_it_comes_back_is_another_try(self):
        import urllib.error
        result, tries, _, _ = self.commit_tries(
            [urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")), {"exit": 0}])
        self.assertEqual((result, tries), ({"exit": 0}, 2))

    def test_three_tries_at_most_then_it_stops(self):
        result, tries, recoveries, state = self.commit_tries([PhaseError("timed out")] * 5)
        self.assertIsInstance(result, PhaseError)
        self.assertEqual((tries, recoveries, state.data["captures"]["E3.attempts"]), (3, 2, 3))

    def test_a_rollback_that_failed_or_another_refusal_is_never_tried_again(self):
        for failure in (
                hub_commit.CommitFailed("commit did not pass: the device says: migration_refused: "
                                       "canonical Safeboot read-back differs at 0x31000",
                                       "AUTOFLASH ROLLBACK FAILED; DO NOT REBOOT OR REMOVE POWER"),
                hub_commit.CommitFailed("commit did not pass: the device says: migration_refused: "
                                       "commit requires old ota_1 to be running", "")):
            result, tries, recoveries, _ = self.commit_tries([failure, {"exit": 0}])
            self.assertIs(result, failure)
            self.assertEqual((tries, recoveries), (1, 0))

    def test_a_commit_the_device_finished_after_its_window_closed_is_not_tried(self):
        # Seen in the fault suite: the window closed as the commit ran; the device
        # finished it, and the run carried on at E3 ran its network check on
        # the startup firmware, which cannot say its network - and went back
        # to E1 with no way forward.
        from unittest import mock

        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        evidence = Path(directory.name)
        (evidence / "commit-server.log").write_text('[192.0.2.51] "GET /target-table HTTP/1.1" 200 -\n')
        ctx = SimpleNamespace(evidence=evidence, state=RunState.open(evidence),
                              device=mock.Mock(is_safeboot=mock.Mock(return_value=True)))
        with mock.patch.object(hub_commit, "commit_once") as commit, \
             mock.patch.object(hub, "device_back_on_wifi"), \
             mock.patch.object(output, "say"):
            result = hub_commit.step_commit(ctx)
        commit.assert_not_called()
        self.assertEqual(result, {"exit": 0, "finished_unseen": True})
        # Still on Tasmota, the table fetched but the commit not finished:
        # tried as ever.
        ctx.device.is_safeboot.return_value = False
        with mock.patch.object(hub_commit, "commit_once", return_value={"exit": 0}) as commit, \
             mock.patch.object(hub, "device_back_on_wifi"), \
             mock.patch.object(output, "say"):
            self.assertEqual(hub_commit.step_commit(ctx), {"exit": 0})
        commit.assert_called_once()

    def test_a_commit_that_finished_unseen_is_not_done_again(self):
        # The cut came after the final table: the device runs the startup firmware.
        result, tries, recoveries, _ = self.commit_tries([PhaseError("timed out")], recovered=True)
        self.assertEqual((result, tries, recoveries), ({"exit": 0, "finished_unseen": True}, 1, 1))

    def test_a_temporary_table_gives_way_to_the_devices_own_before_anything_else(self):
        from unittest import mock
        from tools.autoflash import plans as plan_module
        from tools.espressif import layouts

        layout = layouts.SONOFF_TH_ELITE
        for table, planned in ((layout.temporary_sha256, True), (layout.table_sha256, False)):
            device = mock.Mock(sha_region=mock.Mock(side_effect=[table]))
            ctx = SimpleNamespace(dry_run=False, device=device,
                                  state=SimpleNamespace(input={"device_kind": "sonoff-th-elite"}.get))
            with mock.patch.object(hub, "run_plan") as run_plan, \
                 mock.patch.object(output, "tell"), mock.patch.object(output, "say"):
                hub.sonoff_layout_back(ctx)
            self.assertEqual(run_plan.called, planned, table)
            self.assertEqual(device.wait_for_reboot.called, planned, table)
            if planned:
                plan = run_plan.call_args.args[1]
                self.assertEqual(plan.name, "own_table")
                self.assertEqual(plan.final_table_sha256(), layout.table_sha256)
                self.assertIsInstance(plan.steps[0], plan_module.Write)

    def test_the_interim_layout_is_put_back_before_anything_else(self):
        # A commit stopped part way leaves the settings moved aside, which
        # every check and plan after it does not expect.
        from unittest import mock
        from tools.autoflash import plans as plan_module
        from tools.autoflash.device import DeviceError

        for table, planned in ((INTERIM_TABLE_SHA256, True),
                            (plan_module.SONOFF_TABLE_SHA256, False),
                            (DeviceError("no Berry"), False)):
            device = mock.Mock(sha_region=mock.Mock(side_effect=[table]))
            ctx = SimpleNamespace(dry_run=False, device=device, state=SimpleNamespace(input={"device_kind": "sonoff-s60"}.get))
            with mock.patch.object(hub, "run_plan") as run_plan, \
                 mock.patch.object(output, "tell"), mock.patch.object(output, "say"):
                hub.sonoff_layout_back(ctx)
            self.assertEqual(run_plan.called, planned, table)
            self.assertEqual(device.wait_for_reboot.called, planned, table)
            if planned:
                self.assertEqual(run_plan.call_args.args[1].name, "sonoff_layout")

    def test_a_device_asking_to_be_set_up_is_set_up_before_the_commit(self):
        # After a power cut mid-commit, Tasmota may have lost its settings and be
        # waiting on its own network: the run used to stop on "No route to host".
        from unittest import mock

        for on_wifi, setup, expected in ((True, None, None), (False, "tasmota-ABCDEF-1234", "configure"),
                                         (False, None, "locate")):
            ctx = SimpleNamespace(finder=mock.Mock(poll=mock.Mock(return_value="192.0.2.5" if on_wifi else None)),
                                  device=mock.Mock())
            with mock.patch.object(prompts, "find_ssid", return_value=setup), \
                 mock.patch.object(names, "setup_networks", return_value=("tasmota-ABCDEF-",)), \
                 mock.patch.object(join, "configure_device_wifi") as configure, \
                 mock.patch.object(join, "locate_device") as locate, \
                 mock.patch.object(output, "tell"):
                hub.device_back_on_wifi(ctx)
            self.assertEqual(configure.called, expected == "configure", (on_wifi, setup))
            self.assertEqual(locate.called, expected == "locate", (on_wifi, setup))
            if expected == "configure":
                configure.assert_called_once_with(ctx, setup, join.SETTINGS_LOST)
            # On the network is not answering yet: switched back on, the device
            # answers ping before its web server is up.
            ctx.device.wait_reachable.assert_called_once()


class BegunByAnEarlierVersionTests(unittest.TestCase):
    """A run of 1.2.0 carried on by this version: it had no D5 (ESPHome's
    bootloader), which needs the device as it is before the commit."""

    def ctx(self, done=(), e3=None):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        state = RunState.open(Path(directory.name))
        state.set_input("device_kind", "sonoff-s60")
        for step in done:
            state.mark(step, "done")
        if e3:
            state.mark("E3", e3)
        return SimpleNamespace(state=state)

    def bootloader(self, ctx):
        from unittest import mock
        with mock.patch.object(hub, "run_plan", return_value={"plan": "ran"}) as plan, \
             mock.patch.object(hub, "sonoff_layout_back"), mock.patch.object(output, "say"):
            result = hub.step_bootloader(ctx)
        return result, plan.called

    def test_d5_before_the_commit_writes_it(self):
        self.assertEqual(self.bootloader(self.ctx(["D4", "E1", "E2"])), ({"plan": "ran"}, True))

    def test_d5_once_the_commit_began_leaves_sonoffs(self):
        for e3 in (ATTEMPTED, "done"):
            ctx = self.ctx(["D4", "E1", "E2"], e3=e3)
            result, planned = self.bootloader(ctx)
            self.assertFalse(planned)
            self.assertIn("skipped", result)
            self.assertEqual(ctx.state.input("bootloader_kept"), "sonoff")
            self.assertTrue(ctx.state.input("startup_unproven"))

    def restored(self, unproven, current=True):
        """step_restore: whether the Wi-Fi was proven, the runner given the
        startup firmware, and the flags the restore server was started with;
        `current`, whether the Wi-Fi proves the startup firmware this release
        publishes rather than an earlier one."""
        from unittest import mock
        ctx = self.ctx()
        if unproven:
            ctx.state.set_input("startup_unproven", True)
        runner = mock.Mock(run=mock.Mock(return_value=(0, "")))
        given = []
        ctx.phase_runner = lambda with_recovery=True: given.append(with_recovery) or runner
        with mock.patch.object(hub_commit, "conversion_wifi", return_value=current) as wifi, \
                mock.patch.object(hub_commit, "already_official_safeboot", return_value=False), \
                mock.patch.object(output, "say"):
            self.assertEqual(hub_commit.step_restore(ctx), {"restore": 0})
        return wifi.called, given[0], runner.run.call_args.kwargs["extra_flags"]

    def test_g1_over_official_safeboot_already_does_nothing(self):
        # Carried on from a run past S1 ("committed"): the helper wrote the
        # official Safeboot, and no startup firmware was ever on the device.
        from unittest import mock
        ctx = self.ctx()
        ctx.phase_runner = mock.Mock()
        with mock.patch.object(tasmota, "verify_safeboot", return_value=(True, "")), \
                mock.patch.object(hub_commit, "conversion_wifi") as wifi, mock.patch.object(output, "say"):
            self.assertEqual(hub_commit.step_restore(ctx), {"restore": "already official"})
        ctx.phase_runner.assert_not_called()
        wifi.assert_not_called()

    def test_whether_it_is_official_already_is_no_if_the_device_cannot_say(self):
        from unittest import mock
        for answer in ((False, "differs"), device.DeviceError("no Berry console"), OSError("timed out")):
            with self.subTest(answer=answer), mock.patch.object(
                    tasmota, "verify_safeboot", **({"side_effect": answer} if isinstance(answer, Exception)
                                                   else {"return_value": answer})):
                self.assertFalse(hub_commit.already_official_safeboot(self.ctx()))

    def test_g1_proves_the_startup_firmware_it_writes_over(self):
        self.assertEqual(self.restored(unproven=False), (True, True, ["--i-confirm-normal-app-is-stable"]))

    def test_g1_on_a_run_begun_by_1_2_0_goes_without(self):
        # 1.2.0's startup firmware is not one this checkout can rebuild: no
        # Wi-Fi details would ever prove it, and the run stopped there for good.
        self.assertEqual(self.restored(unproven=True),
                         (False, False, ["--i-confirm-normal-app-is-stable", "--recovery-unproven"]))

    def test_g1_on_a_run_whose_startup_firmware_an_earlier_release_published_goes_without(self):
        # Proven by that release's image, kept for it; the bundle holds this one's.
        self.assertEqual(self.restored(unproven=False, current=False),
                         (True, False, ["--i-confirm-normal-app-is-stable", "--recovery-unproven"]))

    def gate(self, checks):
        """G1's check that the device runs official Tasmota, given what each ask of
        the device gives: (whether it passed, and how many times it was asked)."""
        from unittest import mock
        ctx = self.ctx()
        ctx.device = mock.Mock()
        runner = mock.Mock(run=mock.Mock(return_value=(0, "")))
        ctx.phase_runner = lambda with_recovery=True: runner
        with mock.patch.object(hub_commit, "conversion_wifi"), mock.patch.object(output, "say"), \
                mock.patch.object(hub_commit, "already_official_safeboot", return_value=False):
            hub_commit.step_restore(ctx)
        gate = runner.run.call_args.kwargs["confirm"]
        with mock.patch.object(tasmota, "verify_app", side_effect=checks) as asked, \
             mock.patch.object(output, "say"), mock.patch.object(output, "tell"):
            return gate("restore"), asked.call_count

    def test_g1s_check_dropped_by_the_network_is_asked_again(self):
        # Seen in the fault suite: a blip as G1 asked stopped the step, saying
        # swapping the startup firmware was only safe under official Tasmota.
        reset = ConnectionResetError(104, "Connection reset by peer")
        self.assertEqual(self.gate([reset, (True, "")]), (True, 2))
        self.assertEqual(self.gate([reset] * 5), (False, 3))

    def test_g1s_check_refused_stops_at_once(self):
        self.assertEqual(self.gate([(False, "app0 on the device no longer matches the pinned image")]), (False, 1))
        self.assertEqual(self.gate([device.DeviceError("no Berry console")]), (False, 1))

    def verified(self, kept, template=True, table="aa"):
        from unittest import mock
        ctx = self.ctx()
        self.state = ctx.state
        if kept:
            ctx.state.set_input("bootloader_kept", "sonoff")
        artifacts = {"target_table": {"sha256": "aa"}, "safeboot": {"size": 1, "sha256": "bb"},
                     "app": {"size": 1, "sha256": "cc"}}
        hashes = {safeboot_migration.TABLE_OFFSET: table, safeboot_migration.SAFEBOOT_OFFSET: "bb", safeboot_migration.APP0_OFFSET: "cc",
                  0: "sonoffs-own"}
        ctx.manifest_path = Path("unused")
        ctx.device = mock.Mock(sha_region=lambda address, length: hashes[address])
        with mock.patch.object(tasmota, "load_manifest", return_value={"artifacts": artifacts}), \
             mock.patch.object(tasmota, "template_in_place",
                               side_effect=lambda *_, fallback=True: template is True
                               or (template == "fallback" and not fallback)), \
             mock.patch.object(tasmota, "give_template") as given, \
             mock.patch.object(output, "say"), mock.patch.object(output, "tell"):
            results = tasmota.step_verify(ctx)
        self.given = given.called
        self.sent = [c.args[0] for c in ctx.device.command.call_args_list]
        return results

    def test_h1_takes_the_kept_bootloader(self):
        self.assertEqual(sorted(self.verified(kept=True)), ["app0", "safeboot", "table"])

    def test_h1_sets_the_fallback_alone_on_a_device_converted_before(self):
        # Seen: a converted device restarted six times in a row went over to
        # Tasmota's fallback module, Generic, and switched nothing.
        self.verified(kept=True, template="fallback")
        self.assertFalse(self.given)  # no restart for it
        self.assertEqual(self.sent, ["Module2 0"])

    def test_h1_puts_the_devices_template_in_again_without_it(self):
        # Seen: a run completed on a device with none, which switched nothing.
        self.verified(kept=True)
        self.assertFalse(self.given)
        self.verified(kept=True, template=False)
        self.assertTrue(self.given)
        self.assertIs(self.state.data["captures"].get("H1.template_again"), True)   # for the report

    def test_h1_takes_no_table_but_this_runs_or_tasmotas_own(self):
        # Tasmota's own: committed by a version before the identity was kept.
        self.assertTrue(self.verified(kept=True, table=tasmota.OFFICIAL_TABLE_SHA256)["table"]["match"])
        with self.assertRaisesRegex(errors.Abort, "does not match the official firmware files"):
            self.verified(kept=True, table="dd")

    def test_h1_otherwise_wants_esphomes(self):
        with self.assertRaises(errors.Abort):
            self.verified(kept=False)


if __name__ == "__main__":
    unittest.main()

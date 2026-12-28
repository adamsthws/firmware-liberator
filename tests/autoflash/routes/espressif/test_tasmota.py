"""Official Tasmota's steps (tools/autoflash/routes/espressif/tasmota.py):
official Tasmota installed, seen and configured, Tasmota put back on its own
safeboot (T1), and an earlier release updated from its safeboot (U5, U6)."""
import dataclasses
import shutil
import tempfile
import time
import types
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.routes.espressif.test_espressif import RouteTestCase
from tools.autoflash import detect, errors, join, kinds, names, output, prompts, routes, runs
from tools.autoflash.routes import espressif, resend, update
from tools.autoflash.routes.espressif import evidence, tasmota
from tools.autoflash.device import DeviceError, NeedsPassword, UploadRefused
from tools.autoflash.state import RunState
from tools.espressif.tasmota_release import OFFICIAL_TASMOTA_VERSION, BundleError

RESTART_TASMOTA = tasmota.restart.restart_tasmota   # as RejoinTests stands it in


class PrepareUpdateTests(RouteTestCase):
    """Before a device converted on an earlier release is updated in the same
    run, its bundle is built again of this release (prepare_update)."""

    def prepare(self, *, own_bundle=False, fetched=True):
        ctx = self.ctx(run=f"prepare-{own_bundle}-{fetched}", device_kind="sonoff-s60")
        ctx.manifest_path = Path(tempfile.mkdtemp()) / "manifest.json"
        self.addCleanup(shutil.rmtree, ctx.manifest_path.parent, ignore_errors=True)
        default = ctx.manifest_path if not own_bundle else Path("/elsewhere/manifest.json")
        with mock.patch.object(espressif.bundle, "default_manifest", return_value=default), \
                mock.patch.object(espressif.bundle, "build_official",
                                  side_effect=None if fetched else BundleError("offline")) \
                as built, mock.patch.object(output, "say"):
            return tasmota.prepare_update(ctx), built

    def test_the_bundle_is_built_again_of_this_release(self):
        prepared, built = self.prepare()
        self.assertTrue(prepared)
        self.assertIsNone(built.call_args.kwargs.get("release"))   # this release's, not the device's

    def test_not_a_bundle_of_the_persons_own(self):
        prepared, built = self.prepare(own_bundle=True)
        self.assertFalse(prepared)
        built.assert_not_called()

    def test_this_release_not_fetched_leaves_the_device_on_its_own(self):
        self.assertFalse(self.prepare(fetched=False)[0])


class TasmotaUpdateTests(RouteTestCase):
    """Official Tasmota of an earlier release than the one this tool installs
    is offered that one, uploaded to its safeboot as F2 uploads it; any
    other Tasmota is not."""

    def settle(self, release, *, given=None, answer=0, run="run"):
        ctx = self.ctx(given=given, run=run, device_kind="sonoff-s60")
        with mock.patch.object(routes.source, "find_current_firmware", return_value="tasmota"), \
                mock.patch.dict(update.RELEASE, tasmota=lambda ctx: release), \
                mock.patch.object(routes, "sonoff_backup_exists", return_value=True), \
                mock.patch.object(prompts, "ask_choice", return_value=answer) as asked:
            route = routes.settle_route(ctx)
        self.addCleanup(routes.apply_target, "tasmota", "sonoff")
        return ctx, route, (asked.call_args.args[1] if asked.called else None)

    def test_an_earlier_release_is_offered_the_one_this_tool_installs(self):
        with mock.patch.object(prompts, "section") as shown:
            ctx, route, offered = self.settle("15.6.0")
        # Said on its option alone: no line above the options on it, nor a heading.
        shown.assert_not_called()
        self.assertEqual(offered, [f"Tasmota, update to {OFFICIAL_TASMOTA_VERSION}", "ESPHome",
                                   "Sonoff (eWeLink)"])
        self.assertEqual(route, ("tasmota", "outdated"))
        self.assertEqual([step for step, _, _ in routes.steps_of(ctx.state)], ["A0", "A3", "A5", "U5", "U6"])
        self.assertEqual(update.versions(ctx), ("15.6.0", OFFICIAL_TASMOTA_VERSION))
        self.assertTrue(runs.device_runs_tasmota(ctx.state))

    def test_asked_for_on_the_command_line_it_is_updated_unasked(self):
        _, route, offered = self.settle("15.6.0", given="tasmota")
        self.assertEqual((route, offered), (("tasmota", "outdated"), None))

    def test_leaving_it_is_leaving_any_tasmota(self):
        _, route, _ = self.settle("15.6.0", answer=1)
        self.assertEqual(route, ("esphome", "tasmota"))

    def test_this_release_or_anyones_own_build_is_kept_as_it_is(self):
        # Its meter checked instead (rerun_on_tasmota), as ever.
        for why, release in (("this release", OFFICIAL_TASMOTA_VERSION), ("not official", None)):
            with self.subTest(why):
                with self.assertRaisesRegex(routes.NothingToDo, "already runs Tasmota"):
                    self.settle(release, given="tasmota", run=why)

    def test_its_release_is_read_from_an_official_builds_version_alone(self):
        for version, release in (("15.6.0(release-tasmota32)", "15.6.0"), ("16.0.0 (release-tasmota32)", "16.0.0"),
                                 ("15.6.0.1(f5b34a2-bluetooth)", None), ("16.0.0(release-safeboot)", None),
                                 ("14.0.0(tasmota32c3-mine)", None)):
            ctx = SimpleNamespace(device=SimpleNamespace(firmware_version=lambda version=version: version))
            self.assertEqual(update.tasmota_release(ctx), release, version)
        # No version at all is a device that did not answer, not another's build.
        with self.assertRaises(update.NoAnswer):
            update.tasmota_release(SimpleNamespace(device=SimpleNamespace(firmware_version=lambda: "")))

    def test_it_waits_for_the_safeboot_and_gives_up_with_nothing_changed(self):
        clock = [0.0]
        with mock.patch.object(tasmota.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(tasmota.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)):
            ctx, _ = self.outdated_tasmota(safeboot_after=10)
            with mock.patch.object(tasmota, "install_official", return_value=("uploaded", "rejoined the network")):
                tasmota.step_tasmota_update(ctx)   # ten looks, 3 s apart: within the wait
            ctx, _ = self.outdated_tasmota(safeboot_after=1000)
            with mock.patch.object(tasmota, "install_official") as installed, \
                    self.assertRaisesRegex(errors.Abort, "did not switch to its safeboot. Nothing was changed"):
                tasmota.step_tasmota_update(ctx)
            installed.assert_not_called()

    def outdated_tasmota(self, safeboot_after=1):
        """A Tasmota that goes to its safeboot on Restart 3, after `safeboot_after` asks."""
        commands = []
        asks = iter([False] * safeboot_after + [True] * 100)
        device = SimpleNamespace(is_safeboot=lambda: next(asks),
                                 command=lambda text, timeout=None: commands.append(text) or {})
        ctx = self.ctx(source="outdated", firmware="tasmota", update_from="15.6.0",
                       update_to=OFFICIAL_TASMOTA_VERSION)
        ctx.device = device
        return ctx, commands

    def test_it_is_switched_to_its_safeboot_and_given_this_release_there(self):
        ctx, commands = self.outdated_tasmota()
        with mock.patch.object(tasmota, "install_official", return_value=("uploaded", "rejoined the network")) \
                as installed, mock.patch.object(tasmota.time, "sleep"):
            result = tasmota.step_tasmota_update(ctx)
        self.assertEqual(commands, ["Restart 3"])
        self.assertEqual(installed.call_args.args[1].name, "tasmota32c3.bin")
        self.assertEqual(result["outcome"], "rejoined the network")

    def test_left_on_its_safeboot_it_is_given_it_from_there(self):
        ctx, commands = self.outdated_tasmota(safeboot_after=0)
        with mock.patch.object(tasmota, "install_official", return_value=("uploaded", "rejoined the network")):
            tasmota.step_tasmota_update(ctx)
        self.assertEqual(commands, [])

    def test_one_that_lost_its_settings_is_left_to_the_person(self):
        ctx, _ = self.outdated_tasmota()
        with mock.patch.object(tasmota, "install_official", return_value=("uploaded", "raised its own network")), \
                mock.patch.object(tasmota.time, "sleep"), self.assertRaisesRegex(errors.Abort, "lost its settings"):
            tasmota.step_tasmota_update(ctx)

    def test_the_check_waits_for_the_new_release_then_checks_the_motors_rule_and_the_meter(self):
        ctx, _ = self.outdated_tasmota()
        answers = iter(["15.6.0", None, OFFICIAL_TASMOTA_VERSION])
        with mock.patch.dict(update.RELEASE, tasmota=lambda ctx: next(answers)), \
                mock.patch.object(tasmota, "calibrate_tasmota_meter", return_value={"changed": False}) as meter, \
                mock.patch.object(tasmota.motor, "set_up_tasmota", return_value={"motor": "set up"}), \
                mock.patch.object(time, "sleep"):
            result = tasmota.step_tasmota_updated(ctx)
        self.assertEqual(result["motor"], "set up")
        self.assertEqual((result["to"], result["meter"]), (OFFICIAL_TASMOTA_VERSION, {"changed": False}))
        meter.assert_called_once()

    def test_a_try_cut_off_is_judged_by_the_release_it_runs(self):
        ctx, _ = self.outdated_tasmota()
        for release, finished in ((OFFICIAL_TASMOTA_VERSION, True), ("15.6.0", False), (None, None)):
            with mock.patch.dict(update.RELEASE, tasmota=lambda ctx, release=release: release):
                self.assertIs(evidence.ATTEMPTED_EVIDENCE["U5"](ctx)[0], finished, release)
                self.assertIs(espressif.STEP_VERIFIERS["U5"](ctx)[0], finished is not False, release)


class TasmotaBackTests(unittest.TestCase):
    """T1: a device on Tasmota's own safeboot, its Tasmota missing, given
    official Tasmota back - its settings kept - before going on."""

    def back(self, *, safeboot=True, starts=False, outcome="rejoined the network",
             found=("tasmota", "tasmota-abcdef", "s60"), wants_password=False):
        from types import SimpleNamespace
        from unittest import mock
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        state = RunState.open(Path(directory.name))
        state.set_input("device_kind", "sonoff-s60")
        ctx = SimpleNamespace(state=state, dry_run=False, web_password=None,
                              finder=mock.Mock(poll=mock.Mock(return_value=True)),
                              device=mock.Mock(host="192.0.2.50", is_safeboot=mock.Mock(return_value=safeboot),
                                               wants_password=mock.Mock(return_value=wants_password)))
        with mock.patch.object(tasmota, "install_official", return_value=("http:9s", outcome)) as install, \
             mock.patch.object(tasmota, "tasmota_started_again", return_value=starts), \
             mock.patch.object(detect, "tasmota", **({"side_effect": found} if isinstance(found, list)
                                                    else {"return_value": found})), \
             mock.patch.object(tasmota.unlock, "ask_web_password") as self.asked_password, \
             mock.patch.object(time, "sleep"), \
             mock.patch.object(prompts, "section"), mock.patch.object(output, "say"):
            result = tasmota.step_tasmota_back(ctx)
        return result, install.called, ctx.state

    def test_its_web_password_is_asked_for_only_if_it_wants_one(self):
        self.back(wants_password=True)
        self.asked_password.assert_called_once()
        self.back(wants_password=None)   # not answering: nothing to ask yet
        self.asked_password.assert_not_called()

    def test_back_but_too_busy_ever_to_say_its_template(self):
        with self.assertRaisesRegex(errors.Abort, "not set up as a device this tool converts"):
            self.back(found=[detect.Unreadable("192.0.2.50")] * 4)

    def test_put_back_and_found_as_before(self):
        result, installed, state = self.back()
        self.assertTrue(installed)
        self.assertEqual(result["name"], "tasmota-abcdef")
        self.assertEqual(state.input("device_kind"), "s60")

    def started(self, versions, refused=False):
        """tasmota_started_again, the device's version each look in turn, 3 s apart."""
        from types import SimpleNamespace
        from unittest import mock
        clock = [1000.0]
        answers = iter(versions)
        device = mock.Mock(firmware_version=lambda: next(answers, versions[-1]))
        if refused:
            device.start_app.side_effect = device.DeviceError("refused")
        with mock.patch.object(time, "monotonic", side_effect=lambda: clock[0]), \
             mock.patch.object(time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)), \
             mock.patch.object(output, "say"):
            started = tasmota.tasmota_started_again(SimpleNamespace(device=device))
        self.started_app = device.start_app.called
        return started

    def test_its_own_starts(self):
        self.assertTrue(self.started(["15.6.0(release-safeboot)", "", "16.0.0(release-tasmota32)"]))
        self.assertTrue(self.started_app)   # asked to, as the safeboot's page switch does

    def test_the_safeboot_answering_as_it_restarts_is_not_the_end(self):
        self.assertTrue(self.started(["15.6.0(release-safeboot)"] * 3 + ["16.0.0(release-tasmota32)"]))

    def test_silence_while_it_starts_is_not_the_end(self):
        self.assertTrue(self.started([""] * 15 + ["16.0.0(release-tasmota32)"]))

    def test_none_starts_it_is_back_on_its_safeboot(self):
        self.assertFalse(self.started(["15.6.0(release-safeboot)"]))

    def test_the_request_refused(self):
        self.assertFalse(self.started(["15.6.0(release-safeboot)"], refused=True))

    def test_its_own_started_again_is_not_replaced(self):
        # Switched to its safeboot by hand, its Tasmota unharmed: never an
        # upload over it - perhaps a newer Tasmota than the one pinned here.
        result, installed, _ = self.back(starts=True)
        self.assertFalse(installed)
        self.assertEqual(result["app_upload"], "started again")

    def test_back_already_is_not_sent_again(self):
        _, installed, _ = self.back(safeboot=False)
        self.assertFalse(installed)

    def test_back_but_not_a_device_this_tool_converts(self):
        with self.assertRaisesRegex(errors.Abort, "not set up as a device this tool converts"):
            self.back(found=None)

    def test_back_but_its_settings_gone(self):
        with self.assertRaisesRegex(errors.Abort, "lost its settings"):
            self.back(outcome="raised its setup network tasmota-ABCDEF-1234")


class RestartAfterUploadTests(unittest.TestCase):
    def restart(self, command, restarted=True):
        """restart_after_upload with Restart 1 answered by `command`, at 100 s
        on a clock it moves: what it returned, the waits for the restart
        (until_restarted's keywords), and what it told."""
        clock, self.waited = [100.0], []
        ctx = SimpleNamespace(device=SimpleNamespace(host="192.0.2.50", command=lambda text, timeout=None:
                                                     command(clock)))

        def until_restarted(*_args, **kwargs):
            self.waited.append(kwargs)
            return restarted
        with mock.patch.object(tasmota.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(tasmota.restart, "read_boot", return_value=("t", 10)), \
                mock.patch.object(tasmota.restart, "until_restarted", side_effect=until_restarted), \
                mock.patch.object(output, "tell") as told:
            result = tasmota.restart_after_upload(ctx)
        self.told = [str(c.args[0]) for c in told.call_args_list]
        return result

    def test_it_was_asked_before_its_command_was_answered(self):
        # Restart 1 cut off by the restart it asked for, its 10 s spent: the
        # restart is looked for from before the command, not after it.
        def command(clock):
            clock[0] += 10.0
            raise OSError("timed out")
        self.assertTrue(self.restart(command))
        self.assertEqual(self.waited, [{"back": None, "since": 100.0}])
        # Not answering, the person is asked to switch it off and on.
        self.assertEqual(self.told, ["    The device is not answering: switch it off and on - it is safe now."])

    def test_it_says_whether_it_was_seen_to_restart(self):
        # Asked, and never gone: not restarted, which the loop restarts
        # again before it sends (resend.until_taken).
        self.assertFalse(self.restart(lambda _clock: "{}", restarted=False))
        self.assertEqual(self.told, [])

    def test_a_restart_refused_for_want_of_its_password_asks_for_it_and_asks_again(self):
        asked = []

        def command(_clock):
            asked.append("Restart 1")
            if len(asked) == 1:
                raise NeedsPassword("192.0.2.50", False)
            return "{}"
        with mock.patch.object(tasmota.unlock, "ask_web_password") as password:
            self.assertTrue(self.restart(command))
        password.assert_called_once()
        self.assertEqual(len(asked), 2)
        self.assertEqual(self.told, [], "not told it does not answer")


class ConfigureStepTests(unittest.TestCase):
    """F4 rebuilds Tasmota's settings from its own defaults before anything else."""

    # Seconds a restarting command (Reset 4, the template's Backlog) takes to
    # be answered, on the console's `clock`: Tasmota can restart before then.
    SLOW = 7.0

    @classmethod
    def console(cls, sent, hostname=None, takes=True, clock=None):
        """A Tasmota's console, recording what it is `sent`: set up as F4 sets
        it once the commands after the reset are in (if it `takes` them). On
        `clock` ([seconds]), a restarting command is answered SLOW late."""
        import json
        settled = {"Template": json.loads(kinds.SONOFF_S60.tasmota_template()),
                   "Module": {"Module": {"0": "Sonoff-S60"}}, "Status": {"Status": {"SaveData": 1}},
                   "Hostname": {"Hostname": hostname}, "Module2": {"Module2": {"0": "Sonoff-S60"}}}

        def command(c, timeout=None):
            sent.append(c)
            if clock is not None and (c == "Reset 4" or c.startswith("Backlog")):
                clock[0] += cls.SLOW
            return settled.get(c) if takes and any("Module 0" in s for s in sent) else None
        return command

    def test_reset_4_comes_first_and_keeps_the_wifi(self):
        from types import SimpleNamespace
        from unittest import mock
        sent, waits, clock = [], [], [500.0]
        # A Tasmota that does not take the name and template at the reset's save.
        device = SimpleNamespace(wait_reachable=lambda **_: None, started_at=lambda: "t",
                                 uptime_seconds=lambda: 10, wait_for_reboot=lambda **kw: waits.append(kw) or 1.0,
                                 command=self.console(sent, clock=clock), is_safeboot=lambda: False,
                                 at_next_save=lambda commands, timeout=None: False)
        inputs = {"product_model": "S60TPF", "device_kind": "sonoff-s60"}
        state = SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__)
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: "192.0.2.51"), device=device, state=state)
        with mock.patch.object(output, "say") as said, \
                mock.patch.object(tasmota.time, "monotonic", side_effect=lambda: clock[0]):
            result = tasmota.step_configure(ctx)
        writes = [command for command in sent if " " in command]  # not the questions first
        self.assertEqual(writes[0], "Reset 4")
        # Each restart told from its boot before, and from when it was asked:
        # before the command, not once its answer came.
        self.assertEqual(waits[0], {"timeout": 180, "started_at": "t", "before": 10, "since": 500.0})
        self.assertEqual(waits[1]["since"], 500.0 + self.SLOW)   # the template's, after the reset's
        self.assertEqual(writes[1:3], ["SaveData 1", f"Template {kinds.SONOFF_S60.tasmota_template()}"])
        self.assertIn("Sonoff-S60", " ".join(str(c.args[0]) for c in said.call_args_list))
        self.assertEqual(result["wifi_route"], "joined by itself")
        self.assertIn("joined your Wi-Fi by itself", " ".join(str(c.args[0]) for c in said.call_args_list))

    def test_it_is_named_as_every_converted_tasmota_with_one_restart(self):
        # tasmota-abcdef, whatever the device: its own network takes the name too.
        from types import SimpleNamespace
        from unittest import mock
        sent = []
        device = SimpleNamespace(wait_reachable=lambda **_: None, started_at=lambda: "t",
                                 uptime_seconds=lambda: 10, wait_for_reboot=lambda **_: 1.0,
                                 command=self.console(sent, "tasmota-abcdef"), is_safeboot=lambda: False,
                                 at_next_save=lambda commands, timeout=None: False)
        inputs = {"product_model": "S60TPF", "device_mac": "12:34:56:ab:cd:ef", "device_kind": "sonoff-s60"}
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: "192.0.2.51"), device=device,
                              state=SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__))
        with mock.patch.object(output, "say"):
            result = tasmota.step_configure(ctx)
        # Its Wi-Fi kept awake too (SetOption127), taken as it rejoins after the restart.
        self.assertIn("Backlog Hostname tasmota-abcdef; DeviceName tasmota-abcdef; SetOption127 1; "
                      "Module2 0; Module 0", sent)
        self.assertEqual(result["restarts"], 2)

    def test_a_tasmota_in_use_that_lost_its_template_keeps_its_settings(self):
        # Its MQTT, say, set up since it was converted: Reset 4 would erase it.
        from types import SimpleNamespace
        from unittest import mock
        sent = []
        device = SimpleNamespace(wait_reachable=lambda **_: None, started_at=lambda: "t",
                                 uptime_seconds=lambda: 10, wait_for_reboot=lambda **_: 1.0,
                                 command=self.console(sent, "tasmota-abcdef"), is_safeboot=lambda: False,
                                 at_next_save=lambda commands, timeout=None: self.fail("hooked to a reset"))
        inputs = {"product_model": "S60TPF", "device_mac": "12:34:56:ab:cd:ef", "source": "untemplated",
                  "device_kind": "sonoff-s60"}
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: "192.0.2.51"), device=device,
                              state=SimpleNamespace(input=inputs.get))
        with mock.patch.object(output, "say"):
            result = tasmota.step_configure(ctx)
        self.assertNotIn("Reset 4", sent)
        # Its name too: the one it was given since is kept.
        self.assertIn("Backlog Hostname tasmota-abcdef; Module2 0; Module 0", sent)
        self.assertEqual(result["template"], "applied")

    def test_tasmotas_fallback_module_counts_as_part_of_the_template(self):
        # Generic as the fallback: six quick restarts and the device switches nothing.
        import json
        from types import SimpleNamespace
        template = kinds.SONOFF_S60.tasmota_template()
        answers = {"Template": json.loads(template), "Module": {"Module": {"0": "Sonoff-S60"}},
                   "Status": {"Status": {"SaveData": 1}}, "Module2": {"Module2": {"1": "ESP32C3"}}}
        device = SimpleNamespace(command=lambda c, timeout=None: answers.get(c))
        self.assertFalse(tasmota.template_in_place(device, template))
        self.assertTrue(tasmota.template_in_place(device, template, fallback=False))
        answers["Module2"] = {"Module2": {"0": "Sonoff-S60"}}
        self.assertTrue(tasmota.template_in_place(device, template))

    def test_the_template_given_is_asked_for_only_once_the_device_is_back(self):
        import json
        from types import SimpleNamespace
        template = kinds.SONOFF_S60.tasmota_template()
        events = []
        answers = {"Template": json.loads(template), "Module": {"Module": {"0": "Sonoff-S60"}},
                   "Status": {"Status": {"SaveData": 1}}, "Module2": {"Module2": {"0": "Sonoff-S60"}}}
        clock = [500.0]

        def command(c, timeout=None):
            events.append(c)
            if c.startswith("Backlog"):
                clock[0] += self.SLOW   # answered late: the ask's time is read before it
            return answers.get(c)
        device = SimpleNamespace(started_at=lambda: "t", uptime_seconds=lambda: 10,
                                 wait_for_reboot=lambda **kwargs: events.append(("restarted", kwargs)),
                                 wait_reachable=lambda **_: events.append("answers"), command=command)
        with mock.patch.object(output, "say"), mock.patch.object(
                output, "event", side_effect=lambda name, **fields: events.append((name, fields))), \
                mock.patch.object(tasmota.time, "monotonic", side_effect=lambda: clock[0]):
            tasmota.give_template(device, template, None)
        backlog = events.index("Backlog Module2 0; Module 0")
        # Told as it is sent, before the restart that keeps it: where a
        # double's second comes at F4 (the Espressif fault suite's AGAIN_AT).
        # Its restart told from its boot before, and from when it was asked.
        self.assertEqual(events[backlog + 1:backlog + 5],
                         [("phase", {"phase": "template", "by": "commands"}),
                          ("restarted", {"timeout": 180, "started_at": "t", "before": 10, "since": 500.0}),
                          "answers", "Template"])

    def test_a_template_not_kept_stops_the_step(self):
        # Seen: a run completed on a device left with no template, which
        # switched nothing - Home Assistant showed its restart button alone.
        from types import SimpleNamespace
        from unittest import mock
        device = SimpleNamespace(wait_reachable=lambda **_: None, started_at=lambda: "t",
                                 uptime_seconds=lambda: 10, wait_for_reboot=lambda **_: 1.0,
                                 command=self.console([], "tasmota-abcdef", takes=False),
                                 is_safeboot=lambda: False, at_next_save=lambda commands, timeout=None: False)
        inputs = {"product_model": "S60TPF", "device_mac": "12:34:56:ab:cd:ef", "device_kind": "sonoff-s60"}
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: "192.0.2.51"), device=device,
                              state=SimpleNamespace(input=inputs.get))
        with mock.patch.object(output, "say"), self.assertRaises(errors.Abort):
            tasmota.step_configure(ctx)

    def test_named_and_templated_as_the_reset_saves_in_its_one_restart(self):
        # Reset 4 rebuilds Tasmota's defaults, named its own way; the name and
        # template go in as that restart saves them (a Berry driver for
        # save_before_restart), so it never comes back as tasmota-ABCDEF-1234
        # and needs no restart of its own for them.
        import json
        from types import SimpleNamespace
        from unittest import mock
        template = kinds.SONOFF_S60.tasmota_template()
        hooked, sent, reset = [], [], []
        settled = {"Template": json.loads(template), "Module": {"Module": {"0": "Sonoff-S60"}},
                   "Status": {"Status": {"SaveData": 1}}, "Hostname": {"Hostname": "tasmota-abcdef"},
                   "Module2": {"Module2": {"0": "Sonoff-S60"}}}

        def command(c, timeout=None):
            sent.append(c)
            if c == "Reset 4":
                reset.append(c)
            return settled.get(c) if reset else {"Hostname": {"Hostname": "autoflash-recovery-CDEF"}}.get(c)

        device = SimpleNamespace(wait_reachable=lambda **_: None, started_at=lambda: "t",
                                 uptime_seconds=lambda: 10, wait_for_reboot=lambda **_: 1.0,
                                 command=command, is_safeboot=lambda: False,
                                 at_next_save=lambda commands, timeout=None: hooked.append(commands) or True)
        inputs = {"product_model": "S60TPF", "device_mac": "12:34:56:ab:cd:ef", "device_kind": "sonoff-s60"}
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: "192.0.2.51"), device=device,
                              state=SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__))
        with mock.patch.object(output, "say"), mock.patch.object(tasmota, "back_after_reset") as back, \
             mock.patch.object(tasmota, "calibrate_tasmota_meter", return_value={"changed": True}), \
             mock.patch.object(output, "event") as told:
            result = tasmota.step_configure(ctx)
        # The template told as taken at the save once seen in place: not as
        # the tool sends one (give_template), where a double's second comes.
        self.assertEqual(told.call_args_list[-1], mock.call("phase", phase="template", by="save"))
        self.assertEqual(result["meter"], {"changed": True})   # calibrated after the reset, for the report
        self.assertEqual(hooked, [["Hostname tasmota-abcdef", "DeviceName tasmota-abcdef", "SetOption127 1",
                                   f"Template {template}", "Module2 0", "Module 0"]])
        self.assertEqual([c for c in sent if " " in c], ["Reset 4"])  # nothing after it
        back.assert_called_once()
        self.assertEqual(result["restarts"], 1)


    def test_tried_again_once_the_settings_are_in_place_it_resets_nothing(self):
        # A busy device took the template but answered too slowly: resetting
        # again would restart it again, every try.
        import json
        from types import SimpleNamespace
        from unittest import mock
        template = kinds.SONOFF_S60.tasmota_template()
        answers = {"Template": json.loads(template), "Module": {"Module": {"0": "Sonoff-S60"}},
                   "Status": {"Status": {"SaveData": 1}}, "Hostname": {"Hostname": "tasmota-abcdef"},
                   "Module2": {"Module2": {"0": "Sonoff-S60"}}}
        sent = []

        def command(c, timeout=None):
            sent.append(c)
            if c.startswith("Backlog Hostname "):
                answers["Hostname"] = {"Hostname": c.split()[2].rstrip(";")}
            return answers.get(c)

        device = SimpleNamespace(wait_reachable=lambda **_: None, command=command, is_safeboot=lambda: False,
                                 started_at=lambda: "t", uptime_seconds=lambda: 10,
                                 wait_for_reboot=lambda **_: 1.0, at_next_save=lambda commands, timeout=None: False)
        inputs = {"product_model": "S60TPF", "device_mac": "12:34:56:ab:cd:ef", "device_kind": "sonoff-s60"}
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: "192.0.2.51"), device=device,
                              state=SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__))
        with mock.patch.object(output, "say"):
            result = tasmota.step_configure(ctx)
        self.assertNotIn("Reset 4", sent)
        self.assertEqual(result["template"], "applied")
        # One set up before it was named so (an earlier version) is done again.
        answers["Hostname"] = {"Hostname": "tasmota-ABCDEF-1234"}
        sent.clear()
        with mock.patch.object(output, "say"), mock.patch.object(tasmota, "back_after_reset"):
            tasmota.step_configure(ctx)
        self.assertIn("Reset 4", sent)


class MotorSetUpTests(unittest.TestCase):
    """F4 sets up a device that drives a motor once its template is in place:
    its relays interlocked as Tasmota's shutter, off at power-on
    (tools/autoflash/motor.py), before the meter is calibrated; last, the
    device set to join the strongest access point as it starts, where its
    own scan finds the network (tasmota.scan_at_start)."""

    def configure(self, source, on=True):
        from types import SimpleNamespace
        from unittest import mock
        order = []
        ctx = SimpleNamespace(state=SimpleNamespace(input=lambda key: source if key == "source" else None),
                              device=None)
        with mock.patch.object(tasmota, "configure_tasmota",
                               side_effect=lambda ctx: order.append("template") or {"template": "applied"}), \
                mock.patch.object(tasmota, "give_kind_settings",
                                  side_effect=lambda ctx: order.append("settings") or {}), \
                mock.patch.object(tasmota.motor, "set_up_tasmota",
                                  side_effect=lambda ctx: order.append("motor") or {"motor": "set up"}), \
                mock.patch.object(tasmota.dry_contact, "set_up_tasmota",
                                  side_effect=lambda ctx: order.append("contact") or {"dry_contact": "follows"}), \
                mock.patch.object(tasmota.inching, "set_up_tasmota",
                                  side_effect=lambda ctx: order.append("inching") or {"inching": "carried"}), \
                mock.patch.object(tasmota.interlock, "set_up_tasmota",
                                  side_effect=lambda ctx: order.append("interlock") or {"interlock": "carried"}), \
                mock.patch.object(tasmota, "calibrate_tasmota_meter",
                                  side_effect=lambda ctx: order.append("meter") or {"changed": False}), \
                mock.patch.object(tasmota, "scan_at_start",
                                  side_effect=lambda device: order.append("scan")
                                  or tasmota.ScanAtStart(False, True, on)):
            return order, tasmota.step_configure(ctx)

    def test_after_the_template_and_before_the_meter(self):
        order, result = self.configure("sonoff")
        self.assertEqual(order, ["template", "settings", "motor", "contact", "inching", "interlock", "meter", "scan"])
        self.assertEqual(result["motor"], "set up")
        self.assertEqual(result["dry_contact"], "follows")
        self.assertEqual((result["inching"], result["interlock"]), ("carried", "carried"))
        self.assertIs(result["scan_at_start"], True)

    def test_one_not_saying_once_it_was_set_is_recorded_as_unknown(self):
        # Not "left as it was": it may be on.
        self.assertIsNone(self.configure("sonoff", on=None)[1]["scan_at_start"])

    def test_a_tasmota_in_use_keeps_its_owners_scan_setting(self):
        # As it keeps SetOption127 (WIFI_AWAKE).
        order, result = self.configure("untemplated")
        self.assertEqual(order, ["template", "settings", "motor", "contact", "inching", "interlock", "meter"])
        self.assertNotIn("scan_at_start", result)


class KindSettingsTests(unittest.TestCase):
    """F4 gives a kind's settings beyond its template (Kind.tasmota_settings),
    and sees them taken: the Dual R2's header as push buttons, a kind's
    options."""

    def device(self, modes):
        """A Tasmota answering SwitchMode1, SwitchMode2 and SetOptions with
        `modes`, which its Backlog sets: a SwitchMode as a number, a SetOption
        as ON or OFF, as Tasmota answers them."""
        from unittest import mock
        modes = dict(modes)
        sent = []

        def command(text, timeout=None):
            sent.append(text)
            if text.startswith("Backlog "):
                for setting in text[len("Backlog "):].split("; "):
                    name, value = setting.split(" ")
                    modes[name] = ("ON" if int(value) else "OFF") if name.startswith("SetOption") else int(value)
                return {}
            return {text: modes.get(text, "OFF" if text.startswith("SetOption") else 0)}
        return mock.Mock(command=mock.Mock(side_effect=command)), sent

    def run_it(self, kind, device):
        from types import SimpleNamespace
        from unittest import mock
        ctx = SimpleNamespace(state=None, device=device)
        with mock.patch.object(tasmota.kinds, "of_run", return_value=kind), \
                mock.patch.object(tasmota, "SETTINGS_LOOK", 0.0):
            return tasmota.give_kind_settings(ctx)

    def test_the_dual_r2s_header_is_set_to_push_buttons_and_seen_set(self):
        kind = tasmota.kinds.SONOFF_DUALR2
        self.assertEqual(kind.tasmota_settings(), ("SwitchMode1 3", "SwitchMode2 3"))
        device, sent = self.device({"SwitchMode1": 0, "SwitchMode2": 0})
        self.assertEqual(self.run_it(kind, device), {"kind_settings": "set"})
        self.assertIn("Backlog SwitchMode1 3; SwitchMode2 3", sent)
        self.assertEqual(sent[-2:], ["SwitchMode1", "SwitchMode2"])   # read back after

    def test_one_that_has_only_some_of_them_is_given_them_all(self):
        device, sent = self.device({"SwitchMode1": 3, "SwitchMode2": 0})
        self.assertEqual(self.run_it(tasmota.kinds.SONOFF_DUALR2, device), {"kind_settings": "set"})
        self.assertIn("Backlog SwitchMode1 3; SwitchMode2 3", sent)

    def test_one_that_has_them_already_is_left_as_it_is(self):
        device, sent = self.device({"SwitchMode1": 3, "SwitchMode2": 3})
        self.assertEqual(self.run_it(tasmota.kinds.SONOFF_DUALR2, device), {"kind_settings": "in place"})
        self.assertFalse(any(text.startswith("Backlog") for text in sent))

    def test_one_that_does_not_take_them_stops_the_step_safe_to_do_again(self):
        from unittest import mock
        device = mock.Mock(command=mock.Mock(return_value={"SwitchMode1": 0}))
        with mock.patch.object(tasmota, "SETTINGS_TAKE", 0.0), \
                self.assertRaisesRegex(tasmota.Abort, "did not take the device's settings.*safe to do this step again"):
            self.run_it(tasmota.kinds.SONOFF_DUALR2, device)

    def test_an_option_is_given_and_seen_taken_from_its_on_answer(self):
        kind = dataclasses.replace(tasmota.kinds.SONOFF_S20, tasmota_options=("SetOption1 1",))
        device, sent = self.device({})
        self.assertEqual(self.run_it(kind, device), {"kind_settings": "set"})
        self.assertIn("Backlog SetOption1 1", sent)
        self.assertEqual(sent[-1], "SetOption1")   # read back after: ON
        device, sent = self.device({"SetOption1": "ON"})
        self.assertEqual(self.run_it(kind, device), {"kind_settings": "in place"})
        self.assertEqual(sent, ["SetOption1"])

    def test_an_option_answering_on_or_off_is_its_value_one_or_zero(self):
        from unittest import mock
        for answer, value, in_force in (("ON", "1", True), ("on", "1", True), ("OFF", "0", True),
                                        ("OFF", "1", False), ("ON", "0", False), (1, "1", True), (None, "1", False)):
            with self.subTest(answer=answer, value=value):
                device = mock.Mock(command=mock.Mock(return_value={"SetOption1": answer}))
                self.assertIs(tasmota.kind_settings_in_force(device, (f"SetOption1 {value}",)), in_force)

    def test_a_kind_with_none_is_sent_nothing(self):
        from unittest import mock
        device = mock.Mock()
        for kind in (k for k in tasmota.kinds.EVERY if not k.push_button_switches and not k.tasmota_options):
            with self.subTest(kind.key):
                self.assertEqual(kind.tasmota_settings(), ())
                self.assertEqual(self.run_it(kind, device), {})
        device.command.assert_not_called()


class TasmotaScanTestCase(unittest.TestCase):
    """A Tasmota answering the commands the scan and SetOption56 take: on the
    Wi-Fi ExampleNet, which its own scan (WifiScan) lists as `self.scan`."""

    def setUp(self):
        sleep = mock.patch.object(time, "sleep")
        sleep.start()
        self.addCleanup(sleep.stop)
        self.sent = []
        self.option = "OFF"
        self.scan = [{"WiFiScan": "Scanning"}, {"WiFiScan": "Scanning"},
                     {"WiFiScan": {"NET1": {"SSId": "Neighbour"}, "NET2": {"SSId": "ExampleNet"}}}]
        self.device = SimpleNamespace(host="192.0.2.50", command=self.command, wifi_status=self.wifi_status)

    def command(self, text, timeout=None):
        self.sent.append(text)
        if text.startswith("SetOption56"):
            if text != "SetOption56":
                self.option = "ON" if text.endswith(" 1") else "OFF"
            return {"SetOption56": self.option}
        if text.startswith("WifiScan"):
            answer = self.scan.pop(0)
            if isinstance(answer, Exception):
                raise answer
            return answer
        return {}

    def lose_after_set(self, lost):
        """The answers to SetOption56 1 and the `lost` - 1 commands after it
        lost, each taken all the same."""
        command, left = self.command, [None]

        def lossy(text, timeout=None):
            reply = command(text, timeout)
            if text == "SetOption56 1":
                left[0] = lost
            if left[0]:
                left[0] -= 1
                raise OSError("timed out")
            return reply
        self.device.command = lossy

    def wifi_status(self):
        self.sent.append("Status 11")
        return {"SSId": "ExampleNet", "Signal": -58}

    def scans(self):
        return [text for text in self.sent if text.startswith("WifiScan")]


class NetworkVisibleTests(TasmotaScanTestCase):
    """Tasmota's own scan, as its start-up scan with SetOption56 sees: a hidden
    network is not in it."""

    def test_a_network_in_its_scan_is_visible(self):
        self.assertEqual(tasmota.network_visible(self.device), (True, "its network shows in its own scan"))
        self.assertEqual(self.scans(), ["WifiScan 1", "WifiScan", "WifiScan"])

    def test_a_hidden_network_is_not(self):
        self.scan[-1] = {"WiFiScan": {"NET1": {"SSId": "Neighbour"}, "NET2": {"SSId": ""}}}
        visible, seen = tasmota.network_visible(self.device)
        self.assertFalse(visible)
        self.assertIn("hidden", seen)

    def test_no_networks_found_is_not(self):
        self.scan[-1] = {"WiFiScan": "No networks found"}
        self.assertEqual(tasmota.network_visible(self.device), (False, "its own scan found no networks"))

    def test_a_scan_already_running_is_waited_out_then_started(self):
        self.scan[:0] = [{"WiFiScan": "Busy"}]
        self.assertTrue(tasmota.network_visible(self.device)[0])
        self.assertEqual(self.scans(), ["WifiScan 1", "WifiScan 1", "WifiScan", "WifiScan"])

    def test_a_request_lost_while_it_scans_is_asked_again(self):
        self.scan[1:1] = [OSError("timed out")]
        self.assertTrue(tasmota.network_visible(self.device)[0])

    def test_a_tasmota_without_the_command_is_not(self):
        self.scan[0] = {"Command": "Unknown"}
        self.assertFalse(tasmota.network_visible(self.device)[0])

    def test_a_scan_never_done_is_given_up(self):
        clock = [0.0]
        self.scan = [{"WiFiScan": "Scanning"}] * 1000
        time.sleep.side_effect = lambda seconds: clock.__setitem__(0, clock[0] + seconds)
        with mock.patch.object(time, "monotonic", side_effect=lambda: clock[0]):
            visible, seen = tasmota.network_visible(self.device)
        self.assertFalse(visible)
        self.assertIn("no result", seen)

    def test_one_not_saying_its_network_is_not(self):
        self.device.wifi_status = lambda: {}
        self.assertEqual(tasmota.network_visible(self.device), (False, "it did not say which Wi-Fi it is on"))


class OptionOnTests(TasmotaScanTestCase):
    """A SetOption read, or set and read from Tasmota's answer."""

    def test_read_and_set(self):
        self.assertIs(tasmota.option_on(self.device, "SetOption56"), False)
        self.assertIs(tasmota.option_on(self.device, "SetOption56", 1), True)
        self.assertEqual(self.sent, ["SetOption56", "SetOption56 1"])

    def test_an_answer_without_it_says_nothing(self):
        self.device.command = lambda text, timeout=None: {"Command": "Unknown"}
        self.assertIsNone(tasmota.option_on(self.device, "SetOption56"))


class ScanAtStartTests(TasmotaScanTestCase):
    """SetOption56 turned on, so Tasmota joins the strongest access point as it
    starts, only where its own scan finds the network."""

    def setUp(self):
        super().setUp()
        self.logged = []
        for patch in (mock.patch.object(output, "log_only", side_effect=self.logged.append),
                      mock.patch.object(output, "say")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_on_where_its_network_is_visible(self):
        found = tasmota.scan_at_start(self.device)
        self.assertEqual(found, tasmota.ScanAtStart(False, True, True))
        self.assertEqual(self.option, "ON")
        self.assertTrue(found.rejoins and found.turned_on)

    def test_left_off_on_a_hidden_network_and_said_in_the_log_only(self):
        self.scan[-1] = {"WiFiScan": {"NET1": {"SSId": "Neighbour"}}}
        found = tasmota.scan_at_start(self.device)
        self.assertEqual(found, tasmota.ScanAtStart(False, False, False))
        self.assertFalse(found.rejoins)
        self.assertNotIn("SetOption56 1", self.sent)
        self.assertTrue(any("left off" in line for line in self.logged))
        output.say.assert_not_called()

    def test_left_off_where_the_scan_fails(self):
        self.scan[1:] = [OSError("timed out")] * 1000
        clock = [0.0]
        time.sleep.side_effect = lambda seconds: clock.__setitem__(0, clock[0] + seconds)
        with mock.patch.object(time, "monotonic", side_effect=lambda: clock[0]):
            self.assertFalse(tasmota.scan_at_start(self.device).on)
        self.assertEqual(self.option, "OFF")

    def test_one_on_already_is_left_on_and_said_whether_it_rejoins(self):
        self.option = "ON"
        self.assertEqual(tasmota.scan_at_start(self.device), tasmota.ScanAtStart(True, True, True))
        self.scan = [{"WiFiScan": {"NET1": {"SSId": "Neighbour"}}}]
        found = tasmota.scan_at_start(self.device)
        self.assertEqual((found.on, found.rejoins), (True, False))
        self.assertNotIn("SetOption56 1", self.sent)

    def test_an_answer_lost_as_it_is_set_is_read_back(self):
        # Taken all the same: not logged as off, nor left on unknown.
        answers = {"SetOption56 1": OSError("timed out")}
        command = self.command

        def lossy(text, timeout=None):
            reply = command(text, timeout)
            if text in answers:
                raise answers.pop(text)
            return reply
        self.device.command = lossy
        self.assertEqual(tasmota.scan_at_start(self.device), tasmota.ScanAtStart(False, True, True))
        self.assertEqual(self.sent[-2:], ["SetOption56 1", "SetOption56"])
        self.assertIn("on: it joins the strongest access point as it starts.", self.logged[-1])

    def test_its_read_back_lost_too_it_is_unconfirmed(self):
        # Never taken as off, nor raised: on, maybe (turned_on, so put back).
        self.lose_after_set(2)
        found = tasmota.scan_at_start(self.device)
        self.assertEqual(found, tasmota.ScanAtStart(False, True, None))
        self.assertTrue(found.turned_on)
        self.assertFalse(found.rejoins)
        self.assertIn("may be on", self.logged[-1])


class RejoinTests(TasmotaScanTestCase):
    """Tasmota keeps to the access point it joined last, even restarted, unless
    SetOption56 has it scan for the strongest as it starts: restarted with it
    on only where its own scan finds the network, and put back off after
    only where the rejoin turned it on, once Tasmota answers."""

    def setUp(self):
        super().setUp()
        self.back, self.late = True, False
        self.reachable = True
        self.captured = {}
        self.ctx = SimpleNamespace(device=self.device,
                                   state=SimpleNamespace(capture=self.captured.__setitem__))
        self.device.wait_reachable = self.wait_reachable
        for patch in (mock.patch.object(output, "log_only"), mock.patch.object(output, "say"),
                      mock.patch.object(output, "tell"),
                      mock.patch.object(tasmota.restart, "restart_tasmota", side_effect=self.restart)):
            patch.start()
            self.addCleanup(patch.stop)

    def restart(self, device, wait=None, saying=""):
        self.sent.append("restart")
        self.reachable = self.back or self.late
        return self.back

    def wait_reachable(self, timeout=None, poll=None):
        if not self.reachable:
            raise DeviceError("192.0.2.50 did not answer within 60s")
        return 0.0

    def sent_but_reads(self):
        return [text for text in self.sent if not text.startswith(("WifiScan", "Status"))]

    def test_it_scans_as_it_restarts_then_the_option_is_put_back(self):
        self.assertEqual(tasmota.rejoin(self.ctx), join.Rejoined(-58, "tasmota-rejoined"))
        self.assertEqual(self.sent_but_reads(),
                         ["SetOption56", "SetOption56 1", "restart", "SetOption56 0", "SetOption56"])
        self.assertEqual(self.option, "OFF")
        self.assertEqual(self.captured, {})

    def test_one_that_scans_already_is_restarted_and_left_as_it_is(self):
        # As F4 leaves a Tasmota the tool set up: never turned off.
        self.option = "ON"
        self.assertEqual(tasmota.rejoin(self.ctx), join.Rejoined(-58, "tasmota-rejoined"))
        self.assertEqual(self.sent_but_reads(), ["SetOption56", "restart"])
        self.assertEqual(self.option, "ON")

    def test_on_a_hidden_network_it_is_not_restarted(self):
        # It would scan at the start, never find the network, and not return.
        self.scan[-1] = {"WiFiScan": {"NET1": {"SSId": "Neighbour"}}}
        # The advice then says why it was not (join.WEAK_SIGNAL_MOVE).
        self.assertEqual(tasmota.rejoin(self.ctx), join.Rejoined(None, "tasmota-unseen"))
        self.assertNotIn("restart", self.sent)
        self.assertNotIn("SetOption56 1", self.sent)
        self.assertEqual(self.option, "OFF")

    def test_on_a_hidden_network_one_that_scans_already_is_not_restarted_either(self):
        # Joined by its BSSID, say: restarted, it would scan, and never find it.
        self.option = "ON"
        self.scan[-1] = {"WiFiScan": {"NET1": {"SSId": "Neighbour"}}}
        self.assertEqual(tasmota.rejoin(self.ctx), join.Rejoined(None, "tasmota-unseen"))
        self.assertNotIn("restart", self.sent)
        self.assertNotIn("Restart 1", self.sent)

    def test_one_back_late_from_its_restart_is_put_back_once_it_answers(self):
        self.back, self.late = False, True   # answering again within PUT_BACK_WAIT
        self.assertEqual(tasmota.rejoin(self.ctx), join.Rejoined(None, "tasmota-not-back"))
        self.assertEqual(self.sent_but_reads()[-3:], ["restart", "SetOption56 0", "SetOption56"])
        self.assertEqual(self.option, "OFF")

    def test_one_not_back_is_not_sent_the_restore_and_it_is_said(self):
        self.back = False
        self.assertEqual(tasmota.rejoin(self.ctx), join.Rejoined(None, "tasmota-not-back"))
        self.assertEqual(self.sent_but_reads()[-1], "restart")
        self.assertEqual(self.captured, {"scan_at_start_left_on": True})
        self.assertIn("keeps SetOption56 on", output.tell.call_args.args[0])

    def test_one_not_answering_is_not_restarted_and_it_is_said(self):
        # Not the promise of a restart run again: none was made this time.
        self.device.command = mock.Mock(side_effect=OSError("timed out"))
        self.assertEqual(tasmota.rejoin(self.ctx), join.Rejoined(None, "tasmota-unanswered"))
        self.assertNotIn("restart", self.sent)

    def test_one_that_does_not_take_restart_1_is_said_not_to_have_been_asked(self):
        # Scanned and set, then Restart 1 unanswered, or answered without
        # taking it: no restart was asked, so none is said to have been
        # missed (not "tasmota-not-back").
        command = self.device.command
        for refusal in (OSError("timed out"), {"Command": "Unknown"}):
            with self.subTest(refusal=refusal):
                def restart_1(text, timeout=None, refusal=refusal):
                    if text != "Restart 1":
                        return command(text, timeout)
                    self.sent.append(text)
                    if isinstance(refusal, Exception):
                        raise refusal
                    return refusal
                self.sent, self.option = [], "OFF"
                self.scan = [{"WiFiScan": {"NET1": {"SSId": "ExampleNet"}}}]
                self.device.command = restart_1
                self.device.started = lambda: ("t", 10)
                with mock.patch.object(tasmota.restart, "restart_tasmota", RESTART_TASMOTA), \
                        mock.patch.object(tasmota.restart, "until_restarted",
                                          side_effect=AssertionError("waited for")):
                    self.assertEqual(tasmota.rejoin(self.ctx), join.Rejoined(None, "tasmota-unanswered"))
                self.assertIn("Restart 1", self.sent)
                logged = " ".join(call.args[0] for call in output.log_only.call_args_list[-3:])
                self.assertIn("did not say it would restart", logged)
                self.assertNotIn("not seen back", logged)
                self.assertEqual(self.option, "OFF")   # put back off all the same

    def test_one_that_may_have_taken_the_option_is_put_back_off_unrestarted(self):
        # Its answers to SetOption56 1 and to the read-back lost: on, maybe -
        # not restarted on it, but put back off all the same.
        self.lose_after_set(2)
        self.assertEqual(tasmota.rejoin(self.ctx), join.Rejoined(None, "tasmota-unconfirmed"))
        self.assertNotIn("restart", self.sent)
        self.assertEqual(self.sent_but_reads()[-3:], ["SetOption56", "SetOption56 0", "SetOption56"])
        self.assertEqual(self.option, "OFF")
        self.assertEqual(self.captured, {})

    def test_one_that_may_have_taken_it_and_then_says_nothing_is_said_to_maybe_keep_it(self):
        self.lose_after_set(1000)
        self.assertEqual(tasmota.rejoin(self.ctx), join.Rejoined(None, "tasmota-unconfirmed"))
        self.assertEqual(self.captured, {"scan_at_start_left_on": True})
        self.assertIn("may keep SetOption56 on", output.tell.call_args.args[0])

    def test_one_that_would_not_take_the_option_is_not_restarted_and_it_is_said(self):
        self.device.command = lambda text, timeout=None: (
            self.command(text, timeout) if text != "SetOption56 1" else {"SetOption56": "OFF"})
        self.assertEqual(tasmota.rejoin(self.ctx), join.Rejoined(None, "tasmota-unconfirmed"))
        self.assertNotIn("restart", self.sent)

    def test_stopped_as_it_restarts_the_option_is_put_back_at_once(self):
        # Ctrl-C during the restart: put back off, not waited for, and the
        # stop carried on.
        def stopped(device, wait=None, saying=""):
            self.sent.append("restart")
            raise KeyboardInterrupt
        asked = []
        command = self.device.command
        self.device.command = lambda text, timeout=None: asked.append(timeout) or command(text, timeout)
        with mock.patch.object(tasmota.restart, "restart_tasmota", side_effect=stopped):
            with self.assertRaises(KeyboardInterrupt):
                tasmota.rejoin(self.ctx)
        self.assertEqual(self.sent_but_reads()[-3:], ["restart", "SetOption56 0", "SetOption56"])
        self.assertEqual(self.option, "OFF")
        self.assertEqual(self.captured, {})
        # Each given a few seconds, not the device's own time: the stop is
        # not held up by a device that does not answer.
        self.assertEqual(asked[-2:], [tasmota.STOPPED_WAIT] * 2)

    def test_stopped_as_it_restarts_and_not_answering_it_is_said_to_keep_it(self):
        def stopped(device, wait=None, saying=""):
            self.device.command = mock.Mock(side_effect=OSError("timed out"))
            raise KeyboardInterrupt
        self.device.wait_reachable = mock.Mock(side_effect=AssertionError("waited for"))
        with mock.patch.object(tasmota.restart, "restart_tasmota", side_effect=stopped):
            with self.assertRaises(KeyboardInterrupt):
                tasmota.rejoin(self.ctx)
        self.assertEqual(self.captured, {"scan_at_start_left_on": True})
        self.assertIn("keeps SetOption56 on", output.tell.call_args.args[0])


class OfficialTasmotaSeenTests(unittest.TestCase):
    """F2 - official Tasmota is seen running only from what it says it is: a
    device restarting does not answer its page for a moment (seen in the fault
    suite taken for Tasmota, while it came back on its safeboot). Time passes
    only as it sleeps."""

    def wait(self, versions, setup=None, address="192.168.60.50", page_safeboot=False):
        """official_started with the device's version `versions` in turn, its
        setup network `setup` up, at `address` (None: not on the home
        network), its page saying safeboot where `page_safeboot`."""
        answers, last = iter(versions), [""]
        clock = [1000.0]

        def sleep(seconds):
            clock[0] += seconds

        def version():
            last[0] = next(answers)
            return last[0]

        # Its page says safeboot where its version does (Device.is_safeboot).
        device = SimpleNamespace(host="192.168.60.50", firmware_version=version,
                                 is_safeboot=lambda: page_safeboot or "safeboot" in last[0])
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: address), device=device, state=None)
        with mock.patch.object(time, "sleep", side_effect=sleep), \
             mock.patch.object(time, "monotonic", side_effect=lambda: clock[0]), \
             mock.patch.object(prompts, "find_ssid", return_value=setup), \
             mock.patch.object(names, "setup_networks", return_value=("tasmota-ABCDEF-1234",)), \
             mock.patch.object(names, "note_setup_network") as noted, \
             mock.patch.object(names, "setup_network_hint", return_value="tasmota-..."), \
             mock.patch.object(output, "say"), mock.patch.object(output, "progress"), \
             mock.patch.object(output, "progress_clear"):
            self.noted = noted
            return tasmota.official_started(ctx)

    def test_silence_is_not_tasmota(self):
        outcome = self.wait(["", "", "15.6.0(release-tasmota32)"])
        self.assertEqual(outcome, "rejoined the network")

    def test_silence_over_a_minute_is_not_the_safeboot(self):
        self.assertEqual(self.wait([""] * 60 + ["15.6.0(release-tasmota32)"]), "rejoined the network")

    def test_the_safeboot_answering_before_it_restarts_is_not_the_end(self):
        self.assertEqual(self.wait(["15.6.0(safeboot)"] * 3 + ["15.6.0(release-tasmota32)"]),
                         "rejoined the network")

    def test_still_on_the_safeboot_a_minute_on_did_not_take(self):
        self.assertIsNone(self.wait(["15.6.0(safeboot)"] * 100))

    def test_a_safeboot_that_gives_no_version_is_seen_by_its_page(self):
        self.assertIsNone(self.wait([""] * 100, page_safeboot=True))

    def test_its_own_setup_network_up_it_worked(self):
        self.assertEqual(self.wait([], setup="tasmota-ABCDEF-1234", address=None),
                         "raised its setup network tasmota-ABCDEF-1234")
        self.noted.assert_called_once()

    def test_neither_within_five_minutes_is_unseen(self):
        # resend.until_taken restarts the device, and looks again, on this.
        with self.assertRaisesRegex(resend.Unseen, "neither rejoined the network nor put up a setup network "
                                                   "\\(tasmota-...\\) within 5 minutes$"):
            self.wait([], address=None)


class InstallOfficialTests(unittest.TestCase):
    """F2 - official Tasmota sent to its safeboot through the one loop L2
    sends the installer through (resend.until_taken): refused, the safeboot
    restarted and it sent again; stalled or cut, looked for, and sent again
    where the safeboot answers still; a bounded count of sends, then left to
    the person to upload by hand."""

    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder, ignore_errors=True)
        self.app = folder / "tasmota32c3.bin"
        self.app.write_bytes(b"\xe9official")

    def install(self, uploads, found, by_hand="manual", back=True, restarted=True):
        """install_official with each upload raising `uploads` in turn (None:
        its answer came; every one after them answered), each look finding
        `found` in turn (None: the safeboot still; an exception raised), each
        restart seen where `restarted`, and the safeboot answering again after
        where `back`: its result, or the Abort it stopped on."""
        uploads, found, self.sent, self.order = list(uploads), list(found), [], []

        def upload_image(name, image, timeout=None):
            self.sent.append((name, image, timeout))
            self.order.append("send")
            if uploads and (outcome := uploads.pop(0)):
                raise outcome

        def looked(_ctx):
            self.order.append("look")
            if isinstance(found[0], BaseException):
                raise found.pop(0)
            return found.pop(0)

        def restarting(_ctx):
            self.order.append("restart")
            return restarted

        def answering(*_args, **_kwargs):
            self.order.append("back")
            return back

        ctx = SimpleNamespace(device=SimpleNamespace(host="192.0.2.50", upload_image=upload_image),
                              running_step="F2", state=None)
        with mock.patch.object(tasmota, "official_started", side_effect=looked), \
             mock.patch.object(tasmota, "restart_after_upload", side_effect=restarting) as self.restarted, \
             mock.patch.object(tasmota, "safeboot_up", side_effect=answering), \
             mock.patch.object(tasmota, "upload_or_prompt_by_hand", return_value=by_hand) as self.by_hand, \
             mock.patch.object(tasmota.images, "as_sent", side_effect=lambda _ctx, _step, image: image) as self.as_sent, \
             mock.patch.object(output, "tell") as told, mock.patch.object(output, "say"):
            try:
                result = tasmota.install_official(ctx, self.app)
            except errors.Abort as exc:
                result = exc
        self.told = [str(c.args[0]) for c in told.call_args_list]
        return result

    def test_taken_at_once_it_is_sent_once_whole_its_answer_waited_for_two_minutes(self):
        how, outcome = self.install([], ["rejoined the network"])
        self.assertTrue(how.startswith("http:"))
        self.assertEqual(outcome, "rejoined the network")
        self.assertEqual(self.sent, [("tasmota32c3.bin", b"\xe9official", 120.0)])
        self.restarted.assert_not_called()
        self.by_hand.assert_not_called()

    def test_its_image_is_spoilt_where_the_fault_suite_asks_for_f2s(self):
        self.install([], ["rejoined the network"])
        self.assertEqual(self.as_sent.call_args.args[1:], ("F2", b"\xe9official"))

    def test_refused_the_safeboot_is_restarted_and_it_sent_again(self):
        refusal = UploadRefused("Not enough space")
        _, outcome = self.install([refusal], ["rejoined the network"])
        self.assertEqual((outcome, len(self.sent)), ("rejoined the network", 2))
        self.assertEqual(self.order, ["send", "restart", "back", "send", "look"])
        self.assertEqual(self.told, ["    Tasmota's safeboot refused official Tasmota (Not enough space): restarting "
                                     "it and sending again (2 of 3)."])

    def test_a_stall_the_safeboot_took_is_not_sent_again(self):
        how, outcome = self.install([TimeoutError("stalled")], ["rejoined the network"])
        self.assertEqual((how, outcome, len(self.sent)), ("http", "rejoined the network", 1))
        self.restarted.assert_not_called()

    def test_a_stall_the_safeboot_answers_after_is_sent_again_from_a_restart(self):
        # The stall of the fault matrix: its upload begun and never finished,
        # its error latched (docs/espressif-research.md), which the restart
        # clears before the next send, not met as a refusal by it.
        stall = TimeoutError("stalled")
        how, outcome = self.install([stall], [None, "rejoined the network"])
        self.assertEqual((outcome, len(self.sent)), ("rejoined the network", 2))
        self.assertTrue(how.startswith("http:"))
        self.assertEqual(self.order, ["send", "look", "restart", "back", "send", "look"])
        self.assertEqual(self.told, ["    Still on Tasmota's safeboot, the upload cut part way: restarting it and "
                                     "sending again (2 of 3)."])

    def test_cut_and_the_device_answering_as_nothing_it_is_restarted_and_looked_for_again(self):
        # Restart 1, or the person asked to switch it off and on where it does
        # not answer (restart_after_upload); back on the safeboot, sent again.
        _, outcome = self.install([ConnectionResetError("reset")],
                                  [resend.Unseen("neither rejoined"), None, "rejoined the network"])
        self.assertEqual(outcome, "rejoined the network")
        self.assertEqual(self.order, ["send", "look", "restart", "look", "send", "look"])

    def test_answering_as_nothing_after_the_restart_too_it_stops_not_to_the_person(self):
        again = resend.Unseen("neither rejoined, again")
        result = self.install([ConnectionResetError("reset")], [resend.Unseen("neither rejoined"), again])
        self.assertIs(result, again)
        self.restarted.assert_called_once()
        self.by_hand.assert_not_called()

    def test_taken_and_the_device_answering_as_nothing_it_stops_unrestarted(self):
        # Its answer come, official Tasmota was taken: as before, the run
        # stops on it, nothing restarted.
        unseen = resend.Unseen("neither rejoined")
        self.assertIs(self.install([], [unseen]), unseen)
        self.restarted.assert_not_called()

    def test_not_taken_it_is_sent_again(self):
        _, outcome = self.install([], [None, "rejoined the network"])
        self.assertEqual((outcome, len(self.sent)), ("rejoined the network", 2))
        self.restarted.assert_not_called()

    def test_stalls_without_end_stop_after_three_sends_then_to_the_person(self):
        how, outcome = self.install([TimeoutError("stalled")] * 10, [None, None, None, "rejoined the network"])
        self.assertEqual((how, outcome, len(self.sent)), ("manual", "rejoined the network", resend.SENDS))
        gave_up = self.by_hand.call_args.args[3]
        self.assertIsInstance(gave_up, resend.GaveUp)
        self.assertIsInstance(gave_up.__cause__, TimeoutError)

    def test_refusals_without_end_stop_after_three_sends_then_to_the_person(self):
        how, _ = self.install([UploadRefused("Not enough space")] * 10, ["rejoined the network"])
        self.assertEqual((how, len(self.sent)), ("manual", resend.SENDS))
        # The last refused too, before the person uploads it, which would meet
        # any error the safeboot latched.
        self.assertEqual(self.restarted.call_count, resend.SENDS)
        self.assertEqual(self.order[-3:], ["restart", "back", "look"])
        self.assertIn("refusing it the last (Not enough space)", str(self.by_hand.call_args.args[3]))

    def test_the_last_cut_the_safeboot_is_restarted_before_the_person_uploads_it(self):
        self.install([TimeoutError("stalled")] * 10, [None, None, None, "rejoined the network"])
        self.assertEqual(self.order, ["send", "look", "restart", "back"] * resend.SENDS + ["look"])

    def test_cuts_and_refusals_without_end_stop_after_three_sends(self):
        self.install([ConnectionResetError("reset"), UploadRefused("Not enough space")] * 10,
                     [None] * 10 + ["rejoined the network"])
        self.assertEqual(len(self.sent), resend.SENDS)
        self.by_hand.assert_called_once()

    def test_an_error_that_is_no_send_failing_is_not_sent_again(self):
        # Not a refusal, a lost answer or none of it sent: a fault of the
        # tool's own, which a send again would only repeat.
        with self.assertRaises(ValueError):
            self.install([ValueError("bug")], [])
        self.assertEqual(len(self.sent), 1)
        self.by_hand.assert_not_called()

    def test_uploaded_by_hand_and_still_on_the_safeboot_it_stops(self):
        result = self.install([], [None, None, None, None])
        self.assertIsInstance(result, errors.Abort)
        self.assertIn("after it was uploaded by hand", str(result))

    def test_the_safeboot_not_back_after_a_restart_it_is_left_to_the_person(self):
        # The last resort reached from there too, saying what the device holds.
        refusal = UploadRefused("Not enough space")
        how, _ = self.install([refusal], ["rejoined the network"], back=False)
        self.assertEqual((how, len(self.sent)), ("manual", 1))
        gave_up = self.by_hand.call_args.args[3]
        self.assertEqual(str(gave_up), f"Tasmota's safeboot did not answer again after it was restarted. "
                                       f"{tasmota.OFFICIAL_LEFT}")
        self.assertIs(gave_up.__cause__, refusal)

    def test_its_restart_is_waited_for_as_the_safeboot_answering_again(self):
        ctx = SimpleNamespace()
        with mock.patch.object(tasmota, "restart_after_upload", return_value=False) as restarted, \
                mock.patch.object(tasmota, "safeboot_up", return_value=True) as up:
            taker = tasmota.safeboot_taker(ctx, "official Tasmota", tasmota.OFFICIAL_LEFT)
            self.assertFalse(taker.restart())
            self.assertTrue(taker.back())
        restarted.assert_called_once_with(ctx)
        self.assertEqual(up.call_args.kwargs, {"within": tasmota.SAFEBOOT_BACK_WITHIN})


class ByHandTests(unittest.TestCase):
    """F2's last resort, once its own sends gave up: the upload left to the
    person, and, declined, the run stopping on why the last send failed."""

    def by_hand(self, cause, uploaded=False):
        try:
            raise resend.GaveUp("Tasmota's safeboot did not take official Tasmota, sent 3 times.") from cause
        except resend.GaveUp as exc:
            gave_up = exc
        ctx = SimpleNamespace(device=SimpleNamespace(host="192.0.2.50"))
        with mock.patch.object(prompts, "confirm", return_value=uploaded), \
             mock.patch.object(output, "tell") as told, mock.patch.object(output, "transient_begin"), \
             mock.patch.object(output, "transient_end"):
            try:
                result = tasmota.upload_or_prompt_by_hand(ctx, Path("tasmota32c3.bin"), "Official Tasmota", gave_up)
            except errors.Abort as exc:
                result = exc
        self.told = [str(c.args[0]) for c in told.call_args_list]
        return result

    def test_uploaded_it_carries_on(self):
        self.assertEqual(self.by_hand(None, uploaded=True), "manual")
        self.assertEqual(self.told[0], "    Tasmota's safeboot did not take official Tasmota, sent 3 times.")
        self.assertIn("http://192.0.2.50/", " ".join(self.told))

    def test_declined_after_refusals_it_says_the_reason(self):
        stopped = self.by_hand(UploadRefused("Not enough space"))
        self.assertNotIsInstance(stopped, errors.CutOff)
        self.assertIn("refused it (Not enough space)", str(stopped))

    def test_declined_after_cuts_it_is_cut_off(self):
        self.assertIsInstance(self.by_hand(TimeoutError("stalled")), errors.CutOff)

    def test_declined_after_sends_not_taken_it_says_so(self):
        # Its cause None: the last send's answer came, the device back on its
        # safeboot.
        stopped = self.by_hand(None)
        self.assertNotIsInstance(stopped, errors.CutOff)
        self.assertIn("Official Tasmota did not take", str(stopped))


class OfficialTasmotaAgainTests(unittest.TestCase):
    """F4 finding the device on its safeboot sends official Tasmota again."""

    def test_f4_finding_the_safeboot_sends_official_tasmota_again(self):
        from types import SimpleNamespace
        from unittest import mock
        on_startup = [True]
        device = SimpleNamespace(wait_reachable=lambda **_: None, is_safeboot=lambda: on_startup[0],
                                 command=lambda c, timeout=None: None)
        inputs = {"product_model": "S60TPF", "device_kind": "sonoff-s60"}
        state = SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__)
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: "192.168.60.50"), device=device, state=state)

        def installed(ctx_, app):
            on_startup[0] = False
            return "http:20s", "rejoined the network"

        with mock.patch.object(tasmota, "install_official", side_effect=installed) as install, \
             mock.patch.object(tasmota, "template_in_place", return_value=True), \
             mock.patch.object(output, "tell"), mock.patch.object(output, "say"):
            tasmota.step_configure(ctx)
        install.assert_called_once()


class LockedWaitTests(unittest.TestCase):
    """Each wait for Tasmota or its safeboot by its version says at once that
    it wants its web password: its version unanswered, it was waited out."""

    def wait(self, wait):
        from types import SimpleNamespace
        from unittest import mock
        from tools.autoflash.device import NeedsPassword
        clock = [1000.0]

        def refused():
            raise NeedsPassword("192.168.60.50", False)
        device = SimpleNamespace(host="192.168.60.50", firmware_version=refused, is_safeboot=lambda: False,
                                 start_app=lambda: "")
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: "192.168.60.50"), device=device,
                              state=SimpleNamespace(input=lambda key: None))
        with mock.patch.object(time, "sleep", side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)), \
             mock.patch.object(time, "monotonic", side_effect=lambda: clock[0]), \
             mock.patch.object(prompts, "find_ssid", return_value=None), mock.patch.object(output, "say"):
            with self.assertRaises(NeedsPassword):
                wait(ctx)
        return clock[0] - 1000.0

    def test_each_says_so_at_once(self):
        for name, wait in (("official_started", tasmota.official_started),
                           ("tasmota_started_again", tasmota.tasmota_started_again),
                           ("safeboot_up", lambda ctx: tasmota.safeboot_up(ctx, 1000.0, within=300))):
            with self.subTest(name):
                self.assertLessEqual(self.wait(wait), 5.0)   # its first look, not its whole wait


class BackAfterResetTests(unittest.TestCase):
    """F4 - Tasmota keeps its Wi-Fi through Reset 4 only once it has saved its
    defaults: cut off in the second before, it comes back on its own setup
    network, and is set up through that rather than the run failing."""

    def back(self, reboot_ok, setup, refused=None):
        from types import SimpleNamespace
        from unittest import mock
        from tools.autoflash.device import DeviceError

        def wait_for_reboot(**kwargs):
            self.assertEqual(kwargs, {"timeout": 180, "started_at": "boot", "before": 12, "since": 1000.0})
            if refused:
                raise refused
            if not reboot_ok:
                raise DeviceError("192.168.60.50 did not restart within 180s")
            return 5.0

        device = SimpleNamespace(wait_for_reboot=wait_for_reboot, wait_reachable=mock.Mock())
        ctx = SimpleNamespace(device=device, state=SimpleNamespace(input={"device_kind": "sonoff-s60"}.get))
        with mock.patch.object(prompts, "find_ssid", return_value=setup) as looked, \
             mock.patch.object(names, "setup_networks", return_value=("tasmota-ABCDEF-1234",)), \
             mock.patch.object(join, "configure_device_wifi") as configured, \
             mock.patch.object(output, "tell"), mock.patch.object(output, "say"):
            try:
                tasmota.back_after_reset(ctx, "boot", 12, 1000.0)
                outcome = "back"
            except errors.Locked:
                raise
            except errors.Abort as exc:
                outcome = str(exc)
        return outcome, looked.called, configured.call_args

    def test_back_as_usual_looks_no_further(self):
        outcome, looked, configured = self.back(True, None)
        self.assertEqual((outcome, looked, configured), ("back", False, None))

    def test_back_on_its_setup_network_is_set_up_through_it(self):
        outcome, looked, configured = self.back(False, "tasmota-ABCDEF-1234")
        self.assertEqual(outcome, "back")
        self.assertEqual(configured.args[1], "tasmota-ABCDEF-1234")

    def test_nowhere_to_be_seen_says_to_switch_it_off_and_on(self):
        outcome, _, configured = self.back(False, None)
        self.assertIn("switch it off and on", outcome)
        self.assertIsNone(configured)

    def test_back_asking_for_a_password_says_so_looking_no_further(self):
        with self.assertRaises(NeedsPassword):
            self.back(False, "tasmota-ABCDEF-1234", refused=NeedsPassword("192.168.60.50", False))


class RecoveryWaitTests(unittest.TestCase):
    def ctx(self, versions):
        device = types.SimpleNamespace(host="192.0.2.50", firmware_version=lambda: next(versions),
                                       is_safeboot=lambda: False)
        return types.SimpleNamespace(finder=types.SimpleNamespace(poll=lambda: "192.0.2.50"), device=device)

    def test_it_is_seen_once_the_version_says_safeboot(self):
        ctx = self.ctx(iter(["15.6.0(tasmota)", "15.6.0(safeboot)"]))
        with mock.patch.object(time, "sleep"), mock.patch.object(output, "say"):
            self.assertTrue(tasmota.safeboot_up(ctx, 0.0, within=300))

    def test_one_that_gives_no_version_is_seen_by_its_page(self):
        ctx = self.ctx(iter(lambda: "", None))
        ctx.device.is_safeboot = lambda: True
        with mock.patch.object(time, "sleep"), mock.patch.object(output, "say"):
            self.assertTrue(tasmota.safeboot_up(ctx, 0.0, within=300))

    def test_it_gives_up_on_this_window_without_stopping_the_run(self):
        clock = iter(range(0, 1000, 100))
        ctx = self.ctx(iter(lambda: "15.6.0(tasmota)", None))
        with mock.patch.object(time, "sleep"), mock.patch.object(time, "monotonic", lambda: next(clock)):
            self.assertFalse(tasmota.safeboot_up(ctx, 0.0, within=300))


class StepCanonicalWaitTests(unittest.TestCase):
    """F2 asks what now once it has waited five minutes: ten with nothing to
    see would be too long."""

    def wait(self, seen, through=False):
        ctx = types.SimpleNamespace(state=types.SimpleNamespace(data={}, input={"device_kind": "sonoff-s60"}.get),
                                    device=types.SimpleNamespace())
        with mock.patch.object(tasmota, "safeboot_up", side_effect=seen), \
                mock.patch.object(tasmota.names, "our_setup_network", return_value="autoflash-recovery-CDEF"), \
                mock.patch.object(tasmota, "safeboot_through_own_network", return_value=through) as self.own, \
                mock.patch.object(tasmota.runs, "run_source", return_value="sonoff"), \
                mock.patch.object(tasmota, "install_official", return_value=("uploaded", "rejoined")), \
                mock.patch.object(tasmota.prompts, "section"), mock.patch.object(time, "sleep"), \
                mock.patch.object(tasmota.prompts, "ask_choice", return_value=0) as asked, \
                mock.patch.object(output, "say"), mock.patch.object(output, "transient_begin"), \
                mock.patch.object(output, "transient_end"):
            tasmota.step_canonical(ctx)
        return asked.call_count

    def test_the_person_is_asked_after_the_first_wait(self):
        self.assertEqual(self.wait([True]), 0)
        self.assertEqual(self.wait([False, True]), 1)

    def test_a_safeboot_on_its_own_network_is_given_the_wifi_there_not_waited_for(self):
        # Seen by review: S1 took Tasmota's safeboot on its own network for
        # done, and F2 then waited only on the home Wi-Fi.
        self.assertEqual(self.wait([False, True], through=True), 0)
        self.own.assert_called_once()

    def test_the_safeboots_own_network_up_ends_the_wait_at_once(self):
        ctx = types.SimpleNamespace(finder=types.SimpleNamespace(poll=lambda: None))
        watch = mock.Mock(up=mock.Mock(return_value="autoflash-recovery-CDEF"))
        clock = iter(range(0, 1000, 10))
        with mock.patch.object(time, "sleep"), mock.patch.object(time, "monotonic", lambda: next(clock)), \
                mock.patch.object(tasmota.join, "on_a_device_network", return_value=False):
            self.assertFalse(tasmota.safeboot_up(ctx, 0.0, within=300, own_network=watch))
        watch.up.assert_called_once()

    def test_through_its_own_network_it_is_given_the_wifi_as_tasmotas_page_takes_it(self):
        with mock.patch.object(tasmota.join, "set_up_through_own_network", return_value=("Home", "pw")) as set_up, \
                mock.patch.object(tasmota.names, "our_setup_network", return_value="autoflash-recovery-CDEF"):
            self.assertTrue(tasmota.safeboot_through_own_network(object()))
        self.assertEqual(set_up.call_args.args[3], ("autoflash-recovery-CDEF",))
        self.assertIs(set_up.call_args.kwargs["send"], tasmota.setup_network.send_wifi)


if __name__ == "__main__":
    unittest.main()

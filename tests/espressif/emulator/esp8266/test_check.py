"""check.py, the ESP8266 device's emulator check: the Beken fault suite's
check (check_way), given the ESP8266 emulator's device."""

import dataclasses
import io
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tools.autoflash import kinds
from tools.autoflash.routes import esp8266
from tools.espressif.emulator.esp8266 import check, flash
from tools.repo import emulator_instances, fault_verdicts


class WaysTests(unittest.TestCase):

    def test_read_out_first_then_each_final_firmware_from_sonoffs_then_back(self):
        (readout, *first), second = check.CHECK_WAYS
        self.assertEqual(readout, "sonoff>readout", "a fresh device read out, as a person's is before converting")
        for to, back in (first, second):
            self.assertEqual(to.split(">")[0], "sonoff")
            self.assertEqual(back.split(">")[0], to.split(">")[1], "each starts where the one before ended")
            self.assertEqual(back.split(">")[1], "sonoff")
        self.assertEqual({first[0].split(">")[1], second[0].split(">")[1]}, {"tasmota", "esphome"})

    def test_every_route_it_takes_is_built(self):
        # Between Tasmota and ESPHome nothing is: a run of one stops at once.
        for route in (route for way in check.CHECK_WAYS for route in way if route != "sonoff>readout"):
            source, target = route.split(">")
            self.assertNotIn(esp8266.MOVE_NOT_BUILT[0], [step for step, _, _ in esp8266.steps_for(target, source)],
                             route)

    def test_its_names_judged_as_every_suite_judges_them_as_an_s20s(self):
        # fault_verdicts.names_judged: the networks it put out and this
        # scenario's runs, each judged by the route it recorded.
        instance = check.Instance(4)
        run = Path("/runs/1/run.log")
        with mock.patch.object(check.fault_verdicts, "names_judged", return_value=[]) as judged, \
                mock.patch.object(instance, "dhcp_names", return_value=["ESP_E38E04"]), \
                mock.patch.object(instance, "networks", return_value=["autoflash-recovery-8E04"]), \
                mock.patch.object(instance, "runs", return_value=[run]):
            instance.name_problems("tasmota")
        self.assertEqual(judged.call_args.args[1:],
                         (flash.otp_mac(4), kinds.SONOFF_S20, ["ESP_E38E04"], ["autoflash-recovery-8E04"], "tasmota",
                          [run.parent]))

    def test_the_s20_has_no_meter_to_confirm(self):
        self.assertIsNone(check.meter_demand({}, "tasmota"))
        # Though its kind is not ready yet, a run's record naming it is known.
        self.assertFalse(kinds.SONOFF_S20.ready)
        self.assertIsNone(check.meter_demand({"inputs": {"device_kind": kinds.SONOFF_S20.key}}, "tasmota"))
        for kind in kinds.EVERY:
            self.assertEqual(check.meter_demand({"inputs": {"device_kind": kind.key}}, "tasmota"),
                             fault_verdicts.meter_demand(kind, "tasmota"), kind.key)

    def test_its_button_and_relay_are_its_templates(self):
        self.assertEqual(check.board_inputs(kinds.SONOFF_S20), {"buttons": (0,), "switches": ()})
        self.assertEqual(check.relay_pin(kinds.SONOFF_S20), 12)


class InstanceTests(unittest.TestCase):

    def test_named_as_esp8266_emu_sh_names_them(self):
        instance = check.Instance(4)
        for name in (instance.device, instance.computer, f"{instance.device}-api"):
            self.assertTrue(emulator_instances.NAMES["esp8266"].match(name), name)
        self.assertEqual(instance.command("device")[-3:], ["--instance", "4", "device"])
        self.assertEqual(instance.env["AUTOFLASH_ESP8266_EMU_COMPUTER"], instance.computer)
        self.assertEqual(instance.env["AUTOFLASH_ESP8266_EMU_FLASH_DEVICE"], "sonoff-s20")
        self.assertEqual(instance.mac(), flash.otp_mac(4))

    def test_whether_its_emulator_was_started_again_from_outside_is_asked_of_its_own_container(self):
        # Not the Beken device's of the same number: never there, it would end every run at once
        # as an emulator lost (EmulatorStarts.before_run).
        instance = check.Instance(4)
        with mock.patch.object(check.fault_suite.emulator_harness, "container_identity", return_value="a") as ident:
            instance.starts.seen()
        ident.assert_called_once_with(instance.device)

    # A stub's log as a readout leaves it, its lines as stub_server logs them (identifiers made up):
    # the device online, then the app's WebSocket the run opens to send the installer, then the
    # device back on Sonoff's firmware.
    DEVICE_ONLINE = (
        b'14:27:07.977 198.18.61.52:4171 websocket open\n'
        b'14:27:08.006 198.18.61.52:4171 ws <- {"userAgent": "device", "apikey": "<redacted>", '
        b'"deviceid": "<redacted>", "action": "register", "version": 8, "romVersion": "3.8.2", '
        b'"model": "PSA-B01-GL", "ts": 886, "chipid": "00ABCDEF"}\n'
        b'14:27:08.006 198.18.61.52:4171 role: device\n')
    APP = (
        b'14:27:19.818 198.18.61.130:39028 websocket open\n'
        b'14:27:19.859 198.18.61.130:39028 ws <- {"action": "userOnline", "at": "<redacted>", '
        b'"apikey": "<redacted>", "appid": "made-up-app-id", "nonce": "madeup12", "ts": 1796135239, '
        b'"userAgent": "app", "sequence": "1796135239859", "version": 8}\n'
        b'14:27:19.859 198.18.61.130:39028 role: app\n'
        b'14:27:22.939 198.18.61.52:4171 websocket closed: peer closed\n'
        b'14:27:37.461 198.18.61.130:39028 websocket close frame\n')
    BACK = DEVICE_ONLINE.replace(b":4171", b":29246")

    def test_online_once_its_firmware_is_a_device_at_its_stub_since_it_started(self):
        instance = check.Instance(4)
        with mock.patch.object(instance, "stub_said", return_value=self.DEVICE_ONLINE):
            self.assertTrue(instance.online())
            instance.since = len(self.DEVICE_ONLINE)
            self.assertFalse(instance.online(), "an earlier start's line is not this one's")

    def test_never_online_by_the_apps_websocket_a_run_opens(self):
        # A readout's installer send opens the app's WebSocket at the same stub: never the device
        # back on Sonoff's firmware (fault_suite.readout_way_problems), only the device's own is.
        instance = check.Instance(4)
        since = len(self.DEVICE_ONLINE)
        with mock.patch.object(instance, "stub_said", return_value=self.DEVICE_ONLINE + self.APP):
            self.assertFalse(instance.online(since))
        with mock.patch.object(instance, "stub_said", return_value=self.DEVICE_ONLINE + self.APP + self.BACK):
            self.assertTrue(instance.online(since))

    def test_only_from_sonoffs_firmware(self):
        with self.assertRaises(ValueError):
            check.Instance(4).reset("tasmota")


class RelayTests(unittest.TestCase):
    """On Sonoff's firmware, with no page, by its relay's pin."""

    def relay(self, levels):
        instance = check.Instance(4)
        said = iter(levels)
        instance.sh = lambda *args, **options: mock.Mock(stdout=f"ok high={next(said)} enabled=0x1000")
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(check, "RELAY_FOLLOWS_WITHIN", 0.2), \
                mock.patch.object(check, "RELAY_LOOK_EVERY", 0.05), mock.patch.object(check, "PRESS_HELD", 0.0), \
                mock.patch.object(check.emulator_buttons, "POLL", 0.0):
            instance.state = Path(tmp)
            return check.inputs_problem(instance, "sonoff")

    def test_each_press_switches_it(self):
        self.assertIsNone(self.relay(["0x0", "0x1000", "0x1000", "0x0"]))

    def test_a_press_that_does_not_fails(self):
        self.assertEqual(self.relay(["0x0"] * 20), "relay 1 stayed off with its button pressed (GPIO0)")

    def test_tasmota_and_esphome_are_judged_as_the_beken_check_judges_them(self):
        instance = check.Instance(4)
        with mock.patch.object(check.fault_suite, "inputs_problem", return_value=None) as judged, \
                mock.patch.object(instance, "lease", return_value="192.0.2.53"), \
                mock.patch.object(check, "tasmota_settled") as settled:
            self.assertIsNone(check.inputs_problem(instance, "esphome"))
            settled.assert_not_called()
            self.assertIsNone(check.inputs_problem(instance, "tasmota"))
            settled.assert_called_once_with("192.0.2.53")
        self.assertEqual(judged.call_args_list, [mock.call(instance, firmware, {"buttons": (0,), "switches": ()})
                                                 for firmware in ("esphome", "tasmota")])

    def test_tasmota_is_pressed_once_its_loops_are_short(self):
        from tools.repo import emulator_check
        said = iter([{"StatusSTS": {"LoadAvg": 1341}}, {}, {"StatusSTS": {"LoadAvg": 19}}])
        with mock.patch.object(emulator_check.Device, "tasmota", side_effect=lambda command: next(said)) as asked, \
                mock.patch.object(emulator_check.Device, "answers", return_value=True), \
                mock.patch.object(check, "SETTLE_LOOK", 0.0):
            check.tasmota_settled("192.0.2.53")
        self.assertEqual(asked.call_count, 3)

    def test_tasmota_not_answering_is_not_waited_for_to_settle(self):
        # The button's check says it did not answer (fault_suite.inputs_problem).
        from tools.repo import emulator_check
        with mock.patch.object(emulator_check.Device, "tasmota") as asked, \
                mock.patch.object(emulator_check.Device, "answers", return_value=False) as answers:
            check.tasmota_settled("192.0.2.53")
        answers.assert_called_once_with(check.ANSWERS_WITHIN)
        asked.assert_not_called()


class DeviceTests(unittest.TestCase):
    """The device the check runs: the one AUTOFLASH_ESP8266_EMU_FLASH_DEVICE
    names, as emulator_check.py names it, the S20 where it names none."""

    def device(self, key):
        with mock.patch.dict(os.environ, {check.DEVICE_SETTING: key}):
            return check.suite_device()

    def test_the_kind_named(self):
        for kind in (kind for kind in kinds.EVERY if kind.family == "esp8266"):
            self.assertIs(self.device(kind.key), kind)
        self.assertIs(self.device(""), kinds.SONOFF_S20)

    def test_one_that_is_no_esp8266_device_is_refused(self):
        with self.assertRaisesRegex(SystemExit, f"{check.DEVICE_SETTING}.*sonoff-made-up"):
            self.device("sonoff-made-up")
        with self.assertRaisesRegex(SystemExit, "sonoff-s60, not an ESP8266 device"):
            self.device(kinds.SONOFF_S60.key)

    def test_its_flash_is_built_on_its_own_app_and_offered_it(self):
        other = dataclasses.replace(kinds.SONOFF_S20, key="sonoff-other")
        for kind, app in ((kinds.SONOFF_S20, ["--app", "/apps/user1.bin"]), (other, [])):
            with self.subTest(kind.key), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(check, "STATS_DEVICE", kind), \
                    mock.patch.dict(os.environ, {check.APP_SETTING: "/apps/user1.bin"}), \
                    mock.patch.object(check.public_dump, "fetched", side_effect=lambda f: f.file.encode()):
                instance = check.Instance(4)
                instance.state = Path(tmp) / "state-4"
                with mock.patch.object(instance, "stop"), mock.patch.object(instance, "sh") as sh:
                    instance.reset("sonoff")
                self.assertEqual(sh.call_args.args, ("flash", *app))
                offered = instance.state / "stub-update"
                release = flash.release(kind)
                self.assertEqual([(offered / name).read_bytes() for name in ("user1.bin", "user2.bin", "version")],
                                 [release.user1.file.encode(), release.user2.file.encode(),
                                  f"{release.version}\n".encode()])
                self.assertEqual(instance.env[check.DEVICE_SETTING], kind.key)


class MainTests(unittest.TestCase):

    def test_another_device_needs_no_app_given(self):
        other = dataclasses.replace(kinds.SONOFF_S20, key="sonoff-other")
        env = {key: value for key, value in os.environ.items() if key != check.APP_SETTING}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(check, "STATS_DEVICE", other), \
                mock.patch.object(emulator_instances, "running", return_value=set()), \
                mock.patch.object(check, "check", return_value=0) as checked:
            self.assertEqual(check.main(["--instances", "3,4"]), 0)
        checked.assert_called_once_with([3, 4])

    def test_without_the_s20s_app_nothing_starts(self):
        env = {key: value for key, value in os.environ.items() if key != check.APP_SETTING}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(check, "check") as checked, \
                redirect_stderr(io.StringIO()) as said:
            self.assertEqual(check.main([]), 2)
        checked.assert_not_called()
        self.assertIn(check.APP_SETTING, said.getvalue())

    def test_its_ways_run_through_the_beken_check_on_the_emulators_asked_for(self):
        with tempfile.NamedTemporaryFile() as app, mock.patch.dict(os.environ, {check.APP_SETTING: app.name}), \
                mock.patch.object(emulator_instances, "running", return_value=set()), \
                mock.patch.object(check.fault_suite, "check_way", return_value=0) as way, \
                mock.patch.object(check.emulator_stats, "began"), mock.patch.object(check.emulator_stats, "send"), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(check.main(["--instances", "3,4"]), 0)
        self.assertEqual(sorted(call.args for call in way.call_args_list), sorted(zip((3, 4), check.CHECK_WAYS)))
        self.assertEqual({call.kwargs["suite"] for call in way.call_args_list}, {check})


if __name__ == "__main__":
    unittest.main()

"""check.py, the ESP8266 device's emulator check: the Beken fault suite's
check (check_way), given the ESP8266 emulator's device."""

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

    def test_each_final_firmware_from_sonoffs_then_back(self):
        for first, second in check.CHECK_WAYS:
            self.assertEqual(first.split(">")[0], "sonoff")
            self.assertEqual(second.split(">")[0], first.split(">")[1], "each starts where the one before ended")
            self.assertEqual(second.split(">")[1], "sonoff")
        self.assertEqual({way[0].split(">")[1] for way in check.CHECK_WAYS}, {"tasmota", "esphome"})

    def test_every_route_it_takes_is_built(self):
        # Between Tasmota and ESPHome nothing is: a run of one stops at once.
        for route in (route for way in check.CHECK_WAYS for route in way):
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

    def test_online_once_its_firmware_opens_its_websocket_since_it_started(self):
        instance = check.Instance(4)
        with mock.patch.object(instance, "stub_said", return_value=b"... websocket open ..."):
            self.assertTrue(instance.online())
            instance.since = len(b"... websocket open ...")
            self.assertFalse(instance.online(), "an earlier start's line is not this one's")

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


class MainTests(unittest.TestCase):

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

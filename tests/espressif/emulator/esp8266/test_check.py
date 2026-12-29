"""check.py, the ESP8266 device's emulator check: the Beken fault suite's
check (check_way), given the ESP8266 emulator's device."""

import dataclasses
import io
import json
import lzma
import os
import shutil
import subprocess
import tarfile
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from tests.repo.emulator_fakes import STOPPED_SAID, STOPPED_WHY
from tools.autoflash import inching, kinds
from tools.autoflash.routes import esp8266
from tools.espressif.emulator.esp8266 import check, flash
from tools.repo import access_point, emulator_check, emulator_instances, fault_verdicts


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
                          [run.parent], False,   # not a start up on the installer's own network
                          frozenset()))

    def test_the_s20_has_no_meter_to_confirm(self):
        self.assertIsNone(check.meter_demand({}, "tasmota"))
        # Though its kind is not ready yet, a run's record naming it is known.
        self.assertFalse(kinds.SONOFF_S20.ready)
        self.assertIsNone(check.meter_demand({"inputs": {"device_kind": kinds.SONOFF_S20.key}}, "tasmota"))
        for kind in kinds.EVERY:
            self.assertEqual(check.meter_demand({"inputs": {"device_kind": kind.key}}, "tasmota"),
                             fault_verdicts.meter_demand(kind, "tasmota"), kind.key)

    def test_its_button_and_relay_are_its_templates(self):
        self.assertEqual(check.board_inputs(kinds.SONOFF_S20), {"buttons": (0,), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pin(kinds.SONOFF_S20), 12)
        # The Dual R2's case button, not its header's (GPIO0 and GPIO9, left free); its first relay.
        self.assertEqual(check.board_inputs(kinds.SONOFF_DUALR2), {"buttons": (10,), "switches": (), "pushed": (0, 9)})
        self.assertEqual(check.relay_pin(kinds.SONOFF_DUALR2), 12)
        # The TX two-gang's two touch panels, Button1 on GPIO0; its first relay.
        self.assertEqual(check.board_inputs(kinds.SONOFF_TX2C), {"buttons": (0, 9), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pin(kinds.SONOFF_TX2C), 12)
        # The TX three-gang's three touch panels and relays.
        self.assertEqual(check.board_inputs(kinds.SONOFF_TX3C), {"buttons": (0, 9, 10), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pins(kinds.SONOFF_TX3C), {1: 12, 2: 5, 3: 4})
        # The 4CH Pro R3's four buttons, Button1 on GPIO0; its first relay.
        self.assertEqual(check.board_inputs(kinds.SONOFF_4CHPROR3),
                         {"buttons": (0, 9, 10, 14), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pin(kinds.SONOFF_4CHPROR3), 12)
        # The 4CH Pro R2's four button lines and first relay line, the R3's pins.
        self.assertEqual(check.board_inputs(kinds.SONOFF_4CHPROR2),
                         {"buttons": (0, 9, 10, 14), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pin(kinds.SONOFF_4CHPROR2), 12)
        # The 4CH's and its R3's four buttons and relays, on those pins too.
        for kind in (kinds.SONOFF_4CH, kinds.SONOFF_4CHR3):
            self.assertEqual(check.board_inputs(kind), {"buttons": (0, 9, 10, 14), "switches": (), "pushed": ()})
            self.assertEqual(check.relay_pins(kind), {1: 12, 2: 5, 3: 4, 4: 15})
        # The TH16 R2's and TH10 R2's button and relay, the S20's pins; the sensor jack no input to press.
        for kind in (kinds.SONOFF_TH16R2, kinds.SONOFF_TH10R2):
            self.assertEqual(check.board_inputs(kind), {"buttons": (0,), "switches": (), "pushed": ()})
            self.assertEqual(check.relay_pin(kind), 12)
        # The first Basic's, the S20's too; its header's GPIO14 no input to press.
        self.assertEqual(check.board_inputs(kinds.SONOFF_BASIC), {"buttons": (0,), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pin(kinds.SONOFF_BASIC), 12)
        # The RF's, whose second chip presses the same pin for a remote.
        self.assertEqual(check.board_inputs(kinds.SONOFF_RF), {"buttons": (0,), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pin(kinds.SONOFF_RF), 12)
        # The iFan02's four key lines, as Tasmota's iFan02 module has them its
        # buttons; its light, relay 1; its fan, relays 2 to 4.
        self.assertEqual(check.board_inputs(kinds.SONOFF_IFAN02),
                         {"buttons": (0, 9, 10, 14), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pin(kinds.SONOFF_IFAN02), 12)
        self.assertEqual(check.fan_lines(kinds.SONOFF_IFAN02), {2: 5, 3: 4, 4: 15})
        # The iFan04's one button; its light, relay 1, inverted; its fan, relays 2 to 4.
        self.assertEqual(check.board_inputs(kinds.SONOFF_IFAN04), {"buttons": (0,), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pins(kinds.SONOFF_IFAN04), {1: 9, 2: 14, 3: 12, 4: 15})
        self.assertEqual(check.fan_lines(kinds.SONOFF_IFAN04), {2: 14, 3: 12, 4: 15})
        # The POW R2's button and relay, the S20's pins; its meter's serial line no input to press.
        self.assertEqual(check.board_inputs(kinds.SONOFF_POWR2), {"buttons": (0,), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pins(kinds.SONOFF_POWR2), {1: 12})
        # The first POW's, on the S20's pins too; the pins its meter drives no input to press.
        self.assertEqual(check.board_inputs(kinds.SONOFF_POW), {"buttons": (0,), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pins(kinds.SONOFF_POW), {1: 12})
        # The MINI's button, and the wall switch across its S1 and S2, no push button.
        self.assertEqual(check.board_inputs(kinds.SONOFF_MINI), {"buttons": (0,), "switches": (4,), "pushed": ()})
        self.assertEqual(check.relay_pin(kinds.SONOFF_MINI), 12)
        # The RF Bridge 433's one button, and no relay.
        self.assertEqual(check.board_inputs(kinds.SONOFF_RFBRIDGE433), {"buttons": (0,), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pins(kinds.SONOFF_RFBRIDGE433), {})
        # The L1 has neither.
        self.assertEqual(check.board_inputs(kinds.SONOFF_L1), {"buttons": (), "switches": (), "pushed": ()})
        self.assertEqual(check.relay_pins(kinds.SONOFF_L1), {})


class FanLinesTests(unittest.TestCase):
    def test_a_relay_on_while_its_pin_is_low_is_a_relay_all_the_same(self):
        # Tasmota's Relay_i1, in place of the S20's Relay1.
        kind = dataclasses.replace(kinds.SONOFF_S20, tasmota_gpio=tuple(
            check.RELAY1_INVERTED if code == check.board.RELAY1 else code for code in kinds.SONOFF_S20.tasmota_gpio))
        self.assertEqual(check.relay_pins(kind), check.relay_pins(kinds.SONOFF_S20))

    def test_every_fans_relays_are_on_while_their_pins_are_high(self):
        # fan_problem reads a pin that is high as its relay on.
        for kind in kinds.EVERY:
            if kind.fan_speeds and kind.family == "esp8266":
                with self.subTest(kind.key):
                    self.assertFalse({check.RELAY1_INVERTED + n - 1 for n in kind.fan_relays} & set(kind.tasmota_gpio))
                    self.assertEqual(tuple(sorted(check.fan_lines(kind))), kind.fan_relays)


class IdentityTests(unittest.TestCase):
    """A conversion to Tasmota or ESPHome keeps the device's Sonoff identity, as its report says."""

    @staticmethod
    def state(**kept):
        return {"steps": {"B1": {"result": {"product": "S20"}}, "L1": {},
                          **{step: {"result": {"identity_kept": value}} for step, value in kept.items()}}}

    def test_kept_where_each_step_that_says_so_says_it_was(self):
        self.assertIsNone(check.identity_problem(self.state(I1=True), "esphome"))
        self.assertIsNone(check.identity_problem(self.state(W1=True, W2=True), "tasmota"))

    def test_not_kept_or_not_said_fails(self):
        self.assertEqual(check.identity_problem(self.state(W1=False, W2=True), "tasmota"),
                         "the Sonoff identity not kept (W1 said so)")
        self.assertEqual(check.identity_problem(self.state(), "esphome"),
                         "its report says nothing of the Sonoff identity")
        self.assertEqual(check.identity_problem({}, "tasmota"), "its report says nothing of the Sonoff identity")

    def test_back_on_sonoffs_firmware_none_is_kept(self):
        self.assertIsNone(check.identity_problem(self.state(), "sonoff"))


class InstanceTests(unittest.TestCase):

    def test_named_as_esp8266_emu_sh_names_them(self):
        instance = check.Instance(4)
        for name in (instance.device, instance.computer, f"{instance.device}-api"):
            self.assertTrue(emulator_instances.NAMES["esp8266"].match(name), name)
        self.assertEqual(instance.command("device")[-3:], ["--instance", "4", "device"])
        self.assertEqual(instance.env["AUTOFLASH_ESP8266_EMU_COMPUTER"], instance.computer)
        self.assertEqual(instance.env["AUTOFLASH_ESP8266_EMU_FLASH_DEVICE"], "sonoff-s20")
        self.assertEqual(instance.mac(), flash.otp_mac(4))

    def test_a_new_device_keeps_the_stops_of_the_one_before_it(self):
        # Its state, and its serial log with it, cleared by this family's own reset.
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(check, "fresh_flash"):
            instance = check.Instance(4)
            instance.state = Path(tmp, "state-4")
            instance.state.mkdir()
            (instance.state / "serial.log").write_text(STOPPED_SAID, encoding="utf-8")
            with mock.patch.object(instance, "stop"):
                instance.reset("sonoff")
            self.assertFalse((instance.state / "serial.log").exists())
            self.assertEqual(instance.stops.look(), [STOPPED_WHY])

    # Starts as serial.log has them: boot.bin's banner, then what each firmware says.
    SONOFFS = (b"2nd boot version : 1.7(5d6f877)\njump to run user1 @ 1000\nadd if1\n"
               b"dhcp server start:(ip:10.10.7.1,mask:255.255.255.0,gw:10.10.7.1)\nbcn 100\n")
    INSTALLERS = (b"2nd boot version : 1.7(5d6f877)\njump to run user2 @ 81000\n"
                  b"I (17) autoflash_bridge: started by power-on (reset reason 1)\n")
    TASMOTAS = b"\n00:00:00.001 HDW: ESP8285\n"   # by its own loader, which says nothing

    def sonoffs_networks(self, *starts):
        """Instance 4's sonoffs_networks after `starts`, each what the serial
        log gained and the network heard then."""
        with tempfile.TemporaryDirectory() as tmp:
            instance = check.Instance(4)
            instance.state = Path(tmp)
            record = access_point.NetworksPutOut.for_state(instance.state)
            for said, network in starts:
                with open(instance.state / "serial.log", "ab") as serial:
                    serial.write(said)
                record.heard(None)
                record.heard(network)
            return instance.sonoffs_networks()

    def test_sonoffs_setup_network_is_sonoffs_while_its_firmware_runs(self):
        setup, interim = f"ITEAD-{flash.made_up(4).deviceid}", "autoflash-recovery-8E04"
        there = (self.SONOFFS, setup), (self.INSTALLERS, interim), (self.TASMOTAS, "tasmota-e38e04")
        self.assertEqual(self.sonoffs_networks(*there), {setup})
        self.assertEqual(self.sonoffs_networks(*there, (self.INSTALLERS, interim), (self.SONOFFS, setup)), {setup})
        self.assertEqual(self.sonoffs_networks((self.SONOFFS, None)), frozenset(), "none heard")
        # Another device's id is none of its own.
        self.assertEqual(self.sonoffs_networks((self.SONOFFS, "ITEAD-10000e3805")), frozenset())

    def test_sonoffs_setup_network_on_any_other_firmware_is_not_sonoffs(self):
        # Its name can stay in the SDK's parameters, for a firmware that turns
        # its network on before it names it to go out under.
        setup = f"ITEAD-{flash.made_up(4).deviceid}"
        for what, starts in {
                "the installer": [(self.SONOFFS, None), (self.INSTALLERS, setup)],
                "the installer, Sonoff's heard too": [(self.SONOFFS, setup), (self.INSTALLERS, setup)],
                "Tasmota": [(self.SONOFFS, setup), (self.INSTALLERS, None), (self.TASMOTAS, setup)],
                "Sonoff's app before it put any out": [(self.SONOFFS[:60], setup)],
                "nothing said": [(b"", setup)]}.items():
            with self.subTest(what):
                self.assertEqual(self.sonoffs_networks(*starts), frozenset())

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

    def test_sonoffs_firmware_is_pressed_where_it_switches_relay_1(self):
        # PSF-B04-GL's 3.8.2 drives a 4CH's pins: relay 1 from the header's
        # GPIO0, not the case's button (Tasmota's Button1); the S20's from its
        # template's Button1.
        self.assertEqual(check.sonoff_button(kinds.SONOFF_DUALR2), 0)
        self.assertNotEqual(check.board_inputs(kinds.SONOFF_DUALR2)["buttons"][0], 0)
        self.assertEqual(check.sonoff_button(kinds.SONOFF_S20), check.board_inputs(kinds.SONOFF_S20)["buttons"][0])
        self.assertEqual(check.sonoff_button(kinds.SONOFF_BASIC), check.board_inputs(kinds.SONOFF_BASIC)["buttons"][0])
        self.assertEqual(check.sonoff_button(kinds.SONOFF_RF), check.board_inputs(kinds.SONOFF_RF)["buttons"][0])
        # The TX two- and three-gang's touch panel 1, their Button1, is the pin that build switches relay 1 from.
        for kind in (kinds.SONOFF_TX2C, kinds.SONOFF_TX3C):
            self.assertEqual(check.sonoff_button(kind), check.board_inputs(kind)["buttons"][0])
        # The iFan04's button, on a build of its own.
        self.assertEqual(check.sonoff_button(kinds.SONOFF_IFAN04), check.board_inputs(kinds.SONOFF_IFAN04)["buttons"][0])
        # The POW R2's, on a build of its own too.
        self.assertEqual(check.sonoff_button(kinds.SONOFF_POWR2), check.board_inputs(kinds.SONOFF_POWR2)["buttons"][0])
        self.assertEqual(check.sonoff_button(kinds.SONOFF_POW), check.board_inputs(kinds.SONOFF_POW)["buttons"][0])
        # The 4CH's, its R3's and the 4CH Pro R2's and R3's button 1 too, the iFan02's key line 1, and
        # the MINI's and the TH R2s' buttons, on builds of their own.
        for kind in (kinds.SONOFF_4CH, kinds.SONOFF_4CHR3, kinds.SONOFF_4CHPROR2, kinds.SONOFF_4CHPROR3, kinds.SONOFF_IFAN02, kinds.SONOFF_MINI,
                     kinds.SONOFF_TH16R2, kinds.SONOFF_TH10R2):
            self.assertEqual(check.sonoff_button(kind), check.board_inputs(kind)["buttons"][0])
        with mock.patch.object(check, "STATS_DEVICE", kinds.SONOFF_DUALR2), \
                mock.patch.object(check.state_board, "buttons") as buttons:
            buttons.return_value.press.side_effect = lambda pin, held: None
            self.assertEqual(self.relay(["0x0"] * 20), "relay 1 stayed off with its button pressed (GPIO0)")
        self.assertEqual({call.args[0] for call in buttons.return_value.press.call_args_list}, {0})

    def test_tasmota_and_esphome_are_judged_as_the_beken_check_judges_them(self):
        instance = check.Instance(4)
        with mock.patch.object(check.fault_suite, "inputs_problem", return_value=None) as judged, \
                mock.patch.object(instance, "lease", return_value="192.0.2.53"), \
                mock.patch.object(check, "tasmota_settled") as settled:
            self.assertIsNone(check.inputs_problem(instance, "esphome"))
            settled.assert_not_called()
            self.assertIsNone(check.inputs_problem(instance, "tasmota"))
            settled.assert_called_once_with("192.0.2.53")
        self.assertEqual(judged.call_args_list, [mock.call(instance, firmware, {"buttons": (0,), "switches": (), "pushed": ()})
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
        answers.assert_called_once_with(check.fault_suite.ANSWERS_WITHIN)
        asked.assert_not_called()


class FanTests(unittest.TestCase):
    """A fan's speeds on Tasmota and ESPHome, its relays read at their pins
    (fan_problem): none on Sonoff's firmware, the four-channel build."""

    # A kind wired as the 4CH Pro R3, relays 2 to 4 its fan's.
    KIND = dataclasses.replace(kinds.SONOFF_4CHPROR3, fan_speeds=((), (2,), (2, 3), (2, 4)))

    def test_each_relays_pin_is_its_templates(self):
        self.assertEqual(check.relay_pins(kinds.SONOFF_4CHPROR3), {1: 12, 2: 5, 3: 4, 4: 15})
        self.assertEqual(check.relay_pins(kinds.SONOFF_S20), {1: 12})
        self.assertEqual(check.fan_lines(self.KIND), {2: 5, 3: 4, 4: 15})
        self.assertEqual(check.fan_lines(kinds.SONOFF_4CHPROR3), {})

    def test_only_tasmota_and_esphome_have_its_speeds(self):
        self.assertEqual(set(check.FAN_FIRMWARES), {"tasmota", "esphome"})
        self.assertNotIn("sonoff", check.FAN_FIRMWARES)

    def test_the_fan_is_set_through_the_firmwares_page_and_its_relays_read_at_their_pins(self):
        from tools.repo import emulator_check
        instance = check.Instance(4)
        levels = iter([0x20, None])   # GPIO5: relay 2 alone; then unread
        instance.sh = lambda *args, **options: mock.Mock(stdout="" if (level := next(levels)) is None
                                                         else f"ok high={level:#x} enabled=0x9030")
        found = []
        with mock.patch.object(check, "STATS_DEVICE", self.KIND), \
                mock.patch.object(instance, "lease", return_value="192.0.2.53"), \
                mock.patch.object(check, "tasmota_settled") as settled, \
                mock.patch.object(emulator_check.Device, "answers", return_value=True), \
                mock.patch.object(emulator_check.Device, "fan_problem",
                                  side_effect=lambda kind, lines: found.extend([kind, lines(), lines()])):
            self.assertIsNone(check.fan_problem(instance, "tasmota"))
        settled.assert_called_once_with("192.0.2.53")
        self.assertEqual(found, [self.KIND, {2: True, 3: False, 4: False}, None])

    def test_a_device_with_no_address_or_no_answer_fails(self):
        from tools.repo import emulator_check
        instance = check.Instance(4)
        with mock.patch.object(check, "STATS_DEVICE", self.KIND), \
                mock.patch.object(instance, "lease", return_value=None):
            self.assertEqual(check.fan_problem(instance, "esphome"), "the device has no address")
        with mock.patch.object(check, "STATS_DEVICE", self.KIND), \
                mock.patch.object(instance, "lease", return_value="192.0.2.53"), \
                mock.patch.object(emulator_check.Device, "answers", return_value=False):
            self.assertEqual(check.fan_problem(instance, "esphome"), "the device did not answer")


class CarriedTests(unittest.TestCase):
    """Inching, or interlock, set in Sonoff's firmware and looked for on each
    firmware after."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.instance = check.Instance(4)
        self.instance.state = Path(tmp.name)
        self.instance.lease = lambda: "192.0.2.53"
        for patch in (mock.patch.object(check, "OUT", Path(tmp.name)), mock.patch.object(check, "tasmota_settled"),
                      mock.patch.object(check.fault_suite, "SAVED_AFTER", 0.0),
                      mock.patch.object(check.fault_suite, "REPORTS_WITHIN", 0.0)):
            patch.start()
            self.addCleanup(patch.stop)

    def of(self, kind, carried):
        for name, value in (("STATS_DEVICE", kind), ("CARRIED", carried)):
            patch = mock.patch.object(check, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_inching_is_set_on_each_kind_that_has_it_and_interlock_where_it_is_asked_for(self):
        for kind in kinds.EVERY:
            with mock.patch.dict(os.environ, {check.INTERLOCK_SETTING: ""}):
                self.assertEqual(check.carried(kind), "inching" if kind.inching else "", kind.key)
            with mock.patch.dict(os.environ, {check.INTERLOCK_SETTING: "1"}):
                if kind.interlock:
                    self.assertEqual(check.carried(kind), "interlock", kind.key)
                else:
                    self.assertRaises(SystemExit, check.carried, kind)
        self.assertEqual({what for what, _ in check.fault_suite.CARRIED_DONE}, {"inching", "interlock"})

    def test_each_relay_looked_at_is_on_while_its_pin_is_high(self):
        for kind in kinds.EVERY:
            if kind.family == "esp8266" and kind.inching:
                with self.subTest(kind.key):
                    relays = inching.relays(kind)
                    self.assertFalse({check.RELAY1_INVERTED + n - 1 for n in relays} & set(kind.tasmota_gpio))
                    self.assertLessEqual(set(relays), set(check.relay_pins(kind)))

    def test_it_is_set_at_the_stub_on_the_devices_own_router(self):
        for kind, carried, params in ((kinds.SONOFF_S20, "inching", {"pulse": "on", "pulseWidth": emulator_check.GOES_OFF}),
                                      (kinds.SONOFF_4CHR3, "interlock", {"lock": 1})):
            self.of(kind, carried)
            for said in (None, "it was not taken (400)"):
                with self.subTest(carried, said=said), \
                        mock.patch.object(emulator_check, "taken_in_app", return_value=said) as taken:
                    self.assertEqual(check.fault_suite.set_in_app(self.instance, check), said)
                container, checkout, env, deviceid, given, _ = taken.call_args.args
                self.assertEqual((container, checkout, deviceid, given),
                                 (self.instance.device, "/work", flash.made_up(4).deviceid, (params,)))
                self.assertEqual(env, {"SSL_CERT_FILE": "/state/stub-cloud/ca.crt",
                                       "OPENSSL_CONF": "/state/stub-cloud/openssl.cnf",
                                       "AUTOFLASH_EWELINK_API_BASE": "https://192.0.2.1"})
        self.instance.lease = lambda: None
        self.assertEqual(check.fault_suite.set_in_app(self.instance, check), "the device has no address")

    @staticmethod
    def told(params, agent="device"):
        """A line of the stub's log as it hears an update."""
        return ("14:27:08.006 192.0.2.53:4171 ws <- " + json.dumps(
            {"userAgent": agent, "apikey": "<redacted>", "action": "update", "params": params}) + "\n").encode()

    def test_back_on_sonoffs_firmware_it_must_report_what_was_set_since_it_started(self):
        self.of(kinds.SONOFF_S20, "inching")
        wanted = {"pulse": "on", "pulseWidth": emulator_check.GOES_OFF}
        none = {"pulse": "off", "pulseWidth": 500}
        before, other = self.told(wanted), b"14:27:08.100 192.0.2.53:4171 ws -> {}\nws <- (non-JSON) {\n"
        for since, problem in (
                (other + self.told({**wanted, "rssi": -39}) + self.told({"switch": "on"}), None),
                (self.told({"pulse": "on"}) + self.told({"pulseWidth": wanted["pulseWidth"]}), None),
                (self.told(none), none), (self.told({"switch": "on"}), {}),   # said before it started: not now
                (self.told(none) + self.told(wanted, agent="app"), none)):   # nor by the device
            self.instance.stub_said = lambda since=since: before + since
            self.instance.since = len(before)
            self.assertEqual(check.fault_suite.carried_problem(self.instance, "tasmota>sonoff", "", check), problem if problem is None else
                             f"it reports {json.dumps(problem)}, not {json.dumps(wanted)}")

    def test_back_on_sonoffs_firmware_interlock_is_reported(self):
        self.of(kinds.SONOFF_4CHR3, "interlock")
        self.instance.since = 0
        for lock, problem in ((1, None), (0, 'it reports {"lock": 0}, not {"lock": 1}')):
            self.instance.stub_said = lambda lock=lock: self.told({"lock": lock, "pulses": []})
            self.assertEqual(check.fault_suite.carried_problem(self.instance, "tasmota>sonoff", "", check), problem)

    def looked(self, kind, carried, firmware, answers=True):
        """The device carried_problem judges, and what it is asked."""
        self.of(kind, carried)
        self.instance.sh = lambda *args, **options: mock.Mock(stdout="ok high=0x1000 enabled=0x9030")
        judged = []

        def look(device, *asked, **named):
            judged.append((device, asked, named))
            return "what it finds"
        with mock.patch.object(emulator_check.Device, "answers", return_value=answers), \
                mock.patch.object(emulator_check.InchingDevice, "problem", look), \
                mock.patch.object(emulator_check.InterlockDevice, "interlock_problem", look):
            found = check.fault_suite.carried_problem(self.instance, f"sonoff>{firmware}", f"{firmware}>sonoff", check)
        return found, *(judged[0] if judged else ())

    def test_inching_is_judged_as_the_espressif_checks_with_the_time_the_firmware_has(self):
        for firmware, width in (("tasmota", emulator_check.INCHING_LONGEST["tasmota"]), ("esphome", emulator_check.GOES_OFF)):
            found, device, asked, named = self.looked(kinds.SONOFF_4CHR3, "inching", firmware)
            self.assertEqual((found, asked, named), ("what it finds", ([1, 2, 3, 4], width), {"timed": True, "left": 0}))
            self.assertEqual((device.address, device.firmware, device.pins, device.way),
                             ("192.0.2.53", firmware, {"1": 12, "2": 5, "3": 4, "4": 15}, False))

    def test_interlock_is_judged_on_its_own_relays_through_a_power_cut_of_the_device(self):
        found, device, (relays, power_cut), _ = self.looked(kinds.SONOFF_DUALR2, "interlock", "esphome")
        self.assertEqual((found, relays, device.pins), ("what it finds", [1, 2], {"1": 12, "2": 5}))
        with mock.patch.object(check.fault_suite, "cut_power", return_value=False) as cut:
            self.assertIs(power_cut(), False)
        cut.assert_called_once_with(self.instance, check.fault_suite.OFF_FOR)

    def test_a_device_with_no_address_or_no_answer_fails(self):
        self.assertEqual(self.looked(kinds.SONOFF_S20, "inching", "esphome", answers=False), ("the device did not answer",))
        self.instance.lease = lambda: None
        self.assertEqual(self.looked(kinds.SONOFF_S20, "inching", "tasmota"), ("the device has no address",))


class RadioTests(unittest.TestCase):
    """A device with a radio chip on its serial line asked to learn a code on
    Tasmota and ESPHome (radio_problem)."""

    def test_only_tasmota_and_esphome_are_asked(self):
        self.assertEqual(set(check.RADIO_FIRMWARES), {"tasmota", "esphome"})

    def ask(self, instance, firmware, problem=None):
        """radio_problem on an instance whose serial.log held a learn frame
        already, the access point's switch writing out what came since; what
        Device.radio_problem read, and each step in order."""
        from tools.repo import emulator_check
        steps, read = [], []
        serial = instance.state / "serial.log"
        serial.write_bytes(b"before" + emulator_check.RADIO_LEARN)

        def router(how):
            steps.append(f"router {how}")
            if how == "off":
                with open(serial, "ab") as log:
                    log.write(b"since")

        def asked(show, sent):
            read.append(sent())
            show()
            read.append(sent())
            return problem
        instance.router = router
        instance.starts = mock.Mock(starting=lambda: steps.append("starting"))
        with mock.patch.object(instance, "lease", return_value="192.0.2.53"), \
                mock.patch.object(instance, "stop", side_effect=lambda: steps.append("stop")), \
                mock.patch.object(instance, "start", side_effect=lambda on: steps.append(f"start {on}") or self.starts), \
                mock.patch.object(check, "tasmota_settled") as settled, \
                mock.patch.object(emulator_check.Device, "answers", return_value=True), \
                mock.patch.object(emulator_check.Device, "radio_problem", side_effect=asked):
            found = check.radio_problem(instance, firmware)
        self.assertEqual(settled.call_count, int(firmware == "tasmota"))
        return found, read, steps

    starts = True

    def test_its_serial_output_is_read_from_where_it_was_and_the_device_started_again(self):
        for firmware in check.RADIO_FIRMWARES:
            with self.subTest(firmware), tempfile.TemporaryDirectory() as tmp:
                instance = check.Instance(4)
                instance.state = Path(tmp)
                self.assertEqual(self.ask(instance, firmware),
                                 (None, [b"", b"since"],
                                  ["router off", "router on", "starting", "stop", f"start {firmware}"]))

    def test_a_problem_found_or_a_device_that_does_not_start_again_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            instance = check.Instance(4)
            instance.state = Path(tmp)
            self.assertEqual(self.ask(instance, "esphome", "no frame")[0], "no frame")
            self.starts = False
            self.assertEqual(self.ask(instance, "esphome")[0], "the device did not start again on esphome after it")

    def test_a_device_with_no_address_or_no_answer_fails(self):
        from tools.repo import emulator_check
        instance = check.Instance(4)
        with mock.patch.object(instance, "lease", return_value=None):
            self.assertEqual(check.radio_problem(instance, "esphome"), "the device has no address")
        with mock.patch.object(instance, "lease", return_value="192.0.2.53"), \
                mock.patch.object(emulator_check.Device, "answers", return_value=False):
            self.assertEqual(check.radio_problem(instance, "esphome"), "the device did not answer")


class LightTests(unittest.TestCase):
    """A light a chip on the serial line drives switched on each firmware
    (light_problem)."""

    def light(self, firmware, answers=True, address="192.0.2.53", problem=None):
        """light_problem's own part: what it gave the shared step to switch
        the light by, and what it found."""
        from tools.repo import emulator_check
        instance = check.Instance(4)
        switched = []

        def shared(on, name, asked):
            self.assertEqual((on, name), (instance, firmware))
            return asked("show", "sent")

        def judged(switch, show, sent):
            self.assertEqual((show, sent), ("show", "sent"))
            switched.append(switch(True))
            return problem
        with mock.patch.object(check, "problem_on_serial", side_effect=shared), \
                mock.patch.object(emulator_check, "light_problem", side_effect=judged), \
                mock.patch.object(instance, "lease", return_value=address), \
                mock.patch.object(check, "tasmota_settled") as settled, \
                mock.patch.object(emulator_check.Device, "answers", return_value=answers), \
                mock.patch.object(emulator_check.Device, "switch_light", return_value="page"), \
                mock.patch.object(instance, "sh", return_value=mock.Mock(returncode=0 if answers else 1)) as sh:
            found = check.light_problem(instance, firmware)
        self.assertEqual(settled.call_count, int(firmware == "tasmota"))
        return found, switched, sh

    def test_every_firmware_it_ends_on_is_switched(self):
        self.assertEqual(set(check.LIGHT_FIRMWARES), {"sonoff", "tasmota", "esphome"})
        for firmware in ("tasmota", "esphome"):
            with self.subTest(firmware):
                self.assertEqual(self.light(firmware)[:2], (None, ["page"]))
                self.assertEqual(self.light(firmware, problem="told nothing")[0], "told nothing")

    def test_sonoffs_firmware_is_switched_as_the_app_does(self):
        # Needing no page of the device, so no address.
        found, switched, sh = self.light("sonoff", address=None)
        self.assertEqual((found, switched), (None, [""]))
        sh.assert_called_once_with("switch", "on", timeout=60)
        self.assertEqual(self.light("sonoff", answers=False)[1], [None], "sent again")

    def test_a_device_with_no_address_or_no_answer_fails(self):
        self.assertEqual(self.light("esphome", address=None)[0], "the device has no address")
        self.assertEqual(self.light("esphome", answers=False)[0], "the device did not answer")


def readout_tar(flash_bin: bytes) -> bytes:
    """A readout.tar keeping `flash_bin` as a readout keeps it."""
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w") as tar:
        for name, data in (("manifest.json", b"{}"), ("flash.bin.xz", lzma.compress(flash_bin))):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tar.addfile(info, io.BytesIO(data))
    return out.getvalue()


# Sonoff's 3.8.2 starting on the S20 as the emulator shows it, cut short:
# once on the chip its seal names, and over and over on another.
LOADER = "SPI Flash Size & Map: 8Mbit(512KB+512KB)\njump to run user1 @ 1000\n\nSDK ver: 2.2.0(e563851)\n"
STARTED = LOADER + "factory?\nfactory?\nfactory?\nmode : sta(12:34:56:ab:cd:ef) + softAP(16:34:56:ab:cd:ef)\nscandone\n"
LOOPED = (LOADER + "factory?\nfactory?\nfactory?\n") * 3


class CopyTests(unittest.TestCase):
    """The readout's kept copy started as it is (copy_problem): a scrubbed
    copy of the test flash, as a readout in the emulator keeps it."""

    @classmethod
    def setUpClass(cls):
        from tests.espressif.emulator.esp8266.test_flash import APP, donor
        from tests.espressif.test_esp8266_scrub import starting, with_app
        from tools.espressif import esp8266_scrub
        cls.copy = esp8266_scrub.scrub(starting(with_app(flash.built(donor(), APP, flash.made_up(4)), flash.USER1), False))[0]

    def setUp(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, folder)
        self.emu, self.kept = folder, folder / "readout.tar"
        self.instance = check.Instance(4)

    def started(self, copy: bytes, serial: str = STARTED, status: int = 0, kept: bool = True):
        if kept:
            self.kept.write_bytes(readout_tar(copy))
        seen = {}

        def run(command, **kwargs):
            seen.update(command=command, env=kwargs["env"], ran=Path(command[-3]).read_bytes())
            if status is None:
                raise subprocess.TimeoutExpired(command, kwargs["timeout"])
            return subprocess.CompletedProcess(command, status, serial, "bekensim said why")
        with mock.patch.object(check, "EMU", self.emu), \
                mock.patch.object(check.fault_suite, "kept_readout", return_value=self.kept if kept else None), \
                mock.patch.object(check.subprocess, "run", side_effect=run), \
                mock.patch.object(self.instance, "stop") as stopped:
            problem = check.copy_problem(self.instance)
        self.assertEqual(list(self.emu.glob("readout-copy-*")), [], "the copy is deleted")
        return problem, seen, stopped

    def test_it_boots_on_the_chip_its_seal_names_and_starts_once(self):
        problem, seen, _ = self.started(self.copy)
        self.assertIsNone(problem)
        self.assertEqual(seen["command"], [str(check.ESP8266_EMU), "--instance", "4", "run",
                                           str(self.emu / "readout-copy-4.bin"), "--otp-mac", "12:34:56:ab:cd:ef"])
        self.assertEqual(seen["ran"], self.copy)
        self.assertEqual(seen["env"]["EMU_MAX_INSNS"], str(check.COPY_INSNS))

    def test_one_read_off_a_chip_larger_than_its_layout_boots_on_one_as_large(self):
        # The copy is its layout's megabyte: the chip's id in its seal says how much more there is.
        from tools.espressif import esp8266_seal
        chip = flash.CHIPS[kinds.SONOFF_POW.stock_model]
        larger = bytearray(self.copy)
        larger[esp8266_seal.AT:esp8266_seal.AT + 0x1000] = esp8266_seal.with_word(
            self.copy[esp8266_seal.AT:esp8266_seal.AT + 0x1000],
            esp8266_seal.chip_id("12:34:56:ab:cd:ef") ^ flash.emulated_flash_id(chip))
        with mock.patch.object(check, "STATS_DEVICE", kinds.SONOFF_POW):
            problem, seen, _ = self.started(bytes(larger))
            self.assertIsNone(problem)
            self.assertEqual(seen["ran"], bytes(larger).ljust(chip, b"\xff"))
            # One sealed for a 1 MB chip is not that device's.
            problem, seen, _ = self.started(self.copy)
            self.assertIn("with flash chip 0x1440ef, not 12:34:56:ab:cd:ef with the emulated one (0x1540ef)", problem)
            self.assertEqual(seen, {})
        problem, seen, _ = self.started(bytes(larger))   # nor is it one of a device on a 1 MB chip
        self.assertIn("with flash chip 0x1540ef, not", problem)
        self.assertEqual(seen, {})

    def test_firmware_that_keeps_the_earlier_record_may_restart_once_its_wifi_is_up(self):
        # It leaves a network it cannot find so; one that restarts before is its seal's, say.
        self.assertIn("restarted", self.started(self.copy, STARTED * 2)[0])
        with mock.patch.object(check, "STATS_DEVICE", dataclasses.replace(check.STATS_DEVICE, sonoff_keeps="record")):
            self.assertIsNone(self.started(self.copy, STARTED * 2)[0])
            self.assertIn("restarted 2 times", self.started(self.copy, LOOPED)[0])
            self.assertIn("never put its Wi-Fi up", self.started(self.copy, LOADER + "factory?\n")[0])

    def test_restarts_or_no_wifi_or_another_slot_fail(self):
        for serial, said in ((LOOPED, "restarted 2 times as Sonoff's firmware started (its chip seal?)"),
                             (LOADER + "factory?\n", "never put its Wi-Fi up as 12:34:56:ab:cd:ef"),
                             (STARTED.replace("sta(12:34:56:ab:cd:ef)", "sta(12:34:56:e3:8e:04)"),
                              "never put its Wi-Fi up as 12:34:56:ab:cd:ef"),
                             (STARTED.replace("user1 @ 1000", "user2 @ 81000"), "started user2, not Sonoff's app"),
                             ("", "boot.bin started no app")):
            with self.subTest(said=said):
                self.assertIn(said, self.started(self.copy, serial)[0])

    def test_a_copy_sealed_for_another_chip_is_never_booted(self):
        from tools.espressif import esp8266_seal
        for word, said in ((esp8266_seal.chip_id("12:34:56:ab:cd:ef") ^ 0x144051,
                            "sealed for 12:34:56:ab:cd:ef with flash chip 0x144051, not 12:34:56:ab:cd:ef with "
                            "the emulated one (0x1440ef)"),
                           (0, "starts on no chip: its chip seal holds no flash chip's id")):
            other = bytearray(self.copy)
            other[esp8266_seal.AT:esp8266_seal.AT + 0x1000] = esp8266_seal.with_word(
                self.copy[esp8266_seal.AT:esp8266_seal.AT + 0x1000], word)
            with self.subTest(said=said):
                problem, seen, _ = self.started(bytes(other))
                self.assertIn(said, problem)
                self.assertEqual(seen, {})

    def test_a_run_that_fails_or_never_ends_or_no_readout_kept(self):
        problem, _, _ = self.started(self.copy, status=125)
        self.assertEqual(problem, "the kept copy's run ended with exit status 125: bekensim said why")
        problem, _, _ = self.started(self.copy, STOPPED_SAID, status=1)
        self.assertEqual(problem, f"the kept copy's run ended with exit status 1: {STOPPED_WHY}")
        problem, _, stopped = self.started(self.copy, status=None)
        self.assertIn("had not ended after", problem)
        stopped.assert_called_once_with()
        self.assertEqual(self.started(self.copy, kept=False)[0], "no readout kept to start")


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
        for kind in (kinds.SONOFF_S20, other, kinds.SONOFF_DUALR2):
            with self.subTest(kind.key), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(check, "STATS_DEVICE", kind), \
                    mock.patch.object(check.public_dump, "fetched", side_effect=lambda f: f.file.encode()):
                instance = check.Instance(4)
                instance.state = Path(tmp) / "state-4"
                with mock.patch.object(instance, "stop"), mock.patch.object(instance, "sh") as sh:
                    instance.reset("sonoff")
                self.assertEqual(sh.call_args.args, ("flash",))   # its kind's published app, flash.py --device
                offered = instance.state / "stub-update"
                release = flash.release(kind)
                self.assertEqual([(offered / name).read_bytes() for name in ("user1.bin", "user2.bin", "version")],
                                 [release.user1.file.encode(), release.user2.file.encode(),
                                  f"{release.version}\n".encode()])
                self.assertEqual(instance.env[check.DEVICE_SETTING], kind.key)

    def test_an_earlier_app_named_is_run_in_place_of_the_release_still_offered(self):
        # Any device's, the S20's too: the stub still offers its model's release.
        for kind in (kinds.SONOFF_S26R2, kinds.SONOFF_S20):
            with self.subTest(kind.key), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(check, "STATS_DEVICE", kind), \
                    mock.patch.dict(os.environ, {check.STOCK_APP_SETTING: "/apps/earlier.bin"}), \
                    mock.patch.object(check.public_dump, "fetched", side_effect=lambda f: f.file.encode()):
                instance = check.Instance(4)
                instance.state = Path(tmp) / "state-4"
                with mock.patch.object(instance, "stop"), mock.patch.object(instance, "sh") as sh:
                    instance.reset("sonoff")
                self.assertEqual(sh.call_args.args, ("flash", "--app", "/apps/earlier.bin"))
                self.assertEqual((instance.state / "stub-update" / "user1.bin").read_bytes(),
                                 flash.release(kind).user1.file.encode())


class MainTests(unittest.TestCase):

    def test_every_device_the_s20_too_needs_no_app_given(self):
        other = dataclasses.replace(kinds.SONOFF_S20, key="sonoff-other")
        for kind in (kinds.SONOFF_S20, other):
            with self.subTest(kind.key), mock.patch.object(check, "STATS_DEVICE", kind), \
                    mock.patch.object(emulator_instances, "running", return_value=set()), \
                    mock.patch.object(check, "check", return_value=0) as checked:
                self.assertEqual(check.main(["--instances", "3,4"]), 0)
            checked.assert_called_once_with([3, 4])

    def test_an_earlier_app_named_that_is_not_there_stops_it(self):
        env = {check.STOCK_APP_SETTING: "/nonexistent/earlier.bin"}
        with mock.patch.dict(os.environ, env), mock.patch.object(check, "STATS_DEVICE", kinds.SONOFF_S26R2), \
                mock.patch.object(check, "check") as checked, redirect_stderr(io.StringIO()) as said:
            self.assertEqual(check.main([]), 2)
        checked.assert_not_called()
        self.assertIn(check.STOCK_APP_SETTING, said.getvalue())

    def test_its_ways_run_through_the_beken_check_on_the_emulators_asked_for(self):
        with mock.patch.object(emulator_instances, "running", return_value=set()), \
                mock.patch.object(check.fault_suite, "check_way", return_value=0) as way, \
                mock.patch.object(check.emulator_stats, "began"), mock.patch.object(check.emulator_stats, "send"), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(check.main(["--instances", "3,4"]), 0)
        self.assertEqual(sorted(call.args for call in way.call_args_list), sorted(zip((3, 4), check.CHECK_WAYS)))
        self.assertEqual({call.kwargs["suite"] for call in way.call_args_list}, {check})


if __name__ == "__main__":
    unittest.main()

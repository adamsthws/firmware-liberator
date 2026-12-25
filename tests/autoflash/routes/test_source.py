"""What the device runs when a run starts, whatever its family
(tools/autoflash/routes/source.py): found by address or by a search of the
network, waited for if it may be restarting, and unlocked if it asks."""
import contextlib
import datetime
import itertools
import os
import shutil
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import account as ewelink_account
from tools.autoflash import cli, context, credentials, join, readout
from tools.autoflash import detect, device, errors, esphome, failures, hostsys, kinds, names, output, records, prompts, routes, runs
from tools.autoflash import unlock
from tools.autoflash.routes import arrival, source
from tools.autoflash.routes.esp8266 import own_update
from tools.autoflash.routes.espressif import bundle
from tools.autoflash.routes.espressif import source as espressif_source
from tools.autoflash.state import RunState

S61 = kinds.SONOFF_S61.key
REAL_CONVERTED_HERE = source.converted_here


class KindLeftPartWayTests(unittest.TestCase):
    """A device left part way says nothing of its kind: the last run of it does."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        patches = (mock.patch.object(records, "CAPTURES", self.root), mock.patch.object(records, "DEVICES", self.root / "devices"),
                   mock.patch.object(output, "say"))
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)

    def run_of(self, mac, name, **inputs):
        directory = self.root / "devices" / mac.replace(":", "-") / records.RUNS / name
        directory.mkdir(parents=True)
        state = RunState.open(directory)
        for key, value in inputs.items():
            state.set_input(key, value)
        return directory

    def adopted(self, firmware, name=None, kind=None, account=()):
        from types import SimpleNamespace
        here = self.root / "here"
        here.mkdir()
        self.asked_account = []
        ctx = SimpleNamespace(state=RunState.open(here), dir=here, set_device_ip=lambda host: None,
                              account_devices=lambda: self.asked_account.append(True) or account)
        self.ctx = ctx
        with mock.patch.object(runs, "file_device"), mock.patch.object(hostsys, "mac_of", return_value=None):
            source.adopt_device(ctx, detect.Found("192.0.2.50", firmware, "12:34:56:ab:cd:ef", name, kind))
        return ctx.state.input("device_kind")

    @staticmethod
    def listed(product, mac="12:34:56:AB:CD:EF", stock_model=""):
        """A device as the eWeLink account lists it."""
        return {"deviceid": "1000abcdef", "productModel": product, "extra": {"model": stock_model},
                "params": {"staMac": mac}}

    def test_the_mover_is_the_kind_its_last_run_was(self):
        self.run_of("12:34:56:ab:cd:ef", "1", device_kind="sonoff-th-elite")
        self.assertEqual(self.adopted("midway", "the mover"), "sonoff-th-elite")

    def test_the_installers_record_says_its_kind_and_firmware(self):
        # Begun on another computer: neither the account nor a question.
        from tests.autoflash.test_run_record import RECORD
        here = self.root / "here"
        here.mkdir()
        from types import SimpleNamespace
        ctx = SimpleNamespace(state=RunState.open(here), dir=here, set_device_ip=lambda host: None,
                              device_record=RECORD)
        with mock.patch.object(runs, "file_device"), mock.patch.object(hostsys, "mac_of", return_value=None), \
                mock.patch.object(source, "kind_from_account", side_effect=AssertionError("asked the account")):
            source.adopt_device(ctx, detect.Found("192.0.2.50", "installer", "12:34:56:ab:cd:ef", "the installer"))
        inputs = ctx.state.data["inputs"]
        self.assertEqual((inputs["device_kind"], inputs["firmware"], inputs["source"]),
                         ("sonoff-s60", "esphome", "installer"))

    def test_the_interim_firmware_is_an_earlier_releases_and_stops_the_run(self):
        # D8: this release carries no run on from it, whoever left it there,
        # and reads none of its records.
        for given in (True, False):
            with self.subTest(device_ip=given):
                ctx = SimpleNamespace(state=RunState.open(self.root / f"interim-{given}"), dir=self.root, web_password=None,
                                      esphome_login=None, set_device_ip=lambda host: None)
                found = detect.Found("192.0.2.50", "interim", "12:34:56:ab:cd:ef", "the interim firmware",
                                     kind="sonoff-s61")
                if given:
                    ctx.state.set_input("device_ip", "192.0.2.50")
                with mock.patch.object(source, "identify_once_restarted", return_value="interim"), \
                        mock.patch.object(detect, "openbeken_device", return_value=found), \
                        mock.patch.object(detect, "converted_devices", return_value=[found]), \
                        mock.patch.object(hostsys, "local_ip_towards", return_value="192.0.2.2"), \
                        mock.patch.object(hostsys, "mac_of", return_value="12:34:56:ab:cd:ef"), \
                        mock.patch.object(source, "adopt_device") as adopted, \
                        mock.patch.object(prompts, "UNATTENDED", True), mock.patch.object(prompts, "answered_unattended"), \
                        mock.patch.object(output, "working"), \
                        self.assertRaisesRegex(errors.Abort, "interim firmware an earlier release of this tool ran"):
                    source.find_current_firmware(ctx)
                adopted.assert_called_once()

    def test_the_installer_is_the_kind_its_last_run_was(self):
        # Found again by a run with --new, it was taken for an S60 and sent
        # the S60's interim, which a POW Elite's installer refused.
        self.run_of("12:34:56:ab:cd:ef", "1", device_kind="sonoff-pow-elite")
        self.assertEqual(self.adopted("installer", "the installer"), "sonoff-pow-elite")

    def test_tasmota_without_its_template_is_the_kind_its_last_run_was(self):
        # Taken for an S60, a TH Elite's was sent the S60's plan, which it refused.
        self.run_of("12:34:56:ab:cd:ef", "1", device_kind="sonoff-th-elite")
        self.assertEqual(self.adopted("untemplated"), "sonoff-th-elite")

    def test_another_devices_run_says_nothing_of_it(self):
        self.run_of("12:34:56:ab:cd:00", "1", device_kind="sonoff-th-elite")
        with self.assertRaisesRegex(errors.NothingWritten, "could not tell which device"):
            self.adopted("midway", "the mover")

    def test_a_record_of_it_here_is_enough_without_asking_the_account(self):
        self.run_of("12:34:56:ab:cd:ef", "1", device_kind="sonoff-basicr4")
        self.assertEqual(self.adopted("installer", "the installer"), "sonoff-basicr4")
        self.assertEqual(self.asked_account, [])

    def test_a_basicr4_part_way_with_no_record_is_the_kind_the_account_lists_by_its_mac(self):
        # The same ESP32-C3 as the S60: once taken for one, the S60's plan and
        # layout would have gone onto it, no chip check standing in the way.
        for firmware, name in (("installer", "the installer"), ("midway", "the mover"), ("midway", "the hub"),
                               ("untemplated", None)):
            with self.subTest(firmware=firmware, name=name):
                shutil.rmtree(self.root / "here", ignore_errors=True)
                kind = self.adopted(firmware, name, account=[self.listed("S60TPF", mac="12:34:56:AB:CD:00"),
                                                              self.listed("BASICR4")])
                self.assertEqual(kind, "sonoff-basicr4")
                self.assertNotEqual(kinds.of_run(self.ctx.state), kinds.SONOFF_S60)

    def test_a_device_part_way_the_account_cannot_name_stops_before_anything(self):
        # Not signed in or not reached (None), not there, or of no kind the tool converts.
        for account in (None, [], [self.listed("S60TPF", mac="12:34:56:AB:CD:00")], [self.listed("ZBMINI")]):
            with self.subTest(account=account):
                shutil.rmtree(self.root / "here", ignore_errors=True)
                with self.assertRaisesRegex(errors.NothingWritten, "could not tell which device.*Nothing was written"):
                    self.adopted("installer", "the installer", account=account)
                self.assertIsNone(self.ctx.state.input("device_kind"))
                with self.assertRaises(kinds.UnknownKind):
                    kinds.of_run(self.ctx.state)

    def test_an_esphome_whose_page_does_not_say_is_the_kind_the_account_lists(self):
        with mock.patch.object(source.esphome, "title", return_value=("Kitchen", None)):
            self.assertEqual(self.adopted("esphome", account=[self.listed("POWR316D")]), "sonoff-pow-elite")

    def test_the_readout_firmware_is_no_kind_and_asks_nothing(self):
        self.assertIsNone(self.adopted("readout"))
        self.assertEqual(self.asked_account, [])

    def test_what_it_says_itself_comes_first(self):
        self.run_of("12:34:56:ab:cd:ef", "1", device_kind="sonoff-th-elite")
        self.assertEqual(self.adopted("midway", "the hub", "sonoff-pow-elite"), "sonoff-pow-elite")


class UntemplatedByAddressTests(unittest.TestCase):
    """--device-ip at a Tasmota without the device's template: found as the
    network search finds it, on a device this computer knows."""

    def found(self, known):
        from types import SimpleNamespace
        inputs = {"device_ip": "192.0.2.137"}
        ctx = SimpleNamespace(state=SimpleNamespace(input=inputs.get), web_password=None, esphome_login=None)
        with mock.patch.object(detect, "identify", return_value=None), \
                mock.patch.object(detect, "answers_as_tasmota", return_value=True), \
                mock.patch.object(hostsys, "mac_of", return_value="12:34:56:AB:CD:EF"), \
                mock.patch.object(source, "known_macs", return_value=known), \
                mock.patch.object(source, "adopt_device"), \
                mock.patch.object(espressif_source, "past_the_commit", side_effect=lambda ctx, running: running):
            return source.find_current_firmware(ctx)

    def test_a_known_device_is_untemplated(self):
        self.assertEqual(self.found({"12:34:56:ab:cd:ef"}), "untemplated")

    def test_any_other_tasmota_is_not_taken_for_one(self):
        self.assertEqual(self.found(set()), "sonoff")


class AdoptDeviceTests(unittest.TestCase):
    def test_the_kind_a_found_device_says_is_kept_for_the_run(self):
        from types import SimpleNamespace
        inputs = {}
        ctx = SimpleNamespace(state=SimpleNamespace(set_input=inputs.__setitem__, input=inputs.get),
                              set_device_ip=lambda ip: inputs.__setitem__("device_ip", ip))
        found = detect.Found("192.0.2.137", "tasmota", None, "tasmota-ABCDEF-1234",
                                           "sonoff-s60")
        with mock.patch.object(hostsys, "mac_of", return_value=None), \
             mock.patch.object(output, "say"):
            source.adopt_device(ctx, found)
        self.assertEqual(inputs["device_kind"], "sonoff-s60")

    def test_the_run_takes_its_address_and_files_itself_by_its_mac(self):
        from types import SimpleNamespace
        inputs = {}
        ctx = SimpleNamespace(state=SimpleNamespace(set_input=inputs.__setitem__, input=inputs.get),
                              set_device_ip=lambda ip: inputs.__setitem__("device_ip", ip))
        found = detect.Found("192.0.2.137", "tasmota", "12-34-56-AB-CD-EF", "tasmota-ABCDEF-1234", "sonoff-s60")
        with mock.patch.object(runs, "file_device") as filed, mock.patch.object(output, "say"):
            source.adopt_device(ctx, found)
        self.assertEqual((inputs["device_ip"], inputs["device_mac"]), ("192.0.2.137", "12:34:56:ab:cd:ef"))
        filed.assert_called_once_with(ctx, "12:34:56:ab:cd:ef", None)

    def adopt_tasmota(self, said):
        inputs = {}
        ctx = SimpleNamespace(state=SimpleNamespace(set_input=inputs.__setitem__, input=inputs.get),
                              set_device_ip=lambda ip: inputs.__setitem__("device_ip", ip), web_password="secret")
        with mock.patch.object(hostsys, "mac_of", return_value=None), \
             mock.patch.object(detect, "tasmota", side_effect=[said]) as asked, \
             mock.patch.object(output, "say"):
            source.adopt_device(ctx, detect.Found("192.0.2.137", "tasmota"))
        asked.assert_called_once_with("192.0.2.137", password="secret")
        return inputs.get("device_kind")

    def test_a_tasmota_found_without_its_kind_is_the_kind_its_template_says(self):
        # Found by --device-ip, or once given its web password, only "tasmota"
        # was known: a POW Elite's run took it for an S60, and the report of
        # an S60's named no device.
        self.assertEqual(self.adopt_tasmota(("tasmota", "tasmota-ABCDEF-1234", "sonoff-pow-elite")),
                         "sonoff-pow-elite")

    def test_a_tasmota_that_will_not_say_its_kind_again_is_not_taken_for_one(self):
        for said in (None, detect.Unreadable("192.0.2.137"), ("hub", None, None)):
            with self.subTest(said=said), self.assertRaises(errors.Abort):
                self.adopt_tasmota(said)

    def adopt_esphome(self, title, comment=None):
        from types import SimpleNamespace
        inputs = {}
        ctx = SimpleNamespace(state=SimpleNamespace(set_input=inputs.__setitem__, input=inputs.get),
                              set_device_ip=lambda ip: inputs.__setitem__("device_ip", ip))
        with mock.patch.object(hostsys, "mac_of", return_value=None), \
             mock.patch.object(source.esphome, "title", return_value=(title, comment)), \
             mock.patch.object(output, "say"):
            source.adopt_device(ctx, detect.Found("192.0.2.137", "esphome"))
        return inputs.get("device_kind")

    def test_an_esphome_is_the_kind_its_name_says(self):
        # Every kind's ESPHome looks the same but for its comment (its name in
        # earlier builds): an S61's was once taken for an S60, and sent the
        # S60's startup firmware.
        self.assertEqual(self.adopt_esphome("esphome abcdef", "Sonoff-S61"), "sonoff-s61")
        self.assertEqual(self.adopt_esphome("esphome 123456", "Sonoff-S60"), "sonoff-s60")
        self.assertEqual(self.adopt_esphome("Kitchen", "Sonoff-S61"), "sonoff-s61")   # renamed
        self.assertEqual(self.adopt_esphome("Sonoff S60 123456", ""), "sonoff-s60")   # released before the comment
        # One that does not say is never taken for an S60: the account is asked
        # (KindLeftPartWayTests), and with no MAC to ask by, the run stops.
        for title in ("esphome abcdef", None):
            with self.subTest(title=title), self.assertRaisesRegex(errors.NothingWritten, "could not tell"):
                self.adopt_esphome(title)


class FirmwareSearchCase(unittest.TestCase):
    """find_current_firmware with the device and the network stood in for."""

    def setUp(self):
        self.private = mock.Mock()
        self.real_private = output.private
        for patch in (mock.patch.object(output, "say"), mock.patch.object(output, "tell"),
                      mock.patch.object(output, "show"),
                      mock.patch.object(prompts, "section"),
                      mock.patch.object(output, "transient_begin"),
                      mock.patch.object(output, "transient_end"),
                      mock.patch.object(output, "private", self.private),
                      mock.patch.object(prompts, "UNATTENDED", False),
                      mock.patch.object(prompts, "answered_unattended"),
                      mock.patch.object(source, "adopt_device"),
                      mock.patch.object(source, "converted_here", return_value=False),
                      mock.patch.object(records, "DEVICES", Path("/nonexistent/devices")),
                      mock.patch.object(hostsys, "local_ip_towards", return_value="192.0.2.110"),
                      mock.patch.object(hostsys, "mac_of", return_value="12:34:56:ab:cd:ef"),
                      # A question no test expects fails it, rather than waiting on a keyboard.
                      mock.patch.object(prompts, "ask_choice", side_effect=AssertionError("asked")),
                      mock.patch.object(prompts, "ask_secret", side_effect=AssertionError("asked"))):
            patch.start()
            self.addCleanup(patch.stop)
        from tools.autoflash.routes.espressif import helper
        self.record = None   # the run's record on the installer, where a test gives one
        patch = mock.patch.object(helper, "record_on", side_effect=lambda ctx, host: self.record)
        self.record_read = patch.start()
        self.addCleanup(patch.stop)
        # An Espressif device's installer, unless a test says otherwise.
        patch = mock.patch.object(source, "installer_routes", return_value=helper)
        patch.start()
        self.addCleanup(patch.stop)
        # The device's Tasmota wants this password, and none other - until it is
        # cleared on the device (None).
        self.wanted = "s3cret-71"

        def fake_device(host, user=None, password=None, timeout=10.0):
            return mock.Mock(host=host, wants_password=mock.Mock(
                side_effect=lambda *_: self.wanted is not None and password != self.wanted))
        patch = mock.patch.object(device, "Device", side_effect=fake_device)
        patch.start()
        self.addCleanup(patch.stop)

    def ctx(self, **inputs):
        from types import SimpleNamespace
        done = inputs.pop("done", ())
        state = SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__, is_done=lambda step: step in done)
        self.made = SimpleNamespace(state=state, web_password=None, esphome_login=None, firmware_given=None)
        return self.made


class RestartingDeviceTests(FirmwareSearchCase):
    """A device given by address that does not answer yet: waited for if this
    computer converted it, never taken for one on Sonoff's firmware."""

    def setUp(self):
        super().setUp()
        for owner, name, value in ((detect, "answers_as_tasmota", False), (source.time, "sleep", None)):
            patch = mock.patch.object(owner, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def find(self, answers, *, known=True, mac="12:34:56:ab:cd:ef", clock=None):
        macs = {"12:34:56:ab:cd:ef"} if known else set()
        with mock.patch.object(source, "known_macs", return_value=macs), \
                mock.patch.object(hostsys, "mac_of", return_value=mac), \
                mock.patch.object(detect, "identify", side_effect=answers) as asked, \
                mock.patch.object(source.time, "monotonic", side_effect=clock or (lambda: 0.0)):
            return source.find_current_firmware(self.ctx(device_ip="192.0.2.137")), asked.call_count

    def test_a_device_it_converted_is_waited_for(self):
        self.assertEqual(self.find([None, None, "esphome"], clock=lambda: 1000.0), ("esphome", 3))
        self.assertEqual(source.time.sleep.call_args_list, [mock.call(5)] * 2)   # a pause between looks

    def test_with_no_mac_to_go_on_any_conversion_here_is_reason_to_wait(self):
        source.converted_here.return_value = True
        self.assertEqual(self.find([None, "esphome"], known=False, mac=None), ("esphome", 2))

    def test_a_device_it_never_converted_is_not(self):
        self.assertEqual(self.find([None], known=False), ("sonoff", 1))

    def test_it_stops_waiting_after_the_grace_and_goes_to_sonoffs_route(self):
        times = iter([0.0, 0.0, source.RESTART_GRACE + 1])
        self.assertEqual(self.find([None, None], clock=lambda: next(times)), ("sonoff", 2))

    def test_a_tasmota_without_its_template_answers_so_is_not_waited_for(self):
        detect.answers_as_tasmota.return_value = True
        with mock.patch.object(detect, "identify", return_value=None) as asked:
            self.assertIsNone(source.identify_once_restarted(self.ctx(), "192.0.2.137"))
        asked.assert_called_once()


class TasmotaWebPasswordTests(FirmwareSearchCase):
    """A device on Tasmota with a web password: asked for it, before anything
    needs it, where someone can type it; stopped, saying what to give, where
    nobody can.  Each try is checked on the device."""

    def test_a_device_given_by_address_is_asked_for_it_then_found(self):
        ctx = self.ctx(device_ip="192.0.2.137")
        answers = {None: "locked", "s3cret-71": "tasmota"}
        with mock.patch.object(detect, "identify",
                               side_effect=lambda host, password=None, **_: answers[password]), \
                mock.patch.object(prompts, "ask_choice", return_value=0) as menu, \
                mock.patch.object(prompts, "ask_secret", side_effect=["not-it-9", "s3cret-71"]) as asked:
            self.assertEqual(source.find_current_firmware(ctx), "tasmota")
        self.assertEqual(asked.call_count, 2)  # the wrong one refused on the device
        self.assertEqual(menu.call_args.args[1][0], "Type its web password")
        self.assertIn("I have removed it", menu.call_args.args[1][1])
        self.assertEqual(ctx.web_password, "s3cret-71")
        self.private.assert_any_call("s3cret-71", "tasmota-password")  # kept out of the log

    def test_unattended_it_stops_saying_what_to_give(self):
        with mock.patch.object(prompts, "UNATTENDED", True), \
                mock.patch.object(detect, "identify", return_value="locked"), \
                mock.patch.object(prompts, "ask_secret") as asked:
            with self.assertRaisesRegex(errors.Abort, "web password.*--web-password.*AUTOFLASH_WEB_PASSWORD"):
                source.find_current_firmware(self.ctx(device_ip="192.0.2.137"))
        asked.assert_not_called()

    def test_asked_again_until_it_takes_one_or_the_run_is_stopped(self):
        with mock.patch.object(detect, "identify", return_value="locked"), \
                mock.patch.object(prompts, "ask_choice", side_effect=[0, 0, prompts.QuitRun("quit")]), \
                mock.patch.object(prompts, "ask_secret", return_value="not-it-9") as asked:
            with self.assertRaises(prompts.QuitRun):
                source.find_current_firmware(self.ctx(device_ip="192.0.2.137"))
        self.assertEqual(asked.call_count, 2)

    def test_trying_again_once_it_is_cleared_goes_on_without_one(self):
        ctx = self.ctx(device_ip="192.0.2.137")

        choices = []

        def try_again(*_):
            choices.append(1)
            if len(choices) == 2:
                self.wanted = None  # cleared on the device before choosing again
            return 1
        answers = {None: "locked", "s3cret-71": "tasmota"}
        with mock.patch.object(detect, "identify",
                               side_effect=lambda host, password=None, **_: answers[password]
                               if self.wanted else "tasmota"), \
                mock.patch.object(prompts, "ask_choice", side_effect=try_again), \
                mock.patch.object(prompts, "ask_secret") as asked:
            self.assertEqual(source.find_current_firmware(ctx), "tasmota")
        asked.assert_not_called()
        self.assertIsNone(ctx.web_password)
        output.show.assert_any_call("! Tasmota there still has a web password.", output.BOLD, output.YELLOW)  # tried too soon

    def test_found_on_the_network_it_is_offered_and_asked_for_once_chosen(self):
        locked = detect.Found("192.0.2.42", "locked", "12:34:56:ab:cd:ef")
        with mock.patch.object(detect, "converted_devices", return_value=[locked]), \
                mock.patch.object(detect, "identify", return_value="tasmota") as identify, \
                mock.patch.object(prompts, "ask_choice", side_effect=[0, 0]) as menu, \
                mock.patch.object(prompts, "ask_secret", return_value="s3cret-71"):
            self.assertEqual(source.find_current_firmware(self.ctx()), "tasmota")
        self.assertIn("web password", menu.call_args_list[0].args[1][0])  # the device, then its password
        identify.assert_called_with("192.0.2.42", password="s3cret-71", esphome_login=None)
        chosen = source.adopt_device.call_args.args[1]
        self.assertEqual((chosen.host, chosen.firmware), ("192.0.2.42", "tasmota"))

    def test_unattended_one_found_locked_is_left_out_and_named(self):
        found = [detect.Found("192.0.2.137", "tasmota", "12:34:56:ab:cd:ef", "tasmota-ABCDEF"),
                 detect.Found("192.0.2.42", "locked", "aa:bb:cc:dd:ee:ff")]
        with mock.patch.object(prompts, "UNATTENDED", True), \
                mock.patch.object(detect, "converted_devices", return_value=found), \
                mock.patch.object(prompts, "ask_choice") as menu:
            self.assertEqual(source.find_current_firmware(self.ctx()), "tasmota")
        menu.assert_not_called()  # the one S60 that answered is the device, as before
        self.assertEqual(source.adopt_device.call_args.args[1].host, "192.0.2.137")
        told = " ".join(str(call.args[0]) for call in output.tell.call_args_list)
        self.assertIn("192.0.2.42", told)
        self.assertIn("--web-password", told)

    def test_unattended_a_device_this_computer_converted_found_locked_stops_the_run(self):
        # Gone on to Sonoff's route instead, the run would fail later, and less clearly.
        locked = [detect.Found("192.0.2.42", "locked", "12:34:56:ab:cd:ef")]
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "12-34-56-ab-cd-ef").mkdir()
            with mock.patch.object(prompts, "UNATTENDED", True), \
                    mock.patch.object(records, "DEVICES", Path(directory)), \
                    mock.patch.object(detect, "converted_devices", return_value=locked):
                with self.assertRaisesRegex(errors.Abort, "192.0.2.42 has a web password.*--web-password"):
                    source.find_current_firmware(self.ctx())
            # One it does not know is only named: the device may be on Sonoff's firmware still.
            with mock.patch.object(prompts, "UNATTENDED", True), \
                    mock.patch.object(records, "DEVICES", Path(directory) / "none"), \
                    mock.patch.object(detect, "converted_devices", return_value=locked):
                self.assertEqual(source.find_current_firmware(self.ctx()), "sonoff")

    def test_a_run_carried_on_from_tasmota_is_asked_before_any_step(self):
        ctx = self.ctx(device_ip="192.0.2.137", source="tasmota")
        ctx.device = mock.Mock(wants_password=mock.Mock(return_value=True))
        with mock.patch.object(prompts, "ask_choice", return_value=0), \
                mock.patch.object(prompts, "ask_secret", return_value="s3cret-71"):
            unlock.unlock_tasmota(ctx)
        self.assertEqual(ctx.web_password, "s3cret-71")
        # Past L2 the device runs only firmware this tool put on; from ESPHome, none of the device's Tasmota.
        for inputs in ({"source": "tasmota", "done": ("L2",)}, {"source": "esphome"}, {}):
            ctx = self.ctx(device_ip="192.0.2.137", **inputs)
            ctx.device = mock.Mock()
            unlock.unlock_tasmota(ctx)
            ctx.device.wants_password.assert_not_called()


class DiscoverySearchTests(FirmwareSearchCase):
    """The run searches the network its internet goes through first, and reads
    this computer's other networks only if no device is there - once, however
    often it looks again while a device it converted restarts."""

    def found(self):
        return [detect.Found("192.0.2.137", "tasmota", "12:34:56:ab:cd:ef", "tasmota-ABCDEF")]

    def test_the_default_network_first_its_others_not_read_when_the_device_is_there(self):
        searched = []

        def search(near, *, others=None, **_):
            searched.append(near)
            return self.found()
        with mock.patch.object(prompts, "UNATTENDED", True), \
                mock.patch.object(detect, "converted_devices", side_effect=search), \
                mock.patch.object(hostsys, "lan_networks", return_value={"10.0.5.9": 24}) as lan:
            self.assertEqual(source.find_current_firmware(self.ctx()), "tasmota")
        self.assertEqual(searched, ["192.0.2.110"])   # local_ip_towards: the default network
        lan.assert_not_called()

    def test_it_looks_with_the_stages_spinner_turning(self):
        # Seen: "Looking for supported devices on your network..." still for
        # its 5-10 s, as if nothing were happening.
        waits = []

        def search(near, **_):
            waits.append(("searched", near))
            return self.found()

        @contextlib.contextmanager
        def working(text):
            waits.append(text)
            yield
        with mock.patch.object(prompts, "UNATTENDED", True), \
                mock.patch.object(output, "working", working), \
                mock.patch.object(detect, "converted_devices", side_effect=search):
            self.assertEqual(source.find_current_firmware(self.ctx()), "tasmota")
        self.assertEqual(waits, ["Looking for supported devices on your network...", ("searched", "192.0.2.110")])

    def test_the_other_networks_are_read_once_however_often_it_looks(self):
        looks = []

        def search(near, *, others=None, **_):
            looks.append(dict(others()))
            others()
            return self.found() if len(looks) == 3 else []
        with mock.patch.object(prompts, "UNATTENDED", True), \
                mock.patch.object(source, "converted_here", return_value=True), \
                mock.patch.object(time, "sleep") as slept, \
                mock.patch.object(detect, "converted_devices", side_effect=search), \
                mock.patch.object(hostsys, "lan_networks", return_value={"10.0.5.9": 24}) as lan:
            self.assertEqual(source.find_current_firmware(self.ctx()), "tasmota")
        self.assertEqual(looks, [{"10.0.5.9": 24}] * 3)
        self.assertEqual(slept.call_args_list, [mock.call(5)] * 2)   # a pause between looks
        lan.assert_called_once()


class ReadoutLeftItTests(FirmwareSearchCase):
    """A device a readout put its firmware on and was cut off from may be
    restarting, as one a conversion left: looked for again before it is taken
    to run Sonoff's firmware, whichever chip family's readout it was."""

    def setUp(self):
        super().setUp()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for patch in (mock.patch.object(records, "CAPTURES", self.root),
                      mock.patch.object(source, "converted_here", side_effect=REAL_CONVERTED_HERE),
                      mock.patch.object(source.time, "sleep"),
                      mock.patch.object(prompts, "UNATTENDED", True),
                      mock.patch.object(output, "working", lambda text: contextlib.nullcontext())):
            patch.start()
            self.addCleanup(patch.stop)

    def ctx(self, **inputs):
        here = self.root / "here"
        here.mkdir(exist_ok=True)
        ctx = super().ctx(**inputs)
        ctx.dir = here
        return ctx

    def earlier_readout(self, state):
        directory = self.root / "devices" / "12-34-56-ab-cd-ef" / records.RUNS / "20261101-000000"
        shutil.rmtree(self.root / "devices", ignore_errors=True)
        directory.mkdir(parents=True)
        RunState.open(directory).set_input(readout.STATE_KEY, state)

    def search(self, *sweeps):
        """The firmware found when each sweep answers in turn, and how many were made."""
        answers = list(sweeps)
        with mock.patch.object(detect, "converted_devices", side_effect=lambda *a, **k: answers.pop(0)) as made, \
                mock.patch.object(source, "adopt_device"):
            return source.find_current_firmware(self.ctx()), made.call_count

    def test_a_readout_that_wrote_gives_the_device_a_second_look(self):
        beken = detect.Found("192.0.2.137", "openbeken", "12:34:56:ab:cd:ef", "OpenBeken")
        for state in readout.WROTE:   # an Espressif device's reader sent, a Beken device's in place
            with self.subTest(state=state):
                self.earlier_readout(state)
                self.assertEqual(self.search([], [beken]), ("openbeken", 2))

    def test_it_is_taken_for_sonoffs_only_once_the_second_look_finds_nothing_too(self):
        self.earlier_readout(readout.REPLACED)
        with mock.patch.object(source.time, "monotonic", side_effect=[0.0, 0.0, source.RESTART_GRACE + 1]):
            self.assertEqual(self.search([], []), ("sonoff", 2))

    def test_a_readout_that_wrote_nothing_does_not(self):
        for state in ("started", "read"):
            with self.subTest(state=state):
                self.earlier_readout(state)
                self.assertEqual(self.search([]), ("sonoff", 1))


class EsphomeWebLoginTests(unittest.TestCase):
    """A device on ESPHome with a web login (web_server's auth:): asked for it,
    user name and password, before anything needs it, where someone can type
    it; stopped, saying what to give, where nobody can.  Each try is checked
    on the device's page."""

    LOGIN = ("admin", "w3b-pass")

    def setUp(self):
        self.private = mock.Mock()
        for patch in (mock.patch.object(output, "say"), mock.patch.object(output, "tell"),
                      mock.patch.object(output, "show"),
                      mock.patch.object(prompts, "section"),
                      mock.patch.object(output, "transient_begin"),
                      mock.patch.object(output, "transient_end"),
                      mock.patch.object(output, "private", self.private),
                      mock.patch.object(prompts, "UNATTENDED", False),
                      mock.patch.object(prompts, "answered_unattended"),
                      mock.patch.object(source, "adopt_device"),
                      mock.patch.object(source, "converted_here", return_value=False),
                      mock.patch.object(records, "DEVICES", Path("/nonexistent/devices")),
                      mock.patch.object(hostsys, "local_ip_towards", return_value="192.0.2.110"),
                      mock.patch.object(hostsys, "mac_of", return_value="12:34:56:ab:cd:ef"),
                      # A question no test expects fails it, rather than waiting on a keyboard.
                      mock.patch.object(prompts, "ask_choice", side_effect=AssertionError("asked")),
                      mock.patch.object(prompts, "ask_text", side_effect=AssertionError("asked")),
                      mock.patch.object(prompts, "ask_secret", side_effect=AssertionError("asked"))):
            patch.start()
            self.addCleanup(patch.stop)
        # The device's page wants this login, and none other - until removed (None).
        self.wanted, self.given = self.LOGIN, None
        for patch in (mock.patch.object(esphome, "use_login",
                                        side_effect=lambda host, *login: setattr(self, "given", login)),
                      mock.patch.object(esphome, "page",
                                        side_effect=lambda host, *_: "login" if self.wanted and
                                        self.given != self.wanted else "esphome")):
            patch.start()
            self.addCleanup(patch.stop)

    def ctx(self, **inputs):
        from types import SimpleNamespace
        state = SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__, is_done=lambda step: False)
        return SimpleNamespace(state=state, web_password=None, esphome_login=None)

    def identify(self, host, password=None, esphome_login=None, **_):
        return "esphome" if not self.wanted or esphome_login == self.wanted else "esphome-login"

    def test_a_device_given_by_address_is_asked_for_it_then_found(self):
        ctx = self.ctx(device_ip="192.0.2.50")
        with mock.patch.object(detect, "identify", side_effect=self.identify), \
                mock.patch.object(prompts, "ask_choice", return_value=0) as menu, \
                mock.patch.object(prompts, "ask_text", return_value="admin"), \
                mock.patch.object(prompts, "ask_secret", side_effect=["not-it-9", "w3b-pass"]) as asked:
            self.assertEqual(source.find_current_firmware(ctx), "esphome")
        self.assertEqual(asked.call_count, 2)  # the wrong one refused on the device
        self.assertEqual(menu.call_args.args[1][0], "Type its web login")
        self.assertEqual(ctx.esphome_login, self.LOGIN)
        self.private.assert_any_call("w3b-pass", "esphome-web-password")  # kept out of the log

    def test_unattended_it_stops_saying_what_to_give(self):
        with mock.patch.object(prompts, "UNATTENDED", True), \
                mock.patch.object(detect, "identify", side_effect=self.identify):
            with self.assertRaisesRegex(errors.Locked, "web login, which this run was not given: give it with "
                                        "--esphome-web-user.*AUTOFLASH_ESPHOME_WEB_PASSWORD"):
                source.find_current_firmware(self.ctx(device_ip="192.0.2.50"))

    def test_trying_again_once_it_is_removed_goes_on_without_one(self):
        ctx = self.ctx(device_ip="192.0.2.50")
        choices = []

        def try_again(*_):
            choices.append(1)
            if len(choices) == 2:
                self.wanted = None  # removed from its config, and that installed
            return 1
        with mock.patch.object(detect, "identify", side_effect=self.identify), \
                mock.patch.object(prompts, "ask_choice", side_effect=try_again):
            self.assertEqual(source.find_current_firmware(ctx), "esphome")
        self.assertIsNone(ctx.esphome_login)
        output.show.assert_any_call("! ESPHome there still has a web login.", output.BOLD, output.YELLOW)  # tried too soon

    def test_found_on_the_network_it_is_offered_and_asked_for_once_chosen(self):
        locked = detect.Found("192.0.2.42", "esphome-login", "12:34:56:ab:cd:ef")
        with mock.patch.object(detect, "converted_devices", return_value=[locked]), \
                mock.patch.object(detect, "identify", side_effect=self.identify), \
                mock.patch.object(prompts, "ask_choice", side_effect=[0, 0]) as menu, \
                mock.patch.object(prompts, "ask_text", return_value="admin"), \
                mock.patch.object(prompts, "ask_secret", return_value="w3b-pass"):
            self.assertEqual(source.find_current_firmware(self.ctx()), "esphome")
        self.assertIn("web login", menu.call_args_list[0].args[1][0])  # the device, then its login
        chosen = source.adopt_device.call_args.args[1]
        self.assertEqual((chosen.host, chosen.firmware), ("192.0.2.42", "esphome"))

    def test_unattended_one_found_with_a_login_is_left_out_and_named(self):
        found = [detect.Found("192.0.2.137", "tasmota", "12:34:56:ab:cd:ef", "tasmota-ABCDEF"),
                 detect.Found("192.0.2.42", "esphome-login", "aa:bb:cc:dd:ee:ff")]
        with mock.patch.object(prompts, "UNATTENDED", True), \
                mock.patch.object(detect, "converted_devices", return_value=found):
            self.assertEqual(source.find_current_firmware(self.ctx()), "tasmota")
        told = " ".join(str(call.args[0]) for call in output.tell.call_args_list)
        self.assertIn("the ESPHome at 192.0.2.42", told)
        self.assertIn("--esphome-web-user", told)


class NothingAnsweringTests(unittest.TestCase):
    """A device given by its address with nothing at all there - not on the
    network - stops the run there, saying so, rather than being taken for one
    on Sonoff's and sent to eWeLink (seen on a real device switched off,
    2026-11-07)."""

    def run_on(self, mac, known):
        with tempfile.TemporaryDirectory() as tmp:
            state = RunState.open(Path(tmp) / "run")
            state.set_input("device_ip", "192.0.2.52")
            ctx = SimpleNamespace(state=state)
            with mock.patch.object(source, "identify_once_restarted", return_value=None), \
                    mock.patch.object(source.hostsys, "mac_of", return_value=mac), \
                    mock.patch.object(source.detect, "answers_as_tasmota", return_value=False), \
                    mock.patch.object(source, "known_macs", return_value=known):
                return source.find_current_firmware(ctx)

    def test_nothing_at_the_address(self):
        with self.assertRaisesRegex(routes.Abort, "nothing answers at 192.0.2.52"):
            self.run_on(None, set())

    def test_one_on_the_network_that_answers_nothing_is_still_asked_of_ewelink(self):
        # An S61 on Sonoff's firmware answers nothing on the LAN, converted here before or not.
        self.assertEqual(self.run_on("12:34:56:ab:cd:01", set()), "sonoff")
        self.assertEqual(self.run_on("12:34:56:ab:cd:ef", {"12:34:56:ab:cd:ef"}), "sonoff")



class FoundByAddressTests(FirmwareSearchCase):
    def test_a_converted_device_given_by_address_is_the_runs(self):
        with mock.patch.object(detect, "identify", return_value="tasmota"), \
                mock.patch.object(espressif_source, "past_the_commit", side_effect=lambda ctx, running: running):
            self.assertEqual(source.find_current_firmware(self.ctx(device_ip="192.0.2.137")), "tasmota")
        found = source.adopt_device.call_args.args[1]
        self.assertEqual((found.host, found.firmware, found.mac), ("192.0.2.137", "tasmota", "12:34:56:ab:cd:ef"))


class FoundOnTheNetworkTests(FirmwareSearchCase):
    def search(self, *found, choice=None):
        asked = mock.Mock(return_value=choice)
        with mock.patch.object(detect, "converted_devices", return_value=list(found)), \
                mock.patch.object(prompts, "ask_choice", asked), \
                mock.patch.object(source, "esphome_safe_mode", side_effect=lambda ctx, running: "esphome") \
                as self.safe_mode, \
                mock.patch.object(espressif_source, "past_the_commit", side_effect=lambda ctx, running: running):
            return source.find_current_firmware(self.ctx()), asked.call_args

    def test_attended_one_found_is_still_asked_about(self):
        # It may be another device: the one the run is for may be on Sonoff's firmware.
        tasmota = detect.Found("192.0.2.137", "tasmota", "12:34:56:ab:cd:ef", "tasmota-ABCDEF")
        running, asked = self.search(tasmota, choice=1)
        self.assertEqual(running, "sonoff")
        self.assertEqual(len(asked.args[1]), 2)
        source.adopt_device.assert_not_called()

    def test_the_mover_found_is_checked_for_esphomes_safe_mode(self):
        mover = detect.Found("192.0.2.137", "midway", "12:34:56:ab:cd:ef", "the mover")
        self.assertEqual(self.search(mover, choice=0)[0], "esphome")
        startup = detect.Found("192.0.2.137", "midway", "12:34:56:ab:cd:ef", "the startup firmware")
        self.assertEqual(self.search(startup, choice=0)[0], "midway")
        self.safe_mode.assert_not_called()
        hub = detect.Found("192.0.2.137", "tasmota", "12:34:56:ab:cd:ef", "the mover")
        self.assertEqual(self.search(hub, choice=0)[0], "tasmota")
        self.safe_mode.assert_not_called()

    def test_a_beken_esphome_found_by_its_update_service_alone_is_checked_too(self):
        # An S61's ESPHome in safe mode: LibreTiny's port, no page (detect).
        update_only = detect.Found("192.0.2.137", "esphome-update", "12:34:56:ab:cd:ef")
        self.assertEqual(self.search(update_only, choice=0)[0], "esphome")
        self.safe_mode.assert_called_once()

    def test_an_installer_no_conversion_left_goes_on_from_sonoffs_firmware(self):
        from tools.autoflash.routes.espressif import installer
        bridge = detect.Found("192.0.2.137", "installer", "12:34:56:ab:cd:ef", "the installer")
        with mock.patch.object(source, "last_run", return_value="readout"), \
                mock.patch.object(installer, "restart_into_sonoff", return_value=True) as restarted:
            self.assertEqual(self.search(bridge, choice=0)[0], "sonoff")
        restarted.assert_called_once_with(mock.ANY, "192.0.2.137")
        source.adopt_device.assert_not_called()


class ReadoutFirmwareTests(FirmwareSearchCase):
    """A Beken device a readout stopped part way left on its readout firmware."""

    def test_given_by_address_it_is_taken_as_that(self):
        with mock.patch.object(detect, "identify", return_value="readout"):
            self.assertEqual(source.find_current_firmware(self.ctx(device_ip="192.0.2.137")), "readout")
        self.assertEqual(source.adopt_device.call_args.args[1].firmware, "readout")

    def test_never_taken_for_tasmota_without_its_template(self):
        # As a fault run found it: an OpenBeken not told apart, at a MAC this
        # computer knows, answering Tasmota's commands - sent the Espressif way.
        tasmota = mock.Mock(return_value=mock.Mock(command=mock.Mock(return_value={"Status": {}})))
        with mock.patch.object(detect, "identify", return_value=None), \
                mock.patch.object(detect, "Device", tasmota), \
                mock.patch.object(detect.openbeken, "is_openbeken", return_value=True), \
                mock.patch.object(source, "known_macs", return_value={"12:34:56:ab:cd:ef"}), \
                mock.patch.object(source, "RESTART_GRACE", 0.0):   # not waited for as restarting
            self.assertNotEqual(source.find_current_firmware(self.ctx(device_ip="192.0.2.137")), "untemplated")


class OpenBekenWebPasswordTests(FirmwareSearchCase):
    """A device on OpenBeken with a web password, as a Tasmota with one: asked
    for it where someone can type it, then found as what it is; stopped,
    saying what to give, where nobody can."""

    def found(self, ctx):
        answers = {None: "openbeken-locked", "made-up-pw-1": "openbeken"}
        asked = []
        with mock.patch.object(detect, "identify", side_effect=lambda host, password=None, **_: answers[password]), \
                mock.patch.object(unlock, "ask_openbeken_password",
                                  side_effect=lambda ctx, host: asked.append(host) or
                                  setattr(ctx, "web_password", "made-up-pw-1")), \
                mock.patch.object(detect, "openbeken_device", side_effect=lambda host, timeout=3.0, password=None:
                                  detect.Found(host, answers[password], kind="sonoff-s61")):
            return source.find_current_firmware(ctx), asked

    def test_a_device_given_by_address_is_asked_for_it_then_found(self):
        running, asked = self.found(self.ctx(device_ip="192.0.2.137"))
        self.assertEqual((running, asked), ("openbeken", ["192.0.2.137"]))
        self.assertEqual(source.adopt_device.call_args.args[1].kind, "sonoff-s61")

    def test_unattended_it_stops_saying_what_to_give(self):
        with mock.patch.object(prompts, "UNATTENDED", True):
            with self.assertRaisesRegex(errors.Locked, "OpenBeken on the device at 192.0.2.137 has a web password, "
                                        "which this run was not given: give it with --web-password"):
                self.found(self.ctx(device_ip="192.0.2.137"))


class InstallerFoundTests(FirmwareSearchCase):
    """This tool's installer (the bridge) found running is carried on as a
    conversion only where one left it: this computer's unfinished conversion,
    or no Sonoff firmware left to start, which only a conversion's upload takes.
    Any other - a readout's, the same program, or one no run here left - is
    restarted into Sonoff's firmware and the run goes on from there; where it
    will not restart, nothing is done."""

    def find(self, last, fallback=True, restarts=True):
        from tools.autoflash.routes.espressif import helper, installer
        with mock.patch.object(detect, "identify", return_value="installer"), \
                mock.patch.object(helper, "restarts_into_sonoff", return_value=fallback) as self.fallback, \
                mock.patch.object(installer, "restart_into_sonoff", return_value=restarts) as self.restarted, \
                mock.patch.object(espressif_source, "past_the_commit", side_effect=lambda ctx, running: running), \
                mock.patch.object(source, "last_run", return_value=last) as self.asked:
            return source.find_current_firmware(self.ctx(device_ip="192.0.2.137"))

    def test_left_by_a_readout_it_is_restarted_into_sonoff(self):
        self.assertEqual(self.find("readout"), "sonoff")
        self.restarted.assert_called_once_with(mock.ANY, "192.0.2.137")
        self.assertEqual(self.asked.call_args.args[1], "12:34:56:ab:cd:ef")

    def test_left_by_a_conversion_here_it_carries_on(self):
        self.assertEqual(self.find("conversion"), "installer")
        self.restarted.assert_not_called()

    def test_with_no_run_here_and_sonoff_there_it_is_restarted(self):
        # A readout run on another computer, say: never taken for a conversion.
        self.assertEqual(self.find(None, fallback=True), "sonoff")
        self.restarted.assert_called_once()

    def test_whether_it_restarts_into_sonoff_is_asked_as_r1_asks_it(self):
        # Seen by review: this path took any fallback (has_fallback), where
        # R1 holds it to Sonoff's own app - ESPHome written beside the helper
        # would have been restarted into.
        self.find(None, fallback=True)
        self.fallback.assert_called_once_with("192.0.2.137")

    def test_with_no_run_here_and_no_sonoff_left_it_carries_on(self):
        # An upload into Sonoff's slot cut off: only a conversion makes one.
        self.assertEqual(self.find(None, fallback=False), "installer")
        self.restarted.assert_not_called()

    def test_with_no_run_here_its_record_carries_it_on(self):
        # Begun on another computer: carried on, never restarted into Sonoff.
        from tests.autoflash.test_run_record import RECORD
        self.record = RECORD
        self.assertEqual(self.find(None, fallback=True), "installer")
        self.restarted.assert_not_called()
        self.assertIs(self.made.device_record, RECORD)
        self.record_read.assert_called_once_with(self.made, "192.0.2.137")

    def test_another_firmware_given_leaves_the_record_out_and_sonoffs_whole_firmware_is_restarted(self):
        # Seen by review: on another computer --firmware sonoff was refused
        # for the record, and --new, which the refusal said, found it again.
        from tests.autoflash.test_run_record import RECORD
        from tools.autoflash import run_record
        self.record_read.side_effect = lambda ctx, host: run_record.to_carry_on(ctx, RECORD)
        made = self.ctx

        def given(**inputs):
            found = made(**inputs)
            found.firmware_given = "sonoff"
            return found
        with mock.patch.object(self, "ctx", given):
            self.assertEqual(self.find(None, fallback=True), "sonoff")
        self.restarted.assert_called_once()
        self.assertIsNone(self.made.device_record)
        self.assertIn("left out: --firmware sonoff was given", output.tell.call_args_list[0].args[0])

    def test_a_record_outweighs_a_readout_here(self):
        # A readout writes none: a record there is a conversion's.
        from tests.autoflash.test_run_record import RECORD
        self.record = RECORD
        self.assertEqual(self.find("readout"), "installer")
        self.restarted.assert_not_called()

    def test_this_computers_own_conversion_reads_no_record(self):
        self.assertEqual(self.find("conversion"), "installer")
        self.record_read.assert_not_called()

    def test_one_that_will_not_restart_has_nothing_done(self):
        with self.assertRaisesRegex(errors.Abort, "left by a readout stopped part way, and would not restart: "
                                                  "switch it off and on"):
            self.find("readout", restarts=False)
        source.adopt_device.assert_not_called()

    def test_the_last_run_on_that_device_says_what_it_was(self):
        from tools.autoflash import readout, routes
        with tempfile.TemporaryDirectory() as tmp:
            runs_made = []

            def make(name, mac, **inputs):
                path = Path(tmp) / name
                state = RunState.open(path)
                for key, value in inputs.items():
                    state.set_input(key, value)
                runs_made.append((path, mac))
            make("1", "12:34:56:ab:cd:ef", **{readout.STATE_KEY: "sent"})
            make("2", "aa:bb:cc:dd:ee:ff", source="sonoff", firmware="tasmota")
            make("4", "aa:bb:cc:dd:ee:01", firmware="tasmota")   # its firmware chosen, its source not yet found
            make("3", "12:34:56:ab:cd:ef")   # stopped before it knew where it went: passed over
            here = SimpleNamespace(dir=Path(tmp) / "now")
            macs = dict(runs_made)
            with mock.patch.object(runs, "run_directories", return_value=[path for path, _ in runs_made]), \
                    mock.patch.object(records, "mac_of_run", side_effect=lambda path: macs.get(path)):
                self.assertEqual(source.last_run(here, "12:34:56:ab:cd:ef"), "readout")
                self.assertEqual(source.last_run(here, "aa:bb:cc:dd:ee:ff"), "conversion")
                self.assertEqual(source.last_run(here, "aa:bb:cc:dd:ee:01"), "conversion")
                with mock.patch.object(routes, "steps_of", return_value=[("A1", "", None), ("H1", "", None)]), \
                        mock.patch.object(RunState, "is_done", side_effect=lambda step: step == "H1"):
                    self.assertIsNone(source.last_run(here, "aa:bb:cc:dd:ee:ff"))   # finished
                self.assertIsNone(source.last_run(here, "99:99:99:99:99:99"))
                make("5", "aa:bb:cc:dd:ee:ff", source="sonoff", firmware="another")   # a release's that knows more
                make("6", "aa:bb:cc:dd:ee:02", source="sonoff", firmware="another")
                macs.update(runs_made)
                with mock.patch.object(runs, "run_directories", return_value=[path for path, _ in runs_made]):
                    self.assertEqual(source.last_run(here, "aa:bb:cc:dd:ee:ff"), "conversion")   # the one before it
                    self.assertIsNone(source.last_run(here, "aa:bb:cc:dd:ee:02"))



class InstallerOnItsNetworkTests(FirmwareSearchCase):
    """This tool's installer that could not join the home network raises its
    own (names.installer_networks): a run begun anew finding nothing on the
    network looks for it there, for a device this computer left part way,
    and carries on from the installer - never taken for one on Sonoff's
    firmware, which led nowhere (seen in the ESP8266 suite). Taken only
    where the run is clearly for that device: named (--device-mac), or the
    person says so, shown its name and MAC; never by a guess."""

    MAC = "12:34:56:ab:cd:ef"
    # Its MAC ends as MAC's does: its installer's network has the same name.
    TWIN = "12:34:56:01:cd:ef"

    def find(self, *, last="conversion", up=None, device_ip=None, kind=S61, named=None, answer=None,
             unattended=False):
        """Nothing is joined as the device is looked for: the route's first
        contact with the installer joins it (InstallerReachedTests)."""
        from tools.autoflash import join, setup_network
        from tools.autoflash.routes.espressif import installer
        self.scans = []
        self.asked = []

        def scan(wanted, timeout=20.0):
            self.scans.append(wanted)
            return next((network for network in up or () if network.startswith(wanted)), None)

        def ask(question, options, **_):
            self.asked.append((question, options))
            if answer is None:
                raise AssertionError("asked")
            return answer
        lasts = last if isinstance(last, dict) else {self.MAC: last}
        with mock.patch.object(source, "known_macs", return_value=set(lasts)), \
                mock.patch.object(source, "last_run", side_effect=lambda ctx, mac: lasts[mac]), \
                mock.patch.object(source, "kind_left_part_way", return_value=kind), \
                mock.patch.object(source, "kind_from_account", return_value="asked-the-account"), \
                mock.patch.object(source, "device_runs", side_effect=lambda ctx, mac=None: iter(
                    [mock.Mock(input={"device_kind": S61}.get)])), \
                mock.patch.object(records, "read_device", side_effect=lambda mac: {
                    "ewelink_name": f"Lamp {mac[-2:]}"}), \
                mock.patch.object(runs, "file_device") as self.filed, \
                mock.patch.object(prompts, "find_ssid", side_effect=scan), \
                mock.patch.object(prompts, "ask_choice", side_effect=ask), \
                mock.patch.object(prompts, "UNATTENDED", unattended), \
                mock.patch.object(detect, "converted_devices", return_value=[]), \
                mock.patch.object(detect, "identify", return_value=None), \
                mock.patch.object(detect, "answers_as_tasmota", return_value=False), \
                mock.patch.object(hostsys, "mac_of", return_value=None), \
                mock.patch.object(installer, "bridge_answers", side_effect=AssertionError("asked")), \
                mock.patch.object(installer, "ask_to_join_bridge") as self.join_asked, \
                mock.patch.object(join, "wait_until_joined", side_effect=AssertionError("joined")), \
                mock.patch.object(setup_network, "helper_answers", side_effect=AssertionError("asked")):
            ctx = self.ctx(**({"device_ip": device_ip} if device_ip else {}))
            ctx.device_mac_given = named
            return source.find_current_firmware(ctx), ctx.state.input

    def test_named_its_own_network_up_is_the_installers_route(self):
        running, said = self.find(up=["home-wifi", names.interim_name(self.MAC)], named=self.MAC)
        self.assertEqual(running, "installer")
        self.assertEqual((said("device_mac"), said("device_kind")), (self.MAC, S61))
        self.filed.assert_called_once_with(mock.ANY, self.MAC, None)
        self.assertEqual(self.scans, [names.installer_networks(self.MAC)])
        self.assertEqual(self.asked, [])
        source.adopt_device.assert_not_called()
        # Nothing joined (find's mocks fail where anything is): its name only
        # says which device; the route's first contact joins it and checks it.
        self.join_asked.assert_not_called()

    def test_its_ewelink_name_is_kept_out_of_the_log(self):
        # Said before the account is read, which would keep it out otherwise.
        network = names.interim_name(self.MAC)
        with mock.patch.dict(output._private), mock.patch.object(output, "private", self.real_private):
            with self.assertRaises(errors.Abort) as stopped:
                self.find(up=[network], unattended=True)
            said = output.scrub(str(stopped.exception))
        self.assertIn("'<device-name>'", said)
        self.assertNotIn("Lamp", said)

    def test_the_scan_is_on_screen_meanwhile(self):
        with mock.patch.object(output, "working", wraps=output.working) as working:
            self.find(up=[names.interim_name(self.MAC)], named=self.MAC)
        self.assertIn(mock.call("Looking for this tool's installer on its own network..."), working.call_args_list)

    def test_named_unattended_too(self):
        running, said = self.find(up=[names.interim_name(self.MAC)], named=self.MAC, unattended=True)
        self.assertEqual((running, said("device_mac")), ("installer", self.MAC))

    def test_unnamed_the_person_is_asked_shown_its_name_and_mac(self):
        network = names.interim_name(self.MAC)
        running, said = self.find(up=[network], answer=0)
        self.assertEqual((running, said("device_mac")), ("installer", self.MAC))
        (question, options), = self.asked
        self.assertEqual(question, source.CHOOSE)
        self.assertIn(self.MAC, options[0])
        self.assertIn("'Lamp ef'", options[0])
        self.assertIn(network, options[0])
        self.assertIn("Sonoff's firmware", options[1])

    def test_unnamed_the_person_saying_another_device_is_sonoffs_firmware(self):
        running, said = self.find(up=[names.interim_name(self.MAC)], answer=1)
        self.assertEqual((running, said("device_mac")), ("sonoff", None))
        self.filed.assert_not_called()

    def test_unnamed_unattended_it_stops_taking_nothing(self):
        network = names.interim_name(self.MAC)
        with self.assertRaisesRegex(errors.Abort, f"{network}.*{self.MAC}.*Nothing has been done.*--device-mac "
                                    f"{self.MAC}.*--device-ip"):
            self.find(up=[network], unattended=True)
        self.filed.assert_not_called()
        self.assertEqual(self.made.state.input("device_mac"), None)

    def test_by_an_earlier_installers_name_too(self):
        earlier = names.installer_networks(self.MAC)[1]
        self.assertEqual(self.find(up=[earlier], named=self.MAC)[0], "installer")

    def test_its_kind_never_guessed(self):
        # Asked of the account before anything is joined: eWeLink is reached
        # from the home network alone (find's mocks fail where anything is joined).
        running, said = self.find(up=[names.interim_name(self.MAC)], kind=None, named=self.MAC)
        self.assertEqual(said("device_kind"), "asked-the-account")
        self.join_asked.assert_not_called()

    def test_with_its_address_given_and_nothing_there_it_is_said_never_taken(self):
        network = names.interim_name(self.MAC)
        with self.assertRaisesRegex(errors.Abort, f"nothing answers at 192.0.2.137.*{network}.*{self.MAC}.*"
                                    "--device-mac and its MAC in place of --device-ip"):
            self.find(up=[network], device_ip="192.0.2.137")
        self.filed.assert_not_called()
        self.assertEqual(self.made.state.input("device_mac"), None)
        self.assertEqual(self.asked, [])

    def test_none_up_is_sonoffs_firmware_as_before(self):
        self.assertEqual(self.find(up=["home-wifi"])[0], "sonoff")
        self.assertEqual(self.find(up=["home-wifi"], named=self.MAC)[0], "sonoff")
        with self.assertRaisesRegex(errors.Abort, r"nothing answers at 192.0.2.137: check the device is switched "
                                    r"on and on your Wi-Fi, then try again$"):
            self.find(up=["home-wifi"], device_ip="192.0.2.137")

    def test_another_devices_installer_is_not_this_runs(self):
        other = "12:34:56:ab:01:02"
        self.assertEqual(self.find(up=[names.interim_name(other)])[0], "sonoff")
        # Of two this computer left, the one up, as the person says.
        running, said = self.find(last={self.MAC: "conversion", other: "conversion"},
                                  up=[names.interim_name(other)], answer=0)
        self.assertEqual((running, said("device_mac")), ("installer", other))
        self.assertIn(other, self.asked[0][1][0])

    def test_named_another_devices_installer_is_never_looked_for(self):
        other = "12:34:56:ab:01:02"
        running, said = self.find(last={self.MAC: "conversion", other: "conversion"},
                                  up=[names.interim_name(self.MAC)], named=other, unattended=True)
        self.assertEqual((running, said("device_mac")), ("sonoff", None))
        self.assertEqual(self.scans, [names.installer_networks(other)])

    def test_two_whose_networks_share_a_name_are_never_picked_between(self):
        network = names.interim_name(self.MAC)
        self.assertEqual(network, names.interim_name(self.TWIN))
        both = {self.MAC: "conversion", self.TWIN: "conversion"}
        for named in (None, self.MAC, self.TWIN):
            with self.subTest(named=named), \
                    self.assertRaisesRegex(errors.Abort, f"{network}.*{self.TWIN}.*{self.MAC}.*cannot tell which"):
                self.find(last=both, up=[network], named=named, unattended=True)
            self.filed.assert_not_called()
        # The person says which, shown both.
        running, said = self.find(last=both, up=[network], answer=0)
        self.assertEqual((running, said("device_mac")), ("installer", self.TWIN))
        self.assertEqual(len(self.asked[0][1]), 3)
        # Named, whether it is that device, never shown the other (--device-mac: that one and no other).
        for answer, taken in ((0, self.MAC), (1, None)):
            with self.subTest(answer=answer):
                running, said = self.find(last=both, up=[network], named=self.MAC, answer=answer)
                self.assertEqual(said("device_mac"), taken)
                options = self.asked[0][1]
                self.assertEqual(len(options), 2)
                self.assertIn(self.MAC, options[0])
                self.assertNotIn(self.TWIN, " ".join(options))

    def test_looked_for_only_where_a_run_here_left_one(self):
        # Finished, or none: no scan, which takes seconds.
        self.assertEqual(self.find(last=None, up=[names.interim_name(self.MAC)], named=self.MAC)[0], "sonoff")
        self.assertEqual(self.scans, [])

    def test_a_readout_left_is_switched_off_and_on(self):
        network = names.interim_name(self.MAC)
        for how in ({"named": self.MAC}, {"answer": 0}):
            with self.subTest(**how), self.assertRaisesRegex(
                    errors.Abort, f"left by a readout stopped part way.*{network}.*switch the device off and on"):
                self.find(last="readout", up=[network], **how)

    def test_a_named_run_takes_no_other_device_found_on_the_network(self):
        other = detect.Found("192.0.2.60", "tasmota", "12:34:56:ab:01:02")
        with mock.patch.object(source, "known_macs", return_value=set()), \
                mock.patch.object(detect, "converted_devices", return_value=[other]), \
                mock.patch.object(prompts, "UNATTENDED", True):
            ctx = self.ctx()
            ctx.device_mac_given = self.MAC
            self.assertEqual(source.find_current_firmware(ctx), "sonoff")
            source.adopt_device.assert_not_called()
            ctx.device_mac_given = "12:34:56:ab:01:02"
            source.find_current_firmware(ctx)
            source.adopt_device.assert_called_once_with(ctx, other)

class InstallerReachedTests(unittest.TestCase):
    """A run begun on the installer whose own network's name said which
    device it is on (installer_on_its_network) joins it by its route's
    first contact (installer.reach_bridge), never before: there it is held
    to this tool's installer, on the run's device, before anything else -
    then the join noted for the report and the installer given the Wi-Fi,
    as on every route that reaches it there."""

    MAC = "12:34:56:ab:cd:ef"
    TWIN = "12:34:56:01:cd:ef"   # its installer's network has the same name
    NETWORK = names.interim_name(MAC)

    def setUp(self):
        from tools.autoflash.routes.espressif import installer
        self.installer = installer
        self.inputs = {"source": "installer", "device_mac": self.MAC, "device_kind": S61}
        self.ctx = SimpleNamespace(state=SimpleNamespace(input=self.inputs.get, set_input=self.inputs.__setitem__),
                                   finder=SimpleNamespace(poll=lambda: None))
        self.chip = self.MAC   # the MAC the installer reached says
        self.read = []

        def mac(helper, info):
            self.read.append(helper)
            if isinstance(self.chip, Exception):
                raise self.chip
            return self.chip
        for patch in (mock.patch.object(output, "say"), mock.patch.object(output, "tell"),
                      mock.patch.object(output, "log_only"), mock.patch.object(output, "event"),
                      mock.patch.object(output, "progress"), mock.patch.object(output, "progress_clear"),
                      mock.patch.object(prompts, "UNATTENDED", True),
                      mock.patch.object(source, "described", side_effect=lambda ctx, mac: f"the device, MAC {mac}"),
                      mock.patch.object(source, "installer_routes",
                                        return_value=SimpleNamespace(installer_mac=mac)),
                      mock.patch("tools.autoflash.helper_protocol.Helper", return_value=mock.Mock(info=dict)),
                      mock.patch.object(installer, "back_to_usual_wifi")):
            started = patch.start()
            self.addCleanup(patch.stop)
            if patch.attribute == "back_to_usual_wifi":
                self.sent_home = started

    def check(self):
        from tools.autoflash import setup_network
        source.check_installer_reached(self.ctx, self.NETWORK, setup_network.SETUP_HOST)

    def test_on_the_runs_device_it_is_taken_once_a_run(self):
        self.check()
        self.assertFalse(source.checks_installer(self.ctx))
        self.check()
        self.assertEqual(len(self.read), 1)
        self.sent_home.assert_not_called()

    def test_on_another_device_nothing_is_written_and_the_person_is_sent_back(self):
        # A twin's installer raises a network of the same name: the one joined may be its.
        self.chip = self.TWIN
        with self.assertRaisesRegex(errors.Abort, f"on {self.NETWORK} is on the device with MAC {self.TWIN}, so it "
                                    f"is not taken for this run's device, the device, MAC {self.MAC}. Nothing has "
                                    f"been written to the device: .*--device-mac {self.TWIN}$") as stopped:
            self.check()
        self.assertEqual(failures.classify(str(stopped.exception)), "unsafe-state")
        self.sent_home.assert_called_once_with()
        self.assertTrue(source.checks_installer(self.ctx))

    def test_one_whose_mac_cannot_be_told_is_not_taken(self):
        # The run cannot go on from it; Sonoff's firmware, where it is whole, can.
        self.chip = ValueError("its MAC could not be told")
        with self.assertRaisesRegex(errors.Abort, "a device whose MAC it did not say, so it is not taken.*Nothing "
                                    "has been written to the device: switch the device off and on, which takes it "
                                    "back to its Sonoff firmware where the installer has not written over it yet, "
                                    "then run this again$"):
            self.check()
        self.sent_home.assert_called_once_with()

    def test_a_run_not_begun_on_it_is_held_to_its_device_too(self):
        # It joined the installer's network by the name its device's MAC
        # gives: a twin's installer, left up, raises one of the same name.
        for begun in ("sonoff", None, "tasmota"):
            with self.subTest(begun=begun):
                self.inputs["source"] = begun
                vars(self.ctx).pop("installer_checked", None)
                self.chip = self.TWIN
                with self.assertRaisesRegex(errors.Abort, f"is on the device with MAC {self.TWIN}, so it is not "
                                            f"taken for this run's device"):
                    self.check()
                # It sent the installer to the device it found: one that cannot say its MAC goes on, as before.
                self.chip = ValueError("its MAC could not be told")
                self.check()
                self.assertFalse(source.checks_installer(self.ctx))
        # A run that knows no MAC has none to hold it to.
        vars(self.ctx).pop("installer_checked", None)
        self.inputs["device_mac"] = None
        self.read.clear()
        self.check()
        self.assertEqual(self.read, [])

    def test_each_family_tells_its_installers_mac(self):
        # Each family's own reading, held to the run's device: its chip's MAC
        # where it says one, else a stop, never a traceback.
        from tests.autoflash.test_records import efuse_with_mac
        from tests.beken.test_backup import factory_tlv
        from tools.autoflash.setup_network import SETUP_HOST
        from tools.autoflash.routes.beken import helper as beken_helper
        from tools.autoflash.routes.esp8266 import helper as esp8266_helper, images as esp8266_images
        from tools.autoflash.routes.espressif import helper as espressif_helper
        from tools.espressif import esp8266_boot
        flash = bytearray(b"\xff" * 0x400000)
        tlv = factory_tlv([(0x02, b"\x11\x11\x11", bytes.fromhex(self.MAC.replace(":", "")))])
        flash[0x3E0000:0x3E0000 + len(tlv)] = tlv
        layout = esp8266_images.LAYOUTS["esp8266-1m"]
        params = layout.params[0] + esp8266_boot.PARAMS_STATION_MAC
        flash[params:params + 6] = bytes.fromhex(self.MAC.replace(":", ""))
        flash[layout.params[0] + 2 * 0x1000] = 0   # the first copy is the live one
        blank = bytes(0x400000)
        families = ((espressif_helper, {}, lambda read: mock.Mock(efuse=lambda: efuse_with_mac(self.MAC)),
                     lambda read: mock.Mock(efuse=lambda: b"")),
                    (beken_helper, {}, lambda read: mock.Mock(read=read), lambda read: mock.Mock(read=read)),
                    (esp8266_helper, {"flash size": str(layout.size), "chip id": "0xabcdef"},
                     lambda read: mock.Mock(host=SETUP_HOST, read=read),
                     lambda read: mock.Mock(host=SETUP_HOST, read=read)))
        for module, info, told, untold in families:
            for helper, image, taken in ((told, flash, True), (untold, blank, False)):
                with self.subTest(family=module.__name__, taken=taken), \
                        mock.patch.object(source, "installer_routes", return_value=module), \
                        mock.patch("tools.autoflash.helper_protocol.Helper") as made:
                    made.return_value = helper(lambda at, size, image=image: bytes(image[at:at + size]))
                    made.return_value.info.return_value = info
                    vars(self.ctx).pop("installer_checked", None)
                    if taken:
                        self.check()
                        self.assertFalse(source.checks_installer(self.ctx))
                    else:
                        with self.assertRaisesRegex(errors.Abort, "a device whose MAC it did not say"):
                            self.check()

    def waited(self, helper_answers=(), tasmota=False, port=True, counted=True, wants_tasmota=False):
        """installer._wait_for_bridge, something answering on the installer's
        address throughout (`port`, else as it says each look), the installer
        only as `helper_answers` say, others counted (`counted`) as join_bridge
        counts them where nothing answered there before it asked."""
        from tools.autoflash import setup_network
        answers = iter(helper_answers)
        ports = iter(port) if not isinstance(port, bool) else None
        with mock.patch.object(setup_network, "helper_answers", side_effect=lambda *a, **k: next(answers, False)), \
                mock.patch.object(setup_network, "port_open",
                                  side_effect=lambda *a, **k: port if ports is None else next(ports, True)) \
                as self.port, \
                mock.patch.object(setup_network, "tasmota_answers", return_value=tasmota), \
                mock.patch.object(self.installer.time, "sleep"):
            return self.installer._wait_for_bridge(self.ctx, self.NETWORK, timeout=3600, others_counted=counted,
                                                   tasmota=wants_tasmota)

    def test_what_answers_there_but_is_no_installer_is_never_taken(self):
        # The mover, and Tasmota's Safeboot, raise a network of the same name:
        # a run left past the mover's step, begun anew.
        for tasmota, what in ((True, r"is Tasmota \(its Safeboot, say\), not this tool's installer"),
                              (False, f"did not answer as this tool's installer, asked "
                                      f"{source.NOT_THE_INSTALLER_LOOKS} times")):
            for unattended, who in ((True, "run this again with someone at the computer and continue"),
                                    (False, "run this again and continue")):
                with self.subTest(tasmota=tasmota, unattended=unattended), \
                        mock.patch.object(prompts, "UNATTENDED", unattended), self.assertRaisesRegex(
                        errors.Abort, f"^what answers on {self.NETWORK}, the network this tool's installer raises "
                        f"on the device, MAC {self.MAC}, {what}. Nothing has been written to the device: if a run "
                        f"here left it part way, {who} that run where it is offered$") \
                        as stopped:
                    self.sent_home.reset_mock()
                    self.waited(tasmota=tasmota)
                self.assertEqual(failures.classify(str(stopped.exception)), "unsafe-state")
                self.assertEqual(self.port.call_count, source.NOT_THE_INSTALLER_LOOKS)
                self.sent_home.assert_called_once_with()

    def test_one_look_is_no_proof(self):
        # Its network goes for 20 s at a time until joined; the installer, slow to answer once, is still it.
        self.assertIsNone(self.waited([False] * (source.NOT_THE_INSTALLER_LOOKS - 1) + [True]))
        self.sent_home.assert_not_called()

    def test_only_looks_in_a_row_count(self):
        # Its network gone between them, as it goes for 20 s at a time, the count starts again.
        looks = source.NOT_THE_INSTALLER_LOOKS - 1
        self.assertIsNone(self.waited([False] * (3 * looks + 2) + [True],
                                      port=([True] * looks + [False]) * 3 + [True]))
        self.sent_home.assert_not_called()

    def test_what_answered_there_before_this_computer_was_asked_to_join_is_never_counted(self):
        # A home network on 192.168.4.0/24, its router's page at .1: the
        # person not yet joined to the installer's, nothing is to be stopped.
        from tools.autoflash import setup_network
        with mock.patch.object(setup_network, "port_open", return_value=True), \
                mock.patch.object(self.installer, "resend_if_gone_back", return_value=None), \
                mock.patch.object(prompts, "find_ssid", return_value=self.NETWORK), \
                mock.patch.object(self.installer, "ask_to_join_bridge"), \
                mock.patch.object(output, "mark"), \
                mock.patch.object(self.installer, "wait_for_bridge", return_value="192.0.2.52") as waited:
            self.assertEqual(self.installer.join_bridge(self.ctx), "192.0.2.52")
        self.assertFalse(waited.call_args.kwargs["others_counted"])
        self.assertIsNone(self.waited([False] * 20 + [True], counted=False))
        self.sent_home.assert_not_called()
        with mock.patch.object(setup_network, "port_open", return_value=False), \
                mock.patch.object(self.installer, "resend_if_gone_back", return_value=None), \
                mock.patch.object(prompts, "find_ssid", return_value=self.NETWORK), \
                mock.patch.object(self.installer, "ask_to_join_bridge"), \
                mock.patch.object(output, "mark"), \
                mock.patch.object(self.installer, "wait_for_bridge", return_value="192.0.2.52") as waited:
            self.installer.join_bridge(self.ctx)
        self.assertTrue(waited.call_args.kwargs["others_counted"])

    def test_a_run_not_begun_on_it_waits_as_before(self):
        self.inputs["source"] = "sonoff"
        from tools.autoflash import setup_network
        with mock.patch.object(setup_network, "port_open", side_effect=AssertionError("looked")), \
                mock.patch.object(self.installer, "resend_if_gone_back", return_value=None), \
                mock.patch.object(prompts, "find_ssid", return_value=self.NETWORK), \
                mock.patch.object(self.installer, "ask_to_join_bridge"), \
                mock.patch.object(output, "mark"), \
                mock.patch.object(self.installer, "wait_for_bridge", return_value="192.0.2.52") as waited:
            self.installer.join_bridge(self.ctx)
        self.assertFalse(waited.call_args.kwargs["others_counted"])
        self.assertIsNone(self.waited([False] * 20 + [True], counted=False))
        self.port.assert_not_called()

    def test_tasmota_there_is_not_the_installer_on_every_family(self):
        # Espressif's way to the installer looks for an earlier release's
        # interim Tasmota too (helper.reach): on a run begun on the installer
        # its network is not the installer's, as the other families say.
        from tools.autoflash import setup_network
        from tools.autoflash.routes.espressif import helper
        told = f"what answers on {self.NETWORK}.*is Tasmota \\(its Safeboot, say\\), not this tool's installer"
        with self.assertRaisesRegex(errors.Abort, told):
            self.waited(tasmota=True, wants_tasmota=True)
        with mock.patch.object(self.installer, "bridge_answers", return_value=False), \
                mock.patch.object(setup_network, "tasmota_answers", return_value=True), \
                self.assertRaisesRegex(errors.Abort, told) as stopped:
            helper.reach(self.ctx)
        self.assertNotIn("--new", str(stopped.exception))
        self.assertEqual(self.read, [])
        # A run of an earlier release's, begun on Sonoff's firmware, is told so, as before.
        self.inputs["source"] = "sonoff"
        self.assertEqual(self.waited(tasmota=True, wants_tasmota=True, counted=False), self.installer.TASMOTA_THERE)

    def reached(self, joined, gave="192.0.2.52"):
        """installer.reach_bridge: this computer joined to the installer's
        network already (`joined`), or asked to join it (join_bridge)."""
        from tools.autoflash import join, setup_network
        with mock.patch.object(self.installer, "bridge_answers", return_value=joined), \
                mock.patch.object(setup_network, "port_open", return_value=False), \
                mock.patch.object(self.installer, "bridge_on_home_network", return_value=None), \
                mock.patch.object(self.installer, "resend_if_gone_back", return_value=None), \
                mock.patch.object(prompts, "find_ssid", return_value=self.NETWORK), \
                mock.patch.object(self.installer, "ask_to_join_bridge") as self.join_asked, \
                mock.patch.object(self.installer, "wait_for_bridge", return_value=None), \
                mock.patch.object(output, "mark"), mock.patch.object(output, "until_done", contextlib.nullcontext), \
                mock.patch.object(self.installer, "give_installer_wifi", return_value=gave) as self.gave:
            found = self.installer.reach_bridge(self.ctx)
        self.assertEqual(self.inputs.get(join.OWN_NETWORK), [join.NOT_JOINED])   # noted once, for the report
        return found

    def test_joined_at_its_first_contact_it_is_checked_then_given_the_wifi(self):
        self.assertEqual(self.reached(joined=False), "192.0.2.52")
        self.join_asked.assert_called_once_with(self.NETWORK)
        self.assertEqual(len(self.read), 1)
        self.assertEqual(self.gave.call_args.args, (self.ctx, self.NETWORK))

    def test_joined_by_hand_before_it_is_checked_and_given_the_wifi_all_the_same(self):
        self.assertEqual(self.reached(joined=True, gave=None), "192.168.4.1")   # carried on through it
        self.join_asked.assert_not_called()
        self.assertEqual(len(self.read), 1)
        self.gave.assert_called_once()

    def test_another_devices_installer_is_never_given_the_wifi(self):
        self.chip = self.TWIN
        for joined in (False, True):
            with self.subTest(joined=joined), self.assertRaises(errors.Abort):
                self.reached(joined=joined)
            self.gave.assert_not_called()

    def test_a_backup_of_another_chip_than_the_one_named_is_never_taken(self):
        # A sonoff-begun run too: --device-mac is that device and no other.
        from tools.autoflash import join
        self.inputs["source"] = "sonoff"
        source.refuse_another_than_named(self.ctx, self.TWIN)   # none named: filed as the chip says
        self.ctx.device_mac_given = self.MAC
        source.refuse_another_than_named(self.ctx, self.MAC.upper())
        for joined in (False, True):
            self.sent_home.reset_mock()
            with self.subTest(joined=joined), mock.patch.object(join, "on_a_device_network", return_value=joined), \
                    self.assertRaisesRegex(errors.Abort, f"device with MAC {self.TWIN}, not on {self.MAC}, the one "
                                           "given with --device-mac, so it is not taken for this run's device") \
                    as stopped:
                source.refuse_another_than_named(self.ctx, self.TWIN)
            self.assertEqual(failures.classify(str(stopped.exception)), "unsafe-state")
            # Read through the installer's own network: back to the usual Wi-Fi.
            self.assertEqual(self.sent_home.called, joined)


class EsphomeSafeModeTests(unittest.TestCase):
    """A device answering only ESPHome's update service that a run left on
    ESPHome is ESPHome in safe mode, on either family: waited out - an
    Espressif one, answering as the mover does, never sent the startup
    firmware; a Beken one, on LibreTiny's port, never taken for one on
    Sonoff's firmware."""

    def running(self, earlier, answers=("mover", "esphome"), by_address=False, other_device=(), kind=None):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        root = Path(directory.name)
        kept = []
        for index, (firmware, done) in enumerate(earlier):
            run = root / f"run{index}"
            run.mkdir()
            state = RunState.open(run)
            state.set_input("firmware", firmware)
            if kind:
                state.set_input("device_kind", kind)
            for step in done:
                state.mark(step, "done")
            kept.append(run)
        now = root / "now"
        now.mkdir()
        inputs = {"device_ip": "192.0.2.137", "device_mac": "12:34:56:ab:cd:ef"}
        ctx = SimpleNamespace(dir=now, state=SimpleNamespace(input=inputs.get),
                              web_password=None, esphome_login=None)
        answers = iter(answers)
        clock = iter(range(80000, 90000, 5))  # as time.monotonic() is: seconds since some moment
        macs = {run: "12:34:56:ab:cd:01" if index in other_device else "12:34:56:ab:cd:ef"
                for index, run in enumerate(kept)}
        self.slept = []
        with mock.patch.object(runs, "run_directories", return_value=kept), \
                mock.patch.object(records, "mac_of_run", side_effect=macs.get), \
                mock.patch.object(detect, "identify", side_effect=lambda *a, **k: next(answers)), \
                mock.patch.object(time, "monotonic", side_effect=lambda: next(clock)), \
                mock.patch.object(time, "sleep", side_effect=self.slept.append), \
                mock.patch.object(output, "say"):
            if by_address:
                with mock.patch.object(hostsys, "mac_of", return_value="12:34:56:AB:CD:EF"), \
                        mock.patch.object(source, "adopt_device"), \
                        mock.patch.object(espressif_source, "past_the_commit", side_effect=lambda ctx, running: running):
                    return source.find_current_firmware(ctx)
            return source.esphome_safe_mode(ctx, "esphome-update" if kind == S61 else "midway")

    def test_left_on_esphome_it_is_waited_out(self):
        converted = [("esphome", ["D5", "I1", "I2"])]
        self.assertEqual(self.running(converted, answers=("mover", "mover", "esphome")), "esphome")
        self.assertEqual(self.slept, [5, 5], "a pause between asks")
        # Run again at its address, as the network search finds it.
        self.assertEqual(self.running(converted, answers=("mover", "esphome"), by_address=True), "esphome")

    def test_otherwise_it_is_the_mover(self):
        self.assertEqual(self.running([]), "midway")
        # Stopped before ESPHome had confirmed itself: back on the mover, part way.
        self.assertEqual(self.running([("esphome", ["D5", "I1"])]), "midway")
        # Its last run took it on from ESPHome.
        self.assertEqual(self.running([("esphome", ["D5", "I1", "I2"]), ("tasmota", ["X1", "X2"])]), "midway")

    def test_a_run_that_wrote_nothing_does_not_hide_it(self):
        self.assertEqual(self.running([("esphome", ["D5", "I1", "I2"]), ("tasmota", [])]), "esphome")

    def test_only_this_devices_runs_count(self):
        self.assertEqual(self.running([("esphome", ["D5", "I1", "I2"])], other_device=(0,)), "midway")

    def test_one_that_never_comes_back_stops_the_run(self):
        with self.assertRaises(errors.Abort):
            self.running([("esphome", ["D5", "I1", "I2"])], answers=["mover"] * 1000)


    def test_a_beken_device_left_on_esphome_is_waited_out_too(self):
        # Its ESPHome answers on LibreTiny's port alone (detect.identify), and
        # its route ends at K2, not I2.
        converted = [("esphome", ["B4", "N2", "K2"])]
        self.assertEqual(self.running(converted, answers=("esphome-update", "esphome-update", "esphome"),
                                      kind=S61), "esphome")
        self.assertEqual(self.slept, [5, 5])
        self.assertEqual(self.running(converted, answers=("esphome-update", "esphome"), by_address=True, kind=S61),
                         "esphome")

    def test_a_beken_device_not_left_on_esphome_is_never_taken_for_sonoffs(self):
        # It was: nothing on port 80 or 3232, so a device on Sonoff's firmware.
        for earlier in ([], [("esphome", ["B4", "N2"])], [("openbeken", ["B2", "N3", "K1"])]):
            with self.subTest(earlier=earlier), self.assertRaises(errors.Abort) as stopped:
                self.running(earlier, answers=("esphome-update",), by_address=True, kind=S61)
            self.assertIn("only ESPHome's update service", str(stopped.exception))


class SilentDeviceCase(unittest.TestCase):
    """A device nothing answers at, and this computer's runs of it, whichever
    chip family's it is, with the network and the clock stood in for."""

    MAC, HOST = "12:34:56:ab:cd:ef", "192.0.2.137"
    OTHER = "12:34:56:ab:01:02"
    # For each family, a kind of it; a firmware it runs besides Sonoff's, the first step that writes on the way
    # back from it, the one that writes Sonoff's firmware and the last; the step that writes that firmware on the
    # way there from Sonoff's.
    FAMILIES = {"esp8266": (kinds.SONOFF_S20, "tasmota", "L2", "R1", "R2", "W1"),
                "espressif": (kinds.SONOFF_S60, "esphome", "X3", "R1", "R2", "I1"),
                "beken": (kinds.SONOFF_S61, "openbeken", "O2", "O2", "K3", "N3")}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.clock = 50000.0
        self.here = True   # the device answers a ping
        self.answers = []   # what each look at the network finds, in turn; nothing once past them
        self.sonoffs = False   # Sonoff's firmware answers there
        self.asked, self.events = [], []
        self.looks, self.answer, self.now = 0, 0, 0.0

        def sleep(seconds):
            self.clock += seconds

        def search(*_args, **_named):
            self.looks += 1
            return self.answers.pop(0) if self.answers else []

        @contextlib.contextmanager
        def working(text, wait=None):
            self.events.append(wait)
            yield

        def neighbours():
            return {self.HOST: self.MAC} if self.here else {}
        for patch in (mock.patch.object(records, "CAPTURES", self.root),
                      mock.patch.object(records, "DEVICES", self.root / "devices"),
                      mock.patch.object(output, "say"), mock.patch.object(output, "working", working),
                      mock.patch.object(output, "transient_begin"), mock.patch.object(output, "transient_end"),
                      mock.patch.object(prompts, "UNATTENDED", True),
                      mock.patch.object(prompts, "find_ssid", return_value=None),
                      mock.patch.object(prompts, "ask_choice", side_effect=lambda question, options: (
                          self.asked.append((question, options)), self.answer)[1]),
                      mock.patch.object(time, "sleep", side_effect=sleep),
                      mock.patch.object(time, "monotonic", side_effect=lambda: self.clock),
                      mock.patch.object(own_update.time, "time", side_effect=lambda: self.now + self.clock - 50000.0),
                      mock.patch.object(arrival, "own_time", side_effect=lambda: self.clock),
                      mock.patch.object(hostsys, "local_ip_towards", return_value="192.0.2.110"),
                      mock.patch.object(hostsys, "neighbour_table", side_effect=neighbours),
                      mock.patch.object(hostsys, "ping_ok", side_effect=lambda host: self.here),
                      mock.patch.object(detect, "converted_devices", side_effect=search),
                      mock.patch.object(unlock, "identify", return_value=None),
                      mock.patch.object(arrival, "sonoff_answers", side_effect=lambda ctx, host, sign_in=None: self.sonoffs),
                      mock.patch.object(source, "adopt_device")):
            patch.start()
            self.addCleanup(patch.stop)

    def run_of(self, kind, source_, firmware, done=(), begun=(), mac=MAC, **inputs):
        directory = self.root / "devices" / mac.replace(":", "-") / records.RUNS / f"run-{len(list(self.root.rglob('run-*')))}"
        state = RunState.open(directory)
        for key, value in {"device_kind": kind.key, "source": source_, "firmware": firmware, "device_ip": self.HOST,
                           "device_mac": mac, **inputs}.items():
            state.set_input(key, value)
        for step in done:
            state.mark(step, "done")
        for step in begun:
            state.mark(step, "attempted")
        order = 1000 + len(list(self.root.rglob("autoflash-state.json")))
        os.utime(directory / "autoflash-state.json", (order, order))   # the order they were made in
        self.now = datetime.datetime.fromisoformat(state.data["updated_utc"]).timestamp()
        return state

    def settle(self, given="sonoff", named=None, host=None):
        """How a run asked for `given` settles its route: what it runs, or the words it stopped with."""
        directory = self.root / "here"
        shutil.rmtree(directory, ignore_errors=True)   # a run of its own, each
        self.ctx = SimpleNamespace(dir=directory, state=RunState.open(directory), firmware_given=given,
                                   esphome_firmware=None, replace_own_build=False, web_password=None,
                                   esphome_login=None, device_mac_given=named)
        if host:
            self.ctx.state.set_input("device_ip", host)
        try:
            return routes.settle_route(self.ctx, defer=True)[1]
        except errors.Finished as said:
            return said
        except errors.Abort as said:
            return str(said)

    def left(self, family):
        """A run back to Sonoff's firmware stopped as it sent its first image."""
        kind, runs_, first, *_ = self.FAMILIES[family]
        return self.run_of(kind, runs_, "sonoff", begun=[first] if family != "beken" else [])


class SilentDeviceTests(SilentDeviceCase):
    """One this computer's last run of it left on another firmware than
    Sonoff's: never taken to run Sonoff's, waited for where that run left it
    blocked, and else said truly."""

    def test_stopped_on_its_way_back_it_is_never_said_to_run_sonoffs_firmware(self):
        # Seen in the emulator (tasmota>sonoff:L2:cancel-new): "The device
        # already runs Sonoff's own firmware: there is nothing to convert".
        for family in self.FAMILIES:
            with self.subTest(family=family):
                shutil.rmtree(self.root / "devices", ignore_errors=True)
                self.left(family)
                said = self.settle()
                self.assertRegex(said, f"MAC {self.MAC}, does not answer, and this computer's last run of it left it "
                                       "part way through a conversion to Sonoff. Nothing has been done.*switch it off and on")
                self.assertNotIn("already runs", said)
                self.assertNotIn("there is nothing to convert", said)   # the suites take it for converted by this
                self.assertEqual(failures.classify(said), "device-no-answer")

    def test_a_device_left_converted_is_not_either(self):
        for family, (kind, firmware, *_rest) in self.FAMILIES.items():
            with self.subTest(family=family):
                shutil.rmtree(self.root / "devices", ignore_errors=True)
                steps = [step for step, _, _ in routes.steps_for(firmware, "sonoff", routes.FAMILIES[family])]
                self.run_of(kind, "sonoff", firmware, done=steps)
                self.here = False   # switched off, say
                self.assertRegex(self.settle(), f"left it on {detect.NAMES[firmware]}\\. Nothing has been done")

    def test_once_sonoffs_firmware_may_be_there_it_is_looked_for_and_only_then_said(self):
        for family, (kind, firmware, first, writes, last, _) in self.FAMILIES.items():
            for answers in (True, False):
                with self.subTest(family=family, answers=answers):
                    shutil.rmtree(self.root / "devices", ignore_errors=True)
                    self.run_of(kind, firmware, "sonoff", done={first, writes}, begun=[last])
                    self.sonoffs, before = answers, self.clock
                    said = self.settle()
                    if answers:
                        self.assertIsInstance(said, routes.NothingToDo)
                        self.assertIn("already runs Sonoff's own firmware", str(said))
                    else:
                        self.assertRegex(said, "was not seen on Sonoff's firmware.*switch it off and on")
                        self.assertGreaterEqual(self.clock - before, arrival.SONOFF_WAIT)
                        self.assertEqual(failures.classify(said), "network-join")

    def test_what_this_run_saw_of_it_is_not_asked_again(self):
        # Seen: an installer a readout left restarted into Sonoff's firmware, "It is back on its Sonoff
        # firmware", then a stop, as "nothing on your network answers as a device this tool converted".
        from tools.autoflash.routes.espressif import installer
        for family, (kind, *_rest) in self.FAMILIES.items():
            for given in (False, True):   # found by the search, or at the address given
                with self.subTest(family=family, given=given):
                    shutil.rmtree(self.root / "devices", ignore_errors=True)
                    self.run_of(kind, None, None, **{readout.STATE_KEY: "sent"})
                    self.answers = [[detect.Found(self.HOST, "installer", self.MAC, "the installer")]]
                    with mock.patch.object(installer, "restart_into_sonoff", return_value=True), \
                            mock.patch.object(source, "installer_routes", return_value=mock.Mock(
                                record_on=lambda ctx, host: None)), \
                            mock.patch.object(hostsys, "mac_of", return_value=self.MAC), \
                            mock.patch.object(unlock, "identify", return_value="installer"):
                        said = self.settle(host=self.HOST if given else None)
                    self.assertIsInstance(said, routes.NothingToDo)
                    self.assertIn("already runs Sonoff's own firmware", str(said))

    def test_sonoffs_firmware_answering_at_the_address_given_is_enough(self):
        with mock.patch.object(hostsys, "mac_of", return_value=self.MAC), \
                mock.patch.object(unlock, "identify", return_value="sonoff"):
            self.assertIsInstance(self.settle(host=self.HOST), routes.NothingToDo)
        arrival.sonoff_answers.assert_not_called()

    def test_the_persons_own_word_is_enough(self):
        with mock.patch.object(prompts, "UNATTENDED", False):
            self.answers = [[detect.Found("192.0.2.99", "tasmota", self.OTHER, "tasmota-ABCDEF", "sonoff-s20")]]
            self.answer = 1
            self.assertIsInstance(self.settle(), routes.NothingToDo)

    def test_what_the_last_run_saw_of_it_is_taken_at_its_word(self):
        for family, (kind, firmware, *_rest) in self.FAMILIES.items():
            for what, seen, run in (
                    ("read out and back", True, dict(source_=None, firmware=None, **{readout.STATE_KEY: "read"})),
                    ("its reader sent", False, dict(source_=None, firmware=None, **{readout.STATE_KEY: "sent"})),
                    ("found on it, nothing written", True, dict(source_="sonoff", firmware=firmware, done=["A1"])),
                    ("sent the installer", False, dict(source_="sonoff", firmware=firmware, done=["A1"],
                                                       begun=["B2" if family != "espressif" else "C2"]))):
                with self.subTest(family=family, what=what):
                    shutil.rmtree(self.root / "devices", ignore_errors=True)
                    self.run_of(kind, **run)
                    self.here = False
                    said = self.settle()
                    if seen:
                        self.assertIsInstance(said, routes.NothingToDo)
                    else:
                        self.assertRegex(said, "^nothing on your network answers as")

    def test_a_run_that_saw_it_back_there_is_taken_at_its_word(self):
        for family, (kind, firmware, first, writes, last, _) in self.FAMILIES.items():
            with self.subTest(family=family):
                shutil.rmtree(self.root / "devices", ignore_errors=True)
                self.run_of(kind, firmware, "sonoff", done={first, writes, last})
                self.here = False
                self.assertIsInstance(self.settle(), routes.NothingToDo)

    def test_of_two_taken_back_in_turn_the_second_is_not_said_to_run_sonoffs_too(self):
        # Seen on another device alone, by the last run of all: the run, which names none, may be for this one.
        for family, (kind, firmware, first, writes, last, _) in self.FAMILIES.items():
            steps = [step for step, _, _ in routes.steps_for(firmware, "sonoff", routes.FAMILIES[family])]
            for what, run, said in (
                    ("converted", dict(source_="sonoff", firmware=firmware, done=steps), "does not answer.*left it on"),
                    ("part way", dict(source_=firmware, firmware="sonoff", begun=[first]), "does not answer.*part way"
                     if first != writes else "was not seen on Sonoff's firmware"),
                    ("going back", dict(source_=firmware, firmware="sonoff", done=[first, writes], begun=[last]),
                     "was not seen on Sonoff's firmware")):
                with self.subTest(family=family, what=what):
                    shutil.rmtree(self.root / "devices", ignore_errors=True)
                    self.sonoffs = False
                    self.run_of(kind, **run)
                    self.run_of(kind, firmware, "sonoff", done={first, writes, last}, mac=self.OTHER)
                    self.assertRegex(self.settle(), f"MAC {self.MAC}, {said}.*for another device, name that one with "
                                                    "--device-mac$")
                    # The other named, or this one seen on Sonoff's firmware now: said of a device seen there.
                    self.assertIsInstance(self.settle(named=self.OTHER), routes.NothingToDo)
                    self.sonoffs = True
                    self.assertIsInstance(self.settle(), routes.NothingToDo)

    def test_an_odd_record_is_passed_over(self):
        for family, (kind, firmware, *_rest) in self.FAMILIES.items():
            for what, run in (("a firmware not known", dict(source_="sonoff", firmware="another")),
                              ("on it already", dict(source_="another", firmware="another")),
                              ("no such route", dict(source_="sonoff", firmware="sonoff")),
                              ("a start not known", dict(source_="another", firmware="sonoff"))):
                for given in ("sonoff", firmware):
                    with self.subTest(family=family, what=what, given=given), \
                            mock.patch.object(source, "installer_on_its_network", return_value=None):
                        shutil.rmtree(self.root / "devices", ignore_errors=True)
                        self.left(family)
                        self.run_of(kind, begun=["C2", "B2"], **run)
                        self.settle(given=given)   # no error

    def test_with_no_run_of_it_here_none_seen_is_not_said_to_run_sonoffs(self):
        said = self.settle()
        self.assertRegex(said, "^nothing on your network answers as a device this tool converted.*--device-ip$")
        self.assertEqual(failures.classify(said), "device-not-found")

    def test_where_it_was_left_by_the_runs_of_each_family(self):
        for family, (kind, firmware, _first, writes, _last, installs) in self.FAMILIES.items():
            for what, state, off in (
                    ("sent the installer alone", self.run_of(kind, "sonoff", firmware, begun=[installs]), False),
                    ("the new firmware written", self.run_of(kind, "sonoff", firmware, done=[installs]), True),
                    ("nothing done yet, from it", self.run_of(kind, firmware, "sonoff"), True),
                    ("its firmware not chosen", self.run_of(kind, firmware, None), True),
                    ("Sonoff's being written", self.run_of(kind, firmware, "sonoff", begun=[writes]), False),
                    ("on the installer, Sonoff's not begun", self.run_of(kind, "installer", "sonoff"), False)):
                with self.subTest(family=family, what=what):
                    self.assertEqual(source.left_on(state) is not None, off)

    def test_one_an_earlier_release_finished_from_part_way_was_left_converted(self):
        for family, start, last in (("espressif", "midway", "I2"), ("beken", "interim", "K1")):
            kind, firmware, *_ = self.FAMILIES[family]
            with self.subTest(family=family):
                shutil.rmtree(self.root / "devices", ignore_errors=True)
                self.run_of(kind, start, firmware, done=[last])
                self.assertRegex(self.settle(), f"left it on {detect.NAMES[firmware]}\\. Nothing has been done")
                self.assertEqual(self.settle(given=firmware), "sonoff")   # for a device on Sonoff's: this one is done

    def blocked(self, kept="http://192.0.2.9/mine.bin.gz"):
        return self.run_of(kinds.SONOFF_S20, "tasmota", "sonoff", begun=["L2"],
                           **{own_update.KEPT_URL: kept})

    def test_one_left_blocked_is_waited_for_and_found(self):
        self.blocked(kept="")   # its update address empty, as a build's own may be
        tasmota = detect.Found(self.HOST, "tasmota", self.MAC, "tasmota-ABCDEF", "sonoff-s20")
        self.answers = [[]] * 40 + [[tasmota]]
        self.settle(given=None)
        self.assertEqual(source.adopt_device.call_args.args[1], tasmota)
        self.assertGreater(self.clock - 50000.0, source.RESTART_GRACE)
        self.assertIn("blocked-device", self.events)

    def test_the_wait_ends(self):
        self.blocked()
        self.assertIn("does not answer", self.settle())
        waited = self.clock - 50000.0
        self.assertGreater(waited, own_update.BLOCKED_WITHIN - 30)
        self.assertLess(waited, own_update.BLOCKED_WITHIN + 60)
        self.assertLess(self.looks, own_update.BLOCKED_WITHIN / 5)   # few: one asked too often crashed
        # Counted from when that run stopped: begun long after, it is not waited for.
        self.now += 2 * own_update.BLOCKED_WITHIN
        self.clock, self.events = 50000.0, []
        self.settle()
        self.assertNotIn("blocked-device", self.events)

    def test_one_gone_from_the_network_is_not_waited_for_as_long(self):
        self.blocked()
        self.here = False
        self.assertIn("does not answer", self.settle())
        self.assertLess(self.clock - 50000.0, 3 * source.RESTART_GRACE)

    def test_one_not_left_blocked_is_waited_for_no_longer_than_a_restart(self):
        for family in self.FAMILIES:
            with self.subTest(family=family):
                shutil.rmtree(self.root / "devices", ignore_errors=True)
                self.left(family)
                self.clock, self.events = 50000.0, []
                self.settle()
                self.assertNotIn("blocked-device", self.events)
                self.assertLess(self.clock - 50000.0, source.RESTART_GRACE + 10)

    def test_a_neighbours_locked_tasmota_does_not_end_the_wait(self):
        self.blocked()
        neighbour = detect.Found("192.0.2.99", "locked", self.OTHER)
        self.answers = [[neighbour]] * 200
        self.settle()
        self.assertGreater(self.clock - 50000.0, own_update.BLOCKED_WITHIN - 30)

    def test_done_with_a_run_for_another_goes_on(self):
        self.left("esp8266")
        self.here = False
        self.assertRegex(self.settle(given="tasmota", named=self.MAC), "does not answer")   # named, it is that one
        self.here = True
        kind, firmware, *_ = self.FAMILIES["esp8266"]
        self.run_of(kind, "sonoff", firmware, done=[step for step, _, _ in routes.steps_for(
            firmware, "sonoff", routes.FAMILIES["esp8266"])])
        arrival.sonoff_answers.reset_mock()
        self.assertEqual(self.settle(given="tasmota"), "sonoff")
        arrival.sonoff_answers.assert_not_called()   # which may ask for eWeLink's sign-in

    def test_someone_there_is_asked_which_device_it_is_for(self):
        self.left("esp8266")
        with mock.patch.object(prompts, "UNATTENDED", False):
            self.answer = 1
            self.assertEqual(self.settle(given="tasmota"), "sonoff")
            (question, options), = self.asked
            self.assertEqual(question, source.CHOOSE)
            self.assertIn(self.MAC, options[0])
            self.assertIn("does not answer", options[0])
            self.answer = 0
            self.assertIn("does not answer", self.settle(given="tasmota"))

    def test_put_back_by_other_means_sonoffs_firmware_seen_there_is_believed(self):
        self.left("esp8266")
        self.sonoffs = True
        self.assertIn("already runs Sonoff's own firmware", str(self.settle()))
        self.assertTrue(self.ctx.seen_on_sonoff)
        arrival.sonoff_answers.assert_called_once()   # what refuse_silent saw is not asked again
        self.assertEqual(self.settle(given="tasmota", named=self.MAC), "sonoff")

    def test_given_by_its_address_the_same(self):
        self.blocked()
        with mock.patch.object(hostsys, "mac_of", return_value=self.MAC), \
                mock.patch.object(detect, "answers_as_tasmota", return_value=False), \
                mock.patch.object(detect, "identify", return_value=None):
            for given in ("sonoff", "tasmota"):
                self.clock, self.events = 50000.0, []
                with mock.patch.object(RunState, "input", autospec=True, side_effect=(
                        lambda state, key, default=None: self.HOST if key == "device_ip"
                        else state.data["inputs"].get(key, default))):
                    self.assertRegex(self.settle(given=given), "does not answer, and this computer's last run")
                self.assertIn("blocked-device", self.events)

    OTHERS = detect.Found("192.0.2.99", "tasmota", SilentDeviceCase.OTHER, "tasmota-123456", "sonoff-s20")

    def test_another_converted_device_is_not_taken_in_its_stead(self):
        for family, (kind, firmware, first, writes, *_rest) in self.FAMILIES.items():
            for given in ("sonoff", "esphome"):
                for begun in (first, writes):   # Sonoff's firmware perhaps written, too
                    with self.subTest(family=family, given=given, begun=begun):
                        shutil.rmtree(self.root / "devices", ignore_errors=True)
                        self.run_of(kind, firmware, "sonoff", begun=[begun])
                        self.answers = [[self.OTHERS]]
                        source.adopt_device.reset_mock()
                        said = self.settle(given=given)
                        self.assertRegex(said, f"MAC {self.MAC}, does not answer, .*part way through a conversion "
                                               f"to Sonoff.*--device-ip.*--device-mac {self.MAC}$")
                        self.assertEqual(failures.classify(said), "device-no-answer")
                        source.adopt_device.assert_not_called()

    def test_attended_the_silent_one_is_in_the_question(self):
        self.left("esp8266")
        with mock.patch.object(prompts, "UNATTENDED", False):
            for self.answer, said in ((0, None), (1, "does not answer.*back on your Wi-Fi$"), (2, None)):
                with self.subTest(self.answer):
                    self.asked.clear()
                    self.answers = [[self.OTHERS]]
                    source.adopt_device.reset_mock()
                    found = self.settle(given="tasmota")
                    (_, options), = self.asked
                    self.assertEqual(len(options), 3)
                    self.assertRegex(options[1], f"MAC {self.MAC}, does not answer.*part way")
                    self.assertEqual(source.adopt_device.called, self.answer == 0)
                    if said:
                        self.assertRegex(found, said)
                    if self.answer == 2:
                        self.assertEqual(found, "sonoff")

    def choose_the_silent_one(self, given, answers=()):
        """How a run goes on once the silent one is chosen, `answers` then found."""
        self.asked.clear()
        self.answers = [[self.OTHERS], *answers]
        source.adopt_device.reset_mock()
        self.answer = 1
        with mock.patch.object(prompts, "UNATTENDED", False):
            return self.settle(given=given)

    def test_chosen_restarting_or_blocked_it_is_waited_for(self):
        itself = detect.Found(self.HOST, "tasmota", self.MAC, "tasmota-ABCDEF", "sonoff-s20")
        for what, left, looks in (("restarting", lambda: self.left("esp8266"), 3), ("blocked", self.blocked, 40)):
            with self.subTest(what):
                shutil.rmtree(self.root / "devices", ignore_errors=True)
                left()
                self.clock, self.events[:] = 50000.0, []
                answers = iter((1, 0))   # the silent one; then it, found
                with mock.patch.object(prompts, "ask_choice", side_effect=lambda *_: next(answers)):
                    self.choose_the_silent_one("tasmota", [[self.OTHERS]] * looks + [[self.OTHERS, itself]])
                self.assertEqual(source.adopt_device.call_args.args[1], itself)
                self.assertEqual("blocked-device" in self.events, what == "blocked")

    def test_chosen_up_on_its_own_network_it_is_the_installers_route(self):
        for family, (kind, firmware, *_rest) in self.FAMILIES.items():
            with self.subTest(family=family), mock.patch.object(runs, "file_device"), \
                    mock.patch.object(prompts, "find_ssid", side_effect=lambda wanted, *_: wanted[0]):
                shutil.rmtree(self.root / "devices", ignore_errors=True)
                self.run_of(kind, "installer", firmware, begun=[self.FAMILIES[family][5]])
                self.assertEqual(self.choose_the_silent_one(None), "installer")
                self.assertEqual(self.ctx.state.input("device_mac"), self.MAC)

    def test_chosen_on_sonoffs_firmware_with_lan_control_off(self):
        for family, (kind, firmware, first, writes, last, _) in self.FAMILIES.items():
            with self.subTest(family=family):
                shutil.rmtree(self.root / "devices", ignore_errors=True)
                self.run_of(kind, "sonoff", firmware, done=["A1"], begun=["C2" if family == "espressif" else "B2"])
                self.assertEqual(self.choose_the_silent_one(firmware), "sonoff")
                self.assertEqual(source.named_mac(self.ctx), self.MAC)   # which eWeLink is then asked for
                self.run_of(kind, firmware, "sonoff", done={first, writes}, begun=[last])
                self.sonoffs = True
                self.assertIsInstance(self.choose_the_silent_one("sonoff"), routes.NothingToDo)
                self.sonoffs = False

    def test_one_put_back_by_a_restart_alone_stops_no_later_run(self):
        # From ESPHome, where Sonoff's could not be put together (espressif/sonoff.py): a run with no steps left.
        put_back = {"came_from": "esphome", "why": "made-up", "by": "restart"}
        for unattended in (True, False):
            for found in (self.OTHERS, detect.Found(self.HOST, "esphome", self.MAC, "made-up", "sonoff-s60")):
                with self.subTest(unattended=unattended, found=found.mac), \
                        mock.patch.object(prompts, "UNATTENDED", unattended):
                    shutil.rmtree(self.root / "devices", ignore_errors=True)
                    self.run_of(kinds.SONOFF_S60, "esphome", "esphome", done=["X3"], put_back=put_back)
                    self.answers, self.answer = [[found]], 0
                    source.adopt_device.reset_mock()
                    self.asked.clear()
                    self.settle(given="sonoff")
                    self.assertEqual(source.last_run(self.ctx, self.MAC), "conversion")   # no steps left, not finished
                    self.ctx.state.set_input("device_mac", self.MAC)
                    self.assertFalse(source.left_on_esphome(self.ctx))   # nor left on ESPHome
                    self.assertEqual(source.adopt_device.call_args.args[1], found)
                    self.assertEqual([len(options) for _, options in self.asked], [] if unattended else [2])

    def test_no_saved_run_of_any_route_stops_a_later_one_with_an_error(self):
        for (family, module), source_, firmware in itertools.product(
                routes.FAMILIES.items(), [None, "another", *detect.NAMES], [None, "another", *routes.FIRMWARES]):
            shutil.rmtree(self.root / "devices", ignore_errors=True)
            self.run_of(self.FAMILIES[family][0], source_, firmware, begun=sorted(module.DESTRUCTIVE_STEPS)[:1])
            for unattended, found in ((True, [self.OTHERS]), (False, [])):
                with self.subTest(family=family, source=source_, firmware=firmware, found=bool(found)), \
                        mock.patch.object(source, "installer_on_its_network", return_value=None), \
                        mock.patch.object(prompts, "UNATTENDED", unattended):
                    self.answers = [found]
                    self.settle(given="sonoff")   # no error

    def test_left_part_way_by_an_earlier_run_than_the_last_of_all(self):
        kind, firmware, *_ = self.FAMILIES["esp8266"]
        for what, run in (("a readout", dict(source_=None, firmware=None, **{readout.STATE_KEY: "read"})),
                          ("found on Sonoff's", dict(source_="sonoff", firmware=firmware, done=["A1"]))):
            for self.here in (True, False):   # off the network, given away say, it stops none
                with self.subTest(what, here=self.here):
                    shutil.rmtree(self.root / "devices", ignore_errors=True)
                    self.left("esp8266")
                    self.run_of(kind, mac=self.OTHER, **run)
                    self.answers = [[self.OTHERS]]
                    source.adopt_device.reset_mock()
                    said = self.settle(given="sonoff")
                    self.assertEqual(source.adopt_device.called, not self.here)
                    if self.here:
                        self.assertRegex(said, f"MAC {self.MAC}, does not answer.*--device-mac {self.MAC}$")

    def test_one_wanting_its_web_password_is_not_silent_nor_another_taken_for_it(self):
        self.left("esp8266")
        locked = detect.Found(self.HOST, "locked", self.MAC)
        refused = errors.Locked(errors.TASMOTA_WEB_PASSWORD, self.HOST)
        with mock.patch.object(unlock, "refusal", return_value=refused):
            self.answers = [[self.OTHERS, locked]]
            said = self.settle(given="sonoff")
            self.assertRegex(said, f"web password.*no other device.*--device-ip.*--device-mac {self.MAC}$")
            self.assertEqual(failures.classify(said), failures.classify(str(refused)))
            source.adopt_device.assert_not_called()
            # Not left part way, it is left out, as before.
            self.run_of(kinds.SONOFF_S20, None, None, **{readout.STATE_KEY: "read"})
            self.answers = [[self.OTHERS, locked]]
            with mock.patch.object(output, "tell"):
                self.settle(given=None)
            source.adopt_device.assert_called_once()
        self.left("esp8266")
        with mock.patch.object(prompts, "UNATTENDED", False), \
                mock.patch.object(unlock, "unlocked", side_effect=lambda ctx, found: found):
            self.answers, self.answer = [[self.OTHERS, locked]], 0
            self.settle(given=None)
        (_, options), = self.asked
        self.assertEqual(len(options), 3)   # once, as it was found

    def test_one_found_without_its_mac_is_known_by_its_address(self):
        self.left("esp8266")
        itself = detect.Found(self.HOST, "tasmota", None, "tasmota-ABCDEF", "sonoff-s20")
        with mock.patch.object(hostsys, "mac_of", side_effect={self.HOST: self.MAC.upper()}.get):
            self.answers = [[itself]]
            self.settle(given=None)
        self.assertEqual(source.adopt_device.call_args.args[1], itself)

    def test_back_since_the_search_it_is_searched_for_again_not_said_to_be_silent(self):
        self.left("esp8266")
        itself = detect.Found(self.HOST, "tasmota", self.MAC, "tasmota-ABCDEF", "sonoff-s20")
        with mock.patch.object(prompts, "UNATTENDED", False), \
                mock.patch.object(unlock, "identify", return_value="tasmota"):
            self.answers, self.answer = [[self.OTHERS], [self.OTHERS, itself]], 1
            self.settle(given=None)
        (_, options), = self.asked
        self.assertEqual(len(options), 3)
        self.assertNotIn("does not answer", "".join(options))
        self.assertEqual(source.adopt_device.call_args.args[1], itself)

    def test_with_none_left_part_way_another_is_taken_as_before(self):
        kind, firmware, first, *_ = self.FAMILIES["esp8266"]
        done = [step for step, _, _ in routes.steps_for(firmware, "sonoff", routes.FAMILIES["esp8266"])]
        for what, run in (("none", None), ("done", dict(source_="sonoff", firmware=firmware, done=done)),
                          ("nothing written", dict(source_=firmware, firmware="sonoff")),
                          ("read out since", dict(source_=None, firmware=None, **{readout.STATE_KEY: "read"}))):
            with self.subTest(what):
                shutil.rmtree(self.root / "devices", ignore_errors=True)
                if run:
                    self.left("esp8266") if "read" in what else None
                    self.run_of(kind, **run)
                self.answers = [[self.OTHERS]]
                source.adopt_device.reset_mock()
                self.settle(given=None)
                self.assertEqual(source.adopt_device.call_args.args[1], self.OTHERS)
        # Nor where it answers itself, on Sonoff's firmware put back by other means too, or the run names another.
        shutil.rmtree(self.root / "devices", ignore_errors=True)
        self.left("esp8266")
        for what, named, answers in (("sonoff", None, "sonoff"), ("named", self.OTHER, None)):
            with self.subTest(what), mock.patch.object(unlock, "identify", return_value=answers):
                self.answers = [[self.OTHERS]]
                source.adopt_device.reset_mock()
                self.settle(given=None, named=named)
                self.assertEqual(source.adopt_device.call_args.args[1], self.OTHERS)

    def test_a_readout_since_says_nothing_of_it(self):
        self.left("esp8266")
        self.run_of(kinds.SONOFF_S20, None, None, **{readout.STATE_KEY: "read"})
        self.assertIsNone(source.last_word(SimpleNamespace(dir=self.root / "here")))

    def test_a_run_that_got_nowhere_is_passed_over(self):
        self.left("esp8266")
        self.run_of(kinds.SONOFF_S20, "sonoff", "tasmota")   # taken for Sonoff's, and stopped before eWeLink said
        self.assertIn("does not answer", self.settle())

class SignInAskedLastTests(SilentDeviceCase):
    """What is known of a silent device is said before eWeLink is signed in
    to for it, and with nobody there and no sign-in to use, eWeLink is not
    asked: the run was stopped for the password it wanted, the reason lost."""

    real_sonoff_answers = staticmethod(arrival.sonoff_answers)

    def setUp(self):
        super().setUp()
        self.order = []   # what was said, asked and signed in to, as it came
        self.unasked, self.held, self.takes, self.refused = False, None, 0.0, False
        for patch in (mock.patch.object(arrival, "sonoff_answers", side_effect=lambda ctx, host, sign_in=None: (
                          self.real_sonoff_answers(self.dress(ctx), host, sign_in))),
                      mock.patch.object(hostsys, "mac_of", return_value=self.MAC),
                      mock.patch.object(arrival.ewelink_relay, "answers", side_effect=lambda **_: self.sonoffs),
                      mock.patch.object(output, "tell", side_effect=lambda text: self.order.append(("told", text)))):
            patch.start()
            self.addCleanup(patch.stop)
        ask = prompts.ask_choice.side_effect
        prompts.ask_choice.side_effect = lambda question, options: (self.order.append(("asked", question)),
                                                                    ask(question, options))[1]

    def dress(self, ctx):
        """`ctx`, able to sign in to eWeLink."""
        def devices():
            if self.held is None:
                self.order.append(("signed in", None))
                self.clock += self.takes
                if self.refused:
                    raise prompts.NoOneToAnswer("made-up: the password")
                self.held = "a session"
            return [{"deviceid": "1000abcdef", "online": self.sonoffs, "params": {"staMac": self.MAC}}]
        ctx.ewelink = SimpleNamespace(held=self.held)
        ctx.account_devices, ctx.signs_in_unasked = devices, lambda: self.unasked
        return ctx

    def going_back(self):
        kind, firmware, first, writes, last, _ = self.FAMILIES["esp8266"]
        self.run_of(kind, firmware, "sonoff", done={first, writes}, begun=[last])

    def test_unattended_with_no_sign_in_the_true_reason_is_the_stop(self):
        self.left("esp8266")
        for given in ("sonoff", "tasmota"):
            self.assertRegex(self.settle(given=given), "does not answer, and this computer's last run")
        self.going_back()
        self.assertRegex(self.settle(), "was not seen on Sonoff's firmware")
        self.assertEqual(self.order, [])

    def test_unattended_a_password_eWeLink_refuses_does_not_hide_it(self):
        self.left("esp8266")
        self.unasked = self.refused = True
        self.assertRegex(self.settle(), "does not answer, and this computer's last run")
        self.assertEqual([what for what, _ in self.order], ["told", "signed in"])

    def test_unattended_a_refused_sign_in_is_tried_once_for_all_the_devices(self):
        for mac in (self.OTHER, self.MAC):
            self.run_of(kinds.SONOFF_S20, "tasmota", "sonoff", begun=["L2"], mac=mac)
        self.unasked = self.refused = True
        with mock.patch.object(hostsys, "neighbour_table", return_value={self.HOST: self.MAC, "192.0.2.99": self.OTHER}):
            self.assertIn("does not answer", self.settle(given="tasmota"))
        self.assertEqual([what for what, _ in self.order], ["told", "signed in"])

    def test_it_is_said_first_attended_or_not(self):
        for unattended in (True, False):
            for left, known in ((lambda: self.left("esp8266"), "does not answer, and this computer's last run"),
                                (self.going_back, "was not seen on Sonoff's firmware")):
                with self.subTest(unattended=unattended, known=known), \
                        mock.patch.object(prompts, "UNATTENDED", unattended):
                    shutil.rmtree(self.root / "devices", ignore_errors=True)
                    left()
                    self.held, self.unasked, self.sonoffs = None, unattended, True
                    self.order.clear()
                    self.assertIsInstance(self.settle(), routes.NothingToDo)
                    (first, text), (then, _) = self.order   # signed in to once
                    self.assertEqual((first, then), ("told", "signed in"))
                    self.assertIn(known, text)

    def test_unattended_one_eWeLink_says_is_on_sonoffs_firmware_stops_no_run(self):
        # Its LAN Control off: whether another device answers or none does, a sign-in given says it is not part way.
        for others in ([], [SilentDeviceTests.OTHERS]):
            for self.sonoffs in (True, False):
                with self.subTest(others=len(others), sonoffs=self.sonoffs):
                    shutil.rmtree(self.root / "devices", ignore_errors=True)
                    self.left("esp8266")
                    self.held, self.unasked, self.order[:] = None, True, []
                    self.answers = [others] * 20
                    source.adopt_device.reset_mock()
                    said = self.settle(given="tasmota")
                    self.assertEqual([what for what, _ in self.order], ["told", "signed in"])
                    self.assertEqual(source.adopt_device.called, bool(others) and self.sonoffs)
                    if not self.sonoffs:
                        self.assertIn("does not answer", said)

    def test_attended_which_device_it_is_for_is_asked_before_the_sign_in(self):
        self.left("esp8266")
        with mock.patch.object(prompts, "UNATTENDED", False):
            self.answer = 1
            self.assertEqual(self.settle(given="tasmota"), "sonoff")
            self.assertEqual(self.order, [("asked", source.CHOOSE)])
            self.answer, self.order[:] = 0, []
            self.assertIn("does not answer", self.settle(given="tasmota"))
            self.assertEqual([what for what, _ in self.order], ["asked", "told", "signed in"])

    def test_the_time_a_sign_in_takes_is_not_the_devices(self):
        self.going_back()
        self.takes = 2 * arrival.SONOFF_WAIT
        with mock.patch.object(prompts, "UNATTENDED", False):
            before = self.clock
            self.assertRegex(self.settle(), "was not seen on Sonoff's firmware")
        self.assertGreaterEqual(self.clock - before, self.takes + arrival.SONOFF_WAIT)


class Taken(BaseException):
    """The device `mac` found on the network, taken for the run (adopt_device)."""


class WhichDeviceIsTakenTests(SilentDeviceCase):
    """From a run's start to the device it takes - on the network, or by its
    eWeLink account (A1) - for each person who may start one, and on to the
    same device tried again (cli.same_device) and the next (cli.next_device)."""

    # Its MAC ends as MAC's does, so its installer's own network has the same name.
    TWIN = "12:34:56:00:cd:ef"
    THIRD = "12:34:56:ab:03:04"
    ITSELF = detect.Found("192.0.2.137", "tasmota", SilentDeviceCase.MAC, "tasmota-ABCDEF", "sonoff-s20")
    LOCKED = detect.Found("192.0.2.137", "locked", SilentDeviceCase.MAC)
    OTHERS = SilentDeviceTests.OTHERS
    THIRDS = detect.Found("192.0.2.98", "tasmota", THIRD, "tasmota-0304", "sonoff-s20")
    ON_SONOFFS, SILENT, WHAT_NOW = "A device still on Sonoff", "does not answer, and", "eWeLink account"

    def setUp(self):
        super().setUp()
        self.addCleanup(routes.apply_target, "tasmota", "sonoff")
        self.network = {self.HOST: self.MAC, "192.0.2.99": self.OTHER, "192.0.2.98": self.THIRD}
        self.accounts = [[self.THIRD]]   # the devices of the account signed in to, and of those turned to after

        def taken(ctx, found):
            raise Taken(found.mac)

        def answered(question, options, **_named):
            self.asked.append((question, options))
            if prompts.UNATTENDED or not self.picks:
                raise prompts.NoOneToAnswer(question)
            return next(index for index, option in enumerate(options) if self.picks[0] in option and self.picks.pop(0))

        def sighted(devices):
            return [ewelink_account.Sighting(device, f"192.0.2.{device.mac[-2:]}") for device in devices]
        for patch in (mock.patch.object(source, "adopt_device", side_effect=taken),
                      mock.patch.object(prompts, "ask_choice", side_effect=answered),
                      mock.patch.object(prompts, "section", self.said), mock.patch.object(output, "tell"),
                      mock.patch.object(hostsys, "neighbour_table", side_effect=lambda: self.network),
                      mock.patch.object(hostsys, "ping_ok", side_effect=lambda host: host in self.network),
                      mock.patch.object(hostsys, "mac_of", side_effect=lambda host: self.network.get(host)),
                      mock.patch.object(hostsys, "sweep", side_effect=lambda near: self.network),
                      mock.patch.object(ewelink_account, "sight_devices", side_effect=sighted),
                      mock.patch.object(detect, "answers_as_tasmota", return_value=False),
                      mock.patch.object(runs, "file_device"), mock.patch.object(runs, "remember_current"),
                      mock.patch.object(runs, "read_current", return_value=None),
                      mock.patch.object(cli, "RUN_CHOICE", []),
                      mock.patch.object(credentials, "get", return_value=None),
                      mock.patch.object(credentials, "web_password", return_value=None),
                      mock.patch.object(unlock, "unlocked", side_effect=lambda ctx, found: self.ITSELF),
                      mock.patch.object(context.Context, "email", return_value="owner@example.com"),
                      mock.patch.object(context.Context, "forget_account", side_effect=lambda: self.accounts.pop(0)),
                      mock.patch.object(context.Context, "account_devices", side_effect=lambda: [
                          {"deviceid": "1000abcdef", "name": mac, "productModel": "S60TPG", "online": True,
                           "params": {"staMac": mac}} for mac in self.accounts[0]])):
            patch.start()
            self.addCleanup(patch.stop)

    said = mock.Mock()

    def args(self, given="tasmota", named=None, host=None):
        return SimpleNamespace(run="devices/unidentified/runs/here", command="run", new=True, device_ip=host,
                               device_mac=named, firmware=given, manifest=bundle.DEFAULT_MANIFEST, dry_run=False,
                               email=None, web_user=None, web_password=None, esphome_ota_password=None,
                               esphome_web_user=None, esphome_web_password=None, esphome_api_key=None)

    def takes(self, ctx, picks=(), looks=()):
        """The MAC of the device the run takes, or the words it stops with; `picks` the answers given, by their words."""
        self.ctx, self.picks, self.answers = ctx, list(picks), [list(look) for look in looks]
        self.asked.clear()
        self.said.reset_mock()
        try:
            routes.hold_to_its_device(ctx)
            if routes.settle_route(ctx, defer=True)[1] == "sonoff":
                ewelink_account.step_pair(ctx)
            return ctx.state.input("device_mac")
        except Taken as found:
            return found.args[0]
        except prompts.NoOneToAnswer:
            return f"asked: {self.asked[-1][0]}"
        except errors.Abort as stopped:
            return str(stopped)

    def start(self, picks=(), looks=(), unattended=False, **given):
        """`takes`, of a run begun anew."""
        shutil.rmtree(self.root / "devices" / "unidentified", ignore_errors=True)
        prompts.UNATTENDED = unattended   # the patch of SilentDeviceCase puts it back
        self.given = self.args(**given)
        return self.takes(context.Context(self.given), picks, looks)

    def part_way(self, mac=SilentDeviceCase.MAC):
        self.run_of(kinds.SONOFF_S20, "tasmota", "sonoff", begun=["L2"], mac=mac)

    def on_sonoffs(self):
        """Sent the installer, perhaps in vain: on Sonoff's firmware still, its LAN Control off."""
        self.run_of(kinds.SONOFF_S60, "sonoff", "tasmota", done=["A1"], begun=["C2"])

    def done(self, *macs):
        for mac in macs:
            self.run_of(kinds.SONOFF_S20, "sonoff", "tasmota", mac=mac, done=[
                step for step, _, _ in routes.steps_for("tasmota", "sonoff", routes.FAMILIES["esp8266"])])

    def test_the_device_each_person_means_is_the_one_taken(self):
        itself, others, thirds, locked = self.ITSELF, self.OTHERS, self.THIRDS, self.LOCKED
        two = lambda: (self.part_way(self.OTHER), self.part_way())   # noqa: E731
        off = lambda: (self.done(self.MAC), self.network.pop(self.HOST))   # noqa: E731
        gone = lambda: (self.part_way(), self.network.pop(self.HOST))   # noqa: E731
        again = [[others]] * 3   # what answers before the one restarting does
        # Who; what their runs were; what each look at the network finds; what they pick, None unattended; how
        # the run is begun; the device taken, or the words of the stop; the questions they are asked.
        for who, left, looks, picks, given, taken, asked in (
                ("the first time", lambda: None, [], [], {}, self.THIRD, 0),
                ("the first time, unattended", lambda: None, [], None, {}, self.THIRD, 0),
                ("the first time, named", lambda: None, [], [], {"named": self.THIRD}, self.THIRD, 0),
                ("one converted, on", lambda: self.done(self.OTHER), [[others]], ["0.2.99"], {}, self.OTHER, 1),
                ("one converted, on, for a new one", lambda: self.done(self.OTHER), [[others]], [self.ON_SONOFFS], {},
                 self.THIRD, 1),
                ("one converted, on, unattended", lambda: self.done(self.OTHER), [[others]], None, {}, self.OTHER, 0),
                ("one converted, on, named", lambda: self.done(self.OTHER), [[others]], [], {"named": self.OTHER},
                 self.OTHER, 0),
                ("one converted, off", off, [], [], {}, self.THIRD, 0),
                ("one converted, off, taken back", off, [], [], {"given": "sonoff"}, f"{self.SILENT}.*--device-mac$", 0),
                ("several converted", lambda: self.done(self.OTHER, self.THIRD, self.MAC), [[others, thirds]],
                 ["0.2.98"], {}, self.THIRD, 1),
                ("several converted, unattended", lambda: self.done(self.OTHER, self.THIRD, self.MAC),
                 [[others, thirds]], None, {}, f"asked: {source.CHOOSE}", 1),
                ("several converted, one on, unattended", lambda: self.done(self.OTHER, self.THIRD, self.MAC),
                 [[others]], None, {}, self.OTHER, 0),
                ("part way, silent", self.part_way, [[others]], [self.SILENT], {}, f"{self.SILENT}.*back on your Wi-Fi$", 1),
                ("part way, silent, unattended", self.part_way, [[others]], None, {},
                 f"{self.SILENT}.*--device-mac {self.MAC}$", 0),
                ("part way, silent, named", self.part_way, [[others]], None, {"named": self.MAC},
                 f"{self.SILENT}.*back on your Wi-Fi$", 0),
                ("part way, restarting", self.part_way, [*again, [others, itself]], [self.SILENT], {}, self.MAC, 1),
                ("part way, restarting, named", self.part_way, [*again, [others, itself]], [], {"named": self.MAC},
                 self.MAC, 0),
                ("part way, a password", self.part_way, [[others, locked]], ["0.2.137"], {}, self.MAC, 1),
                ("part way, a password, named", self.part_way, [[others, locked]] * 20, [], {"named": self.MAC}, self.MAC, 0),
                ("part way, a password, unattended", self.part_way, [[others, locked]], None, {}, "web password", 0),
                ("on Sonoff's, LAN Control off", self.on_sonoffs, [[others]], [self.SILENT], {}, self.MAC, 1),
                ("the same, unattended", self.on_sonoffs, [[others]], None, {}, f"{self.SILENT}.*{self.MAC}$", 0),
                ("the same, named", self.on_sonoffs, [[others]], None, {"named": self.MAC}, self.MAC, 0),
                ("two part way, a third on", two, [[thirds], [others]], [self.OTHER], {}, self.OTHER, 1),
                ("two part way", two, [[]] * 10 + [[others]], [self.OTHER], {}, self.OTHER, 1),
                ("two part way, the last", two, [], [self.MAC], {}, f"MAC {self.MAC}, {self.SILENT}", 1),
                ("two part way, for a new one", two, [], [self.ON_SONOFFS], {}, self.THIRD, 1),
                ("two part way, unattended", two, [], None, {}, f"MAC {self.MAC}, {self.SILENT}", 0),
                ("two part way, one named", two, [[thirds, others]], None, {"named": self.OTHER}, self.OTHER, 0),
                ("given away, unattended", gone, [[others]], None, {}, f"{self.SILENT}.*--device-mac {self.MAC}$", 0),
                ("given away, another's address given", gone, [], None, {"host": "192.0.2.98"}, self.THIRD, 0),
                ("given away, another run since, unattended", lambda: (gone(), self.done(self.OTHER)), [[others]], None,
                 {}, self.OTHER, 0),
                ("a newer release's run since, unattended", lambda: (self.part_way(), self.run_of(
                    kinds.SONOFF_S20, "sonoff", "another")), [[others]], None, {}, f"{self.SILENT}.*{self.MAC}$", 0),
                ("read out alone, unattended", lambda: self.run_of(kinds.SONOFF_S20, None, None, **{
                    readout.STATE_KEY: "sent"}), [[others]], None, {}, self.OTHER, 0),
                ("finished by an earlier release, unattended", lambda: self.run_of(
                    kinds.SONOFF_S60, "midway", "tasmota", done=["C2", "H1"]), [[others]], None, {}, self.OTHER, 0),
                ("found part way since, nothing written, unattended", lambda: (self.part_way(), self.run_of(
                    kinds.SONOFF_S20, "installer", None)), [[others]], None, {},
                 f"left it part way through a conversion\\. .*--device-mac {self.MAC}$", 0)):
            with self.subTest(who):
                shutil.rmtree(self.root / "devices", ignore_errors=True)
                network = dict(self.network)
                self.accounts = [[self.THIRD] if "LAN" not in who and "the same" not in who else [self.THIRD, self.MAC]]
                left()
                (self.assertEqual if records.MAC_RE.match(taken) else self.assertRegex)(
                    self.start(picks or (), looks, unattended=picks is None, **given), taken)
                self.assertEqual(len(self.asked), asked)
                self.network.update(network)

    def test_one_left_part_way_is_never_passed_over_whether_another_answers_or_none(self):
        # Seen: where nothing answered, the last run alone was looked at, and one on Sonoff's firmware converted.
        def found_so():
            self.on_sonoffs()
            self.run_of(kinds.SONOFF_S60, "installer", None)

        def off(left):
            left()
            self.network.pop(self.HOST)
        # Whether it counts, and how its runs, and the others', left it.
        for who, counts, left in (
                ("part way", True, self.part_way),
                ("its first conversion cut off", True, self.on_sonoffs),
                ("found part way since, nothing written", True, found_so),
                ("the same, another converted since", True, lambda: (found_so(), self.done(self.OTHER))),
                ("another converted since", True, lambda: (self.part_way(), self.done(self.OTHER))),
                ("off the network", True, lambda: off(self.part_way)),
                ("its first conversion cut off, off the network", True, lambda: off(self.on_sonoffs)),
                ("off the network, another converted since", False,
                 lambda: (off(self.part_way), self.done(self.OTHER))),
                ("converted", False, lambda: self.done(self.MAC)),
                ("back on Sonoff's firmware", False, self.part_way)):
            for found, another in (([self.OTHERS], self.OTHER), ([], self.THIRD)):
                for picks in (None, [self.ON_SONOFFS], *([[self.SILENT]] if counts else [])):
                    with self.subTest(who, answering=len(found), picks=picks), mock.patch.object(
                            unlock, "identify", return_value="sonoff" if "back" in who else None):
                        shutil.rmtree(self.root / "devices", ignore_errors=True)
                        network = dict(self.network)
                        left()
                        taken = self.start(picks or (), [found] * 30, unattended=picks is None)
                        self.network.update(network)
                        if not counts:   # asked, with someone there, only which of those that answer
                            self.assertFalse(any(self.SILENT in option for _, options in self.asked for option in options))
                            if picks is None:
                                self.assertEqual(taken, another)
                            continue
                        if picks is None:
                            self.assertRegex(taken, f"MAC {self.MAC}, {self.SILENT}.*--device-ip.*--device-mac {self.MAC}$")
                            self.assertEqual(self.asked, [])
                            continue
                        self.assertEqual([question for question, _ in self.asked].count(source.CHOOSE), 1)
                        self.assertEqual(len(self.asked[0][1]), len(found) + 2)   # it, and one on Sonoff's
                        if picks == [self.ON_SONOFFS]:
                            self.assertEqual(taken, self.THIRD)
                        else:
                            self.assertNotIn(taken, (self.OTHER, self.THIRD))
                            self.assertEqual(source.named_mac(self.ctx), self.MAC)

    def test_what_the_one_chosen_runs_is_what_the_run_goes_on_from(self):
        # Nothing answering as it was asked: taken for one on Sonoff's firmware, its route would be that one's.
        self.part_way(self.OTHER)
        self.part_way()
        with mock.patch.object(source, "adopt_device"):
            self.answers = [[]] * 11 + [[self.OTHERS]]
            prompts.UNATTENDED, self.picks = False, [self.OTHER]
            self.assertEqual(source.find_current_firmware(context.Context(self.args())), "tasmota")
            self.assertEqual(source.adopt_device.call_args.args[1], self.OTHERS)

    def test_a_run_removed_from_the_menu_stops_no_later_one(self):
        # Seen: the menu did not list the run that found it part way and wrote nothing, so the stop went on.
        self.part_way()   # superseded by the next, and in the menu once that is gone
        self.on_sonoffs()
        self.run_of(kinds.SONOFF_S60, "installer", None)
        self.assertIn(self.SILENT, self.start(unattended=True))
        prompts.UNATTENDED = False
        shutil.rmtree(self.ctx.dir)
        with mock.patch.object(prompts, "ask_yes_no", return_value=True) as removed, \
                mock.patch.object(prompts, "ask_choice", side_effect=lambda _question, options, **_named: (
                    len(options) - 1 if "Remove" in options[-1] else 0)), \
                mock.patch.object(runs, "CURRENT_POINTER", self.root / "current"):
            cli.resolve_run_name(None, False, None, ask=True)
        self.assertEqual(removed.call_count, 3)
        self.assertEqual(self.start(unattended=True), self.THIRD)

    def test_the_one_chosen_says_whose_run_it_is(self):
        self.part_way()
        self.start([self.SILENT], [[self.OTHERS]])
        run = runs.run_name(self.ctx.dir)
        with self.assertRaisesRegex(errors.Abort, f"is of another device, MAC {self.MAC}"):
            cli.refused_for_another_device(run, self.OTHER)
        os.utime(self.ctx.dir / "autoflash-state.json", (1, 1))
        self.done(self.MAC)   # which another run converts since: that one is not carried on, for a device done with
        self.assertNotEqual(cli.resolve_run_name(None, False, None), run)

    def test_one_the_run_names_that_the_account_has_not_is_offered_only_what_can_work(self):
        # Seen: the account's other device read out in its place, and its own address refused.
        self.on_sonoffs()
        for accounts in ([[self.THIRD]], [[]]):
            self.accounts = accounts
            self.start([self.SILENT], [[self.OTHERS]])
            self.assertEqual(self.asked[-1][1], ["Look again", "Use a different eWeLink account"])
        self.accounts = [[self.THIRD]]
        for named, said in ((None, "Nothing was written: check that the device is in"),
                            (self.MAC, "Nothing was written: check the MAC, or that the device is in")):
            self.start([self.SILENT], [[self.OTHERS]])
            prompts.UNATTENDED = True
            self.given.device_mac = named
            self.assertIn(said, self.takes(cli.same_device(self.given, self.ctx)))

    def test_the_one_chosen_stays_the_runs_until_the_next_one(self):
        # Seen: chosen, not in the account, and tried again: another there was taken, and no question asked.
        for left in (self.on_sonoffs, self.part_way):
            for unattended in (False, True):   # the run carried on later with nobody there
                with self.subTest(left.__name__, unattended=unattended):
                    shutil.rmtree(self.root / "devices", ignore_errors=True)
                    left()
                    self.accounts = [[self.THIRD]]
                    self.start([self.SILENT], [[self.OTHERS]])
                    if left == self.on_sonoffs:
                        (_, chosen), (_, what_now) = self.asked
                        self.assertIn("Use a different eWeLink account", what_now)
                        self.assertRegex(self.said.call_args.args[0], f"The device chosen for this run, MAC {self.MAC}, "
                                                                      "is not in the eWeLink account owner@")
                    prompts.UNATTENDED = unattended
                    same = cli.same_device(self.given, self.ctx)
                    stopped = self.takes(same, looks=[[self.OTHERS]] * 20)
                    self.assertNotIn(stopped, (self.THIRD, self.OTHER))
                    self.assertNotIn("given with --device-mac", stopped)
                    self.assertEqual("--device-ip" in stopped, unattended)   # how to go on with another
                    self.accounts = [[self.THIRD, self.MAC]]   # or on the network
                    prompts.UNATTENDED = False
                    self.assertEqual(self.takes(cli.same_device(self.given, same), looks=[[self.OTHERS, self.ITSELF]]),
                                     self.MAC)
                    self.assertEqual(self.asked, [])
                    # The next is another: free of it, the first left for later where it is offered.
                    self.accounts, self.picks = [[self.THIRD]], ["Start a new conversion"]
                    self.assertEqual(self.takes(cli.next_device(self.given, same), [self.ON_SONOFFS], [[self.OTHERS]]),
                                     self.THIRD)

    def test_a_run_carried_on_is_for_the_device_it_found_wherever_that_is_now(self):
        # Seen: another device that had its address since, or that alone answered, was taken for it.
        moved = detect.Found("192.0.2.50", "tasmota", self.MAC, "tasmota-ABCDEF", "sonoff-s20")
        silent, new_address = f"MAC {self.MAC}, {self.SILENT}", {self.HOST: self.OTHER, "192.0.2.50": self.MAC}
        # What the run knows of where it is; the addresses in use; what answers there; what each look at the
        # network finds; --device-ip; the device taken, or the words of the stop.
        for what, address, network, runs_, looks, host, taken in (
                ("its address another's", self.HOST, {self.HOST: self.OTHER}, "tasmota", [], None, silent),
                ("the same, on Sonoff's", self.HOST, {self.HOST: self.OTHER}, "sonoff", [], None, silent),
                ("found on its own network", None, {"192.0.2.99": self.OTHER}, None, [[self.OTHERS]] * 20, None, silent),
                ("where it was", self.HOST, {self.HOST: self.MAC}, "tasmota", [], None, self.MAC),
                ("on a new address", self.HOST, {"192.0.2.50": self.MAC}, "tasmota", [[self.OTHERS, moved]], None, self.MAC),
                ("the same, its old one another's", self.HOST, new_address, "tasmota", [[self.OTHERS, moved]], None,
                 self.MAC),
                ("another's address given", self.HOST, {"192.0.2.99": self.OTHER}, "tasmota", [], "192.0.2.99",
                 self.OTHER)):
            for unattended in (False, True):
                with self.subTest(what, unattended=unattended), \
                        mock.patch.object(unlock, "identify", return_value=runs_):
                    shutil.rmtree(self.root / "devices", ignore_errors=True)
                    self.part_way()
                    run = runs.run_name(self.run_of(kinds.SONOFF_S20, "installer", None, device_ip=address).path.parent)
                    self.done(self.OTHER)
                    self.network, prompts.UNATTENDED = network, unattended
                    self.given = self.args(host=host)
                    self.given.run, self.given.new = run, False
                    (self.assertEqual if records.MAC_RE.match(taken) else self.assertRegex)(
                        self.takes(context.Context(self.given), looks=looks), taken)
                    self.assertEqual(self.asked, [])

    def test_told_it_is_for_one_on_sonoffs_firmware_it_is_not_asked_again(self):
        # Asked over the installer's own network, and not once more over the device not answering.
        self.run_of(kinds.SONOFF_S20, "installer", "tasmota", begun=["W1"])
        with mock.patch.object(prompts, "find_ssid", side_effect=lambda wanted, *_: wanted[0]):
            self.assertEqual(self.start([self.ON_SONOFFS]), self.THIRD)
        self.assertEqual(len(self.asked), 1)

    def test_of_the_device_named_the_run_that_found_it_is_carried_on_before_one_it_was_chosen_for(self):
        self.part_way()
        found, = (runs.run_name(directory) for directory in runs.run_directories())
        self.start([self.SILENT], [[self.OTHERS]])
        chosen = runs.run_name(self.ctx.dir)
        with mock.patch.object(runs, "read_current", return_value=chosen):
            self.assertEqual(cli.resolve_run_name(None, False, None, device_mac=self.MAC), found)
            self.assertEqual(cli.resolve_run_name(None, False, None), chosen)   # none named: the current one

    def test_the_one_chosen_is_found_in_another_account(self):
        self.on_sonoffs()
        self.accounts = [[self.THIRD], [self.THIRD, self.MAC]]
        self.assertEqual(self.start([self.SILENT, "Use a different eWeLink account"], [[self.OTHERS]]), self.MAC)

    def test_told_then_that_it_is_for_one_on_sonoffs_firmware_the_one_chosen_is_let_go(self):
        for mac in (self.MAC, self.TWIN):
            self.run_of(kinds.SONOFF_S20, "installer", "tasmota", begun=["W1"], mac=mac)
        with mock.patch.object(prompts, "find_ssid", side_effect=lambda wanted, *_: wanted[0]):
            self.assertEqual(self.start([self.SILENT, self.ON_SONOFFS], [[self.OTHERS]]), self.THIRD)

    def test_a_backup_of_another_chip_than_the_one_chosen_is_not_said_to_be_the_command_lines(self):
        self.part_way()
        self.start([self.SILENT], [[self.OTHERS]])
        with mock.patch.object(join, "on_a_device_network", return_value=False), \
                self.assertRaisesRegex(errors.Abort, f"not on {self.MAC}, the one chosen for this run, so it"):
            source.refuse_another_than_named(self.ctx, self.OTHER)


if __name__ == "__main__":
    unittest.main()

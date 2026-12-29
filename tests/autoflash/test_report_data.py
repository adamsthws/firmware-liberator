"""report_data: a run's report as the API takes it, and nothing private in it."""

from __future__ import annotations

import hashlib
import json
import unittest
from unittest import mock

from tests.autoflash.routes.espressif.test_espressif import RouteTestCase
from tests.autoflash import test_inching, test_interlock
from tools.autoflash import errors, inching, interlock, join, kinds, motor, output, report_data, sonoff_kept
from tools.autoflash.routes.espressif import tasmota
from tools.autoflash.state import RunState
from tools.espressif import esp8266_settings
from tools.repo import report_schema

REPORT_ID = "0123456789abcdef"
MAC = "12:34:56:ab:cd:ef"


class ReportTestCase(RouteTestCase):
    def payload(self, ctx, ending="converted", hardware=None, failure=""):
        ctx.last_failure = failure
        ctx.last_failed_step = "D4" if failure else ""
        data = report_data.payload(ctx, REPORT_ID, 512.4, False, ending, hardware)
        # Held to the schema the API holds it to, as written: report-schema.json.
        written = json.loads(report_schema.PATH.read_text(encoding="utf-8"))
        problems = report_schema.validate(written, {**data, "proof": "1794000000:1"})
        self.assertEqual(problems, [], data)
        return data


class CarriedTests(ReportTestCase):
    """How carrying inching and interlock across went, as the steps that do it
    leave it for the run's report."""
    FOUR = esp8266_settings.FOUR_CHANNELS
    INCHES = {**test_inching.S60_NEVER_SET, "pulse0state": True, "pulse0time": 3000}

    def arrive(self, ctx, backup):
        """What Tasmota's step does with both, `backup` the device's flash, or
        an ESP32's settings as they are read from it; or a Beken's OpenBeken's,
        which has a startup command of its owner's."""
        with mock.patch.object(sonoff_kept, "in_backup", side_effect=lambda of: sonoff_kept.of_flash(
                    kinds.of_run(of.state), backup) if isinstance(backup, bytes) else sonoff_kept.Kept(backup)), \
                mock.patch.object(output, "log_only"):
            if ctx.state.input("device_kind") == "sonoff-s61":
                device = test_inching.FakeOpenBeken(test_inching.BekenTests.OWN)
                ctx.state.set_input("device_ip", device.HOST)
                with device.answering():
                    inching.set_up_openbeken(ctx)
                return
            ctx.device = test_inching.FakeTasmota()
            inching.set_up_tasmota(ctx)
            ctx.device = test_interlock.FakeTasmota()
            interlock.set_up_tasmota(ctx)

    def sent(self, ctx, *ending, **kwargs):
        data = self.payload(ctx, *ending, **kwargs)
        return data["inching"], data["interlock"]

    def test_each_outcome_of_each_is_sent_whatever_the_chip(self):
        flash_of, no_app = test_inching.flash_of, b"\xff" * 0x1000
        cases = (
            ("sonoff-s60", "sonoff", self.INCHES, ("carried", None)),
            ("sonoff-s60", "sonoff", {**self.INCHES, "pulse0time": 1234}, ("not understood", None)),
            ("sonoff-s60", "sonoff", None, ("not read", None)),
            ("sonoff-s60", "sonoff", test_inching.S60_NEVER_SET, (None, None)),
            ("sonoff-s60", "tasmota", self.INCHES, (None, None)),   # it stays on Tasmota
            ("sonoff-s60", "esphome", self.INCHES, ("not read", None)),   # ESPHome did not say what it had
            ("sonoff-4chr3", "sonoff", flash_of(self.FOUR, {1: 3000}), ("carried", None)),
            ("sonoff-4chr3", "installer", flash_of(self.FOUR, {1: 3000}), ("not all carried", None)),
            ("sonoff-4chr3", "sonoff", flash_of(self.FOUR, {}, lock=1), (None, "carried")),
            ("sonoff-4chr3", "installer", flash_of(self.FOUR, {}, lock=1), (None, "not carried")),
            ("sonoff-4chr3", "sonoff", flash_of(self.FOUR, {}), (None, None)),
            # One that does not say: inching's speaks for both.
            ("sonoff-4chr3", "sonoff", no_app, ("not read", None)),
            ("sonoff-4chr3", "sonoff", flash_of(self.FOUR, {1: 1234}, lock=1), ("not understood", None)),
            ("sonoff-s61", "sonoff", test_inching.inches(), ("not all carried", None)),   # its owner's startup command
            ("sonoff-s61", "sonoff", test_inching.inches(width=1234), ("not understood", None)),
            ("sonoff-s61", "sonoff", b"", ("not read", None)),
            ("sonoff-s61", "sonoff", test_inching.inches("off"), (None, None)))
        for number, (kind, source, backup, wanted) in enumerate(cases):
            with self.subTest(kind=kind, source=source, wanted=wanted):
                ctx = self.ctx(run=f"case-{number}", firmware="openbeken" if kind == "sonoff-s61" else "tasmota",
                               device_kind=kind, source=source)
                self.assertEqual(self.sent(ctx), (None, None), "not there yet")
                self.arrive(ctx, backup)
                self.assertEqual(self.sent(ctx), wanted)
        # None left out: a word the tool can say and no run here gives.
        self.assertEqual([{case[3][at] for case in cases} for at in (0, 1)],
                         [{None, *inching.OUTCOMES}, {None, *interlock.OUTCOMES}])

    def test_where_the_settings_were_read_from_is_sent(self):
        for number, (source, wanted) in enumerate((
                *((each, each) for each in sonoff_kept.SOURCES), (None, None),   # None: none carried, or not got so far
                *((spoilt, None) for spoilt in ("kitchen", MAC, 3000, True, ["device"], "2026-12-01", "Device")))):
            with self.subTest(source=source):
                ctx = self.ctx(run=f"read-{number}", firmware="tasmota", device_kind="sonoff-dualr3", source="sonoff")
                if source is not None:
                    ctx.state.set_input(sonoff_kept.KEPT, {"from": source, "boot": "feedfacecafe", "found": {
                        "relays": self.INCHES, "motor": {"deviceMode": 1, "calibrate_time": 98760}}})
                data = self.payload(ctx)
                self.assertEqual(data["settings_read"], wanted)
                for private in ("feedfacecafe", "98760", "deviceMode", "pulse0"):
                    self.assertNotIn(private, json.dumps(data))

    def test_what_a_motors_mode_was_gone_by_is_sent_where_the_device_did_not_tell_it(self):
        found = {"relays": self.INCHES, "motor": None}
        for number, (kept, doubt, wanted) in enumerate((
                # Read, and a motor's not understood, whatever older ones say.
                ({"from": sonoff_kept.DEVICE, "found": found}, ["said", sonoff_kept.EARLIER], sonoff_kept.NOT_UNDERSTOOD),
                ({"from": sonoff_kept.BACKUP, "found": found}, None, sonoff_kept.NOT_UNDERSTOOD),
                ({"from": sonoff_kept.NONE}, ["said", sonoff_kept.EARLIER], sonoff_kept.EARLIER),   # remembered here
                ({"from": sonoff_kept.EARLIER}, ["said", sonoff_kept.RECORD], sonoff_kept.RECORD),
                (None, ["said", sonoff_kept.NONE], sonoff_kept.NONE))):   # a move's, off Tasmota's safeboot
            for kind, sent in (("sonoff-dualr3", wanted), ("sonoff-s60", kept and kept["from"])):
                ctx = self.ctx(run=f"motor-{number}-{kind}", firmware="tasmota", device_kind=kind, source="sonoff")
                ctx.state.set_input(sonoff_kept.KEPT, kept)
                ctx.state.set_input(motor.DOUBT, doubt if kind == "sonoff-dualr3" else None)
                with self.subTest(kept=kept, doubt=doubt, kind=kind):
                    self.assertEqual(self.payload(ctx)["settings_read"], sent)

    def test_the_step_done_again_sends_what_it_did_last(self):
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-4chr3", source="sonoff")
        for backup, wanted in ((test_inching.flash_of(self.FOUR, {}, lock=1), (None, "carried")),
                               (None, ("not read", None)),
                               (test_inching.flash_of(self.FOUR, {2: 3000}), ("carried", None)),
                               (test_inching.flash_of(self.FOUR, {2: 3000}), ("carried", None)),
                               (test_inching.flash_of(self.FOUR, {}), (None, None))):
            self.arrive(ctx, backup)
            self.assertEqual(self.sent(ctx), wanted)

    def test_a_run_carried_on_by_a_later_one_still_sends_them(self):
        for lock, wanted in ((0, ("carried", None)), (1, (None, "carried"))):
            ctx = self.ctx(run=f"lock-{lock}", firmware="tasmota", device_kind="sonoff-4chr3", source="sonoff")
            self.arrive(ctx, test_inching.flash_of(self.FOUR, {} if lock else {1: 3000}, lock=lock))
            for ending in ("failed", "crashed", "cancelled"):
                self.assertEqual(self.sent(ctx, ending, failure="the device did not answer"), wanted, ending)
            ctx.state = RunState(ctx.state.path)   # as the next start of the tool reads it
            self.assertEqual(self.sent(ctx), wanted)

    def test_a_run_stopped_later_in_the_same_stage_sends_what_was_done(self):
        # The stage failed keeps no result: its report still says.
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60", source="sonoff")
        ctx.device = test_inching.FakeTasmota()
        with mock.patch.object(tasmota, "configure_tasmota", return_value={}), \
                mock.patch.object(tasmota, "give_kind_settings", return_value={}), \
                mock.patch.object(tasmota, "calibrate_tasmota_meter", side_effect=errors.Abort("cut off")), \
                mock.patch.object(sonoff_kept, "in_backup", return_value=sonoff_kept.Kept(self.INCHES)), \
                mock.patch.object(output, "log_only"), self.assertRaises(errors.Abort):
            tasmota.step_configure(ctx)
        self.assertEqual(self.sent(ctx, "failed", failure="cut off"), ("carried", None))

    def test_nothing_but_an_outcomes_word_is_ever_sent(self):
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-4chr3", source="sonoff")
        for spoilt in ("kitchen", MAC, 3000, True, ["carried"], {"1": [3000, False]}, "Carried", "disagrees"):
            for key in (inching.OUTCOME, interlock.OUTCOME):
                ctx.state.set_input(key, spoilt)
            self.assertEqual(self.sent(ctx), (None, None), spoilt)
        # Each has its own words: the other's are not sent.
        ctx.state.set_input(inching.OUTCOME, "not carried")
        ctx.state.set_input(interlock.OUTCOME, "not read")
        self.assertEqual(self.sent(ctx), (None, None))
        # What was set stays on this computer: neither which relay nor its time.
        self.arrive(ctx, test_inching.flash_of(self.FOUR, {3: 61500}))
        sent = json.dumps(self.payload(ctx))
        self.assertIn("relay 3 goes off after", inching.left_to_say(ctx)[0])
        for private in ("relay 3", "61.5", "61500", "PulseTime"):
            self.assertNotIn(private, sent)


class PayloadTests(ReportTestCase):
    def test_a_converted_run_fits_the_schema(self):
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60")
        data = self.payload(ctx, hardware={"Relay": "switches (meter confirms)"})
        self.assertEqual((data["result"], data["stopped"], data["checks"]), ("converted", None, "passed"))
        self.assertEqual((data["device"], data["model"], data["stock_version"]), ("sonoff-s60", "S60TPF", "1.2.0"))
        self.assertEqual(data["seconds"], 512)

    def test_nothing_private_goes_in_it(self):
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60", device_mac=MAC, email="me@example.com",
                       device_name="kitchen")
        sent = json.dumps(self.payload(ctx, "failed",
                                       failure="nothing answers at 192.0.2.50 (12:34:56:ab:cd:ef): check it"))
        for private in ("192.0.2.50", MAC, MAC.replace(":", ""), "me@example.com", "kitchen"):
            self.assertNotIn(private.lower(), sent.lower(), private)
        self.assertIn(report_data.device_hash(MAC), sent)

    def test_the_sonoff_identity_f4_keeps_across_its_reset_is_never_in_it_nor_the_log(self):
        # The S20's factory record, its key the device's LAN key, as F4
        # holds it in the run's state (routes/esp8266/tasmota.KEPT_IDENTITY).
        from tests.espressif.test_esp8266_identity import FACTORY, IDENTITY
        from tools.autoflash import output, state
        from tools.autoflash.routes.esp8266 import tasmota
        from tools.espressif import sonoff_identity
        text = sonoff_identity.to_text(IDENTITY).decode()
        self.assertIn(tasmota.KEPT_IDENTITY, state.PRIVATE_INPUTS)
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s20", device_mac=MAC)
        ctx.state.set_input(tasmota.KEPT_IDENTITY, text)
        sent = json.dumps(self.payload(ctx, "failed", failure="cut off"))
        for private in (text, text[9:40], FACTORY["deviceid"], FACTORY["factory_apikey"]):
            self.assertNotIn(private, sent)
        self.assertNotIn(text, output.scrub(f"Rule3 {text}"))

    def test_a_failed_run_says_where_and_what_kind_in_plain_words(self):
        ctx = self.ctx(firmware="esphome", device_kind="sonoff-s60")
        data = self.payload(ctx, "failed", failure="the device at 192.0.2.50 did not answer within 30s — café")
        self.assertEqual(data["stopped"]["step"], "D4")
        self.assertEqual(data["stopped"]["error"], "device-no-answer")
        self.assertEqual(data["stopped"]["text"], "the device at <address> did not answer within 30s  caf")
        self.assertEqual(self.payload(ctx, "crashed", failure="KeyError: x")["stopped"]["error"], "crash")

    def test_a_conversion_gives_the_devices_number_on_this_computer_and_nothing_else_does(self):
        def nth(ending="converted", **kwargs):
            ctx = self.ctx(device_kind="sonoff-s60", device_mac=MAC, **kwargs)
            with mock.patch.object(report_data.records, "read_device", return_value={"converted_number": 4}):
                return self.payload(ctx, ending, failure="the device did not answer" if ending != "converted" else "")[
                    "nth_device"]
        self.assertEqual(nth(firmware="tasmota"), 4)
        self.assertEqual(nth(firmware="esphome", source="tasmota"), 4, "from another firmware too")
        self.assertIsNone(nth(firmware="sonoff", source="tasmota"), "back to Sonoff's is no conversion")
        self.assertIsNone(nth(firmware="tasmota", source="outdated"), "nor an update")
        self.assertIsNone(nth(firmware="tasmota", ending="failed"))

    def test_a_crash_says_where_in_the_tools_code_and_nothing_made_up(self):
        ctx = self.ctx(firmware="esphome", device_kind="sonoff-s60")
        ctx.crash_site = "KeyError at tools/autoflash/report.py:212"
        self.assertEqual(self.payload(ctx, "crashed", failure="KeyError: x")["stopped"]["crash_site"], ctx.crash_site)
        ctx.crash_site = "KeyError at /home/someone/x.py:1"   # never sent: not the tool's own
        self.assertIsNone(self.payload(ctx, "crashed", failure="KeyError: x")["stopped"]["crash_site"])

    def test_what_the_run_and_this_computer_say_of_themselves(self):
        from types import SimpleNamespace
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60", device_ip="192.0.2.50")
        ctx.ewelink = SimpleNamespace(held=("eu", {"at": "token"}))
        ctx.state.set_input("hardware", {"revision": "0.4", "flash_id": "c84016", "flash_mb": 4})
        ctx.state.set_input("firewall_outcome", "added")
        ctx.state.set_input("back_after_power_cycle", 41)
        ctx.state.capture("A1.seconds", 12)
        ctx.state.capture("A1.waited", 75)
        with mock.patch.dict(report_data.os.environ, {"AUTOFLASH_LAUNCHER": "start.cmd"}), \
                mock.patch.object(report_data.hostsys, "connection_towards", return_value="wifi") as towards, \
                mock.patch.object(report_data.hostsys, "vpn_active", return_value=False), \
                mock.patch.object(report_data.hostsys, "lan_networks", return_value={"192.0.2.10": 24}), \
                mock.patch.object(report_data.hostsys, "asked_for_admin", True), \
                mock.patch.object(report_data.hostsys, "security_note_shown", False), \
                mock.patch.object(report_data.interrupt, "carried_on", return_value=2):
            data = self.payload(ctx)
        towards.assert_called_once_with("192.0.2.50")
        self.assertEqual(data["chip"], {"revision": "0.4", "flash_id": "c84016", "flash_mb": 4})
        self.assertEqual(data["computer"], {"connection": "wifi", "vpn": False, "networks": 1, "security_note": False,
                                            "firewall": "added", "admin": True})
        self.assertEqual((data["ewelink_region"], data["ctrl_c_carried_on"], data["launcher"], data["back_after_power_cycle"]),
                         ("eu", 2, "start.cmd", 41))
        self.assertIn(data["install"], report_data.INSTALLS)
        self.assertIn(data["os"]["arch"], report_data.ARCHES)
        self.assertEqual(data["stages"]["A1"]["wait"], 75)

    def test_a_refused_table_is_sent_as_its_hash_and_where_it_was_read_and_only_then(self):
        ctx = self.ctx(device_kind="sonoff-basicr4")
        self.assertIsNone(self.payload(ctx)["table_refused"])
        refused = {"sha256": hashlib.sha256(b"\xff" * 0x1000).hexdigest(), "at": "0xc000"}
        ctx.state.set_input("table_refused", refused)
        self.assertEqual(self.payload(ctx, "failed", failure="not laid out as this tool expects")["table_refused"],
                         refused)
        for spoilt in ({**refused, "at": "0x9000"}, {**refused, "sha256": "12:34:56:ab:cd:ef"}, {"at": "0xc000"}):
            ctx.state.set_input("table_refused", spoilt)
            self.assertIsNone(self.payload(ctx, "failed")["table_refused"], spoilt)

    def test_the_home_networks_security_is_sent_with_the_chip_and_whether_the_run_was_refused_for_it(self):
        from tools.autoflash import wifi_security
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60", ssid="kitchen-wifi")
        self.assertIsNone(self.payload(ctx)["home_wifi"], "no helper asked")
        ctx.state.set_input(wifi_security.HOME_WIFI, {"security": "wpa3-only", "refused": True})
        sent = self.payload(ctx, "failed", failure="your Wi-Fi offers WPA3 alone")
        self.assertEqual(sent["home_wifi"], {"security": "wpa3-only", "chip": "esp32c3", "refused": True})
        self.assertEqual(sent["firmware"], "tasmota")
        self.assertNotIn("kitchen-wifi", json.dumps(sent))
        for security in report_data.HOME_WIFI_SECURITIES:
            ctx.state.set_input(wifi_security.HOME_WIFI, {"security": security, "refused": False})
            self.assertEqual(self.payload(ctx)["home_wifi"]["security"], security)
        for spoilt in ({"security": "kitchen-wifi", "refused": False}, {"security": "wpa2"}):
            ctx.state.set_input(wifi_security.HOME_WIFI, spoilt)
            self.assertIsNone(self.payload(ctx)["home_wifi"], spoilt)

    def test_an_esp8266_runs_boot_bin_is_sent_with_the_plan_it_chose_and_why(self):
        from tools.autoflash.routes.esp8266 import helper as esp8266_helper
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s20")
        self.assertIsNone(self.payload(ctx)["esp8266_boot"], "none read")
        found = {"version": "1.7(5d6f877)", "sha256": "ab" * 32, "plan": "option-a", "reason": "unlisted"}
        ctx.state.set_input(esp8266_helper.BOOT, found)
        self.assertEqual(self.payload(ctx, "failed", failure="not built")["esp8266_boot"], found)
        ctx.state.set_input(esp8266_helper.BOOT, {**found, "plan": None, "reason": None, "version": None})
        self.assertEqual(self.payload(ctx)["esp8266_boot"],
                         {"version": None, "sha256": "ab" * 32, "plan": None, "reason": None})
        for spoilt in ({**found, "sha256": "kitchen"}, {**found, "plan": "c1"}, {**found, "version": "1.7\n"}):
            ctx.state.set_input(esp8266_helper.BOOT, spoilt)
            sent = self.payload(ctx)["esp8266_boot"]
            self.assertTrue(sent is None or None in (sent["plan"], sent["version"]), spoilt)

    def test_which_way_an_esp8266_run_took_tasmota_is_sent_with_why_and_the_room_left(self):
        from tools.autoflash.routes.esp8266 import tasmota as esp8266_tasmota
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s20")
        self.assertIsNone(self.payload(ctx)["esp8266_tasmota"], "none written")
        for found in ({"route": "direct", "reason": "fits", "room": 40960},
                      {"route": "via-lite", "reason": "outgrown", "room": -4096},
                      {"route": "via-lite", "reason": "option-a", "room": 40960}):
            ctx.state.set_input(esp8266_tasmota.ROUTE, found)
            self.assertEqual(self.payload(ctx)["esp8266_tasmota"], found)
        for spoilt in ({"route": "c1", "reason": "fits", "room": 1}, {"route": "direct", "reason": "x", "room": 1},
                       {"route": "direct", "reason": "fits", "room": "40960"},
                       {"route": "direct", "reason": "fits", "room": True},
                       {"route": "direct", "reason": "fits", "room": 0x100001}):
            ctx.state.set_input(esp8266_tasmota.ROUTE, spoilt)
            self.assertIsNone(self.payload(ctx)["esp8266_tasmota"], spoilt)

    def test_how_an_esp8266s_tasmota_took_its_update_is_sent(self):
        from tools.autoflash import report_data
        from tools.autoflash.routes.esp8266 import own_update
        ctx = self.ctx(firmware="sonoff", device_kind="sonoff-s20")
        self.assertIsNone(self.payload(ctx)["esp8266_update"], "none made")
        for step in own_update.STEPS:
            found = {"step": step, "refused": 2, "never_fetched": 1}
            ctx.state.set_input(own_update.UPDATES, found)
            self.assertEqual(self.payload(ctx)["esp8266_update"], found)
        ctx.state.set_input(own_update.UPDATES, {"step": "L2", "refused": 1000, "never_fetched": 0})
        self.assertEqual(self.payload(ctx)["esp8266_update"]["refused"], report_data.UPDATES_MOST)
        for spoilt in ({"step": "F2", "refused": 0, "never_fetched": 0}, {"step": "L2", "refused": 0}, {},
                       {"step": "L2", "refused": True, "never_fetched": 0},
                       {"step": "L2", "refused": -1, "never_fetched": 0}):
            ctx.state.set_input(own_update.UPDATES, spoilt)
            self.assertIsNone(self.payload(ctx)["esp8266_update"], spoilt)

    def test_where_an_esp8266s_esphome_was_written_from_and_the_room_left_are_sent(self):
        from tools.autoflash.routes.esp8266 import esphome as esp8266_esphome
        ctx = self.ctx(firmware="esphome", device_kind="sonoff-s20")
        self.assertIsNone(self.payload(ctx)["esp8266_esphome"], "none checked")
        for found in ({"route": "high", "room": 253952}, {"route": "user2", "room": 74752},
                      {"route": None, "room": -4096}):
            ctx.state.set_input(esp8266_esphome.ROOM, found)
            self.assertEqual(self.payload(ctx)["esp8266_esphome"], found)
        for spoilt in ({"route": "high", "room": "253952"}, {"route": "high", "room": True},
                       {"route": "high", "room": 0x100001}, {"route": "user1", "room": 1}, {"room": 1}, {}):
            ctx.state.set_input(esp8266_esphome.ROOM, spoilt)
            self.assertIsNone(self.payload(ctx)["esp8266_esphome"], spoilt)

    def test_a_run_turned_down_for_its_sonoff_version_says_whether_ewelink_offers_a_newer_one(self):
        ctx = self.ctx(device_kind="sonoff-s20", stock_version="2.6.0")
        self.assertIsNone(self.payload(ctx)["too_old"], "not turned down for it")
        for word, sent in (*((word, word) for word in kinds.UPDATES_OFFERED), ("2.6.0", None), (True, None)):
            ctx.state.set_input(kinds.TOO_OLD, word)
            data = self.payload(ctx, "failed", failure=kinds.refusal_too_old("the device", "2.6.0"))
            self.assertEqual((data["too_old"], data["stock_version"]), (sent, "2.6.0"))

    def test_a_run_turned_down_for_its_flashs_layout_says_the_size_map_found(self):
        ctx = self.ctx(device_kind="sonoff-s20")
        self.assertIsNone(self.payload(ctx)["flash_size_map"], "not turned down for it")
        for found, sent in ((0, 0), (4, 4), (15, 15), (16, None), (-1, None), (True, None), ("4", None)):
            ctx.state.set_input(kinds.FLASH_SIZE_MAP, found)
            self.assertEqual(self.payload(ctx, "failed", failure="x")["flash_size_map"], sent, found)

    def test_a_run_turned_down_for_what_its_firmware_keeps_its_settings_in_says_which(self):
        ctx = self.ctx(device_kind="sonoff-s20")
        self.assertIsNone(self.payload(ctx)["settings_kept"], "not turned down for it")
        for found, sent in (("stores", "stores"), ("record", "record"), ("home-wifi", None), (True, None)):
            ctx.state.set_input(kinds.SETTINGS_KEPT, found)
            self.assertEqual(self.payload(ctx, "failed", failure="x")["settings_kept"], sent, found)

    def test_what_the_check_of_sonoffs_firmware_found_is_sent_as_its_word_and_null_where_none_ran(self):
        from tools.autoflash.routes import arrival
        ctx = self.ctx(device_kind="sonoff-s61")
        self.assertIsNone(self.payload(ctx)["stock_check"])
        schema = report_schema.current()
        for found in arrival.STOCK_CHECKS.values():
            ctx.state.set_input(arrival.STOCK_CHECK, found)
            sent = self.payload(ctx)
            self.assertEqual(sent["stock_check"], found)
            self.assertEqual(report_schema.validate(schema, {**sent, "proof": "1794000000:198"}), [], found)
        ctx.state.set_input(arrival.STOCK_CHECK, "sonoff answers")   # never words the schema does not name
        self.assertIsNone(self.payload(ctx)["stock_check"])

    def test_the_identity_check_is_sent_as_its_outcomes_and_null_where_none_ran(self):
        from tools.espressif import identity_check
        ctx = self.ctx(device_kind="sonoff-s60")
        self.assertIsNone(self.payload(ctx)["identity_check"])
        found = {"platform": "esf", "fields": dict.fromkeys(identity_check.ESF_FIELDS, "yes")}
        ctx.state.set_input(report_data.IDENTITY_CHECK, found)
        self.assertEqual(self.payload(ctx)["identity_check"], found)
        # Never anything but the check's own outcomes: a value kept by mistake is not sent.
        ctx.state.set_input(report_data.IDENTITY_CHECK, {"platform": "esf", "fields": {"frame_params.apikey": "1000abcdef"}})
        self.assertIsNone(self.payload(ctx)["identity_check"])

    def test_the_firmware_name_the_device_checks_is_sent_and_whether_it_is_the_tools(self):
        for name, expected in ((kinds.SONOFF_S60.wrapper_model, True), ("FWSW-E32S60B-S60-ESP32C3FN4", False)):
            with self.subTest(name=name):
                ctx = self.ctx(run=f"name-{expected}", firmware="tasmota", device_kind="sonoff-s60")
                ctx.state.capture("A2.firmware_name", name)
                data = self.payload(ctx)
                self.assertEqual((data["firmware_name"], data["firmware_name_expected"]), (name, expected))
        ctx = self.ctx(run="name-none", firmware="tasmota", device_kind="sonoff-s60")
        ctx.state.capture("A2.firmware_name", "")   # not learned
        self.assertEqual((self.payload(ctx)["firmware_name"], self.payload(ctx)["firmware_name_expected"]), (None, None))

    def test_the_version_that_began_a_run_is_sent_only_when_another_carried_it_on(self):
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60")
        ctx.state.set_input("begun_on", "2.4.0")
        self.assertIsNone(report_data.payload(ctx, REPORT_ID, 1, False, "converted")["begun_on"], "not resumed")
        self.assertEqual(report_data.payload(ctx, REPORT_ID, 1, True, "converted")["begun_on"], "2.4.0")
        ctx.state.set_input("begun_on", report_data.__version__)
        self.assertIsNone(report_data.payload(ctx, REPORT_ID, 1, True, "converted")["begun_on"], "the same version")

    def test_a_run_the_person_stopped_says_where_and_how_with_no_words(self):
        ctx = self.ctx(firmware="esphome", device_kind="sonoff-s60")
        for how in report_data.STOPPED_BY:
            with self.subTest(how=how):
                ctx.stopped_by = how
                data = self.payload(ctx, "cancelled")
                self.assertEqual(data["result"], "cancelled")
                # The stage it stopped at: the first not done.
                self.assertEqual(data["stopped"], {"step": report_data.stopped_step(ctx), "error": how, "text": "",
                                                   "crash_site": None, "question": None})
                self.assertIsNotNone(data["stopped"]["step"])

    def test_a_run_stopped_at_a_question_names_it_in_a_word(self):
        from tools.autoflash import context
        ctx = self.ctx(firmware="esphome", device_kind="sonoff-s60")
        ctx.stopped_by, ctx.stopped_at = "quit", f"{context.EWELINK_PASSWORD.format('owner@example.com')}: "
        data = self.payload(ctx, "cancelled")
        self.assertEqual(data["stopped"]["question"], "ewelink-password")
        self.assertNotIn("owner@example.com", json.dumps(data))
        self.assertEqual(report_schema.validate(report_schema.current(), {**data, "proof": "1794000000:198"}), [])
        # Only a run the person stopped was stopped at a question.
        self.assertIsNone(self.payload(ctx, "failed", failure="the device stopped answering")["stopped"]["question"])

    def test_a_failure_is_classed_by_the_words_sent_but_for_words_cut_short(self):
        ctx = self.ctx(firmware="esphome", device_kind="sonoff-s60")
        # The API checks the words sent read as their class (website/api/review.js).
        data = self.payload(ctx, "failed", failure="the delivery stopped part way: x")
        self.assertEqual((data["stopped"]["error"], data["stopped"]["text"]),
                         ("upload-cut", "the delivery stopped part way: x"))
        long = "x " * 150 + "the delivery stopped part way"
        data = self.payload(ctx, "failed", failure=long)
        self.assertTrue(data["stopped"]["text"].endswith("..."))
        self.assertEqual(data["stopped"]["error"], "upload-cut", "from the whole reason, as the words sent lose it")
        data = self.payload(ctx, "failed", failure="y" * 300)
        self.assertEqual(len(data["stopped"]["text"]), 200)   # the API's limit, as written in its schema

    def test_a_device_put_back_says_so_and_where_it_came_from(self):
        ctx = self.ctx(firmware="esphome", source="midway", device_kind="sonoff-s60",
                       put_back={"came_from": "esphome", "why": "no identity"})
        data = self.payload(ctx)
        self.assertEqual((data["result"], data["source"]), ("put-back", "esphome"))

    def test_an_unknown_device_is_named_by_its_model_alone(self):
        ctx = self.ctx(product_model="NEWTHING", device_kind=None, stock_version="not a version")
        data = self.payload(ctx, "failed", failure="the device is a NEWTHING, which this tool does not convert yet")
        self.assertEqual((data["device"], data["family"], data["model"], data["stock_version"]),
                         (None, None, "NEWTHING", None))
        self.assertEqual(data["stopped"]["error"], "unsupported-device")

    def test_the_model_and_stock_version_come_from_the_devices_record_if_the_run_has_none(self):
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60", device_mac=MAC, product_model="",
                       stock_version="")
        with mock.patch.object(report_data.records, "read_device",
                               return_value={"model": "s60tpf", "stock_version": "1.2.0"}) as read:
            data = self.payload(ctx)
        read.assert_called_with(MAC)
        self.assertEqual((data["model"], data["stock_version"]), ("S60TPF", "1.2.0"))

    def test_a_kind_with_one_model_gives_it_where_nothing_else_does(self):
        # A converted POW Elite on a computer with no record of it.
        ctx = self.ctx(firmware="esphome", source="tasmota", device_kind="sonoff-pow-elite", device_mac=MAC,
                       product_model="")
        with mock.patch.object(report_data.records, "read_device", return_value={}):
            self.assertEqual(self.payload(ctx)["model"], "POWR316D")
        # An S60's region only eWeLink says: none, rather than a guess.
        ctx = self.ctx(firmware="esphome", source="tasmota", device_kind="sonoff-s60", device_mac=MAC,
                       product_model="", run="s60")
        with mock.patch.object(report_data.records, "read_device", return_value={"model": "S60"}):
            self.assertIsNone(self.payload(ctx)["model"], "the kind's short name an earlier version kept")

    def test_a_run_signed_in_already_takes_the_model_from_the_account_and_keeps_it(self):
        ctx = self.ctx(firmware="sonoff", source="esphome", device_kind="sonoff-s60", device_mac=MAC,
                       product_model="")
        listed = [{"productModel": "S60TPB", "params": {"staMac": "12:34:56:00:00:01"}},
                  {"productModel": "S60TPG", "params": {"staMac": MAC.upper()}}]
        ctx.ewelink, ctx.account_devices = mock.Mock(held=None), mock.Mock(return_value=listed)
        with mock.patch.object(report_data.records, "read_device", return_value={}), \
                mock.patch.object(report_data.records, "remember_device") as remember:
            self.assertIsNone(self.payload(ctx)["model"])
            ctx.account_devices.assert_not_called()   # no sign-in, and no password asked, for a report
            ctx.ewelink.held = ("eu", {"at": "token"})
            self.assertEqual(self.payload(ctx)["model"], "S60TPG")
        remember.assert_called_with(MAC, model="S60TPG")

    def test_the_report_shown_and_the_report_sent_give_the_same_model(self):
        from tools.autoflash import report
        for inputs, record in (({"product_model": "S60TPG"}, {}), ({"product_model": ""}, {"model": "S60TPF"}),
                               ({"product_model": "", "device_kind": "sonoff-pow-elite"}, {})):
            ctx = self.ctx(firmware="tasmota", device_mac=MAC, **{"device_kind": "sonoff-s60", **inputs},
                           run=str(inputs))
            with mock.patch.object(report_data.records, "read_device", return_value=record), \
                    mock.patch.object(report, "check_release", return_value={}):
                self.assertEqual(report.run_model(ctx), self.payload(ctx)["model"], inputs)

    def test_the_signal_is_the_weakest_reading_of_any_step(self):
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60")
        for key, value in {"C3.signal_dbm": -48, "S1.signal_dbm": -61, "S1.seconds": 30, "F4.signal_dbm": True,
                           "H1.signal_dbm": "-90"}.items():
            ctx.state.capture(key, value)
        self.assertEqual(self.payload(ctx)["signal"], -61)

    def test_each_stages_time_is_sent_and_no_busy_time(self):
        # The screen's report leaves them out (report.report_fields): only this has them.
        # How long a stage kept the device busy only the Berry phases timed:
        # a run an earlier release began may hold it, never sent.
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60")
        for key, value in {"S1.seconds": 36, "S1.device_busy_seconds": 34.2, "S1.attempts": 2,
                           "F2.seconds": 43}.items():
            ctx.state.capture(key, value)
        self.assertEqual(self.payload(ctx)["stages"], {
            "S1": {"seconds": 36, "tries": 2, "wait": 0, "setup_network": None, "power_cycles": 0},
            "F2": {"seconds": 43, "tries": 1, "wait": 0, "setup_network": None, "power_cycles": 0}})

    def test_each_stage_says_why_it_needed_the_setup_network_and_how_many_power_cycles(self):
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60")
        for key, value in {"C3.seconds": 90, f"C3.{join.OWN_NETWORK}": join.NOT_JOINED, "S1.seconds": 50,
                           "S1.power_cycles": 2, "F4.seconds": 70, f"F4.{join.OWN_NETWORK}": join.SETTINGS_LOST,
                           "H1.seconds": 43, f"H1.{join.OWN_NETWORK}": "a word it never sends"}.items():
            ctx.state.capture(key, value)
        stages = self.payload(ctx)["stages"]
        self.assertEqual({step: (stage["setup_network"], stage["power_cycles"]) for step, stage in stages.items()},
                         {"C3": ("not joined", 0), "S1": (None, 2), "F4": ("settings lost", 0), "H1": (None, 0)})

    def test_a_beken_device_set_up_through_its_own_network_says_so(self):
        ctx = self.ctx(run="beken-own", firmware="esphome", device_kind="sonoff-s61")
        self.assertIs(self.payload(ctx)["setup_network"], False)
        ctx.state.set_input(join.OWN_NETWORK, [join.NOT_JOINED])
        self.assertIs(self.payload(ctx)["setup_network"], True)

    def test_what_is_asked_of_each_family(self):
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60", wifi_typed=True, power_cycles=2)
        data = self.payload(ctx)
        # Switched off and on, on either family (arrival.until_back).
        self.assertEqual((data["wifi_typed"], data["setup_network"], data["power_cycled"]), (True, False, True))
        ctx = self.ctx(run="beken", firmware="openbeken", device_kind="sonoff-s61", wifi_typed=True, power_cycles=2)
        data = self.payload(ctx)
        self.assertEqual((data["wifi_typed"], data["setup_network"], data["power_cycled"]), (None, False, True))

    def test_the_offers_sent_beside_it_are_counted_in_every_word_the_schema_allows(self):
        from tools.autoflash import offers
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60")
        self.assertEqual(self.payload(ctx)["offers"]["why_not"], "no-account", "no account's devices listed")
        ctx.offers = sender = offers.Sender(ctx, [])
        sender.note(due=3, requests=1, sent=2, taken=1, full=1)
        sent = self.payload(ctx)["offers"]
        self.assertEqual((sent["ran"], sent["done"], sent["due"], sent["sent"], sent["taken"], sent["full"]),
                         (True, False, 3, 2, 1, 1))
        for word in offers.NOT_SENT:
            with self.subTest(why_not=word):
                sender.note(word)
                self.assertEqual(self.payload(ctx)["offers"]["why_not"], word)

    def test_dev_runs_are_tagged(self):
        ctx = self.ctx(firmware="tasmota", device_kind="sonoff-s60")
        with mock.patch.dict("os.environ", {"AUTOFLASH_REPORT_TAG": "dev"}):
            self.assertEqual(self.payload(ctx)["tag"], "dev")
        with mock.patch.dict("os.environ", {"AUTOFLASH_REPORT_TAG": "anything else"}):
            self.assertEqual(self.payload(ctx)["tag"], "user")
        # An emulator's run is always the maintainer's testing, however it was started.
        with mock.patch.dict("os.environ", {"AUTOFLASH_REPORT_TAG": "", "AUTOFLASH_EMULATED": "1"}):
            self.assertEqual(self.payload(ctx)["tag"], "dev")


class OutcomeTests(unittest.TestCase):
    def ctx(self, **more):
        from types import SimpleNamespace
        return SimpleNamespace(**{"last_failure": "words of no class", "last_failure_class": None,
                                  "last_failed_step": "J2", "crash_site": None, **more})

    def test_a_stop_that_said_its_class_is_sent_as_it_said_it(self):
        self.assertEqual(report_data.outcome(self.ctx(last_failure_class="upload-cut"), "failed")[1]["error"],
                         "upload-cut")
        self.assertEqual(report_data.outcome(self.ctx(), "failed")[1]["error"], "other", "else by its words")
        self.assertEqual(report_data.outcome(self.ctx(last_failure_class="not-a-class"), "failed")[1]["error"],
                         "other")

    def test_a_crash_outside_any_step_is_filed_under_none(self):
        # Not the first step left to do: it never began.
        self.assertIsNone(report_data.outcome(self.ctx(last_failed_step=""), "crashed")[1]["step"])
        self.assertEqual(report_data.outcome(self.ctx(last_failed_step="K2"), "crashed")[1]["step"], "K2")


class CalibrationWordsTests(unittest.TestCase):
    """The meter's word in a report is read from the words the firmware
    says: every word our ESPHome configs and OpenBeken's driver can say has a
    word of its own (report_data.CALIBRATION_WORDS), never "reported"."""

    def test_every_word_the_firmware_says_has_its_own_word(self):
        import re
        from pathlib import Path
        from tools.autoflash import openbeken
        root = Path(__file__).resolve().parents[2]
        said = set(openbeken.CALIBRATION_STATES.values()) | {openbeken.CALIBRATION_CHANGED}
        for config in root.glob("devices/*/esphome.yaml"):
            said.update(re.findall(r'(?:\bsource|calibration_status\)) = (?:std::string\()?"([^"]+)"',
                                   config.read_text(encoding="utf-8")))
        self.assertGreaterEqual(len(said), 5)   # the configs' words were found
        words = {word: report_data.meter_word({"K2.calibration": word}, "esphome") for word in said}
        self.assertEqual({word: got for word, got in words.items() if got == "reported"}, {},
                         "add how it begins to report_data.CALIBRATION_WORDS")


class ReadoutPayloadTests(unittest.TestCase):
    """A readout's report, one for each device's readout: nothing of its name
    in the account nor its reference, how many devices this computer has
    converted, and every value one the schema's "readout" allows."""

    def became(self, **changes):
        from tools.autoflash import readout
        return readout.Became(**{"name": "'Kitchen' (BASICR4)", "product": "BASICR4", "model": "SN-ESP32C3-BASICR4-01",
                                 "version": "1.1.0", "whole": True, "outcome": report_data.ACCEPTED,
                                 "detail": "r-1", "mac": "12:34:56:ab:cd:ef", **changes})

    def payload(self, **changes):
        with mock.patch.object(report_data.records, "converted_here", return_value=4):
            return report_data.readout_payload("a" * 16, self.became(**changes), 75.4)

    def test_it_says_what_the_readout_was_and_nothing_of_whose(self):
        sent = self.payload()
        self.assertEqual({key: sent[key] for key in ("kind", "result", "error", "family", "device", "model",
                                                     "stock_model", "stock_version", "whole", "seconds", "converted_here")},
                         {"kind": "readout", "result": "accepted", "error": None, "family": "espressif",
                          "device": "sonoff-basicr4", "model": "BASICR4", "stock_model": "SN-ESP32C3-BASICR4-01",
                          "stock_version": "1.1.0", "whole": True, "seconds": 75, "converted_here": 4})
        self.assertEqual(sent["device_hash"], report_data.device_hash("12:34:56:ab:cd:ef"))
        shown = json.dumps(sent)
        for private in ("Kitchen", "r-1", "12:34:56"):
            self.assertNotIn(private, shown)

    def test_a_device_ewelink_names_no_product_of_is_named_by_its_kind_where_it_has_one_model(self):
        powct = kinds.SONOFF_POWCT.stock_model
        self.assertEqual(self.payload(product="", model=powct)["model"], "POWCT")
        # A BASICR4 only its product model tells from its neighbours: no kind, so no model.
        self.assertIsNone(self.payload(product="")["model"])

    def test_every_result_fits_the_schema(self):
        schema = report_schema.current()["readout"]
        for result in report_data.READOUT_RESULTS:
            sent = {**self.payload(outcome=result, error="other"), "proof": "1794000000:198"}
            self.assertEqual(report_schema.validate(schema, sent), [], result)
            self.assertEqual(sent["error"], "other" if result == report_data.FAILED else None, result)

    def test_one_that_stopped_says_its_stage_and_question_as_a_run_does(self):
        schema = report_schema.current()["readout"]
        stopped = self.payload(outcome=report_data.CANCELLED, step="read", question="go-ahead")
        self.assertEqual(stopped["stopped"], {"step": "read", "question": "go-ahead"})
        failed = self.payload(outcome=report_data.FAILED, error="other", step="restore")
        self.assertEqual(failed["stopped"], {"step": "restore", "question": None})
        for sent in (stopped, failed):
            self.assertEqual(report_schema.validate(schema, {**sent, "proof": "1794000000:198"}), [])
        for ended in (report_data.ACCEPTED, report_data.SKIPPED, report_data.NOT_NEEDED):
            self.assertIsNone(self.payload(outcome=ended, step="save")["stopped"], ended)

    def test_what_the_check_of_sonoffs_firmware_found_is_sent_as_a_runs_is(self):
        schema = report_schema.current()["readout"]
        self.assertIsNone(self.payload()["stock_check"])
        sent = self.payload(outcome=report_data.FAILED, error="other", step="read", stock_check="sonoff-answers")
        self.assertEqual(sent["stock_check"], "sonoff-answers")
        self.assertEqual(report_schema.validate(schema, {**sent, "proof": "1794000000:198"}), [])
        self.assertIsNone(self.payload(stock_check="still answers")["stock_check"])

    def test_the_identity_check_is_sent_as_a_runs_is(self):
        from tools.espressif import identity_check
        schema = report_schema.current()["readout"]
        self.assertIsNone(self.payload()["identity_check"])
        found = {"platform": "ais", "fields": dict.fromkeys(identity_check.AIS_FIELDS, "no")}
        sent = self.payload(identity_check=found)
        self.assertEqual(sent["identity_check"], found)
        self.assertEqual(report_schema.validate(schema, {**sent, "proof": "1794000000:198"}), [])
        self.assertIsNone(self.payload(identity_check={"platform": "ais", "fields": {"deviceid": "1000abcdef"}})
                          ["identity_check"])

    def test_one_turned_down_for_its_sonoff_version_says_what_a_runs_does(self):
        schema = report_schema.current()["readout"]
        self.assertIsNone(self.payload()["too_old"])
        for word in kinds.UPDATES_OFFERED:
            sent = self.payload(update_offered=word)
            self.assertEqual(sent["too_old"], word)
            self.assertEqual(report_schema.validate(schema, {**sent, "proof": "1794000000:198"}), [])
        self.assertIsNone(self.payload(update_offered="2.6.0")["too_old"])

    def test_one_turned_down_for_its_flashs_layout_says_what_a_runs_does(self):
        schema = report_schema.current()["readout"]
        self.assertIsNone(self.payload()["flash_size_map"])
        sent = self.payload(size_map=4)
        self.assertEqual(sent["flash_size_map"], 4)
        self.assertEqual(report_schema.validate(schema, {**sent, "proof": "1794000000:198"}), [])
        self.assertIsNone(self.payload(size_map=16)["flash_size_map"])

    def test_one_turned_down_for_what_its_firmware_keeps_its_settings_in_says_what_a_runs_does(self):
        schema = report_schema.current()["readout"]
        self.assertIsNone(self.payload()["settings_kept"])
        for form in report_data.SETTINGS_FORMS:
            sent = self.payload(settings_kept=form)
            self.assertEqual(sent["settings_kept"], form)
            self.assertEqual(report_schema.validate(schema, {**sent, "proof": "1794000000:198"}), [])
        self.assertIsNone(self.payload(settings_kept="home-wifi")["settings_kept"])

    def test_how_a_device_left_on_the_reader_was_put_back_is_sent_in_words_alone(self):
        from tools.autoflash import readout_beken as beken
        schema = report_schema.current()["readout"]
        self.assertIsNone(self.payload()["put_back"], "not found on it")
        for source in (*beken.PUT_BACK_SOURCES, None):
            for ended in beken.PUT_BACK_OUTCOMES:
                found = {"source": source, "outcome": ended}
                sent = self.payload(put_back=found)
                self.assertEqual(sent["put_back"], found)
                self.assertEqual(report_schema.validate(schema, {**sent, "proof": "1794000000:198"}), [])
        self.assertEqual(self.payload(put_back={"source": "192.0.2.10", "outcome": beken.BACK})["put_back"],
                         {"source": None, "outcome": beken.BACK})
        self.assertIsNone(self.payload(put_back={"source": beken.FROM_BACKUP, "outcome": "well"})["put_back"])

    def test_a_device_the_person_left_on_the_reader_is_no_failure_to_put_it_back(self):
        from tools.autoflash import readout_beken as beken
        for ended, sent in ((beken.ON_READER, None), (beken.NOT_ONLINE, beken.NOT_ONLINE)):   # the latter: put back first
            found = self.payload(outcome=report_data.CANCELLED,
                                 put_back={"source": beken.FROM_OFFER, "outcome": ended})["put_back"]
            self.assertEqual((found or {}).get("outcome"), sent)

    def test_what_is_not_as_the_tool_writes_it_is_sent_as_not_known(self):
        sent = self.payload(product="a product", model="", version="v1", mac=None, whole=None)
        self.assertEqual([sent[key] for key in ("model", "stock_model", "stock_version", "device_hash", "whole", "device")],
                         [None] * 6)


class QuestionWordTests(unittest.TestCase):
    """The question a run or readout was stopped at, in one word for both
    (report_data.question_word): never its words."""

    def test_each_word_is_one_the_schema_allows_and_each_named_question_has_one(self):
        named = {word for _, word in report_data.questions()}
        self.assertEqual(sorted({*named, "other"}), sorted(report_data.QUESTION_WORDS))
        for start, word in report_data.questions():
            self.assertEqual(report_data.question_word(start), word, start)

    def test_a1s_questions_each_have_a_word_of_their_own(self):
        # Most runs people stop end at A1, finding the device in eWeLink.
        from tools.autoflash import account, context
        a1 = (context.WHICH_ACCOUNT, context.EWELINK_ACCOUNT, context.EWELINK_PASSWORD.format("owner@example.com"),
              context.PASSWORD_REFUSED, account.NONE_SUPPORTED, account.WHICH_DEVICE, account.NOT_FOUND,
              account.DEVICE_ADDRESS)
        words = [report_data.question_word(question) for question in a1]
        self.assertNotIn("other", words)
        self.assertEqual(len(set(words)), len(a1), words)

    def test_any_other_question_is_other_and_none_is_none(self):
        self.assertEqual(report_data.question_word("Wi-Fi password for 'Home': "), "other")
        self.assertEqual(report_data.question_word("What now"), "other")
        self.assertIsNone(report_data.question_word(None))


class WordTests(RouteTestCase):
    def test_a_device_is_the_same_hash_however_its_mac_is_written(self):
        expected = report_data.device_hash(MAC)
        self.assertRegex(expected, r"^[0-9a-f]{64}$")
        for written in ("12-34-56-AB-CD-EF", "123456abcdef", " 12:34:56:AB:CD:EF "):
            self.assertEqual(report_data.device_hash(written), expected, written)
        for nothing in (None, "", "12:34:56", "not a mac"):
            self.assertIsNone(report_data.device_hash(nothing))

    def test_the_hash_is_of_the_mac_in_one_written_form(self):
        # The API knows a device again from any computer's report only if each hashes the same.
        self.assertEqual(report_data.device_hash("12-34-56-AB-CD-EF"),
                         hashlib.sha256(b"firmware-liberator device:12:34:56:ab:cd:ef").hexdigest())

    def test_the_operating_system_in_words_the_api_allows(self):
        for said, version in (("Linux Ubuntu 24.04.1 LTS", "Ubuntu 24.04.1 LTS"),
                              ("Linux Debian\u00a0GNU/Linux 13 (trixie) \u2014 x86_64", "DebianGNU/Linux 13 (trixie)  x86_64"),
                              ("Linux " + "a" * 60, "a" * 48),
                              ("Linux \u2014", "unknown"),
                              ("", "unknown")):
            with self.subTest(said=said), mock.patch.object(report_data.report, "computer_description",
                                                            return_value=said):
                self.assertEqual(report_data.os_info()["version"], version)

    def test_the_meter_in_a_word(self):
        for firmware, captures, word in (
                ("sonoff", {}, "sonoff"),
                ("tasmota", {"F4.meter": {"changed": True, "factory": True}}, "carried-factory"),
                ("tasmota", {"F4.meter": {"changed": False, "factory": False}}, "carried"),
                ("tasmota", {"F4.meter": {"skipped": "the meter did not report"}}, "skipped"),
                ("esphome", {"U2.meter": "stock NVS, factor 1.02"}, "stock-nvs"),
                ("esphome", {"U2.meter": "from backup, factor 1.00"}, "from-backup"),
                ("esphome", {"U2.meter": "missing"}, "missing"),
                # An S61's OpenBeken (openbeken.calibration_state): Sonoff's store, or changed since.
                ("openbeken", {"K1.calibration": "stock store"}, "stock-store"),
                ("openbeken", {"K1.calibration": "not the stock store's"}, "changed"),
                ("esphome", {"K3.calibration": {"calibration": "something new"}}, "reported"),
                ("esphome", {}, "not-checked")):
            self.assertEqual(report_data.meter_word(captures, firmware), word, captures)

    def test_the_relay_check_in_a_word(self):
        for relay, word in (("switches (meter confirms)", "passed"), ("switches (through eWeLink)", "passed"),
                            ("did not switch", "failed"), ("could not be checked", "failed"),
                            ("motor mode", "not-run"), (None, "not-run")):
            self.assertEqual(report_data.checks_word({"Relay": relay} if relay else {}), word, relay)

"""Official Tasmota on an ESP8266 from the installer (routes/esp8266/tasmota.py):
its files fetched first (A5), written by the installer, eboot last (W1),
started, through lite to the full build where it goes that way (W2).
Against the ESP8266 helper's stand-in of test_helper.py; made-up images and
a made-up settings template throughout: no firmware is here."""
import contextlib
import itertools
import struct
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.routes.esp8266.test_helper import LAYOUT, RECORD_AT, Esp8266HelperTestCase, PlansMade
from tests.autoflash.routes.esp8266.test_images import LINKS
from tests.espressif.test_esp8266_identity import FACTORY, IDENTITY
from tests.espressif.test_esp8266_image import eboot_image
from tests.espressif.test_esp8266_stores import SETTINGS
from tools.autoflash import device as tasmota_device, errors, join, names, plans, records, run_record, tasmota_settings
from tools.autoflash import failures, helper_protocol
from tools.autoflash.routes import resend
from tools.autoflash.routes.esp8266 import helper, tasmota
from tools.espressif import esp8266_identity, esp8266_tasmota, sonoff_identity, tasmota_release

SECTOR = plans.SECTOR
HIGH = LINKS["high.bin"]


FILES = {"app": eboot_image(0x6000, 1), "lite": eboot_image(0x4000, 2), "update": b"made-up compressed full"}


def a_template() -> bytes:
    """A made-up settings template Tasmota takes: its holder, an ESP8266's
    chip family, an empty text pool, its checksum."""
    record = bytearray(tasmota_settings.SIZE)
    struct.pack_into("<H", record, 0, tasmota_settings.CFG_HOLDER)
    struct.pack_into("<I", record, 8, tasmota_settings.TEMPLATE_VERSION)
    return tasmota_settings.with_crc(bytes(record))


class TasmotaTestCase(Esp8266HelperTestCase):
    def setUp(self):
        super().setUp()
        for patch in (mock.patch.object(tasmota_release, "pinned_file", side_effect=lambda chip, name: FILES[name]),
                      mock.patch.object(tasmota_settings, "load_template", return_value=(a_template(), "")),
                      mock.patch.object(tasmota, "tasmota_at", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        helper.step_backup(self.ctx)

    def on(self, link: int, plan: str, reason: str = "probed") -> None:
        """The installer where L1 left it."""
        self.device.running = link
        self.device.flash[link:link + 2] = b"\xea\x04"
        self.ctx.state.set_input(helper.BOOT, {"plan": plan, "reason": reason})

    def written(self, at: int, length: int) -> bytes:
        return bytes(self.device.flash[at:at + length])


class RouteTests(unittest.TestCase):
    def test_direct_only_from_the_high_link_with_the_full_build_ending_by_it(self):
        self.assertEqual(tasmota.route_for("high", HIGH - SECTOR + 1, HIGH), ("direct", "fits"))
        self.assertEqual(tasmota.route_for("high", HIGH, HIGH), ("direct", "fits"))
        self.assertEqual(tasmota.route_for("high", HIGH + 1, HIGH), ("via-lite", "outgrown"))
        self.assertEqual(tasmota.route_for("option-a", 0x1000, HIGH), ("via-lite", "option-a"))
        self.assertEqual(tasmota.route_for(None, 0x1000, HIGH), ("via-lite", "option-a"))
        self.assertEqual(set(tasmota.REASONS), {"fits", "option-a", "outgrown"})


class FilesTests(TasmotaTestCase):
    def test_a5_has_each_file_and_the_template_before_anything_is_written(self):
        result = tasmota.step_files(self.ctx)
        self.assertEqual(result["sizes"], {name: len(data) for name, data in FILES.items()})
        with mock.patch.object(tasmota_release, "pinned_file", side_effect=tasmota_release.BundleError("made-up")), \
                self.assertRaisesRegex(errors.Abort, "could not be fetched: made-up"):
            tasmota.step_files(self.ctx)
        with mock.patch.object(tasmota_settings, "load_template", return_value=(None, "none captured")), \
                self.assertRaisesRegex(errors.Abort, "none captured"):
            tasmota.step_files(self.ctx)


class WriteTests(TasmotaTestCase):
    def test_from_the_high_link_the_full_build_is_written_eboot_last(self):
        self.on(HIGH, "high")
        writes = len(self.device.writes)
        result = tasmota.step_write(self.ctx)
        image = FILES["app"]
        self.assertEqual(self.written(0, len(image)), image)
        self.assertEqual((result["route"], result["reason"], result["room"]), ("direct", "fits", HIGH - len(image)))
        self.assertEqual(self.ctx.state.input(tasmota.ROUTE), {"route": "direct", "reason": "fits",
                                                               "room": HIGH - len(image)})
        # Its settings: the network the installer joins with, Sonoff's own here.
        settings = self.written(tasmota_release.ESP8266_SETTINGS_AT, SECTOR)
        self.assertEqual([tasmota_settings.text(settings, index) for index in (tasmota_settings.SET_STASSID1,
                                                                                tasmota_settings.SET_STAPWD1)],
                         [SETTINGS["staSsid"], SETTINGS["staPwd"]])
        # The name every firmware part way goes by, and its radio kept awake,
        # each read from the record written; the full build keeps Tasmota's
        # quick-power-cycle reset, which only lite is given off.
        self.assertEqual(tasmota_settings.text(settings, tasmota_settings.SET_HOSTNAME),
                         names.our_setup_network(self.ctx))
        self.assertTrue(struct.unpack_from("<I", settings, tasmota_settings.FLAG5)[0] & tasmota_settings.WIFI_NO_SLEEP)
        self.assertFalse(struct.unpack_from("<I", settings, tasmota_settings.FLAG3)[0]
                         & tasmota_settings.NO_POWER_CYCLE_RESET)
        self.assertEqual(tasmota_settings.problems(settings, 0), [])
        # The device's Sonoff identity, from its backup, as its Rule3's text.
        self.assertEqual(settings[0xC00:0xC00 + len(sonoff_identity.to_text(IDENTITY))],
                         sonoff_identity.to_text(IDENTITY))
        self.assertEqual(esp8266_identity.find(settings), IDENTITY)
        self.assertEqual((result["identity_kept"], result["identity_from"]),
                         (True, "its Sonoff backup on this computer"))
        order = [at for at, _, _ in self.device.writes[writes:] if not RECORD_AT <= at < RECORD_AT + run_record.SIZE]
        self.assertEqual(order[-1], 0, "eboot's sector last of all")
        self.assertLess(order.index(tasmota_release.ESP8266_SETTINGS_AT), order.index(0x1000), "settings before the app's head")
        self.assertEqual(self.written(HIGH, 2), b"\xea\x04", "the installer untouched")
        record = run_record.latest(self.written(RECORD_AT, run_record.SIZE))[2]
        self.assertEqual(record.status, run_record.COMPLETE)

    def test_in_a_run_begun_on_the_installer_over_a_flash_part_written_it_writes_the_rest(self):
        # A stopped run's W1 left part of Tasmota written; this run's L1
        # recorded its plan as the installer runs from the high link.
        self.ctx.state.set_input("source", "installer")
        self.on(HIGH, "high")
        image = FILES["app"]
        self.device.flash[2 * SECTOR:len(image) // 2] = image[2 * SECTOR:len(image) // 2]
        writes = len(self.device.writes)
        self.assertEqual(tasmota.step_write(self.ctx)["route"], "direct")
        self.assertEqual(self.written(0, len(image)), image)
        self.assertNotIn(2 * SECTOR, [at for at, _, _ in self.device.writes[writes:]], "what was right is not sent")

    def test_a_block_spoilt_as_asked_is_refused_and_sent_again_whole(self):
        # --simulate-bad-image W1: once a run, by the installer's own check.
        self.on(HIGH, "high")
        self.run_step("W1", tasmota.step_write, spoil="W1")
        self.assertEqual((self.ctx.state.data["captures"]["W1.spoilt"], self.refused_as_spoilt()), (1, 1))
        self.assertEqual(self.written(0, len(FILES["app"])), FILES["app"])

    def test_no_block_is_spoilt_without_the_flag_or_for_another_steps(self):
        self.on(HIGH, "high")
        self.run_step("W1", tasmota.step_write, spoil="I1")
        self.assertEqual(self.refused_as_spoilt(), 0)
        self.assertNotIn("W1.spoilt", self.ctx.state.data.get("captures", {}))

    def test_an_identity_too_long_for_rule3_stops_it_nothing_written(self):
        self.on(HIGH, "high")
        writes = len(self.device.writes)
        too_long = sonoff_identity.from_factory({**sonoff_identity.from_factory(IDENTITY.factory).factory,
                                                 "device_model": "M" * 400})
        with mock.patch.object(helper, "identity_for_helper", return_value=(too_long, "made up")), \
                self.assertRaisesRegex(errors.Abort, "does not fit Tasmota's rule.*Nothing of it has been written"):
            tasmota.step_write(self.ctx)
        self.assertEqual(len(self.device.writes), writes)

    def test_another_devices_identity_in_old_settings_is_never_kept(self):
        # An earlier Tasmota's settings, restored from another S20, hold its
        # Rule3: with no backup here, the device's own stores are read instead.
        foreign = sonoff_identity.from_factory({**IDENTITY.factory, "deviceid": "10000ab0f0",
                                                "sta_mac": "12:34:56:0a:0b:0c"})
        self.on(HIGH, "high")
        self.device.flash[0xF5000:0xF6000] = esp8266_identity.tasmota_rule(bytes(SECTOR), foreign)
        with mock.patch.object(helper.identity, "from_backup", return_value=None):
            found, where = helper.identity_for_helper(self.ctx, helper_protocol.Helper(self.host))
        self.assertNotEqual(found, foreign)
        self.assertEqual(where, "its own stores")

    def test_option_a_writes_lite_below_user2_where_the_installer_runs(self):
        self.on(0x81000, "option-a", "unlisted")
        stock = self.written(0x81000, 0x3000)
        result = tasmota.step_write(self.ctx)
        self.assertEqual((result["route"], result["reason"]), ("via-lite", "option-a"))
        self.assertEqual(self.written(0, len(FILES["lite"])), FILES["lite"])
        self.assertEqual(self.written(0x81000, 0x3000), stock)
        self.assertEqual(self.device.restarts, [])
        # Lite's record: its quick-power-cycle reset off (SetOption65 1), so
        # the erase it makes 8 s after starting never runs over its update.
        settings = self.written(tasmota_release.ESP8266_SETTINGS_AT, SECTOR)
        self.assertTrue(struct.unpack_from("<I", settings, tasmota_settings.FLAG3)[0]
                        & tasmota_settings.NO_POWER_CYCLE_RESET)
        self.assertEqual(tasmota_settings.problems(settings, 0), [])
        self.assertEqual(tasmota_settings.text(settings, tasmota_settings.SET_STASSID1), SETTINGS["staSsid"])

    def test_its_sdks_parameters_are_written_where_a_larger_flash_keeps_them_elsewhere(self):
        self.on(0x81000, "option-a", "layout")
        params = b"P" * 3 * SECTOR
        with mock.patch.object(helper, "sdk_parameters", return_value=(0xE0000, params)):   # room of the stand-in's
            tasmota.step_write(self.ctx)
        self.assertEqual(self.written(0xE0000, len(params)), params)

    def test_from_user1_the_installer_moves_to_user2_first(self):
        self.on(0x1000, "option-a", "fell-back")
        result = tasmota.step_write(self.ctx)
        self.assertEqual(self.device.restarts, [0x81000])
        self.assertEqual(result["route"], "via-lite")
        self.assertEqual(self.written(0, len(FILES["lite"])), FILES["lite"])

    def test_w1_carries_out_the_plan_tasmota_plan_makes(self):
        self.on(HIGH, "high")
        with PlansMade((tasmota, "tasmota_plan")) as made:
            tasmota.step_write(self.ctx)
        self.assertEqual(made.ran_as_made(), ["tasmota"])

    def test_from_user1_w1_carries_out_the_plans_its_makers_make(self):
        self.on(0x1000, "option-a", "fell-back")
        with PlansMade((helper, "link_plan"), (helper, "link_start_plan"), (tasmota, "tasmota_plan")) as made:
            tasmota.step_write(self.ctx)
        self.assertEqual(made.ran_as_made(), ["user2", "user2_start", "tasmota"])

    def test_a_full_build_past_the_high_link_goes_by_way_of_lite_and_says_so(self):
        self.on(HIGH, "high")
        big = eboot_image(HIGH + SECTOR, 3)
        with mock.patch.dict(FILES, app=big):
            result = tasmota.step_write(self.ctx)
        self.assertEqual((result["route"], result["reason"], result["room"]), ("via-lite", "outgrown", -SECTOR))
        self.assertEqual(self.written(0, len(FILES["lite"])), FILES["lite"])

    def test_done_again_once_tasmota_answers_it_writes_nothing(self):
        self.on(HIGH, "high")
        writes = len(self.device.writes)
        with mock.patch.object(tasmota, "tasmota_at", return_value=True):
            self.assertEqual(tasmota.step_write(self.ctx), {"already_written": True})
        self.assertEqual(len(self.device.writes), writes)

    def test_nothing_is_written_over_sonoffs_firmware_without_its_backup(self):
        self.on(0x81000, "option-a", "unlisted")
        self.ctx.state.set_input("backup_outcome", "failed")
        writes = len(self.device.writes)
        with self.assertRaisesRegex(errors.Abort, re.escape(helper.NO_WAY_BACK)):
            tasmota.step_write(self.ctx)
        self.assertEqual(len(self.device.writes), writes)

    def test_from_user1_nothing_moves_or_is_written_without_the_backup(self):
        self.on(0x1000, "option-a", "fell-back")
        self.ctx.state.set_input("backup_outcome", "failed")
        before = bytes(self.device.flash)
        with self.assertRaisesRegex(errors.Abort, re.escape(helper.NO_WAY_BACK)):
            tasmota.step_write(self.ctx)
        self.assertEqual((bytes(self.device.flash), self.device.restarts, self.device.running),
                         (before, [], 0x1000), "no user2 link, parameter or restart")

    def test_an_earlier_tasmotas_settings_are_cleared_and_nothing_else_there(self):
        # A whole record of an earlier Tasmota at 0xF9000, its save count
        # past W1's: Tasmota would start on it, not on W1's.
        self.on(HIGH, "high")
        earlier = bytearray(a_template())
        struct.pack_into("<I", earlier, 4, 40)   # save_flag
        self.device.flash[0xF9000:0xFA000] = tasmota_settings.with_crc(bytes(earlier))
        # Beside it what is no record: a made-up seal at 0xF8000, one whose
        # checksum does not match at 0xF4000.
        self.device.flash[0xF8000:0xF9000] = b"made-up chip seal".ljust(SECTOR, b"\0")
        broken = bytearray(a_template())
        broken[100] ^= 1
        self.device.flash[0xF4000:0xF5000] = broken
        # The installer's tail (its run's record, which W1 writes, and its
        # Wi-Fi sector) is its own: the rest is left as it was.
        kept = {at: self.written(at, SECTOR) for at in (0xF4000, 0xF8000, 0xFA000)}
        said = []
        with mock.patch.object(tasmota.output, "say", side_effect=said.append):
            tasmota.step_write(self.ctx)
        self.assertEqual(self.written(0xF9000, SECTOR), b"\xff" * SECTOR)
        self.assertEqual({at: self.written(at, SECTOR) for at in kept}, kept)
        self.assertIn("    Clearing an earlier Tasmota's settings at 0xf9000, which Tasmota would start on instead.",
                      said)
        self.assertEqual(tasmota.stale_settings(helper_protocol.Helper(self.host)), (), "none left")
        # SettingsLoad's slots on 1 MB: its EEPROM sector, then 0xFA000 down to 0xF4000.
        self.assertEqual(tasmota.SETTINGS_SLOTS, tuple(range(0xFB000, 0xF3000, -SECTOR)))

    def test_the_installers_tail_and_the_chip_seal_are_never_cleared(self):
        # Records Tasmota would take, by their checksum, in the installer's
        # tail (0xF5000 to 0xF8000) and the chip seal's sector: cleared by
        # address never, whatever they hold; one at 0xF4000 is.
        self.on(HIGH, "high")
        earlier = bytearray(a_template())
        struct.pack_into("<I", earlier, 4, 40)   # save_flag
        record = tasmota_settings.with_crc(bytes(earlier))
        for at in (0xF4000, *tasmota.NEVER_CLEARED):
            self.device.flash[at:at + SECTOR] = record
        self.assertEqual(tasmota.stale_settings(helper_protocol.Helper(self.host)), (0xF4000,))
        self.assertEqual(tasmota.NEVER_CLEARED, (0xF5000, 0xF6000, 0xF7000, 0xF8000))

    def test_direct_but_not_at_the_high_link_is_refused(self):
        self.on(0x81000, "high")
        with self.assertRaisesRegex(errors.Abort, "not its high link"):
            tasmota.step_write(self.ctx)


class Inputs(dict):
    """A run's state as F4 uses it: its inputs alone."""

    def input(self, key, default=None):
        return self.get(key, default)

    def set_input(self, key, value):
        self[key] = value


class PlanMakerTests(unittest.TestCase):
    def test_tasmota_plan_writes_each_routes_file_as_w1_did(self):
        settings, clear = b"S" * SECTOR, (0xF9000,)
        for route, title in (("direct", "official Tasmota"), ("via-lite", "official Tasmota lite")):
            image = FILES[tasmota.WRITTEN[route][0]]
            with self.subTest(route=route):
                self.assertEqual(tasmota.tasmota_plan(route, image, settings, HIGH, "t" * 64, LAYOUT, clear=clear),
                                 plans.esp8266_eboot_image("tasmota", title, image, settings,
                                                           tasmota_release.ESP8266_SETTINGS_AT, HIGH, "t" * 64,
                                                           flash_size=LAYOUT.size, clear=clear))
        self.assertEqual(set(tasmota.WRITTEN), set(tasmota.ROUTES))


class ConfigureTests(unittest.TestCase):
    """F4 on the ESP8266: the Espressif route's, then Tasmota's default
    quick-power-cycle reset back, which lite's record turned off."""

    def setUp(self):
        self.sent = []
        self.answer = {"SetOption65": "OFF"}
        self.rule3 = ""
        device = SimpleNamespace(command=lambda text, timeout=None: self.sent.append(text) or self.answering(text))
        self.ctx = SimpleNamespace(device=device, dir=records.runs_dir(None), state=Inputs())
        patch = mock.patch.object(tasmota.identity, "from_backup", return_value=None)
        patch.start()
        self.addCleanup(patch.stop)

    def answering(self, text: str):
        """Tasmota's answer: Rule3 kept as it is given, the rest `answer`."""
        if text.startswith("Rule3 "):
            self.rule3 = text[len("Rule3 "):]
        return {"Rule3": {"State": "OFF", "Rules": self.rule3}} if text.startswith("Rule3") else self.answer

    def configured(self, cut_off: bool = False):
        """F4, the Espressif route's part reset Tasmota's settings, Rule3 with
        them - and with `cut_off`, the step stopped right after."""
        def reset(ctx):
            self.sent.append("F4")
            self.rule3 = ""
            if cut_off:
                raise errors.Abort("cut off after Reset 4")
            return {"template": "applied"}
        with mock.patch.object(tasmota.espressif_tasmota, "step_configure", side_effect=reset):
            return tasmota.step_configure(self.ctx)

    def test_it_sets_up_as_every_tasmota_then_restores_setoption65(self):
        result = self.configured()
        self.assertEqual(self.sent, ["Rule3", "F4", "SetOption65 0"])
        self.assertEqual(result, {"template": "applied", "power_cycle_reset": "default", "identity_kept": False})

    def test_the_identity_w1_kept_in_rule3_is_put_back_after_its_settings_reset(self):
        kept = sonoff_identity.to_text(IDENTITY).decode()
        self.rule3 = kept
        result = self.configured()
        self.assertEqual(self.sent, ["Rule3", "F4", "SetOption65 0", f"Rule3 {kept}", "Rule3"])
        self.assertEqual(result["identity_kept"], True)
        self.assertEqual(self.rule3, kept)

    def test_done_again_after_the_reset_the_identity_comes_from_the_backup(self):
        tasmota.identity.from_backup.return_value = IDENTITY
        self.assertEqual(self.configured()["identity_kept"], True)
        self.assertEqual(esp8266_identity.find(self.rule3.encode()), IDENTITY)

    def test_cut_off_after_the_reset_and_done_again_the_identity_comes_from_the_runs_state(self):
        kept = sonoff_identity.to_text(IDENTITY).decode()
        self.rule3 = kept
        with self.assertRaisesRegex(errors.Abort, "cut off"):
            self.configured(cut_off=True)
        self.assertEqual((self.rule3, self.ctx.state.input(tasmota.KEPT_IDENTITY)), ("", kept))
        self.assertEqual(self.configured()["identity_kept"], True)    # no backup on this computer
        self.assertEqual(self.rule3, kept)
        self.assertIsNone(self.ctx.state.input(tasmota.KEPT_IDENTITY), "dropped once put back")

    MAC = "12:34:56:ab:cd:ef"

    @contextlib.contextmanager
    def earlier_runs(self, *kept):
        """This computer's earlier runs of the device, oldest first, each
        with the identity `kept` in its state (None: none), as runs.py keeps
        them; this run among them, last."""
        from tools.autoflash import records, runs
        from tools.autoflash.state import RunState
        with tempfile.TemporaryDirectory() as tmp:
            made = []
            for number, identity in enumerate(kept):
                state = RunState.open(Path(tmp) / str(number))
                state.set_input("device_kind", "sonoff-s20")
                if identity is not None:
                    state.set_input(tasmota.KEPT_IDENTITY, sonoff_identity.to_text(identity).decode())
                made.append(Path(tmp) / str(number))
            self.ctx.dir = Path(tmp) / "now"
            self.ctx.state.set_input("device_mac", self.MAC)
            with mock.patch.object(runs, "run_directories", return_value=[*made, self.ctx.dir]), \
                    mock.patch.object(records, "mac_of_run", return_value=self.MAC):
                yield

    def test_begun_anew_after_the_reset_the_identity_comes_from_the_last_runs_state(self):
        # A run stopped once F4's Reset 4 cleared Rule3, begun again on the
        # Tasmota it left without its template: that run's state kept it.
        kept = sonoff_identity.to_text(IDENTITY).decode()
        with self.earlier_runs(IDENTITY):
            self.assertEqual(self.configured()["identity_kept"], True)
        self.assertEqual(self.rule3, kept)

    def test_stopped_again_before_f4_the_identity_comes_from_the_run_that_kept_it(self):
        # Run 1 cut after its Reset 4 kept it; run 2, begun anew, stopped
        # before F4 kept anything: run 3 takes run 1's, never none.
        with self.earlier_runs(IDENTITY, None):
            self.assertEqual(self.configured()["identity_kept"], True)
        self.assertEqual(esp8266_identity.find(self.rule3.encode()), IDENTITY)

    def test_what_is_found_elsewhere_is_kept_in_this_run_before_the_reset(self):
        # So a stop after this run's reset loses it no more than run 1's did.
        for found in ("an earlier run", "the backup"):
            with self.subTest(found=found):
                self.ctx.state = Inputs()
                tasmota.identity.from_backup.return_value = IDENTITY if found == "the backup" else None
                with self.earlier_runs(IDENTITY if found == "an earlier run" else None), \
                        self.assertRaisesRegex(errors.Abort, "cut off"):
                    self.configured(cut_off=True)
                self.assertEqual(esp8266_identity.find(self.ctx.state.input(tasmota.KEPT_IDENTITY).encode()),
                                 IDENTITY)

    def test_this_runs_state_comes_before_the_last_run_and_the_backup_after_both(self):
        other = sonoff_identity.from_factory({**FACTORY, "deviceid": "10000ab002"})
        self.ctx.state = Inputs({tasmota.KEPT_IDENTITY: sonoff_identity.to_text(IDENTITY).decode()})
        with self.earlier_runs(other):
            self.assertEqual(tasmota.kept_elsewhere(self.ctx), IDENTITY)
        self.ctx.state = Inputs()
        tasmota.identity.from_backup.return_value = other
        with self.earlier_runs(None):
            self.assertEqual(tasmota.kept_elsewhere(self.ctx), other)

    def test_rule3_not_read_and_kept_nowhere_stops_before_the_reset_last_run_or_not(self):
        def silent(text, timeout=None):
            if text == "Rule3":
                raise OSError("made-up timeout")
            return self.answering(text)
        self.ctx.device.command = silent
        for kept in ((), (None,)):
            with self.subTest(runs=len(kept)), self.earlier_runs(*kept), \
                    self.assertRaisesRegex(errors.Abort, "did not say the device's Sonoff identity"):
                tasmota.kept_before_reset(self.ctx)

    def test_rule3_not_kept_stops_the_step_to_be_done_again(self):
        self.rule3 = sonoff_identity.to_text(IDENTITY).decode()
        self.answering = lambda text: {"Rule3": {"Rules": ""}} if text.startswith("Rule3") else self.answer
        tasmota.identity.from_backup.return_value = IDENTITY
        with self.assertRaisesRegex(errors.Abort, "did not take the device's Sonoff identity.*safe to do"):
            self.configured()

    def test_rule3_not_read_and_kept_nowhere_else_stops_it_before_the_reset(self):
        # Tasmota's own F4 (espressif tasmota.step_configure), not stood in
        # for: its Reset 4 would erase the only copy of the identity.
        from tools.autoflash import output
        for failed in (tasmota_device.DeviceError("made-up refusal"), OSError("made-up timeout"),
                       {"Rule3": "garbage"}, {"Rule3": {"State": "OFF"}}, ["Rule3"]):
            with self.subTest(failed=failed):
                sent = []

                def command(text, timeout=None):
                    sent.append(text)
                    if text == "Rule3":
                        if isinstance(failed, Exception):
                            raise failed
                        return failed
                    return {}
                device = SimpleNamespace(command=command, wait_reachable=lambda **_: None, started_at=lambda: "t",
                                         uptime_seconds=lambda: 10, wait_for_reboot=lambda **_: 1.0,
                                         is_safeboot=lambda: False, at_next_save=lambda commands, timeout=None: False)
                self.ctx = SimpleNamespace(device=device, state=Inputs(device_kind="sonoff-s20"),
                                           finder=SimpleNamespace(poll=lambda: "192.0.2.51"))
                with mock.patch.object(output, "say"), \
                        self.assertRaisesRegex(errors.Abort, "did not say the device's Sonoff identity.*safe to do"):
                    tasmota.step_configure(self.ctx)
                self.assertEqual(sent, ["Rule3"])
                self.assertNotIn("Reset 4", sent)

    def test_a_build_without_rules_or_an_empty_rule3_goes_on_with_none(self):
        for said in ({"Command": "Unknown"}, {"Rule3": {"State": "OFF", "Rules": ""}}):
            with self.subTest(said=said):
                self.answering = lambda text, said=said: said if text == "Rule3" else self.answer
                self.sent.clear()
                self.assertEqual(self.configured()["identity_kept"], False)
                self.assertEqual(self.sent, ["Rule3", "F4", "SetOption65 0"])

    def test_another_devices_identity_in_rule3_is_not_kept_for_this_one(self):
        other = "12:34:56:0a:0b:0c"
        others = sonoff_identity.from_factory({**FACTORY, "sta_mac": other, "sap_mac": other})
        with mock.patch.object(tasmota.identity, "kept_in_settings", return_value=others):
            for backup in (IDENTITY, None):
                with self.subTest(backup=bool(backup)):
                    self.ctx.state = Inputs(device_mac=FACTORY["sta_mac"])
                    tasmota.identity.from_backup.return_value = backup
                    self.assertEqual(tasmota.kept_before_reset(self.ctx), backup)

    def test_rule3_not_read_goes_on_where_the_state_or_the_backup_keeps_it(self):
        for (state, backup), failed in itertools.product(
                ((sonoff_identity.to_text(IDENTITY).decode(), None), (None, IDENTITY)),
                (OSError("made-up timeout"), errors.StoppedPartWay("made-up: no address"))):
            self.ctx.device.command = mock.Mock(side_effect=failed)
            with self.subTest(state=bool(state), failed=failed):
                self.ctx.state = Inputs({tasmota.KEPT_IDENTITY: state})
                tasmota.identity.from_backup.return_value = backup
                self.assertEqual(tasmota.kept_before_reset(self.ctx), IDENTITY)

    def test_one_that_does_not_answer_stops_the_step_to_be_done_again(self):
        def silent(text, timeout=None):
            if text == "Rule3":
                return {"Rule3": {"Rules": ""}}
            raise OSError("made-up timeout")
        self.ctx.device.command = silent
        with mock.patch.object(tasmota.espressif_tasmota, "step_configure", return_value={}), \
                self.assertRaisesRegex(errors.Abort, "has not answered on your Wi-Fi .*made-up timeout.*safe to do"):
            tasmota.step_configure(self.ctx)

    def test_one_not_taken_stops_the_step_to_be_done_again(self):
        self.answer = {"SetOption65": "ON"}
        with mock.patch.object(tasmota.espressif_tasmota, "step_configure", return_value={}), \
                self.assertRaisesRegex(errors.Abort, "safe to do this step again"):
            tasmota.step_configure(self.ctx)


class FakeTasmota:
    """Tasmota answering as `build`, its uptime going on by the sleeps taken;
    lite given the update upload restarts on the full build, but for
    `refusals`, raised in turn by the uploads first."""

    def __init__(self, build: str, uptime: int = 40, refusals: tuple = ()):
        self.build, self.uptime, self.uploads, self.host = build, uptime, [], "192.0.2.50"
        self.refusals = list(refusals)

    def firmware_version(self):
        return f"16.0.0(release-{self.build})"

    def uptime_seconds(self):
        return self.uptime

    def upload_image(self, name, image, timeout):
        self.uploads.append((name, image, self.uptime))
        if self.refusals:
            raise self.refusals.pop(0)
        self.build, self.uptime = "tasmota", 1

    def restarted(self, _ctx):
        """Restart 1 (espressif tasmota.restart_after_upload): the same build,
        just started."""
        self.uptime = 1


class UntilUpdateSafeTests(unittest.TestCase):
    """until_update_safe: waits until the uptime Tasmota says is past its
    quick-power-cycle erase, asking again after each wait, within a bound."""

    def setUp(self):
        self.device = mock.Mock()
        self.ctx = SimpleNamespace(device=self.device)
        patch = mock.patch.object(tasmota.output, "say")
        patch.start()
        self.addCleanup(patch.stop)

    def waits(self, uptimes) -> tuple[float | Exception, list[float]]:
        self.device.uptime_seconds.side_effect = uptimes
        with mock.patch.object(tasmota.time, "sleep") as sleep:
            try:
                result = tasmota.until_update_safe(self.ctx)
            except errors.Abort as exc:
                result = exc
        return result, [c.args[0] for c in sleep.call_args_list]

    def test_an_uptime_still_short_after_a_wait_is_waited_on_again(self):
        # Tasmota's UptimeSec may lag the wait (a slow answer, a restart):
        # asked again after each wait, until it says the erase has passed.
        earliest = esp8266_tasmota.UPDATE_EARLIEST_UPTIMESEC
        self.assertEqual(self.waits([10, 25, 31]), (earliest - 10 + earliest - 25, [earliest - 10, earliest - 25]))

    def test_up_a_while_it_does_not_wait(self):
        self.assertEqual(self.waits([100]), (0.0, []))

    def test_an_uptime_never_said_stops_the_run_within_the_bound(self):
        # None said, or no answer (DeviceError, as the route's other asks
        # take it): the whole wait each time, not forever.
        result, slept = self.waits([None, tasmota_device.DeviceError("no answer")] + [None] * 20)
        self.assertIsInstance(result, errors.Abort)
        self.assertEqual(failures.classify(str(result)), "device-no-answer")
        self.assertRegex(str(result), "nothing was sent to it, and running this tool again sends it again$")
        self.assertEqual(sum(slept), tasmota.SAFE_WITHIN)

    def test_one_wanting_its_web_password_says_so_at_once(self):
        result, slept = self.waits([tasmota_device.NeedsPassword("192.0.2.50", False)])
        self.assertIsInstance(result, errors.Locked)
        self.assertEqual(slept, [])


class RestartedTests(unittest.TestCase):
    """answering_again: Tasmota back after its restart - or, wanting its web
    password, said at once, not waited out to say it did not answer."""

    def test_back_wanting_its_password_says_so_at_once(self):
        device = mock.Mock(host="192.0.2.50")
        device.uptime_seconds.side_effect = tasmota_device.NeedsPassword("192.0.2.50", False)
        ctx = SimpleNamespace(device=device, state=SimpleNamespace(input={"device_ip": "192.0.2.50"}.get),
                              finder=SimpleNamespace(poll=lambda: None))
        with mock.patch.object(join.time, "sleep") as slept, mock.patch.object(tasmota.output, "progress"), \
                mock.patch.object(tasmota.output, "progress_clear"):
            with self.assertRaises(tasmota_device.NeedsPassword):
                tasmota.answering_again(ctx)
        slept.assert_not_called()


class StartedTests(unittest.TestCase):
    def setUp(self):
        self.device = FakeTasmota("lite", uptime=12)
        state = SimpleNamespace(input={"device_ip": "192.0.2.50"}.get)
        self.ctx = SimpleNamespace(device=self.device, state=state, finder=SimpleNamespace(poll=lambda: "192.0.2.50"))
        for patch in (mock.patch.object(tasmota_release, "pinned_file", side_effect=lambda chip, name: FILES[name]),
                      # One time.sleep, the route's and join.wait_for's: the device's uptime goes on by it.
                      mock.patch.object(tasmota.time, "sleep", side_effect=self.slept),
                      mock.patch.object(tasmota.output, "say"), mock.patch.object(tasmota.output, "event")):
            patch.start()
            self.addCleanup(patch.stop)

    def slept(self, seconds):
        self.device.uptime += seconds

    def test_in_a_run_begun_on_a_tasmota_without_its_template_lite_or_the_full_build_alike(self):
        # Nothing of W2 is read from the run: begun anew on what a stopped
        # run left, it finds lite, which it updates, or the full build.
        self.ctx.state = SimpleNamespace(input={"device_ip": "192.0.2.50", "source": "untemplated"}.get)
        self.assertEqual(tasmota.step_started(self.ctx)["started"], "lite")
        self.assertEqual(self.device.build, "tasmota")
        self.assertEqual(tasmota.step_started(self.ctx)["started"], "tasmota")
        self.assertEqual(len(self.device.uploads), 1)

    def test_lite_takes_the_full_build_once_its_power_cycle_erase_has_passed(self):
        result = tasmota.step_started(self.ctx)
        self.assertEqual(self.device.uploads, [("tasmota.bin.gz", FILES["update"],
                                                esp8266_tasmota.UPDATE_EARLIEST_UPTIMESEC)])
        self.assertEqual((result["started"], result["waited"]), ("lite", esp8266_tasmota.UPDATE_EARLIEST_UPTIMESEC - 12))
        self.assertEqual(self.device.build, "tasmota")

    def refused(self, times: int):
        """step_started on lite refusing its update `times` times; what it
        returned or raised, the restarts and what it told."""
        self.device.refusals = [tasmota_device.UploadRefused("Not enough space")] * times
        with mock.patch.object(tasmota.espressif_tasmota, "restart_after_upload",
                               side_effect=self.device.restarted) as restarts, \
                mock.patch.object(tasmota.output, "tell") as told:
            try:
                result = tasmota.step_started(self.ctx)
            except errors.Abort as exc:
                result = exc
        return result, restarts, [str(c.args[0]) for c in told.call_args_list]

    def test_refused_lite_is_restarted_and_sent_again_once_its_power_cycle_erase_has_passed(self):
        # An upload of lite's cut part way leaves the next refused, "Not
        # enough space", a latched error the refusal and a restart clear
        # (docs/espressif-research.md); restarted, lite erases a sector
        # inside where the update is staged at POWER_CYCLE_TIME of uptime.
        result, restarts, told = self.refused(1)
        self.assertEqual(result["started"], "lite")
        restarts.assert_called_once_with(self.ctx)
        self.assertEqual([uptime for *_, uptime in self.device.uploads],
                         [esp8266_tasmota.UPDATE_EARLIEST_UPTIMESEC] * 2)
        self.assertEqual(self.device.build, "tasmota")
        self.assertIn("    Tasmota lite refused the full Tasmota (Not enough space): restarting it and sending again "
                      "(2 of 3).", told)

    def test_refused_every_time_the_run_stops_saying_lite_runs_as_before(self):
        result, restarts, told = self.refused(resend.SENDS)
        self.assertIsInstance(result, errors.Abort)
        self.assertEqual(str(result), "Tasmota lite did not take the full Tasmota, sent 3 times, refusing it the last "
                                      "(Not enough space). It keeps running lite, and running this tool again sends "
                                      "it again")
        self.assertEqual(len(self.device.uploads), resend.SENDS)
        self.assertEqual(restarts.call_count, resend.SENDS)   # the last too, for the next run's send
        self.assertEqual(len([t for t in told if "sending again" in t]), resend.SENDS - 1)
        self.assertEqual(self.device.build, "lite")

    def test_lite_not_back_from_its_restart_the_run_stops_saying_it_runs_as_before(self):
        self.device.refusals = [tasmota_device.UploadRefused("Upload aborted")]
        with mock.patch.object(tasmota.espressif_tasmota, "restart_after_upload"), \
                mock.patch.object(tasmota.output, "tell"), \
                mock.patch.object(join, "wait_for", side_effect=errors.Abort("Tasmota did not answer")), \
                self.assertRaisesRegex(resend.GaveUp, "^Tasmota lite did not answer again after it was restarted\\. "
                                                      "It keeps running lite, and running this tool again sends it "
                                                      "again$"):
            tasmota.step_started(self.ctx)
        self.assertEqual(len(self.device.uploads), 1)

    def test_the_full_build_already_is_left_as_it_is(self):
        self.device.build = "tasmota"
        self.assertEqual(tasmota.step_started(self.ctx)["started"], "tasmota")
        self.assertEqual(self.device.uploads, [])

    def settling(self):
        """The wait's clock, OWN_NETWORK_SETTLE passing in no time."""
        clock = [0.0]
        return (mock.patch.object(tasmota.time, "sleep",
                                  side_effect=lambda seconds: clock.__setitem__(0, clock[0] + seconds)),
                mock.patch.object(tasmota.time, "monotonic", side_effect=lambda: clock[0]))

    def test_one_on_its_own_network_is_given_the_wifi_there_then_waited_for(self):
        # Not answering while its network stays up its start's time on: its own.
        self.device.build = "tasmota"
        given = mock.Mock()
        self.ctx.finder = SimpleNamespace(poll=mock.Mock(side_effect=lambda: "192.0.2.50" if given.called else None))
        sleep, monotonic = self.settling()
        with mock.patch.object(join.OwnNetworkWatch, "up", side_effect=["tasmota-ABCDEF-1234"]), \
                mock.patch.object(tasmota, "build_of", side_effect=lambda ctx: "tasmota" if given.called else None), \
                sleep, monotonic, \
                mock.patch.object(tasmota.prompts, "find_ssid", return_value="tasmota-ABCDEF-1234") as looked, \
                mock.patch.object(join, "configure_device_wifi", given), mock.patch.object(tasmota.output, "tell"):
            self.assertEqual(tasmota.step_started(self.ctx)["started"], "tasmota")
        given.assert_called_once_with(self.ctx, "tasmota-ABCDEF-1234", join.NOT_JOINED)
        looked.assert_called_once()   # looked for again, its start's time on

    def asks(self, build_of, find_ssid=None):
        """running()'s asks on a clock of the test's own (`clock[0]`), which a
        sleep moves on, its network seen at the first: the asks, the clock,
        and the sleeps made."""
        clock = [0.0]
        self.ctx.finder = SimpleNamespace(poll=mock.Mock(return_value=None))
        patches = [mock.patch.object(join.OwnNetworkWatch, "up", return_value="ESP_ABCDEF"),
                   mock.patch.object(tasmota, "build_of", side_effect=build_of),
                   mock.patch.object(tasmota.time, "monotonic", side_effect=lambda: clock[0]),
                   mock.patch.object(tasmota.time, "sleep", side_effect=lambda seconds: clock.__setitem__(
                       0, clock[0] + seconds)),
                   mock.patch.object(tasmota.prompts, "find_ssid", return_value=find_ssid),
                   mock.patch.object(join, "configure_device_wifi")]
        started = [patch.start() for patch in patches]
        for patch in patches:
            self.addCleanup(patch.stop)
        return tasmota.running(self.ctx, (tasmota.FULL,), "the full Tasmota"), clock, started[3], started[4]

    def test_a_network_seen_as_it_starts_is_not_taken_for_its_own_once_it_answers(self):
        # Seen: an ESP8266's SDK puts out its default network for a moment as
        # it starts, the full build then joining the Wi-Fi within seconds.
        runs, clock, _, looked = self.asks(["tasmota"])
        self.assertIsNone(runs(None))
        clock[0] = 5.0
        self.assertEqual(runs(None), "tasmota")
        looked.assert_not_called()

    def test_each_ask_returns_at_once_while_its_network_settles(self):
        # resend.looked_for's deadline, prompts and checks run between asks:
        # none is held up for the settle, nor the settle done again each ask.
        runs, clock, slept, looked = self.asks(lambda ctx: None, find_ssid="ESP_ABCDEF")
        for at in (0.0, 3.0, 30.0, tasmota.OWN_NETWORK_SETTLE - 1):
            clock[0] = at
            self.assertIsNone(runs(None))
        slept.assert_not_called()
        looked.assert_not_called()
        clock[0] = tasmota.OWN_NETWORK_SETTLE
        with self.assertRaises(join.OwnNetworkUp):
            runs(None)
        looked.assert_called_once()

    def test_a_network_gone_once_it_has_had_its_start_s_time_is_not_its_own(self):
        runs, clock, _, looked = self.asks(lambda ctx: None, find_ssid=None)
        self.assertIsNone(runs(None))
        clock[0] = tasmota.OWN_NETWORK_SETTLE
        self.assertIsNone(runs(None))
        looked.assert_called_once()

    def test_lite_answering_still_after_a_cut_upload_is_sent_it_again(self):
        # The upload's answer lost, lite still answering a minute on, as it
        # does where the cut came part way: sent again then, not after the
        # whole wait for the full build (STARTS_WITHIN).
        self.device.refusals = [ConnectionResetError("reset")]
        clock = [0.0]

        def slept(seconds):
            clock[0] += seconds
            self.device.uptime += seconds
        with mock.patch.object(tasmota.time, "sleep", side_effect=slept), \
                mock.patch.object(tasmota.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(join.prompts, "find_ssid", return_value=None), \
                mock.patch.object(tasmota.output, "progress"), mock.patch.object(tasmota.output, "progress_clear"), \
                mock.patch.object(tasmota.espressif_tasmota, "restart_after_upload",
                                  side_effect=self.device.restarted) as restarts, \
                mock.patch.object(tasmota.output, "tell") as told:
            result = tasmota.step_started(self.ctx)
        self.assertEqual(len(self.device.uploads), 2)
        self.assertEqual((result["started"], self.device.build), ("lite", "tasmota"))
        self.assertLess(clock[0], tasmota.STARTS_WITHIN)
        restarts.assert_called_once_with(self.ctx)   # what the cut latched cleared first
        self.assertEqual([str(c.args[0]) for c in told.call_args_list],
                         ["    Still on Tasmota lite, the upload cut part way: restarting it and sending again "
                          "(2 of 3)."])

    def test_lite_answering_still_after_every_send_the_run_stops_saying_it_runs_on(self):
        self.device.refusals = [ConnectionResetError("reset")] * resend.SENDS
        clock = [0.0]

        def slept(seconds):
            clock[0] += seconds
            self.device.uptime += seconds
        with mock.patch.object(tasmota.time, "sleep", side_effect=slept), \
                mock.patch.object(tasmota.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(join.prompts, "find_ssid", return_value=None), \
                mock.patch.object(tasmota.output, "progress"), mock.patch.object(tasmota.output, "progress_clear"), \
                mock.patch.object(tasmota.espressif_tasmota, "restart_after_upload",
                                  side_effect=self.device.restarted), \
                mock.patch.object(tasmota.output, "tell"), \
                self.assertRaisesRegex(errors.Abort, "^Tasmota lite did not take the full Tasmota, sent 3 times\\. "
                                                     "It keeps running lite"):
            tasmota.step_started(self.ctx)
        self.assertEqual(len(self.device.uploads), resend.SENDS)

    def test_answering_as_neither_it_is_unseen(self):
        # resend.until_taken restarts the device, and looks again, on this.
        with mock.patch.object(resend, "looked_for", return_value=None), \
                self.assertRaisesRegex(resend.Unseen, "^the full Tasmota did not answer within 5 minutes$"):
            tasmota.answering(self.ctx, (tasmota.FULL,), "the full Tasmota", still=tasmota.LITE)

    def test_cut_and_answering_as_nothing_lite_is_restarted_and_looked_for_again(self):
        self.device.refusals = [ConnectionResetError("reset")]
        with mock.patch.object(tasmota, "answering", side_effect=[resend.Unseen("not seen"), "tasmota"]), \
                mock.patch.object(tasmota.espressif_tasmota, "restart_after_upload", return_value=True) as restarted, \
                mock.patch.object(tasmota, "answering_again") as back, \
                mock.patch.object(tasmota.output, "tell"):
            tasmota.update_to_full(self.ctx)
        restarted.assert_called_once_with(self.ctx)
        back.assert_not_called()   # it may come back as the full build: looked for as that
        self.assertEqual(len(self.device.uploads), 1)

    def test_taken_and_answering_as_nothing_the_run_stops_unrestarted(self):
        with mock.patch.object(tasmota, "answering", side_effect=[resend.Unseen("not seen")]), \
                mock.patch.object(tasmota.espressif_tasmota, "restart_after_upload") as restarted, \
                self.assertRaisesRegex(resend.Unseen, "^not seen$"):
            tasmota.update_to_full(self.ctx)
        restarted.assert_not_called()


if __name__ == "__main__":
    unittest.main()

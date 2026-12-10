"""What going back to Sonoff's firmware writes back
(tools/autoflash/routes/espressif/sonoff.py): the device's backup, or with
none on this computer, the flash its backup would have held, put together
from the identity the device keeps, read through the helper, or its eWeLink
account's record; and where the device goes when neither can be had."""
import json
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.routes.espressif.test_identity import Fixture, IDENTITY, MAC, settings_of
from tests.autoflash.routes.espressif.test_sonoff_firmware import SONOFF_APP
from tests.espressif.test_sonoff_identity import FRAME
from tools.autoflash import errors, helper_protocol, output
from tools.autoflash.errors import Abort, NothingWritten
from tools.autoflash.routes import espressif
from tools.autoflash.routes.espressif import helper, identity, images, sonoff, sonoff_firmware
from tools.espressif import layouts, sonoff_identity
from tools.ewelink import get_device_key


def reading(flash, fail=None):
    """A helper that reads `flash` - or fails as `fail` - and nothing else."""
    def read(at, length):
        if fail:
            raise fail
        return bytes(flash[at:at + length])
    return SimpleNamespace(read=read)


class RebuiltTests(Fixture):
    """R1 with no backup: Sonoff's firmware, its layout and the identity."""

    def restore(self, ctx, flash, tasmota=None):
        with mock.patch.object(sonoff_firmware, "official_app",
                               return_value=(SONOFF_APP, "the file eWeLink offers the device")) as fetched, \
                mock.patch.object(helper, "tasmota_table_under", return_value=tasmota):
            restored, came_from = sonoff.flash_to_restore(ctx, reading(flash), layouts.SONOFF_DUAL_OTA)
        return restored, came_from, fetched

    def test_from_the_identity_in_sonoffs_settings(self):
        flash = bytearray(b"\xff" * 0x400000)
        flash[0x9000:0x19000] = sonoff_identity.nvs(IDENTITY, 0x10000)
        ctx = self.ctx(flash)
        restored, came_from, fetched = self.restore(ctx, flash)
        self.assertEqual(came_from, "rebuilt")
        self.assertEqual(fetched.call_args.args[2], IDENTITY)
        self.assertEqual(ctx.state.data["captures"]["R1.rebuilt"]["identity"], "kept")
        self.assertEqual(ctx.state.data["captures"]["R1.identity"], "kept")   # for the report
        written = settings_of(restored[0x9000:0x19000])
        frame = json.loads(written[("frame_params", "content")])
        self.assertEqual((frame["deviceid"], frame["ssid"], frame["passwd"]), (FRAME["deviceid"], "Home-2G", "pw"))
        self.assertEqual(written[("productId", "productId")], b"24440700000000\r\n")
        self.assertEqual(restored[0x8000:0x9000], images.sonoff_table())

    def test_from_the_sector_on_tasmotas_layout_never_its_settings(self):
        # A device moved from Tasmota: what is where Sonoff's settings were is
        # Tasmota's, never read for an identity; the sector keeps it.
        flash = bytearray(b"\xff" * 0x400000)
        flash[0x9000:0x19000] = b"\x11" * 0x10000
        flash[0x3FF000:0x400000] = sonoff_identity.to_sector(IDENTITY)
        ctx = self.ctx(flash)
        _, _, fetched = self.restore(ctx, flash, tasmota=layouts.TASMOTA_TABLE_SHA256)
        self.assertEqual(fetched.call_args.args[2], IDENTITY)
        self.assertEqual(ctx.state.data["captures"]["R1.rebuilt"]["identity"], "kept")

    def test_from_the_account_record_when_the_device_kept_none(self):
        flash = b"\xff" * 0x400000
        ctx = self.ctx(flash)
        record = {"deviceid": "10000e32ab", "devicekey": "made-up-key", "params": {"staMac": MAC.upper()},
                  "extra": {"model": "SN-ESP32C3-S60-01", "uiid": 190}}
        ctx.account_devices = lambda: [{"deviceid": "other", "params": {"staMac": "12:34:56:00:00:01"}}, record]
        restored, _, _ = self.restore(ctx, flash, tasmota=layouts.TASMOTA_TABLE_SHA256)
        frame = json.loads(settings_of(restored[0x9000:0x19000])[("frame_params", "content")])
        self.assertEqual((frame["deviceid"], frame["apikey"], frame["dis_server"]),
                         ("10000e32ab", "made-up-key", get_device_key.dispatch_server("eu")[0]))
        self.assertEqual(ctx.state.data["captures"]["R1.rebuilt"]["identity"], "account")
        self.assertEqual(ctx.state.data["captures"]["R1.identity"], "account")

    def test_a_helper_that_does_not_answer_is_not_taken_for_a_device_that_kept_none(self):
        # Seen in the fault suite: switched off as R1 read the identity, it was
        # rebuilt from the account, the device's own passed by.
        ctx = self.ctx(b"\xff" * 0x400000)
        ctx.account_devices = mock.Mock(side_effect=AssertionError("not the account"))
        with mock.patch.object(helper, "tasmota_table_under", return_value=None), \
                self.assertRaises(helper_protocol.NoAnswer):
            sonoff.flash_to_restore(ctx, reading(b"", fail=helper_protocol.NoAnswer("timed out")),
                                    layouts.SONOFF_DUAL_OTA)
        self.assertNotIn("R1.rebuilt", ctx.state.data.get("captures", {}))

    def test_with_nothing_to_rebuild_from_nothing_is_written(self):
        for kind, layout, reason in (("sonoff-s60", layouts.SONOFF_DUAL_OTA, "no record"),
                                     ("sonoff-basicr4", layouts.SONOFF_BASICR4, "records of its own")):
            with self.subTest(kind=kind):
                ctx = self.ctx(b"\xff" * 0x400000, device_kind=kind)
                with mock.patch.object(sonoff_firmware, "official_app", side_effect=AssertionError("not fetched")), \
                        mock.patch.object(helper, "tasmota_table_under", return_value=None), \
                        self.assertRaisesRegex(NothingWritten, reason):
                    sonoff.flash_to_restore(ctx, reading(b"\xff" * 0x400000), layout)
                (self.tmp / "run" / "autoflash-state.json").unlink()

    def test_the_backup_comes_first(self):
        self.back_up()
        ctx = self.ctx(b"\xff" * 0x400000)
        with mock.patch.object(sonoff, "rebuilt_by_helper", side_effect=AssertionError("not with a backup")):
            restored, came_from = sonoff.flash_to_restore(ctx, reading(b""), layouts.SONOFF_DUAL_OTA)
        self.assertEqual(came_from, "backup")
        self.assertEqual(len(restored), 0x400000)
        self.assertEqual(ctx.state.data["captures"]["R1.identity"], "backup")


class FetchTests(Fixture):
    """Sonoff's firmware not to be had now is never a reason to switch
    firmware: the step is tried again, then the run stops."""

    def test_at_r1_a_fetch_that_fails_is_tried_again_not_put_back(self):
        flash = bytearray(b"\xff" * 0x400000)
        flash[0x9000:0x19000] = sonoff_identity.nvs(IDENTITY, 0x10000)
        ctx = self.ctx(flash)
        with mock.patch.object(sonoff_firmware, "official_app",
                               side_effect=sonoff_firmware.FirmwareError("could not be fetched")), \
                mock.patch.object(helper, "tasmota_table_under", return_value=None), \
                self.assertRaisesRegex(errors.Transient, "could not be fetched; nothing more has been written"):
            sonoff.flash_to_restore(ctx, reading(flash), layouts.SONOFF_DUAL_OTA)

    def test_begun_on_the_installer_r1_takes_what_a5_fetched_first(self):
        # The installer's own network, which C3 or R1 may join, reaches no
        # internet: the account's record and Sonoff's firmware, fetched at A5
        # on the home network, are R1's in this run of the tool.
        ctx = self.ctx(b"", source="installer", firmware="sonoff")
        joined = []
        listed = {"deviceid": IDENTITY.deviceid, "params": {"staMac": MAC}}
        ctx.account_devices = lambda: None if joined else [listed]   # None: eWeLink not reached

        def fetched(*_):
            if joined:
                raise sonoff_firmware.FirmwareError("could not be fetched: no internet on its own network")
            return SONOFF_APP, "the file eWeLink offers the device"
        with mock.patch.object(identity.sonoff_identity, "from_account", return_value=IDENTITY) as rebuilt, \
                mock.patch.object(sonoff_firmware, "fetched_app", side_effect=fetched) as fetch, \
                mock.patch.object(helper, "tasmota_table_under", return_value=None):
            sonoff.fetched_first(ctx)
            joined.append(True)
            restored, came_from = sonoff.flash_to_restore(ctx, reading(b"\xff" * 0x400000), layouts.SONOFF_DUAL_OTA)
        self.assertEqual(came_from, "rebuilt")
        self.assertEqual(rebuilt.call_args.args[0], listed)
        fetch.assert_called_once()
        self.assertEqual(ctx.state.data["captures"]["R1.rebuilt"]["identity"], "account")
        # On a run begun elsewhere, nothing is kept: each asks again.
        joined.clear()
        ctx = self.ctx(b"", source="tasmota", firmware="sonoff")
        with mock.patch.object(sonoff_firmware, "fetched_app", side_effect=fetched) as fetch:
            sonoff_firmware.official_app(ctx, images.kinds.SONOFF_S60, IDENTITY, layouts.SONOFF_DUAL_OTA)
            sonoff_firmware.official_app(ctx, images.kinds.SONOFF_S60, IDENTITY, layouts.SONOFF_DUAL_OTA)
        self.assertEqual(fetch.call_count, 2)

    def test_at_a5_from_tasmota_by_the_identity_the_device_keeps(self):
        ctx = self.ctx(b"", source="tasmota", firmware="sonoff")
        with mock.patch.object(identity, "kept_in_sector", return_value=IDENTITY) as kept, \
                mock.patch.object(identity, "from_account", side_effect=AssertionError("not asked")), \
                mock.patch.object(sonoff_firmware, "official_app", return_value=(SONOFF_APP, "eWeLink")) as got, \
                mock.patch.object(output, "say"):
            sonoff.firmware_to_hand(ctx)
        kept.assert_called_once_with(ctx)
        self.assertEqual(got.call_args.args, (ctx, images.kinds.SONOFF_S60, IDENTITY, layouts.SONOFF_DUAL_OTA))

    def test_at_a5_it_is_fetched_and_checked_first(self):
        ctx = self.ctx(b"", source="esphome", firmware="sonoff")
        with mock.patch.object(identity, "from_account", return_value=IDENTITY), \
                mock.patch.object(sonoff_firmware, "official_app", return_value=(SONOFF_APP, "the public copy")) as got, \
                mock.patch.object(output, "say") as said:
            sonoff.firmware_to_hand(ctx)
        self.assertIs(got.call_args.args[2], IDENTITY)
        self.assertIn("the public copy, checked", said.call_args.args[0])
        with mock.patch.object(identity, "from_account", return_value=None), \
                mock.patch.object(sonoff, "identity_counted_on", return_value=True), \
                mock.patch.object(sonoff_firmware, "official_app",
                                  side_effect=sonoff_firmware.FirmwareError("could not be fetched")), \
                self.assertRaisesRegex(errors.Transient, "Nothing has been written"):
            sonoff.firmware_to_hand(ctx)

    def test_at_a5_with_no_identity_to_count_on_the_run_stops(self):
        # Seen in review: an ESPHome of another's, in no account, was sent the
        # helper and given D5's bootloader before R1 found nothing to put
        # Sonoff's firmware together with.
        from tools.autoflash.routes import update
        for source in ("esphome", "committed", "safeboot"):
            with self.subTest(source=source):
                ctx = self.ctx(b"", source=source, firmware="sonoff")
                with mock.patch.object(identity, "from_account", return_value=None), \
                        mock.patch.object(update, "esphome_release", return_value=None), \
                        mock.patch.object(sonoff, "kept_by_a_run_here", return_value=False), \
                        mock.patch.object(sonoff_firmware, "official_app", side_effect=AssertionError("not fetched")), \
                        self.assertRaisesRegex(NothingWritten, "Nothing has been written"):
                    sonoff.firmware_to_hand(ctx)

    def test_at_a5_ewelink_not_reached_is_tried_again_never_taken_for_no_record(self):
        # eWeLink unreachable (ctx.account_devices None) is no device missing
        # from the account: the run stops to be tried again, nothing written;
        # where the identity the device keeps is counted on, it goes on.
        ctx = self.ctx(b"", source="tasmota", firmware="sonoff")
        ctx.account_devices = lambda: None
        with mock.patch.object(identity, "kept_in_sector", return_value=None), \
                mock.patch.object(sonoff_firmware, "official_app", side_effect=AssertionError("not fetched")), \
                self.assertRaisesRegex(errors.Transient, "eWeLink could not be reached.*Nothing has been written"):
            sonoff.firmware_to_hand(ctx)
        ctx = self.ctx(b"", source="esphome", firmware="sonoff")
        ctx.account_devices = lambda: None
        with mock.patch.object(sonoff, "identity_counted_on", return_value=True), \
                mock.patch.object(sonoff_firmware, "official_app", return_value=(SONOFF_APP, "the public copy")), \
                mock.patch.object(output, "say"):
            sonoff.firmware_to_hand(ctx)
        # Chosen, it says so, rather than that the device cannot go back.
        ctx = self.ctx(b"", source="tasmota", firmware="sonoff")
        ctx.account_devices = lambda: None
        with mock.patch.object(identity, "kept_in_sector", return_value=None), \
                self.assertRaisesRegex(errors.Transient, "eWeLink could not be reached"):
            espressif.sonoff_without_backup(ctx, "tasmota")
        self.assertIn("the Sonoff identity the device keeps", espressif.sonoff_without_backup(ctx, "esphome"))

    def test_at_a5_an_identity_kept_on_the_device_is_counted_on(self):
        from tools.autoflash.routes import update
        ctx = self.ctx(b"", source="esphome", firmware="sonoff")
        with mock.patch.object(update, "esphome_release", return_value="4.0.0"):
            self.assertTrue(sonoff.identity_counted_on(ctx, "esphome"))
        with mock.patch.object(update, "esphome_release", side_effect=update.NoAnswer("silent")), \
                mock.patch.object(sonoff, "kept_by_a_run_here", return_value=True):
            self.assertTrue(sonoff.identity_counted_on(ctx, "esphome"))
        with mock.patch.object(sonoff, "kept_by_a_run_here", return_value=True):
            self.assertTrue(sonoff.identity_counted_on(ctx, "safeboot"))
            self.assertFalse(sonoff.identity_counted_on(ctx, "tasmota"))   # its sector read says
            with mock.patch.object(identity, "SIMULATE_NONE", True):   # --simulate-no-identity
                self.assertFalse(sonoff.identity_counted_on(ctx, "safeboot"))


    def test_at_a5_from_a_tasmota_the_partition_wizard_resized_the_account_is_counted_on(self):
        # Its filesystem over the sector that kept the identity, a file's data
        # there now (partition_wizard.py): no identity there, the account's
        # record instead; with none, the run stops, nothing written.
        from tests.autoflash.routes.espressif.test_identity import on_tasmota
        from tests.autoflash.test_plans import tasmota_table
        from tools.espressif.emulator import partition_wizard
        flash = on_tasmota(table=partition_wizard.resized(tasmota_table(), 0xC0000, 0x301FA0),
                           sector=partition_wizard.littlefs_block())
        ctx = self.ctx(flash, source="tasmota", firmware="sonoff")
        with mock.patch.object(identity, "from_account", return_value=IDENTITY) as rebuilt, \
                mock.patch.object(sonoff_firmware, "official_app", return_value=(SONOFF_APP, "eWeLink")) as got, \
                mock.patch.object(output, "say"):
            sonoff.firmware_to_hand(ctx)
        rebuilt.assert_called_once()
        self.assertIs(got.call_args.args[2], IDENTITY)
        self.assertGreater(len(ctx.device.reads), 0)   # the sector was read, and taken for none
        with mock.patch.object(identity, "from_account", return_value=None), \
                mock.patch.object(sonoff_firmware, "official_app", side_effect=AssertionError("not fetched")), \
                self.assertRaisesRegex(NothingWritten, "Nothing has been written"):
            sonoff.firmware_to_hand(ctx)
        # Chosen, it says so first; a BASICR4, whose identity is in its backup
        # alone, stops there, nothing written, with the choices it has.
        with mock.patch.object(identity, "account_record", return_value={"deviceid": "10000e32ab"}):
            self.assertEqual(espressif.sonoff_without_backup(ctx, "tasmota"),
                             "your eWeLink account's record of the device, with Sonoff's official firmware")
        ctx = self.ctx(flash, source="tasmota", firmware="sonoff", device_kind="sonoff-basicr4")
        with mock.patch.object(identity, "kept_in_sector", side_effect=AssertionError("not read")), \
                self.assertRaisesRegex(Abort, "or choose Tasmota or ESPHome here"):
            espressif.sonoff_without_backup(ctx, "tasmota")

class KeptByARunHereTests(Fixture):
    def test_a_run_of_this_device_that_kept_it_says_so(self):
        from tools.autoflash import records, runs
        from tools.autoflash.state import RunState
        ctx = self.ctx(b"", source="esphome", firmware="sonoff")
        ran = self.tmp / "earlier"
        state = RunState.open(ran)
        state.data.setdefault("steps", {})["I1"] = {"result": {"identity_kept": False}}
        state.save()
        with mock.patch.object(runs, "run_directories", return_value=[ran]), \
                mock.patch.object(records, "mac_of_run", return_value=MAC):
            self.assertFalse(sonoff.kept_by_a_run_here(ctx))
            state.data["steps"]["S1"] = {"result": {"identity_kept": True}}
            state.save()
            self.assertTrue(sonoff.kept_by_a_run_here(ctx))
        with mock.patch.object(runs, "run_directories", return_value=[ran]), \
                mock.patch.object(records, "mac_of_run", return_value="12:34:56:00:00:01"):
            self.assertFalse(sonoff.kept_by_a_run_here(ctx))


class PutBackTests(Fixture):
    """R1 with nothing to put Sonoff's firmware together from here
    (sonoff.put_back): never a firmware switched for the person."""

    def ctx(self, flash, **inputs):
        (self.tmp / "run" / "autoflash-state.json").unlink(missing_ok=True)   # each a run of its own
        return super().ctx(flash, **inputs)

    def put_back(self, ctx, *, fallback=None, tasmota=None, answer=None, safeboot=b"\xff", restart=None):
        from tools.autoflash import prompts, routes
        found = SimpleNamespace(name="the helper", read=mock.Mock(return_value=safeboot))
        with mock.patch.object(routes, "go_on_instead") as instead, mock.patch.object(output, "tell") as told, \
                mock.patch.object(output, "say"), \
                mock.patch.object(helper, "fallback_project", return_value=fallback), \
                mock.patch.object(helper, "tasmota_table_under", return_value=tasmota), \
                mock.patch.object(helper, "restart_into", side_effect=restart) as restarted, \
                mock.patch.object(prompts, "ask_choice", return_value=answer) as asked:
            try:
                result = sonoff.put_back(ctx, "no record of it", found)
            except Abort as exc:
                result = exc
        return result, instead, told, restarted, asked

    def test_esphome_whole_beside_the_helper_is_restarted_into(self):
        # Seen in review: this tool's ESPHome written over the person's own,
        # still whole, which the helper falls back to.
        ctx = self.ctx(b"", source="esphome", firmware="sonoff")
        result, instead, told, restarted, asked = self.put_back(ctx, fallback=b"esphome")
        self.assertEqual(result, {"stage_outcome": "stopped", "put_back": "esphome", "by": "restart"})
        restarted.assert_called_once_with(ctx, mock.ANY, "ESPHome")
        instead.assert_called_once_with("R1", "esphome", "installer", steps=[])
        self.assertEqual(ctx.state.input("put_back"), {"came_from": "esphome", "why": "no record of it",
                                                        "by": "restart"})
        self.assertEqual(ctx.state.input("firmware"), "esphome")
        asked.assert_not_called()
        self.assertIn("no record", told.call_args_list[0].args[0])

    def test_a_restart_into_esphome_that_fails_leaves_the_run_on_r1(self):
        # Seen in review: the route was set to ESPHome, nothing left to do,
        # before the restart that did not go.
        ctx = self.ctx(b"", source="esphome", firmware="sonoff")
        with self.assertRaises(OSError):
            self.put_back(ctx, fallback=b"esphome", restart=OSError("network unreachable"))
        self.assertIsNone(ctx.state.input("put_back"))
        self.assertEqual(ctx.state.input("firmware"), "sonoff")

    def test_from_tasmota_its_safeboot_whole_it_is_handed_back_its_settings_kept(self):
        # The user's choice: Tasmota's own settings, not the template's, where
        # nothing of Sonoff's layout is written over the safeboot yet.
        from tools.autoflash import routes
        from tools.autoflash.routes import update
        ctx = self.ctx(b"", source="tasmota", firmware="sonoff")
        result, instead, _, restarted, asked = self.put_back(ctx, tasmota=b"table", safeboot=b"\xe9")
        self.assertEqual(result, {"stage_outcome": "stopped", "put_back": "tasmota", "by": update.HANDED_BACK})
        instead.assert_called_once_with("R1", "tasmota", "installer", steps=espressif.HAND_BACK_STEPS)
        self.assertEqual([step for step, _, _ in espressif.HAND_BACK_STEPS], ["T2", "U5", "U6"])
        self.assertEqual(ctx.state.input("update_to"), espressif.published_version(images.kinds.SONOFF_S60, "tasmota"))
        # Carried on here, the run takes the same way on.
        self.assertEqual(routes.route_source(ctx.state), update.THROUGH_HELPER)
        self.assertEqual([step for step, _, _ in routes.steps_for("tasmota", routes.route_source(ctx.state),
                                                                 espressif)][-3:], ["T2", "U5", "U6"])
        restarted.assert_not_called()
        asked.assert_not_called()
        # Sonoff's layout begun over the safeboot: Tasmota written again.
        ctx = self.ctx(b"", source="tasmota", firmware="sonoff")
        result, instead, *_ = self.put_back(ctx, tasmota=b"table", safeboot=b"\x00")
        instead.assert_called_once_with("R1", "tasmota", "installer", steps=espressif.HELPER_STEPS["tasmota"])
        # Carried on here, the way the move goes on, no backup read again.
        self.assertEqual(routes.route_source(ctx.state), update.PUT_BACK)
        self.assertEqual([step for step, _, _ in routes.steps_for("tasmota", update.PUT_BACK, espressif)],
                         ["A0", "A3", "A5", "L2", "D5", "S1", "F2", "F4", "H1"])

    def test_esphome_no_longer_whole_and_tasmota_go_back_through_the_helper(self):
        for came, fallback in (("esphome", None), ("tasmota", None)):
            with self.subTest(came=came):
                ctx = self.ctx(b"", source=came, firmware="sonoff")
                result, instead, _, restarted, asked = self.put_back(ctx, fallback=fallback)
                instead.assert_called_once_with("R1", came, "installer", steps=espressif.HELPER_STEPS[came])
                self.assertEqual(result, {"stage_outcome": "stopped", "put_back": came})
                self.assertEqual((ctx.state.input("firmware"), ctx.state.input("source")), (came, "installer"))
                self.assertEqual(ctx.state.input("put_back"), {"came_from": came, "why": "no record of it"})
                restarted.assert_not_called()
                asked.assert_not_called()

    def test_part_way_from_sonoffs_firmware_the_person_is_asked(self):
        # It went on to Tasmota by itself before.
        ctx = self.ctx(b"", source="installer", firmware="sonoff")
        result, instead, _, _, asked = self.put_back(ctx, fallback=b"esp32_fw", answer=0)
        self.assertIsInstance(result, Abort)
        self.assertIn("Nothing more has been written", str(result))
        instead.assert_not_called()
        self.assertEqual(ctx.state.input("firmware"), "sonoff")
        ctx = self.ctx(b"", source="installer", firmware="sonoff")
        result, instead, _, _, asked = self.put_back(ctx, fallback=b"esp32_fw", answer=2)
        self.assertEqual(asked.call_args.args, ("Where should it go from here", [label for _, label in sonoff.GO_ON]))
        instead.assert_called_once_with("R1", "esphome", "installer", steps=espressif.HELPER_STEPS["esphome"])
        self.assertEqual(ctx.state.input("put_back"), {"came_from": "sonoff", "why": "no record of it",
                                                        "chosen": True})

    def test_a_basicr4_is_never_put_back_by_itself(self):
        # Its identity is in its backup alone, on the first computer: asked,
        # finish there or choose here, even moved from Tasmota.
        ctx = self.ctx(b"", source="tasmota", firmware="sonoff", device_kind="sonoff-basicr4")
        result, instead, _, _, asked = self.put_back(ctx, answer=0)
        self.assertIsInstance(result, Abort)
        self.assertIn("only in its backup, on the computer that first converted it", str(result))
        self.assertIn(sonoff.ONLY_THERE, asked.call_args.kwargs["help_lines"])
        instead.assert_not_called()

    def test_a_move_carried_on_goes_back_to_what_it_came_from(self):
        from tools.autoflash import run_record
        ctx = self.ctx(b"", source="installer", firmware="sonoff",
                       **{run_record.CARRIED: {"run": "r", "begun": "2026-11-25", "came_from": "esphome"}})
        result, instead, *_ = self.put_back(ctx)
        self.assertEqual(result["put_back"], "esphome")
        instead.assert_called_once_with("R1", "esphome", "installer", steps=espressif.HELPER_STEPS["esphome"])

    def test_with_no_record_where_it_came_from_is_read_off_the_device(self):
        # --firmware changed the run's target and the record was left out: it
        # defaulted to Tasmota.
        ctx = self.ctx(b"", source="installer", firmware="sonoff")
        result, instead, *_ = self.put_back(ctx, tasmota=b"table")
        instead.assert_called_once_with("R1", "tasmota", "installer", steps=espressif.HELPER_STEPS["tasmota"])
        self.assertEqual(ctx.state.input("came_from"), "tasmota")

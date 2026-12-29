"""Each family's backup step and first writes, through the stand-in for its
installer: Sonoff's settings read off the device where the backup is not of
this run, and at another start of the installer, and never taken for whole
where they are not. A made-up device throughout: no firmware is here."""

import contextlib
import dataclasses
import hashlib
import os
import stat
import urllib.error
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.routes.beken.test_helper import BekenHelperTestCase
from tests.autoflash.routes.esp8266.test_helper import Esp8266HelperTestCase
from tests.autoflash.routes.espressif.test_helper import WRITE_RECORD, HelperTestCase
from tests.autoflash.routes.espressif.test_sonoff_firmware import app_image
from tests.autoflash.test_records import efuse_with_mac
from tests.autoflash.test_sonoff_kept import PRIVATE, beken_region, esp8266_flash, flash_of, goes_off
from tools.autoflash import errors, failures, helper_protocol, hostsys, kinds, output, records, run_record, sonoff_kept
from tools.autoflash.routes.beken import helper as beken, images as beken_images
from tools.autoflash.routes.esp8266 import helper as esp8266, images as esp8266_images
from tools.autoflash.routes.espressif import helper as espressif, installer
from tools.autoflash.state import ATTEMPTED, RunState
from tools.beken import ef40
from tools.espressif import esp8266_settings, flashmap, layouts

BEFORE, NOW, LATER = 3000, 5000, 7000   # relay 1's inching as the backup has it, as it is, and changed once more (ms)


class Settings:
    """The tests every family has, given its stand-in (`device`, its installer
    served at `host`): its `kind`, the module whose backup step it is (`routes`),
    `goes_off(width)`, which sets relay 1's inching in the flash, `written_over()`,
    a step having begun on Sonoff's firmware, and `first`, a step after the backup
    that writes over it first."""

    def begin(self, **inputs):
        """The run set up, the device having its settings as they are now, and a
        backup from before of the ones it had."""
        self.boot = "0000000000000001"
        info = self.device.info
        self.device.info = lambda: "\n".join(line for line in info().splitlines() if not line.startswith("boot id")) \
            + f"\nboot id: {self.boot}\n"
        for key, value in {"device_kind": self.kind.key, "firmware": "esphome", "source": "sonoff", **inputs}.items():
            self.ctx.state.set_input(key, value)
        self.ctx.args = SimpleNamespace(no_backup=False, wifi=False)
        self.goes_off(NOW)
        self.read = []
        whole = helper_protocol.Helper.read_checked

        def read_checked(helper, at, length, *tries):
            self.read.append((at, length))
            return whole(helper, at, length, *tries)
        for patch in (mock.patch.object(helper_protocol.Helper, "read_checked", read_checked),
                      mock.patch.object(sonoff_kept.time, "sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def backed_up(self, width=BEFORE):
        folder = records.backup_dir(self.ctx.state.input("device_mac"))
        folder.mkdir(parents=True)
        files = {"espressif": ("flash.bin", "efuse.bin"), "esp8266": ("flash.bin", records.ESP8266_MANIFEST),
                 "beken": (records.BEKEN_BACKUP_BIN, records.BEKEN_MANIFEST)}[self.kind.family]
        for name, data in zip(files, (flash_of(self.kind, width), b"{}")):
            (folder / name).write_bytes(data)
            (folder / name).chmod(0o400)
        records.remember_device(self.ctx.state.input("device_mac"), backed_up="2026-12-01")
        return folder

    @contextlib.contextmanager
    def left_as_it_is(self, folder):
        """The backup's files the same before and after, none added, none writable."""
        def files():
            return {path.name: (hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns,
                                stat.S_IMODE(path.stat().st_mode)) for path in folder.iterdir()}
        before = files()
        yield
        self.assertEqual(files(), before)
        self.assertEqual({mode for _, _, mode in before.values()}, {0o400})

    def back_up(self):
        return self.routes.step_backup(self.ctx)["outcome"]

    def has(self):
        """Relay 1's inching as the run goes by it (ms), and where it is from."""
        found = goes_off(self.kind, sonoff_kept.found(self.ctx))
        return found and found.get(1), sonoff_kept.source(self.ctx)

    def settings_read(self):
        """The ranges read for the settings, as each span in parts makes them."""
        each = helper_protocol.READ_RANGE
        parts = [(at, min(each, start + length - at)) for start, length in sonoff_kept.spans(self.kind)
                 for at in range(start, start + length, each)]
        return self.read == parts

    def test_with_a_backup_from_before_they_are_read_off_the_device(self):
        self.begin()
        with self.left_as_it_is(self.backed_up()):
            self.assertEqual(self.back_up(), "existing")
        self.assertEqual(self.has(), (NOW, sonoff_kept.DEVICE))
        self.assertTrue(self.settings_read(), self.read)   # and nothing else

    def test_with_none_wanted_they_are_read_all_the_same(self):
        self.begin()
        self.ctx.args.no_backup = True
        self.assertEqual(self.back_up(), "not wanted")
        self.assertEqual(self.has(), (NOW, sonoff_kept.DEVICE))
        self.assertIsNone(records.find_backup(self.ctx.state.input("device_mac")))

    def test_with_the_backup_just_taken_nothing_more_is_read(self):
        self.begin()
        with mock.patch.object(sonoff_kept, "of_device", side_effect=AssertionError("read again")):
            self.assertEqual(self.back_up(), "saved")
            self.write_over()
        self.assertEqual(self.has(), (NOW, sonoff_kept.BACKUP))
        # The step done again, the device back on Sonoff's firmware meanwhile: the backup is no longer of now.
        self.goes_off(LATER)
        self.boot = "0000000000000002"
        self.assertEqual(self.back_up(), self.done_again)
        self.assertEqual(self.has(), (LATER, sonoff_kept.DEVICE))

    def test_a_backup_just_taken_is_gone_by_though_the_installer_does_not_say_its_start(self):
        # Nothing to stop for: the next step asks again, and reads them then.
        self.begin()
        self.backed_up()
        with mock.patch.object(helper_protocol, "boot_of", side_effect=helper_protocol.NoAnswer("gone")):
            self.assertIsNotNone(self.routes_helper.hold_settings(self.ctx, saved=True))
        self.assertEqual(self.has(), (BEFORE, sonoff_kept.BACKUP))
        self.write_over()
        self.assertEqual(self.has(), (NOW, sonoff_kept.DEVICE))

    def test_what_is_read_is_put_where_it_was_and_the_rest_left_blank(self):
        self.begin()
        with mock.patch.object(sonoff_kept, "of_flash") as parsed:
            sonoff_kept.of_device(self.kind, helper_protocol.Helper(self.host))
        (_, flash), start = parsed.call_args.args, records.BEKEN_REGION[0] if self.kind.family == "beken" else 0
        blank = bytearray(b"\xff" * len(flash))
        for at, length in sonoff_kept.spans(self.kind):
            blank[at - start:at - start + length] = self.device.flash[at:at + length]
        self.assertEqual(flash, bytes(blank))
        self.assertEqual(len(flash), records.BEKEN_REGION[1] if start else max(map(sum, sonoff_kept.spans(self.kind))))

    done_again = "saved"   # how the run's own backup went, as it stands

    def write_over(self):
        """The first step that writes over Sonoff's firmware, as far as it goes before it."""
        self.routes_helper.hold_settings(self.ctx, helper_protocol.Helper(self.host))

    def test_changed_once_more_before_the_run_is_carried_on_they_are_read_again(self):
        # Switched off and on, the device was back on Sonoff's firmware, and the installer sent to it again.
        self.begin()
        self.backed_up()
        self.back_up()
        self.goes_off(LATER)
        self.write_over()
        self.assertEqual(self.has(), (NOW, sonoff_kept.DEVICE), "the same start of the installer: not asked again")
        self.boot = "0000000000000002"
        self.ctx.state = RunState(self.ctx.state.path)   # as the next start of the tool has it
        self.write_over()
        self.assertEqual(self.has(), (LATER, sonoff_kept.DEVICE))

    def test_a_helper_that_does_not_say_its_start_is_asked_again(self):
        self.begin()
        self.boot = ""
        self.backed_up()
        self.back_up()
        self.goes_off(LATER)
        self.write_over()
        self.assertEqual(self.has(), (LATER, sonoff_kept.DEVICE))

    def test_going_back_to_sonoffs_firmware_reads_none(self):
        self.begin(firmware="sonoff")
        self.backed_up()
        self.back_up()
        self.assertEqual((self.read, sonoff_kept.source(self.ctx)), ([], None))

    def test_a_kind_with_none_to_carry_reaches_no_installer_for_them(self):
        self.begin()
        self.backed_up()
        kind = dataclasses.replace(self.kind, inching="", interlock=False, motor_mode=False)
        with mock.patch.object(kinds, "of_run", return_value=kind):
            self.device.requests.clear()
            self.assertIsNone(self.routes_helper.hold_settings(self.ctx))
        self.assertEqual(self.device.requests, [])

    def test_a_move_reads_none(self):
        for source in ("esphome", "tasmota", "openbeken"):
            self.begin(source=source)
            self.backed_up() if source == "esphome" else None
            self.device.requests.clear()
            self.assertIsNone(self.routes_helper.hold_settings(self.ctx))
            self.assertEqual((self.device.requests, sonoff_kept.source(self.ctx)), ([], None))

    def test_begun_on_the_installer_it_is_known_to_come_from_sonoffs_firmware(self):
        # So what was read is given to the firmware to come, not only said (inching.came_from).
        self.begin(source="installer")
        self.backed_up()
        self.back_up()
        self.assertEqual(self.has(), (NOW, sonoff_kept.DEVICE))
        self.assertEqual(run_record.came_from_of(self.ctx.state), "sonoff")

    def test_a_read_that_fails_every_time_stops_the_run_and_one_begun_again_reads_them(self):
        self.begin()
        folder = self.backed_up()
        flash = bytes(self.device.flash)
        read, reached = helper_protocol.Helper.read, []
        reach = installer.reach_bridge.side_effect
        installer.reach_bridge.side_effect = lambda *args, **kwargs: reached.append(1) or reach(*args, **kwargs)
        spans = sonoff_kept.spans(self.kind)

        def spoilt(helper, at, length):
            data = read(helper, at, length)
            return data if not any(start <= at < start + size for start, size in spans) else bytes(length)
        with self.left_as_it_is(folder), mock.patch.object(helper_protocol.Helper, "read", spoilt), \
                self.assertRaises(errors.CutOff) as stopped:
            self.back_up()
        self.assertGreaterEqual(len(reached), sonoff_kept.TRIES)
        said = str(stopped.exception)
        why = f"the read stopped at 0x{spans[0][0]:x}: it arrived other than the device has it"
        self.assertEqual(said, sonoff_kept.NOT_READ.format(why=why) + self.stops)
        self.assertEqual(failures.class_of(stopped.exception), "device-lost")
        said = [call.args[0] for call in sonoff_kept.output.say.call_args_list]
        self.assertEqual(said.count(sonoff_kept.TRYING_AGAIN.format(why=why)), sonoff_kept.TRIES - 1)
        self.assertIsNone(sonoff_kept.source(self.ctx))
        self.assertEqual(self.without_record(bytes(self.device.flash)), self.without_record(flash))
        self.back_up()
        self.assertEqual(self.has(), (NOW, sonoff_kept.DEVICE))

    def test_one_that_fails_once_is_read_again(self):
        self.begin()
        self.backed_up()
        self.device.fail = [("/flash", helper_protocol.FAILED)] * helper_protocol.TRIES * 2
        self.back_up()
        self.assertEqual(self.has(), (NOW, sonoff_kept.DEVICE))

    def told(self):
        """How many times the run told that it reads them (output.SETTINGS_READ)."""
        with mock.patch.object(sonoff_kept, "output", mock.Mock(SETTINGS_READ=output.SETTINGS_READ)) as said, \
                contextlib.suppress(errors.CutOff):
            self.back_up()
        return said.event.call_args_list.count(mock.call("phase", phase=output.SETTINGS_READ))

    def test_each_try_at_reading_them_is_told_and_a_run_that_reads_none_tells_nothing(self):
        self.begin()
        self.assertEqual(self.told(), 0, "with the backup just taken")
        self.boot = "0000000000000002"
        self.assertEqual(self.told(), 1)
        self.assertEqual(self.told(), 0, "held to one start of the installer")
        self.boot = "0000000000000003"
        with mock.patch.object(sonoff_kept, "of_device", side_effect=helper_protocol.HelperError("cut off")):
            self.assertEqual(self.told(), sonoff_kept.TRIES)

    def without_record(self, flash):
        """`flash` without the run's record, which is the installer's own."""
        at = helper_protocol.record_place(helper_protocol.parse_info(self.device.info()))
        return flash[:at] + flash[at + run_record.SIZE:]

    def test_nothing_private_is_in_the_runs_state_or_the_log_of_it(self):
        self.begin()
        self.backed_up()
        self.back_up()
        self.has()
        state = self.ctx.state.path.read_text(encoding="utf-8")
        said = repr([call.args for each in (sonoff_kept.output.say, sonoff_kept.output.tell, sonoff_kept.output.log_only)
                     for call in each.call_args_list])
        kept = repr(sonoff_kept.found(self.ctx))
        for private in PRIVATE.values():
            for where in (state, said, kept):
                self.assertNotIn(private[:8], where)
                self.assertNotIn(private[:8].encode().hex(), where)


class NotWhole(Settings):
    """The same, and what a family whose settings a step writes over has besides."""

    def test_a_step_that_writes_over_it_begun_reads_none(self):
        self.begin()
        self.backed_up()
        self.ctx.state.mark(self.first, ATTEMPTED)
        self.assertEqual(self.back_up(), "not taken")
        self.assertEqual((self.read, sonoff_kept.source(self.ctx)), ([], None))

    def test_written_over_the_backups_are_gone_by_and_it_is_said(self):
        self.begin()
        folder = self.backed_up()
        self.written_over()
        with self.left_as_it_is(folder):
            self.back_up()
        self.assertEqual(self.read, [])
        self.assertEqual(self.has(), (BEFORE, sonoff_kept.EARLIER))
        (said,) = sonoff_kept.left_to_say(self.ctx)
        self.assertEqual(said, sonoff_kept.ONLY_KNOWN.format(what="inching", by="its Sonoff backup of 2026-12-01",
                                                             why=sonoff_kept.GONE))

    def test_written_over_once_read_what_was_read_is_kept(self):
        # Carried on after a step that writes was cut off: another start, and no Sonoff's to read.
        self.begin()
        self.backed_up()
        self.back_up()
        self.boot = "0000000000000002"
        self.written_over()
        self.goes_off(LATER)
        self.write_over()
        self.assertEqual(self.has(), (NOW, sonoff_kept.DEVICE))
        self.assertEqual(sonoff_kept.left_to_say(self.ctx), [])

    def recorded(self, kept=NOW, **changes):
        """Another run's record on the device, with Sonoff's settings as that run read them (`kept`), or none."""
        options = {} if kept is None else {
            run_record.SONOFFS: sonoff_kept.to_json(sonoff_kept.of_flash(self.kind, flash_of(self.kind, kept)))}
        found = run_record.Record(**{
            "kind": self.kind.key, "firmware": "esphome", "chip": self.kind.chip, "flash_size": len(self.device.flash),
            "mac_sha256": run_record.mac_sha256(self.ctx.state.input("device_mac")), "run": "earlier",
            "begun": "2026-12-20", "options": options, "table_sha256": self.device.table(), **changes})
        at = helper_protocol.record_place(helper_protocol.parse_info(self.device.info()))
        self.device.flash[at:at + run_record.SIZE] = run_record.encode(found, 1).ljust(run_record.SIZE, b"\xff")
        return found

    def test_written_over_the_devices_record_is_gone_by_whether_its_run_is_carried_on_or_not(self):
        # Seen by review: on another computer, or begun anew, the run had only its own older backup, or nothing.
        for backup in (True, False):
            self.begin(source="installer")
            self.backed_up() if backup else None
            self.ctx.args.no_backup = not backup
            self.recorded()
            self.written_over()
            self.goes_off(LATER)   # what is left there is not to be taken
            self.back_up()
            with self.subTest(backup=backup):
                self.assertEqual(self.has(), (NOW, sonoff_kept.RECORD))
                self.assertEqual(sonoff_kept.left_to_say(self.ctx), [])
                self.assertEqual(run_record.came_from_of(self.ctx.state), "sonoff")
            # And its own record of the run has them for the next, whatever was written before they were read.
            self.assertEqual(self.on_the_device().run, self.ctx.state.data["run_id"])
            self.assertEqual(goes_off(self.kind, sonoff_kept.from_json(self.on_the_device().options[run_record.SONOFFS])), {1: NOW})
            self.ctx.state = RunState.open(self.tmp / f"next-{backup}")
            self.ctx.state.set_input("device_mac", "12:34:56:ab:cd:ef")

    def on_the_device(self):
        at = helper_protocol.record_place(helper_protocol.parse_info(self.device.info()))
        return run_record.latest(bytes(self.device.flash[at:at + run_record.SIZE]))[2]

    def test_a_record_without_them_is_read_safely_and_the_backup_gone_by(self):
        # As one an earlier form of the tool wrote.
        self.begin(source="installer")
        self.backed_up()
        self.recorded(kept=None)
        self.written_over()
        self.back_up()
        self.assertEqual(self.has(), (BEFORE, sonoff_kept.EARLIER))
        self.assertEqual(len(sonoff_kept.left_to_say(self.ctx)), 1)

    def test_a_record_of_another_device_is_not_gone_by(self):
        self.begin(source="installer")
        self.backed_up()
        self.recorded(mac_sha256=run_record.mac_sha256("12:34:56:ab:cd:00"))
        self.written_over()
        self.back_up()
        self.assertEqual(self.has(), (BEFORE, sonoff_kept.EARLIER))
        self.assertNotIn(run_record.SONOFFS, self.on_the_device().options)

    def test_one_of_a_run_that_is_over_is_gone_by_too_where_the_installer_never_left(self):
        # Written complete before a restart that did not come.
        self.begin(source="installer")
        self.backed_up()
        self.recorded(status=run_record.COMPLETE)
        self.written_over()
        self.back_up()
        self.assertEqual(self.has(), (NOW, sonoff_kept.RECORD))

    def test_another_runs_record_is_later_than_what_this_one_read(self):
        # Carried on here after another computer took the device over, the owner having changed it between.
        self.begin()
        self.backed_up()
        self.back_up()
        self.recorded(kept=LATER)
        self.boot = "0000000000000002"
        self.written_over()
        self.write_over()
        self.assertEqual(self.has(), (LATER, sonoff_kept.RECORD))

    def test_a_record_that_cannot_be_read_stops_the_run_and_is_never_taken_for_none(self):
        self.begin(source="installer")
        self.backed_up()
        self.recorded()
        self.written_over()
        place, read, lost = helper_protocol.record_place(helper_protocol.parse_info(self.device.info())), \
            helper_protocol.Helper.read, []

        def cut_off(helper, at, length):
            if at == place:
                lost.append(at)
                raise helper_protocol.NoAnswer("gone")
            return read(helper, at, length)
        with mock.patch.object(helper_protocol.Helper, "read", cut_off), self.assertRaises(errors.CutOff) as stopped:
            self.back_up()
        self.assertEqual(len(lost), sonoff_kept.TRIES)
        self.assertEqual(str(stopped.exception), sonoff_kept.NOT_READ.format(why="gone") + sonoff_kept.NO_MORE_WRITTEN)
        self.assertIsNone(sonoff_kept.source(self.ctx))

    def test_nothing_is_written_over_them_until_the_devices_record_has_them(self):
        self.begin()
        self.backed_up()
        self.back_up()
        self.device.fail = [("/write", helper_protocol.UNSAFE)] * 4
        self.goes_off(LATER)
        self.boot = "0000000000000002"
        with self.assertRaisesRegex(errors.Transient, "the device's record of this run, .* was not written"):
            self.routes_helper.before_writing_over(self.ctx, helper_protocol.Helper(self.host))
        self.device.fail = []
        self.routes_helper.before_writing_over(self.ctx, helper_protocol.Helper(self.host))
        self.assertEqual(goes_off(self.kind, sonoff_kept.from_json(self.on_the_device().options[run_record.SONOFFS])), {1: LATER})

    def test_not_asked_whether_they_are_whole_is_never_taken_for_written_over(self):
        self.begin()
        self.backed_up()
        with mock.patch.object(helper_protocol, "fallback_address", side_effect=helper_protocol.NoAnswer("gone")), \
                self.assertRaises(errors.CutOff) as stopped:
            self.back_up()
        self.assertEqual(str(stopped.exception), sonoff_kept.NOT_READ.format(why="gone") + sonoff_kept.NO_MORE_WRITTEN)
        self.assertIsNone(sonoff_kept.source(self.ctx))


class EspressifTests(NotWhole, HelperTestCase):
    kind, routes, routes_helper, first, stops = kinds.SONOFF_S60, installer, espressif, "D5", sonoff_kept.STILL_SONOFFS

    def begin(self, **inputs):
        app = bytearray(b"\xe9" * 0x200)
        app[80:112] = b"esp32_fw".ljust(32, b"\0")
        self.sonoffs = layouts.SONOFF_DUAL_OTA.ota[0]
        self.device.flash[self.sonoffs:self.sonoffs + len(app)] = app
        super().begin(**inputs)
        patch = mock.patch.object(espressif, "write_record", WRITE_RECORD)
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(installer, "bridge_info", return_value={})
        patch.start()
        self.addCleanup(patch.stop)

    def goes_off(self, width):
        flash = flash_of(self.kind, width)
        partition = flashmap.nvs(flash)
        layout = layouts.SONOFF_DUAL_OTA
        data = flash[partition.offset:partition.offset + partition.size].ljust(layout.nvs_size, b"\xff")
        self.device.flash[layout.nvs:layout.nvs + layout.nvs_size] = data[:layout.nvs_size]

    def backed_up(self, width=BEFORE):
        folder = super().backed_up(width)
        efuse = folder / "efuse.bin"
        efuse.chmod(0o600)
        efuse.write_bytes(efuse_with_mac(self.ctx.state.input("device_mac")))
        efuse.chmod(0o400)
        path = folder / "flash.bin"   # with the table its layout has, which C3 checks
        path.chmod(0o600)
        flash = bytearray(path.read_bytes().ljust(0x400000, b"\xff"))
        path.write_bytes(self.table_in(flash, width))
        path.chmod(0o400)
        return folder

    @staticmethod
    def table_in(flash, width):
        layout, made = layouts.SONOFF_DUAL_OTA, flash_of(kinds.SONOFF_S60, width)
        partition = flashmap.nvs(made)
        flash[layout.sonoff_table_at:layout.sonoff_table_at + len(layout.table)] = layout.table
        flash[layout.nvs:layout.nvs + layout.nvs_size] = made[partition.offset:partition.offset + partition.size].ljust(
            layout.nvs_size, b"\xff")[:layout.nvs_size]
        return bytes(flash)

    def written_over(self):
        """S1's or I1's first write over Sonoff's app."""
        self.device.others.clear()
        self.device.flash[self.sonoffs:self.sonoffs + 0x1000] = b"\xff" * 0x1000

    def test_d5_done_a_run_begun_anew_reads_them_off_the_device(self):
        # Seen by review: the record says Sonoff's firmware is written over, by its bootloader alone, and the
        # settings were taken for gone with it: a Dual R3 in motor mode was given two relays.
        for backup in (True, False):
            self.begin(source="installer")
            self.backed_up() if backup else None
            self.ctx.args.no_backup = not backup
            self.recorded(kept=BEFORE, sonoff_whole=False)
            self.goes_off(LATER)
            self.back_up()
            with self.subTest(backup=backup):
                self.assertEqual(self.has(), (LATER, sonoff_kept.DEVICE))
                self.assertFalse(self.on_the_device().sonoff_whole, "and no backup may be taken for whole")
            self.ctx.state = RunState.open(self.tmp / f"next-{backup}")
            self.ctx.state.set_input("device_mac", "12:34:56:ab:cd:ef")

    def replacing(self, flash, version=(4, 4, 7)):
        """The installer an earlier release's of `version`, replaced over Sonoff's slot as this one is reached, `flash`
        what it gives of the whole flash, or the error it gives in its place."""
        def upload(*_args, **_kwargs):
            self.uploaded.append(self.read_before)
            self.device.flash[self.sonoffs:self.sonoffs + 0x200] = b"\xe9 the helper".ljust(0x200, b"\0")
            other = layouts.SONOFF_DUAL_OTA.ota[1]
            self.device.flash[other + 80:other + 112] = b"autoflash_bridge".ljust(32, b"\0")
            self.device.others = {1}
            self.device.running, self.device.selected = 0, 1
            self.device.own = (self.sonoffs, self.sonoffs + 0x90000)

        def read_dump(host, progress=None, kept=None):
            self.read_before += 1
            if isinstance(flash, Exception):
                raise flash
            return flash, b"", {}
        self.uploaded, self.read_before = [], 0
        return (mock.patch.object(espressif, "upload_helper", upload), mock.patch.object(espressif.time, "sleep"),
                mock.patch.object(espressif.dump_stock_flash, "read_dump", read_dump),
                mock.patch.object(helper_protocol.Helper, "version", lambda _: (5, 0, 0) if self.uploaded else version))

    def whole_flash(self, project="esp32_fw"):
        """The device's flash with an app that verifies in Sonoff's slot."""
        flash, app = bytearray(self.table_in(bytearray(b"\xff" * 0x400000), LATER)), app_image(project)
        at = layouts.SONOFF_DUAL_OTA.ota[0]
        flash[at:at + len(app)] = app
        return bytes(flash)

    def held_through(self, flash):
        self.begin()
        records.find_backup(self.ctx.state.input("device_mac")) or self.backed_up()
        with contextlib.ExitStack() as stack:
            for patch in self.replacing(flash):
                stack.enter_context(patch)
            self.back_up()
            espressif.before_writing_over(self.ctx, espressif.reach(self.ctx))   # D5's
        self.assertEqual(self.uploaded, [self.read_before], "read before it was replaced, and never after")
        return self.has()

    def test_an_earlier_releases_installer_is_read_through_before_it_is_replaced(self):
        # Seen by review: they were taken for gone, and never read, though the device had them still.
        self.assertEqual(self.held_through(self.whole_flash()), (LATER, sonoff_kept.DEVICE))
        self.assertFalse(self.on_the_device().sonoff_whole, "C3's record says nothing of Sonoff's is whole that is not")
        self.assertIn(run_record.SONOFFS, self.on_the_device().options)

    def test_one_that_cannot_read_is_replaced_all_the_same_and_that_said_as_the_reason(self):
        missing = urllib.error.HTTPError("http://192.0.2.50/flash", 404, "Not Found", {}, None)
        self.assertEqual(self.held_through(missing), (BEFORE, sonoff_kept.EARLIER))
        self.assertEqual(sonoff_kept.left_to_say(self.ctx), [sonoff_kept.ONLY_KNOWN.format(
            what="inching", by="its Sonoff backup of 2026-12-01", why=sonoff_kept.TOO_OLD)])

    def test_one_with_other_firmware_in_sonoffs_slot_has_none_to_read(self):
        self.assertEqual(self.held_through(self.whole_flash("tasmota")), (BEFORE, sonoff_kept.EARLIER))
        self.assertIn(sonoff_kept.GONE, sonoff_kept.left_to_say(self.ctx)[0])

    def test_one_whose_read_fails_every_time_stops_the_run_nothing_replaced(self):
        with self.assertRaises(errors.CutOff) as stopped:
            self.held_through(OSError("timed out"))
        self.assertEqual((self.uploaded, self.read_before), ([], sonoff_kept.TRIES))
        self.assertEqual(str(stopped.exception), sonoff_kept.NOT_READ.format(why="timed out") + sonoff_kept.NO_MORE_WRITTEN)

    def test_with_the_backup_just_taken_through_it_it_is_not_read_again(self):
        self.begin()
        self.backed_up()
        with contextlib.ExitStack() as stack:
            for patch in self.replacing(AssertionError("read again")):
                stack.enter_context(patch)
            espressif.hold_settings(self.ctx, saved=True)
        self.assertEqual(self.has(), (BEFORE, sonoff_kept.BACKUP))

    def test_sonoffs_app_the_next_start_is_whole_whatever_a_record_says(self):
        def whole():
            return espressif.holds_sonoffs(self.ctx, helper_protocol.Helper(self.host))
        self.begin()
        self.assertTrue(whole())
        for sonoff_whole in (True, False):   # False: D5's, which leaves both app and settings
            self.recorded(sonoff_whole=sonoff_whole)
            self.assertTrue(whole())
        self.device.others.clear()   # S1's first write over Sonoff's app, whatever the record says
        self.assertFalse(whole())
        self.recorded(sonoff_whole=True)
        self.assertFalse(whole())
        self.device.others.add(0)
        # ESPHome beside the installer, which left Sonoff's settings where they were.
        self.device.flash[self.sonoffs + 80:self.sonoffs + 112] = b"esphome".ljust(32, b"\0")
        self.assertFalse(whole())
        self.device.flash[self.sonoffs + 80:self.sonoffs + 112] = b"esp32_fw".ljust(32, b"\0")
        self.assertTrue(whole())
        self.ctx.state.set_input("source", "esphome")   # a move
        self.assertFalse(whole())

    def test_each_step_that_writes_over_it_reads_again_and_records_first(self):
        # Seen possible after D5: Sonoff's firmware starts again, and its update erases the installer's slot, the
        # record with it. S1 then wrote over Sonoff's settings on a device whose record said nothing of it.
        steps = {"D5": (espressif.step_bootloader, {}), "I1": (espressif.step_esphome_install, {}),
                 "S1": (espressif.step_tasmota_layout, {"firmware": "tasmota"})}
        self.begin()
        self.backed_up()
        self.ctx.manifest_path = None
        for number, (step, (run, inputs)) in enumerate(steps.items(), 2):
            with self.subTest(step):
                self.back_up()
                for key, value in inputs.items():
                    self.ctx.state.set_input(key, value)
                self.goes_off(LATER + number * 1000)
                self.boot = f"000000000000000{number}"
                at = self.device.own[1] + espressif.RECORD_PAST_IMAGE
                self.device.flash[at:at + run_record.SIZE] = b"\xff" * run_record.SIZE
                self.device.writes.clear()

                class Stop(Exception):
                    pass
                with mock.patch.object(espressif, "run_plan", side_effect=Stop), \
                        mock.patch.object(espressif, "on_tasmota_safeboot", return_value=False), \
                        mock.patch.object(espressif, "esphome_bootloader_on", return_value=True), \
                        mock.patch.object(espressif.images, "esphome_image", return_value=b"\xe9" * 0x2000), \
                        mock.patch.object(espressif, "load_manifest", return_value={}), \
                        mock.patch.object(espressif, "artifact_bytes", return_value=b"\xe9"), \
                        mock.patch.object(espressif, "tasmota_settings_nvs", return_value=b""), \
                        mock.patch.object(espressif.plans, "tasmota_beside_helper"), self.assertRaises(Stop):
                    run(self.ctx)
                self.assertEqual(self.has(), (LATER + number * 1000, sonoff_kept.DEVICE))
                self.assertEqual([written[0] for written in self.device.writes], [at])
                self.assertFalse(run_record.latest(bytes(self.device.flash[at:at + run_record.SIZE]))[2].sonoff_whole)

    def test_the_basicr4s_table_is_read_where_its_firmware_reads_it(self):
        layout = layouts.SONOFF_BASICR4
        self.assertEqual(sonoff_kept.spans(kinds.SONOFF_BASICR4), ((0xC000, 0x1000), (layout.nvs, layout.nvs_size)))


class Esp8266Tests(NotWhole, Esp8266HelperTestCase):
    kind, routes, routes_helper, first, stops = kinds.SONOFF_S20, esp8266, esp8266, "L1", sonoff_kept.STILL_SONOFFS

    def begin(self, **inputs):
        self.device.tells_fallback = True
        super().begin(**inputs)
        patch = mock.patch.object(hostsys, "mac_of", return_value=self.ctx.state.input("device_mac"))
        patch.start()
        self.addCleanup(patch.stop)

    def goes_off(self, width):
        start = esp8266_settings.SECTORS[0]
        self.device.flash[start:esp8266_settings.END] = esp8266_flash(self.kind, width)[start:]

    def written_over(self):
        """L1's or W1's first write: the first sector of Sonoff's slot."""
        self.device.flash[0x1000:0x2000] = b"\xff" * 0x1000

    def test_the_installers_links_end_below_the_settings_or_begin_above_them(self):
        # So Sonoff's firmware whole in its slot is not beside settings an installer's link has written over.
        starts, ends = esp8266_settings.SECTORS[0], esp8266_settings.END
        with mock.patch.dict(os.environ):
            os.environ.pop(esp8266_images.HELPER_BUILD, None)
            build = esp8266_images.published(esp8266_images.LAYOUTS["esp8266-1m"])
        for link in build.links.values():
            most = build.links_end if link.file == esp8266_images.HIGH else link.at + esp8266_images.LINK_MOST
            self.assertTrue(most <= starts or link.at >= ends, link.file)


class BekenTests(Settings, BekenHelperTestCase):
    # No NotWhole: no step writes the store its settings are in.
    kind, routes, routes_helper, stops = kinds.SONOFF_S61, beken, beken, sonoff_kept.NO_MORE_WRITTEN
    done_again = "existing"

    def setUp(self):
        super().setUp()
        patch = mock.patch.object(beken_images, "stock_rbl", return_value=(b"RBL", "1.0.2"))
        patch.start()
        self.addCleanup(patch.stop)

    def goes_off(self, width):
        start, end = ef40.APP_STORE
        self.device.flash[start:end] = beken_region(width)[start - records.BEKEN_REGION[0]:end - records.BEKEN_REGION[0]]

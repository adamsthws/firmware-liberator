"""The Beken routes from Sonoff's firmware on the helper (N1, B4, N2, N3, N4),
against a stand-in for the BK7238 helper: the stand-in of
tests/autoflash/test_helper_protocol.py with its LibreTiny layer's rules
(firmware/helper/libretiny/src/layout_libretiny.c) - the download slot alone
written, the bootloader's FAL table named, the run's record in the slot's
last two sectors, which /restart leaves as it is, and /restart only with a
whole image there. A made-up device throughout: no firmware is here."""
import dataclasses
import hashlib
import itertools
import json
import shutil
import tempfile
import unittest
import zlib
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.test_helper_protocol import StandIn, serve
from tests.autoflash.test_plans import beken_image
from tests.beken.test_backup import factory_tlv
from tests.beken.test_fal import TABLE_4M, bootloader
from tools.autoflash import errors, esphome, helper_protocol, openbeken, output, plans, records, run_record
from tools.autoflash import setup_network, wifi_security
from tools.autoflash.routes import arrival
from tools.autoflash.routes import helper_steps
from tools.autoflash.routes.beken import arrived, helper, images
from tools.autoflash.routes.espressif import installer
from tools.autoflash.state import DONE, RunState
from tools.beken import rbl

MAC = "12:34:56:ab:cd:ef"   # made up
SECTOR = plans.SECTOR
SLOT, RECORD_AT, SLOT_END = 0x286000, 0x3DE000, 0x3E0000


class BekenStandIn(StandIn):
    """A BK7238 device on the Beken SDK's 4 MB table, the helper running from
    its app partition: a made-up bootloader whose FAL table is in the sector
    at 0xE000, its factory record at 0x3E0000 naming `mac`."""

    def __init__(self, table=TABLE_4M) -> None:
        super().__init__()
        self.flash = bytearray(b"\xff" * 0x400000)
        self.flash[:0x11000] = bootloader(table)
        tlv = factory_tlv([(0x02, b"\x11\x11\x11", bytes.fromhex(MAC.replace(":", "")))])
        self.flash[0x3E0000:0x3E0000 + len(tlv)] = tlv
        self.own = (0x11000, SLOT)
        self.restarts = 0
        self.chip = "bk7238"

    def table(self) -> str:
        return hashlib.sha256(self.flash[0xE000:0xF000]).hexdigest()

    def whole(self) -> int | None:
        """How long the whole image in the slot is, if one is (whole_rbl)."""
        try:
            header = rbl.header(bytes(self.flash[SLOT:SLOT + rbl.HEADER]))
        except rbl.RblError:
            return None
        body = bytes(self.flash[SLOT + rbl.HEADER:SLOT + rbl.HEADER + header.size_package])
        if header.name != "app" or zlib.crc32(body) & 0xFFFFFFFF != header.body_crc32:
            return None
        return rbl.HEADER + header.size_package

    def fallback(self) -> int | None:
        return SLOT if self.whole() else None

    def info(self) -> str:
        whole = self.whole()
        return (f"bridge 5.0.0\nchip: {self.chip}\nflash size: {len(self.flash)}\npartition table: 0xe000\n"
                f"partition table sha256: {self.table()}\nown image: 0x11000 to 0x{SLOT:x}\n"
                f"write limit: {self.limit}\nrun record: 0x{RECORD_AT:x}\n"
                "running slot: app at 0x11000, 0x275000 bytes\n"
                f"download slot: download at 0x{SLOT:x}, 0x15a000 bytes\n"
                f"fallback slot: {f'download at 0x{SLOT:x}, 0x{whole:x} bytes' if whole else 'none'}\n")

    def efuse(self) -> bytes | None:
        return None   # 404: a Beken helper serves no /efuse

    def restart(self) -> tuple[int, bytes]:
        if not self.whole():
            return helper_protocol.UNSAFE, b"Nothing whole waits in the download slot.\n"
        self.restarts += 1
        return 200, b"Restarting.\n"

    def put(self, at: int, data: bytes) -> None:
        self.flash[at:at + len(data)] = data

    def refusal(self, at: int, length: int, whole: bool, table: str) -> str | None:
        if at % SECTOR or not length:
            return "not whole sectors"
        if at < SLOT or at + length > SLOT_END:
            return "A write is inside the download slot"
        if table != self.table():
            return "the table is another"
        return None


class BekenHelperTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.serve(BekenStandIn())
        self.reached = []
        for patch in (mock.patch.object(records, "CAPTURES", self.tmp / "captures"),
                      mock.patch.object(records, "DEVICES", self.tmp / "captures" / "devices"),
                      mock.patch.object(output, "say"), mock.patch.object(output, "tell"),
                      mock.patch.object(output, "log_only"), mock.patch.object(output, "event"),
                      mock.patch.object(output, "progress"), mock.patch.object(output, "progress_clear"),
                      mock.patch.object(helper_protocol, "TRY_AGAIN_AFTER", 0),
                      mock.patch.object(installer, "reach_bridge",
                                        side_effect=lambda ctx, **_: self.reached.append(ctx) or self.host),
                      mock.patch.object(helper, "wait_for_installer"),
                      mock.patch.object(esphome, "is_esphome", return_value=False),
                      mock.patch.object(openbeken, "is_openbeken", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        state = RunState.open(self.tmp / "run")
        for key, value in {"device_kind": "sonoff-s61", "device_mac": MAC, "firmware": "esphome"}.items():
            state.set_input(key, value)
        self.ctx = SimpleNamespace(state=state, esphome_firmware=None, running_step="N2",
                                   args=SimpleNamespace(no_backup=False),
                                   finder=SimpleNamespace(poll=lambda: None),
                                   set_device_ip=lambda address: state.set_input("device_ip", address))

    def serve(self, device):
        self.device = device
        server, self.host = serve(device)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

    def record(self):
        return run_record.latest(bytes(self.device.flash[RECORD_AT:SLOT_END]))


class InstallerCheckTests(BekenHelperTestCase):
    """N1: the installer found, its record written as it answers, then checked."""

    def test_it_is_found_its_record_written_and_its_bootloader_read(self):
        self.ctx.state.mark("B2", DONE, result={"firmware": "installer"})
        result = helper.step_installer_check(self.ctx)
        self.assertEqual((result["version"], result["table_known"]), ("5.0.0", False))
        self.assertNotIn("own_network", result)
        self.assertEqual(self.ctx.state.input("device_ip"), self.host)
        _, sequence, record = self.record()
        self.assertEqual((sequence, record.kind, record.firmware, record.chip, record.flash_size),
                         (1, "sonoff-s61", "esphome", "bk7238", 0x400000))
        self.assertEqual(record.table_sha256, self.device.table())
        self.assertTrue(record.sonoff_whole)   # a Beken backup is as full as one ever is
        # A table not seen before is said in the log, and written under.
        logged = " ".join(call.args[0] for call in output.log_only.call_args_list)
        self.assertIn("installs from 0x286000+0x15a000", logged)
        self.assertIn("not one seen before", logged)

    def test_begun_on_it_back_to_sonoffs_firmware_with_none_here_it_is_fetched_first(self):
        # Its own network, which N1 may join, reaches no internet: Sonoff's
        # firmware is fetched before, and B4 and N4 take it from the run.
        from tools.autoflash import kinds

        def fetched(kind, ctx):
            if self.reached:
                raise errors.Abort("Sonoff's firmware could not be fetched: no internet on its own network")
            return b"RBL", "1.0.2"
        for source, firmware, address, first in (("installer", "sonoff", None, True),
                                                 ("installer", "sonoff", self.host, False),
                                                 ("installer", "esphome", None, False),
                                                 ("sonoff", "sonoff", None, False)):
            with self.subTest(source=source, firmware=firmware, address=address):
                self.reached.clear()
                vars(self.ctx).pop("fetched_first", None)
                for key, value in (("source", source), ("firmware", firmware), ("device_ip", address)):
                    self.ctx.state.set_input(key, value)
                with mock.patch.object(images, "fetched_rbl", side_effect=fetched) as fetch:
                    helper.step_installer_check(self.ctx)
                    self.assertEqual(fetch.call_count, int(first))
                    if first:
                        self.assertEqual(images.stock_rbl(kinds.SONOFF_S61, self.ctx), (b"RBL", "1.0.2"))
                        fetch.assert_called_once()

    def test_the_s61s_table_is_one_seen_before(self):
        import dataclasses
        from tools.beken import layouts
        seen = dataclasses.replace(layouts.BEKEN_4M, bootloader_tables=(self.device.table(),))
        with mock.patch.object(layouts, "of", return_value=seen):
            self.assertIs(helper.step_installer_check(self.ctx)["table_known"], True)

    def test_on_its_own_network_it_says_so(self):
        with mock.patch.object(installer, "reach_bridge", return_value=self.host), \
                mock.patch.object(setup_network, "SETUP_HOST", self.host):
            self.assertIs(helper.step_installer_check(self.ctx)["own_network"], True)

    def test_a_run_whose_b2_sent_openbeken_is_an_earlier_releases(self):
        for sent in ("openbeken", None):
            with self.subTest(sent=sent):
                self.ctx.state.mark("B2", DONE, result={"firmware": sent} if sent else {})
                with self.assertRaisesRegex(errors.Abort, "begun by an earlier release.*--new"):
                    helper.step_installer_check(self.ctx)
        self.assertEqual(self.reached, [])   # never waited for

    def test_another_chip_or_a_bootloader_installing_elsewhere_stops_it_writing_nothing(self):
        self.device.chip = "bk7231n"
        with self.assertRaisesRegex(errors.Abort, "on a bk7231n, not the Sonoff S61's bk7238"):
            helper.step_installer_check(self.ctx)
        moved = TABLE_4M[:2] + (("download", "beken_onchip", 0x132000, 0xAE000),)
        self.serve(BekenStandIn(moved))
        with self.assertRaisesRegex(errors.Abort, "installs from 0x132000.*the device stays on the installer"):
            helper.step_installer_check(self.ctx)

    def test_a_table_named_otherwise_than_the_one_read_stops_it(self):
        real = BekenStandIn.info
        with mock.patch.object(BekenStandIn, "info", lambda device: real(device).replace(device.table(), "0" * 64)), \
                self.assertRaisesRegex(errors.Abort, "names a bootloader partition table other than the one read"):
            helper.step_installer_check(self.ctx)

    def test_one_that_cannot_write_or_does_not_answer_stops_it(self):
        with mock.patch.object(helper_protocol.Helper, "writes", return_value=False), \
                self.assertRaisesRegex(errors.Abort, "earlier release's, which cannot write"):
            helper.step_installer_check(self.ctx)
        with mock.patch.object(helper_protocol.Helper, "writes", side_effect=helper_protocol.NoAnswer("gone")), \
                self.assertRaisesRegex(errors.Abort, "did not answer"):
            helper.step_installer_check(self.ctx)


class WaitTests(unittest.TestCase):
    """N1's first look: as long as the installer can take to start."""

    def wait(self, homes, gone=(), joined=False):
        ctx = SimpleNamespace(set_device_ip=mock.Mock())
        with mock.patch.object(installer, "bridge_answers", return_value=joined), \
                mock.patch.object(installer, "bridge_on_home_network", side_effect=list(homes)) as looked, \
                mock.patch.object(installer, "gone_back", side_effect=list(gone) or (lambda ctx: None)), \
                mock.patch.object(helper.time, "monotonic", side_effect=[0, *range(0, 1000, 30)]):
            helper.wait_for_installer(ctx)
        return ctx, looked.call_count

    def test_found_on_the_home_network_its_address_is_kept(self):
        ctx, looked = self.wait([None, None, "192.0.2.50"])
        ctx.set_device_ip.assert_called_once_with("192.0.2.50")
        self.assertEqual(looked, 3)

    def test_back_on_sonoffs_firmware_it_is_waited_for_no_longer(self):
        ctx, looked = self.wait([None, None], gone=[None, "sonoff"])
        self.assertEqual(looked, 2)
        ctx.set_device_ip.assert_not_called()

    def test_this_computer_on_its_own_network_already(self):
        self.assertEqual(self.wait([], joined=True)[1], 0)

    def test_not_found_it_gives_way_once_the_installer_has_had_time_to_start(self):
        self.assertEqual(self.wait([None] * 100)[1], helper.STARTS_WITHIN // helper.GONE_BACK_EVERY)


class RecordTests(BekenHelperTestCase):
    """The run's record in the download slot's last two sectors."""

    def helper(self):
        return helper_protocol.Helper(self.host)

    def test_written_once_then_only_where_it_changes(self):
        helper.keep_record(self.ctx, self.helper())
        helper.keep_record(self.ctx, self.helper())
        self.assertEqual([at for at, _, _ in self.device.writes], [RECORD_AT])
        self.assertFalse([call for call in output.log_only.call_args_list if "was not written" in call.args[0]])
        # Said as an event each time it is on the device: the fault suite cuts
        # a run to be carried on elsewhere only then.
        self.assertEqual(output.event.call_args_list.count(mock.call("phase", phase="run-record")), 2)
        self.ctx.state.set_input("backup_outcome", "saved")
        helper.keep_record(self.ctx, self.helper())
        self.assertEqual([at for at, _, _ in self.device.writes], [RECORD_AT, RECORD_AT + SECTOR])
        self.assertEqual(self.record()[1:3][0], 2)
        self.assertTrue(self.record()[2].backup_taken)

    def test_something_else_there_is_cleared_first(self):
        # An earlier file's bytes, past the record's first place: gone, so
        # nothing but records is ever read there.
        self.device.flash[RECORD_AT + SECTOR:RECORD_AT + SECTOR + 4] = b"junk"
        helper.keep_record(self.ctx, self.helper())
        self.assertEqual(self.record()[1], 1)
        self.assertEqual(bytes(self.device.flash[RECORD_AT + SECTOR:SLOT_END]), b"\xff" * SECTOR)

    def test_one_it_cannot_write_never_stops_the_run(self):
        self.device.fail = [("/write", helper_protocol.UNSAFE)]
        helper.keep_record(self.ctx, self.helper())
        self.assertIn("was not written", output.log_only.call_args.args[0])
        with mock.patch.object(helper_protocol.Helper, "info", return_value={"chip": "bk7238"}):
            helper.keep_record(self.ctx, self.helper())
        self.assertIn("did not say where", output.log_only.call_args.args[0])

    def test_read_back_on_the_device_it_was_written_for_its_mac_from_its_factory_record(self):
        helper.keep_record(self.ctx, self.helper())
        self.assertEqual(helper.record_of(self.host), helper.this_record(self.ctx, self.helper().info()))
        self.device.flash[0x3E0000:0x3E1000] = b"\xff" * SECTOR
        self.assertIsNone(helper.record_of(self.host))
        self.assertIn("could not be read", output.log_only.call_args.args[0])
        tlv = factory_tlv([(0x02, b"\x11\x11\x11", bytes.fromhex("123456abcd00"))])
        self.device.flash[0x3E0000:0x3E0000 + len(tlv)] = tlv
        self.assertIsNone(helper.record_of(self.host))
        self.assertIn("another device's MAC", output.tell.call_args.args[0])

    def test_none_there_is_none_and_the_installer_never_goes_back_to_sonoff(self):
        self.assertIsNone(helper.record_of(self.host))
        self.assertFalse(helper.restarts_into_sonoff(self.host))

    def test_carried_on_it_is_taken_unless_asked_otherwise(self):
        helper.keep_record(self.ctx, self.helper())
        self.ctx.firmware_given = None
        self.assertIsNotNone(helper.record_on(self.ctx, self.host))
        self.ctx.firmware_given = "openbeken"
        self.assertIsNone(helper.record_on(self.ctx, self.host))

    def plant(self, **claims):
        """Another run's record of this device, written through the helper's
        POST /write over both places /info names, as the fault suite's stale
        scenarios plant one (fault_suite.plant_record)."""
        info = self.helper().info()
        planted = dataclasses.replace(helper.this_record(self.ctx, info), run="0123456789ab", begun="2026-01-01",
                                      **claims)
        self.helper().write(helper_protocol.record_place(info),
                            run_record.encode(planted, 1).ljust(run_record.SIZE, b"\xff"),
                            info["partition table sha256"])
        self.assertEqual(self.record()[2], planted)
        return planted

    def own_record_written(self):
        """keep_record from N1 on, then complete as the helper leaves: each
        this run's own, nothing of what was there before merged in."""
        mine = self.ctx.state.data["run_id"]
        helper.keep_record(self.ctx, self.helper())
        _, sequence, record = self.record()
        self.assertEqual((sequence, record.run, record.backup_taken, record.sonoff_whole), (2, mine, False, True))
        self.assertEqual(record, helper.this_record(self.ctx, self.helper().info()))
        self.ctx.state.set_input("backup_outcome", "saved")
        helper.keep_record(self.ctx, self.helper(), complete=True)
        _, sequence, record = self.record()
        self.assertEqual((sequence, record.run, record.firmware, record.backup_taken, record.status),
                         (3, mine, "esphome", True, run_record.COMPLETE))

    def test_an_earlier_runs_complete_record_is_never_carried_on_this_run_writing_its_own(self):
        # Of this device and to the firmware this run is given: only its
        # being over keeps it from being carried on.
        self.plant(status=run_record.COMPLETE, backup_taken=True)
        self.ctx.firmware_given = "esphome"
        self.assertIsNone(helper.record_on(self.ctx, self.host))
        self.assertIn(run_record.OVER, output.log_only.call_args.args[0])
        output.tell.assert_not_called()
        self.own_record_written()

    def test_another_runs_record_under_way_is_left_out_for_another_firmware_its_claims_not_taken(self):
        planted = self.plant(firmware="openbeken", backup_taken=True, sonoff_whole=False)
        self.ctx.firmware_given = None
        self.assertEqual(helper.record_on(self.ctx, self.host), planted)   # told nothing, it is carried on
        self.ctx.firmware_given = "esphome"
        self.assertIsNone(helper.record_on(self.ctx, self.host))
        self.assertIn(f"{run_record.LEFT_OUT}: --firmware esphome was given", output.tell.call_args.args[0])
        self.own_record_written()

    def test_the_run_finds_a_beken_installers_record_its_own_way(self):
        from tools.autoflash.routes import source
        from tools.autoflash.routes.espressif import helper as espressif_helper
        self.assertIs(source.installer_routes(self.host), helper)
        self.device.chip = "esp32c3"
        self.assertIs(source.installer_routes(self.host), espressif_helper)
        self.assertIs(source.installer_routes("127.0.0.1:1"), espressif_helper)   # nothing answering


class BackupTests(BekenHelperTestCase):
    """B4 through the installer: the device's own data, each range hashed."""

    def test_the_devices_own_data_is_read_through_it_and_the_record_says_so(self):
        self.device.flash[0x3E2000:0x3E3000] = b"\x5a" * SECTOR   # the stock store, made up
        real = helper_protocol.Helper.read_checked
        with mock.patch.object(images, "stock_rbl", return_value=(b"RBL", "1.0.2")), \
                mock.patch.object(helper_protocol.Helper, "read_checked", autospec=True, side_effect=real) as checked:
            result = helper.step_backup(self.ctx)
        self.assertEqual(result["outcome"], "saved")
        saved = records.find_backup(MAC)
        start, size = records.BEKEN_REGION
        self.assertEqual((saved.directory / "config-0x3e0000.bin").read_bytes(),
                         bytes(self.device.flash[start:start + size]))
        self.assertEqual([call.args[1:] for call in checked.call_args_list],
                         [(at, helper_protocol.READ_RANGE) for at in range(start, start + size, helper_protocol.READ_RANGE)])
        self.assertTrue(self.record()[2].backup_taken)
        manifest = json.loads((saved.directory / records.BEKEN_MANIFEST).read_text(encoding="utf-8"))
        self.assertEqual(manifest["source"], arrived.INSTALLER_READ)

    def test_another_chips_data_is_never_kept_and_stops_a_run_that_names_its_device(self):
        # Its network's name is another device's too, where their MACs end alike.
        twin = "12:34:56:01:cd:ef"
        tlv = factory_tlv([(0x02, b"\x11\x11\x11", bytes.fromhex(twin.replace(":", "")))])
        self.device.flash[0x3E0000:0x3E0000 + len(tlv)] = tlv
        with mock.patch.object(images, "stock_rbl", return_value=(b"RBL", "1.0.2")):
            self.assertEqual(helper.step_backup(self.ctx)["outcome"], "unreadable")
            self.ctx.device_mac_given = MAC
            with mock.patch("tools.autoflash.join.on_a_device_network", return_value=False), \
                    self.assertRaisesRegex(errors.Abort, f"on the device with MAC {twin}, not on {MAC}, the one "
                                           "given with --device-mac"):
                helper.step_backup(self.ctx)
        self.assertIsNone(records.find_backup(MAC))

    def test_a_range_that_never_arrives_as_the_device_has_it_is_tried_again_then_given_up(self):
        with mock.patch.object(helper_protocol.Helper, "read", return_value=b"\0" * helper_protocol.READ_RANGE), \
                mock.patch.object(arrived.time, "sleep"), \
                mock.patch.object(installer, "bridge_answers", return_value=True), \
                self.assertRaisesRegex(errors.CutOff, "Sonoff's settings could not be read off the device"):
            helper.step_backup(self.ctx)   # stopped for the settings, not for the backup
        # What is said of the backup does not say that the run goes on, as it does not.
        self.assertEqual(sum("no backup of it is kept" in str(call) for call in output.tell.call_args_list), 1)
        self.assertNotIn("going on", str(output.tell.call_args_list + output.say.call_args_list))
        self.assertEqual(self.ctx.state.input("backup_outcome"), "failed")
        self.assertEqual(self.ctx.state.data["captures"]["B4.attempts"], arrived.BACKUP_TRIES)


class InstallTests(BekenHelperTestCase):
    """N2, N3, N4: the firmware into the download slot, its header last."""

    def install(self, step, firmware, image):
        source = {"esphome": "image", "openbeken": "image", "sonoff": "stock_rbl"}[firmware]
        with mock.patch.object(images, source, return_value=(image, "9.9.9")):
            return step(self.ctx)

    def test_a_network_offering_wpa3_alone_stops_a_firmware_not_known_to_join_it(self):
        # Before anything of it is written, the record among it: asked about,
        # and no taken (as an unattended run takes it).
        self.device.home = "home network: joined 192.0.2.50 (wpa3-only)\n"
        for step, firmware in ((helper.step_esphome_install, "esphome"), (helper.step_openbeken_install, "openbeken")):
            with self.subTest(firmware=firmware):
                self.ctx.state.set_input("firmware", firmware)
                with self.assertRaisesRegex(errors.Abort, "offers WPA3 alone, which .* is not known to join"), \
                        mock.patch.object(images, "image", return_value=(beken_image(), "9.9.9")), \
                        mock.patch.object(wifi_security.prompts, "warning_box"), \
                        mock.patch.object(wifi_security.prompts, "ask_yes_no", return_value=False) as asked:
                    step(self.ctx)
                asked.assert_called_once()
                self.assertEqual(self.device.writes, [])

    def test_each_firmware_goes_into_the_slot_its_header_last_then_the_installer_restarts(self):
        image = beken_image()
        for step, firmware in ((helper.step_esphome_install, "esphome"), (helper.step_openbeken_install, "openbeken"),
                               (helper.step_sonoff_back, "sonoff")):
            with self.subTest(firmware=firmware):
                self.serve(BekenStandIn())
                helper.keep_record(self.ctx, helper_protocol.Helper(self.host))
                with mock.patch.object(arrival, "sonoff_answers", return_value=False):
                    result = self.install(step, firmware, image)
                self.assertEqual(bytes(self.device.flash[SLOT:SLOT + len(image)]), image)
                blocks = list(range(SLOT + SECTOR, SLOT + len(image), plans.WHOLE_LIMIT))
                written = [at for at, _, _ in self.device.writes]
                self.assertEqual(written[-len(blocks) - 2:-1], [*blocks, SLOT])
                self.assertEqual(self.device.restarts, 1)
                # Then, the last write before the restart, its record complete:
                # history, which no run carries on.
                self.assertIn(written[-1], (RECORD_AT, RECORD_AT + SECTOR))
                self.assertEqual(self.record()[2].status, run_record.COMPLETE)
                self.assertIsNone(helper.record_of(self.host))
                self.assertEqual((result["version"], result["size"]), ("9.9.9", len(image)))
                output.event.assert_any_call("phase", phase=f"{firmware}-restart")
                output.event.assert_any_call("phase", phase=f"{firmware}-{firmware}_head")

    def test_done_again_it_writes_only_what_is_not_right_yet(self):
        # But its header, cleared first and written last again: until then
        # the device starts the installer, as after any cut part way. And
        # the record, under way again first, complete again last.
        image = beken_image()
        self.install(helper.step_esphome_install, "esphome", image)
        writes = len(self.device.writes)
        self.install(helper.step_esphome_install, "esphome", image)
        self.assertEqual(self.device.writes[writes:],
                         [(RECORD_AT, SECTOR, True), (SLOT, SECTOR, False), (RECORD_AT + SECTOR, SECTOR, True)])
        self.assertEqual(self.device.restarts, 2)

    def test_sent_back_after_a_refused_image_the_run_is_one_to_carry_on_again(self):
        # Review: /restart cleared the record, so a run sent back to N2 by K2
        # - the bootloader refused the image, the helper started again - had
        # none for a computer to carry it on by. Now complete as the helper
        # left, it is written under way again before anything else.
        image = beken_image()
        with mock.patch.object(images, "SPOIL_STEP", "N2"):
            self.install(helper.step_esphome_install, "esphome", image)
        self.assertIsNone(helper.record_of(self.host))   # the run's history, as the helper left
        found = []
        plan = helper_steps.run_plan
        with mock.patch.object(helper_steps, "run_plan",
                               side_effect=lambda *a: found.append(helper.record_of(self.host)) or plan(*a)):
            self.install(helper.step_esphome_install, "esphome", image)
        self.assertEqual([(record.firmware, record.status) for record in found], [("esphome", run_record.RUNNING)])
        self.assertEqual(self.record()[2].status, run_record.COMPLETE)

    def test_an_image_its_bootloader_would_refuse_is_never_sent(self):
        spoilt = bytearray(beken_image())
        spoilt[rbl.HEADER + 10] ^= 1
        with self.assertRaisesRegex(errors.Abort, "the ESPHome image cannot be used:.*CRC-32"):
            self.install(helper.step_esphome_install, "esphome", bytes(spoilt))
        self.assertEqual(self.device.writes, [])

    def test_a_device_running_it_already_is_written_nothing(self):
        for step, firmware, runs_it in ((helper.step_esphome_install, "esphome", (esphome, "is_esphome")),
                                        (helper.step_openbeken_install, "openbeken", (openbeken, "is_openbeken"))):
            with self.subTest(firmware=firmware):
                self.ctx.finder = SimpleNamespace(poll=lambda: "192.0.2.50")
                with mock.patch.object(*runs_it, return_value=True):
                    self.assertEqual(step(self.ctx), {"already_installed": True})
        with mock.patch.object(arrival, "sonoff_answers", return_value=True):
            self.assertEqual(helper.step_sonoff_back(self.ctx), {"already_installed": True})
        self.assertEqual((self.device.writes, self.reached), ([], []))

    def test_spoilt_as_a_test_asks_only_the_bootloader_could_tell(self):
        # --simulate-bad-image N2: every check here passes, and the helper's at
        # /restart, which reads only the CRCs: the bootloader alone refuses it.
        image = beken_image()
        with mock.patch.object(images, "SPOIL_STEP", "N2"):
            self.install(helper.step_esphome_install, "esphome", image)
        written = bytes(self.device.flash[SLOT:SLOT + len(image)])
        self.assertNotEqual(written, image)
        self.assertEqual(written[rbl.HEADER:], image[rbl.HEADER:])
        self.assertEqual(self.device.restarts, 1)
        with self.assertRaisesRegex(rbl.RblError, "does not match its header"):
            rbl.unpack(written)
        # Sent again, it is whole.
        self.install(helper.step_esphome_install, "esphome", image)
        self.assertEqual(bytes(self.device.flash[SLOT:SLOT + len(image)]), image)

    def test_cut_off_part_way_it_is_said_as_a_cut(self):
        image = beken_image()
        helper.keep_record(self.ctx, helper.hold_settings(self.ctx))   # the plan's write the first
        self.device.fail = [("/write", 0)] * 3
        with self.assertRaises(errors.CutOff):
            self.install(helper.step_esphome_install, "esphome", image)
        self.assertEqual(self.device.restarts, 0)

    def test_a_restart_refused_is_the_persons_to_do(self):
        image = beken_image()
        with mock.patch.object(BekenStandIn, "restart", return_value=(helper_protocol.UNSAFE, b"No.\n")):
            self.install(helper.step_esphome_install, "esphome", image)
        self.assertIn("switch the device off and on now to start ESPHome", output.tell.call_args.args[0])

    def test_reached_on_its_own_network_this_computer_is_told_to_go_back_after(self):
        with mock.patch.object(setup_network, "SETUP_HOST", self.host), \
                mock.patch.object(installer, "back_to_usual_wifi") as told:
            self.install(helper.step_esphome_install, "esphome", beken_image())
        told.assert_called_once_with()


class StartedAgainTests(unittest.TestCase):
    """K1 and K2 after the installer's restart: one that answers again, having
    gone, did not take what it wrote; one still to restart did nothing yet."""

    def test_k2_after_n2_goes_back_to_it_when_the_installer_starts_again(self):
        from tests.autoflash.routes.beken.test_beken import a_context
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_context(tmp, firmware="esphome")
            ctx.state.mark("N2", DONE)
            with mock.patch.object(esphome, "is_esphome", return_value=False), \
                    mock.patch.object(installer, "bridge_answers", side_effect=[True, False, False, True]), \
                    mock.patch.object(arrival.time, "sleep"), \
                    mock.patch.object(arrived.join, "wait_for",
                                      side_effect=lambda ctx, check, *a, **k: [check("h") for _ in range(3)]), \
                    mock.patch.object(output, "say"), self.assertRaises(errors.GoBack) as back:
                arrived.step_esphome_check(ctx)
            self.assertEqual(back.exception.step, "N2")

    def test_k1_after_n3_goes_back_to_it_when_the_installer_starts_again(self):
        from tests.autoflash.routes.beken.test_beken import a_context
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_context(tmp, firmware="openbeken")
            ctx.state.mark("B2", DONE)
            ctx.state.mark("N3", DONE)
            with mock.patch.object(openbeken, "info", return_value=None), \
                    mock.patch.object(installer, "bridge_answers", side_effect=[False, False, True]), \
                    mock.patch.object(arrival.time, "sleep"), \
                    mock.patch.object(arrived.join, "wait_for",
                                      side_effect=lambda ctx, check, *a, **k: [check("h") for _ in range(2)]), \
                    mock.patch.object(output, "say"), self.assertRaises(errors.GoBack) as back:
                arrived.step_openbeken_check(ctx)
            self.assertEqual(back.exception.step, "N3")


    def test_k3_after_n4_goes_back_to_it_when_the_installer_starts_again(self):
        from tests.autoflash.routes.beken.test_beken import a_context
        from tools.autoflash import detect
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_context(tmp, firmware="sonoff", source="installer")
            ctx.state.mark("N4", DONE)
            with mock.patch.object(detect, "identify", return_value="installer"), \
                    mock.patch.object(installer, "bridge_answers", side_effect=[True, False, False, True]), \
                    mock.patch.object(arrival.time, "sleep"), mock.patch.object(output, "say"), \
                    self.assertRaises(errors.GoBack) as back:
                arrived.step_sonoff_check(ctx)
            self.assertEqual(back.exception.step, "N4")
            # Not written by the installer: Sonoff's firmware is only waited for.
            ctx.state.mark("N4", "pending")
            with mock.patch.object(detect, "identify", return_value="installer"), \
                    mock.patch.object(installer, "bridge_answers", side_effect=AssertionError("asked")), \
                    mock.patch.object(arrival, "own_time", side_effect=itertools.count(0, 1000)), \
                    mock.patch.object(arrival.time, "sleep"), mock.patch.object(arrival.prompts, "UNATTENDED", True), \
                    self.assertRaises(errors.Abort):
                arrived.step_sonoff_check(ctx, wait=10)


class SentAgainTests(unittest.TestCase):
    """On a Beken route B2 sends the installer: a device back on Sonoff's
    firmware, its bootloader having refused it, is sent it again by B2."""

    def test_b2_sends_it_again_as_c2_does_on_espressif(self):
        from tools.autoflash import routes
        from tools.autoflash.routes import beken
        self.addCleanup(routes.apply_target, "tasmota", "sonoff")
        self.assertEqual(installer.sent_by("sonoff"), "C2")
        routes.apply_target("esphome", "sonoff", beken)
        self.assertEqual(installer.sent_by("sonoff"), "B2")
        sent = mock.Mock(return_value={"seconds": 1})
        with mock.patch.dict(routes.STEP_INDEX, {"B2": ("The installer", sent)}):
            self.assertEqual(installer.send_again(mock.sentinel.ctx, "sonoff"), {"seconds": 1})
        sent.assert_called_once_with(mock.sentinel.ctx)


if __name__ == "__main__":
    unittest.main()

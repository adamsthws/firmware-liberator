"""Back to Sonoff's firmware on an ESP8266 (routes/esp8266/sonoff.py): the
backup held to the device's chip, then written back by the installer started
by eboot, boot.bin last (R1). Against the ESP8266 helper's stand-in of
test_helper.py, after a made-up conversion; made-up images throughout."""
import contextlib
import dataclasses
import hashlib
import json
import re
import unittest
from unittest import mock

from tests.autoflash.routes.esp8266.test_helper import (LAYOUT, RECORD_AT, Esp8266HelperTestCase, Esp8266StandIn,
                                                         PlansMade, boot_bin)
from tests.autoflash.routes.esp8266.test_stock import MAC
from tests.espressif.test_esp8266_identity import FACTORY, S20_SAVED_WORDS, sonoff_app
from tests.espressif.test_esp8266_stores import KEY, app
from tools.autoflash import (errors, failures, handover, helper_protocol, join, kinds, output, plans, prompts,
                             records, routes, run_record, runner)
from tools.autoflash.device import DeviceError, UploadRefused
from tools.autoflash.routes import arrival, helper_steps, resend
from tools.autoflash.routes.esp8266 import helper, identity, images, sonoff
from tools.espressif import (esp8266_boot, esp8266_identity, esp8266_record, esp8266_seal, esp8266_stores,
                             esp8266_tasmota, sonoff_identity)

SECTOR = plans.SECTOR
FLASH_ID = 0x1440EF
EBOOT = bytes([0xE9, 1, 0, 0x20]) + (0x4010F45C).to_bytes(4, "little") + b"\x77" * (SECTOR - 8)
TAIL = (images.RECORD_AT, images.TAIL_END - SECTOR)   # the record: the Wi-Fi sector is the backup's
# The network the installer joins (the backup's own, test_esp8266_stores's
# made-up one), and where eboot's copy of the installer ends: the Wi-Fi sector
# Tasmota's update put past it.
PASSWORD = b"made-up-password"
E9_END = 0x40000


def seal(chip: int, flash: int) -> bytes:
    sector = bytearray(b"\x5a" * SECTOR)
    for at, byte in zip(esp8266_seal.OFFSETS, (chip ^ flash).to_bytes(4, "big")):
        sector[at] = byte
    return bytes(sector)


class SonoffBackTestCase(Esp8266HelperTestCase):
    """A device converted, its backup kept at B4 first: Sonoff's firmware in
    user1 and the installer in user2, as Sonoff's updater left them on a
    fresh device (or, `stock_in_user2`, the other way round), its seal made
    for its chip."""
    stock_in_user2 = False

    def setUp(self):
        super().setUp()
        flash = self.device.flash
        flash[esp8266_seal.AT:esp8266_seal.AT + SECTOR] = seal(esp8266_seal.chip_id(MAC), FLASH_ID)
        if self.stock_in_user2:
            stock = app(KEY)
            flash[0x1000:0x1000 + len(stock)] = b"\xff" * len(stock)
            flash[0x81000:0x81000 + len(stock)] = stock
            for copy in LAYOUT.params:
                flash[copy:copy + 8] = esp8266_boot.normal(bytes(flash[copy:copy + SECTOR]), user2=True)[:8]
            self.device.running = 0x1000
            flash[0x1000:0x1002] = b"\xea\x04"
        self.device.chip_line = f"chip id: 0x{esp8266_seal.chip_id(MAC):06x}\nflash id: 0x{FLASH_ID:06x}\n"
        original_info, original_put, original_end = self.device.info, self.device.put, self.device.own_end
        self.device.info = lambda: original_info() + self.device.chip_line
        helper.step_backup(self.ctx)
        self.backup = bytes(records.find_backup(MAC).directory.joinpath("flash.bin").read_bytes())
        # Then converted: eboot in sector 0, then (as Tasmota's update left it)
        # the installer started by eboot at 0x1000, its Wi-Fi in the sector
        # past it, the seal and the tail written over by Tasmota's settings.
        flash[:SECTOR] = EBOOT
        flash[0x1000:E9_END] = b"\xe9" + b"\x66" * (E9_END - 0x1000 - 1)
        flash[E9_END:E9_END + SECTOR] = helper_protocol.wifi_sector("home-wifi", PASSWORD.decode())
        flash[0xF5000:0xFB000] = b"\x33" * 0x6000
        self.device.running = 0x1000
        self.device.size_map = None   # as nothing eboot starts it on says
        # Started by eboot, its own image ends at that Wi-Fi sector (own_end
        # in layout_esp8266.c).
        self.device.own_end = lambda: E9_END if self.under_eboot() and self.device.running == 0x1000 \
            else original_end()
        # Whether a power cut now would leave the device on Sonoff's firmware,
        # its boot.bin and its app's first sector back: then no password may
        # be left in the flash, as no restart of the installer's clears it.
        self.leaks: list[int] = []

        def info() -> str:
            loader = "eboot" if self.under_eboot() else "boot.bin"
            return original_info().replace("bootloader: 0x0 boot.bin", f"bootloader: 0x0 {loader}") \
                + self.device.chip_line

        def put(at: int, data: bytes) -> None:
            if self.under_eboot():   # under eboot nothing is pinned
                flash[at:at + len(data)] = data
            else:
                original_put(at, data)
            head = sonoff.stock_slot(self.backup)
            if flash[:SECTOR] == self.backup[:SECTOR] and flash[head:head + SECTOR] == \
                    self.backup[head:head + SECTOR] and PASSWORD in flash:
                self.leaks.append(at)
        self.device.info, self.device.put = info, put
        self.device.eboot = self.under_eboot
        patch = mock.patch.object(arrival, "sonoff_answers", return_value=False)
        patch.start()
        self.addCleanup(patch.stop)

    def manifest(self):
        return records.find_backup(MAC).directory / records.ESP8266_MANIFEST

    def rewrite(self, flash: bytes, drop: tuple[str, ...] = (), keep_sha256: bool = False, **change: str) -> None:
        """The backup's flash and manifest as `flash`, its manifest's SHA-256
        that of `flash` unless `keep_sha256`, less `drop`, with `change`."""
        directory = records.find_backup(MAC).directory
        manifest = json.loads(self.manifest().read_text())
        if not keep_sha256:
            manifest["sha256"] = plans.sha256(flash)
        manifest = {key: value for key, value in {**manifest, **change}.items() if key not in drop}
        for path, data in ((directory / "flash.bin", flash), (self.manifest(), json.dumps(manifest).encode())):
            path.chmod(0o600)
            path.write_bytes(data)

    def under_eboot(self) -> bool:
        return bytes(self.device.flash[4:8]) == EBOOT[4:8]

    def live(self) -> bytes:
        at = self.device.live()
        return bytes(self.device.flash[at:at + SECTOR])

    def assert_as_the_backup_but(self, *kept: tuple[int, int]) -> None:
        """The flash as the backup holds it but for `kept` (the installer's own
        image, the tail) and the SDK's parameters, whose live copy is the
        backup's."""
        flash = bytes(self.device.flash)
        for at in range(0, LAYOUT.params[0], SECTOR):
            if not any(start <= at < end for start, end in kept):
                self.assertEqual(flash[at:at + SECTOR], self.backup[at:at + SECTOR], f"0x{at:x}")
        live = esp8266_boot.live_params(self.backup)
        self.assertEqual(self.live(), self.backup[live:live + SECTOR])


class FromUser1Tests(SonoffBackTestCase):
    def test_the_installer_moves_to_user2_then_writes_the_backup_back_boot_bin_before_the_rest(self):
        result = sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(result["stock_in"], "0x1000")
        self.assertEqual(self.device.restarts, [0x81000], "into user2, under boot.bin, then onto Sonoff's")
        user2 = len(plans.padded(self.files[images.USER2]))
        self.assert_as_the_backup_but((0x81000, 0x81000 + user2), TAIL)
        # boot.bin went back before the restart into user2, and the rest from there.
        writes = [at for at, _, _ in self.device.writes]
        self.assertLess(writes.index(0), writes.index(0x2000))
        self.assertEqual(self.ctx.state.data["captures"]["R1.identity"], "backup")

    def test_r1_carries_out_the_plans_its_makers_make(self):
        with PlansMade((helper, "link_plan"), (helper, "link_start_plan"), (sonoff, "boot_bin_plan"),
                       (sonoff, "restore_plan"), (sonoff, "sonoff_start_plan")) as made:
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(made.ran_as_made(), ["user2", "user2_start", "boot_bin", "sonoff", "sonoff_start"])

    def test_no_password_is_left_once_sonoffs_firmware_would_start(self):
        # Its app's first sector written back, a restart of the installer's
        # selects it (layout_startup): the tail's Wi-Fi sector, which the
        # installer in user2 joined with, is the backup's before that.
        sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(self.leaks, [])
        self.assertNotIn(PASSWORD, bytes(self.device.flash))


    def test_done_again_with_sonoffs_firmware_back_it_writes_nothing(self):
        # A power cut after its last write: the device starts Sonoff's firmware,
        # seen once it answers, which may take a while.
        answers = iter([False, True])
        writes = len(self.device.writes)
        with mock.patch.object(arrival, "sonoff_answers", side_effect=lambda ctx, host: next(answers)), \
                mock.patch("tools.autoflash.routes.espressif.installer.bridge_answers", return_value=False), \
                mock.patch.object(sonoff.time, "sleep"):
            self.assertEqual(sonoff.step_sonoff_back(self.ctx), {"already_back": True})
        self.assertEqual(len(self.device.writes), writes)


class FromUser2Tests(SonoffBackTestCase):
    stock_in_user2 = True

    def test_from_eboot_it_writes_all_but_its_own_image_then_the_parameter_then_boot_bin_last(self):
        sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(self.device.restarts, [], "no move: it runs where the backup holds the installer")
        self.assert_as_the_backup_but((0x1000, E9_END), TAIL)
        writes = [at for at, _, _ in self.device.writes if not RECORD_AT <= at < images.TAIL_END]
        self.assertEqual(writes[-1], 0, "boot.bin last of all")

    def test_a_block_spoilt_as_asked_is_refused_and_sent_again_whole(self):
        # --simulate-bad-image R1: once a run, by the installer's own check.
        self.run_step("R1", sonoff.step_sonoff_back, spoil="R1")
        self.assertEqual((self.ctx.state.data["captures"]["R1.spoilt"], self.refused_as_spoilt()), (1, 1))
        self.assert_as_the_backup_but((0x1000, E9_END), TAIL)

    def test_r1_carries_out_the_plans_its_makers_make(self):
        with PlansMade((sonoff, "restore_plan"), (sonoff, "sonoff_start_plan"), (sonoff, "boot_bin_plan")) as made:
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(made.ran_as_made(), ["sonoff", "sonoff_start", "boot_bin"])

    def test_no_password_is_left_once_boot_bin_is_back(self):
        # The Wi-Fi sector past eboot's copy of the installer is written back
        # with the rest of the backup, before boot.bin, which starts Sonoff's.
        sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(self.leaks, [])
        self.assertNotIn(PASSWORD, bytes(self.device.flash))


class RestartedTestCase(SonoffBackTestCase):
    """The installer restarting for a moment part way through R1's writes,
    which no request sees: under eboot it has then forgotten the layout it
    was told, and refuses the next write until it is told again."""

    def setUp(self):
        super().setUp()
        routes.apply_target("sonoff", "tasmota", routes.esp8266)
        self.addCleanup(routes.apply_target, "tasmota", "sonoff")
        stage = mock.patch.multiple(output._s, after_stage=output._s.after_stage)   # a stage begun and ended here
        stage.start()
        self.addCleanup(stage.stop)
        self.put, self.puts, self.restart_at = self.device.put, 0, range(0)

        def put(at: int, data: bytes) -> None:
            self.put(at, data)
            self.puts += 1
            if self.puts in self.restart_at:
                self.device.start_again()
        self.device.put = put

    def r1(self) -> int:
        """R1 as a run carries it out, its tries counted; its exit code."""
        self.device.requests.clear()
        with mock.patch.object(runner.time, "sleep"):
            return runner.execute_with_retries(self.ctx, "R1")

    def tries(self) -> int:
        return self.ctx.state.data["captures"]["R1.attempts"]

    def tried_again_and_back(self, *kept: tuple[int, int]) -> None:
        """R1 with a restart after each of its writes in turn, where eboot is
        what starts it then: done at the second try, the flash as the backup
        holds it but for `kept`."""
        began = bytes(self.device.flash), self.device.running
        self.assertEqual((self.r1(), self.tries()), (0, 1))
        total, again = self.puts, 0
        self.assertGreater(total, 10)
        # Each of the first and the last writes, and some of the many between.
        for at in sorted({*range(1, 6), *range(6, total, 7), *range(total - 5, total + 1)}):
            self.device.flash[:], self.device.running = began
            self.device.start_again()
            self.puts, self.restart_at = 0, (at,)
            with self.subTest(restarted_after=at):
                self.assertEqual(self.r1(), 0, output.tell.call_args_list[-3:])
                self.assertLessEqual(self.tries(), 2)
                again += self.tries() == 2
                self.assert_as_the_backup_but(*kept)
        self.assertGreater(again, 5)   # under boot.bin it reads its layout again: nothing to tell


class RestartedFromUser1Tests(RestartedTestCase):
    def test_r1_is_tried_again_by_itself_and_puts_sonoffs_firmware_back(self):
        self.tried_again_and_back((0x81000, 0x81000 + len(plans.padded(self.files[images.USER2]))), TAIL)


class RestartedFromUser2Tests(RestartedTestCase):
    stock_in_user2 = True

    def test_r1_is_tried_again_by_itself_and_puts_sonoffs_firmware_back(self):
        self.tried_again_and_back((0x1000, E9_END), TAIL)

    def test_one_that_never_stays_up_ends_the_run_as_a_transfer_cut_off(self):
        self.restart_at = range(1, 10000)
        output.tell.reset_mock()
        self.assertEqual((self.r1(), self.tries()), (1, runner.ATTEMPTS))
        self.assertTrue(self.ctx.cut_off)
        self.assertEqual(failures.classify(self.ctx.last_failure), "upload-cut")
        said = "\n".join(str(call.args[0]) for call in output.tell.call_args_list)
        self.assertIn("the transfer to the installer stopped part way: it restarted", said)
        self.assertNotIn("refused", said)

    def test_any_other_refusal_stops_the_run_as_ever(self):
        with mock.patch.object(self.device, "refusal", return_value="The flash's size map is not told, it says."):
            self.assertEqual((self.r1(), self.tries()), (1, 1))
        self.assertRegex(self.ctx.last_failure, "^the installer refused Sonoff's firmware, and wrote nothing: ")
        self.assertFalse(self.ctx.cut_off)


class WholeAlreadyTestCase(SonoffBackTestCase):
    """R1 stopped once Sonoff's firmware is whole and what starts next - its
    boot.bin or its boot parameter written back - before the restart into
    it: the installer says so (/info's fallback slot), and R1 again only
    restarts it, nothing written."""

    def stopped_before_the_restart(self) -> None:
        with mock.patch.object(helper_steps, "restart_helper"):   # the run stopped as it was to restart
            sonoff.step_sonoff_back(self.ctx)
        self.device.tells_fallback = True

    def restarts(self) -> int:
        return self.device.requests.count(("POST", "/restart"))

    def assert_restarted_writing_nothing(self, stock: int) -> None:
        writes, restarts = len(self.device.writes), self.restarts()
        self.assertEqual(sonoff.step_sonoff_back(self.ctx), {"plans": [], "stock_in": f"0x{stock:x}",
                                                             "restarted": True})
        self.assertEqual(self.device.writes[writes:], [])
        self.assertEqual(self.restarts(), restarts + 1, "a plain restart, into Sonoff's firmware")
        record = run_record.latest(bytes(self.device.flash[RECORD_AT:RECORD_AT + run_record.SIZE]))
        self.assertEqual(record[2].status, run_record.COMPLETE)


class WholeAlreadyOneStageTests(WholeAlreadyTestCase):
    stock_in_user2 = True

    def test_boot_bin_written_back_and_not_restarted_r1_again_restarts_and_writes_nothing(self):
        self.stopped_before_the_restart()
        self.assertTrue(self.device.fallback())
        self.assert_restarted_writing_nothing(0x81000)

    def test_a_restart_refused_unattended_stops_the_run_nothing_written(self):
        self.stopped_before_the_restart()
        self.device.restart_answer = helper_protocol.UNSAFE
        writes = len(self.device.writes)
        with mock.patch.object(prompts, "UNATTENDED", True), \
                self.assertRaisesRegex(errors.Abort, "did not restart into its Sonoff firmware"):
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(self.device.writes[writes:], [])


class WholeAlreadyTwoStagesTests(WholeAlreadyTestCase):
    def test_its_boot_parameter_written_back_and_not_restarted_r1_again_restarts_and_writes_nothing(self):
        # Moved to user2 and restarted there, the backup and its boot parameter
        # written from there: what is left is the restart into user1.
        self.stopped_before_the_restart()
        self.assertEqual(self.device.running, 0x81000)
        self.assert_restarted_writing_nothing(0x1000)


class FromInstallerTests(Esp8266HelperTestCase):
    """Back to Sonoff's firmware from a device a stopped run left on the
    installer, Sonoff's firmware still whole and next to start (/info's
    fallback slot), no backup on this computer: nothing to check at A5,
    nothing written at R1, but its restart."""

    def setUp(self):
        super().setUp()
        self.ctx.state.set_input("source", "installer")
        self.ctx.state.set_input("device_ip", self.host)
        self.device.tells_fallback = True

    def test_a5_has_nothing_to_check_and_asks_no_account(self):
        with mock.patch.object(identity, "from_account", side_effect=AssertionError("asked")):
            self.assertEqual(sonoff.step_files(self.ctx), {"from": "device"})

    def test_a5_failing_at_a_read_is_never_said_to_be_a_write(self):
        from tools.autoflash import errors, helper_protocol
        with mock.patch.object(helper_protocol.Helper, "info", side_effect=helper_protocol.HelperError("said 500")), \
                self.assertRaises(errors.Transient) as failed:
            sonoff.step_files(self.ctx)
        self.assertNotIn("write", str(failed.exception))
        self.assertIn("said 500", str(failed.exception))

    def test_up_on_its_own_network_it_is_asked_there(self):
        # No address: this computer reaches it on its own network, as B4 did.
        from tools.autoflash.routes import esp8266
        self.ctx.state.set_input("device_ip", None)
        self.assertEqual(esp8266.sonoff_without_backup(self.ctx, "installer"), esp8266.INSTALLER_DECIDES)
        with mock.patch.object(identity, "from_account", side_effect=AssertionError("asked")):
            self.assertEqual(sonoff.step_files(self.ctx), {"from": "device"})
        self.ctx.state.set_input("device_ip", self.host)
        self.assertIn("still whole", esp8266.sonoff_without_backup(self.ctx, "installer"))

    def test_r1_restarts_into_it_writing_nothing(self):
        writes = [at for at, _, _ in self.device.writes]
        self.assertEqual(sonoff.step_sonoff_back(self.ctx)["restarted"], True)
        self.assertEqual([at for at, _, _ in self.device.writes if not RECORD_AT <= at < images.TAIL_END],
                         [at for at in writes if not RECORD_AT <= at < images.TAIL_END])
        self.assertIn(("POST", "/restart"), self.device.requests)


class FreshRunTests(SonoffBackTestCase):
    """R1 in a run begun on the installer, its route A5, B4, R1, R2: it reads
    where the installer is and where Sonoff's firmware goes, nothing taken
    from the run."""
    stock_in_user2 = True

    def setUp(self):
        super().setUp()
        self.ctx.state.set_input("source", "installer")

    def test_under_eboot_it_carries_on_as_any_way_back(self):
        result = sonoff.step_sonoff_back(self.ctx)
        self.assertEqual((result["stock_in"], result["stages"]), ("0x81000", ["restore", "parameter", "boot-bin"]))
        self.assert_as_the_backup_but((0x1000, E9_END), TAIL)


HIGH = 0xAD000
USER2 = LAYOUT.user2
OWN = {0x1000: (0x1000, 0x51000), USER2: (USER2, USER2 + 0x50000), HIGH: (HIGH, RECORD_AT)}


class BackStagesTests(unittest.TestCase):
    """R1's one decision (back_stages) over every layout a stopped run leaves
    the installer in, and every pair it must refuse."""

    def stages(self, eboot, running, stock, starts=None, own=None):
        return sonoff.back_stages(eboot, running, own or OWN[running], starts, stock, LAYOUT, HIGH)

    def test_under_boot_bin_it_moves_off_sonoffs_slot_first_where_its_own_image_overlaps_it(self):
        for running, stock, stages in (
                (USER2, 0x1000, ("restore", "parameter")),                 # option A, W1 or I1 part written
                (HIGH, 0x1000, ("restore", "parameter")),                  # L1 done, or W1 or I1 part written
                (0x1000, USER2, ("restore", "parameter")),                 # Sonoff's in user2, L1 begun
                (0x1000, 0x1000, ("move-user2", "restore", "parameter")),  # L1's first move done
                (USER2, USER2, ("move-user1", "restore", "parameter")),    # W1's move into user2
                (HIGH, USER2, ("move-user1", "restore", "parameter"))):    # Sonoff's in user2, L1 done
            with self.subTest(running=hex(running), stock=hex(stock)):
                self.assertEqual(self.stages(False, running, stock), stages)

    def test_under_eboot_at_0x1000_the_way_backs_own_stages(self):
        e9 = (0x1000, 0x41000)
        self.assertEqual(self.stages(True, 0x1000, 0x1000, own=e9), ("move-user2+boot-bin", "restore", "parameter"))
        self.assertEqual(self.stages(True, 0x1000, USER2, own=e9), ("restore", "parameter", "boot-bin"))

    def test_under_eboot_written_and_never_restarted_boot_bin_first_then_as_under_boot_bin(self):
        for running, stock in ((USER2, 0x1000), (HIGH, 0x1000), (USER2, USER2), (HIGH, USER2)):
            with self.subTest(running=hex(running), stock=hex(stock)):
                self.assertEqual(self.stages(True, running, stock, starts=running),
                                 ("boot-bin", *self.stages(False, running, stock)))

    def test_every_other_layout_is_refused(self):
        for eboot, running, stock, starts, own in (
                (True, HIGH, 0x1000, 0x1000, None),     # the parameter names another link
                (True, USER2, 0x1000, None, None),      # a parameter whose choice is not known
                (False, 0x2000, 0x1000, None, (0x2000, 0x3000)),   # at none of its links
                (False, USER2, 0x1000, None, (None, None)),        # its own image not said
                (False, USER2, 0x1000, None, (0x1000, USER2 + 0x50000))):   # into user2 not from user1
            with self.subTest(eboot=eboot, running=hex(running)), self.assertRaises(ValueError):
                self.stages(eboot, running, stock, starts, own)


class HalfConvertedTestCase(SonoffBackTestCase):
    """The device where a stopped run left it, its backup on this computer:
    the installer at `running` under `loader`, the boot parameter naming
    it as the installer pinned it, Sonoff's slot written over."""

    def lay_out(self, running: int, eboot: bool = False) -> None:
        stock = sonoff.stock_slot(self.backup)
        flash = self.device.flash
        flash[:SECTOR] = EBOOT if eboot else self.backup[:SECTOR]
        flash[stock:stock + 0x10000] = b"\x33" * 0x10000
        self.device.running = running
        flash[running:running + 2] = b"\xea\x04"
        for copy in LAYOUT.params:
            param = bytes(flash[copy:copy + SECTOR])
            flash[copy:copy + SECTOR] = esp8266_boot.enhanced(param, running, running) if running == HIGH else \
                esp8266_boot.normal(param, user2=running == USER2)
        self.sector0 = bytes(flash[:SECTOR])

    def assert_back(self, running: int, restarts: list[int], stages: list[str]) -> dict:
        """R1 run: Sonoff's firmware as the backup holds it, but for the
        installer's own image where it ends and the tail; the restarts it
        made; sector 0 the backup's, written only where it was eboot."""
        result = sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(result["stages"], stages)
        self.assertEqual(self.device.restarts, restarts)
        self.assert_as_the_backup_but(OWN[self.device.running], TAIL)
        self.assertEqual(bytes(self.device.flash[:SECTOR]), self.backup[:SECTOR])
        if self.sector0 == self.backup[:SECTOR]:
            self.assertNotIn(0, [at for at, _, _ in self.device.writes], "sector 0 never written under boot.bin")
        return result


class HalfConvertedUser1Tests(HalfConvertedTestCase):
    """Sonoff's firmware into user1 (as on a fresh S20)."""

    def test_installer_in_user2_it_writes_from_there(self):
        self.lay_out(USER2)
        self.assert_back(USER2, [], ["restore", "parameter"])

    def test_installer_at_its_high_link_it_writes_from_there_all_but_its_own_image(self):
        self.lay_out(HIGH)
        self.assert_back(HIGH, [], ["restore", "parameter"])

    def test_installer_in_user1_it_moves_to_user2_first(self):
        self.lay_out(0x1000)
        self.assert_back(USER2, [USER2], ["move-user2", "restore", "parameter"])

    def test_written_and_never_restarted_at_its_high_link_boot_bin_goes_back_first(self):
        self.lay_out(HIGH, eboot=True)
        writes = len(self.device.writes)
        self.assert_back(HIGH, [], ["boot-bin", "restore", "parameter"])
        first = [at for at, _, _ in self.device.writes[writes:] if not RECORD_AT <= at < images.TAIL_END][0]
        self.assertEqual(first, 0, "boot.bin first: after it, boot.bin starts the installer again")

    def test_each_stage_done_again_sends_only_what_is_not_right_yet(self):
        self.lay_out(0x1000)
        with mock.patch.object(sonoff, "selecting_plan", side_effect=errors.CutOff("made-up cut")), \
                self.assertRaises(errors.CutOff):
            sonoff.step_sonoff_back(self.ctx)
        writes = len(self.device.writes)
        self.assertEqual(sonoff.step_sonoff_back(self.ctx)["stages"], ["restore", "parameter"])
        again = [at for at, _, _ in self.device.writes[writes:] if not RECORD_AT <= at < images.TAIL_END]
        # The restore was whole already: only its commit, Sonoff's app's first
        # sector, cleared and written last again (esp8266_restore).
        self.assertEqual([at for at in again if at < LAYOUT.params[0]], [0x1000])
        self.assert_as_the_backup_but(OWN[USER2], TAIL)

    def test_a_move_whose_restart_comes_up_at_another_link_stops_the_run(self):
        self.lay_out(0x1000)
        with mock.patch.object(self.device, "restart_into", return_value=(200, b"Restarting.\n")), \
                mock.patch.object(helper, "STARTS_WITHIN", 0), \
                self.assertRaisesRegex(errors.Abort, "move did not take"):
            sonoff.step_sonoff_back(self.ctx)


class HalfConvertedUser2Tests(HalfConvertedTestCase):
    """Sonoff's firmware into user2 (as after its own update)."""
    stock_in_user2 = True

    def test_installer_in_user1_it_writes_from_there(self):
        self.lay_out(0x1000)
        self.assert_back(0x1000, [], ["restore", "parameter"])

    def test_installer_in_user2_it_moves_to_user1_first(self):
        self.lay_out(USER2)
        self.assert_back(0x1000, [0x1000], ["move-user1", "restore", "parameter"])

    def test_installer_at_its_high_link_it_moves_to_user1_first(self):
        self.lay_out(HIGH)
        self.assert_back(0x1000, [0x1000], ["move-user1", "restore", "parameter"])

    def test_written_and_never_restarted_in_user2_boot_bin_first_then_the_move(self):
        self.lay_out(USER2, eboot=True)
        self.assert_back(0x1000, [0x1000], ["boot-bin", "move-user1", "restore", "parameter"])

    def test_under_eboot_a_parameter_naming_another_link_is_refused_nothing_written(self):
        self.lay_out(HIGH, eboot=True)
        for copy in LAYOUT.params:
            self.device.flash[copy:copy + 8] = esp8266_boot.normal(bytes(self.device.flash[copy:copy + 8]),
                                                                   user2=True)
        writes = len(self.device.writes)
        with self.assertRaisesRegex(errors.Abort, "does not start the installer where it runs"):
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(self.device.writes[writes:], [])


class RefusalTests(SonoffBackTestCase):
    def test_a_backup_sealed_for_another_chip_or_flash_is_refused_nothing_written(self):
        for line in (f"chip id: 0x{esp8266_seal.chip_id(MAC) ^ 1:06x}\nflash id: 0x{FLASH_ID:06x}\n",
                     f"chip id: 0x{esp8266_seal.chip_id(MAC):06x}\nflash id: 0x1440c8\n"):
            with self.subTest(line=line):
                self.device.chip_line = line
                before = bytes(self.device.flash)
                with self.assertRaisesRegex(errors.Abort, "chip seal was not made for this device's chip"):
                    sonoff.step_sonoff_back(self.ctx)
                self.assertEqual(bytes(self.device.flash), before)

    def test_before_sending_the_backup_is_held_to_the_chip_and_flash_ids_kept_with_it(self):
        manifest = json.loads(self.manifest().read_text())
        self.assertEqual((manifest["chip_id"], manifest["flash_id"]), ("0xabcdef", f"0x{FLASH_ID:06x}"))
        self.assertEqual(sonoff.checked_before_sending(self.ctx, lambda: None), self.backup)
        # Sealed for chips whose ids share the MAC's fourth byte alone (as
        # 12:34:56:ab:00:01's does): its flash chip's capacity byte matches.
        for chip in (0xAB0001, 0xAB12F4):
            with self.subTest(chip=f"0x{chip:06x}"):
                flash = bytearray(self.backup)
                flash[esp8266_seal.AT:esp8266_seal.AT + SECTOR] = seal(chip, FLASH_ID)
                self.rewrite(bytes(flash))
                with self.assertRaisesRegex(errors.NothingWritten, "chip seal was not made for this device's chip"):
                    sonoff.checked_before_sending(self.ctx, lambda: None)

    def with_seal_sector(self, sector: bytes, **kwargs) -> bytes:
        """The backup with `sector` where its seal is, kept as rewrite does."""
        flash = bytearray(self.backup)
        flash[esp8266_seal.AT:esp8266_seal.AT + SECTOR] = sector
        self.rewrite(bytes(flash), **kwargs)
        return bytes(flash)

    def test_a_backup_with_no_seal_at_all_goes_out_only_where_its_kept_chip_id_is_the_macs(self):
        # Its whole seal sector erased, as on public flashes of the BASICR2's build.
        flash = self.with_seal_sector(b"\xff" * SECTOR)
        self.assertEqual(sonoff.checked_before_sending(self.ctx, lambda: None), flash)
        self.with_seal_sector(b"\xff" * SECTOR, drop=("chip_id",))
        with self.assertRaisesRegex(errors.NothingWritten, "holds no chip seal, and the device's chip is not known"):
            sonoff.checked_before_sending(self.ctx, lambda: FLASH_ID)
        self.with_seal_sector(b"\xff" * SECTOR, chip_id=f"0x{esp8266_seal.chip_id(MAC) ^ 1:06x}")
        with self.assertRaisesRegex(errors.NothingWritten, "taken from another chip"):
            sonoff.checked_before_sending(self.ctx, lambda: None)

    def test_a_backup_with_no_seal_at_all_is_written_back_only_on_the_macs_chip(self):
        flash = self.with_seal_sector(b"\xff" * SECTOR)
        self.device.chip_line = f"chip id: 0x{esp8266_seal.chip_id(MAC) ^ 1:06x}\nflash id: 0x{FLASH_ID:06x}\n"
        before = bytes(self.device.flash)
        with self.assertRaisesRegex(errors.Abort, "holds no chip seal"):
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(bytes(self.device.flash), before)
        # The flash chip's id is not looked at: there is no seal it was made with.
        self.device.chip_line = f"chip id: 0x{esp8266_seal.chip_id(MAC):06x}\nflash id: 0x1440c8\n"
        self.backup = flash
        self.assertEqual(sonoff.step_sonoff_back(self.ctx)["from"], "backup")
        self.assertEqual(bytes(self.device.flash[esp8266_seal.AT:esp8266_seal.AT + SECTOR]), b"\xff" * SECTOR)
        self.assertEqual(bytes(self.device.flash[:SECTOR]), flash[:SECTOR])

    def test_a_seal_erased_in_part_is_no_erased_seal(self):
        erased_word = esp8266_seal.with_word(seal(esp8266_seal.chip_id(MAC), FLASH_ID), 0xFFFFFFFF)
        for sector in (erased_word, bytes(SECTOR), b"\xff" * (SECTOR - 1) + b"\0"):
            self.with_seal_sector(sector)
            with self.assertRaisesRegex(errors.NothingWritten, "chip seal was not made for this device's chip"):
                sonoff.checked_before_sending(self.ctx, lambda: None)
            with self.assertRaisesRegex(errors.Abort, "chip seal was not made for this device's chip"):
                sonoff.step_sonoff_back(self.ctx)

    def test_what_is_put_together_with_no_backup_must_be_sealed(self):
        self.assertIsNotNone(sonoff.seal_refusal(self.with_seal_sector(b"\xff" * SECTOR),
                                                 esp8266_seal.chip_id(MAC), FLASH_ID))

    def test_a_backup_kept_without_its_flash_id_is_held_to_the_one_the_firmware_says(self):
        self.rewrite(self.backup, drop=("flash_id",))
        self.assertEqual(sonoff.checked_before_sending(self.ctx, lambda: FLASH_ID), self.backup)
        with self.assertRaisesRegex(errors.NothingWritten, "chip seal was not made"):
            sonoff.checked_before_sending(self.ctx, lambda: 0x1440C8)
        with self.assertRaisesRegex(errors.NothingWritten, "flash chip's id was not kept with it"):
            sonoff.checked_before_sending(self.ctx, lambda: None)

    def test_tasmota_says_its_flash_chips_id_in_status_4(self):
        self.ctx.device = mock.Mock()
        self.ctx.device.command.return_value = {"StatusMEM": {"FlashChipId": "1440EF", "FlashSize": 1024}}
        self.assertEqual(sonoff.tasmota_flash_id(self.ctx), 0x1440EF)
        self.ctx.device.command.assert_called_once_with("Status 4")
        for said in ({"StatusMEM": {}}, {}, "", {"StatusMEM": {"FlashChipId": "none"}}):
            with self.subTest(said=said):
                self.ctx.device.command.return_value = said
                self.assertIsNone(sonoff.tasmota_flash_id(self.ctx))

    def test_a_backup_kept_for_another_chip_is_refused(self):
        self.rewrite(self.backup, chip_id="0xab0001")
        with self.assertRaisesRegex(errors.NothingWritten, "taken from another chip"):
            sonoff.checked_before_sending(self.ctx, lambda: None)

    def test_a_backup_not_as_its_manifest_says_is_refused(self):
        spoilt = bytearray(self.backup)
        spoilt[0x50000] ^= 1
        for flash, change in ((bytes(spoilt), {}), (self.backup, {"mac": "12:34:56:ab:00:01"})):
            with self.subTest(change=change or "a byte of the flash"):
                self.rewrite(flash, keep_sha256=True, **change)
                with self.assertRaisesRegex(errors.NothingWritten, "not as its manifest says"):
                    sonoff.backup_of(self.ctx)

    def test_a_backup_whose_boot_loader_names_another_size_map_is_refused_nothing_sent_or_written(self):
        # Its boot.bin written back, the installer would write nothing more
        # but sector 0, and the boot loader look for the parameters elsewhere.
        flash = bytearray(self.backup)
        flash[3] = 4 << 4 | flash[3] & 0x0F
        self.rewrite(bytes(flash))
        writes = len(self.device.writes)
        for refused in (lambda: sonoff.checked_before_sending(self.ctx, lambda: None),
                        lambda: sonoff.step_files(self.ctx), lambda: sonoff.step_sonoff_back(self.ctx)):
            with self.assertRaisesRegex(errors.NothingWritten, "names size map 4, not this device's 2") as stopped:
                refused()
            self.assertEqual(failures.class_of(stopped.exception), "backup")
        self.assertEqual(self.device.writes[writes:], [])

    def test_a_backup_whose_parameter_names_the_installer_is_refused(self):
        flash = bytearray(self.backup)
        installer = bytearray(b"\xea\x04" + b"\x00" * 0x200)
        installer[0x40:0x44] = (0xABCD5432).to_bytes(4, "little")
        installer[0x40 + 48:0x40 + 48 + 7] = b"helper\0"
        flash[LAYOUT.user2:LAYOUT.user2 + len(installer)] = installer
        live = esp8266_boot.live_params(self.backup)
        flash[live:live + 8] = esp8266_boot.normal(bytes(flash[live:live + SECTOR]), user2=True)[:8]
        with self.assertRaisesRegex(errors.NothingWritten, "names the installer"):
            sonoff.stock_slot(bytes(flash))
        self.assertEqual(sonoff.stock_slot(self.backup), 0x1000)

    def test_with_no_backup_there_is_nothing_to_hold_before_sending(self):
        # R1 puts together what a backup would have held, sealed for the chip
        # the installer says: A5 found what it needs first.
        with mock.patch.object(records, "find_backup", return_value=None):
            self.assertIsNone(sonoff.checked_before_sending(self.ctx, lambda: None))


# The device's record in its eWeLink account, as the account lists it: the
# key of the account it is in (apikey), its own (devicekey).
ACCOUNT = {"deviceid": FACTORY["deviceid"], "devicekey": FACTORY["factory_apikey"], "apikey": "account-key",
           "extra": {"model": FACTORY["device_model"], "uiid": int(FACTORY["uiid"])}}
INIT_DATA = b"\x05" * 128
# Another S20's identity, as settings restored from it keep it: its MAC
# another chip's.
FOREIGN = sonoff_identity.from_factory({**FACTORY, "deviceid": "10000ab0f0", "sta_mac": "12:34:56:0a:0b:0c",
                                        "sap_mac": "16:34:56:0a:0b:0c"})
# The account's record as eWeLink unreachable leaves it (ctx.account_devices None).
UNREACHABLE = object()
# The account's record of the device as the route looks it up, before a test stands in for it.
ACCOUNT_RECORD = identity.espressif_identity.account_record


class NoBackupTestCase(SonoffBackTestCase):
    """The device as converted, but no backup of it on this computer: going
    back puts together what one would have held."""

    def setUp(self):
        super().setUp()
        self.backup_here = records.find_backup(MAC)
        # The run holds the Wi-Fi it sent the installer with (L2, X3).
        self.ctx.held_wifi = lambda: ("home-wifi", PASSWORD.decode())
        self.ctx.wifi = lambda why=None: self.ctx.held_wifi()
        self.app = sonoff_app()
        self.record = ACCOUNT
        sdk = {"boot_v1.7.bin": boot_bin()[:4080], "esp_init_data_default_v08.bin": INIT_DATA}
        for patch in (mock.patch.object(records, "find_backup", return_value=None),
                      mock.patch.object(esp8266_stores, "KNOWN_KEYS", (hashlib.sha256(KEY).hexdigest(),)),
                      mock.patch.object(sonoff.sonoff_firmware, "offered", side_effect=lambda ctx, found: self.app),
                      mock.patch.object(sonoff.public_copies, "sdk_file", side_effect=sdk.__getitem__),
                      mock.patch.object(identity.espressif_identity, "account_record", side_effect=self.account),
                      mock.patch.object(identity, "dispatch", return_value=("disp.example.test", 443))):
            patch.start()
            self.addCleanup(patch.stop)

    def account(self, ctx, found=None, mac=None):
        """The account's record of the device (self.record), as
        espressif_identity.account_record gives it."""
        if self.record is UNREACHABLE:
            raise identity.AccountUnreachable(identity.espressif_identity.UNREACHABLE)
        return self.record

    def keep(self, kept: bytes, at: int = esp8266_identity.SETTINGS_AT) -> None:
        """The settings the firmware the device runs keeps, at `at`."""
        self.device.flash[at:at + SECTOR] = kept


class HalfConvertedNoBackupTests(NoBackupTestCase):
    """With no backup here: what is put together in its place, sector 0 never
    written under boot.bin, the parameter in the device's own form."""

    def lay_out(self, running: int, version: int = 7, eboot: bool = False) -> None:
        flash = self.device.flash
        flash[:SECTOR] = EBOOT if eboot else self.backup[:SECTOR]
        self.device.running = running
        flash[running:running + 2] = b"\xea\x04"
        for copy in LAYOUT.params:
            param = bytes([flash[copy], (flash[copy + 1] & 0xE0) | version]) + bytes(flash[copy + 2:copy + SECTOR])
            flash[copy:copy + SECTOR] = esp8266_boot.enhanced(param, running, running) if running == HIGH else \
                esp8266_boot.normal(param, user2=running == USER2)
        self.keep(esp8266_identity.esphome_settings(sonoff_identity.from_factory(FACTORY), S20_SAVED_WORDS))

    def test_the_parameter_is_the_devices_own_set_to_user1_and_sector_0_is_never_written(self):
        for version in (2, 7):
            with self.subTest(version=version):
                self.lay_out(USER2, version)
                before = self.live()
                writes = len(self.device.writes)
                self.assertEqual(sonoff.step_sonoff_back(self.ctx)["stages"], ["restore", "parameter"])
                self.assertNotIn(0, [at for at, _, _ in self.device.writes[writes:]])
                self.assertEqual(self.live()[:8], esp8266_boot.normal(before, user2=False)[:8])
                self.assertEqual(bytes(self.device.flash[0x1000:0x1000 + len(self.app)]), self.app)

    def test_written_and_never_restarted_it_is_restarted_into_what_was_written_nothing_written(self):
        self.lay_out(HIGH, eboot=True)
        writes, restarts = len(self.device.writes), self.device.requests.count(("POST", "/restart"))
        with self.assertRaisesRegex(errors.Abort, "started now, nothing written. Run this again with --new to go back"):
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(self.device.writes[writes:], [])
        self.assertEqual(self.device.requests.count(("POST", "/restart")), restarts + 1)


class RebuiltTests(NoBackupTestCase):
    def assert_put_together(self, account_key: str) -> bytes:
        """The flash as R1 left it, Sonoff's firmware put together: boot.bin
        with the device's flash mode for the 1 MB layout, the app in user1,
        its stores, the seal for its chip, the radio's init data, user1
        named to start; no password left in the clear."""
        flash = bytes(self.device.flash)
        self.assertEqual(flash[:SECTOR], boot_bin()[:2] + bytes([EBOOT[2], 0x20]) + boot_bin()[4:])
        self.assertEqual(flash[0x1000:0x1000 + len(self.app)], self.app)
        self.assertEqual(esp8266_identity.from_stores(flash, self.app), sonoff_identity.from_factory(FACTORY))
        settings = esp8266_stores.read(esp8266_stores.current(flash, esp8266_stores.SETTINGS), KEY)
        self.assertEqual((settings["staSsid"], settings["staPwd"], settings["distorHost"], settings["userApikey"]),
                         ("home-wifi", PASSWORD.decode(), "disp.example.test", account_key))
        self.assertTrue(esp8266_seal.binds(flash[esp8266_seal.AT:esp8266_seal.AT + SECTOR],
                                           esp8266_seal.chip_id(MAC), FLASH_ID))
        self.assertEqual(flash[0xFC000:0xFC000 + len(INIT_DATA)], INIT_DATA)
        self.assertEqual(esp8266_boot.chosen(self.live()[:8], LAYOUT).start, esp8266_boot.USER1)
        self.assertEqual(self.leaks, [])
        self.assertNotIn(PASSWORD, flash)
        return flash

    def test_for_a_4_mb_layout_it_names_its_map_and_keeps_its_parameters_at_its_end(self):
        layout = images.LAYOUTS["esp8266-4m"]
        installer = helper.reach(self.ctx)
        with mock.patch.object(helper, "layout_of", return_value=layout):
            flash = sonoff.flash_of(self.ctx, installer, installer.info(), sonoff_identity.from_factory(FACTORY),
                                    self.app, "account-key")
        self.assertEqual((len(flash), esp8266_boot.layout(flash)), (layout.size, layout))
        self.assertEqual(flash[2:4], bytes([EBOOT[2], 0x40]))
        self.assertEqual(flash[layout.init_data:layout.init_data + len(INIT_DATA)], INIT_DATA)
        self.assertEqual(sonoff.stock_slot(flash), esp8266_boot.USER1)
        self.assertEqual(flash[LAYOUT.init_data:LAYOUT.size], b"\xff" * (LAYOUT.size - LAYOUT.init_data))
        # The SDK's check of its parameters, beside the choice: none, never a wrong one.
        self.assertEqual(flash[layout.flag:layout.size], b"\0".ljust(SECTOR, b"\xff"))

    def back_from_kept(self, kept: bytes, at: int = esp8266_identity.SETTINGS_AT) -> None:
        self.keep(kept, at)
        result = sonoff.step_sonoff_back(self.ctx)
        self.assertEqual((result["from"], result["stock_in"]), ("rebuilt", "0x1000"))
        self.assertEqual(self.device.restarts, [0x81000], "into user2, under boot.bin, then onto Sonoff's")
        self.assert_put_together("account-key")
        self.assertEqual(self.ctx.state.data["captures"]["R1.identity"], "kept")

    def test_from_the_identity_kept_at_the_top_of_esphomes_preferences(self):
        self.back_from_kept(esp8266_identity.esphome_settings(sonoff_identity.from_factory(FACTORY), S20_SAVED_WORDS))

    def test_from_the_identity_kept_in_tasmotas_rule3_whichever_copy_of_its_settings(self):
        self.back_from_kept(esp8266_identity.tasmota_rule(bytes(SECTOR), sonoff_identity.from_factory(FACTORY)),
                            esp8266_identity.SETTINGS_AT - 3 * SECTOR)

    def test_from_its_ewelink_record_where_it_keeps_none(self):
        self.app = sonoff_app()
        sonoff.step_sonoff_back(self.ctx)
        self.assert_put_together("account-key")
        self.assertEqual(self.ctx.state.data["captures"]["R1.identity"], "account")

    def test_kept_but_not_in_the_account_it_goes_back_to_be_paired_again(self):
        self.keep(esp8266_identity.esphome_settings(sonoff_identity.from_factory(FACTORY), S20_SAVED_WORDS))
        self.record = None
        with mock.patch.object(sonoff.output, "tell") as told:
            sonoff.step_sonoff_back(self.ctx)
        self.assert_put_together("")
        self.assertIn("pair it again", told.call_args.args[0])

    def test_neither_kept_nor_in_the_account_nothing_is_written(self):
        self.record = None
        writes = len(self.device.writes)
        with self.assertRaisesRegex(errors.NothingWritten, "no Sonoff identity"):
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(len(self.device.writes), writes)

    def test_two_kept_identities_that_differ_write_nothing(self):
        other = sonoff_identity.from_factory({**FACTORY, "deviceid": "10000ab002"})
        self.keep(esp8266_identity.esphome_settings(sonoff_identity.from_factory(FACTORY), S20_SAVED_WORDS))
        self.keep(esp8266_identity.tasmota_rule(bytes(SECTOR), other), esp8266_identity.SETTINGS_AT - SECTOR)
        writes = len(self.device.writes)
        with self.assertRaisesRegex(errors.NothingWritten, "more than one Sonoff identity"):
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(len(self.device.writes), writes)

    def test_an_installer_on_another_chip_than_the_macs_writes_nothing(self):
        # The seal is made for the chip the installer says: held to the MAC
        # first, as a backup is (checked_before_sending).
        self.device.chip_line = f"chip id: 0x{esp8266_seal.chip_id(MAC) ^ 1:06x}\nflash id: 0x{FLASH_ID:06x}\n"
        writes = len(self.device.writes)
        with self.assertRaisesRegex(errors.NothingWritten, "another chip than the one this device's MAC names"):
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(len(self.device.writes), writes)

    def test_a_boot_bin_longer_than_its_sector_writes_nothing(self):
        sdk = {"boot_v1.7.bin": b"\xe9" * (SECTOR + 1), "esp_init_data_default_v08.bin": INIT_DATA}
        writes = len(self.device.writes)
        with mock.patch.object(sonoff.public_copies, "sdk_file", side_effect=sdk.__getitem__), \
                self.assertRaisesRegex(errors.NothingWritten, "boot.bin is 4,097 bytes"):
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(len(self.device.writes), writes)
        self.assertEqual(len(self.device.flash), LAYOUT.size)

    def test_ewelink_not_reached_is_tried_again_and_says_the_device_is_on_the_installer(self):
        for kept in (False, True):   # the account's key is looked up even with the identity kept
            with self.subTest(kept=kept):
                if kept:
                    self.keep(esp8266_identity.esphome_settings(sonoff_identity.from_factory(FACTORY), S20_SAVED_WORDS))
                self.record = UNREACHABLE
                writes = len(self.device.writes)
                with self.assertRaisesRegex(errors.Transient, "eWeLink could not be reached.*runs the installer"):
                    sonoff.step_sonoff_back(self.ctx)
                self.assertEqual(len(self.device.writes), writes)

    def test_another_devices_identity_kept_is_refused_for_the_accounts_record(self):
        # Settings restored from another S20 keep its Rule3: its identity,
        # its MAC another chip's, is never written onto this one.
        self.keep(esp8266_identity.tasmota_rule(bytes(SECTOR), FOREIGN))
        sonoff.step_sonoff_back(self.ctx)
        flash = self.assert_put_together("account-key")
        self.assertNotIn(FOREIGN.factory["deviceid"].encode(), flash)
        self.assertEqual(self.ctx.state.data["captures"]["R1.identity"], "account")

    def test_another_devices_identity_in_the_settings_tasmota_runs_on_is_passed_over_for_its_own(self):
        # Restored into the settings Tasmota runs on; an older copy still
        # holds the device's own, which is taken, not two that differ.
        self.keep(esp8266_identity.tasmota_rule(bytes(SECTOR), FOREIGN))
        self.keep(esp8266_identity.tasmota_rule(bytes(SECTOR), sonoff_identity.from_factory(FACTORY)),
                  esp8266_identity.SETTINGS_AT - 2 * SECTOR)
        self.record = None
        sonoff.step_sonoff_back(self.ctx)
        self.assertNotIn(FOREIGN.factory["deviceid"].encode(), self.assert_put_together(""))
        self.assertEqual(self.ctx.state.data["captures"]["R1.identity"], "kept")

    def test_another_devices_identity_kept_and_none_in_the_account_writes_nothing(self):
        self.keep(esp8266_identity.tasmota_rule(bytes(SECTOR), FOREIGN))
        self.record = None
        writes = len(self.device.writes)
        with self.assertRaisesRegex(errors.NothingWritten, "no Sonoff identity"):
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(len(self.device.writes), writes)

    def test_cut_off_and_run_again_it_reads_sonoffs_factory_store_before_the_account(self):
        # R1 wrote Sonoff's firmware and its stores, then was cut off; the
        # device is no longer in the account, but the store holds the
        # identity, under the key of the app in a user slot.
        for at, sector in esp8266_identity.stores_of(sonoff_identity.from_factory(FACTORY), KEY,
                                                     ("home-wifi", PASSWORD.decode()), ("disp.example.test", 443),
                                                     "account-key").items():
            self.device.flash[at:at + SECTOR] = sector
        self.device.flash[LAYOUT.user2:LAYOUT.user2 + len(self.app)] = self.app
        self.record = None
        sonoff.step_sonoff_back(self.ctx)
        self.assert_put_together("")
        self.assertEqual(self.ctx.state.data["captures"]["R1.identity"], "kept")

    def test_a_factory_store_that_is_not_sound_has_the_user_slots_left_unread(self):
        with mock.patch.object(helper, "stock_parts") as read_slots:
            self.assertIsNone(sonoff.factory_kept(self.ctx, helper.reach(self.ctx)))
        read_slots.assert_not_called()

    def test_put_together_wrong_it_is_not_written(self):
        other = sonoff_identity.from_factory({**FACTORY, "deviceid": "10000ab002"})
        stores_of = esp8266_identity.stores_of
        writes = len(self.device.writes)
        with mock.patch.object(esp8266_identity, "stores_of",
                               side_effect=lambda found, *rest: stores_of(other, *rest)), \
                self.assertRaisesRegex(errors.NothingWritten, "does not read back"):
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(len(self.device.writes), writes)
        with mock.patch.object(sonoff, "seal_refusal", return_value="made-up refusal"), \
                self.assertRaisesRegex(errors.NothingWritten, "does not read back"):
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(len(self.device.writes), writes)

    def test_firmware_other_than_a5_checked_is_refused_then_checked_afresh(self):
        # A5 checked another file than eWeLink offers now.
        self.ctx.state.set_input(sonoff.CHECKED_APP, plans.sha256(sonoff_app("PSF-B01-GL")))
        writes = len(self.device.writes)
        with self.assertRaisesRegex(errors.Abort, "not the one checked before.*stays on the installer"):
            sonoff.step_sonoff_back(self.ctx)
        self.assertEqual(len(self.device.writes), writes)
        self.assertIsNone(self.ctx.state.input(sonoff.CHECKED_APP))
        sonoff.step_sonoff_back(self.ctx)     # run again: the file then offered, checked as A5 checks it
        self.assertEqual(self.device.flash[0x1000:0x1000 + len(self.app)], self.app)

    def test_the_firmware_a5_checked_is_written(self):
        self.ctx.state.set_input(sonoff.CHECKED_APP, plans.sha256(self.app))
        sonoff.step_sonoff_back(self.ctx)
        self.assert_put_together("account-key")

    def test_firmware_not_sonoffs_for_the_model_is_tried_again_nothing_written(self):
        for offered in (sonoff_app("PSF-B01-GL"), b"\xe9" + sonoff_app()[1:], None):
            with self.subTest(offered=offered and offered[:1]):
                self.app = offered
                writes = len(self.device.writes)
                with self.assertRaises(errors.Transient):
                    sonoff.step_sonoff_back(self.ctx)
                self.assertEqual(len(self.device.writes), writes)


class FilesBackTests(NoBackupTestCase):
    """A5 on the way back: what R1 writes back from, checked first."""

    def setUp(self):
        super().setUp()
        self.ctx.device = mock.Mock()
        self.ctx.state.set_input("source", "tasmota")

    def tasmota_keeps(self, text: str) -> None:
        self.ctx.device.command.return_value = {"Rule3": {"State": "OFF", "Rules": text}}

    def test_from_tasmota_the_identity_it_keeps_and_the_firmware_eWeLink_offers(self):
        self.record = None
        self.tasmota_keeps(sonoff_identity.to_text(sonoff_identity.from_factory(FACTORY)).decode())
        self.assertEqual(sonoff.step_files(self.ctx), {"from": "rebuilt", "identity": "kept"})
        self.ctx.device.command.assert_called_with("Rule3")
        self.assertEqual(self.ctx.state.input(sonoff.CHECKED_APP), plans.sha256(self.app))

    def test_another_devices_identity_tasmota_keeps_is_refused_for_the_accounts_record(self):
        self.tasmota_keeps(sonoff_identity.to_text(FOREIGN).decode())
        self.assertEqual(sonoff.step_files(self.ctx), {"from": "rebuilt", "identity": "account"})
        from tools.autoflash.routes import esp8266
        self.assertIn("account's record", esp8266.sonoff_without_backup(self.ctx, "tasmota"))
        self.record = None
        with self.assertRaisesRegex(errors.NothingWritten, "no Sonoff identity"):
            sonoff.step_files(self.ctx)

    def test_with_none_kept_its_ewelink_record_and_with_neither_nothing_is_written(self):
        self.tasmota_keeps("")
        self.assertEqual(sonoff.step_files(self.ctx), {"from": "rebuilt", "identity": "account"})
        self.record = None
        with self.assertRaisesRegex(errors.NothingWritten, "no Sonoff identity"):
            sonoff.step_files(self.ctx)

    def test_tasmota_not_answering_its_rule_is_passed_over_for_the_account(self):
        for failed in (DeviceError("no answer"), OSError("timed out")):
            with self.subTest(failed=type(failed).__name__):
                self.ctx.device.command.side_effect = failed
                self.assertEqual(sonoff.step_files(self.ctx), {"from": "rebuilt", "identity": "account"})

    def test_ewelink_not_reached_is_tried_again_nothing_written_never_no_record(self):
        self.tasmota_keeps("")
        self.record = UNREACHABLE
        for source in ("tasmota", "esphome"):
            with self.subTest(source=source):
                self.ctx.state.set_input("source", source)
                with self.assertRaisesRegex(errors.Transient, "eWeLink could not be reached.*Nothing has been "
                                            "written") as raised:
                    sonoff.step_files(self.ctx)
                self.assertNotIsInstance(raised.exception, errors.NothingWritten)
        # Tasmota keeping it, the account is not needed.
        self.ctx.state.set_input("source", "tasmota")
        self.tasmota_keeps(sonoff_identity.to_text(sonoff_identity.from_factory(FACTORY)).decode())
        self.assertEqual(sonoff.step_files(self.ctx)["identity"], "kept")

    def test_esphome_is_not_asked_and_with_no_record_nothing_is_written(self):
        self.ctx.state.set_input("source", "esphome")
        self.assertEqual(sonoff.step_files(self.ctx), {"from": "rebuilt", "identity": "account"})
        self.ctx.device.command.assert_not_called()
        self.record = None
        with self.assertRaisesRegex(errors.NothingWritten, "no Sonoff identity"):
            sonoff.step_files(self.ctx)

    def test_firmware_not_to_be_had_now_is_tried_again(self):
        self.tasmota_keeps("")
        self.app = None
        with self.assertRaisesRegex(errors.Transient, "eWeLink offers no Sonoff firmware"):
            sonoff.step_files(self.ctx)

    def test_with_the_backup_here_it_is_the_backup(self):
        records.find_backup.return_value = self.backup_here
        self.assertEqual(sonoff.step_files(self.ctx), {"from": "backup"})
        self.ctx.device.command.assert_not_called()

    def test_what_going_back_uses_is_said_once_chosen(self):
        from tools.autoflash.routes import esp8266
        self.tasmota_keeps(sonoff_identity.to_text(sonoff_identity.from_factory(FACTORY)).decode())
        self.assertIn("identity the device keeps", esp8266.sonoff_without_backup(self.ctx, "tasmota"))
        self.tasmota_keeps("")
        self.assertIn("account's record", esp8266.sonoff_without_backup(self.ctx, "tasmota"))
        self.assertIn("identity the device keeps - or, failing that", esp8266.sonoff_without_backup(self.ctx, "esphome"))
        self.record = None
        self.assertIsNone(esp8266.sonoff_without_backup(self.ctx, "tasmota"))
        self.assertIsNone(esp8266.sonoff_without_backup(self.ctx, "esphome"))

    def test_from_a_tasmota_without_its_template_as_from_tasmota(self):
        # A run begun anew on the Tasmota a stopped one left: its Rule3 too.
        from tools.autoflash.routes import esp8266
        self.ctx.state.set_input("source", "untemplated")
        self.record = None
        self.tasmota_keeps(sonoff_identity.to_text(sonoff_identity.from_factory(FACTORY)).decode())
        self.assertEqual(sonoff.step_files(self.ctx), {"from": "rebuilt", "identity": "kept"})
        self.assertIn("identity the device keeps", esp8266.sonoff_without_backup(self.ctx, "untemplated"))

    def test_ewelink_not_reached_once_chosen_stops_saying_so(self):
        from tools.autoflash.routes import esp8266
        self.tasmota_keeps("")
        self.record = UNREACHABLE
        for source in ("tasmota", "esphome"):
            with self.subTest(source=source), \
                    self.assertRaisesRegex(errors.Transient, "eWeLink could not be reached.*Nothing has been written"):
                esp8266.sonoff_without_backup(self.ctx, source)
        self.tasmota_keeps(sonoff_identity.to_text(sonoff_identity.from_factory(FACTORY)).decode())
        self.assertIn("identity the device keeps", esp8266.sonoff_without_backup(self.ctx, "tasmota"))

    def test_a_backup_cut_short_holds_no_identity(self):
        records.find_backup.return_value = self.backup_here
        flash = self.backup_here.directory / "flash.bin"
        for length in (3, 0x1010, 0x75000):
            with self.subTest(length=length):
                flash.chmod(0o600)
                flash.write_bytes(self.backup[:length])
                self.assertIsNone(identity.from_backup(self.ctx))


class FilesFromInstallerTests(NoBackupTestCase):
    """A5, and what going back is said to use once chosen
    (sonoff_without_backup), on a run begun on the installer with no backup
    here and no account record: what R1 can really use counts - Sonoff's
    firmware whole and next to start, or the identity it reads through the
    installer - asked of the installer where it is, up on its own network
    too, where the run has no address for it."""

    def setUp(self):
        super().setUp()
        self.ctx.state.set_input("source", "installer")
        self.ctx.state.set_input("firmware", "sonoff")
        self.ctx.state.set_input("device_ip", None)   # up on its own network
        self.record = None

    def test_a5_counts_the_identity_the_installer_reads(self):
        self.keep(esp8266_identity.esphome_settings(sonoff_identity.from_factory(FACTORY), S20_SAVED_WORDS))
        self.assertEqual(sonoff.step_files(self.ctx), {"from": "rebuilt", "identity": "kept"})
        self.assertEqual(self.ctx.state.input(sonoff.CHECKED_APP), plans.sha256(self.app))

    def test_a5_fetches_what_it_needs_before_this_computer_joins_the_installers_network(self):
        # Its own network reaches no internet: joined first (B4 did, before
        # A5), eWeLink's record and its firmware were out of reach there.
        from tools.autoflash.routes.espressif import installer
        joined = []
        listed = {**ACCOUNT, "params": {"staMac": MAC}}

        def offered(ctx, found):
            if joined:
                raise OSError("no internet on the installer's own network")
            return self.app
        # The account's devices, as eWeLink lists them: none where it is not reached.
        self.ctx.account_devices = lambda: None if joined else [listed]
        with mock.patch.object(installer, "reach_bridge", side_effect=lambda ctx, **_: joined.append(1) or self.host), \
                mock.patch.object(sonoff.sonoff_firmware, "offered", side_effect=offered), \
                mock.patch.object(identity.espressif_identity, "account_record", ACCOUNT_RECORD):
            self.assertEqual(sonoff.step_files(self.ctx), {"from": "rebuilt", "identity": "account"})
            self.assertTrue(joined)
            # R1 takes them from the run as well, in this run of the tool.
            found = identity.from_account(self.ctx)
            self.assertEqual(identity.account_record(self.ctx, found), listed)
            self.assertEqual(sonoff.official_app(self.ctx, found)[0], sonoff.checked_app(self.app, found.model))
            # Another device's, never.
            self.ctx.state.set_input("device_mac", "12:34:56:00:00:01")
            self.assertIsNone(identity.account_record(self.ctx))

    def test_a5_with_nothing_to_fetch_first_goes_on_as_before(self):
        # No account record: what the installer reads counts, as before.
        self.keep(esp8266_identity.esphome_settings(sonoff_identity.from_factory(FACTORY), S20_SAVED_WORDS))
        with mock.patch.object(sonoff.sonoff_firmware, "offered", side_effect=lambda ctx, found: self.app) as asked:
            self.assertEqual(sonoff.step_files(self.ctx), {"from": "rebuilt", "identity": "kept"})
        asked.assert_called_once()

    def test_a5_with_nothing_to_use_writes_nothing(self):
        with self.assertRaisesRegex(errors.NothingWritten, "no Sonoff identity(.|\n)*The device stays on the "
                                   "installer, and can still go on to Tasmota or ESPHome"):
            sonoff.step_files(self.ctx)

    def test_on_its_own_network_what_it_uses_is_found_there_never_waited_for_at_no_address(self):
        from tools.autoflash.routes import esp8266
        with mock.patch.object(helper, "restarts_into_sonoff", side_effect=AssertionError("asked")):
            self.assertEqual(esp8266.sonoff_without_backup(self.ctx, "installer"), esp8266.INSTALLER_DECIDES)

    def test_on_the_home_network_the_installer_is_asked_as_r1_asks_it(self):
        from tools.autoflash.routes import esp8266
        self.ctx.state.set_input("device_ip", self.host)
        self.assertIsNone(esp8266.sonoff_without_backup(self.ctx, "installer"))
        self.keep(esp8266_identity.esphome_settings(sonoff_identity.from_factory(FACTORY), S20_SAVED_WORDS))
        self.assertIn("identity the device keeps", esp8266.sonoff_without_backup(self.ctx, "installer"))


class RecordKindTests(NoBackupTestCase):
    """A kind whose newest Sonoff firmware keeps the earlier record, with no
    backup of the device here: refused, nothing written or fetched, wherever
    it goes back from and whatever identity there is."""

    def setUp(self):
        super().setUp()
        kind = dataclasses.replace(kinds.SONOFF_S20, sonoff_keeps=esp8266_record.RECORD)
        self.ctx.device = mock.Mock()
        self.ctx.device.command.return_value = {"Rule3": {"Rules": sonoff_identity.to_text(
            sonoff_identity.from_factory(FACTORY)).decode()}}
        self.keep(esp8266_identity.esphome_settings(sonoff_identity.from_factory(FACTORY), S20_SAVED_WORDS))
        patch = mock.patch.object(kinds, "of_run", return_value=kind)
        patch.start()
        self.addCleanup(patch.stop)
        self.why = re.escape(sonoff.BACKUP_ALONE.format(kind=kind.name))

    def refused(self, run) -> None:
        with self.assertRaisesRegex(errors.NothingWritten, self.why) as stopped:
            run()
        self.assertEqual(failures.class_of(stopped.exception), "backup")
        identity.espressif_identity.account_record.assert_not_called()
        sonoff.sonoff_firmware.offered.assert_not_called()

    def test_it_is_refused_as_it_is_chosen_and_at_a5(self):
        from tools.autoflash.routes import esp8266
        for source in ("tasmota", "untemplated", "esphome", "installer"):
            with self.subTest(source):
                self.ctx.state.set_input("source", source)
                self.ctx.state.set_input("device_ip", self.host)
                self.refused(lambda source=source: esp8266.sonoff_without_backup(self.ctx, source))
                self.refused(lambda: sonoff.step_files(self.ctx))

    def test_r1_puts_nothing_together_where_the_backup_has_gone_since(self):
        writes = len(self.device.writes)
        installer = helper_protocol.Helper(self.host)
        self.refused(lambda: sonoff.flash_to_restore(self.ctx, installer, installer.info()))
        self.assertEqual(len(self.device.writes), writes)

    def test_on_the_installers_own_network_only_a_sonoff_firmware_still_whole_is_counted_on(self):
        from tools.autoflash.routes import esp8266
        self.ctx.state.set_input("source", "installer")
        self.ctx.state.set_input("firmware", "sonoff")
        self.ctx.state.set_input("device_ip", None)
        self.assertEqual(esp8266.sonoff_without_backup(self.ctx, "installer"), esp8266.ONLY_IF_WHOLE)
        self.refused(lambda: sonoff.step_files(self.ctx))   # and nothing fetched first

    def test_with_its_backup_here_it_goes_back_as_any(self):
        records.find_backup.return_value = self.backup_here
        self.ctx.state.set_input("source", "tasmota")
        self.assertEqual(sonoff.step_files(self.ctx), {"from": "backup"})

    def test_a_backup_not_read_going_in_says_there_is_no_way_back_without_one(self):
        self.assertIn(helper.NO_WAY_BACK_AT_ALL, str(helper.stopped_without_backup(self.ctx)))


class FromTasmotaTests(SonoffBackTestCase):
    """L2: the installer sent to Tasmota's update page once the backup is held
    to the device, Tasmota answering Status 4 with its flash chip's id."""

    def setUp(self):
        super().setUp()
        self.ctx.device = mock.Mock()
        self.ctx.device.command.return_value = {"StatusMEM": {"FlashChipId": f"{FLASH_ID:06X}"}}
        self.ctx.device.uptime_seconds.return_value = 100   # up a while: past its quick-power-cycle erase
        self.ctx.device.is_safeboot.return_value = False
        for patch in (mock.patch.object(sonoff, "installer_running", return_value=None),
                      mock.patch.object(sonoff.handover, "consent_to_leave"),
                      mock.patch.object(sonoff, "installer_image", return_value=b"image"),
                      mock.patch.object(sonoff.tasmota, "official", return_value=EBOOT),
                      mock.patch.object(sonoff, "answered", return_value={"installer_at": "0x1000"})):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_backup_kept_without_its_flash_id_is_held_to_tasmotas(self):
        self.rewrite(self.backup, drop=("flash_id",))
        self.assertEqual(sonoff.step_helper_from_tasmota(self.ctx),
                         {"installer_at": "0x1000", "sends": 1, "signal_dbm": None})
        self.ctx.device.upload_image.assert_called_once()
        self.ctx.device.command.return_value = {"StatusMEM": {"FlashChipId": "1440C8"}}
        self.ctx.device.upload_image.reset_mock()
        with self.assertRaisesRegex(errors.NothingWritten, "chip seal was not made"):
            sonoff.step_helper_from_tasmota(self.ctx)
        self.ctx.device.upload_image.assert_not_called()

    def answering(self, signal=None, ssid="home-wifi", scan=("home-wifi",)):
        """Tasmota answering Status 11 with `signal` on `ssid`, SetOption56
        off, and WifiScan with the networks `scan`; None for `signal`:
        Tasmota minimal, which knows none of these commands."""
        def command(cmnd, **_kwargs):
            if signal is None:
                return {"Command": "Unknown"}
            if cmnd.startswith("SetOption56"):
                return {"SetOption56": "OFF"}
            if cmnd.startswith("WifiScan"):
                return {"WiFiScan": {f"NET{n}": {"SSId": name} for n, name in enumerate(scan, 1)}}
            return {}
        self.ctx.device.command.side_effect = command
        self.ctx.device.wifi_status.return_value = {} if signal is None else {"SSId": ssid, "Signal": signal}

    def test_the_signal_tasmota_reports_is_read_before_anything_is_sent(self):
        # As the Espressif route's L2 reads it (tasmota.signal_leaving).
        self.answering(-60)
        with mock.patch.object(sonoff.espressif_tasmota, "rejoin") as rejoined, \
                mock.patch.object(sonoff.output, "say") as said:
            self.assertEqual(sonoff.step_helper_from_tasmota(self.ctx)["signal_dbm"], -60)
        rejoined.assert_not_called()
        said.assert_any_call("Wi-Fi signal at the device: -60 dBm.")

    def test_a_weak_signal_is_read_again_once_tasmota_has_rejoined(self):
        # It stays on the access point it joined, however far (issue #26).
        self.answering(-89)
        with mock.patch.object(sonoff.espressif_tasmota, "rejoin",
                               return_value=join.Rejoined(-61, "tasmota-rejoined")) as rejoined, \
                mock.patch.object(join.prompts, "ask_choice") as asked:
            self.assertEqual(sonoff.step_helper_from_tasmota(self.ctx)["signal_dbm"], -61)
        rejoined.assert_called_once_with(self.ctx)
        asked.assert_not_called()
        self.ctx.device.upload_image.assert_called_once()

    def test_a_weak_signal_its_own_scan_misses_is_not_restarted_and_goes_on(self):
        # A hidden network: SetOption56 on, Tasmota would never join it again.
        # Not too weak for the installer's upload: nobody is asked.
        self.answering(-89, scan=("neighbours-wifi",))
        with mock.patch.object(join.prompts, "ask_choice") as asked, \
                mock.patch.object(sonoff, "installer_size", return_value=305_000), \
                mock.patch.object(sonoff.espressif_tasmota.restart, "restart_tasmota") as restarted:
            self.assertEqual(sonoff.step_helper_from_tasmota(self.ctx)["signal_dbm"], -89)
        restarted.assert_not_called()
        asked.assert_not_called()
        self.ctx.device.upload_image.assert_called_once()

    def test_a_signal_too_weak_for_the_installer_s_upload_is_asked_about(self):
        # Weighed against what L2 uploads, in the time Tasmota is given to take it.
        self.answering(-99, scan=("neighbours-wifi",))
        weighed = []
        too_weak = join.too_weak
        with mock.patch.object(join.prompts, "section"), \
                mock.patch.object(sonoff, "installer_size", return_value=305_000), \
                mock.patch.object(join, "too_weak", side_effect=lambda signal, transfer: (
                    weighed.append(transfer), too_weak(signal, transfer))[1]), \
                mock.patch.object(join.prompts, "ask_choice", return_value=0), \
                mock.patch.object(sonoff.espressif_tasmota.restart, "restart_tasmota") as restarted, \
                self.assertRaisesRegex(errors.Abort, "weak Wi-Fi signal; nothing was written"):
            sonoff.step_helper_from_tasmota(self.ctx)
        self.assertEqual(weighed, [join.Transfer(305_000, resend.ANSWER_WITHIN)])
        restarted.assert_not_called()
        self.assertNotIn(mock.call("SetOption56 1"), self.ctx.device.command.call_args_list)
        sonoff.handover.consent_to_leave.assert_not_called()
        self.ctx.device.upload_image.assert_not_called()

    def test_tasmota_minimal_saying_no_signal_goes_on_unchecked(self):
        # Tasmota minimal has no Status, SetOption or WifiScan: said in run.log only.
        self.answering(None)
        with mock.patch.object(sonoff.espressif_tasmota, "rejoin") as rejoined, \
                mock.patch.object(sonoff.espressif_tasmota.output, "log_only") as logged:
            self.assertEqual(sonoff.step_helper_from_tasmota(self.ctx)["signal_dbm"], None)
        rejoined.assert_not_called()
        logged.assert_any_call("    Tasmota did not say its Wi-Fi signal (Status 11): it is not checked.")
        self.ctx.device.upload_image.assert_called_once()

    def test_on_a_safeboot_the_signal_is_not_read(self):
        # As the Espressif route's L2 leaves it (tasmota.signal_leaving): a
        # safeboot has no Wi-Fi status, nor a restart onto the strongest.
        self.answering(-89)
        self.ctx.device.is_safeboot.return_value = True
        with mock.patch.object(sonoff.espressif_tasmota, "rejoin") as rejoined:
            self.assertEqual(sonoff.step_helper_from_tasmota(self.ctx)["signal_dbm"], None)
        rejoined.assert_not_called()
        self.ctx.device.wifi_status.assert_not_called()

    def restarted(self, refusals: list, uptimes: list | None = None):
        """step_helper_from_tasmota with the uploads raising `refusals` in
        turn (None: taken), every one after them taken; Tasmota restarted
        for each refusal, its uptime then `uptimes` in turn. What it
        returned or raised, the restarts and the sleeps."""
        self.ctx.device.upload_image.side_effect = list(refusals) + [None] * resend.SENDS
        self.ctx.device.uptime_seconds.side_effect = list(uptimes or []) + [100] * 10
        self.sent_by = []   # how many sends there were as the erase was waited for
        self.ctx.state.set_input("device_ip", "192.0.2.50")
        # sonoff.time and sonoff.tasmota.time are the one time module: one patch.
        self.assertIs(sonoff.time, sonoff.tasmota.time)
        with mock.patch.object(sonoff.tasmota.espressif_tasmota, "restart_after_upload") as restarts, \
                mock.patch.object(sonoff.time, "sleep", side_effect=lambda _seconds: self.sent_by.append(
                    self.ctx.device.upload_image.call_count)) as sleeps, \
                mock.patch.object(sonoff.output, "tell") as told:
            try:
                result = sonoff.step_helper_from_tasmota(self.ctx)
            except errors.Abort as exc:
                result = exc
        return result, restarts, sleeps.call_args_list, [str(c.args[0]) for c in told.call_args_list]

    def test_refused_it_is_restarted_and_sent_again(self):
        # Seen in the emulator on the Espressif route's L2: an upload cut
        # part way leaves the next refused, "Not enough space", a latched
        # error and no build too big (docs/espressif-research.md).
        result, restarts, _, told = self.restarted([UploadRefused("Not enough space")])
        self.assertEqual(result, {"installer_at": "0x1000", "sends": 2, "signal_dbm": None})
        restarts.assert_called_once_with(self.ctx)
        self.assertEqual(self.ctx.device.upload_image.call_count, 2)
        self.assertIn("    Tasmota refused the installer (Not enough space): restarting it and sending again "
                      "(2 of 3).", told)

    def test_cut_and_answering_as_nothing_tasmota_is_restarted_and_looked_for_again(self):
        # Restart 1, or the person asked to switch it off and on where it
        # does not answer; then found as it came back.
        sonoff.answered.side_effect = [resend.Unseen("the installer did not answer"), {"installer_at": "0x1000"}]
        result, restarts, _, told = self.restarted([ConnectionResetError("reset")])
        self.assertEqual(result, {"installer_at": "0x1000", "sends": 1, "signal_dbm": None})
        restarts.assert_called_once_with(self.ctx)
        self.assertIn("    Neither the installer nor Tasmota answers: restarting the device and looking again.", told)

    def test_cut_and_tasmota_answering_still_it_is_restarted_before_the_next_send(self):
        sonoff.answered.side_effect = [None, {"installer_at": "0x1000"}]
        result, restarts, _, told = self.restarted([ConnectionResetError("reset")])
        self.assertEqual(result, {"installer_at": "0x1000", "sends": 2, "signal_dbm": None})
        restarts.assert_called_once_with(self.ctx)
        self.assertIn("    Still on Tasmota, the upload cut part way: restarting it and sending again (2 of 3).", told)

    def test_sent_again_only_once_its_power_cycle_erase_has_passed(self):
        # Restarted, Tasmota erases a sector inside where the upload is
        # staged at POWER_CYCLE_TIME of uptime (esp8266_tasmota): an upload
        # staged past it before then is copied over the app, damaged.
        # Its uptime before the first send (up a while), as it is found back
        # (3 s), then as the wait asks (4 s).
        result, _, slept, _ = self.restarted([UploadRefused("Not enough space")], uptimes=[100, 3, 4])
        self.assertEqual(result, {"installer_at": "0x1000", "sends": 2, "signal_dbm": None})
        self.assertIn(mock.call(sonoff.tasmota.esp8266_tasmota.UPDATE_EARLIEST_UPTIMESEC - 4), slept)
        self.assertEqual(self.sent_by, [1])
        self.assertEqual(self.ctx.device.upload_image.call_count, 2)

    def test_the_first_send_too_waits_for_its_power_cycle_erase(self):
        # Switched on, or back from a power cut, just before the run: Tasmota
        # answers some 4 s after it starts, its erase at 8 s inside where the
        # installer is staged - copied over Tasmota damaged, nothing starts.
        result, restarts, slept, _ = self.restarted([], uptimes=[4, 30])
        self.assertEqual(result, {"installer_at": "0x1000", "sends": 1, "signal_dbm": None})
        restarts.assert_not_called()
        self.assertEqual(slept, [mock.call(sonoff.tasmota.esp8266_tasmota.UPDATE_EARLIEST_UPTIMESEC - 4)])
        self.assertEqual(self.sent_by, [0])
        self.ctx.device.upload_image.assert_called_once()

    def test_refused_every_time_the_run_stops_saying_it_runs_as_before(self):
        result, restarts, _, told = self.restarted([UploadRefused("Upload buffer miscompare")] * resend.SENDS)
        self.assertIsInstance(result, errors.Abort)
        self.assertRegex(str(result), "^Tasmota did not take the installer, sent 3 times, refusing it the last "
                                      "\\(Upload buffer miscompare\\)\\. It runs as it did before$")
        self.assertEqual(self.ctx.device.upload_image.call_count, resend.SENDS)
        self.assertEqual(restarts.call_count, resend.SENDS)   # the last too, for the next run's send
        self.assertEqual([t for t in told if "sending again" in t],
                         ["    Tasmota refused the installer (Upload buffer miscompare): restarting it and sending "
                          "again (2 of 3).",
                          "    Tasmota refused the installer (Upload buffer miscompare): restarting it and sending "
                          "again (3 of 3)."])

    def no_room_stop(self, free: int | None, image: int = 307_200) -> str:
        """The run's stop where every send is refused "Not enough space",
        Tasmota saying `free` KB in Status 4 (None: not saying it), the
        installer `image` bytes long."""
        said = {"FlashChipId": f"{FLASH_ID:06X}"} | ({} if free is None else {"Free": free})
        self.ctx.device.command.return_value = {"StatusMEM": said}
        self.ctx.device.upload_image.reset_mock()
        with mock.patch.object(sonoff, "installer_image", return_value=bytes(image)):
            result, *_ = self.restarted([UploadRefused("Not enough space")] * resend.SENDS)
        self.assertIsInstance(result, errors.Abort)
        self.assertEqual(self.ctx.device.upload_image.call_count, resend.SENDS)
        return str(result)

    def test_no_room_says_the_room_and_the_installers_size_then_tasmotas_own_update(self):
        # tasmota-sensors 16.0.0 in the emulator: Status 4 Free 280, a
        # 307,200-byte upload refused "Not enough space"; its own update from
        # the official URL took minimal, then the official build.
        stop = self.no_room_stop(280)
        self.assertEqual(stop, "Tasmota did not take the installer, sent 3 times, refusing it the last (Not enough "
                               "space). It runs as it did before. Its build leaves 282,624 bytes for an update "
                               "through its upload page; the installer needs 307,200. On Tasmota's Firmware Upgrade "
                               "page, under Use web server, set OTA Url to "
                               "http://ota.tasmota.com/tasmota/release/tasmota.bin.gz and press Start upgrade: "
                               "Tasmota takes its minimal build first if it must, then the official one. Then run "
                               "this again")
        self.ctx.device.command.assert_called_with("Status 4")
        self.assertEqual(failures.classify(stop), "not-taken")

    def test_no_room_unsaid_is_only_likely(self):
        stop = self.no_room_stop(None)
        self.assertRegex(stop, "It runs as it did before\\. Its build likely leaves too little room for the "
                               "installer\\. On Tasmota's Firmware Upgrade page, under Use web server, set OTA Url to "
                               + re.escape(sonoff.OFFICIAL_OTA_URL) + " .*Then run this again$")

    def test_no_room_is_not_said_where_tasmota_has_the_room(self):
        # The pinned 16.0.0 says 352 KB, 356,352 bytes for an upload: "Not
        # enough space" there is not the room's (a failed flash write says it too).
        self.assertEqual(self.no_room_stop(352), "Tasmota did not take the installer, sent 3 times, refusing it "
                                                 "the last (Not enough space). It runs as it did before")
        self.assertIn(sonoff.OFFICIAL_OTA_URL, self.no_room_stop(352, image=356_353))

    def test_the_room_is_tasmotas_free_sketch_space_less_its_spare_sector(self):
        # Free is getFreeSketchSpace() / 1024: the room upload_room gives the
        # app's size, as in the emulator (16.0.0: 352; sensors: 280).
        for app_size, free in ((667_056, 352), (739_088, 280)):
            with self.subTest(app_size=app_size):
                self.ctx.device.command.return_value = {"StatusMEM": {"Free": free}}
                self.assertEqual(sonoff.tasmota_upload_room(self.ctx), esp8266_tasmota.upload_room(app_size))
        for said in ({}, {"StatusMEM": {}}, {"StatusMEM": {"Free": "?"}}, None):
            with self.subTest(said=said):
                self.ctx.device.command.return_value = said
                self.assertIsNone(sonoff.tasmota_upload_room(self.ctx))
        self.ctx.device.command.side_effect = sonoff.DeviceError("no answer")
        self.assertIsNone(sonoff.tasmota_upload_room(self.ctx))

    def test_no_room_is_judged_by_the_last_send_alone(self):
        # The first send's words, before any restart, may be a latched
        # error's, whatever they are; the last send's, after a restart, are not.
        for first, last, advised in (("Upload aborted", "Not enough space", True),
                                     ("Not enough space", "Upload aborted", False)):
            with self.subTest(first=first, last=last):
                self.ctx.device.upload_image.reset_mock()
                result, *_ = self.restarted([UploadRefused(first)]
                                            + [UploadRefused(last)] * (resend.SENDS - 1))
                self.assertIsInstance(result, errors.Abort)
                self.assertEqual(sonoff.OFFICIAL_OTA_URL in str(result), advised, str(result))

    def test_not_back_from_its_restart_the_run_stops_saying_it_runs_as_before(self):
        self.ctx.device.upload_image.side_effect = UploadRefused("Not enough space")
        with mock.patch.object(sonoff.tasmota.espressif_tasmota, "restart_after_upload"), \
                mock.patch.object(sonoff.tasmota.join, "wait_for",
                                  side_effect=errors.Abort("Tasmota did not answer")), \
                self.assertRaisesRegex(resend.GaveUp, "^Tasmota did not answer again after it was restarted\\. It "
                                                      "runs as it did before$"):
            sonoff.step_helper_from_tasmota(self.ctx)
        self.ctx.device.upload_image.assert_called_once()


class FromESPHomeTests(SonoffBackTestCase):
    """X3: the installer sent to ESPHome as its own update, on the port
    ESPHome's update service has on an ESP8266, 8266 - not an ESP32's 3232,
    where nothing answers."""

    def setUp(self):
        super().setUp()
        self.ctx.state.set_input("device_ip", "192.0.2.50")
        self.ports = []
        for patch in (mock.patch.object(sonoff, "installer_running", return_value=None),
                      mock.patch.object(sonoff.handover, "consent_to_leave"),
                      mock.patch.object(sonoff, "installer_image", return_value=b"image"),
                      mock.patch.object(sonoff.espressif_images, "published_image", return_value=EBOOT),
                      mock.patch.object(sonoff, "answered", return_value={"installer_at": "0x1000"}),
                      mock.patch.object(handover.esphome_ota, "probe",
                                        side_effect=lambda host, **kw: self.ports.append(kw.get("port")) or "offer"),
                      mock.patch.object(handover.join, "wait_for",
                                        side_effect=lambda ctx, check, what: check("192.0.2.50")),
                      mock.patch.object(sonoff.onward.esphome, "signal", return_value=-58)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_it_asks_and_sends_on_the_esp8266s_update_port(self):
        with mock.patch.object(sonoff.unlock, "unlock_esphome") as unlocked, \
                mock.patch.object(sonoff.handover, "send_as_esphome_update", return_value=3.9) as sent:
            self.assertEqual(sonoff.step_helper_from_esphome(self.ctx),
                             {"installer_at": "0x1000", "seconds": 3.9, "sends": 1})
        self.assertEqual(self.ports, [8266])
        unlocked.assert_called_once_with(self.ctx)
        # Its signal read and kept as the Espressif route's X3 reads and keeps
        # it (onward.esphome_signal), in the run's record once, not again
        # from the step's result.
        sonoff.onward.esphome.signal.assert_called_once_with("192.0.2.50", None)
        self.assertEqual(self.ctx.state.data["captures"]["X3.signal_dbm"], -58)
        sent.assert_called_once_with(self.ctx, b"image", "the installer")
        self.assertEqual(sonoff.unlock.esphome_port(self.ctx), 8266)   # where both ask and send
        sonoff.answered.assert_called_once_with(self.ctx, sonoff.esphome.is_esphome)

    def test_refused_or_cut_it_is_sent_again_within_the_run(self):
        # As the Espressif route's X3: ESPHome drops an update it refused,
        # and one cut part way, so the same run sends it again.
        sonoff.answered.side_effect = [None, {"installer_at": "0x1000"}]
        with mock.patch.object(sonoff.unlock, "unlock_esphome"), \
                mock.patch.object(sonoff.resend.output, "tell") as told, \
                mock.patch.object(sonoff.handover, "send_as_esphome_update", side_effect=[
                    handover.UpdateRefused("refused", "the image does not fit the slot"),
                    handover.UpdateCut("cut", "cut"), 3.9]) as sent:
            result = sonoff.step_helper_from_esphome(self.ctx)
        self.assertEqual(result, {"installer_at": "0x1000", "seconds": 3.9, "sends": 3})
        self.assertEqual(sent.call_count, 3)
        self.assertEqual(self.ports, [8266] * 3)   # its update service waited for before each
        self.assertEqual([str(c.args[0]) for c in told.call_args_list],
                         ["    ESPHome refused the installer (the image does not fit the slot): sending again "
                          "(2 of 3).", "    Still on ESPHome: sending the installer again (3 of 3)."])

    def test_never_taken_the_run_stops_saying_esphome_runs_on(self):
        sonoff.answered.return_value = None
        with mock.patch.object(sonoff.unlock, "unlock_esphome"), mock.patch.object(sonoff.resend.output, "tell"), \
                mock.patch.object(sonoff.handover, "send_as_esphome_update", return_value=3.9) as sent, \
                self.assertRaisesRegex(errors.Abort, "^ESPHome did not take the installer, sent 3 times\\. It runs "
                                                     "as it did before$"):
            sonoff.step_helper_from_esphome(self.ctx)
        self.assertEqual(sent.call_count, resend.SENDS)

    def test_a_signal_too_weak_is_asked_about_before_anything_is_sent(self):
        # Weighed against the installer sent as an update, in ESPHome's time:
        # each block of it, so asked about only where almost nothing gets through.
        sonoff.onward.esphome.signal.return_value = -100
        weighed = []
        too_weak = join.too_weak
        with mock.patch.object(sonoff.unlock, "unlock_esphome"), \
                mock.patch.object(sonoff.handover, "send_as_esphome_update") as sent, \
                mock.patch.object(sonoff, "installer_size", return_value=305_000), \
                mock.patch.object(join, "too_weak", side_effect=lambda signal, transfer: (
                    weighed.append(transfer), too_weak(signal, transfer))[1]), \
                mock.patch.object(join.prompts, "section"), \
                mock.patch.object(join.prompts, "ask_choice", return_value=0), \
                self.assertRaisesRegex(errors.Abort, "weak Wi-Fi signal"):
            sonoff.step_helper_from_esphome(self.ctx)
        self.assertEqual(weighed, [join.Transfer(305_000, handover.esphome_ota.DEVICE_DATA_TIMEOUT,
                                                 chunk=handover.esphome_ota.BLOCK)])
        sonoff.handover.consent_to_leave.assert_not_called()
        sent.assert_not_called()


class AnsweredTests(SonoffBackTestCase):
    """What the run finds once an update of the installer is sent: the
    installer, or the firmware it was sent to, still there."""

    def test_still_on_what_it_was_sent_to_it_is_none(self):
        self.ctx.finder = mock.Mock(poll=mock.Mock(return_value="192.0.2.50"))
        clock = iter(range(0, 1000, 30))
        with mock.patch.object(sonoff.time, "sleep"), mock.patch.object(sonoff.output, "progress"), \
                mock.patch.object(sonoff.time, "monotonic", side_effect=lambda: next(clock)), \
                mock.patch("tools.autoflash.routes.espressif.installer.bridge_answers", return_value=False), \
                mock.patch("tools.autoflash.prompts.find_ssid", return_value=None), \
                mock.patch.object(sonoff, "reach") as reached:
            self.assertIsNone(sonoff.answered(self.ctx, lambda address: address == "192.0.2.50"))
        reached.assert_not_called()

    def reaching(self):
        """reach standing in for the installer reached, its record written."""
        installer = mock.Mock(info=mock.Mock(return_value={"bootloader": "eboot"}))
        stack = contextlib.ExitStack()
        reached = stack.enter_context(mock.patch.object(sonoff, "reach", return_value=installer))
        self.kept = stack.enter_context(mock.patch.object(sonoff.helper, "keep_record"))
        stack.enter_context(mock.patch.object(sonoff.helper_protocol, "slot_address", return_value=0x1000))
        stack.enter_context(mock.patch.object(sonoff.time, "sleep"))
        return stack, reached

    def test_found_it_is_reached_and_its_record_written(self):
        stack, reached = self.reaching()
        with stack, mock.patch.object(sonoff.resend, "looked_for", return_value=sonoff.INSTALLER):
            self.assertEqual(sonoff.answered(self.ctx, lambda _address: False),
                             {"installer_at": "0x1000", "bootloader": "eboot"})
        reached.assert_called_once_with(self.ctx)
        self.kept.assert_called_once()

    def test_sent_and_done_again_its_record_is_written_all_the_same(self):
        stack, reached = self.reaching()
        with stack, mock.patch.object(sonoff.resend, "looked_for", return_value=sonoff.INSTALLER):
            for step in (sonoff.step_helper_from_tasmota, sonoff.step_helper_from_esphome):
                self.kept.reset_mock()
                self.assertEqual(step(self.ctx), {"already": True})
                self.kept.assert_called_once_with(self.ctx, reached.return_value)

    def test_the_installer_gone_as_it_is_reached_is_a_transfer_cut_off_not_a_surprise(self):
        stack, reached = self.reaching()
        reached.side_effect = helper_protocol.NoAnswer("gone")
        with stack, mock.patch.object(sonoff.resend, "looked_for", return_value=sonoff.INSTALLER):
            for step in (sonoff.step_helper_from_tasmota, sonoff.step_helper_from_esphome):
                with self.assertRaises(errors.CutOff):
                    step(self.ctx)

    def test_neither_it_is_unseen_for_the_loop_to_restart_or_reach_its_way(self):
        # reach asks the person to join the installer's network, once the
        # loop has restarted the device where it can (resend.until_taken).
        stack, reached = self.reaching()
        with stack, mock.patch.object(sonoff.resend, "looked_for", return_value=None), \
                self.assertRaisesRegex(resend.Unseen, "^the installer did not answer within 5 minutes$"):
            sonoff.answered(self.ctx, lambda _address: False)
        reached.assert_not_called()


class RangesTests(unittest.TestCase):
    def test_all_but_its_own_image_and_the_tail_to_the_parameters(self):
        # The tail's Wi-Fi sector among them, written before Sonoff's app is
        # whole: the record alone is the installer's.
        self.assertEqual(sonoff.restore_ranges((0x81000, 0xD1000), 0xFD000),
                         [(0x1000, 0x81000), (0xD1000, 0xF5000), (0xF7000, 0xFD000)])
        self.assertEqual(sonoff.restore_ranges((0x1000, 0x4B000), 0xFD000),
                         [(0x4B000, 0xF5000), (0xF7000, 0xFD000)])

    def test_boot_bin_is_a_plan_of_its_own_the_table_made_new(self):
        plan = plans.esp8266_boot_bin("boot_bin", "Sonoff's boot.bin", boot_bin(), "t" * 64, flash_size=0x100000)
        self.assertEqual((plan.steps, plan.commits_at, plan.new_table_at), ([plans.Write("boot_bin", 0, whole=True)],
                                                                            0, 0))
        with self.assertRaises(plans.PlanError):
            plans.esp8266_boot_bin("boot_bin", "x", b"\xff" * SECTOR, "t" * 64, flash_size=0x100000)



class PlanMakerTests(unittest.TestCase):
    """The plans R1 makes, each by a function of its own from the backup and
    the parameters as read, as R1 made them before."""
    TABLE = "t" * 64

    def test_the_backup_is_written_back_but_for_the_installers_image_and_tail(self):
        flash, keep = bytes(Esp8266StandIn().flash), (0x81000, 0x84000)
        self.assertEqual(sonoff.restore_plan(flash, keep, 0x1000, self.TABLE, LAYOUT),
                         plans.esp8266_restore("sonoff", "Sonoff's firmware", flash,
                                               sonoff.restore_ranges(keep, LAYOUT.params[0]), 0x1000, self.TABLE,
                                               flash_size=LAYOUT.size))

    def test_the_backups_boot_parameter_is_made_live_again(self):
        flash = bytes(Esp8266StandIn().flash)
        live = esp8266_boot.live_params(flash)
        self.assertEqual(sonoff.backup_param(flash), flash[live:live + SECTOR])
        now = flash[LAYOUT.params[0]:LAYOUT.params[0] + 3 * SECTOR]
        param = sonoff.backup_param(flash)
        self.assertEqual(sonoff.sonoff_start_plan(now, param, self.TABLE, LAYOUT),
                         plans.esp8266_selecting("sonoff_start", "the boot parameter", LAYOUT.params[0], now, param,
                                                 self.TABLE, flash_size=LAYOUT.size))

    def test_a_choice_made_leaves_none_of_the_sdks_checks_of_the_copies_before(self):
        # They cover the boot parameter, and with a wrong one Sonoff's SDK
        # leaves the live copy for the other (docs/espressif-research.md).
        flash = bytearray(Esp8266StandIn().flash)
        flash[LAYOUT.flag + 4:LAYOUT.flag + 0x20] = b"\xaa\x55\xaa\x55" + b"\x20" * 24
        now = bytes(flash[LAYOUT.params[0]:LAYOUT.params[0] + 3 * SECTOR])
        plan = sonoff.sonoff_start_plan(now, sonoff.backup_param(bytes(flash)), self.TABLE, LAYOUT)
        self.assertEqual(plan.blobs["parameter_flag"], b"\1\0\0\0".ljust(SECTOR, b"\xff"))

    def test_boot_bin_is_the_backups_sector_0(self):
        flash = bytes(Esp8266StandIn().flash)
        self.assertEqual(sonoff.boot_bin_plan(flash, self.TABLE, LAYOUT),
                         plans.esp8266_boot_bin("boot_bin", "Sonoff's boot.bin", flash[:SECTOR], self.TABLE,
                                                flash_size=LAYOUT.size))


class InstallerRoomTests(unittest.TestCase):
    """What L2 sends, measured from a build (installer_upload_size) as
    installer_image makes it, which the pinned Tasmota must leave room for
    (tests/repo/test_firmware_pins.py)."""

    @staticmethod
    def build(e9: int) -> images.Build:
        data = b"\xe9" * e9
        return images.Build("0", {images.USER1_E9: images.Link(images.USER1_E9, 0x1000, data)}, images.RECORD_AT)

    def test_its_size_is_the_length_of_what_installer_image_sends(self):
        ctx = mock.Mock()
        ctx.wifi.return_value = ("made-up-network", "made-up-password")
        for e9, upload in ((296_288, 307_200), (images.E9_MOST, SECTOR + images.LINK_MOST), (1, 3 * SECTOR)):
            found = self.build(e9)
            with self.subTest(e9=e9), mock.patch.object(helper, "layout_of"), \
                    mock.patch.object(images, "build", return_value=found):
                self.assertEqual(sonoff.installer_upload_size(found), upload)
                self.assertEqual(len(sonoff.installer_image(ctx, EBOOT)), upload)

    def test_a_build_without_user1s_e9_image_has_no_size(self):
        found = images.Build("0", {}, images.RECORD_AT)
        with self.assertRaisesRegex(errors.NothingWritten, "has no user1-e9.bin"):
            sonoff.installer_upload_size(found)

    def test_a_build_leaving_too_little_room_is_named_with_both_sizes_and_the_shortfall(self):
        self.assertIsNone(sonoff.installer_room_refusal(667_056, 307_200))   # 16.0.0's: 356,352 bytes of room
        refusal = sonoff.installer_room_refusal(739_088, 307_200)            # tasmota-sensors 16.0.0: 282,624
        self.assertIn("282,624 bytes", refusal)
        self.assertIn("24,576 short of the installer's 307,200", refusal)
        self.assertIn(sonoff.ROOM_DOCS, refusal)
        self.assertIsNone(sonoff.installer_room_refusal(739_088, 212_000))   # gzip'd, it would fit
        self.assertIsNone(sonoff.installer_room_refusal(667_056, 356_352))   # exactly the room
        self.assertIsNotNone(sonoff.installer_room_refusal(667_056, 356_353))


if __name__ == "__main__":
    unittest.main()

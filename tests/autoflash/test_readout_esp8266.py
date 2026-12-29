"""A readout of an ESP8266 device (the S20): the installer sent beside Sonoff's
firmware as the conversion's B2 sends it, found, checked and read as N1 and
B4 do, nothing written on the device but by Sonoff's own updater, the device
restarted into Sonoff's firmware, and the copy anonymised before it is sent."""
import dataclasses
import hashlib
import json
import os
import unittest
from unittest import mock

from tests.autoflash.test_readout import record, start_run
from tests.espressif.test_esp8266_scrub import (IDENTITY, RECORD, RECORD_TEXTS, device, identity_left, on_map,
                                                 with_record)
from tools.autoflash import account, kinds, prompts, readout, readout_device, readout_esp8266, report_data
from tools.autoflash.errors import Abort
from tools.autoflash.routes import helper_steps
from tools.autoflash.routes.esp8266 import helper, images, stock
from tools.espressif import esp8266_boot, esp8266_record, esp8266_scrub, esp8266_stores
from tools.ewelink import firmware_name

S20 = kinds.SONOFF_S20
AS_S20 = account.Asked("3.8.2", S20.stock_model, "S20", [], {}, "1000abcdef")
DEVICE = record("S20", S20.stock_model)
# Every ESP8266 kind the tool reads in full, by its product model.
READ_OUT = {kind.example_product_model: kind for kind in kinds.EVERY
            if kind.family == "esp8266" and kind.status.reads_out}
# Names in the public file list that a product model of theirs, or one near
# it, finds (firmware_name.name_listed), as listed.
PUBLIC_FILES = [
    "SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2_user1.bin",
    "SONOFF_RFBridge433_(FWRF-BG85)_ESP8266_v3.6.2_user1.bin",
    "SONOFF_S26R1-SV_(FWSW-01)_ESP8266_v3.8.2_user1.bin",
    "SONOFF_TX1C-HW_(HWA-X31-GL)_ESP8266_v1.1.0_user1.bin",
]
LEARN = firmware_name.learn   # which ReadoutTests stands in for
LAYOUT = images.LAYOUTS[S20.layout]
FLASH = device()


def info_of(layout: esp8266_boot.Layout) -> dict[str, str]:
    """What the installer's /info says on a device laid out as `layout`."""
    return {"name": "autoflash helper 5.0.0", "chip": "esp8266", "chip id": "0x0e8e07", "flash id": "0x1440ef",
            "bootloader": helper.BOOT_BIN, "running slot": f"user2 at 0x{layout.user2:x}",
            "flash size": str(layout.size), "size map": str(layout.size_map), "parameters": f"0x{layout.params[0]:x}",
            "links": f"user1 0x{esp8266_boot.USER1:x}, user2 0x{layout.user2:x}, high 0xad000"}


INFO = info_of(LAYOUT)
PARAMS = LAYOUT.params[0]
WANTED = readout.Wanted(True)   # the website's answer


# Sonoff's boot.bin 1.7's boot parameter, as a real S26R2's public dump holds it.
BOOT_V17 = bytes.fromhex("fce7ffffffffffff")


def offering(version: str) -> dict:
    """What eWeLink offers a device, `version`, as account.Asked has it."""
    return {"offers": [{"version": version, "binList": []}]}


def naming(flash: bytes, user2: bool) -> bytes:
    """`flash` with its live boot parameter, boot_v1.7's, naming user1, or
    user2, in the normal mode Sonoff's updater and the installer write."""
    out = bytearray(flash)
    live = esp8266_boot.live_params(flash)
    out[live:live + 8] = esp8266_boot.normal(BOOT_V17, user2=user2)
    return bytes(out)


# As the installer leaves it, Sonoff's firmware chosen for the next start.
READ = naming(FLASH, user2=False)


# The same, its Sonoff firmware keeping the earlier settings record in place of the stores.
EARLIER = naming(with_record(esp8266_record.written(RECORD), b""), user2=False)


def read_of(kind: kinds.Kind) -> bytes:
    """READ, on a flash laid out as `kind`'s, its settings kept as its Sonoff firmware does."""
    return on_map(EARLIER if kind.sonoff_keeps == esp8266_record.RECORD else READ,
                  images.LAYOUTS[kind.layout].size_map)


class ReadoutTests(unittest.TestCase):
    def setUp(self):
        start_run(self)
        for patch in (mock.patch.object(account, "ask_account", return_value=AS_S20),
                      mock.patch.dict(kinds.STATUSES, {S20.key: kinds.Status.READOUT_WANTED}),
                      # An ESP8266 update file names no firmware: nothing is learned from it.
                      mock.patch.object(firmware_name, "learn", return_value=(None, [])),
                      mock.patch.object(images, "build")):
            patch.start()
            self.addCleanup(patch.stop)
        self.events = []

    def reading(self, *, answers: bool = False, flash: bytes = READ, on_device: str | None = None):
        """The device's side stood in for: the installer sent, found at
        192.0.2.78, saying what it does (info_of) of `flash`'s layout, that read - the device's own hash of
        it `on_device`, its own where not given - and kept, and the device
        back on Sonoff's firmware - each noted in self.events, in order."""
        def note(name, value=None):
            return lambda *args, **kwargs: self.events.append(name) or value
        # The device's flash as the installer reads it now, and its plans
        # written into it, each noted.
        self.device = bytearray(flash)
        self.consented = []

        def run_plan(ctx, installer, plan):
            self.events.append(plan.name)
            for step in plan.steps:
                self.device[step.address:step.address + len(plan.blobs[step.blob])] = plan.blobs[step.blob]
            return {}

        def push(ctx):
            self.consented.append(ctx.consented)
            self.events.append("sent")
            return {}
        helper_now = mock.Mock(info=mock.Mock(return_value=info_of(esp8266_boot.layout(flash))),
                               read_checked=lambda at, length: bytes(self.device[at:at + length]))
        return [mock.patch.object(prompts, "require_word", return_value=True),
                mock.patch.object(readout_device.installer, "bridge_answers", return_value=answers),
                mock.patch.object(stock, "step_push", side_effect=push),
                mock.patch.object(helper_steps, "run_plan", side_effect=run_plan),
                mock.patch.object(readout_device, "find_bridge", side_effect=note("found", "192.0.2.78")),
                mock.patch.object(readout_esp8266, "Helper", return_value=helper_now),
                mock.patch.object(helper, "read_flash_checked", side_effect=note(
                    "read", (flash, on_device or hashlib.sha256(flash).hexdigest().upper()))),
                mock.patch.object(helper, "keep_backup", side_effect=note("kept", "saved")),
                mock.patch.object(helper, "keep_record", side_effect=note("record written")),
                mock.patch.object(readout_device, "back_on_sonoff", side_effect=note("back", True)),
                mock.patch.object(readout, "offer", return_value="done")]

    def run_it(self, patches, device=DEVICE):
        for patch in patches:
            patch.start()
            self.addCleanup(patch.stop)
        return readout.run(self.ctx, device)

    def test_it_is_read_in_full_and_sent_anonymised(self):
        self.assertEqual(self.run_it(self.reading()), "done")
        self.assertEqual(self.events, ["sent", "found", "read", "kept", "back"])
        manifest, files = readout.offer.call_args.args[1:3]
        self.assertEqual((manifest["read"], manifest["chip"], manifest["firmware_name"], manifest["layout"]),
                         (True, "ESP8266", "", S20.layout))
        self.assertEqual(manifest["flash"]["size"], len(READ))
        self.assertIs(manifest["flash"]["matches_device"], True)
        self.assertEqual(manifest["firmware"]["apps"], sorted(manifest["firmware"]["apps"]))
        self.assertEqual(len(manifest["firmware"]["apps"]), 1)    # Sonoff's, not the installer's beside it
        self.assertGreater(manifest["anonymised"], 0)
        self.assertEqual(identity_left(files["flash.bin"]), [])
        # What the installer said, but never the chip or flash id, which are the MAC's.
        self.assertEqual(json.loads(files["info.txt"]), {"installer": "5.0.0", "chip": "esp8266"})
        self.assertNotIn(IDENTITY.deviceid, json.dumps(manifest))
        self.assertTrue(readout.became(self.ctx).whole)
        self.assertEqual(self.ctx.state.input(readout.STATE_KEY), "sent")

    def test_the_scrub_is_told_the_model_of_the_kind_it_was_read_out_as(self):
        with mock.patch.object(esp8266_scrub, "scrub", wraps=esp8266_scrub.scrub) as scrub:
            self.run_it(self.reading())
        self.assertEqual(scrub.call_args.kwargs["model"], S20.stock_model)

    def test_nothing_is_written_on_the_device_but_by_sonoffs_updater(self):
        # The installer's run record is the conversion's: a readout keeps none.
        self.run_it(self.reading())
        self.assertNotIn("record written", self.events)
        self.assertEqual(readout_device.find_bridge.call_args.kwargs,
                         {"sent": True, "starts_within": helper.STARTS_WITHIN})
        # The readout's own go-ahead, so not the conversion's warning again as
        # it is sent; and only then, never another device's or a conversion's.
        self.assertEqual((self.consented, self.ctx.consented), ([True], False))

    def test_a_read_that_does_not_come_through_says_to_run_it_again_not_to_switch_it_off(self):
        # Switched off and on part way, an ESP8266 may start the installer again.
        patches = self.reading()
        patches[6] = mock.patch.object(helper, "read_flash_checked", side_effect=OSError("cut"))
        with self.assertRaises(Abort) as stopped:
            self.run_it(patches)
        self.assertIn(readout_esp8266.ADVICE, str(stopped.exception))
        self.assertNotIn("it starts its Sonoff firmware again", str(stopped.exception))
        readout.offer.assert_not_called()

    def test_whether_it_matches_the_device_is_the_reads_own_check(self):
        # The device's own hash of its flash, as read_flash_checked compared it.
        self.run_it(self.reading(on_device="0" * 64))
        self.assertIs(readout.offer.call_args.args[1]["flash"]["matches_device"], False)

    def test_nothing_is_sent_without_proceed(self):
        patches = self.reading()
        patches[0] = mock.patch.object(prompts, "require_word", side_effect=prompts.Declined("q"))
        with self.assertRaises(prompts.Declined):
            self.run_it(patches)
        self.assertEqual(self.events, [])
        warned = " ".join(prompts.warning_box.call_args.args[1])
        self.assertIn("spare firmware slot", warned)
        # A kind the tool does not convert yet: its reader has not run on a real one.
        self.assertIn("New to this tool", warned)

    def test_one_whose_flash_is_not_laid_out_as_its_kinds_is_not_read_and_its_report_says_which(self):
        info = dict(INFO)
        patches = self.reading()
        patches[5] = mock.patch.object(readout_esp8266, "Helper", return_value=mock.Mock(info=lambda: info))
        for said, size_map in (("4", 4), ("6, not served", 6)):
            info.update({"size map": said, "flash size": "4194304", "parameters": "0x3fd000",
                         "fallback slot": "user1 at 0x1000"})
            with self.subTest(said=said), self.assertRaisesRegex(
                    Abort, f"says size map {said}, where it should say 2.*switch the device off and on to go back"):
                self.run_it(patches)
            patches = []
            self.assertEqual(self.events, ["sent", "found"])
            self.events.clear()
            sent = report_data.readout_payload("id", readout.became(self.ctx), 1.0)
            self.assertEqual((sent["error"], sent["flash_size_map"]), ("unexpected-layout", size_map))

    def test_a_reader_left_by_a_readout_stopped_part_way_is_read_through(self):
        self.run_it(self.reading(answers=True))
        self.assertEqual(self.events, ["read", "kept", "back"])

    def test_one_whose_settings_are_in_the_other_form_than_its_kinds_is_not_sent_once_the_device_is_back(self):
        patches = self.reading(flash=EARLIER)
        with self.assertRaisesRegex(Abort, "does not expect on a Sonoff S20, so the readout was not sent. .*Update it in "
                                    "the eWeLink app"):
            self.run_it(patches)
        self.assertEqual(self.events, ["sent", "found", "read", "kept", "back"])
        readout.offer.assert_not_called()
        sent = report_data.readout_payload("id", readout.became(self.ctx), 1.0)
        self.assertEqual((sent["error"], sent["settings_kept"]), ("unexpected-firmware", "record"))

    def test_a_kind_that_keeps_the_record_is_read_out_and_its_record_taken_out(self):
        with mock.patch.object(kinds, "of_run", return_value=dataclasses.replace(S20, sonoff_keeps="record")):
            self.assertEqual(self.run_it(self.reading(flash=EARLIER)), "done")
        copy = readout.offer.call_args.args[2]["flash.bin"]
        self.assertTrue(esp8266_record.holds(copy))
        for text in RECORD_TEXTS:
            self.assertNotIn(text.encode(), copy)

    def test_a_scrub_that_misses_anything_sends_nothing_once_the_device_is_back(self):
        with mock.patch.object(esp8266_scrub, "scrub", side_effect=esp8266_scrub.Missed("the copy still holds x")):
            with self.assertRaisesRegex(Abort, "so it was not sent: the copy still holds x"):
                self.run_it(self.reading())
        self.assertEqual(self.events[-1], "back")
        readout.offer.assert_not_called()

    def test_a_scrub_that_cannot_prepare_the_copy_sends_nothing_and_says_so(self):
        with mock.patch.object(esp8266_scrub, "scrub", side_effect=ValueError("not PKCS#7 padded")):
            with self.assertRaisesRegex(Abort, "could not be prepared, so it was not sent: not PKCS#7 padded") as raised:
                self.run_it(self.reading())
        self.assertEqual(raised.exception.failure, "preparation")
        readout.offer.assert_not_called()

    def test_sonoffs_firmware_named_next_is_checked_and_left_as_it_is(self):
        self.run_it(self.reading(flash=naming(FLASH, user2=False)))
        self.assertEqual(self.events, ["sent", "found", "read", "kept", "back"])

    def test_the_installer_named_next_is_put_right_before_the_restart(self):
        # Sonoff's updater switched to user2, then the power was cut before
        # the installer chose Sonoff's firmware again as it started.
        self.run_it(self.reading(flash=naming(FLASH, user2=True)))
        self.assertEqual(self.events, ["sent", "found", "read", "kept", "sonoff_start", "back"])
        live = esp8266_boot.live_params(bytes(self.device))
        self.assertEqual(esp8266_boot.chosen(bytes(self.device[live:live + 8]), LAYOUT).start, esp8266_boot.USER1)

    def with_boot_v16(self, user2: bool) -> None:
        """A device read out where boot.bin is 1.6,
        whose parameter is of version 6 (a Sonoff Basic's whole flash on
        1.6.0 holds one), naming user1, or `user2`, as the reader is in."""
        flash = bytearray(naming(FLASH, user2=user2))
        live = esp8266_boot.live_params(FLASH)
        flash[live + 1] = 0xE6
        self.run_it(self.reading(flash=bytes(flash)))
        live = esp8266_boot.live_params(bytes(self.device))
        self.assertEqual(self.device[live + 1], 0xE6)   # its version kept
        self.assertEqual(esp8266_boot.chosen(bytes(self.device[live:live + 8]), LAYOUT).start, esp8266_boot.USER1)

    def test_a_device_with_an_earlier_boot_bin_is_put_back_too(self):
        self.with_boot_v16(user2=False)
        self.assertEqual(self.events, ["sent", "found", "read", "kept", "back"])

    def test_the_installer_named_next_on_an_earlier_boot_bin_is_put_right(self):
        self.with_boot_v16(user2=True)
        self.assertEqual(self.events, ["sent", "found", "read", "kept", "sonoff_start", "back"])

    def test_one_that_cannot_be_put_right_is_not_restarted(self):
        odd = bytearray(naming(FLASH, user2=True))
        live = esp8266_boot.live_params(FLASH)
        odd[live + 1] = (odd[live + 1] & 0xE0) | 0x10   # a boot parameter version not known
        with self.assertRaisesRegex(Abort, "not restarted: it stays on this tool's installer"):
            self.run_it(self.reading(flash=bytes(odd)))
        self.assertNotIn("back", self.events)
        readout.offer.assert_not_called()

    def test_one_whose_sonoff_firmware_is_not_whole_is_not_restarted(self):
        cut = bytearray(naming(FLASH, user2=True))
        cut[esp8266_boot.USER1 + 0x1000:esp8266_boot.USER1 + 0x2000] = b"\xff" * 0x1000
        cut[esp8266_boot.USER1:esp8266_boot.USER1 + 2] = b"\xff\xff"
        with self.assertRaisesRegex(Abort, "no Sonoff firmware whole in user1"):
            self.run_it(self.reading(flash=bytes(cut)))
        self.assertEqual(self.events, ["sent", "found", "read", "kept"])

    def test_a_write_that_does_not_take_is_not_restarted_either(self):
        patches = self.reading(flash=naming(FLASH, user2=True))
        patches[3] = mock.patch.object(helper_steps, "run_plan", return_value={})   # written, but not there
        with self.assertRaisesRegex(Abort, "still names the installer"):
            self.run_it(patches)
        self.assertNotIn("back", self.events)

    def test_with_no_installer_to_send_it_is_read_only_as_far_as_ewelink_tells(self):
        images.build.side_effect = Abort("user2.bin is not the file firmware.json records: refusing to send it")
        self.run_it(self.reading())
        self.assertEqual(self.events, [])
        manifest, files = readout.offer.call_args.args[1:3]
        self.assertEqual((manifest["read"], files), (False, None))
        said = " ".join(str(call.args) for call in readout_esp8266.output.say.call_args_list)
        self.assertIn(readout_esp8266.cannot(None), said)

    def on_version(self, version: str, *, wanted: readout.Wanted = WANTED,
                   batch: readout.Batch | None = None, latest: dict | None = None, answers: bool = False,
                   unsent: Exception | None = None) -> str:
        """What a readout of an S20 on Sonoff's `version` ends by saying,
        eWeLink offering it `latest`; `answers`: the installer is on it;
        `unsent`: what sending it ends with."""
        asked = dataclasses.replace(AS_S20, version=version, latest=offering("3.8.2") if latest is None else latest)
        for patch in (*self.reading(answers=answers),
                      mock.patch.object(account, "ask_account", return_value=asked),
                      mock.patch.object(readout.runs, "hold_device"),
                      mock.patch.object(readout, "ask_wanted", return_value=wanted)):
            patch.start()
            self.addCleanup(patch.stop)
        readout.offer.side_effect = unsent
        return readout.run(self.ctx, DEVICE, batch=batch)

    def test_a_sonoff_version_too_old_to_be_read_is_sent_nothing_and_to_be_updated_first(self):
        # 1.6.0, 2.6.0, 2.9.0 and 3.3.0, as real ones were seen on; 3.0.1, the last seen with the earlier record.
        for version in ("1.6.0", "2.6.0", "2.9.0", "3.0.1", "3.3.0"):
            with self.subTest(version):
                said = self.on_version(version)
                self.assertEqual(self.events, [])
                prompts.require_word.assert_not_called()
                self.assertEqual(said, "done\n" + readout.UPDATE_FIRST.format(version=version))
                manifest, files = readout.offer.call_args.args[1:3]
                self.assertEqual((manifest["read"], manifest["stock_version"], files), (False, version, None))
                # What tells the project of it: the kind, its version, and that its memory was not read.
                sent = report_data.readout_payload("id", readout.became(self.ctx), 1.0)
                self.assertEqual((sent["device"], sent["stock_version"], sent["whole"], sent["error"], sent["too_old"]),
                                 (S20.key, version, False, None, "offered"))

    def test_it_is_said_to_be_updated_first_where_the_website_needs_nothing_of_it_too(self):
        said = self.on_version("2.6.0", wanted=readout.Wanted(False))
        self.assertEqual(self.events, [])
        self.assertEqual(said.splitlines()[1:], [readout.UPDATE_FIRST.format(version="2.6.0")])
        self.assertIn("Not needed", said.splitlines()[0])

    def test_among_several_devices_the_one_to_update_is_named(self):
        said = self.on_version("2.6.0", batch=readout.Batch())
        self.assertIn(f"{readout.describe(DEVICE)}: {readout.UPDATE_FIRST.format(version='2.6.0')}", said.splitlines())

    def test_one_ewelink_offers_nothing_this_tool_reads_is_said_not_to_be_readable(self):
        for latest in (offering("2.6.1"), {"offers": []}):
            with self.subTest(latest):
                said = self.on_version("2.6.0", latest=latest)
                self.assertEqual(said, "done\n" + readout.NO_UPDATE.format(version="2.6.0"))
                self.assertEqual(readout.became(self.ctx).update_offered, "not-offered")
                self.assertNotIn("Update it", said)
        # What it offers not said: updating may help.
        self.assertIn("Update it in the eWeLink app", self.on_version("2.6.0", latest={"problem": "OSError"}))
        self.assertEqual(readout.became(self.ctx).update_offered, "not-said")
        self.assertEqual(self.events, [])

    def test_one_on_the_installer_already_is_to_be_switched_off_and_on_before_it_is_updated(self):
        said = self.on_version("2.6.0", answers=True)
        self.assertEqual(said, "done\n" + readout.OFF_THE_INSTALLER_FIRST.format(version="2.6.0"))
        self.assertLess(said.index("switch it off and on"), said.index("update it in the eWeLink app"))
        said = self.on_version("2.6.0", answers=True, latest=offering("2.6.1"))
        self.assertTrue(said.endswith(readout.SWITCH_OFF_AND_ON))
        self.assertNotIn("pdate it", said)
        self.assertEqual(self.events, [])

    def test_its_owner_is_told_to_update_it_where_its_first_stage_is_not_sent_too(self):
        told = readout.UPDATE_FIRST.format(version="2.6.0")
        unsent = readout.Unsent("no answer", self.ctx.dir / "readout.tar")
        # As files (offer), and as links (sent_links): the website not reached, and turning it down.
        for sends, answer in (("files", None), ("links", OSError("no answer")),
                              ("links", [("links", [("refused", "bad path")])])):
            with self.subTest(sends, answer=answer), \
                    mock.patch.object(readout, "send_offers", side_effect=answer):
                readout.output.tell.reset_mock()
                with self.assertRaises(readout.Unsent if sends == "files" else Abort):
                    self.on_version("2.6.0", wanted=readout.Wanted(True, send=sends), unsent=unsent)
                self.assertEqual([call.args[0] for call in readout.output.tell.call_args_list], [told])

    def test_among_several_the_one_the_website_is_full_at_is_to_be_updated_too(self):
        with self.assertRaises(readout.WebsiteFull) as full:
            self.on_version("2.6.0", wanted=readout.Wanted(False, "full"), batch=readout.Batch())
        self.assertEqual(full.exception.said,
                         f"{readout.describe(DEVICE)}: {readout.UPDATE_FIRST.format(version='2.6.0')}")

    def test_a_version_with_the_stores_it_reads_or_one_it_cannot_tell_is_read_in_full(self):
        # 3.4.0, the first with them; 3.10.0, after it as numbers, not as text; no number of a version, not told.
        for version in ("3.4.0", "3.10.0", "1.6.0-beta"):
            with self.subTest(version):
                self.events = []
                self.assertEqual(self.on_version(version), "done")
                self.assertEqual(self.events, ["sent", "found", "read", "kept", "back"])

    def test_a_device_on_a_shared_firmware_is_read_in_full_as_its_own_kind(self):
        # The S26, S26R1 and SV run the S20's PSA-B01-GL, the S26R2 another
        # firmware some others share: eWeLink's product model says which it is.
        for product, kind in (("S26", kinds.SONOFF_S26), ("S26R1", kinds.SONOFF_S26), ("SV", kinds.SONOFF_SV),
                              ("S26R2", kinds.SONOFF_S26R2), ("BASICR2", kinds.SONOFF_BASICR2),
                              ("TX1C", kinds.SONOFF_TX1C), ("BASIC2", kinds.SONOFF_BASIC2),
                              ("PS-16", kinds.SONOFF_PS16), ("S55R1", kinds.SONOFF_S55R1),
                              ("TX2C", kinds.SONOFF_TX2C), ("4CHPROR3", kinds.SONOFF_4CHPROR3),
                              ("IFAN02", kinds.SONOFF_IFAN02), ("4CHPROR2", kinds.SONOFF_4CHPROR2),
                              ("MINI", kinds.SONOFF_MINI), ("TH16R2", kinds.SONOFF_TH16R2),
                              ("RFBRIDGE433", kinds.SONOFF_RFBRIDGE433), ("TH10R2", kinds.SONOFF_TH10R2),
                              ("BASIC", kinds.SONOFF_BASIC), ("TX3C", kinds.SONOFF_TX3C),
                              ("RF", kinds.SONOFF_RF), ("4CHR3", kinds.SONOFF_4CHR3),
                              ("4CH", kinds.SONOFF_4CH), ("L1", kinds.SONOFF_L1), ("IFAN04", kinds.SONOFF_IFAN04),
                              ("POWR2", kinds.SONOFF_POWR2), ("POW", kinds.SONOFF_POW)):
            with self.subTest(product):
                self.events = []
                start_run(self)
                asked = account.Asked("3.8.2", kind.stock_model, product, [], {}, "1000abcdef")
                with mock.patch.object(account, "ask_account", return_value=asked):
                    self.assertEqual(self.run_it(self.reading(flash=read_of(kind)), record(product, kind.stock_model)), "done")
                self.assertEqual(self.events, ["sent", "found", "read", "kept", "back"])
                self.assertEqual(self.ctx.state.input("device_kind"), kind.key)

    def test_a_pow_r2s_4_mb_is_read_whole_and_its_energy_history_sent_to_no_one(self):
        kind = kinds.SONOFF_POWR2
        flash, layout = bytearray(read_of(kind)), images.LAYOUTS[kind.layout]
        for at in (*range(0x103000, 0x10C000, 0x1000), 0x11E000, 0x120000):   # where its 3.7.1 was seen to write
            flash[at:at + 15] = b"a day's energy."
        with mock.patch.object(account, "ask_account", return_value=dataclasses.replace(
                AS_S20, version="3.7.1", model=kind.stock_model, product="POWR2")):
            self.assertEqual(self.run_it(self.reading(flash=bytes(flash)), record("POWR2", kind.stock_model)), "done")
        manifest, files = readout.offer.call_args.args[1:3]
        self.assertEqual((manifest["layout"], manifest["flash"]["size"], len(files["flash.bin"])),
                         ("esp8266-4m", layout.size, 0x400000))
        end = layout.size - 5 * esp8266_boot.SECTOR   # the radio's data and the SDK's parameters
        self.assertEqual(set(files["flash.bin"][0x100000:end]), {0xFF})
        self.assertNotEqual(set(files["flash.bin"][end:]), {0xFF})
        self.assertEqual(identity_left(files["flash.bin"]), [])

    def test_a_pow_r2_whose_flash_is_laid_out_as_the_others_is_not_read(self):
        kind = kinds.SONOFF_POWR2
        with self.assertRaisesRegex(Abort, "the installer says size map 2, where it should say 4"):
            self.run_it(self.reading(), self.as_ewelink_says("POWR2", kind.stock_model))
        self.assertNotIn("read", self.events)

    def as_a_pow(self, version: str = "2.6.1") -> dict:
        """eWeLink's record of a first POW on `version`, which it says when asked too."""
        kind = kinds.SONOFF_POW
        patch = mock.patch.object(account, "ask_account", return_value=dataclasses.replace(
            AS_S20, version=version, model=kind.stock_model, product="POW", latest=offering("2.6.1")))
        patch.start()
        self.addCleanup(patch.stop)
        return record("POW", kind.stock_model)

    def test_a_first_pow_on_2_6_1_is_read_in_full_and_nothing_of_its_owners_sent(self):
        self.assertEqual(self.run_it(self.reading(flash=read_of(kinds.SONOFF_POW)), self.as_a_pow()), "done")
        self.assertEqual(self.events, ["sent", "found", "read", "kept", "back"])
        manifest, files = readout.offer.call_args.args[1:3]
        self.assertEqual((manifest["read"], manifest["layout"], manifest["flash"]["size"], len(files["flash.bin"])),
                         (True, "esp8266-1m", 0x100000, 0x100000))
        self.assertTrue(esp8266_record.holds(files["flash.bin"]))
        for text in RECORD_TEXTS:
            self.assertNotIn(text.encode(), files["flash.bin"])
        self.assertEqual(readout.became(self.ctx).too_old, "")

    def test_a_first_pow_laid_out_otherwise_or_on_another_chip_is_left_on_sonoffs_firmware_and_said(self):
        # What a real one's flash is, is not known: its report is to say.
        info = {}
        patches = self.reading(flash=read_of(kinds.SONOFF_POW))
        patches[5] = mock.patch.object(readout_esp8266, "Helper", return_value=mock.Mock(info=lambda: info))
        back = {"fallback slot": "user1 at 0x1000"}
        for size_map in (3, 4):
            info.clear()
            info.update({**info_of(esp8266_boot.layout_of(size_map)), **back})
            with self.subTest(size_map), self.assertRaisesRegex(
                    Abort, f"says size map {size_map}, where it should say 2.*go back to its Sonoff firmware"):
                self.run_it(patches, self.as_a_pow())
            patches = []
            self.assertEqual(self.events, ["sent", "found"])
            self.events.clear()
            sent = report_data.readout_payload("id", readout.became(self.ctx), 1.0)
            self.assertEqual((sent["device"], sent["error"], sent["flash_size_map"]),
                             ("sonoff-pow", "unexpected-layout", size_map))
        info.clear()
        info.update({**INFO, **back, "chip": "esp32"})
        with self.assertRaisesRegex(Abort, "it is on a esp32, not the Sonoff POW's esp8266"):
            self.run_it(patches, self.as_a_pow())
        self.assertEqual(self.events, ["sent", "found"])
        readout.offer.assert_not_called()

    def test_a_first_pow_whose_firmware_keeps_the_later_stores_is_not_sent_once_the_device_is_back(self):
        with self.assertRaisesRegex(Abort, "does not expect on a Sonoff POW, so the readout was not sent"):
            self.run_it(self.reading(flash=READ), self.as_a_pow("3.4.0"))
        self.assertEqual(self.events[-1], "back")
        readout.offer.assert_not_called()
        sent = report_data.readout_payload("id", readout.became(self.ctx), 1.0)
        self.assertEqual((sent["error"], sent["settings_kept"]), ("unexpected-firmware", "stores"))

    def as_ewelink_says(self, product: str, stock_model: str) -> dict:
        """eWeLink's record of a device it knows as `product`, its firmware as
        `stock_model`, saying the same when asked; its firmware name looked
        for as on a real run, in the public list's own names."""
        asked = account.Asked("3.8.2", stock_model, product, [], {}, "1000abcdef")
        real = {name: value for name, value in os.environ.items() if name != "AUTOFLASH_EWELINK_API_BASE"}
        for patch in (mock.patch.object(account, "ask_account", return_value=asked),
                      mock.patch.dict(os.environ, real, clear=True),
                      mock.patch.object(firmware_name, "learn", LEARN),
                      mock.patch.object(firmware_name, "public_files", return_value=PUBLIC_FILES)):
            patch.start()
            self.addCleanup(patch.stop)
        return record(product, stock_model)

    def test_each_kind_is_read_in_full_whatever_the_public_list_names_its_product(self):
        for product, kind in {**READ_OUT, "S26R1": kinds.SONOFF_S26}.items():
            with self.subTest(product):
                self.events = []
                start_run(self)
                self.assertEqual(self.run_it(self.reading(flash=read_of(kind)),
                                             self.as_ewelink_says(product, kind.stock_model)), "done")
                self.assertEqual(self.events, ["sent", "found", "read", "kept", "back"])
                manifest = readout.offer.call_args.args[1]
                self.assertEqual((manifest["read"], manifest["firmware_name"], manifest["chip"]), (True, "", "ESP8266"))

    def test_the_public_list_names_some_of_them_as_another_device(self):
        # What the test above is for: each of these was refused a full readout by it.
        for product, name in (("TX1C", "HWA-X31-GL"), ("RFBRIDGE433", "FWRF-BG85"), ("S26R1", "FWSW-01")):
            with self.subTest(product):
                self.assertEqual(firmware_name.name_listed(PUBLIC_FILES, product, ""), name)

    def test_one_on_a_firmware_that_is_not_its_kinds_gets_the_first_stage_alone_unasked(self):
        # eWeLink gives one product model to devices on several firmwares: a
        # device on one its kind's is not is one the tool has not seen.
        for product, kind in READ_OUT.items():
            for other in sorted({each.stock_model for each in READ_OUT.values()} - {kind.stock_model}) + ["SN-NEW-01", ""]:
                with self.subTest(product, on=other):
                    self.events = []
                    start_run(self)
                    device = self.as_ewelink_says(product, other)
                    self.assertFalse(readout.reads_out(device))
                    self.assertEqual(self.run_it(self.reading(), device), "done")
                    self.assertEqual(self.events, [])
                    prompts.require_word.assert_not_called()
                    prompts.warning_box.assert_not_called()
                    manifest, files = readout.offer.call_args.args[1:3]
                    self.assertEqual((manifest["read"], manifest["model"], manifest["stock_model"], files),
                                     (False, product, other, None))
                    self.assertEqual(readout.ask_wanted.call_args.args[3], "first")

    def test_one_ewelink_then_says_is_on_another_firmware_is_sent_nothing_either(self):
        # Its account's record named the kind's; asked, eWeLink says another.
        self.as_ewelink_says("S20", kinds.SONOFF_S26R2.stock_model)
        self.assertEqual(self.run_it(self.reading()), "done")
        self.assertEqual(self.events, [])
        prompts.require_word.assert_not_called()

    def test_among_several_one_on_another_firmware_does_not_stop_the_rest(self):
        other = {**record("BASICR2", S20.stock_model), "deviceid": "1000fedcba", "name": "Porch"}
        said = {"1000fedcba": account.Asked("3.8.2", S20.stock_model, "BASICR2", [], {}, "1000fedcba"),
                DEVICE["deviceid"]: AS_S20}

        def push(ctx):   # as B2 checks the device just before it sends (helper_steps.send_installer)
            self.assertEqual(ctx.state.input("device_kind"), S20.key)
            self.events.append("sent")
        for patch in (*self.reading(), mock.patch.object(readout.runs, "hold_device"),
                      mock.patch.object(stock, "step_push", side_effect=push),
                      mock.patch.object(account, "ask_account", side_effect=lambda ctx, deviceid, *_: said[deviceid])):
            patch.start()
            self.addCleanup(patch.stop)
        self.assertEqual(readout.run_all(self.ctx, [DEVICE, other]), "done\ndone")
        self.assertEqual(self.events, ["sent", "found", "read", "kept", "back"])
        self.assertEqual([(call.args[1]["model"], call.args[1]["read"]) for call in readout.offer.call_args_list],
                         [("BASICR2", False), ("S20", True)])   # the first stage's go first

    def test_a_dual_r2_is_read_in_full_as_its_own_kind(self):
        # Its firmware's model, PSF-B04-GL, is other devices' too: its product model says it is a Dual R2.
        kind = kinds.SONOFF_DUALR2
        start_run(self)
        asked = account.Asked("3.8.2", kind.stock_model, "DUALR2", [], {}, "1000abcdef")
        with mock.patch.object(account, "ask_account", return_value=asked):
            self.assertEqual(self.run_it(self.reading(), record("DUALR2", kind.stock_model)), "done")
        self.assertEqual(self.events, ["sent", "found", "read", "kept", "back"])
        self.assertEqual(self.ctx.state.input("device_kind"), kind.key)

    def test_one_no_kind_names_is_not_read(self):
        # A product no kind names, on the S20's firmware name, would be another device: refused, nothing sent.
        asked = account.Asked("3.8.2", S20.stock_model, "OTHER", [], {}, "1000abcdef")
        with mock.patch.object(account, "ask_account", return_value=asked):
            self.run_it(self.reading(), record("OTHER", S20.stock_model))
        self.assertEqual(self.events, [])
        self.assertFalse(readout.offer.call_args.args[1]["read"])

    def test_a_readout_wanted_kind_only(self):
        with mock.patch.dict(kinds.STATUSES, {S20.key: kinds.Status.NOT_SUPPORTED}):
            self.run_it(self.reading())
        self.assertEqual(self.events, [])
        self.assertFalse(readout.offer.call_args.args[1]["read"])


class FirmwareTests(unittest.TestCase):
    def test_what_readouts_share_is_boot_bin_and_sonoffs_app_not_the_owners_settings(self):
        other = bytearray(FLASH)
        other[0x78000:0x7A000] = FLASH[0xF9000:0xFB000]   # another device's stores, say
        mine, theirs = readout_esp8266.firmware_of(FLASH), readout_esp8266.firmware_of(bytes(FLASH))
        self.assertEqual(mine, theirs)
        self.assertEqual(mine["boot"]["sha256"], esp8266_boot.sector_hash(FLASH[:0x1000]))

    def test_sonoffs_app_is_named_whatever_it_keeps_its_settings_in_and_the_installer_is_not(self):
        app = esp8266_scrub.apps(FLASH)[0]
        sonoffs = [hashlib.sha256(FLASH[app.start:app.stop]).hexdigest()]
        self.assertEqual(readout_esp8266.firmware_of(FLASH)["apps"], sonoffs)
        flash = bytearray(FLASH)
        for at in esp8266_stores.SECTORS:   # no store to tell its app by, as under the earlier record
            flash[at:at + esp8266_stores.SECTOR] = b"\xff" * esp8266_stores.SECTOR
        self.assertEqual(readout_esp8266.firmware_of(bytes(flash))["apps"], sonoffs)

    def test_the_layout_is_the_kinds_and_its_name_none(self):
        larger = mock.Mock(layout="esp8266-4m")
        for kind, layout in ((S20, LAYOUT), (larger, images.LAYOUTS["esp8266-4m"])):
            with self.subTest(kind.layout), mock.patch.object(images, "build") as built:
                self.assertEqual(readout_esp8266.reads(None, [], kind), layout)
                built.assert_called_once_with(layout)
        learned = readout_esp8266.learned_of(S20)
        self.assertEqual((learned.name, learned.chip), ("", "ESP8266"))
        self.assertTrue(readout.whole_readout(mock.Mock(status=kinds.Status.READOUT_WANTED, wrapper_model=""),
                                              learned))

    def test_with_no_build_of_its_own_named_a_real_s20_is_read_in_full_by_the_published_installer(self):
        # Nothing set: the installer published in artifacts/ is what is sent.
        import os
        with mock.patch.dict(os.environ, {images.HELPER_BUILD: ""}):
            self.assertEqual(readout_esp8266.reads(readout_esp8266.learned_of(S20), [], S20), LAYOUT)


if __name__ == "__main__":
    unittest.main()

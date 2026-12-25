"""This project's ESPHome on an ESP8266 from the installer
(routes/esp8266/esphome.py): its image checked first (A5), held to end below
user2 and to leave room for its own update, then written by the installer
from its high link, or from user2 where L1 left it in its slot (option A),
the Wi-Fi in it, eboot last (I1). Against the ESP8266 helper's stand-in of
test_helper.py, with a made-up image built as Arduino's elf2bin builds one:
no firmware is here."""
import dataclasses
import re
import unittest
from unittest import mock

from tests.autoflash.routes.esp8266.test_helper import LAYOUT, RECORD_AT, PlansMade
from tests.autoflash.routes.esp8266.test_images import LINKS
from tests.autoflash.routes.esp8266.test_tasmota import TasmotaTestCase
from tests.autoflash.test_imprint import placeholder_payload
from tests.espressif.test_esp8266_identity import IDENTITY, S20_SAVED_WORDS
from tests.espressif.test_esp8266_image import elf2bin
from tools.autoflash import errors, failures, imprint, kinds, plans, run_record
from tools.autoflash.routes.esp8266 import esphome, helper, images
from tools.autoflash.routes.espressif import images as espressif_images
from tools.espressif import esp8266_identity, sonoff_identity
from tests.espressif.test_esp8266_stores import SETTINGS

SECTOR = plans.SECTOR
HIGH = LINKS["high.bin"]
USER2 = LINKS["user2.bin"]
IMAGE = elf2bin(app_rodata=placeholder_payload())


class EsphomeTestCase(TasmotaTestCase):
    def setUp(self):
        super().setUp()
        self.ctx.esphome_firmware = None
        for patch in (mock.patch.object(espressif_images, "published_image", return_value=IMAGE),
                      mock.patch.object(esphome.esphome, "is_esphome", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)


class FilesTests(EsphomeTestCase):
    def test_a5_checks_the_image_and_keeps_the_room_it_leaves_in_front_of_user2(self):
        result = esphome.step_files(self.ctx)
        room = USER2 - len(plans.padded(IMAGE))
        self.assertEqual(result, {"size": len(IMAGE), "room": room})
        self.assertEqual(self.ctx.state.input(esphome.ROOM), {"route": None, "room": room},
                         "user2's start, the lower of the links it may be written from, which L1 has not chosen yet")

    def test_a5_refuses_an_image_ending_past_user2_before_anything_is_sent(self):
        big = IMAGE + bytes(USER2)
        writes = len(self.device.writes)
        with mock.patch.object(espressif_images, "published_image", return_value=big), \
                self.assertRaisesRegex(errors.Abort, "past user2's start at 0x81000.*Nothing has been written") as stopped:
            esphome.step_files(self.ctx)
        self.assertEqual(failures.class_of(stopped.exception), "preparation")
        self.assertLess(self.ctx.state.input(esphome.ROOM)["room"], 0, "the report says by how much")
        self.assertEqual(len(self.device.writes), writes)

    def test_a5_refuses_an_image_its_own_update_would_not_fit_beside(self):
        # Below user2, but ESPHome's own update, staged from 0xFB000 down,
        # would reach into it: 0x7E000 twice is past 0xFB000.
        big = IMAGE + bytes(0x7E000 - len(IMAGE))
        writes = len(self.device.writes)
        with mock.patch.object(espressif_images, "published_image", return_value=big), \
                self.assertRaisesRegex(errors.Abort, "its own update.*0xfb000.*Nothing has been written"):
            esphome.step_files(self.ctx)
        self.assertGreater(self.ctx.state.input(esphome.ROOM)["room"], 0, "it fits below user2 itself")
        self.assertEqual(len(self.device.writes), writes)

    def test_a5_takes_the_largest_image_its_own_update_still_fits_beside(self):
        most = esphome.UPDATE_END // 2 // SECTOR * SECTOR
        with mock.patch.object(espressif_images, "published_image", return_value=IMAGE + bytes(most - len(IMAGE))):
            self.assertEqual(esphome.step_files(self.ctx)["room"], USER2 - most)

    def test_a5_goes_by_the_megabyte_esphome_is_built_for_on_a_larger_flash_too(self):
        most = esphome.UPDATE_END // 2 // SECTOR * SECTOR
        with mock.patch.object(helper, "layout_of", return_value=images.LAYOUTS["esp8266-4m"]):
            for size in (most, most + SECTOR):
                with self.subTest(size=size),                         mock.patch.object(espressif_images, "published_image", return_value=IMAGE + bytes(size - len(IMAGE))):
                    if size == most:
                        self.assertEqual(esphome.step_files(self.ctx)["room"], USER2 - most)
                    else:
                        with self.assertRaisesRegex(errors.Abort, "its own update.*0xfb000.*Nothing has been written"):
                            esphome.step_files(self.ctx)

    def test_a5_refuses_an_image_eboot_would_not_start(self):
        with mock.patch.object(espressif_images, "published_image",
                               side_effect=espressif_images.ImageError("made-up")), \
                self.assertRaisesRegex(errors.Abort, "cannot be used: made-up. Nothing has been written"):
            esphome.step_files(self.ctx)


class WriteTests(EsphomeTestCase):
    def test_from_the_high_link_esphome_is_written_its_wifi_in_it_eboot_last(self):
        self.on(HIGH, "high")
        writes = len(self.device.writes)
        result = esphome.step_write(self.ctx)
        written = self.written(0, len(IMAGE))
        self.assertTrue(imprint.derived_from(written, IMAGE), "the image, nothing but the Wi-Fi changed")
        self.assertEqual((imprint.imprinted_ssid(written, IMAGE), imprint.imprinted_password(written, IMAGE)),
                         (SETTINGS["staSsid"], SETTINGS["staPwd"]), "the network the installer joined")
        order = [at for at, _, _ in self.device.writes[writes:] if not RECORD_AT <= at < RECORD_AT + run_record.SIZE]
        self.assertEqual(order[-1], 0, "eboot's sector last of all")
        # No settings record, its Wi-Fi in the image; its preferences' sector
        # written before the app's head, the device's Sonoff identity at the
        # end of the words ESPHome keeps, kept from the backup.
        self.assertLess(order.index(esp8266_identity.SETTINGS_AT), order.index(0x1000))
        self.assertEqual(self.written(esp8266_identity.SETTINGS_AT, SECTOR), esp8266_identity.esphome_settings(
            IDENTITY, kinds.of_run(self.ctx.state).esphome_saved_words))
        self.assertEqual((result["identity_kept"], result["identity_from"]),
                         (True, "its Sonoff backup on this computer"))
        self.assertEqual(self.written(HIGH, 2), b"\xea\x04", "the installer untouched")
        self.assertEqual(run_record.latest(self.written(RECORD_AT, run_record.SIZE))[2].status, run_record.COMPLETE)
        self.assertEqual(result["size"], len(IMAGE))
        self.assertEqual(self.ctx.state.input(esphome.ROOM), {"route": "high", "room": HIGH - len(plans.padded(IMAGE))})

    def test_an_identity_past_the_room_its_kinds_esphome_leaves_is_refused_nothing_written(self):
        # The room is the run's kind's: one whose ESPHome saved more entities
        # would leave the made-up S20's record too little.
        self.on(HIGH, "high")
        record = len(sonoff_identity.to_record(IDENTITY))
        more = next(n for n in range(100) if esp8266_identity.esphome_room(n) < record)
        crowded = dataclasses.replace(kinds.of_run(self.ctx.state), esphome_saved_words=more)
        writes = len(self.device.writes)
        with mock.patch.object(esphome.kinds, "of_run", return_value=crowded), \
                self.assertRaisesRegex(errors.Abort, f"cannot be written: the identity, {record} bytes, does not fit") \
                as stopped:
            esphome.step_write(self.ctx)
        self.assertEqual(failures.class_of(stopped.exception), "preparation")
        self.assertEqual(len(self.device.writes), writes)

    def test_in_a_run_begun_on_the_installer_over_a_flash_part_written_it_writes_the_rest(self):
        # A stopped run's I1 left part of ESPHome written; this run's L1
        # recorded its plan as the installer runs from the high link.
        self.ctx.state.set_input("source", "installer")
        self.on(HIGH, "high")
        self.device.flash[SECTOR:len(IMAGE) // 2] = b"\0" * (len(IMAGE) // 2 - SECTOR)
        self.assertEqual(esphome.step_write(self.ctx)["route"], "high")
        self.assertTrue(imprint.derived_from(self.written(0, len(IMAGE)), IMAGE))

    def test_a_block_spoilt_as_asked_is_refused_and_sent_again_whole(self):
        # --simulate-bad-image I1: once a run, by the installer's own check.
        self.on(HIGH, "high")
        self.run_step("I1", esphome.step_write, spoil="I1")
        self.assertEqual((self.ctx.state.data["captures"]["I1.spoilt"], self.refused_as_spoilt()), (1, 1))
        self.assertTrue(imprint.derived_from(self.written(0, len(IMAGE)), IMAGE))

    def test_done_again_once_esphome_answers_it_writes_nothing(self):
        self.on(HIGH, "high")
        writes = len(self.device.writes)
        with mock.patch.object(esphome.esphome, "is_esphome", return_value=True):
            self.assertEqual(esphome.step_write(self.ctx), {"already_installed": True})
        self.assertEqual(len(self.device.writes), writes)

    def test_option_a_writes_esphome_below_user2_where_the_installer_runs(self):
        self.on(USER2, "option-a", "unlisted")
        installer = self.written(USER2, 0x3000)
        result = esphome.step_write(self.ctx)
        written = self.written(0, len(IMAGE))
        self.assertTrue(imprint.derived_from(written, IMAGE), "the image, nothing but the Wi-Fi changed")
        self.assertEqual(imprint.imprinted_ssid(written, IMAGE), SETTINGS["staSsid"])
        self.assertEqual(self.written(USER2, 0x3000), installer, "the installer untouched")
        self.assertEqual(self.device.restarts, [], "no move: it is written from where the installer runs")
        self.assertEqual(self.ctx.state.input(esphome.ROOM),
                         {"route": "user2", "room": USER2 - len(plans.padded(IMAGE))})
        self.assertEqual(run_record.latest(self.written(RECORD_AT, run_record.SIZE))[2].status, run_record.COMPLETE)
        self.assertEqual(result["route"], "user2")

    def test_from_user1_the_installer_moves_to_user2_first_then_writes_esphome(self):
        self.on(0x1000, "option-a", "fell-back")
        result = esphome.step_write(self.ctx)
        self.assertEqual(self.device.restarts, [USER2], "moved, in normal mode, as on the way to Tasmota lite")
        self.assertTrue(imprint.derived_from(self.written(0, len(IMAGE)), IMAGE))
        self.assertEqual(result["route"], "user2")

    def test_i1_carries_out_the_plan_esphome_plan_makes(self):
        self.on(HIGH, "high")
        with PlansMade((esphome, "esphome_plan")) as made:
            esphome.step_write(self.ctx)
        self.assertEqual(made.ran_as_made(), ["esphome"])

    def test_from_user1_i1_carries_out_the_plans_its_makers_make(self):
        self.on(0x1000, "option-a", "fell-back")
        with PlansMade((helper, "link_plan"), (helper, "link_start_plan"), (esphome, "esphome_plan")) as made:
            esphome.step_write(self.ctx)
        self.assertEqual(made.ran_as_made(), ["user2", "user2_start", "esphome"])

    def test_from_user1_nothing_moves_or_is_written_without_the_backup(self):
        self.on(0x1000, "option-a", "fell-back")
        self.ctx.state.set_input("backup_outcome", "failed")
        before = bytes(self.device.flash)
        with self.assertRaisesRegex(errors.Abort, re.escape(helper.NO_WAY_BACK)):
            esphome.step_write(self.ctx)
        self.assertEqual((bytes(self.device.flash), self.device.restarts, self.device.running),
                         (before, [], 0x1000), "no user2 link, parameter or restart")

    def test_high_planned_but_not_at_the_high_link_is_refused_nothing_written(self):
        self.on(USER2, "high")
        before = bytes(self.device.flash)
        with self.assertRaisesRegex(errors.Abort, "not laid out as this tool expects.*--new"):
            esphome.step_write(self.ctx)
        self.assertEqual(bytes(self.device.flash), before)

    def test_nothing_is_written_without_the_backup(self):
        self.on(HIGH, "high")
        self.ctx.state.set_input("backup_outcome", "failed")
        writes = len(self.device.writes)
        with self.assertRaisesRegex(errors.Abort, re.escape(helper.NO_WAY_BACK)):
            esphome.step_write(self.ctx)
        self.assertEqual(len(self.device.writes), writes)


class ParametersTests(EsphomeTestCase):
    def test_its_sdks_parameters_are_written_where_a_larger_flash_keeps_them_elsewhere(self):
        self.on(USER2, "option-a")
        params = b"P" * 3 * SECTOR
        with mock.patch.object(helper, "sdk_parameters", return_value=(0xE0000, params)):   # room of the stand-in's
            esphome.step_write(self.ctx)
        self.assertEqual(self.written(0xE0000, len(params)), params)


class PlanMakerTests(unittest.TestCase):
    def test_esphome_plan_writes_the_image_its_wifi_in_it_as_i1_did(self):
        wifi = ("home-wifi", "made-up-password")
        for settings in (None, esp8266_identity.esphome_settings(IDENTITY, S20_SAVED_WORDS)):
            with self.subTest(settings=settings is not None):
                self.assertEqual(esphome.esphome_plan(IMAGE, wifi, settings, HIGH, "t" * 64, LAYOUT),
                                 plans.esp8266_eboot_image("esphome", "ESPHome", imprint.imprint(IMAGE, *wifi),
                                                           settings, esp8266_identity.SETTINGS_AT, HIGH, "t" * 64,
                                                           flash_size=LAYOUT.size))


class UpdateSpanTests(unittest.TestCase):
    def test_an_update_is_staged_in_whole_sectors_ending_at_update_end(self):
        end = esphome.UPDATE_END
        self.assertEqual(esphome.update_span(SECTOR), (end - SECTOR, end))
        self.assertEqual(esphome.update_span(SECTOR + 1), (end - 2 * SECTOR, end))

    def test_the_room_is_what_an_update_the_images_size_leaves_in_front_of_its_span(self):
        end = esphome.UPDATE_END
        for size in (len(IMAGE), end // 2 - 1, end // 2 + 1):
            image = bytes(size)
            with self.subTest(size=size):
                start, _ = esphome.update_span(size)
                self.assertEqual(esphome.update_room(image), start - len(plans.padded(image)))
                self.assertEqual(esphome.update_room(image), end - 2 * len(plans.padded(image)))


if __name__ == "__main__":
    unittest.main()

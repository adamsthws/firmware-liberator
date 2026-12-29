"""The kinds of device the tool converts, and what is each one's own."""
import dataclasses
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from tools.autoflash import kinds
from tools.autoflash.errors import Abort
from tools.autoflash.state import RunState
from tools.espressif import esp8266_record


S60 = kinds.SONOFF_S60
ROOT = Path(__file__).resolve().parents[2]
# The kinds with no ESPHome config yet, and why: every other has one, ready or not.
NO_ESPHOME_YET = {"sonoff-ws01tpe-e": "its pins are inferred from the Type F's: its firmware is built once its own "
                                      "firmware is known"}


class SonoffKeepsTests(unittest.TestCase):
    """What a kind's Sonoff firmware keeps its settings in (Kind.sonoff_keeps)."""

    def test_the_first_pow_alone_keeps_the_record_and_goes_back_from_its_backup_alone(self):
        for kind in kinds.EVERY:
            keeps = (esp8266_record.RECORD, True) if kind is kinds.SONOFF_POW else (esp8266_record.STORES, False)
            with self.subTest(kind.key):
                self.assertEqual((kind.sonoff_keeps, kind.back_from_backup_alone), keeps)


class TooOldTests(unittest.TestCase):
    """Sonoff's versions a kind is not read or converted from (Kind.sonoff_from)."""

    def test_a_version_is_compared_as_numbers_a_short_one_as_if_its_last_were_0(self):
        too_old = kinds.SONOFF_S20.too_old
        for version in ("1.6.0", "2.10.0", "3.0.1", "3.3", "3.3.0", "3.3.99", "3"):
            self.assertTrue(too_old(version), version)
        for version in ("3.4", "3.4.0", "3.4.0.1", "3.10.0", "10.0.0", "4"):
            self.assertFalse(too_old(version), version)

    def test_one_that_is_not_numbers_alone_is_not_told(self):
        for version in ("", "1.6.0-beta", "v1.6.0", "1.6."):
            self.assertFalse(kinds.SONOFF_S20.too_old(version), version)

    def test_a_kind_with_no_first_version_turns_none_down(self):
        for kind in (kinds.SONOFF_S60, kinds.SONOFF_POW):
            with self.subTest(kind.key):
                self.assertEqual(kind.sonoff_from, ())
                for version in ("0.0.1", "2.0.4", "2.6.1", "3.3.0"):
                    self.assertFalse(kind.too_old(version), version)

    def test_an_esp8266_kind_whose_firmware_keeps_the_stores_has_a_first_version_and_no_other(self):
        for kind in kinds.EVERY:
            if kind.family == "esp8266":
                with self.subTest(kind.key):
                    self.assertEqual(kind.sonoff_from, (3, 4, 0) if kind.sonoff_keeps == esp8266_record.STORES else ())

    def test_what_ewelink_offers_one_is_a_word_for_its_report(self):
        found = [kinds.SONOFF_S20.update_offered(latest) for latest in (
            {"offers": [{"version": "2.6.1"}, {"version": "3.8.2"}]}, {"offers": [{"version": "2.6.1"}]},
            {"problem": "OSError"})]
        self.assertEqual(tuple(found), kinds.UPDATES_OFFERED)
        self.assertEqual(kinds.SONOFF_S20.update_offered({"offers": []}), "not-offered")


class KnownByTests(unittest.TestCase):
    def test_an_account_device_is_known_by_its_product_model_or_its_firmware(self):
        self.assertIs(kinds.for_account("S60TPG", ""), S60)
        self.assertIs(kinds.for_account(" s60tpf ", None), S60)
        self.assertIs(kinds.for_account("", "SN-ESP32C3-S60-01"), S60)
        self.assertIsNone(kinds.for_account("MINIR4M", "SN-ESP32-MINIR4M"))
        self.assertIsNone(kinds.for_account("S60ZBTPF", ""))  # the Zigbee S60

    def test_the_orb_socket_is_known_by_the_type_fs_model_alone_never_as_an_s61(self):
        ws01 = kinds.SONOFF_WS01
        for product in ("WS01TPF-E", " ws01tpf-e "):
            with self.subTest(product):
                self.assertIs(kinds.for_account(product, "SN-BK7238-WS01-01"), ws01)
                self.assertIs(kinds.for_account(product, ""), ws01)
        # The Type E, a kind of its own (SiblingTests), and one eWeLink gives no
        # product model for, which may be a Type E: not converted on its pins.
        self.assertIsNone(kinds.for_account("WS01TPE-E", "SN-BK7238-WS01-01"))
        self.assertIsNone(kinds.for_account("", "SN-BK7238-WS01-01"))
        self.assertTrue(kinds.lacks_product_model("", "SN-BK7238-WS01-01"))
        for other in ("WS01TPG-E", "WS01", "WS01TPE", "WS01TPE-EX"):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "SN-BK7238-WS01-01", among=kinds.EVERY))
        self.assertIs(kinds.for_account("S61STPF", "SN-BK7238-S61-01"), kinds.SONOFF_S61)
        self.assertIs(kinds.for_account("BASIC-1GS", "SN-BK7238-BASICR5-01"), kinds.SONOFF_BASIC_1GS)
        self.assertEqual(ws01.only_product, "WS01TPF-E")
        self.assertEqual(ws01.display_name, "Sonoff-WS01")
        self.assertTrue(ws01.ready)
        self.assertEqual((ws01.has_relay, ws01.has_meter, ws01.layout), (True, True, "beken-4m"))

    def test_a_kind_with_one_product_model_gives_it_and_one_with_several_does_not(self):
        self.assertEqual(kinds.SONOFF_POW_ELITE.only_product, "POWR316D")
        self.assertEqual(kinds.SONOFF_BASIC_1GS.only_product, "BASIC-1GS")
        for several in (S60, *(kind for kind in kinds.EVERY if kind.product.pattern.startswith(("NSPANEL", "DUALR3",
                                                                                                "M5-")))):
            self.assertEqual(several.only_product, "", several.key)
        for kind in kinds.EVERY:
            if kind.only_product:
                self.assertIs(kinds.for_account(kind.only_product, None, among=kinds.EVERY), kind)

    def test_a_stock_firmware_more_than_one_device_calls_itself_is_not_enough(self):
        # The POWR320D's relay is a latching one on other pins, and the Matter
        # M5's firmware is locked: neither is to be taken for its neighbour.
        self.assertIs(kinds.for_account("POWR316D", "SN-ESP32D0-POWR3-01"), kinds.SONOFF_POW_ELITE)
        self.assertIsNone(kinds.for_account("POWR320D", "SN-ESP32D0-POWR3-01"))
        self.assertIsNone(kinds.for_account("", "SN-ESP32D0-POWR3-01"))
        self.assertIsNone(kinds.for_account("THR316D", "SN-ESP32D0-THR3-01"))
        self.assertIsNone(kinds.for_account("M5-3C-86W", ""))

    def test_the_devices_on_the_s20s_firmware_are_told_apart_by_their_product_model(self):
        # The S26, S26R1 and SV's firmware calls itself an S20's too.
        own = {"S20": kinds.SONOFF_S20, "s20": kinds.SONOFF_S20, "S26": kinds.SONOFF_S26,
               "S26R1": kinds.SONOFF_S26, "s26r1": kinds.SONOFF_S26, "SV": kinds.SONOFF_SV, "sv": kinds.SONOFF_SV}
        for product, kind in own.items():
            with self.subTest(product):
                self.assertIs(kinds.for_account(product, "PSA-B01-GL", among=kinds.EVERY), kind)
                self.assertIs(kinds.for_account(product, "", among=kinds.EVERY), kind)
        # None, or a product no kind names, is none of them.
        for other in ("S26R", "SVR2", "", "OTHER"):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSA-B01-GL", among=kinds.EVERY))

    def test_of_the_devices_whose_firmware_calls_itself_a_dual_r2s_only_the_dual_r2_is_its_kind(self):
        # Others carry PSF-B04-GL too, each its own kind.
        for product in ("DUALR2", "dualr2"):
            with self.subTest(product):
                self.assertIs(kinds.for_account(product, "PSF-B04-GL", among=kinds.EVERY), kinds.SONOFF_DUALR2)
                self.assertIs(kinds.for_account(product, "", among=kinds.EVERY), kinds.SONOFF_DUALR2)
        for other in ("DUALR2X", "", "OTHER"):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSF-B04-GL", among=kinds.EVERY))
        self.assertIs(kinds.for_account("TX2C", "PSF-B04-GL", among=kinds.EVERY), kinds.SONOFF_TX2C)
        self.assertIs(kinds.for_account("4CHPROR3", "PSF-B04-GL", among=kinds.EVERY), kinds.SONOFF_4CHPROR3)
        self.assertIs(kinds.for_account("IFAN02", "PSF-B04-GL", among=kinds.EVERY), kinds.SONOFF_IFAN02)
        self.assertIs(kinds.for_account("4CHPROR2", "PSF-B04-GL", among=kinds.EVERY), kinds.SONOFF_4CHPROR2)
        self.assertIs(kinds.for_account("TX3C", "PSF-B04-GL", among=kinds.EVERY), kinds.SONOFF_TX3C)
        self.assertNotIn(kinds.SONOFF_DUALR2, kinds.READY)

    def test_the_tx2c_is_its_kind_by_its_product_model_alone(self):
        # Its firmware calls itself PSF-B04-GL, the Dual R2's: only its product
        # model says it is the TX two-gang.
        kind = kinds.SONOFF_TX2C
        for product in ("TX2C", "tx2c"):
            for stock in ("PSF-B04-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("TX2C", "PSF-B04-GL"))
        # The one-gang is a kind of its own, on PSF-B01-GL, whatever it reports.
        self.assertIs(kinds.for_account("TX1C", "PSF-B04-GL", among=kinds.EVERY), kinds.SONOFF_TX1C)
        # So is the three-gang, on the same firmware.
        self.assertIs(kinds.for_account("TX3C", "PSF-B04-GL", among=kinds.EVERY), kinds.SONOFF_TX3C)
        # The earlier T1 two-gang as the Homey eWeLink app names it ("T1 2C"),
        # the TX two-gangs' item numbers as Blakadder's templates give them,
        # and the TX Ultimate two-gang.
        for other in ("TX2CX", "T1 2C", "T0EU2C", "T1EU2C", "T2EU2C", "T3EU2C", "T2UK2C", "T2T3US",
                      "T0US", "T5-2C-86", "T5-2C-120"):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSF-B04-GL", among=kinds.EVERY))

    def test_the_tx3c_is_its_kind_by_its_product_model_alone(self):
        # Its firmware calls itself PSF-B04-GL, the Dual R2's: only its product
        # model says it is the TX three-gang.
        kind = kinds.SONOFF_TX3C
        for product in ("TX3C", "tx3c"):
            for stock in ("PSF-B04-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("TX3C", "PSF-B04-GL"))
        # The one- and two-gang and the M5 three-gang are kinds of their own.
        for product, own in (("TX1C", kinds.SONOFF_TX1C), ("TX2C", kinds.SONOFF_TX2C),
                             ("M5-3C-86", kinds.SONOFF_M5_3C)):
            with self.subTest(product):
                self.assertIs(kinds.for_account(product, "PSF-B04-GL", among=kinds.EVERY), own)
        # The name cut short, run on or written otherwise, the earlier T1
        # three-gang as "T1 2C" is named, the TX three-gangs' item numbers as
        # Sonoff's page and Blakadder's templates give them, the FCC filings'
        # models and the TX Ultimate three-gang.
        for other in ("TX3", "TX3CX", "TX3C-US", "TX3C-HW", "TX 3C", "XTX3C", "TX4C", "T1 3C", "T1-3C", "T3C",
                      "T0EU3C", "T1EU3C", "T2EU3C", "T3EU3C", "T1UK3C", "T2UK3C", "T0US3C", "T3US3C", "T0US",
                      "T2T3US", "T5-3C-86", "T5-3C-120", ""):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSF-B04-GL", among=kinds.EVERY))
                self.assertIsNone(kinds.for_account(other, "", among=kinds.EVERY))
        # On another firmware model it is this kind by its name, but not on its
        # firmware: a readout or a conversion counts it as a device not seen.
        self.assertTrue(kind.on_its_firmware("PSF-B04-GL"))
        for stock in ("PSF-B01-GL", "PSA-B01-GL"):
            with self.subTest(stock):
                self.assertIs(kinds.for_account("TX3C", stock, among=kinds.EVERY), kind)
                self.assertFalse(kind.on_its_firmware(stock))
        self.assertTrue(kind.names_its_tasmota("Sonoff-TX3C"))
        for name in ("Sonoff-TX2C", "Sonoff-TX1C", "Sonoff-TX3CX"):
            with self.subTest(name):
                self.assertFalse(kind.names_its_tasmota(name))

    def test_the_4chpror3_is_its_kind_by_its_product_model_alone(self):
        # Its firmware calls itself PSF-B04-GL, the Dual R2's: only its product
        # model says it is the 4CH Pro R3.
        kind = kinds.SONOFF_4CHPROR3
        for product in ("4CHPROR3", "4chpror3"):
            for stock in ("PSF-B04-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("4CHPROR3", "PSF-B04-GL"))
        # The R2 is a kind of its own.
        self.assertIs(kinds.for_account("4CHPROR2", "PSF-B04-GL", among=kinds.EVERY), kinds.SONOFF_4CHPROR2)
        # The earlier 4CH Pro as SonoffLAN's list and the Homey eWeLink app
        # name it ("4CH Pro"), the model the R3's FCC filing gives (4CHPRO-R3),
        # and the R3's name run on.
        for other in ("4CH Pro", "4CHPRO", "4CHPRO-R3", "4CHPROR3X"):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSF-B04-GL", among=kinds.EVERY))

    def test_the_4chpror2_is_its_kind_by_its_product_model_alone(self):
        # Its firmware calls itself PSF-B04-GL, the Dual R2's: only its product
        # model says it is the 4CH Pro R2.
        kind = kinds.SONOFF_4CHPROR2
        for product in ("4CHPROR2", "4chpror2"):
            for stock in ("PSF-B04-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("4CHPROR2", "PSF-B04-GL"))
        # The R3 is a kind of its own.
        self.assertIs(kinds.for_account("4CHPROR3", "PSF-B04-GL", among=kinds.EVERY), kinds.SONOFF_4CHPROR3)
        # The first 4CH Pro as SonoffLAN's list and the Homey eWeLink app name
        # it, the 4CH R2, which has no radio, and the R2's name written
        # otherwise, cut short or run on.
        for other in ("4CH Pro", "4CHPRO", "4CHR2", "4CHPRO-R2", "4CHPROR", "4CHPROR2X"):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSF-B04-GL", among=kinds.EVERY))

    def test_the_4chr3_is_its_kind_by_its_product_model_alone(self):
        # Its firmware calls itself PSF-B04-GL, the Dual R2's: only its product
        # model says it is the 4CH R3.
        kind = kinds.SONOFF_4CHR3
        for product in ("4CHR3", "4chr3"):
            for stock in ("PSF-B04-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("4CHR3", "PSF-B04-GL"))
        # The 4CH and the 4CH Pros are kinds of their own.
        for product, own in (("4CH", kinds.SONOFF_4CH), ("4CHPROR2", kinds.SONOFF_4CHPROR2),
                             ("4CHPROR3", kinds.SONOFF_4CHPROR3)):
            with self.subTest(product):
                self.assertIs(kinds.for_account(product, "PSF-B04-GL", among=kinds.EVERY), own)
        # The earlier 4CH R2, the first 4CH Pro as SonoffLAN's list names it, and
        # the R3's name written otherwise, cut short or run on.
        for other in ("4CHR2", "4CH Pro", "4CHPRO", "Sonoff 4CH", "4CH R3", "4CH-R3", "4CHR", "4CHR3X", "X4CHR3",
                      "CHR3", ""):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSF-B04-GL", among=kinds.EVERY))
                self.assertIsNone(kinds.for_account(other, "", among=kinds.EVERY))
        # On another firmware model it is this kind by its name, but not on its
        # firmware: a readout or a conversion counts it as a device not seen.
        self.assertTrue(kind.on_its_firmware("PSF-B04-GL"))
        for stock in ("PSF-A04-GL", "PSF-B01-GL"):
            with self.subTest(stock):
                self.assertIs(kinds.for_account("4CHR3", stock, among=kinds.EVERY), kind)
                self.assertFalse(kind.on_its_firmware(stock))
        self.assertTrue(kind.names_its_tasmota("Sonoff-4CHR3"))
        for name in ("Sonoff-4CH", "Sonoff-4CHPROR3", "Sonoff-4CHR3X"):
            with self.subTest(name):
                self.assertFalse(kind.names_its_tasmota(name))

    def test_the_4ch_is_its_kind_by_its_product_model_alone(self):
        # Its firmware calls itself PSF-B04-GL, the Dual R2's: only its product
        # model says it is a 4CH.
        kind = kinds.SONOFF_4CH
        for product in ("4CH", "4ch"):
            for stock in ("PSF-B04-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("4CH", "PSF-B04-GL"))
        # The other 4CHs that are kinds stay their own.
        for product, own in (("4CHR3", kinds.SONOFF_4CHR3), ("4CHPROR2", kinds.SONOFF_4CHPROR2),
                             ("4CHPROR3", kinds.SONOFF_4CHPROR3)):
            with self.subTest(product):
                self.assertIs(kinds.for_account(product, "PSF-B04-GL", among=kinds.EVERY), own)
        # The first 4CH and the first 4CH Pro as eWeLink accounts in public
        # logs name them, the R2 as Itead names it, and the name written
        # otherwise, cut short or run on.
        for other in ("4CH Pro", "4CHPRO", "Sonoff 4CH", "Sonoff 4CH Pro", "4CHR2", "4CH R2", "4CHR", "4CHX", "X4CH",
                      "4 CH", "4C", "CH", ""):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSF-B04-GL", among=kinds.EVERY))
                self.assertIsNone(kinds.for_account(other, "", among=kinds.EVERY))
        # On another firmware model, as the first 4CH's module names, it is this
        # kind by its name, but not on its firmware: a readout or a conversion
        # counts it as a device not seen.
        self.assertTrue(kind.on_its_firmware("PSF-B04-GL"))
        for stock in ("PSF-A04-GL", "PSF-B01-GL"):
            with self.subTest(stock):
                self.assertIs(kinds.for_account("4CH", stock, among=kinds.EVERY), kind)
                self.assertFalse(kind.on_its_firmware(stock))
        self.assertTrue(kind.names_its_tasmota("Sonoff-4CH"))
        for name in ("Sonoff-4CHR3", "Sonoff-4CHPROR2", "Sonoff-4CHPROR3", "Sonoff 4CH Pro"):
            with self.subTest(name):
                self.assertFalse(kind.names_its_tasmota(name))

    def test_the_ifan02_is_its_kind_by_its_product_model_alone(self):
        # Its firmware calls itself PSF-B04-GL, the Dual R2's: only its product
        # model says it is the iFan02.
        kind = kinds.SONOFF_IFAN02
        for product in ("IFAN02", "ifan02"):
            for stock in ("PSF-B04-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("IFAN02", "PSF-B04-GL"))
        # Its successors, the iFan03 and iFan04 (whose second chip talks to the
        # ESP8285 over a serial line, Tasmota's driver), their regions' models,
        # and the name cut short or run on.
        for other in ("IFAN03", "IFAN04-H", "IFAN04-L", "IFAN", "IFAN2", "IFAN02X"):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSF-B04-GL", among=kinds.EVERY))
        # The iFan04 is a kind of its own.
        self.assertIs(kinds.for_account("IFAN04", "PSF-B04-GL", among=kinds.EVERY), kinds.SONOFF_IFAN04)

    def test_the_ifan04_is_its_kind_by_its_product_model_alone(self):
        # Its firmware calls itself PSF-BFB-GL, which FlashDumps gives the
        # iFan03 too: only its product model says it is an iFan04.
        kind = kinds.SONOFF_IFAN04
        for product in ("IFAN04", "iFan04"):
            for stock in ("PSF-BFB-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("IFAN04", "PSF-BFB-GL"))
        # The iFan03, on the same firmware; the names on the two iFan04s'
        # boxes, which no source shows eWeLink using; and the name cut short,
        # run on or written otherwise.
        for other in ("IFAN03", "IFAN04-L", "IFAN04-H", "IFAN04L", "IFAN", "IFAN0", "IFAN4", "IFAN04X", "XIFAN04",
                      "SONOFF IFAN04", "FAN04", ""):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSF-BFB-GL", among=kinds.EVERY))
                self.assertIsNone(kinds.for_account(other, "", among=kinds.EVERY))
        self.assertIs(kinds.for_account("IFAN02", "PSF-BFB-GL", among=kinds.EVERY), kinds.SONOFF_IFAN02)
        # On another firmware model it is this kind by its name, not on its firmware.
        self.assertTrue(kind.on_its_firmware("PSF-BFB-GL"))
        for stock in ("PSF-B04-GL", "PSF-BRA-GL"):
            with self.subTest(stock):
                self.assertIs(kinds.for_account("IFAN04", stock, among=kinds.EVERY), kind)
                self.assertFalse(kind.on_its_firmware(stock))
        self.assertTrue(kind.names_its_tasmota("Sonoff-IFAN04"))
        for name in ("Sonoff-IFAN02", "Sonoff iFan02", "SonoffiFan03", "iFan04-H", "iFan04-L"):
            with self.subTest(name):
                self.assertFalse(kind.names_its_tasmota(name))

    def test_the_mini_is_its_kind_by_its_product_model_alone(self):
        # Its firmware calls itself PSF-BD1-GL, as a public Mini R2's flash
        # does too: only its product model says it is a MINI.
        kind = kinds.SONOFF_MINI
        for product in ("MINI", "mini"):
            for stock in ("PSF-BD1-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("MINI", "PSF-BD1-GL"))
        # Its successors and the other MINIs, as devices/listed.json, SonoffLAN's
        # list and Blakadder's pages name them, and its name run on.
        for other in ("MINIR2", "MINIR3", "MINIR4M", "MINI-D", "MINI-DIM", "MINI-RBS", "MINI-2GS", "MINI-1GSP",
                      "MINI-1GSP-TEST", "MINI-ZB2GS-L", "ZBMINIL2", "MINIX", "MIN", "", "OTHER"):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSF-BD1-GL", among=kinds.EVERY))
                self.assertIsNone(kinds.for_account(other, "", among=kinds.EVERY))
        # The MINI Extreme is its own kind, and neither is the other's firmware's.
        self.assertIs(kinds.for_account("MINIR4", "PSF-BD1-GL", among=kinds.EVERY), kinds.SONOFF_MINIR4)
        self.assertIs(kinds.for_account("MINI", kinds.SONOFF_MINIR4.stock_model, among=kinds.EVERY), kind)
        for name in ("Sonoff-MINIR4", "Sonoff MINI Extreme", "Sonoff MINIR2"):
            with self.subTest(name):
                self.assertFalse(kind.names_its_tasmota(name))
        self.assertTrue(kind.names_its_tasmota("Sonoff-MINI"))
        self.assertFalse(kinds.SONOFF_MINIR4.names_its_tasmota("Sonoff-MINI"))

    def test_the_th16r2_is_its_kind_by_its_product_model_alone(self):
        # Its firmware calls itself PSA-BHA-GL, as other THs' does: only its
        # product model says it is a TH16 R2.
        kind = kinds.SONOFF_TH16R2
        for product in ("TH16R2", "th16r2"):
            for stock in ("PSA-BHA-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("TH16R2", "PSA-BHA-GL"))
        # The first TH16, as SonoffLAN's tests name it, the TH10, the TH
        # Origin 20A, as Blakadder's template names it, and the TH16 R2's name
        # written otherwise, cut short or run on.
        for other in ("TH16", "TH10", "THR320", "TH16-R2", "TH16R", "TH16R2X", "TH16R3", ""):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSA-BHA-GL", among=kinds.EVERY))
                self.assertIsNone(kinds.for_account(other, "", among=kinds.EVERY))
        # The other THs that are kinds stay their own, whatever model is given with them.
        for product, own in (("TH10R2", kinds.SONOFF_TH10R2), ("THR320D", kinds.SONOFF_TH_ELITE),
                             ("THR316D", kinds.SONOFF_TH_ELITE_16A), ("THR316", kinds.SONOFF_THR316)):
            with self.subTest(product):
                self.assertIs(kinds.for_account(product, "PSA-BHA-GL", among=kinds.EVERY), own)
                self.assertIs(kinds.for_account("TH16R2", own.stock_model, among=kinds.EVERY), kind)

    def test_the_l1_is_its_kind_by_its_product_model_alone(self):
        kind = kinds.SONOFF_L1
        for product in ("L1", "l1"):
            for stock in ("PSF-BTA-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("L1", "PSF-BTA-GL"))
        # The L1 Lite, however it is written, the later strips, as
        # devices/listed.json and SonoffLAN name them, other lights, and its name
        # run on.
        for other in ("L1 LITE", "L1-LITE", "L1LITE", "L1 Lite", "L2", "L3", "L3-5M-P", "L1R2", "L10", "XL1", "B1",
                      "L", "Spider Z", "", "OTHER"):
            with self.subTest(other):
                for stock in ("PSF-BTA-GL", ""):
                    self.assertIsNone(kinds.for_account(other, stock, among=kinds.EVERY))
        # One with another chip, on another firmware model, is not on its firmware.
        self.assertTrue(kind.on_its_firmware("PSF-BTA-GL"))
        for stock in ("OPL-LED-01", "PSF-B04-GL", "", None):
            with self.subTest(stock=stock):
                self.assertFalse(kind.on_its_firmware(stock))
        self.assertTrue(kind.names_its_tasmota("Sonoff-L1"))
        for name in ("Sonoff-L1 Lite", "Sonoff-L2", "Sonoff L1 Lite"):
            with self.subTest(name):
                self.assertFalse(kind.names_its_tasmota(name))

    def test_the_rf_bridge_is_its_kind_by_its_product_model_alone(self):
        kind = kinds.SONOFF_RFBRIDGE433
        for product in ("RFBRIDGE433", "RFBridge433"):
            for stock in ("PSF-BRA-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("RFBRIDGE433", "PSF-BRA-GL"))
        # RFBRIDGE reports the same firmware model, and nothing shows it is this
        # device; a Zigbee bridge as SonoffLAN's list names it, and its name run on.
        for other in ("RFBRIDGE", "RF_BRIDGE", "RFBRIDGE433R2", "RFBRIDGE-U", "RFBRIDGER2", "ZBBRIDGE", "",
                      "OTHER"):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSF-BRA-GL", among=kinds.EVERY))
                self.assertIsNone(kinds.for_account(other, "", among=kinds.EVERY))
        self.assertTrue(kind.names_its_tasmota("Sonoff-RFBRIDGE433"))
        self.assertFalse(kind.names_its_tasmota("Sonoff Bridge"))

    def test_the_devices_on_psf_b01_gl_are_told_apart_by_their_product_model(self):
        # Readouts show other devices' firmware calling itself PSF-B01-GL too
        # (devices/listed.json), and the product 0185 with it: only a kind's
        # own product model says a device is that kind.
        on_it = [kind for kind in kinds.EVERY if kind.stock_model == kinds.SONOFF_S26R2.stock_model]
        self.assertIn(kinds.SONOFF_BASICR2, on_it)
        self.assertIn(kinds.SONOFF_TX1C, on_it)
        self.assertIn(kinds.SONOFF_BASIC2, on_it)
        self.assertIn(kinds.SONOFF_PS16, on_it)
        self.assertIn(kinds.SONOFF_S55R1, on_it)
        for kind in on_it:
            for product in (kind.example_product_model, kind.example_product_model.lower()):
                for stock in (kind.stock_model, ""):
                    with self.subTest(product=product, stock=stock):
                        self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
            # Not converted yet: no real run takes it.
            self.assertNotIn(kind, kinds.READY)
            self.assertIsNone(kinds.for_account(kind.example_product_model, kind.stock_model))
        for other in ("0185", "S26R2X", "BASICR2X", "BASIC2X", "BASIC_R3", "BASICRF_R3", "BASICR3",
                      "TX1CX", "PS-16X", "PS16", "PS-16-DZ", "PS-16-M", "PS-16-NE", "PS-16-WPE",
                      "S55", "S55R1X", "S55TPB", "S55TPD", "S55TPE", "S55TPF", "S55TPG", "S55TPI", "", "OTHER"):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSF-B01-GL", among=kinds.EVERY))

    def test_the_th10r2_is_its_kind_by_its_product_model_alone(self):
        # On the TH16 R2's firmware: only its product model says it is a TH10 R2.
        kind = kinds.SONOFF_TH10R2
        for product in ("TH10R2", "th10r2"):
            for stock in ("PSA-BHA-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("TH10R2", "PSA-BHA-GL"))
        # The first TH10 and TH16, the TH Origin 20A, and the TH10 R2's name
        # written otherwise, cut short or run on.
        for other in ("TH10", "TH16", "THR320", "TH10-R2", "TH10R", "TH10R2X", "TH10R3", "XTH10R2", ""):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSA-BHA-GL", among=kinds.EVERY))
                self.assertIsNone(kinds.for_account(other, "", among=kinds.EVERY))
        # The other THs that are kinds stay their own.
        for product, own in (("TH16R2", kinds.SONOFF_TH16R2), ("THR320D", kinds.SONOFF_TH_ELITE),
                             ("THR316D", kinds.SONOFF_TH_ELITE_16A), ("THR316", kinds.SONOFF_THR316)):
            with self.subTest(product):
                self.assertIs(kinds.for_account(product, "PSA-BHA-GL", among=kinds.EVERY), own)
                self.assertIs(kinds.for_account("TH10R2", own.stock_model, among=kinds.EVERY), kind)

    def test_the_basic_is_its_kind_by_its_product_model_alone(self):
        # Its firmware calls itself ITA-GZ1-GL, as other devices' does: only its
        # product model says it is a Basic, which eWeLink gives as Basic too.
        kind = kinds.SONOFF_BASIC
        for product in ("BASIC", "Basic", "basic"):
            for stock in ("ITA-GZ1-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("BASIC", "ITA-GZ1-GL"))
        # The other names seen on its firmware model, which are no Basic's or
        # not known to be (devices/README.md has SONOFF), the later Basics no
        # kind has, as SonoffLAN's list and the Homey eWeLink app name them,
        # and its name cut short or run on.
        for other in ("SONOFF", "SONOFF BASIC", "SLAMPHER RF", "BASIC_R3", "BASICR3", "BASICRF", "BASICRF_R3",
                      "BASIC-1GSP", "BASI", "BASICX", "BASIC 2", "XBASIC", ""):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "ITA-GZ1-GL", among=kinds.EVERY))
                self.assertIsNone(kinds.for_account(other, "", among=kinds.EVERY))
        # The later Basics that are kinds stay their own, whatever model is given with them.
        for product, own in (("BASICR2", kinds.SONOFF_BASICR2), ("BASIC2", kinds.SONOFF_BASIC2),
                             ("BASICR4", kinds.SONOFF_BASICR4), ("BASIC-1GS", kinds.SONOFF_BASIC_1GS)):
            with self.subTest(product):
                self.assertIs(kinds.for_account(product, "ITA-GZ1-GL", among=kinds.EVERY), own)
        # A BASIC on another firmware, as public logs show some, is this kind by
        # its name, but not on its firmware: a readout or a conversion counts it
        # as a device not seen.
        for stock in ("PSF-B01-GL", "PSF-BD1-GL"):
            with self.subTest(stock):
                self.assertIs(kinds.for_account("BASIC", stock, among=kinds.EVERY), kind)
                self.assertFalse(kind.on_its_firmware(stock))
        self.assertTrue(kind.on_its_firmware("ITA-GZ1-GL"))
        self.assertTrue(kind.names_its_tasmota("Sonoff-BASIC"))
        for name in ("Sonoff-BASICR2", "Sonoff-BASIC2", "Sonoff-BASIC-1GS", "Sonoff-BASICR4"):
            with self.subTest(name):
                self.assertFalse(kind.names_its_tasmota(name))

    def test_the_rf_is_its_kind_by_its_product_model_alone(self):
        # On the Basic's firmware model: only its product model says it is an RF.
        kind = kinds.SONOFF_RF
        for product in ("RF", "rf", " RF "):
            for stock in ("ITA-GZ1-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("RF", "ITA-GZ1-GL"))
        # Other products with a 433 MHz radio, as eWeLink, SonoffLAN's list, the
        # Homey eWeLink app or Sonoff name them, and its name run on or cut short.
        for other in ("RFR2", "RFR2-8285", "RFR3", "RFBRIDGE", "BASICRF", "BASICRF_R3", "SLAMPHER RF", "SLAMPHER_RF",
                      "SONOFF RF", "SONOFF", "R", "RFX", "RF2", "RF-1", "RF 433", "XRF", ""):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "ITA-GZ1-GL", among=kinds.EVERY))
                self.assertIsNone(kinds.for_account(other, "", among=kinds.EVERY))
        for product, own in (("RFBRIDGE433", kinds.SONOFF_RFBRIDGE433), ("BASIC", kinds.SONOFF_BASIC)):
            for stock in ("ITA-GZ1-GL", own.stock_model):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), own)
        # One on another firmware is this kind by its name, but not on its
        # firmware: a readout or a conversion counts it as a device not seen.
        for stock in ("PSF-B01-GL", "PSF-BRA-GL"):
            with self.subTest(stock):
                self.assertIs(kinds.for_account("RF", stock, among=kinds.EVERY), kind)
                self.assertFalse(kind.on_its_firmware(stock))
        self.assertTrue(kind.on_its_firmware("ITA-GZ1-GL"))
        self.assertTrue(kind.names_its_tasmota("Sonoff-RF"))
        self.assertTrue(kind.names_its_esphome("", "Sonoff-RF"))
        for name in ("Sonoff-RFBRIDGE433", "Sonoff RF Bridge 433", "Sonoff-BASIC", "Sonoff-RFR2"):
            with self.subTest(name):
                self.assertFalse(kind.names_its_tasmota(name))
                self.assertFalse(kind.names_its_esphome("", name))
        self.assertFalse(kinds.SONOFF_RFBRIDGE433.names_its_tasmota("Sonoff-RF"))

    def test_the_pow_r2_is_its_kind_by_its_product_model_alone(self):
        kind = kinds.SONOFF_POWR2
        for product in ("POWR2", "PowR2"):
            for stock in ("PSC-B67-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("POWR2", "PSC-B67-GL"))
        # The POW R3 and the PSF-X67 of its firmware's family, as SonoffLAN's
        # list names them, and its name written otherwise, cut short or run on.
        for other in ("POWR3", "PSF-X67", "POW R2", "POW-R2", "SONOFF POWR2", "POWR", "POWR2X", "POWR20", "XPOWR2",
                      ""):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, "PSC-B67-GL", among=kinds.EVERY))
                self.assertIsNone(kinds.for_account(other, "", among=kinds.EVERY))
        # The later POWs that are kinds stay their own.
        for product, own in (("POWR316D", kinds.SONOFF_POW_ELITE), ("POWR320D", kinds.SONOFF_POW_ELITE_20A),
                             ("POWR316", kinds.SONOFF_POWR316), ("POW", kinds.SONOFF_POW)):
            with self.subTest(product):
                self.assertIs(kinds.for_account(product, "PSC-B67-GL", among=kinds.EVERY), own)
                self.assertFalse(kind.names_its_tasmota(f"Sonoff-{product}"))
        # The other model its app names is another device's, as far as is known.
        self.assertTrue(kind.on_its_firmware("PSC-B67-GL"))
        for stock in ("PSA-B67-GL", "PSC-B01-GL", "PSF-B67-GL"):
            with self.subTest(stock):
                self.assertIs(kinds.for_account("POWR2", stock, among=kinds.EVERY), kind)
                self.assertFalse(kind.on_its_firmware(stock))
        self.assertTrue(kind.names_its_tasmota("Sonoff-POWR2"))
        # Its flash is laid out for 4 MB, and no other ESP8266 kind's is.
        self.assertEqual({one.key for one in kinds.EVERY if one.layout == "esp8266-4m"}, {kind.key})

    def test_the_first_pow_is_its_kind_by_its_product_model_alone(self):
        kind = kinds.SONOFF_POW
        for product in ("POW", "Pow"):
            for stock in ("PSC-B01-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), kind)
        self.assertTrue(kind.product_model_decides)
        self.assertNotIn(kind, kinds.READY)
        self.assertIsNone(kinds.for_account("POW", "PSC-B01-GL"))
        # Its name is how every later POW's begins: each its own kind, or none.
        for product, own in (("POWR2", kinds.SONOFF_POWR2), ("POWR316", kinds.SONOFF_POWR316),
                             ("POWR316D", kinds.SONOFF_POW_ELITE), ("POWR320D", kinds.SONOFF_POW_ELITE_20A),
                             ("POWCT", kinds.SONOFF_POWCT), ("POWR3", None), ("POWR1", None), ("POW R1", None),
                             ("SONOFF POW", None), ("PO", None), ("", None)):
            for stock in ("PSC-B01-GL", ""):
                with self.subTest(product=product, stock=stock):
                    self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), own)
            if product:
                self.assertFalse(kind.names_its_tasmota(f"Sonoff-{product}"), product)
        self.assertTrue(kind.names_its_tasmota("Sonoff-POW"))
        for other in kinds.EVERY:
            if other is not kind:
                self.assertFalse(other.names_its_tasmota("Sonoff-POW"), other.key)
        # On another firmware model it is still a POW, and is sent nothing.
        self.assertTrue(kind.on_its_firmware("PSC-B01-GL"))
        for stock in ("PSC-B67-GL", "PSA-B01-GL", "PSF-B01-GL"):
            with self.subTest(stock):
                self.assertIs(kinds.for_account("POW", stock, among=kinds.EVERY), kind)
                self.assertFalse(kind.on_its_firmware(stock))

    def test_the_devices_made_from_another_kind_share_all_but_their_names_with_it(self):
        # Made from another kind (dataclasses.replace): its firmware, layout and
        # pins written once. Each row: the kind, the one it is made from, and
        # what else of its own it has.
        named = {"key", "name", "short", "product", "example_product_model"}
        made_from = (
            (kinds.SONOFF_S26, kinds.SONOFF_S20, set()),
            # The SV is wired as Tasmota's Sonoff SV module, not its S2X.
            (kinds.SONOFF_SV, kinds.SONOFF_S20, {"tasmota_gpio"}),
            # The S26R2's firmware is another build, which calls itself PSF-B01-GL.
            (kinds.SONOFF_S26R2, kinds.SONOFF_S20, {"stock_model"}),
            # The Basic R2 runs the S26R2's firmware, on the S20's pins too.
            (kinds.SONOFF_BASICR2, kinds.SONOFF_S20, {"stock_model"}),
            # The TX one-gang too, its touch panel on the S20's button pin.
            (kinds.SONOFF_TX1C, kinds.SONOFF_S20, {"stock_model"}),
            # The BASIC2 too: no source names its pins, inferred from the app it reports.
            (kinds.SONOFF_BASIC2, kinds.SONOFF_S20, {"stock_model"}),
            # The PS-16 too: no source names its pins, inferred from the app it reports.
            (kinds.SONOFF_PS16, kinds.SONOFF_S20, {"stock_model"}),
            # The S55 too, its button, relay and LED the S20's, wired as
            # Blakadder's Sonoff S55 template, GPIO1, 3 and 4 free.
            (kinds.SONOFF_S55R1, kinds.SONOFF_S20, {"stock_model", "tasmota_gpio"}),
            # The Dual R2 is wired as its own module, its header's switches push
            # buttons, on another build of 3.8.2 (PSF-B04-GL); its ESPHome
            # saves two relays' entities.
            (kinds.SONOFF_DUALR2, kinds.SONOFF_S20,
             {"tasmota_gpio", "stock_model", "push_button_switches", "esphome_saved_words"}),
            # The TX two-gang, on the Dual R2's firmware (PSF-B04-GL), wired as
            # Blakadder's TX two-gang templates: its touch panels buttons, its
            # ESPHome saving two relays' entities.
            (kinds.SONOFF_TX2C, kinds.SONOFF_S20, {"tasmota_gpio", "stock_model", "esphome_saved_words"}),
            # The 4CH Pro R3, on that firmware too, wired as Blakadder's
            # 4CHPROR3 template on Tasmota's 4CH Pro module: four buttons, four
            # relays, its ESPHome saving four relays' entities.
            (kinds.SONOFF_4CHPROR3, kinds.SONOFF_S20,
             {"tasmota_gpio", "stock_model", "tasmota_base", "esphome_saved_words"}),
            # The iFan02, on that firmware too, wired as Blakadder's iFan02
            # template on Tasmota's iFan02 module, with SetOption1 and its fan's
            # speeds; its ESPHome saving its light's entities and its fan's.
            (kinds.SONOFF_IFAN02, kinds.SONOFF_S20,
             {"tasmota_gpio", "stock_model", "tasmota_base", "tasmota_options", "fan_speeds",
              "esphome_saved_words"}),
            # The 4CH Pro R2, the R3's in all but its name.
            (kinds.SONOFF_4CHPROR2, kinds.SONOFF_4CHPROR3, set()),
            # The MINI, on a build of its own (PSF-BD1-GL), wired as Blakadder's
            # Sonoff Mini template: the S20's button, relay and LED, and a wall switch.
            (kinds.SONOFF_MINI, kinds.SONOFF_S20, {"tasmota_gpio", "stock_model"}),
            # The TH16 R2, on a build of its own (PSA-BHA-GL), wired as
            # Blakadder's TH10/TH16 template: the S20's button, relay and LED,
            # and a jack for a sensor.
            (kinds.SONOFF_TH16R2, kinds.SONOFF_S20, {"tasmota_gpio", "stock_model", "sensors"}),
            # The RF Bridge 433, on a build of its own (PSF-BRA-GL): no relay,
            # a radio chip on its serial line, its template on Tasmota's Sonoff
            # Bridge module; its ESPHome saving no entity.
            (kinds.SONOFF_RFBRIDGE433, kinds.SONOFF_S20,
             {"tasmota_gpio", "stock_model", "tasmota_base", "has_relay", "esphome_saved_words", "serial_radio"}),
            # The L1, on a build of its own (PSF-BTA-GL): no relay, a chip on its
            # serial line that drives its light, its template on Tasmota's
            # Sonoff L1 module; its ESPHome saving its light.
            (kinds.SONOFF_L1, kinds.SONOFF_S20,
             {"tasmota_gpio", "stock_model", "tasmota_base", "has_relay", "esphome_saved_words", "serial_light"}),
            # The TH10 R2, the TH16 R2's in all but its name.
            (kinds.SONOFF_TH10R2, kinds.SONOFF_TH16R2, set()),
            # The first Basic, on the S20's build, which names its model too: the
            # S20's button, relay and LED, and the header's GPIO14 free.
            (kinds.SONOFF_BASIC, kinds.SONOFF_S20, {"tasmota_gpio", "stock_model"}),
            # The TX three-gang, on the Dual R2's firmware (PSF-B04-GL), wired
            # as Blakadder's TX three-gang templates; its ESPHome saving three
            # relays' entities.
            (kinds.SONOFF_TX3C, kinds.SONOFF_S20, {"tasmota_gpio", "stock_model", "esphome_saved_words"}),
            # The RF, the Basic's firmware, button, relay and LED, with its
            # template's free pins.
            (kinds.SONOFF_RF, kinds.SONOFF_BASIC, {"tasmota_gpio"}),
            # The 4CH R3, on the Dual R2's firmware (PSF-B04-GL), wired as
            # Blakadder's 4CHR3 template, the 4CH Pros' pins, on Tasmota's Sonoff Basic module, as
            # it has no second chip; its ESPHome saving four relays' entities.
            (kinds.SONOFF_4CHR3, kinds.SONOFF_S20, {"tasmota_gpio", "stock_model", "esphome_saved_words"}),
            # The 4CH, the 4CH R3's in all but its name.
            (kinds.SONOFF_4CH, kinds.SONOFF_4CHR3, set()),
            # The iFan04, on a build of its own (PSF-BFB-GL), wired as Tasmota's
            # iFan04 templates on its iFan03 module, with its fan's speeds; its
            # ESPHome saving its light's entities, its fan's and its buzzer.
            (kinds.SONOFF_IFAN04, kinds.SONOFF_S20,
             {"tasmota_gpio", "stock_model", "tasmota_base", "fan_speeds", "esphome_saved_words"}),
            # The POW R2, on a build of its own (PSC-B67-GL), its flash laid out
            # for 4 MB, wired as Tasmota's Sonoff Pow R2 template: the S20's
            # button, relay and LED, and a meter; its ESPHome saving that's too.
            (kinds.SONOFF_POWR2, kinds.SONOFF_S20,
             {"tasmota_gpio", "stock_model", "layout", "has_meter", "esphome_saved_words"}),
            # The first POW, on a build of its own (PSC-B01-GL) that keeps the
            # earlier record at every version, wired as Tasmota's Sonoff Pow
            # template: the S20's button and relay, and a meter.
            (kinds.SONOFF_POW, kinds.SONOFF_S20,
             {"tasmota_gpio", "stock_model", "has_meter", "esphome_saved_words", "sonoff_from", "sonoff_keeps"}),
        )
        for kind, base, own in made_from:
            with self.subTest(kind.key):
                differ = [field.name for field in dataclasses.fields(kind)
                          if getattr(kind, field.name) != getattr(base, field.name)]
                # Another firmware keeps inching its own way (test_inching.py holds each kind to its own).
                own = own | {"inching", "interlock"} if "stock_model" in own else own
                self.assertLessEqual(set(differ), named | own, differ)
                self.assertTrue(kind.product_model_decides, "a device with no product model is none of them")

    def test_the_s55s_template_is_the_one_tasmota_publishes_for_it(self):
        # Blakadder's Sonoff S55 template, as Tasmota 16.0.0's TEMPLATES.md carries it:
        # GPIO4 free where the S20's leaves GPIO2.
        self.assertEqual(json.loads(kinds.SONOFF_S55R1.tasmota_template())["GPIO"],
                         [32, 1, 0, 1, 1, 0, 0, 0, 224, 320, 0, 0, 0, 0])

    def test_the_tx2cs_template_is_the_one_tasmota_publishes_for_it(self):
        # Blakadder's templates for the TX T0 to T3 EU two-gang, as Tasmota
        # 16.0.0's TEMPLATES.md carries them: Tasmota's Sonoff T1 2CH module's pins.
        self.assertEqual(json.loads(kinds.SONOFF_TX2C.tasmota_template())["GPIO"],
                         [32, 1, 1, 1, 0, 225, 33, 0, 224, 320, 0, 0, 0, 0])

    def test_the_tx3cs_template_is_the_one_tasmota_publishes_for_it(self):
        # Blakadder's templates for the TX T0 US, T3 EU and T3 US three-gang, as
        # Tasmota 16.0.0's TEMPLATES.md carries them, but for their module, its
        # Sonoff T1 3CH (30), which Tasmota treats otherwise only for an LED
        # that follows the relays: this one is Tasmota's Wi-Fi LED (576).
        template = json.loads(kinds.SONOFF_TX3C.tasmota_template())
        self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                         {"GPIO": [32, 1, 0, 1, 226, 225, 33, 34, 224, 576, 0, 0, 0, 0], "FLAG": 0,
                          "BASE": kinds.TASMOTA_BASIC})

    def test_the_4ch_pros_templates_are_the_ones_tasmota_publishes_for_them(self):
        # Blakadder's Sonoff 4CHPROR3 and Sonoff 4CH Pro (R2) templates, as
        # Tasmota 16.0.0's TEMPLATES.md carries them, whole but for their
        # names: on Tasmota's Sonoff 4CH Pro module.
        for kind in (kinds.SONOFF_4CHPROR3, kinds.SONOFF_4CHPROR2):
            with self.subTest(kind.key):
                template = json.loads(kind.tasmota_template())
                self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                                 {"GPIO": [32, 1, 1, 1, 226, 225, 33, 34, 224, 320, 35, 227, 0, 0],
                                  "FLAG": 0, "BASE": 23})
        self.assertEqual(kinds.TASMOTA_4CHPRO, 23)

    def test_the_4chs_templates_are_the_ones_tasmota_publishes_for_them(self):
        # Blakadder's Sonoff 4CHR3 and Sonoff 4CH (R2) templates, as Tasmota
        # 16.0.0's TEMPLATES.md carries them, but for their names and their
        # module, Tasmota's Sonoff 4CH (7), which Tasmota runs no code of its
        # own for.
        for kind in (kinds.SONOFF_4CHR3, kinds.SONOFF_4CH):
            with self.subTest(kind.key):
                template = json.loads(kind.tasmota_template())
                self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                                 {"GPIO": [32, 1, 1, 1, 226, 225, 33, 34, 224, 320, 35, 227, 0, 0], "FLAG": 0,
                                  "BASE": kinds.TASMOTA_BASIC})
                self.assertEqual(kind.tasmota_settings(), ())

    def test_the_esphome_of_several_relays_switches_each_from_its_own_button_line(self):
        # Button n's pin toggles relay n's as it is pressed, as its template has them.
        from tools.espressif.emulator.board import BUTTON1, RELAY1, TEMPLATE_GPIOS
        for kind, count in ((kinds.SONOFF_4CHPROR2, 4), (kinds.SONOFF_TX3C, 3), (kinds.SONOFF_4CHR3, 4),
                            (kinds.SONOFF_4CH, 4)):
            with self.subTest(kind.key):
                pins = dict(zip(kind.tasmota_gpio, TEMPLATE_GPIOS[kind.chip]))
                config = (ROOT / kind.folder / "esphome.yaml").read_text(encoding="utf-8")
                relays = dict(re.findall(
                    r'(?m)^  - id: (relay\w*)\n    platform: gpio\n    name: "[^"]*"\n    pin: GPIO(\d+)$', config))
                buttons = re.findall(r"(?s)number: GPIO(\d+)\n      mode: INPUT_PULLUP\n      inverted: true\n.*?"
                                     r"on_press:\n      - switch\.toggle: (\w+)\n", config)
                self.assertEqual({int(gpio): int(relays[relay]) for gpio, relay in buttons},
                                 {pins[BUTTON1 + n]: pins[RELAY1 + n] for n in range(count)})

    def test_the_minis_template_is_the_one_tasmota_publishes_for_it(self):
        # Blakadder's Sonoff Mini template, as Tasmota 16.0.0's TEMPLATES.md
        # carries it, whole but for its name.
        template = json.loads(kinds.SONOFF_MINI.tasmota_template())
        self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                         {"GPIO": [32, 0, 0, 0, 160, 0, 0, 0, 224, 320, 0, 0, 1, 0], "FLAG": 0, "BASE": 1})

    def test_the_rf_bridges_template_is_the_one_tasmota_publishes_for_it(self):
        # Tasmota 16.0.0's TEMPLATES.md's, whole but for its name: on its Sonoff
        # Bridge module, whose driver alone speaks to the radio chip.
        template = json.loads(kinds.SONOFF_RFBRIDGE433.tasmota_template())
        self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                         {"GPIO": [32, 3200, 1, 3232, 1, 1, 0, 0, 1, 320, 1, 0, 0, 0], "FLAG": 0, "BASE": 25})
        self.assertEqual(kinds.SONOFF_RFBRIDGE433.tasmota_settings(), ())

    def test_the_rf_bridges_esphome_is_on_its_templates_pins(self):
        from tools.espressif.emulator.board import BUTTON1, TEMPLATE_GPIOS
        kind = kinds.SONOFF_RFBRIDGE433
        pins = {code: gpio for gpio, code in zip(TEMPLATE_GPIOS[kind.chip], kind.tasmota_gpio)}
        # Tasmota's codes for the serial line to the chip, and an inverted LED.
        serial_tx, serial_rx, led = 3200, 3232, 320
        config = (ROOT / kind.folder / "esphome.yaml").read_text(encoding="utf-8")
        self.assertIn(f"\nuart:\n  tx_pin: GPIO{pins[serial_tx]}\n  rx_pin: GPIO{pins[serial_rx]}\n"
                      "  baud_rate: 19200\n", config)
        # Its log kept off that line.
        self.assertIn("\nlogger:\n  baud_rate: 0\n", config)
        self.assertIn(f"\nstatus_led:\n  pin:\n    number: GPIO{pins[led]}\n    inverted: true\n", config)
        self.assertRegex(config, rf'  - platform: gpio\n    name: "Button"\n    pin:\n      number: GPIO{pins[BUTTON1]}\n'
                                 r"      mode: INPUT_PULLUP\n      inverted: true\n")
        # The button the emulator's check presses (emulator_check.Device.learn).
        self.assertIn('  - platform: template\n    name: "Learn"\n    on_press:\n      - rf_bridge.learn\n', config)

    def test_the_l1s_template_is_the_one_tasmota_publishes_for_it(self):
        # Tasmota 16.0.0's TEMPLATES.md's, whole but for its name: on its Sonoff
        # L1 module, whose driver alone speaks to the chip that drives the strip.
        template = json.loads(kinds.SONOFF_L1.tasmota_template())
        self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                         {"GPIO": [0, 3200, 0, 3232, 0, 0, 0, 0, 0, 320, 0, 0, 0, 0], "FLAG": 0, "BASE": 70})
        self.assertEqual(kinds.SONOFF_L1.tasmota_settings(), ())

    def test_the_l1s_esphome_is_on_its_templates_pins(self):
        from tools.espressif.emulator.board import TEMPLATE_GPIOS
        kind = kinds.SONOFF_L1
        pins = {code: gpio for gpio, code in zip(TEMPLATE_GPIOS[kind.chip], kind.tasmota_gpio)}
        serial_tx, serial_rx, led = 3200, 3232, 320
        config = (ROOT / kind.folder / "esphome.yaml").read_text(encoding="utf-8")
        self.assertIn(f"\nuart:\n  id: led_chip\n  tx_pin: GPIO{pins[serial_tx]}\n  rx_pin: GPIO{pins[serial_rx]}\n"
                      "  baud_rate: 19200\n", config)
        # Its log kept off that line.
        self.assertIn("\nlogger:\n  baud_rate: 0\n", config)
        self.assertIn(f"\nstatus_led:\n  pin:\n    number: GPIO{pins[led]}\n    inverted: true\n", config)
        # The light the emulator's check switches (emulator_check.Device.switch_light).
        self.assertIn('\nlight:\n  - platform: rgb\n    id: strip\n    name: "Light"\n', config)

    def test_the_l1s_esphome_loses_no_change_to_what_its_chip_says(self):
        config = (ROOT / kinds.SONOFF_L1.folder / "esphome.yaml").read_text(encoding="utf-8")
        code = re.sub(r"(?m)^ *//.*\n", "", config[config.index("\ninterval:\n"):])
        # In this order: a line of the chip's is read; while a change is not
        # told yet, it sets nothing, and what the chip shows is not known; else
        # it sets the light, which is not told back; then, 280 ms after the last
        # line at the soonest, the light as it is by then is told.
        steps = ("id(led_chip).read_byte(&byte)",
                 "if (told != wanted()) {\n              told = 0;\n              continue;\n            }\n",
                 "call.perform();\n            told = wanted();\n",
                 "const uint32_t state = wanted();\n"
                 "          if (state == told || millis() < 2000 || millis() - told_at < 280) {\n"
                 "            return;\n          }\n          told = state;\n          told_at = millis();\n",
                 "id(led_chip).write_str(text);")
        for step in steps:
            self.assertEqual(code.count(step), 1, step)
        self.assertEqual(sorted(steps, key=code.index), list(steps))
        # The one place that writes to it, and with neither word that some
        # chips take no colour with, in a line that is not the music mode's.
        self.assertEqual(config.count("write_str("), 1)
        for word in ("sensitive", "speed"):
            self.assertNotIn(f'\\"{word}\\"', code)

    def test_only_a_kind_on_the_l1_module_has_a_light_a_chip_on_its_serial_line_drives(self):
        for kind in kinds.EVERY:
            with self.subTest(kind.key):
                self.assertEqual(kind.serial_light, kind.tasmota_base == kinds.TASMOTA_L1)

    def test_only_a_kind_on_the_bridge_module_has_a_radio_chip_on_its_serial_line(self):
        for kind in kinds.EVERY:
            with self.subTest(kind.key):
                self.assertEqual(kind.serial_radio, kind.tasmota_base == kinds.TASMOTA_BRIDGE)

    def test_the_minis_wall_switch_switches_its_relay_as_the_minir4s_does(self):
        # Each time it changes, as a rocker wants: Tasmota's own SwitchMode, no
        # push button's, and the same ESPHome but for its pin.
        self.assertEqual(kinds.SONOFF_MINI.tasmota_settings(), kinds.SONOFF_MINIR4.tasmota_settings())
        self.assertEqual(kinds.SONOFF_MINI.tasmota_settings(), ())
        switches = []
        for kind, pin in ((kinds.SONOFF_MINI, "GPIO4"), (kinds.SONOFF_MINIR4, "GPIO27")):
            config = (ROOT / kind.folder / "esphome.yaml").read_text(encoding="utf-8")
            switch = re.search(r"  - platform: gpio\n    id: wall_switch\n(?:    .*\n)+", config)
            self.assertIn(f"number: {pin}\n", switch[0], kind.key)
            switches.append(switch[0].replace(pin, "PIN"))
        self.assertEqual(*switches)

    def test_the_th_r2s_templates_are_the_one_tasmota_publishes_for_the_th(self):
        # Blakadder's Sonoff TH10/TH16 template, as Tasmota 16.0.0's
        # TEMPLATES.md carries it, but for its name and its module: Sonoff TH
        # (4) there, Sonoff Basic's own template under another name.
        for kind in (kinds.SONOFF_TH16R2, kinds.SONOFF_TH10R2):
            with self.subTest(kind.key):
                template = json.loads(kind.tasmota_template())
                self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                                 {"GPIO": [32, 1, 0, 1, 1, 0, 0, 0, 224, 320, 1, 0, 0, 0], "FLAG": 0,
                                  "BASE": kinds.TASMOTA_BASIC})

    def test_the_basics_template_is_the_one_tasmota_publishes_for_it(self):
        # Blakadder's Sonoff Basic template, as Tasmota 16.0.0's TEMPLATES.md
        # carries it, whole but for its name.
        template = json.loads(kinds.SONOFF_BASIC.tasmota_template())
        self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                         {"GPIO": [32, 1, 0, 1, 0, 0, 0, 0, 224, 320, 1, 0, 0, 0], "FLAG": 0, "BASE": 1})

    def test_the_rfs_template_is_the_one_tasmota_publishes_for_it(self):
        # The Sonoff RF template in Tasmota 16.0.0's TEMPLATES.md, but for its
        # name and its BASE, 2: Tasmota's Sonoff RF module is its Sonoff Basic
        # under another name.
        template = json.loads(kinds.SONOFF_RF.tasmota_template())
        self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                         {"GPIO": [32, 1, 1, 1, 1, 0, 0, 0, 224, 320, 1, 0, 0, 0], "FLAG": 0,
                          "BASE": kinds.TASMOTA_BASIC})

    def test_the_th16r2s_esphome_switches_the_relay_its_template_has(self):
        from tools.espressif.emulator.board import RELAY1, TEMPLATE_GPIOS
        kind = kinds.SONOFF_TH16R2
        relay = dict(zip(kind.tasmota_gpio, TEMPLATE_GPIOS[kind.chip]))[RELAY1]
        config = (ROOT / kind.folder / "esphome.yaml").read_text(encoding="utf-8")
        self.assertRegex(config, rf'(?m)^  - id: relay\n    platform: gpio\n    name: "Relay"\n    pin: GPIO{relay}$')

    def test_the_th_r2s_esphomes_differ_in_their_names_alone(self):
        # One board but for its relay's rating, so the TH10 R2's page sends its
        # reader to the TH16 R2's for a change to the config.
        def unnamed(kind):
            config = (ROOT / kind.folder / "esphome.yaml").read_text(encoding="utf-8")
            for name in (kind.name, kind.key, kind.short):
                self.assertIn(name, config)
                config = config.replace(name, "NAME")
            # Each is built when it changes, so its build's number and release are its own.
            return re.sub(r'(?m)^    version: ".*"$|(?<=esphome\.yaml)@.*$', "", config)

        self.assertEqual(unnamed(kinds.SONOFF_TH10R2), unnamed(kinds.SONOFF_TH16R2))

    def test_the_th16r2_reads_the_th_elites_sensor_and_leaves_tasmotas_to_its_owner(self):
        # Every TH reads one kind of sensor in ESPHome, and its Tasmota
        # template leaves the sensor's pin free (1), for the owner to say
        # which is plugged in.
        from tools.espressif.emulator.board import TEMPLATE_GPIOS
        for kind, pin in ((kinds.SONOFF_TH16R2, 14), (kinds.SONOFF_TH10R2, 14), (kinds.SONOFF_TH_ELITE, 25),
                          (kinds.SONOFF_TH_ELITE_16A, 25), (kinds.SONOFF_THR316, 25)):
            with self.subTest(kind.key):
                config = (ROOT / kind.folder / "esphome.yaml").read_text(encoding="utf-8")
                self.assertRegex(config, rf"  - platform: dht\n(?:    id: \w+\n)?    pin: GPIO{pin}\n    model: SI7021\n")
                self.assertEqual(dict(zip(TEMPLATE_GPIOS[kind.chip], kind.tasmota_gpio))[pin], 1)
                self.assertEqual(kind.sensors, ("temperature", "humidity"))

    def test_the_pow_r2s_template_is_the_one_tasmota_publishes_for_it(self):
        # The Sonoff Pow R2 template in Tasmota 16.0.0's TEMPLATES.md, but for
        # its name and its module, Tasmota's Sonoff Pow R2 (43), which Tasmota
        # runs no code of its own for: its meter's driver goes by the pin.
        template = json.loads(kinds.SONOFF_POWR2.tasmota_template())
        self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                         {"GPIO": [32, 3072, 0, 3104, 0, 0, 0, 0, 224, 320, 0, 0, 0, 0], "FLAG": 0,
                          "BASE": kinds.TASMOTA_BASIC})
        self.assertEqual(kinds.SONOFF_POWR2.tasmota_settings(), ())

    def test_the_pow_r2s_esphome_is_on_its_templates_pins(self):
        from tools.espressif.emulator.board import BUTTON1, CSE7766_RX, RELAY1, TEMPLATE_GPIOS
        kind = kinds.SONOFF_POWR2
        pins = {code: gpio for gpio, code in zip(TEMPLATE_GPIOS[kind.chip], kind.tasmota_gpio)}
        config = (ROOT / kind.folder / "esphome.yaml").read_text(encoding="utf-8")
        for text in (f"  - id: relay\n    platform: gpio\n    name: \"Relay\"\n    pin: GPIO{pins[RELAY1]}\n",
                     f"      number: GPIO{pins[BUTTON1]}\n      mode: INPUT_PULLUP\n      inverted: true\n",
                     f"status_led:\n  pin:\n    number: GPIO{pins[320]}\n    inverted: true\n",
                     # The meter's line, which nothing else is to print on or read.
                     f"\nuart:\n  rx_pin: GPIO{pins[CSE7766_RX]}\n  baud_rate: 4800\n  parity: EVEN\n",
                     "\nlogger:\n  baud_rate: 0\n"):
            with self.subTest(text):
                self.assertEqual(config.count(text), 1)

    def test_the_first_pows_template_is_the_one_tasmota_publishes_for_it(self):
        # The Sonoff Pow template in Tasmota 16.0.0's TEMPLATES.md, but for its
        # name and its module, Tasmota's Sonoff Pow (6): the meter's driver goes
        # by the pins, seen to on Sonoff Basic (devices/sonoff-pow/research.md).
        template = json.loads(kinds.SONOFF_POW.tasmota_template())
        self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                         {"GPIO": [32, 0, 0, 0, 0, 2592, 0, 0, 224, 2656, 2688, 288, 0, 0], "FLAG": 0,
                          "BASE": kinds.TASMOTA_BASIC})
        self.assertEqual(kinds.SONOFF_POW.tasmota_settings(), ())

    def test_the_first_pows_esphome_is_on_its_templates_pins(self):
        from tools.espressif.emulator.board import BUTTON1, RELAY1, TEMPLATE_GPIOS
        kind = kinds.SONOFF_POW
        pins = {code: gpio for gpio, code in zip(TEMPLATE_GPIOS[kind.chip], kind.tasmota_gpio)}
        # Tasmota's codes for its meter (NRG_SEL, NRG_CF1, HLW_CF), and Led1, lit when high.
        sel, cf1, cf, led = (pins[code] for code in (2592, 2656, 2688, 288))
        self.assertEqual((pins[BUTTON1], pins[RELAY1], sel, cf1, cf, led), (0, 12, 5, 13, 14, 15))
        config = (ROOT / kind.folder / "esphome.yaml").read_text(encoding="utf-8")
        for text in (f"  - id: relay\n    platform: gpio\n    name: \"Relay\"\n    pin: GPIO{pins[RELAY1]}\n",
                     f"      number: GPIO{pins[BUTTON1]}\n      mode: INPUT_PULLUP\n      inverted: true\n",
                     # Not inverted, neither: by the schematic, the board's own transistor inverts SEL.
                     f"\nstatus_led:\n  pin: GPIO{led}\n",
                     f"  - platform: hlw8012\n    id: meter\n    sel_pin: GPIO{sel}\n    cf_pin: GPIO{cf}\n    cf1_pin: GPIO{cf1}\n"):
            with self.subTest(text):
                self.assertEqual(config.count(text), 1)
        # What the meter drives is named nowhere else, so nothing here drives it.
        for pin in (cf, cf1):
            self.assertEqual(len(re.findall(rf"(?m)^[^#\n]*GPIO{pin}\b", config)), 1)

    def test_the_ifan02s_template_is_the_one_tasmota_publishes_for_it(self):
        # Blakadder's Sonoff iFan02 template, as Tasmota 16.0.0's TEMPLATES.md
        # carries it, whole but for its name: on Tasmota's iFan02 module.
        template = json.loads(kinds.SONOFF_IFAN02.tasmota_template())
        self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                         {"GPIO": [32, 1, 0, 1, 226, 225, 33, 34, 224, 320, 35, 227, 0, 0], "FLAG": 0, "BASE": 44})
        self.assertEqual(kinds.TASMOTA_IFAN02, 44)

    def test_the_ifan02s_tasmota_is_given_setoption1_alone(self):
        # Tasmota issue #8996, as Blakadder's page cites it.
        self.assertEqual(kinds.SONOFF_IFAN02.tasmota_settings(), ("SetOption1 1",))
        self.assertEqual([kind.key for kind in kinds.EVERY if kind.tasmota_options], [kinds.SONOFF_IFAN02.key])

    def test_the_ifan02s_speeds_are_tasmotas_and_its_esphomes(self):
        # Tasmota 16.0.0's kIFan02Speed: a bit for each of relays 2 to 4, by speed.
        tasmota = (0x00, 0x01, 0x03, 0x05)
        self.assertEqual(kinds.SONOFF_IFAN02.fan_speeds,
                         tuple(tuple(n + 2 for n in range(3) if bits >> n & 1) for bits in tasmota))
        config = (ROOT / kinds.SONOFF_IFAN02.folder / "esphome.yaml").read_text(encoding="utf-8")
        lines = re.search(r'(?m)^  - id: fan_lines\n    type: .*\n    initial_value: "\{(.*)\}"$', config).group(1)
        self.assertEqual(tuple(int(bits, 0) for bits in lines.split(", ")), tasmota)

    def test_the_ifan04s_template_is_the_one_tasmota_publishes_for_both_of_them(self):
        # The iFan04-L's and the iFan04-H's in Tasmota 16.0.0's TEMPLATES.md, the
        # same but for their names, on Tasmota's iFan03 module; and never
        # Option_A8 (5735), whose speed 2 is not Sonoff's.
        template = json.loads(kinds.SONOFF_IFAN04.tasmota_template())
        self.assertEqual({key: value for key, value in template.items() if key != "NAME"},
                         {"GPIO": [32, 3200, 0, 3232, 0, 0, 256, 512, 226, 320, 225, 227, 0, 0], "FLAG": 0, "BASE": 71})
        self.assertEqual(kinds.TASMOTA_IFAN03, 71)
        self.assertNotIn(5735, kinds.SONOFF_IFAN04.tasmota_gpio)
        self.assertEqual(kinds.SONOFF_IFAN04.tasmota_settings(), ())

    # How Sonoff's 3.5.0 and 3.6.1 switch an iFan04's fan, seen on its pins in
    # the emulator (devices/sonoff-ifan04/research.md): from one speed to
    # another, the relays on in turn, the last the speed's own.
    IFAN04_SWITCHES = {
        (0, 1): ((2, 3), (2,)), (0, 2): ((2, 3),), (0, 3): ((2, 3), (3, 4), (4,)),
        (1, 0): ((),), (1, 2): ((2, 3),), (1, 3): ((2, 4), (4,)),
        (2, 0): ((2,), ()), (2, 1): ((2,),), (2, 3): ((3, 4), (4,)),
        (3, 0): ((2, 4), (2,), ()), (3, 1): ((2, 4), (2,)), (3, 2): ((3, 4), (2, 3)),
    }

    def test_the_ifan04s_speeds_are_sonoffs_tasmotas_and_its_esphomes(self):
        # Tasmota 16.0.0's iFan03 module, struct IFAN's speed, its first four:
        # a bit for each of relays 2 to 4, by speed.
        tasmota = (0x00, 0x01, 0x03, 0x04)
        speeds = kinds.SONOFF_IFAN04.fan_speeds
        self.assertEqual(speeds, tuple(tuple(n + 2 for n in range(3) if bits >> n & 1) for bits in tasmota))
        self.assertEqual({to: seen[-1] for (_at, to), seen in self.IFAN04_SWITCHES.items()}, dict(enumerate(speeds)))
        config = (ROOT / kinds.SONOFF_IFAN04.folder / "esphome.yaml").read_text(encoding="utf-8")
        lines = re.search(r'(?m)^  - id: fan_lines\n    type: .*\n    initial_value: "\{(.*)\}"$', config).group(1)
        self.assertEqual(tuple(int(bits, 0) for bits in lines.split(", ")), tasmota)

    def test_the_ifan04s_esphome_switches_its_fan_as_sonoffs_firmware_does(self):
        # move_fan and step_fan, their own expressions read and run: which
        # relays are on in turn from each speed to each other.
        config = (ROOT / kinds.SONOFF_IFAN04.folder / "esphome.yaml").read_text(encoding="utf-8")
        table = [0b000, 0b001, 0b011, 0b100]
        start = int(re.search(r"- lambda: id\(write_fan_lines\)\.execute\(id\(fan_lines\)\[(\d)\]\);", config).group(1))
        self.assertIn(f'                  - globals.set:\n                      id: fan_at\n                      value: "{start}"\n', config)
        self.assertIn('to: !lambda "return id(fan_wanted) == 0 && id(fan_at) > 1 ? 1 : id(fan_wanted);"', config)
        self.assertIn('lambda: "return id(fan_at) == 3 || to == 3;"', config)
        self.assertIn("const int other = to == 3 ? id(fan_at) : to;\n"
                      "                id(write_fan_lines).execute(id(fan_lines)[3] | 1 << (other - 1));\n", config)
        self.assertIn("id(write_fan_lines).execute(id(fan_lines)[to]);\n          id(fan_at) = to;\n", config)

        def switched(at, wanted):
            seen = []
            while at != wanted:
                if at == 0:
                    seen.append(table[start])
                    at = start
                    continue
                to = 1 if wanted == 0 and at > 1 else wanted
                if 3 in (at, to):
                    seen.append(table[3] | 1 << ((at if to == 3 else to) - 1))
                seen.append(table[to])
                at = to
            return tuple(tuple(n + 2 for n in range(3) if bits >> n & 1) for bits in seen)
        self.assertEqual({way: switched(*way) for way in self.IFAN04_SWITCHES}, self.IFAN04_SWITCHES)
        # How long each lasts, as Sonoff's: from a stop 5 s, less where it is
        # set off again; before the last step to a stop, and with speed 3's
        # relay and a capacitor's on, 0.5 s.
        move, step = (re.search(rf"(?ms)^  - id: {script}\n(.*?)(?=^  - id: |^  # |\Z)", config).group(1)
                      for script in ("move_fan", "step_fan"))
        self.assertIn('lambda: "return id(fan_wanted) == 0;"\n                      timeout: 5s\n', move)
        self.assertRegex(move, r'id\(fan_at\) == 1 && id\(fan_wanted\) == 0;"\n +then:\n +- delay: 500ms\n')
        self.assertRegex(step, r"\| 1 << \(other - 1\)\);\n +- delay: 500ms\n")
        self.assertEqual(re.findall(r"(?:delay|timeout): (\S+)", move + step), ["5s", "500ms", "500ms"])
        # Each relay off before another is on, on its template's pin.
        writes = re.findall(r"if \((!?)\(?lines & (0b\d+)\)?\) id\(fan_line_(\d)\)\.turn_(on|off)\(\);", config)
        self.assertEqual([(int(n), way, bool(no), int(bits, 0)) for no, bits, n, way in writes],
                         [(n, way, way == "off", 1 << (n - 2)) for way in ("off", "on") for n in (2, 3, 4)])

    def test_an_update_leaves_the_ifan04s_fan_at_a_speeds_own_relays(self):
        # The update holds up the steps of move_fan until it ends: as it
        # begins the relays go to the speed wanted's, or where the fan starts
        # from a stop, to speed 2's, which it starts at.
        config = (ROOT / kinds.SONOFF_IFAN04.folder / "esphome.yaml").read_text(encoding="utf-8")
        self.assertIn("\nota:\n  - platform: esphome\n    on_begin:\n      - lambda: |-\n"
                      "          const int to = id(fan_at) == 0 && id(fan_wanted) != 0 ? 2 : id(fan_wanted);\n"
                      "          id(write_fan_lines).execute(id(fan_lines)[to]);\n", config)

    def test_the_ifan04s_esphome_reads_the_remote_as_sonoffs_firmware_does(self):
        # The second chip's 8 bytes for each press, and the 7 answered, as
        # Tasmota 16.0.0's driver has them and Sonoff's 3.6.1 was seen to
        # answer (devices/sonoff-ifan04/research.md).
        config = (ROOT / kinds.SONOFF_IFAN04.folder / "esphome.yaml").read_text(encoding="utf-8")
        remote = config[config.index("\nuart:\n"):]
        self.assertIn("    after:\n      bytes: 8\n", remote)
        self.assertIn("if (bytes.size() != 8 || bytes[0] != 0xAA || bytes[1] != 0x55 ||\n              "
                      "uint8_t(bytes[2] + bytes[3] + bytes[4] + bytes[5] + bytes[6]) != bytes[7]) {\n            return;\n",
                      remote)
        self.assertIn("const uint8_t what = bytes[3], which = bytes[6];\n", remote)
        beep, fan = "id(beep).execute({});", "id(ceiling_fan).{}.perform();"
        does = [(when, " ".join(what.split())) for when, what in re.findall(r"if \((what == [^)]*)\) \{\n(.*?)\n +\}", remote, re.DOTALL)]
        self.assertEqual(does, [
            ("what == 4 && which == 0", f"{fan.format('turn_off()')} {beep.format(100)}"),
            ("what == 4 && which <= 3", f"{fan.format('turn_on().set_speed(which)')} {beep.format(100)}"),
            ("what == 4 && which == 4", "id(relay).toggle();"),
            ("what == 6", "id(buzzer).toggle();"),
            ("what == 7", beep.format(200))])
        self.assertIn("const uint8_t answer[] = {0xAA, 0x55, 0x01, what, 0, 0, uint8_t(0x01 + what)};\n"
                      "          id(second_chip).write_array(answer, sizeof(answer));", remote)

    def test_the_ifan04s_esphome_beeps_as_it_was_last_set_to(self):
        # A template switch with no restore_mode is turned off as it is set up,
        # its action run: seen to leave the remote mute at a first start.
        config = (ROOT / kinds.SONOFF_IFAN04.folder / "esphome.yaml").read_text(encoding="utf-8")
        switch = re.search(r'  - id: buzzer\n    platform: template\n(?:    .*\n)+', config)[0]
        self.assertIn("    restore_mode: DISABLED\n", switch)
        self.assertIn("    lambda: return id(beeps);\n", switch)
        self.assertIn('  - id: beeps\n    type: bool\n    restore_value: true\n    initial_value: "true"\n', config)

    def test_the_ifan04s_esphome_is_on_its_templates_pins(self):
        from tools.espressif.emulator.board import BUTTON1, RELAY1, TEMPLATE_GPIOS
        kind = kinds.SONOFF_IFAN04
        pins = {code: gpio for gpio, code in zip(TEMPLATE_GPIOS[kind.chip], kind.tasmota_gpio)}
        # Tasmota's codes for a relay and a buzzer on while low, the serial line and an inverted LED.
        light, buzzer, serial_tx, serial_rx, led = 256, 512, 3200, 3232, 320
        config = (ROOT / kind.folder / "esphome.yaml").read_text(encoding="utf-8")
        for name, code in (("light_line", light), ("buzzer_line", buzzer)):
            self.assertIn(f"  - id: {name}\n    platform: gpio\n    pin:\n      number: GPIO{pins[code]}\n"
                          "      inverted: true\n", config)
        for n in (2, 3, 4):
            self.assertIn(f"  - id: fan_line_{n}\n    platform: gpio\n    pin: GPIO{pins[RELAY1 + n - 1]}\n", config)
        self.assertRegex(config, rf"  - platform: gpio\n    id: button\n    internal: true\n    pin:\n      number: GPIO{pins[BUTTON1]}\n"
                                 r"      mode: INPUT_PULLUP\n      inverted: true\n")
        self.assertIn(f"\nstatus_led:\n  pin:\n    number: GPIO{pins[led]}\n    inverted: true\n", config)
        # The second chip's line, at the speed Tasmota's module sets (SetSerial(9600)), and its log kept off it.
        self.assertIn(f"  tx_pin: GPIO{pins[serial_tx]}\n  rx_pin: GPIO{pins[serial_rx]}\n  baud_rate: 9600\n", config)
        self.assertIn("\nlogger:\n  baud_rate: 0\n", config)

    def ifan02_esphome(self) -> str:
        return (ROOT / kinds.SONOFF_IFAN02.folder / "esphome.yaml").read_text(encoding="utf-8")

    def ifan02_pins(self) -> tuple[dict[int, int], dict[int, int]]:
        """The iFan02's buttons and relays by number, each its GPIO, as its
        template has them."""
        from tools.espressif.emulator.board import BUTTON1, RELAY1, TEMPLATE_GPIOS
        pins = dict(zip(kinds.SONOFF_IFAN02.tasmota_gpio, TEMPLATE_GPIOS["esp8266"]))
        return ({n: pins[BUTTON1 + n - 1] for n in range(1, 5)}, {n: pins[RELAY1 + n - 1] for n in range(1, 5)})

    def test_the_ifan02s_esphome_drives_each_line_its_template_gives(self):
        # Line n is relay n's pin; the fan's lines, relays 2 to 4, bits 0 to 2
        # of fan_lines.
        config = self.ifan02_esphome()
        _, relays = self.ifan02_pins()
        outputs = dict(re.findall(r"(?m)^  - id: (\w+)\n    platform: gpio\n    pin: GPIO(\d+)$", config))
        self.assertEqual({name: int(gpio) for name, gpio in outputs.items()},
                         {"light_line": relays[1], **{f"fan_line_{n}": relays[n] for n in (2, 3, 4)}})
        written = re.findall(r"id\(fan_line_(\d)\)\.set_state\(on & (0b\d+)\);", config)
        self.assertEqual([(int(n), int(bits, 0)) for n, bits in written], [(n, 1 << (n - 2)) for n in (2, 3, 4)])

    def test_the_ifan02s_esphome_keys_toggle_the_line_tasmota_toggles(self):
        # Tasmota's iFan02 module: button n toggles relay n. In the config key
        # 1 toggles the light and each other key its fan line (fan_key's line,
        # bit n - 2), each pressed on its button's pin.
        config = self.ifan02_esphome()
        buttons, _ = self.ifan02_pins()
        section = re.search(r"(?ms)^binary_sensor:\n(.*?)(?=^\S|\Z)", config).group(1)
        keys = {}
        for item in re.split(r"(?m)^  - ", section)[1:]:
            gpio = int(re.search(r"number: GPIO(\d+)", item).group(1))
            line = re.search(r"(?m)^ +line: (\d+)$", item)
            keys[gpio] = 1 if "switch.toggle: relay\n" in item else int(line.group(1)) + 2
        self.assertEqual(keys, {gpio: n for n, gpio in buttons.items()})

    def test_the_ifan02s_esphome_fan_keys_give_the_speed_tasmota_reads(self):
        # fan_key's lambda, read and run: from each speed, each fan line
        # toggled, the fan takes the speed Tasmota's GetFanspeed reads from
        # relays 2 to 4 - none 0, relay 2 alone 1, relay 3 2, relay 4 3,
        # whatever relay 2 is - but for 3 and 4 both on, Tasmota's 4, which
        # is clamped to the fan's 3 speeds: the fan turned on at that speed,
        # or off at 0.
        config = self.ifan02_esphome()
        table = re.search(r'(?m)^    initial_value: "\{(0b.*)\}"$', config).group(1)
        table = [int(bits, 0) for bits in table.split(", ")]
        fan_key = re.search(r"const uint8_t lines = id\(fan_lines\)\[id\(ceiling_fan\)\.state \? "
                            r"id\(ceiling_fan\)\.speed : 0\] (\S) \(1 << line\);\n +const int speed = "
                            r"lines \? std::min\((.+), (\d+)\) : 0;\n"
                            r" +auto call = speed \? id\(ceiling_fan\)\.turn_on\(\) : id\(ceiling_fan\)\.turn_off\(\);\n"
                            r" +if \(speed\) \{\n +call\.set_speed\(speed\);\n +\}\n +call\.perform\(\);\n", config)
        self.assertIsNotNone(fan_key)
        toggle, speed_of, most = fan_key.group(1), fan_key.group(2), int(fan_key.group(3))
        tasmota = {0b000: 0, 0b001: 1, 0b010: 2, 0b011: 2, 0b100: 3, 0b101: 3, 0b110: 3, 0b111: 3}
        for speed, before in enumerate(table):
            for line in range(3):
                # The config's own C++ expressions, valid Python as they stand.
                lines = eval(f"{before} {toggle} (1 << {line})")
                taken = min(eval(speed_of, {"lines": lines}), most) if lines else 0
                with self.subTest(speed=speed, line=line):
                    self.assertEqual(taken, tasmota[before ^ (1 << line)])

    def test_the_product_model_decides_across_kinds(self):
        # Another kind's firmware name does not beat the product model's kind.
        self.assertIs(kinds.for_account("THR320D", "SN-BK7238-S61-01"), kinds.SONOFF_TH_ELITE)
        self.assertIs(kinds.for_account("POWR316D", "SN-ESP32C3-S60-01"), kinds.SONOFF_POW_ELITE)
        self.assertIs(kinds.for_account("S60TPG", "PSA-B01-GL", among=kinds.EVERY), S60)
        self.assertIs(kinds.for_account("S20", "SN-ESP32C3-S60-01", among=kinds.EVERY), kinds.SONOFF_S20)
        # A product no kind has, or none, leaves the firmware name to say.
        self.assertIs(kinds.for_account("OTHER", "SN-ESP32C3-S60-01"), S60)

    def test_a_product_a_kind_outside_the_search_names_is_not_found_by_its_firmware(self):
        # The S61's product is known, the S61 is not among these: a device of it
        # is nobody's, whatever its firmware calls itself.
        s61_product = kinds.SONOFF_S61.example_product_model
        self.assertIsNone(kinds.for_account(s61_product, kinds.SONOFF_S61.stock_model, among=(kinds.SONOFF_S60,)))
        for stock in (kinds.SONOFF_S61.stock_model, kinds.SONOFF_NSPANEL.stock_model):
            with self.subTest(stock):
                self.assertIsNone(kinds.for_account(s61_product, stock, among=(kinds.SONOFF_S20,
                                                                              kinds.SONOFF_NSPANEL)))
        self.assertIs(kinds.for_account(s61_product, "", among=kinds.EVERY), kinds.SONOFF_S61)
        # A kind outside ALL (the S20) is not one the tool converts.
        self.assertIsNone(kinds.for_account("S20", "PSA-B01-GL"))

    def test_a_sibling_sharing_a_kinds_firmware_name_is_not_taken_for_it(self):
        # Each kind's not_products, with the kind's own stock model: another device.
        siblings = {
            kinds.SONOFF_S60: ("S60ZBTPF", "S60TPG-M"),
        }
        for kind, products in siblings.items():
            self.assertEqual(sorted(p.pattern for p in kind.not_products), sorted(products), kind.key)
            for product in products:
                for among in (None, kinds.EVERY):
                    with self.subTest(kind=kind.key, product=product, among=among), \
                         mock.patch.object(kinds, "ALL", kinds.EVERY):
                        self.assertIsNone(kinds.for_account(product, kind.stock_model, among=among))
                        self.assertIsNone(kinds.for_account(product.lower(), kind.stock_model, among=among))
        # Seen only with the S61's firmware: that gives the S61.
        self.assertIs(kinds.for_account("S60TPG-M", kinds.SONOFF_S61.stock_model), kinds.SONOFF_S61)
        for kind in kinds.EVERY:
            for pattern in kind.not_products:
                self.assertFalse(any(other.product_of(pattern.pattern) for other in kinds.EVERY), kind.key)

    def test_the_lookup_takes_the_kinds_ready_at_the_time_of_the_call(self):
        with mock.patch.object(kinds, "ALL", kinds.EVERY):
            self.assertIs(kinds.for_account("S20", ""), kinds.SONOFF_S20)
        self.assertIsNone(kinds.for_account("S20", ""))

    def test_a_refusal_says_when_ewelink_gave_no_product_model_a_kind_needs(self):
        pow_model = kinds.SONOFF_POW_ELITE.stock_model
        self.assertEqual(kinds.refusal("the device", "", pow_model),
                         "the device has no product model from eWeLink, so the tool cannot tell which Sonoff it "
                         "is. Nothing was written")
        self.assertEqual(kinds.refusal("192.0.2.10", " ", pow_model), kinds.refusal("192.0.2.10", None, pow_model))
        self.assertEqual(kinds.refusal("the device", "POWR320D", pow_model),
                         f"the device is a {pow_model}, which this tool does not convert yet. Nothing was written")
        self.assertEqual(kinds.refusal("the device", "", "SN-ESP32-MINIR4M"),
                         "the device is a SN-ESP32-MINIR4M, which this tool does not convert yet. "
                         "Nothing was written")
        self.assertEqual(kinds.refusal("Device", None, ""),
                         "Device is a device of unknown model, which this tool does not convert yet. "
                         "Nothing was written")
        # A kind that needs no product model to be told apart: no product model is no reason.
        self.assertNotIn("product model", kinds.refusal("x", None, kinds.SONOFF_S60.stock_model))
        # The firmware name only the S20, not ready, has: a product model
        # would not make it convertible, so no product model is no reason.
        s20_name = kinds.SONOFF_S20.stock_model
        self.assertFalse(kinds.lacks_product_model("", s20_name))
        self.assertNotIn("product model", kinds.refusal("x", None, s20_name))
        with mock.patch.object(kinds, "ALL", kinds.EVERY):
            self.assertTrue(kinds.lacks_product_model("", s20_name))

    def test_a_product_any_kind_excludes_gets_no_kind_by_the_shared_firmware_name(self):
        first = dataclasses.replace(kinds.SONOFF_S60, key="made-up-a", stock_model="MADE-UP-01",
                                    product=re.compile(r"MADEUPA"), not_products=(re.compile(r"MADEUPZ"),))
        second = dataclasses.replace(first, key="made-up-b", product=re.compile(r"MADEUPB"), not_products=())
        with mock.patch.object(kinds, "EVERY", (first, second)), mock.patch.object(kinds, "ALL", (first, second)):
            self.assertIs(kinds.for_account("MADEUPX", "MADE-UP-01"), first)
            self.assertIsNone(kinds.for_account("MADEUPZ", "MADE-UP-01"))
            self.assertIs(kinds.for_account("MADEUPB", "MADE-UP-01"), second)

    def test_a_kind_never_finds_a_product_it_lists_as_another_device(self):
        # A pattern that would fully match the other device's product too.
        broad = dataclasses.replace(kinds.SONOFF_NSPANEL, product=re.compile(r"NSPANEL(-[A-Z]+)?"),
                                    not_products=(re.compile(r"NSPANEL-PRO"),))
        with mock.patch.object(kinds, "EVERY", (broad,)), mock.patch.object(kinds, "ALL", (broad,)):
            self.assertIs(kinds.for_account("NSPANEL-EU", ""), broad)
            self.assertIsNone(kinds.for_account("NSPANEL-PRO", ""))
            self.assertIsNone(kinds.for_account("nspanel-pro", broad.stock_model))

    def test_no_product_model_is_named_by_two_kinds(self):
        samples = {kind.example_product_model for kind in kinds.EVERY if kind.example_product_model}
        samples |= set(re.findall(r'"([A-Z0-9][A-Z0-9 -]{3,})"', Path(__file__).read_text(encoding="utf-8")))
        samples |= {"S60TPG", "S60TPF", "NSPANEL-EU", "NSPANEL-US", "DUALR3LITE", "M5-1C-86", "M5-2C", "M5-3C-86"}
        for product in sorted(samples):
            with self.subTest(product):
                self.assertLessEqual(len([kind for kind in kinds.EVERY if kind.product_of(product)]), 1)

    def test_each_template_has_a_pin_for_each_of_its_chips(self):
        counts = {"esp32": 36, "esp32c3": 22}
        for kind in kinds.ALL:
            if kind.family == "espressif":
                self.assertEqual(len(kind.tasmota_gpio), counts[kind.chip], kind.key)

    def test_a_stock_firmware_by_what_it_calls_itself(self):
        self.assertIs(kinds.for_account("", "SN-ESP32C3-S60-01"), S60)
        self.assertIsNone(kinds.for_account("", "SN-ESP32-MINIR4M"))
        self.assertIsNone(kinds.for_account("", None))

    def test_a_converted_tasmota_by_its_template(self):
        self.assertIs(kinds.for_tasmota("Sonoff-S60"), S60)
        self.assertIs(kinds.for_tasmota(" sonoff-s60 "), S60)
        # As earlier releases named it.
        self.assertIs(kinds.for_tasmota("Sonoff S60TPG"), S60)
        self.assertIs(kinds.for_tasmota("Sonoff S60"), S60)
        self.assertIsNone(kinds.for_tasmota("Generic"))
        self.assertIsNone(kinds.for_tasmota(None))

    def test_a_tasmota_template_only_naming_the_kind_in_passing_is_not_its(self):
        # A name holding S60 is not enough: another device's, or the user's own.
        for name in ("Sonoff S600", "Sonoff S60ZBTPF", "Sonoff-S60 v2", "My S60 lamp", "Sonoff-S61"):
            with self.subTest(name=name):
                self.assertIsNone(kinds.for_tasmota(name))

    def test_by_its_key(self):
        self.assertIs(kinds.by_key("sonoff-s60"), S60)
        self.assertIsNone(kinds.by_key("sonoff-minir4m"))
        self.assertIsNone(kinds.by_key(None))


class NamesTests(unittest.TestCase):
    def test_every_firmware_says_what_device_it_is_alike(self):
        # One for every model of the kind: one image serves them all.
        self.assertEqual((S60.display_name, kinds.SONOFF_S61.display_name), ("Sonoff-S60", "Sonoff-S61"))
        self.assertEqual(json.loads(S60.tasmota_template())["NAME"], "Sonoff-S60")

    def test_each_kinds_esphome_is_built_as_the_project_its_updates_look_for(self):
        from tools.autoflash.runs import ROOT
        for kind in kinds.ALL:
            config = (ROOT / "devices" / kind.key / "esphome.yaml").read_text(encoding="utf-8")
            self.assertRegex(config, rf"(?m)^  project:\n    name: {re.escape(kind.esphome_project)}\n", kind.key)

    def test_its_esphome_is_known_by_the_name_images_before_2_4_0_had_too(self):
        self.assertEqual(S60.esphome_project, "liberator.sonoff-s60")
        self.assertEqual(S60.esphome_projects, ("liberator.sonoff-s60", "adamsthws.sonoff-s60"))

    def test_an_esphome_is_known_by_its_comment_whatever_its_name(self):
        S61 = kinds.SONOFF_S61
        self.assertIs(kinds.for_esphome("esphome abcdef", "Sonoff-S61"), S61)
        self.assertIs(kinds.for_esphome("Kitchen", "Sonoff-S60"), S60)   # renamed
        self.assertIsNone(kinds.for_esphome("esphome abcdef", ""))
        self.assertIsNone(kinds.for_esphome(None, None))

    def test_an_s60_esphome_from_before_the_comment_is_known_by_its_friendly_name(self):
        # Released S60 images (1.4.0 and before) gave no comment.
        for title in ("Sonoff S60", "sonoff s60 abcdef"):
            self.assertIs(kinds.for_esphome(title, ""), S60, title)
        self.assertIsNone(kinds.for_esphome("Sonoff S61 abcdef", ""))   # never released so
        self.assertIsNone(kinds.for_esphome("Sonoff S60 kitchen", ""))

    def test_an_openbeken_is_asked_on_our_chips_alone(self):
        self.assertEqual(kinds.on_chip("BK7238"), (kinds.SONOFF_S61, kinds.SONOFF_BASIC_1GS, kinds.SONOFF_WS01))
        self.assertEqual(kinds.on_chip("BK7231N"), ())
        self.assertEqual(kinds.on_chip(None), ())

    def test_each_kinds_firmware_says_what_the_tool_looks_for(self):
        # What each firmware says it is, in the device's own files, against what
        # the tool tells the kind by: a kind added with one of them missed is
        # never recognised once converted.
        for kind in kinds.ALL:
            with self.subTest(kind=kind.key):
                config = (ROOT / "devices" / kind.key / "esphome.yaml").read_text(encoding="utf-8")
                self.assertRegex(config, rf"(?m)^  comment: {re.escape(kind.display_name)}$")
                self.assertIs(kinds.for_esphome("esphome abcdef", kind.display_name), kind)
                if kind.family != "beken":
                    continue
                # Its OpenBeken answers AutoflashKind by its table for the driver.
                tables = list((ROOT / "devices" / kind.key).glob("drv_autoflash_*.c"))
                self.assertEqual(len(tables), 1, tables)
                table = tables[0].read_text(encoding="utf-8")
                self.assertIn(f'.kind = "{kind.key}",', table)
                self.assertIn(f'.stock_model = "{kind.stock_model}",', table)
                self.assertIn(kind, kinds.on_chip(kind.chip.upper()))

    def test_before_the_device_is_known_every_kind_is_named(self):
        self.assertIn("Sonoff S60, Sonoff S61", kinds.names())
        self.assertRegex(kinds.names("short"), r"^S60, S61.* or \S+$")
        self.assertLessEqual({"sonoff", "s60", "s61"}, kinds.name_words())

    def test_every_kind_is_named_once_the_last_after_or(self):
        named = kinds.names().split(", ")
        named[-1:] = named[-1].split(" or ")
        self.assertEqual(named, [kind.name for kind in kinds.ALL])


class RunTests(unittest.TestCase):
    def state(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        return RunState.open(Path(directory.name))

    def test_a_run_converts_the_kind_it_recorded(self):
        state = self.state()
        state.set_input("device_kind", "sonoff-s60")
        self.assertIs(kinds.of_run(state), S60)

    def test_one_that_recorded_none_is_of_no_kind_never_the_first_the_tool_knows(self):
        # The S60 once stood in for an unknown kind: a device part way with no
        # record, or given by its address, could have been sent the S60's
        # firmware. A run begun by 1.x, the S60's alone, says so itself
        # (routes.settle_route).
        state = self.state()
        self.assertIsNone(kinds.recorded(state))
        with self.assertRaisesRegex(kinds.UnknownKind, "could not tell which device.*nothing was written"):
            kinds.of_run(state)

    def test_a_kind_read_in_full_is_one_a_run_may_record_and_one_turned_down_is_not(self):
        # An ESP8266 device's readout goes by the conversion's own steps.
        state = self.state()
        state.set_input("device_kind", kinds.SONOFF_S20.key)
        for status, found in ((kinds.Status.READOUT_WANTED, kinds.SONOFF_S20), (kinds.Status.NOT_SUPPORTED, None)):
            with self.subTest(status), mock.patch.dict(kinds.STATUSES, {kinds.SONOFF_S20.key: status}):
                self.assertIs(kinds.recorded(state), found)


class ConversionTests(unittest.TestCase):
    def test_only_the_s60s_meter_is_calibrated_as_the_s60s(self):
        self.assertEqual([kind for kind in kinds.EVERY if kind.calibrated_as_s60], [S60])


class LayoutTests(unittest.TestCase):
    def test_a_dual_r3_is_laid_out_as_a_real_ones_boot_log_shows(self):
        self.assertEqual(kinds.SONOFF_DUALR3.layout, "sonoff-th-elite")

    def test_each_beken_kind_is_on_a_beken_table(self):
        from tools.beken import layouts as beken_layouts
        for kind in kinds.EVERY:
            if kind.family == "beken":
                with self.subTest(kind=kind.key):
                    self.assertEqual(beken_layouts.of(kind.layout).key, kind.layout)


class BasicR4Tests(unittest.TestCase):
    """Its pins as published: Blakadder's template, which ESPHome's device page
    and digiblur's agree with but for the LED's polarity."""
    KIND = kinds.SONOFF_BASICR4

    def config(self):
        return (ROOT / self.KIND.folder / "esphome.yaml").read_text(encoding="utf-8")

    def test_its_template_is_blakadders(self):
        relay, led_link, button = 224, 544, 32
        gpio = dict(enumerate(self.KIND.tasmota_gpio))
        self.assertEqual({pin: use for pin, use in gpio.items() if use}, {4: relay, 6: led_link, 9: button})

    def test_its_esphome_has_the_same_pins(self):
        config = self.config()
        self.assertRegex(config, r"(?m)^  - id: relay\n    platform: gpio\n    name: \"Relay\"\n    pin: GPIO4\n")
        self.assertRegex(config, r"(?m)^status_led:\n  pin:\n    number: GPIO6\n    inverted: false\n")
        self.assertRegex(config, r"(?m)^    pin:\n      number: GPIO9\n      mode: INPUT_PULLUP\n      inverted: true\n")

    def test_nothing_drives_its_zero_cross_input(self):
        # GPIO5 is driven by the board, for Sonoff's Magic Switch: neither firmware sets it.
        self.assertEqual(self.KIND.tasmota_gpio[5], 0)
        code = "\n".join(line.split("#", 1)[0] for line in self.config().splitlines())
        self.assertNotRegex(code, r"GPIO_?(NUM_)?0?5\b")


class M5Tests(unittest.TestCase):
    """Each M5's template wires what its ESPHome does: a button, a relay for
    each gang, and the status LED - and nothing else."""

    def test_its_template_has_the_pins_its_esphome_has(self):
        from tools.espressif.emulator.board import TEMPLATE_GPIOS
        button, relay, led_link_inverted = 32, 224, 576
        for kind in (kinds.SONOFF_M5_1C, kinds.SONOFF_M5_2C, kinds.SONOFF_M5_3C):
            with self.subTest(kind=kind.key):
                config = (ROOT / kind.folder / "esphome.yaml").read_text(encoding="utf-8")
                expected = {int(gpio): relay + int(n or 1) - 1 for n, gpio in re.findall(
                    r"(?m)^  - id: relay(?:_(\d))?\n    platform: gpio\n    name: .*\n    pin: GPIO(\d+)\n", config)}
                expected |= {int(gpio): button + int(n) - 1 for n, gpio in re.findall(
                    r"(?m)^    id: button_(\d)\n    internal: true\n    pin:\n      number: GPIO(\d+)\n", config)}
                led = re.search(r"(?m)^status_led:\n  pin:\n    number: GPIO(\d+)\n    inverted: true\n", config)
                expected[int(led.group(1))] = led_link_inverted
                gang = int(kind.key[-2])
                self.assertEqual(len(expected), 2 * gang + 1)
                gpio = dict(zip(TEMPLATE_GPIOS[kind.chip], kind.tasmota_gpio))
                self.assertEqual({pin: use for pin, use in gpio.items() if use}, expected)

    def test_the_bare_model_names_match_too_each_its_own_kind_only(self):
        # A readout arrives with M5-2C, as the account gives it, not M5-2C-120.
        every = {gang: getattr(kinds, f"SONOFF_M5_{gang}C") for gang in (1, 2, 3)}
        for gang, kind in every.items():
            for product in (f"M5-{gang}C", f"M5-{gang}C-86", f"m5-{gang}c-120"):
                with self.subTest(product):
                    self.assertIs(kinds.for_account(product, "ESP32D0-MSW-T5", among=kinds.EVERY), kind)
            self.assertFalse(kind.ready)
            self.assertIsNone(kinds.for_account(f"M5-{gang}C", ""))
        self.assertIsNone(kinds.for_account("M5-4C", "", among=kinds.EVERY))
        self.assertIsNone(kinds.for_account("M5-2C-86W", "", among=kinds.EVERY))


class SiblingTests(unittest.TestCase):
    """Two devices on one Sonoff firmware, wired differently: eWeLink's product
    model alone tells them apart, and each is wired as its own."""
    # Each pair: the kind the tool converts, then the one it reads out only.
    PAIRS = ((kinds.SONOFF_POW_ELITE, kinds.SONOFF_POW_ELITE_20A), (kinds.SONOFF_POW_ELITE, kinds.SONOFF_POWR316),
             (kinds.SONOFF_TH_ELITE, kinds.SONOFF_TH_ELITE_16A), (kinds.SONOFF_TH_ELITE, kinds.SONOFF_THR316),
             (kinds.SONOFF_WS01, kinds.SONOFF_WS01_TYPE_E))

    def test_each_is_found_by_its_own_product_model_never_its_siblings(self):
        for converted, sibling in self.PAIRS:
            with self.subTest(sibling=sibling.key):
                self.assertEqual((converted.stock_model, converted.wrapper_model),
                                 (sibling.stock_model, sibling.wrapper_model))
                self.assertTrue(converted.product_model_decides and sibling.product_model_decides)
                self.assertIs(kinds.for_account(converted.only_product, converted.stock_model), converted)
                self.assertIsNone(kinds.for_account(sibling.only_product, sibling.stock_model))
                self.assertIs(kinds.for_account(sibling.only_product, sibling.stock_model, among=kinds.EVERY),
                              sibling)
                self.assertIsNone(kinds.for_account("", sibling.stock_model, among=kinds.EVERY))
                with mock.patch.object(kinds, "ALL", kinds.EVERY):   # the emulator's AUTOFLASH_NOT_READY_YET
                    self.assertIs(kinds.for_account(sibling.only_product, sibling.stock_model), sibling)
                    self.assertIs(kinds.for_account(converted.only_product, converted.stock_model), converted)
                    self.assertIsNone(kinds.for_account("", sibling.stock_model))

    def test_the_one_read_out_only_is_turned_down_for_a_conversion_and_read_in_full(self):
        for _, sibling in self.PAIRS:
            with self.subTest(sibling=sibling.key):
                self.assertIs(sibling.status, kinds.Status.READOUT_WANTED)
                self.assertFalse(sibling.status.converts)
                self.assertTrue(sibling.status.reads_out)
                self.assertIn(sibling, kinds.NOT_READY_YET)
                self.assertEqual(kinds.refusal("the device", sibling.only_product, sibling.stock_model),
                                 f"the device is a {sibling.stock_model}, which this tool does not convert yet. "
                                 "Nothing was written")

    def test_the_orb_sockets_type_e_is_the_type_f_but_for_what_names_it(self):
        type_f, type_e = vars(kinds.SONOFF_WS01), vars(kinds.SONOFF_WS01_TYPE_E)
        self.assertEqual({field for field in type_f if type_f[field] != type_e[field]},
                         {"key", "name", "short", "product", "example_product_model"})

    def test_the_orb_sockets_type_e_has_no_firmware_to_install(self):
        # Taken for a kind the tool converts, as the emulator can ask, a run
        # stops before the first write (B2), as nothing is published for it.
        from tools.autoflash.routes.beken import images
        for firmware in ("openbeken", "esphome"):
            with self.subTest(firmware), self.assertRaisesRegex(Abort, f"no {firmware} image is published"):
                images.pin(kinds.SONOFF_WS01_TYPE_E, firmware)

    def test_the_pow_elite_20a_has_its_latching_pair_and_no_plain_relay(self):
        from tools.espressif.emulator.board import TEMPLATE_GPIOS
        relay1, latching_off, latching_on = 224, 9312, 9313   # Tasmota pulses Relay_b2 for on
        pins = dict(zip(TEMPLATE_GPIOS["esp32"], kinds.SONOFF_POW_ELITE_20A.tasmota_gpio))
        self.assertEqual((pins[2], pins[4], pins[13]), (latching_on, latching_off, 0))
        self.assertNotIn(relay1, pins.values())
        sixteen = dict(zip(TEMPLATE_GPIOS["esp32"], kinds.SONOFF_POW_ELITE.tasmota_gpio))
        self.assertEqual((sixteen[2], sixteen[4], sixteen[13]), (0, 0, relay1))
        # The rest of the wiring is the 16A's.
        self.assertEqual({pin: use for pin, use in pins.items() if pin not in (2, 4, 13)},
                         {pin: use for pin, use in sixteen.items() if pin not in (2, 4, 13)})

    def test_the_powr316_is_the_16a_without_its_display(self):
        from tools.espressif.emulator.board import TEMPLATE_GPIOS
        relay1, display = 224, {9280, 9184, 9248, 9216}   # TM1621's CS, data, read and write
        pins = dict(zip(TEMPLATE_GPIOS["esp32"], kinds.SONOFF_POWR316.tasmota_gpio))
        sixteen = dict(zip(TEMPLATE_GPIOS["esp32"], kinds.SONOFF_POW_ELITE.tasmota_gpio))
        self.assertEqual(pins[13], relay1)
        self.assertEqual({pin for pin, use in sixteen.items() if use in display}, {14, 25, 26, 27})
        self.assertEqual(pins, {pin: 0 if use in display else use for pin, use in sixteen.items()})

    def test_the_powr316s_esphome_has_its_pins_and_no_display(self):
        config = (ROOT / kinds.SONOFF_POWR316.folder / "esphome.yaml").read_text(encoding="utf-8")
        self.assertRegex(config, r"(?m)^  - id: relay\n    platform: gpio\n    name: \"Relay\"\n    pin: GPIO13\n")
        self.assertRegex(config, r"(?m)^uart:\n  rx_pin: GPIO16\n")
        code = "\n".join(line.split("#", 1)[0] for line in config.splitlines())
        self.assertNotIn("tm1621", code)
        self.assertNotRegex(code, r"GPIO_?(NUM_)?(14|25|26|27)\b")

    def test_the_pow_elite_20as_esphome_pulses_the_pair_as_its_template_has_it(self):
        config = (ROOT / kinds.SONOFF_POW_ELITE_20A.folder / "esphome.yaml").read_text(encoding="utf-8")
        self.assertRegex(config, r"(?m)^  latching_relay: .*vars: \{relay: relay, on_pin: GPIO2, off_pin: GPIO4\}\}$")
        code = "\n".join(line.split("#", 1)[0] for line in config.splitlines())
        self.assertNotRegex(code, r"GPIO_?(NUM_)?13\b")


    def test_the_th_elite_16a_has_a_plain_relay_where_the_20a_has_its_latching_pair(self):
        from tools.espressif.emulator.board import TEMPLATE_GPIOS
        relay1, dry_contact_16a, dry_contact_20a, latching_off, latching_on = 224, 225, 226, 9312, 9313
        pins = dict(zip(TEMPLATE_GPIOS["esp32"], kinds.SONOFF_TH_ELITE_16A.tasmota_gpio))
        twenty = dict(zip(TEMPLATE_GPIOS["esp32"], kinds.SONOFF_TH_ELITE.tasmota_gpio))
        self.assertEqual((pins[21], pins[19], pins[22], pins[4]), (relay1, 0, 0, dry_contact_16a))
        self.assertEqual((twenty[21], twenty[19], twenty[22], twenty[4]), (0, latching_off, latching_on,
                                                                           dry_contact_20a))
        # The rest of the wiring is the 20A's.
        self.assertEqual({pin: use for pin, use in pins.items() if pin not in (4, 19, 21, 22)},
                         {pin: use for pin, use in twenty.items() if pin not in (4, 19, 21, 22)})

    def test_the_th_elites_esphome_drives_each_ones_relay_as_sonoffs_firmware_does(self):
        # Sonoff's firmware pulses GPIO22 for on and GPIO19 for off, and sets
        # GPIO21 to the relay's state (devices/sonoff-th-elite/README.md).
        twenty = (ROOT / kinds.SONOFF_TH_ELITE.folder / "esphome.yaml").read_text(encoding="utf-8")
        self.assertRegex(twenty, r"(?m)^  latching_relay: .*vars: \{relay: relay, on_pin: GPIO22, off_pin: GPIO19\}\}$")
        sixteen = (ROOT / kinds.SONOFF_TH_ELITE_16A.folder / "esphome.yaml").read_text(encoding="utf-8")
        self.assertRegex(sixteen, r"(?m)^  - id: relay\n    platform: gpio\n    name: \"Relay\"\n    pin: GPIO21\n")
        code = "\n".join(line.split("#", 1)[0] for line in sixteen.splitlines())
        self.assertNotRegex(code, r"GPIO_?(NUM_)?(19|22)\b")

    def test_the_th_origin_16a_is_its_kind_by_its_product_model_alone(self):
        # Its firmware calls itself what the TH Elites' does: only its product
        # model says it is a TH Origin 16A.
        kind, stock = kinds.SONOFF_THR316, "SN-ESP32D0-THR3-01"
        for product in ("THR316", "thr316"):
            for model in (stock, ""):
                with self.subTest(product=product, model=model):
                    self.assertIs(kinds.for_account(product, model, among=kinds.EVERY), kind)
        # The TH Origin 20A, whose relay is wired otherwise, the first TH16 and
        # TH10, and its name written otherwise, cut short or run on.
        for other in ("THR320", "TH16", "TH10", "THR316X", "THR31", "THR-316", "TH-R316", "XTHR316", "THR316DX", ""):
            with self.subTest(other):
                self.assertIsNone(kinds.for_account(other, stock, among=kinds.EVERY))
                self.assertIsNone(kinds.for_account(other, "", among=kinds.EVERY))
        # The TH Elites and the TH R2s stay their own, and no firmware's name
        # makes one the other.
        for product, own in (("THR316D", kinds.SONOFF_TH_ELITE_16A), ("THR320D", kinds.SONOFF_TH_ELITE),
                             ("TH16R2", kinds.SONOFF_TH16R2), ("TH10R2", kinds.SONOFF_TH10R2)):
            with self.subTest(product):
                self.assertIs(kinds.for_account(product, stock, among=kinds.EVERY), own)
                self.assertIs(kinds.for_account("THR316", own.stock_model, among=kinds.EVERY), kind)
                self.assertFalse(kind.names_its_tasmota(f"Sonoff-{product}"))
                self.assertFalse(own.names_its_tasmota("Sonoff-THR316"))
        self.assertTrue(kind.names_its_tasmota("Sonoff-THR316"))

    def test_the_th_origin_16a_is_the_elite_16a_without_its_display_and_its_contact(self):
        from tools.espressif.emulator.board import TEMPLATE_GPIOS
        contact, display = 225, {9280, 9184, 9248, 9216}   # relay 2; TM1621's data, CS, read and write
        origin, elite = kinds.SONOFF_THR316, kinds.SONOFF_TH_ELITE_16A
        # Blakadder's Sonoff TH Origin 16A template, as Tasmota 16.0.0's TEMPLATES.md carries it.
        self.assertEqual(list(origin.tasmota_gpio), [32, 0, 0, 0, 0, 0, 0, 0, 0, 321, 0, 576, 320, 0, 0, 0, 0, 224, 0, 0,
                                                     0, 1, 0, 3840, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
        self.assertEqual(list(origin.tasmota_gpio), [0 if use in {contact, *display} else use for use in elite.tasmota_gpio])
        self.assertTrue(elite.contact_follows)
        self.assertFalse(origin.contact_follows)
        pins = dict(zip(TEMPLATE_GPIOS["esp32"], origin.tasmota_gpio))
        self.assertEqual(pins[21], 224)
        # Its ESPHome too: the same relay, and none of the pins it has nothing on.
        config = (ROOT / origin.folder / "esphome.yaml").read_text(encoding="utf-8")
        self.assertRegex(config, r"(?m)^  - id: relay\n    platform: gpio\n    name: \"Relay\"\n    pin: GPIO21\n")
        code = "\n".join(line.split("#", 1)[0] for line in config.splitlines())
        self.assertNotRegex(code, r"tm1621|dry-contact|GPIO_?(NUM_)?(4|5|17|18|19|22|23)\b")


class NotReadyYetTests(unittest.TestCase):
    def test_the_tool_turns_them_down_as_any_device_it_does_not_know(self):
        for kind in kinds.NOT_READY_YET:
            self.assertNotIn(kind, kinds.ALL)
            self.assertIsNone(kinds.by_key(kind.key))
            self.assertIsNone(kinds.for_account(kind.example_product_model, kind.stock_model))

    def test_an_installer_published_for_its_chip_does_not_make_one_converted(self):
        # Only its status (devices/status.json) does: the S20's installer is
        # published for its readout while its conversion is not offered.
        from tools.espressif import chips
        self.assertIn("bridge", chips.ESP8266.pins)
        self.assertFalse(kinds.SONOFF_S20.status.converts)
        self.assertIn(kinds.SONOFF_S20, kinds.NOT_READY_YET)
        self.assertIsNone(kinds.for_account(kinds.SONOFF_S20.example_product_model, kinds.SONOFF_S20.stock_model))

    def test_the_tooling_that_works_on_them_still_finds_them(self):
        for kind in kinds.NOT_READY_YET:
            self.assertIs(kinds.find(kind.key), kind)
            self.assertEqual((ROOT / kind.folder / "esphome.yaml").is_file(), kind.key not in NO_ESPHOME_YET, kind.key)
            self.assertFalse(kind.ready)

    def test_the_emulator_can_ask_for_them(self):
        code = "from tools.autoflash import kinds; print(kinds.for_account('M5-3C-120', '').key)"
        done = subprocess.run([sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True,
                              env={**os.environ, "AUTOFLASH_NOT_READY_YET": "1"}, check=True)
        self.assertEqual(done.stdout.strip(), "sonoff-m5-3c")


class MeterTests(unittest.TestCase):
    def test_a_kind_has_a_meter_exactly_where_its_esphome_reads_one(self):
        # The report's Meter calibration line is only for a device with one.
        import re
        from pathlib import Path
        root = Path(__file__).resolve().parents[2]
        chip = re.compile(r"platform: *(cse7766|cse7761|bl0942|bl0937|bl0940|hlw8012|hlw8032|ade7953)")
        for kind in kinds.READY + kinds.NOT_READY_YET:
            config = root / "devices" / kind.key / "esphome.yaml"
            if config.exists():
                self.assertEqual(kind.has_meter, bool(chip.search(config.read_text(encoding="utf-8"))), kind.key)

    def test_a_bl0937s_sel_is_inverted_for_esphome(self):
        # hlw8012 drives SEL high for the current, as an HLW8012 takes it; a BL0937
        # measures the voltage with SEL high (ESPHome's hlw8012 page, Tasmota's
        # driver, OpenBeken's S61 template). Not inverted, each reads the other.
        import re
        from pathlib import Path
        root = Path(__file__).resolve().parents[2]
        for config in sorted(root.glob("devices/*/esphome.yaml")):
            text = config.read_text(encoding="utf-8")
            for meter in re.finditer(r"(?m)^  - platform: hlw8012\n((?:    .*\n)+)", text):
                if re.search(r"model: BL0937\n", meter.group(1)):
                    self.assertRegex(meter.group(1), r"sel_pin:\n +number: \w+\n +inverted: true\n",
                                     config.parent.name)

    def test_a_meters_wiring_is_the_template_tasmota_publishes_for_it(self):
        # Tasmota 16.0.0's drivers give these (xnrg_19_cse7761, xdrv_87_esp32_sonoff_tm1621),
        # as Blakadder's templates do the POW Elite's (16A and 20A) and the Dual R3's. Which CSE7761 RX
        # a template uses, Rx 1 (7328) or Rx 2 (7329), tells Tasmota which device's meter it is.
        # The POWCT's is xnrg_19's, with its status LED as Led1 (288) on GPIO13; xdrv_87's
        # copy still has Led_i (320) there, which Sonoff's own firmware shows is wrong.
        published = {
            kinds.SONOFF_POW_ELITE: [32, 0, 0, 0, 0, 576, 0, 0, 0, 224, 9280, 0, 3104, 0, 320, 0, 0, 0, 0, 0, 0,
                                     9184, 9248, 9216, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            kinds.SONOFF_POW_ELITE_20A: [32, 0, 9313, 0, 9312, 576, 0, 0, 0, 0, 9280, 0, 3104, 0, 320, 0, 0, 0, 0, 0,
                                         0, 9184, 9248, 9216, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            # Blakadder's POWR316: the POWR316D's, its display's pins none.
            kinds.SONOFF_POWR316: [32, 0, 0, 0, 0, 576, 0, 0, 0, 224, 0, 0, 3104, 0, 320, 0, 0, 0, 0, 0, 0,
                                   0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            kinds.SONOFF_POWCT: [32, 0, 0, 0, 0, 9280, 0, 0, 0, 288, 0, 576, 0, 9184, 9216, 0, 0, 224, 0, 9248, 0,
                                 7329, 7296, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0],
            kinds.SONOFF_DUALR3: [32, 0, 0, 0, 0, 0, 0, 0, 0, 576, 225, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 7296, 7328, 224,
                                  0, 0, 0, 0, 160, 161, 0, 0, 0, 0, 0, 0],
        }
        for kind, gpio in published.items():
            self.assertEqual(json.loads(kind.tasmota_template())["GPIO"], gpio, kind.key)


class TemplateNameTests(unittest.TestCase):
    """Tasmota's template is named as every firmware names the device."""

    def test_the_wiring_is_the_tested_s60tpg_template(self):
        # Byte for byte the template proven on the UK devices, apart from the name.
        self.assertEqual(
            kinds.SONOFF_S60.tasmota_template(),
            '{"NAME":"Sonoff-S60","GPIO":[1,1,1,1,224,544,1,3104,1,32,1,0,0,0,0,0,0,0,'
            '1,1,1,1],"FLAG":0,"BASE":1}',
        )


class TasmotaBaseTests(unittest.TestCase):
    """The Tasmota module a kind's template is on (Kind.tasmota_base)."""

    def test_every_kind_is_on_the_sonoff_basic_module_unless_it_says_otherwise(self):
        for kind in kinds.EVERY:
            if kind.tasmota_gpio:
                with self.subTest(kind.key):
                    self.assertEqual(json.loads(kind.tasmota_template())["BASE"], kind.tasmota_base)
        self.assertEqual(kinds.Kind.tasmota_base, kinds.TASMOTA_BASIC)

    def test_a_kind_on_another_module_has_its_template_say_so(self):
        other = dataclasses.replace(kinds.SONOFF_S20, tasmota_base=kinds.TASMOTA_BASIC + 1)
        self.assertEqual(json.loads(other.tasmota_template())["BASE"], kinds.TASMOTA_BASIC + 1)
        self.assertEqual(json.loads(other.tasmota_template())["GPIO"], list(kinds.SONOFF_S20.tasmota_gpio))


class TasmotaSettingsTests(unittest.TestCase):
    """What a kind's Tasmota is set to beyond its template (Kind.tasmota_settings)."""

    def test_its_switches_modes_come_first_then_its_options(self):
        kind = dataclasses.replace(kinds.SONOFF_DUALR2, tasmota_options=("SetOption1 1", "SetOption13 1"))
        self.assertEqual(kind.tasmota_settings(), ("SwitchMode1 3", "SwitchMode2 3", "SetOption1 1", "SetOption13 1"))
        self.assertEqual(dataclasses.replace(kinds.SONOFF_S20, tasmota_options=("SetOption1 1",)).tasmota_settings(),
                         ("SetOption1 1",))

    def test_each_option_is_a_command_and_its_value(self):
        for kind in kinds.EVERY:
            for option in kind.tasmota_options:
                with self.subTest(kind=kind.key, option=option):
                    self.assertRegex(option, r"^SetOption\d+ \d+$")


class FanSpeedsTests(unittest.TestCase):
    def test_a_fans_speeds_start_off_and_name_only_relays_its_template_has(self):
        for kind in kinds.EVERY:
            if kind.fan_speeds:
                from tools.espressif.emulator.board import RELAY1
                relays = {code - RELAY1 + 1 for code in kind.tasmota_gpio if RELAY1 <= code < RELAY1 + 8}
                with self.subTest(kind.key):
                    self.assertEqual(kind.fan_speeds[0], ())
                    self.assertLessEqual(set(kind.fan_relays), relays)
                    self.assertEqual(len(set(kind.fan_speeds)), len(kind.fan_speeds), "each speed its own relays")

    def test_a_fans_relays_are_those_any_speed_has_on(self):
        fan = dataclasses.replace(kinds.SONOFF_4CHPROR3, fan_speeds=((), (2,), (2, 3), (2, 4)))
        self.assertEqual(fan.fan_relays, (2, 3, 4))
        self.assertEqual(kinds.SONOFF_4CHPROR3.fan_relays, ())


class MotorModeTests(unittest.TestCase):
    def test_only_the_dual_r3_has_a_motor_mode_and_a_build_for_it(self):
        self.assertEqual([kind.key for kind in kinds.EVERY if kind.motor_mode], ["sonoff-dualr3"])
        self.assertEqual(kinds.SONOFF_DUALR3.esphome_configs,
                         {"esphome": "esphome.yaml", kinds.MOTOR_ESPHOME: "esphome-motor.yaml"})
        self.assertEqual(kinds.SONOFF_S60.esphome_configs, {"esphome": "esphome.yaml"})

    def test_every_config_is_one_the_configs_pattern_finds(self):
        found = {path.relative_to(kinds.STATUS_FILE.parents[1]).as_posix()
                 for path in kinds.STATUS_FILE.parents[1].glob(kinds.ESPHOME_CONFIGS)}
        for kind in kinds.EVERY:
            for name in kind.esphome_configs.values():
                path = f"{kind.folder}/{name}"
                if (kinds.STATUS_FILE.parents[1] / path).exists():
                    self.assertIn(path, found)
        self.assertIn("devices/sonoff-dualr3/esphome-motor.yaml", found)


class ChipMakerTests(unittest.TestCase):
    """One mapping from a kind to its chip maker, which every tool that needs
    one goes by (firmware.json's sections, tools/<maker>/)."""

    def test_every_family_has_one(self):
        from tools.autoflash import routes
        self.assertEqual(set(kinds.CHIP_MAKERS), set(routes.FAMILIES))
        for kind in kinds.EVERY:
            with self.subTest(kind.key):
                self.assertTrue((Path(__file__).parents[2] / "tools" / kinds.chip_maker(kind)).is_dir())

    def test_an_esp8266_is_espressifs(self):
        self.assertEqual(kinds.chip_maker(kinds.SONOFF_S20), "espressif")
        self.assertEqual(kinds.chip_maker(kinds.SONOFF_S61), "beken")


if __name__ == "__main__":
    unittest.main()

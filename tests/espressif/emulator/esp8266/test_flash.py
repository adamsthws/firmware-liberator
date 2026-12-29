"""The ESP8266 emulator's flash, built from a donor's dump and an app: the
app in user1, the donor's identity made up, its home Wi-Fi the emulator's.
Synthetic files: nothing fetched."""

import ast
import base64
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.espressif.test_esp8266_image import gen_appbin_crc
from tests.espressif.test_esp8266_stores import KEY, app
from tools.autoflash.routes.esp8266 import sonoff
from tools.espressif.emulator import public_dump, rewrite_nvs
from tools.espressif import (esp8266_boot, esp8266_record as record, esp8266_sdk, esp8266_seal,
                             esp8266_stores as stores)
from tools.espressif.emulator.esp8266 import flash

# A made-up donor identity (leak-scan-allow's, a maker's prefix, so its soft
# AP's MAC differs from it as a real one's does), replaced by another.
DONOR_MAC = bytes.fromhex("58cf79010203")
# Its made-up stores: a device id, key and LAN key in their real shapes.
DONOR_ID, DONOR_KEY, DONOR_LAN = "1000abcdef", "00000000-1111-2222-3333-444444444444", \
    "12345678-1234-4abc-8def-123456789abc"
ONE_MB, FOUR_MB = esp8266_boot.layout_of(2), esp8266_boot.layout_of(4)
FACTORY = {"device_model": "PSF-B01-GL", "deviceid": DONOR_ID, "factory_apikey": DONOR_KEY,
           "sta_mac": "58:cf:79:01:02:03", "sap_mac": "5a:cf:79:01:02:03", "uiid": 1}
# The flash chip the donor's chip seal was made with: a made-up 1 MB one's
# JEDEC id, not the emulated flash's.
DONOR_FLASH_ID = 0x1440C8
SETTINGS = {"staSsid": "donor-net", "staPwd": "donor-password", "sapSsid": f"ITEAD-{DONOR_ID}",
            "distorHost": "", "distorPort": 0, "lanPwd": DONOR_LAN, "otaFlag": 1, "userApikey": ""}


def donor(mac: bytes = DONOR_MAC, live: int = 0, factory: dict = FACTORY) -> bytes:
    """A 1 MB flash with the SDK parameters where NONOS SDK 2.2 keeps them,
    the live copy chosen by `live` (0 the first), its factory record
    `factory`."""
    out = bytearray(b"\xff" * ONE_MB.size)
    out[0:4] = b"\xe9\x03\x03\x20"                       # boot.bin's header
    out[flash.USER1:flash.USER1 + 8] = b"\xea\x04\x00\x01" + b"old!"   # the donor's own app
    out[0x6F000:0x6F004] = b"tail"                     # the end of the donor's app
    for at in stores.SETTINGS:
        out[at:at + stores.SECTOR] = stores.written(SETTINGS, KEY)
    for at in stores.FACTORY:
        out[at:at + stores.SECTOR] = stores.written(factory, KEY)
    for at in esp8266_boot.layout(out).params:
        out[at + esp8266_boot.PARAMS_STATION_MAC:at + esp8266_boot.PARAMS_STATION_MAC + 6] = mac
        name = f"ESP_{mac[3:].hex().upper()}\0".encode()
        out[at + esp8266_boot.PARAMS_AP_SSID:at + esp8266_boot.PARAMS_AP_SSID + len(name)] = name
    out[esp8266_boot.layout(out).flag] = 0 if live == 0 else 1
    # The soft AP's MAC too, elsewhere, as the stores might hold it.
    out[0x80010:0x80016] = bytes([mac[0] | 2]) + mac[1:]
    # Its chip seal: filler, and the word for its chip and its flash.
    out[esp8266_seal.AT:esp8266_seal.AT + stores.SECTOR] = bytes(range(256)) * 16
    for at, byte in zip(esp8266_seal.OFFSETS, (int.from_bytes(mac[3:], "big") ^ DONOR_FLASH_ID).to_bytes(4, "big")):
        out[esp8266_seal.AT + at] = byte
    return bytes(out)


def half_read(size: int = 0x200000) -> bytes:
    """A dump of a 4 MB flash (size map 4) read short, to `size`, as the POW
    R2's public one is: laid out as `donor`'s below its parameters, which were
    past its end, its seal made for a MAC not in it, a record above 1 MB."""
    out = bytearray(donor(mac=bytes.fromhex("58cf79040506"))[:ONE_MB.init_data].ljust(size, b"\xff"))
    out[3] = 0x40
    out[0x103000:0x103004] = b"kept"
    return bytes(out)


# The flash chip the POW's test copy is on, and the emulated one's JEDEC id.
CHIP, CHIP_ID = flash.CHIPS["PSC-B01-GL"], 0x1540EF


def seal_word(out: bytes) -> int:
    return int.from_bytes(bytes(out[esp8266_seal.AT + at] for at in esp8266_seal.OFFSETS), "big")


APP = app() + b"new app " * 100
# eWeLink's CA as 3.8.2 holds it, a stand-in: its name, its length, its DER
# (only its organisation's name matters here) in a slot that size.
COOLKIT_DER = b"0\x82 O=coolkit, CN=coolkit.cn " + b"\x01" * 40
CA_APP = APP + flash.CA_NAME + struct.pack("<H", len(COOLKIT_DER)) + COOLKIT_DER + b"\0\0rest" + b"crc!"
STUB_DER = b"0\x82 O=Autoflash stub " + b"\x02" * 12   # 34 + 32: two short of a word


def pem(der: bytes) -> bytes:
    return b"-----BEGIN CERTIFICATE-----\n" + base64.encodebytes(der) + b"-----END CERTIFICATE-----\n"


class BuiltTests(unittest.TestCase):
    def test_the_app_is_in_user1_and_the_rest_of_the_slot_erased(self):
        out = flash.built(donor(), APP)
        self.assertEqual(len(out), ONE_MB.size)
        self.assertEqual(out[flash.USER1:flash.USER1 + len(APP)], APP)
        self.assertEqual(out[flash.USER1 + len(APP):flash.USER1 + flash.SLOT_LIMIT],
                         b"\xff" * (flash.SLOT_LIMIT - len(APP)))
        self.assertEqual(out[:4], b"\xe9\x03\x03\x20")

    def test_the_donors_identity_is_made_up_throughout(self):
        made_up = flash.made_up_mac()
        out = flash.built(donor(), APP)
        self.assertNotIn(DONOR_MAC, out)
        self.assertNotIn(bytes([DONOR_MAC[0] | 2]) + DONOR_MAC[1:], out)
        self.assertNotIn(b"ESP_010203", out)
        for at in esp8266_boot.layout(out).params:
            self.assertEqual(out[at + esp8266_boot.PARAMS_STATION_MAC:at + esp8266_boot.PARAMS_STATION_MAC + 6], made_up)
        self.assertIn(f"ESP_{made_up[3:].hex().upper()}\0".encode(), out)
        self.assertEqual(out[0x80010:0x80016], bytes([made_up[0] | 2]) + made_up[1:])
        self.assertEqual(flash.donor_mac(out), made_up)

    def test_the_stores_are_made_up_and_on_the_emulators_wifi(self):
        out = flash.built(donor(), APP)
        made_up = flash.made_up()
        for at in stores.FACTORY:
            factory = stores.read(out[at:at + stores.SECTOR], KEY)
            self.assertEqual((factory["deviceid"], factory["factory_apikey"], factory["sta_mac"]),
                             (made_up.deviceid, made_up.apikey, made_up.mac))
            self.assertEqual((factory["device_model"], factory["uiid"]), ("PSF-B01-GL", 1))   # kept
        for at in stores.SETTINGS:
            settings = stores.read(out[at:at + stores.SECTOR], KEY)
            self.assertEqual((settings["staSsid"], settings["staPwd"]), public_dump.HOME_WIFI)
            self.assertEqual((settings["distorHost"], settings["distorPort"]), rewrite_nvs.DISPATCH)
            self.assertEqual(settings["sapSsid"], f"ITEAD-{made_up.deviceid}")
            self.assertEqual((settings["lanPwd"], settings["otaFlag"]), (made_up.apikey, 1))
            self.assertEqual(settings["userApikey"], flash.account_key(made_up))   # paired, to a made-up account
            self.assertNotEqual(settings["userApikey"], made_up.apikey)

    def test_a_donors_account_is_made_up_too(self):
        other = bytearray(donor())
        for at in stores.SETTINGS:
            other[at:at + stores.SECTOR] = stores.written({**SETTINGS, "userApikey": DONOR_LAN.replace("1234", "4321")}, KEY)
        out = flash.built(bytes(other), APP)
        self.assertNotIn(DONOR_LAN.replace("1234", "4321").encode(), out)

    def test_a_donor_never_paired_has_no_lan_key_and_is_taken(self):
        # An empty value is in every flash: it is nothing of the donor's to look for, nor to replace.
        other = bytearray(donor())
        for at in stores.SETTINGS:
            other[at:at + stores.SECTOR] = stores.written({**SETTINGS, "lanPwd": ""}, KEY)
        for at in stores.FACTORY:
            other[at:at + stores.SECTOR] = stores.written({**FACTORY, "spare": ""}, KEY)
        out = flash.built(bytes(other), APP)
        self.assertEqual(stores.read(out[stores.SETTINGS[0]:stores.SETTINGS[0] + stores.SECTOR], KEY)["lanPwd"],
                         flash.made_up().apikey)
        self.assertEqual(stores.read(out[stores.FACTORY[0]:stores.FACTORY[0] + stores.SECTOR], KEY)["spare"], "")
        # Nor is an empty device id: its settings' text is left as it is.
        for at in stores.FACTORY:
            other[at:at + stores.SECTOR] = stores.written({**FACTORY, "deviceid": ""}, KEY)
        out = flash.built(bytes(other), APP)
        settings = stores.read(out[stores.SETTINGS[0]:stores.SETTINGS[0] + stores.SECTOR], KEY)
        self.assertEqual(settings["sapSsid"], SETTINGS["sapSsid"])

    def test_the_stubs_record_of_it_is_read_from_its_stores(self):
        made_up = flash.made_up()
        self.assertEqual(flash.stub_device(flash.built(donor(), APP)),
                         {"deviceid": made_up.deviceid, "apikey": flash.account_key(made_up),
                          "devicekey": made_up.apikey, "model": "PSF-B01-GL", "uiid": 1, "staMac": made_up.mac,
                          "name": "ESP8266 (stub)"})

    def test_a_factory_record_with_no_uiid_is_read_as_the_firmware_reads_it(self):
        # The Dual R2's public flash, written on 3.4.1, holds none: -1, what
        # 3.8.2 itself takes for the field missing.
        no_uiid = {k: v for k, v in FACTORY.items() if k != "uiid"}
        self.assertEqual(flash.stub_device(flash.built(donor(factory=no_uiid), APP))["uiid"], -1)
        self.assertEqual(flash.stub_device(flash.built(donor(factory={**FACTORY, "uiid": 7}), APP))["uiid"], 7)

    def test_a_flash_with_no_sonoff_app_has_no_record_and_says_so(self):
        for slot in (b"\xff" * 16, b"\xe9" + APP[1:], APP):       # erased, another app, no key
            out = bytearray(flash.built(donor(), APP))
            out[flash.USER1:flash.USER1 + flash.SLOT_LIMIT] = slot.ljust(flash.SLOT_LIMIT, b"\xff")
            if slot is APP:
                for copy in stores.SETTINGS:
                    out[copy:copy + stores.SECTOR] = stores.written(SETTINGS, b"\x01" * 16)
            with self.subTest(slot=slot[:4]), self.assertRaisesRegex(flash.NoSonoffApp, "no Sonoff app"):
                flash.stub_device(bytes(out))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "flash.bin")
            path.write_bytes(b"\xff" * ONE_MB.size)
            with mock.patch("sys.stderr"):
                self.assertEqual(flash.main(["--stub-device", str(path)]), flash.NO_SONOFF_APP)
            self.assertEqual(flash.NO_SONOFF_APP, 3)                    # as esp8266-emu.sh reads it

    def test_a_copy_of_the_donors_identity_left_stops_it(self):
        other = bytearray(donor())
        other[0x90000:0x90000 + len(DONOR_ID)] = DONOR_ID.encode()
        with self.assertRaisesRegex(SystemExit, "identity is left"):
            flash.built(bytes(other), APP)

    def test_the_made_up_mac_is_nobodys(self):
        made_up = flash.made_up_mac()
        self.assertTrue(made_up[0] & 2, "locally administered")
        self.assertFalse(made_up[0] & 1, "unicast")
        for dump in public_dump.DUMPS.values():                 # not an ESP32 donor's
            self.assertNotIn(dump.mac, {flash.made_up(n).mac for n in range(256)})
            self.assertNotIn(dump.deviceid, {flash.made_up(n).deviceid for n in range(256)})

    def test_the_chip_seal_is_made_for_its_made_up_chip_and_the_emulated_flash(self):
        # Sonoff's S20 3.8.2 spins at start until its watchdog restarts it
        # unless the seal is its chip's and its flash's.
        out = flash.built(donor(), APP, flash.made_up(7))
        self.assertEqual(seal_word(out), 0xe38e07 ^ 0x1440EF)   # bekensim's 1 MB flash, a Winbond's
        self.assertEqual(flash.emulated_flash_id(ONE_MB.size), 0x1440EF)
        filler = bytearray(bytes(range(256)) * 16)
        for at in esp8266_seal.OFFSETS:
            filler[at] = out[esp8266_seal.AT + at]
        self.assertEqual(out[esp8266_seal.AT:esp8266_seal.AT + stores.SECTOR], bytes(filler))   # the rest kept

    def test_a_chip_seal_not_where_expected_stops_it(self):
        other = bytearray(donor())
        other[esp8266_seal.AT + esp8266_seal.OFFSETS[1]] ^= 0x40      # no flash chip's id with the donor's chip's
        with self.assertRaisesRegex(SystemExit, "chip seal .* not anonymised"):
            flash.built(bytes(other), APP)

    def test_the_factory_record_names_a_model_the_app_names(self):
        s20 = APP + b"PSA-B01-GL\0\0ITA-GZ1-GL\0\0"
        for user1, model in ((s20, "PSA-B01-GL"), (APP + b"\0PSF-B01-GL\0\0", "PSF-B01-GL"), (APP, "PSF-B01-GL")):
            out = flash.built(donor(), user1)
            with self.subTest(model=model):
                for at in stores.FACTORY:
                    self.assertEqual(stores.read(out[at:at + stores.SECTOR], KEY)["device_model"], model)
        self.assertEqual(flash.app_models(s20), ["PSA-B01-GL", "ITA-GZ1-GL"])

    def test_an_app_naming_two_models_is_given_the_devices(self):
        # The S20's build names the first Basic's model second: each its own.
        two = APP + b"PSA-B01-GL\0\0ITA-GZ1-GL\0\0"
        for given in ("PSA-B01-GL", "ITA-GZ1-GL"):
            out = flash.built(donor(), two, model=given)
            with self.subTest(given=given):
                for at in stores.FACTORY:
                    self.assertEqual(stores.read(out[at:at + stores.SECTOR], KEY)["device_model"], given)

    def test_an_app_naming_no_model_is_given_the_devices(self):
        # An earlier app, as the Dual R2's build's 3.4.1, names no model: it
        # reports what the factory record names.
        for given, model in (("PSF-B04-GL", "PSF-B04-GL"), (None, "PSF-B01-GL")):
            out = flash.built(donor(), APP, model=given)
            with self.subTest(given=given):
                for at in stores.FACTORY:
                    self.assertEqual(stores.read(out[at:at + stores.SECTOR], KEY)["device_model"], model)
        # An app that names its model keeps it, whatever the device's.
        out = flash.built(donor(), APP + b"\0PSF-B01-GL\0\0", model="PSF-B04-GL")
        self.assertEqual(stores.read(out[stores.FACTORY[0]:stores.FACTORY[0] + stores.SECTOR], KEY)["device_model"],
                         "PSF-B01-GL")

    def test_the_live_copy_is_read(self):
        both = bytearray(donor(live=1))
        first = esp8266_boot.layout(both).params[0] + esp8266_boot.PARAMS_STATION_MAC
        both[first:first + 6] = b"\xff" * 6                  # only the second is sound
        self.assertEqual(flash.donor_mac(bytes(both)), DONOR_MAC)

    def test_params_not_where_expected_stop_it(self):
        other = bytearray(donor())
        at = esp8266_boot.layout(other).params[0] + esp8266_boot.PARAMS_AP_SSID
        other[at:at + 4] = b"XXXX"
        with self.assertRaisesRegex(SystemExit, "not anonymised"):
            flash.built(bytes(other), APP)

    def test_not_a_user1_app_or_a_whole_donor(self):
        with self.assertRaisesRegex(SystemExit, "not an app"):
            flash.built(donor(), b"\xe9" + APP)
        with self.assertRaisesRegex(SystemExit, "not an app"):
            flash.built(donor(), b"\xea" + b"\0" * flash.SLOT_LIMIT)
        with self.assertRaisesRegex(SystemExit, "is 524,288 bytes, not the 1,048,576 its header says"):
            flash.built(donor()[:0x80000], APP)
        with self.assertRaisesRegex(SystemExit, "is 1,572,864 bytes: no flash chip is that large"):
            flash.built(donor().ljust(0x180000, b"\xff"), APP)


class LargerFlashTests(unittest.TestCase):
    """A flash laid out for 4 MB (size map 4), from a dump read short of its end."""

    def setUp(self):
        patch = mock.patch.object(flash.public_dump, "fetched", side_effect={flash.DONOR: donor()}.__getitem__)
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_dump_read_short_is_made_whole_with_the_s26r2s_parameters(self):
        dump = half_read()
        whole = flash.one_flash(dump)
        self.assertEqual((len(whole), esp8266_boot.layout(whole)), (FOUR_MB.size, FOUR_MB))
        seal = slice(esp8266_seal.AT, esp8266_seal.AT + stores.SECTOR)
        self.assertEqual(whole[:seal.start] + whole[seal.stop:len(dump)], dump[:seal.start] + dump[seal.stop:])
        self.assertEqual(whole[FOUR_MB.init_data:], donor()[ONE_MB.init_data:])
        self.assertEqual(whole[len(dump):FOUR_MB.init_data], b"\xff" * (FOUR_MB.init_data - len(dump)))
        self.assertEqual(flash.sealed_for(whole), (DONOR_MAC, 0x1640EF))
        self.assertEqual(flash.one_flash(whole), whole, "one whole already as it is")

    def test_it_is_built_sealed_for_the_4_mb_chip_and_read_back(self):
        out = flash.built(flash.one_flash(half_read()), CA_APP, flash.made_up(7), ca_pem=pem(STUB_DER))
        self.assertEqual(len(out), FOUR_MB.size)
        self.assertEqual(flash.sealed_for(out), (flash.made_up_mac(7), 0x1640EF))
        self.assertEqual(flash.stub_device(out)["deviceid"], flash.made_up(7).deviceid)
        for at in FOUR_MB.params:
            at += esp8266_boot.PARAMS_STATION_MAC
            self.assertEqual(out[at:at + 6], flash.made_up_mac(7))
        self.assertEqual(out[ONE_MB.init_data:ONE_MB.size], b"\xff" * 0x4000, "nothing where 1 MB keeps them")
        again = flash.from_readout(out, flash.made_up(3))
        self.assertEqual((esp8266_boot.layout(again), flash.sealed_for(again)),
                         (FOUR_MB, (flash.made_up_mac(3), 0x1640EF)))

    def test_updated_it_starts_user2_by_the_parameters_at_its_end(self):
        whole = flash.built(flash.one_flash(on_user1(donor())), APP)
        larger = bytearray(whole[:ONE_MB.init_data].ljust(FOUR_MB.init_data, b"\xff") + whole[ONE_MB.init_data:])
        larger[3] = 0x40
        out = flash.on_user2(bytes(larger), USER2_APP)
        live = esp8266_boot.live_params(out)
        self.assertIn(live, FOUR_MB.params)
        self.assertEqual(esp8266_boot.chosen(out[live:live + 8], FOUR_MB).start, FOUR_MB.user2)

    def test_a_copy_cut_short_is_sealed_for_no_chip(self):
        out = flash.built(flash.one_flash(half_read()), APP)
        with self.assertRaisesRegex(ValueError, "1,048,576 bytes, not the 4,194,304 its header says"):
            flash.sealed_for(out[:ONE_MB.size])


class LargerChipTests(unittest.TestCase):
    """A flash laid out for 1 MB (size map 2) on a 2 MB flash chip."""

    def setUp(self):
        self.out = flash.built(donor().ljust(CHIP, b"\xff"), app(), flash.made_up(7))
        self.copy = self.out[:ONE_MB.size]   # as a readout reads it, its layout's megabyte

    def test_it_is_the_1_mb_one_but_for_its_seal_and_erased_above_it(self):
        one = flash.built(donor(), app(), flash.made_up(7))
        seal = slice(esp8266_seal.AT, esp8266_seal.AT + stores.SECTOR)
        self.assertEqual((len(self.out), esp8266_boot.layout(self.out)), (CHIP, ONE_MB))
        self.assertEqual(self.out[:seal.start] + self.out[seal.stop:], one[:seal.start] + one[seal.stop:].ljust(
            CHIP - seal.stop, b"\xff"))
        self.assertEqual(flash.sealed_for(self.out), (flash.made_up_mac(7), CHIP_ID))
        self.assertEqual(seal_word(self.out), 0xe38e07 ^ CHIP_ID)

    def test_its_layouts_megabyte_is_put_back_on_the_chip_its_seal_names(self):
        self.assertEqual(flash.sealed_for(self.copy), (flash.made_up_mac(7), CHIP_ID))
        self.assertEqual(flash.on_its_chip(self.copy), self.out)
        self.assertEqual(flash.on_its_chip(self.out), self.out, "one on its chip already as it is")
        again = flash.from_readout(self.copy, flash.made_up(3))
        self.assertEqual((len(again), flash.sealed_for(again)), (CHIP, (flash.made_up_mac(3), CHIP_ID)))
        self.assertEqual(flash.from_readout(self.copy, flash.made_up(7)), self.out, "its own instance's again")
        # A real device's, its flash chip another maker's.
        real = bytearray(self.copy)
        real[esp8266_seal.AT:esp8266_seal.AT + stores.SECTOR] = esp8266_seal.with_word(
            self.copy[esp8266_seal.AT:esp8266_seal.AT + stores.SECTOR], 0xe38e07 ^ 0x164051)
        again = flash.from_readout(bytes(real), flash.made_up(3))
        self.assertEqual((len(again), flash.sealed_for(again)[1]), (0x400000, 0x1640EF))

    def test_one_shorter_than_its_layout_or_longer_than_its_chip_or_sealed_for_a_smaller_one_is_refused(self):
        def sealed(capacity: int) -> bytes:
            out = bytearray(self.copy)
            out[esp8266_seal.AT:esp8266_seal.AT + stores.SECTOR] = esp8266_seal.with_word(
                self.copy[esp8266_seal.AT:esp8266_seal.AT + stores.SECTOR], 0xe38e07 ^ (capacity << 16 | 0x40EF))
            return bytes(out)
        for copy, said in ((self.copy[:-1], "1,048,575 bytes, not the 1,048,576 its header says"),
                           (self.out + b"\xff", "2,097,153 bytes, more than the 2,097,152 of the flash chip its seal names"),
                           (sealed(19), "its chip seal holds no flash chip's id for its MAC")):
            for refused in (flash.sealed_for, flash.on_its_chip):
                with self.subTest(said=said, by=refused.__name__), self.assertRaisesRegex(ValueError, said):
                    refused(copy)
            with self.subTest(said=said), self.assertRaisesRegex(SystemExit, "sealed for no chip"):
                flash.from_readout(copy)


# An app that keeps the earlier record: no key, and the record's word in its code.
RECORD_APP = app(flash.RECORD_WORD + b"\x44" * 28)
# What `donor`'s stores hold beside SETTINGS, as every public donor's do, that the earlier record has too.
SOFT_AP = {"sapPwd": "12345678", "sapIpAddr": 17238538, "sapNetmaskAddr": 16777215, "sapGwAddr": 17238538,
           "sapSsidLen": 16, "sapChannel": 7, "sapAuthMode": 4, "sapSsidHidden": 0, "sapMaxConn": 4,
           "sapBeaconInterval": 0, "staBssid": "", "staBssidSet": 0, "distorLastIp": "0"}


def readable_donor() -> bytes:
    """`donor`, its own app in user1 one its stores are read by, its settings
    whole, and in the sectors its firmware wrote as it ran, something."""
    out = bytearray(donor())
    out[flash.USER1:flash.USER1 + len(APP)] = APP
    for at in stores.SETTINGS:
        out[at:at + stores.SECTOR] = stores.written({**SETTINGS, **SOFT_AP}, KEY)
    for at in flash.RUNNING:
        out[at:at + 4] = b"ran!"
    return bytes(out)


class EarlierRecordTests(unittest.TestCase):
    """An app that keeps its settings in the earlier record, not the stores."""

    def test_the_donors_stores_become_a_record_with_the_made_up_identity(self):
        out = flash.built(readable_donor(), RECORD_APP, flash.made_up(7), model="PSF-BLB-GL")
        made_up = flash.made_up(7)
        first, second = (out[at:at + record.SECTOR] for at in record.COPIES)
        self.assertEqual(first, second)
        self.assertEqual(out[record.FLAG:record.FLAG + record.SECTOR], b"\0".ljust(record.SECTOR, b"\xff"))
        self.assertEqual(record.kept(out, [RECORD_APP]), record.RECORD)
        self.assertEqual(record.read(record.live(out)), {
            **SOFT_AP, "staSsid": public_dump.HOME_WIFI[0], "staPwd": public_dump.HOME_WIFI[1],
            "device_model": "PSF-BLB-GL", "deviceid": made_up.deviceid, "factory_apikey": made_up.apikey,
            "sta_mac": made_up.mac, "sap_mac": "12:34:56:e3:8e:07", "sapSsid": f"ITEAD-{made_up.deviceid}",
            "distorHost": rewrite_nvs.DISPATCH[0], "distorPort": rewrite_nvs.DISPATCH[1],
            "staBssid": bytes(6).hex(":"), "distorLastIp": 0})
        for at in (*stores.FACTORY, *flash.RUNNING):
            self.assertEqual(set(out[at:at + stores.SECTOR]), {0xFF}, hex(at))
        self.assertEqual(flash.sealed_for(out), (flash.made_up_mac(7), 0x1440EF))

    def test_the_pows_is_on_a_2_mb_chip_with_its_meters_record(self):
        fetched = {flash.DONOR.file: readable_donor(), flash.POW_USER1.file: RECORD_APP}
        with tempfile.TemporaryDirectory() as directory, mock.patch("sys.stdout"), \
                mock.patch.object(flash.public_dump, "fetched", side_effect=lambda f: fetched[f.file]):
            path = Path(directory) / "flash.bin"
            self.assertEqual(flash.main(["--instance", "7", "--model", "PSC-B01-GL", str(path)]), 0)
            out = path.read_bytes()
        self.assertEqual((len(out), esp8266_boot.layout(out).size_map), (0x200000, 2))
        self.assertEqual(set(out[ONE_MB.size:]), {0xFF})
        self.assertEqual(flash.sealed_for(out), (flash.made_up_mac(7), CHIP_ID))
        first, second, which = flash.RUNNING
        factors = struct.unpack_from("<ff", out, first)
        self.assertEqual((round(factors[0], 4), factors[1]), (11.34, 0))
        self.assertEqual(set(out[first + 8:first + stores.SECTOR]), {0xFF})
        self.assertEqual(set(out[second:second + stores.SECTOR]), {0xFF})
        self.assertEqual(out[which:which + stores.SECTOR], b"\0".ljust(stores.SECTOR, b"\xff"))
        # A copy of one keeps its own record, whatever is in it.
        copy = bytearray(out[:ONE_MB.size])
        copy[first:first + 4] = b"its."
        self.assertEqual(flash.from_readout(bytes(copy), flash.made_up(3))[first:first + 4], b"its.")

    def test_the_stub_knows_it_by_its_record_and_dials_it(self):
        out = flash.built(readable_donor(), RECORD_APP + CA_APP[len(APP):], flash.made_up(7), ca_pem=pem(STUB_DER),
                          model="PSF-BLB-GL")
        made_up = flash.made_up(7)
        self.assertEqual(flash.stub_device(out),
                         {"deviceid": made_up.deviceid, "apikey": flash.account_key(made_up),
                          "devicekey": made_up.apikey, "model": "PSF-BLB-GL", "uiid": -1, "staMac": made_up.mac,
                          "name": "ESP8266 (stub)"})
        fields = record.read(record.live(out))
        self.assertEqual((fields["distorHost"], fields["distorPort"]), flash.STUB_DISPATCH)

    def test_a_readouts_copy_of_one_is_made_an_instances(self):
        copy = bytearray(flash.built(readable_donor(), RECORD_APP, flash.made_up(7), model="PSF-BLB-GL"))
        copy[flash.RUNNING[0]:flash.RUNNING[0] + 4] = b"its."     # its own firmware's: kept
        out = flash.from_readout(bytes(copy), flash.made_up(3))
        self.assertEqual(out[flash.USER1:flash.USER1 + len(RECORD_APP)], RECORD_APP)
        self.assertEqual(flash.stub_device(out), {
            **flash.stub_device(bytes(copy)), "deviceid": flash.made_up(3).deviceid, "staMac": flash.made_up(3).mac,
            "devicekey": flash.made_up(3).apikey, "apikey": flash.account_key(flash.made_up(3))})
        self.assertEqual(out[flash.RUNNING[0]:flash.RUNNING[0] + 4], b"its.")
        self.assertEqual(flash.from_readout(bytes(copy), flash.made_up(7)), bytes(copy), "its own instance's again")

    def test_a_flash_its_firmware_ran_on_names_its_own_network_and_is_sealed_for_the_same_chip(self):
        # The B1's 2.6.0 leaves its own network's name in the SDK's parameters, in place of the SDK's.
        def ran(built: bytes) -> bytes:
            out, name = bytearray(built), b"ITEAD-1000000000\0"   # as a readout's scrub makes it up
            for at in esp8266_boot.layout(built).params:
                out[at + esp8266_boot.PARAMS_AP_SSID:at + esp8266_boot.PARAMS_AP_SSID + len(name)] = name
            return bytes(out)
        copy = ran(flash.built(readable_donor(), RECORD_APP, flash.made_up(7), model="PSF-BLB-GL"))
        self.assertEqual(flash.sealed_for(copy), (flash.made_up_mac(7), 0x1440EF))
        self.assertEqual(flash.sealed_for(flash.from_readout(copy, flash.made_up(3))), (flash.made_up_mac(3), 0x1440EF))
        with self.assertRaisesRegex(ValueError, "no MAC"):   # on a flash that keeps the stores, nothing's
            flash.sealed_for(ran(flash.built(readable_donor(), APP, flash.made_up(7))))

    def test_a_copy_of_the_records_identity_left_stops_it(self):
        fields = record.read(record.live(flash.built(readable_donor(), RECORD_APP)))
        real = {"deviceid": DONOR_ID, "factory_apikey": DONOR_KEY, "sta_mac": "58:cf:79:0a:0b:0c",
                "sap_mac": "5a:cf:79:0a:0b:0c"}
        held = bytearray(flash.built(readable_donor(), RECORD_APP))
        for at in record.COPIES:
            held[at:at + record.SECTOR] = record.written({**fields, **real})
        self.assertEqual(flash.stub_device(flash.from_readout(bytes(held)))["deviceid"], flash.made_up().deviceid)
        for left in (DONOR_ID.encode(), DONOR_KEY.encode(), bytes.fromhex("58cf790a0b0c"),
                     bytes.fromhex("5acf790a0b0c")):
            held[0x90000:0x90040] = left.ljust(0x40, b"\xff")
            with self.subTest(left=left), self.assertRaisesRegex(SystemExit, "identity is left"):
                flash.from_readout(bytes(held))

    def test_an_app_that_carries_the_stores_key_keeps_the_stores(self):
        # Every later app knows the record too, to turn it into the stores.
        both = app(before=flash.RECORD_WORD)
        self.assertTrue(flash.knows_record(both))
        out = flash.built(readable_donor(), both)
        self.assertEqual(record.kept(out, [both]), record.STORES)
        self.assertEqual(out[stores.FACTORY[0]:stores.FACTORY[1]],
                         flash.built(readable_donor(), APP)[stores.FACTORY[0]:stores.FACTORY[1]])
        self.assertEqual(out[flash.RUNNING[0]:flash.RUNNING[0] + 4], b"ran!")

    def test_an_app_with_neither_the_key_nor_the_word_is_refused(self):
        with self.assertRaisesRegex(ValueError, "holds no key"):
            flash.built(readable_donor(), app(b"\x44" * 32))

    def test_a_record_with_no_app_that_reads_it_is_no_device(self):
        out = bytearray(flash.built(readable_donor(), RECORD_APP))
        # This tool's installer, which holds the word too, as it reads the record.
        described = (sonoff.APP_DESC_MAGIC.ljust(sonoff.APP_DESC_PROJECT_AT, b"\0") + sonoff.HELPER_PROJECT)
        for slot in (b"\xff" * 16, b"\xe9" + RECORD_APP[1:], app(b"\x44" * 32),   # erased, another's, no word
                     RECORD_APP + described):
            out[flash.USER1:flash.USER1 + flash.SLOT_LIMIT] = slot.ljust(flash.SLOT_LIMIT, b"\xff")
            with self.subTest(slot=slot[:4]), self.assertRaisesRegex(flash.NoSonoffApp, "no Sonoff app"):
                flash.stub_device(bytes(out))

    def test_the_release_of_a_model_with_no_kind_is_written(self):
        fetched = {flash.DONOR.file: on_user1(readable_donor()), flash.POW_USER1.file: RECORD_APP,
                   flash.POW_USER2.file: RECORD_APP + b"2", flash.B1_USER1.file: RECORD_APP + b"B1",
                   flash.PSF_USER1.file: APP}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(flash.public_dump, "fetched", side_effect=lambda f: fetched[f.file]), \
                mock.patch("sys.stdout"), mock.patch("sys.stderr"):
            out = Path(directory) / "flash.bin"
            on_2_mb = fetched[flash.DONOR.file].ljust(CHIP, b"\xff")
            for model, on, user1 in (("PSC-B01-GL", on_2_mb, RECORD_APP),
                                     ("PSF-BLB-GL", fetched[flash.DONOR.file], RECORD_APP + b"B1"),
                                     ("PSF-B01-GL", fetched[flash.DONOR.file], APP)):
                self.assertEqual(flash.main(["--instance", "3", "--model", model, str(out)]), 0)
                with self.subTest(model=model):
                    self.assertEqual(out.read_bytes(), flash.built(on, user1, flash.made_up(3), model=model))
                    self.assertEqual(flash.stub_device(out.read_bytes())["model"], model)
            self.assertEqual(flash.main(["--model", "PSC-B01-GL", "--user2", str(out)]), 0)
            self.assertEqual(out.read_bytes(), flash.on_user2(
                flash.built(on_2_mb, RECORD_APP, model="PSC-B01-GL"), RECORD_APP + b"2"))
            out.unlink()
            # That of a kind laid out for 4 MB, the POW R2, on its flash, of which its dump holds half.
            fetched |= {flash.POWR2_DONOR.file: half_read(), flash.B67_USER1.file: APP + b"R2"}
            self.assertEqual(flash.main(["--model", "PSC-B67-GL", str(out)]), 0)
            self.assertEqual(out.read_bytes(),
                             flash.built(flash.one_flash(half_read()), APP + b"R2", model="PSC-B67-GL"))
            self.assertEqual(esp8266_boot.layout(out.read_bytes()).size_map, 4)
            out.unlink()
            for refused in (["--model", "PSF-NON-GL"], ["--model", "PSC-B01-GL", "--device", "sonoff-s20"],
                            ["--model", "PSC-B01-GL", "--app", str(out)],
                            ["--model", "PSC-B01-GL", "--readout", str(out)]):
                with self.subTest(refused=refused):
                    self.assertEqual(flash.main([*refused, str(out)]), 2)
                    self.assertFalse(out.exists())


# Sonoff's boot parameter as its 3.8.2 leaves it on user1: boot_v1.7's
# version, normal mode, usr_bin 0 with boot_status set (esp8266_boot.normal).
ON_USER1 = esp8266_boot.normal(b"\x00\x07" + b"\xff" * 6, user2=False)
USER2_APP = app() + b"user2 app " * 90


def on_user1(flash_: bytes) -> bytes:
    """`flash_` with both copies of its parameters' boot parameter naming
    user1 as Sonoff's 3.8.2 leaves it."""
    out = bytearray(flash_)
    for at in esp8266_boot.layout(out).params:
        out[at:at + len(ON_USER1)] = ON_USER1
    return bytes(out)


class UnprobedTests(unittest.TestCase):
    def test_its_last_padding_byte_is_changed_and_nothing_else(self):
        built = flash.built(donor(), APP)
        out = flash.unprobed(built)
        last = esp8266_boot.SECTOR - 1
        self.assertEqual((built[last], out[last]), (0xFF, 0x00))
        self.assertEqual(out[:last] + out[last + 1:], built[:last] + built[last + 1:])
        self.assertNotEqual(esp8266_boot.sector_hash(out[:esp8266_boot.SECTOR]),
                            esp8266_boot.sector_hash(built[:esp8266_boot.SECTOR]))

    def test_a_sector_not_ending_in_padding_is_refused(self):
        for at in range(esp8266_boot.SECTOR - 16, esp8266_boot.SECTOR):
            other = bytearray(flash.built(donor(), APP))
            other[at] = 0x00
            with self.subTest(at=hex(at)), self.assertRaisesRegex(SystemExit, "not padding"):
                flash.unprobed(bytes(other))


class User2Tests(unittest.TestCase):
    def test_the_sdks_check_of_the_copy_it_writes_is_right(self):
        # Wrong, the SDK says "system param error" and leaves that copy for the other.
        for live in (0, 1):
            before = bytearray(on_user1(flash.built(donor(live=live), APP)))
            at = esp8266_boot.layout(bytes(before))

            def checks(data, at=at):
                return [esp8266_sdk.check(data[copy:copy + stores.SECTOR]) for copy in at.params]
            words = (3, esp8266_sdk.CHECKED, esp8266_sdk.CHECKED, *checks(bytes(before)))
            before[at.flag + 4:at.flag + 0x20] = esp8266_sdk.MAGIC + struct.pack("<5I", *words) + esp8266_sdk.END_MAGIC
            out = flash.on_user2(bytes(before), USER2_APP)
            with self.subTest(live=live):
                self.assertNotEqual(checks(out), checks(bytes(before)))
                self.assertEqual(out[at.flag + 1:at.flag + 0x14], before[at.flag + 1:at.flag + 0x14])
                self.assertEqual(list(struct.unpack("<2I", out[at.flag + 0x14:at.flag + 0x1C])), checks(out))
                self.assertEqual(out[at.flag + 0x1C:at.flag + stores.SECTOR],
                                 before[at.flag + 0x1C:at.flag + stores.SECTOR])

    def test_the_user2_app_is_in_user2_and_the_boot_parameter_names_it(self):
        for live in (0, 1):
            before = on_user1(flash.built(donor(live=live), APP))
            out = flash.on_user2(before, USER2_APP)
            at = esp8266_boot.layout(out)
            with self.subTest(live=live):
                self.assertEqual(out[at.user2:at.user2 + len(USER2_APP)], USER2_APP)
                self.assertEqual(set(out[at.user2 + len(USER2_APP):at.user2 + flash.SLOT_LIMIT]), {0xFF})
                # The other copy written and the flag naming it, as the SDK saves them.
                self.assertEqual(esp8266_boot.live_params(out), esp8266_boot.other_params(before))
                params = esp8266_boot.live_params(out)
                self.assertEqual(esp8266_boot.chosen(out[params:params + 8], at),
                                 esp8266_boot.Choice(False, at.user2, esp8266_boot.USER1))
                self.assertEqual(out[params + 8:params + stores.SECTOR],
                                 before[esp8266_boot.live_params(before) + 8:][:stores.SECTOR - 8])
                # Each check the SDK keeps of a copy as it was: none here.
                self.assertEqual(out[at.flag + 1:at.flag + stores.SECTOR], before[at.flag + 1:at.flag + stores.SECTOR])
                # user1, the stores and the stub's record of it as built.
                self.assertEqual(out[flash.USER1:flash.USER1 + flash.SLOT_LIMIT],
                                 before[flash.USER1:flash.USER1 + flash.SLOT_LIMIT])
                self.assertEqual(flash.stub_device(out), flash.stub_device(before))
                self.assertEqual(flash.params_mac(out), flash.made_up_mac())

    def test_it_trusts_the_ca_user1_trusts(self):
        before = on_user1(flash.built(donor(), CA_APP, ca_pem=pem(STUB_DER)))
        out = flash.on_user2(before, CA_APP + b"2", ca_pem=pem(STUB_DER))
        user2 = flash.trusting(CA_APP + b"2", pem(STUB_DER))
        at = esp8266_boot.layout(out).user2
        self.assertEqual(out[at:at + len(user2)], user2)

    def test_not_a_user2_app_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "not an app for user2"):
            flash.on_user2(on_user1(flash.built(donor(), APP)), b"\xe9" + APP)


class TrustTests(unittest.TestCase):
    def test_the_stubs_ca_takes_ewelinks_slot_and_the_app_is_sealed_again(self):
        out = flash.trusting(CA_APP, pem(STUB_DER))
        at = out.find(flash.CA_NAME)
        self.assertEqual(at, CA_APP.find(flash.CA_NAME))
        self.assertEqual(struct.unpack_from("<H", out, at + 32)[0], len(STUB_DER))
        self.assertEqual(out[at + 34:at + 34 + len(COOLKIT_DER)], STUB_DER.ljust(len(COOLKIT_DER), b"\0"))
        self.assertEqual(len(out), len(CA_APP))
        self.assertEqual(out[at + 34 + len(COOLKIT_DER):-4], b"\0\0rest")      # what follows, kept
        self.assertEqual(struct.unpack("<I", out[-4:])[0], gen_appbin_crc(out[:-4]))

    def test_ewelinks_own_or_too_big_a_ca_or_no_slot_is_refused(self):
        with self.assertRaisesRegex(SystemExit, "eWeLink's"):
            flash.trusting(CA_APP, pem(COOLKIT_DER))
        with self.assertRaisesRegex(SystemExit, "more than"):
            flash.trusting(CA_APP, pem(STUB_DER * 10))
        with self.assertRaisesRegex(SystemExit, "one ca-17727.cer"):
            flash.trusting(APP, pem(STUB_DER))
        with self.assertRaisesRegex(SystemExit, "not eWeLink's CA"):
            flash.trusting(CA_APP.replace(b"coolkit", b"someone"), pem(STUB_DER))
        with self.assertRaisesRegex(SystemExit, "one PEM"):
            flash.trusting(CA_APP, pem(STUB_DER) * 2)

    def test_the_stubs_device_trusts_it_in_the_app_and_its_copy_and_dials_it(self):
        out = flash.built(donor(), CA_APP, ca_pem=pem(STUB_DER))
        app = flash.trusting(CA_APP, pem(STUB_DER))
        self.assertEqual(out[flash.USER1:flash.USER1 + len(app)], app)
        copy = out[flash.CA_SECTOR:flash.CA_SECTOR + stores.SECTOR]
        record = flash.CA_NAME + struct.pack("<H", len(STUB_DER)) + STUB_DER
        self.assertEqual(copy[:len(record)], record)
        self.assertEqual(copy[len(record):len(record) + 2], b"\0\0")      # to a word
        self.assertEqual(set(copy[len(record) + 2:]), {0xFF})
        for at in stores.SETTINGS:
            settings = stores.read(out[at:at + stores.SECTOR], KEY)
            self.assertEqual((settings["distorHost"], settings["distorPort"]), flash.STUB_DISPATCH)

    def test_the_stubs_dispatch_name_is_make_cas(self):
        source = Path(flash.ROOT, "tools/ewelink/stub_cloud/make_ca.py").read_text(encoding="utf-8")
        names = {node.targets[0].id: node.value.value for node in ast.parse(source).body
                 if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)
                 and isinstance(node.targets[0], ast.Name)}
        self.assertEqual(flash.STUB_DISPATCH[0], names["DISP_HOST"])


class OtpMacTests(unittest.TestCase):
    def test_each_instance_has_its_own_made_up_chip_mac(self):
        macs = [flash.otp_mac(n) for n in range(100)]
        self.assertEqual(len(set(macs)), 100)
        for mac in macs:
            first = int(mac[:2], 16)
            self.assertTrue(first & 2 and not first & 1, mac)     # locally administered, unicast
        with self.assertRaisesRegex(SystemExit, "0-255"):
            flash.otp_mac(256)

    def test_an_instances_flash_holds_its_chips_mac(self):
        # As on a real device: the MAC the chip's OTP holds is the one its
        # flash's stores and SDK parameters hold, and its chip seal's.
        for n in (0, 4, 99):
            out = flash.built(donor(), APP, flash.made_up(n))
            otp = flash.otp_mac(n)
            with self.subTest(instance=n):
                self.assertEqual(flash.stub_device(out)["staMac"], otp)
                self.assertEqual(flash.donor_mac(out).hex(":"), otp)
                self.assertEqual(seal_word(out), int(otp.replace(":", "")[6:], 16) ^ flash.emulated_flash_id(ONE_MB.size))

    def test_it_says_an_instances(self):
        with mock.patch("builtins.print") as printed:
            self.assertEqual(flash.main(["--otp-mac", "4"]), 0)
        printed.assert_called_once_with("12:34:56:e3:8e:04")


class MainTests(unittest.TestCase):
    def test_it_says_the_home_wifi(self):
        with mock.patch("builtins.print") as printed:
            self.assertEqual(flash.main(["--home-wifi"]), 0)
        printed.assert_called_once_with("\n".join(public_dump.HOME_WIFI))

    def test_it_writes_the_built_flash_from_the_fetched_files(self):
        import tempfile
        from pathlib import Path
        fetched = {flash.DONOR.file: donor(), flash.PSF_USER1.file: APP}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(flash.public_dump, "fetched", side_effect=lambda f: fetched[f.file]), \
                mock.patch("sys.stdout"):
            out = Path(directory) / "esp8266" / "flash.bin"
            self.assertEqual(flash.main([str(out)]), 0)
            self.assertEqual(out.read_bytes(), flash.built(donor(), APP))

    def test_it_writes_sonoffs_firmware_in_user2_from_the_release(self):
        # The release's own user2 file, the device's with --device.
        from tools.autoflash import kinds
        s20 = APP + b"PSA-B01-GL\0\0ITA-GZ1-GL\0\0"
        fetched = {flash.DONOR.file: on_user1(donor()), flash.PSF_USER1.file: APP, flash.PSF_USER2.file: USER2_APP,
                   flash.PSA_USER1.file: s20, flash.PSA_USER2.file: USER2_APP + b"PSA"}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(flash.public_dump, "fetched", side_effect=lambda f: fetched[f.file]), \
                mock.patch("sys.stdout"):
            out = Path(directory) / "flash.bin"
            self.assertEqual(flash.main(["--instance", "3", "--user2", str(out)]), 0)
            self.assertEqual(out.read_bytes(),
                             flash.on_user2(flash.built(fetched[flash.DONOR.file], APP, flash.made_up(3)), USER2_APP))
            self.assertEqual(flash.main(["--device", kinds.SONOFF_S20.key, "--user2", str(out)]), 0)
            self.assertEqual(out.read_bytes(),
                             flash.on_user2(flash.built(fetched[flash.DONOR.file], s20), USER2_APP + b"PSA"))

    def test_it_writes_a_boot_bin_the_probe_was_not_run_on(self):
        fetched = {flash.DONOR.file: on_user1(donor()), flash.PSF_USER1.file: APP, flash.PSF_USER2.file: USER2_APP}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(flash.public_dump, "fetched", side_effect=lambda f: fetched[f.file]), \
                mock.patch("sys.stdout"):
            out = Path(directory) / "flash.bin"
            self.assertEqual(flash.main(["--unprobed", str(out)]), 0)
            self.assertEqual(out.read_bytes(), flash.unprobed(flash.built(fetched[flash.DONOR.file], APP)))
            self.assertEqual(flash.main(["--user2", "--unprobed", str(out)]), 0)
            self.assertEqual(out.read_bytes(), flash.unprobed(flash.on_user2(
                flash.built(fetched[flash.DONOR.file], APP), USER2_APP)))

    def test_it_says_the_stubs_record(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory, mock.patch("builtins.print") as printed:
            path = Path(directory) / "flash.bin"
            path.write_bytes(flash.built(donor(), APP))
            self.assertEqual(flash.main(["--stub-device", str(path)]), 0)
        self.assertEqual(json.loads(printed.call_args.args[0])["deviceid"], flash.made_up().deviceid)

    def test_the_stubs_record_names_the_product_of_the_device_it_is_taken_for(self):
        # As eWeLink names an S20's (esp8266-emu.sh's AUTOFLASH_ESP8266_EMU_FLASH_DEVICE).
        import tempfile
        with tempfile.TemporaryDirectory() as directory, mock.patch("builtins.print") as printed:
            path = Path(directory) / "flash.bin"
            path.write_bytes(flash.built(donor(), APP))
            self.assertEqual(flash.main(["--stub-device", str(path), "--device", "sonoff-s20"]), 0)
            self.assertEqual(json.loads(printed.call_args.args[0])["productModel"], "S20")
            self.assertEqual(flash.main(["--stub-device", str(path)]), 0)
            self.assertNotIn("productModel", json.loads(printed.call_args.args[0]))
            with mock.patch("sys.stderr"):
                self.assertEqual(flash.main(["--stub-device", str(path), "--device", "no-such-device"]), 2)

    def test_it_refuses_the_stubs_record_of_another_instances_flash(self):
        import tempfile
        with tempfile.TemporaryDirectory() as directory, mock.patch("builtins.print") as printed:
            path = Path(directory) / "flash.bin"
            path.write_bytes(flash.built(donor(), APP, flash.made_up(4)))
            self.assertEqual(flash.main(["--stub-device", str(path), "--instance", "4"]), 0)
            self.assertEqual(json.loads(printed.call_args.args[0])["deviceid"], flash.made_up(4).deviceid)
            self.assertEqual(flash.main(["--stub-device", str(path), "--instance", "5"]), flash.OTHER_INSTANCE)
            self.assertIn("made for another instance", printed.call_args.args[0])
        self.assertEqual(flash.OTHER_INSTANCE, 4)                    # as esp8266-emu.sh reads it

    def test_it_writes_an_instances_flash(self):
        import tempfile
        fetched = {flash.DONOR.file: donor(), flash.PSF_USER1.file: APP}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(flash.public_dump, "fetched", side_effect=lambda f: fetched[f.file]), \
                mock.patch.object(flash, "OUT", Path(directory) / "esp8266" / "flash.bin"), \
                mock.patch("sys.stdout"):
            self.assertEqual(flash.main(["--instance", "3"]), 0)
            out = Path(directory) / "esp8266" / "flash-3.bin"
            self.assertEqual(out.read_bytes(), flash.built(donor(), APP, flash.made_up(3)))

    def test_it_writes_an_instances_flash_with_the_app_given(self):
        import tempfile
        s20 = APP + b"PSA-B01-GL\0\0ITA-GZ1-GL\0\0"
        fetched = {flash.DONOR.file: donor()}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(flash.public_dump, "fetched", side_effect=lambda f: fetched[f.file]), \
                mock.patch.object(flash, "OUT", Path(directory) / "esp8266" / "flash.bin"), \
                mock.patch("sys.stdout"):
            app = Path(directory) / "user1.bin"
            app.write_bytes(s20)
            self.assertEqual(flash.main(["--instance", "3", "--app", str(app)]), 0)
            out = Path(directory) / "esp8266" / "flash-3.bin"
            self.assertEqual(out.read_bytes(), flash.built(donor(), s20, flash.made_up(3)))

    def test_an_app_given_that_names_no_model_reports_the_devices_asked_for(self):
        # An earlier app run in place of the release (check.STOCK_APP_SETTING),
        # as the Dual R2's build's 3.4.1, which names no model of its own: the
        # TX 2-gang's, on the S26R2's flash, whose record names another.
        import tempfile
        from tools.autoflash import kinds
        fetched = {flash.DONOR.file: donor()}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(flash.public_dump, "fetched", side_effect=lambda f: fetched[f.file]), \
                mock.patch("sys.stdout"):
            app, out = Path(directory) / "user1.bin", Path(directory) / "flash.bin"
            app.write_bytes(APP)
            self.assertEqual(flash.main(["--device", kinds.SONOFF_TX2C.key, "--app", str(app), str(out)]), 0)
            self.assertNotEqual(FACTORY["device_model"], kinds.SONOFF_TX2C.stock_model)
            self.assertEqual(flash.stub_device(out.read_bytes())["model"], kinds.SONOFF_TX2C.stock_model)

    def test_it_writes_the_app_published_for_the_device_asked_for(self):
        # Each kind's own model's (RELEASES): the S26's and SV's the S20's 3.8.2,
        # the S26R2's its own, the app written with no --device; the Dual R2's
        # on its own flash (DONORS).
        import tempfile
        from tools.autoflash import kinds
        apps = {"PSA-B01-GL": APP + b"PSA-B01-GL\0\0ITA-GZ1-GL\0\0", "PSF-B01-GL": APP + b"PSF-B01-GL\0\0",
                "PSF-B04-GL": APP + b"PSF-B04-GL\0\0", "PSF-BD1-GL": APP + b"PSF-BD1-GL\0\0",
                "PSA-BHA-GL": APP + b"PSA-BHA-GL\0\0",
                "PSF-BRA-GL": APP + b"PSF-BRA-GL\0\0", "PSF-BTA-GL": APP + b"PSF-BTA-GL\0\0",
                "PSC-B01-GL": RECORD_APP,   # it names no model
                "PSF-BFB-GL": APP + b"PSF-BFB-GL\0\0", "PSC-B67-GL": APP + b"PSA-B67-GL\0\0PSC-B67-GL\0\0",
                "ITA-GZ1-GL": APP + b"the 3.8.1 PSA-B01-GL\0\0ITA-GZ1-GL\0\0"}
        fetched = {flash.DONOR.file: readable_donor(), flash.PSA_USER1.file: apps["PSA-B01-GL"],
                   flash.PSF_USER1.file: apps["PSF-B01-GL"], flash.B04_USER1.file: apps["PSF-B04-GL"],
                   flash.BD1_USER1.file: apps["PSF-BD1-GL"], flash.BRA_USER1.file: apps["PSF-BRA-GL"],
                   flash.ITA_USER1.file: apps["ITA-GZ1-GL"], flash.BTA_USER1.file: apps["PSF-BTA-GL"],
                   flash.BFB_USER1.file: apps["PSF-BFB-GL"], flash.B67_USER1.file: apps["PSC-B67-GL"],
                   # Half of a 4 MB flash, as the public one is.
                   flash.POWR2_DONOR.file: half_read(), flash.POW_USER1.file: apps["PSC-B01-GL"],
                   flash.DUALR2_DONOR.file: donor(mac=bytes.fromhex("58cf79040506"),
                                                  factory={**FACTORY, "device_model": "PSF-B04-GL"}),
                   flash.BASICR2_DONOR.file: donor(mac=bytes.fromhex("58cf79070809")),
                   flash.MINIR2_DONOR.file: donor(mac=bytes.fromhex("58cf790a0b0c"),
                                                  factory={**FACTORY, "device_model": "PSF-BD1-GL"}),
                   flash.BHA_USER1.file: apps["PSA-BHA-GL"],
                   # A 1 MB flash read as 2 MB, as the public one is: the same twice.
                   flash.TH_DONOR.file: 2 * donor(mac=bytes.fromhex("58cf790d0e0f"),
                                                  factory={**FACTORY, "device_model": "PSA-BHA-GL"})}
        for kind in (kind for kind in kinds.EVERY if kind.family == "esp8266"):
            with self.subTest(kind.key), tempfile.TemporaryDirectory() as directory, \
                    mock.patch.object(flash.public_dump, "fetched", side_effect=lambda f: fetched[f.file]), \
                    mock.patch("sys.stdout"):
                out = Path(directory) / "flash.bin"
                self.assertEqual(flash.main(["--device", kind.key, str(out)]), 0)
                base = flash.one_flash(fetched[flash.donor(kind).file])
                chip = 0x200000 if kind is kinds.SONOFF_POW else len(base)   # the one on a chip larger than its layout
                self.assertEqual(out.read_bytes(), flash.built(base.ljust(chip, b"\xff"), apps[kind.stock_model],
                                                               model=kind.stock_model))
                self.assertEqual(flash.stub_device(out.read_bytes())["model"], kind.stock_model)
                if kind is kinds.SONOFF_S26R2:
                    own = Path(directory) / "own.bin"
                    self.assertEqual(flash.main([str(own)]), 0)
                    self.assertEqual(own.read_bytes(), out.read_bytes())

    def test_every_esp8266_kind_has_its_release_both_halves_pinned(self):
        # What the check's stub offers it, as eWeLink offers a device its own firmware.
        from tools.autoflash import kinds
        for kind in (kind for kind in kinds.EVERY if kind.family == "esp8266"):
            with self.subTest(kind.key):
                release = flash.release(kind)
                self.assertEqual((release.user1.file[-9:], release.user2.file[-9:]), ("user1.bin", "user2.bin"))
                self.assertNotEqual(release.user1.sha256, release.user2.sha256)
                # A version the tool reads, as a device on one too old is told to update to it (Kind.too_old).
                self.assertFalse(kind.too_old(release.version))
        # PSF-B01-GL's, the S26R2's and its group's, the app the test flash runs with no device named.
        self.assertEqual(flash.RELEASES["PSF-B01-GL"], flash.Release("3.8.2", flash.PSF_USER1, flash.PSF_USER2))
        self.assertIs(flash.release(kinds.SONOFF_S26R2), flash.RELEASES["PSF-B01-GL"])
        self.assertIs(flash.release(kinds.SONOFF_BASICR2), flash.RELEASES["PSF-B01-GL"])
        self.assertIs(flash.release(kinds.SONOFF_TX1C), flash.RELEASES["PSF-B01-GL"])
        self.assertIs(flash.release(kinds.SONOFF_BASIC2), flash.RELEASES["PSF-B01-GL"])
        self.assertIs(flash.release(kinds.SONOFF_PS16), flash.RELEASES["PSF-B01-GL"])
        self.assertIs(flash.release(kinds.SONOFF_S55R1), flash.RELEASES["PSF-B01-GL"])

    def test_a_device_with_a_public_flash_of_its_own_is_built_on_it(self):
        # The Dual R2's own dump (DONORS), its own model's 3.8.2 over its user1.
        import tempfile
        from tools.autoflash import kinds
        b04 = APP + b"PSF-B04-GL\0\0"
        own = donor(mac=bytes.fromhex("58cf79040506"), factory={**FACTORY, "device_model": "PSF-B04-GL"})
        fetched = {flash.DUALR2_DONOR.file: own, flash.B04_USER1.file: b04}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(flash.public_dump, "fetched", side_effect=lambda f: fetched[f.file]), \
                mock.patch("sys.stdout"):
            out = Path(directory) / "flash.bin"
            self.assertEqual(flash.main(["--device", kinds.SONOFF_DUALR2.key, str(out)]), 0)
            self.assertEqual(out.read_bytes(), flash.built(own, b04))
            self.assertEqual(flash.stub_device(out.read_bytes())["model"], "PSF-B04-GL")

    def test_each_kind_is_built_on_its_own_public_flash_else_the_s26r2s(self):
        from tools.autoflash import kinds
        self.assertIs(flash.donor(kinds.SONOFF_DUALR2), flash.DUALR2_DONOR)
        self.assertIs(flash.donor(kinds.SONOFF_BASICR2), flash.BASICR2_DONOR)
        # The MINI's is a Mini R2's, on its firmware build: no MINI's is public.
        self.assertIs(flash.donor(kinds.SONOFF_MINI), flash.MINIR2_DONOR)
        # The TH16 R2's and TH10 R2's is a TH10's or TH16's, on their firmware build: none says it is an R2's.
        self.assertIs(flash.donor(kinds.SONOFF_TH16R2), flash.TH_DONOR)
        self.assertIs(flash.donor(kinds.SONOFF_TH10R2), flash.TH_DONOR)
        # The POW R2's own, laid out for 4 MB, and so what its firmware's model alone names.
        self.assertIs(flash.donor(kinds.SONOFF_POWR2), flash.POWR2_DONOR)
        self.assertIs(flash.donor(None, kinds.SONOFF_POWR2.stock_model), flash.POWR2_DONOR)
        # No other model's is, one with a public flash of its own too, as --model says nothing of a device.
        for model in set(flash.RELEASES) - {kinds.SONOFF_POWR2.stock_model}:
            self.assertIs(flash.donor(None, model), flash.DONOR, model)
        self.assertIs(flash.donor(None), flash.DONOR)
        for kind in kinds.EVERY:
            if kind.key not in flash.DONORS:
                with self.subTest(kind.key):
                    self.assertIs(flash.donor(kind), flash.DONOR)

    def test_the_dual_r2s_release_is_its_own_models(self):
        from tools.autoflash import kinds
        self.assertEqual(flash.release(kinds.SONOFF_DUALR2),
                         flash.Release("3.8.2", flash.B04_USER1, flash.B04_USER2))
        # The TX two-gang's firmware calls itself PSF-B04-GL too: the same
        # release, on the S26R2's flash, as no TX2C's is public.
        self.assertIs(flash.release(kinds.SONOFF_TX2C), flash.RELEASES["PSF-B04-GL"])
        self.assertIs(flash.donor(kinds.SONOFF_TX2C), flash.DONOR)
        # The TX three-gang's too, as no TX3C's flash is public.
        self.assertIs(flash.release(kinds.SONOFF_TX3C), flash.RELEASES["PSF-B04-GL"])
        self.assertIs(flash.donor(kinds.SONOFF_TX3C), flash.DONOR)
        # The 4CH Pro R3's too, as no 4CHPROR3's flash is public.
        self.assertIs(flash.release(kinds.SONOFF_4CHPROR3), flash.RELEASES["PSF-B04-GL"])
        self.assertIs(flash.donor(kinds.SONOFF_4CHPROR3), flash.DONOR)
        # The iFan02's too, as no iFan02's flash is public.
        self.assertIs(flash.release(kinds.SONOFF_IFAN02), flash.RELEASES["PSF-B04-GL"])
        self.assertIs(flash.donor(kinds.SONOFF_IFAN02), flash.DONOR)
        # The 4CH Pro R2's too, as no 4CHPROR2's flash is public.
        self.assertIs(flash.release(kinds.SONOFF_4CHPROR2), flash.RELEASES["PSF-B04-GL"])
        self.assertIs(flash.donor(kinds.SONOFF_4CHPROR2), flash.DONOR)
        # The 4CH's and its R3's too, as neither's flash is public.
        for kind in (kinds.SONOFF_4CH, kinds.SONOFF_4CHR3):
            self.assertIs(flash.release(kind), flash.RELEASES["PSF-B04-GL"])
            self.assertIs(flash.donor(kind), flash.DONOR)

    def test_the_minis_release_is_its_own_models(self):
        from tools.autoflash import kinds
        self.assertEqual(flash.release(kinds.SONOFF_MINI),
                         flash.Release("3.8.1", flash.BD1_USER1, flash.BD1_USER2))

    def test_the_th_r2s_release_is_their_own_models(self):
        from tools.autoflash import kinds
        self.assertIs(flash.release(kinds.SONOFF_TH10R2), flash.release(kinds.SONOFF_TH16R2))
        self.assertEqual(flash.release(kinds.SONOFF_TH16R2),
                         flash.Release("3.6.3", flash.BHA_USER1, flash.BHA_USER2))

    def test_the_pow_r2s_release_is_its_own_models(self):
        from tools.autoflash import kinds
        self.assertEqual(flash.release(kinds.SONOFF_POWR2),
                         flash.Release("3.7.1", flash.B67_USER1, flash.B67_USER2))

    def test_the_first_pows_release_is_its_own_models_on_the_s26r2s_flash_made_larger(self):
        from tools.autoflash import kinds
        self.assertEqual(flash.release(kinds.SONOFF_POW),
                         flash.Release("2.6.1", flash.POW_USER1, flash.POW_USER2))
        self.assertIs(flash.donor(kinds.SONOFF_POW), flash.DONOR)
        self.assertEqual({kind.key for kind in kinds.EVERY if kind.stock_model in flash.CHIPS}, {"sonoff-pow"})

    def test_a_1_mb_flash_read_as_2_mb_is_taken_once_and_any_other_dump_as_it_is(self):
        one = donor()
        self.assertEqual(flash.one_flash(one * 2), one)
        other = one * 2
        other = other[:-1] + bytes([other[-1] ^ 1])
        for dump in (one, other, one * 3, one[:-1], b""):
            with self.subTest(len(dump)):
                self.assertEqual(flash.one_flash(dump), dump)

    def test_the_rf_bridges_release_is_its_own_models_on_the_s26r2s_flash(self):
        from tools.autoflash import kinds
        self.assertEqual(flash.release(kinds.SONOFF_RFBRIDGE433),
                         flash.Release("3.6.2", flash.BRA_USER1, flash.BRA_USER2))
        self.assertIs(flash.donor(kinds.SONOFF_RFBRIDGE433), flash.DONOR)

    def test_the_l1s_release_is_its_own_models_on_the_s26r2s_flash(self):
        from tools.autoflash import kinds
        self.assertEqual(flash.release(kinds.SONOFF_L1), flash.Release("3.4.3", flash.BTA_USER1, flash.BTA_USER2))
        self.assertIs(flash.donor(kinds.SONOFF_L1), flash.DONOR)

    def test_the_ifan04s_release_is_its_own_models_on_the_s26r2s_flash(self):
        from tools.autoflash import kinds
        self.assertEqual(flash.release(kinds.SONOFF_IFAN04),
                         flash.Release("3.6.1", flash.BFB_USER1, flash.BFB_USER2))
        self.assertIs(flash.donor(kinds.SONOFF_IFAN04), flash.DONOR)

    def test_the_basics_release_is_its_own_models_on_the_s26r2s_flash(self):
        # Not the S20's 3.8.2, though each app names both models.
        from tools.autoflash import kinds
        self.assertEqual(flash.release(kinds.SONOFF_BASIC), flash.Release("3.8.1", flash.ITA_USER1, flash.ITA_USER2))
        self.assertIs(flash.donor(kinds.SONOFF_BASIC), flash.DONOR)

    def test_the_rfs_release_is_the_basics_on_the_s26r2s_flash(self):
        from tools.autoflash import kinds
        self.assertIs(flash.release(kinds.SONOFF_RF), flash.release(kinds.SONOFF_BASIC))
        self.assertIs(flash.donor(kinds.SONOFF_RF), flash.DONOR)

    def test_a_device_with_no_app_published_for_its_model_is_refused(self):
        from tools.autoflash import kinds
        with mock.patch.object(flash.public_dump, "fetched", return_value=donor()):
            with self.assertRaises(SystemExit) as refused:
                flash.main(["--device", kinds.SONOFF_S60.key, "/nonexistent/flash.bin"])
        self.assertIn("no Sonoff firmware published for its model", str(refused.exception))
        status, _, _ = self.main_writing_nothing(["--device", "no-such-device"])
        self.assertEqual(status, 2)

    def test_with_trust_ca_it_writes_the_stubs_device(self):
        import tempfile
        fetched = {flash.DONOR.file: donor(), flash.PSF_USER1.file: CA_APP}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(flash.public_dump, "fetched", side_effect=lambda f: fetched[f.file]), \
                mock.patch("sys.stdout"):
            ca = Path(directory) / "ca.crt"
            ca.write_bytes(pem(STUB_DER))
            out = Path(directory) / "flash.bin"
            self.assertEqual(flash.main(["--trust-ca", str(ca), str(out)]), 0)
            self.assertEqual(out.read_bytes(), flash.built(donor(), CA_APP, ca_pem=pem(STUB_DER)))
            with mock.patch("sys.stderr"):
                self.assertEqual(flash.main(["--trust-ca"]), 2)

    def test_it_makes_a_readouts_copy_an_instances_device_fetching_nothing(self):
        from tests.espressif.test_esp8266_scrub import starting, with_app
        from tools.espressif import esp8266_scrub
        copy = esp8266_scrub.scrub(starting(with_app(flash.built(donor(), APP, flash.made_up(7)), flash.USER1), False))[0]
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(flash.public_dump, "fetched", side_effect=AssertionError("fetched")), \
                mock.patch("sys.stdout"):
            path, out = Path(directory) / "copy.bin", Path(directory) / "device.bin"
            path.write_bytes(copy)
            self.assertEqual(flash.main(["--instance", "3", "--readout", str(path), str(out)]), 0)
            self.assertEqual(out.read_bytes(), flash.from_readout(copy, flash.made_up(3)))
            self.assertEqual(flash.sealed_for(out.read_bytes()), (flash.made_up_mac(3), flash.emulated_flash_id(ONE_MB.size)))

    def test_it_says_which_chip_a_flash_is_sealed_for(self):
        with tempfile.TemporaryDirectory() as directory, mock.patch("builtins.print") as printed:
            path = Path(directory) / "flash.bin"
            path.write_bytes(flash.built(donor(), APP, flash.made_up(5)))
            self.assertEqual(flash.main(["--sealed-for", str(path)]), 0)
            printed.assert_called_once_with(f"{flash.made_up(5).mac}\n0x{flash.emulated_flash_id(ONE_MB.size):06x}")
            zeroed = bytearray(path.read_bytes())
            zeroed[esp8266_seal.AT:esp8266_seal.AT + stores.SECTOR] = b"\xff" * stores.SECTOR
            path.write_bytes(bytes(zeroed))
            self.assertEqual(flash.main(["--sealed-for", str(path)]), 1)
            self.assertIn("its chip seal holds no flash chip's id for its MAC", printed.call_args.args[0])
            self.assertEqual(flash.main(["--sealed-for", str(Path(directory) / "none.bin")]), 1)
            self.assertIn("none.bin: [Errno 2]", printed.call_args.args[0])

    def main_writing_nothing(self, args: list[str]) -> tuple[int, str, str]:
        """flash.main(args) in an empty folder, nothing fetched: its exit
        status and what it printed, once it is shown to have written nothing."""
        import contextlib
        import io
        import os
        out, err = io.StringIO(), io.StringIO()
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(flash.public_dump, "fetched", side_effect=AssertionError("fetched")), \
                mock.patch.object(flash, "OUT", Path(directory) / "default" / "flash.bin"), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            before = os.getcwd()
            os.chdir(directory)
            try:
                status = flash.main(args)
            finally:
                os.chdir(before)
            self.assertEqual(list(Path(directory).iterdir()), [], args)
        return status, out.getvalue(), err.getvalue()

    def test_help_prints_its_usage_and_writes_nothing(self):
        for option in ("--help", "-h"):
            status, out, _ = self.main_writing_nothing([option])
            self.assertEqual(status, 0, option)
            self.assertIn("flash.py [--instance N] [--device KEY] [--app USER1] --trust-ca CA [OUT]", out)

    def test_an_option_is_never_taken_for_the_flash_to_write(self):
        for args in (["--otp-mac"], ["--stub-device"], ["--otp-mac", "x"], ["--trust-ca", "ca.crt", "--help"],
                     ["--trust-ca", "ca.crt", "-o"], ["--home-wifi", "out.bin"], ["--flash"], ["-"],
                     ["--instance"], ["--instance", "x"], ["--instance", "256"], ["--instance", "1", "--instance", "2"],
                     ["--app"], ["--app", "--instance", "1"], ["--stub-device", "f.bin", "--instance"],
                     ["--device"], ["--device", "no-such-device"],
                     ["--stub-device", "f.bin", "x"], ["--readout"], ["--sealed-for"], ["--sealed-for", "f.bin", "x"],
                     ["--readout", "c.bin", "--app", "a.bin"], ["--readout", "c.bin", "--device", "sonoff-s20"],
                     ["--user2", "--user2"], ["--unprobed", "--unprobed"], ["--user2", "--app", "a.bin"],
                     ["--readout", "c.bin", "--user2"], ["out.bin", "--user2"]):
            status, _, err = self.main_writing_nothing(args)
            self.assertEqual(status, 2, args)
            self.assertIn("flash.py [--instance N] [--device KEY] [--app USER1] --trust-ca CA [OUT]", err)

    def test_the_pinned_files_are_flashdumps_at_public_dumps_commit(self):
        for published in (flash.DONOR, flash.PSF_USER1, flash.PSF_USER2, flash.PSA_USER1, flash.PSA_USER2,
                          flash.ITA_USER1, flash.ITA_USER2,
                          flash.B04_USER1, flash.B04_USER2, flash.BD1_USER1, flash.BD1_USER2,
                          flash.BHA_USER1, flash.BHA_USER2, flash.BRA_USER1, flash.BRA_USER2,
                          flash.BFB_USER1, flash.BFB_USER2,
                          flash.DUALR2_DONOR, flash.BASICR2_DONOR, flash.MINIR2_DONOR, flash.TH_DONOR):
            self.assertIn(flash.public_dump.COMMIT, published.url)
            self.assertTrue(published.url.endswith(published.file))
            self.assertRegex(published.sha256, r"^[0-9a-f]{64}$")


if __name__ == "__main__":
    unittest.main()

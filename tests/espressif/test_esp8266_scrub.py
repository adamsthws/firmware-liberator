"""esp8266_scrub.py: an ESP8266 Sonoff's flash, with a made-up identity built
in by the emulator's own flash builder (from the synthetic donor its tests
use), anonymised before it is sent - and searched for that identity in
every form it could be kept in. Synthetic files: nothing fetched."""

import base64
import hashlib
import json
import unittest
from unittest import mock

from tests.espressif.emulator.esp8266.test_flash import APP, donor
from tests.espressif.test_esp8266_identity import S20_SAVED_ENTITIES
from tests.espressif.test_esp8266_image import ea_image
from tests.espressif.test_esp8266_stores import FALSE_KEY, KEY, app
from tools.autoflash import anonymise, helper_protocol, kinds, names, run_record
from tools.beken import aes
from tools.autoflash.routes.esp8266 import images, sonoff
from tools.espressif import (esp8266_boot, esp8266_identity, esp8266_image, esp8266_scrub as scrub, esp8266_seal,
                             esp8266_stores as stores, sonoff_identity)
from tools.espressif.emulator.esp8266 import flash as emulator_flash

# The emulator's made-up identity for its instance 7, its account's key and
# its home Wi-Fi: what the copy must not hold.
IDENTITY = emulator_flash.made_up(7)
MAC = bytes.fromhex(IDENTITY.mac.replace(":", ""))
SSID, PASSWORD = emulator_flash.public_dump.HOME_WIFI
ROUTER = "12:34:56:0f:0e:0d"
ACCOUNT = emulator_flash.account_key(IDENTITY)
# What tells this tool's installer from Sonoff's app: its app description.
INSTALLER = (sonoff.APP_DESC_MAGIC.ljust(sonoff.APP_DESC_PROJECT_AT, b"\0") + sonoff.HELPER_PROJECT).ljust(0x40, b"\0")
# A stale copy of the settings, marked gone, from a network before.
OLD_SSID, OLD_PASSWORD = "older-network", "older-made-up-password"
FLASH_ID = emulator_flash.emulated_flash_id(scrub.LAYOUT.size)
# Another 1 MB flash chip's JEDEC id, as a real device's seal may hold: not
# the emulated flash's.
OTHER_FLASH_ID = 0x144051


def device() -> bytes:
    """A Sonoff S20's flash as the emulator builds it, for instance 7, and
    what else a device's flash may hold: its router's MAC in its settings,
    a stale record, the helper's run record and Wi-Fi sector, the helper in
    user2, the PMK in the SDK's parameters, and copies of the identity in
    other forms where nothing names them."""
    out = bytearray(emulator_flash.built(donor(), APP, IDENTITY))
    settings = stores.read(stores.current(bytes(out), stores.SETTINGS), KEY)
    settings.update(staBssid=ROUTER, staBssidSet=1, sapPwd="12345678", timers=[{"name": f"lamp {IDENTITY.deviceid}"}],
                    counter=48271)
    for at in stores.SETTINGS:
        out[at:at + stores.SECTOR] = stores.written(settings, KEY)
    stale = bytearray(stores.written({**settings, "staSsid": OLD_SSID, "staPwd": OLD_PASSWORD}, KEY))
    stale[0] = 0
    out[0x7B000:0x7C000] = stale
    user2 = esp8266_boot.layout(bytes(out)).user2
    helper = ea_image(irom=INSTALLER)
    out[user2:user2 + len(helper)] = helper
    record = run_record.Record(kind="sonoff-s20", firmware="tasmota", chip="esp8266", flash_size=0x100000,
                               mac_sha256=run_record.mac_sha256(IDENTITY.mac), run="r", begun="b")
    out[images.RECORD_AT:images.RECORD_AT + run_record.SECTOR] = run_record.encode(record, 1)
    wifi = helper_protocol.wifi_sector(SSID, PASSWORD)
    out[images.TAIL_END - len(wifi):images.TAIL_END] = wifi
    pmk = hashlib.pbkdf2_hmac("sha1", PASSWORD.encode(), SSID.encode(), 4096, 32)
    params = esp8266_boot.live_params(bytes(out))
    out[params + 0x100:params + 0x120] = pmk
    extra = (IDENTITY.mac.upper().encode() + b" " + base64.b64encode(IDENTITY.deviceid.encode()) + b" "
             + IDENTITY.apikey.encode().hex().encode() + b" " + MAC[::-1])
    out[0x7A100:0x7A100 + len(extra)] = extra
    return with_app(bytes(out), esp8266_boot.USER1)   # its app ending in its CRC, as Sonoff's do


def forms_of(value: str) -> list[bytes]:
    raw = value.encode()
    return [raw, raw.hex().encode(), raw.hex().upper().encode(), base64.b64encode(raw),
            json.dumps(value)[1:-1].encode()]


def identity_left(flash: bytes) -> list[str]:
    """Every form of the made-up identity `flash` holds outside the app in
    user1, which is Sonoff's published code."""
    app = range(esp8266_boot.USER1, esp8266_boot.USER1 + len(APP))
    def found(needle: bytes) -> bool:
        at = flash.find(needle)
        while at >= 0:
            if at not in app:
                return True
            at = flash.find(needle, at + 1)
        return False
    values = [IDENTITY.deviceid, IDENTITY.apikey, ACCOUNT, SSID, PASSWORD, OLD_SSID, OLD_PASSWORD]
    left = [value for value in values if any(map(found, forms_of(value)))]
    for mac in (IDENTITY.mac, ROUTER):
        raw = bytes.fromhex(mac.replace(":", ""))
        texts = {mac, mac.upper(), mac.replace(":", "-"), mac.replace(":", ""), mac.replace(":", "").upper(),
                 mac.replace(":", "")[6:], mac.replace(":", "")[6:].upper()}
        if any(map(found, [raw, raw[::-1], bytes([raw[0] | 2]) + raw[1:], *(t.encode() for t in texts),
                           run_record.mac_sha256(mac).encode()])):
            left.append(mac)
    if found(hashlib.pbkdf2_hmac("sha1", PASSWORD.encode(), SSID.encode(), 4096, 32)):
        left.append("the PMK")
    return left + [f"a record's {value}" for value in values + [IDENTITY.mac, ROUTER]
                   if any(value.encode() in plain for plain in decrypted(flash))]


def decrypted(flash: bytes) -> list[bytes]:
    """Every sector's body decrypted under the stores' key, whatever its
    header says: the AES form of anything a record held."""
    out = []
    for at in range(0, len(flash), stores.SECTOR):
        _, _, length = stores.HEADER.unpack_from(flash, at)
        if 16 <= length < stores.SECTOR and not length % 16:
            body = flash[at + stores.HEADER.size:at + stores.HEADER.size + length]
            out.append(_plain(body))
    return out


def _plain(body: bytes) -> bytes:
    try:
        return aes.cbc_decrypt(KEY, stores.IV, body)
    except ValueError:
        return b""


class ScrubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = device()
        cls.after, cls.changed = scrub.scrub(cls.before, macs=[IDENTITY.mac], values=[IDENTITY.deviceid])

    def test_the_device_holds_its_identity_before(self):
        self.assertEqual(identity_left(self.before), [
            IDENTITY.deviceid, IDENTITY.apikey, SSID, PASSWORD, IDENTITY.mac, "the PMK",
            *(f"a record's {value}" for value in (IDENTITY.deviceid, IDENTITY.apikey, ACCOUNT, SSID, PASSWORD,
                                                  OLD_SSID, OLD_PASSWORD, IDENTITY.mac, ROUTER))])

    def test_none_of_its_identity_is_left_in_any_form(self):
        self.assertEqual(identity_left(self.after), [])
        self.assertGreater(self.changed, 10)

    def test_its_stores_still_read_made_up_and_its_crcs_hold(self):
        for copies in (stores.SETTINGS, stores.FACTORY):
            for at in copies:
                self.assertEqual(stores.current(self.after, (at, at)), self.after[at:at + stores.SECTOR])
        settings = stores.read(self.after[0x79000:0x7A000], KEY)
        factory = stores.read(self.after[0xFA000:0xFB000], KEY)
        made = scrub.MADE_UP_MAC
        self.assertEqual((factory["deviceid"], factory["sta_mac"], factory["device_model"]),
                         ("1000000000", made, "PSF-B01-GL"))
        self.assertEqual((settings["staSsid"], settings["staPwd"]), ("*" * len(SSID), "*" * len(PASSWORD)))
        self.assertEqual((settings["staBssid"], settings["sapSsid"]), (scrub.MADE_UP_ROUTER, "ITEAD-1000000000"))
        self.assertEqual(settings["distorHost"], emulator_flash.rewrite_nvs.DISPATCH[0])   # eWeLink's, kept
        self.assertEqual(settings["timers"], [{"name": "l000 0000000000"}])   # a field not known: made up
        self.assertEqual(settings["counter"], 40000)   # a number not known: made up, still a number
        self.assertEqual(settings["sapPwd"], scrub.SETUP_PASSWORD)

    def test_an_app_with_what_is_no_key_before_its_key_leaves_nothing_either(self):
        # Read under FALSE_KEY, no store would be, nor what is in it searched for.
        flash = bytearray(self.before)
        image = app(before=FALSE_KEY) + b"new app " * 100
        flash[esp8266_boot.USER1:esp8266_boot.USER1 + len(image)] = image
        out, _ = scrub.scrub(with_app(bytes(flash), esp8266_boot.USER1), macs=[IDENTITY.mac])
        self.assertEqual(identity_left(out), [])
        self.assertEqual(stores.read(stores.current(out, stores.SETTINGS), KEY)["staSsid"], "*" * len(SSID))

    def test_a_stale_record_is_erased_and_the_helpers_tail_cleared(self):
        self.assertEqual(self.after[0x7B000:0x7C000], b"\xff" * 0x1000)
        self.assertEqual(self.after[images.RECORD_AT:images.TAIL_END], b"\xff" * (images.TAIL_END - images.RECORD_AT))

    def test_the_timers_kept_over_a_restart_are_erased_on_every_device(self):
        # As 3.4.3 writes them (docs/espressif-research.md), clear JSON.
        timers = b'\x55\x00\x40\x00\x01\x00\x00\x00{"switch":"on","mode":1,"colorR":255}\0'
        flash = bytearray(self.before)
        flash[scrub.TIMERS.start:scrub.TIMERS.stop] = bytes(0x230) + timers + bytes(0x1000 - 0x230 - len(timers))
        out, _ = scrub.scrub(bytes(flash), macs=[IDENTITY.mac])
        self.assertEqual(out[scrub.TIMERS.start:scrub.TIMERS.stop], b"\xff" * 0x1000)
        self.assertEqual(out, scrub.scrub(self.before, macs=[IDENTITY.mac])[0], "nothing else changed")
        # Left, whatever is there, nothing is sent.
        with mock.patch.object(scrub, "_erased", return_value=0), self.assertRaisesRegex(scrub.Missed, "its timers"):
            scrub.scrub(bytes(flash), macs=[IDENTITY.mac])

    def test_no_app_reaches_the_timers(self):
        # An app in either slot, as long as Sonoff's updater writes one.
        user2 = esp8266_boot.layout(self.before).user2
        self.assertLessEqual(esp8266_boot.USER1 + scrub.STOCK_SLOT, scrub.TIMERS.start)
        self.assertLessEqual(scrub.TIMERS.stop, user2)

    def test_the_seal_is_made_for_the_made_up_mac_and_the_same_flash_chip(self):
        sector = self.after[esp8266_seal.AT:esp8266_seal.AT + 0x1000]
        self.assertTrue(esp8266_seal.binds(sector, esp8266_seal.chip_id(scrub.MADE_UP_MAC), FLASH_ID))
        before = self.before[esp8266_seal.AT:esp8266_seal.AT + 0x1000]
        self.assertEqual([a for a, (x, y) in enumerate(zip(before, sector)) if x != y],
                         [at for at in esp8266_seal.OFFSETS if before[at] != sector[at]])

    def test_the_params_hold_the_made_up_mac_and_the_boot_parameter_is_kept(self):
        made = bytes.fromhex(scrub.MADE_UP_MAC.replace(":", ""))
        for at in esp8266_boot.layout(self.after).params:
            place = at + esp8266_boot.PARAMS_STATION_MAC
            self.assertEqual(self.after[place:place + 6], made)
            self.assertEqual(self.after[at:at + 8], self.before[at:at + 8])
        self.assertIn(names.default_network(scrub.MADE_UP_MAC, "esp8266").encode(), self.after)

    def test_the_apps_and_boot_bin_are_untouched(self):
        user2 = esp8266_boot.layout(self.before).user2
        for at, size in ((0, 0x1000), (esp8266_boot.USER1, len(APP)), (user2, len(ea_image()))):
            self.assertEqual(self.after[at:at + size], self.before[at:at + size])

    def test_the_copy_is_sealed_for_the_chip_it_names_throughout(self):
        # What Sonoff's firmware reads as it starts names one chip, the
        # made-up MAC's with the device's flash chip: the copy starts there.
        made = bytes.fromhex(scrub.MADE_UP_MAC.replace(":", ""))
        self.assertEqual(emulator_flash.sealed_for(self.after), (made, FLASH_ID))
        for at in esp8266_boot.layout(self.after).params:
            self.assertEqual(self.after[at + esp8266_boot.PARAMS_STATION_MAC:at + esp8266_boot.PARAMS_STATION_MAC + 6],
                             made)
        for at in stores.FACTORY:
            self.assertEqual(stores.read(self.after[at:at + stores.SECTOR], KEY)["sta_mac"], scrub.MADE_UP_MAC)

    def test_the_copy_is_made_an_emulated_device(self):
        # A real device's copy keeps its own flash chip in its seal, which the
        # emulator's is not: made a device, it is sealed for the instance's chip.
        real = bytearray(self.after)
        real[esp8266_seal.AT:esp8266_seal.AT + 0x1000] = esp8266_seal.with_word(
            self.after[esp8266_seal.AT:esp8266_seal.AT + 0x1000], esp8266_seal.chip_id(scrub.MADE_UP_MAC) ^ OTHER_FLASH_ID)
        self.assertEqual(emulator_flash.sealed_for(bytes(real))[1], OTHER_FLASH_ID)
        # The made-up MAC as text where the scrub left it, in the factory record's own case: nobody's.
        text = bytearray(self.after)
        text[0x7A300:0x7A300 + len(scrub.MADE_UP_MAC)] = scrub.MADE_UP_MAC.encode()
        for copy in (self.after, bytes(real), bytes(text)):
            with self.subTest(flash_id=emulator_flash.sealed_for(copy)[1]):
                device = emulator_flash.from_readout(copy, emulator_flash.made_up(8))
                self.assertEqual(emulator_flash.sealed_for(device), (emulator_flash.made_up_mac(8), FLASH_ID))
                self.assertEqual(emulator_flash.stub_device(device)["staMac"], emulator_flash.made_up(8).mac)
                app = emulator_flash.readout_app(copy)   # its own, whole
                self.assertEqual(app, copy[esp8266_boot.USER1:esp8266_boot.USER1 + len(app)])
                self.assertEqual(device[esp8266_boot.USER1:esp8266_boot.USER1 + len(app)], app)
                user2 = esp8266_boot.layout(copy).user2
                self.assertEqual(device[user2:user2 + len(ea_image())], copy[user2:user2 + len(ea_image())])

    def test_a_copy_sealed_for_no_chip_or_with_no_sonoff_app_is_not_made_a_device(self):
        zeroed = bytearray(self.after)
        zeroed[esp8266_seal.AT:esp8266_seal.AT + 0x1000] = esp8266_seal.with_word(
            self.after[esp8266_seal.AT:esp8266_seal.AT + 0x1000], 0)
        with self.assertRaisesRegex(ValueError, "chip seal holds no flash chip's id for its MAC, 12:34:56:ab:cd:ef"):
            emulator_flash.sealed_for(bytes(zeroed))
        with self.assertRaisesRegex(SystemExit, "sealed for no chip"):
            emulator_flash.from_readout(bytes(zeroed))
        converted = bytearray(self.after)
        converted[esp8266_boot.USER1:esp8266_boot.USER1 + len(APP)] = b"\xff" * len(APP)
        with self.assertRaisesRegex(SystemExit, "holds no Sonoff app in user1"):
            emulator_flash.from_readout(bytes(converted))

    def test_a_seal_that_does_not_decode_has_its_word_zeroed(self):
        odd = bytearray(self.before)
        odd[esp8266_seal.AT + esp8266_seal.OFFSETS[0]] = 0x7F
        out, _ = scrub.scrub(bytes(odd))
        self.assertEqual(esp8266_seal.word(out[esp8266_seal.AT:esp8266_seal.AT + 0x1000]), 0)

    def test_a_field_missed_stops_it_loudly_naming_what_not_its_value(self):
        # Nothing replaced past the stores: the search after finds each copy left.
        with mock.patch.object(anonymise, "replace_all", return_value=0):
            with self.assertRaises(scrub.Missed) as raised:
                scrub.scrub(self.before)
        self.assertIn("deviceid", str(raised.exception))
        self.assertIn("a MAC", str(raised.exception))
        self.assertNotIn(IDENTITY.deviceid, str(raised.exception))
        with mock.patch.object(scrub, "_seal", return_value=0), self.assertRaisesRegex(scrub.Missed, "chip seal"):
            scrub.scrub(self.before)

    def kept(self, form: str) -> tuple[bytes, list[int]]:
        """The device's flash keeping the factory record as a conversion
        left it - "esphome", its bytes ending ESPHome's preferences at
        0xFB000 (esp8266_identity.esphome_settings); "tasmota", text in
        Tasmota's Rule3 in its current settings and an older copy below the
        helper's tail (esp8266_identity.tasmota_rule) - its factory stores
        torn, so
        they read nothing; and where each record begins."""
        factory = {"device_model": "PSA-B01-GL", "deviceid": IDENTITY.deviceid, "factory_apikey": IDENTITY.apikey,
                   "sta_mac": IDENTITY.mac, "sap_mac": IDENTITY.mac, "uiid": "6"}
        found = sonoff_identity.from_factory(factory)
        kept = bytearray(self.before)
        if form == "esphome":
            sectors = {esp8266_identity.SETTINGS_AT: esp8266_identity.esphome_settings(found, S20_SAVED_ENTITIES)}
        else:
            sectors = {at: esp8266_identity.tasmota_rule(bytes(stores.SECTOR), found)
                       for at in (esp8266_identity.SETTINGS_AT, 0xF4000)}
        for at, sector in sectors.items():
            kept[at:at + stores.SECTOR] = sector
        for at in stores.FACTORY:
            kept[at + stores.HEADER.size] ^= 0xFF
        return bytes(kept), sorted(kept_at.where.start for kept_at in sonoff_identity.whole_records(bytes(kept))
                                   if kept_at.where.start >= 0xF4000)

    def test_an_identity_a_conversion_kept_is_made_up_in_either_form_even_with_the_stores_torn(self):
        # Its id, key and MAC are found in the record itself, and the record
        # written again where it was, in its form, with them made up.
        for form, as_text, count in (("esphome", False, 1), ("tasmota", True, 2)):
            with self.subTest(form):
                kept, where = self.kept(form)
                self.assertEqual(len(where), count)
                out, _ = scrub.scrub(kept, macs=[IDENTITY.mac])
                self.assertEqual(identity_left(out), [])
                again = [found for found in sonoff_identity.whole_records(out) if found.where.start >= 0xF4000]
                self.assertEqual([(found.where.start, found.as_text) for found in again],
                                 [(at, as_text) for at in where])
                made = again[0].identity.factory
                self.assertEqual((made["device_model"], made["uiid"]), ("PSA-B01-GL", "6"))
                self.assertNotEqual(made["deviceid"], IDENTITY.deviceid)
                self.assertNotEqual(made["factory_apikey"], IDENTITY.apikey)
                self.assertNotIn(IDENTITY.mac, (made["sta_mac"], made["sap_mac"]))
                self.assertEqual(len(made["deviceid"]), len(IDENTITY.deviceid))

    def test_a_kept_identity_left_whole_with_a_value_taken_out_stops_it(self):
        # Its fields taken but the record not written again, nor spoilt by
        # the replacements, so whole: this family's search finds it.
        kept, where = self.kept("tasmota")
        self.assertIn(images.RECORD_AT - 0x1000 + 0xC00, where)
        taken = scrub.Taken()
        taken.value(IDENTITY.apikey, scrub.made_up(IDENTITY.apikey), "factory_apikey")
        self.assertIn(f"a kept Sonoff identity at 0x{where[0]:x}",
                      scrub.family_leftovers(kept, kept, taken, KEY, scrub.apps(kept)))
        # Not written again, the replacements spoil it: then it is erased.
        with mock.patch.object(scrub, "_kept_again", return_value=[]):
            out, _ = scrub.scrub(kept, macs=[IDENTITY.mac])
        for at in where:
            self.assertEqual(out[at:at + 512], b"\xff" * 512, hex(at))

    def test_a_kept_identity_not_whole_is_erased_with_what_holds_it_no_value_left(self):
        # Another identity than the stores' (instance 8's), so nothing but
        # the record names its values: none of them is left, in any form.
        other = emulator_flash.made_up(8)
        found = sonoff_identity.from_factory({"device_model": "PSA-B01-GL", "deviceid": other.deviceid,
                                              "factory_apikey": other.apikey, "sta_mac": other.mac,
                                              "sap_mac": other.mac, "uiid": "6"})
        record, text = sonoff_identity.to_record(found), sonoff_identity.to_text(found)
        damaged, damaged_text = bytearray(record), bytearray(text)
        damaged[-3] ^= 1
        damaged_text[20] = ord("A") if damaged_text[20] != ord("A") else ord("B")
        esphome, rule3 = range(0xFB000, 0xFB200), range(0xF4C00, 0xF4E00)
        esp32 = sonoff_identity.to_record(sonoff_identity.from_account(
            {"deviceid": other.deviceid, "devicekey": other.apikey, "extra": {"model": "S60TPF", "uiid": 190}},
            ("disp.example.test", 443), encrypted=False))
        cases = {
            # A body changed, its CRC no longer good: in ESPHome's preferences.
            "damaged body": (0xFB200 - len(record), bytes(damaged), esphome),
            # Torn: its header says more than is there, to the end of
            # ESPHome's preferences (past them: refused, not erased).
            "torn tail": (0xFB200 - len(record), record[:-10], esphome),
            # Its text changed, in Rule3 of an older copy of Tasmota's settings.
            "damaged text": (rule3.start, bytes(damaged_text), rule3),
            # Its text without its prefix, three bytes into Rule3.
            "unprefixed base64": (rule3.start + 3, text[len(sonoff_identity.TEXT_PREFIX):], rule3),
            # An ESP32's record, which no ESP8266 keeps, whole: its sector.
            "an esp32's": (0xF5000, esp32, range(0xF5000, 0xF6000)),
            # Elsewhere: its sector.
            "elsewhere": (0x7A400, bytes(damaged), range(0x7A000, 0x7B000)),
        }
        values = [other.deviceid, other.apikey, other.mac, other.mac.replace(":", "")]
        for name, (at, data, held) in cases.items():
            with self.subTest(name):
                flash = bytearray(self.before)
                flash[at:at + len(data)] = data
                if name == "an esp32's":   # whole, its values are taken, wherever else they are
                    flash[0x7A800:0x7A800 + len(other.deviceid)] = other.deviceid.encode()
                out, _ = scrub.scrub(bytes(flash), macs=[IDENTITY.mac])
                left = [value for value in values for form in anonymise.text_forms(value.encode()) if form in out]
                self.assertEqual(left, [])
                self.assertEqual(identity_left(out), [])
                self.assertEqual(out[held.start:held.stop], b"\xff" * len(held))
                self.assertEqual(scrub.traces(out, scrub.apps(out)), [])
                if held.stop <= 0xFB200 and held.start >= 0xFB000:
                    self.assertEqual(out[0xFB200:0xFC000], self.before[0xFB200:0xFC000], "the rest of it kept")

    def test_a_trace_of_one_left_stops_it(self):
        out = bytearray(scrub.scrub(self.before)[0])
        for trace in (b"SonoffID", b"SonoffID:", base64.urlsafe_b64encode(b"SonoffID\x02\x00")[:10]):
            with self.subTest(trace=trace):
                copy = bytearray(out)
                copy[0x7A900:0x7A900 + len(trace)] = trace
                self.assertIn("a kept Sonoff identity, not whole or an ESP32's, at 0x7a900",
                              scrub.family_leftovers(bytes(copy), self.before, scrub.Taken(), KEY,
                                                     scrub.apps(self.before)))

    def test_what_holds_a_trace_is_never_erased_where_the_device_needs_it_nor_past_it(self):
        # Refused, nothing sent, rather than erased: the app's last sector, a
        # bare magic just past its end; the chip seal's sector; and a record
        # whose header's length is garbage, which would run on into the
        # radio's init data at 0xFC000 - each bounded where it is, by
        # erasing what is untouched elsewhere.
        app = scrub.apps(self.before)[0]
        self.assertTrue(app.stop % stores.SECTOR, "the app ends within its last sector")
        header = sonoff_identity.HEADER.pack(sonoff_identity.MAGIC, 2, 16, 0)
        cases = {
            "the app's last sector": (app.stop, header, f"the app at 0x{app.start:x}"),
            "the seal's sector": (0xF8020, header, "the chip seal's sector"),
            "a garbage length": (0xFB800, sonoff_identity.HEADER.pack(sonoff_identity.MAGIC, 2, 0xFFFF, 0),
                                 "runs on past what would hold it"),
        }
        for name, (at, data, said) in cases.items():
            with self.subTest(name):
                flash = bytearray(self.before)
                flash[at:at + len(data)] = data
                with self.assertRaisesRegex(scrub.Missed, said):
                    scrub.scrub(bytes(flash), macs=[IDENTITY.mac])
                with self.assertRaises(scrub.Missed):
                    scrub._traces_erased(bytearray(flash), scrub.apps(self.before))

    def test_a_text_record_reaches_as_far_as_its_text_though_it_begins_with_the_magic(self):
        # Not as far as the bytes after "SonoffID" say, read as a header.
        kept, where = self.kept("tasmota")
        whole = next(found.where for found in sonoff_identity.whole_records(kept) if found.where.start == where[0])
        for trace in (sonoff_identity.MAGIC, sonoff_identity.TEXT_PREFIX):
            with self.subTest(trace=trace):
                self.assertEqual(scrub._extent(kept, where[0], trace), whole)

    def test_stores_it_cannot_read_stop_it(self):
        without = bytearray(self.before)
        without[esp8266_boot.USER1:esp8266_boot.USER1 + len(APP)] = b"\xff" * len(APP)
        with self.assertRaisesRegex(scrub.Missed, "key"):
            scrub.scrub(bytes(without))


def on_map(flash: bytes, size_map: int) -> bytes:
    """`flash` as it would be on a flash of size map `size_map`: the header
    naming it, the sectors the map keeps at its end - the init data, the SDK's
    parameters, their flag - moved there, and the rest erased."""
    was, at = esp8266_boot.layout(flash), esp8266_boot.layout_of(size_map)
    out = bytearray(flash[:was.init_data].ljust(at.size, b"\xff")[:at.size])
    out[at.init_data:at.size] = flash[was.init_data:was.size]
    out[3] = size_map << 4 | flash[3] & 0xF
    return bytes(out)


class LayoutTests(unittest.TestCase):
    """Only a whole flash laid out as every kind's is scrubbed."""

    @classmethod
    def setUpClass(cls):
        cls.flash = device()

    def test_every_kinds_layout_is_the_one_scrubbed(self):
        for kind in kinds.EVERY:
            if kind.family == "esp8266":
                self.assertEqual(images.LAYOUTS[kind.layout], scrub.LAYOUT, kind.key)

    def test_a_larger_flash_is_refused_whole_and_cut_short(self):
        # What Sonoff's firmware keeps above the first megabyte: nothing here takes it out.
        whole = with_codes(on_map(self.flash, 4), 0x103000, b"an energy history")
        with self.assertRaisesRegex(scrub.Missed, "laid out for 4,194,304 bytes"):
            scrub.scrub(whole)
        for size in (0x200000, 0x100000):
            with self.subTest(size=size), self.assertRaisesRegex(
                    scrub.Missed, f"is {size:,} bytes, not the 4,194,304 its start-up code says"):
                scrub.scrub(whole[:size])

    def test_every_other_map_is_refused_and_a_header_that_names_none(self):
        for size_map in esp8266_boot.SIZE_MAPS:
            flash = on_map(self.flash, size_map)
            if esp8266_boot.layout(flash) == scrub.LAYOUT:
                self.assertEqual(flash, self.flash)
                continue
            with self.subTest(size_map=size_map), self.assertRaisesRegex(scrub.Missed, "is laid out for"):
                scrub.scrub(flash)
        for what, header in (("no such map", b"\xe9\x03\x03\x70"), ("no boot loader", b"\xff" * 4)):
            with self.subTest(what), self.assertRaisesRegex(scrub.Missed, "does not say how its memory is laid out"):
                scrub.scrub(with_codes(self.flash, 0, header))

    def test_a_copy_is_as_long_as_the_flash(self):
        self.assertEqual(len(scrub.scrub(self.flash)[0]), len(self.flash))


# The SDK's own Wi-Fi, another network than the stores': the station's, with
# its BSSID and PMK, and two the SDK keeps besides, one with a name and a
# password too short to look for anywhere else.
SDK_SSID, SDK_PASSWORD, SDK_ROUTER = b"sdk-own-network", b"sdk-made-up-secret", "12:34:56:0a:0b:0c"
SAVED = ((b"saved-network", b"saved-made-up-pw"), (b"Hm", b"pw1"))
# Where Sonoff's versions up to 3.0.1 leave the PMK again.
SDK_SAVED_PMK = 0x3E4


def with_sdk_wifi(flash: bytes) -> bytes:
    """`flash` with the SDK's Wi-Fi in both parameter copies, as NONOS SDK 2.x
    keeps it (esp8266_scrub.SDK_STATION, SDK_SAVED)."""
    out = bytearray(flash)
    station, *saved = (scrub.SDK_STATION, *scrub.SDK_SAVED)
    pmk = hashlib.pbkdf2_hmac("sha1", SDK_PASSWORD, SDK_SSID, 4096, 32)
    for params in esp8266_boot.layout(flash).params:
        for network, (name, password) in zip((station, *saved), ((SDK_SSID, SDK_PASSWORD), *SAVED)):
            out[params + network.length:params + network.length + 4] = len(name).to_bytes(4, "little")
            out[params + network.name:params + network.name + 32] = name.ljust(32, b"\0")
            out[params + network.password:params + network.password + 64] = password.ljust(64, b"\0")
        out[params + scrub.SDK_BSSID - 1:params + scrub.SDK_BSSID + 6] = b"\1" + bytes.fromhex(SDK_ROUTER.replace(":", ""))
        for at in (scrub.SDK_PMK, SDK_SAVED_PMK):
            out[params + at:params + at + 32] = pmk
    return bytes(out)


class SdkWifiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.before = with_sdk_wifi(device())
        cls.after, _ = scrub.scrub(cls.before)

    def test_the_sdks_own_network_is_taken_out_wherever_it_is(self):
        pmk = hashlib.pbkdf2_hmac("sha1", SDK_PASSWORD, SDK_SSID, 4096, 32)
        router = bytes.fromhex(SDK_ROUTER.replace(":", ""))
        for value in (SDK_SSID, SDK_PASSWORD, *SAVED[0], pmk, router):
            self.assertEqual((value in self.before, value in self.after), (True, False), value)

    def test_its_fields_are_starred_whatever_their_length(self):
        for params in esp8266_boot.layout(self.after).params:
            for network, (name, password) in zip(scrub.SDK_SAVED, SAVED):
                at = params + network.name
                self.assertEqual(self.after[at:at + 32], (b"*" * len(name)).ljust(32, b"\0"))
                at = params + network.password
                self.assertEqual(self.after[at:at + 64], (b"*" * len(password)).ljust(64, b"\0"))
            self.assertEqual(self.after[params + scrub.SDK_PMK:params + scrub.SDK_PMK + 32], bytes(32))

    def test_the_pmks_field_is_zeroed_whatever_it_holds(self):
        # A PMK no name and password here make, so found by its place alone.
        flash = bytearray(self.before)
        for params in esp8266_boot.layout(self.before).params:
            flash[params + scrub.SDK_PMK:params + scrub.SDK_PMK + 32] = bytes(range(0xA0, 0xC0))
        after, _ = scrub.scrub(bytes(flash))
        for params in esp8266_boot.layout(after).params:
            self.assertEqual(after[params + 0x78:params + 0x98], bytes(32))

    def test_an_sdk_network_left_stops_it(self):
        with mock.patch.object(scrub, "_sdk_wifi", return_value=0), self.assertRaisesRegex(scrub.Missed, "SDK"):
            scrub.scrub(self.before)


class StoreAreaTests(unittest.TestCase):
    def test_a_store_sector_it_cannot_read_is_erased(self):
        odd = bytearray(device())
        odd[0x78000:0x78010] = b"\x01\x00\x00" + b"not a record" + b"\0"   # a header that is no record's
        other = bytes(range(100, 132))   # a record under a key the app does not carry
        odd[0xF9000:0xFA000] = stores.written({"deviceid": IDENTITY.deviceid}, other)
        out, _ = scrub.scrub(bytes(odd))
        for at in (0x78000, 0xF9000):
            self.assertEqual(out[at:at + stores.SECTOR], b"\xff" * stores.SECTOR, hex(at))

    def test_a_store_sector_left_unread_stops_it(self):
        flash = device()
        out = bytearray(scrub.scrub(flash)[0])
        out[0xFA000:0xFA010] = b"\x07" * 16
        self.assertIn("a store at 0xfa000 that does not read",
                      scrub.leftovers(bytes(out), flash, scrub.Taken(), KEY, scrub.apps(flash)))


class EscapedTests(unittest.TestCase):
    def test_a_copy_escaped_longer_than_what_replaces_it_keeps_the_flash_its_size(self):
        # A password whose JSON-escaped copy is longer than its stars' (a
        # non-ASCII letter, escaped \\u00e9): starred in place, not shrunk.
        password = "caf\u00e9-made-up-secret".encode()
        out = bytearray(device())
        params = esp8266_boot.layout(bytes(out)).params[0]
        at = params + scrub.SDK_STATION.password
        out[at:at + 64] = password.ljust(64, b"\0")
        escaped = json.dumps(password.decode())[1:-1].encode()
        out[0x7A200:0x7A200 + len(escaped)] = escaped
        after, _ = scrub.scrub(bytes(out))
        self.assertEqual(len(after), len(out))
        self.assertNotIn(escaped, after)


# An owner's name for a device or a network, in several scripts.
NAMES = ("客厅的灯", "Кухня", "Σαλόνι", "éàüß", "غرفة")


class AnyScriptTests(unittest.TestCase):
    """A name with no ASCII letter in it, in a setting not known: made up as
    any other is."""

    def test_a_name_in_a_setting_not_known_is_made_up_and_every_copy_of_it(self):
        flash = bytearray(device())
        settings = stores.read(stores.current(bytes(flash), stores.SETTINGS), KEY)
        settings.update({f"name{n}": name for n, name in enumerate(NAMES)}, channels=list(NAMES), lanPwd=NAMES[0])
        for at in stores.SETTINGS:
            flash[at:at + stores.SECTOR] = stores.written(settings, KEY)
        copies = b"|".join(form for name in NAMES for form in anonymise.text_forms(name.encode()))
        flash[0x7A200:0x7A200 + len(copies)] = copies
        out, _ = scrub.scrub(bytes(flash))
        made = stores.read(stores.current(out, stores.SETTINGS), KEY)
        zeros = ["0" * len(name.encode()) for name in NAMES]
        self.assertEqual([made[f"name{n}"] for n in range(len(NAMES))], zeros)
        self.assertEqual((made["channels"], made["lanPwd"]), (zeros, zeros[0]))
        for name in NAMES:
            for form in anonymise.text_forms(name.encode()):
                self.assertNotIn(form, out)

    def test_one_left_in_a_record_stops_it(self):
        # Within the record it is JSON-escaped, and the record encrypted.
        flash = device()
        out = bytearray(scrub.scrub(flash)[0])
        settings = stores.read(stores.current(bytes(out), stores.SETTINGS), KEY)
        for name in NAMES:
            with self.subTest(name):
                taken = scrub.Taken()
                taken.value(name, scrub.made_up(name), "a name")
                out[0x79000:0x7A000] = stores.written({**settings, "other": name}, KEY)
                self.assertIn("a store's record at 0x79000",
                              scrub.family_leftovers(bytes(out), flash, taken, KEY, scrub.apps(flash)))

    def test_one_in_an_identity_a_conversion_kept_is_not_sent(self):
        for name in NAMES:
            with self.subTest(name):
                factory = {"device_model": "PSA-B01-GL", "deviceid": IDENTITY.deviceid, "factory_apikey": IDENTITY.apikey,
                           "sta_mac": IDENTITY.mac, "sap_mac": IDENTITY.mac, "uiid": "6", "name": name}
                flash = bytearray(device())
                at = esp8266_identity.SETTINGS_AT
                flash[at:at + stores.SECTOR] = esp8266_identity.esphome_settings(sonoff_identity.from_factory(factory),
                                                                                S20_SAVED_ENTITIES)
                out, _ = scrub.scrub(bytes(flash), macs=[IDENTITY.mac])
                for form in anonymise.text_forms(name.encode()):
                    self.assertNotIn(form, out)
                self.assertEqual(identity_left(out), [])


# A radio code an RF bridge learnt, made up.
CODE = "2F4A01660483ABC123"
RAW = bytes.fromhex(CODE)
SEEN = b"\xff" * 4 + b"\1" + CODE.encode() + b"\0" + bytes(20 * 63 + 2)
# Each shape a code may be kept in, and where: as Sonoff's 3.6.2 was seen to
# (0x7C000, a flag, 18 digits and a 0), and others nobody has seen.
SHAPES = {
    "as seen": (0x7C000, SEEN), "as seen, the second copy": (0x7D000, SEEN),
    "another flag": (0x7C000, SEEN.replace(b"\1", b"\2")),
    "no 0 after": (0x7C000, SEEN[:23] + b"\1" + SEEN[24:]),
    "cut short": (0x7C000, SEEN[:20] + b"\xff" * 40), "raw": (0x7C004, RAW),
    "separated": (0x7C004, b"2F4A,0166,0483,ABC123"),
    "json": (0x7C004, b'{"rfChl":0,"rfVal":"' + CODE.encode() + b'"}'),
    "not hexadecimal": (0x7C004, b"\1" + CODE[:-1].encode() + b"G\0"),
    **{f"as seen at 0x{at:x}": (at, SEEN) for at in (0x7A000, 0x7B000, 0x7E000, 0x7F000, 0x80000)},
    # After each app, and in the settings of a Tasmota it ran before (rf_code).
    "after the app": (0x70000, RAW), "after the second app": (0xC0000, SEEN), "tasmota's settings": (0xF7800, RAW), "tasmota's last": (0xFB800, RAW),
    "the seal's filler": (0xF8200, RAW),
}


def with_codes(flash: bytes, at: int, data: bytes) -> bytes:
    return flash[:at] + data + flash[at + len(data):]


def with_app(flash: bytes, at: int, sound: bool = True) -> bytes:
    """`flash`, the app at `at` in it ending in its own CRC, or in another."""
    app = flash[at:at + esp8266_image.ea_size(flash, at)]
    word = esp8266_image.sealed(app)[-4:]
    return with_codes(flash, at + len(app) - 4, word if sound else bytes([word[0] ^ 1]) + word[1:])


def starting(flash: bytes, user2: bool) -> bytes:
    """`flash` set to start user2, or user1, as Sonoff's updater leaves it."""
    at = esp8266_boot.live_params(flash)
    return with_codes(flash, at, esp8266_boot.normal(bytes([0, 0x87]) + flash[at + 2:at + 8], user2))


class RfBridgeTests(unittest.TestCase):
    """A flash of Sonoff's RF bridge: whatever may hold a radio code erased,
    whatever its shape."""

    @classmethod
    def setUpClass(cls):
        plain = starting(device(), user2=False)
        user2 = esp8266_boot.layout(plain).user2
        named = ea_image(irom=b"PSF-BRA-GL\0\0" + b"\x11" * 0x100)
        settled = bytearray(plain)
        for at in stores.FACTORY:
            settled[at:at + stores.SECTOR] = stores.written(
                {**stores.read(plain[at:at + stores.SECTOR], KEY), "device_model": "PSF-BRA-GL"}, KEY)
        kept = sonoff_identity.from_factory({"device_model": "PSF-BRA-GL", "deviceid": IDENTITY.deviceid,
                                             "factory_apikey": IDENTITY.apikey, "sta_mac": IDENTITY.mac})
        # Each way of telling the model alone: the flash, and what the readout says.
        cls.told = {
            "the kind it was read out as": (plain, "PSF-BRA-GL"),
            "an app in user2": (with_codes(plain, user2, named), "PSA-B01-GL"),
            "an app in user1, not whole": (with_codes(plain, 0x3000, b"PSF-BRA-GL\0\0"), ""),
            "the factory record": (bytes(settled), ""),
            # Its text in Tasmota's Rule3, so the model's name is nowhere in the flash as it is.
            "an identity a conversion kept": (with_codes(plain, 0xF4000, esp8266_identity.tasmota_rule(
                bytes(stores.SECTOR), kept)), ""),
        }
        cls.plain = plain

    def test_a_code_in_any_shape_is_erased_however_the_model_is_told(self):
        # Every shape on the first; how the model is told changes only whether any is erased, so two on the rest.
        first, *_others = self.told
        for how, (flash, model) in self.told.items():
            for shape in SHAPES if how == first else ("as seen", "tasmota's settings"):
                at, data = SHAPES[shape]
                with self.subTest(how=how, shape=shape):
                    out, _ = scrub.scrub(with_codes(flash, at, data), macs=[IDENTITY.mac], model=model)
                    held = out[at:at + len(data)]
                    self.assertEqual(bytes(b for i, b in enumerate(held, at - esp8266_seal.AT)
                                           if i not in esp8266_seal.OFFSETS).strip(b"\xff"), b"")
                    self.assertEqual(out[0x7A000:0x81000], b"\xff" * 0x7000)
                    self.assertNotIn(CODE[:10].encode(), out)
                    self.assertNotIn(RAW, out)

    def test_nothing_it_needs_is_erased(self):
        for how, (flash, model) in self.told.items():
            with self.subTest(how):
                out, _ = scrub.scrub(flash, macs=[IDENTITY.mac], model=model)
                code = scrub.apps(flash)
                self.assertEqual(len(code), 2)
                for area in (range(0x1000), *code):
                    self.assertEqual(out[area.start:area.stop], flash[area.start:area.stop])
                self.assertEqual(emulator_flash.sealed_for(out),
                                 (bytes.fromhex(scrub.MADE_UP_MAC.replace(":", "")), FLASH_ID))
                for at in stores.SECTORS:
                    self.assertTrue(stores.sound(out[at:at + stores.SECTOR]))
                self.assertEqual(out[0xFC000:0xFD000], flash[0xFC000:0xFD000])
                self.assertEqual(identity_left(out), [])

    def test_a_code_found_is_replaced_in_what_is_kept(self):
        flash = bytearray(with_codes(self.plain, 0x7C000, SEEN))
        params = esp8266_boot.layout(bytes(flash)).params[0]
        for at, form in ((0x600, CODE.encode()), (0x640, CODE.lower().encode()), (0x680, RAW)):
            flash[params + at:params + at + len(form)] = form
        out, _ = scrub.scrub(bytes(flash), model="PSF-BRA-GL")
        self.assertEqual(out[params + 0x600:params + 0x612], b"2" + b"0" * 17)
        self.assertEqual(out[params + 0x640:params + 0x652], b"2" + b"0" * 17)
        self.assertEqual(out[params + 0x680:params + 0x689], b"\x20" + bytes(8))

    def test_anything_left_where_a_code_may_be_stops_it_whatever_was_found(self):
        for shape, (at, data) in SHAPES.items():
            with self.subTest(shape), mock.patch.object(scrub, "_erased", return_value=0), \
                    self.assertRaisesRegex(scrub.Missed, "may keep its owner's in, in clear"):
                scrub.scrub(with_codes(scrub.scrub(self.plain, model="PSF-BRA-GL")[0], at, data), model="PSF-BRA-GL")

    def test_the_factory_record_and_a_kept_identity_name_the_model_where_nothing_else_does(self):
        for how in ("the factory record", "an identity a conversion kept"):
            self.assertNotIn(b"PSF-BRA-GL", self.told[how][0], how)

    def test_only_the_settings_known_are_written_again(self):
        # A code in a setting's name, or spelt one character or one flag at a time.
        unknown = {f"rf{CODE}": 1, "digits": list(CODE), "bits": [True, False] * 36, "remotes": {CODE: "gate"}}
        flash, known = bytearray(self.plain), {}
        for at in stores.SECTORS:
            record = stores.read(flash[at:at + stores.SECTOR], KEY)
            known[at] = [name for name in record if name in scrub.STORE_FIELDS]
            flash[at:at + stores.SECTOR] = stores.written({**record, **unknown}, KEY)
        out, _ = scrub.scrub(bytes(flash), model="PSF-BRA-GL")
        for at in stores.SECTORS:
            self.assertEqual(list(stores.read(out[at:at + stores.SECTOR], KEY)), known[at], hex(at))
        with mock.patch.object(scrub, "_known", side_effect=lambda fields: fields):
            left, _ = scrub.scrub(bytes(flash), model="PSF-BRA-GL")
        named = [f"a store's record at 0x{at:x}" for at in stores.SECTORS]
        for room, found in (([range(0x7A000, 0x7B000)], named), ([], [])):   # an RF bridge's, another model's
            self.assertEqual(scrub.family_leftovers(left, bytes(flash), scrub.Taken(), KEY, scrub.apps(flash), room),
                             found)

    def test_an_identity_kept_where_a_store_was_keeps_no_setting_not_known(self):
        kept = sonoff_identity.to_record(sonoff_identity.from_factory({
            "device_model": "PSF-BRA-GL", "deviceid": IDENTITY.deviceid, "factory_apikey": IDENTITY.apikey, f"rf{CODE}": 1}))
        torn = with_codes(self.plain, 0x78000, kept + b"\xff" * (stores.SECTOR - len(kept)))
        out, _ = scrub.scrub(torn, model="PSF-BRA-GL")
        self.assertEqual(out[0x78000:0x79000], b"\xff" * stores.SECTOR)

    def test_an_app_not_whole_is_erased_where_the_device_starts_the_other_else_refused(self):
        user1, user2 = scrub.apps(self.plain)
        # A header that says its app is longer than its slot, a code within it, its CRC good.
        long = ea_image(irom=RAW.ljust(0x73000, b"\x11"))
        for what, flash in (("its CRC does not hold", with_app(self.plain, user2.start, sound=False)),
                            ("longer than its slot", with_codes(self.plain, user2.start, long))):
            with self.subTest(what):
                out, _ = scrub.scrub(flash, model="PSF-BRA-GL")
                self.assertEqual(out[user2.start:0xF5000], b"\xff" * (0xF5000 - user2.start))
                self.assertEqual(out[user1.start:user1.stop], flash[user1.start:user1.stop])
                with self.assertRaisesRegex(scrub.Missed, "the app it starts, at 0x81000, is not whole"):
                    scrub.scrub(starting(flash, user2=True), model="PSF-BRA-GL")
        spoilt = with_app(self.plain, user1.start, sound=False)
        with self.assertRaisesRegex(scrub.Missed, "the app it starts, at 0x1000, is not whole"):
            scrub.scrub(spoilt, model="PSF-BRA-GL")
        # Another model's is kept as it is.
        self.assertEqual(scrub.scrub(spoilt)[0][user1.start:user1.stop], spoilt[user1.start:user1.stop])

    def test_a_flash_not_of_the_size_its_header_says_is_refused(self):
        # Size map 0 has the SDK's parameters, which are kept, at 0x7D000.
        flash = with_codes(with_codes(self.plain, 0x7D000, SEEN), 3, b"\x00")
        self.assertEqual(esp8266_boot.layout(flash).params[0], 0x7D000)
        with self.assertRaisesRegex(scrub.Missed, "not the 524,288 its start-up code says"):
            scrub.scrub(flash, model="PSF-BRA-GL")

    def test_a_code_as_bytes_is_looked_for_as_digits_in_either_case(self):
        forms = anonymise.text_forms(RAW)
        self.assertIn(CODE.lower().encode(), forms)
        self.assertIn(CODE.upper().encode(), forms)

    def test_another_models_copy_keeps_what_is_there(self):
        for shape, (at, data) in SHAPES.items():
            # Its timers' sector and the helper's tail are erased on any model's.
            if at not in scrub.TIMERS and at not in range(images.RECORD_AT, images.TAIL_END):
                with self.subTest(shape):
                    out, _ = scrub.scrub(with_codes(self.plain, at, data), macs=[IDENTITY.mac], model="PSF-B01-GL")
                    self.assertEqual(out[at:at + len(data)], data)


# The iFan04's record in clear, where its 3.5.0 and 3.6.1 were seen to keep it,
# with the Wi-Fi name and password both hold code to put there.
IFAN_WIFI = b'{"startup0":0,"last_sw_sta0":1,"repower_times":0,"ewSsid":"an old network","ewPwd":"its password"}\0'
IFAN_PLACES = (0x7C00C, 0x7D00C, 0x7DC0C, 0x7E80C)


class IfanTests(unittest.TestCase):
    """A flash of the iFan04's model: whatever may hold a Wi-Fi name and
    password in clear erased, as an RF bridge's radio codes are."""

    def test_a_wifi_kept_in_clear_is_erased_wherever_it_is_and_however_the_model_is_told(self):
        plain = starting(device(), user2=False)
        named = ea_image(irom=b"PSF-BFB-GL\0\0" + b"\x11" * 0x100)
        said = bytearray(plain)
        for at in stores.FACTORY:
            record = {**stores.read(plain[at:at + stores.SECTOR], KEY), "device_model": "PSF-BFB-GL"}
            said[at:at + stores.SECTOR] = stores.written(record, KEY)
        self.assertNotIn(b"PSF-BFB-GL", said)
        told = {"the kind it was read out as": (plain, "PSF-BFB-GL"),
                "an app": (with_codes(plain, esp8266_boot.layout(plain).user2, named), ""),
                "its factory record": (bytes(said), "")}
        for how, (flash, model) in told.items():
            for at in IFAN_PLACES:
                with self.subTest(how=how, at=hex(at)):
                    out, _ = scrub.scrub(with_codes(flash, at, IFAN_WIFI), macs=[IDENTITY.mac], model=model)
                    self.assertEqual(out[0x7A000:0x81000], b"\xff" * 0x7000)
                    for text in (b"an old network", b"its password", b"ewPwd"):
                        self.assertNotIn(text, out)
                    self.assertEqual(identity_left(out), [])

    def test_one_left_there_stops_the_copy(self):
        flash = with_codes(starting(device(), user2=False), 0x7C000, IFAN_WIFI)
        with mock.patch.object(scrub, "_erased", return_value=0), \
                self.assertRaisesRegex(scrub.Missed, "may keep its owner's in, in clear"):
            scrub.scrub(flash, model="PSF-BFB-GL")


class MadeUpTests(unittest.TestCase):
    def test_a_number_made_up_is_written_as_long(self):
        for value in (48271, -123, -5, 0, 123.456, -0.25, 100.0, 1.5e+20, 5e-324, 0.30000000000000004):
            with self.subTest(value=value):
                made = scrub._made_up_whole(value)
                self.assertIs(type(made), type(value))
                self.assertEqual(len(json.dumps(made)), len(json.dumps(value)))
                self.assertEqual(repr(made).lstrip("-0.")[:1], repr(value).lstrip("-0.")[:1], "its first digit kept")
                self.assertEqual(made < 0, value < 0, "its sign kept")
        self.assertEqual(scrub._made_up_whole(-123), -100)
        self.assertEqual(scrub._made_up_whole(123.456), 100.001)

    def test_a_kept_identity_with_numbers_of_its_own_is_written_again_as_long(self):
        factory = {"device_model": "PSA-B01-GL", "deviceid": IDENTITY.deviceid, "factory_apikey": IDENTITY.apikey,
                   "sta_mac": IDENTITY.mac, "sap_mac": IDENTITY.mac, "uiid": "6", "offset": -123, "gain": 1.2345}
        flash = bytearray(device())
        sector = esp8266_identity.esphome_settings(sonoff_identity.from_factory(factory), S20_SAVED_ENTITIES)
        flash[esp8266_identity.SETTINGS_AT:esp8266_identity.SETTINGS_AT + stores.SECTOR] = sector
        out, _ = scrub.scrub(bytes(flash), macs=[IDENTITY.mac])
        again = [found for found in sonoff_identity.whole_records(out) if found.where.start >= 0xF4000]
        self.assertEqual(len(again), 1, "written again, not erased")
        self.assertEqual((again[0].identity.factory["offset"], again[0].identity.factory["gain"]), (-100, 1.0001))

    def test_a_record_nested_too_deep_to_read_reads_as_none(self):
        body = aes.cbc_encrypt(KEY, stores.IV, b"[[[]]]")
        with mock.patch.object(scrub.json, "loads", side_effect=RecursionError):
            self.assertIsNone(scrub._read(body, KEY))


class FormsTests(unittest.TestCase):
    def test_one_macs_forms_replace_anothers_one_for_one(self):
        old, new = scrub.mac_forms(MAC), scrub.mac_forms(bytes(6))
        self.assertEqual([len(form) for form in old], [len(form) for form in new])
        self.assertIn(IDENTITY.mac.upper().replace(":", "-").encode(), old)


if __name__ == "__main__":
    unittest.main()

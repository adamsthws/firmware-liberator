"""esp8266_scrub.py: an ESP8266 Sonoff's flash, with a made-up identity built
in by the emulator's own flash builder (from the synthetic donor its tests
use), anonymised before it is sent - and searched for that identity in
every form it could be kept in. Synthetic files: nothing fetched."""

import base64
import hashlib
import json
import unittest
from unittest import mock

from tests.espressif.emulator.esp8266.test_flash import APP, RECORD_APP, donor, readable_donor
from tests.espressif.test_esp8266_identity import S20_SAVED_WORDS
from tests.espressif.test_esp8266_image import ea_image
from tests.espressif.test_esp8266_record import FIELDS
from tests.espressif.test_esp8266_stores import FALSE_KEY, KEY, app
from tools.autoflash import anonymise, helper_protocol, kinds, names, run_record
from tools.beken import aes
from tools.autoflash.routes.esp8266 import images, sonoff
from tools.espressif import (esp8266_boot, esp8266_identity, esp8266_image, esp8266_record, esp8266_scrub as scrub,
                             esp8266_sdk as sdk, esp8266_seal, esp8266_stores as stores, sonoff_identity)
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
FLASH_ID = emulator_flash.emulated_flash_id(scrub.LAYOUTS[0].size)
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
    out[params + 0x700:params + 0x720] = pmk
    extra = (IDENTITY.mac.upper().encode() + b" " + base64.b64encode(IDENTITY.deviceid.encode()) + b" "
             + IDENTITY.apikey.encode().hex().encode() + b" " + MAC[::-1])
    out[0x7A100:0x7A100 + len(extra)] = extra
    # Its app ending in its CRC, and started, as Sonoff's updater leaves it.
    return starting(with_app(bytes(out), esp8266_boot.USER1), user2=False)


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
        self.assertGreater(self.changed, 7)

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
        self.assertEqual({"timers", "counter"} & settings.keys(), set())   # not known, so left out
        self.assertEqual(settings["sapPwd"], sdk.SETUP_PASSWORD.decode())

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
        out, _ = scrub.scrub(with_codes(self.before, 0x80230, timers), macs=[IDENTITY.mac])
        self.assertEqual(out, self.after)

    def test_the_seal_is_made_for_the_made_up_mac_and_the_same_flash_chip(self):
        sector = self.after[esp8266_seal.AT:esp8266_seal.AT + 0x1000]
        self.assertTrue(esp8266_seal.binds(sector, esp8266_seal.chip_id(scrub.MADE_UP_MAC), FLASH_ID))
        self.assertTrue(esp8266_seal.erased(esp8266_seal.with_word(sector, 0xFFFFFFFF)), "nothing else in its sector")

    def test_the_params_hold_the_made_up_mac_and_the_boot_parameter_is_kept(self):
        made = bytes.fromhex(scrub.MADE_UP_MAC.replace(":", ""))
        for at in esp8266_boot.layout(self.after).params:
            place = at + esp8266_boot.PARAMS_STATION_MAC
            self.assertEqual(self.after[place:place + 6], made)
            self.assertEqual(self.after[at:at + 8], self.before[at:at + 8])
        self.assertIn(names.default_network(scrub.MADE_UP_MAC, "esp8266").encode(), self.after)

    def test_the_apps_and_boot_bin_are_untouched(self):
        self.assertEqual(self.after[:0x1000], self.before[:0x1000])
        for app_at in scrub.apps(self.before):
            self.assertEqual(self.after[app_at.start:app_at.stop], self.before[app_at.start:app_at.stop])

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
        text[0x7B300:0x7B300 + len(scrub.MADE_UP_MAC)] = scrub.MADE_UP_MAC.encode()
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

    def test_a_seal_is_read_by_the_chips_own_mac_alone(self):
        # One that reads as sealed for the router's or the factory record's MAC, not the chip's.
        size, seal = len(self.before), range(esp8266_seal.AT, esp8266_seal.AT + 0x1000)
        sealed = esp8266_seal.with_word(self.before[seal.start:seal.stop], esp8266_seal.chip_id(ROUTER) ^ FLASH_ID)
        self.assertIsNone(esp8266_seal.flash_id(sealed, esp8266_seal.chip_id(IDENTITY.mac), size))
        self.assertEqual(esp8266_seal.flash_id(sealed, esp8266_seal.chip_id(ROUTER), size), FLASH_ID)
        blank = bytearray(self.before)
        for params in esp8266_boot.layout(self.before).params:
            blank[params + esp8266_boot.PARAMS_STATION_MAC:params + esp8266_boot.PARAMS_STATION_MAC + 6] = b"\xff" * 6
        for what, flash in (("the router's", with_codes(self.before, seal.start, sealed)),
                            ("the factory record's, the chip's not known", bytes(blank))):
            with self.subTest(what):
                out, _ = scrub.scrub(flash, macs=[IDENTITY.mac])
                self.assertEqual(esp8266_seal.word(out[seal.start:seal.stop]), 0)
        # The live parameters' first, the other copy's where those have none.
        live = esp8266_boot.live_params(self.before) + esp8266_boot.PARAMS_STATION_MAC
        out, _ = scrub.scrub(with_codes(self.before, live, b"\xff" * 6))
        self.assertTrue(esp8266_seal.binds(out[seal.start:seal.stop], esp8266_seal.chip_id(scrub.MADE_UP_MAC), FLASH_ID))

    def test_a_seal_not_the_made_up_macs_or_anything_beside_it_stops_it(self):
        sector = self.after[esp8266_seal.AT:][:0x1000]
        for what, put in (("another MAC's", esp8266_seal.with_word(sector, esp8266_seal.chip_id(ROUTER) ^ FLASH_ID)),
                          ("as it was", self.before[esp8266_seal.AT:][:0x1000]), ("filler", sector[:0x200] + b"x")):
            with self.subTest(what):
                self.assertIn("the chip seal", self.left(with_codes(self.after, esp8266_seal.AT, put)))
        # Another chip's, unchanged, that reads as one for the made-up MAC by chance.
        near = esp8266_seal.sealed(esp8266_seal.chip_id("12:34:56:ab:00:01"), FLASH_ID)
        flash = with_codes(self.before, esp8266_seal.AT, near)
        self.assertIsNotNone(esp8266_seal.flash_id(near, esp8266_seal.chip_id(scrub.MADE_UP_MAC), len(flash)))
        self.assertEqual(scrub.family_leftovers(with_codes(self.after, esp8266_seal.AT, near), flash, scrub.Taken(), KEY,
                                                scrub.apps(flash)), ["the chip seal"])

    def left(self, copy: bytes) -> list[str]:
        """What the last look at `copy` finds, with nothing noted."""
        return scrub.family_leftovers(copy, self.before, scrub.Taken(), KEY, scrub.apps(self.before))

    def test_a_field_missed_stops_it_loudly_naming_what_not_its_value(self):
        # Kept as they were, though every value was noted: the search finds each.
        def left(module: object, name: str, value: object):
            return mock.patch.object(module, name, return_value=value)

        seal = self.before[esp8266_seal.AT:][:0x1000]
        with left(scrub.sdk, "cleared", self.before[-0x4000:]), self.assertRaises(scrub.Missed) as raised:
            scrub.scrub(self.before, macs=[IDENTITY.mac])
        self.assertIn("a MAC", str(raised.exception))
        self.assertNotIn(IDENTITY.mac[-8:].replace(":", "").upper(), str(raised.exception))
        with left(scrub, "_seal", seal), self.assertRaisesRegex(scrub.Missed, "chip seal"):
            scrub.scrub(self.before)
        with left(scrub, "_between", []), self.assertRaises(scrub.Missed) as raised:
            scrub.scrub(self.before)
        for what in ("a store's record as it was", "what is not known at 0x7a000", "what is not known at 0x7b000",
                     "what is not known at 0xf5000"):
            self.assertIn(what, str(raised.exception))
        self.assertNotIn(IDENTITY.deviceid, str(raised.exception))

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
            sectors = {esp8266_identity.SETTINGS_AT: esp8266_identity.esphome_settings(found, S20_SAVED_WORDS)}
        else:
            sectors = {at: esp8266_identity.tasmota_rule(bytes(stores.SECTOR), found)
                       for at in (esp8266_identity.SETTINGS_AT, 0xF4000)}
        for at, sector in sectors.items():
            kept[at:at + stores.SECTOR] = sector
        for at in stores.FACTORY:
            kept[at + stores.HEADER.size] ^= 0xFF
        return bytes(kept), sorted(kept_at.where.start for kept_at in sonoff_identity.whole_records(bytes(kept))
                                   if kept_at.where.start >= 0xF4000)

    def test_an_identity_a_conversion_kept_is_erased_in_either_form_and_searched_for(self):
        for form, count in (("esphome", 1), ("tasmota", 2)):
            with self.subTest(form):
                kept, where = self.kept(form)
                self.assertEqual(len(where), count)
                taken = scrub.Taken()
                out, _ = scrub.scrub(kept, macs=[IDENTITY.mac], taken=taken)
                self.assertEqual(identity_left(out), [])
                self.assertEqual(sonoff_identity.whole_records(out), [])
        # Another's, which nothing else in the flash names.
        other = sonoff_identity.to_record(sonoff_identity.from_factory({
            "deviceid": "1000fedcba", "factory_apikey": "00000000-1111-2222-3333-444444444444",
            "device_model": "PSA-B01-GL"}))
        taken = scrub.Taken()
        scrub.scrub(with_codes(self.before, 0xFB000, other), taken=taken)
        self.assertLessEqual({b"1000fedcba", b"00000000-1111-2222-3333-444444444444"}, set(taken.values))

    def test_a_kept_identity_not_whole_is_erased_wherever_it_is(self):
        # Another identity than the stores' (instance 8's), so nothing but the record names its values.
        other = emulator_flash.made_up(8)
        found = sonoff_identity.from_factory({"device_model": "PSA-B01-GL", "deviceid": other.deviceid,
                                              "factory_apikey": other.apikey, "sta_mac": other.mac,
                                              "sap_mac": other.mac, "uiid": "6"})
        damaged, text = bytearray(sonoff_identity.to_record(found)), sonoff_identity.to_text(found)
        damaged[-3] ^= 1
        esp32 = sonoff_identity.to_record(sonoff_identity.from_account(
            {"deviceid": other.deviceid, "devicekey": other.apikey, "extra": {"model": "S60TPF", "uiid": 190}},
            ("disp.example.test", 443), encrypted=False))
        app_end = scrub.apps(self.before)[0].stop
        for name, at, data in (("damaged", 0xFB100, bytes(damaged)), ("unprefixed", 0xF4C03, text[9:]),
                               ("an esp32's", 0xF5000, esp32), ("beside the app", app_end, bytes(damaged)),
                               ("in the seal's sector", 0xF8300, bytes(damaged))):
            with self.subTest(name):
                self.assertEqual(scrub.scrub(with_codes(self.before, at, data), macs=[IDENTITY.mac])[0],
                                 scrub.scrub(self.before if at != 0xFB100 else with_codes(
                                     self.before, 0xFB000, b"\xff" * 0x1000), macs=[IDENTITY.mac])[0])

    def test_a_trace_of_one_left_stops_it(self):
        for trace in (b"SonoffID", b"SonoffID:", base64.urlsafe_b64encode(b"SonoffID\x02\x00")[:10]):
            with self.subTest(trace=trace):
                self.assertIn("a kept Sonoff identity", self.left(with_codes(self.after, 0x7A900, trace)))

    def test_stores_it_cannot_read_stop_it(self):
        without = bytearray(self.before)
        without[esp8266_boot.USER1:esp8266_boot.USER1 + len(APP)] = b"\xff" * len(APP)
        with self.assertRaisesRegex(scrub.Missed, "key"):
            scrub.scrub(bytes(without))


def calibration() -> bytes:
    """The radio's calibration, as its shape tells it (made up)."""
    out = bytearray(b"\x21" * scrub.CALIBRATION_SIZE)
    out[:4], table = scrub.CALIBRATION_HEAD, scrub.CALIBRATION_TABLE
    out[scrub.CALIBRATION_TABLE_AT:scrub.CALIBRATION_TABLE_AT + len(table)] = table
    return bytes(out).ljust(stores.SECTOR, b"\xff")


def on_map(flash: bytes, size_map: int) -> bytes:
    """`flash` as it would be on a flash of size map `size_map`: the header
    naming it, the sectors the map keeps at its end - the radio's calibration
    and init data, the SDK's parameters, their flag - moved there, the rest
    erased, and its seal's flash chip that size."""
    was, at = esp8266_boot.layout(flash), esp8266_boot.layout_of(size_map)
    end = 5 * stores.SECTOR
    out = bytearray(flash[:was.size - end].ljust(at.size, b"\xff")[:at.size])
    out[at.size - end:] = flash[was.size - end:]
    out[3] = size_map << 4 | flash[3] & 0xF
    if at.size > esp8266_seal.AT:
        seal = slice(esp8266_seal.AT, esp8266_seal.AT + stores.SECTOR)
        chip = esp8266_seal.word(out[seal]) ^ emulator_flash.emulated_flash_id(was.size)
        out[seal] = esp8266_seal.with_word(out[seal], chip ^ emulator_flash.emulated_flash_id(at.size))
    return bytes(out)


class LayoutTests(unittest.TestCase):
    """A whole flash laid out in a way known is scrubbed, and no other."""

    @classmethod
    def setUpClass(cls):
        cls.flash = device()

    def test_every_kinds_layout_is_one_scrubbed(self):
        for kind in kinds.EVERY:
            if kind.family == "esp8266":
                self.assertIn(images.LAYOUTS[kind.layout], scrub.LAYOUTS, kind.key)

    def test_a_4_mb_copy_is_the_1_mb_ones_with_nothing_above_it_but_the_maps_end(self):
        # Sonoff's firmware's records where the POW R2's were seen, and what else is its owner's anywhere there.
        flash = on_map(self.flash, 4)
        top = esp8266_boot.layout(flash).size - 5 * stores.SECTOR
        for at, data in ((0xFB000, calibration()), (0xFD010, SSID.encode()), (0x103000, b"an energy history"),
                         (0x120000, IDENTITY.deviceid.encode()), (0x200000, stores.written({"staSsid": SSID}, KEY)),
                         (top - 1, b"x")):
            flash = with_codes(flash, at, data)
        out, _ = scrub.scrub(flash, macs=[IDENTITY.mac])
        self.assertEqual(out, on_map(scrub.scrub(self.flash, macs=[IDENTITY.mac])[0], 4))
        self.assertEqual(out[0xFB000:top], b"\xff" * (top - 0xFB000))
        self.assertEqual(identity_left(out), [])
        sector = out[esp8266_seal.AT:esp8266_seal.AT + stores.SECTOR]
        self.assertTrue(esp8266_seal.binds(sector, esp8266_seal.chip_id(scrub.MADE_UP_MAC),
                                             emulator_flash.emulated_flash_id(0x400000)))

    def test_anything_left_above_the_first_megabyte_stops_it(self):
        flash = with_codes(on_map(self.flash, 4), 0x103000, b"an energy history")
        kept = scrub._known_places
        with mock.patch.object(scrub, "_known_places", lambda *given: [*kept(*given), range(0x103000, 0x121000)]), \
                self.assertRaisesRegex(scrub.Missed, "what is not known at 0x103000"):
            scrub.scrub(flash)

    def test_the_sdks_wifi_is_taken_out_where_the_map_keeps_it(self):
        out, _ = scrub.scrub(on_map(with_sdk_wifi(self.flash), 4))
        self.assertEqual([value in out for value in (SDK_SSID, SDK_PASSWORD, *SAVED[0])], [False] * 4)

    def test_every_other_map_is_refused_and_a_header_that_names_none(self):
        self.assertEqual([layout.size_map for layout in scrub.LAYOUTS], [2, 4])
        for size_map in esp8266_boot.SIZE_MAPS:
            if esp8266_boot.layout_of(size_map) not in scrub.LAYOUTS:
                with self.subTest(size_map=size_map), self.assertRaisesRegex(scrub.Missed, "is laid out for"):
                    scrub.scrub(on_map(self.flash, size_map))
        for what, header in (("no such map", b"\xe9\x03\x03\x70"), ("no boot loader", b"\xff" * 4)):
            with self.subTest(what), self.assertRaisesRegex(scrub.Missed, "does not say how its memory is laid out"):
                scrub.scrub(with_codes(self.flash, 0, header))

    def test_a_flash_cut_short_or_longer_than_its_map_is_refused(self):
        whole = on_map(self.flash, 4)
        for flash, size in ((whole[:0x200000], 0x200000), (whole[:0x100000], 0x100000),
                            (self.flash * 2, 0x200000)):
            with self.subTest(size=size), self.assertRaisesRegex(scrub.Missed, f"is {size:,} bytes, not the"):
                scrub.scrub(flash)

    def test_a_copy_is_as_long_as_the_flash(self):
        for size_map in (2, 4):
            flash = on_map(self.flash, size_map)
            self.assertEqual(len(scrub.scrub(flash)[0]), len(flash))


# The SDK's own Wi-Fi, another network than the stores': the station's, with
# its BSSID and PMK, and two the SDK keeps besides, one with a name and a
# password too short to look for anywhere else.
SDK_SSID, SDK_PASSWORD, SDK_ROUTER = b"sdk-own-network", b"sdk-made-up-secret", "12:34:56:0a:0b:0c"
SAVED = ((b"saved-network", b"saved-made-up-pw"), (b"Hm", b"pw1"))
# Where Sonoff's versions up to 3.0.1 leave the PMK again.
SDK_SAVED_PMK = 0x3E4


def with_sdk_wifi(flash: bytes) -> bytes:
    """`flash` with the SDK's Wi-Fi in both parameter copies, as NONOS SDK 2.x
    keeps it (esp8266_sdk.STATION, SDK_SAVED)."""
    out = bytearray(flash)
    station, *saved = (sdk.STATION, *sdk.SAVED)
    pmk = hashlib.pbkdf2_hmac("sha1", SDK_PASSWORD, SDK_SSID, 4096, 32)
    for params in esp8266_boot.layout(flash).params:
        for network, (name, password) in zip((station, *saved), ((SDK_SSID, SDK_PASSWORD), *SAVED)):
            out[params + network.length:params + network.length + 4] = len(name).to_bytes(4, "little")
            out[params + network.name:params + network.name + 32] = name.ljust(32, b"\0")
            out[params + network.password:params + network.password + 64] = password.ljust(64, b"\0")
        out[params + sdk.STATION_BSSID:params + sdk.STATION_BSSID + 1 + 6] = b"\1" + bytes.fromhex(SDK_ROUTER.replace(":", ""))
        for at in (sdk.PMKS[0], SDK_SAVED_PMK):
            out[params + at:params + at + 32] = pmk
    return bytes(out)


class SdkTests(unittest.TestCase):
    """The SDK's own sectors, taken out by their place (esp8266_sdk.py)."""

    @classmethod
    def setUpClass(cls):
        cls.before = with_sdk_wifi(device())
        cls.after, _ = scrub.scrub(cls.before)

    def params(self, *put: tuple[int, bytes]) -> bytes:
        """The live parameters of the copy of the flash with each of `put` at
        its place in both; the last look at that flash itself finds something,
        whatever was noted."""
        flash = self.before
        for at in esp8266_boot.layout(flash).params:
            for place, data in put:
                flash = with_codes(flash, at + place, data)
        self.assertNotEqual(sdk.left(flash), [])
        out, _ = scrub.scrub(flash)
        self.assertEqual(sdk.left(out), [])
        first, second = (out[at:at + sdk.SECTOR] for at in esp8266_boot.layout(out).params)
        self.assertEqual(first[8:], second[8:])
        return first

    def test_the_sdks_own_network_is_taken_out_wherever_it_is(self):
        pmk = hashlib.pbkdf2_hmac("sha1", SDK_PASSWORD, SDK_SSID, 4096, 32)
        router = bytes.fromhex(SDK_ROUTER.replace(":", ""))
        for value in (SDK_SSID, SDK_PASSWORD, *SAVED[0], pmk, router):
            self.assertEqual((value in self.before, value in self.after), (True, False), value)

    def test_its_fields_are_starred_whatever_their_length(self):
        for params in esp8266_boot.layout(self.after).params:
            for network, (name, password) in zip(sdk.SAVED, SAVED):
                at = params + network.name
                self.assertEqual(self.after[at:at + 32], (b"*" * len(name)).ljust(32, b"\0"))
                at = params + network.password
                self.assertEqual(self.after[at:at + 64], (b"*" * len(password)).ljust(64, b"\0"))

    def test_a_field_cleared_by_its_first_byte_goes_whole_and_what_is_left_is_searched_for(self):
        for network in (sdk.STATION, *sdk.SAVED, sdk.AP):
            with self.subTest(at=hex(network.name)):
                out = self.params((network.length, bytes(4)), (network.name, b"\0yHomeNetwork".ljust(32, b"\0")),
                                  (network.password, b"\0y-secret-password".ljust(64, b"\0")))
                self.assertEqual(out[network.name:network.name + 32], bytes(32))
                self.assertEqual(out[network.password:network.password + 64], bytes(64))
        taken = scrub.Taken()
        scrub.scrub(with_codes(self.before, 0xFE010, b"\0yHomeNetwork".ljust(32, b"\0")), taken=taken)
        self.assertIn(b"yHomeNetwork", taken.values)

    def test_what_follows_the_setup_networks_name_and_password_goes(self):
        out = self.params((sdk.AP.name, b"ESP_0A0B0C\0d-old-ap-name".ljust(32, b"\0")),
                          (sdk.AP.password, b"12345678\0my-ap-secret".ljust(64, b"\0")))
        self.assertEqual(out[sdk.AP.name:sdk.AP.name + 32], b"ESP_ABCDEF".ljust(32, b"\0"))
        self.assertEqual(out[sdk.AP.password:sdk.AP.password + 64], b"12345678".ljust(64, b"\0"))
        taken = scrub.Taken()
        for at, text in ((sdk.AP.name, b"Anna's lamp"), (sdk.AP.password, b"another-one")):
            scrub.scrub(with_codes(self.before, 0xFD000 + at, text + b"\0"), taken=taken)
            self.assertIn(text, taken.values)
        out = self.params((sdk.AP.password, b"another-one".ljust(64, b"\0")))
        self.assertEqual(out[sdk.AP.password:sdk.AP.password + 64], (b"*" * 11).ljust(64, b"\0"))

    def test_the_setup_networks_name_is_made_again_or_made_up(self):
        for given, made in ((f"ITEAD-{IDENTITY.deviceid}".encode(), b"ITEAD-1000000000"),
                            (b"ITEAD-1000fedcba", b"ITEAD-1000000000"), (b"tasmota-ABCDEF-3567", b"t000000-000000-0000")):
            with self.subTest(given):
                out = self.params((sdk.AP.name, given.ljust(32, b"\0")))
                self.assertEqual(out[sdk.AP.name:sdk.AP.name + 32], made.ljust(32, b"\0"))

    def test_every_key_is_zeroed_by_its_place_and_searched_for(self):
        # One no name and password here make, as its network's are gone.
        key = bytes(range(0xA0, 0xC0))
        for at in (0x78, 0x115, 0x3E4, 0x404, 0x424, 0x444, 0x464):
            with self.subTest(at=hex(at)):
                self.assertEqual(self.params((at, key))[at:at + 32], bytes(32))
        taken = scrub.Taken()
        scrub.scrub(with_codes(self.before, 0xFD000 + sdk.PMKS[-1], key), taken=taken)
        self.assertIn(key, taken.values)

    def test_the_routers_mac_is_made_up_where_the_sdk_keeps_it(self):
        router, made = bytes.fromhex("1234560e0d0c"), bytes.fromhex(sdk.MADE_UP_ROUTER.replace(":", ""))
        out = self.params((sdk.LAST_BSSID, router), (sdk.STATION_BSSID, b"\1" + router))
        self.assertEqual((out[sdk.LAST_BSSID:sdk.LAST_BSSID + 6], out[sdk.STATION_BSSID:sdk.STATION_BSSID + 7]),
                         (made, b"\1" + made))
        seen = sdk.STATION_BSSIDS_SEEN[2]   # as the public flashes have it, no MAC
        self.assertEqual(self.params((sdk.LAST_BSSID, router), (sdk.STATION_BSSID, seen))[sdk.STATION_BSSID:][:7], seen)

    def test_a_byte_never_seen_at_its_place_is_made_one_that_was(self):
        places = {**{at: (0xFF,) for at in (0x0A, 0x98, 0x334, 0x380, 0x49A, 0x700, 0xFFF)}, **sdk.REST}
        out = self.params(*((at, b"\x41") for at in places))
        self.assertEqual({at: out[at] for at in places}, {at: seen[0] for at, seen in places.items()})
        out = self.params(*((at, bytes(seen[-1:])) for at, seen in sdk.REST.items()), (0x700, b"\x41"))
        self.assertEqual({at: out[at] for at in sdk.REST}, {at: seen[-1] for at, seen in sdk.REST.items()})
        self.assertEqual(self.params((2, b"ab\0cde"))[:8][2:], b"\xff" * 6)   # no address of an app
        self.assertEqual(self.params((0, b"\x24"))[0], 0xFC)
        self.assertEqual(self.params((sdk.STATION.length, b"Anna"))[sdk.STATION.length:][:4], bytes(4))

    def test_the_sdks_check_of_its_parameters_is_made_again(self):
        flag = esp8266_boot.layout(self.before).flag
        words = b"".join(word.to_bytes(4, "little") for word in (0x1C, 0x20, 0x20, 0x55, 0x66))
        flash = with_codes(self.before, flag, b"\0\xff\xff\xff" + sdk.MAGIC + words + sdk.END_MAGIC + b"\xff\xff!")
        self.assertIn("what is not known beside the SDK's parameters", sdk.left(flash))
        out = scrub.scrub(flash)[0]
        sums = [0xEF, 0xEF]
        for n, at in enumerate(esp8266_boot.layout(out).params):
            for byte in out[at:at + 0x20]:
                sums[n] ^= byte
        self.assertEqual(out[flag:flag + 0x40], b"\0\xff\xff\xff" + sdk.MAGIC + words[:12] + b"".join(
            value.to_bytes(4, "little") for value in sums) + sdk.END_MAGIC + b"\xff" * 0x20)
        for spoilt in (with_codes(out, flag + 0x14, bytes([sums[0] ^ 1])), with_codes(out, flag, b"\7"),
                       with_codes(out, flag + 0x20, b"x"), with_codes(out, flag + 8, b"Anna")):
            self.assertEqual(sdk.left(spoilt), ["what is not known beside the SDK's parameters"])
        self.assertEqual(scrub.scrub(with_codes(flash, flag, b"\7"))[0][flag], 1)
        self.assertEqual(scrub.scrub(with_codes(flash, flag + 4, b"none"))[0][flag + 1:flag + 0x40], b"\xff" * 0x3F)

    def test_the_init_data_is_espressifs(self):
        at = esp8266_boot.layout(self.before).init_data
        other = bytearray(sdk.INIT)
        for place, seen in sdk.INIT_SEEN.items():
            other[place] = seen[0]
        for given, made in ((bytes(other), bytes(other)), (b"another firmware's settings".ljust(200, b"!"), sdk.INIT)):
            out = scrub.scrub(with_codes(self.before, at, given))[0]
            self.assertEqual(out[at:at + sdk.SECTOR], made.ljust(sdk.SECTOR, b"\xff"))
        for spoilt in (with_codes(out, at + 9, b"!"), with_codes(out, at + 200, b"!")):
            self.assertEqual(sdk.left(spoilt), ["what is not the radio's in its init data"])

    def test_what_is_left_in_each_place_stops_it(self):
        found = {(sdk.STATION.name, b"home"): "the SDK's Wi-Fi", (sdk.SAVED[4].password + 60, b"home"): "the SDK's Wi-Fi",
                 (sdk.SAVED[1].length, b"home"): "the SDK's Wi-Fi", (sdk.AP.length, b"home"): "the setup network's name",
                 (sdk.AP.name, b"ITEAD-1000ab"): "the setup network's name",
                 (sdk.AP.name + 28, b"home"): "the setup network's name",
                 (sdk.AP.password + 20, b"home"): "the setup network's password",
                 **{(at + 5, b"\x55"): "the SDK's Wi-Fi keys" for at in sdk.PMKS},
                 (sdk.STATION_BSSID, bytes.fromhex("011234560a0b0c")): "a router's MAC",
                 (sdk.LAST_BSSID, bytes.fromhex("1234560a0b0c")): "a router's MAC",
                 (sdk.MAC, bytes.fromhex("1234560a0b0c")): "the chip's MAC",
                 (0, b"\x24"): "what is not known in the SDK's parameters", (3, b"\1"): "what is not known in the SDK's parameters",
                 (0x700, b"x"): "what is not known in the SDK's parameters"}
        for (at, data), what in found.items():
            for params in esp8266_boot.layout(self.after).params:
                with self.subTest(at=hex(params + at)):
                    self.assertIn(what, scrub.family_leftovers(with_codes(self.after, params + at, data), self.before,
                                                               scrub.Taken(), KEY, scrub.apps(self.before)))

    def test_left_as_it_was_it_stops_it(self):
        with mock.patch.object(scrub.sdk, "cleared", return_value=self.before[-0x4000:]), \
                self.assertRaisesRegex(scrub.Missed, "SDK's Wi-Fi"):
            scrub.scrub(self.before)


class StoreAreaTests(unittest.TestCase):
    """A store the scrub does not write again: erased, what it held searched
    for in the rest of the copy, or the copy refused."""

    @classmethod
    def setUpClass(cls):
        cls.flash = device()
        cls.settings = {**stores.read(stores.current(cls.flash, stores.SETTINGS), KEY),
                        "staSsid": "another-network", "staPwd": "another-made-up-password"}

    def erased(self, at: int, sector: bytes, *held: bytes) -> bytes:
        """The copy of the flash with `sector` at `at`, which must be erased in
        it, and each of what it `held` searched for."""
        taken = scrub.Taken()
        out, _ = scrub.scrub(with_codes(self.flash, at, sector), taken=taken)
        self.assertEqual(out[at:at + stores.SECTOR], b"\xff" * stores.SECTOR, hex(at))
        self.assertEqual([value for value in held if value not in taken.values], [])
        return out

    def test_what_an_erased_store_held_is_searched_for(self):
        sector = stores.written(self.settings, KEY)
        torn, marked, headless = bytearray(sector), bytearray(sector), bytearray(sector)
        torn[stores.HEADER.size + 200] ^= 1
        marked[0] = 0
        headless[:stores.HEADER.size] = b"\xff" * stores.HEADER.size
        cut = sector[:0x100].ljust(stores.SECTOR, b"\xff")
        for what, spoilt in (("a byte of it wrong", torn), ("marked gone", marked), ("its header lost", headless),
                             ("cut short", cut)):
            for at in (0x78000, 0x79000):
                with self.subTest(what, at=hex(at)):
                    self.erased(at, bytes(spoilt), b"another-network", b"another-made-up-password")

    def test_what_settings_not_all_utf_8_held_is_searched_for(self):
        name, password = b"caf\xe9-network", b"caf\xe9-made-up-password"
        body = json.dumps({**self.settings, "staSsid": "SSID", "staPwd": "PWD"}).encode()
        body = aes.cbc_encrypt(KEY, stores.IV, body.replace(b"SSID", name).replace(b"PWD", password))
        sector = stores.HEADER.pack(1, stores.crc16_kermit(body), len(body)) + body + b"\0"
        self.erased(0x78000, sector.ljust(stores.SECTOR, b"\xff"), name, password)

    def test_a_store_that_does_not_read_is_refused(self):
        other = bytes(range(100, 132))   # a record under a key the app does not carry
        name_lost = bytearray(stores.written(self.settings, KEY))
        plain = json.dumps(self.settings, separators=(",", ":"))
        name_lost[stores.HEADER.size + plain.index("another-network") // aes.BLOCK * aes.BLOCK] ^= 1
        for what, at, sector in (("no record", 0x78000, b"\x01\x00\x00not a record\0"),
                                 ("another key", 0xF9000, stores.written({"deviceid": IDENTITY.deviceid}, other)),
                                 ("the network's name lost", 0x78000, bytes(name_lost))):
            with self.subTest(what), self.assertRaisesRegex(scrub.Missed, f"settings hold at 0x{at:x} does not read"):
                scrub.scrub(with_codes(self.flash, at, sector))

    def test_a_store_sector_that_holds_nothing_is_erased(self):
        self.erased(0xF9000, bytes(stores.SECTOR))

    def test_a_setting_not_known_is_left_out_and_one_not_of_its_shape_made_up(self):
        settings = {**self.settings, "timers": [{"name": "the lamp by the door", "at": 7}], "zone": 5, "on": True,
                    "otaVer": "my own words", "sapChannel": [1, "x1"]}
        flash = with_codes(self.flash, 0x79000, stores.written(settings, KEY))
        taken = scrub.Taken()
        out = stores.read(scrub.scrub(flash, taken=taken)[0][0x79000:0x7A000], KEY)
        self.assertEqual(list(out), [name for name in settings if name in scrub.STORE_FIELDS])
        self.assertEqual((out["otaVer"], out["sapChannel"]), ("m0 000 00000", [0, "x0"]))
        self.assertIn(b"the lamp by the door", taken.values)

    def test_the_setup_networks_name_is_made_again_whosever_id_is_in_it(self):
        for name, made in (("ITEAD-1000fedcba", "ITEAD-1000000000"), ("Anna's lamp", "A000'0 0000")):
            with self.subTest(name):
                flash = with_codes(self.flash, 0x79000, stores.written({**self.settings, "sapSsid": name}, KEY))
                self.assertEqual(stores.read(scrub.scrub(flash)[0][0x79000:0x7A000], KEY)["sapSsid"], made)

    def test_a_field_not_made_up_stops_it_whatever_was_noted(self):
        copy = scrub.scrub(self.flash)[0]
        made = stores.read(copy[0x79000:0x7A000], KEY)
        code = scrub.apps(self.flash)
        self.assertEqual(scrub.family_leftovers(copy, self.flash, scrub.Taken(), KEY, code), [])
        for name, value in (("staSsid", "home"), ("staPwd", "secret"), ("sapPwd", "another"), ("deviceid", "1000ab0000"),
                            ("sapSsid", "ITEAD-1000ab0000"), ("staBssid", "12:34:56:0a:0b:0c"), ("sta_mac", "12-34-56-0A-0B-0C"),
                            ("distorHost", "home.example.test"), ("device_model", "Anna's lamp"), ("otaVer", "words"),
                            ("uiid", [7]), ("other", ""), ("zone", 0), ("distorLastIp", "192.0.2.7")):
            with self.subTest(name):
                sector = stores.written({**made, name: value}, KEY)
                self.assertEqual(scrub.family_leftovers(with_codes(copy, 0x79000, sector), self.flash, scrub.Taken(), KEY,
                                                        code), ["a store at 0x79000"])
        after = copy[0x79000:0x7A000][:-16] + b"something after "
        self.assertEqual(scrub.family_leftovers(with_codes(copy, 0x79000, after), self.flash, scrub.Taken(), KEY, code),
                         ["a store at 0x79000"])

    def test_a_store_sector_left_unread_stops_it(self):
        out = with_codes(scrub.scrub(self.flash)[0], 0xFA000, b"\x07" * 16)
        self.assertEqual(scrub.family_leftovers(out, self.flash, scrub.Taken(), KEY, scrub.apps(self.flash)),
                         ["a store at 0xfa000"])


# What an earlier record names of its owner, the live copy's, then an older
# network in the other alone; and what it holds past its fields: a second key.
RECORD = {**FIELDS, "sta_mac": "12:34:56:0c:0d:0e", "sap_mac": "16:34:56:0c:0d:0e", "staBssidSet": 1, "distorHost": "eu-disp.coolkit.cc",
          "distorLastIp": int.from_bytes(bytes([192, 0, 2, 77]), "little")}
OLDER = {**RECORD, "staSsid": OLD_SSID, "staPwd": OLD_PASSWORD, "staBssid": "12:34:56:0a:0a:0b"}
USER_KEY = "12345678-1234-4abc-8def-123456789abc"
RECORD_TEXTS = (*(RECORD[name] for name in ("staSsid", "staPwd", "deviceid", "factory_apikey", "staBssid", "sta_mac",
                                            "sap_mac")),
                *(OLDER[name] for name in ("staSsid", "staPwd", "staBssid")), "192.0.2.77", USER_KEY)


def with_record(live: bytes, other: bytes, extra: bytes = b"") -> bytes:
    """device(), keeping the earlier record in place of the stores: an app
    with no key, `live` first and `other` second, and `extra` where nothing
    names it."""
    image = app(bytes(32)) + b"new app " * 100
    flash = bytearray(device())
    for at in (*stores.SECTORS, 0x7A000, 0x7B000):
        flash[at:at + stores.SECTOR] = b"\xff" * stores.SECTOR
    flash[esp8266_boot.USER1:esp8266_boot.USER1 + len(image)] = image
    for at, sector in zip(esp8266_record.COPIES, (live, other)):
        flash[at:at + len(sector)] = sector
    flash[esp8266_record.FLAG] = 0
    flash[0x7A100:0x7A100 + len(extra)] = extra
    return with_app(bytes(flash), esp8266_boot.USER1)


def on_2_9(fields: dict) -> bytes:
    """A record as Sonoff's 2.9.0 writes it: more after its fields, past 2.6.1's length."""
    sector = bytearray(esp8266_record.written(fields))
    sector[0x174:0x21C] = bytes(0x21C - 0x174)
    sector[0x1E2:0x1E2 + len(USER_KEY)] = USER_KEY.encode()
    sector[0x215] = 1
    return bytes(sector)


class RecordTests(unittest.TestCase):
    """A flash keeping its settings in Sonoff's earlier clear record."""

    @classmethod
    def setUpClass(cls):
        macs = [bytes.fromhex(RECORD[name].replace(":", "")) for name in ("sta_mac", "staBssid")]
        forms = [form for text in RECORD_TEXTS for form in forms_of(text)] + [
            form for mac in macs for form in (mac, mac[::-1], mac.hex().encode(), mac.hex().upper().encode())]
        cls.forms = forms + [bytes([192, 0, 2, 77])]
        cls.before = with_record(on_2_9(RECORD), on_2_9(OLDER), b"|".join(cls.forms))
        cls.after, _ = scrub.scrub(cls.before)

    def copies(self, flash: bytes) -> list[dict]:
        return [esp8266_record.read(flash[at:at + stores.SECTOR]) for at in esp8266_record.COPIES]

    def test_nothing_either_copy_names_is_left_in_any_form(self):
        self.assertEqual([form in self.before for form in self.forms], [True] * len(self.forms))
        self.assertEqual([form for form in self.forms if form in self.after], [])

    def test_both_copies_are_written_again_field_by_field(self):
        for fields, was in zip(self.copies(self.after), (RECORD, OLDER)):
            self.assertEqual(fields, {
                **was, "staSsid": "*" * len(was["staSsid"]), "staPwd": "*" * len(was["staPwd"]),
                "deviceid": "1000000000", "factory_apikey": "00000000-0000-0000-0000-000000000000",
                "sapSsid": "ITEAD-1000000000", "staBssid": scrub.MADE_UP_ROUTER, "sta_mac": scrub.MADE_UP_MAC,
                "sap_mac": scrub.MADE_UP_MAC, "distorLastIp": 0})
        self.assertEqual(self.after[esp8266_record.FLAG], 0)
        for at in esp8266_record.COPIES:   # nothing past what is known, whatever its length
            self.assertEqual(self.after[at + 0x170:at + stores.SECTOR].strip(b"\0\xff"), b"")

    def test_a_server_not_eweLinks_and_a_name_or_model_not_known_are_made_up(self):
        odd = {**RECORD, "distorHost": "home.example.test", "distorPort": 8443, "sapSsid": "a name", "sapPwd": "a-password",
               "device_model": "Anna's lamp", "staBssid": scrub.BLANK_MACS[0], "staSsid": "caf\udce9 5"}
        made = {**odd, "distorHost": "h000.0000000.0000", "distorPort": 443, "sapSsid": "a 0000", "sapPwd": "*" * 10,
                "device_model": "A000'0 0000", "staSsid": "*" * 6, "staPwd": "*" * len(RECORD["staPwd"]),
                "deviceid": "1000000000", "factory_apikey": "00000000-0000-0000-0000-000000000000", "distorLastIp": 0,
                "sta_mac": scrub.MADE_UP_MAC, "sap_mac": scrub.MADE_UP_MAC}
        for fields in self.copies(scrub.scrub(with_record(*[esp8266_record.written(odd)] * 2))[0]):
            self.assertEqual(fields, made)

    def test_a_copy_with_one_record_stays_so(self):
        out, _ = scrub.scrub(with_record(on_2_9(RECORD), b""))
        self.assertTrue(esp8266_record.holds(out))
        self.assertEqual(out[0x79000:0x7A000], b"\xff" * stores.SECTOR)

    def test_a_sector_not_known_or_no_live_record_is_refused(self):
        live = on_2_9(RECORD)
        wordless = bytearray(live)
        wordless[esp8266_record.WORD_AT] ^= 1
        store = stores.written({"deviceid": IDENTITY.deviceid}, KEY)
        for what, flash in (("the other copy without its word", with_record(live, bytes(wordless))),
                            ("a store beside it", with_record(live, store)),
                            ("a factory record", with_codes(with_record(live, b""), 0xF9000, store)),
                            ("a store elsewhere", with_codes(with_record(live, b""), 0x7B000, store))):
            with self.subTest(what), self.assertRaisesRegex(scrub.Missed, "does not read"):
                scrub.scrub(flash)
        with self.assertRaisesRegex(scrub.Missed, "key"):
            scrub.scrub(with_record(bytes(wordless), live))   # the flag names the first

    def test_a_record_left_as_it_was_stops_it_whatever_was_noted(self):
        flash, code = self.before, scrub.apps(self.before)

        def left(at: int, sector: bytes) -> list[str]:
            return scrub.family_leftovers(with_codes(self.after, at, sector), flash, scrub.Taken(), None, code)

        made = esp8266_record.read(self.after[0x78000:0x79000])
        for at in esp8266_record.COPIES:
            self.assertEqual(left(at, esp8266_record.written(made)), [])
            for what, sector in (("whole", flash[at:at + stores.SECTOR]),
                                 ("what follows it", self.after[at:at + 0x215] + b"\1"),
                                 *((name, esp8266_record.written({**made, name: OLDER[name]})) for name in (
                                     "staSsid", "staPwd", "deviceid", "factory_apikey", "staBssid", "distorLastIp"))):
                with self.subTest(what, at=hex(at)):
                    self.assertEqual(left(at, sector), [f"a store at 0x{at:x}"])
        self.assertEqual(left(0xF9000, self.after[0x78000:0x79000]), ["a store at 0xf9000"])
        self.assertEqual(left(0x7B000, self.after[0x78000:0x79000]), ["what is not known at 0x7b000"])

    def test_a_record_left_on_a_flash_that_keeps_the_stores_is_erased_and_searched_for(self):
        for at in (0x78000, 0x7B000):
            with self.subTest(at=hex(at)):
                taken = scrub.Taken()
                out, _ = scrub.scrub(with_codes(device(), at, on_2_9(OLDER)), taken=taken)
                self.assertEqual(out[at:at + stores.SECTOR], b"\xff" * stores.SECTOR)
                self.assertLessEqual({OLD_SSID.encode(), OLD_PASSWORD.encode()}, set(taken.values))

    def test_a_model_that_keeps_more_in_clear_keeps_the_byte_that_says_which_is_live(self):
        fields = {**RECORD, "device_model": "PSF-BRA-GL"}
        out, _ = scrub.scrub(with_codes(with_record(*[esp8266_record.written(fields)] * 2), 0x7C000, SEEN))
        self.assertEqual(out[0x7A000:0x80000], b"\0".ljust(0x6000, b"\xff"))
        self.assertTrue(esp8266_record.holds(out))

    def test_the_copy_is_made_an_emulated_device(self):
        flash = starting(with_app(emulator_flash.built(readable_donor(), RECORD_APP, IDENTITY), esp8266_boot.USER1), False)
        copy, _ = scrub.scrub(flash, macs=[IDENTITY.mac])
        self.assertEqual(identity_left(copy), [])
        self.assertTrue(esp8266_record.holds(copy))
        other = emulator_flash.made_up(8)
        made = emulator_flash.from_readout(copy, other)
        self.assertEqual(emulator_flash.stub_device(made)["deviceid"], other.deviceid)

    def test_on_4_mb_too(self):
        self.assertEqual(scrub.scrub(on_map(self.before, 4))[0], on_map(self.after, 4))


# An owner's name for a device or a network, in several scripts.
NAMES = ("客厅的灯", "Кухня", "Σαλόνι", "éàüß", "غرفة")


class AnyScriptTests(unittest.TestCase):
    """A name with no ASCII letter in it, in a setting not known: made up as
    any other is."""

    def test_a_name_in_a_setting_not_known_is_searched_for(self):
        flash = bytearray(device())
        settings = stores.read(stores.current(bytes(flash), stores.SETTINGS), KEY)
        settings.update({f"name{n}": name for n, name in enumerate(NAMES[1:])}, channels=list(NAMES[:2]), lanPwd=NAMES[0])
        for at in stores.SETTINGS:
            flash[at:at + stores.SECTOR] = stores.written(settings, KEY)
        taken = scrub.Taken()
        out, _ = scrub.scrub(bytes(flash), taken=taken)
        self.assertEqual(stores.read(stores.current(out, stores.SETTINGS), KEY)["lanPwd"], "0" * len(NAMES[0].encode()))
        self.assertLessEqual({name.encode() for name in NAMES}, set(taken.values))

    def test_one_left_in_a_record_stops_it(self):
        # Within the record it is JSON-escaped, and the record encrypted.
        flash = device()
        out = scrub.scrub(flash)[0]
        settings = stores.read(stores.current(out, stores.SETTINGS), KEY)
        for name in NAMES:
            with self.subTest(name):
                copy = with_codes(out, 0x79000, stores.written({**settings, "other": name}, KEY))
                self.assertEqual(scrub.family_leftovers(copy, flash, scrub.Taken(), KEY, scrub.apps(flash)),
                                 ["a store at 0x79000"])

    def test_one_in_an_identity_a_conversion_kept_is_not_sent(self):
        for name in NAMES:
            with self.subTest(name):
                factory = {"device_model": "PSA-B01-GL", "deviceid": IDENTITY.deviceid, "factory_apikey": IDENTITY.apikey,
                           "sta_mac": IDENTITY.mac, "sap_mac": IDENTITY.mac, "uiid": "6", "name": name}
                flash = bytearray(device())
                at = esp8266_identity.SETTINGS_AT
                flash[at:at + stores.SECTOR] = esp8266_identity.esphome_settings(sonoff_identity.from_factory(factory),
                                                                                S20_SAVED_WORDS)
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

    def test_anything_left_where_a_code_may_be_stops_it_whatever_was_found(self):
        copy, code = scrub.scrub(self.plain, model="PSF-BRA-GL")[0], scrub.apps(self.plain)
        self.assertEqual(scrub.family_leftovers(copy, self.plain, scrub.Taken(), KEY, code, True), [])
        for shape, (at, data) in SHAPES.items():
            with self.subTest(shape):
                left = with_codes(copy, at, data)
                self.assertEqual(scrub.family_leftovers(left, self.plain, scrub.Taken(), KEY, code, True), [
                    "the chip seal" if at // 0x1000 == 0xF8 else f"what is not known at 0x{at & ~0xFFF:x}"])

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
        for model in ("PSF-BRA-GL", "PSF-B01-GL"):
            for what, flash in (("its CRC does not hold", with_app(self.plain, user2.start, sound=False)),
                                ("longer than its slot", with_codes(self.plain, user2.start, long))):
                with self.subTest(what, model=model):
                    out, _ = scrub.scrub(flash, model=model)
                    self.assertEqual(out[user2.start:0xF8000], b"\xff" * (0xF8000 - user2.start))
                    self.assertEqual(out[user1.start:user1.stop], flash[user1.start:user1.stop])
                    with self.assertRaisesRegex(scrub.Missed, "the app it starts, at 0x81000, is not whole"):
                        scrub.scrub(starting(flash, user2=True), model=model)
            spoilt = with_app(self.plain, user1.start, sound=False)
            with self.assertRaisesRegex(scrub.Missed, "the app it starts, at 0x1000, is not whole"):
                scrub.scrub(spoilt, model=model)
            unknown = with_codes(spoilt, esp8266_boot.live_params(spoilt), b"\x04\x9f")
            with self.assertRaisesRegex(scrub.Missed, "which it starts is not known"):
                scrub.scrub(unknown, model=model)

    def test_a_flash_not_of_the_size_its_header_says_is_refused(self):
        # Size map 0 has the SDK's parameters, which are kept, at 0x7D000.
        flash = with_codes(with_codes(self.plain, 0x7D000, SEEN), 3, b"\x00")
        self.assertEqual(esp8266_boot.layout(flash).params[0], 0x7D000)
        with self.assertRaisesRegex(scrub.Missed, "not the 524,288 its start-up code says"):
            scrub.scrub(flash, model="PSF-BRA-GL")


# The iFan04's record in clear, where its 3.5.0 and 3.6.1 were seen to keep it,
# with the Wi-Fi name and password both hold code to put there.
IFAN_WIFI = b'{"startup0":0,"last_sw_sta0":1,"repower_times":0,"ewSsid":"an old network","ewPwd":"its password"}\0'
IFAN_PLACES = (0x7C00C, 0x7D00C, 0x7DC0C, 0x7E80C)


class PlacesTests(unittest.TestCase):
    """On every model only what is known by its place is kept."""
    # As Tasmota keeps its settings, a network's and an MQTT server's names and passwords in one pool.
    TASMOTA = (b"\x01\x16\x01\x00" + bytes(0x177) + b"old-home-wifi\0old-home-password\0mqtt.example.test\0mqttuser\0"
               b"mqtt-secret\0").ljust(0x1000, b"\0")
    # As ESPHome keeps a network, first in its preferences.
    ESPHOME = b"old-home-wifi".ljust(33, b"\0") + b"old-home-password".ljust(65, b"\0")
    # What the firmware keeps as it runs, as on the public flashes on 3.8.2, and a TH10's, whose sensor's type is in it.
    RUNS = bytes.fromhex("000000000000000000000000000000f40100000100")

    @classmethod
    def setUpClass(cls):
        cls.flash = device()
        cls.copy = scrub.scrub(cls.flash, macs=[IDENTITY.mac])[0]

    def scrubbed(self, flash: bytes) -> bytes:
        return scrub.scrub(flash, macs=[IDENTITY.mac])[0]

    def test_what_another_firmware_left_is_erased_wherever_it_is(self):
        torn = bytearray(stores.written({"staSsid": "old-home-wifi", "staPwd": "old-home-password"}, KEY))
        torn[10] ^= 1
        gone = bytearray(stores.written({"staSsid": "old-home-wifi"}, bytes(range(100, 132))))
        gone[0] = 0
        clear = bytearray(esp8266_record.written(OLDER))
        clear[esp8266_record.WORD_AT] ^= 1
        remnant = b"old-home-wifi\0old-home-password\0api-key"
        spoilt = ea_image(irom=remnant.ljust(0x100, b"\x11"))[:-1] + b"!"
        without_user2 = with_codes(self.flash, 0x81000, b"\xff" * 0x1000)
        # Each of these at once, as each is a sector of its own.
        for size_map, clean, left in (
                (2, self.flash, {0xF4000: self.TASMOTA, 0xF5000: self.TASMOTA, 0xF7000: self.TASMOTA, 0xFB000: self.TASMOTA,
                                 0x72000: remnant, 0xE0000: remnant, 0x7A100: remnant, 0x7B000: bytes(torn)}),
                (2, without_user2, {0x81000: spoilt, 0xFB000: self.ESPHOME, 0x7B000: bytes(gone)}),
                (4, without_user2, {0x81000: spoilt, 0xF4000: self.TASMOTA, 0xFB000: self.ESPHOME, 0x7B000: bytes(clear)})):
            with self.subTest(size_map=size_map, at=[hex(at) for at in left]):
                flash = clean
                for at, data in left.items():
                    flash = with_codes(flash, at, data)
                out, wanted = self.scrubbed(on_map(flash, size_map)), on_map(self.scrubbed(clean), size_map)
                self.assertEqual([hex(at) for at in range(0, len(out), 0x1000) if out[at:at + 0x1000] != wanted[at:at + 0x1000]],
                                 [])

    def test_the_radios_calibration_is_kept_where_it_is_that(self):
        kept = with_codes(self.flash, 0xFB000, calibration())
        self.assertEqual(self.scrubbed(kept), with_codes(self.copy, 0xFB000, calibration()))
        for what, sector in (("after it", with_codes(calibration(), 0x274, b"home")),
                             ("its head", with_codes(calibration(), 0, b"home")),
                             ("its table", with_codes(calibration(), 0x84, b"home"))):
            with self.subTest(what):
                self.assertEqual(self.scrubbed(with_codes(self.flash, 0xFB000, sector)), self.copy)
                self.assertEqual(self.left(0xFB000, sector), ["what is not known at 0xfb000"])

    def left(self, at: int, data: bytes, taken: scrub.Taken | None = None) -> list[str]:
        """What the last look finds in the copy with `data` at `at`."""
        return scrub.family_leftovers(with_codes(self.copy, at, data), self.flash, taken or scrub.Taken(), KEY,
                                      scrub.apps(self.flash))

    def test_what_the_firmware_keeps_as_it_runs_is_kept_where_it_names_no_one(self):
        kept = with_codes(with_codes(with_codes(self.flash, 0x7C000, self.RUNS), 0x7D000, self.RUNS), 0x7E000, b"\1")
        self.assertEqual(self.scrubbed(kept)[0x7C000:0x7F000], kept[0x7C000:0x7F000])
        word = with_codes(kept, 0x7C020, b"new app \0")   # as its app has it
        self.assertEqual(self.scrubbed(word)[0x7C000:0x7F000], word[0x7C000:0x7F000])
        for what, data in (("timers", b'{"timers":[{"at":"0 7 * * 1"}]}'), ("UTF-8", "лампа".encode()),
                           ("UTF-16", "home-wifi".encode("utf-16le")), ("the chip id", MAC[3:]),
                           ("the chip id, reversed", MAC[:2:-1]), ("the MAC", MAC)):
            self.assertEqual(self.scrubbed(with_codes(kept, 0x7D020, data))[0x7C000:0x7F000], b"\xff" * 0x3000, what)
            for at in (0x7C020, 0x7D020, 0x7E020):
                with self.subTest(what, at=hex(at)):
                    taken = scrub.Taken()
                    taken.mac(MAC, bytes.fromhex("123456abcdef"))
                    self.assertEqual(self.left(at, data, taken), [f"what is not known at 0x{at & ~0xFFF:x}"])

    def test_the_byte_that_says_which_settings_are_live_is_kept_alone(self):
        for byte, left in ((0, 0), (1, 1), (0x41, 0xFF)):
            out = self.scrubbed(with_codes(self.flash, 0x7A000, bytes([byte]) + b"more"))
            self.assertEqual(out[0x7A000:0x7B000], bytes([left]).ljust(0x1000, b"\xff"))
        self.assertEqual(self.left(0x7A000, b"\0home"), ["what is not known at 0x7a000"])

    def test_its_copy_of_a_ca_is_kept_where_an_app_of_its_has_it(self):
        ca = b"new app "
        self.assertEqual(self.scrubbed(with_codes(self.flash, 0x7F000, ca + b"\0"))[0x7F000:0x7F009], ca + b"\0")
        self.assertEqual(self.scrubbed(with_codes(self.flash, 0x7F000, b"another CA")), self.copy)
        self.assertEqual(self.left(0x7F000, b"another CA"), ["what is not known at 0x7f000"])
        flash = with_codes(self.flash, 0x7F000, ca)   # but on a model that keeps more in clear
        out = scrub.scrub(flash, model="PSF-BRA-GL")[0]
        self.assertEqual(out[0x7F000:0x80000], b"\xff" * 0x1000)
        self.assertEqual(scrub.family_leftovers(with_codes(out, 0x7F000, ca), flash, scrub.Taken(), KEY,
                                                scrub.apps(flash), True), ["what is not known at 0x7f000"])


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
        with mock.patch.object(scrub, "_between", return_value=[]), \
                self.assertRaisesRegex(scrub.Missed, "what is not known at 0x7c000"):
            scrub.scrub(flash, model="PSF-BFB-GL")


class MadeUpTests(unittest.TestCase):
    def test_a_setting_is_made_up_of_its_own_type(self):
        for value, made in ((48271, 0), (-5, 0), (5, 0), (5.5, 0.0), (True, True), (None, None), ("+44 20", "+00 00"),
                            ({"front gate": [7, "x"]}, {"f0000 0000": [0, "x"]})):
            with self.subTest(value=value):
                got = scrub._made_up_whole(value, scrub.Taken(), "a setting")
                self.assertEqual((got, type(got)), (made, type(made)))

    def test_a_record_nested_too_deep_to_read_reads_as_none(self):
        body = aes.cbc_encrypt(KEY, stores.IV, b"[[[]]]")
        with mock.patch.object(scrub.json, "loads", side_effect=RecursionError):
            self.assertIsNone(scrub._read(body, KEY))


if __name__ == "__main__":
    unittest.main()

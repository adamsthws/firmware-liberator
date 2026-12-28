"""An ESP8266 device's Sonoff identity: its factory record, kept in
sonoff_identity's record as text in Tasmota's Rule3 or as its bytes at the
top of ESPHome's preferences, found there by what it says it is, rebuilt
from its eWeLink record where it has none, and written back into Sonoff's
stores; or the same fields of Sonoff's earlier record, kept and found alike.
A made-up device throughout."""
import struct
import unittest

from tests.espressif.test_esp8266_record import FIELDS as EARLIER, flash_of as earlier_flash
from tests.espressif.test_esp8266_stores import KEY
from tools.autoflash import kinds, tasmota_settings
from tools.espressif import esp8266_identity, esp8266_image, esp8266_record, esp8266_stores, sonoff_identity
from tools.espressif.sonoff_identity import IdentityError

FACTORY = {"device_model": "PSA-B01-GL", "deviceid": "10000ab001", "factory_apikey":
           "00000000-1111-2222-3333-444444444444", "sta_mac": "12:34:56:ab:cd:ef", "sap_mac": "12:34:56:ab:cd:ef",
           "uiid": "6"}
IDENTITY = sonoff_identity.from_factory(FACTORY)
# The words the made-up device's ESPHome saves: an S20's, as its model.
S20_SAVED_WORDS = kinds.SONOFF_S20.esphome_saved_words


def sonoff_app(model: str = FACTORY["device_model"], key: bytes = KEY) -> bytes:
    """A made-up user1 image of Sonoff's firmware: its IROM part, then an e9
    image whose data segment holds `key` and names `model`, sealed."""
    irom = b"\x00" * 64
    data = b"\x22" * 20 + key + model.encode() + b"\0" * 4
    data += b"\0" * (-len(data) % 4)
    e9 = (b"\xe9\x01\x00\x20" + struct.pack("<I", 0x40100004) + struct.pack("<II", 0x3FFE8B20, len(data)) + data)
    e9 += b"\0" * (15 - len(e9) % 16) + b"\xef"
    return esp8266_image.sealed(b"\xea\x04\x00\x20" + struct.pack("<I", 0x40100004) + struct.pack("<II", 0, len(irom))
                                + irom + e9 + bytes(4))


class FindTests(unittest.TestCase):
    def test_found_in_either_form_wherever_it_is(self):
        for kept in (sonoff_identity.to_record(IDENTITY), sonoff_identity.to_text(IDENTITY)):
            for around in (b"", b"\xff" * 100, b"SonoffID:" + b"\0" * 40):
                self.assertEqual(esp8266_identity.find(around + kept + b"\0" * 30), IDENTITY)
        self.assertIsNone(esp8266_identity.find(b"\xff" * 4096))

    def test_the_same_twice_is_either_and_two_that_differ_are_refused(self):
        kept = sonoff_identity.to_record(IDENTITY)
        other = sonoff_identity.to_text(sonoff_identity.from_factory({**FACTORY, "deviceid": "10000ab002"}))
        self.assertEqual(esp8266_identity.find(kept + b"\xff" * 50 + sonoff_identity.to_text(IDENTITY)), IDENTITY)
        for mixed in (kept + b"\0" + other, other + b"\0" * 9 + kept):
            with self.assertRaisesRegex(IdentityError, "more than one"):
                esp8266_identity.find(mixed)

    def test_given_the_devices_chips_another_chips_record_is_left_out(self):
        foreign = sonoff_identity.to_text(sonoff_identity.from_factory(
            {**FACTORY, "deviceid": "10000ab0f0", "sta_mac": "12:34:56:0a:0b:0c"}))
        both = sonoff_identity.to_record(IDENTITY) + b"\0" + foreign
        self.assertEqual(esp8266_identity.find(both, frozenset({0xABCDEF})), IDENTITY)
        self.assertIsNone(esp8266_identity.find(foreign, frozenset({0xABCDEF})))
        with self.assertRaisesRegex(IdentityError, "more than one"):
            esp8266_identity.find(both)


class KeptTests(unittest.TestCase):
    def test_in_esphome_its_preferences_end_with_the_records_bytes_the_rest_erased(self):
        sector = esp8266_identity.esphome_settings(IDENTITY, S20_SAVED_WORDS)
        kept = sonoff_identity.to_record(IDENTITY)
        end = esp8266_identity.ESPHOME_BYTES
        own = esp8266_identity.esphome_own(S20_SAVED_WORDS)
        # 128 words; ESPHome's own the S20's 58, as seen, and those of what a kind saves more.
        self.assertEqual((end, own), (512, 232))
        self.assertEqual([esp8266_identity.esphome_room(n) for n in (4, 8, 16)], [288, 272, 240])
        self.assertEqual(len(sector), esp8266_stores.SECTOR)
        self.assertEqual(sector[end - len(kept):end], kept)
        self.assertEqual(set(sector[:end - len(kept)]), {0xFF})
        self.assertEqual(set(sector[end:]), {0xFF})
        # ESPHome's own preferences take its words from the first: room left for them.
        self.assertGreaterEqual(end - len(kept), own)

    def test_a_record_that_would_reach_into_esphomes_own_preferences_is_refused(self):
        long = sonoff_identity.from_factory({**FACTORY, "extra": "x" * 62})
        self.assertEqual(len(sonoff_identity.to_record(long)), 300)
        room = esp8266_identity.esphome_room(S20_SAVED_WORDS)
        self.assertGreater(300, room)
        with self.assertRaisesRegex(IdentityError, f"does not fit the {room}"):
            esp8266_identity.esphome_settings(long, S20_SAVED_WORDS)
        # The room is the kind's: one saving less leaves more.
        roomier = next(n for n in range(S20_SAVED_WORDS, -1, -1) if esp8266_identity.esphome_room(n) >= 300)
        self.assertEqual(esp8266_identity.find(esp8266_identity.esphome_settings(long, roomier)), long)
        tasmota_settings.with_crc(esp8266_identity.tasmota_rule(bytes(4096), long))   # within Tasmota's rule

    def test_in_tasmota_it_is_rule3s_text_the_rest_of_its_settings_as_they_were(self):
        settings = bytes(range(256)) * 16
        kept = tasmota_settings.with_crc(esp8266_identity.tasmota_rule(settings, IDENTITY))
        text = sonoff_identity.to_text(IDENTITY)
        self.assertEqual(kept[0xC00:0xC00 + len(text) + 1], text + b"\0")
        self.assertEqual(kept[:0xC00], settings[:0xC00])
        self.assertEqual(kept[0xE00:tasmota_settings.CRC32], settings[0xE00:tasmota_settings.CRC32])
        self.assertEqual(esp8266_identity.find(kept), IDENTITY)

    def test_the_sizes_the_docs_give_for_the_made_up_s20(self):
        # docs/espressif-research.md and technical-details.md give these.
        record = sonoff_identity.to_record(IDENTITY)
        self.assertEqual((len(record), len(esp8266_identity.tasmota_text(IDENTITY)),
                          esp8266_identity.esphome_own(S20_SAVED_WORDS),
                          esp8266_identity.esphome_room(S20_SAVED_WORDS) - len(record)),
                         (227, 312, 232, 53))

    def test_rule3_has_room_to_spare_and_one_too_long_for_it_is_refused(self):
        self.assertLess(len(esp8266_identity.tasmota_text(IDENTITY)), esp8266_identity.TASMOTA_RULE_SIZE * 2 // 3)
        with self.assertRaisesRegex(IdentityError, "does not fit Tasmota's rule"):
            esp8266_identity.tasmota_text(sonoff_identity.from_factory({**FACTORY, "extra": "x" * 400}))

    def test_the_command_that_keeps_it_in_tasmota_is_rule3_with_its_text(self):
        self.assertEqual(esp8266_identity.tasmota_command(IDENTITY),
                         "Rule3 " + sonoff_identity.to_text(IDENTITY).decode())


class AccountTests(unittest.TestCase):
    def test_rebuilt_from_its_ewelink_record_its_macs_the_chips(self):
        device = {"deviceid": "10000ab001", "devicekey": FACTORY["factory_apikey"],
                  "extra": {"model": "PSA-B01-GL", "uiid": 6}}
        found = esp8266_identity.from_account(device, FACTORY["sta_mac"])
        self.assertEqual(found, IDENTITY)
        with self.assertRaisesRegex(IdentityError, "lacks"):
            esp8266_identity.from_account({**device, "devicekey": ""}, FACTORY["sta_mac"])

    def test_a_kind_that_is_none_or_empty_is_refused_never_written_as_text(self):
        device = {"deviceid": "10000ab001", "devicekey": FACTORY["factory_apikey"],
                  "extra": {"model": "PSA-B01-GL", "uiid": 6}}
        for uiid in (None, "", 0):
            with self.subTest(uiid=uiid), self.assertRaisesRegex(IdentityError, "lacks"):
                esp8266_identity.from_account({**device, "extra": {"model": "PSA-B01-GL", "uiid": uiid}},
                                              FACTORY["sta_mac"])

    def test_the_chip_its_factory_record_was_made_on(self):
        self.assertEqual(esp8266_identity.chip_of(IDENTITY), 0xABCDEF)
        for mac in ("", "not a mac", "12:34:56"):
            with self.subTest(mac=mac):
                self.assertIsNone(esp8266_identity.chip_of(sonoff_identity.from_factory({**FACTORY, "sta_mac": mac})))
        self.assertIsNone(esp8266_identity.chip_of(sonoff_identity.from_factory(
            {key: value for key, value in FACTORY.items() if key != "sta_mac"})))

    def test_its_settings_are_where_tasmota_writes_its_own(self):
        self.assertEqual(esp8266_identity.SETTINGS_SECTORS, tuple(range(0xFB000, 0xF3000, -0x1000)))

    def test_the_soft_aps_mac_is_the_stations_locally_administered(self):
        mac = FACTORY["sta_mac"]
        self.assertEqual(esp8266_identity.soft_ap_mac(mac)[2:], mac[2:])
        self.assertTrue(int(esp8266_identity.soft_ap_mac(mac)[:2], 16) & 2)


class StoresTests(unittest.TestCase):
    def test_both_copies_of_each_store_as_the_firmware_writes_them_wifi_and_account_given(self):
        written = esp8266_identity.stores_of(IDENTITY, KEY, ("home-wifi", "made-up-password"),
                                             ("disp.example.test", 443), "made-up-account-key")
        self.assertEqual(sorted(written), sorted((*esp8266_stores.SETTINGS, *esp8266_stores.FACTORY)))
        flash = bytearray(b"\xff" * 0x100000)
        for at, sector in written.items():
            flash[at:at + esp8266_stores.SECTOR] = sector
        self.assertEqual(esp8266_identity.from_stores(bytes(flash), sonoff_app()), IDENTITY)
        settings = esp8266_stores.read(esp8266_stores.current(bytes(flash), esp8266_stores.SETTINGS), KEY)
        self.assertEqual(list(settings), list(esp8266_identity.SETTINGS_DEFAULTS))
        self.assertEqual({key: settings[key] for key in ("staSsid", "staPwd", "distorHost", "distorPort",
                                                          "userApikey", "lanPwd", "sapSsid", "sapSsidLen")},
                         {"staSsid": "home-wifi", "staPwd": "made-up-password", "distorHost": "disp.example.test",
                          "distorPort": 443, "userApikey": "made-up-account-key",
                          "lanPwd": FACTORY["factory_apikey"], "sapSsid": "ITEAD-10000ab001", "sapSsidLen": 16})

    def test_a_factory_record_with_no_uiid_is_the_devices_identity(self):
        # A Dual R2's, written on 3.4.1, holds none: the device's own record still.
        no_uiid = {key: value for key, value in FACTORY.items() if key != "uiid"}
        flash = bytearray(b"\xff" * 0x100000)
        for at in esp8266_stores.FACTORY:
            flash[at:at + esp8266_stores.SECTOR] = esp8266_stores.written(no_uiid, KEY)
        self.assertEqual(esp8266_identity.from_stores(bytes(flash), sonoff_app()).factory, no_uiid)

    def test_no_factory_record_is_no_identity(self):
        self.assertIsNone(esp8266_identity.from_stores(b"\xff" * 0x100000, sonoff_app()))

    def test_an_app_cut_short_is_no_identity(self):
        written = esp8266_identity.stores_of(IDENTITY, KEY, ("home-wifi", "made-up-password"),
                                             ("disp.example.test", 443), "made-up-account-key")
        flash = bytearray(b"\xff" * 0x100000)
        for at, sector in written.items():
            flash[at:at + esp8266_stores.SECTOR] = sector
        # An ea header, its IROM part, then an e9 header cut off before its
        # segment table: struct reads past its end.
        cut = (b"\xea\x04\x00\x20" + struct.pack("<I", 0x40100004) + struct.pack("<II", 0, 4) + bytes(4)
               + b"\xe9\x01\x00\x20" + struct.pack("<I", 0x40100004))
        self.assertIsNone(esp8266_identity.from_stores(bytes(flash), cut))


class EarlierRecordTests(unittest.TestCase):
    # Its own network's name says another id, as nothing holds the two alike: the id is the id's field.
    FIELDS = {**EARLIER, "sapSsid": "ITEAD-1000fedcba"}

    def test_its_identity_is_the_fields_the_stores_keep_in_the_factory_record(self):
        found = esp8266_identity.from_earlier(earlier_flash(esp8266_record.written(self.FIELDS), flag=0))
        self.assertEqual(found.factory, {name: EARLIER[name] for name in FACTORY if name != "uiid"})
        self.assertEqual((found.deviceid, found.model), (EARLIER["deviceid"], EARLIER["device_model"]))
        self.assertEqual(esp8266_identity.chip_of(found), 0xABCDEF)

    def test_it_is_kept_in_either_firmwares_settings_and_found_again(self):
        # The longest each field can be, too.
        longest = {**self.FIELDS, "device_model": "M" * 20}
        for fields in (self.FIELDS, longest):
            found = esp8266_identity.from_earlier(earlier_flash(second=esp8266_record.written(fields)))
            with self.subTest(model=found.model):
                self.assertEqual(esp8266_identity.find(esp8266_identity.esphome_settings(found, S20_SAVED_WORDS)), found)
                self.assertEqual(esp8266_identity.find(esp8266_identity.tasmota_rule(bytes(4096), found)), found)

    def test_no_record_or_one_with_no_id_is_no_identity(self):
        self.assertIsNone(esp8266_identity.from_earlier(earlier_flash()))
        for name in ("deviceid", "factory_apikey", "device_model"):
            with self.subTest(name):
                self.assertIsNone(esp8266_identity.from_earlier(
                    earlier_flash(second=esp8266_record.written({**self.FIELDS, name: ""}))))


if __name__ == "__main__":
    unittest.main()

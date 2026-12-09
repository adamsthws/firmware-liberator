"""A device's Sonoff identity: taken from its settings, kept in its own sector,
and written into the settings of the next firmware - never its Wi-Fi; and
the same record holding an ESP8266's factory record, as its bytes or as
text."""
import json
import unittest
import zlib

from tools.espressif import nvs_image, sonoff_identity
from tools.espressif.inspect_stock_nvs import parse

FRAME = {"init": "true", "uiid": 190, "deviceid": "10000e32ab", "apikey": "00000000-1111-2222-3333-444444444444",
         "model": "SN-ESP32C3-S60-01", "sha256": "ab" * 32, "ssid": "Home-2G", "passwd": "secret",
         "dis_server": "disp.example.test", "dis_port": 443}


def sonoff_nvs(frame=FRAME):
    """Settings as Sonoff's firmware leaves them: the identity among much else."""
    items = [nvs_image.Item("nvs.net80211", "sta.ssid", "blob", b"\x07\0\0\0Home-2G".ljust(36, b"\0")),
             nvs_image.Item("frame_params", "content", "blob", json.dumps(frame).encode()),
             nvs_image.Item("data_backups", "content", "blob", b'{"init":"true","deviceid":"10000e32ab"}'),
             nvs_image.Item("productId", "productId", "blob", b"24440700000000\r\n"),
             nvs_image.Item("histEnergy", "day", "blob", b"\x01" * 400),
             nvs_image.Item("user_usual", "content", "blob", b'{"init":"true","chl0state":2}')]
    return nvs_image.build(items, 0x10000)


def read(partition):
    names, values = parse(partition)
    return {(names[space], key): value.data[:value.size] for (space, key), value in values.items()}


class IdentityTests(unittest.TestCase):
    def test_the_identity_is_a_few_entries_and_no_wifi(self):
        identity = sonoff_identity.from_nvs(sonoff_nvs())
        self.assertEqual([(i.namespace, i.key) for i in identity.items],
                         [("frame_params", "content"), ("data_backups", "content"), ("productId", "productId")])
        self.assertNotIn("ssid", identity.frame())
        self.assertNotIn("passwd", identity.frame())
        self.assertNotIn(b"Home-2G", sonoff_identity.to_sector(identity))
        self.assertNotIn(b"secret", sonoff_identity.to_sector(identity))
        self.assertEqual((identity.deviceid, identity.model), (FRAME["deviceid"], FRAME["model"]))
        self.assertEqual(identity.frame()["dis_server"], "disp.example.test")

    def test_settings_without_one_have_none(self):
        self.assertIsNone(sonoff_identity.from_nvs(b"\xff" * 0x10000))
        self.assertIsNone(sonoff_identity.from_nvs(sonoff_nvs({"init": "true"})))

    def test_the_sector_says_what_it_is(self):
        identity = sonoff_identity.from_nvs(sonoff_nvs())
        sector = sonoff_identity.to_sector(identity)
        self.assertEqual(len(sector), sonoff_identity.SECTOR_SIZE)
        self.assertTrue(sector.startswith(sonoff_identity.MAGIC))
        self.assertEqual(sonoff_identity.from_sector(sector), identity)

    def test_a_sector_not_whole_and_unchanged_is_not_taken(self):
        sector = bytearray(sonoff_identity.to_sector(sonoff_identity.from_nvs(sonoff_nvs())))
        self.assertIsNone(sonoff_identity.from_sector(b"\xff" * 4096))
        changed = bytearray(sector)
        changed[sonoff_identity.HEADER.size + 5] ^= 1
        self.assertIsNone(sonoff_identity.from_sector(bytes(changed)))
        other_version = bytearray(sector)
        other_version[8] = 3
        self.assertIsNone(sonoff_identity.from_sector(bytes(other_version)))
        self.assertIsNone(sonoff_identity.from_sector(bytes(sector[:30])))

    def test_a_sector_written_before_the_esp8266s_record_reads_and_is_written_alike(self):
        # As every sector on a device was written: version 1, each entry's data as hex.
        identity = sonoff_identity.from_nvs(sonoff_nvs())
        body = json.dumps([[i.namespace, i.key, i.kind, i.data.hex()] for i in identity.items],
                          separators=(",", ":")).encode()
        old = sonoff_identity.HEADER.pack(b"SonoffID", 1, len(body), zlib.crc32(body)) + body
        old += b"\xff" * (4096 - len(old))
        self.assertEqual(sonoff_identity.from_sector(old), identity)
        self.assertEqual(sonoff_identity.to_sector(identity), old)

    def test_its_repr_holds_no_key(self):
        self.assertNotIn(FRAME["apikey"], repr(sonoff_identity.from_nvs(sonoff_nvs())))
        self.assertNotIn(FACTORY["factory_apikey"], repr(sonoff_identity.from_factory(FACTORY)))

    def test_written_back_it_is_what_sonoffs_firmware_kept(self):
        identity = sonoff_identity.from_nvs(sonoff_nvs())
        written = read(sonoff_identity.nvs(identity, 0x10000))
        self.assertEqual(set(written), {(i.namespace, i.key) for i in identity.items})
        self.assertEqual(written[("productId", "productId")], b"24440700000000\r\n")
        # With the Wi-Fi Sonoff's firmware is to join, as it keeps it.
        frame = json.loads(read(sonoff_identity.nvs(identity, 0x10000, ("Other", "pw")))[("frame_params", "content")])
        self.assertEqual((frame["ssid"], frame["passwd"], frame["deviceid"]), ("Other", "pw", FRAME["deviceid"]))

    def test_rebuilt_from_the_account_record(self):
        record = {"deviceid": "10000e32ab", "devicekey": "00000000-1111-2222-3333-444444444444",
                  "extra": {"model": "SN-ESP32C3-S60-01", "uiid": 190}}
        identity = sonoff_identity.from_account(record, ("eu-dispd.coolkit.cc", 443), encrypted=False)
        frame = identity.frame()
        self.assertEqual((frame["deviceid"], frame["apikey"], frame["model"], frame["uiid"]),
                         ("10000e32ab", record["devicekey"], "SN-ESP32C3-S60-01", 190))
        self.assertEqual((frame["dis_server"], frame["dis_port"]), ("eu-dispd.coolkit.cc", 443))
        self.assertNotIn("sha256", frame)
        self.assertNotIn("encrypt_key", frame)
        backups = json.loads(identity.items[1].data)
        self.assertEqual((backups["deviceid"], backups["apikey"]), ("10000e32ab", record["devicekey"]))
        # A classic ESP32 device's firmware also keeps its key as encrypt_key.
        frame = sonoff_identity.from_account(record, ("eu-dispd.coolkit.cc", 443), encrypted=True).frame()
        self.assertEqual((frame["encrypt_key"], frame["is_encrypt"]), (record["devicekey"], True))
        with self.assertRaises(sonoff_identity.IdentityError):
            sonoff_identity.from_account({"deviceid": "x"}, ("h", 443), encrypted=False)


FACTORY = {"device_model": "PSA-B01-GL", "deviceid": "10000ab001", "factory_apikey":
           "00000000-1111-2222-3333-444444444444", "sta_mac": "12:34:56:ab:cd:ef", "sap_mac": "12:34:56:ab:cd:ef",
           "uiid": "6"}


class Esp8266RecordTests(unittest.TestCase):
    def test_the_esp8266s_is_the_same_record_its_factory_record_as_json(self):
        identity = sonoff_identity.from_factory(FACTORY)
        record = sonoff_identity.to_record(identity)
        magic, version, length, checksum = sonoff_identity.HEADER.unpack_from(record)
        self.assertEqual((magic, version, length), (b"SonoffID", 2, len(record) - sonoff_identity.HEADER.size))
        self.assertEqual(json.loads(record[sonoff_identity.HEADER.size:]), [["factory", "content", "json", FACTORY]])
        self.assertEqual(checksum, zlib.crc32(record[sonoff_identity.HEADER.size:]))
        self.assertEqual(sonoff_identity.from_record(record), identity)
        self.assertEqual(sonoff_identity.from_sector(sonoff_identity.to_sector(identity)), identity)
        self.assertEqual((identity.deviceid, identity.model, identity.factory), ("10000ab001", "PSA-B01-GL", FACTORY))

    def test_as_text_it_is_the_prefix_then_the_record_in_base64(self):
        identity = sonoff_identity.from_factory(FACTORY)
        text = sonoff_identity.to_text(identity)
        self.assertTrue(text.startswith(b"SonoffID:"))
        self.assertRegex(text[9:], rb"^[A-Za-z0-9_-]+$")    # no space, '+', '/' or '='
        self.assertEqual(sonoff_identity.from_text(text[9:]), sonoff_identity.to_record(identity))

    def test_whole_records_are_found_in_either_form_and_where(self):
        identity = sonoff_identity.from_factory(FACTORY)
        record, text = sonoff_identity.to_record(identity), sonoff_identity.to_text(identity)
        data = b"\xff" * 7 + record + b"\0" + text + b"\0" + record[:-1] + b"\0" + text[:-2] + b"\0"
        self.assertEqual(sonoff_identity.whole_records(data), [
            sonoff_identity.Kept(range(7, 7 + len(record)), False, identity),
            sonoff_identity.Kept(range(8 + len(record), 8 + len(record) + len(text)), True, identity)])

    def test_a_record_changed_lacking_or_mixed_is_none(self):
        record = bytearray(sonoff_identity.to_record(sonoff_identity.from_factory(FACTORY)))
        record[-5] ^= 1
        self.assertIsNone(sonoff_identity.from_record(bytes(record)))
        lacking = sonoff_identity.Identity((sonoff_identity.nvs_image.Item(
            "factory", "content", "json", json.dumps({**FACTORY, "factory_apikey": ""}).encode()),))
        self.assertIsNone(sonoff_identity.from_record(sonoff_identity.to_record(lacking)))
        both = sonoff_identity.Identity((*sonoff_identity.from_factory(FACTORY).items,
                                         *sonoff_identity.from_nvs(sonoff_nvs()).items))
        self.assertIsNone(sonoff_identity.from_record(sonoff_identity.to_record(both)))
        with self.assertRaisesRegex(sonoff_identity.IdentityError, "lacks"):
            sonoff_identity.from_factory({**FACTORY, "deviceid": 10000})

    def test_a_record_with_no_uiid_is_kept_as_the_device_has_it(self):
        # A Dual R2's, written on 3.4.1: 3.8.2 takes -1 for the field missing.
        no_uiid = {key: value for key, value in FACTORY.items() if key != "uiid"}
        identity = sonoff_identity.from_factory(no_uiid)
        self.assertEqual(identity.factory, no_uiid)
        self.assertEqual(sonoff_identity.from_record(sonoff_identity.to_record(identity)), identity)
        self.assertEqual(sonoff_identity.from_text(sonoff_identity.to_text(identity)[9:]),
                         sonoff_identity.to_record(identity))

    def test_a_json_entry_in_a_version_1_record_is_none(self):
        body = json.dumps([["factory", "content", "json", FACTORY]], separators=(",", ":")).encode()
        record = sonoff_identity.HEADER.pack(b"SonoffID", 1, len(body), zlib.crc32(body)) + body
        self.assertIsNone(sonoff_identity.from_record(record))

    @staticmethod
    def record(version: int, entries: list) -> bytes:
        body = json.dumps(entries, separators=(",", ":")).encode()
        return sonoff_identity.HEADER.pack(b"SonoffID", version, len(body), zlib.crc32(body)) + body

    def test_the_factory_record_only_as_json_and_json_only_for_the_factory_record(self):
        # The factory record as hex, in either version: no one's.
        as_hex = json.dumps(FACTORY, separators=(",", ":")).encode().hex()
        for version in (1, 2):
            with self.subTest(version=version):
                self.assertIsNone(sonoff_identity.from_record(self.record(version, [["factory", "content", "blob",
                                                                                     as_hex]])))
        # An ESP32's frame_params as JSON: no one's.
        self.assertIsNone(sonoff_identity.from_record(self.record(2, [["frame_params", "content", "json", FRAME]])))
        self.assertIsNotNone(sonoff_identity.from_record(self.record(2, [["factory", "content", "json", FACTORY]])))

    def test_a_record_nested_too_deep_is_none_never_an_error(self):
        for body in ("[" * 30000 + "]" * 30000, "[" * 9 + "]" * 9, '[["factory","content","json",' + "{\"a\":" * 20
                     + "1" + "}" * 20 + "]]"):
            with self.subTest(length=len(body)):
                record = sonoff_identity.HEADER.pack(b"SonoffID", 2, len(body), zlib.crc32(body.encode())) \
                    + body.encode()
                self.assertIsNone(sonoff_identity.from_record(record))
                self.assertEqual(sonoff_identity.whole_records(b"\0" + record), [])
        # Brackets inside its text count for nothing.
        deep_text = {**FACTORY, "device_model": "[[[[[[[[[[{{{{{{"}
        self.assertIsNotNone(sonoff_identity.from_record(self.record(2, [["factory", "content", "json", deep_text]])))


if __name__ == "__main__":
    unittest.main()

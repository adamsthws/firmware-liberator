"""A copy of an ESP32's flash leaves the computer with only what is listed as
naming nobody: each setting known to hold something of the owner's or the
device's, in every state an entry of it can be in; every setting not known;
and everything outside the settings and the firmware."""
import hashlib
import json
import struct
import unittest
import zlib

from tests.espressif.test_inspect_stock_nvs import entry, page, variable
from tests.espressif.test_nvs_store import erased
from tools.autoflash import inching
from tools.autoflash.anonymise import MADE_UP_MAC, Taken
from tools.espressif import ais_records, flashmap, layouts, nvs_store, scrub

SSID = b"ExampleNet"
OLD_SSID = b"OldNetwork-2"        # a network the device was on before
AP_SSID = b"ITEAD-1000abcdef"     # the device's own setup network, its device id in it
NOW, BEFORE = b"correct-horse-9", b"older-secret-1"
PMK = hashlib.pbkdf2_hmac("sha1", NOW, SSID, 4096, 32)
OLD_PMK = hashlib.pbkdf2_hmac("sha1", BEFORE, OLD_SSID, 4096, 32)
APIKEY = b"12345678-1234-4abc-8def-123456789abc"
ACCOUNT = b"00000000-1111-2222-3333-444444444444"
LICENSE = b"5a" * 32
ROUTER, OLD_ROUTER = bytes.fromhex("0a1b2c3d4e5f"), bytes.fromhex("0a1b2c3d4e60")
MAC = bytes.fromhex("1234560a0b0c")
MADE_MAC = bytes.fromhex(MADE_UP_MAC.replace(":", ""))
FRAME = (b'{"init":"true","uiid":190,"deviceid":"1000abcdef","apikey":"' + APIKEY + b'","encrypt_key":"' + APIKEY
         + b'","sha256":"' + LICENSE + b'","model":"SN-ESP32C3-NEW-01","ssid":"ExampleNet","passwd":"' + NOW
         + b'","dis_server":"eu-dispd.coolkit.cc","dis_port":443}\0')
MADE_KEY = b"10000000-0000-0000-0000-000000000000"
NVS_AT, NVS_SIZE = 0x9000, 0x10000
APP_AT, SPARE_AT, STORAGE_AT, PAST_AT, SIZE = 0x20000, 0x30000, 0x40000, 0x42000, 0x44000
PARTS = (("nvs", 1, 2, NVS_AT, NVS_SIZE), ("reserve", 1, 6, 0x19000, 0x4000), ("otadata", 1, 0, 0x1D000, 0x2000),
         ("phy_init", 1, 1, 0x1F000, 0x1000), ("ota_0", 0, 0x10, APP_AT, 0x10000), ("ota_1", 0, 0x11, SPARE_AT, 0x10000),
         ("storage", 1, 0x82, STORAGE_AT, 0x2000))


def firmware(body: bytes = b"Sonoff's code") -> bytes:
    """A whole firmware image of one segment holding `body`."""
    body = body.ljust(-(-len(body) // 4) * 4, b"\0")
    image = bytes([0xE9, 1]).ljust(12, b"\0") + struct.pack("<H", 5) + bytes(9) + b"\1"
    image += struct.pack("<II", 0x3C000020, len(body)) + body
    image = image.ljust(len(image) // 16 * 16 + 15, b"\0")
    checksum = 0xEF
    for byte in body:
        checksum ^= byte
    image += bytes([checksum])
    return image + hashlib.sha256(image).digest()


def table(parts=PARTS) -> bytes:
    entries = b"".join(flashmap.ENTRY_MAGIC + bytes([kind, subtype]) + struct.pack("<II", at, size)
                       + label.encode().ljust(16, b"\0") + bytes(4) for label, kind, subtype, at, size in parts)
    return entries + b"\xeb\xeb" + b"\xff" * 14 + hashlib.md5(entries).digest()


CHOICE = struct.pack("<I", 1) + b"\xff" * 20 + struct.pack("<II", 0xFFFFFFFF, zlib.crc32(struct.pack("<I", 1), 0xFFFFFFFF))


def whole(settings: bytes = b"", *writes: tuple[int, bytes]) -> bytes:
    """A flash laid out by PARTS, holding `settings` and then `writes`."""
    image = bytearray(b"\xff" * SIZE)
    for at, data in ((0, firmware(b"bootloader")), (flashmap.TABLE_AT, table()), (0x1D000, CHOICE),
                     (APP_AT, firmware()), (NVS_AT, settings), *writes):
        image[at:at + len(data)] = data
    return bytes(image)


def ssid_blob(name: bytes) -> bytes:
    return struct.pack("<I", len(name)) + name.ljust(32, b"\0")


def ap_info(name: bytes, password: bytes, router: bytes, key: bytes) -> bytes:
    """One of the networks ESP-IDF remembers in sta.apinfo."""
    return ssid_blob(name) + password.ljust(65, b"\0") + router + key + b"\3"


def settings(space: str, *rows: list[bytes]) -> bytes:
    """A page of one namespace's entries."""
    return page([entry(0, 0x01, space, data=b"\x01"), *(slot for row in rows for slot in row)])


def flash() -> bytes:
    nvs = page([
        entry(0, 0x01, "nvs.net80211", data=b"\x01"),
        entry(0, 0x01, "frame_params", data=b"\x02"),
        entry(0, 0x01, "user_unusual", data=b"\x03"),
        *variable(1, 0x41, "sta.ssid", ssid_blob(OLD_SSID)),   # replaced since: its bytes stay
        *variable(1, 0x41, "sta.ssid", ssid_blob(SSID)),
        *variable(1, 0x41, "ap.ssid", ssid_blob(AP_SSID)),
        *variable(1, 0x21, "sta.pswd", BEFORE + b"\0"),        # replaced since: its bytes stay
        *variable(1, 0x21, "sta.pswd", NOW + b"\0"),
        *variable(1, 0x41, "sta.pmk", PMK),
        *variable(1, 0x41, "sta.mac", MAC),
        *variable(2, 0x21, "content", FRAME),
        *variable(3, 0x21, "content", b'{"init":"true","finalUserApikey":"' + ACCOUNT + b'"}\0'),
    ])
    return whole(nvs, (PAST_AT, b"cfg:" + NOW + b";" + PMK + b";" + APIKEY + b";net=" + SSID))


def held(image: bytes) -> dict[tuple[str, str], bytes]:
    """The values a firmware would find in every NVS partition of `image`."""
    return {(item.space, item.key): item.data for part in flashmap.nvs_partitions(image)
            for item in nvs_store.items(image, part.offset, part.size)[0]}


def states(space: str, key: str, value: bytes):
    """A flash with that setting, in each state an entry of it can be in: (what
    state, flash)."""
    mark = entry(0, 0x01, space, data=b"\x01")
    rows = variable(1, 0x21, key, value)
    blank = variable(1, 0x21, key, b"\0")
    written = page([mark, *rows])
    torn, spoilt = bytearray(written), bytearray(written)
    torn[32] |= 3 << 2                         # the power cut before its first slot was marked
    spoilt[64 + 64] ^= 0x80                    # a byte lost, so its checksum fails
    half = len(value) // 2
    yield "written", whole(written)
    yield "erased", whole(erased(written, 1, len(rows)))
    yield "replaced, both marked written", whole(page([mark, *rows, *blank]))
    yield "torn", whole(bytes(torn))
    yield "spoilt", whole(bytes(spoilt))
    yield "of a page not read", whole(struct.pack("<I", 0xFFFFFFF0) + written[4:])
    yield "never marked", whole(written[:32] + b"\xff" * 32 + written[64:])
    yield "its namespace gone", whole(erased(written, 0))
    yield "in two parts", whole(
        page([mark, *variable(1, 0x42, key, value[:half], 0)], 0, nvs_store.FULL)
        + page([*variable(1, 0x42, key, value[half:], 1),
                entry(1, 0x48, key, data=struct.pack("<IBB", len(value), 2, 0))], 1))
    # As ESP-IDF leaves one that came with one entry free on its page.
    yield "in two parts, the first of nothing", whole(
        page([mark, *variable(1, 0x42, key, b"", 0)], 0, nvs_store.FULL)
        + page([*variable(1, 0x42, key, value, 1),
                entry(1, 0x48, key, data=struct.pack("<IBB", len(value), 2, 0))], 1))


FACTORY_VALUES = {
    "chip_mac": "1234560A0B0C", "device_model": "SN-ESP32C3-BASICR4-01", "deviceid": "1000abcdee",
    "factory_apikey": APIKEY.decode(), "sta_mac": "0A:1B:2C:3D:4E:5F", "sap_mac": "0A:1B:2C:3D:4E:60"}
FACTORY = ais_records.factory_record(FACTORY_VALUES, 138)
HEADER = ais_records.HEADER


def paired(host: str = "eu-disp.coolkit.cc", ssid: bytes = SSID, password: bytes = NOW, layout=(1, 142)) -> bytes:
    version, size = layout
    return ais_records.pair_with(struct.pack("<HH", 0x55AA, version) + bytes(size - 4), 443, host=host,
                                 ssid=ssid.decode(), password=password.decode())


def as_json(**fields) -> bytes:
    return json.dumps(fields, separators=(",", ":")).encode() + b"\0"


# Every setting known to hold something of someone's: its namespace, key and
# value, and what of that must be gone.
HOLDS = [
    ("nvs.net80211", "sta.ssid", ssid_blob(SSID), [SSID]),
    ("nvs.net80211", "sta.pswd", NOW.ljust(65, b"\0"), [NOW]),
    ("nvs.net80211", "sta.pmk", PMK, [PMK]),
    ("nvs.net80211", "sta.bssid", ROUTER, [ROUTER]),
    ("nvs.net80211", "sta.apinfo", ap_info(SSID, NOW, ROUTER, PMK) + ap_info(OLD_SSID, BEFORE, OLD_ROUTER, OLD_PMK)
     + b"\xff" * 420, [SSID, NOW, ROUTER, PMK, OLD_SSID, BEFORE, OLD_ROUTER, OLD_PMK]),
    ("nvs.net80211", "sta.mac", ROUTER, [ROUTER]),
    ("nvs.net80211", "ap.mac", ROUTER, [ROUTER]),
    ("nvs.net80211", "ap.ssid", ssid_blob(AP_SSID), [b"1000abcdef"]),
    ("nvs.net80211", "ap.passwd", NOW.ljust(65, b"\0"), [NOW]),
    ("nvs.net80211", "ap.pmk", PMK, [PMK]),
    ("nvs.net80211", "country", b"GB\0\x01\x0d\x14\0\0\0\0\0\0", [b"GB\0\x01"]),
    ("phy", "cal_mac", ROUTER, [ROUTER]),
    ("frame_params", "content", FRAME, [b"1000abcdef", APIKEY, LICENSE, SSID, NOW]),
    ("data_backups", "content", as_json(init="true", deviceid="1000abcdef", apikey=APIKEY.decode()),
     [b"1000abcdef", APIKEY]),
    ("user_unusual", "content", as_json(init="true", finalUserApikey=ACCOUNT.decode(), flashCipher="7b" * 16,
                                        timeZone=8, upgradeSequence="1733000000123"),
     [ACCOUNT, b"7b" * 16, b"timeZone", b"1733000000123"]),
    ("user_usual", "content", as_json(init="true", histDayLastTime="2026-01-02 03:04", timeZone=5.5, totalEnergy=77),
     [b"2026-01-02", b"timeZone", b"totalEnergy"]),
    ("PID", "content", as_json(PID="24440712345678"), [b"24440712345678"]),
    ("productId", "productId", b"24440712345678\r\n", [b"24440712345678"]),
    ("factory", "info", FACTORY, [b"1000abcdee", APIKEY, b"0A:1B:2C", b"0A0B0C"]),
    ("factory", "pid", b"24440712345678\0", [b"24440712345678"]),
    ("pair", "info", paired(), [SSID, NOW]),
    ("pair", "info", paired(layout=(1, 110)), [SSID, NOW]),
    ("pair", "info", paired(layout=(2, 176)), [SSID, NOW]),
    ("pair_bkp", "info", paired(), [SSID, NOW]),
    ("pair_run_param", "info", b"\1\0\0\0\xc0\xa8\x01\x42" + bytes(8), [b"\xc0\xa8\x01\x42"]),
    ("ewelink_device", "info", HEADER + ACCOUNT + bytes(4), [ACCOUNT]),
    ("device", "info", HEADER + ACCOUNT + bytes(4), [ACCOUNT]),
    ("device", "conf", HEADER + b"\5\6\7\x08", [b"\5\6\7\x08"]),
    ("ewelink_device", "conf", HEADER + b"\5\6\7\x08", [b"\5\6\7\x08"]),
    ("lan", "conf", HEADER + b"\1" + APIKEY + bytes(5), [APIKEY]),
    ("remote", "info", HEADER + b"\2" + b"remote-1" + bytes(215), [b"remote-1"]),
    ("scene", "conf3", HEADER + b"timer 07:30 weekdays" + bytes(40), [b"07:30"]),
    # Not listed: the owner's history and rules, and what the radio knows.
    ("evtLogName", "evtLogLog", b"\1\2\3\4switched on at 07:30".ljust(512, b"\0"), [b"07:30"]),
    ("histEnergy", "histEnergy3", b"\x11\x22\x33\x44" * 64, [b"\x11\x22\x33\x44"]),
    ("thHisData", "hisDataArr0", b"\x11\x22\x33\x44" * 64, [b"\x11\x22\x33\x44"]),
    ("auto", "autoConfigs", b"below 18.5".ljust(292, b"\0"), [b"below 18.5"]),
    ("bt_config.conf", "bt_cfg_key0", b"LE_LOCAL_KEY_IRK = " + b"9c" * 16 + b"\n", [b"9c" * 16]),
    ("wss_ca1", "wss_ca1", b"-----BEGIN CERTIFICATE-----" + b"Qk1" * 40, [b"Qk1Qk1"]),
    ("chip-factory", "dac-key", b"a private key of its own", [b"private key"]),
    ("somebody", "nickname", b"Kitchen lamp\0", [b"Kitchen lamp", b"somebody", b"nickname"]),
    ("nvs.net80211", "sta.new", b"Kitchen lamp\0", [b"Kitchen lamp", b"sta.new"]),
]


# Two flashes are compared by assertTrue, or by how many places were changed:
# assertEqual takes minutes to say where two differ.


class EveryStateTests(unittest.TestCase):
    def test_nothing_known_or_not_is_left_in_any_state(self):
        for space, key, value, secrets in HOLDS:
            for state, image in states(space, key, value):
                with self.subTest(f"{space}/{key}", state=state):
                    out, changed = scrub.scrub(image)
                    self.assertEqual(len(out), len(image))
                    self.assertGreater(changed, 0)
                    for secret in secrets:
                        self.assertNotIn(secret, out)
                    self.assertEqual(scrub.scrub(out)[1], 0)   # and scrubbed again, it is as it is

    def test_what_a_replaced_or_torn_entry_held_is_looked_for_elsewhere_too(self):
        for space, key, value, noted in (
                ("nvs.net80211", "sta.pswd", NOW + b"\0", NOW), ("frame_params", "content", FRAME, APIKEY),
                ("nvs.net80211", "sta.apinfo", ap_info(SSID, NOW, ROUTER, PMK)
                 + ap_info(OLD_SSID, BEFORE, OLD_ROUTER, OLD_PMK), BEFORE),
                ("user_unusual", "content", as_json(finalUserApikey=ACCOUNT.decode()), ACCOUNT)):
            for state, image in states(space, key, value):
                if state == "spoilt":   # the value is not what it was
                    continue
                with self.subTest(f"{space}/{key}", state=state):
                    taken = Taken()
                    scrub.scrub(image, taken)
                    self.assertIn(noted, taken.values)


    def test_a_copy_of_one_in_a_table_that_is_kept_goes_too(self):
        nvs = page([entry(0, 0x01, "nvs.net80211", data=b"\x01"), entry(0, 0x01, "outlets", data=b"\x02"),
                    *variable(1, 0x21, "sta.pswd", NOW + b"\0"),
                    *variable(2, 0x21, "conf", HEADER + NOW + b";" + PMK.hex().encode()[:20])])
        out, _ = scrub.scrub(whole(nvs))
        self.assertNotIn(NOW, out)
        self.assertEqual(held(out)["outlets", "conf"][:20], HEADER + b"*" * len(NOW) + b";")


class KeptTests(unittest.TestCase):
    """What the copy keeps, so that it starts as the device did."""

    def test_the_firmware_the_table_and_the_choice_of_app_stay(self):
        before = flash()
        out, _ = scrub.scrub(before)
        for at, size in ((0, len(firmware(b"bootloader"))), (flashmap.TABLE_AT, flashmap.TABLE_SIZE),
                         (0x1D000, 0x2000), (APP_AT, 0x10000)):
            self.assertEqual(out[at:at + size], before[at:at + size], hex(at))

    def test_the_settings_keep_their_form_and_their_length(self):
        out = held(scrub.scrub(flash())[0])
        frame = out["frame_params", "content"]
        self.assertEqual(len(frame), len(FRAME))
        self.assertEqual(json.loads(frame.rstrip(b"\0")), {
            "init": "true", "uiid": 190, "deviceid": "1000000000", "apikey": MADE_KEY.decode(),
            "encrypt_key": MADE_KEY.decode(), "sha256": "5" + "0" * 63, "model": "SN-ESP32C3-NEW-01",
            "ssid": "*" * len(SSID), "passwd": "*" * len(NOW), "dis_server": "eu-dispd.coolkit.cc", "dis_port": 443})
        self.assertEqual(out["nvs.net80211", "sta.ssid"], ssid_blob(b"*" * len(SSID)))
        self.assertEqual(out["nvs.net80211", "sta.pswd"], b"*" * len(NOW) + b"\0")
        self.assertEqual(out["nvs.net80211", "ap.ssid"], b"\xff" * 36)

    def test_the_account_becomes_the_devices_own_made_up_key(self):
        # A firmware that meets another account clears its settings: the
        # emulator's stand-in for eWeLink gives the device's own.
        out = held(scrub.scrub(flash())[0])
        self.assertEqual(json.loads(out["user_unusual", "content"].rstrip(b"\0"))["finalUserApikey"], MADE_KEY.decode())
        ais = page([entry(0, 0x01, "factory", data=b"\x01"), entry(0, 0x01, "device", data=b"\x02"),
                    *variable(1, 0x21, "info", FACTORY), *variable(2, 0x21, "info", HEADER + ACCOUNT + bytes(4))])
        self.assertEqual(held(scrub.scrub(whole(ais))[0])["device", "info"], HEADER + MADE_KEY + bytes(4))

    def test_the_factory_record_keeps_its_kind_and_its_seal(self):
        record = held(scrub.scrub(whole(settings("factory", variable(1, 0x21, "info", FACTORY))))[0])["factory", "info"]
        text = {name: ais_records.text(record, ais_records.FACTORY_FIELDS, name) for name in ais_records.FACTORY_FIELDS}
        self.assertEqual(text, {"chip_mac": b"123456ABCDEF", "device_model": b"SN-ESP32C3-BASICR4-01",
                                "deviceid": b"1000000000", "factory_apikey": MADE_KEY,
                                "sta_mac": b"12:34:56:AB:CD:EF", "sap_mac": b"12:34:56:AB:CD:EF"})
        self.assertEqual(record[ais_records.FACTORY_UIID:ais_records.FACTORY_DIGEST],
                         FACTORY[ais_records.FACTORY_UIID:ais_records.FACTORY_DIGEST])
        self.assertEqual(record, ais_records.resealed(record))

    def test_a_model_of_another_form_is_made_up(self):
        record = ais_records.factory_record(dict(FACTORY_VALUES, device_model="Kitchen lamp"), 138)
        out = held(scrub.scrub(whole(settings("factory", variable(1, 0x21, "info", record))))[0])["factory", "info"]
        self.assertEqual(ais_records.text(out, ais_records.FACTORY_FIELDS, "device_model"), b"K000000 0000")

    def test_the_pair_record_keeps_its_server_where_it_is_ewelinks(self):
        for host, kept in (("eu-disp.coolkit.cc", b"eu-disp.coolkit.cc"), ("cloud.example.org", b"")):
            image = whole(settings("pair", variable(1, 0x21, "info", paired(host))))
            record = held(scrub.scrub(image)[0])["pair", "info"]
            self.assertEqual(ais_records.text(record, ais_records.PAIR_FIELDS, "host"), kept)
            self.assertEqual(struct.unpack_from("<H", record, ais_records.PAIR_PORT)[0], 443)
            self.assertEqual(ais_records.text(record, ais_records.PAIR_FIELDS, "ssid"), b"*" * len(SSID))

    def test_a_record_of_a_version_not_known_is_blanked_past_its_header(self):
        record = b"\xaa\x55\x03\x00" + b"\xbb\x01some-host.example" + NOW + SSID + APIKEY
        for space in ("pair", "factory"):
            out = held(scrub.scrub(whole(settings(space, variable(1, 0x21, "info", record))))[0])
            self.assertEqual(out[space, "info"], record[:4] + bytes(len(record) - 4))

    def test_the_radio_and_meter_settings_stay(self):
        usual = as_json(init="true", pulse0state=False, pulse0time=500, startup0=2, chl0state=1, deviceMode=2,
                        calibrate_time=8000, thresholdP1=3680000)
        unusual = as_json(init="true", volChgFlg=False, calib_coefficient0="1,2,[0.970000,-123456,3]")
        kept = {("nvs.net80211", "sta.chan"): b"\x06", ("phy", "cal_data"): bytes(range(256)) * 7,
                ("MapSheet", "volHumMap"): bytes(range(160)), ("outlets", "conf"): HEADER + bytes(range(64)),
                ("user_usual", "content"): usual, ("user_unusual", "content"): unusual}
        for (space, key), value in kept.items():
            row = [entry(1, 0x01, key, data=value)] if len(value) == 1 else variable(1, 0x21, key, value)
            with self.subTest(f"{space}/{key}"):
                image = whole(settings(space, row))
                self.assertEqual(scrub.scrub(image)[1], 0)

    def test_inching_stays_in_each_form_a_firmware_keeps_it_in(self):
        for form in inching.FORMS.values():
            names = [name.format(relay) for name in (form.state, form.time, form.action) if name for relay in (0, 1)]
            value = as_json(init="true", **{name: 1 for name in names})
            for space in inching.SPACES:
                with self.subTest(space, names=names):
                    image = whole(settings(space, variable(1, 0x21, "content", value)))
                    self.assertEqual(scrub.scrub(image)[1], 0)

    def test_a_kept_setting_of_another_form_is_dropped(self):
        for space, key, row in (
                ("nvs.net80211", "sta.chan", variable(1, 0x21, "sta.chan", b"Kitchen lamp\0")),
                ("nvs.net80211", "sta.pswd", [entry(1, 0x08, "sta.pswd", data=b"\1\2\3\4\5\6\7\x08")]),
                ("phy", "cal_data", variable(1, 0x21, "cal_data", bytes(1905))),
                ("phy", "cal_mac", variable(1, 0x21, "cal_mac", b"Kitchen lamp\0")),
                ("user_usual", "content", variable(1, 0x21, "content", b"Kitchen lamp\0")),
                ("user_usual", "content", variable(1, 0x21, "content", b'["Kitchen lamp"]\0'))):
            with self.subTest(f"{space}/{key}"):
                self.assertNotIn((space, key), held(scrub.scrub(whole(settings(space, row)))[0]))

    def test_a_json_field_of_another_form_or_not_known_is_left_out(self):
        value = as_json(init="Kitchen", pulse0state={"at": "07:30"}, pulse0time="07:30", startup0=1733000000123,
                        chl0state=True, sonsRoom="Kitchen", model="SN-ESP32C3-NEW-01")
        out = held(scrub.scrub(whole(settings("user_usual", variable(1, 0x21, "content", value))))[0])
        self.assertEqual(json.loads(out["user_usual", "content"].rstrip(b"\0")), {"chl0state": True})
        frame = as_json(model="Kitchen lamp!", dis_server="cloud.example.org", uiid=190)
        out = held(scrub.scrub(whole(settings("frame_params", variable(1, 0x21, "content", frame))))[0])
        self.assertEqual(json.loads(out["frame_params", "content"].rstrip(b"\0")), {"uiid": 190})

    def test_a_network_named_as_a_firmware_word_does_not_spoil_the_settings(self):
        value = as_json(init="true", testModeFlag=0, pulse0time=1000)
        for name in (b"Mode", b"true", b"1000", b"init", b"content", b"user_usual"):
            with self.subTest(name):
                nvs = page([entry(0, 0x01, "nvs.net80211", data=b"\x01"), entry(0, 0x01, "user_usual", data=b"\x02"),
                            *variable(1, 0x21, "sta.ssid", ssid_blob(name)), *variable(2, 0x21, "content", value)])
                out = held(scrub.scrub(whole(nvs))[0])
                self.assertEqual(out["user_usual", "content"], value)
                self.assertEqual(out["nvs.net80211", "sta.ssid"], ssid_blob(b"*" * len(name)))


    def test_a_mac_field_not_filled_in_does_not_spoil_what_is_empty(self):
        # Its bytes, all 0 but one, are in every empty record too.
        nvs = page([entry(0, 0x01, "phy", data=b"\x01"), entry(0, 0x01, "scene", data=b"\x02"),
                    *variable(1, 0x21, "cal_mac", b"\1" + bytes(5)), *variable(2, 0x21, "conf1", HEADER + bytes(500))])
        out = held(scrub.scrub(whole(nvs))[0])
        self.assertEqual(out["scene", "conf1"], HEADER + bytes(500))
        self.assertEqual(out["phy", "cal_mac"], MADE_MAC)


class FieldTests(unittest.TestCase):
    """The Wi-Fi's own fields, however they were left."""

    def kept(self, space: str, key: str, value: bytes) -> bytes:
        return held(scrub.scrub(whole(settings(space, variable(1, 0x21, key, value))))[0])[space, key]

    def test_a_short_name_or_password_goes_too(self):
        self.assertEqual(self.kept("nvs.net80211", "sta.ssid", ssid_blob(b"Hm")), ssid_blob(b"**"))
        self.assertEqual(self.kept("nvs.net80211", "sta.pswd", b"pw1\0"), b"***\0")
        self.assertIn(b'"passwd":"***"', self.kept("frame_params", "content", as_json(ssid="Hm", passwd="pw1")))

    def test_one_cleared_by_its_first_byte_or_its_length_keeps_nothing(self):
        for value in (bytes(5) + OLD_SSID[1:].ljust(31, b"\0"), bytes(4) + OLD_SSID.ljust(32, b"\0"),
                      ssid_blob(b"Hm")[:7] + OLD_SSID.ljust(29, b"\0")):
            taken = Taken()
            out, _ = scrub.scrub(whole(settings("nvs.net80211", variable(1, 0x21, "sta.ssid", value))), taken)
            self.assertNotIn(OLD_SSID[2:], out)
            self.assertTrue(any(OLD_SSID[1:] in name for name in taken.names))
        self.assertEqual(self.kept("nvs.net80211", "sta.pswd", b"\0" + BEFORE.ljust(64, b"\0")), bytes(65))
        record = bytearray(paired())
        record[71] = 0
        self.assertNotIn(NOW[1:], self.kept("pair", "info", bytes(record)))
        self.assertEqual(self.kept("productId", "productId", b"\x004440712345678\r\n"), bytes(16))

    def test_a_name_record_of_another_size_is_made_never_given(self):
        for value in (b"\7", ssid_blob(SSID)[:20], ssid_blob(SSID) + SSID):
            self.assertEqual(self.kept("nvs.net80211", "sta.ssid", value), b"\xff" * len(value))

    def test_a_slot_never_given_a_password_takes_nothing_else_with_it(self):
        # Seen on a real S60: password entries of erased flash, 0xFF, which is
        # in every empty part of the flash too.
        image = whole(settings("nvs.net80211", variable(1, 0x21, "sta.pswd", b"\xff" * 65),
                               variable(1, 0x21, "sta.apinfo", b"\xff" * 700)))
        self.assertEqual(scrub.scrub(image)[1], 0)

    def test_a_name_in_no_known_encoding_goes_without_its_setting(self):
        value = b'{"init":"true","ssid":"Caf\xe9-net","passwd":"' + NOW + b'","uiid":190}\0'
        self.assertEqual(json.loads(self.kept("frame_params", "content", value).rstrip(b"\0")),
                         {"init": "true", "ssid": "*" * 8, "passwd": "*" * len(NOW), "uiid": 190})

    def test_an_identity_in_any_script_is_made_up_too(self):
        for value in ("客厅的灯", "Кухня", "Σαλόνι", "éàüß"):
            with self.subTest(value):
                made = b"0" * len(value.encode())
                frame = json.dumps({"apikey": value}, ensure_ascii=False, separators=(",", ":")).encode()
                self.assertEqual(self.kept("frame_params", "content", frame), b'{"apikey":"' + made + b'"}')
                record = self.kept("factory", "info", ais_records.factory_record(
                    dict(FACTORY_VALUES, deviceid=value), 138))
                self.assertEqual(ais_records.text(record, ais_records.FACTORY_FIELDS, "deviceid"), made)

    def test_the_chips_own_macs_are_made_the_ones_the_caller_gives(self):
        taken = Taken()
        taken.mac(MAC, MADE_MAC)
        taken.mac(MAC[:5] + b"\x0d", MADE_MAC[:5] + b"\xf0")
        image = whole(settings("nvs.net80211", variable(1, 0x21, "sta.mac", MAC),
                               variable(1, 0x21, "ap.mac", MAC[:5] + b"\x0d")))
        out = held(scrub.scrub(image, taken)[0])
        self.assertEqual(out["nvs.net80211", "sta.mac"], MADE_MAC)
        self.assertEqual(out["nvs.net80211", "ap.mac"], MADE_MAC[:5] + b"\xf0")


class OutsideTests(unittest.TestCase):
    """Everything outside the settings."""

    def test_nothing_but_the_firmware_is_left(self):
        after = APP_AT + len(firmware())
        for name, at in (("before the table", 0x4000), ("in the table's sector", flashmap.TABLE_AT + 0x800),
                         ("in a partition not known", 0x19000), ("in the choice of app", 0x1D800),
                         ("in its label", 0x1D004), ("in phy_init", 0x1F000), ("past the app in its slot", after),
                         ("in a slot with no app", SPARE_AT), ("in a file system", STORAGE_AT),
                         ("past every partition", PAST_AT)):
            with self.subTest(name):
                out, changed = scrub.scrub(whole(b"", (at, b"Kitchen lamp")))
                self.assertGreater(changed, 0)
                self.assertTrue(out == whole())

    def test_a_slot_whose_firmware_is_not_whole_is_erased(self):
        cut = bytearray(firmware(b"half an update"))
        cut[40] ^= 1
        self.assertTrue(scrub.scrub(whole(b"", (SPARE_AT, bytes(cut))))[0] == whole())
        self.assertTrue(scrub.scrub(whole(b"", (SPARE_AT, firmware()[:30])))[0] == whole())

    def test_the_radios_published_settings_stay(self):
        image = whole(b"", (0x1F000, scrub.PHY_MAGIC + bytes(range(128)) + scrub.PHY_MAGIC))
        self.assertEqual(scrub.scrub(image)[1], 0)

    def test_a_password_the_firmware_holds_is_left_in_the_firmware(self):
        # A real S60's setup-network password is in its app: it is Sonoff's, the
        # same on every device, and the app must stay byte for byte to start.
        app = firmware(b"setup:" + NOW + APIKEY)
        out, _ = scrub.scrub(flash()[:APP_AT] + app.ljust(0x10000, b"\xff") + flash()[SPARE_AT:])
        self.assertEqual(out[APP_AT:APP_AT + len(app)], app)
        self.assertNotIn(NOW, out[:APP_AT] + out[SPARE_AT:])

    def test_a_flash_with_no_table_is_refused(self):
        with self.assertRaisesRegex(ValueError, "no partition table"):
            scrub.scrub(b"\xff" * 0x20000)


def basicr4_flash(**settings: bytes) -> bytes:
    """A whole flash laid out on a real BASICR4's table, the one published
    (its settings in nvs, after the Matter SDK's nvs_matter and nvs_matter_bkp,
    and its fctry after the apps), each partition named in `settings` holding
    those NVS pages."""
    layout = layouts.SONOFF_BASICR4
    image = bytearray(b"\xff" * 0x400000)
    image[layout.sonoff_table_at:layout.sonoff_table_at + flashmap.TABLE_SIZE] = layout.table
    offsets = {partition.label: partition.offset for partition in flashmap.partitions(bytes(image))}
    for label, pages in settings.items():
        image[offsets[label]:offsets[label] + len(pages)] = pages
    return bytes(image)


class NvsPartitionsTests(unittest.TestCase):
    def test_every_nvs_partition_is_scrubbed_and_other_ones_erased(self):
        store = flash()[NVS_AT:NVS_AT + nvs_store.PAGE]
        for label in ("nvs", "nvs_matter", "nvs_matter_bkp", "fctry"):
            with self.subTest(label):
                out, _ = scrub.scrub(basicr4_flash(**{label: store}))
                for secret in (NOW, BEFORE, SSID, OLD_SSID, PMK, APIKEY, ACCOUNT, b"1000abcdef"):
                    self.assertNotIn(secret, out, secret)
                self.assertIn(("frame_params", "content"), held(out))
        out, _ = scrub.scrub(basicr4_flash(esp_secure_cert=b"a private key"))
        self.assertTrue(out == basicr4_flash())


class EfuseTests(unittest.TestCase):
    def test_an_esp32c3s_keeps_its_settings_and_calibration_alone(self):
        for size in (336, flashmap.ESP32C3_EFUSE_SIZE):
            before = bytearray(range(1, 256)) * 5
            before = bytes(before[:size])
            taken = Taken()
            out = scrub.efuse(before, taken)
            self.assertEqual(flashmap.mac_of_efuse(out), MADE_UP_MAC)
            same = [at for at in range(size) if out[at] == before[at]]
            self.assertEqual(same, [*range(0x18), *range(0x1E, 0x30), *range(0x40, 0x50)])
            self.assertFalse(out[0x30:0x40].strip(b"\0") or out[0x50:].strip(b"\0"))
            self.assertIn(before[0x30:0x40], taken.whole)

    def test_a_classic_esp32s_keeps_its_first_block_and_calibration_word(self):
        before = bytearray(range(1, 125))
        before[4:12] = flashmap.esp32_efuse("12:34:56:0a:0b:0c")[4:12]
        out = scrub.efuse(bytes(before), Taken())
        self.assertEqual(flashmap.mac_of_efuse(out), MADE_UP_MAC)
        self.assertEqual(out[4:12], flashmap.esp32_efuse(MADE_UP_MAC)[4:12])
        self.assertEqual((out[:4], out[12:28], out[104:108]), (before[:4], before[12:28], before[104:108]))
        self.assertFalse((out[28:104] + out[108:]).strip(b"\0"))


if __name__ == "__main__":
    unittest.main()

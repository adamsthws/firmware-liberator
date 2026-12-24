"""A copy of a Beken device's flash leaves the computer with only what is listed
as naming no one, and what the firmware does not start without: each setting
known to hold something, in every state a node can be in, every one not known,
and everything outside the stores."""
import json
import struct
import unittest

from tools.autoflash import anonymise
from tools.autoflash.anonymise import Taken
from tools.beken import ef40, rbl, scrub
from tools.beken.rebuild_dump import stripe

PASSWORD, OLD_PASSWORD = b"correct-horse-9", b"older-pass-1"
SSID, OLD_SSID = b"ExampleNet", b"OldNetwork-2"
# The factory record as an S61 holds it: base64 of ciphertext (made up here).
FACTORY = b"cXVpdGUtbWFkZS11cC1mYWN0b3J5LXJlY29yZC1ub3QtYS1kZXZpY2Vz"
APIKEY = b"12345678-1234-4abc-8def-123456789abc"
ACCOUNT = b"00000000-1111-2222-3333-444444444444"
CERT = b"5a" * 32
SERIAL = b"EX12345678901234"
TIMER = b'{"i":1,"enabled":true,"type":"repeat","at":"31 7 * * 1,2","do":{"switches":[{"switch":"on","outlet":0}]}}'
CONF = (b'{"configure":[{"outlet":0,"startup":"off","enableDelay":0,"width":35000}],'
        b'"pulses":[{"outlet":0,"pulse":"on","switch":"off","width":2500}],"offBrightness":50}')
INFO = b'{"switches":[{"outlet":0,"switch":"off"}],"triggerType":7,"alarmReportError1":false}'
SETTINGS = {b"wifi-ssid": SSID, b"wifi-pass": PASSWORD, b"factory": FACTORY, b"user": b"user",
            b"outlet&conf": CONF, b"outlet&info": INFO, b"lan&info": b'{"encrypt":true}', b"timerI1": TIMER,
            b"apiKey": APIKEY, b"elecCalibCoef": bytes(range(80)), b"elecCalibFlag": b"\1"}
TLV = b"TLV\0" + struct.pack("<I", 24) + bytes.fromhex("1234560a0b0c") + b"\x11" * 18
KEY = b"the page the credentials are decrypted with".ljust(0x1000, b"k")


def region(name: str) -> range:
    return {"store": scrub.STORE, "matter": scrub.MATTER_STORE}[name]


def matter_factory(serial: bytes = SERIAL) -> bytes:
    """Matter's factory record as an S61's 1.0.2 keeps it, made up."""
    record = bytearray(scrub.MATTER_SIZE)
    record[:4] = scrub.MATTER_MAGIC
    for at, value in ((8, struct.pack("<II", 2222, 10000)), (0x14, b"c2FsdHk" * 6 + b"x="), (0x44, b"dmVyaWZ5" * 16),
                      (0xCC, b"EXAMPLE"), (0x10C, b"Smart Switch"), (0x14C, serial)):
        record[at:at + len(value)] = value
    record[4:8] = scrub.matter_crc(bytes(record[8:])).to_bytes(4, "little")
    return bytes(record)


def app(firmware: bytes = b"\x05" * 1000) -> tuple[tuple[int, bytes], tuple[int, bytes]]:
    """The app partition's firmware and its RBL header, as the bootloader leaves them."""
    header = rbl.pack(firmware, version="1.0.0")[:rbl.HEADER]
    return (scrub.APP.start, stripe(firmware)), (scrub.APP.stop - len(stripe(header)), stripe(header))


def whole(store: bytes, *writes: tuple[int, bytes], matter: bytes = b"") -> bytes:
    """A device's flash with this settings store, and then `writes`."""
    image = bytearray(b"\xff" * 0x400000)
    for at, data in ((0, stripe(b"\x07" * 320)), *app(), (scrub.FACTORY.start, TLV), (scrub.STORE.start, store),
                     (scrub.KEY.start, KEY), (scrub.MATTER_STORE.start, matter or ef40.build({}, len(scrub.MATTER_STORE))),
                     (scrub.MATTER_FACTORY.start, matter_factory()), *writes):
        image[at:at + len(data)] = data
    return bytes(image)


def store(values: dict[bytes, bytes], *after: bytes) -> bytes:
    """A store of these values, with raw nodes after them in its first sector."""
    built = bytearray(ef40.build(values, len(scrub.STORE)))
    at = len(bytes(built[:ef40.SECTOR]).rstrip(b"\xff"))
    for node in after:
        built[at:at + len(node)] = node
        at += len(node)
    assert at <= ef40.SECTOR
    return bytes(built)


def node(name: bytes, value: bytes, status: int) -> bytes:
    """A node with its status, that many of its bytes made 0."""
    return b"\0" * status + b"\xff" * (8 - status) + ef40.encode_node(name, value)[:-8]


def flash() -> bytes:
    return whole(store(SETTINGS, node(b"wifi-pass", OLD_PASSWORD, ef40.DELETED), node(b"wifi-ssid", OLD_SSID, ef40.DELETED)),
                 (0x3E1000, b"obk:" + PASSWORD + b"\0" * 11 + SSID))   # OpenBeken's imported copy


def held(image: bytes, where: str = "store") -> dict[bytes, bytes]:
    return ef40.live(image[region(where).start:region(where).stop])


def states(name: bytes, value: bytes):
    """(what state, flash) of that setting in each state a node can be in."""
    broken = bytearray(node(name, value, ef40.WRITTEN))
    broken[-1] ^= 0x80
    yield "written", whole(store({name: value}))
    yield "replaced since", whole(store({name: b"\0"}, node(name, value, ef40.DELETED)))
    yield "being replaced", whole(store({}, node(name, value, ef40.BEING_REPLACED)))
    yield "deleted, not marked first", whole(store({}, b"\0\0\xff\0" + node(name, value, ef40.WRITTEN)[4:]))
    yield "begun", whole(store({}, node(name, value, ef40.BEGUN)))
    yield "never marked", whole(store({}, node(name, value, ef40.UNWRITTEN)))
    yield "torn", whole(store({}, bytes(broken)))
    yield "cut off", whole(store({}, node(name, value, ef40.BEGUN)[:-2]))


HOLDS = [
    (b"wifi-ssid", SSID, [SSID]), (b"wifi-pass", PASSWORD, [PASSWORD]),
    (b"ssid", b"\x21\x42encodedname\0", [b"encodedname"]), (b"pass", b"\x13\x37encodedpass\0", [b"encodedpass"]),
    (b"apiKey", b"\x24\x8c" + bytes(range(0x30, 0x54)), [bytes(range(0x30, 0x54))]), (b"app-apikey", ACCOUNT, [ACCOUNT]),
    (b"secureCertSha256", CERT, [CERT]), (b"domain", b"\x55encoded-server", [b"encoded-server"]),
    (b"user", b'{"account":"someone"}', [b"someone"]),
    (b"timerInfo", bytes(24) + b"\x05", []), (b"timerI1", TIMER, [b"31 7 * *"]),
    (b"timer&revision", b'{"timerV2":{"revision":"1733000000"}}', [b"1733000000"]),
    (b"elec&info", b'{"dayKwh":123456,"monthKwh":234567}', [b"123456"]), (b"elec_month", b"\1\2\3\4" * 24, [b"\1\2\3\4"]),
    (b"recordData0", b"\1\2\3\4" * 24, [b"\1\2\3\4"]), (b"elec_region", b"\x2c", [b"elec_region"]),
    (b"elec_dst_hour", b"\1\2\3\4" * 5, [b"\1\2\3\4"]),
    (b"elec&appex", b'{"tariff":{"general":{"cost":34},"timeOfUse":[{"at":"07:30"}]},"overload":[]}', [b"07:30", b"cost"]),
    (b"ota&auto", b'{"autoUpgrade":{"enable":true,"range":["03:10","05:20"]}}', [b"03:10"]),
    (b"lan&info", b'{"encrypt":true,"newpassword":"made-up-lan-key","deviceid":"1000abcdef"}',
     [b"made-up-lan-key", b"1000abcdef"]),
    (b"lan&cfg", b'{"ssid":"ExampleNet","bssid":"0a:1b:2c:3d:4e:5f"}', [SSID, b"0a:1b"]),
    (b"outlet&info", b'{"switches":[{"outlet":0,"switch":"on"}],"userApikey":"' + ACCOUNT + b'"}', [ACCOUNT]),
    (b"fabric&list", b'{"fabricList":[{"label":"My Home","fabricId":"77665544"}]}', [b"My Home", b"77665544"]),
    (b"g/userlbl/1", b"kitchen lamp", [b"kitchen lamp"]), (b"nickname", b"Kitchen", [b"Kitchen", b"nickname"]),
]


class EveryStateTests(unittest.TestCase):
    def test_nothing_known_or_not_is_left_in_any_state(self):
        for name, value, secrets in HOLDS:
            for state, image in states(name, value):
                with self.subTest(name, state=state):
                    out, changed = scrub.scrub(image)
                    self.assertEqual(len(out), len(image))
                    self.assertGreater(changed, 0)
                    for secret in secrets:
                        self.assertNotIn(secret, out)
                    self.assertEqual(scrub.scrub(out)[1], 0)

    def test_what_a_node_ever_held_is_noted(self):
        for name, value, noted in ((b"wifi-pass", PASSWORD, PASSWORD), (b"wifi-ssid", SSID, SSID),
                                   (b"apiKey", APIKEY, APIKEY), (b"secureCertSha256", CERT, CERT),
                                   (b"lan&cfg", b'{"ssid":"ExampleNet"}', SSID),
                                   (b"x", b'{"deviceid" : "1000abcdef"}', b"1000abcdef")):
            for state, image in states(name, value):
                if state in ("torn", "cut off"):   # its end is lost
                    continue
                with self.subTest(name, state=state):
                    taken = Taken()
                    scrub.scrub(image, taken)
                    self.assertIn(noted, taken.values)

    def test_matters_store_is_left_empty(self):
        for name in (b"f/1/n", b"f/1/k/0", b"g/fidx", b"g/a/1/6/0", b"g/userlbl/1", b"chip-factory.uniqueId", b"user"):
            image = whole(store({}), matter=ef40.build({name: b"kitchen lamp"}, len(scrub.MATTER_STORE)))
            out, _ = scrub.scrub(image)
            self.assertNotIn(b"kitchen lamp", out)
            self.assertEqual(held(out, "matter"), {})
        self.assertEqual(out[scrub.MATTER_STORE.start:scrub.MATTER_STORE.stop], ef40.build({}, len(scrub.MATTER_STORE)))


class KeptTests(unittest.TestCase):
    """What the copy keeps, so that it starts as the device did."""

    def test_the_settings_that_name_no_one_stay(self):
        out = held(scrub.scrub(flash())[0])
        self.assertEqual(out, {b"wifi-ssid": b"*" * len(SSID), b"wifi-pass": b"*" * len(PASSWORD),
                               **{name: SETTINGS[name] for name in (
                                   b"factory", b"user", b"outlet&conf", b"outlet&info", b"lan&info", b"elecCalibCoef",
                                   b"elecCalibFlag")}})
        for name, value in ((b"sled&conf", b'{"sledOnline":"off","relayLight":{"mode":"auto"}}'),
                            (b"outlet&conf", b'{"configure":[{"outlet":0,"startup":"stay"}]}'),
                            (b"elec&app", b'{"chargeProtection":{"enable":false,"power":300,"duration":40}}'),
                            (b"elec&appex", b'{"overload":[{"outlet":0,"minAP":{"en":0,"val":200},"maxC":{"en":1,"val":1700}}]}'),
                            (b"RecoverFlag", bytes(4)), (b"fc_rssi", b"\xd3\xff\xff\xff"), (b"ota&state", b"\1"),
                            (b"outlet&protect", b"\0")):
            with self.subTest(name):
                self.assertEqual(held(scrub.scrub(whole(store({name: value})))[0]), {name: value})

    def test_the_inching_stays(self):
        # As the app sets it, for a conversion to be tried from the copy.
        kept = json.loads(held(scrub.scrub(flash())[0])[b"outlet&conf"])
        self.assertEqual(kept["pulses"], [{"outlet": 0, "pulse": "on", "switch": "off", "width": 2500}])
        self.assertEqual(held(scrub.scrub(flash())[0])[b"outlet&conf"], CONF)

    def test_a_short_name_or_password_is_starred_too(self):
        out = held(scrub.scrub(whole(store({b"wifi-ssid": b"Hm", b"wifi-pass": b"pw1"})))[0])
        self.assertEqual(out, {b"wifi-ssid": b"**", b"wifi-pass": b"***"})

    def test_what_a_setting_does_not_name_is_left_out_of_it(self):
        value = {"configure": [{"outlet": 0, "startup": "on", "name": "Kitchen"}, "Kitchen", {"startup": "Kitchen"}], "pulses": {"at": "07:30"},
                 "offBrightness": "Kitchen", "sonsRoom": 1}
        out = held(scrub.scrub(whole(store({b"outlet&conf": json.dumps(value).encode()})))[0])
        self.assertEqual(json.loads(out[b"outlet&conf"]), {"configure": [{"outlet": 0, "startup": "on"}, {}]})

    def test_no_json_setting_keeps_a_field_it_does_not_name(self):
        for name, rule in scrub.RULES.items():
            value = b'{"nickname":"Kitchen","enable":"Kitchen","encrypt":"Kitchen","sledOnline":"Kitchen"}'
            if name in (b"factory", b"secureCertSha256", b"wifi-ssid", b"wifi-pass", b"elecCalibCoef"):
                continue
            with self.subTest(name):
                self.assertIn(rule(value, Taken()), (None, b"{}"))

    def test_a_setting_of_another_form_is_dropped(self):
        for name, value in ((b"outlet&conf", b"Kitchen"), (b"outlet&conf", b'["Kitchen"]'), (b"outlet&conf", b"\xff{"),
                            (b"elecCalibCoef", bytes(81)), (b"RecoverFlag", b"Kitchen")):
            with self.subTest(name, value=value):
                self.assertEqual(held(scrub.scrub(whole(store({name: value})))[0]), {})

    def test_what_the_factory_gave_it_stays_byte_for_byte(self):
        # The stock firmware does not start with any of it changed (seen in the emulator).
        before = flash()
        out, _ = scrub.scrub(before)
        for area in (range(scrub.FACTORY.start, scrub.FACTORY.start + len(TLV)), scrub.KEY):
            self.assertEqual(out[area.start:area.stop], before[area.start:area.stop])
        self.assertEqual(held(out)[b"factory"], FACTORY)

    def test_the_firmware_stays_byte_for_byte(self):
        update = rbl.pack(b"\x06" * 500, version="1.1.0")
        before = whole(store(SETTINGS), (scrub.DOWNLOAD.start, update), (34 * 1000, stripe(b"\x09" * 64)))
        out, _ = scrub.scrub(before)
        self.assertTrue(out[:scrub.FACTORY.start] == before[:scrub.FACTORY.start])

    def test_a_password_in_the_firmware_is_left_there(self):
        writes = app(b"setup:" + PASSWORD + bytes(100))
        out, _ = scrub.scrub(whole(store(SETTINGS), *writes))
        self.assertEqual(out[writes[0][0]:writes[0][0] + len(writes[0][1])], writes[0][1])

    def test_a_network_named_as_a_firmware_word_does_not_spoil_the_settings(self):
        for name in (b"pulse", b"2500", b"true", b"outlet&conf", b"outlet"):
            with self.subTest(name):
                out = held(scrub.scrub(whole(store({b"wifi-ssid": name, b"outlet&conf": CONF})))[0])
                self.assertEqual(out[b"outlet&conf"], CONF)
                # Nor does the search for it take them for it, and refuse the copy.
                taken = Taken()
                anonymise.check({"flash.bin": scrub.scrub(whole(store({b"wifi-ssid": name, b"outlet&conf": CONF})), taken)[0]},
                                taken)

    def test_a_copy_of_a_password_in_a_table_that_is_kept_goes_too(self):
        out = held(scrub.scrub(whole(store({b"wifi-pass": PASSWORD, b"elecCalibCoef": b"\1" + PASSWORD})))[0])
        self.assertEqual(out[b"elecCalibCoef"], b"\1" + b"*" * len(PASSWORD))


class OutsideTests(unittest.TestCase):
    """Everything outside the stores."""

    def test_nothing_but_the_firmware_and_what_the_factory_gave_is_left(self):
        clean = scrub.scrub(whole(store({})))[0]
        after = scrub.APP.start + len(app()[0][1])
        for name, at in (("in the bootloader's space", 0x5000), ("past the app", after), ("where OpenBeken saves", 0x1E5000),
                         ("in the download slot", scrub.DOWNLOAD.start), ("past the factory record", scrub.FACTORY.start + 0x200),
                         ("in OpenBeken's settings", 0x3E1000), ("in Matter's backup", 0x3EE000),
                         ("in Matter's certificates", 0x3FE000), ("past Matter's record", 0x3FF15C)):
            with self.subTest(name):
                out, changed = scrub.scrub(whole(store({}), (at, b"Kitchen lamp")))
                self.assertGreater(changed, 0)
                self.assertTrue(out == clean)

    def test_firmware_that_is_not_whole_is_erased(self):
        (at, code), header = app()
        for name, writes in (("its code", [(at + 40, b"x")]), ("its header", [(header[0], b"x")])):
            with self.subTest(name):
                out, _ = scrub.scrub(whole(store({}), *writes))
                self.assertFalse(out[scrub.APP.start:scrub.APP.stop].strip(b"\xff"))
        update = rbl.pack(b"\x06" * 500, version="1.1.0")
        for spoilt in (update[:-1], update[:120] + b"x" + update[121:]):
            out, _ = scrub.scrub(whole(store({}), (scrub.DOWNLOAD.start, spoilt)))
            self.assertFalse(out[scrub.DOWNLOAD.start:scrub.DOWNLOAD.stop].strip(b"\xff"))

    def test_matters_factory_record_is_given_a_published_pairing_code(self):
        out, _ = scrub.scrub(flash())
        record = out[scrub.MATTER_FACTORY.start:scrub.MATTER_FACTORY.start + scrub.MATTER_SIZE]
        self.assertEqual(int.from_bytes(record[4:8], "little"), scrub.matter_crc(record[8:]))
        self.assertEqual((record[0xCC:0xD4], record[0x10C:0x119]), (b"EXAMPLE\0", b"Smart Switch\0"))
        self.assertEqual(record[0x14C:], b"E000000000000000")
        for at, value in (scrub.MATTER_DISCRIMINATOR, scrub.MATTER_SALT, scrub.MATTER_VERIFIER):
            self.assertEqual(record[at:at + len(value)], value)

    def test_a_matter_record_not_known_is_erased_and_a_name_of_another_form_left_out(self):
        torn, other = bytearray(matter_factory()), bytearray(matter_factory())
        torn[0x14C] ^= 1
        other[0] ^= 1
        for record in (torn, other):
            out, _ = scrub.scrub(whole(store({}), (scrub.MATTER_FACTORY.start, bytes(record))))
            self.assertFalse(out[0x3FE000:].strip(b"\xff"))
        named = bytearray(matter_factory())
        named[0x10C:0x11A] = b"Kitchen: lamp!"
        named[4:8] = scrub.matter_crc(bytes(named[8:])).to_bytes(4, "little")
        out, _ = scrub.scrub(whole(store({}), (scrub.MATTER_FACTORY.start, bytes(named))))
        self.assertFalse(out[scrub.MATTER_FACTORY.start + 0x10C:scrub.MATTER_FACTORY.start + 0x14C].strip(b"\0"))

    def test_a_flash_with_no_store_is_left_without_one(self):
        blank = b"\xff" * 0x400000
        out, changed = scrub.scrub(blank)
        self.assertEqual(changed, 0)
        self.assertTrue(out == blank)


if __name__ == "__main__":
    unittest.main()

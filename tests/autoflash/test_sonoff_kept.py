"""What Sonoff's firmware keeps of the settings a conversion carries, taken out of
a device's flash: each kind's, and nothing private beside them."""

import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.test_inching import S60_NEVER_SET, flash_with, record as ais_record
from tests.beken import test_outlet_settings as outlets
from tests.espressif.test_esp8266_settings import blank, one_relay, record as esp8266_record, saved
from tools.autoflash import inching, kinds, motor, records, sonoff_kept
from tools.autoflash.sonoff_kept import Kept
from tools.beken import ef40, outlet_settings
from tools.espressif import ais_records, esp8266_settings, nvs_image

# Made up, and in every fixture beside the settings.
PRIVATE = {"ssid": "home-of-nobody", "password": "correct horse battery", "deviceid": "1000abcdef",
           "apikey": "a-key-that-is-nobodys"}
MOTOR = {"deviceMode": 2, "calibrate_time": 12000, "motorCalibrate": True, "motorSwMode": 3}
ESP32, DUAL, AIS = kinds.SONOFF_S60, kinds.SONOFF_DUALR3, kinds.SONOFF_BASICR4
S20, FOUR, POWR2, BEKEN = kinds.SONOFF_S20, kinds.SONOFF_4CHR3, kinds.SONOFF_POWR2, kinds.SONOFF_S61


def nvs_flash(content, *more):
    """An ESP32's flash whose user settings are `content` and PRIVATE."""
    if isinstance(content, dict):
        content = json.dumps({**PRIVATE, **content}).encode()
    return flash_with((*(nvs_image.Item("wifi", key[:15], "blob", value.encode()) for key, value in PRIVATE.items()),
                       nvs_image.Item("user_usual", "content", "blob", content + b"\0"), *more))


def esp8266_flash(kind, width=None, lock=0):
    """An ESP8266's flash with relay 1's inching, PRIVATE in every byte of its
    record no setting is in, and after it."""
    shape = inching.FORMS[kind.inching].shape
    pulses, widths = [int(bool(width))] + [0] * (shape.channels - 1), [width or 1000] * shape.channels
    data = esp8266_record(shape, pulses=pulses, widths=widths, lock=lock)
    private = "".join(PRIVATE.values()).encode()
    known = esp8266_settings.alone(bytes(shape.length), shape)
    data = bytes(byte if known[at] == 0 else private[at % len(private)] for at, byte in enumerate(data)) + private
    if shape.ring:
        flash = blank()
        saved(flash, data)
    else:
        flash = one_relay(data, b"", 0)
    return bytes(flash)


def beken_region(width):
    """A Beken device's own data, its Wi-Fi beside its outlet's settings."""
    store = ef40.build({b"wifi-ssid": PRIVATE["ssid"].encode(), b"wifi-pass": PRIVATE["password"].encode(),
                        b"apiKey": PRIVATE["apikey"].encode(), outlet_settings.KEY: outlets_value(width)},
                       ef40.APP_STORE[1] - ef40.APP_STORE[0])
    return outlets.region(store)


def outlets_value(width):
    return json.dumps({"pulses": [{"outlet": 0, "pulse": "on", "switch": "off", "width": width}]}).encode()


def flash_of(kind, width):
    """The kind's flash, relay 1 to go off after `width` ms."""
    if kind.family == "beken":
        return beken_region(width)
    if kind.family == "esp8266":
        return esp8266_flash(kind, width)
    if kind is AIS:
        return nvs_flash({}, nvs_image.Item("outlets", "conf", "blob", ais_record(1, width)))
    if kind is DUAL:
        return nvs_flash({"pulse0State": True, "pulse0Time": width, "deviceMode": 1})
    return nvs_flash({**S60_NEVER_SET, "pulse0state": True, "pulse0time": width})


EACH = (ESP32, DUAL, AIS, S20, FOUR, POWR2, BEKEN)   # one of each form its firmware has them in


def goes_off(kind, kept):
    """How long after it comes on relay 1 goes off, as inching.py reads `kept`."""
    with mock.patch.object(sonoff_kept, "found", return_value=kept), mock.patch.object(inching.output, "log_only"):
        found, _ = inching.in_backup(None, inching.FORMS[kind.inching])
    return found and {relay: each.width for relay, each in found.items()}


class OfFlashTests(unittest.TestCase):
    def test_each_kinds_inching_is_what_is_read_of_it(self):
        self.assertEqual({kind.inching for kind in EACH} | {"esp8266 thermostat"}, set(inching.FORMS))
        for kind in EACH:
            with self.subTest(kind.key):
                self.assertEqual(goes_off(kind, sonoff_kept.of_flash(kind, flash_of(kind, 3000))), {1: 3000})

    def test_interlock_is_in_the_four_channels_record(self):
        for lock in (0, 1):
            found = sonoff_kept.of_flash(FOUR, esp8266_flash(FOUR, lock=lock)).relays
            self.assertIs(esp8266_settings.settings(found, esp8266_settings.FOUR_CHANNELS).interlock, bool(lock))

    def test_a_motors_setup_is_a_kind_with_a_motor_modes_alone(self):
        flash = nvs_flash({**MOTOR, "pulse0State": False, "pulse0Time": 1000})
        self.assertEqual(sonoff_kept.of_flash(DUAL, flash), Kept({"pulse0State": False, "pulse0Time": 1000}, MOTOR))
        self.assertIsNone(sonoff_kept.of_flash(ESP32, flash).motor)

    def test_nothing_private_is_in_it(self):
        for kind in EACH:
            flash = flash_of(kind, 3000)
            kept = sonoff_kept.of_flash(kind, flash)
            for private in PRIVATE.values():
                with self.subTest(kind.key, private=private):
                    if kind.family != "beken" or private in (PRIVATE["ssid"], PRIVATE["password"], PRIVATE["apikey"]):
                        self.assertIn(private.encode()[:8], flash)   # or the fixture shows nothing
                    # Not a piece of one either: an ESP8266's record has room for less than all.
                    self.assertNotIn(private.encode()[:8], repr(kept).encode() + (
                        kept.relays if isinstance(kept.relays, bytes) else b""))
        self.assertEqual(set(sonoff_kept.of_flash(ESP32, flash_of(ESP32, 3000)).relays),
                         {"pulse0state", "pulse0time", "pulse0action"})

    def test_an_esp8266s_record_keeps_only_the_bytes_read_of_it(self):
        for shape in {form.shape for form in inching.FORMS.values() if form.shape}:
            whole = esp8266_record(shape, pulses=[0] * shape.channels, lock=0)
            alone = esp8266_settings.alone(bytes(byte if byte != 0xFF else 0x5A for byte in whole), shape)
            for at in range(shape.length):
                read = matters(shape, whole, at)
                with self.subTest(shape, at=at):
                    self.assertEqual(alone[at] == 0xFF, not read)

    def test_the_ais_record_keeps_only_the_bytes_read_of_it(self):
        whole = ais_record(ais_records.PULSE_ON, 3000)
        kept = sonoff_kept.of_flash(AIS, nvs_flash({}, nvs_image.Item("outlets", "conf", "blob", whole))).relays
        self.assertEqual(ais_records.outlet_pulse(kept), ais_records.outlet_pulse(whole))
        for at in range(len(whole)):
            changed = bytearray(whole)
            changed[at] ^= 0x55
            read = ais_records.outlet_pulse(bytes(changed)) != ais_records.outlet_pulse(whole)
            with self.subTest(at=at):
                self.assertEqual(kept[at], whole[at] if read else 0xFF)
        # One of a layout not known is still none known, and nothing of it is kept but what says so.
        for other in (whole + b"\0", whole[:-1], b"\0\0" + whole[2:]):
            alone = ais_records.outlets_alone(other + PRIVATE["password"].encode())
            self.assertEqual(alone, other[:4])
            self.assertIsNone(ais_records.outlet_pulse(alone))

    def test_a_bekens_value_keeps_only_what_is_read_of_it(self):
        entry = {"outlet": 0, "pulse": "on", "switch": "off", "width": 3000}
        for more, wanted in (({}, ("on", "off", 3000)), ({"pulse": "x" * 300}, None), ({"width": [1] * 300}, None)):
            value = json.dumps({"ssid": PRIVATE["ssid"], "pulses": [
                {**entry, "outlet": 1, "note": PRIVATE["apikey"]}, {**entry, **more, "note": PRIVATE["deviceid"]}]})
            store = ef40.build({outlet_settings.KEY: value.encode() + b"\0" + PRIVATE["password"].encode()},
                               ef40.APP_STORE[1] - ef40.APP_STORE[0])
            kept = sonoff_kept.of_flash(BEKEN, outlets.region(store)).relays
            with self.subTest(more):
                self.assertEqual(outlet_settings.pulse(kept), wanted)
                self.assertFalse([private for private in PRIVATE.values() if private.encode() in kept])
                self.assertLessEqual(len(kept), outlet_settings.ALONE_MOST)
        # There, and not understood, is not the same as not there.
        store = ef40.build({outlet_settings.KEY: b"no JSON"}, ef40.APP_STORE[1] - ef40.APP_STORE[0])
        self.assertEqual(sonoff_kept.of_flash(BEKEN, outlets.region(store)).relays, b"")

    def test_one_that_cannot_be_read_is_none_and_leaves_the_other(self):
        inch = json.dumps({**S60_NEVER_SET, "pulse0State": False})
        for what, kind, flash, wanted in (
                ("cut short", ESP32, nvs_flash(S60_NEVER_SET)[:0x9000], Kept()),
                ("no partition table", ESP32, b"\xff" * 0x20000, Kept()),
                ("nothing", DUAL, b"", Kept()),
                ("not JSON", DUAL, nvs_flash(b'{"deviceMode": 2'), Kept()),
                ("not text", DUAL, nvs_flash(b"\xfe\xff\0\x01"), Kept()),
                ("a list", DUAL, nvs_flash(b"[1, 2]"), Kept(None, {})),
                ("no inching", DUAL, nvs_flash({"deviceMode": 2}), Kept(None, {"deviceMode": 2})),
                ("no outlets", AIS, nvs_flash({"x": inch}), Kept()),
                ("cut short", S20, esp8266_flash(S20, 3000)[:-1], Kept()),
                ("no store", BEKEN, b"\xff" * records.BEKEN_REGION[1], Kept()),
                ("no outlet&conf", BEKEN, outlets.region(ef40.build({b"port": b"1"}, 0xB000)), Kept())):
            with self.subTest(what, kind=kind.key):
                self.assertEqual(sonoff_kept.of_flash(kind, flash), wanted)

    def test_a_kind_with_none_to_carry_has_none(self):
        self.assertEqual(sonoff_kept.of_flash(kinds.SONOFF_IFAN04, esp8266_flash(S20, 3000)), Kept())


def matters(shape, record, at):
    """Whether what is read of a record changes with its byte at `at`."""
    changed = bytearray(record)
    changed[at] ^= 0x55
    return esp8266_settings.fields(bytes(changed), shape) != esp8266_settings.fields(record, shape)


class BackupTests(unittest.TestCase):
    MAC = "12:34:56:ab:cd:ef"

    def ctx(self, kind, mac=MAC):
        inputs = {"device_mac": mac, "device_kind": kind.key}
        return SimpleNamespace(state=SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__))

    def test_the_backup_read_is_the_file_its_chips_are_kept_in(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(records, "find_backup") as found:
            folder = Path(folder)
            for kind in EACH:
                with self.subTest(kind.key):
                    found.return_value = SimpleNamespace(family=kind.family, directory=folder)
                    name = records.BEKEN_BACKUP_BIN if kind.family == "beken" else "flash.bin"
                    self.assertEqual(sonoff_kept.found(self.ctx(kind)), Kept())   # no such file
                    (folder / name).write_bytes(flash_of(kind, 3000))
                    self.assertEqual(goes_off(kind, sonoff_kept.found(self.ctx(kind))), {1: 3000})
                    (folder / name).unlink()
            found.return_value = None
            self.assertEqual(sonoff_kept.found(self.ctx(ESP32)), Kept())
            found.reset_mock()
            self.assertEqual(sonoff_kept.found(self.ctx(ESP32, mac=None)), Kept())
            found.assert_not_called()

    def test_a_motor_is_told_by_it(self):
        with mock.patch.object(sonoff_kept, "in_backup", return_value=sonoff_kept.of_flash(DUAL, nvs_flash(MOTOR))):
            self.assertEqual(motor.backup_settings(self.ctx(DUAL)), MOTOR)

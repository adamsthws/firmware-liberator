"""What Sonoff's firmware keeps of the settings a conversion carries, taken out of
a device's flash: each kind's, and nothing private beside them."""

import dataclasses
import json
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.test_inching import NO_RUN, S60_NEVER_SET, flash_with, record as ais_record
from tests.beken import test_outlet_settings as outlets
from tests.espressif.test_esp8266_settings import blank, one_relay, record as esp8266_record, saved
from tools.autoflash import inching, kinds, motor, output, records, run_record, sonoff_kept
from tools.autoflash.sonoff_kept import Kept
from tools.autoflash.state import RunState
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
        found, _ = inching.in_sonoffs(NO_RUN, inching.FORMS[kind.inching])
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
                ("a list", DUAL, nvs_flash(b"[1, 2]"), Kept()),
                ("no inching", DUAL, nvs_flash({"deviceMode": 2}), Kept(None, {"deviceMode": 2})),
                ("no outlets", AIS, nvs_flash({"x": inch}), Kept()),
                ("cut short", S20, esp8266_flash(S20, 3000)[:-1], Kept()),
                ("no store", BEKEN, b"\xff" * records.BEKEN_REGION[1], Kept()),
                ("no outlet&conf", BEKEN, outlets.region(ef40.build({b"port": b"1"}, 0xB000)), Kept())):
            with self.subTest(what, kind=kind.key):
                self.assertEqual(sonoff_kept.of_flash(kind, flash), wanted)

    def test_a_kind_with_none_to_carry_has_none(self):
        for kind in (kinds.SONOFF_IFAN04, kinds.SONOFF_POW):
            self.assertEqual(sonoff_kept.of_flash(kind, esp8266_flash(S20, 3000)), Kept(), kind.key)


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
            self.assertEqual(motor.sonoff_now(self.ctx(DUAL)), MOTOR)


class RecordTests(unittest.TestCase):
    """The same as a record has it, on this computer and on the device."""

    def test_each_kinds_reads_back_as_it_was(self):
        for kind in (*EACH, None):
            kept = Kept() if kind is None else sonoff_kept.of_flash(kind, flash_of(kind, 3000))
            with self.subTest(kind and kind.key):
                self.assertEqual(sonoff_kept.from_json(json.loads(json.dumps(sonoff_kept.to_json(kept)))), kept)

    def test_anything_else_there_is_none(self):
        for found in (None, {}, [], "x", {"relays": {}}, {"relays": "not hex", "motor": None}, {"relays": [1], "motor": None},
                      {"relays": None, "motor": 2}):
            with self.subTest(found):
                self.assertIsNone(sonoff_kept.from_json(found))

    def test_a_value_no_setting_has_is_kept_as_one_not_understood(self):
        # The device's record has a sector for all of it: one too long would have it never written, and the step stop.
        long = {"pulse0State": ["x" * 5000], "pulse0Time": 3000, "deviceMode": "2" * 5000, "motorSwMode": 3}
        kept = sonoff_kept.of_flash(DUAL, nvs_flash(long))
        self.assertEqual(kept, Kept({"pulse0State": sonoff_kept.NOT_KEPT, "pulse0Time": 3000},
                                    {"deviceMode": sonoff_kept.NOT_KEPT, "motorSwMode": 3}))
        self.assertEqual(goes_off(DUAL, kept), {1: None})   # not understood: never as none set
        self.assertTrue(motor.sonoff_motor(kept.motor))
        longest = "x" * (sonoff_kept.VALUE_MOST - 2)   # as JSON, in its quotes
        self.assertEqual(sonoff_kept.named({"a": longest, "b": longest + "x"}, ("a", "b")), {"a": longest, "b": sonoff_kept.NOT_KEPT})

    def test_all_a_kind_can_have_fits_the_devices_record(self):
        longest = "9" * (sonoff_kept.VALUE_MOST - 2)
        for name, form in inching.FORMS.items():
            if form.state:
                relays = dict.fromkeys(inching.setting_names(form), longest)
            else:
                relays = b"\xff" * max(form.shape.length if form.shape else 0, ais_records.OUTLETS_SIZE, outlet_settings.ALONE_MOST)
            kept = sonoff_kept.to_json(Kept(relays, dict.fromkeys(motor.SONOFF_KEYS, longest)))
            record = run_record.Record(kind="k" * 40, firmware="openbeken", chip="esp32c3", flash_size=0x400000,
                                       mac_sha256="a" * 64, run="r" * 12, begun="2026-12-29", table_sha256="b" * 64, options={
                                           run_record.SONOFFS: kept, "esphome_build": "c" * 64,
                                           "inching": {str(n): [86_399_500, False] for n in range(1, inching.RELAYS + 1)},
                                           "motor": dataclasses.asdict(motor.Setup(600.0, 600.0, False, 3, False))})
            with self.subTest(name):
                self.assertEqual(run_record.decode(run_record.encode(record, 1))[1], record)


class RunTests(unittest.TestCase):
    """What a run goes by, and says it went by."""
    MAC = "12:34:56:ab:cd:ef"

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.tmp = Path(directory.name)
        patch = mock.patch.object(records, "DEVICES", self.tmp / "devices")
        patch.start()
        self.addCleanup(patch.stop)

    def run_of(self, kind, backup=None, now=None, **inputs):
        """A run of a `kind` whose earlier backup has `backup` and which found `now` on the device."""
        state = RunState.open(self.tmp / f"run-{len(list(self.tmp.iterdir()))}")
        for key, value in {"device_kind": kind.key, "device_mac": self.MAC, "source": "sonoff", "firmware": "tasmota",
                           **inputs}.items():
            state.set_input(key, value)
        ctx = SimpleNamespace(state=state)
        if backup is not None:
            folder = records.backup_dir(self.MAC)
            shutil.rmtree(folder, ignore_errors=True)
            folder.mkdir(parents=True)
            files = {"beken": (records.BEKEN_BACKUP_BIN, records.BEKEN_MANIFEST), "espressif": ("flash.bin", "efuse.bin"),
                     "esp8266": ("flash.bin", records.ESP8266_MANIFEST)}[kind.family]
            (folder / files[0]).write_bytes(backup)
            (folder / files[1]).write_bytes(b"{}")
            records.remember_device(self.MAC, backed_up="2026-12-01")
        if now is not None:
            sonoff_kept.keep(ctx, sonoff_kept.DEVICE, sonoff_kept.of_flash(kind, now), "boot")
        return ctx

    def test_what_it_found_on_the_device_comes_before_the_backup_also_as_it_is_carried_on(self):
        for kind in EACH:
            with self.subTest(kind.key):
                ctx = self.run_of(kind, flash_of(kind, 3000), flash_of(kind, 5000))
                self.assertEqual(goes_off(kind, sonoff_kept.found(ctx)), {1: 5000})
                before = sonoff_kept.found(ctx)
                ctx.state = RunState(ctx.state.path)
                self.assertEqual(sonoff_kept.found(ctx), before)
                self.assertEqual(goes_off(kind, sonoff_kept.found(self.run_of(kind))), {1: 3000})   # another run
                self.assertFalse([private for private in PRIVATE.values()
                                  if private in ctx.state.path.read_text(encoding="utf-8")])

    def test_a_kind_with_none_to_carry_asks_nothing_of_the_device_nor_says_anything(self):
        def asked(*_):
            raise AssertionError("asked")
        for kind in (kinds.SONOFF_IFAN04, kinds.SONOFF_POW):
            for firmware, backed_up in (("tasmota", False), ("esphome", False), ("tasmota", True), ("sonoff", False)):
                ctx = self.run_of(kind, firmware=firmware)
                with self.subTest(kind.key, firmware=firmware, backed_up=backed_up):
                    self.assertIsNone(sonoff_kept.hold(ctx, asked, asked, asked, saved=backed_up))
                    sonoff_kept.hold_before_replacing(ctx, asked, asked)
                    self.assertIsNone(ctx.state.input(sonoff_kept.KEPT))
                    self.assertEqual(sonoff_kept.left_to_say(ctx), [])

    def test_one_it_could_not_read_there_is_not_taken_from_the_backup(self):
        ctx = self.run_of(ESP32, flash_of(ESP32, 3000), b"")
        self.assertEqual(sonoff_kept.found(ctx), Kept())

    def test_only_a_run_that_carries_them_does(self):
        for source, firmware, kind, wanted in (
                ("sonoff", "tasmota", ESP32, True), ("installer", "esphome", ESP32, True), ("sonoff", "sonoff", ESP32, False),
                ("installer", "sonoff", ESP32, False), ("esphome", "tasmota", ESP32, False),
                ("outdated", "tasmota", ESP32, False), ("safeboot", "esphome", ESP32, False),
                ("openbeken", "esphome", BEKEN, False), ("sonoff", "openbeken", BEKEN, True),
                ("sonoff", "tasmota", kinds.SONOFF_IFAN04, False),
                ("sonoff", "tasmota", kinds.SONOFF_POW, False), ("sonoff", "esphome", kinds.SONOFF_POW, False)):
            with self.subTest(source=source, firmware=firmware, kind=kind.key):
                self.assertIs(sonoff_kept.carries(self.run_of(kind, source=source, firmware=firmware)), wanted)

    def said(self, kind, flash, why=sonoff_kept.GONE, **inputs):
        ctx = self.run_of(kind, flash, **inputs)
        with mock.patch.object(output, "log_only"):
            sonoff_kept.gone(ctx, None, why)
            motor.note_doubt(ctx)
        self.assertEqual(sonoff_kept.source(ctx), sonoff_kept.EARLIER)
        return motor.left_to_say(ctx) + sonoff_kept.left_to_say(ctx)

    BACKUP = "its Sonoff backup of 2026-12-01"

    def line(self, what, by=BACKUP, why=sonoff_kept.GONE):
        return sonoff_kept.ONLY_KNOWN.format(what=what, by=by, why=why)

    def test_what_went_by_an_earlier_backup_is_said_each_by_name_set_there_or_not(self):
        self.assertEqual(self.said(ESP32, flash_of(ESP32, 3000)), [self.line("inching")])
        self.assertEqual(self.said(ESP32, nvs_flash(S60_NEVER_SET)), [self.line("inching")])
        self.assertEqual(self.said(FOUR, esp8266_flash(FOUR, lock=1)), [self.line("interlock and inching")])
        self.assertEqual(self.said(DUAL, nvs_flash(MOTOR)), [self.line("motor mode")])
        self.assertEqual(self.said(ESP32, flash_of(ESP32, 3000), sonoff_kept.TOO_OLD),
                         [self.line("inching", why=sonoff_kept.TOO_OLD)])

    RELAYS = {"deviceMode": 1, "pulse0State": False, "pulse0Time": 1000}

    def relays(self, by, firmware="tasmota", why=sonoff_kept.GONE):
        return motor.NOT_TOLD.format(why=why, known=motor.ELSE_RELAYS.format(by=by) if by else "", way=motor.WAYS[firmware])

    def test_two_relays_are_never_given_to_one_that_may_drive_a_motor_unsaid(self):
        # Seen by review: with no backup, or one in relay mode, nothing was.
        self.assertEqual(self.said(DUAL, nvs_flash(self.RELAYS)), [self.relays(self.BACKUP), self.line("inching")])
        shutil.rmtree(records.DEVICES)
        for firmware in motor.WAYS:
            ctx = self.run_of(DUAL, firmware=firmware)
            with mock.patch.object(output, "log_only"):
                sonoff_kept.gone(ctx, None)
                motor.note_doubt(ctx)
            self.assertEqual((sonoff_kept.source(ctx), motor.drives(ctx)), (sonoff_kept.NONE, False))
            self.assertEqual(motor.left_to_say(ctx), [self.relays("", firmware)])

    def test_a_motor_in_a_record_without_the_settings_is_gone_by_over_a_backup_and_said(self):
        # As one an earlier form of the tool wrote, or of a run that had only something older itself.
        ctx = self.run_of(DUAL, nvs_flash(self.RELAYS))
        setup = dataclasses.asdict(motor.Setup(20.0, 21.0, False, 3, False))
        with mock.patch.object(output, "log_only"):
            sonoff_kept.gone(ctx, SimpleNamespace(options={"motor": setup}))
            motor.note_doubt(ctx)
        self.assertEqual((sonoff_kept.source(ctx), dataclasses.asdict(motor.motor_setup(ctx))), (sonoff_kept.EARLIER, setup))
        self.assertEqual(motor.left_to_say(ctx) + sonoff_kept.left_to_say(ctx), [self.line("motor mode", motor.ITS_RECORD)])

    def test_a_backup_whose_date_is_not_known_is_said_without_one(self):
        with mock.patch.object(records, "remember_device"):
            self.assertEqual(self.said(ESP32, flash_of(ESP32, 3000)), [self.line("inching", "its Sonoff backup")])

    def test_a_motors_setup_remembered_is_gone_by_and_said_to_be(self):
        relays = nvs_flash(self.RELAYS)
        records.remember_device(self.MAC, **{sonoff_kept.REMEMBERED: {"deviceMode": 2}})
        self.assertEqual(self.said(DUAL, relays), [self.line("motor mode", motor.LAST_HERE)])
        records.remember_device(self.MAC, **{sonoff_kept.REMEMBERED: {"deviceMode": 1}})
        self.assertEqual(self.said(DUAL, relays), [self.relays(motor.LAST_HERE), self.line("inching")])
        # Whichever says motor, where neither is known to be so now.
        self.assertEqual(self.said(DUAL, nvs_flash(MOTOR)), [self.line("motor mode")])

    def test_a_backup_that_says_nothing_was_not_gone_by(self):
        self.assertEqual(self.said(ESP32, b""), [])
        self.assertEqual(self.said(AIS, nvs_flash({}, nvs_image.Item("outlets", "conf", "blob", b"another layout")),
                                   **{inching.OUTCOME: "not read"}), [])

    def test_with_no_backup_there_is_nothing_to_go_by_nor_to_say(self):
        ctx = self.run_of(ESP32)
        sonoff_kept.gone(ctx, None)
        self.assertEqual((sonoff_kept.source(ctx), sonoff_kept.left_to_say(ctx), sonoff_kept.found(ctx)),
                         (sonoff_kept.NONE, [], Kept()))
        self.assertEqual(inching.in_sonoffs(ctx, inching.FORMS[ESP32.inching]), (None, inching.NOT_READ))   # which says it

    def test_a_motors_setup_is_remembered_with_the_device_as_each_conversion_finds_it(self):
        self.run_of(ESP32, now=flash_of(ESP32, 3000))
        self.assertEqual(records.read_device(self.MAC), {})   # a kind with none leaves its record alone
        self.run_of(DUAL, now=nvs_flash(MOTOR))
        self.assertEqual(records.read_device(self.MAC)[sonoff_kept.REMEMBERED], MOTOR)
        self.run_of(DUAL, now=b"")   # not read: what was known stays
        self.assertEqual(records.read_device(self.MAC)[sonoff_kept.REMEMBERED], MOTOR)
        self.run_of(DUAL, now=nvs_flash({"deviceMode": 1}))
        self.assertEqual(records.read_device(self.MAC)[sonoff_kept.REMEMBERED], {"deviceMode": 1})
        self.run_of(ESP32, now=flash_of(ESP32, 3000))
        self.assertEqual(records.read_device(self.MAC)[sonoff_kept.REMEMBERED], {"deviceMode": 1})

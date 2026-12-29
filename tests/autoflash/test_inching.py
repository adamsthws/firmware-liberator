"""Inching set in the eWeLink app given to Tasmota, OpenBeken or ESPHome as a device
arrives there from Sonoff's firmware: each relay's own time and way, from each form it is
kept in, seen taken, one Tasmota has no value for as the longest that is not
longer; and one Sonoff's firmware would not keep, Tasmota cannot have, or of a
device not known to come from it, left out and said."""

import contextlib
import itertools
import json
import re
import struct
import unittest
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import unquote

from tools.autoflash import errors, esphome, inching, kinds, openbeken, output, run_record, sonoff_kept
from tools.autoflash.inching import FORMS, Inching
from tests.beken import test_outlet_settings as outlets
from tests.espressif.test_esp8266_settings import blank, one_relay, record as esp8266_record, saved
from tools.beken import ef40, outlet_settings
from tools.espressif import ais_records, esp8266_settings, flashmap, nvs_image

# The Dual R3's user settings with none ever set, as its 1.6.1 starts them.
NEVER_SET = {"deviceMode": 1, "pulse0State": False, "pulse0Time": 1000, "pulse1State": False, "pulse1Time": 1000}


# The S60's as its 1.2.0 starts them, as the POW Elite's, the POWCT's and the
# TH Elite's do.
S60_NEVER_SET = {"startup0": 2, "pulse0state": False, "pulse0time": 500, "pulse0action": inching.OFF}
NOT_READ = inching.NOT_READ.format(inching.INCHING_IF_SET)
OFF_ONLY, EITHER_WAY, AIS = FORMS["off only"], FORMS["either way"], FORMS["ais"]


def as_found(relays=None, motor=None):
    """The input of a run that found these on the device (sonoff_kept.keep)."""
    return {sonoff_kept.KEPT: {"from": sonoff_kept.DEVICE, "boot": "b", "found": {"relays": relays, "motor": motor}}}


# A run that has read nothing yet.
NO_RUN = SimpleNamespace(state=SimpleNamespace(input={}.get))


def record(which, width, header=ais_records.HEADER, size=ais_records.OUTLETS_SIZE):
    """An ais outlets record as the BASICR4's 1.1.0 writes it, its power-on
    delay after."""
    return (header + bytes([0, which, 0, 0]) + struct.pack("<I", width)).ljust(40, b"\0") \
        + struct.pack("<I", 2000).ljust(size - 40, b"\0")


class FakeTasmota:
    """Tasmota's answers to PulseTime<n> and PowerOnState, as 16.0.0 gives
    them (CmndPulsetime and CmndPowerOnState, support_command.ino)."""

    def __init__(self, takes=True):
        self.times, self.power_on, self.sent, self.takes = {}, 3, [], takes

    def command(self, text, timeout=None):
        self.sent.append(text)
        if text.startswith("Backlog "):
            for part in text[len("Backlog "):].split("; "):
                self.command(part)
            return {}
        name, _, value = text.partition(" ")
        if name == "PowerOnState":
            self.power_on = int(value) if value and self.takes else self.power_on
            return {name: self.power_on}
        if value and self.takes:
            self.times[name] = int(value)
        return {name: {"Set": self.times.get(name, 0), "Remaining": 0}}

    def given(self):
        """The commands that set something."""
        return [text for text in self.sent if " " in text]


def packed_sums():
    """inching-packed.yaml's sums, taken from its text: tenths of a second up to
    the first (ms), then steps of the second above it; and its longest (s)."""
    text = (Path(__file__).resolve().parents[2] / "devices/shared-esphome/inching-packed.yaml").read_text(encoding="utf-8")
    fine, tenth, step = re.search(r"kept = ms <= (\d+) \? ms / (\d+) : \d+ \+ \(ms - \d+\) / (\d+);", text).groups()
    return int(fine), int(tenth), int(step), float(re.search(r"(?m)^    max_value: (\S+)$", text).group(1))


def keeps(time):
    """What such a store makes of a time (s) within its longest."""
    fine, tenth, step, _ = packed_sums()
    ms = round(time * 1000)
    return (ms // tenth * tenth if ms <= fine else fine + (ms - fine) // step * step) / 1000


class FakeEsphome:
    """The web server of ESPHome's build, as 2026.10.0 answers it: a number's
    value as text, a value set answered alike whether it is taken or not, an
    entity it has not 404. Each relay on or off, and `switched` as a change of
    either setting while it is the other way starts its time (inching.yaml).
    `packed`: an ESP8266's, a time alone, kept as inching-packed.yaml's sums
    keep it."""
    HOST = "192.0.2.7"

    def __init__(self, relays=(1, 2), takes=True, deaf=0, on=True, misses=0, packed=False):
        self.time = {inching.esphome_names(n)[0]: 0.0 for n in relays}
        self.way = {} if packed else {inching.esphome_names(n)[1]: "Turn off" for n in relays}
        self.packed = packed
        self.takes, self.deaf, self.on, self.sent, self.switched = takes, deaf, on, [], []
        self.misses = misses   # as many settings answered and not taken first

    def fetch(self, host, path, *, post=False, timeout=4.0):
        assert host == self.HOST
        if self.deaf:
            self.deaf -= 1
            return None
        path, _, query = path.partition("?")
        _, domain, name, *action = [unquote(part) for part in path.split("/")]
        held = {"number": self.time, "select": self.way}[domain]
        if name not in held:
            return 404
        if not post:
            return json.dumps({"value": f"{held[name]:.1f}" if domain == "number" else held[name]})
        assert action == ["set"]
        key, _, value = query.partition("=")
        assert key == {"number": "value", "select": "option"}[domain]
        self.sent.append((name, unquote(value)))
        self.misses -= 1
        if self.takes and self.misses < 0 and (domain == "select" or 0 <= float(value) <= 86399.5):
            held[name] = float(value) if domain == "number" else unquote(value)
            if self.packed:
                held[name] = keeps(held[name])
            for (time_name, seconds), way in zip(self.time.items(), self.way.values()):
                if name.startswith(time_name) and seconds and self.on != (way == "Turn on"):
                    self.switched.append(time_name)
        return ""


class FakeOpenBeken:
    """What the tool asks of an OpenBeken for inching: its startup command, set
    and read back, and `runs`, the one it last started with, which alone acts."""
    HOST = FakeEsphome.HOST

    def __init__(self, startcmd="", takes=True, deaf=0, restarts=True, lost=False):
        self.startcmd = self.runs = startcmd
        self.takes, self.deaf, self.restarts, self.lost = takes, deaf, restarts, lost
        self.sent, self.restarted = [], 0

    @contextlib.contextmanager
    def answering(self):
        """The tool's own requests answered by this one."""
        with mock.patch.object(openbeken, "info", self.info), mock.patch.object(openbeken, "command", self.command), \
                mock.patch.object(inching.restart, "restart_openbeken", self.restart):
            yield

    def info(self, host, timeout=4.0):
        assert host == self.HOST
        if self.deaf:
            self.deaf -= 1
            return None
        return {"chipset": "BK7238", "build": "", "startcmd": self.startcmd}

    def command(self, host, text, timeout=10.0):
        assert host == self.HOST
        self.sent.append(text)
        if self.takes:
            self.startcmd = re.fullmatch(r'StartupCommand "([^"]*)"', text).group(1)
        if self.lost:   # its answer alone
            raise ConnectionResetError
        return "OK"

    def restart(self, host):
        assert host == self.HOST
        self.restarted += 1
        if self.restarts:
            self.runs = self.startcmd
        return self.restarts


class SonoffInchingTests(unittest.TestCase):
    def test_none_set_and_one_cleared_are_none(self):
        self.assertEqual(inching.in_settings(OFF_ONLY, {"deviceMode": 1}), {})
        self.assertEqual(inching.in_settings(OFF_ONLY, NEVER_SET), {})
        self.assertEqual(inching.in_settings(OFF_ONLY, {**NEVER_SET, "pulse0Time": 3000}), {})
        self.assertEqual(inching.in_settings(EITHER_WAY, S60_NEVER_SET), {})
        self.assertEqual(inching.in_settings(EITHER_WAY, {**S60_NEVER_SET, "pulse0time": 3000, "pulse0action": 1}), {})
        self.assertEqual(inching.in_record(AIS, record(ais_records.PULSE_NONE, 3000)), {})

    def test_each_relay_has_its_own(self):
        self.assertEqual(inching.in_settings(OFF_ONLY, {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000}),
                         {1: Inching(3000)})
        self.assertEqual(inching.in_settings(OFF_ONLY, {**NEVER_SET, "pulse1State": True}), {2: Inching(1000)})
        self.assertEqual(inching.in_settings(OFF_ONLY, {"pulse1State": True, "pulse1Time": OFF_ONLY.longest,
                                                        "pulse0State": True, "pulse0Time": inching.STEP}),
                         {1: Inching(inching.STEP), 2: Inching(OFF_ONLY.longest)})

    def test_which_way_the_relay_goes_by_itself(self):
        for action, on in ((2, False), (1, True)):
            self.assertEqual(inching.in_settings(EITHER_WAY, {**S60_NEVER_SET, "pulse0state": True, "pulse0action": action}),
                             {1: Inching(500, on)})
        self.assertEqual(inching.in_record(AIS, record(1, 3000)), {1: Inching(3000)})
        self.assertEqual(inching.in_record(AIS, record(2, 3000)), {1: Inching(3000, True)})

    def test_an_action_not_known_is_not_understood(self):
        for action in (None, 0, 3, "2", True, 2.0, "off"):
            with self.subTest(action=action):
                self.assertEqual(inching.in_settings(EITHER_WAY, {**S60_NEVER_SET, "pulse0state": True,
                                                                  "pulse0action": action}), {1: Inching(None)})
        self.assertEqual(inching.in_settings(EITHER_WAY, {"pulse0state": True, "pulse0time": 500}), {1: Inching(None)})
        for which in (3, 255):
            self.assertEqual(inching.in_record(AIS, record(which, 3000)), {1: Inching(None)})

    def test_another_firmwares_names_are_not_read(self):
        # A test copy made on another device's settings holds both.
        self.assertEqual(inching.in_settings(EITHER_WAY, {"pulse0State": True, "pulse0Time": 3000}), {})
        self.assertEqual(inching.in_settings(OFF_ONLY, {"pulse0state": True, "pulse0time": 3000, "pulse0action": 2}), {})

    def test_a_time_sonoffs_firmware_would_not_keep_is_not_understood(self):
        for form in (OFF_ONLY, EITHER_WAY):
            for width in (None, 0, -500, 499, inching.STEP + 1, 700,
                          form.longest + inching.STEP, "3000", 3000.0, True, [3000], {}):
                with self.subTest(form=form, width=width):
                    settings = {form.state.format(0): True, form.time.format(0): width, "pulse0action": 2}
                    self.assertEqual(inching.in_settings(form, settings), {1: Inching(None)})
        self.assertEqual(inching.in_settings(OFF_ONLY, {"pulse0State": True}), {1: Inching(None)})
        for width in (0, 499, 3001, AIS.longest + inching.STEP, 0xFFFFFFFF):
            self.assertEqual(inching.in_record(AIS, record(1, width)), {1: Inching(None)})
        self.assertEqual(inching.in_record(AIS, record(1, AIS.longest)), {1: Inching(AIS.longest)})

    def test_a_state_neither_true_nor_false_is_not_understood(self):
        for state in (1, 0, "on", "off", None, {}):
            with self.subTest(state=state):
                self.assertEqual(inching.in_settings(OFF_ONLY, {"pulse0State": state, "pulse0Time": 3000}),
                                 {1: Inching(None)})

    def test_a_record_of_another_layout_is_not_read(self):
        for other in (b"", record(1, 3000)[:-1], record(1, 3000) + b"\0", record(1, 3000, struct.pack("<HH", 0x55AA, 2)),
                      record(1, 3000, struct.pack("<HH", 0x55AB, 1))):
            self.assertIsNone(inching.in_record(AIS, other))


def flash_with(rows):
    """A flash with a partition table and `rows` in its NVS."""
    size, at = 0x10000, 0x9000
    entry = flashmap.ENTRY_MAGIC + bytes([1, 2]) + struct.pack("<II", at, size) + b"nvs".ljust(16, b"\0") + bytes(4)
    return b"\xff" * 0x8000 + entry.ljust(at - 0x8000, b"\xff") + nvs_image.build(rows, size)


class BackupTests(unittest.TestCase):
    def test_the_record_is_the_outlets_one(self):
        item, wanted = nvs_image.Item, record(1, 3000)
        flash = flash_with((item("lan", "conf", "blob", b"x" * 68), item("outlets", "info", "blob", b"y" * 12),
                            item("outlets", "conf", "blob", wanted)))
        self.assertEqual(inching.outlets_record(flash), wanted)
        self.assertIsNone(inching.outlets_record(flash_with((item("lan", "conf", "blob", b"x" * 68),))))

    def test_the_ais_kinds_are_read_from_it_and_not_from_the_user_settings(self):
        # The test copies have their donor's too.
        flash = flash_with((self.settings("user_usual", {**S60_NEVER_SET, "pulse0state": True}),
                            nvs_image.Item("outlets", "conf", "blob", record(2, 5000))))
        with mock.patch.object(sonoff_kept, "found", return_value=sonoff_kept.of_flash(kinds.SONOFF_BASICR4, flash)), \
                mock.patch.object(output, "log_only") as logged:
            self.assertEqual(inching.in_sonoffs(NO_RUN, AIS)[0], {1: Inching(5000, True)})
        self.assertIn(ais_records.outlets_alone(record(2, 5000)).hex(), logged.call_args.args[0])

    def test_the_others_are_read_from_their_settings_by_their_own_names(self):
        flash = flash_with((self.settings("user_usual", {**S60_NEVER_SET, "pulse0state": True, "pulse1State": True,
                                                         "ssid": "home"}),))
        with mock.patch.object(sonoff_kept, "found", return_value=sonoff_kept.of_flash(kinds.SONOFF_S60, flash)), \
                mock.patch.object(output, "log_only") as logged:
            self.assertEqual(inching.in_sonoffs(NO_RUN, EITHER_WAY)[0], {1: Inching(500)})
        self.assertNotIn("ssid", logged.call_args.args[0])   # no other setting in the log

    @staticmethod
    def settings(space, content):
        return nvs_image.Item(space, "content", "blob", json.dumps(content).encode() + b"\0")

    def test_the_settings_are_read_from_whichever_place_has_the_inching(self):
        # The POWCT's 1.1.1 has it in channel_params, beside a user_usual with none.
        inch = {**S60_NEVER_SET, "pulse0state": True, "pulse0time": 3000}
        rest = {"totalEnergy": 0, inching.AUTO_MODE: 1}
        for places in ({"channel_params": inch, "user_usual": rest}, {"user_usual": inch, "channel_params": rest}):
            flash = flash_with(tuple(self.settings(*place) for place in places.items()))
            found = inching.sonoff_settings(EITHER_WAY, flash)
            self.assertEqual(inching.in_settings(EITHER_WAY, found), {1: Inching(3000, auto=True)})
        for flash in (flash_with((self.settings("user_usual", NEVER_SET),)),
                      flash_with((self.settings("user_usual", NEVER_SET), self.settings("channel_params", [])))):
            self.assertEqual(inching.sonoff_settings(OFF_ONLY, flash), NEVER_SET)

    def test_settings_with_no_inching_or_two_are_not_read(self):
        # The firmware writes it as it starts, set or not.
        for places in ({}, {"user_usual": {"totalEnergy": 0}}, {"user_usual": NEVER_SET}, {"user_usual": []},
                       {"other": S60_NEVER_SET}, {"user_usual": S60_NEVER_SET, "channel_params": S60_NEVER_SET}):
            with self.subTest(places=places):
                flash = flash_with((nvs_image.Item("phy", "cal", "u8", b"\1"), *(self.settings(*p) for p in places.items())))
                self.assertIsNone(inching.sonoff_settings(EITHER_WAY, flash))


def seconds(value):
    """How long Tasmota's PulseTime `value` is (SetPulseTimer,
    support_tasmota.ino, 16.0.0)."""
    return value - 100 if value > 111 else value / 10


class PulseTimeTests(unittest.TestCase):
    def test_the_two_ranges_and_the_gap_between_them(self):
        for width, value in ((500, 5), (1000, 10), (3000, 30), (11000, 110), (11500, 111), (12000, 112),
                             (12500, 112), (30000, 130), (30500, 130), (3_600_000, 3700)):
            with self.subTest(width=width):
                self.assertEqual(inching.pulse_time(width), value)

    def test_every_time_sonoffs_firmware_takes_is_no_longer_on_tasmota_and_less_than_a_second_shorter(self):
        for width in range(inching.STEP, OFF_ONLY.longest + 1, inching.STEP):
            value = inching.pulse_time(width)
            if not 0 <= width / 1000 - seconds(value) < 1 or not 0 < value < 65536:
                self.fail(f"{width} ms is PulseTime {value}, {seconds(value)} s")
            self.assertEqual(inching.seconds(value), seconds(value))

    def test_one_longer_than_tasmota_has_is_its_longest(self):
        longest = 65535   # CmndPulsetime's
        self.assertEqual(inching.pulse_time(AIS.longest), longest)
        self.assertEqual(inching.pulse_time((longest - 100) * 1000), longest)
        self.assertEqual(inching.pulse_time((longest - 101) * 1000), longest - 1)


class SetUpTests(unittest.TestCase):
    def give(self, device, settings, source="sonoff", kind=kinds.SONOFF_DUALR3, backup=None, **inputs):
        """The step done, the device's Sonoff backup having `settings`, or its flash read as `backup`."""
        inputs = {"source": source, **inputs}
        set_up = inching.set_up_tasmota
        if isinstance(device, FakeEsphome):
            set_up, inputs = inching.set_up_esphome, {"device_ip": device.HOST, **inputs}
        if isinstance(device, FakeOpenBeken):
            set_up, inputs = inching.set_up_openbeken, {"device_ip": device.HOST, **inputs}
        self.inputs = inputs
        self.ctx = ctx = SimpleNamespace(device=device, state=SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__))
        with mock.patch.object(inching.kinds, "of_run", side_effect=lambda state: {id(ctx.state): kind}[id(state)]), \
                mock.patch.object(sonoff_kept, "in_backup", side_effect=lambda of: of.state and (
                    sonoff_kept.of_flash(kind, backup) if backup else sonoff_kept.Kept(settings, settings))), \
                mock.patch.object(output, "log_only") as self.logged, mock.patch.object(inching, "TAKES", 0.0), \
                mock.patch.object(inching.time, "sleep") as self.slept, \
                mock.patch.object(esphome, "_fetch", side_effect=getattr(device, "fetch", None)), \
                getattr(device, "answering", contextlib.nullcontext)():
            result = set_up(ctx)
        self.assertEqual(inputs.get(inching.OUTCOME), result.get("inching"))   # its report says what the step does
        return result

    def test_what_the_device_has_now_is_given_and_not_what_its_backup_had(self):
        now, one = {**S60_NEVER_SET, "pulse0state": True, "pulse0time": 5000}, kinds.SONOFF_S60
        before = {**now, "pulse0time": 3000}
        for found, given in ((now, {"PulseTime1": 50}), (S60_NEVER_SET, {})):   # changed, and taken off
            device = FakeTasmota()
            self.give(device, before, kind=one, **as_found(relays=found))
            self.assertEqual(device.times, given)
            self.assertIn("read off the device", self.logged.call_args_list[0].args[0])
        self.assertEqual(self.give(FakeTasmota(), before, kind=one, **as_found()), {"inching": "not read"})
        device = FakeTasmota()
        self.give(device, before, kind=one, **{sonoff_kept.KEPT: {"from": sonoff_kept.EARLIER}})
        self.assertEqual(device.times, {"PulseTime1": 30})
        self.assertIn("in its earlier Sonoff backup", self.logged.call_args_list[0].args[0])

    def test_auto_mode_is_as_the_device_has_it_now(self):
        comes_on = {**S60_NEVER_SET, "pulse0state": True, "pulse0time": 3000, "pulse0action": inching.ON}
        for before, now, outcome in ((1, 0, "carried"), (0, 1, "not all carried")):
            settings = [{**comes_on, inching.AUTO_MODE: mode} for mode in (before, now)]
            self.assertEqual(self.give(FakeTasmota(), settings[0], kind=kinds.SONOFF_THR316, **as_found(relays=settings[1])),
                             {"inching": outcome})

    def test_each_relays_time_is_given_and_said(self):
        device = FakeTasmota()
        settings = {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000, "pulse1State": True, "pulse1Time": 30000}
        self.assertEqual(self.give(device, settings), {"inching": "carried"})
        self.assertEqual(device.times, {"PulseTime1": 30, "PulseTime2": 130})
        self.assertEqual(inching.left_to_say(self.ctx),
                         ["Inching carried across: relay 1 goes off after 3 s, relay 2 goes off after 30 s."])

    def test_a_relay_with_none_set_is_left_alone(self):
        device = FakeTasmota()
        self.give(device, {**NEVER_SET, "pulse1State": True, "pulse1Time": 500})
        self.assertEqual(device.given(), ["Backlog PulseTime2 5", "PulseTime2 5"])
        self.assertEqual(inching.left_to_say(self.ctx), ["Inching carried across: relay 2 goes off after 0.5 s."])

    def test_with_none_set_nothing_is_given_or_said(self):
        device = FakeTasmota()
        self.assertEqual(self.give(device, NEVER_SET), {})
        self.assertEqual((device.given(), inching.left_to_say(self.ctx)), ([], []))

    def test_what_a_firmware_kept_from_when_the_device_was_on_it_before_is_taken_out(self):
        # Seen in the emulator: Tasmota's settings outlive a move to ESPHome and
        # back, and a relay whose inching its owner had turned off went off.
        one = {**NEVER_SET, "pulse1State": True, "pulse1Time": 3000}
        for settings, time in ((NEVER_SET, 0), (one, 3)):
            tasmota, on_esphome = FakeTasmota(), FakeEsphome()
            tasmota.times, tasmota.power_on = {"PulseTime1": 20, "PulseTime2": 40}, inching.COMES_ON
            on_esphome.time = {"Relay inching": 2.0, "Relay 2 inching": 4.0}
            on_esphome.way["Relay 2 inching direction"] = "Turn on"
            for device in (tasmota, on_esphome):
                self.assertEqual(bool(self.give(device, settings)), bool(time))
                self.assertFalse(any("relay 1" in line for line in inching.left_to_say(self.ctx)))
            # A PowerOnState that has each relay come on would turn the other's round.
            self.assertEqual((tasmota.times, tasmota.power_on), ({"PulseTime1": 0, "PulseTime2": 10 * time}, 3))
            self.assertEqual(list(on_esphome.time.values()), [0, time])
            self.assertEqual(on_esphome.way["Relay 2 inching direction"], "Turn off" if time else "Turn on")

    def test_a_left_over_time_is_not_taken_out_where_the_run_does_not_know_what_the_device_ran(self):
        device = FakeTasmota()
        device.times["PulseTime1"] = 20
        self.give(device, NEVER_SET, "installer")
        self.assertEqual(device.times, {"PulseTime1": 20})

    def test_one_tasmota_has_no_value_for_is_given_as_the_longest_not_longer_and_both_said(self):
        device = FakeTasmota()
        settings = {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000, "pulse1State": True, "pulse1Time": 30500}
        self.assertEqual(self.give(device, settings), {"inching": "carried"})
        self.assertEqual(device.times, {"PulseTime1": 30, "PulseTime2": 130})
        self.assertEqual(inching.left_to_say(self.ctx),
                         ["Inching carried across: relay 1 goes off after 3 s, relay 2 goes off after 30 s (30.5 s in "
                          "the eWeLink app)."])

    def test_one_not_understood_is_left_out_said_and_logged_the_other_given(self):
        device = FakeTasmota()
        settings = {**NEVER_SET, "pulse0State": True, "pulse0Time": 700, "pulse1State": True, "pulse1Time": 3000}
        self.assertEqual(self.give(device, settings), {"inching": "not understood"})
        self.assertEqual(device.times, {"PulseTime2": 30})
        said = ["Inching carried across: relay 2 goes off after 3 s.",
                "Inching not carried across: relay 1's setting is not understood. Set PulseTime1 in Tasmota's console."]
        self.assertEqual(inching.left_to_say(self.ctx), said)
        logged = [call.args[0].strip() for call in self.logged.call_args_list]
        self.assertEqual(logged[1:], said)
        self.assertIn('"pulse0Time": 700', logged[0])   # as the backup has it

    def test_ones_not_understood_are_left_out_and_said(self):
        device = FakeTasmota()
        self.assertEqual(self.give(device, {"deviceMode": 1, "pulse0State": True, "pulse0Time": "x", "pulse1State": 1}),
                         {"inching": "not understood"})
        self.assertEqual(device.given(), [])
        self.assertEqual(inching.left_to_say(self.ctx),
                         ["Inching not carried across: relay 1's setting is not understood, relay 2's setting is not "
                          "understood. Set PulseTime1 and PulseTime2 in Tasmota's console."])

    def test_a_backup_that_cannot_be_read_is_said(self):
        device = FakeTasmota()
        self.assertEqual(self.give(device, None), {"inching": "not read"})
        self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [NOT_READ]))

    def test_the_step_done_again_gives_nothing_twice_and_still_says_it(self):
        device = FakeTasmota()
        device.times["PulseTime1"] = 30
        self.assertEqual(self.give(device, {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000}), {"inching": "carried"})
        self.assertEqual(device.given(), [])
        self.assertEqual(len(inching.left_to_say(self.ctx)), 1)

    def test_a_device_that_drives_a_motor_is_not_touched(self):
        device, settings = FakeTasmota(), {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000}
        for mode in (2, 3, None):
            self.assertEqual(self.give(device, {**settings, "deviceMode": mode}), {})
        self.assertEqual(self.give(device, settings, motor_running="tasmota"), {})
        self.assertEqual(device.sent, [])

    def test_the_backups_is_given_only_to_a_device_come_from_sonoffs_firmware(self):
        settings = {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000}
        for source, given in (("sonoff", True), ("esphome", False), ("untemplated", False)):
            with self.subTest(source=source):
                device = FakeTasmota()
                self.give(device, settings, source)
                self.assertEqual(bool(device.times), given)
        # From the installer a run left on it, once the device or its record says what it ran.
        for ran, given in (("sonoff", True), ("esphome", False)):
            device = FakeTasmota()
            self.give(device, settings, "installer", **{run_record.CAME_FROM: ran})
            self.assertEqual(bool(device.times), given)

    def test_a_run_that_does_not_know_what_the_device_ran_says_what_to_set_and_gives_none(self):
        settings = {**NEVER_SET, "pulse0State": True, "pulse0Time": 30500, "pulse1State": True, "pulse1Time": 700}
        for source in ("installer", "committed"):
            with self.subTest(source=source):
                device = FakeTasmota()
                self.assertEqual(self.give(device, settings, source), {"inching": "not understood"})
                self.assertEqual((device.sent, inching.left_to_say(self.ctx)), (
                    [], ["Inching not carried across: relay 1's 30.5 s, relay 2's setting is not understood. "
                         "Set PulseTime1 130 and PulseTime2 in Tasmota's console."]))
                # None set, or no backup to say: nothing to tell. Known after all: as of any other.
                for found in (NEVER_SET, None):
                    self.assertEqual(self.give(device, found, source), {})
                    self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], []))
                for known, given in (("sonoff", True), ("esphome", False)):
                    for told in ({run_record.CAME_FROM: known}, {run_record.CARRIED: {"came_from": known}}):
                        device = FakeTasmota()
                        self.give(device, settings, source, **told)
                        self.assertEqual(bool(device.times), given)

    def test_a_relay_that_comes_on_by_itself_is_given_both_settings_the_power_on_state_first(self):
        settings = {**S60_NEVER_SET, "pulse0state": True, "pulse0time": 30500, "pulse0action": 1}
        for kind, kept in ((kinds.SONOFF_S60, settings), (kinds.SONOFF_TH_ELITE, settings),
                           (kinds.SONOFF_BASICR4, record(2, 30500))):
            with self.subTest(kind=kind.key):
                device = FakeTasmota()
                self.assertEqual(self.give(device, kept, kind=kind), {"inching": "carried"})
                self.assertEqual(device.given()[1:], ["PowerOnState 5", "PulseTime1 130"])
                self.assertEqual(inching.left_to_say(self.ctx), [
                    "Inching carried across: relay 1 comes on 30 s after it goes off (30.5 s in the eWeLink app), and "
                    "after a power cut."])
                self.give(device, kept, kind=kind)
                self.assertEqual(len(device.given()), 3)   # the step done again

    def test_one_that_goes_off_leaves_the_power_on_state_alone(self):
        for kind, kept in ((kinds.SONOFF_S60, {**S60_NEVER_SET, "pulse0state": True, "pulse0time": 3000}),
                           (kinds.SONOFF_MINIR4, record(1, 3000))):
            device = FakeTasmota()
            self.assertEqual(self.give(device, kept, kind=kind), {"inching": "carried"})
            self.assertEqual((device.times, device.power_on), ({"PulseTime1": 30}, 3))

    def test_a_power_on_state_not_taken_is_given_again(self):
        device = FakeTasmota()
        device.times["PulseTime1"] = 5
        self.give(device, {**S60_NEVER_SET, "pulse0state": True, "pulse0action": 1}, kind=kinds.SONOFF_S60)
        self.assertEqual(device.power_on, inching.COMES_ON)

    def test_tasmota_cannot_have_one_come_on_beside_another_relay(self):
        # PowerOnState is for every relay: the other would lose its own.
        self.assertFalse(inching.comes_on(kinds.SONOFF_DUALR3))
        for kind in kinds.EVERY:
            if kind.inching == "either way" or kind.inching == "ais":
                self.assertTrue(inching.comes_on(kind), kind.key)
        device, kind = FakeTasmota(), replace(kinds.SONOFF_NSPANEL, inching="either way")
        settings = {**S60_NEVER_SET, "pulse0state": True, "pulse0action": 1, "pulse1state": True, "pulse1time": 3000,
                    "pulse1action": 2}
        self.assertEqual(self.give(device, settings, kind=kind), {"inching": "not all carried"})
        self.assertEqual((device.times, device.power_on), ({"PulseTime2": 30}, 3))
        self.assertEqual(inching.left_to_say(self.ctx), [
            "Inching carried across: relay 2 goes off after 3 s.",
            "Inching not carried across: relay 1's 0.5 s, to come on after it goes off."])

    def test_a_relay_does_not_come_on_by_itself_where_auto_mode_was_on(self):
        # Its thermostat stops with Sonoff's firmware: a heater would stay on.
        settings = {**S60_NEVER_SET, "pulse0state": True, "pulse0time": 3000, "pulse0action": 1, inching.AUTO_MODE: 1}
        device = FakeTasmota()
        self.assertEqual(self.give(device, settings, kind=kinds.SONOFF_TH_ELITE), {"inching": "not all carried"})
        self.assertEqual((device.given(), inching.left_to_say(self.ctx)), ([], [
            "Inching not carried across: relay 1's 3 s, to come on after it goes off, with auto mode on."]))
        # Off by itself is as safe without it; and auto mode off is none.
        for change in ({"pulse0action": 2}, {inching.AUTO_MODE: 0}):
            self.assertEqual(self.give(FakeTasmota(), {**settings, **change}, kind=kinds.SONOFF_TH_ELITE),
                             {"inching": "carried"})

    def test_one_to_come_on_where_the_run_does_not_know_what_the_device_ran_says_both_settings(self):
        device = FakeTasmota()
        self.give(device, {**S60_NEVER_SET, "pulse0state": True, "pulse0action": 1}, "installer", kinds.SONOFF_S60)
        self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [
            "Inching not carried across: relay 1's 0.5 s, to come on after it goes off. Set PowerOnState 5 and "
            "PulseTime1 5 in Tasmota's console."]))

    def test_a_record_of_a_layout_not_known_is_said_not_to_be_read(self):
        for device in (FakeTasmota(), FakeEsphome()):
            self.assertEqual(self.give(device, b"another layout", kind=kinds.SONOFF_BASICR4), {"inching": "not read"})
            self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [NOT_READ]))

    def test_every_espressif_kind_converted_has_a_form_known(self):
        for kind in kinds.EVERY:
            self.assertIn(kind.inching, ("", *FORMS), kind.key)
            if kind.family == "espressif" and kind.ready:
                self.assertTrue(kind.inching, kind.key)
            self.assertEqual(kind.inching == "ais", kind.ais_sdk, kind.key)

    def test_no_other_kind_is_given_any(self):
        for kind in kinds.EVERY:
            if not kind.inching:
                self.assertEqual(self.give(FakeTasmota(), {"pulse0State": True, "pulse0Time": 3000}, kind=kind), {})

    def test_one_that_does_not_take_it_stops_the_step_safe_to_do_again(self):
        for device in (FakeTasmota(takes=False), FakeEsphome(takes=False)):
            with self.assertRaisesRegex(inching.Abort, "safe to do this step again"):
                self.give(device, {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000})

    def test_a_tasmota_slow_to_take_it_is_given_a_while(self):
        # It runs a Backlog a command each 200 ms.
        class Slow(FakeTasmota):
            asked = 0

            def command(self, text, timeout=None):
                self.asked += text.startswith("PulseTime1")
                self.takes = True
                answer = super().command(text)
                return {"PulseTime1": {"Set": 0}} if text == "PulseTime1" and self.asked < 6 else answer
        ctx = SimpleNamespace(device=Slow())
        with mock.patch.object(inching.time, "sleep") as slept, \
                mock.patch.object(inching.time, "monotonic", side_effect=itertools.count(inching.TAKES)):
            self.assertEqual(inching.give_tasmota(ctx, {1: Inching(3000)}).taken, {1})
        self.assertEqual({call.args for call in slept.call_args_list}, {(inching.LOOK,)})

    def test_a_tasmota_that_stops_answering_has_not_taken_it(self):
        device = FakeTasmota()
        device.command = mock.Mock(side_effect=lambda text, timeout=None: {} if "Backlog" in text else {}["none"])
        with self.assertRaisesRegex(inching.Abort, "safe to do this step again"):
            self.give(device, {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000})

    def test_esphome_is_given_each_relays_time_exactly_from_each_form(self):
        for kind, settings, time, said in (
                (kinds.SONOFF_DUALR3, {**NEVER_SET, "pulse0State": True, "pulse0Time": 30500, "pulse1State": True,
                                       "pulse1Time": OFF_ONLY.longest}, [30.5, 3600.0],
                 "relay 1 goes off after 30.5 s, relay 2 goes off after 3600 s"),
                (kinds.SONOFF_S60, {**S60_NEVER_SET, "pulse0state": True, "pulse0time": 3_599_500}, [3599.5, 0.0],
                 "relay 1 goes off after 3599.5 s"),
                (kinds.SONOFF_BASICR4, record(1, AIS.longest), [86399.5, 0.0], "relay 1 goes off after 86399.5 s")):
            with self.subTest(kind=kind.key):
                device = FakeEsphome()
                self.assertEqual(self.give(device, settings, kind=kind), {"inching": "carried"})
                self.assertEqual((list(device.time.values()), set(device.way.values())), (time, {"Turn off"}))
                self.assertEqual(inching.left_to_say(self.ctx), [f"Inching carried across: {said}."])

    def test_a_relay_with_none_set_is_left_alone_on_esphome(self):
        device = FakeEsphome()
        self.give(device, {**NEVER_SET, "pulse1State": True, "pulse1Time": 500})
        self.assertEqual(device.sent, [("Relay 2 inching", "0.5")])
        device = FakeEsphome()
        self.assertEqual(self.give(device, NEVER_SET), {})
        self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], []))

    def test_a_relay_on_that_is_to_come_on_by_itself_is_not_switched_off_as_esphome_is_given_it(self):
        settings = {**S60_NEVER_SET, "pulse0state": True, "pulse0time": 3000, "pulse0action": 1}
        for time, way in ((0.0, "Turn off"), (5.0, "Turn off"), (5.0, "Turn on")):
            device = FakeEsphome()
            device.time["Relay inching"], device.way["Relay inching direction"] = time, way
            self.assertEqual(self.give(device, settings, kind=kinds.SONOFF_S60), {"inching": "carried"})
            self.assertEqual((device.time["Relay inching"], device.way["Relay inching direction"], device.switched),
                             (3.0, "Turn on", []))
            self.assertEqual(inching.left_to_say(self.ctx),
                             ["Inching carried across: relay 1 comes on 3 s after it goes off."])

    def test_nor_one_off_that_goes_off_by_itself_switched_on(self):
        device = FakeEsphome(on=False)
        device.time["Relay inching"], device.way["Relay inching direction"] = 5.0, "Turn on"
        self.give(device, {**S60_NEVER_SET, "pulse0state": True, "pulse0time": 3000}, kind=kinds.SONOFF_S60)
        self.assertEqual((device.time["Relay inching"], device.way["Relay inching direction"], device.switched),
                         (3.0, "Turn off", []))

    def test_the_step_done_again_gives_esphome_nothing_twice_and_still_says_it(self):
        settings, device = {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000}, FakeEsphome()
        self.give(device, settings)
        sent = list(device.sent)
        self.assertEqual(self.give(device, settings), {"inching": "carried"})
        self.assertEqual((device.sent, len(inching.left_to_say(self.ctx))), (sent, 1))

    def test_an_esphome_without_the_settings_is_said_and_does_not_stop_the_run(self):
        # An earlier build, or the owner's own: its page has no such number.
        settings = {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000, "pulse1State": True, "pulse1Time": 700}
        for relays, outcome in (((), ["Inching not carried across: relay 1's 3 s, relay 2's setting is not understood. "
                                      "Set Relay 2 inching on the device's page." + inching.NO_SETTING]),
                                ((1, 2), ["Inching carried across: relay 1 goes off after 3 s.",
                                          "Inching not carried across: relay 2's setting is not understood. Set Relay 2 "
                                          "inching on the device's page."])):
            device = FakeEsphome(relays)
            self.assertEqual(self.give(device, settings), {"inching": "not understood"})
            self.assertEqual(inching.left_to_say(self.ctx), outcome)
            self.assertEqual(bool(device.sent), bool(relays))

    def test_an_esphome_that_misses_a_request_is_asked_again(self):
        device = FakeEsphome(deaf=3)
        self.assertEqual(self.give(device, {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000}),
                         {"inching": "carried"})
        self.assertEqual(device.time["Relay inching"], 3.0)

    def test_an_esphome_that_misses_a_setting_is_given_it_again_after_a_pause_up_to_the_last_try(self):
        settings = {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000}
        for misses in range(inching.TRIES):
            device = FakeEsphome(misses=misses)
            self.assertEqual(self.give(device, settings), {"inching": "carried"})
            self.assertEqual(device.sent, [("Relay inching", "3")] * (misses + 1))
            self.assertEqual([call.args[0] for call in self.slept.call_args_list if call.args[0]],
                             [inching.PAUSE] * min(misses + 1, inching.TRIES - 1))
        with self.assertRaises(inching.Abort):
            self.give(FakeEsphome(misses=inching.TRIES), settings)

    def test_an_esphome_that_gives_nothing_for_it_never_stops_the_run(self):
        # It wants a login of its owner's, say, so is not said to have none; or has a number of that name alone.
        half = FakeEsphome()
        half.way.clear()
        for device, said in ((FakeEsphome(deaf=99), " Set Relay inching to 3 on the device's page."),
                             (half, inching.NO_SETTING)):
            self.assertEqual(self.give(device, {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000}),
                             {"inching": "not all carried"})
            self.assertEqual((device.sent, inching.left_to_say(self.ctx)),
                             ([], ["Inching not carried across: relay 1's 3 s." + said]))

    def test_the_step_done_again_says_nothing_of_what_it_said_before(self):
        self.assertEqual(self.give(FakeEsphome(), NEVER_SET, inching_said=[NOT_READ],
                                   **{inching.OUTCOME: "not read"}), {})
        self.assertEqual(inching.left_to_say(self.ctx), [])

    def test_a_relay_does_not_come_on_by_itself_on_esphome_either_where_auto_mode_was_on(self):
        settings = {**S60_NEVER_SET, "pulse0state": True, "pulse0time": 3000, "pulse0action": 1, inching.AUTO_MODE: 1}
        device = FakeEsphome()
        self.assertEqual(self.give(device, settings, kind=kinds.SONOFF_TH_ELITE), {"inching": "not all carried"})
        self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [
            "Inching not carried across: relay 1's 3 s, to come on after it goes off, with auto mode on."]))
        for change in ({"pulse0action": 2}, {inching.AUTO_MODE: 0}):
            self.assertEqual(self.give(FakeEsphome(), {**settings, **change}, kind=kinds.SONOFF_TH_ELITE),
                             {"inching": "carried"})

    def test_esphome_can_have_one_come_on_beside_another_relay(self):
        # Its way is each relay's own, where Tasmota's PowerOnState is not.
        self.assertTrue(inching.ESPHOME.can(kinds.SONOFF_DUALR3, Inching(3000, True)))
        self.assertFalse(inching.TASMOTA.can(kinds.SONOFF_DUALR3, Inching(3000, True)))

    def test_esphome_on_a_device_whose_run_does_not_know_what_it_ran_is_given_none(self):
        settings = {**S60_NEVER_SET, "pulse0state": True, "pulse0time": 30500, "pulse0action": 1}
        for source in ("installer", "committed"):
            device = FakeEsphome()
            self.assertEqual(self.give(device, settings, source, kinds.SONOFF_S60), {"inching": "not all carried"})
            self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [
                "Inching not carried across: relay 1's 30.5 s, to come on after it goes off. Set Relay inching "
                "direction to Turn on and Relay inching to 30.5 on the device's page."]))

    def test_nothing_is_given_to_an_esphome_updated_or_on_a_device_that_drives_a_motor(self):
        settings, device = {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000}, FakeEsphome()
        for source, inputs in (("esphome", {}), ("outdated", {"firmware": "esphome"}), ("sonoff", {"motor_running": "x"})):
            with self.subTest(source=source):
                self.assertEqual(self.give(device, settings, source, **inputs), {})
        self.assertEqual(self.give(device, {**settings, "deviceMode": 2}), {})
        self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], []))

    def test_esphomes_settings_are_found_by_the_names_its_config_gives_them(self):
        shared = (Path(__file__).resolve().parents[2] / "devices/shared-esphome/inching.yaml").read_text(encoding="utf-8")
        names = [name.replace("${name}", "{}") for name in re.findall(r'(?m)^    name: "(.+)"$', shared)]
        self.assertEqual(names, [inching.ESPHOME_TIME, inching.ESPHOME_WAY])
        self.assertEqual(re.findall(r'(?m)^      - "(.+)"$', shared), list(inching.ESPHOME_WAYS.values()))
        for kind in kinds.EVERY:
            config = Path(__file__).resolve().parents[2] / kind.folder / "esphome.yaml"
            if kind.inching and inching.has_way(kind) and config.is_file():
                included = re.findall(r'inching\.yaml, vars: \{relay: \w+, name: "([^"]+)"', config.read_text(encoding="utf-8"))
                self.assertEqual([(f"{name} inching", f"{name} inching direction") for name in included],
                                 [inching.esphome_names(n) for n in range(1, len(included) + 1)], kind.key)


def flash_of(shape, times, lock=0):
    """An ESP8266's flash whose newest record has `times` (ms) set, each channel's by its number."""
    each = range(1, shape.channels + 1)
    data = esp8266_record(shape, pulses=[int(n in times) for n in each], widths=[times.get(n, 1000) for n in each],
                          lock=lock)
    if not shape.ring:
        return bytes(one_relay(data, b"", 0))
    flash = blank()
    saved(flash, data)
    return bytes(flash)


class Esp8266Tests(unittest.TestCase):
    """An ESP8266's, from the record its Sonoff firmware keeps outside its stores."""
    give = SetUpTests.give

    def arrive(self, device, kind, flash, source="sonoff"):
        return self.give(device, None, source, kind, flash)

    def test_each_form_is_given_and_said(self):
        for kind, shape in ((kinds.SONOFF_S20, esp8266_settings.SWITCH), (kinds.SONOFF_MINI, esp8266_settings.SWITCH),
                            (kinds.SONOFF_TH16R2, esp8266_settings.THERMOSTAT),
                            (replace(kinds.SONOFF_S20, inching="esp8266 meter"), esp8266_settings.METER)):
            with self.subTest(kind=kind.key, form=kind.inching):
                self.assertIs(FORMS[kind.inching].shape, shape)
                device = FakeTasmota()
                self.assertEqual(self.arrive(device, kind, flash_of(shape, {1: 30500})), {"inching": "carried"})
                self.assertEqual((device.times, device.power_on), ({"PulseTime1": 130}, 3))
                self.assertEqual(inching.left_to_say(self.ctx), [
                    "Inching carried across: relay 1 goes off after 30 s (30.5 s in the eWeLink app)."])
                self.assertEqual(self.arrive(FakeTasmota(), kind, flash_of(shape, {})), {})

    def test_each_relay_of_the_four_channel_build(self):
        times = {1: 2000, 2: 3000, 3: 4000, 4: esp8266_settings.LONGEST}
        for kind in (kinds.SONOFF_DUALR2, kinds.SONOFF_TX3C, kinds.SONOFF_4CHPROR2):
            own = inching.relays(kind)
            with self.subTest(kind=kind.key):
                device = FakeTasmota()
                self.assertEqual(self.arrive(device, kind, flash_of(esp8266_settings.FOUR_CHANNELS, times)),
                                 {"inching": "carried"})
                # A channel the device has no relay on is logged alone.
                self.assertEqual(device.times, {f"PulseTime{n}": inching.pulse_time(times[n]) for n in own})
                self.assertEqual(inching.left_to_say(self.ctx)[0].count("relay "), len(own))
                self.assertIn(str(list(times.values())), self.logged.call_args_list[0].args[0])

    def test_one_on_a_channel_without_a_relay_alone_is_none(self):
        device = FakeTasmota()
        self.assertEqual(self.arrive(device, kinds.SONOFF_DUALR2, flash_of(esp8266_settings.FOUR_CHANNELS, {3: 3000})), {})
        self.assertEqual((device.given(), inching.left_to_say(self.ctx)), ([], []))

    def test_a_backup_not_read_and_one_not_understood_are_said_apart(self):
        for kind, lead in ((kinds.SONOFF_S20, inching.INCHING_IF_SET), (kinds.SONOFF_4CHR3, inching.BOTH_IF_SET)):
            shape = FORMS[kind.inching].shape
            for flash, line, outcome in ((None, inching.NOT_READ, "not read"), (b"\xff" * 0x1000, inching.NOT_READ, "not read"),
                                         (flash_of(shape, {1: 1234}), inching.NOT_UNDERSTOOD, "not understood")):
                with self.subTest(kind=kind.key, outcome=outcome):
                    device = FakeTasmota()
                    self.assertEqual(self.arrive(device, kind, flash), {"inching": outcome})
                    self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [line.format(lead)]))

    def test_nothing_of_a_record_is_logged_but_its_settings(self):
        flash = bytearray(flash_of(esp8266_settings.SWITCH, {1: 1234}))
        flash[0x7C008:0x7C00C], flash[0x7C014:0x7C01C] = b"home", b"password"
        self.arrive(FakeTasmota(), kinds.SONOFF_MINI, bytes(flash))
        logged = " ".join(call.args[0] for call in self.logged.call_args_list)
        self.assertIn("1234", logged)
        for text in (b"home", b"password"):
            self.assertNotIn(text.decode(), logged)
            self.assertNotIn(text.hex(), logged)
            self.assertNotIn(str(int.from_bytes(text[:4], "little")), logged)

    def test_esphome_is_given_each_form_and_number_of_relays_by_its_time_alone(self):
        times = {1: 500, 2: 11500, 3: 30500, 4: esp8266_settings.LONGEST}
        for kind in (kinds.SONOFF_S20, kinds.SONOFF_TH16R2, kinds.SONOFF_POWR2, kinds.SONOFF_DUALR2, kinds.SONOFF_TX3C,
                     kinds.SONOFF_4CHR3):
            own, shape = inching.relays(kind), FORMS[kind.inching].shape
            with self.subTest(kind=kind.key):
                device = FakeEsphome(own, packed=True)
                flash = flash_of(shape, times if shape.channels > 1 else {1: 500})
                self.assertEqual(self.arrive(device, kind, flash), {"inching": "carried"})
                # Exactly, and of a Dual R2's record its own two channels alone.
                self.assertEqual(list(device.time.values()), [times[relay] / 1000 for relay in own])
                self.assertEqual(inching.left_to_say(self.ctx), ["Inching carried across: " + ", ".join(
                    f"relay {relay} goes off after {times[relay] / 1000:g} s" for relay in own) + "."])
                sent = list(device.sent)
                self.assertEqual(self.arrive(device, kind, flash), {"inching": "carried"})
                self.assertEqual((device.sent, len(inching.left_to_say(self.ctx))), (sent, 1))

    def test_a_relay_with_none_set_is_left_alone_on_esphome_and_one_left_from_before_taken_out(self):
        device = FakeEsphome((1, 2), packed=True)
        device.time["Relay inching"] = 5.0
        self.arrive(device, kinds.SONOFF_DUALR2, flash_of(esp8266_settings.FOUR_CHANNELS, {2: 3000}))
        self.assertEqual((device.time, device.sent), ({"Relay inching": 0.0, "Relay 2 inching": 3.0},
                                                      [("Relay inching", "0"), ("Relay 2 inching", "3")]))
        # Its record has a time for a channel it has no relay on.
        self.assertEqual(self.arrive(device := FakeEsphome((1, 2), packed=True), kinds.SONOFF_DUALR2,
                                     flash_of(esp8266_settings.FOUR_CHANNELS, {3: 3000})), {})
        self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], []))

    def test_the_time_kept_is_the_one_the_config_makes_of_it(self):
        fine, tenth, step, longest = packed_sums()
        self.assertEqual((inching.PACKED_TENTHS, inching.PACKED_LONGEST), (fine, longest * 1000))
        for ms in (0, 99, tenth, 12_099, fine - 1, fine, fine + 1, fine + step - 1, fine + step, 3_599_999,
                   int(longest * 1000) - 1, int(longest * 1000)):
            self.assertEqual(inching.packed(ms), round(keeps(ms / 1000) * 1000), ms)
        self.assertEqual(inching.packed(int(longest * 1000) + 1), longest * 1000)

    def test_a_time_kept_as_another_is_taken_and_both_said(self):
        # None of Sonoff's is: one from elsewhere.
        for ms, kept in ((12_300, 12.0), (90_000_000, inching.PACKED_LONGEST / 1000)):
            device = FakeEsphome((1,), packed=True)
            with mock.patch.object(inching, "in_sonoffs", return_value=({1: Inching(ms)}, inching.NOT_READ)):
                self.assertEqual(self.arrive(device, kinds.SONOFF_S20, None), {"inching": "carried"})
            self.assertEqual((device.time["Relay inching"], len(device.sent)), (kept, 1))
            self.assertEqual(inching.left_to_say(self.ctx), [
                f"Inching carried across: relay 1 goes off after {kept:g} s ({ms / 1000:g} s in the eWeLink app)."])

    def test_a_relay_to_come_on_by_itself_or_with_a_time_too_short_is_given_none_on_esphome_and_said(self):
        for left, said in ((Inching(3000, True), "relay 1's 3 s, to come on after it goes off"), (Inching(99), "relay 1's 0.099 s")):
            device = FakeEsphome((1,), packed=True)
            with mock.patch.object(inching, "in_sonoffs", return_value=({1: left}, inching.NOT_READ)):
                self.assertEqual(self.arrive(device, kinds.SONOFF_S20, None), {"inching": "not all carried"})
            self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [f"Inching not carried across: {said}."]))

    def test_an_esphome_without_the_setting_is_said_and_one_that_does_not_answer_is_not_taken_for_it(self):
        flash, lead = flash_of(esp8266_settings.SWITCH, {1: 3000}), "Inching not carried across: relay 1's 3 s."
        for device, said, waits in ((FakeEsphome((), packed=True), inching.NO_SETTING, 0),
                                    (FakeEsphome((1,), packed=True, deaf=99), " Set Relay inching to 3 on the device's page.",
                                     inching.TRIES - 1)):
            self.assertEqual(self.arrive(device, kinds.SONOFF_S20, flash), {"inching": "not all carried"})
            self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [lead + said]))
            self.assertEqual([call.args[0] for call in self.slept.call_args_list if call.args[0]], [inching.PAUSE] * waits)
        self.assertEqual(self.arrive(FakeEsphome((1,), packed=True, deaf=3), kinds.SONOFF_S20, flash), {"inching": "carried"})

    def test_an_esphome_that_does_not_take_it_stops_the_step_safe_to_do_again(self):
        flash = flash_of(esp8266_settings.SWITCH, {1: 3000})
        with self.assertRaisesRegex(inching.Abort, r"\(Relay inching\); it is safe to do this step again"):
            self.arrive(FakeEsphome((1,), packed=True, takes=False), kinds.SONOFF_S20, flash)
        self.assertEqual(self.arrive(device := FakeEsphome((1,), packed=True, misses=1), kinds.SONOFF_S20, flash),
                         {"inching": "carried"})
        self.assertEqual(device.sent, [("Relay inching", "3")] * 2)

    def test_what_an_esphome_runs_with_is_read_by_its_time_alone(self):
        device = FakeEsphome((1,), packed=True)
        device.time["Relay inching"] = 5.5
        self.assertEqual(MoveTests.note(self, device, "esphome", kinds.SONOFF_S20), {"1": [5500, False]})
        self.assertEqual(self.waited, [mock.call(0)])

    def test_the_esphome_with_a_way_is_the_one_whose_config_has_it(self):
        for kind in kinds.EVERY:
            config = Path(__file__).resolve().parents[2] / kind.folder / "esphome.yaml"
            if kind.inching and config.is_file():
                config = config.read_text(encoding="utf-8")
                self.assertEqual((inching.has_way(kind), not inching.has_way(kind)),
                                 ("/inching.yaml" in config, "/inching-packed.yaml" in config), kind.key)

    def test_each_kind_has_the_form_of_its_firmware(self):
        # By the model it calls itself (docs/espressif-research.md, "Inching and interlock on the ESP8266 builds").
        # A kind on a model not here, or with the S20's by default, is to be given its own.
        forms = {"PSA-B01-GL": "esp8266 switch", "ITA-GZ1-GL": "esp8266 switch", "PSF-B01-GL": "esp8266 switch",
                 "PSF-BD1-GL": "esp8266 switch", "PSA-BHA-GL": "esp8266 thermostat", "PSC-B67-GL": "esp8266 meter",
                 "PSF-B04-GL": "esp8266 four channels", "PSF-BFB-GL": "", "PSF-BRA-GL": "", "PSF-BTA-GL": "",
                 "PSC-B01-GL": ""}
        for kind in kinds.EVERY:
            if kind.family == "esp8266":
                form = "" if kind.fan_speeds else forms[kind.stock_model]
                self.assertEqual((kind.inching, kind.interlock), (form, form == "esp8266 four channels"), kind.key)
            else:
                self.assertFalse(kind.interlock, kind.key)


def region(value):
    """A Beken backup's region whose app store has `value` as its outlet settings."""
    return outlets.region(ef40.build({outlet_settings.KEY: value}, outlets.SIZE))


def inches(pulse="on", switch="off", width=3000):
    """One with this inching."""
    return region(outlets.value(outlets.entry(pulse, switch, width)))


class BekenTests(unittest.TestCase):
    """A Beken's, from the value its Sonoff firmware keeps, given to OpenBeken as
    its startup command, or to ESPHome."""
    give = SetUpTests.give
    TEXT = inching.openbeken_text(Inching(3000))
    OWN = "startDriver NTP; ntp_setServer 192.0.2.1"

    def arrive(self, device, flash, source="sonoff", kind=kinds.SONOFF_S61, **inputs):
        return self.give(device, None, source, kind, flash, **inputs)

    def test_every_beken_kind_has_its_form_and_no_other_kind(self):
        self.assertEqual({kind.key for kind in kinds.EVERY if kind.inching == "beken"},
                         {kind.key for kind in kinds.EVERY if kind.family == "beken" and kind.has_relay})
        for kind in kinds.EVERY:
            if kind.family == "beken":
                self.assertEqual(inching.relays(kind), [1], kind.key)
        self.assertEqual((FORMS["beken"].longest, inching.STEP), (outlet_settings.LONGEST, outlet_settings.STEP))

    def test_each_way_is_given_to_openbeken_restarted_and_said(self):
        for switch, on, said in (("off", False, "relay 1 goes off after 3 s"), ("on", True, "relay 1 comes on 3 s after it goes off")):
            for kind in (kinds.SONOFF_S61, kinds.SONOFF_BASIC_1GS, kinds.SONOFF_WS01):
                device = FakeOpenBeken()
                self.assertEqual(self.arrive(device, inches(switch=switch), kind=kind), {"inching": "carried"})
                self.assertEqual((device.runs, device.restarted), (inching.openbeken_text(Inching(3000, on)), 1))
                self.assertEqual(inching.left_to_say(self.ctx), [f"Inching carried across: {said}."])
        self.assertIn('"width":3000', self.logged.call_args_list[0].args[0].replace(" ", ""))

    def test_none_set_gives_openbeken_nothing_and_says_nothing(self):
        for flash in (region(outlets.NEVER_SET), inches("off", "on", 0)):
            device = FakeOpenBeken()
            self.assertEqual(self.arrive(device, flash), {})
            self.assertEqual((device.sent, device.restarted, inching.left_to_say(self.ctx)), ([], 0, []))

    def test_a_setting_not_understood_is_said_and_none_given(self):
        for flash in (inches(width=1234), inches(width=0), inches(width="3000"), inches(width=outlet_settings.LONGEST + 500),
                      inches(switch="sideways"), inches("maybe"), inches(None)):
            device = FakeOpenBeken()
            self.assertEqual(self.arrive(device, flash), {"inching": "not understood"})
            self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [
                "Inching not carried across: relay 1's setting is not understood. Set its startup command in OpenBeken's "
                "console, then restart it."]))

    def test_a_backup_that_does_not_say_and_one_not_understood_are_said_apart(self):
        for flash, line in ((outlets.region(), inching.NOT_READ), (region(b"no json"), inching.NOT_UNDERSTOOD),
                            (region(outlets.value()), inching.NOT_UNDERSTOOD)):
            device = FakeOpenBeken()
            self.assertEqual(self.arrive(device, flash), {"inching": inching.UNREAD[line]})
            self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [line.format(inching.INCHING_IF_SET)]))
        self.assertEqual(self.arrive(device, None), {"inching": "not read"})   # no backup

    def test_the_step_done_again_sends_and_restarts_nothing_and_still_says_it(self):
        device = FakeOpenBeken()
        self.arrive(device, inches())
        self.assertEqual(self.arrive(device, inches()), {"inching": "carried"})
        self.assertEqual((len(device.sent), device.restarted, len(inching.left_to_say(self.ctx))), (1, 1, 1))

    def test_one_left_from_an_earlier_stay_is_taken_out_or_replaced(self):
        for flash, text in ((inches("off"), ""), (inches(width=5000), inching.openbeken_text(Inching(5000)))):
            device = FakeOpenBeken(self.TEXT)
            self.arrive(device, flash)
            self.assertEqual((device.runs, device.restarted), (text, 1))

    def test_an_owners_startup_command_is_left_alone_and_what_to_add_said_and_none_of_it_logged(self):
        for own in (self.OWN, self.TEXT + "; " + self.OWN, self.TEXT.replace("backlog ", "")):
            device = FakeOpenBeken(own)
            self.assertEqual(self.arrive(device, inches()), {"inching": "not all carried"})
            self.assertEqual((device.runs, device.sent, device.restarted), (own, [], 0))
            self.assertEqual(inching.left_to_say(self.ctx), [
                "Inching not carried across: relay 1's 3 s. OpenBeken has a startup command of its own: add this to it, "
                f"then restart it: {self.TEXT.removeprefix('backlog ')}."])
            self.assertNotIn("192.0.2.1", str(self.logged.call_args_list))   # it may hold a password
            self.assertEqual(self.arrive(device, inches("off")), {})
            self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], []))

    def test_a_text_not_taken_or_a_restart_not_seen_stops_the_step_which_done_again_restarts_it(self):
        with self.assertRaisesRegex(inching.Abort, "safe to do this step again"):
            self.arrive(device := FakeOpenBeken(takes=False), inches())
        self.assertEqual(device.restarted, 0)   # nothing to restart for
        device = FakeOpenBeken(restarts=False)
        with self.assertRaisesRegex(inching.Abort, "safe to do this step again"):
            self.arrive(device, inches())
        # It has the text, but does not run it.
        self.assertEqual((device.startcmd, device.runs), (self.TEXT, ""))
        device.restarts = True
        self.assertEqual(self.arrive(device, inches(), **self.inputs), {"inching": "carried"})
        self.assertEqual(device.runs, self.TEXT)
        self.assertFalse(self.ctx.state.input(inching.RESTART_OWED))

    def test_a_text_gone_after_the_restart_stops_the_step(self):
        device = FakeOpenBeken()
        restart = device.restart
        device.restart = lambda host: restart(host) and not setattr(device, "startcmd", "")
        with self.assertRaises(inching.Abort):
            self.arrive(device, inches())

    def test_an_answer_lost_as_it_takes_it_or_a_request_missed_is_no_failure(self):
        for device in (FakeOpenBeken(lost=True), FakeOpenBeken(deaf=inching.TRIES - 1)):
            self.assertEqual(self.arrive(device, inches()), {"inching": "carried"})
            self.assertEqual(device.runs, self.TEXT)

    def test_an_openbeken_that_does_not_say_its_startup_command_is_given_none_and_what_to_set_said(self):
        device = FakeOpenBeken(deaf=99)
        self.assertEqual(self.arrive(device, inches()), {"inching": "not all carried"})
        self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [
            f'Inching not carried across: relay 1\'s 3 s. Set StartupCommand "{self.TEXT}" in OpenBeken\'s console, then '
            "restart it."]))

    def test_its_web_password_wanted_is_asked_for(self):
        for wanted in ("info", "command"):
            device = FakeOpenBeken()
            setattr(device, wanted, mock.Mock(side_effect=openbeken.NeedsPassword(device.HOST, False)))
            with self.assertRaises(errors.Locked):
                self.arrive(device, inches())

    def test_a_run_that_does_not_know_what_the_device_ran_gives_none(self):
        device = FakeOpenBeken()
        self.assertEqual(self.arrive(device, inches(), "installer"), {"inching": "not all carried"})
        self.assertEqual(device.sent, [])

    def test_a_startup_command_is_read_back_as_it_was_written_and_no_other(self):
        for width in (500, 3000, 12_300, 3_599_500, outlet_settings.LONGEST, 1, 12_345_678):
            for on in (False, True):
                text = inching.openbeken_text(Inching(width, on))
                self.assertEqual(inching.openbeken_inching(text), Inching(width, on))
                self.assertNotIn('"', text)   # it goes inside StartupCommand's own
                self.assertLess(len(text), 1568)   # initCommandLine, new_cfg.h
        for none in ("", "  "):
            self.assertEqual(inching.openbeken_inching(none), Inching(0))
        for at in range(len(self.TEXT)):
            changed = self.TEXT[:at] + ("x" if self.TEXT[at] != "x" else "y") + self.TEXT[at + 1:]
            self.assertIsNone(inching.openbeken_inching(changed), changed)
        for other in (self.TEXT + ";", " " + self.TEXT, self.TEXT + " ", self.TEXT.replace(" 3 1 ", " 3.0 1 "),
                      self.TEXT.replace(" 3 1 ", " 0 1 "), self.TEXT.replace(" 3 1 ", " 1.2.3 1 "),
                      self.TEXT.replace("Channel1", "Channel2"), self.TEXT.replace("CH1==1", "CH1==0"), self.OWN):
            self.assertIsNone(inching.openbeken_inching(other), other)

    def test_the_pages_give_the_text_the_tool_writes(self):
        docs = Path(__file__).resolve().parents[2] / "docs"
        for page in ("beken-research.md", "what-happens.md"):
            self.assertIn(self.TEXT, (docs / page).read_text(encoding="utf-8"), page)

    def test_the_relay_is_on_its_channel_on_every_table(self):
        tables = list(Path(__file__).resolve().parents[2].glob("devices/*/drv_autoflash_*.c"))
        self.assertTrue(tables)
        for table in tables:
            self.assertEqual(re.findall(r"\.relay_channel = (\d+)", table.read_text(encoding="utf-8")),
                             [str(inching.OPENBEKEN_CHANNEL)], table.name)

    def test_each_way_is_given_to_esphome_and_said(self):
        for switch, way, said in (("off", "Turn off", "relay 1 goes off after 3 s"),
                                  ("on", "Turn on", "relay 1 comes on 3 s after it goes off")):
            for kind in (kinds.SONOFF_S61, kinds.SONOFF_BASIC_1GS, kinds.SONOFF_WS01):
                device = FakeEsphome((1,))
                self.assertEqual(self.arrive(device, inches(switch=switch), kind=kind), {"inching": "carried"})
                self.assertEqual((device.time["Relay inching"], device.way["Relay inching direction"]), (3.0, way))
                self.assertEqual(inching.left_to_say(self.ctx), [f"Inching carried across: {said}."])

    def test_esphome_without_the_settings_is_said(self):
        self.assertEqual(self.arrive(FakeEsphome(()), inches()), {"inching": "not all carried"})
        self.assertEqual(inching.left_to_say(self.ctx), ["Inching not carried across: relay 1's 3 s." + inching.NO_SETTING])


class MoveTests(unittest.TestCase):
    """A device moved between ESPHome and Tasmota or OpenBeken: given what the
    one it left had as the run began, never what its Sonoff backup has."""
    BACKUP = {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000}

    def note(self, device, running, kind=kinds.SONOFF_DUALR3, **inputs):
        inputs = {"device_kind": kind.key, "device_ip": FakeEsphome.HOST, **inputs}
        ctx = SimpleNamespace(device=device, state=SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__))
        with mock.patch.object(esphome, "_fetch", side_effect=getattr(device, "fetch", None)), \
                getattr(device, "answering", contextlib.nullcontext)(), \
                mock.patch.object(output, "log_only") as self.logged, mock.patch.object(inching.time, "sleep") as slept:
            inching.note_running(ctx, running)
        self.waited = slept.call_args_list
        return json.loads(json.dumps(inputs.get(inching.NOTED)))   # as the run keeps it

    def move(self, left, running, arrived, kind=kinds.SONOFF_DUALR3):
        """What is said once a device with `left` on it, its run begun
        `running`, has arrived on `arrived`."""
        noted = self.note(left, running, kind)
        self.ctx = None
        case = SetUpTests()
        result = case.give(arrived, self.BACKUP, running, kind, **{inching.NOTED: noted})
        return result, inching.left_to_say(case.ctx)

    def test_from_esphome_to_tasmota(self):
        left, arrived = FakeEsphome(), FakeTasmota()
        left.time.update({"Relay inching": 7.3, "Relay 2 inching": 30.5})
        self.assertEqual(self.move(left, "esphome", arrived), ({"inching": "carried"}, [
            "Inching carried across: relay 1 goes off after 7.3 s, relay 2 goes off after 30 s (30.5 s on ESPHome)."]))
        self.assertEqual(arrived.times, {"PulseTime1": 73, "PulseTime2": 130})
        self.assertEqual(left.sent, [])   # asked, not changed

    def test_from_tasmota_to_esphome(self):
        for running in ("tasmota", "untemplated"):
            left, arrived = FakeTasmota(), FakeEsphome()
            left.times.update({"PulseTime1": 3, "PulseTime2": inching.HIGHEST})
            self.assertEqual(self.move(left, running, arrived), ({"inching": "carried"}, [
                "Inching carried across: relay 1 goes off after 0.3 s, relay 2 goes off after 65435 s."]))
            self.assertEqual(list(arrived.time.values()), [0.3, 65435.0])
            self.assertEqual(left.given(), [])

    def test_one_that_comes_on_by_itself_both_ways(self):
        left, arrived = FakeEsphome((1,)), FakeTasmota()
        left.time["Relay inching"], left.way["Relay inching direction"] = 5.0, "Turn on"
        self.assertEqual(self.move(left, "esphome", arrived, kinds.SONOFF_S60)[1],
                         ["Inching carried across: relay 1 comes on 5 s after it goes off, and after a power cut."])
        self.assertEqual((arrived.times, arrived.power_on), ({"PulseTime1": 50}, inching.COMES_ON))
        back = FakeEsphome((1,))
        self.assertEqual(self.move(arrived, "tasmota", back, kinds.SONOFF_S60)[1],
                         ["Inching carried across: relay 1 comes on 5 s after it goes off."])
        self.assertEqual((back.time["Relay inching"], back.way["Relay inching direction"]), (5.0, "Turn on"))

    def test_one_that_comes_on_beside_another_relay_goes_to_esphome_and_not_to_tasmota(self):
        left, arrived = FakeEsphome(), FakeTasmota()
        left.time.update({"Relay inching": 5.0, "Relay 2 inching": 3.0})
        left.way["Relay inching direction"] = "Turn on"
        self.assertEqual(self.move(left, "esphome", arrived), ({"inching": "not all carried"}, [
            "Inching carried across: relay 2 goes off after 3 s.",
            "Inching not carried across: relay 1's 5 s, to come on after it goes off."]))
        self.assertEqual((arrived.times, arrived.power_on), ({"PulseTime2": 30}, 3))
        left, arrived = FakeTasmota(), FakeEsphome()
        left.times["PulseTime2"], left.power_on = 30, inching.COMES_ON
        self.move(left, "tasmota", arrived)
        self.assertEqual((arrived.time["Relay 2 inching"], arrived.way["Relay 2 inching direction"]), (3.0, "Turn on"))

    def test_none_on_the_firmware_it_leaves_is_none_whatever_the_backup_has(self):
        for left, running, arrived in ((FakeEsphome(), "esphome", FakeTasmota()),
                                       (FakeTasmota(), "tasmota", FakeEsphome())):
            self.assertEqual(self.move(left, running, arrived), ({}, []))
            self.assertEqual([text for text in arrived.sent if " " in text], [])

    def test_an_esphome_without_the_settings_had_none_in_force(self):
        left, arrived = FakeEsphome(()), FakeTasmota()
        self.assertEqual(self.move(left, "esphome", arrived), ({}, []))
        self.assertEqual((arrived.given(), self.waited), ([], [mock.call(0)] * 2))   # not asked again
        self.assertIn("has no Relay inching", self.logged.call_args_list[0].args[0])

    def test_a_firmware_that_does_not_say_is_said_and_the_backups_not_given(self):
        class Silent(FakeTasmota):
            def command(self, text, timeout=None):
                raise inching.DeviceError("no answer")
        for left, running, arrived, name in ((FakeEsphome(deaf=99), "esphome", FakeTasmota(), "ESPHome"),
                                             (Silent(), "tasmota", FakeEsphome(), "Tasmota")):
            self.assertEqual(self.move(left, running, arrived), (
                {"inching": "not read"}, [inching.NOT_SAID.format(name)]))
            self.assertEqual(arrived.sent, [])

    def test_one_that_misses_a_request_is_asked_again(self):
        left = FakeEsphome(deaf=3)
        left.time["Relay inching"] = 3.0
        self.assertEqual(self.note(left, "esphome"), {"1": [3000, False]})
        self.assertIn(mock.call(inching.PAUSE), self.waited)

    def test_a_time_too_short_for_tasmota_is_said_not_given_as_none(self):
        left, arrived = FakeEsphome((1,)), FakeTasmota()
        left.fetch = lambda host, path, **_: json.dumps({"value": "0.05" if "number" in path else "Turn off"})
        self.assertEqual(self.move(left, "esphome", arrived, kinds.SONOFF_S60), (
            {"inching": "not all carried"}, ["Inching not carried across: relay 1's 0.05 s."]))
        self.assertEqual(arrived.given(), [])

    def test_between_openbeken_and_esphome_none_where_the_one_it_leaves_has_none(self):
        # Each keeps its own while the device is on the other.
        three, s61 = inching.openbeken_text(Inching(3000, True)), kinds.SONOFF_S61
        for had, given, said in ((three, 3.0, ["Inching carried across: relay 1 comes on 3 s after it goes off."]), ("", 0.0, [])):
            left, arrived = FakeOpenBeken(had), FakeEsphome((1,))
            arrived.time["Relay inching"] = 9.0
            self.assertEqual(self.move(left, "openbeken", arrived, s61)[1], said)
            self.assertEqual((arrived.time["Relay inching"], left.sent), (given, []))
        for had, text in ((4.5, inching.openbeken_text(Inching(4500))), (0.0, "")):
            left, arrived = FakeEsphome((1,)), FakeOpenBeken(three)
            left.time["Relay inching"] = had
            self.move(left, "esphome", arrived, s61)
            self.assertEqual((arrived.runs, arrived.restarted), (text, 1))

    def test_a_time_openbeken_was_given_by_hand_that_esphome_has_none_for_is_the_longest_not_longer(self):
        for ms, seconds, outcome, said in (
                (2250, 2.2, "carried", "Inching carried across: relay 1 goes off after 2.2 s (2.25 s on OpenBeken)."),
                (90_000_000, 86399.5, "carried", "Inching carried across: relay 1 goes off after 86399.5 s (90000 s on OpenBeken)."),
                (50, 0.0, "not all carried", "Inching not carried across: relay 1's 0.05 s.")):
            arrived = FakeEsphome((1,))
            self.assertEqual(self.move(FakeOpenBeken(inching.openbeken_text(Inching(ms))), "openbeken", arrived, kinds.SONOFF_S61),
                             ({"inching": outcome}, [said]))
            self.assertEqual(arrived.time["Relay inching"], seconds)

    def test_an_openbeken_with_a_startup_command_of_its_owners_does_not_say(self):
        arrived = FakeEsphome((1,))
        self.assertEqual(self.move(FakeOpenBeken(BekenTests.OWN), "openbeken", arrived, kinds.SONOFF_S61),
                         ({"inching": "not read"}, [inching.NOT_SAID.format("OpenBeken")]))
        self.assertEqual(arrived.sent, [])

    def test_only_a_kind_that_keeps_inching_on_a_firmware_this_tool_installs_is_asked(self):
        for kind, running in ((kinds.SONOFF_IFAN02, "tasmota"), (kinds.SONOFF_S60, "sonoff"),
                              (kinds.SONOFF_S60, "installer"), (kinds.SONOFF_S60, "safeboot")):
            device = FakeTasmota()
            self.assertIsNone(self.note(device, running, kind))
            self.assertEqual(device.sent, [])
        self.assertIsNone(self.note(FakeTasmota(), "tasmota", kinds.SONOFF_S60, device_ip=None))
        # A contact that follows its relay has none of its own.
        self.assertEqual(inching.relays(kinds.SONOFF_TH_ELITE), [1])
        for kind, relays in ((kinds.SONOFF_POW_ELITE_20A, 1), (kinds.SONOFF_S20, 1), (kinds.SONOFF_DUALR3, 2),
                             (kinds.SONOFF_DUALR2, 2), (kinds.SONOFF_TX3C, 3), (kinds.SONOFF_4CHR3, 4)):
            self.assertEqual(inching.relays(kind), list(range(1, relays + 1)), kind.key)

    def test_a_tasmota_with_four_relays_says_each(self):
        left = FakeTasmota()
        left.times.update({"PulseTime2": 30, "PulseTime4": 130})
        self.assertEqual(self.note(left, "tasmota", kinds.SONOFF_4CHR3), {"2": [3000, False], "4": [30000, False]})

    def test_what_a_record_holds_that_is_none_of_it_is_not_known(self):
        for kept in ("x", [1], {"1": 3000}, {"1": ["x", False]}, {"one": [3000, False]}, {"1": [3000]}):
            state = SimpleNamespace(input={inching.NOTED: kept}.get)
            self.assertIsNone(inching.noted(SimpleNamespace(state=state)), kept)


if __name__ == "__main__":
    unittest.main()

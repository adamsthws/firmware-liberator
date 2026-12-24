"""Inching set in the eWeLink app given to Tasmota as a device arrives there
from Sonoff's firmware: each relay's own time and way, from each form it is
kept in, seen taken, one Tasmota has no value for as the longest that is not
longer; and one Sonoff's firmware would not keep, Tasmota cannot have, or of a
device not known to come from it, left out and said."""

import json
import struct
import unittest
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import inching, kinds, output, run_record
from tools.autoflash.inching import FORMS, Inching
from tools.espressif import ais_records, flashmap, nvs_image

# The Dual R3's user settings with none ever set, as its 1.6.1 starts them.
NEVER_SET = {"deviceMode": 1, "pulse0State": False, "pulse0Time": 1000, "pulse1State": False, "pulse1Time": 1000}


# The S60's as its 1.2.0 starts them, as the POW Elite's, the POWCT's and the
# TH Elite's do.
S60_NEVER_SET = {"startup0": 2, "pulse0state": False, "pulse0time": 500, "pulse0action": inching.OFF}
OFF_ONLY, EITHER_WAY, AIS = FORMS["off only"], FORMS["either way"], FORMS["ais"]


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
        with mock.patch.object(inching.motor, "read_backup", side_effect=lambda _ctx, read: read(flash)), \
                mock.patch.object(output, "log_only") as logged:
            self.assertEqual(inching.in_backup(None, AIS), {1: Inching(5000, True)})
        self.assertIn(record(2, 5000).hex(), logged.call_args.args[0])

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
    def give(self, device, settings, source="sonoff", kind=kinds.SONOFF_DUALR3, **inputs):
        inputs = {"source": source, **inputs}
        self.ctx = ctx = SimpleNamespace(device=device, state=SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__))
        with mock.patch.object(inching.kinds, "of_run", return_value=kind), \
                mock.patch.object(inching.motor, "read_backup", return_value=settings), \
                mock.patch.object(output, "log_only") as self.logged, mock.patch.object(inching, "TAKES", 0.0), \
                mock.patch.object(inching.time, "sleep"):
            return inching.set_up_tasmota(ctx)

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

    def test_with_none_set_nothing_is_asked_or_said(self):
        device = FakeTasmota()
        self.assertEqual(self.give(device, NEVER_SET), {})
        self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], []))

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
        self.assertEqual(self.give(device, settings), {"inching": "not all carried"})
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
                         {"inching": "not all carried"})
        self.assertEqual(device.sent, [])
        self.assertEqual(inching.left_to_say(self.ctx),
                         ["Inching not carried across: relay 1's setting is not understood, relay 2's setting is not "
                          "understood. Set PulseTime1 and PulseTime2 in Tasmota's console."])

    def test_a_backup_that_cannot_be_read_is_said(self):
        device = FakeTasmota()
        self.assertEqual(self.give(device, None), {"inching": "not read"})
        self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [inching.NOT_READ]))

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

    def test_only_a_device_come_from_sonoffs_firmware_is_given_it(self):
        settings = {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000}
        for source, given in (("sonoff", True), ("esphome", False), ("untemplated", False)):
            with self.subTest(source=source):
                self.assertEqual(bool(self.give(FakeTasmota(), settings, source)), given)
        # From the installer a run left on it, once the device or its record says what it ran.
        self.assertTrue(self.give(FakeTasmota(), settings, "installer", **{run_record.CAME_FROM: "sonoff"}))
        self.assertFalse(self.give(FakeTasmota(), settings, "installer", **{run_record.CAME_FROM: "esphome"}))

    def test_a_run_that_does_not_know_what_the_device_ran_says_what_to_set_and_gives_none(self):
        settings = {**NEVER_SET, "pulse0State": True, "pulse0Time": 30500, "pulse1State": True, "pulse1Time": 700}
        for source in ("installer", "committed"):
            with self.subTest(source=source):
                device = FakeTasmota()
                self.assertEqual(self.give(device, settings, source), {"inching": "not all carried"})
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
                        self.assertEqual((bool(device.times), bool(inching.left_to_say(self.ctx))), (given, given))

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
        device = FakeTasmota()
        settings = {**S60_NEVER_SET, "pulse0state": True, "pulse0action": 1, "pulse1state": True, "pulse1time": 3000,
                    "pulse1action": 2}
        with mock.patch.object(inching, "comes_on", return_value=False):
            self.assertEqual(self.give(device, settings, kind=kinds.SONOFF_S60), {"inching": "not all carried"})
        self.assertEqual((device.times, device.power_on), ({"PulseTime2": 30}, 3))
        self.assertEqual(inching.left_to_say(self.ctx), [
            "Inching carried across: relay 2 goes off after 3 s.",
            "Inching not carried across: relay 1's 0.5 s, to come on after it goes off."])

    def test_a_relay_does_not_come_on_by_itself_where_auto_mode_was_on(self):
        # Its thermostat stops with Sonoff's firmware: a heater would stay on.
        settings = {**S60_NEVER_SET, "pulse0state": True, "pulse0time": 3000, "pulse0action": 1, inching.AUTO_MODE: 1}
        device = FakeTasmota()
        self.assertEqual(self.give(device, settings, kind=kinds.SONOFF_TH_ELITE), {"inching": "not all carried"})
        self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [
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
        device = FakeTasmota()
        self.assertEqual(self.give(device, b"another layout", kind=kinds.SONOFF_BASICR4), {"inching": "not read"})
        self.assertEqual((device.sent, inching.left_to_say(self.ctx)), ([], [inching.NOT_READ]))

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
        with self.assertRaisesRegex(inching.Abort, "safe to do this step again"):
            self.give(FakeTasmota(takes=False), {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000})


if __name__ == "__main__":
    unittest.main()

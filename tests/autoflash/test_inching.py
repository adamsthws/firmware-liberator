"""Inching set in the eWeLink app given to Tasmota as a device arrives there
from Sonoff's firmware: each relay's own time, seen taken, one Tasmota has no
value for as the longest that is not longer; and one Sonoff's firmware would
not keep, or of a device not known to come from it, left out and said."""

import unittest
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import inching, kinds, output, run_record

# The Dual R3's user settings with none ever set, as its 1.6.1 starts them.
NEVER_SET = {"deviceMode": 1, "pulse0State": False, "pulse0Time": 1000, "pulse1State": False, "pulse1Time": 1000}


class FakeTasmota:
    """Tasmota's answers to PulseTime<n>, as 16.0.0 gives them (CmndPulsetime,
    support_command.ino)."""

    def __init__(self, takes=True):
        self.times, self.sent, self.takes = {}, [], takes

    def command(self, text, timeout=None):
        self.sent.append(text)
        if text.startswith("Backlog "):
            for part in text[len("Backlog "):].split("; "):
                self.command(part)
            return {}
        name, _, value = text.partition(" ")
        if value and self.takes:
            self.times[name] = int(value)
        return {name: {"Set": self.times.get(name, 0), "Remaining": 0}}

    def given(self):
        """The commands that set something."""
        return [text for text in self.sent if " " in text]


class SonoffInchingTests(unittest.TestCase):
    def test_none_set_and_one_cleared_are_none(self):
        self.assertEqual(inching.sonoff_inching({"deviceMode": 1}), {})
        self.assertEqual(inching.sonoff_inching(NEVER_SET), {})
        self.assertEqual(inching.sonoff_inching({**NEVER_SET, "pulse0Time": 3000}), {})

    def test_each_relay_has_its_own(self):
        self.assertEqual(inching.sonoff_inching({**NEVER_SET, "pulse0State": True, "pulse0Time": 3000}), {1: 3000})
        self.assertEqual(inching.sonoff_inching({**NEVER_SET, "pulse1State": True}), {2: 1000})
        self.assertEqual(inching.sonoff_inching({"pulse1State": True, "pulse1Time": inching.LONGEST,
                                                 "pulse0State": True, "pulse0Time": inching.SHORTEST}),
                         {1: inching.SHORTEST, 2: inching.LONGEST})

    def test_a_time_sonoffs_firmware_would_not_keep_is_not_understood(self):
        for width in (None, 0, -500, inching.SHORTEST - inching.STEP, inching.SHORTEST + 1, 700, inching.LONGEST + inching.STEP,
                      "3000", 3000.0, True, [3000], {}):
            with self.subTest(width=width):
                self.assertEqual(inching.sonoff_inching({"pulse0State": True, "pulse0Time": width}), {1: None})
        self.assertEqual(inching.sonoff_inching({"pulse0State": True}), {1: None})

    def test_a_state_neither_true_nor_false_is_not_understood(self):
        for state in (1, 0, "on", "off", None, {}):
            with self.subTest(state=state):
                self.assertEqual(inching.sonoff_inching({"pulse0State": state, "pulse0Time": 3000}), {1: None})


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
        for width in range(inching.SHORTEST, inching.LONGEST + 1, inching.STEP):
            value = inching.pulse_time(width)
            if not 0 <= width / 1000 - seconds(value) < 1 or not 0 < value < 65536:
                self.fail(f"{width} ms is PulseTime {value}, {seconds(value)} s")
            self.assertEqual(inching.seconds(value), seconds(value))


class SetUpTests(unittest.TestCase):
    def give(self, device, settings, source="sonoff", kind=kinds.SONOFF_DUALR3, **inputs):
        inputs = {"source": source, **inputs}
        self.ctx = ctx = SimpleNamespace(device=device, state=SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__))
        with mock.patch.object(inching.kinds, "of_run", return_value=kind), \
                mock.patch.object(inching.motor, "backup_settings", return_value=settings), \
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
                "Inching not carried across: relay 1's time is not understood. Set PulseTime1 in Tasmota's console."]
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
                         ["Inching not carried across: relay 1's time is not understood, relay 2's time is not "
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
                    [], ["Inching not carried across: relay 1's 30.5 s, relay 2's time is not understood. "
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

    def test_no_other_kind_is_given_any(self):
        for kind in kinds.EVERY:
            if not kind.inching:
                self.assertEqual(self.give(FakeTasmota(), {"pulse0State": True, "pulse0Time": 3000}, kind=kind), {})

    def test_one_that_does_not_take_it_stops_the_step_safe_to_do_again(self):
        with self.assertRaisesRegex(inching.Abort, "safe to do this step again"):
            self.give(FakeTasmota(takes=False), {**NEVER_SET, "pulse0State": True, "pulse0Time": 3000})


if __name__ == "__main__":
    unittest.main()

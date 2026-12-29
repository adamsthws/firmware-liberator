"""The steps OpenBeken's driver works a relay two pins drive in
(tools/beken/openbeken/autoflash_relay.h), compiled on this computer
(tests/repo/two_pin_relay/step_relay.c) and held to Sonoff's, by the judge the
emulator check holds each firmware's pins with (emulator_check.pull_in_problem)."""

from __future__ import annotations

import itertools
import os
import re
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.repo.test_helper_core import FLAGS, build, compiler
from tools.repo import emulator_check

ROOT = Path(__file__).resolve().parents[2]
OPENBEKEN = ROOT / "tools/beken/openbeken"
OFF, PULLED, BOTH, HELD = (0, 0), (1, 0), (1, 1), (0, 1)


class TwoPinRelayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = compiler()
        if cc is None:
            if os.environ.get("GITHUB_ACTIONS"):
                raise AssertionError("no C compiler on a runner, which has one")
            raise unittest.SkipTest("no C compiler here (cc, gcc, clang, or zig's from requirements/dev.txt)")
        work = tempfile.TemporaryDirectory(prefix="two-pin-relay-")
        cls.addClassCleanup(work.cleanup)
        cls.program = Path(work.name) / "step_relay"
        done = build(cc, [*FLAGS, f"-I{OPENBEKEN}", str(ROOT / "tests/repo/two_pin_relay/step_relay.c"),
                          "-o", str(cls.program)], "step_relay")
        if done.returncode:
            raise AssertionError(done.stderr)
        cls.every, cls.least = cls.run_calls([])[0]

    @classmethod
    def run_calls(cls, calls):
        done = subprocess.run([str(cls.program)], input="".join(f"{at} {wanted}\n" for at, wanted in calls), text=True,
                              capture_output=True, timeout=60, check=True)
        return [tuple(map(int, line.split())) for line in done.stdout.splitlines()]

    def pins(self, wanted, times=None):
        """The two pins after each call, the relay `wanted` as each is made, at
        `times` (ms), else one a step."""
        times = times or [at * self.every for at in range(len(wanted))]
        found = self.run_calls(list(zip(times, wanted)))[1:]
        self.assertEqual(len(found), len(wanted))
        return found

    def judged(self, wanted, pins, times=None):
        """The emulator check's judge on what the pins did: looked at every
        4 ms, each call's levels lasting until the next."""
        times = times or [at * self.every for at in range(len(wanted))]
        looks, call = [], 0
        for at in range(0, times[-1] + 1, 4):
            while call + 1 < len(times) and times[call + 1] <= at:
                call += 1
            looks.append((at / 1000, pins[call][0] << 26 | pins[call][1] << 24))
        return emulator_check.pull_in_problem(looks, 26, 24, (0, len(wanted)), pins[-1] == HELD)

    def test_its_steps_are_sonoffs(self):
        self.assertEqual(self.every, 30)
        self.assertEqual(self.pins([0, 1, 1, 1, 1, 1, 0, 0]), [OFF, PULLED, BOTH, HELD, HELD, HELD, OFF, OFF])

    def test_a_pull_in_is_finished_whatever_is_asked_meanwhile(self):
        self.assertEqual(self.pins([1, 0, 0, 0, 0]), [PULLED, BOTH, HELD, OFF, OFF])
        self.assertEqual(self.pins([1, 1, 0, 0, 0]), [PULLED, BOTH, HELD, OFF, OFF])
        self.assertEqual(self.pins([1, 0, 1, 1, 1]), [PULLED, BOTH, HELD, HELD, HELD])
        self.assertEqual(self.pins([1, 0, 0, 1, 1]), [PULLED, BOTH, HELD, HELD, HELD])
        self.assertEqual(self.pins([1, 0, 0, 0, 1, 1, 1]), [PULLED, BOTH, HELD, OFF, PULLED, BOTH, HELD])

    def test_whatever_is_asked_the_pull_in_pin_is_on_for_two_calls_and_the_judge_passes_it(self):
        for wanted in itertools.product((0, 1), repeat=6):
            wanted = (0, *wanted, wanted[-1], wanted[-1], wanted[-1], wanted[-1])
            pins = self.pins(wanted)
            with self.subTest(wanted):
                on = [len(list(run)) for pulled, run in itertools.groupby(pull_in for pull_in, _ in pins) if pulled]
                self.assertEqual(set(on) - {2}, set())
                self.assertEqual(pins[-1], HELD if wanted[-1] else OFF)
                self.assertIsNone(self.judged(wanted, pins))

    def test_calls_come_late_or_all_together_leave_no_step_out_nor_short(self):
        # The timer held up, for a flash write say, then called for each time it missed.
        steps = self.pins([1] * 7, [1000, 1100, 1100, 1101, 1101, 1130, 1160])
        self.assertEqual(steps, [PULLED, BOTH, BOTH, BOTH, BOTH, HELD, HELD])
        # A call some of a tick early is a step all the same.
        self.assertEqual(self.pins([1] * 3, [1000, 1028, 1056]), [PULLED, BOTH, HELD])
        self.assertLess(self.least, self.every)
        self.assertGreaterEqual(2 * self.least / 1000, emulator_check.PULL_IN_LEAST)

    def test_the_time_going_round_ends_no_pull_in_late(self):
        end = 1 << 32
        self.assertEqual(self.pins([1] * 3, [end - 10, 20, 50]), [PULLED, BOTH, HELD])

    def test_the_driver_puts_both_pins_as_it_says_at_every_call(self):
        # What the compiler here cannot see: OpenBeken's side of it.
        driver = (OPENBEKEN / "drv_autoflash.c").read_text(encoding="utf-8")
        call = re.search(r"static void autoflash_work_relay\(void \*arg\) \{\n(.*?)\n\}", driver, re.S).group(1)
        self.assertNotIn("return", call)
        self.assertIn("!bSafeMode && CHANNEL_Get(device->relay_channel) > 0", call)
        self.assertTrue(call.endswith("\tautoflash_keep_pins();\n"
                                      "\tautoflash_put_pin(device->two_pin_relay->pull_in, put.pull_in);\n"
                                      "\tautoflash_put_pin(device->two_pin_relay->hold, put.hold);"))
        keep = driver[driver.index("static void autoflash_keep_pins(void) {"):driver.index("static void autoflash_put_pin(")]
        self.assertIn("{device->two_pin_relay->pull_in, device->two_pin_relay->hold}", keep)
        self.assertIn("PIN_SetPinRoleForPinIndex(pins[i], IOR_None);", keep)
        self.assertIn("CHANNEL_SetType(device->relay_channel, ChType_Toggle);", keep)
        start = driver[driver.index("static void autoflash_start_relay(void) {"):]
        self.assertLess(start.index("autoflash_keep_pins();"),
                        start.index("rtos_init_timer(&timer, AUTOFLASH_RELAY_STEP_MS, autoflash_work_relay, NULL)"))


if __name__ == "__main__":
    unittest.main()

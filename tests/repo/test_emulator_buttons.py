"""emulator_buttons.py: the buttons file both emulators' boards follow."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.repo import emulator_buttons as buttons


class FileTests(unittest.TestCase):
    def test_a_pin_a_line_and_nothing_else(self):
        self.assertEqual(buttons.pins_of("9\n32\n\n33 x\n-1\n"), frozenset({9, 32, 33}))
        self.assertEqual(buttons.text_of({33, 9, 32}), "9\n32\n33\n")
        self.assertEqual(buttons.text_of(()), "")


class Kept:
    """A buttons file, as a check's read and write reach it, with each write kept."""
    def __init__(self, text=""):
        self.text, self.writes = text, []

    def read(self):
        return self.text

    def write(self, text):
        self.text = text
        self.writes.append(text)


class ButtonsTests(unittest.TestCase):
    def setUp(self):
        self.file = Kept("32\n")
        self.buttons = buttons.Buttons(self.file.read, self.file.write)

    def test_held_until_let_go_and_the_others_kept(self):
        self.buttons.hold(9)
        self.assertEqual(self.buttons.held(), {9, 32})
        self.buttons.release(32)
        self.assertEqual(self.file.text, "9\n")

    def test_a_press_is_held_long_enough_for_the_board_to_see_it(self):
        with mock.patch.object(buttons.time, "sleep") as slept:
            self.buttons.press(9, seconds=0.01)
        self.assertEqual(self.file.writes, ["9\n32\n", "32\n"])
        self.assertGreater(slept.call_args.args[0], buttons.POLL)

    def test_pressed_twice_let_go_between_as_long_as_held(self):
        with mock.patch.object(buttons.time, "sleep") as slept:
            self.buttons.press(9, seconds=0.2, times=2)
        self.assertEqual(self.file.writes, ["9\n32\n", "32\n"] * 2)
        self.assertEqual([call.args[0] for call in slept.call_args_list], [0.2] * 3)

    def test_a_press_made_where_the_file_is_is_made_there_whole(self):
        there = []
        elsewhere = buttons.Buttons(self.file.read, self.file.write, lambda *press: there.append(press))
        with mock.patch.object(buttons.time, "sleep") as slept:
            elsewhere.press(9, seconds=0.3)
            elsewhere.press(9, seconds=0.01, times=2)
        self.assertEqual(there, [(9, 0.3, 1), (9, 2 * buttons.POLL, 2)])
        self.assertEqual(self.file.writes, [])
        slept.assert_not_called()

    def test_a_press_as_the_firmware_sees_it_is_a_short_one_on_every_esphome(self):
        # Held 0.4 s, and seen up to 0.1 s longer, a press was always the POW
        # Elite ESPHome's long press. SHORT_HELD was measured against its
        # 350 ms click: a config with a shorter one needs measuring again.
        import re
        root = Path(__file__).resolve().parents[2]
        clicks = {}
        for config in sorted(root.glob("devices/*/esphome*.yaml")):
            text = config.read_text(encoding="utf-8")
            for click in re.finditer(r"on_click:\n\s+(?:#.*\n\s+)*- max_length: (\d+)ms", text):
                clicks[config.parent.name] = int(click.group(1))
        self.assertIn("sonoff-pow-elite", clicks)
        for device, longest in clicks.items():
            self.assertGreaterEqual(longest, 350, device)
        self.assertLessEqual(max(buttons.PRESS, 2 * buttons.POLL) + buttons.POLL, buttons.SHORT_HELD)

class FollowerTests(unittest.TestCase):
    def test_each_change_once_and_no_look_before_its_time(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / buttons.FILE
            follower = buttons.Follower(path)
            self.assertEqual(follower.changes(0.0), (frozenset(), frozenset()))
            path.write_text("9\n", encoding="utf-8")
            self.assertEqual(follower.changes(buttons.POLL / 2), (frozenset(), frozenset()))
            self.assertEqual(follower.changes(1.0), ({9}, frozenset()))
            self.assertEqual(follower.changes(2.0), (frozenset(), frozenset()))
            path.write_text("32\n", encoding="utf-8")
            self.assertEqual(follower.changes(3.0), ({32}, {9}))
            path.unlink()
            self.assertEqual(follower.changes(4.0), (frozenset(), {32}))

    def test_a_board_holds_each_pressed_then_releases_each_let_go(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / buttons.FILE
            follower, done = buttons.Follower(path), []
            follower.held = frozenset({4, 2})
            path.write_text("33\n9\n", encoding="utf-8")
            follower.follow(1.0, lambda pin: done.append(("hold", pin)), lambda pin: done.append(("release", pin)))
        self.assertEqual(done, [("hold", 9), ("hold", 33), ("release", 2), ("release", 4)])


if __name__ == "__main__":
    unittest.main()

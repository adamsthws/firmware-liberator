import unittest

from tools.checks import waits


class Clock:
    """Time that passes only as it is paused."""

    def __init__(self):
        self.now, self.paused = 0.0, []

    def pause(self, seconds):
        self.paused.append(seconds)
        self.now += seconds

    def __call__(self):
        return self.now


class WaitUntilTests(unittest.TestCase):
    def wait(self, answers, within, every, **more):
        clock, asked = Clock(), []

        def probe(waited):
            asked.append(waited)
            return answers(clock.now)
        found = waits.wait_until(probe, within, every, clock=clock, pause=clock.pause, **more)
        return found, asked, clock

    def test_the_first_answer_ends_it(self):
        found, asked, clock = self.wait(lambda now: "back" if now >= 10 else None, 60, 5)
        self.assertEqual((found, asked), ("back", [0, 5, 10]))

    def test_a_device_that_never_answers_is_waited_for_within_its_budget(self):
        found, asked, clock = self.wait(lambda now: None, 12, 5)
        self.assertEqual((found, asked, clock.now), (None, [0, 5, 10, 15], 15))

    def test_a_wait_of_nothing_asks_once(self):
        found, asked, clock = self.wait(lambda now: None, 0, 3)
        self.assertEqual((found, asked, clock.paused), (None, [0], []))

    def test_an_answer_of_false_is_an_answer(self):
        # A relay's state, off.
        self.assertIs(self.wait(lambda now: False, 60, 5)[0], False)

    def test_a_first_pause_comes_before_the_first_ask(self):
        found, asked, clock = self.wait(lambda now: now or None, 60, 5, first=3)
        self.assertEqual((found, asked, clock.paused), (3, [3], [3]))

    def test_time_passes_by_the_clock_given(self):
        # A probe that takes its own time (an identify of 18 s) counts against the budget.
        clock = Clock()

        def probe(waited):
            clock.now += 18
            return None
        self.assertIsNone(waits.wait_until(probe, 30, 10, clock=clock, pause=clock.pause))
        self.assertEqual(clock.paused, [10])


if __name__ == "__main__":
    unittest.main()

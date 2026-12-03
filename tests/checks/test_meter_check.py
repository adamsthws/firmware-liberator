import unittest
from unittest import mock

from tools.checks import meter_check


def settled(readings, on, seen=None):
    """meter_check.settled of `readings`, one per ask, with sleeps not slept:
    the reading, and how many were asked for."""
    asked = []

    def read():
        asked.append(1)
        return readings[min(len(asked), len(readings)) - 1]
    with mock.patch.object(meter_check.time, "sleep"):
        found = meter_check.settled(read, on, [] if seen is None else seen)
    return found, len(asked)


class SettledTests(unittest.TestCase):
    def test_a_meter_that_never_drops_is_not_read_for_ever(self):
        most = 1 + int((meter_check.READING_MOST - meter_check.READING_SETTLE) // meter_check.READING_GAP)
        self.assertEqual(settled([{"Power": 100.0}], on=False), ({"Power": 100.0}, most))

    def test_a_leftover_reading_from_before_the_switch_is_read_again(self):
        # A small leftover reading as the load switches off, then 0 W (3.3 W in the Beken fault suite's emulator).
        self.assertEqual(settled([{"Voltage": 245.3, "Power": 3.3364}, {"Voltage": 245.3, "Power": 0.0}], on=False),
                         ({"Voltage": 245.3, "Power": 0.0}, 2))

    def test_no_reading_is_not_asked_for_again(self):
        self.assertEqual(settled([None], on=True), (None, 1))

    def test_a_reading_lost_part_way_keeps_the_last(self):
        self.assertEqual(settled([{"Power": 100.0}, None, {"Power": 0.0}], on=False), ({"Power": 0.0}, 3))

    def test_a_live_voltage_shows_the_switch_on_once_a_dead_one_has_been_seen(self):
        seen = []
        self.assertEqual(settled([{"Voltage": 0.0, "Power": 0.0}], on=False, seen=seen)[1], 1)
        self.assertEqual(settled([{"Voltage": 230.0, "Power": 0.0}], on=True, seen=seen)[1], 1)

    def test_a_dead_voltage_after_a_switch_on_is_read_until_it_rises(self):
        found = settled([{"Voltage": 0.0, "Power": 0.0}, {"Voltage": 230.0, "Power": 0.0}], on=True)
        self.assertEqual(found, ({"Voltage": 230.0, "Power": 0.0}, 2))

    def test_the_bound_is_kept_whatever_the_count(self):
        clock = {"now": 0.0}

        def read():
            clock["now"] += meter_check.READING_MOST   # one slow ask
            return {"Power": 100.0}
        with mock.patch.multiple(meter_check.time, sleep=lambda seconds: None, monotonic=lambda: clock["now"]):
            meter_check.settled(read, False, [])
        self.assertEqual(clock["now"], meter_check.READING_MOST)

    def test_the_verdict_needs_both_ends_of_one_quantity(self):
        self.assertTrue(meter_check.shows_switch({"Voltage": 230, "Power": 0}, {"Voltage": 0, "Power": 0}))
        self.assertFalse(meter_check.shows_switch({"Voltage": 230, "Power": 0}, {"Voltage": 230, "Power": 0}))
        self.assertFalse(meter_check.shows_switch({"Voltage": 230}, {"Power": 0}))


if __name__ == "__main__":
    unittest.main()

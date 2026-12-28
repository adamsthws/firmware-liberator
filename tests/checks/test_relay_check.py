import unittest
from unittest import mock

from tools.checks import meter_check, relay_check


class Device:
    """A relay with a meter on the switched side: 230 V on, 0 V off. `confirms`,
    whether each switch is confirmed, in turn."""

    def __init__(self, on=False, confirms=None):
        self.on, self.confirms, self.switched, self.read = on, list(confirms or []), [], 0

    def switch(self, on):
        self.switched.append(on)
        if self.confirms and not self.confirms.pop(0):
            return False
        self.on = on
        return True

    def reading(self):
        self.read += 1
        return {"Voltage": 230.0 if self.on else 0.0, "Power": 0.0}

    def access(self, **more):
        return relay_check.RelayAccess(switch=self.switch, state=lambda: self.on, read=self.reading,
                                       say=lambda line: None, **more)


def checked(device, was_on=None, **more):
    with mock.patch.object(meter_check.time, "sleep"):
        return relay_check.check_switches(device.access(**more), device.on if was_on is None else was_on)


class CheckSwitchesTests(unittest.TestCase):
    def test_off_is_switched_on_and_back_each_reading_put_where_it_belongs(self):
        for was_on in (False, True):
            with self.subTest(was_on=was_on):
                device = Device(on=was_on)
                found = checked(device)
                self.assertEqual(found, relay_check.RelayCheck(True, True, {"Voltage": 230.0, "Power": 0.0},
                                                               {"Voltage": 0.0, "Power": 0.0}))
                self.assertEqual(device.switched, [not was_on, was_on])
                self.assertIs(device.on, was_on)

    def test_a_switch_not_confirmed_is_not_read(self):
        # Its relay is in no state known: a reading would be put down as the other's.
        device = Device(confirms=[False, True])
        self.assertEqual(checked(device), relay_check.RelayCheck(False, True, None, {"Voltage": 0.0, "Power": 0.0}))
        self.assertEqual(device.read, 1)

    def test_a_device_with_no_meter_is_not_read(self):
        device = Device()
        access = device.access()
        access.read = None
        with mock.patch.object(meter_check.time, "sleep") as slept:
            self.assertEqual(relay_check.check_switches(access, False), relay_check.RelayCheck(True, True))
        slept.assert_not_called()

    def test_a_switch_back_not_confirmed_is_put_back_its_firmwares_way_and_read(self):
        # Seen in the emulator: the POW Elite went as it sent its reading, relay
        # on, and the switch off it took once back was never read.
        device, put = Device(confirms=[True, False]), []

        def put_back(on):
            put.append(on)
            device.on = on
            return True
        self.assertEqual(checked(device, put_back=put_back),
                         relay_check.RelayCheck(True, True, {"Voltage": 230.0, "Power": 0.0},
                                                {"Voltage": 0.0, "Power": 0.0}))
        self.assertEqual((put, device.on), ([False], False))

    def test_a_relay_that_could_not_be_put_back_is_not_read(self):
        device = Device(confirms=[True, False])
        self.assertEqual(checked(device, put_back=lambda on: False),
                         relay_check.RelayCheck(True, False, {"Voltage": 230.0, "Power": 0.0}, None))

    def test_whatever_ends_the_check_after_the_first_switch_the_relay_is_put_back(self):
        device, put = Device(), []

        def read():
            raise RuntimeError("gone for good")
        access = device.access(put_back=lambda on: put.append(on) or True)
        access.read = read
        with mock.patch.object(meter_check.time, "sleep"), self.assertRaises(RuntimeError):
            relay_check.check_switches(access, False)
        self.assertEqual(put, [False])

    def test_once_waited_for_a_reading_counts_only_with_the_relay_as_switched(self):
        # Gone as its meter is read after the switch on, back in its power-on state, off.
        device, said = Device(), []
        waited = relay_check.Waited()

        def read():
            if device.read == 0:
                waited.mark()
                device.on = False
            return device.reading()
        access = device.access(waited=waited)
        access.read, access.say = read, said.append
        with mock.patch.object(meter_check.time, "sleep"):
            found = relay_check.check_switches(access, False)
        self.assertIsNone(found.on)
        self.assertEqual(said, [meter_check.SWITCH_UNDONE.format(state="off", asked="on")])

    def test_a_state_lost_once_waited_for_is_none_and_the_switches_kept(self):
        device, said = Device(), []
        waited = relay_check.Waited()
        waited.mark()

        def state():
            raise OSError("timed out")
        access = device.access(waited=waited, lost=(OSError,))
        access.state, access.say = state, said.append
        with mock.patch.object(meter_check.time, "sleep"):
            found = relay_check.check_switches(access, False)
        self.assertEqual(found[:3], (True, True, None))
        self.assertEqual(said, [meter_check.SWITCH_UNDONE.format(state="in no state it gave", asked="on")])

    def test_a_reading_that_raises_a_device_not_answering_is_a_reading_lost(self):
        device = Device()
        access = device.access(lost=(OSError,))
        access.read = mock.Mock(side_effect=OSError("timed out"))
        with mock.patch.object(meter_check.time, "sleep"):
            self.assertEqual(relay_check.check_switches(access, False), relay_check.RelayCheck(True, True))


if __name__ == "__main__":
    unittest.main()

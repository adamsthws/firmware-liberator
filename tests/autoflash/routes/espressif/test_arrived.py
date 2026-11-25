"""The device on ESPHome once a route has written it (I2): routes/espressif/arrived.py."""
import time
import unittest
from unittest import mock

from tests.autoflash.routes.espressif.test_espressif import RouteTestCase
from tools.autoflash import errors, esphome, esphome_ota, join, output, prompts
from tools.autoflash.routes.espressif import arrived, mover
from tools.autoflash.state import DONE


class MotorTests(RouteTestCase):
    """A Dual R3 that drives a motor seen running ESPHome's build for it."""

    def check(self, drives, cover):
        ctx = self.ctx(firmware="esphome", device_kind="sonoff-dualr3")
        self.given = {}
        with mock.patch.object(esphome, "set_number", side_effect=lambda h, n, v: self.given.__setitem__(n, v)), \
                mock.patch.object(esphome, "set_switch", side_effect=lambda h, n, v: self.given.__setitem__(n, v)), \
                mock.patch.object(esphome, "set_select", side_effect=lambda h, n, v: self.given.__setitem__(n, v)), \
                mock.patch.object(esphome, "entity", side_effect=lambda h, d, n: (
                    f"{self.given[n]:.1f}" if d == "number" and n in self.given else self.given.get(n))), \
                mock.patch.object(esphome, "is_esphome", return_value=True), \
                mock.patch.object(arrived, "calibrate_esphome_meter", return_value={}), \
                mock.patch.object(arrived.motor, "drives", return_value=drives), \
                mock.patch.object(arrived.motor, "backup_settings", return_value={}), \
                mock.patch.object(esphome, "cover", return_value={"state": "OPEN"} if cover else None), \
                mock.patch.object(output, "tell") as told:
            return arrived.step_esphome_check(ctx), told

    def test_esphome_seen_driving_the_motor_tells_the_person_its_travel_times(self):
        result, told = self.check(True, cover=True)
        self.assertEqual(result["motor"], "set up")
        self.assertIn(arrived.motor.ESPHOME_TRAVEL, told.call_args_list[-1].args[0])
        # Nothing known of the motor: the short default each way, the right way
        # round, its wall switches Sonoff's push-buttons.
        default = arrived.motor.DEFAULT_TRAVEL
        self.assertEqual(self.given, {"Open duration": default, "Close duration": default, "Reverse direction": False,
                                      "Wall switches": "Push-buttons", "Swap wall switches": False})

    def test_esphome_not_the_motors_build_stops_the_run(self):
        with self.assertRaisesRegex(errors.Abort, "did not take ESPHome's build for its motor"):
            self.check(True, cover=False)

    def test_relay_mode_says_nothing_of_a_motor(self):
        result, told = self.check(False, cover=False)
        self.assertNotIn("motor", result)
        told.assert_not_called()


class CheckStepTests(RouteTestCase):
    def test_it_recognises_esphome_itself(self):
        with mock.patch.object(esphome, "is_esphome", return_value=True):
            self.assertIn("seconds", arrived.step_esphome_check(self.ctx(firmware="esphome")))

    def test_esphome_answering_is_given_the_devices_factory_calibration(self):
        with mock.patch.object(esphome, "is_esphome", return_value=True), \
                mock.patch.object(arrived, "calibrate_esphome_meter", return_value={"calibration": "from backup"}):
            result = arrived.step_esphome_check(self.ctx(firmware="esphome"))
        self.assertEqual(result["meter"], {"calibration": "from backup"})

    def test_waiting_in_vain_points_at_the_wifi(self):
        with mock.patch.object(esphome, "is_esphome", return_value=False), \
                mock.patch.object(time, "sleep"), mock.patch.object(prompts, "UNATTENDED", True):
            with self.assertRaisesRegex(errors.Abort, "esphome-xxxxxx"):
                arrived.step_esphome_check(self.ctx(firmware="esphome"), wait=0.05)

    def test_not_back_the_person_is_asked_to_switch_it_off_and_on_and_it_is_counted(self):
        # As the Beken route's K2 asks (arrival.until_back).
        ctx = self.ctx(firmware="esphome")
        with mock.patch.object(esphome, "is_esphome", side_effect=lambda *a, **k: ctx.state.input("power_cycles")
                               is not None), \
                mock.patch.object(time, "sleep"), mock.patch.object(arrived, "calibrate_esphome_meter", return_value={}), \
                mock.patch.object(prompts, "section"), mock.patch.object(prompts, "ask_choice", return_value=0) as asked:
            self.assertIn("seconds", arrived.step_esphome_check(ctx, wait=0.05))
        asked.assert_called_once()
        self.assertEqual(ctx.state.input("power_cycles"), {"by hand": 1})

    def test_on_its_own_network_it_is_set_up_through_that(self):
        with mock.patch.object(esphome, "is_esphome", return_value=False), \
                mock.patch.object(time, "sleep"), \
                mock.patch.object(join, "set_up_through_own_network", return_value=("Home", "pw")) as own:
            result = arrived.step_esphome_check(self.ctx(firmware="esphome"), wait=0.05)
        self.assertEqual(result["set_up_through"], "its own network")
        self.assertEqual(own.call_args.args[1], "ESPHome")

    def test_back_on_your_wifi_by_itself_it_carries_on(self):
        with mock.patch.object(esphome, "is_esphome", return_value=False), \
                mock.patch.object(time, "sleep"), mock.patch.object(arrived, "calibrate_esphome_meter", return_value={}), \
                mock.patch.object(join, "set_up_through_own_network", side_effect=join.BackByItself):
            result = arrived.step_esphome_check(self.ctx(firmware="esphome"), wait=0.05)
        self.assertNotIn("set_up_through", result)

    def test_joined_already_it_stops_waiting_on_the_home_wifi(self):
        with mock.patch.object(esphome, "is_esphome", return_value=False), \
                mock.patch.object(join, "on_a_device_network", return_value=True), \
                mock.patch.object(time, "sleep") as slept, \
                mock.patch.object(join, "set_up_through_own_network", return_value=("Home", "pw")):
            arrived.step_esphome_check(self.ctx(firmware="esphome"), wait=600)
        slept.assert_not_called()  # straight on, not three minutes first


class ConfirmedOnlyAfterAMinuteTests(RouteTestCase):
    """ESPHome sent to the mover is confirmed only after a minute running."""

    def check(self, source, answers, probes=()):
        ctx = self.ctx(source=source, firmware="esphome")
        ctx.state.mark("M1", DONE)
        self.clock = 1000.0   # not from 0: times are measured from the start
        self.answered_at = []

        def tick():
            self.clock += 3
            return self.clock

        def asked(host):
            answer = next(answers)
            if answer:
                self.answered_at.append(self.clock)
            return answer
        answers = iter(answers)
        with mock.patch.object(time, "monotonic", side_effect=tick), \
                mock.patch.object(time, "sleep"), \
                mock.patch.object(esphome, "is_esphome", side_effect=asked), \
                mock.patch.object(esphome_ota, "probe", side_effect=list(probes) or None), \
                mock.patch.object(mover, "step_esphome_from_mover",
                                  side_effect=lambda ctx: self.answered_at.clear()) as self.resent:
            return arrived.step_esphome_check(ctx), self.resent

    def test_from_tasmota_it_is_only_done_once_esphome_has_confirmed_itself(self):
        result, _ = self.check("tasmota", [True] * 40)
        self.assertEqual(result["resent"], 0)
        # Asked again until 70 s after it first answered.
        self.assertGreaterEqual(self.answered_at[-1] - self.answered_at[0], arrived.ESPHOME_CONFIRMS_AFTER)
        self.assertLess(result["seconds"], 10)   # from the start of the wait to its first answer

    def test_the_minute_starts_again_once_it_has_been_sent_again(self):
        result, resent = self.check("tasmota", [True] * 5 + [False] + [True] * 40, probes=[object()])
        resent.assert_called_once()
        self.assertGreaterEqual(self.answered_at[-1] - self.answered_at[0], arrived.ESPHOME_CONFIRMS_AFTER)

    def test_one_that_keeps_going_back_to_the_mover_is_sent_esphome_twice_then_stops(self):
        with self.assertRaisesRegex(errors.Abort, "keeps going back to the startup firmware"):
            self.check("tasmota", [False] * 10, probes=[object()] * 10)
        self.assertEqual(self.resent.call_count, 2)

    def test_from_tasmota_esphome_has_its_minute_on_top_of_the_wait(self):
        # First answering late in the wait, it still has the minute to confirm itself.
        late = int(150 / 6)   # two clock reads a step: 6 s
        result, _ = self.check("tasmota", [False] * late + [True] * 60, probes=[None] * late)
        self.assertGreaterEqual(result["seconds"], 140)

    def test_esphome_sent_again_late_in_the_wait_has_the_whole_wait_again(self):
        late = 35   # 210 s in, two clock reads a step
        result, resent = self.check("tasmota", [False] * (late + 11) + [True] * 40,
                                    probes=[None] * late + [object()] + [None] * 10)
        resent.assert_called_once()
        self.assertEqual(result["resent"], 1)

    def test_its_own_network_up_ends_the_wait_without_the_rest_of_it(self):
        ctx = self.ctx(source="tasmota", firmware="esphome")
        self.clock = 1000.0

        def tick():
            self.clock += 3
            return self.clock
        scans = iter([None, "esphome-abcdef"])
        with mock.patch.object(time, "monotonic", side_effect=tick), mock.patch.object(time, "sleep"), \
                mock.patch.object(esphome, "is_esphome", return_value=False), \
                mock.patch.object(esphome_ota, "probe", return_value=None), \
                mock.patch.object(join.prompts, "find_ssid", side_effect=lambda *a, **k: next(scans)), \
                mock.patch.object(join, "set_up_through_own_network", return_value=("Home-2G", "pw")) as own:
            result = arrived.step_esphome_check(ctx)
        own.assert_called_once()
        self.assertEqual(result["set_up_through"], "its own network")
        self.assertLess(result["seconds"], 2 * join.OWN_NETWORK_LOOK_EVERY + 20, "not the three minutes")

    def test_the_device_is_followed_to_a_new_address(self):
        ctx = self.ctx(source="tasmota", firmware="esphome")

        def moved():
            ctx.state.set_input("device_ip", "192.0.2.51")
            return "192.0.2.51"
        ctx.finder = mock.Mock(poll=mock.Mock(side_effect=moved))
        with mock.patch.object(esphome, "is_esphome", side_effect=lambda host: host == "192.0.2.51"), \
                mock.patch.object(time, "sleep"), mock.patch.object(join, "set_up_through_own_network") as own:
            arrived.step_esphome_check(ctx)
        own.assert_not_called()

    def test_back_on_the_mover_it_is_sent_esphome_again(self):
        result, resent = self.check("tasmota", [False] + [True] * 40, probes=[object()])
        resent.assert_called_once()
        self.assertEqual(result["resent"], 1)

    def test_from_tasmota_by_way_of_the_hub_nothing_is_waited_for(self):
        # Written there (I1), with the boot selection cleared: not an update.
        with mock.patch.object(esphome, "is_esphome", return_value=True) as asked:
            arrived.step_esphome_check(self.ctx(source="tasmota", firmware="esphome"))
        self.assertEqual(asked.call_count, 1)

    def test_from_stock_nothing_is_waited_for(self):
        with mock.patch.object(esphome, "is_esphome", return_value=True) as asked:
            ctx = self.ctx(firmware="esphome")
            arrived.step_esphome_check(ctx)
        self.assertEqual(asked.call_count, 1)


if __name__ == "__main__":
    unittest.main()

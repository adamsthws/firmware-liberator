import json
import unittest
from unittest import mock

from tests.ewelink.test_get_device_key import taking_turns
from tools.checks import meter_check
from tools.ewelink import get_device_key, relay


class Device:
    """The cloud's socket as the app sees it, with a device behind it that
    reports each switch it is sent - or, `obeys` False, none. As against the
    real cloud, a uiActive on the socket is eWeLink's to answer, and reaches
    no device; set over the API (set_params) it does, and a device with a
    `meter` sends its readings on the socket, or one with a `report` that."""

    def __init__(self, obeys=True, error=0, reports=False, knows_readings=True, meter=False, report=None):
        self.sent, self.obeys, self.error, self.on, self.reports = [], obeys, error, False, reports
        self.knows_readings, self.meter, self.pending, self.set_over_api = knows_readings, meter, [], []
        self.report, self.pending_after_asked = report, []

    def set_params(self, params):
        """Params set over the API: eWeLink's answer, the device's error."""
        self.set_over_api.append(params)
        self.pending += self.pending_after_asked
        if self.error:
            return self.error
        if self.obeys and self.knows_readings and self.meter and "uiActive" in params:
            # An S60's, a 100 W load on 230 V.
            self.pending.append({"userAgent": "device", "action": "update", "deviceid": "1000abcdef",
                                 "params": {"voltage": 23008 if self.on else 0, "current": 43 if self.on else 0,
                                            "power": 9999 if self.on else 0}})
        elif self.obeys and self.report:
            self.pending.append({"userAgent": "device", "action": "update", "deviceid": "1000abcdef",
                                 "d_seq": 3712, "seq": 46, "params": self.report})
        return 0

    def send_json(self, value):
        self.sent.append(value)
        if value.get("action") == "userOnline":
            self.pending.append({"error": 0})
        elif self.error:
            self.pending.append({"error": self.error, "sequence": value["sequence"]})
        elif "uiActive" in value["params"]:   # eWeLink's own answer
            self.pending.append({"error": 0, "deviceid": "1000abcdef", "sequence": value["sequence"]})
        elif not self.obeys:
            pass
        elif "sledOnline" in value["params"]:
            self.pending.append({"error": 0, "deviceid": "1000abcdef", "sequence": value["sequence"]})
        else:
            self.on = value["params"]["switches"][0]["switch"] == "on"
            if self.reports:   # its new state, as some devices say it
                self.pending.append({"action": "update", "deviceid": "1000abcdef",
                                     "params": {"switches": [{"outlet": 0, "switch": "on" if self.on else "off"}]}})
            else:   # the S61's answer
                self.pending.append({"error": 0, "deviceid": "1000abcdef", "sequence": value["sequence"]})

    def receive_json(self, timeout=None):
        if not self.pending:
            raise relay.socket.timeout
        return self.pending.pop(0)

    def close(self):
        pass


RECORD = {"deviceid": "1000abcdef", "apikey": "made-up", "devicekey": "made-up", "online": True,
          "params": {"switches": [{"outlet": 0, "switch": "off"}]}}


def cloud_api(behind):
    """eWeLink's API for relay.api_json: the socket's server, and params set
    (set_params) of the device behind the last socket opened of `behind`."""
    def api_json(url, body=None, headers=None):
        if url.endswith("/v2/device/thing/status"):
            request = json.loads(body)
            assert request["id"] == "1000abcdef" and headers["Authorization"].startswith("Bearer ")
            open_now = [one for one in behind if one.sent] or behind
            return {"error": open_now[-1].set_params(request["params"])}
        return {"domain": "192.0.2.1", "port": 443}
    return api_json


def asked_of(device, record=RECORD, ask=relay.check_relay, sockets=None, clock=None, **more):
    """`ask` asked of `device`, or of `sockets` one connection at a time; on
    `clock`'s time where given (Clock), else with the meter read at once."""
    if ask is relay.check_relay:
        more.setdefault("say", lambda *a: None)
    connect = {"side_effect": sockets} if sockets else {"return_value": device}
    account = relay.Account(lambda: ("eu", {"at": "t", "user": {"apikey": "a"}}))
    timing = (mock.patch.multiple(relay.time, sleep=clock.sleep, monotonic=clock.monotonic) if clock
              else mock.patch.object(meter_check, "READING_SETTLE", 0))
    with mock.patch.object(relay, "get_devices", return_value=[record]), timing, \
            mock.patch.object(relay, "api_json", cloud_api(sockets or [device])), \
            mock.patch.object(relay.WebSocket, "connect", **connect):
        return ask(account=account, device_id="1000abcdef", **more)


class RelayTests(unittest.TestCase):
    def check(self, *args, **more):
        return asked_of(*args, **more)

    def test_a_device_that_answers_is_there_and_nothing_on_it_changes(self):
        device = Device(meter=True)
        self.assertIs(self.check(device, ask=relay.answers), True)
        self.assertEqual(device.set_over_api, [{"uiActive": relay.UI_ACTIVE}])
        self.assertEqual([m for m in device.sent if m.get("action") == "update"], [])
        self.assertFalse(device.on)

    def test_ewelinks_own_answer_is_not_the_devices(self):
        # Seen against the real cloud: a uiActive on the app's socket answered
        # by eWeLink itself, error 0 within 25 ms, sent to no device.
        device = Device(meter=True, obeys=False)
        self.assertIs(self.check(device, ask=relay.answers), False)

    def test_whatever_the_device_sends_when_asked_is_its_answer(self):
        # Each as its firmware sent it to the stub, none with a reading or a
        # sledOnline in the record: the TH Elite's 1.3.0, which was held to be
        # absent from eWeLink, and its 1.0.2; a Dual R3 driving a motor; and
        # part of an answer, the rest never coming.
        for params in ({"sensorType": "errorType", "currentTemperature": "unavailable",
                        "currentHumidity": "unavailable", "tempCorrection": 0, "humCorrection": 0},
                       {"ASYNC": 1, "index": 0, "remain": 0, "lastTime": 0, "tempData": "9999", "humData": "9999"},
                       {"motorTurn": 0}, {"rssi": -50}):
            device = Device(report=params)
            self.assertIs(self.check(device, ask=relay.answers), True, params)
            self.assertEqual([m for m in device.sent if m.get("action") == "update"], [], params)

    def test_what_is_not_the_devices_own_update_is_not_its_answer(self):
        # A device that is off, eWeLink still showing it online with the
        # record it last had of it: what others say of it is not its answer.
        own = {"action": "update", "userAgent": "device", "deviceid": "1000abcdef", "params": {"rssi": -50}}
        off = {**RECORD, "params": {**RECORD["params"], "sledOnline": "on", "currentTemperature": "21.5"}}
        for said in ({**own, "userAgent": "app", "params": {"uiActive": relay.UI_ACTIVE}},   # what was asked
                     {**own, "deviceid": "1000abcdee"},   # another of the account's devices
                     {"action": "sysmsg", "deviceid": "1000abcdef", "params": {"online": True}},
                     {"error": 0, "deviceid": "1000abcdef", "params": off["params"]}):   # eWeLink's record of it
            device = Device(obeys=False)
            device.pending_after_asked = [said]
            with mock.patch.object(relay, "READING_WAIT", 0.2), mock.patch.object(relay, "SWITCH_WAIT", 0.2):
                self.assertIs(self.check(device, off, ask=relay.answers), False, said)

    def test_a_device_with_no_meter_is_asked_to_keep_its_leds_setting(self):
        device = Device(knows_readings=False)
        record = {**RECORD, "params": {**RECORD["params"], "sledOnline": "off"}}
        with mock.patch.object(relay, "READING_WAIT", 0.2):
            self.assertIs(self.check(device, record, ask=relay.answers), True)
        self.assertEqual(device.set_over_api, [{"uiActive": relay.UI_ACTIVE}])
        self.assertEqual([m["params"] for m in device.sent if m.get("action") == "update"], [{"sledOnline": "off"}])
        self.assertFalse(device.on)

    def test_a_dualr3_driving_a_motor_says_so(self):
        self.assertTrue(relay.motor_mode({"workMode": 2, "motorTurn": 0}))
        self.assertFalse(relay.motor_mode({"workMode": 1, "switches": [{"outlet": 0, "switch": "off"}]}))
        self.assertFalse(relay.motor_mode({"switch": "on"}))

    def test_with_no_led_setting_reported_nothing_more_is_sent(self):
        device = Device(knows_readings=False)
        with mock.patch.object(relay, "READING_WAIT", 0.2):
            self.assertIs(self.check(device, ask=relay.answers), False)
        self.assertEqual([m for m in device.sent if m.get("action") == "update"], [])

    def test_a_device_refusing_the_question_is_there(self):
        # The DualR3's Sonoff firmware answers uiActive with error 400: its own
        # refusal, which the stub passes on, and only a device there sends.
        device = Device(error=400)
        self.assertIs(self.check(device, ask=relay.answers), True)
        self.assertEqual(device.set_over_api, [{"uiActive": relay.UI_ACTIVE}])

    def test_a_device_online_still_from_before_does_not_answer(self):
        # eWeLink keeps a device that restarted online until its heartbeats are
        # missed: what is sent to it meanwhile goes to no one.
        with mock.patch.object(relay, "READING_WAIT", 0.2):
            self.assertIs(self.check(Device(obeys=False), ask=relay.answers), False)
            self.assertIs(self.check(Device(error=504), ask=relay.answers), False)

    def test_whether_it_answers_is_not_known_without_ewelink(self):
        account = relay.Account(mock.Mock(side_effect=relay.EwelinkError("no route")))
        self.assertIsNone(relay.answers(account=account, device_id="1000abcdef"))

    def test_a_sign_in_eWeLink_ended_is_made_again_once(self):
        # A helper tool signing in to the same account ends the run's sign-in.
        sign_in = mock.Mock(side_effect=[("eu", {"at": "old", "user": {"apikey": "a"}}),
                                         ("eu", {"at": "new", "user": {"apikey": "a"}})])
        account = relay.Account(sign_in)

        def devices(_region, token):
            if token == "old":
                raise relay.SessionEnded("eWeLink ended the sign-in")
            return [RECORD]
        device = Device(meter=True)
        with mock.patch.object(relay, "get_devices", devices), \
                mock.patch.object(relay, "api_json", cloud_api([device])), \
                mock.patch.object(relay.WebSocket, "connect", return_value=device):
            self.assertIs(relay.answers(account=account, device_id="1000abcdef"), True)
            self.assertIs(relay.answers(account=account, device_id="1000abcdef"), True)
        self.assertEqual(sign_in.call_count, 2)

    def test_a_websocket_refusing_the_token_is_a_sign_in_ended(self):
        class Refusing(Device):
            def receive_json(self, timeout=None):
                return {"error": 401}
        with mock.patch.object(relay, "api_json", return_value={"domain": "192.0.2.1", "port": 443}), \
                mock.patch.object(relay.WebSocket, "connect", return_value=Refusing()), \
                self.assertRaises(relay.SessionEnded):
            relay.app_socket("eu", {"at": "old", "user": {"apikey": "a"}})

    def test_the_relay_is_switched_over_and_back(self):
        device = Device()
        self.assertEqual(self.check(device)[:2], (True, True))
        switched = [m["params"] for m in device.sent if "switches" in m.get("params", {})]
        self.assertEqual(switched, [{"switches": [{"switch": "on", "outlet": 0}]},
                                    {"switches": [{"switch": "off", "outlet": 0}]}])
        self.assertFalse(device.on)   # as it was

    def test_a_report_of_the_new_state_confirms_a_switch_too(self):
        self.assertEqual(self.check(Device(reports=True))[:2], (True, True))

    def test_a_query_from_the_device_passed_on_meanwhile_is_not_its_report(self):
        # Seen in the emulator: as Sonoff's firmware came back it asked the cloud
        # for its settings, a query whose params are a list of their names.
        class Asking(Device):
            def receive_json(self, timeout=None):
                if self.sent[-1].get("action") == "update" and not getattr(self, "asked", False):
                    self.asked = True
                    return {"action": "query", "deviceid": "1000abcdef", "params": ["TZ", "timers"]}
                return super().receive_json(timeout)
        self.assertEqual(self.check(Asking(reports=True))[:2], (True, True))

    def test_a_switch_the_device_never_reports_is_not_confirmed(self):
        with mock.patch.object(relay, "SWITCH_WAIT", 0.2), mock.patch.object(relay, "BACK_WAIT", 0.5), \
                mock.patch.object(relay.time, "sleep"):
            self.assertEqual(self.check(Device(obeys=False))[:2], (False, False))

    def test_a_device_that_drops_off_as_it_switches_is_switched_back_once_it_returns(self):
        # Seen in the emulator: the device confirmed the first switch, closed its
        # connection, and the switch back reached no one; the relay was left over.
        class Dropping(Device):
            def receive_json(self, timeout=None):
                if self.sent[-1].get("action") == "update" and len(self.sent) > 2:
                    raise relay.socket.timeout       # the switch back, sent as it went
                return super().receive_json(timeout)
        first, again = Dropping(), Device()
        again.on = True
        with mock.patch.object(relay.time, "sleep"), mock.patch.object(relay, "SWITCH_WAIT", 0.2):
            self.assertEqual(self.check(first, sockets=[first, again, again])[:2], (True, True))
        self.assertFalse(again.on)   # as it was

    def test_a_socket_that_will_not_open_again_once_the_device_is_back_still_has_it_put_back(self):
        # The device gone as its meter is read after the first switch, back,
        # then the app's socket refused once: the relay was left switched,
        # the check ending with nothing said of it.
        class GoneAsRead(Device):
            def set_params(self, params):
                return 504 if "uiActive" in params else super().set_params(params)
        first, back, last = GoneAsRead(meter=True), Device(meter=True), Device(meter=True)
        back.on = last.on = True
        connects = iter([first, back, OSError("connection refused"), last, last])

        def connect(*_args):
            found = next(connects)
            if isinstance(found, Exception):
                raise found
            return found
        account = relay.Account(lambda: ("eu", {"at": "t", "user": {"apikey": "a"}}))
        with mock.patch.object(relay, "get_devices", return_value=[RECORD]), \
                mock.patch.object(relay.time, "sleep"), mock.patch.object(relay, "SWITCH_WAIT", 0.2), \
                mock.patch.object(meter_check, "READING_SETTLE", 0), \
                mock.patch.object(relay, "api_json", cloud_api([first, back, last])), \
                mock.patch.object(relay.WebSocket, "connect", side_effect=connect):
            checked = relay.check_relay(account=account, device_id="1000abcdef", say=lambda *a: None)
        self.assertEqual(checked[:2], (True, True))
        self.assertFalse(last.on, "put back as it was")

    def test_an_error_reading_the_meter_keeps_the_switches_and_puts_it_back(self):
        device, said = Device(meter=True), []

        def api_json(url, body=None, headers=None):
            if url.endswith("/v2/device/thing/status"):
                raise relay.EwelinkError("eWeLink answered 500")
            return {"domain": "192.0.2.1", "port": 443}
        account = relay.Account(lambda: ("eu", {"at": "t", "user": {"apikey": "a"}}))
        with mock.patch.object(relay, "get_devices", return_value=[RECORD]), mock.patch.object(relay.time, "sleep"), \
                mock.patch.object(meter_check, "READING_SETTLE", 0), mock.patch.object(relay, "api_json", api_json), \
                mock.patch.object(relay.WebSocket, "connect", return_value=device):
            checked = relay.check_relay(account=account, device_id="1000abcdef", say=said.append)
        # Before, the error ended the check: "could not be switched", the relay left on.
        self.assertEqual(checked, relay.RelayCheck(True, True, None, None))
        self.assertFalse(device.on, "put back as it was")

    def test_a_device_that_never_returns_is_given_up_on(self):
        with mock.patch.object(relay, "SWITCH_WAIT", 0.2), mock.patch.object(relay, "BACK_WAIT", 0.5), \
                mock.patch.object(relay.time, "sleep"):
            self.assertEqual(self.check(Device(obeys=False))[:2], (False, False))

    def test_a_switch_turned_down_is_not_confirmed(self):
        with mock.patch.object(relay, "BACK_WAIT", 0.5), mock.patch.object(relay.time, "sleep"):
            self.assertEqual(self.check(Device(error=504))[:2], (False, False))

    def test_an_offline_device_is_not_tried(self):
        device = Device()
        self.assertIsNone(self.check(device, {**RECORD, "online": False}))
        self.assertEqual(device.sent, [])

    def test_the_meter_is_read_after_each_switch_as_the_app_asks(self):
        device = Device(meter=True)
        checked = self.check(device)
        self.assertEqual(checked, relay.RelayCheck(True, True, {"Voltage": 230.08, "Power": 99.99},
                                                   {"Voltage": 0.0, "Power": 0.0}))
        asked = [m["params"] for m in device.sent if m.get("action") == "update"]
        self.assertEqual(asked, [{"switches": [{"switch": "on", "outlet": 0}]},
                                 {"switches": [{"switch": "off", "outlet": 0}]}])
        self.assertEqual(device.set_over_api, [{"uiActive": relay.UI_ACTIVE}] * 2)

    def test_readings_waiting_from_before_they_were_asked_for_are_passed_over(self):
        # Seen against the real cloud: the device reported 0 V 2 s after its
        # relay went off, its meter not yet settled, and 230.08 V when asked.
        class Early(Device):
            def send_json(self, value):
                super().send_json(value)
                if "switches" in value.get("params", {}) and self.on:
                    self.pending.append({"userAgent": "device", "action": "update", "deviceid": "1000abcdef",
                                         "params": {"voltage": 0, "current": 0, "power": 0}})
        checked = self.check(Early(meter=True))
        self.assertEqual(checked.on, {"Voltage": 230.08, "Power": 99.99})

    def test_a_device_on_already_is_read_on_after_its_switch_back(self):
        device = Device(meter=True)
        device.on = True
        record = {**RECORD, "params": {"switches": [{"outlet": 0, "switch": "on"}]}}
        checked = self.check(device, record)
        self.assertEqual((checked.on["Power"], checked.off["Power"]), (99.99, 0.0))
        self.assertTrue(device.on)   # as it was

    def test_a_device_sending_no_readings_has_none(self):
        with mock.patch.object(relay, "READING_WAIT", 0.2):
            self.assertEqual(self.check(Device()), relay.RelayCheck(True, True, None, None))

    def test_a_device_refusing_to_send_readings_is_not_waited_for(self):
        # The DualR3's Sonoff firmware refuses uiActive (error 400).
        class Refusing(Device):
            def set_params(self, params):
                return 400 if "uiActive" in params else super().set_params(params)
        started = relay.time.monotonic()
        self.assertEqual(self.check(Refusing()), relay.RelayCheck(True, True, None, None))
        self.assertLess(relay.time.monotonic() - started, relay.READING_WAIT)

    def test_readings_are_sent_in_hundredths(self):
        # The S61's Sonoff firmware with its relay off, seen in the emulator.
        self.assertEqual(relay.reading({"voltage": 23022, "current": 0, "power": 0, "dayKwh": 0}),
                         {"Voltage": 230.22, "Power": 0.0})
        self.assertIsNone(relay.reading({"switches": [{"outlet": 0, "switch": "on"}]}))
        self.assertIsNone(relay.reading({"voltage": {"min": 1, "max": 2}}))
        self.assertIsNone(relay.reading({"voltage": True, "power": 1.5}))

    def test_readings_sent_as_text_are_in_the_unit_itself(self):
        # As the ESP8266's POW R2 (3.7.1) and POW (2.6.1), which has no voltage, send them.
        self.assertEqual(relay.reading({"power": "100.02", "voltage": "230.08", "current": "0.43"}),
                         {"Voltage": 230.08, "Power": 100.02})
        self.assertEqual(relay.reading({"power": "0.00", "voltage": "0.00"}), {"Voltage": 0.0, "Power": 0.0})
        self.assertEqual(relay.reading({"switch": "on", "power": "56"}), {"Power": 56.0})
        for odd in ("", " 56", "nan", "inf", "1e3", "1_0", "56 W", "\u0665"):
            self.assertIsNone(relay.reading({"power": odd}), odd)

    def test_a_single_switch_is_read_and_sent_as_one(self):
        self.assertIs(relay.relay_state({"switch": "on"}), True)
        self.assertEqual(relay.switch_params({"switch": "on"}, False), {"switch": "off"})
        self.assertIsNone(relay.relay_state({"fwVersion": "1.3.0"}))


class Clock:
    """Time that passes only as it is slept."""

    def __init__(self):
        self.now, self.slept = 0.0, []

    def sleep(self, seconds):
        self.slept.append(seconds)
        self.now += seconds

    def monotonic(self):
        return self.now


class Lagging(Device):
    """A meter on the live side reporting the relay as it was `lag` seconds
    before it is asked, a `load` drawn while it is on: Sonoff's S61 firmware in
    the emulator still reads 100 W about 5 s after a switch off. `asks`, how
    long after the last switch each reading was asked for. `stuck`, a meter
    that reads the load whatever the relay does."""

    def __init__(self, clock, lag, load=100.0, on=False, stuck=False):
        super().__init__(meter=True)
        self.clock, self.lag, self.load, self.on, self.stuck = clock, lag, load, on, stuck
        self.was, self.switched_at, self.asks = on, -1e9, []

    def send_json(self, value):
        before = self.on
        super().send_json(value)
        if self.on != before:
            self.was, self.switched_at = before, self.clock.now

    def set_params(self, params):
        self.set_over_api.append(params)
        since = self.clock.now - self.switched_at
        self.asks.append(since)
        drawn = self.stuck or (self.on if since >= self.lag else self.was)
        self.pending.append({"userAgent": "device", "action": "update", "deviceid": "1000abcdef",
                             "params": {"voltage": 23022, "power": round(self.load * 100) if drawn else 0}})
        return 0


ON_RECORD = {**RECORD, "params": {"switches": [{"outlet": 0, "switch": "on"}]}}


class MeterRereadTests(unittest.TestCase):
    """A reading that does not show the switch yet is asked for again, until
    about READING_MOST after it (meter_check.settled)."""

    def test_a_reading_that_drops_on_the_second_ask_confirms_the_switch(self):
        clock = Clock()
        device = Lagging(clock, lag=meter_check.READING_SETTLE + 1, on=True)
        checked = asked_of(device, ON_RECORD, clock=clock)
        self.assertEqual((checked.on["Power"], checked.off["Power"]), (100.0, 0.0))
        self.assertTrue(meter_check.shows_switch(checked.on, checked.off))
        settle, gap = meter_check.READING_SETTLE, meter_check.READING_GAP
        self.assertEqual(device.asks, [settle, settle + gap] * 2)

    def test_a_reading_that_never_drops_is_given_up_near_the_bound(self):
        clock = Clock()
        device = Lagging(clock, lag=0, on=True, stuck=True)
        checked = asked_of(device, ON_RECORD, clock=clock)
        self.assertEqual(checked.off["Power"], 100.0)
        off_asks = device.asks[:-1]   # the last, after the switch back on, shows it at once
        most = 1 + int((meter_check.READING_MOST - meter_check.READING_SETTLE) // meter_check.READING_GAP)
        self.assertEqual(len(off_asks), most)
        self.assertGreater(off_asks[-1], meter_check.READING_MOST - meter_check.READING_GAP)
        self.assertLessEqual(off_asks[-1], meter_check.READING_MOST)
        from tools.autoflash import report
        self.assertEqual(report.describe_hardware(True, True, checked.on, checked.off)["Relay"],
                         "switches (meter unchanged)")

    def test_a_fast_device_is_asked_once_after_each_switch(self):
        clock = Clock()
        device = Lagging(clock, lag=0)
        checked = asked_of(device, clock=clock)
        self.assertTrue(meter_check.shows_switch(checked.on, checked.off))
        self.assertEqual(device.asks, [meter_check.READING_SETTLE] * 2)
        self.assertEqual(clock.slept, [meter_check.READING_SETTLE] * 2)

    def test_a_device_drawing_nothing_is_not_read_until_the_bound(self):
        # Its voltage on the live side and no load: nothing it reads can show
        # the switch, so it is asked again UNSURE_TRIES times at most.
        clock = Clock()
        device = Lagging(clock, lag=0, load=0.0)
        checked = asked_of(device, clock=clock)
        self.assertEqual(checked.on, {"Voltage": 230.22, "Power": 0.0})
        settle, gap = meter_check.READING_SETTLE, meter_check.READING_GAP
        self.assertEqual(device.asks, [settle + gap * n for n in range(1 + meter_check.UNSURE_TRIES)] + [settle])
        self.assertLess(max(device.asks), meter_check.READING_MOST)


class TurnTests(unittest.TestCase):
    """In the fault suite on the real cloud every emulated device is the same
    eWeLink device: what is sent outside a run's own turn reaches another
    run's device (get_device_key.cloud_turn)."""

    def in_the_suite(self, ask, device, sockets=None):
        """`ask` of `device` with turns taken: what it returned, the turns asked
        for, and whether every update went within one."""
        outside = []

        class Watched(type(device)):
            def send_json(self, value):
                if value.get("action") == "update" and not get_device_key.in_turn():
                    outside.append(value)
                super().send_json(value)
        device.__class__ = Watched
        with taking_turns() as asked, \
                mock.patch.object(relay, "SWITCH_WAIT", 0.2), mock.patch.object(relay, "BACK_WAIT", 0.5):
            got = asked_of(device, ask=ask, sockets=sockets)
        return got, asked, not outside

    def test_whether_the_device_answers_is_asked_in_a_turn(self):
        got, asked, within = self.in_the_suite(relay.answers, Device(meter=True))
        self.assertEqual((got, asked, within), (True, ["command"], True))

    def test_a_relay_check_is_one_turn_switching_back_included(self):
        class Dropping(Device):
            def receive_json(self, timeout=None):
                if self.sent[-1].get("action") == "update" and len(self.sent) > 4:
                    raise relay.socket.timeout   # the switch back, sent as it went
                return super().receive_json(timeout)
        first, again = Dropping(meter=True), Device()
        got, asked, within = self.in_the_suite(relay.check_relay, first, sockets=[first, again])
        self.assertEqual((got[:2], asked, within), ((True, True), ["command"], True))

    def test_a_device_the_suite_says_is_away_is_sent_nothing(self):
        device = Device()
        with taking_turns():
            get_device_key.turn_file(".absent").write_text("absent", encoding="utf-8")
            self.assertIsNone(asked_of(device, ask=relay.answers))
        self.assertEqual([m for m in device.sent if m.get("action") == "update"], [])

    def test_an_update_outside_a_turn_is_refused(self):
        device = Device()
        with mock.patch.object(get_device_key, "_TURN_FILE", "/nonexistent/cloud-turn"), \
                mock.patch.object(relay, "api_json", cloud_api([device])):
            with self.assertRaises(relay.EwelinkError):
                relay.command(device, RECORD, {"switch": "on"})
            with self.assertRaises(relay.EwelinkError):
                relay.ask_readings("eu", {"at": "t"}, RECORD)
        self.assertEqual((device.sent, device.set_over_api), ([], []))



class Cloud:
    """eWeLink on `clock`'s time with one metered device behind it, a `load`
    drawn while its relay is on, reading the state before a switch for `lag`
    seconds after it. Asked for its readings the `goes`th time, it sends them
    (`sends`) and closes its connection, as Sonoff's POW Elite and POWCT
    firmware did in the emulator: eWeLink answers 504 and passes it nothing
    until it is back, `away` seconds on (None: never), its relay `back_on`
    where it restarted into another state. `drops_app`, the app's socket
    closes with it."""

    def __init__(self, clock, *, on=False, lag=0.0, goes=None, sends=True, away=20.0, back_on=None,
                 drops_app=False, load=100.0):
        self.clock, self.on, self.lag, self.load = clock, on, lag, load
        self.goes, self.sends, self.away, self.back_on, self.drops_app = goes, sends, away, back_on, drops_app
        self.record = {**RECORD, "params": {"switches": [{"outlet": 0, "switch": "on" if on else "off"}]}}
        self.was, self.switched_at, self.gone_at, self.asks, self.sockets = on, -1e9, None, [], []

    def here(self):
        if self.gone_at is not None and self.away is not None and self.clock.now >= self.gone_at + self.away:
            self.gone_at = None
            if self.back_on is not None:
                self.set_relay(self.back_on)
        return self.gone_at is None

    def set_relay(self, on):
        if on != self.on:
            self.was, self.switched_at = self.on, self.clock.now
        self.on = on
        self.record["params"] = {"switches": [{"outlet": 0, "switch": "on" if on else "off"}]}

    def reading(self):
        drawn = self.on if self.clock.now - self.switched_at >= self.lag else self.was
        return {"userAgent": "device", "action": "update", "deviceid": "1000abcdef",
                "params": {"voltage": 23022, "power": round(self.load * 100) if drawn else 0}}

    def socket(self):
        cloud = self

        class AppSocket:
            def __init__(self):
                self.pending, self.closed = [], False
                cloud.sockets.append(self)

            def send_json(self, value):
                if self.closed:
                    raise OSError("closed")
                if value.get("action") == "userOnline":
                    self.pending.append({"error": 0})
                elif cloud.here():
                    cloud.set_relay(value["params"]["switches"][0]["switch"] == "on")
                    self.pending.append({"error": 0, "deviceid": "1000abcdef", "sequence": value["sequence"]})

            def receive_json(self, timeout=None):
                if self.closed:
                    raise relay.WebSocketError("WebSocket closed by server")
                if not self.pending:
                    raise relay.socket.timeout
                return self.pending.pop(0)

            def close(self):
                self.closed = True
        return AppSocket()

    def api_json(self, url, body=None, headers=None):
        if not url.endswith("/v2/device/thing/status"):
            return {"domain": "192.0.2.1", "port": 443}
        if not self.here():
            return {"error": 504}
        self.asks.append(self.clock.now)
        reading = self.reading()
        if len(self.asks) == self.goes:
            if self.sends:
                for one in self.sockets:
                    one.pending.append(reading)
            self.gone_at = self.clock.now
            if self.drops_app:
                for one in self.sockets:
                    one.closed = True
            return {"error": 504}
        for one in self.sockets:
            if not one.closed:
                one.pending.append(reading)
        return {"error": 0}

    def check(self):
        """check_relay of the device: its answer, and what it said."""
        said = []
        account = relay.Account(lambda: ("eu", {"at": "t", "user": {"apikey": "a"}}))
        with mock.patch.object(relay, "get_devices", side_effect=lambda *a: [self.record]), \
                mock.patch.multiple(relay.time, sleep=self.clock.sleep, monotonic=self.clock.monotonic), \
                mock.patch.object(relay, "api_json", self.api_json), \
                mock.patch.object(relay.WebSocket, "connect", side_effect=lambda *a, **k: self.socket()):
            return relay.check_relay(account=account, device_id="1000abcdef", say=said.append), said


class DeviceGoneTests(unittest.TestCase):
    """A device gone from eWeLink as its meter is read is read again once it
    is back (relay.once_back), its relay seen still as switched."""

    def test_a_device_gone_after_the_switch_off_is_read_once_back(self):
        # Seen in the emulator: the POWCT sent its reading 6 s after the switch
        # off, still the load's, and closed its connection; eWeLink answered 504.
        clock = Clock()
        cloud = Cloud(clock, lag=meter_check.READING_SETTLE + 1, goes=3)   # on, on again, off
        checked, said = cloud.check()
        self.assertEqual(checked, relay.RelayCheck(True, True, {"Voltage": 230.22, "Power": 100.0},
                                                   {"Voltage": 230.22, "Power": 0.0}))
        self.assertTrue(meter_check.shows_switch(checked.on, checked.off))
        self.assertGreaterEqual(cloud.asks[-1], cloud.asks[2] + cloud.away)   # read once back

    def test_a_reading_sent_as_the_device_went_is_kept(self):
        # It showed the switch: nothing to wait for.
        clock = Clock()
        cloud = Cloud(clock, goes=2)
        checked, said = cloud.check()
        self.assertEqual(checked.off, {"Voltage": 230.22, "Power": 0.0})
        self.assertEqual(clock.slept, [meter_check.READING_SETTLE] * 2)
        self.assertEqual(said, [])

    def test_a_device_gone_as_it_sent_its_first_reading_is_read_after_its_switch_back_too(self):
        # Seen in the emulator: the POW Elite sent its reading, relay on, closed
        # its connection, and the switch off found no device: "off: no reading".
        clock = Clock()
        cloud = Cloud(clock, goes=1)
        checked, said = cloud.check()
        self.assertEqual(checked, relay.RelayCheck(True, True, {"Voltage": 230.22, "Power": 100.0},
                                                   {"Voltage": 230.22, "Power": 0.0}))
        self.assertTrue(meter_check.shows_switch(checked.on, checked.off))
        self.assertIn("    The relay is back as it was.", said)
        self.assertFalse(cloud.on)

    def test_the_apps_socket_closing_with_the_device_is_opened_again(self):
        clock = Clock()
        cloud = Cloud(clock, on=True, goes=1, sends=False, drops_app=True)
        checked, _ = cloud.check()
        self.assertEqual((checked.switched, checked.restored), (True, True))
        self.assertEqual(checked.off, {"Voltage": 230.22, "Power": 0.0})
        self.assertEqual(checked.on, {"Voltage": 230.22, "Power": 100.0})
        self.assertTrue(cloud.on)   # as it was

    def test_a_device_that_never_comes_back_is_said_not_read(self):
        clock = Clock()
        cloud = Cloud(clock, on=True, goes=1, sends=False, away=None)
        checked, said = cloud.check()
        self.assertEqual(checked, relay.RelayCheck(True, False, None, None))
        self.assertIn(f"    The device did not answer through eWeLink again within {relay.BACK_WAIT:.0f}s, "
                      "so its meter was not read.", said)
        self.assertLess(clock.now, 3 * relay.BACK_WAIT)
        from tools.autoflash import report
        self.assertEqual(report.describe_hardware(True, False, checked.on, checked.off)["Relay"],
                         report.DID_NOT_SWITCH)

    def test_a_device_back_with_its_relay_in_the_other_state_is_not_read_so(self):
        # Restarted into its power-on state: a reading then would be the on state's.
        clock = Clock()
        cloud = Cloud(clock, on=True, goes=1, sends=False, back_on=True)
        checked, said = cloud.check()
        self.assertIsNone(checked.off)
        self.assertIn(meter_check.SWITCH_UNDONE.format(state="on", asked="off"), said)
        self.assertEqual(len(cloud.asks), 3)   # the one it went on, the one back, the switch on's
        self.assertTrue(cloud.on)   # as it was

    def test_a_device_that_stays_is_read_on_one_socket_as_before(self):
        clock = Clock()
        cloud = Cloud(clock)
        checked, said = cloud.check()
        self.assertEqual(checked, relay.RelayCheck(True, True, {"Voltage": 230.22, "Power": 100.0},
                                                   {"Voltage": 230.22, "Power": 0.0}))
        self.assertEqual((len(cloud.sockets), len(cloud.asks), said), (1, 2, []))
        self.assertEqual(clock.slept, [meter_check.READING_SETTLE] * 2)


if __name__ == "__main__":
    unittest.main()

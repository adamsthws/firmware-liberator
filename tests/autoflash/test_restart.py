"""tools/autoflash/restart.py: a device that answers, restarted as switching it
off and on would - by the way its firmware has."""
import http.server
import json
import threading
import unittest
from unittest import mock

from tools.autoflash import detect, output, restart
from tools.autoflash.device import DeviceError


class Device(http.server.ThreadingHTTPServer):
    """What answers at a device's address: a mover (POST /restart), a Tasmota
    (/cm?cmnd=Restart 1, refused without a Referer as Tasmota refuses it), or
    the helper (POST /restart?again=1; /status its version, `version`), which
    with `restarts` false refuses (409), as its Wi-Fi sector not clearing
    would."""

    def __init__(self, kind, restarts=True, version="5.0.0"):
        super().__init__(("127.0.0.1", 0), Handler)
        self.kind, self.restarts, self.version, self.asked = kind, restarts, version, []

    @property
    def host(self):
        return f"127.0.0.1:{self.server_address[1]}"


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, status, body):
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        self.server.asked.append(("POST", self.path))
        if self.server.kind == "helper" and self.path.startswith("/restart"):
            ok = self.server.restarts
            self.reply(200 if ok else 409, b"Restarting\n" if ok else b"not restarting\n")
            return
        ok = self.server.kind == "mover" and self.path == "/restart" and self.server.restarts
        self.reply(200 if ok else 404, b"Restarting" if ok else b"")

    def do_GET(self):
        self.server.asked.append(("GET", self.path))
        if self.server.kind == "helper" and self.path == "/status":
            self.reply(200, f"bridge {self.server.version}\nhome network: joined\n".encode())
        elif self.server.kind == "tasmota" and self.path.startswith("/cm?") and self.headers.get("Referer"):
            self.reply(200, json.dumps({"Restart": "Restarting"}).encode())
        else:
            self.reply(404, b"")


class RestartTests(unittest.TestCase):
    def serve(self, kind, restarts=True, version="5.0.0"):
        device = Device(kind, restarts, version)
        threading.Thread(target=device.serve_forever, daemon=True).start()
        self.addCleanup(device.server_close)
        self.addCleanup(device.shutdown)
        return device

    def run_restart(self, device, running, back=(None, "x")):
        # What it runs, then gone for its restart (a look missed, then `back`'s
        # first: two in a row), then the rest of `back`.
        with mock.patch.object(detect, "identify", side_effect=[running, None, *back]), \
                mock.patch.object(restart.time, "sleep"), mock.patch.object(output, "say"):
            return restart.restart(device.host)

    def test_a_mover_is_restarted_by_its_route(self):
        device = self.serve("mover")
        self.assertTrue(self.run_restart(device, "mover"))
        self.assertIn(("POST", "/restart"), device.asked)

    def test_a_mover_before_1_2_0_cannot_be(self):
        device = self.serve("mover", restarts=False)
        self.assertFalse(self.run_restart(device, "mover"))

    def tasmota(self, looks, back=True):
        """A Tasmota restarted, its `looks` after asking: each (whether it
        answered, whether on another boot); `back`, whether it then answers
        within BACK_WAIT. What restart.restart said, the Tasmota, and the
        time it took."""
        clock = [0.0]
        tasmota = mock.Mock(host="192.0.2.77")
        tasmota.command.return_value = {"Restart": "Restarting"}
        tasmota.started_at.return_value, tasmota.uptime_seconds.return_value = "#3", 300
        seen = iter(looks)
        now = [None]

        def reachable(timeout=None):
            now[0] = next(seen, (True, False))
            return now[0][0]
        tasmota.reachable.side_effect = reachable
        tasmota.boot_changed.side_effect = lambda since, *boot: now[0][1]
        if not back:
            tasmota.wait_reachable.side_effect = DeviceError("192.0.2.77 did not answer within 120s")
        with mock.patch.object(restart, "Device", return_value=tasmota), \
                mock.patch.object(detect, "identify", return_value="tasmota"), \
                mock.patch.object(restart.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(restart.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)), \
                mock.patch.object(output, "say"), mock.patch.object(output, "log_only"):
            return restart.restart("192.0.2.77"), tasmota, clock[0]

    def test_tasmota_and_its_safeboot_are_restarted_by_command(self):
        for running in ("tasmota", "hub", "startup"):
            with self.subTest(running), mock.patch.object(restart, "Device") as made, \
                    mock.patch.object(detect, "identify", return_value=running), \
                    mock.patch.object(restart.time, "sleep"), mock.patch.object(output, "say"):
                tasmota = made.return_value
                tasmota.command.return_value = {"Restart": "Restarting"}
                tasmota.reachable.side_effect = [True, False, False]
                self.assertTrue(restart.restart("192.0.2.77"))
                tasmota.command.assert_called_once_with("Restart 1", timeout=10)
                tasmota.wait_reachable.assert_called_once_with(timeout=restart.BACK_WAIT)

    def test_a_tasmota_back_within_seconds_is_told_by_its_boot(self):
        # Back between two looks, it never misses two in a row: its boot,
        # read before it was asked, says it restarted (the rejoin in the
        # emulator, 4.5 s).
        said, tasmota, took = self.tasmota([(True, False), (False, False), (True, True)])
        self.assertTrue(said)
        self.assertEqual(took, 2.0)
        tasmota.boot_changed.assert_called_with(0.0, "#3", 300)

    def test_a_tasmota_on_the_same_boot_is_not_taken_as_restarted(self):
        said, tasmota, took = self.tasmota([(True, False), (False, False), (True, False)])
        self.assertFalse(said)
        self.assertEqual(took, restart.GONE_WITHIN)
        tasmota.wait_reachable.assert_not_called()

    def test_a_tasmota_restarted_but_not_back_is_not_taken_as_restarted(self):
        said, _, _ = self.tasmota([(False, False), (False, False)], back=False)
        self.assertFalse(said)

    def test_a_tasmota_that_does_not_say_it_restarts_is_not_waited_for(self):
        for said in ({"Command": "Unknown"}, "Restart"):
            with self.subTest(said), mock.patch.object(restart, "Device") as device, \
                    mock.patch.object(detect, "identify", return_value="tasmota"), \
                    mock.patch.object(restart.time, "sleep") as slept:
                device.return_value.command.return_value = said
                self.assertFalse(restart.restart("192.0.2.77"))
                slept.assert_not_called()

    def test_it_waits_for_the_device_to_go_before_looking_for_it_back(self):
        device = self.serve("mover")
        seen = []
        # What it runs, then still up for its answer, then gone - two looks in
        # a row - then back.
        answers = iter(["mover", "mover", None, None, "mover"])
        with mock.patch.object(detect, "identify",
                               side_effect=lambda host, **_: seen.append("looked") or next(answers)), \
                mock.patch.object(restart.time, "sleep", side_effect=lambda s: seen.append(s)), \
                mock.patch.object(output, "say"):
            self.assertTrue(restart.restart(device.host))
        self.assertEqual(seen, ["looked", "looked", 1.0, "looked", 1.0, "looked", "looked"])

    def test_one_still_answering_as_it_was_is_not_taken_as_restarted(self):
        device = self.serve("mover")
        clock = [0.0]
        with mock.patch.object(detect, "identify", return_value="mover"), \
                mock.patch.object(restart.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(restart.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)), \
                mock.patch.object(output, "say"), mock.patch.object(output, "log_only") as logged:
            self.assertFalse(restart.restart(device.host))
        self.assertEqual(clock[0], restart.GONE_WITHIN, "given its time to go, no longer")
        self.assertIn("still answered", logged.call_args.args[0])


    def test_openbeken_by_its_own(self):
        with mock.patch.object(detect, "identify", return_value="interim"), \
                mock.patch.object(restart.openbeken, "restart", return_value=True) as rebooted, \
                mock.patch.object(output, "say"):
            self.assertTrue(restart.restart("192.0.2.77"))
        rebooted.assert_called_once()

    def test_the_helper_is_restarted_as_a_power_cycle_would_never_leaving(self):
        # Plain POST /restart is the helper leaving for what the run wrote:
        # never asked here.
        device = self.serve("helper")
        self.assertTrue(self.run_restart(device, "installer"))
        self.assertEqual([asked for asked in device.asked if asked[0] == "POST"], [("POST", "/restart?again=1")])

    def test_a_helper_refusing_or_an_earlier_bridge_is_not(self):
        # The bridge before 5.0.0 restarts into Sonoff's firmware, which would
        # end a conversion part way: it is not asked at all.
        for restarts, version in ((False, "5.0.0"), (True, "4.4.7")):
            with self.subTest(version=version, restarts=restarts):
                device = self.serve("helper", restarts, version)
                with mock.patch.object(restart.time, "sleep") as slept:
                    self.assertFalse(self.run_restart(device, "installer"))
                slept.assert_not_called()
                if version != "5.0.0":
                    self.assertNotIn("POST", [method for method, _ in device.asked])

    def test_sonoff_and_nothing_are_left_alone(self):
        for running in ("sonoff", "esphome", None):
            with self.subTest(running), mock.patch.object(detect, "identify", return_value=running), \
                    mock.patch.object(restart, "ask") as asked:
                self.assertFalse(restart.restart("192.0.2.77"))
                asked.assert_not_called()

    def test_one_that_does_not_answer_again_is_not_taken_as_restarted(self):
        device = self.serve("mover")
        with mock.patch.object(restart, "BACK_WAIT", 0.0):
            self.assertFalse(self.run_restart(device, "mover", back=(None,)))
        # Nor one silent the whole wait.
        with mock.patch.object(restart.time, "monotonic", side_effect=[0, 0, 0, 60, 119, 120]):
            self.assertIs(self.run_restart(device, "mover", back=(None, None, None)), False)


class UntilGoneTests(unittest.TestCase):
    def test_whether_it_went_within_the_time(self):
        clock = [0.0]
        with mock.patch.object(restart.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(restart.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)):
            answers = iter([True, True, False, False])
            self.assertTrue(restart.until_gone(lambda: next(answers)))
            self.assertEqual(clock[0], 3.0)
            clock[0] = 0.0
            self.assertFalse(restart.until_gone(lambda: True, within=5.0))
            self.assertEqual(clock[0], 5.0)
            clock[0] = 0.0
            self.assertTrue(restart.until_gone(lambda: False, within=1.0), "gone already")

    def test_one_look_missed_is_not_gone(self):
        # Seen in the fault suite: one answer lost, the device still up.
        clock = [0.0]
        with mock.patch.object(restart.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(restart.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)):
            answers = iter([True, False, True, False, True, True, True])
            self.assertFalse(restart.until_gone(lambda: next(answers), within=5.0))


class UntilRestartedTests(unittest.TestCase):
    """A Tasmota asked to restart has once it has gone, or answers on another
    boot: one look missed, on the same boot, is neither."""

    def test_a_look_missed_on_the_same_boot_is_not_a_restart(self):
        clock = [0.0]
        tasmota = mock.Mock()
        tasmota.reachable.side_effect = [True, False, True, False, True, True]
        tasmota.boot_changed.return_value = False
        with mock.patch.object(restart.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(restart.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)):
            self.assertFalse(restart.until_restarted(tasmota, ("#3", 300), within=5.0))

    def test_a_boot_unread_is_taken_as_still_going(self):
        tasmota = mock.Mock()
        tasmota.reachable.side_effect = [True, False, False]
        tasmota.boot_changed.side_effect = DeviceError("timed out")
        with mock.patch.object(restart.time, "sleep"):
            self.assertTrue(restart.until_restarted(tasmota, (None, None)))

    def test_its_boot_read_before_asking(self):
        tasmota = mock.Mock()
        tasmota.started_at.return_value, tasmota.uptime_seconds.return_value = "#3", 300
        self.assertEqual(restart.boot_of(tasmota), ("#3", 300))
        tasmota.started_at.side_effect = OSError("timed out")
        self.assertEqual(restart.boot_of(tasmota), (None, None))


class GoneTests(unittest.TestCase):
    def test_gone_once_it_misses_twice_in_a_row_and_from_then_on(self):
        gone = restart.Gone()
        self.assertEqual([gone.seen(answered) for answered in (True, False, True, False, False, True)],
                         [False, False, False, False, True, True])


if __name__ == "__main__":
    unittest.main()

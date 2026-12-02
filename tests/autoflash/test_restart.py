"""tools/autoflash/restart.py: a device that answers, restarted as switching it
off and on would - by the way its firmware has."""
import contextlib
import http.server
import json
import threading
import unittest
import urllib.error
from unittest import mock

from tools.autoflash import detect, errors, output, restart
from tools.autoflash import device as device_module
from tools.autoflash.device import Device as RealDevice

OFFLINE = urllib.error.URLError("timed out")


class Clock:
    """The time module as device.py uses it, on the clock `clock` ([seconds])."""

    def __init__(self, clock):
        self.clock = clock

    def monotonic(self):
        return self.clock[0]

    def sleep(self, seconds):
        self.clock[0] += seconds


def restarting(gone=None, back=None, again=True, known=True):
    """What a Tasmota says (Device.boot) `t` seconds after it was asked to
    restart: on the boot "#3", up 300 s then; not answering from `gone`
    (None: never) until `back` (None: never back), then on the boot "#4", up
    from then - or, not `again`, on "#3" still (a Wi-Fi blip). Not `known`,
    it says neither."""
    def at(t):
        if gone is not None and t >= gone and (back is None or t < back):
            return OFFLINE
        look = ("#4", int(t - back)) if back is not None and again and t >= back else ("#3", 300 + int(t))
        return look if known else (None, None)
    return at


class Tasmota(RealDevice):
    """A Tasmota on `clock` that says what `at` (restarting) has it say at
    the time it is asked; and what it was sent."""

    def __init__(self, at, clock):
        super().__init__("192.0.2.77")
        self.at, self.clock, self.sent = at, clock, []

    def command(self, text, timeout=None):
        self.sent.append(text)
        return {"Restart": "Restarting"}

    def boot(self, timeout=None):
        look = self.at(self.clock[0])
        if look is OFFLINE:
            raise OFFLINE
        return look

    def reachable(self, timeout=3.0):
        return self.at(self.clock[0]) is not OFFLINE


@contextlib.contextmanager
def on_clock(clock):
    """Time, for device.py and restart.py, that passes only as they sleep."""
    with mock.patch.object(device_module, "time", Clock(clock)), \
            mock.patch.object(restart.time, "monotonic", side_effect=lambda: clock[0]), \
            mock.patch.object(restart.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)):
        yield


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

    def tasmota(self, at, boot=("#3", 300), running="tasmota"):
        """A Tasmota (Tasmota) on `boot`, `running` as detect names it,
        restarted, saying what `at` (restarting) has it say. What
        restart.restart said, the Tasmota, and the time it took."""
        clock = [0.0]
        tasmota = Tasmota(at, clock)
        with mock.patch.object(restart, "Device", return_value=tasmota), \
                mock.patch.object(restart, "boot_of", return_value=boot), \
                mock.patch.object(detect, "identify", return_value=running), \
                on_clock(clock), mock.patch.object(output, "say"), mock.patch.object(output, "log_only"):
            return restart.restart("192.0.2.77"), tasmota, clock[0]

    def test_tasmota_and_its_safeboot_are_restarted_by_command(self):
        for running in ("tasmota", "hub", "startup"):
            with self.subTest(running):
                said, tasmota, _ = self.tasmota(restarting(gone=2, back=5), running=running)
                self.assertTrue(said)
                self.assertEqual(tasmota.sent, ["Restart 1"])

    def test_a_tasmota_back_within_seconds_is_told_by_its_boot(self):
        # Back between two looks, it never misses two in a row: its boot,
        # read before it was asked, says it restarted (the rejoin in the
        # emulator, 4.5 s).
        said, _, took = self.tasmota(restarting(gone=4, back=7))
        self.assertTrue(said)
        self.assertEqual(took, 9.0)

    def test_a_tasmota_on_the_same_boot_is_not_taken_as_restarted(self):
        # Gone for a look, so given the time to come back on another.
        said, _, took = self.tasmota(restarting(gone=5, back=7, again=False))
        self.assertFalse(said)
        self.assertEqual(took, restart.GONE_WITHIN + restart.BACK_WAIT)

    def test_a_tasmota_that_never_went_is_let_go_once_it_had_its_time_to(self):
        # Every look answered on the boot it was on: it never restarted, and
        # is not waited for to come back.
        said, _, took = self.tasmota(restarting())
        self.assertFalse(said)
        self.assertGreaterEqual(took, restart.GONE_WITHIN)
        self.assertLess(took, restart.GONE_WITHIN + 6)

    def test_two_looks_missed_on_the_same_boot_are_not_a_restart(self):
        # A Wi-Fi blip: gone for two looks, back on the boot it was on.
        said, _, _ = self.tasmota(restarting(gone=2, back=8, again=False))
        self.assertFalse(said)

    def test_a_tasmota_restarted_but_not_back_is_not_taken_as_restarted(self):
        said, _, _ = self.tasmota(restarting(gone=2))
        self.assertFalse(said)

    def test_a_tasmota_not_saying_its_boot_is_restarted_once_gone_and_back(self):
        said, _, _ = self.tasmota(restarting(gone=0, back=5, known=False), boot=(None, None))
        self.assertTrue(said)
        said, _, _ = self.tasmota(restarting(gone=0, known=False), boot=(None, None))
        self.assertFalse(said)

    def test_a_tasmota_is_looked_for_from_before_it_was_asked(self):
        # Restart 1 answered 8 s late: the wait counts from before it.
        clock = [0.0]
        tasmota = Tasmota(restarting(), clock)
        command = tasmota.command
        tasmota.command = lambda text, timeout=None: clock.__setitem__(0, clock[0] + 8) or command(text, timeout)
        with mock.patch.object(restart, "boot_of", return_value=("#3", 300)), \
                mock.patch.object(restart, "until_restarted", return_value=True) as waited, \
                on_clock(clock), mock.patch.object(output, "say"):
            self.assertTrue(restart.restart_tasmota(tasmota))
        self.assertEqual(waited.call_args.kwargs["since"], 0.0)

    def test_a_tasmota_not_asked_is_said_apart_from_one_not_back(self):
        # None, not False: its caller says nothing was asked (tasmota.rejoin).
        for said in (OSError("timed out"), {"Command": "Unknown"}):
            with self.subTest(said), mock.patch.object(restart, "boot_of", return_value=("#3", 300)), \
                    mock.patch.object(restart, "until_restarted") as waited, \
                    mock.patch.object(output, "log_only") as logged:
                tasmota = mock.Mock(host="192.0.2.77")
                tasmota.command.side_effect = [said]
                self.assertIsNone(restart.restart_tasmota(tasmota))
                waited.assert_not_called()
                self.assertIn("did not say it would restart", logged.call_args.args[0])
        # restart.restart says only whether it was restarted.
        with mock.patch.object(restart, "Device"), mock.patch.object(restart, "restart_tasmota", return_value=None), \
                mock.patch.object(detect, "identify", return_value="tasmota"):
            self.assertIs(restart.restart("192.0.2.77"), False)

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

    def test_one_wanting_its_web_password_says_so_at_once(self):
        # A Tasmota or an OpenBeken whose web password the run was not given
        # (or not the right one): nothing restarts it without, so said, not
        # taken for one with no way to restart.
        for running, secret in (("locked", errors.TASMOTA_WEB_PASSWORD),
                                ("openbeken-locked", errors.OPENBEKEN_WEB_PASSWORD)):
            for password in (None, "not-it-3"):
                with self.subTest(running, password=password), \
                        mock.patch.object(detect, "identify", return_value=running) as identified, \
                        mock.patch.object(restart, "ask") as asked, \
                        mock.patch.object(restart.openbeken, "restart") as rebooted:
                    with self.assertRaises(errors.Locked) as refused:
                        restart.restart("192.0.2.77", password=password)
                    self.assertEqual((refused.exception.secret, refused.exception.host, refused.exception.given),
                                     (secret, "192.0.2.77", password is not None))
                    identified.assert_called_once_with("192.0.2.77", password=password)
                    asked.assert_not_called()
                    rebooted.assert_not_called()

    def test_the_runs_password_goes_only_to_a_tasmota_that_asks_for_one(self):
        # identify says "tasmota" of one without a web password and of one
        # given its own alike: the password goes only to the one that asks.
        for wants in (False, True):
            with self.subTest(wants=wants), mock.patch.object(detect, "identify", return_value="tasmota"), \
                    mock.patch.object(restart, "restart_tasmota", return_value=True) as restarted, \
                    mock.patch.object(restart, "Device") as made:
                made.return_value.wants_password.return_value = wants
                self.assertTrue(restart.restart("192.0.2.77", password="made-up-pw-1"))
                self.assertEqual(made.call_args_list[0], mock.call("192.0.2.77", timeout=10))
                if wants:
                    self.assertEqual(made.call_args_list[1:],
                                     [mock.call("192.0.2.77", timeout=10, password="made-up-pw-1")])
                else:
                    self.assertEqual(len(made.call_args_list), 1)
                restarted.assert_called_once()

    def test_the_restart_set_of_locks_is_detects_less_esphome(self):
        self.assertEqual(restart.LOCKED, {"locked", "openbeken-locked"})

    def test_sonoff_and_nothing_are_left_alone(self):
        # ESPHome, its web login or not, has no restart here.
        for running in ("sonoff", "esphome", "esphome-login", None):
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
    """A Tasmota asked to restart has once it answers on another boot, where
    it said which it was on; where it did not, once it has gone and answers
    again. One look missed, on the same boot, is neither."""

    def until_restarted(self, at, boot=("#3", 300), **kwargs):
        """What until_restarted said of a Tasmota on `boot` that says what
        `at` (restarting) has it say, the time it took, and what it logged."""
        clock = [0.0]
        with on_clock(clock), mock.patch.object(output, "log_only") as logged:
            said = restart.until_restarted(Tasmota(at, clock), boot, **kwargs)
        return said, clock[0], [call.args[0] for call in logged.call_args_list]

    def test_where_its_boot_is_known_only_another_boot_counts(self):
        said, took, _ = self.until_restarted(restarting(gone=4, back=7), within=5.0, back=60.0)
        self.assertTrue(said)
        self.assertEqual(took, 9.0)
        said, _, logged = self.until_restarted(restarting(gone=2, back=8, again=False), within=5.0, back=60.0)
        self.assertFalse(said)
        self.assertIn("not seen back on another boot", logged[-1])

    def test_one_that_never_went_is_given_up_within_its_time_to_go(self):
        # Every look answered on the boot it was on: not held for `back` too.
        said, took, logged = self.until_restarted(restarting(), within=30.0, back=180.0)
        self.assertFalse(said)
        self.assertGreaterEqual(took, 30.0)
        self.assertLess(took, 36.0)
        self.assertIn("same boot", logged[-1])

    def test_one_gone_is_given_its_time_to_come_back(self):
        # Gone from 27 s in, back on another boot at 128 s: past its time to
        # go, within the time to come back.
        said, took, _ = self.until_restarted(restarting(gone=27, back=128), within=30.0, back=180.0)
        self.assertTrue(said)
        self.assertEqual(took, 129.0)

    def test_a_look_missed_where_its_boot_is_unknown_is_not_a_restart(self):
        # Missed one look in two: never two in a row.
        clock = [0.0]

        def at(t):
            return OFFLINE if int(t) % 2 else (None, None)
        with on_clock(clock), mock.patch.object(output, "log_only") as logged:
            self.assertFalse(restart.until_restarted(Tasmota(at, clock), (None, None), within=5.0))
        self.assertEqual(clock[0], 5.0)
        self.assertIn("still answered", logged.call_args.args[0])

    def test_for_a_caller_that_waits_for_it_back_its_going_is_enough(self):
        # restart_after_upload: what follows waits for the device back.
        said, took, _ = self.until_restarted(restarting(gone=1), back=None)
        self.assertTrue(said)
        self.assertEqual(took, 2.0)

    def test_with_its_boot_unknown_two_looks_missed_in_a_row_are_taken_for_its_restart(self):
        # By design (until_gone's limit): with no boot to tell, a blip as long
        # cannot be told from a restart.
        said, _, _ = self.until_restarted(restarting(gone=1, back=3, again=False, known=False), boot=(None, None))
        self.assertTrue(said)

    def test_a_restart_during_a_slow_ask_is_told_from_when_it_was_asked(self):
        # Its boot unread, Restart 1 answered 10 s late, the device back up
        # meanwhile (restarted at 9 s): its uptime, shorter than the time
        # since it was asked, says it - not from once the answer came.
        def at(t):
            return ("#3", 300 + int(t)) if t < 9 else ("#4", int(t - 9))
        for since, restarted in ((0.0, True), (None, False)):
            with self.subTest(since=since):
                clock = [10.0]
                with on_clock(clock), mock.patch.object(output, "log_only"):
                    said = restart.until_restarted(Tasmota(at, clock), (None, None), within=5.0, back=None,
                                                   since=since)
                self.assertIs(said, restarted)

    def test_where_its_boot_is_known_the_wait_counts_from_the_ask(self):
        tasmota = Tasmota(restarting(), [0.0])
        with mock.patch.object(Tasmota, "wait_for_reboot", return_value=1.0) as waited:
            self.assertTrue(restart.until_restarted(tasmota, ("#3", 300), since=42.0))
        self.assertEqual(waited.call_args.kwargs["since"], 42.0)

    def test_back_asking_for_a_password_is_passed_on_not_waited_out(self):
        # As Device.wait_for_reboot raises it: waiting brings no password.
        def at(t):
            if t >= 4:
                raise device_module.NeedsPassword("192.0.2.77", False)
            return "#3", 300 + int(t)
        for boot, back in ((("#3", 300), 60.0), ((None, None), 60.0), (("#3", 300), None)):
            with self.subTest(boot=boot, back=back):
                with self.assertRaises(device_module.NeedsPassword):
                    self.until_restarted(at, boot=boot, within=30.0, back=back)

    def test_its_boot_read_before_asking(self):
        tasmota = mock.Mock()
        tasmota.started_at.return_value, tasmota.uptime_seconds.return_value = "#3", 300
        self.assertEqual(restart.boot_of(tasmota), ("#3", 300))
        tasmota.started_at.side_effect = OSError("timed out")
        self.assertEqual(restart.boot_of(tasmota), (None, None))


if __name__ == "__main__":
    unittest.main()

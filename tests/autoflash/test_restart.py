"""tools/autoflash/restart.py: a device that answers, restarted as switching it
off and on would - by the way its firmware has."""
import contextlib
import http.server
import json
import threading
import unittest
import urllib.error
from unittest import mock

from tests.autoflash.test_openbeken import FakeOpenBeken
from tools.autoflash import detect, errors, helper_protocol, openbeken, output, restart
from tools.autoflash import device as device_module
from tools.autoflash.device import Device as RealDevice

OFFLINE = urllib.error.URLError("timed out")
# The boot ids the helper says (restarting's "#3" and "#4" for Tasmota).
BOOT, NEXT_BOOT = "0a1b2c3d4e5f6071", "8192a3b4c5d6e7f8"
ANOTHER = (restart.ANOTHER_FIRMWARE, None)


class Clock:
    """The time module as device.py uses it, on the clock `clock` ([seconds])."""

    def __init__(self, clock):
        self.clock = clock

    def monotonic(self):
        return self.clock[0]

    def sleep(self, seconds):
        self.clock[0] += seconds


def restarting(gone=None, back=None, again=True, known=True, boots=("#3", "#4")):
    """What a Tasmota says (Device.boot) `t` seconds after it was asked to
    restart: on the boot "#3", up 300 s then; not answering from `gone`
    (None: never) until `back` (None: never back), then on the boot "#4", up
    from then - or, not `again`, on "#3" still (a Wi-Fi blip). Not `known`,
    it says neither. `boots`: the two boots, the helper's ids for the helper."""
    def at(t):
        if gone is not None and t >= gone and (back is None or t < back):
            return OFFLINE
        look = (boots[1], int(t - back)) if back is not None and again and t >= back else (boots[0], 300 + int(t))
        return look if known else (None, None)
    return at


def helper_restarting(**kwargs):
    """restarting, as the helper says it: its boot ids."""
    return restarting(boots=(BOOT, NEXT_BOOT), **kwargs)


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


class Helper(restart.Installer):
    """The helper on `clock` as the restart waits for it (restart.Installer),
    each look (Installer.look) what `at` (helper_restarting) has it say at
    the time it is asked: its boot id and uptime, or ANOTHER where a firmware
    the tool knows answers in its place."""

    def __init__(self, at, clock):
        super().__init__("192.0.2.77", timeout=10)
        self.at, self.clock = at, clock

    def look(self, timeout=None):
        look = self.at(self.clock[0])
        if look is OFFLINE:
            raise helper_protocol.NoAnswer("timed out")
        return look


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
        self.boot = 1   # the helper's start, another once restarted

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
            self.server.boot += 1 if ok else 0
            self.reply(200 if ok else 409, b"Restarting\n" if ok else b"not restarting\n")
            return
        ok = self.server.kind == "mover" and self.path == "/restart" and self.server.restarts
        self.reply(200 if ok else 404, b"Restarting" if ok else b"")

    def do_GET(self):
        self.server.asked.append(("GET", self.path))
        if self.server.kind == "helper" and self.path == "/status":
            self.reply(200, f"bridge {self.server.version}\nhome network: joined\n".encode())
        elif self.server.kind == "helper" and self.path == "/info":
            self.reply(200, f"bridge {self.server.version}\nboot id: {self.server.boot:016x}\nuptime: 5\n".encode())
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
                mock.patch.object(restart, "read_boot", return_value=boot), \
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
        with mock.patch.object(restart, "read_boot", return_value=("#3", 300)), \
                mock.patch.object(restart, "until_restarted", return_value=True) as waited, \
                on_clock(clock), mock.patch.object(output, "say"):
            self.assertTrue(restart.restart_tasmota(tasmota))
        self.assertEqual(waited.call_args.kwargs["since"], 0.0)

    def test_a_tasmota_not_asked_is_said_apart_from_one_not_back(self):
        # None, not False: its caller says nothing was asked (tasmota.rejoin).
        for said in (OSError("timed out"), {"Command": "Unknown"}):
            with self.subTest(said), mock.patch.object(restart, "read_boot", return_value=("#3", 300)), \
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


    def test_openbeken_by_its_boot(self):
        for running in ("openbeken", "interim", "readout"):
            with self.subTest(running), mock.patch.object(detect, "identify", return_value=running), \
                    mock.patch.object(restart, "restart_openbeken", return_value=True) as rebooted:
                self.assertTrue(restart.restart("192.0.2.77"))
            rebooted.assert_called_once_with("192.0.2.77", restart.restarting(running))

    def test_the_helper_is_restarted_as_a_power_cycle_would_never_leaving(self):
        # Plain POST /restart is the helper leaving for what the run wrote:
        # never asked here.
        device = self.serve("helper")
        self.assertTrue(self.run_restart(device, "installer"))
        self.assertEqual([asked for asked in device.asked if asked[0] == "POST"], [("POST", "/restart?again=1")])

    def helper(self, at, boot=(BOOT, 300)):
        """The helper (Helper) on `boot`, restarted, saying what `at`
        (helper_restarting) has it say: what restart.restart said, and the
        time it took."""
        clock = [0.0]
        with mock.patch.object(restart, "Installer", return_value=Helper(at, clock)), \
                mock.patch.object(restart, "read_boot", return_value=boot), \
                mock.patch.object(restart, "ask", return_value=True), \
                mock.patch.object(detect, "identify", return_value="installer"), \
                on_clock(clock), mock.patch.object(output, "say"), mock.patch.object(output, "log_only"):
            return restart.restart("192.0.2.77"), clock[0]

    def test_the_helper_back_within_seconds_is_told_by_its_boot(self):
        # Missing no two looks in a row, as Tasmota back as fast.
        said, took = self.helper(helper_restarting(gone=4, back=7))
        self.assertTrue(said)
        self.assertEqual(took, 9.0)
        said, _ = self.helper(helper_restarting(gone=2, back=3))
        self.assertTrue(said)

    def test_the_helper_on_the_same_boot_is_not_taken_as_restarted(self):
        # A Wi-Fi blip: two looks lost, back on the start it was on.
        said, took = self.helper(helper_restarting(gone=2, back=8, again=False))
        self.assertFalse(said)
        self.assertEqual(took, restart.GONE_WITHIN + restart.BACK_WAIT)
        # Never gone: let go once it had its time to.
        said, took = self.helper(helper_restarting())
        self.assertFalse(said)
        self.assertLess(took, restart.GONE_WITHIN + 6)

    def test_another_firmware_answering_is_the_helper_restarted(self):
        # What a power cut would start may be other than the helper: on an
        # ESP8266 before the helper wrote anything, Sonoff's, which stays up,
        # so it counts at its second look.
        def at(t):
            return OFFLINE if 2 <= t < 5 else ANOTHER if t >= 5 else (BOOT, 300)
        said, took = self.helper(at)
        self.assertTrue(said)
        self.assertEqual(took, 9.0, "another firmware at 6 s, again at 9 s")

    def test_another_firmware_at_one_look_alone_is_not_the_restart(self):
        # The helper's Wi-Fi down for a look while another device holds its
        # address, a lease having changed: back on the start it was on.
        def at(t):
            return ANOTHER if t == 6 else (BOOT, 300 + int(t))
        said, took = self.helper(at)
        self.assertFalse(said)
        self.assertEqual(took, restart.GONE_WITHIN + restart.BACK_WAIT, "a look not on its boot: waited out")
        # Nor two looks apart, a miss between them.
        said, _ = self.helper(lambda t: ANOTHER if t in (6, 12) else OFFLINE if t == 9 else (BOOT, 300 + int(t)))
        self.assertFalse(said)

    def test_another_firmware_is_one_this_tool_knows(self):
        # Where the helper does not answer, or answers /info as no helper
        # does - a 4xx among them - another firmware is what identify knows,
        # never anything answering: another device may hold the address.
        installer = restart.Installer("192.0.2.77")
        for gone in (helper_protocol.NoAnswer("gone"), helper_protocol.NotHelper("refused /info")):
            for said, found in (("sonoff", ANOTHER), ("tasmota", ANOTHER), (None, type(gone)),
                                ("installer", type(gone))):
                with self.subTest(said, gone=type(gone).__name__), \
                        mock.patch.object(helper_protocol.Helper, "boot", side_effect=gone), \
                        mock.patch.object(detect, "identify", return_value=said) as identified:
                    if isinstance(found, type):
                        with self.assertRaises(found):
                            installer.look(2.0)
                    else:
                        self.assertEqual(installer.look(2.0), found)
                    identified.assert_called_once_with("192.0.2.77", timeout=2.0)
        with mock.patch.object(helper_protocol.Helper, "boot", return_value=(BOOT, 300)), \
                mock.patch.object(detect, "identify") as identified:
            self.assertEqual(installer.look(), (BOOT, 300))
            identified.assert_not_called()

    def test_another_firmware_counts_at_the_second_look_in_a_row(self):
        clock = [0.0]
        looks = iter([ANOTHER, ANOTHER, (BOOT, 300), ANOTHER, OFFLINE, ANOTHER, ANOTHER])
        installer = Helper(lambda _t: next(looks), clock)
        with self.assertRaisesRegex(device_module.DeviceError, "at one look"):
            installer.boot()
        self.assertEqual(installer.boot(), ANOTHER)
        self.assertEqual(installer.boot(), (BOOT, 300))
        with self.assertRaises(device_module.DeviceError):
            installer.boot()
        with self.assertRaises(helper_protocol.NoAnswer):
            installer.boot()
        with self.assertRaises(device_module.DeviceError):
            installer.boot()
        self.assertEqual(installer.boot(), ANOTHER)

    def test_whether_it_answers_counts_another_firmware_as_its_boot_does(self):
        # The helper answers at once; another firmware at the second look in
        # a row, whether reachable or boot looks; a miss ends a run of them.
        clock = [0.0]
        looks = iter([(BOOT, 300), ANOTHER, ANOTHER, ANOTHER, OFFLINE, ANOTHER, (BOOT, 300), ANOTHER])
        installer = Helper(lambda _t: next(looks), clock)
        self.assertTrue(installer.reachable())
        self.assertFalse(installer.reachable(), "another firmware at one look")
        self.assertTrue(installer.reachable())
        self.assertEqual(installer.boot(), ANOTHER)
        self.assertFalse(installer.reachable(), "a look missed")
        with self.assertRaises(device_module.DeviceError):
            installer.boot()
        self.assertTrue(installer.reachable())
        self.assertFalse(installer.reachable())

    def test_a_helper_gone_is_back_only_at_two_looks_in_a_row_of_another_firmware(self):
        # Its boot unread: gone, then a firmware in its place - a Tasmota
        # given its address by a lease - answers once, then nothing: still
        # waited for. At two looks in a row, the restart has come.
        for another, restarted in ((1, False), (2, True)):
            with self.subTest(another=another):
                clock = [0.0]

                def at(t, another=another):
                    look = int((t - 10) // 3)   # the wait back's looks, 3 s apart, from 10 s
                    return (BOOT, 300) if t < 2 else ANOTHER if 0 <= look < another else OFFLINE
                with on_clock(clock), mock.patch.object(output, "log_only"):
                    said = restart.until_restarted(Helper(at, clock), (None, None), back=60.0)
                self.assertIs(said, restarted)

    def test_a_helper_gone_is_not_back_where_an_unknown_device_refuses_info(self):
        # Its boot unread: gone, then a device detect.identify does not know,
        # given its address, answers /info with a 4xx at every look - no
        # helper back, and no firmware that counts for its restart.
        clock = [0.0]

        class Refusing(Helper):
            def look(self, timeout=None):
                if self.clock[0] < 2:
                    return BOOT, 300
                if self.clock[0] < 10:
                    raise helper_protocol.NoAnswer("timed out")
                raise helper_protocol.NotHelper("192.0.2.77 refused /info, as no helper does: HTTP 404")
        with on_clock(clock), mock.patch.object(output, "log_only"):
            self.assertIs(restart.until_restarted(Refusing(None, clock), (None, None), back=60.0), False)
        self.assertGreaterEqual(clock[0], 60.0, "waited the whole time back")
        # The helper failing (a 500) is the helper there all the same.
        failing = Helper(lambda _t: (_ for _ in ()).throw(device_module.DeviceError("HTTP 500")), clock)
        self.assertTrue(failing.reachable())

    def test_its_boot_read_before_the_ask_is_the_helpers_own(self):
        clock = [0.0]
        self.assertEqual(Helper(lambda _t: (BOOT, 300), clock).started(), (BOOT, 300))
        with self.assertRaisesRegex(device_module.DeviceError, "another firmware did"):
            Helper(lambda _t: ANOTHER, clock).started()

    def test_a_helper_not_saying_its_boot_is_told_by_its_going(self):
        # One built before its boot id, answering /info without it: gone and
        # back, as before - a blip as long taken for a restart too.
        said, _ = self.helper(helper_restarting(gone=0, back=5, known=False), boot=(None, None))
        self.assertTrue(said)
        said, _ = self.helper(helper_restarting(gone=0, known=False), boot=(None, None))
        self.assertFalse(said)
        said, _ = self.helper(helper_restarting(known=False), boot=(None, None))
        self.assertFalse(said)

    def test_a_helper_whose_boot_cannot_be_read_is_asked_and_told_by_its_going(self):
        # A power cycle asked of the person is the last resort: asked, and
        # judged as a helper with no boot id is.
        clock = [0.0]
        helper = Helper(helper_restarting(gone=0, back=10), clock)   # gone through the reads, and after
        with mock.patch.object(Helper, "started", side_effect=helper_protocol.NoAnswer("timed out")), \
                mock.patch.object(restart, "Installer", return_value=helper), \
                mock.patch.object(restart, "ask", return_value=True) as asked, \
                mock.patch.object(detect, "identify", return_value="installer"), \
                on_clock(clock), mock.patch.object(output, "say"), mock.patch.object(output, "log_only") as logged:
            self.assertIs(restart.restart("192.0.2.77"), True)
        asked.assert_called_once()
        self.assertIn("Its boot was not read", logged.call_args_list[0].args[0])

    def test_the_helpers_boot_is_read_before_it_is_asked(self):
        device = self.serve("helper")
        seen = []
        read_boot = restart.read_boot
        with mock.patch.object(restart, "read_boot",
                               side_effect=lambda helper: seen.append(read_boot(helper)) or seen[-1]):
            self.assertTrue(self.run_restart(device, "installer"))
        self.assertEqual(seen, [(f"{1:016x}", 5)])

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
                        mock.patch.object(restart, "restart_openbeken") as rebooted:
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
        # Silent the whole wait: GONE_WITHIN + BACK_WAIT from the ask, in all.
        device = self.serve("mover")
        for back in (restart.BACK_WAIT, 0.0):
            clock = [0.0]
            with self.subTest(back=back), mock.patch.object(restart, "BACK_WAIT", back), \
                    mock.patch.object(detect, "identify",
                                      side_effect=lambda host, **_: "mover" if clock[0] == 0 else None), \
                    on_clock(clock), mock.patch.object(output, "say"), \
                    mock.patch.object(output, "log_only") as logged:
                self.assertIs(restart.restart(device.host), False)
            self.assertLessEqual(clock[0], restart.GONE_WITHIN + back + 3)
            self.assertGreaterEqual(clock[0], restart.GONE_WITHIN + back)
            self.assertIn("did not answer again", logged.call_args.args[0])


def openbeken_restarting(**kwargs):
    """restarting, as OpenBeken says it: its uptime alone."""
    return restarting(boots=(None, None), **kwargs)


class OpenBekenTests(unittest.TestCase):
    """OpenBeken restarted (restart_openbeken) as Tasmota and the helper are,
    by its boot: its uptime alone (openbeken.OpenBeken)."""

    def restart(self, at, reboot=None):
        """What restart_openbeken said of an OpenBeken whose /api/info says
        what `at` (openbeken_restarting) has it say at the time it is asked;
        the commands it was sent, the time it took and what was logged.
        `reboot`: what sending reboot raises, if anything."""
        clock, sent = [0.0], []

        def info(host, timeout=4.0):
            look = at(clock[0])
            if look is OFFLINE:
                return None
            return {"chipset": "BK7238", "build": "x", **({} if look[1] is None else {"uptime_s": look[1]})}

        def command(host, text, timeout=10.0):
            sent.append(text)
            if reboot is not None:
                raise reboot
            return ""
        with mock.patch.object(openbeken, "info", side_effect=info), \
                mock.patch.object(openbeken, "command", side_effect=command), \
                on_clock(clock), mock.patch.object(output, "say"), mock.patch.object(output, "log_only") as logged:
            said = restart.restart_openbeken("192.0.2.77")
        return said, sent, clock[0], [call.args[0] for call in logged.call_args_list]

    def test_back_within_seconds_is_told_by_its_uptime(self):
        said, sent, took, _ = self.restart(openbeken_restarting(gone=4, back=7))
        self.assertIs(said, True)
        self.assertEqual(sent, ["reboot"])
        self.assertEqual(took, 9.0)

    def test_one_that_had_only_just_restarted_is_told_by_the_time_since_it_was_asked(self):
        # A constructed case of what the emulator showed (docs/beken-research.md,
        # "OpenBeken's restart"): the interim firmware, just restarted by its
        # bootloader refusing ESPHome, up 5 s when asked; restarted again, up
        # longer than that by the time it answered, which an uptime compared
        # with the one before alone missed.
        def at(t):
            if t < 4:
                return None, 5 + int(t)
            return OFFLINE if t < 12 else (None, int(t - 6))
        said, _, _, _ = self.restart(at)
        self.assertIs(said, True)

    def test_a_blip_on_the_same_start_is_not_a_restart(self):
        # Gone for two looks, back with its uptime gone on: a Wi-Fi blip.
        said, _, took, logged = self.restart(openbeken_restarting(gone=2, back=8, again=False))
        self.assertIs(said, False)
        self.assertEqual(took, restart.GONE_WITHIN + restart.BACK_WAIT)
        self.assertIn("not seen back on another boot", logged[-1])

    def test_one_that_never_went_is_let_go_once_it_had_its_time_to(self):
        said, _, took, logged = self.restart(openbeken_restarting())
        self.assertIs(said, False)
        self.assertGreaterEqual(took, restart.GONE_WITHIN)
        self.assertLess(took, restart.GONE_WITHIN + 6)
        self.assertIn("same boot", logged[-1])

    def test_one_up_a_second_when_asked_is_told_by_the_time_since(self):
        # OpenBeken restarts 3 s after reboot answers (CMD_Restart), so its
        # new uptime is shorter than the time since by more than
        # restarted_since's margin, however short its uptime before.
        def at(t):
            if t < 3:
                return None, 1 + int(t)   # up 1 s when asked
            return OFFLINE if t < 5 else (None, int(t - 5))   # its scheduler started again at 5 s
        said, _, _, _ = self.restart(at)
        self.assertIs(said, True)

    def test_restarted_but_not_back_says_it_went_after_150_s(self):
        # GONE_WITHIN to go, then BACK_WAIT to come back, as Tasmota's restart.
        said, _, took, logged = self.restart(openbeken_restarting(gone=2))
        self.assertIs(said, False)
        self.assertEqual(took, restart.GONE_WITHIN + restart.BACK_WAIT)
        self.assertEqual(took, 150.0)
        self.assertIn("went, and did not answer again within 150s", logged[-1])

    def test_a_blip_and_a_lost_reboot_its_boot_unread_is_not_a_restart(self):
        # Not answering through the reads before the ask nor the ask itself,
        # then back on the start it was on, its uptime gone on: never
        # restarted, so the fetch after would go to a device still stuck.
        def at(t):
            return OFFLINE if t < 8 else (None, 300 + int(t))
        said, sent, took, logged = self.restart(at, reboot=OSError("timed out"))
        self.assertIs(said, False)
        self.assertEqual(sent, ["reboot"])
        self.assertLessEqual(took, restart.BOOT_READS * restart.BOOT_READ_AGAIN_AFTER + restart.GONE_WITHIN
                             + restart.BACK_WAIT)
        self.assertIn("uptime that went on", logged[-1])

    def test_one_whose_uptime_cannot_be_read_is_asked_and_told_by_its_going(self):
        # Not answering through the reads, then back: asked, and its going
        # and answering again taken for its restart, as a Tasmota's or the
        # helper's whose boot was not read.
        said, sent, _, logged = self.restart(openbeken_restarting(gone=0, back=10))
        self.assertIs(said, True)
        self.assertEqual(sent, ["reboot"])
        self.assertIn("Its boot was not read", logged[0])
        # Answering without its uptime: the same.
        said, sent, _, _ = self.restart(openbeken_restarting(gone=3, back=10, known=False))
        self.assertIs(said, True)
        self.assertEqual(sent, ["reboot"])
        said, _, _, _ = self.restart(openbeken_restarting(known=False))
        self.assertIs(said, False, "never gone")

    def test_reboot_unanswered_is_waited_for_all_the_same(self):
        # OpenBeken may restart before its answer comes.
        for lost in (OSError("timed out"), openbeken.http.client.RemoteDisconnected("closed"),
                     openbeken.CommandError("reboot: refused")):
            with self.subTest(lost):
                said, sent, _, _ = self.restart(openbeken_restarting(gone=4, back=7), reboot=lost)
                self.assertIs(said, True)
                self.assertEqual(sent, ["reboot"])

    def test_one_wanting_its_web_password_says_so_at_once(self):
        # Before it is asked: nothing sent, nothing waited.
        server = FakeOpenBeken()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        server.password = "made-up-pw-1"
        with mock.patch.object(restart.time, "sleep", side_effect=AssertionError("waited")), \
                mock.patch.object(device_module.time, "sleep", side_effect=AssertionError("waited")), \
                self.assertRaises(openbeken.NeedsPassword):
            restart.restart_openbeken(server.host)
        self.assertEqual(server.commands, [])
        # Back, asking for it: passed on, not waited out.

        def at(t):
            if t >= 4:
                raise openbeken.NeedsPassword("192.0.2.77", False)
            return None, 300 + int(t)
        with self.assertRaises(openbeken.NeedsPassword):
            self.restart(at)

    def test_against_openbekens_own_server(self):
        # reboot brings its uptime back down (FakeOpenBeken).
        server = FakeOpenBeken()
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        clock = [0.0]
        with on_clock(clock), mock.patch.object(output, "log_only"):
            self.assertIs(restart.restart_openbeken(server.host), True)
            self.assertEqual(server.commands, ["reboot"])
            server.restarts_on_reboot, server.uptime = False, 1000   # up all along
            self.assertIs(restart.restart_openbeken(server.host), False)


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
        tasmota = Tasmota(restarting(), [0.0])
        with mock.patch.object(Tasmota, "started_at", return_value="#3"), \
                mock.patch.object(Tasmota, "uptime_seconds", return_value=300):
            self.assertEqual(restart.read_boot(tasmota), ("#3", 300))
        self.assertEqual(restart.read_boot(Helper(helper_restarting(), [0.0])), (BOOT, 300))
        self.assertEqual(restart.read_boot(Helper(helper_restarting(known=False), [0.0])), (None, None),
                         "answered, saying neither")

    def test_a_boot_read_lost_is_read_again_a_few_times(self):
        clock = [0.0]
        with on_clock(clock):
            # Lost twice, then read.
            self.assertEqual(restart.read_boot(Helper(helper_restarting(gone=0, back=4), clock)), (NEXT_BOOT, 0))
            self.assertEqual(clock[0], 2 * restart.BOOT_READ_AGAIN_AFTER)
            clock[0] = 0.0
            tasmota = Tasmota(restarting(gone=0), clock)
            with mock.patch.object(output, "log_only"):
                with mock.patch.object(Tasmota, "started_at", side_effect=OSError("timed out")) as read:
                    self.assertEqual(restart.read_boot(tasmota), (None, None))
                self.assertEqual(read.call_count, restart.BOOT_READS)
                self.assertEqual(restart.read_boot(Helper(helper_restarting(gone=0), clock)), (None, None))
                self.assertEqual(restart.read_boot(Helper(lambda _t: ANOTHER, clock)), (None, None),
                                 "no helper's boot")

    def test_a_tasmota_whose_boot_cannot_be_read_back_on_its_uptime_is_not_restarted(self):
        # Its boot unread, gone for a blip, back on an uptime that went on:
        # not taken for a restart, as it was before (until_gone alone).
        clock = [0.0]
        tasmota = Tasmota(restarting(gone=0, back=8, again=False), clock)
        with mock.patch.object(Tasmota, "started_at", side_effect=OSError("timed out")), \
                on_clock(clock), mock.patch.object(output, "say"), mock.patch.object(output, "log_only") as logged:
            self.assertIs(restart.restart_tasmota(tasmota), False)
        self.assertEqual(tasmota.sent, ["Restart 1"])
        self.assertIn("uptime that went on", logged.call_args.args[0])
        # Back on a new start, its uptime shorter than the time since: restarted.
        clock = [0.0]
        tasmota = Tasmota(restarting(gone=0, back=8), clock)
        with mock.patch.object(Tasmota, "started_at", side_effect=OSError("timed out")), \
                on_clock(clock), mock.patch.object(output, "say"), mock.patch.object(output, "log_only"):
            self.assertIs(restart.restart_tasmota(tasmota), True)

    def test_a_tasmota_on_a_new_address_its_boot_unread_is_followed_there(self):
        # Its address changed as it restarted: found at the new one, as
        # wait_for_reboot finds it, not looked for at the old one until the
        # wait ends.
        clock = [0.0]

        class Moved(RealDevice):
            def __init__(self):
                super().__init__("192.0.2.77", follow=lambda: "192.0.2.88" if clock[0] >= 5 else None)

            def reachable(self, timeout=3.0):
                return clock[0] < 3 if self.host == "192.0.2.77" else clock[0] >= 8

            def boot(self, timeout=None):
                if not self.reachable():
                    raise OFFLINE
                return None, 300 + int(clock[0]) if self.host == "192.0.2.77" else int(clock[0] - 8)
        moved = Moved()
        with on_clock(clock), mock.patch.object(output, "log_only"):
            self.assertIs(restart.until_restarted(moved, (None, None), back=120.0, since=0.0), True)
        self.assertEqual(moved.host, "192.0.2.88")
        self.assertLess(clock[0], 20)

    def test_an_answer_saying_nothing_after_going_is_no_restart(self):
        # Its boot unread, gone for a blip, then answering without saying
        # its uptime (a DeviceError), never restarted: answering alone is
        # no restart where its firmware says an uptime, as with its boot read.
        clock = [0.0]

        def at(t):
            if 2 <= t < 10:
                return OFFLINE
            if t >= 10:
                raise device_module.DeviceError("answers without saying")
            return "#3", 300 + int(t)
        with on_clock(clock), mock.patch.object(output, "log_only") as logged:
            self.assertIs(restart.until_restarted(Tasmota(at, clock), (None, None), since=0.0), False)
        self.assertEqual(clock[0], restart.GONE_WITHIN + restart.BACK_WAIT)
        self.assertIn("saying none", logged.call_args.args[0])

    def test_a_helper_going_has_no_boot_read(self):
        # Its uptime tells nothing (Helper.uptime_starts_again): only its
        # going and answering again, its boot never read while it goes.
        clock = [0.0]
        helper = Helper(helper_restarting(gone=4, back=8), clock)
        with mock.patch.object(Helper, "boot", side_effect=AssertionError("its boot read")), \
                on_clock(clock), mock.patch.object(output, "log_only"):
            self.assertIs(restart.until_restarted(helper, (None, None), back=60.0, since=0.0), True)

    def test_a_helper_its_boot_unread_is_back_at_its_first_answer_its_boot_never_read(self):
        # As before the uptime was judged: a boot look lost after it answered
        # cannot keep it waiting.
        clock = [0.0]
        helper = Helper(helper_restarting(), clock)
        with mock.patch.object(Helper, "boot", side_effect=AssertionError("its boot read")), on_clock(clock):
            self.assertIs(restart.back_after_going(helper, 0.0, 120.0), True)
        self.assertEqual(clock[0], 0.0)

    def test_a_helper_whose_uptime_goes_on_across_a_restart_its_boot_unread_is_told_by_its_going(self):
        # Seen in the ESP32-C3 emulator: its uptime went on across a restart
        # (Helper.uptime_starts_again), so its uptime tells nothing there.
        clock = [0.0]
        helper = Helper(helper_restarting(gone=0, back=8, again=False), clock)
        with on_clock(clock), mock.patch.object(output, "log_only"):
            self.assertIs(restart.until_restarted(helper, (None, None), back=60.0), True)

    def test_a_tasmota_whose_boot_cannot_be_read_is_asked_and_told_by_its_going(self):
        # As before boots were read: gone and back is its restart.
        clock = [0.0]
        tasmota = Tasmota(restarting(gone=0, back=10, known=False), clock)
        with mock.patch.object(Tasmota, "started_at", side_effect=OSError("timed out")), \
                on_clock(clock), mock.patch.object(output, "say"), mock.patch.object(output, "log_only"):
            self.assertIs(restart.restart_tasmota(tasmota), True)
        self.assertEqual(tasmota.sent, ["Restart 1"])


if __name__ == "__main__":
    unittest.main()

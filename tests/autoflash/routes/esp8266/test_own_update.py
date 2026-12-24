"""An image given to an ESP8266's Tasmota as its own update from this
computer (routes/esp8266/own_update.py): a stand-in of Tasmota that fetches
from the real server as Tasmota 16.0.0 was seen to in the emulator - its
tries again, its MD5 check, its OtaUrl read afresh for each."""
import contextlib
import hashlib
import http.client
import re
import socket
import struct
import threading
import time
import unittest
import urllib.parse
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import device as tasmota_device, errors, failures, firewall, handover, join, output
from tools.autoflash.routes import resend, source
from tools.autoflash.routes.esp8266 import own_update
from tools.autoflash.routes.espressif import images as espressif_images
from tools.espressif import esp8266_tasmota

IMAGE = b"\xe9" + bytes(range(256)) * 1200   # about the installer's size
FILE = "autoflash-installer.bin"
OWNERS_URL = "http://192.0.2.9/mine/tasmota.bin.gz"
DEFAULT = "http://ota.example/default.bin.gz"   # the address an official build is built with
MAC = "12:34:56:ab:cd:ef"
TRIES = 9   # Tasmota 16.0.0's, seen in the emulator


class State(dict):
    """A run's state: its inputs and captures."""

    def __init__(self, **inputs) -> None:
        super().__init__(inputs)
        self.data = {"captures": {}}

    def input(self, key, default=None):
        return self.get(key, default)

    def set_input(self, key, value):
        self[key] = value

    def capture(self, key, value):
        self.data["captures"][key] = value


class FetchingTasmota:
    """Tasmota told `Upgrade 1`, trying its OtaUrl TRIES times, `pause` apart,
    each a request of its own; `installed`, each image it took, with the MD5
    it was given or with none, after which it runs on as that. `faults`, for
    each request in turn, how it goes: "cut" closes half way, "deaf" does,
    and answers nothing for `deaf_for` seconds after, as its wait for the
    rest has it, "hangs" takes it all and goes silent, "minimal" finds no
    room; "ok" and any past them, as it comes. `heard`, the commands in the
    order they came."""

    host = "127.0.0.1"

    def __init__(self, url: str = OWNERS_URL, faults: tuple[str, ...] = (), pause: float = 0.02,
                 deaf_for: float = 0.3) -> None:
        self.url, self.faults, self.pause, self.deaf_for = url, list(faults), pause, deaf_for
        self.boots, self.uptime, self.free = 5, 100, 352
        self.heard: list[str] = []
        self.asked: list[str] = []
        self.installed: list[bytes] = []
        self.deaf_until = 0.0
        self.reach = True
        self.answers: dict[str, object] = {}
        self.restarts = True
        self.built_with = DEFAULT
        self.updating = threading.Event()   # cleared: its tries end, as a restart ends them

    def command(self, text: str, timeout: float | None = None):
        if time.monotonic() < self.deaf_until:
            time.sleep(0.02)
            raise socket.timeout("made-up timeout")
        self.heard.append(text)
        name, _, value = text.partition(" ")
        if text in self.answers:
            answer = self.answers[text]
            if isinstance(answer, BaseException):
                raise answer
            return answer
        if name == "OtaUrl":
            if value:   # with none it only says what it has: no command empties it
                self.url = self.built_with if value == own_update.DEFAULT_URL else value
            return {"OtaUrl": self.url}
        if text == "Upgrade 1":
            self.update()
            return {"Upgrade": f"Version 16.0.0(release-tasmota) from {self.url}"}
        if text == "Restart 1":
            if self.restarts:
                self.restart()
            return {"Restart": "Restarting"}
        if text == "Status 1":
            return {"StatusPRM": {"Uptime": f"0T00:{self.uptime // 60:02d}:{self.uptime % 60:02d}",
                                  "BootCount": self.boots}}
        if text == "Status 4":
            return {"StatusMEM": {"Free": self.free}}
        raise AssertionError(text)

    def uptime_seconds(self):
        if time.monotonic() < self.deaf_until:
            time.sleep(0.02)
            raise socket.timeout("made-up timeout")
        return self.uptime

    def restart(self) -> None:
        self.updating.clear()
        self.boots += 1
        self.deaf_until = 0.0

    def update(self) -> None:
        self.updating = updating = threading.Event()
        updating.set()
        threading.Thread(target=self.tries, args=(updating,), daemon=True).start()

    def tries(self, updating: threading.Event) -> None:
        minimal = False
        for attempt in range(TRIES):
            time.sleep(self.pause)
            if not updating.is_set():
                return
            url = self.url + (".gz" if attempt >= 5 else "")   # read afresh each time
            if minimal:
                url = re.sub(r"-\w+(\.\w+)$", r"-minimal\1", url)
            self.asked.append(url)
            with contextlib.suppress(OSError, http.client.HTTPException):
                fault = self.faults.pop(0) if self.faults else "ok"
                if self.fetch(url, fault):
                    return
                minimal = fault == "minimal"

    def fetch(self, url: str, fault: str) -> bool:
        if not self.reach:
            return False
        at = urllib.parse.urlsplit(url)
        if at.hostname != self.host:
            self.installed.append(b"another's, unchecked")
            return True
        with socket.socket() as sock:
            # Little taken ahead of what it reads, as a chip with little
            # memory: a transfer it cuts is cut on this computer too.
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 8192)
            sock.settimeout(5)
            sock.connect((at.hostname, at.port))
            sock.sendall(f"GET {at.path} HTTP/1.0\r\nx-ESP8266-STA-MAC: {MAC.upper()}\r\n\r\n".encode())
            reply = http.client.HTTPResponse(sock)
            reply.begin()
            size = int(reply.headers["Content-Length"])
            if reply.status != 200:
                return False
            if fault in ("cut", "deaf", "minimal"):
                reply.read(size // 2 if fault != "minimal" else 1)
                if fault == "deaf":
                    self.deaf_until = time.monotonic() + self.deaf_for
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
                return False
            body = reply.read()
            if fault == "hangs":
                time.sleep(2 * own_update.STALL)
                return False
            given = reply.headers[own_update.MD5_HEADER]
            if given is not None and given != hashlib.md5(body).hexdigest():
                return False
        self.installed.append(body)
        return True


class OwnUpdateTestCase(unittest.TestCase):
    """A run at L2 or W2 with a FetchingTasmota, the waits cut short."""

    def setUp(self):
        self.said, self.told, self.events = [], [], []
        for patch in (
                mock.patch.multiple(own_update, FETCH_WITHIN=2.0, STALL=1.0, ASKS_AGAIN_WITHIN=0.3, ASK_EVERY=0.05,
                                    ASK_AGAIN_EVERY=0.02, LOOK_EVERY=0.01, GIVE_BACK_WITHIN=2.0),
                mock.patch.object(output, "say", side_effect=self.said.append),
                mock.patch.object(output, "tell", side_effect=self.told.append),
                mock.patch.object(output, "event", side_effect=lambda name, **f: self.events.append((name, f))),
                # Any free port: tests run side by side.
                mock.patch.object(firewall, "choose_port", side_effect=lambda *_: self.order("port") or 0),
                mock.patch.object(firewall, "ensure_firewall"),
                mock.patch.object(firewall, "firewall_hint", return_value=["the firewall"]),
                mock.patch.object(firewall.prompts, "section"),
                mock.patch.object(own_update.espressif_tasmota, "restart_after_upload", side_effect=self.restart)):
            patch.start()
            self.addCleanup(patch.stop)

    def order(self, what: str) -> None:
        self.device.heard.append(what)

    def restart(self, _ctx) -> bool:
        self.device.command("Restart 1")
        return self.device.restarts

    def begin(self, device: FetchingTasmota, **inputs) -> None:
        self.device = device
        self.addCleanup(device.updating.clear)
        self.ctx = SimpleNamespace(device=device, listen_ip=lambda: "127.0.0.1", finder=mock.Mock(),
                                   state=State(device_ip="127.0.0.1", device_mac=MAC, **inputs))

    def send(self, **options):
        """own_update.sent: what it returned or raised."""
        taker = own_update.taker(self.ctx, "Tasmota", "the installer", resend.RUNS_AS_BEFORE)
        try:
            return own_update.sent(self.ctx, "L2", taker, FILE, IMAGE, self.started, **options)
        except (errors.Abort, KeyboardInterrupt) as exc:
            return exc

    def started(self):
        return "the installer" if self.device.installed else None

    def counted(self) -> dict:
        return self.ctx.state.input(own_update.UPDATES)


class SentTests(OwnUpdateTestCase):
    def test_taken_it_is_the_image_checked_against_its_md5(self):
        self.begin(FetchingTasmota())
        self.assertEqual(self.send(), ("the installer", 1))
        self.assertEqual(self.device.installed, [IMAGE])
        self.assertEqual(self.counted(), {"step": "L2", "refused": 0, "never_fetched": 0})
        self.assertEqual(len(self.device.asked), 1)
        # Kept for the caller: put back by W2, dropped by L2.
        self.assertEqual(self.ctx.state.input(own_update.KEPT_URL), OWNERS_URL)
        self.assertRegex(self.device.url, own_update.OURS)
        shares = [fields["percent"] for name, fields in self.events if name == "moved" and fields["what"] == FILE]
        self.assertEqual((shares[0], shares[-1]), (output.MOVED_STEP, 100))
        began = self.events.index(("phase", {"phase": "fetching"}))
        first = next(at for at, (name, _) in enumerate(self.events) if name == "moved")
        self.assertLess(began, first)
        # The port it is fetched from, by which the fault suites change this transfer alone.
        self.assertIn(f":{self.events[first][1]['port']}/", self.device.asked[0])

    def test_an_image_spoilt_on_its_way_is_refused_then_sent_again(self):
        self.begin(FetchingTasmota())
        with mock.patch.multiple(espressif_images, SPOIL_STEP="L2", SPOIL_TIMES=1):
            self.assertEqual(self.send(), ("the installer", 2))
        self.assertEqual(self.device.installed, [IMAGE])   # never the spoilt one
        self.assertIn("    Tasmota refused the installer (it had all of it, and asked for it again): restarting it "
                      "and sending again (2 of 3).", self.told)
        # Each send at an address of its own.
        self.assertEqual(len({url for url in self.device.asked if not url.endswith(".gz")}), 2)

    def test_spoilt_every_time_it_stops_with_tasmota_and_its_address_as_they_were(self):
        self.begin(FetchingTasmota())
        with mock.patch.multiple(espressif_images, SPOIL_STEP="L2", SPOIL_TIMES=99):
            stopped = self.send()
        self.assertIsInstance(stopped, resend.GaveUp)
        self.assertEqual(str(stopped), "Tasmota did not take the installer, sent 3 times, refusing it the last (it had "
                                       "all of it, and asked for it again). It runs as it did before")
        self.assertEqual(failures.classify(str(stopped)), "not-taken")
        self.assertEqual((self.device.installed, self.device.url), ([], OWNERS_URL))
        self.assertIsNone(self.ctx.state.input(own_update.KEPT_URL))
        self.assertEqual(self.device.heard.count("Restart 1"), resend.SENDS)   # by the loop alone
        self.assertEqual(self.counted(), {"step": "L2", "refused": resend.SENDS, "never_fetched": 0})

    def test_the_md5_given_is_the_good_images_in_lower_case(self):
        # Cores before 2.7 compare it as text (docs/espressif-research.md).
        self.begin(FetchingTasmota())
        update = own_update.Update(self.ctx, "L2", mock.Mock(), FILE, IMAGE, lambda _room: "")
        with mock.patch.multiple(espressif_images, SPOIL_STEP="L2", SPOIL_TIMES=1), \
                update.serving(("127.0.0.1", 0), "x") as server:
            self.assertEqual(server.headers, {"x-MD5": hashlib.md5(IMAGE).hexdigest()})
            self.assertNotEqual(server.files["x"], IMAGE)

    def test_cut_part_way_it_is_sent_again_without_a_look_for_it(self):
        self.begin(FetchingTasmota(faults=("cut",)))
        looked = []
        self.started = lambda: looked.append(1) or ("the installer" if self.device.installed else None)
        self.assertEqual(self.send(), ("the installer", 2))
        self.assertEqual(len(looked), 1)
        self.assertEqual(self.counted()["refused"], 0)   # cut is not refused
        self.assertRegex("\n".join(self.told), r"Tasmota did not get all of the installer \([\d,]+ of [\d,]+ bytes "
                                               r"sent\): restarting it and sending again \(2 of 3\)")

    def test_cut_a_tasmota_that_answers_nothing_is_waited_for_before_its_restart(self):
        # Seen in the emulator: asked at once, its restart went unanswered,
        # and the person was told to switch the device off and on.
        self.begin(FetchingTasmota(faults=("deaf",), pause=0.35, deaf_for=0.6))
        self.device.restart = mock.Mock(side_effect=lambda: self.assertGreaterEqual(
            time.monotonic(), self.device.deaf_until) or FetchingTasmota.restart(self.device))
        self.assertEqual(self.send(), ("the installer", 2))
        self.device.restart.assert_called_once()
        self.assertIn("wait", [name for name, _ in self.events])

    def test_a_tasmota_that_is_off_is_not_waited_for_as_long_as_one_that_is_blocked(self):
        for held, waited in ((0, own_update.GONE_WITHIN), (1, own_update.BLOCKED_WITHIN)):
            with self.subTest(held=held):
                self.begin(FetchingTasmota())
                self.device.uptime_seconds = mock.Mock(side_effect=OSError("made-up: no route"))
                clock = [0.0]
                with mock.patch.object(own_update.time, "sleep", side_effect=lambda s: clock.__setitem__(
                        0, clock[0] + max(s, 1.0))), \
                        mock.patch.object(own_update.time, "monotonic", side_effect=lambda: clock[0]), \
                        mock.patch.object(tasmota_device, "held_requests", return_value=held), \
                        mock.patch.object(own_update, "ASK_EVERY", 10.0):
                    own_update.until_unblocked(self.ctx, "Tasmota")
                self.assertAlmostEqual(clock[0], waited, delta=2)
                # Asked little: an emulated one asked several times a second crashed.
                self.assertLessEqual(self.device.uptime_seconds.call_count, waited / 10 + 1)

    def test_all_sent_and_then_silent_it_may_have_been_taken_so_is_looked_for(self):
        self.begin(FetchingTasmota(faults=("hangs",)))
        with mock.patch.object(own_update, "STALL", 0.2):
            self.assertEqual(self.send(), ("the installer", 2))
        self.assertIn("    The upload's answer did not come (all of it was sent, then Tasmota went silent): Tasmota may "
                      "have taken it.", self.said)

    def test_never_fetched_it_stops_once_saying_what_keeps_it_from_this_computer(self):
        self.begin(FetchingTasmota(pause=0.3))
        self.device.reach = False
        with mock.patch.object(own_update, "FETCH_WITHIN", 0.5):
            stopped = self.send()
        self.assertRegex(str(stopped), r"^the device fetched 0 of [\d,]+ bytes: Tasmota never reached this computer to "
                                       r"ask for the installer\..* It runs as it did before$")
        self.assertEqual(failures.classify(str(stopped)), "upload-cut")
        firewall.prompts.section.assert_called_once_with("The firmware was not delivered", ["the firewall"])
        self.assertEqual(self.device.heard.count("Upgrade 1"), 1)
        self.assertEqual(self.counted(), {"step": "L2", "refused": 0, "never_fetched": 1})
        # Still trying as it gave up: restarted before the address went back.
        self.assertEqual((self.device.url, self.device.installed), (OWNERS_URL, []))
        self.assertLess(self.device.heard.index("Restart 1"), self.device.heard.index(f"OtaUrl {OWNERS_URL}"))

    def test_another_device_at_its_address_is_not_said_to_be_the_firewall(self):
        self.begin(FetchingTasmota())
        self.ctx.state["device_mac"] = "12:34:56:00:00:01"
        with mock.patch.object(own_update, "FETCH_WITHIN", 0.3):
            self.assertRegex(str(self.send()), "from its address was another device")
        firewall.prompts.section.assert_not_called()

    def test_with_too_little_room_nothing_is_sent(self):
        self.begin(FetchingTasmota())
        self.device.free = len(IMAGE) // 1024   # rounded down: short of it
        stopped = self.send(no_room=lambda room: f". Room {room}")
        self.assertEqual(str(stopped), "the installer cannot be installed on this device as Tasmota's own update, which "
                                       f"has too little room for it. Nothing was sent to it. Room {self.device.free * 1024}")
        self.assertEqual(self.device.heard, ["Status 4"])
        self.assertNotEqual(failures.classify(str(stopped)), "other")

    def test_one_that_asks_for_its_minimal_build_has_no_room(self):
        # Its room not said first; what is dropped at once looks like a cut.
        self.begin(FetchingTasmota(faults=("minimal",)))
        self.device.answers["Status 4"] = {"Command": "Unknown"}
        stopped = self.send(no_room=lambda room: f". Room {room}")
        self.assertRegex(str(stopped), "it asked for its minimal build instead.* It runs as it did before. Room None$")
        self.assertEqual((self.device.url, self.device.installed), (OWNERS_URL, []))

    def test_one_that_asks_for_it_with_room_enough_refused_the_image(self):
        # Tasmota asks for it after "wrong flash size" too, which the image's first bytes, changed on their way, say.
        self.begin(FetchingTasmota(faults=("minimal",)))
        self.assertEqual(self.send(), ("the installer", 2))
        self.assertEqual(self.counted(), {"step": "L2", "refused": 1, "never_fetched": 0})

    def test_reached_on_its_later_tries_alone_it_is_not_taken_for_another_device(self):
        self.begin(FetchingTasmota())
        fetch, tries = self.device.fetch, []

        def late(url, fault):
            tries.append(url)
            return fetch(url, fault) if url.endswith(own_update.LATER) else False
        self.device.fetch = late
        with mock.patch.object(own_update, "FETCH_WITHIN", 0.5):
            stopped = str(self.send())
        self.assertTrue(tries[-1].endswith(own_update.LATER))
        self.assertRegex(stopped, "^the device fetched 0 of .*only on its later tries")
        self.assertEqual(failures.classify(stopped), "upload-cut")
        self.assertNotIn("another device", stopped)
        self.assertEqual(self.counted()["never_fetched"], 1)

    def test_no_port_free_stops_before_tasmota_is_told_anything(self):
        self.begin(FetchingTasmota())
        firewall.choose_port.side_effect = errors.Abort("ports are all in use on this computer")
        self.assertIn("in use", str(self.send()))
        self.assertNotIn("Upgrade 1", self.device.heard)
        self.assertEqual([text for text in self.device.heard if own_update.FOLDER in text], [])

    def test_an_address_not_taken_as_sent_stops_before_the_update(self):
        self.begin(FetchingTasmota())
        command = self.device.command
        self.device.command = lambda text, timeout=None: {"OtaUrl": "http://192.0.2.1/cut"} \
            if own_update.FOLDER in text else command(text, timeout)
        self.assertRegex(str(self.send()), "did not take the address")
        self.assertNotIn("Upgrade 1", self.device.heard)

    def test_an_update_from_elsewhere_is_stopped_by_a_restart_at_once(self):
        self.begin(FetchingTasmota())
        self.device.answers["Upgrade 1"] = {"Upgrade": "Version 16.0.0 from http://192.0.2.1/another.bin"}
        self.assertRegex(str(self.send()), "did not take the command to fetch")
        self.assertIn("Restart 1", self.device.heard)
        self.assertEqual(self.device.url, OWNERS_URL)

    def test_an_answer_to_the_update_lost_is_judged_by_whether_it_comes(self):
        self.begin(FetchingTasmota())
        command = self.device.command

        def lost(text, timeout=None):
            answer = command(text, timeout)
            if text == "Upgrade 1":
                raise socket.timeout("made-up timeout")
            return answer
        self.device.command = lost
        self.assertEqual(self.send(), ("the installer", 1))

    def test_a_web_password_wanted_is_asked_for_before_anything_changes(self):
        self.begin(FetchingTasmota())
        self.device.answers["Status 4"] = self.device.answers["OtaUrl"] = tasmota_device.NeedsPassword("127.0.0.1", False)
        self.assertIsInstance(self.send(), errors.Locked)
        self.assertEqual(self.device.url, OWNERS_URL)


class TakenTests(OwnUpdateTestCase):
    """Once Tasmota has the image and answers no more, nothing is asked of it,
    nor its page named: what runs there now is what it was sent. One ask
    lost looks the same, so its address is said, in words true of either."""

    def assert_left_alone(self, stopped, what):
        self.assertIsInstance(stopped, what)
        self.assertEqual(self.device.installed, [IMAGE])
        self.assertNotIn("Restart 1", self.device.heard)
        said, = [text for text in self.told if "address" in text]
        self.assertRegex(said, f"^    If the device still runs Tasmota, .*was {re.escape(OWNERS_URL)}, .*run this again"
                               f".*, or, to stay on Tasmota, .*press Restart there, then set OTA Url .* to {OWNERS_URL}\\.$")
        self.assertNotIn(("wait", {"wait": "ota-url"}), self.events)   # which holds Ctrl-C off
        self.assertEqual(self.ctx.state.input(own_update.KEPT_URL), OWNERS_URL)   # for the next run

    def unseen(self):
        self.device.deaf_until = time.monotonic() + 60
        raise resend.Unseen("made-up: neither answers")

    def test_taken_and_the_installer_not_seen(self):
        self.begin(FetchingTasmota())
        self.started = self.unseen
        with mock.patch.object(output, "private") as private:
            self.assert_left_alone(self.send(), resend.Unseen)
        private.assert_called_once_with(OWNERS_URL, "ota-url")   # shown, not logged

    def test_an_address_that_was_empty_or_never_known_is_said_so(self):
        left = "http://192.0.2.5:8088/autoflash/0123456789abcdef/x.bin"   # a killed run's
        for url, was in (("", "empty"), (left, "the one it was built with")):
            with self.subTest(was):
                self.told.clear()
                self.begin(FetchingTasmota(url=url))
                self.started = self.unseen
                with mock.patch.object(own_update.Update, "gone", True), \
                        mock.patch.object(source, "device_runs", return_value=iter(())):
                    self.assertIsInstance(self.send(), resend.Unseen)
                self.assertRegex(self.told[-1], f"which was {was}, is yet to be put back.* then type OtaUrl 1 in its console")

    def test_taken_and_ctrl_c_as_its_own_network_is_asked_to_be_joined(self):
        self.begin(FetchingTasmota())
        self.started = self.unseen
        self.assert_left_alone(self.send(otherwise=mock.Mock(side_effect=KeyboardInterrupt)), KeyboardInterrupt)

    def test_ctrl_c_as_it_is_watched_for_asking_again(self):
        self.begin(FetchingTasmota())
        real = own_update.wait_until

        def stopped(probe, within, every, **named):
            if within == own_update.ASKS_AGAIN_WITHIN:
                self.device.deaf_until = time.monotonic() + 60
                raise KeyboardInterrupt
            return real(probe, within, every, **named)
        with mock.patch.object(own_update, "wait_until", side_effect=stopped):
            self.assert_left_alone(self.send(), KeyboardInterrupt)

    def test_not_taken_after_all_it_has_its_address_given_back(self):
        for still in ("seen on every send", "answering once the run is stopped"):
            with self.subTest(still):
                self.begin(FetchingTasmota())
                fetch = self.device.fetch
                self.device.fetch = lambda url, fault, fetch=fetch: fetch(url, fault) and self.device.installed.clear() is None
                if still == "seen on every send":
                    self.assertIsInstance(self.send(), resend.GaveUp)
                else:
                    self.started = mock.Mock(side_effect=KeyboardInterrupt)
                    self.assertIsInstance(self.send(), KeyboardInterrupt)
                self.assertEqual(self.device.url, OWNERS_URL)
                self.assertIsNone(self.ctx.state.input(own_update.KEPT_URL))

    def test_one_ask_lost_is_put_back_by_the_next_run(self):
        self.begin(FetchingTasmota())
        fetch = self.device.fetch
        self.device.fetch = lambda url, fault: fetch(url, fault) and self.device.installed.clear() is None
        self.started = mock.Mock(side_effect=KeyboardInterrupt)
        with mock.patch.object(own_update, "still_there", return_value=False):
            self.assertIsInstance(self.send(), KeyboardInterrupt)
        self.assertNotEqual(self.device.url, OWNERS_URL)
        self.assertIn(OWNERS_URL, self.told[-1])
        self.assertIsInstance(self.send(), KeyboardInterrupt)
        self.assertEqual(self.device.url, OWNERS_URL)

    def test_refused_then_silent_after_its_restart_its_address_is_put_back(self):
        # It asked again, so runs on: not taken for gone, though it does not answer as the run stops.
        self.begin(FetchingTasmota())
        with mock.patch.multiple(espressif_images, SPOIL_STEP="L2", SPOIL_TIMES=99), \
                mock.patch.object(resend, "restarted", side_effect=resend.GaveUp("made-up: not back")), \
                mock.patch.object(own_update, "still_there", return_value=False):
            self.assertIsInstance(self.send(), resend.GaveUp)
        self.assertEqual(self.device.url, OWNERS_URL)

    def test_seen_to_run_on_then_silent_its_address_is_not_left_unsaid(self):
        self.begin(FetchingTasmota())
        looks = []

        def still():
            looks.append(1)
            if len(looks) == resend.SENDS:
                self.device.deaf_until = time.monotonic() + 60
        self.started = still
        with mock.patch.object(own_update, "GIVE_BACK_WITHIN", 0.3):
            self.assertIsInstance(self.send(), resend.GaveUp)
        self.assertRegex(self.told[-1], "address could not be put back yet")


class AddressPutBackTests(OwnUpdateTestCase):
    """The person's OtaUrl goes back only on a Tasmota restarted since it was
    last told to update: put back sooner, its next try fetched and installed
    that build, unchecked (seen in the emulator)."""

    def assert_put_back_after_its_restart(self):
        heard = self.device.heard
        last_update = len(heard) - 1 - heard[::-1].index("Upgrade 1")
        self.assertIn("Restart 1", heard[last_update:heard.index(f"OtaUrl {OWNERS_URL}")])
        self.assertEqual((self.device.url, self.device.installed), (OWNERS_URL, []))
        self.assertIsNone(self.ctx.state.input(own_update.KEPT_URL))

    def test_ctrl_c_as_it_fetches_puts_it_back_after_a_restart(self):
        self.begin(FetchingTasmota(pause=0.1))
        with mock.patch.object(own_update.Update, "transfer", side_effect=KeyboardInterrupt):
            self.assertIsInstance(self.send(), KeyboardInterrupt)
        self.assert_put_back_after_its_restart()

    def test_an_uptime_fallen_behind_is_not_taken_for_a_restart(self):
        # Blocked by an update, Tasmota's clock fell minutes behind in the
        # emulator, an uptime shorter than the time since; no boot counted.
        self.begin(FetchingTasmota())
        self.device.uptime = tasmota_device.BOOT_COUNTED_AFTER
        self.assertTrue(own_update.restarted_since(self.ctx, self.device.boots, 1.0))
        self.assertEqual(self.device.heard, ["Status 1", "Restart 1", "Status 1"])

    def test_one_never_seen_to_restart_keeps_this_tools_and_the_person_is_told(self):
        self.begin(FetchingTasmota(pause=0.1))
        self.device.restarts = False
        with mock.patch.object(own_update.Update, "transfer", side_effect=KeyboardInterrupt), \
                mock.patch.object(own_update, "GIVE_BACK_WITHIN", 0.3), \
                mock.patch.object(output, "private") as private:
            self.send()
        self.assertNotIn(f"OtaUrl {OWNERS_URL}", self.device.heard)
        self.assertEqual(self.ctx.state.input(own_update.KEPT_URL), OWNERS_URL)   # for the next run
        self.assertRegex(self.told[-1], f"could not be put back.*press Restart there, then.*{re.escape(OWNERS_URL)}")
        # It may only be waiting for a cut transfer's rest: never told to cut its power for that.
        self.assertNotRegex(self.told[-1], output.SWITCH_OFF_AND_ON)
        private.assert_called_once_with(OWNERS_URL, "ota-url")

    def test_one_just_restarted_is_looked_at_again_not_restarted_twice(self):
        self.begin(FetchingTasmota())
        uptimes = iter([1, 5, 9])

        def boots(_ctx):
            up = next(uptimes, None)
            return (5, up) if up is not None else (6, 12)
        with mock.patch.object(own_update, "boots", side_effect=boots):
            self.assertTrue(own_update.restarted_since(self.ctx, 5, 1.0))
        self.assertEqual(self.device.heard, [])

    def test_one_wanting_its_password_is_not_waited_out(self):
        self.begin(FetchingTasmota())
        self.device.command = mock.Mock(side_effect=tasmota_device.NeedsPassword("127.0.0.1", False))
        self.assertFalse(own_update.restarted_since(self.ctx, 5, 60.0))
        self.device.command.assert_called_once()

    def test_with_no_boot_count_known_it_is_not_put_back_on_a_guess(self):
        self.begin(FetchingTasmota())
        self.assertFalse(own_update.restarted_since(self.ctx, None, 1.0))

    def test_an_address_a_killed_run_left_is_never_kept_as_the_persons(self):
        left = "http://192.0.2.5:8088/autoflash/0123456789abcdef/tasmota.bin.gz"
        for kept, back in ((None, DEFAULT), (OWNERS_URL, OWNERS_URL)):
            with self.subTest(kept=kept):
                self.begin(FetchingTasmota(url=left), **({own_update.KEPT_URL: kept} if kept else {}))
                with mock.patch.multiple(espressif_images, SPOIL_STEP="L2", SPOIL_TIMES=99):
                    self.assertIsInstance(self.send(), resend.GaveUp)
                self.assertEqual(self.device.url, back)
                # It may be trying the killed run's still: restarted before anything.
                self.assertLess(self.device.heard.index("Restart 1"), self.device.heard.index("port"))

    def give_up(self):
        with mock.patch.multiple(espressif_images, SPOIL_STEP="L2", SPOIL_TIMES=99):
            self.assertIsInstance(self.send(), resend.GaveUp)

    def test_an_empty_address_is_put_back_empty(self):
        # A Tasmota someone built themselves has none (OTA_URL "" in my_user_config.h).
        for left in ("", "http://192.0.2.5:8088/autoflash/0123456789abcdef/x.bin"):
            with self.subTest(left=left):
                self.told.clear()
                self.begin(FetchingTasmota(url=left), **({own_update.KEPT_URL: ""} if left else {}))
                self.device.built_with = ""
                self.give_up()
                self.assertEqual(self.device.url, "")
                self.assertIsNone(self.ctx.state.input(own_update.KEPT_URL))
                self.assertEqual([text for text in self.told if "address" in text], [])

    def test_an_empty_one_an_earlier_run_kept_is_the_persons(self):
        self.begin(FetchingTasmota(url="http://192.0.2.5:8088/autoflash/0123456789abcdef/x.bin"))
        self.device.built_with = ""
        earlier = [State(**{own_update.KEPT_URL: ""}), State(**{own_update.KEPT_URL: OWNERS_URL})]
        with mock.patch.object(source, "device_runs", side_effect=lambda ctx: iter(earlier)):
            self.give_up()
        self.assertEqual(self.device.url, "")

    def test_an_empty_one_the_build_cannot_have_again_is_said_with_what_it_is_now(self):
        # Kept through an update from a build of the person's to an official one; and by a run carried on.
        for left in ("", "http://192.0.2.5:8088/autoflash/0123456789abcdef/x.bin"):
            with self.subTest(left=left), mock.patch.object(output, "private") as private:
                self.told.clear()
                self.begin(FetchingTasmota(url=left), **({own_update.KEPT_URL: ""} if left else {}))
                self.give_up()
                self.assertEqual(self.device.url, DEFAULT)
                self.assertEqual([text for text in self.told if "address" in text], [
                    f"    Tasmota's update address was empty, which it cannot be set to: it is now {DEFAULT}, the one "
                    "this Tasmota was built with."])
                private.assert_called_once_with(DEFAULT, "ota-url")
                self.assertIsNone(self.ctx.state.input(own_update.KEPT_URL))   # nothing more to be done for it

    def test_an_empty_one_that_could_not_be_put_back_is_said(self):
        self.begin(FetchingTasmota(url="", pause=0.1))
        self.device.restarts = False
        with mock.patch.object(own_update.Update, "transfer", side_effect=KeyboardInterrupt), \
                mock.patch.object(own_update, "GIVE_BACK_WITHIN", 0.3):
            self.send()
        self.assertRegex(self.told[-1], r"could not be put back.*then type OtaUrl 1 in its console \(it was empty\)\.$")
        self.assertEqual(self.ctx.state.input(own_update.KEPT_URL), "")

    def test_carried_on_with_an_empty_one_kept_a_blocked_tasmota_is_waited_for(self):
        self.begin(FetchingTasmota(url="http://192.0.2.5:8088/autoflash/0123456789abcdef/x.bin"),
                   **{own_update.KEPT_URL: ""})
        self.device.deaf_until = time.monotonic() + 0.5
        self.assertEqual(self.send(), ("the installer", 1))
        self.assertIn(("wait", {"wait": "cut-transfer"}), self.events)

    def test_carried_on_a_tasmota_still_blocked_is_waited_for(self):
        # Seen (tasmota>sonoff:L2:crash-1): "Tasmota has not answered on your
        # Wi-Fi to the command asking its update address", twice, then converted.
        self.begin(FetchingTasmota(url="http://192.0.2.5:8088/autoflash/0123456789abcdef/x.bin"),
                   **{own_update.KEPT_URL: OWNERS_URL})
        self.device.deaf_until = time.monotonic() + 0.5
        self.assertEqual(self.send(), ("the installer", 1))
        self.assertIn(("wait", {"wait": "cut-transfer"}), self.events)
        # One answering is not waited for, nor said to be.
        self.begin(FetchingTasmota(), **{own_update.KEPT_URL: OWNERS_URL})
        self.events.clear()
        self.assertEqual(self.send(), ("the installer", 1))
        self.assertNotIn(("wait", {"wait": "cut-transfer"}), self.events)

    def test_begun_anew_it_puts_back_what_the_run_before_kept(self):
        # --new after a run stopped at L2 found this
        # tool's address there, and gave back the firmware's default instead.
        left = "http://192.0.2.5:8088/autoflash/0123456789abcdef/tasmota.bin.gz"
        self.begin(FetchingTasmota(url=left))
        earlier = [State(), State(**{own_update.KEPT_URL: OWNERS_URL}), State(**{own_update.KEPT_URL: "http://192.0.2.9/older"})]
        with mock.patch.multiple(espressif_images, SPOIL_STEP="L2", SPOIL_TIMES=99), \
                mock.patch.object(source, "device_runs", side_effect=lambda ctx: iter(earlier)):
            self.assertIsInstance(self.send(), resend.GaveUp)
        self.assertEqual(self.device.url, OWNERS_URL)   # the latest's

    def test_one_a_killed_run_left_that_does_not_restart_is_sent_nothing(self):
        self.begin(FetchingTasmota(url="http://192.0.2.5:8088/autoflash/0123456789abcdef/x.bin"))
        self.device.restarts = False
        self.assertRegex(str(self.send()), "may still be trying an earlier run's update. Nothing was sent to it")
        self.assertNotIn("Upgrade 1", self.device.heard)

    def test_put_back_reads_it_back(self):
        self.begin(FetchingTasmota(), **{own_update.KEPT_URL: OWNERS_URL})
        self.device.answers[f"OtaUrl {OWNERS_URL}"] = {"OtaUrl": "http://192.0.2.9/mine/tasm"}
        self.assertFalse(own_update.put_back(self.ctx))
        self.assertEqual(self.ctx.state.input(own_update.KEPT_URL), OWNERS_URL)
        self.device.answers.clear()
        self.assertTrue(own_update.put_back(self.ctx))
        self.device.heard.clear()
        self.assertTrue(own_update.put_back(self.ctx))   # nothing kept: nothing asked
        self.assertEqual(self.device.heard, [])


class RoomTests(unittest.TestCase):
    def test_the_room_is_tasmotas_free_sketch_space(self):
        # As in the emulator: 16.0.0 says 352, tasmota-sensors 280.
        ctx = SimpleNamespace(device=mock.Mock())
        for app_size, free in ((667_056, 352), (739_088, 280)):
            with self.subTest(app_size=app_size):
                ctx.device.command.return_value = {"StatusMEM": {"Free": free}}
                self.assertEqual(own_update.room(ctx), esp8266_tasmota.upgrade_room(app_size))
        for said in ({}, {"StatusMEM": {}}, {"StatusMEM": {"Free": "?"}}, None):
            with self.subTest(said=said):
                ctx.device.command.return_value = said
                self.assertIsNone(own_update.room(ctx))
        ctx.device.command.side_effect = tasmota_device.DeviceError("no answer")
        self.assertIsNone(own_update.room(ctx))


class HandoverTests(unittest.TestCase):
    def test_a_cut_known_to_have_been_dropped_is_neither_a_refusal_nor_a_lost_answer(self):
        self.assertFalse(issubclass(handover.UpdateNotWhole, (*resend.REFUSALS, *resend.CUTS, *resend.NOT_SENT)))


class UntilUpdateSafeTests(unittest.TestCase):
    """until_update_safe: waits until the uptime Tasmota says is past its
    quick-power-cycle erase, asking again after each wait, within a bound."""

    def setUp(self):
        self.device = mock.Mock()
        self.ctx = SimpleNamespace(device=self.device)
        patch = mock.patch.object(output, "say")
        patch.start()
        self.addCleanup(patch.stop)

    def waits(self, uptimes) -> tuple[Exception | None, list[float]]:
        self.device.uptime_seconds.side_effect = uptimes
        with mock.patch.object(own_update.time, "sleep") as sleep:
            try:
                result = own_update.until_update_safe(self.ctx)
            except errors.Abort as exc:
                result = exc
        return result, [c.args[0] for c in sleep.call_args_list]

    def test_an_uptime_still_short_after_a_wait_is_waited_on_again(self):
        # Tasmota's UptimeSec may lag the wait (a slow answer, a restart):
        # asked again after each wait, until it says the erase has passed.
        earliest = esp8266_tasmota.UPDATE_EARLIEST_UPTIMESEC
        self.assertEqual(self.waits([10, 25, 31]), (None, [earliest - 10, earliest - 25]))

    def test_up_a_while_it_does_not_wait(self):
        self.assertEqual(self.waits([100]), (None, []))

    def test_an_uptime_never_said_stops_the_run_within_the_bound(self):
        # None said, or no answer (DeviceError, as the route's other asks
        # take it): the whole wait each time, not forever.
        result, slept = self.waits([None, tasmota_device.DeviceError("no answer")] + [None] * 20)
        self.assertIsInstance(result, errors.Abort)
        self.assertEqual(failures.classify(str(result)), "device-no-answer")
        self.assertRegex(str(result), "nothing was sent to it, and running this tool again sends it again$")
        self.assertEqual(sum(slept), own_update.SAFE_WITHIN)

    def test_one_wanting_its_web_password_says_so_at_once(self):
        result, slept = self.waits([tasmota_device.NeedsPassword("192.0.2.50", False)])
        self.assertIsInstance(result, errors.Locked)
        self.assertEqual(slept, [])


class RestartedTests(unittest.TestCase):
    """answering_again: Tasmota back after its restart - or, wanting its web
    password, said at once, not waited out to say it did not answer."""

    def test_back_wanting_its_password_says_so_at_once(self):
        device = mock.Mock(host="192.0.2.50")
        device.uptime_seconds.side_effect = tasmota_device.NeedsPassword("192.0.2.50", False)
        ctx = SimpleNamespace(device=device, state=SimpleNamespace(input={"device_ip": "192.0.2.50"}.get),
                              finder=SimpleNamespace(poll=lambda: None))
        with mock.patch.object(join.time, "sleep") as slept, mock.patch.object(output, "progress"), \
                mock.patch.object(output, "progress_clear"):
            with self.assertRaises(tasmota_device.NeedsPassword):
                own_update.answering_again(ctx)
        slept.assert_not_called()


if __name__ == "__main__":
    unittest.main()

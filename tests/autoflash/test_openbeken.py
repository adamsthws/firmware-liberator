"""The OpenBeken HTTP client, against a stand-in for OpenBeken's own server."""
import base64
import http.client
import http.server
import json
import socketserver
import threading
import unittest
from unittest import mock

from tools.autoflash import errors, openbeken

FLASH = bytes(range(256)) * 128  # 32 KiB of "flash", from 0x3e0000


class FakeOpenBeken(http.server.ThreadingHTTPServer):
    """OpenBeken's REST as the S61 build answers it: /api/info, /api/cmnd,
    /api/channels, GET /api/flash/<hex>-<hex>, and POST /api/flash/<hex>,
    which writes whole sectors, each erased first, from the download slot's
    start on (hal_ota_bk7231.c's http_rest_post_flash)."""

    DOWNLOAD = 0x286000

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.flash = bytearray(b"\xff" * 0x400000)
        self.flash[0x3E0000:0x3E0000 + len(FLASH)] = FLASH
        self.writes: list[tuple[int, int]] = []
        self.writes_lost = 0   # the first this many writes come to nothing
        self.commands: list[str] = []
        self.unknown = {"NoSuchCommand"}
        self.flash_failures = 0   # the first this many flash reads come back short
        self.uptime = 42
        self.restarts_on_reboot = True
        self.kind = "sonoff-s61"   # what its import module answers AutoflashKind for; None: no module
        self.interim = False   # whether it is an earlier release's interim firmware (AutoflashInterim)
        # What its module answers AutoflashCalibration for: stock, missing, or
        # None for neither (its calibration changed since).
        self.calibration = "stock"
        self.short_name = "openbeken-abcdef"
        self.version = "1.0.0"   # the release its build string gives
        self.bodies_lost = 0   # the first this many commands come without their words, as OpenBeken's server can
        # Its web password ("Enable web authentication"): every /api/ request
        # without it refused, as http_basic_auth.c refuses one; None, none.
        self.password = None
        self.authorised: list[tuple[str, str]] = []   # the requests that came with a password, as (method, path)
        self.moved_to = None   # where /api/moved sends a request (a 302): None, its own /api/info

    @property
    def host(self):
        return f"127.0.0.1:{self.server_address[1]}"


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def _send(self, status, body, kind="application/json"):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def refused(self):
        """Refused for want of its web password, as OpenBeken refuses (http_basic_auth_run)."""
        if self.headers.get("Authorization"):
            self.server.authorised.append((self.command, self.path))
        if self.server.password is None:
            return False
        token = base64.b64encode(f"admin:{self.server.password}".encode()).decode()
        if self.headers.get("Authorization") == f"Basic {token}":
            return False
        self.send_response(401)
        self.send_header("Connection", "close")
        self.send_header("WWW-Authenticate", 'Basic realm="OpenBeken HTTP Server"')
        self.end_headers()
        return True

    def do_GET(self):
        if self.refused():
            return
        if self.path == "/api/info":
            self._send(200, json.dumps({
                "uptime_s": self.server.uptime, "build": f"Built on Oct 30 2026 12:00:00 version {self.server.version}", "ip": "192.0.2.50",
                "mac": "12:34:56:AB:CD:EF", "flags": "0", "mqtthost": ":1883", "mqtttopic": "obk",
                "chipset": "BK7238", "webapp": "", "shortName": self.server.short_name, "startcmd": "",
                "supportsSSDP": 0, "supportsClientDeviceDB": True}).encode())
        elif self.path == "/api/channels":
            self._send(200, b'{"1":1,"2":0}')
        elif self.path == "/api/moved":
            self.send_response(302)
            self.send_header("Location", f"http://{self.server.moved_to or self.server.host}/api/info")
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path.startswith("/api/flash/"):
            start, length = (int(part, 16) for part in self.path[len("/api/flash/"):].split("-"))
            data = bytes(self.server.flash[start:start + length])
            if self.server.flash_failures:
                self.server.flash_failures -= 1
                data = data[:10]
            self._send(200, data, "application/octet-stream")
        else:
            self._send(404, b"<html>not here</html>", "text/html")

    def do_POST(self):
        raw = self.rfile.read(int(self.headers.get("Content-Length", 0)))
        if self.refused():
            return
        if self.path.startswith("/api/flash/"):
            start = int(self.path[len("/api/flash/"):], 16)
            if start < self.server.DOWNLOAD:
                self._send(200, json.dumps({"error": -1, "msg": "invalid url"}).encode())
                return
            self.server.writes.append((start, len(raw)))
            if self.server.writes_lost:
                self.server.writes_lost -= 1
            else:
                self.server.flash[start:start + len(raw)] = raw.ljust(-(-len(raw) // 0x1000) * 0x1000, b"\xff")
            self._send(200, json.dumps({"size": len(raw)}).encode())
            return
        body = raw.decode()
        if self.path != "/api/cmnd":
            self._send(404, b"{}")
            return
        if self.server.bodies_lost:
            # Its first read held only the headers: it ran nothing.
            self.server.bodies_lost -= 1
            self._send(400, json.dumps({"error": 400, "msg": "No command entered", "res": ""}).encode())
            return
        self.server.commands.append(body)
        name = body.split()[0]
        if name == "reboot" and self.server.restarts_on_reboot:
            self.server.uptime = 1
        if name in self.server.unknown or (name.startswith("Autoflash") and self.server.kind is None):
            self._send(200, json.dumps({"error": 501, "msg": "command not found", "res": ""}).encode())
        elif name == "AutoflashKind" and body.split()[1:] != [self.server.kind]:
            self._send(400, json.dumps({"error": 400, "msg": "bad argument", "res": ""}).encode())
        elif name == "AutoflashInterim" and not self.server.interim:
            # 4.0.0's driver has no such command; an earlier release's interim
            # firmware answers it.
            self._send(200, json.dumps({"error": 501, "msg": "command not found", "res": ""}).encode())
        elif name == "AutoflashCalibration" and body.split()[1:] != [self.server.calibration]:
            self._send(400, json.dumps({"error": 400, "msg": "error", "res": ""}).encode())
        else:
            self._send(200, json.dumps({"success": 200, "msg": f"{name} done", "res": ""}).encode())


class OpenBekenTests(unittest.TestCase):
    def test_a_flash_write_is_read_back_and_sent_only_where_needed(self):
        record = bytes(range(256)) * 16
        at = FakeOpenBeken.DOWNLOAD + 0x100000
        self.assertTrue(openbeken.write_flash(self.server.host, at, record))
        self.assertEqual(bytes(self.server.flash[at:at + 0x1000]), record)
        self.assertEqual(self.server.writes, [(at, 0x1000)])
        self.assertFalse(openbeken.write_flash(self.server.host, at, record))   # there already: nothing sent
        self.assertEqual(len(self.server.writes), 1)

    def test_a_flash_write_lost_is_sent_again(self):
        self.server.writes_lost = 1
        at = FakeOpenBeken.DOWNLOAD
        self.assertTrue(openbeken.write_flash(self.server.host, at, b"\1" * 0x1000))
        self.assertEqual(len(self.server.writes), 2)

    def test_a_flash_write_that_never_reads_back_raises(self):
        with self.assertRaisesRegex(OSError, "did not read back as written"):
            openbeken.write_flash(self.server.host, 0x1000, b"\1" * 0x1000)   # below the slot: refused
        with self.assertRaisesRegex(ValueError, "whole sectors"):
            openbeken.write_flash(self.server.host, FakeOpenBeken.DOWNLOAD, b"\1" * 10)

    def setUp(self):
        self.server = FakeOpenBeken()
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)
        patch = mock.patch.object(openbeken.time, "sleep")
        self.slept = patch.start()
        self.addCleanup(patch.stop)

    def test_an_address_alone_is_asked_on_port_80(self):
        self.assertEqual(openbeken._url("192.0.2.50", "/api/info"), "http://192.0.2.50:80/api/info")
        self.assertEqual(openbeken._url("192.0.2.50:8080", "/api/info"), "http://192.0.2.50:8080/api/info")

    def test_info_says_what_it_is(self):
        found = openbeken.info(self.server.host)
        self.assertEqual((found["chipset"], found["shortName"]), ("BK7238", "openbeken-abcdef"))
        self.assertEqual(openbeken.version(found), "1.0.0")
        self.assertTrue(openbeken.is_openbeken(self.server.host))

    def test_its_kind_is_what_its_import_module_says_whatever_its_name(self):
        from tools.autoflash import kinds
        found = openbeken.info(self.server.host)
        self.assertIs(openbeken.kind(self.server.host, found), kinds.SONOFF_S61)
        self.assertIn("AutoflashKind sonoff-s61", self.server.commands)
        # Renamed by its user: the same kind.
        self.assertIs(openbeken.kind(self.server.host, {**found, "shortName": "kitchen"}), kinds.SONOFF_S61)

    def test_an_openbeken_the_tool_did_not_install_is_no_kind(self):
        self.server.kind = None   # no import module: AutoflashKind unknown
        self.assertIsNone(openbeken.kind(self.server.host, openbeken.info(self.server.host)))
        self.server.kind = "another-device"
        self.assertIsNone(openbeken.kind(self.server.host, openbeken.info(self.server.host)))

    def test_only_an_openbeken_on_a_chip_of_ours_is_asked(self):
        found = {**openbeken.info(self.server.host), "chipset": "BK7231N"}
        self.assertIsNone(openbeken.kind(self.server.host, found))
        self.assertEqual(self.server.commands, [])

    def test_the_interim_firmware_is_what_its_import_module_says(self):
        self.assertIs(openbeken.is_interim(self.server.host), False)
        self.assertEqual(self.server.commands, ["AutoflashInterim"])
        self.server.interim = True
        self.assertIs(openbeken.is_interim(self.server.host), True)
        # A module from before the command: never taken for the interim firmware.
        self.server.kind = None
        self.assertIs(openbeken.is_interim(self.server.host), False)
        # Not answering: it cannot say.
        self.assertIsNone(openbeken.is_interim("127.0.0.1:1", timeout=0.5))

    def test_its_meter_calibration_is_what_its_import_module_says(self):
        # In the words ESPHome's Calibration sensor uses, which the report reads.
        self.assertEqual(openbeken.calibration_state(self.server.host), "stock store")
        self.assertEqual(self.server.commands, ["AutoflashCalibration stock"])
        self.server.calibration = "missing"
        self.assertEqual(openbeken.calibration_state(self.server.host), "missing")
        self.server.calibration = None   # neither: not applied, or changed by its owner since
        self.assertEqual(openbeken.calibration_state(self.server.host), "not the stock store's")
        # A module from before the command, or a device not answering: it cannot say.
        self.server.kind = None
        self.assertIsNone(openbeken.calibration_state(self.server.host))
        self.assertIsNone(openbeken.calibration_state("127.0.0.1:1", timeout=0.5))

    def test_nothing_else_is_taken_for_openbeken(self):
        class Other(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                body = b'{"a page": "with json but not OpenBeken"}'
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
        other = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Other)
        threading.Thread(target=other.serve_forever, daemon=True).start()
        self.addCleanup(other.server_close)
        self.addCleanup(other.shutdown)
        self.assertIsNone(openbeken.info(f"127.0.0.1:{other.server_address[1]}"))
        self.assertIsNone(openbeken.info("127.0.0.1:1", timeout=0.5))  # nothing listening
        for half in (b'{"chipset": "BK7238"}', b'{"build": "version 1.0.0"}'):
            with self.subTest(half=half), mock.patch.object(openbeken, "_get", return_value=half):
                self.assertIsNone(openbeken.info(self.server.host))

    def test_a_device_answering_no_http_is_no_openbeken(self):
        # Seen on users' networks as the search asked every device: one sent
        # the request back, one a page with no status line, one less than it
        # said - each crashed the run before any device was chosen.
        answers = {
            "echo": None,
            "no status line": b"<html><body>a camera</body></html>",
            "cut short": b"HTTP/1.1 200 OK\r\nContent-Length: 4000\r\n\r\n{\"chipset\": \"BK7238\"",
        }
        for name, answer in answers.items():
            with self.subTest(name):
                class Odd(socketserver.BaseRequestHandler):
                    def handle(self):
                        asked = self.request.recv(4096)
                        self.request.sendall(asked if answer is None else answer)
                server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Odd)
                threading.Thread(target=server.serve_forever, daemon=True).start()
                self.addCleanup(server.server_close)
                self.addCleanup(server.shutdown)
                host = f"127.0.0.1:{server.server_address[1]}"
                self.assertIsNone(openbeken.info(host, timeout=2))
                self.assertIsNone(openbeken.kind(host, {"chipset": "BK7238"}, timeout=2))
                self.assertIsNone(openbeken.is_interim(host, timeout=2))
                self.assertFalse(openbeken.is_readout(host, timeout=2))

    def test_a_command_answers_through_the_envelope(self):
        self.assertEqual(openbeken.command(self.server.host, "SetStartValue 1 -1"), "SetStartValue done")
        self.assertEqual(self.server.commands, ["SetStartValue 1 -1"])
        with self.assertRaisesRegex(openbeken.CommandError, "NoSuchCommand.*not a command this OpenBeken knows") \
                as refused:
            openbeken.command(self.server.host, "NoSuchCommand 1")
        self.assertTrue(refused.exception.unknown)
        with self.assertRaisesRegex(openbeken.CommandError, "^AutoflashKind: bad argument$") as refused:
            openbeken.command(self.server.host, "AutoflashKind other")
        self.assertFalse(refused.exception.unknown)
        self.assertFalse(openbeken.CommandError("refused").unknown)

    def test_a_command_whose_words_did_not_reach_it_is_sent_again(self):
        self.server.bodies_lost = 1
        with mock.patch.object(openbeken.time, "sleep"):
            self.assertEqual(openbeken.ota_http(self.server.host, "http://192.0.2.2:8088/firmware.rbl"), "ota_http done")
        self.assertEqual(self.server.commands, ["ota_http http://192.0.2.2:8088/firmware.rbl"], "run once")
        self.server.bodies_lost = openbeken.EMPTY_TRIES
        with mock.patch.object(openbeken.time, "sleep"), \
                self.assertRaisesRegex(openbeken.CommandError, "No command entered") as stopped:
            openbeken.command(self.server.host, "reboot")
        self.assertTrue(stopped.exception.empty)

    def test_ota_http_sends_the_url_as_one_argument(self):
        openbeken.ota_http(self.server.host, "http://192.0.2.2:8088/esphome.rbl")
        self.assertEqual(self.server.commands, ["ota_http http://192.0.2.2:8088/esphome.rbl"])

    def test_a_restart_is_seen_by_its_uptime(self):
        self.assertTrue(openbeken.restart(self.server.host, wait=10))
        self.assertEqual(self.server.commands, ["reboot"])

    def test_one_that_does_not_restart_is_said_so(self):
        self.server.restarts_on_reboot = False
        with mock.patch.object(openbeken.time, "monotonic", side_effect=[0, 0, 5, 11]):
            self.assertFalse(openbeken.restart(self.server.host, wait=10))

    def test_a_restart_just_after_another_is_seen(self):
        # Seen in the emulator: the interim firmware, just restarted by its
        # bootloader refusing ESPHome, had been up 20 s; restarted again, it
        # had been up longer than that by the time it answered.
        answers = [{"uptime_s": 20}, None, None, {"uptime_s": 60}, {"uptime_s": 63}]
        with mock.patch.object(openbeken, "info", side_effect=answers), \
                mock.patch.object(openbeken.time, "monotonic", side_effect=[0, 0, 3, 6, 9, 200]), \
                mock.patch.object(openbeken.time, "sleep"):
            self.assertTrue(openbeken.restart(self.server.host, wait=120))

    def test_a_web_password_refuses_every_request_at_once(self):
        # OpenBeken's "Enable web authentication": NeedsPassword, saying
        # which secret and where, from whatever is asked - never taken for
        # no answer, which a wait would wait out.
        self.server.password = "made-up-pw-1"
        self.addCleanup(openbeken.use_password, self.server.host, None)
        for ask in (lambda: openbeken.info(self.server.host), lambda: openbeken.command(self.server.host, "reboot"),
                    lambda: openbeken.read_flash(self.server.host, 0x3E0000, 0x100),
                    lambda: openbeken.channels(self.server.host)):
            with self.assertRaises(openbeken.NeedsPassword) as refused:
                ask()
            self.assertEqual((refused.exception.secret, refused.exception.host, refused.exception.given),
                             (errors.OPENBEKEN_WEB_PASSWORD, self.server.host, False))
            self.assertIn(errors.WEB_PASSWORD_HINT, str(refused.exception))
        self.assertEqual(self.server.commands, [])
        self.assertTrue(openbeken.is_openbeken(self.server.host))   # it is one, all the same
        openbeken.use_password(self.server.host, "not-it-2")
        with self.assertRaises(openbeken.NeedsPassword) as refused:
            openbeken.info(self.server.host)
        self.assertTrue(refused.exception.given)
        openbeken.use_password(self.server.host, "made-up-pw-1")
        self.assertEqual(openbeken.info(self.server.host)["shortName"], "openbeken-abcdef")
        self.assertEqual(openbeken.command(self.server.host, "AutoflashKind sonoff-s61"), "AutoflashKind done")

    def test_the_password_goes_only_where_openbeken_refuses_without_it(self):
        # Given for an address, it is sent there only after OpenBeken refuses
        # a request without it: whatever answers there otherwise - OpenBeken
        # with its password turned off, or another device since - gets none.
        self.server.password = "made-up-pw-1"
        self.addCleanup(openbeken.use_password, self.server.host, None)
        openbeken.use_password(self.server.host, "made-up-pw-1")
        self.assertEqual(openbeken.info(self.server.host)["shortName"], "openbeken-abcdef")
        self.assertEqual(self.server.authorised, [("GET", "/api/info")])
        self.server.password = None
        self.server.authorised.clear()
        self.assertEqual(openbeken.info(self.server.host)["shortName"], "openbeken-abcdef")
        self.assertEqual(openbeken.command(self.server.host, "AutoflashKind sonoff-s61"), "AutoflashKind done")
        openbeken.read_flash(self.server.host, 0x3E0000, 0x100)
        with mock.patch.object(openbeken.time, "sleep"):
            openbeken.write_flash(self.server.host, 0x300000, b"\x5a" * 0x1000)
        self.assertEqual(self.server.authorised, [])

    def test_a_redirect_to_another_address_takes_no_password_along(self):
        # urllib's own redirects copy every header, Authorization too.
        elsewhere = FakeOpenBeken()
        threading.Thread(target=elsewhere.serve_forever, daemon=True).start()
        self.addCleanup(lambda: (elsewhere.shutdown(), elsewhere.server_close()))
        self.server.password = "made-up-pw-1"
        self.addCleanup(openbeken.use_password, self.server.host, None)
        openbeken.use_password(self.server.host, "made-up-pw-1")
        self.assertEqual(json.loads(openbeken._get(self.server.host, "/api/moved", 4))["chipset"], "BK7238")
        self.assertIn(("GET", "/api/info"), self.server.authorised)   # within the device: kept
        self.server.moved_to = elsewhere.host
        self.assertEqual(json.loads(openbeken._get(self.server.host, "/api/moved", 4))["chipset"], "BK7238")
        self.assertIn(("GET", "/api/moved"), self.server.authorised)
        self.assertEqual(elsewhere.authorised, [])

    def test_a_flash_write_to_one_refusing_sends_its_sectors_once(self):
        # Its read just before was refused, and answered with the password:
        # the write goes with it at once, its sectors not sent twice.
        self.server.password = "made-up-pw-1"
        self.addCleanup(openbeken.use_password, self.server.host, None)
        openbeken.use_password(self.server.host, "made-up-pw-1")
        with mock.patch.object(openbeken.time, "sleep"):
            self.assertTrue(openbeken.write_flash(self.server.host, 0x300000, b"\x5a" * 0x1000))
        self.assertEqual(self.server.writes, [(0x300000, 0x1000)])
        self.assertIn(("POST", "/api/flash/300000"), self.server.authorised)
        self.assertEqual(bytes(self.server.flash[0x300000:0x301000]), b"\x5a" * 0x1000)

    def test_a_restart_of_one_wanting_its_password_says_so_at_once(self):
        # It once read as gone, and was waited for the whole RESTART_WAIT.
        self.server.password = "made-up-pw-1"
        with mock.patch.object(openbeken.time, "monotonic", side_effect=AssertionError("waited")):
            with self.assertRaises(openbeken.NeedsPassword):
                openbeken.restart(self.server.host, wait=120)
        self.assertEqual(self.server.commands, [])

    def test_another_firmwares_login_is_not_openbekens(self):
        # Tasmota's and ESPHome's pages ask "Login Required": no answer as
        # OpenBeken, as any page that is not its own.
        with mock.patch.object(openbeken._OPENER, "open", side_effect=openbeken.urllib.error.HTTPError(
                "http://192.0.2.50/api/info", 401, "Unauthorized",
                http.client.HTTPMessage(), None)) as opened:
            opened.side_effect.headers["WWW-Authenticate"] = 'Basic realm="Login Required"'
            self.assertIsNone(openbeken.info("192.0.2.50"))
            self.assertFalse(openbeken.is_openbeken("192.0.2.50"))

    def test_channels_are_read(self):
        self.assertEqual(openbeken.channels(self.server.host), {"1": 1, "2": 0})

    def test_flash_is_read_in_paced_chunks_each_tried_again(self):
        self.server.flash_failures = 2
        seen = []
        data = openbeken.read_flash(self.server.host, 0x3E0000, len(FLASH), progress=lambda done, total: seen.append(done))
        self.assertEqual(data, FLASH)
        self.assertEqual(seen, [0x4000, 0x8000])
        self.assertEqual(self.slept.call_count, 2 + 1)   # after each short read, then between the chunks
        self.slept.reset_mock()
        # A length that ends part way through a chunk: the last read is short,
        # and nothing is waited for after it.
        self.assertEqual(openbeken.read_flash(self.server.host, 0x3E0000, 0x4100), FLASH[:0x4100])
        self.assertEqual(self.slept.call_args_list, [mock.call(openbeken.FLASH_PAUSE)])
        with mock.patch.object(openbeken, "FLASH_TRIES", 1):
            self.server.flash_failures = 1
            with self.assertRaisesRegex(OSError, "short read"):
                openbeken.read_flash(self.server.host, 0x3E0000, 0x100)


if __name__ == "__main__":
    unittest.main()

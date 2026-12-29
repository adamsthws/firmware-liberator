"""A readout, what every chip family's shares: what it sends (the files a
read gives, and what the device said it is), where to and when not, which way
a device is read, and a run ending on it without a conversion."""
import contextlib
import hashlib
import http.server
import io
import lzma
import json
import os
import re
import tarfile
import tempfile
import threading
import time
import unittest
import urllib.error
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import account, errors, hostsys, openbeken, output, records, prompts, readout, readout_beken
from tools.autoflash import readout_device, readout_espressif, report, report_data, runner, runs
from tools.autoflash.state import RunState
from tools.espressif import chips
from tools.ewelink import firmware_name, offered_firmware

# The website asked, where start_run says it wants every readout.
ASK_WANTED = readout.ask_wanted
MANIFEST = {"format": 1, "model": "NEWTHING", "stock_model": "SN-ESP32C3-NEW-01", "stock_version": "1.0.0"}
DEVICE = {"deviceid": "1000abcdef", "name": "Hall light", "productModel": "NEWTHING",
          "extra": {"model": "SN-ESP32C3-NEW-01", "uiid": 77}, "params": {"fwVersion": "1.0.0"}}


_queue = tempfile.TemporaryDirectory()


def setUpModule():
    # A readout these tests keep unsent is queued here, never in this
    # checkout's captures/, where the next run would send it.
    patch = mock.patch.object(readout, "TO_SEND", Path(_queue.name) / "readouts-to-send")
    patch.start()
    unittest.addModuleCleanup(patch.stop)
    unittest.addModuleCleanup(_queue.cleanup)


def ended(ctx) -> list[tuple[str, str, str]]:
    """How each device's readout in the sitting ended, as its report gives it:
    (name, outcome, detail)."""
    return [(item.name, item.outcome, item.detail) for item in readout.readouts(ctx)]


HALL, PORCH = "'Hall light' (NEWTHING)", "'Porch' (NEWTHING)"


def record_stages(test: unittest.TestCase) -> list[str]:
    """The readout's stage lines as `test` draws them: "N Name" as each
    begins and its outcome as it ends, as output draws them - an end with no
    stage under way draws nothing. Numbered from 1, as a readout on its own."""
    stages: list[str] = []
    under_way = []

    def begin(number, name):
        under_way.append(True)
        stages.append(f"{number} {name}")

    def end(outcome):
        if under_way:
            under_way.clear()
            stages.append(outcome)
    for patch in (mock.patch.object(output, "stage_begin", begin), mock.patch.object(output, "stage_end", end),
                  mock.patch.object(readout, "_first_stage", 1)):
        patch.start()
        test.addCleanup(patch.stop)
    return stages


def record(product: str, model: str) -> dict:
    """The account's record of a device eWeLink knows as `product`, its firmware as `model`."""
    return {**DEVICE, "productModel": product, "extra": {**DEVICE["extra"], "model": model}}


def members(data: bytes) -> list[str]:
    """The readout's files as they are stored, in order."""
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        return [member.name for member in archive.getmembers()]


def unpacked(data: bytes) -> dict[str, bytes]:
    """The readout's files, each .xz one decompressed, by its name without .xz."""
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        files = {member.name: archive.extractfile(member).read() for member in archive.getmembers()}
    return {name.removesuffix(".xz"): lzma.decompress(body) if name.endswith(".xz") else body
            for name, body in files.items()}


def a_ctx(tmp: str) -> SimpleNamespace:
    return SimpleNamespace(state=RunState.open(Path(tmp)), dir=Path(tmp), listen_ip=lambda: "192.0.2.141",
                           email=lambda: "me@example.com", ewelink_env=lambda: {}, helper_env=lambda: {},
                           ewelink_region=lambda: "eu")


# The anonymised files a read gives offer(): the scrubbing itself is in the
# chip family's run path and tested in tests/espressif/test_scrub.py.
FILES = {"flash.bin": b"flash bytes", "efuse.bin": b"\0" * 124, "info.txt": b"bridge 4.4.5\n",
         "report.json": b"{}"}


class StoppedByCtrlCTests(unittest.TestCase):
    """What a readout stopped by Ctrl-C ends by saying, by where it was: a Beken
    device's reader stands in place of Sonoff's firmware, so switching it off
    and on would only start the reader again."""

    def said(self, reached):
        state = SimpleNamespace(input=lambda key: reached if key == readout.STATE_KEY else None)
        return readout.stopped_by_ctrl_c(SimpleNamespace(state=state))

    def test_a_beken_device_on_its_reader_is_put_back_by_the_readout_run_again(self):
        for reached in (readout.REPLACED, readout.LEFT):
            with self.subTest(reached):
                said = self.said(reached)
                self.assertIn("Run the readout again", said)
                self.assertNotIn("switch it off and on", said)

    def test_one_given_sonoffs_firmware_back_is_said_to_have_been(self):
        said = self.said("read")
        self.assertIn("Sonoff's firmware was put back on the device", said)
        self.assertNotIn("Run the readout again", said)
        self.assertNotIn("If it was being read", said)

    def test_anywhere_else_switching_it_off_and_on_starts_sonoff_again(self):
        for reached in (None, "started", "sent"):
            with self.subTest(reached):
                self.assertIn("switch it off and on to go back to Sonoff", self.said(reached))


class StillToDoTests(unittest.TestCase):
    """What a device read out still needs as the run ends: a Beken device
    whose reader still stands in for Sonoff's firmware is not told to be
    switched off and on, which would start the reader again."""

    def to_do(self, reached, back):
        state = SimpleNamespace(input=lambda key: reached if key == readout.STATE_KEY else None)
        return readout.still_to_do(SimpleNamespace(state=state), back)

    def test_by_where_the_device_was_left(self):
        self.assertEqual(self.to_do("read", True), "")
        self.assertEqual(self.to_do("read", False), readout.SWITCH_OFF_AND_ON)
        self.assertEqual(self.to_do(readout.REPLACED, False), readout.RUN_AGAIN)



class PackageTests(unittest.TestCase):
    def test_the_prepared_files_go_in_as_they_are(self):
        files = unpacked(readout.package(MANIFEST, FILES))
        self.assertEqual(set(files), {"manifest.json", "flash.bin", "efuse.bin", "info.txt", "report.json"})
        self.assertEqual(files["flash.bin"], b"flash bytes")

    def test_the_manifest_comes_first_as_it_is_the_device_s_firmware_in_xz_and_the_offered_as_it_is(self):
        # Uncompressed, the website can check an offered file against its SHA-256.
        offered = [offered_firmware.Offered("user1.bin", "1.1.0", b"\xe9offered app")]
        archive = readout.package(MANIFEST, FILES, offered)
        names = members(archive)
        self.assertEqual(names[0], "manifest.json")
        self.assertIn("flash.bin.xz", names)
        self.assertIn("offered/user1.bin", names)
        with tarfile.open(fileobj=io.BytesIO(archive)) as opened:
            data = opened.extractfile("offered/user1.bin").read()
        self.assertEqual(hashlib.sha256(data).hexdigest(), offered[0].sha256)
        self.assertIn("report.json", names)

    def test_no_contact_goes_in_it(self):
        self.assertNotIn("contact", json.loads(unpacked(readout.package(MANIFEST, None))["manifest.json"]))

    def test_not_read_only_what_it_said_goes(self):
        self.assertEqual(set(unpacked(readout.package(MANIFEST, None))), {"manifest.json"})

    def test_the_firmware_ewelink_offers_goes_too_as_it_is(self):
        offered = [offered_firmware.Offered("user1.bin", "1.1.0", b"\xe9offered app")]
        files = unpacked(readout.package(MANIFEST, FILES, offered))
        self.assertEqual(files["offered/user1.bin"], b"\xe9offered app")
        self.assertIn("flash.bin", files)
        self.assertEqual(unpacked(readout.package(MANIFEST, None, offered))["offered/user1.bin"], b"\xe9offered app")


class DeviceAtTests(unittest.TestCase):
    """--device-ip picks the account device at that address: by its hardware
    address, whatever its family; by discovery, for a record that gives none;
    or the one device there."""
    S61 = {"deviceid": "1000abcdef", "params": {"staMac": "12:34:56:AB:CD:EF"}}
    OTHER = {"deviceid": "2000bbbbbb", "params": {"staMac": "aa:bb:cc:dd:ee:ff"}}
    NO_MAC = {"deviceid": "1000abcdef", "params": {}}

    def device_at(self, address, devices, answering=None, mac=None, own=None, recorded=None):
        with mock.patch.object(readout.discover_ewelink, "discover", return_value={"packets": []}), \
                mock.patch.object(readout_device, "answering_ids", return_value=answering or {}), \
                mock.patch.object(readout_device, "own_mac", return_value=own), \
                mock.patch.object(records, "read_device", side_effect=lambda at: (recorded or {}).get(at, {})), \
                mock.patch.object(readout.hostsys, "mac_of", return_value=mac):
            return readout.device_at(address, devices)

    def test_by_its_hardware_address_whatever_answers_discovery(self):
        self.assertIs(self.device_at("192.0.2.60", [self.OTHER, self.S61], mac="12:34:56:ab:cd:ef",
                                     answering={"2000bbbbbb": "192.0.2.60"}), self.S61)

    def test_by_discovery_where_no_hardware_address_tells(self):
        self.assertIs(self.device_at("192.0.2.60", [self.OTHER, self.S61],
                                     answering={"2000bbbbbb": "192.0.2.60"}), self.OTHER)

    def test_the_one_device_in_the_account_when_nothing_else_tells(self):
        self.assertIs(self.device_at("192.0.2.60", [self.S61]), self.S61)

    def test_the_one_device_in_the_account_is_not_taken_for_another_known_to_be_there(self):
        # An S61 alone in the account, and a Basic Gen5 at the address: the
        # S61's firmware was put on the Basic Gen5.
        here = "12:34:56:ab:cd:01"
        for why, device, given in (
                ("another's MAC answers", self.S61, {"mac": here}),
                ("another's MAC, read through a router", self.S61, {"own": here}),
                ("this computer knows the MAC as another's", self.NO_MAC,
                 {"mac": here, "recorded": {here: {"ewelink_id": "2000bbbbbb"}}})):
            with self.subTest(why), self.assertRaisesRegex(readout.Abort, "could not tell which device"):
                self.device_at("192.0.2.60", [device], **given)
        # One on a reader is said to be, and what to do.
        for own in (here, None):
            with self.assertRaises(readout.Abort) as stopped:
                self.device_at("192.0.2.60", [self.S61], mac=here, own=own)
            self.assertEqual(readout_device.LEFT_ALONE in str(stopped.exception), own is not None)
        # Where either MAC is unknown, and no record says otherwise, as before.
        self.assertIs(self.device_at("192.0.2.60", [self.NO_MAC], mac=here), self.NO_MAC)

    def test_by_its_own_mac_behind_a_router_or_an_extender(self):
        for mac in (None, "12:34:56:ab:cd:99"):
            with self.subTest(mac):
                self.assertIs(self.device_at("192.0.2.60", [self.OTHER, self.S61], mac=mac, own="12:34:56:ab:cd:ef"),
                              self.S61)

    def test_by_this_computers_record_where_the_accounts_gives_no_mac(self):
        self.assertIs(self.device_at("192.0.2.60", [self.OTHER, self.NO_MAC], mac="12:34:56:ab:cd:ef",
                                     recorded={"12:34:56:ab:cd:ef": {"ewelink_id": "1000abcdef"}}), self.NO_MAC)

    def test_it_stops_when_it_cannot_tell_among_several(self):
        with self.assertRaisesRegex(readout.Abort, "could not tell which device"):
            self.device_at("192.0.2.60", [self.OTHER, self.S61])


class WhereTests(unittest.TestCase):
    def test_the_website_by_default(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(prompts, "UNATTENDED", False):
            self.assertEqual(readout.upload_url(), readout.UPLOAD_URL)

    def test_never_from_the_emulator_or_unattended(self):
        # Either chip family's: the Beken one's computer has only its device's power switch.
        for name, value in (("AUTOFLASH_EMULATOR_URL", "http://127.0.0.1:1"),
                            ("AUTOFLASH_EMULATOR_POWER", "/device/power")):
            with mock.patch.dict(os.environ, {name: value}, clear=True):
                self.assertIsNone(readout.upload_url(), name)
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(prompts, "UNATTENDED", True):
            self.assertIsNone(readout.upload_url())

    def test_a_test_server_when_given(self):
        with mock.patch.dict(os.environ, {"AUTOFLASH_READOUT_URL": "http://127.0.0.1:9/readout",
                                          "AUTOFLASH_EMULATOR_URL": "x"}):
            self.assertEqual(readout.upload_url(), "http://127.0.0.1:9/readout")

    def test_never_the_website_from_an_emulator_even_given_it(self):
        with mock.patch.dict(os.environ, {"AUTOFLASH_READOUT_URL": readout.UPLOAD_URL, "AUTOFLASH_EMULATED": "1"}):
            self.assertIsNone(readout.upload_url())


class ProofTests(unittest.TestCase):
    def test_it_is_the_work_the_worker_checks(self):
        import hashlib
        data = b"\x1f\x8breadout"
        stamp, nonce = readout.proof(data, now=1794000000, bits=12).split(":")
        digest = hashlib.sha256(f"{stamp}:{hashlib.sha256(data).hexdigest()}:{nonce}".encode()).digest()
        self.assertEqual(stamp, "1794000000")
        self.assertLess(int.from_bytes(digest, "big"), 1 << (256 - 12))


class SendTests(unittest.TestCase):
    def setUp(self):
        # The real work takes seconds; what it says while it goes is the log's.
        for patch in (mock.patch.object(readout, "PROOF_BITS", 8), mock.patch.object(output, "say")):
            patch.start()
            self.addCleanup(patch.stop)

    def test_posted_as_a_tar_and_its_reference_returned(self):
        got = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - http.server's name
                got["type"] = self.headers["Content-Type"]
                got["body"] = self.rfile.read(int(self.headers["Content-Length"]))
                body = json.dumps({"id": "r-2026-0001"}).encode()
                self.send_response(201)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            reference = readout.send(b"\x1f\x8bdata", f"http://127.0.0.1:{server.server_address[1]}/readout")
        finally:
            server.shutdown()
            server.server_close()
        self.assertEqual((reference, got["type"], got["body"]), ("r-2026-0001", "application/x-tar", b"\x1f\x8bdata"))


class StillWantedTests(unittest.TestCase):
    """Asked before a readout is made: whether the website still wants one."""

    def ask(self, status=200, answer=None, url="set", product="BASICR4"):
        got = {}

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - http.server's name
                got["path"], got["type"] = self.path, self.headers["Content-Type"]
                got["body"] = self.rfile.read(int(self.headers["Content-Length"]))
                got["proof"] = self.headers["X-Proof"]
                body = json.dumps(answer if answer is not None else {"wanted": False}).encode()
                self.send_response(status)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        given = f"http://127.0.0.1:{server.server_address[1]}/readout" if url == "set" else url
        try:
            with mock.patch.object(readout, "upload_url", return_value=given), mock.patch.object(output, "log_only"), \
                    mock.patch.object(readout.hostsys.time, "sleep"):   # asked again after a blip (SEND_WAITS)
                wanted = readout.ask_wanted(product, "SN-BASICR4-01", "1.1.0", "whole", ["a" * 64, "b" * 64],
                                              report_data.device_hash("12:34:56:ab:cd:ef"))
        finally:
            server.shutdown()
            server.server_close()
        return wanted, got

    def test_it_asks_beside_where_readouts_go_with_lighter_work_of_its_own(self):
        import hashlib
        wanted, got = self.ask(answer={"wanted": False, "why": "held", "held": ["a" * 64, "c" * 64]})
        self.assertEqual(wanted, readout.Wanted(False, "held", frozenset({"a" * 64})))   # c was not asked of
        self.assertEqual((got["path"], got["type"]), ("/wanted", "application/json"))
        asked = json.loads(got["body"])
        # A random field of its own, so two alike questions never share a proof.
        self.assertRegex(asked.pop("nonce"), r"^[0-9a-f]{16}$")
        self.assertEqual(asked, {"format": 1, "model": "BASICR4", "stock_model": "SN-BASICR4-01",
                                 "stock_version": "1.1.0", "stage": "whole", "firmware": ["a" * 64, "b" * 64],
                                 "device_hash": report_data.device_hash("12:34:56:ab:cd:ef")})
        stamp, nonce = got["proof"].split(":")
        work = hashlib.sha256(f"{stamp}:{hashlib.sha256(got['body']).hexdigest()}:{nonce}".encode()).digest()
        self.assertLess(int.from_bytes(work, "big"), 1 << (256 - readout.LIGHT_PROOF_BITS))
        self.assertLess(readout.LIGHT_PROOF_BITS, readout.PROOF_BITS)

    def test_a_device_eWeLink_names_no_product_model_of_is_asked_of_as_dash(self):
        # Asked of as any device, so one not wanted is not read out: before,
        # it was taken as wanted unasked, and its readout refused once sent.
        _, got = self.ask(answer={"wanted": True}, product="")
        self.assertEqual(json.loads(got["body"])["model"], "-")

    def test_wanted_when_the_website_says_so_or_cannot_say(self):
        cheap = mock.patch.object(readout, "LIGHT_PROOF_BITS", 8)   # asked again after a blip: work each time
        cheap.start()
        self.addCleanup(cheap.stop)
        self.assertTrue(self.ask(answer={"wanted": True})[0].wanted)
        self.assertTrue(self.ask(status=404, answer={"error": "an earlier website"})[0].wanted)
        self.assertTrue(self.ask(status=429, answer={"error": "too many"})[0].wanted)
        self.assertTrue(self.ask(url="http://127.0.0.1:9/readout")[0].wanted)   # nothing there

    def test_a_blip_on_the_way_is_asked_again_with_work_of_its_own(self):
        # The website takes a question's work once, and a first try cut off
        # on the way back may have reached it.
        sent = []

        class Answer(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        def urlopen(request, timeout):
            sent.append((request.data, request.headers["X-proof"]))
            if len(sent) == 1:
                raise ConnectionResetError(104, "Connection reset by peer")
            return Answer(json.dumps({"wanted": True}).encode())
        with mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"), \
                mock.patch.object(readout, "LIGHT_PROOF_BITS", 8), \
                mock.patch.object(readout.hostsys, "urlopen", side_effect=urlopen), \
                mock.patch.object(readout.hostsys.time, "sleep") as slept, mock.patch.object(output, "log_only"):
            self.assertTrue(readout.light_post("/wanted", {"model": "BASICR4"})["wanted"])
        self.assertEqual(len(sent), 2)
        self.assertNotEqual(sent[0], sent[1])   # a body and a proof of its own
        slept.assert_called_once_with(readout.hostsys.SEND_WAITS[0])

    def test_never_asked_from_a_test_run(self):
        wanted, got = self.ask(url=None)
        self.assertTrue(wanted.wanted)
        self.assertEqual(got, {})

    def test_how_a_first_stage_sends_its_firmware_is_the_website_s_to_say(self):
        cheap = mock.patch.object(readout, "LIGHT_PROOF_BITS", 8)
        cheap.start()
        self.addCleanup(cheap.stop)
        self.assertEqual(self.ask(answer={"wanted": True, "send": "links"})[0].send, "links")
        self.assertEqual(self.ask(answer={"wanted": True, "send": "files"})[0].send, "files")
        # An earlier website, one not answering, or one answering something else: files.
        self.assertEqual(self.ask(answer={"wanted": True})[0].send, "files")
        self.assertEqual(self.ask(answer={"wanted": True, "send": "LINKS"})[0].send, "files")
        self.assertEqual(self.ask(status=500, answer={"send": "links"})[0].send, "files")
        self.assertEqual(self.ask(url=None)[0].send, "files")


class RateLimitTests(unittest.TestCase):
    """The website takes two readouts a minute from one address: a readout of
    every device reaches that, as one in the emulator did (a 429, kept unsent)."""

    def post(self, answers):
        got = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - http.server's name
                self.rfile.read(int(self.headers["Content-Length"]))
                got.append(self.headers["X-Proof"])
                status, body, *headers = answers[len(got) - 1]
                body = json.dumps(body).encode()
                self.send_response(status)
                for name, value in (headers[0] if headers else {}).items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            with mock.patch.object(readout, "PROOF_BITS", 8), mock.patch.object(output, "say"), \
                    mock.patch.object(readout.time, "sleep") as slept:
                try:
                    said = readout.send(b"\x1f\x8bdata", f"http://127.0.0.1:{server.server_address[1]}/readout")
                except OSError as exc:
                    said = exc
        finally:
            server.shutdown()
            server.server_close()
        return said, got, [call.args[0] for call in slept.call_args_list]

    def test_too_many_at_once_is_sent_again_shortly_with_the_same_work(self):
        said, proofs, waits = self.post([(429, {"error": "too many"}), (201, {"id": "r-1"})])
        self.assertEqual(said, "r-1")
        self.assertEqual(len(set(proofs)), 1)
        self.assertEqual(waits, [15.0])

    def test_it_gives_up_after_a_minute_and_a_half_of_tries(self):
        said, proofs, waits = self.post([(429, {"error": "too many"})] * 7)
        self.assertIsInstance(said, OSError)
        self.assertIn("429", str(said))
        self.assertEqual((len(proofs), waits), (7, [15.0] * 6))

    def test_one_turned_away_until_another_day_is_not_sent_again(self):
        # The website's daily limit says to come back in a day.
        said, proofs, waits = self.post([(503, {"error": "enough for today"}, {"Retry-After": "86400"})])
        self.assertIsInstance(said, OSError)
        self.assertEqual((len(proofs), waits), (1, []))

    def test_a_blip_on_the_way_is_sent_again_at_once_with_the_same_work(self):
        # Seen: a readout kept unsent for want of a second try, its owner
        # never running the tool again.
        said, proofs, waits = self.post([(502, {"error": "bad gateway"}), (201, {"id": "r-1"})])
        self.assertEqual(said, "r-1")
        self.assertEqual(len(set(proofs)), 1)
        self.assertEqual(waits, [hostsys.SEND_WAITS[0]])

    def test_a_blip_that_lasts_gives_up_after_its_tries(self):
        said, proofs, waits = self.post([(502, {"error": "bad gateway"})] * (len(hostsys.SEND_WAITS) + 1))
        self.assertIsInstance(said, OSError)
        self.assertEqual((len(proofs), waits), (len(hostsys.SEND_WAITS) + 1, list(hostsys.SEND_WAITS)))


class LocateTests(unittest.TestCase):
    """A device's address with none given: by the hardware address its record
    gives, whatever its family - by discovery only where it gives none."""
    BEKEN = {"deviceid": "1000abcdef", "productModel": "NEWBK", "extra": {"model": "SN-BK7238-NEW-01"},
             "params": {"staMac": "12:34:56:AB:CD:EF"}}

    def setUp(self):
        for patch in (mock.patch.object(output, "say"), mock.patch.object(output, "tell"),
                      mock.patch.object(output, "transient_begin"), mock.patch.object(output, "transient_end"),
                      mock.patch.object(hostsys, "lan_networks", return_value={"192.0.2.10": 24})):
            patch.start()
            self.addCleanup(patch.stop)
        discover = mock.patch.object(readout.discover_ewelink, "discover", return_value={"packets": []})
        self.discover = discover.start()
        self.addCleanup(discover.stop)
        self.clock = 0.0

        def sleep(seconds):
            self.clock += seconds
        for patch in (mock.patch.object(readout.time, "monotonic", side_effect=lambda: self.clock),
                      mock.patch.object(readout.time, "sleep", side_effect=sleep)):
            patch.start()
            self.addCleanup(patch.stop)

    def test_a_beken_device_missed_by_one_sweep_is_looked_for_again_before_asking(self):
        # Seen: an emulated S61 beside another emulator, missed by one sweep,
        # its address then asked for, which an unattended run cannot answer.
        with mock.patch.object(hostsys, "find_by_mac", side_effect=[None, None, "192.0.2.77"]) as found, \
                mock.patch.object(prompts, "ask_ipv4") as asked:
            self.assertEqual(readout.locate(None, self.BEKEN), "192.0.2.77")
        self.assertEqual(found.call_count, 3)
        self.assertEqual(self.clock, 2 * readout.LOOK_AGAIN)
        asked.assert_not_called()

    def test_it_asks_once_it_has_looked_for_long_enough(self):
        with mock.patch.object(hostsys, "find_by_mac", return_value=None) as found, \
                mock.patch.object(prompts, "ask_ipv4", return_value="192.0.2.77") as asked:
            self.assertEqual(readout.locate(None, self.BEKEN), "192.0.2.77")
        self.assertEqual(found.call_count, int(readout.LOOK_FOR / readout.LOOK_AGAIN) + 1)
        asked.assert_called_once()

    def test_a_beken_device_is_found_by_its_hardware_address_unasked(self):
        with mock.patch.object(hostsys, "find_by_mac", return_value="192.0.2.77") as found, \
                mock.patch.object(prompts, "ask_ipv4") as asked:
            self.assertEqual(readout.locate(None, self.BEKEN), "192.0.2.77")
        self.assertEqual(found.call_args.args, ("12:34:56:ab:cd:ef", ["192.0.2.10"]))
        asked.assert_not_called()
        self.discover.assert_not_called()

    def test_a_beken_address_typed_is_checked_by_its_hardware_address_not_discovery(self):
        with mock.patch.object(hostsys, "find_by_mac", return_value=None), \
                mock.patch.object(prompts, "ask_ipv4", return_value="192.0.2.77") as asked:
            self.assertEqual(readout.locate(None, self.BEKEN), "192.0.2.77")
        self.assertNotIn("LAN Control", " ".join(asked.call_args.kwargs["help_lines"]))
        check = asked.call_args.kwargs["check"]
        with mock.patch.object(hostsys, "mac_of", return_value="12:34:56:ab:cd:ef"):
            self.assertEqual(check("192.0.2.77"), [])
        for own, refused in ((None, True), ("aa:bb:cc:dd:ee:01", True), ("12:34:56:ab:cd:ef", False)):
            with self.subTest(own), mock.patch.object(hostsys, "mac_of", return_value="aa:bb:cc:dd:ee:ff"), \
                    mock.patch.object(readout, "own_mac", return_value=own):
                self.assertEqual("another device" in " ".join(check("192.0.2.1")), refused)
        self.discover.assert_not_called()

    def test_a_devices_reader_is_its_kinds_family_s(self):
        # One mapping, kind to family: the product model says the kind, for a
        # kind not converted yet too (the S20's), and the kind its reader.
        from tools.autoflash import kinds
        for kind in (kinds.SONOFF_S61, kinds.SONOFF_S20, kinds.SONOFF_S60):
            with self.subTest(kind.key):
                self.assertIs(readout.kind_of(record(kind.example_product_model, kind.stock_model)), kind)
        self.assertIsNone(readout.kind_of(DEVICE))

    def test_each_family_has_one_reader_of_the_same_calls(self):
        from tools.autoflash import routes
        self.assertEqual(set(readout.READERS), set(routes.FAMILIES))
        for family, reader in readout.READERS.items():
            for call in ("learned_of", "reads", "cannot", "answers", "read", "restore", "anonymise"):
                with self.subTest(family, call=call):
                    self.assertTrue(callable(getattr(reader, call)))
            self.assertIsInstance(reader.STANDS_IN, bool)

    def test_an_espressif_device_is_found_by_its_hardware_address_with_no_lan_control(self):
        device = {**DEVICE, "params": {"staMac": "12:34:56:AB:CD:EF"}}
        with mock.patch.object(hostsys, "find_by_mac", return_value="192.0.2.77") as found, \
                mock.patch.object(prompts, "ask_ipv4") as asked:
            self.assertEqual(readout.locate(None, device), "192.0.2.77")
        self.assertEqual(found.call_args.args[0], "12:34:56:ab:cd:ef")
        asked.assert_not_called()
        self.discover.assert_not_called()

    def test_one_whose_record_gives_no_hardware_address_is_found_by_discovery(self):
        self.discover.return_value = {"packets": ["x"]}
        with mock.patch.object(readout, "answering_ids", return_value={"1000abcdef": "192.0.2.88"}), \
                mock.patch.object(hostsys, "find_by_mac") as by_mac:
            self.assertEqual(readout.locate(None, DEVICE), "192.0.2.88")
        by_mac.assert_not_called()


def start_run(test: unittest.TestCase) -> None:
    """`test` set up for readout.run on DEVICE, at 192.0.2.77, asking eWeLink
    nothing: its context (test.ctx), and the filing of its run (test.filed)."""
    for name in ("say", "tell", "log_only", "transient_begin", "transient_end", "progress", "progress_clear"):
        patch = mock.patch.object(output, name)
        patch.start()
        test.addCleanup(patch.stop)
    for patch in (mock.patch.object(prompts, "section"), mock.patch.object(prompts, "warning_box")):
        patch.start()
        test.addCleanup(patch.stop)
    test.stages = record_stages(test)
    test.tmp = tempfile.TemporaryDirectory()
    test.addCleanup(test.tmp.cleanup)
    test.ctx = a_ctx(test.tmp.name)

    def started(patch):
        found = patch.start()
        test.addCleanup(patch.stop)
        return found
    test.filed = readout_world(started)


def readout_world(enter, asked: account.Asked | None = None):
    """What a readout meets beyond the tool - the network, eWeLink, the website,
    this computer's records - stood in for, each patch given to `enter` (a
    TestCase's start-and-clean-up, or an ExitStack's enter_context): DEVICE at
    192.0.2.77, as eWeLink says it is (`asked`, a made-up NEWTHING by
    default), wanted. The end screens (test_end_screens.py) run a readout in
    the same world, so the two cannot drift apart. The filing of its run."""
    asked = asked or account.Asked("1.0.0", "SN-NEW-01", "NEWTHING", [], {}, "1000abcdef")
    filed = enter(mock.patch.object(runs, "file_device"))
    for patch in (mock.patch.object(readout, "locate", return_value="192.0.2.77"),
                  # A first stage's look for its MAC alone: found nowhere, unless a test says.
                  mock.patch.object(readout, "answering_at", return_value=None),
                  # On Sonoff's firmware, not a readout's reading program left on it.
                  mock.patch.object(readout_espressif.installer, "bridge_answers", return_value=False),
                  mock.patch.object(openbeken, "is_readout", return_value=False),
                  mock.patch.object(openbeken, "is_openbeken", return_value=False),
                  mock.patch.object(account, "already_converting", return_value=None),
                  mock.patch.object(hostsys, "mac_of", return_value="12:34:56:ab:cd:ef"),
                  mock.patch.object(account, "ask_account", return_value=asked),
                  mock.patch.object(records, "remember_device"),
                  # Wanted, as the website would say: never asked of it from a test.
                  mock.patch.object(readout, "ask_wanted", return_value=readout.Wanted(True)),
                  mock.patch.object(readout, "notify", return_value=True),
                  mock.patch.object(offered_firmware, "fetch",
                                    return_value=([offered_firmware.Offered("user1.bin", "1.1.0", b"\xe9")], []))):
        enter(patch)
    return filed


def s60_asked() -> account.Asked:
    """What an S60 on Sonoff's firmware says, through eWeLink: a kind read in full."""
    from tools.autoflash import kinds
    return account.Asked("1.2.0", kinds.SONOFF_S60.stock_model, "S60TPG", [], {}, "1000abcdef")


S60_ASKED = s60_asked()


def learned(name: str, chip: str):
    """eWeLink's firmware name for the device learned as `name`, on `chip`."""
    return mock.patch.object(firmware_name, "learn", return_value=(firmware_name.Learned(name, chip, "eWeLink"), []))


class RunTests(unittest.TestCase):
    def setUp(self):
        start_run(self)

    def test_a_chip_with_no_bridge_is_sent_nothing_and_what_it_said_is_offered(self):
        with learned("FWSW-01-NEW-BK7238", "BK7238"), \
                mock.patch.object(hostsys, "run_tool") as sent, \
                mock.patch.object(readout, "offer", return_value="done") as offered:
            self.assertEqual(readout.run(self.ctx, DEVICE), "done")
        sent.assert_not_called()
        manifest, read, updates = offered.call_args.args[1:]
        self.assertEqual((manifest["firmware_name"], manifest["read"], read), ("FWSW-01-NEW-BK7238", False, None))
        self.assertEqual([item.name for item in updates], ["user1.bin"])
        self.assertEqual(manifest["offered"][0]["version"], "1.1.0")
        self.assertNotIn("1000abcdef", json.dumps(manifest))

    def test_a_device_on_another_firmware_has_its_first_stage_read_out_and_nothing_sent_to_it(self):
        # Still in the eWeLink account, converted - by this tool or by hand: its
        # record and the firmware eWeLink offers it are still worth having.
        from tools.autoflash import kinds
        for product, kind, chip, firmware in (("S60TPG", kinds.SONOFF_S60, "ESP32C3", "esphome"),
                                              ("S61STPF", kinds.SONOFF_S61, "BK7238", "openbeken")):
            converted = account.NotOnSonoff(firmware, f"192.0.2.77 is running {firmware}, not Sonoff's firmware")
            # As eWeLink knows it: a kind read in full on Sonoff's firmware.
            asked = account.Asked("1.2.0", kind.stock_model, product, [], {}, "1000abcdef")
            for batch in (None, readout.Batch()):
                with self.subTest(kind.key, batch=batch), learned(kind.wrapper_model, chip), \
                        mock.patch.object(account, "ask_account", return_value=asked) as ask, \
                        mock.patch.object(account, "already_converting", side_effect=converted) as checked, \
                        mock.patch.object(runs, "hold_device"), mock.patch.object(readout, "ask_wanted",
                                                                                  return_value=readout.Wanted(True)) as wanted, \
                        mock.patch.object(readout, "read_in_full") as espressif, \
                        mock.patch.object(readout, "read_in_full") as beken, \
                        mock.patch.object(readout, "offer", return_value="") as offered:
                    self.assertEqual(readout.run(self.ctx, record(product, kind.stock_model), batch=batch), "")
                checked.assert_called_once_with("192.0.2.77")
                espressif.assert_not_called()
                beken.assert_not_called()
                self.assertEqual(ask.call_args.args[1:], ("1000abcdef",))
                self.assertEqual(wanted.call_args.args[3], "first")
                manifest, files = offered.call_args.args[1:3]
                self.assertEqual((manifest["read"], manifest["runs"], files), (False, firmware, None))
                self.assertEqual([item.name for item in offered.call_args.args[3]], ["user1.bin"])

    def test_each_wait_is_a_stage_of_its_own(self):
        # Seen in attended emulator runs: with no stage line, the window stayed
        # blank while the readout looked for the device and asked it what it was.
        with learned("FWSW-01-NEW-BK7238", "BK7238"), mock.patch.object(readout, "offer", return_value="done"):
            readout.run(self.ctx, DEVICE)
        self.assertEqual(self.stages, [
            "2 Locating the device on your network", "complete",   # for its MAC: eWeLink's record has none
            "3 Probing the device", "complete",
            "4 Fetching the eWeLink firmware", "complete",
            # Nothing to read, so nothing to restore: no line for either.
            "5 Saving the readout", "complete"])

    def test_a_first_stage_device_eWeLink_gives_no_mac_for_is_looked_for_never_asked_for(self):
        # Its report names it by its MAC, so a readout and a later conversion
        # of the device are known as one.
        with learned("FWSW-01-NEW-BK7238", "BK7238"), mock.patch.object(readout, "offer", return_value="done"), \
                mock.patch.object(readout, "answering_at", return_value="192.0.2.88") as looked, \
                mock.patch.object(prompts, "ask_ipv4") as asked:
            readout.run(self.ctx, DEVICE)
        looked.assert_called_once_with(DEVICE)
        asked.assert_not_called()
        self.assertEqual(hostsys.mac_of.call_args.args, ("192.0.2.88",))
        self.assertEqual(readout.readouts(self.ctx)[-1].mac, "12:34:56:ab:cd:ef")
        self.assertIsNone(self.ctx.state.input("device_ip"), "its address is not the readout's")

    def test_one_found_nowhere_is_read_out_all_the_same_with_no_mac(self):
        with learned("FWSW-01-NEW-BK7238", "BK7238"), mock.patch.object(readout, "offer", return_value="done"), \
                mock.patch.object(prompts, "ask_ipv4") as asked:
            self.assertEqual(readout.run(self.ctx, DEVICE), "done")
        asked.assert_not_called()
        self.assertIsNone(readout.readouts(self.ctx)[-1].mac)

    def test_one_whose_mac_eWeLink_gives_is_not_looked_for(self):
        given = {**DEVICE, "params": {**DEVICE["params"], "staMac": "12:34:56:AB:CD:01"}}
        with learned("FWSW-01-NEW-BK7238", "BK7238"), \
                mock.patch.object(readout, "offer", return_value="done"), \
                mock.patch.object(readout, "answering_at") as looked:
            readout.run(self.ctx, given)
            looked.assert_not_called()
            # Not looked for, so no line for it: the next stage takes its number.
            self.assertEqual(self.stages[:2], ["2 Probing the device", "complete"])
        self.assertEqual(readout.readouts(self.ctx)[0].mac, "12:34:56:ab:cd:01")

    def test_one_read_in_full_restores_its_firmware_in_a_stage_of_its_own(self):
        from tools.autoflash import kinds
        s60 = record("S60TPG", kinds.SONOFF_S60.stock_model)

        def read(*_args, **_kwargs):
            readout.begin("restore")   # as each chip's readout says, between the two
            return {}, True
        with mock.patch.object(firmware_name, "learn", return_value=(None, ["no offer"])), \
                mock.patch.object(account, "ask_account", return_value=S60_ASKED), \
                mock.patch.object(runs, "hold_device"), \
                mock.patch.object(readout, "read_in_full", side_effect=read), \
                mock.patch.object(readout, "offer", return_value="done"):
            readout.run(self.ctx, s60)
        self.assertEqual(self.stages[6:], ["5 Reading the device's memory", "complete",
                                           "6 Restoring Sonoff's firmware", "complete",
                                           "7 Saving the readout", "complete"])
        self.assertEqual(self.stages[:2], ["2 Locating the device on your network", "complete"])

    def test_its_report_says_the_stage_and_question_it_stopped_at_on_either_family(self):
        # Seen: three readouts of one Beken device, all cancelled, and nothing
        # to tell where. Each family's read stops at its go-ahead alike.
        from tools.autoflash import kinds, report_upload

        def stopped_at_the_go_ahead(*_args, **_kwargs):
            with prompts._stops_at(prompts.GO_AHEAD):
                raise prompts.Declined("q")

        def restoring_then(raised):
            def read(*_args, **_kwargs):
                readout.begin("restore")
                raise raised
            return read
        for product, kind, chip in (("S60TPG", kinds.SONOFF_S60, "ESP32C3"),
                                    ("S61STPF", kinds.SONOFF_S61, "BK7238")):
            asked = account.Asked("1.2.0", kind.stock_model, product, [], {}, "1000abcdef")
            # (what the read raises, its outcome, its stage, its question)
            cases = ((stopped_at_the_go_ahead, readout.CANCELLED, "read", "go-ahead"),
                     (KeyboardInterrupt(), readout.CANCELLED, "read", None),
                     (restoring_then(errors.Abort("the device stopped answering")), readout.FAILED, "restore", None),
                     (None, readout.ACCEPTED, None, None))
            for raised, outcome, step, question in cases:
                sent = []
                with self.subTest(kind.key, outcome=outcome, step=step), learned(kind.wrapper_model, chip), \
                        mock.patch.object(report_upload, "send_readout",
                                          side_effect=lambda ctx, became, seconds: sent.append(
                                              (became.outcome, became.step, became.question))), \
                        mock.patch.object(account, "ask_account", return_value=asked), \
                        mock.patch.object(account, "already_converting"), \
                        mock.patch.object(runs, "hold_device"), \
                        mock.patch.object(readout_beken, "stock_from_offered", return_value=object()), \
                        mock.patch.object(readout, "read_in_full",
                                          side_effect=raised, return_value=({}, True)), \
                        mock.patch.object(readout, "read_in_full",
                                          side_effect=raised, return_value=({}, True)), \
                        mock.patch.object(readout, "send", return_value="r-1"), \
                        mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"):
                    try:
                        readout.run(self.ctx, record(product, kind.stock_model))
                    except BaseException:   # noqa: BLE001 - each as the readout ends it
                        pass
                    self.assertEqual(sent, [(outcome, step, question)])

    def test_its_report_says_what_its_own_check_of_sonoffs_firmware_found(self):
        # As a conversion's report: the readout firmware not answering, Sonoff's
        # firmware still did (arrival.still_on_sonoff). Each readout its own:
        # none carried over from one before it.
        from tools.autoflash import kinds, report_upload
        from tools.autoflash.routes import arrival

        def not_installed(*_args, **_kwargs):
            self.ctx.state.set_input(arrival.STOCK_CHECK, "sonoff-answers")
            raise errors.Abort(arrival.not_installed("The readout firmware"))
        asked = account.Asked("1.2.0", kinds.SONOFF_S61.stock_model, "S61STPF", [], {}, "1000abcdef")
        for raised, found in ((not_installed, "sonoff-answers"), (None, None)):
            sent = []
            with self.subTest(found=found), learned(kinds.SONOFF_S61.wrapper_model, "BK7238"), \
                    mock.patch.object(report_upload, "send_readout",
                                      side_effect=lambda ctx, became, seconds: sent.append(became.stock_check)), \
                    mock.patch.object(account, "ask_account", return_value=asked), \
                    mock.patch.object(account, "already_converting"), mock.patch.object(runs, "hold_device"), \
                    mock.patch.object(readout_beken, "stock_from_offered", return_value=object()), \
                    mock.patch.object(readout, "read_in_full", side_effect=raised,
                                      return_value=({}, True)), \
                    mock.patch.object(readout, "send", return_value="r-1"), \
                    mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"):
                try:
                    readout.run(self.ctx, record("S61STPF", kinds.SONOFF_S61.stock_model))
                except errors.Abort:
                    pass
            self.assertEqual(sent, [found])

    def test_the_stage_under_way_stops_with_the_readout(self):
        from tools.autoflash import kinds
        s60 = record("S60TPG", kinds.SONOFF_S60.stock_model)
        with mock.patch.object(firmware_name, "learn", return_value=(None, ["no offer"])), \
                mock.patch.object(account, "ask_account", return_value=S60_ASKED), \
                mock.patch.object(runs, "hold_device"):
            for batch, raised, ended in ((None, errors.NothingWritten("not confirmed"), "stopped"),
                                         (readout.Batch(), errors.NothingWritten("skipped as asked"), "skipped"),
                                         (None, errors.Abort("the read did not come through"), "stopped")):
                with self.subTest(raised=raised), mock.patch.object(readout, "read_in_full",
                                                                    side_effect=raised):
                    self.stages.clear()
                    with self.assertRaises(type(raised)):
                        readout.run(self.ctx, s60, batch=batch)
                    self.assertEqual(self.stages[-2:], ["5 Reading the device's memory", ended])

    def test_a_run_s_readout_ends_the_run_s_stage_and_carries_on_from_it(self):
        # Seen in an attended emulator run: the run's "Discovering the device"
        # stayed under way through the whole readout it turned into.
        output.stage_begin(2, "Discovering the device")
        width = mock.patch.object(output, "set_stage_width")
        laid_out = width.start()
        self.addCleanup(width.stop)
        with mock.patch.object(readout, "read_out_chosen",
                               side_effect=lambda *_: readout.begin("locate") or "read"), \
                mock.patch.object(readout, "end") as ended_with, self.assertRaises(errors.Finished) as finished:
            readout.from_run(self.ctx, [DEVICE])
        self.assertEqual(self.stages, ["2 Discovering the device", "complete",
                                       "3 Locating the device on your network"])
        # It ends as a readout on its own does, its report shown: the run says no more.
        self.assertEqual(ended_with.call_args.args[1], "read")
        self.assertEqual(str(finished.exception), "")
        self.assertEqual(laid_out.call_args.args[0], max(len(name) for _, name in readout.STAGES))

    def test_each_readout_sends_one_report_however_it_ends(self):
        # One a readout, sent as it ends, so a sitting of several sends one
        # each, all of one kind.
        from tools.autoflash import kinds, report_upload
        s60 = record("S60TPG", kinds.SONOFF_S60.stock_model)
        # (raised, batch, its outcome, whether its error is classed)
        cases = ((None, None, readout.ACCEPTED, False),
                 (errors.Abort("the device stopped answering"), None, readout.FAILED, True),
                 (prompts.QuitRun("q"), None, readout.CANCELLED, False),
                 (errors.NothingWritten("skipped as asked"), readout.Batch(), readout.SKIPPED, False),
                 (RuntimeError("a bug"), None, readout.CRASHED, False))
        for raised, batch, outcome, classed in cases:
            sent = []
            with self.subTest(outcome=outcome), \
                    mock.patch.object(report_upload, "begin_readout", side_effect=lambda ctx: sent.append("begun")), \
                    mock.patch.object(report_upload, "send_readout",
                                      side_effect=lambda ctx, became, seconds: sent.append(
                                          (became.outcome, became.error, became.mac))), \
                    mock.patch.object(firmware_name, "learn", return_value=(None, ["no offer"])), \
                    mock.patch.object(account, "ask_account", return_value=S60_ASKED), \
                    mock.patch.object(runs, "hold_device"), \
                    mock.patch.object(readout, "read_in_full",
                                      side_effect=raised, return_value=({}, True)), \
                    mock.patch.object(readout, "send", return_value="r-1"), \
                    mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"):
                try:
                    readout.run(self.ctx, s60, batch=batch)
                except BaseException:   # noqa: BLE001 - each as the readout ends it
                    pass
                classified = readout.failures.classify("the device stopped answering") if classed else None
                self.assertEqual(sent, ["begun", (outcome, classified, "12:34:56:ab:cd:ef")])

    def test_a_device_on_another_firmware_passes_its_reads_by(self):
        from tools.autoflash import kinds
        converted = account.NotOnSonoff("esphome", "192.0.2.77 is running ESPHome, not Sonoff's firmware")
        with learned(kinds.SONOFF_S60.wrapper_model, "ESP32C3"), \
                mock.patch.object(account, "ask_account", return_value=S60_ASKED), \
                mock.patch.object(account, "already_converting", side_effect=converted), \
                mock.patch.object(readout, "read_in_full", return_value=({}, True)), \
                mock.patch.object(runs, "hold_device"), mock.patch.object(readout, "offer", return_value=""):
            readout.run(self.ctx, record("S60TPG", kinds.SONOFF_S60.stock_model))
        self.assertEqual(self.stages, [
            "2 Locating the device on your network", "complete", "3 Probing the device", "complete",
            "4 Fetching the eWeLink firmware", "complete", "5 Saving the readout", "complete"])

    def test_a_kind_the_tool_knows_takes_its_own_name_when_ewelink_gives_none(self):
        from tools.autoflash import kinds
        s60 = account.Asked("1.2.0", kinds.SONOFF_S60.stock_model, "S60TPG", [], {}, "1000abcdef")
        with mock.patch.object(account, "ask_account", return_value=s60), \
                mock.patch.object(firmware_name, "learn", return_value=(None, ["no offer"])), \
                mock.patch.object(readout_espressif, "read_out", side_effect=errors.NothingWritten("stop")) as read:
            with self.assertRaises(errors.NothingWritten):
                readout.run(self.ctx, record("S60TPG", kinds.SONOFF_S60.stock_model))
        self.assertEqual(read.call_args.args[1:3], (chips.ESP32C3, kinds.SONOFF_S60.wrapper_model))
        self.assertTrue(read.call_args.kwargs["known"])

    def asked_as(self, product: str, model: str):
        asked = account.Asked("1.0.0", model, product, [], {}, "1000abcdef")
        return mock.patch.multiple(account, ask_account=mock.Mock(return_value=asked))

    def read(self, product: str, model: str, name: str, chip: str):
        """What a readout of this device sent it (the reading program, or None),
        and what it offered to send."""
        with self.asked_as(product, model), learned(name, chip), \
                mock.patch.object(readout, "read_in_full", return_value=({}, True)) as read, \
                mock.patch.object(readout, "offer", return_value="done") as offered:
            readout.run(self.ctx, record(product, model))
        return (read.call_args.args[1] if read.called else None), offered.call_args.args[1]

    def test_a_device_the_tool_has_not_seen_is_sent_nothing(self):
        # Even with a chip a bridge runs on: it could be laid out so the bridge
        # leaves it unable to start, as the BASICR4 would have been.
        sent, manifest = self.read("NEWTHING", "SN-NEW-01", "FWSW-E32-NEW-ESP32C3", "ESP32C3")
        self.assertIsNone(sent)
        self.assertFalse(manifest["read"])

    def test_what_answers_at_a_devices_address_is_checked_before_ewelink_is_asked(self):
        # account.already_converting, as a conversion's A2 does - but not on a
        # reading program a readout stopped part way left there, whose readout
        # carries on: the bridge (which answers no discovery, as Sonoff's
        # firmware would), or a Beken device's readout OpenBeken.
        from tools.autoflash import kinds
        for product, kind, chip, left_on in (("BASICR4", kinds.SONOFF_BASICR4, "ESP32C3",
                                              (readout_espressif.installer, "bridge_answers")),
                                             ("S61STPF", kinds.SONOFF_S61, "BK7238", (openbeken, "is_readout"))):
            asked = account.Asked("1.0.0", kind.stock_model, product, [], {}, "1000abcdef")
            for reading in (False, True):
                with self.subTest(kind.key, reading=reading), learned(kind.wrapper_model, chip), \
                        mock.patch.object(*left_on, return_value=reading), \
                        mock.patch.object(account, "already_converting") as checked, \
                        mock.patch.object(account, "ask_account", return_value=asked) as ask, \
                        mock.patch.object(readout, "read_in_full", return_value=({}, True)), \
                        mock.patch.object(readout_beken, "put_back", return_value="Back."), \
                        mock.patch.object(readout, "offer", return_value="done"):
                    readout.run(self.ctx, {**record(product, kind.stock_model),
                                           "params": {"staMac": "12:34:56:ab:cd:ef"}})
                self.assertEqual(checked.call_args_list, [] if reading else [mock.call("192.0.2.77")])
                self.assertEqual(ask.call_args.args[1:], ("1000abcdef",))

    def test_another_device_on_the_reader_there_is_left_alone_and_its_record_with_it(self):
        # Its record here may be all that tells it: never written over first.
        from tools.autoflash import kinds
        s61 = record("S61STPF", kinds.SONOFF_S61.stock_model)
        for why, params, words in (("another's MAC", {"staMac": "12:34:56:ab:cd:01"}, "is not 'Hall light'"),
                                   ("another's record", {}, "is not 'Hall light'"),
                                   ("neither", {}, "could not tell which device")):
            known = {"ewelink_id": "2000bbbbbb"} if why == "another's record" else {}
            with self.subTest(why), mock.patch.object(openbeken, "is_readout", return_value=True), \
                    mock.patch.object(readout_device, "own_mac", return_value="12:34:56:ab:cd:ef"), \
                    mock.patch.object(records, "read_device", return_value=known), \
                    mock.patch.object(readout_beken, "put_back") as back, \
                    self.assertRaisesRegex(readout.Abort, words):
                readout.run(self.ctx, {**s61, "params": params}, "192.0.2.77")
            records.remember_device.assert_not_called()
            self.filed.assert_not_called()
            back.assert_not_called()

    def test_a_kind_wanting_a_readout_is_read_in_full(self):
        from tools.autoflash import kinds
        minir4 = kinds.SONOFF_MINIR4
        # As the MINIR4 was until a real one was converted.
        with mock.patch.dict(kinds.STATUSES, {minir4.key: kinds.Status.READOUT_WANTED}):
            sent, _ = self.read("MINIR4", minir4.stock_model, minir4.wrapper_model, "ESP32D0WD")
        self.assertIsNotNone(sent)

    def test_a_kind_sharing_its_siblings_firmware_is_read_in_full_as_its_own(self):
        # Readout wanted as it is: its sibling's firmware name, found by its own product model.
        from tools.autoflash import kinds
        for kind in (kinds.SONOFF_POW_ELITE_20A, kinds.SONOFF_POWR316, kinds.SONOFF_TH_ELITE_16A,
                     kinds.SONOFF_THR316):
            with self.subTest(kind=kind.key):
                sent, _ = self.read(kind.only_product, kind.stock_model, kind.wrapper_model, "ESP32D0WD")
                self.assertIsNotNone(sent)
                sent, _ = self.read(kind.only_product, kind.stock_model, "FWSW-E32-OTHER-ESP32D0WDV3", "ESP32D0WD")
                self.assertIsNone(sent)

    def test_a_beken_device_left_on_its_reader_is_put_back_from_the_file_kept_where_the_offer_will_not_do(self):
        # Nothing offered, a file of another name - itself whole, on a known
        # table - or one on an unknown table: never left on the reader.
        from tools.autoflash import kinds
        s61, kept, offered = kinds.SONOFF_S61, object(), object()
        for name, in_offer, used in (("", None, kept), ("FWSW-01-OTHER-BK7238", offered, kept),
                                     (s61.wrapper_model, None, kept), (s61.wrapper_model, offered, offered)):
            asked = learned(name, "BK7238") if name else \
                mock.patch.object(firmware_name, "learn", return_value=(None, ["no offer"]))
            for left in (kept, None):
                with self.subTest(name=name, in_offer=in_offer is not None, left=left is not None), asked, \
                        self.asked_as("S61STPF", s61.stock_model), \
                        mock.patch.object(openbeken, "is_readout", return_value=True), \
                        mock.patch.object(readout_beken, "put_back", return_value="Back."), \
                        mock.patch.object(readout_beken, "saved_stock", return_value=left) as looked, \
                        mock.patch.object(readout_beken, "stock_from_offered", return_value=in_offer), \
                        mock.patch.object(readout, "read_in_full", return_value=({}, True)) as read, \
                        mock.patch.object(readout, "offer", return_value="done"):
                    readout.run(self.ctx, {**record("S61STPF", s61.stock_model),
                                           "params": {"staMac": "12:34:56:ab:cd:ef"}})
                    looked.assert_called_once_with("12:34:56:ab:cd:ef", s61)
                    if left is None and used is kept:
                        read.assert_not_called()   # as before: only what eWeLink says is kept
                    else:
                        self.assertIs(read.call_args.args[3], used)
                        self.assertEqual(read.call_args.args[4], s61.wrapper_model)

    def test_a_beken_kind_is_read_in_full_only_on_an_offered_file_that_names_its_firmware(self):
        # Never on the name its kind has alone: the Type E's is inferred, and
        # Sonoff's firmware is put back from that file.
        from tools.autoflash import kinds
        type_e = kinds.SONOFF_WS01_TYPE_E
        with mock.patch.object(readout.readout_beken, "stock_from_offered", return_value=object()):
            for name, read in ((type_e.wrapper_model, True), ("FWSW-01-WS01E-BK7238", False)):
                with self.subTest(name):
                    sent, _ = self.read(type_e.only_product, type_e.stock_model, name, "BK7238")
                    self.assertEqual(sent is not None, read)
        for kind in (kind for kind in kinds.EVERY if kind.family == "beken"):
            self.assertIsNone(readout.readout_beken.learned_of(kind))

    def test_a_listed_product_under_another_firmware_name_is_sent_nothing(self):
        # A variant sharing the product model - a Matter version, say - is not the kind.
        from tools.autoflash import kinds
        sent, _ = self.read("S60TPG", kinds.SONOFF_S60.stock_model, "FWSW-E32S60M-S60M-ESP32C3", "ESP32C3")
        self.assertIsNone(sent)

    def test_a_kind_not_supported_yet_is_sent_nothing(self):
        from tools.autoflash import kinds
        nspanel = kinds.SONOFF_NSPANEL
        self.assertIs(nspanel.status, kinds.Status.NOT_SUPPORTED)
        sent, _ = self.read("NSPANEL", nspanel.stock_model, nspanel.wrapper_model, "ESP32D0WD")
        self.assertIsNone(sent)

    def test_what_it_keeps_of_the_device_and_learns_its_name_from(self):
        from tools.autoflash import kinds
        basicr4 = kinds.SONOFF_BASICR4
        offers = {"offers": [{"version": "1.1.0", "binList": []}]}
        asked = account.Asked("1.0.0", basicr4.stock_model, "BASICR4", [], offers, "1000abcdef")
        with mock.patch.multiple(account, ask_account=mock.Mock(return_value=asked)), \
                learned(basicr4.wrapper_model, "ESP32C3"), \
                mock.patch.object(readout, "read_in_full", return_value=({}, True)), \
                mock.patch.object(readout, "offer", return_value="done"):
            readout.run(self.ctx, record("BASICR4", basicr4.stock_model))
            self.assertEqual(firmware_name.learn.call_args.args[0], offers["offers"])
        kept = {"device_ip": "192.0.2.77", "device_mac": "12:34:56:ab:cd:ef", "stock_version": "1.0.0",
                "product_model": "BASICR4", readout.STATE_KEY: "started"}
        self.assertEqual({key: self.ctx.state.input(key) for key in kept}, kept)
        records.remember_device.assert_called_once_with(
            "12:34:56:ab:cd:ef", ewelink_name="Hall light", ewelink_id="1000abcdef", model="BASICR4")

    def test_its_run_is_filed_under_the_device_as_a_conversions_is(self):
        device = {**DEVICE, "params": {**DEVICE["params"], "staMac": "12:34:56:AB:CD:EF"}}
        with learned("FWSW-01-NEW-BK7238", "BK7238"), mock.patch.object(readout, "offer", return_value="done"):
            readout.run(self.ctx, device)
        self.assertEqual(self.filed.call_args.args[1], "12:34:56:ab:cd:ef")
        self.assertEqual(self.ctx.state.input("device_mac"), "12:34:56:ab:cd:ef")


class NotWantedTests(unittest.TestCase):
    """A readout that would add nothing, or one the day has no room for:
    nothing more is done - but the owner may still ask to be told."""

    def setUp(self):
        start_run(self)
        readout.ask_wanted.return_value = readout.Wanted(False, "held")
        for patch in (mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"),
                      mock.patch.object(prompts, "UNATTENDED", False)):
            patch.start()
            self.addCleanup(patch.stop)

    def run_basicr4(self, **extra):
        from tools.autoflash import kinds
        basicr4 = kinds.SONOFF_BASICR4
        asked = account.Asked("1.1.0", basicr4.stock_model, "BASICR4", [], {}, "1000abcdef")
        with learned(basicr4.wrapper_model, "ESP32C3"), \
                mock.patch.multiple(account, ask_account=mock.Mock(return_value=asked)), \
                mock.patch.object(readout, "read_in_full") as read, \
                mock.patch.object(readout, "offer") as offered:
            said = readout.run(self.ctx, {**record("BASICR4", basicr4.stock_model), **extra})
        read.assert_not_called()
        offered.assert_not_called()
        offered_firmware.fetch.assert_not_called()
        return said

    def test_nothing_is_fetched_sent_to_it_or_sent_in_and_it_asks_as_a_whole_readout(self):
        said = self.run_basicr4(params={"fwVersion": "1.1.0", "staMac": "12:34:56:AB:CD:EF"})
        # Said with the report (readout.end), and the report says so too.
        self.assertEqual((said, ended(self.ctx)[-1][1]),
                         ("Not needed: the website has what it needs of this device already.", readout.UNNEEDED))
        product, model, version, stage, _, device = readout.ask_wanted.call_args.args
        self.assertEqual((product, version, stage), ("BASICR4", "1.1.0", "whole"))
        # The device, as its report names it, so the website counts devices, not questions.
        self.assertEqual(device, report_data.device_hash("12:34:56:ab:cd:ef"))

    def test_why_is_shown_and_nothing_asked(self):
        # On the screen, not the log alone - and not in the stage, whose notes
        # go as it passes, leaving "Nothing was read out." with no why: said
        # under the report's headline (readout.end). The email question waits
        # for the tool's exit (signup).
        with mock.patch.object(prompts, "ask_choice") as asked:
            self.assertEqual(self.run_basicr4(), "Not needed: the website has what it needs of this device already.")
        asked.assert_not_called()
        readout.notify.assert_not_called()

    def test_in_a_batch_it_says_so_and_the_rest_go_on(self):
        with learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"):
            said = readout.run_all(self.ctx, [DEVICE, {**DEVICE, "deviceid": "1000fedcba", "name": "Porch"}])
        self.assertEqual((said, ended(self.ctx)), ("", [(HALL, readout.UNNEEDED, ""), (PORCH, readout.UNNEEDED, "")]))

    def test_a_sender_at_its_daily_limit_ends_a_batch_there_too(self):
        readout.ask_wanted.return_value = readout.Wanted(False, "limit")
        with learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"):
            said = readout.run_all(self.ctx, [DEVICE, {**DEVICE, "deviceid": "1000fedcba", "name": "Porch"}])
        self.assertEqual(readout.ask_wanted.call_count, 1)
        self.assertEqual((said, ended(self.ctx)), ("", [(HALL, readout.WEBSITE_FULL, readout.LIMIT_TODAY),
                                                         (PORCH, readout.WEBSITE_FULL, readout.LIMIT_TODAY)]))

    def test_a_full_day_ends_a_batch_there(self):
        readout.ask_wanted.return_value = readout.Wanted(False, "full")
        with learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"):
            said = readout.run_all(self.ctx, [DEVICE, {**DEVICE, "deviceid": "1000fedcba", "name": "Porch"}])
        self.assertEqual(readout.ask_wanted.call_count, 1)
        self.assertEqual((said, ended(self.ctx)), ("", [(HALL, readout.WEBSITE_FULL, readout.FULL_TODAY),
                                                         (PORCH, readout.WEBSITE_FULL, readout.FULL_TODAY)]))

    def test_a_full_store_ends_a_batch_there_and_says_a_day_will_not_do(self):
        readout.ask_wanted.return_value = readout.Wanted(False, "store-full")
        with learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"):
            said = readout.run_all(self.ctx, [DEVICE, {**DEVICE, "deviceid": "1000fedcba", "name": "Porch"}])
        self.assertEqual(readout.ask_wanted.call_count, 1)
        self.assertEqual((said, ended(self.ctx)), ("", [(HALL, readout.WEBSITE_FULL, readout.STORE_FULL),
                                                         (PORCH, readout.WEBSITE_FULL, readout.STORE_FULL)]))
        self.assertNotIn("tomorrow", readout.STORE_FULL)


class HeldFirmwareTests(unittest.TestCase):
    """The files eWeLink offers that the website holds already: left out."""

    OFFERS = {"offers": [{"version": "1.1.0", "binList": [
        {"name": "user1.bin", "downloadUrl": "https://example.com/user1.bin", "digest": "A" * 64},
        {"name": "user2.bin", "downloadUrl": "https://example.com/user2.bin", "digest": "b" * 64}]}]}

    def setUp(self):
        start_run(self)
        asked = account.Asked("1.0.0", "SN-NEW-01", "NEWTHING", [], self.OFFERS, "1000abcdef")
        for patch in (mock.patch.object(account, "ask_account", return_value=asked),
                      mock.patch.object(account, "ask_account", return_value=asked)):
            patch.start()
            self.addCleanup(patch.stop)
        readout.ask_wanted.return_value = readout.Wanted(True, "", frozenset({"a" * 64}))

    def test_the_digests_go_with_the_question_and_a_held_file_is_not_fetched(self):
        with learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"), mock.patch.object(readout, "offer", return_value="done") as offered:
            readout.run(self.ctx, DEVICE)
        self.assertEqual(readout.ask_wanted.call_args.args[4], ["a" * 64, "b" * 64])
        self.assertEqual(offered_firmware.fetch.call_args.kwargs["skip"], frozenset({"a" * 64}))
        manifest = offered.call_args.args[1]
        self.assertIn({"file": None, "version": "1.1.0", "sha256": "a" * 64, "held": True}, manifest["offered"])

    def test_at_most_eight_digests_go_with_the_question(self):
        offers = [{"version": "1.1.0", "binList": [{"digest": f"{n:x}" * 64} for n in range(10)]}]
        self.assertEqual(readout.offered_digests(offers), [f"{n:x}" * 64 for n in range(8)])
        self.assertEqual(len(readout.offered_digests(offers, versions=True)), 10)

    def test_a_beken_device_read_in_full_still_fetches_it_to_put_sonoff_back_but_does_not_send_it(self):
        from tools.autoflash import kinds
        s61 = kinds.SONOFF_S61
        held = offered_firmware.Offered("user1.bin", "1.1.0", b"held")
        readout.ask_wanted.return_value = readout.Wanted(True, "", frozenset({held.sha256}))
        offered_firmware.fetch.return_value = ([held], [])
        asked = account.Asked("1.0.2", s61.stock_model, "S61STPF", [], self.OFFERS, "1000abcdef")
        with mock.patch.multiple(account, ask_account=mock.Mock(return_value=asked)):
            with learned(s61.wrapper_model, "BK7238"), \
                    mock.patch.object(readout_beken, "stock_from_offered", return_value=mock.Mock()), \
                    mock.patch.object(readout, "read_in_full", return_value=({}, True)), \
                    mock.patch.object(readout, "offer", return_value="done") as offered:
                readout.run(self.ctx, record("S61STPF", s61.stock_model))
        self.assertEqual(offered_firmware.fetch.call_args.kwargs["skip"], frozenset())
        self.assertEqual(offered.call_args.args[3], [])
        # Not sent, so named by its SHA-256 alone: no file the website would look for.
        self.assertEqual(offered.call_args.args[1]["offered"],
                         [{"file": None, "version": "1.1.0", "sha256": held.sha256, "held": True}])


class NotifyTests(unittest.TestCase):
    """An owner's address, to be emailed as more devices are supported."""

    def test_one_request_naming_each_device_and_readout_once(self):
        with mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"), \
                mock.patch.object(readout, "light_post", return_value={}) as posted:
            self.assertTrue(readout.notify("me@example.com", [("NSPanel", "E32-MSW-NX"), ("NSPanel", "E32-MSW-NX"),
                                                              ("NEWTHING", ""), ("", "x")],
                                           ["2026-11-07-0123456789ab", "2026-11-07-0123456789ab"]))
            path, value = posted.call_args.args
            readout.notify("me@example.com", [], update=True)
        self.assertEqual((path, value["email"]), ("/notify", "me@example.com"))
        self.assertEqual(value["devices"], [{"model": "NSPanel", "stock_model": "E32-MSW-NX"},
                                            {"model": "NEWTHING", "stock_model": "-"}])
        self.assertEqual(value["readouts"], ["2026-11-07-0123456789ab"])
        self.assertIs(value["update"], False)   # a sign-up: confirmed by email if it is not yet
        self.assertIs(posted.call_args.args[1]["update"], True)

    def test_sent_as_the_tool_exits_with_a_short_wait_shown(self):
        # Seen: a sign-up the website did not answer kept its owner at the
        # exit for close to a minute - three tries, each waiting out its
        # time - with nothing on the screen. One not sent goes next sitting.
        shown = []

        @contextlib.contextmanager
        def working(text):
            shown.append(text)
            yield
        with mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"), \
                mock.patch.object(output, "working", working), \
                mock.patch.object(readout, "light_post", return_value={}) as posted:
            readout.notify("me@example.com", [])
            readout.notify("me@example.com", [], update=True)
        self.assertEqual(shown, ["Sending your email sign-up...", "Updating your email sign-up..."])
        waits, timeout = posted.call_args.kwargs["waits"], posted.call_args.kwargs["timeout"]
        self.assertEqual((waits, timeout), (readout.NOTIFY_WAITS, readout.NOTIFY_TIMEOUT))
        self.assertGreaterEqual(len(waits), 1)   # a blip is still tried again
        self.assertLessEqual((len(waits) + 1) * timeout + sum(waits), 20)   # the longest it can keep someone

    def test_with_no_device_seen_it_still_asks(self):
        with mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"), \
                mock.patch.object(readout, "light_post", return_value={}) as posted:
            self.assertTrue(readout.notify("me@example.com", []))
        self.assertEqual((posted.call_args.args[1]["devices"], posted.call_args.args[1]["readouts"]), ([], []))

    def test_never_from_a_test_run_and_never_raises(self):
        with mock.patch.object(readout, "upload_url", return_value=None):
            self.assertFalse(readout.notify("me@example.com", [("NSPanel", "x")]))
        with mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"), \
                mock.patch.object(readout, "light_post", side_effect=OSError("refused")), \
                mock.patch.object(output, "log_only"):
            self.assertFalse(readout.notify("me@example.com", [("NSPanel", "x")]))

    def test_at_most_twenty_devices_and_readouts_in_one_sign_up(self):
        with mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"), \
                mock.patch.object(readout, "light_post", return_value={}) as posted:
            readout.notify("me@example.com", [(f"P{n}", "m") for n in range(30)],
                           [f"2026-11-07-{n:012x}" for n in range(30)])
        self.assertEqual(len(posted.call_args.args[1]["devices"]), readout.NOTIFY_MOST)
        self.assertEqual(len(posted.call_args.args[1]["readouts"]), readout.NOTIFY_MOST)

    def test_a_readout_sent_again_is_remembered_for_the_sign_up(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"), \
                mock.patch.object(readout, "send", side_effect=["2026-11-07-0123456789ab", readout.ENOUGH]), \
                mock.patch.object(readout.signup, "SITTING", readout.signup.Sitting()):
            kept = Path(tmp) / readout.NAME
            kept.write_bytes(b"a readout")
            readout.send_saved(kept)
            readout.send_saved(kept)   # one the website has enough of: no reference
            self.assertEqual(list(readout.signup.SITTING.readouts), ["2026-11-07-0123456789ab"])

    def test_a_readout_taken_is_remembered_for_the_sign_up(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(output, "say"), \
                mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"), \
                mock.patch.object(readout, "send", return_value="2026-11-07-0123456789ab"), \
                mock.patch.object(readout.signup, "SITTING", readout.signup.Sitting()):
            readout.offer(a_ctx(tmp), MANIFEST, None)
            self.assertEqual(list(readout.signup.SITTING.readouts), ["2026-11-07-0123456789ab"])


class ProofProgressTests(unittest.TestCase):
    def test_each_wait_turns_the_stages_spinner(self):
        # Outside a stage nothing else moves: an owner left looking at a still
        # screen for a minute may take it to have stopped.
        shown = []

        @contextlib.contextmanager
        def working(text):
            shown.append(text)
            yield

        answers = iter([urllib.error.HTTPError("u", 429, "too many", {}, io.BytesIO(b"{}")), None])

        def opened(request, timeout):
            failed = next(answers)
            if failed:
                raise failed
            return io.BytesIO(b'{"id": "r-1"}')
        with mock.patch.object(output, "working", working), mock.patch.object(readout, "PROOF_BITS", 8), \
                mock.patch.object(readout.hostsys, "urlopen", side_effect=opened), \
                mock.patch.object(readout.time, "sleep"):
            self.assertEqual(readout.send(b"data", "http://127.0.0.1:9/readout"), "r-1")
        self.assertEqual([text.split(":")[0] for text in shown], ["Preparing to send - a few seconds to a minute or two...",
                                                                 "The website takes two readouts a minute"])


class FirstStageTests(unittest.TestCase):
    """A device the tool has not seen: everything from eWeLink, nothing asked of it."""

    def setUp(self):
        start_run(self)

    def test_it_needs_no_address_and_is_never_asked_for_one(self):
        # So a device answering no discovery - a Matter one, say - is read out
        # too. Its MAC alone may be looked for, for its report (RunTests).
        with learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"), mock.patch.object(readout, "offer", return_value="done"):
            readout.run(self.ctx, DEVICE)
        readout.locate.assert_not_called()
        self.assertEqual(account.ask_account.call_args.args[1], "1000abcdef")

    def test_with_nothing_from_its_cloud_the_accounts_record_is_sent(self):
        failed = mock.Mock(side_effect=errors.Abort("no OTA model"))
        with mock.patch.object(account, "ask_account", failed), \
                mock.patch.object(firmware_name, "learn", return_value=(None, ["no offer"])), \
                mock.patch.object(readout, "offer", return_value="done") as offered:
            self.assertEqual(readout.run(self.ctx, DEVICE), "done")
        manifest = offered.call_args.args[1]
        self.assertEqual((manifest["model"], manifest["stock_model"], manifest["stock_version"], manifest["read"]),
                         ("NEWTHING", "SN-ESP32C3-NEW-01", "1.0.0", False))

    def test_a_device_eWeLink_names_no_product_model_of_is_sent_as_dash(self):
        nameless = account.Asked("1.0.0", "SN-ESP32C3-NEW-01", "", [], {}, "1000abcdef")
        with mock.patch.object(account, "ask_account", return_value=nameless), \
                mock.patch.object(firmware_name, "learn", return_value=(None, ["no offer"])), \
                mock.patch.object(readout, "offer", return_value="done") as offered:
            readout.run(self.ctx, {**DEVICE, "productModel": ""})
        self.assertEqual(offered.call_args.args[1]["model"], "-")


TOKEN = "Ab3" * 10 + "Z9"
LINKED = {"offers": [{"version": "1.1.0", "binList": [
    {"name": "user1.bin", "downloadUrl": f"https://example.com/ota/rom/{TOKEN}/user1.bin?a=1", "digest": "a" * 64},
    {"name": "user2.bin", "downloadUrl": f"https://example.com/ota/rom/{TOKEN}/user2.bin", "digest": "b" * 64}]}]}


class LinksTests(unittest.TestCase):
    """Where the website asks for links: a first stage's, each file's link and
    SHA-256, sent to /offers; a whole readout's in its manifest. Nothing
    downloaded, but for a Beken device read in full."""

    def setUp(self):
        start_run(self)
        readout.ask_wanted.return_value = readout.Wanted(True, send="links")
        for patch in (mock.patch.object(account, "ask_account", return_value=account.Asked(
                          "1.0.0", "SN-NEW-01", "NEWTHING", [], LINKED, "1000abcdef")),
                      mock.patch.object(readout, "send_offers", return_value=("links", [("taken", "")]))):
            patch.start()
            self.addCleanup(patch.stop)

    def first_stage(self, batch=None):
        device = {**DEVICE, "params": {**DEVICE["params"], "staMac": "12:34:56:AB:CD:EF"}}
        with learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"), mock.patch.object(readout, "offer") as offered:
            said = readout.run(self.ctx, device, batch=batch)
        offered.assert_not_called()   # no readout made or uploaded
        return said

    def test_a_device_eWeLink_names_no_product_model_of_is_offered_as_dash(self):
        self.assertEqual(readout.an_offer("", "SN-NEW-01", "1.0.0", [], None)["model"], "-")

    def test_its_offer_goes_to_offers_and_nothing_is_downloaded(self):
        self.assertEqual(self.first_stage(), "")
        offered_firmware.fetch.assert_not_called()
        (sent,), = readout.send_offers.call_args.args
        self.assertEqual(sent, {"model": "NEWTHING", "stock_model": "SN-NEW-01", "stock_version": "1.0.0",
                                "files": [
                                    {"name": "user1.bin", "version": "1.1.0", "sha256": "a" * 64,
                                     "path": f"/ota/rom/{TOKEN}/user1.bin"},
                                    {"name": "user2.bin", "version": "1.1.0", "sha256": "b" * 64,
                                     "path": f"/ota/rom/{TOKEN}/user2.bin"}]})
        self.assertNotIn("1000abcdef", json.dumps(sent))
        self.assertEqual(ended(self.ctx), [(HALL, readout.ACCEPTED, "")])

    def test_its_stages_are_a_first_stage_s(self):
        self.first_stage()
        self.assertEqual([line for line in self.stages if line[0].isdigit()],
                         ["2 Probing the device", "3 Fetching the eWeLink firmware", "4 Saving the readout"])

    def test_how_it_ends_is_the_website_s_answer(self):
        for answer, outcome, said in ((("have", ""), readout.UNNEEDED, ""),
                                      (("full", ""), readout.WEBSITE_FULL, "Not read out: the website has taken "
                                                                           "all the readouts it can today. Try "
                                                                           "again tomorrow.")):
            with self.subTest(answer=answer):
                readout.send_offers.return_value = ("links", [answer])
                self.assertEqual(self.first_stage(), said)
                self.assertEqual(ended(self.ctx)[-1][1], outcome)

    def test_one_turned_down_or_not_sent_fails_and_nothing_is_kept(self):
        for problem in ([("refused", "not a model this tool sends")], OSError("down")):
            with self.subTest(problem=problem):
                if isinstance(problem, Exception):
                    readout.send_offers.side_effect = problem
                else:
                    readout.send_offers.return_value = ("links", problem)
                with self.assertRaisesRegex(errors.Abort, "not a model|could not be sent"):
                    self.first_stage()
                self.assertEqual(ended(self.ctx)[-1][1], readout.FAILED)
                self.assertEqual(list(Path(self.tmp.name).glob("*.tar")), [])

    def test_in_a_batch_one_with_no_room_lets_the_rest_go_on(self):
        readout.send_offers.return_value = ("links", [("full", "")])
        with learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"), mock.patch.object(readout, "offer") as offered:
            said = readout.run_all(self.ctx, [DEVICE, {**DEVICE, "deviceid": "1000fedcba", "name": "Porch"}])
        offered.assert_not_called()
        self.assertEqual((said, ended(self.ctx)), ("", [(HALL, readout.WEBSITE_FULL, readout.FULL_TODAY),
                                                         (PORCH, readout.WEBSITE_FULL, readout.FULL_TODAY)]))

    def test_without_links_asked_for_its_files_are_sent_as_ever(self):
        readout.ask_wanted.return_value = readout.Wanted(True)
        with learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"), mock.patch.object(readout, "offer", return_value="") as offered:
            readout.run(self.ctx, DEVICE)
        offered_firmware.fetch.assert_called_once()
        offered.assert_called_once()
        readout.send_offers.assert_not_called()

    def whole(self, product: str, kind, chip: str, reader, offers=LINKED) -> mock.Mock:
        """A whole readout of `kind` taken, its offer() stood in for."""
        asked = account.Asked("1.1.0", kind.stock_model, product, [], offers, "1000abcdef")
        with mock.patch.multiple(account, ask_account=mock.Mock(return_value=asked)), \
                learned(kind.wrapper_model, chip), mock.patch.object(readout, "read_in_full",
                                                                    return_value=({"flash.bin": b"\xe9"}, True)), \
                mock.patch.object(readout_beken, "stock_from_offered", return_value=mock.Mock()), \
                mock.patch.object(readout, "offer", return_value="") as offered:
            readout.run(self.ctx, record(product, kind.stock_model))
        readout.send_offers.assert_not_called()   # its memory goes as a readout, not to /offers
        return offered

    def test_a_whole_readout_sends_links_of_its_offered_files_and_downloads_none(self):
        from tools.autoflash import kinds
        readout.ask_wanted.return_value = readout.Wanted(True, "", frozenset({"a" * 64}), "links")
        offered = self.whole("BASICR4", kinds.SONOFF_BASICR4, "ESP32C3", readout_espressif)
        offered_firmware.fetch.assert_not_called()
        manifest, files, updates = offered.call_args.args[1:]
        self.assertEqual(manifest["offered"], [
            {"file": None, "version": "1.1.0", "sha256": "a" * 64, "held": True},
            {"file": None, "version": "1.1.0", "sha256": "b" * 64, "link": f"/ota/rom/{TOKEN}/user2.bin"}])
        self.assertEqual(manifest["cloud"], "ewelink")
        names = tarfile.open(fileobj=io.BytesIO(readout.package(manifest, files, updates))).getnames()
        self.assertEqual(names, ["manifest.json", "flash.bin.xz"])   # no file under offered/

    def test_one_with_every_file_held_names_no_cloud(self):
        from tools.autoflash import kinds
        readout.ask_wanted.return_value = readout.Wanted(True, "", frozenset({"a" * 64, "b" * 64}), "links")
        manifest = self.whole("BASICR4", kinds.SONOFF_BASICR4, "ESP32C3", readout_espressif).call_args.args[1]
        self.assertEqual([item.get("held") for item in manifest["offered"]], [True, True])
        self.assertNotIn("cloud", manifest)

    def test_a_file_whose_link_has_another_shape_goes_as_a_file_beside_the_links(self):
        from tools.autoflash import kinds
        other = offered_firmware.Offered("user2.bin", "1.1.0", b"\xe9other")
        offers = {"offers": [{"version": "1.1.0", "binList": [
            LINKED["offers"][0]["binList"][0],
            {"name": "user2.bin", "downloadUrl": "https://example.com/rom/user2.bin", "digest": other.sha256}]}]}
        offered_firmware.fetch.return_value = ([other], [])
        offered = self.whole("BASICR4", kinds.SONOFF_BASICR4, "ESP32C3", readout_espressif, offers)
        self.assertEqual(offered_firmware.fetch.call_args.kwargs["skip"], frozenset({"a" * 64}))
        manifest, files, updates = offered.call_args.args[1:]
        self.assertEqual(manifest["offered"], [
            {"file": "offered/user2.bin", "version": "1.1.0", "size": len(other.data), "sha256": other.sha256},
            {"file": None, "version": "1.1.0", "sha256": "a" * 64, "link": f"/ota/rom/{TOKEN}/user1.bin"}])
        self.assertEqual(manifest["cloud"], "ewelink")
        names = tarfile.open(fileobj=io.BytesIO(readout.package(manifest, files, updates))).getnames()
        self.assertEqual(names, ["manifest.json", "offered/user2.bin", "flash.bin.xz"])

    def test_a_first_stage_with_a_link_of_another_shape_goes_as_files(self):
        offers = {"offers": [{"version": "1.1.0", "binList": [
            LINKED["offers"][0]["binList"][0],
            {"name": "user2.bin", "downloadUrl": "https://example.com/rom/user2.bin", "digest": "b" * 64}]}]}
        with mock.patch.multiple(account, ask_account=mock.Mock(return_value=account.Asked(
                    "1.0.0", "SN-NEW-01", "NEWTHING", [], offers, "1000abcdef"))), \
                learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"), \
                mock.patch.object(readout, "offer", return_value="") as offered:
            readout.run(self.ctx, DEVICE)
        readout.send_offers.assert_not_called()
        offered_firmware.fetch.assert_called_once()
        manifest, _, updates = offered.call_args.args[1:]
        self.assertEqual([item.name for item in updates], ["user1.bin"])
        self.assertNotIn("cloud", manifest)
        self.assertTrue(all("link" not in item for item in manifest["offered"]))

    def test_a_file_whose_link_is_fit_for_review_goes_as_a_file_naming_its_url(self):
        from tools.autoflash import kinds
        other = offered_firmware.Offered("user2.bin", "1.1.0", b"\xe9other")
        offers = {"offers": [{"version": "1.1.0", "binList": [
            LINKED["offers"][0]["binList"][0],
            {"name": "user2.bin", "downloadUrl": "http://eu-otadl.coolkit.cc:8088/rom/user2.bin?sign=x#y",
             "digest": other.sha256}]}]}
        offered_firmware.fetch.return_value = ([other], [])
        offered = self.whole("BASICR4", kinds.SONOFF_BASICR4, "ESP32C3", readout_espressif, offers)
        manifest, files, updates = offered.call_args.args[1:]
        self.assertEqual(manifest["offered"], [
            {"file": "offered/user2.bin", "version": "1.1.0", "size": len(other.data), "sha256": other.sha256,
             "url": "http://eu-otadl.coolkit.cc:8088/rom/user2.bin"},
            {"file": None, "version": "1.1.0", "sha256": "a" * 64, "link": f"/ota/rom/{TOKEN}/user1.bin"}])
        names = tarfile.open(fileobj=io.BytesIO(readout.package(manifest, files, updates))).getnames()
        self.assertEqual(names, ["manifest.json", "offered/user2.bin", "flash.bin.xz"])   # the file still sent

    def test_a_first_stage_with_a_link_fit_for_review_goes_as_files_naming_its_url(self):
        two = offered_firmware.Offered("user2.bin", "1.1.0", b"\xe9two")
        offers = {"offers": [{"version": "1.1.0", "binList": [
            {"name": "user2.bin", "downloadUrl": "https://cn-otadl.coolkit.cn/rom/user2.bin?deviceid=x",
             "digest": two.sha256}]}]}
        offered_firmware.fetch.return_value = ([two], [])
        with mock.patch.multiple(account, ask_account=mock.Mock(return_value=account.Asked(
                    "1.0.0", "SN-NEW-01", "NEWTHING", [], offers, "1000abcdef"))), \
                learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"), \
                mock.patch.object(readout, "offer", return_value="") as offered:
            readout.run(self.ctx, DEVICE)
        readout.send_offers.assert_not_called()
        manifest, _, updates = offered.call_args.args[1:]
        self.assertEqual(updates, [two])
        self.assertEqual(manifest["offered"], [{"file": "offered/user2.bin", "version": "1.1.0", "size": len(two.data),
                                                "sha256": two.sha256, "url": "https://cn-otadl.coolkit.cn/rom/user2.bin"}])
        self.assertEqual(manifest["cloud"], "ewelink")

    def test_a_link_naming_the_device_goes_as_a_file_alone(self):
        two = offered_firmware.Offered("user2.bin", "1.1.0", b"\xe9two")
        # The run's sign-in, as own_marks reads it: a link holding any of it is its owner's.
        self.ctx.ewelink = SimpleNamespace(held=("eu", {"at": "a7" * 20, "rt": "b8" * 20,
                                                        "user": {"apikey": "12345678-1234-4abc-8def-123456789abc"}}))
        for link in ("https://cn-otadl.coolkit.cn/rom/1000ABCDEF/user2.bin",
                     "https://cn-otadl.coolkit.cn/rom/user2.bin?mac=12-34-56-ab-cd-ef",
                     "https://cn-otadl.coolkit.cn/rom/123456abcdef.bin",
                     "https://cn-otadl.coolkit.cn/rom/123456abcdf0.bin",
                     f"https://cn-otadl.coolkit.cn/rom/{'a7' * 20}/user2.bin",
                     f"https://cn-otadl.coolkit.cn/rom/{'B8' * 20}/user2.bin",
                     "https://cn-otadl.coolkit.cn/rom/123456781234_4ABC_8DEF_123456789ABC/user2.bin"):
            with self.subTest(link=link):
                offers = {"offers": [{"version": "1.1.0", "binList": [
                    {"name": "user2.bin", "downloadUrl": link, "digest": two.sha256}]}]}
                offered_firmware.fetch.return_value = ([two], [])
                with mock.patch.multiple(account, ask_account=mock.Mock(return_value=account.Asked(
                            "1.0.0", "SN-NEW-01", "NEWTHING", [], offers, "1000abcdef"))), \
                        learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"), \
                        mock.patch.object(readout, "offer", return_value="") as offered:
                    readout.run(self.ctx, {**DEVICE, "params": {**DEVICE["params"], "staMac": "12:34:56:AB:CD:EF"}})
                manifest = offered.call_args.args[1]
                self.assertEqual([item["file"] for item in manifest["offered"]], ["offered/user2.bin"])
                self.assertNotIn("url", manifest["offered"][0])
                self.assertNotIn("cloud", manifest)

    def test_a_beken_device_read_in_full_still_fetches_them_to_put_sonoff_back_but_sends_links(self):
        from tools.autoflash import kinds
        stock = offered_firmware.Offered("user1.bin", "1.1.0", b"\xe9stock")
        offers = {"offers": [{"version": "1.1.0", "binList": [
            {"name": "user1.bin", "downloadUrl": f"https://example.com/ota/rom/{TOKEN}/user1.bin",
             "digest": stock.sha256}]}]}
        offered_firmware.fetch.return_value = ([stock], [])
        offered = self.whole("S61STPF", kinds.SONOFF_S61, "BK7238", readout_beken, offers)
        self.assertEqual(offered_firmware.fetch.call_args.kwargs["skip"], frozenset())
        manifest, _, updates = offered.call_args.args[1:]
        self.assertEqual(updates, [])
        self.assertEqual([item["link"] for item in manifest["offered"]], [f"/ota/rom/{TOKEN}/user1.bin"])

    def test_a_whole_readout_taking_files_carries_them_as_ever(self):
        from tools.autoflash import kinds
        readout.ask_wanted.return_value = readout.Wanted(True)
        offered = self.whole("BASICR4", kinds.SONOFF_BASICR4, "ESP32C3", readout_espressif)
        offered_firmware.fetch.assert_called_once()
        manifest, _, updates = offered.call_args.args[1:]
        self.assertEqual([item.name for item in updates], ["user1.bin"])
        self.assertEqual(manifest["offered"], [{"file": "offered/user1.bin", "version": "1.1.0", "size": 1,
                                                "sha256": updates[0].sha256}])
        self.assertNotIn("cloud", manifest)


class SendOffersTests(unittest.TestCase):
    """POST /offers: the offers as the API takes them, with light work, at
    most OFFERS_PER_REQUEST a request, an answer for each."""

    def test_one_request_with_light_work_beside_where_readouts_go(self):
        posted = []

        def light_post(path, value, **_):
            posted.append((path, value))
            return {"send": "links", "offers": [{"result": "taken"}, {"result": "refused", "why": "bad path"}]}
        with mock.patch.object(readout, "light_post", side_effect=light_post):
            self.assertEqual(readout.send_offers([{"model": "A"}, {"model": "B"}]),
                             ("links", [("taken", ""), ("refused", "bad path")]))
        (path, value), = posted
        self.assertEqual(path, "/offers")
        self.assertEqual(value, {"format": 1, "tool_version": readout.__version__, "cloud": "ewelink",
                                 "offers": [{"model": "A"}, {"model": "B"}]})

    def test_more_than_a_request_carries_go_in_the_next(self):
        sizes = []

        def light_post(path, value, **_):
            sizes.append(len(value["offers"]))
            return {"send": "links", "offers": [{"result": "have"}] * len(value["offers"])}
        with mock.patch.object(readout, "light_post", side_effect=light_post):
            _, results = readout.send_offers([{"model": str(n)} for n in range(readout.OFFERS_PER_REQUEST + 3)])
        self.assertEqual(sizes, [readout.OFFERS_PER_REQUEST, 3])
        self.assertEqual(len(results), readout.OFFERS_PER_REQUEST + 3)

    def test_a_request_is_never_larger_than_the_website_takes(self):
        big = {"model": "A", "files": [{"path": "p" * 1000}]}
        sizes = []

        def light_post(path, value, **_):
            body = json.dumps({**value, "nonce": "0" * 16}).encode()
            self.assertLessEqual(len(body), readout.OFFERS_MAX_BYTES)
            sizes.append(len(value["offers"]))
            return {"offers": [{"result": "taken"}] * len(value["offers"])}
        with mock.patch.object(readout, "light_post", side_effect=light_post):
            self.assertEqual(len(readout.send_offers([big] * 40)[1]), 40)
        self.assertGreater(len(sizes), 1)
        self.assertEqual(sum(sizes), 40)

    def test_links_only_where_every_answer_says_so(self):
        answers = iter([{"send": "links", "offers": [{"result": "taken"}]}, {"offers": [{"result": "full"}]}])
        with mock.patch.object(readout, "OFFERS_PER_REQUEST", 1), \
                mock.patch.object(readout, "light_post", side_effect=lambda path, value, **_: next(answers)):
            self.assertEqual(readout.send_offers([{"model": "A"}, {"model": "B"}])[0], "files")

    def test_how_the_website_takes_offers_is_asked_with_none(self):
        for answer, sends in (({"send": "links", "offers": []}, "links"), ({"send": "files", "offers": []}, "files"),
                              ({"offers": []}, "files")):
            with self.subTest(answer=answer), mock.patch.object(readout, "light_post", return_value=answer) as post:
                self.assertEqual(readout.website_sends(), sends)
            post.assert_called_once_with("/offers", {"format": 1, "tool_version": readout.__version__,
                                                     "cloud": "ewelink", "offers": []},
                                         prove=readout.light_proof)

    def test_an_answer_not_one_for_each_offer_is_none(self):
        for answer in ({}, {"offers": [{"result": "taken"}]}, {"offers": ["taken", "have"]}):
            with self.subTest(answer=answer), mock.patch.object(readout, "light_post", return_value=answer), \
                    self.assertRaises(ValueError):
                readout.send_offers([{"model": "A"}, {"model": "B"}])

    def test_the_request_as_it_reaches_the_website(self):
        got = {}

        class Answer(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        def urlopen(request, timeout):
            got.update(url=request.full_url, type=request.headers["Content-type"], body=json.loads(request.data))
            return Answer(json.dumps({"offers": [{"result": "taken"}]}).encode())
        with mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/v1/readout"), \
                mock.patch.object(readout, "LIGHT_PROOF_BITS", 8), \
                mock.patch.object(readout.hostsys, "urlopen", side_effect=urlopen):
            readout.send_offers([{"model": "A"}])
        self.assertEqual((got["url"], got["type"]), ("http://127.0.0.1:9/v1/offers", "application/json"))
        self.assertEqual(got["body"]["offers"], [{"model": "A"}])

    def test_its_work_made_as_the_caller_says(self):
        bodies, proofs = [], []

        class Answer(io.BytesIO):
            def __enter__(self):
                return self

            def __exit__(self, *_):
                return False

        def urlopen(request, timeout):
            proofs.append(request.headers["X-proof"])
            return Answer(json.dumps({"send": "links", "offers": [{"result": "taken"}]}).encode())
        with mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/v1/readout"), \
                mock.patch.object(readout, "proof", side_effect=AssertionError("made here")), \
                mock.patch.object(readout.hostsys, "urlopen", side_effect=urlopen):
            self.assertEqual(readout.website_sends(prove=lambda body: bodies.append(body) or "1:2"), "links")
            readout.send_offers([{"model": "A"}], prove=lambda body: bodies.append(body) or "1:2")
        self.assertEqual(proofs, ["1:2", "1:2"])
        self.assertEqual([json.loads(body)["offers"] for body in bodies], [[], [{"model": "A"}]])


class ChooseTests(unittest.TestCase):
    def choose(self, devices, answer):
        with mock.patch.object(output, "transient_begin"), mock.patch.object(output, "transient_end"), \
                mock.patch.object(prompts, "ask_choice", return_value=answer) as asked:
            chosen = readout.choose(SimpleNamespace(), devices)
        return asked.call_args.args[1], chosen

    def test_every_device_in_the_account_is_offered_first_those_it_converts_too(self):
        # A device the tool converts may run firmware the website has no readout
        # of: new firmware is what a conversion meets unready.
        from tools.autoflash import kinds
        s60 = record("S60TPG", kinds.SONOFF_S60.stock_model)
        other = {**DEVICE, "deviceid": "1000fedcba", "name": "Porch"}
        options, chosen = self.choose([s60, DEVICE, other], 0)
        self.assertEqual(options[0], "Every device in the account (3)")
        self.assertIsNone(chosen)
        self.assertEqual(self.choose([s60, DEVICE, other], 2)[1], DEVICE)
        self.assertEqual(self.choose([s60, DEVICE, other], 1)[1], s60)
        self.assertEqual(len(self.choose([s60, DEVICE], 0)[0]), 3)

    def test_a_kind_is_known_for_a_full_readout_by_its_firmware_model_too(self):
        from tools.autoflash import kinds
        self.assertTrue(readout.reads_out(record("NEWTHING", kinds.SONOFF_S60.stock_model)))
        self.assertFalse(readout.reads_out(DEVICE))

    def test_a_device_on_a_shared_firmware_is_read_out_whole_only_as_a_kind_its_product_names(self):
        # Readouts sent in show the S26, S26R1 and SV with PSA-B01-GL too, and
        # other devices with the S26R2's PSF-B01-GL: each kind is read out
        # whole by its product model; another product on that firmware gets no
        # whole readout and no reader.
        from tools.autoflash import kinds
        name = SimpleNamespace(name=kinds.SONOFF_S20.wrapper_model)
        for product, kind in (("S20", kinds.SONOFF_S20), ("S26", kinds.SONOFF_S26), ("S26R1", kinds.SONOFF_S26),
                              ("SV", kinds.SONOFF_SV), ("S26R2", kinds.SONOFF_S26R2),
                              ("BASICR2", kinds.SONOFF_BASICR2), ("TX1C", kinds.SONOFF_TX1C),
                              ("BASIC2", kinds.SONOFF_BASIC2), ("PS-16", kinds.SONOFF_PS16),
                              ("S55R1", kinds.SONOFF_S55R1), ("TX2C", kinds.SONOFF_TX2C),
                              ("4CHPROR3", kinds.SONOFF_4CHPROR3), ("IFAN02", kinds.SONOFF_IFAN02),
                              ("4CHPROR2", kinds.SONOFF_4CHPROR2),
                              ("MINI", kinds.SONOFF_MINI), ("TH16R2", kinds.SONOFF_TH16R2),
                              ("RFBRIDGE433", kinds.SONOFF_RFBRIDGE433), ("TH10R2", kinds.SONOFF_TH10R2),
                              ("BASIC", kinds.SONOFF_BASIC), ("TX3C", kinds.SONOFF_TX3C),
                              ("RF", kinds.SONOFF_RF), ("4CHR3", kinds.SONOFF_4CHR3),
                              ("4CH", kinds.SONOFF_4CH), ("L1", kinds.SONOFF_L1), ("IFAN04", kinds.SONOFF_IFAN04),
                              ("POWR2", kinds.SONOFF_POWR2), ("POW", kinds.SONOFF_POW)):
            with self.subTest(product):
                device = record(product, kind.stock_model)
                self.assertIs(readout.kind_of(device), kind)
                self.assertTrue(readout.reads_out(device))
                self.assertTrue(readout.whole_readout(kind, name))
                # Not once its status no longer wants a readout.
                with mock.patch.dict(kinds.STATUSES, {kind.key: kinds.Status.NOT_SUPPORTED}):
                    self.assertFalse(readout.reads_out(device))
        for product, stock in (("OTHER", kinds.SONOFF_S20.stock_model), ("OTHER", kinds.SONOFF_S26R2.stock_model),
                               ("MINIR2", kinds.SONOFF_MINI.stock_model),
                               ("RFBRIDGE", kinds.SONOFF_RFBRIDGE433.stock_model),
                               ("L1 LITE", kinds.SONOFF_L1.stock_model),
                               # An L1 with another maker's chip, whatever it reports.
                               ("L1", "PSF-OTHER-GL")):
            with self.subTest(stock):
                device = record(product, stock)
                listed = readout.kind_of(device)
                self.assertIsNone(listed)
                self.assertFalse(readout.reads_out(device))
                self.assertFalse(readout.whole_readout(listed, name))
                readers = {family: mock.Mock() for family in readout.READERS}
                with mock.patch.dict(readout.READERS, readers), \
                        mock.patch.object(account, "already_converting"):
                    self.assertIsNone(readout.runs_now(device, "192.0.2.78"))
                for reader in readers.values():
                    reader.answers.assert_not_called()

    def test_of_the_devices_on_the_dual_r2s_firmware_only_the_dual_r2_is_read_out_whole_as_its_kind(self):
        # Its PSF-B04-GL is other devices' too: only the product model DUALR2
        # makes a device the Dual R2's kind, and each other's its own.
        from tools.autoflash import kinds
        kind, name = kinds.SONOFF_DUALR2, SimpleNamespace(name=kinds.SONOFF_DUALR2.wrapper_model)
        device = record("DUALR2", kind.stock_model)
        self.assertIs(readout.kind_of(device), kind)
        self.assertTrue(readout.reads_out(device))
        self.assertTrue(readout.whole_readout(kind, name))
        with mock.patch.dict(kinds.STATUSES, {kind.key: kinds.Status.NOT_SUPPORTED}):
            self.assertFalse(readout.reads_out(device))
        for product in ("DUALR2X", "OTHER"):
            with self.subTest(product):
                other = record(product, kind.stock_model)
                self.assertIsNone(readout.kind_of(other))
                self.assertFalse(readout.reads_out(other))
        self.assertIs(readout.kind_of(record("TX2C", kind.stock_model)), kinds.SONOFF_TX2C)
        self.assertIs(readout.kind_of(record("TX3C", kind.stock_model)), kinds.SONOFF_TX3C)
        self.assertIs(readout.kind_of(record("4CHPROR3", kind.stock_model)), kinds.SONOFF_4CHPROR3)
        self.assertIs(readout.kind_of(record("4CHR3", kind.stock_model)), kinds.SONOFF_4CHR3)
        self.assertIs(readout.kind_of(record("4CH", kind.stock_model)), kinds.SONOFF_4CH)
        self.assertIs(readout.kind_of(record("IFAN02", kind.stock_model)), kinds.SONOFF_IFAN02)
        self.assertIs(readout.kind_of(record("4CHPROR2", kind.stock_model)), kinds.SONOFF_4CHPROR2)

    def test_every_one_is_every_device_in_the_account(self):
        from tools.autoflash import kinds
        s60 = record("S60TPG", kinds.SONOFF_S60.stock_model)
        with mock.patch.object(readout, "choose", return_value=None), \
                mock.patch.object(readout, "run_all", return_value="done") as every:
            self.assertEqual(readout.read_out_chosen(SimpleNamespace(), [s60, DEVICE]), "done")
        self.assertEqual(every.call_args.args[1], [s60, DEVICE])

    def test_a_device_it_converts_is_read_only_if_its_firmware_is_new_to_the_website(self):
        from tools.autoflash import kinds
        start_run(self)
        s60 = kinds.SONOFF_S60
        asked = account.Asked("1.2.0", s60.stock_model, "S60TPG", [], {}, "1000abcdef")
        readout.ask_wanted.return_value = readout.Wanted(False, "held")
        with mock.patch.multiple(account, ask_account=mock.Mock(return_value=asked)), \
                learned(s60.wrapper_model, "ESP32C3"), \
                mock.patch.object(readout, "read_in_full") as read, \
                mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"), \
                mock.patch.object(runs, "hold_device") as held:
            said = readout.run_all(self.ctx, [record("S60TPG", s60.stock_model)])
        held.assert_called_once()   # held as one written to may be, and nothing left behind
        self.assertEqual(readout.ask_wanted.call_args.args[:4], ("S60TPG", s60.stock_model, "1.2.0", "whole"))
        read.assert_not_called()
        self.assertEqual((said, ended(self.ctx)[-1][1]), ("", readout.UNNEEDED))

class OffTheReaderTests(unittest.TestCase):
    """A Beken device a readout stopped part way left on its reader, which
    stands in place of Sonoff's firmware: however its next readout ends,
    Sonoff's firmware is put back first, or its owner told it was not."""

    BACK = "Sonoff's firmware 1.0.2 is back on the device."

    def setUp(self):
        from tools.autoflash import kinds
        self.s61 = kinds.SONOFF_S61
        start_run(self)
        self.device = self.an_s61("Hall light", "12:34:56:ab:cd:ef", "1000abcdef")
        self.on_reader = {"192.0.2.77"}
        self.asked = account.Asked("1.0.2", self.s61.stock_model, "S61STPF", [], {}, "1000abcdef")
        self.back = mock.Mock(side_effect=self.put_back)
        macs = {address: mac for mac, address in self.at.items()}
        for patch in (mock.patch.object(openbeken, "is_readout", side_effect=lambda host: host in self.on_reader),
                      mock.patch.object(hostsys, "mac_of", side_effect=macs.get),
                      mock.patch.object(readout_device, "own_mac", side_effect=macs.get),
                      mock.patch.object(readout_beken, "put_back", self.back),
                      mock.patch.object(readout_beken, "saved_stock", return_value=None),
                      mock.patch.object(readout_beken, "stock_from_offered", return_value=None),
                      mock.patch.object(account, "ask_account", side_effect=lambda ctx, deviceid: self.asked),
                      mock.patch.object(readout, "found_by_mac", side_effect=lambda mac, look_for=0: self.at.get(mac)),
                      mock.patch.object(runs, "hold_device"),
                      mock.patch.object(readout, "offer", return_value=""),
                      learned(self.s61.wrapper_model, "BK7238")):
            patch.start()
            self.addCleanup(patch.stop)

    at = {"12:34:56:ab:cd:ef": "192.0.2.77", "12:34:56:ab:cd:01": "192.0.2.78"}

    def an_s61(self, name, mac, deviceid):
        return {**record("S61STPF", self.s61.stock_model), "name": name, "deviceid": deviceid,
                "params": {**DEVICE["params"], "staMac": mac}}

    def put_back(self, ctx, host, kind):
        self.on_reader.discard(host)
        return self.BACK

    def readout(self, **given):
        return readout.run(self.ctx, self.device, **given)

    def state(self):
        return self.ctx.state.input(readout.STATE_KEY)

    def test_one_the_website_does_not_want_is_put_back_and_said_with_why(self):
        for why, outcome in (("limit", readout.WEBSITE_FULL), ("full", readout.WEBSITE_FULL),
                             ("store-full", readout.WEBSITE_FULL), ("enough", readout.UNNEEDED),
                             ("held", readout.UNNEEDED)):
            with self.subTest(why):
                self.on_reader, readout.ask_wanted.return_value = {"192.0.2.77"}, readout.Wanted(False, why)
                self.back.reset_mock()
                said = self.readout().splitlines()
                self.back.assert_called_once_with(self.ctx, "192.0.2.77", self.s61)
                self.assertEqual((len(said), said[1]), (2, self.BACK))
                self.assertNotIn("run the readout again", " ".join(said))
                self.assertEqual((ended(self.ctx)[-1][1], self.state()), (outcome, "read"))
                self.assertEqual(self.stages[-4:], ["4 Fetching the eWeLink firmware", "complete",
                                                    "5 Restoring Sonoff's firmware", "complete"])

    def test_how_it_was_put_back_is_in_its_readouts_report_and_never_in_the_nexts(self):
        from tools.autoflash import report_data
        noted = {"source": readout_beken.FROM_PUBLIC, "outcome": readout_beken.BACK}

        def put_back(ctx, host, kind):
            ctx.state.set_input(readout_beken.PUT_BACK, noted)
            return self.put_back(ctx, host, kind)
        self.back.side_effect = put_back
        readout.ask_wanted.return_value = readout.Wanted(False, "enough")
        for found in (noted, None):   # the second, on Sonoff's firmware again
            self.readout()
            sent = report_data.readout_payload("a" * 16, readout.readouts(self.ctx)[-1], 1.0)
            self.assertEqual(sent["put_back"], found)

    def test_one_on_sonoffs_firmware_ends_as_it_did(self):
        self.on_reader = set()
        readout.ask_wanted.return_value = readout.Wanted(False, "limit")
        self.assertEqual(self.readout().splitlines(), [readout.LIMIT_TODAY[0].upper() + readout.LIMIT_TODAY[1:]])
        self.back.assert_not_called()
        self.assertFalse([stage for stage in self.stages if "Restoring" in stage])

    def test_ewelink_not_answering_fails_the_readout_with_the_device_put_back(self):
        with mock.patch.object(account, "ask_account", side_effect=errors.Abort("the eWeLink query failed: HTTP 500")), \
                self.assertRaises(errors.Abort) as stopped:
            self.readout()
        self.assertEqual(str(stopped.exception), f"the eWeLink query failed: HTTP 500. {self.BACK}")
        self.assertEqual((ended(self.ctx)[-1][1], self.state()), (readout.FAILED, "read"))
        self.assertEqual(readout.readouts(self.ctx)[-1].step, "probe", "where it failed, not where it was put right")
        self.assertEqual(self.stages[-4:], ["3 Probing the device", "stopped", "4 Restoring Sonoff's firmware",
                                            "complete"])

    def test_an_error_nobody_foresaw_goes_on_up_with_the_device_put_back(self):
        readout.ask_wanted.side_effect = KeyError("x")
        with self.assertRaises(KeyError):
            self.readout()
        self.back.assert_called_once()
        self.assertIn(mock.call(self.BACK), output.tell.mock_calls)

    def test_an_error_as_it_is_put_back_never_hides_the_first(self):
        # Each logged and chained; Ctrl-C there goes on up as itself.
        first = KeyError("first")
        readout.ask_wanted.side_effect = first
        for second in (KeyError("second"), KeyboardInterrupt()):
            with self.subTest(type(second).__name__):
                self.on_reader, self.back.side_effect = {"192.0.2.77"}, second
                output.log_only.reset_mock()
                with self.assertRaises(type(second)) as stopped:
                    self.readout()
                self.assertIs(stopped.exception, second)
                self.assertIs(second.__cause__, first)
                self.assertIn("KeyError: 'first'", str(output.log_only.mock_calls))

    def test_ewelink_not_answering_with_nothing_kept_is_said_once(self):
        why = "the eWeLink query failed: HTTP 500"
        self.back.side_effect = errors.Abort(readout_beken.NOT_ASKED.format(why=why), failure="ewelink-account")
        with mock.patch.object(account, "ask_account", side_effect=errors.Abort(why)), \
                self.assertRaises(errors.Abort) as stopped:
            self.readout()
        self.assertEqual(str(stopped.exception), readout_beken.NOT_ASKED.format(why=why))
        self.assertEqual(str(stopped.exception).count(". "), 1)   # what is wrong, and what to do

    def test_an_error_nobody_foresaw_past_the_go_ahead_says_what_puts_it_back(self):
        readout_beken.stock_from_offered.return_value = object()

        def crash(ctx, *_args, **_kwargs):
            ctx.state.set_input(readout.STATE_KEY, readout.REPLACED)
            raise KeyError("x")
        with mock.patch.object(readout, "read_in_full", side_effect=crash), self.assertRaises(KeyError):
            self.readout()
        self.assertIn(mock.call(readout.RUN_AGAIN), output.tell.mock_calls)

    def test_another_device_on_a_reader_there_is_never_given_this_ones_firmware(self):
        # The account's S61 at an address where a Basic Gen5's reader answers.
        self.on_reader = {"192.0.2.78"}
        readout.ask_wanted.return_value = readout.Wanted(False, "limit")
        with self.assertRaisesRegex(errors.Abort, "is not 'Hall light'.*Nothing was put on it"):
            self.readout(address="192.0.2.78")
        self.back.assert_not_called()
        records.remember_device.assert_not_called()

    def test_one_another_run_holds_is_not_put_back_under_it(self):
        with mock.patch.object(runs, "file_device", side_effect=errors.Abort("another run is converting this device")), \
                self.assertRaisesRegex(errors.Abort, "^another run is converting this device$"):
            self.readout()
        self.back.assert_not_called()

    def test_with_no_sonoff_firmware_to_be_had_it_fails_saying_so_never_complete(self):
        # Nothing offered, nothing kept: its first stage is still sent.
        self.back.side_effect = errors.Abort(readout_beken.NONE_TO_PUT_BACK)
        with self.assertRaisesRegex(errors.Abort, "is on the readout firmware.* Read it out again on the computer"):
            self.readout()
        readout.offer.assert_called_once()
        self.assertEqual((ended(self.ctx)[-1][1], self.state()), (readout.FAILED, readout.LEFT))
        self.assertEqual(readout.readouts(self.ctx)[-1].error, "backup")

    def test_a_reader_that_started_again_fails_it_too(self):
        def refused(ctx, host, kind):
            ctx.state.set_input(readout.STATE_KEY, readout.REPLACED)
            return readout_beken.STILL_ON_READOUT
        self.back.side_effect = refused
        readout.ask_wanted.return_value = readout.Wanted(False, "enough")
        with self.assertRaisesRegex(errors.Abort, "^The readout firmware is still on the device"):
            self.readout()

    def test_a_backups_copy_is_enough_to_read_it_out_with(self):
        kept = object()
        readout_beken.saved_stock.return_value = kept

        def read(ctx, reader, manifest, found, *_args, **_kwargs):
            self.assertIs(found, kept)
            ctx.state.set_input(readout.STATE_KEY, "read")
            return {}, True
        with mock.patch.object(readout, "read_in_full", side_effect=read):
            self.assertEqual(self.readout(), "")
        self.back.assert_not_called()

    def test_one_declined_is_left_there_and_said_to_be(self):
        readout_beken.stock_from_offered.return_value = object()
        with mock.patch.object(readout, "read_in_full", side_effect=prompts.Declined("q")), \
                self.assertRaises(prompts.Declined):
            self.readout()
        self.assertIn(mock.call(readout.STILL_ON_READER), output.tell.mock_calls)
        with mock.patch.object(readout, "read_in_full", side_effect=errors.NothingWritten("skipped as asked")):
            said = readout.run_all(self.ctx, [self.device])
        self.assertEqual(said, f"'Hall light' (S61STPF): {readout.STILL_ON_READER}")
        self.back.assert_not_called()

    def test_a_read_begun_is_its_own_to_put_back(self):
        # Past the go-ahead, its own words say what to do (readout_beken.read).
        readout_beken.stock_from_offered.return_value = object()

        def cut_off(ctx, *_args, **_kwargs):
            ctx.state.set_input(readout.STATE_KEY, readout.REPLACED)
            raise errors.Abort("the connection was lost")
        with mock.patch.object(readout, "read_in_full", side_effect=cut_off), \
                self.assertRaisesRegex(errors.Abort, "^the connection was lost$"):
            self.readout()
        self.back.assert_not_called()

    def test_a_kind_no_longer_read_out_or_named_otherwise_is_not_read_but_put_back(self):
        # Each condition on reading it with the firmware kept (_run's `left`).
        from tools.autoflash import kinds
        readout_beken.saved_stock.return_value = object()
        for why, patch in (
                ("not listed by eWeLink's answer", mock.patch.object(
                    self, "asked", account.Asked("1.0.2", "SN-NEW-01", "NEWTHING", [], {}, "1000abcdef"))),
                ("a status that reads nothing out", mock.patch.object(readout, "whole_readout", return_value=False))):
            self.on_reader = {"192.0.2.77"}
            self.back.reset_mock()
            with self.subTest(why), patch, mock.patch.object(readout, "read_in_full") as read:
                if why.startswith("a status"):
                    with mock.patch.dict(kinds.STATUSES, {self.s61.key: kinds.Status.NOT_SUPPORTED}):
                        self.readout(address="192.0.2.77")
                    self.back.assert_not_called()   # not looked at on the network at all
                else:
                    self.assertEqual(self.readout(), self.BACK)
                read.assert_not_called()
        # And one on Sonoff's firmware is never read with what is kept.
        self.on_reader = set()
        with mock.patch.object(readout, "read_in_full") as read:
            self.readout()
        read.assert_not_called()

    def test_a_look_that_misses_the_reader_is_not_taken_for_a_converted_device(self):
        looks = iter([False, True])
        openbeken.is_openbeken.return_value = True
        readout.ask_wanted.return_value = readout.Wanted(False, "enough")
        with mock.patch.object(openbeken, "is_readout", side_effect=lambda host: next(looks)), \
                mock.patch.object(account, "already_converting",
                                  side_effect=account.NotOnSonoff("openbeken", "it runs OpenBeken")):
            self.assertIn(self.BACK, self.readout())

    def several(self, *answers):
        """The S61, on the reader, after or before other devices: what run_all
        says, each device asked of the website given its answer."""
        readout.ask_wanted.side_effect = answers
        self.other = self.an_s61("Barn", "12:34:56:ab:cd:01", "1000000005")
        self.on_reader = {"192.0.2.78"}

        def where(ctx, device):
            return self.at[device["params"]["staMac"]]
        return mock.patch.object(readout, "locate", side_effect=where)

    def test_one_never_come_to_is_put_back_as_the_website_ends_the_readouts(self):
        with self.several(readout.Wanted(False, "limit")):
            said = readout.run_all(self.ctx, [self.device, self.other])
        self.back.assert_called_once_with(self.ctx, "192.0.2.78", self.s61)
        self.assertEqual(said, f"'Barn' (S61STPF): {self.BACK}")
        self.assertEqual(self.stages[-2:], ["3 Restoring Sonoff's firmware", "complete"])
        self.assertEqual(readout.ask_wanted.call_count, 1)
        self.assertEqual(ended(self.ctx), [("'Hall light' (S61STPF)", readout.WEBSITE_FULL, readout.LIMIT_TODAY),
                                           ("'Barn' (S61STPF)", readout.WEBSITE_FULL, readout.LIMIT_TODAY)])

    def test_the_one_the_website_ends_them_at_is_said_too(self):
        with self.several(readout.Wanted(False, "limit")):
            said = readout.run_all(self.ctx, [self.other, self.device])
        self.assertEqual(said, f"'Barn' (S61STPF): {self.BACK}")
        self.assertEqual(self.stages[-1], "complete")   # put back, not skipped as its readout was

    def test_one_never_come_to_is_put_back_where_another_fails(self):
        readout_beken.stock_from_offered.return_value = object()
        with self.several(readout.Wanted(True)), \
                mock.patch.object(readout, "read_in_full", side_effect=errors.Abort("the read was cut off")), \
                self.assertRaises(errors.Abort) as stopped:
            readout.run_all(self.ctx, [self.device, self.other])
        self.assertEqual(str(stopped.exception).splitlines(), [
            "'Hall light' (S61STPF): the read was cut off", f"'Barn' (S61STPF): {self.BACK}",
            "Not read out yet: 'Barn' (S61STPF)."])

    def test_one_never_come_to_is_put_back_where_another_ends_in_any_error(self):
        readout_beken.stock_from_offered.return_value = object()
        for error in (OSError("the network is down"), ValueError("bad"), KeyError("x")):
            with self.subTest(type(error).__name__), self.several(readout.Wanted(True)), \
                    mock.patch.object(readout, "read_in_full", side_effect=error), \
                    self.assertRaises(type(error)) as stopped:
                self.back.reset_mock()
                output.tell.reset_mock()
                readout.run_all(self.ctx, [self.device, self.other])
            self.assertIs(stopped.exception, error)
            self.back.assert_called_once_with(self.ctx, "192.0.2.78", self.s61)
            self.assertIn(mock.call(f"'Barn' (S61STPF): {self.BACK}"), output.tell.mock_calls)

    def test_one_never_come_to_is_only_said_to_be_on_it_after_ctrl_c(self):
        readout_beken.stock_from_offered.return_value = object()
        with self.several(readout.Wanted(True)), \
                mock.patch.object(readout, "read_in_full", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            readout.run_all(self.ctx, [self.device, self.other])
        self.back.assert_not_called()
        self.assertIn(mock.call(f"'Barn' (S61STPF): {readout.STILL_ON_READER}"), output.tell.mock_calls)

    def test_ctrl_c_as_one_is_put_back_says_the_next_is_on_it_and_what_was_to_be_said_of_the_first(self):
        self.back.side_effect = KeyboardInterrupt
        readout_beken.stock_from_offered.return_value = object()
        shed = self.an_s61("Shed", "12:34:56:ab:cd:01", "1000000005")
        barn = self.an_s61("Barn", "12:34:56:ab:cd:02", "1000000006")
        self.at = {**self.at, "12:34:56:ab:cd:02": "192.0.2.79"}
        for ends in ("limit", OSError("the network is down")):
            answers = [readout.Wanted(True), readout.Wanted(False, ends) if ends == "limit" else ends]
            readout.locate.side_effect = lambda ctx, device: self.at[device["params"]["staMac"]]
            readout.ask_wanted.side_effect = answers
            output.tell.reset_mock()
            self.on_reader = {"192.0.2.78", "192.0.2.79"}
            with self.subTest(ends), mock.patch.object(readout, "read_in_full", return_value=({}, True)), \
                    mock.patch.object(readout, "offer", return_value="Said of the first."), \
                    self.assertRaises(KeyboardInterrupt):
                readout.run_all(self.ctx, [self.device, {**self.device, "name": "Loft"}, shed, barn])
            told = [call.args[0] for call in output.tell.mock_calls]
            self.assertIn("Said of the first.", told)
            self.assertEqual(told[-1], f"'Barn' (S61STPF): {readout.STILL_ON_READER}")

    def test_an_error_as_one_is_put_back_leaves_the_next_to_be(self):
        self.back.side_effect = [KeyError("x"), self.BACK]
        shed = self.an_s61("Shed", "12:34:56:ab:cd:ef", "1000000006")
        with self.several(readout.Wanted(False, "limit")):
            self.on_reader = {"192.0.2.77", "192.0.2.78"}
            first = {**DEVICE, "name": "Porch"}
            said = readout.run_all(self.ctx, [first, self.other, shed])
        self.assertEqual(said.splitlines(), [
            f"'Barn' (S61STPF): something unexpected went wrong. {readout.RUN_AGAIN}",
            f"'Shed' (S61STPF): {self.BACK}"])

    def test_one_no_longer_on_it_adds_no_line_and_the_look_for_it_is_shown(self):
        looks = []
        with self.several(readout.Wanted(False, "limit")), \
                mock.patch.object(readout, "put_back_alone", side_effect=["", "Back."]):
            self.assertEqual(readout.run_all(self.ctx, [{**DEVICE, "name": "Porch"}, self.device, self.other]), "Back.")
        with mock.patch.object(output, "working", side_effect=lambda text: looks.append(text) or contextlib.nullcontext()):
            readout.on_reader_at(self.device)
        self.assertRegex(looks[0], "'Hall light'.*readout firmware")

    def test_one_that_cannot_be_put_back_is_said_and_the_rest_still_are(self):
        self.back.side_effect = errors.Abort("the delivery stopped part way")
        with self.several(readout.Wanted(False, "limit")):
            said = readout.run_all(self.ctx, [self.device, self.other])
        self.assertEqual(said, "'Barn' (S61STPF): the delivery stopped part way")
        self.assertEqual(ended(self.ctx)[-1][1], readout.FAILED)

    def test_one_never_come_to_as_the_person_quits_is_said_to_be_on_it_and_not_touched(self):
        readout_beken.stock_from_offered.return_value = object()
        with self.several(readout.Wanted(True)), \
                mock.patch.object(readout, "read_in_full", side_effect=prompts.Declined("q")):
            said = readout.run_all(self.ctx, [self.device, self.other])
        self.assertEqual(said, f"'Barn' (S61STPF): {readout.STILL_ON_READER}")
        self.back.assert_not_called()

    def test_only_a_kind_such_a_reader_goes_on_is_looked_for(self):
        from tools.autoflash import kinds
        s60 = {**record("S60TPG", kinds.SONOFF_S60.stock_model), "params": {"staMac": "12:34:56:ab:cd:ef"}}
        for device in (s60, DEVICE, {**self.device, "params": {}}):
            self.assertIsNone(readout.on_reader_at(device))
        readout.found_by_mac.assert_not_called()
        self.assertEqual(readout.on_reader_at(self.device), "192.0.2.77")


class RunAllTests(unittest.TestCase):
    """Every device the tool does not convert, read out in one go, each sent on its own."""

    def setUp(self):
        start_run(self)
        from tools.autoflash import kinds
        self.basicr4 = {**record("BASICR4", kinds.SONOFF_BASICR4.stock_model), "deviceid": "1000000004",
                        "name": "Shed"}
        self.other = {**DEVICE, "deviceid": "1000fedcba", "name": "Porch"}
        for patch in (mock.patch.object(prompts, "UNATTENDED", False),
                      mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"),
                      mock.patch.object(runs, "hold_device")):
            patch.start()
            self.addCleanup(patch.stop)

    def run_all(self, devices, send=None):
        """run_all through readout.run, each device's readout sent by `send`
        (default: a reference each); what it ended by saying, and what was sent."""
        sent = mock.Mock(side_effect=send or (lambda data, url: f"r-{len(sent.call_args_list)}"))
        with learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"), mock.patch.object(readout, "send", sent), \
                mock.patch.object(readout, "read_in_full", return_value=(FILES, True)) as read:
            said = readout.run_all(self.ctx, devices)
        self.read = read
        return said, [json.loads(unpacked(call.args[0])["manifest.json"]) for call in sent.call_args_list]

    def test_each_is_sent_on_its_own_and_nothing_asked(self):
        with mock.patch.object(prompts, "ask_choice") as asked:
            said, manifests = self.run_all([DEVICE, self.other])
        asked.assert_not_called()
        self.assertEqual(len(manifests), 2)
        self.assertFalse([manifest for manifest in manifests if "contact" in manifest])
        self.assertEqual((said, ended(self.ctx)), ("", [(HALL, readout.ACCEPTED, "r-1"), (PORCH, readout.ACCEPTED, "r-2")]))

    def test_the_first_stage_ones_go_before_a_full_readout(self):
        from tools.autoflash import kinds
        def asked(ctx, deviceid, ip=None):
            if deviceid != "1000000004":   # DEVICE, a kind the tool has not seen
                return account.Asked("1.0.0", "SN-NEW-01", "NEWTHING", [], {}, deviceid)
            return account.Asked("1.1.0", kinds.SONOFF_BASICR4.stock_model, "BASICR4", [], {}, deviceid)
        with mock.patch.object(account, "ask_account", side_effect=asked), \
                learned(kinds.SONOFF_BASICR4.wrapper_model, "ESP32C3"), \
                mock.patch.object(readout, "send", side_effect=["r-1", "r-2"]) as sent, \
                mock.patch.object(readout, "read_in_full", return_value=(FILES, True)):
            readout.run_all(self.ctx, [self.basicr4, DEVICE])
        self.assertEqual([json.loads(unpacked(call.args[0])["manifest.json"]).get("read", True)
                          for call in sent.call_args_list], [False, True])

    def test_one_the_website_has_enough_of_is_said_so_and_the_rest_go_on(self):
        said, manifests = self.run_all([DEVICE, self.other], send=[readout.ENOUGH, "r-2"])
        self.assertEqual(len(manifests), 2)
        self.assertEqual(ended(self.ctx)[0], (HALL, readout.UNNEEDED, ""))

    def test_a_device_wanting_a_secret_stops_the_rest_as_it_is(self):
        # A Locked is an Abort, but no readout failure: passed on as it is, to
        # be asked for (runner.run_unlocked) or to stop the run saying how to give it.
        refused = errors.Locked(errors.OPENBEKEN_WEB_PASSWORD, "192.0.2.60")
        for first in (DEVICE, self.basicr4):
            with self.subTest(first=first["name"]), \
                    mock.patch.object(readout, "run", side_effect=[refused, ""]) as ran, \
                    self.assertRaises(errors.Locked) as stopped:
                readout.run_all(self.ctx, [first, self.other])
            self.assertIs(stopped.exception, refused)
            self.assertEqual(ran.call_count, 1)

    def test_one_not_sent_is_kept_under_its_id_and_the_rest_go_on(self):
        said, manifests = self.run_all([DEVICE, self.other], send=[OSError("no route"), "r-2"])
        self.assertEqual(len(manifests), 2)
        kept = Path(self.tmp.name) / "readout-1000abcdef.tar"
        self.assertTrue(kept.exists())
        # Sent beside the next run, unasked: nothing to do, nor to say.
        self.assertTrue(readout.to_send(kept).exists())
        self.assertNotIn("readout --send", said)

    def test_a_full_readout_passed_by_at_its_question_lets_the_rest_go_on(self):
        # The first stage's go first: DEVICE's, then the BASICR4's full one.
        with mock.patch.object(readout, "run", side_effect=["sent", errors.NothingWritten("not confirmed")]):
            said = readout.run_all(self.ctx, [self.basicr4, DEVICE])
        self.assertEqual(ended(self.ctx), [("'Shed' (BASICR4)", readout.NOT_READ, "not confirmed")])
        self.assertEqual(said, "sent")   # the first's, run as stubbed

    def test_a_full_readout_failing_part_way_stops_the_rest(self):
        # It may be left on its reading program, and need seeing to first.
        second = {**self.basicr4, "deviceid": "1000000005", "name": "Barn"}
        with mock.patch.object(readout, "run", side_effect=["sent", errors.Abort("the bridge did not answer"),
                                                             "sent"]) as each:
            with self.assertRaises(errors.Abort) as stopped:
                readout.run_all(self.ctx, [self.basicr4, DEVICE, second])
        self.assertEqual(each.call_count, 2)
        self.assertIn("Not read out yet: 'Barn' (BASICR4).", str(stopped.exception))
        self.assertTrue(str(stopped.exception).startswith("'Shed' (BASICR4): the bridge did not answer"))

    def test_a_first_stage_failing_lets_the_rest_go_on(self):
        with mock.patch.object(readout, "run", side_effect=[errors.Abort("eWeLink is down"), "sent"]):
            said = readout.run_all(self.ctx, [DEVICE, self.other])
        self.assertEqual(ended(self.ctx), [(HALL, readout.NOT_READ, "eWeLink is down")])
        self.assertEqual(said, "sent")   # Porch's, run as stubbed

    def test_nothing_of_one_device_is_taken_for_the_next(self):
        # What a device's readout sets, the conversion's steps it reuses
        # among them (an ESP8266's: its backup, boot.bin, the person's
        # choice to go on without a backup), is none of the next's; the
        # account's, from before, and the firewall rule this computer opened,
        # removed as the run ends, are the run's.
        from tools.autoflash.routes.esp8266 import helper as esp8266_helper
        from tools.autoflash.routes.espressif import installer
        own = {"device_ip": "192.0.2.77", "device_kind": "sonoff-s20", readout.STATE_KEY: "read",
               readout_espressif.BRIDGE_HOST: "192.0.2.77", "stock_backup": "captures/devices/x/sonoff-backup",
               "backup_outcome": "failed", installer.WITHOUT_BACKUP: True,
               esp8266_helper.BOOT: {"version": "1.7", "plan": None}, "power_cycles": 1}
        rule = [{"tool": "ufw", "port": 8088}]
        self.ctx.state.set_input("web_user", "someone")
        seen = []

        def each(ctx, device, batch):
            seen.append(({key: ctx.state.input(key) for key in own}, ctx.state.input("firewall_rules"),
                         ctx.state.input("web_user")))
            for key, value in own.items():
                ctx.state.set_input(key, value)
            ctx.state.set_input("firewall_rules", rule)
            return "sent"
        with mock.patch.object(readout, "run", side_effect=each):
            readout.run_all(self.ctx, [DEVICE, self.other])
        self.assertEqual(seen, [(dict.fromkeys(own), None, "someone"), (dict.fromkeys(own), rule, "someone")])

    def test_the_run_stays_where_it_is_and_a_device_written_to_is_held(self):
        from tools.autoflash import kinds
        device = {**self.basicr4, "params": {**DEVICE["params"], "staMac": "12:34:56:AB:CD:EF"}}
        with mock.patch.object(account, "ask_account", return_value=account.Asked(
                "1.1.0", kinds.SONOFF_BASICR4.stock_model, "BASICR4", [], {}, "1000000004")), \
                learned(kinds.SONOFF_BASICR4.wrapper_model, "ESP32C3"), \
                mock.patch.object(readout, "send", return_value="r-1"), \
                mock.patch.object(readout, "read_in_full", return_value=(FILES, True)):
            readout.run_all(self.ctx, [device])
        self.filed.assert_not_called()
        self.assertEqual(runs.hold_device.call_args.args[1], "12:34:56:ab:cd:ef")

    def test_a_full_readouts_question_may_pass_its_device_by(self):
        from tools.autoflash import kinds
        with mock.patch.object(account, "ask_account", return_value=account.Asked(
                "1.1.0", kinds.SONOFF_BASICR4.stock_model, "BASICR4", [], {}, "1000000004")), \
                learned(kinds.SONOFF_BASICR4.wrapper_model, "ESP32C3"), \
                mock.patch.object(readout, "read_in_full",
                                  side_effect=errors.NothingWritten("skipped as asked, nothing was sent to it")) as read:
            said = readout.run_all(self.ctx, [self.basicr4])
        self.assertTrue(read.call_args.kwargs["skippable"])
        self.assertEqual((said, ended(self.ctx)),
                         ("", [("'Shed' (BASICR4)", readout.SKIPPED, "skipped as asked, nothing was sent to it")]))

    def test_q_at_a_full_readouts_question_stops_the_rest(self):
        second = {**self.basicr4, "deviceid": "1000000005", "name": "Barn"}
        with mock.patch.object(readout, "run", side_effect=["sent", prompts.QuitRun("q"), "sent"]) as each:
            said = readout.run_all(self.ctx, [self.basicr4, DEVICE, second])
        self.assertEqual(each.call_count, 2)
        self.assertEqual(said, "sent")   # Hall light's, run as stubbed
        self.assertEqual(ended(self.ctx), [("'Shed' (BASICR4)", readout.NOT_READ, "stopped as asked"),
                                           ("'Barn' (BASICR4)", readout.NOT_READ, "stopped as asked")])

    def test_each_device_sent_carries_work_of_its_own(self):
        # One proof is good for one readout's bytes alone, so a batch cannot
        # spread one proof over many devices: each POST is worked for afresh.
        import hashlib
        posted = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_POST(self):  # noqa: N802 - http.server's name
                body = self.rfile.read(int(self.headers["Content-Length"]))
                posted.append((self.path, hashlib.sha256(body).hexdigest(), self.headers["X-Proof"]))
                answer = json.dumps({"wanted": True} if self.path == "/wanted" else {"id": f"r-{len(posted)}"}).encode()
                self.send_response(201)
                self.send_header("Content-Length", str(len(answer)))
                self.end_headers()
                self.wfile.write(answer)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        def asked(ctx, deviceid):
            return account.Asked("1.0.0", "SN-NEW-01", f"NEW-{deviceid}", [], {}, deviceid)
        with mock.patch.object(readout, "PROOF_BITS", 8), learned("FWSW-E32-NEW-ESP32C3", "ESP32C3"), \
                mock.patch.object(readout, "ask_wanted", ASK_WANTED), \
                mock.patch.object(account, "ask_account", side_effect=asked), \
                mock.patch.object(readout, "upload_url",
                                  return_value=f"http://127.0.0.1:{server.server_address[1]}/readout"):
            readout.run_all(self.ctx, [DEVICE, self.other])
        # Each device asked first, then its readout sent: each with work of its own.
        self.assertEqual([path for path, _, _ in posted], ["/wanted", "/readout"] * 2)
        self.assertEqual(len({digest for _, digest, _ in posted}), 4)
        for path, digest, proof in posted:
            stamp, nonce = proof.split(":")
            work = hashlib.sha256(f"{stamp}:{digest}:{nonce}".encode()).digest()
            bits = readout.LIGHT_PROOF_BITS if path == "/wanted" else 8
            self.assertLess(int.from_bytes(work, "big"), 1 << (256 - bits))


class ReportTests(unittest.TestCase):
    """The end of a readout, as a conversion's: one report for every device
    read out in the sitting, then the links to support the project."""

    DONE = [readout.Became("'Kitchen' (BASICR4)", "BASICR4", "SN-ESP32C3-BASICR4-01", "1.1.0", True,
                           readout.ACCEPTED, "r-1"),
            readout.Became("'Hall light' (NEWTHING)", "NEWTHING", "SN-NEW-01", "2.0.0", False,
                           readout.KEPT, "a test run"),
            readout.Became("'Porch' (NEWTHING)", "NEWTHING", "SN-NEW-01", "2.0.0", None, readout.UNNEEDED)]

    def test_it_counts_the_devices_those_accepted_and_those_not_needed_and_gives_no_time(self):
        fields = dict(readout.report_fields(self.DONE))
        self.assertEqual((fields["Devices"], fields["Accepted"], fields["Not needed"]), ("3", "1", "1"))
        self.assertNotIn("Time", fields)
        # How it ended is said above the report, and each device's under it.
        self.assertNotIn("Result", fields)

    def test_those_kept_unsent_are_counted_on_the_right_only_where_there_are_any(self):
        lines = report.report_screen(readout.report_fields(self.DONE), columns=100, right=readout.REPORT_RIGHT,
                                     balance=False)
        at = {label: line.index(label) for line in lines for label in ("Devices:", "Not sent:") if label in line}
        self.assertEqual(at["Not sent:"], at["Devices:"], "\n".join(lines))   # in the right-hand column
        self.assertTrue(any(line.rstrip().endswith("Not sent:   1") for line in lines))
        self.assertNotIn("Not sent", dict(readout.report_fields([self.DONE[0], self.DONE[2]])))

    def test_one_device_is_named_by_its_model_and_version_alone_under_how_it_ended(self):
        self.assertEqual(readout.report_devices(self.DONE[:1]), [("Accepted", "BASICR4\u00a01.1.0")])
        self.assertEqual(readout.report_devices(self.DONE[2:]), [("Not needed", "NEWTHING\u00a02.0.0")])
        shown = repr(readout.report_fields(self.DONE[:1])) + repr(readout.report_devices(self.DONE[:1]))
        for left_out in ("Kitchen", "r-1", "memory"):   # its name in the account, its reference
            self.assertNotIn(left_out, shown)

    def test_several_are_listed_by_how_each_ended_each_model_and_version_once(self):
        done = [*self.DONE,
                readout.Became("'Garage' (BASICR4)", "BASICR4", "SN-ESP32C3-BASICR4-01", "1.1.0", True,
                               readout.ACCEPTED, "r-2"),
                readout.Became("'Shed' (BASICR4)", "BASICR4", "SN-ESP32C3-BASICR4-01", "1.2.0", True,
                               readout.ACCEPTED, "r-3")]
        self.assertEqual(dict(readout.report_fields(done))["Accepted"], "3")   # each device counted
        self.assertEqual(readout.report_devices(done), [("Accepted", "BASICR4\u00a01.1.0, BASICR4\u00a01.2.0"),
                                                        ("Not needed", "NEWTHING\u00a02.0.0"),
                                                        ("Not sent", "NEWTHING\u00a02.0.0")])

    def test_the_counts_are_on_the_right_and_the_lists_under_the_rest_wrapping_between_devices_alone(self):
        many = [readout.Became(f"'D{n}'", f"MODEL{n}", "", "1.0.0", True, readout.ACCEPTED) for n in range(12)]
        lines = report.report_screen(readout.report_fields(many), columns=80, right=readout.REPORT_RIGHT,
                                     below=readout.report_devices(many))
        self.assertTrue(any(line.rstrip().endswith("Accepted:   12") for line in lines), "\n".join(lines))
        at = next(index for index, line in enumerate(lines) if line.lstrip().startswith("Accepted:"))
        self.assertTrue(all("Devices:" not in line for line in lines[at:]), "under the columns")
        listed = " ".join(line.split(":", 1)[-1] for line in lines[at:])
        self.assertEqual(listed.split(), " ".join(f"MODEL{n} 1.0.0," for n in range(12)).rstrip(",").split())
        for line in lines[at:]:
            self.assertLessEqual(len(line), 80)
            self.assertRegex(line.rstrip(), r"(MODEL\d+ 1\.0\.0,?|Accepted:)$", "never inside a device's name")

    def shown_by_end(self, done, failed=False):
        shown = []
        with mock.patch.object(output, "tell", side_effect=lambda text="": shown.append(text)), \
                mock.patch.object(output, "show", side_effect=lambda text, *_: shown.append(text)), \
                mock.patch.object(output, "show_links"), mock.patch.object(output, "show_link"), \
                mock.patch.object(output, "say"), \
                mock.patch("shutil.get_terminal_size", return_value=os.terminal_size((100, 40))):
            readout.end(SimpleNamespace(readouts=done), "", failed=failed)
        return shown

    def test_the_counts_stay_together_on_the_right_beside_the_rows_of_the_left(self):
        for done, counts in ((self.DONE, ["Devices:", "Accepted:", "needed:", "sent:"]),   # some kept unsent
                             ([self.DONE[0], self.DONE[2]], ["Devices:", "Accepted:", "needed:"])):
            with self.subTest(counts=len(counts)):
                shown = self.shown_by_end(done)
                self.assertFalse([line for line in shown if "Result:" in line], "said above it")
                rows = [next(line for line in shown if label in line) for label in ("Liberator:", "OS:", "Python:")]
                self.assertEqual([line.split()[-2] for line in rows], counts[:3], "\n".join(shown))
                labels = ("Devices:", "Accepted:", "Not needed:", "Not sent:")
                at = {line.index(label, 20) for line in shown for label in labels if label in line[20:]}
                self.assertEqual(len(at), 1, "\n".join(shown))   # in one column

    def test_one_that_failed_has_the_way_to_open_an_issue_where_the_links_to_support_the_project_go(self):
        failed = [readout.Became("'Hall'", "BASICR4", "", "1.1.0", True, readout.FAILED)]
        shown = self.shown_by_end(failed, failed=True)
        self.assertIn("If it should not have stopped, please open an issue here:", shown)
        self.assertNotIn("You've reached the bit where I hold out my hat!", shown)
        self.assertNotIn("Readout complete!", shown)
        self.assertNotIn("Nothing was read out.", shown, "its FAILED line says how it ended")
        self.assertEqual(next(line for line in shown if "BASICR4" in line).split(), ["Failed:", "BASICR4", "1.1.0"])

    def test_one_that_failed_puts_its_report_and_the_failed_ones_id_on_the_clipboard(self):
        failed = [readout.Became("'Kitchen'", "BASICR4", "", "1.1.0", True, readout.ACCEPTED, report_id="a" * 32),
                  readout.Became("'Hall'", "MINIR4", "", "1.2.0", True, readout.FAILED, report_id="b" * 32)]
        copied = []
        with mock.patch.object(report.hostsys, "copy_to_clipboard",
                               side_effect=lambda text: copied.append(text) or True):
            shown = self.shown_by_end(failed, failed=True)
        self.assertNotIn("Readout complete!", shown, "one read before it: its FAILED line still says how it ended")
        rows = [row.split() for row in copied[0].splitlines()]
        self.assertIn(["Failed:", "MINIR4", "1.2.0"], rows)
        self.assertEqual(rows[-1], ["Report", "ID:", "b" * 32], copied[0])   # the one that failed
        self.assertFalse(copied[0].startswith(" "), "its margin taken off")
        at = shown.index(f"    Report ID: {'b' * 32}")
        self.assertEqual(shown[at + 1], "    This report is on your clipboard.")

    def test_one_that_finished_leaves_the_clipboard_alone_and_shows_no_report_id(self):
        done = [readout.Became("'Kitchen'", "BASICR4", "", "1.1.0", True, readout.ACCEPTED, report_id="a" * 32)]
        with mock.patch.object(report.hostsys, "copy_to_clipboard") as copied:
            shown = self.shown_by_end(done)
        copied.assert_not_called()
        self.assertFalse([line for line in shown if "Report ID" in line or "clipboard" in line], shown)

    def test_its_report_is_made_under_a_wait_shown_as_a_conversion_s_is(self):
        happened = []

        @contextlib.contextmanager
        def working(text):
            happened.append(text)
            yield
            happened.append("wait over")
        fields = readout.report_fields
        with mock.patch.object(output, "working", working), \
                mock.patch.object(readout, "report_fields",
                                  side_effect=lambda done: happened.append("made") or fields(done)):
            self.shown_by_end(self.DONE)
        self.assertEqual(happened, ["Generating your report...", "made", "wait over"])

    def test_one_that_read_nothing_out_says_so_above_its_report(self):
        shown = self.shown_by_end(self.DONE[2:])
        self.assertIn("Nothing was read out.", shown)
        self.assertNotIn("Readout complete!", shown)

    def test_it_ends_as_a_conversion_does(self):
        shown = []
        with mock.patch.object(output, "tell", side_effect=lambda text="": shown.append(text)), \
                mock.patch.object(output, "show", side_effect=lambda text, *_: shown.append(text)), \
                mock.patch.object(output, "show_links", side_effect=lambda links, **_: shown.append(links)), \
                mock.patch.object(output, "say"), \
                mock.patch("shutil.get_terminal_size", return_value=os.terminal_size((100, 40))):
            readout.end(SimpleNamespace(readouts=self.DONE), "Switch the device off and on once more.")
        text = [item for item in shown if isinstance(item, str)]
        first = next(line for line in text if line.lstrip().startswith("Liberator:"))
        order = [text.index(line) for line in ("Readout complete!", "Switch the device off and on once more.",
                                               first, "You've reached the bit where I hold out my hat!")]
        self.assertEqual(order, sorted(order))
        self.assertNotIn("How it went:", text)
        self.assertTrue(any(line.lstrip().startswith("Accepted:") and "BASICR4 1.1.0" in line for line in text))
        self.assertTrue(any(line.lstrip().startswith("Not needed:") for line in text))
        self.assertEqual(shown[-1][0][0], report.SPONSORS_URL)
        self.assertFalse([line for line in text if "Readout saved in" in line])

    def test_a_second_ctrl_c_as_its_report_is_made_ends_it_all_the_same(self):
        # report.generating cut short: the report made after it, complete.
        with mock.patch.object(report, "generating", return_value=None):
            shown = self.shown_by_end(self.DONE)
        self.assertIn("Readout complete!", shown)
        self.assertTrue(any(line.lstrip().startswith("Liberator:") for line in shown))


class OfferTests(unittest.TestCase):
    def offer(self, url="http://127.0.0.1:9/readout"):
        """offer() to `url`: what was sent, what the run ends by saying, and
        whether a copy was left behind."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(prompts, "section") as shown, \
                mock.patch.object(output, "say"), mock.patch.object(prompts, "UNATTENDED", False), \
                mock.patch.object(prompts, "ask_choice") as menu, mock.patch.object(prompts, "ask_text") as typed, \
                mock.patch.object(readout, "upload_url", return_value=url), \
                mock.patch.object(readout, "send", return_value="r-1") as sent:
            ctx = a_ctx(tmp)
            ctx.readout = self.became = readout.Became("'Hall light' (NEWTHING)")
            said = readout.offer(ctx, MANIFEST, None)
            kept = (Path(tmp) / readout.NAME).exists()
        self.asked = [question for question in (shown, menu, typed) if question.called]
        return (unpacked(sent.call_args.args[0]) if sent.called else None), said, kept

    def test_it_is_sent_unasked(self):
        # The docs say what a readout holds: a question here only stops it
        # part way, and the email question waits for the tool's exit.
        sent, said, kept = self.offer()
        self.assertEqual(self.asked, [])
        self.assertFalse(kept)  # sent: no copy is left behind
        self.assertEqual(json.loads(sent["manifest.json"])["model"], MANIFEST["model"])
        self.assertEqual((said, self.became.outcome, self.became.detail), ("", readout.ACCEPTED, "r-1"))

    def test_its_stage_turns_its_spinner_while_it_is_sent(self):
        # Seen in a real readout: sending takes from a few seconds to a
        # minute or two, and inside a block the stage's spinner stops.
        with mock.patch.object(output, "transient_begin") as block:
            self.offer()
        block.assert_not_called()

    def test_from_a_test_run_it_is_kept_unsent(self):
        sent, _, kept = self.offer(None)
        self.assertIsNone(sent)
        self.assertTrue(kept)
        self.assertEqual((self.became.outcome, self.became.detail), (readout.KEPT, "a test run"))

    def test_the_owner_is_never_asked_for_their_wifi_password(self):
        # Where the settings hold none, the copy goes as it is: a question
        # here only makes people hesitate to send it.
        flash = b"\xff" * 0x20000
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(prompts, "ask_secret") as asked, \
                mock.patch.object(output, "say"), mock.patch.object(readout, "upload_url", return_value=None):
            readout.offer(a_ctx(tmp), MANIFEST, {"flash.bin": flash})
        asked.assert_not_called()


class OfferedAtA1Tests(unittest.TestCase):
    def test_an_account_of_devices_not_supported_offers_a_readout(self):
        with mock.patch.object(output, "transient_begin"), mock.patch.object(output, "transient_end"), \
                mock.patch.object(prompts, "section") as shown, \
                mock.patch.object(prompts, "ask_choice", return_value=3) as asked, \
                mock.patch.object(readout, "from_run", side_effect=errors.Finished("read")) as read:
            with self.assertRaises(errors.Finished):
                account.find_account_device(SimpleNamespace(email=lambda: "me@example.com",
                                                            state=SimpleNamespace(input=lambda key: None)), [DEVICE])
        self.assertIn("Read out my device, to help add support for it", asked.call_args.args[1])
        self.assertEqual(read.call_args.args[1], [DEVICE])
        self.assertIn("'Hall light' (NEWTHING)", " ".join(shown.call_args.args[1]))

    def test_an_empty_account_does_not(self):
        with mock.patch.object(output, "transient_begin"), mock.patch.object(output, "transient_end"), \
                mock.patch.object(prompts, "section"), \
                mock.patch.object(prompts, "ask_choice", side_effect=prompts.QuitRun) as asked:
            with self.assertRaises(prompts.QuitRun):
                account.find_account_device(SimpleNamespace(email=lambda: "me@example.com",
                                                            state=SimpleNamespace(input=lambda key: None)), [])
        self.assertEqual(len(asked.call_args.args[1]), 3)


class EndsTheRunTests(unittest.TestCase):
    def test_a_readout_at_a1_ends_the_run_with_nothing_converted(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_ctx(tmp)
            with mock.patch.object(output, "stage_end") as ended, mock.patch.object(output, "tell") as told, \
                    mock.patch.object(runner.routes, "begin_stage"), mock.patch.object(output, "say"), \
                    mock.patch.object(runner.routes, "STEP_INDEX",
                                      {"A1": ("Pair", mock.Mock(side_effect=errors.Finished("Sent, thank you!")))}):
                self.assertEqual(runner.execute(ctx, "A1"), 0)
            self.assertTrue(ctx.finished)
            self.assertEqual(ctx.state.status("A1"), "failed")
        ended.assert_called_with("complete")
        self.assertIn("Sent, thank you!", [call.args[0] for call in told.call_args_list])


class WebsiteProblemTests(unittest.TestCase):
    """Why the website could not be reached, said so someone can act on it."""

    def test_each_is_said_plainly_and_logged_as_it_was(self):
        import errno
        import socket
        import ssl
        offline = "this computer could not reach the website. Check its internet connection"
        for exc, said in (
                (urllib.error.URLError(OSError(errno.EHOSTUNREACH, "No route to host")), offline),
                (urllib.error.URLError(OSError(errno.ENETUNREACH, "Network is unreachable")), offline),
                (urllib.error.URLError(socket.gaierror(-2, "Name or service not known")), offline),
                (urllib.error.URLError(TimeoutError("timed out")), "the website did not answer in time"),
                (TimeoutError("The read operation timed out"), "the website did not answer in time"),
                (urllib.error.URLError(ConnectionRefusedError(111, "Connection refused")),
                 "the website did not take the connection. Try again later"),
                (ConnectionResetError(104, "Connection reset by peer"), "the website cut the connection off"),
                (urllib.error.URLError(ssl.SSLCertVerificationError(1, "certificate verify failed")),
                 "no secure connection to the website could be made"),
                (OSError("the website answered 503"), "the website answered 503")):
            with self.subTest(exc=exc), mock.patch.object(output, "log_only") as logged:
                self.assertTrue(readout.website_problem(exc).startswith(said), readout.website_problem(exc))
                self.assertIn(str(exc), logged.call_args.args[0])


class FailedTests(unittest.TestCase):
    """A readout that failed, as it ends: why, then its report."""

    def told(self, exc, began=True):
        ctx = SimpleNamespace(readouts=[readout.Became("'Hall'", outcome=readout.FAILED)] if began else [])
        with mock.patch.object(output, "tell") as told, mock.patch.object(output, "log_only") as self.logged, \
                mock.patch.object(readout, "end") as ended:
            readout.tell_failed(ctx, exc)
        return [call.args[0] for call in told.call_args_list], ended

    def test_one_not_sent_says_why_plainly_then_its_report_where_it_is_kept_in_the_log(self):
        # Seen: "FAILED: the readout could not be sent (<urlopen error [Errno 113]
        # No route to host>). It is kept in /a/long/path/readout.tar: send it later
        # ...", run together on two rows, and the run's way to carry on under it.
        path = runs.ROOT / "captures" / "devices" / "12-34-56-ab-cd-ef" / "runs" / "r" / "readout.tar"
        said, ended = self.told(readout.Unsent("this computer could not reach the website", path))
        self.assertEqual(said, ["The readout could not be sent: this computer could not reach the website."])
        self.assertIn(str(path), self.logged.call_args.args[0])
        ended.assert_called_once_with(mock.ANY, "", failed=True)

    def test_any_other_failure_says_failed(self):
        said, ended = self.told(errors.Abort("the device stopped answering"))
        self.assertEqual(said, ["FAILED: the device stopped answering"])
        ended.assert_called_once()

    def test_one_that_reached_no_device_has_no_report(self):
        self.told(errors.Abort("no network"), began=False)[1].assert_not_called()

    def test_a_run_s_readout_that_failed_ends_as_a_readout_not_as_the_run(self):
        # Seen: a readout chosen at A1 that could not be sent ended with the
        # run's "Fix the cause, then run the same command again" and a
        # conversion's report - Firmware, Retries, Checks - not a readout's.
        unsent = readout.Unsent("this computer could not reach the website", Path("readout.tar"))

        def fail(ctx, _devices):
            ctx.readouts.append(readout.Became("'Hall'", outcome=readout.FAILED))
            raise unsent
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_ctx(tmp)
            with mock.patch.object(output, "stage_end"), mock.patch.object(output, "set_stage_width"), \
                    mock.patch.object(readout, "read_out_chosen", side_effect=fail), \
                    mock.patch.object(readout, "tell_failed") as told, self.assertRaises(errors.Finished) as ended:
                readout.from_run(ctx, [DEVICE])
        told.assert_called_once_with(ctx, unsent)
        self.assertEqual((str(ended.exception), ended.exception.code), ("", 1))
        self.assertTrue(ctx.reported, "the readout's report is shown: not the run's too")

    def test_a_run_s_readout_refused_for_want_of_a_secret_is_not_a_readout_ended(self):
        refused = errors.Locked(errors.OPENBEKEN_WEB_PASSWORD, "192.0.2.60")

        def fail(ctx, _devices):
            ctx.readouts.append(readout.Became("'Hall'", outcome=readout.FAILED))
            raise refused
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_ctx(tmp)
            with mock.patch.object(output, "stage_end"), mock.patch.object(output, "set_stage_width"), \
                    mock.patch.object(readout, "read_out_chosen", side_effect=fail), \
                    mock.patch.object(readout, "tell_failed") as told, self.assertRaises(errors.Locked) as ended:
                readout.from_run(ctx, [DEVICE])
        self.assertIs(ended.exception, refused)
        told.assert_not_called()

    def test_a_run_s_readout_that_failed_before_any_device_fails_as_the_run(self):
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_ctx(tmp)
            with mock.patch.object(output, "stage_end"), mock.patch.object(output, "set_stage_width"), \
                    mock.patch.object(readout, "read_out_chosen", side_effect=errors.Abort("no network")), \
                    mock.patch.object(readout, "tell_failed") as told, self.assertRaises(errors.Abort) as ended:
                readout.from_run(ctx, [DEVICE])
        self.assertNotIsInstance(ended.exception, errors.Finished)
        told.assert_not_called()


class RunTurnedReadoutFailedTests(unittest.TestCase):
    """A readout chosen at A1, when the run found no supported device, that
    failed: ended as a readout on its own ends, through the run's own A1."""

    def test_it_shows_the_readout_s_failure_and_report_not_the_run_s(self):
        # Seen: the readout's failure as "FAILED: ...", then "Fix the cause,
        # then run the same command again" and a conversion's report.
        def fail(ctx, _devices):
            ctx.readouts.append(readout.Became("'Hall'", "M5-2C-120", outcome=readout.FAILED))
            raise readout.Unsent("this computer could not reach the website", Path("readout.tar"))
        with tempfile.TemporaryDirectory() as tmp:
            ctx = a_ctx(tmp)
            with mock.patch.object(output, "stage_end"), mock.patch.object(output, "set_stage_width"), \
                    mock.patch.object(output, "tell") as told, mock.patch.object(output, "say"), \
                    mock.patch.object(output, "log_only"), mock.patch.object(runner.routes, "begin_stage"), \
                    mock.patch.object(readout, "read_out_chosen", side_effect=fail), \
                    mock.patch.object(readout, "end") as ended, \
                    mock.patch.object(runner.routes, "STEP_INDEX",
                                      {"A1": ("Pair", lambda ctx: readout.from_run(ctx, [DEVICE]))}):
                self.assertEqual(runner.execute(ctx, "A1"), 0)
            said = [call.args[0] for call in told.call_args_list if call.args]
            self.assertEqual(ctx.finished.code, 1)   # the run exits failed (runner.run_steps)
            self.assertTrue(ctx.reported)            # its own report is not offered too (cli.stopped_report)
        self.assertIn("The readout could not be sent: this computer could not reach the website.", said)
        self.assertFalse([line for line in said if line.startswith("FAILED") or "Fix the cause" in line], said)
        ended.assert_called_once_with(ctx, "", failed=True)

    def test_its_report_is_the_readout_s(self):
        # The readout's fields, never a conversion's.
        done = [readout.Became("'Hall'", "M5-2C-120", "", "1.0.0", None, readout.FAILED)]
        shown = []
        with mock.patch.object(output, "tell", side_effect=lambda text="": shown.append(text)), \
                mock.patch.object(output, "show"), mock.patch.object(output, "show_link"), \
                mock.patch.object(output, "say"), mock.patch.object(report.hostsys, "copy_to_clipboard"), \
                mock.patch("shutil.get_terminal_size", return_value=os.terminal_size((100, 40))):
            readout.end(SimpleNamespace(readouts=done), "", failed=True)
        # Two columns a row: each label is a word or two before a colon.
        labels = set(re.findall(r"(\w+(?: \w+)?): ", " ".join(shown)))
        self.assertTrue({"Devices", "Accepted", "Failed"} <= labels, shown)
        self.assertFalse({"Firmware", "Retries", "Checks", "Backup"} & labels, shown)


class KeptToSendTests(unittest.TestCase):
    """A readout that could not be sent is sent beside a later run, as it
    starts: unasked, as it was to be sent anyway, and never one a test run
    kept, which sends nothing."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        for patch in (mock.patch.object(readout, "TO_SEND", self.root / "queue"),
                      mock.patch.object(output, "log_only"), mock.patch.object(output, "say"),
                      mock.patch.object(readout.signup, "SITTING", readout.signup.Sitting()),
                      mock.patch.object(readout.report_upload, "work_beside"),
                      mock.patch.object(readout.report_upload, "proof_of", return_value="1:2"),
                      mock.patch.object(readout, "_posted", 0.0)):
            patch.start()
            self.addCleanup(patch.stop)
        self.paced = mock.patch.object(readout, "wait_turn")   # paced in tests of their own
        self.paced.start()
        self.addCleanup(self.paced.stop)

    def kept(self, name, age=0.0):
        path = self.root / name
        path.write_bytes(name.encode())
        readout.keep_to_send(path)
        then = time.time() - age
        os.utime(readout.to_send(path), (then, then))
        return path

    def send(self, *answers):
        with mock.patch.object(readout, "post", side_effect=list(answers)) as posted:
            readout.send_kept("http://127.0.0.1:9/readout")
        return [call.args[0] for call in posted.call_args_list]

    def test_one_not_sent_is_kept_to_send_one_a_test_run_kept_is_not(self):
        for url, sending, queued in (("http://127.0.0.1:9/readout", OSError("no route"), True), (None, None, False)):
            with self.subTest(url=url), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(readout, "upload_url", return_value=url), \
                    mock.patch.object(readout, "send", side_effect=sending):
                ctx = a_ctx(tmp)
                ctx.readout = readout.Became("'Hall'")
                with contextlib.suppress(readout.Unsent):
                    readout.offer(ctx, MANIFEST, None)
                self.assertTrue((Path(tmp) / readout.NAME).exists())   # kept either way
                self.assertEqual(readout.to_send(Path(tmp) / readout.NAME).exists(), queued)

    def test_every_one_is_sent_oldest_first_each_deleted_and_its_reference_kept_for_the_sign_up(self):
        kept = [self.kept("a.tar", 10), self.kept("b.tar", 20), self.kept("c.tar", 30)]
        self.assertEqual(self.send("r-1", readout.ENOUGH, "r-3"), [b"c.tar", b"b.tar", b"a.tar"])
        self.assertEqual([path.exists() for path in kept], [False] * 3)
        self.assertEqual(readout.kept_to_send(), [])
        self.assertEqual(list(readout.signup.SITTING.readouts), ["r-1", "r-3"])

    def test_turned_away_for_now_or_not_reached_it_waits_for_a_later_run(self):
        def answered(code, why):
            return urllib.error.HTTPError("http://127.0.0.1:9/readout", code, why, None, None)
        for trouble in (answered(429, "Too many"), answered(503, "Twenty a day"),
                        # Its work gone stale while it waited for its turn: made afresh next time.
                        answered(403, "Proof does not check out"),
                        urllib.error.URLError(OSError(113, "No route to host"))):
            with self.subTest(trouble=trouble):
                path = self.kept("a.tar")
                self.kept("b.tar", 5)
                self.assertEqual(len(self.send(trouble)), 1)   # the rest not tried after it
                self.assertTrue(path.exists())
                self.assertEqual(len(readout.kept_to_send()), 2)

    def clocked(self, own_sending_for=0.0):
        """send_kept of three, paced on a clock of its own: when each was sent,
        one of the run's own being sent for `own_sending_for` seconds first."""
        self.paced.stop()
        clock, sent = [1000.0], []

        def sleep(seconds):
            clock[0] += seconds
            if clock[0] >= 1000.0 + own_sending_for:
                readout._own_sending.clear()

        def post(*_):
            sent.append(clock[0])
            readout._posted = clock[0]
            return "r"
        for name in ("a.tar", "b.tar", "c.tar"):
            self.kept(name)
        if own_sending_for:
            readout._own_sending.set()
        self.addCleanup(readout._own_sending.clear)
        with mock.patch.object(readout.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(readout.time, "sleep", side_effect=sleep), \
                mock.patch.object(readout, "post", side_effect=post):
            readout.send_kept("http://127.0.0.1:9/readout")
        self.paced.start()
        return sent

    def test_each_goes_a_pace_after_the_last_as_the_website_takes_two_a_minute(self):
        sent = self.clocked()
        self.assertEqual(len(sent), 3)
        self.assertTrue(all(later - earlier >= readout.SEND_KEPT_PACE for earlier, later in zip(sent, sent[1:])), sent)

    def test_none_goes_while_one_of_the_runs_own_is_being_sent(self):
        sent = self.clocked(own_sending_for=90.0)
        self.assertGreaterEqual(sent[0], 1000.0 + 90.0)

    def test_the_runs_own_readout_holds_them_off_while_it_is_sent(self):
        seen = []
        with mock.patch.object(readout, "PROOF_BITS", 1), \
                mock.patch.object(readout, "post", side_effect=lambda *_: seen.append(readout._own_sending.is_set()) or "r"):
            readout.send(b"data", "http://127.0.0.1:9/readout")
        self.assertEqual(seen, [True])
        self.assertFalse(readout._own_sending.is_set())

    def test_one_waited_on_is_not_claimed_so_the_tool_may_exit_meanwhile(self):
        # Claimed, it would be passed over by the next run for CLAIM_LASTS.
        self.kept("a.tar")
        claims = []
        self.paced.stop()
        with mock.patch.object(readout, "wait_turn",
                               side_effect=lambda: claims.append(list(readout.TO_SEND.glob("*" + readout.SENDING)))), \
                mock.patch.object(readout, "post", return_value="r"):
            readout.send_kept("http://127.0.0.1:9/readout")
        self.paced.start()
        self.assertEqual(claims, [[], []])

    def test_one_turned_away_for_good_is_forgotten_its_file_left_for_readout_send(self):
        path = self.kept("a.tar")
        self.send(urllib.error.HTTPError("http://127.0.0.1:9/readout", 400, "Bad format", None, None))
        self.assertTrue(path.exists())
        self.assertEqual(readout.kept_to_send(), [])

    def test_one_another_run_is_sending_is_left_be_unless_that_run_ended_part_way(self):
        path = self.kept("a.tar")
        claimed = readout.to_send(path).with_name(readout.to_send(path).name + readout.SENDING)
        readout.to_send(path).rename(claimed)
        self.assertEqual(self.send(), [])
        then = time.time() - readout.CLAIM_LASTS - 1
        os.utime(claimed, (then, then))
        self.assertEqual(self.send("r-1"), [b"a.tar"])
        self.assertFalse(path.exists())

    def test_one_whose_file_is_gone_is_forgotten(self):
        path = self.kept("a.tar")
        path.unlink()
        self.assertEqual(self.send(), [])
        self.assertEqual(readout.kept_to_send(), [])

    def test_sent_beside_the_run_never_from_the_emulator_or_a_test_run(self):
        self.kept("a.tar")
        for url, emulated, started in (("http://127.0.0.1:9/readout", False, True),
                                       ("http://127.0.0.1:9/readout", True, False), (None, False, False)):
            with self.subTest(url=url, emulated=emulated), \
                    mock.patch.object(readout, "upload_url", return_value=url), \
                    mock.patch.object(readout.hostsys, "emulated", return_value=emulated), \
                    mock.patch.object(readout.report_upload, "in_background") as beside:
                readout.send_kept_beside()
            self.assertEqual(beside.called, started)

    def test_one_sent_by_hand_is_not_sent_again(self):
        path = self.kept("a.tar")
        with mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"), \
                mock.patch.object(readout, "send", return_value="r-1"):
            readout.send_saved(path)
        self.assertEqual(readout.kept_to_send(), [])


class OfferScreenTests(unittest.TestCase):
    """A readout that cannot be sent says why, and where it is kept."""

    def offer(self, url, sending=None):
        from tests.autoflash.test_unlock import drawn
        said = {}

        def body(look):
            with tempfile.TemporaryDirectory() as tmp, mock.patch.object(prompts, "UNATTENDED", False), \
                    mock.patch.object(readout, "upload_url", return_value=url), \
                    mock.patch.object(readout, "send", side_effect=sending or (lambda data, url: "r-1")):
                try:
                    said["end"] = readout.offer(a_ctx(tmp), MANIFEST, None)
                except readout.Abort as exc:
                    said["end"] = str(exc)
        _, final = drawn(body)
        return final, said["end"]

    def test_left_when_sending_fails_to_say_what(self):
        _, said = self.offer("http://127.0.0.1:9/readout", sending=OSError("no route"))
        self.assertIn("could not be sent", said)

    def test_why_it_was_not_sent_is_said_plainly(self):
        no_route = urllib.error.URLError(OSError(113, "No route to host"))
        _, said = self.offer("http://127.0.0.1:9/readout", sending=no_route)
        self.assertIn("could not be sent: this computer could not reach the website", said)
        self.assertNotIn("urlopen", said)

    def test_one_kept_is_named_as_the_runs_log_is_from_the_checkout(self):
        # Seen in an emulator readout that could not be sent: its readout named
        # from the root (/state/work/captures/...), its log under the report
        # from the checkout (captures/...).
        for batch in (None,):
            with self.subTest(batch=batch), tempfile.TemporaryDirectory() as tmp, \
                    mock.patch.object(runs, "ROOT", Path(tmp).resolve()), \
                    mock.patch.object(readout, "upload_url", return_value="http://127.0.0.1:9/readout"), \
                    mock.patch.object(readout, "send", side_effect=OSError("no route")):
                ctx = a_ctx(tmp)
                ctx.dir = Path(tmp, "captures/devices/123456abcdef/runs/1")
                ctx.dir.mkdir(parents=True)
                readouts = readout.readouts(ctx)
                readouts.append(readout.Became.of(DEVICE))
                ctx.readout = readouts[-1]
                try:
                    said = readout.offer(ctx, MANIFEST, None, batch=batch, device=DEVICE)
                except readout.Abort as exc:
                    said = str(exc)
                self.assertIn("kept in captures/devices/123456abcdef/runs/1/readout", said)
                self.assertNotIn(tmp, said)


if __name__ == "__main__":
    unittest.main()

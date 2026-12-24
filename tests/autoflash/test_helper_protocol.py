"""The helper's protocol, this computer's side (tools/autoflash/helper_protocol.py),
against a stand-in helper that keeps the same rules as the real one
(firmware/helper/: its core, and its ESP-IDF layer), and the values the two
share: the device's own checks are tried on the device itself by
tools/espressif/emulator/helper_check.py, and the core's on this computer by
tests/repo/test_helper_core.py."""

from __future__ import annotations

import dataclasses
import hashlib
import http.client
import http.server
import io
import re
import socket
import threading
import unittest
import urllib.error
import urllib.parse
from pathlib import Path
from unittest import mock

from tools.autoflash import helper_protocol, plans
from tools.autoflash.device import DeviceError
from tools.espressif import chips, flashmap, layouts
from tools.autoflash.helper_protocol import Helper, HelperError, NoAnswer, Refused, Spoilt

SECTOR = plans.SECTOR
LAYOUT = layouts.SONOFF_DUAL_OTA
TABLE_END = plans.TABLE_ADDRESS + SECTOR
BRIDGE = Path(__file__).resolve().parents[2] / "firmware/helper"
# The helper's C: its core, the same on every chip, then its ESP-IDF layer.
HELPER_C = [BRIDGE / "core/helper_core.h", BRIDGE / "core/helper_core.c", BRIDGE / "espidf/main/layout_espidf.h",
            BRIDGE / "espidf/main/platform_espidf.c"]


def tasmota_table() -> bytes:
    from tests.autoflash.test_plans import tasmota_table as made
    return made()



def identity_plan() -> plans.Plan:
    """One whole write: the identity's sector, at the top of the flash."""
    return plans.Plan(name="identity", title="the identity", table_sha256=LAYOUT.table_sha256,
                      steps=[plans.Write("identity", 0x3FF000, whole=True)], blobs={"identity": b"\x01" * SECTOR}).check()

class StandIn:
    """A 4 MiB flash, its table Sonoff's (`layout`'s, where its firmware reads
    it), the helper running from ota_1, an ESP32-C3's bootloader at 0. As
    ESP-IDF's server does, a refusal is answered before the body is read, the
    body read and dropped after.

    `fail`: answers to give instead, first come first served, as (path,
    status) - a status of 0 drops the connection with no answer, -1 cuts a
    reply off part way. `drop_next_answer`: a write is done, its answer lost.
    `spoil_next`: a write's first byte goes wrong on the flash.
    `drop_next_answer` applies to POST /update too: taken, its answer lost.

    The boot selection as far as /status's "fallback" shows it (platform_espidf.c's
    fallback_slot and pin_self): `selected`, the slot that starts next, Sonoff's
    in ota_0 as the helper selects it starting; `others`, the slots holding
    firmware other than the helper. A write or erase from the table's end on
    makes the helper the next start first, but one in its own slot past its
    image (helper_core.c's in_own_tail); one at a slot's start puts an app there, or
    takes it away; a boot selection written selects. `mac`: what its eFuses say.

    on_tasmotas_table(): the helper as Tasmota's safeboot leaves it on a move
    from Tasmota - from app0 at 0xE0000, on Tasmota's own table, with no slot
    to fall back to and none to pin itself over (platform_espidf.c's app_main)."""

    def __init__(self, layout: layouts.Layout = LAYOUT) -> None:
        self.flash = bytearray(b"\xff" * 0x400000)
        self.layout = layout
        self.flash[layout.sonoff_table_at:layout.sonoff_table_at + len(layout.table)] = layout.table
        self.running = 1   # the slot the helper runs from
        self.selected = 0
        self.others = {0}
        self.own = (layout.ota[1], layout.ota[1] + 0x90000)
        self.updates: list[bytes] = []   # each POST /update body: the helper moved to its other slot
        self.bootloader_at = chips.ESP32C3.bootloader_at
        self.writes: list[tuple[int, int, bool]] = []
        self.requests: list[tuple[str, str]] = []
        self.fail: list[tuple[str, int]] = []
        self.drop_next_answer = False
        self.spoil_next = False
        self.restart_answer = 200
        self.given = ""        # what /status says of Wi-Fi details given, a line or nothing
        self.home = "home network: joined 192.0.2.50\n"   # and of the home network
        self.wifi: list[bytes] = []   # each POST /wifi body
        self.mac = "12:34:56:ab:cd:ef"
        self.app0 = False   # running from Tasmota's app0, on Tasmota's table
        self.limit = plans.WHOLE_LIMIT   # the most a write may hold, as /info says
        self.erase_from = TABLE_END   # nothing below is erased (plat_erase_from)

    def on_tasmotas_table(self, table: bytes) -> "StandIn":
        self.flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + len(table)] = table
        self.app0, self.selected, self.others = True, None, set()
        self.own = (layouts.TASMOTA_APP0, layouts.TASMOTA_APP0 + 0x90000)
        return self

    def table(self) -> str:
        """The table a write is checked against (plat_table_at in platform_espidf.c): at
        0x8000 once one is there, its first entry a partition's."""
        at = plans.TABLE_ADDRESS
        if self.flash[at:at + len(flashmap.ENTRY_MAGIC)] != flashmap.ENTRY_MAGIC:
            at = self.layout.sonoff_table_at
        return hashlib.sha256(self.flash[at:at + SECTOR]).hexdigest()

    def fallback(self) -> int | None:
        """The slot a power cycle starts, when it is not the helper."""
        if self.app0:
            return None
        return self.selected if self.selected != self.running and self.selected in self.others else None

    def fallback_line(self) -> str:
        """The fallback as /info says it (platform_espidf.c's plat_info_slots)."""
        slot = self.fallback()
        if slot is None:
            return "none"
        return f"ota_{slot} at 0x{self.layout.ota[slot]:x}, 0x{self.layout.slot_size:x} bytes"

    def pin(self) -> None:
        if self.fallback() is not None:
            self.selected = self.running

    def put(self, at: int, data: bytes) -> None:
        """`data` written (or erased) at `at`, and the boot selection with it."""
        if self.app0:
            self.flash[at:at + len(data)] = data
            return
        slot = self.layout.ota[self.running]
        if at >= TABLE_END and not self.own[1] <= at <= at + len(data) <= slot + self.layout.slot_size:
            self.pin()
        self.flash[at:at + len(data)] = data
        for slot, start in enumerate(self.layout.ota):
            if at <= start < at + len(data):
                (self.others.add if data[start - at:start - at + 1] == b"\xe9" else self.others.discard)(slot)
        for slot in range(len(self.layout.ota)):
            if at == self.layout.otadata and data == plans.otadata_selecting(slot):
                self.selected = slot

    def info(self) -> str:
        """What /info says (helper_core.c's info_handler, platform_espidf.c's lines)."""
        return (f"bridge 5.0.0\nchip: esp32c3\nflash size: {len(self.flash)}\n"
                f"partition table sha256: {self.table()}\n"
                f"own image: 0x{self.own[0]:x} to 0x{self.own[1]:x}\n"
                f"write limit: {self.limit}\n"
                f"run record: 0x{self.own[1] + 2 * SECTOR:x}\n"
                f"boot id: 0a1b2c3d4e5f6071\nuptime: 42\n"
                + (f"running slot: ota_0 at 0x{layouts.TASMOTA_APP0:x}, 0x2d0000 bytes\n" if self.app0 else
                   f"running slot: ota_{self.running} at 0x{self.layout.ota[self.running]:x}, "
                   f"0x{self.layout.slot_size:x} bytes\n")
                + f"fallback slot: {self.fallback_line()}\n")

    def efuse(self) -> bytes | None:
        from tests.autoflash.test_records import efuse_with_mac
        return efuse_with_mac(self.mac)

    def restart(self) -> tuple[int, bytes]:
        return self.restart_answer, b"Restarting.\n"

    def restart_into(self, at: int) -> tuple[int, bytes]:
        """POST /restart?into=: refused, as the ESP-IDF layer does (plat_start_into)."""
        return helper_protocol.UNSAFE, b"This helper starts nothing by address.\n"

    def tell_layout(self, size_map: int) -> tuple[int, bytes]:
        """POST /layout, which the ESP8266's helper alone serves."""
        return 404, b"Not found.\n"

    def refusal(self, at: int, length: int, whole: bool, table: str) -> str | None:
        if at % SECTOR or not length or at + length > len(self.flash):
            return "not whole sectors inside the flash"
        if at < self.own[1] and self.own[0] < at + length:
            return "reaches this helper's own image"
        if at < TABLE_END and not whole:
            return "below the table, a write must be whole"
        if at < TABLE_END and not (at == plans.TABLE_ADDRESS
                                   or (at == self.bootloader_at and at + length <= plans.TABLE_ADDRESS)):
            return "below the table, a write is the bootloader or the table"
        if table != self.table():
            return "the partition table is another"
        return None


def serve(stand_in: StandIn) -> tuple[http.server.HTTPServer, str]:
    class Handler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *args) -> None:
            pass

        def answer(self, code: int, body: bytes) -> None:
            self.send_response(code)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def drain(self) -> None:
            self.rfile.read(int(self.headers.get("Content-Length", "0")))

        def cut(self) -> None:
            self.close_connection = True
            self.connection.shutdown(socket.SHUT_RDWR)

        def query(self) -> dict[str, str]:
            return {k: v[0] for k, v in urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query).items()}

        def failed(self, path: str) -> bool:
            """A failure asked of this request, given; True if it was."""
            stand_in.requests.append((self.command, path))
            for index, (where, code) in enumerate(stand_in.fail):
                if where == path:
                    del stand_in.fail[index]
                    self.drain()
                    if code == 0:
                        self.cut()
                    elif code == -1:
                        self.send_response(200)
                        self.send_header("Content-Length", "100")
                        self.end_headers()
                        self.wfile.write(b"x" * 10)
                        self.cut()
                    else:
                        self.answer(code, f"failed as asked: {code}\n".encode())
                    return True
            return False

        def do_GET(self) -> None:
            path, q = urllib.parse.urlparse(self.path).path, self.query()
            if self.failed(path):
                return None
            if path == "/status":
                fallback = b"" if stand_in.fallback() is not None else b"fallback: none - nothing but this helper would start\n"
                return self.answer(200, b"bridge 5.0.0\n" + stand_in.home.encode() + stand_in.given.encode()
                                   + fallback)
            if path == "/efuse":
                efuse = stand_in.efuse()
                return self.answer(200, efuse) if efuse is not None else self.answer(404, b"Not found.\n")
            if path == "/info":
                return self.answer(200, stand_in.info().encode())
            if ("at" in q) != ("len" in q):
                return self.answer(helper_protocol.MALFORMED, b"A range is at= and len=, in bytes.\n")
            at, length = int(q.get("at", "0"), 0), int(q.get("len", str(len(stand_in.flash))), 0)
            if at + length > len(stand_in.flash):
                return self.answer(helper_protocol.OUTSIDE, b"That range is outside the flash.\n")
            data = bytes(stand_in.flash[at:at + length])
            if path == "/flash":
                return self.answer(200, data)
            return self.answer(200, hashlib.sha256(data).hexdigest().encode() + b"\n")

        def do_POST(self) -> None:
            path, q = urllib.parse.urlparse(self.path).path, self.query()
            if self.failed(path):
                return None
            if path == "/restart":
                self.drain()
                return self.answer(*(stand_in.restart_into(int(q["into"], 0)) if "into" in q else stand_in.restart()))
            if path == "/layout":
                self.drain()
                return self.answer(*stand_in.tell_layout(int(q["map"])))
            if path == "/update":
                stand_in.updates.append(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                stand_in.others.discard(1 - stand_in.running)
                stand_in.running = 1 - stand_in.running
                stand_in.selected = 1 - stand_in.running   # the slot it left, selected as it starts
                at = stand_in.layout.ota[stand_in.running]
                stand_in.own = (at, at + 0x90000)
                if stand_in.drop_next_answer:
                    stand_in.drop_next_answer = False
                    return self.cut()
                return self.answer(200, b"Upload verified. Rebooting into the new application...\n")
            if path == "/wifi":
                stand_in.wifi.append(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                details = urllib.parse.parse_qs(stand_in.wifi[-1].decode(), keep_blank_values=True)
                if not 1 <= len(details.get("ssid", [""])[0].encode()) <= 32:
                    return self.answer(helper_protocol.MALFORMED, b"A Wi-Fi name is 1 to 32 bytes.\n")
                return self.answer(helper_protocol.TRYING, b"Trying them for 20 s.\n")
            if "at" not in q or "table" not in q or (path == "/write" and "sha256" not in q):
                self.drain()
                return self.answer(helper_protocol.MALFORMED, b"A write is at=, sha256= and table=.\n")
            at, table = int(q["at"], 0), q["table"]
            if path == "/erase":
                self.drain()
                length = int(q["len"], 0)
                why = stand_in.refusal(at, length, False, table) if at >= stand_in.erase_from else "never below the table"
                if why:
                    return self.answer(helper_protocol.UNSAFE, why.encode())
                stand_in.put(at, b"\xff" * length)
                return self.answer(200, b"erased\n")
            whole = q.get("whole") == "1"
            length = int(self.headers.get("Content-Length", "0"))
            if not 0 < length <= stand_in.limit:
                self.answer(helper_protocol.MALFORMED, f"A write is 1 to {stand_in.limit} bytes.\n".encode())
                return self.drain()
            why = stand_in.refusal(at, len(plans.padded(b"\0" * length)), whole, table)
            if why:
                self.answer(helper_protocol.UNSAFE, why.encode())   # before the body, as httpd
                return self.drain()
            body = self.rfile.read(length)
            if hashlib.sha256(body).hexdigest() != q["sha256"]:
                return self.answer(helper_protocol.SPOILT, f"The bytes arrived as {hashlib.sha256(body).hexdigest()}, "
                                                           f"not {q['sha256']}. Nothing was written.\n".encode())
            data = plans.padded(body)
            if stand_in.spoil_next:
                stand_in.spoil_next = False
                data = b"\0" + data[1:]
            stand_in.put(at, data)
            stand_in.writes.append((at, len(body), whole))
            if stand_in.drop_next_answer:
                stand_in.drop_next_answer = False
                return self.cut()
            return self.answer(200, b"written\n")

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"127.0.0.1:{server.server_address[1]}"


def app_plan(image: bytes, identity: bytes | None = None) -> plans.Plan:
    """An app into ota_0, beside the helper in ota_1, the identity with it
    where given, then the boot selection: a plan as the ESPHome route makes."""
    steps, blobs = [plans.Write("app", LAYOUT.ota[0])], {"app": image, "otadata": plans.otadata_selecting(0)}
    if identity is not None:
        steps.append(plans.Write("identity", 0x3FF000, whole=True))
        blobs["identity"] = identity
    return plans.Plan(name="app", title="an app", table_sha256=LAYOUT.table_sha256,
                      steps=[*steps, plans.Write("otadata", LAYOUT.otadata, whole=True)], blobs=blobs).check()


def closed_port() -> int:
    """A port picked here and let go of: nothing answers on it."""
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class StandInTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.device = StandIn()
        server, self.host = serve(self.device)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.helper = Helper(self.host, timeout=10)
        self.pauses: list[float] = []
        patcher = mock.patch.object(helper_protocol.time, "sleep", side_effect=self.pauses.append)
        patcher.start()
        self.addCleanup(patcher.stop)

    def posts(self, path: str = "/write") -> int:
        return sum(1 for request in self.device.requests if request == ("POST", path))


class HelperProtocolTests(StandInTestCase):
    def test_it_knows_a_helper_from_an_earlier_bridge(self):
        self.assertEqual(self.helper.version(), (5, 0, 0))   # its first line's, not the next
        self.assertTrue(self.helper.writes())
        with mock.patch.object(self.helper, "_request", return_value=b""):
            self.assertIsNone(self.helper.version())
        self.assertEqual(helper_protocol.version_of("bridge 4.4.7"), (4, 4, 7))
        self.assertLess(helper_protocol.version_of("bridge 4.4.7"), helper_protocol.FIRST_VERSION)
        self.assertIsNone(helper_protocol.version_of("bridge v5"))
        with mock.patch.object(self.helper, "version", return_value=None):
            self.assertFalse(self.helper.writes())
        with mock.patch.object(self.helper, "version", return_value=(4, 4, 7)):
            self.assertFalse(self.helper.writes())
        with mock.patch.object(self.helper, "version", return_value=helper_protocol.FIRST_VERSION):
            self.assertTrue(self.helper.writes())

    def test_it_reads_where_the_helper_runs(self):
        self.assertEqual(helper_protocol.slot_address(self.helper.info()), LAYOUT.ota[1])
        self.assertIsNone(helper_protocol.slot_address({"running slot": "ota_1"}))
        self.assertIsNone(helper_protocol.slot_address({}))
        self.assertEqual(helper_protocol.parse_info("bridge 5.0.0\nnot a line\na: b\n"),
                         {"name": "bridge 5.0.0", "a": "b"})
        self.assertEqual(helper_protocol.parse_info(""), {})

    def test_ranged_reads_and_hashes(self):
        table = self.helper.read(plans.TABLE_ADDRESS, SECTOR)
        self.assertEqual(hashlib.sha256(table).hexdigest(), LAYOUT.table_sha256)
        self.assertEqual(self.helper.sha256(plans.TABLE_ADDRESS, SECTOR), LAYOUT.table_sha256)
        with self.assertRaises(Refused):
            self.helper.read(0x3FF000, 0x2000)

    def test_a_checked_read_is_read_again_until_it_is_what_the_device_hashes(self):
        self.device.flash[0x100000:0x101000] = b"\x42" * SECTOR
        # Cut off once on the way, the read is asked again whole.
        self.device.fail = [("/flash", -1)]
        self.assertEqual(self.helper.read_checked(0x100000, SECTOR), b"\x42" * SECTOR)
        # Arriving otherwise than the device hashes it, as often as it is tried.
        with mock.patch.object(Helper, "read", return_value=b"\x41" * SECTOR) as read, \
                self.assertRaisesRegex(HelperError, "arrived other than the device has it"):
            self.helper.read_checked(0x100000, SECTOR, tries=3)
        self.assertEqual(read.call_count, 3)
        with self.assertRaisesRegex(HelperError, "outside the flash"):
            self.helper.read_checked(0x3FF000, 0x2000)

    def test_an_app_goes_in_blocks_then_the_selection_whole(self):
        image = bytes(range(256)) * 0x1100 + b"end"   # a little over 0x110000 bytes
        self.helper.run(app_plan(image))
        self.assertEqual(bytes(self.device.flash[LAYOUT.ota[0]:LAYOUT.ota[0] + len(image)]), image)
        self.assertEqual(bytes(self.device.flash[LAYOUT.otadata:LAYOUT.otadata + 0x2000]),
                         plans.otadata_selecting(0))
        blocks = [write for write in self.device.writes if LAYOUT.ota[0] <= write[0] < LAYOUT.ota[0] + LAYOUT.slot_size]
        self.assertEqual([length for _, length, _ in blocks[:-1]], [plans.WHOLE_LIMIT] * (len(blocks) - 1))
        self.assertEqual(self.device.writes[-1], (LAYOUT.otadata, 0x2000, True))   # last, whole

    def test_each_step_in_its_order(self):
        sector = b"\x01" * SECTOR
        self.helper.run(app_plan(b"\xe9" * 0x3000, sector))
        self.assertEqual([at for at, _, _ in self.device.writes], [LAYOUT.ota[0], 0x3FF000, LAYOUT.otadata])
        self.assertEqual(bytes(self.device.flash[0x3FF000:]), sector)

    def test_progress_and_each_steps_start_are_told(self):
        steps, progress = [], []
        plan = app_plan(b"\xe9" * 0x11000)
        result = self.helper.run(plan, progress=lambda done, of: progress.append((done, of)), before=steps.append)
        self.assertEqual(steps, plan.steps)
        self.assertEqual(progress, [(16, 19), (17, 19), (19, 19)])
        self.assertEqual(result, {"plan": "app", "steps": 2, "sectors": 19})

    def test_an_erase_is_checked_clear(self):
        self.device.flash[0x100000:0x102000] = b"\0" * 0x2000
        plan = plans.Plan(name="clear", title="a region", table_sha256=LAYOUT.table_sha256,
                          steps=[plans.Erase(0x100000, 0x2000)]).check()
        self.helper.run(plan)
        self.assertEqual(bytes(self.device.flash[0x100000:0x102000]), b"\xff" * 0x2000)

    def test_an_apps_first_sector_cleared_then_written_is_not_held_to_the_clearing(self):
        # plans.app_steps: the erase's check is written over by the sector
        # written last; a table after them must not find it changed.
        table = bytearray(self.device.flash[plans.TABLE_ADDRESS:TABLE_END])
        table[-1] = 0x00
        plan = plans.Plan(name="app", title="an app", table_sha256=LAYOUT.table_sha256,
                          steps=[plans.Erase(LAYOUT.ota[0], SECTOR), plans.Write("app", LAYOUT.ota[0] + SECTOR),
                                 plans.Write("head", LAYOUT.ota[0]), plans.Write("table", plans.TABLE_ADDRESS,
                                                                                whole=True)],
                          blobs={"app": b"\x11" * SECTOR, "head": b"\xe9" * SECTOR, "table": bytes(table)}).check()
        self.helper.run(plan)
        self.assertEqual(self.device.table(), hashlib.sha256(table).hexdigest())

    def test_a_step_beside_one_written_over_is_still_held_to_its_check(self):
        # Only what a later step writes over leaves the checks the table waits on.
        table = bytearray(self.device.flash[plans.TABLE_ADDRESS:TABLE_END])
        table[-1] = 0x00
        at = LAYOUT.ota[0]
        for first, second in ((at, at + SECTOR), (at + SECTOR, at)):
            with self.subTest(first=hex(first)):
                plan = plans.Plan(name="beside", title="beside", table_sha256=self.device.table(),
                                  steps=[plans.Write("a", first), plans.Write("b", second),
                                         plans.Write("table", plans.TABLE_ADDRESS, whole=True)],
                                  blobs={"a": b"\x11" * SECTOR, "b": b"\x22" * SECTOR, "table": bytes(table)}).check()

                def spoil(step, first=first):
                    if isinstance(step, plans.Write) and step.address == plans.TABLE_ADDRESS:
                        self.device.flash[first] ^= 0xFF
                with self.assertRaisesRegex(helper_protocol.HelperError, "no longer reads back as planned"):
                    self.helper.run(plan, before=spoil)

    def test_it_reads_where_its_fallback_is(self):
        info = {"fallback slot": "ota_0 at 0x20000, 0x1f0000 bytes"}
        self.assertEqual(helper_protocol.fallback_address(info), 0x20000)
        self.assertIsNone(helper_protocol.fallback_address({"fallback slot": "none"}))
        self.assertEqual(helper_protocol.fallback_address(self.helper.info()), LAYOUT.ota[0])

    def test_a_write_the_helper_refuses_raises_and_is_not_tried_again(self):
        plan = plans.Plan(name="over", title="over the helper", table_sha256=LAYOUT.table_sha256,
                          steps=[plans.Write("x", LAYOUT.ota[1])], blobs={"x": b"\0" * SECTOR}).check()
        with self.assertRaisesRegex(Refused, "own image") as refused:
            self.helper.run(plan)
        self.assertEqual(self.device.writes, [])
        self.assertEqual(self.posts(), 1)
        self.assertEqual(refused.exception.written, 0)

    def test_a_refusal_before_the_body_is_read_arrives_whole(self):
        # The helper refuses before it reads the body, and ESP-IDF's server
        # reads and drops it after: a 64 KiB body must not turn the refusal
        # into a connection reset.
        with self.assertRaisesRegex(Refused, "own image"):
            self.helper.write(LAYOUT.ota[1], b"\0" * plans.WHOLE_LIMIT, LAYOUT.table_sha256)

    def test_a_refusal_part_way_says_how_much_was_written(self):
        image = b"\xe9" * 0x21000
        plan = app_plan(image)
        self.device.flash[LAYOUT.ota[0]:LAYOUT.ota[0] + 0x10000] = image[:0x10000]   # its first block there
        self.device.fail.append(("/write", helper_protocol.UNSAFE))
        with self.assertRaises(Refused) as refused:
            self.helper.run(plan)
        self.assertEqual(refused.exception.written, 16)

    def test_a_plan_for_another_table_writes_nothing(self):
        plan = plans.bootloader(b"\xe9" * 0x5000, table_sha256="0" * 64)
        with self.assertRaisesRegex(Refused, "partition table"):
            self.helper.run(plan)
        self.assertEqual(self.device.writes, [])

    def test_a_write_whose_answer_is_lost_is_not_sent_again(self):
        # Asked again, the device has it: it is not sent a second time.
        self.device.drop_next_answer = True
        self.helper.write(0x3FF000, b"\x01" * SECTOR, LAYOUT.table_sha256, whole=True)
        self.assertEqual(len(self.device.writes), 1)
        self.assertEqual(bytes(self.device.flash[0x3FF000:0x400000]), b"\x01" * SECTOR)
        self.assertEqual(self.pauses, [helper_protocol.TRY_AGAIN_AFTER])

    def test_what_is_there_already_is_not_sent(self):
        self.device.flash[0x100000:0x101000] = b"\x02" * SECTOR
        said = self.helper.write(0x100000, b"\x02" * SECTOR, LAYOUT.table_sha256)
        self.assertEqual(said, "already there\n")
        self.assertEqual(self.posts(), 0)

    def test_the_rest_of_a_last_sector_is_asked_for_cleared(self):
        # Its sector there, but not cleared past the bytes: sent.
        self.device.flash[0x100000:0x101000] = b"\x02" * SECTOR
        self.helper.write(0x100000, b"\x02" * 100, LAYOUT.table_sha256)
        self.assertEqual(bytes(self.device.flash[0x100000:0x101000]), b"\x02" * 100 + b"\xff" * (SECTOR - 100))

    def test_a_plan_carried_on_sends_only_what_is_not_there_yet(self):
        image = bytes(range(256)) * 0x300   # 3 blocks
        plan = app_plan(image)
        self.device.flash[LAYOUT.ota[0]:LAYOUT.ota[0] + 0x20000] = image[:0x20000]
        self.helper.run(plan)
        self.assertEqual([at for at, _, _ in self.device.writes], [LAYOUT.ota[0] + 0x20000, LAYOUT.otadata])

    def test_bytes_spoilt_on_the_way_are_sent_again_afresh_soon(self):
        # Seen in the fault suite: the spoilt block was sent again as it was,
        # three times, and the run stopped.
        sends = []

        def as_sent(data):
            sends.append(data)
            return b"\0" + data[1:] if len(sends) == 1 else data
        helper = Helper(self.host, timeout=10, as_sent=as_sent)
        helper.run(identity_plan())
        self.assertEqual(len(sends), 2)
        self.assertEqual(bytes(self.device.flash[0x3FF000:0x400000]), b"\x01" * SECTOR)
        self.assertEqual(self.pauses, [helper_protocol.SPOILT_AGAIN_AFTER])

    def test_bytes_spoilt_every_time_give_up_as_spoilt(self):
        helper = Helper(self.host, timeout=10, as_sent=lambda data: b"\0" + data[1:])
        with self.assertRaises(Spoilt):
            helper.write(0x100000, b"\x01" * SECTOR, LAYOUT.table_sha256)
        self.assertEqual(self.posts(), helper_protocol.TRIES)
        self.assertEqual(self.device.writes, [])

    def test_what_does_not_read_back_as_planned_fails_the_plan_worth_another_go(self):
        self.device.spoil_next = True
        with self.assertRaisesRegex(HelperError, "reads back as") as failed:
            self.helper.run(identity_plan())
        self.assertNotIsInstance(failed.exception, NoAnswer)

    def test_a_new_table_waits_for_every_step_before_it_to_read_back_again(self):
        # Seen in the emulator: Safeboot's bytes, checked as written, spoilt by
        # a boot selection written over them after; the table made the device
        # start what was no longer there.
        table = tasmota_table()
        plan = plans.Plan(name="layout", title="a layout", table_sha256=LAYOUT.table_sha256,
                          steps=[plans.Write("app", 0x100000), plans.Write("more", 0x200000),
                                 plans.Write("table", plans.TABLE_ADDRESS, whole=True)],
                          blobs={"app": b"\xe9" * 0x2000, "more": b"\1" * 0x1000, "table": table}).check()
        spoil = self.device.flash
        real = self.helper.write

        def write(at, data, table_sha256, whole=False):
            if at == 0x200000:
                spoil[0x100000] = 0   # the first step's bytes, after its check
            return real(at, data, table_sha256, whole)
        with mock.patch.object(self.helper, "write", side_effect=write), \
                self.assertRaisesRegex(helper_protocol.HelperError, "no longer reads back as planned"):
            self.helper.run(plan)
        self.assertNotEqual(bytes(self.device.flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR]), table)
        spoil[0x100000] = 0xE9
        self.helper.run(plan)   # all of it right again: the table goes on
        self.assertEqual(bytes(self.device.flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR]), table)

    def test_the_write_that_commits_a_plan_is_the_plans_own(self):
        # A Beken plan's is the download slot's header, not a table: every step
        # before it hashed again, and a table write is then nothing special.
        plan = plans.Plan(name="slot", title="a slot", table_sha256=LAYOUT.table_sha256,
                          steps=[plans.Write("body", 0x101000), plans.Write("more", 0x200000),
                                 plans.Write("head", 0x100000)],
                          blobs={"body": b"\1" * 0x1000, "more": b"\2" * 0x1000, "head": b"\3" * 0x1000},
                          commits_at=0x100000).check()
        real = self.helper.write

        def write(at, data, table_sha256, whole=False):
            if at == 0x200000:
                self.device.flash[0x101000] = 0   # the first step's bytes, after its check
            return real(at, data, table_sha256, whole)
        with mock.patch.object(self.helper, "write", side_effect=write), \
                self.assertRaisesRegex(HelperError, "no longer reads back as planned, so 0x100000 is not written"):
            self.helper.run(plan)
        self.assertEqual(set(self.device.flash[0x100000:0x101000]), {0xFF})

    def test_a_helper_is_written_no_more_at_once_than_it_says(self):
        self.device.limit = 0x8000
        image = b"\xe9" * 0x1C000
        self.helper.run(app_plan(image))
        self.assertTrue(self.device.writes)
        self.assertLessEqual(max(length for _, length, _ in self.device.writes), 0x8000)
        self.assertEqual(bytes(self.device.flash[LAYOUT.ota[0]:LAYOUT.ota[0] + len(image)]), image)
        with self.assertRaisesRegex(ValueError, "a write is 1 to 32768 bytes"):
            Helper(self.host).write(0x100000, b"\0" * 0x8001, LAYOUT.table_sha256)

    def test_a_helper_that_writes_a_sector_at_once_is_written_a_sector_at_a_time(self):
        # The smallest a platform may say (helper_core.h's WRITE_LIMIT): an
        # app, and a whole write of one sector, as the identity and the run's
        # record are written.
        self.device.limit = SECTOR
        image = b"\xe9" * 0x5000
        first, last, blobs = plans.app_steps("app", image, LAYOUT.ota[0])
        self.helper.run(plans.Plan(name="app", title="an app", table_sha256=LAYOUT.table_sha256,
                                   steps=[*first, *last], blobs=blobs).check())
        self.helper.run(identity_plan())
        self.assertLessEqual(max(length for _, length, _ in self.device.writes), SECTOR)
        self.assertEqual(bytes(self.device.flash[LAYOUT.ota[0]:LAYOUT.ota[0] + len(image)]), image)
        self.assertEqual(bytes(self.device.flash[0x3FF000:0x400000]), b"\x01" * SECTOR)

    def test_a_whole_write_larger_than_the_helper_takes_writes_nothing(self):
        self.device.limit = 0x800
        with self.assertRaisesRegex(Refused, "is written whole, and is more than the 2048 bytes") as refused:
            self.helper.run(identity_plan())
        self.assertEqual((self.device.writes, refused.exception.written), ([], 0))

    def test_what_info_says_of_writes_and_the_record(self):
        self.assertEqual(helper_protocol.write_limit({"write limit": "32768"}), 0x8000)
        for said in ({}, {"write limit": "0"}, {"write limit": "x"}, {"write limit": "1048576"}):
            with self.subTest(said=said):
                self.assertEqual(helper_protocol.write_limit(said), plans.WHOLE_LIMIT)
        self.assertEqual(helper_protocol.record_place({"run record": "0x2b2000"}), 0x2B2000)
        for said in ({}, {"run record": "none"}):
            with self.subTest(said=said):
                self.assertIsNone(helper_protocol.record_place(said))
        info = self.helper.info()
        self.assertEqual((helper_protocol.write_limit(info), helper_protocol.record_place(info)),
                         (plans.WHOLE_LIMIT, self.device.own[1] + 2 * SECTOR))

    def test_with_no_new_table_each_step_is_hashed_once_after_it(self):
        plan = plans.Plan(name="writes", title="writes", table_sha256=LAYOUT.table_sha256,
                          steps=[plans.Write("a", 0x100000), plans.Write("b", 0x200000), plans.Write("c", 0x300000)],
                          blobs={"a": b"\1" * 0x1000, "b": b"\2" * 0x1000, "c": b"\3" * 0x1000}).check()
        self.helper.run(plan)
        # Each block asked about before it is sent, and each step after.
        self.assertEqual(sum(1 for request in self.device.requests if request == ("GET", "/flash-sha256")), 6)

    def test_every_plan_carried_on_from_any_step_finishes_alike(self):
        # Seen in the fault suite (S1tb@50:crash-1): S1 run again once its new
        # table was written had its erase refused, planned for the old table,
        # every run after. Each plan the helper carries out, cut after any of
        # its steps, then carried on whole from the start.
        from tests.autoflash.test_plans import stock_flash, tasmota_table
        cases = [
            plans.bootloader(b"\xe9" * 0x5000),
            plans.esphome_beside_helper(b"\xe9" * 0x12000, LAYOUT, 1, b"\x02" * SECTOR),
            plans.tasmota_beside_helper(bytes([0xE9]) + b"\1" * 0xC7FFF, b"\x5a" * plans.TASMOTA_NVS_SIZE,
                                        tasmota_table(), LAYOUT, b"\x02" * SECTOR),
        ]
        backup = stock_flash(stock_slot=0)[0]
        with mock.patch.object(plans, "app_length", return_value=0x3000):
            cases += plans.back_to_sonoff(backup, 1, LAYOUT)
        for plan in cases:
            for cut in range(len(plan.steps) + 1):
                with self.subTest(plan=plan.name, cut=cut):
                    device = StandIn()
                    server, host = serve(device)
                    try:
                        helper = Helper(host, timeout=10)
                        part = dataclasses.replace(plan, steps=plan.steps[:cut])
                        if cut:
                            helper.run(part)
                        helper.run(plan)
                        whole = StandIn()
                        whole_server, whole_host = serve(whole)
                        try:
                            Helper(whole_host, timeout=10).run(plan)
                        finally:
                            whole_server.shutdown()
                            whole_server.server_close()
                        self.assertEqual(device.flash, whole.flash)
                    finally:
                        server.shutdown()
                        server.server_close()

    def test_a_table_write_names_the_new_table_after_it(self):
        table = bytearray(self.device.flash[plans.TABLE_ADDRESS:TABLE_END])
        table[-1] = 0x00
        plan = plans.Plan(name="table", title="a table", table_sha256=LAYOUT.table_sha256,
                          steps=[plans.Write("table", plans.TABLE_ADDRESS, whole=True),
                                 plans.Erase(0x100000, SECTOR)],
                          blobs={"table": bytes(table)}, new_table_at=plans.TABLE_ADDRESS).check()
        self.helper.run(plan)   # the erase after names the table just written, and is taken
        self.assertEqual(self.device.table(), hashlib.sha256(table).hexdigest())

    def test_a_new_table_at_address_0_is_one(self):
        # A chip whose table is its flash's first sector: None alone says no
        # table is written, never 0.
        data = bytes(range(256)) * (SECTOR // 256)
        plan = plans.Plan(name="first", title="a first sector", table_sha256=LAYOUT.table_sha256,
                          steps=[plans.Write("data", 0, whole=True), plans.Erase(0x100000, SECTOR)],
                          blobs={"data": data}, commits_at=0x100000, new_table_at=0).check()
        named = []
        with mock.patch.object(self.helper, "write", return_value="written\n"), \
                mock.patch.object(self.helper, "sha256", side_effect=lambda at, length: (
                    plans.sha256(data) if at == 0 else plans.erased_sha256(length))), \
                mock.patch.object(self.helper, "erase",
                                  side_effect=lambda at, length, table: named.append(table) or "erased\n"):
            self.helper.run(plan)
        self.assertEqual(named, [plans.sha256(data)])

    def test_a_write_at_the_tables_place_names_no_new_table_unless_its_plan_says_so(self):
        # A Beken plan, or any that does not change the table, writes where
        # Espressif's lies as it writes anywhere else.
        data = bytes(range(256)) * (SECTOR // 256)
        plan = plans.Plan(name="slot", title="a slot", table_sha256=LAYOUT.table_sha256,
                          steps=[plans.Write("data", plans.TABLE_ADDRESS, whole=True), plans.Erase(0x100000, SECTOR)],
                          blobs={"data": data}, commits_at=0x100000).check()
        named = []
        real = self.helper.erase

        def erase(at, length, table_sha256):
            named.append(table_sha256)
            return real(at, length, table_sha256)
        with mock.patch.object(self.helper, "erase", side_effect=erase):
            self.helper.run(plan)
        self.assertEqual(named, [LAYOUT.table_sha256])

    def test_a_write_is_one_to_the_limit_bytes(self):
        for data in (b"", b"\0" * (plans.WHOLE_LIMIT + 1)):
            with self.assertRaisesRegex(ValueError, f"a write is 1 to {plans.WHOLE_LIMIT} bytes"):
                self.helper.write(0x100000, data, LAYOUT.table_sha256)
        self.helper.write(0x100000, b"\0" * plans.WHOLE_LIMIT, LAYOUT.table_sha256)

    def test_a_helper_not_answering_is_said(self):
        port = closed_port()
        with self.assertRaisesRegex(NoAnswer, f"the helper at 127.0.0.1:{port} did not answer: URLError: "):
            Helper(f"127.0.0.1:{port}", timeout=1).sha256(0, SECTOR)

    def test_a_proxy_set_on_this_computer_is_not_used(self):
        import os
        with mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:9", "no_proxy": ""}):
            self.assertTrue(self.helper.writes())

    def test_each_request_waits_as_long_as_the_helper_is_given(self):
        with mock.patch.object(helper_protocol._OPENER, "open", side_effect=TimeoutError("slow")) as opened, \
                self.assertRaises(NoAnswer):
            Helper(self.host, timeout=7).info()
        self.assertEqual({call.kwargs["timeout"] for call in opened.call_args_list}, {7})

    def test_what_the_helper_says_is_text_whatever_its_bytes(self):
        with mock.patch.object(self.helper, "_request", return_value=b"restarting \xff\n") as asked:
            self.assertEqual(self.helper.restart(), "restarting \ufffd\n")
        asked.assert_called_once_with("/restart", b"", 1)


class BootTests(StandInTestCase):
    """Which start the helper is on (/info's boot id and uptime), by which its
    restart is told as Tasmota's is (restart.until_restarted)."""

    def test_it_says_its_boot_and_uptime(self):
        self.assertEqual(self.helper.boot(timeout=2.0), ("0a1b2c3d4e5f6071", 42))
        self.assertTrue(self.helper.reachable())

    def test_a_helper_before_its_boot_id_says_neither(self):
        # As 4.4.7, a released bridge a run can find on a device part way.
        self.assertEqual(helper_protocol.boot_of(helper_protocol.parse_info("bridge 4.4.7\nchip: esp32\n")),
                         (None, None))

    def test_an_uptime_not_in_whole_seconds_is_none(self):
        for uptime in ("x", "-5", "12.5", "3s", ""):
            with self.subTest(uptime=uptime):
                self.assertEqual(helper_protocol.boot_of({"name": "bridge 5.0.0", "boot id": "ab", "uptime": uptime}),
                                 ("ab", None))

    def test_what_answers_as_no_helper_is_not_the_helper(self):
        # A refusal (a 4xx) or /info lines naming no version: no helper's, but
        # only restart.Installer says whether another firmware started there,
        # as another device given the address answers so too.
        for status in (404, helper_protocol.MALFORMED):
            with self.subTest(status=status):
                self.device.fail.append(("/info", status))
                with self.assertRaisesRegex(helper_protocol.NotHelper, "refused /info"):
                    self.helper.boot()
        with mock.patch.object(self.helper, "_request", return_value=b"<!DOCTYPE html>\n<html>"), \
                self.assertRaisesRegex(helper_protocol.NotHelper, "as no helper does"):
            self.helper.boot()
        self.device.fail.append(("/info", 404))
        self.assertFalse(self.helper.reachable(), "no helper answered")

    def test_the_helpers_own_failure_is_an_answer(self):
        # It answered, failing: there, as the restart's looks take it.
        self.device.fail.append(("/info", helper_protocol.FAILED))
        self.assertTrue(self.helper.reachable())
        self.assertEqual(self.device.fail, [])

    def test_one_look_each_never_sent_again(self):
        # The wait for its restart looks again on its own terms.
        self.device.fail.append(("/info", 500))
        with self.assertRaises(DeviceError):
            self.helper.boot()
        self.assertTrue(self.device.fail == [] and self.pauses == [])
        self.device.fail.append(("/info", 0))
        with self.assertRaises(helper_protocol.NoAnswer):
            self.helper.boot()
        self.assertFalse(Helper(f"127.0.0.1:{closed_port()}").reachable(timeout=2.0))
        self.assertEqual(self.pauses, [])


class AnswersTests(StandInTestCase):
    """What each answer of the helper's is taken as: its status alone."""

    def test_each_refusal_is_refused_and_not_sent_again(self):
        self.device.flash[0x100000] = 0   # not clear: an erase is sent
        for status in (*helper_protocol.REFUSALS, 404):
            with self.subTest(status=status):
                self.device.fail.append(("/erase", status))
                before = self.posts("/erase")
                with self.assertRaises(Refused):
                    self.helper.erase(0x100000, SECTOR, LAYOUT.table_sha256)
                self.assertEqual(self.posts("/erase"), before + 1)
        self.assertEqual(self.pauses, [])

    def test_the_devices_own_failure_and_a_body_cut_off_are_tried_again(self):
        for status, kind in ((helper_protocol.FAILED, HelperError), (helper_protocol.UNAVAILABLE, HelperError),
                             (helper_protocol.CUT_OFF, NoAnswer), (0, NoAnswer), (-1, NoAnswer)):
            with self.subTest(status=status):
                self.device.fail.append(("/flash-sha256", status))
                self.assertEqual(self.helper.sha256(plans.TABLE_ADDRESS, SECTOR), LAYOUT.table_sha256)
                self.device.fail.extend([("/flash-sha256", status)] * helper_protocol.TRIES)
                before = len(self.device.requests)
                with self.assertRaises(kind) as given_up:
                    self.helper.sha256(plans.TABLE_ADDRESS, SECTOR)
                self.assertEqual(len(self.device.requests) - before, helper_protocol.TRIES)
                self.assertEqual(kind is NoAnswer, isinstance(given_up.exception, NoAnswer))
                self.device.fail.clear()
        self.assertEqual(set(self.pauses), {helper_protocol.TRY_AGAIN_AFTER})

    def test_a_reply_cut_short_is_no_answer(self):
        # Seen on a real device: http.client.IncompleteRead, no OSError, went
        # past the client's own tries.
        self.device.fail.extend([("/flash", -1)] * helper_protocol.TRIES)
        with self.assertRaisesRegex(NoAnswer, "IncompleteRead"):
            self.helper.read(0, SECTOR)

    def test_a_short_read_is_no_answer(self):
        with mock.patch.object(self.helper, "_request", return_value=b"x"), \
                self.assertRaisesRegex(NoAnswer, "1 bytes came of 4096"):
            self.helper.read(0, SECTOR)

    def test_a_refusal_whose_words_are_cut_off_is_still_a_refusal(self):
        class CutShort(io.RawIOBase):
            def readable(self):
                return True

            def readinto(self, buffer):
                raise http.client.IncompleteRead(b"")
        refusal = urllib.error.HTTPError("http://x/erase", helper_protocol.UNSAFE, "Conflict", {}, CutShort())
        with mock.patch.object(helper_protocol._OPENER, "open", side_effect=refusal), \
                self.assertRaisesRegex(Refused, "HTTP 409"):
            self.helper.erase(0x100000, SECTOR, LAYOUT.table_sha256)

    def test_a_refusals_words_are_text_whatever_their_bytes(self):
        refusal = urllib.error.HTTPError("http://x/erase", helper_protocol.UNSAFE, "Conflict", {},
                                         io.BytesIO(b"no \xff\n"))
        with mock.patch.object(helper_protocol._OPENER, "open", side_effect=refusal), \
                self.assertRaisesRegex(Refused, "^no \ufffd$"):
            self.helper.erase(0x100000, SECTOR, LAYOUT.table_sha256)

    def test_a_restart_is_asked_once(self):
        # An answer lost may be the helper restarting already.
        self.device.fail.append(("/restart", 0))
        with self.assertRaises(NoAnswer):
            self.helper.restart()
        self.assertEqual(self.posts("/restart"), 1)
        self.device.restart_answer = helper_protocol.UNAVAILABLE
        with self.assertRaises(HelperError):
            self.helper.restart()
        self.assertEqual(self.posts("/restart"), 2)

    def test_a_restart_into_a_link_names_its_address_and_is_asked_once(self):
        with mock.patch.object(self.helper, "_request", return_value=b"Restarting\n") as asked:
            self.helper.restart_into_link(0x210000)
        asked.assert_called_once_with("/restart?into=0x210000", b"", 1)
        self.device.fail.append(("/restart", 0))
        with self.assertRaises(NoAnswer):
            self.helper.restart_into_link(0x210000)
        self.assertEqual(self.posts("/restart"), 1)

    def test_any_status_is_one_kind_or_another(self):
        self.assertIsInstance(helper_protocol.classified(418, "x"), Refused)
        self.assertIsInstance(helper_protocol.classified(499, "x"), Refused)
        self.assertNotIsInstance(helper_protocol.classified(500, "x"), (Refused, NoAnswer, Spoilt))
        self.assertNotIsInstance(helper_protocol.classified(399, "x"), (Refused, NoAnswer, Spoilt))
        self.assertIsInstance(helper_protocol.classified(helper_protocol.SPOILT, "x"), Spoilt)
        self.assertIsInstance(helper_protocol.classified(helper_protocol.CUT_OFF, "x"), NoAnswer)
        for status in (409, helper_protocol.SPOILT, helper_protocol.CUT_OFF, 500):
            self.assertEqual(str(helper_protocol.classified(status, "said")), "said")


class GivenWifiTests(StandInTestCase):
    """Wi-Fi details for the helper to join (POST /wifi), and what came of
    them (/status)."""

    def test_the_details_go_form_encoded_as_its_page_sends_them_once(self):
        self.assertIn("Trying", self.helper.give_wifi("Home 2G & co", "a pass=word"))
        self.assertEqual(urllib.parse.parse_qs(self.device.wifi[0].decode()),
                         {"ssid": ["Home 2G & co"], "password": ["a pass=word"]})
        self.device.fail.append(("/wifi", 0))   # an answer lost: its network may be going already
        with self.assertRaises(helper_protocol.NoAnswer):
            self.helper.give_wifi("Home-2G", "a password")
        self.assertEqual(self.posts("/wifi"), 2)   # not sent again by itself

    def test_an_open_network_goes_with_no_password(self):
        self.helper.give_wifi("Home-2G", "")
        self.assertEqual(urllib.parse.parse_qs(self.device.wifi[0].decode(), keep_blank_values=True),
                         {"ssid": ["Home-2G"], "password": [""]})

    def test_details_no_network_can_have_are_refused(self):
        with self.assertRaises(helper_protocol.Refused):
            self.helper.give_wifi("x" * 33, "a password")

    def test_what_came_of_them_is_read_from_its_status(self):
        self.assertIsNone(self.helper.given())
        for line, said in (("wifi given: trying\n", helper_protocol.GIVEN_TRYING),
                           ("wifi given: joined\n", helper_protocol.GIVEN_JOINED),
                           ("wifi given: not joined: no network of that name\n",
                            "not joined: no network of that name")):
            self.device.given = line
            self.assertEqual(self.helper.given(), said)

    def test_what_the_network_asks_is_read_from_its_status_and_never_taken_for_what_came_of_them(self):
        self.assertEqual(self.helper.securities(), (None, None))
        for home, given, found, said in (
                ("home network: joined 192.0.2.50 (wpa3-only)\n", "wifi given: joined (wpa3-only)\n",
                 ("wpa3-only", None), helper_protocol.GIVEN_JOINED),
                ("home network: not joined\n", "wifi given: not joined: refused, the password may be wrong (wpa2)\n",
                 (None, "wpa2"), "not joined: refused, the password may be wrong"),
                ("home network: joined 192.0.2.50 (wpa2/wpa3)\n", "wifi given: trying\n",
                 ("wpa2/wpa3", None), helper_protocol.GIVEN_TRYING),
                ("home network: not joined\n", f"wifi given: {helper_protocol.GIVEN_WPA3_ONLY} (wpa3-only)\n",
                 (None, "wpa3-only"), helper_protocol.GIVEN_WPA3_ONLY),
                ("home network: joined 192.0.2.50 (wpa2-pmf)\n", "wifi given: joined (wpa2-pmf)\n",
                 ("wpa2-pmf", None), helper_protocol.GIVEN_JOINED),
                ("home network: not joined\n", f"wifi given: {helper_protocol.GIVEN_PMF_REQUIRED} (wpa2-pmf)\n",
                 (None, "wpa2-pmf"), helper_protocol.GIVEN_PMF_REQUIRED),
                # Joined, a network given before and not joined is none of the run's.
                ("home network: joined 192.0.2.50 (wpa2)\n", "wifi given: not joined: refused, the password may "
                 "be wrong (wpa3-only)\n", ("wpa2", None), "not joined: refused, the password may be wrong"),
                ("home network: joined 192.0.2.50\n", "wifi given: not joined: no network of that name (wpa3-only)\n",
                 (None, None), "not joined: no network of that name"),
                # Brackets of another kind are words, not a security.
                ("home network: joined 192.0.2.50\n", "wifi given: not joined (later)\n",
                 (None, None), "not joined (later)")):
            with self.subTest(given=given):
                self.device.home, self.device.given = home, given
                self.assertEqual(self.helper.securities(), found)
                self.assertEqual(self.helper.given(), said)


class SharedWithTheHelperTests(unittest.TestCase):
    """The values the helper's C and this computer's side must agree on, each
    written once on either side."""

    source = "\n".join(path.read_text(encoding="utf-8") for path in HELPER_C)

    def define(self, name: str) -> str:
        found = re.search(rf"^#define {name} (.+)$", self.source, re.MULTILINE)
        self.assertIsNotNone(found, name)
        return found.group(1).strip()

    def test_sizes_and_places(self):
        # A platform may write less at once (helper_core.h), never less than a
        # sector nor more than this computer sends at once.
        self.assertTrue(plans.SECTOR <= int(self.define("WRITE_LIMIT"), 0) <= plans.WHOLE_LIMIT)
        self.assertEqual(int(self.define("SECTOR"), 0), plans.SECTOR)
        self.assertEqual(self.define("TABLE_AT"), "CONFIG_PARTITION_TABLE_OFFSET")
        self.assertEqual(self.define("BOOTLOADER_AT"), "CONFIG_BOOTLOADER_OFFSET_IN_FLASH")
        sdkconfig = (BRIDGE / "espidf/sdkconfig.defaults").read_text(encoding="utf-8")
        # ESP-IDF's defaults, then: the table at 0x8000, as plans.TABLE_ADDRESS,
        # and each chip's bootloader where chips.Chip.bootloader_at says
        # (helper_check.py asks each build's /info).
        self.assertNotIn("CONFIG_PARTITION_TABLE_OFFSET", sdkconfig)
        self.assertNotIn("CONFIG_BOOTLOADER_OFFSET_IN_FLASH", sdkconfig)
        self.assertEqual(plans.TABLE_ADDRESS, 0x8000)

    def test_the_wifi_sector(self):
        self.assertEqual(self.define("WIFI_MAGIC"), f'"{helper_protocol.WIFI_MAGIC.decode()}"')
        self.assertEqual([int(self.define(f"WIFI_{name}_AT")) for name in ("SSID", "PASSWORD", "DIGEST")],
                         [helper_protocol.WIFI_SSID_AT, helper_protocol.WIFI_PASSWORD_AT, helper_protocol.WIFI_DIGEST_AT])
        # The station's fields (esp_wifi_types.h): 32 bytes of name, 64 of password.
        self.assertEqual((helper_protocol.WIFI_SSID_MOST, helper_protocol.WIFI_PASSWORD_MOST), (32, 64))
        sector = helper_protocol.wifi_sector("Home-2G", "pw")
        self.assertEqual(len(sector), plans.SECTOR)
        body = sector[:helper_protocol.WIFI_DIGEST_AT]
        self.assertEqual((body[8], body[9], body[10:17], body[42:44]), (7, 2, b"Home-2G", b"pw"))
        self.assertEqual(sector[helper_protocol.WIFI_DIGEST_AT:helper_protocol.WIFI_DIGEST_AT + 32],
                         hashlib.sha256(body).digest())
        self.assertEqual(set(sector[helper_protocol.WIFI_DIGEST_AT + 32:]), {0xFF})
        for ssid, password in (("", "pw"), ("x" * 33, "pw"), ("Home", "p" * 65)):
            with self.assertRaises(ValueError):
                helper_protocol.wifi_sector(ssid, password)
        # Sent trailing the image, it lands in the first sector past it.
        sent = helper_protocol.with_wifi(b"\xe9" * 0x1801, "Home-2G", "pw")
        self.assertEqual(sent[0x2000:], sector)
        # Nothing of the Wi-Fi is written into the helper's image any more.
        self.assertNotIn("IMPRINT", self.source)

    def test_what_info_says_of_writes_and_the_record_on_every_chip(self):
        # The core's lines (info_handler), and the ESP-IDF layer's record past
        # the image, as routes/espressif/helper.py places it.
        from tools.autoflash import run_record
        from tools.autoflash.routes.espressif import helper

        def sectors(name):
            found = re.fullmatch(r"\((\d+) \* SECTOR\)", self.define(name))
            self.assertIsNotNone(found, name)
            return int(found.group(1)) * plans.SECTOR

        self.assertEqual(sectors("RUN_RECORD_SIZE"), run_record.SIZE)
        self.assertEqual(sectors("RECORD_PAST_IMAGE"), helper.RECORD_PAST_IMAGE)
        self.assertIn(f'"{helper_protocol.WRITE_LIMIT_LINE}: %d\\n", WRITE_LIMIT', self.source)
        self.assertIn(f'"{helper_protocol.RECORD_LINE}: 0x%lx\\n"', self.source)
        self.assertIn(f'"{helper_protocol.RECORD_LINE}: none\\n"', self.source)
        self.assertIn(f'"{helper_protocol.BOOT_LINE}: %s\\n{helper_protocol.UPTIME_LINE}: %lu\\n", boot_id()',
                      self.source)

    def test_a_table_read_elsewhere_is_where_the_helper_looks_for_one(self):
        # LATER_TABLE_OFFSET: where a device's firmware reads its table other
        # than at 0x8000 (Layout.sonoff_table_at), which the helper takes then.
        elsewhere = {layout.sonoff_table_at for layout in layouts.ALL} - {plans.TABLE_ADDRESS}
        self.assertEqual(elsewhere, {int(self.define("LATER_TABLE_OFFSET"), 0)})

    def test_the_answers(self):
        statuses = {name: int(value.strip('"').split()[0])
                    for name, value in re.findall(r'^#define STATUS_(\w+) ("\d{3} [^"]+")$', self.source, re.MULTILINE)}
        self.assertEqual(statuses, {"MALFORMED": helper_protocol.MALFORMED, "UNSAFE": helper_protocol.UNSAFE,
                                    "OUTSIDE": helper_protocol.OUTSIDE, "CUT_OFF": helper_protocol.CUT_OFF,
                                    "SPOILT": helper_protocol.SPOILT, "FAILED": helper_protocol.FAILED,
                                    "UNAVAILABLE": helper_protocol.UNAVAILABLE, "TRYING": helper_protocol.TRYING})
        self.assertEqual(set(helper_protocol.REFUSALS), {400, 409, 416})

    def test_the_helpers_own_endpoints_answer_by_the_names_alone(self):
        for name in ("read_range", "flash_sha256_handler", "write_handler", "erase_handler", "restart_handler",
                     "wifi_handler", "update_handler", "upload"):
            with self.subTest(name=name):
                body = re.search(rf"^static \w+ \*?{name}\(.*?^}}$", self.source, re.MULTILINE | re.DOTALL)
                self.assertIsNotNone(body, name)
                self.assertNotRegex(body.group(0), r'"\d{3} ', name)


    def test_details_that_joined_are_kept_while_the_computer_looks_for_the_helper(self):
        # Taken back only once the computer has stopped looking for it there.
        from tools.autoflash.routes.espressif import installer
        self.assertGreater(int(self.define("GIVEN_UNHEARD_MS")) / 1000, installer.GIVEN_WAIT)

    def test_a_leave_of_its_own_says_nothing_of_a_try(self):
        # Stopping Wi-Fi to change networks, its event late, is no reason a try did not join.
        handler = re.search(r"^static void on_wifi_event\(.*?^}$", self.source, re.MULTILINE | re.DOTALL).group(0)
        self.assertRegex(handler, r"if \(reason != WIFI_REASON_ASSOC_LEAVE\) \{\s+s_sta_reason = reason;")

    def test_what_details_given_came_to(self):
        # given_text's words, after the status line's own, are what the computer reads.
        body = re.search(r"^static const char \*given_text\(void\)\n\{(.*?)^\}$", self.source,
                         re.MULTILINE | re.DOTALL).group(1)
        said = re.findall(r'return "([^"]+)";', body)
        self.assertEqual(said[:2], [helper_protocol.GIVEN_TRYING, helper_protocol.GIVEN_JOINED])
        self.assertTrue(all(word.startswith(helper_protocol.GIVEN_NOT_JOINED) for word in said[2:]), said)
        self.assertIn(helper_protocol.GIVEN_WPA3_ONLY, said)
        self.assertIn(helper_protocol.GIVEN_PMF_REQUIRED, said)
        self.assertIn(f'"{helper_protocol.GIVEN}%s%s%s%s\\n", given,', self.source)
        self.assertIn('{"/wifi", true, wifi_handler}', self.source)   # POST

    def test_what_a_network_asks(self):
        # security_text's words, in brackets after the lines they follow.
        body = re.search(r"^const char \*core_security_text\(wifi_security_t security\)\n\{(.*?)^\}$", self.source,
                         re.MULTILINE | re.DOTALL).group(1)
        self.assertEqual(tuple(re.findall(r'return "([^"]+)";', body)), helper_protocol.SECURITIES)
        self.assertIn(helper_protocol.WPA3_ONLY, helper_protocol.SECURITIES)
        self.assertIn(helper_protocol.WPA2_PMF, helper_protocol.SECURITIES)
        # SECURITIES is least first, as security_rank ranks the kinds: the
        # kinds in the order core_security_text names them, ranked 1 up.
        named = re.findall(r"case (SECURITY_\w+): return", body)
        ranks = re.search(r"^static int security_rank\(wifi_security_t security\)\n\{(.*?)^\}$", self.source,
                          re.MULTILINE | re.DOTALL).group(1)
        self.assertEqual(re.findall(r"case (SECURITY_\w+): return (\d+);", ranks),
                         [(kind, str(rank)) for rank, kind in enumerate(named, 1)])
        self.assertIn(f'"\\n{helper_protocol.HOME}joined %d.%d.%d.%d%s%s%s\\n"', self.source)
        self.assertIn('{"/wifi", true, wifi_handler}', self.source)   # POST


if __name__ == "__main__":
    unittest.main()

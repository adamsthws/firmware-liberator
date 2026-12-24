import hashlib
import struct
import unittest
import zlib
from unittest import mock

from tests.autoflash.test_records import efuse_with_mac
from tools.espressif import app_desc, dump_stock_flash

FLASH_SIZE = 0x400000
# The stock S60 layout (archive/docs/reference/s60-actual-partition-map.md).
LAYOUT = [
    ("nvs", 1, 0x02, 0x009000, 0x010000),
    ("reserve", 1, 0x02, 0x019000, 0x004000),
    ("otadata", 1, 0x00, 0x01D000, 0x002000),
    ("phy_init", 1, 0x01, 0x01F000, 0x001000),
    ("ota_0", 0, 0x10, 0x020000, 0x1F0000),
    ("ota_1", 0, 0x11, 0x210000, 0x1F0000),
]


def esp_image(version: str = "", project: str = "", chip_id: int = 5) -> bytes:
    """A minimal valid image, the ESP32-C3's unless another chip is named, with
    an app description if named."""
    data = bytearray(256)
    if version:
        struct.pack_into("<I", data, 0, app_desc.MAGIC)
        data[16 : 16 + len(version)] = version.encode()
        data[48 : 48 + len(project)] = project.encode()
        data[96:107] = b"Jan  1 2025"
    header = bytearray(24)
    header[0], header[1] = 0xE9, 1
    struct.pack_into("<H", header, 12, chip_id)
    header[23] = 1  # SHA-256 appended
    body = bytes(header) + struct.pack("<II", 0x3C000020, len(data)) + bytes(data)
    checksum = 0xEF
    for value in data:
        checksum ^= value
    padded = body + bytes(((len(body) // 16) + 1) * 16 - 1 - len(body)) + bytes([checksum])
    return padded + hashlib.sha256(padded).digest()


def otadata_record(seq: int, state: int = 0xFFFFFFFF) -> bytes:
    crc = zlib.crc32(struct.pack("<I", seq), 0xFFFFFFFF)
    return struct.pack("<I", seq) + b"\xff" * 20 + struct.pack("<II", state, crc)


def flash(*, seqs=(5, 6), states=(0xFFFFFFFF, 0xFFFFFFFF), table_md5=True) -> bytearray:
    image = bytearray(b"\xff" * FLASH_SIZE)
    boot = esp_image()
    image[: len(boot)] = boot
    table = b"".join(
        struct.pack("<HBBII16sI", 0x50AA, ptype, subtype, offset, size, label.encode(), 0)
        for label, ptype, subtype, offset, size in LAYOUT
    )
    digest = hashlib.md5(table).digest() if table_md5 else bytes(16)
    table += struct.pack("<H", 0xEBEB) + b"\xff" * 14 + digest
    image[0x8000 : 0x8000 + len(table)] = table
    for base, seq, state in zip((0x1D000, 0x1E000), seqs, states):
        if seq is not None:
            image[base : base + 32] = otadata_record(seq, state)
    for offset, version in ((0x20000, "1.2.0"), (0x210000, "1.1.1")):
        app = esp_image(version, "esp32_fw")
        image[offset : offset + len(app)] = app
    return image


class DumpStockFlashTests(unittest.TestCase):
    def test_reports_both_stock_versions_and_the_booted_slot(self):
        report = dump_stock_flash.check(bytes(flash()))
        self.assertTrue(report["partition_table_md5_valid"])
        self.assertTrue(report["bootloader"]["checksum_valid"])
        slots = {p["label"]: p for p in report["partitions"]}
        self.assertEqual(slots["ota_0"]["app"]["version"], "1.2.0")
        self.assertEqual(slots["ota_1"]["app"]["version"], "1.1.1")
        self.assertTrue(slots["ota_0"]["image_valid"])
        # Sequence 6 is the newer record: (6 - 1) % 2 selects ota_1.
        self.assertEqual(report["otadata_selects"], "ota_1")

    def test_an_esp32s_bootloader_is_checked_at_0x1000_where_its_rom_reads_it(self):
        image = flash()
        boot = esp_image(chip_id=0)   # the ESP32's
        image[:0x8000] = b"\xff" * 0x8000
        image[0x1000 : 0x1000 + len(boot)] = boot
        report = dump_stock_flash.check(bytes(image))
        self.assertEqual(report["bootloader"], {"checksum_valid": True, "sha256_valid": True})

    def test_a_table_built_to_be_at_0xc000_is_checked_there(self):
        # The BASICR4's firmware and bootloader read it there; 0x8000 is blank.
        image = flash()
        image[0xC000:0xD000], image[0x8000:0x9000] = image[0x8000:0x9000], b"\xff" * 0x1000
        report = dump_stock_flash.check(bytes(image))
        self.assertEqual(report["partition_table_at"], "0xc000")
        self.assertTrue(report["partition_table_md5_valid"])
        self.assertEqual(report["otadata_selects"], "ota_1")
        self.assertIn("partition table at 0xc000, MD5: valid", dump_stock_flash.summary(report))

    def test_a_damaged_partition_table_is_reported(self):
        report = dump_stock_flash.check(bytes(flash(table_md5=False)))
        self.assertFalse(report["partition_table_md5_valid"])

    def test_an_erased_slot_is_not_a_valid_image(self):
        image = flash()
        image[0x210000:0x400000] = b"\xff" * 0x1F0000
        slots = {p["label"]: p for p in dump_stock_flash.check(bytes(image))["partitions"]}
        self.assertFalse(slots["ota_1"]["image_valid"])
        self.assertTrue(slots["ota_0"]["image_valid"])

    def test_otadata_ignores_bad_crc_and_rejected_states(self):
        image = flash(seqs=(7, 8), states=(0xFFFFFFFF, 3))  # 8 is ESP_OTA_IMG_INVALID
        self.assertEqual(dump_stock_flash.check(bytes(image))["otadata_selects"], "ota_0")
        image[0x1D000 + 28] ^= 0xFF  # break record 7's CRC too
        self.assertIsNone(dump_stock_flash.check(bytes(image))["otadata_selects"])

    def test_one_record_is_enough(self):
        self.assertEqual(dump_stock_flash.check(bytes(flash(seqs=(1, None))))["otadata_selects"], "ota_0")

    def test_real_otadata_crc(self):
        # A record read from a device: sequence 20 with its stored CRC.
        record = struct.pack("<I", 20) + b"\xff" * 24 + struct.pack("<I", 0x20843F37)
        self.assertEqual(dump_stock_flash.selected_ota_slot(record + b"\xff" * 0x1FE0, 2), 1)


class ReadInfoTests(unittest.TestCase):
    """A bridge with no /info must never stop a run: only the log loses it."""

    def answers(self, effect):
        from unittest import mock
        with mock.patch.object(dump_stock_flash, "fetch", side_effect=effect):
            return dump_stock_flash.read_info("192.0.2.51")

    def test_a_bridge_with_it(self):
        body = b"bridge 4.4.5\nchip: esp32\n"
        self.assertEqual(self.answers([(body, {})]), body)

    def test_anything_else_is_nothing(self):
        import http.client
        import urllib.error
        for effect in (urllib.error.HTTPError("http://192.0.2.51/info", 404, "Not Found", {}, None),
                       urllib.error.URLError("no route"), TimeoutError(), ConnectionResetError(),
                       http.client.BadStatusLine("x"), http.client.IncompleteRead(b""),
                       [(b"<html>a device's page</html>", {})]):
            self.assertIsNone(self.answers(effect), effect)


class Bridge:
    """A bridge on this computer: GET /flash streams `image` in chunks, as the
    bridge does, cut off after `cut_after` bytes where set (the connection
    closed with no final chunk); /flash-sha256 answers `on_device`'s hash, or
    404 as a bridge before 4.4.2 does where it is None. `declared`: the size
    its X-Flash-Size says, where not the image's (None: no header)."""

    def __init__(self, image: bytes, on_device=lambda digest: digest, cut_after: int | None = None,
                 declared: object = "image") -> None:
        import http.server
        import threading
        bridge = self
        self.image, self.on_device, self.cut_after = image, on_device, cut_after

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args) -> None:
                pass

            def do_GET(self) -> None:
                if self.path == "/flash":
                    self.send_response(200)
                    self.send_header("Transfer-Encoding", "chunked")
                    size = len(bridge.image) if declared == "image" else declared
                    if size is not None:
                        self.send_header("X-Flash-Size", str(size))
                    self.end_headers()
                    sent = 0
                    for at in range(0, len(bridge.image), 0x1000):
                        if bridge.cut_after is not None and sent >= bridge.cut_after:
                            self.close_connection = True
                            return
                        chunk = bridge.image[at:at + 0x1000]
                        self.wfile.write(b"%x\r\n%s\r\n" % (len(chunk), chunk))
                        sent += len(chunk)
                    self.wfile.write(b"0\r\n\r\n")
                    return
                if self.path == "/flash-sha256" and bridge.on_device is not None:
                    body = (bridge.on_device(hashlib.sha256(bridge.image).hexdigest()) + "\n").encode()
                elif self.path == "/efuse":
                    body = b"E" * 16
                else:
                    self.send_error(404)
                    return
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        self.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.host = f"127.0.0.1:{self.server.server_address[1]}"

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()


class ReadDumpTests(unittest.TestCase):
    """The whole flash read from a bridge before the helper, and checked byte
    for byte against the device's own hash of it."""

    def setUp(self):
        patcher = mock.patch.object(dump_stock_flash.helper_protocol.time, "sleep")
        patcher.start()
        self.addCleanup(patcher.stop)

    def read(self, **bridge_args):
        bridge = Bridge(bytes(flash()), **bridge_args)
        self.addCleanup(bridge.close)
        self.progress = []
        return dump_stock_flash.read_dump(bridge.host, lambda done, of: self.progress.append((done, of)))

    def test_a_backup_that_matches_the_device_says_so(self):
        image, efuse, report = self.read(on_device=lambda digest: digest.upper())
        self.assertEqual(image, bytes(flash()))
        self.assertEqual(efuse, b"E" * 16)
        self.assertIs(report["matches_device"], True)
        self.assertEqual(self.progress[-1], (FLASH_SIZE, FLASH_SIZE))

    def test_a_backup_that_differs_from_the_device_is_refused(self):
        with self.assertRaisesRegex(dump_stock_flash.IncompleteDump, r"\) is not what is on the device \(0000"):
            self.read(on_device=lambda digest: "0" * 64)

    def test_a_read_that_is_not_the_size_said_is_refused(self):
        for declared, said in ((FLASH_SIZE * 2, f"received {FLASH_SIZE:,} of {FLASH_SIZE * 2:,} bytes"),
                               (None, f"received {FLASH_SIZE:,} of 0 bytes")):
            with self.subTest(declared=declared), self.assertRaisesRegex(dump_stock_flash.IncompleteDump, said):
                self.read(declared=declared)

    def test_a_proxy_set_on_this_computer_is_not_used(self):
        import os
        with mock.patch.dict(os.environ, {"http_proxy": "http://127.0.0.1:9", "no_proxy": ""}):
            image, _, _ = self.read()
        self.assertEqual(image, bytes(flash()))

    def test_the_efuses_are_kept_with_their_hash(self):
        _, efuse, report = self.read()
        self.assertEqual(report["efuse_sha256"], hashlib.sha256(efuse).hexdigest())

    def test_an_older_bridge_leaves_it_unchecked(self):
        _, _, report = self.read(on_device=None)
        self.assertIsNone(report["matches_device"])

    def test_a_read_cut_off_part_way_says_how_far_it_got(self):
        # Seen on a real device at C3: the reply cut short raised
        # http.client.IncompleteRead, which is no OSError, and escaped the
        # backup's own tries.
        with self.assertRaisesRegex(dump_stock_flash.IncompleteDump,
                                    r"cut off after 1,048,576 bytes \(IncompleteRead: "):
            self.read(cut_after=0x100000)

    def test_a_bridge_that_does_not_answer_is_an_incomplete_dump(self):
        import socket
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            port = sock.getsockname()[1]
        with self.assertRaises(dump_stock_flash.IncompleteDump):
            dump_stock_flash.read_dump(f"127.0.0.1:{port}")


class ReadTableTests(unittest.TestCase):
    """The table read off the start of the bridge's /flash, where the device's
    firmware reads it: 0x8000, or 0xC000 for the BASICR4's."""

    def table(self, image, **where):
        import io
        from unittest import mock
        reply = mock.MagicMock()
        reply.__enter__.return_value = io.BytesIO(image)
        with mock.patch("urllib.request.urlopen", return_value=reply):
            return dump_stock_flash.read_table("192.0.2.51", **where)

    def test_the_sector_where_it_is_asked_for(self):
        image = bytes(flash())
        self.assertEqual(self.table(image), image[0x8000:0x9000])
        self.assertEqual(self.table(image, at=0xC000), image[0xC000:0xD000])

    def test_a_flash_that_stops_short_of_it_is_refused(self):
        with self.assertRaisesRegex(OSError, "stopped short"):
            self.table(bytes(0xC800), at=0xC000)


class RangedReadTests(unittest.TestCase):
    """From the helper (bridge 5.0.0 on), the flash read a range at a time,
    each range checked against the device's own hash of it: a range that does
    not come is read again alone, and a read cut off goes on from where it
    stopped."""

    def setUp(self):
        from tests.autoflash.test_helper_protocol import StandIn, serve
        from tools.autoflash import helper_protocol
        self.device = StandIn()
        self.device.flash[:] = flash()
        server, self.host = serve(self.device)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        patcher = mock.patch.object(helper_protocol.time, "sleep")
        patcher.start()
        self.addCleanup(patcher.stop)
        self.ranges = FLASH_SIZE // dump_stock_flash.RANGE

    def reads(self):
        return sum(1 for request in self.device.requests if request == ("GET", "/flash"))

    def test_range_by_range_each_checked_on_the_device(self):
        progress = []
        image, efuse, report = dump_stock_flash.read_dump(self.host, lambda done, of: progress.append((done, of)))
        self.assertEqual(image, bytes(flash()))
        self.assertEqual(efuse, efuse_with_mac(self.device.mac))
        self.assertIs(report["matches_device"], True)
        self.assertEqual(self.reads(), self.ranges)
        self.assertEqual(progress, [(dump_stock_flash.RANGE * n, FLASH_SIZE) for n in range(1, self.ranges + 1)])

    def test_a_helper_that_takes_less_at_once_is_read_in_ranges_that_long(self):
        from tools.autoflash.helper_protocol import Helper
        image = dump_stock_flash.read_ranges(Helper(self.host), {}, step=0x10000)
        self.assertEqual(image, bytes(flash()))
        self.assertEqual(self.reads(), FLASH_SIZE // 0x10000)

    def test_a_range_changed_on_the_device_since_it_was_kept_is_read_afresh_alone(self):
        # Seen in the emulator: the device restarted part way through the
        # read, and Sonoff's firmware wrote its settings before the installer
        # was back. The ranges kept never matched the device again.
        kept = {}
        dump_stock_flash.read_dump(self.host, kept=kept)
        del kept[(self.ranges - 1) * dump_stock_flash.RANGE]
        self.device.flash[0x9000:0x9010] = b"\0" * 16
        before = self.reads()
        image, _, report = dump_stock_flash.read_dump(self.host, kept=kept)
        self.assertEqual(image, bytes(self.device.flash))
        self.assertIs(report["matches_device"], True)
        self.assertEqual(self.reads() - before, 2, "the range changed and the one not read yet")

    def test_a_flash_that_changes_as_it_is_read_is_found_and_the_next_read_puts_it_right(self):
        # The whole's hash: each range matched as it was read.
        kept = {}

        def writes_at_the_end(done, of):
            if done == of:
                self.device.flash[0x9000] ^= 0xFF
        for _ in range(2):
            with self.assertRaisesRegex(dump_stock_flash.IncompleteDump, "is not what is on the device"):
                dump_stock_flash.read_dump(self.host, writes_at_the_end, kept)
        image, _, _ = dump_stock_flash.read_dump(self.host, kept=kept)
        self.assertEqual(image, bytes(self.device.flash))

    def test_a_kept_range_whose_hash_does_not_come_stops_the_read_there(self):
        from tools.autoflash import helper_protocol
        kept = {}
        dump_stock_flash.read_dump(self.host, kept=kept)
        for error in (helper_protocol.NoAnswer("gone"), helper_protocol.Refused("gone")):
            with self.subTest(error=error), \
                    mock.patch.object(helper_protocol.Helper, "sha256", side_effect=error), \
                    self.assertRaisesRegex(dump_stock_flash.IncompleteDump, "stopped at 0x0: gone"):
                dump_stock_flash.read_dump(self.host, kept=kept)
        self.assertEqual(len(kept), self.ranges, "still kept for the next read")

    def test_a_range_that_does_not_come_is_read_again_alone(self):
        from tools.autoflash import helper_protocol
        self.device.fail.extend([("/flash", -1)] * helper_protocol.TRIES)
        image, _, _ = dump_stock_flash.read_dump(self.host)
        self.assertEqual(image, bytes(flash()))
        self.assertEqual(self.reads(), self.ranges + helper_protocol.TRIES)

    def test_a_range_that_arrives_other_than_the_device_has_it_is_read_again(self):
        hashes = iter(["0" * 64])
        real = dump_stock_flash.helper_protocol.Helper.sha256

        def sha256(helper, at, length):
            return next(hashes, None) or real(helper, at, length)
        with mock.patch.object(dump_stock_flash.helper_protocol.Helper, "sha256", sha256):
            image, _, _ = dump_stock_flash.read_dump(self.host)
        self.assertEqual(image, bytes(flash()))
        self.assertEqual(self.reads(), self.ranges + 1)
        hashes = iter(["0" * 64] * dump_stock_flash.RANGE_TRIES)
        with mock.patch.object(dump_stock_flash.helper_protocol.Helper, "sha256", sha256), \
                self.assertRaisesRegex(dump_stock_flash.IncompleteDump,
                                       "stopped at 0x0: it arrived other than the device has it"):
            dump_stock_flash.read_dump(self.host)

    def test_a_read_cut_off_goes_on_from_where_it_stopped(self):
        from tools.autoflash import helper_protocol
        kept = {}
        real = helper_protocol.Helper.read

        def cut_at_the_third(helper, at, length):
            if at == 2 * dump_stock_flash.RANGE:
                raise helper_protocol.NoAnswer("gone")
            return real(helper, at, length)
        with mock.patch.object(helper_protocol.Helper, "read", cut_at_the_third), \
                self.assertRaisesRegex(dump_stock_flash.IncompleteDump, "stopped at 0x80000: gone") as stopped:
            dump_stock_flash.read_dump(self.host, kept=kept)
        self.assertEqual(stopped.exception.at, 2 * dump_stock_flash.RANGE)
        self.assertEqual(sorted(kept), [0, dump_stock_flash.RANGE])
        before = self.reads()
        image, _, _ = dump_stock_flash.read_dump(self.host, kept=kept)
        self.assertEqual(image, bytes(flash()))
        self.assertEqual(self.reads() - before, self.ranges - 2)

    def test_a_helper_that_does_not_say_its_size_is_an_incomplete_dump(self):
        from tools.autoflash import helper_protocol
        for info in ({}, {"flash size": "x"}):
            with self.subTest(info=info), mock.patch.object(helper_protocol.Helper, "info", return_value=info), \
                    self.assertRaisesRegex(dump_stock_flash.IncompleteDump, "the helper did not say its flash size"):
                dump_stock_flash.read_dump(self.host)

    def test_the_last_range_may_be_short(self):
        size = 3 * dump_stock_flash.RANGE + 0x1000
        del self.device.flash[size:]
        image, _, report = dump_stock_flash.read_dump(self.host)
        self.assertEqual(image, bytes(flash())[:size])
        self.assertIs(report["matches_device"], True)


if __name__ == "__main__":
    unittest.main()

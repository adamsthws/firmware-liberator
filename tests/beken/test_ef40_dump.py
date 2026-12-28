"""tools/beken/ef40_dump.py, the command that lists a dump's KV40 store."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.beken.test_ef40 import kv40_store
from tools.beken import ef40, ef40_dump


class Ef40DumpTests(unittest.TestCase):
    """tools/beken/ef40_dump.py lists what ef40 finds, and with --all every copy."""

    def listed(self, app, *args, system=b""):
        """What it prints of a flash with these stores."""
        flash = bytearray(b"\xff" * 0x400000)
        for store, (start, _end) in ((app, ef40.APP_STORE), (system, ef40_dump.STORES["sys"])):
            flash[start:start + len(store)] = store
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "flash.bin"
            path.write_bytes(flash)
            with mock.patch.object(sys, "argv", ["ef40_dump.py", str(path), *args]), \
                 contextlib.redirect_stdout(io.StringIO()) as log:
                ef40_dump.main()
        return log.getvalue()

    def test_the_values_the_firmware_finds_are_listed(self):
        app = kv40_store([("wifi-ssid", b"HomeNet"), ("elecCalibCoef", bytes(12)), ("blob", bytes(range(40)))])
        log = self.listed(app, system=kv40_store([("sys-key", b"on")]))
        self.assertIn("str  'HomeNet'", log)
        self.assertIn("hex  " + bytes(12).hex(), log)                    # a short value, whole
        self.assertIn("hex  %s... (40 bytes)" % bytes(range(16)).hex(), log)   # a long one, cut
        self.assertIn("str  'on'", log)
        start, end = ef40.APP_STORE
        self.assertIn("app (0x%x-0x%x) : 3 keys" % (start, end - 1), log)
        self.assertIn("sys (0x3f6000-0x3fdfff) : 1 keys", log)

    def test_each_store_is_read_to_its_partitions_end(self):
        for store, (start, end) in ef40_dump.STORES.items():
            with self.subTest(store):
                last = ef40.build({}, end - start - ef40.SECTOR) + kv40_store([("last", b"here")])
                log = self.listed(**{"app": last} if store == "app" else {"app": b"", "system": last})
                self.assertIn("0x%x last" % (end - ef40.SECTOR + ef40.SECTOR_HEADER + 8), log)

    def test_a_copy_the_firmware_does_not_find_is_listed_only_when_asked_for_all(self):
        app = kv40_store([("wrong", b"crc"), ("wifi-pass", b"first"), ("wifi-pass", b"second"), ("wifi-pass", b"third"),
                          ("k", b"one"), ("k", b"two"), ("gone", b"x"), ("never", b"x")])
        app[app.index(b"wrongcrc") - 12] ^= 0x01
        for value, status in ((b"passsecond", ef40.BEING_REPLACED), (b"passthird", ef40.DELETED), (b"gonex", ef40.DELETED)):
            at = app.rindex(b"KV40", 0, app.index(value)) - 8
            app[at:at + status] = bytes(status)
        at = app.rindex(b"KV40", 0, app.index(b"neverx")) - 8
        app[at:at + 8] = b"\xff" * 8
        log = self.listed(app)
        self.assertEqual([line.split()[1] for line in log.splitlines() if line.startswith("  0x")], ["wifi-pass", "k"])
        self.assertIn("'first'", log)
        self.assertIn("'two'", log)
        said = {line.split("'")[1]: line.partition("  [")[2] for line in self.listed(app, "--all").splitlines()
                if line.startswith("  0x")}
        self.assertEqual(said, {"crc": "half written, or its CRC wrong]", "first": "", "second": "replaced]",
                                "third": "deleted]", "one": "written, and another after it]", "two": "",
                                "x": "never marked]"})


if __name__ == "__main__":
    unittest.main()

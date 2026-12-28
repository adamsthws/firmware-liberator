"""The stock store's reader in C (devices/shared-esphome/ef40.h), which a Beken
device's ESPHome, the helper and OpenBeken's driver are built with, compiled on
this computer (tests/repo/stock_store/read_stores.c) and held to the one in
Python (tools/beken/ef40.py) and to the store's partition: on stores ef40.py
makes, the two find the same values, and nothing outside the store is read."""

from __future__ import annotations

import os
import random
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.repo.test_helper_core import FLAGS, build, compiler
from tools.beken import ef40, layouts
from tools.beken.ef40 import BEGUN, BEING_REPLACED, DELETED, SECTOR, SECTOR_HEADER, UNWRITTEN, WRITTEN

ROOT = Path(__file__).resolve().parents[2]
READER = ROOT / "devices/shared-esphome/ef40.h"
# Everything built with it.
READERS = (ROOT / "tools/beken/openbeken/drv_autoflash.c", ROOT / "firmware/helper/libretiny/src/platform_libretiny.cpp")
SIZE = ef40.APP_STORE[1] - ef40.APP_STORE[0]
# What the installed firmware reads there, at their longest (docs/beken-research.md).
SSID, PASSWORD, CALIBRATION = b"wifi-ssid", b"wifi-pass", b"elecCalibCoef"
KEYS = (SSID, PASSWORD, CALIBRATION)
VALUES = {SSID: b"abcdefghijklmnopqrstuvwxyz012345", PASSWORD: b"0123456789" * 6 + b"0123", CALIBRATION: bytes(range(80))}
OLD, NEW = b"an old password", b"a new password!"
# How much of a flash page one program of a save writes (docs/beken-research.md).
PAGE = 32


def node(name: bytes, value: bytes, status: int = WRITTEN) -> bytes:
    return b"\0" * status + b"\xff" * (8 - status) + ef40.written(name, value)[8:]


def sector(*nodes: bytes, used: bytes = ef40.IN_USE) -> bytes:
    held = (used + ef40.build({}, 2 * SECTOR)[3:SECTOR_HEADER] + b"".join(nodes)).ljust(SECTOR, b"\xff")
    assert len(held) == SECTOR
    return held


def store(sectors: dict[int, bytes]) -> bytes:
    """A whole store with these sectors, by their number, the rest empty."""
    return b"".join(sectors.get(at, sector(used=ef40.EMPTY)) for at in range(SIZE // SECTOR))


def saves(old: bytes, new: bytes) -> list[tuple[bytes, bytes]]:
    """A password's save as EasyFlash makes it, the power cut after each of its
    writes and half way through it: the store, and the value that stands."""
    before = node(PASSWORD, old)
    data = bytearray(sector(before))
    first, second = SECTOR_HEADER, SECTOR_HEADER + len(before)
    whole = node(PASSWORD, new)
    writes = [(first + 2, b"\0"), (second, b"\0")]                           # being replaced; begun
    body = second + 8
    writes += [(body + at, whole[8:][at:at + PAGE]) for at in range(0, len(whole) - 8, PAGE)]
    writes += [(second + 1, b"\0"), (first + 3, b"\0")]                      # written; deleted
    made = [(store({0: bytes(data)}), old)]
    for number, (at, written) in enumerate(writes):
        stands = new if number >= len(writes) - 2 else old
        if len(written) > 1:
            half = data[:]
            half[at:at + len(written) // 2] = written[:len(written) // 2]
            made.append((store({0: bytes(half)}), old))
        data[at:at + len(written)] = written
        made.append((store({0: bytes(data)}), stands))
    return made


class StockStoreReaderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cc = compiler()
        if cc is None:
            if os.environ.get("GITHUB_ACTIONS"):
                raise AssertionError("no C compiler on a runner, which has one")
            raise unittest.SkipTest("no C compiler here (cc, gcc, clang, or zig's from requirements/dev.txt)")
        work = tempfile.TemporaryDirectory(prefix="stock-store-")
        cls.addClassCleanup(work.cleanup)
        cls.program = Path(work.name) / "read_stores"
        done = build(cc, [*FLAGS, f"-I{READER.parent}", str(ROOT / "tests/repo/stock_store/read_stores.c"),
                          "-o", str(cls.program)], "read_stores")
        if done.returncode:
            raise AssertionError(done.stderr)

    def read(self, stores: list[bytes], *keys: bytes, room: int = 128) -> list[dict[bytes, tuple[int, bytes]]]:
        """What the C finds in each store: for each key it found, the value's
        length and what it copied of it."""
        self.assertEqual({len(each) for each in stores}, {SIZE})
        done = subprocess.run([str(self.program), str(room), *(key.decode() for key in keys)], input=b"".join(stores),
                              capture_output=True, timeout=60)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.where, *lines = done.stdout.decode().splitlines()
        self.assertEqual(len(lines), len(stores) * len(keys))
        answers = iter(line.split(" ", 1) for line in lines)
        found = [{key: next(answers) for key in keys} for _store in stores]
        return [{key: (int(length), bytes.fromhex(value)) for key, (length, value) in each.items() if int(length) >= 0}
                for each in found]

    def agree(self, cases: dict[object, tuple[bytes, dict[bytes, bytes]]], *keys: bytes) -> None:
        """Both readers find these values, and no others of `keys`, in each case's store."""
        found = self.read([made for made, _held in cases.values()], *keys)
        for (name, (made, held)), in_c in zip(cases.items(), found):
            with self.subTest(name):
                self.assertEqual({key: value for key, value in ef40.live(made).items() if key in keys}, held)
                self.assertEqual(in_c, {key: (len(value), value) for key, value in held.items()})

    def test_the_store_is_the_partition_the_firmware_keeps_it_in(self):
        self.read([store({})], SSID)
        start, end = (int(at, 16) for at in self.where.split())
        self.assertEqual((start, end), ef40.APP_STORE)
        self.assertIn(("NVS", start, end - start), layouts.BEKEN_4M.partitions)

    def test_what_it_is_built_with_has_no_reader_of_its_own(self):
        for path in READERS:
            text = path.read_text(encoding="utf-8")
            self.assertIn('#include "ef40.h"', text)
            self.assertNotRegex(text, r"KV40|0x3[eE][c-dC-D]000", path.name)

    def test_the_one_copy_is_found_in_any_sector(self):
        self.agree({at: (store({at: sector(*(node(*each) for each in VALUES.items()))}), VALUES)
                    for at in range(SIZE // SECTOR)}, *KEYS)

    def test_a_store_turned_round_is_found_whole(self):
        filled = {b"filler%d" % n: b"x" * 900 for n in range(9)}
        built = ef40.build({SSID: VALUES[SSID], **filled, PASSWORD: VALUES[PASSWORD], CALIBRATION: VALUES[CALIBRATION]}, SIZE)
        self.agree({turn // SECTOR: (built[-turn:] + built[:-turn], VALUES) for turn in range(SECTOR, SIZE + 1, SECTOR)},
                   *KEYS)

    def test_of_two_copies_the_one_the_firmware_finds_either_way_round(self):
        # A save's steps in its order, then what no save leaves.
        cases = {}
        for old, new, stands in ((WRITTEN, None, OLD), (BEING_REPLACED, None, OLD), (BEING_REPLACED, BEGUN, OLD),
                                 (BEING_REPLACED, UNWRITTEN, OLD), (BEING_REPLACED, WRITTEN, NEW), (DELETED, WRITTEN, NEW),
                                 (DELETED, None, None), (UNWRITTEN, None, None), (BEGUN, None, None), (DELETED, BEGUN, None)):
            first, second = node(PASSWORD, OLD, old), b"" if new is None else node(PASSWORD, NEW, new)
            held = {} if stands is None else {PASSWORD: stands}
            for name, made in {"one sector": {0: sector(first + second)}, "turned in it": {0: sector(second + first)},
                               "two sectors": {3: sector(first), 4: sector(second)},
                               "gone round": {0: sector(second), 10: sector(first)}}.items():
                cases[old, new, name] = store(made), held
        self.agree(cases, *KEYS)

    def test_of_two_marked_alike_both_readers_take_the_last(self):
        self.agree({status: (store({2: sector(node(PASSWORD, OLD, status)), 5: sector(node(PASSWORD, NEW, status))}),
                             {PASSWORD: NEW}) for status in (WRITTEN, BEING_REPLACED)}, *KEYS)

    def test_a_save_cut_at_each_write_has_the_old_value_until_the_new_is_marked(self):
        made = saves(OLD, NEW)
        self.assertEqual({stands for _store, stands in made}, {OLD, NEW})
        self.agree({number: (each, {PASSWORD: stands}) for number, (each, stands) in enumerate(made)}, *KEYS)

    def test_a_copy_whose_checksum_is_wrong_is_not_taken(self):
        whole = node(PASSWORD, NEW)
        cases = {}
        for at in (8 + 8, 8 + 13, 8 + 20 + len(PASSWORD), len(whole) - 1):   # the crc, a spare byte, the value's ends
            bad = bytearray(whole)
            bad[at] ^= 1
            cases[at, "alone"] = store({0: sector(bytes(bad))}), {}
            cases[at, "after one replaced"] = store({0: sector(node(PASSWORD, OLD, BEING_REPLACED), bytes(bad))}), {PASSWORD: OLD}
        self.agree(cases, *KEYS)

    def test_a_node_is_found_wherever_it_starts(self):
        # Past every edge of what the C reads at once, to the sector's last byte.
        last = SECTOR - SECTOR_HEADER - len(node(PASSWORD, NEW)) - len(node(b"f", b""))
        cases = {}
        for filler in (*range(600), last):
            for at in (0, SIZE // SECTOR - 1):
                cases[filler, at] = store({at: sector(node(b"f", b"x" * filler), node(PASSWORD, NEW))}), {PASSWORD: NEW}
        self.agree(cases, PASSWORD)
        self.assertEqual(cases[last, SIZE // SECTOR - 1][0][-len(NEW):], NEW)   # the store's own last

    def test_a_value_of_any_length_is_checked_whole_and_as_much_copied_as_fits(self):
        values = [bytes(at % 251 for at in range(length)) for length in (0, 1, 63, 64, 65, 127, 128, 129, 1000, 4000)]
        stores = [store({0: sector(node(PASSWORD, OLD, BEING_REPLACED)), 1: sector(node(PASSWORD, each))}) for each in values]
        for room in (0, 1, 80, 128, 4096):
            found = self.read(stores, PASSWORD, room=room)
            self.assertEqual(found, [{PASSWORD: (len(each), each[:room])} for each in values], room)
        self.assertEqual([ef40.live(each)[PASSWORD] for each in stores], values)

    def test_only_the_key_itself_is_taken(self):
        others = [node(name, OLD) for name in (b"wifi-pass2", b"wifi-pas", b"xwifi-pass", b"Wifi-pass", b"pass")]
        inside = node(b"note", node(PASSWORD, OLD, BEGUN) + b"KV40")
        self.agree({"others": (store({0: sector(*others, inside)}), {}),
                    "and the key": (store({0: sector(*others, node(PASSWORD, NEW), inside)}), {PASSWORD: NEW})}, *KEYS)

    def test_lengths_that_make_no_sense_or_run_past_the_store_are_not_followed(self):
        cases = {}
        for at, value in ((8 + 12, b"\0"), (8 + 12, b"\xff"), (8 + 16, b"\xff\xff\xff\xff"), (8 + 16, b"\0\0\0\x80"),
                          (8 + 16, b"\x01\x20\0\0"), (8 + 16, b"\xd0\xff\xff\xff")):
            bad = bytearray(node(PASSWORD, NEW))
            bad[at:at + len(value)] = value
            for place in (0, SIZE // SECTOR - 1):
                cases[at, value, place] = store({place: sector(bytes(bad), node(SSID, b"Home"))}), {SSID: b"Home"}
        for cut in range(1, len(node(PASSWORD, NEW))):   # cut off by the store's end
            cases["cut", cut] = store({})[:-cut] + node(PASSWORD, NEW)[:cut], {}
        self.agree(cases, *KEYS)

    def test_the_two_agree_on_stores_with_bytes_changed_at_random(self):
        pick = random.Random(40)
        made = []
        for _each in range(300):
            nodes = [node(pick.choice(KEYS), pick.randbytes(pick.randrange(90)), pick.randrange(5)) for _node in range(12)]
            sectors = {at: bytearray(sector(*pick.sample(nodes, 4))) for at in pick.sample(range(SIZE // SECTOR), 4)}
            for each in sectors.values():
                for _byte in range(pick.randrange(4)):
                    each[pick.randrange(500)] = pick.choice((0, 0xff, pick.randrange(256)))
            made.append(store({at: bytes(each) for at, each in sectors.items()}))
        held = [{key: value for key, value in ef40.live(each).items() if key in KEYS} for each in made]
        self.assertGreater(sum(map(len, held)), 300)   # they are not all spoilt
        self.assertEqual(self.read(made, *KEYS, room=256),
                         [{key: (len(value), value) for key, value in each.items()} for each in held])


if __name__ == "__main__":
    unittest.main()

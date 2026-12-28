"""The EasyFlash KV40 store as tools/beken/ef40.py reads and writes it: its
nodes byte for byte, which of a name's copies counts, and a store provisioned."""
import struct
import unittest
import zlib

from tools.beken import ef40, layouts


def kv40_store(nodes, size=ef40.SECTOR):
    """A store of one sector in use, `size` bytes, holding these (name, value)
    nodes in order, each marked written."""
    head = ef40.build({b"any": b""}, 2 * ef40.SECTOR)[:ef40.SECTOR_HEADER]
    return bytearray((head + b"".join(ef40.written(*node) for node in nodes)).ljust(size, b"\xff"))


class Kv40NodeTests(unittest.TestCase):
    def test_a_node_byte_for_byte(self):
        body = b"\x01\xff\xff\xff" + struct.pack("<I", 1) + b"k" + b"v"
        expected = (b"KV40" + struct.pack("<I", 30) + struct.pack("<I", zlib.crc32(body))
                    + body + b"\x00\x00" + b"\xff" * 6)
        self.assertEqual(ef40.encode_node("k", "v"), expected)
        self.assertEqual(ef40.encode_node(b"k", b"v"), expected)

    def test_a_store_reads_back(self):
        nodes = [("wifi-ssid", b"HomeNet\x00"), ("elecCalibCoef", bytes(12)),
                 ("k", b"v"), ("n" * 64, b"the longest name"), ("blob", bytes(0x2000))]   # the largest value
        store = kv40_store(nodes, size=0x3000)
        self.assertEqual(ef40.parse_store(store, region=(0, len(store))), dict(nodes))

    def test_the_app_store_is_its_whole_partition(self):
        self.assertIn(("NVS", ef40.APP_STORE[0], ef40.APP_STORE[1] - ef40.APP_STORE[0]), layouts.BEKEN_4M.partitions)
        flash = bytearray(b"\xff" * 0x400000)
        last = ef40.APP_STORE[1] - ef40.SECTOR
        flash[last:last + ef40.SECTOR] = kv40_store([("wifi-ssid", b"HomeNet")])
        self.assertEqual(ef40.parse_store(flash), {"wifi-ssid": b"HomeNet"})

    def test_only_the_region_is_read(self):
        store = kv40_store([("wifi-ssid", b"HomeNet")])
        flash = bytes(store) + bytes(store)
        self.assertEqual(ef40.parse_store(flash, region=(len(store), 2 * len(store))),
                         {"wifi-ssid": b"HomeNet"})
        self.assertEqual(ef40.parse_store(flash, region=(0, 8)), {})

    def test_an_erased_store_has_no_keys(self):
        self.assertEqual(ef40.parse_store(b"\xff" * 0x100, region=(0, 0x100)), {})

    def test_a_corrupt_node_is_skipped(self):
        store = kv40_store([("wifi-ssid", b"HomeNet"), ("wifi-pass", b"secret")])
        store[store.index(b"KV40") + 8] ^= 0x01      # a bit of the first node's stored CRC flipped
        self.assertEqual(ef40.parse_store(store, region=(0, len(store))), {"wifi-pass": b"secret"})

    def test_nonsense_lengths_are_skipped(self):
        for name_len, value_len in ((0, 1), (65, 1), (1, 0x2001)):
            store = kv40_store([("k", "v"), ("ok", "yes")])
            at = store.index(b"KV40")
            store[at + 12] = name_len
            struct.pack_into("<I", store, at + 16, value_len)
            self.assertEqual(ef40.parse_store(store, region=(0, len(store))), {"ok": b"yes"},
                             (name_len, value_len))

    def test_a_node_cut_off_by_the_end_of_the_store_is_skipped(self):
        node = ef40.written("wifi-ssid", b"HomeNet")
        self.assertEqual(ef40.parse_store(node, region=(0, len(node))), {"wifi-ssid": b"HomeNet"})
        for cut in (len(node) - 1, 8 + 19, 8 + 4):
            self.assertEqual(ef40.parse_store(node[:cut], region=(0, cut)), {}, cut)


class ProvisionTests(unittest.TestCase):
    # Three sectors: one in use, two empty.
    REGION = (0x100, 0x100 + 3 * ef40.SECTOR)
    CREDS = {"wifi-ssid": "HomeNet", "wifi-pass": "secret"}
    FOUND = {"wifi-ssid": b"HomeNet", "wifi-pass": b"secret"}

    def flash(self, nodes):
        return bytearray(b"\xff" * 0x100 + kv40_store(nodes) + ef40.build({}, 2 * ef40.SECTOR) + b"\xff" * 0x100)

    def sectors(self, data):
        """Each sector's nodes, by name and status."""
        start, end = self.REGION
        return [[(node.name.decode(), node.status) for node in ef40.nodes(bytes(data[at:at + ef40.SECTOR]))]
                for at in range(start, end, ef40.SECTOR)]

    def test_the_credentials_follow_the_last_node_as_the_firmware_writes_them(self):
        existing = [("elecCalibCoef", bytes(15)), ("k", b"v")]
        data = self.flash(existing)
        before = bytes(data)
        ef40.provision(data, self.CREDS, region=self.REGION)
        self.assertEqual(ef40.parse_store(data, region=self.REGION), {**dict(existing), **self.FOUND})
        end = self.REGION[0] + ef40.SECTOR_HEADER + sum(len(ef40.written(*node)) for node in existing)
        added = b"".join(ef40.written(*node) for node in self.CREDS.items())
        self.assertEqual(data, before[:end] + added + before[end + len(added):])   # and nothing else touched

    def test_an_erased_store_is_laid_out(self):
        data = bytearray(b"\xff" * (self.REGION[1] + 0x100))
        ef40.provision(data, self.CREDS, region=self.REGION)
        self.assertEqual(data[slice(*self.REGION)],
                         ef40.build({name.encode(): value for name, value in self.CREDS.items()}, 3 * ef40.SECTOR))
        self.assertEqual(ef40.parse_store(data, region=self.REGION), self.FOUND)
        self.assertEqual(set(data[:self.REGION[0]] + data[self.REGION[1]:]), {0xff})

    def test_a_copy_there_is_marked_deleted(self):
        data = self.flash([("wifi-pass", "old"), ("k", b"v")])
        ef40.provision(data, self.CREDS, region=self.REGION)
        self.assertEqual(ef40.parse_store(data, region=self.REGION), {"k": b"v", **self.FOUND})
        self.assertEqual(self.sectors(data)[0], [("wifi-pass", ef40.DELETED), ("k", ef40.WRITTEN),
                                                 ("wifi-ssid", ef40.WRITTEN), ("wifi-pass", ef40.WRITTEN)])

    def test_kv40_inside_a_value_does_not_move_the_end(self):
        # A value holding the magic, followed by what reads as a length.
        for value_len in (0x7FFFFFF0, 0x1000):   # one absurd, one plausible but past the sector's end
            decoy = b"KV40" + b"\xff" * 8 + b"\x08\xff\xff\xff" + struct.pack("<I", value_len) + b"x" * 8
            data = self.flash([("note", decoy)])
            ef40.provision(data, self.CREDS, region=self.REGION)
            self.assertEqual(ef40.parse_store(data, region=self.REGION), {"note": decoy, **self.FOUND}, hex(value_len))
            self.assertEqual([len(nodes) for nodes in self.sectors(data)], [3, 0, 0])

    def room(self, left):
        """A flash whose sector in use has this many bytes left."""
        used = ef40.SECTOR_HEADER + len(ef40.written("big", b""))
        return self.flash([("big", bytes(ef40.SECTOR - used - left))])

    def test_what_exactly_fits_is_written_and_what_does_not_goes_in_an_empty_sector(self):
        needed = sum(len(ef40.written(*node)) for node in self.CREDS.items())
        for left, held in ((needed, [3, 0, 0]), (needed - 1, [2, 1, 0]), (0, [1, 2, 0])):
            with self.subTest(left=left):
                data = self.room(left)
                ef40.provision(data, self.CREDS, region=self.REGION)
                found = ef40.parse_store(data, region=self.REGION)
                self.assertEqual({name: found[name] for name in self.FOUND}, self.FOUND)
                self.assertEqual([len(nodes) for nodes in self.sectors(data)], held)
                self.assertEqual(data[self.REGION[0] + ef40.SECTOR:][:3], ef40.IN_USE if held[1] else ef40.EMPTY)

    def test_a_full_store_refuses_and_is_left_as_it_is(self):
        data = self.room(len(ef40.written("wifi-ssid", "HomeNet")))   # the name fits, the password does not
        for at in (1, 2):
            data[self.REGION[0] + at * ef40.SECTOR:self.REGION[0] + at * ef40.SECTOR + 3] = ef40.FULL
        before = bytes(data)
        with self.assertRaises(ValueError):
            ef40.provision(data, self.CREDS, region=self.REGION)
        self.assertEqual(data, before)


class StoreTests(unittest.TestCase):
    """A store as EasyFlash finds its values, and laid out anew."""
    VALUES = {b"name": b"value", b"empty": b"", b"long": bytes(range(256)) * 8, b"longer": b"x" * 3000, b"last": b"KV40"}

    def test_a_store_built_is_found_whole_by_both_readers(self):
        store = ef40.build(self.VALUES, 0x4000)
        self.assertEqual(len(store), 0x4000)
        self.assertEqual(ef40.live(store), self.VALUES)
        self.assertEqual(ef40.parse_store(store, (0, len(store))), {k.decode(): v for k, v in self.VALUES.items()})

    def test_its_sectors_are_full_in_use_and_empty_as_easyflash_marks_them(self):
        # The three as a real store has them (docs/beken-research.md).
        store = ef40.build(self.VALUES, 0x4000)
        self.assertEqual([store[at:at + 20].hex() for at in range(0, 0x4000, 0x1000)], [
            "00000000ffffffff45463430ffffffffffffffff", "0000ff00ffffffff45463430ffffffffffffffff",
            "00ffff00ffffffff45463430ffffffffffffffff", "00ffff00ffffffff45463430ffffffffffffffff"])
        self.assertEqual(store[20:32], b"\0\0" + b"\xff" * 6 + b"KV40")

    def test_values_that_leave_no_sector_empty_or_do_not_fit_one_are_refused(self):
        for values, size in ((self.VALUES, 0x2000), ({b"k": b"x" * 4100}, 0x4000)):
            with self.assertRaises(ValueError):
                ef40.build(values, size)

    def test_of_a_name_the_node_written_stands_then_one_being_replaced(self):
        def node(value: bytes, status: int) -> bytes:
            return b"\0" * status + b"\xff" * (8 - status) + ef40.written("k", value)[8:]
        for nodes, stands in (
                ([(b"old", 3), (b"new", 2)], b"new"), ([(b"new", 2), (b"old", 3)], b"new"),
                ([(b"old", 3), (b"new", 1)], b"old"), ([(b"one", 2), (b"two", 2)], b"two"),
                ([(b"gone", 4)], None), ([(b"never", 0)], None)):
            store = b"\xff" * 20 + b"".join(node(value, status) for value, status in nodes)
            with self.subTest(nodes):
                self.assertEqual(ef40.live(store).get(b"k"), stands)
                self.assertEqual([each.value for each in ef40.nodes(store)], [value for value, _status in nodes])

    def test_a_node_whose_checksum_fails_is_found_but_does_not_stand(self):
        store = bytearray(ef40.build({b"k": b"value"}, 0x2000))
        store[store.index(b"value")] ^= 1
        self.assertEqual(ef40.live(bytes(store)), {})
        self.assertEqual([node.status for node in ef40.nodes(bytes(store))], [ef40.BEGUN])


if __name__ == "__main__":
    unittest.main()

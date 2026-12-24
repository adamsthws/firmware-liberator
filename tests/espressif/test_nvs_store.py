"""An NVS partition read as ESP-IDF reads it: which values a firmware would
still find, each whole, and what is cleared of the rest."""
import struct
import unittest

from tests.espressif.test_inspect_stock_nvs import entry, page, variable
from tools.espressif import nvs_image, nvs_store
from tools.espressif.inspect_stock_nvs import parse

SPACE = entry(0, 0x01, "store", data=b"\x01")


def erased(image: bytes, index: int, span: int = 1, page_at: int = 0) -> bytes:
    """`image` with those entries of that page marked erased, their bytes left."""
    out = bytearray(image)
    for slot in range(index, index + span):
        out[page_at + 32 + slot // 4] &= ~(3 << slot % 4 * 2) & 0xFF
    return bytes(out)


def blob(key: str, data: bytes, first: int = 0, cut: int | None = None) -> tuple[list[bytes], list[bytes], bytes]:
    """A blob in two parts, cut at `cut`, and its index."""
    cut = len(data) // 2 if cut is None else cut
    return (variable(1, 0x42, key, data[:cut], first), variable(1, 0x42, key, data[cut:], first + 1),
            entry(1, 0x48, key, data=struct.pack("<IBB", len(data), 2, first)))


def found(image: bytes) -> dict[tuple[str, str], bytes]:
    return {(item.space, item.key): item.data for item in nvs_store.items(image, 0, len(image))[0]}


def cleared(image: bytes, keys: set[str] | None = None) -> bytes:
    """`image` with only its values of `keys` kept (all, where None)."""
    out = bytearray(image)
    items, names = nvs_store.items(image, 0, len(image))
    kept = list(names.values())
    for item in items:
        if keys is None or item.key in keys:
            kept += item.entries + ([item.index] if item.index else [])
    nvs_store.clear_unused(out, 0, len(out), kept)
    return bytes(out)


class ItemsTests(unittest.TestCase):
    def test_every_kind_of_value_is_found(self):
        image = nvs_image.build([nvs_image.Item("a", "number", "u16", b"\x34\x12"),
                                 nvs_image.Item("a", "text", "string", b"hello"),
                                 nvs_image.Item("b", "blob", "blob", bytes(range(256)) * 20)], 0x4000)
        self.assertEqual(found(image), {("a", "number"): b"\x34\x12", ("a", "text"): b"hello\0",
                                        ("b", "blob"): bytes(range(256)) * 20})

    def test_a_value_in_parts_on_two_pages_is_whole(self):
        one, two, index = blob("secret", b"the first half|the other half")
        self.assertEqual(found(page([SPACE, *one], 0, nvs_store.FULL) + page([*two, index], 1)),
                         {("store", "secret"): b"the first half|the other half"})

    def test_a_blob_lacking_a_part_or_its_index_is_not_found(self):
        one, two, index = blob("secret", b"the first half|the other half")
        for name, rows in (("a part", [SPACE, *one, index]), ("its index", [SPACE, *one, *two])):
            with self.subTest(name):
                self.assertEqual(found(page(rows)), {})

    def test_the_parts_are_the_ones_the_index_counts_from(self):
        # ESP-IDF writes a blob's next version as parts from 128, then its index.
        old, new = blob("k", b"old value, old value"), blob("k", b"new value, new value", 128)
        rows = [SPACE, *old[0], *old[1], *new[0], *new[1], new[2]]
        self.assertEqual(found(page(rows)), {("store", "k"): b"new value, new value"})

    def test_an_entry_erased_torn_or_with_a_wrong_checksum_is_not_found(self):
        image = page([SPACE, *variable(1, 0x21, "k", b"value\0")])
        torn = bytearray(image)
        torn[32] |= 3 << 2            # its first slot never marked written
        header, data, length = bytearray(image), bytearray(image), bytearray(image)
        header[64 + 32 + 9] ^= 1
        data[64 + 64] ^= 1
        length[64 + 32 + 2] = 3       # more slots than its length takes
        self.assertEqual(found(image), {("store", "k"): b"value\0"})
        for name, spoilt in (("erased", erased(image, 1, 2)), ("half erased", erased(image, 2)), ("torn", torn),
                             ("header", header), ("data", data), ("length", length)):
            with self.subTest(name):
                self.assertEqual(found(bytes(spoilt)), {})

    def test_an_entry_of_more_slots_than_its_length_takes_is_not_found(self):
        # Its checksum good all the same: what is in the slots past it is nobody's.
        meta = struct.pack("<HHI", 6, 0xFFFF, nvs_store.crc(b"value\0"))
        rows = [entry(1, 0x21, "k", span=3, data=meta), b"value\0".ljust(32, b"\xff"), b"a secret".ljust(32, b"\xff")]
        self.assertEqual(found(page([SPACE, *rows])), {})

    def test_a_page_esp_idf_would_not_read_holds_nothing(self):
        image = page([SPACE, *variable(1, 0x21, "k", b"value\0")])
        spoilt = bytearray(image)
        spoilt[4] ^= 1                # its sequence number, and so its header's checksum
        for name, one in (("header", bytes(spoilt)), ("corrupt", struct.pack("<I", 0xFFFFFFF0) + image[4:]),
                          ("never begun", struct.pack("<I", 0xFFFFFFFF) + image[4:])):
            with self.subTest(name):
                self.assertEqual(found(one), {})
                self.assertEqual(cleared(one), b"\xff" * 4096)

    def test_of_two_of_one_name_the_later_stands(self):
        rows = [SPACE, *variable(1, 0x21, "k", b"first\0"), *variable(1, 0x21, "k", b"later\0")]
        self.assertEqual(found(page(rows)), {("store", "k"): b"later\0"})
        # By the page's sequence number, not its place.
        self.assertEqual(found(page([*variable(1, 0x21, "k", b"later\0")], 5)
                               + page([SPACE, *variable(1, 0x21, "k", b"first\0")], 4, nvs_store.FULL)),
                         {("store", "k"): b"later\0"})

    def test_a_page_being_emptied_holds_the_one_that_stands(self):
        moving = page([SPACE, *variable(1, 0x21, "k", b"whole\0")], 4, nvs_store.FREEING)
        copied = page([SPACE, *variable(1, 0x21, "k", b"copy!\0")], 5)
        self.assertEqual(found(moving + copied), {("store", "k"): b"whole\0"})

    def test_a_value_of_no_namespace_is_not_found(self):
        self.assertEqual(found(page([entry(9, 0x01, "stray", data=b"\x07")])), {})


class LooseTests(unittest.TestCase):
    def test_what_a_replaced_entry_held_is_found_whatever_its_state(self):
        image = page([SPACE, *variable(1, 0x21, "k", b"before\0"), *variable(1, 0x21, "k", b"now\0")])
        for name, one in (("written", image), ("erased", erased(image, 1, 2)),
                          ("page corrupt", struct.pack("<I", 0) + image[4:])):
            with self.subTest(name):
                held = [data for _space, key, data in nvs_store.loose(one, 0, len(one)) if key == "k"]
                self.assertEqual(held, [b"before\0", b"now\0"])

    def test_a_length_longer_than_its_slots_reads_no_further(self):
        rows = variable(1, 0x21, "k", b"x" * 32)
        rows[0] = rows[0][:24] + b"\xff\xff" + rows[0][26:]
        self.assertEqual(nvs_store.loose(page([SPACE, *rows]), 0, 4096), [("store", "k", b"x" * 32)])


class ClearTests(unittest.TestCase):
    def test_only_what_is_kept_is_left_and_the_store_still_reads(self):
        image = page([SPACE, *variable(1, 0x21, "gone", b"a secret\0"), *variable(1, 0x21, "kept", b"value\0"),
                      *variable(1, 0x21, "was", b"another secret\0"), entry(1, 0x01, "n", data=b"\x05")])
        out = cleared(erased(image, 5, 2), {"kept", "n"})
        self.assertNotIn(b"secret", out)
        names, values = parse(out)
        self.assertEqual({(names[space], key): value.data for (space, key), value in values.items()},
                         {("store", "kept"): b"value\0", ("store", "n"): b"\x05"})

    def test_a_store_with_nothing_to_clear_is_left_as_it_was(self):
        image = nvs_image.build([nvs_image.Item("a", "text", "string", b"hello"),
                                 nvs_image.Item("a", "number", "i32", b"\1\2\3\4"),
                                 nvs_image.Item("b", "blob", "blob", bytes(range(256)) * 20)], 0x4000)
        self.assertTrue(cleared(image) == image)

    def test_what_is_past_a_values_end_is_cleared(self):
        rows = [SPACE, *variable(1, 0x21, "k", b"value\0")]
        rows[2] = b"value\0" + b"left over from RAM".ljust(26, b"\xff")
        out = cleared(page(rows))
        self.assertNotIn(b"left over", out)
        self.assertEqual(found(out), {("store", "k"): b"value\0"})

    def test_an_indexs_spare_bytes_are_cleared(self):
        one, two, _index = blob("k", b"value, value")
        index = entry(1, 0x48, "k", data=struct.pack("<IBB", 12, 2, 0) + b"hi")
        out = cleared(page([SPACE, *one, *two, index]))
        self.assertEqual(found(out), {("store", "k"): b"value, value"})
        self.assertNotIn(b"hi", out)

    def test_bytes_in_slots_never_written_and_the_headers_spare_ones_are_cleared(self):
        image = bytearray(page([SPACE]))
        image[-32:-26] = b"secret"
        image[12:18] = b"secret"
        struct.pack_into("<I", image, 28, nvs_store.crc(bytes(image[4:28])))
        self.assertEqual(cleared(bytes(image)), page([SPACE]))


class ReplaceTests(unittest.TestCase):
    def test_a_value_in_parts_is_replaced_across_them_and_sealed(self):
        one, two, index = blob("secret", b"0123456789abcdef", cut=5)
        image = page([SPACE, *one], 0, nvs_store.FULL) + page([*two, index], 1)
        (item,), names = nvs_store.items(image, 0, len(image))
        out = bytearray(image)
        nvs_store.replace(out, item, b"ABCDEFGHIJKLMNOP")
        nvs_store.clear_unused(out, 0, len(out), [*names.values(), *item.entries, item.index])
        self.assertEqual(found(bytes(out)), {("store", "secret"): b"ABCDEFGHIJKLMNOP"})
        where = nvs_store.places(item, 3, 7)
        self.assertEqual(b"".join(bytes(out[area.start:area.stop]) for area in where), b"DEFG")
        self.assertEqual(len(where), 2)
        self.assertEqual(len(nvs_store.places(item, 0, 5)), 1)   # all of it in the first part

    def test_a_value_of_another_length_is_refused(self):
        (item,), _ = nvs_store.items(page([SPACE, *variable(1, 0x21, "k", b"value\0")]), 0, 4096)
        with self.assertRaises(ValueError):
            nvs_store.replace(bytearray(4096), item, b"longer value\0")


if __name__ == "__main__":
    unittest.main()

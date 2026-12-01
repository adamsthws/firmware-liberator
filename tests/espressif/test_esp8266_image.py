"""esp8266_image.py: the CRC-32 an ESP8266 user bin ends with, and Arduino's
image of eboot then the app, as ESPHome and Tasmota build it."""

import struct
import unittest
import zlib

from tools.espressif import esp8266_image

# Where an Arduino app's sections are loaded: its flash-mapped code, IRAM, DRAM.
IROM, IRAM, DRAM = 0x40201010, 0x40100000, 0x3FFE8000


def gen_appbin_crc(data: bytes) -> int:
    """The last word of a user bin as the NONOS SDK's gen_appbin.py writes it:
    Python 2's signed crc32, less one when negative, else plus one."""
    crc = zlib.crc32(data)
    signed = crc - (1 << 32) if crc & 0x80000000 else crc
    return (abs(signed) - 1 if signed < 0 else signed + 1) & 0xFFFFFFFF


def crc8266(data: bytes) -> int:
    """elf2bin.py's crc8266, bit by bit as it is written there."""
    crc = 0xFFFFFFFF
    for byte in data:
        for mask in (0x80, 0x40, 0x20, 0x10, 0x08, 0x04, 0x02, 0x01):
            bit = (crc & 0x80000000 != 0) != (byte & mask != 0)
            crc = (crc << 1) & 0xFFFFFFFF
            if bit:
                crc ^= 0x04C11DB7
    return crc


def write_bin(entry: int, segments: list[tuple[int, bytes]], to_addr: int = 0) -> bytes:
    """One `e9` image as Arduino's elf2bin.py write_bin makes it: its checksum
    over every segment, padded with 0xAA to `to_addr` where given."""
    out = bytearray([0xE9, len(segments), 3, 0x20]) + struct.pack("<I", entry)
    checksum = 0xEF
    for address, data in segments:
        out += struct.pack("<II", address, len(data)) + data
        for value in data:
            checksum ^= value
    out += bytes(15 - len(out) % 16) + bytes([checksum])
    return bytes(out.ljust(to_addr, b"\xaa"))


def elf2bin(app_rodata: bytes = b"rodata\0", irom: bytes = b"\x11" * 0x1100) -> bytes:
    """eboot's sector then an app, as elf2bin.py's main makes firmware.bin: the
    app's flash-mapped segment first, its first two words (__crc_len,
    __crc_val) zero until add_crc writes the length and CRC of the whole."""
    eboot = write_bin(0x4010F480, [(0x4010F000, b"\x22" * 96), (0x3FFF20B8, b"\x33" * 40)], to_addr=0x1000)
    app = write_bin(0x401000C0, [(IROM, bytes(8) + irom), (IRAM, b"\x44" * 32), (DRAM, app_rodata)])
    image = bytearray(eboot + app)
    image[0x1010:0x1018] = struct.pack("<II", len(image), crc8266(bytes(image)))
    return bytes(image)


def eboot_image(size: int, fill: int) -> bytes:
    """A made-up image as tasmota.bin is laid out, `size` bytes (a whole
    number of 16-byte lines): eboot's sector, then an app at 0x1000 of one
    IRAM segment, every byte of which is `fill`."""
    eboot = write_bin(0x4010F480, [(0x4010F000, b"\x22" * 96)], to_addr=0x1000)
    return eboot + write_bin(0x401000C0, [(IRAM, bytes([fill]) * (size - 0x1000 - 32))])


def esp32_image(entry: int, chip_id: int) -> bytes:
    """An ESP-IDF app image, its 24-byte header, longer than two sectors."""
    header = bytearray(24)
    header[0], header[1] = 0xE9, 1
    struct.pack_into("<I", header, 4, entry)
    struct.pack_into("<H", header, 12, chip_id)
    body = bytes(header) + struct.pack("<II", 0x3C000000, 0x3000) + b"\xe9" * 0x3000
    return body.ljust((len(body) // 16 + 1) * 16, b"\0")


def ea_image(irom: bytes = b"\x11" * 0x40) -> bytes:
    """A user bin as the NONOS SDK's gen_appbin.py makes it: the `ea` header,
    the IROM block, an `e9` image of the RAM segments, and the CRC word."""
    header = b"\xea\x04\x00\x20" + struct.pack("<III", 0x40100004, 0, len(irom))
    return esp8266_image.sealed(header + irom + write_bin(0x40100004, [(IRAM, b"\x44" * 20)]) + b"crc!")


class EaSizeTests(unittest.TestCase):
    def test_its_size_runs_to_its_crc_word_wherever_it_is(self):
        image = ea_image()
        for at in (0, 0x1000):
            flash = b"\xff" * at + image + b"\xff" * 64
            self.assertEqual(esp8266_image.ea_size(flash, at), len(image))

    def test_none_there_or_one_cut_short_is_refused(self):
        image = ea_image()
        for flash in (b"\xff" * 64, b"\xe9" + image[1:], image[:-2]):
            with self.subTest(flash=flash[:4]), self.assertRaises(ValueError):
                esp8266_image.ea_size(flash)


class SealedTests(unittest.TestCase):
    def test_the_seal_is_the_sdks_both_ways_round(self):
        for data in (b"a", b"abc", bytes(range(256)) * 9):
            self.assertEqual(struct.unpack("<I", esp8266_image.sealed(data + b"crc!")[-4:])[0], gen_appbin_crc(data))


class EbootThenAppTests(unittest.TestCase):
    def test_an_image_as_elf2bin_makes_it_is_one_and_intact(self):
        image = elf2bin()
        self.assertTrue(esp8266_image.eboot_then_app(image))
        self.assertTrue(esp8266_image.intact(image))
        self.assertEqual(esp8266_image.repaired(image), image)

    def test_its_crc_is_elf2bins(self):
        # CRC-32/MPEG-2, as eboot's crc8266: its check value, then elf2bin's own.
        self.assertEqual(esp8266_image.crc(b"123456789"), 0x0376E6E7)
        for data in (b"", b"a", bytes(range(256)) * 3):
            self.assertEqual(esp8266_image.crc(data), crc8266(data))

    def test_a_changed_byte_in_any_segment_is_caught_then_repaired(self):
        # The checksum covers every segment, the flash-mapped one too, as elf2bin
        # writes it; the CRC the whole image.
        image = elf2bin()
        app = esp8266_image.parse(image, esp8266_image.APP_AT)
        for address, at, _size in app.segments:
            with self.subTest(segment=hex(address)):
                changed = bytearray(image)
                changed[at + 8 if address == IROM else at] ^= 0xFF
                self.assertFalse(esp8266_image.intact(bytes(changed)))
                repaired = esp8266_image.repaired(bytes(changed))
                self.assertTrue(esp8266_image.intact(repaired))
                self.assertEqual(len(repaired), len(image))

    def test_repaired_changes_only_the_checksum_and_the_crc(self):
        changed = bytearray(elf2bin())
        changed[-40] ^= 0xFF
        repaired = esp8266_image.repaired(bytes(changed))
        differ = [at for at in range(len(changed)) if changed[at] != repaired[at]]
        app = esp8266_image.parse(repaired, esp8266_image.APP_AT)
        self.assertLessEqual(set(differ), {app.checksum_at, *range(esp8266_image.CRC_AT + 4, esp8266_image.CRC_AT + 8)})
        self.assertEqual(esp8266_image.integrity_fields(repaired),
                         [(app.checksum_at, 1), (esp8266_image.CRC_AT, 8)])

    def test_an_esp32_image_is_never_taken_for_one(self):
        # Their entries are in their own IRAM: the classic ESP32's, the C3's.
        for entry, chip_id in ((0x40080000, 0), (0x40380000, 5)):
            with self.subTest(entry=hex(entry)):
                self.assertFalse(esp8266_image.eboot_then_app(esp32_image(entry, chip_id)))

    def test_anything_else_is_not_one(self):
        image = elf2bin()
        for case, data in (("only its headers", image[:0x1010]), ("no app", image[:0x1000] + b"\xff" * 0x1000),
                           ("no eboot", b"\xff" * 0x1000 + image[0x1000:]),
                           ("an app cut short", image[:-8])):
            with self.subTest(case):
                self.assertFalse(esp8266_image.eboot_then_app(data))


if __name__ == "__main__":
    unittest.main()

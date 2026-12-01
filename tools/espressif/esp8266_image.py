"""ESP8266 app images: as the NONOS SDK's tools make them and boot.bin starts
them, what the helper's tool side and the emulator's flash share; and as
Arduino's tools make them, eboot then the app, which ESPHome and Tasmota are
built as.

A `user1.bin` or `user2.bin` (the `ea` format) is a 16-byte header (`ea 04`,
the flash mode and size, the entry point, 0, the IROM block's length), the
IROM block (mapped in place: its first byte at link + 0x10), then an `e9`
image holding only the RAM segments, its checksum, and a last word, the
CRC-32 `sealed` gives. boot.bin takes `e9` and `ea 04` alike
(docs/espressif-research.md).

Arduino's image (its elf2bin.py, which makes ESPHome's firmware.bin and
Tasmota's tasmota.bin) is written from 0x0: eboot as an `e9` image padded to
its sector, then the app at APP_AT, an `e9` image of every segment, the
flash-mapped one first. Each `e9` image is an 8-byte header (`e9`, the
segment count, the flash mode, its size and speed, the entry point), each
segment's address, length and data, then a one-byte XOR seeded 0xEF ending a
16-byte line. The app's flash-mapped segment begins with two words elf2bin
fills last, the image's length and its CRC (CRC_AT): its checksum is made
before them, so counts them as zero, and the CRC, of the whole image, counts
them as zero too. eboot checks neither, only copies the app's RAM segments
in; the app checks the CRC when asked (ESP.checkFlashCRC).
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass


def sealed(app: bytes) -> bytes:
    """`app` with its last word the CRC-32 the SDK's tools end a user1 or
    user2 file with (gen_appbin.py, pack_fw.py's esp8266_crc32)."""
    crc = zlib.crc32(app[:-4])
    return app[:-4] + struct.pack("<I", crc ^ 0xFFFFFFFF if crc & 0x80000000 else crc + 1)


E9 = 0xE9
SECTOR = 0x1000
# eboot's sector, then the app.
APP_AT = SECTOR
E9_HEADER = 8
# Where eboot's and the app's entry points are: the ESP8266's IRAM (eboot at
# its top). An ESP32's are in IRAM of its own (0x4008xxxx on the classic
# ESP32, 0x4038xxxx on the C3), so an ESP32 image is never taken for this.
IRAM = range(0x40100000, 0x40110000)
# The image's length and CRC, elf2bin's add_crc writes: the first two words of
# the app's flash-mapped segment (the linker's __crc_len and __crc_val).
CRC_AT = APP_AT + 0x10
CRC_SIZE = 8
SEED = 0xEF


@dataclass(frozen=True)
class E9Image:
    """One `e9` image in a file: where it is, its entry point, its segments
    (load address, where its data is in the file, length) and where its
    checksum is."""
    at: int
    entry: int
    segments: tuple[tuple[int, int, int], ...]
    checksum_at: int


def parse(image: bytes, at: int) -> E9Image:
    """The `e9` image at `at` in `image`. ValueError if it is not one."""
    if len(image) < at + E9_HEADER or image[at] != E9:
        raise ValueError(f"no e9 image at 0x{at:x}")
    count, entry = image[at + 1], struct.unpack_from("<I", image, at + 4)[0]
    if not 1 <= count <= 16:
        raise ValueError(f"the image at 0x{at:x} has {count} segments")
    position, segments = at + E9_HEADER, []
    for _ in range(count):
        if position + 8 > len(image):
            raise ValueError(f"the image at 0x{at:x} ends in a segment's header")
        address, size = struct.unpack_from("<II", image, position)
        position += 8
        if position + size > len(image):
            raise ValueError(f"the image at 0x{at:x} ends in a segment")
        segments.append((address, position, size))
        position += size
    checksum_at = at + ((position - at) // 16 + 1) * 16 - 1
    if checksum_at >= len(image):
        raise ValueError(f"the image at 0x{at:x} has no checksum")
    return E9Image(at, entry, tuple(segments), checksum_at)


# An `ea` image's header: ea 04, the flash mode and size, the entry point, 0,
# and the IROM block's length.
EA_HEADER = 16


def ea_size(flash: bytes, at: int = 0) -> int:
    """How long the `ea` image at `at` in `flash` is: its header, its IROM
    block, its `e9` image to its checksum's line, and the CRC word `sealed`
    ends it with. ValueError where no `ea` image is there whole."""
    if flash[at:at + 2] != b"\xea\x04" or len(flash) < at + EA_HEADER:
        raise ValueError(f"no ea image at 0x{at:x}")
    irom = struct.unpack_from("<I", flash, at + 12)[0]
    end = parse(flash, at + EA_HEADER + irom).checksum_at + 1 + 4
    if end > len(flash):
        raise ValueError(f"the ea image at 0x{at:x} runs past its end")
    return end - at


def eboot_then_app(image: bytes) -> bool:
    """Whether `image` is Arduino's: eboot in the first sector, the app at
    APP_AT, both starting in the ESP8266's IRAM, and nothing past the app's
    checksum."""
    try:
        eboot, app = parse(image, 0), parse(image, APP_AT)
    except ValueError:
        return False
    return (eboot.entry in IRAM and eboot.checksum_at < APP_AT and app.entry in IRAM
            and app.checksum_at == len(image) - 1)


def crc(data: bytes) -> int:
    """elf2bin's and eboot's CRC-32 (CRC-32/MPEG-2: zlib's polynomial, most
    significant bit first, not inverted)."""
    value = 0xFFFFFFFF
    for byte in data:
        value ^= byte << 24
        for _ in range(8):
            value = (value << 1) ^ 0x04C11DB7 if value & 0x80000000 else value << 1
        value &= 0xFFFFFFFF
    return value


def without_crc(image: bytes) -> bytes:
    """`image` with its length and CRC words zero, as both are made from."""
    return image[:CRC_AT] + bytes(CRC_SIZE) + image[CRC_AT + CRC_SIZE:]


def checksum(image: bytes, app: E9Image) -> int:
    """The app's checksum as elf2bin makes it: over every segment, the CRC
    words as zero."""
    value, zeroed = SEED, without_crc(image)
    for _address, at, size in app.segments:
        for byte in zeroed[at:at + size]:
            value ^= byte
    return value


def intact(image: bytes) -> bool:
    """Whether `image` (eboot_then_app) has the app's checksum and the CRC of
    the whole, with its length, that elf2bin gave it."""
    app = parse(image, APP_AT)
    return (image[app.checksum_at] == checksum(image, app)
            and image[CRC_AT:CRC_AT + CRC_SIZE] == struct.pack("<II", len(image), crc(without_crc(image))))


def repaired(image: bytes) -> bytes:
    """`image` (eboot_then_app) with its app's checksum, then the whole's CRC,
    made again as elf2bin makes them."""
    app = parse(image, APP_AT)
    fixed = bytearray(image)
    fixed[app.checksum_at] = checksum(image, app)
    fixed[CRC_AT:CRC_AT + CRC_SIZE] = struct.pack("<II", len(fixed), crc(without_crc(bytes(fixed))))
    return bytes(fixed)


def integrity_fields(image: bytes) -> list[tuple[int, int]]:
    """Where `image` (eboot_then_app) holds what covers its other bytes, each
    (offset, length): the app's checksum, then the length and CRC."""
    return [(parse(image, APP_AT).checksum_at, 1), (CRC_AT, CRC_SIZE)]

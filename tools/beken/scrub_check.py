"""What a scrubbed copy of a Beken device's flash still holds that names
someone, looked for by itself, as tools/espressif/scrub_check.py does an
ESP32's: of how the copy was made (tools/beken/scrub.py) this module takes only
the list of the settings kept, so that a place the scrub does not know, or a
step of it gone wrong, is found and the copy not sent (anonymise.check).

By place (PLACES), by what a value looks like (tools/autoflash/
scrub_shapes.py), and by what should not be there: a setting not listed, one no
longer in use, anything in Matter's store, and anything outside the stores that
is not firmware or what the factory gave the device. That - the record with its
MAC, its encrypted credentials and the partition that decrypts them - is kept
as it is, and is not looked at.
"""

from __future__ import annotations

import re
import struct
from collections.abc import Iterator
from typing import Callable

from tools.autoflash.scrub_shapes import left_in, nobody, stars
from tools.beken.rebuild_dump import crc16
from tools.beken.scrub import RULES

SECTOR = 0x1000
APP, APP_HEADER, DOWNLOAD, FACTORY = 0x11000, 0x285F9A, 0x286000, 0x3E0000
STORE, KEY, MATTER_STORE = (0x3E2000, 0x3ED000), (0x3ED000, 0x3EE000), (0x3F6000, 0x3FE000)
MATTER_FACTORY, MATTER_FACTORY_SIZE = 0x3FF000, 0x15C
# A sector in use or full, and one marked empty; a node written.
SECTOR_HEAD = re.compile(rb"\0[\0\xff]{2}\0\xff{4}EF40\xff{8}")
WRITTEN = b"\0\0" + b"\xff" * 6 + b"KV40"
# Each setting known to hold something, by its key: what it holds, and whether
# a value of it names nobody.
PLACES: dict[bytes, tuple[str, Callable[[bytes], bool]]] = {
    b"wifi-ssid": ("a Wi-Fi network's name", stars), b"wifi-pass": ("a Wi-Fi password", stars),
    b"ssid": ("a Wi-Fi network's name", stars), b"pass": ("a Wi-Fi password", stars),
    b"apiKey": ("the owner's account key", nobody), b"app-apikey": ("the device's key", nobody),
    b"user": ("a name", lambda value: value == b"user"),
    b"secureCertSha256": ("the device's certificate", nobody),
}
# Kept as they are: the factory's credentials, encrypted, and the meter's
# measured table, whose bytes fall into any shape.
AS_THEY_ARE = {b"factory", b"elecCalibCoef"}
UNKNOWN = "something the tool does not know, at {:#x}"


def left(flash: bytes) -> Iterator[str]:
    """What the copy still holds, each named by what it is, never its value."""
    yield from _outside(flash)
    yield from _store(flash[slice(*STORE)])
    if any(True for _node in _nodes(flash[slice(*MATTER_STORE)])):
        yield "Matter's settings"
    record = flash[MATTER_FACTORY:MATTER_FACTORY + MATTER_FACTORY_SIZE]
    if record.strip(b"\xff"):
        # Its discriminator the SDK's own and its salt 0s, as nobody's is; its serial number.
        if record[8:12] != b"\0\x0f\0\0" or record[0x14:0x40].strip(b"A=") or not nobody(record[0x14C:]):
            yield "Matter's pairing code or serial number"


def _outside(flash: bytes) -> Iterator[str]:
    """What is in the flash beside its stores, its firmware and its factory
    record."""
    for at in range(0, APP - 33, 34):
        block = flash[at:at + 34]
        if block.strip(b"\xff") and crc16(block[:32]).to_bytes(2, "big") != block[32:]:
            yield UNKNOWN.format(at)
            break
    rest = bytearray(flash)
    known = [(0, APP - APP % 34), STORE, KEY, MATTER_STORE,
             (MATTER_FACTORY, MATTER_FACTORY + MATTER_FACTORY_SIZE),
             (FACTORY, FACTORY + 8 + int.from_bytes(flash[FACTORY + 4:FACTORY + 8], "little")
              if flash[FACTORY:FACTORY + 4] == b"TLV\0" else FACTORY)]
    header = b"".join(flash[at:at + 32] for at in range(APP_HEADER, DOWNLOAD, 34))
    if header[:4] == b"RBL\0":   # its size as its firmware counts it, without the CRC after each 32 bytes
        known += [(APP, APP + -(-int.from_bytes(header[84:88], "little") // 32) * 34), (APP_HEADER, DOWNLOAD)]
    if flash[DOWNLOAD:DOWNLOAD + 4] == b"RBL\0":
        known.append((DOWNLOAD, DOWNLOAD + 96 + int.from_bytes(flash[DOWNLOAD + 88:DOWNLOAD + 92], "little")))
    for start, end in known:
        rest[start:end] = b"\xff" * (min(end, len(rest)) - start)
    found = re.search(rb"[^\xff]", rest)
    if found:
        yield UNKNOWN.format(found.start())


def _nodes(store: bytes) -> Iterator[tuple[bytes, bytes] | None]:
    """Each value of a store, its sectors' nodes end to end; None for anything
    in it that is neither one written nor the erased flash after the last."""
    for start in range(0, len(store), SECTOR):
        sector, at = store[start:start + SECTOR], 20
        if sector.strip(b"\xff") and not SECTOR_HEAD.match(sector):
            yield None
            continue
        while sector[at:].strip(b"\xff"):
            if sector[at:at + 12] != WRITTEN:
                yield None
                break
            name_len, value_len = sector[at + 20], struct.unpack_from("<I", sector, at + 24)[0]
            name, end = at + 28, at + 28 + name_len + value_len
            yield sector[name:name + name_len], sector[name + name_len:end]
            at = end


def _store(store: bytes) -> Iterator[str]:
    """What the settings still hold."""
    for node in _nodes(store):
        if node is None:
            yield "a setting no longer in use"
            continue
        name, value = node
        if name not in RULES:
            yield "a setting the tool does not know"
        what, names_nobody = PLACES.get(name, ("", nobody))
        if what and not names_nobody(value):
            yield what
        if name not in AS_THEY_ARE:
            yield from left_in(value)

#!/usr/bin/env python3
"""The stock bootloader's FAL partition table on a BK7238 device: where its
bootloader installs an update from, read as the helper reads it
(firmware/helper/libretiny/src/layout_libretiny.c, read_table).

The bootloader (RT-Thread, FAL and rt_ota) keeps its table at the end of its
own binary: an entry of 64 bytes for each partition - "01PE", a name and a
flash device of 24 bytes each, the offset and length, and a CRC-32 of the 60
bytes before it. The bootloader is stored CRC-striped (32 bytes, then a CRC-16),
so its bytes are read raw from the flash and the stripes dropped. The 4 KiB
sector holding the entries is the table every write through the helper names,
by its SHA-256, as an Espressif partition table is (helper_protocol.py).

    python3 tools/beken/fal.py DUMP.bin
"""
from __future__ import annotations

import argparse
import hashlib
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.beken import layouts  # noqa: E402

SECTOR = 0x1000
BLOCK, STRIPED_BLOCK = 32, 34
MAGIC = b"01PE"
ENTRY = 64
# The bootloader's own partition, which holds the table: 0x10000 logical
# bytes, striped, so 0x11000 of the flash.
BOOTLOADER_END = 0x11000
# The partition the bootloader installs from: the table's name for what the
# stock firmware's own table calls "ota" (layouts.BEKEN_4M).
DOWNLOAD = "download"
# The partition the bootloader starts, which the helper runs from: the
# table's name for the stock table's "Application".
APP = "app"
# The flash device of the partitions stored striped, the app's among them
# (layout_libretiny.h's FAL_STRIPED_DEVICE).
STRIPED_DEVICE = "beken_onchip_crc"


class FalError(ValueError):
    """No table, a table not in one sector, or one that installs from
    elsewhere than the layout's download slot or keeps its app elsewhere than
    the layout's."""


def physical(logical: int) -> int:
    """Where a byte of a striped partition's own space is in the flash."""
    return logical // BLOCK * STRIPED_BLOCK + logical % BLOCK


@dataclass(frozen=True)
class Partition:
    name: str
    device: str
    offset: int
    length: int
    # Where its entry begins in the flash.
    at: int = 0

    def physical(self, offset: int = 0) -> int:
        """Where `offset` into the partition is in the flash: a partition on
        the CRC device counts in logical bytes, 34 of flash for every 32."""
        address = self.offset + offset
        return physical(address) if self.device == STRIPED_DEVICE else address


def entries(bootloader: bytes) -> dict[str, Partition]:
    """Every entry in the bootloader at the start of `bootloader`, a raw read
    of the flash from 0: those whose CRC-32 holds, by name."""
    logical = b"".join(bootloader[start:start + BLOCK]
                       for start in range(0, min(len(bootloader), BOOTLOADER_END) - BLOCK + 1, STRIPED_BLOCK))
    found = {}
    at = logical.find(MAGIC)
    while at >= 0:
        entry = logical[at:at + ENTRY]
        if len(entry) == ENTRY and zlib.crc32(entry[:60]) == int.from_bytes(entry[60:64], "little"):
            name = entry[4:28].split(b"\0")[0].decode("ascii", "replace")
            found[name] = Partition(name, entry[28:52].split(b"\0")[0].decode("ascii", "replace"),
                                    int.from_bytes(entry[52:56], "little"), int.from_bytes(entry[56:60], "little"),
                                    physical(at))
        at = logical.find(MAGIC, at + 1)
    return found


@dataclass(frozen=True)
class Table:
    partitions: dict[str, Partition]
    sector_at: int     # the sector holding every entry
    sha256: str        # that sector's, as the helper names it

    @property
    def download(self) -> tuple[int, int]:
        part = self.partitions[DOWNLOAD]
        return part.offset, part.length


def table(bootloader: bytes) -> Table:
    """The bootloader's table, as `bootloader` (a raw read of the flash from
    0, the bootloader's partition at least) holds it: one with no download
    partition, or entries in more than one sector, is none the helper writes
    under either."""
    found = entries(bootloader)
    if DOWNLOAD not in found:
        raise FalError("the bootloader holds no table with a download partition")
    sectors = {address // SECTOR * SECTOR for part in found.values() for address in (part.at, part.at + ENTRY - 1)}
    if len(sectors) != 1:
        raise FalError("the bootloader's table is not in one sector")
    (at,) = sectors
    return Table(found, at, hashlib.sha256(bootloader[at:at + SECTOR]).hexdigest())


def partition(layout: layouts.Layout, wanted: str) -> tuple[int, int]:
    """Where the layout's partition `wanted` is, as its stock firmware's table has it."""
    return next((start, length) for name, start, length in layout.partitions if name == wanted)


def download_slot(layout: layouts.Layout) -> tuple[int, int]:
    """Where the layout's download slot is, as its stock firmware's table has
    it: the partition its stock updater writes an update into."""
    return partition(layout, "ota")


def check(found: Table, layout: layouts.Layout) -> None:
    """Refuse a table whose bootloader installs from anywhere but the
    layout's download slot, which is all the helper writes, or keeps its app
    - where the helper runs from - anywhere but where the layout's begins, or
    past the start of that slot, which installing would then write over."""
    if found.download != download_slot(layout):
        start, length = found.download
        raise FalError(f"the bootloader installs from 0x{start:x}+0x{length:x}, not the download slot "
                       "this tool writes")
    app, start, end = found.partitions.get(APP), partition(layout, "Application")[0], download_slot(layout)[0]
    if app is None or app.device != STRIPED_DEVICE or app.physical() != start or app.physical(app.length) > end:
        where = "none" if app is None else f"{app.device} 0x{app.offset:x}+0x{app.length:x}"
        raise FalError(f"the bootloader's app partition is {where}, not one from 0x{start:x} ending by 0x{end:x}, "
                       "in front of the download slot")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("dump", type=Path)
    args = parser.parse_args(argv)
    try:
        found = table(args.dump.read_bytes()[:BOOTLOADER_END])
    except FalError as exc:
        print(exc)
        return 1
    for part in found.partitions.values():
        print(f"{part.name} {part.device} 0x{part.offset:x}+0x{part.length:x}")
    print(f"in the sector at 0x{found.sector_at:x}, SHA-256 {found.sha256}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

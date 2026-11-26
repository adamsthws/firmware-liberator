"""A device on Tasmota as Tasmota's Partition Wizard leaves it, for the tests
of a move from it: its partition table resized, and the sector at the top of
its flash, where a conversion kept the Sonoff identity
(tools/espressif/sonoff_identity.py), written over by its filesystem.

The Wizard is Tasmota's own extension (arendst/Tasmota,
tasmota/berry/extensions/Partition_Wizard/partition_wizard.be). On the table a
conversion writes, the identity's `sonoff` partition comes after the
filesystem, so the Wizard offers only "Resize FS to max", by those 4 KB: asked
to, it deletes every partition after the filesystem that is not an app and
grows the filesystem to the end of the flash. The filesystem is then the last
partition, and its "Resize FS" is offered: app0 shrinks by what the
filesystem gains, and the filesystem's start moves down, never into the
firmware in app0. The safeboot, the boot selection and the settings stay
where they were. The filesystem then covers the identity's sector, and
LittleFS writes there as soon as its blocks come round to it
(docs/espressif-research.md).

The attended suite's prep (["partition wizard", KB]) gives a saved device on
Tasmota this layout and sector (apply), the emulated device off.
"""

from __future__ import annotations

import struct
from pathlib import Path

from tools.autoflash import plans
from tools.espressif import layouts, sonoff_identity, tasmota_release

FLASH_SIZE = 0x400000
# What partition_core.be's is_spiffs takes for a filesystem: data, subtype 0x82.
FILESYSTEM = (1, 0x82)
# The Wizard's "Resize FS" leaves the filesystem's start on a 64 KB boundary
# past the firmware in app0 (get_max_fs_start_k), and takes no less than 64 KB.
FS_ALIGN = 0x10000


def resized(table: bytes, fs_size: int, app_end: int) -> bytes:
    """`table` as the Wizard leaves it: "Resize FS to max", the partitions
    after the filesystem deleted, then "Resize FS" to `fs_size`, which must
    start past `app_end`, where the firmware in app0 ends (the Wizard refuses
    otherwise, as here)."""
    rows = list(layouts.entries(table))
    last_fs = max(index for index, row in enumerate(rows) if row[1:3] == FILESYSTEM)
    rows = rows[:last_fs + 1] + [row for row in rows[last_fs + 1:] if row[1] == layouts.APP_TYPE]
    if len(rows) != last_fs + 1:
        raise ValueError("an app partition after the filesystem: the Wizard resizes nothing")
    label, kind, subtype, start, _, flags = rows[-1]
    rows[-1] = (label, kind, subtype, start, FLASH_SIZE - start, flags)
    app = rows[-2]
    lowest = -(-app_end // FS_ALIGN) * FS_ALIGN
    if not (app[1] == layouts.APP_TYPE and 0x10000 <= fs_size <= FLASH_SIZE - lowest):
        raise ValueError(f"the Wizard refuses a filesystem of {fs_size:#x} bytes here")
    delta = fs_size - rows[-1][4]
    rows[-2] = (*app[:4], app[4] - delta, app[5])
    rows[-1] = (label, kind, subtype, start - delta, fs_size, flags)
    return tasmota_release.partition_sector(rows)


def littlefs_block(text: bytes = b"# autoexec.be\nload('wizard_test.be')\n", follows: int = 0x4C) -> bytes:
    """One 4 KB block of a LittleFS file's data, as one larger than a block
    keeps it past its first: the block it follows (a CTZ skip-list's
    pointer), then the file's bytes, here `text` over and over."""
    head = struct.pack("<I", follows)
    body = (text * (sonoff_identity.SECTOR_SIZE // len(text) + 1))[:sonoff_identity.SECTOR_SIZE - len(head)]
    return head + body


def apply(flash_path: Path, fs_size: int) -> str:
    """The flash at `flash_path`, of a device on Tasmota, its table resized
    (resized) and its filesystem's start marked unformatted, as the Wizard
    does after "Resize FS" (partition_core.be's invalidate_spiffs), so that
    Tasmota formats it as it starts; and the identity's sector written over
    with a block of a file's data. What it did, in words."""
    flash = bytearray(flash_path.read_bytes())
    table = bytes(flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR])
    if not layouts.tasmota_layout(table):
        raise ValueError("the device is not on a Tasmota layout")
    app0 = next(row for row in layouts.entries(table) if row[3] == layouts.TASMOTA_APP0)
    app_end = app0[3] + plans.app_length(bytes(flash[app0[3]:app0[3] + app0[4]]))
    new = resized(table, fs_size, app_end)
    flash[plans.TABLE_ADDRESS:plans.TABLE_ADDRESS + plans.SECTOR] = new
    fs_start = layouts.entries(new)[-1][3]
    for block in (fs_start, fs_start + plans.SECTOR):
        flash[block] = 0
    at = sonoff_identity.SECTOR_AT
    flash[at:at + sonoff_identity.SECTOR_SIZE] = littlefs_block()
    flash_path.write_bytes(bytes(flash))
    return f"table {plans.sha256(new)}, filesystem at {fs_start:#x}, {fs_size // 1024} KB, over {at:#x}"

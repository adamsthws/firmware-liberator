"""The partition tables Sonoff's firmware comes on, and where each keeps things.

Every plan that writes a device's flash takes its
addresses from here, so a device laid out differently is one more entry, checked
by the same steps. A table not listed stops a run while the device can still go
back to Sonoff's firmware (installer.require_known_layout).
"""

from __future__ import annotations

import hashlib
import struct
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
TABLE_ENTRY_SIZE = 32
APP_TYPE = 0  # an entry's type: app, else data
SECTOR = 0x1000
# Where the table is read by everything the tool installs - Tasmota, ESPHome,
# the helper and ESPHome's bootloader, all built by ESP-IDF's default - and by
# Sonoff's own firmware but the BASICR4's (Layout.sonoff_table_at).
TABLE_AT = 0x8000
# Tasmota's layout, which every conversion to Tasmota writes (its table built
# and checked by tools/espressif/tasmota_release.py): the SHA-256
# of the table a conversion writes, the Sonoff identity's sector its own
# partition; of Tasmota's own, which devices converted before the identity was
# kept have; and where its settings, boot selection, safeboot and app are.
TASMOTA_TABLE_SHA256 = "32993d6fc6af861fff9686c15f4b53144e20ae3493a123f36f96ef1f0e79e93f"
TASMOTA_OFFICIAL_TABLE_SHA256 = "619e5a9b645198b25d04949997221f587776965dfd13cbceddf9862c53e655c1"
TASMOTA_TABLES = (TASMOTA_TABLE_SHA256, TASMOTA_OFFICIAL_TABLE_SHA256)
TASMOTA_NVS, TASMOTA_NVS_SIZE = 0x9000, 0x5000
TASMOTA_OTADATA = 0xE000
TASMOTA_SAFEBOOT = 0x10000
TASMOTA_APP0 = 0xE0000
# The most the helper (firmware/helper) may take of its slot, built for any chip:
# its image and what lies past it (routes/espressif/helper.TAIL: its Wi-Fi sector and
# the run's record) - room to run from Sonoff's ota_0 at 0x20000 in front of
# Tasmota's app at 0xE0000, and, from Tasmota's app0, to stay short of Sonoff's
# ota_1 (plans.onto_sonoff_layout).
HELPER_MOST = TASMOTA_APP0 - 0x20000


# Where a layout's table was read from a real device, for Seen.source: a real
# device's readout, as against a public dump's key.
READOUT = "readout"


@dataclass(frozen=True)
class Seen:
    """A layout's table as a real device holds it: the SHA-256 of its 4096-byte
    sector, and where that sector was read - the public dump of a device on it
    (its key in DUMPS in tools/espressif/emulator/public_dump.py), or a real
    device's readout (READOUT: its manifest's
    table_sha256). The table a layout pins and publishes is that sector byte for
    byte (update_firmware.py esp32 tables), never one built again from its
    entries: a list of them can lose what it does not say, as one that left out
    esp_secure_cert's encrypted flag made a BASICR4 table no real one has."""
    sha256: str
    source: str


@dataclass(frozen=True)
class Layout:
    key: str
    table_file: str      # as published in artifacts/
    table_sha256: str
    # The interim table a commit of a release before 4.0.0 left a device on
    # when it stopped part way: a device found on it is part way through such
    # a run (detect.KNOWN_STOCK_TABLES), which this release does not carry on.
    interim_sha256: str
    ota: tuple[int, int]
    slot_size: int
    nvs: int
    otadata: int
    phy: int
    # Likewise the temporary table such a release left a device leaving Tasmota
    # on, for a layout whose ota_0 the mover did not fit.
    temporary_sha256: str = ""
    # Where Sonoff's bootloader and firmware read the table: TABLE_AT, but for
    # firmware built to read it elsewhere (the BASICR4's). The installer copies
    # it to TABLE_AT before anything of the tool's starts, and the table stays
    # in both places until a conversion to Tasmota takes TABLE_AT's for its own.
    sonoff_table_at: int = TABLE_AT
    seen: Seen | None = None  # its table on a real device; tests/espressif/test_layouts.py holds each to it

    @property
    def low(self) -> int:
        """Where the first of what sits before ota_0 starts: the settings, but on
        a layout with partitions in front of them (the BASICR4's Matter ones)."""
        return min(offset for _, _, _, offset, _, _ in self.partitions() if offset < self.ota[0])

    @property
    def after_slots(self) -> tuple[tuple[str, int, int], ...]:
        """Its own partitions behind the app slots (label, offset, size): the
        BASICR4's fctry, the Matter SDK's factory data, where Tasmota's
        filesystem goes. Going back to Sonoff's firmware writes them back from
        the backup, as it does all in front of ota_0."""
        return tuple((label, offset, size) for label, kind, _, offset, size, _ in self.partitions()
                     if kind != APP_TYPE and offset >= self.ota[0])

    @property
    def nvs_size(self) -> int:
        return next(size for label, _, _, _, size, _ in self.partitions() if label == "nvs")

    @property
    def table(self) -> bytes:
        return (ROOT / self.table_file).read_bytes()

    def partitions(self, table: bytes | None = None) -> tuple[tuple[str, int, int, int, int, int], ...]:
        """Its table's entries, as tasmota_release.partition_tuple gives them."""
        return entries(self.table if table is None else table)


def entries(table: bytes) -> tuple[tuple[str, int, int, int, int, int], ...]:
    """A table's entries, as tasmota_release.partition_tuple gives them: label,
    type, subtype, offset, size and flags."""
    rows = []
    for at in range(0, len(table), TABLE_ENTRY_SIZE):
        if table[at:at + 2] != b"\xaa\x50":
            break
        offset, size = struct.unpack_from("<II", table, at + 4)
        flags = struct.unpack_from("<I", table, at + 28)[0]
        rows.append((table[at + 12:at + 28].split(b"\0", 1)[0].decode("ascii", "replace"), table[at + 2],
                     table[at + 3], offset, size, flags))
    return tuple(rows)


# What the moves from and back to Tasmota rely on in its table, where they
# write it, by (type, subtype, offset, size; None, any): its boot selection,
# its safeboot (the factory app), all the room in front of app0, so any
# safeboot that fits Tasmota's own layout fits it (plans.tasmota_under_helper
# writes one there), app0, where Tasmota's safeboot puts the helper, and its
# settings, which Tasmota's again are written as.
TASMOTA_RELIED_ON = ((1, 0x00, TASMOTA_OTADATA, 0x2000), (APP_TYPE, 0x00, TASMOTA_SAFEBOOT, TASMOTA_APP0 - TASMOTA_SAFEBOOT),
                     (APP_TYPE, 0x10, TASMOTA_APP0, None), (1, 0x02, TASMOTA_NVS, TASMOTA_NVS_SIZE))


def tasmota_layout(table: bytes) -> bool:
    """Whether `table`, a partition table's sector, is a Tasmota layout a move
    goes from and back to: Tasmota's own (TASMOTA_TABLES), or any other of a
    Tasmota with its safeboot that keeps what the moves rely on where
    Tasmota's does (TASMOTA_RELIED_ON). The rest of it is no matter: a move
    off it writes Sonoff's layout over all, table last, and Tasmota chosen
    again writes those alone."""
    if hashlib.sha256(table).hexdigest() in TASMOTA_TABLES:
        return True
    found = entries(table)
    return all(any((kind, subtype, offset) == (want[0], want[1], want[2]) and want[3] in (None, size)
                   for _, kind, subtype, offset, size, _ in found) for want in TASMOTA_RELIED_ON)


SONOFF_DUAL_OTA = Layout(
    "sonoff-dual-ota", "artifacts/sonoff-s60-partition-table.bin",
    "f63f66bbf23b9e291c7eb5dcf24be820190dacf4bf52af515d9664526a4f4daf",
    "cfb1e1c46fa209a6c1eada92123a02847ab8e72f67c0044afbcb1c29ead4c936",
    (0x20000, 0x210000), 0x1F0000, 0x9000, 0x1D000, 0x1F000,
    seen=Seen("f63f66bbf23b9e291c7eb5dcf24be820190dacf4bf52af515d9664526a4f4daf", "sonoff-s60"))
# As the S60's, but for the unused "reserve" entry it leaves out.
SONOFF_NSPANEL = Layout(
    "sonoff-nspanel", "artifacts/sonoff-nspanel-partition-table.bin",
    "3c6436bcbd529015fcb3fd98565b7753199910b3dba30c9d6ccce77d08e09d70",
    "c8d033c1da0f25fb2df05784e0a97986c8748f6907a644638fa03009ca1a26d6",
    (0x20000, 0x210000), 0x1F0000, 0x9000, 0x1D000, 0x1F000,
    seen=Seen("3c6436bcbd529015fcb3fd98565b7753199910b3dba30c9d6ccce77d08e09d70", "sonoff-nspanel"))
# A larger NVS, for its history of readings, and smaller app slots.
SONOFF_TH_ELITE = Layout(
    "sonoff-th-elite", "artifacts/sonoff-th-elite-partition-table.bin",
    "36d7dc76c5d2459ea174e48aaa19ff93dcb8130c43b124bba409d78b9c01c1b6",
    "0fc13093b8e5ea70ffd09aa04af510dad5b1aa0dece1f56e16abf4e809398865",
    (0x60000, 0x210000), 0x1A9000, 0x9000, 0x49000, 0x4B000,
    "ae0503897ebe1598242f35c51938f76d5fce70e651a88d2d2db3097eabbf1b19",
    seen=Seen("36d7dc76c5d2459ea174e48aaa19ff93dcb8130c43b124bba409d78b9c01c1b6", "sonoff-th-elite"))
# Espressif's Matter SDK's, read out of a real one: unused Matter partitions in
# front of the settings and after the slots, which are 0x1E0000 each, and its
# firmware and bootloader built to read the table at 0xC000.
SONOFF_BASICR4 = Layout(
    "sonoff-basicr4", "artifacts/sonoff-basicr4-partition-table.bin",
    "9f77593124a323cc4e5fad5e17a8197c67d3dca7b02ac3a51a6f16be5d421ac9",
    "c9e6552f73868ce6081ef942375762f5771d705a83d3a3987e4293ceef0038bd",
    (0x30000, 0x210000), 0x1E0000, 0x1C000, 0x2C000, 0x2E000,
    "487426198cec63faf7a3522600ecc7acb260047331909367f746175bf62aa4be", sonoff_table_at=0xC000,
    seen=Seen("9f77593124a323cc4e5fad5e17a8197c67d3dca7b02ac3a51a6f16be5d421ac9", READOUT))
ALL = (SONOFF_DUAL_OTA, SONOFF_NSPANEL, SONOFF_TH_ELITE, SONOFF_BASICR4)


def of(key: str) -> Layout:
    for layout in ALL:
        if layout.key == key:
            return layout
    raise ValueError(f"no such layout: {key}")


def by_table(sha256: str) -> Layout | None:
    return next((layout for layout in ALL if layout.table_sha256 == sha256), None)

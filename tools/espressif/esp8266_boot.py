"""The ESP8266's SDK system parameters, and the boot parameter heading them,
which boot_v1.7 reads to choose what it starts: what the helper's tool side
and the emulator's flash share.

Where they are depends on the flash: the size map in the header at 0x0 (its
byte 3's high nibble) gives the flash's size and user2's address (`layout`).
The parameters are kept twice, in the third and second sectors from the
end; the live copy is the first if the flag byte in the last sector is 0,
else the second (port.c's `sys_param_t.flag`). The boot parameter is the
live copy's first 8 bytes:

    byte 0    usr_bin:2, boot_status:1, to_qio:1
    byte 1    version:5, test_pass:1, test_start:1, enhance_boot_flag:1
    2..4      where boot.bin falls back to (24-bit little-endian)
    5..7      where it starts in enhanced mode

boot.bin starts, in enhanced mode (byte 1 bit 7 clear), bytes 5..7 if
boot_status is set, else 2..4; in normal mode the slot port.c's rule names
(`chosen`). An image that does not load is tried again, then the fallback
started (docs/espressif-research.md, seen in the emulator).
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

SECTOR = 0x1000
USER1 = 0x1000
# Each size map boot.bin knows: the flash's size and user2's address, user1
# being 0x1000 and user2 0x1000 past half the space the two share. As
# Espressif's ESP8266 Non-OS SDK User Manual (2A) gives them in its flash map
# for FOTA (map 2 is 1024 KB as 512+512, user2 at 0x81000; maps 5 and 6 are
# 1024+1024, user2 at 0x101000), and as ESP8266_RTOS_SDK's
# components/spi_flash/port/port.c tables them (s_v2_flash_bin_size_map_table,
# s_v2_flash_bin_map_table). Map 1 (256 KB) has no second slot; map 7 is none.
SIZE_MAPS = {0: (0x80000, 0x41000), 2: (0x100000, 0x81000), 3: (0x200000, 0x81000),
             4: (0x400000, 0x81000), 5: (0x200000, 0x101000), 6: (0x400000, 0x101000),
             8: (0x800000, 0x101000), 9: (0x1000000, 0x101000)}
# The station's MAC and the soft AP's name in each copy, as NONOS SDK 2.2
# lays them out.
PARAMS_STATION_MAC, PARAMS_AP_SSID = 0x492, 0xB4
# The boot parameter versions whose every choice has been seen: 7, Sonoff's
# boot_v1.7's. port.c treats others otherwise (4, and 2 and 0x1f as it
# writes), and a boot.bin not seen may too: refused, not guessed. 1.3 to
# 1.6 were seen only with the two settings the stock updater and the
# installer write (UPDATERS: user1, user2), so only those are read of them.
VERSIONS_SEEN = (7,)
# Byte 0's low three bits as the stock updater and the installer leave them
# (normal): usr_bin 0 or 1, boot_status set.
UPDATERS = (4, 5)
# What precedes the version in the line boot.bin prints as it starts.
BOOT_VERSION = b"2nd boot version : "
# The boot.bins the probe was run on, each by the version string it prints
# and the SHA-256 of its sector 0 as flashed (the image, erased to 4096
# bytes) with header bytes 2-3 zeroed (flash mode, size and frequency, set
# per device), and the version number each keeps in its boot parameter.
# Each read the probe in enhanced mode and started the high link, with the
# helper at user1 and at user2, on a 1 MB flash, size map 2
# (docs/espressif-research.md, "Probing an unknown boot.bin"). Sonoff's
# boot.bin is 1.7's. boot_v1.2 is not here: it keeps the slot in the
# parameter's whole low nibble, refuses the probe's ("error user bin flag")
# and starts nothing. A boot.bin not listed gets option A, which writes no
# boot parameter.
PROBE_TESTED = {
    ("1.3(b3)", "9917369e94f108aebb3b537dde979cff7209f8fe3d6aca6a7ee45bed9ff20821"): 3,
    ("1.4(b1)", "ea13a9c46fb1c986292aafba1199b15f5cfd5976aa1d3649af6caf29b9399d6c"): 4,
    ("1.5", "028ad72117adc8ebc7b6c8bb891b8a8d56096430e1f1d9c4267356a842ba6f92"): 5,
    ("1.6", "a0aa2ad9027d24235d2cd50b19f387c072d1e2f63126c4ad976aeaa4324f3063"): 6,
    ("1.7(5d6f877)", "3909e8ac07ed53f732fec531e77182ba570f17cc196dbb552bf4d70c4fb716d7"): 7,
}
# The one layout the probe was run on: size map 2, 1 MB, user2 at 0x81000.
# Another moves user2 and the parameters, and was not tried.
PROBE_SIZE_MAP = 2


@dataclass(frozen=True)
class Layout:
    """A flash's layout under boot.bin: its size, user2's address, the two
    parameter copies and the flag sector (port.c: flash_size / 4096 - 3),
    and below them the radio's init data, Espressif's esp_init_data_default,
    which the SDK reads."""
    size: int
    user2: int

    @property
    def params(self) -> tuple[int, int]:
        return self.size - 3 * SECTOR, self.size - 2 * SECTOR

    @property
    def flag(self) -> int:
        return self.size - SECTOR

    @property
    def init_data(self) -> int:
        return self.size - 4 * SECTOR

    @property
    def size_map(self) -> int:
        """The size map that names it (SIZE_MAPS), each a layout of its own."""
        return next(number for number, named in SIZE_MAPS.items() if named == (self.size, self.user2))


def layout_of(size_map: int) -> Layout:
    """The layout size map `size_map` names, refused if boot.bin has none."""
    if size_map not in SIZE_MAPS:
        raise ValueError(f"flash size map {size_map}: not one with two user slots")
    return Layout(*SIZE_MAPS[size_map])


def layout(flash: bytes) -> Layout:
    """`flash`'s layout, from the size map its header at 0x0 names."""
    if flash[:1] != b"\xe9":
        raise ValueError("no boot loader at 0x0 to name the flash's size map")
    return layout_of(flash[3] >> 4)


def live_params(flash: bytes) -> int:
    """Where the SDK's live system parameters are."""
    at = layout(flash)
    return at.params[0] if flash[at.flag] == 0 else at.params[1]


def other_params(flash: bytes) -> int:
    """The copy a change is written to before the flag names it."""
    first, second = layout(flash).params
    return second if live_params(flash) == first else first


@dataclass(frozen=True)
class Choice:
    """What boot.bin starts: `start`, and `back` if that will not load (in
    enhanced mode; in normal mode the other user slot)."""
    enhanced: bool
    start: int
    back: int


def chosen(param: bytes, at: Layout) -> Choice:
    """The boot parameter's choice on a flash laid out as `at`, as boot_v1.7
    makes it (test mode aside). In normal mode, port.c's rule
    (esp_get_updated_partition_table_addr): usr_bin 1 starts user1 unless
    boot_status is set; any other usr_bin starts user1 if it is. One of the
    BASE_VERSIONS before 1.7's is read only as the stock updater and the
    installer write it (UPDATERS)."""
    b0, b1 = param[0], param[1]
    version = b1 & 0x1F
    written = version in BASE_VERSIONS and b1 & 0x80 and b0 & 7 in UPDATERS
    if version not in VERSIONS_SEEN and not written:
        raise ValueError(f"boot parameter version {version}: boot.bin's choice is known only for "
                         f"{', '.join(map(str, VERSIONS_SEEN))}")
    status = bool(b0 & 4)
    if not b1 & 0x80:
        named, fallback = int.from_bytes(param[5:8], "little"), int.from_bytes(param[2:5], "little")
        return Choice(True, named if status else fallback, fallback)
    user1 = not status if b0 & 3 == 1 else status
    return Choice(False, USER1 if user1 else at.user2, at.user2 if user1 else USER1)


def enhanced(param: bytes, start: int, back: int) -> bytes:
    """`param` set to start `start`, falling back to `back`, as
    system_restart_enhance sets it: byte 1 bit 7 cleared, byte 0 bit 2 set."""
    if not (0 <= start < 1 << 24 and 0 <= back < 1 << 24):
        raise ValueError("a boot address is 24 bits")
    out = bytearray(param[:8])
    out[0] |= 0x04
    out[1] &= 0x7F
    out[2:5] = back.to_bytes(3, "little")
    out[5:8] = start.to_bytes(3, "little")
    return bytes(out) + param[8:]


# The versions a boot parameter is written in, by the form each reads it in,
# as the helper's layout_esp8266.c (boot_form) writes them: boot_v1.2's (2,
# and 0x1f, which the SDK also writes), the slot in byte 0's whole low
# nibble; and those the probe was run on (PROBE_TESTED), in the layout at the
# top of this module.
V12_VERSIONS = (2, 0x1F)
BASE_VERSIONS = (3, 4, 5, 6, 7)


def normal(param: bytes, user2: bool) -> bytes:
    """`param` set to start user1, or user2, in normal mode, in the form its
    own version reads, which it keeps: boot_v1.2's slot nibble, 0 or 1; for
    3 to 7, usr_bin 0 or 1 with boot_status set and enhanced mode off, as the
    stock updater leaves it, which each of them reads alike (port.c's rule
    for version 4 differs only with neither set). Any other version is
    refused: what its boot.bin would read is not known."""
    version = param[1] & 0x1F
    out = bytearray(param[:8])
    if version in V12_VERSIONS:
        out[0] = (out[0] & 0xF0) | (1 if user2 else 0)
    elif version in BASE_VERSIONS:
        out[0] = (out[0] & ~7 & 0xFF) | (5 if user2 else 4)
        out[1] |= 0x80
    else:
        raise ValueError(f"boot parameter version {version}: its normal mode is known only for "
                         f"{', '.join(map(str, sorted((*V12_VERSIONS, *BASE_VERSIONS))))}")
    return bytes(out) + param[8:]


def start_plan(sector0: bytes, param: bytes) -> str:
    """How a conversion starts on the boot.bin in `sector0` whose live boot
    parameter is `param`: "probe" where that boot.bin is one the probe was
    run on and the parameter carries its version number, else "option-a"
    (a version not tested, boot_v1.2, no readable version)."""
    if len(sector0) != SECTOR or sector0[0] != 0xE9 or sector0[3] >> 4 != PROBE_SIZE_MAP:
        return "option-a"
    version = PROBE_TESTED.get((boot_version(sector0), sector_hash(sector0)))
    return "probe" if version is not None and param[1] & 0x1F == version else "option-a"


def sector_hash(sector0: bytes) -> str:
    """The SHA-256 PROBE_TESTED knows a boot.bin by: its sector 0 with header
    bytes 2-3 (flash mode, size and frequency) zeroed."""
    masked = bytearray(sector0)
    masked[2:4] = b"\0\0"
    return hashlib.sha256(masked).hexdigest()


def probe(sector0: bytes, param: bytes, current: int, high: int, at: Layout) -> bytes:
    """The probe of an unknown boot.bin's enhanced mode: `param` set so that
    read in enhanced mode it starts `high`, falling back to `current`, and
    read in normal mode it names `current`'s user slot. Either reading
    starts a helper; which link comes up says which mode it read
    (`probe_outcome`). Refused unless `start_plan` says to probe: its
    version number stays the boot.bin's own, which a boot.bin up to 1.6 that
    finds another rewrites to its own and user1 before it starts anything."""
    if start_plan(sector0, param) != "probe":
        raise ValueError(f"boot.bin {boot_version(sector0) or '(no version)'} with a parameter of version "
                         f"{param[1] & 0x1F}: not one the probe was run on")
    if at != layout_of(PROBE_SIZE_MAP):
        raise ValueError(f"a {at.size // 0x100000} MB layout, user2 at 0x{at.user2:x}: the probe was tried on "
                         f"size map {PROBE_SIZE_MAP} alone")
    if current not in (USER1, at.user2):
        raise ValueError("the probe falls back to the helper where it runs: user1 or user2")
    if not SECTOR <= high < at.params[0]:
        raise ValueError(f"the high link 0x{high:x} is outside the flash's apps: past boot.bin's "
                         f"sector, before the parameters at 0x{at.params[0]:x}")
    out = bytearray(enhanced(param, high, current)[:8])
    out[0] = (out[0] & ~3 & 0xFF) | (1 if current == at.user2 else 0)
    return bytes(out) + param[8:]


def probe_outcome(started: int, current: int, high: int) -> bool:
    """Whether the probe found enhanced mode: True if the helper came up at
    `high`, False if at `current`. Anything else is a boot.bin that read the
    probe a third way, and the probe is not safe on it."""
    if started not in (current, high):
        raise ValueError(f"the probe started 0x{started:x}, neither the helper's link 0x{current:x} "
                         f"nor 0x{high:x}: a boot.bin it is not safe on")
    return started == high


def boot_version(sector0: bytes) -> str | None:
    """The version boot.bin prints as it starts ("2nd boot version : 1.7(5d6f877)"),
    read from its image in sector 0, the whole 4096 bytes of it; None if it
    holds none, ended by its newline within the sector."""
    if len(sector0) != SECTOR:
        return None
    at = sector0.find(BOOT_VERSION)
    end = sector0.find(b"\n", at + len(BOOT_VERSION)) if at >= 0 else -1
    if end < 0:
        return None
    return sector0[at + len(BOOT_VERSION):end].decode("ascii", "replace").strip()

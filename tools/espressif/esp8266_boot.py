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
# The boot parameter versions whose choice has been seen: 7, Sonoff's
# boot_v1.7's. port.c treats others otherwise (4, and 2 and 0x1f as it
# writes), and a boot.bin not seen may too: refused, not guessed.
VERSIONS_SEEN = (7,)


@dataclass(frozen=True)
class Layout:
    """A flash's layout under boot.bin: its size, user2's address, the two
    parameter copies and the flag sector (port.c: flash_size / 4096 - 3)."""
    size: int
    user2: int

    @property
    def params(self) -> tuple[int, int]:
        return self.size - 3 * SECTOR, self.size - 2 * SECTOR

    @property
    def flag(self) -> int:
        return self.size - SECTOR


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
    boot_status is set; any other usr_bin starts user1 if it is."""
    b0, b1 = param[0], param[1]
    version = b1 & 0x1F
    if version not in VERSIONS_SEEN:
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


def normal(param: bytes, user2: bool) -> bytes:
    """`param` set to start user1, or user2, in normal mode, as the stock
    updater leaves it: usr_bin 0 or 1, boot_status set."""
    out = bytearray(param[:8])
    out[0] = (out[0] & ~7 & 0xFF) | (5 if user2 else 4)
    out[1] |= 0x80
    return bytes(out) + param[8:]

"""Sonoff's chip seal on an ESP8266 (docs/espressif-research.md, "The chip seal
(ESP8266)"): the sector at AT whose bytes at OFFSETS hold, high byte first,
the chip id XOR the flash chip's JEDEC id. Sonoff's firmware on the S20 spins
at start where it does not match the chip it runs on, so a backup goes back
only onto the chip it was read from.

Which flash chip a seal was made with is read one way (flash_id): its word
XOR the chip id, a JEDEC id whose capacity byte is the flash's size or more:
the chip a flash is on may be larger than the flash is laid out for. The
emulator's flash builder makes the seal again for its emulated chip
(tools/espressif/emulator/esp8266/flash.py, chip_sealed), and a readout's
scrub for the made-up MAC's chip with the device's own flash chip
(esp8266_scrub.py), each with with_word: a scrubbed copy is sealed for a
chip that is no real device's, so it starts Sonoff's firmware on that chip
alone (flash.py sealed_for says which).
"""

from __future__ import annotations

AT = 0xF8000
OFFSETS = (7, 170, 0x6A4, 0x6AD)
# The capacity byte of the largest flash chip an ESP8266 is laid out for,
# 16 MB, log2 of its size (esp8266_boot.SIZE_MAPS): past it a word holds no id.
CAPACITY_MOST = 24


def word(sector: bytes) -> int:
    """The word a seal sector holds, chip id XOR flash id."""
    return int.from_bytes(bytes(sector[at] for at in OFFSETS), "big")


def chip_id(mac: str) -> int:
    """The chip id an ESP8266 reports (system_get_chip_id): its OTP MAC's last
    three bytes, the MAC as 12:34:56:ab:cd:ef."""
    return int.from_bytes(bytes.fromhex(mac.replace(":", "").replace("-", ""))[3:6], "big")


def flash_id(sector: bytes, chip: int, size: int) -> int | None:
    """The flash chip's JEDEC id the seal sector holds for chip id `chip`,
    on a flash laid out for `size` bytes; None where the word holds none for
    it - it is 0 or erased, or what it holds with `chip` is no flash chip that
    large (its capacity byte, the third, is below log2 of `size` or past
    CAPACITY_MOST)."""
    value = word(sector)
    if value in (0, 0xFFFFFFFF):
        return None
    found = value ^ chip
    return found if (size - 1).bit_length() <= found >> 16 <= CAPACITY_MOST else None


def binds(sector: bytes, chip: int, flash: int) -> bool:
    """Whether the seal sector was made for this chip id and flash id."""
    return word(sector) == chip ^ flash


def erased(sector: bytes) -> bool:
    """Whether the seal sector holds no seal: all of it erased, as on the
    public flashes of devices that never had one. One whose word alone is
    erased held something, so is not."""
    return sector == b"\xff" * 0x1000


def with_word(sector: bytes, value: int) -> bytes:
    """The seal sector `sector` holding `value` (chip id XOR flash id, or 0)
    at OFFSETS, the rest of it - the factory's filler - kept."""
    out = bytearray(sector)
    for at, byte in zip(OFFSETS, value.to_bytes(4, "big")):
        out[at] = byte
    return bytes(out)


def sealed(chip: int, flash: int) -> bytes:
    """A seal sector made for this chip id and flash id: the word at OFFSETS,
    the rest erased. Sonoff's firmware reads the word alone: such a sector,
    the S26R2's filler gone, starts the S20's 3.8.2 in the emulator as the
    factory's does (docs/espressif-research.md, "Keeping the identity on an
    ESP8266")."""
    return with_word(b"\xff" * 0x1000, chip ^ flash)

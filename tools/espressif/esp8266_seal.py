"""Sonoff's chip seal on an ESP8266 (docs/espressif-research.md, "The chip seal
(ESP8266)"): the sector at AT whose bytes at OFFSETS hold, high byte first,
the chip id XOR the flash chip's JEDEC id. Sonoff's firmware on the S20 spins
at start where it does not match the chip it runs on, so a backup goes back
only onto the chip it was read from.

The emulator's flash builder makes the seal for its emulated chip
(tools/espressif/emulator/esp8266/flash.py, chip_sealed), and a readout's
scrub for a made-up one (esp8266_scrub.py), each with with_word.
"""

from __future__ import annotations

AT = 0xF8000
OFFSETS = (7, 170, 0x6A4, 0x6AD)


def word(sector: bytes) -> int:
    """The word a seal sector holds, chip id XOR flash id."""
    return int.from_bytes(bytes(sector[at] for at in OFFSETS), "big")


def chip_id(mac: str) -> int:
    """The chip id an ESP8266 reports (system_get_chip_id): its OTP MAC's last
    three bytes, the MAC as 12:34:56:ab:cd:ef."""
    return int.from_bytes(bytes.fromhex(mac.replace(":", "").replace("-", ""))[3:6], "big")


def binds(sector: bytes, chip: int, flash: int) -> bool:
    """Whether the seal sector was made for this chip id and flash id."""
    return word(sector) == chip ^ flash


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

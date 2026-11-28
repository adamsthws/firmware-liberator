"""Sonoff's chip seal on an ESP8266 (docs/espressif-research.md, "The chip seal
(ESP8266)"): the sector at AT whose bytes at OFFSETS hold, high byte first,
the chip id XOR the flash chip's JEDEC id. Sonoff's firmware on the S20 spins
at start where it does not match the chip it runs on, so a backup goes back
only onto the chip it was read from.

The emulator's flash builder makes the seal for its emulated chip
(tools/espressif/emulator/esp8266/flash.py, chip_sealed).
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

#!/usr/bin/env python3
"""The flash an emulated ESP8266 Sonoff boots, built at run time from files
others publish: no Sonoff firmware, and no dump, is in this repository.

    python3 tools/espressif/emulator/esp8266/flash.py [OUT]

OUT (default captures/emulation/esp8266/flash.bin) is a Sonoff S26's whole
1 MB flash as it would be on 3.8.2: a public dump of a real S26 (its boot.bin,
its stores, its radio calibration, its SDK parameters), with the 3.8.2 app
for its model written over its user1 slot. Both come from FlashDumps, pinned
by hash, the same repository and commit public_dump.py's ESP32 dumps come
from. There is no public S20 dump yet; the S26's firmware is the same build
family (3.8.2, another model string: PSF-B01-GL, which its stores name).

The donor is a stranger's device, so what identifies it is replaced before
the flash is written: the MAC its SDK parameters hold (the one the firmware
puts on the air, 0xFD000 and 0xFE000) and the access-point name made from it
(ESP_XXXXXX), wherever they are in the flash, by a made-up MAC as
public_dump.py's donors get. Its own stores (0x78000 up: Wi-Fi, device id,
key) are kept encrypted by its firmware and left as they are until that is
decoded; nothing of this device reaches a network before then.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.autoflash import records  # noqa: E402
from tools.espressif.emulator import public_dump  # noqa: E402

FLASH_DUMPS = f"https://raw.githubusercontent.com/openshwprojects/FlashDumps/{public_dump.COMMIT}/IoT/ESP8266"
OUT = records.CAPTURES / "emulation" / "esp8266" / "flash.bin"
FLASH_SIZE = 0x100000
# A 1 MB flash, map 2 ("512+512"): boot.bin, then user1, at most 0x73000
# (the stock updater's limit, docs/espressif-research.md "The update path").
USER1, SLOT_LIMIT = 0x1000, 0x73000
# The SDK's system parameters, two copies and the flag choosing between them
# (sector 0xFF000's first byte: 0 the first, else the second); the station's
# MAC and the soft AP's name in each, as NONOS SDK 2.2 lays them out.
PARAMS, PARAMS_FLAG = (0xFD000, 0xFE000), 0xFF000
PARAMS_STATION_MAC, PARAMS_AP_SSID = 0x492, 0xB4
AP_SSID = re.compile(rb"ESP_([0-9A-F]{6})\0")
MADE_UP_NUMBER = 5    # public_dump.py's donors are 1-4


@dataclass(frozen=True)
class Published:
    """A file someone publishes, fetched once and checked (public_dump.fetched)."""
    file: str
    sha256: str
    url: str


DONOR = Published("Sonoff_S26.bin", "8ce784a3f2ef3cb938aa8c94e063c891b11f0d8401908c1574943b9812fe9698",
                  f"{FLASH_DUMPS}/Sonoff_S26.bin")
# The app Sonoff publishes for the S26 and the Basic R2 (FWSW-0185), 3.8.2,
# linked for user1. Sonoff's S20 build of 3.8.2 is another file, built the
# same day for other models (PSA-B01-GL, ITA-GZ1-GL).
STOCK_USER1 = Published("SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2_user1.bin",
                        "25fdaaf6fe8449f5fc501c0bf43901d3189ea0accd4473000e84f0380efe8126",
                        f"{public_dump.OTA_FIRMWARE}/SONOFF_Basic-R2-S26_(FWSW-0185)_ESP8266_v3.8.2_user1.bin")


def made_up_mac(number: int = MADE_UP_NUMBER) -> bytes:
    """A MAC nobody's, as public_dump.py's (locally administered)."""
    return bytes.fromhex(public_dump.Dump("", "", number).mac.replace(":", ""))


def live_params(flash: bytes) -> int:
    """Where the SDK's live system parameters are."""
    return PARAMS[0] if flash[PARAMS_FLAG] == 0 else PARAMS[1]


def donor_mac(flash: bytes) -> bytes:
    """The donor's MAC, read from its SDK parameters, and checked against the
    access point's name the SDK made from it."""
    at = live_params(flash)
    mac = flash[at + PARAMS_STATION_MAC:at + PARAMS_STATION_MAC + 6]
    name = AP_SSID.match(flash, at + PARAMS_AP_SSID)
    if mac[0] & 1 or not name or bytes.fromhex(name.group(1).decode()) != mac[3:]:
        raise SystemExit("the donor's SDK parameters are not where flash.py expects them: not anonymised")
    return mac


def anonymised(flash: bytes, mac: bytes) -> bytes:
    """The donor's MAC, the soft AP's (its first byte with the local bit), and
    the access point's name from it, replaced by `mac`'s throughout."""
    old = donor_mac(flash)
    out = bytes(flash)
    for before, after in ((old, mac), (bytes([old[0] | 2]) + old[1:], bytes([mac[0] | 2]) + mac[1:]),
                          (f"ESP_{old[3:].hex().upper()}".encode(), f"ESP_{mac[3:].hex().upper()}".encode())):
        out = out.replace(before, after)
    return out


def built(donor: bytes, user1: bytes, mac: bytes | None = None) -> bytes:
    """The donor's flash with `user1` in its user1 slot, the rest of the slot
    erased, and its identity made up."""
    if len(donor) != FLASH_SIZE:
        raise SystemExit(f"the donor is {len(donor)} bytes, not a 1 MB flash")
    if not user1.startswith(b"\xea") or len(user1) > SLOT_LIMIT:
        raise SystemExit("not an app for user1: an ea image of at most 0x73000 bytes")
    flash = bytearray(donor)
    flash[USER1:USER1 + SLOT_LIMIT] = b"\xff" * SLOT_LIMIT
    flash[USER1:USER1 + len(user1)] = user1
    return anonymised(bytes(flash), mac or made_up_mac())


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if len(args) > 1:
        print(__doc__, file=sys.stderr)
        return 2
    out = Path(args[0]) if args else OUT
    flash = built(public_dump.fetched(DONOR), public_dump.fetched(STOCK_USER1))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(flash)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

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

The donor is a stranger's device, so what identifies it is made up before
the flash is written, as public_dump.py's donors are:

- the MAC its SDK parameters hold (the one the firmware puts on the air,
  0xFD000 and 0xFE000) and the access-point name made from it (ESP_XXXXXX),
  wherever they are in the flash;
- in its factory record (stores.py): its device id, its key, its MACs;
- in its settings: its LAN key, and its own network's name, made from its
  device id.

Its settings are given the emulator's home Wi-Fi (public_dump.HOME_WIFI) and
eWeLink's dispatch address (rewrite_nvs.DISPATCH), so it starts as a device
paired and online would, not waiting to be paired. A copy of anything it
replaced left anywhere in the flash stops it: rather no flash than a real
identity.

    python3 tools/espressif/emulator/esp8266/flash.py --home-wifi

prints that home Wi-Fi, its name and password a line each, for the
emulator's access point.
"""

from __future__ import annotations

import re
import sys
from dataclasses import dataclass
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT))

from tools.autoflash import records  # noqa: E402
from tools.espressif.emulator import public_dump, rewrite_nvs  # noqa: E402
from tools.espressif.emulator.esp8266 import stores  # noqa: E402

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
    return bytes.fromhex(made_up(number).mac.replace(":", ""))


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


def made_up(number: int = MADE_UP_NUMBER) -> public_dump.Dump:
    """The identity the test flash goes by: public_dump.py's shape."""
    return public_dump.Dump("", "", number)


def with_stores(flash: bytes, app: bytes, identity: public_dump.Dump) -> bytes:
    """The donor's stores with its identity made up, the home Wi-Fi and the
    dispatch address in its settings: both copies of each, as the firmware
    writes them."""
    key = stores.find_key(app, flash[stores.SETTINGS[0]:stores.SETTINGS[0] + stores.SECTOR])
    settings = stores.read(flash[stores.SETTINGS[0]:stores.SETTINGS[0] + stores.SECTOR], key)
    factory = stores.read(flash[stores.FACTORY[0]:stores.FACTORY[0] + stores.SECTOR], key)
    # The MACs as the donor writes them (its case), the soft AP's with the local bit.
    mac = identity.mac.upper() if factory["sta_mac"].isupper() else identity.mac
    ap_mac = f"{int(mac[:2], 16) | 2:02{'X' if mac.isupper() else 'x'}}{mac[2:]}"
    deviceid = factory["deviceid"]
    replaced = {deviceid: identity.deviceid, factory["factory_apikey"]: identity.apikey,
                factory["sta_mac"]: mac, factory["sap_mac"]: ap_mac, settings["lanPwd"]: identity.apikey}
    factory = {k: replaced.get(v, v) if isinstance(v, str) else v for k, v in factory.items()}
    # Its own network's name is made from its device id (ITEAD-<deviceid>).
    settings = {k: v.replace(deviceid, identity.deviceid) if isinstance(v, str) else v for k, v in settings.items()}
    settings.update(staSsid=public_dump.HOME_WIFI[0], staPwd=public_dump.HOME_WIFI[1], lanPwd=identity.apikey,
                    distorHost=rewrite_nvs.DISPATCH[0], distorPort=rewrite_nvs.DISPATCH[1])
    out = bytearray(flash)
    for at in stores.SETTINGS:
        out[at:at + stores.SECTOR] = stores.written(settings, key)
    for at in stores.FACTORY:
        out[at:at + stores.SECTOR] = stores.written(factory, key)
    for old in replaced:
        if old.encode() in out or old.encode().hex().encode() in out:
            raise SystemExit("a copy of the donor's identity is left in the flash: not written")
    return bytes(out)


def built(donor: bytes, user1: bytes, identity: public_dump.Dump | None = None) -> bytes:
    """The donor's flash with `user1` in its user1 slot, the rest of the slot
    erased, its identity made up and its home Wi-Fi the emulator's."""
    identity = identity or made_up()
    if len(donor) != FLASH_SIZE:
        raise SystemExit(f"the donor is {len(donor)} bytes, not a 1 MB flash")
    if not user1.startswith(b"\xea") or len(user1) > SLOT_LIMIT:
        raise SystemExit("not an app for user1: an ea image of at most 0x73000 bytes")
    flash = bytearray(donor)
    flash[USER1:USER1 + SLOT_LIMIT] = b"\xff" * SLOT_LIMIT
    flash[USER1:USER1 + len(user1)] = user1
    return with_stores(anonymised(bytes(flash), bytes.fromhex(identity.mac.replace(":", ""))), user1, identity)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["--home-wifi"]:
        print("\n".join(public_dump.HOME_WIFI))
        return 0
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

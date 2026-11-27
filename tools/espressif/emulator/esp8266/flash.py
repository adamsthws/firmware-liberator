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
- in its settings: its LAN key, the account it is paired to (account_key),
  and its own network's name, made from its device id.

Its settings are given the emulator's home Wi-Fi (public_dump.HOME_WIFI) and
eWeLink's dispatch address (rewrite_nvs.DISPATCH), so it starts as a device
paired and online would, not waiting to be paired. A copy of anything it
replaced left anywhere in the flash stops it: rather no flash than a real
identity.

    python3 tools/espressif/emulator/esp8266/flash.py --trust-ca CA [OUT]

makes it the local stub's device instead (tools/ewelink/stub_cloud): it
trusts CA, an RSA one of make_ca.py's, in place of eWeLink's, and dials the
stub's dispatch name (make_ca.DISP_HOST).

    python3 tools/espressif/emulator/esp8266/flash.py --home-wifi

prints that home Wi-Fi, its name and password a line each, for the
emulator's access point.

    python3 tools/espressif/emulator/esp8266/flash.py --stub-device FLASH

prints FLASH's device as the stub's account holds it (stub_device), JSON;
it exits NO_SONOFF_APP when FLASH holds no Sonoff app to read it from.
"""

from __future__ import annotations

import base64
import json
import re
import struct
import sys
import zlib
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
# The CA 3.8.2 trusts: its name in 32 bytes, its length (u16), then its DER in
# a slot that size, in the app; and the firmware's copy of the three, in a
# sector of its own (docs/espressif-research.md "The stock firmware").
CA_NAME = b"ca-17727.cer".ljust(32, b"\0")
CA_SECTOR = 0x7F000
PEM = re.compile(rb"-----BEGIN CERTIFICATE-----(.+?)-----END CERTIFICATE-----", re.S)
# --stub-device's exit status for a flash with no Sonoff app (esp8266-emu.sh's
# device step reads it): one already converted, say, which has no record.
NO_SONOFF_APP = 3
# The local stub's dispatch name, as tools/ewelink/stub_cloud/make_ca.py's
# DISP_HOST (which needs a package this does not), and its port.
STUB_DISPATCH = ("disp.autoflash-stub.test", 443)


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


def sealed(app: bytes) -> bytes:
    """`app` with its last word the CRC-32 the SDK's tools end a user1 or
    user2 file with (gen_appbin.py, pack_fw.py's esp8266_crc32)."""
    crc = zlib.crc32(app[:-4])
    return app[:-4] + struct.pack("<I", crc ^ 0xFFFFFFFF if crc & 0x80000000 else crc + 1)


def ca_der(ca_pem: bytes) -> bytes:
    """The DER of the one certificate in `ca_pem`, refused if it is eWeLink's."""
    found = PEM.findall(ca_pem)
    if len(found) != 1:
        raise SystemExit("the CA to trust is not one PEM certificate")
    der = base64.b64decode(b"".join(found[0].split()))
    if b"coolkit" in der.lower():
        raise SystemExit("the CA to trust is eWeLink's (coolkit); expected the stub's own")
    return der


def trusting(app: bytes, ca_pem: bytes) -> bytes:
    """The stock `app` trusting `ca_pem`'s CA in place of eWeLink's, in its
    slot, the rest of the slot zeroed, the app sealed again."""
    der = ca_der(ca_pem)
    at = app.find(CA_NAME)
    if at < 0 or app.find(CA_NAME, at + 1) >= 0:
        raise SystemExit("the app does not hold one ca-17727.cer: not a 3.8.2 this knows")
    slot = struct.unpack_from("<H", app, at + 32)[0]
    if b"coolkit" not in app[at + 34:at + 34 + slot].lower():
        raise SystemExit("the app's ca-17727.cer is not eWeLink's CA: not a 3.8.2 this knows")
    if len(der) > slot:
        raise SystemExit(f"the CA is {len(der)} bytes, more than the app's {slot}-byte slot (make_ca.py --rsa)")
    out = bytearray(app)
    out[at + 32:at + 34 + slot] = struct.pack("<H", len(der)) + der.ljust(slot, b"\0")
    return sealed(bytes(out))


def ca_sector(app: bytes) -> bytes:
    """The sector the firmware keeps its copy of the CA it trusts in, as it
    writes it from `app`: the name, the length, the DER, padded to a word."""
    at = app.find(CA_NAME)
    record = app[at:at + 34 + struct.unpack_from("<H", app, at + 32)[0]]
    record += b"\0" * (-len(record) % 4)
    return record.ljust(stores.SECTOR, b"\xff")


def account_key(identity: public_dump.Dump) -> str:
    """The key of the made-up account the test flash is paired to (its
    settings' userApikey). Not the device's own, as public_dump.py's ESP32
    accounts are: eWeLink answers 3.8.2's register with the account's key, and
    it takes no answer with its own key in it."""
    return identity.apikey.replace("-8000-", "-8001-")


class NoSonoffApp(Exception):
    """The flash holds no Sonoff app whose stores can be read."""


def stub_device(flash: bytes) -> dict:
    """The device's record at the local stub, as eWeLink's account holds it,
    from the stores of the 3.8.2 in its user1 slot: its id, its account's
    key, its own (the LAN key), its model and MAC. NoSonoffApp if the slot
    holds no app, or its stores none of its records, that this reads."""
    app = flash[USER1:USER1 + SLOT_LIMIT]
    try:
        key = stores.find_key(app, flash[stores.SETTINGS[0]:stores.SETTINGS[0] + stores.SECTOR])
        settings = stores.read(flash[stores.SETTINGS[0]:stores.SETTINGS[0] + stores.SECTOR], key)
        factory = stores.read(flash[stores.FACTORY[0]:stores.FACTORY[0] + stores.SECTOR], key)
    except ValueError as e:
        raise NoSonoffApp(f"no Sonoff app with its stores in user1: {e}") from e
    return {"deviceid": factory["deviceid"], "apikey": settings["userApikey"],
            "devicekey": factory["factory_apikey"], "model": factory["device_model"],
            "uiid": factory["uiid"], "staMac": factory["sta_mac"], "name": "ESP8266 (stub)"}


def with_stores(flash: bytes, app: bytes, identity: public_dump.Dump,
                dispatch: tuple[str, int] = rewrite_nvs.DISPATCH) -> bytes:
    """The donor's stores with its identity made up, the home Wi-Fi and the
    `dispatch` address in its settings: both copies of each, as the firmware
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
    if settings.get("userApikey"):
        replaced[settings["userApikey"]] = account_key(identity)
    settings.update(staSsid=public_dump.HOME_WIFI[0], staPwd=public_dump.HOME_WIFI[1], lanPwd=identity.apikey,
                    userApikey=account_key(identity), distorHost=dispatch[0], distorPort=dispatch[1])
    out = bytearray(flash)
    for at in stores.SETTINGS:
        out[at:at + stores.SECTOR] = stores.written(settings, key)
    for at in stores.FACTORY:
        out[at:at + stores.SECTOR] = stores.written(factory, key)
    for old in replaced:
        if old.encode() in out or old.encode().hex().encode() in out:
            raise SystemExit("a copy of the donor's identity is left in the flash: not written")
    return bytes(out)


def built(donor: bytes, user1: bytes, identity: public_dump.Dump | None = None, ca_pem: bytes | None = None) -> bytes:
    """The donor's flash with `user1` in its user1 slot, the rest of the slot
    erased, its identity made up and its home Wi-Fi the emulator's; with
    `ca_pem`, the stub's device, trusting that CA."""
    identity = identity or made_up()
    dispatch = rewrite_nvs.DISPATCH
    if ca_pem is not None:
        user1, dispatch = trusting(user1, ca_pem), STUB_DISPATCH
    if len(donor) != FLASH_SIZE:
        raise SystemExit(f"the donor is {len(donor)} bytes, not a 1 MB flash")
    if not user1.startswith(b"\xea") or len(user1) > SLOT_LIMIT:
        raise SystemExit("not an app for user1: an ea image of at most 0x73000 bytes")
    flash = bytearray(donor)
    flash[USER1:USER1 + SLOT_LIMIT] = b"\xff" * SLOT_LIMIT
    flash[USER1:USER1 + len(user1)] = user1
    if ca_pem is not None:
        flash[CA_SECTOR:CA_SECTOR + stores.SECTOR] = ca_sector(user1)
    return with_stores(anonymised(bytes(flash), bytes.fromhex(identity.mac.replace(":", ""))), user1, identity,
                       dispatch)


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if args == ["--home-wifi"]:
        print("\n".join(public_dump.HOME_WIFI))
        return 0
    if len(args) == 2 and args[0] == "--stub-device":
        try:
            device = stub_device(Path(args[1]).read_bytes())
        except NoSonoffApp as e:
            print(f"{args[1]}: {e}", file=sys.stderr)
            return NO_SONOFF_APP
        print(json.dumps(device))
        return 0
    ca_pem = None
    if args[:1] == ["--trust-ca"] and len(args) > 1:
        ca_pem, args = Path(args[1]).read_bytes(), args[2:]
    if len(args) > 1 or args[:1] == ["--trust-ca"]:
        print(__doc__, file=sys.stderr)
        return 2
    out = Path(args[0]) if args else OUT
    flash = built(public_dump.fetched(DONOR), public_dump.fetched(STOCK_USER1), ca_pem=ca_pem)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(flash)
    print(out)
    return 0


if __name__ == "__main__":
    sys.exit(main())

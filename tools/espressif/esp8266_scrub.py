"""Take what is the owner's out of a copy of an ESP8266 Sonoff's whole flash
before it leaves the computer (tools/autoflash/readout_esp8266.py), as
scrub.py does for an ESP32's and tools/beken/scrub.py for a Beken's: its Wi-Fi
network's name and password, its eWeLink identity and its MACs, replaced by
made-up values of the same shape, so the copy keeps the device's layout and
can be made an emulated device as a public dump is
(tools/espressif/emulator/esp8266/flash.py).

What Sonoff's 3.8.2 keeps (docs/espressif-research.md, the update path and
the chip seal):

- **Its stores** (esp8266_stores.py): JSON records, encrypted under the key
  its app carries, each kept twice. Every sector of the flash whose record
  decrypts under that key is one, wherever it is: each is read, its fields
  taken out by STORE_FIELDS (a field not named there made up whole: every
  letter and digit of its text, and every number, made 0 but the first,
  its shape and type kept), and written again as the firmware writes it,
  its CRC good. One that is not sound - torn, or marked gone - is never read
  by the firmware, so is erased whole, as is any other sector of the stores
  (STORE_SECTORS) that does not read: what it holds cannot be taken out.
- **The SDK's parameters** (esp8266_boot.py): the station MAC, and the soft
  access point's name made from it (ESP_XXXXXX), in each copy; and the
  SDK's own Wi-Fi (SDK_STATION, SDK_SAVED), which need not be the stores':
  each network's name and password starred in its field, whatever its
  length, the station's BSSID made up and its PMK zeroed.
- **The chip seal** at 0xF8000 (esp8266_seal.py), which holds the chip id -
  the MAC's last three bytes - XOR the flash chip's JEDEC id. Made again for
  the made-up MAC with the same flash id, so the copy keeps which flash chip
  the device has and is sealed as any device's is; a seal that does not
  decode so (its flash id not a chip of this flash's size) has its word
  zeroed, as it would only give the chip id away. The rest of its sector is
  the factory's filler, kept: it names nothing.
- **The helper's tail** (routes/esp8266/images.py, RECORD_AT to TAIL_END):
  the run's record - the device's MAC as its SHA-256 - and the Wi-Fi sector,
  from a conversion before, erased: Sonoff's firmware keeps nothing there.

Then every other copy of each value taken out - the MACs (either way
round, the soft access point's, and as text in every case and separator),
each identity and Wi-Fi value as text, JSON-escaped, hex and base64, and
each password's PMK - is replaced throughout, as every family's scrub
replaces them (tools/autoflash/anonymise.py), but in the app images, which
are Sonoff's and this project's published code. The radio calibration at
0xFB000 is kept: measurements of the chip's radio, holding no identity, and
read only by the SDK.

Last, the copy is searched for every value taken out, in all those forms
(anonymise.check); and, this family's own, every store in it read again,
each sector of the stores found erased or a sound record, the SDK's Wi-Fi
fields found starred or empty, the seal made again and the helper's tail
erased: anything left raises Missed, and nothing is sent.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Iterable

from tools.autoflash import anonymise
from tools.autoflash.anonymise import (MADE_UP_MAC, MIN_LEN, Missed, Taken, mac_bytes, mac_forms, made_up,
                                       replace_taken, star_field)
from tools.autoflash.routes.esp8266 import images
from tools.beken import aes
from tools.espressif import esp8266_boot, esp8266_image, esp8266_seal, esp8266_stores as stores

SECTOR = stores.SECTOR
# The sectors Sonoff's stores are kept in (esp8266_stores), each holding a
# record its firmware reads, or nothing. One the scrub does not write again
# as a sound record - torn, under another key, not a record at all - is
# erased: what it holds cannot be read, so cannot be taken out. The device
# is back on its own flash by then; only the copy is scrubbed.
STORE_SECTORS = (*stores.SETTINGS, *stores.FACTORY)
# The made-up MAC a copy holds in place of its router's, beside the one in
# place of the device's (anonymise.MADE_UP_MAC).
MADE_UP_ROUTER = "12:34:56:00:00:01"
# The password Sonoff's firmware gives the device's own setup network.
SETUP_PASSWORD = "12345678"
# eWeLink's own dispatch servers, by name, the same for everyone in a region.
EWELINK_HOST = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)*\.coolkit\.(cc|cn)")
# What becomes of each field of the stores' records (3.8.2's settings and
# factory record, as the emulator's donor holds them): "wifi", starred;
# "identity", made up (made_up); "mac", the made-up MAC; "router", the
# made-up router MAC; "dispatch", kept where it is eWeLink's, else made up;
# "setup", kept where it is the firmware's own, else starred; "kept", as it
# is. Any other is made up, whatever it is.
STORE_FIELDS = {
    "staSsid": "wifi", "staPwd": "wifi",
    "deviceid": "identity", "factory_apikey": "identity", "userApikey": "identity", "lanPwd": "identity",
    "otaSeq": "identity", "distorLastIp": "identity",
    "sta_mac": "mac", "sap_mac": "mac", "staBssid": "router",
    "distorHost": "dispatch", "sapPwd": "setup",
    **dict.fromkeys(("staBssidSet", "sapSsid", "sapSsidLen", "sapChannel", "sapAuthMode", "sapSsidHidden",
                     "sapMaxConn", "sapBeaconInterval", "sapIpAddr", "sapNetmaskAddr", "sapGwAddr", "distorPort",
                     "sledState", "otaErrCode", "otaFlag", "otaVer", "otaBreakpoint", "lanEncFlag",
                     "ignoreDelFlag", "device_model", "uiid"), "kept"),
}


@dataclass(frozen=True)
class SdkNetwork:
    """Where a network the SDK keeps is, in a parameter copy: its name's
    length (a 32-bit word), its name (32 bytes) and its password (64)."""
    length: int
    name: int
    password: int


# The SDK's own Wi-Fi in each parameter copy, as NONOS SDK 2.x lays it out
# (pvvx's esp8266web, include/sdk/libmain.h, struct s_wifi_store, whose soft
# AP name at PARAMS_AP_SSID and its length before it match the public S26
# dump's, as does a station never given a network: its name and password 0s,
# its BSSID erased). The station's network; its BSSID, after a byte saying
# whether it is set; then the 32 bytes after its password, unnamed there,
# taken for its PMK by their size and place (inferred, not seen); and the
# networks the SDK keeps besides (wifi_station_ap_number_set, at most five),
# the first named there, the four after it inferred from the 400 bytes that
# follow, a network's 100 each. Sonoff's 3.8.2 writes none of them (the
# emulator's parameters after it joined its network hold none), but another
# firmware the device ran before may have.
SDK_STATION = SdkNetwork(0x0C, 0x10, 0x37)
SDK_BSSID = 0x31
SDK_PMK = 0x78
SDK_SAVED = tuple(SdkNetwork(0x140 + 100 * n, 0x144 + 100 * n, 0x164 + 100 * n) for n in range(5))
# The soft AP's password, the device's own setup network's.
SDK_AP_PASSWORD = 0xD4


def apps(flash: bytes) -> list[range]:
    """Where an app image starts each user slot: Sonoff's and this project's
    published code, never changed."""
    found = []
    for slot in (esp8266_boot.USER1, esp8266_boot.layout(flash).user2):
        try:
            found.append(range(slot, slot + esp8266_image.ea_size(flash, slot)))
        except ValueError:
            continue
    return found


def _header(sector: bytes) -> tuple[bool, bytes] | None:
    """A store's record in `sector`, whatever its state: whether it is sound
    (its present byte and CRC), and its body; None if no record's shape."""
    present, crc, length = stores.HEADER.unpack_from(sector)
    if not aes.BLOCK <= length <= SECTOR - stores.HEADER.size - 1 or length % aes.BLOCK:
        return None
    body = sector[stores.HEADER.size:stores.HEADER.size + length]
    return present == 1 and stores.crc16_kermit(body) == crc, body


def key_of(flash: bytes) -> bytes:
    """The key the stores are kept under, found in an app on the flash
    against a sound record (esp8266_stores.find_key). Missed if none is: the
    stores could not be read, so not taken out."""
    for app in apps(flash):
        for copies in (stores.SETTINGS, stores.FACTORY):
            try:
                return stores.find_key(flash[app.start:app.stop], stores.current(flash, copies))
            except ValueError:
                continue
    raise Missed("no app on the device holds the key its stores are kept under, so they could not be anonymised")


def records(flash: bytes, key: bytes, kept: list[range]) -> list[tuple[int, bool, bytes]]:
    """Every sector holding a store's record, outside `kept`: (where, whether
    sound, its body), each found by its first block decrypting under `key`
    to the start of a JSON object."""
    round_keys = aes.expand_key(key)
    found = []
    for at in range(0, len(flash), SECTOR):
        if any(at in area for area in kept):
            continue
        record = _header(flash[at:at + SECTOR])
        if record and aes.decrypt_block(round_keys, record[1][:aes.BLOCK]).startswith(b'{"'):
            found.append((at, *record))
    return found


def _made_up_whole(value: Any) -> Any:
    """`value` made up, of its own type, for a field not known: every text in
    it (made_up) and every number (a whole one's first digit kept, the
    rest 0s, as made_up keeps a device id's start; a fraction 0.0). A flag (True, False) or null is kept:
    it can name nobody."""
    if isinstance(value, str):
        return made_up(value)
    if isinstance(value, list):
        return [_made_up_whole(item) for item in value]
    if isinstance(value, dict):
        return {name: _made_up_whole(item) for name, item in value.items()}
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, int):
        return int(made_up(str(value)))
    if isinstance(value, float):
        return 0.0
    return value


def _field(name: str, value: Any, taken: Taken) -> Any:
    """A store field's value as the copy keeps it (STORE_FIELDS), what it
    replaced noted in `taken`."""
    what = STORE_FIELDS.get(name)
    if what == "kept":
        return value
    if not isinstance(value, str):
        return _made_up_whole(value)
    new = value
    if what == "wifi":
        new = "*" * len(value)
        taken.wifi(*((value.encode(), b"") if name == "staSsid" else (b"", value.encode())))
    elif what == "setup" and value != SETUP_PASSWORD:
        new = "*" * len(value)
    elif what in ("mac", "router") and mac_bytes(value):
        made = mac_bytes(MADE_UP_MAC if what == "mac" else MADE_UP_ROUTER)
        old = mac_bytes(value)
        if what == "mac":
            made = bytes([made[0] | (old[0] & 2)]) + made[1:]
        taken.mac(old, made)
        pairs = [f"{byte:02x}" for byte in made]
        new = (":" if ":" in value else "-" if "-" in value else "").join(pairs)
        new = new.upper() if value.isupper() else new
    elif what == "identity" or what is None or what in ("mac", "router") or (
            what == "dispatch" and not EWELINK_HOST.fullmatch(value)):
        new = made_up(value)
    taken.value(value, new, name)
    return new


def _read(body: bytes, key: bytes) -> Any:
    """A record's body read, or None where it does not read as JSON."""
    try:
        return json.loads(aes.cbc_decrypt(key, stores.IV, body))
    except ValueError:
        return None


def _in_text(value: Any, taken: Taken) -> Any:
    """`value` with every text value and MAC taken out replaced within each
    of its texts (a setup network named by the device id, say)."""
    if isinstance(value, list):
        return [_in_text(item, taken) for item in value]
    if isinstance(value, dict):
        return {name: _in_text(item, taken) for name, item in value.items()}
    if not isinstance(value, str):
        return value
    out = value.encode()
    pairs = [(old, new) for old, (new, _what) in sorted(taken.values.items(), key=lambda item: -len(item[0]))]
    pairs += [pair for old, new in taken.macs.items() for pair in zip(mac_forms(old)[2:], mac_forms(new)[2:])]
    for old, new in pairs:
        out = out.replace(old, new)
    return out.decode("utf-8", "replace")


def _stores(flash: bytes, out: bytearray, key: bytes, kept: list[range], taken: Taken) -> tuple[int, list[range]]:
    """Every store's record taken out (STORE_FIELDS) and written again, an
    unsound one erased, and every sector of the stores (STORE_SECTORS) not
    written again so erased too; how many, and where each now is. Every
    record's fields are read first, so a value one names is taken out of
    all."""
    found = records(flash, key, kept)
    read = {at: (_read(body, key) if sound else None) for at, sound, body in found}
    for record in read.values():
        if isinstance(record, dict):
            for name, value in record.items():
                _field(name, value, taken)
    changed, written, rewritten = 0, [], set()
    for at, _sound, body in found:
        taken.whole[body] = "a store's record as it was"
        record = read[at]
        if isinstance(record, dict):
            out[at:at + SECTOR] = stores.written({name: _in_text(_field(name, value, taken), taken)
                                                  for name, value in record.items()}, key)
            rewritten.add(at)
        else:
            out[at:at + SECTOR] = b"\xff" * SECTOR
        written.append(range(at, at + SECTOR))
        changed += 1
    for at in STORE_SECTORS:
        if at not in rewritten and out[at:at + SECTOR] != b"\xff" * SECTOR:
            out[at:at + SECTOR] = b"\xff" * SECTOR
            written.append(range(at, at + SECTOR))
            changed += 1
    return changed, written


def _params(flash: bytes, taken: Taken) -> None:
    """The station MAC each SDK parameter copy holds, noted to be replaced."""
    made = mac_bytes(MADE_UP_MAC)
    for at in esp8266_boot.layout(flash).params:
        place = at + esp8266_boot.PARAMS_STATION_MAC
        taken.mac(flash[place:place + 6], made)


def _sdk_fields(flash: bytes) -> list[tuple[int, int, int | None]]:
    """Every field of the SDK's own Wi-Fi in each parameter copy (SDK_STATION,
    SDK_SAVED): (where, its size, where its length is, for a name)."""
    fields = []
    for params in esp8266_boot.layout(flash).params:
        for network in (SDK_STATION, *SDK_SAVED):
            fields += [(params + network.name, 32, params + network.length), (params + network.password, 64, None)]
    return fields


def _sdk_wifi(flash: bytes, out: bytearray, taken: Taken) -> int:
    """The SDK's own Wi-Fi taken out of each parameter copy, field by field,
    so whatever its length: each network's name and password starred, the
    rest of its field 0s; the station's BSSID noted to be made up, and its
    PMK zeroed; the soft AP's password starred where it is not the
    firmware's own. Each value is noted, to be replaced wherever else it is.
    How many fields were changed."""
    changed = 0
    for at, size, length_at in _sdk_fields(flash):
        length = int.from_bytes(flash[length_at:length_at + 4], "little") if length_at is not None else None
        text = star_field(out, at, size, length)
        if text:
            out[at + len(text):at + size] = bytes(size - len(text))
            taken.wifi(*((text, b"") if length_at is not None else (b"", text)))
            changed += 1
    for params in esp8266_boot.layout(flash).params:
        taken.mac(flash[params + SDK_BSSID:params + SDK_BSSID + 6], mac_bytes(MADE_UP_ROUTER))
        pmk = range(params + SDK_PMK, params + SDK_PMK + 32)
        if out[pmk.start:pmk.stop] not in (bytes(32), b"\xff" * 32):
            out[pmk.start:pmk.stop] = bytes(32)
            changed += 1
        at = params + SDK_AP_PASSWORD
        if flash[at:at + 64].split(b"\0", 1)[0] != SETUP_PASSWORD.encode():
            text = star_field(out, at, 64)
            if text:
                taken.value(text, b"*" * len(text), "the setup network's password")
                changed += 1
    return changed


def _seal(flash: bytes, out: bytearray, taken: Taken) -> int:
    """The chip seal made again for the made-up MAC, the flash chip's id
    kept; zeroed where it decodes for none of the device's MACs. How many
    places were changed: 1, or 0 for a flash with no seal."""
    sector = flash[esp8266_seal.AT:esp8266_seal.AT + SECTOR]
    word = esp8266_seal.word(sector)
    if word in (0, 0xFFFFFFFF):
        return 0
    capacity = (len(flash) - 1).bit_length()   # a JEDEC id's capacity byte: log2 of the size
    new = 0
    for old, made in taken.macs.items():
        flash_id = word ^ int.from_bytes(old[3:], "big")
        if flash_id >> 16 == capacity:
            new = int.from_bytes(made[3:], "big") ^ flash_id
            break
    for at, byte in zip(esp8266_seal.OFFSETS, new.to_bytes(4, "big")):
        out[esp8266_seal.AT + at] = byte
    return 1


def scrub(flash: bytes, macs: Iterable[str] = (), values: Iterable[str] = (),
          taken: Taken | None = None) -> tuple[bytes, int]:
    """`flash` with what is the device's and its owner's taken out, and how
    many places were changed. `macs` and `values`: what else is known of the
    device (its MAC and eWeLink id, as its account gives them), taken out
    and searched for too. What was taken out is noted in `taken`, with this
    family's own searches. Missed where anything is left."""
    out = bytearray(flash)
    taken = Taken() if taken is None else taken
    code = taken.kept = apps(flash)
    key = key_of(flash)
    _params(flash, taken)
    for mac in macs:
        if mac_bytes(mac):
            taken.mac(mac_bytes(mac), mac_bytes(MADE_UP_MAC))
    for value in values:
        taken.value(value, made_up(value), "an identity the account gives")
    changed, written = _stores(flash, out, key, code, taken)
    changed += _sdk_wifi(flash, out, taken)
    changed += _seal(flash, out, taken)
    tail = range(images.RECORD_AT, images.TAIL_END)
    if out[tail.start:tail.stop] != b"\xff" * len(tail):
        out[tail.start:tail.stop] = b"\xff" * len(tail)
        changed += 1
    # The rewritten records are kept too: written under the stores' key, no
    # value is there as it was, and bytes of them changed would spoil them.
    changed += replace_taken(out, taken, code + written)
    taken.checks.append(lambda copy: family_leftovers(copy, flash, taken, key, code))
    anonymise.check({anonymise.FLASH: bytes(out)}, taken)
    return bytes(out), changed


def leftovers(out: bytes, flash: bytes, taken: Taken, key: bytes, code: list[range]) -> list[str]:
    """What of `taken` `out` still holds outside the app images: what every
    family's search finds (anonymise.leftovers), and this family's own
    (family_leftovers). Named by what it is."""
    return sorted({*anonymise.leftovers(out, taken, code), *family_leftovers(out, flash, taken, key, code)})


def family_leftovers(out: bytes, flash: bytes, taken: Taken, key: bytes, code: list[range]) -> list[str]:
    """What an ESP8266 copy alone may still hold: a record that reads with
    a value or MAC taken out in it, a store that does not read, the SDK's
    Wi-Fi, the seal as it was, and the helper's tail."""
    left = set()
    secrets = [old for old in taken.values] + [form for mac in taken.macs for form in mac_forms(mac)[2:]]
    for at, _sound, body in records(out, key, code):
        try:
            plain = aes.cbc_decrypt(key, stores.IV, body)
        except ValueError:
            plain = body
        if any(secret in plain for secret in secrets if len(secret) >= MIN_LEN):
            left.add(f"a store's record at 0x{at:x}")
    for at in STORE_SECTORS:
        sector = out[at:at + SECTOR]
        record = _header(sector)
        if sector != b"\xff" * SECTOR and not (record and record[0] and isinstance(_read(record[1], key), dict)):
            left.add(f"a store at 0x{at:x} that does not read")
    if any(out[at:at + size].split(b"\0", 1)[0].strip(b"\xff*") for at, size, _length_at in _sdk_fields(out)):
        left.add("the SDK's Wi-Fi")
    seal = esp8266_seal.word(flash[esp8266_seal.AT:esp8266_seal.AT + SECTOR])
    if seal not in (0, 0xFFFFFFFF) and esp8266_seal.word(out[esp8266_seal.AT:esp8266_seal.AT + SECTOR]) == seal:
        left.add("the chip seal")
    if out[images.RECORD_AT:images.TAIL_END] != b"\xff" * (images.TAIL_END - images.RECORD_AT):
        left.add("the helper's tail")
    return sorted(left)

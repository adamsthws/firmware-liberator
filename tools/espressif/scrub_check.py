"""What a scrubbed copy of an ESP32's flash still holds that names someone,
looked for by itself: of how the copy was made (tools/espressif/scrub.py) this
module takes only the list of the settings kept, so that a place the scrub does not know, or a step
of it gone wrong, is found and the copy not sent (anonymise.check).

It looks three ways:

- **By place** (PLACES): each setting known to hold something of the owner's or
  the device's, read here from the bytes: a name starred, a key made up, a MAC
  the made-up one, a list of networks empty.
- **By shape** (SHAPES): any value of the settings that looks like a key, a MAC,
  a device id, an address, a phone number, a sign-in or a network's name with
  its length, whatever its key is called.
- **By what should not be there**: a setting the scrub does not list, bytes in a
  settings page that no entry uses, and anything outside the settings that is
  not a whole firmware image, the partition table or the choice of app.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Callable

from tools.autoflash.anonymise import MADE_UP_MAC
from tools.espressif import flashmap
from tools.espressif.scrub import rule_for

PAGE, SLOT, SLOTS = 0x1000, 32, 126
APART = (0x21, 0x41, 0x42)   # text, a blob, and a part of one: their bytes follow their entry
BLOB_INDEX = 0x48   # an entry saying how many parts a value has, not one of them
NOTHING = b"\0\xff"
_MADE = bytes.fromhex(MADE_UP_MAC.replace(":", ""))


def empty(data: bytes) -> bool:
    return not data.translate(None, NOTHING)


def nobody(text: bytes) -> bool:
    """Whether `text` is a made-up value: past its first character, no letter
    and no digit but 0. Stars are, and so is nothing."""
    return text[:1] < b"\x80" and not re.search(rb"[1-9A-Za-z\x80-\xff]", text[1:])


def stars(field: bytes) -> bool:
    return not field.strip(b"\0\xff*")


def made_mac(mac: bytes) -> bool:
    """The made-up MAC, or one of those a firmware makes from it."""
    return empty(mac) or (mac[0] & ~2 == _MADE[0] & ~2 and mac[1:5] == _MADE[1:5])


def _mac_field(field: bytes) -> bool:
    digits = re.sub(rb"[:\0-]", b"", field)
    return not digits or bool(re.fullmatch(rb"[0-9A-Fa-f]{12}", digits)) and made_mac(bytes.fromhex(digits.decode()))


def _record(*fields: tuple[int, int, Callable[[bytes], bool]]) -> Callable[[bytes], bool]:
    """A record sound where each field, (from, to, test), passes its test."""
    return lambda data: all(test(data[start:end]) for start, end, test in fields)


def _pair(data: bytes) -> bool:
    """The ais SDK's pair record: its network starred, in each layout known; of
    any other, nothing past its header."""
    where = {(1, 142): (38, 71, 136), (1, 110): (38, 71, 104), (2, 176): (71, 104, 169)}.get(
        (int.from_bytes(data[2:4], "little"), len(data)))
    if data[:2] != b"\xaa\x55" or where is None:
        return empty(data[4:])
    name, password, rest = where
    return stars(data[name:password]) and stars(data[password:rest]) and empty(data[rest:])


def _factory(data: bytes) -> bool:
    if data[:4] != b"\xaa\x55\x01\x00" or len(data) != 178:
        return empty(data[4:])
    return _record((4, 20, _mac_field), (52, 68, nobody), (68, 108, nobody), (108, 126, _mac_field),
                   (126, 144, _mac_field))(data)


# Each setting by the key it is kept under, whatever its namespace: what it
# holds, and whether a value of it names nobody.
PLACES: dict[str, tuple[str, Callable[[bytes], bool]]] = {
    "sta.ssid": ("a Wi-Fi network's name", lambda data: stars(data[4:])),
    "sta.pswd": ("a Wi-Fi password", stars),
    "sta.pmk": ("a Wi-Fi key", empty),
    "sta.apinfo": ("the networks it was on before", empty),
    "sta.bssid": ("a router's MAC", empty),
    "sta.mac": ("a MAC", made_mac),
    "ap.mac": ("a MAC", made_mac),
    "ap.ssid": ("its setup network's name", empty),
    "ap.passwd": ("its setup network's password", empty),
    "ap.pmk": ("a Wi-Fi key", empty),
    "country": ("the country of its Wi-Fi", empty),
    "cal_mac": ("a MAC", made_mac),
    "productId": ("its product number", lambda data: nobody(data.rstrip(b"\0"))),
    "pid": ("its product number", lambda data: nobody(data.rstrip(b"\0"))),
}
# The ais SDK's, each kept as "info" or "conf" of its own namespace (N for a
# number).
RECORDS: dict[tuple[str, str], tuple[str, Callable[[bytes], bool]]] = {
    ("factory", "info"): ("the factory record's identity", _factory),
    ("pair", "info"): ("the pair record's network", _pair),
    ("pair_bkp", "info"): ("the pair record's network", _pair),
    ("device", "info"): ("the owner's account key", lambda data: nobody(data[4:].rstrip(b"\0"))),
    ("ewelink_device", "info"): ("the owner's account key", lambda data: nobody(data[4:].rstrip(b"\0"))),
    ("lan", "conf"): ("the LAN key", lambda data: nobody(data[5:].rstrip(b"\0"))),
    ("remote", "info"): ("its remotes", lambda data: empty(data[4:])),
    ("scene", "confN"): ("its scenes and timers", lambda data: empty(data[4:])),
    ("device", "conf"): ("its owner's settings", lambda data: empty(data[4:])),
    ("ewelink_device", "conf"): ("its owner's settings", lambda data: empty(data[4:])),
    ("pair_run_param", "info"): ("how it last connected", empty),
}
# Each JSON field that holds something, by its name in any setting.
FIELDS: dict[bytes, tuple[str, Callable[[bytes], bool]]] = {
    b"finalUserApikey": ("the owner's account key", nobody), b"userApikey": ("the owner's account key", nobody),
    b"deviceid": ("the device id", nobody), b"apikey": ("the device's key", nobody),
    b"encrypt_key": ("the device's key", nobody), b"devicekey": ("the device's key", nobody),
    b"sha256": ("the device's license hash", nobody), b"flashCipher": ("the device's cipher key", nobody),
    b"PID": ("its product number", nobody), b"ssid": ("a Wi-Fi network's name", stars),
    b"passwd": ("a Wi-Fi password", stars),
    **{name: (what, lambda _value: False) for name, what in (
        (b"bssid", "a router's MAC"), (b"timeZone", "a time zone"), (b"timers", "timers"),
        (b"lat", "a location"), (b"lon", "a location"), (b"lng", "a location"), (b"city", "a location"),
        (b"upgradeSequence", "a time"), (b"lastUpdateTime", "a time"))},
}
FIELD = re.compile(rb'"(\w+)"\s*:\s*("(?:[^"\\]|\\.)*"?|[^,}]*)')
SERVER = re.compile(rb"[a-z0-9.-]+\.coolkit\.(cc|cn)")
# What a value of any name looks like, and whether one found names nobody.
SHAPES: tuple[tuple[str, re.Pattern[bytes], Callable[[bytes], bool]], ...] = (
    ("a key", re.compile(rb"[0-9A-Za-z]{8}(?:-[0-9A-Za-z]{4}){3}-[0-9A-Za-z]{12}"), nobody),
    ("a key", re.compile(rb"(?<![0-9A-Fa-f])[0-9A-Fa-f]{16,}(?![0-9A-Fa-f])"), nobody),
    ("a token", re.compile(rb"(?=[A-Za-z_-]*[0-9])(?=[0-9a-z_-]*[A-Z])(?=[0-9A-Z_-]*[a-z])[A-Za-z0-9_-]{24,}"), nobody),
    ("a device id", re.compile(rb"(?<![0-9A-Za-z.])1000[0-9a-f]{6}(?![0-9A-Za-z.])"), nobody),
    ("a MAC", re.compile(rb"(?<![0-9A-Fa-f:-])[0-9A-Fa-f]{2}(?:([:-])[0-9A-Fa-f]{2})(?:\1[0-9A-Fa-f]{2}){4}(?![0-9A-Fa-f:-])"),
     _mac_field),
    ("an email address", re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"), nobody),
    ("a phone number", re.compile(rb"\+[0-9]{8,15}(?![0-9])"), nobody),
    ("an internet address", re.compile(rb"(?<![0-9.])[0-9]{1,3}(?:\.[0-9]{1,3}){3}(?![0-9.])"), nobody),
    ("a server", re.compile(rb"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
     lambda found: SERVER.fullmatch(found) is not None),
    ("a place", re.compile(rb"(?:Africa|America|Asia|Atlantic|Australia|Europe|Pacific)/[A-Z][a-z]+"),
     lambda _found: False),
    ("a time", re.compile(rb"(?<![0-9.])1[5-9][0-9]{11}(?![0-9.])"), lambda _found: False),
)
# Tables of numbers measured in the factory or by the radio, with no text in
# them, where bytes fall into any shape: each held to its size by the scrub.
MEASURED = {"cal_data", "volHumMap"}
METERED = re.compile(rb'"calib_coefficient\d+":"[0-9.,\[\]-]{1,200}"')


def _named_with_length(data: bytes) -> bool:
    """Whether a network's name with its length before it, as ESP-IDF keeps
    one, is anywhere in `data` and is not starred."""
    for found in re.finditer(rb"(?=([\x01-\x20])\0\0\0)", data):
        at, size = found.start() + 4, found[1][0]
        field = data[at:at + 32]
        name = field[:size]
        if (len(field) == 32 and size >= 2 and all(byte >= 0x20 and byte != 0xFF for byte in name)
                and not field[size:].strip(b"\0") and not stars(name)):
            return True
    return False


def left(flash: bytes) -> Iterator[str]:
    """What the copy still holds, each named by what it is, never its value."""
    yield from _outside(flash)
    for part in flashmap.nvs_partitions(flash):
        yield from _settings(flash[part.offset:part.offset + part.size])


def left_in_efuse(efuse: bytes) -> Iterator[str]:
    """What the eFuse file still holds of this chip alone."""
    if not made_mac(bytes.fromhex(flashmap.mac_of_efuse(efuse).replace(":", ""))):
        yield "a MAC"
    blocks = (efuse[28:104] + efuse[108:]) if len(efuse) == flashmap.ESP32_EFUSE_SIZE else efuse[0x30:0x40] + efuse[0x50:]
    if not empty(blocks):
        yield "the chip's unique number or a key"


def _image_length(data: bytes) -> int:
    """How long the firmware image at the start of `data` is, by its header and
    its segments'; 0 for none. (That it is whole is the scrub's to check.)"""
    if data[:1] != b"\xe9" or not 0 < data[1] <= 16:
        return 0
    at = 24
    for _segment in range(data[1]):
        if at + 8 > len(data):
            return 0
        at += 8 + int.from_bytes(data[at + 4:at + 8], "little")
    end = at // 16 * 16 + 16 + (32 if data[23] == 1 else 0)
    return end if end <= len(data) else 0


def _outside(flash: bytes) -> Iterator[str]:
    """What is in the flash beside its settings, its firmware and its table."""
    table = flashmap.table_at(flash)
    parts = flashmap.partitions(flash)
    rest = bytearray(flash)

    def known(start: int, end: int) -> None:
        rest[start:end] = b"\xff" * (min(end, len(rest)) - start)

    known(table, table + (len(parts) + 1) * 32)
    for at in (0, 0x1000):
        known(at, at + _image_length(flash[at:table]))
    for part in parts:
        if part.type == 0:
            known(part.offset, part.offset + _image_length(flash[part.offset:part.offset + part.size]))
        elif (part.type, part.subtype) == (1, 2):
            known(part.offset, part.offset + part.size)
        elif (part.type, part.subtype) == (1, 0):
            for at in range(part.offset, part.offset + part.size, PAGE):
                known(at, at + 4)
                known(at + 24, at + 32)
        elif (part.type, part.subtype) == (1, 1) and flash[part.offset:part.offset + 8] == b"PHYINIT\0":
            known(part.offset, part.offset + 144)
    for found in re.finditer(rb"[^\xff]", rest):
        holder = next((part.label for part in parts if part.offset <= found.start() < part.offset + part.size),
                      "no partition")
        yield f"something the tool does not know, in {holder}"
        return


def _settings(store: bytes) -> Iterator[str]:
    """What an NVS partition still holds."""
    names: dict[int, str] = {}
    values: dict[tuple[int, str, int], dict[int, bytes]] = {}
    for page in range(0, len(store) - PAGE + 1, PAGE):
        used, slot = set(), 0
        while slot < SLOTS:
            entry = store[page + 64 + slot * SLOT:page + 96 + slot * SLOT]
            if store[page + 32 + slot // 4] >> slot % 4 * 2 & 3 != 2:
                slot += 1
                continue
            space, kind, span, part = entry[:4]
            span = max(1, span)
            key = entry[8:24].split(b"\0", 1)[0].decode("latin1")
            # In the slots after its own, or, a number or an index, within it. A
            # part of a value may be of no bytes, at a page's end.
            apart = kind in APART
            body = store[page + 96 + slot * SLOT:page + 64 + (slot + span) * SLOT] if apart else entry[24:]
            size = int.from_bytes(entry[24:26], "little") if apart else 8
            if not empty(body[size:]):
                yield "something past a setting's end"
            if space == 0:
                names[entry[24]] = key
            else:
                values.setdefault((space, key, kind), {})[part] = body[:size]
            used |= set(range(slot, slot + span))
            slot += span
        if any(not empty(store[page + 64 + slot * SLOT:page + 96 + slot * SLOT]) for slot in set(range(SLOTS)) - used):
            yield "a setting no longer in use"
    for (space, key, kind), parts in values.items():
        name = names.get(space, "")
        if rule_for(name, key) is None and (name + key).strip("*"):
            yield "a setting the tool does not know"
        if kind != BLOB_INDEX:
            yield from _value(name, key, b"".join(parts[part] for part in sorted(parts)))


def _value(space: str, key: str, data: bytes) -> Iterator[str]:
    for what, names_nobody in filter(None, (PLACES.get(key), RECORDS.get((space, re.sub(r"\d+\Z", "N", key))))):
        if not names_nobody(data):
            yield what
    for name, value in FIELD.findall(data):
        what, names_nobody = FIELDS.get(name, ("", nobody))
        if what and not names_nobody(value.strip(b'"')):
            yield what
    if key in MEASURED:
        return
    data = METERED.sub(b"", data)
    if _named_with_length(data):
        yield "a Wi-Fi network's name"
    for what, form, names_nobody in SHAPES:
        if any(not names_nobody(found[0]) for found in form.finditer(data)):
            yield what

"""What a scrubbed copy of an ESP32's flash still holds that names someone,
looked for by itself: of how the copy was made (tools/espressif/scrub.py) this
module takes only the list of the settings kept, so that a place the scrub does
not know, or a step of it gone wrong, is found and the copy not sent
(anonymise.check).

It looks three ways:

- **By place** (PLACES): each setting known to hold something of the owner's or
  the device's, read here from the bytes: a name starred, a key made up, a MAC
  the made-up one, a list of networks empty.
- **By shape** (scrub_shapes.py): any value of the settings that looks like a key, a MAC,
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

from tools.autoflash.scrub_shapes import empty, left_in, mac_field, made_mac, nobody, stars
from tools.espressif import flashmap
from tools.espressif.scrub import rule_for

PAGE, SLOT, SLOTS = 0x1000, 32, 126
APART = (0x21, 0x41, 0x42)   # text, a blob, and a part of one: their bytes follow their entry
BLOB_INDEX = 0x48   # an entry saying how many parts a value has, not one of them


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
    return _record((4, 20, mac_field), (52, 68, nobody), (68, 108, nobody), (108, 126, mac_field),
                   (126, 144, mac_field))(data)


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
# Tables of numbers measured in the factory or by the radio, with no text in
# them, where bytes fall into any shape: each held to its size by the scrub.
MEASURED = {"cal_data", "volHumMap"}
METERED = re.compile(rb'"calib_coefficient\d+":"[0-9.,\[\]-]{1,200}"')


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
    yield from left_in(b"" if key in MEASURED else METERED.sub(b"", data))

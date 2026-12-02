"""Take what is the owner's out of a copy of a device's whole flash before the
copy leaves the computer (tools/autoflash/readout_espressif.py): its Wi-Fi network's
name and passwords, and its eWeLink identity, replaced by made-up values of the
same shape.

ESP-IDF keeps the station's password and its PMK in NVS (nvs.net80211:
sta.pswd, sta.pmk; the soft AP's as ap.passwd, ap.pmk), and Sonoff's own
settings keep the password again (frame_params "passwd"). NVS never erases an
entry in place: one replaced is only marked so, and its old bytes stay, so a
password the device had before is still there. So every entry of those names is
blanked whatever its state, and then every copy of each password found anywhere in the flash but the firmware images, Sonoff's own published
code: a password there is the firmware's, its setup network's. The network's
name goes the same way: the station's (sta.ssid, every one an entry replaced
has left), Sonoff's own copy (frame_params "ssid") and every other copy. The
soft AP's name (ap.ssid) is the device's own setup network, not the owner's,
and the identity below already takes the device id out of it.

A name or password is starred in its own field - an entry, a record's
field, Sonoff's copy - whatever its length (star_field); every other copy
goes as every family's does (tools/autoflash/anonymise.py): in every form it
may be kept in, but only one long enough not to turn up by chance.

Sonoff's ais SDK (the BASICR4's and MINIR4's firmware) keeps the network's
name and password in its pair record instead (tools/espressif/ais_records.py),
and they go the same way, as do the name and password of every older copy of
that record NVS has left. A pair or factory record of a version not known here
is blanked whole after its header: nothing says where its secrets are.

Sonoff's settings name the device to eWeLink (frame_params: deviceid, apikey,
encrypt_key, devicekey; on the ais SDK its factory record's deviceid and
factory_apikey, whose SHA-256 is worked out again). Each is replaced throughout the flash by a made-up
value of the same length and form, as tools/espressif/emulator/public_dump.py
makes the public test devices, which boot and convert in the emulator: the
identity only matters to eWeLink's servers, which an emulated copy never meets.

Each settings entry changed has its checksums made good again, so the copy
still starts as it was, on a device or in the emulator. What was taken out
is noted in a Taken, which the readout searches the copy for before it is
sent.

A password a firmware keeps somewhere its settings do not show goes as it is:
the copy is private, and a question about it would only make the owner
hesitate to send it.
"""

from __future__ import annotations

import json
import re
import struct
import zlib

from tools.autoflash.anonymise import Taken, made_up, replace_taken, star_field
from tools.espressif import ais_records, flashmap
from tools.espressif.inspect_stock_nvs import parse

PAGE = 4096
ENTRIES = 126
# Entry kinds that carry their bytes in the entries after them.
VARIABLE = {0x21, 0x41, 0x42}
TEXT_KEYS = {b"sta.pswd", b"ap.passwd"}
KEY_KEYS = {b"sta.pmk", b"ap.pmk"}
SSID_KEYS = {b"sta.ssid": "sta", b"ap.ssid": "ap"}
NVS_OFFSET, NVS_SIZE = 0x9000, 0x10000
FRAME_PASSWD = re.compile(rb'"passwd"\s*:\s*"((?:[^"\\]|\\.)*)"')
FRAME_SSID = re.compile(rb'"ssid"\s*:\s*"((?:[^"\\]|\\.)*)"')
IDENTITY = ("deviceid", "apikey", "encrypt_key", "devicekey")
FACTORY_IDENTITY = ("deviceid", "factory_apikey")

def _nvs_spans(flash: bytes) -> list[tuple[int, int]]:
    """(offset, size) of every NVS partition: secrets go from each, not only
    from the settings' (a BASICR4's empty nvs_matter comes before them)."""
    try:
        found = [(partition.offset, min(partition.size, max(0, len(flash) - partition.offset)))
                 for partition in flashmap.nvs_partitions(flash)]
    except ValueError:
        found = []
    return found or [(NVS_OFFSET, min(NVS_SIZE, max(0, len(flash) - NVS_OFFSET)))]


def _all_entries(flash: bytes):
    """_entries of every NVS partition."""
    for start, size in _nvs_spans(flash):
        yield from _entries(flash, start, size)


def _entries(flash: bytes, start: int, size: int):
    """(entry offset, key, payload offset, payload length) of every variable
    entry, written, erased or replaced, that looks like one."""
    for base in range(start, start + size - PAGE + 1, PAGE):
        if struct.unpack_from("<I", flash, base)[0] == 0xFFFFFFFF:
            continue
        index = 0
        while index < ENTRIES:
            at = base + 64 + index * 32
            _, kind, span, _ = struct.unpack_from("<BBBB", flash, at)
            key = flash[at + 8 : at + 24].split(b"\0", 1)[0]
            if kind in VARIABLE and 2 <= span <= ENTRIES - index and key:
                length = struct.unpack_from("<H", flash, at + 24)[0]
                yield at, key, at + 32, min(length, (span - 1) * 32)
                index += span
            else:
                index += 1


def _apps(flash: bytes) -> list[range]:
    """Where the firmware images are: Sonoff's own published code, the same on
    every device, checked byte for byte when it starts. A password found there
    is the firmware's (its setup network's), not the owner's, so nothing in
    them is changed."""
    try:
        return [range(slot.offset, slot.offset + slot.size) for slot in flashmap.app_slots(flash)]
    except ValueError:
        return []


def _reseal(before: bytes, out: bytearray) -> None:
    """Each settings entry whose bytes were changed here, with its data and
    header checksums worked out again: only one whose checksum held before."""
    for at, _, payload, length in _all_entries(before):
        stored = struct.unpack_from("<I", before, at + 28)[0]
        if (before[payload : payload + length] == out[payload : payload + length]
                or zlib.crc32(before[payload : payload + length], 0xFFFFFFFF) != stored):
            continue
        struct.pack_into("<I", out, at + 28, zlib.crc32(bytes(out[payload : payload + length]), 0xFFFFFFFF))
        header = bytes(out[at : at + 4]) + bytes(out[at + 8 : at + 32])
        struct.pack_into("<I", out, at + 4, zlib.crc32(header, 0xFFFFFFFF))


# The ais SDK's records, by their namespace (their key is "info"), and how each
# version known here is told.
AIS_SPACES = {"pair": ais_records.is_pair, "factory": ais_records.is_factory}


def _blank_unknown_ais(flash: bytes, out: bytearray, space: str) -> int:
    """Blank, after its header, each `space` record whose version is not one
    known here; how many were."""
    blanked = 0
    for start, size in _nvs_spans(flash):
        try:
            names, _ = parse(flash[start:start + size])  # each partition numbers its namespaces anew
        except (ValueError, struct.error):
            continue
        for at, key, payload, length in _entries(flash, start, size):
            data = flash[payload : payload + length]
            if (key == b"info" and names.get(flash[at]) == space and len(data) > 4
                    and struct.unpack_from("<H", data)[0] == ais_records.MAGIC and not AIS_SPACES[space](data)):
                out[payload + 4 : payload + length] = bytes(length - 4)
                blanked += 1
    return blanked


def _name(value: bytes) -> bool:
    """Whether `value` can be a Wi-Fi network's name: 1 to 32 bytes, not erased
    flash (0xFF) or nothing (0x00) over and over."""
    return 0 < len(value) <= 32 and set(value) - {0x00, 0xFF} != set()


def wifi(flash: bytes, taken: Taken | None = None) -> tuple[bytes, int]:
    """`flash` with its Wi-Fi network's name, passwords and keys blanked, and how
    many places were; what was taken out noted in `taken`."""
    taken = Taken() if taken is None else taken
    out = bytearray(flash)
    apps = taken.kept = _apps(flash)
    blanked = 0
    for _, key, at, length in _all_entries(flash):
        if key in TEXT_KEYS:
            value = star_field(out, at, length)
            if value:
                taken.wifi(password=value)
                blanked += 1
        elif key in KEY_KEYS:
            out[at : at + length] = bytes(length)
            blanked += 1
        elif key in SSID_KEYS and length >= 36:
            count = struct.unpack_from("<I", flash, at)[0]
            name = flash[at + 4 : at + 4 + count] if 0 < count <= 32 else b""
            if _name(name):
                if SSID_KEYS[key] == "sta":
                    taken.wifi(name=name)
                    out[at + 4 : at + 4 + count] = b"*" * count
                    blanked += 1
                else:
                    # The device's own setup network's: kept, but its PMK's name.
                    taken.names.add(name)
    for _, _, at, length in _all_entries(flash):
        layout = ais_records.pair_fields(flash[at : at + length])
        if layout is None:
            continue
        for field in ("password", "ssid"):
            place, size = layout[field]
            value = star_field(out, at + place, size)
            if value:
                taken.wifi(**({"password": value} if field == "password" else {"name": value}))
                blanked += 1
    blanked += _blank_unknown_ais(flash, out, "pair")
    # Sonoff's own copy of the password, however short.
    for found in FRAME_PASSWD.finditer(flash):
        password, (begin, end) = found.group(1), found.span(1)
        if password and not any(begin in app for app in apps):
            taken.wifi(password=password)
            out[begin:end] = b"*" * (end - begin)
            blanked += 1
    # Sonoff's own copy of the network's name, however short.
    for found in FRAME_SSID.finditer(flash):
        name, (begin, end) = found.group(1), found.span(1)
        if _name(name) and not any(begin in app for app in apps):
            taken.wifi(name=name)
            out[begin:end] = b"*" * (end - begin)
            blanked += 1
    # Every other copy, and each password's PMK with every network's name.
    blanked += replace_taken(out, taken, apps)
    _reseal(flash, out)
    return bytes(out), blanked


def identity(flash: bytes, taken: Taken | None = None) -> tuple[bytes, int]:
    """`flash` with the device's eWeLink identity, as its frame_params names it,
    replaced throughout by made-up values; and how many places were. What
    was taken out is noted in `taken`, and anything it holds already
    replaced too."""
    taken = Taken() if taken is None else taken
    out = bytearray(flash)
    for _, key, at, length in _all_entries(flash):
        if key == b"content":
            try:
                frame = json.loads(flash[at : at + length].split(b"\0", 1)[0])
            except ValueError:
                continue
            if isinstance(frame, dict):
                for name in IDENTITY:
                    if isinstance(frame.get(name), str):
                        taken.value(frame[name], made_up(frame[name]), name)
        elif ais_records.is_factory(flash[at : at + length]):
            for name in FACTORY_IDENTITY:
                value = ais_records.text(flash[at : at + length], ais_records.FACTORY_FIELDS, name)
                text = value.decode("ascii", "replace")
                taken.value(text, made_up(text), name)
    apps = taken.kept = _apps(flash)
    replaced = replace_taken(out, taken, apps)
    for _, _, at, length in _all_entries(flash):
        if ais_records.is_factory(flash[at : at + length]) and out[at : at + length] != flash[at : at + length]:
            out[at : at + length] = ais_records.resealed(bytes(out[at : at + length]))
    replaced += _blank_unknown_ais(flash, out, "factory")
    _reseal(flash, out)
    return bytes(out), replaced


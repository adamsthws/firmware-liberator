"""The settings record Sonoff's ESP8266 firmware kept up to 3.0.1, before the
encrypted stores (esp8266_stores.py), read and written; and which of the two a
flash holds (kept).

One packed record, in clear, holds the home Wi-Fi, the device's identity and
the server it asks (docs/espressif-research.md, "Sonoff's earlier record"). It
is kept twice, one sector apart, the first byte of the sector after them
saying which copy is live (`live`). Its fields are read under the names the
stores give the same ones, so what takes a store's fields takes the record's.
What follows them in its sector is not understood: it is not read (`rest`
gives it, for what must know it is there), and written 0 to the record's end and
erased from there on.
"""

from __future__ import annotations

import struct
from typing import Iterable

from tools.espressif import esp8266_stores as stores

SECTOR = stores.SECTOR
# The two copies, where the stores' settings are from 3.4.0 on; and the sector
# whose first byte is 0 where the first is live.
COPIES = stores.SETTINGS
FLAG = 0x7A000
# Those three sectors, (at, length): all that is read of a flash to tell its record.
SPAN = (COPIES[0], FLAG + SECTOR - COPIES[0])
# The word that says a record is there, once the factory has written it.
WORD_AT, WORD = 0x130, 0x17EAD000
# The record's length on 2.6.1; it is shorter on 1.6.0, longer on 2.9.0.
SIZE = 0x1C0
# Each text: where it is, and the most bytes it has. A 0 ends it, but where
# the Wi-Fi's fill theirs, as the SDK's station_config and softap_config have
# them.
TEXTS = {"staSsid": (0, 32), "staPwd": (32, 64), "device_model": (103, 20), "deviceid": (124, 10),
         "factory_apikey": (135, 36), "sapSsid": (196, 32), "sapPwd": (228, 64), "distorHost": (0x134, 51)}
MACS = {"staBssid": 97, "sta_mac": 172, "sap_mac": 178}
NUMBERS = {"staBssidSet": (96, "<B"), "sapIpAddr": (184, "<I"), "sapNetmaskAddr": (188, "<I"),
           "sapGwAddr": (192, "<I"), "sapSsidLen": (292, "<B"), "sapChannel": (293, "<B"),
           "sapAuthMode": (296, "<I"), "sapSsidHidden": (300, "<B"), "sapMaxConn": (301, "<B"),
           "sapBeaconInterval": (302, "<H"), "distorPort": (0x168, "<I"), "distorLastIp": (0x16C, "<I")}
# The fields the stores keep in a factory record of their own: the device's identity.
FACTORY = ("device_model", "deviceid", "factory_apikey", "sta_mac", "sap_mac")
# What a flash keeps its settings in (kept).
STORES, RECORD = "stores", "record"


def live(flash: bytes) -> bytes:
    """The sector of the copy the firmware reads, whatever it holds."""
    at = COPIES[0] if flash[FLAG:FLAG + 1] == b"\0" else COPIES[1]
    return flash[at:at + SECTOR]


def _is_record(sector: bytes) -> bool:
    return len(sector) >= SIZE and struct.unpack_from("<I", sector, WORD_AT)[0] == WORD


def holds(flash: bytes) -> bool:
    """Whether the live copy is a record, by its word."""
    return _is_record(live(flash))


def kept(flash: bytes, apps: Iterable[bytes]) -> str | None:
    """What `flash` keeps its settings in, by what it holds, never by its
    model or version: STORES where one of `apps` carries the key one of them
    reads whole under (esp8266_stores.key_of), else RECORD where the live copy
    is one; None where it is neither."""
    try:
        stores.key_of(flash, apps)
        return STORES
    except ValueError:
        return RECORD if holds(flash) else None


def read(sector: bytes) -> dict:
    """The fields of the record in `sector`. A byte of a text that is not
    UTF-8 is kept in it (surrogateescape), as `written` takes it. ValueError
    where the sector holds no record."""
    if not _is_record(sector):
        raise ValueError("no earlier settings record in this sector")
    fields: dict = {name: sector[at:at + most].split(b"\0", 1)[0].decode("utf-8", "surrogateescape")
                    for name, (at, most) in TEXTS.items()}
    fields.update({name: sector[at:at + 6].hex(":") for name, at in MACS.items()})
    fields.update({name: struct.unpack_from(form, sector, at)[0] for name, (at, form) in NUMBERS.items()})
    return fields


def rest(sector: bytes) -> bytes:
    """What the record in `sector` holds beside its fields and its word, those
    made 0: what follows them, whatever its length, and what an earlier, longer
    text left after a shorter one."""
    fields, out = read(sector), bytearray(sector)
    for name, (at, _most) in TEXTS.items():
        length = len(fields[name].encode("utf-8", "surrogateescape"))
        out[at:at + length] = bytes(length)
    for at, size in ((WORD_AT, 4), *((at, 6) for at in MACS.values()),
                     *((at, struct.calcsize(form)) for at, form in NUMBERS.values())):
        out[at:at + size] = bytes(size)
    return bytes(out)


def written(fields: dict) -> bytes:
    """A copy's sector holding `fields`, each as `read` gives it; any other
    in it, as the stores have more, is left out. ValueError where one does not
    fit its place."""
    out = bytearray(SIZE)
    for name, (at, most) in TEXTS.items():
        text = fields[name].encode("utf-8", "surrogateescape")
        if len(text) > most or b"\0" in text:
            raise ValueError(f"{name} does not fit the earlier settings record")
        out[at:at + len(text)] = text
    for name, at in MACS.items():
        mac = bytes.fromhex(fields[name].replace(":", ""))
        if len(mac) != 6:
            raise ValueError(f"{name} is not a MAC address")
        out[at:at + 6] = mac
    for name, (at, form) in NUMBERS.items():
        try:
            struct.pack_into(form, out, at, fields[name])
        except struct.error as exc:
            raise ValueError(f"{name} does not fit the earlier settings record") from exc
    struct.pack_into("<I", out, WORD_AT, WORD)
    return bytes(out).ljust(SECTOR, b"\xff")

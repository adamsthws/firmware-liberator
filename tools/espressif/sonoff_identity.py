"""A device's Sonoff identity: what of Sonoff's settings makes it the device its
eWeLink account knows, kept so that the device can go back to Sonoff's firmware
with no backup on the computer.

It is a few entries of Sonoff's NVS, 300 to 550 bytes: frame_params (the
device's id, its key, model and kind), data_backups (a copy of them), and on
some devices productId, channel_params or PID. Not its Wi-Fi - frame_params'
ssid and passwd are left out, as is ESP-IDF's own - nor its histories, logs,
radio calibration or the eWeLink certificates a POW Elite caches.

On Tasmota's layout the tool keeps it in one sector of its own at the very top
of the flash (SECTOR_AT), after Tasmota's filesystem: a partition entry names
it, and the sector says what it is itself - a magic, a version, a length and a
checksum - so it is found even if a reflash loses the entry. Leaving Tasmota,
it goes back into the settings the next firmware has (nvs()), where ESPHome
keeps it as it keeps Sonoff's own.

Where the device has none, it is rebuilt from the device's eWeLink account record
(from_account), which has the id, the key, the model and the kind. What the
record lacks Sonoff's firmware does without: frame_params' sha256, which it
sends neither in its dispatch nor its register, and the other entries
(docs/espressif-research.md says how that was shown).

An ESP8266's identity is kept in the same record (to_record, from_record),
made and read by the same code, but the chips differ in more than where it
is kept:

- **What it holds.** An ESP32's record holds NVS entries, each as hex, in
  version 1; an ESP8266's one entry, Sonoff's factory record (FACTORY,
  from_factory), as the JSON itself in version 2 - as hex it would not fit
  where it is kept. A record of any other shape is no one's (from_record).
- **Where it is kept.** The ESP32's in its sector (to_sector); an
  ESP8266's in the settings of the firmware it runs, as its bytes in
  ESPHome's and as text (to_text) in Tasmota's Rule3
  (esp8266_identity.py).
- **What going back writes from it.** An ESP32's entries go into an NVS
  partition (nvs), with Sonoff's official firmware; an ESP8266's factory
  record into Sonoff's encrypted stores, with the firmware eWeLink offers
  the device by its id, the SDK's files and a chip seal
  (routes/esp8266/sonoff.py, flash_of).
- **What is said when going back is chosen.** Sonoff's official firmware
  for an ESP32 is always to be had, so what the device keeps but only the
  helper reads (ESPHome's) is counted on; an ESP8266's firmware is had only
  from eWeLink's offer by the device's id, so only an identity read then,
  or the account's record, is (routes/esp8266/__init__.py,
  sonoff_without_backup).
"""

from __future__ import annotations

import base64
import binascii
import json
import re
import struct
import zlib
from dataclasses import dataclass, field
from typing import NamedTuple

try:
    from tools.espressif import nvs_image
    from tools.espressif.inspect_stock_nvs import parse
except ModuleNotFoundError:  # run as a script from tools/
    import nvs_image  # type: ignore[no-redef]
    from inspect_stock_nvs import parse  # type: ignore[no-redef]

SECTOR_AT = 0x3FF000
SECTOR_SIZE = 0x1000
MAGIC = b"SonoffID"
# The record: HEADER, then its entries as JSON (payload), each [namespace,
# key, kind, data]. Version 1: every entry's data as hex - the ESP32's, whose
# records are written as they always were. Version 2: an entry of kind
# "json" may hold its data as the JSON value itself - the ESP8266's factory
# record, which as hex would not fit where it is kept. A record is written
# at the lowest version that holds it; both are read.
VERSION = 1
VERSION_JSON = 2
HEADER = struct.Struct("<8sHHI")  # magic, version, length, CRC-32 of what follows
JSON_KIND = "json"
# (namespace, key) of the entries that are the identity.
KEPT = (("frame_params", "content"), ("data_backups", "content"), ("productId", "productId"),
        ("channel_params", "content"), ("PID", "content"))
WIFI_FIELDS = ("ssid", "passwd")
FRAME = ("frame_params", "content")
# An ESP8266's identity: Sonoff's factory record (esp8266_stores.FACTORY),
# whose fields the firmware needs are FACTORY_NEEDS, each a string - the
# device's id and key, as its eWeLink record has them, and its model. Not
# its uiid, which records written before the firmware kept one lack (a Dual
# R2's from 3.4.1), and for which 3.8.2 takes -1 where it is missing
# (docs/espressif-research.md, "The Dual R2's build"): the record is kept as
# the device has it.
FACTORY = ("factory", "content")
FACTORY_NEEDS = ("deviceid", "factory_apikey", "device_model")
# The record as text (to_text), where it is kept in text (Tasmota's Rule3):
# TEXT_PREFIX, then the record in URL-safe base64 without its padding - no
# space, '+' or '=', which a command line could take for something else.
TEXT_PREFIX = b"SonoffID:"
TEXT = re.compile(re.escape(TEXT_PREFIX) + rb"([A-Za-z0-9_-]+)")


class IdentityError(ValueError):
    pass


@dataclass(frozen=True)
class Identity:
    """An ESP32's NVS entries (KEPT), or an ESP8266's factory record (FACTORY)."""
    items: tuple[nvs_image.Item, ...] = field(repr=False)   # they hold the device's key

    def entry(self, where: tuple[str, str]) -> nvs_image.Item | None:
        """The entry at (namespace, key) `where`, or None."""
        return next((item for item in self.items if (item.namespace, item.key) == where), None)

    def frame(self) -> dict:
        """An ESP32's frame_params."""
        found = self.entry(FRAME)
        if found is None:
            raise IdentityError("the identity holds no frame_params")
        return json.loads(found.data.split(b"\0", 1)[0])

    @property
    def factory(self) -> dict:
        """An ESP8266's factory record."""
        found = self.entry(FACTORY)
        if found is None:
            raise IdentityError("the identity holds no factory record")
        return json.loads(found.data)

    @property
    def deviceid(self) -> str:
        return str((self.frame() if self.entry(FRAME) else self.factory).get("deviceid", ""))

    @property
    def model(self) -> str:
        return str(self.frame().get("model", "") if self.entry(FRAME) else self.factory.get("device_model", ""))


def frame_without_wifi(data: bytes) -> bytes:
    try:
        frame = json.loads(data.split(b"\0", 1)[0])
    except ValueError as exc:
        raise IdentityError("frame_params is not Sonoff's JSON") from exc
    if not isinstance(frame, dict) or not frame.get("deviceid") or not frame.get("apikey"):
        raise IdentityError("frame_params holds no device id and key")
    for name in WIFI_FIELDS:
        frame.pop(name, None)
    return json.dumps(frame, separators=(",", ":")).encode()


def from_nvs(partition: bytes) -> Identity | None:
    """The identity in a device's NVS partition, or None where it has none."""
    names, values = parse(partition)
    found = {}
    for (space, key), value in values.items():
        where = (names.get(space, ""), key)
        if where in KEPT and value.kind in (0x21, 0x41, 0x48):
            data = value.data[:value.size] if value.kind == 0x48 else value.data
            if where == FRAME:
                try:
                    data = frame_without_wifi(data)
                except IdentityError:
                    return None
            found[where] = nvs_image.Item(*where, "string" if value.kind == 0x21 else "blob",
                                          data.rstrip(b"\0") if value.kind == 0x21 else data)
    if FRAME not in found:
        return None
    return Identity(tuple(found[where] for where in KEPT if where in found))


def from_account(device: dict, dispatch: tuple[str, int], *, encrypted: bool) -> Identity:
    """The identity rebuilt from the device's eWeLink account record: its id
    (deviceid), its key (devicekey, which is frame_params' apikey and, where
    the firmware has one, its encrypt_key) and extra's model and uiid. Its
    dispatch server is the account's region's; `encrypted`, for the firmware
    of a classic ESP32 device, which also keeps encrypt_key."""
    extra = device.get("extra") or {}
    deviceid, key, model = device.get("deviceid"), device.get("devicekey"), extra.get("model")
    if not (deviceid and key and model and extra.get("uiid")):
        raise IdentityError("the eWeLink record lacks the device's id, key, model or kind")
    frame = {"init": "true", "uiid": int(extra["uiid"]), "deviceid": deviceid, "apikey": key, "model": model,
             "dis_server": dispatch[0], "dis_port": dispatch[1]}
    if encrypted:
        frame |= {"encrypt_key": key, "is_encrypt": True}
    backups = {"init": "true", "deviceid": deviceid, "apikey": key, "model": model}
    return Identity((
        nvs_image.Item(*FRAME, "blob", json.dumps(frame, separators=(",", ":")).encode()),
        nvs_image.Item("data_backups", "content", "blob", json.dumps(backups, separators=(",", ":")).encode()),
    ))


def from_factory(factory: object) -> Identity:
    """An ESP8266's identity: its factory record `factory`, if it has every
    field the firmware needs (FACTORY_NEEDS)."""
    if not isinstance(factory, dict) or not all(isinstance(factory.get(key), str) and factory[key]
                                                for key in FACTORY_NEEDS):
        raise IdentityError("the factory record lacks the device's id, key or model")
    return Identity((nvs_image.Item(*FACTORY, JSON_KIND, json.dumps(factory, separators=(",", ":")).encode()),))


def payload(identity: Identity) -> bytes:
    return json.dumps([[item.namespace, item.key, item.kind,
                        json.loads(item.data) if item.kind == JSON_KIND else item.data.hex()]
                       for item in identity.items], separators=(",", ":")).encode()


def to_record(identity: Identity) -> bytes:
    """The record that keeps it, on either chip: header, then the entries as
    JSON (payload)."""
    body = payload(identity)
    version = VERSION_JSON if any(item.kind == JSON_KIND for item in identity.items) else VERSION
    return HEADER.pack(MAGIC, version, len(body), zlib.crc32(body)) + body


def _item(space: object, key: object, kind: object, data: object, version: int) -> nvs_image.Item:
    if not (isinstance(space, str) and isinstance(key, str) and isinstance(kind, str)):
        raise TypeError("not an entry")
    if kind == JSON_KIND:
        if version < VERSION_JSON or isinstance(data, str) or (space, key) != FACTORY:
            raise TypeError("a JSON entry where its version holds none, or of another entry than the factory "
                            "record")
        return nvs_image.Item(space, key, kind, json.dumps(data, separators=(",", ":")).encode())
    return nvs_image.Item(space, key, kind, bytes.fromhex(data))  # type: ignore[arg-type]


# The deepest a record's JSON may nest: an entry is a list in a list, an
# ESP8266's factory record an object in it. A record nested deeper is no
# one's, refused before json.loads, which would raise RecursionError on one
# nested thousands deep.
MAX_DEPTH = 8


def _too_deep(body: bytes) -> bool:
    """Whether `body` opens more than MAX_DEPTH lists or objects at once, by
    its brackets outside its strings."""
    depth, in_text, escaped = 0, False, False
    for byte in body:
        if in_text:
            escaped, in_text = (False, True) if escaped else (byte == 0x5C, byte != 0x22)
        elif byte == 0x22:
            in_text = True
        elif byte in b"[{":
            depth += 1
            if depth > MAX_DEPTH:
                return True
        elif byte in b"]}":
            depth -= 1
    return False


def from_record(data: bytes, at: int = 0) -> Identity | None:
    """The identity a record at `at` in `data` keeps, or None where it is not
    a whole, unchanged record of a version known, holding an ESP32's
    frame_params (version 1, its entries as hex) or an ESP8266's factory
    record alone (version 2, as JSON)."""
    if len(data) < at + HEADER.size:
        return None
    magic, version, length, checksum = HEADER.unpack_from(data, at)
    body = data[at + HEADER.size:at + HEADER.size + length]
    if magic != MAGIC or version not in (VERSION, VERSION_JSON) or len(body) != length \
            or zlib.crc32(body) != checksum:
        return None
    try:
        if _too_deep(body):
            return None
        identity = Identity(tuple(_item(*entry, version) for entry in json.loads(body)))
        factory = identity.entry(FACTORY)
        if factory is not None:
            return from_factory(identity.factory) if len(identity.items) == 1 and factory.kind == JSON_KIND \
                and version == VERSION_JSON else None
    except (ValueError, TypeError, IdentityError, RecursionError):
        return None
    return identity if identity.entry(FRAME) is not None else None


def to_sector(identity: Identity) -> bytes:
    """The ESP32's sector that keeps it: the record, then erased."""
    record = to_record(identity)
    if len(record) > SECTOR_SIZE:
        raise IdentityError("the identity does not fit its sector")
    return record + b"\xff" * (SECTOR_SIZE - len(record))


def from_sector(sector: bytes) -> Identity | None:
    """What a sector keeps, or None where it is not a whole, unchanged record."""
    return from_record(sector)


def to_text(identity: Identity) -> bytes:
    """The record as text (TEXT_PREFIX, then base64), for a place that keeps
    text: Tasmota's rule on an ESP8266."""
    return TEXT_PREFIX + base64.urlsafe_b64encode(to_record(identity)).rstrip(b"=")


def from_text(text: bytes) -> bytes | None:
    """The record text (to_text) holds after its prefix, or None where it is
    not base64."""
    try:
        return base64.urlsafe_b64decode(text + b"=" * (-len(text) % 4))
    except (ValueError, binascii.Error):
        return None


class Kept(NamedTuple):
    """A whole record found in some bytes: where it is, whether as text
    (to_text) or as its bytes, and what it keeps."""
    where: range
    as_text: bool
    identity: Identity


def whole_records(data: bytes) -> list[Kept]:
    """Every whole record in `data`, as its bytes or as text, wherever it is,
    in the order it begins."""
    found = []
    at = data.find(MAGIC)
    while at >= 0:
        identity = from_record(data, at)
        if identity is not None:
            found.append(Kept(range(at, at + HEADER.size + HEADER.unpack_from(data, at)[2]), False, identity))
        at = data.find(MAGIC, at + 1)
    for text in TEXT.finditer(data):
        record = from_text(text[1])
        identity = None if record is None else from_record(record)
        if identity is not None and len(record) == HEADER.size + HEADER.unpack_from(record)[2]:
            found.append(Kept(range(text.start(), text.end()), True, identity))
    return sorted(found, key=lambda kept: kept.where.start)


def nvs(identity: Identity, size: int, wifi: tuple[str, str] | None = None) -> bytes:
    """An NVS partition of `size` holding the identity alone - with `wifi`, the
    network Sonoff's firmware is to join, in frame_params as it keeps it."""
    items = list(identity.items)
    if wifi is not None:
        frame = identity.frame() | {"ssid": wifi[0], "passwd": wifi[1]}
        items = [nvs_image.Item(*FRAME, "blob", json.dumps(frame, separators=(",", ":")).encode())
                 if (item.namespace, item.key) == FRAME else item for item in items]
    return nvs_image.build(items, size)

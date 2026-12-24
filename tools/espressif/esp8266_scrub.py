"""Take what is the owner's out of a copy of an ESP8266 Sonoff's whole flash
before it leaves the computer (tools/autoflash/readout_esp8266.py), as
scrub.py does for an ESP32's and tools/beken/scrub.py for a Beken's: its Wi-Fi
network's name and password, its eWeLink identity and its MACs, replaced by
made-up values of the same shape, so the copy keeps the device's layout.
Unlike an ESP32's, the copy does not start on the device it came from: its
Sonoff firmware checks a chip seal as it starts (below), which the scrub
makes for the made-up MAC's chip, so it starts on a chip whose OTP holds
that MAC and whose flash chip is the device's - in the emulator, as it is
where it was read there, else made an emulated device of an instance
(tools/espressif/emulator/esp8266/flash.py --readout, which makes the seal
again for the instance's chip). Seen in the emulator
(docs/espressif-research.md, "The chip seal (ESP8266)").

**Only what is known by its place is kept; all else is erased** (_known_places),
whatever the model: what a Tasmota or ESPHome it ran before left - its settings,
with a network and an MQTT password in clear, or the end of an app larger than
Sonoff's - the helper's own record and Wi-Fi sector, the timers some versions
write at 0x80000 as they restart, a store torn or gone, an energy history.
Nobody knows all that a flash may hold, so nothing is kept for not having been
found to name its owner. Only a whole flash laid out in one of two ways is
scrubbed (LAYOUTS, _held): 1 MB, or 4 MB with the first megabyte the same but
for its last sectors, which are at the 4 MB's end. Kept are:

- **boot.bin's sector and each app that is whole** (whole_apps), ending in its
  own CRC-32: Sonoff's and this project's published code. An app that is not is
  no more than data.
- **Sonoff's stores** (esp8266_stores.py, STORE_SECTORS): JSON records, encrypted
  under the key its app carries, each kept twice. Each is read and written
  again as the firmware writes it, its CRC good, from the fields STORE_FIELDS
  names alone, each taken out as it says, or made up whole where it is not of its
  shape. One not named, which no public flash's store has, is left out, as on an
  ESP32: to the firmware it is then a setting never made. One that is torn, marked gone or not all UTF-8 is erased, but read first,
  as far as it reads (_salvaged), and searched for as any other's. Where what
  names its owner does not read (OWNERS), it is not known what to search for,
  and the copy is refused.
- **The clear record it kept up to 3.0.1 instead** (esp8266_record.py), where no
  store reads and the live copy is one: both copies, live or not, each written
  again from its fields alone, so what follows them, not understood - from 2.9.0
  on a second key is there - goes whatever its length. A sector of the stores
  that is neither such a record nor empty is then refused.
- **What it keeps as it runs** (STATE, FLAG): the relay's state and power-on
  choice, inching, a meter's calibration, in clear; and its copy of eWeLink's CA.
  Only where no text is in it that no app of its has, and no part of a MAC: some
  version may keep timers there. Not at all on a model in IN_CLEAR
  (keeps_in_clear): the RF bridge keeps the code of each remote and sensor its
  owner taught it there, which anyone could send again at a gate or an alarm,
  and the iFan04's firmware has code to keep a Wi-Fi network's name and password.
- **The chip seal's word** at 0xF8000 (esp8266_seal.py), which holds the chip id -
  the MAC's last three bytes - XOR the flash chip's JEDEC id. Made again for
  the made-up MAC with the same flash id (esp8266_seal.flash_id), so the
  copy keeps which flash chip the device has and is sealed as any device's
  is, for the one chip its SDK parameters and factory record now name. Kept
  as it was, it would give the MAC's own half away. The MAC it goes by is the
  chip's own, as the SDK's parameters have it, never another. One that does not
  decode so (its flash id no chip this flash fits on), or where no such MAC is
  known, has its word zeroed, as it would only give the chip id away, and the
  copy then starts on no chip.
- **The radio's calibration**, where it has that shape (_is_calibration):
  Tasmota and ESPHome keep their settings in the same sector.
- **The SDK's own four sectors** at the flash's end, each byte by its place
  (esp8266_sdk.py).

Then every other copy of each value taken out - the MACs (either way
round, the soft access point's, and as text in every case and separator),
each identity and Wi-Fi value as text, JSON-escaped, hex and base64, and
each password's PMK - is replaced in what is left, as every family's scrub
replaces them (tools/autoflash/anonymise.py), but in the app images. Values
known from an identity a conversion kept (sonoff_identity.whole_records) are
among them.

Last, the copy is searched for every value taken out, in all those forms
(anonymise.check); and, this family's own (family_leftovers), looked at place by
place, by code of its own, whatever was noted: every sector must hold what is
known there, every field of a store what a made-up one is, or be erased.
Anything else raises Missed, and nothing is sent.
"""

from __future__ import annotations

import json
import re
from typing import Any, Iterable

from tools.autoflash import anonymise
from tools.autoflash.anonymise import MADE_UP_MAC, Missed, Taken, mac_bytes, made_up, replace_taken
from tools.autoflash.routes.esp8266 import images
from tools.autoflash.routes.esp8266.identity import STOCK_SLOT
from tools.beken import aes
from tools.espressif import (esp8266_boot, esp8266_image, esp8266_record, esp8266_sdk as sdk, esp8266_seal,
                             esp8266_stores as stores, sonoff_identity)
from tools.espressif.esp8266_sdk import MADE_UP_ROUTER, setup_name

SECTOR = stores.SECTOR
# The layouts a flash is scrubbed in, size map 2's (1 MB) and 4's (4 MB): what
# is kept where is known of these alone. One more in images.LAYOUTS is not
# taken until what is kept on it can be taken out here too.
LAYOUTS = (images.LAYOUTS["esp8266-1m"], images.LAYOUTS["esp8266-4m"])
# The sectors Sonoff's stores are kept in (esp8266_stores), each holding a
# record its firmware reads, or nothing.
STORE_SECTORS = stores.SECTORS
# What names the owner in each store, the settings then the factory record: a
# store erased because it does not read whole must have given one or the other.
OWNERS = ({"staSsid", "staPwd"}, {"deviceid", "factory_apikey", "sta_mac"})
# A field of a store that does not read whole, a text or a number: one with a
# byte a torn block turned to what no text holds is not one.
FIELD = re.compile(r'"(\w+)":("(?:[^"\\\0-\x1f\udc80-\udcff]|\\.)*"|-?\d+(?=[,}]))')
# A MAC not set, as a store's field holds one.
BLANK_MACS = (bytes(6).hex(":"), bytes([0xFF] * 6).hex(":"))
# The byte that says which copy of the settings is live, 0 or 1, and the three
# sectors in which its firmware keeps what it sets as it runs, two copies and a
# byte that says which (docs/espressif-research.md, "Sonoff's earlier record").
FLAG = esp8266_record.FLAG
STATE = (0x7C000, 0x7D000, 0x7E000)
# Its copy of eWeLink's CA, as its app holds it.
CA_AT = 0x7F000
# A text in STATE: four letters or more, plain, in UTF-8 or UTF-16.
TEXT = re.compile(rb"(?:(?:[ -~]|[\xc2-\xf4][\x80-\xbf]{1,3})\0?){4,}")
# The radio's calibration, below its init data: how long it is, how it starts,
# and a table in it, the same on every public flash read.
CALIBRATION_SIZE, CALIBRATION_HEAD = 628, bytes.fromhex("0000ff00")
CALIBRATION_TABLE_AT, CALIBRATION_TABLE = 0x80, bytes.fromhex("000001000200030000040104002001200220032004200024")
# The model Sonoff's firmware for the RF Bridge 433 calls itself. Its 3.6.2
# keeps the radio codes it learnt at 0x7C000 or 0x7D000 (docs/espressif-research.md,
# "The RF Bridge 433's build").
RF_BRIDGE = "PSF-BRA-GL"
# The model Sonoff's firmware for the iFan03 and iFan04 calls itself. It keeps
# a record of its own in clear, at 0x7C000 to 0x7EFFF: its 3.5.0 and 3.6.1 were
# seen to keep their power-on choices and what was on there, and both hold code
# to keep a Wi-Fi name and password there too (ewSsid, ewPwd), which nothing in
# either calls. Whether another version does is not known, and an update keeps
# what an earlier one wrote (docs/espressif-research.md, "The iFan04's build").
IFAN = "PSF-BFB-GL"
# The models whose firmware keeps, or has code to keep, what is its owner's
# outside the stores and in clear.
IN_CLEAR = (RF_BRIDGE, IFAN)
# eWeLink's own dispatch servers, by name, the same for everyone in a region.
EWELINK_HOST = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)*\.coolkit\.(cc|cn)")
DISPATCH_PORT = 443
# What a model is named, and what the texts STORE_FIELDS keeps hold, a number or
# a version: anything else in their place is made up.
MODEL = re.compile(r"[A-Z0-9]{3}-[A-Z0-9]{3}-[A-Z]{2}|")
KEPT_TEXT = re.compile(r"-?[0-9.]{0,15}")
# What becomes of each field of the stores' records (3.8.2's settings and
# factory record, as the emulator's donor holds them), and of the earlier
# record's: "wifi", starred; "identity", made up (made_up); "mac", the made-up
# MAC; "router", the made-up router MAC; "dispatch", kept where it is eWeLink's,
# else made up; "network", its setup network's name (setup_name); "setup", that
# network's password, kept where it is the firmware's own, else starred;
# "model", kept where it is one (MODEL); "kept", as it is where it is a number or
# KEPT_TEXT. Any other field is left out (_fields_made).
STORE_FIELDS = {
    "staSsid": "wifi", "staPwd": "wifi",
    "deviceid": "identity", "factory_apikey": "identity", "userApikey": "identity", "lanPwd": "identity",
    "otaSeq": "identity", "distorLastIp": "identity",
    "sta_mac": "mac", "sap_mac": "mac", "staBssid": "router",
    "distorHost": "dispatch", "sapSsid": "network", "sapPwd": "setup", "device_model": "model",
    **dict.fromkeys(("staBssidSet", "sapSsidLen", "sapChannel", "sapAuthMode", "sapSsidHidden",
                     "sapMaxConn", "sapBeaconInterval", "sapIpAddr", "sapNetmaskAddr", "sapGwAddr", "distorPort",
                     "sledState", "otaErrCode", "otaFlag", "otaVer", "otaBreakpoint", "lanEncFlag",
                     "ignoreDelFlag", "uiid"), "kept"),
}


def _held(flash: bytes) -> None:
    """Missed unless `flash` is whole, the size its header's map names, and
    laid out as one of LAYOUTS: cut short, the SDK's fields would be written
    past its end; on another, what is kept where is not known."""
    try:
        named = esp8266_boot.layout(flash)
    except ValueError as exc:
        raise Missed(f"the device's start-up code does not say how its memory is laid out ({exc}), so where it "
                     "keeps what is yours is not known") from None
    if named.size != len(flash):
        raise Missed(f"the device's memory is {len(flash):,} bytes, not the {named.size:,} its start-up code says, "
                     "so where it keeps what is yours is not known")
    if named not in LAYOUTS:
        raise Missed(f"the device's memory is laid out for {named.size:,} bytes with its second firmware at "
                     f"0x{named.user2:x}, not as the devices this tool can anonymise are, so where it keeps what is "
                     "yours is not known")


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


def key_of(flash: bytes) -> bytes | None:
    """The key the stores are kept under, found in an app on the flash
    against a sound record (esp8266_stores.find_key), or None where the flash
    keeps the earlier record instead (as esp8266_record.kept tells them
    apart). Missed where it keeps neither: what it keeps could not be read, so
    not taken out."""
    try:
        return stores.key_of(flash, (flash[app.start:app.stop] for app in apps(flash)))
    except ValueError:
        if esp8266_record.holds(flash):
            return None
        raise Missed("no app on the device holds the key its stores are kept under, so they could not be "
                     "anonymised") from None


def records(flash: bytes, key: bytes | None, kept: list[range]) -> list[tuple[int, bool, bytes]]:
    """Every sector holding a store's record, outside `kept`: (where, whether
    sound, its body), each found by its first block decrypting under `key`
    to the start of a JSON object. None where there is no key (key_of)."""
    if key is None:
        return []
    round_keys = aes.expand_key(key)
    found = []
    for at in range(0, len(flash), SECTOR):
        if any(at in area for area in kept):
            continue
        record = _header(flash[at:at + SECTOR])
        if record and aes.decrypt_block(round_keys, record[1][:aes.BLOCK]).startswith(b'{"'):
            found.append((at, *record))
    return found


def earlier(flash: bytes, kept: list[range]) -> list[int]:
    """Every sector holding an earlier record by its word, outside `kept`."""
    found = []
    for at in range(0, len(flash), SECTOR):
        try:
            esp8266_record.read(flash[at:at + SECTOR])
        except ValueError:
            continue
        if not any(at in area for area in kept):
            found.append(at)
    return found


def _made_up_whole(value: Any, taken: Taken, what: str) -> Any:
    """`value` made up, of its own type, for a field not known: every text in
    it (made_up), noted in `taken` as `what`, the names in it made up too, and
    every number 0. A flag (True, False) or null is kept: it can name nobody."""
    if isinstance(value, str):
        raw = value.encode("utf-8", "surrogateescape")
        taken.value(raw, made_up(raw), what)
        return made_up(raw).decode()
    if isinstance(value, list):
        return [_made_up_whole(item, taken, what) for item in value]
    if isinstance(value, dict):
        return {made_up(name): _made_up_whole(item, taken, what) for name, item in value.items()}
    if isinstance(value, bool) or value is None:
        return value
    return type(value)(0)


def _field(name: str, value: Any, taken: Taken) -> Any:
    """A store field's value as the copy keeps it (STORE_FIELDS), what it
    replaced noted in `taken`."""
    what = STORE_FIELDS.get(name)
    if what == "kept" and (isinstance(value, int) or isinstance(value, str) and KEPT_TEXT.fullmatch(value)):
        return value
    if not isinstance(value, str) or what in (None, "kept", "identity"):
        return _made_up_whole(value, taken, name)
    raw = value.encode("utf-8", "surrogateescape")   # a byte that is not UTF-8 as it is in the flash
    new = made_up(raw).decode()
    if what == "wifi":
        new = "*" * len(value)
        taken.wifi(*((raw, b"") if name == "staSsid" else (b"", raw)))
    elif what == "setup":
        new = value if raw == sdk.SETUP_PASSWORD else "*" * len(value)
    elif what == "network":
        new = setup_name(raw).decode()
    elif (what == "dispatch" and EWELINK_HOST.fullmatch(value) or what == "model" and MODEL.fullmatch(value)
          or value.lower() in BLANK_MACS):
        new = value
    elif what in ("mac", "router") and mac_bytes(value):
        made = mac_bytes(MADE_UP_MAC if what == "mac" else MADE_UP_ROUTER) or b""
        taken.mac(mac_bytes(value) or b"", made)
        new = made.hex(":" if ":" in value else "-") if ":" in value or "-" in value else made.hex()
        new = new.upper() if value.isupper() else new
    taken.value(raw, new, name)
    return new


def _fields_made(fields: dict[str, Any], taken: Taken) -> dict[str, Any]:
    """A record's fields as the copy keeps them (_field), a store's, an earlier
    record's or a kept identity's; its server's port the usual one where the
    server is not eWeLink's. One STORE_FIELDS does not name is left out, its name
    with it, what it holds noted."""
    made = {name: _field(name, value, taken) for name, value in fields.items()}
    made = {name: value for name, value in made.items() if name in STORE_FIELDS}
    if made.get("distorHost") != fields.get("distorHost") and "distorPort" in made:
        made["distorPort"] = DISPATCH_PORT
    return made


def _left_in(fields: dict[str, Any]) -> bool:
    """Whether a copy's record holds what may be its owner's, by its fields
    alone, whatever was noted: any that is not as a made-up one is."""
    for name, value in fields.items():
        what = STORE_FIELDS.get(name)
        if what is None:
            return True
        if isinstance(value, str) and what != "identity":
            fine = {"wifi": not value.strip("*"), "setup": value.encode() == sdk.SETUP_PASSWORD or not value.strip("*"),
                    "network": setup_name(value.encode()) == value.encode(),
                    "dispatch": EWELINK_HOST.fullmatch(value), "model": MODEL.fullmatch(value),
                    "kept": KEPT_TEXT.fullmatch(value),
                    **dict.fromkeys(("mac", "router"), value.lower() in BLANK_MACS
                                    or mac_bytes(value) in (mac_bytes(MADE_UP_MAC), mac_bytes(MADE_UP_ROUTER)))}[what]
            if not fine and (what in ("wifi", "setup") or made_up(value) != value):
                return True
        elif not (what == "kept" and isinstance(value, int)) and _made_up_whole(value, Taken(), name) != value:
            return True
    return False


def _read(body: bytes, key: bytes) -> Any:
    """A record's body read, or None where it does not read as JSON."""
    try:
        return json.loads(aes.cbc_decrypt(key, stores.IV, body))
    except (ValueError, RecursionError):   # nested too deep to read, say
        return None


def _salvaged(sector: bytes, key: bytes) -> tuple[list[tuple[str, Any]], bool]:
    """The fields a store's sector that is not written again holds, whatever
    its header says: all of its JSON, bytes that are not UTF-8 let be, or
    else each field in it that reads (FIELD); and whether they are enough to
    know what to search for (OWNERS), as all of its JSON is."""
    round_keys, plain, before = aes.expand_key(key), b"", stores.IV
    for at in range(stores.HEADER.size, SECTOR - aes.BLOCK + 1, aes.BLOCK):
        block = sector[at:at + aes.BLOCK]
        plain += bytes(a ^ b for a, b in zip(aes.decrypt_block(round_keys, block), before))
        before = block
    text = plain.decode("utf-8", "surrogateescape")
    try:
        whole, _end = json.JSONDecoder(strict=False).raw_decode(text)
        if isinstance(whole, dict):
            return list(whole.items()), True
    except (ValueError, RecursionError):
        pass
    fields = [(name, json.loads(value)) for name, value in FIELD.findall(text)]
    return fields, any(owner <= {name for name, _value in fields} for owner in OWNERS)


def _stores(flash: bytes, key: bytes | None, kept: list[range], taken: Taken) -> dict[int, bytes]:
    """Each sector of the stores (STORE_SECTORS) as the copy has it: its record
    taken out (_fields_made) and written again, or erased. Every record's
    fields are read first, wherever it is, an erased one's too (_salvaged), so a
    value one names is taken out of all; Missed where an erased one's do not
    read, but for a kept identity there, whose own do. An earlier record
    is read alike, and written again only where the flash keeps its settings in
    one, `key` None: any other store there is then Missed."""
    found = records(flash, key, kept)
    taken.whole.update({body: "a store's record as it was" for _at, _sound, body in found})
    read = {at: (_read(body, key) if sound and key else None) for at, sound, body in found}
    made = {at: _fields_made(record, taken) for at, record in read.items() if isinstance(record, dict)}
    older = {at: _fields_made(esp8266_record.read(flash[at:at + SECTOR]), taken) for at in earlier(flash, kept)}
    # Under a key not known, one is still told by its CRC, wherever it is.
    sound = {at for at in range(0, len(flash), SECTOR)
             if stores.sound(flash[at:at + SECTOR]) and not any(at in area for area in kept)}
    for at in sorted({*read, *STORE_SECTORS, *sound} - made.keys() - older.keys()):
        sector = flash[at:at + SECTOR]
        if len(set(sector)) == 1 or sonoff_identity.whole_records(sector):
            continue
        fields, enough = _salvaged(sector, key) if key else ([], False)
        if not enough:
            raise Missed(f"what its Sonoff firmware's settings hold at 0x{at:x} does not read, so what to take out of "
                         "the rest of the copy is not known")
        for name, value in fields:
            _field(name, value, taken)
    out = dict.fromkeys(STORE_SECTORS, b"\xff" * SECTOR)
    if key:
        out.update({at: stores.written(fields, key) for at, fields in made.items() if at in out})
    else:
        out.update({at: esp8266_record.written(fields) for at, fields in older.items() if at in esp8266_record.COPIES})
    return out


# What says an identity record a conversion kept is there, whole or not: its
# magic, its text's prefix (sonoff_identity.to_text), and its magic within base64 -
# where the text begins, its prefix lost, or further into a longer text.
TRACES = (sonoff_identity.MAGIC, sonoff_identity.TEXT_PREFIX, *anonymise.base64_within(sonoff_identity.MAGIC))


def whole_identities(flash: bytes, code: list[range]) -> list[sonoff_identity.Kept]:
    """Every whole identity record in `flash`, as text or as its bytes
    (sonoff_identity.whole_records), outside `code`: an ESP8266's or an
    ESP32's."""
    return [kept for kept in sonoff_identity.whole_records(flash) if not any(kept.where.start in area for area in code)]


def _fields_of(identity: sonoff_identity.Identity) -> list[tuple[str, Any]]:
    """What an identity record holds, field by field: an ESP8266's factory
    record's; each of an ESP32's entries' JSON fields, or the entry whole,
    by its key, where it is not a JSON object."""
    if identity.entry(sonoff_identity.FACTORY) is not None:
        return list(identity.factory.items())
    fields: list[tuple[str, Any]] = []
    for item in identity.items:
        try:
            value = json.loads(item.data.split(b"\0", 1)[0])
        except (ValueError, RecursionError):
            value = None
        fields += value.items() if isinstance(value, dict) else [(item.key, item.data.decode("utf-8", "replace"))]
    return fields


def keeps_in_clear(flash: bytes, key: bytes | None, code: list[range], model: str = "") -> bool:
    """Whether anything says `flash` is of a model in IN_CLEAR: `model`, the
    firmware model of the kind it was read out as; its name anywhere in the
    flash, as an app holds it, whole or not, or the earlier record; or the
    device_model of a store's record, sound or not, or of an identity a
    conversion kept."""
    named = [_read(body, key) for _at, _sound, body in records(flash, key, code) if key]
    named += [dict(_fields_of(kept.identity)) for kept in whole_identities(flash, code)]
    return (model in IN_CLEAR or any(name.encode() in flash for name in IN_CLEAR)
            or any(isinstance(record, dict) and record.get("device_model") in IN_CLEAR for record in named))


def whole_apps(flash: bytes) -> list[range]:
    """Those of its app images (apps) that are whole: no longer than Sonoff's
    updater writes one (STOCK_SLOT), and ending in their own CRC-32, as every
    Sonoff app seen does, and the installer. A header saying its app is longer
    than it is would have what is past it kept too, and one an app was written
    over in part anything. One not whole is erased with the rest, but Missed
    where it is the one the device starts: the copy would not start without
    it."""
    code = apps(flash)
    whole = [app for app in code if len(app) <= STOCK_SLOT
             and esp8266_image.sealed(flash[app.start:app.stop]) == flash[app.start:app.stop]]
    if whole != code:
        try:
            start = esp8266_boot.chosen(flash[esp8266_boot.live_params(flash):][:8], esp8266_boot.layout(flash)).start
        except ValueError as exc:
            raise Missed(f"one of its apps is not whole, and which it starts is not known ({exc})") from None
        if start not in [app.start for app in whole]:
            raise Missed(f"the app it starts, at 0x{start:x}, is not whole, so may hold something of its owner's")
    return whole


def _is_calibration(sector: bytes) -> bool:
    """Whether a sector holds the radio's calibration, and nothing after it."""
    table = sector[CALIBRATION_TABLE_AT:CALIBRATION_TABLE_AT + len(CALIBRATION_TABLE)]
    return (sector.startswith(CALIBRATION_HEAD) and table == CALIBRATION_TABLE
            and not sector[CALIBRATION_SIZE:].strip(b"\xff"))


def _names_someone(sector: bytes, code: list[bytes], taken: Taken) -> bool:
    """Whether a sector its firmware writes in clear holds what may be its
    owner's: a text that none of its apps (`code`) has, a value taken out, or the
    end of a MAC, either way round."""
    return (any(not any(text.strip(b"\0") in app for app in code) for text in TEXT.findall(sector))
            or any(tail in sector for mac in taken.macs for tail in (mac[3:], mac[:2:-1]))
            or bool(anonymise.leftovers(sector, taken)))


def _is_ca(sector: bytes, code: list[bytes]) -> bool:
    """Whether a sector holds no more than one of its apps (`code`) does, as
    its copy of eWeLink's CA."""
    return any(sector.rstrip(b"\xff").rstrip(b"\0") in app for app in code)


def _known_places(flash: bytes, code: list[range], in_clear: bool, taken: Taken) -> list[range]:
    """Where a flash holds what is known by its place, so kept: boot.bin's
    sector, the apps (`code`), the stores' sectors (each written again or
    erased: _stores), the seal's (_seal), the byte that says which settings are
    live, the radio's calibration where it is that, the SDK's (esp8266_sdk), and,
    but on a model that is `in_clear`, what the firmware keeps as it runs where it
    names no one, and its copy of a CA its app holds."""
    size = len(flash)
    held = [flash[app.start:app.stop] for app in code]
    kept = [range(SECTOR), *code, *(range(at, at + SECTOR) for at in (*STORE_SECTORS, esp8266_seal.AT)),
            range(size - 4 * SECTOR, size)]
    if flash[FLAG] in (0, 1):
        kept.append(range(FLAG, FLAG + 1))
    if _is_calibration(flash[size - 5 * SECTOR:size - 4 * SECTOR]):
        kept.append(range(size - 5 * SECTOR, size - 4 * SECTOR))
    if not in_clear:
        if not any(_names_someone(flash[at:at + SECTOR], held, taken) for at in STATE):
            kept += [range(at, at + SECTOR) for at in STATE]
        sector = flash[CA_AT:CA_AT + SECTOR]
        if _is_ca(sector, held) and not anonymise.leftovers(sector, taken):
            kept.append(range(CA_AT, CA_AT + SECTOR))
    return kept


def _between(kept: list[range], size: int) -> list[range]:
    """What of a flash of `size` bytes is in none of `kept`."""
    room, at = [], 0
    for area in sorted(kept, key=lambda area: area.start):
        if area.start > at:
            room.append(range(at, area.start))
        at = max(at, area.stop)
    return room + ([range(at, size)] if at < size else [])


def _written(out: bytearray, at: int, data: bytes) -> int:
    """`data` put at `at` in `out`; 1 where that changed anything."""
    changed = out[at:at + len(data)] != data
    out[at:at + len(data)] = data
    return int(changed)


def _chip_mac(flash: bytes) -> bytes | None:
    """The chip's own MAC as its SDK keeps it, in the live parameters, else in
    the other copy; None where neither has one."""
    for params in (esp8266_boot.live_params(flash), esp8266_boot.other_params(flash)):
        mac = flash[params + esp8266_boot.PARAMS_STATION_MAC:][:6]
        if mac.hex(":") not in BLANK_MACS:
            return mac
    return None


def _seal(flash: bytes, taken: Taken) -> bytes:
    """The chip seal's sector for the copy, its word made again for the made-up
    MAC, the flash chip's id kept; zeroed where the chip's own MAC (_chip_mac) is
    not known or the seal does not decode for it. No other MAC is tried: the
    seal holds the chip's alone, which the factory record's need not be, and a
    wrong one, a router's say, gives what looks like a flash chip's id a few
    times in 256 (esp8266_seal.flash_id). The rest of the sector, the factory's
    filler, is erased: Sonoff's firmware reads the word alone
    (esp8266_seal.sealed)."""
    sector = flash[esp8266_seal.AT:esp8266_seal.AT + SECTOR]
    blank = b"\xff" * SECTOR
    if esp8266_seal.word(sector) in (0, 0xFFFFFFFF):
        return blank
    mac = _chip_mac(flash)
    made = taken.macs.get(mac) if mac else None
    flash_id = esp8266_seal.flash_id(sector, esp8266_seal.chip_id(mac.hex()), len(flash)) if mac and made else None
    if made is None or flash_id is None:
        return esp8266_seal.with_word(blank, 0)
    return esp8266_seal.sealed(esp8266_seal.chip_id(made.hex()), flash_id)


def scrub(flash: bytes, macs: Iterable[str] = (), values: Iterable[str] = (),
          taken: Taken | None = None, model: str = "") -> tuple[bytes, int]:
    """`flash` with what is the device's and its owner's taken out, and how
    many places were changed. `macs` and `values`: what else is known of the
    device (its MAC and eWeLink id, as its account gives them), taken out
    and searched for too. `model`: the firmware model of the kind it was read
    out as (keeps_in_clear). What was taken out is noted in `taken`, with this
    family's own searches. Missed where anything is left, or where `flash` is
    not one it knows (_held)."""
    _held(flash)
    out = bytearray(flash)
    taken = Taken() if taken is None else taken
    code = taken.kept = whole_apps(flash)
    key = key_of(flash)
    end = range(len(flash) - 4 * SECTOR, len(flash))
    at_end = sdk.cleared(flash, taken)
    for mac in macs:
        if mac_bytes(mac):
            taken.mac(mac_bytes(mac) or b"", mac_bytes(MADE_UP_MAC) or b"")
    for value in values:
        taken.value(value, made_up(value), "an identity the account gives")
    in_clear = keeps_in_clear(flash, key, code, model)
    for kept in whole_identities(flash, code):
        _fields_made(dict(_fields_of(kept.identity)), taken)
    settled = _stores(flash, key, code, taken)
    changed = sum(_written(out, at, sector) for at, sector in settled.items())
    changed += sum(_written(out, end.start + at, at_end[at:at + SECTOR]) for at in range(0, len(end), SECTOR))
    changed += _written(out, esp8266_seal.AT, _seal(flash, taken))
    changed += sum(_written(out, area.start, b"\xff" * len(area))
                   for area in _between(_known_places(flash, code, in_clear, taken), len(flash)))
    # What was just made is kept: no value is there, and bytes of it changed by
    # chance would spoil a record or the SDK's check.
    changed += replace_taken(out, taken, [*code, *(range(at, at + SECTOR) for at in settled), end])
    taken.checks.append(lambda copy: family_leftovers(copy, flash, taken, key, code, in_clear))
    anonymise.check({anonymise.FLASH: bytes(out)}, taken)
    return bytes(out), changed


def _store_left(sector: bytes, at: int, key: bytes | None) -> bool:
    """Whether a copy's sector of the stores holds anything but a record that
    names no one: neither erased nor the form the flash keeps (`key`), a field
    not made up or not known, or something after it."""
    if sector == b"\xff" * SECTOR:
        return False
    if key is None:
        try:
            return at not in esp8266_record.COPIES or bool(
                esp8266_record.rest(sector).strip(b"\0\xff")) or _left_in(esp8266_record.read(sector))
        except ValueError:
            return True
    record = _header(sector)
    fields = _read(record[1], key) if record and record[0] else None
    if record is None or not isinstance(fields, dict) or sector[stores.HEADER.size + len(record[1]):].strip(b"\0\xff"):
        return True
    return _left_in(fields)


def family_leftovers(out: bytes, flash: bytes, taken: Taken, key: bytes | None, code: list[range],
                     in_clear: bool = False) -> list[str]:
    """What an ESP8266 copy alone may still hold, looked at place by place and
    named by what it is: each sector outside the apps (`code`) must be erased or
    hold what is known there, whatever was noted. Asked of the places here, not of
    _known_places, so a mistake there is found."""
    bare, erased = bytearray(out), b"\xff" * SECTOR
    for app in code:
        bare[app.start:app.stop] = b"\xff" * len(app)
    held = [out[app.start:app.stop] for app in code]
    left = set(sdk.left(out))
    for at in range(SECTOR, len(out) - 4 * SECTOR, SECTOR):
        sector = bytes(bare[at:at + SECTOR])
        if sector == erased:
            continue
        if at in STORE_SECTORS:
            if _store_left(sector, at, key):
                left.add(f"a store at 0x{at:x}")
        elif at == esp8266_seal.AT:
            word = esp8266_seal.word(sector)
            if esp8266_seal.with_word(sector, 0xFFFFFFFF) != erased or word not in (0, 0xFFFFFFFF) and (
                    esp8266_seal.flash_id(sector, esp8266_seal.chip_id(MADE_UP_MAC), len(out)) is None
                    or word == esp8266_seal.word(flash[at:at + SECTOR])):
                left.add("the chip seal")
        elif not (at == FLAG and sector[0] in (0, 1) and sector[1:] == erased[1:]
                  or at in STATE and not in_clear and not _names_someone(sector, held, taken)
                  or at == CA_AT and not in_clear and _is_ca(sector, held)
                  or at == len(out) - 5 * SECTOR and _is_calibration(sector)):
            left.add(f"what is not known at 0x{at:x}")
    if any(trace in bare for trace in TRACES):
        left.add("a kept Sonoff identity")
    return sorted(left)

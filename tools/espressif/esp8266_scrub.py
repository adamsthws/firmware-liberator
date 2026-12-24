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

Only a whole flash laid out as every kind's is scrubbed (LAYOUT, _held): where
the SDK's parameters are goes by the size its header names, and on a larger
flash Sonoff's firmware may keep more of its owner's above the first megabyte,
as the POW's keeps its energy history (devices/sonoff-pow/research.md), which
nothing here takes out.

What Sonoff's 3.8.2 keeps (docs/espressif-research.md, the update path and
the chip seal):

- **Its stores** (esp8266_stores.py): JSON records, encrypted under the key
  its app carries, each kept twice. Every sector of the flash whose record
  decrypts under that key is one, wherever it is: each is read, its fields
  taken out by STORE_FIELDS (a field not named there made up whole: every
  letter and digit of its text, in any script, and every number, made 0 but
  the first, its shape and type kept), and written again as the firmware
  writes it, its CRC good. One that is not sound - torn, or marked gone - is never read
  by the firmware, so is erased whole, as is any other sector of the stores
  (STORE_SECTORS) that does not read: what it holds cannot be taken out.
- **The SDK's parameters** (esp8266_boot.py): the station MAC, and the soft
  access point's name made from it (ESP_XXXXXX), in each copy; and the
  SDK's own Wi-Fi (SDK_STATION, SDK_SAVED), which need not be the stores':
  each network's name and password starred in its field, whatever its
  length, the station's BSSID made up and its PMK zeroed.
- **The chip seal** at 0xF8000 (esp8266_seal.py), which holds the chip id -
  the MAC's last three bytes - XOR the flash chip's JEDEC id. Made again for
  the made-up MAC with the same flash id (esp8266_seal.flash_id), so the
  copy keeps which flash chip the device has and is sealed as any device's
  is, for the one chip its SDK parameters and factory record now name. Kept
  as it was, it would give the MAC's own half away: so the copy no longer
  starts on its device's chip. A seal that does not decode so (its flash id
  not a chip of this flash's size) has its word zeroed, as it would only
  give the chip id away, and the copy then starts on no chip. The rest of
  its sector is the factory's filler, kept: it names nothing.
- **What a firmware keeps outside its stores, in clear**: on a flash of a
  model in IN_CLEAR (keeps_in_clear). Sonoff's RF bridge keeps the code of
  each remote and sensor its owner taught it, which anyone could send again
  at a gate or an alarm; the iFan04's firmware has code to keep a Wi-Fi
  network's name and password. Where and how is known of some of
  their versions alone, so nothing there is read to be taken out: all is
  erased but what is known to hold none (clear_room); a store's field not
  named in STORE_FIELDS is left out, its name with it (_known); and an app
  is kept only where it is whole (whole_apps). A radio code found in the
  shape the RF bridge's 3.6.2 keeps it in (RADIO_SLOT) is noted first, to be
  replaced in what is kept. No other device's flash is changed by this.
- **Its timers** (TIMERS), of which each holds up to three texts, such
  as what it switches: some versions write them there as they restart
  themselves, and any reads them and erases the sector only after such a
  restart, so one can still hold them. Erased whole, on every copy: a
  start needs none, and asks eWeLink for them.
- **The helper's tail** (routes/esp8266/images.py, RECORD_AT to TAIL_END):
  the run's record - the device's MAC as its SHA-256 - and the Wi-Fi sector,
  from a conversion before, erased: Sonoff's firmware keeps nothing there.
- **The identity a conversion kept** (esp8266_identity.py): the factory
  record in sonoff_identity's record, as text in Tasmota's Rule3 (and the
  older copies of its settings) or as its bytes in ESPHome's settings,
  which a device converted before may still hold. Every whole record is
  found, wherever it is and in either form (sonoff_identity.whole_records),
  its fields taken as a store's are (STORE_FIELDS), so they are replaced
  with the rest - even where the stores themselves are torn and read
  nothing - an ESP32's record's too, whose entries' fields are taken
  alike. An ESP8266's is written again in its place, in its form, with its
  fields made up. Anything else that says it is such a record (TRACES) -
  its magic, its text's prefix, or its magic in base64 where the prefix is
  lost - is one not whole, damaged or torn, or an ESP32's, and what it
  holds cannot be read to be taken out (version 2 holds the factory
  record as plain JSON): what holds it is erased (container), as a store
  that does not read is - Tasmota's rule, the 512 bytes of ESPHome's
  preferences, else its sector. Never more: where it runs on past what
  holds it, or what holds it is what the device cannot do without (the
  app images, the seal's sector, the radio's init data, the SDK's
  parameters: untouchable), nothing is erased and the copy is refused.

Then every other copy of each value taken out - the MACs (either way
round, the soft access point's, and as text in every case and separator),
each identity and Wi-Fi value as text, JSON-escaped, hex and base64, and
each password's PMK - is replaced throughout, as every family's scrub
replaces them (tools/autoflash/anonymise.py), but in the app images, which
are Sonoff's and this project's published code. The radio's init data at
0xFC000 (esp8266_boot.Layout.init_data) is kept: Espressif's defaults,
holding no identity, and read only by the SDK (under Tasmota and ESPHome
the sector is the radio's calibration instead). (0xFB000, below it, is
Sonoff's calibration, and where Tasmota and ESPHome keep their settings:
esp8266_identity.SETTINGS_AT; docs/espressif-research.md, "Radio
calibration on an ESP8266".)

Last, the copy is searched for every value taken out, in all those forms
(anonymise.check); and, this family's own, every store in it read again,
each sector of the stores found erased or a sound record, the SDK's Wi-Fi
fields found starred or empty, the seal made again, its timers, the helper's
tail and all that a copy of a model in IN_CLEAR must have erased found so, its records
found with no field not known, no whole kept identity left holding a value taken out, and
nothing else left that says it is such a record (TRACES): anything left
raises Missed, and nothing is sent.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass
from typing import Any, Iterable

from tools.autoflash import anonymise
from tools.autoflash.anonymise import (MADE_UP_MAC, MIN_LEN, Missed, Taken, mac_bytes, mac_forms, made_up,
                                       replace_taken, star_field)
from tools.autoflash.routes.esp8266 import images
from tools.autoflash.routes.esp8266.identity import STOCK_SLOT
from tools.beken import aes
from tools.espressif import (esp8266_boot, esp8266_identity, esp8266_image, esp8266_seal,
                             esp8266_stores as stores, sonoff_identity)

SECTOR = stores.SECTOR
# The one layout a flash is scrubbed in, every kind's today: what is kept where
# is known of it alone. A second in images.LAYOUTS is not taken until what is
# kept on it can be taken out here too.
LAYOUT = images.LAYOUTS["esp8266-1m"]
# The sectors Sonoff's stores are kept in (esp8266_stores), each holding a
# record its firmware reads, or nothing. One the scrub does not write again
# as a sound record - torn, under another key, not a record at all - is
# erased: what it holds cannot be read, so cannot be taken out. The device
# is back on its own flash by then; only the copy is scrubbed.
STORE_SECTORS = stores.SECTORS
# The run's record and the Wi-Fi sector a conversion before left.
TAIL = range(images.RECORD_AT, images.TAIL_END)
# Where Sonoff's firmware keeps its timers over a restart of its own: the
# sector between its app slots, which no app reaches (docs/espressif-research.md,
# "Its timers over a restart (ESP8266)").
TIMERS = range(0x80000, 0x81000)
# The made-up MAC a copy holds in place of its router's, beside the one in
# place of the device's (anonymise.MADE_UP_MAC).
MADE_UP_ROUTER = "12:34:56:00:00:01"
# The password Sonoff's firmware gives the device's own setup network.
SETUP_PASSWORD = "12345678"
# The model Sonoff's firmware for the RF Bridge 433 calls itself, and what
# holds a radio code it learnt as its 3.6.2 keeps them, at 0x7C000 or 0x7D000:
# a byte that says the slot is used, 18 hexadecimal digits, and a 0
# (docs/espressif-research.md, "The RF Bridge 433's build").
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
RADIO_SLOT = re.compile(rb"[\0\1]([0-9A-Fa-f]{18})\0")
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
# AP name at PARAMS_AP_SSID and its length before it match the public S26R2
# dump's, as does a station never given a network: its name and password 0s,
# its BSSID erased). The station's network; its BSSID, after a byte saying
# whether it is set; then its PMK, the 32 bytes after its password, unnamed
# there (on public flashes on Sonoff's 1.6.0, 2.9.0 and 3.0.1 they are the PMK
# its name and password make), zeroed whole whatever they hold: the first saved
# network's is a copy at 0x3E4, taken out by its value (Taken.pmks); and the
# networks the SDK keeps besides (wifi_station_ap_number_set, at most five),
# the first named there, the four after it inferred from the 400 bytes that
# follow, a network's 100 each. Sonoff's 3.8.2 writes none of them (the
# emulator's parameters after it joined its network hold none), but its
# versions up to 3.0.1 write the station's and the first of those besides,
# as laid out here, and an update to 3.8.2 leaves them (seen in the emulator).
SDK_STATION = SdkNetwork(0x0C, 0x10, 0x37)
SDK_BSSID = 0x31
SDK_PMK = 0x78
SDK_SAVED = tuple(SdkNetwork(0x140 + 100 * n, 0x144 + 100 * n, 0x164 + 100 * n) for n in range(5))
# The soft AP's password, the device's own setup network's.
SDK_AP_PASSWORD = 0xD4


def _held(flash: bytes) -> None:
    """Missed unless `flash` is whole, the size its header's map names, and
    laid out as LAYOUT: cut short, the SDK's fields would be written past its
    end; larger, what is above LAYOUT's would be sent as read."""
    try:
        named = esp8266_boot.layout(flash)
    except ValueError as exc:
        raise Missed(f"the device's start-up code does not say how its memory is laid out ({exc}), so where it "
                     "keeps what is yours is not known") from None
    if named.size != len(flash):
        raise Missed(f"the device's memory is {len(flash):,} bytes, not the {named.size:,} its start-up code says, "
                     "so where it keeps what is yours is not known")
    if named != LAYOUT:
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


def key_of(flash: bytes) -> bytes:
    """The key the stores are kept under, found in an app on the flash
    against a sound record (esp8266_stores.find_key). Missed if none is: the
    stores could not be read, so not taken out."""
    try:
        return stores.key_of(flash, (flash[app.start:app.stop] for app in apps(flash)))
    except ValueError:
        raise Missed("no app on the device holds the key its stores are kept under, so they could not be "
                     "anonymised") from None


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


def _made_up_number(value: int | float) -> int | float:
    """A number made up, as JSON writes it the same length: its sign and
    first significant digit kept, the rest 0s (made_up), but a fraction's
    last digit, which is the first that keeps its length (100.001 for
    123.456: 100.000 would be written 100.0); its exponent kept. Infinite
    or not a number, it is kept."""
    text = repr(value)
    sign, digits = ("-", text[1:]) if text.startswith("-") else ("", text)
    if isinstance(value, int):
        return int(sign + made_up(digits))
    mantissa, e, exponent = digits.partition("e")
    first = len(mantissa) - len(mantissa.lstrip("0.")) + 1   # through its first significant digit
    if not math.isfinite(value) or first >= len(mantissa):
        return value
    kept = mantissa[:first] + made_up("0" + mantissa[first:-1])[1:]
    for last in ("123456789" if mantissa[-1] != "0" else "0"):
        new = float(sign + kept + last + e + exponent)
        if len(repr(new)) == len(text):
            return new
    return float(sign + kept + "0" + e + exponent)   # read back shorter: _kept_again erases its record


def _made_up_whole(value: Any) -> Any:
    """`value` made up, of its own type, for a field not known: every text in
    it (made_up) and every number (_made_up_number), each its length kept,
    so a record made up is as long. A flag (True, False) or null is kept:
    it can name nobody."""
    if isinstance(value, str):
        return made_up(value)
    if isinstance(value, list):
        return [_made_up_whole(item) for item in value]
    if isinstance(value, dict):
        return {name: _made_up_whole(item) for name, item in value.items()}
    if isinstance(value, bool) or value is None:
        return value
    if isinstance(value, (int, float)):
        return _made_up_number(value)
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
    except (ValueError, RecursionError):   # nested too deep to read, say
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


def _known(fields: dict[str, Any]) -> dict[str, Any]:
    """`fields` but those STORE_FIELDS does not name, whose names, or whose
    flags one by one, could themselves hold a radio code."""
    return {name: value for name, value in fields.items() if name in STORE_FIELDS}


def _stores(flash: bytes, out: bytearray, key: bytes, kept: list[range], taken: Taken,
            in_clear: bool) -> tuple[int, list[range]]:
    """Every store's record taken out (STORE_FIELDS) and written again, an
    unsound one erased, and every sector of the stores (STORE_SECTORS) not
    written again so erased too; how many, and where each now is. Every
    record's fields are read first, so a value one names is taken out of
    all. One `in_clear` (keeps_in_clear) keeps only the fields known (_known)."""
    found = records(flash, key, kept)
    read = {at: (_read(body, key) if sound else None) for at, sound, body in found}
    made = {at: {name: _field(name, value, taken) for name, value in record.items()}
            for at, record in read.items() if isinstance(record, dict)}
    if in_clear:
        made = {at: _known(fields) for at, fields in made.items()}
    changed, written, rewritten = 0, [], set()
    for at, _sound, body in found:
        taken.whole[body] = "a store's record as it was"
        if at in made:
            out[at:at + SECTOR] = stores.written({name: _in_text(value, taken) for name, value in made[at].items()},
                                                 key)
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


# What says an identity record is there, whole or not: its magic, its
# text's prefix (sonoff_identity.to_text), and its magic within base64 -
# where the text begins, its prefix lost, or further into a longer text.
TRACES = (sonoff_identity.MAGIC, sonoff_identity.TEXT_PREFIX, *anonymise.base64_within(sonoff_identity.MAGIC))


def whole_identities(flash: bytes, code: list[range]) -> list[sonoff_identity.Kept]:
    """Every whole identity record in `flash`, as text or as its bytes
    (sonoff_identity.whole_records), outside `code`: an ESP8266's or an
    ESP32's."""
    return [kept for kept in sonoff_identity.whole_records(flash) if not any(kept.where.start in area for area in code)]


def kept_identities(flash: bytes, code: list[range]) -> list[sonoff_identity.Kept]:
    """Every whole ESP8266 identity record a conversion kept, outside
    `code` (whole_identities): an ESP32's, which no ESP8266 keeps, is no
    ESP8266's."""
    return [kept for kept in whole_identities(flash, code) if kept.identity.entry(sonoff_identity.FACTORY) is not None]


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


def _kept_identity(flash: bytes, code: list[range], taken: Taken,
                   in_clear: bool) -> list[tuple[sonoff_identity.Kept, dict[str, Any]]]:
    """The fields of every whole identity record in the flash, an ESP32's
    too, noted to be replaced wherever they are (_field), as a store's
    are; each ESP8266 one (kept_identities), with its factory record's
    fields as made up, only those known (_known) where `in_clear`
    (keeps_in_clear)."""
    made = []
    for kept in whole_identities(flash, code):
        fields = {name: _field(name, value, taken) for name, value in _fields_of(kept.identity)}
        if kept.identity.entry(sonoff_identity.FACTORY) is not None:
            made.append((kept, _known(fields) if in_clear else fields))
    return made


BASE64_RUN = re.compile(rb"[A-Za-z0-9+/_-]*")


def _extent(flash: bytes, at: int, trace: bytes) -> range:
    """How far a record whose trace `trace` is at `at` may reach: as its
    bytes, as far as its header says (a sector at most, as no record is
    longer: sonoff_identity.to_sector); as text, its run of base64 - its
    magic the start of its text's prefix too, so read as text there."""
    if trace == sonoff_identity.MAGIC and flash.startswith(sonoff_identity.TEXT_PREFIX, at):
        trace = sonoff_identity.TEXT_PREFIX
    if trace == sonoff_identity.MAGIC and at + sonoff_identity.HEADER.size <= len(flash):
        length = sonoff_identity.HEADER.unpack_from(flash, at)[2]
        return range(at, min(len(flash), at + sonoff_identity.HEADER.size + min(length, SECTOR)))
    run = BASE64_RUN.match(flash, at + (len(trace) if trace == sonoff_identity.TEXT_PREFIX else 0))
    return range(at, max(at + len(trace), run.end() if run else 0))


def traces(flash: bytes, code: list[range]) -> list[range]:
    """Where `flash` holds anything that says it is an identity record
    (TRACES) outside `code` and outside every whole ESP8266 record: one
    damaged or torn, its text without its prefix, or an ESP32's; each as
    far as it may reach (_extent)."""
    whole = [kept.where for kept in kept_identities(flash, code)]
    found = set()
    for trace in TRACES:
        at = flash.find(trace)
        while at >= 0:
            if not any(at in area for area in (*code, *whole)):
                found.add(_extent(flash, at, trace))
            at = flash.find(trace, at + 1)
    return sorted(found, key=lambda where: (where.start, where.stop))


def container(where: range) -> range:
    """What holds a trace of a record at `where`, to be erased whole, as
    the firmware that wrote it keeps it: Tasmota's rule, in a sector its
    settings are kept in (esp8266_identity.TASMOTA_RULES_AT); the 512 bytes
    of ESPHome's preferences (esp8266_identity.ESPHOME_BYTES) at the start
    of theirs; else its sector. Missed where it runs on past the end of
    what holds it - its header's length garbage, say: what is beyond is
    not known to be the record's, so is not erased, and the copy is not
    sent."""
    sector = where.start - where.start % SECTOR
    offset = where.start - sector
    held = range(sector, sector + SECTOR)
    rules = esp8266_identity.TASMOTA_RULES_AT
    if sector in esp8266_identity.SETTINGS_SECTORS:
        if rules <= offset < rules + esp8266_identity.TASMOTA_RULE_SETS * esp8266_identity.TASMOTA_RULE_SIZE:
            rule = sector + rules + (offset - rules) // esp8266_identity.TASMOTA_RULE_SIZE \
                * esp8266_identity.TASMOTA_RULE_SIZE
            held = range(rule, rule + esp8266_identity.TASMOTA_RULE_SIZE)
        elif sector == esp8266_identity.SETTINGS_AT and offset < esp8266_identity.ESPHOME_BYTES:
            held = range(sector, sector + esp8266_identity.ESPHOME_BYTES)
    if where.stop > held.stop:
        raise Missed(f"what looks like a kept Sonoff identity at 0x{where.start:x} runs on past what would hold "
                     f"it, at 0x{held.stop:x}, so it could not be erased to anonymise it")
    return held


def untouchable(flash: bytes, code: list[range]) -> dict[str, range]:
    """What erasing a trace must never reach, by what it is: the app images
    (`code`), the chip seal's sector, and the SDK's own at the top of the
    flash - the radio's init data, the parameters' two copies and their
    flag."""
    top = esp8266_boot.layout(flash)
    return {**{f"the app at 0x{app.start:x}": app for app in code},
            "the chip seal's sector": range(esp8266_seal.AT, esp8266_seal.AT + SECTOR),
            "the radio's init data and the SDK's parameters": range(top.init_data, top.size)}


def _traces_erased(out: bytearray, code: list[range]) -> list[range]:
    """What holds each trace of a record in `out` (traces) erased
    (container): what such a record holds cannot be read to be taken out.
    Missed - the copy not sent - where what holds one reaches what the device
    cannot do without (untouchable). What was erased."""
    erased = []
    keep = untouchable(bytes(out), code)
    for where in traces(bytes(out), code):
        held = container(where)
        for what, area in keep.items():
            if held.start < area.stop and area.start < held.stop:
                raise Missed(f"what looks like a kept Sonoff identity at 0x{where.start:x} is held where "
                             f"{what} is, which is not erased, so it could not be anonymised")
        if held not in erased:
            out[held.start:held.stop] = b"\xff" * len(held)
            erased.append(held)
    return erased


def _kept_again(out: bytearray, kept_made: list[tuple[sonoff_identity.Kept, dict[str, Any]]],
                taken: Taken) -> list[range]:
    """Every identity record a conversion kept written again where it was,
    in its form, its fields as made up (_kept_identity) with every value
    taken out replaced in their text; erased where made up it is not the
    same length (it is, as made_up and _made_up_number keep each value's,
    but for a fraction of 17 digits whose made-up form reads back shorter,
    and text JSON escapes - not ASCII, say - whose made-up form it does not).
    Where each now is."""
    written = []
    for kept, fields in kept_made:
        made = sonoff_identity.from_factory({name: _in_text(value, taken) for name, value in fields.items()})
        again = sonoff_identity.to_text(made) if kept.as_text else sonoff_identity.to_record(made)
        size = len(kept.where)
        out[kept.where.start:kept.where.stop] = again if len(again) == size else b"\xff" * size
        written.append(kept.where)
    return written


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


def keeps_in_clear(flash: bytes, key: bytes, code: list[range], model: str = "") -> bool:
    """Whether anything says `flash` is of a model in IN_CLEAR: `model`, the
    firmware model of the kind it was read out as; its name anywhere in the
    flash, as an app holds it, whole or not; or the device_model of a store's
    record, sound or not, or of an identity a conversion kept."""
    named = [_read(body, key) for _at, _sound, body in records(flash, key, code)]
    named += [kept.identity.factory for kept in kept_identities(flash, code)]
    return (model in IN_CLEAR or any(name.encode() in flash for name in IN_CLEAR)
            or any(isinstance(record, dict) and record.get("device_model") in IN_CLEAR for record in named))


def whole_apps(flash: bytes, code: list[range]) -> list[range]:
    """Those of its app images (`code`) that are whole, on a flash of a model
    in IN_CLEAR: no longer than Sonoff's updater writes one (STOCK_SLOT), and
    ending in their own CRC-32, as every Sonoff app seen does, and the
    installer. A header saying its app is longer than it is would have what
    is past it kept too. One not whole is erased with the rest (clear_room),
    but Missed where it is the one the device starts: the copy would not
    start without it."""
    whole = [app for app in code if len(app) <= STOCK_SLOT
             and esp8266_image.sealed(flash[app.start:app.stop]) == flash[app.start:app.stop]]
    if whole != code:
        start = esp8266_boot.chosen(flash[esp8266_boot.live_params(flash):][:8], LAYOUT).start
        if start not in [app.start for app in whole]:
            raise Missed(f"the app it starts, at 0x{start:x}, is not whole, so may hold something of its owner's")
    return whole


def clear_room(flash: bytes, code: list[range]) -> list[range]:
    """Where a flash of a model in IN_CLEAR may hold what is its owner's in
    clear, a radio code or a Wi-Fi password: all of it but
    boot.bin's sector, the app images (`code`), the stores' sectors (each
    written again or erased: _stores), the seal's word, and the radio's init
    data and the SDK's parameters, which the SDK alone writes. So its own
    records from 0x7A000, 0x80000, what is left after each app, and the
    settings of a Tasmota or ESPHome it ran before are in it."""
    top = esp8266_boot.layout(flash)
    kept = [range(SECTOR), *code, *(range(at, at + SECTOR) for at in STORE_SECTORS),
            *(range(esp8266_seal.AT + at, esp8266_seal.AT + at + 1) for at in esp8266_seal.OFFSETS),
            range(top.init_data, top.size)]
    room, at = [], 0
    for area in sorted(kept, key=lambda area: area.start):
        if area.start > at:
            room.append(range(at, area.start))
        at = max(at, area.stop)
    return room


def _radio_codes(flash: bytes, room: list[range], taken: Taken) -> None:
    """Each radio code in `room` in the shape 3.6.2 keeps it in (RADIO_SLOT),
    noted to be replaced wherever else it is: its digits as they are, and the
    9 bytes they write, whose hex is those digits in either case
    (anonymise.text_forms)."""
    for area in room:
        for slot in RADIO_SLOT.finditer(flash, area.start, area.stop):
            digits = slot[1].decode()
            taken.value(digits, made_up(digits), "a radio code it learnt")
            taken.value(bytes.fromhex(digits), bytes.fromhex(made_up(digits)), "a radio code it learnt")


def _erased(out: bytearray, areas: Iterable[range]) -> int:
    """Each of `areas` erased in `out`; how many held anything."""
    changed = 0
    for area in areas:
        if out[area.start:area.stop] != b"\xff" * len(area):
            out[area.start:area.stop] = b"\xff" * len(area)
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
    new = 0
    for old, made in taken.macs.items():
        flash_id = esp8266_seal.flash_id(sector, int.from_bytes(old[3:], "big"), len(flash))
        if flash_id is not None:
            new = int.from_bytes(made[3:], "big") ^ flash_id
            break
    out[esp8266_seal.AT:esp8266_seal.AT + SECTOR] = esp8266_seal.with_word(sector, new)
    return 1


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
    code = taken.kept = apps(flash)
    key = key_of(flash)
    _params(flash, taken)
    for mac in macs:
        if mac_bytes(mac):
            taken.mac(mac_bytes(mac), mac_bytes(MADE_UP_MAC))
    for value in values:
        taken.value(value, made_up(value), "an identity the account gives")
    in_clear = keeps_in_clear(flash, key, code, model)
    if in_clear:
        code = taken.kept = whole_apps(flash, code)
    room = clear_room(flash, code) if in_clear else []
    _radio_codes(flash, room, taken)
    kept_made = _kept_identity(flash, code, taken, in_clear)
    changed, written = _stores(flash, out, key, code, taken, in_clear)
    kept = _kept_again(out, kept_made, taken)
    changed += len(kept)
    written += kept
    changed += _sdk_wifi(flash, out, taken)
    changed += _seal(flash, out, taken)
    changed += _erased(out, [TAIL, TIMERS, *room])
    # The rewritten records are kept too: written under the stores' key, no
    # value is there as it was, and bytes of them changed would spoil them.
    changed += replace_taken(out, taken, code + written)
    # Last, so a record a replacement spoilt is erased too.
    changed += len(_traces_erased(out, code))
    taken.checks.append(lambda copy: family_leftovers(copy, flash, taken, key, code, room))
    anonymise.check({anonymise.FLASH: bytes(out)}, taken)
    return bytes(out), changed


def leftovers(out: bytes, flash: bytes, taken: Taken, key: bytes, code: list[range]) -> list[str]:
    """What of `taken` `out` still holds outside the app images: what every
    family's search finds (anonymise.leftovers), and this family's own
    (family_leftovers). Named by what it is."""
    return sorted({*anonymise.leftovers(out, taken, code), *family_leftovers(out, flash, taken, key, code)})


def family_leftovers(out: bytes, flash: bytes, taken: Taken, key: bytes, code: list[range],
                     room: Iterable[range] = ()) -> list[str]:
    """What an ESP8266 copy alone may still hold: a record that reads with
    a value or MAC taken out in it, a store that does not read, the SDK's
    Wi-Fi, the seal as it was, its timers, the helper's tail, a whole identity record
    a conversion kept that holds a value taken out, anything else that says
    it is one (traces), and, of a model in IN_CLEAR, anything at all in
    `room` (clear_room) and a field not known (_known)."""
    # Its values as the stores' JSON holds them: escaped, where not ASCII.
    secrets = [form for old in taken.values for form in (old, anonymise.escaped(old))]
    secrets += [form for mac in taken.macs for form in mac_forms(mac)[2:]]
    left = {f"a kept Sonoff identity at 0x{kept.where.start:x}" for kept in kept_identities(out, code)
            if any(secret in sonoff_identity.to_record(kept.identity) for secret in secrets if len(secret) >= MIN_LEN)}
    left |= {f"a kept Sonoff identity, not whole or an ESP32's, at 0x{where.start:x}" for where in traces(out, code)}
    for at, _sound, body in records(out, key, code):
        try:
            plain = aes.cbc_decrypt(key, stores.IV, body)
        except ValueError:
            plain = body
        fields = _read(body, key) if room else None
        if (any(secret in plain for secret in secrets if len(secret) >= MIN_LEN)
                or isinstance(fields, dict) and _known(fields) != fields):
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
    if out[TAIL.start:TAIL.stop].strip(b"\xff"):
        left.add("the helper's tail")
    if out[TIMERS.start:TIMERS.stop].strip(b"\xff"):
        left.add("its timers")
    if any(out[area.start:area.stop].strip(b"\xff") for area in room):
        left.add("what its firmware may keep its owner's in, in clear")
    return sorted(left)

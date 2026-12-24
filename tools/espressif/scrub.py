"""Take what is the owner's out of a copy of a device's whole flash before the
copy leaves the computer (tools/autoflash/readout_espressif.py): their Wi-Fi
networks, eWeLink account, history and schedules, and what names the device.

What is sent is what is listed here, and nothing else. A list of what to take
out sends whatever is not on it: that is how earlier releases sent the key of
the owner's eWeLink account and the networks a device was on before. So:

- **The settings (NVS)**: each value a firmware would find (nvs_store.py) is
  kept only where RULES lists its namespace and key, as its rule leaves it. One
  not listed is dropped, as is a value not of the form its rule expects: to the
  firmware it is then a setting never made, as on a device fresh from the
  factory, which every firmware has to start with. A setting kept as JSON is
  held to its fields in the same way. What an entry replaced, erased or torn
  left behind is cleared, whatever it is.
- **The rest of the flash**: the firmware images, each checked whole, are
  Sonoff's own published code, the same on every device, and stay byte for
  byte, as does the partition table; which of them starts (otadata) stays too.
  Everything else is made erased flash: what follows an image in its slot, a
  slot with no whole image, every other partition (file systems, crash dumps,
  certificates), and what no partition covers, where a conversion keeps the
  device's identity.
- **The eFuses** (efuse): the chip's settings and its calibration are kept, and
  its MAC made up. Its unique number, the blocks for keys and the ones left to
  the maker are made 0s.

What names the device is replaced by a made-up value of its shape
(anonymise.made_up), so the copy starts in the emulator as the kind it is: the
identity only matters to eWeLink's servers, which an emulated copy never meets.
The account's key is made the device's own made-up one, as the emulator's
stand-in for eWeLink gives: a firmware that meets another account puts its
settings back to their defaults (docs/espressif-research.md, the Dual R3's work
mode). A network's name and password are starred at their length.

Each value taken out is noted in a Taken, from every entry that ever held one,
and every other copy of it goes too, in any form (anonymise.replace_taken).
Then scrub_check.py searches the copy by itself, by place and by shape, before
it is sent.

A setting a new firmware keeps that is not listed is lost to a readout. That is
the price: read the firmware for it, or list it here once it is known to name
nobody.
"""

from __future__ import annotations

import json
import re
import struct
from dataclasses import dataclass
from typing import Any, Callable

from tools.autoflash.anonymise import MADE_UP_MAC, Taken, mac_bytes, made_up, replace_taken, star_field
from tools.espressif import ais_records, flashmap, nvs_store
from tools.espressif.analyze_vendor_ota import parse_esp_image

ERASED = 0xFF
MADE_MAC = bytes.fromhex(MADE_UP_MAC.replace(":", ""))


@dataclass
class Scrubbing:
    """One copy being scrubbed: what was taken out of it, and what the owner's
    account key is made (the device's own, made up), where it is known."""
    taken: Taken
    account: bytes = b""


# What a rule makes of a value: one as long, or None for a value to drop.
Rule = Callable[[bytes, Scrubbing], "bytes | None"]


# A value's rules ---------------------------------------------------------------

def number(data: bytes, _to: Scrubbing) -> bytes:
    """A number: its key is only ever given one (scrub drops another kind)."""
    return data


def table(most: int) -> Rule:
    """A binary table measured of the chip or its meter, of at most this size."""
    return lambda data, _to: data if len(data) <= most else None


def zeros(data: bytes, _to: Scrubbing) -> bytes:
    return bytes(len(data))


def unset(data: bytes, _to: Scrubbing) -> bytes:
    """As ESP-IDF's Wi-Fi keeps a setting never given."""
    return bytes([ERASED]) * len(data)


def headed(data: bytes, _to: Scrubbing) -> bytes:
    """One of the ais SDK's records, its magic and version alone kept: the rest
    is as a record not yet filled in."""
    header = data[:4] if struct.pack("<H", ais_records.MAGIC) == data[:2] else b""
    return header.ljust(len(data), b"\0")


def network(data: bytes, to: Scrubbing) -> bytes:
    """ESP-IDF's record of a network's name: its length, then 32 bytes."""
    if len(data) != 36 or not data[4:].strip(b"\0\xff"):
        return unset(data, to)
    _note(data[4:], to, name=True)
    out = bytearray(data)
    named = star_field(out, 4, 32, struct.unpack_from("<I", data)[0])
    return struct.pack("<I", len(named)) + (b"*" * len(named)).ljust(32, b"\0")


def password(data: bytes, to: Scrubbing) -> bytes:
    _note(data, to, name=False)
    return _starred(data)


# One of ESP-IDF's five networks of before (nvs.net80211 sta.apinfo), each
# this long: its name's length and name, its password, its access point's MAC
# and its key (PMK).
AP_ENTRY = 140
AP_NAME, AP_PASSWORD, AP_MAC, AP_PMK = (4, 32), (36, 65), (101, 6), (107, 32)


def networks(data: bytes, to: Scrubbing) -> bytes:
    """The networks a device was on, all of them made never given."""
    for at in range(0, len(data), AP_ENTRY):
        one = data[at:at + AP_ENTRY]
        _note(one[AP_NAME[0]:sum(AP_NAME)], to, name=True)
        _note(one[AP_PASSWORD[0]:sum(AP_PASSWORD)], to, name=False)
        router(one[AP_MAC[0]:sum(AP_MAC)], to)
    return unset(data, to)


def router(data: bytes, to: Scrubbing) -> bytes:
    """An access point's MAC, which finds its street on a map."""
    to.taken.mac(data, MADE_MAC)
    return unset(data, to)


def own_mac(data: bytes, to: Scrubbing) -> bytes | None:
    """The device's MAC, or one made from it."""
    if len(data) != 6:
        return None
    return data if not data.strip(b"\xff") else _mac(data, to)


def identity(what: str) -> Rule:
    """Text that names the device, and only that text."""
    def rule(data: bytes, to: Scrubbing) -> bytes:
        return _made(data, to, what)
    return rule


def account_record(data: bytes, to: Scrubbing) -> bytes:
    """The ais SDK's record of the account the device is paired to
    (ewelink_device or device, info): its key, 36 characters from byte 4."""
    if len(data) < 5 or not data[4:].strip(b"\0\xff"):
        return headed(data, to)
    return headed(data[:4], to) + _account(data[4:], to)


def lan_record(data: bytes, to: Scrubbing) -> bytes:
    """The ais SDK's lan record: a flag, then the key its local control is
    opened with, the device's own."""
    return headed(data[:4], to) + data[4:5] + _made(data[5:], to, "the LAN key")


def pair_record(data: bytes, to: Scrubbing) -> bytes:
    """The ais SDK's pair record: its network starred, its eWeLink server kept.
    One of a layout not known is blanked past its header."""
    layout = ais_records.pair_fields(data)
    if layout is None:
        return headed(data, to)
    out = bytearray(headed(data, to))
    out[ais_records.PAIR_PORT:ais_records.PAIR_PORT + 2] = data[ais_records.PAIR_PORT:ais_records.PAIR_PORT + 2]
    for name, (at, size) in layout.items():
        value = data[at:at + size]
        if name == "host":
            text = value.split(b"\0", 1)[0]
            out[at:at + size] = (text if HOST.fullmatch(text.decode("latin1")) else b"").ljust(size, b"\0")
        else:
            _note(value, to, name=name == "ssid")
            out[at:at + size] = _starred(value)
    return bytes(out)


def factory_record(data: bytes, to: Scrubbing) -> bytes:
    """The ais SDK's factory record: the device's identity made up, its model
    and kind kept, and its SHA-256 made good. One not known is blanked past its
    header. Its two MACs are no kin of the chip's own."""
    if not ais_records.is_factory(data):
        return headed(data, to)
    out = bytearray(data)
    for name, (at, size) in ais_records.FACTORY_FIELDS.items():
        value = data[at:at + size]
        text = value.split(b"\0", 1)[0]
        if name == "device_model" and MODEL.fullmatch(text.decode("latin1")):
            made = text
        elif name.endswith("_mac"):
            made = _mac_text(value, to)
        else:
            made = _made(value, to, name)
        out[at:at + size] = made[:size].ljust(size, b"\0")
    return ais_records.resealed(bytes(out))


# A JSON setting's fields -------------------------------------------------------

# What a field becomes: its new value, or None for a field to leave out.
Field = Callable[[Any, Scrubbing], Any]
HOST = re.compile(r"[a-z0-9-]+(\.[a-z0-9-]+)*\.coolkit\.(cc|cn)")
MODEL = re.compile(r"[A-Za-z0-9-]{3,32}")
CALIBRATION = re.compile(r"[0-9.,\[\]-]{1,200}")


def plain(value: Any, _to: Scrubbing) -> Any:
    """A setting or a reading: a number no longer than one, or yes or no."""
    if isinstance(value, bool) or value in ("true", "false", "on", "off"):
        return value
    return value if isinstance(value, (int, float)) and abs(value) < 10 ** 9 else None


def matching(form: re.Pattern[str]) -> Field:
    return lambda value, _to: value if isinstance(value, str) and form.fullmatch(value) else None


def made_text(what: str) -> Field:
    def field(value: Any, to: Scrubbing) -> str | None:
        return _made(_bytes(value), to, what).decode("latin1") if isinstance(value, str) else None
    return field


def account_text(value: Any, to: Scrubbing) -> str | None:
    return _account(_bytes(value), to).decode("latin1") if isinstance(value, str) else None


def starred(name: bool) -> Field:
    def field(value: Any, to: Scrubbing) -> str | None:
        if not isinstance(value, str):
            return None
        _note(_bytes(value), to, name=name)
        return "*" * len(_bytes(value))
    return field


def settings(**fields: Field) -> Rule:
    """A setting kept as one JSON object, only these fields of it kept (a name
    with N in it stands for one per relay or meter channel), padded to its
    length with spaces."""
    def rule(data: bytes, to: Scrubbing) -> bytes | None:
        text, ended, _rest = data.partition(b"\0")
        kept = {}
        try:
            held = _read(text)
            if not isinstance(held, dict):
                return None
            for name, value in held.items():
                field = fields.get(name) or fields.get(re.sub(r"\d+", "N", name))
                made = field(value, to) if field else None
                if made is not None:
                    kept[name] = made
            out = _bytes(json.dumps(kept, ensure_ascii=False, separators=(",", ":")))
        except ValueError:
            return None
        out = out[:-1].ljust(len(text) - 1) + b"}"
        return (out + ended).ljust(len(data), b"\0") if len(out) == len(text) else None
    return rule


def _read(text: bytes) -> Any:
    """JSON as a firmware wrote it, which may hold a network's name or password
    in no known encoding: _bytes gives each text's own bytes again."""
    return json.loads(text.decode("utf-8", "surrogateescape"))


def _bytes(text: str) -> bytes:
    return text.encode("utf-8", "surrogateescape")


# What rules do with a value ----------------------------------------------------

def _note(field: bytes, to: Scrubbing, *, name: bool) -> None:
    """Each text a Wi-Fi field holds, one a cleared field kept the end of too."""
    for text in re.findall(rb"[^\0\xff]+", field):
        if text.strip(b"*"):
            to.taken.wifi(**({"name": text} if name else {"password": text}))


def _starred(field: bytes) -> bytes:
    out = bytearray(field)
    star_field(out, 0, len(out))
    return bytes(out)


def _made(data: bytes, to: Scrubbing, what: str, made: bytes = b"") -> bytes:
    """The text at the start of `data` made up - or `made`, where it is as
    long - and nothing after it."""
    texts = re.findall(rb"[^\0\xff]+", data)
    for text in texts:
        to.taken.value(text, made if len(made) == len(text) else made_up(text), what)
    text = data.split(b"\0", 1)[0]
    if not text.strip(b"\xff"):
        return bytes(len(data)) if texts else data
    return (made if len(made) == len(text) else made_up(text)).ljust(len(data), b"\0")


def _account(data: bytes, to: Scrubbing) -> bytes:
    return _made(data, to, "the owner's eWeLink account key", to.account)


def _mac(mac: bytes, to: Scrubbing) -> bytes:
    """What `mac` is made: what is already set for it (the chip's own, and
    those the firmware makes from it), itself where it is made up, else the
    made-up one."""
    if mac in to.taken.macs:
        return to.taken.macs[mac]
    if (bytes([mac[0] & ~2]) + mac[1:5]) == bytes([MADE_MAC[0] & ~2]) + MADE_MAC[1:5]:
        return mac
    to.taken.mac(mac, MADE_MAC)
    return MADE_MAC


def _mac_text(field: bytes, to: Scrubbing) -> bytes:
    """A MAC written as text, in its own way of writing it."""
    text = field.split(b"\0", 1)[0]
    mac = mac_bytes(text.decode("latin1"))
    if mac is None:
        return _made(field, to, "a MAC")
    digits = iter((_mac(mac, to).hex().upper() if text == text.upper() else _mac(mac, to).hex()).encode())
    return bytes(byte if byte in b":-" else next(digits) for byte in text)


# What is kept ------------------------------------------------------------------

IDENTITY = {name: made_text(name) for name in ("deviceid", "apikey", "encrypt_key", "devicekey", "sha256")}
INIT, KIND = {"init": plain}, {"model": matching(MODEL), "uiid": plain}
# Inching has two forms (tools/autoflash/inching.py), their names told apart by case.
RELAYS = {name: plain for name in ("pulseNstate", "pulseNtime", "pulseNaction", "pulseNState", "pulseNTime",
                                   "startupN", "chlNstate")}
# The Dual R3's motor (docs/espressif-research.md#the-dual-r3s-work-mode).
MOTOR = {name: plain for name in ("deviceMode", "calibrate_time", "motorCalibrate", "calibrateWay", "motorLocation",
                                  "limitCurrent", "motorDriverReverse", "motorKeyReverse", "motorSwMode")}
LIMITS = {name: plain for name in ("thresholdCN", "thresholdPN", "thresholdVN", "needToClear", "testModeFlag",
                                   "eemcType", "volChgFlg", "chlLockFlg", "upgradeResult")}
# ESP-IDF's own Wi-Fi settings that say how the radio is used, on which channel.
RADIO = ("opmode", "auto.conn", "bcn.interval", "bssid.set", "lorate", "ap.authmode", "ap.chan", "ap.ftm_r",
         "ap.hidden", "ap.max.conn", "ap.p_cipher", "ap.phybw", "ap.phym", "ap.pmf_e", "ap.pmf_r", "ap.sndchan",
         "sta.authmode", "sta.btm_e", "sta.chan", "sta.lis_intval", "sta.mbo_e", "sta.minauth", "sta.minrssi",
         "sta.phybw", "sta.phym", "sta.pmf_e", "sta.pmf_r", "sta.rrm_e", "sta.scan_method", "sta.sort_method")
# Every value of a device's settings that is kept, by its namespace and key (N
# in a key stands for its number), and what is made of it. Seen on real devices
# and public dumps of each firmware; what is not here is dropped, among it:
# each switching's time (evtLogName), energy and climate histories (histEnergy,
# thHisData), the owner's climate rules (auto), the keys and phones Bluetooth
# knows (bt_config.conf), and Matter's certificates and fabrics.
RULES: dict[tuple[str, str], Rule] = {
    # ESP-IDF's.
    **{("nvs.net80211", key): number for key in RADIO},
    ("nvs.net80211", "sta.ssid"): network,
    ("nvs.net80211", "sta.pswd"): password,
    ("nvs.net80211", "sta.pmk"): zeros,
    ("nvs.net80211", "sta.apinfo"): networks,
    ("nvs.net80211", "sta.apsw"): table(2),     # which of those networks is next
    ("nvs.net80211", "sta.bssid"): router,
    ("nvs.net80211", "sta.mac"): own_mac,
    ("nvs.net80211", "ap.mac"): own_mac,
    ("nvs.net80211", "ap.ssid"): unset,         # its setup network's, which has its device id
    ("nvs.net80211", "ap.passwd"): unset,
    ("nvs.net80211", "ap.pmk"): zeros,
    ("nvs.net80211", "country"): unset,
    ("phy", "cal_data"): table(1904),
    ("phy", "cal_mac"): own_mac,
    ("phy", "cal_version"): number,
    ("misc", "log"): table(4),
    # Sonoff's, on every firmware but the ais SDK's.
    ("frame_params", "content"): settings(
        **INIT, **KIND, **IDENTITY, is_encrypt=plain, factory_uart_flag=plain, sledOnline=plain,
        dis_server=matching(HOST), dis_port=plain, ssid=starred(name=True), passwd=starred(name=False)),
    ("data_backups", "content"): settings(**INIT, **KIND, **IDENTITY),
    ("channel_params", "content"): settings(**INIT, **RELAYS),
    ("user_usual", "content"): settings(**INIT, **RELAYS, **MOTOR, **LIMITS),
    ("user_unusual", "content"): settings(
        **INIT, **LIMITS, finalUserApikey=account_text, flashCipher=made_text("flashCipher"),
        calib_coefficientN=matching(CALIBRATION)),
    ("PID", "content"): settings(**INIT, PID=made_text("PID")),
    ("productId", "productId"): identity("productId"),
    ("MapSheet", "volHumMap"): table(160),
    # The ais SDK's (docs/espressif-research.md#sonoffs-ais-sdk).
    ("factory", "info"): factory_record,
    ("factory", "pid"): identity("pid"),
    ("pair", "info"): pair_record,
    ("pair_bkp", "info"): pair_record,
    ("pair_run_param", "info"): zeros,
    **{(space, key): rule for space in ("ewelink_device", "device") for key, rule in (
        ("info", account_record), ("conf", headed), ("ota_result", number), ("ota_state", number))},
    ("lan", "conf"): lan_record,
    ("outlets", "conf"): table(68),
    ("outlets", "info"): table(12),
    ("remote", "info"): headed,                 # the eWeLink remotes paired to it
    ("scene", "confN"): headed,                 # the scenes and timers made in the app
}


def rule_for(space: str, key: str) -> Rule | None:
    return RULES.get((space, key)) or RULES.get((space, re.sub(r"\d+\Z", "N", key)))


# The flash ---------------------------------------------------------------------

def scrub(flash: bytes, taken: Taken | None = None) -> tuple[bytes, int]:
    """`flash` with nothing in it but what is listed here, and how many places
    (PLACE bytes each) that changed; what was taken out noted in `taken`, and
    anything it holds already replaced too. ValueError where its partition
    table is not found, as nothing says then what is where."""
    to = Scrubbing(Taken() if taken is None else taken)
    out = bytearray(flash)
    stores = [(part.offset, part.size) for part in flashmap.nvs_partitions(flash)]
    published, chosen = _published(flash), _chosen(flash)
    to.taken.kept = published
    _erase_but(out, [*published, *chosen, *(range(start, start + size) for start, size in stores)])
    found = [nvs_store.items(flash, start, size) for start, size in stores]
    to.account = next((made_up(key) for items, _names in found for item in items if (key := _own_key(item))), b"")
    for start, size in stores:
        for space, key, data in nvs_store.loose(flash, start, size):
            _noted(space, key, data, to)
    standing = [_settings(out, items, names, to) for items, names in found]
    replace_taken(out, to.taken)
    for (start, size), entries in zip(stores, standing):
        nvs_store.clear_unused(out, start, size, entries)
    return bytes(out), sum(flash[at:at + PLACE] != out[at:at + PLACE] for at in range(0, len(flash), PLACE))


# What one place changed is counted by: an NVS entry's size.
PLACE = nvs_store.ENTRY


def _image_end(data: bytes) -> int | None:
    """Where the firmware image `data` starts with ends; None for one that is
    not whole."""
    try:
        image = parse_esp_image(data)
    except (ValueError, struct.error):
        return None
    whole = image["checksum_valid"] and image["sha256_valid"] is not False
    return image["parsed_image_size"] if whole else None


# ESP-IDF's radio settings, in a phy_init partition that has them: the same in
# every device of a build (esp_phy_init_data_t between two of these).
PHY_MAGIC, PHY_SIZE = b"PHYINIT\0", 8 + 128 + 8


def _published(flash: bytes) -> list[range]:
    """Where the flash holds what Sonoff publishes, the same on every device:
    its bootloader and apps, each a whole image, and its partition table. A
    value found there is the firmware's - its setup network's password, say -
    and nothing in it is changed."""
    table = flashmap.table_at(flash)
    parts = flashmap.partitions(flash)
    slots = [(at, table) for at in sorted(set(flashmap.BOOTLOADER_AT.values()))]
    slots += [(part.offset, part.offset + part.size) for part in parts if part.type == flashmap.TYPE_APP]
    found = [range(at, at + end) for at, limit in slots if (end := _image_end(flash[at:limit]))]
    # Its entries, then their MD5.
    found.append(range(table, table + (len(parts) + 1) * flashmap.ENTRY_SIZE))
    for part in parts:
        held = flash[part.offset:part.offset + PHY_SIZE]
        if (part.type, part.subtype) == (flashmap.TYPE_DATA, 1) and held[:8] == held[-8:] == PHY_MAGIC:
            found.append(range(part.offset, part.offset + PHY_SIZE))
    return found


def _chosen(flash: bytes) -> list[range]:
    """What says which app starts (otadata): each copy's count, and its state
    and checksum, without the label between them, which nothing uses."""
    return [area for part in flashmap.partitions(flash) if (part.type, part.subtype) == (flashmap.TYPE_DATA, 0)
            for at in range(part.offset, part.offset + part.size, nvs_store.PAGE)
            for area in (range(at, at + 4), range(at + 24, at + 32))]


def _erase_but(out: bytearray, kept: list[range]) -> None:
    """Everything outside `kept` made erased flash."""
    at = 0
    for area in [*sorted(kept, key=lambda area: area.start), range(len(out), len(out))]:
        if area.start > at:
            out[at:area.start] = bytes([ERASED]) * (area.start - at)
        at = max(at, area.stop)


def _own_key(item: nvs_store.Item) -> bytes:
    """The device's own eWeLink key, where `item` holds it."""
    if (item.space, item.key) == ("frame_params", "content"):
        found = re.search(rb'"apikey"\s*:\s*"([^"]+)"', item.data)
        return found[1] if found else b""
    if (item.space, item.key) == ("factory", "info") and ais_records.is_factory(item.data):
        return ais_records.text(item.data, ais_records.FACTORY_FIELDS, "factory_apikey")
    return b""


# The fields of any JSON setting that hold what is taken out, for what a torn
# or replaced one still says.
NOTED = {**IDENTITY, "ssid": starred(name=True), "passwd": starred(name=False), "finalUserApikey": account_text}
JSON_TEXT = re.compile(rb'"(\w+)"\s*:\s*("(?:[^"\\]|\\.)*")')


def _noted(space: str, key: str, data: bytes, to: Scrubbing) -> None:
    """What an entry holds or held noted, its own bytes left as they are. One
    whose namespace is no longer named is taken for ESP-IDF's Wi-Fi's, whose
    keys nothing else has."""
    rule = rule_for(space or "nvs.net80211", key)
    if rule:
        rule(data, to)
    for name, text in JSON_TEXT.findall(data):
        field = NOTED.get(name.decode())
        if field:
            try:
                field(_read(text), to)
            except ValueError:
                continue


# The firmware's own words in a setting: a JSON field's name, and a number, yes
# or no. A network called "Mode" or "1000" is not looked for in them, nor in
# the settings' keys: without them the copy would not start as the device did.
WORDS = re.compile(rb'"\w+":(?:true|false|"(?:true|false|on|off)"|-?[0-9][0-9.eE+-]*)?')


def _settings(out: bytearray, items: list[nvs_store.Item], names: dict[str, nvs_store.Entry],
              to: Scrubbing) -> list[nvs_store.Entry]:
    """Each of a partition's values made what its rule makes of it; the entries
    to keep, those of the values kept and of the namespaces listed; and where
    the firmware's own words are in them noted (Taken.kept)."""
    kept = [entry for name, entry in names.items() if any(name == space for space, _key in RULES)]
    for item in items:
        rule = rule_for(item.space, item.key)
        if rule is None or (rule is number) != (item.kind in nvs_store.INTS):
            continue
        made = rule(item.data, to)
        if made is None:
            continue
        nvs_store.replace(out, item, made)
        kept += item.entries + ([item.index] if item.index else [])
        to.taken.kept += [area for word in WORDS.finditer(made) for area in nvs_store.places(item, *word.span())]
    to.taken.kept += [range(entry.at, entry.at + 24) for entry in kept]
    return kept


# The eFuses --------------------------------------------------------------------

# What of each chip's eFuse file (flashmap) is kept, its MAC apart: its settings
# and revision, and its converter's calibration. The rest holds its unique
# number (an ESP32-C3's), any keys, and what the maker burnt for itself.
ESP32_EFUSE_KEPT = (range(0, 28), range(104, 108))         # block 0; block 3's word of calibration
ESP32C3_EFUSE_KEPT = (range(0, 0x30), range(0x40, 0x50))   # blocks 0 and 1; block 2's calibration
ESP32C3_UNIQUE = slice(0x30, 0x40)                         # block 2's OPTIONAL_UNIQUE_ID


def efuse(data: bytes, taken: Taken | None = None) -> bytes:
    """An eFuse file with the made-up MAC and nothing else that is this chip's
    alone; its unique number noted in `taken`."""
    classic = len(data) == flashmap.ESP32_EFUSE_SIZE
    if not classic and taken is not None and data[ESP32C3_UNIQUE].strip(b"\0\xff"):
        taken.whole[data[ESP32C3_UNIQUE]] = "the chip's unique number"
    kept = ESP32_EFUSE_KEPT if classic else ESP32C3_EFUSE_KEPT
    out = bytes(byte if any(at in area for area in kept) else 0 for at, byte in enumerate(data))
    return flashmap.efuse_with_mac(out, MADE_UP_MAC)

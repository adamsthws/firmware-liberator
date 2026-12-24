"""What names someone in a firmware's settings, and what never does: shared by
each chip family whose readout keeps a list of settings (tools/espressif/
scrub.py, tools/beken/scrub.py) and by the search of its copy afterwards
(scrub_check.py beside each), so that both families hold the same line."""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any, Callable

from tools.autoflash.anonymise import MADE_UP_MAC

# A firmware's own words in a setting kept as JSON: a field's name, and a
# number, yes or no. A network called "Mode" or "1000" is not looked for in
# them, nor in the settings' keys: without them the copy would not start as the
# device did.
WORDS = re.compile(rb'"\w+":(?:true|false|"(?:true|false|on|off)"|-?[0-9][0-9.eE+-]*)?')


def plain(value: Any) -> Any:
    """A setting or a reading - a number no longer than one, or yes or no - as
    it is; None for anything else."""
    if isinstance(value, bool) or value in ("true", "false", "on", "off"):
        return value
    return value if isinstance(value, (int, float)) and abs(value) < 10 ** 9 else None


# What one place changed in a copy is counted by: an ESP32's settings entry's size.
PLACE, SECTOR = 32, 0x1000


def places_changed(before: bytes, after: bytes) -> int:
    """How many places of a flash (PLACE bytes each) differ in its copy."""
    return sum(before[at:at + PLACE] != after[at:at + PLACE] for sector in range(0, len(before), SECTOR)
               if before[sector:sector + SECTOR] != after[sector:sector + SECTOR]
               for at in range(sector, min(sector + SECTOR, len(before)), PLACE))


# A value read back: whether it names nobody -----------------------------------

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


def mac_field(field: bytes) -> bool:
    """The same of one written as text, however it is."""
    digits = re.sub(rb"[:\0-]", b"", field)
    return not digits or bool(re.fullmatch(rb"[0-9A-Fa-f]{12}", digits)) and made_mac(bytes.fromhex(digits.decode()))


# Each JSON field that holds something, by its name in any setting.
FIELDS: dict[bytes, tuple[str, Callable[[bytes], bool]]] = {
    b"finalUserApikey": ("the owner's account key", nobody), b"userApikey": ("the owner's account key", nobody),
    b"deviceid": ("the device id", nobody), b"apikey": ("the device's key", nobody),
    b"encrypt_key": ("the device's key", nobody), b"devicekey": ("the device's key", nobody),
    b"sha256": ("the device's license hash", nobody), b"flashCipher": ("the device's cipher key", nobody),
    b"PID": ("its product number", nobody), b"ssid": ("a Wi-Fi network's name", stars),
    b"passwd": ("a Wi-Fi password", stars),
    b"newpassword": ("a password", stars), b"newPassword": ("a password", stars),
    **{name: (what, lambda _value: False) for name, what in (
        (b"tariff", "a tariff"), (b"label", "a name given it"),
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
     mac_field),
    ("an email address", re.compile(rb"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)+"), nobody),
    ("a phone number", re.compile(rb"\+[0-9]{8,15}(?![0-9])"), nobody),
    ("an internet address", re.compile(rb"(?<![0-9.])[0-9]{1,3}(?:\.[0-9]{1,3}){3}(?![0-9.])"), nobody),
    ("a server", re.compile(rb"[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}"),
     lambda found: SERVER.fullmatch(found) is not None),
    ("a place", re.compile(rb"(?:Africa|America|Asia|Atlantic|Australia|Europe|Pacific)/[A-Z][a-z]+"),
     lambda _found: False),
    ("a time", re.compile(rb"(?<![0-9.])1[5-9][0-9]{11}(?![0-9.])"), lambda _found: False),
)


def named_with_length(data: bytes) -> bool:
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


def left_in(data: bytes) -> Iterator[str]:
    """What `data`, a setting's value, holds that names someone, by its fields
    and its shape: each named by what it is, never its value."""
    for name, value in FIELD.findall(data):
        what, names_nobody = FIELDS.get(name, ("", nobody))
        if what and not names_nobody(value.strip(b'"')):
            yield what
    if named_with_length(data):
        yield "a Wi-Fi network's name"
    for what, form, names_nobody in SHAPES:
        if any(not names_nobody(found[0]) for found in form.finditer(data)):
            yield what

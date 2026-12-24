"""What Espressif's SDK keeps in its own sectors, the last four of an ESP8266
Sonoff's flash (esp8266_boot.Layout): the radio's init data, its system
parameters twice, and the sector that says which copy is live. Taken out by its
place, byte by byte (`cleared`), for the copy a readout sends
(esp8266_scrub.py), and checked so (`left`), by code of its own.

NONOS SDK 2.x keeps in each copy of its parameters (pvvx's esp8266web,
include/sdk/libmain.h, struct s_wifi_store, but for what no name there says,
read off public flashes, docs/espressif-research.md, "Sonoff's earlier record"):

- the station's network, STATION, and five more it has joined, SAVED: the first
  of those named there, the four after it inferred from the 400 bytes that
  follow, a network's 100 each. A field cleared by its first byte alone keeps
  the rest, so each is taken out whole, whatever its length says.
- the key each makes with its password (PMKS): the station's, unnamed there;
  the soft AP's; and five for the saved ones, the first seen, the rest inferred
  from the 32 bytes each. Found by their place, as the network that made one may
  be gone. The soft AP's is made from its name, so from the device id in it
  (ITEAD-<device id>), and a password every device has: trying ids would find it.
- the soft AP's name and password (AP), the device's own setup network's.
- the router's MAC: the station's, where it was set (STATION_BSSID), and that of
  the last it joined (LAST_BSSID), which no other field need hold.
- the station's own MAC, the chip's.

Every other byte may only be one seen there on the public flashes and on
emulated devices (REST): any other is made the first seen, never kept, as
what it is is not known. The SDK checks the first bytes of each copy
(CHECKED), and takes the other copy where the sum does not hold: made again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from tools.autoflash import names
from tools.autoflash.anonymise import MADE_UP_MAC, Taken, mac_bytes, made_up, star_field
from tools.espressif import esp8266_boot

SECTOR = esp8266_boot.SECTOR
# The made-up MAC a copy holds in place of its router's, beside the one in
# place of the device's (anonymise.MADE_UP_MAC).
MADE_UP_ROUTER = "12:34:56:00:00:01"
# The password Sonoff's firmware gives the device's own setup network, and what
# it names that network before the device's id; the SDK's own name for it.
SETUP_PASSWORD = b"12345678"
SETUP_NAME = b"ITEAD-"
DEFAULT_NAME = re.compile(re.escape(names.DEFAULT_NETWORK_PREFIX.encode()) + rb"[0-9A-F]{6}")


@dataclass(frozen=True)
class Network:
    """Where a network is in a parameter copy: its name's length (a 32-bit
    word), its name (32 bytes) and its password (64)."""
    length: int
    name: int
    password: int


STATION = Network(0x0C, 0x10, 0x37)
SAVED = tuple(Network(0x140 + 100 * n, 0x144 + 100 * n, 0x164 + 100 * n) for n in range(5))
AP = Network(0xB0, 0xB4, 0xD4)
PMKS = (0x78, 0x115, *(0x3E4 + 32 * n for n in range(5)))
# A byte, then six: the router's MAC, or on the public flashes that joined a
# network what is no MAC.
STATION_BSSID = 0x30
STATION_BSSIDS_SEEN = (b"\xff" * 7, bytes(7), bytes.fromhex("03050300030000"))
LAST_BSSID = 0xAA
MAC = esp8266_boot.PARAMS_STATION_MAC
# The boot parameter (esp8266_boot), and in it the two addresses.
BOOT, ADDRESSES = range(8), (2, 5)
# Where nothing above is: each byte's values seen, by its place, the first what
# any other is made; erased where not named.
_ANY = (0xFF, 0)
REST = {0x08: (2, 1, 3), 0x09: (0,), 0x77: _ANY, 0xA9: (0,), 0x114: _ANY, 0x135: (1, 7), 0x136: (0, 4), 0x137: (0,),
        0x138: (4,), 0x13C: (1,), 0x13D: _ANY, 0x340: _ANY, 0x344: (3,), **dict.fromkeys(range(0x345, 0x348), (0,)),
        0x348: _ANY, 0x36C: (100,), 0x36D: (0,), **dict.fromkeys(range(0x370, 0x378), (0,)),
        **dict.fromkeys(range(0x484, 0x492), _ANY), 0x498: (0xFF, 0x81), 0x499: _ANY}
# The init data, 128 bytes and erased after: Espressif's defaults, and what else
# a byte of it is on the public flashes.
INIT = bytes.fromhex(
    "0508040205050502050004050504050504fefdfff0f0f0e0e0e0e10afffff800f8f84e4a46403c38000001010203040501000000000002000000"
    "000000000000e10a000000000000000001934300000000000000000000000000000000000000000000000000000000000000000000000000010000"
    "0000000000000000000000")
INIT_SEEN = {0x01: (0x00,), **{0x22 + n: (byte,) for n, byte in enumerate(b"\x52\x4e\x4a\x44\x40")}, 0x72: (0x03,)}
# The last sector: the byte that says which copy is live, then, where the SDK
# wrote it, this, how often it has, each copy's checked length and its check.
MAGIC, END_MAGIC = bytes.fromhex("aa55aa55"), bytes.fromhex("55aa55aa")
CHECKED, CHECK_SEED = 0x20, 0xEF
CHECKS = (0x14, 0x18)   # where in that sector each copy's check is
SAVES_MOST = 0xFFFF


def setup_name(name: bytes) -> bytes:
    """The setup network's name for a copy: the SDK's own of the made-up MAC,
    Sonoff's of the made-up device id, or, not known, made up whole. One
    already so stays."""
    if DEFAULT_NAME.fullmatch(name):
        return names.default_network(MADE_UP_MAC, "esp8266").encode()
    if name.startswith(SETUP_NAME):
        return SETUP_NAME + made_up(name[len(SETUP_NAME):])
    return made_up(name)


def _blank(data: bytes) -> bool:
    """Whether a field was never set, or was cleared: only 0s and erased bytes."""
    return not data.strip(b"\0\xff")


def check(params: bytes) -> int:
    """The SDK's check of a parameter copy: its first bytes, one on another."""
    value = CHECK_SEED
    for byte in params[:CHECKED]:
        value ^= byte
    return value


def params_cleared(params: bytes, taken: Taken) -> bytes:
    """A parameter copy with all that names the owner or the device taken out,
    each value noted in `taken`, and every byte not known made one that is."""
    out = bytearray(params)

    for network in (STATION, *SAVED, AP):
        length = int.from_bytes(params[network.length:network.length + 4], "little")
        if length > 32 and length != 0xFFFFFFFF:
            out[network.length:network.length + 4] = bytes(4)
            length = 0
        if not params[network.name]:   # cleared by its first byte, whatever its length still says
            length = 0
        name, password = star_field(out, network.name, 32, length), star_field(out, network.password, 64)
        if network is not AP:
            taken.wifi(name, password)
            continue
        taken.value(name, setup_name(name), "the setup network's name")
        if out[network.name:network.name + 1] == b"*":   # not one cleared by its first byte
            out[network.name:network.name + 32] = setup_name(name).ljust(32, b"\0")
        if password == SETUP_PASSWORD:
            out[network.password:network.password + 64] = SETUP_PASSWORD.ljust(64, b"\0")
        else:
            taken.value(password, b"*" * len(password), "the setup network's password")
    for at in PMKS:
        if not _blank(params[at:at + 32]):
            taken.value(params[at:at + 32], bytes(32), "a Wi-Fi key")
            out[at:at + 32] = bytes(32)
    for at, seen, made in ((STATION_BSSID + 1, [mac[1:] for mac in STATION_BSSIDS_SEEN], MADE_UP_ROUTER),
                           (LAST_BSSID, [bytes(6), b"\xff" * 6], MADE_UP_ROUTER),
                           (MAC, [bytes(6), b"\xff" * 6], MADE_UP_MAC)):
        if params[at:at + 6] not in seen:
            taken.mac(params[at:at + 6], mac_bytes(made) or b"")
            out[at:at + 6] = mac_bytes(made) or b""
    if out[STATION_BSSID:STATION_BSSID + 7] not in STATION_BSSIDS_SEEN:
        out[STATION_BSSID:STATION_BSSID + 7] = b"\1" + (mac_bytes(MADE_UP_ROUTER) or b"")
    if out[0] & 0xF8:   # none of its bits that boot.bin reads
        out[0] |= 0xF8
    for at in ADDRESSES:
        if int.from_bytes(out[at:at + 3], "little") % SECTOR:
            out[at:at + 3] = b"\xff" * 3
    for at in _unnamed():
        seen_there = REST.get(at, (0xFF,))
        if out[at] not in seen_there:
            out[at] = seen_there[0]
    return bytes(out)


def _unnamed() -> list[int]:
    """Every place in a parameter copy none of the fields above is at."""
    named = [BOOT, range(STATION_BSSID, STATION_BSSID + 7), range(LAST_BSSID, LAST_BSSID + 6), range(MAC, MAC + 6),
             *(range(at, at + 32) for at in PMKS)]
    for network in (STATION, *SAVED, AP):
        named += [range(network.length, network.length + 4), range(network.name, network.name + 32),
                  range(network.password, network.password + 64)]
    taken_up = {at for area in named for at in area}
    return [at for at in range(SECTOR) if at not in taken_up]


def cleared(flash: bytes, taken: Taken) -> bytes:
    """The flash's last four sectors with all that names the owner or the
    device taken out (params_cleared), noted in `taken`, and every other byte
    one known there."""
    layout = esp8266_boot.layout(flash)
    init = bytearray(flash[layout.init_data:layout.init_data + SECTOR])
    if not _blank(init):
        for at, byte in enumerate(INIT):
            if init[at] not in (byte, *INIT_SEEN.get(at, ())):
                init[at] = byte
    init[len(INIT):] = b"\xff" * (SECTOR - len(INIT))
    copies = [params_cleared(flash[at:at + SECTOR], taken) for at in layout.params]
    was = flash[layout.flag:layout.flag + SECTOR]
    flag = bytearray(b"\xff" * SECTOR)
    flag[0] = was[0] if was[0] in (0, 0xFF) else 1
    flag[1:4] = was[1:4] if was[1:4] == bytes(3) else b"\xff" * 3
    if was[4:8] == MAGIC:
        saves = min(int.from_bytes(was[8:12], "little"), SAVES_MOST)
        words = (saves, CHECKED, CHECKED, *map(check, copies))
        flag[4:0x20] = MAGIC + b"".join(word.to_bytes(4, "little") for word in words) + END_MAGIC
    return bytes(init) + b"".join(copies) + bytes(flag)


def _params_left(params: bytes) -> set[str]:
    """What a copy's parameters hold that is not known there (left)."""
    found, rest = set(), dict(enumerate(params))
    router, own = bytes.fromhex(MADE_UP_ROUTER.replace(":", "")), bytes.fromhex(MADE_UP_MAC.replace(":", ""))
    blank, lengths = (bytes(6), b"\xff" * 6), (b"\xff" * 4, *(bytes([size, 0, 0, 0]) for size in range(33)))

    def field(at: int, size: int) -> bytes:
        """What is there, and no longer to be asked of."""
        return bytes(rest.pop(place) for place in range(at, at + size))

    for network in (STATION, *SAVED):
        texts = field(network.name, 32), field(network.password, 64)
        if field(network.length, 4) not in lengths or any(text.strip(b"\0\xff").strip(b"*") for text in texts):
            found.add("the SDK's Wi-Fi")
    length, name, password = field(AP.length, 4), field(AP.name, 32), field(AP.password, 64)
    if length not in lengths or setup_name(name.strip(b"\0\xff")) != name.strip(b"\0\xff"):
        found.add("the setup network's name")
    if password.strip(b"\0\xff") != SETUP_PASSWORD and password.strip(b"\0\xff").strip(b"*"):
        found.add("the setup network's password")
    if any(field(at, 32).strip(b"\0\xff") for at in PMKS):
        found.add("the SDK's Wi-Fi keys")
    if field(STATION_BSSID, 7) not in (*STATION_BSSIDS_SEEN, b"\1" + router) or field(LAST_BSSID, 6) not in (
            *blank, router):
        found.add("a router's MAC")
    if field(MAC, 6) not in (*blank, own):
        found.add("the chip's MAC")
    boot = field(0, 8)
    if (boot[0] & 0xF8 not in (0, 0xF8) or any(boot[at:at + 3] != b"\xff" * 3 and (boot[at] or boot[at + 1] & 15) for at in ADDRESSES)
            or any(byte not in REST.get(at, (0xFF,)) for at, byte in rest.items())):
        found.add("what is not known in the SDK's parameters")
    return found


def left(flash: bytes) -> list[str]:
    """What a copy's last four sectors hold that is not known there, by its
    place alone, whatever was noted, and by none of the code that took it out.
    Each named by what it is."""
    layout = esp8266_boot.layout(flash)
    found = {what for at in layout.params for what in _params_left(flash[at:at + SECTOR])}
    init = flash[layout.init_data:layout.init_data + SECTOR]
    if init != b"\xff" * SECTOR and (init[len(INIT):].strip(b"\xff") or any(
            byte != INIT[at] and byte not in INIT_SEEN.get(at, ()) for at, byte in enumerate(init[:len(INIT)]))):
        found.add("what is not the radio's in its init data")
    flag = flash[layout.flag:layout.flag + SECTOR]
    words = [int.from_bytes(flag[at:at + 4], "little") for at in range(8, 0x1C, 4)]
    written = (flag[4:8] == MAGIC and flag[0x1C:0x20] == END_MAGIC and words[0] <= SAVES_MOST
               and words[1:3] == [CHECKED] * 2 and words[3:] == [check(flash[at:at + SECTOR]) for at in layout.params])
    if flag[0] not in (0, 1, 0xFF) or flag[1:4] not in (bytes(3), b"\xff" * 3) or flag[0x20:].strip(b"\xff") or not (
            written or flag[4:0x20] == b"\xff" * 0x1C):
        found.add("what is not known beside the SDK's parameters")
    return sorted(found)

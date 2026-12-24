"""Take what is the owner's out of a copy of a Beken device's whole flash before
it leaves the computer (tools/autoflash/readout_beken.py), as
tools/espressif/scrub.py does for an ESP32's: what is sent is what is listed
here, and nothing else.

- **The settings**: eWeLink's Beken firmware keeps them as two EasyFlash V4
  stores (tools/beken/ef40.py), its own and Matter's. A value its firmware would
  find is kept only where RULES lists its key, as its rule leaves it, a JSON one
  held to the fields its shape names; every other is dropped, as a setting never
  made. The store is then laid out anew with those alone, so nothing a value
  replaced, erased or half written left behind is in it. Matter's store is left
  empty: its fabrics, names and counters are the owner's or the device's.
- **The firmware**: the bootloader, the app and an update waiting to be applied
  stay byte for byte, each only where its own checksums say it is whole. Which
  is what the device ran as it was read: the reader, in Sonoff's place.
- **Matter's factory data** (_matter_factory): its certificates and their key
  are erased, and its serial number and the code that pairs it are made up, as
  the firmware does not come online without that record.
- **Everything else is made erased flash**: what is past the app's end, where
  the firmware before it and OpenBeken's own settings are, the owner's Wi-Fi
  among them, and what no partition named here covers.

**What the factory gave the device is kept as it is**: the record at 0x3e0000,
with its MAC; its eWeLink credentials, encrypted, under the key `factory` in the
store; and the partition that decrypts them (KEY). They are the device's own,
not its owner's, and the stock firmware does not start with any of them changed
in any way - found booting variants of an S61 in the emulator. So who has the
copy could work out the device's eWeLink id and key from it, as the firmware
does (docs/readouts.md says so).

What was taken out is noted in a Taken, from every node that ever held one, and
every other copy of it goes too (tools/autoflash/anonymise.py); then
scrub_check.py searches the copy by itself.
"""

from __future__ import annotations

import json
import re
import struct
import zlib
from typing import Any, Callable

from tools.autoflash import scrub_shapes
from tools.autoflash.anonymise import Taken, made_up, replace_taken
from tools.beken import ef40, layouts, rbl, stock_app
from tools.beken.rebuild_dump import STRIPED_BLOCK, crc16, physical

PARTITIONS = {name: range(start, start + length) for name, start, length in layouts.BEKEN_4M.partitions}
DOWNLOAD, FACTORY, STORE = (PARTITIONS[name] for name in ("ota", "RF Firmware", "NVS"))
# The app's length is as its firmware counts it, its RBL header in the last of
# it: with the CRC after each 32 bytes it reaches the download slot.
APP, APP_LENGTH = range(PARTITIONS["Application"].start, DOWNLOAD.start), len(PARTITIONS["Application"])
BOOTLOADER = range(0, APP.start)
# Matter's store, from the same table (its "matter info").
MATTER_STORE = range(0x3F6000, 0x3FE000)
# The partition Sonoff's firmware decrypts its credentials with, and the second
# sector of Matter's factory data, from the same table.
KEY = range(0x3ED000, 0x3EE000)
MATTER_FACTORY = range(0x3FF000, 0x400000)


# A value's rules ---------------------------------------------------------------

# What a rule makes of a value, or None for one to drop.
Rule = Callable[[bytes, Taken], "bytes | None"]


def whole(data: bytes, _taken: Taken) -> bytes:
    return data


def table(most: int) -> Rule:
    """A number, or a table of them, of at most this size."""
    return lambda data, _taken: data if len(data) <= most else None


def identity(what: str) -> Rule:
    """Text that names the device, made up."""
    def rule(data: bytes, taken: Taken) -> bytes:
        taken.value(data.rstrip(b"\0"), made_up(data.rstrip(b"\0")), what)
        return made_up(data)
    return rule


def network(name: bool) -> Rule:
    """The network's name or password, starred at its length."""
    def rule(data: bytes, taken: Taken) -> bytes:
        for text in re.findall(rb"[^\0\xff]+", data):
            if text.strip(b"*"):
                taken.wifi(**({"name": text} if name else {"password": text}))
        return b"*" * len(data)
    return rule


# What is kept of a JSON setting: an object's fields, a list's items each of one
# shape, or a plain value.
PLAIN = object()
# ... or one of the firmware's own words for how a relay starts, or its light shows.
MODE = ("on", "off", "stay", "toggle", "auto", "night")
CHANNEL = {"outlet": PLAIN}
LIMIT = {"en": PLAIN, "val": PLAIN}


def shaped(shape: Any) -> Rule:
    """A setting kept as JSON, only what `shape` names of it."""
    def rule(data: bytes, _taken: Taken) -> bytes | None:
        text, ended = data.rstrip(b"\0"), data[len(data.rstrip(b"\0")):]
        try:
            kept = _kept(json.loads(text), shape)
        except ValueError:
            return None
        return None if kept is None else json.dumps(kept, separators=(",", ":")).encode() + ended
    return rule


def _kept(value: Any, shape: Any) -> Any:
    """`value` as `shape` has it; None for one of another kind."""
    if shape is PLAIN:
        return scrub_shapes.plain(value)
    if shape is MODE:
        return value if value in MODE else None
    if isinstance(shape, list):
        if not isinstance(value, list):
            return None
        return [kept for item in value if (kept := _kept(item, shape[0])) is not None]
    if not isinstance(value, dict):
        return None
    made = {name: _kept(value[name], shape[name]) for name in value if name in shape}
    return {name: kept for name, kept in made.items() if kept is not None}


# Every key of the store that is kept, and what is made of it: what is not here
# is dropped, among it the timers (timerI<n>, timerInfo), the meter's history
# and tariff (elec&info, elec_month, recordData<n>, elec&scene), its region and
# summer time (elec_region, elec_dst_hour), Matter's fabrics (fabric&list), when
# it may update (ota&auto), and the network, the keys and the server in an
# encoding not known (ssid, pass, apiKey, app-apikey, domain, port).
RULES: dict[bytes, Rule] = {
    b"factory": whole,
    b"user": lambda data, _taken: data if data == b"user" else None,   # EasyFlash's own, the same in each
    b"secureCertSha256": identity("secureCertSha256"),
    b"wifi-ssid": network(name=True),
    b"wifi-pass": network(name=False),
    b"elecCalibCoef": table(80),
    b"elecCalibFlag": table(1),
    b"fc_rssi": table(4),
    b"RecoverFlag": table(4),
    b"ota&state": table(1),
    b"outlet&protect": table(1),
    # The relay's power-on state and inching (pulses), and the state it is in.
    b"outlet&conf": shaped({"configure": [{**CHANNEL, "startup": MODE, "enableDelay": PLAIN, "width": PLAIN}],
                            "pulses": [{**CHANNEL, "pulse": PLAIN, "switch": PLAIN, "width": PLAIN}],
                            "offBrightness": PLAIN}),
    b"outlet&info": shaped({"switches": [{**CHANNEL, "switch": PLAIN}], "triggerType": PLAIN,
                            "alarmReportError1": PLAIN}),
    b"sled&conf": shaped({"sledOnline": PLAIN, "relayLight": {"mode": MODE}}),
    b"elec&app": shaped({"chargeProtection": {"enable": PLAIN, "power": PLAIN, "duration": PLAIN}}),
    b"elec&appex": shaped({"overload": [{**CHANNEL, **{name: LIMIT for name in (
        "minAP", "maxAP", "minV", "maxV", "minC", "maxC")}}]}),
    b"lan&info": shaped({"encrypt": PLAIN}),
}


# The flash ---------------------------------------------------------------------

def scrub(flash: bytes, taken: Taken | None = None) -> tuple[bytes, int]:
    """`flash` with nothing in it but what is listed here, and how many places
    that changed (scrub_shapes.places_changed); what was taken out noted in
    `taken`, and anything it holds already replaced too."""
    taken = Taken() if taken is None else taken
    firmware = _firmware(flash)
    out = bytearray(b"\xff" * len(flash))
    given = [_factory_record(flash), KEY]
    for area in [*firmware, *given]:
        out[area.start:area.stop] = flash[area.start:area.stop]
    record = _matter_factory(flash[MATTER_FACTORY.start:MATTER_FACTORY.stop], taken)
    out[MATTER_FACTORY.start:MATTER_FACTORY.start + len(record)] = record
    for store in (STORE, MATTER_STORE):
        for node in ef40.nodes(flash[store.start:store.stop]):
            _noted(node, taken)
    held = {name: made for name, value in ef40.live(flash[STORE.start:STORE.stop]).items()
            if (rule := RULES.get(name)) and (made := rule(value, taken)) is not None}
    held = _elsewhere(held, taken)
    if flash[STORE.start:STORE.stop].strip(b"\xff"):
        out[STORE.start:STORE.stop] = ef40.build(held, len(STORE))
    if flash[MATTER_STORE.start:MATTER_STORE.stop].strip(b"\xff"):
        out[MATTER_STORE.start:MATTER_STORE.stop] = ef40.build({}, len(MATTER_STORE))
    # Not looked for in the firmware, the factory's records, or the firmware's
    # own words in the store.
    taken.kept = [*firmware, *given, *_own_words(bytes(out), held)]
    return bytes(out), scrub_shapes.places_changed(flash, bytes(out))


def _elsewhere(held: dict[bytes, bytes], taken: Taken) -> dict[bytes, bytes]:
    """`held` with any copy in it of what was taken out replaced, but in the
    factory's credentials; all at once, as a network's keys take a while to
    work out."""
    values = bytearray(b"\0".join(value for name, value in held.items() if name != b"factory"))
    replace_taken(values, taken, [range(*word.span()) for word in scrub_shapes.WORDS.finditer(bytes(values))])
    at, made = 0, {}
    for name, value in held.items():
        made[name] = value if name == b"factory" else bytes(values[at:at + len(value)])
        at += 0 if name == b"factory" else len(value) + 1
    return made


def _own_words(flash: bytes, held: dict[bytes, bytes]) -> list[range]:
    """Where the store has its keys, its JSON's words and the factory's
    credentials."""
    store = flash[STORE.start:STORE.stop]
    words = [found.span() for found in scrub_shapes.WORDS.finditer(store)]
    for name, value in held.items():
        at = store.find(name + value)
        words.append((at, at + len(name) + (len(value) if name == b"factory" else 0)))
    return [range(STORE.start + start, STORE.start + end) for start, end in words]


NOTED = re.compile(rb'"(deviceid|apikey|devicekey|encrypt_key|userApikey|ssid|newPassword|newpassword|password)"'
                   rb'\s*:\s*"((?:[^"\\]|\\.)*)"')


def _noted(node: ef40.Node, taken: Taken) -> None:
    """What a node holds or held noted: by its rule, and by the JSON fields
    that name someone in any setting."""
    if node.name in (b"wifi-ssid", b"wifi-pass", b"secureCertSha256"):
        RULES[node.name](node.value, taken)
    elif node.name in (b"apiKey", b"app-apikey"):
        taken.value(node.value, bytes(len(node.value)), node.name.decode())
    for name, value in NOTED.findall(node.value):
        if name == b"ssid":
            taken.wifi(name=value)
        elif name.lower().endswith(b"password"):
            taken.wifi(password=value)
        else:
            taken.value(value, made_up(value), name.decode())


def _factory_record(flash: bytes) -> range:
    """The factory record at 0x3e0000, as far as its own length says."""
    head = flash[FACTORY.start:FACTORY.start + 8]
    length = int.from_bytes(head[4:8], "little") + 8 if head[:4] == b"TLV\0" else 0
    return range(FACTORY.start, FACTORY.start + min(length, len(FACTORY)))


# Matter's factory data as the S61's 1.0.2 has it, seen by its bytes and by which
# of them the firmware does not come online without: the magic, a CRC-32 of the
# rest, then each field at its place. What pairs the device is given here for the
# passcode 20202021 the Matter SDK's own examples publish, under a salt of 0s:
# made up, as a verifier that is no point of its curve stops the firmware.
MATTER_MAGIC, MATTER_SIZE = b"\x98\x00\x43\x55", 0x15C
MATTER_DISCRIMINATOR = (0x08, struct.pack("<I", 0xF00))
MATTER_ITERATIONS = (0x0C, struct.pack("<I", 10000))
MATTER_SALT = (0x14, b"A" * 43 + b"=")
MATTER_VERIFIER = (0x44, b"pP6ONvhj/1Rbs0wcPiNp+V9+7fw6csA4RdNxrdBT/6EE6PO04JTg/ziLVdspO35ol87lIy49HJeV"
                         b"npcodzAsREPUjnGijVWtCbPZnR6O7yKQTTVrA8PxgwS8h8o5H7TZFg==")
MATTER_NAMES = ((0xCC, 0x40), (0x10C, 0x40))   # the maker's and the product's
MATTER_SERIAL = (0x14C, 0x10)
PRODUCT_NAME = re.compile(rb"[A-Za-z0-9 -]{1,32}\0+")


def matter_crc(data: bytes) -> int:
    """A CRC-32 begun at 0 and not turned round at its end."""
    return zlib.crc32(data, 0xFFFFFFFF) ^ 0xFFFFFFFF


def _matter_factory(data: bytes, taken: Taken) -> bytes:
    """The one record of Matter's factory data the firmware needs, with nothing
    in it of this device alone; nothing where it is not one known."""
    if data[:4] != MATTER_MAGIC or matter_crc(data[8:MATTER_SIZE]) != int.from_bytes(data[4:8], "little"):
        return b""
    out = bytearray(MATTER_SIZE)
    out[:4] = MATTER_MAGIC
    for at, value in (MATTER_DISCRIMINATOR, MATTER_ITERATIONS, MATTER_SALT, MATTER_VERIFIER):
        out[at:at + len(value)] = value
    for at, size in MATTER_NAMES:
        if PRODUCT_NAME.fullmatch(data[at:at + size]):
            out[at:at + size] = data[at:at + size]
    at, size = MATTER_SERIAL
    out[at:at + size] = identity("its Matter serial number")(data[at:at + size], taken)
    out[4:8] = matter_crc(bytes(out[8:])).to_bytes(4, "little")
    return bytes(out)


def _firmware(flash: bytes) -> list[range]:
    """Where the flash holds firmware that is whole, the same on every device
    that runs it."""
    found = [range(0, _striped_end(flash[:BOOTLOADER.stop]))]
    app, tail = flash[APP.start:APP.stop], physical(APP_LENGTH - rbl.HEADER)
    try:
        header = rbl.header(stock_app.unstripe(app[tail:]))
        end = physical(-(-header.size_raw // stock_app.STRIPE_DATA) * stock_app.STRIPE_DATA)
        if end <= tail and rbl.fnv1a32(stock_app.unstripe(app[:end])[:header.size_raw]) == header.raw_hash:
            found += [range(APP.start, APP.start + end), range(APP.start + tail, APP.stop)]
    except rbl.RblError:
        pass
    update = flash[DOWNLOAD.start:DOWNLOAD.stop]
    try:
        header = rbl.header(update[:rbl.HEADER])
        body = update[rbl.HEADER:rbl.HEADER + header.size_package]
        if zlib.crc32(body) == header.body_crc32:
            found.append(range(DOWNLOAD.start, DOWNLOAD.start + rbl.HEADER + len(body)))
    except rbl.RblError:
        pass
    return found


def _striped_end(data: bytes) -> int:
    """How much of `data` is code as Beken stores it, each 32 bytes followed by
    their CRC-16, or erased between two pieces of it."""
    end = 0
    for at in range(0, len(data) - STRIPED_BLOCK + 1, STRIPED_BLOCK):
        block = data[at:at + STRIPED_BLOCK]
        if not block.strip(b"\xff"):
            continue
        if crc16(block[:-2]).to_bytes(2, "big") != block[-2:]:
            break
        end = at + STRIPED_BLOCK
    return end

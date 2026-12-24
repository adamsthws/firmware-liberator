"""The stores Sonoff's ESP8266 firmware keeps in flash, read and written as it
does (3.8.2, read from its code in docs/espressif-research.md's update path).

Each store is a sector holding one record, kept twice, one sector apart,
the second read where it holds a sound record, else the first (`current`):

    byte 0       1, a record is there
    bytes 1-2    the CRC-16/KERMIT of the body (polynomial 0x1021, from 0,
                 bits reflected), little-endian
    bytes 3-6    the body's length, little-endian
    the body     JSON, PKCS#7-padded, encrypted AES-256-CBC with a zero IV
                 under a key the firmware carries
    then         a 0, and the rest of the sector erased

The settings (`staSsid`, `staPwd`, the dispatch address `distorHost`, the
LAN key `lanPwd`, ...) are at 0x78000 and 0x79000, the factory record
(`deviceid`, `factory_apikey`, `sta_mac`, `device_model`, ...) at 0xF9000 and
0xFA000. The key is not at a fixed address: it is found in the app itself,
as the 32 bytes of its data under which a record decrypts to JSON
(find_key), or with no record to hand, whose SHA-256 is one known
(key_in).
"""

from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path
from typing import Iterable

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from tools.beken import aes  # noqa: E402

SECTOR = 0x1000
SETTINGS = (0x78000, 0x79000)
FACTORY = (0xF9000, 0xFA000)
# Every sector the stores are kept in.
SECTORS = (*SETTINGS, *FACTORY)
KEY_SIZE = 32
# The SHA-256 of each key a firmware this tool has seen keeps its stores
# under, for key_in: Sonoff's 3.8.2, the S26R2's and the S20's alike. The key
# itself is never in this repository: it is found in the app at run time.
KNOWN_KEYS = ("3a77236b744315b402fa6c1b6854aadc2f1d2e224dd1f6436b1bcb30b0465933",)
IV = b"\0" * aes.BLOCK
HEADER = struct.Struct("<BHI")        # present, CRC, length


def crc16_kermit(data: bytes) -> int:
    """CRC-16/KERMIT, as the firmware's check of a record's body computes it."""
    crc = 0
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0x8408 if crc & 1 else crc >> 1
    return crc


def _body(sector: bytes) -> bytes:
    present, crc, length = HEADER.unpack_from(sector)
    body = sector[HEADER.size:HEADER.size + length]
    if present != 1 or not length or length % aes.BLOCK or len(body) != length or crc16_kermit(body) != crc:
        raise ValueError("no sound record in this sector")
    return body


def sound(sector: bytes) -> bool:
    """Whether `sector` holds a sound record (its present byte, length and
    CRC), whatever it decrypts to."""
    try:
        _body(sector)
    except (ValueError, struct.error):
        return False
    return True


def data_segments(app: bytes) -> list[bytes]:
    """The RAM-data segments of an `ea` app: its IROM part first (header, one
    segment), then the `e9` image whose segments the loader copies to RAM."""
    if app[:1] != b"\xea":
        raise ValueError("not an ea image")
    _, irom_length = struct.unpack_from("<II", app, 8)
    at = 16 + irom_length
    if app[at:at + 1] != b"\xe9":
        raise ValueError("no e9 image after the IROM part")
    count = app[at + 1]
    at += 8
    segments = []
    for _ in range(count):
        address, length = struct.unpack_from("<II", app, at)
        if 0x3FFE8000 <= address < 0x40000000:
            segments.append(app[at + 8:at + 8 + length])
        at += 8 + length
    return segments


def find_key(app: bytes, sector: bytes) -> bytes:
    """The key the app keeps its stores under, checked against a record of
    them: the whole of it decrypts to a JSON object. Its first block alone
    does not tell: 32 bytes of an app's data that are no key begin it right
    now and then, before the key or where there is none
    (docs/espressif-research.md, "A key that is none")."""
    body = _body(sector)
    for segment in data_segments(app):
        for at in range(0, len(segment) - KEY_SIZE + 1, 4):
            key = segment[at:at + KEY_SIZE]
            if aes.decrypt_block(aes.expand_key(key), body[:aes.BLOCK]).startswith(b'{"') and _is_json(body, key):
                return key
    raise ValueError("the app holds no key its stores decrypt under")


def _is_json(body: bytes, key: bytes) -> bool:
    """Whether a record's body is a JSON object under `key`, bytes in it that
    are not UTF-8, or are control characters, let be: a device's own can hold
    them (docs/espressif-research.md, "Settings that are not all UTF-8")."""
    try:
        return isinstance(json.loads(aes.cbc_decrypt(key, IV, body).decode("utf-8", "replace"), strict=False), dict)
    except (ValueError, RecursionError):
        return False


def key_of(flash: bytes, apps: Iterable[bytes], stores: Iterable[tuple[int, int]] = (SETTINGS, FACTORY)) -> bytes:
    """The key the stores in `flash` are kept under, found in the first of
    `apps` that holds one against a sound record of the first of `stores`
    that has one (find_key, current). ValueError where none is: no app, or
    one cut short, or no store that reads."""
    stores = tuple(stores)
    for app in apps:
        for copies in stores:
            try:
                return find_key(app, current(flash, copies))
            except (ValueError, struct.error):
                continue
    raise ValueError("no app holds a key the stores decrypt under")


def read_store(flash: bytes, copies: tuple[int, int], apps: Iterable[bytes], errors: str = "strict") -> dict:
    """The record of the store kept at `copies`, as the firmware reads it,
    under the key the first of `apps` that holds one carries (key_of).
    ValueError where none does, or the record is not JSON (read)."""
    return read(current(flash, copies), key_of(flash, apps, (copies,)), errors)


def key_in(app: bytes, known: tuple[str, ...] | None = None) -> bytes:
    """The key the app keeps its stores under, with no record of them to
    check it against (find_key): the 32 bytes of its data whose SHA-256 is
    one of `known` (KNOWN_KEYS). ValueError where none is."""
    known = KNOWN_KEYS if known is None else known
    for segment in data_segments(app):
        for at in range(0, len(segment) - KEY_SIZE + 1, 4):
            if hashlib.sha256(segment[at:at + KEY_SIZE]).hexdigest() in known:
                return segment[at:at + KEY_SIZE]
    raise ValueError("the app holds no key this tool knows its stores by")


def current(flash: bytes, copies: tuple[int, int]) -> bytes:
    """The sector of a store's two `copies` that the firmware reads: the
    second where its record is sound, else the first. Seen in the emulator
    on 3.8.2: with both sound, holding different networks, it joined the
    second's; with the second spoilt, the first's."""
    second = flash[copies[1]:copies[1] + SECTOR]
    return second if sound(second) else flash[copies[0]:copies[0] + SECTOR]


def read(sector: bytes, key: bytes, errors: str = "strict") -> dict:
    """A store's record, as the firmware reads it. `errors`: what becomes of
    a byte that is not UTF-8, as bytes.decode takes it: "strict", ValueError."""
    return json.loads(aes.cbc_decrypt(key, IV, _body(sector)).decode("utf-8", errors))


def written(record: dict, key: bytes) -> bytes:
    """A store's sector holding `record`, as the firmware writes it."""
    body = aes.cbc_encrypt(key, IV, json.dumps(record, separators=(",", ":")).encode())
    out = HEADER.pack(1, crc16_kermit(body), len(body)) + body + b"\0"
    return out + b"\xff" * (SECTOR - len(out))

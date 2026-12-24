"""An NVS partition within a copy of a device's flash, read as ESP-IDF reads it
and changed in place: which entries a firmware would still find, each value
whole, and nothing left of the rest (tools/espressif/scrub.py).

ESP-IDF never erases a value it replaces: it marks the entry, and its bytes
stay until the page is erased. Nor does it say it threw away an entry a power
cut left half written. So what counts here is what it would still find once it
had opened the partition (nvs_page.cpp, nvs_pagemanager.cpp): the entries
marked written, in a page whose header is sound, their own checksums good, and
a blob's parts all there and named by its index. Everything else is cleared
(clear_unused), which no firmware can tell from what it would have done.

A blob is kept in parts, one a page (nvs_image.Writer.blob), so a value can be
cut anywhere, in the middle of a password too: a value is its parts joined.
"""

from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass, field

PAGE = 4096
ENTRY = 32
ENTRIES = 126
FIRST_ENTRY = 64
STATES = 32          # where the page's 2-bit entry states are
WRITTEN = 2          # an entry's state; 3 is empty, 0 erased
ACTIVE, FULL, FREEING = 0xFFFFFFFE, 0xFFFFFFFC, 0xFFFFFFF8
READ_STATES = (ACTIVE, FULL, FREEING)
INTS = {0x01: 1, 0x02: 2, 0x04: 4, 0x08: 8, 0x11: 1, 0x12: 2, 0x14: 4, 0x18: 8}
STRING, BLOB, BLOB_DATA, BLOB_INDEX = 0x21, 0x41, 0x42, 0x48
VARIABLE = (STRING, BLOB, BLOB_DATA)
# What each kind that takes one slot keeps in it: a blob's index, its size, how
# many parts it has and the first one's number.
FIXED = {**INTS, BLOB_INDEX: 6}


def crc(data: bytes) -> int:
    return zlib.crc32(data, 0xFFFFFFFF) & 0xFFFFFFFF


@dataclass(frozen=True)
class Entry:
    """One entry as it is in the flash: its place, the 32-byte slots it takes,
    and where its own data is."""
    at: int
    slots: int
    space: int
    kind: int
    chunk: int
    key: str
    data_at: int
    length: int
    order: tuple[bool, int, int]  # which of two of one name stands: the greater


@dataclass
class Item:
    """One value a firmware would find, whole, and the entries that hold it."""
    space: str
    key: str
    kind: int
    entries: list[Entry]           # those with its data, in its order
    index: Entry | None = None     # a blob's, saying how many parts it has
    data: bytes = field(default=b"", repr=False)


def _header(flash: bytes, at: int) -> tuple[int, int, int, int, str]:
    space, kind, span, chunk = struct.unpack_from("<BBBB", flash, at)
    return space, kind, span, chunk, flash[at + 8:at + 24].split(b"\0", 1)[0].decode("ascii", "replace")


def _state(flash: bytes, page: int, index: int) -> int:
    return (flash[page + STATES + index // 4] >> (index % 4 * 2)) & 3


def _pages(flash: bytes, start: int, size: int) -> list[int]:
    """The pages whose entries ESP-IDF would read."""
    return [page for page in range(start, start + size - PAGE + 1, PAGE)
            if struct.unpack_from("<I", flash, page)[0] in READ_STATES
            and struct.unpack_from("<I", flash, page + 28)[0] == crc(flash[page + 4:page + 28])]


def _sound(flash: bytes, page: int) -> list[Entry]:
    """The page's written entries whose own checksums hold."""
    state, sequence = struct.unpack_from("<II", flash, page)
    found, index = [], 0
    while index < ENTRIES:
        at = page + FIRST_ENTRY + index * ENTRY
        space, kind, span, chunk, key = _header(flash, at)
        length = struct.unpack_from("<H", flash, at + 24)[0] if kind in VARIABLE else FIXED.get(kind, 0)
        needs = 1 + -(-length // ENTRY) if kind in VARIABLE else 1
        if not (_state(flash, page, index) == WRITTEN and (kind in VARIABLE or kind in FIXED)
                and span == needs and index + span <= ENTRIES
                and all(_state(flash, page, slot) == WRITTEN for slot in range(index, index + span))
                and struct.unpack_from("<I", flash, at + 4)[0] == crc(flash[at:at + 4] + flash[at + 8:at + ENTRY])):
            index += 1
            continue
        data_at = at + ENTRY if kind in VARIABLE else at + 24
        if kind not in VARIABLE or struct.unpack_from("<I", flash, at + 28)[0] == crc(flash[data_at:data_at + length]):
            # A page being emptied as the power went holds the entry that
            # stands: ESP-IDF erases what it had copied, and copies it again.
            found.append(Entry(at, span, space, kind, chunk, key, data_at, length,
                               (state == FREEING, sequence, index)))
        index += span
    return found


def items(flash: bytes, start: int, size: int) -> tuple[list[Item], dict[str, Entry]]:
    """Every value a firmware would find in the partition, and the entry that
    names each namespace."""
    standing: dict[tuple[int, str, int, int], Entry] = {}
    for page in _pages(flash, start, size):
        for entry in _sound(flash, page):
            name = (entry.space, entry.key, entry.kind, entry.chunk if entry.kind == BLOB_DATA else 0)
            if name not in standing or standing[name].order < entry.order:
                standing[name] = entry
    names = {flash[entry.data_at]: entry for entry in standing.values() if entry.space == 0 and entry.kind == 0x01}
    found = []
    for entry in standing.values():
        if entry.space not in names or entry.kind == BLOB_DATA:
            continue
        parts, index = [entry], None
        if entry.kind == BLOB_INDEX:
            whole, count, first = struct.unpack_from("<IBB", flash, entry.at + 24)
            held = [standing.get((entry.space, entry.key, BLOB_DATA, first + n)) for n in range(count)]
            parts, index = [part for part in held if part], entry
            if len(parts) != count or sum(part.length for part in parts) != whole:
                continue
        found.append(Item(names[entry.space].key, entry.key, entry.kind, parts, index,
                          b"".join(flash[part.data_at:part.data_at + part.length] for part in parts)))
    return found, {entry.key: entry for entry in names.values()}


def loose(flash: bytes, start: int, size: int) -> list[tuple[str, str, bytes]]:
    """(namespace, key, data) of everything in the partition that looks
    like an entry, in whatever state, replaced and torn ones among them, each
    part of a blob alone: what a value was, where a firmware no longer finds it."""
    _found, named = items(flash, start, size)
    names = {flash[entry.data_at]: name for name, entry in named.items()}
    found = []
    for page in range(start, start + size - PAGE + 1, PAGE):
        for index in range(ENTRIES):
            at = page + FIRST_ENTRY + index * ENTRY
            space, kind, span, _chunk, key = _header(flash, at)
            if kind in VARIABLE and key and key.isprintable() and 2 <= span <= ENTRIES - index:
                length = min(struct.unpack_from("<H", flash, at + 24)[0], (span - 1) * ENTRY)
                found.append((names.get(space, ""), key, flash[at + ENTRY:at + ENTRY + length]))
    return found


def replace(out: bytearray, item: Item, data: bytes) -> None:
    """`item`'s value made `data`, of its length, part by part."""
    if len(data) != len(item.data):
        raise ValueError(f"{item.space}/{item.key} is replaced only by a value of its own length")
    done = 0
    for part in item.entries:
        out[part.data_at:part.data_at + part.length] = data[done:done + part.length]
        done += part.length


def places(item: Item, start: int, end: int) -> list[range]:
    """Where in the flash bytes `start` to `end` of `item`'s value are."""
    found, before = [], 0
    for part in item.entries:
        first, last = max(start - before, 0), min(end - before, part.length)
        if first < last:
            found.append(range(part.data_at + first, part.data_at + last))
        before += part.length
    return found


def clear_unused(out: bytearray, start: int, size: int, kept: list[Entry]) -> None:
    """Everything in the partition but the entries `kept` cleared, those kept
    given their checksums again and nothing past their own bytes: a slot in
    use before is marked erased and made 0s, as an erased one is, one never
    written 0xFF, and so is a page ESP-IDF would not read."""
    pages = set(_pages(out, start, size))
    by_page: dict[int, list[Entry]] = {}
    for entry in kept:
        by_page.setdefault(entry.at - (entry.at - start) % PAGE, []).append(entry)
    for page in range(start, start + size, PAGE):
        if page not in pages:
            out[page:page + PAGE] = b"\xff" * len(out[page:page + PAGE])
            continue
        out[page + 9:page + 28] = b"\xff" * 19  # past the header's version: reserved
        struct.pack_into("<I", out, page + 28, crc(out[page + 4:page + 28]))
        out[page + STATES + ENTRIES // 4] |= 0xF0  # the states of two entries no page has
        used = set()
        for entry in by_page.get(page, ()):
            first = (entry.at - page - FIRST_ENTRY) // ENTRY
            used |= set(range(first, first + entry.slots))
            _seal(out, entry)
        for index in set(range(ENTRIES)) - used:
            at = page + FIRST_ENTRY + index * ENTRY
            if _state(out, page, index) == 3:
                out[at:at + ENTRY] = b"\xff" * ENTRY
            else:
                out[page + STATES + index // 4] &= ~(3 << (index % 4 * 2)) & 0xFF
                out[at:at + ENTRY] = bytes(ENTRY)


def _seal(out: bytearray, entry: Entry) -> None:
    """The entry's checksums made good, and what is past its key, its value or
    its data in the slots it takes as ESP-IDF leaves it."""
    key = bytes(out[entry.at + 8:entry.at + 24]).split(b"\0", 1)[0]
    out[entry.at + 8:entry.at + 24] = key.ljust(16, b"\0")
    end = entry.at + entry.slots * ENTRY
    out[entry.data_at + entry.length:end] = b"\xff" * (end - entry.data_at - entry.length)
    if entry.kind in VARIABLE:
        out[entry.at + 26:entry.at + 28] = b"\xff\xff"
        struct.pack_into("<I", out, entry.at + 28, crc(out[entry.data_at:entry.data_at + entry.length]))
    struct.pack_into("<I", out, entry.at + 4, crc(out[entry.at:entry.at + 4] + out[entry.at + 8:entry.at + ENTRY]))

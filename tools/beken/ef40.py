#!/usr/bin/env python3
"""EasyFlash V4 (EF40) KV40 reader/writer for a Beken device's stock flash.

Node: "KV40"(4) | len u32 | crc32 u32 | name_len(1)+0xff*3 | value_len u32 |
      name | value | trailer(0x00 0x00 + 0xff*6)
  len = 20 + name_len + value_len + 8
  crc = zlib.crc32(bytes from the name_len field [+12] through end of value)
The app KV store is APP_STORE; read raw. The firmware the tool installs reads it
by the same rule in C (devices/shared-esphome/ef40.h).

The 8 bytes before each node are its status, one more of them made 0 at each
step of its life: so a value replaced stays, only marked deleted, until its
sector is erased. A sector starts with its own status, its magic and 8 spare
bytes; no node reaches into the next.
"""
from __future__ import annotations

import struct
import sys
import zlib
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.beken import layouts  # noqa: E402

SECTOR = 0x1000
SECTOR_MAGIC = b"EF40"
SECTOR_HEADER = 20
# What a sector's first 3 bytes say of it.
FULL, IN_USE, EMPTY = b"\0\0\0", b"\0\0\xff", b"\0\xff\xff"
# A node's status: the place, from 1, of the last of its bytes made 0.
UNWRITTEN, BEGUN, WRITTEN, BEING_REPLACED, DELETED = range(5)

# All of its partition, as EasyFlash writes in each of its sectors in turn.
APP_STORE = next((start, start + size) for name, start, size in layouts.BEKEN_4M.partitions if name == "NVS")


@dataclass(frozen=True)
class Node:
    """One node as it is in a store, whatever its status, and where in it."""
    name: bytes
    value: bytes
    status: int
    at: int


def nodes(store: bytes) -> list[Node]:
    """Every node in `store` whose lengths fit, in any status, one half
    written or replaced since among them, its checksum good or not."""
    found, at = [], store.find(b"KV40")
    while at >= 0:
        if at + 20 <= len(store):
            name_len, value_len = store[at + 12], struct.unpack_from("<I", store, at + 16)[0]
            end = at + 20 + name_len + value_len
            if 0 < name_len <= 64 and value_len <= 0x2000 and end <= len(store):
                status = max((step + 1 for step, byte in enumerate(store[max(at - 8, 0):at]) if byte == 0), default=0)
                sound = zlib.crc32(store[at + 12:end]) == struct.unpack_from("<I", store, at + 8)[0]
                name = at + 20
                found.append(Node(store[name:name + name_len], store[name + name_len:end], status if sound else BEGUN, at))
        at = store.find(b"KV40", at + 4)
    return found


def live_nodes(store: bytes) -> dict[bytes, Node]:
    """The nodes EasyFlash finds in `store`: of each name the one written, or
    the one being replaced where the power went before its next was."""
    found: dict[bytes, Node] = {}
    for node in nodes(store):
        if node.status in (WRITTEN, BEING_REPLACED) and (
                node.name not in found or node.status <= found[node.name].status):
            found[node.name] = node
    return found


def live(store: bytes) -> dict[bytes, bytes]:
    """The values EasyFlash finds in `store` (live_nodes)."""
    return {name: node.value for name, node in live_nodes(store).items()}


def parse_store(data, region=APP_STORE):
    """The values EasyFlash finds (`live`) in the store in `region` of a whole
    flash, by their names as text."""
    return {name.decode("latin1"): value for name, value in live(bytes(data[region[0]:region[1]])).items()}


def build(values: dict[bytes, bytes], size: int) -> bytes:
    """A store of `size` bytes holding `values` and nothing else, as EasyFlash
    lays one out: each sector filled in turn, the rest marked empty."""
    sectors, room = [b""], SECTOR - SECTOR_HEADER
    for name, value in values.items():
        node = written(name, value)
        if len(node) > room:
            raise ValueError(f"{name!r} is longer than a sector")
        if len(sectors[-1]) + len(node) > room:
            sectors.append(b"")
        sectors[-1] += node
    # EasyFlash keeps one sector empty, to move what it still needs into.
    if len(sectors) * SECTOR >= size:
        raise ValueError(f"the values do not fit the store's {size:#x} bytes")
    out = b""
    for at in range(size // SECTOR):
        held = sectors[at] if at < len(sectors) else b""
        used = FULL if at < len(sectors) - 1 else IN_USE if held else EMPTY
        out += (used + b"\0\xff\xff\xff\xff" + SECTOR_MAGIC + b"\xff" * 8 + held).ljust(SECTOR, b"\xff")
    return out


def encode_node(name, value):
    if isinstance(name, str):
        name = name.encode()
    if isinstance(value, str):
        value = value.encode()
    name_len = len(name)
    value_len = len(value)
    length = 20 + name_len + value_len + 8
    body = bytes([name_len]) + b"\xff\xff\xff" + struct.pack("<I", value_len) + name + value
    crc = zlib.crc32(body) & 0xffffffff
    node = b"KV40" + struct.pack("<I", length) + struct.pack("<I", crc) + body
    node += b"\x00\x00" + b"\xff" * 6
    return node


def written(name, value) -> bytes:
    """A node as a store holds it, the 8 bytes before it marked WRITTEN."""
    return b"\0" * WRITTEN + b"\xff" * (8 - WRITTEN) + encode_node(name, value)[:-8]


def _nodes_end(sector: bytes) -> int:
    """Where a sector's nodes end, walked as EasyFlash does, each by its length:
    past the sector where one's is not whole."""
    at = SECTOR_HEADER
    while sector[at + 8:at + 12] == b"KV40":
        at += struct.unpack_from("<I", sector, at + 12)[0] or SECTOR
    return at


def provision(data, creds, region=APP_STORE):
    """Write `creds`, {key: value}, into the store as EasyFlash would: each a
    node marked written after the last of a sector in use, else in an empty one,
    and any copy there already marked deleted. An erased store is laid out.
    data is a mutable bytearray of the whole flash. Raises ValueError if the
    store has no room for them; data is then unchanged."""
    creds = {name.encode() if isinstance(name, str) else name: value for name, value in creds.items()}
    start, end = region
    store = bytearray(data[start:end])
    if not store.strip(b"\xff"):
        data[start:end] = build(creds, end - start)
        return data
    for old in nodes(bytes(store)):
        if old.name in creds and old.status in (WRITTEN, BEING_REPLACED):
            store[old.at - 8:old.at - 8 + DELETED] = bytes(DELETED)
    sectors = range(0, len(store), SECTOR)
    for name, value in creds.items():
        node = written(name, value)
        for at in [at for used in (IN_USE, EMPTY) for at in sectors if store[at:at + 3] == used]:
            place = at + _nodes_end(store[at:at + SECTOR])
            if place + len(node) <= at + SECTOR and not store[place:place + len(node)].strip(b"\xff"):
                store[at:at + 3] = IN_USE
                store[place:place + len(node)] = node
                break
        else:
            raise ValueError("no room for a node of %d bytes in the store 0x%x-0x%x" % (len(node), start, end))
    data[start:end] = store
    return data


if __name__ == "__main__":
    import sys
    data = open(sys.argv[1], "rb").read()
    kv = parse_store(data)
    for k in ("wifi-ssid", "wifi-pass", "ssid", "pass"):
        if k in kv:
            print("  %-10s = %r" % (k, kv[k]))
    print("total keys:", len(kv))

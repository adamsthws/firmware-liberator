#!/usr/bin/env python3
"""EasyFlash V4 (EF40) KV40 reader/writer for S61 stock flash.

Node: "KV40"(4) | len u32 | crc32 u32 | name_len(1)+0xff*3 | value_len u32 |
      name | value | trailer(0x00 0x00 + 0xff*6)
  len = 20 + name_len + value_len + 8
  crc = zlib.crc32(bytes from the name_len field [+12] through end of value)
The app KV store spans 0x3e0000-0x3ebfff (active sector 0x3e3000); read raw.

The 8 bytes before each node are its status, one more of them made 0 at each
step of its life: so a value replaced stays, only marked deleted, until its
sector is erased. A sector starts with its own status, its magic and 8 spare
bytes; no node reaches into the next.
"""
from __future__ import annotations

import struct
import zlib
from dataclasses import dataclass

SECTOR = 0x1000
SECTOR_MAGIC = b"EF40"
SECTOR_HEADER = 20
# A node's status: the place, from 1, of the last of its bytes made 0.
UNWRITTEN, BEGUN, WRITTEN, BEING_REPLACED, DELETED = range(5)

APP_STORE = (0x3e0000, 0x3ec000)


def parse_store(data, region=APP_STORE):
    """Return {name: value} for CRC-valid KV40 nodes (last write wins)."""
    blob = data[region[0]:region[1]]
    out = {}
    i = 0
    while True:
        j = blob.find(b"KV40", i)
        if j < 0:
            break
        i = j + 4
        if j + 20 > len(blob):
            break
        name_len = blob[j + 12]
        value_len = struct.unpack_from("<I", blob, j + 16)[0]
        if name_len == 0 or name_len > 64 or value_len > 0x2000:
            continue
        name = blob[j + 20:j + 20 + name_len]
        value = blob[j + 20 + name_len:j + 20 + name_len + value_len]
        if len(value) != value_len:
            continue
        crc = struct.unpack_from("<I", blob, j + 8)[0]
        if zlib.crc32(blob[j + 12:j + 20 + name_len + value_len]) & 0xffffffff != crc:
            continue
        out[name.decode("latin1")] = value
    return out


@dataclass(frozen=True)
class Node:
    """One node as it is in a store, whatever its status."""
    name: bytes
    value: bytes
    status: int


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
                found.append(Node(store[name:name + name_len], store[name + name_len:end], status if sound else BEGUN))
        at = store.find(b"KV40", at + 4)
    return found


def live(store: bytes) -> dict[bytes, bytes]:
    """The values EasyFlash finds in `store`: of each name the node written, or
    the one being replaced where the power went before its next was."""
    found: dict[bytes, Node] = {}
    for node in nodes(store):
        if node.status in (WRITTEN, BEING_REPLACED) and (
                node.name not in found or node.status <= found[node.name].status):
            found[node.name] = node
    return {name: node.value for name, node in found.items()}


def build(values: dict[bytes, bytes], size: int) -> bytes:
    """A store of `size` bytes holding `values` and nothing else, as EasyFlash
    lays one out: each sector filled in turn, the rest marked empty."""
    sectors, room = [b""], SECTOR - SECTOR_HEADER
    for name, value in values.items():
        node = b"\0\0" + b"\xff" * 6 + encode_node(name, value)[:-8]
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
        used = b"\0\0\0" if at < len(sectors) - 1 else b"\0\0\xff" if held else b"\0\xff\xff"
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


def provision(data, creds, region=APP_STORE):
    """Append wifi-ssid/wifi-pass KV40 nodes into free (0xff) space of the store.
    data is a mutable bytearray of the whole flash. creds = {key: value}.
    Raises ValueError if the store has no room for them; data is then unchanged."""
    store_lo, store_hi = region
    # find end of the last well-formed KV40 node (append after it, into 0xff
    # space); "KV40" inside a value, with nonsense lengths, does not count
    blob = bytes(data[store_lo:store_hi])
    last = 0
    i = 0
    while True:
        j = blob.find(b"KV40", i)
        if j < 0:
            break
        i = j + 4
        if j + 20 > len(blob):
            break
        name_len = blob[j + 12]
        value_len = struct.unpack_from("<I", blob, j + 16)[0]
        if name_len == 0 or name_len > 64 or value_len > 0x2000:
            continue
        end = j + 20 + name_len + value_len + 8
        if end <= len(blob) and end > last:
            last = end
    pos = store_lo + ((last + 3) & ~3)  # 4-byte align
    nodes = [encode_node(name, value) for name, value in creds.items()]
    if pos + sum((len(node) + 3) & ~3 for node in nodes) > store_hi:
        raise ValueError("no room for %d bytes of nodes at 0x%x in the store 0x%x-0x%x"
                         % (sum(len(node) for node in nodes), pos, store_lo, store_hi))
    for node in nodes:
        data[pos:pos + len(node)] = node
        pos += (len(node) + 3) & ~3
    return data


if __name__ == "__main__":
    import sys
    data = open(sys.argv[1], "rb").read()
    kv = parse_store(data)
    for k in ("wifi-ssid", "wifi-pass", "ssid", "pass"):
        if k in kv:
            print("  %-10s = %r" % (k, kv[k]))
    print("total keys:", len(kv))

#!/usr/bin/env python3
"""List what is in the EasyFlash V4 (EF40) stores of a Beken device's flash dump
(ef40.py: a node's format, and which of a name's copies counts).

    ef40_dump.py FLASH          the values the firmware finds
    ef40_dump.py FLASH --all    every copy still there, and what its marks say of it
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from tools.beken import ef40  # noqa: E402

STORES = {"app": ef40.APP_STORE, "sys": (0x3f6000, 0x3fe000)}
# What a copy's marks say of it, where it is not the one the firmware finds.
NOT_FOUND = {ef40.UNWRITTEN: "never marked", ef40.BEGUN: "half written, or its CRC wrong",
             ef40.WRITTEN: "written, and another after it", ef40.BEING_REPLACED: "replaced", ef40.DELETED: "deleted"}


def preview(v):
    printable = all(32 <= b < 127 for b in v) and len(v) > 0
    if printable:
        return "str  %r" % (v.decode("latin1"),)
    if len(v) <= 16:
        return "hex  " + v.hex()
    return "hex  %s... (%d bytes)" % (v[:16].hex(), len(v))


def main():
    path = sys.argv[1]
    every = "--all" in sys.argv
    d = open(path, "rb").read()
    for label, (start, end) in STORES.items():
        store = d[start:end]
        live = ef40.live_nodes(store)
        print("\n===== %s (0x%x-0x%x) : %d keys =====" % (label, start, end - 1, len(live)))
        for node in ef40.nodes(store):
            found = live.get(node.name) == node
            if found or every:
                print("  0x%x %-22s (%4d B) %s%s" % (start + node.at, node.name.decode("latin1"), len(node.value),
                                                     preview(node.value), "" if found else f"  [{NOT_FOUND[node.status]}]"))


if __name__ == "__main__":
    main()

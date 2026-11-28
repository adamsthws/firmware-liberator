#!/usr/bin/env python3
"""The helper's ESP8266 images, packed from what the RTOS SDK's build makes
(esptool's `e9` image of each link), as boot.bin and eboot start them:

    python3 pack.py OUT USER1.e9 USER2.e9 HIGH.e9 LINK_HIGH

writes into OUT:

- `user1.bin`, `user2.bin`, `high.bin`: each link's `ea` image (the format
  tools/espressif/esp8266_image.py describes), which boot.bin starts: the
  e9 file's flash segments as one IROM block, headers kept, then an `e9`
  part of the RAM segments, its checksum, and the CRC-32 seal;
- `user1-e9.bin`: user1's e9 image as the build made it, which eboot starts
  at 0x1000 (the way back from Tasmota or ESPHome);
- `build.json`: the helper's version, as its app description carries it
  (the Makefile's PROJECT_VER, the core's BRIDGE_VERSION), each file's link,
  size and SHA-256, and where the links end, which the tool reads.

Standard library only, so it runs where the tool does.
"""

from __future__ import annotations

import hashlib
import json
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3]))

from tools.espressif import esp8266_image  # noqa: E402

USER1, USER2 = 0x1000, 0x81000
# Where every link ends: the run's record and the Wi-Fi sector follow
# (layout_esp8266.h's RECORD_AT).
LINKS_END = 0xF5000
SECTOR = 0x1000
IROM = (0x40200000, 0x40300000)
# An ESP-IDF app description: its magic, on a word, its version 16 bytes on
# and its project name 48 on, each 32 bytes NUL-padded (the SDK's
# esp_app_desc_t); the helper's project name, the Makefile's PROJECT_NAME,
# tells it from the magic's other copies in the code's literals.
APP_DESC_MAGIC = struct.pack("<I", 0xABCD5432)
APP_DESC_VERSION, APP_DESC_PROJECT = 16, 48
PROJECT = b"helper\0"


def segments(e9: bytes) -> tuple[int, int, int, list[tuple[int, bytes, int]]]:
    """An e9 image's flash mode, size byte, entry and segments (address,
    data, the data's offset in the file)."""
    if e9[:1] != b"\xe9":
        raise ValueError("not an e9 image")
    count, mode, size, entry = e9[1], e9[2], e9[3], struct.unpack_from("<I", e9, 4)[0]
    found, at = [], 8
    for _ in range(count):
        address, length = struct.unpack_from("<II", e9, at)
        if at + 8 + length > len(e9):
            raise ValueError("an e9 segment runs past the image")
        found.append((address, e9[at + 8:at + 8 + length], at + 8))
        at += 8 + length
    return mode, size, entry, found


def ea(e9: bytes, link: int) -> bytes:
    """The ea image boot.bin starts at `link`, from the e9 image built for it:
    its flash segments mapped where they lie in the e9 file, so the IROM
    block is the file's bytes from 16 to the last of them, the headers
    between kept, padded so the e9 part starts 16-aligned."""
    mode, size, entry, found = segments(e9)
    flash = [s for s in found if IROM[0] <= s[0] < IROM[1]]
    ram = [(address, data) for address, data, _ in found if not IROM[0] <= address < IROM[1]]
    if not flash or flash[0][2] != 16 or flash[0][0] != IROM[0] + link + 0x10:
        raise ValueError(f"the image is not linked for 0x{link:x}, its flash first")
    if any(s[2] < flash[-1][2] for s in found if s not in flash):
        raise ValueError("a RAM segment lies between the flash ones")
    last = flash[-1]
    block = e9[16:last[2] + len(last[1])]
    block += b"\0" * (-len(block) % 16)
    out = bytes([0xEA, 0x04, mode, size]) + struct.pack("<III", entry, 0, len(block)) + block
    part = bytes([0xE9, len(ram), mode, size]) + struct.pack("<I", entry)
    checksum = 0xEF
    for address, data in ram:
        part += struct.pack("<II", address, len(data)) + data
        for byte in data:
            checksum ^= byte
    part += b"\0" * (15 - len(part) % 16) + bytes([checksum])
    out += part
    out += b"\0" * (-len(out) % 4)
    return esp8266_image.sealed(out + b"\0\0\0\0")


def version(e9: bytes) -> str:
    """The version in the app description the image carries in its flash."""
    for address, data, _ in segments(e9)[3]:
        if IROM[0] <= address < IROM[1]:
            for at in range(0, len(data) - APP_DESC_PROJECT - len(PROJECT) + 1, 4):
                if data[at:at + 4] == APP_DESC_MAGIC and \
                        data[at + APP_DESC_PROJECT:at + APP_DESC_PROJECT + len(PROJECT)] == PROJECT:
                    found = data[at + APP_DESC_VERSION:at + APP_DESC_VERSION + 32]
                    return found.split(b"\0")[0].decode("ascii")
    raise ValueError("the image carries no app description")


def high_link(size: int) -> int:
    """Where the high link goes: as high as an image `size` long fits below
    LINKS_END, on a sector."""
    return LINKS_END - (size + SECTOR - 1) // SECTOR * SECTOR


def entry(name: str, data: bytes, link: int) -> dict:
    return {"file": name, "link": f"0x{link:x}", "size": len(data), "sha256": hashlib.sha256(data).hexdigest()}


def main(argv: list[str]) -> int:
    if len(argv) != 5:
        print(__doc__, file=sys.stderr)
        return 2
    out, link_high = Path(argv[0]), int(argv[4], 0)
    built = {name: Path(path).read_bytes() for name, path in zip(("user1", "user2", "high"), argv[1:4])}
    images = {"user1": ea(built["user1"], USER1), "user2": ea(built["user2"], USER2),
              "high": ea(built["high"], link_high)}
    if high_link(len(images["high"])) != link_high:
        raise SystemExit(f"the high link is {len(images['high'])} bytes: it goes at "
                         f"0x{high_link(len(images['high'])):x}, not 0x{link_high:x}")
    versions = {version(data) for data in built.values()}
    if len(versions) != 1:
        raise SystemExit(f"the links carry different versions: {', '.join(sorted(versions))}")
    out.mkdir(parents=True, exist_ok=True)
    record = {"version": versions.pop(), "links_end": f"0x{LINKS_END:x}", "files": []}
    for name, link in (("user1", USER1), ("user2", USER2), ("high", link_high)):
        (out / f"{name}.bin").write_bytes(images[name])
        record["files"].append(entry(f"{name}.bin", images[name], link))
    (out / "user1-e9.bin").write_bytes(built["user1"])
    record["files"].append(entry("user1-e9.bin", built["user1"], USER1))
    (out / "build.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    for item in record["files"]:
        print(f"{item['file']}: {item['size']} bytes at {item['link']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

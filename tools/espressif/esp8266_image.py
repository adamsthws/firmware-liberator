"""ESP8266 app images, as the NONOS SDK's tools make them and boot.bin starts
them: what the helper's tool side and the emulator's flash share.

A `user1.bin` or `user2.bin` (the `ea` format) is a 16-byte header (`ea 04`,
the flash mode and size, the entry point, 0, the IROM block's length), the
IROM block (mapped in place: its first byte at link + 0x10), then an `e9`
image holding only the RAM segments, its checksum, and a last word, the
CRC-32 `sealed` gives. boot.bin takes `e9` and `ea 04` alike
(docs/espressif-research.md).
"""

from __future__ import annotations

import struct
import zlib


def sealed(app: bytes) -> bytes:
    """`app` with its last word the CRC-32 the SDK's tools end a user1 or
    user2 file with (gen_appbin.py, pack_fw.py's esp8266_crc32)."""
    crc = zlib.crc32(app[:-4])
    return app[:-4] + struct.pack("<I", crc ^ 0xFFFFFFFF if crc & 0x80000000 else crc + 1)

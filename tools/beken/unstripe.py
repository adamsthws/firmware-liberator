#!/usr/bin/env python3
"""Un-stripe a raw Beken flash dump into a logical image, and decode its RBL
headers.

Beken stores flash CRC-striped: 32 data bytes then a 2-byte CRC, repeating. The
logical image (what the CPU sees, so that a CPU address equals a file offset) is
the dump with every block's 2 CRC bytes removed. Produce it once, then point the
disassembler / xref / decompiler tools at the logical image.

Uses the CRC this project's tools use (rebuild_dump.crc16) and stock_app's
un-striping, so it needs only the standard library.

Usage:
  unstripe.py [RAW_DUMP] [OUT_LOGICAL]
    RAW_DUMP      raw flash dump (default: $AUTOFLASH_BEKEN_EMU_DUMP, else the public
                  S61 dump beken-emu.sh dump fetches)
    OUT_LOGICAL   output path (default: ./logical.bin)
"""
import os
import sys
import struct
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))   # the checkout
from tools.beken.rebuild_dump import crc16  # noqa: E402  (Beken's CRC16, kept in one place)
from tools.beken.stock_app import unstripe  # noqa: E402

PUBLIC_DUMP = HERE.parents[1] / "captures/emulation/beken/firmwares/Sonoff_S61s_EUPlug_WBBK_01P_V1.3.bin"
raw = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("AUTOFLASH_BEKEN_EMU_DUMP", str(PUBLIC_DUMP))
out = sys.argv[2] if len(sys.argv) > 2 else "logical.bin"

data = Path(raw).read_bytes()
logical = unstripe(data)
Path(out).write_bytes(logical)

# Sanity: how many 34-byte blocks carry a valid CRC (vs erased / not strided).
blocks = len(data) // 34
valid = sum(1 for b in range(blocks)
            if crc16(data[b*34:b*34+32]).to_bytes(2, "big") == data[b*34+32:b*34+34])
print(f"{raw}: {len(data):#x} physical -> {out}: {len(logical):#x} logical "
      f"({valid}/{blocks} blocks CRC-valid)")

# RBL update containers (bootloader, app, staged OTA). 96-byte header.
ALGO = {0: "none", 1: "XOR", 2: "AES256"}
CMPR = {0: "none", 1: "gzip", 2: "quicklz", 3: "fastlz"}
i = 0
while (i := logical.find(b"RBL\x00", i)) >= 0:
    h = logical[i:i+96]
    algo, algo2, ts = struct.unpack_from("<HHI", h, 4)
    name = h[12:28].split(b"\0")[0].decode(errors="replace")
    ver = h[28:52].split(b"\0")[0].decode(errors="replace")
    crc, fnv, rawsz, pkg, icrc = struct.unpack_from("<IIIII", h, 76)
    print(f"RBL @{i:#08x}: name={name} version={ver} "
          f"encrypt={ALGO.get(algo & 0xff, algo)} compress={CMPR.get(algo >> 8, algo >> 8)} "
          f"time={time.strftime('%Y-%m-%d', time.gmtime(ts))} "
          f"raw={rawsz:#x} package={pkg:#x} crc32={crc:08x}")
    i += 4

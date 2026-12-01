#!/usr/bin/env python3
"""Stage an rt_ota .rbl in the S61's download slot and boot the stock bootloader
over it on the Python emulator - the second half of a conversion, the one the
device does by itself after the cloud-pushed download, and the whole of a
reversion's apply. Archived: it needs that emulator's image, which the Beken
emulator no longer runs (tools/beken/README.md, "The research drivers").

A copy of a dump is made with the image at 0x286000 (the slot erased first), and
test Wi-Fi credentials in the EasyFlash store unless SEED=0, so the firmware the
bootloader installs has a network to join (tools/beken/emulator/stage_apply.py).
The emulator models the flash writes the bootloader makes (flash_writethrough:
the RDID and the XIP mirror, its patch 0003), and the flash as the run leaves it
is saved to OUT: a second boot of OUT,
`beken-emu.sh run OUT --wifi --wifi-peer ap --wifi-ssid SSID --wifi-pass PASS`,
showed the installed firmware start afresh and join.

    beken-emu.sh python [NAME=VALUE...] archive/s61-research/stage_apply_boot.py DUMP IMAGE.rbl OUT
    (settings: SECS=120, SSID, PASS, SEED=0 for no credentials; IMAGE "-" boots DUMP as it is)
"""
from __future__ import annotations

import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "tools" / "beken" / "emulator"), str(ROOT / "tools" / "beken")]   # stage_apply, ef40
import ef40  # noqa: E402
from stage_apply import DOWNLOAD_SLOT, stage  # noqa: E402


def boot(path: Path, secs: float) -> bytes:
    """Boot the flash at `path` from its bootloader for `secs` seconds, with the
    emulator modelling the flash writes, and save the flash as it ends to `path`."""
    root = Path(os.environ.get("BK_EMU_ROOT", "/opt/beken-emulator"))
    sys.path.insert(0, str(root))
    from src.main import build_emulator  # noqa: E402  (the emulator, in its container)
    emu = build_emulator(str(path), chip="BK7238", with_boot=True, only_uart=True, save_decrypted=False)
    emu.flash_writethrough = True
    emu.setup()
    started = time.time()
    threading.Thread(target=emu.run, daemon=True).start()
    time.sleep(secs)
    try:
        emu.stop()
    except Exception:   # the emulator may already have stopped by itself
        pass
    time.sleep(1)
    flash = bytes(emu.physical_flash if emu.physical_flash is not None else emu.raw_flash)
    path.write_bytes(flash)
    sys.stdout.flush()
    print("\n[stage] ran %.0f s; the flash as it ends is %s" % (time.time() - started, path), flush=True)
    return flash


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print("usage: stage_apply_boot.py DUMP IMAGE.rbl OUT   (env: SECS, SSID, PASS, SEED=0; IMAGE - boots DUMP as it is)",
              file=sys.stderr)
        return 2
    dump, image, out = (Path(argv[0]), argv[1], Path(argv[2]))
    secs = float(os.environ.get("SECS", "120"))
    ssid, password = os.environ.get("SSID", "AutoflashNet"), os.environ.get("PASS", "autoflash1234")
    flash = bytearray(dump.read_bytes())
    print("[stage] EasyFlash keys:", " ".join(sorted(ef40.parse_store(flash))), flush=True)
    credentials = None if os.environ.get("SEED", "1") == "0" else {
        "wifi-ssid": ssid.encode(), "wifi-pass": password.encode()}
    rbl = None if image == "-" else Path(image).read_bytes()
    stage(flash, rbl, credentials)
    if rbl is not None:
        print("[stage] %d bytes of %s at 0x%x" % (len(rbl), Path(image).name, DOWNLOAD_SLOT[0]), flush=True)
    out.write_bytes(flash)

    boot(out, secs)
    os._exit(0)   # the emulator's threads do not all stop; the flash is saved


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

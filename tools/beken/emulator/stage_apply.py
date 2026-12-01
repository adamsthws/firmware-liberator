"""An rt_ota .rbl staged in the S61's download slot, where the stock bootloader
applies it from, and Wi-Fi credentials added to the EasyFlash store: how the
emulated device's flash is first made (device_state.py), and what the checks
lay out (helper_check.py). Booting the bootloader over it on the Python
emulator, as the research did, is archive/s61-research/stage_apply_boot.py.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "tools" / "beken"))   # the Beken tools
import ef40  # noqa: E402

DOWNLOAD_SLOT = (0x286000, 0x3E0000)   # the stock download partition, up to the per-device region


def stage(flash: bytearray, image: bytes | None, credentials: dict[str, bytes] | None = None) -> bytearray:
    """`flash` with `image` in the erased download slot and `credentials` added to
    the EasyFlash store; either may be None. Changed in place and returned."""
    if credentials:
        ef40.provision(flash, credentials)
    if image is not None:
        start, end = DOWNLOAD_SLOT
        if image[:4] != b"RBL\0":
            raise ValueError("the image is not an rt_ota RBL (no 'RBL\\0' magic)")
        if len(image) > end - start:
            raise ValueError("the image (%d bytes) does not fit the download slot (%d bytes)"
                             % (len(image), end - start))
        flash[start:end] = b"\xff" * (end - start)
        flash[start:start + len(image)] = image
    return flash


def staged(flash: bytes, image: bytes) -> bool:
    """Whether `image` is in the download slot, byte for byte, where the stock
    bootloader applies it from - as the device stages a download, verbatim."""
    start, end = DOWNLOAD_SLOT
    return len(image) <= end - start and flash[start:start + len(image)] == image

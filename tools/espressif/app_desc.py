"""ESP-IDF's app description (esp_app_desc_t): the one place that reads it.

Every ESP-IDF app holds one right after its image header (24 bytes) and first
segment header (8), so 32 bytes in. It says what the app is, and when and from
what it was built.

Each read asks only for the bytes it uses: the magic needs the magic's own four
bytes, the ELF hash the bytes up to its end, `parse` all 256 of the description.
`parse_partial` is the one read that takes less: device_facts describes a slot
from what a short slice of it holds, a field cut at the end of the slice and all.
"""

from __future__ import annotations

import struct

MAGIC = 0xABCD5432
OFFSET = 32
SIZE = 256
# Where each text field is in the structure, and how long it is.
FIELDS = {"version": (16, 32), "project": (48, 32), "time": (80, 16), "date": (96, 16), "idf": (112, 32)}
ELF_SHA256_AT = 144
ELF_SHA256_SIZE = 32


def has_magic(image: bytes) -> bool:
    """Whether the image has an app description at its start (an app, not, say,
    a factory image, which starts with the bootloader)."""
    return image[OFFSET:OFFSET + 4] == struct.pack("<I", MAGIC)


def parse(image: bytes) -> dict[str, str] | None:
    """The text fields of the description at the start of an app image; None
    where the image holds no description there or ends before all of it."""
    return parse_partial(image) if len(image) >= OFFSET + SIZE else None


def parse_partial(image: bytes) -> dict[str, str] | None:
    """The text fields as far as the image reaches, for a short slice of an app:
    a field the image ends in comes back cut at the end, a later one empty. The
    result does not say which were cut; None only where there is no magic."""
    if not has_magic(image):
        return None
    return {name: image[OFFSET + start:OFFSET + start + size].split(b"\0", 1)[0].decode("ascii", "replace")
            for name, (start, size) in FIELDS.items()}


def elf_sha256(image: bytes) -> str | None:
    """The SHA-256 of the ELF an app was built from (app_elf_sha256), the same
    in every device running that build; None where there is no description or
    the image ends before the hash does."""
    end = OFFSET + ELF_SHA256_AT + ELF_SHA256_SIZE
    if not has_magic(image) or len(image) < end:
        return None
    return image[end - ELF_SHA256_SIZE:end].hex()

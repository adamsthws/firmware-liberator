"""What Sonoff's ESP8266 firmware keeps of its relays' settings - each one's
inching, and on the four-channel build interlock - read from a backup of its
flash as that firmware reads it as it starts (its code, and what it did in the
emulator: docs/espressif-research.md#inching-and-interlock-on-the-esp8266-builds).

It is a record in clear in one of two sectors (SECTORS), another sector's first
byte (INDEX) saying which: 0 the first, anything else, blank too, the second. A
record's length differs by version, and by build where in it each setting is
(Shape). The four-channel build saves without erasing, in slots in turn, and
marks each slot written with four zero bytes at its sector's end: the newest is
the last one marked, in the index sector too (Shape.ring), and one half marked
is not marked. The one-relay builds never read a mark, though some of their
versions can leave one.

A setting never set is all ones, which each firmware takes as off. A value no
firmware writes is not understood, and then nothing of the record is, as another
layout would show as one: never guessed, though the firmware takes most as off.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import NamedTuple

SECTORS, INDEX = (0x7C000, 0x7D000), 0x7E000
END = 0x7F000
# A slot's size and how many there are, in a record's sector and in the index
# sector, and where in each sector the slots' marks start, MARK each.
SLOT, SLOTS, MARKS = 400, 10, 0xFD7
INDEX_SLOT, INDEX_SLOTS, INDEX_MARKS = 200, 20, 0xFAF
MARK = bytes(4)

# The times inching takes (ms): whole steps, up to the longest.
STEP, LONGEST = 500, 3_600_000


@dataclass(frozen=True)
class Shape:
    """Where a build's record has each channel's power-on state (0 off, 1 on,
    2 as it was), whether its relay is on, whether its inching is, each `size`
    bytes, and inching's time in ms (4 bytes, as every number the lowest
    first). `lock`: interlock's byte. `common`: an earlier version's one
    inching for every channel, its byte and its time, which the firmware gives
    each as it starts."""
    startup: int
    state: int
    pulse: int
    width: int
    channels: int = 1
    size: int = 4
    ring: bool = False
    lock: int | None = None
    common: tuple[int, int] | None = None

    @property
    def length(self) -> int:
        """As much of a record as holds them: the MINI's has room for a
        network's name and password after."""
        return self.width + 4 * self.channels if self.lock is None else self.lock + 1


# By the model Sonoff's firmware calls itself: PSA-B01-GL, ITA-GZ1-GL,
# PSF-B01-GL and PSF-BD1-GL; PSA-BHA-GL; PSC-B67-GL; PSF-B04-GL.
SWITCH = Shape(startup=0, state=4, pulse=12, width=16)
THERMOSTAT = Shape(startup=0, state=4, pulse=8, width=12)
METER = Shape(startup=0x28, state=0x2C, pulse=0x50, width=0x54)
FOUR_CHANNELS = Shape(startup=0, state=4, pulse=16, width=20, channels=4, size=1, ring=True, lock=36, common=(8, 12))


class Settings(NamedTuple):
    """Each channel (1 the first) whose relay goes off by itself, and how long
    after it comes on (ms); and interlock, None on a build that has none."""
    inching: dict[int, int]
    interlock: bool | None


def _last_marked(flash: bytes, marks: int, slots: int) -> int:
    """The last slot marked written, the first where none is."""
    return next((n for n in reversed(range(slots)) if flash[marks + 4 * n:marks + 4 * n + 4] == MARK), 0)


def newest(flash: bytes, shape: Shape) -> bytes | None:
    """The record the firmware starts with; None from a flash that ends before."""
    if len(flash) < END:
        return None
    entry = _last_marked(flash, INDEX + INDEX_MARKS, INDEX_SLOTS) if shape.ring else 0
    sector = SECTORS[flash[INDEX + INDEX_SLOT * entry] != 0]
    at = sector + (SLOT * _last_marked(flash, sector + MARKS, SLOTS) if shape.ring else 0)
    return flash[at:at + shape.length]


def alone(record: bytes, shape: Shape) -> bytes:
    """A record with nothing in it but the settings `fields` gives, each in its
    place: the rest, not all of it known, as in one never written."""
    channels, size = shape.channels, shape.size
    places = [(shape.startup, size * channels), (shape.state, size * channels), (shape.pulse, size * channels),
              (shape.width, 4 * channels), *([] if shape.lock is None else [(shape.lock, 1)]),
              *([(shape.common[0], size), (shape.common[1], 4)] if shape.common else [])]
    blank = bytearray(b"\xff" * len(record))
    for at, length in places:
        blank[at:at + length] = record[at:at + length]
    return bytes(blank)


def fields(record: bytes, shape: Shape) -> dict[str, list[int | None]]:
    """The settings in a record as its firmware has them, each one's numbers by
    its name in Shape, None for one never set."""
    def values(at: int, size: int, count: int) -> list[int | None]:
        found = [record[at + size * n:at + size * (n + 1)] for n in range(count)]
        return [None if each == b"\xff" * size else int.from_bytes(each, "little") for each in found]

    channels, size = shape.channels, shape.size
    return {"startup": values(shape.startup, size, channels), "state": values(shape.state, size, channels),
            "pulse": values(shape.pulse, size, channels), "width": values(shape.width, 4, channels),
            "lock": [] if shape.lock is None else values(shape.lock, 1, 1),
            "common": [*values(shape.common[0], size, 1), *values(shape.common[1], 4, 1)] if shape.common else []}


def settings(record: bytes, shape: Shape) -> Settings | None:
    """What a record says; None where any of it is not understood, those of its
    settings not given here too."""
    startups, states, pulses, widths, locks, common = fields(record, shape).values()
    if common:
        if common[0] == 1:
            pulses, widths = [1] * shape.channels, common[1:] * shape.channels
        states, widths = states + common[:1], widths + common[1:]
    if not (set(startups) <= {None, 0, 1, 2} and set(states + pulses + locks) <= {None, 0, 1}
            and all(width is None or (0 < width <= LONGEST and width % STEP == 0) for width in widths)):
        return None
    inching = {n: width for n, (pulse, width) in enumerate(zip(pulses, widths), 1) if pulse}
    # Turning interlock on clears every channel's inching, and none is taken while it is on.
    if None in inching.values() or (inching and any(locks)):
        return None
    return Settings(inching, bool(locks[0]) if locks else None)

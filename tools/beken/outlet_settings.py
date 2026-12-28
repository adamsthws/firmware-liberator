"""What Sonoff's Beken firmware keeps of its relay's inching, read from a backup
of the device's own data as that firmware finds it as it starts (what each
version did in the emulator: docs/beken-research.md#inching).

It is in the app store, EasyFlash's: the value KEY, JSON in clear, its `pulses`
an entry for each outlet: `outlet` 0, `pulse` whether it is on ("on" or "off"),
`switch` what the relay goes to by itself and `width` after how long, in ms.
"""

from __future__ import annotations

import json
from typing import Any

from tools.autoflash import records
from tools.beken import ef40, layouts

KEY = b"outlet&conf"
# The times the firmware takes from the app (ms): whole steps, up to the longest.
# One already in the store it acts on, whatever it is.
STEP, LONGEST = 500, 86_399_500

# Where a backup's region has the store: all of its partition, as EasyFlash
# writes in each of its sectors in turn. Matter's store, further on, is
# EasyFlash's too.
_START, _SIZE = next((start, size) for name, start, size in layouts.BEKEN_4M.partitions if name == "NVS")
STORE = slice(_START - records.BEKEN_REGION[0], _START - records.BEKEN_REGION[0] + _SIZE)


def kept(region: bytes) -> bytes | None:
    """The value the firmware finds in a backup's region (records.BEKEN_REGION);
    None where it finds none. A device that has run it always has one: it
    writes its own where it finds none."""
    return ef40.live(region[STORE]).get(KEY)


def pulse(value: bytes) -> tuple[Any, Any, Any] | None:
    """The relay's `pulse`, `switch` and `width` as they are in the value, not
    judged; None where it is not this JSON or has no such entry."""
    try:
        outlets = json.loads(value.split(b"\0", 1)[0])["pulses"]
        entry = next(each for each in outlets if each["outlet"] == 0)
        return entry["pulse"], entry["switch"], entry["width"]
    except (ValueError, LookupError, TypeError, StopIteration):
        return None

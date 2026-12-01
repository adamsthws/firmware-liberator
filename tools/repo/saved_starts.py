"""The names of the starting devices the fault suites' prep saves, the same
for every family: each keyed by the device it is a copy of, so two devices'
preps in one tree never take each other's.

A saved start is named `<start>@<device>`: what it is - the start as the
suite names it (`suite-tasmota`, `stub-suite-esphome`, `openbeken` ...) - and
whose: the device's kind (its key) and, where the suite runs a device by its
MAC (Espressif), the MAC's last four digits. Those tell apart two test copies
of one kind, which run other firmware or start otherwise
(public_dump.COPIES: another release in the other slot, a motor set up),
and a copy made under another MAC (copy_device.py). The name follows from
the device alone, fixed before anything is saved: the Espressif suite once
chose it by whose records it found saved there, and two preps side by side,
neither saved yet, both took the same name, one device's start then
written over, or taken for, the other's.

A start saved under the name before (no `@`) is refused rather than read:
that name is the one two devices could share, so what it holds may be
another device's (named_before, PREP_AGAIN).
"""
from __future__ import annotations

import re
from pathlib import Path

SEPARATOR = "@"

# What a suite says of a start saved under its name from before per-device names.
PREP_AGAIN = ("Saved starting devices named as before they were kept per device: {names}. "
              "One may be another device's, so none is used. Run prep again for this device "
              "(prep-update too for an update's start).")


def device(kind, mac: str | None = None) -> str:
    """Whose a saved start is: `kind`'s key, and the last four digits of
    `mac` where the suite runs the device by its MAC."""
    if not mac:
        return kind.key
    digits = mac.replace(":", "").replace("-", "").lower()
    return f"{kind.key}-{digits[-4:]}"


def name(start: str, kind, mac: str | None = None) -> str:
    """The saved start `start` of the device of `kind` (and `mac`)."""
    return f"{start}{SEPARATOR}{device(kind, mac)}"


def of_kind(saved: Path, start: str, kind) -> list[Path]:
    """The saved starts `start` in `saved` of every device of `kind`."""
    whose = re.compile(re.escape(f"{start}{SEPARATOR}{kind.key}") + r"(-[0-9a-f]{4})?")
    return sorted(path for path in saved.glob(f"{start}{SEPARATOR}*") if whose.fullmatch(path.name))


def named_before(saved: Path, starts, kind, mac: str | None = None) -> list[str]:
    """The folders in `saved` named as each of `starts` was before saved starts
    were kept per device - the start alone, or, on the Espressif suite, with
    the MAC's last four digits after it - where the device has none of its
    own of that start: from a tree prepared before, to be prepared again."""
    found = []
    for start in starts:
        if (saved / name(start, kind, mac)).exists():
            continue
        earlier = [start] + ([f"{start}-{device(kind, mac).rsplit('-', 1)[1]}"] if mac else [])
        found += [old for old in earlier if (saved / old).is_dir()]
    return sorted(found)


def refuse_named_before(saved: Path, starts, kind, mac: str | None = None) -> None:
    """A batch stopped, saying what to do, where the device's starts are only
    under the names before (named_before)."""
    found = named_before(saved, starts, kind, mac)
    if found:
        raise SystemExit(PREP_AGAIN.format(names=", ".join(found)))


def results(out: Path, kind, first, copy: str = "") -> Path:
    """Where a suite's results and prep logs for the device of `kind` go:
    `out` for the family's `first` device, as before there were others, and
    beside it, named for the kind - and for the test copy, `copy` - for any
    other."""
    if kind is not first:
        out = out.with_name(f"{out.name}-{kind.key}")
    if copy:
        out = out.with_name(f"{out.name}-{copy}")
    return out

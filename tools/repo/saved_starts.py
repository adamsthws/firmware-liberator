"""The names of the starting devices the fault suites' prep saves, the same
for every family: each keyed by the device it is a copy of, so two devices'
preps in one tree never take each other's.

A saved start is named `<start>@<device>`: what it is - the start as the
suite names it (`suite-tasmota`, `stub-suite-esphome`, `openbeken` ...) - and
whose: the device's kind (its key) and the MAC's last four digits - an
Espressif device's own, a Beken device's from the flash it starts from.
Those tell apart two test copies of one kind, which run other firmware or
start otherwise (public_dump.COPIES: another release in the other slot, a
motor set up), and a copy made under another MAC (copy_device.py), or two
flashes of one Beken kind. The kind is device_kind's, the one way every
suite tells it. The name follows from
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

from tools.autoflash import kinds, records

SEPARATOR = "@"

# What a suite says of a start saved under its name from before per-device names.
PREP_AGAIN = ("Saved starting devices named as before they were kept per device: {names}. "
              "One may be another device's, so none is used. Run prep again for this device "
              "(prep-update too for an update's start).")


# What a suite says of a device whose kind it cannot tell, rather than take it
# for an S60 or an S61 as it once did, and run, name and judge it as one.
UNKNOWN_KIND = ("{whose} names no model the tooling knows ({said}): fix it, or name another device. "
                "No device is taken for one it may not be.")


def device_kind(mac: str | None = None, key: str | None = None,
                setting: str = "AUTOFLASH_BEKEN_EMU_FLASH_DEVICE") -> kinds.Kind:
    """The kind of the device a suite runs, the one way every suite tells it:
    an Espressif device by its record's product model (device.json, by `mac`),
    a Beken or ESP8266 device, which has no record, by its kind's `key`, as
    `setting` gives it (AUTOFLASH_BEKEN_EMU_FLASH_DEVICE,
    AUTOFLASH_ESP8266_EMU_FLASH_DEVICE). Refused (UNKNOWN_KIND) where neither
    names a kind any tooling knows (kinds.EVERY)."""
    if key is not None:
        kind = kinds.find(key)
        whose, said = setting, repr(key)
    elif mac:
        path = records.device_dir(mac) / records.DEVICE_FILE
        model = records.read_device(mac).get("product_model")
        kind = kinds.for_account(model, None, kinds.EVERY)
        whose = f"device {mac}'s record"
        said = f"product model {model!r} in {path}" if model else f"no product model: {path}"
    else:
        raise SystemExit(UNKNOWN_KIND.format(whose="The suite", said="no device given"))
    if kind is None:
        raise SystemExit(UNKNOWN_KIND.format(whose=whose, said=said))
    return kind


def device(kind, mac: str | None = None) -> str:
    """Whose a saved start is: `kind`'s key, and the last four digits of
    `mac` where it is given."""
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
    the MAC's last four digits after it, or on the Beken suite named for the
    kind alone - where the device has none of its own of that start: from a
    tree prepared before, to be prepared again."""
    found = []
    for start in starts:
        if (saved / name(start, kind, mac)).exists():
            continue
        earlier = [start] + ([f"{start}-{device(kind, mac).rsplit('-', 1)[1]}", name(start, kind)] if mac else [])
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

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

A batch needs the starts its scenarios begin from, and makes the ones that
are missing, or made with other firmware than this checkout installs, before
any scenario runs (ensure), the same for every family: a missing start would
otherwise be NOT-FIRED or an ERROR on every scenario that begins from it.
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import fcntl
import hashlib
import json
import os
import re
import shutil
import threading
import time
from collections.abc import Iterator
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import IO

from tools.autoflash import kinds, records
from tools.repo import emulator_cap, scenario_times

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


# -- making the starts a batch needs -----------------------------------------
# What a start was made with, kept in it: the firmware the tool installs that
# a converted start holds, the release whose tool made an update's, as the
# suite's own recipe says (recipe_of in each suite). A start with none, made
# before it was kept or one a run left part way, is made again.
RECIPE_FILE = "firmware.json"
# The SHA-256 of the flash of the start one was made from (Needs.sources), kept
# in it: one made from a start since made again - after a pin moved, or anew -
# holds what that start held before, and is made again too.
SOURCE_FILE = "made-from.sha256"
# The lock a tree keeps for each device's starts: a batch holds it shared for as long as it runs, a maker
# holds it exclusive, so a start is never rewritten under a batch that reads it.
LOCK_FILE = ".making-{whose}.lock"
# How long a maker waits for the batches reading the starts to end before it
# refuses, how long a batch waits for a maker - longer than one maker may
# take, its wait for room (ADMIT_WAIT) and its run's limit, the longest a Beken
# prep-update's (EARLIER_PREP_LIMIT, which a test holds below it) (seconds),
# and how often it looks and says it still waits.
MAKE_WAIT = 120.0
MAKER_WAIT = 3 * 3600.0
POLL = 1.0
REPORT_EVERY = 60.0
# A start made is under this name until it is whole, then put in place of the
# one before, which waits under another for as long as the two are swapped: a
# making that fails leaves what was ready, and one that is killed leaves what
# recover puts right.
MAKING = ".making"
OLD = ".old"
# Written in a made start once it is whole: what tells recover a swap was under way.
SEALED = ".sealed"
# How long a maker waits for room for its emulator (seconds) while it holds the
# lock: the others' makers and batches wait for it meanwhile.
ADMIT_WAIT = 1800.0

UNMADE = "not made"
MADE_AGAIN = "made again, as asked"
SOURCE_UNREADY = "made from {source}, which is made again"
SOURCE_MOVED = "made from {source} as it was before that was made again"
REFUSED = ("Saved starting devices the scenarios begin from are not ready: {what}. "
           "Make them with: {commands}.")
CANNOT = "{start} cannot be made on this computer: {why}. Make it where it can, with: {command}."
NOT_MADE = "{maker} ran, but {what} is still not ready: see its log"
BUSY = ("Saved starting devices {what}are to be made, but this tree's are in use: {lock} is held by another run - "
        "a batch for as long as it runs, a maker while it makes. Wait for it to end, or run this one from another tree.")
MAKING_SLOW = ("Saved starting devices are being made by another run of this tree ({lock} is held by it), which "
               "has not finished: wait for it, or make them from another tree.")
NO_MAKER = "{start} is to be made by {maker}, which this suite has no maker of ({makers})"
ADMIT_SLOW = ("no room for the emulator of a starting device in {wait:.0f} s (the computer's emulators are all "
              "busy): the saved starts are not made, and the lock on them is let go")

# The locks this process holds, for as long as it runs (as emulator_instances'
# claims are): a batch reads its starts to its end.
HELD: dict[Path, IO[str]] = {}
# The locks this process holds exclusive now (exclusive), which a making inside one takes no second of.
LOCKED: set[Path] = set()


def say(line: str) -> None:
    """What a making, or a wait for one, says as it goes."""
    print(line, flush=True)


def write_recipe(folder: Path, recipe: object) -> None:
    """Record what the start in `folder` was made with."""
    (folder / RECIPE_FILE).write_text(json.dumps(recipe), encoding="utf-8")


def recipe_problem(folder: Path, recipe: object) -> str | None:
    """Why the start in `folder` was not made with `recipe`; None where it was."""
    try:
        made = json.loads((folder / RECIPE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return f"made with no record of its firmware (no {RECIPE_FILE})"
    return None if made == recipe else f"made with other firmware than this checkout installs ({RECIPE_FILE})"


def flash_digest(folder: Path) -> str | None:
    """The SHA-256 of the flash of the start in `folder`; None where it has none."""
    digest = hashlib.sha256()
    try:
        with open(folder / "flash.bin", "rb") as flash:
            while chunk := flash.read(1 << 20):
                digest.update(chunk)
    except OSError:
        return None
    return digest.hexdigest()


def made_from(folder: Path, source: Path) -> bool:
    """Whether the start in `folder` was made from the one in `source` as it is
    now (SOURCE_FILE)."""
    try:
        kept = (folder / SOURCE_FILE).read_text(encoding="utf-8")
    except OSError:
        return False
    return kept == flash_digest(source)


def making(final: Path) -> Path:
    """Where the start to go at `final` is made: beside it, under another name."""
    return final.with_name(final.name + MAKING)


def final_of(made: Path) -> Path:
    """The start that the one made at `made` (making) is to take the place of."""
    return made.with_name(made.name.removesuffix(MAKING))


def old_of(final: Path) -> Path:
    return final.with_name(final.name + OLD)


def put_in_place(final: Path) -> None:
    """The start made at making(final) in place of `final`, which goes only
    now that the new one is whole. The new one is sealed first, so that a swap
    stopped half way is finished, not lost (recover), and one whose second step
    fails puts the old one back."""
    made, old = making(final), old_of(final)
    (made / SEALED).write_text("", encoding="utf-8")
    if final.exists():
        shutil.rmtree(old, ignore_errors=True)
        os.replace(final, old)
    try:
        os.replace(made, final)
    except OSError:
        if old.exists() and not final.exists():
            os.replace(old, final)
        raise
    (final / SEALED).unlink(missing_ok=True)
    shutil.rmtree(old, ignore_errors=True)


def recover(saved: Path, whose: str) -> None:
    """What a making of `whose`'s starts that was killed left in `saved` put
    right, under the exclusive lock on them: a start sealed and not yet in place
    is put in place, one that was not whole is removed, and a start moved aside
    for the swap and not replaced is moved back (else it is removed). Another
    device's are left alone: its own maker, under its own lock, may be making
    them now."""
    for made in sorted(saved.glob(f"*{SEPARATOR}{whose}{MAKING}")):
        if (made / SEALED).exists():
            put_in_place(final_of(made))
        else:
            shutil.rmtree(made, ignore_errors=True)
    for old in sorted(saved.glob(f"*{SEPARATOR}{whose}{OLD}")):
        final = old.with_name(old.name.removesuffix(OLD))
        if final.exists():
            shutil.rmtree(old, ignore_errors=True)
        else:
            os.replace(old, final)


def replace(final: Path, fill: Callable[[Path], None], recipe: object = None, source: Path | None = None) -> None:
    """A start at `final`, made by `fill(path)` into making(final), with `recipe`
    (write_recipe) where it has one, and the digest of the flash of `source`,
    the start it is made from (SOURCE_FILE), where it is made from one; then
    put in place: one that fails, or is stopped, leaves the one at `final` as
    it was."""
    made = making(final)
    shutil.rmtree(made, ignore_errors=True)
    try:
        fill(made)
        if recipe is not None:
            write_recipe(made, recipe)
        if source is not None:
            (made / SOURCE_FILE).write_text(flash_digest(source) or "", encoding="utf-8")
    except BaseException:
        shutil.rmtree(made, ignore_errors=True)
        raise
    put_in_place(final)


def acquire(handle: IO[str], mode: int, wait: float | None, what: str) -> bool:
    """The flock `mode` on `handle`, looked for every POLL seconds, saying
    `what` it waits for at the first and every REPORT_EVERY after; False where
    `wait` seconds (never, for None) pass first - at once, for 0, saying nothing."""
    began = told = time.monotonic()
    said_so = False
    while True:
        try:
            fcntl.flock(handle, mode | fcntl.LOCK_NB)
            return True
        except BlockingIOError:
            pass
        now = time.monotonic()
        if wait is not None and now - began >= wait:
            return False
        if not said_so or now - told >= REPORT_EVERY:
            say(what)
            said_so, told = True, now
        time.sleep(POLL)


class Busy(SystemExit):
    """BUSY: the lock on a device's starts is held by another run past MAKE_WAIT."""


@contextlib.contextmanager
def exclusive(saved: Path, whose: str, what: str = "") -> Iterator[None]:
    """The lock on `whose`'s starts in `saved` held exclusive, for a making: waits
    up to MAKE_WAIT for the runs using them (Busy, saying so, after), puts right
    what a making of them killed left (recover) and, where the process held it
    shared (ensure), gives it back so after (bounded: MAKING_SLOW) - at once or
    not at all where the making raised, so the wait never hides why. One this
    process holds exclusive already is not taken again, so a maker inside
    ensure's, or a prep that makes several starts, takes it once. `what` names
    the starts, for the refusal."""
    saved.mkdir(parents=True, exist_ok=True)
    path = saved / LOCK_FILE.format(whose=whose)
    if path in LOCKED:
        yield
        return
    handle = HELD.get(path)
    shared = handle is not None
    if handle is None:
        handle = open(path, "a+", encoding="utf-8")
    else:
        fcntl.flock(handle, fcntl.LOCK_UN)   # converting one to the other may let go first
    if not acquire(handle, fcntl.LOCK_EX, MAKE_WAIT, "waiting for the runs using the saved starts to end"):
        if not shared:
            handle.close()
        raise Busy(BUSY.format(what=f"({what}) " if what else "", lock=path))
    LOCKED.add(path)
    try:
        recover(saved, whose)
        yield
    except BaseException:
        LOCKED.discard(path)
        if not (shared and acquire(handle, fcntl.LOCK_SH, 0, "")):
            HELD.pop(path, None)
            handle.close()
        raise
    LOCKED.discard(path)
    if not shared:
        handle.close()
    elif not acquire(handle, fcntl.LOCK_SH, MAKER_WAIT, "waiting for the saved starts to be free"):
        raise SystemExit(MAKING_SLOW.format(lock=path))


@contextlib.contextmanager
def admitted(family: str, numbers, chip: str) -> Iterator[None]:
    """A slot for a maker (emulator_cap.admitted's arguments) that gives up
    after ADMIT_WAIT seconds with ADMIT_SLOW, not for ever: a maker holds the
    lock on the starts (exclusive) while it waits for room, and the runs that
    need them wait for it."""
    stopping = threading.Event()
    timer = threading.Timer(ADMIT_WAIT, stopping.set)
    timer.daemon = True
    timer.start()
    try:
        with emulator_cap.admitted(family, numbers, chip, stopping) as got:
            if got is None:
                raise SystemExit(ADMIT_SLOW.format(wait=ADMIT_WAIT))
            timer.cancel()
            yield
    finally:
        timer.cancel()


def add_options(parser: argparse.ArgumentParser, *commands: str) -> None:
    """What every fault suite's `batch` and `starts` take of the saved starts,
    of those of `commands` the parser has: --no-prep (a batch refuses a start not
    ready, naming the command that makes it, instead of making it) and, of
    `starts`, --again (every start made anew) and --check (only what is not
    ready said, by refusing, with no wait for a run making them). A parser of
    several commands is given check_options after it parses."""
    if "batch" in commands:
        parser.add_argument("--no-prep", dest="prep", action="store_false",
                            help="batch: refuse where a saved start the scenarios begin from is not ready, instead "
                                 "of making it")
    if "starts" in commands:
        parser.add_argument("--again", action="store_true", help="starts: every start made anew, though ready")
        parser.add_argument("--check", action="store_true",
                            help="starts: only say what is not ready: exit 1 where any is")


def check_options(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """An option of add_options given to a command it is not for is an error
    (parser.error), not ignored."""
    if args.command != "batch" and not args.prep:
        parser.error("--no-prep is for batch")
    for option in ("again", "check"):
        if args.command != "starts" and getattr(args, option):
            parser.error(f"--{option} is for starts")


@dataclasses.dataclass(frozen=True)
class Needs:
    """What a family's fault suite says of its saved starts, for every family
    alike (ensure, starts). A start is named as the suite names it
    (`suite-tasmota`, `openbeken`); `name` gives the folder it is kept in."""
    saved: Path
    # Whose starts they are, for the lock (a function: the Beken suite knows only once it reads a flash).
    whose: Callable[[], str]
    # The starts a list of scenarios begins from - and every one they are made from - each with its maker.
    needed: Callable[[list[dict]], Mapping[str, str]]
    # A start's folder in `saved` (a function, as `whose` is).
    name: Callable[[str], str]
    # Each maker, given the starts it is to make; run in this order (one makes what another copies).
    makers: Mapping[str, Callable[[set[str]], None]]
    # The command that runs a maker for the device.
    command: Callable[[str], str]
    # Of the starts given, those not made as this checkout makes them, each with why.
    problems: Callable[[set[str]], Mapping[str, str]]
    # Why a start, made by its maker, cannot be made on this computer, if so.
    cannot: Callable[[str, str], str | None] = lambda start, maker: None
    # Which start each is made from: one is made again where that is not ready, or was made again since.
    sources: Mapping[str, str] = dataclasses.field(default_factory=dict)
    # Why no start can be ready yet, before the folders they are kept in can be told: None where
    # they can. Nothing is fetched to find out (a refusal that fetched would be no quick one).
    absent: Callable[[], str | None] = lambda: None


def said(left: Mapping[str, str], shown: Callable[[str], str] = str) -> str:
    return ", ".join(f"{shown(start)} ({why})" for start, why in left.items())


def unready(needs: Needs, wanted: Mapping[str, str], again: bool = False) -> dict[str, str]:
    """Each start of `wanted` that is not ready, with why: its flash missing,
    named by needs.problems (looked at now, as a making changes what it says),
    made from a start that is not ready, or that was made again since (both made
    again with it); with `again`, every one."""
    if again:
        return dict.fromkeys(wanted, MADE_AGAIN)

    def folder(start: str) -> Path:
        return needs.saved / needs.name(start)
    wrong = needs.problems(set(wanted))
    found = {}
    for start in wanted:
        if not (folder(start) / "flash.bin").is_file():
            found[start] = UNMADE
        elif start in wrong:
            found[start] = wrong[start]
    sources = {start: source for start, source in needs.sources.items() if start in wanted}
    for start, source in sources.items():
        if start not in found and not made_from(folder(start), folder(source)):
            found[start] = SOURCE_MOVED.format(source=needs.name(source))
    while moved := {start: source for start, source in sources.items() if source in found and start not in found}:
        found.update({start: SOURCE_UNREADY.format(source=needs.name(source)) for start, source in moved.items()})
    return {start: found[start] for start in wanted if start in found}


def refuse(needs: Needs, wanted: Mapping[str, str], left: Mapping[str, str], build: bool,
           shown: Callable[[str], str]) -> None:
    """Where a start of `left` (those not ready, with why) is not to be made
    here, SystemExit saying so at once: with no `build`, naming each, why and
    the command that makes it; else the first that cannot be made on this
    computer (Needs.cannot), why, and the command to run where it can."""
    if left and not build:
        raise SystemExit(REFUSED.format(what=said(left, shown),
                                        commands="; ".join(sorted({needs.command(wanted[start]) for start in left}))))
    for start in left:
        if why := needs.cannot(start, wanted[start]):
            raise SystemExit(CANNOT.format(start=shown(start), why=why, command=needs.command(wanted[start])))


def ensure(needs: Needs, todo: list[dict], build: bool = True, again: bool = False, wait: float | None = None) -> None:
    """Every saved start the scenarios of `todo` begin from ready, made before
    anything runs from it (unready says when one is not). Where none is
    unready this is one look at needs.problems and a stat each. Else, with
    `build`, the makers of those unready run, in the order of needs.makers
    (one makes what another copies), each given the starts it is to make, under
    an exclusive lock of the device's starts, and a start still unready after
    is an error; a start that cannot be made here refuses at once; with no
    `build`, the batch is refused, naming each start, why, and the command that
    makes it. `again` takes every start for unready.

    The lock is then held shared for as long as this process runs, so a batch
    never has a start rewritten under it. A maker waits for the batches to end
    (MAKE_WAIT), then looks again once the lock is free (MAKER_WAIT): another
    batch of the device may have been making what this one needs, and what is
    still not ready is tried for once more, refusing (Busy) where the lock is
    held past MAKE_WAIT again. A batch waits for a maker (`wait`,
    MAKER_WAIT by default; 0 not at all), then refuses - but not where what is
    unready would be refused anyway, which is said at once. The makers take
    the slot of their emulator for the time they run only (admitted), not for
    the process's life (emulator_cap.hold): the batch's workers take slots for
    the same instances after, and one held would count twice."""
    wanted = needs.needed(todo)
    if not wanted:
        return
    for start, maker in wanted.items():
        if maker not in needs.makers:
            raise SystemExit(NO_MAKER.format(start=start, maker=maker, makers=", ".join(needs.makers)))
    if why := needs.absent():
        refuse(needs, wanted, dict.fromkeys(wanted, why), build, str)
    whose = needs.whose()
    needs.saved.mkdir(parents=True, exist_ok=True)
    path = needs.saved / LOCK_FILE.format(whose=whose)
    if path not in HELD:
        HELD[path] = open(path, "a+", encoding="utf-8")
    handle = HELD[path]
    # Shared: a maker holds it exclusive while its starts are not whole yet (each is put in place whole,
    # so a look meanwhile sees each start ready or not).
    if not acquire(handle, fcntl.LOCK_SH, 0, ""):
        refuse(needs, wanted, unready(needs, wanted, again), build, needs.name)
        if not acquire(handle, fcntl.LOCK_SH, MAKER_WAIT if wait is None else wait,
                       f"another run is making the saved starts of {whose}; waiting"):
            raise SystemExit(MAKING_SLOW.format(lock=path))
    left = unready(needs, wanted, again)
    if not left:
        return
    refuse(needs, wanted, left, build, needs.name)
    # Twice: letting go of the shared lock to take it exclusive, another run's maker may take it first and
    # hold it past MAKE_WAIT (Busy); once it lets go, what it did not make is tried for again.
    for last in (False, True):
        try:
            with exclusive(needs.saved, whose, said(left, needs.name)):
                left = unready(needs, wanted, again)   # another may have made them while this one waited
                for maker, make in needs.makers.items():
                    mine = {start: why for start, why in left.items() if wanted[start] == maker}
                    if not mine:
                        continue
                    say(f"making {maker}'s saved starts: {said(mine, needs.name)}")
                    make(set(mine))
                    still = {start: why for start, why in unready(needs, wanted).items() if start in mine}
                    if still:
                        raise SystemExit(NOT_MADE.format(maker=maker, what=said(still, needs.name)))
            return
        except Busy:
            if not acquire(handle, fcntl.LOCK_SH, MAKER_WAIT,
                           f"another run is making the saved starts of {whose}; waiting"):
                raise SystemExit(MAKING_SLOW.format(lock=path)) from None
            if not again:
                left = unready(needs, wanted)
                if not left:
                    return
            if last:
                raise


def starts(needs: Needs, scenarios: list[dict], ids_file: str | None, again: bool, check: bool) -> None:
    """The saved starts the scenarios of `ids_file` (every one of `scenarios`
    without) begin from, made where not ready; `check`: only said, by refusing
    where one is, and with no wait for a run making them."""
    every = {sc["id"]: sc for sc in scenarios}
    ids = [i for i in scenario_times.read_ids(ids_file) if i in every] if ids_file else list(every)
    ensure(needs, [every[i] for i in ids], build=not check, again=again, wait=0 if check else None)
    if check:
        print("saved starts ready")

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

A start saved under the name before (no `@`) is never read: that name is the
one two devices could share, so what it holds may be another device's. The
device's own name is not there, so the start is made again (ensure).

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
import io
import json
import os
import pathlib
import re
import shutil
import subprocess
import sys
import tarfile
import threading
import time
from collections.abc import Callable, Iterable, Iterator, Mapping
from pathlib import Path
from typing import IO

from tools.autoflash import kinds, records
from tools.repo import cpu_load, emulator_cap, scenario_times

SEPARATOR = "@"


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
# Written in a made start once it is whole: names the files to go in with it (put_in_place).
SEALED = ".sealed"
# Written beside a device's starts once every start of a group put in place together (read; one, for a
# making) is sealed, naming them: what tells recover a swap was under way. Written beside it first, then
# renamed onto it, so that the group is sealed whole or not at all.
GROUP_SEALED = ".making-{whose}.sealed"
# Where, in a start copied from another tree (read), the files kept beside it (Needs.kept) wait to go in
# with it: under its seal, or removed with it.
KEPT_IN = ".kept"
# How long a maker waits for room for its emulator (seconds) while it holds the
# lock: the others' makers and batches wait for it meanwhile.
ADMIT_WAIT = 1800.0

UNMADE = "not made"
MADE_AGAIN = "made again, as asked"
SOURCE_UNREADY = "made from {source}, which is made again"
SOURCE_MOVED = "made from {source} as it was before that was made again"
MID_SWAP = "left part way through being put in place, which the next making here finishes"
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
# Held by each chain of a prep (make_chains) as it puts its start in place: the group's file is one a
# device (GROUP_SEALED), so two at once would seal over, and remove, each other's.
PUTTING = threading.Lock()


def say(line: str) -> None:
    """What a making, or a wait for one, says as it goes."""
    print(line, flush=True)


# Where a start's folder, or a file kept beside it, is looked at while a copy
# of it from another tree is checked (read): the copy's place, beside its own.
LOOKED_AT: dict[Path, Path] = {}


def at(path: Path) -> Path:
    """Where the start's folder or kept file `path` is looked at: the copy's
    place while a copy read from another tree is checked (read), so that it
    is checked as one made here before it takes the place of what is there;
    else `path` itself. Each suite's Needs.problems looks through it."""
    return LOOKED_AT.get(path, path)


@contextlib.contextmanager
def looking_at(places: Mapping[Path, Path]) -> Iterator[None]:
    """at() giving each of `places` (a start's folder or kept file, and
    where its copy is) for as long as the block runs."""
    LOOKED_AT.update(places)
    try:
        yield
    finally:
        for path in places:
            LOOKED_AT.pop(path, None)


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


def put_in_place(final: Path, kept: Mapping[Path, Path] | None = None) -> None:
    """The start made at making(final) in place of `final`, which goes only
    now that the new one is whole, with each of `kept` (a file in the new one,
    and the place beside it that it goes to: read). The new one is sealed
    first, naming those, so that a swap stopped half way is finished, not lost
    (recover), and one whose second step fails puts the old one back. One at a
    time in this process (PUTTING)."""
    with PUTTING:
        seal(final, kept)
        seal_group([final])
        swap(final)
        group_file(final.parent, whose_of(final)).unlink()


def seal(final: Path, kept: Mapping[Path, Path] | None = None) -> None:
    """The start made at making(final) sealed, naming each of `kept` (put_in_place): taken by recover
    only once its group is (seal_group)."""
    made = making(final)
    moves = [[path.relative_to(made).as_posix(), str(place)] for path, place in (kept or {}).items()]
    (made / SEALED).write_text(json.dumps(moves), encoding="utf-8")


def whose_of(final: Path) -> str:
    """The device whose start is at `final` (name)."""
    return final.name.rpartition(SEPARATOR)[2]


def group_file(saved: Path, whose: str) -> Path:
    return saved / GROUP_SEALED.format(whose=whose)


def seal_group(finals: list[Path]) -> None:
    """The starts made at making() of each of `finals`, one device's, every one sealed (seal), sealed as a
    group (GROUP_SEALED): the file written beside it and renamed onto it, so that a group stopped as it is
    sealed is never part put in place (recover)."""
    path = group_file(finals[0].parent, whose_of(finals[0]))
    part = path.with_name(path.name + ".part")
    part.write_text(json.dumps([final.name for final in finals]), encoding="utf-8")
    os.replace(part, path)


def committed(final: Path) -> bool:
    """Whether the start made at making(final) is sealed, and its group too (seal_group): to be put in
    place, by recover where it was stopped."""
    try:
        names = json.loads(group_file(final.parent, whose_of(final)).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return isinstance(names, list) and final.name in names and sealed(making(final)) is not None


def sealed(made: Path) -> list | None:
    """The moves the seal of the start made at `made` names; None where it
    has no seal it can read whole: it was never sealed, so nothing of it was
    moved yet."""
    try:
        moves = json.loads((made / SEALED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return moves if isinstance(moves, list) else None


def swap(final: Path) -> None:
    """The sealed start at making(final) put in place of `final`: the files
    its seal names first, then the folder; each step that was done already
    (recover) passed over."""
    made, old = making(final), old_of(final)
    for path, place in sealed(made) or []:
        if (made / path).exists():
            Path(place).parent.mkdir(parents=True, exist_ok=True)
            os.replace(made / path, place)
    shutil.rmtree(made / KEPT_IN, ignore_errors=True)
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
    right, under the exclusive lock on them: a start sealed, its group too
    (committed), and not yet in place is put in place, with the files its seal
    names; any other is removed, with those in it - one sealed in a group
    that was not, whole, so that a group is put in place whole or not at all -
    and a start moved aside for the swap and not replaced is moved back (else
    it is removed). Another device's are left alone: its own
    maker, under its own lock, may be making them now."""
    for made in sorted(saved.glob(f"*{SEPARATOR}{whose}{MAKING}")):
        if committed(final_of(made)):
            swap(final_of(made))
        else:
            shutil.rmtree(made, ignore_errors=True)
    for old in sorted(saved.glob(f"*{SEPARATOR}{whose}{OLD}")):
        final = old.with_name(old.name.removesuffix(OLD))
        if final.exists():
            shutil.rmtree(old, ignore_errors=True)
        else:
            os.replace(old, final)
    group = group_file(saved, whose)
    group.unlink(missing_ok=True)
    group.with_name(group.name + ".part").unlink(missing_ok=True)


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


# -- making a prep's chains side by side -----------------------------------------
# How often the wait for a prep's chains looks again (seconds): a chain ending
# wakes it at once.
CHAIN_POLL = 5.0
AFTER_FAILED = "not run: it is made after {chain}, which failed"
NOT_STARTED = "not run: the prep was stopped first"
CHAINS_FAILED = "{failed} of {count} prep chains did not make their starts: {each}"


@dataclasses.dataclass(frozen=True)
class Chain:
    """One chain of a prep: what `run(n)` makes on emulator instance n, from
    a fresh device or a start saved already, made once each chain of `after`
    (their names) has made its own; `name` says which start it makes, in
    what prep says and in a failure."""
    name: str
    run: Callable[[int], None]
    after: tuple[str, ...] = ()


def at_once(setting: str, chip: str, most: int) -> int:
    """How many emulators a prep runs its chains on at once: as many as the
    suite's batch would (`setting`, its workers' count, where it is set),
    else as many as the computer's cores hold (cpu_load), at most `most`
    (its chains) and at least one. The computer's limit, which counts every
    suite's emulators, still holds each back until it has room
    (emulator_cap, through the chain's slot). SystemExit where the setting
    is no whole number of one or more."""
    given = os.environ.get(setting, "").strip()
    if given and (not given.isdigit() or int(given) < 1):
        raise SystemExit(f"{setting}={given!r}: a whole number of emulators, 1 or more, is wanted")
    return max(1, min(most, int(given) if given else cpu_load.emulators_at_once(chip, most)))


def make_chains(chains: list[Chain], numbers: list[int] | range, crew) -> None:
    """Each of `chains` run on an instance of `numbers` (claimed already), as
    many at once as there are numbers, in the order given as instances free:
    a chain once every chain it is made after has made its start, and not at
    all where one of those failed. A chain that fails (raises) is said at
    once, and the others carry on; once every one has ended, SystemExit names
    each that failed, and why. None starts once `crew` (the prep's or the
    batch's workers) is told to stop. Each chain's own waits are bounded (its
    runs', its emulator's, its wait for room: admitted), and this one waits
    only for them. ValueError where there are chains and no instances to
    run them on: none would ever begin."""
    names = [chain.name for chain in chains]
    if chains and not list(numbers):
        raise ValueError(f"prep chains and no emulator instance to run them on: {names}")
    if len(set(names)) != len(names):
        raise ValueError(f"two prep chains of one name: {names}")
    free, made, failed = list(numbers), set(), {}
    pending, running = list(chains), set()
    changed = threading.Condition()

    def one(chain: Chain, n: int) -> None:
        why = None
        try:
            chain.run(n)
        except BaseException as exc:  # noqa: BLE001 - one chain's failure is said and kept, not the others'
            why = str(exc) or repr(exc)
        with changed:
            running.discard(chain.name)
            if why is None:
                made.add(chain.name)
            else:
                failed[chain.name] = why
                say(f"prep: {chain.name} failed: {why}")
            free.append(n)
            changed.notify_all()
    threads = []
    with changed:
        while pending or running:
            for chain in list(pending):
                after = next((name for name in chain.after if name in failed), None)
                if after is not None or not crew.going():
                    pending.remove(chain)
                    failed[chain.name] = AFTER_FAILED.format(chain=after) if after else NOT_STARTED
                    say(f"prep: {chain.name} {failed[chain.name]}")
            ready = [chain for chain in pending if all(name in made or name not in names for name in chain.after)]
            if pending and not ready and not running:
                raise ValueError(f"prep chains each made after another, in a ring: {[c.name for c in pending]}")
            while ready and free:
                chain, n = ready.pop(0), free.pop(0)
                pending.remove(chain)
                running.add(chain.name)
                say(f"prep: {chain.name}, on instance {n}")
                thread = threading.Thread(target=one, args=(chain, n), name=f"prep-{n}", daemon=True)
                threads.append(thread)
                thread.start()
            if pending or running:
                changed.wait(CHAIN_POLL)
    for thread in threads:
        thread.join()
    if failed:
        raise SystemExit(CHAINS_FAILED.format(failed=len(failed), count=len(chains),
                                              each="; ".join(f"{name}: {why}" for name, why in failed.items())))


def add_options(parser: argparse.ArgumentParser, *commands: str) -> None:
    """What every fault suite's `batch` and `starts` take of the saved starts,
    of those of `commands` the parser has: --no-prep (a batch refuses a start not
    ready, naming the command that makes it, instead of making it) and, of
    `starts`, --again (every start made anew) and --check (only what is not
    ready said, by refusing, with no wait for a run making them). Every
    suite's main gives its parser check_options after it parses."""
    if "batch" in commands:
        parser.add_argument("--no-prep", dest="prep", action="store_false",
                            help="batch: refuse where a saved start the scenarios begin from is not ready, instead "
                                 "of making it")
    if "starts" in commands:
        parser.add_argument("--again", action="store_true", help="starts: every start made anew, though ready")
        parser.add_argument("--check", action="store_true",
                            help="starts: only say what is not ready: exit 1 where any is")
        parser.add_argument("--only", action="append", default=[], metavar="START",
                            help="starts: only this start, and those it is made from, of those the scenarios need "
                                 "(again for more)")
        parser.add_argument("--groups", action="store_true",
                            help="starts: say the starts the scenarios need, those made together on one line, "
                                 "and make none")
        parser.add_argument("--pack", metavar="FILE",
                            help="starts: write the starts (--only's) that are ready, and what is kept beside "
                                 "each, to FILE (a tar), for --unpack in another tree of the same commit")
        parser.add_argument("--unpack", metavar="FILE",
                            help="starts: put in place the starts --pack wrote to FILE, in a tree of the commit "
                                 "it was packed at, each only where it is ready here: exit 1 naming any that is not")


# The options of `starts` that ask for something other than its making (given).
STARTS_ONLY = ("again", "check", "only", "groups", "pack", "unpack")
# Those of them that each ask for one thing alone: two given together is an error, not the first done.
STARTS_ONE_OF = ("check", "groups", "pack", "unpack")
# Those that make nothing, so that --again with one of them would do nothing.
MAKE_NONE = ("groups", "pack", "unpack")


def check_options(parser: argparse.ArgumentParser, args: argparse.Namespace) -> None:
    """An option of add_options given to a command it is not for is an error
    (parser.error), not ignored; so are two of STARTS_ONE_OF together, and
    --again with one of MAKE_NONE. Every suite's main calls it after it
    parses: a parser of one command (no args.command) has only that
    command's options."""
    command = getattr(args, "command", None)
    if command not in (None, "batch") and not getattr(args, "prep", True):
        parser.error("--no-prep is for batch")
    for option in STARTS_ONLY:
        if command not in (None, "starts") and getattr(args, option, None):
            parser.error(f"--{option} is for starts")
    if len(both := [f"--{option}" for option in STARTS_ONE_OF if getattr(args, option, None)]) > 1:
        parser.error(f"{' and '.join(both)} each ask for one thing: give one")
    idle = [f"--{option}" for option in MAKE_NONE if getattr(args, option, None)]
    if getattr(args, "again", False) and idle:
        parser.error(f"--again is for a making, and {idle[0]} makes nothing: give one")


def given(args: argparse.Namespace) -> dict:
    """What `starts` is given of add_options' options besides --again and --check."""
    return {"only": args.only, "groups": args.groups, "pack": args.pack, "unpack": args.unpack}


def claims_none(args: argparse.Namespace) -> bool:
    """Whether `starts` is asked for something that runs no emulator: --check,
    --groups, --pack or --unpack."""
    return bool(args.check or args.groups or args.pack or args.unpack)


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
    # Of the starts given, those not made as this checkout makes them, each with why: each start's folder and
    # kept files looked at where at() says, so that a copy from another tree is checked where it is (read).
    problems: Callable[[set[str]], Mapping[str, str]]
    # Why a start, made by its maker, cannot be made on this computer, if so.
    cannot: Callable[[str, str], str | None] = lambda start, maker: None
    # Which start each is made from: one is made again where that is not ready, or was made again since.
    sources: Mapping[str, str] = dataclasses.field(default_factory=dict)
    # Why no start can be ready yet, before the folders they are kept in can be told: None where
    # they can. Nothing is fetched to find out (a refusal that fetched would be no quick one).
    absent: Callable[[], str | None] = lambda: None
    # The starts one run of a maker makes together, besides those `sources` ties (made_apart).
    together: Callable[[], Iterable[set[str]]] = lambda: ()
    # The files kept beside a start that it is not ready without (the ESP8266's route journals), in the
    # folder `saved` is in: they go where it goes (pack).
    kept: Callable[[str], list[Path]] = lambda start: []


def said(left: Mapping[str, str], shown: Callable[[str], str] = str) -> str:
    return ", ".join(f"{shown(start)} ({why})" for start, why in left.items())


def unready(needs: Needs, wanted: Mapping[str, str], again: bool = False) -> dict[str, str]:
    """Each start of `wanted` that is not ready, with why: left part way
    through being put in place (MID_SWAP: sealed, its group too, and not yet
    swapped, which a making's lock puts right first: recover), its flash missing, named by
    needs.problems (looked at now, as a making changes what it says), made
    from a start that is not ready, or that was made again since (both made
    again with it); with `again`, every one. Each is looked at where at()
    says: a copy being checked (read) where it is."""
    if again:
        return dict.fromkeys(wanted, MADE_AGAIN)

    def folder(start: str) -> Path:
        return at(needs.saved / needs.name(start))
    wrong = needs.problems(set(wanted))
    found = {}
    for start in wanted:
        if committed(needs.saved / needs.name(start)):
            found[start] = MID_SWAP
        elif not (folder(start) / "flash.bin").is_file():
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
        if left[start] != MID_SWAP and (why := needs.cannot(start, wanted[start])):
            raise SystemExit(CANNOT.format(start=shown(start), why=why, command=needs.command(wanted[start])))


def chosen(needs: Needs, wanted: Mapping[str, str], only: Iterable[str]) -> dict[str, str]:
    """Of `wanted` (the starts a list needs, each with its maker), those of
    `only` and every one they are made from (Needs.sources); every one where
    `only` is empty. SystemExit names one of `only` that none needs."""
    only = set(only)
    if not only:
        return dict(wanted)
    if unknown := sorted(only - set(wanted)):
        raise SystemExit(f"no scenario begins from {', '.join(unknown)}: the starts are {', '.join(wanted)}")
    while more := {needs.sources[start] for start in only if start in needs.sources} - only:
        only |= more
    return {start: maker for start, maker in wanted.items() if start in only}


def made_apart(needs: Needs, wanted: Mapping[str, str]) -> list[list[str]]:
    """The starts of `wanted` in groups that are made apart: one made from
    another (Needs.sources), or made with it by one run (Needs.together), in
    the same, each group in the order of `wanted`, the groups in the order of
    their first."""
    group = {start: {start} for start in wanted}
    ties = [{start, source} for start, source in needs.sources.items()] + [set(made) for made in needs.together()]
    for tie in ties:
        tie &= set(wanted)
        joined = set().union(*(group[start] for start in tie)) if tie else set()
        for start in joined:
            group[start] = joined
    found: list[list[str]] = []
    for start in wanted:
        if not any(start in each for each in found):
            found.append([each for each in wanted if each in group[start]])
    return found


def ensure(needs: Needs, todo: list[dict], build: bool = True, again: bool = False, wait: float | None = None,
           only: Iterable[str] = ()) -> None:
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
    the same instances after, and one held would count twice. `only`: of
    those, these starts alone (chosen)."""
    wanted = chosen(needs, needs.needed(todo), only)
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


def starts(needs: Needs, scenarios: list[dict], ids_file: str | None, again: bool, check: bool,
           only: Iterable[str] = (), groups: bool = False, pack: str | None = None, unpack: str | None = None) -> None:
    """The saved starts the scenarios of `ids_file` (every one of `scenarios`
    without) begin from, made where not ready, of `only` alone where it names
    some (chosen); `check`: only said, by refusing where one is, and with no
    wait for a run making them. Or: `groups`, those starts said in the
    groups they are made apart in (made_apart), one a line; `pack`, those
    that are ready written to that file, each group whole or not at all
    (write); `unpack`, those of them that file holds put in place, each
    group whole or not at all (read), SystemExit naming each group not taken,
    and why (NOT_TAKEN): its starts here are left as they were."""
    every = {sc["id"]: sc for sc in scenarios}
    ids = [i for i in scenario_times.read_ids(ids_file) if i in every] if ids_file else list(every)
    wanted = chosen(needs, needs.needed([every[i] for i in ids]), only)
    if groups:
        for group in made_apart(needs, wanted):
            print(f"group: {' '.join(group)}")
    elif pack:
        with open(pack, "wb") as out:
            sent = write(needs, wanted, out)
        print(f"packed {len(sent)} saved starts: {', '.join(map(needs.name, sent)) or 'none'}")
    elif unpack:
        with open(unpack, "rb") as source:
            got, refused = read(needs, wanted, source)
        print(f"put in place {len(got)} saved starts: {', '.join(map(needs.name, got)) or 'none'}")
        if refused:
            raise SystemExit(NOT_TAKEN.format(what="; ".join(f"{' '.join(map(needs.name, group))} ({why})"
                                                             for group, why in refused.items())))
    else:
        ensure(needs, [every[i] for i in ids], build=not check, again=again, wait=0 if check else None, only=only)
        if check:
            print("saved starts ready")


# -- a tree's starts sent to another ---------------------------------------------
# Of a start's tar (write): the commit it was packed at, first; each start's folder; and the files kept beside
# it, by where they are from the folder its saved starts' folder is in.
COMMIT_PART, SAVED_PART, KEPT_PART = "commit", "saved", "kept"
NOT_SENT = "not sent, as each group of starts goes whole and these are not ready here: {what}"
NOT_WHOLE = "its group is not ready whole"
UNSAFE = "{name}: not a start's file this tree takes ({why}); nothing of it was put in place"
OTHER_COMMIT = ("the starts were packed in a tree at {packed}, and this one is at {here}: a start is taken only by "
                "a tree of the commit it was packed at, whose suite makes it the same; nothing was put in place")
NO_COMMIT = "this tree's commit could not be told (git rev-parse HEAD in {root}): {why}"
KEPT_OUTSIDE = ("{path} is kept beside a saved start, but is not under {base}: starts are packed and put in place "
                "only with what is kept there. Leave the suite's results folder where it is by default, or set it "
                "under {base}")
NOT_TAKEN = "not put in place, each group whole or not at all (its starts here were left as they were): {what}"
STALE = "taking them would leave {start} here, made from one of them, not ready"
ROOT = Path(__file__).resolve().parents[2]


def commit() -> str:
    """The commit this tree is at; SystemExit where git cannot tell it."""
    done = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=False)
    if done.returncode or not done.stdout.strip():
        raise SystemExit(NO_COMMIT.format(root=ROOT, why=done.stderr.strip() or f"exit {done.returncode}"))
    return done.stdout.strip()


def kept_name(path: Path, base: Path) -> str:
    """Where a file kept beside a start is in its tar: its path from `base`;
    SystemExit (KEPT_OUTSIDE) where it is not under it, as a suite's results
    folder set elsewhere would put it."""
    try:
        return path.relative_to(base).as_posix()
    except ValueError:
        raise SystemExit(KEPT_OUTSIDE.format(path=path, base=base)) from None


@contextlib.contextmanager
def reading(needs: Needs) -> Iterator[None]:
    """The lock on the device's starts held shared, as a batch holds it, so
    no making rewrites them while they are read: waits MAKER_WAIT for a
    making, then refuses (MAKING_SLOW)."""
    needs.saved.mkdir(parents=True, exist_ok=True)
    path = needs.saved / LOCK_FILE.format(whose=needs.whose())
    with open(path, "a+", encoding="utf-8") as handle:
        if not acquire(handle, fcntl.LOCK_SH, MAKER_WAIT, "another run is making the saved starts; waiting"):
            raise SystemExit(MAKING_SLOW.format(lock=path))
        yield


def write(needs: Needs, wanted: Mapping[str, str], out: IO[bytes]) -> list[str]:
    """The starts of `wanted` of each group made apart (made_apart) whose
    every start is ready (unready), each its folder and the files kept
    beside it (Needs.kept), written to `out` as a tar for read() in another
    tree of the same commit, which it holds first (COMMIT_PART); the others
    are said (NOT_SENT, on stderr) and left out, a group whole: a source
    whose start made from it failed is not sent alone. Under the lock held
    shared. Which were written."""
    base = needs.saved.parent
    kept = {start: [(path, kept_name(path, base)) for path in needs.kept(start)] for start in wanted}
    made_at = commit().encode()
    with reading(needs):
        left = unready(needs, wanted)
        for group in made_apart(needs, wanted):
            if any(start in left for start in group):
                left.update({start: NOT_WHOLE for start in group if start not in left})
        if left:
            print(NOT_SENT.format(what=said(left, needs.name)), file=sys.stderr, flush=True)
        sent = [start for start in wanted if start not in left]
        with tarfile.open(fileobj=out, mode="w|") as tar:
            info = tarfile.TarInfo(COMMIT_PART)
            info.size, info.mode = len(made_at), 0o644
            tar.addfile(info, io.BytesIO(made_at))
            for start in sent:
                tar.add(needs.saved / needs.name(start), arcname=f"{SAVED_PART}/{needs.name(start)}")
                for path, name in kept[start]:
                    tar.add(path, arcname=f"{KEPT_PART}/{name}")
    return sent


def tied(needs: Needs, wanted: Mapping[str, str]) -> dict[str, None]:
    """`wanted` and every start tied to another (Needs.sources, Needs.together): what
    the groups a copy is taken by are made of, those of the starts here not asked
    for too (read)."""
    together = [start for made in needs.together() for start in sorted(made)]
    return dict.fromkeys([*wanted, *needs.sources, *needs.sources.values(), *together])


def group_problem(needs: Needs, group: list[str], copies: list[str], places: Mapping[Path, Path]) -> str | None:
    """Why the copies of `copies`, unpacked at `places` (looking_at's), are
    not to be taken, with what `group`'s other starts here would be after:
    one of them not ready here, or a start of the group here that is ready
    now and would not be (STALE); None where they are to be."""
    before = unready(needs, dict.fromkeys(group))
    with looking_at(places):
        after = unready(needs, dict.fromkeys(group))
    for start in copies:
        if start in after:
            return f"{needs.name(start)}: {after[start]}"
    for start in group:
        if start in after and start not in before:
            return STALE.format(start=needs.name(start))
    return None


def read(needs: Needs, wanted: Mapping[str, str],
         source: IO[bytes]) -> tuple[list[str], dict[tuple[str, ...], str]]:
    """The starts write() wrote, read from `source` in a tree of the commit
    they were packed at (else OTHER_COMMIT), each unpacked beside its place
    (making(final)) with the files kept beside it (in it, under KEPT_IN),
    every file and folder with its time in the tar, as a start made here
    has its device's (its runs are ordered by them: runs.run_directories),
    then taken a group at a time (made_apart, of the starts here tied to
    them too: tied), whole or not at all: a group's copies only where each
    is ready here, checked there as one made here would be (unready, looking
    at the copies: at), and taking them leaves each start of the group here
    that is ready, ready (else STALE). Those taken are sealed, every one, then
    as one group (seal_group), then put in place, their kept files with them
    (put_in_place); the others are removed,
    with their kept files, and the group's starts here, and what is kept
    beside them, left as they were. So a copy cut off part way, or one this
    tree would not take for ready, is never taken for a start, nor is a
    start here left unready by another's copy; one stopped part way is put
    right by the next making's recover. Only the starts of `wanted` (by
    their folders' names) and the files Needs.kept names of them are taken,
    each a plain file or folder within its place: anything else refuses
    (UNSAFE) and nothing is put in place. Under the lock held exclusive (a
    batch reading them waits for it, as for a making). Which were put in
    place, and each group not taken, with why."""
    base = needs.saved.parent
    folders = {needs.name(start): start for start in wanted}
    kept = {kept_name(path, base): (start, path) for start in wanted for path in needs.kept(start)}
    here = commit()
    unpacked: list[str] = []
    files: dict[str, dict[Path, Path]] = {}   # each start's kept files: where each goes, and where it waits
    folder_times: list[tuple[Path, float]] = []   # each folder unpacked, with its time in the tar

    def copy_of(folder: str) -> Path:
        """Where the copy of the start kept in `folder` is unpacked: emptied first."""
        made = making(needs.saved / folder)
        if folder not in unpacked:
            shutil.rmtree(made, ignore_errors=True)
            unpacked.append(folder)
        return made
    with exclusive(needs.saved, needs.whose(), "received from another tree"):
        try:
            with tarfile.open(fileobj=source, mode="r|") as tar:
                packed_at = None
                for member in tar:
                    parts = pathlib.PurePosixPath(member.name).parts
                    if packed_at is None:
                        if member.name != COMMIT_PART or not member.isfile():
                            raise SystemExit(UNSAFE.format(name=member.name, why="no commit before it"))
                        with tar.extractfile(member) as data:
                            packed_at = data.read(100).decode(errors="replace").strip()
                        if packed_at != here:
                            raise SystemExit(OTHER_COMMIT.format(packed=packed_at[:12], here=here[:12]))
                        continue
                    why = ("not a plain file or folder" if not (member.isfile() or member.isdir())
                           else "outside its place" if member.name.startswith("/") or ".." in parts else None)
                    if why is None and parts[0] == SAVED_PART and len(parts) > 1 and parts[1] in folders:
                        place = copy_of(parts[1]).joinpath(*parts[2:])
                    elif why is None and parts[0] == KEPT_PART and "/".join(parts[1:]) in kept:
                        start, final = kept["/".join(parts[1:])]
                        place = copy_of(needs.name(start)).joinpath(KEPT_IN, *parts[1:])
                        files.setdefault(start, {})[final] = place
                    else:
                        raise SystemExit(UNSAFE.format(name=member.name, why=why or "none of these starts'"))
                    if member.isdir():
                        place.mkdir(parents=True, exist_ok=True)
                        folder_times.append((place, member.mtime))
                        continue
                    place.parent.mkdir(parents=True, exist_ok=True)
                    with tar.extractfile(member) as data, open(place, "wb") as out:
                        shutil.copyfileobj(data, out)
                    os.chmod(place, member.mode & 0o755)
                    os.utime(place, (member.mtime, member.mtime))
            for place, mtime in reversed(folder_times):   # once filled, deepest first, as copytree leaves them
                os.utime(place, (mtime, mtime))
            got = [folders[folder] for folder in unpacked]
            taken: list[str] = []
            refused: dict[tuple[str, ...], str] = {}
            for group in made_apart(needs, tied(needs, wanted)):
                copies = [start for start in group if start in got]
                places = {place: where for start in copies for place, where in
                          [(needs.saved / needs.name(start), making(needs.saved / needs.name(start))),
                           *files.get(start, {}).items()]}
                if not copies:
                    continue
                if why := group_problem(needs, group, copies, places):
                    refused[tuple(group)] = why
                else:
                    taken += copies
            for start in taken:   # every one sealed, then the group, before any is swapped
                seal(needs.saved / needs.name(start), {place: final for final, place in files.get(start, {}).items()})
            if taken:
                seal_group([needs.saved / needs.name(start) for start in taken])
            for start in taken:
                swap(needs.saved / needs.name(start))
            group_file(needs.saved, needs.whose()).unlink(missing_ok=True)
        finally:
            for folder in unpacked:
                if not committed(needs.saved / folder):   # else recover puts it in place
                    shutil.rmtree(making(needs.saved / folder), ignore_errors=True)
    return [start for start in wanted if start in taken], refused

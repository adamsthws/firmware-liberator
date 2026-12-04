#!/usr/bin/env python3
"""Which emulator instances already run on this computer, so a suite keeps
clear of another's: each suite is given its numbers with --first-instance,
and one asked to start on a number in use refuses rather than restart it.
Starting a Beken instance afresh stops everything on that instance's network,
and an Espressif one already running refuses to start (emu.sh), so a batch
sharing another's numbers fails it or itself.

A suite also claims its numbers for as long as it runs (claim), as its
emulators are not running all that time: a suite that restarts its
emulator between scenarios leaves a gap Docker cannot show. Run as a
script, it lists the claims on this computer - each suite's number, its
process and its checkout - so a suite started detached is stopped by its
own process alone:

    python3 tools/repo/emulator_instances.py

Where they are kept: one folder for every user of the computer, in memory (so
a reboot clears them), as Docker's containers are shared by every user
(lock_folder). Emulators beyond what the computer's cores hold are held back
by tools/repo/emulator_cap.py, which also holds the slots of the checks: its
`chosen` and `take` do what these do and more.

A device's check (tools/repo/emulator_check.py, and what it runs) is given
none: it claims free ones itself (chosen), so two started at once on one
computer never share them."""

from __future__ import annotations

import argparse
import contextlib
import fcntl
import os
import re
import stat
import subprocess
import sys
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import IO

# Each family's containers for instance N, as emu.sh, beken-emu.sh and
# esp8266-emu.sh --instance N name them: the device's, and its API or computer
# beside it (the Beken emulators' computer is named for its instance too).
PREFIX = {"espressif": "autoflash-emu", "beken": "autoflash-beken-emu", "esp8266": "autoflash-esp8266-emu"}
_COMPUTER = {"espressif": "", "beken": "(?:computer-)?", "esp8266": "(?:computer-)?"}
NAMES = {family: re.compile(rf"^{prefix}-{_COMPUTER[family]}([0-9]+)(?:-api)?$") for family, prefix in PREFIX.items()}
# The device containers alone, for what runs against the computer's cores
# (emulator_cap): the family's own, with no API or computer beside it, its
# instance number optional (an emulator started without one is instance 0).
DEVICES = {family: re.compile(rf"^{prefix}(?:-([0-9]+))?$") for family, prefix in PREFIX.items()}

# The highest instance emu.sh, beken-emu.sh, esp8266-emu.sh and
# unattended-test.sh take (--instance 1-99): a suite given more has every run
# refused with usage, each scenario then NOT-FIRED in seconds.
LAST = 99

# Where a session's suites start, clear of the low numbers other sessions' runs
# and hand-started emulators use: what remote_tree.py's {first} begins at.
FIRST_SHARED = 81


# What gave a suite its first instance before --first-instance: set, it would
# now be passed over, and the batch run on instances from 1, another's perhaps.
OLD_SETTINGS = ("AUTOFLASH_EMU_FIRST_INSTANCE", "AUTOFLASH_BEKEN_EMU_FIRST_INSTANCE", "AUTOFLASH_EMU_PREP_INSTANCE")


# Where suites claim their numbers (and take their slots, emulator_cap): one
# folder for every user of this computer, as Docker is shared by every user and
# two could otherwise start the same container name. Linux's /run/lock is the
# folder of locks in memory, open to everyone and sticky; elsewhere (macOS)
# the temporary folder. AUTOFLASH_EMU_LOCK_DIR names another.
LOCK_DIR_SETTING = "AUTOFLASH_EMU_LOCK_DIR"
LOCK_NAME = "autoflash-emu"


def lock_folder() -> Path:
    """The folder claims and slots are kept in (LOCK_DIR_SETTING, else
    /run/lock/autoflash-emu where /run/lock is, else /tmp/autoflash-emu)."""
    named = os.environ.get(LOCK_DIR_SETTING)
    if named:
        return Path(named)
    if sys.platform.startswith("linux") and Path("/run/lock").is_dir():
        return Path("/run/lock") / LOCK_NAME
    return Path("/tmp") / LOCK_NAME


LOCKS = lock_folder()
# Open to every user and sticky, as /tmp is: one cannot remove another's files.
FOLDER_MODE = 0o1777
FILE_MODE = 0o666


def ensure_folder() -> Path:
    """LOCKS, made if missing, with FOLDER_MODE set outright: the umask would
    take bits off one made with a mode. Another user's folder is left as it is."""
    try:
        LOCKS.mkdir(parents=True, exist_ok=True)
        mode = stat.S_IMODE(LOCKS.stat().st_mode)
    except OSError as error:
        raise SystemExit(f"cannot make the folder claims and slots are kept in, {LOCKS} ({error}): make it "
                         f"open to every user, or name another with {LOCK_DIR_SETTING}") from None
    if mode != FOLDER_MODE:
        with contextlib.suppress(PermissionError):
            os.chmod(LOCKS, FOLDER_MODE)
    return LOCKS


def open_lock(path: Path) -> IO[str]:
    """`path` opened for locking and writing, made if missing with FILE_MODE
    (every user takes the same locks), never through a link left in its place."""
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, FILE_MODE)
    try:
        with contextlib.suppress(PermissionError):   # another user's file: its mode is theirs
            os.fchmod(fd, FILE_MODE)
        return os.fdopen(fd, "a+", encoding="utf-8")
    except BaseException:
        os.close(fd)
        raise


def open_read(path: Path) -> IO[str]:
    """`path` opened to read, never through a link."""
    return os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), encoding="utf-8")


def remove(path: Path) -> None:
    """`path` removed if it can be: a file of another user's, in a folder that
    is sticky, stays (unlocked, it counts for nothing)."""
    with contextlib.suppress(PermissionError):
        path.unlink(missing_ok=True)


# The checkout a claim is made from, written in it to tell whose it is.
CHECKOUT = Path(__file__).resolve().parents[2]

# The claims this process holds, by family and number: open, as closing one
# lets it go. The system lets them all go as the process ends, however.
HELD: dict[tuple[str, int], IO[str]] = {}


def lock_path(family: str, number: int) -> Path:
    return LOCKS / f"{family}-{number}.lock"


@contextlib.contextmanager
def choosing(family: str) -> Iterator[None]:
    """Held by one process of this computer at a time while it looks for
    free instances of `family` and claims them: two started at once would
    otherwise both see the same free and each claim part of them. Its own
    file, not a claim's (claims lists *.lock). None is held where no claims
    are made (claim)."""
    if os.environ.get("AUTOFLASH_EMU_NO_CLAIMS") == "1":
        yield
        return
    with locked(f"{family}.choosing"):
        yield


@contextlib.contextmanager
def locked(name: str) -> Iterator[None]:
    """The exclusive lock of the file `name` in LOCKS, waiting for whoever
    holds it: one at a time through what it guards."""
    path = ensure_folder() / name
    try:
        handle = open_lock(path)
    except OSError as error:
        raise SystemExit(f"cannot open the lock file {path} ({error}): it is another user's, or something "
                         f"put in its place; remove it, or name another folder with {LOCK_DIR_SETTING}") from None
    with handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def claim(family: str, numbers: Iterable[int]) -> list[int]:
    """Claim `numbers` for this process, as long as it runs: [] once each is
    held, else those another process holds (and none is claimed). None is
    made where AUTOFLASH_EMU_NO_CLAIMS=1: the tests (tests/no_network.py),
    which run side by side and touch nothing computer-wide."""
    if os.environ.get("AUTOFLASH_EMU_NO_CLAIMS") == "1":
        return []
    ensure_folder()
    taken, got = [], []
    for number in sorted(set(numbers)):
        if (family, number) in HELD:
            continue
        try:
            handle = open_lock(lock_path(family, number))
        except OSError as error:   # a link, a folder, a file of another user's in its place: taken
            print(f"{family} emulator instance {number}: its claim file {lock_path(family, number)} cannot be "
                  f"opened ({error}), so it counts as taken; remove it if it is no one's", flush=True)
            taken.append(number)
            continue
        try:
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            handle.close()
            taken.append(number)
            continue
        except BaseException:
            handle.close()
            for _, held in got:
                held.close()
            raise
        got.append((number, handle))
    if taken:
        for _, handle in got:
            handle.close()
        return taken
    for number, handle in got:
        handle.truncate(0)
        handle.write(f"{os.getpid()} {CHECKOUT} {time.strftime('%Y-%m-%dT%H:%M:%S')}\n")
        handle.flush()
        HELD[(family, number)] = handle
    return []


def probe(suffix: str) -> Iterator[tuple[Path, str, str]]:
    """Each lock file of `suffix` in LOCKS, with how it stands: "held" and what
    its holder wrote; "free", nobody holding it (its run is over or was killed:
    the caller may remove it before going on, under the lock the files of its
    kind are taken under); or "unopenable" (a link, a folder, a file of another
    user's put in its place), which counts as held everywhere: taken, as claim
    takes it."""
    for path in sorted(LOCKS.glob(f"*{suffix}")) if LOCKS.is_dir() else []:
        try:
            handle = open_read(path)
        except FileNotFoundError:   # released since it was listed
            continue
        except OSError:
            yield path, "unopenable", ""
            continue
        with handle:
            try:
                fcntl.flock(handle, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                yield path, "held", handle.read().strip()
                continue
            yield path, "free", ""
            fcntl.flock(handle, fcntl.LOCK_UN)


def claims() -> list[str]:
    """Each claim held on this computer: family and number, the process
    holding it, its checkout, and since when. None where AUTOFLASH_EMU_NO_CLAIMS=1:
    the tests make no claims and read none, so another suite's on the same
    computer never changes which instances they are given."""
    if os.environ.get("AUTOFLASH_EMU_NO_CLAIMS") == "1":
        return []
    return [f"{path.stem}  {text or '(its file cannot be opened)'}"
            for path, state, text in probe(".lock") if state != "free"]


# How long one `docker ps` may take, and how many are tried: a computer
# overloaded as emulators crowd it answers slowly, and is not one with no Docker.
DOCKER_TIMEOUT = 60
DOCKER_TRIES = 3


def docker_names() -> list[str] | None:
    """The names of the containers running here; None where Docker does not
    answer (not there, an error, or too slow for DOCKER_TRIES tries of
    DOCKER_TIMEOUT seconds)."""
    for _ in range(DOCKER_TRIES):
        try:
            done = subprocess.run(["docker", "ps", "--format", "{{.Names}}"], capture_output=True, text=True,
                                  timeout=DOCKER_TIMEOUT, check=False)
        except subprocess.TimeoutExpired:
            continue
        except OSError:
            return None
        return done.stdout.split() if done.returncode == 0 else None
    return None


def containers(patterns: dict[str, re.Pattern[str]]) -> dict[tuple[str, int], str] | None:
    """Each container running here whose name one of `patterns` (by family)
    matches, by (family, instance) - the first group of the pattern, 0 where it
    has none - and name; None where Docker does not answer. None run where
    AUTOFLASH_EMU_NO_CLAIMS=1: the tests, which touch nothing computer-wide."""
    if os.environ.get("AUTOFLASH_EMU_NO_CLAIMS") == "1":
        return {}
    names = docker_names()
    if names is None:
        return None
    return {(family, int(found[1] or 0)): name for name in names
            for family, each in patterns.items() if (found := each.match(name))}


def running(family: str) -> set[int]:
    """The instances of `family` with a container running here: its device, or
    the API or computer beside it. SystemExit where Docker does not answer: a
    number that cannot be seen running is not free."""
    found = containers({family: NAMES[family]})
    if found is None:
        raise SystemExit("Docker does not answer here, so which emulator instances run is not known: "
                         "start it, or wait, and try again")
    return {number for _, number in found}


def first_free(taken: set[int], count: int, start: int = 1) -> int | None:
    """The first number from `start` on from which `count` instances in a row
    are free, or None where no such run fits below LAST."""
    first = start
    while any(n in taken for n in range(first, first + count)):
        first += 1
    return first if first + count - 1 <= LAST else None


def given_as(option: str, first: int, count: int) -> str:
    """`count` instances from `first` on, as `option` gives them: a suite's
    --first-instance N, a check's --instances N,M."""
    if option == "--first-instance":
        return f"--first-instance {first}"
    return f"{option} {','.join(map(str, range(first, first + count)))}"


def refuse_taken(family: str, numbers: Iterable[int], option: str = "--first-instance") -> None:
    """SystemExit, naming free instances as `option` gives them, where any of
    `numbers` is already running or above LAST - or where an OLD_SETTINGS
    variable is set, which no longer chooses them."""
    old = [name for name in OLD_SETTINGS if name in os.environ]
    if old:
        raise SystemExit(f"{', '.join(old)} is no longer read: unset it and give --first-instance "
                         f"{os.environ[old[0]]} instead")
    wanted = sorted(set(numbers))
    # A check chooses free ones itself where it is given none (chosen).
    or_none = f", or leave out {option} for free ones" if option == "--instances" else ""
    outside = [n for n in wanted if not 1 <= n <= LAST]
    if outside:
        limit = (f"so give a --first-instance at most {LAST - len(wanted) + 1} for {len(wanted)}"
                 if option == "--first-instance" else f"so give {option} within it{or_none}")
        raise SystemExit(f"{family} emulator instance{'s' if len(outside) > 1 else ''} "
                         f"{', '.join(map(str, outside))} out of range: the emulator takes 1-{LAST}, {limit}")
    taken = running(family)
    clash = [n for n in wanted if n in taken]
    if clash:
        free = first_free(taken, len(wanted))
        instead = f"give {given_as(option, free, len(wanted))} to keep clear of it{or_none}, or stop it" if free \
            else "stop it, or run fewer at once"
        raise SystemExit(f"{family} emulator instance{'s' if len(clash) > 1 else ''} "
                         f"{', '.join(map(str, clash))} already running here: {instead}")
    claimed = claim(family, wanted)
    if claimed:
        free = first_free(taken | claimed_elsewhere(family), len(wanted))
        instead = f"give {given_as(option, free, len(wanted))} to keep clear of it{or_none}" if free \
            else "run fewer at once"
        raise SystemExit(f"{family} emulator instance{'s' if len(claimed) > 1 else ''} "
                         f"{', '.join(map(str, claimed))} claimed by another suite here "
                         f"(python3 tools/repo/emulator_instances.py lists them): {instead}")


def take_free(family: str, count: int) -> list[int]:
    """The lowest `count` instances of `family` neither running nor claimed
    by another process, claimed for this one: SystemExit where fewer are
    free. The look and the claim are one (choosing); one claimed all the
    same - by a suite that claims without looking (take) - is passed over
    for the next."""
    with choosing(family):
        passed: set[int] = set()
        while True:
            in_use = running(family) | claimed_elsewhere(family) | passed
            free = [n for n in range(1, LAST + 1) if n not in in_use][:count]
            if len(free) < count:
                raise SystemExit(f"fewer than {count} {family} emulator instances are free here "
                                 "(python3 tools/repo/emulator_instances.py lists the claims): run fewer at once")
            lost = claim(family, free)
            if not lost:
                return free
            passed.update(lost)


def chosen(family: str, given: list[int] | None, count: int, option: str = "--instances") -> list[int]:
    """The `count` instances of `family` a device's check runs on, claimed for
    this process as long as it runs: those `given` with `option`, refused where
    one is in use (refuse_taken), else free ones (take_free), which are said:
    another suite's may have kept them from 1 and 2, and they number its logs."""
    if given is not None:
        refuse_taken(family, given, option)
        return list(given)
    numbers = take_free(family, count)
    print(f"Emulator instance{'s' if count > 1 else ''} {', '.join(map(str, numbers))}: the first free here.",
          flush=True)
    return numbers


def add_first_instance(parser: argparse.ArgumentParser, default: int = 1, commands: str = "") -> None:
    """--first-instance N, as every suite takes it: the first emulator
    instance it uses. `commands`: those of the suite's that take it, where it
    has others."""
    parser.add_argument("--first-instance", type=int, default=default, metavar="N",
                        help=f"{commands + ': ' if commands else ''}the first emulator instance used, "
                             f"one more for each emulator (default {default})")


def take(family: str, first: int, count: int = 1, option: str = "--first-instance") -> range:
    """The `count` instances of `family` from `first` on, claimed for this
    process: SystemExit where one is not free (refuse_taken), naming free ones
    as `option` gives them."""
    numbers = range(first, first + count)
    refuse_taken(family, numbers, option)
    return numbers


def claimed_elsewhere(family: str) -> set[int]:
    """The numbers of `family` another process holds."""
    return {int(line.split()[0].rsplit("-", 1)[1]) for line in claims()
            if line.split()[0].rsplit("-", 1)[0] == family}


if __name__ == "__main__":
    print("\n".join(claims()) or "No emulator instance is claimed on this computer.")

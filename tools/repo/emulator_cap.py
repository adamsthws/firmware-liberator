"""How many emulators run at once on this computer: no more cores' worth than
it has, however many suites, checkouts and users start them.

An emulator takes a core (a classic ESP32 two: cpu_load.EMULATOR_CORES), and
one started on a computer whose cores are all taken fails for that alone, its
connections timing out with nothing wrong. So the limit is the cores this
process may use (limit): its CPU affinity, so a run pinned to some cores keeps
to them. A computer limited another way, by a container's CPU quota say, sets
AUTOFLASH_EMULATOR_CORES to the cores it has: that may lower the limit, never
raise it (a number above the cores is the cores; one that is no whole number
of one or more is an error).

Admission is by slots, not by looking at Docker: a scenario takes a slot
(admit) before its emulator starts and keeps it until the emulator is stopped,
so a restart inside it, or a moment with no container, changes nothing; and
two suites on one computer share the slots as they share instance numbers (a
lock file each, in tools/repo/emulator_instances.py's folder). A run that needs
several emulators at once takes all its slots in one step, or none. What waits
does so in the order it came (a ticket each), so a wide emulator is not passed
by narrow ones, and one wider than the limit runs alone. Emulators running
with no slot - another checkout's older suite, one started by hand, one left
behind by a killed run - still count, each as wide as the widest chip its
family runs (UNSLOTTED_CORES: its container does not say which chip it is), as
they use the CPU all the same; the wait says which, and how to stop them. The API and the computer beside an emulator do not
count: the one-emulator-a-core rule is measured with them alongside. Emulators
running are never stopped.

A process holds its slots once (hold), for as long as it runs; one that holds
slots, and a thread that holds slots and asks for more, would wait on
themselves, so they are refused. The wait has no end but a slot freeing, however
long, or the suite's halt.

The users of one computer share the slots and trust each other: any user can
hold one."""

from __future__ import annotations

import contextlib
import fcntl
import os
import re
import shutil
import threading
import time
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import IO

from tools.autoflash import kinds
from tools.repo import cpu_load, emulator_instances
from tools.repo.emulator_harness import DockerSilent

# Lowers the limit: a whole number of cores, 1 or more.
CORES_SETTING = "AUTOFLASH_EMULATOR_CORES"
# Whether slots are taken at all: the tests turn it off (tests/no_network.py),
# as they run side by side and touch nothing computer-wide, nor ask Docker.
ADMISSION_ON = True
# Seconds between looks at Docker while waiting (a slot freeing is looked for
# every SLOT_POLL seconds, in the slots' own folder: cheap), and between the
# lines that say it still waits.
POLL = 10.0
SLOT_POLL = 1.0
REPORT_EVERY = 600.0
# How long Docker may stay silent before a wait gives up and stops the run:
# one that does not answer is not one that will, and a batch waiting on it
# forever is a batch nobody notices has stopped.
DOCKER_SILENT_LIMIT = 600.0
DOCKER_SILENT = "Docker does not answer, so what runs is not known (start it, or check `docker ps`)"

# The device containers a running emulator may be: each family's
# (emulator_instances.DEVICES), and a helper check's, which has no instance
# number (its slot is named for its start's time).
DEVICES = {**emulator_instances.DEVICES, "helper-check": re.compile(r"^autoflash-helper-check-[a-z0-9]+-([0-9]+)$")}


def _widest(family: str) -> int:
    return max((cpu_load.emulator_cores(kind.chip) for kind in kinds.EVERY if kind.family == family), default=1)


# How wide a running emulator with no slot counts, by family: the widest chip
# the family runs, as its container does not say which it is. A helper check's
# emulators are Espressif's.
UNSLOTTED_CORES = {**{family: _widest(family) for family in emulator_instances.DEVICES},
                   "helper-check": _widest("espressif")}


def usable_cores() -> int:
    """The cores this process may use: its CPU affinity (os.process_cpu_count
    where Python has it, else os.sched_getaffinity), or the computer's cores
    where the system keeps none."""
    if hasattr(os, "process_cpu_count"):
        cores = os.process_cpu_count()
    elif hasattr(os, "sched_getaffinity"):
        cores = len(os.sched_getaffinity(0))
    else:
        cores = os.cpu_count()
    return max(1, cores or 1)


def limit() -> int:
    """How many cores of emulators may run at once here (usable_cores, lowered
    by CORES_SETTING); SystemExit where that setting is no whole number of one
    or more."""
    cores = usable_cores()
    named = os.environ.get(CORES_SETTING, "").strip()
    if not named:
        return cores
    if not re.fullmatch(r"[0-9]+", named) or int(named) < 1:
        raise SystemExit(f"{CORES_SETTING}={named!r}: a whole number of cores, 1 or more, is wanted "
                         "(it lowers the cores this computer's emulators use; it cannot raise them)")
    return min(int(named), cores)


def running_devices() -> dict[tuple[str, int], str] | None:
    """The devices (family, instance) with a container running here, of every
    family (DEVICES), by container name; None where Docker does not answer."""
    return emulator_instances.containers(DEVICES)


def slot_path(family: str, number: int) -> Path:
    return emulator_instances.LOCKS / f"{family}-{number}.slot"


def _slot_key(path: Path) -> tuple[str, int] | None:
    family, _, number = path.stem.rpartition("-")
    return (family, int(number)) if family and number.isdigit() else None   # a stray file is none


def slots_held(clean: bool = False) -> dict[tuple[str, int], int]:
    """The slots held now, by any process here: (family, instance) and the
    cores each holds (one for a file that cannot be opened: it counts as
    taken). With `clean`, a file nobody holds (its run was killed) is removed:
    only while holding the lock slots are taken under, as one removed between
    another's opening it and locking it would let two hold one instance."""
    held: dict[tuple[str, int], int] = {}
    for path, state, text in emulator_instances.probe(".slot"):
        key = _slot_key(path)
        if key is None:   # a stray file is none
            continue
        if state == "free":
            if clean:
                emulator_instances.remove(path)
            continue
        try:
            held[key] = max(1, int(text.split()[0]))
        except (ValueError, IndexError):
            held[key] = 1
    return held


def _admission_lock() -> contextlib.AbstractContextManager[None]:
    """One process at a time looks at what is held and takes slots: its own
    lock, which no test seam of the claims turns off."""
    return emulator_instances.locked("slots.choosing")


# The threads of this process that hold slots taken by admit, so one asking
# again is refused rather than left to wait on its own slots.
_OWNERS: set[int] = set()


class Slot:
    """The slots one run holds: released together, by release or as its
    process ends."""

    def __init__(self, held: list[tuple[Path, IO[str]]], owner: int | None = None) -> None:
        self.held = held
        self.owner = owner

    def release(self) -> None:
        if not self.held:
            return
        held, self.held = self.held, []
        _OWNERS.discard(self.owner)
        with _admission_lock():
            for path, handle in held:
                emulator_instances.remove(path)
                handle.close()

    def __enter__(self) -> Slot:
        return self

    def __exit__(self, *_: object) -> None:
        self.release()


class Ticket:
    """A place in the line of those waiting for room: a file named for the
    time, locked while its holder waits, so one whose process died is no longer
    ahead of anyone."""

    def __init__(self) -> None:
        # In the order they were made, across processes: the monotonic clock is the
        # computer's own (since it started), unlike the wall clock, which may be set back.
        name = f"{time.monotonic_ns():020d}-{os.getpid()}-{threading.get_ident()}.ticket"
        self.path = emulator_instances.ensure_folder() / name
        self.handle = emulator_instances.open_lock(self.path)
        try:
            fcntl.flock(self.handle, fcntl.LOCK_EX)
        except BaseException:
            self.handle.close()
            raise

    def drop(self, locked: bool = False) -> None:
        """Out of the line. Removed under the admission lock, as slots are,
        unless the caller holds it (`locked`)."""
        if locked:
            emulator_instances.remove(self.path)
        else:
            with _admission_lock():
                emulator_instances.remove(self.path)
        self.handle.close()


def _waiting_ahead(ticket: Ticket | None) -> bool:
    """Whether a live ticket older than `ticket` (any, where there is none yet)
    is waiting - one that cannot be opened counts as live - tickets of killed
    processes found on the way being removed."""
    for path, state, _ in emulator_instances.probe(".ticket"):
        if ticket is not None and path.name >= ticket.path.name:
            return False
        if state == "free":
            emulator_instances.remove(path)
        else:
            return True
    return False


def _used(held: dict[tuple[str, int], int], running: dict[tuple[str, int], str]) -> int:
    """Cores in use: those the slots hold, and each running emulator with no
    slot as wide as the widest its family may run (UNSLOTTED_CORES)."""
    return sum(held.values()) + sum(UNSLOTTED_CORES[family] for family, _ in running.keys() - held.keys())


def _busy(cores: int, held: dict[tuple[str, int], int], running: dict[tuple[str, int], str]) -> str:
    """What `cores` in use are, and what to do: the slots held (they end with
    their runs), and the containers running with none, which may be left by a
    killed run - or by hand - and how to stop them."""
    unslotted = sorted(name for key, name in running.items() if key not in held)
    allowed = limit()
    said = f"this computer may run {allowed} core{'s' if allowed != 1 else ''} of emulators now and runs {cores}"
    if held:
        said += "; slots held by " + ", ".join(f"{family} {number}" for family, number in sorted(held))
        said += " (they end with their runs)"
    if unslotted:
        said += (f"; running with no slot (started by hand, or left by a killed run): {', '.join(unslotted)} "
                 f"(stop them with: docker stop {' '.join(unslotted)})")
    return said


def _try_admit(family: str, numbers: list[int], cores: int, queue: list[Ticket]) -> tuple[Slot | None, str]:
    """The slots of all `numbers`, or why not yet. Docker is asked before the
    lock is taken (it may be slow, and every slot's release needs the lock);
    the look at what is held and the taking of the slots are one step, as two
    looks at once would each see a place free."""
    running = running_devices()
    allowed = limit()
    with _admission_lock():
        why = ""
        if running is None:
            why = DOCKER_SILENT
        elif _waiting_ahead(queue[0] if queue else None):
            why = "others wait for room before it, and go first (they take their turn in the order they came)"
        else:
            held = slots_held(clean=True)
            used = _used(held, running)
            # What is wider than the limit runs alone, rather than never.
            if used + cores * len(numbers) > allowed and used > 0:
                why = _busy(used, held, running)
        if why:
            if not queue:
                queue.append(Ticket())
            return None, why
        held_now: list[tuple[Path, IO[str]]] = []
        try:
            for number in numbers:
                path = slot_path(family, number)
                try:
                    handle = emulator_instances.open_lock(path)
                except OSError as error:   # a link, a folder, a file of another user's in its place
                    raise RuntimeError(f"{family} emulator instance {number}: its slot file {path} cannot be opened "
                                       f"({error}); remove it if it is no one's") from None
                held_now.append((path, handle))
                try:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except BlockingIOError:
                    raise RuntimeError(f"{family} emulator instance {number} already has a slot: two runs were "
                                       "given the same instance, or one run asked twice") from None
                handle.truncate(0)
                handle.write(f"{cores} {os.getpid()}\n")
                handle.flush()
        except BaseException:
            for _, handle in held_now:
                handle.close()
            raise
        if queue:
            queue.pop().drop(locked=True)
        return Slot(held_now, threading.get_ident()), ""


def say_line(line: str) -> None:
    print(line, flush=True)


def admit(family: str, numbers: int | Iterable[int], chip: str, stopping: threading.Event | None = None,
          say=say_line) -> Slot | None:
    """Slots for the emulators of `chip` on `family`'s instances `numbers`,
    all or none: taken before they start, released (Slot.release) once the
    emulators are stopped. Where they would take this computer past its limit,
    waits - saying so and what to do, and again every REPORT_EVERY seconds -
    until a slot frees, however long, behind those who came first; None where
    `stopping` (a batch's halt) is set first. Asking while this process holds
    slots (hold), or this thread holds some taken by admit, or for an instance
    that has a slot, is a bug of the caller's: RuntimeError. Docker not
    answering for DOCKER_SILENT_LIMIT seconds stops the wait with DockerSilent.
    A halt already set takes nothing. None is taken where ADMISSION_ON is
    false."""
    if not ADMISSION_ON:
        return Slot([])
    if HELD_SLOTS or threading.get_ident() in _OWNERS:
        raise RuntimeError("this process, or thread, holds slots and asked for more, which would wait on its own")
    wanted = [numbers] if isinstance(numbers, int) else sorted(set(numbers))
    cores = cpu_load.emulator_cores(chip)
    halt = stopping or threading.Event()
    started = told = time.monotonic()
    last_docker, seen, silent_since = -POLL, None, None
    said = False
    queue: list[Ticket] = []
    try:
        while not halt.is_set():
            now = time.monotonic()
            # Docker is asked every POLL seconds - at most once a SLOT_POLL
            # besides, when the slots' folder, looked at cheaply every
            # SLOT_POLL, has changed: a slot freeing brings the next look.
            snapshot = tuple(slots_held())   # before the look: a change after it is seen next time
            if now - last_docker >= POLL or snapshot != seen:
                slot, why = _try_admit(family, wanted, cores, queue)
                if slot is not None:
                    if slot.held:
                        _OWNERS.add(slot.owner)
                    return slot
                last_docker, seen = now, snapshot
                silent_since = (silent_since or now) if why == DOCKER_SILENT else None
                if silent_since is not None and now - silent_since >= DOCKER_SILENT_LIMIT:
                    raise DockerSilent(f"Docker has not answered for {DOCKER_SILENT_LIMIT / 60:.0f} minutes: "
                                       "start it (or check `docker ps`), then run this again")
                if not said or now - told >= REPORT_EVERY:
                    say(f"emulator limit: {why}; the next {family} emulator waits"
                        + (f" ({(now - started) / 60:.0f} min so far)" if said else ""))
                    said, told = True, now
            halt.wait(SLOT_POLL)
        return None
    finally:
        for ticket in queue:
            ticket.drop()


@contextlib.contextmanager
def admitted(family: str, numbers: int | Iterable[int], chip: str, stopping: threading.Event | None = None,
             say=say_line) -> Iterator[Slot | None]:
    """admit, the slots released as the block ends; None where it was halted.
    What the block starts is stopped inside it, before the slots go."""
    slot = admit(family, numbers, chip, stopping, say)
    try:
        yield slot
    finally:
        if slot is not None:
            slot.release()


# The slots this process holds for as long as it runs (hold).
HELD_SLOTS: dict[tuple[str, int], Slot] = {}


def hold(family: str, numbers: Iterable[int], chip: str, stopping: threading.Event | None = None) -> bool:
    """Slots for `numbers`, all in one step, held until this process ends: for
    a check or a prep, which runs its emulators for its whole life. Waits for
    room (False where `stopping` is set first); those held already are not
    asked for again, and a process holds once: asking for others after is
    RuntimeError (see admit)."""
    if not ADMISSION_ON:
        return True
    new = [number for number in numbers if (family, number) not in HELD_SLOTS]
    if not new:
        return True
    if HELD_SLOTS:
        raise RuntimeError("this process holds slots for its whole run (hold) and asked for others")
    slot = admit(family, new, chip, stopping)
    if slot is None:
        return False
    for number in new:
        HELD_SLOTS[(family, number)] = slot
    return True


@contextlib.contextmanager
def holding(family: str, numbers: int | Iterable[int], chip: str) -> Iterator[None]:
    """hold, as admitted is a block: the slots held for as long as the process
    runs, not released as the block ends - for a prep run as a command of its
    own. A maker run inside a batch is given admitted instead, as the
    batch's workers take the same instances' slots after it."""
    hold(family, [numbers] if isinstance(numbers, int) else numbers, chip)
    yield


def take(family: str, first: int, count: int = 1, option: str = "--first-instance") -> range:
    """emulator_instances.take - the instances claimed for this process - and
    the setting of the limit looked at, so a bad AUTOFLASH_EMULATOR_CORES stops
    a run at its start, not in a thread at its first scenario - and so does a
    computer with no Docker, which would else be waited on for DOCKER_SILENT_LIMIT
    as one that does not answer, and then be a scenario's error (SystemExit:
    where ADMISSION_ON is false, nothing here is asked)."""
    limit()
    if ADMISSION_ON and shutil.which("docker") is None:
        raise SystemExit("Docker is not installed here: the emulators run in it")
    return emulator_instances.take(family, first, count, option)


def chosen(family: str, given: list[int] | None, count: int, option: str = "--instances", *,
           chip: str) -> list[int]:
    """emulator_instances.chosen - the `count` instances of `family` a device's
    check runs on, claimed - and, held for as long as the process runs, a slot
    for each of `chip`'s emulators (hold)."""
    limit()
    numbers = emulator_instances.chosen(family, given, count, option)
    hold(family, numbers, chip)
    return numbers

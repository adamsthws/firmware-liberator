"""A fault suite's batch of worker threads, an emulator each, stopped as one.
A worker that dies of an error no scenario caught, or a computer that cannot go
on (its disk full: disk_space), stops every worker before its next scenario,
and the batch ends saying why with a non-zero exit. Before, a worker killed by
a full disk on 2026-11-19 went unnoticed, and the batch carried on with fewer.

A batch told to stop (TERM, as remote_tree.py's `stop` sends it to its process
group, or a Ctrl-C) is stopped here too: stop_on_signals() ends the containers
the batch has started or is starting, which it keeps a registry of
(register()), and the process groups its runs are (run_group()), and exits,
wherever the main thread was: one way for both signals and both suites.
"""
from __future__ import annotations

import contextlib
import os
import signal
import sys
import threading
import time
import traceback
from collections.abc import Iterator
from typing import Any, Callable

from tools.repo import emulator_harness, process_group

# The signals that stop a batch, and what it calls each as it says so: TERM
# (remote_tree.py's `stop`) and a Ctrl-C, taken alike.
SIGNALS = {signal.SIGTERM: "TERM", signal.SIGINT: "Ctrl-C"}

# How long, besides what a container is given to stop, a batch told to stop
# has to end its containers before it exits all the same. The two together stay
# under remote_tree.py's wait before KILL (STOP_WAIT).
TERM_SLACK = 10

# How long, of that, a batch told to stop waits before it stops all once more,
# for what was started as it stopped the rest: those stops have the grace still
# before the deadline.
SETTLE = TERM_SLACK / 2

# How often, from SETTLE to the deadline, a container no stop has found yet is
# stopped once more: one whose start was under way as TERM came may appear at any
# time until then. A name with none is answered at once.
RESTOP = 1


def printing() -> Workers:
    """The workers of a batch (or a prep) of a suite, who say what they have to
    on the screen."""
    return Workers(lambda line: print(line, flush=True))


# Raised where a worker would start a container after the batch was told to
# stop (emulator_harness.BatchStopping, which lives there so that a helper's
# Silence can let it through).
BatchStopping = emulator_harness.BatchStopping


class Workers:
    """The batch's workers: add() each (a Thread, started by the caller), join()
    them, then end()."""

    def __init__(self, say: Callable[[str], object] = print, leave: Callable[[int], object] | None = None):
        """`leave`: how the process is exited when told to stop (os._exit): a
        test's returns, and releases what waits for it."""
        self.say = say
        self._leave = leave
        self._stopper = False                 # stop_on_signals() was called: something will exit the process
        self.stopping = threading.Event()
        self.why: str | None = None
        # Told to stop (TERM, Ctrl-C): nothing more is started or recorded. Set by the signal's handler
        # itself, before the stopper is awake.
        self.terminated = threading.Event()
        self._left = threading.Event()        # the stopper has exited the process (only a test sees it go on)
        self.threads: list[threading.Thread] = []
        self._lock = threading.Lock()
        self._containers: set[str] = set()    # every container a worker has started or is starting
        self._groups: set[process_group.Group] = set()   # every run's process group not yet stopped (run_group)

    def stop(self, why: str, say: bool = True) -> None:
        """No worker takes another scenario: those under way finish. The
        first reason is said at once, and again as the batch ends."""
        with self._lock:
            first = self.why is None
            if first:
                self.why = why
        self.stopping.set()
        if first and say:
            self.say(f"batch: stopping - {why}")

    def going(self) -> bool:
        """Whether a worker may take another scenario."""
        return not self.stopping.is_set()

    def add(self, target: Callable[..., Any], *args: Any) -> threading.Thread:
        """A worker running target(*args); one that raises stops the batch."""
        def guarded() -> None:
            try:
                target(*args)
            except BatchStopping:
                pass   # told to stop: said already, and no death
            except BaseException as exc:  # noqa: BLE001 - any death, said and stopping the rest
                self.stop(f"a worker died: {exc!r}\n{traceback.format_exc().rstrip()}")
        thread = threading.Thread(target=guarded)
        self.threads.append(thread)
        return thread

    def register(self, *names: str) -> None:
        """The containers `names` are the batch's from here on, to be stopped
        when it is told to stop, and they are not started once it was: raises
        BatchStopping then. Called before whatever starts them, which may run
        for as long as it likes: what is registered stays so, whether the
        container is there yet or not, until release() says it was stopped.
        Every run either suite starts is registered first: so no run is started
        after a TERM or a Ctrl-C either."""
        with self._lock:
            self._refuse_starts()
            self._containers.update(names)

    def _refuse_starts(self) -> None:
        """BatchStopping where the batch was told to stop (cut_off): nothing
        more is started, not even a scenario's run after the one stopped.
        Under `_lock`, which the stopper takes before it stops anything."""
        if self.cut_off():
            raise BatchStopping

    def release(self, *names: str) -> None:
        """The containers `names`, which a stop confirmed gone, are no more the
        batch's to stop: left in the registry, a name nothing started any more
        (an idle worker's emulator, long gone) would be waited for at TERM to
        the deadline, found none. Only a name with a start under way at TERM
        stays. register() takes it back where the next scenario starts it."""
        with self._lock:
            self._containers.difference_update(names)

    def run_group(self, args: list[str], limit: float, **kwargs: Any) -> int:
        """process_group.Group(args, **kwargs).wait(limit): the command run as
        a process group of its own, which the batch stops when it is told to
        stop (stop_on_signals), as it is outside the batch's own group, where a
        terminal's Ctrl-C does not reach it. Raises BatchStopping, starting
        nothing, once the batch was told to stop (as register() does, which
        comes first: checked again here, under the lock, against a signal in
        between, whose stop of the groups would miss this one). Once wait() is
        done the group is the batch's no more, whether it was found empty or a
        member survived its KILL: kept, its number, free once that member ends,
        might be another's group by the time it is signalled."""
        with self._lock:
            self._refuse_starts()
            group = process_group.Group(args, **kwargs)
            self._groups.add(group)
        try:
            return group.wait(limit)
        finally:
            self._forget(group)

    def _forget(self, group: process_group.Group) -> None:
        """`group`, stopped, is the batch's to stop no more."""
        with self._lock:
            self._groups.discard(group)

    def _stop_groups(self) -> list[threading.Thread]:
        """Every run's group stopped (process_group.Group.stop), all together,
        and forgotten once its stop is done: the threads doing it, started."""
        def stop(group: process_group.Group) -> None:
            group.stop()
            self._forget(group)
        with self._lock:
            groups = list(self._groups)
        threads = [threading.Thread(target=stop, args=(group,), daemon=True) for group in groups]
        for thread in threads:
            thread.start()
        return threads

    def stop_containers(self, *names: str) -> bool:
        """emulator_harness.stop(*names), with the names released once it has
        confirmed them gone (it raises DockerSilent where it cannot: they
        stay). Whether any was there."""
        there = emulator_harness.stop(*names)
        self.release(*names)
        return there

    def stopped_in_slot(self, label: str, stop: Callable[[], object]) -> None:
        """`stop()`, the stop of a scenario's emulator inside its slot (the one
        step that must be made before the slot goes to another scenario), whose
        failure is said and stops the batch, since whatever Docker did not
        confirm gone may still be up: another scenario on that instance would
        start over it, and the slot is no longer one that is free. Never
        raised, so it may be a clean-up after a result. `label` says whose it was
        ("instance 3")."""
        try:
            stop()
        except Exception as exc:  # noqa: BLE001 - a clean-up never raises, whatever failed
            failed = str(exc) or repr(exc)
            if self.stopping.is_set():   # stop() says its reason only as the first: say this one
                with contextlib.suppress(Exception):
                    self.say(f"{label}: {failed}")
            self.stop(f"{label}: its emulator could not be stopped ({failed}); a scenario started on it "
                      "next would collide with it")

    @contextlib.contextmanager
    def guard(self) -> Iterator[None]:
        """Around the whole of what the main thread does of a batch or a prep:
        told to stop (TERM or Ctrl-C), it exits by the stopper, not on its own,
        however it ends - normally, with SystemExit, with any other exception, or
        with the BatchStopping a start it was making met - and so reports nothing,
        deletes nothing and ends no interpreter first. Without a stopper
        (stop_on_signals() not called) it changes nothing."""
        try:
            yield
        except BatchStopping:
            if not self._stopper:
                raise
            self.wait_to_be_stopped()
        except BaseException:
            self.defer_if_cut_off()
            raise
        else:
            self.defer_if_cut_off()

    def wait_to_be_stopped(self) -> None:
        """For the main thread that met BatchStopping, or reached the end of a
        batch that was told to stop: the thread that stops the batch exits the
        process (143 on TERM, 130 on Ctrl-C) once the containers are stopped, and nothing else
        may - not a report, a SystemExit, the interpreter's own shutdown least,
        which would end that daemon thread first."""
        self._left.wait()

    def defer_if_cut_off(self) -> bool:
        """wait_to_be_stopped() where the batch was told to stop, as the main
        thread does before it reports, raises SystemExit or removes what a run
        it was cut off would have made: whether it did. Where nothing stops the
        batch on a signal (no stopper) it does not wait, and a stopper that
        never came would be waited for for ever."""
        if self._stopper and self.cut_off():
            self.wait_to_be_stopped()
            return True
        return False

    def cut_off(self) -> bool:
        """Whether the batch was told to stop (TERM or Ctrl-C), as soon as the
        signal came (`terminated`, set by the handler: the stopper may be
        asleep yet; a Ctrl-C from a terminal ends the batch's own children with
        it, and a scenario may go on at once): what a scenario under way then
        writes is of its being cut off, so it writes no result, and starts
        nothing."""
        return self.terminated.is_set()

    def record(self, write: Callable[..., Any], *args: Any) -> bool:
        """`write(*args)`, a result written, unless the batch was told to stop
        (cut_off). The check and the write are under the lock that the stopper
        takes before it stops anything, so a result being written as the signal
        came is written whole first, and none after it: whether it was
        written."""
        with self._lock:
            if self.cut_off():
                return False
            write(*args)
        return True

    def stop_on_signals(self, stop_container: Callable[[str], object] | None = None,
                        grace: int | None = None) -> None:
        """TERM or a Ctrl-C (SIGNALS), alike, stops the batch wherever the main
        thread is - starting the workers, waiting for them, or in a prep's own
        run. The first signal is the one acted on; a second does nothing. No
        worker then takes another scenario, starts a container or records a
        result (record(), cut_off()): a scenario cut off has no result, and
        runs again with the next batch. Every container registered is stopped
        with `stop_container(name)` (by default the harness's, given `grace`
        seconds), all together, which says whether there was one to stop; from
        SETTLE seconds after, every RESTOP seconds, those for which there was
        none (a start under way as the signal came may bring one up at any
        time) or whose stop failed are stopped again - never one whose stop is
        still going, and none once a stop found it. Every run's process group
        (run_group()) is stopped with them, within TERM_WAIT plus KILL_WAIT.
        The process then exits with the signal's status (os._exit ends every
        thread) as soon as every container was found and every group stopped,
        else at the deadline, `grace` plus TERM_SLACK seconds: a container whose
        stop had not finished is left, and a name with no container ever (an
        API beside an emulator that has none) makes it the deadline.

        The deadline is tried for, not promised: a result being written holds
        the lock the stopper takes first (a write stuck on the disk delays the
        stops as long); saying "stopping on TERM" and flushing the output can
        block on a full pipe like any write; and a second Ctrl-C from a
        terminal also ends the stops' own `docker` calls, in its foreground
        group, which are then tried again each RESTOP.

        Called from the main thread, before any worker starts. The handler
        interrupts the main thread wherever it is - holding the registry's
        lock, say - so it only sets Events (which take only their own lock) and
        wakes a thread of its own, which does all of it and always reaches the
        exit, whatever fails on the way. That thread is a daemon, as a
        non-daemon one waiting for a signal that may never come would hold up
        every ordinary exit: the main thread waits for it instead, where one
        came (guard(), end())."""
        if threading.current_thread() is not threading.main_thread():
            raise RuntimeError("stop_on_signals installs a signal handler: call it from the main thread")
        grace = emulator_harness.STOP_GRACE if grace is None else grace
        # Not stop_containers(): at TERM a name stays registered even once stopped, as a start under
        # way for it may bring its container up after the stop, which the next try must find.
        stop_container = stop_container or (lambda name: emulator_harness.stop(name, grace=grace))
        told: list[int] = []
        wake = threading.Event()
        found: set[str] = set()      # those a stop found a container for
        going: set[str] = set()      # those a stop is still going for
        failed: set[str] = set()     # those a stop has failed for, said once

        def stopped(name: str) -> None:
            try:
                if stop_container(name):
                    with self._lock:
                        found.add(name)
            except Exception as exc:  # noqa: BLE001 - tried again each RESTOP, said once
                with self._lock:
                    first = name not in failed
                    failed.add(name)
                if first:
                    with contextlib.suppress(Exception):
                        self.say(f"batch: stopping {name} failed ({exc!r}); trying again")
            finally:
                with self._lock:
                    going.discard(name)

        def each(names: list[str]) -> list[threading.Thread]:
            with self._lock:
                going.update(names)
            threads = [threading.Thread(target=stopped, args=(name,), daemon=True) for name in names]
            for thread in threads:
                thread.start()
            return threads

        def stopper() -> None:
            wake.wait()
            began = time.monotonic()
            deadline = began + grace + TERM_SLACK
            try:
                # Under record()'s lock, which a result being written as the signal came holds: written
                # whole before anything is stopped.
                self.stop("told to stop", say=False)
                with contextlib.suppress(Exception):   # saying it must not keep the stops from being made
                    self.say(f"batch: stopping on {SIGNALS[told[0]]}")
                with self._lock:
                    names = sorted(self._containers)
                threads = each(names) + self._stop_groups()
                if names:   # nothing registered: nothing to wait for before looking again
                    time.sleep(max(0.0, min(began + SETTLE, deadline) - time.monotonic()))
                while True:   # from SETTLE on: what no stop has found yet, once a RESTOP, to the deadline
                    with self._lock:
                        pending = self._containers - found
                        names = sorted(pending - going)
                    threads += each(names)
                    left = deadline - time.monotonic()
                    if not pending or left <= 0:
                        break
                    time.sleep(min(RESTOP, left))
                for thread in threads:
                    thread.join(max(0.0, deadline - time.monotonic()))
            finally:   # the exit is always reached
                for stream in (sys.stdout, sys.stderr):
                    with contextlib.suppress(Exception):
                        stream.flush()   # on a full pipe this can block: the deadline's no longer holds then
                (self._leave or os._exit)(128 + told[0])
                self._left.set()   # not reached, but where a test's leave returns

        def handler(signum: int, _frame: Any) -> None:
            if not told:
                told.append(signum)
                self.terminated.set()
                wake.set()
        self._stopper = True
        threading.Thread(target=stopper, daemon=True).start()
        for number in SIGNALS:
            signal.signal(number, handler)

    def join(self) -> None:
        for thread in self.threads:
            thread.join()

    def end(self) -> None:
        """Once the batch has ended: SystemExit (exit 1) saying why, if it stopped
        early - unless it was told to stop, which exits by the stopper (143 on
        TERM, 130 on Ctrl-C)."""
        if self.defer_if_cut_off():
            return
        if self.why is not None:
            raise SystemExit(f"batch stopped before its end: {self.why}")

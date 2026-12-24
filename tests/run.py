#!/usr/bin/env python3
"""The unit tests, side by side: what `python3 -m unittest discover -s tests`
runs, in a fraction of the time.

    python3 tests/run.py               all of them
    python3 tests/run.py -j 4          on 4 processes (default: 2 per core, or as
                                       many as the memory free now holds, if
                                       fewer; on Windows, 61 at most)
    python3 tests/run.py autoflash.test_output autoflash.test_detect.EsphomeLoginTests
                                       those modules, classes or tests
    python3 tests/run.py espressif     one directory's tests: autoflash (the tool),
                                       repo (the repository's plumbing), ewelink,
                                       checks, espressif, beken - as tools/ is laid out
    python3 tests/run.py --shuffle     in a random order, to find a test that
                                       passes only after another (--seed N
                                       repeats one)
    python3 tests/run.py --timeout 30  each test stopped after 30 s (default 60)

Most of the tests' time is waiting - on timeouts, sockets, terminals - not
computing, so each test runs on its own in a pool of more processes than
there are cores, the longest first - as long as each took the last time, kept
in captures/.test-times.json. What a passing test prints is not
shown, as with unittest's --buffer; a failing one's is, with its traceback.
The workflows still run `python -m unittest discover -b -s tests`, under coverage.

The longest test takes about 10 s, so one still running after --timeout is
stuck: it is stopped, with where each of its threads was, and reported as an
error. A worker process that ends any other way - killed for want of memory,
say - ends the run, not 0, naming what ended it and the test it was running,
if any: a pool of multiprocessing's own waited for ever on the lock such a one
had held, so here each worker has a pipe of its own, and shares nothing with
the others.

Nothing a run starts outlives it: each worker process is a process group of
its own, as is each C build a test starts (tests/subprocesses.py), and every
group left at the end is killed, a stopped test's included - one whose ID
another process has since is left alone. The run ended by Ctrl-C, SIGTERM or
SIGHUP (an ssh session dropped) does this too; ended by SIGKILL, a worker
still running does it. On Windows, which has no process groups to kill them
by, only the workers end.

No test writes in your captures/: each process's tests have a folder of their
own in its place (AUTOFLASH_CAPTURES, records.CAPTURES), and a test that
leaves anything there fails, LEFT IN CAPTURES, saying what - as it would have
been left in yours, beside your devices' records.
"""

from __future__ import annotations

import argparse
import collections
import contextlib
import ctypes
import faulthandler
import io
import json
import multiprocessing
import os
import random
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from multiprocessing import connection
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
# As `python -m unittest discover -s tests` from the root: both importable -
# and tests.subprocesses under the one name the tests use, so loaded once.
sys.path[:0] = [path for path in (str(TESTS), str(ROOT)) if path not in sys.path]

from tests import subprocesses  # noqa: E402 - importable once ROOT is on the path
from tools.repo import memory_pressure  # noqa: E402

TIMES = ROOT / "captures" / ".test-times.json"   # private and Git-ignored, like all of captures/
# Classes whose tests share something of the whole computer's, so must not
# run at the same time as each other: each is run as one, on one process.
TOGETHER = {
    "test_awake.AwakeTests": "systemd's sleep inhibitors: one test takes a hold while another checks none is left",
}

# The most on Windows, whatever is asked: it waits for 63 things at once and
# no more (hear), and concurrent.futures keeps to 61 for that.
WINDOWS_WORKERS = 61

# The most memory one worker was seen to take, a C build it had started
# included: 562, 591 and 729 MB with zig's compiler in three whole runs on 4
# processes, 440 MB on its own. Each worker's memory and its children's (Pss
# in /proc/PID/smaps_rollup), added up ten times a second.
WORKER_MEMORY = 750 * 1024 * 1024


DUMPS: Path | None = None   # where a worker writes what it runs, and where a stuck test was
TIMEOUT = 60.0
CAPTURES: Path | None = None   # this worker's tests' captures/ (AUTOFLASH_CAPTURES)


def setup_path(dumps: str | None = None, timeout: float = TIMEOUT, captures: str | None = None, *,
               groups: str | None = None) -> None:
    global DUMPS, TIMEOUT, CAPTURES
    DUMPS, TIMEOUT = (Path(dumps) if dumps else None), timeout
    if captures:
        # Before the tool is imported: records.CAPTURES, and every path made
        # from it, is read as its module loads.
        CAPTURES = Path(captures) / str(os.getpid())
        CAPTURES.mkdir()
        os.environ["AUTOFLASH_CAPTURES"] = str(CAPTURES)
    if groups:
        os.environ[subprocesses.GROUPS] = groups
    if groups and hasattr(os, "setpgid"):
        # A group of its own, which what its tests start is in too (but a C
        # build, in one of its own, noted as well): all killed at the run's end.
        os.setpgid(0, 0)
        subprocesses.note_group(os.getpid())


def flatten(suite: unittest.TestSuite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test


def collect(names: list[str]) -> tuple[list[str], list[tuple[str, str]]]:
    """Each test's id, and each module that would not even load, with why."""
    loader = unittest.TestLoader()

    def load(name: str) -> unittest.TestSuite:
        # A directory under tests/ is discovered; anything else is a module, class
        # or test, as unittest names them (autoflash.test_plans).
        if (TESTS / name).is_dir():
            return loader.discover(str(TESTS / name), top_level_dir=str(TESTS))
        return loader.loadTestsFromName(name)

    suites = [(name, load(name)) for name in names] if names else [
        ("", loader.discover(str(TESTS), top_level_dir=str(TESTS)))]
    # A name that matches no test - tests.autoflash for autoflash, say - would
    # otherwise run nothing and say OK.
    broken = [(name, "matches no test: names are under tests/, as autoflash.test_plans")
              for name, suite in suites if name and not suite.countTestCases()]
    suite = unittest.TestSuite(suite for _, suite in suites)
    ids = []
    for test in flatten(suite):
        # A module that does not import comes back as a test that fails saying why.
        if type(test).__name__ == "_FailedTest":
            broken.append((test._testMethodName, str(getattr(test, "_exception", ""))))
        else:
            ids.append(test.id())
    return ids, broken


def run_one(test_id: str) -> tuple[str, int, list[tuple[str, str]], int, float]:
    """(id, tests run, [(kind, report)], skipped, seconds), from a worker process."""
    os.chdir(ROOT)
    started = time.monotonic()
    out = io.StringIO()
    # Still running after TIMEOUT: every thread's traceback into this process's
    # file, under the test's name, and the process ended - the run says which.
    dump = open(DUMPS / f"{os.getpid()}.txt", "w", encoding="utf-8") if DUMPS else None
    if dump:
        dump.write(test_id + "\n")
        dump.flush()
        faulthandler.dump_traceback_later(TIMEOUT, exit=True, file=dump)
    try:
        # What a test prints is in its report if it fails; never on the screen as well.
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            result = unittest.TextTestRunner(stream=out, verbosity=0, buffer=True).run(
                unittest.defaultTestLoader.loadTestsFromName(test_id))
    finally:
        if dump:
            faulthandler.cancel_dump_traceback_later()
            dump.close()
    problems = [("FAIL", text) for _, text in result.failures] + \
               [("ERROR", text) for _, text in result.errors] + \
               [("UNEXPECTED SUCCESS", "") for _ in result.unexpectedSuccesses]
    if left := left_in_captures():
        problems.append(("LEFT IN CAPTURES", f"{test_id} left {', '.join(left)} where the tool keeps what it records "
                         "- in your captures/, but for tests/run.py: write in a folder of the test's own "
                         "(tempfile), or remove what it makes"))
    if left := left_behind():
        problems.append(("LEFT BEHIND", f"{test_id} left the tool's screen state set: {left} - the next test "
                         "in this process draws otherwise (put it back: mock.patch.multiple(output._s, ...))"))
    return test_id, result.testsRun, problems, len(result.skipped), time.monotonic() - started


# What the tool's screen remembers between what it draws (tools/autoflash/output.py),
# kept from one test to the next in a worker process: a test that leaves one set
# changes how the next draws - seen, a blank row not drawn, now and then.
SCREEN_STATE = ("after_blank", "after_stage", "waited")


def left_behind() -> list[str]:
    """Those of SCREEN_STATE a test left set, cleared for the next test."""
    output = sys.modules.get("tools.autoflash.output")
    if output is None:
        return []
    left = [name for name in SCREEN_STATE if getattr(output._s, name)]
    for name in left:
        setattr(output._s, name, False)
    return left


def left_in_captures() -> list[str]:
    """What a test left in its worker's captures/, emptied for the next test."""
    if CAPTURES is None:
        return []
    left = sorted(path.relative_to(CAPTURES).as_posix() for path in CAPTURES.rglob("*") if not path.is_dir())
    for path in CAPTURES.iterdir():
        shutil.rmtree(path) if path.is_dir() and not path.is_symlink() else path.unlink()
    return left[:5] + [f"and {len(left) - 5} more"] * (len(left) > 5)


def load_times() -> dict[str, float]:
    try:
        return {str(k): float(v) for k, v in json.loads(TIMES.read_text(encoding="utf-8")).items()}
    except (OSError, ValueError, AttributeError):
        return {}


def end_with_the_run(groups: Path) -> None:
    """Once the run's own process has gone, however it ended - by SIGKILL it
    stops nothing - this worker ended, with all the run started."""
    multiprocessing.parent_process().join()
    try:
        if not subprocesses.WINDOWS:
            import fcntl
            # One worker at a time, let go as it ends: two could end each other with builds still left.
            fcntl.flock(os.open(groups, os.O_RDONLY), fcntl.LOCK_EX)
        subprocesses.kill_groups(groups)   # this process's own the last
    finally:
        os._exit(1)


def work(tasks: connection.Connection, dumps: str, timeout: float, captures: str, groups: str) -> None:
    """A worker process: each test named on `tasks` run, its result sent back."""
    setup_path(dumps, timeout, captures, groups=groups)
    ending = threading.Thread(target=end_with_the_run, args=(Path(groups),), daemon=True)
    ending.start()
    while True:
        try:
            task = tasks.recv()
        except (EOFError, OSError):
            break
        result = run_one(task)
        try:
            tasks.send(result)
        except OSError:
            break
    ending.join()   # the run has gone: this process is ended there, once all is killed


class Worker:
    """A process running one test at a time (work), and the test it has."""

    def __init__(self, dumps: str, timeout: float, captures: str, groups: str):
        # Started afresh, not forked from this process, which has imported the
        # tool already - with your captures/ as records.CAPTURES.
        context = multiprocessing.get_context("spawn")
        self.pipe, theirs = context.Pipe()
        self.process = context.Process(target=work, args=(theirs, dumps, timeout, captures, groups), daemon=True)
        self.process.start()
        theirs.close()   # its own end the only one, so the pipe ends with it
        self.task: str | None = None

    def give(self, tasks: collections.deque[str]) -> None:
        self.task = tasks.popleft() if tasks else None
        if self.task is not None:
            with contextlib.suppress(OSError):   # ended just now: found so when next heard
                self.pipe.send(self.task)

    def how_it_ended(self) -> str:
        self.process.join(timeout=5)
        code = self.process.exitcode
        if code is None:
            return "it closed its pipe to the run"
        if code >= 0:
            return f"it ended by itself, with exit status {code}"
        name = next((each.name for each in signal.Signals if each == -code), f"signal {-code}")
        return f"killed by {name}" + (
            " - by the system, short of memory, if nobody did: -j N runs fewer at once" if name == "SIGKILL" else "")


def hear(workers: list[Worker]) -> tuple[list[tuple[Worker, tuple]], list[Worker]]:
    """The results that came in, waited for a second at most, and the workers that have ended."""
    # A process a test left running can hold its worker's pipe open, so each
    # is looked at too - first, so what one sent before it ended is still read.
    # (Only one killed part way through sending, a process it had forked still
    # running, would hold recv up until that ended.)
    ended = [worker for worker in workers if worker.process.exitcode is not None]
    ready = connection.wait([worker.pipe for worker in workers], timeout=0 if ended else 1)
    results = []
    for worker in workers:
        if worker.pipe in ready:
            try:
                results.append((worker, worker.pipe.recv()))
            except (EOFError, OSError):
                if worker not in ended:
                    ended.append(worker)
    heard = [worker for worker, _ in results]
    return results, [worker for worker in ended if worker not in heard]


def stopped_at(dumps: Path) -> dict[str, str]:
    """Each test stopped at the time limit, and where its threads were."""
    where = {}
    for dump in dumps.glob("*.txt"):
        name, _, traceback = dump.read_text(encoding="utf-8", errors="replace").partition("\n")
        if traceback.strip():
            where[name] = traceback
    return where


def last_begun(dumps: Path, worker: Worker) -> str:
    """The last test `worker` began (run_one writes its name first), "" where it began none."""
    try:
        return (dumps / f"{worker.process.pid}.txt").read_text(encoding="utf-8", errors="replace").partition("\n")[0]
    except FileNotFoundError:
        return ""


def stuck(waiting: list[str], where: dict[str, str], timeout: float) -> list[tuple[str, str, str]]:
    """Each test with no result: where its threads were when it was stopped."""
    return [("ERROR", test_id, f"Still running after {timeout:g} s: stopped. Where each thread was:\n\n"
             + where.get(test_id, "(not known: its process ended without saying)\n")) for test_id in waiting]


class MemoryStatus(ctypes.Structure):
    """Windows' MEMORYSTATUSEX."""
    _fields_ = [("length", ctypes.c_uint32), ("load", ctypes.c_uint32),
                *((name, ctypes.c_uint64) for name in ("total", "available", "total_page_file", "available_page_file",
                                                       "total_virtual", "available_virtual", "available_extended"))]


def free_memory() -> int | None:
    """About the bytes of memory programs can still take; None where that
    cannot be told. The computer's: a container's own limit is not read."""
    try:
        if sys.platform == "darwin":
            said = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=10).stdout
            page = int(re.search(r"page size of (\d+) bytes", said)[1])
            return page * sum(int(re.search(rf"^Pages {kind}:\s+(\d+)", said, re.M)[1])
                              for kind in ("free", "inactive", "speculative"))
        if sys.platform == "win32":
            status = MemoryStatus(length=ctypes.sizeof(MemoryStatus))
            return status.available if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)) else None
        return memory_pressure.memory_now()[0] * 1024
    except (OSError, subprocess.SubprocessError, AttributeError, TypeError, ValueError):
        return None


def default_jobs() -> int:
    """Two workers a core, or as many as the memory free now holds, if fewer."""
    jobs, free = 2 * (os.cpu_count() or 2), free_memory()
    return jobs if free is None else max(1, min(jobs, free // WORKER_MEMORY))


def ended_as_by_ctrl_c() -> dict[int, object]:
    """SIGTERM and SIGHUP (an ssh session dropped) made SystemExit, as Ctrl-C
    is KeyboardInterrupt, so the run's end still kills what it started:
    their handlers before, to put back. One ignored (nohup) stays ignored."""
    if threading.current_thread() is not threading.main_thread():
        return {}

    def ended(number, _frame):
        raise SystemExit(128 + number)
    numbers = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]
    return {number: signal.signal(number, ended) for number in numbers if signal.getsignal(number) != signal.SIG_IGN}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("-j", "--jobs", type=int, default=default_jobs(),
                        help="processes to run them on (default now: %(default)s; on Windows, 61 at most)")
    parser.add_argument("--shuffle", action="store_true", help="in a random order")
    parser.add_argument("--seed", type=int, help="that random order again")
    parser.add_argument("--timeout", type=float, default=TIMEOUT, help="seconds before a test is stopped")
    parser.add_argument("names", nargs="*", help="modules, classes or tests, as unittest names them")
    args = parser.parse_args(argv)
    if args.jobs < 1:
        parser.error("-j: at least 1")
    if sys.platform == "win32":
        args.jobs = min(args.jobs, WINDOWS_WORKERS)
    setup_path()
    os.chdir(ROOT)
    started = time.monotonic()
    ids, broken = collect(args.names)
    together = [name for name in TOGETHER if any(test_id.startswith(name + ".") for test_id in ids)]
    tasks = together + [test_id for test_id in ids if test_id.rsplit(".", 1)[0] not in TOGETHER]
    # The longest first, so none is left to start at the end; one not timed
    # yet as if long, and a class kept together is one long task.
    times = load_times()
    tasks.sort(key=lambda task: -times.get(task, 60.0 if task in together else 1.0))
    if args.shuffle or args.seed is not None:
        seed = args.seed if args.seed is not None else random.randrange(1 << 32)
        random.Random(seed).shuffle(tasks)
        print(f"In a random order: --seed {seed} runs it again.")
    ran = skipped = 0
    problems: list[tuple[str, str, str]] = [("ERROR", f"{name} (would not load)", why) for name, why in broken]
    dumps = tempfile.mkdtemp(prefix="autoflash-tests-")
    captures = tempfile.mkdtemp(prefix="autoflash-tests-captures-")
    groups = tempfile.mkdtemp(prefix="autoflash-tests-groups-")
    waiting = list(tasks)
    queue = collections.deque(tasks)
    workers: list[Worker] = []
    put_back = ended_as_by_ctrl_c()

    def start() -> None:
        workers.append(Worker(dumps, args.timeout, captures, groups))
        workers[-1].give(queue)
    try:
        for _ in range(args.jobs):
            start()
        heard = time.monotonic()
        while waiting:
            results, ended = hear(workers)
            for worker, (test_id, count, found, skips, seconds) in results:
                heard = time.monotonic()
                waiting.remove(test_id)
                times[test_id] = round(seconds, 3)
                ran += count
                skipped += skips
                problems += [(kind, test_id, text) for kind, text in found]
                print("." if not found else "F", end="", flush=True)
                worker.give(queue)
            where = stopped_at(Path(dumps)) if ended else {}
            lost = [worker for worker in ended if worker.task not in where]
            for worker in ended:
                if worker not in lost:   # its test was stuck: another worker takes its place
                    problems += stuck([worker.task], where, args.timeout)
                    print("T", end="", flush=True)
                    waiting.remove(worker.task)
                    heard = time.monotonic()
                    workers.remove(worker)
                    start()
            for worker in lost:
                if worker.task != last_begun(Path(dumps), worker):
                    worker.task = None   # given it as it ended: not run, so not to blame
            if lost:
                left = len(waiting) - sum(worker.task is not None for worker in lost)
                problems += [("ERROR", worker.task or "(a worker with no test)",
                              f"Its process ended {'before the test did' if worker.task else 'between tests'}: "
                              f"{worker.how_it_ended()}.\n"
                              f"The run ended there, with no result from {left} more.") for worker in lost]
                print("X" * len(lost), end="")
                break
            # A stuck test's process is ended at --timeout: no answer after that is coming.
            if time.monotonic() - heard > args.timeout + 15:
                problems += stuck(waiting, stopped_at(Path(dumps)), args.timeout)
                print("T" * len(waiting), end="")
                break
    finally:
        # Workers, and what they started: a stopped test's build, a child left running.
        for worker in workers:
            worker.process.kill()
        subprocesses.kill_groups(Path(groups))
        for worker in workers:
            worker.process.join(timeout=5)
        shutil.rmtree(groups, ignore_errors=True)
        shutil.rmtree(dumps, ignore_errors=True)
        shutil.rmtree(captures, ignore_errors=True)
        for number, handler in put_back.items():
            if handler is not None:   # None: set outside Python, so not one it can put back
                signal.signal(number, handler)
    print()
    try:
        TIMES.parent.mkdir(exist_ok=True)
        TIMES.write_text(json.dumps(times, indent=0, sort_keys=True), encoding="utf-8")
    except OSError:
        pass  # only an order for next time
    for kind, test_id, text in sorted(problems, key=lambda p: p[1]):
        print("=" * 70, f"{kind}: {test_id}", "-" * 70, text, sep="\n")
    print("-" * 70)
    print(f"Ran {ran} tests in {time.monotonic() - started:.3f}s on {args.jobs} processes\n")
    failures = sum(kind == "FAIL" for kind, _, _ in problems)
    errors = len(problems) - failures
    if problems:
        print(f"FAILED (failures={failures}, errors={errors}" + (f", skipped={skipped})" if skipped else ")"))
        return 1
    print("OK" + (f" (skipped={skipped})" if skipped else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())

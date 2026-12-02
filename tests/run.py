#!/usr/bin/env python3
"""The unit tests, side by side: what `python3 -m unittest discover -s tests`
runs, in a fraction of the time.

    python3 tests/run.py               all of them
    python3 tests/run.py -j 4          on 4 processes (default: 2 per core)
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
stuck: it is stopped, with where each of its threads was, reported as an
error, and the run ends there rather than waiting for ever.

Nothing a run starts outlives it: each worker process is a process group of
its own, as is each C build a test starts (tests/subprocesses.py), and every
group left at the end is killed, a stopped test's included - one whose ID
another process has since is left alone. The run ended by Ctrl-C, SIGTERM or
SIGHUP (an ssh session dropped) does this too; only SIGKILL leaves them
running, as does Windows, which has no process groups to kill them by.

No test writes in your captures/: each process's tests have a folder of their
own in its place (AUTOFLASH_CAPTURES, records.CAPTURES), and a test that
leaves anything there fails, LEFT IN CAPTURES, saying what - as it would have
been left in yours, beside your devices' records.
"""

from __future__ import annotations

import argparse
import contextlib
import faulthandler
import functools
import io
import json
import multiprocessing
import os
import random
import shutil
import signal
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

TESTS = Path(__file__).resolve().parent
ROOT = TESTS.parent
# As `python -m unittest discover -s tests` from the root: both importable -
# and tests.subprocesses under the one name the tests use, so loaded once.
sys.path[:0] = [path for path in (str(TESTS), str(ROOT)) if path not in sys.path]

from tests import subprocesses  # noqa: E402 - importable once ROOT is on the path

TIMES = ROOT / "captures" / ".test-times.json"   # private and Git-ignored, like all of captures/
# Classes whose tests share something of the whole computer's, so must not
# run at the same time as each other: each is run as one, on one process.
TOGETHER = {
    "test_awake.AwakeTests": "systemd's sleep inhibitors: one test takes a hold while another checks none is left",
}


DUMPS: Path | None = None   # where a worker writes what it runs, and where a stuck test was
TIMEOUT = 60.0
CAPTURES: Path | None = None   # this worker's tests' captures/ (AUTOFLASH_CAPTURES)


def setup_path(dumps: str | None = None, timeout: float = TIMEOUT, captures: str | None = None, *,
               groups: bool = False) -> None:
    global DUMPS, TIMEOUT, CAPTURES
    DUMPS, TIMEOUT = (Path(dumps) if dumps else None), timeout
    if captures:
        # Before the tool is imported: records.CAPTURES, and every path made
        # from it, is read as its module loads.
        CAPTURES = Path(captures) / str(os.getpid())
        CAPTURES.mkdir()
        os.environ["AUTOFLASH_CAPTURES"] = str(CAPTURES)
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


def stuck(waiting: list[str], dumps: Path, timeout: float) -> list[tuple[str, str, str]]:
    """Each test with no result: where its threads were when it was stopped."""
    where: dict[str, str] = {}
    for dump in dumps.glob("*.txt"):
        name, _, traceback = dump.read_text(encoding="utf-8", errors="replace").partition("\n")
        if traceback.strip():
            where[name] = traceback
    return [("ERROR", test_id, f"Still running after {timeout:g} s: stopped. Where each thread was:\n\n"
             + where.get(test_id, "(not known: its process ended without saying)\n")) for test_id in waiting]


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
    parser.add_argument("-j", "--jobs", type=int, default=2 * (os.cpu_count() or 2))
    parser.add_argument("--shuffle", action="store_true", help="in a random order")
    parser.add_argument("--seed", type=int, help="that random order again")
    parser.add_argument("--timeout", type=float, default=TIMEOUT, help="seconds before a test is stopped")
    parser.add_argument("names", nargs="*", help="modules, classes or tests, as unittest names them")
    args = parser.parse_args(argv)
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
    os.environ[subprocesses.GROUPS] = groups   # before the workers start: they are given this environment
    waiting = list(tasks)
    put_back = ended_as_by_ctrl_c()
    try:
        # Each worker started afresh, not forked from this process, which has
        # imported the tool already - with your captures/ as records.CAPTURES.
        with multiprocessing.get_context("spawn").Pool(args.jobs, initializer=functools.partial(setup_path, groups=True),
                                                       initargs=(dumps, args.timeout, captures)) as pool:
            results = pool.imap_unordered(run_one, tasks)
            for _ in tasks:
                try:
                    # A stuck test's process is ended at --timeout: no answer after that is coming.
                    test_id, count, found, skips, seconds = results.next(timeout=args.timeout + 15)
                except multiprocessing.TimeoutError:
                    problems += stuck(waiting, Path(dumps), args.timeout)
                    print("T" * len(waiting), end="")
                    pool.terminate()
                    break
                waiting.remove(test_id)
                times[test_id] = round(seconds, 3)
                ran += count
                skipped += skips
                problems += [(kind, test_id, text) for kind, text in found]
                print("." if not found else "F", end="", flush=True)
    finally:
        # Workers, and what they started: a stopped test's build, a child left running.
        subprocesses.kill_groups(Path(groups))
        del os.environ[subprocesses.GROUPS]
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

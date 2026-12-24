"""Programs the tests start that start others in turn - zig's C compiler -
stopped whole, and zig's cache kept to one checkout.

Two runs of the tests at once, from two checkouts, were seen to hang their
builds: zig processes waited in a futex for hours, the processes they had
started ended but never reaped; each test was stopped at tests/run.py's
limit, and the zig processes were left behind. The two shared zig's one
cache for the whole computer (~/.cache/zig), but two runs sharing one did
not hang when tried again: the cause is not proven, and the cache of each
checkout's own below need not be what prevents it. What holds whatever it
is, is the stop: a build still running after its time-out is stopped, with
all it started (run_whole, kill_groups). Each checkout keeps a cache of its
own (ZIG_TESTS, use_zig_cache), kept between runs, as two checkouts need
share nothing - but two runs in the same checkout share it: an empty cache
costs a run some 20 s while zig builds its own libraries, and more on a busy
machine, so a tree sent to one has it filled first (tests/fill_zig_cache.py).

A build is run in a process group of its own (run_whole): stopped after a
time-out below a test's limit, with everything it started, and its test
failed naming it, while the test's process lives on. Its output goes to
files, not pipes, so nothing it started that kept them open, or left its
group, holds the test up. tests/run.py notes each group its run makes - each
worker's, each build's, with when its leader started - in the folder named
by GROUPS, and kills every one left at its end (kill_groups): nothing a run
started outlives it, however its tests were stopped, short of a process that
left its group (setsid). Where the run itself is killed, a worker still
running does this.

On Windows, which has no process groups as POSIX has them, a build is
stopped with its tree of processes (taskkill /T), but no group is noted: a
worker ended at a run's end leaves what it started running.
"""

from __future__ import annotations

import locale
import os
import signal
import subprocess
import tempfile
import time
from pathlib import Path

ZIG_CACHE = "ZIG_GLOBAL_CACHE_DIR"   # zig cc builds in no project, so keeps nothing in ZIG_LOCAL_CACHE_DIR
# Git-ignored. Kept, though not known to prevent the hang, for isolation (two
# checkouts share nothing) and speed (zig's libraries built once, not each run).
ZIG_TESTS = Path(__file__).resolve().parents[1] / ".cache" / "zig-tests"
# A folder: a file named by each process group's ID, holding when its leader
# started (started), from when it is made until the run's end.
GROUPS = "AUTOFLASH_TEST_GROUPS"
WINDOWS = os.name == "nt"
# Seconds a killed build is waited for: it was sent SIGKILL, so ends at once.
REAPED = 5.0
# Where Linux says when a process started (started); elsewhere, ps.
PROC = Path("/proc")


def use_zig_cache() -> None:
    """ZIG_GLOBAL_CACHE_DIR set to this checkout's ZIG_TESTS, made if missing,
    for what this process and those it starts build - unless you set it."""
    if not os.environ.get(ZIG_CACHE):
        ZIG_TESTS.mkdir(parents=True, exist_ok=True)
        os.environ[ZIG_CACHE] = str(ZIG_TESTS)


def ps(field: str, pid: int) -> str:
    """`field` of process `pid` as ps says it (`ps -o FIELD=`), "" where
    there is no such process."""
    return subprocess.run(["ps", "-o", f"{field}=", "-p", str(pid)], capture_output=True, text=True,
                          env={**os.environ, "LC_ALL": "C"}).stdout.strip()


def started(pid: int) -> str | None:
    """When process `pid` started, as the system says it - which, with its
    ID, tells it from a later process given the same ID; None where there is
    no such process (a zombie not yet reaped is one)."""
    try:
        with open(PROC / str(pid) / "stat", encoding="utf-8", errors="replace") as stat:   # Linux
            return stat.read().rpartition(")")[2].split()[19]   # field 22, starttime: 20th after the name
    except OSError:
        if (PROC / "self" / "stat").exists():
            return None
    return ps("lstart", pid) or None   # macOS, the BSDs: no /proc


def alive(pid: int) -> bool:
    """Whether process `pid` runs, read from /proc (Linux): a zombie, ended
    but not yet reaped, does not; one reparented to init is reaped by it."""
    try:
        stat = (PROC / str(pid) / "stat").read_text(encoding="utf-8", errors="replace")
    except FileNotFoundError:
        return False
    return stat.rpartition(")")[2].split()[0] != "Z"   # the state, after the name (which may hold spaces)


def note_group(group: int) -> Path | None:
    """`group`, whose leader process has its ID, noted with when that started
    for tests/run.py to kill at its end, where it runs these tests; kept to
    the end, as killing a group that has ended does nothing."""
    if WINDOWS or not (folder := os.environ.get(GROUPS)) or (start := started(group)) is None:
        return None
    mark = Path(folder) / str(group)
    # Whole or not at all: kill_groups reads only names of digits, never one half written.
    written = mark.with_name(f".{group}.{os.getpid()}")
    written.write_text(start, encoding="utf-8")
    os.replace(written, mark)
    return mark


def kill_group(group: int, start: str) -> bool:
    """Process group `group` killed, whatever is left of it, if it is still
    the one whose leader started at `start`: whether it was. With its leader
    gone, a group still under its ID is the one it led - an ID is never given
    to a new process while a group has it - and is killed; with a process of
    that ID started at another time, it is another's since, and left alone.
    That an ID is not given while a group has it is what the Linux kernel
    does (and POSIX asks of fork); on macOS it is reasoned from that, not
    tried. What this cannot tell: a group that ended whole, its ID since
    another's, whose leader has ended too and left children."""
    now = started(group)
    if now is not None and now != start:
        return False
    try:
        os.killpg(group, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        pass   # gone already
    return True


def kill_groups(folder: Path) -> list[int]:
    """Every process group noted in `folder` killed, whatever is left of it,
    those since another's left alone: the IDs of those killed. This process's
    own, where it is a worker, is killed once no other is left, with those
    noted meanwhile by one not yet killed."""
    itself, killed = folder / str(os.getpid()), {}

    def kill(mark: Path) -> None:
        killed[int(mark.name)] = kill_group(int(mark.name), mark.read_text(encoding="utf-8"))
    while left := [mark for mark in folder.iterdir()
                   if mark.name.isdigit() and mark != itself and int(mark.name) not in killed]:
        for mark in left:
            kill(mark)
    if itself.exists():
        kill(itself)
    return [group for group, was in killed.items() if was]


def kill_tree(process: subprocess.Popen) -> None:
    """`process`, started in a group of its own and not yet waited for (so
    its ID is still its own), killed with everything it started still in
    its group - on Windows, still its descendant."""
    if WINDOWS:
        subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True)
    else:
        try:
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
    process.kill()


def ended_within(pid: int, seconds: float = 5.0) -> bool:
    """Whether process `pid` has ended within `seconds` (a zombie not yet reaped has): for the tests of this."""
    end = time.monotonic() + seconds
    while True:
        if WINDOWS:
            listed = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"], capture_output=True,
                                    text=True).stdout
            state = "" if f'"{pid}"' not in listed else "R"
        else:
            state = ps("stat", pid)
        if not state or state.startswith("Z"):
            return True
        if time.monotonic() > end:
            return False
        time.sleep(0.05)


def run_whole(command: list[str], timeout: float, what: str) -> subprocess.CompletedProcess:
    """`command` run, its output captured as text, in a process group of its
    own: still running after `timeout` seconds, it is killed with everything
    it started (kill_tree), and AssertionError names `what` - its test fails,
    the test's process carries on. Its output goes to files: a process it
    started that keeps them open holds up nothing."""
    encoding = locale.getpreferredencoding(False)
    with tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        def said(file) -> str:
            file.seek(0)
            return file.read().decode(encoding, errors="replace")
        process = subprocess.Popen(command, stdout=out, stderr=err, start_new_session=True)
        # Should the run end between these two lines, the build's group goes
        # unnoted, and what it started is left running: a window of moments.
        note_group(process.pid)
        try:
            process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            kill_tree(process)
            try:
                process.wait(timeout=REAPED)
            except subprocess.TimeoutExpired:
                pass   # said all the same
            errors = said(err)
            raise AssertionError(f"{what}: still running after {timeout:g} s, stopped with everything it started"
                                 + (f"; it said:\n{errors[-2000:]}" if errors else "")) from None
        return subprocess.CompletedProcess(command, process.returncode, said(out), said(err))

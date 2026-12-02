#!/usr/bin/env python3
"""Wait until something is done - a process gone, a file there, a line in a
log - for at most --timeout seconds, here or on a test machine over ssh.

    tools/repo/wait_until.py --timeout S [--every S] gone --pid N [--pid N...]
    tools/repo/wait_until.py --timeout S [--every S] gone --match REGEX
    tools/repo/wait_until.py --timeout S [--every S] exists FILE
    tools/repo/wait_until.py --timeout S [--every S] line FILE REGEX [--while-pid N | --while-match REGEX]

`gone` waits until each process named is gone (a zombie counts as gone): by
PID, or every process whose command line REGEX (Python's) is found in, but
this one and its ancestors - the shell ssh or an assistant runs it in, whose
command line holds REGEX too - and other runs of wait_until, so that two
waits on one REGEX do not wait for each other. Any other process holding
REGEX as text still counts, such as the shell another wait was started in
(`ssh HOST '... wait_until.py ... gone --match REGEX'`, from elsewhere). A `pgrep -f` in a shell loop finds its own shell and
never ends (tools/repo/self_matching.py). `exists` waits for FILE, such
as the .exit file remote_tree.py's `run` writes when its command ends.
`line` waits for a line of FILE that REGEX is found in, and prints it; FILE
may not be there yet, and is read from its start again if it shrinks. With
--while-pid or --while-match it gives up once those processes are gone
without the line - at its first look too: with nothing matching then, it
reads FILE once and exits (3 if the line is not there), so start what it
waits while before it.

Exit status: 0 done, 1 timed out, 2 a wrong command line (or a REGEX taking
more than a second on one line: one that backtracks without end), 3 (line)
the processes it waited while were gone without the line. On a time-out it says
on stderr what it was still waiting for.

For a suite on a test machine, in a tree remote_tree.py sent there:

    ssh HOST 'python3 ~/autoflash-trees/NAME/tools/repo/wait_until.py --timeout 3600 \\
        exists ~/autoflash-trees/NAME.runs/WHEN-PID.log.exit'

Python's standard library only, Python 3.10 or newer; reads processes with
ps, as Linux and macOS both have it: without ps, `gone` and --while-pid or
--while-match exit 2 at once. Waiting in Python on a probe of its own (a
device answering) is tools/checks/waits.py's wait_until instead.
"""

from __future__ import annotations

import argparse
import math
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from dataclasses import dataclass

DONE, TIMED_OUT, USAGE, ENDED_WITHOUT = 0, 1, 2, 3
# On a time-out, how many processes still running are named, and how much of
# each one's command line.
SHOWN_PROCESSES, SHOWN = 5, 160
# How long one regular expression may take on one line: one that backtracks
# without end, such as (a+)+$ on a long run of a's, would hang the wait.
SEARCH_SECONDS = 1.0


class TooSlow(Exception):
    """A regular expression took longer than it may on one line."""


def searched(pattern: re.Pattern, text: str, seconds: float = SEARCH_SECONDS) -> bool:
    """Whether `pattern` is found in `text`, given at most `seconds`, or
    TooSlow: bounded by a timer signal where there is one (the main thread,
    on Linux and macOS), elsewhere by a Python of its own, stopped at the
    limit."""
    seconds = max(seconds, 0.001)   # 0 would be no limit to setitimer
    if hasattr(signal, "setitimer") and threading.current_thread() is threading.main_thread():
        # The timer may go off once the search is done - before it is
        # cleared, or while it is: `armed` makes that a no-op, so neither the
        # answer nor the handler put back is lost.
        armed = True

        def stop(*_):
            if armed:
                raise TooSlow
        before = signal.signal(signal.SIGALRM, stop)
        try:
            signal.setitimer(signal.ITIMER_REAL, seconds)
            found = pattern.search(text) is not None
            armed = False
            return found
        finally:
            armed = False
            signal.setitimer(signal.ITIMER_REAL, 0)
            # None: the handler before was set outside Python; the default is
            # what there is to put back.
            signal.signal(signal.SIGALRM, signal.SIG_DFL if before is None else before)
    try:
        done = subprocess.run([sys.executable, "-I", "-c", "import re, sys; sys.exit(0 if re.search(sys.argv[1], "
                               "sys.stdin.read(), int(sys.argv[2])) else 1)", pattern.pattern, str(pattern.flags)],
                              input=text, text=True, encoding="utf-8", errors="replace", capture_output=True,
                              timeout=seconds + 5)
    except subprocess.TimeoutExpired:
        raise TooSlow from None
    if done.returncode not in (0, 1):
        raise TooSlow
    return done.returncode == 0


@dataclass
class Process:
    pid: int
    parent: int
    state: str
    command: str


def processes() -> list[Process]:
    """Every process but the ps listing them; ps -ww so that no command line
    is cut short."""
    listing = subprocess.Popen(["ps", "-A", "-ww", "-o", "pid=", "-o", "ppid=", "-o", "stat=", "-o", "args="],
                               stdout=subprocess.PIPE, text=True, errors="replace")
    out, _ = listing.communicate()
    found = []
    for row in out.splitlines():
        fields = row.split(None, 3)
        if len(fields) >= 3 and fields[0].isdigit() and int(fields[0]) != listing.pid:
            found.append(Process(int(fields[0]), int(fields[1]), fields[2], fields[3] if len(fields) > 3 else ""))
    return found


def ancestry(listed: list[Process], pid: int) -> set[int]:
    """`pid` and every process it descends from."""
    parents = {process.pid: process.parent for process in listed}
    seen = set()
    while pid and pid not in seen:
        seen.add(pid)
        pid = parents.get(pid, 0)
    return seen


def a_wait(command: str) -> bool:
    """Whether a command line is a run of this tool: its program is
    wait_until.py, or a Python's whose script or module (its options before
    it passed over) is."""
    words = command.split()
    if not words:
        return False
    if words[0].rsplit("/", 1)[-1] == "wait_until.py":
        return True
    if not re.fullmatch(r"python[\d.]*", words[0].rsplit("/", 1)[-1]):
        return False
    for at in range(1, len(words)):
        if words[at - 1] == "-m":
            return words[at].rsplit(".", 1)[-1] == "wait_until"
        if not words[at].startswith("-"):
            return words[at].rsplit("/", 1)[-1] == "wait_until.py"
    return False


def alive(pids: list[int], match: str | None) -> list[Process]:
    """Those of `pids` still running, zombies aside; or the processes whose
    command line `match` is found in, but this one, its ancestors and every
    other run of this tool - whose command line holds its REGEX, so that two
    waits on one REGEX would each wait for the other."""
    listed = processes()
    running = [process for process in listed if not process.state.startswith("Z")]
    if match is not None:
        mine, pattern = ancestry(listed, os.getpid()), re.compile(match)
        return [process for process in running if process.pid not in mine and not a_wait(process.command)
                and searched(pattern, process.command)]
    return [process for process in running if process.pid in pids]


class LineReader:
    """The lines of a file as they are written, from its start."""

    def __init__(self, path: str):
        self.path, self.offset, self.partial = path, 0, b""

    def new_lines(self, final: bool = False) -> list[str]:
        try:
            with open(self.path, "rb") as file:
                if os.fstat(file.fileno()).st_size < self.offset:
                    self.offset, self.partial = 0, b""
                file.seek(self.offset)
                data = file.read()
        except FileNotFoundError:
            return []
        self.offset += len(data)
        *whole, self.partial = (self.partial + data).split(b"\n")
        if final and self.partial:
            whole, self.partial = [*whole, self.partial], b""
        return [line.decode("utf-8", "replace").rstrip("\r") for line in whole]


def parser() -> argparse.ArgumentParser:
    parse = argparse.ArgumentParser(prog="wait_until.py", description=__doc__,
                                    formatter_class=argparse.RawDescriptionHelpFormatter)
    parse.add_argument("--timeout", type=float, required=True, help="seconds at most: nothing waits for ever")
    parse.add_argument("--every", type=float, default=5.0, help="seconds between looks (5)")
    what = parse.add_subparsers(dest="what", required=True)
    gone = what.add_parser("gone", help="until processes are gone")
    which = gone.add_mutually_exclusive_group(required=True)
    which.add_argument("--pid", type=int, action="append", help="a process's PID (again for more)")
    which.add_argument("--match", help="a regular expression found in their command lines")
    exists = what.add_parser("exists", help="until a file is there")
    exists.add_argument("file")
    line = what.add_parser("line", help="until a line of a file matches")
    line.add_argument("file")
    line.add_argument("regex")
    still = line.add_mutually_exclusive_group()
    still.add_argument("--while-pid", type=int, action="append", help="give up once this process is gone")
    still.add_argument("--while-match", help="give up once no process's command line matches")
    return parse


def regex(parse: argparse.ArgumentParser, text: str | None) -> None:
    if text is not None:
        try:
            re.compile(text)
        except re.error as error:
            parse.error(f"{text!r} is no regular expression: {error}")


def main(argv: list[str] | None = None) -> int:
    parse = parser()
    args = parse.parse_args(argv)
    if (args.what == "gone" or args.what == "line" and (args.while_pid or args.while_match is not None)) and (
            shutil.which("ps") is None):
        print("wait_until: no ps on this machine's PATH, which it reads processes with", file=sys.stderr)
        return USAGE
    if not (math.isfinite(args.timeout) and math.isfinite(args.every)) or args.timeout < 0 or args.every <= 0:
        parse.error("--timeout and --every are seconds, finite: --every more than 0")
    regex(parse, getattr(args, "match", None) or getattr(args, "while_match", None))
    wanted, reader = None, None
    if args.what == "line":
        regex(parse, args.regex)
        wanted, reader = re.compile(args.regex), LineReader(args.file)
    watched = (args.pid, args.match) if args.what == "gone" else (
        (args.while_pid or [], args.while_match) if args.what == "line" else ([], None))
    try:
        return wait(args, watched, wanted, reader)
    except TooSlow:
        print(f"wait_until: a regular expression took more than {SEARCH_SECONDS:g} s on one line; write one "
              f"that cannot backtrack without end", file=sys.stderr)
        return USAGE


def wait(args: argparse.Namespace, watched: tuple, wanted: re.Pattern | None, reader: LineReader | None) -> int:
    deadline = time.monotonic() + args.timeout
    while True:
        if args.what == "gone":
            left = alive(*watched)
            if not left:
                return DONE
        elif args.what == "exists":
            if os.path.exists(args.file):
                return DONE
        else:
            running = bool(alive(*watched)) if watched[0] or watched[1] is not None else True
            for text in reader.new_lines(final=not running):
                if searched(wanted, text):
                    print(text, flush=True)
                    return DONE
            if not running:
                print(f"wait_until: the processes waited while are gone, no line of {args.file} matching "
                      f"{args.regex!r}", file=sys.stderr)
                return ENDED_WITHOUT
        if time.monotonic() >= deadline:
            if args.what == "gone":
                still = "; ".join(f"{process.pid} {process.command[:SHOWN]}" for process in left[:SHOWN_PROCESSES])
                still += f"; and {len(left) - SHOWN_PROCESSES} more" if len(left) > SHOWN_PROCESSES else ""
                print(f"wait_until: timed out after {args.timeout:g} s, still running: {still}", file=sys.stderr)
            elif args.what == "exists":
                print(f"wait_until: timed out after {args.timeout:g} s, no {args.file}", file=sys.stderr)
            else:
                print(f"wait_until: timed out after {args.timeout:g} s, no line of {args.file} matching "
                      f"{args.regex!r}", file=sys.stderr)
            return TIMED_OUT
        time.sleep(min(args.every, max(0.0, deadline - time.monotonic())))


if __name__ == "__main__":
    sys.exit(main())

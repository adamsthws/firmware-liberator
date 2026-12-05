"""A command run as a process group of its own, and that group stopped whole:
TERM, up to TERM_WAIT seconds for the group to be empty, then KILL, and up to
KILL_WAIT seconds more. The group holds all that the command starts, a
double-forked process or one started while it was being stopped included,
unless a process leaves it itself (setsid); Docker's containers are never in
it. remote_tree.py's stop, a shell script run on the far machine, follows the
same steps and takes KILL_WAIT from here.

Its own group keeps the command out of the caller's: a TERM to the caller's
group (remote_tree.py's stop) or a terminal's Ctrl-C does not reach it. A batch
passes both on (batch_workers.Workers.run_group), and wait() passes on any
exception, a KeyboardInterrupt included, that comes while it waits. The group
stays in the caller's session, which remote_tree.py's stop ends whole where
the caller did not stop it."""

from __future__ import annotations

import contextlib
import os
import signal
import subprocess
import sys
import time
from collections.abc import Sequence
from typing import Any

from tools.autoflash.output import elapsed

TERM_WAIT = 10   # seconds a group told TERM has to be empty before KILL
KILL_WAIT = 2    # seconds, after KILL, for the group to be empty
POLL = 0.05      # seconds between looks at the group


class OverLimit(subprocess.TimeoutExpired):
    """The command ran over its limit, and its group was stopped. `emptied`:
    whether the group was empty after the stop."""

    def __init__(self, cmd: Any, timeout: float, emptied: bool):
        super().__init__(cmd, timeout)
        self.emptied = emptied

    def line(self) -> str:
        """What the run's log says of it: only what was done."""
        over = f"HARNESS: the run took over its limit of {elapsed(self.timeout)}"
        if self.emptied:
            return f"{over}; its process group was stopped"
        return f"{over}; its process group was stopped, but processes of it still ran {KILL_WAIT} s after KILL"


# Popen's arguments that make the command the leader of a group of its own, in
# the caller's session. Python 3.10 has no process_group: os.setpgid in the
# child, before the command starts, through preexec_fn, which Python's
# documentation calls not safe where the caller has threads, as a batch has: the
# child may deadlock before the command starts. Python 3.11's process_group runs
# no Python in the child.
OWN_GROUP: dict[str, Any] = (
    {"process_group": 0} if sys.version_info >= (3, 11)
    else {"preexec_fn": lambda: os.setpgid(0, 0)})


class Group:
    """`args` started as subprocess.Popen(args, **kwargs) does, as the leader
    of a process group of its own, in the caller's session, reading nothing:
    a group in the background that read the terminal would be stopped there
    (SIGTTIN), so its input is /dev/null, and `kwargs` gives none."""

    def __init__(self, args: Sequence[str], **kwargs: Any):
        self.process = subprocess.Popen(args, stdin=subprocess.DEVNULL, **OWN_GROUP, **kwargs)

    def empty(self) -> bool:
        """Whether no process of the group is left: the leader waited for (a
        zombie would count), and no other member. While any member is left, the
        group's number is no other process's, so signal 0 reaches only it."""
        if self.process.poll() is None:
            return False
        try:
            os.killpg(self.process.pid, 0)
        except ProcessLookupError:
            return True
        except PermissionError:   # a member that is no longer ours to signal: still there
            return False
        return False

    def stop(self) -> bool:
        """TERM to the group, up to TERM_WAIT seconds for it to be empty, then
        KILL and up to KILL_WAIT seconds more; nothing is signalled once it is
        empty. Whether it is empty."""
        for sig, wait in ((signal.SIGTERM, TERM_WAIT), (signal.SIGKILL, KILL_WAIT)):
            if self.empty():
                return True
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self.process.pid, sig)
            deadline = time.monotonic() + wait
            while not self.empty() and time.monotonic() < deadline:
                time.sleep(POLL)
        return self.empty()

    def wait(self, limit: float) -> int:
        """The command's exit status, once it has ended within `limit` seconds
        and what it left in its group is stopped. Past the limit the group is
        stopped and OverLimit raised; any exception while waiting (a Ctrl-C's
        KeyboardInterrupt) stops the group and is raised again."""
        try:
            status = self.process.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            raise OverLimit(self.process.args, limit, self.stop()) from None
        except BaseException:
            self.stop()
            raise
        self.stop()
        return status

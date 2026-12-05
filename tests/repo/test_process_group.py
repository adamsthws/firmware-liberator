"""process_group: a command run as a group of its own, stopped whole at its limit."""
from __future__ import annotations

import contextlib
import os
import signal
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.subprocesses import alive
from tools.autoflash.output import elapsed
from tools.repo import process_group

# Far above what a stop of these tests' groups takes, far below a hang.
BOUND = 20


@unittest.skipUnless(Path("/proc/self/stat").exists(), "needs /proc to tell a process gone")
class GroupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.pids = Path(self.tmp.name, "pids")
        for name, value in (("TERM_WAIT", 0.5), ("KILL_WAIT", 0.5)):   # not a real run's seconds
            patcher = mock.patch.object(process_group, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def group(self, body: str) -> process_group.Group:
        """A shell running `body` as a group, in which $pids is the file each process it starts writes
        its pid to; whatever is left of them, and of the group, is killed by its exact number at the end."""
        group = process_group.Group(["sh", "-c", f"pids={self.pids}; {body}"])
        self.addCleanup(self.end_strays, group)
        return group

    def end_strays(self, group: process_group.Group) -> None:
        for pid in self.written():
            if alive(pid):
                os.kill(pid, signal.SIGKILL)
        with contextlib.suppress(ProcessLookupError):   # a member not yet reaped counts, and may go meanwhile
            os.killpg(group.process.pid, signal.SIGKILL)
        group.process.wait(BOUND)

    def written(self, at_least: int = 0) -> list[int]:
        """The pids the group's processes wrote, once there are `at_least`."""
        deadline = time.monotonic() + BOUND
        while True:
            pids = [int(pid) for pid in self.pids.read_text(encoding="utf-8").split()] if self.pids.exists() else []
            if len(pids) >= at_least or time.monotonic() > deadline:
                return pids
            time.sleep(0.05)

    def test_a_run_that_ends_in_time_gives_its_status_and_what_it_left_in_its_group_is_stopped(self):
        group = self.group("(sleep 417 & echo $! >> $pids); exit 3")
        self.assertEqual(group.wait(BOUND), 3)
        stray, = self.written(1)
        self.assertFalse(alive(stray))

    def test_the_command_is_a_group_of_its_own_in_the_callers_session(self):
        # In the caller's session, which remote_tree's stop ends whole where the caller did not stop the group.
        group = self.group("sleep 417")
        self.assertEqual(os.getpgid(group.process.pid), group.process.pid)
        self.assertNotEqual(group.process.pid, os.getpgrp())
        self.assertEqual(os.getsid(group.process.pid), os.getsid(0))
        group.stop()

    def test_the_command_reads_nothing_so_it_is_never_stopped_for_reading_the_terminal(self):
        # In the background of the caller's session, a read of its terminal would stop it (SIGTTIN).
        # The caller's own input may be /dev/null already, as a test's is: what the group is given is checked.
        with mock.patch.object(process_group.subprocess, "Popen") as popen:
            process_group.Group(["true"])
        self.assertIs(popen.call_args.kwargs["stdin"], process_group.subprocess.DEVNULL)

    def test_a_double_forked_child_reparented_away_from_the_run_is_stopped_at_the_limit(self):
        # Its parent gone at once, it is no child of the run's to find by its parents (ps): the group holds it.
        group = self.group("(sleep 417 & echo $! >> $pids) ; exec sleep 418")
        orphan, = self.written(1)
        with self.assertRaises(process_group.OverLimit) as over:
            group.wait(1)
        self.assertTrue(over.exception.emptied)
        self.assertFalse(alive(orphan))

    def test_a_child_started_during_the_term_wait_by_a_leader_that_ignores_term_is_killed(self):
        # A list taken before TERM would not have it.
        ready = Path(self.tmp.name, "ready")
        group = self.group(f"trap 'sleep 417 & echo $! >> $pids' TERM; touch {ready}; "
                           "while :; do sleep 0.1; done")
        deadline = time.monotonic() + BOUND
        while not ready.exists() and time.monotonic() < deadline:   # its trap is set
            time.sleep(0.05)
        with self.assertRaises(process_group.OverLimit) as over:
            group.wait(0.5)
        late, = self.written(1)
        self.assertTrue(over.exception.emptied)
        self.assertFalse(alive(late))

    def neutered(self):
        """os.killpg that signals nothing: a group that never empties, as one with a member stuck in the kernel."""
        real = os.killpg
        return mock.patch.object(process_group.os, "killpg", side_effect=lambda pgid, sig: real(pgid, sig)
                                 if sig == 0 else None)

    def test_the_waits_after_term_and_kill_are_bounded_and_a_group_left_is_said(self):
        group = self.group("exec sleep 417")
        began = time.monotonic()
        with self.neutered(), self.assertRaises(process_group.OverLimit) as over:
            group.wait(0.2)
        self.assertLess(time.monotonic() - began, 0.2 + process_group.TERM_WAIT + process_group.KILL_WAIT + 2)
        self.assertFalse(over.exception.emptied)
        self.assertIn(f"still ran {process_group.KILL_WAIT} s after KILL", over.exception.line())

    def test_an_interrupted_wait_stops_the_group_within_its_bound_and_is_raised_again(self):
        def interrupt(*_):
            raise KeyboardInterrupt

        before = signal.signal(signal.SIGALRM, interrupt)
        self.addCleanup(signal.signal, signal.SIGALRM, before)
        self.addCleanup(signal.setitimer, signal.ITIMER_REAL, 0)
        for neutered in (False, True):
            with self.subTest(group_never_empties=neutered):
                group = self.group("(sleep 417 & echo $! >> $pids; wait) & exec sleep 418")
                child, = self.written(1)
                signal.setitimer(signal.ITIMER_REAL, 0.3)
                began = time.monotonic()
                with self.neutered() if neutered else contextlib.nullcontext(), \
                        self.assertRaises(KeyboardInterrupt):
                    group.wait(BOUND)
                self.assertLess(time.monotonic() - began, process_group.TERM_WAIT + process_group.KILL_WAIT + 2)
                self.assertEqual(alive(child), neutered)
                self.pids.unlink()
                self.end_strays(group)

    def test_the_line_names_the_limit_that_was_reached(self):
        group = self.group("exec sleep 417")
        with self.assertRaises(process_group.OverLimit) as over:
            group.wait(1)
        self.assertEqual(over.exception.line(),
                         f"HARNESS: the run took over its limit of {elapsed(1)}; its process group was stopped")
        for limit in (90, 3600, 5400):
            with self.subTest(limit=limit):
                self.assertIn(f"its limit of {elapsed(limit)};", process_group.OverLimit(["x"], limit, True).line())


if __name__ == "__main__":
    unittest.main()

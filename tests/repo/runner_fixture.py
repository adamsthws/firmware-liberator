"""Tests for test_test_runner.py to run through tests/run.py, never found by
discovery (not test_*.py): most start a program they leave running, and say
where, in the file RUNNER_FIXTURE names, what their process was given; some
then never end, for the run or their process to be stopped."""

import faulthandler
import json
import os
import signal
import subprocess
import sys
import time
import unittest
from pathlib import Path

from tests import subprocesses


def leave_a_child(said_in: str = "") -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
    said = os.environ["RUNNER_FIXTURE"] + said_in
    with open(said + ".part", "w", encoding="utf-8") as out:
        json.dump({"child": child.pid, "worker": os.getpid(), "group": os.getpgid(0)}, out)
    os.replace(said + ".part", said)


class LeavesAChild(unittest.TestCase):
    def test_leaves_a_child_running(self):
        leave_a_child()


class HangsWithAChild(unittest.TestCase):
    def test_hangs_with_a_child_running(self):
        leave_a_child()
        time.sleep(300)


class IsStoppedWithAChild(unittest.TestCase):
    def test_is_stopped_with_a_child_running(self):
        import run
        leave_a_child(".stopped")
        # As the run has it stopped at --timeout, but now: the test after it has the whole of that.
        with open(run.DUMPS / f"{os.getpid()}.txt", "a", encoding="utf-8") as dump:
            faulthandler.dump_traceback_later(0.1, exit=True, file=dump)
            time.sleep(300)


class HangsWithTheOtherWorkerKilled(unittest.TestCase):
    def test_hangs_with_the_other_worker_killed(self):
        # Each worker notes its group as it starts; the other then waits for a test.
        others: list[int] = []
        while not others:
            time.sleep(0.05)
            others = [int(mark.name) for mark in Path(os.environ[subprocesses.GROUPS]).iterdir()
                      if mark.name.isdigit() and int(mark.name) != os.getpid()]
        time.sleep(1)
        os.kill(others[0], signal.SIGKILL)
        time.sleep(300)


class PassesThenItsWorkerIsKilled(unittest.TestCase):
    def test_passes_then_its_worker_is_killed(self):
        # Once it has been given the next test, and before that begins.
        sys.modules["run"].run_one = lambda task: os.kill(os.getpid(), signal.SIGKILL)


class Passes(unittest.TestCase):
    def test_passes(self):
        pass

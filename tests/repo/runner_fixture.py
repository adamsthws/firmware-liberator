"""Tests for test_test_runner.py to run through tests/run.py, never found by
discovery (not test_*.py): each starts a program it leaves running, and says
where, in the file RUNNER_FIXTURE names, what its process was given; one
then never ends, for the run to be stopped."""

import json
import os
import subprocess
import sys
import time
import unittest


def leave_a_child() -> None:
    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(300)"])
    said = os.environ["RUNNER_FIXTURE"]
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

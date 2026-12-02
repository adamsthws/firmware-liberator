"""tools/repo/wait_until.py with real, short-lived processes: each wait ends
when its thing is done, never on its own command line, and at its time-out
when it is not."""

import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path
from unittest import mock

from tools.repo import wait_until

ROOT = Path(__file__).resolve().parents[2]
TOOL = ROOT / "tools" / "repo" / "wait_until.py"


def wait(*args: str, shell: bool = False, timeout: float = 30) -> subprocess.CompletedProcess:
    command = [sys.executable, str(TOOL), *args]
    if shell:
        # As ssh runs it: in a shell whose own command line holds every word.
        command = ["sh", "-c", " ".join(f"'{word}'" for word in command) + "; exit $?"]
    return subprocess.run(command, capture_output=True, text=True, timeout=timeout)


def sleeper(seconds: float, marker: str) -> subprocess.Popen:
    """A process `marker` names on its command line, gone after `seconds`."""
    return subprocess.Popen([sys.executable, "-c", f"import time; time.sleep({seconds})", marker])


class GoneTests(unittest.TestCase):
    def setUp(self):
        self.marker = f"wait-until-test-{uuid.uuid4().hex}"

    def test_a_pid_is_waited_for_until_it_is_gone(self):
        process = sleeper(1.5, self.marker)
        self.addCleanup(process.kill)
        threading.Thread(target=process.wait, daemon=True).start()   # reaped, as its parent would
        began = time.monotonic()
        done = wait("--timeout", "20", "--every", "0.2", "gone", "--pid", str(process.pid))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertGreater(time.monotonic() - began, 1.0)

    def test_a_zombie_counts_as_gone(self):
        process = sleeper(0, self.marker)
        self.addCleanup(process.wait)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline and subprocess.run(
                ["ps", "-o", "stat=", "-p", str(process.pid)], capture_output=True, text=True).stdout[:1] != "Z":
            time.sleep(0.1)     # until it has ended, and is not reaped
        done = wait("--timeout", "10", "--every", "0.2", "gone", "--pid", str(process.pid))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_match_is_waited_for_until_its_processes_are_gone(self):
        process = sleeper(1.5, self.marker)
        self.addCleanup(process.kill)
        threading.Thread(target=process.wait, daemon=True).start()
        began = time.monotonic()
        done = wait("--timeout", "20", "--every", "0.2", "gone", "--match", self.marker)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertGreater(time.monotonic() - began, 1.0)

    def test_a_match_never_finds_itself_nor_the_shell_it_runs_in(self):
        # Nothing else holds the marker: the wait, and the shell whose command
        # line holds it as pgrep -f would see, end at once.
        done = wait("--timeout", "10", "--every", "0.2", "gone", "--match", self.marker, shell=True)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_two_waits_on_one_match_do_not_wait_for_each_other(self):
        # Each one's command line holds the other's REGEX: both end at once.
        command = [sys.executable, str(TOOL), "--timeout", "20", "--every", "0.2", "gone", "--match", self.marker]
        first = subprocess.Popen(command, stderr=subprocess.PIPE, text=True)
        self.addCleanup(first.kill)
        second = wait("--timeout", "20", "--every", "0.2", "gone", "--match", self.marker)
        self.assertEqual(second.returncode, 0, second.stderr)
        _, said = first.communicate(timeout=20)
        self.assertEqual(first.returncode, 0, said)

    def test_a_wait_is_told_by_its_program_script_or_module(self):
        for command, is_wait in (("python3 /t/tools/repo/wait_until.py --timeout 5 gone --match x", True),
                                 ("/usr/bin/python3.12 -I -u wait_until.py gone --match x", True),
                                 ("python3 -m tools.repo.wait_until gone --match x", True),
                                 ("/t/tools/repo/wait_until.py gone --match x", True),
                                 ("sh -c python3 /t/tools/repo/wait_until.py gone --match x", False),
                                 ("python3 tests/run.py tests/repo/test_wait_until.py", False),
                                 ("vim wait_until.py", False), ("", False)):
            with self.subTest(command):
                self.assertEqual(wait_until.a_wait(command), is_wait)

    def test_it_times_out_saying_what_still_runs(self):
        process = sleeper(30, self.marker)
        self.addCleanup(process.wait)
        self.addCleanup(process.kill)
        began = time.monotonic()
        done = wait("--timeout", "1", "--every", "0.2", "gone", "--match", self.marker)
        self.assertEqual(done.returncode, 1)
        self.assertLess(time.monotonic() - began, 10)
        self.assertIn(f"{process.pid} ", done.stderr)
        self.assertIn(self.marker, done.stderr)


class FileTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.tmp = Path(holder.name)

    def later(self, seconds: float, action) -> None:
        timer = threading.Timer(seconds, action)
        timer.start()
        self.addCleanup(timer.cancel)

    def test_exists_waits_for_the_file(self):
        target = self.tmp / "run.log.exit"
        self.later(1, lambda: target.write_text("0\n", encoding="utf-8"))
        done = wait("--timeout", "20", "--every", "0.2", "exists", str(target))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(target.exists())

    def test_exists_times_out(self):
        done = wait("--timeout", "0.5", "--every", "0.2", "exists", str(self.tmp / "never"))
        self.assertEqual(done.returncode, 1)
        self.assertIn("never", done.stderr)

    def test_line_prints_the_line_once_written(self):
        log = self.tmp / "suite.log"
        log.write_text("starting\n", encoding="utf-8")

        def finish():
            with open(log, "a", encoding="utf-8") as file:
                file.write("Ran 12 tests\nOK (sk")
                file.flush()
                time.sleep(0.5)
                file.write("ipped=1)\n")
        self.later(1, finish)
        done = wait("--timeout", "20", "--every", "0.2", "line", str(log), r"^(OK|FAILED)\b")
        self.assertEqual((done.returncode, done.stdout), (0, "OK (skipped=1)\n"), done.stderr)

    def test_line_waits_for_a_file_not_there_yet(self):
        log = self.tmp / "later.log"
        self.later(1, lambda: log.write_text("done\n", encoding="utf-8"))
        done = wait("--timeout", "20", "--every", "0.2", "line", str(log), "^done$")
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_line_gives_up_once_the_process_it_waits_while_is_gone(self):
        log = self.tmp / "crashed.log"
        log.write_text("Traceback\n", encoding="utf-8")
        process = sleeper(1, "x")
        self.addCleanup(process.kill)
        threading.Thread(target=process.wait, daemon=True).start()
        done = wait("--timeout", "20", "--every", "0.2", "line", str(log), "^OK", "--while-pid", str(process.pid))
        self.assertEqual(done.returncode, 3, done.stderr)

    def test_line_finds_a_last_line_written_as_its_process_ends(self):
        log = self.tmp / "ended.log"
        log.write_text("OK", encoding="utf-8")   # no newline: the writer is gone
        done = wait("--timeout", "20", "--every", "0.2", "line", str(log), "^OK", "--while-pid",
                    str(2 ** 22 + 1))
        self.assertEqual((done.returncode, done.stdout), (0, "OK\n"), done.stderr)

    def test_line_with_nothing_to_wait_while_at_its_start_reads_once_and_ends(self):
        # As its help says: start what it waits while first.
        log = self.tmp / "early.log"
        log.write_text("starting\n", encoding="utf-8")
        began = time.monotonic()
        done = wait("--timeout", "20", "--every", "0.2", "line", str(log), "^OK", "--while-match",
                    f"no-such-process-{uuid.uuid4().hex}")
        self.assertEqual(done.returncode, 3, done.stderr)
        self.assertLess(time.monotonic() - began, 10)
        self.assertIn("start what it waits while", wait("--timeout", "1", "--help").stdout.replace("\n", " "))


class UsageTests(unittest.TestCase):
    def test_a_wrong_command_line_exits_2(self):
        for args in ([], ["gone", "--pid", "1"], ["--timeout", "5", "gone"],
                     ["--timeout", "5", "gone", "--match", "("], ["--timeout", "5", "--every", "0", "exists", "x"],
                     # Never ending, or never sleeping: no number at all.
                     ["--timeout", "nan", "exists", "x"], ["--timeout", "inf", "exists", "x"],
                     ["--timeout", "5", "--every", "nan", "exists", "x"],
                     ["--timeout", "5", "--every", "inf", "exists", "x"]):
            with self.subTest(args=args):
                self.assertEqual(wait(*args).returncode, 2)

    def test_a_regex_that_backtracks_without_end_stops_the_wait_at_once(self):
        log = Path(tempfile.mkdtemp()) / "a.log"
        self.addCleanup(log.parent.rmdir)
        self.addCleanup(log.unlink)
        log.write_text("a" * 5000 + "!\n", encoding="utf-8")
        began = time.monotonic()
        done = wait("--timeout", "60", "--every", "0.2", "line", str(log), "(a+)+$", timeout=30)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("backtrack", done.stderr)
        self.assertLess(time.monotonic() - began, 10)

    def test_searched_is_bounded_off_the_main_thread_too(self):
        # No timer signal there: a Python of its own, stopped at the limit.
        said = {}

        def search():
            try:
                said["found"] = wait_until.searched(re.compile("(a+)+$"), "a" * 5000 + "!", seconds=0.5)
            except wait_until.TooSlow:
                said["found"] = "too slow"
            said["found_plain"] = wait_until.searched(re.compile("b+"), "abba", seconds=0.5)
        began = time.monotonic()
        thread = threading.Thread(target=search)
        thread.start()
        thread.join(30)
        self.assertEqual(said, {"found": "too slow", "found_plain": True})
        self.assertLess(time.monotonic() - began, 20)
        self.assertTrue(wait_until.searched(re.compile("b+"), "abba"))
        with self.assertRaises(wait_until.TooSlow):
            wait_until.searched(re.compile("(a+)+$"), "a" * 5000 + "!", seconds=0.5)

    def test_without_ps_a_wait_on_processes_exits_2_saying_so(self):
        with tempfile.TemporaryDirectory() as empty:
            for args in (["gone", "--pid", "1"], ["gone", "--match", "x"],
                         ["line", os.devnull, "x", "--while-pid", "1"]):
                with self.subTest(args=args):
                    done = subprocess.run([sys.executable, str(TOOL), "--timeout", "5", *args], capture_output=True,
                                          text=True, timeout=30, env=dict(os.environ, PATH=empty))
                    self.assertEqual(done.returncode, 2, done.stderr)
                    self.assertIn("no ps", done.stderr)

    def test_it_runs_from_any_folder(self):
        done = subprocess.run([sys.executable, str(TOOL), "--help"], cwd=tempfile.gettempdir(),
                              capture_output=True, text=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("Exit status", done.stdout)



@unittest.skipUnless(hasattr(signal, "setitimer"), "no timer signal")
class TimerTests(unittest.TestCase):
    """searched's timer signal: whatever happens, the handler before is put
    back and the timer cleared."""

    def setUp(self):
        self.addCleanup(signal.signal, signal.SIGALRM, signal.getsignal(signal.SIGALRM))
        self.mine = lambda *_: None
        signal.signal(signal.SIGALRM, self.mine)

    def test_a_timer_going_off_as_it_is_cleared_loses_nothing(self):
        # The search done, the timer goes off before clearing it takes: the
        # answer stands, and the handler before is put back.
        real = signal.setitimer

        def setitimer(which, seconds, *rest):
            if seconds == 0:
                signal.getsignal(signal.SIGALRM)(signal.SIGALRM, None)
            return real(which, seconds, *rest)
        with mock.patch.object(wait_until.signal, "setitimer", setitimer):
            self.assertTrue(wait_until.searched(re.compile("b"), "abc"))
        self.assertIs(signal.getsignal(signal.SIGALRM), self.mine)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0.0, 0.0))

    def test_a_handler_set_outside_python_is_put_back_as_the_default(self):
        # signal.signal gives None for a handler not set from Python.
        real, calls = signal.signal, []

        def fake(number, handler):
            calls.append(handler)
            before = real(number, handler)
            return None if len(calls) == 1 else before
        with mock.patch.object(wait_until.signal, "signal", fake):
            self.assertTrue(wait_until.searched(re.compile("b"), "abc"))
        self.assertIs(calls[-1], signal.SIG_DFL)

    def test_too_slow_clears_the_timer_and_puts_the_handler_back(self):
        with self.assertRaises(wait_until.TooSlow):
            wait_until.searched(re.compile("(a+)+$"), "a" * 5000 + "!", seconds=0.2)
        self.assertIs(signal.getsignal(signal.SIGALRM), self.mine)
        self.assertEqual(signal.getitimer(signal.ITIMER_REAL), (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()

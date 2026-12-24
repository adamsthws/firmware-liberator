"""The unit tests' own runner (tests/run.py): a test that leaves the tool's
screen state set is reported, as it changes how the next test in the same
worker process draws; so is one that leaves anything where the tool keeps
what it records, which is never your captures/. A run that loses a worker
ends, saying what it was running; no more start than the memory free holds.
Nothing a run or a C build starts outlives it (tests/subprocesses.py)."""

import contextlib
import ctypes
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from collections.abc import Sequence
from pathlib import Path
from unittest import mock

from tests import subprocesses
from tools.autoflash import output

import run

POSIX = os.name == "posix"


class LeftBehindTests(unittest.TestCase):
    def test_a_screen_state_left_set_is_named_and_cleared(self):
        with mock.patch.multiple(output._s, after_blank=False, after_stage=False, waited=False):
            self.assertEqual(run.left_behind(), [])
            output._s.after_blank = True
            self.assertEqual(run.left_behind(), ["after_blank"])
            self.assertFalse(output._s.after_blank)   # the next test starts clean

    def test_every_state_named_is_one_the_screen_keeps(self):
        for name in run.SCREEN_STATE:
            self.assertIsInstance(getattr(output._s, name), bool, name)


class MainTests(unittest.TestCase):
    def test_a_run_in_a_test_leaves_its_worker_its_own_groups(self):
        # Else what later tests in that worker start is not noted, so not killed at the run's end.
        with tempfile.TemporaryDirectory() as folder, mock.patch.dict(os.environ, {subprocesses.GROUPS: folder}), \
                mock.patch.object(run, "TIMES", Path(folder) / "times.json"), \
                mock.patch.object(run, "setup_path"), mock.patch.object(run, "collect", return_value=([], [])), \
                mock.patch.object(run, "Worker"), contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(run.main(["-j", "1"]), 0)
            self.assertEqual(os.environ.get(subprocesses.GROUPS), folder)

    def test_on_windows_no_more_workers_than_it_can_wait_for(self):
        for platform, jobs in (("win32", 61), ("linux", 64)):
            with self.subTest(platform), tempfile.TemporaryDirectory() as folder, \
                    mock.patch.object(run, "TIMES", Path(folder) / "times.json"), \
                    mock.patch.object(run, "setup_path"), mock.patch.object(run, "collect", return_value=([], [])), \
                    mock.patch.object(run, "Worker") as worker, mock.patch.object(run.sys, "platform", platform), \
                    contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual(run.main(["-j", "64"]), 0)
                self.assertEqual(worker.call_count, jobs)


class JobsTests(unittest.TestCase):
    def jobs(self, free: "int | None", cores: int = 8) -> int:
        with mock.patch.object(run, "free_memory", return_value=free), \
                mock.patch.object(run.os, "cpu_count", return_value=cores):
            return run.default_jobs()

    def test_no_more_workers_than_the_memory_free_holds(self):
        self.assertEqual(self.jobs(5 * run.WORKER_MEMORY), 5)
        self.assertEqual(self.jobs(5 * run.WORKER_MEMORY - 1), 4)
        self.assertEqual(self.jobs(100 * run.WORKER_MEMORY), 16)   # two a core
        self.assertEqual(self.jobs(0), 1)
        self.assertEqual(self.jobs(None), 16)   # not known

    def test_a_number_given_is_obeyed_short_of_memory_or_not(self):
        for options, jobs in ((["-j", "3"], 3), ([], 1)):
            with self.subTest(options), tempfile.TemporaryDirectory() as folder, \
                    mock.patch.object(run, "TIMES", Path(folder) / "times.json"), \
                    mock.patch.object(run, "free_memory", return_value=0), \
                    mock.patch.object(run, "setup_path"), mock.patch.object(run, "collect", return_value=([], [])), \
                    mock.patch.object(run, "Worker") as worker, contextlib.redirect_stdout(io.StringIO()) as said:
                self.assertEqual(run.main(options), 0)
                self.assertEqual(worker.call_count, jobs)
                self.assertIn(f"on {jobs} processes", said.getvalue())

    @unittest.skipUnless(sys.platform in ("linux", "darwin", "win32"), "where the memory free can be told")
    def test_the_memory_free_here_is_told(self):
        self.assertGreater(run.free_memory(), 1024 * 1024)

    def test_the_memory_free_on_macos(self):
        said = ("Mach Virtual Memory Statistics: (page size of 16384 bytes)\n"
                "Pages free:                                5000.\n"
                "Pages active:                            200000.\n"
                "Pages inactive:                          190000.\n"
                "Pages speculative:                         3000.\n"
                "Pages wired down:                        100000.\n")
        with mock.patch.object(run.sys, "platform", "darwin"), mock.patch.object(run.subprocess, "run") as vm_stat:
            vm_stat.return_value.stdout = said
            self.assertEqual(run.free_memory(), 198000 * 16384)
            vm_stat.return_value.stdout = "something else"
            self.assertIsNone(run.free_memory())

    def test_the_memory_free_on_windows(self):
        self.assertEqual(ctypes.sizeof(run.MemoryStatus), 64)   # as Windows has it, and checks
        self.assertEqual(run.MemoryStatus.available.offset, 16)

        def fill(status) -> int:
            self.assertEqual(status._obj.length, 64)
            status._obj.available = 12345
            return 1
        with mock.patch.object(run.sys, "platform", "win32"), \
                mock.patch.object(run.ctypes, "windll", create=True) as windll:
            windll.kernel32.GlobalMemoryStatusEx.side_effect = fill
            self.assertEqual(run.free_memory(), 12345)
            windll.kernel32.GlobalMemoryStatusEx.side_effect = lambda status: 0
            self.assertIsNone(run.free_memory())

    def test_the_memory_free_where_nothing_tells_it(self):
        with mock.patch.object(run.memory_pressure, "memory_now", side_effect=FileNotFoundError), \
                mock.patch.object(run.sys, "platform", "freebsd14"):
            self.assertIsNone(run.free_memory())


class CapturesTests(unittest.TestCase):
    def test_what_a_test_left_in_its_captures_is_named_and_cleared(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(run, "CAPTURES", Path(folder)):
            self.assertEqual(run.left_in_captures(), [])
            (Path(folder) / "readouts-to-send").mkdir()
            (Path(folder) / "readouts-to-send" / "r.tar").write_bytes(b"")
            (Path(folder) / "settings.json").write_text("{}", encoding="utf-8")
            self.assertEqual(run.left_in_captures(), ["readouts-to-send/r.tar", "settings.json"])
            self.assertEqual(list(Path(folder).iterdir()), [])   # the next test starts clean

    def test_a_worker_has_its_own_before_the_tool_is_loaded(self):
        # Set as the worker starts, so records.CAPTURES - read as the module
        # loads - is the worker's, and every path made from it.
        with tempfile.TemporaryDirectory() as folder:
            code = ("import run, sys; run.setup_path(captures=sys.argv[1]); "
                    "from tools.autoflash import readout, records, runs; "
                    "print(records.CAPTURES == run.CAPTURES, readout.TO_SEND.parent == run.CAPTURES, "
                    "runs.SETTINGS_PATH.parent == run.CAPTURES, run.CAPTURES.parent == __import__('pathlib').Path(sys.argv[1]))")
            done = subprocess.run([sys.executable, "-c", code, folder], cwd=run.TESTS, capture_output=True, text=True,
                                  env={**os.environ, "AUTOFLASH_CAPTURES": ""}, timeout=60)
            self.assertEqual(done.stdout.split(), ["True"] * 4, done.stderr)


class NamesTests(unittest.TestCase):
    def test_a_name_that_matches_no_test_is_an_error_not_an_ok(self):
        # Seen: tests.autoflash, for autoflash, ran 0 tests and said OK.
        ids, broken = run.collect(["tests.autoflash"])
        self.assertEqual(ids, [])
        self.assertEqual([name for name, _ in broken], ["tests.autoflash"])
        ids, broken = run.collect(["repo.test_test_runner"])
        self.assertTrue(ids)
        self.assertEqual(broken, [])


@unittest.skipUnless(POSIX, "process groups as POSIX has them")
class RunWholeTests(unittest.TestCase):
    def test_a_program_still_running_is_stopped_with_all_it_started(self):
        # As zig cc does, a program that starts another; this one hangs.
        with tempfile.TemporaryDirectory() as folder:
            pid_file = Path(folder) / "child"
            script = f"sleep 300 & echo $! > {pid_file}; echo starting >&2; sleep 300"
            started = time.monotonic()
            with self.assertRaises(AssertionError) as raised:
                subprocesses.run_whole(["sh", "-c", script], 1, "building core_tests")
            self.assertLess(time.monotonic() - started, 10)
            self.assertIn("building core_tests: still running after 1 s", str(raised.exception))
            self.assertIn("starting", str(raised.exception))
            self.assertTrue(subprocesses.ended_within(int(pid_file.read_text(encoding="utf-8"))))

    def test_a_program_that_ends_gives_its_output_and_status(self):
        done = subprocesses.run_whole(["sh", "-c", "echo out; echo err >&2; exit 3"], 10, "x")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (3, "out\n", "err\n"))

    def test_its_group_noted_for_the_run_to_kill(self):
        with tempfile.TemporaryDirectory() as groups, mock.patch.dict(os.environ, {subprocesses.GROUPS: groups}):
            # Noted just after it starts: what it lists once its own is there.
            script = f"until [ -s {groups}/$$ ]; do sleep 0.01; done; echo $$; ls {groups}; cat {groups}/$$"
            done = subprocesses.run_whole(["sh", "-c", script], 10, "x")
            itself, noted, start = done.stdout.split(maxsplit=2)
            self.assertEqual(noted, itself)
            self.assertEqual(start.strip(), (Path(groups) / itself).read_text(encoding="utf-8"))   # when it started
            self.assertEqual([mark.name for mark in Path(groups).iterdir()], [itself])   # kept to the run's end

    @unittest.skipUnless(shutil.which("setsid"), "setsid")
    def test_one_it_started_that_left_its_group_holds_up_nothing(self):
        # Out of the group, so not killed with it - but holding what the
        # program writes to, as pipes once were: the test waited on it.
        with tempfile.TemporaryDirectory() as folder:
            pid_file = Path(folder) / "child"
            left = f"setsid sleep 60 & echo $! > {pid_file}; "
            try:
                started = time.monotonic()
                with self.assertRaises(AssertionError) as raised:
                    subprocesses.run_whole(["sh", "-c", left + "sleep 300"], 1, "building core_tests")
                self.assertLess(time.monotonic() - started, 10)
                self.assertIn("building core_tests: still running after 1 s", str(raised.exception))
                self.kill(pid_file)
                started = time.monotonic()
                done = subprocesses.run_whole(["sh", "-c", left + "echo built"], 10, "x")
                self.assertLess(time.monotonic() - started, 5)
                self.assertEqual(done.stdout, "built\n")
            finally:
                self.kill(pid_file)

    @staticmethod
    def kill(pid_file):
        if pid_file.exists():
            with contextlib.suppress(ProcessLookupError, ValueError):
                os.kill(int(pid_file.read_text(encoding="utf-8")), signal.SIGKILL)
            pid_file.unlink()


class WindowsTests(unittest.TestCase):
    def test_on_windows_its_tree_is_killed_and_no_group_noted(self):
        # Windows has no process groups: taskkill /T ends what it started.
        # Run on Windows too, where taskkill is held back and kill() alone
        # ends the program.
        with tempfile.TemporaryDirectory() as groups, mock.patch.dict(os.environ, {subprocesses.GROUPS: groups}):
            with mock.patch.object(subprocesses, "WINDOWS", True), \
                    mock.patch.object(subprocesses.subprocess, "run") as taskkill, \
                    self.assertRaises(AssertionError) as raised:
                subprocesses.run_whole([sys.executable, "-c", "import time; time.sleep(300)"], 1,
                                       "building core_tests")
            self.assertIn("building core_tests: still running after 1 s", str(raised.exception))
            [(command,), _] = taskkill.call_args
            self.assertEqual(command[:4], ["taskkill", "/T", "/F", "/PID"])
            self.assertTrue(subprocesses.ended_within(int(command[4])))   # the program itself, by kill()
            self.assertEqual(list(Path(groups).iterdir()), [])


@unittest.skipUnless(POSIX, "process groups as POSIX has them")
class GroupsKilledTests(unittest.TestCase):
    def test_every_group_noted_is_killed_whole(self):
        with tempfile.TemporaryDirectory() as groups:
            leader = subprocess.Popen(["sh", "-c", "sleep 300 & echo $!; sleep 300"], stdout=subprocess.PIPE,
                                      text=True, start_new_session=True)
            child = int(leader.stdout.readline())
            leader.stdout.close()
            (Path(groups) / str(leader.pid)).write_text(subprocesses.started(leader.pid), encoding="utf-8")
            self.assertEqual(subprocesses.kill_groups(Path(groups)), [leader.pid])
            leader.wait(timeout=5)
            self.assertTrue(subprocesses.ended_within(child))

    def test_a_worker_kills_its_own_group_last(self):
        # Whatever was noted before it, or is noted while it kills.
        itself = os.getpid()
        with tempfile.TemporaryDirectory() as groups:
            for group in (itself, 1, 2):
                (Path(groups) / str(group)).write_text("its start", encoding="utf-8")

            def kill(group, start):
                if group == 1:
                    (Path(groups) / "3").write_text("its start", encoding="utf-8")
                return True
            with mock.patch.object(subprocesses, "kill_group", side_effect=kill):
                killed = subprocesses.kill_groups(Path(groups))
            self.assertEqual((sorted(killed[:-1]), killed[-1]), ([1, 2, 3], itself))

    def test_a_group_whose_id_another_has_since_is_left_alone(self):
        # Its leader's ID given to a process started at another time: not ours.
        with tempfile.TemporaryDirectory() as groups:
            other = subprocess.Popen(["sleep", "300"], start_new_session=True)
            try:
                (Path(groups) / str(other.pid)).write_text("an earlier start", encoding="utf-8")
                self.assertEqual(subprocesses.kill_groups(Path(groups)), [])
                self.assertIsNone(other.poll())
            finally:
                other.kill()
                other.wait()

    def test_a_group_whose_leader_has_ended_is_killed_whole(self):
        # As a worker ended by the pool: its ID still the group's, the
        # children in it left running.
        with tempfile.TemporaryDirectory() as groups:
            leader = subprocess.Popen(["sh", "-c", "sleep 300 & echo $!"], stdout=subprocess.PIPE, text=True,
                                      start_new_session=True)
            start = subprocesses.started(leader.pid)
            child = int(leader.stdout.readline())
            leader.stdout.close()
            leader.wait(timeout=5)
            self.assertIsNone(subprocesses.started(leader.pid))   # reaped
            (Path(groups) / str(leader.pid)).write_text(start, encoding="utf-8")
            self.assertEqual(subprocesses.kill_groups(Path(groups)), [leader.pid])
            self.assertTrue(subprocesses.ended_within(child))

    def test_when_a_process_started_tells_it_from_another(self):
        self.assertEqual(subprocesses.started(os.getpid()), subprocesses.started(os.getpid()))
        self.assertIsNotNone(subprocesses.started(os.getpid()))
        ended = subprocess.Popen(["true"])
        ended.wait()
        self.assertIsNone(subprocesses.started(ended.pid))

    def test_where_there_is_no_proc_ps_says_when_a_process_started(self):
        # As on macOS and the BSDs.
        with tempfile.TemporaryDirectory() as empty, mock.patch.object(subprocesses, "PROC", Path(empty)):
            itself = subprocesses.started(os.getpid())
            self.assertIsNotNone(itself)
            self.assertEqual(subprocesses.started(os.getpid()), itself)
            other = subprocess.Popen(["sleep", "300"])
            try:
                self.assertIsNotNone(subprocesses.started(other.pid))
            finally:
                other.kill()
                other.wait()
            self.assertIsNone(subprocesses.started(other.pid))

    def test_a_group_is_noted_whole_or_not_at_all(self):
        # Written aside, then renamed: kill_groups never reads one half written.
        with tempfile.TemporaryDirectory() as groups, mock.patch.dict(os.environ, {subprocesses.GROUPS: groups}), \
                mock.patch.object(subprocesses.os, "replace", wraps=os.replace) as replace:
            mark = subprocesses.note_group(os.getpid())
            [(written, to), _] = replace.call_args
            self.assertEqual((Path(to), mark), (Path(groups) / str(os.getpid()),) * 2)
            self.assertFalse(Path(written).name.isdigit())
            self.assertEqual([each.name for each in Path(groups).iterdir()], [mark.name])

    def test_what_a_worker_left_running_is_killed_at_the_end(self):
        with tempfile.TemporaryDirectory() as folder:
            run_fixture, said = self.run_fixture(folder, "LeavesAChild")
            done = run_fixture.communicate(timeout=60)
            self.assertEqual(run_fixture.returncode, 0, "".join(done))
            said = json.loads(said.read_text(encoding="utf-8"))
        self.assertEqual(said["group"], said["worker"])   # a group of its own
        self.assertTrue(subprocesses.ended_within(said["child"]))

    def test_the_run_ended_by_sigterm_or_sighup_still_kills_them(self):
        # As when the ssh session it runs in drops: SIGHUP.
        for number in (signal.SIGTERM, signal.SIGHUP):
            with self.subTest(signal=number.name), tempfile.TemporaryDirectory() as folder:
                run_fixture, said = self.run_fixture(folder, "HangsWithAChild")
                try:
                    end = time.monotonic() + 50
                    while not said.exists() and run_fixture.poll() is None and time.monotonic() < end:
                        time.sleep(0.05)
                    said = json.loads(said.read_text(encoding="utf-8"))
                    run_fixture.send_signal(number)
                    run_fixture.communicate(timeout=30)
                finally:
                    run_fixture.kill()
                    run_fixture.wait()
                self.assertEqual(run_fixture.returncode, 128 + number)
                self.assertTrue(subprocesses.ended_within(said["child"]))
                self.assertTrue(subprocesses.ended_within(said["worker"]))

    def test_the_run_killed_outright_leaves_nothing_running(self):
        # It can stop nothing itself: its workers see it gone.
        with tempfile.TemporaryDirectory() as folder:
            run_fixture, said = self.run_fixture(folder, "HangsWithAChild", jobs=2)
            try:
                end = time.monotonic() + 50
                while not said.exists() and run_fixture.poll() is None and time.monotonic() < end:
                    time.sleep(0.05)
                said = json.loads(said.read_text(encoding="utf-8"))
                listed = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True).stdout
                pairs = [line.split() for line in listed.splitlines()]
                started = [int(pid) for pid, parent in pairs if int(parent) == run_fixture.pid]
            finally:
                run_fixture.kill()
                run_fixture.communicate(timeout=20)
            self.assertIn(said["worker"], started)
            self.assertGreaterEqual(len(started), 3)   # both workers, multiprocessing's resource tracker
            for pid in (*started, said["child"]):
                self.assertTrue(subprocesses.ended_within(pid), pid)

    def test_the_run_killed_outright_leaves_nothing_a_stopped_test_started(self):
        # Noted before the only worker now running, which took the place of the one stopped.
        with tempfile.TemporaryDirectory() as folder:
            run_fixture, said = self.run_fixture(folder, "IsStoppedWithAChild", "HangsWithAChild")
            try:
                end = time.monotonic() + 50
                while not said.exists() and run_fixture.poll() is None and time.monotonic() < end:
                    time.sleep(0.05)
                running = json.loads(said.read_text(encoding="utf-8"))
                stopped = json.loads(Path(f"{said}.stopped").read_text(encoding="utf-8"))
                self.assertNotEqual(stopped["worker"], running["worker"])
                self.assertIsNotNone(subprocesses.started(stopped["child"]))
            finally:
                run_fixture.kill()
                run_fixture.communicate(timeout=20)
            for pid in (running["worker"], running["child"], stopped["child"]):
                self.assertTrue(subprocesses.ended_within(pid), pid)

    def test_a_run_under_nohup_lives_through_a_hang_up(self):
        # SIGHUP ignored when it started: left ignored, not made an end.
        with tempfile.TemporaryDirectory() as folder:
            run_fixture, said = self.run_fixture(folder, "HangsWithAChild", ignore_hang_up=True)
            try:
                end = time.monotonic() + 50
                while not said.exists() and run_fixture.poll() is None and time.monotonic() < end:
                    time.sleep(0.05)
                said = json.loads(said.read_text(encoding="utf-8"))
                run_fixture.send_signal(signal.SIGHUP)
                with self.assertRaises(subprocess.TimeoutExpired):
                    run_fixture.wait(timeout=2)
                run_fixture.send_signal(signal.SIGTERM)
                run_fixture.communicate(timeout=30)
            finally:
                run_fixture.kill()
                run_fixture.wait()
            self.assertEqual(run_fixture.returncode, 128 + signal.SIGTERM)
            self.assertTrue(subprocesses.ended_within(said["child"]))

    def test_a_worker_killed_ends_the_run_naming_its_test(self):
        # As the kernel kills one, short of memory.
        with tempfile.TemporaryDirectory() as folder:
            run_fixture, said = self.run_fixture(folder, "Passes", "HangsWithAChild")
            try:
                end = time.monotonic() + 50
                while not said.exists() and run_fixture.poll() is None and time.monotonic() < end:
                    time.sleep(0.05)
                said = json.loads(said.read_text(encoding="utf-8"))
                os.kill(said["worker"], signal.SIGKILL)
                out, err = run_fixture.communicate(timeout=20)
            finally:
                run_fixture.kill()
                run_fixture.wait()
        self.assertEqual(run_fixture.returncode, 1, out + err)
        self.assertIn("ERROR: repo.runner_fixture.HangsWithAChild.test_hangs_with_a_child_running", out)
        self.assertIn("killed by SIGKILL", out)
        self.assertIn("Ran 1 tests", out)   # the one already in
        self.assertIn("FAILED (failures=0, errors=1)", out)
        self.assertTrue(subprocesses.ended_within(said["child"]))

    def test_a_worker_killed_between_tests_ends_the_run(self):
        # It waits for a test holding what multiprocessing's own pool shares
        # between its workers: that pool then never closed.
        with tempfile.TemporaryDirectory() as folder:
            run_fixture, _ = self.run_fixture(folder, "HangsWithTheOtherWorkerKilled", jobs=2)
            try:
                out, err = run_fixture.communicate(timeout=30)
            finally:
                run_fixture.kill()
                run_fixture.wait()
        self.assertEqual(run_fixture.returncode, 1, out + err)
        self.assertIn("ERROR: (a worker with no test)", out)
        self.assertIn("killed by SIGKILL", out)

    def test_a_test_given_to_a_worker_as_it_ended_is_not_blamed(self):
        with tempfile.TemporaryDirectory() as folder:
            run_fixture, _ = self.run_fixture(folder, "PassesThenItsWorkerIsKilled", "Passes")
            try:
                out, err = run_fixture.communicate(timeout=50)
            finally:
                run_fixture.kill()
                run_fixture.wait()
        self.assertEqual(run_fixture.returncode, 1, out + err)
        self.assertIn("ERROR: (a worker with no test)", out)
        self.assertIn("Its process ended between tests: killed by SIGKILL", out)
        self.assertIn("with no result from 1 more", out)   # said to be not run
        self.assertNotIn("test_passes\n", out)
        self.assertIn("Ran 1 tests", out)

    def test_a_stuck_test_is_stopped_and_the_rest_still_run(self):
        # The limit is the passing test's too: on a computer so busy that it
        # took longer than the first, it is given more.
        for limit in ("2", "20"):
            with tempfile.TemporaryDirectory() as folder:
                run_fixture, _ = self.run_fixture(folder, "HangsWithAChild", "Passes", options=["--timeout", limit])
                try:
                    out, err = run_fixture.communicate(timeout=50)
                finally:
                    run_fixture.kill()
                    run_fixture.wait()
            if "Ran 1 tests" in out:
                break
        self.assertEqual(run_fixture.returncode, 1, out + err)
        self.assertIn(f"Still running after {limit} s: stopped. Where each thread was:", out)
        self.assertIn("in test_hangs_with_a_child_running", out)
        self.assertIn("Ran 1 tests", out)

    @staticmethod
    def run_fixture(folder: str, *tests: str, jobs: int = 1, options: Sequence[str] = (),
                    ignore_hang_up: bool = False) -> tuple[subprocess.Popen, Path]:
        """runner_fixture's `tests` run through tests/run.py, its times kept
        in `folder` rather than your captures/, as are its temporary folders,
        which a run killed outright leaves - with SIGHUP ignored, as nohup
        starts it, if `ignore_hang_up`: the run, and where a test says what
        it was given."""
        said = Path(folder) / "said.json"
        code = ("import run, sys; from pathlib import Path; run.TIMES = Path(sys.argv[1]) / 'times.json'; "
                "sys.exit(run.main(sys.argv[2:]))")
        names = [f"repo.runner_fixture.{test}" for test in tests]
        env = {name: value for name, value in os.environ.items() if name != subprocesses.GROUPS}
        # Set either way: these tests may run under nohup themselves.
        hang_up = signal.SIG_IGN if ignore_hang_up else signal.SIG_DFL
        env = {**env, "RUNNER_FIXTURE": str(said), "TMPDIR": folder}
        return subprocess.Popen([sys.executable, "-c", code, folder, "-j", str(jobs), *options, *names], cwd=run.TESTS,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env,
                                preexec_fn=lambda: signal.signal(signal.SIGHUP, hang_up)), said


if __name__ == "__main__":
    unittest.main()

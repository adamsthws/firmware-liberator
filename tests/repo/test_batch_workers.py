import ast
import contextlib
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.subprocesses import alive
from tools.repo import batch_workers, emulator_harness, process_group, remote_tree


class WorkersTests(unittest.TestCase):
    def test_the_batch_stopping_error_is_the_harnesss_so_a_helpers_silence_lets_it_through(self):
        self.assertIs(batch_workers.BatchStopping, emulator_harness.BatchStopping)

    def test_workers_for_a_suite_say_what_they_have_to_on_the_screen(self):
        with mock.patch("builtins.print") as printed:
            batch_workers.printing().stop("a reason")
        printed.assert_called_once_with("batch: stopping - a reason", flush=True)

    def test_a_batch_whose_workers_all_finish_ends_quietly(self):
        said = []
        workers = batch_workers.Workers(say=said.append)
        done = []
        for n in range(3):
            workers.add(done.append, n).start()
        workers.join()
        workers.end()
        self.assertEqual((sorted(done), said), ([0, 1, 2], []))

    def test_a_worker_that_dies_stops_the_others_and_the_batch_exits_non_zero(self):
        said = []
        workers = batch_workers.Workers(say=said.append)
        told = []

        def dies():
            raise OSError(28, "No space left on device")

        def works():   # between scenarios: told to take no more
            told.append(workers.stopping.wait(5) and not workers.going())
        workers.add(works).start()
        workers.add(dies).start()
        workers.join()
        self.assertEqual(told, [True])
        self.assertEqual(len(said), 1)
        self.assertIn("a worker died: OSError(28", said[0])
        with self.assertRaises(SystemExit) as stopped:
            workers.end()
        self.assertIn("No space left on device", str(stopped.exception.code))

    def test_only_the_first_reason_is_said(self):
        said = []
        workers = batch_workers.Workers(say=said.append)
        workers.stop("disk full")
        workers.stop("another")
        self.assertEqual(said, ["batch: stopping - disk full"])
        self.assertFalse(workers.going())


    def test_a_worker_that_is_told_to_stop_while_starting_is_no_death(self):
        said = []
        workers = batch_workers.Workers(say=said.append)
        workers.terminated.set()

        def starts():
            workers.register("a")
            self.fail("started")
        workers.add(starts).start()
        workers.join()
        workers.end()
        self.assertEqual(said, [])

    def test_without_a_stopper_a_batch_never_waits_for_one_that_will_not_come(self):
        workers = batch_workers.Workers(say=lambda line: None)
        workers.terminated.set()   # as a test, or nothing, sets it: no stop_on_signals was called
        self.assertFalse(workers.defer_if_cut_off())
        workers.end()
        with self.assertRaises(batch_workers.BatchStopping), workers.guard():
            raise batch_workers.BatchStopping

    def test_the_guard_changes_nothing_for_a_batch_not_told_to_stop(self):
        workers = batch_workers.Workers(say=lambda line: None)
        with workers.guard():
            pass
        with self.assertRaises(SystemExit), workers.guard():
            raise SystemExit("not made")

    def test_a_stop_inside_a_slot_that_fails_is_said_and_stops_the_batch_but_raises_nothing(self):
        said = []
        workers = batch_workers.Workers(say=said.append)
        workers.stopped_in_slot("instance 3", lambda: None)
        self.assertTrue(workers.going())

        def fails():
            raise batch_workers.emulator_harness.DockerSilent("a-1 still there after a stop")
        workers.stopped_in_slot("instance 3", fails)
        self.assertFalse(workers.going())
        self.assertIn("instance 3: its emulator could not be stopped", workers.why)
        self.assertIn("a-1 still there after a stop", workers.why)
        self.assertEqual(sum("a-1 still there" in line for line in said), 1, "said once, with the batch's stop")
        self.assertIn("batch: stopping - instance 3", " ".join(said))
        # A second one, the batch stopping already: stop() says nothing more, so this says its own.
        workers.stopped_in_slot("instance 4", fails)
        self.assertIn("instance 4: a-1 still there after a stop", said)

    def test_the_names_of_what_is_started_are_kept(self):
        workers = batch_workers.Workers(say=lambda line: None)
        workers.register("a", "b")
        workers.register("a")
        self.assertEqual(sorted(workers._containers), ["a", "b"])


class StopOnSignalsTests(unittest.TestCase):
    """A batch told to stop, with TERM or a Ctrl-C: nothing more started or
    recorded, every container it has started stopped, all together, within the
    time remote_tree allows."""

    def setUp(self):
        self.exits, self.exited = [], threading.Event()
        patcher = mock.patch.object(batch_workers.os, "_exit", side_effect=self.leave)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.said = []
        self.workers = batch_workers.Workers(say=self.said.append)
        for name, value in (("SETTLE", 0.1), ("RESTOP", 0.05), ("TERM_SLACK", 1)):   # not the seconds a real batch waits
            patcher = mock.patch.object(batch_workers, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def leave(self, status):
        self.exits.append(status)
        self.exited.set()

    def term(self, stop_container, grace=0):
        """The handler stop_on_signals() installs: the one for every signal of SIGNALS."""
        with mock.patch.object(batch_workers.signal, "signal") as install:
            self.workers.stop_on_signals(stop_container, grace)
        installed = {call.args[0]: call.args[1] for call in install.call_args_list}
        self.assertEqual(set(installed), {signal.SIGTERM, signal.SIGINT})
        self.assertEqual(len(set(installed.values())), 1, "one handler, for both alike")
        return installed[signal.SIGTERM]

    def told(self, handler, number=signal.SIGTERM):
        """TERM (or another signal), and the exit it leads to."""
        handler(number, None)
        self.assertTrue(self.exited.wait(10), "the batch did not exit")

    def test_term_says_so_once_stops_the_batch_stops_every_container_together_and_exits_with_the_signal(self):
        self.workers.register("a", "b", "c")
        together = threading.Barrier(3, timeout=5)   # all three at once, or none passes
        stopped = []

        def stop(name):
            together.wait()
            stopped.append(name)
            return True
        self.told(self.term(stop))
        self.assertEqual(sorted(stopped), ["a", "b", "c"])
        self.assertEqual(self.exits, [128 + signal.SIGTERM])
        self.assertEqual(self.said, ["batch: stopping on TERM"])
        self.assertFalse(self.workers.going())
        self.assertTrue(self.workers.cut_off())
        with self.assertRaises(batch_workers.BatchStopping):
            self.workers.register("d")

    def test_a_ctrl_c_stops_the_batch_as_term_does_and_exits_with_its_own_status(self):
        self.workers.register("a", "b")
        stopped = []
        self.told(self.term(lambda name: stopped.append(name) or True), signal.SIGINT)
        self.assertEqual(sorted(stopped), ["a", "b"])
        self.assertEqual(self.exits, [128 + signal.SIGINT])
        self.assertEqual(self.said, [f"batch: stopping on {batch_workers.SIGNALS[signal.SIGINT]}"])
        self.assertTrue(self.workers.cut_off())
        written = []
        self.assertFalse(self.workers.record(written.append, "a row"))
        self.assertEqual(written, [])

    def test_from_the_signal_on_nothing_is_recorded_or_started_though_the_stopper_is_not_awake_yet(self):
        # A terminal's Ctrl-C ends the batch's own children with it: a scenario may go on at once.
        handler = self.term(lambda name: True)
        with self.workers._lock:   # the stopper cannot stop anything yet
            handler(signal.SIGINT, None)
            self.assertTrue(self.workers.cut_off())
        written = []
        self.assertFalse(self.workers.record(written.append, "a row"))
        with self.assertRaises(batch_workers.BatchStopping):
            self.workers.register("a")
        self.assertTrue(self.exited.wait(10))
        self.assertEqual(written, [])

    def test_a_container_registered_for_a_long_run_but_not_there_yet_is_stopped_the_second_time(self):
        # register() holds nothing under way: a run of the tool may take an hour. The container
        # it starts appears after the first stops, and the second is for it.
        self.workers.register("a")
        exists, calls, first_stopped = set(), [], threading.Event()

        def appears():
            first_stopped.wait(5)
            exists.add("a")
        threading.Thread(target=appears, daemon=True).start()

        def stop(name):
            calls.append(name in exists)
            exists.discard(name)
            first_stopped.set()
            return calls[-1]   # whether there was one to stop
        with mock.patch.object(batch_workers, "SETTLE", 0.5):   # the container is there long before the second stop
            self.told(self.term(stop))
        self.assertEqual(calls, [False, True])
        self.assertEqual(exists, set())

    def test_a_container_whose_first_stop_failed_is_stopped_again_at_the_settling(self):
        self.workers.register("a")
        calls = []

        def stop(name):
            calls.append(name)
            if len(calls) == 1:
                raise OSError("Docker did not answer")
            return True
        self.told(self.term(stop))
        self.assertEqual(calls, ["a", "a"])

    def test_the_end_of_a_batch_told_to_stop_waits_for_the_stopper_and_exits_nothing_itself(self):
        # Else the main thread would report and raise SystemExit (exit 1) while the stopper, a
        # daemon thread, was still stopping the containers - and end with the interpreter.
        self.workers.register("a")
        stopped = []
        order = []
        handler = self.term(lambda name: stopped.append(name) or True)
        handler(signal.SIGTERM, None)
        self.workers.end()    # returns only once the stopper has exited (here: its patched exit)
        order.append(("end", list(stopped), list(self.exits)))
        self.assertEqual(order, [("end", ["a"], [128 + signal.SIGTERM])])

    def test_a_batch_not_told_to_stop_ends_as_it_did(self):
        self.workers.stop("a reason")
        with self.assertRaises(SystemExit):
            self.workers.end()

    def test_a_failing_say_does_not_keep_the_stops_from_being_made_nor_the_exit(self):
        self.workers.say = lambda line: (_ for _ in ()).throw(OSError(28, "No space left on device"))
        stopped = []
        self.workers.register("a")
        self.told(self.term(lambda name: stopped.append(name) or True))
        self.assertEqual((stopped, self.exits), (["a"], [128 + signal.SIGTERM]))
        self.assertTrue(self.workers.cut_off())

    def test_what_fails_in_the_stops_does_not_keep_the_exit_either(self):
        self.workers.register("a")

        def stop(name):
            calls.append(name)
            raise OSError("Docker is gone")
        calls = []
        self.told(self.term(stop))
        self.assertEqual(self.exits, [128 + signal.SIGTERM])
        self.assertGreater(len(calls), 2, "tried again each RESTOP")
        failures = [line for line in self.said if "stopping a failed" in line]
        self.assertEqual(len(failures), 1, "said once, not at every try")
        self.assertIn("Docker is gone", failures[0])

    def test_the_second_stops_leave_alone_a_container_whose_first_stop_is_still_going(self):
        self.workers.register("a", "b")
        calls, release = [], threading.Event()
        self.addCleanup(release.set)

        def stop(name):
            calls.append(name)
            if name == "a":
                release.wait(5)   # still going at the settling
                return True
            return False          # "b" found nothing to stop: it is stopped again
        self.told(self.term(stop))
        self.assertEqual(calls.count("a"), 1)
        self.assertGreater(calls.count("b"), 1)

    def test_a_container_that_appears_a_second_after_the_settling_is_still_stopped(self):
        # A start under way as TERM came may take longer than SETTLE to make its container.
        self.workers.register("a")
        exists, calls = set(), []
        threading.Timer(0.2 + 1.0, exists.add, ("a",)).start()

        def stop(name):
            calls.append(name in exists)
            exists.discard(name)
            return calls[-1]
        with mock.patch.object(batch_workers, "SETTLE", 0.2), mock.patch.object(batch_workers, "TERM_SLACK", 4):
            self.told(self.term(stop))
        self.assertEqual((calls[-1], exists), (True, set()))
        self.assertGreater(len(calls), 2)

    def test_a_container_no_stop_ever_finds_holds_the_exit_to_the_deadline_and_no_further(self):
        self.workers.register("a")
        began = time.monotonic()
        with mock.patch.object(batch_workers, "TERM_SLACK", 0.6):
            self.told(self.term(lambda name: False))
        self.assertGreaterEqual(time.monotonic() - began, 0.6)
        self.assertLess(time.monotonic() - began, 5)

    def test_without_a_stop_given_the_harness_stops_with_the_grace_given(self):
        from tools.repo import emulator_harness
        self.workers.register("a")
        with mock.patch.object(emulator_harness, "stop", return_value=True) as stop:
            self.told(self.term(None, grace=7))
        stop.assert_called_once_with("a", grace=7)

    def test_the_guard_of_a_batch_told_to_stop_waits_for_the_stopper_and_whatever_ended_it(self):
        # A normal end, a SystemExit and a BatchStopping alike: nothing leaves before the exit.
        for ending in (None, SystemExit("not made"), batch_workers.BatchStopping()):
            with self.subTest(ending=ending):
                self.exits.clear()
                self.exited.clear()
                workers = batch_workers.Workers(say=lambda line: None)
                self.workers = workers
                stopped = []
                handler = self.term(lambda name: stopped.append(name) or True)
                workers.register("a")
                with contextlib.suppress(SystemExit), workers.guard():   # a SystemExit goes on, after the wait
                    handler(signal.SIGTERM, None)
                    if ending is not None:
                        raise ending
                self.assertEqual((stopped, self.exits), (["a"], [128 + signal.SIGTERM]),
                                 "the stopper had exited before the guard let go")

    def test_the_guard_waits_for_the_stopper_when_any_other_exception_ends_the_work(self):
        # Else the main thread exits 1 with its traceback while the stopper is mid-stop.
        stopped = []
        handler = self.term(lambda name: stopped.append(name) or True)
        self.workers.register("a")
        with self.assertRaises(KeyError), self.workers.guard():
            handler(signal.SIGTERM, None)
            raise KeyError("a bug")
        self.assertEqual((stopped, self.exits), (["a"], [128 + signal.SIGTERM]),
                         "the stopper had exited before the guard let go")

    def test_the_guard_lets_an_exception_through_at_once_where_the_batch_was_not_told_to_stop(self):
        self.term(lambda name: True)
        with self.assertRaises(KeyError), self.workers.guard():
            raise KeyError("a bug")
        self.assertEqual(self.exits, [])

    def test_a_worker_told_to_wait_for_the_stop_does_not_return(self):
        waiting = threading.Thread(target=self.workers.wait_to_be_stopped, daemon=True)
        waiting.start()
        waiting.join(0.3)
        self.assertTrue(waiting.is_alive())

    def test_the_handler_takes_no_lock_so_a_term_while_the_main_thread_holds_it_is_not_a_deadlock(self):
        # prep starts containers on the main thread: TERM may come as it holds the registry's lock.
        self.workers.register("a")
        stopped = []
        handler = self.term(lambda name: stopped.append(name) or True)
        with self.workers._lock:
            handler(signal.SIGTERM, None)   # returns at once, though the lock is held
            self.assertFalse(self.exited.wait(0.3), "the stopper waits for the lock, which the handler never needs")
        self.assertTrue(self.exited.wait(10))
        self.assertEqual(stopped, ["a"])

    def test_the_handler_drives_the_real_stops_through_a_fake_docker(self):
        # What `docker` is asked, from the registry to the exit.
        from tools.repo import emulator_harness
        asked = []

        def docker(command, **_):
            asked.append(command[1:])
            return mock.Mock(returncode=0, stdout="", stderr="")
        self.workers.register("autoflash-emu-7", "autoflash-emu-7-api")
        handler = self.term(emulator_harness.stop, emulator_harness.STOP_GRACE)   # as stop_on_signals()'s defaults
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=docker):
            self.told(handler)
        stops = sorted(call[3] for call in asked if call[0] == "stop")
        self.assertEqual(stops, ["autoflash-emu-7", "autoflash-emu-7-api"])
        self.assertEqual(self.exits, [128 + signal.SIGTERM])

    def test_a_container_that_does_not_stop_holds_the_exit_for_no_longer_than_the_time_given(self):
        self.workers.register("a")
        release = threading.Event()
        self.addCleanup(release.set)
        handler = self.term(lambda name: release.wait(30), grace=0)
        with mock.patch.object(batch_workers, "TERM_SLACK", 0.5):
            began = time.monotonic()
            self.told(handler)
        self.assertLess(time.monotonic() - began, 5)

    def test_a_second_term_while_the_first_is_handled_does_nothing(self):
        self.workers.register("a")
        calls = []
        holder = {}

        def stop(name):
            calls.append(name)
            holder["handler"](signal.SIGTERM, None)   # another TERM, in the middle of it
            return True
        holder["handler"] = self.term(stop)
        self.told(holder["handler"])
        self.assertEqual(self.said, ["batch: stopping on TERM"])   # and a Ctrl-C after TERM does nothing either
        holder["handler"](signal.SIGINT, None)
        self.assertEqual(len(self.exits), 1)
        self.assertEqual((len(self.exits), calls), (1, ["a"]))

    def test_an_idle_workers_emulator_that_was_stopped_is_not_waited_for_to_the_deadline(self):
        # Its name released at its stop: else the stop at TERM finds no container, and the exit waits for
        # the deadline (TERM_SLACK) for one that never comes.
        self.workers.register("idle", "busy")
        with mock.patch.object(batch_workers.emulator_harness, "stop", return_value=True) as stopped:
            self.assertTrue(self.workers.stop_containers("idle"))
        stopped.assert_called_once_with("idle")
        calls = []

        def stop(name):
            calls.append(name)
            return name == "busy"   # "idle" is long gone: none to find
        began = time.monotonic()
        self.told(self.term(stop))
        self.assertEqual(calls, ["busy"])
        self.assertLess(time.monotonic() - began, batch_workers.TERM_SLACK * 0.8)

    def test_a_name_stays_in_the_registry_where_its_stop_was_not_confirmed(self):
        self.workers.register("a")
        with mock.patch.object(batch_workers.emulator_harness, "stop",
                               side_effect=batch_workers.emulator_harness.DockerSilent("no answer")), \
                self.assertRaises(batch_workers.emulator_harness.DockerSilent):
            self.workers.stop_containers("a")
        self.assertEqual(self.workers._containers, {"a"})

    def test_a_name_released_is_registered_again_by_the_next_start(self):
        self.workers.register("a")
        self.workers.release("a", "never-registered")
        self.assertEqual(self.workers._containers, set())
        self.workers.register("a")
        self.assertEqual(self.workers._containers, {"a"})

    def test_a_batch_with_nothing_registered_exits_without_the_settling_wait(self):
        started = time.monotonic()
        with mock.patch.object(batch_workers, "SETTLE", 30), mock.patch.object(batch_workers, "TERM_SLACK", 60):
            self.told(self.term(lambda name: self.fail("nothing to stop")))
        self.assertLess(time.monotonic() - started, 10, "it waited for the settling with nothing to stop")
        self.assertEqual(self.exits, [128 + signal.SIGTERM])

    def test_it_is_installed_from_the_main_thread_only(self):
        failed = []

        def install():
            try:
                self.workers.stop_on_signals(print, 1)
            except RuntimeError as exc:
                failed.append(exc)
        thread = threading.Thread(target=install)
        thread.start()
        thread.join()
        self.assertEqual(len(failed), 1)


class RunGroupTests(unittest.TestCase):
    """A run's process group, outside the batch's own, stopped by the batch
    when it is told to stop with TERM or a Ctrl-C."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pid = Path(tmp.name, "pid")
        for name, value in (("TERM_WAIT", 0.5), ("KILL_WAIT", 0.5)):   # not a real run's seconds
            patcher = mock.patch.object(process_group, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def running(self, workers):
        """A run started by run_group() in a thread of its own, with a double-forked child that writes
        its pid: its status (a list the thread fills), its group, and that child's pid, once written."""
        statuses = []
        command = ["sh", "-c", f"(sleep 417 & echo $! > {self.pid}); exec sleep 418"]
        runner = threading.Thread(target=lambda: statuses.append(workers.run_group(command, 60)), daemon=True)
        runner.start()
        deadline = time.monotonic() + 10
        while not (self.pid.exists() and self.pid.read_text(encoding="utf-8").strip() and workers._groups) \
                and time.monotonic() < deadline:
            time.sleep(0.05)
        group, = workers._groups
        child = int(self.pid.read_text(encoding="utf-8"))
        self.addCleanup(self.end, group, child)
        return runner, statuses, group, child

    def end(self, group, child):
        """Whatever is left, by its exact number."""
        with contextlib.suppress(ProcessLookupError):
            os.kill(child, signal.SIGKILL)
        with contextlib.suppress(ProcessLookupError):   # gone, or going (a member not yet reaped)
            os.killpg(group.process.pid, signal.SIGKILL)

    def told_to_stop(self, workers):
        """The handler stop_on_signals() installs on `workers`, which exits by returning."""
        with mock.patch.object(batch_workers.signal, "signal") as install:
            workers.stop_on_signals(lambda name: True, 0)
        return install.call_args.args[1]

    @unittest.skipUnless(Path("/proc/self/stat").exists(), "needs /proc to tell a process gone")
    def test_term_or_a_ctrl_c_stops_every_runs_group_before_the_exit(self):
        for number in batch_workers.SIGNALS:
            with self.subTest(signal=batch_workers.SIGNALS[number]):
                exits = []
                workers = batch_workers.Workers(say=lambda line: None, leave=exits.append)
                handler = self.told_to_stop(workers)
                runner, statuses, group, child = self.running(workers)
                handler(number, None)
                self.assertTrue(workers._left.wait(10), "the batch did not exit")
                self.assertEqual(exits, [128 + number])
                self.assertTrue(group.empty(), "the exit came before the run's group was stopped")
                self.assertFalse(alive(child))
                runner.join(10)
                self.assertEqual(statuses, [-signal.SIGTERM])
                # A worker's scenario tries again at once after its run was stopped, in a group the
                # terminal's Ctrl-C does not reach: started, it would outlive the batch.
                with mock.patch.object(process_group, "Group") as made, \
                        self.assertRaises(batch_workers.BatchStopping):
                    workers.run_group(["true"], 60)
                made.assert_not_called()
                with self.assertRaises(batch_workers.BatchStopping):
                    workers.register("emulator-1")
                self.pid.unlink()

    @unittest.skipUnless(Path("/proc/self/stat").exists(), "needs /proc to tell a process gone")
    def test_a_ctrl_c_to_the_process_stops_its_runs_and_exits_130_wherever_its_main_thread_is(self):
        # Seen: a Ctrl-C as an Espressif batch slept between starting its workers raised
        # KeyboardInterrupt in its main thread; the workers, under way, wrote rows and left an
        # emulator up for minutes. The main thread here waits as a batch's does between them.
        batch = Path(self.pid.parent, "batch.py")
        batch.write_text("import sys, time\n"
                         f"sys.path.insert(0, {str(Path(__file__).resolve().parents[2])!r})\n"
                         "from tools.repo import batch_workers\n"
                         "workers = batch_workers.Workers()\n"
                         "workers.stop_on_signals(lambda name: True, 0)\n"
                         "def worker():\n"
                         f"    workers.run_group(['sh', '-c', '(sleep 417 & echo $! > {self.pid}); exec sleep 418'], 60)\n"
                         "    workers.record(print, 'a row after the Ctrl-C')\n"
                         "workers.add(worker).start()\n"
                         "with workers.guard():\n"
                         "    time.sleep(60)\n",
                         encoding="utf-8")
        process = subprocess.Popen([sys.executable, str(batch)], stdout=subprocess.PIPE, text=True)
        self.addCleanup(lambda: process.poll() is None and process.kill())
        deadline = time.monotonic() + 10
        while not (self.pid.exists() and self.pid.read_text(encoding="utf-8").strip()) and time.monotonic() < deadline:
            time.sleep(0.05)
        child = int(self.pid.read_text(encoding="utf-8"))
        self.addCleanup(lambda: alive(child) and os.kill(child, signal.SIGKILL))
        process.send_signal(signal.SIGINT)
        out, _ = process.communicate(timeout=30)
        self.assertEqual(process.returncode, 128 + signal.SIGINT)
        self.assertFalse(alive(child))
        self.assertEqual(out.splitlines(), ["batch: stopping on Ctrl-C"])

    def test_a_group_its_wait_is_done_with_is_never_signalled_again_though_a_member_survived(self):
        # Once that member ends, the group's number is free, and may be another's group when a TERM
        # or a Ctrl-C comes: a stop then would signal someone else's processes.
        for ended in ({"return_value": 0}, {"side_effect": process_group.OverLimit(["x"], 1, emptied=False)}):
            with self.subTest(ended=ended), mock.patch.object(process_group, "Group") as made:
                group = made.return_value
                group.wait.configure_mock(**ended)
                group.empty.return_value = False   # a member survived the wait's KILL
                workers = batch_workers.Workers(say=lambda line: None, leave=lambda status: None)
                with contextlib.suppress(process_group.OverLimit):
                    workers.run_group(["x"], 1)
                group.stop.reset_mock()
                self.told_to_stop(workers)(signal.SIGINT, None)
                self.assertTrue(workers._left.wait(10))
                group.stop.assert_not_called()

    def test_a_runs_group_is_stopped_inside_the_batchs_deadline_and_that_inside_remote_trees_wait(self):
        deadline = emulator_harness.STOP_GRACE + batch_workers.TERM_SLACK
        self.assertLess(process_group.TERM_WAIT + process_group.KILL_WAIT, deadline)
        self.assertLess(deadline, remote_tree.STOP_WAIT)


class RecordTests(unittest.TestCase):
    def test_a_result_is_written_unless_the_batch_was_told_to_stop_and_never_after(self):
        workers = batch_workers.Workers(say=lambda line: None)
        written = []
        self.assertTrue(workers.record(lambda: written.append(1)))
        workers.terminated.set()
        self.assertFalse(workers.record(lambda: written.append(2)))
        self.assertEqual(written, [1])

    def test_a_result_being_written_as_the_signal_comes_is_written_whole_before_anything_is_stopped(self):
        # The handler takes no lock; the stopper takes record()'s before it stops anything.
        exited, events = threading.Event(), []
        workers = batch_workers.Workers(say=lambda line: None,
                                        leave=lambda status: exited.set())
        workers.register("a")
        with mock.patch.object(batch_workers.signal, "signal") as install:
            workers.stop_on_signals(lambda name: events.append("stopped") or True, 0)
        handler = install.call_args.args[1]
        settling = mock.patch.object(batch_workers, "SETTLE", 0.05)   # not the seconds a real batch waits
        settling.start()
        self.addCleanup(settling.stop)

        def write():
            handler(signal.SIGTERM, None)   # TERM comes while the result is being written
            time.sleep(0.2)                 # long enough for the stopper to stop, were it not waiting
            events.append("written")
        self.assertTrue(workers.record(write))
        self.assertTrue(exited.wait(10))
        self.assertEqual(events, ["written", "stopped"])
        self.assertFalse(workers.record(events.append, "after"))


class PrepWiringTests(unittest.TestCase):
    """The Espressif suite's run_start (make_start's run), which runs a script outside the
    scenarios' own paths (a source test: it starts a real emulator)."""

    def make_start(self):
        path = Path(__file__).resolve().parents[2] / "tools/espressif/emulator/fault_suite.py"
        tree = ast.parse(path.read_text(encoding="utf-8"))
        return next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "run_start")

    def test_a_prep_releases_its_emulators_name_only_once_a_stop_confirmed_it_gone(self):
        # The run's exit trap may have failed to stop it (or been killed with the run): the name stays
        # the batch's, for a TERM to stop, unless stop_containers() saw it gone.
        calls = [ast.unparse(node.func) for node in ast.walk(self.make_start()) if isinstance(node, ast.Call)]
        self.assertIn("crew.stop_containers", calls)
        self.assertNotIn("crew.release", calls)

    def test_a_prep_run_is_bounded_in_time_and_ends_what_it_started(self):
        calls = [ast.unparse(node.func) for node in ast.walk(self.make_start()) if isinstance(node, ast.Call)]
        self.assertEqual(calls.count("crew.run_group"), 1)
        self.assertNotIn("subprocess.call", calls)


if __name__ == "__main__":
    unittest.main()

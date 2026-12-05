"""What both fault suites share of an emulator's container."""
from __future__ import annotations

import subprocess
import unittest
from types import SimpleNamespace
from unittest import mock

from tools.repo import emulator_harness


def answer(returncode=0, stdout="", stderr=""):
    return SimpleNamespace(returncode=returncode, stdout=stdout, stderr=stderr)


class NoSleep(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(emulator_harness.time, "sleep")
        patcher.start()
        self.addCleanup(patcher.stop)


# What Docker says of a container it does not have: the words of Docker 29's
# inspect (seen), of its other commands, and of an inspect before it.
NOT_THERE_SAID = ("error: no such object: x", "Error response from daemon: No such container: x",
                  "Error: No such object: x")


class NotThereTests(unittest.TestCase):
    def test_every_wording_docker_has_for_what_it_does_not_have_is_known_in_any_case(self):
        for said in (*NOT_THERE_SAID, "Error response from daemon: No such image: x:latest",
                     "Error response from daemon: no such container: x"):
            with self.subTest(said=said):
                self.assertTrue(emulator_harness.not_there(said))

    def test_anything_else_docker_says_is_not_taken_for_none(self):
        for said in (None, "", "Error response from daemon: container x is not running",
                     "Cannot connect to the Docker daemon", "cat: /p: No such file or directory",
                     "removal of container x is already in progress"):
            with self.subTest(said=said):
                self.assertFalse(emulator_harness.not_there(said))


class DockerTests(NoSleep):
    def run_docker(self, *answers):
        return mock.patch.object(emulator_harness.subprocess, "run", side_effect=list(answers))

    def test_a_call_with_no_answer_in_time_is_none_and_every_call_has_a_timeout(self):
        with mock.patch.object(emulator_harness.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("docker", 1)) as run:
            self.assertIsNone(emulator_harness.docker("ps"))
        self.assertTrue(all(call.kwargs["timeout"] for call in run.call_args_list))

    def test_docker_not_installed_is_raised_by_every_call_as_it_is_not_taken_for_silence(self):
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=FileNotFoundError):
            for call in (emulator_harness.docker, emulator_harness.answered):
                with self.subTest(call=call.__name__), self.assertRaises(FileNotFoundError):
                    call("ps")

    def test_a_call_with_no_answer_is_made_again_a_bounded_number_of_times(self):
        late = subprocess.TimeoutExpired("docker", 1)
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=[late, late, answer(stdout="ok")]) as run:
            self.assertEqual(emulator_harness.docker_tried("ps").stdout, "ok")
        self.assertEqual(run.call_count, 3)
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=late) as run:
            self.assertIsNone(emulator_harness.docker_tried("ps"))
        self.assertEqual(run.call_count, emulator_harness.TRIES)

    def test_a_read_in_a_clean_up_is_one_try_and_a_few_seconds(self):
        with mock.patch.object(emulator_harness.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("docker", 1)) as run:
            self.assertIsNone(emulator_harness.container_file("x", "/p", quick=True))
        self.assertEqual(run.call_count, 1)
        self.assertEqual(run.call_args.kwargs["timeout"], emulator_harness.QUICK)

    def test_a_file_is_read_empty_where_it_is_not_there_and_unknown_where_docker_did_not_say(self):
        with self.run_docker(answer(stdout="text\n")):
            self.assertEqual(emulator_harness.container_file("x", "/p"), "text\n")
        for said in ("cat: /p: No such file or directory", *NOT_THERE_SAID):
            with self.run_docker(answer(1, stderr=said)):
                self.assertEqual(emulator_harness.container_file("x", "/p"), "", said)
        # A container that is stopped is not one gone: its log is not known to be empty.
        with self.run_docker(answer(1, stderr="Error response from daemon: container x is not running")):
            self.assertIsNone(emulator_harness.container_file("x", "/p"))
        # No answer, tried again and again: unknown, never an empty file.
        with mock.patch.object(emulator_harness.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("docker", 1)) as run:
            self.assertIsNone(emulator_harness.container_file("x", "/p"))
        self.assertEqual(run.call_count, emulator_harness.TRIES)
        with self.run_docker(answer(1, stderr="daemon failing")):
            self.assertIsNone(emulator_harness.container_file("x", "/p"))


class StopTests(NoSleep):
    def test_a_stop_asks_each_container_with_the_grace_and_waits_until_they_are_gone(self):
        with mock.patch.object(emulator_harness.subprocess, "run",
                               side_effect=[answer(), answer(), answer(stdout="id\n"), answer(stdout="")]) as run:
            self.assertTrue(emulator_harness.stop("a", "b"))   # there were some to stop
        calls = [call.args[0] for call in run.call_args_list]
        self.assertEqual(calls[:2], [["docker", "stop", "-t", str(emulator_harness.STOP_GRACE), name] for name in "ab"])
        self.assertEqual(calls[2][:3], ["docker", "ps", "-aq"])
        self.assertIn("name=^(a|b)$", calls[2])

    def test_a_stop_of_no_names_returns_at_once_with_no_docker_call(self):
        with mock.patch.object(emulator_harness.subprocess, "run") as run:
            self.assertFalse(emulator_harness.stop())
        run.assert_not_called()

    def test_a_stop_of_what_was_not_there_says_so(self):
        with mock.patch.object(emulator_harness.subprocess, "run",
                               side_effect=[answer(1, stderr="Error: No such container: a"), answer(stdout="")]):
            self.assertFalse(emulator_harness.stop("a"))

    def test_docker_not_answering_a_stop_is_an_error_never_taken_for_gone(self):
        # The next container must not be started over a live one.
        late = subprocess.TimeoutExpired("docker", 1)
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=late) as run:
            with self.assertRaises(emulator_harness.DockerSilent):
                emulator_harness.stop("a")
        self.assertEqual(run.call_count, emulator_harness.TRIES)
        # Asked whether it is gone, and no answer.
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=[answer()] + [late] * 3):
            with self.assertRaises(emulator_harness.DockerSilent):
                emulator_harness.stop("a")

    def test_a_container_that_is_still_there_after_a_stop_is_an_error(self):
        with mock.patch.object(emulator_harness.subprocess, "run",
                               side_effect=[answer()] + [answer(stdout="id\n")] * 30), \
                self.assertRaises(emulator_harness.DockerSilent):
            emulator_harness.stop("a")


class OneDockerSilentTests(unittest.TestCase):
    def test_the_emulator_limits_and_the_suites_raise_and_catch_one_class(self):
        from tools.repo import emulator_cap
        self.assertIs(emulator_cap.DockerSilent, emulator_harness.DockerSilent)


class RemoveAndCleanUpTests(NoSleep):
    def test_a_container_is_removed_forced_and_one_not_there_is_removed_already(self):
        with mock.patch.object(emulator_harness.subprocess, "run", return_value=answer()) as run:
            emulator_harness.remove("x")
        self.assertEqual(run.call_args.args[0], ["docker", "rm", "-f", "x"])
        for said in NOT_THERE_SAID:
            with self.subTest(said=said), \
                    mock.patch.object(emulator_harness.subprocess, "run", return_value=answer(1, stderr=said)) as run:
                emulator_harness.remove("x")
            self.assertEqual(run.call_count, 1, "gone: not asked again with ps")

    def test_a_removal_already_in_progress_counts_as_gone_and_another_failure_is_checked_with_ps(self):
        with mock.patch.object(emulator_harness.subprocess, "run",
                               return_value=answer(1, stderr="removal of container x is already in progress")):
            emulator_harness.remove("x")
        failed = answer(1, stderr="driver failed")
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=[failed, answer(stdout="")]):
            emulator_harness.remove("x")   # not listed any more: gone
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=[failed, answer(stdout="abc\n")]), \
                self.assertRaises(emulator_harness.DockerSilent):
            emulator_harness.remove("x")

    def test_a_removal_is_given_a_time_budget_like_a_stop_and_calls_nothing_once_it_is_spent(self):
        with mock.patch.object(emulator_harness, "STOP_EXTRA", -1), \
                mock.patch.object(emulator_harness.subprocess, "run") as run, \
                self.assertRaises(emulator_harness.DockerSilent):
            emulator_harness.remove("x")
        run.assert_not_called()

    def test_a_clean_up_runs_every_step_whatever_the_one_before_did_and_says_what_failed(self):
        said, ran = [], []

        def fails():
            raise emulator_harness.DockerSilent("no answer")
        emulator_harness.cleaned_up(said.append, lambda: ran.append(1), fails, lambda: ran.append(2))
        self.assertEqual(ran, [1, 2])
        self.assertEqual(len(said), 1)
        self.assertIn("no answer", said[0])

    def test_a_removal_docker_did_not_answer_is_an_error(self):
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=subprocess.TimeoutExpired("docker", 1)), \
                self.assertRaises(emulator_harness.DockerSilent):
            emulator_harness.remove("x")

    def test_a_clean_up_stop_says_what_failed_and_never_raises(self):
        with mock.patch.object(emulator_harness.subprocess, "run", return_value=answer()):
            self.assertIsNone(emulator_harness.stopped_if_it_can("x"))
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=subprocess.TimeoutExpired("docker", 1)):
            self.assertIn("did not answer stopping x", emulator_harness.stopped_if_it_can("x"))
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=OSError("docker: not found")):
            self.assertIn("docker: not found", emulator_harness.stopped_if_it_can("x"))   # any error, never raised


if __name__ == "__main__":
    unittest.main()

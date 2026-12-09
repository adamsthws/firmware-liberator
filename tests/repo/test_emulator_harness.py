"""What both fault suites share of an emulator's container."""
from __future__ import annotations

import contextlib
import io
import subprocess
import threading
import traceback
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.repo.emulator_fakes import containers, gone_beside_its_network, looked
from tools.checks.waits import wait_until
from tools.repo import emulator_harness, fault_verdicts
from tools.repo.emulator_harness import GONE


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

    def test_the_identity_is_the_id_gone_where_docker_says_so_and_unknown_where_it_cannot(self):
        with self.run_docker(answer(stdout="abc123 2026-12-04T10:00:00Z\n")) as run:
            self.assertEqual(emulator_harness.container_identity("x"), "abc123 2026-12-04T10:00:00Z")
        self.assertEqual(run.call_args.args[0],
                         ["docker", "inspect", "--type", "container", "-f", "{{.Id}} {{.State.StartedAt}}", "x"])
        for said in NOT_THERE_SAID:
            with self.subTest(said=said), self.run_docker(answer(1, stderr=said)):
                self.assertEqual(emulator_harness.container_identity("x"), GONE)
        with self.run_docker(answer(1, stderr="Cannot connect to the Docker daemon")):
            self.assertIsNone(emulator_harness.container_identity("x"))

    def test_a_container_gone_beside_a_network_of_its_name_is_gone_not_unknown(self):
        # A Beken instance's network has its device container's name: a bare inspect
        # would find the network and say nothing of the container.
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=gone_beside_its_network):
            self.assertEqual(emulator_harness.container_identity("autoflash-beken-emu-1"), GONE)

    def test_a_call_with_no_answer_in_time_is_none_and_every_call_has_a_timeout(self):
        with mock.patch.object(emulator_harness.subprocess, "run",
                               side_effect=subprocess.TimeoutExpired("docker", 1)) as run:
            self.assertIsNone(emulator_harness.docker("ps"))
            self.assertIsNone(emulator_harness.container_identity("x"))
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


# The most a test waits for the poll thread to look (a condition, not a sleep).
WAIT = 10


class EmulatorStartsTests(NoSleep):
    """Whether anything but the suite started a scenario's emulator again, and
    the router's log across the suite's own restarts."""

    def test_the_same_container_is_no_restart(self):
        starts = containers("a")
        starts.seen()
        starts.seen()
        self.assertFalse(looked(starts))
        self.assertTrue(starts.ever_up)

    def test_a_docker_restart_keeps_the_id_and_is_seen_by_the_time_it_started(self):
        starts = containers("abc 2026-12-04T10:00:00Z", "abc 2026-12-04T10:05:00Z")
        starts.seen()
        self.assertTrue(looked(starts))

    def test_another_container_with_none_expected_is_a_restart_from_outside(self):
        starts = containers("a", "b")
        starts.seen()
        self.assertTrue(looked(starts))

    def test_a_container_the_device_ended_itself_once_bricked_is_not_gone_from_outside(self):
        # Seen: an ESP8266 whose sector 0 was cut erased - bekensim refused its flash, and the
        # supervisor stopped with it - judged EMULATOR-RESTARTED before the device's end was said.
        starts = containers("a", GONE)
        starts.seen()
        self.assertTrue(looked(starts))
        starts = containers("a", GONE, "b")
        starts.seen()
        starts.ended_by_device()
        starts.seen()
        self.assertFalse(starts.outside)
        starts.seen()
        self.assertTrue(starts.outside, "one started again from outside is that still")

    def test_a_start_that_failed_with_no_container_at_all_is_unseen_not_outside(self):
        # The first start of a scenario, a tool or a script that never brought the emulator up.
        starts = containers(GONE)
        starts.seen(starting=True)
        self.assertFalse(looked(starts))
        self.assertTrue(starts.start_unseen)
        self.assertFalse(starts.ever_up)

    def test_a_restart_the_suite_made_is_not_one_from_outside_and_covers_one_only(self):
        starts = containers("a", "a", "b", "b", "c")
        starts.seen()
        starts.starting()
        starts.seen()
        self.assertFalse(starts.outside)
        starts.seen()
        self.assertFalse(starts.outside)
        self.assertFalse(starts.start_unseen)   # the start it expected came
        starts.seen()
        self.assertTrue(starts.outside)

    def test_one_put_there_from_outside_just_before_the_suites_own_restart_is_not_absorbed(self):
        # The suite's restart must not take the outside one for its own.
        starts = containers("a", "b", "c")
        starts.seen()
        starts.starting()   # looks first: "b" is not the "a" last seen
        starts.seen()       # the suite's own: "c"
        self.assertTrue(looked(starts))

    def test_one_put_there_from_outside_between_starting_and_the_suites_own_start_is_not_told_apart(self):
        # Documented: starting() looks, and what follows - the suite's own stop and start - is expected.
        starts = containers("a", "a", "c")   # "c" put there by anything, in that window
        starts.seen()
        starts.starting()
        self.assertFalse(looked(starts))

    def test_a_container_gone_is_a_restart_from_outside_even_the_first_time_and_never_up_is_said(self):
        # Seen: the run in progress was killed with its emulator, so the first look found none.
        starts = containers(GONE)
        self.assertTrue(looked(starts))
        self.assertFalse(starts.ever_up)
        starts = containers("a", GONE)
        starts.seen()
        self.assertTrue(looked(starts))
        self.assertTrue(starts.ever_up)

    def test_none_yet_where_the_suite_is_about_to_start_it_is_as_it_should_be(self):
        starts = containers(GONE, "a", "a")
        starts.seen(starting=True)
        self.assertFalse(starts.outside)
        starts.seen()
        self.assertFalse(looked(starts))

    def test_a_container_that_was_there_and_is_gone_when_the_suite_is_about_to_start_one_has_crashed(self):
        # Gone between two runs: no restart of the suite's, whatever the next run starts.
        starts = containers("a", GONE)
        starts.seen()
        starts.seen(starting=True)
        self.assertTrue(starts.outside)

    def test_the_restart_the_suite_expects_is_the_first_new_container_and_a_later_one_is_outside(self):
        # An outside `docker restart` in the middle of a run that began with the suite's own start.
        starts = containers("a", "a", "b", "c")
        starts.seen()
        starts.starting()
        starts.seen(polling=True)   # the suite's own: used up
        self.assertFalse(starts.outside)
        starts.seen(polling=True)   # another one, in the middle of the run
        self.assertTrue(starts.outside)

    def test_a_restart_expected_that_never_came_is_the_suites_own_failure_and_not_kept_for_a_later_one(self):
        starts = containers("a", "a", "a", "b")
        starts.seen()
        starts.starting()
        starts.seen()   # the look at the end: no new container, so the suite's start did not come
        self.assertFalse(starts.outside)
        self.assertTrue(starts.run_never_started)   # the old one stands: the tool never reached its stop
        self.assertFalse(starts.start_unseen)
        starts.seen()
        self.assertTrue(starts.outside)   # not kept: an outside restart after it is one
        self.assertTrue(starts.run_never_started)   # the flag, though, stays set for the scenario

    def test_a_start_unseen_stays_said_for_the_scenario_whatever_a_later_look_finds(self):
        starts = containers("a", "a", GONE, "b")
        starts.seen()
        starts.starting()
        starts.seen()   # the end: the suite's start never came
        self.assertTrue(starts.start_unseen)
        starts.seen()   # a later look finds a container: the flag is not cleared
        self.assertTrue(starts.start_unseen)

    def test_a_stop_not_confirmed_and_a_container_gone_at_the_end_is_not_an_outside_restart(self):
        starts = containers("a", "a", GONE)
        starts.seen()
        starts.starting()
        starts.not_started()   # the suite's own stop failed: whether it took the container is not known
        starts.seen()
        self.assertTrue(starts.stop_unconfirmed)
        self.assertFalse(starts.outside)
        self.assertFalse(starts.start_unseen)

    def test_the_suites_own_stop_that_fails_is_a_stop_not_confirmed_and_is_raised_on(self):
        starts = containers("a", "a", "a")
        starts.seen()
        starts.starting()
        silent = emulator_harness.DockerSilent("no answer")
        with self.assertRaises(emulator_harness.DockerSilent) as raised:
            starts.stopped_by_suite(mock.Mock(side_effect=silent))
        self.assertIs(raised.exception, silent)
        self.assertTrue(starts.stop_unconfirmed)
        starts.seen()
        self.assertFalse(starts.start_unseen)   # the start starting() expected is dropped
        self.assertFalse(starts.outside)

    def test_the_suites_own_stop_that_works_or_fails_otherwise_says_nothing(self):
        starts = containers("a")
        stop = mock.Mock()
        starts.stopped_by_suite(stop)
        stop.assert_called_once_with()
        self.assertFalse(starts.stop_unconfirmed)
        with self.assertRaises(KeyError):   # a bug of the suite's own is not Docker's silence
            starts.stopped_by_suite(mock.Mock(side_effect=KeyError("x")))
        self.assertFalse(starts.stop_unconfirmed)

    def test_a_look_at_the_end_that_got_no_answer_is_said_until_a_look_at_the_end_does(self):
        starts = containers("a", None, None, None, None, None, None, "a")
        starts.seen()
        starts.seen()
        self.assertTrue(starts.end_unseen)
        starts.seen(polling=True)   # a poll in the middle of a run says nothing of the end
        self.assertTrue(starts.end_unseen)
        starts.seen()
        self.assertFalse(starts.end_unseen)

    def test_the_look_at_the_end_is_tried_again_where_docker_does_not_answer(self):
        starts = containers("a", None, None, "a")   # two tries get none, the third answers
        starts.seen()
        starts.seen()
        self.assertFalse(starts.end_unseen)
        self.assertFalse(starts.outside)
        self.assertEqual(starts.known, "a")

    def test_the_look_at_the_end_is_tried_only_so_many_times(self):
        calls = []
        starts = emulator_harness.EmulatorStarts(lambda: calls.append(1) or None, lambda: "")
        starts.seen()
        self.assertEqual(len(calls), emulator_harness.TRIES)
        self.assertTrue(starts.end_unseen)

    def test_a_look_in_the_middle_of_a_run_or_at_a_start_is_one_try(self):
        calls = []
        starts = emulator_harness.EmulatorStarts(lambda: calls.append(1) or None, lambda: "")
        starts.seen(polling=True)
        starts.seen(starting=True)
        self.assertEqual(len(calls), 2)

    def test_a_poll_or_a_start_that_got_no_answer_is_no_look_at_the_end_missed(self):
        starts = containers("a", None, None)
        starts.seen()
        starts.seen(polling=True)
        starts.seen(starting=True)
        self.assertFalse(starts.end_unseen)

    def test_a_look_at_the_old_container_leaves_the_expected_restart_to_come(self):
        starts = containers("a", "a", "a", "b")
        starts.seen()
        starts.starting()
        starts.seen(polling=True)   # not restarted yet
        starts.seen(polling=True)   # the suite's own now
        self.assertFalse(starts.outside)

    def test_none_while_the_suite_restarts_it_is_not_outside_in_the_run_but_is_at_its_end_and_with_none_expected(self):
        starts = containers("a", "a", GONE, "b")
        starts.seen()
        starts.starting()
        starts.seen(polling=True)   # between its stop and its start
        starts.seen(polling=True)
        self.assertFalse(starts.outside)
        starts = containers("a", "a", GONE)
        starts.seen()
        starts.starting()
        # The run ended and there is none: the suite's own start did not come, which is no restart
        # from outside, as a container gone with none expected is.
        self.assertFalse(looked(starts))
        self.assertTrue(starts.start_unseen)
        starts = containers("a", GONE)
        starts.seen()
        starts.seen(polling=True)         # none expected: a crash
        self.assertTrue(starts.outside)

    def test_a_run_is_looked_at_while_it_goes_so_that_a_restart_in_the_middle_is_found(self):
        now = ["a"]
        starts = emulator_harness.EmulatorStarts(lambda: now[0], lambda: "")
        starts.seen()
        starts.starting()
        with starts.watching(every=0.01):
            now[0] = "b"             # the suite's own
            self.assertTrue(wait_until(lambda _: starts.known == "b" or None, WAIT, 0.01))
            self.assertFalse(starts.outside)
            now[0] = "c"             # an outside restart
            self.assertTrue(wait_until(lambda _: starts.outside or None, WAIT, 0.01))
        self.assertTrue(starts.outside)

    def test_a_run_that_ends_waits_for_the_look_in_hand_so_that_none_comes_after_it(self):
        begun, ended = [], []

        def slow():
            begun.append(1)
            threading.Event().wait(0.2)   # a slow answer from Docker
            ended.append(1)
            return "a"
        starts = emulator_harness.EmulatorStarts(slow, lambda: "")
        with starts.watching(every=0.01):
            self.assertTrue(wait_until(lambda _: begun or None, WAIT, 0.01))
        self.assertEqual(len(begun), len(ended), "a look begun was not waited for")
        looks = len(begun)
        threading.Event().wait(0.1)
        self.assertEqual(len(begun), looks, "a look came after the run ended")

    def test_docker_not_answering_is_nothing_known_and_the_last_seen_stands(self):
        starts = containers("a", None, "a")
        starts.seen()
        starts.seen()
        self.assertEqual(starts.known, "a")
        self.assertFalse(looked(starts))
        starts = containers("a", None, "b")
        starts.seen()
        starts.seen()
        self.assertTrue(looked(starts))

    def test_the_log_is_what_was_kept_before_each_start_then_the_containers_now(self):
        starts = containers("a", logs=["first\n", "second\n", "third\n"])
        starts.starting()
        starts.starting()
        self.assertEqual(starts.dhcp_log(), "first\nsecond\nthird\n")
        self.assertFalse(starts.log_unread)

    def test_a_log_that_could_not_be_read_is_said_so_and_is_no_empty_record(self):
        starts = containers("a", logs=["first\n", None])
        starts.starting()
        starts.dhcp_log()
        self.assertTrue(starts.log_unread)
        starts = containers("a", logs=[None])
        starts.starting()   # kept before a restart
        self.assertTrue(starts.log_unread)

    def test_a_poll_that_dies_is_kept_for_the_verdict_and_said_not_lost_with_its_thread(self):
        failure = RuntimeError("inspect broke")
        starts = emulator_harness.EmulatorStarts(mock.Mock(side_effect=failure), lambda: "")
        with contextlib.redirect_stderr(io.StringIO()) as said, starts.watching(every=0.01):
            self.assertTrue(wait_until(lambda _: starts.watch_failed is not None or None, WAIT, 0.01))
        self.assertIs(starts.watch_failed, failure)
        self.assertIn("emulator watch ended: RuntimeError", said.getvalue())

    def test_no_run_is_made_at_an_emulator_gone_or_started_again_from_outside_since_the_last_look(self):
        for ids in (("a", GONE), ("a", "b")):
            with self.subTest(ids=ids):
                starts = containers(*ids)
                starts.seen()
                with self.assertRaises(emulator_harness.EmulatorLost):
                    starts.before_run()
                with self.assertRaises(emulator_harness.EmulatorLost):
                    starts.before_run()   # nor any run after it: once lost, the scenario's emulator stays so
        # Nor where a look in the middle of a run found it, though it is up again by the next.
        starts = containers("a", "b", "b")
        starts.seen()
        starts.seen(polling=True)
        with self.assertRaises(emulator_harness.EmulatorLost):
            starts.before_run(starting=True)

    def test_a_run_goes_on_at_the_emulator_as_it_was_after_the_suites_own_restart_or_with_docker_silent(self):
        starts = containers("a", "a", "a", "b", "b")
        starts.seen()
        starts.before_run()
        starts.starting()   # the suite's own stop and start
        starts.seen()
        starts.before_run()
        starts.before_run(starting=True)
        self.assertFalse(starts.outside)
        # Docker not answering the look: nothing found, the run goes on - and one try only.
        looks = []
        starts = emulator_harness.EmulatorStarts(lambda: looks.append(1) or ("a" if len(looks) == 1 else None),
                                                 lambda: "")
        starts.seen()
        for starting in (False, True):
            starts.before_run(starting=starting)
        self.assertEqual(len(looks), 3)
        self.assertFalse(starts.end_unseen, "no look at the end")
        # None yet, where the run is to start it, is as it should be.
        starts = containers(GONE)
        starts.before_run(starting=True)
        self.assertFalse(starts.outside)

    def test_starts_of_reads_the_one_containers_identity_and_log(self):
        with mock.patch.object(emulator_harness, "container_identity", return_value="a") as ident, \
                mock.patch.object(emulator_harness, "container_file", return_value="log\n") as read:
            starts = emulator_harness.starts_of("x", "/run/dnsmasq.log")
            starts.seen()
            self.assertEqual(starts.dhcp_log(), "log\n")
        ident.assert_called_with("x")
        read.assert_called_with("x", "/run/dnsmasq.log")


    def test_an_emulator_removed_from_outside_is_gone_at_the_look_at_the_end_and_judged_so(self):
        # Seen with Docker 29: an outside `docker stop` removed the emulator (--rm), and its inspect's
        # "error: no such object" was taken for no answer (emulator_end_unseen, a HARNESS-ERROR).
        up = answer(stdout="abc 2026-12-04T10:00:00Z\n")
        for said in NOT_THERE_SAID:
            for again, judged in ((False, fault_verdicts.EMULATOR_RESTARTED), (True, fault_verdicts.EMULATOR_LOST_AGAIN)):
                with self.subTest(said=said, again=again), \
                        mock.patch.object(emulator_harness.subprocess, "run", side_effect=[up] + [answer(1, stderr=said)] * emulator_harness.TRIES):
                    starts = emulator_harness.starts_of("x", "/run/dnsmasq.log")
                    starts.seen()
                    starts.seen()   # the look at the end
                    notes: dict = {}
                    self.assertEqual(fault_verdicts.restarted_verdict(starts, "FAIL", notes, again), judged)
                    self.assertNotIn("emulator_end_unseen", notes)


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


class SilenceTests(unittest.TestCase):
    """What a helper thread leaves for its scenario to raise."""

    def test_a_docker_failure_is_kept_the_first_only_and_raised_by_the_scenario(self):
        silence = emulator_harness.Silence()
        silence.raise_if()   # nothing met: nothing raised
        first = emulator_harness.DockerSilent("first")
        self.assertTrue(silence.note(first))
        self.assertTrue(silence.note(emulator_harness.DockerSilent("second")))
        with self.assertRaises(emulator_harness.DockerSilent) as raised:
            silence.raise_if()
        self.assertIs(raised.exception, first)

    def test_a_docker_failure_after_a_first_error_that_was_none_is_kept_beside_it_and_decides_nothing(self):
        silence, notes = emulator_harness.Silence(), {}
        bug = KeyError("a bug in the helper")
        self.assertFalse(silence.note(bug))
        self.assertTrue(silence.note(emulator_harness.DockerSilent("then Docker")))
        self.assertTrue(silence.note(emulator_harness.DockerSilent("and again")))   # the first later one only
        with self.assertRaises(KeyError) as raised:   # the first still decides the verdict
            silence.raise_if()
        self.assertIs(raised.exception, bug)
        self.assertIn("then Docker", bug.helper_later_error)
        self.assertNotIn("and again", bug.helper_later_error)
        done = threading.Event()
        done.set()
        helper = threading.Thread(target=lambda: None)
        helper.start()
        silence.ended(helper, done, notes=notes)   # where the work raised, both are in the notes
        self.assertEqual((notes["helper_error"], "then Docker" in notes["helper_later_error"]), (repr(bug), True))

    def test_a_docker_failure_first_has_no_later_note(self):
        silence = emulator_harness.Silence()
        first = emulator_harness.DockerSilent("first")
        silence.note(first)
        silence.note(KeyError("a bug after it"))
        self.assertFalse(hasattr(first, "helper_later_error"))

    def test_any_other_error_is_kept_as_it_is_and_not_called_a_docker_failure(self):
        silence = emulator_harness.Silence()
        bug = KeyError("a bug")
        self.assertFalse(silence.note(bug))
        self.assertIs(silence.error, bug)
        self.assertFalse(silence.note(subprocess.TimeoutExpired(["tar", "x"], 60)))
        self.assertIs(silence.error, bug, "the first is the one kept")

    def test_a_helpers_own_command_failing_says_so_not_a_docker_call_and_keeps_the_error_as_its_cause(self):
        timed_out = subprocess.TimeoutExpired(["bk-emu.sh", "device"], 60)
        script = emulator_harness.Silence()
        self.assertTrue(script.note(timed_out, also=(subprocess.TimeoutExpired,)))
        self.assertIsInstance(script.error, emulator_harness.DockerSilent)
        self.assertIn("beken-emu.sh call failed", str(script.error))
        self.assertNotIn("Docker call", str(script.error))
        self.assertIs(script.error.__cause__, timed_out)
        docker_call = subprocess.TimeoutExpired(["docker", "exec", "x"], 60)
        docker = emulator_harness.Silence()
        self.assertTrue(docker.note(docker_call))
        self.assertIsInstance(docker.error, emulator_harness.DockerSilent)
        self.assertIn("Docker call failed", str(docker.error))
        self.assertIs(docker.error.__cause__, docker_call)

    def test_what_counts_as_a_docker_failure_is_one_answer_for_every_caller(self):
        self.assertTrue(emulator_harness.docker_failure(emulator_harness.DockerSilent("x")))
        self.assertTrue(emulator_harness.docker_failure(subprocess.TimeoutExpired(["docker", "ps"], 1)))
        self.assertFalse(emulator_harness.docker_failure(subprocess.TimeoutExpired(["tar", "x"], 1)))
        # Docker not installed is the harness's too, not a bug of the suite's; another program's missing is not.
        self.assertTrue(emulator_harness.docker_failure(FileNotFoundError(2, "No such file or directory", "docker")))
        self.assertFalse(emulator_harness.docker_failure(FileNotFoundError(2, "No such file or directory", "tar")))
        self.assertFalse(emulator_harness.docker_failure(FileNotFoundError("x")))
        self.assertFalse(emulator_harness.docker_failure(KeyError("x")))
        self.assertTrue(emulator_harness.docker_failure(KeyError("x"), also=(KeyError,)))

    def test_an_error_that_is_no_exception_is_kept_too_and_raised_by_the_scenario(self):
        silence = emulator_harness.Silence()

        def exits():
            raise SystemExit(3)
        self.assertFalse(silence.watching(exits))
        with self.assertRaises(RuntimeError) as raised:
            silence.raise_if()   # an Exception, so the suite's catch-all takes it: one row
        self.assertIsInstance(raised.exception.__cause__, SystemExit)
        self.assertIn("SystemExit", str(raised.exception))

    def test_a_batch_stopping_a_helper_met_is_kept_as_it_is(self):
        silence = emulator_harness.Silence()
        self.assertFalse(silence.watching(self.stops))
        with self.assertRaises(emulator_harness.BatchStopping):
            silence.raise_if()

    @staticmethod
    def stops():
        raise emulator_harness.BatchStopping

    def test_watching_reports_whether_the_step_ended_and_keeps_every_error_for_the_scenario(self):
        silence = emulator_harness.Silence()
        self.assertTrue(silence.watching(lambda: None))
        silence.raise_if()

        def fails():
            raise emulator_harness.DockerSilent("no answer")

        def bug():
            raise KeyError("a bug")
        self.assertFalse(silence.watching(fails))
        self.assertFalse(silence.watching(bug))
        with self.assertRaises(emulator_harness.DockerSilent):
            silence.raise_if()
        other = emulator_harness.Silence()
        self.assertFalse(other.watching(bug))
        with self.assertRaises(KeyError) as raised:
            other.raise_if()
        self.assertIn("bug", "".join(traceback.format_exception(raised.exception)))

    def test_a_helper_is_joined_at_the_scenarios_end_and_its_error_raised(self):
        silence = emulator_harness.Silence()
        helper = threading.Thread(target=lambda: silence.watching(self.fails))
        helper.start()
        with self.assertRaises(emulator_harness.DockerSilent):
            silence.joined(helper)
        self.assertFalse(helper.is_alive())
        quiet = threading.Thread(target=lambda: None)
        quiet.start()
        emulator_harness.Silence().joined(quiet)   # nothing met: nothing raised

    def test_a_helper_still_at_a_call_after_the_bound_counts_as_silent(self):
        release = threading.Event()
        helper = threading.Thread(target=release.wait, daemon=True)
        helper.start()
        self.addCleanup(release.set)
        with mock.patch.object(emulator_harness, "PERSON_ENDS", 0.05), \
                self.assertRaisesRegex(emulator_harness.DockerSilent, "still at a call after 0.05 s"):
            emulator_harness.Silence().joined(helper)

    def test_a_scenario_whose_work_raised_ends_its_helper_and_raises_its_own_error(self):
        silence = emulator_harness.Silence()
        done = threading.Event()
        helper = threading.Thread(target=lambda: (done.wait(30), silence.watching(self.fails)))
        notes, said = {}, []
        with self.assertRaises(KeyError), silence.helping(helper, done, notes, said.append):   # starts it
            raise KeyError("the step")
        self.assertTrue(done.is_set())
        self.assertFalse(helper.is_alive())
        # The helper's own error is not raised over the step's: the step's is the one the scenario has,
        # and the helper's is kept in the notes and said, not lost.
        self.assertIsInstance(silence.error, emulator_harness.DockerSilent)
        self.assertIn("no answer", notes["helper_error"])
        self.assertEqual(len(said), 1)
        self.assertIn("no answer", said[0])

    def test_a_scenario_whose_work_raised_notes_nothing_where_the_helper_met_nothing(self):
        silence = emulator_harness.Silence()
        done = threading.Event()
        helper = threading.Thread(target=done.wait)
        notes, said = {}, []
        with self.assertRaises(KeyError), silence.helping(helper, done, notes, said.append):
            raise KeyError("the step")
        self.assertEqual((notes, said), ({}, []))

    def test_a_helper_still_at_a_call_when_the_work_raised_is_noted_as_silent_too(self):
        release = threading.Event()
        helper = threading.Thread(target=release.wait, daemon=True)
        self.addCleanup(release.set)
        silence, notes = emulator_harness.Silence(), {}
        with mock.patch.object(emulator_harness, "PERSON_ENDS", 0.05), self.assertRaises(KeyError), \
                silence.helping(helper, threading.Event(), notes):
            raise KeyError("the step")
        self.assertIn("still at a call", notes["helper_error"])

    def test_a_helper_is_ended_and_joined_whichever_way_the_block_is_left(self):
        # The helper is started by helping() itself, so a failure before the work begins, or one that is
        # no Exception, leaves none running.
        for leaving in (KeyError("the step"), KeyboardInterrupt(), SystemExit(1)):
            with self.subTest(leaving=leaving):
                done = threading.Event()
                helper = threading.Thread(target=done.wait, daemon=True)
                with self.assertRaises(type(leaving)), emulator_harness.Silence().helping(helper, done):
                    raise leaving
                self.assertTrue(done.is_set())
                self.assertFalse(helper.is_alive())

    def test_a_helper_a_scenario_has_joined_already_is_joined_again_at_no_cost(self):
        silence = emulator_harness.Silence()
        done = threading.Event()
        helper = threading.Thread(target=done.wait, daemon=True)
        with silence.helping(helper, done):
            done.set()
            silence.joined(helper)   # as the Espressif keep() does, before its row
        self.assertFalse(helper.is_alive())

    def test_a_scenario_whose_work_ended_raises_its_helpers_error_once_the_helper_is_over(self):
        silence = emulator_harness.Silence()
        done = threading.Event()
        helper = threading.Thread(target=lambda: (done.wait(30), silence.watching(self.fails)))
        with self.assertRaises(emulator_harness.DockerSilent), silence.helping(helper, done):
            pass
        self.assertFalse(helper.is_alive())

    @staticmethod
    def fails():
        raise emulator_harness.DockerSilent("no answer")


if __name__ == "__main__":
    unittest.main()

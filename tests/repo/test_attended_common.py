import io
import subprocess
import unittest
from contextlib import redirect_stderr
from unittest import mock

from tools.repo import attended_common, emulator_harness


class StopTests(unittest.TestCase):
    def test_a_stop_that_cannot_be_made_is_said_and_never_raised_so_a_runs_result_survives_it(self):
        silent = emulator_harness.DockerSilent("Docker did not answer stopping autoflash-emu-3")
        with mock.patch.object(emulator_harness, "stop", side_effect=silent), redirect_stderr(io.StringIO()) as said:
            attended_common.stop("autoflash-emu-3")
        self.assertIn("did not answer stopping autoflash-emu-3", said.getvalue())

    def test_a_stop_that_is_made_says_nothing(self):
        with mock.patch.object(emulator_harness, "stop") as stop, redirect_stderr(io.StringIO()) as said:
            attended_common.stop("a", "b")
        stop.assert_called_once_with("a", "b")
        self.assertEqual(said.getvalue(), "")


class DockerTimeoutTests(unittest.TestCase):
    def test_a_probe_has_the_harnesss_cap_and_a_call_that_does_real_work_has_its_own(self):
        with mock.patch.object(emulator_harness.subprocess, "run", return_value=mock.Mock(returncode=0)) as docker:
            attended_common.docker("ps")
            attended_common.docker("exec", "x", "tool", timeout=attended_common.WORK_TIMEOUT)
        self.assertEqual([call.kwargs["timeout"] for call in docker.call_args_list],
                         [emulator_harness.DOCKER_TIMEOUT, attended_common.WORK_TIMEOUT])

    def test_a_docker_that_does_not_answer_a_probe_is_silent_and_says_how_long_it_waited(self):
        timed_out = subprocess.TimeoutExpired("docker", 60)
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=timed_out), \
                self.assertRaisesRegex(emulator_harness.DockerSilent, r"did not answer in 60 s: docker ps"):
            attended_common.docker("ps")

    def test_real_work_that_ran_over_its_time_is_said_to_have_run_over_not_to_be_docker_not_answering(self):
        timed_out = subprocess.TimeoutExpired("docker", attended_common.WORK_TIMEOUT)
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=timed_out), \
                self.assertRaisesRegex(emulator_harness.DockerSilent, r"ran over 3600 s without ending") as caught:
            attended_common.docker("exec", "x", "tool", timeout=attended_common.WORK_TIMEOUT)
        self.assertNotIn("did not answer", str(caught.exception))

    def test_docker_not_installed_is_raised_as_it_was_not_taken_for_silence(self):
        with mock.patch.object(emulator_harness.subprocess, "run", side_effect=FileNotFoundError("docker")), \
                self.assertRaises(FileNotFoundError):
            attended_common.docker("ps")

    def test_a_call_in_an_emulators_container_is_a_probe_unless_it_is_given_an_hour_for_real_work(self):
        from tools.espressif.emulator import attended_engine
        with mock.patch.object(attended_common, "docker", return_value=mock.Mock(stdout="out", stderr="")) as docker:
            attended_engine.in_container(3, "print(1)")
        self.assertEqual(docker.call_args.kwargs["timeout"], emulator_harness.DOCKER_TIMEOUT)


    def test_the_locked_esphome_probe_is_given_a_minute_and_its_upload_an_hour(self):
        import tempfile
        from pathlib import Path
        from tools.espressif.emulator import attended_engine
        scenario = {"start": "fresh", "prep": [["locked esphome", "login"]]}
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(attended_engine, "in_container", return_value="401") as in_container, \
                mock.patch.object(attended_engine, "build_locked", return_value=Path(tmp, "built.bin")), \
                mock.patch.object(attended_engine, "state", return_value=Path(tmp)), \
                mock.patch.object(attended_engine.shutil, "copyfile"), \
                mock.patch.object(attended_engine.subprocess, "call", return_value=0), \
                mock.patch.object(attended_engine, "stop") as stopped, \
                mock.patch.object(attended_engine.time, "sleep"):
            Path(tmp, "work").mkdir()
            attended_engine.prepare(3, scenario, Path(tmp), io.StringIO(), "12:34:56:ab:cd:ef")
        stopped.assert_called_once_with(3)   # stood in for: it stopped a real emulator 3 running beside the test
        timeouts = [call.kwargs.get("timeout", emulator_harness.DOCKER_TIMEOUT) for call in in_container.call_args_list]
        self.assertEqual(timeouts, [attended_common.WORK_TIMEOUT, emulator_harness.DOCKER_TIMEOUT])

    def test_the_tool_run_in_a_container_can_be_given_an_hour(self):
        from tools.espressif.emulator import attended_engine
        with mock.patch.object(attended_common, "docker", return_value=mock.Mock(stdout="out", stderr="")) as docker:
            attended_engine.in_container(3, "print(1)", timeout=attended_common.WORK_TIMEOUT)
        self.assertEqual(docker.call_args.kwargs["timeout"], attended_common.WORK_TIMEOUT)

    def test_a_partition_wizard_prep_whose_emulator_could_not_be_stopped_fails_and_writes_no_flash(self):
        import tempfile
        from pathlib import Path
        from tools.espressif.emulator import attended_engine
        scenario = {"start": "fresh", "prep": [["partition wizard", 1]]}
        silent = emulator_harness.DockerSilent("Docker did not answer stopping autoflash-emu-3")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(attended_engine, "state", return_value=Path(tmp)), \
                mock.patch.object(attended_engine.subprocess, "call", return_value=0), \
                mock.patch.object(attended_engine.common, "docker"), \
                mock.patch.object(attended_engine.emulator_harness, "stop", side_effect=silent), \
                mock.patch.object(attended_engine.partition_wizard, "apply") as apply, \
                self.assertRaises(emulator_harness.DockerSilent):
            attended_engine.prepare(3, scenario, Path(tmp), io.StringIO(), "12:34:56:ab:cd:ef")
        apply.assert_not_called()

    def test_sudo_forgets_says_where_docker_is_not_installed_and_never_raises_in_its_thread(self):
        import threading
        from tools.espressif.emulator import attended_engine
        for failure in (emulator_harness.DockerSilent("no answer"), FileNotFoundError("docker")):
            with self.subTest(failure=failure), mock.patch.object(attended_common, "docker", side_effect=failure), \
                    redirect_stderr(io.StringIO()) as said:
                attended_engine.sudo_forgets(3, threading.Event())
            self.assertIn("sudo was not made to forget its password in emulator 3", said.getvalue())


if __name__ == "__main__":
    unittest.main()

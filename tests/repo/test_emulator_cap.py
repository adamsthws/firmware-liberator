"""A host's cap on how many emulators run at once (tools/repo/emulator_cap.py)."""

import ast
import fcntl
import inspect
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

from tests.repo.test_emulator_instances import docker_ps, own_locks
from tools.repo import emulator_cap, emulator_instances

ROOT = Path(__file__).resolve().parents[2]


class LimitTests(unittest.TestCase):
    """How many cores of emulators may run here (emulator_cap.limit)."""

    def test_by_default_it_is_the_cores_this_process_may_use(self):
        with mock.patch.dict(emulator_cap.os.environ):
            emulator_cap.os.environ.pop(emulator_cap.CORES_SETTING, None)
            with mock.patch.object(emulator_cap.os, "process_cpu_count", create=True, return_value=3), \
                    mock.patch.object(emulator_cap.os, "cpu_count", return_value=8):
                self.assertEqual(emulator_cap.limit(), 3, "the affinity, not the computer's 8")

    def test_where_python_has_no_process_cpu_count_the_affinity_is_asked(self):
        without = types.SimpleNamespace(sched_getaffinity=lambda _: {0, 1}, cpu_count=lambda: 8)
        with mock.patch.object(emulator_cap, "os", without):
            self.assertEqual(emulator_cap.usable_cores(), 2)

    def test_where_the_system_keeps_no_affinity_it_is_the_computers_cores(self):
        without = types.SimpleNamespace(cpu_count=lambda: 6)   # neither, as macOS
        with mock.patch.object(emulator_cap, "os", without):
            self.assertEqual(emulator_cap.usable_cores(), 6)
        with mock.patch.object(emulator_cap, "os", types.SimpleNamespace(cpu_count=lambda: None)):
            self.assertEqual(emulator_cap.usable_cores(), 1)

    def test_the_setting_lowers_it_and_never_raises_it(self):
        with mock.patch.object(emulator_cap, "usable_cores", return_value=6):
            for setting, expected in (("4", 4), (" 2 ", 2), ("6", 6), ("99", 6), ("1", 1)):
                with mock.patch.dict(emulator_cap.os.environ, {emulator_cap.CORES_SETTING: setting}):
                    self.assertEqual(emulator_cap.limit(), expected, setting)
            with mock.patch.dict(emulator_cap.os.environ, {emulator_cap.CORES_SETTING: ""}):
                self.assertEqual(emulator_cap.limit(), 6, "empty is not set")

    def test_a_bad_setting_is_a_clear_error(self):
        with mock.patch.object(emulator_cap, "usable_cores", return_value=6):
            for setting in ("0", "-1", "2.5", "many", "4 cores"):
                with mock.patch.dict(emulator_cap.os.environ, {emulator_cap.CORES_SETTING: setting}), \
                        self.assertRaises(SystemExit) as refused:
                    emulator_cap.limit()
                self.assertIn(emulator_cap.CORES_SETTING, str(refused.exception))
                self.assertIn("whole number", str(refused.exception))

    def test_a_bad_setting_stops_a_run_where_it_takes_its_instances_or_chooses_them(self):
        with mock.patch.dict(emulator_cap.os.environ, {emulator_cap.CORES_SETTING: "lots"}):
            with self.assertRaises(SystemExit):
                emulator_cap.take("espressif", 81)
            with self.assertRaises(SystemExit):
                emulator_cap.chosen("espressif", None, 1, chip="esp32c3")

    def test_a_computer_with_no_docker_stops_a_run_where_it_takes_its_instances(self):
        with mock.patch.object(emulator_cap, "ADMISSION_ON", True), \
                mock.patch.object(emulator_cap.shutil, "which", return_value=None), \
                self.assertRaisesRegex(SystemExit, "Docker is not installed"):
            emulator_cap.take("espressif", 81)

    def test_where_claims_are_off_no_docker_is_asked_for_either(self):
        with mock.patch.object(emulator_cap, "ADMISSION_ON", False), \
                mock.patch.object(emulator_cap.shutil, "which", return_value=None):
            emulator_cap.take("espressif", 81)

    def test_every_family_has_a_width_for_what_runs_with_no_slot_found_from_its_chips(self):
        self.assertEqual(emulator_cap.UNSLOTTED_CORES["espressif"], 2)
        self.assertEqual(emulator_cap.UNSLOTTED_CORES["helper-check"], 2)
        self.assertEqual(emulator_cap.UNSLOTTED_CORES["beken"], 1)
        self.assertEqual(emulator_cap.UNSLOTTED_CORES["esp8266"], 1)
        self.assertEqual(set(emulator_cap.UNSLOTTED_CORES), set(emulator_cap.DEVICES))


class RunningDevicesTests(unittest.TestCase):
    def setUp(self):
        env = mock.patch.dict(emulator_instances.os.environ, {"AUTOFLASH_EMU_NO_CLAIMS": "0"})
        env.start()
        self.addCleanup(env.stop)

    def test_every_familys_devices_count_but_not_their_api_or_computer(self):
        with docker_ps("autoflash-emu-81", "autoflash-emu-81-api", "autoflash-beken-emu-3", "autoflash-beken-emu-3-api",
                       "autoflash-beken-emu-computer-3", "autoflash-esp8266-emu-5", "autoflash-esp8266-emu-computer-5",
                       "autoflash-emu", "autoflash-beken-emu", "autoflash-esp8266-emu", "autoflash-emu-computer",
                       "autoflash-helper-check-esp32-1234", "unrelated"):
            self.assertEqual(emulator_cap.running_devices(), {
                ("espressif", 81): "autoflash-emu-81", ("beken", 3): "autoflash-beken-emu-3",
                ("esp8266", 5): "autoflash-esp8266-emu-5", ("espressif", 0): "autoflash-emu",
                ("beken", 0): "autoflash-beken-emu", ("esp8266", 0): "autoflash-esp8266-emu",
                ("helper-check", 1234): "autoflash-helper-check-esp32-1234"})

    def test_the_names_of_a_familys_containers_and_its_devices_agree(self):
        for family, prefix in emulator_instances.PREFIX.items():
            self.assertIsNotNone(emulator_cap.DEVICES[family].match(f"{prefix}-7"), family)
            self.assertIsNotNone(emulator_instances.NAMES[family].match(f"{prefix}-7"), family)

    def test_docker_that_does_not_answer_is_not_none_running(self):
        for failure in (mock.patch.object(emulator_instances.subprocess, "run", side_effect=FileNotFoundError("docker")),
                        mock.patch.object(emulator_instances.subprocess, "run",
                                          side_effect=subprocess.TimeoutExpired("docker", 30)),
                        mock.patch.object(emulator_instances.subprocess, "run",
                                          return_value=subprocess.CompletedProcess([], 1, stdout="autoflash-emu-3\n"))):
            with failure:
                self.assertIsNone(emulator_cap.running_devices())


class AdmitTests(unittest.TestCase):
    """Slots against the limit (emulator_cap.admit)."""

    def setUp(self):
        own_locks(self)
        self.said = []
        self.running = set()
        self.cores = 2
        self.looks = 0
        for patcher in (mock.patch.object(emulator_cap, "ADMISSION_ON", True),
                        mock.patch.object(emulator_cap, "POLL", 0.01),
                        mock.patch.object(emulator_cap, "SLOT_POLL", 0.01),
                        mock.patch.object(emulator_cap, "limit", side_effect=lambda: self.cores),
                        mock.patch.object(emulator_cap, "running_devices", side_effect=self.look)):
            patcher.start()
            self.addCleanup(patcher.stop)
        self.slots = []
        self.addCleanup(lambda: [slot.release() for slot in self.slots])

    def look(self):
        self.looks += 1
        return {key: f"{key[0]}-{key[1]}" for key in self.running}

    def until(self, condition, seconds=10):
        """Wait for `condition` rather than for a time."""
        end = time.monotonic() + seconds
        while not condition():
            self.assertLess(time.monotonic(), end, "never came")
            time.sleep(0.005)

    def admit(self, numbers, chip="esp32c3", stopping=None, owner=False):
        """The slots, as another run's would be: this thread is not left their owner (a test takes
        several to fill the computer), unless it is the owner that is under test."""
        slot = emulator_cap.admit("espressif", numbers, chip, stopping, self.said.append)
        if slot is not None:
            self.slots.append(slot)
            if not owner:
                emulator_cap._OWNERS.discard(slot.owner)
        return slot

    def halted_soon(self, after=0.15):
        halt = threading.Event()
        timer = threading.Timer(after, halt.set)
        timer.start()
        self.addCleanup(timer.cancel)
        return halt

    def files(self, pattern):
        return sorted(emulator_instances.LOCKS.glob(pattern))

    def test_the_tests_ask_for_no_slot_where_admission_is_off(self):
        with mock.patch.object(emulator_cap, "ADMISSION_ON", False), \
                mock.patch.object(emulator_cap, "running_devices", side_effect=AssertionError("asked")):
            self.assertIsNotNone(self.admit(81))
            self.assertTrue(emulator_cap.hold("espressif", [82], "esp32c3"))
        self.assertEqual(emulator_cap.slots_held(), {})
        self.assertEqual(emulator_cap.HELD_SLOTS, {})

    def test_where_claims_are_off_slots_are_still_taken_under_a_lock_of_their_own(self):
        self.cores = 1
        with mock.patch.dict(emulator_cap.os.environ, {"AUTOFLASH_EMU_NO_CLAIMS": "1"}):
            self.admit(81)
            self.assertIsNone(self.admit(82, stopping=self.halted_soon()))
        self.assertTrue((emulator_instances.LOCKS / "slots.choosing").exists())

    def test_a_computer_with_room_takes_its_slots_at_once_saying_nothing(self):
        self.cores = 4
        for n in (81, 82, 83):
            self.assertIsNotNone(self.admit(n))
        self.assertEqual(self.said, [])
        self.assertEqual(set(emulator_cap.slots_held()), {("espressif", n) for n in (81, 82, 83)})

    def test_an_instance_that_already_has_a_slot_is_a_bug_said_aloud(self):
        self.cores = 8
        self.admit(81)
        with self.assertRaises(RuntimeError) as raised:
            self.admit(81)
        self.assertIn("already has a slot", str(raised.exception))
        self.assertEqual(len(emulator_cap.slots_held()), 1, "nothing half taken")
        with self.assertRaises(RuntimeError):
            self.admit([82, 81])
        self.assertEqual(set(emulator_cap.slots_held()), {("espressif", 81)}, "82 not left taken")
        self.assertEqual(len(self.files("espressif-82.slot")), 0)

    def test_at_the_limit_the_next_waits_until_a_slot_is_released_and_none_running_is_stopped(self):
        first = self.admit(81)
        self.admit(82)
        self.assertIsNone(self.admit(83, stopping=self.halted_soon()))
        self.assertIn("may run 2 cores of emulators now and runs 2", self.said[0])
        first.release()
        self.assertIsNotNone(self.admit(83))

    def test_one_core_is_not_said_in_the_plural(self):
        self.cores = 1
        self.admit(81)
        self.assertIsNone(self.admit(82, stopping=self.halted_soon()))
        self.assertIn("may run 1 core of emulators", self.said[0])

    def test_a_released_slot_leaves_no_file(self):
        self.admit(81).release()
        self.assertEqual(self.files("*.slot"), [])

    def test_a_halt_during_the_wait_ends_it_with_no_slot_and_no_ticket(self):
        self.cores = 1
        self.admit(81)
        self.assertIsNone(self.admit(82, stopping=self.halted_soon()))
        self.assertEqual(set(emulator_cap.slots_held()), {("espressif", 81)})
        self.assertEqual(self.files("*.ticket"), [])

    def test_a_limit_lowered_while_a_wide_emulator_waits_holds_it_longer(self):
        self.cores = 4
        self.admit(81, chip="esp32")   # 2 cores
        self.admit(82, chip="esp32")   # 2 cores: full
        wide = []
        waiter = threading.Thread(target=lambda: wide.append(self.admit(83, chip="esp32")))
        waiter.start()
        self.until(lambda: self.said)   # it is waiting
        self.cores = 3
        seen = self.looks
        self.until(lambda: self.looks >= seen + 2)   # and has looked twice more
        self.assertEqual(wide, [], "still waiting under the lower limit")
        self.slots[0].release()
        self.cores = 5
        waiter.join(10)
        self.assertEqual(len(wide), 1)
        self.assertIsNotNone(wide[0])

    def test_a_slot_counts_once_while_its_container_is_up_and_still_while_it_restarts(self):
        self.cores = 2
        self.admit(81)   # a scenario; its container is up
        self.running = {("espressif", 81)}
        self.admit(82)   # counted once: there was room for a second
        self.assertIsNone(self.admit(83, stopping=self.halted_soon()), "two in use, not three")
        self.running = {("espressif", 82)}   # the first one's container is down, restarting
        self.assertIsNone(self.admit(83, stopping=self.halted_soon()), "its slot still counts")
        self.running = set()   # both down
        self.assertIsNone(self.admit(83, stopping=self.halted_soon()))

    def test_an_emulator_with_no_slot_counts_as_wide_as_its_familys_widest_chip_and_is_named(self):
        self.cores = 3
        self.running = {("espressif", 71)}   # another checkout's older suite: a classic ESP32 for all it shows
        self.admit(81)
        self.assertIsNone(self.admit(82, stopping=self.halted_soon()), "2 + 1 = 3 cores in use")
        self.assertIn("may run 3 cores of emulators now and runs 3", self.said[0])
        self.assertIn("running with no slot", self.said[0])
        self.assertIn("espressif-71", self.said[0])
        self.assertIn("docker stop espressif-71", self.said[0])
        self.assertIn("espressif 81", self.said[0], "and the slots held")
        self.running = {("beken", 71)}   # the Beken chips are one core
        self.assertIsNotNone(self.admit(82))

    def test_an_emulator_started_without_a_number_counts_in_every_family(self):
        self.cores = 1
        for family in ("espressif", "beken", "esp8266"):
            self.running = {(family, 0)}
            self.assertIsNone(self.admit(81, stopping=self.halted_soon(0.05)), family)

    def test_a_classic_esp32_counts_two_cores_from_its_chip_and_the_others_one(self):
        self.cores = 3
        self.admit(81, chip="esp32")
        self.assertIsNone(self.admit(82, chip="esp32", stopping=self.halted_soon()))
        self.assertIsNotNone(self.admit(83, chip="esp32c3"))
        self.assertEqual(emulator_cap.slots_held()[("espressif", 81)], 2)
        self.assertEqual(emulator_cap.slots_held()[("espressif", 83)], 1)

    def test_one_emulator_wider_than_the_limit_runs_alone_rather_than_never(self):
        self.cores = 1
        self.assertIsNotNone(self.admit(81, chip="esp32"))
        self.assertIsNone(self.admit(82, stopping=self.halted_soon()))

    def test_several_instances_are_taken_together_summed_against_the_limit_or_none(self):
        self.cores = 2
        self.admit(81)
        self.assertIsNone(self.admit([82, 83], stopping=self.halted_soon()))
        self.assertEqual(set(emulator_cap.slots_held()), {("espressif", 81)}, "none of the two taken")

    def test_a_group_wider_than_the_limit_runs_alone(self):
        self.cores = 1
        self.assertIsNotNone(self.admit([81, 82]))
        self.assertEqual(set(emulator_cap.slots_held()), {("espressif", 81), ("espressif", 82)})
        self.assertIsNone(self.admit(83, stopping=self.halted_soon()))

    def test_docker_that_does_not_answer_holds_the_next_back_and_says_so(self):
        with mock.patch.object(emulator_cap, "running_devices", return_value=None):
            self.assertIsNone(self.admit(81, stopping=self.halted_soon()))
        self.assertIn("Docker does not answer", self.said[0])

    def test_docker_is_asked_with_the_slots_lock_not_held(self):
        free = []

        def ask():
            with open(emulator_instances.LOCKS / "slots.choosing", "a", encoding="utf-8") as other:
                try:
                    fcntl.flock(other, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    free.append(True)
                except BlockingIOError:
                    free.append(False)
            return {}
        with mock.patch.object(emulator_cap, "running_devices", side_effect=ask):
            self.admit(81)
        self.assertEqual(free, [True])

    def test_it_says_again_only_once_it_is_time_to(self):
        self.cores = 1
        self.admit(81)
        for every, more in ((1000.0, False), (0.0, True)):
            self.said.clear()
            halt = threading.Event()
            waiter = threading.Thread(target=lambda: self.admit(82, stopping=halt))
            with mock.patch.object(emulator_cap, "REPORT_EVERY", every):
                waiter.start()
                looks = self.looks
                self.until(lambda: self.looks >= looks + 4)   # four looks at the room
                halt.set()
                waiter.join(10)
            self.assertEqual(len(self.said) > 1, more, every)
            self.assertEqual(len(self.said) >= 1, True)

    def test_a_halt_already_set_takes_no_slot_though_there_is_room(self):
        self.cores = 8
        halt = threading.Event()
        halt.set()
        self.assertIsNone(self.admit(81, stopping=halt))
        self.assertEqual(emulator_cap.slots_held(), {})

    def test_docker_silent_for_too_long_stops_the_wait_with_a_clear_error(self):
        with mock.patch.object(emulator_cap, "running_devices", return_value=None), \
                mock.patch.object(emulator_cap, "DOCKER_SILENT_LIMIT", 0.05), \
                self.assertRaises(emulator_cap.DockerSilent) as stopped:
            self.admit(81)
        self.assertIn("Docker has not answered", str(stopped.exception))
        self.assertEqual(self.files("*.ticket"), [], "out of the line")

    def test_docker_that_answers_again_starts_the_count_afresh(self):
        answers = iter([None, {}, None, None])
        with mock.patch.object(emulator_cap, "running_devices", side_effect=lambda: next(answers, None)), \
                mock.patch.object(emulator_cap, "DOCKER_SILENT_LIMIT", 0.5):
            self.cores = 1
            self.admit(80)   # takes the one core (Docker answered: {})
            self.assertIsNone(self.admit(81, stopping=self.halted_soon(0.2)))


    def test_the_waiting_go_in_the_order_they_came_so_a_narrow_one_does_not_pass_a_wide_one(self):
        first = self.admit(81)   # one core free
        order = []
        wide = threading.Thread(target=lambda: order.append(("wide", self.admit(82, chip="esp32"))))
        wide.start()
        self.until(lambda: len(self.files("*.ticket")) == 1)   # the wide one is in the line
        narrow = threading.Thread(target=lambda: order.append(("narrow", self.admit(83))))
        narrow.start()
        self.until(lambda: any("others wait" in line for line in self.said))   # the narrow one has looked, and waits
        self.assertEqual(order, [], "the narrow one fits, and waits for the wide one's turn")
        first.release()
        wide.join(10)
        self.assertEqual([name for name, _ in order][:1], ["wide"])
        order[0][1].release()
        narrow.join(10)
        self.assertEqual([name for name, _ in order], ["wide", "narrow"])

    def test_a_thread_holding_slots_that_asks_again_is_refused_but_another_thread_is_not(self):
        self.cores = 8
        first = self.admit(81, owner=True)
        with self.assertRaises(RuntimeError):
            self.admit(82)
        other = []
        thread = threading.Thread(target=lambda: other.append(self.admit(83)))
        thread.start()
        thread.join(10)
        self.assertIsNotNone(other[0])
        first.release()
        self.assertIsNotNone(self.admit(82), "released: it may ask again")

    def test_a_slot_file_that_cannot_be_opened_is_said_clearly(self):
        self.cores = 8
        folder = emulator_instances.ensure_folder()
        (folder / "espressif-81.slot").symlink_to(folder / "nowhere")
        (folder / "espressif-82.slot").mkdir()
        for number in (81, 82):
            with self.assertRaises(RuntimeError) as raised:
                self.admit(number)
            self.assertIn("cannot be opened", str(raised.exception))
        self.assertEqual(emulator_cap.slots_held(), {("espressif", 81): 1, ("espressif", 82): 1},
                         "what cannot be opened counts as taken")

    def test_a_ticket_file_that_cannot_be_opened_counts_as_someone_waiting_ahead(self):
        self.cores = 8
        folder = emulator_instances.ensure_folder()
        (folder / "00000000000000000001-1-1.ticket").symlink_to(folder / "nowhere")
        self.assertIsNone(self.admit(81, stopping=self.halted_soon(0.05)))
        self.assertIn("others wait", self.said[0])

    def test_a_slot_freeing_is_noticed_without_waiting_for_the_next_look_at_docker(self):
        self.cores = 1
        with mock.patch.object(emulator_cap, "POLL", 1000.0):   # Docker is not asked again for ages
            first = self.admit(81)
            got = []
            waiter = threading.Thread(target=lambda: got.append(self.admit(82)))
            waiter.start()
            self.until(lambda: self.said)
            looks = self.looks
            time.sleep(0.05)
            self.assertEqual(self.looks, looks, "no look at Docker while nothing changed")
            first.release()
            waiter.join(10)
        self.assertEqual(len(got), 1)
        self.assertIsNotNone(got[0])

    def test_the_wait_names_the_next_step(self):
        self.cores = 1
        self.running = {("beken", 71)}
        self.assertIsNone(self.admit(81, stopping=self.halted_soon(0.05)))
        self.assertIn("docker stop beken-71", self.said[0])
        self.said.clear()
        with mock.patch.object(emulator_cap, "running_devices", return_value=None):
            self.assertIsNone(self.admit(81, stopping=self.halted_soon(0.05)))
        self.assertIn("start it", self.said[0])

    def test_files_of_killed_runs_are_removed_when_found_unlocked_and_a_stray_one_is_passed_over(self):
        self.cores = 1
        folder = emulator_instances.ensure_folder()
        (folder / "espressif-90.slot").write_text("1 999999\n", encoding="utf-8")
        (folder / "00000000000000000001-999999-1.ticket").write_text("", encoding="utf-8")
        (folder / "espressif-not-a-number.slot").write_text("", encoding="utf-8")
        self.admit(81)
        self.assertIsNone(self.admit(82, stopping=self.halted_soon(0.05)))   # looks, finds, cleans
        self.assertEqual(self.files("espressif-90.slot"), [])
        self.assertEqual(self.files("*-999999-1.ticket"), [])
        self.assertEqual(len(self.files("espressif-not-a-number.slot")), 1)

    def test_a_flock_that_fails_otherwise_leaves_no_handle_open(self):
        with mock.patch.object(emulator_cap.fcntl, "flock", side_effect=OSError("no locks here")), \
                self.assertRaises(OSError):
            self.admit(81)
        self.assertEqual(emulator_cap.slots_held(), {})

    def test_threads_at_once_never_take_more_than_the_limit(self):
        inside, most, lock = [0], [0], threading.Lock()
        done = []

        def scenario(number):
            with emulator_cap.admitted("espressif", number, "esp32c3", None, self.said.append) as slot:
                with lock:
                    inside[0] += 1
                    most[0] = max(most[0], inside[0])
                time.sleep(0.05)
                with lock:
                    inside[0] -= 1
                done.append(slot is not None)
        threads = [threading.Thread(target=scenario, args=(81 + n,)) for n in range(6)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(done, [True] * 6)
        self.assertEqual(most[0], 2)

    def test_two_runs_each_holding_two_at_the_limit_of_two_take_turns_and_do_not_deadlock(self):
        done = []

        def check(first):
            with emulator_cap.admitted("espressif", [first, first + 1], "esp32c3", None, self.said.append):
                time.sleep(0.05)
                done.append(first)
        threads = [threading.Thread(target=check, args=(first,)) for first in (81, 83)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertEqual(sorted(done), [81, 83])

    def test_processes_at_once_share_the_slots(self):
        script = (
            "import sys, time, threading\n"
            "from pathlib import Path\n"
            "from tools.repo import emulator_instances as i, emulator_cap as e\n"
            "i.LOCKS = Path(sys.argv[1]); e.POLL = e.SLOT_POLL = 0.01; e.ADMISSION_ON = True\n"
            "e.usable_cores = lambda: 1\n"
            "s = e.admit('espressif', int(sys.argv[2]), 'esp32c3', threading.Event(), lambda line: None)\n"
            "print('in', flush=True); time.sleep(float(sys.argv[3])); s.release()\n")
        env = {**os.environ, "AUTOFLASH_EMU_NO_CLAIMS": "0"}
        env.pop(emulator_cap.CORES_SETTING, None)
        # The child asks Docker itself: stand in for it with a fake docker first on PATH.
        fake = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, fake, True)
        (fake / "docker").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        (fake / "docker").chmod(0o755)
        env["PATH"] = f"{fake}{os.pathsep}{env['PATH']}"
        first = subprocess.Popen([sys.executable, "-c", script, str(emulator_instances.LOCKS), "81", "1.0"],
                                 cwd=ROOT, env=env, stdout=subprocess.PIPE, text=True)
        self.addCleanup(first.kill)
        self.addCleanup(first.stdout.close)
        self.assertEqual(first.stdout.readline().strip(), "in")
        started = time.monotonic()
        second = subprocess.run([sys.executable, "-c", script, str(emulator_instances.LOCKS), "82", "0"],
                                cwd=ROOT, env=env, capture_output=True, text=True, timeout=30, check=False)
        self.assertEqual(second.stdout.strip(), "in")
        self.assertGreater(time.monotonic() - started, 0.5, "the second waited for the first's slot")


class HoldTests(unittest.TestCase):
    def setUp(self):
        own_locks(self)
        self.cores = 99
        for patcher in (mock.patch.object(emulator_cap, "ADMISSION_ON", True),
                        mock.patch.object(emulator_cap, "limit", side_effect=lambda: self.cores),
                        mock.patch.object(emulator_cap, "POLL", 0.01),
                        mock.patch.object(emulator_cap, "SLOT_POLL", 0.01),
                        mock.patch.object(emulator_cap, "running_devices", return_value={})):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_a_check_holds_a_slot_for_each_instance_it_is_given_for_as_long_as_it_runs(self):
        with docker_ps():
            emulator_cap.chosen("beken", [81, 82], 2, chip="bk7238")
        self.assertEqual(set(emulator_cap.slots_held()), {("beken", 81), ("beken", 82)})
        emulator_cap.hold("beken", [81], "bk7238")   # held already: no second
        self.assertEqual(len(emulator_cap.HELD_SLOTS), 2)

    def test_free_ones_are_held_too_as_wide_as_the_chip(self):
        with docker_ps():
            numbers = emulator_cap.chosen("espressif", None, 2, chip="esp32")
        self.assertEqual(emulator_cap.slots_held(), {("espressif", n): 2 for n in numbers})

    def test_a_check_of_two_instances_at_a_limit_of_one_runs_alone_rather_than_hanging(self):
        self.cores = 1
        with docker_ps():
            done = threading.Thread(target=lambda: emulator_cap.chosen("espressif", [81, 82], 2, chip="esp32c3"),
                                    daemon=True)
            done.start()
            done.join(10)
        self.assertFalse(done.is_alive())
        self.assertEqual(set(emulator_cap.slots_held()), {("espressif", 81), ("espressif", 82)})

    def test_a_process_holding_slots_that_asks_for_more_is_refused_not_left_to_wait_on_itself(self):
        emulator_cap.hold("espressif", [81], "esp32c3")
        with self.assertRaises(RuntimeError):
            emulator_cap.hold("espressif", [82], "esp32c3")
        with self.assertRaises(RuntimeError):
            emulator_cap.admit("espressif", 83, "esp32c3")

    def test_hold_keeps_the_slot_for_the_process_and_admitted_gives_it_back(self):
        """A check holds for its life; a maker's slot is let go of as its block ends, or
        the batch's workers would count the same instance twice."""
        emulator_cap.hold("espressif", [81], "esp32c3")
        self.assertEqual(set(emulator_cap.slots_held()), {("espressif", 81)})
        with self.assertRaises(RuntimeError):   # the process holds: a worker's slot for it would wait on it
            emulator_cap.admit("espressif", 81, "esp32c3")
        emulator_cap.HELD_SLOTS.pop(("espressif", 81)).release()
        with emulator_cap.admitted("espressif", 82, "esp32c3"):
            self.assertEqual(set(emulator_cap.slots_held()), {("espressif", 82)})
        self.assertEqual(emulator_cap.slots_held(), {})
        with emulator_cap.admitted("espressif", 82, "esp32c3"):   # a worker's, after the maker's
            pass

    def test_a_hold_can_be_halted_while_it_waits(self):
        self.cores = 1
        other = emulator_cap.admit("espressif", 80, "esp32c3")   # takes the one core, from another run
        self.addCleanup(other.release)
        emulator_cap._OWNERS.discard(other.owner)
        halt = threading.Event()
        timer = threading.Timer(0.1, halt.set)
        timer.start()
        self.addCleanup(timer.cancel)
        self.assertFalse(emulator_cap.hold("espressif", [81], "esp32c3", halt))
        self.assertEqual(emulator_cap.HELD_SLOTS, {})


def calls_in(path: str) -> list[ast.Call]:
    """Every call in a source file, as code: a call in a comment or a string is none."""
    return [node for node in ast.walk(ast.parse((ROOT / path).read_text(encoding="utf-8"))) if isinstance(node, ast.Call)]


class WiringTests(unittest.TestCase):
    """Every path that starts an emulator goes through admission (emulator_cap.admit, admitted, hold, or
    emulator_cap.chosen, which holds; the fault suites' workers through fault_verdicts.admitted): a path that loses its call fails here, as the computer's limit would
    otherwise be passed by it unseen."""

    PATHS = {
        "tools/espressif/emulator/fault_suite.py": ("fault_verdicts.admitted", "slot", "emulator_cap.take"),
        "tools/beken/emulator/fault_suite.py": ("fault_verdicts.admitted", "slot", "slot",
                                                "emulator_cap.take", "emulator_cap.chosen"),
        "tools/repo/fault_verdicts.py": ("emulator_cap.admitted",),
        "tools/repo/attended_suite.py": ("emulator_cap.admitted", "emulator_cap.limit"),
        "tools/repo/emulator_check.py": ("emulator_cap.chosen", "emulator_cap.chosen"),
        "tools/repo/helper_checks.py": ("emulator_cap.admitted", "emulator_cap.take"),
        "tools/beken/emulator/helper_check.py": ("helper_checks.group_main",),
        "tools/espressif/emulator/esp8266/helper_check.py": ("helper_checks.group_main",),
        "tools/espressif/emulator/helper_check.py": ("emulator_cap.admitted",),
        "tools/repo/home_assistant_check.py": ("emulator_cap.hold", "emulator_cap.take"),
        "tools/espressif/emulator/public_devices.py": ("emulator_cap.chosen",),
        "tools/espressif/emulator/esp8266/check.py": ("emulator_cap.chosen",),
    }

    def test_each_start_path_still_asks_for_its_slots(self):
        for path, expected in self.PATHS.items():
            found = [ast.unparse(call.func) for call in calls_in(path)]
            for name in set(expected):
                with self.subTest(path=path, call=name):
                    self.assertGreaterEqual(found.count(name), expected.count(name))

    def test_every_maker_takes_a_bounded_slot_on_its_own_too(self):
        """A maker's slot is a parameter (the suites' prep, prep-update, make_start), a batch's making giving
        its own (saved_starts.ensure). On its own, too, each takes a slot for the time it runs, its wait for
        room bounded (saved_starts.admitted): a prep's chains run side by side, each with a slot of its own,
        and a process that holds slots for its life asks for no more; and a maker waits for room holding the
        lock on the starts, which a batch waits for."""
        for path in ("tools/espressif/emulator/fault_suite.py", "tools/beken/emulator/fault_suite.py",
                     "tools/espressif/emulator/esp8266/fault_suite.py"):
            tree = ast.parse((ROOT / path).read_text(encoding="utf-8"))
            makers = [node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef)
                      and node.args.defaults
                      and "slot" in [argument.arg for argument in node.args.args][-len(node.args.defaults):]]
            self.assertGreaterEqual(len(makers), 2 if "esp8266" not in path else 1, path)
            for node in makers:
                defaults = dict(zip([argument.arg for argument in node.args.args][-len(node.args.defaults):],
                                    node.args.defaults, strict=True))
                with self.subTest(path=path, maker=node.name):
                    self.assertEqual(ast.unparse(defaults["slot"]), "saved_starts.admitted")

    def test_every_chosen_call_names_its_chip(self):
        for path in self.PATHS:
            for call in calls_in(path):
                if ast.unparse(call.func) == "emulator_cap.chosen":
                    with self.subTest(path=path, line=call.lineno):
                        self.assertIn("chip", [keyword.arg for keyword in call.keywords])

    # The option each script that takes an emulator instance is given them with: --first-instance
    # (take's default) where it is not named here.
    OPTION = {"tools/repo/helper_checks.py": "--instance", "tools/repo/home_assistant_check.py": "--instance"}

    def test_every_take_names_the_option_its_script_has(self):
        taken = 0
        for path in self.PATHS:
            source = (ROOT / path).read_text(encoding="utf-8")
            for call in calls_in(path):
                if ast.unparse(call.func) != "emulator_cap.take":
                    continue
                taken += 1
                with self.subTest(path=path, line=call.lineno):
                    options = [ast.literal_eval(keyword.value) for keyword in call.keywords if keyword.arg == "option"]
                    expected = self.OPTION.get(path, "--first-instance")
                    self.assertEqual(options[0] if options else "--first-instance", expected)
                    self.assertIn(expected, source, "a script that has the option")
        self.assertGreaterEqual(taken, 6)

    def test_no_caller_can_leave_out_the_chip_a_slot_is_as_wide_as(self):
        for function in (emulator_cap.admit, emulator_cap.admitted, emulator_cap.hold, emulator_cap.chosen):
            parameter = inspect.signature(function).parameters["chip"]
            self.assertIs(parameter.default, inspect.Parameter.empty, function.__name__)


if __name__ == "__main__":
    unittest.main()

"""The fault suite's own logic: the saved devices each device has, and the
scenarios it lists. The names a device may go by are every suite's
(tests/repo/test_fault_verdicts.py, NameTests)."""

import contextlib
import dataclasses
import itertools
import hashlib
import json
import os
import re
import struct
import tempfile
import textwrap
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.repo.emulator_fakes import containers, looked
from tools.autoflash import kinds, output, records
from tools.autoflash.routes import espressif, route_source
from tools.autoflash.state import RunState
from tools.espressif import app_desc
from tools.espressif.emulator import fault_suite as fs
from tools.repo import saved_starts

MAC = "12:34:56:ab:cd:ef"


def helper_flash(kind, helper_slot):
    """A whole flash of `kind`'s layout with the helper in ota_<helper_slot>,
    Sonoff's firmware in the other, the boot selection naming Sonoff's: as a
    start saved past D5 holds them, before helper_started."""
    from tools.autoflash import plans
    from tools.autoflash.routes.espressif import images
    layout = images.layout_of(kind)
    flash = bytearray(b"\xff" * 0x400000)
    for slot, name in ((helper_slot, fs.HELPER_PROJECT), (1 - helper_slot, "esp32_fw")):
        at = layout.ota[slot] + app_desc.OFFSET
        struct.pack_into("<I", flash, at, app_desc.MAGIC)
        at += app_desc.FIELDS["project"][0]
        flash[at:at + len(name) + 1] = name.encode() + b"\0"
    flash[layout.otadata:layout.otadata + 0x2000] = plans.otadata_selecting(1 - helper_slot)
    return flash


def made_as_a_batch_makes_it(mac, kind, copy=""):
    """The test copy `mac` of `kind` as a batch leaves it: its record, and its
    starts past D5 (both clouds') saved with the helper where C2 put it, beside
    Sonoff's firmware (records.DEVICES and fs.EMU patched by the caller)."""
    records.device_dir(mac).mkdir(parents=True)
    (records.device_dir(mac) / records.DEVICE_FILE).write_text(json.dumps(
        {"product_model": kind.example_product_model, **({"test_copy": copy} if copy else {})}), encoding="utf-8")
    from tools.espressif.emulator import public_dump
    flash = helper_flash(kind, 1 - public_dump.recipe(kind.key, copy).sonoff_slot)
    with mock.patch.object(fs, "MAC", mac), mock.patch.object(fs, "DEVICE", kind):
        for stub in (False, True):
            with mock.patch.object(fs, "STUB_CLOUD", stub):
                start = fs.EMU / "saved" / fs.saved(fs.AFTER_CLOUD["sonoff>tasmota"][0]) / "flash.bin"
            start.parent.mkdir(parents=True)
            start.write_bytes(bytes(flash))
# A command in the emulator that answered nothing, as sh() gives it.
ANSWERED = mock.Mock(returncode=0, stdout="", stderr="")


def never_happened(sc, notes):
    """Whether `sc`'s fault never happened, by the notes this suite's leave (FIRED_NOTE)."""
    return fs.fault_verdicts.not_fired(sc["fault"], sc["arg"], notes, fs.FIRED_NOTE)


# No SIGTERM handler for the test run itself, and no real container stopped.
_patches = [mock.patch.object(fs.batch_workers.Workers, "stop_on_signals"), mock.patch.object(fs.emulator_harness, "stop")]


def setUpModule():
    for patch in _patches:
        patch.start()


def tearDownModule():
    for patch in _patches:
        patch.stop()


class TunerTests(unittest.TestCase):
    PART_WAY = "FAILED: the installer was not fully delivered\n"
    NEVER_ASKED = "Device did not connect; no firmware bytes were transferred.\n"

    def finish(self, tuner, verdict, text="", notes=None):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp) / "log"
            log.write_text(text, encoding="utf-8")
            with mock.patch.object(tuner, "note"):
                tuner.finished({"id": "c2", "route": "sonoff>tasmota", "step": "C2", "fault": "outage",
                                "verdict": verdict, "notes": notes or {}}, log, tuner.changed + 1)

    def tuner_with_no_pause(self):
        with mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_CLOUD_COOL_DOWN": "0", "AUTOFLASH_EMU_CLOUD_WORKERS": "6"}):
            return fs.Tuner()

    def test_sends_the_device_never_asked_for_put_the_pause_back(self):
        # Seen against the real cloud, with no pause left: two scenarios failing
        # each other's sends, each after a download given up on, and no trouble noted.
        tuner = self.tuner_with_no_pause()
        for _ in range(2):
            self.finish(tuner, "FAIL", self.PART_WAY + self.NEVER_ASKED)
        self.assertEqual(tuner.cool_down, 5)

    def test_a_download_given_up_on_alone_is_not_the_cloud(self):
        tuner = self.tuner_with_no_pause()
        for _ in range(2):
            self.finish(tuner, "FAIL", self.PART_WAY + "offline in eWeLink\n")
        self.assertEqual(tuner.cool_down, 0)

    def test_a_scenario_whose_emulator_was_lost_says_nothing_of_the_cloud_either_way(self):
        # Neither a pass nor a failure of the cloud: a window of them is no window.
        tuner = self.tuner_with_no_pause()
        for verdict in (fs.fault_verdicts.EMULATOR_RESTARTED, fs.fault_verdicts.EMULATOR_LOST_AGAIN) * 2:
            self.finish(tuner, verdict, self.NEVER_ASKED)
        self.assertEqual((tuner.recent, tuner.cool_down), ([], 0))

    def test_a_scenario_whose_emulator_was_killed_for_its_memory_cap_counts_as_trouble(self):
        # A machine short of memory fails all sorts of ways: always trouble, whatever the log says
        # (a log that names no cause of the cloud's would pass a plain failure).
        for verdict in ("OOM-KILLED", "OOM-CAP-TOO-LOW"):
            with self.subTest(verdict=verdict):
                tuner = self.tuner_with_no_pause()
                self.finish(tuner, verdict, "")
                self.finish(tuner, verdict, "")
                self.assertEqual(tuner.cool_down, 5)   # trouble, so the pause goes up

    def test_a_harness_error_with_a_cause_in_docker_or_the_emulator_is_no_information_either(self):
        tuner = self.tuner_with_no_pause()
        for cause in fs.fault_verdicts.HARNESS_CAUSES:
            self.finish(tuner, "HARNESS-ERROR", self.NEVER_ASKED, notes={cause: True})
        self.assertEqual((tuner.recent, tuner.cool_down), ([], 0))

    def test_a_harness_error_of_the_suites_own_bug_is_still_counted(self):
        tuner = self.tuner_with_no_pause()
        for _ in range(2):
            self.finish(tuner, "HARNESS-ERROR", self.NEVER_ASKED, notes={"error": "KeyError('x')"})
        self.assertEqual(tuner.cool_down, 5)

    def test_trouble_after_the_last_of_the_pause_is_still_noticed(self):
        tuner = self.tuner_with_no_pause()
        for _ in range(fs.Tuner.WINDOW):
            self.finish(tuner, "PASS")
        for _ in range(2):
            tuner.changed = 0
            self.finish(tuner, "FAIL", self.NEVER_ASKED)
        self.assertEqual(tuner.cool_down, 5)


class CloudTurnTests(unittest.TestCase):
    def turns_from_the_start(self, sc):
        monitor = fs.DeviceMonitor(mock.Mock(n=24, state=Path("/nonexistent"), sc=sc, say=lambda _: None))
        monitor.preheld = True
        with mock.patch.object(monitor, "live_run", return_value=None), \
                mock.patch.object(monitor, "hold") as hold, \
                mock.patch.object(fs, "device_internet"), mock.patch.object(fs, "NO_CLOUD", False), \
                mock.patch.object(monitor.stop, "wait", side_effect=lambda _: monitor.stop.set()):
            monitor.watching()
        return [call.args[0] for call in hold.call_args_list]

    def test_a_legacy_run_s_device_is_online_from_the_start_whatever_step_it_stops_at(self):
        # Seen against the real cloud: its turn held and its way out shut, so
        # eWeLink showed the device offline and the old release stopped to ask,
        # long before the step under test.
        self.assertEqual(self.turns_from_the_start({"step": "C3", "fault": "legacy"}), ["from the start"])
        self.assertEqual(self.turns_from_the_start({"step": "start", "fault": "legacy"}), ["from the start"])
        self.assertEqual(self.turns_from_the_start({"step": "C2", "fault": "crash"}), ["from the start"])
        self.assertEqual(self.turns_from_the_start({"step": "C3", "fault": "crash"}), [])

    def hold_while_never_back(self, connections=frozenset(), **hold):
        """A turn whose device never reaches eWeLink, its connections read as
        `connections` (None: unreadable); what was said and done."""
        with tempfile.TemporaryDirectory() as state:
            (Path(state) / "logs").mkdir()
            (Path(state) / "logs/uart.log").write_text("", encoding="utf-8")
            said = []
            sc = mock.Mock(n=24, state=Path(state), sc={"step": "C2"}, say=said.append, notes={})
            monitor = fs.DeviceMonitor(sc)
            clock = [1000.0]

            def wait(_):
                clock[0] += 5
            with mock.patch.object(monitor, "live_run", return_value=None), \
                    mock.patch.object(monitor, "run_text", return_value=""), \
                    mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release"), \
                    mock.patch.object(fs, "cloud_connections",
                                      side_effect=lambda _n, quick=False: None if connections is None else set(connections)), \
                    mock.patch.object(fs.time, "time", side_effect=lambda: clock[0]), \
                    mock.patch.object(monitor.stop, "wait", side_effect=wait):
                monitor.hold("from the start", **hold)
        return said, sc

    def test_a_fresh_device_never_back_at_ewelink_is_switched_off_and_on_once(self):
        said, sc = self.hold_while_never_back(restart_once=True)
        self.assertEqual(sc.ex.call_args_list, [mock.call(fs.DEVICE_CMD, "restart")])
        self.assertTrue(any("switched off and on" in line for line in said))
        self.assertTrue(any("the run goes on" in line for line in said))   # not back after it either
        self.assertTrue(sc.notes["fresh_device_restarted"])

    def test_other_turns_never_switch_the_device(self):
        said, sc = self.hold_while_never_back()
        sc.ex.assert_not_called()
        self.assertTrue(any("the run goes on" in line for line in said))

    def test_a_turn_given_before_the_devices_emulator_has_started_is_held(self):
        # Seen on a fresh instance: a fresh device's turn from the start, given
        # before its emulator had written a serial log, ended at once in an
        # error, and its run found the device in eWeLink in a later turn.
        with tempfile.TemporaryDirectory() as state:
            said = []
            sc = mock.Mock(n=24, state=Path(state), sc={"step": "C2"}, say=said.append, notes={})
            monitor = fs.DeviceMonitor(sc)
            clock = [1000.0]
            with mock.patch.object(monitor, "run_text", return_value=""), \
                    mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release"), \
                    mock.patch.object(fs, "cloud_connections", return_value=set()), \
                    mock.patch.object(fs.time, "time", side_effect=lambda: clock[0]), \
                    mock.patch.object(monitor.stop, "wait", side_effect=lambda _: clock.__setitem__(0, clock[0] + 5)):
                monitor.hold("from the start")
        self.assertIn(f"CLOUD: turn given up after {fs.HOLD_AT_MOST:.0f}s", said)

    def test_a_device_whose_connections_cannot_be_read_is_not_switched_blind(self):
        # Seen where the kernel has no /proc/net/nf_conntrack: every fresh device
        # switched off and on a minute into its turn, connected or not.
        said, sc = self.hold_while_never_back(connections=None, restart_once=True)
        sc.ex.assert_not_called()
        self.assertEqual(sum("connections cannot be read" in line for line in said), 1)

    def test_a_run_asking_to_send_gets_a_whole_turn_with_its_device_back(self):
        for asked, expected in (("send", [mock.call("a send", run="run")]),
                                ("command", [mock.call("a command", run="run", until_done=True, limit=fs.COMMAND_TURN_AT_MOST)]),
                                ("sign-in", [mock.call("a sign-in", limit=fs.SIGN_IN_TURN)]),
                                ("", [mock.call("a sign-in", limit=fs.SIGN_IN_TURN)])):  # a release saying nothing
            with self.subTest(asked=asked), tempfile.TemporaryDirectory() as state:
                (Path(state) / "work/captures").mkdir(parents=True)
                monitor = fs.DeviceMonitor(mock.Mock(n=24, state=Path(state), sc={"step": "C3"}, say=lambda _: None))
                monitor.turn_file().write_text(asked, encoding="utf-8")
                with mock.patch.object(monitor, "live_run", return_value=("run", "=== run started\n")), \
                        mock.patch.object(monitor, "hold", return_value=0) as hold, \
                        mock.patch.object(fs, "device_internet"), mock.patch.object(fs, "NO_CLOUD", False), \
                        mock.patch.object(fs.CLOUD, "acquire", return_value=True) as acquire, \
                        mock.patch.object(monitor.stop, "wait", side_effect=lambda _: monitor.stop.set()):
                    monitor.watching()
                self.assertEqual(hold.call_args_list, expected)
                self.assertEqual(acquire.call_args.args[1],
                                 fs.CLOUD.FALLEN if asked in ("send", "command") else fs.CLOUD.FINDING)

    def test_the_turn_from_the_start_may_switch_its_device(self):
        monitor = fs.DeviceMonitor(mock.Mock(n=24, state=Path("/nonexistent"), sc={"step": "C2", "fault": "crash"},
                                           say=lambda _: None))
        monitor.preheld = True
        with mock.patch.object(monitor, "live_run", return_value=None), \
                mock.patch.object(monitor, "hold") as hold, \
                mock.patch.object(fs, "device_internet"), mock.patch.object(fs, "NO_CLOUD", False), \
                mock.patch.object(monitor.stop, "wait", side_effect=lambda _: monitor.stop.set()):
            monitor.watching()
        self.assertEqual(hold.call_args_list, [mock.call("from the start", restart_once=True)])

    def test_the_installer_sent_again_while_waiting_for_a_turn_is_answered_by_it(self):
        said = []
        monitor = fs.DeviceMonitor(mock.Mock(n=24, state=Path("/nonexistent"), sc={"step": "C3"}, say=said.append))
        text = ["=== run started\n"]
        intent = "[11:31:39] Sending the installer again (attempt %d of 3)\n"
        calls = iter(range(1000))
        waits = iter([False] * 20 + [True] * 1000)   # a bounded wait, whatever the turns

        def live_run():
            if next(calls) == 0:
                return ("run", "=== run started\n")
            return ("run", "".join(text))
        turns = []

        def acquire(*_):
            if not turns:
                text.append(intent % 2)   # sent again while it waits
            return True

        def hold(why, run=None):
            turns.append(why)
            return len(fs.INTENT.findall("".join(text)))
        text.append(intent % 1)
        with mock.patch.object(monitor, "live_run", side_effect=live_run), \
                mock.patch.object(monitor, "hold", side_effect=hold), \
                mock.patch.object(fs, "device_internet"), mock.patch.object(fs, "NO_CLOUD", False), \
                mock.patch.object(fs.CLOUD, "acquire", side_effect=acquire), \
                mock.patch.object(monitor.stop, "wait", side_effect=lambda t: next(waits) and monitor.stop.set()):
            monitor.watching()
        self.assertEqual(turns, ["fallen back"])

    def test_a_turn_starts_again_when_the_installer_is_sent_again_part_way(self):
        # Seen against the real cloud: sent again with 70 s of a turn left, and
        # the device shut off part way through that attempt.
        with tempfile.TemporaryDirectory() as state:
            (Path(state) / "logs").mkdir()
            (Path(state) / "logs/uart.log").write_text("", encoding="utf-8")
            said = []
            monitor = fs.DeviceMonitor(mock.Mock(n=24, state=Path(state), sc={"step": "C3"}, say=said.append))
            text = ["=== run started\n", "Sending the installer again (attempt 1 of 3)\n"]
            clock = [1000.0]

            def wait(_):
                clock[0] += 100
                if clock[0] == 1200:
                    text.append("Sending the installer again (attempt 2 of 3)\n")
            with mock.patch.object(monitor, "live_run", side_effect=lambda: ("run", "".join(text))), \
                    mock.patch.object(monitor, "run_text", return_value=""), \
                    mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release"), \
                    mock.patch.object(fs, "cloud_connections", return_value=set()), \
                    mock.patch.object(fs.time, "time", side_effect=lambda: clock[0]), \
                    mock.patch.object(monitor.stop, "wait", side_effect=wait):
                seen = monitor.hold("fallen back", run="run")
        self.assertEqual(seen, 2)
        self.assertIn("CLOUD: turn renewed (asked again)", said)
        # Held a whole turn past the attempt sent at 1200.
        self.assertGreaterEqual(clock[0], 1200 + fs.HOLD_AT_MOST)

    def test_a_turn_ends_once_its_run_is_killed_and_the_next_has_started(self):
        # Seen against the real cloud: a run killed at C2 (crash) held its turn
        # a minute more, until its device had fetched nothing for TURN_IDLE,
        # while a run back on Sonoff's firmware queued behind it.
        with tempfile.TemporaryDirectory() as state:
            (Path(state) / "logs").mkdir()
            (Path(state) / "logs/uart.log").write_text("", encoding="utf-8")
            monitor = fs.DeviceMonitor(mock.Mock(n=24, state=Path(state), sc={"step": "C2"}, say=lambda _: None))
            text = ["=== run started, tool version 3.0.0 ===\n", "[18:01:33] C2  Stock to recovery bridge\n"]
            clock = [1000.0]

            def wait(_):
                clock[0] += 10
                if clock[0] == 1030:   # killed, and run again
                    text.append("=== run started, tool version 3.0.0 ===\n")
            with mock.patch.object(monitor, "run_text", side_effect=lambda: "".join(text)), \
                    mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release"), \
                    mock.patch.object(fs, "cloud_connections", return_value=set()), \
                    mock.patch.object(fs, "device_fetching", return_value=False), \
                    mock.patch.object(fs.time, "time", side_effect=lambda: clock[0]), \
                    mock.patch.object(monitor.stop, "wait", side_effect=wait):
                monitor.hold("fresh", run="run")
        self.assertEqual(clock[0], 1030)

    def test_a_turn_before_its_run_is_held_as_the_run_starts(self):
        # A fresh device's turn comes before its run: that run starting is the turn's own.
        with tempfile.TemporaryDirectory() as state:
            (Path(state) / "logs").mkdir()
            (Path(state) / "logs/uart.log").write_text("", encoding="utf-8")
            monitor = fs.DeviceMonitor(mock.Mock(n=24, state=Path(state), sc={"step": "C2"}, say=lambda _: None))
            text = []
            clock = [1000.0]

            def wait(_):
                clock[0] += 10
                if clock[0] == 1030:
                    text.append("=== run started, tool version 3.0.0 ===\n")
            with mock.patch.object(monitor, "run_text", side_effect=lambda: "".join(text)), \
                    mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release"), \
                    mock.patch.object(fs, "cloud_connections", return_value=set()), \
                    mock.patch.object(fs.time, "time", side_effect=lambda: clock[0]), \
                    mock.patch.object(monitor.stop, "wait", side_effect=wait):
                monitor.hold("from the start")
        self.assertGreaterEqual(clock[0], 1000 + fs.HOLD_AT_MOST)


class SavedDeviceTests(unittest.TestCase):
    def setUp(self):
        # No other run's emulators here, whatever this computer runs.
        patcher = mock.patch.object(fs.emulator_instances, "running", return_value=set())
        patcher.start()
        self.addCleanup(patcher.stop)

    def stale(self, made, start="suite-esphome"):
        # A saved device by its name in the suite; its firmware as prep recorded it: why it is stale, if so.
        with tempfile.TemporaryDirectory() as emu:
            folder = Path(emu) / "saved" / fs.saved(start)
            folder.mkdir(parents=True)
            if made is not None:
                (folder / "firmware.json").write_text(made, encoding="utf-8")
            with mock.patch.object(fs, "EMU", Path(emu)), \
                    mock.patch.object(fs, "installs", return_value={"version": "2"}):
                return fs.start_problems({start}).get(start)

    def test_a_batch_is_told_when_a_saved_device_is_not_on_this_checkout_s_firmware(self):
        # Seen: ESPHome moved on and every esphome> scenario still started from
        # the release before, passing, until the tool began offering it an update.
        for made in ('{"version": "1"}', None, "not json"):
            self.assertRegex(self.stale(made), "firmware", made)
        self.assertIsNone(self.stale('{"version": "2"}'))

    # What a batch does about a start not ready: SavedStartsTests.

    def untrusting(self, saved: dict[str, dict[str, bytes]], rsa: bool, cas: dict[str, bytes],
                   copies: dict[str, dict[str, bytes]] | None = None):
        """untrusting_starts over saved devices {name: {path: flash}}, of a device whose
        firmware trusts eWeLink's RSA CA or not, and the stub's CAs {dir: pem}.
        A flash is Sonoff's when it holds b"sonoff", trusting the CAs it holds. `copies`, as
        `saved`: copies from another tree being checked where they are (saved_starts.at)."""
        with tempfile.TemporaryDirectory() as root:
            emu, repo = Path(root) / "emulation", Path(root) / "repo"
            source = repo / "captures/devices/12-34-56-ab-cd-ef/sonoff-backup/flash.bin"
            source.parent.mkdir(parents=True)
            source.write_bytes(b"rsa" if rsa else b"ec")
            for name, pem in cas.items():
                (emu / name).mkdir(parents=True)
                (emu / name / "ca.crt").write_bytes(pem)
            for name, files in saved.items():
                name = name if "@" in name else f"{name}@sonoff-s60-cdef"
                for path, flash in files.items():
                    (emu / "saved" / name / path).parent.mkdir(parents=True, exist_ok=True)
                    (emu / "saved" / name / path).write_bytes(flash)
            looked_at = {}
            for name, files in (copies or {}).items():
                name = f"{name}@sonoff-s60-cdef"
                looked_at[emu / "saved" / name] = emu / "copies" / name
                for path, flash in files.items():
                    (emu / "copies" / name / path).parent.mkdir(parents=True, exist_ok=True)
                    (emu / "copies" / name / path).write_bytes(flash)
            with mock.patch.object(fs, "EMU", emu), mock.patch.object(fs, "REPO", repo), \
                    mock.patch.dict(fs.saved_starts.LOOKED_AT, looked_at), \
                    mock.patch.object(fs, "MAC", "12:34:56:ab:cd:ef"), mock.patch.object(fs, "STUB_CLOUD", True), \
                    mock.patch.object(fs, "DEVICE", kinds.SONOFF_S60), \
                    mock.patch.object(fs, "holds_rsa_ca", side_effect=lambda flash: flash == b"rsa"), \
                    mock.patch.object(fs, "trusts", side_effect=lambda flash, pem:
                                      None if b"sonoff" not in flash else pem is not None and pem in flash):
                return [name.removesuffix("@sonoff-s60-cdef") for name in fs.untrusting_starts()]

    def test_a_stub_starts_recipe_holds_the_sha256_of_the_ca_it_trusts_made_first_where_there_is_none(self):
        """A start on the stub made against another tree's CA (a spread's, before SHARED_CA) is not ready:
        its recipe holds the CA's SHA-256 - the RSA one's for a firmware trusting eWeLink's RSA CA - which
        prep makes before it tells the recipes, as emu.sh would, so the first making writes the CA its run
        trusts. On eWeLink a recipe holds no CA."""
        with tempfile.TemporaryDirectory() as root:
            emu, backup = Path(root) / "emulation", Path(root) / "flash.bin"
            backup.write_bytes(b"rsa")
            with mock.patch.object(fs, "EMU", emu), mock.patch.object(fs, "backup_flash", return_value=backup), \
                    mock.patch.object(fs, "STUB_CLOUD", True), \
                    mock.patch.object(fs, "holds_rsa_ca", side_effect=lambda flash: flash == b"rsa"), \
                    mock.patch.object(fs.subprocess, "run") as made:
                self.assertEqual({recipe["ca"] for recipe in fs.start_recipes().values()}, {None})
                fs.stub_ca_made()
                (emu / "stub-cloud-rsa").mkdir(parents=True)
                (emu / "stub-cloud-rsa/ca.crt").write_bytes(b"one CA")
                (emu / "stub-cloud").mkdir()
                (emu / "stub-cloud/ca.crt").write_bytes(b"the EC one")
                recipes = fs.start_recipes()
                self.assertEqual({recipe["ca"] for recipe in recipes.values()}, {hashlib.sha256(b"one CA").hexdigest()})
                (emu / "stub-cloud-rsa/ca.crt").write_bytes(b"another tree's")
                self.assertTrue(all(fs.start_recipes()[start] != recipe for start, recipe in recipes.items()))
                with mock.patch.object(fs, "STUB_CLOUD", False):
                    self.assertTrue(all("ca" not in recipe for recipe in fs.start_recipes().values()))
        command = made.call_args.args[0]
        self.assertEqual(command[-3:], ["--out-dir", str(emu / "stub-cloud-rsa"), "--rsa"])
        self.assertTrue(command[2].endswith("tools/ewelink/stub_cloud/make_ca.py"))

    def test_a_copy_from_another_tree_is_looked_at_where_it_is_checked(self):
        """saved_starts.read checks a copy beside its place, before it takes it (saved_starts.at): its flashes
        are looked at there, though nothing is in place yet, and what is in place is not."""
        backup = "captures/devices/12-34-56-ab-cd-ef/sonoff-backup/flash.bin"
        saved = {"stub-suite-esphome": {"flash.bin": b"esphome", backup: b"sonoff NEW"}}
        copies = {"stub-suite-tasmota": {"flash.bin": b"tasmota", backup: b"sonoff OLD"},
                  "stub-suite-esphome": {"flash.bin": b"esphome", backup: b"sonoff OLD"}}
        self.assertEqual(self.untrusting(saved, True, {"stub-cloud-rsa": b"NEW"}, copies),
                         ["stub-suite-esphome", "stub-suite-tasmota"])

    def test_a_saved_device_trusting_a_stub_ca_made_before_the_one_there_now_is_found(self):
        # Seen: the stub's RSA CA made again the day after the S60's saved devices,
        # whose Sonoff backups turned the stub down (unknown_ca), so a run back
        # to Sonoff's failed its checks.
        backup = "captures/devices/12-34-56-ab-cd-ef/sonoff-backup/flash.bin"
        saved = {"stub-suite-tasmota": {"flash.bin": b"tasmota", backup: b"sonoff OLD"},
                 "stub-suite-stockC2-tasmota": {"flash.bin": b"sonoff NEW"},
                 "stub-suite-esphome": {"flash.bin": b"esphome", backup: b"sonoff NEW"},
                 "stub-suite-tasmota-nobackup": {"flash.bin": b"tasmota"}}
        self.assertEqual(self.untrusting(saved, True, {"stub-cloud-rsa": b"NEW", "stub-cloud": b"EC"}),
                         ["stub-suite-tasmota"])

    def test_one_trusting_the_other_kind_of_ca_is_found_too(self):
        # The S60's update devices, made before emu.sh gave its firmware an RSA CA.
        saved = {"stub-suite-tasmota-earlier": {"captures/devices/12-34-56-ab-cd-ef/sonoff-backup/flash.bin":
                                                b"sonoff EC"}}
        self.assertEqual(self.untrusting(saved, True, {"stub-cloud-rsa": b"RSA", "stub-cloud": b"EC"}),
                         ["stub-suite-tasmota-earlier"])
        self.assertEqual(self.untrusting(saved, False, {"stub-cloud-rsa": b"RSA", "stub-cloud": b"EC"}), [])

    def test_with_no_stub_ca_yet_every_saved_sonoff_firmware_is_found(self):
        # emu.sh makes one afresh, which none of them trusts.
        self.assertEqual(self.untrusting({"stub-suite-stockC2-tasmota": {"flash.bin": b"sonoff EC"}}, False, {}),
                         ["stub-suite-stockC2-tasmota"])

    def test_another_devices_and_the_real_clouds_saved_devices_are_left_out(self):
        backup = "captures/devices/{}/sonoff-backup/flash.bin"
        saved = {"stub-suite-tasmota": {backup.format("12-34-56-ab-cd-ef"): b"sonoff EC"},
                 "stub-suite-tasmota@sonoff-pow-elite-2d01": {backup.format("12-34-56-e3-2d-01"): b"sonoff OLD"},
                 "suite-tasmota": {backup.format("12-34-56-ab-cd-ef"): b"sonoff COOLKIT"}}
        self.assertEqual(self.untrusting(saved, False, {"stub-cloud": b"EC"}), [])

    def test_the_connection_log_says_each_connection_once_up_and_once_gone(self):
        session = "ipv4 2 tcp 6 300 ESTABLISHED src=192.168.60.50 dst=192.0.2.81 sport=50280 dport=443 "
        closing = "ipv4 2 tcp 6 10 CLOSE src=192.168.60.50 dst=192.0.2.81 sport=50280 dport=443 "
        fetched = "ipv4 2 tcp 6 120 TIME_WAIT src=192.168.60.50 dst=192.168.60.1 sport=1 dport=8089 "
        seen, said = {}, []
        for at, conntrack in (("1", session), ("2", session + "\n" + fetched), ("3", closing), ("4", closing),
                              ("5", "")):
            said += fs.connection_changes(seen, "autoflash-emu-1", conntrack, at, [fs.DEVICE_IP])
        self.assertEqual(said, ["1 autoflash-emu-1 ESTABLISHED 192.0.2.81:443", "3 autoflash-emu-1 CLOSE 192.0.2.81:443"])
        self.assertEqual(seen, {})

    def test_the_real_cloud_keeps_where_ewelink_is_under_test(self):
        def kind(route, step, fault, arg):
            return fs.kind_of({"route": route, "step": step, "fault": fault, "arg": arg})
        self.assertEqual(kind("sonoff>tasmota", "C2", "outage", 120), "cloud")    # every length at C2
        self.assertEqual(kind("sonoff>esphome", "C2", "token", "login"), "cloud")
        self.assertEqual(kind("sonoff>tasmota", "C3fb", "deviceoff", 180), "cloud")
        self.assertEqual(kind("sonoff>tasmota", "C3fb", "outage", 30), "stub")
        self.assertEqual(kind("sonoff>tasmota", "C3", "deviceoff", 1), "cloud")     # sent again through it
        self.assertEqual(kind("sonoff>tasmota", "C3", "crash", 60), "stub")
        self.assertEqual(kind("sonoff>tasmota", "C2", "legacy", "v1.2.0"), "cloud")
        self.assertEqual(kind("sonoff>tasmota", "G1", "legacy", "v1.2.0"), "stub")
        self.assertEqual(kind("tasmota>esphome", "start", "legacy", "v2.0.2"), "stub")
        self.assertEqual(kind("tasmota>esphome", "F4", "crash", 1), "any")

    def test_a_real_cloud_batch_leaves_the_stub_only_scenarios_out(self):
        rows = [{"id": "c", "route": "sonoff>tasmota", "step": "C2", "fault": "crash", "arg": 1},
                {"id": "s", "route": "sonoff>tasmota", "step": "C3", "fault": "crash", "arg": 60}]
        ran, said = [], []

        def worker(n, todo, lock, cloud, *rest):
            while not todo.empty():
                ran.append(todo.get()["id"])
        with mock.patch.object(fs, "scenarios", return_value=rows), mock.patch.object(fs.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fs, "LOGS"), mock.patch.object(fs, "own_copy"), mock.patch.object(fs.saved_starts, "ensure"), \
                mock.patch.object(fs, "STUB_CLOUD", False), mock.patch.object(fs, "NO_CLOUD", False), \
                mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_CONNECTION_LOG": "0"}), \
                mock.patch.object(fs, "cloud_workers", return_value=1), mock.patch.object(fs, "worker", worker), \
                mock.patch.object(fs.time, "sleep"), mock.patch.object(fs, "report"), \
                mock.patch.object(fs.scenario_times, "times", return_value={}), \
                mock.patch("builtins.print", side_effect=lambda *a, **k: said.append(" ".join(map(str, a)))):
            fs.batch()
        self.assertEqual(ran, ["c"])
        self.assertTrue(any("1 left to the stub" in line for line in said))

    def test_the_devices_way_to_the_internet_is_shut_as_a_clean_up_that_says_it_cannot_and_never_raises(self):
        said = []
        monitor = fs.DeviceMonitor(mock.Mock(n=24, state=Path("/nonexistent"), say=said.append))
        silent = fs.emulator_harness.DockerSilent("Docker did not say where the device in autoflash-emu-24 is")
        with mock.patch.object(fs, "device_internet", side_effect=silent):
            monitor.shut()
        self.assertEqual(len(said), 1)
        self.assertIn("did not say where the device", said[0])

    def test_a_turn_given_that_cannot_be_opened_is_given_back_and_the_error_raised(self):
        # Seen under review: the turn was held for ever by a device_internet that raised before the try.
        said = []
        monitor = fs.DeviceMonitor(mock.Mock(n=24, state=Path("/nonexistent"), say=said.append))
        silent = fs.emulator_harness.DockerSilent("Docker did not say")
        monitor.run_text = lambda: ""
        monitor.intents = lambda run: None
        with mock.patch.object(fs, "device_internet", side_effect=silent), mock.patch.object(fs, "CLOUD") as cloud, \
                mock.patch.object(fs, "cloud_connections", return_value=set()), \
                self.assertRaises(fs.emulator_harness.DockerSilent):
            monitor.hold("a turn")
        cloud.release.assert_called_once_with(24)

    def batch_told_to_stop(self, told="worker", send=None):
        """A batch run to its end with the real stop_on_signals, TERM coming in its worker, as its
        stats are sent (`told` "send") or never: the events in order."""
        import signal
        _patches[0].stop()   # the real stop_on_signals, here
        self.addCleanup(_patches[0].start)
        handlers, events = [], []

        def worker(n, todo, lock, cloud=False, room=None, crew=None):
            crew.register("autoflash-emu-71")
            if told == "worker":
                handlers[0](signal.SIGTERM, None)   # TERM, in the middle of the batch

        def sent(out):
            events.append(("send",))
            if told == "send":
                handlers[0](signal.SIGTERM, None)   # TERM, as the stats are sent
            return send(out) if send else ""
        patches = [mock.patch.object(fs.batch_workers.signal, "signal",
                                     side_effect=lambda number, handler: handlers.append(handler)),
                   mock.patch.object(fs.batch_workers.os, "_exit", side_effect=lambda status: events.append(("exit", status))),
                   mock.patch.object(fs.batch_workers, "SETTLE", 0.05),
                   mock.patch.object(fs.emulator_harness, "stop",
                                     side_effect=lambda *names, **_: events.append(("stop", names)) or True),
                   mock.patch.object(fs, "report", side_effect=lambda: events.append(("report",))),
                   mock.patch.object(fs, "scenarios", return_value=[]),
                   mock.patch.object(fs.fault_verdicts, "latest", return_value={}),
                   mock.patch.object(fs, "LOGS"), mock.patch.object(fs, "own_copy"), mock.patch.object(fs.saved_starts, "ensure"),
                   mock.patch.object(fs, "STUB_CLOUD", False), mock.patch.object(fs, "NO_CLOUD", False),
                   mock.patch.object(fs, "FIRST", 71),
                   mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_CONNECTION_LOG": "0", "AUTOFLASH_EMU_ANY_WORKERS": "0"}),
                   mock.patch.object(fs, "cloud_workers", return_value=1), mock.patch.object(fs, "worker", worker),
                   mock.patch.object(fs.time, "sleep"), mock.patch.object(fs.scenario_times, "times", return_value={}),
                   mock.patch("builtins.print"), mock.patch.object(fs.emulator_cap, "take"),
                   mock.patch.object(fs.emulator_stats, "began"),
                   mock.patch.object(fs.emulator_stats, "send", side_effect=sent)]
        with tempfile.TemporaryDirectory() as out, mock.patch.object(fs, "OUT", Path(out)):
            for patcher in patches:
                patcher.start()
                self.addCleanup(patcher.stop)
            fs.batch()
        return events

    def test_a_batch_told_to_stop_mid_run_exits_143_only_after_the_stopper_has_stopped_its_containers(self):
        # Else the main thread reports and ends with SystemExit, and the stopper - a daemon thread -
        # dies with the interpreter before the containers are stopped.
        import signal
        events = self.batch_told_to_stop()
        leaving = events.index(("exit", 128 + signal.SIGTERM))
        self.assertLess(events.index(("stop", ("autoflash-emu-71",))), leaving)
        self.assertLess(leaving, events.index(("report",)), "nothing is reported before the stopper has exited")

    def test_a_batch_told_to_stop_while_it_sends_its_stats_reports_nothing_before_the_stopper_has_exited(self):
        import signal
        events = self.batch_told_to_stop(told="send")
        self.assertLess(events.index(("exit", 128 + signal.SIGTERM)), events.index(("report",)))

    def test_a_ctrl_c_in_the_staggered_start_stops_the_runs_under_way_and_they_write_no_row(self):
        # Seen: a Ctrl-C as the batch slept between starting its workers ended its main thread
        # with a traceback, the process lived on, two scenarios under way wrote their rows, and
        # their emulator stayed up for minutes. Each Ctrl-C here is what the process would meet:
        # the handler installed for SIGINT, or Python's own, which raises KeyboardInterrupt.
        import signal
        _patches[0].stop()   # the real stop_on_signals, here
        self.addCleanup(_patches[0].start)
        handlers, events, rows = {}, [], []
        under_way, released = threading.Event(), threading.Event()
        self.addCleanup(released.set)

        def worker(n, todo, lock, cloud=False, room=None, crew=None):
            crew.register(f"autoflash-emu-{n}")
            events.append(("started", n))
            under_way.set()
            released.wait(10)   # its scenario under way as the Ctrl-C comes
            crew.record(rows.append, n)

        def sleep(seconds):
            if seconds == 20 and under_way.wait(10) and not handlers.get("pressed"):   # the stagger
                handlers["pressed"] = True
                handler = handlers.get(signal.SIGINT)
                if handler is None:
                    raise KeyboardInterrupt
                handler(signal.SIGINT, None)

        def leave(status):
            events.append(("exit", status))
            released.set()
        patches = [mock.patch.object(fs.batch_workers.signal, "signal",
                                     side_effect=lambda number, handler: handlers.__setitem__(number, handler)),
                   mock.patch.object(fs.batch_workers.os, "_exit", side_effect=leave),
                   mock.patch.object(fs.batch_workers, "SETTLE", 0.05),
                   mock.patch.object(fs.emulator_harness, "stop",
                                     side_effect=lambda *names, **_: events.append(("stop", names)) or True),
                   mock.patch.object(fs, "report"), mock.patch.object(fs, "scenarios", return_value=[]),
                   mock.patch.object(fs.fault_verdicts, "latest", return_value={}),
                   mock.patch.object(fs, "LOGS"), mock.patch.object(fs, "own_copy"), mock.patch.object(fs.saved_starts, "ensure"),
                   mock.patch.object(fs, "STUB_CLOUD", False), mock.patch.object(fs, "NO_CLOUD", False),
                   mock.patch.object(fs, "FIRST", 81),
                   mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_CONNECTION_LOG": "0", "AUTOFLASH_EMU_ANY_WORKERS": "0"}),
                   mock.patch.object(fs, "cloud_workers", return_value=2), mock.patch.object(fs, "worker", worker),
                   mock.patch.object(fs.time, "sleep", side_effect=sleep),
                   mock.patch.object(fs.scenario_times, "times", return_value={}),
                   mock.patch("builtins.print"), mock.patch.object(fs.emulator_cap, "take"),
                   mock.patch.object(fs.emulator_stats, "began"), mock.patch.object(fs.emulator_stats, "send", return_value="")]
        with tempfile.TemporaryDirectory() as out, mock.patch.object(fs, "OUT", Path(out)):
            for patcher in patches:
                patcher.start()
                self.addCleanup(patcher.stop)
            try:
                fs.batch()
            except KeyboardInterrupt:   # caught: raised on, it would end every test after this one
                self.fail("the Ctrl-C met Python's own handler: the batch's was not installed before the stagger")
        self.assertIn(("stop", ("autoflash-emu-81",)), events)
        self.assertLess(events.index(("stop", ("autoflash-emu-81",))), events.index(("exit", 128 + signal.SIGINT)))
        self.assertEqual(rows, [], "a scenario cut off writes no row")
        self.assertNotIn(("started", 82), events, "no worker started after the Ctrl-C")

    def test_stats_that_cannot_be_sent_are_said_and_the_batch_still_reports(self):
        def fails(out):
            raise OSError("no network")
        events = self.batch_told_to_stop(told=None, send=fails)
        self.assertEqual(events[-2:], [("send",), ("report",)])
    def test_a_batch_told_to_stop_ends_each_of_its_emulators_and_the_api_beside_it(self):
        with mock.patch.object(fs, "scenarios", return_value=[]), mock.patch.object(fs.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fs, "LOGS"), mock.patch.object(fs, "own_copy"), mock.patch.object(fs.saved_starts, "ensure"), \
                mock.patch.object(fs, "STUB_CLOUD", False), mock.patch.object(fs, "NO_CLOUD", False), \
                mock.patch.object(fs, "FIRST", 71), \
                mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_CONNECTION_LOG": "0", "AUTOFLASH_EMU_ANY_WORKERS": "0"}), \
                mock.patch.object(fs, "cloud_workers", return_value=2), mock.patch.object(fs, "worker", lambda *a: None), \
                mock.patch.object(fs.time, "sleep"), mock.patch.object(fs, "report"), \
                mock.patch.object(fs.scenario_times, "times", return_value={}), mock.patch("builtins.print"), \
                tempfile.TemporaryDirectory() as out, mock.patch.object(fs, "OUT", Path(out)), \
                mock.patch.object(fs.emulator_cap, "take"), mock.patch.object(fs.emulator_stats, "began"), \
                mock.patch.object(fs.emulator_stats, "send", return_value=""):   # nothing real: no claim, no stats
            fs.batch()
        fs.batch_workers.Workers.stop_on_signals.assert_called_with()   # the harness's stop and grace, its own defaults

    def test_status_reads_the_results_given_as_the_beken_suite_does(self):
        with mock.patch.object(fs.fault_status, "main", return_value=0) as status, \
                mock.patch.object(fs.sys, "argv", ["fault_suite.py", "status", "one/suite-stub", "--ids", "all.txt"]), \
                self.assertRaises(SystemExit) as ended:
            fs.main()
        self.assertEqual(ended.exception.code, 0)
        argv, every, root, _ = status.call_args.args
        self.assertEqual((argv, root), (["one/suite-stub", "--ids", "all.txt"], fs.EMU))
        self.assertEqual([sc["id"] for sc in every], [sc["id"] for sc in fs.scenarios()])

    def test_share_writes_each_machines_share_from_the_times_kept_here_and_given(self):
        with tempfile.TemporaryDirectory() as directory:
            ids = Path(directory) / "all.txt"
            ids.write_text("a any\nb any\n", encoding="utf-8")
            rows = [{"id": "a"}, {"id": "b"}]
            emulation = Path(directory, "emulation")
            Path(emulation, "kept", "second").mkdir(parents=True)
            with mock.patch.object(fs, "scenarios", return_value=rows), mock.patch.object(fs, "EMU", emulation), \
                    mock.patch.object(fs.scenario_times, "times", return_value={"a": 60, "b": 60}) as took, \
                    mock.patch.object(fs.sys, "argv", ["fault_suite.py", "share", str(ids), "1", "1",
                                                       "--times-from", "elsewhere"]), \
                    mock.patch("builtins.print"):
                fs.main()
            # Its own folders, those kept from another machine, and those given.
            self.assertEqual(took.call_args.args, (emulation, emulation / "kept" / "second", Path("elsewhere")))
            self.assertEqual([Path(f"{ids}.{n}").read_text(encoding="utf-8") for n in (1, 2)], ["a\n", "b\n"])

    def test_a_scenario_its_skip_file_names_is_left_out_as_the_batch_runs(self):
        import queue
        import threading
        todo = queue.Queue()
        for i in "ab":
            todo.put({"id": i, "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60})
        ran = []

        class Started:
            def __init__(self, n, sc, log, crew=None):
                ran.append(sc["id"])

            def go(self):
                return {"verdict": "PASS"}
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(fs, "OUT", Path(out)), mock.patch.object(fs, "LOGS", Path(out)), \
                mock.patch.object(fs, "memory_now", return_value=(fs.LOW_MEMORY_KB * 2, None)), \
                mock.patch.object(fs.cpu_load, "wait_for_room"), \
                mock.patch.object(fs, "Scenario", Started), mock.patch.object(fs, "TUNER"), \
                mock.patch("builtins.print"):
            Path(out, "skip.txt").write_text("a\n", encoding="utf-8")
            fs.worker(1, todo, threading.Lock())
        self.assertEqual(ran, ["b"])

    def worker_of(self, raises, cut_off=False, stop_error=None, starts=None, earlier=(), admission=None):
        """What the worker did with a scenario that `raises`: the rows it
        wrote, and whether it went on to print the verdict."""
        import queue
        import threading
        todo = queue.Queue()
        todo.put({"id": "a", "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60})
        crew = fs.batch_workers.Workers(say=lambda line: None)
        if cut_off:
            crew.terminated.set()

        class Fails:
            def __init__(self, n, sc, log, crew=None):
                self.starts = starts or containers("a")

            def go(self):
                raise raises
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(fs, "OUT", Path(out)), mock.patch.object(fs, "LOGS", Path(out)), \
                mock.patch.object(fs, "RESULTS", Path(out, "results.jsonl")), \
                mock.patch.object(fs.fault_verdicts, "rows", return_value=[{"id": "a", "verdict": v} for v in earlier]), \
                mock.patch.object(fs, "memory_now", return_value=(fs.LOW_MEMORY_KB * 2, None)), \
                mock.patch.object(fs.cpu_load, "wait_for_room"), \
                mock.patch.object(fs.emulator_cap, "admitted", side_effect=admission) if admission else \
                contextlib.nullcontext(), \
                mock.patch.object(fs, "Scenario", Fails), mock.patch.object(fs, "TUNER"), \
                mock.patch.object(fs.fault_verdicts, "append_row") as append, \
                mock.patch.object(fs.emulator_harness, "stop", side_effect=stop_error) as stopped, \
                mock.patch.object(fs.emulator_stats, "fault_run"), \
                mock.patch("builtins.print") as printed:
            fs.worker(1, todo, threading.Lock(), crew=crew)
        self.last_crew, self.last_stop = crew, stopped
        return append, printed

    def test_a_helpers_error_that_is_no_exception_is_one_row_not_a_worker_that_died(self):
        silence = fs.emulator_harness.Silence()
        silence.watching(lambda: (_ for _ in ()).throw(SystemExit(3)))
        with self.assertRaises(RuntimeError) as kept:
            silence.raise_if()
        append, _ = self.worker_of(kept.exception)
        self.assertEqual([call.args[1]["verdict"] for call in append.call_args_list], ["HARNESS-ERROR"])
        self.assertTrue(self.last_crew.going(), "no worker died, so the batch carries on")

    def test_docker_silent_as_a_slot_is_waited_for_is_a_harness_error_row_and_the_batch_stops_saying_why(self):
        silent = fs.emulator_harness.DockerSilent("Docker has not answered for 10 minutes")
        append, _ = self.worker_of(OSError("never run"), admission=silent)
        self.assertEqual([call.args[1]["verdict"] for call in append.call_args_list], ["HARNESS-ERROR"])
        self.assertIn("no slot was taken", append.call_args.args[1]["notes"]["admission"])
        self.assertFalse(self.last_crew.going())
        self.assertEqual(self.last_crew.why, "Docker has not answered for 10 minutes")

    def test_a_scenario_that_raises_is_a_row_and_then_a_stop_that_may_fail_without_replacing_it(self):
        silent = fs.emulator_harness.DockerSilent("Docker did not answer stopping autoflash-emu-1")
        append, printed = self.worker_of(OSError("disk"), stop_error=silent)
        self.assertEqual([call.args[1]["verdict"] for call in append.call_args_list], ["HARNESS-ERROR"])
        # Said, and the batch stopped: the emulator may be up yet, and its slot is not a free one.
        self.assertFalse(self.last_crew.going())
        self.assertIn("did not answer", self.last_crew.why)
        self.assertIn("its emulator could not be stopped", self.last_crew.why)

    def test_a_scenario_whose_stop_after_its_row_succeeds_leaves_the_batch_going(self):
        append, _ = self.worker_of(OSError("disk"))
        self.assertEqual(append.call_count, 1)
        self.assertTrue(self.last_crew.going())

    def test_a_worker_leaving_its_slot_by_an_error_that_is_no_exception_stops_the_emulator_first(self):
        import contextlib
        import queue
        import threading
        events = []

        @contextlib.contextmanager
        def admitted(*args):
            try:
                yield 1
            finally:
                events.append("released")
        todo = queue.Queue()
        todo.put({"id": "a", "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60})

        class Interrupted:
            def __init__(self, n, sc, log, crew=None):
                pass

            def go(self):
                raise KeyboardInterrupt
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(fs, "OUT", Path(out)), mock.patch.object(fs, "LOGS", Path(out)), \
                mock.patch.object(fs, "memory_now", return_value=(fs.LOW_MEMORY_KB * 2, None)), \
                mock.patch.object(fs.cpu_load, "wait_for_room"), mock.patch.object(fs.emulator_cap, "admitted", admitted), \
                mock.patch.object(fs, "Scenario", Interrupted), mock.patch.object(fs, "TUNER"), \
                mock.patch.object(fs.fault_verdicts, "append_row") as append, \
                mock.patch.object(fs.emulator_harness, "stop", side_effect=lambda *n: events.append(f"stop {n}")), \
                mock.patch("builtins.print"), self.assertRaises(KeyboardInterrupt):
            fs.worker(1, todo, threading.Lock())
        self.assertEqual(events, [f"stop {(fs.name(1), fs.name(1) + '-api')}", "released"])
        append.assert_not_called()

    def test_a_worker_waiting_for_memory_stops_waiting_when_the_batch_is_told_to_stop(self):
        import queue
        import threading
        todo = queue.Queue()
        todo.put({"id": "a", "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60})
        crew = fs.batch_workers.Workers(say=lambda line: None)
        reads = []

        def low():
            reads.append(1)
            if len(reads) == 2:
                crew.stop("a test's")
            return (fs.LOW_MEMORY_KB // 2, None)

        class Never:
            def __init__(self, *args):
                raise AssertionError("a scenario was started")
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(fs, "OUT", Path(out)), mock.patch.object(fs, "LOGS", Path(out)), \
                mock.patch.object(fs, "memory_now", side_effect=low), mock.patch.object(fs.time, "sleep"), \
                mock.patch.object(fs, "Scenario", Never):
            fs.worker(1, todo, threading.Lock(), crew=crew)
        self.assertEqual(len(reads), 2)

    def test_a_scenario_that_raises_with_its_emulator_started_again_is_judged_as_any_other_is(self):
        # Else an emulator that is lost every time would be run again for ever, as an error.
        starts = containers("a", "b")
        starts.seen()
        append, _ = self.worker_of(OSError("its emulator was stopped under it"), starts=starts)
        row = append.call_args.args[1]
        self.assertEqual(row["verdict"], fs.fault_verdicts.EMULATOR_RESTARTED)
        self.assertEqual(row["notes"]["verdict_before_restart"], "HARNESS-ERROR")

    def test_a_scenario_that_raises_and_is_lost_again_is_a_done_row_so_that_a_batch_ends(self):
        # Else its row, with no mark that its fault was brought, would be run again for ever.
        starts = containers("a", "b")
        starts.seen()
        append, _ = self.worker_of(OSError("its emulator was stopped under it"), starts=starts,
                                   earlier=[fs.fault_verdicts.EMULATOR_RESTARTED])
        row = append.call_args.args[1]
        self.assertEqual(row["verdict"], fs.fault_verdicts.EMULATOR_LOST_AGAIN)
        self.assertTrue(fs.fault_verdicts.done(row))

    def test_a_scenario_cut_off_by_the_batch_being_told_to_stop_leaves_no_row_and_no_line(self):
        append, printed = self.worker_of(OSError("its emulator was stopped under it"), cut_off=True)
        append.assert_not_called()
        self.assertFalse(any("HARNESS-ERROR" in str(call.args) for call in printed.call_args_list))

    def test_a_scenario_that_raised_as_the_batch_was_cut_off_has_its_emulator_stopped_once(self):
        self.worker_of(OSError("its emulator was stopped under it"), cut_off=True)
        self.last_stop.assert_called_once()

    def test_a_scenario_cut_off_as_it_starts_its_emulator_has_it_stopped_before_its_slot_goes(self):
        # BatchStopping is no Exception: the worker leaves the slot's block by it, and the slot
        # would go to another scenario while the emulator was still stopping.
        import contextlib
        import queue
        import threading
        events = []

        @contextlib.contextmanager
        def admitted(*args):
            events.append("admitted")
            try:
                yield 1
            finally:
                events.append("released")
        todo = queue.Queue()
        todo.put({"id": "a", "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60})

        class Cut:
            def __init__(self, n, sc, log, crew=None):
                self.starts = containers("a")

            def go(self):
                raise fs.batch_workers.BatchStopping
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(fs, "OUT", Path(out)), mock.patch.object(fs, "LOGS", Path(out)), \
                mock.patch.object(fs, "memory_now", return_value=(fs.LOW_MEMORY_KB * 2, None)), \
                mock.patch.object(fs.cpu_load, "wait_for_room"), mock.patch.object(fs.emulator_cap, "admitted", admitted), \
                mock.patch.object(fs, "Scenario", Cut), mock.patch.object(fs, "TUNER"), \
                mock.patch.object(fs.fault_verdicts, "append_row") as append, \
                mock.patch.object(fs.emulator_harness, "stop", side_effect=lambda *n: events.append(f"stop {n}")), \
                mock.patch("builtins.print"), self.assertRaises(fs.batch_workers.BatchStopping):
            fs.worker(1, todo, threading.Lock())
        self.assertEqual(events, ["admitted", f"stop {(fs.name(1), fs.name(1) + '-api')}", "released"])
        append.assert_not_called()

    def test_a_scenario_cut_off_whose_stop_fails_says_so_and_still_ends_as_cut_off(self):
        import queue
        import threading
        todo = queue.Queue()
        todo.put({"id": "a", "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60})

        class Cut:
            def __init__(self, n, sc, log, crew=None):
                self.starts = containers("a")

            def go(self):
                raise fs.batch_workers.BatchStopping
        silent = fs.emulator_harness.DockerSilent("Docker did not answer stopping autoflash-emu-1")
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(fs, "OUT", Path(out)), mock.patch.object(fs, "LOGS", Path(out)), \
                mock.patch.object(fs, "memory_now", return_value=(fs.LOW_MEMORY_KB * 2, None)), \
                mock.patch.object(fs.cpu_load, "wait_for_room"), \
                mock.patch.object(fs, "Scenario", Cut), mock.patch.object(fs, "TUNER"), \
                mock.patch.object(fs.emulator_harness, "stop", side_effect=silent), \
                mock.patch("builtins.print") as printed, self.assertRaises(fs.batch_workers.BatchStopping):
            fs.worker(1, todo, threading.Lock())
        self.assertTrue(any("did not answer" in str(call.args) for call in printed.call_args_list))

    def test_a_scenario_waits_for_room_before_it_starts(self):
        import queue
        import threading
        todo = queue.Queue()
        todo.put({"id": "a", "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60})
        events = []

        class Started:
            def __init__(self, *args):
                events.append("run")

            def go(self):
                return {"verdict": "PASS"}
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(fs, "OUT", Path(out)), mock.patch.object(fs, "LOGS", Path(out)), \
                mock.patch.object(fs, "memory_now", return_value=(fs.LOW_MEMORY_KB * 2, None)), \
                mock.patch.object(fs.cpu_load, "wait_for_room", side_effect=lambda *a: events.append("wait")), \
                mock.patch.object(fs, "Scenario", Started), mock.patch.object(fs, "TUNER"), \
                mock.patch("builtins.print"):
            fs.worker(1, todo, threading.Lock())
        self.assertEqual(events, ["wait", "run"])

    def test_a_batch_says_each_verdict_as_the_beken_suite_does(self):
        import queue
        import threading
        todo = queue.Queue()
        todo.put({"id": "a", "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60})

        class Started:
            def __init__(self, *args):
                pass

            def go(self):
                return {"verdict": "FAIL", "notes": {}}
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(fs, "OUT", Path(out)), mock.patch.object(fs, "LOGS", Path(out)), \
                mock.patch.object(fs, "memory_now", return_value=(fs.LOW_MEMORY_KB * 2, None)), \
                mock.patch.object(fs.cpu_load, "wait_for_room"), \
                mock.patch.object(fs, "Scenario", Started), mock.patch.object(fs, "TUNER"), \
                mock.patch.object(fs.fault_verdicts, "batch_line", return_value="the line") as line, \
                mock.patch("builtins.print") as printed:
            fs.worker(81, todo, threading.Lock())
        line.assert_called_once_with(81, "FAIL", "a", {})
        printed.assert_any_call("the line", flush=True)

    def test_a_disk_that_stays_full_stops_the_batch_before_the_next_scenario(self):
        import queue
        import threading
        todo = queue.Queue()
        todo.put({"id": "a", "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60})
        crew = fs.batch_workers.Workers(lambda line: None)
        with tempfile.TemporaryDirectory() as out, \
                mock.patch.object(fs, "OUT", Path(out)), mock.patch.object(fs, "LOGS", Path(out)), \
                mock.patch.object(fs, "memory_now", return_value=(fs.LOW_MEMORY_KB * 2, None)), \
                mock.patch.object(fs.disk_space, "wait_for_room", return_value=False), \
                mock.patch.object(fs.disk_space, "stop_reason", return_value="disk full"), \
                mock.patch.object(fs, "Scenario", side_effect=AssertionError("started")), \
                mock.patch.object(fs, "TUNER"):
            fs.worker(1, todo, threading.Lock(), crew=crew)
        self.assertEqual(crew.why, "disk full")

    def test_a_worker_that_dies_stops_the_batch_loudly(self):
        rows = [{"id": i, "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60} for i in "abcd"]
        taken = []

        def worker(n, todo, lock, cloud, room, crew):
            if n == 1:
                raise OSError(28, "No space left on device")
            crew.stopping.wait(5)
            while crew.going() and not todo.empty():
                taken.append(todo.get())
        with mock.patch.object(fs, "scenarios", return_value=rows), \
                mock.patch.object(fs.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fs, "LOGS"), mock.patch.object(fs, "own_copy"), mock.patch.object(fs.saved_starts, "ensure"), \
                mock.patch.object(fs, "STUB_CLOUD", True), mock.patch.object(fs, "FIRST", 1), \
                mock.patch.object(fs, "worker", worker), \
                mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_STUB_WORKERS": "2"}), \
                mock.patch.object(fs.time, "sleep"), mock.patch.object(fs, "report") as report, \
                mock.patch.object(fs.emulator_cap, "take"), \
                mock.patch.object(fs.scenario_times, "times", return_value={}), \
                mock.patch("builtins.print") as said:
            with self.assertRaises(SystemExit) as stopped:
                fs.batch()
        self.assertIn("No space left on device", str(stopped.exception.code))
        self.assertEqual(taken, [])
        report.assert_called_once()   # what ran is still reported
        self.assertTrue(any("a worker died" in str(call.args[0]) for call in said.call_args_list if call.args))

    def test_a_batch_starts_the_longest_first(self):
        rows = [{"id": i, "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60} for i in "abc"]
        ran = []

        def worker(n, todo, lock, cloud, *rest):
            while not todo.empty():
                ran.append(todo.get()["id"])
        with mock.patch.object(fs, "scenarios", return_value=rows), mock.patch.object(fs.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fs, "LOGS"), mock.patch.object(fs, "own_copy"), mock.patch.object(fs.saved_starts, "ensure"), \
                mock.patch.object(fs, "STUB_CLOUD", True), mock.patch.object(fs, "worker", worker), \
                mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_STUB_WORKERS": "1"}), \
                mock.patch.object(fs.time, "sleep"), mock.patch.object(fs, "report"), \
                mock.patch.object(fs.scenario_times, "times", return_value={"a": 60, "b": 1800, "c": 300}) as took, \
                mock.patch.object(fs, "suite_roots", return_value=[Path("here"), Path("kept")]), \
                mock.patch("builtins.print"):
            fs.batch()
        self.assertEqual(ran, ["b", "c", "a"])
        self.assertEqual(took.call_args.args, (Path("here"), Path("kept")))

    def test_a_batch_leaves_out_the_ids_of_its_file_it_does_not_know(self):
        """A re-run file (fault_compare --rerun) may name a scenario this
        checkout's suite no longer has: skipped, as Beken's batch does."""
        rows = [{"id": i, "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60} for i in "abc"]
        ran, checked = [], []

        def worker(n, todo, lock, cloud, *rest):
            while not todo.empty():
                ran.append(todo.get()["id"])
        with tempfile.TemporaryDirectory() as tmp:
            wanted = Path(tmp, "again.txt")
            wanted.write_text("b\nno-such-id\nc extra\n", encoding="utf-8")
            with mock.patch.object(fs, "scenarios", return_value=rows), \
                    mock.patch.object(fs.fault_verdicts, "latest", return_value={}), \
                    mock.patch.object(fs, "LOGS"), \
                    mock.patch.object(fs, "own_copy"), mock.patch.object(fs.saved_starts, "ensure", side_effect=lambda needs, todo, *rest, **more: checked.extend(todo)), \
                    mock.patch.object(fs, "STUB_CLOUD", True), mock.patch.object(fs, "worker", worker), \
                    mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_STUB_WORKERS": "1"}), \
                    mock.patch.object(fs.time, "sleep"), mock.patch.object(fs, "report"), \
                    mock.patch.object(fs.scenario_times, "times", return_value={}), \
                    mock.patch("builtins.print"):
                fs.batch(str(wanted))
        self.assertEqual(sorted(ran), ["b", "c"])
        self.assertEqual(sorted(sc["id"] for sc in checked), ["b", "c"])

    def test_a_batch_says_which_scenarios_are_retired_as_lost_again_and_does_not_run_them(self):
        rows = [{"id": i, "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60} for i in "ab"]
        ran = []
        retired = {"a": {"id": "a", "verdict": "EMULATOR-LOST-AGAIN"}}

        def worker(n, todo, lock, cloud, *rest):
            while not todo.empty():
                ran.append(todo.get()["id"])
        with mock.patch.object(fs, "scenarios", return_value=rows), \
                mock.patch.object(fs.fault_verdicts, "latest", return_value=retired), \
                mock.patch.object(fs, "LOGS"), mock.patch.object(fs, "own_copy"), mock.patch.object(fs.saved_starts, "ensure"), \
                mock.patch.object(fs, "STUB_CLOUD", True), mock.patch.object(fs, "worker", worker), \
                mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_STUB_WORKERS": "1"}), \
                mock.patch.object(fs.time, "sleep"), mock.patch.object(fs, "report"), \
                mock.patch.object(fs.scenario_times, "times", return_value={}), \
                mock.patch("builtins.print") as printed:
            fs.batch()
        self.assertEqual(ran, ["b"])
        said = [call.args[0] for call in printed.call_args_list if call.args]
        self.assertEqual(sum("EMULATOR-LOST-AGAIN" in line and ": a." in line for line in said), 1)

    def test_a_batch_refused_for_saved_devices_not_ready_has_said_nothing_of_retired_scenarios(self):
        rows = [{"id": "a", "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60}]
        retired = {"a": {"id": "a", "verdict": "EMULATOR-LOST-AGAIN"}}
        with mock.patch.object(fs, "scenarios", return_value=rows), \
                mock.patch.object(fs.fault_verdicts, "latest", return_value=retired), \
                mock.patch.object(fs, "LOGS"), mock.patch.object(fs.saved_starts, "ensure", side_effect=SystemExit("refused")), \
                mock.patch.object(fs.scenario_times, "times", return_value={}), \
                mock.patch("builtins.print") as printed, self.assertRaises(SystemExit):
            fs.batch()
        self.assertFalse([call for call in printed.call_args_list if "EMULATOR-LOST-AGAIN" in str(call)])   # a batch that does not start does not announce its retired ones

    def numbered(self, first, stub, running=frozenset()):
        """The instances a batch's workers are given, each with whether it is a cloud one."""
        rows = [{"id": i, "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60} for i in "ab"]
        given = []

        def worker(n, todo, lock, cloud, *rest):
            given.append((n, cloud))
        with mock.patch.object(fs, "scenarios", return_value=rows), \
                mock.patch.object(fs.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fs, "LOGS"), mock.patch.object(fs, "own_copy"), mock.patch.object(fs.saved_starts, "ensure"), \
                mock.patch.object(fs, "STUB_CLOUD", stub), mock.patch.object(fs, "FIRST", first), \
                mock.patch.object(fs, "worker", worker), mock.patch.object(fs, "cloud_workers", return_value=1), \
                mock.patch.object(fs.TUNER, "most", 2), mock.patch.object(fs, "log_connections"), \
                mock.patch.object(fs.emulator_instances, "running", return_value=set(running)), \
                mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_STUB_WORKERS": "2", "AUTOFLASH_EMU_ANY_WORKERS": "2"}), \
                mock.patch.object(fs.time, "sleep"), mock.patch.object(fs, "report"), \
                mock.patch.object(fs.scenario_times, "times", return_value={}), \
                mock.patch("builtins.print"):
            fs.batch()
        return sorted(given)

    def test_a_batch_numbers_its_emulators_from_the_first_instance_given(self):
        self.assertEqual(self.numbered(81, stub=True), [(81, False), (82, False)])
        # The real cloud's turns first, as many as the tuner may allow, the others after them.
        self.assertEqual(self.numbered(81, stub=False), [(81, True), (82, True), (83, False), (84, False)])

    def test_a_batch_given_more_than_the_cores_hold_runs_them_saying_so(self):
        rows = [{"id": i, "route": "sonoff>tasmota", "step": "D1", "fault": "crash", "arg": 60} for i in "abcd"]
        given, said = [], []
        for kind, expected in ((fs.kinds.SONOFF_DUALR3, True), (fs.kinds.SONOFF_S60, False)):
            with self.subTest(kind=kind.key), mock.patch.object(fs, "DEVICE", kind), \
                    mock.patch.object(fs, "scenarios", return_value=rows), \
                    mock.patch.object(fs.fault_verdicts, "latest", return_value={}), \
                    mock.patch.object(fs, "LOGS"), mock.patch.object(fs, "own_copy"), mock.patch.object(fs.saved_starts, "ensure"), \
                        mock.patch.object(fs, "STUB_CLOUD", True), mock.patch.object(fs, "FIRST", 81), \
                    mock.patch.object(fs, "worker", lambda n, *rest: given.append(n)), \
                    mock.patch.object(fs, "log_connections"), \
                    mock.patch.object(fs.emulator_instances, "running", return_value=set()), \
                    mock.patch.object(fs.cpu_load.os, "cpu_count", return_value=4), \
                    mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_STUB_WORKERS": "4"}), \
                    mock.patch.object(fs.time, "sleep"), mock.patch.object(fs, "report"), \
                    mock.patch.object(fs.scenario_times, "times", return_value={}), \
                    mock.patch("builtins.print", side_effect=lambda *a, **k: said.append(" ".join(map(str, a)))):
                given.clear()
                said.clear()
                fs.batch()
                self.assertEqual(sorted(given), [81, 82, 83, 84])
                self.assertEqual(any("4 emulators at once need 8 cores" in line for line in said), expected)

    def test_a_batch_refuses_instances_another_run_has(self):
        with self.assertRaises(SystemExit) as refused:
            self.numbered(1, stub=True, running={2})
        self.assertIn("--first-instance 3", str(refused.exception))

    def test_a_stock_device_or_one_past_d5_is_made_with_the_helper_it_carries_not_a_converted_firmware(self):
        # Sonoff's firmware is not this checkout's to change, but the helper in it is: its pin only, so
        # a pin of Tasmota or ESPHome moving leaves them be, and the helper's remakes them.
        recipes = fs.start_recipes()
        for start in ("suite-stockC2-tasmota", "suite-stockC2-esphome", "suite-afterD5-tasmota", "suite-afterD5-esphome"):
            self.assertEqual(set(recipes[start]), {"bridge"}, start)
        self.assertEqual(recipes["suite-afterD5-tasmota"], recipes["suite-stockC2-esphome"])

    def test_a_starting_device_is_kept_only_when_its_run_got_there(self):
        # All six once listed as saved, each run stopped at "Discovering the device".
        stopped_early = "Stage  2 - Discovering the device - Stopped\nExit code 130"
        self.assertFalse(fs.prepared(stopped_early, None, False))
        self.assertFalse(fs.prepared(stopped_early, "C2", False))
        self.assertTrue(fs.prepared("     Result:               Converted\nExit code 0", None, False))
        self.assertTrue(fs.prepared("Stage  7 - Backing up Sonoff firmware - Stopped", "C2", True))

    def saved_as(self, mac, kind=kinds.SONOFF_S60, stub=True):
        with mock.patch.object(fs, "STUB_CLOUD", stub), mock.patch.object(fs, "MAC", mac), \
                mock.patch.object(fs, "DEVICE", kind):
            return fs.saved("suite-tasmota")

    def test_a_saved_device_is_named_for_its_kind_and_mac(self):
        self.assertEqual(self.saved_as(MAC), "stub-suite-tasmota@sonoff-s60-cdef")
        self.assertEqual(self.saved_as("12:34:56:00:11:22"), "stub-suite-tasmota@sonoff-s60-1122")
        self.assertEqual(self.saved_as(MAC, stub=False), "suite-tasmota@sonoff-s60-cdef")
        self.assertEqual(self.saved_as(None), "stub-suite-tasmota@sonoff-s60")

    def test_its_name_is_fixed_before_anything_is_saved(self):
        # Once chosen by whose records were saved there: a device's name
        # changed as another's prep saved, and two side by side took one.
        with tempfile.TemporaryDirectory() as emu, mock.patch.object(fs, "EMU", Path(emu)):
            before = self.saved_as("12:34:56:00:11:22")
            (Path(emu) / "saved" / before / "captures/devices/12-34-56-ab-cd-ef").mkdir(parents=True)
            self.assertEqual(self.saved_as("12:34:56:00:11:22"), before)

    def test_two_kinds_prepped_in_one_tree_take_names_of_their_own(self):
        # Seen: a POW Elite's and a Dual R3's prep side by side in one tree both
        # took stub-suite-tasmota, neither having saved yet as the other chose.
        with tempfile.TemporaryDirectory() as emu, mock.patch.object(fs, "EMU", Path(emu)), \
                mock.patch.object(fs, "STUB_CLOUD", True):
            names = set()
            for mac, kind in (("12:34:56:e3:2d:01", kinds.SONOFF_POW_ELITE), ("12:34:56:e3:2d:07", kinds.SONOFF_DUALR3)):
                with mock.patch.object(fs, "MAC", mac), mock.patch.object(fs, "DEVICE", kind):
                    names.add(fs.saved("suite-tasmota"))
        self.assertEqual(len(names), 2, names)


class RunWordsTests(unittest.TestCase):
    """The lines of a run the suite times its faults by, as the tool says them
    now: reworded, a fault would never fire there (NOT-FIRED)."""

    def test_c3_starts_at_the_line_the_backup_begins_with(self):
        import re
        source = (Path(__file__).resolve().parents[3] / "tools/autoflash/routes/espressif/installer.py")
        self.assertRegex(source.read_text(encoding="utf-8"), re.compile(fs.STARTS["C3"]))
        self.assertRegex("Backing up the device's Sonoff firmware - about a minute...", fs.STARTS["C3"])  # legacy

    def test_each_line_a_fault_waits_for_is_in_the_tools_code(self):
        # ownnet-dropsetup went NOT-FIRED in a whole run once its line was
        # shortened ("Sending the Wi-Fi details" no longer said).
        code = "\n".join(path.read_text(encoding="utf-8") for path in
                         (Path(__file__).resolve().parents[3] / "tools/autoflash").rglob("*.py"))
        for name, words in fs.SAID.items():
            with self.subTest(name):
                self.assertIn(words, code)

    def test_the_installer_sent_again_asks_for_a_turn_as_said_now_and_before_3_0_0(self):
        # Against the real cloud, once the line began "sending" in lower case,
        # no turn came for it: the device stayed shut off eWeLink, the send was
        # refused as offline, and prep and every C2 scenario after it stopped.
        for said in ("[14:47:27]     Back on its Sonoff firmware: sending the installer again (attempt 1 of 3).",
                     "[11:31:39] Sending the installer again (attempt 1 of 3)"):
            with self.subTest(said):
                self.assertTrue(fs.INTENT.search(said))
                self.assertTrue(fs.SENT.search(said))

    def test_the_person_switches_the_device_off_and_on_when_told_as_said_now_and_before_3_0_0(self):
        for said in ("[10:00:00]     No answer from the device: switch it off and on - it is safe now.",
                     "[10:00:00]     after a Wi-Fi outage, Sonoff's firmware can stay off it - switch it off and on:\n"
                     "[10:00:00]     at this stage that is safe. This carries on by itself."):
            with self.subTest(said):
                self.assertTrue(fs.SWITCH_NOW.search(said))

    def test_f4_without_the_driver_is_told_by_what_its_reset_says(self):
        from types import SimpleNamespace
        from tools.autoflash import output
        from tools.autoflash.routes.espressif import tasmota
        from tests.autoflash.routes.espressif import test_tasmota
        # A Tasmota that does not take the name and template at the reset's save.
        device = SimpleNamespace(wait_reachable=lambda **_: None, started_at=lambda: "t",
                                 uptime_seconds=lambda: 10, wait_for_reboot=lambda **_: 1.0,
                                 command=test_tasmota.ConfigureStepTests.console([]), is_safeboot=lambda: False,
                                 at_next_save=lambda commands, timeout=None: False)
        inputs = {"product_model": "S60TPF", "device_kind": "sonoff-s60"}
        state = SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__)
        ctx = SimpleNamespace(finder=SimpleNamespace(poll=lambda: "192.0.2.51"), device=device, state=state)
        with mock.patch.object(output, "say") as said:
            tasmota.step_configure(ctx)
        self.assertRegex(" ".join(str(c.args[0]) for c in said.call_args_list), fs.NOHOOK_RESET)


class EventFollowingTests(unittest.TestCase):
    """A run of this checkout's tool followed by its events (output.EVENTS), not
    its words; an earlier release's, which writes none, by its words."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.log = Path(directory.name, "runs/1/run.log")
        self.log.parent.mkdir(parents=True)
        self.sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "C3", "fault": "outage",
                                   "arg": 30, "at": 40}, "/dev/null")

    def write(self, *items):
        (self.log.parent / output.EVENTS).write_text(
            "".join(json.dumps({"at": 0, "event": name, **fields}) + "\n" for name, fields in items), encoding="utf-8")

    def logs(self, text):
        return mock.patch.object(fs, "run_logs", return_value=[(1.0, self.log, text)])

    def test_only_the_runs_own_events_count_once_another_has_begun(self):
        self.write(("run", {}), ("began", {"step": "C3"}), ("done", {"step": "C3"}), ("ended", {}),
                   ("run", {}), ("began", {"step": "C3"}))
        with self.logs("=== run started\n=== run started\n"):
            self.assertEqual([item["event"] for item in self.sc.current_events(0, None)], ["run", "began"])

    def test_what_a_run_asks_of_the_person(self):
        self.write(("run", {}), ("join", {"network": "tasmota-ABCDEF-1234"}),
                   ("switch", {"now": True}), ("switch", {"now": True, "key": True}), ("home", {}), ("ended", {}))
        self.assertEqual(fs.run_asks(self.log, "words"),
                         {"from": "events", "joins": ["tasmota-ABCDEF-1234"], "backs": 1, "switch_now": 1,
                          "readout_switch": 1, "ended": True})
        (self.log.parent / output.EVENTS).unlink()
        said = ("[1] In the menu, join:\n[1]     tasmota-ABCDEF-1234      (open - no password)\n"
                "[1] -- Back to your usual Wi-Fi\n[1] === run ended ===\n")
        self.assertEqual(fs.run_asks(self.log, said),
                         {"from": "words", "joins": ["tasmota-ABCDEF-1234"], "backs": 1, "switch_now": 0,
                          "readout_switch": 0, "ended": True})

    def test_advice_to_switch_the_device_off_and_on_by_the_runs_events_or_its_words(self):
        for events, advised in (([("run", {}), ("began", {"step": "D1"}), ("switch", {})], True),
                                ([("run", {}), ("switch", {}), ("began", {"step": "D1"})], False),
                                ([("run", {}), ("began", {"step": "D1"}), ("switch", {"now": True})], False)):
            with self.subTest(events=events):
                self.write(*events)
                with self.logs("switch the device off and on"), \
                        mock.patch.object(self.sc, "last_said", return_value="switch the device off and on"):
                    self.assertEqual(self.sc.advised_to_switch(), advised)
        (self.log.parent / output.EVENTS).unlink()
        with self.logs(""), mock.patch.object(self.sc, "last_said", return_value="... switch it off and on, then"):
            self.assertTrue(self.sc.advised_to_switch())


class ScaledBatchTests(unittest.TestCase):
    def allowed_with(self, text):
        with tempfile.TemporaryDirectory() as out:
            if text is not None:
                (Path(out) / "workers").write_text(text)
            with mock.patch.object(fs, "OUT", Path(out)):
                return fs.allowed(4)

    def test_the_number_in_the_file_while_it_is_there(self):
        self.assertEqual(self.allowed_with("6\n"), 6)
        self.assertEqual(self.allowed_with("0"), 0)

    def test_how_many_it_began_with_otherwise(self):
        self.assertEqual(self.allowed_with(None), 4)
        self.assertEqual(self.allowed_with("lots"), 4)

    def test_a_worker_held_back_stops_once_nothing_is_left(self):
        todo = fs.queue.Queue()
        with mock.patch.object(fs.time, "sleep", side_effect=AssertionError("waited")):
            fs.worker(5, todo, None, room=lambda n: False)


class DoubleTests(unittest.TestCase):
    """A double: a power cut or an outage, then another in the same run as the
    step's data moves again after it (second_cut), as the Beken suite's -
    else in the run after, at the scenario's point (again)."""

    def scenario(self, step="S1", arg="deviceoff-1", route="sonoff>tasmota"):
        sc = fs.Scenario(24, {"id": "x", "route": route, "step": step, "fault": "double", "arg": arg, "at": 40},
                         "/dev/null")
        sc.started = 0
        sc.starts = containers("a")   # its emulator up, no Docker asked
        return sc

    def inject(self, sc, watched, first=True):
        """inject, its watches answering `watched` in turn: the faults
        brought, and each watch's (marks, unless, since, fault)."""
        watches, faults = [], []

        def watch(marks, unless, stop, since, fault=None, **_):
            watches.append((marks, unless, since, fault))
            return {"state": watched.pop(0), "found": ["here"]}
        with mock.patch.object(sc, "watch", side_effect=watch), mock.patch.object(sc, "say"), \
                mock.patch.object(sc, "fault", side_effect=lambda fault, arg, *a, **k: faults.append((fault, arg))), \
                mock.patch.object(sc, "scenario_events", return_value=[
                    {"at": 1.0, "event": "moved", "what": "tasmota", "percent": 40}]):
            brought = sc.inject(time.time(), None, fs.threading.Event(), "double", sc.sc["arg"], first)
        return brought, faults, watches

    def test_the_second_comes_in_the_same_run_as_the_steps_data_moves_again(self):
        sc = self.scenario()
        brought, faults, watches = self.inject(sc, ["reached", "reached"])
        self.assertTrue(brought)
        self.assertEqual(faults, [("deviceoff", 1), ("deviceoff", 1)])
        self.assertTrue(sc.notes[fs.fault_verdicts.SECOND_CUT])
        (first, _, _, _), (again, unless, since, fault) = watches
        self.assertEqual(first, fs.point("S1", 40)[0])
        # The transfer the first landed in, told after it was over, until the step ends.
        self.assertEqual(again[0]["what"], "tasmota")
        self.assertGreaterEqual(again[0]["after"], sc.fired + 2 * output.MOVED_POLL - 0.001)   # rounded
        self.assertEqual(unless, [fs.end_mark("S1"), {"event": "ended"}])
        # The step's end looked for from the first fault on: one told as it
        # lasted ends the step too (the mark itself only after it).
        self.assertEqual(since, sc.fired)
        self.assertEqual(fault, "deviceoff")   # cut at once, in the emulator, as the first

    def test_the_transfer_is_the_one_moving_as_the_first_came_not_as_it_ended(self):
        # Another moving as the first lasted (a reader's own download, say)
        # is not the one it landed in (fault_points.moving_again).
        sc = self.scenario()
        with mock.patch.object(fs.fault_points, "moving_again", wraps=fs.fault_points.moving_again) as chosen:
            self.inject(sc, ["reached", "reached"])
        events, before, back = chosen.call_args.args
        self.assertEqual(before, sc.fired)
        self.assertGreaterEqual(back, before)

    def test_the_events_looked_at_are_every_run_of_the_scenarios(self):
        sc = self.scenario()
        with tempfile.TemporaryDirectory() as tmp:
            logs = []
            for n, what in ((1, "backup"), (2, "tasmota")):
                folder = Path(tmp, str(n))
                folder.mkdir()
                (folder / "events.jsonl").write_text(json.dumps(
                    {"at": float(n), "event": "moved", "what": what, "percent": 40}) + "\n", encoding="utf-8")
                logs.append((float(n), folder / "run.log", ""))
            with mock.patch.object(fs, "run_logs", return_value=logs):
                self.assertEqual([item["what"] for item in sc.scenario_events()], ["backup", "tasmota"])

    def test_data_told_moving_after_the_run_ended_is_not_its_step_going_on(self):
        # Seen in one look: the run's end, then a share told after it (the
        # next run's) - the second would land after its run. The order told
        # decides: a share told before the end is still the step's.
        sc = self.scenario()
        _, _, watches = self.inject(sc, ["reached", "reached"])
        again, unless, _, _ = watches[1]
        moved = {"event": "moved", "what": "tasmota", "percent": 45, "at": again[0]["after"] + 1}
        ended = {"event": "ended", "at": again[0]["after"] + 2}
        for told, state in (([ended, moved], "missed"), ([moved, ended], "reached")):
            watch = fs.fault_points.Watch(again, None, since=0.0, unless=unless, events_of=lambda: told)
            self.assertEqual(watch.poll(), state)

    def test_an_outage_twice_in_the_same_run(self):
        sc = self.scenario(arg="outage-30")
        brought, faults, watches = self.inject(sc, ["reached", "reached"])
        self.assertEqual(faults, [("outage", 30), ("outage", 30)])
        self.assertEqual(watches[1][3], "outage")   # off at once, in the emulator, as the first

    def test_the_step_over_first_leaves_the_second_to_the_run_after(self):
        sc = self.scenario()
        brought, faults, _ = self.inject(sc, ["reached", "missed"])
        self.assertTrue(brought)   # the first came: the scenario's fault fired
        self.assertEqual(faults, [("deviceoff", 1)])
        self.assertNotIn(fs.fault_verdicts.SECOND_CUT, sc.notes)
        # The run after brings it at the scenario's point, and says so.
        brought, faults, watches = self.inject(sc, ["reached"], first=False)
        self.assertEqual((brought, faults), (True, [("deviceoff", 1)]))
        self.assertEqual(watches[0][0], fs.point("S1", 40)[0])
        self.assertTrue(sc.notes[fs.fault_verdicts.SECOND_CUT])

    def test_a_first_that_never_came_brings_no_second(self):
        sc = self.scenario()
        brought, faults, watches = self.inject(sc, ["missed"])
        self.assertEqual((brought, faults, len(watches)), (False, [], 1))
        self.assertNotIn(fs.fault_verdicts.SECOND_CUT, sc.notes)

    def test_at_f4_which_moves_no_data_the_second_comes_as_it_gives_the_template(self):
        sc = self.scenario(step="F4")
        brought, faults, watches = self.inject(sc, ["reached", "reached"])
        self.assertEqual(len(faults), 2)
        (again,) = watches[1][0]
        self.assertEqual({key: value for key, value in again.items() if key != "after"}, fs.AGAIN_AT["F4"])
        self.assertGreaterEqual(again["after"], sc.fired)
        # As the tool sends the template (give_template), not as F4 ends
        # having seen the one Tasmota took at its save: that is told only
        # once it is in place, F4's work over.
        sent = {"at": again["after"] + 1, "event": "phase", "phase": "template", "by": "commands"}
        self.assertTrue(fs.fault_points.matches(again, sent))
        self.assertFalse(fs.fault_points.matches(again, {**sent, "by": "save"}))

    def test_a_second_begun_as_its_run_ended_is_ended_all_the_same(self):
        # The watch began it at the point itself, in the emulator: kept on for
        # its length and undone, and held to its step by when it took hold.
        for arg in ("outage-30", "deviceoff-1"):
            sc, stop, brought = self.scenario(arg=arg), fs.threading.Event(), []

            def watch(marks, unless, stop_, since, fault=None, **_):
                if brought:
                    stop.set()   # the run over as the second's point came
                return {"state": "reached", "found": ["here"], "acted_at": time.time()}
            with self.subTest(arg=arg), mock.patch.object(sc, "watch", side_effect=watch), \
                    mock.patch.object(sc, "say"), \
                    mock.patch.object(sc, "fault", side_effect=lambda *given: brought.append(given[:2])), \
                    mock.patch.object(sc, "scenario_events", return_value=[]):
                sc.inject(time.time(), None, stop, "double", arg)
                self.assertEqual(len(brought), 2)
                self.assertTrue(sc.notes[fs.fault_verdicts.SECOND_CUT])
                sc.note_landed()
                self.assertEqual(len(sc.notes["took_hold"]), 2)

    def test_a_run_that_ends_while_the_run_afters_second_lasts_brings_no_third(self):
        # The run after's second, a 30 s outage: the run ends inside it, the
        # next starts at once, and must not bring the second again.
        sc = self.scenario(arg="outage-30")
        sc.target = "tasmota"
        begun, release = fs.threading.Event(), fs.threading.Event()
        faults, threads = [], []

        def fault(fault, arg, *a, **k):
            faults.append((fault, arg))
            begun.set()
            release.wait(10)

        def run_tool(*a, **k):
            begun.wait(10)   # the run ends as the outage lasts
            return 0

        class Thread(threading.Thread):
            def __init__(self, *a, **k):
                super().__init__(*a, **k)
                threads.append(self)
        screens = iter(["Stopped at stage", "Stopped at stage", "Converted"])
        try:
            with mock.patch.object(fs.threading, "Thread", Thread), \
                    mock.patch.object(sc, "watch", return_value={"state": "reached", "found": ["here"]}), \
                    mock.patch.object(sc, "fault", side_effect=fault), mock.patch.object(sc, "say"), \
                    mock.patch.object(sc, "run_tool", side_effect=run_tool), \
                    mock.patch.object(sc, "screen_result", side_effect=lambda: next(screens)), \
                    mock.patch.object(sc, "advised_to_switch", return_value=False), \
                    mock.patch.object(sc, "headers_now", return_value=0), \
                    mock.patch.object(sc, "last_said", return_value=""), mock.patch.object(sc, "finish"), \
                    mock.patch.object(fs.Path, "read_text", return_value=""):
                sc.again([(1, "Stopped at stage")], "tasmota", [])
        finally:
            release.set()
            for thread in threads:
                thread.join(10)
        self.assertEqual(len(threads), 1)
        self.assertEqual(faults, [("outage", 30)])
        self.assertTrue(sc.notes[fs.fault_verdicts.SECOND_CUT])

    def test_each_double_has_a_way_to_its_second_in_the_same_run(self):
        # By data moving again, or a mark where its step moves none.
        steps = {sc["step"] for sc in fs.scenarios() if sc["fault"] == "double"}
        self.assertEqual(steps, {"R1", "X3", "S1", "F4", "F2", "L2", "read", "U5"})
        for step in steps:
            self.assertTrue("moved" in fs.point(step, 40)[0][-1] or step in fs.AGAIN_AT, step)

    def test_no_outage_twice_at_f4_whose_save_comes_in_the_first(self):
        # Seen: 6 of 6 NOT-FIRED, the hook kept through the outage and the
        # template taken at the save, F4 done 2 s after it was over. A power
        # cut loses the hook, so the tool sends the template: tried still.
        ids = {sc["id"] for sc in fs.scenarios()}
        for route in ("sonoff>tasmota", "esphome>tasmota"):
            self.assertNotIn(fs.sid(route, "F4", "double", "outage-30"), ids)
            self.assertIn(fs.sid(route, "F4", "double", "deviceoff-1"), ids)
            self.assertIn(fs.sid(route, "S1", "double", "outage-30"), ids)
        doubles = {arg for _, arg in fs.DOUBLE_FAULTS}
        for step, arg in fs.DOUBLE_NOT_AT:
            self.assertIn(arg, doubles)
            self.assertIn(step, fs.CRITICAL)

    def test_the_run_after_brings_the_second_only_where_it_was_not_brought(self):
        for brought, runs_injecting in ((False, 1), (True, 0)):
            sc = self.scenario()
            sc.target = "tasmota"
            if brought:
                sc.notes[fs.fault_verdicts.SECOND_CUT] = True
            with self.subTest(brought=brought), mock.patch.object(fs.threading, "Thread") as thread, \
                    mock.patch.object(sc, "run_tool", return_value=0), mock.patch.object(sc, "finish"), \
                    mock.patch.object(sc, "screen_result", return_value="Converted"), \
                    mock.patch.object(sc, "advised_to_switch", return_value=False), \
                    mock.patch.object(sc, "headers_now", return_value=0), \
                    mock.patch.object(sc, "last_said", return_value=""), \
                    mock.patch.object(fs.Path, "read_text", return_value=""):
                sc.again([(1, "Stopped at stage")], "tasmota", [])
            self.assertEqual(thread.call_count, runs_injecting)
            if runs_injecting:
                self.assertEqual(thread.call_args.kwargs["args"][-3:], ("double", "deviceoff-1", False))

    def test_a_double_handed_on_by_name_brings_its_faults(self):
        # The way back from the installer (installer>sonoff) hands the
        # scenario's fault on as it is: "double" was taken for the fault
        # itself, which brought nothing at all.
        sc = self.scenario(step="R1", route="installer>sonoff")
        brought, faults, _ = self.inject(sc, ["reached", "reached"])
        self.assertEqual(faults, [("deviceoff", 1), ("deviceoff", 1)])


class Clock:
    """Time as it passes only where it is waited for."""

    def __init__(self, now=2000.0):
        self.now = now

    def sleep(self, seconds):
        self.now += seconds

    def stop(self, ended=False):
        """A run's `stop`, waiting by this clock."""
        return mock.Mock(is_set=lambda: ended, wait=self.sleep)


class HeldToItsStepTests(unittest.TestCase):
    """Every fault is held to its step by when it took hold (hold,
    note_landed): one that did only once its step was over is MISTIMED, never
    a pass of the step it names."""

    # What a computer in which every command does as asked says.
    SAYS = {"pgrep": "42\n", "sh": "2000.0\n"}

    def told(self, step, at, ends):
        """A run's events, its point (fs.point) come and its step over at `ends`."""
        def first(mark):
            return first(mark["any"][0]) if "any" in mark else {k: v for k, v in mark.items() if k != "after"}
        marks, _ = fs.point(step, at)
        end = first(fs.end_mark(step))
        return [*({"at": 1990.0, **first(mark)} for mark in marks if "event" in mark or "any" in mark),
                {"at": 1995.0, "event": "moved", "what": "x", "percent": 40},
                {"at": ends, **(end if step != fs.END_CHECK_STEP else {"event": "ended"})}]

    def brought(self, sc, events, since=1000.0, ended=False):
        """`sc`'s fault brought at its point, every command doing as asked,
        and held to its step by `events`: its notes."""
        clock = Clock()
        scenario = fs.Scenario(24, sc, "/dev/null")
        scenario.target, scenario.started = "tasmota", 0
        first = ("deviceoff", 1) if (sc["fault"], sc["arg"]) == ("nohook", "cut") else (sc["fault"], sc["arg"])

        def watch(marks, unless, stop, since, fault=None, **_):
            return {"state": "reached", "found": ["here"],
                    "acted_at": clock.now if fault in fs.fault_points.FIRST_MOMENT else None}
        refused = mock.Mock(returncode=0, stdout="another run is converting this device", stderr="")
        with mock.patch.object(scenario, "watch", side_effect=watch), \
                mock.patch.object(scenario, "when_marked", return_value=True), \
                mock.patch.object(scenario, "address", return_value="192.0.2.50"), \
                mock.patch.object(scenario, "current_run", return_value=f"You pressed Ctrl-C {fs.fault_verdicts.NO_ROOM}"), \
                mock.patch.object(scenario, "online"), mock.patch.object(fs, "sh", return_value=refused), \
                mock.patch.object(scenario, "scenario_events", side_effect=lambda: [
                    *events, {"at": clock.now, "event": "switch", "now": True}]), \
                mock.patch.object(scenario, "ex", side_effect=lambda *args, **_: mock.Mock(
                    returncode=0, stdout=self.SAYS.get(args[0], ""), stderr="")), \
                mock.patch.object(fs.time, "time", side_effect=lambda: clock.now), \
                mock.patch.object(fs.time, "monotonic", side_effect=lambda: clock.now), \
                mock.patch.object(fs.time, "sleep", side_effect=clock.sleep):
            scenario.inject(since, None, clock.stop(ended), *first)
            scenario.note_landed()
        return scenario.notes

    def test_every_fault_listed_is_held_to_its_step_or_named_as_not_and_why(self):
        # A fault added with neither fails here, named.
        kinds_listed = {(sc["fault"], sc["arg"]): sc for sc in fs.scenarios()}
        self.assertLessEqual(set(fs.NOT_HELD) - {fault for fault, _ in kinds_listed}, {"none"})
        for (fault, arg), sc in kinds_listed.items():
            if fault in fs.NOT_HELD and (fault, arg) != ("nohook", "cut"):
                continue
            step, at = sc["step"], sc["at"]
            for ends, late in ((9000.0, False), (1999.0, True)):
                notes = self.brought(sc, self.told(step, at, ends))
                with self.subTest(fault=fault, arg=arg, step=step, at=at, late=late):
                    self.assertNotIn("not_applied", notes)
                    self.assertGreaterEqual(notes["took_hold"][0], 2000.0)
                    self.assertEqual("mistimed" in notes, late)

    def test_each_of_two_faults_is_held(self):
        double = {"id": "x", "route": "sonoff>tasmota", "step": "S1", "fault": "double", "arg": "deviceoff-1", "at": 40}
        blips = dict(double, fault="blips", arg=3, at=10)
        for sc in (double, blips):
            # The step over between the two: the second tried the next.
            notes = self.brought(sc, self.told("S1", sc["at"], 2000.5))
            with self.subTest(sc["fault"]):
                self.assertEqual(len(notes["took_hold"]), 2)
                self.assertIn("mistimed", notes)

    def test_a_step_done_in_an_earlier_run_is_not_this_ones_end(self):
        # A device saved on Tasmota keeps the run that made it, its D5 done:
        # every fault of a move's D5 would be late.
        sc = {"id": "x", "route": "tasmota>esphome", "step": "D5", "fault": "outage", "arg": 5, "at": "start"}
        earlier = [{"at": 500.0, "event": "began", "step": "D5"}, {"at": 505.0, "event": "done", "step": "D5"}]
        self.assertNotIn("mistimed", self.brought(sc, earlier + self.told("D5", "start", 9000.0)))
        # Nor one told before the point, in the run itself.
        gone_back = [{"at": 1500.0, "event": "done", "step": "D5"}]
        self.assertNotIn("mistimed", self.brought(sc, gone_back + self.told("D5", "start", 9000.0)))

    def test_a_fault_that_never_says_it_took_hold_was_not_applied(self):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1", "fault": "outage", "arg": 5,
                              "at": 40}, "/dev/null")
        sc.hold("outage", "S1", 40, 0.0)
        with mock.patch.object(sc, "scenario_events", return_value=[]):
            sc.note_landed()
        self.assertTrue(never_happened(sc.sc, sc.notes))
        self.assertNotIn("took_hold", sc.notes)

    def test_a_fault_in_a_write_of_the_helpers_is_held_to_that_write(self):
        writing, following = {"event": "phase", "phase": "tasmota-safeboot"}, {"event": "phase", "phase": "tasmota-settings"}
        events = [{"at": 1.0, "event": "began", "step": "S1"}, {"at": 2.0, "event": "phase", "phase": "tasmota-identity"},
                  {"at": 3.0, **writing}, {"at": 4.0, **following}, {"at": 5.0, "event": "phase", "phase": "tasmota-table"},
                  {"at": 6.0, "event": "done", "step": "S1"}]
        for at, took, late in (("before", 3.5, False), ("before", 4.5, True), ("during", 3.5, False),
                               ("during", 4.5, True), ("after", 4.5, False), ("after", 6.5, True)):
            with self.subTest(at=at, took=took):
                self.assertEqual(fs.fault_points.over_by(*fs.held_to(events, "S1sb", at), took), late)
        # After the last write its point is the step's end itself: held to its run.
        for ended, late in ((9.0, False), (6.4, True)):
            told = [*events[:3], *events[5:], {"at": ended, "event": "ended"}]
            self.assertEqual(fs.fault_points.over_by(*fs.held_to(told, "S1sb", "after"), 6.5), late)

    def test_a_kill_once_its_write_was_done_is_too_late_though_its_step_goes_on(self):
        # Seen with the device not held between looks: killed 20 ms on, the identity written, and a PASS.
        before, writing = b"I (1) autoflash_bridge: wrote 0x186000+0x1000: 1 of 1 sectors\n", \
            b"I (2) autoflash_bridge: writing 0x3ff000+0x1000\n"
        wrote = b"I (3) autoflash_bridge: wrote 0x3ff000+0x1000: 1 of 1 sectors\n"
        for said, late in ((writing, False), (writing + wrote, True)):
            sc = fs.Scenario(24, {"id": "x", "route": "sonoff>esphome", "step": "I1id", "fault": "crash", "arg": 1,
                                  "at": "during"}, "/dev/null")
            with self.subTest(late=late), tempfile.TemporaryDirectory() as tmp:
                sc.state = Path(tmp)
                (sc.state / "logs").mkdir()
                (sc.state / "logs/uart.log").write_bytes(before + writing + wrote)   # it goes on once let go
                found = {"state": "reached", "found": [], "acted_at": 1.0, "serial_at_first": len(before),
                         "serial_at": len(before + said)}
                with mock.patch.object(sc, "watch", return_value=found), mock.patch.object(sc, "bring"), \
                        mock.patch.object(sc, "say"):
                    sc.inject(0.0, None, fs.threading.Event(), "crash", 1)
            self.assertEqual("mistimed" in sc.notes, late)

    def test_a_second_run_never_refused_is_the_tools_failure_not_a_fault_too_late(self):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1", "fault": "second", "arg": "run",
                              "at": 40}, "/dev/null")
        sc.target, clock = "tasmota", Clock()
        for said, took in (("another run is converting this device", 2150.0), ("Converted", 2000.0)):
            clock.now, held = 2000.0, fs.fault_points.Landing()

            def sh(*args, said=said, **_):
                clock.sleep(150)
                return mock.Mock(returncode=0, stdout=said, stderr="")
            with mock.patch.object(fs, "sh", side_effect=sh), \
                    mock.patch.object(fs.time, "time", side_effect=lambda: clock.now):
                sc.fault("second", "run", 0, None, held=held)
            with self.subTest(said=said):
                self.assertEqual(held.at, took)


class FirstMomentTests(unittest.TestCase):
    """A fault's first moment comes inside the emulator, by the watch that
    follows its point (fault_points.FIRST_MOMENT), and is undone where
    nothing says it came."""

    # What each leaves on, by the commands that end it.
    ENDED = {"deviceoff": [(fs.DEVICE_CMD, "on")], "outage": [(fs.DEVICE_CMD, "router", "on")],
             "pcoff": [("iptables", "-D", *(word.replace("{device}", "192.0.2.50") for word in rule))
                       for rule in fs.OFFLINE],
             "weak": [("tc", "filter", "del", "dev", "tap0", "ingress", "pref", "6"),
                      ("tc", "qdisc", "del", "dev", "tap0", "root")],
             "sleep": [("pkill", "-CONT", "-f", pattern) for pattern in fs.SIGNALLED["sleep"]]}
    ENDED["sleep"] = ENDED["sleep"] + ENDED["pcoff"]
    ENDED.update(fallback=ENDED["outage"], ownnet=ENDED["outage"], blips=ENDED["outage"], lossy=ENDED["weak"])

    def scenario(self, fault, arg):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1", "fault": fault, "arg": arg,
                              "at": 40}, "/dev/null")
        sc.target = "tasmota"
        return sc

    def listed(self):
        """Every (fault, argument) of the lists whose first moment is one of these."""
        return sorted({fs.fault_verdicts.doubled(sc["arg"]) if sc["fault"] == "double" else (sc["fault"], sc["arg"])
                       for sc in fs.scenarios()
                       if sc["fault"] in fs.fault_points.FIRST_MOMENT or sc["fault"] == "double"}, key=str)

    def test_the_watch_is_given_each_and_the_suite_sends_none_of_its_own(self):
        wanted = {"power-off": {"action": ["power-off"]}, "router-off": {"action": ["router-off"]},
                  "weak": {"action": ["commands"]}, "computer-off": {"action": ["commands"]}}
        for fault, arg in self.listed():
            sc, specs, clock = self.scenario(fault, arg), [], Clock()

            def popen(args, specs=specs, **_):
                specs.append(json.loads(args[-1]))
                return mock.Mock(poll=lambda: 0, communicate=lambda timeout=None: (
                    json.dumps({"state": "reached", "found": [], "armed": "ok", "acted_at": 2000.0}), ""))
            with mock.patch.object(fs.subprocess, "Popen", side_effect=popen), \
                    mock.patch.object(sc, "ex", return_value=mock.Mock(returncode=1, stdout="")) as ex, \
                    mock.patch.object(sc, "address", return_value="192.0.2.50"), \
                    mock.patch.object(sc, "when_marked", return_value=True), \
                    mock.patch.object(sc, "scenario_events", return_value=[]), \
                    mock.patch.object(sc, "current_run", return_value="You pressed Ctrl-C"), \
                    mock.patch.object(fs.time, "time", side_effect=lambda: clock.now), \
                    mock.patch.object(fs.time, "sleep", side_effect=clock.sleep):
                sc.inject(0.0, None, clock.stop(), fault, arg)
            with self.subTest(fault=fault, arg=arg):
                moments = fs.fault_points.FIRST_MOMENT[fault]
                self.assertEqual(specs[0]["action"], [name for moment in moments
                                                      for name in wanted.get(moment, {"action": [moment]})["action"]])
                self.assertTrue(all(name in fs.fault_points.ACTIONS for name in specs[0]["action"]))
                if "signal" in moments:
                    self.assertEqual(specs[0]["signal"], fs.fault_points.SIGNALS[fault])
                    self.assertIn(fs.TOOL, specs[0]["patterns"])
                self.assertEqual(bool(specs[0]["commands"]), "commands" in specs[0]["action"])
                begun = [call.args for call in ex.call_args_list if call.args[1:] in (("off",), ("router", "off"))
                         or call.args[:2] in (("iptables", "-I"), ("pkill", "-STOP"), ("pkill", "-KILL"))
                         or call.args[:3] in (("tc", "qdisc", "add"), ("tc", "filter", "add"))]
                self.assertEqual(begun, [])
                # And ended, once it has lasted.
                self.assertLessEqual(set(self.ENDED.get(fault, ())), {call.args for call in ex.call_args_list})
                if isinstance(arg, int) and fault not in ("crash", "blips", "fallback") and arg != fs.UNSEEN_OFF:
                    self.assertEqual(clock.now, 2000.0 + arg)   # from when it took hold, not from its answer

    def test_the_computers_network_goes_as_it_did_from_outside(self):
        spec = self.scenario("sleep", 120).first_moment("sleep")
        self.assertEqual((spec["action"], spec["signal"]), (["commands", "signal"], "STOP"))   # asleep once off
        self.assertEqual([" ".join(command) for command in spec["commands"]], [
            "iptables -I INPUT 1 -s {device} -j DROP", "iptables -I OUTPUT 1 -d {device} -j DROP",
            "iptables -I OUTPUT 1 -o eth0 -j DROP",
            "iptables -I INPUT 1 -s {device} -p udp -m multiport --dports 53,67 -j ACCEPT",
            "iptables -I OUTPUT 1 -d {device} -p udp -m multiport --sports 53,67 -j ACCEPT"])
        self.assertEqual([" ".join(command) for command in self.scenario("weak", 60).first_moment("weak")["commands"]], [
            "tc qdisc add dev tap0 root netem delay 150ms 100ms loss 10%",
            "tc filter add dev tap0 ingress pref 6 protocol ip u32 match u32 0 0 action gact ok random netrand drop 10"])

    def test_a_lost_answer_or_an_error_undoes_what_it_may_have_begun(self):
        def lost(timeout=None):
            if timeout:
                raise fs.subprocess.TimeoutExpired("docker", timeout)
            return "", ""
        failed = json.dumps({"state": "reached", "found": [], "armed": "error: no", "acted_at": None})
        for why, answer in (("lost", lost), ("nothing", lambda timeout=None: ("", "Killed")),
                            ("error", lambda timeout=None: (failed, ""))):
            for fault, ended in {**self.ENDED, "cancel": [], "crash": []}.items():
                sc = self.scenario(fault, 5)
                with self.subTest(why=why, fault=fault), mock.patch.object(fs.subprocess, "Popen", return_value=mock.Mock(
                        poll=lambda: 0, communicate=answer)), mock.patch.object(sc, "say"), \
                        mock.patch.object(sc, "ex", return_value=mock.Mock(returncode=1, stderr="")) as ex, \
                        mock.patch.object(sc, "address", return_value="192.0.2.50"), \
                        mock.patch.object(sc, "fault") as brought:
                    self.assertFalse(sc.inject(0.0, None, fs.threading.Event(), fault, 5))
                    self.assertLessEqual(set(ended), {call.args for call in ex.call_args_list})
                    self.assertEqual(len(sc.notes["not_applied"]), 1)
                    brought.assert_not_called()
                    # A watch that may still go is left its stop file, and ends by it.
                    kept = not [call for call in ex.call_args_list if call.args[0] == "rm"]
                    self.assertEqual(kept, why != "error")

    def test_a_watch_whose_answer_was_lost_is_ended_before_what_it_did_is_undone(self):
        # One still going added its rules, one after another, as they were taken away.
        # Docker's own refusals, some of them 1 as pgrep's none is, were taken for its being gone.
        for looks, killed in (([0, 0, 1], False), ([fs.subprocess.TimeoutExpired("docker", 60), 0, 1], False),
                              ([126, "Cannot connect to the Docker daemon", 1], False), (None, True)):
            sc, clock, asked, going = self.scenario("pcoff", 30), Clock(), [], iter(looks or ())

            def ex(*args, asked=asked, going=going, killed=killed, **_):
                asked.append(" ".join(args[:2]) if args[0] == "pkill" else args[0])
                if args[0] == "pgrep" and not killed:
                    look = next(going)
                    if isinstance(look, Exception):
                        raise look
                    return mock.Mock(returncode=1 if isinstance(look, str) else look,
                                     stderr=look if isinstance(look, str) else "")
                return mock.Mock(returncode=0 if args[0] == "pgrep" else 1, stderr="")
            with self.subTest(killed=killed, looks=looks), mock.patch.object(sc, "say"), \
                    mock.patch.object(fs.subprocess, "Popen", return_value=mock.Mock(
                        poll=lambda: 0, communicate=lambda timeout=None: ("", "Killed"))), \
                    mock.patch.object(sc, "ex", side_effect=ex), \
                    mock.patch.object(sc, "address", return_value="192.0.2.50"), \
                    mock.patch.object(fs.time, "time", side_effect=lambda clock=clock: clock.now), \
                    mock.patch.object(fs.time, "sleep", side_effect=clock.sleep):
                self.assertFalse(sc.inject(0.0, None, clock.stop(), "pcoff", 30))
                undoing = asked.index("iptables")
                self.assertEqual(set(asked[undoing:]), {"iptables"})
                self.assertEqual(asked[:undoing].count("touch"), asked[:undoing].count("pgrep"))
                self.assertEqual("pkill -KILL" in asked[:undoing], killed)
                # Killed as it held the device between looks, it left it held.
                self.assertEqual(asked[undoing - 1], "pkill -CONT")
                if not killed:
                    self.assertEqual(asked[:undoing].count("pgrep"), 3)

    def test_each_rule_goes_whatever_became_of_the_others(self):
        # Docker not saying where the device is kept every rule, the one that names no address too.
        silent = fs.emulator_harness.DockerSilent("no answer")
        hung = fs.subprocess.TimeoutExpired("docker", 60)
        for address, first, raised in ({"side_effect": silent}, mock.Mock(returncode=1), silent), \
                ({"return_value": fs.DEVICE_IP}, hung, hung):
            sc, tried = self.scenario("pcoff", 30), []

            def ex(*args, tried=tried, first=first, **_):
                tried.append(args)
                if len(tried) == 1 and isinstance(first, Exception):
                    raise first
                return mock.Mock(returncode=1)
            with self.subTest(raised=raised), mock.patch.object(sc, "address", **address), \
                    mock.patch.object(sc, "ex", side_effect=ex), self.assertRaises(type(raised)):
                sc.online()   # raised once all are tried, so that the fault is noted
            self.assertEqual(tried, [("iptables", "-D", *(word.replace("{device}", fs.DEVICE_IP) for word in rule))
                                     for rule in fs.OFFLINE])
        sc = self.scenario("weak", 60)
        with mock.patch.object(sc, "ex", side_effect=hung) as asked, self.assertRaises(type(hung)):
            sc.weak_over()
        self.assertEqual(asked.call_count, 2)

    def test_an_undoing_that_fails_does_not_keep_the_others_from_it(self):
        sc = self.scenario("sleep", 120)
        with mock.patch.object(sc, "signal", side_effect=fs.emulator_harness.DockerSilent("no answer")), \
                mock.patch.object(sc, "online") as online, mock.patch.object(sc, "say"):
            sc.undo("sleep")
            online.assert_called_once()
            # Nor once the scenario is over, whose emulator's name the next one has.
            sc.attending.set()
            sc.undo("sleep")
            online.assert_called_once()

    def test_a_fault_that_ends_on_an_error_is_undone_and_not_applied(self):
        # The injector's thread died of it, unseen: the router left off, and the fault taken for brought.
        sc = self.scenario("outage", 30)
        with mock.patch.object(sc, "watch", return_value={"state": "reached", "found": [], "acted_at": 5.0}), \
                mock.patch.object(sc, "say"), mock.patch.object(sc, "undo") as undo, \
                mock.patch.object(sc, "fault", side_effect=fs.subprocess.TimeoutExpired("docker", 60)):
            self.assertTrue(sc.inject(0.0, None, fs.threading.Event(), "outage", 30))
        undo.assert_called_once_with("outage")
        self.assertTrue(never_happened(sc.sc, sc.notes))

    def test_a_second_blip_whose_watch_failed_is_not_taken_for_a_step_that_ended_first(self):
        # As it was noted, the run that followed was blamed on the first blip (FAIL-RETRIED).
        for state, noted in (("missed", [fs.NO_SECOND_BLIP]), ("stopped", [fs.NO_SECOND_BLIP]), ("failed", None)):
            sc = self.scenario("blips", 3)
            with self.subTest(state=state), mock.patch.object(sc, "watch", return_value={"state": state}), \
                    mock.patch.object(sc, "ex", return_value=mock.Mock(returncode=0)), \
                    mock.patch.object(fs.time, "sleep"):
                sc.fault("blips", 3, 0.0, None)
                self.assertEqual(sc.notes.get("not_applied"), noted)

    def test_a_watch_ends_with_its_scenario_though_its_run_never_said_it_ended(self):
        sc = self.scenario("outage", 30)
        sc.attending.set()
        going = iter([None, None])
        with mock.patch.object(fs.subprocess, "Popen", return_value=mock.Mock(
                poll=lambda: next(going), communicate=lambda timeout=None: ('{"state": "stopped", "found": []}', ""))), \
                mock.patch.object(sc, "ex") as ex:
            stop = mock.Mock(wait=lambda seconds: False)
            self.assertEqual(sc.watch([{"event": "began", "step": "S1"}], [], stop, 0.0, "outage")["state"], "stopped")
        self.assertEqual(ex.call_args_list[0].args[0], "touch")


class FaultNeverCameTests(unittest.TestCase):
    """A run that stopped before its fault's point is run again, as a person
    would, no other fault brought, and only then judged."""

    def went(self, results, route="sonoff>tasmota", step="S1", fault="double", arg="deviceoff-1", notes=None,
             never_started=(), then=None):
        """go_watched, its fault never brought, its runs coming to `results`
        in turn (those `never_started` with no tool run): what finish was
        given, and each run's arguments."""
        sc = fs.Scenario(24, {"id": "x", "route": route, "step": step, "fault": fault, "arg": arg, "at": 40,
                              **({"then": then} if then else {})}, "/dev/null")
        sc.starts, said, runs = containers("a"), iter(results), []

        def inject(*_):
            sc.notes.update(notes or {})

        def run_tool(target, extra=(), **given):
            runs.append((target, list(extra), given.get("firmware", True)))
            sc.never_started = len(runs) in never_started
            return 0
        with mock.patch.object(sc, "inject", side_effect=inject), \
                mock.patch.object(fs.threading, "Thread", wraps=threading.Thread) as injectors, \
                mock.patch.object(sc, "run_tool", side_effect=run_tool), \
                mock.patch.object(sc, "screen_result", side_effect=lambda: next(said)), \
                mock.patch.object(sc, "advised_to_switch", return_value=False), \
                mock.patch.object(sc, "headers_now", return_value=0), \
                mock.patch.object(sc, "last_said", return_value=""), \
                mock.patch.object(fs.Path, "read_text", return_value=""), \
                mock.patch.object(sc, "finish") as finish:
            sc.go_watched()
        self.assertEqual(injectors.call_count, 1)   # no other fault brought
        return finish.call_args, runs

    def test_the_tool_is_run_again_and_the_verdict_said_after(self):
        # Seen: Tasmota closed one connection unanswered, the run stopped
        # before R2, and the scenario was a failure after that one run.
        reached = {"not_reached": "S1 at 40"}
        for results, notes, runs, untried in (
                (["Stopped", "Converted"], reached, 2, "NOT-REACHED"), (["Converted"], reached, 1, "NOT-REACHED"),
                (["Stopped"] * 4, reached, 4, "NOT-REACHED"), (["Stopped", "Converted"], {}, 2, "NOT-FIRED")):
            given, made = self.went(results, notes=notes)
            with self.subTest(results=results, untried=untried):
                self.assertEqual((len(made), len(given.args[0])), (runs, runs))
                self.assertEqual((given.args[1], given.kwargs["ran"]), (untried, True))
        # Its usual firmware, though its fault would have had it switched, or carried on elsewhere with none.
        for fault, arg, then in (("cancel", "switch", None), ("cancel", "new", None), ("crash", 1, fs.ELSEWHERE)):
            _, made = self.went(["Stopped", "Converted"], fault=fault, arg=arg, then=then)
            self.assertEqual(made, [("tasmota", [], True)] * 2)

    def test_no_run_follows_one_whose_tool_never_started(self):
        _, made = self.went(["no report"], never_started=(1,))
        self.assertEqual(len(made), 1)

    def test_a_run_whose_tool_never_started_is_known_by_the_scripts_own_words(self):
        script = (fs.REPO / "tools/espressif/emulator/unattended-test.sh").read_text(encoding="utf-8")
        said = re.findall(r'echo "(.*?)" >&2; exit 1; }\n    sleep 2\ndone', script)
        self.assertEqual(len(said), 1)   # where it gives up on an emulator up and not ready
        self.assertTrue(said[0].startswith(fs.NOT_READY))
        with tempfile.TemporaryDirectory() as tmp:
            for words, never in ((said[0], True), ("The emulated device is up", False)):
                sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1", "fault": "crash", "arg": 1,
                                      "at": 40}, str(Path(tmp, f"{never}.log")))
                Path(sc.log).write_text(f"an earlier line: {said[0]}\n", encoding="utf-8")   # not this run's

                def run_group(args, limit, stdout=None, words=words, **_):
                    stdout.write(words + "\n")
                    stdout.flush()
                    return 1
                sc.starts = containers("a")
                with mock.patch.object(sc.crew, "register"), mock.patch.object(sc.crew, "run_group", side_effect=run_group), \
                        mock.patch.object(sc.starts, "before_run"), mock.patch.object(sc.starts, "seen"), \
                        mock.patch.object(fs, "MAC", MAC):
                    self.assertEqual(sc.run_tool("tasmota"), 1)
                self.assertEqual(sc.never_started, never)


class ScenarioTests(unittest.TestCase):
    def test_every_scenario_has_its_own_id(self):
        ids = [sc["id"] for sc in fs.scenarios()]
        self.assertEqual(len(ids), len(set(ids)))

    def test_the_tasmota_update_has_its_own_faults(self):
        ids = {sc["id"] for sc in fs.scenarios()}
        for wanted in ("update>tasmota:U5:deviceoff-1", "update>tasmota:U5@90:deviceoff-1", "update>tasmota:U5:double-deviceoff-1",
                       "update>tasmota:U5:cancel-switch", "update>tasmota:U6:outage-30", "update>tasmota:U6:crash-1"):
            self.assertIn(wanted, ids)

    def test_the_esphome_update_has_its_own_faults(self):
        ids = {sc["id"] for sc in fs.scenarios()}
        for wanted in ("update>esphome:U1:deviceoff-1", "update>esphome:U1:outage-30", "update>esphome:U2:crash-1"):
            self.assertIn(wanted, ids)

    def test_a_fault_this_computers_network_kept_from_happening_is_its_own_verdict(self):
        # Seen: outage-60 counted as NOT-FIRED twice, this computer's lookup of
        # eWeLink having failed before the fault, nothing of the device's.
        offline = ("no report (stopped at stage 2, Discovering the device: eWeLink is unreachable (eWeLink "
                   "connection failed: [Errno -2] Name or service not known): listing every device that answers.)")
        self.assertEqual(fs.no_internet("NOT-FIRED", ["no report", offline]), "NO-INTERNET")
        # As the tool says it now (errors.plainly).
        said_now = ("no report (stopped at stage 2, Discovering the device: This computer could not reach eWeLink. "
                    "Check its internet connection.)")
        self.assertEqual(fs.no_internet("NOT-FIRED", [said_now]), "NO-INTERNET")
        self.assertEqual(fs.no_internet("FAIL", [offline]), "FAIL")              # pcoff: cut off on purpose
        self.assertEqual(fs.no_internet("NOT-FIRED", ["no report (stopped at stage 3, Discovering the device: "
                                                      "eWeLink shows it offline)"]), "NOT-FIRED")

    def test_the_tuner_does_not_blame_the_cloud_for_this_computers_network(self):
        tuner = fs.Tuner()
        tuner.phase, tuner.changed = "pause-up", 0
        row = {"id": "x", "route": "sonoff>tasmota", "step": "C2", "fault": "outage", "verdict": "NO-INTERNET"}
        with mock.patch.object(fs, "STUB_CLOUD", False):
            tuner.finished(row, "/nonexistent", 1)
        self.assertEqual(list(tuner.recent), [])

    def test_a_runs_result_is_read_as_both_suites_read_it(self):
        with tempfile.TemporaryDirectory() as directory:
            log = Path(directory) / "log"
            log.write_text("--- run\nResult: Converted\n", encoding="utf-8")
            with mock.patch.object(fs.fault_verdicts, "run_result", return_value="said") as read:
                self.assertEqual(fs.Scenario.screen_result(mock.Mock(log=log, sc={"route": "sonoff>tasmota"})), "said")
        read.assert_called_once_with("--- run\nResult: Converted\n")

    def test_a_run_over_before_its_fault_waits_for_all_of_it(self):
        self.assertGreater(fs.fault_wait(180), 180)
        self.assertEqual(fs.fault_wait("once"), 120)

    def test_an_updates_start_is_made_with_the_earlier_release_it_names_not_this_checkouts_pins(self):
        # Its copy of the converted device's firmware.json claimed the current pins.
        recipes = fs.start_recipes()
        self.assertEqual(recipes["suite-esphome-earlier"], {"release": fs.EARLIER_RELEASE})
        self.assertEqual(recipes["suite-tasmota-earlier"], {"earlier": fs.earlier_tasmota_pins(fs.DEVICE)[0]["tag"]})
        self.assertNotIn(recipes["suite-tasmota-earlier"], (fs.installs("tasmota"), fs.installs("esphome")))

    def test_an_update_start_made_for_another_earlier_release_or_with_the_current_pins_is_stale(self):
        with tempfile.TemporaryDirectory() as emu, mock.patch.object(fs, "EMU", Path(emu)):
            starts = set()
            for start, made in (("suite-esphome-earlier", {"release": "v0.0.1"}),
                                ("suite-tasmota-earlier", fs.installs("tasmota")),
                                ("suite-tasmota", fs.installs("tasmota"))):
                folder = Path(emu) / "saved" / fs.saved(start)
                folder.mkdir(parents=True)
                fs.saved_starts.write_recipe(folder, made)
                starts.add(start)
            self.assertEqual(sorted(fs.start_problems(starts)), ["suite-esphome-earlier", "suite-tasmota-earlier"])

    def test_a_silent_start_looked_at_as_the_next_begins_is_still_a_brick(self):
        # ESPHome's bootloader on an S60 with no table prints nothing: looked
        # at as the emulator began the next start, it was taken for one that ran.
        start = ("ESP-ROM:esp32c3-api1-20210207\nrst:0x1 (POWERON),boot:0x8 (SPI_FAST_FLASH_BOOT)\n"
                 "load:0x3fcd5820,len:0x1568\nentry 0x403cbf1a\n")
        self.assertTrue(fs.bootloader_never_ran(start + "===== device restarted itself 2026-11-25 01:18:31 =====\n"
                                                "===== device powered on 2026-11-25 01:18:31 =====\n"
                                                "Adding SPI flash device\n"))
        self.assertFalse(fs.bootloader_never_ran(start + "\n00:00:00.262 CMD: Fall back to serial port\n"))

    def test_a_brick_looked_at_as_its_next_start_begins_is_still_one(self):
        # Seen judged FAIL (esphome>tasmota:S1tb@inside): the log ended in the
        # ROM's first lines of the next start, before its "load:".
        start = ("ESP-ROM:esp32c3-api1-20210207\nBuild:Feb  7 2021\nrst:0x1 (POWERON),boot:0x8 (SPI_FAST_FLASH_BOOT)\n"
                 "SPIWP:0xee\nmode:DIO, clock div:1\nload:0x3fcd5820,len:0x1568\nentry 0x403cbf1a\n"
                 "===== device restarted itself 2026-11-26 05:18:48 =====\n"
                 "===== device powered on 2026-11-26 05:18:48 =====\nAdding SPI flash device\n")
        beginning = "ESP-ROM:esp32c3-api1-20210207\nBuild:Feb  7 2021\nrst:0x1 (POWERON),boot:0x8 (SPI_FAST_FLASH_BOOT)\n"
        self.assertTrue(fs.bootloader_never_ran(start + beginning))
        self.assertTrue(fs.bootloader_never_ran(start + beginning + "SPIWP:0xee\nmode:DIO, clock div:1\n"))
        # One that went on to start something is not.
        ran = start.replace("entry 0x403cbf1a\n", "entry 0x403cbf1a\n00:00:00.262 CMD: Fall back to serial port\n")
        self.assertFalse(fs.bootloader_never_ran(ran + beginning))
        # Nor a start that printed something past the ROM's first lines.
        self.assertFalse(fs.bootloader_never_ran(start + beginning + "something else\n"))

    def test_a_bootloader_with_no_table_is_a_brick(self):
        # A cut inside Tasmota's table's write, on a TH Elite: the bootloader
        # found none, restarting over and over, and it was taken for a device
        # waiting on its own network (NEEDS-JOIN).
        with tempfile.TemporaryDirectory() as tmp:
            sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1tb", "fault": "deviceoff",
                                  "arg": 1, "at": "inside"}, "/dev/null")
            sc.state = Path(tmp)
            (sc.state / "logs").mkdir()
            (sc.state / "logs/uart.log").write_text(
                "I (695) boot: ESP-IDF v5.5.6 2nd stage bootloader\n"
                "E (797) flash_parts: partition 0 invalid magic number 0xffff\n"
                "E (798) boot: Failed to verify partition table\nE (805) boot: load partition table error!\n"
                "===== device restarted itself 2026-11-25 00:28:48 =====\n", encoding="utf-8")
            self.assertTrue(sc.bricked())

    def test_a_brick_of_the_scenario_before_on_the_same_emulator_is_not_this_ones(self):
        # The serial log goes on from one to the next: a good run that says little was judged by the brick before it.
        brick, ours = "invalid header: 0xffffffff\n" * 700, "00:00:00.262 CMD: Fall back to serial port\n" * 25
        for route, finish in (
                ("tasmota>readout", lambda sc: sc.finish_readout([(0, "Readout kept")], None)),
                ("esphome>sonoff", lambda sc: sc.finish([(137, "no report"), (0, "Stopped")], None, asked=True))):
            for before, since, said in ((brick, ours, "PASS"), ("", ours + brick, "BRICK"), (brick, brick, "BRICK")):
                with self.subTest(route=route, said=said, before=bool(before)), tempfile.TemporaryDirectory() as tmp:
                    sc = fs.Scenario(24, {"id": "x", "route": route, "step": "R1", "fault": "none", "arg": "first-stage",
                                          "at": "start"}, Path(tmp, "scenario.log"))
                    Path(sc.log).write_text("--- a run\n", encoding="utf-8")
                    sc.state, sc.target, sc.started = Path(tmp), "sonoff", 0
                    sc.memory = mock.Mock(note=mock.Mock(return_value={}))
                    (sc.state / "logs").mkdir()
                    (sc.state / "logs/uart.log").write_text(before + since, encoding="utf-8")
                    sc.uart_from = len(before)
                    with mock.patch.object(sc, "leftovers", return_value=[]), \
                            mock.patch.object(sc, "name_problems", return_value=[]), \
                            mock.patch.object(sc, "keep", side_effect=lambda results, verdict, left: verdict):
                        self.assertEqual(finish(sc), said)

    def test_a_bootloader_that_never_runs_is_a_brick(self):
        # Seen after a power cut inside D5's write on a POW Elite: the ROM
        # loaded garbage and printed nothing more; the suite said NEEDS-JOIN.
        cut = ("rst:0x1 (POWERON_RESET),boot:0x12 (SPI_FAST_FLASH_BOOT)\nmode:DIO, clock div:2\n"
               "load:0x3fff0030,len:6148\nho 0 tail 12 room 4\nload:0x88e0fe8d,len:1485146641\n")
        started = ("rst:0x1 (POWERON_RESET),boot:0x12 (SPI_FAST_FLASH_BOOT)\nload:0x3fff0030,len:6148\n"
                   "I (754) boot: ESP-IDF v5.5.6 2nd stage bootloader\n")
        self.assertTrue(fs.bootloader_never_ran(started + cut))
        self.assertFalse(fs.bootloader_never_ran(cut + started))
        self.assertFalse(fs.bootloader_never_ran(""))
        # ESPHome's bootloader prints nothing itself: what it started does.
        # Seen judged a BRICK, the device running Tasmota.
        silent = ("rst:0x1 (POWERON),boot:0x8 (SPI_FAST_FLASH_BOOT)\nload:0x3fcd5820,len:0x1568\n"
                  "entry 0x403cbf1a\n\n00:00:00.262 CMD: Fall back to serial port\n")
        self.assertFalse(fs.bootloader_never_ran(cut + silent))
        self.assertTrue(fs.bootloader_never_ran(silent.partition("\n\n")[0] + "\n"))   # nothing after it

    def test_the_composite_faults_are_listed(self):
        ids = {sc["id"] for sc in fs.scenarios()}
        for wanted in ("sonoff>tasmota:C3:ownnet-cut", "sonoff>tasmota:C3:ownnet-given",
                       "sonoff>esphome:C3:ownnet-dropupload", "sonoff>esphome:C3:ownnet-given",
                       "sonoff>esphome:D5w@inside:deviceoff-1", "sonoff>tasmota:S1sb@during:deviceoff-1",
                       "sonoff>tasmota:S1tb@before:deviceoff-1", "sonoff>tasmota:S1tb@inside:deviceoff-1",
                       "sonoff>tasmota:S1self@during:crash-1", "sonoff>esphome:I1sel@after:deviceoff-1",
                       "esphome>tasmota:F4:seven-times", "sonoff>tasmota:F4:seven-times",
                       "sonoff>tasmota:F4:nohook-run", "esphome>tasmota:F4rs@restarting:deviceoff-1",
                       "esphome>tasmota:F4tp@taken:nohook-cut", "esphome>tasmota:F4@template:deviceoff-1"):
            self.assertIn(wanted, ids)
        # Inside a write only where the write breaks what starts the device.
        self.assertNotIn("sonoff>tasmota:S1sb@inside:deviceoff-1", ids)
        self.assertNotIn("sonoff>esphome:D5w@during:deviceoff-1", ids)

    def test_a_routine_run_has_the_outages_only_at_their_shortest_and_longest(self):
        every = {sc["id"] for sc in fs.scenarios()}
        quick = {sc["id"] for sc in fs.scenarios(quick=True)}
        self.assertFalse([i for i in every if i.endswith(":outage-60")])
        self.assertEqual({i for i in every - quick},
                         {i for i in every if any(i.endswith(f":outage-{s}") for s in (15, 30, 120))
                          and ("@" not in i or ":D5@start:" in i or ":C3@settings-read:" in i) and ">readout:" not in i})
        self.assertIn("tasmota>sonoff:D5@start:outage-5", quick)
        self.assertIn("sonoff>esphome:C2:outage-180", quick)
        # Not the step faults' outages: those at 10% and 90%, and the readout's.
        self.assertTrue([i for i in quick if "@" in i and i.endswith(":outage-30")])

    def test_found_says_what_each_fault_found_here_and_kept(self):
        with tempfile.TemporaryDirectory() as directory:
            emulation = Path(directory)
            for folder, row in ((emulation / "suite-stub", {"id": "a>b:C3:outage-15", "verdict": "FAIL-CHECKS"}),
                                (emulation / "kept" / "second" / "suite-stub",
                                 {"id": "a>b:C3:outage-180", "verdict": "PASS"})):
                folder.mkdir(parents=True)
                (folder / "results.jsonl").write_text(json.dumps(row) + "\n", encoding="utf-8")
            with mock.patch.object(fs, "EMU", emulation), mock.patch.object(fs.sys, "argv", ["fault_suite.py", "found"]), \
                    mock.patch("builtins.print") as said:
                fs.main()
        self.assertEqual([call.args[0].split()[:4] for call in said.call_args_list],
                         [["outage-15", "1", "run", "1"], ["outage-180", "1", "run", "0"]])

    def test_each_length_only_where_it_leads_somewhere_of_its_own(self):
        ids = {sc["id"] for sc in fs.scenarios()}
        self.assertFalse([i for i in ids if i.endswith(":outage-1")])
        self.assertIn("tasmota>sonoff:D5@start:outage-15", ids)
        # A rerun 60 s after a crash: only where a fallback network may come up.
        self.assertIn("tasmota>esphome:L2:crash-60", ids)
        self.assertIn("esphome>tasmota:X3:crash-60", ids)
        self.assertIn("sonoff>tasmota:C3fb:crash-60", ids)
        self.assertIn("sonoff>esphome:C2:crash-60", ids)
        self.assertNotIn("tasmota>sonoff:D5@start:crash-60", ids)

    def test_a_fault_at_d5_comes_as_it_begins_where_its_work_is(self):
        # At 40% of its data D5 was done 0.05 s later: every fault brought
        # from outside tried the first moment of the step after it.
        at_d5 = [sc for sc in fs.scenarios() if sc["step"] == "D5"]
        self.assertEqual({(sc["fault"], sc.get("then")) for sc in at_d5 if sc["at"] == 40},
                         {("crash", fs.ELSEWHERE), ("recordfail", None)})   # needs the record written; the run's own
        self.assertEqual({sc["at"] for sc in at_d5}, {40, "start"})
        self.assertEqual(fs.point("D5", "start"), ([{"event": "began", "step": "D5"}],
                                                   [{"event": "done", "step": "D5"}]))
        routes = {route for route, (_, _, steps) in fs.ROUTES.items() if "D5" in steps}
        for route in routes:
            faults = {(sc["fault"], sc["arg"]) for sc in at_d5 if (sc["route"], sc["at"]) == (route, "start")}
            # The same cut as the bootloader's "before", where D5 writes one: once.
            twice = {("deviceoff", 1)} if "D5w" in fs.HELPER_WRITES[route] else set()
            self.assertLessEqual(set(fs.step_faults("D5")) - twice, faults)
            self.assertFalse(faults & twice)
        ids = {sc["id"] for sc in fs.scenarios()}
        for route in ("sonoff>esphome", "sonoff>tasmota"):
            self.assertIn(f"{route}:D5w@before:deviceoff-1", ids)
        self.assertEqual(fs.point("D5w", "before"), fs.point("D5", "start"))

    def test_a_fault_lands_on_a_point_never_after_a_time(self):
        # Timed by a share of a step's usual length, a fault came after its
        # step had ended (MISTIMED) as the emulator's speed changed: the
        # routes say no lengths, and every fault's point is marks of the run
        # and the device, the step's start first, its end the point missed.
        for _, _, steps in fs.ROUTES.values():
            self.assertTrue(all(isinstance(step, str) for step in steps), steps)
        for sc in fs.scenarios():
            if sc["fault"] in ("legacy", "lostapp", "notemplate", "bootloop", "safemode", "ownbuild", "none",
                               "badimage", "seven", "ownnet", "readdress", "corrupt") \
                    or sc["step"] in ("start", fs.END_CHECK_STEP):   # the check's own point (EndCheckScenarioTests)
                continue
            marks, unless = fs.point(sc["step"], sc["at"])
            if sc["at"] in fs.fault_points.SETTINGS_POINTS:   # C3 begins with no backup to read
                self.assertEqual(marks[0], {"event": "began", "step": "C3"}, sc["id"])
            elif (sc["step"], sc["at"]) != ("D5w", "before"):   # as D5 begins
                self.assertEqual(marks[0], fs.start_mark(sc["step"]), sc["id"])
            self.assertTrue(all(isinstance(mark, dict) for mark in marks[1:]), sc["id"])
            if not (sc["step"] in fs.HELPER_WRITE_STEPS and sc["at"] == "after"):
                self.assertEqual(unless, [fs.end_mark(sc["step"])], sc["id"])

    def test_a_watch_begun_with_the_run_waits_for_its_emulator(self):
        # Begun as the run starts the emulator: seen, every watch failed at
        # once, its container not there yet, and every scenario was NOT-FIRED.
        sc = fs.Scenario(24, {"id": "x", "route": "tasmota>sonoff", "step": "R2", "fault": "deviceoff",
                              "arg": 1, "at": 40}, "/dev/null")
        tries = []

        def popen(*args, **kwargs):
            tries.append(args)
            missing = len(tries) == 1
            return mock.Mock(poll=lambda: 0, communicate=lambda timeout=None: (
                ("", "Error response from daemon: No such container: autoflash-emu-24") if missing
                else ('{"state": "reached", "found": ["event began (step R2)"], "serial_at_first": 0}', "")))
        with mock.patch.object(fs.subprocess, "Popen", side_effect=popen), mock.patch.object(sc, "ex"):
            found = sc.watch([{"event": "began", "step": "R2"}], [], fs.threading.Event(), 0.0)
        self.assertEqual((found["state"], len(tries)), ("reached", 2))

    def test_a_power_cut_watch_whose_output_is_lost_switches_the_device_on(self):
        # Whether it cut the power is unknown, and nothing else would switch
        # the device on again: the scenario judged on a device left off.
        sc = fs.Scenario(24, {"id": "x", "route": "tasmota>sonoff", "step": "R2", "fault": "deviceoff",
                              "arg": 1, "at": 40}, "/dev/null")

        def popen(*args, **kwargs):
            def communicate(timeout=None):
                if timeout:
                    raise fs.subprocess.TimeoutExpired("docker", timeout)
                return "", ""
            return mock.Mock(poll=lambda: 0, communicate=communicate)
        for fault, switched in (("deviceoff", True), ("crash", False), (None, False)):
            with mock.patch.object(fs.subprocess, "Popen", side_effect=popen), mock.patch.object(sc, "say"), \
                    mock.patch.object(sc, "ex", return_value=mock.Mock(returncode=1, stderr="")) as ex:
                found = sc.watch([{"event": "began", "step": "R2"}], [], fs.threading.Event(), 0.0, fault)
            self.assertEqual(found["state"], "failed")
            self.assertEqual(mock.call(fs.DEVICE_CMD, "on") in ex.call_args_list, switched, fault)

    def test_a_backup_cut_part_way_is_judged_by_the_runs_events(self):
        stopped = {"event": "phase", "phase": "backup-stopped", "stopped_at": 0x80000}
        resumed = {"event": "phase", "phase": "backup-resumed"}
        self.assertFalse(fs.backup_cut([{"event": "phase", "phase": "backup-stopped", "stopped_at": 0}]))
        self.assertTrue(fs.backup_cut([stopped]))
        self.assertTrue(fs.backup_restarted([stopped]))
        self.assertFalse(fs.backup_restarted([stopped, resumed]))

    def test_a_move_carried_on_elsewhere_reports_the_partial_backup_kept_there(self):
        # Seen in the fault suite: tasmota>esphome:D5:crash-1-then-elsewhere
        # was failed for "Partial", which is what the other computer keeps.
        moved = next(sc for sc in fs.elsewhere_scenarios() if sc["route"] == "tasmota>esphome")
        self.assertEqual(fs.expected_backup_line(moved), fs.records.BACKUP_OUTCOMES["partial"][1])
        self.assertEqual(fs.expected_backup_line({"route": "tasmota>esphome"}),
                         fs.records.BACKUP_OUTCOMES["existing"][1])
        self.assertEqual(fs.expected_backup_line({"route": "nobackup>esphome"}),
                         records.BACKUP_OUTCOMES["not taken"][1])

    def test_a_run_begun_again_with_no_backup_here_reports_the_partial_backup_it_read(self):
        # Seen in the fault suite: nobackup>sonoff:R1:cancel-new failed for
        # "Partial": the --new run, from the installer, read the device (C3)
        # and kept what was still its own.
        cancelled = {"route": "nobackup>sonoff", "fault": "cancel", "arg": "new"}
        self.assertEqual(fs.expected_backup_line(cancelled, read=True), records.BACKUP_OUTCOMES["partial"][1])
        self.assertEqual(fs.expected_backup_line(cancelled), records.BACKUP_OUTCOMES["not taken"][1])
        # One the suite backed up never reads it again: its backup is there.
        self.assertEqual(fs.expected_backup_line({"route": "tasmota>sonoff"}, read=True),
                         records.BACKUP_OUTCOMES["existing"][1])
        with tempfile.TemporaryDirectory() as tmp:
            runs = [Path(tmp) / name for name in ("1", "2")]
            for run in runs:
                run.mkdir()
            (runs[0] / output.EVENTS).write_text(json.dumps({"event": "phase", "phase": "backup"}) + "\n",
                                                 encoding="utf-8")
            (runs[1] / output.EVENTS).write_text(json.dumps({"event": "began", "step": "R1"}) + "\n",
                                                 encoding="utf-8")
            logs = [(1.0, runs[0] / "run.log", ""), (2.0, runs[1] / "run.log", "")]
            self.assertFalse(fs.backup_read(logs), "an earlier run's backup")
            self.assertTrue(fs.backup_read(logs[:1]))
            self.assertFalse(fs.backup_read([]))

    def test_a_move_to_sonoff_carried_on_elsewhere_asks_where_sonoff_keeps_its_own_records(self):
        # A BASICR4's identity is in its backup on the first computer alone:
        # the run stops, asking, never put back on another firmware by itself.
        from tools.autoflash.routes.espressif import sonoff
        moves = {sc["route"]: sc for sc in fs.elsewhere_scenarios() if sc["route"].endswith(">sonoff")}
        for kind, wanted in ((kinds.SONOFF_BASICR4, {"esphome>sonoff", "tasmota>sonoff"}), (kinds.SONOFF_S60, set())):
            with self.subTest(kind=kind.key), mock.patch.object(fs, "DEVICE", kind):
                self.assertEqual({route for route, sc in moves.items() if fs.asks_instead(sc)}, wanted)
        with mock.patch.object(fs, "DEVICE", kinds.SONOFF_BASICR4):
            self.assertFalse(fs.asks_instead({"route": "esphome>sonoff"}))   # on this computer, its backup here
        wrapped = textwrap.fill(sonoff.ONLY_THERE, 60)
        self.assertRegex(wrapped, fs.ONLY_THERE)

    def test_a_move_from_esphome_carried_on_elsewhere_goes_back_to_esphome_while_it_is_whole(self):
        # Seen: esphome>sonoff:D5:crash-1-then-elsewhere FAIL-NOT-ASKED on a
        # BASICR4: cut before R1, ESPHome was still whole beside the
        # installer, and the run rightly restarted into it (sonoff.put_back).
        ends = {}
        with mock.patch.object(fs, "DEVICE", kinds.SONOFF_BASICR4):
            for sc in fs.elsewhere_scenarios():
                if sc["route"].endswith(">sonoff"):
                    ends[sc["route"], sc["step"]] = fs.elsewhere_end(sc)
            self.assertEqual(ends, {("esphome>sonoff", "D5"): "esphome", ("esphome>sonoff", "R1"): fs.ASKS,
                                    ("tasmota>sonoff", "D5"): fs.ASKS, ("tasmota>sonoff", "R1"): fs.ASKS})
            # A step after R1's start (R2, should one be cut there) has
            # written over ESPHome already: it asks.
            self.assertEqual(fs.elsewhere_end({"route": "esphome>sonoff", "step": "R2", "then": fs.ELSEWHERE}), fs.ASKS)
        with mock.patch.object(fs, "DEVICE", kinds.SONOFF_S60):
            self.assertEqual({fs.elsewhere_end(sc) for sc in fs.elsewhere_scenarios() if sc["route"].endswith(">sonoff")},
                             {"sonoff"})

    def test_the_own_network_faults_act_on_the_runs_events(self):
        # They waited on words in a section the run shows quietly.
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>esphome", "step": "C3", "fault": "ownnet",
                              "arg": "dropupload", "at": 40}, "/dev/null")
        with tempfile.TemporaryDirectory() as tmp:
            sc.state = Path(tmp)
            run = Path(tmp, "work/captures/devices/12-34-56-ab-cd-ef/runs/1")
            run.mkdir(parents=True)
            events = run / "events.jsonl"
            acted = []
            thread = fs.threading.Thread(target=sc.when_marked, args=(
                0.0, fs.WRITES_BEGIN["esphome"] + [{"moved": fs.DROPPED_AT}], lambda: acted.append(True), 30))
            thread.start()
            events.write_text(json.dumps({"at": 1.0, "event": "phase", "phase": "esphome-identity"}) + "\n"
                              + json.dumps({"at": 2.0, "event": "moved", "what": "esphome", "percent": 30}) + "\n",
                              encoding="utf-8")
            thread.join(30)
        self.assertEqual(acted, [True])

    def test_the_way_back_to_sonoff_is_cut_at_each_of_its_writes(self):
        # Seen by review: the app made whole before its settings, PHY data, a
        # BASICR4's table and fctry. Each write cut before, during and after,
        # R1rest's after being after the app's last block; a BASICR4's fctry
        # and table only where a layout has them, the move only where the
        # helper moves (as S1self), and none during one never made (NEVER_MADE).
        for kind, moves, extra in ((kinds.SONOFF_S60, True, set()), (kinds.SONOFF_S60, False, set()),
                                   (kinds.SONOFF_BASICR4, False, {"R1fc", "R1tb"})):
            with self.subTest(kind=kind.key, moves=moves), mock.patch.object(fs, "DEVICE", kind), \
                    mock.patch.object(fs, "ROUTES", fs.routes_for(kind)), \
                    mock.patch.object(fs, "helper_moves", return_value=moves):
                ids = {sc["id"] for sc in fs.scenarios()}
                steps = {"R1hc", "R1app", "R1rest", "R1set", "R1phy", "R1hd", "R1sel", *extra,
                         *({"R1self"} if moves else set())}
                for step in fs.HELPER_WRITES["installer>sonoff"]:
                    wanted = {fs.sid("installer>sonoff", step, fault, arg, at) for at, fault, arg in fs.HELPER_WRITE_FAULTS
                              if not (at == "during" and (fs.erases(step) or fs.never_made("installer>sonoff", step)))}
                    self.assertEqual(wanted <= ids, step in steps, step)
                # A clearing the helper says nothing of is cut before and after it only.
                self.assertNotIn("installer>sonoff:R1hc@during:deviceoff-1", ids)
                self.assertEqual("installer>sonoff:R1sel@during:deviceoff-1" in ids, moves)
                self.assertIn("installer>sonoff:R1rest@after:deviceoff-1", ids)

    def test_no_fault_is_planned_during_a_write_its_route_never_makes(self):
        # Seen: each such one MISTIMED every time, the device holding those bytes and the tool sending none.
        moves = {("tasmota>esphome", "I1tid"), ("esphome>tasmota", "S1id"), ("esphome>sonoff", "R1phy")}
        rest = {("installer>sonoff", "R1rest")}
        fctry = {("esphome>sonoff", "R1phy"), ("esphome>sonoff", "R1fc"), ("esphome>sonoff", "R1tb"),
                 ("installer>sonoff", "R1fc"), ("tasmota>sonoff", "R1tfc")}
        # The S60 whose helper moves; its copy in ota_0 and the POW Elite's on 1.2.0, which write R1rest;
        # and one no log shows R1rest of.
        for kind, copy, slot, wanted in ((kinds.SONOFF_S60, "", 1, moves | rest), (kinds.SONOFF_S60, "ota0", 0, moves),
                                         (kinds.SONOFF_POW_ELITE, "", 0, moves | rest),
                                         (kinds.SONOFF_POW_ELITE, "1.2.0", 0, moves),
                                         (kinds.SONOFF_BASICR4, "", 0, fctry | rest),
                                         (kinds.SONOFF_POWCT, "", 0, moves)):
            with self.subTest(kind=kind.key, copy=copy), mock.patch.object(fs, "DEVICE", kind), \
                    mock.patch.object(fs, "ROUTES", fs.routes_for(kind)), \
                    mock.patch.object(fs, "device_copy", return_value=copy), \
                    mock.patch.object(fs, "sonoff_slot", return_value=slot):
                listed = [sc["id"] for sc in fs.scenarios()]
                with mock.patch.object(fs, "NEVER_MADE", {}):
                    every = [sc["id"] for sc in fs.scenarios()]
                left_out = {fs.sid(route, step, fault, 1, "during") for route, step in wanted
                            for fault in ("deviceoff", "crash")}
                self.assertLessEqual(left_out, set(every))
                self.assertEqual(listed, [each for each in every if each not in left_out])
        self.assertTrue(all(fs.NEVER_MADE.values()))   # each says why

    def test_d5s_record_failing_is_tried_on_both_routes_and_held_to_writing_nothing_first(self):
        ids = {sc["id"] for sc in fs.scenarios()}
        self.assertTrue({"sonoff>esphome:D5:recordfail-once", "sonoff>tasmota:D5:recordfail-once"} <= ids)
        began, phase = {"event": "began", "step": "D5"}, {"event": "phase", "phase": "bootloader-bootloader"}
        self.assertTrue(fs.record_first([began, began, phase]))
        self.assertFalse(fs.record_first([began, phase, began, phase]))   # written by the try that failed
        self.assertFalse(fs.record_first([began]))

    def test_s1_carried_on_with_safeboot_on_its_own_network_is_tried(self):
        # Seen by review: taken for an earlier release's Tasmota part way.
        ids = {sc["id"] for sc in fs.scenarios()}
        self.assertIn("sonoff>tasmota:C3:ownnet-restart", ids)
        self.assertNotIn("sonoff>esphome:C3:ownnet-restart", ids)
        self.assertEqual(fs.RESTARTS["tasmota"], [{"event": "phase", "phase": "tasmota-restart"}])

    def test_the_way_back_from_the_installer_starts_on_no_converted_device(self):
        # Seen on the first batch: the staleness check took "installer" for a firmware (KeyError).
        start = fs.start_of({"route": "installer>sonoff", "step": "R1", "fault": "deviceoff"})
        self.assertNotIn(fs.start_recipes()[start], (fs.installs("tasmota"), fs.installs("esphome")))

    def test_an_identity_a_device_keeps_in_its_backup_alone_is_not_cut(self):
        # A BASICR4's (ais SDK): I1 and S1 write none, and the points never came.
        with mock.patch.object(fs, "DEVICE", kinds.SONOFF_BASICR4), \
                mock.patch.object(fs, "ROUTES", fs.routes_for(kinds.SONOFF_BASICR4)):
            ids = {sc["id"] for sc in fs.scenarios()}
        self.assertFalse([i for i in ids if ":I1id" in i or ":S1id" in i])

    def test_sonoff_put_back_after_a_readout_is_seen_starting_as_its_kind_says(self):
        # Seen: sonoff>readout:back NOT-REACHED on a BASICR4, whose Sonoff
        # firmware says none of the S60's lines, but "normal mode".
        basicr4 = "I (950) app: factory?\nI (1950) app: normal mode\n"
        s60 = "[BUILD TIME] Oct 10 2025\n"
        for kind, said in ((kinds.SONOFF_BASICR4, basicr4), (kinds.SONOFF_S60, s60)):
            with self.subTest(kind.key), mock.patch.object(fs, "DEVICE", kind):
                marks, _ = fs.point("back", 40)
                self.assertRegex(said, marks[-1]["serial"])
                self.assertEqual({m.lastgroup for m in fs.boots().finditer(said)}, {"sonoff"})
        self.assertNotRegex(basicr4, kinds.SONOFF_S60.sonoff_started)
        with mock.patch.object(fs, "DEVICE", kinds.SONOFF_BASICR4):
            self.assertEqual([m.lastgroup for m in fs.boots().finditer("I (1) autoflash_bridge: up\n")], ["bridge"])

    def test_u6_is_faulted_only_where_it_calibrates_tasmotas_meter(self):
        # Seen: update>tasmota:U6 on a BASICR4, U6 over as it began, its
        # faults landing on the run's report.
        for kind, faulted in ((kinds.SONOFF_BASICR4, False), (kinds.SONOFF_S60, True)):
            with self.subTest(kind.key), mock.patch.object(fs, "DEVICE", kind), \
                    mock.patch.object(fs, "ROUTES", fs.routes_for(kind)):
                steps = {sc["step"] for sc in fs.scenarios() if sc["route"] == "update>tasmota"}
            self.assertIn("U5", steps)
            self.assertEqual("U6" in steps, faulted)

    def test_a_cut_after_a_write_is_after_it_though_the_next_has_begun(self):
        # Seen: installer>sonoff:R1rest@after MISTIMED on a BASICR4, the
        # table's one-sector write at 0xC000 begun as the power went.
        sc = fs.Scenario(24, {"id": "x", "route": "installer>sonoff", "step": "R1rest", "fault": "deviceoff",
                              "arg": 1, "at": "after"}, "/dev/null")
        sc.point_serial = 0
        with mock.patch.object(sc, "serial_text", return_value="I (1) autoflash_bridge: writing 0xc000+0x1000\n"):
            self.assertIsNone(sc.landed())
            sc.sc = dict(sc.sc, at="during")
            self.assertEqual(sc.landed(), "during")

    def test_the_way_backs_conversion_cut_first_is_no_run_the_fault_took(self):
        # Seen: installer>sonoff:R1:ctrlc-once FAIL-STOPPED, its run to Sonoff's
        # firmware riding the Ctrl-C out, as the conversion cut at BACK_FROM
        # before it was counted as a second run.
        sc = fs.Scenario(24, {"id": "x", "route": "installer>sonoff", "step": "R1", "fault": "ctrlc",
                              "arg": "once", "at": 40}, "/dev/null")
        cut, converted = (247, "no report (exit -9)"), (0, "Converted")
        sc.set_up_runs = 1
        self.assertIsNone(sc.handling_problem([cut, converted], True))
        self.assertEqual(sc.handling_problem([cut, cut, converted], True), "FAIL-STOPPED")
        sc.sc = dict(sc.sc, fault="second", arg="run")
        sc.notes["second_refused"] = True
        self.assertIsNone(sc.handling_problem([cut, converted], True))
        sc.sc = dict(sc.sc, fault="hangup", arg="continue")
        self.assertEqual(sc.handling_problem([cut, converted], True), "FAIL-NOT-STOPPED")

    def test_an_image_refused_once_is_sent_again_by_the_run_itself(self):
        # Seen before X3 sent it again: esphome>tasmota:X3:badimage-once
        # PASS after two runs, the first stopped by ESPHome's refusal.
        stopped, converted = (1, "no report (exit 1)"), (0, "Converted")
        for step in sorted(fs.BAD_IMAGE_STEPS):
            with self.subTest(step=step):
                sc = fs.Scenario(24, {"id": "x", "route": "esphome>tasmota", "step": step, "fault": "badimage",
                                      "arg": "once", "at": 40}, "/dev/null")
                sc.set_up_runs = 0
                self.assertIsNone(sc.handling_problem([converted], True))
                self.assertEqual(sc.handling_problem([stopped, converted], True), "FAIL-NOT-SENT-AGAIN")
                self.assertIsNone(sc.handling_problem([stopped, stopped], False))   # not converted: judged so
                sc.sc = dict(sc.sc, arg="restart")   # spoilt past the run's own sends: the next run's to send
                self.assertIsNone(sc.handling_problem([stopped, converted], True))

    def test_a_device_answering_as_nothing_after_a_cut_must_be_asked_for_and_converted_by_the_same_run(self):
        # resend.Taker.restart: the run asks for it to be switched off and on,
        # the person switches it on, and the same run converts it.
        stopped, converted = (1, "no report (exit 1)"), (0, "Converted")
        for step in sorted(fs.REVIVE_STEPS):
            with self.subTest(step=step):
                sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": step, "fault": "deviceoff",
                                      "arg": fs.UNSEEN_OFF, "at": 40}, "/dev/null")
                sc.set_up_runs = 0
                sc.notes["revive_asked"] = True
                self.assertIsNone(sc.handling_problem([converted], True))
                self.assertEqual(sc.handling_problem([stopped, converted], True), "FAIL-NOT-REVIVED")
                # Converted, but never asked for: switched on unasked, which
                # proves nothing of the run's own ask.
                del sc.notes["revive_asked"]
                self.assertEqual(sc.handling_problem([converted], True), "FAIL-NOT-REVIVED")
                sc.sc = dict(sc.sc, arg=180)   # back by itself within the look: not this rule's
                self.assertIsNone(sc.handling_problem([stopped, converted], True))

    def kept_off(self, events, stop_after=None):
        """off_until_asked on a scenario whose runs' events are `events` (the
        fault at 100), its run ending after `stop_after` looks (None: not
        ending); time passes only as it waits. Its notes, and what it ran."""
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "F2", "fault": "deviceoff",
                              "arg": fs.UNSEEN_OFF, "at": 40}, "/dev/null")
        sc.fired, clock, ran, looks = 100.0, [100.0], [], [0]

        class Stop:
            def is_set(self):
                return stop_after is not None and looks[0] >= stop_after

            def wait(self, seconds):
                looks[0] += 1
                clock[0] += seconds
        with mock.patch.object(fs.time, "time", side_effect=lambda: clock[0]), \
                mock.patch.object(sc, "scenario_events", return_value=events), \
                mock.patch.object(sc, "must", side_effect=lambda *args, **_kw: ran.append(args)), \
                mock.patch.object(sc, "say"):
            sc.off_until_asked(Stop())
        return sc.notes, ran, clock[0] - 100.0

    def test_kept_off_the_device_is_switched_on_once_the_run_asks(self):
        asked = [{"at": 50.0, "event": "switch", "now": True}, {"at": 400.0, "event": "switch", "now": True}]
        notes, ran, waited = self.kept_off(asked[:1] + [{"at": 300.0, "event": "switch"}] + asked[1:])
        self.assertTrue(notes["revive_asked"])
        self.assertEqual(ran, [(fs.DEVICE_CMD, "on")])
        self.assertLess(waited, fs.UNSEEN_OFF)

    def test_never_asked_it_is_switched_on_at_the_runs_end_or_the_limit_unnoted(self):
        # An ask from before the fault, or advice as the run stops, is none.
        before = [{"at": 50.0, "event": "switch", "now": True}, {"at": 300.0, "event": "switch"}]
        for stop_after, longest in ((3, 10), (None, fs.UNSEEN_OFF)):
            with self.subTest(stop_after=stop_after):
                notes, ran, waited = self.kept_off(before, stop_after)
                self.assertNotIn("revive_asked", notes)
                self.assertEqual(ran, [(fs.DEVICE_CMD, "on")])
                self.assertLessEqual(waited, longest)

    def test_the_device_kept_off_through_the_look_is_tried_where_the_run_restarts_it(self):
        ids = [sc["id"] for sc in fs.scenarios() if sc["fault"] == "deviceoff" and sc["arg"] == fs.UNSEEN_OFF]
        self.assertEqual(ids, [f"{route}:{step}:deviceoff-{fs.UNSEEN_OFF}" for route, (_, _, steps) in fs.ROUTES.items()
                               for step in steps if step in fs.REVIVE_STEPS])
        self.assertTrue(ids)

    def test_a_window_closed_once_the_run_had_ended_needs_no_note_and_one_closed_part_way_does(self):
        # Seen: update>tasmota:U6:hangup-continue on a BASICR4, its window
        # closed after "Update complete!", FAIL-NO-NOTE; a run stopped part way
        # and then taken for nothing to convert must still fail.
        sc = fs.Scenario(24, {"id": "x", "route": "tasmota>update", "step": "U6", "fault": "hangup",
                              "arg": "continue", "at": 40}, "/dev/null")
        sc.set_up_runs = 0
        stopped, nothing = (1, "no report (exit 1)"), (0, "Converted (already: nothing to convert)")
        said = "The device already runs Tasmota: there is nothing to convert."
        for first, verdict in (("Stage 9 - Underway\nUpdate complete!", None),
                               ("Stage 9 - Underway", "FAIL-NO-NOTE")):
            with self.subTest(first), mock.patch.object(fs, "run_logs", return_value=[
                    (1.0, Path("captures/devices/x/runs/1/run.log"), first),
                    (2.0, Path("captures/devices/x/runs/2/run.log"), said)]):
                self.assertEqual(sc.handling_problem([stopped, nothing], True), verdict)

    def test_a_start_mark_may_be_any_of_its_events(self):
        self.assertEqual(fs.start_mark("R1sel"), {"any": [{"event": "phase", "phase": "sonoff_rest-otadata"},
                                                          {"event": "phase", "phase": "sonoff_rest-erase"}]})
        self.assertEqual(fs.start_mark("R1rest"), {"event": "phase", "phase": "sonoff_rest-sonoff"})

    def test_sonoffs_firmware_back_is_held_to_its_backup_where_it_writes(self):
        from tests.autoflash.test_plans import CompleteLastTests
        for layout, names in ((fs.layouts.SONOFF_DUAL_OTA, ["app", "settings", "phy"]),
                              (fs.layouts.SONOFF_BASICR4, ["app", "settings", "phy", "fctry", "table"])):
            backup = CompleteLastTests.backup(None, layout)
            with mock.patch("tools.autoflash.plans.app_length", return_value=0x3000):
                regions = fs.sonoff_regions(backup, layout)
            self.assertEqual([name for name, _, _ in regions], names)
            self.assertEqual(regions[0][1:], (layout.ota[0], layout.ota[0] + 0x3000))

    def test_the_helpers_move_is_faulted_only_where_it_moves(self):
        # On a copy whose helper starts in ota_1 the move never comes: its
        # scenarios were NOT-FIRED every time.
        with mock.patch.object(fs, "helper_moves", return_value=False):
            self.assertFalse([sc["id"] for sc in fs.scenarios() if "S1self" in sc["id"]])
        with mock.patch.object(fs, "helper_moves", return_value=True):
            ids = {sc["id"] for sc in fs.scenarios()}
        self.assertIn("sonoff>tasmota:S1self@during:deviceoff-1", ids)
        self.assertIn("sonoff>tasmota:S1self:crash-1-then-elsewhere", ids)

    def test_a_cut_in_a_write_holds_the_device_between_looks(self):
        # A classic ESP32's identity, one sector, was written before the cut
        # on its first line came (MISTIMED, landed after it).
        for at, slow in (("during", True), ("inside", True), ("before", False), ("after", False)):
            sc = fs.Scenario(24, {"id": "x", "route": "sonoff>esphome", "step": "I1id", "fault": "deviceoff",
                                  "arg": 1, "at": at}, "/dev/null")
            specs = []

            def popen(args, **kwargs):
                specs.append(json.loads(args[-1]))
                return mock.Mock(poll=lambda: 0, communicate=lambda timeout=None: ('{"state": "missed"}', ""))
            with self.subTest(at=at), mock.patch.object(fs.subprocess, "Popen", side_effect=popen), \
                    mock.patch.object(sc, "ex"):
                sc.inject(0.0, None, fs.threading.Event(), "deviceoff", 1)
                self.assertIs(specs[0]["slow"], slow)

    def test_a_cut_in_an_unsafe_write_is_judged_by_the_flash(self):
        # Seen: the table's last line never said, the cut taking it, and the
        # device starting Safeboot from the table written whole.
        old, blank = b"\xaa\x50" + b"old" * 10, b"\xff" * 32
        new = b"\xaa\x50" + b"new" * 10
        self.assertEqual(fs.cut_in_flash("S1tb", old, old), "before")
        self.assertEqual(fs.cut_in_flash("S1tb", old, blank), "inside")
        self.assertEqual(fs.cut_in_flash("S1tb", old, b"\xff\xff" + new[2:]), "inside")   # its first entry not yet
        self.assertEqual(fs.cut_in_flash("S1tb", old, new), "after")
        pinned = (fs.REPO / fs.installs("esphome")["bootloader"]["file"]).read_bytes()
        at, length = fs.unsafe_write_region("D5w")
        self.assertEqual((at, length % 0x1000), (0, 0))
        self.assertEqual(fs.cut_in_flash("D5w", b"\x00" * length, pinned + b"\xff" * (length - len(pinned))), "after")
        self.assertEqual(fs.cut_in_flash("D5w", b"\x00" * length, pinned[:0x1000] + b"\xff" * (length - 0x1000)),
                         "inside")
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1tb", "fault": "deviceoff",
                              "arg": 1, "at": "inside"}, "/dev/null")
        sc.point_serial, sc.point_flash = 0, (old.hex(), new.hex())
        with mock.patch.object(sc, "serial_text", return_value="I (1) autoflash_bridge: writing 0x8000+0x1000\n"
                                                                "I (2) autoflash_bridge: erased 0x8000\n"):
            self.assertEqual(sc.landed(), "after")

    def test_a_step_that_moves_data_is_faulted_at_a_share_of_it(self):
        self.assertEqual(fs.point("R1", 90), ([{"event": "began", "step": "R1"}, {"moved": 90}],
                                              [{"event": "done", "step": "R1"}]))
        self.assertEqual(fs.point("C3", 25)[0], [{"event": "phase", "phase": "backup"}, {"moved": 25}])
        # The read of a readout ends as Sonoff's firmware is put back.
        self.assertEqual(fs.point("read", 40), ([{"event": "phase", "phase": "read"}, {"moved": 40}],
                                                [{"event": "phase", "phase": "back"}]))

    def test_a_step_that_moves_none_is_faulted_at_what_marks_it(self):
        self.assertEqual(fs.point("R2", 40)[0], [{"event": "began", "step": "R2"}])
        self.assertEqual(fs.point("F4", 40)[0][-1], {"event": "phase", "phase": "settings-reset"})
        self.assertEqual(fs.point("F4rs", "restarting")[0],
                         [{"event": "phase", "phase": "settings-reset"}, {"serial": "APP: Restarting"}])
        self.assertEqual(fs.point("F4rs", "restarting")[1], [{"event": "done", "step": "F4"}])
        self.assertIn("serial", fs.point("back", 40)[0][-1])

    def test_a_helper_write_is_faulted_by_what_the_helper_says(self):
        bootloader = {"event": "phase", "phase": "bootloader-bootloader"}
        self.assertEqual(fs.point("D5w", "before"), ([{"event": "began", "step": "D5"}],
                                                     [{"event": "done", "step": "D5"}]))
        self.assertEqual(fs.point("S1tb", "before")[0], [{"event": "phase", "phase": "tasmota-table"}])
        self.assertEqual(fs.point("D5w", "inside")[0], [bootloader, {"serial": r"autoflash_bridge: erased 0x"}])
        # After it: as the next plan step begins, or the step ends.
        self.assertEqual(fs.point("D5w", "after"), ([bootloader, {"any": [{"event": "phase"},
                                                                          {"event": "done", "step": "D5"}]}], []))
        self.assertEqual(fs.point("S1self", "after")[0][-1], {"serial": r"autoflash_bridge: uploaded "})

    def test_a_packet_is_changed_only_where_a_step_sends_one(self):
        # R2 only sees Sonoff's LAN port take a connection: no packet there
        # carries data, and corrupt-once was always NO-TRAFFIC.
        ids = {sc["id"] for sc in fs.scenarios()}
        for route in ("tasmota>sonoff", "esphome>sonoff"):
            self.assertNotIn(f"{route}:R2:corrupt-once", ids)
            self.assertIn(f"{route}:R2:outage-5", ids)
            self.assertIn(f"{route}:R1:corrupt-once", ids)
        self.assertIn("sonoff>tasmota:H1:corrupt-once", ids)
        # Nor in an ESPHome update's wait while ESPHome confirms itself.
        self.assertNotIn("update>esphome:U2:corrupt-once", ids)
        self.assertIn("update>esphome:U1:corrupt-once", ids)
        self.assertIn("update>tasmota:U6:corrupt-once", ids)

    def test_the_tools_own_handling_at_the_riskiest_steps(self):
        ids = {sc["id"] for sc in fs.scenarios()}
        for fault in ("second-run", "ctrlc-countdown", "ctrlc-apart", "sleep-120"):
            self.assertIn(f"esphome>tasmota:F4:{fault}", ids)
            self.assertIn(f"sonoff>tasmota:C2:{fault}", ids)
            self.assertIn(f"tasmota>esphome:L2:{fault}", ids)
            self.assertIn(f"esphome>tasmota:X3:{fault}", ids)
            self.assertNotIn(f"esphome>tasmota:D5@start:{fault}", ids)
        self.assertIn("tasmota>esphome:I2:sleep-120", ids)
        self.assertNotIn("tasmota>esphome:I2:second-run", ids)
        self.assertIn("esphome>tasmota:D5@start:hangup-continue", ids)

    def test_devices_1_2_0_converted_are_moved(self):
        ids = {sc["id"] for sc in fs.scenarios()}
        self.assertIn("tasmota>esphome:start:legacy-v1.2.0", ids)
        self.assertIn("tasmota>sonoff:start:legacy-v1.2.0", ids)
        self.assertTrue(fs.needs_cloud({"route": "tasmota>esphome", "step": "start", "fault": "legacy"}))

    def test_devices_earlier_releases_converted_are_moved_and_their_runs_part_way_are_not_carried_on(self):
        # Every firmware each release could leave a device on, moved to every
        # other (LEGACY_STARTS); a run one left part way is no route's.
        ids = {sc["id"] for sc in fs.scenarios()}
        for tag in ("v2.0.2", "v3.2.0"):
            for route in ("tasmota>esphome", "tasmota>sonoff", "esphome>tasmota", "esphome>sonoff"):
                self.assertIn(f"{route}:start:legacy-{tag}", ids)
        self.assertFalse([found for found in ids if ":legacy-" in found and ":start:" not in found])

    def test_phases_must_ride_out_blips_by_themselves(self):
        # PR #5: one early blip used up a phase's 20 s of retrying, and a later
        # one failed on its first try - the step then tried again from the start.
        ids = {sc["id"] for sc in fs.scenarios()}
        for route, step in fs.BLIP_STEPS:
            self.assertIn(f"{route}:{step}@10:blips-3", ids)
            self.assertIn(f"{route}:{step}@10:lossy-phase", ids)
        # The second blip at 90% of the phase's data, wherever that comes.
        sc = fs.Scenario(24, {"id": "x", "route": "tasmota>sonoff", "step": "R1", "fault": "blips",
                              "arg": 3, "at": 10}, "/dev/null")
        with mock.patch.object(sc, "router"), mock.patch.object(fs.time, "sleep"), \
                mock.patch.object(sc, "watch", return_value={"state": "reached", "found": [], "acted_at": 5.0}) as watch:
            sc.fault("blips", 3, 0, None)
        self.assertEqual(watch.call_args.args[:2], ([{"moved": 90}], [{"event": "done", "step": "R1"}]))
        # At S1 in the helper's plan, not its move into the other slot first
        # (seen: the move's upload cut twice, the step done again).
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1", "fault": "blips",
                              "arg": 3, "at": 10}, "/dev/null")
        with mock.patch.object(sc, "router"), mock.patch.object(fs.time, "sleep"), \
                mock.patch.object(sc, "watch", return_value={"state": "reached", "found": [], "acted_at": 5.0}) as watch:
            sc.fault("blips", 3, 0, None)
        self.assertEqual(watch.call_args.args[0], [{"moved": 90, "what": "tasmota"}])

    def test_an_esphome_factory_image_as_its_builder_makes_one(self):
        image = fs.esphome_factory_image()
        self.assertEqual(image[0], 0xE9)  # all Tasmota's page checks of it, with the size
        self.assertEqual(image[0x8000:0x8002], b"\xaa\x50")  # a partition table
        self.assertEqual(image[0x20000], 0xE9)  # the app, in the first slot
        self.assertIn("tasmota>esphome:start:lostapp-factory", {sc["id"] for sc in fs.scenarios()})

    def test_the_emulator_started_again_has_no_api_and_a_failed_start_is_the_harnesss(self):
        # Seen: lostapp-factory NOT-FIRED on every device, emu.sh's own API
        # refusing the database an earlier readout left in the state, and
        # emu.sh exiting with nothing said.
        sc = fs.Scenario(24, {"id": "x", "route": "tasmota>sonoff", "step": "start", "fault": "lostapp",
                              "arg": "factory", "at": "start"}, "/dev/null")
        with mock.patch.object(fs, "sh", return_value=mock.Mock(returncode=0, stdout="", stderr="")) as sh:
            sc.switch_on()
        self.assertIn("--no-api", sh.call_args.args)
        self.assertIn("--instance=24", sh.call_args.args)
        failed = mock.Mock(returncode=1, stdout="", stderr="duplicate column name: question")
        with mock.patch.object(fs, "sh", return_value=failed), \
                self.assertRaisesRegex(RuntimeError, "exited 1: duplicate column name: question"):
            sc.switch_on()

    def test_a_restart_the_suite_made_that_failed_is_a_harness_error_to_run_again_never_a_restart_from_outside(self):
        # lostapp-factory's own stop and start, with emu.sh failing in between: the emulator is gone, which
        # is no outside restart. Judged as one it would be EMULATOR-RESTARTED, then EMULATOR-LOST-AGAIN - done.
        sc = fs.Scenario(24, {"id": "a", "route": "tasmota>sonoff", "step": "start", "fault": "lostapp",
                              "arg": "factory", "at": "start"}, "/dev/null")
        failed = mock.Mock(returncode=1, stdout="", stderr="no")
        with mock.patch.object(fs, "sh", return_value=failed), self.assertRaises(RuntimeError) as raised:
            sc.switch_on()
        for earlier in ([], [fs.fault_verdicts.EMULATOR_RESTARTED]):
            with self.subTest(earlier=earlier), tempfile.TemporaryDirectory() as tmp:
                results = Path(tmp, "results.jsonl")
                results.write_text("".join(json.dumps({"id": "a", "verdict": v}) + "\n" for v in earlier),
                                   encoding="utf-8")
                starts = containers("a", "a", fs.emulator_harness.GONE)
                starts.seen()
                starts.starting()
                notes: dict = {}
                self.assertEqual(fs.fault_verdicts.judged_error(starts, "a", raised.exception, notes, results,
                                                                "HARNESS-ERROR"), "HARNESS-ERROR")
                self.assertTrue(notes["emulator_start_unseen"])

    def lostapp_whose_stop_failed(self, *ids):
        """A LOSTAPP factory scenario whose emulator could not be stopped, its emulator seen as each of `ids`
        in turn: the scenario, after it raised."""
        sc = fs.Scenario(24, {"id": "a", "route": "tasmota>sonoff", "step": "start", "fault": "lostapp",
                              "arg": "factory", "at": "start"}, "/dev/null")
        sc.starts = containers(*ids)
        sc.starts.seen()
        with tempfile.TemporaryDirectory() as tmp:
            sc.state = Path(tmp)
            (sc.state / "work/captures").mkdir(parents=True)
            silent = fs.emulator_harness.DockerSilent("Docker did not answer stopping x")
            with mock.patch.object(sc, "run_tool", return_value=0), \
                    mock.patch.object(sc, "screen_result", return_value="nothing to convert"), \
                    mock.patch.object(sc, "address", return_value="192.168.60.50"), \
                    mock.patch.object(sc, "ex", return_value=mock.Mock(stdout="", returncode=0)), \
                    mock.patch.object(sc, "until_page", return_value=True), \
                    mock.patch.object(fs, "esphome_factory_image", return_value=b"x"), \
                    mock.patch.object(sc.crew, "stop_containers", side_effect=silent), \
                    self.assertRaisesRegex(fs.emulator_harness.DockerSilent, "LOSTAPP: the emulator could not be stopped"):
                sc.go_lostapp()
        return sc

    def test_a_stop_that_failed_before_lostapp_factorys_start_is_no_start_unseen(self):
        # starting() expected a start; the stop failed, so none was made: its own words, not a start never seen.
        sc = self.lostapp_whose_stop_failed("a")
        sc.starts.seen()
        self.assertFalse(sc.starts.start_unseen)
        self.assertFalse(sc.starts.outside)

    def test_lostapp_factorys_stop_goes_through_the_harnesss_one_method_for_the_suites_own_stops(self):
        with mock.patch.object(fs.emulator_harness.EmulatorStarts, "stopped_by_suite", autospec=True,
                               side_effect=fs.emulator_harness.EmulatorStarts.stopped_by_suite) as own_stop:
            sc = self.lostapp_whose_stop_failed("a")
        own_stop.assert_called_once()
        self.assertIs(own_stop.call_args.args[0], sc.starts)
        self.assertTrue(sc.starts.stop_unconfirmed)

    def test_a_stop_that_failed_and_a_container_gone_at_the_end_is_a_harness_error_not_a_restart_from_outside(self):
        # The stop may have taken the container although Docker did not say so: judged outside, it would be
        # EMULATOR-RESTARTED, then EMULATOR-LOST-AGAIN, done and never run again.
        sc = self.lostapp_whose_stop_failed("a", "a", fs.emulator_harness.GONE)
        notes = {}
        verdict, _ = fs.fault_verdicts.judged_after_restarts(
            sc.starts, "a", "HARNESS-ERROR", notes, Path("/nonexistent/results.jsonl"))
        self.assertEqual(verdict, "HARNESS-ERROR")
        self.assertFalse(sc.starts.outside)
        self.assertTrue(notes["emulator_stop_unconfirmed"])

    def test_a_run_from_or_fresh_whose_tool_never_started_the_emulator_never_reached_its_start(self):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1", "fault": "crash", "arg": 1, "at": 40},
                         "/dev/null")
        sc.starts = containers("a")
        sc.starts.seen()
        with mock.patch.object(fs.batch_workers.Workers, "run_group", return_value=1), tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(fs, "device_product", return_value="p"):
            sc.log = Path(tmp) / "scenario.log"
            sc.run_tool("tasmota", source="sonoff")
        self.assertTrue(sc.starts.run_never_started)   # the old container stands: the tool refused first
        self.assertFalse(sc.starts.start_unseen)
        self.assertFalse(sc.starts.outside)

    def test_tasmota_put_back_is_told_by_the_tools_own_line(self):
        code = (Path(__file__).resolve().parents[3] / "tools/autoflash/routes/espressif/tasmota.py")
        self.assertIn(fs.TASMOTA_UPLOADED, code.read_text(encoding="utf-8"))

    def test_a_legacy_run_goes_without_firmware_and_the_next_with_it(self):
        with tempfile.TemporaryDirectory() as tree:
            (Path(tree) / "tools").mkdir()
            (Path(tree) / fs.LEGACY_TOOL).touch()
            sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "D4", "fault": "legacy",
                                  "arg": "v1.2.0", "at": 40}, "/dev/null")
            with mock.patch.object(fs.batch_workers.Workers, "run_group", return_value=0) as call:
                sc.run_tool("tasmota", code=tree)
                sc.run_tool("tasmota", code=fs.REPO)
            old, new = (c.args[0] for c in call.call_args_list)
            self.assertIn(f"--code={tree}", old)
            self.assertNotIn("--firmware", old)
            self.assertEqual(new[-2:], ["--firmware", "tasmota"])

    def test_a_conversion_is_carried_on_elsewhere_at_each_step_the_helper_runs(self):
        found = {sc["id"]: sc for sc in fs.scenarios() if sc.get("then") == fs.ELSEWHERE}
        self.assertEqual(sorted(found), sorted([
            "sonoff>esphome:C3:crash-1-then-elsewhere", "sonoff>esphome:D5:crash-1-then-elsewhere",
            "sonoff>esphome:I1:crash-1-then-elsewhere", "sonoff>tasmota:C3:crash-1-then-elsewhere",
            "sonoff>tasmota:D5:crash-1-then-elsewhere", "sonoff>tasmota:S1self:crash-1-then-elsewhere",
            "sonoff>tasmota:S1:crash-1-then-elsewhere",
            # The moves, once the helper has answered with its record.
            *(f"{route}:{step}:crash-1-then-elsewhere" for route, steps in (
                ("tasmota>esphome", ("D5", "I1")), ("tasmota>sonoff", ("D5", "R1")),
                ("esphome>tasmota", ("D5", "S1self", "S1")), ("esphome>sonoff", ("D5", "R1"))) for step in steps)]))
        self.assertEqual({(sc["fault"], sc["arg"], sc["at"]) for sc in found.values()}, {("crash", 1, 40)})

    def test_a_conversions_stage_is_one_this_release_has(self):
        # It named the interim firmware's, the bootloader's and the room's, all gone.
        self.assertTrue(fs.CONVERSION_STAGE.search("Stage 4 - Stock to recovery bridge"))
        self.assertTrue(fs.CONVERSION_STAGE.search("Stage 2 - ESPHome's bootloader, once for every firmware"))
        self.assertFalse(fs.CONVERSION_STAGE.search("Stage 1 - Offline preconditions"))

    def test_each_write_of_a_move_onto_sonoffs_layout_is_cut(self):
        # From Tasmota's table: the settings over its boot selection, from its
        # safeboot's first sector on first, then in front of it, the app's first
        # sector, the selection and the table, inside it the unsafe moment.
        ids = {sc["id"] for sc in fs.scenarios()}
        for route, step in (("tasmota>esphome", "I1"), ("tasmota>sonoff", "R1")):
            for point in fs.ONTO_SONOFF_POINTS:
                # A BASICR4's fctry and table at 0xC000 on another device's suite.
                if fs.ONTO_SONOFF_ONLY.get(point, step) == step and point not in ("tfc", "tot"):
                    self.assertIn(f"{route}:{step}{point}@before:deviceoff-1", ids)
            # A clearing, which the helper says nothing of: before and after it.
            self.assertNotIn(f"{route}:{step}thc@during:deviceoff-1", ids)
            self.assertIn(f"{route}:{step}ttb@inside:deviceoff-1", ids)
            self.assertNotIn(f"{route}:{step}tsf@inside:deviceoff-1", ids)
            # After the selection is before the table, judged by the flash there alone.
            self.assertNotIn(f"{route}:{step}tsel@after:deviceoff-1", ids)
            self.assertIn(f"{route}:{step}tfr@after:deviceoff-1", ids)
        self.assertEqual(fs.STARTS_AT["I1thd"], ("phase", "esphome_rest-esphome_head"))
        self.assertEqual(fs.STARTS_AT["R1tsf"], ("phase", "sonoff_rest-settings"))
        # Each named for the events its plan's steps begin with (helper.phase): seen,
        # R1thd NOT-REACHED, waiting for a first sector named for the step's plan.
        from tests.autoflash.test_plans import tasmota_table
        from tools.autoflash import plans
        from tools.autoflash.routes.espressif import helper
        layout = fs.layouts.SONOFF_BASICR4
        settings = b"\xff" * (layout.otadata - layout.low)
        for step, written in (
                ("I1", plans.onto_sonoff_layout(("esphome", "esphome_rest"), "ESPHome", b"\xe9" * 0x3000, layout,
                                                tasmota_table(), settings=settings, identity=b"\2" * 0x1000)),
                ("R1", plans.onto_sonoff_layout(("sonoff_app", "sonoff_rest"), "Sonoff's", b"\xe9" * 0x3000, layout,
                                                tasmota_table(), settings=settings, phy=b"\7" * 0x1000,
                                                behind={"fctry": b"\3" * 0x6000}, own_table=True))):
            events = {helper.phase(plan, each) for plan in written for each in plan.steps}
            for point in fs.ONTO_SONOFF_POINTS:
                if fs.ONTO_SONOFF_ONLY.get(point, step) == step:
                    self.assertIn(fs.STARTS_AT[f"{step}{point}"][1], events, f"{step}{point}")
        self.assertEqual(fs.unsafe_write_region("R1ttb"), (fs.layouts.TABLE_AT, fs.layouts.SECTOR))
        self.assertIn("esphome>tasmota:S1tb@inside:deviceoff-1", ids)

    def test_tasmota_put_back_is_cut_at_each_of_its_points(self):
        # Seen in review: tasmota_under_helper's writes taken for unreachable,
        # and the hand-back to Tasmota's safeboot new: each cut.
        ids = {sc["id"] for sc in fs.scenarios()}
        for step, at in fs.PUT_BACK_POINTS:
            for fault, arg in fs.PUT_BACK_FAULTS:
                self.assertIn(f"nobackup>sonoff:{step}@{at}:{fault}-{arg}-putback-handback", ids)
        for wanted in ("S1uhc@before:deviceoff-1", "S1uhc@after:deviceoff-1", "S1sb@during:deviceoff-1",
                       "S1nvs@after:deviceoff-1", "S1uhd@during:crash-1", "S1uhd@after:deviceoff-1"):
            self.assertIn(f"nobackup>sonoff:{wanted}-putback-rewrite", ids)
        self.assertNotIn("nobackup>sonoff:S1uhc@during:deviceoff-1-putback-rewrite", ids)   # a clearing
        # Each named for the event its plan's step begins with (helper.phase).
        from tests.autoflash.test_plans import tasmota_table
        from tools.autoflash import plans
        from tools.autoflash.routes.espressif import helper
        plan = plans.tasmota_under_helper(b"\xe9" * 0x3000, b"\5" * plans.TASMOTA_NVS_SIZE, tasmota_table())
        events = [helper.phase(plan, each) for each in plan.steps]
        for step in fs.PUT_BACK_WRITES:
            self.assertIn(fs.STARTS_AT[step][1], events, step)
            self.assertEqual(fs.STEP_OF[step], "S1")
        self.assertEqual(events[0], fs.STARTS_AT["S1uhc"][1])   # the first of them, the safeboot's clearing
        # The first cut leaves Tasmota's safeboot whole for a hand-back, else not.
        self.assertEqual(fs.PUT_BACK_FROM["handback"][0], "R1thc")
        self.assertEqual(fs.STARTS_AT["R1tsf"], ("phase", "sonoff_rest-settings"))
        self.assertEqual(fs.NAMED_POINTS[("T2", "handback")], [{"event": "phase", "phase": "hand-back"}])
        # None on a device whose identity only its backup holds: it asks instead.
        with mock.patch.object(fs, "DEVICE", fs.kinds.SONOFF_BASICR4):
            self.assertEqual(list(fs.put_back_scenarios()), [])

    def test_a_put_back_is_cut_first_then_run_again_with_no_identity_and_no_firmware(self):
        sc = fs.Scenario(24, {"id": "x", "route": "nobackup>sonoff", "step": "T2", "fault": "deviceoff", "arg": 1,
                              "at": "handback", "putback": "handback"}, "/dev/null")
        injected, ran = [], []

        def inject(*args):
            injected.append(args)
            sc.fired = 1.0
            return True
        with mock.patch.object(sc, "inject", side_effect=inject), \
                mock.patch.object(sc, "run_tool", side_effect=lambda *a, **k: ran.append((a, k)) or 1), \
                mock.patch.object(sc, "screen_result", return_value="no report"), \
                mock.patch.object(sc, "headers_now", return_value=1), \
                mock.patch.object(sc, "again", return_value="judged") as again, \
                mock.patch.object(fs.time, "sleep"):
            self.assertEqual(sc.go_watched(), "judged")
        self.assertEqual(injected[0][-2:], fs.PUT_BACK_FROM["handback"])
        self.assertEqual(ran[0][0][0], "sonoff")
        self.assertEqual(ran[1], (("tasmota", ["--simulate-no-identity"]), {"firmware": False}))
        self.assertEqual(again.call_args.args[1], "tasmota")
        self.assertFalse(again.call_args.kwargs["firmware"])

    def test_carried_on_elsewhere_the_runs_after_are_given_no_firmware(self):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>esphome", "step": "D5", "fault": "crash", "arg": 1,
                              "at": 40, "then": fs.ELSEWHERE}, "/dev/null")
        with mock.patch.object(fs.batch_workers.Workers, "run_group", return_value=0) as call:
            sc.run_tool("esphome", firmware=False)
            sc.run_tool("esphome")
        elsewhere, here = (c.args[0] for c in call.call_args_list)
        self.assertNotIn("--firmware", elsewhere)
        self.assertEqual(here[-2:], ["--firmware", "esphome"])

    def test_carried_on_elsewhere_this_computers_records_go_first(self):
        # The crash fired, then the records taken away, then the runs after
        # with no firmware, judged from there.
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "scenario.log")
            log.write_text("the first run\n", encoding="utf-8")
            sc = fs.Scenario(24, {"id": "x", "route": "sonoff>esphome", "step": "D5", "fault": "crash", "arg": 1,
                                  "at": 40, "then": fs.ELSEWHERE}, str(log))
            sc.state = Path(tmp) / "state"
            backup = sc.state / "work/captures/devices/12-34-56-ab-cd-ef/sonoff-backup"
            backup.mkdir(parents=True)
            (backup / "flash.bin").write_bytes(b"F")
            (backup.parent / "device.json").write_text('{"ewelink_id": "1000abcdef"}', encoding="utf-8")
            run = backup.parent / "runs/1"
            run.mkdir(parents=True)
            rule = {"kind": "ufw", "device_ip": "192.0.2.50", "ports": [8088, 8089], "detail": {"name": "autoflash"}}
            (run / "autoflash-state.json").write_text(json.dumps({"inputs": {"firewall_rules": [rule]}}),
                                                      encoding="utf-8")
            (run / "run.log").write_text("", encoding="utf-8")
            (run / output.EVENTS).write_text(json.dumps({"at": 9.0, "event": "done", "step": "D5"}) + "\n",
                                             encoding="utf-8")
            sc.hold("crash", "D5", 40, 0.0).took(9.5)
            with mock.patch.object(sc, "ex") as ran:
                sc.elsewhere()
            # The crash held to its step by the records that then go.
            self.assertIn("mistimed", sc.notes)
            # The first computer's rule closed, as its own next run would.
            self.assertEqual(ran.call_args.args[:3], ("ufw", "delete", "allow"))
            self.assertEqual(sorted(sc.notes["elsewhere"]), ["12-34-56-ab-cd-ef/device.json", "12-34-56-ab-cd-ef/runs",
                                                             "12-34-56-ab-cd-ef/sonoff-backup"])
            self.assertFalse(backup.exists())
            self.assertFalse((backup.parent / "device.json").exists())
            self.assertEqual((Path(tmp) / "first-computer/12-34-56-ab-cd-ef/sonoff-backup/flash.bin").read_bytes(),
                             b"F")
            self.assertEqual(sc.elsewhere_from, len("the first run\n"))

    def test_carried_on_elsewhere_after_the_crash_and_never_otherwise(self):
        for then, elsewhere in ((fs.ELSEWHERE, True), (None, False)):
            sc = fs.Scenario(24, {"id": "x", "route": "sonoff>esphome", "step": "D5", "fault": "crash", "arg": 1,
                                  "at": 40, **({"then": then} if then else {})}, "/dev/null")

            def fired(*args, **kwargs):
                sc.fired = 1.0
            with mock.patch.object(sc, "inject", side_effect=fired), \
                    mock.patch.object(sc, "run_tool", return_value=1), \
                    mock.patch.object(sc, "screen_result", return_value="no report"), \
                    mock.patch.object(sc, "elsewhere") as taken, \
                    mock.patch.object(sc, "again", return_value="judged") as again, \
                    mock.patch.object(fs.time, "sleep"):
                self.assertEqual(sc.go_watched(), "judged")
            self.assertEqual(taken.called, elsewhere)
            self.assertEqual(again.call_args.kwargs.get("firmware", True), not elsewhere)

    def test_a_move_carried_on_elsewhere_is_run_on_to_where_it_must_end(self):
        sc = fs.Scenario(24, {"id": "x", "route": "esphome>sonoff", "step": "D5", "fault": "crash", "arg": 1,
                              "at": 40, "then": fs.ELSEWHERE}, "/dev/null")

        def fired(*args, **kwargs):
            sc.fired = 1.0
        with mock.patch.object(fs, "DEVICE", kinds.SONOFF_BASICR4), mock.patch.object(sc, "inject", side_effect=fired), \
                mock.patch.object(sc, "run_tool", return_value=1), \
                mock.patch.object(sc, "screen_result", return_value="no report"), \
                mock.patch.object(sc, "elsewhere"), mock.patch.object(sc, "again", return_value="judged") as again, \
                mock.patch.object(fs.time, "sleep"):
            sc.go_watched()
        self.assertEqual(again.call_args.args[1], "esphome")

    def test_a_move_that_must_ask_is_judged_once_it_has_never_given_its_pass(self):
        # Its pass was given here, before its device and where its fault landed were looked at.
        asks = ("--- a run\n--- carried on\nSonoff's own records are only in its backup, on the computer\n"
                f"that first converted it.\n{fs.UNATTENDED_STOP}\n")
        for said, given in ((asks, (None, True)), ("--- a run\n--- carried on\nStopped\n", ("FAIL-NOT-ASKED", False))):
            with tempfile.TemporaryDirectory() as tmp:
                log = Path(tmp, "scenario.log")
                log.write_text(said, encoding="utf-8")
                sc = fs.Scenario(24, {"id": "x", "route": "esphome>sonoff", "step": "R1", "fault": "crash", "arg": 1,
                                      "at": 40, "then": fs.ELSEWHERE}, str(log))
                with mock.patch.object(fs, "DEVICE", kinds.SONOFF_BASICR4), \
                        mock.patch.object(sc, "inject", side_effect=lambda *_, sc=sc: setattr(sc, "fired", 1.0)), \
                        mock.patch.object(sc, "run_tool", return_value=1), \
                        mock.patch.object(sc, "screen_result", return_value="Stopped"), \
                        mock.patch.object(sc, "elsewhere"), mock.patch.object(sc, "finish") as finish, \
                        mock.patch.object(fs.time, "sleep"):
                    sc.go_watched()
            with self.subTest(given=given):
                self.assertEqual((finish.call_args.args[1], finish.call_args.kwargs["asked"]), given)

    def test_the_advice_beside_a_question_is_followed_though_the_screen_lost_it(self):
        # sonoff>esphome:C2:cancel-switch: eWeLink showed the device offline after
        # its update was cut off, the run said to switch it off and on beside
        # "What now", and stopped there - its last screen without the advice.
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "scenario.log")
            log.write_text("--- --instance=4\n Stage 2 - Discovering the device - Stopped\n"
                           " Stopped as asked. Run this again to carry on.\n", encoding="utf-8")
            runs = Path(tmp, "state/work/captures/devices/unidentified/runs/20261103-041854")
            runs.mkdir(parents=True)
            (runs / "run.log").write_text(
                "=== run started ===\n[04:20:00] earlier: switch it off and on\n=== run ended ===\n"
                "=== run started ===\n[04:21:45]     - 'S60' (S60TPG): eWeLink shows it offline - check it is\n"
                "[04:21:45]     switched on. If it is, switch the device off and on: after an update cut off\n"
                "[04:21:45]     What now\n", encoding="utf-8")
            sc = fs.Scenario(24, {"id": "x", "route": "sonoff>esphome", "step": "C2", "fault": "cancel",
                                  "arg": "switch", "at": 40}, str(log))
            sc.state = Path(tmp, "state")
            said = sc.last_said()
        self.assertIn("switch the device off and on", said)
        self.assertNotIn("earlier", said)   # the last run's, not one before it

    def test_a_legacy_tree_is_run_by_its_own_driver(self):
        # unattended-test.sh --code: a release from before the reorganisation
        # keeps its driver, and the tool it starts, directly in tools/.
        import re
        import subprocess
        script = (fs.REPO / "tools/espressif/emulator/unattended-test.sh").read_text(encoding="utf-8")
        choice = re.search(r"^driver=.*\n.*\|\| driver=.*\n", script, re.M).group(0)
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp, "work")
            (work / "tools/repo").mkdir(parents=True)
            (work / "tools/unattended_run.py").touch()
            for tree, driver in (("old", "tools/unattended_run.py"), ("new", "tools/repo/unattended_run.py")):
                if tree == "new":
                    (work / driver).touch()
                chosen = subprocess.run(["bash", "-c", choice + 'echo "$driver"'], env={"STATE": tmp},
                                        capture_output=True, text=True, check=True).stdout.strip()
                self.assertEqual(chosen, driver, tree)

    def test_a_run_is_given_the_ewelink_account_and_nothing_else_from_env(self):
        # Seen: a token kept in .env for something else reached the run, which
        # refused the name, and every real-cloud scenario after was NOT-FIRED.
        import re
        import subprocess
        script = (fs.REPO / "tools/espressif/emulator/unattended-test.sh").read_text(encoding="utf-8")
        given = re.search(r"^ *grep .*\"\$ROOT/\.env\"", script, re.M).group(0)
        with tempfile.TemporaryDirectory() as root:
            Path(root, ".env").write_text(
                "EWELINK_EMAIL=someone@example.com\nexport EWELINK_PASSWORD=x\nAUTOFLASH_WIFI_PASSWORD=y\n"
                "AUTOFLASH_BACKUP_KEY=z\nOTHER_TOKEN=t\n", encoding="utf-8")
            out = subprocess.run(["bash", "-c", given], env={"ROOT": root},
                                 capture_output=True, text=True).stdout
        self.assertEqual(out, "EWELINK_EMAIL=someone@example.com\nexport EWELINK_PASSWORD=x\n")

    def test_a_legacy_tree_goes_in_only_once_the_stub_has_started_from_this_checkout(self):
        # Swapped in as the emulator started, a release from before the
        # reorganisation took away what the stub reads the device with: no stub,
        # and every 2.0.2 run stopped at "Connection refused".
        script = (fs.REPO / "tools/espressif/emulator/unattended-test.sh").read_text(encoding="utf-8")
        self.assertLess(script.index("tmux has-session"), script.index('"$code/" "$STATE/work/"'))

    @unittest.skipUnless(all(fs.subprocess.run(["git", "-C", str(fs.REPO), "rev-parse", "-q", "--verify",
                                                f"refs/tags/{tag}"], capture_output=True).returncode == 0
                             for tag in fs.LEGACY_STARTS), "no release tags in this checkout")
    def test_each_legacy_release_takes_its_patch(self):
        # The reorganisation moved 1.2.0's patch to tools/ewelink/, which 1.2.0
        # never had: every 1.2.0 scenario was a HARNESS-ERROR.
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fs, "LEGACY", Path(tmp)):
            for tag in fs.LEGACY_STARTS:
                with self.subTest(tag=tag):
                    fs.legacy_tree(tag)

    def test_a_person_whose_docker_calls_fail_ends_and_the_scenario_raises_it_not_judging_the_device(self):
        import subprocess
        import threading
        for failure in (subprocess.TimeoutExpired(["docker", "exec", "x", "cat"], 60),
                        fs.emulator_harness.DockerSilent("no answer")):
            with self.subTest(failure=failure):
                sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "D4", "fault": "cancel",
                                      "arg": "new", "at": 40}, "/dev/null")
                sc.started = 0
                with mock.patch.object(sc, "ex", side_effect=failure):
                    sc.person(threading.Event())   # ends, with no traceback of its thread's
                self.assertIsInstance(sc.silence.error, fs.emulator_harness.DockerSilent)
                with self.assertRaises(fs.emulator_harness.DockerSilent):
                    sc.silence.raise_if()

    def test_a_person_that_fails_otherwise_is_kept_for_the_scenario_not_lost(self):
        import threading
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "D4", "fault": "cancel",
                              "arg": "new", "at": 40}, "/dev/null")
        bug = KeyError("a bug")
        with mock.patch.object(sc, "ex", side_effect=bug):
            sc.person(threading.Event())   # ends, with no traceback of its thread's
        self.assertIs(sc.silence.error, bug)
        with self.assertRaises(KeyError):
            sc.silence.raise_if()

    def test_a_scenario_whose_person_met_a_silent_docker_raises_at_its_end_after_its_clean_up(self):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "D4", "fault": "cancel",
                              "arg": "new", "at": 40}, "/dev/null")
        sc.silence.error = fs.emulator_harness.DockerSilent("the person's join was never delivered")
        released = []
        with mock.patch.object(fs, "DeviceMonitor"), mock.patch.object(fs, "MemoryWatch"), \
                mock.patch.object(fs, "starts_online", return_value=False), mock.patch.object(sc, "person"), \
                mock.patch.object(sc, "go_watched", return_value={"verdict": "PASS"}), \
                mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release", side_effect=released.append), \
                mock.patch.object(fs.Path, "exists", return_value=False), \
                self.assertRaises(fs.emulator_harness.DockerSilent):
            sc.go()
        self.assertEqual(released, [24], "cleaned up first")

    def test_a_scenario_whose_work_raised_leaves_no_person_running(self):
        # The person (a thread) is told it is over and waited for, so it acts in no later scenario.
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "D4", "fault": "cancel",
                              "arg": "new", "at": 40}, "/dev/null")
        with mock.patch.object(fs, "DeviceMonitor"), mock.patch.object(fs, "MemoryWatch"), \
                mock.patch.object(fs, "starts_online", return_value=False), \
                mock.patch.object(sc, "person", side_effect=lambda stop: stop.wait(30)), \
                mock.patch.object(sc, "go_watched", side_effect=KeyError("a step failed")), \
                mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release"), \
                mock.patch.object(fs.Path, "exists", return_value=False), \
                self.assertRaises(KeyError):
            sc.go()
        self.assertFalse(sc.person_thread.is_alive())

    def test_a_scenario_whose_memory_watch_cannot_start_has_no_person_to_leave_running_and_is_cleaned_up(self):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "D4", "fault": "cancel",
                              "arg": "new", "at": 40}, "/dev/null")
        released = []
        with mock.patch.object(fs, "DeviceMonitor"), mock.patch.object(fs, "starts_online", return_value=False), \
                mock.patch.object(fs, "MemoryWatch", side_effect=OSError("no /proc")), \
                mock.patch.object(sc, "person", side_effect=lambda stop: stop.wait(30)) as person, \
                mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release", side_effect=released.append), \
                mock.patch.object(fs.Path, "exists", return_value=False), \
                self.assertRaises(OSError):
            sc.go()
        person.assert_not_called()
        self.assertFalse(sc.person_thread.is_alive())
        self.assertEqual(released, [24])

    def test_a_scenario_whose_work_raised_keeps_the_persons_own_error_in_its_notes_and_log(self):
        # The work's error is the one raised (and the verdict's); the person's is not lost with it.
        said = []
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "D4", "fault": "cancel",
                              "arg": "new", "at": 40}, "/dev/null")

        def person(stop):
            sc.silence.watching(lambda: (_ for _ in ()).throw(fs.emulator_harness.DockerSilent("no answer")))
        with mock.patch.object(fs, "DeviceMonitor"), mock.patch.object(fs, "MemoryWatch"), \
                mock.patch.object(fs, "starts_online", return_value=False), mock.patch.object(sc, "person", person), \
                mock.patch.object(sc, "say", side_effect=said.append), \
                mock.patch.object(sc, "go_watched", side_effect=KeyError("a step failed")), \
                mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release"), \
                mock.patch.object(fs.Path, "exists", return_value=False), \
                self.assertRaises(KeyError):
            sc.go()
        self.assertIn("no answer", sc.notes["helper_error"])
        self.assertTrue(any("no answer" in line for line in said))

    def test_the_person_carries_on_when_a_run_log_moves_as_it_looks(self):
        # Seen on a VM: the tool moved a run from unidentified/ under its
        # device's MAC between the person's listing and its look at the log,
        # and the person's thread died with FileNotFoundError.
        import threading
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "D4", "fault": "cancel",
                              "arg": "new", "at": 40}, "/dev/null")
        sc.started = 0
        stop = threading.Event()
        moved = Path(tempfile.gettempdir()) / "no-such-run" / "run.log"

        def logs(state):
            stop.set()  # one look, then stop
            return [(1.0, moved, "a run")]
        with mock.patch.object(sc, "ex", return_value=mock.Mock(stdout="", returncode=1)), \
                mock.patch.object(fs, "run_logs", side_effect=logs):
            sc.person(stop)

    def scenario(self, fault="outage", arg=60):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "D4", "fault": fault,
                              "arg": arg, "at": 40}, "/dev/null")
        sc.starts = containers("a")   # its emulator up, no Docker asked
        return sc

    def test_a_router_switch_not_taken_is_noted_and_one_taken_is_not(self):
        sc = self.scenario()
        with mock.patch.object(sc, "ex", return_value=mock.Mock(returncode=0)) as ex:
            sc.router("off")
        ex.assert_called_once_with(fs.DEVICE_CMD, "router", "off", timeout=60)
        self.assertNotIn("not_applied", sc.notes)
        with mock.patch.object(sc, "ex", return_value=mock.Mock(returncode=1)):
            sc.router("off")
        self.assertEqual(sc.notes["not_applied"], [f"{fs.DEVICE_CMD} router off"])

    LOG = Path("captures/devices/12-34-56-ab-cd-ef/runs/1/run.log")

    def test_two_ctrl_c_apart_are_two_the_run_saw_since_the_fault(self):
        pressed = f"[10:00:00] {output.CTRL_C_LOGGED}\n"
        for arg, before, now, seen in (("once", 1, 1, False), ("once", 1, 2, True), ("apart", 1, 2, False),
                                       ("apart", 1, 3, True)):
            sc = self.scenario("ctrlc", arg)
            sc.carried = {fs.fault_verdicts.filed_as(self.LOG): len(pressed * before)}   # from the saved device's prep
            logs = [(1.0, self.LOG, pressed * now)]
            with self.subTest(arg=arg, now=now), mock.patch.object(fs, "run_logs", return_value=logs):
                self.assertEqual(sc.ctrl_c_seen(), seen)

    def test_a_run_that_obeyed_neither_of_two_ctrl_c_is_noted_whatever_came_after(self):
        pressed = f"[10:00:00] {output.CTRL_C_LOGGED}\n"
        for before, log, ignored in (("", f"{fs.RUN_STARTED}\n{pressed * 2}", True),
                                     ("", f"{fs.RUN_STARTED}\n{pressed * 2}{fs.RUN_STARTED}\nConverted", True),
                                     (f"{pressed * 2}", f"{fs.RUN_STARTED}\nConverted", False),   # prep's own
                                     (pressed, f"{fs.RUN_STARTED}\n{pressed}", False)):
            sc, log = self.scenario("cancel", "continue"), before + log
            sc.carried = {fs.fault_verdicts.filed_as(self.LOG): len(before)}
            with self.subTest(ignored=ignored), mock.patch.object(fs, "run_logs", return_value=[(1.0, self.LOG, log)]):
                sc.note_ctrl_c()
                self.assertEqual("ctrl_c_ignored" in sc.notes, ignored)

    def test_a_second_run_is_given_the_emulators_address_as_the_first_is(self):
        """A comment part way along its line had swallowed the setting."""
        sc = self.scenario("second", "run")
        sc.target = "tasmota"
        refused = mock.Mock(returncode=2, stdout="another run is converting this device", stderr="")
        with mock.patch.object(fs, "sh", return_value=refused) as sh:
            sc.fault("second", "run", 0, None)
        given = sh.call_args.args
        self.assertTrue(sc.notes["second_refused"])
        for setting in ("AUTOFLASH_EMU_SUITE", f"AUTOFLASH_EMULATOR_URL=http://localhost:{8080 + sc.n}"):
            self.assertEqual(given[given.index(setting) - 1], "-e")

    def test_each_fault_that_cannot_start_is_noted(self):
        # Those begun here, or not ended; the others' first moment is the watch's (FirstMomentTests).
        for fault, arg in (("deviceoff", 0), ("outage", 0), ("diskfull", "1"), ("token", "login"), ("seven", "times")):
            with self.subTest(fault=fault):
                sc = self.scenario(fault, arg)
                sc.current_run = mock.Mock(return_value="] D1 done")
                with mock.patch.object(sc, "ex", return_value=mock.Mock(returncode=1, stdout="", stderr="")), \
                        mock.patch.object(sc, "watch", return_value={"state": "missed", "found": []}), \
                        mock.patch.object(fs.time, "sleep"):
                    sc.fault(fault, arg, 0, None)
                self.assertTrue(sc.notes.get("not_applied"))

    def test_a_cancel_that_came_as_the_run_finished_leaves_its_firmware_the_one_to_end_on(self):
        # Seen at K1, a tenth of a second long: the run converted the device to
        # Tasmota as it was cancelled, no run followed for ESPHome, and the
        # device's Tasmota name was taken for a wrong one.
        sc = self.scenario("cancel", "switch")
        sc.target = "tasmota"
        with mock.patch.object(sc, "run_tool") as runs, mock.patch.object(sc, "finish"):
            sc.again([(0, "Converted")], "esphome", [])
        runs.assert_not_called()
        self.assertEqual(sc.target_final, "tasmota")
        with mock.patch.object(sc, "run_tool", return_value=0), mock.patch.object(sc, "finish"), \
                mock.patch.object(sc, "screen_result", return_value="Converted"), \
                mock.patch.object(sc, "last_said", return_value=""), mock.patch.object(fs.Path, "read_text", return_value=""):
            sc.again([(1, "Cancelled")], "esphome", [])
        self.assertEqual(sc.target_final, "esphome")

    def test_an_earlier_releases_run_this_checkout_does_not_carry_on_is_started_again_with_new(self):
        # Gone through the interim Tasmota (helper.EARLIER_RUN): run again
        # with --new, as it says, which takes the device on from where it is.
        from tools.autoflash.routes.espressif.helper import EARLIER_RUN
        sc = self.scenario("legacy", "v2.0.2")
        sc.target = "tasmota"
        logs = iter([f"--- FAILED: {EARLIER_RUN}.", "--- Converted"])
        with mock.patch.object(sc, "run_tool", return_value=0) as runs, mock.patch.object(sc, "finish"), \
                mock.patch.object(sc, "screen_result", side_effect=["Stopped at stage", "Converted"]), \
                mock.patch.object(sc, "last_said", return_value=""), \
                mock.patch.object(fs.Path, "read_text", side_effect=lambda **_: next(logs)):
            sc.again([(1, "Stopped at stage")], "tasmota", [])
        self.assertEqual([call.args[1] for call in runs.call_args_list], [[], ["--new"]])
        self.assertTrue(sc.notes["earlier_run_new"])

    def test_the_second_sign_in_goes_where_the_run_does(self):
        for stub_cloud, expected in ((True, True), (False, False)):
            with self.subTest(stub_cloud=stub_cloud):
                sc = self.scenario("token", "login")
                sc.current_run = mock.Mock(return_value="] D1 done")
                with mock.patch.object(fs, "STUB_CLOUD", stub_cloud), \
                        mock.patch.object(sc, "ex", return_value=mock.Mock(returncode=0, stdout="logged in again", stderr="")) as ex, \
                        mock.patch.object(fs.time, "sleep"):
                    sc.fault("token", "login", 0, None)
                command = ex.call_args.args[-1]
                self.assertEqual("AUTOFLASH_EWELINK_API_BASE=https://apia.autoflash-stub.test" in command, expected)
                self.assertEqual("SSL_CERT_FILE=/run/autoflash-emu/stub-ca-bundle.pem" in command, expected)

    def monitor(self, tmp, text=""):
        sc = self.scenario()
        sc.state = Path(tmp)
        (Path(tmp) / "logs").mkdir()
        (Path(tmp) / "logs/uart.log").write_text("", encoding="utf-8")
        (Path(tmp) / "work/captures").mkdir(parents=True)
        monitor = fs.DeviceMonitor(sc)
        monitor.run_text = mock.Mock(return_value=text)
        return monitor

    def holding(self, monitor, connections=(), **kwargs):
        with mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release"), \
                mock.patch.object(fs, "cloud_connections", return_value=set(connections)), \
                mock.patch.object(monitor.sc, "say"):
            return monitor.hold("test", **kwargs)

    def turn_file_after(self, seconds, connections=(), before=()):
        """Whether a waiting run's turn file is there `seconds` into a device's turn."""
        with tempfile.TemporaryDirectory() as tmp:
            monitor = self.monitor(tmp)
            monitor.turn_file().touch()
            clock = [1000.0]
            monitor.stop = mock.Mock(is_set=mock.Mock(side_effect=lambda: clock[0] > 1000 + seconds))
            monitor.stop.wait = mock.Mock(side_effect=lambda _: clock.__setitem__(0, clock[0] + 1))
            looks = [set(before)]

            def cloud_connections(_n, quick=False):
                return looks.pop() if looks else {*before, *connections}
            with mock.patch.object(fs.time, "time", side_effect=lambda: clock[0]), \
                    mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release"), \
                    mock.patch.object(fs, "cloud_connections", side_effect=cloud_connections), \
                    mock.patch.object(monitor.sc, "say"):
                monitor.hold("test")
            return monitor.turn_file().exists()

    def test_a_run_signs_in_only_once_the_device_is_back_at_ewelink(self):
        # Seen against the real cloud: a run let in at the start of its turn sent
        # its command down the last device's connection, and its device never asked.
        session = ("192.0.2.80", "50280", "443")
        self.assertTrue(self.turn_file_after(5))
        self.assertTrue(self.turn_file_after(fs.SIGNED_ON_AFTER - 1, [session]))
        self.assertFalse(self.turn_file_after(fs.SIGNED_ON_AFTER + 1, [session]))

    def test_a_run_waits_out_a_session_that_may_drop_again(self):
        # Seen on the real cloud: sessions dropped 12 s after they opened, and a
        # run let in at 10 s found its device offline at eWeLink and stopped.
        self.assertTrue(self.turn_file_after(12, [("192.0.2.81", "2", "443")]))
        # Nor does the first connection, to find its server, which lasts 2 s.
        dispatch = ("192.0.2.80", "1", "443")
        self.assertNotIn("device back", " ".join(self.said_in_a_turn([{dispatch}, {dispatch}, set(), set(), set(), set()])))

    def test_a_connection_from_before_the_turn_is_not_the_device_back(self):
        old = ("192.0.2.80", "50280", "443")
        self.assertTrue(self.turn_file_after(fs.SIGNED_ON_AFTER + 1, before=[old]))

    def test_a_device_that_never_gets_back_does_not_keep_the_run_waiting(self):
        self.assertTrue(self.turn_file_after(fs.DEVICE_BACK_AT_MOST - 1))
        self.assertFalse(self.turn_file_after(fs.DEVICE_BACK_AT_MOST + 1))

    def said_waiting(self, waited, got=True):
        """What a run says when a turn takes `waited` seconds to come."""
        clock = [1000.0]

        def acquire(*_):
            clock[0] += waited
            return got
        sc = mock.Mock(n=1)
        with mock.patch.object(fs.time, "time", side_effect=lambda: clock[0]), \
                mock.patch.object(fs.CLOUD, "acquire", side_effect=acquire):
            self.assertEqual(fs.wait_for_turn(sc, fs.CLOUD.FRESH, lambda: False), got)
        return [call.args[0] for call in sc.say.call_args_list]

    def test_a_run_that_waited_for_its_turn_says_how_long(self):
        # A run past its sign-in keeps its time limits while it waits, so a
        # NOT-FIRED could be the queue's doing with nothing to show it.
        self.assertEqual(self.said_waiting(95), ["CLOUD: waited 95s for a turn"])

    def test_a_turn_with_no_queue_or_never_given_says_nothing(self):
        self.assertEqual(self.said_waiting(0), [])
        self.assertEqual(self.said_waiting(95, got=False), [])

    def turn_length(self, texts, fetching=lambda second: False):
        """How long a device's turn lasts, connected from its start, its run's log
        at each second being `texts(second)`, and what it said."""
        session = ("192.0.2.81", "2", "443")
        self.quick_looks = []   # whether each look at whether the device fetches was a quick one
        with tempfile.TemporaryDirectory() as tmp:
            monitor = self.monitor(tmp)
            said = []
            monitor.sc.say = said.append
            clock = [1000.0]
            monitor.run_text = mock.Mock(side_effect=lambda: texts(clock[0] - 1000))
            monitor.stop = mock.Mock(is_set=mock.Mock(return_value=False))
            monitor.stop.wait = mock.Mock(side_effect=lambda _: clock.__setitem__(0, clock[0] + 0.5))
            first = iter([set()])
            with mock.patch.object(fs.time, "time", side_effect=lambda: clock[0]), \
                    mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release"), \
                    mock.patch.object(fs, "device_fetching",
                                      side_effect=lambda _n, quick=False: self.quick_looks.append(quick) or fetching(clock[0] - 1000)), \
                    mock.patch.object(fs, "cloud_connections",
                                      side_effect=lambda _n, quick=False: next(first, {session})):
                monitor.hold("test")
        return clock[0] - 1000, said

    def test_a_turn_ends_when_a_sent_command_brought_nothing(self):
        # Seen on the real cloud: 3 minutes of a turn, its device back on eWeLink
        # after a power cut, with its command lost and eWeLink not passing it on.
        length, said = self.turn_length(lambda _: "[12:00:00] C2  Stock to recovery bridge")
        self.assertEqual(length, fs.SIGNED_ON_AFTER + fs.TURN_IDLE)
        self.assertIn(f"CLOUD: nothing fetched for {fs.TURN_IDLE:.0f}s; the turn is free", said)

    def test_a_command_an_earlier_run_sent_does_not_end_a_later_runs_turn(self):
        # Seen: a run cancelled after its send, then one with --new whose turn to
        # find the device ended a minute in, its device cut off as it was looked up.
        earlier = "=== run started\n[12:00:00] C2  Stock to recovery bridge\n=== run ended ===\n"
        length, said = self.turn_length(lambda _: earlier + "=== run started\n[12:05:00] A1  Pair the device\n")
        self.assertEqual(length, fs.HOLD_AT_MOST)
        self.assertFalse([line for line in said if "nothing fetched" in line])

    def test_a_turn_stays_while_nothing_has_been_sent(self):
        length, said = self.turn_length(lambda _: "[12:00:00] A1  Pair the device in eWeLink")
        self.assertEqual(length, fs.HOLD_AT_MOST)
        self.assertFalse([line for line in said if "nothing fetched" in line])

    def test_a_turn_is_kept_while_it_is_not_known_whether_the_device_fetches_but_not_for_a_whole_outage(self):
        # Docker not saying (device_fetching is None): the turn is kept, as for a device
        # fetching, for TURN_IDLE of it in a row, then freed and said so.
        length, said = self.turn_length(lambda _: "[12:00:00] C2  Stock", fetching=lambda second: None)
        self.assertAlmostEqual(length, fs.SIGNED_ON_AFTER + fs.TURN_IDLE, delta=2)
        self.assertLess(length, fs.HOLD_AT_MOST)
        self.assertIn(f"CLOUD: not known for {fs.TURN_IDLE:.0f}s whether the device fetches; taken for idle", said)

    def test_a_blip_of_not_knowing_does_not_free_the_turn_of_a_device_that_fetches(self):
        length, said = self.turn_length(
            lambda _: "[12:00:00] C2  Stock",
            fetching=lambda second: None if 30 <= second < 60 else second < 100)
        self.assertAlmostEqual(length, 100 + fs.TURN_IDLE, delta=1.5)
        self.assertFalse([line for line in said if "not known" in line])

    def test_a_turn_stays_while_the_device_fetches(self):
        length, _ = self.turn_length(lambda _: "[12:00:00] C2  Stock", fetching=lambda second: second < 100)
        self.assertAlmostEqual(length, 100 + fs.TURN_IDLE, delta=1.5)

    def test_sending_again_gives_the_device_as_long_again(self):
        def texts(second):
            return "[12:00:00] C2  Stock\n" + ("    Sending the installer again\n" if second >= 50 else "")
        length, _ = self.turn_length(texts)
        self.assertAlmostEqual(length, 50 + fs.TURN_IDLE, delta=1.5)

    def test_a_turn_looks_at_its_device_with_quick_reads_only(self):
        self.turn_length(lambda _: "[12:00:00] C2  Stock to recovery bridge")
        self.assertTrue(self.quick_looks and all(self.quick_looks))

    def said_in_a_turn(self, looks, limit=fs.HOLD_AT_MOST):
        """What a turn says, the device's connections at each second being `looks`."""
        with tempfile.TemporaryDirectory() as tmp:
            monitor = self.monitor(tmp)
            said = []
            monitor.sc.say = said.append
            clock = [1000.0]
            monitor.stop = mock.Mock(is_set=mock.Mock(side_effect=lambda: clock[0] >= 1000 + len(looks)))
            monitor.stop.wait = mock.Mock(side_effect=lambda _: clock.__setitem__(0, clock[0] + 1))
            looked = iter([set(), *looks])  # the first, from before its way out opens
            with mock.patch.object(fs.time, "time", side_effect=lambda: clock[0]), \
                    mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release"), \
                    mock.patch.object(fs, "cloud_connections", side_effect=lambda _n, quick=False: next(looked)):
                monitor.hold("test", limit=limit)
        return [line.removeprefix("CLOUD: ") for line in said if "turn " not in line]

    def test_a_device_dropped_as_it_connects_can_be_told_from_one_that_never_tried(self):
        server, session = ("192.0.2.80", "1", "443"), ("192.0.2.81", "2", "443")
        looks = [set(), {server}, {server}, {session}, set(), set()]
        self.assertEqual(self.said_in_a_turn(looks), [
            "device connected to 192.0.2.80", "device connected to 192.0.2.81",
            "device's connection to 192.0.2.80 closed", "device's connection to 192.0.2.81 closed"])

    def test_a_turn_says_when_the_device_is_back_and_when_it_never_was(self):
        session = ("192.0.2.81", "2", "443")
        back = self.said_in_a_turn([set(), *[{session}] * (int(fs.SIGNED_ON_AFTER) + 1)])
        self.assertEqual(back, ["device connected to 192.0.2.81", f"device back after {int(fs.SIGNED_ON_AFTER) + 1}s"])
        never = self.said_in_a_turn([set()] * (int(fs.DEVICE_BACK_AT_MOST) + 2))
        self.assertEqual(never, [f"device not back after {int(fs.DEVICE_BACK_AT_MOST)}s; the run goes on"])

    def test_a_connection_after_the_device_is_back_is_still_said(self):
        session, later = ("192.0.2.81", "2", "443"), ("192.0.2.82", "3", "443")
        looks = [*[{session}] * (int(fs.SIGNED_ON_AFTER) + 1), {later}]
        said = self.said_in_a_turn(looks)
        self.assertIn("device connected to 192.0.2.82", said)
        self.assertIn("device's connection to 192.0.2.81 closed", said)

    def test_a_sign_in_no_device_needs_does_not_wait_for_the_device(self):
        with tempfile.TemporaryDirectory() as tmp:
            monitor = self.monitor(tmp)
            monitor.turn_file().touch()
            monitor.stop = mock.Mock(is_set=mock.Mock(side_effect=[False, True]))
            self.holding(monitor, limit=fs.SIGN_IN_TURN)
            self.assertFalse(monitor.turn_file().exists())

    def test_only_the_devices_own_way_to_the_internet_counts_as_a_connection(self):
        table = "\n".join((
            "ipv4 2 tcp 6 431947 ESTABLISHED src=192.168.60.50 dst=192.0.2.80 sport=1 dport=443 "
            "src=192.0.2.80 dst=198.18.60.2 sport=443 dport=1 [ASSURED] mark=0 zone=0 use=2",
            "ipv4 2 tcp 6 9 CLOSE src=192.168.60.50 dst=203.0.113.5 sport=2 dport=443 "
            "src=203.0.113.5 dst=198.18.60.2 sport=443 dport=2 [ASSURED] mark=0 zone=0 use=2",
            "ipv4 2 tcp 6 431947 ESTABLISHED src=198.18.60.2 dst=203.0.113.6 sport=3 dport=443 "
            "src=203.0.113.6 dst=198.18.60.2 sport=443 dport=3 [ASSURED] mark=0 zone=0 use=2",
            "ipv4 2 tcp 6 431947 ESTABLISHED src=192.168.60.50 dst=192.168.60.1 sport=4 dport=8088 "
            "src=192.168.60.1 dst=192.168.60.50 sport=8088 dport=4 [ASSURED] mark=0 zone=0 use=2",
            "ipv4 2 udp 17 29 src=192.168.60.50 dst=192.0.2.81 sport=5 dport=53",
        ))
        with mock.patch.object(fs.emulator_harness, "docker", return_value=mock.Mock(stdout=table, returncode=0, stderr="")), \
                mock.patch.object(fs, "device_addresses", return_value=["192.168.60.50"]):
            connections = fs.cloud_connections(1)
        self.assertEqual(connections, {("192.0.2.80", "1", "443")})

    def test_connections_are_read_over_netlink_where_the_kernel_has_no_proc_file(self):
        # Ubuntu's kernels are built without /proc/net/nf_conntrack: read as it
        # was, every device looked unconnected, and was switched off and on.
        table = "ipv4     2 tcp      6 300 ESTABLISHED src=192.168.60.50 dst=192.0.2.80 sport=1 dport=443"
        missing = mock.Mock(returncode=1, stdout="", stderr="cat: /proc/net/nf_conntrack: No such file or directory")
        with mock.patch.object(fs.emulator_harness, "docker", return_value=missing), \
                mock.patch.object(fs.subprocess, "run", return_value=mock.Mock(returncode=0, stdout=table)) as run:
            self.assertEqual(fs.conntrack("autoflash-emu-1"), table)
        self.assertEqual(run.call_args.args[0], ["docker", "exec", "-i", "autoflash-emu-1", "python3", "-"])
        self.assertEqual(run.call_args.kwargs["input"], fs.CONNTRACK_DUMP.read_text(encoding="utf-8"))
        with mock.patch.object(fs.emulator_harness, "docker", return_value=missing), \
                mock.patch.object(fs.subprocess, "run", return_value=mock.Mock(returncode=1, stdout="")), \
                mock.patch.object(fs, "device_addresses", return_value=["192.168.60.50"]):
            self.assertIsNone(fs.conntrack("autoflash-emu-1"))
            self.assertIsNone(fs.cloud_connections(1))   # unreadable, not "none"
        # An emulator still starting has no connections: not unreadable.
        # Nor one gone, in any of Docker's words for it (emulator_harness.not_there).
        for said in ("Error response from daemon: container abc is not running",
                     "Error response from daemon: Container abc is not running",
                     "Error response from daemon: No such container: abc", "error: no such object: abc"):
            not_up = mock.Mock(returncode=1, stdout="", stderr=said)
            with self.subTest(said=said), mock.patch.object(fs.emulator_harness, "docker", return_value=not_up), \
                    mock.patch.object(fs.subprocess, "run") as run:
                self.assertEqual(fs.conntrack("autoflash-emu-1"), "")
            run.assert_not_called()
        # Docker not answering, or the netlink read not in time: unreadable, never "none".
        with mock.patch.object(fs.emulator_harness, "docker", return_value=None):
            self.assertIsNone(fs.conntrack("autoflash-emu-1"))
        with mock.patch.object(fs.emulator_harness, "docker", return_value=missing), \
                mock.patch.object(fs.subprocess, "run", side_effect=fs.subprocess.TimeoutExpired("docker", 1)):
            self.assertIsNone(fs.conntrack("autoflash-emu-1"))

    def test_a_turn_ends_once_a_step_after_c2_is_under_way(self):
        for step, ends in (("C3", True), ("C3fb", True), ("D1", True), ("A2", False), ("C2", False)):
            with self.subTest(step=step), tempfile.TemporaryDirectory() as tmp:
                monitor = self.monitor(tmp)
                later = f"[12:00:00] {step}  Something\n"
                monitor.run_text = mock.Mock(side_effect=["", "", later, later, later])
                monitor.stop = mock.Mock(is_set=mock.Mock(side_effect=[False, True]))
                monitor.intents = mock.Mock(return_value=None)
                self.holding(monitor)
                self.assertEqual(monitor.stop.wait.called, not ends)  # held on, waiting a moment

    def command_turn(self, done_at=None, asked_again_at=None, text="[12:00:00] C2  Stock\n", back_at=0, absent=None):
        """A command's turn (TURNS_FOR), its device connected from `back_at` s
        into it: how long it lasted, whether a run's turn file was there at its
        end, and what it said. The run says it is done at `done_at`, and asks
        again at `asked_again_at`. `absent`: given, a list the seconds into the
        turn the suite said the device was away (TURN_ABSENT_FILE) go into."""
        session = ("192.0.2.81", "2", "443")
        with tempfile.TemporaryDirectory() as tmp:
            monitor = self.monitor(tmp, text=text)
            monitor.turn_done_file().write_text("done", encoding="utf-8")   # an earlier turn's
            monitor.turn_file().write_text("command", encoding="utf-8")
            said = []
            monitor.sc.say = said.append
            clock = [1000.0]

            def wait(_):
                clock[0] += 0.5
                if absent is not None and (Path(tmp) / "work" / fs.TURN_ABSENT_FILE).exists():
                    absent.append(clock[0] - 1000)
                if clock[0] - 1000 == done_at:
                    monitor.turn_done_file().write_text("done", encoding="utf-8")
                if clock[0] - 1000 == asked_again_at:
                    monitor.turn_file().write_text("command", encoding="utf-8")
            monitor.stop = mock.Mock(is_set=mock.Mock(return_value=False), wait=mock.Mock(side_effect=wait))
            first = iter([set()])
            with mock.patch.object(fs.time, "time", side_effect=lambda: clock[0]), \
                    mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "release"), \
                    mock.patch.object(fs, "device_fetching", return_value=False), \
                    mock.patch.object(fs, "cloud_connections",
                                      side_effect=lambda _n, quick=False: next(first, {session} if clock[0] - 1000 >= back_at
                                                                  else set())):
                monitor.hold("a command", **fs.TURNS_FOR["command"][2])
            return clock[0] - 1000, monitor.turn_file().exists(), said

    def test_a_commands_turn_ends_once_the_run_is_done_with_it(self):
        # Not at a done the turn before left, nor a minute after a command an
        # earlier step sent (TURN_IDLE): the run's switches and readings take longer.
        length, _, said = self.command_turn(done_at=100)
        self.assertEqual(length, 100 + fs.COMMAND_AGAIN)
        self.assertIn("CLOUD: the run is done with its turn", said)
        length, _, said = self.command_turn()
        self.assertEqual(length, fs.COMMAND_TURN_AT_MOST)
        self.assertFalse([line for line in said if "nothing fetched" in line])

    def test_a_run_sends_no_command_while_its_device_is_not_back(self):
        # Seen against the real cloud: a device not back, its run let go on, and
        # eWeLink answering as though from it, down the last turn's session.
        absent = []
        self.command_turn(done_at=300, back_at=100, absent=absent)
        self.assertAlmostEqual(absent[0], fs.DEVICE_BACK_AT_MOST, delta=1)
        self.assertAlmostEqual(absent[-1], 100 + fs.SIGNED_ON_AFTER, delta=1)
        absent = []
        self.command_turn(done_at=100, absent=absent)
        self.assertEqual(absent, [])

    def test_a_commands_turn_goes_on_for_a_run_asking_again_at_once(self):
        # Seen against the real cloud: a run's look as its device came back
        # found it not yet online, and each look after waited a minute in a
        # turn of its own for the device to be back again.
        length, waiting, _ = self.command_turn(done_at=100, asked_again_at=110)
        self.assertEqual((length, waiting), (fs.COMMAND_TURN_AT_MOST, False))

    def test_a_sign_in_with_no_step_asking_gets_a_short_turn(self):
        with tempfile.TemporaryDirectory() as tmp:
            monitor = self.monitor(tmp)
            monitor.turn_file().touch()
            monitor.live_run = mock.Mock(return_value=("=== run started 1", "=== run started 1"))
            monitor.stop.wait = mock.Mock(side_effect=lambda _s: monitor.stop.set())
            with mock.patch.object(fs, "device_internet"), mock.patch.object(fs.CLOUD, "acquire", return_value=True), \
                    mock.patch.object(monitor, "hold") as hold:
                monitor.watching()
            hold.assert_called_once_with("a sign-in", limit=fs.SIGN_IN_TURN)

    def test_cloud_scenarios_are_side_by_side_unless_told_otherwise(self):
        for env, cores, no_cloud, expected in (({}, 8, False, 6), ({}, 2, False, 2), ({}, None, False, 1),
                                               ({}, 8, True, 0), ({"AUTOFLASH_EMU_CLOUD_WORKERS": "1"}, 8, False, 1),
                                               ({"AUTOFLASH_EMU_CLOUD_WORKERS": "5"}, 2, True, 5)):
            with self.subTest(env=env, cores=cores, no_cloud=no_cloud), mock.patch.dict(fs.os.environ, env), \
                    mock.patch.object(fs.os, "cpu_count", return_value=cores), mock.patch.object(fs, "NO_CLOUD", no_cloud):
                if not env:
                    fs.os.environ.pop("AUTOFLASH_EMU_CLOUD_WORKERS", None)
                self.assertEqual(fs.cloud_workers(), expected)
                self.assertEqual(fs.Tuner().workers, expected)

    def test_a_classic_esp32s_emulators_are_counted_two_cores_each(self):
        # QEMU runs its two cores on a thread each (cpu_load.EMULATOR_CORES).
        for kind, cores, cloud, stub in ((fs.kinds.SONOFF_DUALR3, 8, 4, 3), (fs.kinds.SONOFF_DUALR3, 4, 2, 2),
                                         (fs.kinds.SONOFF_S60, 4, 4, 3), (fs.kinds.SONOFF_S60, 2, 2, 2)):
            with self.subTest(kind=kind.key, cores=cores), mock.patch.object(fs, "DEVICE", kind), \
                    mock.patch.object(fs, "NO_CLOUD", False), mock.patch.object(fs.cpu_load.os, "cpu_count", return_value=cores), \
                    mock.patch.dict(fs.os.environ):
                for name in ("AUTOFLASH_EMU_CLOUD_WORKERS", "AUTOFLASH_EMU_STUB_WORKERS", "AUTOFLASH_EMU_ANY_WORKERS"):
                    fs.os.environ.pop(name, None)
                self.assertEqual((fs.cloud_workers(), fs.stub_workers()), (cloud, stub))

    def test_a_count_asked_for_is_kept_however_many_cores_it_needs(self):
        with mock.patch.object(fs, "DEVICE", fs.kinds.SONOFF_DUALR3), mock.patch.object(fs.cpu_load.os, "cpu_count", return_value=4), \
                mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_CLOUD_WORKERS": "4", "AUTOFLASH_EMU_STUB_WORKERS": "4"}):
            self.assertEqual((fs.cloud_workers(), fs.stub_workers()), (4, 4))

    def test_the_cloud_turns_are_counted_for_the_device_given_not_the_s60(self):
        with mock.patch.object(fs.sys, "argv", ["fault_suite.py", "--device", "12:34:56:ab:cd:ef", "report"]), \
                mock.patch.object(fs, "device_kind", return_value=fs.kinds.SONOFF_DUALR3), \
                mock.patch.object(fs, "report"), mock.patch.object(fs.cpu_load.os, "cpu_count", return_value=8), \
                mock.patch.object(fs, "NO_CLOUD", False), mock.patch.dict(fs.os.environ), \
                mock.patch.object(fs, "TUNER", fs.TUNER), mock.patch.object(fs, "DEVICE", fs.DEVICE), \
                mock.patch.object(fs, "ROUTES", fs.ROUTES), mock.patch.object(fs, "MAC", fs.MAC), \
                mock.patch.object(fs, "OUT", fs.OUT), mock.patch.object(fs, "RESULTS", fs.RESULTS), \
                mock.patch.object(fs, "LOGS", fs.LOGS), mock.patch.object(fs, "FIRST", fs.FIRST), \
                mock.patch.object(fs, "STUB_CLOUD", fs.STUB_CLOUD):
            fs.os.environ.pop("AUTOFLASH_EMU_CLOUD_WORKERS", None)
            fs.main()
            self.assertEqual(fs.TUNER.workers, 4)

    def test_only_a_real_cloud_run_is_told_to_wait_for_a_turn(self):
        for stub_cloud, no_cloud, expected in ((False, False, True), (True, False, False), (False, True, False)):
            with self.subTest(stub_cloud=stub_cloud, no_cloud=no_cloud), mock.patch.object(fs, "STUB_CLOUD", stub_cloud), \
                    mock.patch.object(fs, "NO_CLOUD", no_cloud), \
                    mock.patch.object(fs.batch_workers.Workers, "run_group", return_value=0) as call:
                self.scenario().run_tool("tasmota")
                self.assertEqual("AUTOFLASH_EMULATOR_CLOUD_TURN" in call.call_args.kwargs["env"], expected)

    def test_the_wait_reaches_the_run_inside_the_emulator(self):
        script = (fs.REPO / "tools/espressif/emulator/unattended-test.sh").read_text(encoding="utf-8")
        self.assertIn('-e AUTOFLASH_EMULATOR_CLOUD_TURN="${AUTOFLASH_EMULATOR_CLOUD_TURN:-}"', script)

    def test_a_full_disk_is_the_tools_own_soft_limit(self):
        # Root in the emulator may not change another user's limits, and a
        # lowered hard limit could not be raised again.
        sc = self.scenario("diskfull", "once")
        ran = []

        def sh(*args, **_):
            ran.append(args)
            return mock.Mock(returncode=0, stdout="42\n", stderr="")
        ended = fs.threading.Event()
        ended.set()
        for said, filled in (("Backed up", False), (f"OSError: {fs.fault_verdicts.NO_ROOM}", True)):
            ran.clear()
            with mock.patch.object(fs, "sh", side_effect=sh), mock.patch.object(sc, "current_run", return_value=said):
                sc.fault("diskfull", "once", 0, None, stop=ended)
            # A disk that refused no file proves nothing: it was held for a minute, and that was all.
            self.assertEqual(sc.notes["disk_filled"], filled)
            self.assertEqual(never_happened({"fault": "diskfull", "arg": "once"}, sc.notes), not filled)
        limits = [args for args in ran if "prlimit" in args]
        self.assertEqual([args[-1] for args in limits],
                         [f"--fsize={fs.fault_verdicts.DISKFULL_LIMIT}:", "--fsize=unlimited:"])
        for args in limits:
            self.assertEqual(args[2:4], ("-u", f"{os.getuid()}:{os.getgid()}"))
        self.assertNotIn("not_applied", sc.notes)

    def test_a_packet_is_changed_once_the_steps_data_moves_and_from_the_start_of_one_that_moves_little(self):
        for step, moving in (("L2", True), ("X3", True), ("F2", True), ("C3", True), ("D5", False), ("H1", False),
                             ("F4", False)):
            sc = self.scenario("corrupt", "once")
            sc.sc["step"], watches = step, []
            with mock.patch.object(sc, "watch", side_effect=lambda marks, unless, *a, **k: watches.append(
                    (marks, unless)) or {"state": "stopped", "found": []}):
                sc.inject(0.0, None, fs.threading.Event(), "corrupt", "once")
            with self.subTest(step):
                self.assertEqual(watches, [([fs.start_mark(step), *([{"moved": 0}] if moving else [])],
                                            [fs.end_mark(step)])])

    def test_the_packets_changed_are_of_what_the_step_moves_and_the_result_says_so(self):
        shown = "filter protocol ip pref 13 u32\n action order 1: pedit\n Sent 1514 bytes 1 pkt"
        for step, events, ways, said in (
                ("L2", [{"event": "began", "step": "L2"}, {"event": "moved", "what": "helper.bin", "percent": 5}],
                 {"egress"}, "1 packet(s), 1514 bytes, to the device, of helper.bin, 5% of it told as moved"),
                ("C3", [{"event": "began", "step": "C3"}, {"event": "moved", "what": "backup", "percent": 5}],
                 {"ingress"}, "1 packet(s), 1514 bytes, to the device, of backup, 5% of it told as moved"),
                ("H1", [{"event": "began", "step": "H1"}], {"egress", "ingress"},
                 "1 packet(s), 1514 bytes, to the device, of any the step sent")):
            sc, asked = self.scenario("corrupt", "once"), []
            sc.sc["step"] = step

            def ex(*args, asked=asked, **_):
                asked.append(" ".join(args))
                return mock.Mock(returncode=0, stdout=shown if "-s" in " ".join(args) else "")
            with mock.patch.object(sc, "ex", side_effect=ex), mock.patch.object(fs.time, "sleep"), \
                    mock.patch.object(sc, "current_run", return_value=""), \
                    mock.patch.object(sc, "current_events", return_value=events):
                sc.fault("corrupt", "once", 0, None)
            with self.subTest(step):
                self.assertEqual(set(re.findall(r"dev tap0 (\w+) pref", asked[0])), ways)
                self.assertEqual(set(re.findall(r"determ pipe (\d+)", asked[0])),
                                 {"2" if step == "H1" else "20"})
                self.assertEqual(sc.notes["corrupted"], said)

    def test_a_packet_changed_in_a_short_step_is_told_from_one_changed_after_it(self):
        # U6 lasts 2 s: its packet was counted at the next look, the step said done
        # by then, and corrupt-once went MISTIMED with its fault inside U6. When it was
        # found changed says which, not when it was looked for.
        done = {"at": 20.0, "event": "done", "step": "U6"}
        for found, mistimed in ((19.9, False), (20.1, True)):
            sc = self.scenario("corrupt", "once")
            sc.sc["step"] = "U6"
            counted = f"action order 1: pedit\n Sent 1514 bytes 1 pkt\nlooked {found}\n"

            def ex(*args, counted=counted, **_):
                return mock.Mock(returncode=0, stdout=counted if "-s" in " ".join(args) else "")
            with mock.patch.object(sc, "ex", side_effect=ex), \
                    mock.patch.object(sc, "current_events", return_value=[{"at": 18.0, "event": "began", "step": "U6"}, done]):
                sc.fault("corrupt", "once", 0, None)
            with self.subTest(found=found):
                self.assertEqual(sc.notes["corrupted_packets"], 1)
                self.assertEqual(sc.notes.get("mistimed", False), mistimed)

    def test_a_signal_reaching_any_of_the_run_is_enough(self):
        sc = self.scenario("crash", "1")
        with mock.patch.object(sc, "ex", side_effect=[mock.Mock(returncode=1), mock.Mock(returncode=0)]):
            sc.signal("KILL", "a helper", "the tool")
        self.assertNotIn("not_applied", sc.notes)

    def test_the_second_ctrl_c_may_find_the_run_ended(self):
        sc = self.scenario("cancel", "switch")
        with mock.patch.object(sc, "ex", side_effect=[mock.Mock(returncode=0), mock.Mock(returncode=1)]), \
                mock.patch.object(fs.time, "sleep"):
            sc.fault("cancel", "switch", 0, None)
        self.assertNotIn("not_applied", sc.notes)

    def test_cleaning_up_after_a_restart_is_not_a_fault_not_applied(self):
        sc = self.scenario("weak", 0)
        results = iter([0, 0, 2, 2])
        with mock.patch.object(sc, "ex", side_effect=lambda *a, **k: mock.Mock(returncode=next(results))), \
                mock.patch.object(fs.time, "sleep"):
            sc.fault("weak", 0, 0, None)
        self.assertNotIn("not_applied", sc.notes)

    def test_joining_the_devices_network_and_failing_is_noted(self):
        sc = self.scenario("fallback", 1)
        def ex(*args, **_):
            if args[0] == "cat":
                return mock.Mock(returncode=0, stdout="device-network\n")
            return mock.Mock(returncode=1 if args[-2:] == ("join", "device-network") else 0, stdout="")
        now = iter([0, 0, 0, 5])
        with mock.patch.object(sc, "ex", side_effect=ex), mock.patch.object(fs.time, "sleep"), \
                mock.patch.object(fs.time, "time", side_effect=lambda: next(now, 9)):
            sc.fault("fallback", 1, 0, None)
        self.assertEqual(sc.notes["not_applied"], ["joining device-network"])
        self.assertNotIn("joined_early", sc.notes)

    def test_a_conversion_without_its_fault_proves_nothing(self):
        outage = {"fault": "outage", "arg": 60}
        self.assertFalse(never_happened(outage, {}))
        self.assertTrue(never_happened(outage, {"not_applied": ["x"]}))
        cut = {"fault": "ownnet", "arg": "cut"}
        self.assertTrue(never_happened(cut, {}))
        self.assertFalse(never_happened(cut, {"cut_after_upload": True}))
        given = {"fault": "ownnet", "arg": "given"}
        self.assertTrue(never_happened(given, {}))   # the installer never joined with what it was given
        self.assertFalse(never_happened(given, {"installer_given_wifi": True}))

    def test_a_readdress_that_never_happened_is_not_fired(self):
        """moved_to is noted whenever the device is asked its address, and
        moved_from only once the router has been told to move it: a device
        converted with only the first never had its address changed."""
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "D4", "fault": "readdress",
                              "arg": "new", "at": 40}, "/dev/null")
        for notes in ({}, {"moved_to": "192.0.2.55"}, {"moved_from": "192.0.2.50"},
                      {"moved_from": "192.0.2.55", "moved_to": "192.0.2.55"},
                      {"moved_from": "192.0.2.50", "moved_to": "192.0.2.55", "not_applied": ["x"]}):
            self.assertTrue(never_happened(sc.sc, notes), notes)
        self.assertFalse(never_happened(sc.sc, {"moved_from": "192.0.2.50", "moved_to": "192.0.2.55"}))

    def test_wifi_given_but_never_joined_with_is_a_failure(self):
        given = {"fault": "ownnet", "arg": "given"}
        self.assertEqual(fs.given_problem(given, {"wifi_given": True}), "FAIL-NOT-JOINED")
        self.assertIsNone(fs.given_problem(given, {"wifi_given": True, "installer_given_wifi": True}))
        self.assertIsNone(fs.given_problem(given, {}))   # never given: NOT-FIRED, not_fired's
        self.assertIsNone(fs.given_problem({"fault": "ownnet", "arg": "cut"}, {"wifi_given": True}))

    def test_the_given_fault_notes_whether_the_wifi_was_given(self):
        for giving, note in ((True, "wifi_given"), (False, "no_own_network")):
            sc = self.scenario("ownnet", "given")
            with mock.patch.object(sc, "router"), mock.patch.object(sc, "say"), \
                    mock.patch.object(fs.threading, "Thread"), \
                    mock.patch.object(sc, "when_marked", return_value=giving):
                sc.fault("ownnet", "given", 0, None)
            self.assertTrue(sc.notes.get(note), note)

    def test_a_ctrl_c_the_run_never_logged_never_happened(self):
        for fault, arg in (("ctrlc", "once"), ("ctrlc", "apart"), ("cancel", "switch")):
            self.assertTrue(never_happened({"fault": fault, "arg": arg}, {"ctrl_c_logged": False}))
            self.assertFalse(never_happened({"fault": fault, "arg": arg}, {"ctrl_c_logged": True}))

    def test_a_ctrl_c_from_prep_in_a_saved_devices_log_is_not_this_faults(self):
        sc = self.scenario("ctrlc", "once")
        logs = [(1.0, self.LOG, f"[01:00:00] {fs.CTRL_C_LOGGED}\n")]
        sc.carried = {fs.fault_verdicts.filed_as(self.LOG): len(logs[0][2])}
        with mock.patch.object(fs, "run_logs", side_effect=lambda state: logs):
            self.assertFalse(sc.ctrl_c_seen())
            logs[0] = (2.0, self.LOG, logs[0][2] + f"[02:00:00] {fs.CTRL_C_LOGGED}\n")
            self.assertTrue(sc.ctrl_c_seen())

    def test_a_ctrl_c_logged_before_its_watchs_answer_is_back_still_counts(self):
        # Pressed inside the emulator, it is in the run's log by the time the
        # suite knows of it: counted from the answer, it was not this fault's.
        sc, logs = self.scenario("ctrlc", "once"), [(1.0, self.LOG, "")]

        def watch(*_, **__):
            logs[0] = (2.0, self.LOG, f"[02:00:00] {fs.CTRL_C_LOGGED}\n")
            return {"state": "reached", "found": [], "acted_at": 5.0}
        with mock.patch.object(fs, "run_logs", side_effect=lambda state: logs), \
                mock.patch.object(sc, "watch", side_effect=watch):
            sc.inject(0.0, None, fs.threading.Event(), "ctrlc", "once")
            self.assertTrue(sc.ctrl_c_seen())



    def test_a_saved_device_is_made_with_no_api_beside_it(self):
        # A conversion sends no readout: an API beside it would be a container for nothing.
        import inspect
        self.assertIn('"--no-api"', inspect.getsource(fs.run_start))

    def test_prep_refuses_an_instance_in_use_and_leaves_the_saved_devices(self):
        with mock.patch.object(fs.emulator_instances, "running", return_value={1}), \
                mock.patch.object(fs.shutil, "rmtree") as removed, mock.patch.object(fs.batch_workers.Workers, "run_group") as call:
            with self.assertRaises(SystemExit) as refused:
                fs.prep()
        self.assertIn("--first-instance 2", str(refused.exception))
        removed.assert_not_called()
        call.assert_not_called()

    def test_the_device_saved_past_the_cloud_starts_the_helper(self):
        # Saved after D5, it started Sonoff's firmware, and every step after
        # sent the installer again through the cloud (2026-11-24).
        from tools.autoflash import plans
        from tools.autoflash.routes.espressif import images
        layout = images.layout_of(fs.DEVICE)
        flash = helper_flash(fs.DEVICE, 0)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "flash.bin"
            path.write_bytes(bytes(flash))
            with mock.patch("builtins.print"):
                fs.helper_started(path)
            saved = path.read_bytes()
        self.assertEqual(saved[layout.otadata:layout.otadata + 0x2000], plans.otadata_selecting(0))
        self.assertEqual(saved[:layout.otadata], bytes(flash[:layout.otadata]))

    def test_a_start_past_d5_whose_helper_is_not_where_the_list_says_is_refused(self):
        # The scenarios are listed by the slot Sonoff's firmware starts from
        # (helper_moves): a start that disagrees would run another list.
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "flash.bin"
            path.write_bytes(bytes(helper_flash(fs.DEVICE, 1)))   # the S60's helper goes in ota_0
            with self.assertRaisesRegex(SystemExit, r"the helper is in ota_1, not beside Sonoff's firmware in ota_1"):
                fs.helper_started(path)
            self.assertEqual(path.read_bytes(), bytes(helper_flash(fs.DEVICE, 1)))

    def test_prep_says_how_to_clear_old_trees_and_images(self):
        # As the Beken suite's prep does: one line, where there is much to clear.
        import inspect
        self.assertIn("prune_captures.suggest()", inspect.getsource(fs.prep))

    def test_an_earlier_releases_own_error_is_not_this_checkouts(self):
        # 1.2.0, killed as G1 began, had stopped on a TimeoutError of its own:
        # this checkout's run carried on in the same run log and converted.
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "G1", "fault": "legacy",
                              "arg": "v1.2.0", "at": 40}, "/dev/null")
        old = f"=== run started, tool version 1.2.0 ===\nFAILED: {fs.fault_verdicts.UNEXPECTED}: TimeoutError\n"
        # Where that release kept it, and where this checkout's tool, renaming
        # its records' folder as it carries the run on, has it now.
        earlier = Path("work/captures/plugs/12-34-56-ab-cd-ef/runs/20261013-031500/run.log")
        log = Path("work/captures/devices/12-34-56-ab-cd-ef/runs/20261013-031500/run.log")
        sc.earlier_release_wrote = {fs.fault_verdicts.filed_as(earlier): len(old)}
        self.assertNotIn(fs.fault_verdicts.UNEXPECTED, sc.ours(log, old + "=== run started ===\nConverted\n"))
        self.assertIn(fs.fault_verdicts.UNEXPECTED, sc.ours(log, old + f"FAILED: {fs.fault_verdicts.UNEXPECTED}: KeyError\n"))
        self.assertIn(fs.fault_verdicts.UNEXPECTED, sc.ours(log.parents[1] / "20261013-040000/run.log", old))

    def test_an_earlier_releases_records_are_read_where_it_keeps_them(self):
        """captures/plugs/, as releases before 3.0.0 name it, until this
        checkout's tool has renamed it: a legacy run's log is read from there."""
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp)
            self.assertEqual(fs.fault_verdicts.records_under(state / "work"), state / "work/captures/devices")
            run = state / "work/captures/plugs/12-34-56-ab-cd-ef/runs/20261013-031500"
            run.mkdir(parents=True)
            (run / "run.log").write_text("[C2] sent\n", encoding="utf-8")
            self.assertEqual([text for _, _, text in fs.run_logs(state)], ["[C2] sent\n"])
            (state / "work/captures/plugs").rename(state / "work/captures/devices")
            self.assertEqual([text for _, _, text in fs.run_logs(state)], ["[C2] sent\n"])

    def test_every_step_is_on_its_route_or_has_a_start_of_its_own(self):
        for sc in fs.scenarios():
            if sc["fault"] in ("legacy", "lostapp", "notemplate", "bootloop", "safemode", "ownbuild"):
                self.assertEqual(sc["step"], "start", sc["id"])
                continue
            if fs.is_readout(sc["route"]):
                self.assertTrue(sc["step"] == "start" or sc["step"] in fs.STARTS, sc["id"])
                continue
            if sc["step"] in ("C2", fs.END_CHECK_STEP):   # C2's start is the run's; the check follows the route
                continue
            steps = fs.ROUTES[sc["route"]][2]
            self.assertTrue(sc["step"] in steps or sc["step"] in fs.STARTS, sc["id"])


class KeptLogsTests(unittest.TestCase):
    """Every scenario keeps its runs' logs, passed or not, laid out as the
    Beken suite's: only a failure's were kept, and a pass's were gone when the
    emulator's next scenario began."""

    EARLIER = "[09:00:00] === run started, tool version 3.0.0 ===\n[09:00:09] === run ended ===\n"
    OURS = "[10:00:00] === run started, tool version 3.0.0 ===\n[10:00:03] === run ended ===\n"

    SAVED_EVENTS = '{"saved": 1}\n'

    def finished(self, checks="True", events='{"ours": 1}\n', started=0, person_error=None, stop_raises=None,
                 lost=None, starts=None):
        """The scenario's row and its folder, as finish() keeps it; with `lost`, as go() does
        where its run then raises that (EmulatorLost) as its emulator was lost, or where a step it
        takes then, given the scenario, must raise it."""
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        tmp = Path(directory.name)
        run = tmp / "state/work/captures/devices" / records.folder_name(MAC) / "runs/1/run.log"
        run.parent.mkdir(parents=True)
        # The saved device's own conversion, which the scenario carries on.
        run.write_text(self.EARLIER + self.OURS.replace("[10:00:03]", f"[10:00:01]     Relay: Switches (meter "
                                                        f"confirms)\n[10:00:02]     Checks passed: {checks}\n"
                                                        "[10:00:03]"), encoding="utf-8")
        (run.parent / "events.jsonl").write_text(self.SAVED_EVENTS + events, encoding="utf-8")
        (tmp / "state/logs").mkdir(parents=True)
        (tmp / "state/logs/uart.log").write_bytes(b"the last scenario's\nthis one's\n")
        (tmp / "state/logs/stub.log").write_bytes(b"ws <- the last scenario's\nws <- this one's\n")
        folder = fs.fault_verdicts.scenario_folder(tmp / "logs", "esphome>sonoff:R1:deviceoff-1")
        folder.mkdir(parents=True)
        (folder / "tool.log").write_text("--- a run\n    Result:   Converted\n", encoding="utf-8")
        sc = fs.Scenario(24, {"id": "esphome>sonoff:R1:deviceoff-1", "route": "esphome>sonoff", "step": "R1",
                              "fault": "deviceoff", "arg": 1, "at": 40}, folder / "tool.log")
        sc.state, sc.target, sc.started = tmp / "state", "sonoff", started
        sc.uart_from = len(b"the last scenario's\n")
        sc.stub_from = len(b"ws <- the last scenario's\n")
        sc.starts = starts or containers("a", logs=["DHCPACK(tap0) 192.168.60.50 12:34:56:ab:cd:ef\n"])
        sc.carried = {fs.fault_verdicts.filed_as(run): len(self.EARLIER), fs.fault_verdicts.filed_as(run.parent / "events.jsonl"): len(self.SAVED_EVENTS)}
        sc.memory = mock.Mock(note=mock.Mock(return_value={}))
        sc.silence.error = person_error
        if stop_raises:
            stopping = mock.patch.object(fs.emulator_harness, "stop", side_effect=stop_raises)
            stopping.start()
            self.addCleanup(stopping.stop)
        with mock.patch.object(fs, "RESULTS", tmp / "results.jsonl"), mock.patch.object(fs, "LOGS", tmp / "logs"), \
                mock.patch.object(fs.fault_verdicts, "append_row", wraps=fs.fault_verdicts.append_row) as self.appended, \
                mock.patch.object(fs, "sh", return_value=ANSWERED), mock.patch.object(sc, "leftovers", return_value=[]), \
                mock.patch.object(sc, "names_seen", return_value=([], [])), \
                mock.patch.object(fs.fault_verdicts, "name_problems", return_value=[]), \
                mock.patch.object(sc, "dhcp_log", return_value=""), \
                mock.patch.object(sc, "template_ok", return_value=True), \
                mock.patch.object(sc, "release_of", return_value=None):
            if lost is None:
                row = sc.finish([(0, "Converted")], None)
            else:
                row = self.gone(sc, run, lost)
        return row, folder

    def gone(self, sc, run, lost):
        """go(), its run writing its log and the device's serial output and the stub's before
        `lost` is raised, as the next run's look before it found its emulator lost."""
        def runs():
            os.utime(run, (sc.started + 1, sc.started + 1))   # this scenario's run, written since it began
            with open(sc.state / "logs/uart.log", "ab") as uart, open(sc.state / "logs/stub.log", "ab") as stub:
                uart.write(b"this one's\n")
                stub.write(b"ws <- this one's\n")
            if callable(lost):
                lost(sc)
                raise AssertionError("the scenario went on at an emulator lost")
            raise lost
        with mock.patch.object(fs, "DeviceMonitor"), mock.patch.object(fs, "MemoryWatch", return_value=sc.memory), \
                mock.patch.object(fs, "starts_online", return_value=False), mock.patch.object(sc, "person"), \
                mock.patch.object(sc, "go_watched", side_effect=runs), mock.patch.object(fs, "device_internet"), \
                mock.patch.object(fs.CLOUD, "release"):
            return sc.go()

    def test_the_explained_waits_its_runs_went_through_are_noted(self):
        # The saved device's own conversion waited too, before the scenario began.
        self.SAVED_EVENTS = '{"at": 10, "event": "wait", "wait": "fetch-refused"}\n'
        row, _ = self.finished(events='{"at": 2000, "event": "wait", "wait": "stopped-step"}\n', started=1000)
        self.assertEqual(row["notes"]["waits"], ["stopped-step"])

    def test_a_person_that_met_a_silent_docker_leaves_no_verdict_row_before_the_error_that_is_the_one_row(self):
        # keep() raises before it records: the worker's catch-all then writes the one HARNESS-ERROR
        # row, not a device verdict and a second row after it.
        with self.assertRaises(fs.emulator_harness.DockerSilent):
            self.finished(person_error=fs.emulator_harness.DockerSilent("the person's join was never delivered"))
        self.appended.assert_not_called()

    def test_a_stop_that_fails_in_another_way_after_the_row_leaves_the_one_row(self):
        # An OSError (docker gone from the machine, say) in the clean-up after the row: said, never raised,
        # so the worker's catch-all writes no second row after the first.
        row, folder = self.finished(stop_raises=OSError("docker: not found"))
        self.assertEqual(row["verdict"], "PASS")
        self.assertEqual(self.appended.call_count, 1)

    def test_a_say_that_fails_after_the_row_leaves_the_one_row(self):
        said_already = threading.Event()   # the batch's one notice of unread memory events, which prints before the row
        said_already.set()
        with mock.patch("builtins.print", side_effect=OSError("pipe closed")), \
                mock.patch.object(fs, "MEMORY_EVENTS_UNREAD", said_already), \
                mock.patch.object(fs.Scenario, "say", side_effect=OSError("disk full")):
            row, folder = self.finished(stop_raises=fs.emulator_harness.DockerSilent("no answer"))
        self.assertEqual(self.appended.call_count, 1)

    def test_a_stop_that_fails_after_the_row_is_said_once(self):
        said = []
        with mock.patch("builtins.print", side_effect=lambda *a, **k: said.append(a)), \
                mock.patch.object(fs.Scenario, "say", side_effect=lambda text: said.append((text,))):
            self.finished(stop_raises=fs.emulator_harness.DockerSilent("no answer"))
        self.assertEqual(sum("no answer" in str(line) for line in said), 1)

    def test_a_person_still_at_a_call_when_the_scenario_is_kept_is_taken_for_silent(self):
        import threading
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "D4", "fault": "cancel",
                              "arg": "new", "at": 40}, "/dev/null")
        stuck = threading.Event()
        sc.person_thread = threading.Thread(target=stuck.wait, daemon=True)
        sc.person_thread.start()
        self.addCleanup(stuck.set)
        with mock.patch.object(fs.emulator_harness, "PERSON_ENDS", 0.05), \
                self.assertRaisesRegex(fs.emulator_harness.DockerSilent, "still at a call"):
            sc.keep([(0, "Converted")], "PASS", [])

    def test_a_pass_keeps_what_its_runs_wrote_and_the_devices_serial_output(self):
        row, folder = self.finished()
        self.assertEqual(row["verdict"], "PASS")
        self.assertTrue((folder / "run-1.log").read_text(encoding="utf-8").startswith("[10:00:00]"))
        self.assertEqual((folder / "run-1.events.jsonl").read_text(encoding="utf-8"), '{"ours": 1}\n')
        self.assertEqual((folder / "serial.log").read_bytes(), b"this one's\n")
        # The eWeLink stub's log, as the Beken suite keeps it: the next scenario adds to it.
        self.assertEqual((folder / "stub.log").read_bytes(), b"ws <- this one's\n")
        # Every address the router gave the device, as the Beken suite keeps it.
        self.assertIn("192.168.60.50", (folder / "dhcp.log").read_text(encoding="utf-8"))
        self.assertFalse((folder / "evidence").exists())

    def test_a_scenario_ended_at_its_emulator_lost_keeps_its_logs_and_notes_as_any(self):
        # EmulatorStarts.before_run ended it before a run: its row is judged at its end as any
        # scenario's, and keeps what says why the emulator was lost, as the Beken suite's does.
        starts = containers("a", fs.emulator_harness.GONE, logs=["DHCPACK(tap0) 192.168.60.50 12:34:56:ab:cd:ef\n"])
        starts.seen()
        row, folder = self.finished(lost=fs.emulator_harness.EmulatorLost("lost"), starts=starts)
        self.assertEqual(row["verdict"], fs.fault_verdicts.EMULATOR_RESTARTED)
        self.assertEqual(row["notes"]["verdict_before_restart"], "HARNESS-ERROR")
        self.assertIn("EmulatorLost", row["notes"]["error"])
        self.assertNotIn("runs", row, "its runs are not counted")
        self.assertEqual(self.appended.call_count, 1)
        self.assertTrue((folder / "run-1.log").exists())
        self.assertEqual((folder / "serial.log").read_bytes(), b"this one's\n")
        self.assertEqual((folder / "stub.log").read_bytes(), b"ws <- this one's\n")
        self.assertIn("192.168.60.50", (folder / "dhcp.log").read_text(encoding="utf-8"))
        self.assertTrue(next((folder / "evidence").glob("*/runs/1/run.log")).exists())
        self.assertIn("waits", row["notes"])
        self.assertEqual(row["notes"]["memory"], {}, "its memory watch halted (note)")

    def test_an_emulator_lost_after_a_failed_run_ends_the_scenario_before_the_device_is_switched(self):
        # As the Beken suite's: the look comes before what a person does between runs (recover),
        # so no switch or wait is spent at an emulator lost from outside, and no run is made.
        starts = containers("a", fs.emulator_harness.GONE, logs=["DHCPACK(tap0) 192.168.60.50 12:34:56:ab:cd:ef\n"])
        starts.seen()

        def again(sc):
            with mock.patch.object(sc, "advised_to_switch", return_value=True), \
                    mock.patch.object(sc, "ex") as switched, mock.patch.object(sc, "run_tool") as ran, \
                    mock.patch.object(fs.time, "sleep"):
                try:
                    sc.again([(1, "Stopped at stage")], "sonoff", [])
                finally:
                    self.assertFalse(switched.called or ran.called)
        row, _ = self.finished(lost=again, starts=starts)
        self.assertEqual(row["verdict"], fs.fault_verdicts.EMULATOR_RESTARTED)
        self.assertIn("EmulatorLost", row["notes"]["error"])

    def test_a_scenario_lost_whose_person_failed_too_keeps_its_row_with_the_persons_error_noted(self):
        # The loss is what the scenario is judged by: its person's own error (a Docker call that hung)
        # goes to its notes, as the Beken suite's, and is not raised over it to the catch-all.
        starts = containers("a", fs.emulator_harness.GONE, logs=["DHCPACK(tap0) 192.168.60.50 12:34:56:ab:cd:ef\n"])
        starts.seen()
        try:
            row, folder = self.finished(lost=fs.emulator_harness.EmulatorLost("lost"), starts=starts,
                                        person_error=fs.emulator_harness.DockerSilent("the person's exec hung"))
        except Exception as exc:  # noqa: BLE001 - this test's failure, not the module's
            self.fail(f"the scenario's end raised {exc!r}, no row written")
        self.assertEqual(row["verdict"], fs.fault_verdicts.EMULATOR_RESTARTED)
        self.assertIn("the person's exec hung", row["notes"]["helper_error"])
        self.assertEqual(self.appended.call_count, 1)
        self.assertTrue((folder / "run-1.log").exists())
        self.assertEqual((folder / "serial.log").read_bytes(), b"this one's\n")

    def test_a_failure_keeps_its_run_records_whole_too(self):
        row, folder = self.finished(checks="False")
        self.assertEqual(row["verdict"], "FAIL-CHECKS")
        self.assertTrue((folder / "run-1.log").exists())
        self.assertTrue(next((folder / "evidence").glob("*/runs/1/run.log")).exists())

    def test_what_a_saved_device_holds_is_what_a_scenario_from_it_carries_on(self):
        with tempfile.TemporaryDirectory() as tmp:
            runs = Path(tmp, "captures/devices", records.folder_name(MAC), "runs/1")
            runs.mkdir(parents=True)
            (runs / "run.log").write_text("saved\n", encoding="utf-8")
            (runs / "events.jsonl").write_text("{}\n", encoding="utf-8")
            (runs / "autoflash-state.json").write_text("{}", encoding="utf-8")
            self.assertEqual(fs.carried_over(Path(tmp)), {fs.fault_verdicts.filed_as(runs / "run.log"): 6,
                                                          fs.fault_verdicts.filed_as(runs / "events.jsonl"): 3})


class EndChecksTests(unittest.TestCase):
    """A converted device passes only if the report's end-of-run checks did."""

    def verdict(self, checks, relay=None, target="sonoff", route="esphome>sonoff",
                result="Converted", runs="--- a run\n", fault="deviceoff", arg=1, step="R1", release=None,
                meter="On: 230 V, 100 W; off: 0 V, 0 W", serial="", then=None, backup=False, logged="", putback=None,
                events=(), notes=None, now=(None, None), final=None, memory_events="oom_kill 0\n", earlier=(),
                starts=None, cut_off=False, at=40, special=None, ran=False, bricked=None, asked=False,
                left=(), landings=(), never_started=False, set_up=False):
        # The S60's emulated meter confirms the switch on every firmware,
        # Sonoff's through eWeLink included (fault_verdicts.meter_demand).
        relay = relay or "Switches (meter confirms)"
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run = tmp / "state/work/captures/devices" / records.folder_name(MAC) / "runs/1/run.log"
            run.parent.mkdir(parents=True)
            run.write_text("[10:00:00] === run started, tool version 2.3.0 ===\n"
                           f"[10:00:01]     Relay: {relay}\n[10:00:01]     Power meter: {meter}\n"
                           f"[10:00:02]     Checks passed: {checks}\n{logged}"
                           "[10:00:03] === run ended ===\n", encoding="utf-8")
            (run.parent / output.EVENTS).write_text("".join(json.dumps(item) + "\n" for item in events),
                                                    encoding="utf-8")
            (tmp / "state/logs").mkdir(parents=True)
            (tmp / "state/logs/uart.log").write_text(serial, encoding="utf-8")
            log = tmp / "scenario.log"
            log.write_text(runs + "    Result:   Converted\n", encoding="utf-8")
            sc = fs.Scenario(24, {"id": f"{route}:{step}:{fault}-{arg}", "route": route, "step": step,
                                  "fault": fault, "arg": arg, "at": at, **({"then": then} if then else {}),
                                  **({"putback": putback} if putback else {})}, log)
            sc.state, sc.target, sc.started = tmp / "state", target, 0
            if final:
                sc.target_final = final   # as again() leaves it
            sc.elsewhere_from = len(b"--- a run\n")
            if backup:
                (run.parents[2] / "sonoff-backup").mkdir()
            sc.memory = mock.Mock(note=mock.Mock(return_value={}))
            sc.notes.update(notes or {})
            sc.landings, sc.never_started = list(landings), never_started
            sc.starts = starts or containers("a")
            if cut_off:
                sc.crew.terminated.set()
            (tmp / "results.jsonl").write_text("".join(json.dumps(dict(sc.sc, verdict=verdict)) + "\n"
                                                       for verdict in earlier), encoding="utf-8")
            with mock.patch.object(fs, "RESULTS", tmp / "results.jsonl"), mock.patch.object(fs, "LOGS", tmp / "logs"), \
                    mock.patch.object(sc, "esphome_now", return_value=now), \
                    mock.patch.object(fs, "sh", return_value=mock.Mock(returncode=0, stdout=memory_events, stderr="")), \
                    mock.patch.object(sc, "leftovers", return_value=list(left)), \
                    mock.patch.object(sc, "names_seen", return_value=([], [])), \
                    mock.patch.object(fs.fault_verdicts, "name_problems", return_value=[]), \
                    mock.patch.object(sc, "dhcp_log", return_value=""), \
                    mock.patch.object(sc, "template_ok", return_value=True), \
                    mock.patch.object(sc, "release_of", return_value=release), \
                    mock.patch.object(sc, "bricked", side_effect=None if bricked is not None else sc.bricked,
                                      return_value=bricked):
                # One carried on elsewhere, or after, had a run before it.
                row = sc.finish([*([(137, "no report")] if then else []), *((0, one) for one in (
                    [result] if isinstance(result, str) else result))], special, ran, asked, set_up)
                self.written = [json.loads(line) for line in
                                (tmp / "results.jsonl").read_text(encoding="utf-8").splitlines()][len(earlier):]
                return row

    def test_a_double_whose_second_never_came_is_not_fired_unless_it_failed(self):
        # Seen: 173 of 210 doubles passed in one run, the second never
        # brought, and nothing said so: it tried one fault, not two. The
        # Beken suite's rule, shared; a failure stands.
        double = {"fault": "double", "arg": "deviceoff-1"}
        self.assertEqual(self.verdict("True", **double)["verdict"], "NOT-FIRED")
        self.assertEqual(self.verdict("True", notes={fs.fault_verdicts.SECOND_CUT: True}, **double)["verdict"],
                         "PASS")
        self.assertEqual(self.verdict("False", **double)["verdict"], "FAIL-CHECKS")
        self.assertFalse(never_happened(double, {}))   # judged once all else has passed

    def test_a_fault_never_tried_hides_no_failure(self):
        # NOT-FIRED, MISTIMED and NO-TRAFFIC were each given first: a run that failed its checks was not said to.
        for fault, arg, notes, said in (("outage", 60, {"not_applied": ["x"]}, "NOT-FIRED"),
                                        ("corrupt", "once", {"corrupted_packets": 1, "mistimed": True}, "MISTIMED"),
                                        ("corrupt", "once", {"corrupted_packets": 0, "too_late": True}, "NOT-FIRED"),
                                        ("corrupt", "once", {"corrupted_packets": 0}, "NO-TRAFFIC")):
            with self.subTest(fault=fault, said=said):
                given = {"fault": fault, "arg": arg, "notes": notes}
                self.assertEqual(self.verdict("True", **given)["verdict"], said)
                self.assertEqual(self.verdict("False", **given)["verdict"], "FAIL-CHECKS")
        # Not converted, whatever came of its fault: the tool's failure, never done - or a brick.
        for given in ({"fault": "corrupt", "arg": "once"},
                      {"fault": "corrupt", "arg": "once", "notes": {"corrupted_packets": 1, "mistimed": True}},
                      {"special": "NOT-REACHED", "ran": True}, {"special": "NOT-FIRED"}):
            for bricked, said in ((False, "FAIL"), (True, "BRICK")):
                with self.subTest(given=given, bricked=bricked):
                    self.assertEqual(self.verdict("True", result="Stopped", bricked=bricked, **given)["verdict"], said)
        self.assertEqual(self.verdict("True", special="NOT-REACHED", ran=True)["verdict"], "NOT-REACHED")

    def test_a_run_that_stopped_asking_as_it_must_is_judged_as_a_converted_one_is(self):
        # Each was a PASS once the words were on the screen.
        asks = {"fault": "crash", "then": fs.ELSEWHERE, "result": "Stopped", "asked": True}
        for given, judged, said in (({}, {}, "PASS"), ({"bricked": True}, {}, "BRICK"),
                                    ({"notes": {"mistimed": "late"}}, {}, "MISTIMED"),
                                    ({"notes": {"not_applied": ["x"]}}, {}, "NOT-FIRED"),
                                    ({}, {"unexpected": True}, "FAIL-UNEXPECTED"),
                                    ({}, {"screen_problems": ["shown twice"]}, "FAIL-SCREEN"),
                                    ({"left": ["helper running"]}, {}, "LEFTOVER")):
            with self.subTest(given=given, judged=judged), contextlib.ExitStack() as stack:
                for name, value in judged.items():
                    stack.enter_context(mock.patch.object(fs.Scenario, name, return_value=value))
                self.assertEqual(self.verdict("True", **{"bricked": False, **asks, **given})["verdict"], said)

    def test_a_verdict_come_to_before_is_said_only_once_the_device_and_the_runs_are_judged(self):
        # A failure of its own hid a device that cannot start, or a run stopped by an error not foreseen.
        stopped = {"result": "Stopped", "special": "FAIL-NOT-ASKED"}
        never_joined = {"fault": "ownnet", "arg": "given", "result": "Stopped", "notes": {"wifi_given": True}}
        for given, bricked, unexpected, said in (
                (stopped, False, False, "FAIL-NOT-ASKED"), (stopped, True, True, "BRICK"),
                (stopped, False, True, "FAIL-UNEXPECTED"), (never_joined, False, False, "FAIL-NOT-JOINED"),
                (never_joined, True, False, "BRICK"), ({"special": "NOT-FIRED"}, False, False, "NOT-FIRED"),
                ({"special": "NOT-FIRED"}, False, True, "FAIL-UNEXPECTED"),
                # What the runs then showed wrong too: how the fault was handled.
                ({"fault": "second", "arg": "run", "result": "Stopped"}, True, False, "BRICK")):
            with self.subTest(given=given, bricked=bricked, unexpected=unexpected), \
                    mock.patch.object(fs.Scenario, "unexpected", return_value=unexpected):
                self.assertEqual(self.verdict("True", bricked=bricked, **given)["verdict"], said)
        # A brick to expect hides no error of the tool's.
        with mock.patch.object(fs.Scenario, "landed", return_value="inside"), \
                mock.patch.object(fs.Scenario, "unexpected", return_value=True):
            row = self.verdict("True", result="Stopped", step="D5w", at="inside", bricked=True)
            self.assertEqual(row["verdict"], "FAIL-UNEXPECTED")

    def test_a_run_that_failed_before_its_fault_is_said_as_what_it_is(self):
        # A device that cannot start before all; then the tool's own error; then this computer, offline
        # in the last run: one of four was enough, and hid three the tool refused the device in.
        offline = "Stopped: This computer could not reach eWeLink"
        crashed = [{"at": 1.0, "event": "phase", "phase": "x"}]
        for result, bricked, unexpected, said in ((offline, True, True, "BRICK"),
                                                  (offline, False, True, "FAIL-UNEXPECTED"),
                                                  (offline, False, False, "NO-INTERNET"),
                                                  ([offline, "Stopped"], False, False, "FAIL"),
                                                  (["Stopped", offline], False, False, "NO-INTERNET"),
                                                  ("Stopped", True, True, "BRICK"),
                                                  ("Stopped", False, True, "FAIL-UNEXPECTED"),
                                                  ("Stopped", False, False, "FAIL")):
            with self.subTest(result=result, bricked=bricked), \
                    mock.patch.object(fs.Scenario, "unexpected", return_value=unexpected):
                self.assertEqual(self.verdict("True", result=result, bricked=bricked, special="NOT-FIRED", ran=True,
                                              events=crashed)["verdict"], said)

    def test_a_run_whose_fault_never_came_was_not_carried_on_elsewhere(self):
        # So its report names the backup this computer holds, no part of one read there.
        existing = fs.records.BACKUP_OUTCOMES["existing"][1]
        row = self.verdict("True", target="esphome", route="tasmota>esphome", step="I1", fault="crash",
                           then=fs.ELSEWHERE, special="NOT-REACHED", ran=True,
                           runs=f"--- a run\n    Backup:   {existing}\n")
        self.assertEqual(row["verdict"], "NOT-REACHED")

    def test_a_run_whose_tool_never_started_says_nothing_of_the_device(self):
        # Seen as "no report", and a FAIL: the emulator's container up, and not ready in time.
        row = self.verdict("True", result="no report", special="NOT-FIRED", ran=True, bricked=False, never_started=True)
        self.assertEqual((row["verdict"], row["notes"]["verdict_before_not_ready"]), ("HARNESS-ERROR", "FAIL"))
        self.assertTrue(fs.fault_verdicts.no_information(row))

    def test_what_a_run_showed_stands_though_a_later_ones_tool_never_started(self):
        # A brick, or a tool that ignored Ctrl-C twice, was in the notes of a row to run again, and lost.
        lost = {"result": "no report", "never_started": True}
        off = {"arg": fs.UNSEEN_OFF, "step": sorted(fs.REVIVE_STEPS)[0]}
        for given, bricked, unexpected, said in (
                ({}, True, False, "BRICK"), ({}, False, True, "FAIL-UNEXPECTED"), ({}, False, False, "HARNESS-ERROR"),
                ({"fault": "cancel", "arg": "new", "notes": {"ctrl_c_ignored": True}}, False, False, "FAIL-NOT-STOPPED"),
                ({"fault": "cancel", "arg": "new", "notes": {"ctrl_c_ignored": True}}, True, False, "BRICK"),
                ({"special": "FAIL-WROTE-FIRST"}, False, False, "FAIL-WROTE-FIRST"),
                ({"special": "NOT-FIRED"}, False, False, "HARNESS-ERROR"),
                # A second run never brought, a device kept off too late: no handling of either to blame.
                ({"fault": "second", "arg": "run", "notes": {"second_refused": True}}, False, False, "HARNESS-ERROR"),
                ({"fault": "second", "arg": "run"}, False, False, "FAIL-NOT-REFUSED"),
                ({"fault": "second", "arg": "run", "notes": {"not_applied": ["x"]}}, False, False, "HARNESS-ERROR"),
                (off, False, False, "FAIL-NOT-REVIVED"),
                ({**off, "notes": {"mistimed": True}}, False, False, "HARNESS-ERROR")):
            with self.subTest(given=given, bricked=bricked, unexpected=unexpected), \
                    mock.patch.object(fs.Scenario, "unexpected", return_value=unexpected):
                row = self.verdict("True", bricked=bricked, **lost, **given)
                self.assertEqual((row["verdict"], row["notes"]["emulator_not_ready"]), (said, True))
                self.assertEqual("verdict_before_not_ready" in row["notes"], said == "HARNESS-ERROR")

    def test_each_verdict_that_stands_and_no_other(self):
        # What a run before did or left undone, which no later run mends; the rest a lost run may have caused.
        stands = ("BRICK", "EXPECTED-BRICK", "FAIL-UNEXPECTED", "FAIL-NOT-STOPPED", "FAIL-WROTE-FIRST",
                  "FAIL-NOT-REFUSED", "FAIL-NOT-REVIVED", "FAIL-ASKED-AGAIN", "FAIL-BACKUP-RESTARTED",
                  "FAIL-ASKED-FIRMWARE", "FAIL-SENT-UNWANTED", "FAIL-NOT-STORED", "FAIL-TAKEN-FOR-CONVERSION")
        self.assertEqual(fs.SHOWN, set(stands))
        for verdict in (*stands, "FAIL", "FAIL-NOT-ASKED", "NOT-FIRED"):
            with self.subTest(verdict):
                row = self.verdict("True", special=verdict, bricked=False, never_started=True)
                self.assertEqual(row["verdict"], verdict if verdict in stands else "HARNESS-ERROR")

    def test_blips_or_loss_never_brought_are_nothing_the_phase_failed_to_ride_out(self):
        # The next run converts it: FAIL-RETRIED, of a phase nothing was done to.
        for fault, arg in (("blips", 3), ("lossy", "phase")):
            for given, said in (({"special": "NOT-REACHED", "ran": True}, "NOT-REACHED"),
                                ({"special": "NOT-FIRED", "ran": True}, "NOT-FIRED"),
                                ({"notes": {"not_applied": ["x"]}}, "NOT-FIRED"),
                                ({"notes": {"mistimed": "late"}}, "MISTIMED"), ({}, "FAIL-RETRIED"),
                                # The first blip came, and stopped the run.
                                ({"notes": {"not_applied": [fs.NO_SECOND_BLIP]}}, "FAIL-RETRIED"),
                                ({"notes": {"not_applied": [fs.NO_SECOND_BLIP, "x"]}}, "NOT-FIRED")):
                with self.subTest(fault=fault, given=given):
                    row = self.verdict("True", fault=fault, arg=arg, result=["Stopped", "Converted"], **given)
                    self.assertEqual(row["verdict"], said)

    def test_a_set_up_that_never_came_is_said_whatever_the_device_ended_on(self):
        # Killed at a point of its own first: nothing under test was tried, and FAIL was said after one run.
        offline = "Stopped: This computer could not reach eWeLink"
        for result, bricked, unexpected, said in (("Stopped", False, False, "NOT-FIRED"),
                                                  ("Converted", False, False, "NOT-FIRED"),
                                                  (offline, False, False, "NO-INTERNET"),
                                                  ("Stopped", True, False, "BRICK"),
                                                  ("Stopped", False, True, "FAIL-UNEXPECTED")):
            with self.subTest(result=result, bricked=bricked, unexpected=unexpected), \
                    mock.patch.object(fs.Scenario, "unexpected", return_value=unexpected):
                self.assertEqual(self.verdict("True", route="installer>sonoff", result=result, bricked=bricked,
                                              special="NOT-FIRED", set_up=True)["verdict"], said)
        for route, more in (("installer>sonoff", {}), ("nobackup>sonoff", {"putback": "handback"})):
            for notes, said in (({"later_not_reached": "S1 at 40"}, "NOT-REACHED"), ({}, "NOT-FIRED")):
                sc = fs.Scenario(24, {"id": "x", "route": route, "step": "R1", "fault": "outage", "arg": 30, "at": 40,
                                      **more}, "/dev/null")
                sc.notes.update(notes)
                with self.subTest(route=route, said=said), mock.patch.object(sc, "inject", return_value=False), \
                        mock.patch.object(sc, "run_tool", return_value=1) as ran, \
                        mock.patch.object(sc, "screen_result", return_value="Stopped"), \
                        mock.patch.object(sc, "finish") as finish:
                    sc.go_watched()
                    self.assertEqual((ran.call_count, finish.call_args.args[1], finish.call_args.kwargs),
                                     (1, said, {"set_up": True}))
                    self.assertTrue(sc.target)   # which its names are judged by: unset, an error of the suite's

    def test_a_fault_that_took_hold_once_its_step_was_over_is_no_pass(self):
        # Seen at D5, over 0.05 s after its point: 162 passes of a fault that came in the next step, or may have.
        events = [{"at": 100.0, "event": "began", "step": "R1"}, {"at": 110.0, "event": "done", "step": "R1"}]
        for took, converted, said in ((109.0, "Converted", "PASS"), (111.0, "Converted", "MISTIMED"),
                                      (111.0, "Stopped", "FAIL")):
            held = fs.fault_points.Landing()
            held.took(took)
            row = self.verdict("True", fault="outage", arg=30, result=converted, events=events, bricked=False,
                               landings=[(held, "outage", "R1", 40, 50.0)])
            with self.subTest(took=took, result=converted):
                self.assertEqual((row["verdict"], row["notes"]["took_hold"]), (said, [took]))
        # One that must stop, asking, has no pass of a crash that came late either.
        for took, said in ((109.0, "PASS"), (111.0, "MISTIMED")):
            held = fs.fault_points.Landing()
            held.took(took)
            row = self.verdict("True", fault="crash", then=fs.ELSEWHERE, result="Stopped", asked=True, bricked=False,
                               events=events, landings=[(held, "crash", "R1", 40, 50.0)])
            with self.subTest(took=took, asked=True):
                self.assertEqual(row["verdict"], said)

    def test_the_kill_that_sets_a_scenario_up_is_held_to_its_step_too(self):
        # Late, it left the device past where the scenario starts, whatever its own fault did then.
        events = [{"at": 80.0, "event": "began", "step": "S1"}, {"at": 90.0, "event": "done", "step": "S1"},
                  {"at": 100.0, "event": "began", "step": "R1"}, {"at": 110.0, "event": "done", "step": "R1"}]
        for set_up, said in ((89.0, "PASS"), (91.0, "MISTIMED")):
            landings = [(fs.fault_points.Landing(), "crash", "S1", 40, 50.0),
                        (fs.fault_points.Landing(), "outage", "R1", 40, 95.0)]
            for (held, *_), at in zip(landings, (set_up, 105.0)):
                held.took(at)
            row = self.verdict("True", fault="outage", arg=30, events=events, landings=landings)
            with self.subTest(set_up=set_up):
                self.assertEqual((row["verdict"], row["notes"]["took_hold"]), (said, [set_up, 105.0]))

    def test_a_cut_that_bricked_the_device_is_expected_only_where_it_was_meant_to_land(self):
        for at, said in (("inside", "EXPECTED-BRICK"), ("before", "BRICK")):
            with self.subTest(at=at), mock.patch.object(fs.Scenario, "landed", return_value="inside"):
                row = self.verdict("True", result="Stopped", step="D5w", at=at, bricked=True)
                self.assertEqual((row["verdict"], row["notes"].get("mistimed", False)), (said, at == "before"))

    def test_a_double_whose_second_never_came_and_never_converted_is_a_failure(self):
        # One fault tried, not two - but the device never converted: that
        # stands, a brick or a failure, never NOT-FIRED.
        double = {"fault": "double", "arg": "deviceoff-1"}
        self.assertIn(self.verdict("True", result="Failed", **double)["verdict"], ("BRICK", "FAIL"))

    def test_a_scenario_whose_emulator_was_killed_for_its_memory_cap_is_said_so(self):
        # Seen: C3 containers at their 256 MiB cap in three D5w@inside runs,
        # which a cap reached alone does not show were killed.
        killed = "low 0\nhigh 0\nmax 12\noom 1\noom_kill 1\n"
        row = self.verdict("True", memory_events=killed)
        self.assertEqual((row["verdict"], row["notes"]["oom_kills"], row["notes"]["verdict_before_oom"]),
                         ("OOM-KILLED", 1, "PASS"))
        self.assertEqual(self.verdict("True", memory_events="max 12\noom 0\noom_kill 0\n")["verdict"], "PASS")
        # A container started again since: QEMU killed with no power cut, as its serial output says.
        said = ("board: QEMU was killed by SIGKILL, not a restart of the device's own: the container over its "
                "memory cap (emu.sh), most likely\n===== device restarted itself 2026-11-29 10:00:00 =====\n")
        self.assertEqual(self.verdict("True", serial=said)["verdict"], "OOM-KILLED")
        cut = said.replace("restarted itself", "powered off")
        self.assertEqual(self.verdict("True", serial=cut)["verdict"], "PASS")

    def test_a_scenario_whose_qemu_ended_by_itself_does_not_pass(self):
        # As the Beken suite's on bekensim: the supervisor starts it again, and says the device restarted itself.
        said = ("board: QEMU was killed by SIGSEGV, not a restart of the device's own\n"
                "===== device restarted itself 2026-12-29 10:00:00 =====\n")
        row = self.verdict("True", serial=said)
        self.assertEqual((row["verdict"], row["notes"]["verdict_before_stop"], row["notes"]["emulator_stops"]),
                         (fs.fault_verdicts.EMULATOR_STOPPED, "PASS",
                          ["QEMU was killed by SIGSEGV, not a restart of the device's own"]))
        self.assertEqual(self.verdict("True", serial=said.replace("restarted itself", "powered off"))["verdict"], "PASS")

    def test_a_scenario_cut_off_by_the_batch_being_told_to_stop_writes_no_row(self):
        self.verdict("True", cut_off=True)
        self.assertEqual(self.written, [])
        self.verdict("True")
        self.assertEqual(len(self.written), 1)

    def test_a_stop_of_the_emulator_that_fails_after_the_row_is_noted_and_never_replaces_it(self):
        silent = fs.emulator_harness.DockerSilent("Docker did not answer stopping autoflash-emu-24")
        with mock.patch.object(fs.emulator_harness, "stop", side_effect=silent), \
                mock.patch("builtins.print") as printed:
            row = self.verdict("True")
        self.assertEqual(row["verdict"], "PASS")
        self.assertEqual([entry["verdict"] for entry in self.written], ["PASS"], "one row, written first")
        self.assertTrue(any("did not answer stopping" in str(call.args) for call in printed.call_args_list))

    def test_a_scenario_whose_emulator_was_started_again_from_outside_is_not_judged_on_the_device(self):
        # Seen: a batch's emulators stopped under it, the scenario carried on in a
        # fresh container with no DHCP record, and was given BAD-NAME.
        starts = containers("a", "b")
        starts.seen()
        row = self.verdict("True", starts=starts, notes={"bad_names": ["never asked DHCP"]})
        self.assertEqual(row["verdict"], fs.fault_verdicts.EMULATOR_RESTARTED)
        self.assertEqual((row["notes"]["emulator_restarted"], row["notes"]["verdict_before_restart"]), (True, "PASS"))
        self.assertEqual(self.verdict("True", starts=containers("a"))["verdict"], "PASS")
        starts = containers("a", "a", "b")
        starts.seen()
        starts.starting()   # the suite's own restart is not flagged
        self.assertEqual(self.verdict("True", starts=starts)["verdict"], "PASS")

    def test_one_lost_again_after_its_rerun_is_done_and_no_verdict_on_the_device(self):
        starts = containers("a", "b")
        starts.seen()
        row = self.verdict("True", starts=starts, earlier=[fs.fault_verdicts.EMULATOR_RESTARTED])
        self.assertEqual(row["verdict"], fs.fault_verdicts.EMULATOR_LOST_AGAIN)
        self.assertTrue(fs.fault_verdicts.done(row))
        self.assertEqual(row["notes"]["verdict_before_restart"], "PASS")

    def test_a_router_log_that_could_not_be_read_is_the_harness_error(self):
        starts = containers("a", "b", logs=[None])
        starts.starting()
        row = self.verdict("True", starts=starts)
        self.assertEqual((row["verdict"], row["notes"]["dhcp_log_unread"]), ("HARNESS-ERROR", True))

    def test_a_memory_cap_kill_with_the_router_log_unread_says_so(self):
        starts = containers("a", logs=[None])
        starts.starting()
        row = self.verdict("True", starts=starts, memory_events="oom_kill 1\n")
        self.assertEqual(row["verdict"], "OOM-KILLED")
        self.assertTrue(row["notes"]["dhcp_log_unread"])

    def test_a_memory_cap_kill_comes_before_a_restart_from_outside(self):
        starts = containers("a", "b")
        starts.seen()
        row = self.verdict("True", starts=starts, memory_events="oom_kill 1\n")
        self.assertEqual(row["verdict"], "OOM-KILLED")
        self.assertNotIn("emulator_restarted", row["notes"])

    def test_a_run_of_the_tool_does_not_start_an_emulator_once_the_batch_is_told_to_stop(self):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1", "fault": "crash", "arg": 1, "at": 40},
                         "/dev/null")
        sc.crew.terminated.set()
        with mock.patch.object(fs.batch_workers.Workers, "run_group") as call, tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(fs, "device_product", return_value="p"):
            sc.log = Path(tmp) / "scenario.log"
            with self.assertRaises(fs.batch_workers.BatchStopping):
                sc.run_tool("tasmota")
            with mock.patch.object(fs, "sh") as sh, self.assertRaises(fs.batch_workers.BatchStopping):
                sc.switch_on()
        call.assert_not_called()
        sh.assert_not_called()

    def test_a_run_of_the_tool_has_its_containers_in_the_batchs_registry(self):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1", "fault": "crash", "arg": 1, "at": 40},
                         "/dev/null")
        with mock.patch.object(fs.batch_workers.Workers, "run_group", return_value=0), tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(fs, "device_product", return_value="p"):
            sc.log = Path(tmp) / "scenario.log"
            sc.run_tool("tasmota")
        # --no-api: no API container beside it to wait for at a TERM, which never existed.
        self.assertEqual(sc.crew._containers, {"autoflash-emu-24"})

    def start_made(self, got_there=True, existing=b"old", serial=None):
        """make_start("start") with its run stood in for (its emulator never started): what the crew had
        registered as it ran, and the start's flash after (None where there is none)."""
        crew = fs.batch_workers.printing()
        registered, said = [], []
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fs, "OUT", Path(tmp)), \
                mock.patch.object(fs, "EMU", Path(tmp) / "emu"), \
                mock.patch.object(fs.emulator_cap, "take", return_value=[24]), \
                mock.patch.object(fs.emulator_cap, "hold", return_value=True), \
                mock.patch.object(fs, "DeviceMonitor"), mock.patch.object(fs, "device_internet"), \
                mock.patch.object(fs, "device_product", return_value="p"), \
                mock.patch.object(fs, "prepared", return_value=got_there):
            final = Path(tmp) / "emu" / "saved" / fs.saved("start")
            if existing:
                final.mkdir(parents=True)
                (final / "flash.bin").write_bytes(existing)

            def run(*args, **options):
                registered.append(set(crew._containers))
                if serial:
                    uart = Path(tmp) / "emu/state-24/logs/uart.log"
                    uart.parent.mkdir(parents=True)
                    uart.write_text(serial, encoding="utf-8")
                making = fs.saved_starts.making(final)
                making.mkdir(parents=True, exist_ok=True)
                (making / "flash.bin").write_bytes(b"new")
                return 0
            with mock.patch.object(fs.batch_workers.Workers, "run_group", side_effect=run):
                try:
                    fs.make_start("start", ["--fresh"], crew, recipe={"v": 1}, finish=lambda path: (path / "finished").touch())
                except SystemExit as stopped:
                    said.append(str(stopped))
                finally:
                    flash = final / "flash.bin"
                    after = (flash.read_bytes() if flash.exists() else None,
                             (final / "finished").exists(), fs.saved_starts.making(final).exists(),
                             fs.saved_starts.recipe_problem(final, {"v": 1}) is None if final.exists() else None)
        self.said = said
        return registered, crew, after

    def test_a_starting_devices_emulator_is_no_more_the_batchs_to_stop_once_its_run_has_ended(self):
        # The run's exit trap stopped it: left registered, a TERM later would wait out its deadline for it.
        registered, crew, _ = self.start_made()
        self.assertEqual(registered, [{"autoflash-emu-24"}])
        self.assertEqual(crew._containers, set())

    def test_a_start_made_takes_the_place_of_the_one_before_whole_with_its_recipe(self):
        _, _, (flash, finished, making, recipe) = self.start_made()
        self.assertEqual((flash, finished, making, recipe), (b"new", True, False, True))

    def test_a_start_whose_run_did_not_get_there_leaves_the_one_that_was_ready(self):
        _, _, (flash, finished, making, recipe) = self.start_made(got_there=False)
        self.assertRegex(self.said[0], "NOT MADE")
        self.assertEqual((flash, finished, making), (b"old", False, False))

    def test_a_start_whose_emulator_stopped_by_itself_leaves_the_one_that_was_ready(self):
        _, _, (flash, finished, making, recipe) = self.start_made(
            serial="board: QEMU was killed by SIGSEGV, not a restart of the device's own\n"
                   "===== device restarted itself 2026-12-29 10:00:00 =====\n")
        self.assertRegex(self.said[0], "NOT MADE: the emulator stopped by itself: QEMU was killed by SIGSEGV")
        self.assertEqual((flash, finished, making), (b"old", False, False))

    def test_a_run_that_is_sent_to_an_api_has_the_api_container_in_the_registry_too(self):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>readout", "step": "start", "fault": "none",
                              "arg": "unattended"}, "/dev/null")
        with mock.patch.object(fs.batch_workers.Workers, "run_group", return_value=0), tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(fs, "device_product", return_value="p"):
            sc.log = Path(tmp) / "scenario.log"
            sc.run_tool("readout")
        self.assertEqual(sc.crew._containers, {"autoflash-emu-24", "autoflash-emu-24-api"})

    def scenario_of_its_own(self):
        return fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1", "fault": "crash", "arg": 1,
                                "at": 40}, "/dev/null")

    def test_a_bug_of_the_suites_own_before_its_emulator_came_up_is_a_harness_error_not_an_emulator_never_up(self):
        # The worker's catch-all with no look made yet.
        sc = self.scenario_of_its_own()
        notes: dict = {}
        with mock.patch.object(fs.emulator_harness, "container_identity", return_value=fs.emulator_harness.GONE), \
                mock.patch.object(fs.emulator_harness, "container_file", return_value=""), \
                tempfile.TemporaryDirectory() as tmp:
            verdict = fs.fault_verdicts.judged_error(sc.starts, "x", KeyError("a bug"), notes,
                                                     Path(tmp, "results.jsonl"), "HARNESS-ERROR")
        self.assertEqual(verdict, "HARNESS-ERROR")
        self.assertNotIn("emulator_never_up", notes)
        self.assertIn("KeyError", notes["error"])

    def test_the_router_log_is_the_one_across_the_suites_own_restarts(self):
        sc = self.scenario_of_its_own()
        with mock.patch.object(fs.emulator_harness, "container_identity", return_value="a"), \
                mock.patch.object(fs.emulator_harness, "container_file", return_value="asked\n") as read:
            sc.starts.starting()
            self.assertEqual(sc.dhcp_log(), "asked\nasked\n")
        read.assert_called_with("autoflash-emu-24", f"{fs.ROUTER}/dnsmasq.log")

    def test_a_run_that_starts_the_emulator_is_not_a_restart_from_outside_and_one_from_outside_before_it_is(self):
        # The run starts a container where none is up, and --from and --fresh start it again.
        sc = self.scenario_of_its_own()
        with mock.patch.object(fs.batch_workers.Workers, "run_group", return_value=0), mock.patch.object(fs, "saved", return_value="s"), \
                mock.patch.object(fs, "carried_over", return_value={}), \
                mock.patch.object(fs, "device_product", return_value="p"), \
                mock.patch.object(fs.emulator_harness, "container_file", return_value=""), \
                tempfile.TemporaryDirectory() as tmp:
            sc.log = Path(tmp) / "scenario.log"
            fresh = containers(fs.emulator_harness.GONE, "a")   # none, then the one the run starts
            sc.starts = fresh
            sc.run_tool("tasmota")
            self.assertFalse(looked(fresh))
            for argument in ({"source": "start"}, {"fresh": True}):
                starts = containers("a", "a", "b", "b")   # looked at before, then started again by the run
                sc.starts = starts
                sc.run_tool("tasmota", **argument)
                self.assertFalse(looked(starts), argument)
            # Put there from outside between the runs: seen, and no run made at it, though it would
            # restart the emulator itself.
            starts = containers("a", "b", "c", "c")
            starts.seen()
            sc.starts = starts
            with mock.patch.object(fs.batch_workers.Workers, "run_group") as run, \
                    self.assertRaises(fs.emulator_harness.EmulatorLost):
                sc.run_tool("tasmota", fresh=True)
            run.assert_not_called()
            self.assertTrue(looked(starts))

    def tried_again(self, starts):
        """The runs again() made after a first that failed, with `starts` its emulator (looked at
        once already, as the scenario's first run did): how many, and whether it ended on
        EmulatorLost."""
        sc = self.scenario_of_its_own()
        sc.starts = starts
        with mock.patch.object(fs.batch_workers.Workers, "run_group", return_value=1) as run, \
                mock.patch.object(fs, "device_product", return_value="p"), \
                mock.patch.object(fs.emulator_harness.time, "sleep"), \
                mock.patch.object(sc, "screen_result", return_value="Stopped at stage"), \
                mock.patch.object(sc, "last_said", return_value=""), mock.patch.object(sc, "finish"), \
                tempfile.TemporaryDirectory() as tmp:
            sc.log = Path(tmp) / "scenario.log"
            try:
                sc.again([(1, "Stopped at stage")], "tasmota", [])
            except fs.emulator_harness.EmulatorLost:
                return run.call_count, True
        return run.call_count, False

    def test_a_scenario_whose_emulator_is_stopped_from_outside_tries_its_runs_no_more(self):
        # Seen with a `docker stop` from outside: each run again took its whole limit, at an
        # emulator not the scenario's. The first run again goes; the stop comes in it.
        starts = containers("a", "a", "a", fs.emulator_harness.GONE)
        starts.seen()
        self.assertEqual(self.tried_again(starts), (1, True))

    def test_the_runs_again_go_on_after_the_suites_own_restart_and_where_docker_does_not_answer(self):
        starts = containers("a", "a", "b")
        starts.seen()
        starts.starting()   # the suite's own stop and start, as lostapp-factory's
        starts.seen()
        self.assertEqual(self.tried_again(starts), (fs.MAX_RUNS - 1, False))
        self.assertFalse(starts.outside)
        starts = containers("a", None)
        starts.seen()
        self.assertEqual(self.tried_again(starts), (fs.MAX_RUNS - 1, False))

    def recovered(self, starts):
        """recover() after a run that advised the device switched off and on, `starts` its
        emulator: whether it switched it."""
        sc = self.scenario_of_its_own()
        sc.starts = starts
        with mock.patch.object(sc, "advised_to_switch", return_value=True), mock.patch.object(sc, "say"), \
                mock.patch.object(sc, "ex") as switched, mock.patch.object(fs.time, "sleep"):
            sc.recover()
        return switched.call_args_list == [mock.call(fs.DEVICE_CMD, "restart")]

    def test_a_recovery_goes_on_after_the_suites_own_restart_and_where_docker_does_not_answer(self):
        starts = containers("a", "a", "b")
        starts.seen()
        starts.starting()   # the suite's own stop and start, as lostapp-factory's
        starts.seen()
        self.assertTrue(self.recovered(starts))
        self.assertFalse(starts.outside)
        starts = containers("a", None)
        starts.seen()
        self.assertTrue(self.recovered(starts))

    def test_a_restart_from_outside_in_the_middle_of_a_run_that_started_the_emulator_is_found(self):
        # The run's own new container is the first, a `docker restart` after it is outside.
        now = ["a"]
        sc = self.scenario_of_its_own()
        sc.starts = fs.emulator_harness.EmulatorStarts(lambda: now[0], lambda: "")

        def run(*args, **kwargs):
            now[0] = "b"       # the run's own
            time.sleep(0.15)
            if again:
                now[0] = "c"   # and one from outside
                time.sleep(0.15)
            return 0
        with mock.patch.object(fs.batch_workers.Workers, "run_group", side_effect=run), mock.patch.object(fs, "saved", return_value="s"), \
                mock.patch.object(fs, "carried_over", return_value={}), \
                mock.patch.object(fs, "device_product", return_value="p"), \
                mock.patch.object(fs.emulator_harness, "container_file", return_value=""), \
                mock.patch.object(fs.emulator_harness, "POLL", 0.01), \
                tempfile.TemporaryDirectory() as tmp:
            sc.log = Path(tmp) / "scenario.log"
            for again in (False, True):
                now[0] = "a"
                sc.starts = fs.emulator_harness.EmulatorStarts(lambda: now[0], lambda: "")
                sc.starts.seen()
                sc.run_tool("tasmota", fresh=True)
                self.assertEqual(sc.starts.outside, again)

    def test_what_the_connection_log_cannot_read_is_said_once_until_it_was_read(self):
        stop = mock.Mock(wait=mock.Mock(side_effect=[False, False, False, False, True]))
        read = ["unread", "unread", "", "unread"]   # one emulator, as each round finds its connections
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(fs.emulator_harness, "docker", return_value=mock.Mock(stdout="autoflash-emu-1\n")), \
                mock.patch.object(fs, "conntrack", side_effect=lambda *a, **k: None if read.pop(0) == "unread" else ""), \
                mock.patch.object(fs, "device_addresses", return_value=["192.168.60.50"]):
            path = Path(tmp) / "connections.log"
            fs.log_connections(path, 1, stop)
            said = path.read_text(encoding="utf-8")
        self.assertEqual(said.count("connections cannot be read"), 2, "once, then once more after it was read")

    def test_the_devices_way_to_the_internet_is_shut_with_one_quick_try_in_a_clean_up(self):
        with mock.patch.object(fs.emulator_harness, "container_file", return_value="") as read, \
                mock.patch.object(fs.emulator_harness, "docker", return_value=mock.Mock()) as docker:
            fs.device_internet(24, False, quick=True)
        self.assertTrue(all(call.args[-1] is True for call in read.call_args_list))
        self.assertEqual(docker.call_args.kwargs["timeout"], fs.emulator_harness.QUICK)

    def test_one_killed_for_its_cap_again_says_the_cap_is_too_low_and_is_not_run_again(self):
        # Run again in every batch, one that always reaches its cap would never settle.
        killed = "oom_kill 1\n"
        self.assertEqual(self.verdict("True", memory_events=killed, earlier=["FAIL"])["verdict"], "OOM-KILLED")
        row = self.verdict("True", memory_events=killed, earlier=["OOM-KILLED", "FAIL"])
        self.assertEqual((row["verdict"], row["notes"]["verdict_before_oom"]), (fs.OOM_AGAIN, "PASS"))
        self.assertIn("too low", row["notes"]["oom"])
        self.assertTrue(fs.fault_verdicts.done(row))
        self.assertEqual(self.verdict("True", memory_events=killed, earlier=["OOM-KILLED"])["verdict"], fs.OOM_AGAIN)
        self.assertEqual(self.verdict("True", earlier=["OOM-KILLED"])["verdict"], "PASS")

    def test_memory_events_that_cannot_be_read_are_said_once_and_noted(self):
        # Docker on cgroup v1: no memory.events, so no kill would be counted.
        fs.MEMORY_EVENTS_UNREAD.clear()
        with mock.patch("builtins.print") as printed:
            rows = [self.verdict("True", memory_events=""), self.verdict("True", memory_events="")]
        self.assertEqual([row["verdict"] for row in rows], ["PASS", "PASS"])
        self.assertIn("unread", rows[1]["notes"]["memory_events"])
        said = [c.args[0] for c in printed.call_args_list if fs.MEMORY_EVENTS in str(c.args[0])]
        self.assertEqual(len(said), 1)
        self.assertNotIn("memory_events", self.verdict("True")["notes"])

    def test_a_run_whose_relay_switched_passes(self):
        self.assertEqual(self.verdict("True")["verdict"], "PASS")

    def test_the_s60s_meter_back_on_sonoffs_firmware_must_confirm_the_switch(self):
        """It is not left out there (fault_verdicts.SONOFF_METER_LEFT_OUT): a
        relay switched through eWeLink with the meter not read fails."""
        row = self.verdict("True", relay="Switches (through eWeLink)", meter="Not checked")
        self.assertEqual(row["verdict"], "FAIL-CHECKS")
        self.assertIn("the meter did not confirm the switch", row["notes"]["checks"])

    def test_a_build_of_its_own_must_end_on_the_build_the_tool_gives_the_device(self):
        own = {"own": "own", "refused": True, "refused_built": "own", "calibration": "c"}
        with mock.patch.object(fs, "published_build", return_value="the motor's"):
            self.assertEqual(self.verdict("True", target="esphome", route="esphome>esphome", step="start",
                                          fault="ownbuild", arg="replaced", notes=own,
                                          now=("the motor's", "c"))["verdict"], "PASS")

    def test_the_backup_line_of_a_run_begun_again_follows_its_backup_read(self):
        partial = f"--- a run\n    Backup:   Partial\n    Identity: {fs.SONOFF_IDENTITY['kept']}\n"
        new = dict(route="nobackup>sonoff", step="R1", runs=partial)
        self.assertEqual(self.verdict("True", events=[{"event": "phase", "phase": "backup"}], **new)["verdict"],
                         "PASS")
        self.assertEqual(self.verdict("True", **new)["verdict"], "FAIL-BACKUP-LINE")

    def test_tasmota_missing_is_put_back_on_the_way_to_tasmota_and_gone_through_on_the_others(self):
        # Seen: tasmota>sonoff and tasmota>esphome FAIL-NOT-PUT-BACK, though
        # the installer went through the safeboot (L2) and converted them.
        uploaded = f"[10:00:02] {fs.TASMOTA_UPLOADED} in 30.1s\n"
        lost = dict(fault="lostapp", step="start")
        for target in ("sonoff", "esphome"):
            with self.subTest(target):
                self.assertEqual(self.verdict("True", target=target, route=f"tasmota>{target}", arg="factory",
                                              **lost)["verdict"], "PASS")
        self.assertEqual(self.verdict("True", target="tasmota", route="tasmota>tasmota", arg="factory",
                                      **lost)["verdict"], "FAIL-NOT-PUT-BACK")
        self.assertEqual(self.verdict("True", target="tasmota", route="tasmota>tasmota", arg="factory",
                                      logged=uploaded, **lost)["verdict"], "PASS")
        self.assertEqual(self.verdict("True", target="tasmota", route="tasmota>tasmota", arg="switched",
                                      logged=uploaded, **lost)["verdict"], "FAIL-REPLACED")

    def elsewhere(self, said, backup=True, logged=""):
        return self.verdict("True", target="esphome", route="sonoff>esphome", step="D5", fault="crash",
                            then=fs.ELSEWHERE, backup=backup, logged=logged,
                            runs=f"--- a run\n--- carried on\n{said}\n")["verdict"]

    def test_carried_on_elsewhere_as_its_own_log_says_not_the_screen_passes(self):
        # The record's words are the run's log's alone (seen: FAIL-NOT-CARRIED
        # on the TH Elite, the run carried on and converted).
        logged = f"[10:00:02]     {fs.fault_verdicts.CARRIED_BY_RECORD}: to ESPHome\n"
        self.assertEqual(self.elsewhere("    Firmware:   ESPHome", logged=logged), "PASS")

    def test_carried_on_elsewhere_and_put_back_on_esphome_is_held_to_esphome(self):
        carried = f"    {fs.fault_verdicts.CARRIED_BY_RECORD}: to Sonoff's firmware\n    Firmware:   ESPHome\n"
        put_back = dict(target="sonoff", relay="Switches (meter confirms)", route="esphome>sonoff", step="D5",
                        fault="crash", then=fs.ELSEWHERE,
                        backup=True, runs=f"--- a run\n--- carried on\n{carried}\n")
        self.assertEqual(self.verdict("True", final="esphome", **put_back)["verdict"], "PASS")
        self.assertEqual(self.verdict("True", **put_back)["verdict"], "FAIL-WRONG-FIRMWARE")

    def test_carried_on_elsewhere_by_its_record_to_its_firmware_with_a_backup_passes(self):
        carried = f"    {fs.fault_verdicts.CARRIED_BY_RECORD}: to ESPHome\n    Firmware:   ESPHome\n"
        self.assertEqual(self.elsewhere(carried), "PASS")
        self.assertEqual(self.elsewhere(carried, backup=False), "FAIL-NO-BACKUP")
        self.assertEqual(self.elsewhere(carried.replace("Firmware:   ESPHome", "Firmware:   Tasmota")),
                         "FAIL-WRONG-FIRMWARE")
        self.assertEqual(self.elsewhere("    Firmware:   ESPHome"), "FAIL-NOT-CARRIED")
        self.assertEqual(self.elsewhere(carried + "Which firmware should the device have"), "FAIL-ASKED-FIRMWARE")

    def test_a_run_whose_checks_failed_is_its_own_failure_saying_what_they_found(self):
        # Every run back to Sonoff's firmware before 83c517d: the relay asked
        # through eWeLink before the device was there, and judged PASS.
        row = self.verdict("False", relay="Could not be checked")
        self.assertEqual(row["verdict"], "FAIL-CHECKS")
        self.assertEqual(row["notes"]["checks"], "Checks passed: False; Relay: Could not be checked")

    def test_an_end_of_run_check_its_fault_missed_proves_nothing(self):
        end = dict(route="tasmota>esphome", target="esphome", step=fs.END_CHECK_STEP, fault="outage", arg=30)
        self.assertEqual(self.verdict("True", **end)["verdict"], "NOT-FIRED")
        check, answered = {"at": 1, "event": "phase", "phase": output.END_CHECK}, {"at": 2, "event": "answered", "seconds": 25}
        self.assertEqual(self.verdict("True", events=[check, answered], **end)["verdict"], "PASS")
        # Slow to answer as the check began, before the point its fault comes by.
        self.assertEqual(self.verdict("True", events=[answered, check], **end)["verdict"], "NOT-FIRED")
        self.assertEqual(self.verdict("False", relay="Could not be checked", **end)["verdict"], "FAIL-CHECKS")

    def test_a_device_with_no_backup_must_be_reported_keeping_its_own_identity(self):
        self.assertEqual(self.verdict("True", route="nobackup>sonoff")["verdict"], "FAIL-IDENTITY")
        # Not where a put-back had no identity to be had, and went back to Tasmota.
        self.assertEqual(self.verdict("True", route="nobackup>sonoff", target="tasmota", step="T2",
                                      putback="handback")["verdict"], "PASS")

    def test_a_last_run_that_found_nothing_to_convert_has_no_identity_to_report(self):
        # nobackup>sonoff:R2:cancel-new: cancelled as Sonoff's firmware was
        # checked, then started again afresh; that run makes no report.
        row = self.verdict("True", route="nobackup>sonoff", result="Converted (already: nothing to convert)")
        self.assertEqual(row["verdict"], "PASS")

    def test_a_stage_s_failed_try_left_on_the_screen_is_its_own_failure(self):
        rule = "=" * 72
        screen = (f"{rule}\nThe screen at the end of the run (100x40):\n{rule}\n"
                  "Stage 13 - Staging startup firmware - Stopped\n"
                  "Stage 13 - Staging startup firmware - Complete\n"
                  f"{rule}\nExit code 0 - finished\n")
        row = self.verdict("True", runs="--- run --firmware sonoff\n" + screen)
        self.assertEqual(row["verdict"], "FAIL-SCREEN")
        self.assertEqual(len(row["notes"]["screen"]), 1)
        # An earlier release's run is out already: not this checkout's to judge.
        self.assertEqual(self.verdict("True", runs="--- run --code=/tmp/v2.3.0 --firmware sonoff\n" + screen
                                      + "--- run --firmware sonoff\n")["verdict"], "PASS")
        # The run that carries a legacy run on puts this checkout back (--code=
        # its own path): it is this checkout's, and judged.
        self.assertEqual(self.verdict("True", runs=f"--- run --code={fs.REPO} --firmware sonoff\n" + screen)
                         ["verdict"], "FAIL-SCREEN")

    def test_a_conversion_an_earlier_release_began_must_end_on_this_ones_tasmota(self):
        legacy = dict(target="tasmota", route="sonoff>tasmota", fault="legacy", arg="v2.0.2", step="F4")
        self.assertEqual(self.verdict("True", release=fs.OFFICIAL_TASMOTA_VERSION, **legacy)["verdict"], "PASS")
        row = self.verdict("True", release="15.6.0", **legacy)
        self.assertEqual((row["verdict"], row["notes"]["release"]), ("FAIL-NOT-LATEST", "tasmota 15.6.0"))
        # And on ESPHome: its release, this project's own.
        to_esphome = dict(legacy, target="esphome", route="sonoff>esphome", step="I2")
        self.assertEqual(self.verdict("True", release=fs.LATEST["esphome"], **to_esphome)["verdict"], "PASS")
        self.assertEqual(self.verdict("True", release="2026.9.0-1", **to_esphome)["verdict"], "FAIL-NOT-LATEST")
        # Only a legacy run is asked: any other converts with this release from the start.
        self.assertEqual(self.verdict("True", release="15.6.0", target="tasmota", route="esphome>tasmota")
                         ["verdict"], "PASS")

    def test_esphomes_release_is_asked_of_its_api_from_the_emulated_computer(self):
        import json
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>esphome", "step": "I2", "fault": "legacy",
                              "arg": "v2.0.2", "at": 40}, "/dev/null")
        for answer, release in (({"project_name": fs.DEVICE.esphome_project, "project_version": "2026.10.0-1"},
                                 "2026.10.0-1"),
                                ({"project_name": "someone.else", "project_version": "1.0"}, None)):
            with mock.patch.object(sc, "ex", return_value=mock.Mock(stdout=json.dumps(answer) + "\n")) as ex:
                self.assertEqual(sc.esphome_release(), release)
            self.assertIn("api_device_info", ex.call_args.args[-1])
        with mock.patch.object(sc, "ex", return_value=mock.Mock(stdout="null\n")), mock.patch.object(fs.time, "sleep"):
            self.assertIsNone(sc.esphome_release())   # not answering, after a few tries

    def test_checks_the_emulator_cannot_run_are_no_failure(self):
        # Back on Sonoff's with no eWeLink device id kept: neither relay nor
        # meter tried, so the S60's meter has nothing to confirm.
        never = dict(relay="not checked", meter="not checked")
        self.assertEqual(self.verdict("Not run", target="sonoff", **never)["verdict"], "PASS")
        self.assertEqual(self.verdict("Not run", target="tasmota", **never)["verdict"], "FAIL-CHECKS")

    def test_a_meter_that_read_nothing_fails_on_the_device_with_one(self):
        """As the S60's did in every suite while its emulated meter was unwired."""
        unread = dict(target="esphome", route="sonoff>esphome", relay="Switches (meter unchanged)", meter="No readings")
        row = self.verdict("Pass", **unread)
        self.assertEqual((row["verdict"], row["notes"]["checks"]),
                         ("FAIL-CHECKS", "the meter did not confirm the switch; Relay: Switches (meter unchanged); "
                                         "Power meter: No readings"))
        # A device with none has no meter to read: its relay switching passes.
        with mock.patch.object(fs, "DEVICE", fs.kinds.SONOFF_TH_ELITE):
            self.assertEqual(self.verdict("Pass", **dict(unread, relay="Switches"))["verdict"], "PASS")

    def test_a_cse7761_tasmota_missed_is_named_as_the_emulator_miss_it_is(self):
        unread = dict(target="tasmota", route="sonoff>tasmota", relay="Switches (meter unchanged)", meter="No readings")
        failed = "the meter did not confirm the switch; Relay: Switches (meter unchanged); Power meter: No readings"
        boot = "00:00:00.737 NRG: Init driver 19\n"
        with mock.patch.object(fs, "DEVICE", fs.kinds.SONOFF_DUALR3):
            row = self.verdict("Pass", serial=boot, **unread)
            self.assertEqual((row["verdict"], row["notes"]["checks"]),
                             ("FAIL-CHECKS", f"{failed}\n    {fs.fault_verdicts.CSE7761_MISSED}"))
            found = self.verdict("Pass", serial=boot + "00:00:04.651 C61: CSE7761 found\n", **unread)
            self.assertEqual((found["verdict"], found["notes"]["checks"]), ("FAIL-CHECKS", failed))


class BadImageTests(unittest.TestCase):
    """An image the device refuses (badimage-once): sent spoilt by the first run,
    then whole by a run after, as the Beken suite has it."""

    def test_tried_at_each_step_whose_image_the_device_checks(self):
        self.assertEqual([sc["id"] for sc in fs.scenarios() if sc["fault"] == "badimage" and not fs.is_readout(sc["route"])],
                         [f"{route}:{step}:badimage-once" for route, (_, _, steps) in fs.ROUTES.items()
                          for step in steps if step in fs.BAD_IMAGE_STEPS])
        self.assertLessEqual({"S1", "I1", "X3", "L2"}, fs.BAD_IMAGE_STEPS)

    def test_spoilt_by_the_first_run_then_the_device_converted_by_the_next(self):
        for spoilt in (True, False):
            sc = fs.Scenario(24, {"id": "sonoff>tasmota:S1:badimage-once", "route": "sonoff>tasmota", "step": "S1",
                                  "fault": "badimage", "arg": "once", "at": 40}, "/dev/null")
            with self.subTest(spoilt=spoilt), mock.patch.object(sc, "run_tool", return_value=1) as run, \
                    mock.patch.object(sc, "screen_result", return_value="Stopped at stage"), \
                    mock.patch.object(sc, "spoilt_sent", return_value=spoilt), \
                    mock.patch.object(sc, "again") as again:
                sc.go_badimage()
            self.assertEqual(run.call_args.args, ("tasmota", ["--simulate-bad-image", "S1"]))
            self.assertEqual(run.call_args.kwargs, {"source": fs.AFTER_CLOUD["sonoff>tasmota"][0]})   # past the cloud
            self.assertEqual(again.call_args.args[1:], ("tasmota", []))   # whole from here on
            self.assertEqual(again.call_args.kwargs["untried"], None if spoilt else "NOT-FIRED")


class OwnBuildTests(unittest.TestCase):
    """ownbuild-replaced: a build of its own put on the device, as a builder
    that adopted it would; then the tool, as the Beken suite has it."""

    def test_one_from_esphome_as_the_beken_suites(self):
        self.assertEqual([sc["id"] for sc in fs.scenarios() if sc["fault"] == "ownbuild"],
                         ["esphome>esphome:start:ownbuild-replaced"])

    def go(self, own, builds, said="It is a build of its own"):
        sc = fs.Scenario(24, {"id": "esphome>esphome:start:ownbuild-replaced", "route": "esphome>esphome",
                              "step": "start", "fault": "ownbuild", "arg": "replaced", "at": 40}, "/dev/null")
        builds = iter(builds)
        with mock.patch.object(sc, "run_tool", return_value=0) as run, \
                mock.patch.object(sc, "screen_result", return_value="Converted (already: nothing to convert)"), \
                mock.patch.object(sc, "address", return_value="192.0.2.50"), \
                mock.patch.object(sc, "in_computer", return_value=own) as self.asked, \
                mock.patch.object(sc, "esphome_now", side_effect=lambda: (next(builds), "stock store")), \
                mock.patch.object(sc, "last_said", return_value=said), mock.patch.object(fs.time, "sleep"), \
                mock.patch.object(fs.time, "time", side_effect=itertools.count(0, 10)), \
                mock.patch.object(sc, "again") as again, mock.patch.object(sc, "finish") as finish:
            sc.go_ownbuild()
        return sc, run, again, finish

    def test_its_own_build_on_then_left_be_then_replaced(self):
        own = "2026-11-10 16:55:44 +0000"
        sc, run, again, finish = self.go(own, ["published", own, own])
        self.assertEqual([call.args for call in run.call_args_list],
                         [("esphome",), ("esphome",), ("esphome", ["--replace-own-build"])])
        self.assertEqual(run.call_args_list[0].kwargs, {"source": "suite-esphome"})
        self.assertEqual(again.call_args.args[1:], ("esphome", ["--replace-own-build"]))
        self.assertEqual((sc.notes["own"], sc.notes["refused"], sc.notes["refused_built"]), (own, True, own))

    def test_a_build_of_its_own_that_never_started_is_not_fired(self):
        sc, run, again, finish = self.go("2026-11-10 16:55:44 +0000", ["published"] * 100)
        self.assertEqual(finish.call_args.args[1], "NOT-FIRED")
        self.assertEqual(run.call_count, 1)

    def test_a_motor_copys_own_build_is_made_from_and_replaced_by_the_motors(self):
        # Seen: ownbuild-replaced FAIL-NOT-REPLACED on the Dual R3's motor
        # copy, its own build made from the relays' build, then held to it,
        # where --replace-own-build rightly put the motor's back.
        dualr3 = kinds.find("sonoff-dualr3")
        for drives, wanted in ((True, "motor"), (False, "relays")):
            with self.subTest(drives=drives), mock.patch.object(fs, "DEVICE", dualr3), \
                    mock.patch.object(fs, "drives_motor", return_value=drives):
                self.go(None, ["published"])
                self.assertEqual(self.asked.call_args.args[-1], wanted)
                self.assertEqual(fs.published_build(), fs.espressif_images.image_pin(dualr3, drives)["built"])
        self.assertNotEqual(*(fs.espressif_images.image_pin(dualr3, motor)["built"] for motor in (True, False)))

    def test_a_device_drives_a_motor_as_its_sonoff_backup_says(self):
        dualr3 = kinds.find("sonoff-dualr3")
        with tempfile.NamedTemporaryFile() as flash, mock.patch.object(fs, "backup_flash", return_value=Path(flash.name)):
            for settings, drives in (({"deviceMode": 2}, True), ({"deviceMode": fs.motor.SONOFF_RELAYS}, False),
                                     (None, False)):
                with self.subTest(settings=settings), mock.patch.object(fs, "DEVICE", dualr3), \
                        mock.patch.object(fs.motor, "sonoff_settings", return_value=settings):
                    self.assertIs(fs.drives_motor(), drives)
            with mock.patch.object(fs, "DEVICE", kinds.SONOFF_S60):
                self.assertFalse(fs.drives_motor())

    def test_the_end_is_judged_by_the_shared_own_build_problem(self):
        notes = {"own": "b", "refused": True, "refused_built": "b", "built_now": "b",
                 "calibration": "c", "calibration_now": "c"}
        self.assertEqual(fs.own_build.problem(notes, "a"), "FAIL-NOT-REPLACED")


class ReadoutScenarioTests(unittest.TestCase):
    """Readouts (cli.py readout): of a stock device, faulted where it matters
    most, and of a converted device, which must read its first stage alone."""

    def scenario(self, route="sonoff>readout", step="read", fault="crash", arg=1):
        sc = fs.Scenario(24, {"id": fs.sid(route, step, fault, arg), "route": route, "step": step,
                              "fault": fault, "arg": arg, "at": 40}, "/dev/null")
        sc.started = 0
        sc.starts = containers("a")   # its emulator up, no Docker asked
        return sc

    def test_the_readouts_listed_each_on_the_stub(self):
        readouts = [sc for sc in fs.scenarios() if sc["route"].endswith(">readout")]
        self.assertEqual([sc["id"] for sc in readouts], [
            "sonoff>readout:start:none-unattended", "sonoff>readout:read:deviceoff-1", "sonoff>readout:read:outage-30",
            "sonoff>readout:read:crash-1", "sonoff>readout:back:deviceoff-1", "sonoff>readout:back:outage-30",
            *(fs.sid("sonoff>readout", step, fault, arg) for step, fault, arg in fs.READOUT_MORE_FAULTS),
            "sonoff>readout:start:badimage-once",
            "sonoff>readout:read:crash-1-then-sonoff", "sonoff>readout:read:crash-1-then-readout",
            "sonoff>readout:read:crash-1-then-sonoff-elsewhere",
            "tasmota>readout:start:none-first-stage"])
        self.assertEqual({fs.kind_of(sc) for sc in readouts}, {"stub"})   # signed in, and the bridge sent, there

    def test_a_readout_is_run_as_one_and_one_of_a_converted_device_given_the_devices_address(self):
        sc = self.scenario()
        with mock.patch.object(fs.batch_workers.Workers, "run_group", return_value=0) as call:
            sc.run_tool("readout", fresh=True)
            sc.run_tool("readout", ["--device-ip", fs.DEVICE_IP], source="suite-tasmota")
        stock, converted = (c.args[0] for c in call.call_args_list)
        self.assertIn("--readout", stock)
        self.assertNotIn("--firmware", stock)
        self.assertEqual(stock[-1], "--")   # found as a person without its address finds it
        self.assertEqual(converted[-3:], ["--", "--device-ip", fs.DEVICE_IP])
        script = (fs.REPO / "tools/espressif/emulator/unattended-test.sh").read_text(encoding="utf-8")
        self.assertIn("--readout) driver_args+=(--command readout)", script)

    def readout_says(self, restarts=True):
        """What readout_espressif says from the read to the device back on Sonoff's
        firmware: restarted by its bridge, or (`restarts` False) by the person."""
        from contextlib import ExitStack, nullcontext
        from tools.autoflash import output, prompts, readout_espressif
        said, self.events = [], []
        installer, dump = readout_espressif.installer, readout_espressif.dump_stock_flash
        with ExitStack() as stack:
            for owner, name, kwargs in (
                    (output, "say", {"side_effect": said.append}),
                    (output, "event", {"side_effect": lambda name, **fields: self.events.append((name, fields))}),
                    # On a terminal a wait is shown, not logged.
                    (output, "log_only", {"side_effect": said.append}),
                    (output, "working", {"side_effect": lambda text: nullcontext()}),
                    (output, "transient_begin", {}), (output, "transient_end", {}),
                    (prompts, "section", {"side_effect": lambda title, lines: said.extend([title, *lines])}),
                    (prompts, "wait_for_key", {}),
                    (prompts, "warning_box", {}), (prompts, "require_word", {"return_value": True}),
                    (installer, "back_on_sonoff", {"return_value": True}),
                    (installer, "bridge_answers", {"return_value": False}),
                    (installer, "restart_bridge", {"return_value": restarts}),
                    (installer.arrival, "sonoff_answers", {"return_value": True}),
                    (installer.time, "sleep", {}),
                    (dump, "read_dump", {"return_value": (b"", b"", {})}),
                    (dump, "summary", {"return_value": []}),
                    (dump, "read_info", {"return_value": b""}),
                    (readout_espressif, "find_bridge", {"return_value": fs.DEVICE_IP}),
                    (readout_espressif, "firewall", {}), (readout_espressif, "hostsys", {}),
                    (readout_espressif.safety_locks, "lifted", {}),
                    (readout_espressif.safety_locks, "say_lock_back", {}),
                    (readout_espressif.build_vendor_ota, "build_wrapper", {"return_value": b"ota"}),
                    (readout_espressif.build_vendor_ota, "app_version", {"return_value": "1"})):
                stack.enter_context(mock.patch.object(owner, name, **kwargs))
            tmp = stack.enter_context(tempfile.TemporaryDirectory())
            ctx = mock.Mock(dir=Path(tmp))
            inputs = {}
            ctx.state.set_input.side_effect = inputs.__setitem__
            ctx.state.input.side_effect = inputs.get
            chip = mock.Mock(bridge_app=mock.Mock(return_value=b"app"))
            readout_espressif.read_out(ctx, chip, "FWSW-E32S60-S60-ESP32C3FN4", "1.2.0", "1000abcdef")
            readout_espressif.back_on_sonoff(ctx)
        return "\n".join(f"[10:00:00] {line}" for line in said)

    def test_each_phase_is_timed_from_what_the_readout_says(self):
        import re
        for restarts in (True, False):
            with self.subTest(restarts=restarts):
                said = self.readout_says(restarts)
                for phase in ("read", "back"):
                    self.assertRegex(said, fs.STARTS[phase], phase)
                    self.assertRegex(said, fs.ENDS[phase], phase)
                    self.assertLess(re.search(fs.STARTS[phase], said).start(),
                                    re.search(fs.ENDS[phase], said).start())
                # Where the bridge will not restart it, the person is asked to, as the run waits.
                self.assertEqual(bool(fs.READOUT_SWITCH.search(said)), not restarts)

    def test_each_phase_is_timed_from_the_readouts_events(self):
        for restarts in (True, False):
            with self.subTest(restarts=restarts):
                self.readout_says(restarts)
                phases = [fields["phase"] for name, fields in self.events if name == "phase"]
                for phase in ("read", "back"):
                    self.assertLess(phases.index(fs.STARTS_AT[phase][1]), phases.index(fs.ENDS_AT[phase][1]), phase)

    def test_a_fault_putting_sonoff_back_lands_as_its_firmware_starts(self):
        # At 18 s of a phase that lasted 4 s, 40% fell after its end
        # (NOT-FIRED): now as Sonoff's firmware says it starts.
        marks, _ = fs.point("back", 40)
        self.assertEqual(marks[0], {"event": "phase", "phase": "back"})
        self.assertRegex("I (31) [BUILD TIME] Oct 2023", marks[1]["serial"])

    def test_the_person_switches_the_device_off_and_on_where_the_readout_asks_by_its_events(self):
        import threading
        sc = self.scenario()
        stop = threading.Event()
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "run.log")
            events = Path(tmp, output.EVENTS)

            def write(*items):
                events.write_text("".join(json.dumps({"at": 0, "event": e, **f}) + "\n" for e, f in items),
                                  encoding="utf-8")
            started = [("run", {}), ("phase", {"phase": "read"})]
            looks = iter([lambda: write(*started),
                          lambda: write(*started, ("switch", {"now": True, "key": True}))])

            def logs(state):
                step = next(looks, None)
                if step is None:
                    stop.set()
                    return []
                step()
                return [(1.0, log, "words that say nothing")]
            with mock.patch.object(sc, "ex", return_value=mock.Mock(stdout="", returncode=0)) as ex, \
                    mock.patch.object(fs, "run_logs", side_effect=logs), mock.patch.object(stop, "wait"):
                sc.person(stop)
        self.assertIn(mock.call(fs.DEVICE_CMD, "restart"), ex.call_args_list)
        self.assertEqual(sc.notes["switched"], 1)

    def test_the_person_switches_the_device_off_and_on_where_the_readout_asks(self):
        import threading
        sc = self.scenario()
        stop = threading.Event()
        asked = "[10:00:00] Read. Now put it back on its Sonoff firmware\n" \
                "[10:00:00]     Switch it off for five seconds, then on (a wall switch at its breaker).\n"
        looks = iter([[(1.0, Path("run.log"), "=== run started ===\n")], [(1.0, Path("run.log"), asked)]])

        def logs(state):
            found = next(looks, None)
            if found is None:
                stop.set()
                return []
            return found
        with mock.patch.object(sc, "ex", return_value=mock.Mock(stdout="", returncode=0)) as ex, \
                mock.patch.object(fs, "run_logs", side_effect=logs), mock.patch.object(stop, "wait"):
            sc.person(stop)
        self.assertIn(mock.call(fs.DEVICE_CMD, "restart"), ex.call_args_list)
        self.assertEqual(sc.notes["switched"], 1)

    def test_after_a_crash_the_readout_is_run_again_as_the_run_advised(self):
        sc = self.scenario()
        sc.fired = 1.0   # the crash came while the read was under way
        # Killed, it said nothing; run again, it found the device on the bridge.
        advice = ["the device is on this tool's installer from an earlier run ... switch the device off and on", ""]
        with mock.patch.object(fs.threading, "Thread"), mock.patch.object(fs.time, "sleep"), \
                mock.patch.object(sc, "run_tool", side_effect=[137, 1, 0]) as runs, \
                mock.patch.object(sc, "readout_result", return_value="no readout"), \
                mock.patch.object(sc, "readout_done", side_effect=[False, False, False, True]), \
                mock.patch.object(sc, "last_said", side_effect=advice[::-1]), \
                mock.patch.object(sc, "ex") as ex, mock.patch.object(sc, "finish_readout") as finish:
            sc.go_readout()
        self.assertEqual([c.args[0] for c in runs.call_args_list], ["readout"] * 3)
        self.assertEqual(ex.call_args_list, [mock.call(fs.DEVICE_CMD, "restart")])
        self.assertEqual([code for code, _ in finish.call_args.args[0]], [137, 1, 0])

    def test_a_fault_that_never_came_proves_nothing(self):
        sc = self.scenario()
        with mock.patch.object(fs.threading, "Thread"), mock.patch.object(sc, "run_tool", return_value=0), \
                mock.patch.object(sc, "readout_result", return_value="Readout kept, not sent"), \
                mock.patch.object(sc, "readout_done", return_value=True), \
                mock.patch.object(sc, "finish_readout") as finish:
            sc.go_readout()
        self.assertEqual(finish.call_args.args[1], "NOT-FIRED")

    def test_a_readout_whose_fault_never_came_is_run_again_until_it_is_done(self):
        # The device given the time to start again too: looked at once, a good readout was FAIL-NOT-SONOFF.
        for given in ({"fault": "double", "arg": "outage-30"}, {"fault": "cancel", "arg": "new"},
                      {"fault": "crash", "arg": 1, "then": "readout"}, {"fault": "badimage", "arg": "once"}):
            then, done = given.pop("then", None), iter([False, True])
            sc = self.scenario(**given)
            sc.sc.update({"then": then} if then else {})
            sc.notes["not_reached"] = "read at 40"
            with self.subTest(given), mock.patch.object(fs.threading, "Thread") as threads, \
                    mock.patch.object(sc, "run_tool", return_value=0) as runs, \
                    mock.patch.object(sc, "readout_result", return_value="no readout"), \
                    mock.patch.object(sc, "spoilt_sent", return_value=False), \
                    mock.patch.object(sc, "recover", return_value=False), \
                    mock.patch.object(sc, "readout_done", side_effect=lambda done=done: next(done)), \
                    mock.patch.object(sc, "finish_readout") as finish:
                sc.go_readout()
            self.assertEqual(threads.call_count, given["fault"] != "badimage")   # no other fault brought
            self.assertEqual([call.args[:2] for call in runs.call_args_list][1:], [("readout", [])])
            self.assertEqual(finish.call_args.args[1], "NOT-FIRED" if given["fault"] == "badimage" else "NOT-REACHED")

    def verdict(self, route="sonoff>readout", kept=(), firmware="sonoff", left=(), fault="crash", arg=1,
                bricked=False, special=None, landings=(), result="Readout kept, not sent", **notes):
        sc = self.scenario(route=route, fault=fault, arg=arg)
        sc.target = "sonoff" if route == "sonoff>readout" else "tasmota"
        sc.landings = list(landings)
        sc.memory = mock.Mock(note=mock.Mock(return_value={}))
        sc.notes.update(notes)
        with mock.patch.object(sc, "leftovers", return_value=list(left)), \
                mock.patch.object(sc, "names_seen", return_value=([], [])), \
                mock.patch.object(fs.fault_verdicts, "name_problems", return_value=[]), \
                mock.patch.object(sc, "readout_kept", return_value=None if kept is None else list(kept)), \
                mock.patch.object(sc, "firmware_now", return_value=firmware), \
                mock.patch.object(sc, "bricked", return_value=bricked), mock.patch.object(fs, "run_logs", return_value=[]), \
                mock.patch.object(sc, "keep", side_effect=lambda results, verdict, left: verdict):
            return sc.finish_readout([(0, one) for one in ([result] * 2 if isinstance(result, str) else result)],
                                     special)   # the fault's run, and one after

    def test_a_double_whose_second_never_came_is_not_fired_unless_the_readout_failed(self):
        # Seen: 173 of 210 doubles passed in one run, the second never
        # brought, and nothing said so: it tried one fault, not two. A first
        # that bricked the device or lost the readout says so all the same.
        double = {"fault": "double", "arg": "outage-30"}
        self.assertEqual(self.verdict(**double), "NOT-FIRED")
        self.assertEqual(self.verdict(**double, **{fs.fault_verdicts.SECOND_CUT: True}), "PASS")
        self.assertEqual(self.verdict(kept=["no efuse.bin.xz"], **double), "FAIL-READOUT")
        self.assertEqual(self.verdict(firmware="installer", **double), "FAIL-NOT-SONOFF")
        self.assertEqual(self.verdict(firmware="installer", bricked=True, **double), "BRICK")
        self.assertEqual(self.verdict(left=["firewall rule"], **double), "LEFTOVER")

    def test_a_readout_stopped_as_this_computer_was_offline_is_no_failure_of_the_tools(self):
        offline = "Stopped: This computer could not reach eWeLink"
        for given, said in (({"kept": None}, "NO-INTERNET"), ({"kept": None, "special": None}, "FAIL-READOUT"),
                            ({"kept": None, "bricked": True, "firmware": ""}, "BRICK"), ({}, "NOT-FIRED")):
            with self.subTest(given):
                self.assertEqual(self.verdict(**{"special": "NOT-FIRED", "result": offline, **given}), said)
        # One run of several was enough, and hid what the tool stopped on in the last.
        self.assertEqual(self.verdict(special="NOT-FIRED", kept=None, result=[offline, "Stopped: x"]), "FAIL-READOUT")
        with mock.patch.object(fs.Scenario, "unexpected", return_value=True):
            self.assertEqual(self.verdict(special="NOT-FIRED", kept=None, result=offline), "FAIL-UNEXPECTED")

    def test_a_fault_in_a_readout_is_held_to_its_step(self):
        for landings, said in (((), "PASS"),
                               ([(fs.fault_points.Landing(), "crash", "read", 40, 0.0)], "NOT-FIRED")):
            self.assertEqual(self.verdict(landings=landings), said)

    def test_a_fault_never_brought_hides_no_readout_that_failed(self):
        for given, said in (({}, "NOT-REACHED"), ({"kept": None}, "FAIL-READOUT"),
                            ({"firmware": "installer"}, "FAIL-NOT-SONOFF"),
                            ({"firmware": "installer", "bricked": True}, "BRICK")):
            with self.subTest(given):
                self.assertEqual(self.verdict(special="NOT-REACHED", **given), said)

    def test_a_whole_readout_kept_and_the_device_back_on_sonoff_passes(self):
        self.assertEqual(self.verdict(), "PASS")

    def test_a_verdict_come_to_before_is_said_only_once_the_device_and_the_runs_are_judged(self):
        converted = {"route": "tasmota>readout", "fault": "none", "arg": "first-stage", "special": "FAIL-EXIT"}
        lost = {"kept": None, "firmware": "installer"}
        for given, bricked, unexpected, said in ((converted, False, False, "FAIL-EXIT"), (converted, True, True, "BRICK"),
                                                 (converted, False, True, "FAIL-UNEXPECTED"),
                                                 (lost, True, True, "BRICK"), (lost, False, False, "FAIL-READOUT")):
            with self.subTest(given=given, bricked=bricked, unexpected=unexpected), \
                    mock.patch.object(fs.Scenario, "unexpected", return_value=unexpected):
                self.assertEqual(self.verdict(bricked=bricked, **given), said)
        self.assertEqual(self.verdict(bricked=True), "PASS")   # answering as Sonoff's firmware, it starts

    def test_a_readout_short_of_whole_or_none_fails(self):
        self.assertEqual(self.verdict(kept=["no efuse.bin.xz"]), "FAIL-READOUT")
        self.assertEqual(self.verdict(kept=None), "FAIL-READOUT")

    def test_a_device_not_back_on_sonoff_fails(self):
        self.assertEqual(self.verdict(firmware="installer"), "FAIL-NOT-SONOFF")

    def test_a_fault_landed_after_its_phase_is_mistimed(self):
        self.assertEqual(self.verdict(mistimed=True), "MISTIMED")
        self.assertEqual(self.verdict(left=["firewall rule"]), "LEFTOVER")

    def handled(self, fault, arg, runs, ctrl_c=True, said="stopped when its window was closed", **notes):
        """A whole readout's verdict, after `runs` runs, for the tool's own handling of `fault`."""
        sc = self.scenario(fault=fault, arg=arg)
        sc.target, sc.memory = "sonoff", mock.Mock(note=mock.Mock(return_value={}))
        sc.notes.update(notes)
        logs = [(1.0, Path("captures/devices/x/runs/1/run.log"), said)]
        with mock.patch.object(sc, "leftovers", return_value=[]), \
                mock.patch.object(sc, "names_seen", return_value=([], [])), \
                mock.patch.object(fs.fault_verdicts, "name_problems", return_value=[]), \
                mock.patch.object(sc, "readout_kept", return_value=[]), \
                mock.patch.object(sc, "firmware_now", return_value="sonoff"), \
                mock.patch.object(sc, "ctrl_c_lines", return_value=1 if ctrl_c else 0), \
                mock.patch.object(fs, "run_logs", return_value=logs), \
                mock.patch.object(sc, "keep", side_effect=lambda results, verdict, left: verdict):
            return sc.finish_readout([(0, "Readout kept, not sent")] * runs, None)

    def test_the_tools_own_handling_is_judged_in_a_readout_as_in_a_conversion(self):
        # The fault suites try each fault in a readout too (fault_coverage).
        self.assertEqual(self.handled("ctrlc", "once", 1), "PASS")
        self.assertEqual(self.handled("ctrlc", "once", 2), "FAIL-STOPPED")   # one Ctrl-C must not stop it
        self.assertEqual(self.handled("ctrlc", "once", 1, ctrl_c=False), "NOT-FIRED")   # never seen
        self.assertEqual(self.handled("ctrlc", "countdown", 1, countdown_pressed=True), "FAIL-NOT-STOPPED")
        self.assertEqual(self.handled("hangup", "continue", 1), "FAIL-NOT-STOPPED")
        self.assertEqual(self.handled("hangup", "continue", 2), "PASS")
        # Why it stopped is said as an unfinished conversion is offered back: a readout never is.
        self.assertEqual(self.handled("hangup", "continue", 2, said="Readout kept"), "PASS")
        self.assertEqual(self.handled("second", "run", 1), "FAIL-NOT-REFUSED")
        self.assertEqual(self.handled("second", "run", 1, second_refused=True), "PASS")
        self.assertEqual(self.handled("second", "run", 2, second_refused=True), "FAIL-DISTURBED")
        self.assertEqual(self.handled("corrupt", "once", 1), "NO-TRAFFIC")
        self.assertEqual(self.handled("corrupt", "once", 1, too_late=True), "NOT-FIRED")   # its data went by untouched
        self.assertEqual(self.handled("corrupt", "once", 1, corrupted_packets=3), "PASS")

    def test_a_second_run_beside_a_readout_is_a_readout(self):
        sc = self.scenario(fault="second", arg="run")
        sc.target = "sonoff"
        with mock.patch.object(fs, "sh", return_value=mock.Mock(
                stdout="another run is converting this device (12:34:56:ab:cd:ef) right now", stderr="")) as sh, \
                mock.patch.object(fs, "STUB_CLOUD", True):
            sc.fault("second", "run", 0, None)
        command = sh.call_args.args
        self.assertEqual(command[command.index(fs.TOOL) + 1], "readout")
        self.assertNotIn("--firmware", command)
        # It asks the stub for the device before it is refused, as a readout holds it only then.
        for key, value in fs.STUB_ENV.items():
            self.assertIn(f"{key}={value}", command)
        self.assertTrue(sc.notes["second_refused"])

    def test_a_sign_in_again_beside_the_run_trusts_the_stub(self):
        # Seen: without the stub's OpenSSL settings its certificate was not
        # trusted, and token-login never happened on the stub (NOT-FIRED).
        sc = self.scenario(fault="token", arg="login")
        with mock.patch.object(sc, "must", return_value=mock.Mock(stdout="logged in again", stderr="")) as must, \
                mock.patch.object(fs, "STUB_CLOUD", True):
            sc.fault("token", "login", 0, None)
        script = must.call_args.args[2]
        for key, value in fs.STUB_ENV.items():
            self.assertIn(f"{key}={value}", script)

    def test_two_faults_running_the_second_not_brought_in_the_read_comes_in_the_run_after(self):
        for brought, injected in ((False, [("double", "outage-30"), ("double", "outage-30", False)]),
                                  (True, [("double", "outage-30")])):
            sc = self.scenario(fault="double", arg="outage-30")
            sc.fired = 1.0
            if brought:   # in the first run's read (second_cut)
                sc.notes[fs.fault_verdicts.SECOND_CUT] = True
            with self.subTest(brought=brought), mock.patch.object(fs.threading, "Thread") as thread, \
                    mock.patch.object(fs.time, "sleep"), mock.patch.object(sc, "run_tool", side_effect=[1, 0]), \
                    mock.patch.object(sc, "readout_result", return_value="no readout"), \
                    mock.patch.object(sc, "readout_done", side_effect=[False, True]), \
                    mock.patch.object(sc, "advised_to_switch", return_value=False), \
                    mock.patch.object(sc, "finish_readout"):
                sc.go_readout()
                self.assertEqual([c.kwargs["args"][-3:] if c.kwargs["args"][-1] is False else c.kwargs["args"][-2:]
                                  for c in thread.call_args_list], injected)

    def test_a_reader_sent_spoilt_is_refused_then_sent_whole(self):
        # badimage-once: the first run's reader spoilt (Sonoff's updater refuses
        # it), the runs after send it whole.
        sc = self.scenario(step="start", fault="badimage", arg="once")
        for spoilt, verdict in ((True, None), (False, "NOT-FIRED")):
            with self.subTest(spoilt=spoilt), mock.patch.object(fs.threading, "Thread") as thread, \
                    mock.patch.object(sc, "run_tool", side_effect=[1, 0]) as runs, \
                    mock.patch.object(sc, "readout_result", return_value="no readout"), \
                    mock.patch.object(sc, "spoilt_sent", return_value=spoilt), \
                    mock.patch.object(sc, "readout_done", side_effect=[False, True]), \
                    mock.patch.object(sc, "advised_to_switch", return_value=False), \
                    mock.patch.object(sc, "finish_readout") as finish:
                sc.go_readout()
            thread.assert_not_called()   # the tool spoils it: nothing to inject
            self.assertEqual(runs.call_args_list[0].args[:2], ("readout", ["--simulate-bad-image", "readout"]))
            if spoilt:
                self.assertEqual(runs.call_args_list[1].args[:2], ("readout", []))
            self.assertEqual(finish.call_args.args[1], verdict)

    def converted(self, code, sent=False, template=True, kept=()):
        sc = self.scenario(route="tasmota>readout", step="start", fault="none", arg="first-stage")
        logs = [(1.0, Path("run.log"), "$ python tools/espressif/serve_tasmota_ota.py" if sent else "FAILED: no")]
        with mock.patch.object(sc, "run_tool", return_value=code) as run, \
                mock.patch.object(sc, "readout_result", return_value="Not sent"), \
                mock.patch.object(sc, "first_stage_kept", return_value=None if kept is None else list(kept)), \
                mock.patch.object(fs, "run_logs", return_value=logs), \
                mock.patch.object(sc, "template_ok", return_value=template), \
                mock.patch.object(sc, "address", return_value="192.168.60.55"), \
                mock.patch.object(sc, "finish_readout", side_effect=lambda results, special: special) as finish:
            verdict = sc.go_readout_converted()
        # At its address now: a readdress may have moved it.
        self.assertEqual(run.call_args.args[:2], ("readout", ["--device-ip", "192.168.60.55"]))
        return verdict, finish

    def test_a_readout_of_a_converted_device_reads_its_first_stage_alone_leaving_it_as_it_was(self):
        self.assertEqual(self.converted(0)[0], None)   # judged as any: names, leftovers
        self.assertEqual(self.converted(1)[0], "FAIL-EXIT")
        self.assertEqual(self.converted(0, kept=None)[0], "FAIL-READOUT")   # none kept
        self.assertEqual(self.converted(0, kept=["flash.bin.xz in it"])[0], "FAIL-READOUT")
        self.assertEqual(self.converted(0, sent=True)[0], "FAIL-SENT")
        self.assertEqual(self.converted(0, template=False)[0], "FAIL-DISTURBED")

    def test_how_a_readout_ended(self):
        with tempfile.TemporaryDirectory() as tmp:
            sc = self.scenario()
            sc.state = Path(tmp)
            run = Path(tmp, "work/captures/devices/unidentified/runs/1/run.log")
            run.parent.mkdir(parents=True)
            # Seen: every kept readout taken for none, once the screen no longer
            # said where it was saved.
            for text, said in (("[1]     Not sent from a test run: kept in /work/x/readout.tar.\n",
                                "Readout kept, not sent"),
                               ("[1] Readout saved in captures/x/readout.tar, not sent.\n", "Readout kept, not sent"),
                               ("[1] FAILED: the device's memory could not be read\n",
                                "Stopped: the device's memory could not be read"),
                               ("[1] Reading the device's memory\n", "no readout")):
                run.write_text(f"=== run started ===\n{text}", encoding="utf-8")
                self.assertEqual(sc.readout_result(), said)


class ReadoutAllScenarioTests(unittest.TestCase):
    """A readout of every device in the account (cli.py readout --all), each
    readout sent to the API's own code, judged by what the API was asked and
    kept."""

    DEVICE = "BASICR4"

    def scenario(self, account="mixed", step="start", fault="none", arg=None):
        arg = account if arg is None else arg
        sc = fs.Scenario(25, {"id": fs.sid(fs.READOUT_ALL, step, fault, arg), "route": fs.READOUT_ALL,
                              "step": step, "fault": fault, "arg": arg, "at": 40, "account": account}, "/dev/null")
        sc.started = 0
        sc.starts = containers("a")   # its emulator up, no Docker asked
        return sc

    def test_each_account_listed_on_the_stub_and_a_fault_in_the_devices_read(self):
        every = [sc for sc in fs.scenarios() if sc["route"] == fs.READOUT_ALL]
        self.assertEqual([sc["id"] for sc in every], [
            "sonoff>readout-all:start:none-mixed", "sonoff>readout-all:start:none-alike",
            "sonoff>readout-all:start:none-enough", "sonoff>readout-all:start:none-many",
            "sonoff>readout-all:read:deviceoff-1", "sonoff>readout-all:read:crash-1"])
        self.assertEqual({fs.kind_of(sc) for sc in every}, {"stub"})   # the stub lists the other devices
        self.assertTrue(all(sc["account"] in fs.ACCOUNTS and fs.is_readout(sc["route"]) for sc in every))
        for sc in every:
            if sc["step"] != "start":
                self.assertIn(sc["step"], fs.STARTS)

    def test_a_readout_of_every_device_is_run_with_its_account_and_the_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "scenario.log")
            sc = self.scenario(account="enough")
            sc.log = str(log)
            with mock.patch.object(fs.batch_workers.Workers, "run_group", return_value=0) as call, \
                    mock.patch.object(fs, "device_product", return_value=self.DEVICE), \
                    mock.patch.object(fs, "STUB_CLOUD", True), \
                    mock.patch.dict(os.environ, {"AUTOFLASH_API_ENOUGH": "X"}):
                sc.run_tool("readout", fresh=True)
                other = fs.Scenario(26, {"id": "x", "route": "sonoff>readout", "step": "read", "fault": "deviceoff",
                                         "arg": 1}, str(log))
                other.run_tool("readout")
                plain = fs.Scenario(26, {"id": "x", "route": "sonoff>readout", "step": "start", "fault": "none",
                                         "arg": "unattended"}, str(log))
                plain.run_tool("readout")
            (args, limit), options = call.call_args_list[0]
            self.assertEqual(limit, fs.RUN_LIMIT)
            self.assertIn("--readout", args)
            self.assertNotIn("--no-api", args)   # sent to the API, which judges them
            self.assertEqual(args[args.index("--"):], ["--", "--all"])
            env = options["env"]
            self.assertEqual(json.loads(Path(env["AUTOFLASH_EMU_STUB_OTHERS"]).read_text(encoding="utf-8")),
                             fs.ACCOUNTS["enough"])
            self.assertEqual(env["AUTOFLASH_API_ENOUGH"], f"{self.DEVICE},{fs.ACCOUNTS['enough'][0]['productModel']}")
            self.assertEqual(env["AUTOFLASH_EMU_STUB_PRODUCT_MODEL"], self.DEVICE)
            # Any other scenario's account is the device alone, whatever this computer has set.
            (args, _), options = call.call_args_list[1]
            self.assertIn("--no-api", args)   # kept unsent, for readout_problems
            self.assertNotIn("--all", args)
            self.assertNotIn("AUTOFLASH_API_ENOUGH", options["env"])
            self.assertNotIn("AUTOFLASH_EMU_STUB_OTHERS", options["env"])
            self.assertNotIn("AUTOFLASH_LOCAL_READOUT_LIMIT", env)   # the website's own limit
            # The readout with no fault is sent to the API, which judges it (api_problems).
            (args, _), options = call.call_args_list[2]
            self.assertNotIn("--no-api", args)
            self.assertNotIn("--all", args)
            self.assertNotIn("AUTOFLASH_EMU_STUB_OTHERS", options["env"])
        script = (fs.REPO / "tools/espressif/emulator/unattended-test.sh").read_text(encoding="utf-8")
        self.assertIn("--no-api) api=0", script)
        self.assertIn('"${AUTOFLASH_API_ENOUGH:-}"', script)
        self.assertIn('cp "$AUTOFLASH_EMU_STUB_OTHERS"',
                      (fs.REPO / "tools/espressif/emulator/emu.sh").read_text(encoding="utf-8"))

    def test_every_run_on_the_stub_has_the_devices_product_as_ewelink_lists_it(self):
        # On a checkout with no earlier runs the stub listed no product, as eWeLink
        # never does: a readout of a converted device then found nothing to read.
        with tempfile.TemporaryDirectory() as tmp:
            sc = fs.Scenario(26, {"id": "x", "route": "tasmota>readout", "step": "start", "fault": "none",
                                  "arg": "first-stage"}, str(Path(tmp, "scenario.log")))
            with mock.patch.object(fs.batch_workers.Workers, "run_group", return_value=0) as call, \
                    mock.patch.object(fs, "device_product", return_value=self.DEVICE), \
                    mock.patch.object(fs, "STUB_CLOUD", True):
                sc.run_tool("readout")
            self.assertEqual(call.call_args.kwargs["env"]["AUTOFLASH_EMU_STUB_PRODUCT_MODEL"], self.DEVICE)

    def test_the_many_account_meets_the_apis_limit_however_slowly_its_readouts_come(self):
        # Its readouts came 10 to 75 s apart, never three in one minute: the 429
        # it is there for never came (NOT-FIRED) at the website's two a minute.
        with tempfile.TemporaryDirectory() as tmp:
            sc = self.scenario(account="many")
            sc.log = str(Path(tmp, "scenario.log"))
            with mock.patch.object(fs.batch_workers.Workers, "run_group", return_value=0) as call, \
                    mock.patch.object(fs, "device_product", return_value=self.DEVICE):
                sc.run_tool("readout", fresh=True)
            self.assertEqual(call.call_args.kwargs["env"]["AUTOFLASH_LOCAL_READOUT_LIMIT"], "1")
        self.assertIn("-e AUTOFLASH_LOCAL_READOUT_LIMIT",
                      (fs.REPO / "tools/repo/emulator-room.sh").read_text(encoding="utf-8"))
        self.assertIn("process.env.AUTOFLASH_LOCAL_READOUT_LIMIT",
                      (fs.REPO / "website/api/local.mjs").read_text(encoding="utf-8"))

    def finish(self, judged, account="mixed", firmware="sonoff", code=0, bricked=False, landings=(), special=None):
        sc = self.scenario(account=account)
        sc.target, sc.landings = "sonoff", list(landings)
        sc.memory = mock.Mock(note=mock.Mock(return_value={}))
        with mock.patch.object(sc, "leftovers", return_value=[]), \
                mock.patch.object(sc, "names_seen", return_value=([], [])), \
                mock.patch.object(fs.fault_verdicts, "name_problems", return_value=[]), \
                mock.patch.object(sc, "firmware_now", return_value=firmware), \
                mock.patch.object(sc, "bricked", return_value=bricked), mock.patch.object(fs, "run_logs", return_value=[]), \
                mock.patch.object(sc, "screen_problems", return_value=[]), \
                mock.patch.object(sc, "keep", side_effect=lambda results, verdict, left: verdict):
            return sc.finish_readout_all([(code, "")], judged, special)

    def test_the_verdict(self):
        clean = {"problems": [], "429": 0}
        self.assertEqual(self.finish([clean]), "PASS")
        self.assertEqual(self.finish([{"problems": [("FAIL-NOT-SENT", "x"), ("FAIL-NOT-STORED", "y")], "429": 0},
                                      clean]), "FAIL-NOT-SENT")
        self.assertEqual(self.finish([clean], code=1), "FAIL-NOT-FINISHED")
        self.assertEqual(self.finish([clean], firmware="installer"), "FAIL-NOT-SONOFF")
        # A device that cannot start, whatever its runs came to.
        self.assertEqual(self.finish([clean], code=1, firmware="", bricked=True), "BRICK")
        self.assertEqual(self.finish([clean], landings=[(fs.fault_points.Landing(), "crash", "read", 40, 0.0)]),
                         "NOT-FIRED")   # held to its step, as every fault is
        # One whose fault never came proves nothing, but hides no failure.
        for given, said in (({}, "NOT-REACHED"), ({"code": 1}, "FAIL-NOT-FINISHED"),
                            ({"firmware": "installer"}, "FAIL-NOT-SONOFF")):
            self.assertEqual(self.finish([clean], special="NOT-REACHED", **given), said)
        # The many account is for the API's limit: never reached, it proves nothing.
        self.assertEqual(self.finish([clean], account="many"), "NOT-FIRED")
        self.assertEqual(self.finish([clean, {"problems": [], "429": 1}], account="many"), "PASS")

    def test_run_again_until_a_run_finishes_as_the_run_advised(self):
        sc = self.scenario(step="read", fault="crash", arg=1, account="mixed")
        sc.fired = 1.0
        advice = ["the device is on this tool's installer from an earlier run ... switch the device off and on", "", ""]
        with mock.patch.object(fs.threading, "Thread"), mock.patch.object(fs.time, "sleep"), \
                mock.patch.object(sc, "run_readout_all", side_effect=[(137, ""), (1, ""), (0, "")]) as runs, \
                mock.patch.object(sc, "last_said", side_effect=advice), \
                mock.patch.object(sc, "ex") as ex, mock.patch.object(sc, "finish_readout_all") as finish:
            sc.go_readout_all()
        self.assertEqual(runs.call_args_list[0].kwargs, {"fresh": True})
        self.assertEqual(len(runs.call_args_list), 3)
        self.assertEqual(ex.call_args_list, [mock.call(fs.DEVICE_CMD, "restart")])
        self.assertEqual([code for code, _ in finish.call_args.args[0]], [137, 1, 0])

    def test_a_fault_that_never_came_proves_nothing(self):
        sc = self.scenario(step="read", fault="deviceoff", arg=1)
        with mock.patch.object(fs.threading, "Thread"), mock.patch.object(sc, "run_readout_all", return_value=(0, "")), \
                mock.patch.object(sc, "finish_readout_all") as finish:
            sc.go_readout_all()
        self.assertEqual(finish.call_args.args[2], "NOT-FIRED")

    def test_the_readout_with_no_fault_is_judged_by_what_the_api_was_asked_and_kept(self):
        digest = "a" * 64
        plain = {"id": "x", "route": "sonoff>readout", "step": "start", "fault": "none", "arg": "unattended"}
        for faulted in ({"step": "read", "fault": "crash", "arg": 1}, {"then": "sonoff"}):
            self.assertFalse(fs.Scenario(26, plain | faulted, "/dev/null").to_api())

        def judged(stored):
            with tempfile.TemporaryDirectory() as tmp:
                sc = fs.Scenario(26, plain, str(Path(tmp, "scenario.log")))
                sc.state, sc.started = Path(tmp, "state"), 0
                run = sc.state / "work/captures/devices/12-34-56-ab-cd-ef/runs/1/run.log"
                run.parent.mkdir(parents=True)
                run.write_text("=== run started ===\n", encoding="utf-8")
                (sc.state / "api").mkdir()
                (sc.state / "api/requests.log").write_text(
                    '2026-11-17T10:00:01.000Z POST /v1/wanted 140 -> 200 {"wanted":true,"held":[]}\n'
                    f'2026-11-17T10:00:10.000Z POST /v1/readout 9000 -> 201 {{"id":"2026-11-17-{digest[:12]}"}}\n',
                    encoding="utf-8")
                if stored:
                    (sc.state / f"api/readouts__2026-11-17__{digest[:24]}.tar").write_bytes(b"tar")
                with mock.patch.object(fs, "device_product", return_value=self.DEVICE), \
                        mock.patch.object(fs.fault_verdicts, "readout_problems", return_value=[]):
                    found = sc.readout_kept()
                self.assertTrue(Path(tmp, "scenario-api/requests.log").exists())   # kept beside its log
                return [problem.split(":")[0] for problem in found]
        self.assertTrue(fs.Scenario(26, plain, "/dev/null").to_api())
        self.assertEqual(judged(stored=True), [])
        self.assertEqual(judged(stored=False), ["FAIL-NOT-STORED"])

    def test_each_run_judged_from_its_own_api_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            sc = self.scenario()
            sc.state, sc.log = Path(tmp, "state"), str(Path(tmp, "scenario.log"))
            run = sc.state / "work/captures/devices/unidentified/runs/1/run.log"
            run.parent.mkdir(parents=True)
            run.write_text("=== run started ===\n"
                           "[10:00:00] Reading out 'Test device 1' (TESTLIGHT) (1 of 3)...\n"
                           "[10:00:20] Reading out 'Test device 2' (TESTLIGHT) (2 of 3)...\n"
                           "[10:00:30] Reading out 'Device (stub)' (BASICR4) (3 of 3)...\n", encoding="utf-8")
            (run.parent / "readout-1000000001.tar").write_bytes(b"tar")
            (sc.state / "api").mkdir()
            (sc.state / "api/requests.log").write_text(
                '2026-11-09T10:00:01.000Z POST /v1/wanted 140 -> 200 {"wanted":true,"held":[]}\n', encoding="utf-8")
            (sc.state / "api-server.out").write_text("Error: column index out of range\n", encoding="utf-8")
            judged = []
            with mock.patch.object(sc, "run_tool", return_value=0), \
                    mock.patch.object(fs, "device_product", return_value=self.DEVICE), \
                    mock.patch.object(fs.time, "time", return_value=0):
                code, said = sc.run_readout_all(judged)
            self.assertEqual(code, 0)
            self.assertTrue(Path(tmp, "scenario-api-1/requests.log").exists())   # kept: the next run starts afresh
            self.assertIn("out of range", Path(tmp, "scenario-api-1/api-server.out").read_text(encoding="utf-8"))
            self.assertIn("FAIL-KEPT-UNSENT", [verdict for verdict, _ in judged[0]["problems"]])
            self.assertEqual((judged[0]["devices"], judged[0]["asked"]), (3, 1))


TH = kinds.SONOFF_TH_ELITE  # its layout leaves Tasmota through a temporary table


class DeviceRoutesTests(unittest.TestCase):
    """Each route's steps, as the tool takes them on the device under test."""

    def routes_of(self, kind):
        with mock.patch.object(fs, "DEVICE", kind), mock.patch.object(fs, "ROUTES", fs.routes_for(kind)):
            return fs.ROUTES, {sc["id"] for sc in fs.scenarios()}

    def tool_steps(self, route, kind):
        """The steps the tool takes on `route` that write to or wait on the device."""
        source, target = route.split(">")
        source = fs.STARTS_ON.get(source, source)
        asks = {"A5", "A2"} | ({"C2"} if route in fs.C2_ROUTES else set())
        steps = [step for step, _, _ in espressif.steps_for(target, source) if step not in asks]
        # With no backup, only going back differs from tasmota>sonoff, whose
        # steps before it are faulted already; from the installer, C3 (the
        # backup there already) and D5 are sonoff>tasmota's.
        return [step for step in steps if step.startswith("R")] if route.startswith(("nobackup>", "installer>")) \
            else steps

    def test_every_step_the_tool_takes_is_faulted(self):
        for kind in (kinds.SONOFF_S60, TH):
            routes, _ = self.routes_of(kind)
            for route, (_, _, steps) in routes.items():
                if route.startswith("update>"):
                    continue
                with self.subTest(kind=kind.key, route=route):
                    self.assertEqual([fs.STEP_OF.get(step, step) for step in steps if step != "C3fb"],
                                     self.tool_steps(route, kind))

    def prep_update_of(self, kind):
        """What prep_update makes for `kind`, and says: the update starts
        saved, and those made by a run."""
        made = []
        with tempfile.TemporaryDirectory() as emu, mock.patch.object(fs, "EMU", Path(emu)), \
                mock.patch.object(fs, "MAC", None), mock.patch.object(fs, "STUB_CLOUD", False), \
                mock.patch.object(fs, "DEVICE", kind), mock.patch.object(fs, "ROUTES", fs.routes_for(kind)), \
                mock.patch.object(fs, "earlier_tasmota", return_value=b"earlier"), \
                mock.patch.object(fs, "legacy_tree", return_value="tree"), \
                mock.patch.object(fs, "make_start", side_effect=lambda save, *_, **__: made.append(save)), \
                mock.patch.object(fs, "prep_crew"), \
                mock.patch("builtins.print") as said:
            start = fs.converted_start("tasmota")
            start.mkdir(parents=True)
            (start / "flash.bin").write_bytes(bytes(fs.APP0_OFFSET + 16))
            fs.prep_update()
            saved = sorted(path.name.split("@")[0] for path in (Path(emu) / "saved").iterdir()
                           if path != start and not path.name.startswith("."))
        return saved + made, " ".join(str(call.args[0]) for call in said.call_args_list)

    def test_prep_update_makes_only_the_update_starts_a_device_has(self):
        # Seen: prep-update stopped on the classic kinds (no earlier Tasmota
        # pinned for their chip: KeyError 'earlier') and on the BASICR4 (no
        # update>esphome: KeyError), and their lists had scenarios no start was made for.
        for kind, routes in ((kinds.SONOFF_S60, {"update>tasmota", "update>esphome"}),
                             (kinds.SONOFF_BASICR4, {"update>tasmota"}),
                             (kinds.SONOFF_POW_ELITE, set())):
            with self.subTest(kind=kind.key):
                made, said = self.prep_update_of(kind)
                self.assertEqual(sorted(made), sorted(fs.ROUTES[route][0] for route in routes))
                _, ids = self.routes_of(kind)
                self.assertEqual({i.split(":")[0] for i in ids if i.startswith("update>")}, routes)
                for route in {"update>tasmota", "update>esphome"} - routes:
                    self.assertIn(f"{route} skipped: ", said)
        self.assertFalse(fs.earlier_tasmota_pins(kinds.SONOFF_POW_ELITE))   # the pins as this test takes them

    def test_no_backup_routes_are_listed_only_where_the_tool_goes_back_without_one(self):
        # Seen: on a BASICR4 every nobackup>sonoff scenario NOT-REACHED, the
        # tool stopping before anything was written, as it does by design.
        from types import SimpleNamespace
        from tools.autoflash.errors import Abort
        from tools.autoflash.routes.espressif import identity
        for kind in (k for k in kinds.EVERY if k.family == "espressif"):
            with self.subTest(kind=kind.key), mock.patch.object(kinds, "of_run", return_value=kind), \
                    mock.patch.object(identity, "kept_in_sector", return_value=object()):
                try:
                    espressif.sonoff_without_backup(SimpleNamespace(state=None), "tasmota")
                    goes_back = True
                except Abort:
                    goes_back = False
                _, ids = self.routes_of(kind)
                self.assertEqual(any(i.startswith("nobackup>") for i in ids), goes_back)
                self.assertEqual("nobackup>sonoff" in fs.routes_out(kind), not goes_back)

    def test_prep_makes_the_no_backup_start_only_where_the_device_has_its_route(self):
        for kind, made in ((kinds.SONOFF_S60, True), (kinds.SONOFF_BASICR4, False)):
            with self.subTest(kind=kind.key), mock.patch.object(fs, "DEVICE", kind), \
                    mock.patch.object(fs, "ROUTES", fs.routes_for(kind)), tempfile.TemporaryDirectory() as emu, \
                    mock.patch.object(fs, "EMU", Path(emu)), mock.patch.object(fs, "prep_crew"), \
                    mock.patch.object(fs, "make_start"), mock.patch.object(fs, "helper_started"), \
                    mock.patch.object(fs, "converted_start", return_value=Path(os.devnull)), \
                    mock.patch.object(Path, "write_text"), mock.patch.object(fs.prune_captures, "suggest"), \
                    mock.patch.object(fs, "no_backup_start") as no_backup, mock.patch("builtins.print") as said:
                fs.prep()
            self.assertEqual(no_backup.called, made)
            self.assertEqual("nobackup>sonoff skipped: " in " ".join(str(c.args[0]) for c in said.call_args_list),
                             not made)

    def test_the_identity_is_kept_on_each_route_that_keeps_it(self):
        _, ids = self.routes_of(kinds.SONOFF_S60)
        # On a move, the identity goes with the firmware's writes, as from
        # Sonoff's firmware, in I1 or S1.
        for route, step in (("esphome>tasmota", "S1"), ("tasmota>esphome", "I1")):
            self.assertIn(f"{route}:{step}:corrupt-once", ids)
        # From Sonoff's firmware the identity goes with the firmware's writes,
        # in I1 or S1.
        for route, step, identity in (("sonoff>esphome", "I1", "I1id"), ("sonoff>tasmota", "S1", "S1id")):
            self.assertIn(f"{route}:{step}:corrupt-once", ids)
            self.assertTrue({f"{route}:{identity}@{at}:{fault}-{arg}" for at, fault, arg in fs.HELPER_WRITE_FAULTS}
                            <= ids)

    def test_back_to_sonoff_with_no_backup(self):
        _, ids = self.routes_of(kinds.SONOFF_S60)
        for wanted in ("nobackup>sonoff:R1:deviceoff-1", "nobackup>sonoff:R1@90:deviceoff-1",
                       "nobackup>sonoff:R1:double-deviceoff-1", "nobackup>sonoff:R2:outage-30"):
            self.assertIn(wanted, ids)

    def test_a_th_elite_moves_onto_its_own_layout_as_any_device(self):
        # Nothing goes where the mover did, so no temporary table.
        routes, ids = self.routes_of(TH)
        self.assertEqual(routes["tasmota>esphome"][2], ("L2", "D5", "I1", "I2"))
        self.assertIn("tasmota>esphome:D5@start:deviceoff-1", ids)
        self.assertFalse([found for found in ids if ":D5ot" in found])

    def test_a_starting_device_is_made_with_its_own_kinds_firmware(self):
        # It once was the S60's and the ESP32-C3's whatever the device, so a
        # classic ESP32's starting devices were never found stale.
        pins = json.loads((fs.REPO / "artifacts/firmware.json").read_text(encoding="utf-8"))["espressif"]
        for kind in (kinds.SONOFF_S60, kinds.SONOFF_POW_ELITE, TH):
            with self.subTest(kind.key), mock.patch.object(fs, "DEVICE", kind):
                self.assertEqual(fs.installs("esphome"), {"image": pins[kind.key]["esphome"],
                                                          "bootloader": pins[kind.chip]["bootloader"]})
                self.assertEqual(fs.installs("tasmota"),
                                 {key: value for key, value in pins[kind.chip]["tasmota"].items() if key != "earlier"})

    def test_the_own_table_only_where_there_is_a_temporary_one(self):
        for kind in (kinds.SONOFF_S60, kinds.SONOFF_POW_ELITE):
            self.assertFalse([i for i in self.routes_of(kind)[1] if ":D5ot" in i], kind.key)

    def test_earlier_releases_only_on_an_s60(self):
        for kind in (TH, kinds.SONOFF_POW_ELITE):
            routes, ids = self.routes_of(kind)
            self.assertNotIn("update>esphome", routes)
            self.assertFalse([i for i in ids if ":legacy-" in i], kind.key)
        self.assertIn("tasmota>esphome:start:legacy-v1.2.0", self.routes_of(kinds.SONOFF_S60)[1])

    def test_the_kind_is_the_device_records(self):
        """Never an S60 by default: a device with no record is refused, not run as one."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(records, "DEVICES", Path(tmp)):
            with self.assertRaisesRegex(SystemExit, "no product model"):
                fs.device_kind(MAC)
            records.device_dir(MAC).mkdir()
            (records.device_dir(MAC) / records.DEVICE_FILE).write_text('{"product_model": "THR320D"}', encoding="utf-8")
            self.assertIs(fs.device_kind(MAC), TH)
        with self.assertRaisesRegex(SystemExit, "no device"):
            fs.device_kind(None)

    def suite_folder(self, record):
        """The folder a stub suite keeps its results in, for a device with `record`."""
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(records, "DEVICES", Path(tmp)), \
                mock.patch.object(fs.sys, "argv", ["fault_suite.py", "--device", MAC, "--stub-cloud", "report"]), \
                mock.patch.dict(fs.os.environ), mock.patch.object(fs, "report"), \
                mock.patch.object(fs, "TUNER", fs.TUNER), mock.patch.object(fs, "DEVICE", fs.DEVICE), \
                mock.patch.object(fs, "ROUTES", fs.ROUTES), mock.patch.object(fs, "MAC", fs.MAC), \
                mock.patch.object(fs, "OUT", fs.OUT), mock.patch.object(fs, "RESULTS", fs.RESULTS), \
                mock.patch.object(fs, "LOGS", fs.LOGS), mock.patch.object(fs, "FIRST", fs.FIRST), \
                mock.patch.object(fs, "STUB_CLOUD", fs.STUB_CLOUD):
            fs.os.environ.pop("AUTOFLASH_EMU_SUITE_DIR", None)
            records.device_dir(MAC).mkdir()
            (records.device_dir(MAC) / records.DEVICE_FILE).write_text(json.dumps(record), encoding="utf-8")
            fs.main()
            self.assertEqual((fs.RESULTS.parent, fs.LOGS.parent), (fs.OUT, fs.OUT))
            return fs.OUT.relative_to(fs.EMU).as_posix()

    def test_another_copy_of_a_kind_keeps_its_results_apart_from_the_first(self):
        # Both S60 copies' scenarios have the same names: one's passes are not the other's.
        self.assertEqual(self.suite_folder({"product_model": "S60TPG"}), "suite-stub")
        self.assertEqual(self.suite_folder({"product_model": "S60TPG", "test_copy": "ota0"}), "suite-stub-ota0")
        self.assertEqual(self.suite_folder({"product_model": "THR320D"}), "suite-stub-sonoff-th-elite")
        self.assertEqual(self.suite_folder({"product_model": "DUALR3", "test_copy": "motor"}),
                         "suite-stub-sonoff-dualr3-motor")

    def test_a_copys_record_says_which_it_is(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(records, "DEVICES", Path(tmp)):
            self.assertEqual(fs.device_copy(MAC), "")
            records.device_dir(MAC).mkdir()
            (records.device_dir(MAC) / records.DEVICE_FILE).write_text('{"test_copy": "ota0"}', encoding="utf-8")
            self.assertEqual(fs.device_copy(MAC), "ota0")
        self.assertEqual(fs.device_copy(None), "")

    def test_the_start_with_no_backup_is_a_copy_without_it(self):
        with tempfile.TemporaryDirectory() as emu, mock.patch.object(fs, "EMU", Path(emu)), \
                mock.patch.object(fs, "MAC", MAC):
            device = fs.converted_start("tasmota") / "captures/devices" / records.folder_name(MAC)
            (device / records.BACKUP).mkdir(parents=True)
            (device / records.BACKUP / "flash.bin").write_bytes(b"stock")
            (device / records.DEVICE_FILE).write_text("{}", encoding="utf-8")
            (fs.converted_start("tasmota") / "flash.bin").write_bytes(b"tasmota")
            fs.no_backup_start()
            copy = fs.converted_start("nobackup")
            self.assertEqual((copy / "flash.bin").read_bytes(), b"tasmota")
            self.assertTrue((copy / "captures/devices" / records.folder_name(MAC) / records.DEVICE_FILE).is_file())
            self.assertFalse((copy / "captures/devices" / records.folder_name(MAC) / records.BACKUP).exists())
            self.assertEqual((device / records.BACKUP / "flash.bin").read_bytes(), b"stock")

    def test_the_identity_is_the_devices_own_as_the_report_words_it(self):
        self.assertTrue(fs.kept_identity_reported(["EWeLink account", "Device "]))
        self.assertFalse(fs.kept_identity_reported(["Rebuilt from your eWeLink account"]))
        self.assertFalse(fs.kept_identity_reported([]))

    def test_the_template_is_the_devices_own(self):
        # Seen: a TH Elite on its own template judged BAD-TEMPLATE, for not being an S60's.
        module = {"Module": {"0": "Sonoff-THR320D"}}
        for kind, name, own in ((TH, "Sonoff-THR320D", True), (TH, kinds.SONOFF_S60.display_name, False),
                                (kinds.SONOFF_S60, kinds.SONOFF_S60.display_name, True),
                                (kinds.SONOFF_S60, "Generic", False)):
            with self.subTest(kind=kind.key, name=name), mock.patch.object(fs, "DEVICE", kind):
                self.assertEqual(fs.own_template({"NAME": name}, module), own)
        with mock.patch.object(fs, "DEVICE", TH):
            self.assertFalse(fs.own_template({"NAME": "Sonoff-THR320D"}, {"Module": {"1": "Sonoff Basic"}}))

    def test_its_start_counts_as_the_tasmota_one(self):
        with mock.patch.object(fs, "installs", side_effect=lambda target: {"v": 1}):
            self.assertEqual(fs.start_recipes()["suite-tasmota-nobackup"], {"v": 1})


class ReaddressTests(unittest.TestCase):
    """The router giving the device another address once a step is done, as
    the Beken suite's readdress: tried at the riskiest steps and in a
    readout's read, and judged on the device having moved."""

    def test_tried_where_a_power_cut_twice_is_and_in_a_readouts_read(self):
        ids = {sc["id"] for sc in fs.scenarios()}
        for route, (_, _, steps) in fs.ROUTES.items():
            for step in set(steps) & fs.CRITICAL:
                with self.subTest(route=route, step=step):
                    readdressed = fs.sid(route, step, "readdress", "new") in ids
                    self.assertEqual(readdressed, step not in fs.READDRESS_NOT_AT)
        self.assertIn(fs.sid("sonoff>readout", "read", "readdress", "new"), ids)

    def address(self, leases, log):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1", "fault": "crash", "arg": 1,
                              "at": 40}, "/dev/null")
        sc.starts = fs.emulator_harness.EmulatorStarts(lambda: "a", lambda: log)
        with mock.patch.object(fs, "MAC", "12:34:56:AB:CD:EF"), \
                mock.patch.object(fs.emulator_harness, "container_file", return_value=leases):
            return sc.address()

    def test_an_address_docker_did_not_say_is_an_error_never_the_devices_first_address(self):
        silent = fs.emulator_harness.DockerSilent
        with self.assertRaises(silent):
            self.address(None, "")
        with self.assertRaises(silent):
            self.address("", None)
        self.assertEqual(self.address("", ""), fs.DEVICE_IP, "none given yet is the address it starts at")

    def test_the_log_is_not_read_where_the_leases_were_not_said(self):
        reads = []
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota", "step": "S1", "fault": "crash", "arg": 1,
                              "at": 40}, "/dev/null")
        sc.starts = fs.emulator_harness.EmulatorStarts(lambda: "a", lambda: reads.append("log") or "")
        with mock.patch.object(fs.emulator_harness, "container_file", return_value=None), \
                self.assertRaises(fs.emulator_harness.DockerSilent):
            sc.address()
        self.assertEqual(reads, [])

    def test_the_addresses_of_an_emulator_are_unknown_where_docker_did_not_say(self):
        said = {"device-ip": "192.0.2.60\n", "dnsmasq.log": ""}
        with mock.patch.object(fs.emulator_harness, "container_file",
                               side_effect=lambda container, path, quick=False: said[path.rsplit("/", 1)[-1]]):
            self.assertIn("192.0.2.60", fs.device_addresses(24))
            said["dnsmasq.log"] = None
            self.assertIsNone(fs.device_addresses(24))
            said["dnsmasq.log"], said["device-ip"] = "", None
            self.assertIsNone(fs.device_addresses(24))
            with self.assertRaises(fs.emulator_harness.DockerSilent):
                fs.device_internet(24, False)
            with mock.patch.object(fs, "conntrack", return_value=""):
                self.assertIsNone(fs.device_fetching(24), "not known: neither fetching nor idle")

    def test_connections_that_could_not_be_read_are_not_known_to_be_fetching_or_idle(self):
        with mock.patch.object(fs, "conntrack", return_value=None), \
                mock.patch.object(fs, "device_addresses", return_value=["192.0.2.60"]):
            self.assertIsNone(fs.device_fetching(24))
        with mock.patch.object(fs, "conntrack", return_value=""), \
                mock.patch.object(fs, "device_addresses", return_value=["192.0.2.60"]):
            self.assertFalse(fs.device_fetching(24), "read, and none of the device's")

    def test_the_turns_loop_reads_quickly_so_docker_not_answering_does_not_hold_it_for_minutes(self):
        # Three reads a look, each up to a minute and three tries: TURN_IDLE could not be honoured.
        harness = fs.emulator_harness
        with mock.patch.object(fs, "conntrack", return_value="") as tracked, \
                mock.patch.object(fs, "device_addresses", return_value=["192.0.2.60"]) as addresses:
            fs.device_fetching(24, quick=True)
            fs.cloud_connections(24, quick=True)
        self.assertEqual([call.kwargs["timeout"] for call in tracked.call_args_list], [harness.QUICK] * 2)
        self.assertEqual([call.args for call in addresses.call_args_list], [(24, True)] * 2)
        with mock.patch.object(fs, "conntrack", return_value="") as tracked, \
                mock.patch.object(fs, "device_addresses", return_value=["192.0.2.60"]):
            fs.device_fetching(24)
        self.assertEqual(tracked.call_args.kwargs["timeout"], harness.DOCKER_TIMEOUT)

    def test_the_devices_address_is_its_lease_or_the_last_it_was_given(self):
        leases = "1 12:34:56:00:00:01 192.168.60.120 laptop *\n2 12:34:56:ab:cd:ef 192.168.60.55 sonoff *\n"
        self.assertEqual(self.address(leases, ""), "192.168.60.55")
        # Forgotten by the router (a readdress), and not asked again yet: still there.
        log = "dnsmasq-dhcp[9]: 3 DHCPACK(lan) 192.168.60.55 12:34:56:ab:cd:ef sonoff\n"
        self.assertEqual(self.address("", log), "192.168.60.55")
        self.assertEqual(self.address("", ""), fs.DEVICE_IP)

    def test_its_internet_is_shut_at_every_address_it_may_be_at(self):
        # Seen: the rules named .50 alone, so a device moved to .55 kept eWeLink
        # out of its turn.
        log = "dnsmasq-dhcp[9]: 3 DHCPACK(lan) 192.168.60.55 12:34:56:ab:cd:ef sonoff\n"
        self.assertEqual(fs.addresses_of("", log), ["192.168.60.50", "192.168.60.55"])
        self.assertEqual(fs.addresses_of("192.168.60.55\n", ""), ["192.168.60.50", "192.168.60.55"])
        scripts = []
        with mock.patch.object(fs, "device_addresses", return_value=["192.168.60.50", "192.168.60.55"]), \
                mock.patch.object(fs.emulator_harness, "docker",
                                  side_effect=lambda *args, **_: scripts.append(args[-1]) or mock.Mock()):
            fs.device_internet(1, False)
            fs.device_internet(1, True)
        with mock.patch.object(fs, "device_addresses", return_value=["192.168.60.50"]), \
                mock.patch.object(fs.emulator_harness, "docker", return_value=None), \
                self.assertRaises(fs.emulator_harness.DockerSilent):
            fs.device_internet(1, False)   # not answered: an error, never taken for shut
        for script in scripts:
            for address in ("192.168.60.50", "192.168.60.55"):
                self.assertIn(f"FORWARD -s {address} -o eth0 -j DROP", script)
                self.assertIn(f"FORWARD -d {address} -i eth0", script)

    def test_its_connections_are_seen_from_where_it_moved_to(self):
        moved = ["192.168.60.50", "192.168.60.55"]
        up = "ipv4 2 tcp 6 300 ESTABLISHED src=192.168.60.55 dst=192.0.2.81 sport=50280 dport=443 "
        self.assertEqual(fs.established(up, moved), {("192.0.2.81", "50280", "443")})
        self.assertEqual(fs.established(up, ["192.168.60.50"]), set())
        self.assertEqual(fs.connection_changes({}, "autoflash-emu-1", up, "1", moved),
                         ["1 autoflash-emu-1 ESTABLISHED 192.0.2.81:443"])
        fetching = "ipv4 2 tcp 6 300 ESTABLISHED src=192.168.60.55 dst=192.168.60.1 sport=1 dport=8089 "
        with mock.patch.object(fs, "device_addresses", return_value=moved), \
                mock.patch.object(fs.emulator_harness, "docker",
                                  return_value=mock.Mock(stdout=fetching, returncode=0, stderr="")):
            self.assertTrue(fs.device_fetching(1))

    def test_no_step_reaches_the_device_at_the_address_it_starts_at_alone(self):
        # Where it is now is address() or device_addresses(): DEVICE_IP is
        # named only as their starting point.
        text = Path(fs.__file__).read_text(encoding="utf-8")
        self.assertNotIn("192.168.60.50", text)
        self.assertEqual(text.count("{NET}.50"), 1, "DEVICE_IP's own")

    def test_it_fired_only_once_the_device_moved(self):
        sc = {"fault": "readdress", "arg": "new"}
        moved = {"moved_from": "192.168.60.50", "moved_to": "192.168.60.55"}
        self.assertFalse(never_happened(sc, moved))
        # Never asked again, so still where it was; or the router never told.
        self.assertTrue(never_happened(sc, {**moved, "moved_to": "192.168.60.50"}))
        self.assertTrue(never_happened(sc, {"moved_from": "192.168.60.50"}))
        self.assertTrue(never_happened(sc, {**moved, "not_applied": ["wifi-root"]}))



class ListedBeforeAndAfterTests(unittest.TestCase):
    """A device's scenarios are the same before its test copy and starts are
    made and after (helper_moves, by sonoff_slot)."""

    def test_the_helper_moves_where_sonoff_starts_from_ota_1(self):
        from tools.espressif.emulator import public_dump
        for (key, copy), moves in {("sonoff-s60", ""): True, ("sonoff-s60", "ota0"): False,
                                   ("sonoff-pow-elite", ""): False, ("sonoff-pow-elite", "1.2.0"): False,
                                   ("sonoff-basicr4", ""): False}.items():
            with self.subTest(key=key, copy=copy), mock.patch.object(fs, "MAC", public_dump.recipe(key, copy).mac):
                self.assertIs(fs.helper_moves(), moves)
        # Without a device (list, --kind): its kind's first test copy's.
        for kind, moves in ((kinds.SONOFF_S60, True), (kinds.SONOFF_POW_ELITE, False)):
            with mock.patch.object(fs, "MAC", None), mock.patch.object(fs, "DEVICE", kind):
                self.assertIs(fs.helper_moves(), moves)

    def test_any_other_device_by_its_backup(self):
        from tools.espressif.emulator import public_dump
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(records, "DEVICES", Path(tmp)), \
                mock.patch.object(fs, "MAC", MAC), \
                mock.patch.object(public_dump, "sonoff_slot", side_effect=lambda flash: flash[0]):
            backup = records.device_dir(MAC) / records.BACKUP
            backup.mkdir(parents=True)
            for slot in (0, 1):
                (backup / "flash.bin").write_bytes(bytes([slot]))
                self.assertIs(fs.helper_moves(), slot == 1)

    def test_a_copys_list_is_the_same_before_it_and_its_starts_are_made_and_after(self):
        # Seen: a POW Elite batch in a fresh tree listed S1self, its helper
        # taken to move; once its start past D5 was saved, a second listed
        # neither S1self nor R1self.
        from tools.espressif.emulator import public_dump
        for key in sorted({*public_dump.DUMPS, *public_dump.UPDATES}):
            for copy in ("", *public_dump.COPIES.get(key, {})):
                mac = public_dump.recipe(key, copy).mac
                with self.subTest(key=key, copy=copy), tempfile.TemporaryDirectory() as tmp, \
                        mock.patch.object(records, "DEVICES", Path(tmp, "devices")), \
                        mock.patch.object(fs, "EMU", Path(tmp, "emulation")):
                    lists = []
                    for made in (False, True):
                        if made:
                            made_as_a_batch_makes_it(mac, kinds.find(key), copy)
                        kind = fs.device_kind(mac)
                        with mock.patch.object(fs, "MAC", mac), mock.patch.object(fs, "DEVICE", kind), \
                                mock.patch.object(fs, "ROUTES", fs.routes_for(kind)):
                            lists.append([sc["id"] for sc in fs.scenarios()])
                    self.assertEqual(lists[0], lists[1])


class SpreadTests(unittest.TestCase):
    """One list across devices that share it (spread)."""

    def spread(self, *of, moves=lambda known=False: False):
        """What spread writes for devices of the kinds `of` - each a kind, or
        (kind, its test copy) - by each, their helpers moving as `moves`
        says (helper_moves): each file's ids, and what it says."""
        devices = {f"12:34:56:ab:cd:{n:02x}": each if isinstance(each, tuple) else (each, "")
                   for n, each in enumerate(of)}
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(fs, "device_kind", side_effect=lambda mac: devices[mac][0]), \
                mock.patch.object(fs, "device_copy", side_effect=lambda mac: devices[mac][1] if mac else ""), \
                mock.patch.object(fs, "helper_moves", side_effect=moves), \
                mock.patch.object(fs.scenario_times, "times", return_value={}), \
                mock.patch.object(fs, "OUT", Path(directory, "suite-stub")):
            said = fs.spread(list(devices), where=Path(directory))
            files = {each: fs.scenario_times.read_ids(Path(directory, f"{fs.device_out(fs.OUT, mac, devices[mac][0]).name}.txt"))
                     for mac, each in zip(devices, of)}
        return files, said

    def listed(self, kind):
        with mock.patch.object(fs, "DEVICE", kind), mock.patch.object(fs, "ROUTES", fs.routes_for(kind)), \
                mock.patch.object(fs, "helper_moves", return_value=False):
            return [sc["id"] for sc in fs.scenarios()]

    def test_each_scenario_devices_share_is_run_once_and_their_own_by_each(self):
        # Seen: the classic ESP32s each listed the same 1,244, all run on each.
        pow_elite, powct, th_elite = kinds.SONOFF_POW_ELITE, kinds.SONOFF_POWCT, kinds.SONOFF_TH_ELITE
        files, said = self.spread(pow_elite, powct, th_elite)
        every = self.listed(powct)
        # But during a write the POW Elite never makes, its app the longer (rest_untouched).
        self.assertEqual({i for i in every if not i.startswith("installer>sonoff:R1rest@during")},
                         set(self.listed(pow_elite)))
        self.assertEqual(sorted({i for ids in files.values() for i in ids}), sorted(every))
        self.assertLess(sum(map(len, files.values())), 3 * len(every))
        def runs(i, *among):
            return sum(i in files[kind] for kind in among)
        # Where its Sonoff firmware has a part, or its own build: every device.
        # Carried on elsewhere back to Sonoff, with no backup there, the
        # device's Sonoff firmware is put together again, as nobackup>sonoff's.
        for own in ("sonoff>tasmota:C2:outage-30", "sonoff>tasmota:C3:deviceoff-1", "esphome>sonoff:R2:outage-30",
                    "sonoff>readout:start:none-unattended", "nobackup>sonoff:R1:outage-30",
                    *(f"{route}:{step}:crash-1-then-elsewhere" for route in ("tasmota>sonoff", "esphome>sonoff")
                      for step in ("D5", "R1")),
                    "esphome>esphome:start:safemode-ten", "tasmota>tasmota:start:notemplate-generic"):
            self.assertEqual(runs(own, pow_elite, powct, th_elite), 3, own)
        # On the device's layout: once a layout (the POW Elite's and the POWCT's alike).
        # A switch refused on Tasmota's layout goes to ESPHome, onto the
        # device's own layout.
        for laid in ("sonoff>tasmota:S1:outage-30", "installer>sonoff:R1rest@after:deviceoff-1",
                     "tasmota>esphome:L2:outage-30", "nobackup>sonoff:S1sb@during:deviceoff-1-putback-rewrite",
                     *(f"{route}:{step}:cancel-switch" for route, step in (
                         ("sonoff>tasmota", "F2"), ("esphome>tasmota", "F4"), ("sonoff>tasmota", "H1")))):
            self.assertEqual((runs(laid, pow_elite, powct), runs(laid, th_elite)), (1, 1), laid)
        # On Tasmota's layout, on a route that stays there: once a chip.
        for tasmota in ("sonoff>tasmota:F2:outage-30", "esphome>tasmota:F4rs@named:deviceoff-1"):
            self.assertEqual(runs(tasmota, pow_elite, powct, th_elite), 1, tasmota)
        self.assertTrue(all("its own" in line for line in said))

    def test_devices_the_tool_takes_another_path_for_share_nothing(self):
        # A motor's mode is asked of every firmware a run finds; a BASICR4
        # keeps its identity in its backup alone, on a layout of its own.
        for pair in ((kinds.SONOFF_TH_ELITE, kinds.SONOFF_DUALR3), (kinds.SONOFF_S60, kinds.SONOFF_BASICR4)):
            with self.subTest(pair=[kind.key for kind in pair]):
                files, _ = self.spread(*pair)
                for kind in pair:
                    self.assertEqual(files[kind], self.listed(kind))

    def test_a_motor_set_up_another_way_shares_nothing(self):
        # The tool carries a motor's mode across (motor.drives): the DualR3
        # in relay mode and each set up for a motor take each their own path.
        dualr3 = kinds.SONOFF_DUALR3
        files, _ = self.spread(dualr3, (dualr3, "motor"), (dualr3, "calibrated"))
        for each in files.values():
            self.assertEqual(each, self.listed(dualr3))

    def test_every_field_of_a_kind_is_on_the_path_or_says_why_not(self):
        # Seen: calibrated_as_s60 changes F4's, U6's and I2's work, and was in no key.
        import dataclasses
        fields = [field.name for field in dataclasses.fields(kinds.Kind)]
        for field in fields:
            with self.subTest(field=field):
                self.assertEqual([field in fs.PATH_FIELDS, field in fs.OFF_THE_PATH, field == "layout"].count(True), 1)
        self.assertLessEqual(set(fs.PATH_FIELDS) | set(fs.OFF_THE_PATH), set(fields))
        self.assertTrue(all(fs.OFF_THE_PATH.values()))

    def test_every_scenario_is_named_in_one_class_alone(self):
        # A scenario no class names is the device's own, never shared by
        # default; one named in none, or in two, is held here.
        for kind in (k for k in kinds.EVERY if k.family == "espressif"):
            for moves in (False, True):
                with mock.patch.object(fs, "DEVICE", kind), mock.patch.object(fs, "ROUTES", fs.routes_for(kind)), \
                        mock.patch.object(fs, "helper_moves", return_value=moves):
                    for sc in fs.scenarios():
                        with self.subTest(kind=kind.key, id=sc["id"]):
                            self.assertEqual(len(fs.share_classes(sc)), 1, fs.share_classes(sc))

    def test_devices_whose_helpers_start_apart_share_nothing_of_their_layout(self):
        # The POW Elite's and the POWCT's tables are alike; here the POWCT's
        # helper starts in ota_0 and moves, the POW Elite's does not.
        pow_elite, powct = kinds.SONOFF_POW_ELITE, kinds.SONOFF_POWCT
        files, _ = self.spread(pow_elite, powct, moves=lambda known=False: fs.DEVICE is powct)
        for laid in ("sonoff>tasmota:S1:outage-30", "installer>sonoff:R1rest@after:deviceoff-1"):
            self.assertEqual([laid in files[kind] for kind in (pow_elite, powct)], [True, True], laid)
        self.assertEqual(sum("sonoff>tasmota:F2:outage-30" in ids for ids in files.values()), 1)

    def test_a_device_with_no_backup_is_refused(self):
        # Without it, whether its helper moves would be guessed.
        mac = "12:34:56:ab:cd:01"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(records, "DEVICES", Path(tmp)), \
                mock.patch.object(fs, "device_kind", return_value=kinds.SONOFF_POW_ELITE), \
                mock.patch.object(fs, "device_copy", return_value=""):
            with self.assertRaisesRegex(ValueError, rf"^{mac}: no Sonoff backup, which says whether its helper moves$"):
                fs.spread([mac], where=Path(tmp))

    def test_a_scenario_named_in_no_class_is_the_devices_own(self):
        with mock.patch.object(fs, "DEVICE", kinds.SONOFF_POW_ELITE):
            self.assertIsNone(fs.share_key({"route": "sonoff>tasmota", "step": "S1", "fault": "new", "arg": 1}, False))
            self.assertIsNotNone(fs.share_key({"route": "sonoff>tasmota", "step": "S1", "fault": "crash", "arg": 1},
                                              False))

    def test_spread_takes_its_devices_as_devices_and_each_once(self):
        for argv in (["spread"], ["--device", "12:34:56:ab:cd:ef", "spread"], ["spread", "all.txt", "--devices", "x"]):
            with self.subTest(argv=argv), mock.patch.object(fs.sys, "argv", ["fault_suite.py", *argv]), \
                    mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                fs.main()
        with self.assertRaisesRegex(ValueError, "each device once"):
            fs.spread(["12:34:56:ab:cd:ef", "12:34:56:ab:cd:ef"])

    def test_spread_deals_by_the_times_of_other_machines_too(self):
        argv = ["fault_suite.py", "spread", "--devices", "12:34:56:ab:cd:01", "--times-from", "second/"]
        with mock.patch.object(fs.sys, "argv", argv), mock.patch.object(fs, "spread", return_value=[]) as spread, \
                mock.patch.dict(fs.os.environ), mock.patch.object(fs, "TUNER", fs.TUNER), \
                mock.patch.object(fs, "DEVICE", fs.DEVICE), mock.patch.object(fs, "ROUTES", fs.ROUTES), \
                mock.patch.object(fs, "MAC", fs.MAC), mock.patch.object(fs, "OUT", fs.OUT), \
                mock.patch.object(fs, "RESULTS", fs.RESULTS), mock.patch.object(fs, "LOGS", fs.LOGS), \
                mock.patch.object(fs, "FIRST", fs.FIRST), mock.patch.object(fs, "STUB_CLOUD", fs.STUB_CLOUD):
            fs.main()
        self.assertEqual(spread.call_args.kwargs["times_from"], [Path("second/")])
        with mock.patch.object(fs, "device_kind", return_value=kinds.SONOFF_POW_ELITE), \
                mock.patch.object(fs, "device_copy", return_value=""), \
                mock.patch.object(fs, "helper_moves", return_value=False), \
                mock.patch.object(fs.scenario_times, "times", return_value={}) as times, \
                tempfile.TemporaryDirectory() as directory:
            fs.spread(["12:34:56:ab:cd:01"], where=Path(directory), times_from=[Path("second/")])
        self.assertEqual(times.call_args.args[-1], Path("second/"))


class EndCheckScenarioTests(unittest.TestCase):
    def test_each_route_ending_on_a_firmware_checked_on_the_device_has_its_end_check_faulted(self):
        found = [sc for sc in fs.scenarios() if sc["step"] == fs.END_CHECK_STEP]
        self.assertEqual({sc["route"].split(">")[1] for sc in found}, {"esphome", "tasmota"})
        for sc in found:
            with self.subTest(sc["id"]):
                self.assertEqual(fs.point(sc["step"], sc["at"]), fs.fault_points.end_check())
                self.assertEqual(fs.share_classes(sc), ["own"])   # the device's own relay and meter
                self.assertEqual(fs.kind_of(sc), "any")

    def test_none_where_its_check_switches_no_relay(self):
        for changed in ({"has_relay": False}, {}):
            with self.subTest(changed), mock.patch.object(fs, "DEVICE", dataclasses.replace(fs.DEVICE, **changed)), \
                    mock.patch.object(fs, "MAC", "12:34:56:ab:cd:ef"), \
                    mock.patch.object(fs, "helper_moves", return_value=False), \
                    mock.patch.object(fs, "drives_motor", return_value=not changed):
                self.assertFalse([sc for sc in fs.scenarios() if sc["step"] == fs.END_CHECK_STEP])

    def test_the_outage_comes_in_it_from_inside_the_emulator(self):
        """Seen on a BASICR4, whose check is over in 0.2 s: the router off only once its run had ended."""
        for step in (fs.END_CHECK_STEP, "I1"):
            sc = fs.Scenario(24, {"id": "x", "route": "tasmota>esphome", "step": step, "fault": "outage", "arg": 30,
                                  "at": 40}, "/dev/null")
            with mock.patch.object(sc, "watch", return_value={"state": "stopped", "found": []}) as watch:
                sc.inject(0.0, None, fs.threading.Event(), "outage", 30)
            with self.subTest(step):
                self.assertEqual(watch.call_args.args[4], "outage")

    def test_the_router_is_on_again_where_the_watch_that_switched_it_off_said_nothing(self):
        sc = fs.Scenario(24, {"id": "x", "route": "tasmota>esphome", "step": fs.END_CHECK_STEP, "fault": "outage",
                              "arg": 30, "at": 40}, "/dev/null")
        lost = mock.Mock(poll=lambda: 0, communicate=lambda timeout=None: ("", "killed"))
        with mock.patch.object(fs.subprocess, "Popen", return_value=lost), \
                mock.patch.object(sc, "ex", side_effect=lambda *args, **_: mock.Mock(
                    returncode=int(args[0] == "pgrep"), stderr="")) as ex:
            self.assertFalse(sc.inject(0.0, None, fs.threading.Event(), "outage", 30))
        self.assertIn(mock.call(fs.DEVICE_CMD, "router", "on"), ex.call_args_list)
        self.assertTrue(sc.notes["not_applied"])   # the harness's doing, and said so

    def test_a_router_the_watch_could_not_switch_off_is_said(self):
        sc = fs.Scenario(24, {"id": "x", "route": "tasmota>esphome", "step": fs.END_CHECK_STEP, "fault": "outage",
                              "arg": 30, "at": 40}, "/dev/null")
        said = json.dumps({"state": "reached", "found": [], "armed": "error: timed out", "acted_at": None})
        with mock.patch.object(fs.subprocess, "Popen", return_value=mock.Mock(
                poll=lambda: 0, communicate=lambda timeout=None: (said, ""))), \
                mock.patch.object(sc, "fault") as fault, mock.patch.object(sc, "ex") as ex:
            self.assertFalse(sc.inject(0.0, None, fs.threading.Event(), "outage", 30))
        fault.assert_not_called()   # not brought late from here: put on again, whatever it had done
        self.assertIn(mock.call(fs.DEVICE_CMD, "router", "on"), ex.call_args_list)
        self.assertEqual(sc.notes["not_applied"], ["outage at the point: error: timed out"])


class NameTests(unittest.TestCase):
    """The device's names judged as every suite judges them at a scenario's
    end (fault_verdicts.names_judged, its own tests there): here, which
    routes ran the installer, as each of the scenario's runs recorded its
    route, as the Beken suite asks (fault_verdicts.reached_installer)."""

    def judged(self, route, names, networks=(), target=None, source=None, **inputs):
        """Scenario.name_problems' verdict on `route`, its one run recorded
        as the tool records it: from `source` (by default the route's first
        part), to the route's firmware, any other `inputs` too."""
        sc = fs.Scenario(24, {"id": "x", "route": route, "step": "D5", "fault": "deviceoff", "arg": 1, "at": 40}, "log")
        sc.started = 0
        firmware = route.split(">")[1]
        with tempfile.TemporaryDirectory() as tmp:
            state = RunState.open(Path(tmp) / "runs" / "1")
            for key, value in {"device_kind": "sonoff-s60", "source": source or route.split(">")[0],
                               "firmware": firmware, **inputs}.items():
                state.set_input(key, value)
            if firmware in espressif.FIRMWARES:   # (a readout has no route) the run got through it
                for step, _, _ in espressif.steps_for(firmware, route_source(state)):
                    state.mark(step, "done")
            with mock.patch.object(sc, "names_seen", return_value=(list(names), list(networks))), \
                    mock.patch.object(fs, "run_logs", return_value=[(1.0, state.path.parent / "run.log", "")]), \
                    mock.patch.object(fs, "MAC", MAC):
                problems = sc.name_problems(target or firmware)
        self.assertEqual((sc.notes["names"], sc.notes["networks"]), (list(names), list(networks)))
        return problems

    def test_through_the_installer_by_its_interim_name(self):
        missing = ["never asked DHCP as autoflash-recovery-CDEF, the interim firmware's name"]
        for route, source, before, after in (("sonoff>tasmota", None, "espressif", "tasmota-abcdef"),
                                             ("tasmota>esphome", None, "tasmota-abcdef", "esphome-abcdef"),
                                             ("esphome>sonoff", None, "esphome-abcdef", "espressif"),
                                             ("nobackup>sonoff", "tasmota", "tasmota-abcdef", "espressif")):
            with self.subTest(route=route):
                self.assertEqual(self.judged(route, [before, "autoflash-recovery-CDEF", after], source=source), [])
                self.assertEqual(self.judged(route, [before, after], ["autoflash-recovery-CDEF"], source=source),
                                 missing)
        # The installer's way back: the device on it from the start.
        self.assertEqual(self.judged("installer>sonoff", ["autoflash-recovery-CDEF", "espressif"]), [])
        self.assertEqual(self.judged("installer>sonoff", ["espressif"]), missing)
        # An update a newer bootloader sends through the helper, as the run recorded it.
        self.assertEqual(self.judged("update>esphome", ["esphome-abcdef"], source="outdated",
                                     update_bootloader=True), missing)

    def test_routes_without_it_ask_nothing_of_it(self):
        self.assertEqual(self.judged("update>esphome", ["esphome-abcdef"], source="outdated",
                                     update_bootloader=False), [])
        self.assertEqual(self.judged("update>tasmota", ["tasmota-abcdef"], source="outdated"), [])
        # A readout ends on the firmware it began on.
        self.assertEqual(self.judged("sonoff>readout", ["espressif"], target="sonoff"), [])
        # Converted, then the same firmware again (tasmota>tasmota, a lost app put back).
        self.assertEqual(self.judged("tasmota>tasmota", ["tasmota-abcdef"]), [])

    def test_the_networks_it_put_out_from_its_serial_log_repeats_folded(self):
        sc = fs.Scenario(24, {"id": "x", "route": "sonoff>tasmota"}, "log")
        serial = ("esp32_wifi: guest SoftAP autoflash-recovery-CDEF up\n"
                  "esp32_wifi: guest SoftAP autoflash-recovery-CDEF up\nesp32_wifi: guest SoftAP ESP_ABCDF0 up\n")
        with mock.patch.object(sc, "dhcp_log", return_value=""), mock.patch.object(sc, "serial_text", return_value=serial):
            self.assertEqual(sc.names_seen(), ([], ["autoflash-recovery-CDEF", "ESP_ABCDF0"]))


class StartsTests(unittest.TestCase):
    """The saved starting devices a batch needs are made before it runs (saved_starts.ensure)."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.emu = Path(tmp.name)
        self.made = []
        self.only = []
        for patch in (mock.patch.object(fs, "EMU", self.emu), mock.patch.object(fs, "MAC", MAC),
                      mock.patch.object(fs, "DEVICE", kinds.SONOFF_S60),
                      mock.patch.object(fs, "ROUTES", fs.routes_for(kinds.SONOFF_S60)),
                      mock.patch.object(fs, "STUB_CLOUD", True), mock.patch.object(fs, "NO_CLOUD", False),
                      mock.patch.object(fs, "LOGS", self.emu / "logs"),
                      mock.patch.object(fs, "untrusting_starts", return_value=[]),
                      mock.patch.object(fs.emulator_instances, "running", return_value=set()),
                      mock.patch.object(fs.saved_starts, "POLL", 0.01), mock.patch("builtins.print")):
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(lambda: [fs.saved_starts.HELD.pop(path).close() for path in list(fs.saved_starts.HELD)])

    def ensure(self, rows, **options):
        saved_starts.ensure(fs.needs(), rows, **options)

    def row(self, route, step="D5", fault="crash", **more):
        return {"id": f"{route}:{step}:{fault}", "route": route, "step": step, "fault": fault, "arg": 1, **more}

    def make(self, start, recipe=None, flash=b"\0"):
        """`start` saved with `flash`, made from the start it is made from as that is now
        (every one's flash is the same unless given)."""
        folder = self.emu / "saved" / fs.saved(start)
        folder.mkdir(parents=True, exist_ok=True)
        (folder / "flash.bin").write_bytes(flash)
        if recipe is not None:
            fs.saved_starts.write_recipe(folder, recipe)
        source = fs.start_sources().get(start)
        if source:
            made_from = fs.saved_starts.flash_digest(self.emu / "saved" / fs.saved(source))
            (folder / fs.saved_starts.SOURCE_FILE).write_text(made_from or hashlib.sha256(b"\0").hexdigest(),
                                                              encoding="utf-8")

    def makers(self):
        """prep and prep-update stood in for: each makes the starts it makes (as `start_makers` says)."""
        def maker(name):
            def make(slot=None, crew=None, only=None):
                self.made.append((name, slot))
                self.only.append(only)
                for start, by in fs.start_makers().items():
                    if by == name:
                        self.make(start, fs.start_recipes().get(start))
            return make
        return mock.patch.multiple(fs, prep=maker("prep"), prep_update=maker("prep-update"))

    def test_a_scenario_begins_from_the_start_of_its_route_past_the_cloud_where_it_has_one(self):
        self.assertEqual(fs.start_of(self.row("esphome>tasmota", "F2")), "suite-esphome")
        self.assertEqual(fs.start_of(self.row("sonoff>tasmota", "C3")), "suite-stockC2-tasmota")
        self.assertEqual(fs.start_of(self.row("sonoff>tasmota", "S1")), "suite-afterD5-tasmota")
        self.assertEqual(fs.start_of(self.row("installer>sonoff", "R1")), "suite-afterD5-tasmota")
        self.assertEqual(fs.start_of(self.row("update>esphome", "U1")), "suite-esphome-earlier")
        self.assertEqual(fs.start_of(self.row("tasmota>readout", "start", "none")), "suite-tasmota")

    def test_a_scenario_from_sonoffs_firmware_or_an_earlier_releases_tree_needs_none(self):
        for sc in (self.row("sonoff>tasmota", "C2"), self.row("sonoff>tasmota", "C2", "legacy"),
                   self.row("tasmota>esphome", "start", "legacy"), self.row("sonoff>readout", "start", "none"),
                   self.row(fs.READOUT_ALL, "start", "none")):
            self.assertIsNone(fs.start_of(sc), sc)

    def test_a_fault_that_names_its_firmware_begins_from_that_one_whatever_its_route(self):
        for fault, start in fs.FAULT_STARTS.items():
            self.assertEqual(fs.start_of(self.row("tasmota>sonoff", "start", fault)), start)
        self.assertEqual(fs.start_of(self.row("sonoff>tasmota", "start", "bootloop")), "suite-afterD5-tasmota")
        self.assertEqual(fs.start_of(self.row("esphome>tasmota", "start", "bootloop")), "suite-esphome")

    def test_every_scenario_of_every_ready_device_begins_from_a_start_a_command_makes(self):
        # A start named in the suite's code and made by none would be NOT-FIRED on every scenario from it.
        for kind in (k for k in kinds.READY if k.family == "espressif"):
            with mock.patch.object(fs, "DEVICE", kind), mock.patch.object(fs, "ROUTES", fs.routes_for(kind)), \
                    mock.patch.object(fs, "helper_moves", return_value=True):
                makers = fs.start_makers()
                self.assertEqual(set(makers.values()) - {"prep", "prep-update"}, set())
                for sc in fs.scenarios():
                    start = fs.start_of(sc)
                    self.assertTrue(start is None or start in makers, (kind.key, sc["id"], start))

    def test_every_start_the_code_names_is_made_by_a_command(self):
        import ast
        tree = ast.parse(Path(fs.__file__).read_text(encoding="utf-8"))
        named = {node.value for node in ast.walk(tree) if isinstance(node, ast.Constant) and isinstance(node.value, str)
                 and node.value.startswith("suite-") and " " not in node.value} - {"suite-stub"}   # the results folder
        self.assertTrue(named)
        self.assertLessEqual(named, set(fs.start_makers()))
        self.assertEqual(set(fs.FAULT_STARTS.values()) - set(fs.start_makers()), set())

    def test_update_routes_are_made_by_prep_update_and_the_rest_by_prep(self):
        self.assertEqual({route for route in fs.ROUTES if route.startswith("update>")}, fs.UPDATE_ROUTES)
        self.assertEqual({fs.ROUTES[route][0] for route in fs.UPDATE_ROUTES},
                         {start for start, maker in fs.start_makers().items() if maker == "prep-update"})
        # The update>tasmota start is a copy of the converted Tasmota one, which prep makes first.
        self.assertEqual(fs.needed_starts([self.row("update>tasmota", "U5"), self.row("update>esphome", "U1")]),
                         {"suite-esphome-earlier": "prep-update", "suite-tasmota": "prep",
                          "suite-tasmota-earlier": "prep-update"})
        self.assertEqual(fs.needed_starts([self.row("update>esphome", "U1")]),
                         {"suite-esphome-earlier": "prep-update"})
        self.assertEqual(fs.needed_starts([self.row("sonoff>esphome", "D5"), self.row("sonoff>esphome", "I1")]),
                         {"suite-stockC2-esphome": "prep", "suite-afterD5-esphome": "prep"})

    def test_a_tree_with_no_starts_has_them_made_before_any_scenario_runs(self):
        rows = [self.row("update>tasmota", "U5"), self.row("esphome>tasmota", "F2")]
        ran = []

        def worker(n, todo, lock, cloud, *rest):
            ran.append(list(self.made))
        with self.makers(), mock.patch.object(fs, "scenarios", return_value=rows), \
                mock.patch.object(fs.fault_verdicts, "latest", return_value={}), mock.patch.object(fs, "worker", worker), \
                mock.patch.dict(fs.os.environ, {"AUTOFLASH_EMU_STUB_WORKERS": "1"}), mock.patch.object(fs.time, "sleep"), \
                mock.patch.object(fs, "report"), mock.patch.object(fs.scenario_times, "times", return_value={}), \
                mock.patch("builtins.print"):
            fs.batch()
        # In their order, the slot a batch's makers take, and done before the first worker ran.
        self.assertEqual([name for name, _ in self.made], ["prep", "prep-update"])
        for _, slot in self.made:   # the slot a batch's makers take: a bounded wait for room
            self.assertIs(slot, saved_starts.admitted)
        self.assertEqual(ran, [self.made])

    def test_no_prep_refuses_naming_the_start_and_the_command_before_any_scenario_runs(self):
        rows = [self.row("update>esphome", "U1")]
        self.make("suite-esphome")
        with self.makers(), mock.patch.object(fs, "scenarios", return_value=rows), \
                mock.patch.object(fs.fault_verdicts, "latest", return_value={}), \
                mock.patch.object(fs, "worker", side_effect=AssertionError("a scenario was run")), \
                self.assertRaises(SystemExit) as refused:
            fs.batch(prep_missing=False)
        text = str(refused.exception)
        self.assertIn(fs.saved("suite-esphome-earlier"), text)
        self.assertIn(f"fault_suite.py --device {MAC} --stub-cloud --first-instance N prep-update", text)
        self.assertEqual(self.made, [])
        self.assertFalse((fs.LOGS.parent / "results.jsonl").exists())

    def test_a_start_made_with_other_firmware_or_on_a_ca_the_stub_no_longer_serves_is_made_again(self):
        rows = [self.row("esphome>tasmota", "F2")]
        with self.makers(), mock.patch.object(fs, "installs", return_value={"v": 1}):
            self.make("suite-esphome", {"v": 1, "ca": None})   # on the stub, with no CA made yet
            self.ensure(rows)
            self.assertEqual(self.made, [])
            with mock.patch.object(fs, "installs", return_value={"v": 2}):
                self.ensure(rows)
            self.assertEqual([name for name, _ in self.made], ["prep"])
            fs.saved_starts.write_recipe(fs.converted_start("esphome"), {"v": 1, "ca": None})
            with mock.patch.object(fs, "untrusting_starts",
                                   side_effect=lambda: [] if len(self.made) > 1 else [fs.saved("suite-esphome")]):
                self.ensure(rows)
            self.assertEqual([name for name, _ in self.made], ["prep", "prep"])

    def test_a_start_saved_under_a_name_before_is_not_read_the_devices_own_is_made(self):
        rows = [self.row("esphome>tasmota", "F2")]
        for old in ("stub-suite-esphome", "stub-suite-esphome-cdef"):
            (self.emu / "saved" / old).mkdir(parents=True)
            (self.emu / "saved" / old / "flash.bin").write_bytes(b"\0")
        with self.makers():
            self.ensure(rows)
        self.assertEqual([name for name, _ in self.made], ["prep"])
        self.assertTrue((self.emu / "saved" / fs.saved("suite-esphome") / "flash.bin").exists())

    def test_the_earlier_tasmota_is_refused_where_this_computer_cannot_fetch_it(self):
        rows = [self.row("update>tasmota", "U5")]
        for stub in (True, False):
            with self.subTest(stub=stub), self.makers(), mock.patch.object(fs, "NO_CLOUD", True), \
                    mock.patch.object(fs, "STUB_CLOUD", stub):
                self.make("suite-tasmota", fs.start_recipes()["suite-tasmota"])
                with self.assertRaisesRegex(SystemExit, r"suite-tasmota-earlier\S* cannot be made.*GitHub.*NO_CLOUD=1.*"
                                                        r"prep-update"):
                    self.ensure(rows)
            self.assertEqual(self.made, [])
        # Made on a computer that can, it is used.
        self.make("suite-tasmota-earlier", fs.start_recipes()["suite-tasmota-earlier"])
        with self.makers(), mock.patch.object(fs, "NO_CLOUD", True):
            self.ensure(rows)

    def test_where_no_device_reaches_ewelink_every_start_a_real_cloud_prep_would_make_is_refused_at_once(self):
        # Else prep ran against the real cloud for up to an hour a start and failed.
        rows = [self.row("esphome>tasmota", "F2"), self.row("sonoff>tasmota", "S1")]
        with self.makers(), mock.patch.object(fs, "NO_CLOUD", True), mock.patch.object(fs, "STUB_CLOUD", False), \
                self.assertRaisesRegex(SystemExit, r"cannot be made on this computer.*never reach eWeLink.*"
                                                   r"--device \S+ --first-instance N prep\.$"):
            self.ensure(rows)
        self.assertEqual(self.made, [])
        # The copy with no backup reaches no cloud: where its source is ready, it is made all the same.
        with self.makers(), mock.patch.object(fs, "NO_CLOUD", True), mock.patch.object(fs, "STUB_CLOUD", False):
            self.make("suite-tasmota", fs.start_recipes()["suite-tasmota"])
            self.ensure([self.row("nobackup>sonoff", "R1")])
        self.assertEqual(self.only, [{"suite-tasmota-nobackup"}])
        self.made.clear()
        # A stub run has no eWeLink to need; one with every start ready asks nothing.
        with self.makers(), mock.patch.object(fs, "NO_CLOUD", True), mock.patch.object(fs, "STUB_CLOUD", True):
            self.ensure(rows)
        self.assertEqual([name for name, _ in self.made], ["prep"])

    def test_a_real_cloud_making_without_the_account_is_refused_at_once_naming_the_command(self):
        # It went into prep, which stopped on "No .env", and the batch said only NOT MADE, see the log.
        rows = [self.row("esphome>tasmota", "F2"), self.row("update>tasmota", "U5")]
        unread = mock.Mock(spec=["stat"], **{"stat.side_effect": FileNotFoundError})   # no way to read it
        with self.makers(), mock.patch.object(fs, "STUB_CLOUD", False), mock.patch.object(fs, "ACCOUNT_FILE", unread), \
                self.assertRaisesRegex(SystemExit, r"suite-esphome\S* cannot be made on this computer: .*eWeLink account.*"
                                                   r"--device \S+ --first-instance N prep\.$"):
            self.ensure(rows)
        self.assertEqual(self.made, [])
        absent = self.emu / "no-account"
        with mock.patch.object(fs, "STUB_CLOUD", False), mock.patch.object(fs, "ACCOUNT_FILE", absent):
            # The update>tasmota and nobackup starts are copies made here: made without one.
            self.assertIsNone(fs.cannot_make("suite-tasmota-earlier", "prep-update"))
            self.assertIsNone(fs.cannot_make("suite-tasmota-nobackup", "prep"))
            absent.write_text("", encoding="utf-8")   # empty, as unattended-test.sh refuses it
            self.assertEqual(fs.cannot_make("suite-esphome", "prep"), fs.NO_ACCOUNT_FILE)
            absent.write_text("x", encoding="utf-8")
            self.assertIsNone(fs.cannot_make("suite-esphome", "prep"))

    def test_the_starts_an_update_start_is_copied_from_are_checked_too(self):
        # An update>tasmota-only batch never names suite-tasmota in a route, but copies it.
        rows = [self.row("update>tasmota", "U5")]
        with self.makers(), mock.patch.object(fs, "installs", return_value={"v": 1}):
            for start in ("suite-tasmota", "suite-tasmota-earlier"):
                self.make(start, fs.start_recipes()[start])
            self.ensure(rows)
            self.assertEqual(self.made, [])
            with mock.patch.object(fs, "installs", return_value={"v": 2}):   # the pin moved: the base is stale
                self.ensure(rows)
        # The base is made again, and so is the copy of it the update's start is.
        self.assertEqual([name for name, _ in self.made], ["prep", "prep-update"])
        self.assertEqual(self.only, [{"suite-tasmota"}, {"suite-tasmota-earlier"}])

    def test_a_copy_of_a_start_made_again_since_by_another_batch_is_made_again(self):
        # A batch with no update scenario, after a Tasmota pin moved, made suite-tasmota again; the update's
        # start, a copy of it, was then found ready, and ran from the old Tasmota start.
        rows = [self.row("update>tasmota", "U5")]
        recipes = fs.start_recipes()
        with self.makers():
            self.make("suite-tasmota", recipes["suite-tasmota"])
            self.make("suite-tasmota-earlier", recipes["suite-tasmota-earlier"])
            self.ensure(rows)
            self.assertEqual(self.made, [])
            self.make("suite-tasmota", recipes["suite-tasmota"], flash=b"made again")
            self.ensure(rows)
        self.assertEqual(self.only, [{"suite-tasmota-earlier"}])

    def test_each_start_made_from_another_keeps_which_flash_it_was_made_from(self):
        kept = {}
        with mock.patch.object(fs, "make_start", side_effect=lambda save, *a, **k: kept.update({save: k.get("source")})), \
                mock.patch.object(fs, "helper_started"), mock.patch.object(fs.prune_captures, "suggest"), \
                mock.patch.object(fs, "prep_crew"), mock.patch.object(fs, "legacy_tree"), \
                mock.patch.object(fs, "earlier_tasmota", return_value=b""), \
                mock.patch.object(fs.saved_starts, "replace",
                                  side_effect=lambda final, fill, recipe, source=None: kept.update({final.name: source})):
            fs.prep()
            fs.prep_update()
        sources = fs.start_sources()
        self.assertEqual(kept["suite-afterD5-tasmota"], sources["suite-afterD5-tasmota"])
        for start in ("suite-tasmota-nobackup", "suite-tasmota-earlier"):
            self.assertEqual(kept[fs.saved(start)], self.emu / "saved" / fs.saved(sources[start]))
        self.assertIsNone(kept["suite-tasmota"])

    def test_prep_makes_only_the_starts_given_and_what_is_made_from_them(self):
        made = []
        with mock.patch.object(fs, "make_start", side_effect=lambda save, *a, **k: made.append(save)), \
                mock.patch.object(fs, "helper_started"), mock.patch.object(fs, "no_backup_start") as nobackup, \
                mock.patch.object(fs.prune_captures, "suggest"), mock.patch.object(fs, "prep_crew"):
            fs.prep(only={"suite-stockC2-esphome"})
            # The converted device and the one past D5 are left; the one past D5 is made from the stock one.
            self.assertEqual(made, ["suite-stockC2-esphome", "suite-afterD5-esphome"])
            nobackup.assert_not_called()
            made.clear()
            fs.prep(only={"suite-tasmota"})
            self.assertEqual(made, ["suite-tasmota"])
            nobackup.assert_called_once()   # a copy of the one remade
            made.clear()
            fs.prep()
            self.assertEqual(len(made), 6)

    def test_prep_and_prep_update_make_the_stub_ca_before_they_tell_the_recipes_that_hold_it(self):
        """Else a fresh tree's first making would record no CA, and be made again at the next look."""
        order, real = mock.Mock(), fs.start_recipes
        with mock.patch.object(fs, "STUB_CLOUD", True), \
                mock.patch.object(fs, "stub_ca_made", side_effect=lambda: order.stub_ca_made()), \
                mock.patch.object(fs, "start_recipes", side_effect=lambda: (order.start_recipes(), real())[1]), \
                mock.patch.object(fs, "make_start"), mock.patch.object(fs, "helper_started"), \
                mock.patch.object(fs, "no_backup_start"), mock.patch.object(fs.prune_captures, "suggest"), \
                mock.patch.object(fs, "prep_crew"), mock.patch.object(fs, "legacy_tree"), \
                mock.patch.object(fs, "earlier_tasmota", return_value=b"x"), \
                mock.patch.object(fs.saved_starts, "replace"):
            fs.prep(only=set())
            fs.prep_update(only=set())
        self.assertEqual([name for name, _, _ in order.mock_calls],
                         ["stub_ca_made", "start_recipes", "stub_ca_made", "start_recipes"])

    def test_prep_makes_its_chains_side_by_side_each_made_from_another_after_it(self):
        ran, lock, pause = [], threading.Lock(), time.sleep

        def make(save, *args, n=None, **options):
            with lock:
                ran.append(("began", save, n))
            pause(0.02)
            with lock:
                ran.append(("ended", save, n))
        with mock.patch.object(fs, "prep_at_once", return_value=3), mock.patch.object(fs, "make_start", side_effect=make), \
                mock.patch.object(fs, "no_backup_start", side_effect=lambda: ran.append(("copied", "nobackup", None))), \
                mock.patch.object(fs.emulator_cap, "take",
                                  side_effect=lambda family, first, count: range(first, first + count)), \
                mock.patch.object(fs.prune_captures, "suggest"), \
                mock.patch.object(fs, "making_lock", return_value=contextlib.nullcontext()), \
                mock.patch.object(fs, "prep_crew", return_value=mock.Mock(guard=contextlib.nullcontext)), \
                mock.patch.object(fs.saved_starts, "say"):
            fs.prep()
        self.assertEqual({n for _, _, n in ran if n is not None}, {fs.FIRST, fs.FIRST + 1, fs.FIRST + 2})

        def at(what, start):
            return next(index for index, entry in enumerate(ran) if entry[:2] == (what, start))
        for target in ("tasmota", "esphome"):
            stock, (after, _) = fs.ROUTES[f"sonoff>{target}"][0], fs.AFTER_CLOUD[f"sonoff>{target}"]
            self.assertLess(at("ended", stock), at("began", after), "made from the stock one, once it is made")
        self.assertLess(at("ended", fs.ROUTES["tasmota>sonoff"][0]), at("copied", "nobackup"))

    def test_prep_runs_one_at_a_time_on_ewelink_and_as_a_stub_batch_does_on_the_stub(self):
        with mock.patch.object(fs, "STUB_CLOUD", False):
            self.assertEqual(fs.prep_at_once(), 1)
        with mock.patch.object(fs, "STUB_CLOUD", True), mock.patch.dict(os.environ, {"AUTOFLASH_EMU_STUB_WORKERS": "3"}):
            self.assertEqual(fs.prep_at_once(), 3)

    def test_prep_update_makes_only_the_starts_given_each_with_its_own_recipe(self):
        made, recipes = [], {}
        with mock.patch.object(fs, "make_start", side_effect=lambda save, *a, **k: made.append(save)), \
                mock.patch.object(fs, "legacy_tree"), mock.patch.object(fs, "prep_crew"), \
                mock.patch.object(fs, "earlier_tasmota", return_value=b"x"), \
                mock.patch.object(fs.saved_starts, "replace",
                                  side_effect=lambda final, fill, recipe, source: recipes.update({final.name: recipe})):
            fs.prep_update(only={"suite-esphome-earlier"})
            self.assertEqual((made, recipes), (["suite-esphome-earlier"], {}))
            fs.prep_update(only={"suite-tasmota-earlier"})
        self.assertEqual(recipes, {fs.saved("suite-tasmota-earlier"): fs.start_recipes()["suite-tasmota-earlier"]})
        self.assertEqual(made, ["suite-esphome-earlier"])

    def test_starts_makes_what_a_file_needs_and_check_says_what_is_not_ready(self):
        rows = [self.row("update>tasmota", "U5"), self.row("esphome>tasmota", "F2")]
        ids = self.emu / "ids.txt"
        ids.write_text(rows[1]["id"] + "\n", encoding="utf-8")
        with self.makers(), mock.patch.object(fs, "scenarios", return_value=rows):
            with self.assertRaisesRegex(SystemExit, "suite-esphome@"):
                saved_starts.starts(fs.needs(), list(fs.scenarios()), str(ids), False, True)
            self.assertEqual(self.made, [])
            saved_starts.starts(fs.needs(), list(fs.scenarios()), str(ids), False, False)
            self.assertEqual([name for name, _ in self.made], ["prep"])

    def test_an_option_of_another_command_is_an_error_not_ignored(self):
        for command, option in (("prep", "--again"), ("batch", "--check"), ("starts", "--no-prep")):
            with self.subTest(command=command, option=option), mock.patch.object(fs.sys, "argv", ["fault_suite.py", "--device", MAC,
                                                                                    command, option]), \
                    mock.patch("sys.stderr"), self.assertRaises(SystemExit) as refused:
                fs.main()
            self.assertEqual(refused.exception.code, 2)

    def test_the_test_copy_of_a_public_dump_is_made_only_by_a_run_that_needs_it_never_before_a_refusal(self):
        rows = [self.row("esphome>tasmota", "F2")]
        with self.makers(), mock.patch.object(fs, "own_copy") as copy, mock.patch.object(fs, "scenarios", return_value=rows):
            with self.assertRaises(SystemExit):   # --no-prep: refused with nothing fetched or made
                saved_starts.ensure(fs.needs(), rows, build=False)
            copy.assert_not_called()
            saved_starts.ensure(fs.needs(), rows)   # a maker runs: the copy first
            copy.assert_called_once_with()

    def test_the_device_of_a_copy_not_made_yet_is_told_by_its_recipe_not_its_record(self):
        from tools.espressif.emulator import public_dump
        mac = public_dump.recipe("sonoff-pow-elite").mac
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(fs.records, "DEVICES", Path(tmp)):
            self.assertIs(fs.device_kind(mac), kinds.SONOFF_POW_ELITE)
            self.assertEqual(fs.device_copy(public_dump.recipe("sonoff-s60", "ota0").mac), "ota0")

    def test_list_for_a_kind_reads_no_record_and_makes_no_copy(self):
        with mock.patch.object(fs.sys, "argv", ["fault_suite.py", "--kind", "sonoff-pow-elite", "list", "gate", "small"]), \
                mock.patch("tools.espressif.emulator.public_dump.make_missing") as copy, \
                mock.patch.object(fs.records, "read_device", side_effect=AssertionError("read a record")), \
                mock.patch("builtins.print") as printed:
            fs.main()
        copy.assert_not_called()
        self.assertTrue(printed.called)
        for argv in (["--kind", "sonoff-s61", "list"], ["--kind", "nonsense", "list"], ["--kind", "sonoff-s60", "report"],
                     ["--device", MAC, "--kind", "sonoff-s60", "list"]):
            with self.subTest(argv), mock.patch.object(fs.sys, "argv", ["fault_suite.py", *argv]), \
                    mock.patch("sys.stderr"), self.assertRaises(SystemExit):
                fs.main()

    def test_the_starts_a_start_is_made_from_are_needed_too_whichever_routes_name_them(self):
        # Seen as "No device kept as ..." and a FileNotFoundError: the one past D5 is made from the stock one,
        # the one with no backup and the update's from the converted Tasmota one.
        self.assertEqual(fs.needed_starts([self.row("sonoff>tasmota", "S1")]),
                         {"suite-afterD5-tasmota": "prep", "suite-stockC2-tasmota": "prep"})
        self.assertEqual(fs.needed_starts([self.row("nobackup>sonoff", "R1")]),
                         {"suite-tasmota": "prep", "suite-tasmota-nobackup": "prep"})
        self.assertEqual(fs.needed_starts([self.row("installer>sonoff", "R1")]),
                         {"suite-afterD5-tasmota": "prep", "suite-stockC2-tasmota": "prep"})
        sources = fs.start_sources()
        # Every one of them is a start a command makes.
        self.assertLessEqual(set(sources) | set(sources.values()), set(fs.start_makers()))

    def test_a_start_made_from_a_stale_source_is_made_again_with_it(self):
        rows = [self.row("sonoff>tasmota", "S1")]
        recipes = fs.start_recipes()
        with self.makers():
            for start in ("suite-stockC2-tasmota", "suite-afterD5-tasmota"):
                self.make(start, recipes[start])
            self.ensure(rows)
            self.assertEqual(self.made, [])
            with mock.patch.object(fs, "start_recipes", return_value={**recipes, "suite-stockC2-tasmota": {"bridge": 0}}):
                self.ensure(rows)
        self.assertEqual(self.only, [{"suite-stockC2-tasmota", "suite-afterD5-tasmota"}])

    def test_a_pin_of_the_earlier_tasmota_moving_leaves_a_converted_start_ready(self):
        # installs() had `earlier` in it: moving that pin made every converted Tasmota start stale.
        before = fs.start_recipes()["suite-tasmota"]
        self.assertNotIn("earlier", before)
        with mock.patch.object(fs, "earlier_tasmota_pins", return_value=[{"tag": "v0.0.1"}]):
            recipes = fs.start_recipes()
        self.assertEqual(recipes["suite-tasmota"], before)
        self.assertEqual(recipes["suite-tasmota-earlier"], {"earlier": "v0.0.1", "ca": None})

    def test_a_prep_on_its_own_makes_its_starts_under_the_exclusive_lock_and_a_batchs_takes_it_once(self):
        held = []
        with mock.patch.object(fs, "make_start", side_effect=lambda *a, **k: held.append(set(saved_starts.LOCKED))), \
                mock.patch.object(fs, "helper_started"), mock.patch.object(fs, "no_backup_start"), \
                mock.patch.object(fs.prune_captures, "suggest"), mock.patch.object(fs, "prep_crew"), \
                mock.patch.object(fs, "earlier_tasmota", return_value=b""), mock.patch.object(fs, "legacy_tree"), \
                mock.patch.object(fs.saved_starts, "replace"):
            fs.prep()
            fs.prep_update()
        self.assertTrue(held and all(len(locked) == 1 for locked in held), held)
        self.assertEqual(saved_starts.LOCKED, set())
        # A second making of the device, another process's, is refused while one holds it.
        with mock.patch.object(saved_starts, "MAKE_WAIT", 0.1), mock.patch.object(saved_starts, "POLL", 0.01):
            saved = self.emu / "saved"
            with fs.making_lock():
                other = open(saved / saved_starts.LOCK_FILE.format(whose=saved_starts.device(fs.DEVICE, MAC)), "a+",
                             encoding="utf-8")
                self.addCleanup(other.close)
                with self.assertRaises(BlockingIOError):
                    saved_starts.fcntl.flock(other, saved_starts.fcntl.LOCK_EX | saved_starts.fcntl.LOCK_NB)

    def test_the_makers_of_one_command_share_one_crew_and_so_one_stopper(self):
        crews = []
        with mock.patch.object(fs, "prep_crew", side_effect=lambda: crews.append(object()) or crews[-1]), \
                mock.patch.object(fs, "own_copy"), \
                mock.patch.object(fs, "prep", side_effect=lambda slot, crew, names: self.made.append(crew)), \
                mock.patch.object(fs, "prep_update", side_effect=lambda slot, crew, names: self.made.append(crew)):
            needs = fs.needs()
            needs.makers["prep"](set())
            needs.makers["prep-update"](set())
        self.assertEqual(len(crews), 1)
        self.assertEqual(self.made, [crews[0], crews[0]])

    def test_the_refusals_ask_for_an_instance_of_ones_own_choice(self):
        self.assertIn("--first-instance N", fs.start_command("prep"))

    def test_the_starts_are_looked_at_before_any_instance_or_test_copy_is_asked_for_by_a_refusal(self):
        rows = [self.row("esphome>tasmota", "F2")]
        with mock.patch.object(fs.emulator_cap, "take", side_effect=AssertionError("took an instance")), \
                mock.patch.object(fs, "own_copy", side_effect=AssertionError("made the copy")), \
                self.assertRaises(SystemExit):
            self.ensure(rows, build=False)

    def test_the_commands_take_the_options(self):
        with mock.patch.object(fs.sys, "argv", ["fault_suite.py", "--device", MAC, "batch", "--no-prep"]), \
                mock.patch.object(fs, "device_kind", return_value=kinds.SONOFF_S60), \
                mock.patch("tools.espressif.emulator.public_dump.make_missing") as copy, \
                mock.patch.object(fs, "batch") as batch:
            fs.main()
        batch.assert_called_once_with(None, False)
        copy.assert_not_called()   # batch makes it itself, once its starts are ready


class SettingsScenarioTests(unittest.TestCase):
    """The read of Sonoff's settings cut off (go_settings), as the Beken
    suite's settings_scenario."""

    FOUND = [sc for sc in fs.scenarios() if sc["at"] in fs.fault_points.SETTINGS_POINTS]
    READ, CHANGED = FOUND[0], FOUND[-1]

    def gone(self, sc, code=0, backup="as read out", taken=(None, None), fires=True, state=True):
        """go_settings of `sc`: what it did, and how it ended."""
        from tools.repo import emulator_check
        steps, answers = [], list(taken)
        with tempfile.TemporaryDirectory() as tmp:
            scenario = fs.Scenario(24, sc, Path(tmp, "tool.log"))
            scenario.state = Path(tmp)
            if state:
                (scenario.state / "stub-reported.json").write_text('{"1000abcdef": {}}', encoding="utf-8")

            def inject(_since, _headers, _stop, fault, arg):
                steps.append(f"{fault}-{arg}")
                scenario.fired = 1.0 if fires else None

            def run_tool(target, extra=(), fresh=False, **_):
                steps.append((target, fresh))
                return code if target == "readout" else 0

            def given(_n, deviceid, _log, params):
                self.assertEqual(deviceid, "1000abcdef")
                steps.append(params["pulses"][0]["width"])
                return answers.pop(0)
            with mock.patch.object(scenario, "run_tool", side_effect=run_tool), \
                    mock.patch.object(scenario, "readout_result", return_value="Readout kept, not sent"), \
                    mock.patch.object(scenario, "screen_result", return_value="Stopped"), \
                    mock.patch.object(scenario, "inject", side_effect=inject), \
                    mock.patch.object(scenario, "ex", side_effect=lambda *args, **_: steps.append(args[-1])), \
                    mock.patch.object(scenario, "again", side_effect=lambda results, target, extra, untried=None: (
                        "again", len(results), target, untried)), \
                    mock.patch.object(scenario, "finish", side_effect=lambda results, special, set_up: (special, set_up)), \
                    mock.patch.object(fs.time, "sleep"), \
                    mock.patch.object(fs.fault_verdicts, "backup_files", return_value={"a": backup} if backup else {}), \
                    mock.patch.object(emulator_check, "params_in_app", side_effect=given):
                ended = scenario.go_watched()
        return steps, ended, scenario

    def test_it_is_read_out_given_a_setting_since_then_tried(self):
        from tools.repo import emulator_check
        steps, ended, scenario = self.gone(self.READ)
        self.assertEqual((steps[:2], sorted(map(str, steps[2:]))), (
            [("readout", True), emulator_check.GOES_OFF], ["('tasmota', False)", "deviceoff-1"]))
        self.assertEqual((ended, scenario.set_up_runs), (("again", 2, "tasmota", None), 1))
        self.assertEqual(self.gone(self.READ, fires=False)[1], ("again", 2, "tasmota", "NOT-FIRED"))

    def test_the_setting_is_changed_on_sonoffs_firmware_started_again_by_a_power_cut(self):
        from tools.repo import emulator_check
        steps, ended, scenario = self.gone(self.CHANGED)
        self.assertEqual(steps[:2], [("readout", True), emulator_check.MOVED_INCHING])
        self.assertEqual(steps[-2:], ["restart", emulator_check.GOES_OFF])
        self.assertEqual((ended, scenario.notes), (("again", 2, "esphome", None), {}))
        _, _, scenario = self.gone(self.CHANGED, taken=(None, "it was not taken (504)"))
        self.assertTrue(fs.fault_verdicts.not_fired("crash", 1, scenario.notes, {}))

    def test_a_device_that_could_not_be_set_up_tried_nothing(self):
        for why, wrong in (("exit status 1", {"code": 1}), ("kept no backup", {"backup": None}),
                           ("not taken", {"taken": ["it was not taken (504)"]}), ("no id", {"state": False})):
            with self.subTest(why):
                steps, ended, scenario = self.gone(self.READ, **wrong)
                self.assertEqual(ended, ("NOT-FIRED", True))
                self.assertIn(why, scenario.notes["set_up"])
                self.assertNotIn(("tasmota", False), steps)

    def test_the_converted_device_is_asked_for_the_setting_and_its_backup_looked_at(self):
        from tools.repo import emulator_check
        scenario = fs.Scenario(24, self.READ, "/dev/null")
        scenario.backup_taken = {"a": "as read out"}
        for problem, verdict in ((None, None), ("relay 1 has no time set", fs.fault_verdicts.OLD_SETTINGS)):
            with mock.patch.object(emulator_check, "setting_problem", return_value=problem) as asked, \
                    mock.patch.object(fs.fault_verdicts, "backup_files", return_value={"a": "as read out"}):
                self.assertEqual(scenario.settings_wrong("tasmota"), verdict)
            self.assertEqual(asked.call_args.args[:3], (fs.DEVICE, "127.0.0.1:8104", "tasmota"))

    def finished(self, wrong, special=None, sc=READ, converted=True):
        """finish()'s verdict of a scenario whose device settings_wrong finds `wrong`."""
        with tempfile.TemporaryDirectory() as tmp:
            log = Path(tmp, "tool.log")
            log.write_text("--- a run\n", encoding="utf-8")
            scenario = fs.Scenario(24, sc, log)
            scenario.state, scenario.target, scenario.started = Path(tmp, "state"), "esphome", 0
            scenario.set_up_runs = 1
            scenario.memory = mock.Mock(note=mock.Mock(return_value={}))
            nothing = {name: mock.Mock(return_value=None) for name in (
                "note_ctrl_c", "note_landed", "landed", "untried", "handling_problem", "bricked", "unexpected")}
            with mock.patch.multiple(scenario, leftovers=mock.Mock(return_value=[]), serial_text=mock.Mock(return_value=""),
                                     name_problems=mock.Mock(return_value=[]), screen_problems=mock.Mock(return_value=[]),
                                     settings_wrong=mock.Mock(return_value=wrong), template_ok=mock.Mock(return_value=True),
                                     keep=lambda results, verdict, left: verdict, **nothing):
                return scenario.finish([(0, "Readout kept"), (0, "Converted" if converted else "Stopped")], special,
                                       ran=special is not None)

    def test_the_backups_setting_is_a_failure_by_its_own_name_whatever_became_of_the_fault(self):
        old = fs.fault_verdicts.OLD_SETTINGS
        self.assertEqual([self.finished(None), self.finished(old)], ["PASS", old])
        for never in ("NOT-FIRED", "NOT-REACHED"):
            self.assertEqual([self.finished(None, never), self.finished(old, never)], [never, old])
        self.assertEqual(self.finished(old, sc={**self.READ, "at": 40}), "PASS", "asked of its own scenarios alone")

    def test_they_start_from_sonoffs_firmware_fresh_on_the_stub_and_are_held_to_the_read(self):
        points = fs.fault_points
        for sc in self.FOUND:
            self.assertIsNone(fs.start_of(sc))
            self.assertEqual((fs.kind_of(sc), fs.point("C3", sc["at"])), ("stub", points.settings_point("C3", sc["at"])))
            self.assertEqual(fs.held_to([], "C3", sc["at"]), ([], points.settings_end("C3", sc["at"])))
        with mock.patch.object(fs, "MAC", MAC), mock.patch.object(fs, "drives_motor", return_value=True), \
                mock.patch.object(fs, "helper_moves", return_value=False):
            self.assertFalse([sc for sc in fs.scenarios() if sc["at"] in points.SETTINGS_POINTS])


if __name__ == "__main__":
    unittest.main()

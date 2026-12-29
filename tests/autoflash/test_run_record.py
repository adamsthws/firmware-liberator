"""run_record: a conversion's record of itself, kept on the device, as a
computer with no record of the run reads it."""
import dataclasses
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import inching, motor, output, run_record, sonoff_kept
from tools.autoflash.errors import Abort
from tools.autoflash.run_record import PLACES, SECTOR, SIZE, Record
from tools.autoflash.state import RunState

MAC = "12:34:56:ab:cd:ef"
RECORD = Record(kind="sonoff-s60", firmware="esphome", chip="esp32c3", flash_size=0x400000,
                mac_sha256=run_record.mac_sha256(MAC), run="0123456789ab", begun="2026-11-20",
                table_sha256="ab" * 32)
CLEAR = b"\xff" * SIZE


def area(*sectors: bytes) -> bytes:
    return b"".join(sectors).ljust(SIZE, b"\xff")


class FormatTests(unittest.TestCase):

    def test_a_record_reads_back_as_written(self):
        sector = run_record.encode(RECORD, 7)
        self.assertEqual(len(sector), SECTOR)
        self.assertEqual(run_record.decode(sector), (7, RECORD))
        self.assertEqual(sector[:8], b"AFRUNREC")

    def test_one_part_written_is_none(self):
        sector = bytearray(run_record.encode(RECORD, 1))
        sector[40] ^= 1
        self.assertIsNone(run_record.decode(bytes(sector)))
        # Cut off as it was written: the rest of the sector still erased.
        whole = run_record.encode(RECORD, 1)
        self.assertIsNone(run_record.decode(whole[:100] + b"\xff" * (SECTOR - 100)))
        self.assertIsNone(run_record.decode(b"\xff" * SECTOR))

    def test_another_magic_is_none_though_its_hash_is_good(self):
        sector = bytearray(run_record.encode(RECORD, 1))
        sector[:8] = b"AFINTERM"
        end = run_record.HEADER.size + int.from_bytes(sector[10:12], "little")
        sector[end:end + 32] = hashlib.sha256(bytes(sector[:end])).digest()
        self.assertIsNone(run_record.decode(bytes(sector)))

    def test_a_later_format_is_said_not_misread(self):
        sector = bytearray(run_record.encode(RECORD, 1))
        sector[8] = 2
        end = len(run_record.HEADER.pack(b"", 0, 0, 0)) + int.from_bytes(sector[10:12], "little")
        sector[end:end + 32] = hashlib.sha256(bytes(sector[:end])).digest()
        with self.assertRaises(run_record.LaterFormat):
            run_record.decode(bytes(sector))

    def test_options_are_only_those_kept(self):
        # Nothing private gets in by an option: only those named are kept.
        with self.assertRaises(ValueError):
            run_record.encode(dataclasses.replace(RECORD, options={"wifi": "Home-2G"}), 1)
        motor_setup = {"open": 20.0, "close": 21.0, "reversed": False, "switches": 1, "swapped": False}
        kept = dataclasses.replace(RECORD, options={"motor": motor_setup})
        self.assertEqual(run_record.decode(run_record.encode(kept, 1))[1].options["motor"], motor_setup)

    def test_the_mac_is_kept_only_as_its_hash_however_written(self):
        sector = run_record.encode(RECORD, 1)
        self.assertNotIn(b"ab:cd:ef", sector.lower())
        for written in ("12:34:56:AB:CD:EF", "12-34-56-ab-cd-ef", "123456abcdef"):
            self.assertEqual(run_record.mac_sha256(written), RECORD.mac_sha256)
        with self.assertRaises(ValueError):
            run_record.mac_sha256("12:34:56")


class PlacesTests(unittest.TestCase):
    """Two places, written in turn: a power cut part way through one leaves
    the one before."""

    def test_the_first_goes_in_the_first_place(self):
        self.assertEqual(run_record.next_write(CLEAR, RECORD), (0, run_record.encode(RECORD, 1)))
        self.assertIsNone(run_record.latest(CLEAR))

    def test_each_after_goes_where_the_latest_is_not(self):
        first = area(run_record.encode(RECORD, 1))
        offset, sector = run_record.next_write(first, dataclasses.replace(RECORD, backup_taken=True))
        self.assertEqual(offset, SECTOR)
        both = first[:SECTOR] + sector
        self.assertEqual(run_record.latest(both), (1, 2, dataclasses.replace(RECORD, backup_taken=True)))
        offset, _ = run_record.next_write(both, RECORD)
        self.assertEqual(offset, 0)

    def test_a_write_cut_off_leaves_the_one_before(self):
        first = area(run_record.encode(RECORD, 1))
        _, sector = run_record.next_write(first, dataclasses.replace(RECORD, sonoff_whole=False))
        cut = first[:SECTOR] + sector[:200] + b"\xff" * (SECTOR - 200)
        self.assertEqual(run_record.latest(cut), (0, 1, RECORD))
        self.assertEqual(PLACES * SECTOR, SIZE)

    def test_a_backup_taken_and_sonoffs_firmware_written_over_stay_so(self):
        # Carried on from another computer: what the record said is kept.
        taken = dataclasses.replace(RECORD, backup_taken=True, sonoff_whole=False)
        _, sector = run_record.next_write(area(run_record.encode(taken, 1)), RECORD)
        self.assertEqual(run_record.decode(sector)[1], taken)


    def test_another_runs_say_nothing_of_this_ones(self):
        # Seen by review: a fresh run over an earlier run's record took its
        # backup and Sonoff's firmware written over for its own.
        earlier = dataclasses.replace(RECORD, run="fedcba987654", backup_taken=True, sonoff_whole=False)
        _, sector = run_record.next_write(area(run_record.encode(earlier, 1)), RECORD)
        self.assertEqual(run_record.decode(sector)[1], RECORD)
        begun_later = dataclasses.replace(RECORD, begun="2026-11-21")
        self.assertEqual(begun_later.merged(earlier), begun_later)
        self.assertEqual(RECORD.merged(dataclasses.replace(earlier, run=RECORD.run)).backup_taken, True)

    READ = {"relays": {"pulse0State": True}, "motor": None}

    def test_what_another_run_read_of_sonoffs_settings_stays_until_this_one_has_them(self):
        # Seen by review: they were nowhere but in the record of the run that wrote over them.
        motors = {"open": 20.0}
        earlier = dataclasses.replace(RECORD, run="fedcba987654", options={
            run_record.SONOFFS: self.READ, "motor": motors, "esphome_build": "ab"})
        mine = {run_record.SONOFFS: {"relays": None, "motor": None}}
        for name, theirs, this, wanted in (
                ("not read yet", earlier, RECORD, {run_record.SONOFFS: self.READ, "motor": motors}),
                ("read", earlier, dataclasses.replace(RECORD, options=mine), mine),
                ("over", dataclasses.replace(earlier, status=run_record.COMPLETE), RECORD,
                 {run_record.SONOFFS: self.READ, "motor": motors}),
                ("a move's", dataclasses.replace(earlier, came_from="esphome"), dataclasses.replace(RECORD, came_from="esphome"),
                 {"motor": motors}),
                ("a move's, a conversion's before it", earlier, dataclasses.replace(RECORD, came_from="esphome"), {}),
                ("a move's, over before it", dataclasses.replace(earlier, status=run_record.COMPLETE),
                 dataclasses.replace(RECORD, came_from="esphome"), {}),
                ("of another device", dataclasses.replace(earlier, mac_sha256="00"), RECORD, {}),
                ("of another kind", dataclasses.replace(earlier, kind="sonoff-s61"), RECORD, {})):
            with self.subTest(name):
                _, sector = run_record.next_write(area(run_record.encode(theirs, 1)), this)
                self.assertEqual(run_record.decode(sector)[1], dataclasses.replace(this, options=wanted))

    def test_an_earlier_release_reads_one_with_them_as_it_reads_any(self):
        # An option it does not know, it leaves out; a field it does not know would have it take the record for none.
        sector = run_record.encode(dataclasses.replace(RECORD, options={run_record.SONOFFS: self.READ}), 3)
        _, version, length, _ = run_record.HEADER.unpack_from(sector)
        fields = json.loads(sector[run_record.HEADER.size:run_record.HEADER.size + length])
        self.assertEqual((version, set(fields)), (1, {
            "kind", "firmware", "chip", "flash_size", "mac_sha256", "run", "begun", "tool", "table_sha256", "options",
            "backup_taken", "sonoff_whole", "came_from", "status"}))

    def test_complete_written_over_one_under_way_and_under_way_again_over_that(self):
        # As the helper leaves, then where a run is sent back to the helper
        # (a Beken image its bootloader refused): each says what it is now.
        complete = dataclasses.replace(RECORD, status=run_record.COMPLETE, backup_taken=True)
        there = area(run_record.encode(RECORD, 1))
        at, sector = run_record.to_write(there, complete)
        self.assertEqual((at, run_record.decode(sector)[1].status), (SECTOR, run_record.COMPLETE))
        again = area(run_record.encode(RECORD, 1), sector)
        _, sector = run_record.to_write(again, RECORD)
        self.assertEqual(run_record.decode(sector)[1], dataclasses.replace(RECORD, backup_taken=True))

    def test_one_already_saying_it_all_is_not_written_again(self):
        there = area(run_record.encode(RECORD, 1))
        self.assertIsNone(run_record.to_write(there, RECORD))
        # Said already, merged: a backup taken by this run stays taken.
        taken = area(run_record.encode(dataclasses.replace(RECORD, backup_taken=True), 1))
        self.assertIsNone(run_record.to_write(taken, RECORD))
        self.assertEqual(run_record.to_write(there, dataclasses.replace(RECORD, backup_taken=True))[0], SECTOR)
        self.assertEqual(run_record.to_write(CLEAR, RECORD), (0, run_record.encode(RECORD, 1)))


class FoundOnTests(unittest.TestCase):
    """run_record.found_on: a device's record read, checked as its own, by
    each family's reads alike."""

    def setUp(self):
        for patch in (mock.patch.object(output, "tell"), mock.patch.object(output, "log_only")):
            patch.start()
            self.addCleanup(patch.stop)
        self.said = {"chip": "esp32c3", "flash_size": 0x400000, "mac": MAC, "table": RECORD.table_sha256}

    def found(self, read):
        return run_record.found_on(read, lambda record: self.said, (OSError,))

    def test_this_devices_is_found_and_anothers_is_said_and_left_out(self):
        self.assertEqual(self.found(lambda: area(run_record.encode(RECORD, 1))), RECORD)
        self.said["mac"] = "12:34:56:ab:cd:00"
        self.assertIsNone(self.found(lambda: area(run_record.encode(RECORD, 1))))
        self.assertIn("another device's MAC", output.tell.call_args.args[0])

    def test_none_there_or_unread_is_none_the_latter_logged(self):
        self.assertIsNone(self.found(lambda: CLEAR))
        output.tell.assert_not_called()

        def unread():
            raise OSError("gone")
        self.assertIsNone(self.found(unread))
        self.assertIn("could not be read: gone", output.log_only.call_args.args[0])

    def test_a_later_format_stops_the_run(self):
        with mock.patch.object(run_record, "FORMAT", 2):
            later = area(run_record.encode(RECORD, 1))
        with self.assertRaisesRegex(Abort, "format 2"):
            self.found(lambda: later)

    def test_a_complete_one_is_history_never_found_to_carry_on(self):
        # The helper wrote it complete as it left; a later run's helper, in
        # the slot it ran from, finds it there - this device's, all alike.
        complete = dataclasses.replace(RECORD, status=run_record.COMPLETE)
        self.assertIsNone(self.found(lambda: area(run_record.encode(complete, 1))))
        output.tell.assert_not_called()
        self.assertIn(run_record.OVER, output.log_only.call_args.args[0])
        # But one asked for the settings it has, which stay so.
        self.assertEqual(run_record.found_on(lambda: area(run_record.encode(complete, 1)), lambda record: self.said,
                                             (OSError,), over=True), complete)
        # Its facts are never asked: it is no run of this device's to check.
        self.assertIsNone(run_record.found_on(lambda: area(run_record.encode(complete, 1)),
                                              mock.Mock(side_effect=AssertionError("asked")), (OSError,)))
        # The latest is what counts: under way again after it, it is found.
        self.assertEqual(self.found(lambda: area(run_record.encode(complete, 1), run_record.encode(RECORD, 2))),
                         RECORD)


class CarryOnTests(unittest.TestCase):
    """run_record.to_carry_on: a record is carried on unless the person asked
    otherwise - seen by review: on another computer --new or another
    --firmware was refused for the record, and the run said to use --new."""

    def setUp(self):
        patch = mock.patch.object(output, "tell")
        patch.start()
        self.addCleanup(patch.stop)

    def ctx(self, firmware=None, new=False):
        return SimpleNamespace(firmware_given=firmware, args=SimpleNamespace(new=new))

    def test_carried_on_as_it_says(self):
        self.assertEqual(run_record.to_carry_on(self.ctx(), RECORD), RECORD)
        self.assertEqual(run_record.to_carry_on(self.ctx("esphome"), RECORD), RECORD)
        self.assertIsNone(run_record.to_carry_on(self.ctx(), None))
        output.tell.assert_not_called()

    def test_a_complete_one_is_never_carried_on(self):
        complete = dataclasses.replace(RECORD, status=run_record.COMPLETE)
        for ctx in (self.ctx(), self.ctx("esphome"), self.ctx(new=True)):
            self.assertIsNone(run_record.to_carry_on(ctx, complete))
        output.tell.assert_not_called()

    def test_another_firmware_or_a_fresh_run_leaves_it_out_and_says_so(self):
        self.assertIsNone(run_record.to_carry_on(self.ctx("sonoff"), RECORD))
        self.assertIn(f"{run_record.LEFT_OUT}: --firmware sonoff was given", output.tell.call_args.args[0])
        self.assertIsNone(run_record.to_carry_on(self.ctx(new=True), RECORD))
        self.assertIn(f"{run_record.LEFT_OUT}: --new was given", output.tell.call_args.args[0])

    def test_one_left_out_still_says_that_the_device_drives_a_motor(self):
        # Seen by review: S1 done, nothing else on the device knows of the motor.
        inputs = {}
        ctx = self.ctx(new=True)
        ctx.state = SimpleNamespace(set_input=inputs.__setitem__)
        self.assertIsNone(run_record.to_carry_on(ctx, dataclasses.replace(RECORD, options={"motor": {"open": 20.0}})))
        self.assertEqual(inputs, {"motor_setup": {"open": 20.0}, "motor_running": motor.FROM_RECORD})


class MismatchTests(unittest.TestCase):
    """A record is carried on only on the device it was written for."""

    def check(self, **changed):
        said = {"chip": "esp32c3", "flash_size": 0x400000, "mac": MAC, "table": RECORD.table_sha256, **changed}
        return run_record.mismatch(RECORD, **said)

    def test_this_devices_is_carried_on(self):
        self.assertIsNone(self.check())
        self.assertIsNone(self.check(flash_size=None, table=None))   # where the device does not say

    def test_anothers_is_not(self):
        self.assertIn("another device's MAC", self.check(mac="12:34:56:ab:cd:00"))
        self.assertIn("another device's MAC", self.check(mac=None))
        self.assertIn("another device's MAC", self.check(mac="not a mac"))
        self.assertIn("esp32", self.check(chip="esp32"))
        self.assertEqual(self.check(flash_size=0x800000),
                         "it was written for 4 MB of flash, and this device has 8 MB")
        self.assertIn("partition table", self.check(table="cd" * 32))

    def test_a_table_the_run_writes_since_is_its_own(self):
        self.assertIsNone(self.check(table="cd" * 32, also=("cd" * 32,)))

    def test_one_esphome_has_run_since_is_not(self):
        self.assertEqual(self.check(esphome_since=True), "ESPHome has run on the device since")

    def test_a_kind_this_release_does_not_know_is_not(self):
        record = dataclasses.replace(RECORD, kind="sonoff-s99")
        self.assertIn("sonoff-s99", run_record.mismatch(record, chip="esp32c3", flash_size=None, mac=MAC))
        record = dataclasses.replace(RECORD, chip="bk7238")   # its kind is on another chip
        self.assertIn("bk7238", run_record.mismatch(record, chip="bk7238", flash_size=None, mac=MAC))


class RunTests(unittest.TestCase):
    """What a run records of itself, and what one carried on takes from it."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: __import__("shutil").rmtree(self.tmp))
        for patch in (mock.patch.object(output, "say"), mock.patch.object(output, "private"),
                      mock.patch.object(output, "tell"), mock.patch.object(output, "log_only"),
                      mock.patch.object(motor, "drives", return_value=False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.state = RunState.open(self.tmp)
        self.ctx = SimpleNamespace(state=self.state, esphome_firmware=None)

    def test_a_run_records_its_kind_firmware_and_facts(self):
        self.state.set_input("device_kind", "sonoff-s60")
        self.state.set_input("device_mac", MAC)
        self.state.set_input("firmware", "tasmota")
        record = run_record.of_run(self.ctx, chip="esp32c3", flash_size=0x400000, table_sha256="ab" * 32,
                                   backup_taken=True)
        self.assertEqual((record.kind, record.firmware, record.run, record.begun, record.options),
                         ("sonoff-s60", "tasmota", self.state.data["run_id"], self.state.data["created_utc"][:10], {}))
        self.assertTrue(record.backup_taken and record.sonoff_whole)
        self.assertEqual(record.mac_sha256, RECORD.mac_sha256)
        self.assertFalse(run_record.of_run(self.ctx, chip="esp32c3", flash_size=0x400000).backup_taken)
        # Under way, or complete as the helper leaves, all else alike.
        self.assertEqual(record.status, run_record.RUNNING)
        leaving = run_record.of_run(self.ctx, chip="esp32c3", flash_size=0x400000, table_sha256="ab" * 32,
                                    backup_taken=True, complete=True)
        self.assertEqual(leaving, dataclasses.replace(record, status=run_record.COMPLETE))

    def test_options_it_cannot_choose_again_are_kept(self):
        self.state.set_input("device_kind", "sonoff-dualr3")
        self.state.set_input("device_mac", MAC)
        build = self.tmp / "own.bin"
        build.write_bytes(b"an ESPHome of its own")
        self.ctx.esphome_firmware = build
        with mock.patch.object(motor, "drives", return_value=True), \
                mock.patch.object(motor, "motor_setup", return_value=motor.Setup(20.0, 21.0, False, 1, False)):
            record = run_record.of_run(self.ctx, chip="esp32", flash_size=0x800000)
            motor.motor_setup.assert_called_once_with(self.ctx)
        self.assertEqual(record.options, {"motor": {"open": 20.0, "close": 21.0, "reversed": False, "switches": 1,
                                                    "swapped": False},
                                          "esphome_build": hashlib.sha256(b"an ESPHome of its own").hexdigest()})

    def test_the_inching_a_move_left_goes_with_the_run_to_another_computer(self):
        # Gone from the device with the firmware that had it: none, as a time.
        self.state.set_input("device_kind", "sonoff-dualr3")
        self.state.set_input("device_mac", MAC)
        self.state.set_input("source", "esphome")
        self.assertNotIn("inching", run_record.of_run(self.ctx, chip="esp32", flash_size=0x800000).options)
        for number, had in enumerate(({}, {"1": [30500, False], "2": [3000, True]})):
            self.state.set_input(inching.NOTED, had)
            record = run_record.of_run(self.ctx, chip="esp32", flash_size=0x800000)
            kept = run_record.decode(run_record.encode(record, 1))[1]
            self.assertEqual(kept, record)   # as read back: not written again for nothing
            other = SimpleNamespace(state=RunState.open(self.tmp / f"other-{number}"), esphome_firmware=None)
            run_record.take(other, kept, "installer")
            self.assertEqual((inching.came_from(other), inching.noted(other)), ("esphome", inching.noted(self.ctx)))

    def test_sonoffs_settings_as_it_read_them_go_with_the_run_to_another_computer(self):
        self.state.set_input("device_kind", "sonoff-dualr3")
        self.state.set_input("device_mac", MAC)
        kept = sonoff_kept.Kept({"pulse0State": True, "pulse0Time": 3000}, {"deviceMode": 1})
        self.assertNotIn(run_record.SONOFFS, run_record.of_run(self.ctx, chip="esp32", flash_size=0x400000).options)
        self.state.set_input(sonoff_kept.KEPT, {"from": sonoff_kept.EARLIER, "why": sonoff_kept.GONE})   # not read
        self.assertNotIn(run_record.SONOFFS, run_record.of_run(self.ctx, chip="esp32", flash_size=0x400000).options)
        self.state.set_input(sonoff_kept.KEPT, {"from": sonoff_kept.DEVICE, "found": sonoff_kept.to_json(kept)})
        record = run_record.decode(run_record.encode(run_record.of_run(self.ctx, chip="esp32", flash_size=0x400000), 1))[1]
        self.assertEqual(sonoff_kept.from_json(record.options[run_record.SONOFFS]), kept)
        self.state.set_input("firmware", "sonoff")   # a way back carries none
        self.assertNotIn(run_record.SONOFFS, run_record.of_run(self.ctx, chip="esp32", flash_size=0x400000).options)

    def test_its_own_record_is_the_one_it_carries_on_or_its_own(self):
        self.assertFalse(run_record.its_own(self.ctx, RECORD))
        mine = dataclasses.replace(RECORD, run=self.state.data["run_id"], begun=self.state.data["created_utc"][:10])
        self.assertTrue(run_record.its_own(self.ctx, mine))
        self.assertFalse(run_record.its_own(self.ctx, dataclasses.replace(mine, begun="2026-01-01")))
        run_record.take(self.ctx, RECORD, "installer")
        self.assertTrue(run_record.its_own(self.ctx, RECORD))
        self.assertFalse(run_record.its_own(self.ctx, mine))

    def test_a_moves_record_says_whether_the_firmware_it_left_told_it_of_a_motor(self):
        # Seen by review: a move's was taken for told whatever its run was. One begun on Tasmota's safeboot, which
        # cannot say, gave a motor's device two relays where another computer carried it on, and said nothing.
        self.state.set_input("device_kind", "sonoff-dualr3")
        self.state.set_input("device_mac", MAC)
        for number, (source, told) in enumerate((("esphome", True), ("esphome", False), ("safeboot", None), ("sonoff", None))):
            self.state.set_input("source", source)
            self.state.set_input(motor.TOLD, told)
            record = run_record.of_run(self.ctx, chip="esp32", flash_size=0x400000)
            kept = run_record.decode(run_record.encode(record, 1))[1]
            other = SimpleNamespace(state=RunState.open(self.tmp / f"told-{number}"), esphome_firmware=None)
            run_record.take(other, kept, "installer")
            with self.subTest(source=source, told=told):
                self.assertEqual(kept.options, {run_record.MOTOR_TOLD: True} if told else {})
                self.assertIs(motor.told(other), bool(told))
                # What the first computer says of it at the end, and reports, this one does.
                with mock.patch.object(sonoff_kept, "earlier", return_value=None):
                    self.assertEqual(motor.doubt(other), motor.doubt(self.ctx))
                    self.assertEqual(motor.doubt(other) is None, bool(told))

    def test_a_run_carried_on_keeps_the_record_it_began_with(self):
        # Written again on the computer that carries it on: still that run's.
        self.state.set_input("device_kind", "sonoff-s60")
        self.state.set_input("device_mac", MAC)
        run_record.take(self.ctx, RECORD, "installer")
        record = run_record.of_run(self.ctx, chip="esp32c3", flash_size=0x400000)
        self.assertEqual((record.run, record.begun, record.firmware), (RECORD.run, RECORD.begun, "esphome"))
        # A backup taken there, and Sonoff's firmware written over, stay said.
        run_record.take(self.ctx, dataclasses.replace(RECORD, backup_taken=True, sonoff_whole=False), "installer")
        record = run_record.of_run(self.ctx, chip="esp32c3", flash_size=0x400000)
        self.assertEqual((record.backup_taken, record.sonoff_whole), (True, False))

    def test_a_move_says_what_it_came_from_and_a_run_carried_on_keeps_it(self):
        self.state.set_input("device_kind", "sonoff-s60")
        self.state.set_input("device_mac", MAC)
        self.assertEqual(run_record.of_run(self.ctx, chip="esp32c3", flash_size=0x400000).came_from, "sonoff")
        for source, came in (("esphome", "esphome"), ("safeboot", "tasmota"), ("installer", "sonoff")):
            self.state.set_input("source", source)
            self.assertEqual(run_record.of_run(self.ctx, chip="esp32c3", flash_size=0x400000).came_from, came)
        run_record.take(self.ctx, dataclasses.replace(RECORD, firmware="tasmota", came_from="esphome", sonoff_whole=False),
                        "installer")
        self.assertEqual(run_record.of_run(self.ctx, chip="esp32c3", flash_size=0x400000).came_from, "esphome")
        told = [call.args[0] for call in output.tell.call_args_list]
        self.assertIn(f"    {run_record.MOVED_THERE.format(firmware='ESPHome')}", told)
        self.assertNotIn(f"    {run_record.NOT_TAKEN}", told)

    def test_taken_it_sets_the_run_going_where_the_record_says(self):
        record = dataclasses.replace(RECORD, backup_taken=True, sonoff_whole=False,
                                     options={"motor": {"open": 20.0}})
        run_record.take(self.ctx, record, "installer")
        inputs = self.state.data["inputs"]
        self.assertEqual((inputs["device_kind"], inputs["firmware"], inputs["source"]),
                         ("sonoff-s60", "esphome", "installer"))
        self.assertEqual((inputs["motor_setup"], inputs["motor_running"]), ({"open": 20.0}, motor.FROM_RECORD))
        self.assertEqual(run_record.carried(self.ctx), {"run": RECORD.run, "begun": RECORD.begun, "tool": RECORD.tool,
                                                        "backup_taken": True, "sonoff_whole": False,
                                                        "came_from": "sonoff"})
        told = [call.args[0] for call in output.tell.call_args_list]
        self.assertEqual(told, ["    Carrying on its conversion to ESPHome, begun on another computer.",
                                f"    {run_record.TAKEN_THERE}", f"    {run_record.FROM_HERE}"])
        self.assertTrue(all(len(line) <= 78 for line in told))
        logged = [call.args[0] for call in output.log_only.call_args_list]
        self.assertIn(f"    {run_record.PART_HERE}", logged)
        self.assertIn("ESPHome, begun 2026-11-20 on another computer", logged[0])

    def test_an_update_through_the_helper_says_so_and_is_carried_on_as_one(self):
        # Seen in review: an update's record said it came from Sonoff's
        # firmware, and carried on elsewhere it went the installer's way,
        # Tasmota written again from the template over its own settings.
        from tools.autoflash import routes
        from tools.autoflash.routes import espressif, update
        self.state.set_input("device_kind", "sonoff-s60")
        self.state.set_input("device_mac", MAC)
        for firmware in ("tasmota", "esphome"):
            with self.subTest(firmware=firmware):
                self.state.set_input("source", "outdated")
                self.state.set_input("firmware", firmware)
                self.assertEqual(run_record.of_run(self.ctx, chip="esp32c3", flash_size=0x400000).came_from, firmware)
                state = RunState.open(self.tmp / firmware)
                ctx = SimpleNamespace(state=state, esphome_firmware=None)
                run_record.take(ctx, dataclasses.replace(RECORD, firmware=firmware, came_from=firmware,
                                                         sonoff_whole=False), "installer")
                route = [step for step, _, _ in routes.steps_of(state)]
                through = [step for step, _, _ in espressif.UPDATE_THROUGH_HELPER[firmware]]
                self.assertEqual(route[-len(through):], through)
                self.assertNotIn("C3", route)
                self.assertEqual(state.input("update_to"), espressif.published_version(
                    __import__("tools.autoflash.kinds", fromlist=["kinds"]).SONOFF_S60, firmware))
                self.assertTrue(state.input(update.BOOTLOADER))
        self.assertIn("    Carrying on its update of ESPHome, begun on another computer.",
                      [call.args[0] for call in output.tell.call_args_list])

    def test_what_it_says_follows_the_record(self):
        run_record.take(self.ctx, RECORD, "installer")
        told = [call.args[0] for call in output.tell.call_args_list]
        self.assertIn(f"    {run_record.NOT_TAKEN}", told)
        self.assertNotIn(f"    {run_record.FROM_HERE}", told)
        self.assertIn(f"    {run_record.WHOLE_HERE}", [call.args[0] for call in output.log_only.call_args_list])
        self.assertNotIn("motor_setup", self.state.data["inputs"])

    def test_a_build_of_its_own_must_be_given_again(self):
        own = dataclasses.replace(RECORD, options={"esphome_build": hashlib.sha256(b"mine").hexdigest()})
        with self.assertRaisesRegex(Abort, "same file"):
            run_record.take(self.ctx, own, "installer")
        other = self.tmp / "other.bin"
        other.write_bytes(b"not mine")
        self.ctx.esphome_firmware = other
        with self.assertRaisesRegex(Abort, "same file"):
            run_record.take(self.ctx, own, "installer")
        other.write_bytes(b"mine")
        run_record.take(self.ctx, own, "installer")
        self.assertEqual(self.state.input("firmware"), "esphome")


class CameFromTests(unittest.TestCase):
    """What the device ran before the firmware part way, as the run knows it."""

    def state(self, **inputs):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        from tools.autoflash.state import RunState
        state = RunState.open(Path(folder.name))
        for key, value in inputs.items():
            state.set_input(key, value)
        return state

    def test_the_record_then_the_device_then_where_the_run_began(self):
        cases = (({run_record.CARRIED: {"came_from": "esphome"}, "source": "tasmota"}, "esphome"),
                 ({run_record.CAME_FROM: "tasmota", "source": "installer"}, "tasmota"),
                 ({"source": "untemplated"}, "tasmota"), ({"source": "openbeken"}, "openbeken"), ({"source": "sonoff"}, "sonoff"),
                 ({"source": "installer"}, None))
        for inputs, came in cases:
            with self.subTest(inputs=inputs):
                self.assertEqual(run_record.came_from_of(self.state(**inputs)), came)

if __name__ == "__main__":
    unittest.main()

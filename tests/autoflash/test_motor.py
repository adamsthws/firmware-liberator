"""A Dual R3 that drives a motor, kept so through a conversion: its mode
found in its Sonoff backup or the firmware it runs, and Tasmota set up so that
its two outputs are never on together."""

import contextlib
import dataclasses
import json
import unittest
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.test_tasmota_rules import RELEASED, THEIRS, FakeRuleSets
from tools.autoflash import errors, failures, helper_protocol, kinds, motor, run_record, sonoff_kept, tasmota_rules
from tools.autoflash.errors import Abort
from tools.espressif import flashmap, inspect_stock_nvs
from tools.espressif.emulator import board


class FakeTasmota(FakeRuleSets):
    """Tasmota's answers to the commands motor.py gives and asks, as 16.0.0
    gives them (xdrv_27_esp32_shutter.ino, support_command.ino)."""

    def __init__(self, takes=True):
        super().__init__(takes)
        self.settings = {"SetOption80": "OFF", "Interlock": "OFF", "Groups": "", "ShutterRelay1": 0,
                         "ShutterMode": 0, "PowerOnState": 3, "SetOption0": "ON"}
        # What its shutter and relays do: which way it moves, and which are on.
        self.direction, self.power = 0, {"POWER1": "OFF", "POWER2": "OFF"}
        self.travel = {"ShutterOpenDuration1": 10.0, "ShutterCloseDuration1": 10.0}
        self.template = json.loads(kinds.find("sonoff-dualr3").tasmota_template())
        # Its switches as a template starts them, toggling their relays; no rules (FakeRuleSets).
        self.switchmodes = {"SwitchMode1": 0, "SwitchMode2": 0}

    def answer(self, name, value):
        if name == "Status":
            return {"StatusSNS": {"Shutter1": {"Position": 40, "Direction": self.direction, "Target": 100}}
                    if self.settings["SetOption80"] == "ON" else {}}
        if name == "Power0":
            return dict(self.power)
        if name in ("Power1", "Power2"):
            self.power[name.upper()] = "ON" if value == "1" else "OFF"
            return {name.upper(): self.power[name.upper()]}
        if name == "ShutterStop1":
            if self.direction and self.takes:
                self.direction, self.power = 0, {"POWER1": "OFF", "POWER2": "OFF"}
            return {"ShutterStop": "Done"}
        if name in self.switchmodes:
            if value and self.takes:
                self.switchmodes[name] = int(value)
            return {name: self.switchmodes[name]}
        if name == "Template":
            if value and self.takes:
                self.template = json.loads(value)
            return self.template
        if name in self.travel:
            if self.settings["SetOption80"] != "ON" or not self.settings["ShutterRelay1"]:
                return {"Command": "Unknown"}
            if value and self.takes:
                self.travel[name] = float(value)
            return {name: self.travel[name]}
        if value and self.takes:
            if name == "Interlock" and "," in value:
                self.settings["Groups"] = value
            elif name == "Interlock":
                self.settings["Interlock"] = "ON" if value == "1" else "OFF"
            elif name in ("SetOption80", "SetOption0"):
                self.settings[name] = "ON" if value == "1" else "OFF"
            elif name == "ShutterRelay1" and self.settings["SetOption80"] != "ON":
                pass
            else:
                self.settings[name] = int(value)
        if name == "Interlock" and self.settings["SetOption80"] == "ON" and not self.settings["ShutterMode"]:
            # Interlock starts the shutters again, which take their mode for good.
            self.settings["ShutterMode"] = 1 if self.settings["Interlock"] == "ON" else 2
        if name == "Interlock":
            return {"Interlock": self.settings["Interlock"], "Groups": self.settings["Groups"]}
        if name == "ShutterRelay1" and self.settings["SetOption80"] != "ON":
            return {"Command": "Unknown"}
        return {name: self.settings[name]}


def switch_commands(mode, device=None):
    """The commands that set `device`'s wall switches to `mode`: by default,
    one whose rule sets are all free."""
    return motor.tasmota_switch_commands(mode, tasmota_rules.read(device or FakeTasmota()))


# The push-buttons' rule as a later release could write it, and the one
# written today, which it would then make an earlier release's.
EARLIER = tasmota_rules.written(motor.RULE_FEATURE, motor.PUSH_BUTTONS)
LATER = EARLIER + " ON System#Boot DO ShutterStop1 ENDON"


@contextlib.contextmanager
def rule_changed():
    """motor.py as a release that changed the push-buttons' rule to LATER."""
    texts = tasmota_rules.RULE_TEXTS[motor.RULE_FEATURE]
    with mock.patch.dict(texts, {motor.PUSH_BUTTONS: (*texts[motor.PUSH_BUTTONS], LATER)}), \
            mock.patch.dict(motor.TASMOTA_SWITCHES, {motor.PUSH_BUTTONS: (4, LATER)}):
        yield


class RuleTextTests(unittest.TestCase):
    """The motor's rules in tasmota_rules' registry (whose own tests prove
    every released text is still known)."""

    def test_each_mode_with_a_rule_writes_its_last_registered_text(self):
        registered = tasmota_rules.RULE_TEXTS[motor.RULE_FEATURE]
        for mode, (_, rule) in motor.TASMOTA_SWITCHES.items():
            self.assertEqual(registered[mode][-1], rule)
            self.assertFalse(tasmota_rules.stale({"Rules": rule}, motor.RULE_FEATURE))
        self.assertEqual(registered.keys(), motor.TASMOTA_SWITCHES.keys())

    def test_every_command_of_a_rule_waits_its_turn_and_the_button_has_one(self):
        # Seen in the emulator: a press while the shutter waits to turn round,
        # run at once, was undone by the command before it.
        for mode, (_, rule) in motor.TASMOTA_SWITCHES.items():
            with self.subTest(mode):
                self.assertTrue(rule.endswith(motor.RESTARTS))
                clauses = rule.removesuffix(motor.RESTARTS).removesuffix(" ENDON").split(" ENDON ")
                self.assertTrue(all(" DO Backlog " in clause for clause in clauses), clauses)
                self.assertEqual({clause.split("#")[0] for clause in clauses}, {"ON Switch1", "ON Switch2", "ON Button1"})

    def test_every_rule_stops_the_motor_as_tasmota_restarts(self):
        # At once, before its settings are saved: Backlog would run nothing more.
        self.assertIn("ON System#Save DO ShutterStop1 ENDON", motor.RESTARTS)
        # The pins driven low as it starts are the relays', whichever is relay 1.
        self.assertEqual(motor.OUTPUT_PINS, tuple(sorted(board.relay_pins(kinds.find("sonoff-dualr3")).values())))
        self.assertIn(f"for p:[{','.join(map(str, motor.OUTPUT_PINS))}]", motor.RESTARTS)
        for _, rule in motor.TASMOTA_SWITCHES.values():
            self.assertLess(len(rule), 512)   # the most a rule set holds, uncompressed

    def test_an_earlier_releases_text_is_the_motors_and_stale(self):
        with rule_changed():
            self.assertEqual(tasmota_rules.own(motor.RULE_FEATURE, {"Rules": EARLIER}), motor.PUSH_BUTTONS)
            self.assertTrue(tasmota_rules.stale({"Rules": EARLIER}, motor.RULE_FEATURE))
            self.assertFalse(tasmota_rules.stale({"Rules": LATER}, motor.RULE_FEATURE))
            self.assertFalse(tasmota_rules.stale({"Rules": THEIRS}, motor.RULE_FEATURE))
            self.assertIn(f"Rule1 {LATER}", switch_commands(motor.PUSH_BUTTONS))


def ctx(kind="sonoff-dualr3", running=None, device=None, setup=None):
    inputs = {"device_kind": kind, "device_mac": "12:34:56:ab:cd:ef", "device_ip": "192.0.2.50",
              "motor_running": running, "motor_setup": setup}
    state = SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__)
    return SimpleNamespace(state=state, device=device or FakeTasmota())


class SonoffSettingsTests(unittest.TestCase):
    """deviceMode in Sonoff's user settings, as its backup holds them."""

    def settings(self, content, namespace="user_usual"):
        value = inspect_stock_nvs.Value(namespace=3, key="content", kind=0x21, chunks={0: content})
        flash = bytes(range(256)) * 0x200
        with mock.patch.object(flashmap, "nvs", return_value=SimpleNamespace(offset=0x9000, size=0x14000)), \
                mock.patch.object(inspect_stock_nvs, "parse",
                                  return_value=({3: namespace}, {(3, "content"): value})) as parse:
            found = motor.sonoff_settings(flash)
        # Its NVS partition, wherever the device's table puts it: the Dual R3's is the TH Elite's.
        self.assertEqual(parse.call_args.args[0], flash[0x9000:0x1D000])
        return found

    def test_the_user_settings_are_read(self):
        self.assertEqual(self.settings(b'{"init":"true","deviceMode":2}\x00\xff'), {"init": "true", "deviceMode": 2})

    def test_anything_but_an_object_there_is_none(self):
        # Not one with nothing set, which its firmware would run as a motor.
        self.assertIsNone(self.settings(b"[1, 2]\x00"))

    def test_none_without_user_settings(self):
        self.assertIsNone(self.settings(b'{"deviceMode":2}\x00', namespace="user_unusual"))

    def test_relay_mode_alone_is_relays(self):
        self.assertIs(motor.sonoff_motor({"deviceMode": 1}), False)
        self.assertIs(motor.sonoff_motor({"deviceMode": "1"}), False)

    def test_every_other_mode_is_a_motor_as_sonoffs_firmware_runs_it(self):
        # It writes 2 over none, or one outside 1 to 3; 3 is not known.
        for settings in ({"deviceMode": 2}, {"deviceMode": 3}, {"deviceMode": 7}, {}):
            with self.subTest(settings):
                self.assertIs(motor.sonoff_motor(settings), True)

    def test_no_settings_say_nothing(self):
        self.assertIsNone(motor.sonoff_motor(None))


class DrivesTests(unittest.TestCase):
    def test_a_backup_in_motor_mode_drives_a_motor(self):
        with mock.patch.object(motor, "sonoff_now", return_value={"deviceMode": 2}):
            self.assertTrue(motor.drives(ctx()))

    def test_a_backup_in_relay_mode_does_not(self):
        with mock.patch.object(motor, "sonoff_now", return_value={"deviceMode": 1}):
            self.assertFalse(motor.drives(ctx()))

    def test_the_firmware_it_ran_set_up_for_a_motor_does_whatever_the_backup(self):
        for backup in (None, {"deviceMode": 1}):
            with self.subTest(backup), mock.patch.object(motor, "sonoff_now", return_value=backup):
                self.assertTrue(motor.drives(ctx(running="tasmota")))

    def test_no_backup_and_relays_is_relays(self):
        with mock.patch.object(motor, "sonoff_now", return_value=None):
            self.assertFalse(motor.drives(ctx()))

    def test_a_kind_with_no_motor_mode_never_does(self):
        with mock.patch.object(motor, "sonoff_now", return_value={"deviceMode": 2}):
            self.assertFalse(motor.drives(ctx(kind="sonoff-s60", running="tasmota")))


class SonoffNowTests(unittest.TestCase):
    """Which of Sonoff's settings a motor goes by: as this run found them on the
    device, as this computer's last conversion of it did, or its backup's."""
    RELAYS, DRIVES = {"deviceMode": 1}, {"deviceMode": 2, "motorCalibrate": True, "calibrate_time": 12000, "motorSwMode": 3}

    def run_of(self, now=None, last=None, backup=None, running=None, setup=None):
        context = ctx(running=running, setup=setup)
        if now is not None:
            context.state.set_input(sonoff_kept.KEPT, {"from": sonoff_kept.DEVICE, "boot": "b",
                                                       "found": {"relays": None, "motor": now}})
        for patch in (mock.patch.object(motor.records, "read_device", return_value={sonoff_kept.REMEMBERED: last} if last else {}),
                      mock.patch.object(sonoff_kept, "in_backup", return_value=sonoff_kept.Kept(None, backup))):
            patch.start()
            self.addCleanup(patch.stop)
        return context

    def test_what_the_device_has_now_decides_whatever_was_known(self):
        for now, others, drives in ((self.DRIVES, self.RELAYS, True), (self.RELAYS, self.DRIVES, False)):
            for known in ({}, {"backup": others}, {"last": others}, {"last": others, "backup": others},
                          {"running": motor.FROM_RECORD, "setup": {"open": 5.0}}):
                with self.subTest(now=now, known=known):
                    self.assertIs(motor.drives(self.run_of(now, **known)), drives)

    def test_a_later_move_goes_by_the_last_conversion_and_not_an_older_backup(self):
        self.assertFalse(motor.drives(self.run_of(last=self.RELAYS, backup=self.DRIVES)))
        self.assertTrue(motor.drives(self.run_of(last=self.DRIVES, backup=self.RELAYS)))
        self.assertTrue(motor.drives(self.run_of(last=self.RELAYS, running="tasmota")))   # set up by hand since

    def test_a_device_an_earlier_release_converted_is_judged_by_its_backup(self):
        self.assertTrue(motor.drives(self.run_of(backup=self.DRIVES)))
        self.assertFalse(motor.drives(self.run_of(backup=self.RELAYS)))
        self.assertFalse(motor.drives(self.run_of()))

    def left_to_say(self, context):
        with mock.patch.object(motor.output, "log_only"):
            motor.note_doubt(context)
        return motor.left_to_say(context)

    def test_settings_on_the_device_not_understood_are_a_motors_where_anything_older_says_so_and_it_is_said(self):
        # Seen by review: an older backup was gone by with nothing said, in relay mode too. Which of two older ones is
        # so now is not known either, so one that says motor is enough: two free relays can burn a motor out.
        for source in (sonoff_kept.DEVICE, sonoff_kept.BACKUP, sonoff_kept.RECORD):
            for known, by in (({"backup": self.DRIVES}, "its Sonoff backup"), ({"last": self.DRIVES}, motor.LAST_HERE),
                              ({"last": self.RELAYS, "backup": self.DRIVES}, "its Sonoff backup"),
                              ({"last": self.DRIVES, "backup": self.RELAYS}, motor.LAST_HERE),
                              ({"running": motor.FROM_RECORD, "backup": self.RELAYS}, motor.ITS_RECORD)):
                context = self.run_of(**known)
                context.state.set_input(sonoff_kept.KEPT, {"from": source, "found": {"relays": None, "motor": None}})
                with self.subTest(source=source, known=known):
                    self.assertTrue(motor.drives(context))
                    self.assertEqual(self.left_to_say(context), [sonoff_kept.ONLY_KNOWN.format(
                        what="motor mode", by=by, why=motor.NOT_UNDERSTOOD)])

    def test_with_none_that_says_motor_it_is_two_relays_and_that_its_mode_could_not_be_read_is_said(self):
        for known, by in (({}, ""), ({"backup": self.RELAYS}, "its Sonoff backup"), ({"last": self.RELAYS}, motor.LAST_HERE)):
            for firmware, way in motor.WAYS.items():
                context = self.run_of(**known)
                context.state.set_input("firmware", firmware)
                context.state.set_input(sonoff_kept.KEPT, {"from": sonoff_kept.DEVICE, "found": {"relays": None, "motor": None}})
                with self.subTest(known=known, firmware=firmware):
                    self.assertFalse(motor.drives(context))
                    self.assertEqual(self.left_to_say(context), [motor.NOT_TOLD.format(
                        why=motor.NOT_UNDERSTOOD, known=motor.ELSE_RELAYS.format(by=by) if by else "", way=way)])

    def test_of_the_persons_own_build_only_that_the_mode_could_not_be_read_is_said(self):
        # Never that it is two relays: the tool does not know what their build does.
        for known, by in (({}, ""), ({"backup": self.RELAYS}, "its Sonoff backup")):
            context = self.run_of(**known)
            context.state.set_input("firmware", "esphome")
            context.esphome_firmware = "mine.bin"
            with self.subTest(known):
                (said,) = self.left_to_say(context)
                self.assertEqual(said, motor.NOT_TOLD_OWN.format(why=sonoff_kept.GONE,
                                                                 known=motor.ELSE_RELAYS.format(by=by) if by else ""))
                self.assertNotIn("set up as", said)
                self.assertEqual(context.state.input(motor.DOUBT)[1], sonoff_kept.EARLIER if by else sonoff_kept.NONE)

    def test_a_move_whose_record_cannot_be_read_stops_saying_so_and_nothing_of_sonoffs_settings(self):
        context = self.run_of()
        for key, value in {"source": "installer", run_record.CAME_FROM: "esphome"}.items():
            context.state.set_input(key, value)
        gone = mock.Mock(side_effect=helper_protocol.HelperError("gone"))
        with mock.patch.object(sonoff_kept.time, "sleep"), mock.patch.object(sonoff_kept.output, "say") as say, \
                self.assertRaises(errors.CutOff) as stopped:
            sonoff_kept.hold(context, object, lambda _: self.fail("whole?"), gone, saved=False)
        self.assertEqual(str(stopped.exception), sonoff_kept.MOTOR_NOT_READ.format(why="gone") + sonoff_kept.NO_MORE_WRITTEN)
        self.assertEqual({call.args[0] for call in say.call_args_list}, {sonoff_kept.MOTOR_TRYING_AGAIN.format(why="gone")})
        self.assertEqual(failures.class_of(stopped.exception), "device-lost")

    def test_nothing_is_said_where_the_device_told_it(self):
        for context in (self.run_of(self.DRIVES), self.run_of(self.RELAYS, backup=self.DRIVES),
                        self.run_of(running="tasmota", backup=self.RELAYS)):
            self.assertEqual(self.left_to_say(context), [])
        for found, told in ((False, True), (True, True), (None, False)):   # None: it did not answer
            context = self.run_of()
            with mock.patch.object(motor, "running_motor", return_value=found), \
                    mock.patch.object(motor, "running_setup", return_value=motor.Setup()), \
                    mock.patch.object(motor.output, "log_only"):
                motor.note_running(context, "esphome")
            with self.subTest(found):
                self.assertIs(motor.told(context), told)
                self.assertEqual(bool(self.left_to_say(context)), not told)
        for context in (ctx(kind="sonoff-s60"), self.run_of()):
            context.state.set_input("firmware", "sonoff" if context.state.input("device_kind") != "sonoff-s60" else "tasmota")
            self.assertEqual(self.left_to_say(context), [])

    def test_a_device_found_on_tasmotas_safeboot_told_nothing(self):
        # As a run stopped after S1 leaves it, met on another computer: neither its settings nor a record to ask.
        context = self.run_of()
        context.state.set_input("source", "safeboot")
        with mock.patch.object(motor, "running_motor", side_effect=AssertionError("asked")):
            motor.note_running(context, "safeboot")
        self.assertEqual(self.left_to_say(context), [motor.NOT_TOLD.format(why=sonoff_kept.GONE, known="", way=motor.WAYS["tasmota"])])

    def test_said_of_the_step_done_again_is_what_is_so_then(self):
        context = self.run_of()
        self.assertEqual(len(self.left_to_say(context)), 1)
        context.state.set_input(motor.TOLD, True)
        self.assertEqual(self.left_to_say(context), [])

    def test_the_devices_record_of_a_motor_is_taken_whether_its_run_is_carried_on_or_not(self):
        setup = dataclasses.asdict(motor.Setup(20.0, 21.0, True, 3, False))
        record = SimpleNamespace(options={"motor": setup})
        for backup in (None, self.RELAYS):
            context = self.run_of(backup=backup)
            motor.take_record(context, record)
            with self.subTest(backup):
                self.assertTrue(motor.drives(context))
                self.assertEqual(dataclasses.asdict(motor.motor_setup(context)), setup)
        for nothing in (None, SimpleNamespace(options={})):
            context = self.run_of()
            motor.take_record(context, nothing)
            self.assertIsNone(context.state.input("motor_running"))

    def test_a_move_begun_on_the_installer_asks_the_devices_record_once(self):
        # The firmware it left is not there to ask, and a move reads none of Sonoff's settings.
        record = run_record.Record(kind="sonoff-dualr3", firmware="tasmota", chip="esp32", flash_size=0x400000, mac_sha256="",
                                   run="another", begun="2026-12-20", came_from="esphome",
                                   options={"motor": dataclasses.asdict(motor.Setup(20.0, 21.0))})
        context, installer = self.run_of(), object()
        for key, value in {"source": "installer", run_record.CAME_FROM: "esphome"}.items():
            context.state.set_input(key, value)
        asked = mock.Mock(return_value=record)
        for _ in range(2):
            sonoff_kept.hold(context, lambda: installer, lambda _: self.fail("whole?"), asked, saved=False)
        asked.assert_called_once_with(installer)
        self.assertEqual((motor.drives(context), motor.motor_setup(context).open), (True, 20.0))
        self.assertIsNone(sonoff_kept.source(context))
        for key, value in {"source": "esphome", "device_kind": "sonoff-s60", "firmware": "sonoff", motor.TOLD: True}.items():
            context = self.run_of()
            for each, given in {"source": "installer", run_record.CAME_FROM: "esphome", key: value}.items():
                context.state.set_input(each, given)
            self.assertFalse(motor.asks_record(context), key)

    def test_the_setup_is_the_devices_whole_never_part_of_an_older_one(self):
        older = {**self.DRIVES, "calibrate_time": 30000, "motorDriverReverse": True}
        record = {"open": 30.0, "close": 30.0, "reversed": True, "switches": 1, "swapped": True}
        context = self.run_of({"deviceMode": 2, "motorSwMode": 3}, last=older, backup=older, running=motor.FROM_RECORD,
                              setup=record)
        self.assertEqual(motor.motor_setup(context), dataclasses.replace(motor.DEFAULT, switches=motor.HOLD_TO_RUN))
        self.assertFalse(motor.timed(context))
        self.assertEqual(motor.where_from(context), "Sonoff's settings")
        context = self.run_of(self.DRIVES, backup=older)
        self.assertEqual((motor.motor_setup(context).open, motor.timed(context)), (12.0, True))

    def test_the_wall_switches_a_rule_set_was_wanted_for_are_the_last_conversions(self):
        # Told to empty a rule set and run the tool again: that run is no conversion from Sonoff's firmware.
        context = self.run_of(last={**self.DRIVES, "motorSwMode": 1}, backup={**self.DRIVES, "motorSwMode": 2},
                              running="tasmota", setup={"open": 5.0, "close": 5.0, "switches": motor.HOLD_TO_RUN})
        context.state.set_input("motor_unruled", True)
        self.assertEqual(motor.motor_setup(context), motor.Setup(5.0, 5.0, False, motor.ONE_BUTTON, False))

    def test_its_esphome_is_the_motors_or_the_relays_as_the_device_is_now(self):
        from tools.autoflash.routes.espressif import images
        kind = kinds.find("sonoff-dualr3")
        built = {drives: images.image_file(kind, drives).name for drives in (True, False)}
        self.assertNotEqual(built[True], built[False])
        for now, backup, drives in ((self.DRIVES, self.RELAYS, True), (self.RELAYS, self.DRIVES, False)):
            self.assertEqual(images.image_file(kind, motor.drives(self.run_of(now, backup=backup))).name, built[drives])


class NoteRunningTests(unittest.TestCase):
    """The firmware the device runs as the run begins, asked before it leaves it."""

    def test_tasmota_set_up_for_a_motor_is_kept(self):
        device = FakeTasmota()
        device.command("Backlog " + "; ".join(motor.TASMOTA_COMMANDS))
        run = ctx(device=device)
        with mock.patch.object(motor.output, "log_only"):
            motor.note_running(run, "tasmota")
        self.assertEqual(run.state.input("motor_running"), "tasmota")

    def test_tasmota_interlocked_by_hand_counts_as_a_motors(self):
        device = FakeTasmota()
        device.command("Backlog Interlock 1,2; Interlock 1")
        self.assertTrue(motor.tasmota_motor(device))

    def test_tasmota_with_two_free_relays_is_not_kept(self):
        run = ctx()
        with mock.patch.object(motor.output, "log_only"):
            motor.note_running(run, "tasmota")
        self.assertIsNone(run.state.input("motor_running"))

    def test_an_esphome_with_a_cover_is_kept_with_its_settings(self):
        run = ctx()
        # As ESPHome 2026.10.0's web server gives them (seen in the emulator): a number's value as text.
        found = {("number", "Open duration"): "12.5", ("number", "Close duration"): "11.0",
                 ("switch", "Reverse direction"): True, ("select", "Wall switches"): "Hold to run",
                 ("switch", "Swap wall switches"): True}
        with mock.patch.object(motor.esphome, "cover", return_value={"state": "OPEN"}), \
                mock.patch.object(motor.esphome, "entity", side_effect=lambda host, domain, name: found[domain, name]), \
                mock.patch.object(motor.output, "log_only"):
            motor.note_running(run, "esphome")
        self.assertEqual(run.state.input("motor_running"), "esphome")
        self.assertEqual(run.state.input("motor_setup"), {"open": 12.5, "close": 11.0, "reversed": True,
                                                         "switches": motor.HOLD_TO_RUN, "swapped": True})
        self.assertEqual(motor.motor_setup(run), motor.Setup(12.5, 11.0, True, motor.HOLD_TO_RUN, True))

    def test_tasmotas_travel_times_template_and_switches_are_kept(self):
        device = FakeTasmota()
        device.command("Backlog " + "; ".join([*motor.TASMOTA_COMMANDS, "ShutterOpenDuration1 7.5",
                                               *switch_commands(motor.ONE_BUTTON)]))
        device.command("Template " + motor.tasmota_template(kinds.find("sonoff-dualr3"), True, True))
        run = ctx(device=device)
        with mock.patch.object(motor.output, "log_only"):
            motor.note_running(run, "tasmota")
        self.assertEqual(run.state.input("motor_setup"), {"open": 7.5, "close": 10.0, "reversed": True,
                                                         "switches": motor.ONE_BUTTON, "swapped": True})

    def test_tasmotas_one_push_button_goes_by_the_way_it_last_moved(self):
        # Seen in the emulator: ShutterStopToggle1 goes by where the shutter
        # is, and opened again a motor stopped part way up.
        rule = motor.TASMOTA_SWITCHES[motor.ONE_BUTTON][1]
        self.assertEqual(rule.count("DO Backlog ShutterStopToggleDir1 ENDON"), 3)   # and the button
        self.assertNotIn("ShutterStopToggle1", rule)

    def test_tasmotas_switches_are_read_as_each_mode_and_none_set_another_way(self):
        for mode in motor.SWITCH_MODES:
            with self.subTest(mode):
                device = FakeTasmota()
                device.command("Backlog " + "; ".join(switch_commands(mode)))
                self.assertEqual(motor.tasmota_switches(device), mode)
        # As Tasmota could give the rule back, its case and spacing its own.
        device = FakeTasmota()
        device.command("Backlog " + "; ".join(switch_commands(motor.PUSH_BUTTONS)))
        device.rules["Rule1"]["Rules"] = EARLIER.lower().replace("on switch1", "on  switch1")
        self.assertEqual(motor.tasmota_switches(device), motor.PUSH_BUTTONS)
        # Switches toggling their relays, as a template starts them and an earlier release left them.
        self.assertIsNone(motor.tasmota_switches(FakeTasmota()))
        # A rule switched off, or run once, is no rule; switches unlike each other are none of them.
        for off in ("Rule1 0", "Rule1 5"):
            with self.subTest(off):
                device = FakeTasmota()
                device.command("Backlog " + "; ".join(switch_commands(motor.PUSH_BUTTONS)) + f"; {off}")
                self.assertIsNone(motor.tasmota_switches(device))
        device = FakeTasmota()
        device.command("Backlog " + "; ".join(switch_commands(motor.HOLD_TO_RUN)) + "; SwitchMode2 1")
        self.assertIsNone(motor.tasmota_switches(device))

    def test_tasmotas_switches_are_read_with_the_rule_in_any_rule_set(self):
        for name in tasmota_rules.RULE_SETS:
            with self.subTest(name):
                device = FakeTasmota()
                device.command(f"Backlog SwitchMode1 4; SwitchMode2 4; {name} "
                               f"{motor.TASMOTA_SWITCHES[motor.ONE_BUTTON][1]}; {name} 1")
                # The person's own rules beside it, whatever they do, say nothing of the switches.
                for other in set(tasmota_rules.RULE_SETS) - {name}:
                    device.command(f"Backlog {other} {THEIRS}; {other} 1")
                self.assertEqual(motor.tasmota_switches(device), motor.ONE_BUTTON)
                run = ctx(device=device)
                device.command("Backlog " + "; ".join(motor.TASMOTA_COMMANDS))
                with mock.patch.object(motor.output, "log_only"):
                    motor.note_running(run, "tasmota")
                self.assertEqual(run.state.input("motor_setup")["switches"], motor.ONE_BUTTON)
        # Hold to run beside the person's rules; not with the tool's on in two sets, which it never leaves.
        device = FakeTasmota()
        device.command(f"Backlog SwitchMode1 2; SwitchMode2 2; Rule2 {THEIRS}; Rule2 1")
        self.assertEqual(motor.tasmota_switches(device), motor.HOLD_TO_RUN)
        device = FakeTasmota()
        device.command("Backlog SwitchMode1 4; SwitchMode2 4; "
                       + "; ".join(f"{name} {motor.TASMOTA_SWITCHES[mode][1]}; {name} 1"
                                   for name, mode in (("Rule1", motor.ONE_BUTTON), ("Rule3", motor.PUSH_BUTTONS))))
        self.assertIsNone(motor.tasmota_switches(device))

    def test_tasmotas_switches_are_read_from_an_earlier_releases_rule(self):
        device = FakeTasmota()
        device.command(f"Backlog SwitchMode1 4; SwitchMode2 4; Rule2 {EARLIER}; Rule2 1")
        with rule_changed():
            self.assertEqual(motor.tasmota_switches(device), motor.PUSH_BUTTONS)

    def test_a_rule_set_that_does_not_answer_is_neither_read_nor_written(self):
        device = FakeTasmota()
        device.command("Backlog " + "; ".join(switch_commands(motor.HOLD_TO_RUN)))
        answer = device.command
        device.command = lambda text, timeout=None: {} if text == "Rule1" else answer(text, timeout)
        self.assertIsNone(motor.tasmota_switches(device))
        self.assertEqual(switch_commands(motor.PUSH_BUTTONS, device)[2],
                         f"Rule2 {motor.TASMOTA_SWITCHES[motor.PUSH_BUTTONS][1]}")

    def test_an_esphome_without_one_is_relays_and_one_silent_says_nothing(self):
        with mock.patch.object(motor.esphome, "cover", return_value=None):
            with mock.patch.object(motor.esphome, "is_esphome", return_value=True):
                self.assertIs(motor.esphome_motor("192.0.2.50"), False)
            with mock.patch.object(motor.esphome, "is_esphome", return_value=False):
                self.assertIsNone(motor.esphome_motor("192.0.2.50"))

    def test_another_kind_is_not_asked(self):
        device = mock.Mock()
        motor.note_running(ctx(kind="sonoff-s60", device=device), "tasmota")
        device.command.assert_not_called()


class SetUpTasmotaTests(unittest.TestCase):
    """Tasmota's shutter on both relays, interlocked, both off at power-on."""

    def set_up(self, device, mode=2, backup=None, setup=None):
        run = ctx(device=device, setup=setup)
        settings = {"deviceMode": mode, **(backup or {})}

        def give_template(device, template, hostname, named=False):
            device.command(f"Template {template}")
        with mock.patch.object(motor, "sonoff_now", return_value=settings), mock.patch.object(motor, "told", return_value=True), \
                mock.patch("tools.autoflash.routes.espressif.tasmota.give_template", side_effect=give_template), \
                mock.patch.object(motor.output, "tell") as tell, mock.patch.object(motor.output, "say"), \
                mock.patch.object(motor.output, "log_only"), mock.patch.object(motor.time, "sleep"):
            result = motor.set_up_tasmota(run)
        tell.assert_not_called()   # a stage's own lines go from the screen as it completes
        return result, motor.left_to_say(run)

    def test_a_motors_tasmota_is_given_every_setting_and_the_person_told_the_travel_times(self):
        device = FakeTasmota()
        result, said = self.set_up(device)
        self.assertEqual(result, {"motor": "set up"})
        self.assertTrue(motor.tasmota_in_force(device))
        self.assertEqual(device.settings, {"SetOption80": "ON", "Interlock": "ON", "Groups": "1,2",
                                           "ShutterRelay1": 1, "ShutterMode": 1, "PowerOnState": 0,
                                           "SetOption0": "OFF"})
        # Not timed: the short default each way, the person told to time theirs.
        self.assertEqual(device.travel, {"ShutterOpenDuration1": motor.DEFAULT_TRAVEL,
                                         "ShutterCloseDuration1": motor.DEFAULT_TRAVEL})
        self.assertEqual(device.template, json.loads(kinds.find("sonoff-dualr3").tasmota_template()))
        self.assertIn(motor.TASMOTA_TRAVEL, said[-1])
        self.assertIn(f"{motor.DEFAULT_TRAVEL:g} s until you do", said[-1])
        # Sonoff's default for its wall switches: push-buttons, each acting as it is let go.
        self.assertEqual(device.switchmodes, {"SwitchMode1": 4, "SwitchMode2": 4})
        # A fresh Tasmota's rule sets are all free: the rule in Rule1.
        self.assertEqual(device.held("Rule1"), ("ON", motor.TASMOTA_SWITCHES[motor.PUSH_BUTTONS][1]))
        self.assertEqual([device.held(name) for name in ("Rule2", "Rule3")], [("OFF", "")] * 2)
        self.assertIn("Switches are push-buttons", said[0])

    def test_sonoffs_calibrated_travel_and_reversed_outputs_are_carried_across(self):
        device = FakeTasmota()
        result, said = self.set_up(device, backup={"motorCalibrate": True, "calibrate_time": 8000,
                                                   "motorDriverReverse": True})
        self.assertEqual(result, {"motor": "set up"})
        self.assertEqual(device.travel, {"ShutterOpenDuration1": 8.0, "ShutterCloseDuration1": 8.0})
        # Relay 1, which opens, on output 2 (GPIO14), relay 2 on output 1 (GPIO27).
        gpio = device.template["GPIO"]
        self.assertEqual((gpio[10], gpio[23]), (motor.TASMOTA_RELAY1, motor.TASMOTA_RELAY2))
        self.assertEqual(motor.tasmota_wiring(device, kinds.find("sonoff-dualr3")), (True, False))
        self.assertIn("8 s to open, 8 s to close", said[-1])

    def test_sonoffs_wall_switches_are_carried_across_in_each_mode(self):
        for mode in motor.SWITCH_MODES:
            with self.subTest(mode):
                device = FakeTasmota()
                self.set_up(device, backup={"motorSwMode": mode})
                self.assertEqual(motor.tasmota_switches(device), mode)

    def test_swapped_wall_switches_are_swapped_in_the_template(self):
        device = FakeTasmota()
        self.set_up(device, backup={"motorSwMode": motor.HOLD_TO_RUN, "motorKeyReverse": True})
        # Switch 1, which opens, on S2 (GPIO33), switch 2 on S1 (GPIO32); the relays as they were.
        gpio = device.template["GPIO"]
        self.assertEqual((gpio[28], gpio[29]), (motor.TASMOTA_SWITCH2, motor.TASMOTA_SWITCH1))
        self.assertEqual(motor.tasmota_wiring(device, kinds.find("sonoff-dualr3")), (False, True))
        self.assertEqual(device.switchmodes, {"SwitchMode1": 2, "SwitchMode2": 2})
        self.assertEqual(device.held("Rule1"), ("ON", motor.TASMOTA_SWITCHES[motor.HOLD_TO_RUN][1]))

    def test_the_firmware_it_ran_comes_before_the_backup(self):
        device = FakeTasmota()
        self.set_up(device, backup={"motorCalibrate": True, "calibrate_time": 8000, "motorDriverReverse": True,
                                    "motorSwMode": 3, "motorKeyReverse": True},
                    setup={"open": 21.5, "close": 20.0, "reversed": False, "switches": 1, "swapped": False})
        self.assertEqual(device.travel, {"ShutterOpenDuration1": 21.5, "ShutterCloseDuration1": 20.0})
        self.assertEqual(motor.tasmota_wiring(device, kinds.find("sonoff-dualr3")), (False, False))
        self.assertEqual(motor.tasmota_switches(device), motor.ONE_BUTTON)

    def with_rules(self, **rules):
        """A Tasmota set up for the motor but its wall switches, its rule sets
        holding `rules` (name: text), each on."""
        device = FakeTasmota()
        device.command("Backlog " + "; ".join([*motor.TASMOTA_COMMANDS, *(f"{name} {text}; {name} 1"
                                                                         for name, text in rules.items())]))
        return device

    def test_the_tools_rule_in_rule2_is_changed_there(self):
        device = self.with_rules(Rule1=THEIRS, Rule2=motor.TASMOTA_SWITCHES[motor.PUSH_BUTTONS][1])
        device.command("Backlog SwitchMode1 4; SwitchMode2 4")
        result, said = self.set_up(device, backup={"motorSwMode": motor.ONE_BUTTON})
        self.assertEqual(result, {"motor": "set up"})
        self.assertEqual(motor.tasmota_switches(device), motor.ONE_BUTTON)
        self.assertEqual(device.held("Rule2"), ("ON", motor.TASMOTA_SWITCHES[motor.ONE_BUTTON][1]))
        self.assertEqual(device.held("Rule1"), ("ON", THEIRS))
        self.assertEqual(device.held("Rule3"), ("OFF", ""))
        self.assertIn("Switches are one push-button", said[0])

    def test_a_rule_of_the_persons_in_rule1_is_kept_and_the_tools_goes_in_the_next_free(self):
        # Theirs on, or switched off and kept for later: Rule1 is not free either way.
        for state in ("1", "0"):
            with self.subTest(state):
                device = self.with_rules(Rule1=THEIRS)
                device.command(f"Rule1 {state}")
                # A free set's Once, left on by a rule cleared from it, put off.
                device.command("Rule2 5")
                self.assertEqual(self.set_up(device)[0], {"motor": "set up"})
                self.assertEqual(device.held("Rule1"), ("ON" if state == "1" else "OFF", THEIRS))
                self.assertEqual(device.held("Rule2"), ("ON", motor.TASMOTA_SWITCHES[motor.PUSH_BUTTONS][1]))
                self.assertEqual(device.rules["Rule2"]["Once"], "OFF")
                self.assertEqual(motor.tasmota_switches(device), motor.PUSH_BUTTONS)

    def test_with_every_rule_set_the_persons_none_is_written_and_the_switches_are_hold_to_run(self):
        theirs = {name: f"{THEIRS} ON Power{n}#State DO Var{n} 1 ENDON" for n, name in enumerate(tasmota_rules.RULE_SETS, 1)}
        device = self.with_rules(**theirs)
        device.sent.clear()
        result, said = self.set_up(device, backup={"motorCalibrate": True, "calibrate_time": 8000})
        self.assertEqual(result, {"motor": "set up"})
        self.assertEqual({name: device.held(name) for name in tasmota_rules.RULE_SETS},
                         {name: ("ON", text) for name, text in theirs.items()})
        self.assertFalse([text for text in device.sent if text.startswith("Rule") and " " in text],
                         "no rule set written")
        # The rest of the motor's setup still given.
        self.assertTrue(motor.tasmota_in_force(device))
        self.assertEqual(device.travel, {"ShutterOpenDuration1": 8.0, "ShutterCloseDuration1": 8.0})
        self.assertEqual(motor.tasmota_switches(device), motor.HOLD_TO_RUN)
        self.assertEqual(said[0], "Motor mode carried across: Switches are hold to run, not push-buttons.")
        self.assertIn("empty one, then run this tool again", " ".join(said[1:4]))
        # Without the rule, SetOption0 0 would leave an output on that Power1 0 does not end.
        self.assertEqual(device.settings["SetOption0"], "ON")
        self.assertIn("Backlog Power1 0; Power2 0", said[3])
        self.assertEqual(said[4:], ["Its travel times carried across: 8 s to open, 8 s to close."])
        # Run again as it is, nothing more to do; hold to run in Sonoff's app, told the same.
        with mock.patch.object(motor.output, "log_only"):
            self.assertEqual(self.set_up(device, setup={"switches": motor.HOLD_TO_RUN, "open": 8.0, "close": 8.0}),
                             ({"motor": "in place"}, []))
        device.command("ShutterOpenDuration1 9")
        device.command("PowerOnState 3")
        self.assertEqual(self.set_up(device, backup={"motorSwMode": 3})[1][0],
                         "Motor mode carried across: Switches are hold to run.")

    def test_a_rule_set_emptied_has_the_switches_as_they_were_in_sonoffs_app(self):
        # Left on hold to run for want of a rule set, which the firmware then says it is on.
        device = self.with_rules(**{name: f"{THEIRS} ON Power{n}#State DO Var{n} 1 ENDON"
                                    for n, name in enumerate(tasmota_rules.RULE_SETS, 1)})
        self.set_up(device, backup={"motorSwMode": motor.ONE_BUTTON})
        device.command('Rule2 "')
        for backup, mode in (({"deviceMode": 2, "motorSwMode": motor.ONE_BUTTON}, motor.ONE_BUTTON), (None, motor.HOLD_TO_RUN)):
            with self.subTest(backup=backup), mock.patch.object(motor, "sonoff_now", return_value=backup), \
                    mock.patch.object(motor.output, "log_only"):
                run = ctx(device=device)
                motor.note_running(run, "tasmota")
                self.assertEqual(motor.motor_setup(run).switches, mode)

    def test_setoption0_is_off_only_with_the_tools_rule_at_every_command(self):
        # Seen in the emulator: off without it, an output a restart left on was
        # said to be off, and Power1 0 did not end it.
        filled = {name: f"{THEIRS} ON Power{n}#State DO Var{n} 1 ENDON"
                  for n, name in enumerate(tasmota_rules.RULE_SETS, 1)}
        device = self.with_rules(**filled)
        answer, unsafe = device.command, []

        def command(text, timeout=None):
            found = answer(text, timeout)
            if device.settings["SetOption0"] == "OFF" and not motor.tasmota_held(device.rules):
                unsafe.append(text)
            return found
        device.command = command
        # None free; then one emptied; then the rule there given another mode, and switched off.
        for change, mode, state in (("SetOption0 1", motor.PUSH_BUTTONS, "ON"), ('Rule2 "', motor.PUSH_BUTTONS, "OFF"),
                                    ("SetOption0", motor.ONE_BUTTON, "OFF"),
                                    ("Backlog SetOption0 1; Rule2 0", motor.HOLD_TO_RUN, "OFF")):
            with self.subTest(change=change):
                device.command(change)
                self.assertEqual(self.set_up(device, setup={"switches": mode})[0], {"motor": "set up"})
                self.assertEqual(device.settings["SetOption0"], state)
                self.assertTrue(motor.tasmota_in_force(device))
                self.assertEqual(motor.tasmota_held(device.rules), state == "OFF")
        self.assertEqual(unsafe, [])

    def test_the_tools_rule_written_over_has_setoption0_put_back(self):
        # In a device's third set, the others the owner's; or its rule switched off.
        for change, state in ((f"Rule3 {THEIRS}", "ON"), ("Rule3 0", "OFF"), ("Rule3 5", "OFF"), ('Rule3 "', "OFF")):
            with self.subTest(change):
                device = self.with_rules(Rule1=THEIRS, Rule2=THEIRS)
                self.set_up(device, backup={"motorSwMode": motor.HOLD_TO_RUN})
                self.assertTrue(motor.tasmota_in_force(device))
                device.command(change)
                self.assertFalse(motor.tasmota_in_force(device))
                self.assertEqual(self.set_up(device, setup={"switches": motor.HOLD_TO_RUN})[0], {"motor": "set up"})
                self.assertTrue(motor.tasmota_in_force(device))
                self.assertEqual(device.settings["SetOption0"], state)

    def test_the_person_is_told_in_a_line_how_the_switches_were_carried(self):
        for mode, line in ((motor.PUSH_BUTTONS, "push-buttons"), (motor.HOLD_TO_RUN, "hold to run"),
                           (motor.ONE_BUTTON, "one push-button")):
            with self.subTest(line):
                self.assertEqual(self.set_up(FakeTasmota(), backup={"motorSwMode": mode, "motorCalibrate": True,
                                                                    "calibrate_time": 8000})[1],
                                 [f"Motor mode carried across: Switches are {line}.",
                                  "Its travel times carried across: 8 s to open, 8 s to close."])

    def test_hold_to_runs_rule_is_written_over_the_tools_alone(self):
        device = self.with_rules(Rule1=THEIRS, Rule2=motor.TASMOTA_SWITCHES[motor.ONE_BUTTON][1],
                                 Rule3=THEIRS + " ON Power2#State DO Var2 1 ENDON")
        device.command("Backlog SwitchMode1 4; SwitchMode2 4")
        result, said = self.set_up(device, backup={"motorSwMode": motor.HOLD_TO_RUN})
        self.assertEqual(result, {"motor": "set up"})
        self.assertEqual(device.held("Rule1"), ("ON", THEIRS))
        self.assertEqual(device.held("Rule2"), ("ON", motor.TASMOTA_SWITCHES[motor.HOLD_TO_RUN][1]))
        self.assertEqual(device.held("Rule3"), ("ON", THEIRS + " ON Power2#State DO Var2 1 ENDON"))
        self.assertEqual(motor.tasmota_switches(device), motor.HOLD_TO_RUN)
        self.assertIn("Switches are hold to run", said[0])

    def test_an_earlier_releases_rule_in_rule2_is_written_over_there(self):
        # Set up as an earlier release left it, every setting in place.
        device = self.with_rules(Rule2=EARLIER)
        device.command("Backlog SwitchMode1 4; SwitchMode2 4")
        with rule_changed():
            result, said = self.set_up(device)
            self.assertEqual(motor.tasmota_switches(device), motor.PUSH_BUTTONS)
        self.assertEqual(result, {"motor": "set up"})
        self.assertEqual(device.held("Rule2"), ("ON", LATER))
        self.assertEqual([device.held(name) for name in ("Rule1", "Rule3")], [("OFF", "")] * 2)

    def test_a_device_each_release_set_up_is_given_the_rule_written_now(self):
        released = {mode: RELEASED[motor.RULE_FEATURE].get(mode, ("",)) for mode in motor.SWITCH_MODES}
        for mode, text in ((mode, text) for mode, texts in released.items() for text in texts):
            with self.subTest(mode=mode, text=text):
                device = self.with_rules(**({"Rule1": THEIRS, "Rule2": text} if text else {"Rule1": THEIRS}))
                switch = motor.TASMOTA_SWITCHES[mode][0]
                device.command(f"Backlog SwitchMode1 {switch}; SwitchMode2 {switch}")
                self.assertEqual(motor.tasmota_switches(device), mode)
                self.assertEqual(self.set_up(device, setup={"switches": mode})[0], {"motor": "set up"})
                self.assertEqual(device.held("Rule2"), ("ON", motor.TASMOTA_SWITCHES[mode][1]))
                self.assertEqual([device.held(name) for name in ("Rule1", "Rule3")], [("ON", THEIRS), ("OFF", "")])
                self.assertEqual(self.set_up(device, setup={"switches": mode}), ({"motor": "in place"}, []))

    def test_one_an_earlier_release_set_up_is_given_its_wall_switches(self):
        # Every setting but the switches, which still toggle their relays.
        device = FakeTasmota()
        device.command("Backlog " + "; ".join(motor.TASMOTA_COMMANDS))
        self.assertEqual(self.set_up(device, backup={"motorSwMode": 2})[0], {"motor": "set up"})
        self.assertEqual(motor.tasmota_switches(device), motor.PUSH_BUTTONS)

    def test_a_template_not_taken_stops_the_step(self):
        with self.assertRaises(Abort):
            self.set_up(FakeTasmota(takes=False), backup={"motorDriverReverse": True})

    def test_the_interlock_is_given_before_shutters_are_on_and_the_mode_after(self):
        # Seen in the emulator: shutters on first, "Interlock 1,2" started them
        # with the relays not yet interlocked, and they took mode 2 - power and
        # direction - for good.
        commands = list(motor.TASMOTA_COMMANDS)
        self.assertLess(commands.index("Interlock 1"), commands.index("SetOption80 1"))
        self.assertLess(commands.index("ShutterRelay1 1"), commands.index("ShutterMode 1"))

    def test_a_shutter_in_mode_two_is_not_in_force_and_is_put_right(self):
        device = FakeTasmota()
        device.command("Backlog " + "; ".join(motor.TASMOTA_COMMANDS))
        device.command("ShutterMode 2")
        self.assertFalse(motor.tasmota_in_force(device))
        self.assertEqual(self.set_up(device)[0], {"motor": "set up"})
        self.assertEqual(device.settings["ShutterMode"], 1)

    def test_one_set_up_already_is_left_as_it_is(self):
        device = FakeTasmota()
        device.command("Backlog " + "; ".join([*motor.TASMOTA_COMMANDS,
                                               *switch_commands(motor.PUSH_BUTTONS), "SetOption0 0"]))
        device.command("ShutterRelay1")
        device.sent.clear()
        result, said = self.set_up(device)
        self.assertEqual(result, {"motor": "in place"})
        self.assertFalse([text for text in device.sent if " " in text], "nothing set")
        self.assertEqual(said, [])

    def test_a_tasmota_that_does_not_take_them_stops_the_step(self):
        with mock.patch.object(motor.time, "monotonic", side_effect=[0.0, motor.TASMOTA_TAKES + 1]), \
                self.assertRaises(Abort):
            self.set_up(FakeTasmota(takes=False))

    def test_a_device_in_relay_mode_is_left_alone(self):
        device = FakeTasmota()
        self.assertEqual(self.set_up(device, mode=1)[0], {})
        self.assertEqual(device.sent, [])

    def test_a_setting_for_a_start_alone_missing_is_not_in_force(self):
        for command in ("PowerOnState 3", "SetOption0 1"):
            with self.subTest(command):
                device = FakeTasmota()
                device.command("Backlog " + "; ".join([*motor.TASMOTA_COMMANDS, *switch_commands(motor.PUSH_BUTTONS),
                                                       "SetOption0 0"]))
                self.assertTrue(motor.tasmota_in_force(device))
                device.command(command)
                self.assertFalse(motor.tasmota_in_force(device))
                self.assertTrue(motor.tasmota_motor(device))


class BeforeRestartTests(unittest.TestCase):
    """The motor stopped before this tool restarts its Tasmota, whatever that
    Tasmota is set to."""

    def moving(self, *commands, direction=1):
        device = FakeTasmota()
        device.command("Backlog " + "; ".join(commands or motor.TASMOTA_COMMANDS))
        device.direction, device.power = direction, {"POWER1": "ON", "POWER2": "OFF"}
        device.sent.clear()
        return device

    def stop(self, device, drives=True, kind="sonoff-dualr3"):
        run = ctx(kind=kind, device=device, running="tasmota" if drives else None)
        clock = [0.0]
        with mock.patch.object(motor, "sonoff_now", return_value=None), \
                mock.patch.object(motor.output, "log_only") as log, \
                mock.patch.object(motor.time, "monotonic", side_effect=lambda: clock[0]), \
                mock.patch.object(motor.time, "sleep", side_effect=lambda s: clock.__setitem__(0, clock[0] + s)):
            motor.before_restart(run, device)
        return " ".join(call.args[0] for call in log.call_args_list)

    def test_a_moving_shutter_is_stopped_and_seen_still_twice(self):
        # As 3.3.0 set it up: SetOption0 and the rule not as they are now.
        device = self.moving()
        self.assertIn("was stopped before Tasmota restarts", self.stop(device))
        self.assertEqual(device.sent.count("ShutterStop1"), 1)
        self.assertEqual(device.sent.count("Status 10"), 3)
        self.assertEqual(device.power, {"POWER1": "OFF", "POWER2": "OFF"})

    def test_a_motor_turning_round_with_both_off_is_caught_as_it_starts(self):
        device = self.moving(direction=0)
        device.power["POWER1"] = "OFF"
        answer, looks = device.answer, []

        def turning(name, value):
            if name == "Status":
                looks.append(1)
                if len(looks) == 2:
                    device.direction, device.power["POWER2"] = -1, "ON"
            return answer(name, value)
        device.answer = turning
        self.assertIn("was stopped", self.stop(device))
        self.assertIn("ShutterStop1", device.sent)

    def test_an_output_a_restart_left_on_is_switched_off_as_a_relay(self):
        device = self.moving(direction=0)
        self.assertIn("was stopped", self.stop(device))
        self.assertEqual(device.power["POWER1"], "OFF")

    def test_relays_interlocked_by_hand_with_no_shutter_are_switched_off(self):
        device = self.moving("PowerOnState 0")
        self.assertIn("was stopped", self.stop(device))
        self.assertEqual([text for text in device.sent if text.endswith(" 0")], ["Power1 0", "Power2 0"])

    def test_its_safeboot_which_has_no_command_for_it_is_not_waited_for(self):
        device = self.moving()
        device.command = mock.Mock(return_value={"Command": "Unknown"})
        self.assertIn("was not seen to stop", self.stop(device))
        self.assertEqual(device.command.call_count, 2)

    def test_one_that_does_not_stop_or_answer_is_logged_and_no_reason_not_to_restart(self):
        device = self.moving()
        device.takes = False
        self.assertIn("was not seen to stop", self.stop(device))
        device.command = mock.Mock(side_effect=OSError("timed out"))
        self.assertIn("could not be stopped (timed out)", self.stop(device))
        device.command = mock.Mock(return_value="not JSON")
        self.assertIn("could not be stopped", self.stop(device))

    def test_two_relays_and_any_other_device_are_left_as_they_are(self):
        for given in ({"drives": False}, {"kind": "sonoff-s60"}):
            device = self.moving()
            self.assertEqual(self.stop(device, **given), "")
            self.assertEqual(device.sent, [])

    def test_every_command_of_the_tools_that_restarts_tasmota_is_held_for_it(self):
        from tools.autoflash import device as device_module
        for command, restarts in (("Restart 1", True), ("Restart 3", True), ("Reset 4", True), ("Template {}", True),
                                  ("Backlog Hostname a; Module2 0; Module 0", True), ("Module", False),
                                  ("Template", False), ("Module2 0", False), ("Backlog Power1 0; Rule1 1", False),
                                  ("ShutterStop1", False)):
            with self.subTest(command):
                held = []
                found = device_module.Device("192.0.2.50", before_restart=held.append)
                with mock.patch.object(found, "_get", side_effect=lambda *_: held.append("sent") or "{}"):
                    found.command(command)
                self.assertEqual(held, [found, "sent"] if restarts else ["sent"])


class SonoffSetupTests(unittest.TestCase):
    """What Sonoff's own settings set the motor to, as seen in the emulator:
    calibrate_time the travel in ms, once motorCalibrate; motorDriverReverse
    output 2 opening."""

    def test_a_calibrated_motors_travel_and_direction(self):
        self.assertEqual(motor.sonoff_setup({"motorCalibrate": True, "calibrate_time": 12000,
                                             "motorDriverReverse": True}), motor.Setup(12.0, 12.0, True))

    def test_its_wall_switches_mode_and_way_round(self):
        self.assertEqual(motor.sonoff_setup({"motorSwMode": 3, "motorKeyReverse": True}),
                         motor.Setup(switches=motor.HOLD_TO_RUN, swapped=True))
        for settings in ({"motorSwMode": 0}, {"motorSwMode": 4}, {"motorSwMode": "2"}, {"motorSwMode": True},
                         {"motorKeyReverse": 1}):
            with self.subTest(settings):
                self.assertEqual(motor.sonoff_setup(settings), motor.Setup())

    def test_nothing_known_of_the_switches_is_sonoffs_default(self):
        with mock.patch.object(motor, "sonoff_now", return_value={"deviceMode": 2}):
            found = motor.motor_setup(ctx())
        self.assertEqual((found.switches, found.swapped), (motor.PUSH_BUTTONS, False))

    def test_an_uncalibrated_or_insane_time_is_not_taken(self):
        for settings in ({"motorCalibrate": False, "calibrate_time": 8000}, {"motorCalibrate": True, "calibrate_time": 0},
                         {"motorCalibrate": True, "calibrate_time": 900_000}, {"motorCalibrate": True},
                         {"motorCalibrate": "true", "calibrate_time": 8000}, {}):
            with self.subTest(settings):
                self.assertFalse(motor.sonoff_setup(settings).timed())

    def test_nothing_known_is_the_default(self):
        with mock.patch.object(motor, "sonoff_now", return_value={"deviceMode": 2}):
            self.assertEqual(motor.motor_setup(ctx()), motor.Setup(motor.DEFAULT_TRAVEL, motor.DEFAULT_TRAVEL, False,
                                                                   motor.PUSH_BUTTONS, False))

    def test_what_the_firmware_did_not_say_comes_from_the_backup(self):
        with mock.patch.object(motor, "sonoff_now", return_value={"motorDriverReverse": True}):
            self.assertEqual(motor.motor_setup(ctx(setup={"open": 5.0, "close": 6.0, "reversed": None})),
                             motor.Setup(5.0, 6.0, True, motor.PUSH_BUTTONS, False))


class SetUpEsphomeTests(unittest.TestCase):
    def test_the_build_is_given_the_motors_setup_and_read_back(self):
        given = {}
        with mock.patch.object(motor, "sonoff_now", return_value={"motorCalibrate": True,
                                                                        "calibrate_time": 8000,
                                                                        "motorDriverReverse": True,
                                                                        "motorSwMode": 1, "motorKeyReverse": True}), \
                mock.patch.object(motor.esphome, "set_number", side_effect=lambda h, n, v: given.__setitem__(n, v)), \
                mock.patch.object(motor.esphome, "set_switch", side_effect=lambda h, n, v: given.__setitem__(n, v)), \
                mock.patch.object(motor.esphome, "set_select", side_effect=lambda h, n, v: given.__setitem__(n, v)), \
                mock.patch.object(motor.esphome, "entity",
                                  side_effect=lambda h, d, n: f"{given[n]:.1f}" if d == "number" else given.get(n)), \
                mock.patch.object(motor.output, "tell"):
            self.assertEqual(motor.set_up_esphome(ctx()), {"motor": "set up"})
        self.assertEqual(given, {"Open duration": 8.0, "Close duration": 8.0, "Reverse direction": True,
                                 "Wall switches": "One push-button", "Swap wall switches": True})

    def test_one_that_does_not_take_them_stops_the_step(self):
        with mock.patch.object(motor, "sonoff_now", return_value={}), \
                mock.patch.object(motor.esphome, "set_number"), mock.patch.object(motor.esphome, "set_switch"), \
                mock.patch.object(motor.esphome, "set_select"), \
                mock.patch.object(motor.esphome, "entity", return_value=None), \
                mock.patch.object(motor.time, "sleep"), self.assertRaises(Abort):
            motor.set_up_esphome(ctx())


class InterlockAnswerTests(unittest.TestCase):
    def test_relays_one_and_two_in_one_group_on(self):
        self.assertTrue(motor.interlocked({"Interlock": "ON", "Groups": "1,2"}))
        self.assertTrue(motor.interlocked({"Interlock": "ON", "Groups": "3,4 1,2"}))

    def test_off_or_apart_is_not(self):
        self.assertFalse(motor.interlocked({"Interlock": "OFF", "Groups": "1,2"}))
        self.assertFalse(motor.interlocked({"Interlock": "ON", "Groups": "1,3 2,4"}))
        self.assertFalse(motor.interlocked("Interlock ON"))


class LogTests(unittest.TestCase):
    def test_sonoffs_own_motor_settings_are_logged_for_a_report(self):
        settings = {"deviceMode": 2, "calibrate_time": 1234, "motorDriverReverse": 0, "ssid": "Home"}
        with mock.patch.object(motor, "sonoff_now", return_value=settings), \
                mock.patch.object(motor, "older", return_value=(settings, motor.LAST_HERE)), \
                mock.patch.object(motor.output, "log_only") as log:
            motor.log_sonoff_motor(ctx())
        said = log.call_args.args[0]
        self.assertIn(json.dumps({"calibrate_time": 1234, "motorDriverReverse": 0}), said)
        self.assertIn(motor.LAST_HERE, said)

    def test_a_setup_from_the_devices_record_of_its_run_says_so(self):
        # Carried on from another computer (run_record.take): no firmware ran it.
        context = ctx()
        context.state.set_input("motor_running", motor.FROM_RECORD)
        self.assertEqual(motor.where_from(context), "the device's record of its run")
        context.state.set_input("motor_running", "esphome")
        self.assertEqual(motor.where_from(context), "the esphome it ran")


if __name__ == "__main__":
    unittest.main()

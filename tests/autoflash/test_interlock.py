"""Interlock set in the eWeLink app given to Tasmota or ESPHome as a device
arrives there from Sonoff's firmware, every relay off after a power cut with it;
and said, not given, where the device is not known to come from Sonoff's
firmware, or on an ESPHome without the setting."""

from __future__ import annotations

import json
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from urllib.parse import unquote

from tests.autoflash.test_inching import as_found, flash_of
from tools.autoflash import esphome, inching, interlock, kinds, output, run_record, sonoff_kept
from tools.espressif.esp8266_settings import FOUR_CHANNELS

ON, OFF = flash_of(FOUR_CHANNELS, {}, lock=1), flash_of(FOUR_CHANNELS, {1: 3000})
CARRIED = "Interlock carried across: one of relays 1 to 4 on at a time, all off after a power cut (PowerOnState 0)."


class FakeTasmota:
    """Tasmota's answers to Interlock and PowerOnState, as 16.0.0 gives them
    (CmndInterlock and CmndPowerOnState, support_command.ino)."""

    def __init__(self, ignores=""):
        self.on, self.groups, self.power_on, self.sent, self.ignores = "OFF", "1,2,3,4", 3, [], ignores

    def command(self, text, timeout=None):
        self.sent.append(text)
        if text.startswith("Backlog "):
            for part in text[len("Backlog "):].split("; "):
                self.command(part)
            return {}
        name, _, value = text.partition(" ")
        if name not in ("Interlock", "PowerOnState"):
            return {"Command": "Unknown"}
        if value and text != self.ignores:
            if name == "PowerOnState":
                self.power_on = int(value)
            elif "," in value:
                self.groups = value
            else:
                self.on = "ON" if value == "1" else "OFF"
        return {name: self.power_on} if name == "PowerOnState" else {"Interlock": self.on, "Groups": self.groups}

    def given(self):
        return [text for text in self.sent if text.startswith("Backlog ")]


POWER_ON = ("Relay power-on state", "Relay 2 power-on state", "Relay 3 power-on state", "Relay 4 power-on state")


class FakeEsphome:
    """The web server of ESPHome's build, as 2026.10.0 answers it: a setting
    given answered alike whether it is taken or not, an entity it has not 404,
    a page that does not come (`deaf` of them first, or every one of `mute`)
    None. `misses`: as many of what is given are not taken first."""
    HOST = "192.0.2.7"

    def __init__(self, relays=4, misses=0, deaf=0, without=(), ignores=(), mute=()):
        held = {**dict.fromkeys(POWER_ON[:relays], "Last state"), "Interlock": False}
        self.held = {name: value for name, value in held.items() if name not in without}
        self.sent, self.misses, self.deaf, self.ignores, self.mute = [], misses, deaf, ignores, mute

    def fetch(self, host, path, *, post=False, timeout=4.0):
        assert host == self.HOST
        path, _, query = path.partition("?")
        _, domain, name, *action = [unquote(part) for part in path.split("/")]
        assert domain == ("switch" if name == "Interlock" else "select")
        self.deaf -= 1
        if self.deaf >= 0 or name in self.mute:
            return None
        if name not in self.held:
            return 404
        if not post:
            return json.dumps({"value": self.held[name]})
        value = {"turn_on": True, "turn_off": False}[action[0]] if domain == "switch" else unquote(query.removeprefix("option="))
        self.sent.append((name, value))
        self.misses -= 1
        if self.misses < 0 and name not in self.ignores:
            self.held[name] = value
        return ""


class InterlockTests(unittest.TestCase):
    def give(self, flash, kind=kinds.SONOFF_4CHR3, source="sonoff", device=None, step=interlock.set_up_tasmota, **inputs):
        inputs, self.device = {"source": source, "device_ip": FakeEsphome.HOST, **inputs}, device or FakeTasmota()
        self.ctx = SimpleNamespace(device=self.device, state=SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__))
        with mock.patch.object(interlock.kinds, "of_run", side_effect=lambda state: {id(self.ctx.state): kind}[id(state)]), \
                mock.patch.object(sonoff_kept, "in_backup", side_effect=lambda ctx: ctx.state and (
                    sonoff_kept.of_flash(kind, flash) if flash else sonoff_kept.Kept())), \
                mock.patch.object(output, "log_only") as self.logged, mock.patch.object(inching, "TAKES", 0.0), \
                mock.patch.object(interlock.time, "sleep") as slept, \
                mock.patch.object(esphome, "_fetch", side_effect=getattr(self.device, "fetch", None)):
            try:
                result = step(self.ctx)
            finally:
                self.waited = [call.args[0] for call in slept.call_args_list if call.args[0]]
        self.assertEqual(inputs.get(interlock.OUTCOME), result.get("interlock"))   # its report says what the step does
        return result

    def arrive(self, device, kind=kinds.SONOFF_4CHR3, flash=ON, **inputs):
        """The same on ESPHome."""
        return self.give(flash, kind, device=device, step=interlock.set_up_esphome, **inputs)

    def test_it_is_given_with_every_relay_off_after_a_power_cut_and_said(self):
        for kind, group, named in ((kinds.SONOFF_4CHR3, "1,2,3,4", "1 to 4"), (kinds.SONOFF_TX3C, "1,2,3", "1 to 3"),
                                   (kinds.SONOFF_DUALR2, "1,2", "1 and 2")):
            with self.subTest(kind.key):
                self.assertEqual(self.give(ON, kind), {"interlock": "carried"})
                self.assertEqual(self.device.given(), [f"Backlog Interlock {group}; Interlock 1; PowerOnState 0"])
                self.assertEqual((self.device.on, self.device.groups, self.device.power_on), ("ON", group, 0))
                line = CARRIED.replace("1 to 4", named)
                self.assertEqual(interlock.left_to_say(self.ctx), [line])
                self.assertIn(mock.call(f"    {line}"), self.logged.call_args_list)

    def test_it_is_as_the_device_has_it_now_and_not_as_its_backup_had(self):
        for before, now, given in ((OFF, ON, {"interlock": "carried"}), (ON, OFF, {}), (None, ON, {"interlock": "carried"})):
            for step in (interlock.set_up_tasmota, interlock.set_up_esphome):
                kept = sonoff_kept.of_flash(kinds.SONOFF_4CHR3, now).relays.hex()
                self.assertEqual(self.give(before, step=step, device=FakeEsphome() if step is interlock.set_up_esphome else
                                           None, **as_found(relays=kept)), given)

    def test_one_off_or_not_said_is_not_given(self):
        for flash in (OFF, None, b"\xff" * 0x1000, flash_of(FOUR_CHANNELS, {1: 1234}, lock=1)):
            for step in (interlock.set_up_tasmota, interlock.set_up_esphome):
                self.assertEqual(self.give(flash, step=step), {})
                self.assertEqual((self.device.sent, interlock.left_to_say(self.ctx)), ([], []))

    def test_the_step_done_again_gives_nothing_twice_and_says_what_is_so_now(self):
        self.give(ON)
        self.assertEqual(self.give(ON, device=self.device), {"interlock": "carried"})
        self.assertEqual((len(self.device.given()), interlock.left_to_say(self.ctx)), (1, [CARRIED]))
        self.give(OFF, interlock_said=CARRIED, **{interlock.OUTCOME: "carried"})
        self.assertEqual(interlock.left_to_say(self.ctx), [])

    def test_each_part_not_taken_stops_the_step_safe_to_do_again(self):
        for part in ("Interlock 1", "PowerOnState 0"):
            with self.subTest(part), self.assertRaisesRegex(interlock.Abort, "safe to do this step again"):
                self.give(ON, device=FakeTasmota(ignores=part))
        apart = FakeTasmota(ignores="Interlock 1,2,3,4")
        apart.groups = "1,2 3,4"
        with self.assertRaises(interlock.Abort):
            self.give(ON, device=apart)

    def test_a_tasmota_slow_to_take_it_is_given_a_while(self):
        answers = iter([False, False, False, True])
        ctx = SimpleNamespace(device=FakeTasmota())
        with mock.patch.object(interlock, "in_force", side_effect=lambda *_: next(answers)), \
                mock.patch.object(interlock.time, "sleep") as slept:
            interlock.give_tasmota(ctx, [1, 2])
        self.assertEqual(slept.call_args_list, [mock.call(inching.LOOK)] * 2)

    def test_a_tasmota_that_does_not_answer_has_not_taken_it(self):
        device = SimpleNamespace(command=mock.Mock(side_effect=interlock.DeviceError("no answer")))
        self.assertFalse(interlock.in_force(device, [1, 2]))

    def test_a_device_whose_run_does_not_know_what_it_ran_is_told_what_to_set(self):
        self.assertEqual(self.give(ON, source="installer"), {"interlock": "not carried"})
        self.assertEqual((self.device.sent, interlock.left_to_say(self.ctx)), ([], [
            "Interlock not carried across: relays 1 to 4 can be on together. Set Backlog Interlock 1,2,3,4; Interlock "
            "1; PowerOnState 0 in Tasmota's console."]))
        self.assertEqual(self.give(ON, source="installer", **{run_record.CAME_FROM: "sonoff"}), {"interlock": "carried"})

    def test_the_backups_is_not_given_to_a_device_come_from_another_firmware(self):
        for source in ("esphome", "tasmota", "untemplated"):
            for step in (interlock.set_up_tasmota, interlock.set_up_esphome):
                self.assertEqual(self.give(ON, source=source, step=step), {}, source)
                self.assertEqual((self.device.sent, interlock.left_to_say(self.ctx)), ([], []))

    def test_esphome_is_given_each_relays_power_on_state_first_and_then_interlock(self):
        for kind, relays, named in ((kinds.SONOFF_4CHR3, 4, "1 to 4"), (kinds.SONOFF_TX3C, 3, "1 to 3"),
                                    (kinds.SONOFF_DUALR2, 2, "1 and 2")):
            with self.subTest(kind.key):
                device = FakeEsphome(relays)
                self.assertEqual(self.arrive(device, kind), {"interlock": "carried"})
                self.assertEqual(device.sent, [*((name, "Off") for name in POWER_ON[:relays]), ("Interlock", True)])
                line = f"Interlock carried across: one of relays {named} on at a time, all off after a power cut (each " \
                       "power-on state Off)."
                self.assertEqual(interlock.left_to_say(self.ctx), [line])
                # Done again, nothing is given twice, and it is still said.
                sent = list(device.sent)
                self.assertEqual(self.arrive(device, kind), {"interlock": "carried"})
                self.assertEqual((device.sent, self.waited, interlock.left_to_say(self.ctx)), (sent, [], [line]))

    def test_an_esphome_without_it_is_said_and_nothing_on_it_changed(self):
        # An earlier build has each power-on state and no interlock.
        for without in (("Interlock",), ("Interlock", *POWER_ON)):
            device = FakeEsphome(without=without)
            self.assertEqual(self.arrive(device), {"interlock": "not carried"})
            self.assertEqual((device.sent, self.waited, interlock.left_to_say(self.ctx)), ([], [], [
                "Interlock not carried across: relays 1 to 4 can be on together." + inching.NO_SETTING]))

    def test_an_esphome_that_does_not_answer_is_not_taken_for_one_without_it(self):
        device = FakeEsphome(deaf=99)
        self.assertEqual(self.arrive(device), {"interlock": "not carried"})
        self.assertEqual((device.sent, self.waited, interlock.left_to_say(self.ctx)), (
            [], [inching.PAUSE] * (inching.TRIES - 1), [
                "Interlock not carried across: relays 1 to 4 can be on together. Set Interlock on and each relay's "
                "power-on state to Off on the device's page."]))
        # Each look is a page and, where that does not come, whether there is none.
        self.assertEqual(self.arrive(FakeEsphome(deaf=2 * inching.TRIES - 2)), {"interlock": "carried"})

    def test_one_without_a_relays_power_on_state_has_interlock_and_is_said_to_come_on(self):
        for lacks in ({"without": POWER_ON[1:2]}, {"mute": POWER_ON[1:2]}):
            device = FakeEsphome(**lacks)
            self.assertEqual(self.arrive(device), {"interlock": "carried"})
            self.assertEqual(device.sent, [*((name, "Off") for name in POWER_ON if name != POWER_ON[1]), ("Interlock", True)])
            self.assertEqual(interlock.left_to_say(self.ctx), [interlock.NOT_ALL_OFF.format("1 to 4")])

    def test_each_setting_not_taken_stops_the_step_safe_to_do_again(self):
        for name in (POWER_ON[0], POWER_ON[3], "Interlock"):
            device = FakeEsphome(ignores=(name,))
            with self.subTest(name), self.assertRaisesRegex(interlock.Abort, rf"\({name}\); it is safe to do this step again"):
                self.arrive(device)
            self.assertEqual(device.sent.count((name, name == "Interlock" or "Off")), inching.TRIES)
            # Interlock is never on with a relay that could come on by itself.
            self.assertFalse(device.held["Interlock"])

    def test_one_taken_at_the_last_try_is_read_after_a_pause(self):
        device = FakeEsphome(2, misses=inching.TRIES - 1)
        self.assertEqual(self.arrive(device, kinds.SONOFF_DUALR2), {"interlock": "carried"})
        self.assertEqual(self.waited, [inching.PAUSE] * (inching.TRIES + 2))   # and one for each of the others

    def test_on_esphome_a_device_whose_run_does_not_know_what_it_ran_is_told_what_to_set(self):
        device = FakeEsphome()
        self.assertEqual(self.arrive(device, source="installer"), {"interlock": "not carried"})
        self.assertEqual((device.sent, interlock.left_to_say(self.ctx)), ([], [
            "Interlock not carried across: relays 1 to 4 can be on together. Set Interlock on and each relay's "
            "power-on state to Off on the device's page."]))

    def test_esphomes_settings_are_found_by_the_names_its_config_gives_them(self):
        shared = Path(__file__).resolve().parents[2] / "devices/shared-esphome"
        self.assertIn(f'    name: "{interlock.ESPHOME_INTERLOCK}"\n', (shared / "interlock.yaml").read_text(encoding="utf-8"))
        relay = (shared / "relay.yaml").read_text(encoding="utf-8")
        self.assertIn(f'    name: "{interlock.ESPHOME_POWER_ON.format("${name}")}"\n', relay)
        self.assertIn(f'      - "{interlock.STAYS_OFF}"\n', relay)
        for kind in kinds.EVERY:
            if kind.interlock:
                config = (shared.parent.parent / kind.folder / "esphome.yaml").read_text(encoding="utf-8")
                self.assertEqual(re.findall(r'relay\.yaml, vars: \{relay: \w+, name: "([^"]+)"', config),
                                 [inching.esphome_relay(relay) for relay in inching.relays(kind)], kind.key)

    def test_a_kind_with_none_is_not_asked(self):
        for kind in (kinds.SONOFF_S20, kinds.SONOFF_IFAN02, kinds.SONOFF_DUALR3):
            self.assertEqual(self.give(ON, kind), {})
            self.assertEqual((self.device.sent, self.logged.call_args_list), ([], []))


if __name__ == "__main__":
    unittest.main()

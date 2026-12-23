"""A dry contact kept following its relay on Tasmota: the rule given as a
device arrives there, never over the owner's, and on a Tasmota in use left as
its owner has it, or not given."""

import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tests.autoflash.test_tasmota_rules import THEIRS, FakeRuleSets
from tools.autoflash import dry_contact, kinds, output, tasmota_rules

RULE = tasmota_rules.written(dry_contact.RULE_FEATURE, dry_contact.FOLLOWS)


class SetUpTests(unittest.TestCase):
    def give(self, device, source="sonoff", kind=kinds.SONOFF_TH_ELITE):
        inputs = {"source": source}
        self.ctx = ctx = SimpleNamespace(device=device, state=SimpleNamespace(input=inputs.get, set_input=inputs.__setitem__))
        with mock.patch.object(dry_contact.kinds, "of_run", return_value=kind), \
                mock.patch.object(output, "say"), mock.patch.object(output, "log_only"), mock.patch.object(dry_contact, "TAKES", 0.0), \
                mock.patch.object(dry_contact.time, "sleep"):
            return dry_contact.set_up_tasmota(ctx)["dry_contact"] if kind.contact_follows \
                else dry_contact.set_up_tasmota(ctx)

    def test_both_th_elites_are_given_it_on(self):
        for kind in (kinds.SONOFF_TH_ELITE, kinds.SONOFF_TH_ELITE_16A):
            for source in ("sonoff", "esphome"):
                with self.subTest(kind=kind.key, source=source):
                    device = FakeRuleSets()
                    self.assertEqual(self.give(device, source, kind), "follows")
                    self.assertEqual(device.held("Rule1"), ("ON", RULE))
                    self.assertEqual(self.give(device, source, kind), "in place")

    def test_no_other_kind_is_asked_anything(self):
        for kind in kinds.EVERY:
            if not kind.contact_follows:
                device = FakeRuleSets()
                self.assertEqual(self.give(device, kind=kind), {})
                self.assertEqual(device.sent, [])

    def test_the_contact_is_put_as_the_relay_at_start_and_as_either_changes_and_the_relay_never(self):
        # Relay 2's change puts it back as relay 1 is: a double press of the
        # button toggles it alone. A rule that switched relay 1 could loop.
        self.assertEqual([part.split() for part in RULE.split(" ENDON") if part],
                         [["ON", "Power1#Boot", "DO", "Power2", "%value%"],
                          ["ON", "Power1#State", "DO", "Power2", "%value%"],
                          ["ON", "Power2#State", "DO", "Power2", "%power1%"]])

    def test_a_tasmota_in_use_without_it_is_given_none_and_the_runs_end_says_where_to_read(self):
        for rule in ("", THEIRS):
            with self.subTest(rule=rule):
                device = FakeRuleSets()
                if rule:
                    device.command(f"Backlog Rule1 {rule}; Rule1 1")
                sent = len(device.sent)
                self.assertEqual(self.give(device, "untemplated"), "apart")
                self.assertEqual(set(device.sent[sent:]) - set(tasmota_rules.RULE_SETS), set())
                self.assertEqual(dry_contact.left_apart(self.ctx),
                                 [dry_contact.LEFT_APART["apart"], f"    {dry_contact.PAGE}"])

    def test_the_page_the_person_is_sent_to_has_that_section(self):
        file, title = dry_contact.PAGE.split(", ")
        page = (Path(__file__).resolve().parents[2] / file).read_text(encoding="utf-8")
        self.assertIn(f"\n## {title.strip(chr(39))}\n", page)

    def test_an_owners_rules_stay_and_the_next_free_set_takes_it(self):
        device = FakeRuleSets()
        device.command(f"Backlog Rule1 {THEIRS}; Rule1 1")
        self.assertEqual(self.give(device), "follows")
        self.assertEqual(device.held("Rule1"), ("ON", THEIRS))
        self.assertEqual(device.held("Rule2"), ("ON", RULE))

    def test_with_no_set_free_none_is_written_and_the_runs_end_says_so(self):
        device = FakeRuleSets()
        for name in tasmota_rules.RULE_SETS:
            device.command(f"Backlog {name} {THEIRS}; {name} 1")
        self.assertEqual(self.give(device), "no free rule set")
        self.assertEqual({device.held(name) for name in tasmota_rules.RULE_SETS}, {("ON", THEIRS)})
        self.assertEqual(dry_contact.left_apart(self.ctx),
                         [dry_contact.LEFT_APART["no free rule set"], f"    {dry_contact.PAGE}"])

    def test_a_tasmota_in_use_keeps_it_on_or_off_as_its_owner_left_it(self):
        for state, command in (("OFF", f"Rule1 {RULE}"), ("ON", f"Backlog Rule1 {RULE}; Rule1 1")):
            with self.subTest(state):
                device = FakeRuleSets()
                device.command(command)
                self.assertEqual(self.give(device, "untemplated"), "in place")
                self.assertEqual(device.held("Rule1"), (state, RULE))
                self.assertEqual(dry_contact.left_apart(self.ctx), [])

    def test_one_cut_off_as_it_was_given_to_a_device_just_converted_is_given_again(self):
        device = FakeRuleSets()
        device.command(f"Rule1 {RULE}")   # before its Rule1 1
        self.assertEqual(self.give(device), "follows")
        self.assertEqual(device.held("Rule1"), ("ON", RULE))

    def test_one_that_does_not_take_it_stops_the_step_safe_to_do_again(self):
        with self.assertRaisesRegex(dry_contact.Abort, "safe to do this step again"):
            self.give(FakeRuleSets(takes=False))

    def test_the_page_gives_the_rule_as_the_tool_writes_it(self):
        page = (Path(__file__).resolve().parents[2] / kinds.SONOFF_TH_ELITE.folder / "README.md").read_text(encoding="utf-8")
        self.assertIn(f"\nBacklog Rule1 {RULE}; Rule1 1\n", page)


if __name__ == "__main__":
    unittest.main()

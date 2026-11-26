"""A reminder, for when ESPHome is updated: each device's friendly name should
read as its hostname does.

`name: esphome` with `name_add_mac_suffix: true` gives the hostname
`esphome-abcdef`, but `friendly_name: esphome` gives `esphome abcdef`: ESPHome
joins them with a space. From 2026.12.0 it has `friendly_name_separator`
(esphome/esphome#22163), and `"-"` makes the two alike; an older ESPHome
refuses the option.

The update that moves the pin is not held for it: no test here fails then.
`update_firmware.py follow-ups` says it is due, and the weekly firmware check
opens an issue of it. What does fail here is the option in a config whose
ESPHome would refuse it.
"""

import copy
import json
import tempfile
import unittest
from pathlib import Path

from tools.repo import update_firmware as uf

ROOT = Path(__file__).resolve().parents[2]
PINS = json.loads((ROOT / "artifacts" / "firmware.json").read_text(encoding="utf-8"))
FIRST = uf.FRIENDLY_NAME_SEPARATOR_FROM
BEFORE = "esphome:\n  name: esphome\n  friendly_name: esphome\n  name_add_mac_suffix: true\n"
AFTER = BEFORE + '  friendly_name_separator: "-"\n'


def with_esphome(version: str) -> dict:
    """The pins, as if every ESPHome build were of this release."""
    pins = copy.deepcopy(PINS)
    for family in ("espressif", "beken"):
        for firmwares in pins[family].values():
            for pin in firmwares.values():
                if isinstance(pin, dict) and isinstance(pin.get("esphome"), str):
                    pin["esphome"] = version
    return pins


class RuleTests(unittest.TestCase):
    def test_an_older_esphome_wants_no_separator(self):
        self.assertIsNone(uf.friendly_name_separator(BEFORE, "2026.11.1"))
        self.assertEqual(uf.friendly_name_separator(AFTER, "2026.11.1"), "early")

    def test_the_first_esphome_with_it_and_later_want_the_separator(self):
        for esphome in (FIRST, "2026.12.3", "2027.1.0"):
            self.assertEqual(uf.friendly_name_separator(BEFORE, esphome), "due")
            self.assertIsNone(uf.friendly_name_separator(AFTER, esphome))

    def test_another_separator_is_not_the_hostnames(self):
        self.assertEqual(uf.friendly_name_separator(BEFORE + '  friendly_name_separator: "_"\n', FIRST), "due")

    def test_a_config_whose_friendly_name_gains_no_suffix_wants_nothing(self):
        mover = "esphome:\n  name: autoflash-moving\n  name_add_mac_suffix: true\n"
        self.assertIsNone(uf.friendly_name_separator(mover, FIRST))
        self.assertIsNone(uf.friendly_name_separator(BEFORE.replace("suffix: true", "suffix: false"), FIRST))

    def test_each_pinned_build_is_found(self):
        pins = {"about": "x", "espressif": {"esp32": {"mover": {"config": "a.yaml", "esphome": "1.2.3"}},
                                            "s60": {"esphome": {"config": "b.yaml", "esphome": "1.2.4"},
                                                    "tasmota": {"version": "15"}}},
                "beken": {"s61": {"esphome": {"config": "c.yaml", "esphome": "1.2.5"}}}}
        self.assertEqual(uf.esphome_built_with(pins), {"a.yaml": "1.2.3", "b.yaml": "1.2.4", "c.yaml": "1.2.5"})


class DeviceConfigTests(unittest.TestCase):
    def test_no_config_has_the_separator_before_its_esphome_knows_it(self):
        early = [name for name, state in uf.separator_states(PINS).items() if state == "early"]
        self.assertEqual(early, [], f"ESPHome older than {FIRST} refuses friendly_name_separator")

    def test_the_configs_this_is_about_are_there(self):
        # Were the names to change, the rule would pass by finding none.
        self.assertIn("devices/sonoff-s60/esphome.yaml", uf.esphome_built_with(PINS))
        self.assertIn("devices/sonoff-s60/esphome.yaml", uf.separator_states(with_esphome(FIRST)))


class FollowUpTests(unittest.TestCase):
    def tree(self, config: str) -> Path:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        for device in ("sonoff-s60", "sonoff-new"):
            (root / "devices" / device).mkdir(parents=True)
            (root / "devices" / device / "esphome.yaml").write_text(config, encoding="utf-8")
        return root

    def test_an_issue_once_the_pinned_esphome_has_the_option(self):
        (issue,) = uf.follow_ups(with_esphome(FIRST), self.tree(BEFORE))
        self.assertIn("friendly_name_separator", issue["title"])
        # A device with no build pinned yet too.
        for name in ("devices/sonoff-s60/esphome.yaml", "devices/sonoff-new/esphome.yaml"):
            self.assertIn(f"- `{name}`", issue["body"])
        self.assertIn(FIRST, issue["body"])
        self.assertNotIn("{", issue["body"])

    def test_none_before_then_nor_once_it_is_done(self):
        self.assertEqual(uf.follow_ups(with_esphome("2026.11.1"), self.tree(BEFORE)), [])
        self.assertEqual(uf.follow_ups(with_esphome(FIRST), self.tree(AFTER)), [])

    def test_nothing_is_due_of_the_repository_as_it_is_or_the_issue_is_awaited(self):
        # Never a failure for what is due: an update is not held for it.
        for issue in uf.follow_ups(PINS):
            self.assertEqual(set(issue), {"title", "body"})

    def test_the_weekly_check_opens_each_once(self):
        workflow = (ROOT / ".github/workflows/firmware-update.yml").read_text(encoding="utf-8")
        step = workflow[workflow.index("An issue for what a pinned release makes due"):]
        step = step[:step.index("      - name:")]
        self.assertIn("update_firmware.py follow-ups", step)
        # Closed without being done, it is not opened again each week.
        self.assertIn("gh issue list --state all", step)
        self.assertIn("gh issue create", step)


if __name__ == "__main__":
    unittest.main()

"""The room an ESP8266 device converted to ESPHome keeps its Sonoff identity
in, at the end of ESPHome's preferences (tools/espressif/esp8266_identity.py):
ESPHome gives each entity it saves the next words from the start, so one more
in a kind's config takes room the identity's record counts on. The entities
that save are counted here, in each ESP8266 kind's configs and every file they
include, against the kind's own count (Kind.esphome_saved_entities)."""

import re
import unittest
from pathlib import Path

from tests.espressif.test_esp8266_identity import IDENTITY
from tools.autoflash import kinds
from tools.espressif import esp8266_identity, sonoff_identity

ROOT = Path(__file__).resolve().parents[2]
# Each ESP8266 kind the tool knows, and its ESPHome configs.
ESP8266_KINDS = [kind for kind in kinds.EVERY if kind.family == "esp8266"]
CONFIGS = {ROOT / kind.folder / name: kind for kind in ESP8266_KINDS for name in kind.esphome_configs.values()}
# A file the config includes, as packages name them.
INCLUDE = re.compile(r"!include\s+(?:\{\s*file:\s*)?([^\s,}]+)")
# What makes an entity save to ESPHome's preferences: a value restored, a
# switch or light restoring its state (a RESTORE_ mode, in YAML or set in a
# lambda) - not restore_mode: DISABLED, nor restore_value: false.
SAVES = re.compile(r"restore_value:\s*true|restore_mode:\s*RESTORE_|set_restore_mode\([^)]*RESTORE_")


def text_with_includes(path: Path) -> str:
    """`path`'s text, followed by that of every file it includes, as many
    times as it includes each, comment lines left out."""
    text = "\n".join(line for line in path.read_text(encoding="utf-8").splitlines()
                     if not line.lstrip().startswith("#"))
    return text + "".join(text_with_includes((path.parent / name).resolve()) for name in INCLUDE.findall(text))


class RoomTests(unittest.TestCase):
    def test_each_esp8266_kinds_esphome_saves_the_entities_its_kind_leaves_room_for(self):
        # Exactly: no fewer, so the record never reaches into ESPHome's own;
        # no more, so its room is not left smaller than it need be.
        self.assertGreater(len(CONFIGS), 1)
        for config, kind in CONFIGS.items():
            with self.subTest(config.relative_to(ROOT).as_posix()):
                self.assertEqual(len(SAVES.findall(text_with_includes(config))), kind.esphome_saved_entities,
                                 f"change {kind.key}'s esphome_saved_entities in tools/autoflash/kinds.py, and "
                                 "check the identity still fits (esp8266_identity.esphome_room)")

    def test_a_factory_record_fits_the_room_each_kind_leaves(self):
        for kind in ESP8266_KINDS:
            with self.subTest(kind.key):
                self.assertLessEqual(len(sonoff_identity.to_record(IDENTITY)),
                                     esp8266_identity.esphome_room(kind.esphome_saved_entities))

    def test_the_count_sees_an_entity_added(self):
        extra = "select:\n  - platform: template\n    restore_value: true\n"
        self.assertEqual(len(SAVES.findall(extra)), 1)
        self.assertEqual(len(SAVES.findall("    restore_mode: DISABLED\n    restore_value: false\n")), 0)


if __name__ == "__main__":
    unittest.main()

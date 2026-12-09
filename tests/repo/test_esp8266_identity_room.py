"""The room an ESP8266 device converted to ESPHome keeps its Sonoff identity
in, at the end of ESPHome's preferences (tools/espressif/esp8266_identity.py):
ESPHome gives each entity it saves the next words from the start, so one more
in a kind's config takes room the identity's record counts on. The entities
that save are counted here, in each ESP8266 kind's configs and every file they
include, against ESPHOME_SAVED_ENTITIES."""

import re
import unittest
from pathlib import Path

from tests.espressif.test_esp8266_identity import IDENTITY
from tools.autoflash import kinds
from tools.espressif import esp8266_identity, sonoff_identity

ROOT = Path(__file__).resolve().parents[2]
# Each ESP8266 kind's ESPHome configs, by the kinds the tool knows.
CONFIGS = [ROOT / kind.folder / name
           for kind in kinds.EVERY if kind.family == "esp8266" for name in kind.esphome_configs.values()]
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
    def test_each_esp8266_kinds_esphome_saves_no_more_entities_than_the_record_leaves_room_for(self):
        self.assertGreater(len(CONFIGS), 1)
        counts = {}
        for config in CONFIGS:
            counts[config] = len(SAVES.findall(text_with_includes(config)))
            self.assertLessEqual(counts[config], esp8266_identity.ESPHOME_SAVED_ENTITIES,
                                 f"{config.relative_to(ROOT)} saves {counts[config]} entities: change "
                                 "ESPHOME_SAVED_ENTITIES, and check the identity still fits (ESPHOME_ROOM)")
        # The most a kind's saves, so the room is not left smaller than it need be.
        self.assertEqual(max(counts.values()), esp8266_identity.ESPHOME_SAVED_ENTITIES, counts)

    def test_a_factory_record_fits_the_room_left(self):
        self.assertLessEqual(len(sonoff_identity.to_record(IDENTITY)), esp8266_identity.ESPHOME_ROOM)

    def test_the_count_sees_an_entity_added(self):
        extra = "select:\n  - platform: template\n    restore_value: true\n"
        self.assertEqual(len(SAVES.findall(extra)), 1)
        self.assertEqual(len(SAVES.findall("    restore_mode: DISABLED\n    restore_value: false\n")), 0)


if __name__ == "__main__":
    unittest.main()

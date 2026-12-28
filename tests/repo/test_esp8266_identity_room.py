"""The room an ESP8266 device converted to ESPHome keeps its Sonoff identity
in, at the end of ESPHome's preferences (tools/espressif/esp8266_identity.py):
ESPHome gives each value it saves the next words from the start, so one more
in a kind's config takes room the identity's record counts on. The words are
counted here, in each ESP8266 kind's configs and every file they include,
against the kind's own count (Kind.esphome_saved_words)."""

import re
import tempfile
import unittest
from pathlib import Path

from tests.espressif.test_esp8266_identity import FACTORY, IDENTITY
from tools.autoflash import kinds
from tools.espressif import esp8266_identity, sonoff_identity

ROOT = Path(__file__).resolve().parents[2]
SHARED = ROOT / "devices/shared-esphome"
# Each ESP8266 kind the tool knows, and its ESPHome configs.
ESP8266_KINDS = [kind for kind in kinds.EVERY if kind.family == "esp8266"]
CONFIGS = {ROOT / kind.folder / name: kind for kind in ESP8266_KINDS for name in kind.esphome_configs.values()}
# A file the config includes, as packages name them.
INCLUDE = re.compile(r"!include\s+(?:\{\s*file:\s*)?([^\s,}]+)")
# The variables an include gives its file, and each of them.
VARS, VAR = re.compile(r"vars:\s*\{([^}]*)\}"), re.compile(r'(\w+):\s*("[^"]*"|[^,\s]+)')
# The bytes ESPHome 2026.10.0 saves of each entity that saves: a switch's
# state (switch.cpp); a template number's float and a template select's
# size_t; a light's LightStateRTCState (light_state.h), ten words and two bytes,
# as the compiler lays it out; and of every fan, whatever its restore_mode,
# NO_RESTORE too (fan.cpp's restore_state_), its FanRestoreState (fan.h), packed.
ENTITY_BYTES = {"switch": 1, "number": 4, "select": 4, "light": 44, "fan": 11}
# And of a restored global, its type's (globals_component.h): one not here is
# to be added, never guessed.
TYPE_BYTES = {"bool": 1, "int": 4, "uint32_t": 4, "float": 4, "double": 8, "uint64_t": 8}
# A switch given a RESTORE_ mode in a lambda, as relay.yaml's, saves its state.
SET_TO_RESTORE = re.compile(r"set_restore_mode\([^)]*RESTORE_")
# Each section a config's top-level key starts, each item in one, and an
# item's id, which may extend or remove one an included file makes.
SECTION, ITEM = re.compile(r"(?m)^(\w+):\n((?:[ #].*\n|\n)*)"), re.compile(r"(?m)^  - ")
IDENT = re.compile(r"(?m)^(?:    )?id: (?:(!\w+) )?(\S+)$")


def said(item: str, key: str) -> str:
    """What `item` gives `key`; of an item extended, what is said first: the
    config's own text comes before its includes' (text_with_includes)."""
    found = re.search(rf"(?m)^(?:    )?{key}: *(\S.*)$", item)
    return found.group(1) if found else ""


def saved_bytes(section: str, item: str) -> int:
    """The bytes `item`, of `section`, saves to ESPHome's preferences; 0 for none."""
    if section == "globals":
        return TYPE_BYTES[said(item, "type")] if said(item, "restore_value") == "true" else 0
    if section == "fan" or said(item, "restore_value") == "true" or said(item, "restore_mode").startswith("RESTORE_"):
        return ENTITY_BYTES[section]
    return 0


def saved_words(text: str) -> int:
    """The words of ESPHome's preferences the entities and globals of a config
    and its includes (`text`) take."""
    items: dict[tuple[str, str], str] = {}
    removed = set()
    for section, body in SECTION.findall(text):
        for n, item in enumerate(ITEM.split(body)[1:]):
            tag, name = (IDENT.search(item) or IDENT.search(f"id: {n}-of-{len(items)}")).groups()
            if tag == "!remove":
                removed.add((section, name))
            items[section, name] = items.get((section, name), "") + item + "\n"
    sizes = [saved_bytes(section, item) for (section, name), item in items.items() if (section, name) not in removed]
    sizes += [ENTITY_BYTES["switch"]] * len(SET_TO_RESTORE.findall(text))
    return sum(esp8266_identity.preference_words(size) for size in sizes if size)


def text_with_includes(path: Path, given: dict[str, str] | None = None) -> str:
    """`path`'s text, the variables `given` it filled in, followed by that of
    every file it includes, as many times as it includes each, comment lines
    left out."""
    text = "".join(line + "\n" for line in path.read_text(encoding="utf-8").splitlines()
                   if not line.lstrip().startswith("#"))
    for name, value in (given or {}).items():
        text = text.replace(f"${{{name}}}", value)
    for line in text.splitlines():
        for name in INCLUDE.findall(line):
            values = {key: value.strip('"') for found in VARS.findall(line) for key, value in VAR.findall(found)}
            text += text_with_includes((path.parent / name).resolve(), values)
    return text


# The longest record any device's public flash has: a model's name of ten
# characters, as every one's, and a `uiid` of two, as the S26R2's, the BASICR2's,
# the TH's and the POW R2's.
LONGEST = sonoff_identity.to_record(sonoff_identity.from_factory({**FACTORY, "device_model": "PSC-B67-GL", "uiid": "-1"}))


class RoomTests(unittest.TestCase):
    def test_each_esp8266_kinds_esphome_saves_the_words_its_kind_leaves_room_for(self):
        # Exactly: no fewer, so the record never reaches into ESPHome's own;
        # no more, so its room is not left smaller than it need be.
        self.assertGreater(len(CONFIGS), 1)
        for config, kind in CONFIGS.items():
            with self.subTest(config.relative_to(ROOT).as_posix()):
                self.assertEqual(saved_words(text_with_includes(config)), kind.esphome_saved_words,
                                 f"change {kind.key}'s esphome_saved_words in tools/autoflash/kinds.py, and "
                                 "check the identity still fits (esp8266_identity.esphome_room)")

    def test_a_factory_record_fits_the_room_each_kind_leaves(self):
        for kind in ESP8266_KINDS:
            with self.subTest(kind.key):
                self.assertLessEqual(max(len(sonoff_identity.to_record(IDENTITY)), len(LONGEST)),
                                     esp8266_identity.esphome_room(kind.esphome_saved_words))

    def test_a_value_takes_its_words_and_one_for_its_checksum(self):
        # As a build's preferences held them (docs/espressif-research.md).
        sizes = {1: 2, 4: 2, 8: 3, 11: 4, 44: 12, 98: 26}
        self.assertEqual({size: esp8266_identity.preference_words(size) for size in sizes}, sizes)

    def test_the_count_sees_an_entity_added(self):
        self.assertEqual(saved_words("select:\n  - platform: template\n    restore_value: true\n"), 2)
        self.assertEqual(saved_words("switch:\n  - platform: gpio\n    restore_mode: DISABLED\n"
                                     "number:\n  - platform: template\n    restore_value: false\n"), 0)
        self.assertEqual(saved_words("esphome:\n  on_boot:\n    - lambda: |-\n"
                                     "        id(relay).set_restore_mode(switch_::SWITCH_RESTORE_DEFAULT_OFF);\n"), 2)

    def test_a_restored_global_takes_its_types_words(self):
        made = "globals:\n  - id: total\n    type: double\n    restore_value: true\n"
        self.assertEqual(saved_words(made), 3)
        self.assertEqual(saved_words(made.replace("double", "int")), 2)
        self.assertEqual(saved_words(made.replace("true", "false")), 0)
        with self.assertRaises(KeyError):   # one whose size is not known is not guessed
            saved_words(made.replace("double", "std::array<double, 9>"))

    def test_a_fan_takes_four_words_whatever_it_restores(self):
        made = "fan:\n  - platform: speed\n    id: fan\n    output: speed\n    restore_mode: NO_RESTORE\n"
        self.assertEqual(saved_words(made), 4)
        # One the shared file extends is the device's own, counted once.
        self.assertEqual(saved_words(made + "\nfan:\n  - id: !extend fan\n    restore_mode: NO_RESTORE\n"), 4)
        self.assertEqual(saved_words(made + "\nswitch:\n  - platform: gpio\n    restore_mode: RESTORE_DEFAULT_OFF\n"), 6)

    def test_a_light_that_saves_takes_twelve_words(self):
        made = "light:\n  - platform: rgb\n    id: strip\n    restore_mode: RESTORE_DEFAULT_OFF\n"
        self.assertEqual(saved_words(made), 12)
        # One that restores nothing makes no preference (LightState::setup).
        self.assertEqual(saved_words(made.replace("RESTORE_DEFAULT_OFF", "ALWAYS_OFF")), 0)


class MeterTests(unittest.TestCase):
    """A device with one relay and a meter, as a POW R2, its factory record the LONGEST."""

    PACKAGES = ("packages:\n"
                f"  relay: !include {{file: {SHARED}/relay.yaml, vars: {{relay: relay, name: \"Relay\"}}}}\n"
                f"  energy: !include {{file: {SHARED}/energy-totals.yaml, vars: {{energy: energy, id_end: \"\"}}}}\n"
                f"  overload: !include {{file: {SHARED}/overload.yaml, vars: {{relay: relay, id_end: \"\"}}}}\n"
                f"  inching: !include {{file: {SHARED}/inching-store.yaml, vars: {{type: uint32_t}}}}\n")

    def words(self, text: str) -> int:
        with tempfile.TemporaryDirectory() as folder:
            config = Path(folder) / "esphome.yaml"
            config.write_text(text, encoding="utf-8")
            return saved_words(text_with_includes(config))

    def test_with_every_total_saved_the_identity_does_not_fit(self):
        words = self.words(self.PACKAGES)
        self.assertEqual((words, esp8266_identity.esphome_room(words)), (22, 216))
        self.assertGreater(len(LONGEST), 216)

    def test_with_the_yearly_total_left_out_as_the_shared_files_page_says_it_does(self):
        page = (SHARED / "README.md").read_text(encoding="utf-8")
        left_out = next(block for block in re.findall(r"```yaml\n(.*?)```", page, re.S) if "!remove" in block)
        words = self.words(self.PACKAGES + left_out)
        self.assertEqual((words, esp8266_identity.esphome_room(words)), (19, 228))
        self.assertEqual(len(LONGEST), 228)


if __name__ == "__main__":
    unittest.main()

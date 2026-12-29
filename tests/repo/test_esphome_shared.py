"""Every device's ESPHome config and what they share (devices/shared-esphome/): each
has the base, its family's Wi-Fi, each relay's settings, and each meter's
totals, overload, derived readings and how often its readings are sent, and
none keeps a copy of its own of any of them."""

import re
import unittest
from pathlib import Path

from tools.autoflash import inching, kinds, motor
from tools.repo import emulator_check as check
from tools.autoflash.esphome import COVER

ROOT = Path(__file__).resolve().parents[2]
SHARED = ROOT / "devices/shared-esphome"
METER = re.compile(r"platform: *(cse7766|cse7761|bl0942|bl0937|bl0940|hlw8012|hlw8032|ade7953)")
RELAY = re.compile(r'^  (relay\w*): !include \{file: \.\./shared-esphome/relay\.yaml, vars: \{relay: (\w+), '
                   r'name: "([^"]+)", default: "(true|false)", countdown: "([^"]+)"\}\}$', re.M)
FAN = re.compile(r'^  (fan\w*): !include \{file: \.\./shared-esphome/fan\.yaml, vars: \{fan: (\w+), '
                 r'name: "([^"]+)", countdown: "([^"]+)"\}\}$', re.M)
ENERGY = re.compile(r'^  energy\w*: !include \{file: \.\./shared-esphome/energy-totals\.yaml, '
                    r'vars: \{energy: (\w+), id_end: "(\w*)", name_end: "([^"]*)"\}\}$', re.M)
OVERLOAD = re.compile(r'^  overload\w*: !include \{file: \.\./shared-esphome/overload\.yaml, vars: \{relay: (\w+), '
                      r'id_end: "(\w*)", name_end: "([^"]*)", max: "(\d+)", default: "(\d+)"\}\}$', re.M)
DERIVED = re.compile(r'^  derived\w*: !include \{file: \.\./shared-esphome/derived-power\.yaml, vars: \{voltage: (\w+), '
                     r'current: (\w+), id_end: "(\w*)", name_end: "([^"]*)"\}\}$', re.M)
POWER_READING = re.compile(r'^  power_reading\w*: !include \{file: \.\./shared-esphome/power-reading\.yaml, '
                           r'vars: \{id_end: "(\w*)"\}\}$', re.M)
METER_REPORT = re.compile(r"^  meter_report: !include \.\./shared-esphome/meter-report\.yaml$", re.M)
# A meter that does not measure its relay's own load, so has no overload.
NO_OVERLOAD = {"sonoff-powct": "its clamp measures a circuit of its own"}
# What a shared file holds, which no device's own config may hold again: the
# first of each is in its file as written here. An ota: that only adds what a
# device does as an update begins, as the iFan04's, is its own.
SHARED_ONLY = {
    "base.yaml": (r"^wifi:", r"^ota:(?!\n  - platform: esphome\n    on_begin:\n)", r"^web_server:", r"^captive_portal:", r"^preferences:",
                  r"platform: wifi_signal", r"reboot_timeout", r"action: autoflash_wifi", r"88491487UL",
                  r"platform: sntp", r"set_ap\("),
    "wifi-esp32.yaml": (r"AUTOFLASH-IMPRINT-",),
    "wifi-bk72xx.yaml": (r'ef40_read\("wifi-', r"struct Ef40"),
    "relay.yaml": (r"power-on state", r"restore_mode: RESTORE_", r"name: \"?Countdown"),
    "fan.yaml": (r"restore_mode: NO_RESTORE", r"_saved\)\.state"),
    "latching-relay.yaml": (r"_on_coil",),
    "pull-in-relay.yaml": (r"_pull_in$", r"_hold$"),
    "dry-contact.yaml": (r'name: "Dry contact', r"id: dry_contact"),
    "inching.yaml": (r' inching"', r"_inching_"),
    "inching-store.yaml": (r"id: inching_store$",),
    "inching-packed.yaml": (r' inching"', r"_inching_run"),
    "interlock.yaml": (r'name: "Interlock"', r"set_interlock\("),
    "energy-totals.yaml": (r'name: "(Daily|Monthly|Yearly|Total) energy', r"energy_\w+_wh\) \+=", r'name: "Energy'),
    "power-reading.yaml": (r"id: power_reading",),
    "overload.yaml": (r'name: "Overload', r"overload_threshold"),
    "derived-power.yaml": (r'name: "Apparent power', r'name: "(Reactive power|Power factor)', r"std::sqrt\(s \* s"),
    "meter-report.yaml": (r"^substitutions:", r"^  \w+_report_\w+: "),
}
# What a device's own config holds all the same: how often what is saved with
# no sync() of its own, its energy totals, is written to flash. An ESP8266 has
# one sector for all it saves, erased whole at each write, with the device's
# Sonoff identity in it: at base.yaml's minute a load always on would wear it
# out in some ten weeks (docs/espressif-research.md).
ITS_OWN = {("sonoff-powr2", r"^preferences:"), ("sonoff-pow", r"^preferences:")}

# What stands between a power's handover and its floor, by device: an HLW8012's
# power pulses come so slowly that one more or less in a 2 s reading is past
# the delta, so what is sent is averaged. The overload and the energy take each
# reading, before it.
SENT_AVERAGED = {"sonoff-pow": (
    "        # One pulse more or less in 2 s is 5.2 W, past the delta below: sent as\n"
    "        # the average of the last five readings, 1 W a step. (Of the current it\n"
    "        # is 0.007 A and of the voltage 0.2 V, within theirs: sent as they come.)\n"
    "        - sliding_window_moving_average:\n"
    "            window_size: 5\n"
    "            send_every: 1\n")}


def report_filter(kind: str, indent: int) -> str:
    """The last filters of a reading sent as meter-report.yaml says: for a
    power, 0 under its floor, then at once on a change past its delta, else
    once its interval has passed, and always for a few seconds after a relay
    switches."""
    pad = " " * indent
    # A power under the floor is sent as 0, before the delta and the interval see it.
    floor = (f"{pad}# Under the floor, 0 (devices/shared-esphome/meter-report.yaml).\n"
             f"{pad}- lambda: |-\n"
             f"{pad}    return std::fabs(x) < ${{power_report_floor}} ? 0.0f : x;\n"
             if kind == "power" else "")
    return (floor + f"{pad}- or:\n{pad}    - throttle: ${{meter_report_interval}}\n"
            f"{pad}    - delta: ${{{kind}_report_delta}}\n"
            f"{pad}    - lambda: |-\n"
            f"{pad}        if (millis() - id(meter_switched_at) < ${{meter_switch_window_ms}}) return x;\n"
            f"{pad}        return {{}};\n")


def readings(config: str) -> dict[str, str]:
    """Each voltage, current and power its meter's platform publishes: its id
    and its text."""
    meter = re.search(r"(?ms)^  - platform: (?:cse7766|cse7761|hlw8012)\n(.*?)(?=^  - |^\S|\Z)", config).group(1)
    found = {}
    for part in re.findall(r"(?m)^    \w+:\n(?:      .*\n)*", meter):
        ident = re.search(r"(?m)^      id: ((?:voltage|current|power)\w*)$", part)
        if ident:
            found[ident.group(1)] = part
    return found


def item(config: str, ident: str) -> str:
    """The text of the item whose id is `ident`: from the line it starts on
    (`  - platform: ...`, or its key in a platform) to its last."""
    lines = config.splitlines(keepends=True)
    at = next(n for n, line in enumerate(lines) if re.fullmatch(rf"( +)id: {ident}\n", line))
    indent = len(lines[at]) - len(lines[at].lstrip())

    def inside(line: str) -> bool:
        return not line.strip() or len(line) - len(line.lstrip()) >= indent

    start = at
    while inside(lines[start - 1]):
        start -= 1
    end = at
    while end + 1 < len(lines) and inside(lines[end + 1]):
        end += 1
    return "".join(lines[start - 1:end + 1]).rstrip() + "\n"


# The filter by which a power sensor hands each reading to its power_reading
# (devices/shared-esphome/power-reading.yaml): the one handover the overload, the
# energy and the derived readings all read from.
POWER_HANDOVER = re.compile(r"(?m)^( +)# Each 2 s reading handed over as it comes, sent or not\n"
                            r"\1# \(devices/shared-esphome/power-reading\.yaml\)\.\n"
                            r"\1- lambda: \|-\n\1    id\(power_reading(\w*)\)\.publish_state\(x\);\n\1    return x;\n")


def switches(config: str) -> list[str]:
    """Each item under the top-level switch:, as its text."""
    section = re.search(r"^switch:\n(.*?)(?=^\S|\Z)", config, re.M | re.S)
    return re.split(r"^  - ", section.group(1), flags=re.M)[1:] if section else []


def relays(config: str) -> dict[str, str]:
    """Each switch a person switches, the relays: its id and name."""
    found = {}
    for item in switches(config):
        if "internal: true" in item:
            continue
        ident, name = re.search(r"id: (\w+)", item), re.search(r'^    name: "(.+)"', item, re.M)
        if ident and name and name.group(1).startswith("Relay"):
            found[ident.group(1)] = name.group(1)
    return found


def fans(config: str) -> dict[str, str]:
    """Each fan a config makes, under its top-level fan:: its id and its text."""
    section = re.search(r"^fan:\n(.*?)(?=^\S|\Z)", config, re.M | re.S)
    items = re.split(r"^  - ", section.group(1), flags=re.M)[1:] if section else []
    return {re.search(r"id: (\w+)", item).group(1): item for item in items}


def actions(text: str, trigger: str) -> str:
    """What `trigger` (on_turn_on, on_value...) does, as its text."""
    found = re.search(rf"^    {trigger}:\n((?:      .*\n)*)", text, re.M)
    return found.group(1) if found else ""


def configs() -> dict[str, str]:
    return {path.parent.name: path.read_text(encoding="utf-8") for path in sorted(ROOT.glob("devices/*/esphome.yaml"))}


class SharedTests(unittest.TestCase):
    def test_every_device_has_the_base_and_its_familys_wifi(self):
        self.assertTrue(configs())
        for device, config in configs().items():
            family = "bk72xx" if re.search(r"(?m)^bk72xx:", config) else "esp32"
            with self.subTest(device=device):
                self.assertRegex(config, r"(?m)^  base: !include \.\./shared-esphome/base\.yaml$")
                self.assertRegex(config, rf"(?m)^  wifi: !include \.\./shared-esphome/wifi-{family}\.yaml$")

    def test_no_device_keeps_a_copy_of_what_is_shared(self):
        for device, config in configs().items():
            # A light restores its state itself, in its own config: what is
            # shared of that is a relay's and a fan's.
            config = re.sub(r"(?m)^light:\n(?:[ #].*\n|\n)*",
                            lambda light: re.sub(r"(?m)^    restore_mode: .*\n", "", light.group()), config)
            for shared, patterns in SHARED_ONLY.items():
                for pattern in patterns:
                    with self.subTest(device=device, shared=shared, pattern=pattern):
                        self.assertEqual(bool(re.search(pattern, config, re.M)), (device, pattern) in ITS_OWN)

    def test_what_is_shared_is_in_its_shared_file(self):
        for shared, patterns in SHARED_ONLY.items():
            with self.subTest(shared=shared):
                self.assertRegex((SHARED / shared).read_text(encoding="utf-8"), re.compile(patterns[0], re.M))


class DryContactTests(unittest.TestCase):
    INCLUDE = re.compile(r"^  dry_contact: !include \{file: \.\./shared-esphome/dry-contact\.yaml, "
                         r"vars: \{relay: relay, pin: GPIO(\d+)\}\}$", re.M)

    def test_each_kind_whose_contact_follows_includes_it_on_its_templates_pin_and_no_other_does(self):
        from tools.espressif.emulator import board
        for device, config in configs().items():
            kind = kinds.find(device)
            with self.subTest(device=device):
                found = self.INCLUDE.findall(config)
                self.assertEqual(len(found), int(kind.contact_follows))
                if found:
                    self.assertIn(int(found[0]), board.relay_pins(kind).values())

    def test_a_device_updated_from_a_build_with_the_two_apart_stays_apart(self):
        # Its relay has a state saved and the setting none; a first start has
        # neither, and follows. Its owner may have a heater on each output.
        # Held by the lines' text alone, which no check runs: the emulator
        # check's devices are all converted afresh.
        shared = (SHARED / "dry-contact.yaml").read_text(encoding="utf-8")
        self.assertIn("const bool updated = id(${relay}).get_initial_state().has_value();\n", shared)
        self.assertIn("id(dry_contact_follows).control(id(dry_contact_follows).get_initial_state().value_or(!updated));\n",
                      shared)
        self.assertEqual(shared.count("id(dry_contact_follows).control("), 1)

    def test_the_contact_switched_by_itself_goes_back_to_the_relay_only_while_it_follows(self):
        back = "if (id(dry_contact_follows).state) id(dry_contact).control(id(${relay}).state);\n"
        contact = item((SHARED / "dry-contact.yaml").read_text(encoding="utf-8"), "dry_contact")
        self.assertIn(f"    on_state:\n      - lambda: |-\n          {back}", contact)

    def test_the_contact_follows_before_the_relay_is_put_as_its_power_on_state_says(self):
        def priority(name):
            return int(re.search(r"- priority: (\d+)", (SHARED / name).read_text(encoding="utf-8")).group(1))
        self.assertGreater(priority("dry-contact.yaml"), priority("relay.yaml"))


class InchingTests(unittest.TestCase):
    INCLUDE = re.compile(r'^  inching\w*: !include \{file: \.\./shared-esphome/inching\.yaml, vars: \{relay: (\w+), '
                         r'name: "([^"]+)", held: "([^"]+)"\}\}$', re.M)

    def setUp(self):
        self.shared = (SHARED / "inching.yaml").read_text(encoding="utf-8")

    @staticmethod
    def has_it(kind):
        return bool(kind.inching) and kind.family in ("espressif", "beken")

    def test_each_relay_of_an_esp32_or_beken_kind_whose_sonoff_firmware_keeps_inching_includes_it_and_no_other_does(self):
        # The others have none of it: the tool cannot read theirs, or, on an
        # ESP8266, four words a relay do not fit beside its identity with three.
        with_it = set()
        for device, config in configs().items():
            keeps = self.has_it(kinds.find(device))
            with self.subTest(device=device):
                self.assertEqual({relay: name for relay, name, _ in self.INCLUDE.findall(config)},
                                 relays(config) if keeps else {})
                self.assertEqual(config.count("inching.yaml"), len(relays(config)) if keeps else 0)
            with_it |= {device} if keeps else set()
        # The Orb Socket's Type E, read out only, has no build.
        self.assertEqual(with_it, {kind.key for kind in kinds.EVERY if self.has_it(kind) and kind is not kinds.SONOFF_WS01_TYPE_E})

    def test_a_motors_outputs_have_none(self):
        # Neither may be switched on its own.
        for path in sorted(ROOT.glob("devices/*/esphome-motor.yaml")):
            with self.subTest(path.parent.name):
                self.assertNotIn("inching", path.read_text(encoding="utf-8"))

    def test_a_relay_with_an_overload_names_it_and_any_other_none(self):
        for device, config in configs().items():
            overloads = {relay: f"id(overload_held{end}).state" for relay, end, *_ in OVERLOAD.findall(config)}
            for relay, _, held in self.INCLUDE.findall(config):
                with self.subTest(device=device, relay=relay):
                    self.assertEqual(held, overloads.get(relay, "false"))
        self.assertIn("    id: overload_held${id_end}\n", (SHARED / "overload.yaml").read_text(encoding="utf-8"))

    def test_every_time_a_sonoff_firmware_takes_can_be_set(self):
        number = section(self.shared, "number")
        value = {name: float(re.search(rf"(?m)^    {name}: (\S+)$", number).group(1))
                 for name in ("min_value", "max_value", "step", "initial_value")}
        self.assertEqual(value["max_value"] * 1000, max(form.longest for form in inching.FORMS.values()))
        self.assertEqual((value["min_value"], value["initial_value"]), (0, 0))
        self.assertEqual(inching.STEP % (value["step"] * 1000), 0)
        self.assertEqual((inching.ESPHOME_STEP, inching.ESPHOME_LONGEST), (value["step"] * 1000, value["max_value"] * 1000))
        self.assertIn('    unit_of_measurement: "s"\n', number)

    def test_its_names_and_ways_stay_as_released(self):
        # Home Assistant makes its entities' ids of them, and an owner's
        # automations name those.
        self.assertIn('    name: "${name} inching"\n', section(self.shared, "number"))
        select = section(self.shared, "select")
        self.assertIn('    name: "${name} inching direction"\n', select)
        self.assertIn('    options:\n      - "Turn off"\n      - "Turn on"\n    initial_option: "Turn off"\n', select)

    def test_each_setting_is_kept_and_written_once_it_is_saved_and_starts_the_time(self):
        for part in ("number", "select"):
            text = section(self.shared, part)
            with self.subTest(part):
                self.assertIn("    restore_value: true\n", text)
                self.assertIn("    entity_category: config\n", text)
                steps = [line.strip() for line in actions(text, "on_value").splitlines()
                         if not line.strip().startswith("#")]
                self.assertEqual(steps, ["- script.execute: ${relay}_inching_run", "- delay: 0s",
                                         "- lambda: global_preferences->sync();"])

    def test_every_switch_of_the_relay_starts_the_time_over(self):
        relay = section(self.shared, "switch")
        self.assertIn("  - id: !extend ${relay}\n", relay)
        self.assertEqual(actions(relay, "on_state"), "      - script.execute: ${relay}_inching_run\n")
        self.assertIn("  - id: ${relay}_inching_run\n    mode: restart\n", section(self.shared, "script"))

    def test_only_a_relay_that_would_come_on_by_itself_is_kept_off_by_its_overload(self):
        # One that goes off by itself, switched on again as the overload has
        # just tripped, must still go off.
        script = section(self.shared, "script")
        held = "if (to && ${held}) return false;\n"
        self.assertIn(held, script)
        self.assertEqual(script.count("${held}"), 1)
        self.assertLess(script.index(held), script.index("return id(${relay}_inching).state > 0"))

    def test_a_time_running_ends_as_an_update_begins(self):
        # From the tool or Home Assistant, and through the device's own page.
        updates = section(self.shared, "ota")
        for platform in ("esphome", "web_server"):
            self.assertIn(f"  - platform: {platform}\n    on_begin:\n      - if:\n          condition:\n"
                          "            script.is_running: ${relay}_inching_run\n          then:\n"
                          "            - switch.toggle: ${relay}\n", updates)


def shared(name: str) -> str:
    return (SHARED / name).read_text(encoding="utf-8")


class PackedInchingTests(unittest.TestCase):
    """An ESP8266 device's inching: each relay's time in one saved value."""
    STORE = re.compile(r"^  inching_store: !include \{file: \.\./shared-esphome/inching-store\.yaml, "
                       r"vars: \{type: (\w+)\}\}$", re.M)
    INCLUDE = re.compile(r'^  inching\w*: !include \{file: \.\./shared-esphome/inching-packed\.yaml, vars: \{relay: (\w+), '
                         r'name: "([^"]+)", slot: "(\d)"\}\}$', re.M)

    def test_each_relay_of_an_esp8266_kind_whose_sonoff_firmware_keeps_inching_has_a_slot_and_no_other_does(self):
        for device, config in configs().items():
            kind = kinds.find(device)
            keeps = kind.family == "esp8266" and bool(kind.inching)
            with self.subTest(device):
                found = self.INCLUDE.findall(config)
                self.assertEqual({relay: name for relay, name, _ in found}, relays(config) if keeps else {})
                self.assertEqual([int(slot) for *_, slot in found],
                                 [relay - 1 for relay in inching.relays(kind)] if keeps else [])
                kept = ["uint64_t" if len(found) > 1 else "uint32_t"] if keeps else []
                self.assertEqual(self.STORE.findall(config), kept)
                self.assertEqual(config.count("inching-"), len(found) + len(kept))

    def test_the_slots_leave_interlock_its_bit(self):
        bits = int(re.search(r"0x7FFF\b", shared("inching-packed.yaml")).group(), 16).bit_length()
        self.assertEqual(set(re.findall(r"\((\d+) \* \$\{slot\}\)", shared("inching-packed.yaml"))), {str(bits)})
        most = max(len(self.INCLUDE.findall(config)) for config in configs().values())
        self.assertLessEqual(most * bits, int(re.search(r"inching_store\) >> (\d+);", shared("interlock.yaml")).group(1)))

    def test_every_time_sonoffs_firmware_takes_and_every_tenth_tasmota_has_goes_in_exactly(self):
        # The two lambdas' sums, held to their text: tenths up to 12 s, then half seconds.
        text = shared("inching-packed.yaml")
        self.assertIn("kept = ms <= 12000 ? ms / 100 : 120 + (ms - 12000) / 500;", text)
        self.assertIn("return kept <= 120 ? kept / 10.0f : 12 + (kept - 120) / 2.0f;", text)

        def there_and_back(ms):
            kept = ms // 100 if ms <= 12000 else 120 + (ms - 12000) // 500
            self.assertLessEqual(kept, 0x7FFF)
            return kept * 100 if kept <= 120 else 12000 + (kept - 120) * 500
        longest = max(form.longest for form in inching.FORMS.values() if form.shape)
        for ms in (*range(0, longest + 1, inching.STEP), *range(0, inching.TENTHS * 100 + 1, 100)):
            self.assertEqual(there_and_back(ms), ms)
        most = float(re.search(r"(?m)^    max_value: (\S+)$", text).group(1)) * 1000
        self.assertEqual(there_and_back(int(most)), most)
        self.assertEqual(int(most), 12000 + (0x7FFF - 120) * 500)

    def test_its_name_is_the_esp32s(self):
        self.assertIn('    name: "${name} inching"\n', section(shared("inching-packed.yaml"), "number"))

    def test_the_time_is_known_before_the_relay_is_put_as_its_power_on_state_says(self):
        # Later, the relay's coming on would start no time.
        self.assertGreater(priorities("inching-packed.yaml")[0], priorities("relay.yaml")[0])

    def test_a_setting_is_written_as_it_is_made(self):
        number = section(shared("inching-packed.yaml"), "number")
        steps = re.findall(r"(?m)^      - (?!lambda)(.*)$", number)
        self.assertEqual(steps, ["component.update: ${relay}_inching", "script.execute: inching_store_save",
                                 "script.execute: ${relay}_inching_run"])
        self.assertIn("          inching_store->update();\n          global_preferences->sync();\n",
                      section(shared("inching-store.yaml"), "script"))

    def test_a_time_starts_as_the_relay_comes_on_and_ends_as_an_update_begins(self):
        text = shared("inching-packed.yaml")
        self.assertEqual(actions(section(text, "switch"), "on_state"), "      - script.execute: ${relay}_inching_run\n")
        self.assertIn("  - id: ${relay}_inching_run\n    mode: restart\n", section(text, "script"))
        for platform in ("esphome", "web_server"):
            self.assertIn(f"  - platform: {platform}\n    on_begin:\n      - if:\n          condition:\n"
                          "            script.is_running: ${relay}_inching_run\n          then:\n"
                          "            - switch.turn_off: ${relay}\n", section(text, "ota"))


def priorities(name: str) -> list[int]:
    return [int(found) for found in re.findall(r"- priority: (\d+)", shared(name))]


class InterlockTests(unittest.TestCase):
    INCLUDE = re.compile(r'^  interlock: !include \{file: \.\./shared-esphome/interlock\.yaml, vars: \{group: "([^"]+)"\}\}$', re.M)

    def test_each_kind_whose_sonoff_firmware_has_it_names_every_relay_and_no_other_has_it(self):
        for device, config in configs().items():
            has = kinds.find(device).interlock
            with self.subTest(device):
                every = relays(config)
                self.assertEqual(self.INCLUDE.findall(config),
                                 [", ".join(f"id({relay})" for relay in every)] if has else [])
                self.assertEqual(config.count("interlock"), 2 + 2 * len(every) if has else 0)
                if has:
                    self.assertTrue(all(f"    interlock: [{', '.join(every)}]\n    interlock_wait_time: 50ms\n" in switch
                                        for switch in switches(config)))

    def test_it_is_in_force_before_a_relay_goes_by_its_power_on_state(self):
        self.assertGreater(priorities("interlock.yaml")[0], priorities("relay.yaml")[0])

    def test_all_are_off_until_just_before_the_wait_of_the_one_told_on_last_ends(self):
        # Longer, that one would find another to wait for; shorter, one told on
        # between would come on beside it and then give way.
        text = shared("interlock.yaml")
        self.assertIn("      - delay: 49ms\n", section(text, "script"))
        self.assertIn("set_interlock({${group}, id(interlock_rest)});", text)
        # From whenever any goes off, and again as one is told on meanwhile.
        self.assertIn("if (!on) id(interlock_rest_run).execute();", section(text, "esphome"))
        self.assertIn("each->turn_off();\n      - script.execute: interlock_rest_run\n", section(text, "switch"))

    def test_the_relays_go_off_before_it_is_said_to_be_on(self):
        turn_on = actions(section(shared("interlock.yaml"), "switch"), "turn_on_action")
        self.assertLess(turn_on.index("each->turn_off()"), turn_on.index("id(inching_store) |="))
        self.assertLess(turn_on.index("id(inching_store) |="), turn_on.index("script.execute: interlock_apply"))
        # One restored as a switch would switch interlock off at each start.
        self.assertEqual(shared("interlock.yaml").count("    restore_mode: DISABLED\n"), 2)


class SettingsTests(unittest.TestCase):
    def test_each_setting_an_owner_makes_is_written_to_flash_as_it_is_made(self):
        # Left to the next flash_write_interval, one is lost with the power cut
        # up to a minute after, its owner having been shown it taken: an
        # overload's threshold came back as the one before. A number or select
        # saves its value once on_value has run, so its write waits for the
        # next loop; a switch has saved its own before on_turn_on and
        # on_turn_off run.
        sync = "- lambda: global_preferences->sync();"
        seen = set()
        for path in sorted([*SHARED.glob("*.yaml"), *ROOT.glob("devices/*/esphome*.yaml")]):
            config = path.read_text(encoding="utf-8")
            for part in ("number", "select", "switch"):
                for text in re.split(r"(?m)^  - ", section(config, part))[1:]:
                    kept = r"(?m)^    restore_mode: RESTORE_" if part == "switch" else r"(?m)^    restore_value: true$"
                    if not re.search(kept, text):
                        continue
                    name = re.search(r"(?m)^    id: (\S+)$|^id: (\S+)$", text)
                    seen.add((path.name, name.group(1) or name.group(2)))
                    with self.subTest(file=path.relative_to(ROOT).as_posix(), setting=name.group()):
                        if part == "switch":
                            for trigger in ("on_turn_on", "on_turn_off"):
                                self.assertIn(sync, actions(text, trigger))
                        else:
                            steps = [line.strip() for line in actions(text, "on_value").splitlines()]
                            self.assertEqual(steps[-2:], ["- delay: 0s", sync])
        self.assertLessEqual({("overload.yaml", "overload_threshold${id_end}"), ("relay.yaml", "${relay}_power_on"),
                              ("inching.yaml", "${relay}_inching"), ("esphome-motor.yaml", "open_duration"),
                              ("esphome-motor.yaml", "reverse_direction")}, seen)


class LatchingRelayTests(unittest.TestCase):
    INCLUDE = "  latching_relay: !include {{file: ../shared-esphome/latching-relay.yaml, " \
              "vars: {{relay: relay, on_pin: GPIO{on}, off_pin: GPIO{off}}}}}\n"

    def test_each_is_pulsed_by_it_on_its_templates_pins_and_by_nothing_else(self):
        from tools.espressif.emulator import board
        latching = {}
        for device, config in configs().items():
            pins = board.relay_pins(kinds.find(device))
            with self.subTest(device=device):
                self.assertEqual("latching-relay.yaml" in config, "on" in pins)
            if "on" in pins:
                latching[device] = config, pins
        self.assertEqual(set(latching), {kinds.SONOFF_TH_ELITE.key, kinds.SONOFF_POW_ELITE_20A.key})
        for device, (config, pins) in latching.items():
            with self.subTest(device=device):
                self.assertEqual(config.count(self.INCLUDE.format(on=pins["on"], off=pins["off"])), 1)
                relay = item(config, "relay")
                for way, on in (("on", "true"), ("off", "false")):
                    self.assertIn(f"- script.execute: {{id: relay_pulse, turn_on: {on}}}\n",
                                  actions(relay, f"turn_{way}_action"))
                    self.assertNotRegex(section(config, "switch") + section(config, "output"), rf"GPIO{pins[way]}\b")

    def test_a_pulse_is_begun_and_ended_in_one_call(self):
        # Ended by a delay action, on ESPHome's loop, one an update came
        # between was held until the update ended: a coil on for minutes.
        shared = (SHARED / "latching-relay.yaml").read_text(encoding="utf-8")
        code = [line.strip() for line in section(shared, "script").split("- lambda: |-\n")[1].splitlines()
                if not line.strip().startswith("//")]
        self.assertEqual(code, ["id(${relay}_on_coil).turn_off();", "id(${relay}_off_coil).turn_off();",
                                "auto *coil = turn_on ? id(${relay}_on_coil) : id(${relay}_off_coil);",
                                "coil->turn_on();", "delay(75);", "coil->turn_off();"])
        self.assertNotIn("- delay:", shared)
        page = (ROOT / kinds.SONOFF_TH_ELITE.folder / "README.md").read_text(encoding="utf-8")
        self.assertIn("pulses for 75 ms, ", page)
        self.assertIn("ends, 75 ms after it began", page)
        page = (ROOT / kinds.SONOFF_POW_ELITE_20A.folder / "README.md").read_text(encoding="utf-8")
        self.assertIn("pulses for 75 ms too,", page)


class PullInRelayTests(unittest.TestCase):
    INCLUDE = "  pull_in_relay: !include {{file: ../shared-esphome/pull-in-relay.yaml, " \
              "vars: {{relay: relay, pull_in_pin: P{pull_in}, hold_pin: P{hold}}}}}\n"

    def test_each_relay_two_pins_drive_is_switched_by_it_on_its_boards_pins_and_by_nothing_else(self):
        from tools.beken.emulator import board
        two_pins = {kind: wiring for kind, wiring in board.WIRING.items() if wiring.pull_in}
        self.assertEqual(set(two_pins), {kinds.SONOFF_BASIC_1GS.key})
        for device, config in configs().items():
            wiring = two_pins.get(device)
            with self.subTest(device=device):
                self.assertEqual("pull-in-relay.yaml" in config, wiring is not None)
                if wiring is None:
                    continue
                self.assertEqual(config.count(self.INCLUDE.format(pull_in=wiring.pull_in, hold=wiring.relay)), 1)
                relay = next(text for text in switches(config) if text.startswith("id: relay\n"))
                # Not an output's switch, which switches itself off as it is set up, before relay.yaml's choice.
                self.assertIn("    platform: template\n", relay)
                for way, on in (("on", "true"), ("off", "false")):
                    self.assertEqual(actions(relay, f"turn_{way}_action"),
                                     f"      - script.execute: {{id: relay_coil, turn_on: {on}}}\n")
                self.assertNotRegex(config[config.index("\nswitch:\n"):], rf"(?m)^[^#]*\bP({wiring.pull_in}|{wiring.relay})\b")

    def test_its_steps_are_sonoffs_taken_in_one_call_that_ends_with_the_pull_in_pin_off(self):
        # With a delay action, an update that came between held the pull-in pin on until it ended.
        shared = (SHARED / "pull-in-relay.yaml").read_text(encoding="utf-8")
        code = [line.strip() for line in section(shared, "script").split("- lambda: |-\n")[1].splitlines()
                if not line.strip().startswith("//")]
        self.assertEqual(code, ["static bool on = false;", "if (turn_on == on) return;", "on = turn_on;", "if (!turn_on) {",
                                "id(${relay}_pull_in).turn_off();", "id(${relay}_hold).turn_off();", "return;", "}",
                                "id(${relay}_pull_in).turn_on();", "delay_microseconds_safe(30000);",
                                "id(${relay}_hold).turn_on();", "delay_microseconds_safe(30000);",
                                "id(${relay}_pull_in).turn_off();"])
        self.assertNotIn("- delay:", shared)
        self.assertEqual(shared.count("- script.execute"), 0)

    def test_its_step_is_openbekens(self):
        header = (ROOT / "tools/beken/openbeken/autoflash_relay.h").read_text(encoding="utf-8")
        step = int(re.search(r"#define AUTOFLASH_RELAY_STEP_MS (\d+)\n", header).group(1))
        self.assertIn(f"delay_microseconds_safe({step * 1000});", (SHARED / "pull-in-relay.yaml").read_text(encoding="utf-8"))


class RelayTests(unittest.TestCase):
    def test_every_relay_has_its_own_settings(self):
        for device, config in configs().items():
            included = {relay: name for _, relay, name, _, _ in RELAY.findall(config)}
            with self.subTest(device=device):
                self.assertEqual(bool(relays(config)), kinds.find(device).has_relay)
                self.assertEqual(included, relays(config))

    def test_a_device_with_no_relay_includes_none_of_a_relays_settings(self):
        without = {device: config for device, config in configs().items() if not kinds.find(device).has_relay}
        self.assertTrue(without)
        for device, config in without.items():
            with self.subTest(device=device):
                self.assertNotIn("relay.yaml,", config)
                self.assertNotIn("relay.yaml\n", config)

    def test_each_relays_countdown_has_a_name_of_its_own(self):
        # Countdown, as the S60's and S61's first had it, then Countdown 2...
        for device, config in configs().items():
            names = [countdown for *_, countdown in RELAY.findall(config)]
            with self.subTest(device=device):
                self.assertEqual(names, ["Countdown", *(f"Countdown {n}" for n in range(2, len(names) + 1))][:len(names)])

    def test_no_relay_restores_itself_before_its_choice_is_known(self):
        # Restored at setup, a relay set to "Off" would be on until on_boot.
        for device, config in configs().items():
            for item in switches(config):
                if re.search(r"id: (\w+)", item).group(1) in relays(config):
                    with self.subTest(device=device, switch=item.split("\n", 1)[0]):
                        self.assertNotIn("restore_mode:", item)

    def test_a_device_first_started_is_as_it_was_before_the_power_on_state(self):
        # On, as before, where the stock firmware's relay comes on; off elsewhere.
        on = {device for device, config in configs().items() if 'default: "true"' in config}
        # The iFan02's light, as its second chip's own start has it, and the iFan04's, as Sonoff's firmware does.
        self.assertEqual(on, {"sonoff-s60", "sonoff-s61", "sonoff-basic-1gs", "sonoff-ws01tpf-e", "sonoff-ifan02",
                              "sonoff-ifan04"})

    def test_the_relay_is_set_up_doing_nothing_and_written_as_it_switches(self):
        shared = (SHARED / "relay.yaml").read_text(encoding="utf-8")
        item = switches(shared)[0]
        self.assertIn("id: !extend ${relay}", item)
        self.assertIn("    restore_mode: DISABLED\n", item)
        for trigger in ("on_turn_on", "on_turn_off"):
            self.assertIn("- lambda: global_preferences->sync();", actions(item, trigger), trigger)

    def test_the_choice_is_saved_and_written_once_the_select_has_saved_it(self):
        shared = (SHARED / "relay.yaml").read_text(encoding="utf-8")
        select = shared[shared.index("\nselect:\n"):shared.index("\nnumber:\n")]
        self.assertIn("    restore_value: true\n", select)
        self.assertEqual(actions(select, "on_value"), "      # The select saves its choice once on_value has run, "
                         "so the write waits\n      # for the next loop.\n      - delay: 0s\n"
                         "      - lambda: global_preferences->sync();\n")

    def test_the_choice_is_applied_after_the_relay_and_select_are_set_up(self):
        shared = (SHARED / "relay.yaml").read_text(encoding="utf-8")
        # setup_priority::HARDWARE is 800, a template switch's 798, the meter's
        # (DATA) 600.
        self.assertIn("    - priority: 700\n", shared)
        for option in ("Off", "On", "Last state"):
            self.assertIn(f'      - "{option}"\n', shared)
        self.assertIn('initial_option: "Last state"', shared)
        self.assertIn("get_initial_state().value_or(${default})", shared)


class FanTests(unittest.TestCase):
    """A fan's own settings (fan.yaml): as a relay's are, its power-on state
    and its countdown, with what it was saved as it changes."""

    def shared(self) -> str:
        return (SHARED / "fan.yaml").read_text(encoding="utf-8")

    def test_every_fan_has_its_own_settings_and_restores_nothing_itself(self):
        # Restored at setup, a fan set to "Off" would run until on_boot.
        for device, config in configs().items():
            included = {fan: name for _, fan, name, _ in FAN.findall(config)}
            with self.subTest(device=device):
                self.assertEqual(set(included), set(fans(config)))
                for item in fans(config).values():
                    self.assertNotIn("restore_mode:", item)

    def test_its_choices_and_its_first_start_are_a_relays(self):
        relay = (SHARED / "relay.yaml").read_text(encoding="utf-8")
        shared = self.shared()
        options = re.search(r"(?m)^    options:\n((?:      - .*\n)+)", relay).group(1)
        self.assertIn(options, shared)
        self.assertIn('initial_option: "Last state"', shared)
        self.assertIn("    restore_value: true\n", shared[shared.index("\nselect:\n"):shared.index("\nnumber:\n")])
        # Off on a first start: nothing saved reads as 0.
        self.assertIn("bool on = saved > 0;", shared)

    def test_it_restores_nothing_itself_and_is_saved_as_it_changes(self):
        shared = self.shared()
        self.assertRegex(shared, r"(?m)^  - id: !extend \$\{fan\}\n    restore_mode: NO_RESTORE\n")
        self.assertIn("id: ${fan}_saved", actions(shared[shared.index("\nfan:\n"):], "on_state"))
        saved = item(shared[shared.index("\nnumber:\n"):], r"\$\{fan\}_saved")
        for line in ("    internal: true\n", "    restore_value: true\n",
                     "      - delay: 0s\n      - lambda: global_preferences->sync();\n"):
            self.assertIn(line, saved)

    def test_it_is_saved_as_its_speed_negative_once_off(self):
        # So "Last state" finds a fan that was off off, and one that ran at
        # its speed: on_boot takes it as on only where the number is above 0.
        shared = self.shared()
        self.assertEqual(actions(shared[shared.index("\nfan:\n"):], "on_state"),
                         "      - number.set:\n          id: ${fan}_saved\n"
                         "          value: !lambda 'return (id(${fan}).state ? 1 : -1) * id(${fan}).speed;'\n")
        self.assertIn("bool on = saved > 0;", shared)
        self.assertIn("call.set_speed(std::abs(saved));", shared)

    def test_the_choice_is_applied_after_the_fan_is_set_up_and_before_wifi(self):
        # A fan takes its speeds as it is set up (setup_priority::DATA, 600):
        # set before then, it would have none. Wi-Fi is 250.
        priority = int(re.search(r"(?m)^    - priority: (\d+)$", self.shared()).group(1))
        self.assertLess(priority, 600)
        self.assertGreater(priority, 250)

    def test_its_countdown_toggles_it(self):
        self.assertIn("      - fan.toggle: ${fan}\n", self.shared())


class MeterTests(unittest.TestCase):
    def meters(self):
        found = {device: config for device, config in configs().items() if METER.search(config)}
        self.assertEqual(set(found), {"sonoff-s60", "sonoff-s61", "sonoff-pow-elite", "sonoff-pow-elite-20a",
                                      "sonoff-powr316", "sonoff-powct", "sonoff-dualr3", "sonoff-ws01tpf-e",
                                      "sonoff-powr2", "sonoff-pow"})
        return found

    def builds(self):
        """Every config that has a meter: each device's, and the Dual R3's motor build."""
        motor_build = (ROOT / "devices/sonoff-dualr3/esphome-motor.yaml").read_text(encoding="utf-8")
        return {**self.meters(), "sonoff-dualr3 motor": motor_build}

    def test_every_meter_channel_has_its_energy_totals_its_power_reading_and_its_overload(self):
        for device, config in self.builds().items():
            energy = [key for _, key, _ in ENERGY.findall(config)]
            reading = POWER_READING.findall(config)
            overload = [key for _, key, *_ in OVERLOAD.findall(config)]
            with self.subTest(device=device):
                self.assertTrue(energy)
                self.assertEqual(reading, energy)
                self.assertEqual(overload, [] if device in NO_OVERLOAD or "motor" in device else energy)

    def test_every_meter_includes_how_often_its_readings_are_sent_once(self):
        motor_build = (ROOT / "devices/sonoff-dualr3/esphome-motor.yaml").read_text(encoding="utf-8")
        for device, config in [*configs().items(), ("sonoff-dualr3 motor", motor_build)]:
            with self.subTest(device=device):
                self.assertEqual(len(METER_REPORT.findall(config)), 1 if ENERGY.search(config) else 0)

    def test_an_esp8266s_totals_are_written_each_hour_and_any_others_as_the_base_says(self):
        for device, config in self.builds().items():
            kind = kinds.find(device.split(" ")[0])
            with self.subTest(device=device):
                self.assertEqual(re.findall(r"(?m)^preferences:\n((?:  .*\n)*)", config),
                                 ["  flash_write_interval: 1h\n"] if kind.family == "esp8266" else [])

    def test_every_meter_is_read_every_2_s(self):
        # Every device alike, at the one rate every meter here manages: a
        # CSE7766, which gives twenty readings a second, as an average over
        # 2 s, its energy the reading every 2 s; any other asked every 2 s.
        motor_build = (ROOT / "devices/sonoff-dualr3/esphome-motor.yaml").read_text(encoding="utf-8")
        for device, config in [*self.meters().items(), ("sonoff-dualr3 motor", motor_build)]:
            meter = re.search(r"(?ms)^  - platform: (cse7766|cse7761|hlw8012)\n(.*?)(?=^  - |^\S|\Z)", config)
            with self.subTest(device=device):
                if meter.group(1) == "cse7766":
                    self.assertNotIn("update_interval", meter.group(2))
                    for reading in ("voltage", "current", "power"):
                        part = re.search(rf"(?ms)^    {reading}:\n(.*?)(?=^    \w|\Z)", meter.group(2)).group(1)
                        self.assertEqual(re.findall(r"- throttle_average: (\S+)", part), ["2s"], reading)
                    energy = re.search(r"(?ms)^    energy:\n(.*?)(?=^    \w|\Z)", meter.group(2)).group(1)
                    self.assertTrue(energy.rstrip().endswith("\n        - throttle: 2s"), energy)
                else:
                    self.assertEqual(re.findall(r"(?m)^    update_interval: (\S+)$", meter.group(2)), ["2s"])
                    self.assertNotIn("throttle_average", meter.group(2))

    def test_its_defaults_are_60_s_the_deltas_5_w_0_02_a_2_v_the_floor_3_w_and_the_energy_every_minute(self):
        # 60s: a throttle passes a reading once the interval has passed since
        # the last, and a 2 s reading can come a little early, so one every 60
        # or 62 s. The deltas are past what a steady load's readings wander
        # and under a load switching (5 W, 0.02 A, 2 V), so it is sent at
        # once. 1s and "1e9" give back every 2 s reading.
        shared = (SHARED / "meter-report.yaml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(?m)^  (\w+): (.+)$", shared),
                         [("meter_report_interval", "60s"), ("power_report_delta", '"5"'),
                          ("power_report_floor", '"3"'), ("current_report_delta", '"0.02"'), ("voltage_report_delta", '"2"'),
                          ("energy_report_interval", "60s"), ("meter_switch_window_ms", '"12000"')])

    def test_the_window_after_a_switch_is_12_s_and_its_time_a_uint32_from_0(self):
        # A 2 s average with the switch in it, its timer up to a second off:
        # 3 s; the next whole one 2 s on: 5 s; an S61's voltage and current,
        # new every 8 s, the first after a switch skipped: up to 10 s. 12 s.
        shared = (SHARED / "meter-report.yaml").read_text(encoding="utf-8")
        self.assertRegex(shared, r'(?m)^  meter_switch_window_ms: "12000"$')
        self.assertRegex(shared, r"(?ms)^globals:\n(  #.*\n)*  - id: meter_switched_at\n    type: uint32_t\n"
                                 r'    initial_value: "0"\n')

    def test_every_relay_of_a_meter_device_notes_when_it_switches(self):
        # Set on every state the relay takes, from the device's own switch,
        # which a device with no meter has no use for; the motor build's
        # outputs too, whose motor draws what the cover is moving.
        motor_build = (ROOT / "devices/sonoff-dualr3/esphome-motor.yaml").read_text(encoding="utf-8")
        for device, config in [*self.meters().items(), ("sonoff-dualr3 motor", motor_build)]:
            found = [text for text in switches(config) if re.search(r"id: relay(_2)?\n", text)]
            with self.subTest(device=device):
                self.assertEqual(len(found), 2 if device.startswith("sonoff-dualr3") else 1)
                for text in found:
                    self.assertIn("    on_state:\n      - lambda: id(meter_switched_at) = millis();\n", text)
        for device, config in configs().items():
            if device not in self.meters():
                included = re.findall(r"\.\./shared-esphome/([\w.-]+)", config)
                with self.subTest(device=device):
                    self.assertNotIn("meter_switched_at", config)
                    for name in included:
                        self.assertNotIn("meter_switched_at", (SHARED / name).read_text(encoding="utf-8"), name)

    def test_every_reading_is_sent_as_meter_report_says_last(self):
        # Last, after any calibration and the CSE7766's average over 2 s.
        expected = {"sonoff-s60": 3, "sonoff-s61": 3, "sonoff-pow-elite": 3, "sonoff-pow-elite-20a": 3,
                    "sonoff-powr316": 3, "sonoff-powct": 3, "sonoff-dualr3": 5, "sonoff-dualr3 motor": 5,
                    "sonoff-ws01tpf-e": 3, "sonoff-powr2": 3, "sonoff-pow": 3}
        for device, config in self.builds().items():
            found = readings(config)
            with self.subTest(device=device):
                self.assertEqual(len(found), expected[device])
            for ident, part in found.items():
                with self.subTest(device=device, reading=ident):
                    self.assertTrue(part.endswith(report_filter(re.match(r"[a-z]+", ident).group(), 8)), part)

    def test_the_floor_comes_after_the_handover_and_just_before_the_reporting_filter(self):
        # The overload, the energy and the derived readings take the real
        # reading, from power_reading, so a small load still counts; the floor
        # is the filter just before the `or`, which sees the floored value.
        for device, config in self.builds().items():
            for ident, part in readings(config).items():
                if not ident.startswith("power"):
                    continue
                with self.subTest(device=device, reading=ident):
                    self.assertEqual(part.count("power_report_floor"), 1)
                    handover = POWER_HANDOVER.search(part)
                    self.assertTrue(handover)
                    self.assertEqual(handover.group(2), ident[len("power"):])
                    self.assertTrue(part.endswith(handover.group(0) + SENT_AVERAGED.get(device, "")
                                                  + report_filter("power", 8)), part)
                    # After every other handover and any average.
                    for earlier in ("derived_frame", "throttle_average"):
                        if earlier in part:
                            self.assertLess(part.index(earlier), handover.start(), earlier)

    def test_the_floor_is_not_applied_to_a_current_or_voltage(self):
        for device, config in self.builds().items():
            for ident, part in readings(config).items():
                if not ident.startswith("power"):
                    with self.subTest(device=device, reading=ident):
                        self.assertNotIn("power_report_floor", part)

    def test_the_derived_readings_are_sent_as_meter_report_says(self):
        shared = (SHARED / "derived-power.yaml").read_text(encoding="utf-8")
        for name in ("Apparent power", "Reactive power"):
            item = shared[shared.index(f'    name: "{name}'):]
            item = item[:item.index("\n  - ") + 1]
            self.assertTrue(item.endswith("    filters:\n" + report_filter("power", 6)), name)
        item = shared[shared.index('    name: "Power factor'):shared.index("\ninterval:")]
        self.assertTrue(item.rstrip().endswith("    filters:\n      - throttle_average: ${meter_report_interval}"))

    def test_the_energy_is_sent_as_meter_report_says(self):
        shared = (SHARED / "energy-totals.yaml").read_text(encoding="utf-8")
        self.assertEqual(shared.count("    update_interval: ${energy_report_interval}\n"), 4)
        self.assertNotRegex(shared, r"update_interval: \d")
        self.assertIn('  - platform: copy\n    name: "Energy${name_end}"\n    id: energy_sent${id_end}\n'
                      "    source_id: ${energy}\n    filters:\n      - throttle: ${energy_report_interval}\n", shared)

    def test_a_meters_own_energy_is_counted_whole_and_sent_by_its_totals_under_its_old_name(self):
        # Sent itself, held back, the totals would lose what it counted since
        # the last one sent at each restart. Its copy in energy-totals.yaml is
        # sent as "Energy", "Energy 1", "Energy 2", as it was itself, so Home
        # Assistant keeps its entity and history.
        motor_build = (ROOT / "devices/sonoff-dualr3/esphome-motor.yaml").read_text(encoding="utf-8")
        for device, config in [*self.meters().items(), ("sonoff-dualr3 motor", motor_build)]:
            for energy, _, suffix in ENERGY.findall(config):
                own = item(config, energy)
                with self.subTest(device=device, energy=energy):
                    self.assertNotIn("name:", own)
                    self.assertNotIn("internal: false", own)
                    self.assertIn(suffix, ("", " 1", " 2"))
                    # Read every 2 s, as the meter's other readings: a
                    # CSE7766's, which it gives twenty times a second, held to
                    # one every 2 s; another meter's, asked every 2 s, and an
                    # integration's, of the power, held to none.
                    if "platform: integration" in own:
                        self.assertNotIn("filters:", own)
                    elif "platform: cse7766" in config:
                        self.assertTrue(own.endswith("        - throttle: 2s\n"), own)
                    else:
                        self.assertNotIn("throttle", own)
        shared = (SHARED / "energy-totals.yaml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(?m)^    source_id: (.+)$", shared), ["${energy}", "${energy}"])

    def test_an_integrated_energy_adds_up_every_reading_of_its_power_handed_over_before_the_filter_that_holds_back(self):
        # The POWCT's and Dual R3's (both builds): the integration's source is
        # an internal template sensor that the power's filters publish each
        # reading to, in a lambda just before the or filter, so slowing the
        # reports does not blur the energy.
        found = 0
        for device, config in self.builds().items():
            for energy, _, _suffix in ENERGY.findall(config):
                own = item(config, energy)
                if "platform: integration" not in own:
                    continue
                found += 1
                with self.subTest(device=device, energy=energy):
                    source = re.search(r"(?m)^    sensor: (\w+)$", own).group(1)
                    self.assertRegex(source, r"^power_reading\w*$")
                    # Declared once, in the shared file, not again in the config.
                    self.assertNotRegex(config, rf"(?m)^ +id: {source}$")
                    power = item(config, "power" + source[len("power_reading"):])
                    self.assertEqual(POWER_HANDOVER.search(power).group(2), source[len("power_reading"):])
        self.assertEqual(found, 5)

    def test_a_channels_ids_and_names_end_alike(self):
        # "" and "" for one channel; "_1" and " 1" for the first of two.
        for device, config in self.meters().items():
            for energy, key, suffix in ENERGY.findall(config):
                with self.subTest(device=device, energy=energy):
                    self.assertEqual(key.replace("_", " "), suffix)
                    self.assertTrue(energy.endswith(key))
                    self.assertRegex(config, rf"(?m)^\s+id: {energy}$")

    def test_each_overload_switches_off_its_own_relay(self):
        for device, config in self.meters().items():
            for relay, _, _, most, default in OVERLOAD.findall(config):
                with self.subTest(device=device, relay=relay):
                    self.assertIn(relay, relays(config))
                    self.assertLessEqual(int(default), int(most))

    def test_the_overload_the_energy_and_the_derived_readings_all_read_the_real_power_not_the_power_sent(self):
        # Not the power as sent: with a delta set, a slow rise past the
        # threshold would wait up to a whole interval, and the floor sends a
        # small load as 0, which would zero its energy and its power factor.
        overload = (SHARED / "overload.yaml").read_text(encoding="utf-8")
        self.assertEqual(overload.count("id(power_reading${id_end}).state > id(overload_threshold${id_end}).state"), 2)
        self.assertNotIn("overload_power", overload)
        derived = (SHARED / "derived-power.yaml").read_text(encoding="utf-8")
        self.assertIn("p = id(power_reading${id_end}).state;", derived)
        for shared in (overload, derived):
            self.assertNotIn("${power}", shared)
        for device, config in self.builds().items():
            with self.subTest(device=device):
                self.assertNotIn("overload_power", config)
                # One handover for each channel, to its own power_reading.
                self.assertEqual(sorted(key for _, key in POWER_HANDOVER.findall(config)),
                                 sorted(key for _, key, _ in ENERGY.findall(config)))
                # The screen alone reads the power as sent.
                for line in re.findall(r"(?m)^.*id\(power\w*\)\.state.*$", config):
                    self.assertIn("it.printf", line)

    def test_every_meter_channel_has_its_derived_readings(self):
        # Of every channel with energy totals, the POWCT's clamp too: its
        # voltage, current and power are of the one circuit.
        for device, config in self.meters().items():
            derived = [(key, suffix) for *_, key, suffix in DERIVED.findall(config)]
            with self.subTest(device=device):
                self.assertEqual(derived, [(key, suffix) for _, key, suffix in ENERGY.findall(config)])
                for voltage, current, key, _ in DERIVED.findall(config):
                    for source in (voltage, current):
                        self.assertRegex(config, rf"(?m)^\s+id: {source}$")
                    self.assertTrue(current.endswith(key))

    def test_a_meter_averaged_on_timers_of_its_own_hands_each_reading_over(self):
        # A CSE7766's voltage, current and power each average over 2 s from a
        # moment of their own: worked out from the averages, a load changing
        # within them reads as reactive.
        for device, config in self.meters().items():
            if "platform: cse7766" in config:
                with self.subTest(device=device):
                    meter = re.search(r"(?ms)^  - platform: cse7766\n(.*?)(?=^  - |^\S|\Z)", config).group(1)
                    for reading, hands in (("voltage", "id(derived_frame)[0] ="), ("power", "id(derived_frame)[1] ="),
                                           ("current", "id(derived_reading).execute(")):
                        part = re.search(rf"(?ms)^    {reading}:\n(.*?)(?=^    \w|\Z)", meter).group(1)
                        self.assertIn(hands, part, reading)
                        self.assertLess(part.index(hands), part.index("throttle_average"), reading)

    def test_the_derived_readings_are_not_the_meters_own(self):
        # A CSE7766's own come from its raw readings, and log each impossible
        # one: many a second under a resistive load.
        for device, config in self.meters().items():
            with self.subTest(device=device):
                self.assertNotRegex(config, r"(?m)^    (apparent_power|reactive_power|power_factor)\w*:")

    def test_a_resistive_load_has_no_reactive_power_within_the_meters_accuracy(self):
        # sqrt(S^2 - P^2) turns the meter's 1% between P and V*I on a heater
        # into up to 15% of S: it read 0-148 var on a 1 kW radiator.
        shared = (SHARED / "derived-power.yaml").read_text(encoding="utf-8")
        self.assertIn("publish_state(s - a > 0.015f * s ? std::sqrt(s * s - a * a) : 0.0f);", shared)

    def test_a_load_switching_gives_no_reactive_power(self):
        # A 2 kW radiator's thermostat switching read up to 1782 var and a power
        # factor of 0.66 for a second or three: the meter's power follows its
        # current behind. Only 2 s of readings like the 2 s before give them.
        shared = (SHARED / "derived-power.yaml").read_text(encoding="utf-8")
        derived = shared[shared.index("id(apparent_power${id_end}).publish_state(s);"):]
        self.assertLess(derived.index("if (!steady) return;"), derived.index("id(reactive_power${id_end})"))
        self.assertLess(derived.index("if (!steady) return;"), derived.index("id(power_factor${id_end})"))

    def test_the_derived_readings_are_worked_out_every_2_s_and_skip_a_reading_already_worked_out(self):
        # Every 2 s, as every meter is read: more often, a meter that does not
        # hand its readings over would have the same ones worked out again,
        # the second taken as steady with the first.
        shared = (SHARED / "derived-power.yaml").read_text(encoding="utf-8")
        self.assertEqual(re.findall(r"(?m)^  - interval: (\S+)$", shared), ["2s"])
        taken = shared[shared.index("} else {"):shared.index("s = std::max(0.0f, v * i);")]
        self.assertIn("if (v == last_v && i == last_i && p == last_read_p) return;", taken)

    def test_the_s60s_derived_readings_keep_their_names(self):
        # Home Assistant keeps their history by name.
        shared = (SHARED / "derived-power.yaml").read_text(encoding="utf-8")
        for name in ("Apparent power", "Reactive power", "Power factor"):
            self.assertIn(f'    name: "{name}${{name_end}}"\n', shared)
        self.assertIn('vars: {voltage: voltage, current: current, id_end: "", name_end: ""}',
                      configs()["sonoff-s60"])

    def test_a_total_is_added_to_by_each_rise_of_its_energy_and_starts_again_by_the_date(self):
        shared = (SHARED / "energy-totals.yaml").read_text(encoding="utf-8")
        self.assertIn("    source_id: ${energy}\n", shared)
        self.assertIn("double wh = x >= last ? x - last : x;", shared)
        self.assertIn("if (counted == today) return;", shared)

    def test_the_s60s_totals_keep_the_ids_they_were_restored_by(self):
        # Their restored values are found by id: renamed, the totals start again.
        shared = (SHARED / "energy-totals.yaml").read_text(encoding="utf-8")
        for period in ("daily", "monthly", "yearly", "total"):
            self.assertIn(f"  - id: energy_{period}_wh${{id_end}}\n", shared)
        self.assertIn('vars: {energy: energy, id_end: "", name_end: ""}', configs()["sonoff-s60"])


def section(config: str, name: str) -> str:
    """A top-level section of a config (uart:, sensor: ...), as its text."""
    found = re.search(rf"^{name}:\n(.*?)(?=^\S|\Z)", config, re.M | re.S)
    return found.group(1) if found else ""


class MotorBuildTests(unittest.TestCase):
    """The Dual R3's build for a motor (esphome-motor.yaml): its own config, so
    that a config people copy stays one file, held here to esphome.yaml's
    board, with what is shared included as there - but no relay's settings,
    as neither output may come on at a start or on its own."""

    def setUp(self):
        self.relays = (ROOT / "devices/sonoff-dualr3/esphome.yaml").read_text(encoding="utf-8")
        self.motor = (ROOT / "devices/sonoff-dualr3/esphome-motor.yaml").read_text(encoding="utf-8")

    def test_its_board_is_the_relay_builds(self):
        for name in ("esp32", "logger", "uart", "status_led", "sensor"):
            with self.subTest(name):
                self.assertTrue(section(self.relays, name))
                self.assertEqual(section(self.motor, name).strip(), section(self.relays, name).strip())
        pins = re.compile(r"^      number: (GPIO\d+)$|^    pin: (GPIO\d+)$", re.M)
        for name in ("switch", "binary_sensor"):
            with self.subTest(name):
                self.assertEqual(pins.findall(section(self.motor, name)), pins.findall(section(self.relays, name)))
        # The pins Tasmota held through its restart, released alike.
        self.assertIn(self.relays[self.relays.index("gpio_hold_dis"):self.relays.index("# Adopting")].strip(),
                      self.motor)

    def test_it_is_the_same_device_and_release(self):
        for field in (r"^  comment: (.+)$", r"^    name: (liberator\.\S+)$", r'^    version: "(.+)"$'):
            self.assertEqual(re.search(field, self.motor, re.M).group(1), re.search(field, self.relays, re.M).group(1))
        self.assertIn("devices/sonoff-dualr3/esphome-motor.yaml@", self.motor)

    def test_what_is_shared_is_included_as_in_the_relay_build_but_a_relays_settings(self):
        for pattern in (ENERGY, POWER_READING, DERIVED):
            self.assertEqual(pattern.findall(self.motor), pattern.findall(self.relays))
        self.assertRegex(self.motor, r"(?m)^  base: !include \.\./shared-esphome/base\.yaml$")
        self.assertRegex(self.motor, r"(?m)^  wifi: !include \.\./shared-esphome/wifi-esp32\.yaml$")
        self.assertEqual(RELAY.findall(self.motor), [])
        self.assertEqual(OVERLOAD.findall(self.motor), [])
        # The direction and the wall switches' way round are settings, restored
        # as such; the outputs are not.
        settings = self.motor
        for item in switches(self.motor):
            if re.search(r"id: (reverse_direction|swap_wall_switches)\n", item):
                settings = settings.replace(item, "")
        # What its motor does as an update begins, beside base.yaml's update
        # service, whose own settings stay there.
        updates = section(self.motor, "ota")
        self.assertEqual(set(re.findall(r"^    (\w+):", updates, re.M)), {"on_begin"})
        settings = settings.replace(f"ota:\n{updates}", "")
        # Nor its position, written each second it moves (interval).
        settings = settings.replace(f"interval:\n{section(self.motor, 'interval')}", "")
        for shared, patterns in SHARED_ONLY.items():
            for pattern in patterns:
                with self.subTest(shared=shared, pattern=pattern):
                    self.assertNotRegex(settings, re.compile(pattern, re.M))

    def test_neither_output_is_switched_on_its_own_nor_on_with_the_other_nor_at_a_start(self):
        items = {re.search(r"id: (\w+)", item).group(1): item for item in switches(self.motor)}
        self.assertEqual(set(items), {"relay", "relay_2", "reverse_direction", "swap_wall_switches"})
        self.assertEqual(relays(self.motor), {})
        for ident, other in (("relay", "relay_2"), ("relay_2", "relay")):
            with self.subTest(ident):
                self.assertIn("    internal: true\n", items[ident])
                self.assertIn("    restore_mode: ALWAYS_OFF\n", items[ident])
                self.assertIn(f"    interlock: [{other}]\n", items[ident])
                # Its wait outlives the command it was for: the motor then
                # turned round after the last command (seen in the emulator).
                self.assertNotIn("interlock_wait_time:", items[ident])
                self.assertIn("    on_turn_off:\n      - lambda: id(output_off_at) = millis();\n", items[ident])

    def test_one_script_that_starts_over_switches_an_output_on_once_both_have_been_off(self):
        run = next(item for item in re.split(r"(?m)^(?=  - id: )", section(self.motor, "script"))
                   if item.startswith("  - id: run_motor\n"))
        self.assertIn("    mode: restart\n", run)
        steps = [run.index(step) for step in ("- switch.turn_off: relay\n", "- switch.turn_off: relay_2\n",
                                              "- wait_until:", "esp_timer_start_once(id(motor_end), (left + 0.1f)",
                                              "id(relay).turn_on();", "id(relay_2).turn_on();")]
        self.assertEqual(steps, sorted(steps))
        self.assertIn(f"return !held_up && now - id(output_off_at) >= {check.MOTOR_STOPS * 1000:g};", run)
        self.assertIn("if (opens != id(reverse_direction).state) {\n            id(relay).turn_on();", run)
        self.assertEqual(re.findall(r"id\((\w+)\)[.]turn_on\(\)", self.motor), ["relay", "relay_2"])
        self.assertNotRegex(self.motor, r"switch\.(turn_on|toggle)")

    def test_a_timer_outside_esphomes_loop_ends_the_travel(self):
        # What holds the loop up - a stalled update - cannot leave an output on.
        boot = section(self.motor, "esphome")
        for pin in ("GPIO_NUM_27", "GPIO_NUM_14"):
            self.assertIn(f"              gpio_set_level({pin}, 0);\n", boot)
        self.assertIn("esp_timer_create(&end, &id(motor_end));", boot)
        # Its time is the travel's, so a change of that stops a motor moving.
        for way in ("open", "close"):
            number = section(self.motor, "number")
            stop = number.index("set_command_stop().perform();", number.index(f"id: {way}_duration"))
            self.assertLess(stop, number.index(f"id(motor).set_{way}_duration(x * 1000);"))

    def test_an_update_stops_the_motor_before_it_holds_the_device_up(self):
        # From the tool or Home Assistant, and through the device's own page.
        for platform in ("esphome", "web_server"):
            self.assertIn(f"  - platform: {platform}\n    on_begin:\n      - cover.stop: motor\n",
                          section(self.motor, "ota"))

    def test_its_position_is_written_to_flash_as_it_moves_and_as_it_stops(self):
        self.assertIn("  - interval: 1s\n", section(self.motor, "interval"))
        self.assertIn("global_preferences->sync();", section(self.motor, "interval"))
        self.assertIn("    on_idle:\n      - delay: 0s\n      - lambda: global_preferences->sync();\n",
                      section(self.motor, "cover"))

    def test_its_cover_runs_the_motor_each_way_and_stops_it(self):
        cover = section(self.motor, "cover")
        for way, opens in (("open", "true"), ("close", "false")):
            self.assertIn(f"    {way}_action:\n      - script.execute:\n          id: run_motor\n"
                          f"          opens: {opens}\n", cover)
        self.assertIn("    stop_action:\n      - script.stop: run_motor\n      - switch.turn_off: relay\n"
                      "      - switch.turn_off: relay_2\n", cover)
        self.assertIn(f'    name: "{COVER}"\n', cover)
        # A motor may move anything: Home Assistant shows a cover of no class.
        self.assertNotIn("device_class", cover)
        for name in (motor.ESPHOME_OPEN, motor.ESPHOME_CLOSE):
            self.assertIn(f'    name: "{name}"\n', section(self.motor, "number"))

    def test_its_direction_is_a_restored_setting_that_stops_the_motor_when_changed(self):
        reverse = next(item for item in switches(self.motor) if "id: reverse_direction" in item)
        self.assertIn(f'    name: "{motor.ESPHOME_REVERSE}"\n', reverse)
        self.assertIn("    platform: template\n", reverse)
        self.assertIn("    entity_category: config\n", reverse)
        self.assertIn("    restore_mode: RESTORE_DEFAULT_OFF\n", reverse)
        self.assertNotIn("pin:", reverse)
        for change in ("on_turn_on", "on_turn_off"):
            self.assertIn(f"    {change}:\n      - cover.stop: motor\n      - lambda: global_preferences->sync();\n",
                          reverse)

    def test_its_wall_switches_are_restored_settings_named_as_the_tool_sets_them(self):
        swap = next(item for item in switches(self.motor) if "id: swap_wall_switches" in item)
        self.assertIn(f'    name: "{motor.ESPHOME_SWAP}"\n', swap)
        self.assertIn("    restore_mode: RESTORE_DEFAULT_OFF\n", swap)
        self.assertIn("    entity_category: config\n", swap)
        for change in ("on_turn_on", "on_turn_off"):
            self.assertIn("lambda: global_preferences->sync();", actions(swap, change))
        select = section(self.motor, "select")
        self.assertIn(f'    name: "{motor.ESPHOME_SWITCHES}"\n', select)
        self.assertEqual(re.findall(r'(?m)^      - "(.+)"$', select), list(motor.ESPHOME_SWITCH_MODES.values()))
        # Sonoff's own default, as a backup or firmware that says nothing leaves it.
        default = motor.ESPHOME_SWITCH_MODES[motor.DEFAULT.switches]
        self.assertIn(f'    initial_option: "{default}"\n', select)
        self.assertIn("    restore_value: true\n", select)
        # The select saves its option once on_value has run, as a number does.
        self.assertIn("      - delay: 0s\n      - lambda: global_preferences->sync();\n", actions(select, "on_value"))

    def test_both_wall_switches_go_through_one_script_that_reads_each_mode(self):
        script = section(self.motor, "script")
        for name in motor.ESPHOME_SWITCH_MODES.values():
            if name != motor.ESPHOME_SWITCH_MODES[motor.PUSH_BUTTONS]:   # the one left when neither matches
                self.assertIn(f'mode == "{name}"', script)
        self.assertIn("id(swap_wall_switches).state", script)
        sensors = section(self.motor, "binary_sensor")
        for ident, first in (("wall_switch_1", "true"), ("wall_switch_2", "false")):
            item = sensors[sensors.index(f"id: {ident}\n"):]
            self.assertIn(f"          id: wall_switch\n          first: {first}\n", item[:item.find("  - platform")])

    def test_its_settings_are_written_to_flash_as_they_change(self):
        # The tool sets them as it converts: left to flash_write_interval, a
        # restart in the minute after lost them (seen in the emulator).
        numbers = section(self.motor, "number")
        self.assertEqual(numbers.count("    restore_value: true\n"), 2)
        # A number saves its value only once on_value has run: synced in it,
        # the value just set waited for flash_write_interval still, and Close
        # duration, set last, was lost to a power cut at the end of a
        # conversion (seen in the emulator check).
        self.assertEqual(numbers.count("      - delay: 0s\n      - lambda: global_preferences->sync();\n"), 2)

    def test_its_travel_times_start_at_the_tools_default(self):
        default = f"{motor.DEFAULT_TRAVEL:g}"
        self.assertEqual(re.findall(r"(?m)^    initial_value: (\S+)$", section(self.motor, "number")), [default] * 2)
        self.assertEqual(re.findall(r"(?m)^    (?:open|close)_duration: (\S+)$", section(self.motor, "cover")),
                         [f"{default}s"] * 2)
        low, high = motor.TRAVEL_RANGE
        self.assertEqual(re.findall(r"(?m)^    min_value: (\S+)$", section(self.motor, "number")), [f"{low:g}"] * 2)
        self.assertEqual(re.findall(r"(?m)^    max_value: (\S+)$", section(self.motor, "number")), [f"{high:g}"] * 2)


if __name__ == "__main__":
    unittest.main()

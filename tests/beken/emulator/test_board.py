"""board.py, the emulated Beken device's board: its wiring, load and
calibration, as bekensim's meter reads them, and its buttons file."""

import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.beken.emulator import board
from tools.repo import emulator_buttons

ROOT = Path(__file__).resolve().parents[3]
S61 = board.WIRING["sonoff-s61"]


class WiringTests(unittest.TestCase):
    def test_the_s61s_pins_are_its_openbeken_tables(self):
        table = (ROOT / "devices/sonoff-s61/drv_autoflash_sonoff_s61.c").read_text(encoding="utf-8")
        pins = {role: int(pin) for pin, role in re.findall(r"\{(\d+), IOR_(\w+), \d+\}", table)}
        self.assertEqual(pins["Button_ToggleAll"], S61.buttons[0])
        self.assertEqual((pins["Relay"], pins["BL0937_CF"], pins["BL0937_CF1"], pins["BL0937_SEL"]),
                         (S61.relay, S61.cf, S61.cf1, S61.sel))

    def test_and_its_esphome_configs(self):
        config = (ROOT / "devices/sonoff-s61/esphome.yaml").read_text(encoding="utf-8")
        self.assertEqual(board.inputs("sonoff-s61"), {"buttons": (9,), "switches": (), "pushed": ()})
        self.assertIsNotNone(re.search(rf"id: button_1\n(?:.*\n){{0,3}}\s+number: P{S61.buttons[0]}\n", config), "button")
        self.assertIn(f"cf_pin: P{S61.cf}\n", config)
        self.assertIn(f"cf1_pin: P{S61.cf1}\n", config)
        self.assertIsNotNone(re.search(rf"sel_pin:\s+number: P{S61.sel}\n", config), "SEL")
        self.assertIsNotNone(re.search(rf"id: relay\n(?:.*\n){{0,3}}\s+pin: P{S61.relay}\n", config), "relay")

    def test_one_hertz_is_the_dumps_factory_calibration_as_openbeken_has_it(self):
        # devices/sonoff-s61/research.md: what the import gives OpenBeken.
        self.assertAlmostEqual(S61.watts_per_hz, 1.334562, places=5)
        self.assertAlmostEqual(S61.volts_per_hz, 0.128238, places=5)
        self.assertAlmostEqual(S61.amps_per_hz, 0.011095, places=5)

    def test_the_load_gives_the_rates_the_readme_names(self):
        # tools/beken/emulator/README.md: 75 Hz on CF, 1794 Hz on CF1 for the
        # voltage and 39 Hz for the current.
        load = board.LOAD
        self.assertEqual(round(load.watts / S61.watts_per_hz), 75)
        self.assertEqual(round(load.volts / S61.volts_per_hz), 1794)
        self.assertEqual(round(load.amps / S61.amps_per_hz), 39)

    def test_the_basic_1gss_are_its_openbeken_table_and_esphome_config(self):
        gs = board.WIRING["sonoff-basic-1gs"]
        table = (ROOT / "devices/sonoff-basic-1gs/drv_autoflash_sonoff_basic_1gs.c").read_text(encoding="utf-8")
        pins = {role: int(pin) for pin, role in re.findall(r"\{(\d+), IOR_(\w+), \d+\}", table)}
        self.assertEqual(pins["Button"], gs.buttons[0])
        # Its relay's two pins are the driver's, and have no role.
        self.assertIn(f"{{.pull_in = {gs.pull_in}, .hold = {gs.relay}}};", table)
        self.assertNotIn("Relay", pins)
        self.assertFalse({gs.pull_in, gs.relay} & set(pins.values()))
        self.assertNotIn("BL0937_CF", pins, "no meter")
        self.assertEqual((gs.cf, gs.cf1, gs.sel), (None, None, None))
        self.assertEqual(pins["Button_n"], gs.low[0], "the input that reads high when pressed, held low")
        config = (ROOT / "devices/sonoff-basic-1gs/esphome.yaml").read_text(encoding="utf-8")
        self.assertIsNotNone(re.search(rf"id: button_2\n(?:.*\n){{0,3}}\s+number: P{gs.low[0]}\n", config),
                             "its second button")
        self.assertEqual(board.inputs("sonoff-basic-1gs"), {"buttons": (6,), "switches": (), "pushed": ()})
        self.assertIsNotNone(re.search(rf"id: button_1\n(?:.*\n){{0,3}}\s+number: P{gs.buttons[0]}\n", config),
                             "button")
        self.assertIn(f"pull_in_pin: P{gs.pull_in}, hold_pin: P{gs.relay}}}}}\n", config)

    def test_only_the_basic_1gss_relay_is_driven_by_two_pins(self):
        # As each one's own Sonoff firmware drives it (devices/sonoff-basic-1gs/research.md),
        # and its OpenBeken, whose table names no pins of a relay one drives.
        self.assertEqual({kind: (wiring.pull_in, wiring.relay) for kind, wiring in board.WIRING.items() if wiring.pull_in},
                         {"sonoff-basic-1gs": (26, 24)})
        for table in ROOT.glob("devices/*/drv_autoflash_*.c"):
            text = table.read_text(encoding="utf-8")
            self.assertEqual(".two_pin_relay = " in text, bool(board.WIRING[table.parent.name].pull_in), table.name)
            self.assertNotEqual(".two_pin_relay = " in text, "IOR_Relay," in text, table.name)

    def test_the_orb_sockets_type_e_runs_on_the_type_fs_board(self):
        self.assertIs(board.WIRING["sonoff-ws01tpe-e"], board.WIRING["sonoff-ws01tpf-e"])

    def test_the_orb_sockets_are_its_openbeken_table_and_esphome_config(self):
        ws01 = board.WIRING["sonoff-ws01tpf-e"]
        self.assertEqual(ws01, S61, "read from its firmware: the S61's pins")
        table = (ROOT / "devices/sonoff-ws01tpf-e/drv_autoflash_sonoff_ws01tpf_e.c").read_text(encoding="utf-8")
        pins = {role: int(pin) for pin, role in re.findall(r"\{(\d+), IOR_(\w+), \d+\}", table)}
        self.assertEqual((pins["Relay"], pins["Button_ToggleAll"], pins["BL0937_CF"], pins["BL0937_CF1"],
                          pins["BL0937_SEL"]), (ws01.relay, ws01.buttons[0], ws01.cf, ws01.cf1, ws01.sel))
        config = (ROOT / "devices/sonoff-ws01tpf-e/esphome.yaml").read_text(encoding="utf-8")
        self.assertEqual(board.inputs("sonoff-ws01tpf-e"), {"buttons": (9,), "switches": (), "pushed": ()})
        self.assertIsNotNone(re.search(rf"id: button_1\n(?:.*\n){{0,3}}\s+number: P{ws01.buttons[0]}\n", config),
                             "button")
        self.assertIn(f"cf_pin: P{ws01.cf}\n", config)
        self.assertIn(f"cf1_pin: P{ws01.cf1}\n", config)
        self.assertIsNotNone(re.search(rf"sel_pin:\s+number: P{ws01.sel}\n", config), "SEL")
        self.assertIsNotNone(re.search(rf"id: relay\n(?:.*\n){{0,3}}\s+pin: P{ws01.relay}\n", config), "relay")

    def test_a_kind_with_no_board_here_has_no_inputs(self):
        self.assertEqual(board.inputs("sonoff-s60"), {"buttons": (), "switches": (), "pushed": ()})


class BoardFileTests(unittest.TestCase):
    """The board as bekensim reads it (--board, its src/meter.h): the pins,
    load and calibration from WIRING, and the backlog from this file alone."""

    def test_the_s61s_meter_and_its_calibration(self):
        self.assertEqual(board.spec("sonoff-s61"), {
            "relay": 26, "sel": 24, "cf": 8, "cf1": 6, "watts_per_hz": S61.watts_per_hz,
            "volts_per_hz": S61.volts_per_hz, "amps_per_hz": S61.amps_per_hz, "volts": 230.0, "watts": 100.0,
            "backlog_seconds": board.BACKLOG, "backlog_cycles": board.BACKLOG_CYCLES, "low": []})

    def test_the_backlog_is_this_files_own(self):
        with mock.patch.object(board, "BACKLOG", 0.5), mock.patch.object(board, "BACKLOG_CYCLES", 3.0):
            made = board.spec("sonoff-s61")
        self.assertEqual((made["backlog_seconds"], made["backlog_cycles"]), (0.5, 3.0))

    def test_a_board_with_no_meter_holds_its_low_inputs_alone(self):
        self.assertEqual(board.spec("sonoff-basic-1gs"), {"relay": 24, "low": [1]})

    def test_a_kind_with_no_board_gets_none(self):
        self.assertIsNone(board.spec("sonoff-s60"))


class ButtonTests(unittest.TestCase):
    """Its buttons, pressed from this computer through the state folder's
    buttons file, which the supervisor follows (emulator_buttons)."""

    def test_a_button_held_and_let_go_is_the_buttons_file(self):
        with tempfile.TemporaryDirectory() as folder:
            buttons = board.buttons(Path(folder))
            self.assertEqual(buttons.held(), frozenset())
            buttons.hold(9)
            follower = emulator_buttons.Follower(Path(folder) / emulator_buttons.FILE)
            self.assertEqual(follower.read(), frozenset({9}))
            buttons.release(9)
            self.assertEqual(follower.read(), frozenset())
            self.assertEqual(sorted(path.name for path in Path(folder).iterdir()), [emulator_buttons.FILE])


class EsphomeTests(unittest.TestCase):
    """The meter as ESPHome's hlw8012 reads it on the S61's config: it drives
    SEL with its current mode, so a BL0937's SEL is inverted in the config."""

    def test_esphome_measures_the_voltage_with_sel_high(self):
        config = (ROOT / "devices/sonoff-s61/esphome.yaml").read_text(encoding="utf-8")
        inverted = re.search(rf"sel_pin:\s+number: P{S61.sel}\n\s+inverted: true\n", config) is not None
        current_mode = False   # ESPHome's first mode: voltage
        sel_high = current_mode != inverted
        self.assertTrue(sel_high, "the BL0937 gives the voltage on CF1 while SEL is high")
        hz = board.LOAD.volts / S61.volts_per_hz
        volts = hz * 1.218 * 2040 / 15397          # ESPHome's BL0937 voltage multiplier
        volts *= 1.1 / 1.218 * 879893 / 1e6         # and the config's calibration filter
        self.assertAlmostEqual(volts, 230.0, delta=0.5)


if __name__ == "__main__":
    unittest.main()

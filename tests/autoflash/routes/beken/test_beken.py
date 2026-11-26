"""The Beken routes: every direction one move, the device's own store never
written, the backup after the first conversion, through OpenBeken."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import routes, state
from tools.autoflash.routes import beken
from tools.autoflash.routes.beken import arrived, helper


MAC = "12:34:56:ab:cd:ef"


class RouteTests(unittest.TestCase):
    def test_every_direction_is_one_move_and_a_check(self):
        for firmware, source, expected in (
            # From Sonoff's firmware, through the installer: it backs the
            # device up, then writes the firmware chosen.
            ("openbeken", "sonoff", ["A0", "A1", "A3", "B1", "B2", "N1", "B4", "N3", "K1"]),
            ("esphome", "sonoff", ["A0", "A1", "A3", "B1", "B2", "N1", "B4", "N2", "K2"]),
            # Left on the installer: on from there, Sonoff's firmware back too,
            # a fresh computer taking its own backup.
            ("esphome", "installer", ["A0", "A3", "N1", "B4", "N2", "K2"]),
            ("openbeken", "installer", ["A0", "A3", "N1", "B4", "N3", "K1"]),
            ("sonoff", "installer", ["A0", "A3", "N1", "B4", "N4", "K3"]),
            # Between converted firmwares, one move, without the installer.
            ("esphome", "openbeken", ["A0", "A3", "B4", "O1", "K2"]),
            ("sonoff", "openbeken", ["A0", "A3", "B4", "O2", "K3"]),
            ("openbeken", "esphome", ["A0", "A3", "E1", "K1", "B4"]),
            ("sonoff", "esphome", ["A0", "A3", "E2", "K3"]),
            # Left on an earlier release's interim firmware: stopped, as
            # Espressif's runs of earlier releases part way are.
            ("esphome", "interim", ["A0", "A3", "A6"]),
            ("openbeken", "interim", ["A0", "A3", "A6"]),
            ("sonoff", "interim", ["A0", "A3", "A6"]),
            # This tool's ESPHome or OpenBeken, an earlier release, updated
            # (left for another firmware, it is a run from the one it runs).
            ("esphome", "outdated", ["A0", "A3", "U1", "U2"]),
            ("openbeken", "outdated", ["A0", "A3", "U3", "U4"]),
        ):
            with self.subTest(firmware=firmware, source=source):
                self.assertEqual([s for s, _, _ in routes.steps_for(firmware, source, beken)], expected)
        self.assertEqual(beken.steps_for("esphome", "esphome"), [])
        for firmware, source in (("esphome", "midway"), ("sonoff", "outdated")):
            with self.subTest(firmware=firmware, source=source), self.assertRaises(ValueError):
                beken.steps_for(firmware, source)
        self.assertIn("installer", beken.SOURCES)
        self.assertEqual(beken.EARLIER_SOURCES, ("interim",))

    def test_the_backup_goes_through_whatever_the_device_runs(self):
        by_source = {source: {handler for firmware in beken.FIRMWARES for step, _, handler in
                              (beken.steps_for(firmware, source) if firmware != source else []) if step == "B4"}
                     for source in ("sonoff", "installer", "openbeken", "esphome")}
        self.assertEqual(by_source["sonoff"], {helper.step_backup})
        self.assertEqual(by_source["installer"], {helper.step_backup})
        self.assertEqual(by_source["openbeken"], {arrived.step_backup})
        self.assertEqual(by_source["esphome"], {arrived.step_backup})

    def test_a_run_to_esphome_shows_these_stages(self):
        names = [routes._stage_name(step, title, "esphome", beken)
                 for step, title, _ in routes.steps_for("esphome", "sonoff", beken)][-5:]
        self.assertEqual(names, ["Sending installer firmware", "Checking the installer", "Backing up the device's data",
                                 "Installing ESPHome", "Checking ESPHome"])

    def test_the_point_of_no_return_is_the_push(self):
        self.assertEqual(beken.POINT_OF_NO_RETURN, "B2")
        self.assertIn("B2", beken.ATTEMPTED_EVIDENCE)
        for step in beken.DESTRUCTIVE_STEPS:
            self.assertIn(step, beken.ATTEMPTED_EVIDENCE, step)
        # The installer's writes are tried again as the Espressif route's I1:
        # each writes only what is not right yet. B2 and the moves happen once.
        self.assertEqual(beken.DESTRUCTIVE_STEPS & beken.RETRY_STEPS, {"N2", "N3", "N4"})
        self.assertIn("J3", beken.RETRY_STEPS)   # the name set again, and a restart

    def test_every_step_through_the_installer_can_go_through_its_own_network(self):
        for source in ("sonoff", "installer"):
            for firmware in ("esphome", "openbeken", "sonoff"):
                if firmware == source:
                    continue
                with self.subTest(source=source, firmware=firmware):
                    through = [step for step, _, handler in beken.steps_for(firmware, source)
                               if handler in beken.OWN_NETWORK_STEPS]
                    self.assertEqual(through, ["N1", "B4", {"esphome": "N2", "openbeken": "N3", "sonoff": "N4"}[firmware]])

    def test_an_s61_run_takes_these_steps(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = state.RunState.open(Path(tmp) / "run")
            run.set_input("device_kind", "sonoff-s61")
            self.assertIs(routes.family_of(run), beken)
            run.set_input("firmware", "openbeken")
            self.assertEqual([s for s, _, _ in routes.steps_of(run)][-3:], ["B4", "N3", "K1"])


def a_context(tmp, **inputs):
    run = state.RunState.open(Path(tmp) / "run")
    for key, value in {"device_kind": "sonoff-s61", "device_ip": "127.0.0.1", "device_mac": MAC, **inputs}.items():
        run.set_input(key, value)
    return SimpleNamespace(state=run, dry_run=False, finder=SimpleNamespace(poll=lambda: None),
                           esphome_password=None, esphome_key=None, esphome_firmware=None,
                           args=SimpleNamespace(no_backup=False), consented=True,
                           listen_ip=lambda: "192.0.2.2", email=lambda: "owner@example.com",
                           ewelink_env=lambda: {"EWELINK_PASSWORD": "pw"}, ewelink=mock.sentinel.account, account_device=None,
                           account_devices=lambda: None,
                           # OpenBeken answering Tasmota's Status 11, its Wi-Fi signal in it.
                           device=SimpleNamespace(command=lambda cmd: {"StatusSTS": {"Wifi": {"Signal": -60}}}))


if __name__ == "__main__":
    unittest.main()

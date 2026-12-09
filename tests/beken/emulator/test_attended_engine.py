"""The attended suite's Beken engine (tools/beken/emulator/attended_engine.py):
an S61's device started as the scenario says and waited for, left running for
its `again`, and the home Wi-Fi it names. The harness's own:
tests/repo/test_attended_suite.py."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.beken.emulator import attended_engine as engine
from tools.beken.emulator import fault_suite as beken_suite
from tools.autoflash import kinds
from tools.repo import attended_bekensim, attended_common, attended_suite, emulator_harness, saved_starts

ROOT = Path(__file__).resolve().parents[3]


def setUpModule():
    """The Beken suite's device under a made-up MAC, its public dump not fetched."""
    patch = mock.patch.object(beken_suite, "device_mac", return_value="12:34:56:ab:cd:ef")
    patch.start()
    unittest.addModuleCleanup(patch.stop)


class RunTests(unittest.TestCase):
    def test_a_device_from_a_saved_state_is_waited_for_until_it_is_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            leases = iter(["", "", "1 2 198.18.61.50 openbeken-cdef *"])
            with mock.patch.object(attended_common, "docker", side_effect=lambda *a: SimpleNamespace(
                    stdout=next(leases, "1 2 198.18.61.50 x *"))), mock.patch.object(engine.time, "sleep"):
                self.assertFalse(engine.ready(61, Path(tmp), wait=0.05))   # no CA yet
                Path(tmp, "ca.crt").write_text("ca", encoding="utf-8")
                self.assertTrue(engine.ready(61, Path(tmp)))

    def test_a_stop_names_the_device_and_its_api_so_that_a_silent_docker_cannot_hide_them(self):
        with mock.patch.object(emulator_harness, "stop") as stopped:
            engine.stop(61)
        stopped.assert_called_once_with("autoflash-beken-emu-61", "autoflash-beken-emu-61-api")

    def test_the_device_is_left_running_only_for_an_again(self):
        stopped = []
        with mock.patch.object(attended_bekensim.subprocess, "call", return_value=0), \
                mock.patch.object(engine.ENGINE, "computer", return_value=(0, Path("r"))), \
                mock.patch.object(engine.ENGINE, "stop", stopped.append), \
                tempfile.TemporaryDirectory() as folder:
            engine.run(61, {"answers": [], "again": {"answers": []}}, Path(folder), None, {})
            self.assertEqual(stopped, [])
            engine.run(61, {"answers": []}, Path(folder), None, {})
            self.assertEqual(stopped, [61])

    def test_a_fresh_device_that_never_reached_its_account_is_the_harnesss_and_no_run_is_made(self):
        # beken-emu.sh device fails where the device stopped, or never reached its stub in 10 minutes.
        stopped = []
        with mock.patch.object(attended_bekensim.subprocess, "call", return_value=1), \
                mock.patch.object(engine.ENGINE, "computer") as computer, \
                mock.patch.object(engine.ENGINE, "stop", stopped.append), \
                tempfile.TemporaryDirectory() as folder:
            self.assertEqual(engine.run(61, {"answers": []}, Path(folder), None, {}), (125, None))
        computer.assert_not_called()
        self.assertEqual(stopped, [61])

    def test_a_saved_device_that_failed_to_start_or_never_came_up_is_the_harnesss_and_no_run_is_made(self):
        for status, up in ((1, True), (0, False)):
            stopped = []
            with self.subTest(status=status, up=up), tempfile.TemporaryDirectory() as folder, \
                    mock.patch.object(engine.ENGINE, "state", return_value=Path(folder, "state")), \
                    mock.patch.object(attended_bekensim.subprocess, "call", return_value=status), \
                    mock.patch.object(engine.ENGINE, "place"), \
                    mock.patch.object(engine, "ready", return_value=up) as ready, \
                    mock.patch.object(engine.ENGINE, "computer") as computer, \
                    mock.patch.object(engine.ENGINE, "stop", stopped.append):
                scenario = {"answers": [], "start": "openbeken", "again": {"answers": []}}
                self.assertEqual(engine.run(61, scenario, Path(folder), None, {}), (125, None))
                computer.assert_not_called()
                self.assertEqual(ready.called, not status, "a device whose start failed is not waited for")
                self.assertEqual(stopped[-1], 61, "stopped, though an again was to follow")

    def test_an_apis_removal_that_fails_before_an_again_still_stops_the_device(self):
        stopped = []
        scenario = {"answers": [], "api_enough": 1, "again": {"answers": [], "api_enough": 2}}
        with mock.patch.object(attended_common, "docker", side_effect=emulator_harness.DockerSilent("no answer")), \
                mock.patch.object(engine.ENGINE, "computer") as computer, \
                mock.patch.object(engine.ENGINE, "stop", stopped.append), \
                tempfile.TemporaryDirectory() as folder:
            with self.assertRaises(emulator_harness.DockerSilent):
                engine.run_again(61, scenario, Path(folder), None, {})
        computer.assert_not_called()
        self.assertEqual(stopped, [61])

    def test_a_home_wifi_named_is_the_beken_devices_and_none_named_its_own(self):
        # beken-emu.sh device names its access point so; never as this
        # computer's environment happens to, in either family.
        with mock.patch.dict("os.environ", {"AUTOFLASH_BEKEN_EMU_HOME_WIFI": "Left over"}), \
                mock.patch("tools.autoflash.records.read_device", return_value={}), \
                mock.patch.object(saved_starts, "device_kind", return_value=kinds.SONOFF_S60):
            self.assertEqual(attended_suite.run_environment({"home_wifi": "Café ☕ Wi-Fi"}, "beken", None)
                             ["AUTOFLASH_BEKEN_EMU_HOME_WIFI"], "Café ☕ Wi-Fi")
            for family in attended_suite.ENGINES:
                with self.subTest(family=family):
                    self.assertNotIn("AUTOFLASH_BEKEN_EMU_HOME_WIFI",
                                     attended_suite.run_environment({}, family, None))
        script = (ROOT / "tools/beken/emulator/beken-emu.sh").read_text(encoding="utf-8")
        self.assertIn(f'-e "SSID=${engine.KEY_VARIABLES["home_wifi"]}"', script)


if __name__ == "__main__":
    unittest.main()

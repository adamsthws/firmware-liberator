"""tools/repo/home_assistant_check.py: what it expects from the repository, and
how it reads what Home Assistant and the builder say. The check itself runs by
hand, on an emulator (docs/testing.md)."""

import json
import socket
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import kinds, records
from tools.repo import home_assistant_check as check


class ExpectedTests(unittest.TestCase):
    def test_each_family_adopts_from_its_own_config(self):
        for family, kind in check.FAMILIES.items():
            with self.subTest(family=family):
                url = check.import_url(kind["device"])
                self.assertRegex(url, rf"^github://adamsthws/firmware-liberator/devices/{kind['device']}/"
                                      r"esphome\.yaml@v\d+\.\d+\.\d+$")
                self.assertTrue(check.builder_image(family, kind["device"]).startswith("ghcr.io/esphome/esphome:"))

    def test_a_device_is_offered_only_if_its_url_fits_its_mdns(self):
        # An S61's does not fit LibreTiny's mDNS; were it shorter, the check
        # would say the page is wrong.
        self.assertFalse(check.announced_whole("sonoff-s61"))
        self.assertFalse(check.FAMILIES["beken"]["offered"])
        self.assertTrue(check.FAMILIES["espressif"]["offered"])

    def test_the_documented_config_is_for_the_device_and_its_name(self):
        text = check.documented_config("sonoff-s60", "esphome-123456")
        self.assertIn("name: esphome-123456", text)
        self.assertIn("friendly_name: esphome 123456", text)
        self.assertIn("liberator.sonoff-s60:", text)
        self.assertIn(check.import_url("sonoff-s60"), text)
        self.assertNotIn("abcdef", text)
        self.assertNotIn("sonoff-s61", text)

    def test_the_documented_config_is_at_the_release_the_devices_config_names(self):
        # The page's release is an example; the builder writes the one the
        # device's config names, which each ESPHome build moves on.
        url = "github://adamsthws/firmware-liberator/devices/sonoff-s60/esphome.yaml@v9.9.9"
        with mock.patch.object(check, "import_url", return_value=url):
            text = check.documented_config("sonoff-s60", "esphome-123456")
        self.assertIn(f'  liberator.sonoff-s60: "{url}"\n', text)

    def test_a_config_written_as_documented_differs_in_nothing(self):
        shown = check.documented_config("sonoff-s61", "esphome-123456")
        written = shown.replace('"', "")   # unquoted, as the builder writes it
        self.assertEqual(check.config_differences("# by the builder\n" + written + "\n\n", shown), [])
        self.assertEqual(check.config_differences(written + "api:\n  encryption:\n    key: x\n", shown),
                         ["written, not shown: api:", "written, not shown: encryption:",
                          "written, not shown: key: x"])
        self.assertEqual(check.config_differences(written.replace("wifi:", "network:"), shown),
                         ["written, not shown: network:", "shown, not written: wifi:"])


class ReadingTests(unittest.TestCase):
    def test_the_esphome_flow_zeroconf_started_and_the_device_it_names(self):
        flows = [{"handler": "esphome", "context": {"source": "user"}},
                 {"handler": "esphome", "flow_id": "f1",
                  "context": {"source": "zeroconf", "unique_id": "12:34:56:ab:cd:ef",
                              "title_placeholders": {"name": "esphome abcdef (esphome-abcdef)"}}}]
        flow = check.esphome_flow(flows)
        self.assertEqual(flow["flow_id"], "f1")
        self.assertEqual(check.device_name(flow), "esphome-abcdef")
        flow["context"]["title_placeholders"]["name"] = "Lamp"
        self.assertEqual(check.device_name(flow), "esphome-abcdef")
        self.assertIsNone(check.esphome_flow(flows[:1]))

    def test_the_relay_and_the_power_reading(self):
        states = [{"entity_id": "switch.esphome_abcdef_relay", "state": "on"},
                  {"entity_id": "switch.esphome_abcdef_restart", "state": "off"},
                  {"entity_id": "sensor.esphome_abcdef_voltage", "state": "230", "attributes": {"device_class": "voltage"}},
                  {"entity_id": "sensor.esphome_abcdef_power", "state": "103.2", "attributes": {"device_class": "power"}}]
        self.assertEqual(check.relay_and_power(states), ("switch.esphome_abcdef_relay", "sensor.esphome_abcdef_power"))
        self.assertEqual(check.reading(states[3]), 103.2)
        self.assertIsNone(check.reading({"state": "unavailable"}))
        self.assertIsNone(check.available([*states, {"entity_id": "sensor.x", "state": "unavailable"}]))
        self.assertIsNone(check.available([]))

    def test_an_offer_by_name_and_the_newest_job_once_ended(self):
        listed = {"configured": [], "importable": [{"name": "esphome-abcdef", "package_import_url": "u"}]}
        self.assertEqual(check.offer_for(listed, "esphome-abcdef")["package_import_url"], "u")
        self.assertIsNone(check.offer_for(listed, "esphome-123456"))
        self.assertIsNone(check.offer_for(None, "esphome-abcdef"))
        jobs = [{"created_at": "1", "status": "completed", "exit_code": 1},
                {"created_at": "2", "status": "running"}]
        self.assertIsNone(check.finished_job(jobs))
        jobs[1].update(status="completed", exit_code=0)
        self.assertEqual(check.finished_job({"jobs": jobs})["exit_code"], 0)
        self.assertIsNone(check.finished_job([]))

    def test_a_message_wrapped_on_the_screen_is_found_whole(self):
        self.assertIn("It is a build of its own", check.words("│ ... It is a build\n│ of its own, adopted │"))
        self.assertIn("From: Its own build", check.words("     From:     \x1b[0mIts own build\x1b[0m\n"))


class WebSocketTests(unittest.TestCase):
    def test_a_message_each_way_a_ping_answered_and_a_long_one_in_pieces(self):
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)
        ws = check.WebSocket(ours)
        got = {}

        def server():
            peer = check.WebSocket(theirs)
            first, second = peer.exact(2)
            n = second & 0x7F
            n = int.from_bytes(peer.exact(2), "big") if n == 126 else n
            mask = peer.exact(4)
            got["sent"] = json.loads(bytes(b ^ mask[i % 4] for i, b in enumerate(peer.exact(n))))
            got["masked"] = bool(second & 0x80)
            theirs.sendall(bytes([0x89, 2]) + b"hi")   # a ping
            long = json.dumps({"type": "result", "big": "x" * 300}).encode()
            theirs.sendall(bytes([0x01, 126]) + len(long[:200]).to_bytes(2, "big") + long[:200])
            theirs.sendall(bytes([0x80, 126]) + len(long[200:]).to_bytes(2, "big") + long[200:])
            first, second = peer.exact(2)
            got["pong"] = (first & 0x0F, peer.exact(4 + (second & 0x7F))[4:])

        thread = threading.Thread(target=server)
        thread.start()
        ws.send({"type": "auth"})
        answer = ws.receive()
        thread.join(5)
        self.assertEqual(got["sent"], {"type": "auth"})
        self.assertTrue(got["masked"])
        self.assertEqual(answer["big"], "x" * 300)
        self.assertEqual(got["pong"][0], 0xA)


class SavedStartTests(unittest.TestCase):
    """The Espressif emulator's start: a device of the family's kind
    (FAMILIES), told by its record as the suites tell it
    (saved_starts.device_kind), never taken for an S60."""

    MAC = "12:34:56:ab:cd:ef"

    def start(self, record):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(records, "CAPTURES", Path(tmp)), \
                mock.patch.object(records, "DEVICES", Path(tmp, "devices")):
            saved = Path(tmp, "emulation/saved/stub-suite-esphome@sonoff-s60-cdef/captures/devices")
            (saved / "12-34-56-ab-cd-ef").mkdir(parents=True)
            if record is not None:
                records.device_dir(self.MAC).mkdir(parents=True)
                (records.device_dir(self.MAC) / records.DEVICE_FILE).write_text(record, encoding="utf-8")
            emulator = check.EMULATORS["espressif"](1, "stub-suite-esphome", Path(tmp), kinds.SONOFF_S60)
            with mock.patch.object(emulator, "run", side_effect=AssertionError("started")) as run:
                emulator.start()
            return run

    def test_a_device_whose_record_names_another_kind_or_none_is_refused(self):
        with self.assertRaisesRegex(check.Failed, "Dual R3"):
            self.start('{"product_model": "DUALR3"}')
        with self.assertRaisesRegex(SystemExit, "no product model"):
            self.start(None)
        with self.assertRaisesRegex(AssertionError, "started"):
            self.start('{"product_model": "S60TPF"}')


class InstanceTests(unittest.TestCase):
    def test_an_instance_past_99_is_refused(self):
        with self.assertRaises(SystemExit), mock.patch("sys.stderr"):
            check.main(["beken", "--instance", "101"])


class BekenStopTests(unittest.TestCase):
    def test_an_emulator_that_cannot_be_stopped_is_said_and_never_replaces_the_checks_result(self):
        # Beken.stop() runs in a finally: a DockerSilent from it would hide what the check found.
        from tools.repo import emulator_harness
        beken = check.Beken.__new__(check.Beken)
        beken.network = "a-network"
        beken.instance = mock.Mock()
        beken.instance.stop.side_effect = emulator_harness.DockerSilent("Docker did not answer stopping x")
        with mock.patch.object(check, "docker") as docker, mock.patch("builtins.print") as printed:
            beken.stop()
        docker.assert_called_once_with("network", "rm", "a-network", check=False)   # the next step still ran
        self.assertIn("did not answer stopping x", str(printed.call_args_list))


if __name__ == "__main__":
    unittest.main()

"""What a cut-off step left on the device (tools/autoflash/routes/espressif/evidence.py)."""
import hashlib
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import kinds, plans
from tools.autoflash.routes.espressif import evidence, images
from tools.autoflash.state import RunState
from tools.espressif import chips, helper_protocol


class BootloaderEvidenceTests(unittest.TestCase):
    def ctx(self, kind, device=None):
        state = mock.Mock(spec=RunState)
        state.input.side_effect = {"device_kind": kind, "device_ip": "192.0.2.50", "device_mac": "12:34:56:ab:cd:ef"}.get
        return SimpleNamespace(state=state, device=device)

    def test_on_a_classic_esp32_it_is_looked_for_where_that_chip_keeps_it(self):
        # At 0x1000: looked for at 0, ESPHome's was never found in place there.
        expected = images.bootloader_file(chips.ESP32)[2]
        device = mock.Mock()
        length = len(images.published_bootloader(chips.ESP32))
        device.sha_region.side_effect = lambda at, size: expected if (at, size) == (chips.ESP32.bootloader_at, length) \
            else "0" * 64
        with mock.patch.object(evidence, "helper_answering", return_value=None):
            finished, _ = evidence.evidence_bootloader(self.ctx("sonoff-pow-elite", device))
        self.assertTrue(finished)

    def test_on_the_temporary_layout_still_the_step_is_done_again(self):
        # Killed as D5 wrote the TH Elite's own table back: ESPHome's
        # bootloader was in place from an earlier conversion, D5 was taken for
        # done, and every R1 after was refused for the table.
        kind = kinds.find("sonoff-th-elite")
        layout = images.layout_of(kind)
        expected = images.bootloader_file(chips.ESP32)[2]
        for table, finished_then in ((layout.temporary_sha256, False), (layout.interim_sha256, False),
                                     (layout.table_sha256, True)):
            device = mock.Mock()
            device.sha_region.side_effect = lambda at, size, table=table: (
                table if at == plans.TABLE_ADDRESS else expected)
            with self.subTest(table=table), mock.patch.object(evidence, "helper_answering", return_value=None):
                finished, said = evidence.evidence_bootloader(self.ctx(kind.key, device))
                self.assertIs(finished, finished_then)
                if not finished:
                    self.assertIn("not back on its own", said)

    def test_through_the_helper_where_it_answers(self):
        helper = mock.Mock()
        helper.sha256.return_value = images.bootloader_file(chips.ESP32C3)[2]
        ctx = self.ctx("sonoff-s60")
        with mock.patch.object(evidence, "helper_answering", return_value=helper) as answering:
            finished, _ = evidence.evidence_bootloader(ctx)
        self.assertTrue(finished)
        answering.assert_called_once_with(ctx)
        helper.sha256.assert_called_once_with(0, len(images.published_bootloader(chips.ESP32C3)))

    def bootloader_now(self, actual, backup=None):
        """What the evidence says of a device whose bootloader hashes `actual`,
        its Sonoff backup's bootloader `backup` (none without)."""
        helper = mock.Mock()
        helper.sha256.return_value = actual
        found = None
        if backup is not None:
            directory = tempfile.TemporaryDirectory()
            self.addCleanup(directory.cleanup)
            (Path(directory.name) / "flash.bin").write_bytes(backup)
            found = SimpleNamespace(family="espressif", directory=Path(directory.name))
        with mock.patch.object(evidence, "helper_answering", return_value=helper), \
                mock.patch.object(evidence.records, "find_backup", return_value=found) as find:
            said = evidence.evidence_bootloader(self.ctx("sonoff-s60"))
        if backup is not None:
            find.assert_called_once_with("12:34:56:ab:cd:ef")
        return said

    def test_with_no_mac_no_backup_is_looked_for(self):
        state = mock.Mock(spec=RunState)
        state.input.side_effect = {"device_kind": "sonoff-s60"}.get
        helper = mock.Mock()
        helper.sha256.return_value = "0" * 64
        with mock.patch.object(evidence, "helper_answering", return_value=helper), \
                mock.patch.object(evidence.records, "find_backup") as find:
            finished, said = evidence.evidence_bootloader(SimpleNamespace(state=state))
        find.assert_not_called()
        self.assertIn("part way", said)

    def test_the_old_bootloader_is_told_from_one_written_part_way(self):
        old = b"\xe9" + b"\1" * 0x8000
        length = len(images.published_bootloader(chips.ESP32C3))
        old_sha = hashlib.sha256(old[:length]).hexdigest()
        self.assertEqual(self.bootloader_now(old_sha, old),
                         (False, "The device still has its old bootloader, so this step has to be done again."))
        finished, said = self.bootloader_now("0" * 64, old)
        self.assertFalse(finished)
        self.assertIn("written\n  part way", said)
        finished, said = self.bootloader_now(old_sha)   # no backup to tell by
        self.assertIn("part way", said)

    def test_a_helper_not_answering_cannot_tell(self):
        helper = mock.Mock()
        helper.sha256.side_effect = helper_protocol.NoAnswer("gone")
        with mock.patch.object(evidence, "helper_answering", return_value=helper):
            finished, said = evidence.evidence_bootloader(self.ctx("sonoff-s60"))
        self.assertIsNone(finished)
        self.assertIn("did not answer", said)

    def test_esphome_running_shows_the_install_finished(self):
        with mock.patch.object(evidence.esphome, "is_esphome", return_value=True) as is_esphome:
            finished, _ = evidence.evidence_esphome_installed(self.ctx("sonoff-s60"))
        self.assertIs(finished, True)
        is_esphome.assert_called_once_with("192.0.2.50")

    def test_esphome_not_started_while_the_helper_answers(self):
        with mock.patch.object(evidence.esphome, "is_esphome", return_value=False), \
                mock.patch.object(evidence, "helper_answering", return_value=mock.Mock()) as answering:
            ctx = self.ctx("sonoff-s60")
            finished, said = evidence.evidence_esphome_installed(ctx)
        answering.assert_called_once_with(ctx)
        self.assertFalse(finished)
        self.assertIn("installer", said)


class HelperAnsweringTests(unittest.TestCase):
    """Where the evidence finds the helper: at the device's address, else on
    its own network."""

    def find(self, answers, writes):
        state = mock.Mock(spec=RunState)
        state.input.side_effect = {"device_ip": "192.0.2.50"}.get
        hosts = []

        def helper_at(host):
            hosts.append(host)
            found = mock.Mock(host=host)
            outcome = writes[host]
            found.writes.side_effect = outcome if isinstance(outcome, Exception) else None
            found.writes.return_value = outcome
            return found
        with mock.patch.object(evidence.installer, "bridge_answers", side_effect=lambda host: host in answers), \
                mock.patch.object(evidence, "Helper", side_effect=helper_at):
            found = evidence.helper_answering(SimpleNamespace(state=state))
        return found and found.host, hosts

    def test_at_the_devices_address_first(self):
        self.assertEqual(self.find({"192.0.2.50", "192.168.4.1"}, {"192.0.2.50": True}), ("192.0.2.50", ["192.0.2.50"]))

    def test_one_that_stops_answering_is_looked_for_on_its_own_network(self):
        writes = {"192.0.2.50": helper_protocol.NoAnswer("gone"), "192.168.4.1": True}
        self.assertEqual(self.find({"192.0.2.50", "192.168.4.1"}, writes)[0], "192.168.4.1")

    def test_an_earlier_bridge_is_no_helper(self):
        self.assertEqual(self.find({"192.0.2.50"}, {"192.0.2.50": False}), (None, ["192.0.2.50"]))

    def test_none_answering(self):
        self.assertEqual(self.find(set(), {}), (None, []))


if __name__ == "__main__":
    unittest.main()

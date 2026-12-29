import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import kinds, safety_locks
from tools.espressif import dump_stock_flash, flash_readout
from tools.autoflash.routes.espressif import installer


class FindBridgeTests(unittest.TestCase):
    def run_find(self, answers, by_mac=None, mac="aa:bb:cc:12:34:56"):
        ticks = iter(range(0, 1000, 3))
        return flash_readout.find_bridge(
            "192.0.2.50", mac, timeout=30,
            probe=lambda host: host in answers,
            by_mac=by_mac or (lambda m, s: None),
            clock=lambda: next(ticks), sleep=lambda s: None,
        )

    def test_found_where_the_device_was(self):
        self.assertEqual(self.run_find({"192.0.2.50"}), "192.0.2.50")

    def test_found_by_hardware_address_when_moved(self):
        self.assertEqual(self.run_find({"192.0.2.77"}, by_mac=lambda m, s: "192.0.2.77"), "192.0.2.77")

    def test_another_device_at_the_moved_address_is_not_taken(self):
        self.assertIsNone(self.run_find(set(), by_mac=lambda m, s: "192.0.2.77"))

    def test_gives_up_without_a_mac(self):
        self.assertIsNone(self.run_find(set(), mac=None))


class QueryDeviceTests(unittest.TestCase):
    def kind_of(self, product, model):
        """What query_device makes of a device eWeLink knows by `product` with
        firmware `model`; raises Stop where the tool does not convert it."""
        def query(command, **kwargs):
            meta = Path(command[command.index("--output") + 1])
            meta.write_text(json.dumps({"query": {"model": model, "version": "3.8.2"}, "product": product}),
                            encoding="utf-8")
            return mock.Mock(returncode=0, stdout="", stderr="")

        with tempfile.TemporaryDirectory() as tmp, \
             mock.patch.object(flash_readout, "discover", return_value={"packets": [1]}), \
             mock.patch.object(flash_readout.subprocess, "run", side_effect=query):
            return flash_readout.query_device("192.0.2.50", "a@b", {}, Path(tmp))

    def test_a_device_is_known_by_its_product_model_and_its_firmwares(self):
        self.assertIs(self.kind_of("S60TPG", "SN-ESP32C3-S60-01")[1], kinds.SONOFF_S60)
        self.assertIs(self.kind_of("DUALR3", "E32-2SW-P0")[1], kinds.SONOFF_DUALR3)

    def test_a_kind_the_product_model_decides_is_not_found_without_it_and_the_refusal_says_so(self):
        with self.assertRaisesRegex(flash_readout.Stop, "192.0.2.50 has no product model from eWeLink"):
            self.kind_of("", kinds.SONOFF_POW_ELITE.stock_model)
        with self.assertRaises(flash_readout.Stop) as other:
            self.kind_of("POWR320D", kinds.SONOFF_POW_ELITE.stock_model)
        self.assertNotIn("product model", str(other.exception))

    def test_a_device_on_a_shared_firmware_is_taken_for_the_kind_its_product_names(self):
        # These kinds are only among those where the emulator's tooling looks
        # (EVERY): a device with their firmware name and another product is none.
        own = (("S20", kinds.SONOFF_S20), ("S26R1", kinds.SONOFF_S26), ("SV", kinds.SONOFF_SV),
               ("S26R2", kinds.SONOFF_S26R2), ("DUALR2", kinds.SONOFF_DUALR2), ("BASICR2", kinds.SONOFF_BASICR2),
               ("TX1C", kinds.SONOFF_TX1C), ("BASIC2", kinds.SONOFF_BASIC2), ("PS-16", kinds.SONOFF_PS16),
               ("S55R1", kinds.SONOFF_S55R1), ("TX2C", kinds.SONOFF_TX2C), ("4CHPROR3", kinds.SONOFF_4CHPROR3),
               ("IFAN02", kinds.SONOFF_IFAN02), ("4CHPROR2", kinds.SONOFF_4CHPROR2),
               ("MINI", kinds.SONOFF_MINI), ("TH16R2", kinds.SONOFF_TH16R2),
               ("RFBRIDGE433", kinds.SONOFF_RFBRIDGE433), ("TH10R2", kinds.SONOFF_TH10R2),
               ("BASIC", kinds.SONOFF_BASIC), ("TX3C", kinds.SONOFF_TX3C),
               ("RF", kinds.SONOFF_RF), ("4CHR3", kinds.SONOFF_4CHR3),
               ("4CH", kinds.SONOFF_4CH), ("L1", kinds.SONOFF_L1), ("IFAN04", kinds.SONOFF_IFAN04),
               ("POWR2", kinds.SONOFF_POWR2), ("POW", kinds.SONOFF_POW))
        with mock.patch.object(kinds, "ALL", kinds.EVERY):
            for product, kind in own:
                with self.subTest(product):
                    self.assertIs(self.kind_of(product, kind.stock_model)[1], kind)
            for stock in sorted({kind.stock_model for _, kind in own}):
                with self.subTest(stock), self.assertRaises(flash_readout.Stop):
                    self.kind_of("OTHER", stock)


class FakeSender:
    def __init__(self, root, seen, lines=("Firmware: ok\n",), code=0):
        self.root, self.seen, self.lines, self.code = root, seen, lines, code

    def __call__(self, command, **kwargs):
        self.seen["lock_present"] = (self.root / safety_locks.DIR / "RECOVERY_LOCK").exists()
        self.seen["command"] = command
        self.stdout = iter(self.lines)
        return self

    def wait(self):
        return self.code


class DeliverTests(unittest.TestCase):
    def test_recovery_lock_is_restored_when_the_sender_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / safety_locks.DIR).mkdir(parents=True)
            (root / safety_locks.DIR / "RECOVERY_LOCK").write_text("lock")
            with mock.patch.object(flash_readout, "ROOT", root), \
                 mock.patch.object(flash_readout.subprocess, "Popen", side_effect=KeyboardInterrupt):
                with self.assertRaises(KeyboardInterrupt):
                    flash_readout.deliver("192.0.2.50", "192.0.2.110", 8088, "a@b", "1.2.0", root, {})
            self.assertTrue((root / safety_locks.DIR / "RECOVERY_LOCK").exists())
            self.assertFalse((root / safety_locks.DIR / "RECOVERY_LOCK.owner-authorized").exists())

    def test_sender_runs_with_the_lock_lifted_and_its_output_is_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / safety_locks.DIR).mkdir(parents=True)
            (root / safety_locks.DIR / "RECOVERY_LOCK").write_text("lock")
            seen = {}
            sender = FakeSender(root, seen, lines=("  Cloud: the device went offline\n",))
            with mock.patch.object(flash_readout, "ROOT", root), \
                 mock.patch.object(flash_readout.subprocess, "Popen", side_effect=sender), \
                 mock.patch("builtins.print"):
                self.assertEqual(flash_readout.deliver("192.0.2.50", "192.0.2.110", 8088, "a@b", "1.2.0", root, {}), 0)
            self.assertFalse(seen["lock_present"])
            self.assertIn(str(flash_readout.READOUT_OTA), seen["command"])
            self.assertIn("1.2.0", seen["command"])
            self.assertTrue((root / safety_locks.DIR / "RECOVERY_LOCK").exists())
            self.assertIn("went offline", (root / "sender.log").read_text())

    def test_it_reads_through_the_bridge_the_conversion_sends(self):
        self.assertEqual(flash_readout.READOUT_OTA, installer.BRIDGE_OTA)
        flash_readout.check_bridge_file(flash_readout.ROOT / flash_readout.READOUT_OTA)


class CloudChatterTests(unittest.TestCase):
    def test_routine_cloud_lines_are_hidden_but_problems_are_not(self):
        self.assertTrue(flash_readout.is_cloud_chatter("  Cloud: the device went offline - expected while it restarts\n"))
        self.assertTrue(flash_readout.is_cloud_chatter("  Cloud: upgrade command accepted\n"))
        self.assertFalse(flash_readout.is_cloud_chatter("  Cloud: upgrade command rejected (error 406)\n"))
        self.assertFalse(flash_readout.is_cloud_chatter("  Complete firmware byte coverage observed\n"))

    def test_hidden_lines_still_reach_the_log(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / safety_locks.DIR).mkdir(parents=True)
            (root / safety_locks.DIR / "RECOVERY_LOCK").write_text("lock")
            sender = FakeSender(root, {}, lines=("  Cloud: the device is back online\n", "Serving\n"))
            with mock.patch.object(flash_readout, "ROOT", root), \
                 mock.patch.object(flash_readout.subprocess, "Popen", side_effect=sender), \
                 mock.patch("builtins.print") as printed:
                flash_readout.deliver("192.0.2.50", "192.0.2.110", 8088, "a@b", "1.2.0", root, {})
            shown = "".join(call.args[0] for call in printed.call_args_list)
            self.assertNotIn("Cloud", shown)
            self.assertIn("Serving", shown)
            self.assertIn("back online", (root / "sender.log").read_text())


class SenderOutputTests(unittest.TestCase):
    SERVED = "  Served /user1.bin bytes 389,220-399,459 (10,240 bytes)\n"
    REQUEST = '  [192.0.2.50] "GET /user1.bin?deviceid=1&ts=2&sign=3 HTTP/1.1" 206 -\n'

    def test_routine_http_lines_are_not_shown(self):
        self.assertEqual(flash_readout.sender_line_kind(self.SERVED), "served")
        self.assertEqual(flash_readout.sender_line_kind(self.REQUEST), "hide")
        self.assertEqual(flash_readout.sender_line_kind(self.REQUEST.replace("206", "403")), "show")
        self.assertEqual(flash_readout.sender_line_kind("  Complete firmware byte coverage observed\n"), "show")

    def test_progress_line_reports_how_far_the_device_has_got(self):
        progress = flash_readout.SenderProgress(869332)
        with mock.patch("sys.stdout") as out:
            progress.update(self.SERVED)
        self.assertIn("45%", out.write.call_args_list[0].args[0])

    def test_non_verbose_screen_has_progress_not_requests(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / safety_locks.DIR).mkdir(parents=True)
            (root / safety_locks.DIR / "RECOVERY_LOCK").write_text("lock")
            sender = FakeSender(root, {}, lines=(self.REQUEST, self.SERVED, "  Complete firmware byte coverage observed\n"))
            with mock.patch.object(flash_readout, "ROOT", root), \
                 mock.patch.object(flash_readout.subprocess, "Popen", side_effect=sender), \
                 mock.patch("builtins.print") as printed, mock.patch("sys.stdout"):
                flash_readout.deliver("192.0.2.50", "192.0.2.110", 8088, "a@b", "1.2.0", root, {})
            shown = "".join(call.args[0] for call in printed.call_args_list)
            self.assertNotIn("GET", shown)
            self.assertNotIn("Served", shown)
            self.assertIn("Complete firmware", shown)
            self.assertIn("GET", (root / "sender.log").read_text())


class BridgeFileTests(unittest.TestCase):
    def test_a_changed_file_is_refused(self):
        with tempfile.NamedTemporaryFile() as handle:
            handle.write(b"not the bridge")
            handle.flush()
            with self.assertRaises(flash_readout.Stop):
                flash_readout.check_bridge_file(Path(handle.name))


class BridgeIdTests(unittest.TestCase):
    def test_old_and_new_names_are_both_bridges(self):
        import re
        for status in (b"bridge v5\nhome network: joined", b"bridge 4.4.1\nhome network: joined"):
            self.assertIsNotNone(re.match(dump_stock_flash.BRIDGE_ID, status), status)
        self.assertIsNone(re.match(dump_stock_flash.BRIDGE_ID, b"tasmota"))


class ConfirmTests(unittest.TestCase):
    def test_only_the_word_goes_ahead(self):
        for answer, expected in (("readout", True), (" READOUT ", True), ("proceed", False), ("", False)):
            with mock.patch("builtins.input", return_value=answer), mock.patch("builtins.print"):
                self.assertEqual(flash_readout.confirmed("1.2.0"), expected, answer)


if __name__ == "__main__":
    unittest.main()

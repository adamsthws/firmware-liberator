"""firmware.py, the firmware the stub offers as eWeLink's latest."""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

STUB = Path(__file__).resolve().parents[3] / "tools" / "ewelink" / "stub_cloud"


class RunIsolatedTests(unittest.TestCase):
    """Run as emu.sh runs it: in isolated mode (-I), where only its own path
    puts the repository on sys.path."""

    def test_it_imports_the_repository(self):
        done = subprocess.run([sys.executable, "-I", str(STUB / "firmware.py"), "--help"],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("usage:", done.stdout)


class ReadTests(unittest.TestCase):
    def test_the_file_emu_sh_made_is_read_with_its_version(self):
        from tools.autoflash import kinds
        from tools.espressif import build_vendor_ota
        from tools.ewelink.stub_cloud import firmware
        from tests.espressif.test_dump_stock_flash import esp_image
        wrapped = build_vendor_ota.build_wrapper(esp_image("1.2.0", "esp32_fw"), version="1.2.0",
                                                 model=kinds.SONOFF_S60.wrapper_model)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "stub-firmware.bin"
            self.assertIsNone(firmware.read(path))
            path.write_bytes(wrapped)
            self.assertEqual(firmware.read(path), firmware.Update("1.2.0", wrapped))


    def test_an_esp8266_update_is_read_from_its_two_files_and_version(self):
        from tools.ewelink.stub_cloud import firmware
        with tempfile.TemporaryDirectory() as directory:
            here = Path(directory)
            (here / "user1.bin").write_bytes(b"one")
            (here / "user2.bin").write_bytes(b"two")
            self.assertIsNone(firmware.read_slots(here))
            (here / "version").write_text("9.0.0\n", encoding="utf-8")
            update = firmware.read_slots(here)
        self.assertEqual(update, firmware.Update("9.0.0", b"one", b"two"))


class VersionTests(unittest.TestCase):
    def test_the_apps_own_version_or_else_the_recorded_one(self):
        from tests.espressif.test_dump_stock_flash import esp_image
        from tools.ewelink.stub_cloud import firmware
        self.assertEqual(firmware.version_of(esp_image("1.2.0", "esp32_fw"), "1.1.0"), "1.2.0")
        # The S60's own: no x.y.z, so the version eWeLink gave the device.
        s60 = esp_image("v1.0.0-21-g28df76c-dirty", "esp32_fw")
        self.assertEqual(firmware.version_of(s60, "1.2.0"), "1.2.0")
        self.assertEqual(firmware.version_of(s60, ""), "1.0.0")
        self.assertEqual(firmware.version_of(s60, "-"), "1.0.0")


class KindTests(unittest.TestCase):
    def test_by_its_firmwares_own_model(self):
        from tools.autoflash import kinds
        from tools.ewelink.stub_cloud import firmware
        self.assertIs(firmware.kind_of("SN-ESP32C3-S60-01", ""), kinds.SONOFF_S60)

    def test_by_its_product_model_where_its_firmware_does_not_say(self):
        # The DualR3's firmware calls itself E32-2SW-P0, as other devices' do:
        # with no product model no file was made, and a run back to Sonoff's
        # firmware without a backup found none offered.
        from tools.autoflash import kinds
        from tools.ewelink.stub_cloud import firmware
        self.assertIs(firmware.kind_of("E32-2SW-P0", "DUALR3"), kinds.SONOFF_DUALR3)
        self.assertIsNone(firmware.kind_of("E32-2SW-P0", ""))

    def test_a_device_on_a_shared_firmware_by_its_product_model_alone_not_by_the_name(self):
        # The S26, S26R1 and SV's firmware calls itself an S20's, and other
        # devices' the S26R2's: only the product model says which device it is.
        from tools.autoflash import kinds
        from tools.ewelink.stub_cloud import firmware
        own = (("S20", kinds.SONOFF_S20), ("S26", kinds.SONOFF_S26), ("SV", kinds.SONOFF_SV),
               ("S26R2", kinds.SONOFF_S26R2), ("DUALR2", kinds.SONOFF_DUALR2), ("BASICR2", kinds.SONOFF_BASICR2),
               ("TX1C", kinds.SONOFF_TX1C), ("BASIC2", kinds.SONOFF_BASIC2),
               ("PS-16", kinds.SONOFF_PS16), ("S55R1", kinds.SONOFF_S55R1), ("TX2C", kinds.SONOFF_TX2C),
               ("4CHPROR3", kinds.SONOFF_4CHPROR3), ("IFAN02", kinds.SONOFF_IFAN02),
               ("4CHPROR2", kinds.SONOFF_4CHPROR2),
               ("MINI", kinds.SONOFF_MINI), ("TH16R2", kinds.SONOFF_TH16R2),
               ("RFBRIDGE433", kinds.SONOFF_RFBRIDGE433), ("TH10R2", kinds.SONOFF_TH10R2),
               ("BASIC", kinds.SONOFF_BASIC), ("TX3C", kinds.SONOFF_TX3C),
               ("RF", kinds.SONOFF_RF), ("4CHR3", kinds.SONOFF_4CHR3),
               ("4CH", kinds.SONOFF_4CH), ("L1", kinds.SONOFF_L1), ("IFAN04", kinds.SONOFF_IFAN04),
               ("POWR2", kinds.SONOFF_POWR2), ("POW", kinds.SONOFF_POW))
        for product, kind in own:
            with self.subTest(product):
                self.assertIs(firmware.kind_of(kind.stock_model, product), kind)
        for stock in sorted({kind.stock_model for _, kind in own}):
            for product in ("OTHER", ""):
                with self.subTest(stock=stock, product=product):
                    self.assertIsNone(firmware.kind_of(stock, product))


if __name__ == "__main__":
    unittest.main()

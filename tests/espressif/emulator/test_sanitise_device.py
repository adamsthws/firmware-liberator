"""The public device: only what is shown to be public goes in, and the proof finds
anything of Sonoff's or the real device's that would have."""

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import records, tasmota_settings as ts
from tools.espressif import chips, tasmota_release
from tools.espressif.emulator import sanitise_device as sp
from tools.autoflash.routes.espressif import images

HAS_NVS_GEN = importlib.util.find_spec("esp_idf_nvs_partition_gen") is not None
TEST_MAC, REAL_MAC = "12:34:56:ab:cd:ef", "12:34:56:00:00:01"


def efuse_for(mac: str) -> bytes:
    efuse = bytearray(sp.EFUSE_SIZE)
    efuse[0x00:0x18] = b"\x11" * 0x18             # BLOCK0's settings
    efuse[0x18:0x1E] = bytes.fromhex(mac.replace(":", ""))[::-1]
    efuse[0x1E:0x30] = b"\x22" * 0x12             # the chip's calibration
    efuse[0x30:0x40] = b"\x33" * 0x10             # its factory unique ID
    efuse[0x40:0x50] = b"\x44" * 0x10             # more calibration
    efuse[0x50:0x70] = b"\x55" * 0x20             # the vendor's user data
    return bytes(efuse)


class EfuseTests(unittest.TestCase):
    def test_only_what_every_such_chip_shares_is_kept(self):
        efuse = bytearray(b"\xff" * sp.EFUSE_SIZE)
        efuse[0x18:0x1E] = bytes.fromhex(TEST_MAC.replace(":", ""))[::-1]
        kept = sp.sanitise_efuse(bytes(efuse), TEST_MAC)
        self.assertEqual(records.mac_from_efuse(kept), TEST_MAC)
        self.assertEqual(kept[:0x18], b"\xff" * 0x18)                 # BLOCK0's settings
        bit = lambda block, n: kept[block + n // 8] >> (n % 8) & 1  # noqa: E731
        for n in (114, 117, 120, 128, 183, 184, 185):                # revision, package, flash
            self.assertEqual(bit(0x18, n), 1, n)
        for n in (135, 142, 149, 157, 165, 170, 179, 50):            # BLOCK1 calibration, pads
            self.assertEqual(bit(0x18, n), 0, n)
        self.assertEqual(kept[0x30:0x40], bytes(16))                 # the factory unique ID
        self.assertEqual(bit(0x30, 128), 1)                          # BLK_VERSION_MAJOR
        for n in (131, 140, 148, 227):                               # temperature, ADC calibration
            self.assertEqual(bit(0x30, n), 0, n)
        self.assertEqual(kept[0x50:], bytes(sp.EFUSE_SIZE - 0x50))

    def test_another_devices_efuses_are_refused(self):
        with self.assertRaises(sp.Refused):
            sp.sanitise_efuse(efuse_for(REAL_MAC), TEST_MAC)


class CapturesTests(unittest.TestCase):
    def test_s1s_record_of_the_sonoff_identity_is_not_kept(self):
        # The identity's sector is not copied: its hash would tell which device it was.
        folder, run = records.folder_name(TEST_MAC), "runs/20260101-000000"
        identity = {"identity_kept": True, "identity_from": "its Sonoff backup on this computer",
                    "identity_sha256": "ab" * 32}
        state = {"inputs": {"email": "someone@example.com", "stock_backup": "/a/backup"},
                 "steps": {"S1": {"status": "done", "result": {"plan": "tasmota", **identity}}},
                 "captures": {"S1.plan": "tasmota", **{f"S1.{k}": v for k, v in identity.items()}}}
        with tempfile.TemporaryDirectory() as directory:
            source, target = Path(directory) / "saved", Path(directory) / "public"
            (source / f"devices/{folder}/{run}").mkdir(parents=True)
            (source / f"devices/{folder}/{run}/autoflash-state.json").write_text(json.dumps(state))
            (source / f"devices/{folder}/device.json").write_text(json.dumps({"ewelink_id": "1000fedcba"}))
            (source / ".autoflash-current").write_text(f"devices/{folder}/{run}\n")
            # What earlier releases' steps left beside it: nothing reads it now.
            (source / f"devices/{folder}/{run}/live").mkdir()
            for name in ("c3-report.json", "live-partition-table.bin", "live-old-otadata.bin"):
                (source / f"devices/{folder}/{run}/live/{name}").write_bytes(b"left")
            written = sp.sanitise_captures(source, target, TEST_MAC)
            self.assertFalse((target / f"devices/{folder}/{run}/live").exists())
            self.assertNotIn("live", " ".join(written))
            kept = json.loads((target / f"devices/{folder}/{run}/autoflash-state.json").read_text())
        self.assertEqual(kept["steps"]["S1"]["result"], {"plan": "tasmota", "identity_kept": False})
        self.assertEqual(kept["captures"], {"S1.plan": "tasmota", "S1.identity_kept": False})


class FlashTests(unittest.TestCase):
    def test_a_device_before_d5_is_refused(self):
        # Sonoff's bootloader is still there: nothing is taken from it.
        flash = bytearray(b"\xff" * sp.FLASH_SIZE)
        flash[:4] = b"\xe9\x03\x02\x20"
        with self.assertRaisesRegex(sp.Refused, "past S1"):
            sp.sanitise_flash(bytes(flash), Path("captures"))

    def test_an_unknown_partition_table_is_refused(self):
        flash = bytearray(b"\xff" * sp.FLASH_SIZE)
        bootloader = images.published_bootloader()
        flash[:len(bootloader)] = bootloader
        with self.assertRaisesRegex(sp.Refused, "partition table"):
            sp.sanitise_flash(bytes(flash), Path("captures"))

    def test_the_mac_is_sought_in_every_form(self):
        forms = sp.mac_forms("12:34:56:9a:bc:de")
        for form in (b"12:34:56:9a:bc:de", b"12-34-56-9A-BC-DE", b"1234569abcde", b"9ABCDE",
                     bytes.fromhex("1234569abcde"), bytes.fromhex("debc9a563412")):
            self.assertIn(form, forms)


@unittest.skipUnless(HAS_NVS_GEN, "needs esp-idf-nvs-partition-gen (the emulator's)")
class PastS1Tests(unittest.TestCase):
    SAFEBOOT = b"\xe9" + bytes(range(256)) * 0x100     # standing for official Safeboot

    def past_s1(self) -> bytearray:
        """A device as S1 leaves it: ESPHome's bootloader, Tasmota's table,
        its settings naming the emulator's network, and Safeboot."""
        template, _ = ts.load_template(sp.ROOT)
        nvs = sp.rebuilt_nvs([("main", "namespace", "", ""), ("Settings", "data", "hex2bin",
                              ts.with_text(template, ts.SET_STASSID1, sp.EMULATOR_WIFI).hex())], 0x5000)
        bootloader = images.published_bootloader()
        flash = bytearray(b"\xff" * sp.FLASH_SIZE)
        flash[:len(bootloader)] = bootloader
        flash[0x8000:0x9000] = tasmota_release.partition_sector(tasmota_release.TARGET_PARTITIONS)
        flash[0x9000:0x9000 + len(nvs)] = nvs
        flash[0x10000:0x10000 + len(self.SAFEBOOT)] = self.SAFEBOOT
        return flash

    def test_a_device_past_s1_is_rebuilt_with_the_safeboot_its_run_wrote(self):
        # Safeboot comes from the saved run's bundle: this computer need hold none.
        safeboot = self.SAFEBOOT
        pin = {"name": "tasmota32c3-safeboot.bin", "size": len(safeboot),
               "sha256": hashlib.sha256(safeboot).hexdigest()}
        flash = self.past_s1()
        flash[0x3FF000:0x400000] = b"identity" * 0x200      # Sonoff's identity, kept by S1
        flash[0x200000:0x201000] = b"leftover" * 0x200      # the helper, in Tasmota's app0
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.dict(chips.ESP32C3.pin("tasmota")["files"], {"safeboot": pin}):
            captures = Path(directory)
            (captures / chips.ESP32C3.bundle).mkdir()
            (captures / chips.ESP32C3.bundle / pin["name"]).write_bytes(safeboot)
            out, proof = sp.sanitise_flash(bytes(flash), captures)
        self.assertEqual(out[0x10000:0x10000 + len(safeboot)], safeboot)
        self.assertIn("byte for byte", proof["safeboot"])
        self.assertEqual(out[:0x9000], bytes(flash[:0x9000]))
        self.assertEqual(out[0x3FF000:0x400000], b"\xff" * 0x1000)
        self.assertEqual(out[0x200000:0x201000], b"\xff" * 0x1000)

    def test_a_device_whose_run_holds_no_safeboot_is_refused(self):
        with tempfile.TemporaryDirectory() as directory, self.assertRaisesRegex(sp.Refused, "hold no"):
            sp.sanitise_flash(bytes(self.past_s1()), Path(directory))


@unittest.skipUnless(HAS_NVS_GEN, "needs esp-idf-nvs-partition-gen (the emulator's)")
class SettingsTests(unittest.TestCase):
    def tasmota_nvs(self, ssid: str, password: str = "") -> bytes:
        template, _ = ts.load_template(sp.ROOT)
        record = ts.with_text(ts.with_text(template, ts.SET_STASSID1, ssid), ts.SET_STAPWD1, password)
        return sp.rebuilt_nvs([("main", "namespace", "", ""), ("Settings", "data", "hex2bin", record.hex()),
                               ("frame_params", "namespace", "", ""),
                               ("content", "data", "hex2bin",
                                b'{"deviceid":"1000fedcba","apikey":"secret-key-1"}\0'.hex())],
                              0x5000)

    def test_only_tasmotas_record_is_kept(self):
        rows, _ = sp.nvs_rows_of_tasmota(self.tasmota_nvs(sp.EMULATOR_WIFI))
        self.assertEqual([row[0] for row in rows], ["main", "Settings"])

    def test_a_record_naming_a_real_network_is_refused(self):
        with self.assertRaisesRegex(sp.Refused, "another network"):
            sp.nvs_rows_of_tasmota(self.tasmota_nvs("Home-2G", "a password"))

    def test_the_proof_finds_a_value_of_sonoffs_settings(self):
        stock = bytearray(b"\xff" * sp.FLASH_SIZE)
        nvs = self.tasmota_nvs(sp.EMULATOR_WIFI)
        stock[0x9000:0x9000 + len(nvs)] = nvs
        values = sp.sonoff_values(bytes(stock))
        self.assertIn(b"1000fedcba", values)
        self.assertEqual(values[b"secret-key-1"], "frame_params/content .apikey")
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            (out / "clean.json").write_text(json.dumps({"deviceid": "1000abcdef"}))
            sp.prove(out, bytes(stock), REAL_MAC)
            (out / "leaked.json").write_text(json.dumps({"id": "1000fedcba"}))
            with self.assertRaisesRegex(sp.Refused, r"leaked.json: a value of Sonoff's settings \(frame_params"):
                sp.prove(out, bytes(stock), REAL_MAC, explain=True)

    def test_the_proof_finds_the_real_mac_and_blocks_of_the_dump(self):
        stock = bytearray(b"\xff" * sp.FLASH_SIZE)
        stock[0x20000:0x20100] = bytes(range(256))
        with tempfile.TemporaryDirectory() as directory:
            out = Path(directory)
            (out / "flash.bin").write_bytes(b"\xff" * 512 + bytes(range(256)))
            with self.assertRaisesRegex(sp.Refused, "1 block"):
                sp.prove(out, bytes(stock), REAL_MAC)
            (out / "flash.bin").write_bytes(b"MAC " + REAL_MAC.upper().encode())
            with self.assertRaisesRegex(sp.Refused, "the real MAC"):
                sp.prove(out, bytes(stock), REAL_MAC)


if __name__ == "__main__":
    unittest.main()

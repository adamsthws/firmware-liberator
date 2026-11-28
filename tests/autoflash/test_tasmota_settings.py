import struct
import tempfile
import unittest
from pathlib import Path

from tools.autoflash import tasmota_settings as ts
from tools.espressif import chips

ROOT = Path(__file__).resolve().parents[2]

# Tasmota's defaults start the pool like this (SET_OTAURL, three MQTT prefixes,
# two SSIDs, two passwords, hostname, ...); the rest of the pool is unused.
DEFAULT_TEXTS = [b"http://ota.tasmota.com/tasmota32/release/tasmota32c3.bin", b"cmnd", b"stat",
                 b"tele", b"", b"", b"", b"", b"%s-%04d", b"", b"", b"", b"", b"DVES_%06X"]


def default_record(texts=DEFAULT_TEXTS) -> bytes:
    record = bytearray(ts.SIZE)
    struct.pack_into("<HHII", record, 0, ts.CFG_HOLDER, ts.SIZE, 1, 0x0F010000)
    pool = b"\0".join(texts) + b"\0"
    record[ts.TEXT_POOL : ts.TEXT_POOL + len(pool)] = pool
    record[ts.CONFIG_VERSION] = ts.ESP32C3
    record[ts.WIFI_CHANNEL] = 6
    record[ts.WIFI_BSSID : ts.WIFI_BSSID + 6] = bytes.fromhex("a1b2c3d4e5f6")
    record[ts.IPV4_ADDRESS : ts.IPV4_ADDRESS + 8] = bytes([192, 168, 0, 52, 192, 168, 0, 1])
    return ts.with_crc(bytes(record))


class SettingsRecordTests(unittest.TestCase):
    def test_a_record_is_taken_by_its_checksum_alone_as_settingsload_takes_one(self):
        record = default_record()
        self.assertTrue(ts.taken(record))
        other = bytearray(record)
        struct.pack_into("<H", other, 0, ts.CFG_HOLDER + 1)   # another build's holder: taken, then defaults
        self.assertTrue(ts.taken(ts.with_crc(bytes(other))))
        other[200] ^= 1
        self.assertFalse(ts.taken(bytes(other)))
        self.assertFalse(ts.taken(b"\xff" * ts.SIZE))
        self.assertFalse(ts.taken(bytes(ts.SIZE)), "a checksum of 0 is never taken")
        self.assertFalse(ts.taken(record[:-1]))

    def test_the_quick_power_cycle_reset_is_turned_off_alone(self):
        record = default_record()
        off = ts.no_power_cycle_reset(record)
        self.assertEqual(struct.unpack_from("<I", off, ts.FLAG3)[0], 1 << 15)   # SetOption65, flag3 bit 15
        self.assertEqual(ts.problems(off), [])
        self.assertEqual([index for index in range(ts.SIZE - 4) if off[index] != record[index]], [ts.FLAG3 + 1])

    def test_a_backup_decodes_to_the_record_and_back(self):
        record = default_record()
        self.assertEqual(ts.decode_backup(ts.encode_backup(record)), record)
        self.assertNotEqual(ts.encode_backup(record)[2:40], record[2:40])  # it is obscured

    def test_a_backup_with_driver_files_has_a_header_to_skip(self):
        record = default_record()
        body = bytearray(b"/.settings".ljust(14, b"\0") + struct.pack("<H", 4096 + 32) + record + bytes(16))
        for index in range(18, len(body)):
            body[index] ^= (ts.CONFIG_FILE_XOR + index) & 0xFF
        self.assertEqual(ts.decode_backup(bytes(body)), record)

    def test_a_backup_is_obscured_as_tasmota_does_it(self):
        # settings.ino: every byte from the third XORed with 0x5A plus its offset.
        self.assertEqual(ts.encode_backup(bytes(ts.SIZE))[:4], bytes([0, 0, 0x5C, 0x5D]))

    def test_only_a_whole_record_is_encoded_or_checksummed(self):
        for size in (ts.SIZE - 1, ts.SIZE + 1):
            with self.assertRaises(ts.SettingsError):
                ts.encode_backup(bytes(size))
            with self.assertRaises(ts.SettingsError):
                ts.with_crc(bytes(size))

    def test_a_template_has_no_network_in_it(self):
        configured = ts.fill(ts.make_template(default_record()), "Home", "secret password")
        template = ts.make_template(configured)
        for index in (ts.SET_STASSID1, ts.SET_STAPWD1):
            self.assertEqual(ts.text(template, index), "")
        self.assertNotIn(b"secret", template)
        self.assertEqual(template[ts.WIFI_CHANNEL : ts.WIFI_CHANNEL + 7], bytes(7))
        self.assertEqual(template[ts.IPV4_ADDRESS : ts.IPV4_ADDRESS + 20], ts.IPV4_DEFAULTS)
        self.assertEqual(ts.problems(template), [])

    def test_filling_puts_the_network_in_and_keeps_every_other_setting(self):
        template = ts.make_template(default_record())
        record = ts.fill(template, "Home & Garden", "p@ss word")
        self.assertEqual(ts.text(record, ts.SET_STASSID1), "Home & Garden")
        self.assertEqual(ts.text(record, ts.SET_STAPWD1), "p@ss word")
        self.assertEqual(ts.text(record, 8), "%s-%04d")      # hostname, after both
        self.assertEqual(ts.text(record, 13), "DVES_%06X")
        self.assertEqual(ts.problems(record), [])
        self.assertEqual(record[ts.TEXT_POOL + ts.TEXT_POOL_SIZE :ts.CRC32],
                         template[ts.TEXT_POOL + ts.TEXT_POOL_SIZE :ts.CRC32])

    def test_a_name_is_written_out_and_the_rest_kept(self):
        template = ts.make_template(default_record())
        named = ts.named(template, "autoflash-recovery-CDEF")
        self.assertEqual(ts.text(named, ts.SET_HOSTNAME), "autoflash-recovery-CDEF")
        self.assertEqual(ts.text(named, 13), "DVES_%06X")
        self.assertEqual(ts.problems(named), [])  # the bridge checks the checksum first
        record = ts.fill(named, "Home", "pw")
        self.assertEqual(ts.text(record, ts.SET_HOSTNAME), "autoflash-recovery-CDEF")

    def test_awake_sets_setoption127_and_keeps_every_other_setting(self):
        template = ts.named(ts.make_template(default_record()), "autoflash-recovery-CDEF")
        awake = ts.awake(template)
        flags = struct.unpack_from("<I", awake, ts.FLAG5)[0]
        self.assertEqual(flags, struct.unpack_from("<I", template, ts.FLAG5)[0] | 1 << 13)  # SetOption127
        self.assertEqual(awake[:ts.FLAG5], template[:ts.FLAG5])
        self.assertEqual(awake[ts.FLAG5 + 4:ts.CRC32], template[ts.FLAG5 + 4:ts.CRC32])
        self.assertEqual(ts.problems(awake), [])  # the bridge checks the checksum first
        self.assertEqual(ts.awake(awake), awake)

    def test_a_wifi_name_and_password_fit_tasmotas_fields(self):
        template = ts.make_template(default_record())
        ts.fill(template, "A" * 32, "B" * 64)
        for ssid, password in (("", "pw"), ("A" * 33, "pw"), ("Home", "B" * 65)):
            with self.assertRaises(ts.SettingsError, msg=(ssid, password)):
                ts.fill(template, ssid, password)

    def test_a_name_is_one_to_32_bytes(self):
        template = ts.make_template(default_record())
        for name in ("a", "x" * 32):
            self.assertEqual(ts.text(ts.named(template, name), ts.SET_HOSTNAME), name)

    def test_a_name_with_a_format_in_it_is_refused(self):
        # Tasmota would take it for its own default instead.
        template = ts.make_template(default_record())
        for name in ("autoflash-recovery-%4X", "", "x" * 33):
            with self.assertRaises(ts.SettingsError, msg=name):
                ts.named(template, name)

    def test_a_full_pool_is_refused_not_truncated(self):
        crowded = default_record(DEFAULT_TEXTS + [b"x" * 560])
        with self.assertRaises(ts.SettingsError):
            ts.fill(ts.make_template(crowded), "A" * 32, "B" * 64)

    def test_problems_are_named(self):
        record = bytearray(default_record())
        record[ts.CONFIG_VERSION] = 1
        self.assertTrue(any("ESP32-C3" in p for p in ts.problems(bytes(record))))
        self.assertTrue(any("checksum" in p for p in ts.problems(bytes(record))))
        record = bytearray(default_record())
        record[ts.TEXT_POOL : ts.TEXT_POOL + ts.TEXT_POOL_SIZE] = b"x" * ts.TEXT_POOL_SIZE  # no entry ends
        self.assertIn("its text settings are not in Tasmota's format", ts.problems(ts.with_crc(bytes(record))))

    def test_the_version_reads_as_tasmota_writes_it(self):
        self.assertEqual(ts.version_text(ts.version(default_record())), "15.1.0.0")
        self.assertEqual(ts.version_text(0x0F060001), "15.6.0.1")


class PinnedReleaseTests(unittest.TestCase):
    """The committed template only fits the releases it was checked against."""

    HOW = (" The Tasmota settings template was checked against the previous pin. "
           "Before updating the constants in tools/autoflash/tasmota_settings.py: compare "
           "tasmota_types.h (TSettings offsets), tasmota.h (SettingsTextIndex), "
           "settings_text_size, CFG_HOLDER and SettingsDelta between the template's "
           "release and the new firmware; then capture a new template with "
           "tools/espressif/capture_tasmota_template.py from a device running that release, test "
           "it with --verify, and update artifacts/ and SHA256SUMS. Until then no conversion "
           "goes to Tasmota from Sonoff's firmware. See archive/docs/reference/automatic-wifi.md.")

    def test_the_committed_template_loads_and_is_pinned(self):
        for chip in (chips.ESP32C3, chips.ESP32):
            template, reason = ts.load_template(ROOT, chip)
            self.assertIsNotNone(template, reason)
        name = ts.template_path(ROOT).name
        self.assertIn(name, (ROOT / "artifacts" / "SHA256SUMS").read_text())

    def test_the_layout_fits_the_record_tasmota_wrote(self):
        # The committed template was read off a device: Tasmota's own defaults
        # where this module says its settings are, and no network to strip.
        template = ts.template_path(ROOT).read_bytes()
        self.assertEqual(ts.problems(template), [])
        self.assertTrue(ts.text(template, 0).startswith("http://ota.tasmota.com/"))
        self.assertEqual(ts.text(template, ts.SET_HOSTNAME), "%s-%04d")
        self.assertEqual(ts.make_template(template), template)

    def test_each_committed_template_sleeps_until_made_awake(self):
        # Tasmota's own defaults, as captured: SetOption127 off, Sleep 50.
        for chip in (chips.ESP32C3, chips.ESP32):
            template = ts.template_path(ROOT, chip).read_bytes()
            self.assertFalse(struct.unpack_from("<I", template, ts.FLAG5)[0] & ts.WIFI_NO_SLEEP, chip.key)
            self.assertTrue(struct.unpack_from("<I", ts.awake(template), ts.FLAG5)[0] & ts.WIFI_NO_SLEEP)
            self.assertEqual(ts.problems(ts.awake(template), chip.config_version), [])

    def test_the_esp8266s_template_keeps_tasmotas_quick_power_cycle_reset(self):
        # As captured, SetOption65 off: the reset on, Tasmota's default, which
        # lite is given off (no_power_cycle_reset) and F4 puts back.
        template = ts.template_path(ROOT, chips.ESP8266).read_bytes()
        self.assertFalse(struct.unpack_from("<I", template, ts.FLAG3)[0] & ts.NO_POWER_CYCLE_RESET)
        self.assertTrue(struct.unpack_from("<I", ts.no_power_cycle_reset(template), ts.FLAG3)[0]
                        & ts.NO_POWER_CYCLE_RESET)

    def test_a_template_missing_or_of_another_release_is_not_used(self):
        with tempfile.TemporaryDirectory() as directory:
            self.assertEqual(ts.load_template(directory), (None, "no Tasmota settings template has been captured yet"))
            saved = ts.template_path(directory)
            saved.parent.mkdir()
            other = bytearray(ts.template_path(ROOT).read_bytes())
            struct.pack_into("<I", other, 8, 0x0F050000)
            saved.write_bytes(ts.with_crc(bytes(other)))
            found, reason = ts.load_template(directory)
        self.assertIsNone(found)
        self.assertEqual(reason, f"the saved template is not usable: it is from Tasmota {ts.version_text(0x0F050000)}")
        self.assertEqual(ts.load_template(ROOT)[1], "")

    def test_a_template_with_wifi_in_it_is_not_used(self):
        template = ts.template_path(ROOT).read_bytes()
        for ssid, password in (("Home", ""), ("Home", "secret")):
            with tempfile.TemporaryDirectory() as directory:
                saved = ts.template_path(directory)
                saved.parent.mkdir()
                saved.write_bytes(ts.fill(template, ssid, password))
                found, reason = ts.load_template(directory)
            self.assertIsNone(found)
            self.assertIn("still has Wi-Fi details", reason)


class NvsTests(unittest.TestCase):
    """The NVS the helper writes on the way to Tasmota (helper.tasmota_settings_nvs):
    the record alone, where Tasmota loads it."""

    def test_the_record_is_where_tasmota_loads_it(self):
        from tools.espressif import inspect_stock_nvs
        record = ts.fill(ts.awake(default_record()), "Home-2G", "a secret")
        image = ts.nvs(record, 0x5000)
        self.assertEqual(len(image), 0x5000)
        names, values = inspect_stock_nvs.parse(image)
        space = next(index for index, name in names.items() if name == ts.NVS_NAMESPACE)
        self.assertEqual(values[(space, ts.NVS_KEY)].data, record)

    def test_only_a_whole_record_goes_in(self):
        with self.assertRaises(ts.SettingsError):
            ts.nvs(b"short", 0x5000)

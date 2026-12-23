"""What a device's networks are called (tools/autoflash/names.py): its own setup
network, and the names a person finds it by."""
import dataclasses
import re
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from tools.autoflash import kinds, names, prompts
from tools.autoflash.state import RunState


class SetupNetworkTestCase(unittest.TestCase):
    def ctx(self, mac="12:34:56:ab:cd:ef", kind="sonoff-s60"):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        state = RunState.open(Path(directory.name))
        state.set_input("device_kind", kind)   # an S60, the ESP32-C3 whose names these are
        if mac:
            state.set_input("device_mac", mac)
        return SimpleNamespace(state=state)


class NamesTests(SetupNetworkTestCase):
    def test_this_devices_names_are_known_from_its_mac(self):
        # Converted: its name, whatever the device. Started from its defaults:
        # Tasmota's own name. And ESP-IDF's default - the hotspot's MAC, one more.
        self.assertEqual(names.setup_networks(self.ctx()), ("tasmota-abcdef", "tasmota-ABCDEF-", "ESP_ABCDF0"))
        self.assertEqual(names.setup_network_hint(self.ctx()),
                         "tasmota-abcdef, tasmota-ABCDEF-NNNN, or ESP_ABCDF0")
        self.assertEqual(names.final_name(self.ctx(), names.TASMOTA_PREFIX), "tasmota-abcdef")
        self.assertEqual(names.final_name(self.ctx(), names.ESPHOME_PREFIX), "esphome-abcdef")
        # Every firmware of this project's part way through: one name, from
        # the last two bytes of the device's own MAC.
        self.assertEqual(names.our_setup_network(self.ctx()), "autoflash-recovery-CDEF")
        # And by the names it had before: the installer before 4.4.4 and 4.4.3.
        self.assertEqual(names.bridge_networks(self.ctx()),
                         ("autoflash-recovery-CDEF", "Sonoff-Setup-CDEF", "S60-OTA-Bridge"))
        # ESPHome's has its name, as Tasmota's; and the names 1.1.0's and
        # earlier builds' had.
        self.assertEqual(names.esphome_network_hint(self.ctx()), "esphome-abcdef")
        self.assertEqual(names.esphome_networks(self.ctx()),
                         ("esphome-abcdef", "Sonoff-Setup-CDEF", "sonoff-s60-"))

    def test_a_classic_esp32s_default_name_is_its_own_mac(self):
        # Seen in the emulator on the POW Elite and TH Elite: ESP_ and the
        # Wi-Fi MAC itself, not the hotspot's.
        ctx = self.ctx()
        ctx.state.set_input("device_kind", "sonoff-pow-elite")
        self.assertEqual(names.setup_networks(ctx)[2], "ESP_ABCDEF")
        self.assertEqual(names.setup_network_hint(ctx), "tasmota-abcdef, tasmota-ABCDEF-NNNN, or ESP_ABCDEF")

    def test_esphome_with_no_earlier_build_goes_by_its_name_alone(self):
        # Every kind but the S60 had no earlier ESPHome build, so no old names:
        # an empty one, as a prefix, would take the home Wi-Fi - the first
        # network listed - for ESPHome's own.
        for mac, wanted in (("12:34:56:ab:cd:ef", ("esphome-abcdef",)), (None, ("esphome-",))):
            ctx = self.ctx(mac=mac)
            ctx.state.set_input("device_kind", "sonoff-pow-elite")
            self.assertEqual(names.esphome_networks(ctx), wanted)
            self.assertIsNone(prompts._best_ssid(["HomeWifi", "Neighbour"], names.esphome_networks(ctx)))

    def test_an_esp8266s_default_name_is_its_own_mac(self):
        # Its SDK's parameters hold ESP_ and the Wi-Fi MAC's last three bytes
        # (tools/espressif/emulator/esp8266/flash.py, AP_SSID), its access
        # point's MAC the same but for the first byte: never the C3's plus one.
        # Its kind is not ready yet: taken as the emulator's tooling takes it.
        patch = mock.patch.object(kinds, "ALL", kinds.EVERY)
        patch.start()
        self.addCleanup(patch.stop)
        ctx = self.ctx(kind="sonoff-s20")
        self.assertEqual(names.setup_networks(ctx)[2], "ESP_ABCDEF")
        self.assertEqual(names.setup_network_hint(ctx), "tasmota-abcdef, tasmota-ABCDEF-NNNN, or ESP_ABCDEF")

    def test_one_more_carries_into_the_next_byte(self):
        self.assertEqual(names.setup_networks(self.ctx("12-34-56-AB-FF-FF"))[2], "ESP_AC0000")

    def test_without_the_mac_any_devices_will_do(self):
        self.assertEqual(names.setup_networks(self.ctx(mac=None)), ("tasmota-",))
        self.assertEqual(names.setup_network_hint(self.ctx(mac=None)), "tasmota-xxxxxx or tasmota-XXXXXX-NNNN")
        self.assertEqual(names.esphome_network_hint(self.ctx(mac=None)), "esphome-xxxxxx")
        self.assertEqual(names.bridge_networks(self.ctx(mac=None)),
                         ("autoflash-recovery-", "Sonoff-Setup-", "S60-OTA-Bridge"))
        self.assertEqual(names.esphome_networks(self.ctx(mac=None)), ("esphome-", "Sonoff-Setup-", "sonoff-s60-"))


ROOT = Path(__file__).resolve().parents[2]


class OneNamingSourceTests(unittest.TestCase):
    """The names made from a MAC alone, which the tool, the suites and the
    firmware this project builds all go by."""

    MAC = "12:34:56:ab:cd:ef"
    OCTETS = (0x12, 0x34, 0x56, 0xAB, 0xCD, 0xEF)

    def test_the_names_from_a_mac(self):
        self.assertEqual(names.interim_name(self.MAC), "autoflash-recovery-CDEF")
        self.assertEqual(names.converted_name("12-34-56-AB-CD-EF", names.TASMOTA_PREFIX), "tasmota-abcdef")
        self.assertEqual(names.converted_name(self.MAC, names.OPENBEKEN_PREFIX), "openbeken-abcdef")
        for chip, wanted in (("esp32c3", "ESP_ABCDF0"), ("esp32", "ESP_ABCDEF"), ("esp8266", "ESP_ABCDEF")):
            with self.subTest(chip=chip):
                self.assertEqual(names.default_network(self.MAC, chip), wanted)

    def test_the_names_of_earlier_releases(self):
        # The installer's and the movers', on every kind; the first ESPHome
        # builds' only on the S60, the one kind that had them.
        earlier = {"Sonoff-Setup-CDEF", "S60-OTA-Bridge-CDEF", "s60-ota-bridge", "sonoff-s60-mover-abcdef"}
        self.assertEqual(names.legacy_names(self.MAC, kinds.SONOFF_S60), {*earlier, "sonoff-s60-abcdef"})
        self.assertEqual(names.legacy_names(self.MAC, kinds.SONOFF_POW_ELITE), earlier)
        self.assertEqual(names.numbered_prefixes(self.MAC), ("tasmota-ABCDEF-", "s60-recovery-", "x"))
        # A Beken device was first converted by 2.3.0, under today's names.
        self.assertEqual(names.legacy_names(self.MAC, kinds.SONOFF_S61), frozenset())

    def test_each_firmwares_name_at_a_runs_end(self):
        self.assertEqual(names.firmware_name(self.MAC, "openbeken", kinds.SONOFF_S61), "openbeken-abcdef")
        self.assertEqual(names.firmware_name(self.MAC, "tasmota", kinds.SONOFF_S60), "tasmota-abcdef")
        # Sonoff's own, not made from the MAC: as the emulators' DHCP logs show it.
        self.assertEqual(names.firmware_name(self.MAC, "sonoff", kinds.SONOFF_S60), "espressif")
        self.assertEqual(names.firmware_name(self.MAC, "sonoff", kinds.SONOFF_S61), "wlan0")
        self.assertEqual(names.firmware_name(self.MAC, "sonoff", kinds.SONOFF_BASIC_1GS), "wlan0")
        # An ESP8266's, its SDK's default, from the MAC (seen on an S20's 3.8.2).
        self.assertEqual(names.firmware_name(self.MAC, "sonoff", kinds.SONOFF_S20), "ESP_ABCDEF")
        self.assertEqual(names.firmware_name(self.MAC, "tasmota", kinds.SONOFF_S20), "tasmota-abcdef")
        # None where none is known, and for what names no device: a readout,
        # or a family or firmware the tool has not.
        self.assertIsNone(names.firmware_name(self.MAC, "sonoff", dataclasses.replace(kinds.SONOFF_S61,
                                                                                      family="tuya")))
        for firmware in ("readout", "made-up"):
            with self.subTest(firmware=firmware):
                self.assertIsNone(names.firmware_name(self.MAC, firmware, kinds.SONOFF_S61))

    def test_a_kinds_own_sonoff_name_before_its_familys(self):
        # The Orb Socket's 1.0.4 asks DHCP as sonoffws01- and its whole Wi-Fi
        # MAC, lower case, whatever way the MAC is written (seen in the Beken
        # emulator); its converted names are every Beken device's.
        for mac in (self.MAC, "12-34-56-AB-CD-EF", "123456ABCDEF"):
            with self.subTest(mac=mac):
                self.assertEqual(names.firmware_name(mac, "sonoff", kinds.SONOFF_WS01), "sonoffws01-123456abcdef")
        self.assertEqual(names.firmware_name(self.MAC, "openbeken", kinds.SONOFF_WS01), "openbeken-abcdef")
        self.assertEqual(names.firmware_name(self.MAC, "esphome", kinds.SONOFF_WS01), "esphome-abcdef")
        # Every other kind goes by its family's.
        self.assertEqual({kind.key for kind in kinds.EVERY if kind.sonoff_name_prefix},
                         {kinds.SONOFF_WS01.key, kinds.SONOFF_WS01_TYPE_E.key})

    def test_tasmotas_own_names(self):
        # Any device's, as join.name_with_the_wifi looks for one.
        self.assertTrue(names.is_tasmota_own_name("tasmota-ABCDEF-1234"))
        self.assertTrue(names.is_tasmota_own_name("tasmota-123456-0001"))
        for name in ("tasmota-abcdef-1234", "tasmota-abcdef", "tasmota-ABCDEF-12345", "x-ABCDEF-1234",
                     "tasmota-ABCDEF-1234\n"):
            with self.subTest(name=name):
                self.assertFalse(names.is_tasmota_own_name(name))
        # This device's, and an earlier release's numbered names.
        for name in ("tasmota-ABCDEF-1234", "s60-recovery-0042", "x0042"):
            with self.subTest(name=name):
                self.assertTrue(names.is_numbered(name, self.MAC))
        for name in ("tasmota-123456-1234", "s60-recovery-42", "x", "xyz0042"):
            with self.subTest(name=name):
                self.assertFalse(names.is_numbered(name, self.MAC))

    def format_in(self, path: str, pattern: str) -> str:
        found = re.search(pattern, (ROOT / path).read_text(encoding="utf-8"))
        self.assertIsNotNone(found, f"{pattern} in {path}")
        return found.group(1)

    def test_the_helper_names_itself_as_the_tool_looks_for_it(self):
        # One core for every chip's helper: its name, from the last two bytes.
        name_format = self.format_in("firmware/helper/core/helper_core.c", r'#define BRIDGE_NAME_FORMAT "([^"]+)"')
        self.assertEqual(name_format % self.OCTETS[4:], names.interim_name(self.MAC))

    def test_openbeken_names_itself_as_the_tool_says(self):
        name_format = self.format_in("tools/beken/openbeken/drv_autoflash.c",
                                     r'snprintf\(name, sizeof\(name\), "([^"]+)", mac\[3\], mac\[4\], mac\[5\]\)')
        self.assertEqual(name_format % self.OCTETS[3:], names.converted_name(self.MAC, names.OPENBEKEN_PREFIX))
        self.assertTrue(name_format.startswith(names.OPENBEKEN_PREFIX))


if __name__ == "__main__":
    unittest.main()

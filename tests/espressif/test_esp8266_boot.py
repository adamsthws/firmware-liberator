"""esp8266_boot.py: the flash's layout from its size map, the SDK parameters'
live copy, and the boot parameter encoded and read as boot_v1.7 reads it.
The parameter values are those the emulator's boot.bin was seen to act on."""

import unittest
from unittest import mock

from tools.espressif import esp8266_boot as boot
from tools.espressif.emulator import public_dump
from tools.espressif.emulator.esp8266 import flash

# Sonoff S26R2's public dump, where esp8266-emu.sh flash has fetched it.
DONOR = public_dump.CACHE / flash.DONOR.file

# A Sonoff S26R2's boot parameter, made up but in its shape: normal mode, user1.
STOCK = bytes.fromhex("fce7ffffffffffff") + b"\xff" * 8
ONE_MB = boot.layout_of(2)


def sector0(version: str) -> bytes:
    """A boot.bin's sector 0 printing `version`, made up but in its shape."""
    return (b"\xe9\x03\x03\x20" + b"\0" * 100 + b"\n2nd boot version : " + version.encode() + b"\n"
            + b"  SPI Speed      : ").ljust(4096, b"\xff")


SONOFF_BOOT = sector0("1.7(5d6f877)")


def tried(sector: bytes, number: int):
    """PROBE_TESTED as if the made-up `sector` were the image tried."""
    return mock.patch.dict(boot.PROBE_TESTED, {(boot.boot_version(sector), boot.sector_hash(sector)): number},
                           clear=True)


def flash_with_map(size_map: int, size: int) -> bytearray:
    """An erased flash of `size` with a boot loader's header naming `size_map`."""
    out = bytearray(b"\xff" * size)
    out[0:4] = bytes([0xE9, 0x03, 0x03, size_map << 4])
    return out


class LayoutTests(unittest.TestCase):
    def test_each_size_has_its_parameters_and_user2(self):
        # (map, size, the two copies, the flag, user2): port.c's flash_size /
        # 4096 - 3, and user2 as the NONOS SDK's flash maps place it.
        for size_map, size, params, flag, user2 in (
                (2, 0x100000, (0xFD000, 0xFE000), 0xFF000, 0x81000),
                (3, 0x200000, (0x1FD000, 0x1FE000), 0x1FF000, 0x81000),
                (5, 0x200000, (0x1FD000, 0x1FE000), 0x1FF000, 0x101000),
                (4, 0x400000, (0x3FD000, 0x3FE000), 0x3FF000, 0x81000),
                (6, 0x400000, (0x3FD000, 0x3FE000), 0x3FF000, 0x101000)):
            with self.subTest(size_map=size_map):
                flash = flash_with_map(size_map, size)
                at = boot.layout(flash)
                self.assertEqual((at.size, at.params, at.flag, at.user2), (size, params, flag, user2))
                self.assertEqual(at.size_map, size_map)
                self.assertEqual((boot.live_params(flash), boot.other_params(flash)), params[::-1])
                flash[flag] = 0
                self.assertEqual((boot.live_params(flash), boot.other_params(flash)), params)
                flash[flag] = 1   # as a Sonoff's: 01 ff ff ff
                self.assertEqual(boot.live_params(flash), params[1])

    def test_a_map_with_no_second_slot_or_no_loader_is_refused(self):
        for size_map in (1, 7, 15):
            with self.subTest(size_map=size_map), self.assertRaisesRegex(ValueError, "two user slots"):
                boot.layout(flash_with_map(size_map, 0x100000))
        with self.assertRaisesRegex(ValueError, "no boot loader"):
            boot.live_params(b"\xff" * 0x100000)


class ChoiceTests(unittest.TestCase):
    def test_normal_mode_names_a_user_slot(self):
        self.assertEqual(boot.chosen(STOCK, ONE_MB), boot.Choice(False, 0x1000, 0x81000))
        user2 = boot.normal(STOCK, user2=True)
        self.assertEqual(user2[:8].hex(), "fde7ffffffffffff")           # seen to start user2 @ 81000
        self.assertEqual(boot.chosen(user2, ONE_MB), boot.Choice(False, 0x81000, 0x1000))
        self.assertEqual(boot.chosen(boot.normal(user2, user2=False), ONE_MB), boot.Choice(False, 0x1000, 0x81000))
        self.assertEqual(boot.chosen(user2, boot.layout_of(5)), boot.Choice(False, 0x101000, 0x1000))

    def test_normal_mode_is_written_in_the_form_its_version_is_read_in(self):
        # boot_v1.2's (2, or 0x1f as the SDK also writes): the slot in byte
        # 0's whole low nibble, the rest kept. 3 to 7: usr_bin 0 or 1 with
        # boot_status set, normal mode, as the stock updater leaves it.
        for version in (2, 0x1F):
            param = bytes([0xFD, version]) + STOCK[2:]
            with self.subTest(version=version):
                self.assertEqual(boot.normal(param, user2=False)[:2], bytes([0xF0, version]))
                self.assertEqual(boot.normal(param, user2=True)[:2], bytes([0xF1, version]))
                self.assertEqual(boot.normal(param, user2=True)[2:], param[2:])
        for version in range(3, 8):
            param = bytes([0xF8, 0x60 | version]) + STOCK[2:]
            with self.subTest(version=version):
                self.assertEqual(boot.normal(param, user2=False)[:2], bytes([0xFC, 0xE0 | version]))
                self.assertEqual(boot.normal(param, user2=True)[:2], bytes([0xFD, 0xE0 | version]))

    def test_normal_mode_is_never_written_in_a_version_whose_reading_is_not_known(self):
        for version in (0, 1, 8, 0x1E):
            param = bytes([0xFC, 0xE0 | version]) + STOCK[2:]
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, f"version {version}:"):
                boot.normal(param, user2=False)

    def test_normal_mode_follows_port_c_for_each_usr_bin_and_status(self):
        # byte 0's low 3 bits (usr_bin, boot_status) -> the slot started.
        for low, start in ((0, 0x81000), (1, 0x1000), (2, 0x81000), (3, 0x81000),
                           (4, 0x1000), (5, 0x81000), (6, 0x1000), (7, 0x1000)):
            with self.subTest(low=low):
                param = bytes([0xF8 | low]) + STOCK[1:]
                self.assertEqual(boot.chosen(param, ONE_MB).start, start)

    def test_a_version_not_seen_is_refused(self):
        for version in (2, 8, 0x1F):
            param = STOCK[:1] + bytes([0xE0 | version]) + STOCK[2:]
            with self.subTest(version=version), self.assertRaisesRegex(ValueError, f"version {version}:"):
                boot.chosen(param, ONE_MB)
        with self.assertRaisesRegex(ValueError, "version 4:"):
            boot.chosen(boot.enhanced(STOCK[:1] + b"\xe4" + STOCK[2:], 0xA6000, 0x1000), ONE_MB)

    def test_a_boot_bin_before_1_7_is_read_as_the_stock_updater_writes_it_and_no_other_way(self):
        for version in range(3, 7):
            param = STOCK[:1] + bytes([0xE0 | version]) + STOCK[2:]
            for user2, start in ((False, 0x1000), (True, 0x81000)):
                with self.subTest(version=version, user2=user2):
                    self.assertEqual(boot.chosen(boot.normal(param, user2=user2), ONE_MB).start, start)
            for low in (0, 1, 2, 3, 6, 7):
                with self.subTest(version=version, low=low), self.assertRaisesRegex(ValueError, f"version {version}:"):
                    boot.chosen(bytes([0xF8 | low]) + param[1:], ONE_MB)

    def test_enhanced_mode_starts_any_address_and_falls_back(self):
        high = boot.enhanced(STOCK, 0xA6000, 0x1000)
        self.assertEqual(high[:8].hex(), "fc6700100000600a")           # seen: "enhance boot mode ... @ a6000"
        self.assertEqual(high[8:], STOCK[8:])
        self.assertEqual(boot.chosen(high, ONE_MB), boot.Choice(True, 0xA6000, 0x1000))
        # Byte 0 bit 2 cleared, as boot.bin clears it giving up on the start:
        # the fallback ("reboot to try backup bin", then @ 1000).
        gave_up = bytes([high[0] & ~4 & 0xFF]) + high[1:]
        self.assertEqual(boot.chosen(gave_up, ONE_MB).start, 0x1000)

    def test_the_probe_starts_a_helper_whichever_mode_reads_it(self):
        with tried(SONOFF_BOOT, 7):
            for current in (boot.USER1, ONE_MB.user2):
                with self.subTest(current=hex(current)):
                    probe = boot.probe(SONOFF_BOOT, STOCK, current, 0xA6000, ONE_MB)
                    self.assertEqual(probe[8:], STOCK[8:])
                    self.assertEqual(boot.chosen(probe, ONE_MB), boot.Choice(True, 0xA6000, current))
                    # Read with its enhanced flag ignored, as a boot.bin without
                    # enhanced mode would: the slot the helper runs in.
                    as_normal = probe[:1] + bytes([probe[1] | 0x80]) + probe[2:]
                    self.assertEqual(boot.chosen(as_normal, ONE_MB).start, current)
            self.assertEqual(boot.probe(SONOFF_BOOT, STOCK, 0x81000, 0xA6000, ONE_MB)[:8].hex(), "fd6700100800600a")
            with self.assertRaisesRegex(ValueError, "user1 or user2"):
                boot.probe(SONOFF_BOOT, STOCK, 0xA6000, 0xB0000, ONE_MB)

    def test_the_high_link_is_between_boot_bin_and_the_parameters(self):
        with tried(SONOFF_BOOT, 7):
            for high in (0, 0x800, ONE_MB.params[0], 0xFFFFF):
                with self.subTest(high=hex(high)), self.assertRaisesRegex(ValueError, "outside the flash's apps"):
                    boot.probe(SONOFF_BOOT, STOCK, 0x81000, high, ONE_MB)
            boot.probe(SONOFF_BOOT, STOCK, 0x81000, boot.SECTOR, ONE_MB)
            boot.probe(SONOFF_BOOT, STOCK, 0x81000, ONE_MB.params[0] - boot.SECTOR, ONE_MB)

    def test_the_probe_runs_only_on_a_boot_bin_it_was_run_on(self):
        for version, number in (("1.3(b3)", 3), ("1.4(b1)", 4), ("1.5", 5), ("1.6", 6), ("1.7(5d6f877)", 7)):
            param = STOCK[:1] + bytes([0xE0 | number]) + STOCK[2:]
            with self.subTest(version=version), tried(sector0(version), number):
                self.assertEqual(boot.start_plan(sector0(version), param), "probe")
                probe = boot.probe(sector0(version), param, 0x81000, 0xA6000, ONE_MB)
                self.assertEqual(probe[1] & 0x1F, number)            # its own version, kept
                # The same version string on another image, or the image on
                # another flash layout, is not one tried.
                other = bytearray(sector0(version)); other[200] ^= 1
                self.assertEqual(boot.start_plan(bytes(other), param), "option-a")
                two_mb = bytearray(sector0(version)); two_mb[3] = 0x50
                self.assertEqual(boot.start_plan(bytes(two_mb), param), "option-a")
                # Flash mode, size and frequency set per device are not the image.
                self.assertEqual(boot.sector_hash(bytes(b"\xe9\x03\x02\x2f") + sector0(version)[4:]),
                                 boot.sector_hash(sector0(version)))
        # boot_v1.2 refuses the probe's parameter and starts nothing; a
        # version not tried, or none to read, is not guessed at.
        with tried(sector0("1.7(5d6f877)"), 7):
            for sector in (sector0("1.2"), sector0("1.8"), sector0("1.7(abcdef0)"), b"\xff" * 4096):
                with self.subTest(sector=sector[105:125]):
                    self.assertEqual(boot.start_plan(sector, STOCK), "option-a")
                    with self.assertRaisesRegex(ValueError, "not one the probe was run on"):
                        boot.probe(sector, STOCK, 0x81000, 0xA6000, ONE_MB)

    def test_the_probe_runs_only_on_the_layout_it_was_tried_on(self):
        with tried(SONOFF_BOOT, 7):
            for size_map in (3, 4, 5, 6):
                with self.subTest(size_map=size_map), self.assertRaisesRegex(ValueError, "layout"):
                    boot.probe(SONOFF_BOOT, STOCK, boot.USER1, 0xA6000, boot.layout_of(size_map))

    def test_a_parameter_of_another_version_is_never_written(self):
        # 1.6's own boot.bin with a parameter of 1.7's version: a boot.bin up
        # to 1.6 rewrites such a parameter to user1 as it starts.
        with tried(sector0("1.6"), 6):
            self.assertEqual(boot.start_plan(sector0("1.6"), STOCK), "option-a")
            with self.assertRaisesRegex(ValueError, "version 7"):
                boot.probe(sector0("1.6"), STOCK, 0x81000, 0xA6000, ONE_MB)

    @unittest.skipUnless(DONOR.is_file(), "the S26R2's public dump is not fetched (esp8266-emu.sh flash fetches it)")
    def test_sonoffs_boot_bin_is_the_1_7_tried(self):
        """Needs the S26R2's public dump that `esp8266-emu.sh flash` fetches into
        captures/; tests/run.py's own captures/ has none, so there it skips.
        Run alone: .venv/bin/python -m unittest tests.espressif.test_esp8266_boot"""
        sector = DONOR.read_bytes()[:boot.SECTOR]
        self.assertEqual(boot.boot_version(sector), "1.7(5d6f877)")
        self.assertEqual(boot.PROBE_TESTED.get(("1.7(5d6f877)", boot.sector_hash(sector))), 7)
        self.assertEqual(boot.start_plan(sector, STOCK), "probe")

    def test_the_probes_outcome_is_the_link_that_came_up(self):
        self.assertTrue(boot.probe_outcome(0xA6000, 0x81000, 0xA6000))
        self.assertFalse(boot.probe_outcome(0x81000, 0x81000, 0xA6000))
        with self.assertRaisesRegex(ValueError, "not safe"):
            boot.probe_outcome(0x1000, 0x81000, 0xA6000)

    def test_the_version_boot_bin_prints_is_read_from_its_whole_sector_0(self):
        self.assertEqual(boot.boot_version(sector0("1.7(5d6f877)")), "1.7(5d6f877)")
        self.assertIsNone(boot.boot_version(b"\xff" * 4096))
        self.assertIsNone(boot.boot_version(sector0("1.7(5d6f877)")[:2048]))       # not a whole sector
        unended = (b"\xe9\x03\x03\x20" + b"\0" * 100).ljust(4096 - 22, b"\xff") + b"2nd boot version : 1.7"
        self.assertIsNone(boot.boot_version(unended))
        # Nothing past the sector is read.
        self.assertIsNone(boot.boot_version(b"\xff" * 4096 + b"2nd boot version : 1.7\n"))

    def test_no_address_beyond_24_bits(self):
        with self.assertRaises(ValueError):
            boot.enhanced(STOCK, 1 << 24, 0x1000)


if __name__ == "__main__":
    unittest.main()

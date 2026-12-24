"""Sonoff's chip seal on an ESP8266 (tools/espressif/esp8266_seal.py), on a
made-up sector for the made-up MAC 12:34:56:ab:cd:ef and the emulator's
flash id."""
import unittest

from tools.espressif import esp8266_boot, esp8266_seal

FLASH_ID = 0x1440EF


def sealed(chip: int, flash: int) -> bytes:
    sector = bytearray(b"\x5a" * 0x1000)
    for at, byte in zip(esp8266_seal.OFFSETS, (chip ^ flash).to_bytes(4, "big")):
        sector[at] = byte
    return bytes(sector)


class SealTests(unittest.TestCase):
    def test_the_chip_id_is_the_macs_last_three_bytes(self):
        self.assertEqual(esp8266_seal.chip_id("12:34:56:ab:cd:ef"), 0xABCDEF)

    def test_a_seal_binds_its_own_chip_and_flash_alone(self):
        sector = sealed(0xABCDEF, FLASH_ID)
        self.assertEqual(esp8266_seal.word(sector), 0xABCDEF ^ FLASH_ID)
        self.assertTrue(esp8266_seal.binds(sector, 0xABCDEF, FLASH_ID))
        self.assertFalse(esp8266_seal.binds(sector, 0xABCDEE, FLASH_ID), "another chip")
        self.assertFalse(esp8266_seal.binds(sector, 0xABCDEF, 0x1440C8), "another flash")
        self.assertEqual(esp8266_seal.AT, 0xF8000)

    def test_the_flash_chip_it_was_made_with_is_read_for_its_own_chip_alone(self):
        sector, size = sealed(0xABCDEF, FLASH_ID), 0x100000
        self.assertEqual(esp8266_seal.flash_id(sector, 0xABCDEF, size), FLASH_ID)
        self.assertIsNone(esp8266_seal.flash_id(sector, 0x01CDEF, size), "another chip")
        self.assertIsNone(esp8266_seal.flash_id(sector, 0xABCDEF, 0x400000), "a 4 MB flash")
        self.assertEqual(esp8266_seal.flash_id(sealed(0xABCDEF, 0x1640C8), 0xABCDEF, 0x400000), 0x1640C8)
        # A chip larger than its flash is laid out for holds its seal all the same, up to the largest there is.
        for larger in (0x1540C8, 0x1640C8, esp8266_seal.CAPACITY_MOST << 16 | 0x40C8):
            with self.subTest(flash=hex(larger)):
                self.assertEqual(esp8266_seal.flash_id(sealed(0xABCDEF, larger), 0xABCDEF, size), larger)
        self.assertEqual(1 << esp8266_seal.CAPACITY_MOST, max(most for most, _ in esp8266_boot.SIZE_MAPS.values()))
        for none in (0x1340C8, esp8266_seal.CAPACITY_MOST + 1 << 16 | 0x40C8):
            with self.subTest(flash=hex(none)):
                self.assertIsNone(esp8266_seal.flash_id(sealed(0xABCDEF, none), 0xABCDEF, size))
        for word in (0, 0xFFFFFFFF):
            with self.subTest(word=word):
                self.assertIsNone(esp8266_seal.flash_id(esp8266_seal.with_word(sector, word), 0, size))

    def test_a_sector_is_erased_only_where_all_of_it_is(self):
        self.assertTrue(esp8266_seal.erased(b"\xff" * 0x1000))
        for sector in (sealed(0xABCDEF, FLASH_ID), esp8266_seal.with_word(sealed(0xABCDEF, FLASH_ID), 0xFFFFFFFF),
                       bytes(0x1000), b"\xff" * 0xFFF + b"\xfe", b""):
            self.assertFalse(esp8266_seal.erased(sector))

    def test_one_made_anew_binds_its_chip_and_flash_its_filler_erased(self):
        sector = esp8266_seal.sealed(0xABCDEF, FLASH_ID)
        self.assertTrue(esp8266_seal.binds(sector, 0xABCDEF, FLASH_ID))
        self.assertEqual(len(sector), 0x1000)
        self.assertEqual({sector[at] for at in range(0x1000) if at not in esp8266_seal.OFFSETS}, {0xFF})


if __name__ == "__main__":
    unittest.main()

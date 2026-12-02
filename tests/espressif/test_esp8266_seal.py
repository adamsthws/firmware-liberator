"""Sonoff's chip seal on an ESP8266 (tools/espressif/esp8266_seal.py), on a
made-up sector for the made-up MAC 12:34:56:ab:cd:ef and the emulator's
flash id."""
import unittest

from tools.espressif import esp8266_seal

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

    def test_one_made_anew_binds_its_chip_and_flash_its_filler_erased(self):
        sector = esp8266_seal.sealed(0xABCDEF, FLASH_ID)
        self.assertTrue(esp8266_seal.binds(sector, 0xABCDEF, FLASH_ID))
        self.assertEqual(len(sector), 0x1000)
        self.assertEqual({sector[at] for at in range(0x1000) if at not in esp8266_seal.OFFSETS}, {0xFF})


if __name__ == "__main__":
    unittest.main()

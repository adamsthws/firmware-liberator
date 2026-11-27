"""esp8266_image.py: the CRC-32 an ESP8266 user bin ends with."""

import struct
import unittest
import zlib

from tools.espressif import esp8266_image


def gen_appbin_crc(data: bytes) -> int:
    """The last word of a user bin as the NONOS SDK's gen_appbin.py writes it:
    Python 2's signed crc32, less one when negative, else plus one."""
    crc = zlib.crc32(data)
    signed = crc - (1 << 32) if crc & 0x80000000 else crc
    return (abs(signed) - 1 if signed < 0 else signed + 1) & 0xFFFFFFFF


class SealedTests(unittest.TestCase):
    def test_the_seal_is_the_sdks_both_ways_round(self):
        for data in (b"a", b"abc", bytes(range(256)) * 9):
            self.assertEqual(struct.unpack("<I", esp8266_image.sealed(data + b"crc!")[-4:])[0], gen_appbin_crc(data))


if __name__ == "__main__":
    unittest.main()

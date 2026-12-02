"""anonymise.py: the rule for a short value, the replacement of every copy in
every form, and the search after it, the same for every family."""
import base64
import unittest

from tools.autoflash import anonymise


class SweepsTests(unittest.TestCase):
    def test_only_a_value_of_min_len_or_more_and_not_one_byte_over_and_over(self):
        self.assertTrue(anonymise.sweeps(b"pw12"))
        self.assertFalse(anonymise.sweeps(b"pw1"))
        self.assertFalse(anonymise.sweeps(b"0000"))
        taken = anonymise.Taken()
        taken.wifi(name=b"Hm", password=b"secret-1")
        self.assertEqual(list(taken.values), [b"secret-1"])
        self.assertEqual(taken.names, {b"Hm"})   # its PMK still made, however short


class ReplaceTests(unittest.TestCase):
    def test_every_form_is_replaced_at_its_own_length_but_in_the_firmware(self):
        taken = anonymise.Taken(kept=[range(0, 8)])
        taken.value("café-secret", "*" * 12, "a Wi-Fi password")
        value = "café-secret".encode()
        copy = bytearray(value[:8] + b"|" + base64.b64encode(value) + b"|" + anonymise.escaped(value) + b"|" + value)
        before = len(copy)
        anonymise.replace_taken(copy, taken)
        self.assertEqual(len(copy), before)
        self.assertEqual(anonymise.leftovers(bytes(copy), taken, taken.kept), [])

    def test_a_replacement_of_another_length_is_refused(self):
        with self.assertRaises(ValueError):
            anonymise.replace_all(bytearray(b"abcd"), b"abcd", b"ab", [])


class CheckTests(unittest.TestCase):
    def test_what_is_left_is_named_with_its_file_never_its_value(self):
        taken = anonymise.Taken()
        taken.mac(bytes.fromhex("1234560a0b0c"), bytes.fromhex(anonymise.MADE_UP_MAC.replace(":", "")))
        taken.value("1000abcdef", "1000000000", "deviceid")
        with self.assertRaises(anonymise.Missed) as missed:
            anonymise.check({"flash.bin": b"x 1000abcdef", "efuse.bin": bytes.fromhex("0c0b0a563412")}, taken)
        self.assertEqual(str(missed.exception), "the copy still holds deviceid, a MAC in efuse.bin: it is not sent")

    def test_the_familys_own_searches_run_on_the_flash(self):
        taken = anonymise.Taken(checks=[lambda flash: ["the chip seal"] if b"seal" in flash else []])
        anonymise.check({"flash.bin": b"clean", "info.txt": b"seal"}, taken)
        with self.assertRaisesRegex(anonymise.Missed, "the chip seal"):
            anonymise.check({"flash.bin": b"seal"}, taken)


if __name__ == "__main__":
    unittest.main()

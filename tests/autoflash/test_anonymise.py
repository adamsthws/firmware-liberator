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


# A name in several scripts, and one of no letter in any: made up.
NAMES = ("客厅的灯", "Кухня", "Σαλόνι", "éàüß", "リビング", "غرفة", "💡💡", "!?$%&")


class MadeUpTests(unittest.TestCase):
    def test_an_ascii_value_keeps_its_first_character_and_its_shape(self):
        for value, made in (("1000abcdef", "1000000000"), ("12ab-Cd:9.f", "1000-00:0.0"), ("", ""), ("a", "a")):
            self.assertEqual(anonymise.made_up(value), made)
            self.assertEqual(anonymise.made_up(value.encode()), made.encode())

    def test_every_character_of_a_name_in_any_script_is_replaced_its_bytes_as_many(self):
        for name in NAMES:
            with self.subTest(name):
                self.assertEqual(anonymise.made_up(name), "0" * len(name.encode()))
                self.assertEqual(anonymise.made_up(name.encode()), b"0" * len(name.encode()))
        self.assertEqual(anonymise.made_up("Zoë 客厅"), "Z000 000000")
        self.assertEqual(anonymise.made_up("Élise"), "000000")

    def test_such_a_name_is_replaced_and_looked_for_in_every_form(self):
        for name in NAMES:
            for form in anonymise.text_forms(name.encode()):
                with self.subTest(name=name, form=form):
                    taken = anonymise.Taken()
                    taken.value(name, anonymise.made_up(name), "a name")
                    copy = bytearray(b"\xff" * 8 + form + b"\xff" * 8)
                    self.assertEqual(anonymise.leftovers(bytes(copy), taken), ["a name"])
                    anonymise.replace_taken(copy, taken)
                    self.assertEqual(len(copy), len(form) + 16)
                    self.assertEqual(anonymise.leftovers(bytes(copy), taken), [])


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


class Base64WithinTests(unittest.TestCase):
    """A value inside a longer base64 text - a record kept as text, its
    prefix lost - is found and replaced wherever in it it starts."""

    VALUE = b"00000000-1111-2222-3333-444444444444"

    def test_it_is_found_and_replaced_at_every_alignment_in_either_alphabet(self):
        for encode in (base64.b64encode, base64.urlsafe_b64encode):
            for before in range(6):
                with self.subTest(encode=encode.__name__, before=before):
                    text = bytearray(encode(b"?" * before + b'{"key":"' + self.VALUE + b'"}' + b">" * 5))
                    taken = anonymise.Taken()
                    taken.value(self.VALUE, anonymise.made_up(self.VALUE.decode()), "a key")
                    self.assertEqual(anonymise.leftovers(bytes(text), taken), ["a key"])
                    anonymise.replace_taken(text, taken)
                    self.assertEqual(anonymise.leftovers(bytes(text), taken), [])
                    self.assertNotIn(self.VALUE, base64.b64decode(bytes(text).replace(b"-", b"+").replace(b"_", b"/")))

    def test_one_values_forms_replace_anothers_of_its_length_one_for_one(self):
        for length in (4, 6, 9, 36):
            old, new = anonymise.text_forms(b"a" * length), anonymise.text_forms(b"b" * length)
            self.assertEqual([len(form) for form in old], [len(form) for form in new])
        self.assertTrue(all(len(form) >= anonymise.MIN_BASE64_WITHIN for form in anonymise.base64_within(b"x" * 9)))
        self.assertEqual(anonymise.base64_within(b"abcd"), [], "too short to tell from chance anywhere in base64")


class ReprTests(unittest.TestCase):
    def test_what_was_taken_is_never_in_its_repr(self):
        taken = anonymise.Taken()
        taken.value("made-up-secret-value", "m" * 20, "a key")
        taken.wifi(b"made-up-network", b"made-up-password")
        taken.mac(bytes.fromhex("1234560a0b0c"), bytes(6))
        taken.whole[b"made-up-whole-record"] = "a record"
        shown = repr(taken)
        for secret in ("made-up-secret-value", "made-up-network", "made-up-password", "made-up-whole-record",
                       "\\x12\\x34", "x124V"):
            self.assertNotIn(secret, shown)


class MacTests(unittest.TestCase):
    def test_six_bytes_that_are_no_mac_are_not_looked_for(self):
        made = bytes.fromhex(anonymise.MADE_UP_MAC.replace(":", ""))
        for old in (bytes(6), b"\xff" * 6, b"\1" + bytes(5), bytes(5) + b"\1", b"\xff" * 5 + b"\0", b"123456"[:5]):
            taken = anonymise.Taken()
            taken.mac(old, made)
            self.assertEqual(taken.macs, {}, old)
        taken.mac(b"\0\1\2\0\0\0", made)   # an address kept short, but one
        self.assertIn(b"\0\1\2\0\0\0", taken.macs)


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

    def test_its_search_of_another_file_runs_on_that_one_alone(self):
        taken = anonymise.Taken(file_checks={"efuse.bin": lambda data: ["the chip's number"] if b"7" in data else []})
        anonymise.check({"flash.bin": b"7", "info.txt": b"7", "efuse.bin": b""}, taken)
        with self.assertRaisesRegex(anonymise.Missed, "the chip's number in efuse.bin"):
            anonymise.check({"efuse.bin": b"7"}, taken)


class StarFieldTests(unittest.TestCase):
    def starred(self, field: bytes, length: int | None = None) -> tuple[bytes, bytes]:
        """A field between two others, starred: what is left of it, and what was returned."""
        out = bytearray(b"before" + field + b"after")
        text = anonymise.star_field(out, 6, len(field), length)
        self.assertEqual((out[:6], out[-5:]), (b"before", b"after"))
        return bytes(out[6:-5]), text

    def test_a_text_is_starred_whatever_its_length(self):
        for text in (b"x", b"home", b"y" * 32):
            self.assertEqual(self.starred(text.ljust(32, b"\0")), ((b"*" * len(text)).ljust(32, b"\0"), text))

    def test_what_follows_it_in_the_field_goes_too(self):
        # A shorter name written over a longer one leaves that one's end.
        self.assertEqual(self.starred(b"cafe\0network\0\0"), (b"****" + bytes(10), b"cafe"))
        self.assertEqual(self.starred(b"cafenetwork\0", 4), (b"****" + bytes(8), b"cafe"))
        # Nothing, or erased flash, stays as it is.
        self.assertEqual(self.starred(b"cafe\0\xff\xff"), (b"****\0\xff\xff", b"cafe"))

    def test_a_field_cleared_by_its_first_byte_keeps_nothing(self):
        for length in (None, 0, 4):
            self.assertEqual(self.starred(b"\0\0\0\0omeNetwork\0a", length), (bytes(16), b"omeNetwork"))

    def test_a_field_holding_nothing_is_left_as_it_is(self):
        for field in (bytes(8), b"\xff" * 8, bytes(4) + b"\xff" * 4):
            for length in (None, 0, 4):
                self.assertEqual(self.starred(field, length), (field, b""))


if __name__ == "__main__":
    unittest.main()

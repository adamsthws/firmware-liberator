"""public_copies: Sonoff's update file for each kind, pinned, for either family."""

import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import kinds
from tools.autoflash.routes import public_copies
from tools.ewelink import firmware_name


class PublicCopiesTests(unittest.TestCase):
    def test_every_kind_has_one_naming_its_firmware(self):
        # Not an ESP8266 kind: its update file has no wrapper, so no file is
        # named for it, and none of the S20's is published: its way back
        # without a backup takes the file eWeLink offers it alone.
        # Nor one named as unpublished: none is to be had.
        for kind in (kind for kind in kinds.EVERY if kind.wrapper_model and kind.key not in public_copies.UNPUBLISHED):
            with self.subTest(kind=kind.key):
                name, digest = public_copies.COPIES[kind.key]
                found = firmware_name.PUBLIC_FILE.fullmatch(name)
                self.assertIsNotNone(found)
                self.assertIn(kind.wrapper_model, found.group("names").split("+"))
                self.assertRegex(digest, r"^[0-9a-f]{64}$")

    def test_a_kind_named_as_unpublished_has_none(self):
        self.assertTrue(public_copies.UNPUBLISHED)
        self.assertFalse(public_copies.UNPUBLISHED & set(public_copies.COPIES))
        self.assertLessEqual(public_copies.UNPUBLISHED, {kind.key for kind in kinds.EVERY})

    def test_an_unpublished_kinds_is_unavailable_saying_so(self):
        with self.assertRaisesRegex(public_copies.Unavailable, "no public copy of the Sonoff Orb Socket"):
            public_copies.fetch(kinds.find("sonoff-ws01tpf-e"))

    def test_fetched_once_kept_and_checked_by_its_hash(self):
        data = b"Sonoff's update file"
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(public_copies, "KEPT", Path(tmp) / "kept"), \
                mock.patch.dict(public_copies.COPIES, {"sonoff-s60": ("a.bin", hashlib.sha256(data).hexdigest())}), \
                mock.patch.object(public_copies.output, "say"), \
                mock.patch.object(public_copies.hostsys, "download", return_value=data) as fetched:
            self.assertEqual(public_copies.fetch(kinds.SONOFF_S60), data)
            self.assertEqual(public_copies.fetch(kinds.SONOFF_S60), data)   # kept: not fetched again
            fetched.assert_called_once()
            self.assertTrue(fetched.call_args.args[0].startswith(public_copies.AT))
            self.assertIn(firmware_name.PUBLIC_COMMIT, public_copies.AT)
            # Not the file pinned, fetched or kept: refused.
            (Path(tmp) / "kept" / "a.bin").write_bytes(b"something else")
            fetched.return_value = b"something else"
            with self.assertRaisesRegex(public_copies.Unavailable, "hash differs"):
                public_copies.fetch(kinds.SONOFF_S60)

    def test_unreachable_or_unknown_says_why(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(public_copies, "KEPT", Path(tmp)), \
                mock.patch.object(public_copies.output, "say"), \
                mock.patch.object(public_copies.hostsys, "download", side_effect=OSError("no network")):
            with self.assertRaisesRegex(public_copies.Unavailable, "could not be fetched: no network"):
                public_copies.fetch(kinds.SONOFF_S60)
            with mock.patch.dict(public_copies.COPIES, clear=True), \
                    self.assertRaisesRegex(public_copies.Unavailable, "no public copy"):
                public_copies.fetch(kinds.SONOFF_S60)

    def test_espressifs_sdk_files_are_pinned_at_one_commit_and_fetched_as_the_copies_are(self):
        self.assertEqual(sorted(public_copies.SDK_FILES), ["boot_v1.7.bin", "esp_init_data_default_v08.bin"])
        self.assertRegex(public_copies.SDK_AT, r"/ESP8266_NONOS_SDK/[0-9a-f]{40}/bin/$")
        data = b"Espressif's boot.bin"
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(public_copies, "KEPT", Path(tmp)), \
                mock.patch.dict(public_copies.SDK_FILES, {"boot_v1.7.bin": hashlib.sha256(data).hexdigest()}), \
                mock.patch.object(public_copies.output, "say"), \
                mock.patch.object(public_copies.hostsys, "download", return_value=data) as fetched:
            self.assertEqual(public_copies.sdk_file("boot_v1.7.bin"), data)
            self.assertEqual(public_copies.sdk_file("boot_v1.7.bin"), data)
            fetched.assert_called_once_with(public_copies.SDK_AT + "boot_v1.7.bin", timeout=public_copies.TIMEOUT,
                                            say=public_copies.output.detail)


if __name__ == "__main__":
    unittest.main()

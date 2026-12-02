"""What leaves the computer of a device read in full, every family alike: its
readout as packed and sent (readout.read_in_full, readout.package), opened
again, holds nothing of the device's identity or its owner's Wi-Fi; and a
copy its family's scrub missed anything in is searched (anonymise.check) and
never sent. Synthetic flashes, each family's scrub tests' own."""
import hashlib
import io
import json
import lzma
import tarfile
import unittest
from unittest import mock

from tests.autoflash.test_readout import start_run
from tests.beken import test_scrub as beken_flash
from tests.espressif import test_esp8266_scrub as esp8266_flash, test_scrub as esp32_flash
from tools.autoflash import anonymise, readout, readout_beken, readout_esp8266, readout_espressif
from tools.autoflash.errors import Abort
from tools.autoflash.readout_device import Read


def opened(data: bytes) -> dict[str, bytes]:
    """A packed readout's files, each .xz one unpacked, by its name without .xz."""
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:") as archive:
        files = {member.name: archive.extractfile(member).read() for member in archive.getmembers()}
    return {name.removesuffix(".xz"): lzma.decompress(body) if name.endswith(".xz") else body
            for name, body in files.items()}


class Family:
    """One family's read stood in for: its reader, what it read, and the
    device as the account gives it."""

    def __init__(self, test: unittest.TestCase, reader, got: Read, device: dict, mac: str | None = None):
        self.test, self.reader, self.got, self.device = test, reader, got, device
        self.scrubbed = reader.anonymise   # the family's own, as packed() stands in for it
        if mac:
            test.ctx.state.set_input("device_mac", mac)

    def packed(self, anonymised=None) -> dict[str, bytes]:
        """The readout as read_in_full makes it and package packs it, opened
        again; `anonymised` standing in for the family's scrub, where given."""
        manifest = {"format": readout.FORMAT, "model": "-"}
        with mock.patch.object(self.reader, "read", return_value=self.got), \
                mock.patch.object(self.reader, "restore", return_value=True), \
                mock.patch.object(self.reader, "anonymise", side_effect=anonymised or self.scrubbed):
            files, back = readout.read_in_full(self.test.ctx, self.reader, manifest, object(), "name", "1.0.0",
                                               self.device)
        self.test.assertTrue(back)
        packed = opened(readout.package(manifest, files))
        self.test.assertEqual(json.loads(packed["manifest.json"])["flash"]["size"], len(self.got.flash))
        return packed

    def planted(self, secret: bytes, at: int, name: str = "flash.bin"):
        """The family's scrub, then `secret` written back at `at` in file
        `name`: a copy it missed."""
        def anonymised(ctx, got, taken):
            files, changed = self.scrubbed(ctx, got, taken)
            out = files.get(name, got.files.get(name))
            return {**files, name: out[:at] + secret + out[at + len(secret):]}, changed
        return anonymised


def outside(flash: bytes, needle: bytes, kept: list[range]) -> bool:
    """Whether `needle` is in `flash` anywhere but starting in `kept`."""
    at = flash.find(needle)
    while at >= 0:
        if not any(at in area for area in kept):
            return True
        at = flash.find(needle, at + 1)
    return False


# The chip's MAC, as its eFuses hold it (made up, as every MAC in a test).
MAC = "12:34:56:0a:0b:0c"


def mac_forms(mac: str) -> list[bytes]:
    """Every form a MAC is looked for in, written out here apart from anonymise.py's."""
    raw = bytes.fromhex(mac.replace(":", ""))
    texts = {mac, mac.upper(), mac.replace(":", "-"), mac.replace(":", ""), mac.replace(":", "").upper()}
    return [raw, raw[::-1], *(text.encode() for text in texts)]


class Esp32Tests(unittest.TestCase):
    def setUp(self):
        from tools.espressif import flashmap
        start_run(self)
        flash = bytearray(esp32_flash.flash())
        flash[0x40:0x40 + 17] = MAC.upper().encode()   # where a firmware kept it as text, say
        self.efuse = flashmap.esp32c3_efuse(MAC, 3)
        self.family = Family(self, readout_espressif, Read(
            bytes(flash), "192.0.2.77", {"bridge": "autoflash bridge 4.4.6"}, {}, True,
            files={"efuse.bin": self.efuse, "report.json": b'{"efuse_sha256": "as read"}'}), {"deviceid": "1000abcdef"})

    def test_the_packed_readout_holds_none_of_the_identity(self):
        packed = self.family.packed()
        self.assertEqual(set(packed), {"manifest.json", "flash.bin", "efuse.bin", "info.txt", "report.json"})
        for secret in (esp32_flash.NOW, esp32_flash.BEFORE, esp32_flash.PMK, esp32_flash.APIKEY, esp32_flash.SSID,
                       b"1000abcdef"):
            for name, body in packed.items():
                self.assertNotIn(secret, body, name)

    def test_a_copy_the_scrub_missed_is_never_sent(self):
        import base64
        with self.assertRaisesRegex(Abort, "could not be prepared, so it was not sent: the copy still holds "
                                           "a Wi-Fi password") as stopped:
            self.family.packed(self.family.planted(base64.b64encode(esp32_flash.NOW), 0x20))
        self.assertEqual(stopped.exception.failure, "preparation")
        self.assertNotIn(esp32_flash.NOW.decode(), str(stopped.exception))

    def test_its_mac_is_made_up_alike_in_every_file(self):
        from tools.espressif import flashmap
        packed = self.family.packed()
        for name, body in packed.items():
            for form in mac_forms(MAC):
                self.assertNotIn(form, body, name)
        efuse = packed["efuse.bin"]
        # The emulator reads the made-up MAC from it as from a device's own,
        # and everything else in it is as read: the chip's revision, say.
        self.assertEqual(flashmap.mac_of_efuse(efuse), anonymise.MADE_UP_MAC)
        self.assertEqual([at for at, (a, b) in enumerate(zip(self.efuse, efuse)) if a != b],
                         [at for at in range(0x18, 0x1E) if self.efuse[at] != efuse[at]])
        self.assertIn(anonymise.MADE_UP_MAC.upper().encode(), packed["flash.bin"])
        self.assertEqual(json.loads(packed["report.json"])["efuse_sha256"],
                         hashlib.sha256(efuse).hexdigest())

    def test_a_classic_esp32s_mac_keeps_its_crc(self):
        from tools.espressif import flashmap
        self.family.got.files["efuse.bin"] = flashmap.esp32_efuse(MAC)
        efuse = self.family.packed()["efuse.bin"]
        self.assertEqual(efuse, flashmap.esp32_efuse(anonymise.MADE_UP_MAC))

    def test_its_mac_left_in_the_efuses_is_never_sent(self):
        with self.assertRaisesRegex(Abort, "the copy still holds a MAC in efuse.bin"):
            self.family.packed(self.family.planted(self.efuse, 0, "efuse.bin"))


class Esp8266Tests(unittest.TestCase):
    def setUp(self):
        start_run(self)
        identity = esp8266_flash.IDENTITY
        self.family = Family(self, readout_esp8266, Read(
            esp8266_flash.device(), "192.0.2.78", {"installer": "5.0.0", "chip": "esp8266"}, {}, True,
            layout="sonoff-s20"), {"deviceid": identity.deviceid}, mac=identity.mac)

    def test_the_packed_readout_holds_none_of_the_identity(self):
        packed = self.family.packed()
        self.assertEqual(set(packed), {"manifest.json", "flash.bin", "info.txt"})
        self.assertEqual(esp8266_flash.identity_left(packed["flash.bin"]), [])
        for name in ("manifest.json", "info.txt"):
            self.assertNotIn(esp8266_flash.IDENTITY.deviceid.encode(), packed[name])

    def test_a_copy_the_scrub_missed_is_never_sent(self):
        password = esp8266_flash.PASSWORD.encode()
        with self.assertRaisesRegex(Abort, "so it was not sent: the copy still holds staPwd"):
            self.family.packed(self.family.planted(password.hex().encode(), 0x7A300))


class BekenTests(unittest.TestCase):
    def setUp(self):
        start_run(self)
        self.family = Family(self, readout_beken, Read(
            beken_flash.flash(), "192.0.2.60", {"openbeken": "1.0", "chipset": "BK7238"}, {}, None,
            layout="beken-4m"), {"deviceid": "1000abcdef"})

    def test_the_packed_readout_holds_none_of_the_identity(self):
        from tools.beken import scrub
        packed = self.family.packed()
        self.assertEqual(set(packed), {"manifest.json", "flash.bin", "info.txt"})
        for secret in (beken_flash.PASSWORD, beken_flash.SSID, beken_flash.APIKEY, b"1000abcdef"):
            self.assertFalse(outside(packed["flash.bin"], secret, list(scrub.FIRMWARE)), secret)
        # The factory record is the device's own, kept as it was.
        self.assertIn(beken_flash.FACTORY, packed["flash.bin"])

    def test_a_copy_the_scrub_missed_is_never_sent(self):
        with self.assertRaisesRegex(Abort, "so it was not sent: the copy still holds .*apiKey"):
            self.family.packed(self.family.planted(beken_flash.APIKEY, 0x3F0000))


class ManifestTests(unittest.TestCase):
    """One manifest shape for every family (readout.whole_manifest)."""

    def test_each_family_fills_the_same_fields(self):
        got = Read(b"\xff" * 16, "192.0.2.60", {}, {}, None)
        self.assertEqual(set(readout.whole_manifest(got)),
                         {"read", "layout", "firmware", "table_sha256", "flash", "device", "facts", "identity_check"})
        self.assertEqual(set(readout.whole_manifest(got)["flash"]), {"size", "sha256", "matches_device"})


if __name__ == "__main__":
    unittest.main()

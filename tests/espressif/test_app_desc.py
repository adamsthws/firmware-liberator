import struct
import unittest

from tools.autoflash.routes.espressif import images
from tools.espressif import app_desc, chips, device_facts, flashmap

LENGTHS = (0, 1, 35, 36, 63, 64, 100, 120, 207, 208, 287, 288, 300)


# Each text field filled to its last byte, so a wrong size or place shows.
FULL = {"version": b"1.2.3-" + b"v" * 26, "project": b"p" * 32, "time": b"t" * 16, "date": b"d" * 16,
        "idf": b"v5.5.1-" + b"i" * 25}


def described_app(length: int = 400, *, magic: bool = True, text: bytes | None = None) -> bytes:
    """An app image of this length, built field by field at explicit offsets of
    the image (not through app_desc.FIELDS): the header, then the description
    from byte 32, cut at `length`."""
    image = bytearray(b"\xe9" + bytes(399))
    struct.pack_into("<H", image, 12, chips.ESP32C3.chip_id)
    if magic:
        image[32:36] = bytes([0x32, 0x54, 0xCD, 0xAB])
    image[48:80] = FULL["version"]               # version, 32 bytes at 48
    image[80:112] = FULL["project"]              # project, 32 bytes at 80
    image[112:128] = FULL["time"]                # time, 16 bytes at 112
    image[128:144] = FULL["date"]                # date, 16 bytes at 128
    image[144:176] = FULL["idf"]                 # idf, 32 bytes at 144
    image[176:208] = bytes(range(1, 33))         # app_elf_sha256, 32 bytes at 176
    if text is not None:
        for at, size in ((48, 32), (80, 32), (144, 32)):
            image[at:at + size] = text.ljust(size, b"\0")
    return bytes(image[:length])


# What each caller did before app_desc, kept here as the reference for them.
def old_images_has_magic(image):
    return struct.unpack_from("<I", image, 32)[0] == 0xABCD5432


def old_elf_sha256(image):
    if len(image) < 32 + 176 or struct.unpack_from("<I", image, 32)[0] != 0xABCD5432:
        return None
    return image[32 + 144:32 + 176].hex()


def old_description(image):
    if len(image) < 32 + 256 or struct.unpack_from("<I", image, 32)[0] != 0xABCD5432:
        return None

    def text(start, size):
        return image[32 + start:32 + start + size].split(b"\0", 1)[0].decode("ascii", "replace")

    return {"version": text(16, 32), "project": text(48, 32), "time": text(80, 16),
            "date": text(96, 16), "idf": text(112, 32)}


def old_device_facts_line(app):
    def text(data):
        return data.split(b"\0", 1)[0].decode("ascii", errors="replace")

    if struct.unpack_from("<I", app, 32)[0] == 0xABCD5432:
        return f"{text(app[80:112])} version {text(app[48:80])}, ESP-IDF {text(app[144:176])}"
    return ""


class FieldsAtTheirPlacesTests(unittest.TestCase):
    def test_a_written_out_image_is_read_field_by_field(self):
        # A wrong offset or size in FIELDS fails here, not only a round trip through it.
        image = described_app()
        self.assertEqual(app_desc.parse(image), {name: text.decode() for name, text in FULL.items()})
        self.assertEqual(app_desc.elf_sha256(image), bytes(range(1, 33)).hex())
        self.assertEqual(app_desc.MAGIC, 0xABCD5432)
        self.assertEqual((app_desc.OFFSET, app_desc.SIZE), (32, 256))

    def test_a_field_stops_at_its_own_end(self):
        image = bytearray(described_app())
        image[48:80] = b"v" * 32                  # version fills its 32 bytes
        image[80:112] = b"next".ljust(32, b"\0")   # project begins right after
        described = app_desc.parse(bytes(image))
        self.assertEqual((described["version"], described["project"]), ("v" * 32, "next"))


class OldBehaviourTests(unittest.TestCase):
    def test_the_hash_and_the_description_are_what_the_readout_had(self):
        # tools/autoflash/readout_espressif.py: parse needed 288 bytes, the hash 208.
        for length in LENGTHS:
            for magic in (True, False):
                image = described_app(length, magic=magic)
                self.assertEqual(app_desc.parse(image), old_description(image), (length, magic))
                self.assertEqual(app_desc.elf_sha256(image), old_elf_sha256(image), (length, magic))

    def test_non_utf8_bytes_in_a_field_are_replaced_as_before(self):
        image = described_app(text=b"ab\xff\xfecd")
        self.assertEqual(app_desc.parse(image), old_description(image))
        self.assertEqual(app_desc.parse(image)["project"], "ab��cd")
        self.assertEqual(app_desc.parse_partial(image)["project"], "ab��cd")

    def test_a_describing_line_is_what_the_device_facts_had(self):
        # device_facts._app: the fields that fit, from 36 bytes (before, a
        # shorter slice raised struct.error; now it has no description).
        for length in LENGTHS:
            for text in (None, b"ab\xff\xfecd"):
                app = described_app(length, text=text)
                flash = app + bytes(0x1000)
                slot = flashmap.Partition("ota_0", 0, 0, 0, length)
                got = device_facts._app(flash, slot)
                want = old_device_facts_line(app) if length >= 36 else ""
                self.assertEqual(got, f"{want or 'no description'}; firmware names: none found" if length else "empty",
                                 (length, text))

    def test_the_app_check_judges_the_magic_as_before(self):
        # images.check_app: images of 64 bytes and more are judged by the magic alone,
        # then by the full image check; shorter ones are not firmware images.
        for length in LENGTHS:
            for magic in (True, False):
                image = described_app(length, magic=magic)
                try:
                    images.check_app(image, "firmware.bin")
                except images.ImageError as exc:
                    got = str(exc)
                else:
                    got = None
                if length < 64:
                    want = "firmware.bin is not an ESP32 firmware image"
                elif not old_images_has_magic(image):
                    want = "firmware.bin is not an app image: use firmware.ota.bin, not firmware.factory.bin"
                else:
                    self.assertNotIn("is not an app image", got or "", (length, magic))
                    continue
                self.assertEqual(got, want, (length, magic))

    def test_a_short_image_with_the_magic_is_not_called_a_factory_image(self):
        with self.assertRaises(images.ImageError) as raised:
            images.check_app(described_app(120), "firmware.bin")
        self.assertNotIn("firmware.factory.bin", str(raised.exception))


class ShortImageTests(unittest.TestCase):
    def test_what_is_not_an_app_has_no_description(self):
        self.assertIsNone(app_desc.parse(bytes(400)))
        self.assertIsNone(app_desc.elf_sha256(bytes(400)))
        self.assertFalse(app_desc.has_magic(b"\x32\x54\xcd\xab"))   # only 4 bytes: not at 32
        self.assertIsNone(app_desc.parse(b""))

    def test_a_short_image_gives_the_fields_that_fit(self):
        self.assertIsNone(app_desc.parse(described_app(36)))   # parse wants all of the description
        self.assertEqual(app_desc.parse_partial(described_app(36)),
                         {"version": "", "project": "", "time": "", "date": "", "idf": ""})
        self.assertEqual(app_desc.parse_partial(described_app(52))["version"], "1.2.")
        self.assertIsNone(app_desc.parse_partial(described_app(300, magic=False)))
        self.assertIsNone(app_desc.parse(described_app(287)))
        self.assertIsNotNone(app_desc.parse(described_app(288)))
        self.assertIsNone(app_desc.elf_sha256(described_app(207)))
        self.assertIsNotNone(app_desc.elf_sha256(described_app(208)))

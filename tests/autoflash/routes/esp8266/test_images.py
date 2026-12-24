"""The ESP8266 helper's build, read by its record and checked file by file
before anything of it is sent. Made-up images throughout."""
import hashlib
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.autoflash import errors, plans
from tools.autoflash.routes.esp8266 import images
from tools.espressif import chips, esp8266_boot, esp8266_image

LAYOUT = images.LAYOUTS["esp8266-1m"]


def link_image(fill: int, size: int = 0x3000) -> bytes:
    """A made-up `ea` image, sealed as boot.bin takes it."""
    return esp8266_image.sealed(b"\xea\x04" + bytes([fill]) * (size - 2))


LINKS = {images.USER1: 0x1000, images.USER2: 0x81000, images.HIGH: 0xAD000}


def write_build(folder: Path, links=LINKS, spoil=None, links_end: int = 0xF5000,
                e9: int | None = None) -> dict[str, bytes]:
    """A build as build.sh writes it into `folder`; `spoil`, a file whose bytes
    then differ from its record; `e9`, the length of a made-up user1's e9
    image to build too."""
    files, record = {}, {"version": "5.0.0", "links_end": f"0x{links_end:x}", "files": []}
    if e9 is not None:
        links = {**links, images.USER1_E9: 0x1000}
    for number, (name, at) in enumerate(links.items(), 1):
        files[name] = b"\xe9" * e9 if name == images.USER1_E9 else link_image(number)
        record["files"].append({"file": name, "link": f"0x{at:x}", "size": len(files[name]),
                                "sha256": hashlib.sha256(files[name]).hexdigest()})
        (folder / name).write_bytes(files[name] if name != spoil else files[name][:-1] + b"\0")
    (folder / images.RECORD).write_text(json.dumps(record), encoding="utf-8")
    return files


class BuildTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.folder = Path(directory.name)
        patch = mock.patch.dict(os.environ, {images.HELPER_BUILD: str(self.folder)})
        patch.start()
        self.addCleanup(patch.stop)

    def test_each_link_is_read_by_the_record_where_and_how_long_it_says(self):
        files = write_build(self.folder)
        found = images.build(LAYOUT)
        self.assertEqual((found.version, found.links_end), ("5.0.0", 0xF5000))
        self.assertEqual({name: (link.at, link.data) for name, link in found.links.items()},
                         {name: (LINKS[name], files[name]) for name in LINKS})
        self.assertEqual(found.link(0x81000).file, images.USER2)

    def test_a_file_other_than_its_record_says_is_refused(self):
        write_build(self.folder, spoil=images.USER2)
        with self.assertRaisesRegex(errors.Abort, "user2.bin is not the file build.json records"):
            images.build(LAYOUT)

    def test_user_links_must_be_where_sonoffs_updater_writes_them(self):
        write_build(self.folder, links={**LINKS, images.USER2: 0x82000})
        with self.assertRaisesRegex(errors.Abort, "user links are not where Sonoff's updater writes them"):
            images.build(LAYOUT)

    def test_links_that_end_past_the_runs_record_are_refused(self):
        # The run's record and the Wi-Fi sector, in the helper's tail, at 0xF5000.
        write_build(self.folder, links_end=0xF6000)
        with self.assertRaisesRegex(errors.Abort, "links end at 0xf6000, past the run's record at 0xf5000"):
            images.build(LAYOUT)
        write_build(self.folder)
        self.assertEqual(images.build(LAYOUT).links_end, images.RECORD_AT)

    def test_a_high_link_over_user1s_helper_is_refused(self):
        # The high link is moved to from user1, whose helper may be LINK_MOST long.
        write_build(self.folder, links={**LINKS, images.HIGH: 0x1000 + images.LINK_MOST - 0x1000})
        with self.assertRaisesRegex(errors.Abort, "high link at 0x50000 is not past user1's"):
            images.build(LAYOUT)
        write_build(self.folder, links={**LINKS, images.HIGH: 0x1000 + images.LINK_MOST})
        self.assertEqual(images.build(LAYOUT).links[images.HIGH].at, 0x51000)

    def test_a_user1_e9_image_past_which_the_installer_would_not_find_its_wifi_is_refused(self):
        # Started by eboot, the installer reads its Wi-Fi from the sector past
        # its e9 image only where that ends a sector short of LINK_MOST.
        write_build(self.folder, e9=images.LINK_MOST - plans.SECTOR + 1)
        with self.assertRaisesRegex(errors.Abort, "user1-e9.bin is 323,585 bytes, over the 323,584 past which"):
            images.build(LAYOUT)
        write_build(self.folder, e9=images.LINK_MOST - plans.SECTOR)
        self.assertEqual(len(images.build(LAYOUT).links[images.USER1_E9].data), images.E9_MOST)

    def test_a_build_lacking_a_link_or_unread_is_refused(self):
        write_build(self.folder, links={images.USER1: 0x1000, images.USER2: 0x81000})
        with self.assertRaisesRegex(errors.Abort, "lacks a link"):
            images.build(LAYOUT)
        (self.folder / images.RECORD).write_text("{", encoding="utf-8")
        with self.assertRaisesRegex(errors.Abort, "cannot be used"):
            images.build(LAYOUT)

    def test_with_no_build_named_the_published_one_is_read_by_its_pin(self):
        files = write_build(self.folder)
        record = json.loads((self.folder / images.RECORD).read_text(encoding="utf-8"))
        pin = {"version": "5.0.0", "links_end": "0xf5000",
               "files": {entry["file"]: {"file": f"artifacts/x-{entry['file']}",
                                         **{key: entry[key] for key in ("link", "size", "sha256")}}
                         for entry in record["files"]}}
        (self.folder / "artifacts").mkdir()
        for name, data in files.items():
            (self.folder / "artifacts" / f"x-{name}").write_bytes(data)
        with mock.patch.dict(os.environ, {images.HELPER_BUILD: ""}), \
                mock.patch.dict(chips.FIRMWARE["espressif"]["esp8266"], {"bridge": pin}), \
                mock.patch.object(images, "ROOT", self.folder):
            found = images.build(LAYOUT)
            self.assertEqual({name: link.data for name, link in found.links.items()}, files)
            (self.folder / "artifacts" / f"x-{images.HIGH}").write_bytes(b"\xea\x04 another")
            with self.assertRaisesRegex(errors.Abort, "high.bin is not the file firmware.json records"):
                images.build(LAYOUT)

    def test_with_none_named_or_published_it_says_how_to_make_one(self):
        esp8266 = {key: pin for key, pin in chips.FIRMWARE["espressif"]["esp8266"].items() if key != "bridge"}
        with mock.patch.dict(os.environ, {images.HELPER_BUILD: ""}), \
                mock.patch.dict(chips.FIRMWARE["espressif"], {"esp8266": esp8266}), \
                self.assertRaisesRegex(errors.Abort, "firmware/helper/esp8266/build.sh"):
            images.build(LAYOUT)

    def test_an_image_boot_bin_would_not_take_is_refused(self):
        images.installable("it", link_image(1))
        for spoilt in (b"\xe9\x04" + link_image(1)[2:], link_image(1)[:-1] + b"\0"):
            with self.subTest(spoilt=spoilt[:2]), self.assertRaises(plans.PlanError):
                images.installable("it", spoilt)

    def test_the_1_mb_layout_is_the_one_the_probe_was_run_on(self):
        self.assertEqual(LAYOUT, esp8266_boot.layout_of(esp8266_boot.PROBE_SIZE_MAP))
        self.assertEqual((LAYOUT.size, LAYOUT.user2), (0x100000, 0x81000))

    def test_the_4_mb_layout_moves_the_parameters_alone(self):
        larger = images.LAYOUTS["esp8266-4m"]
        self.assertEqual((larger.size, larger.user2, larger.params, larger.flag),
                         (0x400000, LAYOUT.user2, (0x3FD000, 0x3FE000), 0x3FF000))


if __name__ == "__main__":
    unittest.main()

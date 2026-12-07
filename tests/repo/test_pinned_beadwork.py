"""What is bw's own in installing it (tools/repo/pinned/beadwork.py): the
release files' names, the program in its archives, the pin, the pull request's
checklist. The install and the pin's move, which every pinned program shares,
are tested in test_pinned_release.py."""

import io
import re
import unittest
import zipfile
from pathlib import Path

from tests.repo.test_pinned_release import tar_gz
from tools.repo.pinned import beadwork as bw_install
from tools.repo.pinned import release as pinned_release

ROOT = Path(__file__).resolve().parents[2]
PROGRAM = b"#!/bin/sh\necho 'bw 9.8.7'\n"


class AssetTests(unittest.TestCase):
    def name(self, system, machine):
        return pinned_release.asset_name(bw_install.TOOL, "1.2.3", system, machine)

    def test_each_computer_gets_its_own_release_file(self):
        self.assertEqual(self.name("Linux", "x86_64"), "beadwork_1.2.3_linux_amd64.tar.gz")
        self.assertEqual(self.name("Linux", "aarch64"), "beadwork_1.2.3_linux_arm64.tar.gz")
        self.assertEqual(self.name("Darwin", "arm64"), "beadwork_1.2.3_darwin_arm64.tar.gz")
        self.assertEqual(self.name("Windows", "AMD64"), "beadwork_1.2.3_windows_amd64.zip")
        self.assertEqual(self.name("Windows", "ARM64"), "beadwork_1.2.3_windows_arm64.zip")
        with self.assertRaises(bw_install.InstallError):
            self.name("Linux", "riscv64")

    def test_the_pin_has_a_sha256_for_every_computer_it_knows(self):
        pin = bw_install.load_pin()
        tool = bw_install.TOOL
        wanted = {pinned_release.asset_name(tool, pin["version"], system, machine)
                  for system in tool.systems for machine in pinned_release.MACHINES}
        for key in ("sha256", "binary_sha256"):
            self.assertEqual(set(pin[key]), wanted, key)
            self.assertTrue(all(len(value) == 64 for value in pin[key].values()), key)

    def test_the_program_is_taken_out_of_either_archive(self):
        extract = bw_install.TOOL.extract
        self.assertEqual(extract(tar_gz({"README.md": b"x", "bw": PROGRAM}), "a.tar.gz"), PROGRAM)
        zipped = io.BytesIO()
        with zipfile.ZipFile(zipped, "w") as archive:
            archive.writestr("README.md", "x")
            archive.writestr("bw.exe", PROGRAM)
        self.assertEqual(extract(zipped.getvalue(), "a.zip"), PROGRAM)
        with self.assertRaises(bw_install.InstallError):
            extract(tar_gz({"README.md": b"x"}), "a.tar.gz")


class ChecklistTests(unittest.TestCase):
    def test_it_links_what_changed_between_the_two_releases_by_their_tags(self):
        text = "\n".join(bw_install.checklist("0.13.2", "0.13.3"))
        self.assertIn(f"https://github.com/{bw_install.REPO}/compare/v0.13.2...v0.13.3", text)
        self.assertIn(f"https://github.com/{bw_install.REPO}/blob/v0.13.3/CHANGELOG.md", text)
        self.assertIn("bw upgrade repo", text)

    def test_it_names_the_flags_check_and_the_tripwires_that_hold_bw_to_what_the_repository_relies_on(self):
        # Each file the lines send a maintainer to is there, and the rules' and the sync's are among them.
        text = "\n".join(bw_install.checklist("0.13.2", "0.13.3"))
        named = re.findall(r"`((?:tools|tests)/[\w/.-]+)`", text)
        for path in ("tools/repo/beadwork/rules.py", "tests/repo/test_beadwork_rules.py",
                     "tools/repo/beadwork/sync.sh", "tests/repo/test_beadwork_sync.py"):
            self.assertIn(path, named)
        self.assertEqual([path for path in named if not (ROOT / path).is_file()], [])


if __name__ == "__main__":
    unittest.main()

"""What is jq's own in installing it (tools/repo/pinned/jq.py): the release
files' names, the pin, the pull request's checklist. The install and the pin's
move, which every pinned program shares, are tested in test_pinned_release.py;
here jq's own pin file is installed and checked, from files made here."""

import hashlib
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.repo.pinned import jq as jq_install
from tools.repo.pinned import release as pinned_release

TOOL = jq_install.TOOL
SIX = {("Linux", "x86_64"): "jq-linux-amd64", ("Linux", "aarch64"): "jq-linux-arm64",
       ("Darwin", "x86_64"): "jq-macos-amd64", ("Darwin", "arm64"): "jq-macos-arm64",
       ("Windows", "AMD64"): "jq-windows-amd64.exe", ("Windows", "ARM64"): "jq-windows-arm64.exe"}


class AssetTests(unittest.TestCase):
    def test_each_computer_gets_its_own_release_file(self):
        for (system, machine), expected in SIX.items():
            self.assertEqual(pinned_release.asset_name(TOOL, "1.8.2", system, machine), expected)

    def test_a_computer_jq_has_no_release_for_is_refused(self):
        with self.assertRaises(pinned_release.InstallError):
            pinned_release.asset_name(TOOL, "1.8.2", "Linux", "riscv64")

    def test_the_pin_has_a_sha256_for_every_computer_it_knows_and_names_no_other(self):
        pin = jq_install.load_pin()
        wanted = {pinned_release.asset_name(TOOL, pin["version"], system, machine)
                  for system in TOOL.systems for machine in pinned_release.MACHINES}
        self.assertEqual(set(pin["sha256"]), wanted)
        self.assertEqual(set(pin), {"version", "sha256"})   # the files are the programs: no second list
        self.assertTrue(all(len(value) == 64 for value in pin["sha256"].values()))

    def test_the_pin_is_a_release_that_has_a_file_for_every_computer(self):
        # Windows on arm64 first came in jq 1.8.2: an older release cannot be pinned.
        self.assertGreaterEqual(pinned_release.release_number(jq_install.load_pin()["version"], ""), (1, 8, 2))


class InstallTests(unittest.TestCase):
    def test_the_pinned_file_is_installed_as_jq_and_taken_for_the_pinned_one_by_its_sha256(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            subprocess.run(["git", "init", "-q", str(root)], check=True, capture_output=True)
            program = b"#!/bin/sh\necho jq-1.8.2\n"
            pin = {"version": "1.8.2", "sha256": {"jq-linux-amd64": hashlib.sha256(program).hexdigest()}}
            with mock.patch.object(pinned_release.github_releases, "download", return_value=program) as download, \
                    mock.patch("builtins.print"):
                path = pinned_release.install(TOOL, pin, "Linux", "x86_64", root)
            download.assert_called_once_with("https://github.com/jqlang/jq/releases/download/jq-1.8.2/jq-linux-amd64")
            self.assertEqual(path, root / ".venv" / "jq" / "jq")
            self.assertEqual(path.read_bytes(), program)
            self.assertTrue(jq_install.installed(pin, "Linux", "x86_64", root))


class ChecklistTests(unittest.TestCase):
    def test_it_links_what_changed_between_the_two_releases_by_their_tags(self):
        text = "\n".join(jq_install.checklist("1.8.1", "1.8.2"))
        self.assertIn(f"https://github.com/{jq_install.REPO}/compare/jq-1.8.1...jq-1.8.2", text)
        self.assertIn(f"https://github.com/{jq_install.REPO}/blob/jq-1.8.2/NEWS.md", text)


if __name__ == "__main__":
    unittest.main()

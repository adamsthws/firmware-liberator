"""The pinned bw installed, and the pin moved on (tools/repo/install_beadwork.py),
from files made here: nothing is downloaded."""

import datetime as dt
import hashlib
import io
import json
import subprocess
import tarfile
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

from tools.repo import install_beadwork

PROGRAM = b"#!/bin/sh\necho 'bw 9.8.7'\n"


def tar_gz(members: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


class AssetTests(unittest.TestCase):
    def test_each_computer_gets_its_own_release_file(self):
        self.assertEqual(install_beadwork.asset_name("1.2.3", "Linux", "x86_64"), "beadwork_1.2.3_linux_amd64.tar.gz")
        self.assertEqual(install_beadwork.asset_name("1.2.3", "Linux", "aarch64"), "beadwork_1.2.3_linux_arm64.tar.gz")
        self.assertEqual(install_beadwork.asset_name("1.2.3", "Darwin", "arm64"), "beadwork_1.2.3_darwin_arm64.tar.gz")
        self.assertEqual(install_beadwork.asset_name("1.2.3", "Windows", "AMD64"), "beadwork_1.2.3_windows_amd64.zip")
        self.assertEqual(install_beadwork.asset_name("1.2.3", "Windows", "ARM64"), "beadwork_1.2.3_windows_arm64.zip")
        with self.assertRaises(install_beadwork.InstallError):
            install_beadwork.asset_name("1.2.3", "Linux", "riscv64")

    def test_the_pin_has_a_sha256_for_every_computer_it_knows(self):
        pin = install_beadwork.load_pin()
        wanted = {install_beadwork.asset_name(pin["version"], system, machine)
                  for system in install_beadwork.SYSTEMS for machine in install_beadwork.MACHINES}
        for key in ("sha256", "binary_sha256"):
            self.assertEqual(set(pin[key]), wanted, key)
            self.assertTrue(all(len(value) == 64 for value in pin[key].values()), key)

    def test_the_program_is_taken_out_of_either_archive(self):
        self.assertEqual(install_beadwork.binary_from(tar_gz({"README.md": b"x", "bw": PROGRAM}), "a.tar.gz", "bw"), PROGRAM)
        zipped = io.BytesIO()
        with zipfile.ZipFile(zipped, "w") as archive:
            archive.writestr("README.md", "x")
            archive.writestr("bw.exe", PROGRAM)
        self.assertEqual(install_beadwork.binary_from(zipped.getvalue(), "a.zip", "bw.exe"), PROGRAM)
        with self.assertRaises(install_beadwork.InstallError):
            install_beadwork.binary_from(tar_gz({"README.md": b"x"}), "a.tar.gz", "bw")


class InstallTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True, capture_output=True)
        self.archive = tar_gz({"bw": PROGRAM})
        self.name = install_beadwork.asset_name("9.8.7", "Linux", "x86_64")
        self.binary = self.root / ".venv" / "beadwork" / "bw"

    def pin(self, sha256=None, binary_sha256=None):
        return {"version": "9.8.7", "sha256": {self.name: sha256 or hashlib.sha256(self.archive).hexdigest()},
                "binary_sha256": {self.name: binary_sha256 or hashlib.sha256(PROGRAM).hexdigest()}}

    def install(self, pin):
        with mock.patch.object(install_beadwork.github_releases, "download", return_value=self.archive) as download, \
                mock.patch("builtins.print"):
            install_beadwork.install(pin, "Linux", "x86_64", self.root)
        return download

    def assert_nothing_installed(self):
        self.assertFalse(self.binary.parent.exists() and any(self.binary.parent.iterdir()))

    def test_a_download_that_is_not_what_is_pinned_is_refused_and_nothing_installed(self):
        with self.assertRaises(install_beadwork.InstallError):
            self.install(self.pin(sha256="0" * 64))
        self.assert_nothing_installed()

    def test_a_bw_in_it_that_is_not_what_is_pinned_is_refused_and_nothing_installed(self):
        with self.assertRaises(install_beadwork.InstallError):
            self.install(self.pin(binary_sha256="0" * 64))
        self.assert_nothing_installed()

    def test_one_that_is_is_installed_once(self):
        download = self.install(self.pin())
        download.assert_called_once_with(f"https://github.com/{install_beadwork.REPO}/releases/download/v9.8.7/{self.name}")
        self.assertEqual(self.binary.read_bytes(), PROGRAM)
        self.assertTrue(install_beadwork.installed(self.pin(), "Linux", "x86_64", self.root))
        self.install(self.pin()).assert_not_called()

    def test_a_bw_there_that_only_says_it_is_the_pinned_one_is_replaced(self):
        self.binary.parent.mkdir(parents=True)
        self.binary.write_bytes(PROGRAM + b"# changed\n")   # still says "bw 9.8.7"
        self.binary.chmod(0o755)
        self.assertFalse(install_beadwork.installed(self.pin(), "Linux", "x86_64", self.root))
        self.install(self.pin()).assert_called_once()
        self.assertEqual(self.binary.read_bytes(), PROGRAM)


class UpdateTests(unittest.TestCase):
    TODAY = dt.datetime(2026, 12, 7, tzinfo=dt.timezone.utc)

    def release(self, tag, days_old):
        return {"tag": tag, "published": self.TODAY - dt.timedelta(days=days_old)}

    def test_the_newest_release_settled_long_enough_is_taken(self):
        settled = install_beadwork.SETTLE_DAYS
        releases = [self.release("v0.9.0", 90), self.release("v0.10.0", settled), self.release("v0.11.0", settled - 1)]
        self.assertEqual(install_beadwork.newest_settled(releases, self.TODAY), "0.10.0")
        self.assertIsNone(install_beadwork.newest_settled(releases[2:], self.TODAY))

    def test_a_release_not_numbered_is_passed_over(self):
        releases = [self.release("v0.9.0", 90), self.release("v1.0.0-rc1", 30), self.release("nightly", 30)]
        self.assertEqual(install_beadwork.newest_settled(releases, self.TODAY), "0.9.0")

    def update(self, pinned, releases, files=None):
        """update() with the pin at PINNED: what it wrote, or None, downloading from FILES."""
        with tempfile.TemporaryDirectory() as tmp:
            pin = Path(tmp) / "beadwork-pin.json"
            before = json.dumps({"version": pinned, "sha256": {}, "binary_sha256": {}})
            pin.write_text(before, encoding="utf-8")
            with mock.patch.object(install_beadwork, "PIN", pin), mock.patch("builtins.print"), \
                    mock.patch.object(install_beadwork.github_releases, "stable_releases", return_value=releases), \
                    mock.patch.object(install_beadwork.github_releases, "download",
                                      side_effect=lambda url: (files or {})[url.rsplit("/", 1)[1]]):
                self.assertEqual(install_beadwork.update(self.TODAY), 0)
            after = pin.read_text(encoding="utf-8")
        return None if after == before else json.loads(after)

    def test_its_version_each_files_sha256_and_each_ones_bw_are_pinned(self):
        wanted = sorted({install_beadwork.asset_name("0.10.0", system, machine)
                         for system in install_beadwork.SYSTEMS for machine in install_beadwork.MACHINES})
        files = {}
        for name in wanted:
            program = f"bw for {name}".encode()
            if name.endswith(".zip"):
                zipped = io.BytesIO()
                with zipfile.ZipFile(zipped, "w") as archive:
                    archive.writestr("bw.exe", program)
                files[name] = zipped.getvalue()
            else:
                files[name] = tar_gz({"bw": program})
        sums = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in files.items())
        files["beadwork_0.10.0_checksums.txt"] = (sums + f"{'0' * 64}  beadwork_0.10.0_freebsd_amd64.tar.gz\n").encode()
        written = self.update("0.9.0", [self.release("v0.10.0", 30)], files)
        self.assertEqual(written["version"], "0.10.0")
        self.assertEqual(written["sha256"], {name: hashlib.sha256(files[name]).hexdigest() for name in wanted})
        self.assertEqual(written["binary_sha256"],
                         {name: hashlib.sha256(f"bw for {name}".encode()).hexdigest() for name in wanted})

    def test_the_pin_only_ever_moves_on(self):
        # Pinned by hand ahead of the newest settled release: left as it is,
        # with nothing downloaded (no files to download from).
        releases = [self.release("v0.13.2", 30), self.release("v0.13.3", 2)]
        self.assertIsNone(self.update("0.13.3", releases))
        self.assertIsNone(self.update("0.13.10", releases))


if __name__ == "__main__":
    unittest.main()

"""A program pinned to a release and installed (tools/repo/pinned/release.py),
for two made-up ones, a program in an archive and a program that is the
release's file itself, from files made here: nothing is downloaded."""

import datetime as dt
import hashlib
import io
import json
import subprocess
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest import mock
from urllib.error import URLError

from tools.repo.pinned import release as pinned_release
from tools.repo.pinned.release import InstallError, Tool

PROGRAM = b"#!/bin/sh\necho 'prog 9.8.7'\n"


def tar_gz(members: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as archive:
        for name, data in members.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            archive.addfile(info, io.BytesIO(data))
    return out.getvalue()


def untar(archive: bytes, name: str) -> bytes:
    with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tarred:
        return tarred.extractfile("prog").read()


def tool(pin: Path, archived: bool) -> Tool:
    """A program whose releases are tagged with PREFIX and named as the made-up ones are."""
    return Tool(
        name="prog", installer="pinned/prog.py", repo="example/prog", pin=pin, tag_prefix="prog-", folder="progdir",
        program="prog",
        asset=lambda version, os_name, arch: f"prog-{version}-{os_name}-{arch}" + (".tar.gz" if archived else ""),
        checksums=lambda version: "sums.txt", systems={"Linux": "linux", "Darwin": "mac", "Windows": "win"},
        extract=untar if archived else None, checklist=lambda old, new: [f"- [ ] {old} to {new}"])


class Case(unittest.TestCase):
    ARCHIVED = False

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        subprocess.run(["git", "init", "-q", str(self.root)], check=True, capture_output=True)
        self.tool = tool(self.root / "prog.json", self.ARCHIVED)
        self.name = pinned_release.asset_name(self.tool, "9.8.7", "Linux", "x86_64")
        self.binary = self.root / ".venv" / "progdir" / "prog"


class AssetTests(Case):
    def test_each_computer_gets_its_own_release_file(self):
        for system, machine, expected in (("Linux", "x86_64", "prog-1.2.3-linux-amd64"),
                                          ("Linux", "aarch64", "prog-1.2.3-linux-arm64"),
                                          ("Darwin", "arm64", "prog-1.2.3-mac-arm64"),
                                          ("Windows", "AMD64", "prog-1.2.3-win-amd64")):
            self.assertEqual(pinned_release.asset_name(self.tool, "1.2.3", system, machine), expected)

    def test_a_computer_without_a_release_is_refused(self):
        for system, machine in (("Linux", "riscv64"), ("Plan9", "x86_64")):
            with self.assertRaisesRegex(InstallError, "prog has no release"):
                pinned_release.asset_name(self.tool, "1.2.3", system, machine)

    def test_the_program_is_in_the_main_checkouts_venv_with_exe_on_windows(self):
        self.assertEqual(pinned_release.binary_path(self.tool, "Linux", self.root), self.binary)
        self.assertEqual(pinned_release.binary_path(self.tool, "Windows", self.root), self.binary.with_name("prog.exe"))


class InstallCases:
    """What an install does whether or not the release's file is an archive."""

    def pin(self, sha256=None, binary_sha256=None):
        raise NotImplementedError

    def install(self, pin):
        with mock.patch.object(pinned_release.github_releases, "download", return_value=self.data) as download, \
                mock.patch("builtins.print"):
            pinned_release.install(self.tool, pin, "Linux", "x86_64", self.root)
        return download

    def assert_nothing_installed(self):
        self.assertFalse(self.binary.parent.exists() and any(self.binary.parent.iterdir()))

    def test_a_download_that_is_not_what_is_pinned_is_refused_and_nothing_installed(self):
        with self.assertRaisesRegex(InstallError, "SHA-256"):
            self.install(self.pin(sha256="0" * 64))
        self.assert_nothing_installed()

    def test_a_write_that_fails_leaves_nothing_behind(self):
        with mock.patch.object(pinned_release.os, "replace", side_effect=OSError("disk full")), \
                self.assertRaisesRegex(OSError, "disk full"):
            self.install(self.pin())
        self.assert_nothing_installed()

    def test_a_file_the_pin_does_not_name_is_refused_before_anything_is_downloaded(self):
        pin = self.pin()
        pin["sha256"] = {}
        with mock.patch.object(pinned_release.github_releases, "download") as download, \
                self.assertRaisesRegex(InstallError, "pins no SHA-256"):
            pinned_release.install(self.tool, pin, "Linux", "x86_64", self.root)
        download.assert_not_called()

    def test_one_that_is_pinned_is_installed_once_from_its_tag(self):
        download = self.install(self.pin())
        download.assert_called_once_with(
            f"https://github.com/{self.tool.repo}/releases/download/{self.tool.tag_prefix}9.8.7/{self.name}")
        self.assertEqual(self.binary.read_bytes(), PROGRAM)
        self.assertTrue(self.binary.stat().st_mode & 0o111)
        self.assertTrue(pinned_release.installed(self.tool, self.pin(), "Linux", "x86_64", self.root))
        self.install(self.pin()).assert_not_called()

    def test_one_there_that_only_says_it_is_the_pinned_one_is_replaced(self):
        self.binary.parent.mkdir(parents=True)
        self.binary.write_bytes(PROGRAM + b"# changed\n")   # still says "prog 9.8.7"
        self.binary.chmod(0o755)
        self.assertFalse(pinned_release.installed(self.tool, self.pin(), "Linux", "x86_64", self.root))
        self.install(self.pin()).assert_called_once()
        self.assertEqual(self.binary.read_bytes(), PROGRAM)

    def test_none_there_is_not_installed(self):
        self.assertFalse(pinned_release.installed(self.tool, self.pin(), "Linux", "x86_64", self.root))

    def test_none_there_is_not_installed_where_the_pin_names_no_sha256_either(self):
        # A missing file and a missing SHA-256 are not equal.
        pin = self.pin()
        pin["sha256"], pin["binary_sha256"] = {}, {}
        self.assertFalse(pinned_release.installed(self.tool, pin, "Linux", "x86_64", self.root))


class ArchivedInstallTests(InstallCases, Case):
    ARCHIVED = True

    def setUp(self):
        super().setUp()
        self.data = tar_gz({"prog": PROGRAM})

    def pin(self, sha256=None, binary_sha256=None):
        return {"version": "9.8.7", "sha256": {self.name: sha256 or hashlib.sha256(self.data).hexdigest()},
                "binary_sha256": {self.name: binary_sha256 or hashlib.sha256(PROGRAM).hexdigest()}}

    def test_a_program_in_it_that_is_not_what_is_pinned_is_refused_and_nothing_installed(self):
        with self.assertRaisesRegex(InstallError, "the prog in"):
            self.install(self.pin(binary_sha256="0" * 64))
        self.assert_nothing_installed()

    def test_a_pin_without_the_programs_sha256_is_refused_not_a_traceback(self):
        pin = self.pin()
        del pin["binary_sha256"]
        with mock.patch.object(pinned_release.github_releases, "download") as download, \
                self.assertRaisesRegex(InstallError, "binary_sha256"):
            pinned_release.install(self.tool, pin, "Linux", "x86_64", self.root)
        download.assert_not_called()

    def test_the_program_is_checked_by_its_own_sha256_not_the_archives(self):
        # An archive's SHA-256 is no proof of the program in it.
        self.assertEqual(pinned_release.pinned_program_sha256(self.tool, self.pin(), self.name),
                         hashlib.sha256(PROGRAM).hexdigest())
        self.assertNotEqual(hashlib.sha256(self.data).hexdigest(), hashlib.sha256(PROGRAM).hexdigest())


class UnarchivedInstallTests(InstallCases, Case):
    def setUp(self):
        super().setUp()
        self.data = PROGRAM

    def pin(self, sha256=None, binary_sha256=None):
        return {"version": "9.8.7", "sha256": {self.name: sha256 or hashlib.sha256(PROGRAM).hexdigest()}}

    def test_the_release_file_is_the_program_and_its_own_sha256_is_the_programs(self):
        self.assertEqual(pinned_release.pinned_program_sha256(self.tool, self.pin(), self.name),
                         self.pin()["sha256"][self.name])


class UpdateTests(Case):
    TODAY = dt.datetime(2026, 12, 7, tzinfo=dt.timezone.utc)

    def release(self, tag, days_old):
        return {"tag": tag, "published": self.TODAY - dt.timedelta(days=days_old)}

    def test_the_newest_release_settled_long_enough_is_taken(self):
        settled = pinned_release.SETTLE_DAYS
        releases = [self.release("prog-0.9.0", 90), self.release("prog-0.10.0", settled),
                    self.release("prog-0.11.0", settled - 1)]
        self.assertEqual(pinned_release.newest_settled(self.tool, releases, self.TODAY), "0.10.0")
        self.assertIsNone(pinned_release.newest_settled(self.tool, releases[2:], self.TODAY))

    def test_a_release_not_numbered_or_not_this_programs_is_passed_over(self):
        releases = [self.release("prog-0.9.0", 90), self.release("prog-1.0.0-rc1", 30), self.release("nightly", 30),
                    self.release("other-2.0.0", 30), self.release("v3.0.0", 30), self.release("9.0.0", 30)]
        self.assertEqual(pinned_release.newest_settled(self.tool, releases, self.TODAY), "0.9.0")

    def test_a_tag_prefix_is_taken_off_before_the_numbers_are_read(self):
        self.assertEqual(pinned_release.release_number("jq-1.8.2", "jq-"), (1, 8, 2))
        self.assertEqual(pinned_release.release_number("v0.13.3", "v"), (0, 13, 3))
        self.assertIsNone(pinned_release.release_number("jq-1.8.2-rc1", "jq-"))

    def update(self, pinned, releases, files=None):
        """update() with the pin at PINNED: what it wrote, or None, downloading from FILES."""
        before = json.dumps({"version": pinned, "sha256": {}})
        self.tool.pin.write_text(before, encoding="utf-8")
        with mock.patch("builtins.print"), \
                mock.patch.object(pinned_release.github_releases, "stable_releases", return_value=releases), \
                mock.patch.object(pinned_release.github_releases, "download",
                                  side_effect=lambda url: (files or {})[url.rsplit("/", 1)[1]]):
            self.assertEqual(pinned_release.update(self.tool, self.TODAY), 0)
        after = self.tool.pin.read_text(encoding="utf-8")
        return None if after == before else json.loads(after)

    def files(self, archived):
        wanted = sorted({pinned_release.asset_name(self.tool, "0.10.0", system, machine)
                         for system in self.tool.systems for machine in pinned_release.MACHINES})
        files = {name: tar_gz({"prog": f"prog for {name}".encode()}) if archived else f"prog for {name}".encode()
                 for name in wanted}
        sums = "".join(f"{hashlib.sha256(data).hexdigest()}  {name}\n" for name, data in files.items())
        files["sums.txt"] = (sums + f"{'0' * 64}  prog-0.10.0-freebsd-amd64\n").encode()
        return wanted, files

    def test_its_version_each_files_sha256_and_each_ones_program_are_pinned(self):
        self.tool = tool(self.tool.pin, archived=True)
        wanted, files = self.files(archived=True)
        written = self.update("0.9.0", [self.release("prog-0.10.0", 30)], files)
        self.assertEqual(written["version"], "0.10.0")
        self.assertEqual(written["sha256"], {name: hashlib.sha256(files[name]).hexdigest() for name in wanted})
        self.assertEqual(written["binary_sha256"],
                         {name: hashlib.sha256(f"prog for {name}".encode()).hexdigest() for name in wanted})

    def test_where_the_files_are_the_programs_only_their_sha256_are_pinned(self):
        wanted, files = self.files(archived=False)
        written = self.update("0.9.0", [self.release("prog-0.10.0", 30)], files)
        self.assertEqual(written, {"version": "0.10.0",
                                   "sha256": {name: hashlib.sha256(files[name]).hexdigest() for name in wanted}})

    def test_a_release_missing_a_file_for_a_computer_is_not_pinned(self):
        wanted, files = self.files(archived=False)
        files["sums.txt"] = "".join(line + "\n" for line in files["sums.txt"].decode().splitlines()
                                    if wanted[0] not in line).encode()
        with self.assertRaisesRegex(InstallError, f"checksums name no .*{wanted[0]}"):
            self.update("0.9.0", [self.release("prog-0.10.0", 30)], files)
        self.assertEqual(json.loads(self.tool.pin.read_text(encoding="utf-8"))["version"], "0.9.0")

    def test_a_file_that_is_not_what_the_checksums_say_is_not_pinned(self):
        wanted, files = self.files(archived=False)
        files[wanted[0]] = b"changed"
        with self.assertRaisesRegex(InstallError, "SHA-256"):
            self.update("0.9.0", [self.release("prog-0.10.0", 30)], files)
        self.assertEqual(json.loads(self.tool.pin.read_text(encoding="utf-8"))["version"], "0.9.0")

    def test_the_pin_only_ever_moves_on(self):
        # Pinned by hand ahead of the newest settled release: left as it is,
        # with nothing downloaded (no files to download from).
        releases = [self.release("prog-0.13.2", 30), self.release("prog-0.13.3", 2)]
        self.assertIsNone(self.update("0.13.3", releases))
        self.assertIsNone(self.update("0.13.10", releases))
        # The newest settled release is the pinned one already: nothing to pin again.
        self.assertIsNone(self.update("0.13.2", releases))


class MainTests(Case):
    def run_main(self, *argv):
        out = io.StringIO()
        err = io.StringIO()
        with mock.patch("sys.stdout", out), mock.patch("sys.stderr", err):
            code = pinned_release.main(self.tool, "doc", list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_the_checklist_is_the_tools_for_the_two_versions(self):
        self.assertEqual(self.run_main("--checklist", "1.0", "1.1"), (0, "- [ ] 1.0 to 1.1\n", ""))

    def test_a_failure_is_said_with_the_installers_name_and_exits_1(self):
        self.tool.pin.write_text(json.dumps({"version": "9.8.7", "sha256": {}}), encoding="utf-8")
        with mock.patch("platform.system", return_value="Linux"), mock.patch("platform.machine", return_value="x86_64"):
            code, _, err = self.run_main()
        self.assertEqual((code, err.startswith("pinned/prog.py: ")), (1, True))

    def test_a_download_or_the_api_failing_is_said_the_same_way_with_nothing_written(self):
        self.tool.pin.write_text(json.dumps({"version": "0.9.0", "sha256": {}}), encoding="utf-8")
        before = self.tool.pin.read_text(encoding="utf-8")
        settled = [{"tag": "prog-0.10.0", "published": dt.datetime(2000, 1, 1, tzinfo=dt.timezone.utc)}]
        for case, listing, download in (
                ("the API unreachable", URLError("no route"), None),
                ("an answer that is not JSON", ValueError("not JSON"), None),
                ("a download timing out", settled, TimeoutError("slow")),
                ("a failure that gives no reason", settled, TimeoutError())):
            with self.subTest(case=case), \
                    mock.patch.object(pinned_release.github_releases, "stable_releases",
                                      **{"side_effect" if isinstance(listing, Exception) else "return_value": listing}), \
                    mock.patch.object(pinned_release.github_releases, "download", side_effect=download):
                code, out, err = self.run_main("--update")
                self.assertEqual((code, out), (1, ""))
                self.assertRegex(err, r"\Apinned/prog\.py: \S")
                self.assertEqual(err.count("\n"), 1, err)
                self.assertEqual(self.tool.pin.read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()

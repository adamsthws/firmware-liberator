"""tools/repo/emulator_image.sh, the one image script every emulator image's
own image.sh runs: its tag, its release's name, and the archive it makes of
upstream, on an image made up for the test and an upstream of its own on disk.
Nothing is built, pulled or downloaded."""

import hashlib
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "repo" / "emulator_image.sh"


def tag_of(base: Path, inputs: list[str]) -> str:
    """The tag, worked out as the script says: each input file's SHA-256 as
    sha256sum prints it, by its path from the base, sorted, then hashed."""
    files = sorted(str(path.relative_to(base)) for name in inputs
                   for path in ([base / name] if (base / name).is_file() else (base / name).rglob("*"))
                   if path.is_file())
    listing = "".join(f"{hashlib.sha256((base / name).read_bytes()).hexdigest()}  {name}\n" for name in files)
    return hashlib.sha256(listing.encode()).hexdigest()[:16]


@unittest.skipUnless(shutil.which("bash") and shutil.which("sha256sum") and shutil.which("git") and shutil.which("xz"),
                     "needs bash, sha256sum, git and xz")
class EmulatorImageTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.folder)
        self.base = self.folder / "base"
        (self.base / "patches").mkdir(parents=True)
        (self.base / "patches" / "0001-a-fix.patch").write_text("a fix\n", encoding="utf-8")
        (self.base / "made-up.Dockerfile").write_text("FROM scratch\n", encoding="utf-8")
        self.upstream = self.folder / "upstream"
        self.upstream.mkdir()
        git = ["git", "-C", str(self.upstream), "-c", "user.name=test", "-c", "user.email=test@example.invalid",
               "-c", "commit.gpgsign=false"]
        subprocess.run(["git", "init", "-q", str(self.upstream)], check=True)
        (self.upstream / "src.c").write_text("int main(void) { return 0; }\n", encoding="utf-8")
        (self.upstream / "firmwares").mkdir()
        (self.upstream / "firmwares" / "big.bin").write_bytes(b"\0" * 64)
        subprocess.run([*git, "add", "-A"], check=True)
        subprocess.run([*git, "commit", "-q", "-m", "upstream"], check=True)
        self.commit = subprocess.run(["git", "-C", str(self.upstream), "rev-parse", "HEAD"], check=True,
                                     capture_output=True, text=True).stdout.strip()
        self.pin = self.base / "UPSTREAM"
        self.pin.write_text(f"# pinned\nrepo {self.upstream}\ncommit {self.commit}\n", encoding="utf-8")

    def image_sh(self, *args: str, pin: str | None = None) -> subprocess.CompletedProcess:
        if pin is not None:
            self.pin.write_text(pin, encoding="utf-8")
        caller = self.folder / "image.sh"
        caller.write_text(f"""#!/bin/bash
set -euo pipefail
IMAGE_TITLE="the made-up emulator"
IMAGE_BASE={self.base}
IMAGE_INPUTS=(UPSTREAM patches made-up.Dockerfile)
IMAGE_UPSTREAM={self.pin}
IMAGE_ABOUT="A made-up image's source.
Two lines of it."
IMAGE_ARCHIVED="src.c"
IMAGE_PREFIX=Upstream/
IMAGE_DOCKERFILE=made-up.Dockerfile
IMAGE_CONTEXT=(patches)
IMAGE_PUBLISHED=ghcr.io/example/made-up-emu
IMAGE_ENV=MADE_UP_EMU
. {SCRIPT}
""", encoding="utf-8")
        return subprocess.run(["bash", str(caller), *args], capture_output=True, text=True, timeout=60)

    def test_the_source_archive_is_made_and_pinned(self):
        out = self.folder / "out"
        out.mkdir()
        done = self.image_sh("source", str(out))
        self.assertEqual(done.returncode, 0, done.stderr)
        name = f"upstream-{self.commit[:7]}.tar.xz"
        archive = out / name
        sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.assertEqual(self.pin.read_text(encoding="utf-8"),
                         f"# A made-up image's source.\n# Two lines of it.\nrepo {self.upstream}\n"
                         f"commit {self.commit}\narchive {name}\nsha256 {sha}\n")
        self.assertIn(f"publish it as the release emulator-source-upstream-{self.commit[:7]}", done.stderr)
        listed = subprocess.run(["tar", "-tJf", str(archive)], check=True, capture_output=True, text=True).stdout
        self.assertEqual(listed.split(), ["Upstream/", "Upstream/src.c"])   # firmwares/ left out
        # The same commit makes the same bytes.
        again = self.folder / "again"
        again.mkdir()
        self.assertEqual(self.image_sh("source", str(again)).returncode, 0)
        self.assertEqual((again / name).read_bytes(), archive.read_bytes())

    def test_the_release_is_named_after_the_archive_and_commit(self):
        done = self.image_sh("release", pin=f"repo x\ncommit {self.commit}\narchive thing-1234567.tar.xz\nsha256 ab\n")
        self.assertEqual(done.stdout.strip(), f"emulator-source-thing-{self.commit[:7]}")

    def test_the_tag_hashes_the_inputs_alone(self):
        pin = f"repo x\ncommit {self.commit}\narchive a.tar.xz\nsha256 ab\n"
        first = self.image_sh("tag", pin=pin).stdout.strip()
        self.assertEqual(first, tag_of(self.base, ["UPSTREAM", "patches", "made-up.Dockerfile"]))
        (self.base / "not-an-input.txt").write_text("x\n", encoding="utf-8")
        self.assertEqual(self.image_sh("tag").stdout.strip(), first)
        (self.base / "patches" / "0001-a-fix.patch").write_text("a fix\n# a comment\n", encoding="utf-8")
        self.assertNotEqual(self.image_sh("tag").stdout.strip(), first)

    def test_a_pin_without_its_archive_serves_only_source(self):
        done = self.image_sh("tag")
        self.assertEqual(done.returncode, 2)
        self.assertIn("needs archive and sha256 (image.sh source makes them)", done.stderr)
        done = self.image_sh("tag", pin="commit 1234\n")
        self.assertEqual(done.returncode, 2)
        self.assertIn("needs repo and commit", done.stderr)

    def test_with_no_command_it_says_what_it_does(self):
        done = self.image_sh(pin=f"repo x\ncommit {self.commit}\narchive a.tar.xz\nsha256 ab\n")
        self.assertEqual(done.returncode, 2)
        self.assertIn("image.sh ensure IMAGE [--rebuild]", done.stdout)


if __name__ == "__main__":
    unittest.main()

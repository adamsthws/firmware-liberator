"""tools/repo/emulator_image.sh, the one image script every emulator image's
own image.sh runs: its tag, its release's name, and the archive it makes of
upstream, on an image made up for the test and an upstream of its own on disk.
Nothing is built, pulled or downloaded."""

import hashlib
import os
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

    def image_sh(self, *args: str, pin: str | None = None, by_hand: bool = False) -> subprocess.CompletedProcess:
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
{"IMAGE_ARCHIVE_BY_HAND=1" if by_hand else 'IMAGE_ARCHIVED="src.c"' + chr(10) + "IMAGE_PREFIX=Upstream/"}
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

    def test_a_pin_made_by_hand_moves_and_may_repair_a_pin_without_its_archive(self):
        """For an image whose archive git archive cannot make (QEMU's): pin
        names the archive and the commit, though UPSTREAM holds neither the
        archive nor its hash yet, as it does after only the commit was edited."""
        archive = self.folder / "upstream-abcdef0.tar.xz"
        archive.write_bytes(b"a made-up archive")
        commit = "abcdef0" + "0" * 33
        bare = f"repo {self.upstream}\ncommit {self.commit}\n"
        done = self.image_sh("tag", pin=bare, by_hand=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("needs archive and sha256 (image.sh pin ARCHIVE COMMIT makes them)", done.stderr)
        done = self.image_sh("pin", str(archive), commit, by_hand=True)
        self.assertEqual(done.returncode, 0, done.stderr)
        sha = hashlib.sha256(archive.read_bytes()).hexdigest()
        self.assertEqual(self.pin.read_text(encoding="utf-8"),
                         f"# A made-up image's source.\n# Two lines of it.\nrepo {self.upstream}\n"
                         f"commit {commit}\narchive {archive.name}\nsha256 {sha}\n")
        self.assertIn(f"publish it as the release emulator-source-upstream-{commit[:7]}", done.stderr)

    def test_a_pin_made_by_hand_is_refused_unless_it_is_named_and_of_the_commit_it_names(self):
        commit = "abcdef0" + "0" * 33
        for name, command in (("upstream-1234567.tar.xz", commit),      # another commit's
                              ("other-abcdef0.tar.xz", commit),         # another project's
                              ("upstream-abcdef0.tar", commit),         # not an xz archive
                              ("upstream-abcdef0.tar.xz", commit[:7]),  # not the full commit
                              ("upstream-abcdef0.tar.xz", commit.upper())):
            archive = self.folder / name
            archive.write_bytes(b"a made-up archive")
            before = self.pin.read_bytes()
            done = self.image_sh("pin", str(archive), command, by_hand=True)
            self.assertEqual(done.returncode, 2, (name, command))
            self.assertEqual(self.pin.read_bytes(), before, (name, command))
        done = self.image_sh("pin", str(self.folder / "missing-abcdef0.tar.xz"), commit, by_hand=True)
        self.assertEqual(done.returncode, 2)
        self.assertIn("pin: the archive is named upstream-...-abcdef0.tar.xz", self.image_sh(
            "pin", str(self.folder / "other-abcdef0.tar.xz"), commit, by_hand=True).stderr)

    def test_source_and_pin_each_serve_only_the_image_they_are_for(self):
        archive = self.folder / "upstream-abcdef0.tar.xz"
        archive.write_bytes(b"a made-up archive")
        done = self.image_sh("source", str(self.folder), by_hand=True)
        self.assertEqual((done.returncode, done.stderr.strip()), (2, "source is not how this image's pin moves"))
        before = self.pin.read_bytes()
        done = self.image_sh("pin", str(archive), "abcdef0" + "0" * 33)
        self.assertEqual((done.returncode, done.stderr.strip()), (2, "pin is not how this image's pin moves"))
        self.assertEqual(self.pin.read_bytes(), before)

    def docker_says(self, local_arch: str, pulled_arch: str, here: str = "arm64") -> Path:
        """Docker a stand-in, on a computer whose Docker runs HERE's images: the
        image already there is LOCAL_ARCH's, one pulled PULLED_ARCH's, each
        labelled with the tag. What it was asked goes to the file returned."""
        tag = self.image_sh("tag", pin=f"repo x\ncommit {self.commit}\narchive a.tar.xz\nsha256 ab\n").stdout.strip()
        calls = self.folder / "calls"
        bin_dir = self.folder / "bin"
        bin_dir.mkdir()
        (bin_dir / "docker").write_text(f"""#!/bin/sh
echo "$*" >> {calls}
case "$*" in
  "version -f {{{{.Server.Arch}}}}") echo {here} ;;
  *"autoflash.built-from"*) echo {tag} ;;
  "image inspect -f {{{{.Architecture}}}} ghcr.io/"*) echo {pulled_arch} ;;
  "image inspect -f {{{{.Architecture}}}} "*) echo {local_arch} ;;
esac
""", encoding="utf-8")
        (bin_dir / "docker").chmod(0o755)
        return calls

    def run_with_docker(self, *args: str) -> subprocess.CompletedProcess:
        """image.sh ARGS, with the shared scripts copied into a tree of the
        test's own, so the lock ensure takes is in its captures/, not this
        checkout's."""
        tree = self.folder / "tree" / "tools" / "repo"
        tree.mkdir(parents=True)
        for script in (SCRIPT, ROOT / "tools" / "repo" / "emulator-room.sh"):
            shutil.copyfile(script, tree / script.name)
        caller = self.folder / "image.sh"
        caller.write_text(caller.read_text(encoding="utf-8").replace(str(SCRIPT), str(tree / SCRIPT.name)),
                          encoding="utf-8")
        return subprocess.run(["bash", str(caller), *args], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "PATH": f"{self.folder / 'bin'}:{os.environ['PATH']}"})

    def test_an_image_for_this_processor_is_used_as_it_is(self):
        calls = self.docker_says(local_arch="arm64", pulled_arch="arm64")
        done = self.run_with_docker("ensure", "made-up-emu")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("pull", calls.read_text(encoding="utf-8"))

    def test_one_for_another_processor_is_pulled_again_for_this_ones(self):
        calls = self.docker_says(local_arch="amd64", pulled_arch="arm64")
        done = self.run_with_docker("ensure", "made-up-emu")
        self.assertEqual(done.returncode, 0, done.stderr)
        tag = self.image_sh("tag").stdout.strip()
        self.assertIn(f"pull -q ghcr.io/example/made-up-emu:{tag}", calls.read_text(encoding="utf-8"))
        self.assertIn(f"tag ghcr.io/example/made-up-emu:{tag} made-up-emu", calls.read_text(encoding="utf-8"))

    def test_a_published_one_for_another_processor_alone_is_not_used(self):
        calls = self.docker_says(local_arch="amd64", pulled_arch="amd64")
        done = self.run_with_docker("pull", "made-up-emu")
        self.assertEqual(done.returncode, 1)
        self.assertIn("is not for this computer's processor: built here instead", done.stderr)
        self.assertNotIn(" made-up-emu\n", calls.read_text(encoding="utf-8"))   # never tagged as the image

    def test_with_no_command_it_says_what_it_does(self):
        done = self.image_sh(pin=f"repo x\ncommit {self.commit}\narchive a.tar.xz\nsha256 ab\n")
        self.assertEqual(done.returncode, 2)
        self.assertIn("image.sh ensure IMAGE [--rebuild]", done.stdout)


if __name__ == "__main__":
    unittest.main()

"""tools/repo/publish_emulator_image.py: each processor's image built where
it is missing, and the hash's tag made one for them all - an image published
before for amd64 alone kept as it is. Docker and image.sh are stand-ins
saying what they were asked; nothing is built or pushed."""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tools.repo import publish_emulator_image as publish

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = ROOT / "tools" / "repo" / "publish_emulator_image.py"
IMAGE = "ghcr.io/someone/made-up-emu:0123456789abcdef"


@unittest.skipIf(shutil.which("bash") is None, "no bash")
class PublishTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.dir = Path(temp.name)
        self.calls = self.dir / "calls"
        self.registry = self.dir / "registry"   # each reference published: its --verbose manifest, a file each
        self.registry.mkdir()
        (self.dir / "docker").write_text(f"""#!/bin/bash
echo "docker $*" >> {self.calls}
if [ "$1 $2 $3" = "manifest inspect --verbose" ]; then
    file="{self.registry}/$(printf '%s' "$4" | tr '/:@' '___')"
    [ -f "$file" ] || {{ echo "no such manifest: $4" >&2; exit 1; }}
    cat "$file"
fi
""", encoding="utf-8")
        (self.dir / "image.sh").write_text(f"""#!/bin/bash
echo "image.sh $*" >> {self.calls}
[ "$1" != tag ] || echo 0123456789abcdef
""", encoding="utf-8")
        for name in ("docker", "image.sh"):
            (self.dir / name).chmod(0o755)

    def publish_as(self, reference, *arches, listed=None):
        entries = [{"Ref": reference, "Descriptor": {"digest": f"sha256:{arch}-digest",
                                                    "platform": {"architecture": arch, "os": "linux"}}}
                   for arch in arches]
        if listed is None:
            listed = len(arches) > 1
        if listed:   # a list's attestations name no platform of their own
            entries.append({"Descriptor": {"digest": "sha256:att", "platform": {"architecture": "unknown",
                                                                                "os": "unknown"}}})
        name = re.sub(r"[/:@]", "_", reference)
        (self.registry / name).write_text(json.dumps(entries if listed else entries[0]), encoding="utf-8")

    def run_it(self, *args):
        summary = self.dir / "summary"
        done = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, timeout=60,
                              env={**os.environ, "PATH": f"{self.dir}:{os.environ['PATH']}",
                                   "GITHUB_REPOSITORY_OWNER": "SomeOne", "GITHUB_STEP_SUMMARY": str(summary)})
        asked = self.calls.read_text(encoding="utf-8").splitlines() if self.calls.exists() else []
        return done, asked, summary.read_text(encoding="utf-8") if summary.exists() else ""

    def test_a_processor_missing_is_built_there_and_pushed_under_its_own_tag(self):
        done, asked, summary = self.run_it("build", str(self.dir / "image.sh"), "made-up-emu", "arm64")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn(f"image.sh build {IMAGE}-arm64", asked)
        self.assertIn(f"docker push {IMAGE}-arm64", asked)
        self.assertIn(f"Published {IMAGE}-arm64", summary)

    def test_one_the_tag_has_already_is_not_built_again(self):
        self.publish_as(IMAGE, "amd64")   # published before it was published for both
        done, asked, summary = self.run_it("build", str(self.dir / "image.sh"), "made-up-emu", "amd64")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse([line for line in asked if "build" in line or "push" in line], asked)
        self.assertIn("published already for amd64", summary)

    def test_the_tag_is_made_one_for_both_keeping_the_amd64_one_published_before(self):
        self.publish_as(IMAGE, "amd64")
        self.publish_as(f"{IMAGE}-arm64", "arm64")
        done, asked, summary = self.run_it("merge", str(self.dir / "image.sh"), "made-up-emu")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(asked[-1], f"docker buildx imagetools create -t {IMAGE} "
                                    f"ghcr.io/someone/made-up-emu@sha256:amd64-digest {IMAGE}-arm64")
        self.assertIn(f"Published {IMAGE} for amd64, arm64", summary)

    def test_a_new_tag_is_made_from_each_processors_own(self):
        for arch in publish.ARCHES:
            self.publish_as(f"{IMAGE}-{arch}", arch)
        done, asked, _ = self.run_it("merge", str(self.dir / "image.sh"), "made-up-emu")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(asked[-1], f"docker buildx imagetools create -t {IMAGE} "
                         + " ".join(f"{IMAGE}-{arch}" for arch in publish.ARCHES))

    def test_a_tag_for_both_already_is_left(self):
        self.publish_as(IMAGE, *publish.ARCHES)
        done, asked, summary = self.run_it("merge", str(self.dir / "image.sh"), "made-up-emu")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertFalse([line for line in asked if "imagetools" in line], asked)
        self.assertIn("published already for amd64, arm64", summary)

    def test_a_processor_with_nothing_published_fails_the_tag(self):
        self.publish_as(f"{IMAGE}-amd64", "amd64")
        done, asked, _ = self.run_it("merge", str(self.dir / "image.sh"), "made-up-emu")
        self.assertEqual(done.returncode, 1)
        self.assertIn("nothing published for arm64", done.stderr)
        self.assertFalse([line for line in asked if "imagetools" in line], asked)

    def test_anything_else_says_what_it_does(self):
        done, _, _ = self.run_it("build", "image.sh", "made-up-emu", "riscv64")
        self.assertEqual(done.returncode, 2)
        self.assertIn("publish_emulator_image.py build IMAGE_SH NAME ARCH", done.stderr)


class WorkflowTests(unittest.TestCase):
    """Each image's workflow builds on a runner of every processor ARCHES
    names, natively, then makes the tag: the jobs held once, in the workflow
    each calls with its image."""

    PUBLISH = ".github/workflows/emulator-image-publish.yml"
    WORKFLOWS = {"autoflash-emu": (".github/workflows/emulator-image.yml", "tools/espressif/emulator/image.sh"),
                 "autoflash-bekensim-emu": (".github/workflows/bekensim-emulator-image.yml", "tools/bekensim/image.sh")}

    def test_each_processor_is_built_on_its_own_runner_then_tagged(self):
        text = (ROOT / self.PUBLISH).read_text(encoding="utf-8")
        arches = re.findall(r"- arch: (\w+)\n\s+runner: (\S+)", text)
        self.assertEqual(arches, [("amd64", "ubuntu-24.04"), ("arm64", "ubuntu-24.04-arm")])
        self.assertEqual(tuple(arch for arch, _ in arches), publish.ARCHES)
        self.assertIn('publish_emulator_image.py build "$IMAGE_SH" "$IMAGE_NAME" "$ARCH"', text)
        self.assertIn('publish_emulator_image.py merge "$IMAGE_SH" "$IMAGE_NAME"\n', text)
        self.assertIn("needs: image", text)
        self.assertNotIn("--platform", text)

    def test_each_image_is_published_through_them_alone(self):
        for name, (workflow, image_sh) in self.WORKFLOWS.items():
            with self.subTest(workflow=workflow):
                text = (ROOT / workflow).read_text(encoding="utf-8")
                self.assertIn(f"uses: ./{self.PUBLISH}\n", text)
                self.assertIn(f"image-sh: {image_sh}\n", text)
                self.assertIn(f"image-name: {name}\n", text)
                self.assertIn(f"      - {self.PUBLISH}\n", text, "a change to the jobs publishes again")
                self.assertNotIn("runs-on:", text, "a job of its own")

    def test_the_image_scripts_let_docker_pick_the_processor(self):
        for script in ("tools/espressif/emulator/image.sh", "tools/repo/emulator_image.sh"):
            self.assertNotIn("--platform", (ROOT / script).read_text(encoding="utf-8"), script)


if __name__ == "__main__":
    unittest.main()

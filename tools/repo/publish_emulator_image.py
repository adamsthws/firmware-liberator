#!/usr/bin/env python3
"""An emulator's image published for each processor a computer runs it on:
x86-64 (amd64) and ARM (arm64, an Apple Silicon Mac's), under one tag, from
which `docker pull` takes the computer's own. Run by the image's workflow
(.github/workflows/emulator-image.yml, bekensim-emulator-image.yml):

    publish_emulator_image.py build IMAGE_SH NAME ARCH
        on a runner of ARCH: the image IMAGE_SH builds (its image.sh), built
        there natively and pushed as ghcr.io/<owner>/NAME:<tag>-ARCH - unless
        <tag> has ARCH already
    publish_emulator_image.py merge IMAGE_SH NAME
        <tag> made one tag for every one of ARCHES, from each <tag>-ARCH, or
        from what <tag> already holds (an image published before it was
        published for both: its amd64 one, unchanged)

<tag> is the hash `IMAGE_SH tag` gives, so a tag is never published twice
with different contents; <owner> is GITHUB_REPOSITORY_OWNER, and what each
did goes to GITHUB_STEP_SUMMARY.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys

# Each processor the images are published for, as Docker names it: the
# workflows build one on a runner of each (a test holds their matrix to this).
ARCHES = ("amd64", "arm64")


def say(line: str) -> None:
    print(line, flush=True)
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary:
        with open(summary, "a", encoding="utf-8") as f:
            f.write(line + "\n")


def run(*command: str) -> None:
    subprocess.run(command, check=True)


def published(reference: str) -> dict[str, str]:
    """What REFERENCE holds for each processor: {arch: digest}, Linux's alone
    (a list's attestations have none); {} where it is not published."""
    done = subprocess.run(["docker", "manifest", "inspect", "--verbose", reference], capture_output=True, text=True)
    if done.returncode:
        return {}
    found = json.loads(done.stdout)
    held = {}
    for entry in found if isinstance(found, list) else [found]:
        descriptor = entry.get("Descriptor", {})
        platform = descriptor.get("platform", {})
        if platform.get("os") == "linux" and platform.get("architecture") in ARCHES:
            held[platform["architecture"]] = descriptor["digest"]
    return held


def image_of(image_sh: str, name: str) -> str:
    tag = subprocess.run([image_sh, "tag"], check=True, capture_output=True, text=True).stdout.strip()
    return f"ghcr.io/{os.environ['GITHUB_REPOSITORY_OWNER'].lower()}/{name}:{tag}"


def build(image_sh: str, name: str, arch: str) -> int:
    image = image_of(image_sh, name)
    if arch in published(image) or arch in published(f"{image}-{arch}"):
        say(f"{image} is published already for {arch}")
        return 0
    run(image_sh, "build", f"{image}-{arch}")
    run("docker", "push", f"{image}-{arch}")
    say(f"Published {image}-{arch}")
    return 0


def merge(image_sh: str, name: str) -> int:
    image = image_of(image_sh, name)
    held = published(image)
    if set(held) == set(ARCHES):
        say(f"{image} is published already for {', '.join(ARCHES)}")
        return 0
    sources = []
    for arch in ARCHES:
        if published(f"{image}-{arch}"):
            sources.append(f"{image}-{arch}")
        elif arch in held:
            sources.append(f"{image.rsplit(':', 1)[0]}@{held[arch]}")
        else:
            print(f"{image}: nothing published for {arch}", file=sys.stderr)
            return 1
    run("docker", "buildx", "imagetools", "create", "-t", image, *sources)
    say(f"Published {image} for {', '.join(ARCHES)}")
    return 0


def main(argv: list[str]) -> int:
    if len(argv) == 4 and argv[0] == "build" and argv[3] in ARCHES:
        return build(*argv[1:])
    if len(argv) == 3 and argv[0] == "merge":
        return merge(*argv[1:])
    print(__doc__.strip(), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

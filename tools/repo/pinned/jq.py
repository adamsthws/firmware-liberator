#!/usr/bin/env python3
"""Install jq, the JSON filter bw-peek (the Claude Code plugin that draws bw's
tickets) runs, at the release tools/repo/pinned/jq.json pins
(tools/repo/pinned/README.md).

    python3 tools/repo/pinned/jq.py            install it, unless it is there already
    python3 tools/repo/pinned/jq.py --update   pin the newest release SETTLE_DAYS old, if newer, and the
                                               SHA-256 of each of its files (the pin-update workflow, for
                                               jq-update.yml)
    python3 tools/repo/pinned/jq.py --checklist OLD NEW
                                               the lines of the pull request moving the pin

It goes in the main checkout's .venv/jq/, a folder of its own, so that putting
it on PATH puts nothing else there, and a linked worktree uses the same one.
tools/repo/bin/jq runs it. jq's releases are the programs themselves, so the
download is checked against the pinned SHA-256 before anything is installed,
and one there already is kept only where it is the pinned jq, by its SHA-256.
The rest is tools/repo/pinned/release.py, which bw's installer shares.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.repo.pinned import release  # noqa: E402

REPO = "jqlang/jq"


def asset(version: str, os_name: str, arch: str) -> str:
    """The release's file: jq-linux-amd64, jq-macos-arm64, jq-windows-amd64.exe (every one of them from jq 1.8.2)."""
    return f"jq-{os_name}-{arch}{'.exe' if os_name == 'windows' else ''}"


def checklist(old: str, new: str) -> list[str]:
    return [f"- [ ] Read [what changed](https://github.com/{REPO}/blob/jq-{new}/NEWS.md) "
            f"([the code](https://github.com/{REPO}/compare/jq-{old}...jq-{new})): bw-peek runs jq on bw's "
            "output, so look for a change in how a filter is read or its output written."]


TOOL = release.Tool(
    name="jq", installer="pinned/jq.py", repo=REPO, pin=Path(__file__).with_name("jq.json"), tag_prefix="jq-",
    folder="jq", program="jq", asset=asset, checksums=lambda version: "sha256sum.txt",
    systems={"Linux": "linux", "Darwin": "macos", "Windows": "windows"}, extract=None, checklist=checklist)


def load_pin() -> dict:
    return release.load_pin(TOOL)


def binary_path(system: str, root: Path = ROOT) -> Path:
    return release.binary_path(TOOL, system, root)


def installed(pin: dict, system: str, machine: str, root: Path = ROOT) -> bool:
    return release.installed(TOOL, pin, system, machine, root)


def main(argv: list[str] | None = None) -> int:
    return release.main(TOOL, __doc__, argv)


if __name__ == "__main__":
    sys.exit(main())

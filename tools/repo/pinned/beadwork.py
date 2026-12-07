#!/usr/bin/env python3
"""Install bw (beadwork), the issue tracker this repository's own work is
tracked in, at the release tools/repo/pinned/beadwork.json pins
(tools/repo/beadwork/README.md).

    python3 tools/repo/pinned/beadwork.py            install it, unless it is there already
    python3 tools/repo/pinned/beadwork.py --update   pin the newest release SETTLE_DAYS old, if newer, the
                                                     SHA-256 of each of its files and of the bw in each
                                                     (the pin-update workflow, for beadwork-update.yml)
    python3 tools/repo/pinned/beadwork.py --checklist OLD NEW
                                                     the lines of the pull request moving the pin

It goes in the main checkout's .venv/beadwork/, a folder of its own, so that putting
it on PATH puts nothing else there, and a linked worktree uses the same one.
tools/repo/bin/bw runs it. The download, and the bw in it, are checked against
the pinned SHA-256 before anything is installed; one there already is kept
only where it is the pinned bw, by its SHA-256. The rest is
tools/repo/pinned/release.py, which jq's installer shares.
"""

from __future__ import annotations

import io
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.repo.pinned import release  # noqa: E402
from tools.repo.pinned.release import InstallError  # noqa: E402

REPO = "jallum/beadwork"


def asset(version: str, os_name: str, arch: str) -> str:
    return f"beadwork_{version}_{os_name}_{arch}.{'zip' if os_name == 'windows' else 'tar.gz'}"


def binary_from(archive: bytes, name: str, binary: str) -> bytes:
    """The program out of a release's archive: the member named BINARY."""
    if name.endswith(".zip"):
        with zipfile.ZipFile(io.BytesIO(archive)) as zipped:
            members = [member for member in zipped.namelist() if member.rsplit("/", 1)[-1] == binary]
            if members:
                return zipped.read(members[0])
    else:
        with tarfile.open(fileobj=io.BytesIO(archive), mode="r:gz") as tarred:
            for member in tarred.getmembers():
                if member.isfile() and member.name.rsplit("/", 1)[-1] == binary:
                    return tarred.extractfile(member).read()
    raise InstallError(f"{name} holds no {binary}")


def extract(archive: bytes, name: str) -> bytes:
    return binary_from(archive, name, "bw.exe" if name.endswith(".zip") else "bw")


def checklist(old: str, new: str) -> list[str]:
    """What a maintainer ticks off in the pull request moving the pin from OLD to NEW."""
    return [
        f"- [ ] Read [what changed](https://github.com/{REPO}/blob/v{new}/CHANGELOG.md) "
        f"([the code](https://github.com/{REPO}/compare/v{old}...v{new})), above all in `bw sync`: how it "
        "fetches, merges and pushes. `tools/repo/beadwork/sync.sh` relies on bw pushing with the git program; "
        "the unit tests' tripwire (`tests/repo/test_beadwork_sync.py`) fails where it no longer does.",
        "- [ ] Read how `bw create` and `bw update` read their flags (`cmd/bw/helpers.go`, `create.go`, "
        "`update.go`): `tools/repo/beadwork/rules.py` keeps a copy, and refuses a flag it does not list. The "
        "unit tests' tripwire (`tests/repo/test_beadwork_rules.py`) fails where bw reads a listed one "
        "differently; list a new flag there to let it through.",
        "- [ ] Where the issues' layout changed (an upgrade step in the changelog), run `bw upgrade repo` once "
        "this is merged, then `bw sync`.",
        # Until jallum/beadwork#154 is in the pinned beadwork: tools/repo/upstream_integration/beadwork_154_version_check.py
        "- [ ] Close the issue bw may have opened to upgrade itself (label `beadwork-upgrade`): this is that upgrade.",
    ]


TOOL = release.Tool(
    name="bw", installer="pinned/beadwork.py", repo=REPO, pin=Path(__file__).with_name("beadwork.json"),
    tag_prefix="v", folder="beadwork", program="bw", asset=asset,
    checksums=lambda version: f"beadwork_{version}_checksums.txt",
    systems={"Linux": "linux", "Darwin": "darwin", "Windows": "windows"}, extract=extract, checklist=checklist)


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

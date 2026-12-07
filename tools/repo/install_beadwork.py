#!/usr/bin/env python3
"""Install bw (beadwork), the issue tracker this repository's own work is
tracked in, at the release tools/repo/beadwork-pin.json pins
(docs/technical-details.md#the-issue-tracker-bw).

    python3 tools/repo/install_beadwork.py            install it, unless it is there already
    python3 tools/repo/install_beadwork.py --update   pin the newest release SETTLE_DAYS old, if newer, the
                                                      SHA-256 of each of its files and of the bw in each
                                                      (the beadwork-update workflow)

It goes in the main checkout's .venv/beadwork/, a folder of its own, so that putting
it on PATH puts nothing else there, and a linked worktree uses the same one.
tools/repo/bin/bw runs it. The download, and the bw in it, are checked against
the pinned SHA-256 before anything is installed; one there already is kept
only where it is the pinned bw, by its SHA-256.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import io
import json
import os
import platform
import sys
import tarfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.repo import github_releases  # noqa: E402
from tools.repo.main_checkout import main_checkout  # noqa: E402

REPO = "jallum/beadwork"
PIN = Path(__file__).with_name("beadwork-pin.json")
# A release is pinned once it has been out this long, as Dependabot waits for
# the rest (.github/dependabot.yml): time for a bad one to be pulled or fixed.
SETTLE_DAYS = 7
SYSTEMS = {"Linux": "linux", "Darwin": "darwin", "Windows": "windows"}
MACHINES = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}


class InstallError(RuntimeError):
    pass


def load_pin() -> dict:
    return json.loads(PIN.read_text(encoding="utf-8"))


def asset_name(version: str, system: str, machine: str) -> str:
    """The release file for this computer, as bw's releases name them."""
    try:
        os_name, arch = SYSTEMS[system], MACHINES[machine.lower()]
    except KeyError:
        raise InstallError(f"bw has no release for {system} on {machine}") from None
    return f"beadwork_{version}_{os_name}_{arch}.{'zip' if os_name == 'windows' else 'tar.gz'}"


def binary_path(system: str, root: Path = ROOT) -> Path:
    """Where bw is installed: in the main checkout's .venv/beadwork/."""
    return (main_checkout(root) or root) / ".venv" / "beadwork" / ("bw.exe" if system == "Windows" else "bw")


def sha256_of(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def installed(pin: dict, system: str, machine: str, root: Path = ROOT) -> bool:
    """Whether the bw installed is the pinned one: its SHA-256, not what it says it is."""
    name = asset_name(pin["version"], system, machine)
    return sha256_of(binary_path(system, root)) == pin["binary_sha256"].get(name)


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


def install(pin: dict, system: str, machine: str, root: Path = ROOT) -> Path:
    """The pinned bw installed, if it is not already; its path."""
    binary = binary_path(system, root)
    if installed(pin, system, machine, root):
        print(f"bw {pin['version']} is installed already: {binary}")
        return binary
    name = asset_name(pin["version"], system, machine)
    if name not in pin["sha256"] or name not in pin["binary_sha256"]:
        raise InstallError(f"{PIN.name} pins no SHA-256 for {name}")
    program = checked_binary(pin["version"], name, pin["sha256"][name])
    found = hashlib.sha256(program).hexdigest()
    if found != pin["binary_sha256"][name]:
        raise InstallError(f"the bw in {name}: SHA-256 {found}, but {PIN.name} pins {pin['binary_sha256'][name]}: "
                           "nothing installed")
    binary.parent.mkdir(parents=True, exist_ok=True)
    part = binary.with_name(binary.name + ".part")
    part.write_bytes(program)
    part.chmod(0o755)
    os.replace(part, binary)
    print(f"bw {pin['version']} installed: {binary}")
    return binary


def checked_binary(version: str, name: str, sha256: str) -> bytes:
    """The program in release VERSION's file NAME, downloaded and checked against SHA256."""
    archive = github_releases.download(f"https://github.com/{REPO}/releases/download/v{version}/{name}")
    found = hashlib.sha256(archive).hexdigest()
    if found != sha256:
        raise InstallError(f"{name}: SHA-256 {found}, but {sha256} was expected: nothing installed")
    return binary_from(archive, name, "bw.exe" if name.endswith(".zip") else "bw")


def checksums(text: str) -> dict[str, str]:
    """A release's checksums file, as `sha256sum` writes it: each file's SHA-256."""
    found = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2:
            found[parts[1].lstrip("*")] = parts[0].lower()
    return found


def release_number(version: str) -> tuple[int, ...] | None:
    """A version's numbers, to order releases by; None for one not all numbers
    (a tag such as v1.0.0-rc1, a test release not marked as one)."""
    parts = version.removeprefix("v").split(".")
    return tuple(int(part) for part in parts) if all(part.isdigit() for part in parts) else None


def newest_settled(releases: list[dict], today: dt.datetime) -> str | None:
    """The newest release's version at least SETTLE_DAYS old."""
    settled = [release for release in releases if (today - release["published"]).days >= SETTLE_DAYS
               and release_number(release["tag"])]
    if not settled:
        return None
    return max(settled, key=lambda release: release_number(release["tag"]))["tag"].removeprefix("v")


def update(today: dt.datetime) -> int:
    pin = load_pin()
    version = newest_settled(github_releases.stable_releases(REPO), today)
    # Only ever on: a pin moved on by hand, or a newest release taken back, is not undone.
    if version is None or release_number(version) <= (release_number(pin["version"]) or ()):
        print(f"bw {pin['version']} is pinned already: no newer release is {SETTLE_DAYS} days old")
        return 0
    PIN.write_text(json.dumps(release_pin(version), indent=2) + "\n", encoding="utf-8")
    print(f"bw {version} pinned, in place of {pin['version']}")
    return 0


def release_pin(version: str) -> dict:
    """Release VERSION's pin: the SHA-256 of each of its files, from its
    checksums file, and of the bw in each, from the file itself."""
    sums = checksums(github_releases.download(
        f"https://github.com/{REPO}/releases/download/v{version}/beadwork_{version}_checksums.txt").decode())
    wanted = sorted({asset_name(version, system, machine) for system in SYSTEMS for machine in MACHINES})
    missing = [name for name in wanted if name not in sums]
    if missing:
        raise InstallError(f"bw {version}'s checksums name no {', '.join(missing)}")
    binaries = {name: hashlib.sha256(checked_binary(version, name, sums[name])).hexdigest() for name in wanted}
    return {"version": version, "sha256": {name: sums[name] for name in wanted}, "binary_sha256": binaries}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--update", action="store_true", help="pin the newest settled release")
    args = parser.parse_args(argv)
    try:
        if args.update:
            return update(dt.datetime.now(dt.timezone.utc))
        install(load_pin(), platform.system(), platform.machine())
    except InstallError as error:
        print(f"install_beadwork: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())

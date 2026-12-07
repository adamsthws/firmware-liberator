"""A program this repository pins to a GitHub release and installs
(beadwork.py, jq.py): the pin file's version and SHA-256, the
install checked against them, and the pin moved on to a newer release. What
differs between programs - the release file's name, whether it is an archive,
the program's folder - is a `Tool`; each installer says its own.

The pin file holds the release's `version` and `sha256`, the SHA-256 of each
release file the program is installed from. Where that file is an archive
(`Tool.extract`), `binary_sha256` holds the SHA-256 of the program in each;
where it is the program itself, its own SHA-256 is the program's.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import platform
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.repo import github_releases  # noqa: E402
from tools.repo.main_checkout import main_checkout  # noqa: E402

# A release is pinned once it has been out this long, as Dependabot waits for
# the rest (.github/dependabot.yml): time for a bad one to be pulled or fixed.
SETTLE_DAYS = 7
MACHINES = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}


class InstallError(RuntimeError):
    pass


@dataclass(frozen=True)
class Tool:
    name: str                                        # as people say it: "bw"
    installer: str                                   # the script that installs it, for messages
    repo: str                                        # owner/name on GitHub
    pin: Path
    tag_prefix: str                                  # what a release's tag has before its version
    folder: str                                      # in the main checkout's .venv
    program: str                                     # the program's file name, without .exe
    asset: Callable[[str, str, str], str]            # (version, system, machine) -> the release file, as named
    checksums: Callable[[str], str]                  # version -> the release's checksums file
    systems: dict[str, str]                          # platform.system() -> the release files' word for it
    extract: Callable[[bytes, str], bytes] | None    # (archive, file's name) -> the program; None: the file is it
    checklist: Callable[[str, str], list[str]]       # (old, new) -> a pull request's lines to tick


def load_pin(tool: Tool) -> dict:
    return json.loads(tool.pin.read_text(encoding="utf-8"))


def asset_name(tool: Tool, version: str, system: str, machine: str) -> str:
    """The release file for this computer, as the program's releases name them."""
    try:
        os_name, arch = tool.systems[system], MACHINES[machine.lower()]
    except KeyError:
        raise InstallError(f"{tool.name} has no release for {system} on {machine}") from None
    return tool.asset(version, os_name, arch)


def binary_path(tool: Tool, system: str, root: Path = ROOT) -> Path:
    """Where the program is installed: in the main checkout's .venv, in a folder of its own."""
    return (main_checkout(root) or root) / ".venv" / tool.folder / (tool.program + (".exe" if system == "Windows" else ""))


def sha256_of(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return None


def pinned_program_sha256(tool: Tool, pin: dict, name: str) -> str | None:
    """The SHA-256 the pin gives the program in release file NAME."""
    key = "binary_sha256" if tool.extract else "sha256"
    if key not in pin:
        raise InstallError(f"{tool.pin.name} has no {key}")
    return pin[key].get(name)


def installed(tool: Tool, pin: dict, system: str, machine: str, root: Path = ROOT) -> bool:
    """Whether the program installed is the pinned one: its SHA-256, not what it says it is."""
    pinned = pinned_program_sha256(tool, pin, asset_name(tool, pin["version"], system, machine))
    return pinned is not None and sha256_of(binary_path(tool, system, root)) == pinned


def download_asset(tool: Tool, version: str, name: str) -> bytes:
    return github_releases.download(
        f"https://github.com/{tool.repo}/releases/download/{tool.tag_prefix}{version}/{name}")


def checked_binary(tool: Tool, version: str, name: str, sha256: str) -> bytes:
    """The program in release VERSION's file NAME, downloaded and checked against SHA256."""
    data = download_asset(tool, version, name)
    found = hashlib.sha256(data).hexdigest()
    if found != sha256:
        raise InstallError(f"{name}: SHA-256 {found}, but {sha256} was expected: nothing installed")
    return tool.extract(data, name) if tool.extract else data


def install(tool: Tool, pin: dict, system: str, machine: str, root: Path = ROOT) -> Path:
    """The pinned program installed, if it is not already; its path."""
    binary = binary_path(tool, system, root)
    if installed(tool, pin, system, machine, root):
        print(f"{tool.name} {pin['version']} is installed already: {binary}")
        return binary
    name = asset_name(tool, pin["version"], system, machine)
    if name not in pin["sha256"] or pinned_program_sha256(tool, pin, name) is None:
        raise InstallError(f"{tool.pin.name} pins no SHA-256 for {name}")
    program = checked_binary(tool, pin["version"], name, pin["sha256"][name])
    found = hashlib.sha256(program).hexdigest()
    # Where the file is the program, checked_binary has checked it already.
    if tool.extract and found != pinned_program_sha256(tool, pin, name):
        raise InstallError(f"the {tool.name} in {name}: SHA-256 {found}, but {tool.pin.name} pins "
                           f"{pinned_program_sha256(tool, pin, name)}: nothing installed")
    binary.parent.mkdir(parents=True, exist_ok=True)
    part = binary.with_name(binary.name + ".part")
    try:
        part.write_bytes(program)
        part.chmod(0o755)
        os.replace(part, binary)
    except OSError:
        part.unlink(missing_ok=True)   # nothing half-written left behind
        raise
    print(f"{tool.name} {pin['version']} installed: {binary}")
    return binary


def checksums(text: str) -> dict[str, str]:
    """A release's checksums file, as `sha256sum` writes it: each file's SHA-256."""
    found = {}
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2:
            found[parts[1].lstrip("*")] = parts[0].lower()
    return found


def release_number(version: str, prefix: str) -> tuple[int, ...] | None:
    """A version's numbers, to order releases by; None for one not all numbers
    (a tag such as v1.0.0-rc1, a test release not marked as one)."""
    parts = version.removeprefix(prefix).split(".")
    return tuple(int(part) for part in parts) if all(part.isdigit() for part in parts) else None


def newest_settled(tool: Tool, releases: list[dict], today: dt.datetime) -> str | None:
    """The newest release's version at least SETTLE_DAYS old."""
    settled = [release for release in releases if (today - release["published"]).days >= SETTLE_DAYS
               and release["tag"].startswith(tool.tag_prefix) and release_number(release["tag"], tool.tag_prefix)]
    if not settled:
        return None
    return max(settled, key=lambda release: release_number(release["tag"], tool.tag_prefix))["tag"].removeprefix(
        tool.tag_prefix)


def release_pin(tool: Tool, version: str) -> dict:
    """Release VERSION's pin: the SHA-256 of each of its files, from its
    checksums file, and where they are archives of the program in each, from the file itself."""
    sums = checksums(download_asset(tool, version, tool.checksums(version)).decode())
    wanted = sorted({asset_name(tool, version, system, machine) for system in tool.systems for machine in MACHINES})
    missing = [name for name in wanted if name not in sums]
    if missing:
        raise InstallError(f"{tool.name} {version}'s checksums name no {', '.join(missing)}")
    pin = {"version": version, "sha256": {name: sums[name] for name in wanted}}
    # Each file downloaded and checked against the checksums, as an install does.
    programs = {name: checked_binary(tool, version, name, sums[name]) for name in wanted}
    if tool.extract:
        pin["binary_sha256"] = {name: hashlib.sha256(data).hexdigest() for name, data in programs.items()}
    return pin


def update(tool: Tool, today: dt.datetime) -> int:
    pin = load_pin(tool)
    version = newest_settled(tool, github_releases.stable_releases(tool.repo), today)
    # Only ever on: a pin moved on by hand, or a newest release taken back, is not undone.
    if version is None or release_number(version, "") <= (release_number(pin["version"], "") or ()):
        print(f"{tool.name} {pin['version']} is pinned already: no newer release is {SETTLE_DAYS} days old")
        return 0
    tool.pin.write_text(json.dumps(release_pin(tool, version), indent=2) + "\n", encoding="utf-8")
    print(f"{tool.name} {version} pinned, in place of {pin['version']}")
    return 0


def main(tool: Tool, doc: str, argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=doc, formatter_class=argparse.RawDescriptionHelpFormatter)
    action = parser.add_mutually_exclusive_group()
    action.add_argument("--update", action="store_true", help="pin the newest settled release")
    action.add_argument("--checklist", nargs=2, metavar=("OLD", "NEW"),
                        help="the lines of a pull request moving the pin from OLD to NEW")
    args = parser.parse_args(argv)
    try:
        if args.update:
            return update(tool, dt.datetime.now(dt.timezone.utc))
        if args.checklist:
            print("\n".join(tool.checklist(*args.checklist)))
            return 0
        install(tool, load_pin(tool), platform.system(), platform.machine())
    # A download or GitHub's API failing (OSError: URLError, a timeout) or
    # answering with what is not JSON (ValueError) is said as an install's
    # failure is, with nothing written.
    except (InstallError, OSError, ValueError) as error:
        print(f"{tool.installer}: {str(error) or type(error).__name__}", file=sys.stderr)
        return 1
    return 0

#!/usr/bin/env python3
"""Which fixes made upstream let this repository drop a workaround it carries
until the fix reaches the version it uses: one check each in this folder,
tools/repo/upstream_integration/ (its README says how a check works).

    python3 tools/repo/upstream_integration/judge.py
        every check: its state, pull request, title and file
    python3 tools/repo/upstream_integration/judge.py --pull-request WORKFLOW
        the checks whose fix is in the version used of each project WORKFLOW
        moves, as a section of a pull request's text (the update workflows, on
        the new version); empty for a workflow that moves nothing a check is for
    python3 tools/repo/upstream_integration/judge.py --issue
        the weekly issue kept on GitHub (with gh, in GITHUB_REPOSITORY): opened
        when a check needs acting on, or a pin held by hand has fallen behind
        (a Claude Code plugin's marketplace in the dev container's managed settings), a
        comment when that list changes, and closed when none does (the
        upstream-integration workflow)

A check it cannot judge (GitHub out of reach, or bw not installed) is said on
stderr, the others still are, and it exits 1; a pull request's section says
so too, and with --issue the issue is left as it was. With --pull-request,
any other error in loading or judging the checks is said in the section too:
its workflow opens the pull request regardless.
"""

from __future__ import annotations

import argparse
import enum
import http.client
import importlib.util
import json
import os
import platform
import re
import subprocess
import sys
import traceback
import urllib.error
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from tools.repo.emulator_images import EMULATORS, upstream_pin  # noqa: E402
from tools.repo.github_releases import github  # noqa: E402
from tools.repo.pinned import beadwork as bw_install  # noqa: E402

FOLDER = Path(__file__).parent
# How a check is named in a comment or a doc: its path from the repository's root.
FOLDER_PATH = FOLDER.relative_to(ROOT).as_posix()
SCRIPT = f"{FOLDER_PATH}/{Path(__file__).name}"
# What the folder holds besides its checks and its README.
NOT_CHECKS = {"__init__.py", Path(__file__).name}
# The workflow that keeps the issue (--issue), and the issue it keeps.
ISSUE_WORKFLOW = "upstream-integration.yml"
ISSUE_LABEL = "upstream-integration"
ISSUE_TITLE = "Upstream fixes ready to simplify"
# Who the workflow's issue and comments are by: GitHub Actions' token, as gh
# names it, a comment's author by its login and an issue's as the app.
ISSUE_BOT = "github-actions"
ISSUE_AUTHOR = f"app/{ISSUE_BOT}"
# The update workflows --pull-request is for: each project's own, and one for
# each program pinned to a release (a tools/repo/pinned/<tool>.json, moved by
# pin-update.yml), which has an empty section where no check is for it (jq's).
PIN_UPDATE_WORKFLOWS = {f"{pin.stem}-update.yml" for pin in (ROOT / "tools" / "repo" / "pinned").glob("*.json")}
# Where a plugin's marketplace is pinned, to a commit that only a person moves.
SETTINGS_PATH = ".devcontainer/claude-managed-settings.json"
SETTINGS = ROOT / SETTINGS_PATH
MOVED_HEADING = "Pinned by hand, and moved on upstream"
MOVED_ASK = (f"Read what changed, then move the pin (`ref` in `{SETTINGS_PATH}`) on: no workflow "
             "does.")


class State(enum.Enum):
    READY = "In the version this repository uses"
    MERGED = "Merged upstream, not yet in the version this repository uses"
    CLOSED = "Closed upstream without being merged"
    OPEN = "Still open upstream"


# What each state asks of you, in the weekly issue.
ASKS = {
    State.READY: "Drop or weigh each workaround as it says, and delete its check in the same change.",
    State.MERGED: "Move each pin past the merge by hand, and drop the workaround in the same change: no workflow "
                  "moves the pin, or its update fails on the patch the fix replaces.",
    State.CLOSED: "See whether each was fixed another way. Keep the workaround, or delete its check and "
                  "its comments once you decide against it.",
}


@dataclass(frozen=True)
class Project:
    repo: str                                   # owner/name on GitHub
    pinned: Callable[[], frozenset[str]]        # every tag or commit of it this repository uses now
    workflow: str | None                        # the workflow that moves the pin; None: moved by hand
    program: Callable[[], bytes] | None = None  # what a check's PROBE is looked for in


def bw_pinned() -> frozenset[str]:
    return frozenset({f"v{bw_install.load_pin()['version']}"})


def bw_program() -> bytes:
    """The pinned bw's program: never another, which would say nothing of the pin."""
    pin, system = bw_install.load_pin(), platform.system()
    if not bw_install.installed(pin, system, platform.machine()):
        raise bw_install.InstallError(f"bw {pin['version']} is not installed: run python3 tools/repo/pinned/beadwork.py")
    return bw_install.binary_path(system).read_bytes()


def recorded(firmware: str, field: str) -> Callable[[], frozenset[str]]:
    """A reader of every `field` firmware.json records of its `firmware`
    builds, for each chip and device: each commit the firmware is built from."""
    def read() -> frozenset[str]:
        # Here, not above: update_firmware brings in the whole conversion tool.
        from tools.repo import update_firmware
        found = frozenset(section[firmware][field] for family in ("espressif", "beken")
                          for section in update_firmware.load_pins().get(family, {}).values()
                          if field in section.get(firmware, {}))
        if not found:
            raise ValueError(f"firmware.json records no {firmware} {field}")
        return found
    return read


def emulator_pinned(folder: Path) -> Callable[[], frozenset[str]]:
    """A reader of the commit an emulator's UPSTREAM pins (image.sh pin moves it)."""
    return lambda: frozenset({upstream_pin(folder)["commit"]})


# Each project a check can be for, by the prefix of the check's file name. Each
# repo is also the one its pin's source names, which a test holds: its update's
# code, an emulator's UPSTREAM, or for the SDK, NOTICES.md beside its commit.
PROJECTS = {
    "beadwork": Project(bw_install.REPO, bw_pinned, "beadwork-update.yml", bw_program),
    "tasmota": Project("arendst/Tasmota", recorded("tasmota", "commit"), "firmware-update.yml"),
    "openbeken": Project("openshwprojects/OpenBK7231T_App", recorded("openbeken", "app_commit"),
                         "firmware-update.yml"),
    "beken_freertos_sdk": Project("NonPIayerCharacter/beken_freertos_sdk", recorded("openbeken", "sdk_commit"),
                                  "firmware-update.yml"),
    "lcgamboa_qemu": Project("lcgamboa/qemu", emulator_pinned(EMULATORS["espressif"]), None),
    "bekenemulator": Project("openshwprojects/BekenEmulator", emulator_pinned(EMULATORS["bekensim"]), None),
}


@dataclass(frozen=True)
class Check:
    name: str               # the file's name, without .py
    project: str            # its key in PROJECTS
    pull: int
    title: str              # the docstring's first paragraph
    where: tuple[str, ...]  # the files, from the repository's root, that carry the workaround
    then: str               # Markdown: what to drop or weigh once the fix is in the version used
    probe: str | None       # looked for in the project's program: found, the fix is in

    @property
    def repo(self) -> str:
        return PROJECTS[self.project].repo

    @property
    def url(self) -> str:
        return f"https://github.com/{self.repo}/pull/{self.pull}"

    @property
    def path(self) -> str:
        return f"{FOLDER_PATH}/{self.name}.py"

    @property
    def moved_by_hand(self) -> bool:
        """Whether its project's pin moves past the merge only by hand: no
        workflow moves it, or the workaround is a patch an update applies,
        which fails once the pin holds the fix, so that update never comes."""
        return PROJECTS[self.project].workflow is None or any(path.endswith(".patch") for path in self.where)


def project_of(name: str) -> str:
    """The PROJECTS key a check's name starts with, followed by _: the longest, so
    beken_freertos_sdk_13 is never taken for a shorter key."""
    for key in sorted(PROJECTS, key=len, reverse=True):
        if name.startswith(f"{key}_"):
            return key
    raise ValueError(f"{name}.py: its name starts with no project of PROJECTS")


def load(path: Path) -> Check:
    spec = importlib.util.spec_from_file_location(f"upstream_integration_{path.stem}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    missing = [field for field in ("PULL", "WHERE", "THEN") if not hasattr(module, field)]
    if missing or not module.__doc__:
        raise ValueError(f"{path.name}: no {', '.join(missing) or 'docstring'}")
    return Check(path.stem, project_of(path.stem), module.PULL, " ".join(module.__doc__.split("\n\n")[0].split()),
                 tuple(module.WHERE), module.THEN, getattr(module, "PROBE", None))


def checks() -> list[Check]:
    """Every check in the folder (FOLDER), in name order."""
    return [load(path) for path in sorted(FOLDER.glob("*.py")) if path.name not in NOT_CHECKS]


def merged_into(repo: str, pull: int, refs: frozenset[str]) -> State:
    """Where pull request `pull` of `repo` is, against `refs` (tags or commits):
    READY once every one holds its merge."""
    if not refs:
        raise ValueError(f"no pin of {repo} to judge #{pull} against")
    found = github(f"repos/{repo}/pulls/{pull}")
    if not found["merged"]:
        return State.OPEN if found["state"] == "open" else State.CLOSED
    # From the merge to each ref: "ahead" or "identical" where the ref holds it.
    held = all(github(f"repos/{repo}/compare/{found['merge_commit_sha']}...{ref}?per_page=1")["status"]
               in ("ahead", "identical") for ref in sorted(refs))
    return State.READY if held else State.MERGED


def state(check: Check, refs: frozenset[str], program: bytes | None = None) -> State:
    """The check's PROBE found in the program says READY at once; not found,
    GitHub decides, as a fix can be in another form."""
    if check.probe and program is not None and check.probe.encode() in program:
        return State.READY
    return merged_into(check.repo, check.pull, refs)


# What leaves a check unjudged: GitHub out of reach or refusing (URLError,
# HTTPError, an answer cut short), an answer without its fields, a pin not
# read, or the pinned bw not installed.
UNJUDGED = (OSError, http.client.HTTPException, ValueError, KeyError, bw_install.InstallError)


def judge(selected: list[Check]) -> tuple[list[tuple[Check, State]], list[tuple[Check, Exception]]]:
    """Each check's state, each project's pin and program read once, as is
    a failure to read one."""
    read: dict[tuple[str, str], object] = {}

    def once(project: str, what: str, reader: Callable[[], object]):
        if (project, what) not in read:
            try:
                read[project, what] = reader()
            except UNJUDGED as error:
                read[project, what] = error
        if isinstance(read[project, what], Exception):
            raise read[project, what]
        return read[project, what]

    judged, failed = [], []
    for check in selected:
        project = PROJECTS[check.project]
        try:
            refs = once(check.project, "pinned", project.pinned)
            program = once(check.project, "program", project.program) if check.probe else None
            judged.append((check, state(check, refs, program)))
        except UNJUDGED as error:
            failed.append((check, error))
    return judged, failed


def settings_pins() -> list[tuple[str, str]]:
    """Each GitHub repository a Claude Code marketplace in SETTINGS is pinned
    in, with the commit it is pinned to; a marketplace pinned to no ref is left out."""
    marketplaces = json.loads(SETTINGS.read_text(encoding="utf-8")).get("extraKnownMarketplaces", {})
    return [(source["repo"], source["ref"]) for source in (found["source"] for found in marketplaces.values())
            if source.get("source") == "github" and source.get("ref")]


def moved_pins() -> list[str]:
    """A line for each pin of `settings_pins` whose repository's default branch
    has commits past it; none for one that has not."""
    lines = []
    for repo, ref in settings_pins():
        branch = github(f"repos/{repo}")["default_branch"]
        if github(f"repos/{repo}/compare/{ref}...{branch}?per_page=1")["ahead_by"]:
            # No count: the issue's list changes when a line does, not with each new commit.
            lines.append(f"- [ ] [{repo}](https://github.com/{repo}/compare/{ref}...{branch}): "
                         f"`{branch}` is past the pinned `{ref[:7]}` (`{SETTINGS_PATH}`)")
    return lines


def markdown(check: Check) -> str:
    return f"- [ ] [{check.repo}#{check.pull}]({check.url}): {check.title} {check.then} (`{check.path}`)"


def pull_request_text(judged: list[tuple[Check, State]], unjudged: bool) -> str:
    """A pull request's section, a blank line after it: each check whose fix
    is in the version now used, and a line where one could not be judged;
    empty where neither."""
    lines = [markdown(check) for check, found in judged if found is State.READY]
    if unjudged:
        lines.append(f"- [ ] `{SCRIPT}` could not judge every check: see the run's log.")
    if not lines:
        return ""
    return "\n".join(("### Upstream fixes in the versions now pinned", "", *lines, "", ""))


def actionable(check: Check, found: State) -> bool:
    """What the weekly issue lists: a fix in the version used, one closed
    unmerged, and one merged whose pin moves only by hand. Any other merged
    fix comes in its update workflow's pull request."""
    return found in (State.READY, State.CLOSED) or (found is State.MERGED and check.moved_by_hand)


def issue_text(judged: list[tuple[Check, State]], moved: list[str] = ()) -> str:
    """The weekly issue's text, with the pins by hand that moved on (moved_pins);
    empty where nothing needs acting on."""
    sections = []
    for each in (State.READY, State.MERGED, State.CLOSED):
        lines = [markdown(check) for check, found in judged if found is each and actionable(check, found)]
        if lines:
            sections.append("\n".join((f"### {each.value}", "", ASKS[each], "", *lines)))
    if moved:
        sections.append("\n".join((f"### {MOVED_HEADING}", "", MOVED_ASK, "", *moved)))
    if not sections:
        return ""
    return "\n\n".join((*sections, f"Kept by the `{ISSUE_WORKFLOW}` workflow: a comment when this list changes, "
                        f"and closed when nothing needs acting on. `python3 {SCRIPT}` lists every check, those "
                        "merged but not yet in the version used too: a fix taken into a release some other way "
                        "than by its merge shows only there."))


def run_gh(*args: str) -> str:
    """gh's output, on the workflow's repository; a failure raises."""
    return subprocess.run(["gh", *args, "-R", os.environ["GITHUB_REPOSITORY"]], check=True, stdout=subprocess.PIPE,
                          text=True).stdout


def listed(text: str) -> list[str]:
    """What an issue's text or comment lists: its headings and checks, each
    box ticked or not, without the words around them, which can change alone."""
    return [re.sub(r"^- \[[ xX]\] ", "- [ ] ", line) for line in text.replace("\r\n", "\n").split("\n")
            if line.startswith(("### ", "- ["))]


def has_label(name: str) -> bool:
    """Whether the workflow's repository has the label `name`, by its exact
    name: gh's label search matches words and gives 30 at most."""
    try:
        github(f"repos/{os.environ['GITHUB_REPOSITORY']}/labels/{name}")
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return False
        raise
    return True


def keep_issue(text: str) -> str:
    """The issue kept to `text`: opened, a comment where the list changed, or
    closed where it is empty. Its own text is never rewritten, so what was
    said stays. Says what it did."""
    # The workflow's own issue: one a person opened with the label is theirs.
    found = [issue["number"] for issue in json.loads(run_gh("issue", "list", "--label", ISSUE_LABEL, "--state",
                                                             "open", "--json", "number,author"))
             if issue["author"]["login"] == ISSUE_AUTHOR]
    if not found:
        if not text:
            return "Nothing needs acting on, and no issue is open."
        # Made where missing: one there is left as a maintainer set it.
        if not has_label(ISSUE_LABEL):
            run_gh("label", "create", ISSUE_LABEL, "--color", "FBCA04", "--description",
                   f"Kept by the {ISSUE_WORKFLOW} workflow")
        run_gh("issue", "create", "--title", ISSUE_TITLE, "--label", ISSUE_LABEL, "--body", text)
        return "Opened the issue."
    number = str(found[0])
    if not text:
        run_gh("issue", "close", number, "--comment", "Nothing needs acting on now.")
        return f"Closed #{number}: nothing needs acting on."
    issue = json.loads(run_gh("issue", "view", number, "--json", "body,comments"))
    # The list as last said: the issue's text, or the workflow's last comment on it.
    said = [issue["body"], *(comment["body"] for comment in issue["comments"]
                             if comment["author"]["login"] == ISSUE_BOT)]
    if listed(said[-1]) == listed(text):
        return f"#{number} already says this."
    run_gh("issue", "comment", number, "--body", text)
    return f"Commented on #{number}: the list changed."


def say_failed(failed: list[tuple[Check, Exception]]) -> None:
    for check, error in failed:
        print(f"{check.path}: not judged: {error}", file=sys.stderr)
    if not os.environ.get("GITHUB_TOKEN") and any(
            isinstance(error, urllib.error.HTTPError) and error.code in (403, 429) for _, error in failed):
        print("GitHub refused, perhaps for its limit of requests: GITHUB_TOKEN set raises it.", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    outputs = parser.add_mutually_exclusive_group()
    outputs.add_argument("--pull-request", metavar="WORKFLOW",
                         choices=sorted(PIN_UPDATE_WORKFLOWS | {project.workflow for project in PROJECTS.values()
                                                                if project.workflow}))
    outputs.add_argument("--issue", action="store_true")
    args = parser.parse_args(argv)
    if args.issue and not os.environ.get("GITHUB_REPOSITORY"):
        parser.error(f"--issue keeps the issue on GitHub, in GITHUB_REPOSITORY, which the {ISSUE_WORKFLOW} "
                     "workflow sets")
    try:
        selected = checks()
        if args.pull_request:
            selected = [check for check in selected if PROJECTS[check.project].workflow == args.pull_request]
        judged, failed = judge(selected)
        moved, moved_unjudged = [], False
        if args.issue:
            try:
                moved = moved_pins()
            except UNJUDGED as error:
                print(f"{SETTINGS_PATH}: pins not judged: {error}", file=sys.stderr)
                moved_unjudged = True
    except Exception:  # Anything: a check file refused, an answer of a form not foreseen, a bug.
        if not args.pull_request:
            raise
        # Its workflow opens the pull request whatever this exits with: the
        # section says it is missing, never leaves it out without a word.
        traceback.print_exc()
        print(pull_request_text([], unjudged=True), end="")
        return 1
    say_failed(failed)
    if args.issue:
        if failed or moved_unjudged:
            print("The issue is left as it was.", file=sys.stderr)
        else:
            print(keep_issue(issue_text(judged, moved)))
    elif args.pull_request:
        print(pull_request_text(judged, unjudged=bool(failed)), end="")
    else:
        for check, found in judged:
            print(f"{found.name:<6}  {check.repo}#{check.pull}: {check.title} ({check.path})")
    return 1 if failed or moved_unjudged else 0


if __name__ == "__main__":
    sys.exit(main())

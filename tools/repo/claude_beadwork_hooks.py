#!/usr/bin/env python3
"""Claude Code's hooks for bw, the issue tracker (.claude/settings.json,
docs/technical-details.md#the-issue-tracker-bw):

    claude_beadwork_hooks.py session-start   tools/repo/bin, and with it bw as this
                                             repository runs it, first on the PATH of
                                             each command the session runs (CLAUDE_ENV_FILE)
    claude_beadwork_hooks.py stop            a sync started where there may be one to do
                                             (beadwork_sync.sh --background); then the
                                             newest of the beadwork branch's commits no
                                             remote is known to hold, leak-scanned here and
                                             now with nothing fetched, and the last sync's
                                             record read: Claude told of a finding, or of a
                                             refusal whose commit is still on the branch,
                                             to take it out

The hook's input is a JSON object on stdin. Exit status 2 from the Stop hook
keeps Claude working, told why from stderr; never when stop_hook_active says
Claude is working on already because of a Stop hook, so it cannot go round
for ever. A finding is told at the end of every turn until it is taken out.
The scan is of SCAN_AT_MOST commits, so a turn's end waits about two seconds
at most however many wait to be pushed; an older one the sync refused is told
from its record, which a sync that fails since, before its scan passes,
leaves as it is.
Anything that goes wrong here exits 1, which stops nothing.
"""

from __future__ import annotations

import os
import sys

# Run as a script, Python puts this file's folder first on sys.path, where a
# file named as a standard module (json.py, re.py) would be imported in its
# place: taken off before anything is imported.
if __name__ == "__main__" and sys.path and os.path.realpath(sys.path[0] or os.curdir) == os.path.dirname(
        os.path.realpath(__file__)):
    del sys.path[0]

import json  # noqa: E402 - after sys.path is put right
import shlex  # noqa: E402
import subprocess  # noqa: E402
from pathlib import Path  # noqa: E402

CHECKOUT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(CHECKOUT))

KEEP_WORKING, BROKEN = 2, 1
BIN = CHECKOUT / "tools" / "repo" / "bin"
BRANCH = "beadwork"
# Each remote's copy of the branch, as last seen: what none holds may be
# pushed by the next sync (beadwork_sync.sh's SEEN_ON_A_REMOTE).
SEEN_ON_A_REMOTE = f"refs/remotes/*/{BRANCH}"
# The newest commits the Stop hook scans of those: the scan's setting up, about
# a second, and some 20 ms a commit.
SCAN_AT_MOST = 50
# What the last sync came to, in the git common dir (beadwork_sync.sh's outcome).
OUTCOME = "beadwork-sync.outcome"


def session_start() -> int:
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if not env_file:
        return 0
    line = f'export PATH={shlex.quote(str(BIN))}:"$PATH"\n'
    path = Path(env_file)
    # Run again on a resumed session, into the same file: once is enough.
    if path.exists() and line in path.read_text(encoding="utf-8").splitlines(keepends=True):
        return 0
    with path.open("a", encoding="utf-8") as file:
        file.write(line)
    return 0


def findings() -> list[str]:
    """What the leak scan finds in the newest SCAN_AT_MOST commits the next
    sync may push: none where the branch has none no remote holds, or there
    is no branch."""
    from tools.repo import leak_scan   # here: SessionStart needs none of it
    try:
        commits = leak_scan.git("rev-list", f"--max-count={SCAN_AT_MOST}", f"refs/heads/{BRANCH}",
                                "--not", f"--glob={SEEN_ON_A_REMOTE}").split()
    except subprocess.CalledProcessError:
        return []
    if not commits:
        return []
    scanner = leak_scan.Scanner()
    for commit in commits:
        leak_scan.scan_commit(scanner, commit.decode())
    return scanner.found()


def refusal() -> str:
    """What the last sync said, where the leak scan refused it and the commit
    it refused is still on the branch; else nothing."""
    from tools.repo import leak_scan
    try:
        common = leak_scan.git("rev-parse", "--path-format=absolute", "--git-common-dir").decode().strip()
        # Whatever a remote said in it: a byte that is not UTF-8 never stops the hook.
        first, _, said = (Path(common) / OUTCOME).read_text(encoding="utf-8", errors="replace").partition("\n")
        word, _, commit = first.partition(" ")
        if word != "blocked":
            return ""
        leak_scan.git("merge-base", "--is-ancestor", commit, f"refs/heads/{BRANCH}")
    except (OSError, subprocess.CalledProcessError):
        return ""
    return said


def start_sync() -> None:
    try:
        subprocess.run([str(BIN / "bw"), "sync", "--background"], cwd=CHECKOUT, stdin=subprocess.DEVNULL,
                       capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError) as error:
        print(f"claude_beadwork_hooks: no sync started ({error})", file=sys.stderr)


def stop(hook_input: dict) -> int:
    # First, so a scan cut short by the hook's timeout leaves it started; it
    # scans for itself what it pushes.
    start_sync()
    if hook_input.get("stop_hook_active"):
        return 0
    found = findings()
    if found:
        print("The leak scan found, in the beadwork branch's commits (bw's issues, public once synced):\n"
              + "\n".join(found)
              + "\nNo sync pushes them. Run bw sync: it says how to take them out "
              "(docs/technical-details.md#when-the-leak-scan-refuses-a-sync).", file=sys.stderr)
        return KEEP_WORKING
    said = refusal()
    if said:
        print("The leak scan refused the last sync of the beadwork branch (bw's issues), and the commit it "
              "refused is still on the branch. The sync said:\n" + said.rstrip("\n")
              + "\n(docs/technical-details.md#when-the-leak-scan-refuses-a-sync)", file=sys.stderr)
        return KEEP_WORKING
    return 0


def main(argv: list[str]) -> int:
    if argv[1:] == ["session-start"]:
        return session_start()
    if argv[1:] == ["stop"]:
        try:
            hook_input = json.load(sys.stdin)
        except ValueError as error:
            print(f"claude_beadwork_hooks: the hook's input is not JSON ({error})", file=sys.stderr)
            return BROKEN
        try:
            return stop(hook_input if isinstance(hook_input, dict) else {})
        except (OSError, subprocess.SubprocessError) as error:
            print(f"claude_beadwork_hooks: {error}", file=sys.stderr)
            return BROKEN
    print(__doc__, file=sys.stderr)
    return BROKEN


if __name__ == "__main__":
    sys.exit(main(sys.argv))

#!/usr/bin/env python3
"""Claude Code's hooks for bw, the issue tracker (.claude/settings.json,
tools/repo/beadwork/README.md):

    claude_hooks.py session-start   tools/repo/bin, and with it bw as this repository
                                    runs it, first on the PATH of each command the
                                    session runs (CLAUDE_ENV_FILE); and where bw-peek
                                    runs (turned on in the settings, and FUNCTION_HOOKS),
                                    a message if it would not find this repository's
                                    bw and jq, pinned and installed (bw-peek runs them
                                    from the PATH Claude Code started with), or, on
                                    Windows, that it cannot run them at all
    claude_hooks.py stop            a sync started where there may be one to do
                                    (sync.sh --background); then the newest of the
                                    beadwork branch's commits no remote is known to
                                    hold, leak-scanned here and now with nothing
                                    fetched, and the last sync's record read: Claude
                                    told of a finding, or of a refusal whose commit is
                                    still on the branch, to take it out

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
import platform  # noqa: E402
import shlex  # noqa: E402
import shutil  # noqa: E402
import subprocess  # noqa: E402
from pathlib import Path  # noqa: E402

CHECKOUT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(CHECKOUT))

from tools.repo.main_checkout import main_checkout  # noqa: E402

KEEP_WORKING, BROKEN = 2, 1
# The setting that lets a plugin (bw-peek) run hooks of its own, which
# .claude/settings.json sets in its env.
FUNCTION_HOOKS = "CLAUDE_CODE_ENABLE_FUNCTION_HOOKS"
BIN = CHECKOUT / "tools" / "repo" / "bin"
# The plugin, as .claude/settings.json's enabledPlugins names it; the person's
# own settings.local.json may turn it off, and wins.
BW_PEEK = "bw-peek@bw-peek"
SETTINGS = ("settings.json", "settings.local.json")
# Said, where bw-peek is on, on Windows, instead of what missing_tools finds:
# tools/repo/bin's bw and jq are sh scripts with no extension, which Windows
# does not run by name.
WINDOWS = ("bw and jq, which bw-peek cannot run by name on Windows (tools/repo/bin's are sh scripts, with no "
           ".exe): run Claude Code under WSL")
BRANCH = "beadwork"
# Each remote's copy of the branch, as last seen: what none holds may be
# pushed by the next sync (sync.sh's SEEN_ON_A_REMOTE).
SEEN_ON_A_REMOTE = f"refs/remotes/*/{BRANCH}"
# The newest commits the Stop hook scans of those: the scan's setting up, about
# a second, and some 20 ms a commit.
SCAN_AT_MOST = 50
# What the last sync came to, in the git common dir (sync.sh's outcome).
OUTCOME = "beadwork-sync.outcome"


def bw_peek_enabled() -> bool:
    """Whether the settings turn bw-peek on: the last of .claude/settings.json
    and settings.local.json to say so of it, which says it is on."""
    enabled = None
    for name in SETTINGS:
        try:
            plugins = json.loads((CHECKOUT / ".claude" / name).read_text(encoding="utf-8")).get("enabledPlugins")
        except (OSError, ValueError, AttributeError):   # none, not JSON, or not an object
            continue
        if isinstance(plugins, dict) and BW_PEEK in plugins:
            enabled = plugins[BW_PEEK]
    return enabled is True


def this_repository(bin_dir: Path) -> bool:
    """Whether BIN_DIR is this repository's tools/repo/bin: this checkout's, or
    another checkout's of the same repository, a linked worktree's or the main
    checkout's, whose wrappers run the same programs."""
    if bin_dir.resolve() == BIN.resolve():
        return True
    if bin_dir.resolve().parts[-3:] != ("tools", "repo", "bin"):
        return False
    main = main_checkout(bin_dir.resolve().parents[2])
    return main is not None and main == main_checkout(CHECKOUT)


def missing_tools() -> list[str]:
    """What bw-peek would lack, of bw and jq, each with how to get it: the PATH
    this hook runs with (Claude Code's own, which bw-peek uses, before
    CLAUDE_ENV_FILE changes anything) does not find it, or finds another than
    this repository's own first, or its pinned release is not installed."""
    from tools.repo.pinned import beadwork, jq, release   # here: only where bw-peek runs
    found = []
    for name, program in (("bw", beadwork), ("jq", jq)):
        try:
            pinned = program.installed(program.load_pin(), platform.system(), platform.machine())
        except release.InstallError:
            pinned = False
        on_path = shutil.which(name)
        if on_path is None:
            found.append(f"{name} is not on the PATH: put tools/repo/bin on the PATH Claude Code starts with")
        elif not this_repository(Path(on_path).parent):
            found.append(f"{name} on the PATH is {on_path}, not this repository's tools/repo/bin/{name}: "
                         "tools/repo/bin must come first on the PATH Claude Code starts with")
        elif not pinned:
            found.append(f"the pinned {name} is not installed: run tools/repo/setup-dev")
    return found


def session_start() -> int:
    env_file = os.environ.get("CLAUDE_ENV_FILE")
    if env_file:
        line = f'export PATH={shlex.quote(str(BIN))}:"$PATH"\n'
        path = Path(env_file)
        # Run again on a resumed session, into the same file: once is enough.
        if not path.exists() or line not in path.read_text(encoding="utf-8").splitlines(keepends=True):
            with path.open("a", encoding="utf-8") as file:
                file.write(line)
    if os.environ.get(FUNCTION_HOOKS) == "1" and bw_peek_enabled():
        lacking = missing_tools() if platform.system() != "Windows" else [WINDOWS]
        if lacking:
            # Shown to the person, never a reason to stop the session.
            print(json.dumps({"systemMessage": "bw-peek (the plugin that draws bw's tickets) runs bw, and jq for a "
                              "ticket's children and each board's ticket ids, from the PATH Claude Code starts "
                              f"with, and would lack: {'; '.join(lacking)} (tools/repo/beadwork/README.md#bw-peek)."}))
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
        print(f"claude_hooks: no sync started ({error})", file=sys.stderr)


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
              "(tools/repo/beadwork/README.md#when-the-leak-scan-refuses-a-sync).", file=sys.stderr)
        return KEEP_WORKING
    said = refusal()
    if said:
        print("The leak scan refused the last sync of the beadwork branch (bw's issues), and the commit it "
              "refused is still on the branch. The sync said:\n" + said.rstrip("\n")
              + "\n(tools/repo/beadwork/README.md#when-the-leak-scan-refuses-a-sync)", file=sys.stderr)
        return KEEP_WORKING
    return 0


def main(argv: list[str]) -> int:
    if argv[1:] == ["session-start"]:
        return session_start()
    if argv[1:] == ["stop"]:
        try:
            hook_input = json.load(sys.stdin)
        except ValueError as error:
            print(f"claude_hooks: the hook's input is not JSON ({error})", file=sys.stderr)
            return BROKEN
        try:
            return stop(hook_input if isinstance(hook_input, dict) else {})
        except (OSError, subprocess.SubprocessError) as error:
            print(f"claude_hooks: {error}", file=sys.stderr)
            return BROKEN
    print(__doc__, file=sys.stderr)
    return BROKEN


if __name__ == "__main__":
    sys.exit(main(sys.argv))

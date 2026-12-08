#!/usr/bin/env python3
"""Claude Code's hooks for bw, the issue tracker (.claude/settings.json,
tools/repo/beadwork/README.md):

    claude_hooks.py session-start   tools/repo/bin, and with it bw as this repository
                                    runs it, first on the PATH of each command the
                                    session runs (CLAUDE_ENV_FILE); and where bw-peek
                                    runs (turned on in the dev container's managed
                                    settings, and FUNCTION_HOOKS: not on your computer),
                                    a message if it would not find this repository's
                                    bw and jq, pinned and installed (bw-peek runs them
                                    from the PATH Claude Code started with), or, on
                                    Windows, that it cannot run them at all; and,
                                    in the main checkout only, what the last install
                                    of bw-peek came to, then a new install started
                                    in the background
    claude_hooks.py install-bw-peek the background's install: bw-peek, for this
                                    project (local scope), where Claude Code lists
                                    it turned on but not installed, once Claude Code
                                    has added its marketplace from the settings
                                    (waited for, up to two minutes); where it is
                                    installed (by it, local scope) at another commit than
                                    the managed settings pin, uninstalled and installed
                                    again; an install of the person's own (user or project
                                    scope) is only told of; the outcome kept for the next
                                    session to tell, once. Never where CI is set.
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
import time  # noqa: E402
from pathlib import Path  # noqa: E402

CHECKOUT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(CHECKOUT))

from tools.repo.main_checkout import git_dirs, main_checkout  # noqa: E402

KEEP_WORKING, BROKEN = 2, 1
# The setting that lets a plugin (bw-peek) run hooks of its own, which the
# managed settings set in their env.
FUNCTION_HOOKS = "CLAUDE_CODE_ENABLE_FUNCTION_HOOKS"
BIN = CHECKOUT / "tools" / "repo" / "bin"
# Where Claude Code on Linux reads its managed (policy) settings, which outrank
# every other: the dev container's image has them from
# .devcontainer/claude-managed-settings.json, and no computer outside it has
# the file, so there bw-peek is not turned on. The plugin, as their
# enabledPlugins names it; no settings file of the person's can turn it off.
MANAGED_SETTINGS = Path("/etc/claude-code/managed-settings.json")
BW_PEEK = "bw-peek@bw-peek"
# Said, where bw-peek is on, on Windows, instead of what missing_tools finds:
# tools/repo/bin's bw and jq are sh scripts with no extension, which Windows
# does not run by name.
WINDOWS = ("bw and jq, which bw-peek cannot run by name on Windows (tools/repo/bin's are sh scripts, with no "
           ".exe): run Claude Code under WSL")
# Claude Code's own program, which Claude Code gives its hooks in this variable
# (the VS Code extension's bundled binary, where `claude` is on no PATH).
PROGRAM = "CLAUDE_CODE_EXECPATH"
# Turning a plugin on in the settings does not install it (Claude Code 2.1.339,
# from the VS Code panel, with project settings); local scope never writes the
# tracked settings.json.
MANUAL = f"claude plugin install {BW_PEEK} --scope local"
MARKETPLACE = BW_PEEK.partition("@")[2]
# Seconds each Claude Code command may take (the install runs in the background),
# how long the install waits for Claude Code to add the marketplace from the
# settings (it does, a moment after the SessionStart hooks have run), and how
# often it looks.
LIST_TIMEOUT, INSTALL_TIMEOUT, MARKETPLACE_WAIT, MARKETPLACE_POLL = 15, 60, 120, 3
# In the git common dir, as the sync's outcome is: one install at a time (a file
# made with O_EXCL, taken for left behind once older than every step together
# may take), and what the last came to, for the next session to say.
INSTALL_LOCK = "bw-peek-install.lock"
INSTALL_OUTCOME = "bw-peek-install.outcome"
INSTALL_TOLD = "bw-peek-install.told"   # what the last outcome said: the same is not told again
LOCK_STALE = LIST_TIMEOUT + MARKETPLACE_WAIT + LIST_TIMEOUT + INSTALL_TIMEOUT + 30
BRANCH = "beadwork"
# Each remote's copy of the branch, as last seen: what none holds may be
# pushed by the next sync (sync.sh's SEEN_ON_A_REMOTE).
SEEN_ON_A_REMOTE = f"refs/remotes/*/{BRANCH}"
# The newest commits the Stop hook scans of those: the scan's setting up, about
# a second, and some 20 ms a commit.
SCAN_AT_MOST = 50
# What the last sync came to, in the git common dir (sync.sh's outcome).
OUTCOME = "beadwork-sync.outcome"


def managed_settings() -> dict:
    """The managed settings; ValueError where there are none, or they are not a JSON object."""
    try:
        settings = json.loads(MANAGED_SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ValueError(f"no managed settings in {MANAGED_SETTINGS} ({error})") from error
    if not isinstance(settings, dict):
        raise ValueError(f"{MANAGED_SETTINGS} is not a JSON object")
    return settings


def bw_peek_enabled() -> bool:
    """Whether the managed settings turn bw-peek on."""
    try:
        plugins = managed_settings().get("enabledPlugins")
    except ValueError:
        return False
    return isinstance(plugins, dict) and plugins.get(BW_PEEK) is True


def run_claude(program: str, *args: str, timeout: int) -> str:
    """What Claude Code's PROGRAM prints on stdout for ARGS, run in this checkout;
    raises OSError or subprocess.SubprocessError (a non-zero exit, a timeout)."""
    return subprocess.run([program, *args], cwd=CHECKOUT, stdin=subprocess.DEVNULL, capture_output=True,
                          text=True, timeout=timeout, check=True).stdout


def entries(program: str, *args: str, timeout: int) -> list[dict]:
    """The JSON list that `claude plugin ARGS --json` prints; ValueError where it is not one."""
    found = json.loads(run_claude(program, "plugin", *args, "--json", timeout=timeout))
    if not isinstance(found, list):
        raise ValueError("Claude Code's output is not a JSON list")
    return [entry for entry in found if isinstance(entry, dict)]


def reason(error: Exception) -> str:
    """Why ERROR, in one line: what the program said on stderr, where it said any."""
    if isinstance(error, subprocess.CalledProcessError):
        lines = (error.stderr or "").strip().splitlines()
        return lines[-1].strip()[:200] if lines else f"exit status {error.returncode}"
    if isinstance(error, subprocess.TimeoutExpired):
        return f"timed out after {error.timeout} s"
    return str(error)


def pinned_commit() -> str:
    """The commit the managed settings pin bw-peek's marketplace at; ValueError where they pin none."""
    try:
        source = managed_settings()["extraKnownMarketplaces"][MARKETPLACE]["source"]
        if source["source"] == "github" and source["ref"]:
            return source["ref"]
    except (KeyError, TypeError):
        pass
    raise ValueError("the managed settings pin no GitHub commit for it")


def installed_plugins(program: str) -> list[dict]:
    """Claude Code's entries for bw-peek installed for the user or for this project's path."""
    return [plugin for plugin in entries(program, "list", timeout=LIST_TIMEOUT)
            if plugin.get("id") == BW_PEEK and (plugin.get("scope") == "user"
                                                or plugin.get("projectPath") == str(CHECKOUT))]


def local_install(found: list[dict]) -> dict | None:
    """The one of FOUND this hook installs: the local-scope one, for this project."""
    return next((plugin for plugin in found if plugin.get("scope") == "local"), None)


def installed_commit(entry: dict) -> str:
    """The commit ENTRY, bw-peek's entry of `plugin list --json`, is installed from, as
    Claude Code's installed_plugins.json (beside the plugin cache) records it;
    ValueError where it does not."""
    try:
        records = json.loads((Path(entry["installPath"]).parents[3] / "installed_plugins.json").read_text(
            encoding="utf-8"))["plugins"][BW_PEEK]
        return next(record["gitCommitSha"] for record in records if record["installPath"] == entry["installPath"])
    except (OSError, ValueError, KeyError, TypeError, IndexError, StopIteration) as error:
        raise ValueError(f"no commit recorded for it ({error!r})") from error


def reinstall(scope: str) -> str:
    """The commands that move bw-peek's SCOPE install to the settings pin by hand.
    --keep-data keeps bw-peek's own data folder (in Claude Code's plugin data, one
    for the plugin whatever the scope), which an uninstall deletes without it."""
    return (f"claude plugin uninstall {BW_PEEK} --scope {scope} --keep-data && "
            f"claude plugin install {BW_PEEK} --scope {scope}")


def wait_for_marketplace(program: str, pin: str) -> bool:
    """Whether Claude Code knows bw-peek's marketplace at PIN within MARKETPLACE_WAIT:
    it adds it from the managed settings, and moves it to a new pin there, itself,
    after the SessionStart hooks (an install before that gets the old commit)."""
    deadline = time.monotonic() + MARKETPLACE_WAIT
    while True:
        if any(known.get("name") == MARKETPLACE and known.get("ref") == pin
               for known in entries(program, "marketplace", "list", timeout=LIST_TIMEOUT)):
            return True
        if time.monotonic() + MARKETPLACE_POLL > deadline:
            return False
        time.sleep(MARKETPLACE_POLL)


def overriding_entries(pin: str) -> list[str]:
    """Where a marketplace entry for bw-peek in the person's own settings (this
    project's settings.local.json, the user settings) sets it to another commit
    than PIN: Claude Code may take it over the pin in the managed settings."""
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    found = []
    for path in (CHECKOUT / ".claude" / "settings.local.json", config / "settings.json"):
        try:
            entry = json.loads(path.read_text(encoding="utf-8"))["extraKnownMarketplaces"][MARKETPLACE]
            ref = entry["source"].get("ref")
        except (OSError, ValueError, KeyError, TypeError, AttributeError):   # none, or not one
            continue
        if ref != pin:
            found.append(f"{path} has an extraKnownMarketplaces entry \"{MARKETPLACE}\" at {ref or 'no commit'}")
    return found


def forget_enabled_entry(existed: bool) -> None:
    """Takes out of the checkout's settings.local.json the enabledPlugins entry for bw-peek that a local-scope
    install writes there: the checkout is the computer's folder too (the container mounts it), so a session
    on the computer would turn bw-peek on; the managed settings turn it on in the container. Everything else in
    the file stays; enabledPlugins goes if it is then empty, and the file if it is then empty and the install
    made it (EXISTED: it was there before). OSError or ValueError where the file cannot be changed."""
    path = CHECKOUT / ".claude" / "settings.local.json"
    try:
        settings = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return
    if not isinstance(settings, dict):
        raise ValueError(f"{path.name} is not a JSON object")
    plugins = settings.get("enabledPlugins")
    if not isinstance(plugins, dict) or BW_PEEK not in plugins:
        return
    del plugins[BW_PEEK]
    if not plugins:
        del settings["enabledPlugins"]
    if settings or existed:
        path.write_text(json.dumps(settings, indent=2) + "\n", encoding="utf-8")
    else:
        path.unlink()


def installed_on() -> str:
    """What an install of bw-peek comes to for the sessions started from now on."""
    if platform.system() == "Windows":
        return "it is installed, but cannot run bw and jq by name on Windows (run Claude Code under WSL)"
    return "it is on in the sessions started from now on"


def install_bw_peek() -> str:
    """Installs bw-peek for this project (local scope) where Claude Code lists it
    as not installed (for the user, or for this project's path), and moves it
    to the settings pin where this hook's own local install is from another
    commit (an update does not move a pin of the same version: it is uninstalled
    and installed again; the install's entry in settings.local.json is taken
    out again), each once Claude Code has its marketplace at the pin; an install
    at user or project scope is not the hook's to change. What to say of it: nothing where it is installed at the pin, that it is installed or
    moved now, that an install of the person's own is at another commit, that the
    marketplace is not at the pin yet (or what overrides it), or what went wrong
    and how to do it by hand. Whatever goes wrong is said, never raised."""
    program = os.environ.get(PROGRAM) or shutil.which("claude")
    if program is None:
        return f"bw-peek may not be installed, and no Claude Code program was found to check or install it: run `{MANUAL}`"
    failed, hand = "bw-peek was not installed", MANUAL
    step = "read the commit the settings pin"
    try:
        pin = pinned_commit()
        step = "tell whether bw-peek is installed"
        found = installed_plugins(program)
        own = local_install(found)
        pending = "not installed yet"
        if found and own is None:
            other = found[0]
            failed, step = "bw-peek was not checked", "tell which scope bw-peek is installed for"
            if not isinstance(other.get("scope"), str):
                raise ValueError("Claude Code lists no scope for it")
            hand = reinstall(other["scope"])
            step = "tell which commit bw-peek is installed from"
            commit = installed_commit(other)
            if commit == pin:
                return ""
            return (f"bw-peek is installed for scope {other['scope']} at {commit[:9]} and this repository pins "
                    f"{pin[:9]}: it is not this hook's to change; to move it, run `{hand}`")
        if own:
            failed, hand = "bw-peek was not updated", reinstall("local")
            step = "tell which commit bw-peek is installed from"
            if installed_commit(own) == pin:
                return ""
            pending = "not moved to the pin yet"
        step = "tell whether Claude Code has bw-peek's marketplace at the pin"
        if not wait_for_marketplace(program, pin):
            overrides = overriding_entries(pin)
            if overrides:
                return (f"bw-peek is {pending}: {'; and '.join(overrides)}, which may override the pin in "
                        "the managed settings: remove that entry")
            return f"bw-peek is {pending}: Claude Code has not set its marketplace to the pinned commit yet; the next session tries again"
        if own:
            step = "uninstall bw-peek from the other commit"
            run_claude(program, "plugin", "uninstall", BW_PEEK, "--scope", "local", "--keep-data", timeout=INSTALL_TIMEOUT)
            failed, hand = "bw-peek is not installed now (the next session installs it again)", MANUAL
        step = "install bw-peek"
        existed = (CHECKOUT / ".claude" / "settings.local.json").exists()
        run_claude(program, "plugin", "install", BW_PEEK, "--scope", "local", timeout=INSTALL_TIMEOUT)
        try:
            forget_enabled_entry(existed)
        except (OSError, ValueError) as error:
            return (f"bw-peek was installed, but its entry in .claude/settings.local.json could not be removed "
                    f"({reason(error)}), so Claude Code on your computer turns it on here: remove \"{BW_PEEK}\" "
                    "from enabledPlugins in that file")
        if own:
            failed, hand = "bw-peek was not moved to the pin", reinstall("local")
            step = "check the commit bw-peek was installed from"
            installed = local_install(installed_plugins(program))
            if installed is None or installed_commit(installed) != pin:
                raise ValueError("it is not installed from the pin")
            return f"bw-peek moved to {pin[:9]}; {installed_on()}"
    except (OSError, subprocess.SubprocessError, ValueError) as error:
        return f"{failed}: could not {step} ({reason(error)}): run `{hand}`"
    return f"bw-peek was installed in the background, for this project only: {installed_on()}"


def common_dir() -> Path | None:
    dirs = git_dirs(CHECKOUT)
    return dirs[1] if dirs else None


def install_in_background() -> int:
    """The background's install, one at a time: its outcome, where there is any
    to tell, kept for the next session. None where CI is set."""
    if os.environ.get("CI"):   # no installs from the network in CI
        return 0
    common = common_dir()
    if common is None:
        return BROKEN
    lock = common / INSTALL_LOCK
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        try:
            if time.time() - lock.stat().st_mtime > LOCK_STALE:   # a run killed before it let go
                lock.unlink()
        except OSError:
            pass
        return 0
    try:
        said = install_bw_peek()
        told = common / INSTALL_TOLD
        try:
            repeated = told.read_text(encoding="utf-8") == said + "\n"
        except OSError:
            repeated = False
        if not said:
            told.unlink(missing_ok=True)
        elif not repeated:
            part = common / (INSTALL_OUTCOME + ".part")   # the outcome first: no record may hide words not yet kept
            part.write_text(said + "\n", encoding="utf-8")
            os.replace(part, common / INSTALL_OUTCOME)
            told.write_text(said + "\n", encoding="utf-8")
    finally:
        os.close(fd)
        lock.unlink(missing_ok=True)
    return 0


def last_install() -> str:
    """What the last background install came to, told once; nothing where it came to nothing to tell."""
    common = common_dir()
    try:
        outcome = common / INSTALL_OUTCOME
        said = outcome.read_text(encoding="utf-8", errors="replace").strip()
        outcome.unlink()
    except (OSError, TypeError):   # none, or no git dir
        return ""
    return said


def start_install() -> None:
    """The install, detached from the hook's process: out of reach of whatever ends its process group (its
    session on POSIX, its console and group on Windows)."""
    detach = ({"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
              if platform.system() == "Windows" else {"start_new_session": True})
    try:
        subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "install-bw-peek"], cwd=CHECKOUT,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **detach)
    except OSError as error:
        print(f"claude_hooks: no install started ({error})", file=sys.stderr)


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
        said = []
        if lacking:
            said.append("bw-peek (the plugin that draws bw's tickets) runs bw, and jq for a ticket's children and "
                        "each board's ticket ids, from the PATH Claude Code starts with, and would lack: "
                        f"{'; '.join(lacking)} (tools/repo/beadwork/README.md#bw-peek).")
        if main_checkout(CHECKOUT) == CHECKOUT:   # a linked worktree is another project path to Claude Code
            if installed := last_install():
                said.append(installed)
            if not os.environ.get("CI"):   # no installs from the network in CI
                start_install()
        if said:
            # Shown to the person, never a reason to stop the session.
            print(json.dumps({"systemMessage": " ".join(said)}))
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
    if argv[1:] == ["install-bw-peek"]:
        return install_in_background()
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

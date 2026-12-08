"""Claude Code's hooks for bw (tools/repo/beadwork/claude_hooks.py, set in
.claude/settings.json): SessionStart puts tools/repo/bin, and only it, on the
session's PATH; Stop starts a sync, then leak-scans the newest of the
beadwork branch's commits no remote is known to hold and reads the last
sync's record, and tells Claude of a finding or a refusal each turn, never
while a Stop hook keeps it working already. Run as Claude Code runs
them, in a throwaway checkout; the scan, which needs the whole tool, run in
this process on that checkout, finding nothing of this computer's own."""

import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.repo.private_files import Guarded
from tools.repo import leak_scan, main_checkout
from tools.repo.beadwork import claude_hooks as hooks
from tools.repo.pinned import beadwork as bw_install
from tools.repo.pinned import jq as jq_install
from tools.repo.pinned import release as pinned_release

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / ".claude" / "settings.json"
# What the dev container's image has as /etc/claude-code/managed-settings.json.
MANAGED = ROOT / ".devcontainer" / "claude-managed-settings.json"
BW_PEEK = hooks.BW_PEEK
PIN = json.loads(MANAGED.read_text(encoding="utf-8"))["extraKnownMarketplaces"]["bw-peek"]["source"]["ref"]
# A GitHub token's shape, which the leak scan finds; split so the tree scan
# passes over this file.
LEAK = "ghp_" + "a" * 36


def hook_command(event: str) -> str:
    [entry] = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"][event]
    [hook] = entry["hooks"]
    return hook["command"]


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class HookTests(Guarded):
    def setUp(self):
        # A checkout of the hooks' script and the leak scan, its bw a
        # stand-in noting each run.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # CI is set where GitHub Actions runs this; the tests that need it set it.
        environ = mock.patch.dict(os.environ)
        environ.start()
        self.addCleanup(environ.stop)
        os.environ.pop("CI", None)
        # Never the real Claude Code config folder: where it is read, it is this one.
        home = Path(tmp.name).resolve() / "home"
        os.environ.update(HOME=str(home), USERPROFILE=str(home), CLAUDE_CONFIG_DIR=str(home / ".claude"))
        self.project = Path(tmp.name).resolve() / "project"
        self.bin = self.project / "tools" / "repo" / "bin"
        self.bin.mkdir(parents=True)
        self.git("init", "-q", str(self.project))
        for module in (leak_scan, main_checkout):
            shutil.copy(Path(module.__file__), self.bin.parent / Path(module.__file__).name)
        self.script = self.bin.parent / "beadwork" / Path(hooks.__file__).name
        self.script.parent.mkdir()
        self.ran = Path(tmp.name) / "ran"
        (self.bin / "bw").write_text(f'#!/bin/sh\necho "$*" >> "{self.ran}"\n', encoding="utf-8")
        (self.bin / "bw").chmod(0o755)
        self.env_file = Path(tmp.name) / "env"
        # Never the real /etc/claude-code: a path in the temp folder, where self.settings writes them.
        self.managed = Path(tmp.name) / "managed-settings.json"
        managed = mock.patch.object(hooks, "MANAGED_SETTINGS", self.managed)
        managed.start()
        self.addCleanup(managed.stop)
        # The copy of the script, which runs in processes of its own, reads them there too.
        real = 'MANAGED_SETTINGS = Path("/etc/claude-code/managed-settings.json")'
        source = Path(hooks.__file__).read_text(encoding="utf-8")
        self.assertEqual(source.count(real), 1)
        self.script.write_text(source.replace(real, f"MANAGED_SETTINGS = Path({str(self.managed)!r})"),
                              encoding="utf-8")

    def git(self, *args, stdin=None):
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env.update(GIT_CONFIG_NOSYSTEM="1", GIT_AUTHOR_NAME="a", GIT_AUTHOR_EMAIL="a@example.com",
                   GIT_COMMITTER_NAME="a", GIT_COMMITTER_EMAIL="a@example.com")
        return subprocess.run(["git", "-C", str(self.project), *args], input=stdin, env=env, capture_output=True,
                              text=True, check=True).stdout.strip()

    def commit(self, text, parent=None, name="issue.json"):
        """A commit on the beadwork branch, as bw makes one: an issue file holding TEXT."""
        blob = self.git("hash-object", "-w", "--stdin", stdin=text + "\n")
        tree = self.git("mktree", stdin=f"100644 blob {blob}\t{name}\n")
        commit = self.git("commit-tree", tree, "-m", "create bw-a1b", *(["-p", parent] if parent else []))
        self.git("update-ref", f"refs/heads/{hooks.BRANCH}", commit)
        return commit

    def run_hook(self, event, stdin=""):
        # Without the flag that lets bw-peek run, whatever this session has set.
        env = {key: value for key, value in os.environ.items()
               if not key.startswith("GIT_") and key != hooks.FUNCTION_HOOKS}
        env.update(CLAUDE_PROJECT_DIR=str(self.project), CLAUDE_ENV_FILE=str(self.env_file))
        return subprocess.run(["sh", "-c", hook_command(event)], input=stdin, capture_output=True, text=True,
                              env=env, cwd=self.project, timeout=60)

    def stop(self, active=False):
        """The Stop hook on the throwaway checkout, in this process: its status and what it said."""
        said = io.StringIO()
        with mock.patch.object(leak_scan, "ROOT", self.project), mock.patch.object(leak_scan, "own_values",
                                                                                     return_value={}), \
                mock.patch.object(hooks, "CHECKOUT", self.project), mock.patch.object(hooks, "BIN", self.bin), \
                contextlib.redirect_stderr(said):
            status = hooks.stop({"hook_event_name": "Stop", "stop_hook_active": active})
        return status, said.getvalue()

    def syncs_started(self):
        return self.ran.read_text(encoding="utf-8").splitlines() if self.ran.exists() else []

    def test_session_start_puts_the_bin_folder_alone_first_on_path(self):
        (self.bin.parent / Path(leak_scan.__file__).name).unlink()   # which it has no need to import
        for _ in range(2):   # a resumed session runs it again
            self.assertEqual(self.run_hook("SessionStart").returncode, 0)
        lines = self.env_file.read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1, lines)
        path = subprocess.run(["sh", "-c", f'. "{self.env_file}"; printf %s "$PATH"'], capture_output=True,
                              text=True, env={"PATH": "/usr/bin:/bin"}).stdout
        self.assertEqual(path, f"{self.bin}:/usr/bin:/bin")

    def settings(self, enabled=None):
        """The managed settings: the real ones (the dev container's), or only
        ENABLED, the dict their enabledPlugins hold, in their place."""
        self.managed.write_text(MANAGED.read_text(encoding="utf-8") if enabled is None
                                else json.dumps({"enabledPlugins": enabled}), encoding="utf-8")

    def fake_claude(self, listed="[]", marketplaces=None, list_status=0, install_status=0, uninstall_status=0, hang="",
                    hang_for=30, empty_lists=0):
        """A stand-in for Claude Code's program, noting its arguments (and the folder
        it ran in) in self.claude_ran, which self.claude_calls reads: `plugin list --json`
        prints LISTED, `plugin marketplace list --json` MARKETPLACES (bw-peek's, by
        default, at the pin), after EMPTY_LISTS of them that print none (Claude Code not having added it
        yet); `plugin list` exits LIST_STATUS, `plugin install` INSTALL_STATUS, `plugin uninstall`
        UNINSTALL_STATUS, each saying why on stderr; HANG names a subcommand that sleeps HANG_FOR
        seconds. Returns its path."""
        self.fakes = getattr(self, "fakes", 0) + 1   # each its own file and record
        program = self.ran.parent / f"claude{self.fakes}"
        self.claude_ran = self.ran.parent / f"claude{self.fakes}-ran"
        if marketplaces is None:
            marketplaces = json.dumps([{"name": "bw-peek", "ref": PIN}])
        program.write_text(f"""#!/bin/sh
echo "$* in $PWD" >> "{self.claude_ran}"
[ "$2" = "{hang}" ] && sleep {hang_for}
case "$2 $3" in
  "list --json") cat <<'JSON'
{listed}
JSON
        [ {list_status} = 0 ] || echo "list said no" >&2
        exit {list_status};;
  "marketplace list") if [ "$(grep -c 'marketplace list' "{self.claude_ran}")" -le {empty_lists} ]; then echo '[]'; else cat <<'JSON'
{marketplaces}
JSON
        fi;;
  "uninstall "*) echo "uninstall said no" >&2; exit {uninstall_status};;
  "install "*) [ ! -f "{self.ran.parent}/written.json" ] || {{ mkdir -p .claude
        cp "{self.ran.parent}/written.json" .claude/settings.local.json; }}
        [ ! -f "{self.ran.parent}/after.json" ] || cp "{self.ran.parent}/after.json" \
            "{self.ran.parent}/config/plugins/installed_plugins.json"
        echo "Installing" ; echo "install said no" >&2; exit {install_status};;
esac
""", encoding="utf-8")
        program.chmod(0o755)
        return str(program)

    def claude_calls(self):
        return self.claude_ran.read_text(encoding="utf-8").splitlines() if self.claude_ran.exists() else []

    def installed(self, scope="local", path=None, commit=PIN):
        """`plugin list --json` output holding bw-peek, as Claude Code lists it, and the
        installed_plugins.json beside its cache recording it as installed from COMMIT."""
        plugins = self.ran.parent / "config" / "plugins"
        where = str(plugins / "cache" / "bw-peek" / "bw-peek" / "0.1.5")
        plugins.mkdir(parents=True, exist_ok=True)
        for name, sha in (("installed_plugins.json", commit), ("after.json", PIN)):   # after.json: what a new install leaves
            record = plugins / name if name != "after.json" else self.ran.parent / name
            record.write_text(json.dumps({"version": 2, "plugins": {
                BW_PEEK: [{"scope": scope, "installPath": where, "gitCommitSha": sha}]}}), encoding="utf-8")
        return json.dumps([{"id": "other@x", "scope": "user"}, {"id": BW_PEEK, "scope": scope, "installPath": where,
                                                                "projectPath": str(self.project if path is None else path)}])

    def session_start(self, flag="1", which=None, pinned=True, system="Linux", claude="installed", on_path=None,
                      checkout=None, managed=True):
        """The SessionStart hook in this process, as Claude Code runs it on SYSTEM
        where bw and jq are found at WHICH (a name's path, or none) and
        installed as pinned or not: its status and what it said on stdout. CLAUDE
        is Claude Code's program (CLAUDE_CODE_EXECPATH): its path, "installed" (a
        fake that lists bw-peek as installed, the default) or None (unset), with
        ON_PATH, a path, where `claude` is found on the PATH; CHECKOUT, the
        project's folder (self.project); MANAGED, whether the managed settings are there (on
        your computer they are not). The background
        install is not started: self.installs counts the starts. The project's
        managed settings are the real ones unless self.settings was called."""
        if managed and not self.managed.exists():
            self.settings()
        found = {"bw": str(hooks.BIN / "bw"), "jq": str(hooks.BIN / "jq")} if which is None else which
        env = {key: value for key, value in os.environ.items() if key != hooks.FUNCTION_HOOKS}
        if flag is not None:
            env[hooks.FUNCTION_HOOKS] = flag
        env["CLAUDE_ENV_FILE"] = str(self.env_file)
        env.pop(hooks.PROGRAM, None)
        if claude == "installed":
            claude = self.fake_claude(self.installed())
        if claude is not None:
            env[hooks.PROGRAM] = claude
        found = {**found, "claude": on_path}
        said = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(hooks.shutil, "which", found.get), \
                mock.patch.object(hooks, "CHECKOUT", checkout or self.project), mock.patch.object(hooks.platform, "system",
                                                                                     return_value=system), \
                mock.patch.object(bw_install, "installed", return_value=pinned), \
                mock.patch.object(hooks, "start_install", side_effect=self.count_install), \
                mock.patch.object(jq_install, "installed", return_value=pinned), contextlib.redirect_stdout(said):
            status = hooks.session_start()
        return status, said.getvalue()

    def count_install(self):
        self.installs = getattr(self, "installs", 0) + 1

    def background(self, **fake):
        """The background install in this process, on a fake Claude Code (see fake_claude):
        what it left for the next session to tell, none as ""."""
        if not self.managed.exists():
            self.settings()
        program = self.fake_claude(**fake)
        with mock.patch.dict(os.environ, {hooks.PROGRAM: program}), mock.patch.object(hooks, "CHECKOUT", self.project):
            self.assertEqual(hooks.install_in_background(), 0)
        outcome = self.project / ".git" / hooks.INSTALL_OUTCOME
        self.assertFalse((self.project / ".git" / hooks.INSTALL_LOCK).exists(), "the lock is let go of")
        return outcome.read_text(encoding="utf-8").strip() if outcome.exists() else ""

    def test_where_bw_peek_cannot_run_nothing_is_said_of_bw_or_jq_missing(self):
        for flag in (None, "", "0"):
            self.assertEqual(self.session_start(flag, which={}), (0, ""), flag)

    def test_where_bw_peek_is_not_turned_on_nothing_is_said_whatever_the_flag(self):
        for plugins, case in (({}, "not named"), ({BW_PEEK: False}, "off")):
            self.settings(plugins)
            with self.subTest(case=case):
                self.assertEqual(self.session_start(which={}), (0, ""))

    def test_on_your_computer_there_are_no_managed_settings_and_the_hook_does_nothing_about_bw_peek(self):
        # No file: bw and jq missing are not said, nothing is started, even with the flag set.
        self.assertEqual(self.session_start(which={}, managed=False), (0, ""))
        self.assertFalse(self.managed.exists())
        self.assertEqual(getattr(self, "installs", 0), 0)
        self.assertFalse(hooks.bw_peek_enabled())
        with self.assertRaises(ValueError):
            hooks.pinned_commit()

    def test_where_the_managed_settings_turn_it_on_the_message_comes(self):
        self.settings()
        self.assertIn("bw is not on the PATH", self.session_start(which={})[1])
        self.settings({BW_PEEK: True})
        self.assertIn("bw is not on the PATH", self.session_start(which={})[1])

    def test_settings_that_are_not_json_or_not_objects_turn_it_off(self):
        for text in ("{", "[]", '{"enabledPlugins": []}', '{"enabledPlugins": {"bw-peek@bw-peek": "true"}}'):
            self.managed.write_text(text, encoding="utf-8")
            with self.subTest(text=text):
                self.assertEqual(self.session_start(which={}), (0, ""))
                self.assertFalse(hooks.bw_peek_enabled())

    def test_no_settings_file_of_the_projects_or_the_persons_turns_it_off_inside_the_container(self):
        # Managed settings outrank them, so the hook reads only the managed ones.
        self.settings()
        (self.project / ".claude").mkdir()
        (self.project / ".claude" / "settings.local.json").write_text(
            json.dumps({"enabledPlugins": {BW_PEEK: False}}), encoding="utf-8")
        self.assertIn("bw is not on the PATH", self.session_start(which={})[1])

    def test_on_windows_it_says_bw_peek_cannot_run_them_not_that_the_path_is_wrong(self):
        # Found or not: Windows does not run an extensionless script by name.
        for which in (None, {}):
            status, said = self.session_start(which=which, system="Windows")
            message = json.loads(said)["systemMessage"]
            self.assertEqual(status, 0)
            self.assertIn("bw-peek cannot run by name on Windows", message)
            self.assertIn("run Claude Code under WSL", message)
            self.assertNotIn("PATH Claude Code starts with:", message)
            self.assertNotIn("setup-dev", message)

    def test_where_bw_peek_would_find_neither_bw_nor_jq_the_person_is_told_how_to_get_them(self):
        status, said = self.session_start(which={})
        self.assertEqual(status, 0)   # never a reason to stop the session
        message = json.loads(said)["systemMessage"]
        for expected in ("bw is not on the PATH: put tools/repo/bin on the PATH Claude Code starts with",
                         "jq is not on the PATH: put tools/repo/bin on the PATH Claude Code starts with",
                         "runs bw, and jq for a ticket's children and each board's ticket ids"):
            self.assertIn(expected, message)
        self.assertNotIn("setup-dev", message)   # installing them does not put them on the PATH
        self.assertEqual(json.loads(said).keys(), {"systemMessage"})

    def test_only_what_is_missing_is_named(self):
        message = json.loads(self.session_start(which={"bw": str(hooks.BIN / "bw")})[1])["systemMessage"]
        self.assertIn("jq is not on the PATH", message)
        self.assertNotIn("bw is not on the PATH", message)

    def test_one_found_on_the_path_but_not_installed_as_pinned_is_told_to_install_it_not_to_move_the_path(self):
        message = json.loads(self.session_start(pinned=False)[1])["systemMessage"]
        self.assertIn("the pinned bw is not installed: run tools/repo/setup-dev", message)
        self.assertIn("the pinned jq is not installed: run tools/repo/setup-dev", message)
        self.assertNotIn("PATH Claude Code starts with:", message)
        self.assertNotIn("put tools/repo/bin", message)

    def test_one_found_on_the_path_that_is_not_this_repositorys_is_told_where_it_is(self):
        # A system bw or jq first on the PATH is what bw-peek would run, pinned ones installed or not.
        message = json.loads(self.session_start(which={"bw": "/usr/bin/bw", "jq": str(hooks.BIN / "jq")})[1])[
            "systemMessage"]
        self.assertIn("bw on the PATH is /usr/bin/bw, not this repository's tools/repo/bin/bw: "
                      "tools/repo/bin must come first on the PATH Claude Code starts with", message)
        self.assertNotIn("setup-dev", message)   # installing it does not change which is first
        self.assertNotIn("jq on the PATH", message)

    def test_a_wrapper_of_another_checkout_of_this_repository_is_this_repositorys_own(self):
        # In a linked worktree, as sessions work here, the main checkout's bin on the PATH is fine.
        self.git("commit", "-q", "--allow-empty", "-m", "first")
        worktree = self.project.parent / "worktree"
        self.git("worktree", "add", "-q", "--detach", str(worktree))
        other = self.project.parent / "other"
        subprocess.run(["git", "init", "-q", str(other)], check=True, capture_output=True)
        bins = {}
        for name, root in (("main", self.project), ("worktree", worktree), ("other", other)):
            bins[name] = root / "tools" / "repo" / "bin"
            bins[name].mkdir(parents=True, exist_ok=True)
            for program in ("bw", "jq"):
                (bins[name] / program).write_text("#!/bin/sh\n", encoding="utf-8")
                (bins[name] / program).chmod(0o755)
        for first, lacking in (("main", 0), ("worktree", 0), ("other", 2)):
            with self.subTest(first=first), mock.patch.object(hooks, "CHECKOUT", worktree), \
                    mock.patch.object(hooks, "BIN", bins["worktree"]), \
                    mock.patch.object(bw_install, "installed", return_value=True), \
                    mock.patch.object(jq_install, "installed", return_value=True), \
                    mock.patch.dict(os.environ, {"PATH": os.pathsep.join((str(bins[first]), os.environ["PATH"]))}):
                self.assertEqual(len(hooks.missing_tools()), lacking)

    def test_it_looks_the_program_up_on_the_path_it_runs_with(self):
        # The real lookup: this repository's bin first on the PATH is found as its own, a system folder's is not.
        with tempfile.TemporaryDirectory() as system:
            for name in ("bw", "jq"):
                (Path(system) / name).write_text("#!/bin/sh\n", encoding="utf-8")
                (Path(system) / name).chmod(0o755)
            with mock.patch.object(bw_install, "installed", return_value=True), \
                    mock.patch.object(jq_install, "installed", return_value=True), \
                    mock.patch.object(hooks, "BIN", Path(system) / "mine"):
                (Path(system) / "mine").mkdir()
                for name in ("bw", "jq"):
                    shutil.copy(Path(system) / name, Path(system) / "mine" / name)
                with mock.patch.dict(os.environ, {"PATH": os.pathsep.join((str(Path(system) / "mine"), system))}):
                    self.assertEqual(hooks.missing_tools(), [])
                with mock.patch.dict(os.environ, {"PATH": os.pathsep.join((system, str(Path(system) / "mine")))}):
                    self.assertEqual(len(hooks.missing_tools()), 2)

    def test_with_both_found_and_pinned_nothing_is_said_and_the_path_is_still_set(self):
        self.assertEqual(self.session_start(), (0, ""))
        self.assertIn(str(hooks.BIN), self.env_file.read_text(encoding="utf-8"))

    def test_a_program_with_no_release_for_this_computer_counts_as_not_installed(self):
        with mock.patch.dict(os.environ, {hooks.FUNCTION_HOOKS: "1"}), \
                mock.patch.object(hooks.shutil, "which", return_value=str(hooks.BIN / "jq")), \
                mock.patch.object(bw_install, "installed", return_value=True), \
                mock.patch.object(jq_install, "installed", side_effect=pinned_release.InstallError("none")):
            self.assertEqual(hooks.missing_tools(), ["the pinned jq is not installed: run tools/repo/setup-dev"])

    def message(self, **kwargs):
        status, said = self.session_start(**kwargs)
        self.assertEqual(status, 0)
        return json.loads(said)["systemMessage"] if said else ""

    def test_session_start_starts_the_install_in_the_background_and_says_nothing_of_it_yet(self):
        self.assertEqual(self.session_start(), (0, ""))
        self.assertEqual(self.installs, 1)

    def test_the_install_is_started_for_real_and_the_hook_does_not_wait_for_it(self):
        self.settings()
        # The script as Claude Code runs it, in the throwaway checkout, its list taking a while.
        program = self.fake_claude("[]", hang="list", hang_for=3)
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        env[hooks.PROGRAM] = program
        code = f"import sys; sys.path.insert(0, {str(self.script.parent)!r}); import claude_hooks; claude_hooks.start_install()"
        started = time.monotonic()
        done = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env, cwd=self.project,
                              timeout=20)
        self.assertLess(time.monotonic() - started, 2)
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        outcome = self.project / ".git" / hooks.INSTALL_OUTCOME
        for _ in range(100):
            if outcome.exists():
                break
            time.sleep(0.2)
        self.assertIn("installed in the background", outcome.read_text(encoding="utf-8"))
        self.assertFalse((self.project / ".git" / hooks.INSTALL_LOCK).exists())

    def test_the_install_is_started_in_a_session_of_its_own_with_no_streams(self):
        with mock.patch.object(hooks, "CHECKOUT", self.project), mock.patch.object(hooks.subprocess, "Popen") as popen:
            hooks.start_install()
        [(args, kwargs)] = popen.call_args_list
        self.assertEqual(args[0][1:], [str(Path(hooks.__file__).resolve()), "install-bw-peek"])
        self.assertTrue(kwargs["start_new_session"])
        self.assertNotIn("creationflags", kwargs)
        self.assertEqual([kwargs[name] for name in ("stdin", "stdout", "stderr")], [subprocess.DEVNULL] * 3)

    def test_on_windows_it_is_detached_by_creation_flags_as_start_new_session_is_posix_only(self):
        with mock.patch.object(hooks, "CHECKOUT", self.project), mock.patch.object(hooks.subprocess, "Popen") as popen, \
                mock.patch.object(hooks.platform, "system", return_value="Windows"), \
                mock.patch.object(hooks.subprocess, "DETACHED_PROCESS", 8, create=True), \
                mock.patch.object(hooks.subprocess, "CREATE_NEW_PROCESS_GROUP", 512, create=True):
            hooks.start_install()
        [(args, kwargs)] = popen.call_args_list
        self.assertEqual(kwargs["creationflags"], 8 | 512)
        self.assertNotIn("start_new_session", kwargs)
        self.assertEqual([kwargs[name] for name in ("stdin", "stdout", "stderr")], [subprocess.DEVNULL] * 3)

    def test_where_bw_peek_is_turned_on_and_not_installed_it_is_installed_for_this_project_only(self):
        said = self.background(listed="[]")
        self.assertEqual(self.claude_calls(), [f"plugin list --json in {self.project}",
                                               f"plugin marketplace list --json in {self.project}",
                                               f"plugin install {BW_PEEK} --scope local in {self.project}"])
        self.assertIn("installed in the background, for this project only", said)
        self.assertIn("on in the sessions started from now on", said)

    def install_writes(self, text):
        """What a fake local-scope install leaves in the project's settings.local.json (as Claude Code does)."""
        (self.ran.parent / "written.json").write_text(text, encoding="utf-8")

    def local_settings(self):
        return self.project / ".claude" / "settings.local.json"

    def test_the_install_s_entry_in_settings_local_json_is_removed_and_the_rest_kept(self):
        # Claude Code writes it there, the checkout is the computer's folder too, and a session on the computer
        # would turn bw-peek on; the managed settings turn it on in the container.
        self.local_settings().parent.mkdir()
        self.install_writes(json.dumps({"permissions": {"allow": ["Bash(ls)"]},
                                        "enabledPlugins": {"other@x": True, BW_PEEK: True}}))
        self.assertIn("installed in the background", self.background(listed="[]"))
        self.assertEqual(json.loads(self.local_settings().read_text(encoding="utf-8")),
                         {"permissions": {"allow": ["Bash(ls)"]}, "enabledPlugins": {"other@x": True}})

    def test_a_settings_local_json_that_was_there_stays_when_the_removal_empties_it(self):
        self.local_settings().parent.mkdir()
        self.local_settings().write_text("{}", encoding="utf-8")
        self.install_writes(json.dumps({"enabledPlugins": {BW_PEEK: True}}))
        self.background(listed="[]")
        self.assertEqual(json.loads(self.local_settings().read_text(encoding="utf-8")), {})

    def test_a_settings_local_json_the_install_made_is_removed_when_the_removal_empties_it(self):
        self.install_writes(json.dumps({"enabledPlugins": {BW_PEEK: True}}))
        self.background(listed="[]")
        self.assertFalse(self.local_settings().exists())

    def test_the_entry_is_removed_after_the_install_of_a_move_too(self):
        self.install_writes(json.dumps({"enabledPlugins": {BW_PEEK: True}}))
        self.background(listed=self.installed("local", commit="0" * 40))
        self.assertFalse(self.local_settings().exists())

    def test_an_entry_that_cannot_be_removed_is_told_and_not_ignored(self):
        self.local_settings().parent.mkdir()
        self.install_writes('{"enabledPlugins": {"bw-peek@bw-peek": true}')   # not JSON: cannot be edited
        said = self.background(listed="[]")
        self.assertIn("bw-peek was installed, but its entry in .claude/settings.local.json could not be removed", said)
        self.assertIn(f'remove "{BW_PEEK}" from enabledPlugins', said)
        self.assertNotIn("on in the sessions started from now on", said)

    def test_what_the_background_found_is_told_once_by_the_next_session_and_then_cleared(self):
        self.background(listed="[]")
        status, said = self.session_start()
        self.assertEqual(status, 0)
        self.assertIn("installed in the background", json.loads(said)["systemMessage"])
        self.assertEqual(self.session_start(), (0, ""))
        self.assertEqual(self.installs, 2)

    def test_installed_for_you_or_for_this_project_it_is_left_alone_and_nothing_is_kept(self):
        for listed in (self.installed("user", "/elsewhere"), self.installed("local"), self.installed("project")):
            self.assertEqual(self.background(listed=listed), "", listed)
            self.assertEqual(self.claude_calls(), [f"plugin list --json in {self.project}"], listed)

    def test_the_hooks_own_install_at_another_commit_is_uninstalled_and_installed_again_and_said(self):
        # `plugin update` does not move a pin of the same version, so it is not used.
        said = self.background(listed=self.installed("local", commit="0" * 40))
        self.assertEqual(self.claude_calls(), [f"plugin list --json in {self.project}",
                                               f"plugin marketplace list --json in {self.project}",
                                               f"plugin uninstall {BW_PEEK} --scope local --keep-data in {self.project}",
                                               f"plugin install {BW_PEEK} --scope local in {self.project}",
                                               f"plugin list --json in {self.project}"])
        self.assertEqual(said, f"bw-peek moved to {PIN[:9]}; it is on in the sessions started from now on")

    def test_an_install_of_the_persons_own_at_another_commit_is_left_alone_and_told_once_with_the_commands(self):
        for scope in ("user", "project"):
            listed = self.installed(scope, commit="0" * 40)
            said = self.background(listed=listed)
            self.assertEqual(self.claude_calls(), [f"plugin list --json in {self.project}"], scope)
            self.assertEqual(said, f"bw-peek is installed for scope {scope} at {'0' * 9} and this repository pins "
                                   f"{PIN[:9]}: it is not this hook's to change; to move it, run `claude plugin uninstall "
                                   f"{BW_PEEK} --scope {scope} --keep-data && claude plugin install {BW_PEEK} --scope {scope}`")
            outcome = self.project / ".git" / hooks.INSTALL_OUTCOME
            outcome.unlink()
            self.assertEqual(self.background(listed=listed), "", "the same is not told again")
            self.assertEqual(self.background(listed=self.installed(scope)), "", "moved: nothing to tell")
            self.assertEqual(self.background(listed=self.installed(scope, commit="0" * 40)), said, "told again once it is back")
            outcome.unlink()

    def test_with_its_own_local_install_and_the_persons_user_install_it_moves_only_its_own(self):
        local, user = json.loads(self.installed("local", commit="0" * 40)), json.loads(self.installed("user", commit="0" * 40))
        self.background(listed=json.dumps([user[1], local[1]]))
        calls = " ".join(self.claude_calls())
        self.assertIn(f"plugin uninstall {BW_PEEK} --scope local", calls)
        self.assertNotIn("--scope user", calls)

    def test_an_install_that_leaves_it_at_another_commit_is_told_not_said_to_have_moved(self):
        listed = self.installed(commit="0" * 40)
        (self.ran.parent / "after.json").unlink()   # the install changes nothing
        said = self.background(listed=listed)
        self.assertIn("bw-peek was not moved to the pin: could not check the commit bw-peek was installed from "
                      "(it is not installed from the pin)", said)
        self.assertNotIn(f"moved to {PIN[:9]}", said)
        self.assertIn("claude plugin uninstall", said)

    def test_a_marketplace_not_yet_at_the_pin_is_waited_for_before_the_update_or_the_install(self):
        old = json.dumps([{"name": "bw-peek", "ref": "0" * 40}])
        with mock.patch.object(hooks, "MARKETPLACE_POLL", 0.2), mock.patch.object(hooks, "MARKETPLACE_WAIT", 1):
            said = self.background(listed=self.installed(commit="0" * 40), marketplaces=old)
            self.assertEqual(said, "bw-peek is not moved to the pin yet: Claude Code has not set its marketplace to "
                                   "the pinned commit yet; the next session tries again")
            self.assertFalse([call for call in self.claude_calls() if call.startswith("plugin uninstall")])
            said = self.background(listed="[]", marketplaces=old)
        self.assertIn("bw-peek is not installed yet", said)
        self.assertFalse([call for call in self.claude_calls() if call.startswith("plugin install")])

    def test_a_failed_move_or_an_install_with_no_commit_recorded_is_told_with_the_command(self):
        reinstall = f"claude plugin uninstall {BW_PEEK} --scope local --keep-data && claude plugin install {BW_PEEK} --scope local"
        said = self.background(listed=self.installed(commit="0" * 40), uninstall_status=1)
        self.assertIn("bw-peek was not updated: could not uninstall bw-peek from the other commit (uninstall said no)", said)
        self.assertIn(f"run `{reinstall}`", said)
        self.assertNotIn("plugin install", " ".join(self.claude_calls()))
        said = self.background(listed=self.installed(commit="0" * 40), install_status=1)   # uninstalled by then
        self.assertIn("bw-peek is not installed now (the next session installs it again): could not install bw-peek "
                      "(install said no)", said)
        self.assertNotIn("not updated", said)
        self.assertIn(f"run `{hooks.MANUAL}`", said)
        self.assertNotIn(reinstall, said)
        listed = self.installed()
        (self.ran.parent / "config" / "plugins" / "installed_plugins.json").write_text("{}", encoding="utf-8")
        said = self.background(listed=listed)
        self.assertIn("could not tell which commit bw-peek is installed from (no commit recorded for it", said)
        self.assertIn(f"run `{reinstall}`", said)
        self.assertNotIn("uninstall", " ".join(self.claude_calls()[-1:]))

    def test_a_listed_entry_with_no_scope_is_told_not_raised(self):
        listed = json.dumps([{"id": BW_PEEK, "scope": "user", "installPath": "/x"}])
        entry = json.loads(listed)[0]
        for name, drop in (("no scope", "scope"),):
            broken = {key: value for key, value in entry.items() if key != drop}
            broken["projectPath"] = str(self.project)
            said = self.background(listed=json.dumps([broken]))
            self.assertIn("bw-peek was not checked: could not tell which scope bw-peek is installed for "
                          "(Claude Code lists no scope for it)", said, name)
            self.assertIn(f"run `{hooks.MANUAL}`", said, name)

    def test_the_outcome_is_kept_before_the_record_that_it_was_told(self):
        self.settings()
        program = self.fake_claude("[]")
        common = self.project / ".git"
        with mock.patch.dict(os.environ, {hooks.PROGRAM: program}), mock.patch.object(hooks, "CHECKOUT", self.project):
            with mock.patch.object(hooks.os, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
                hooks.install_in_background()
            self.assertFalse((common / hooks.INSTALL_TOLD).exists(), "not told, so not recorded as told")
            self.assertFalse((common / hooks.INSTALL_LOCK).exists())
            (common / (hooks.INSTALL_OUTCOME + ".part")).unlink()
            self.assertEqual(hooks.install_in_background(), 0)
        self.assertIn("installed in the background", (common / hooks.INSTALL_OUTCOME).read_text(encoding="utf-8"))

    def test_on_windows_an_install_does_not_say_it_is_on(self):
        with mock.patch.object(hooks.platform, "system", return_value="Windows"):
            said = self.background(listed="[]")
            self.assertIn("installed in the background", said)
            self.assertNotIn("is on", said)
            self.assertIn("cannot run bw and jq by name on Windows", said)
            (self.project / ".git" / hooks.INSTALL_OUTCOME).unlink()
            said = self.background(listed=self.installed(commit="0" * 40))
        self.assertIn(f"bw-peek moved to {PIN[:9]}; it is installed, but cannot run bw and jq by name", said)
        self.assertNotIn("is on", said)

    def test_the_background_install_itself_does_nothing_where_ci_is_set(self):
        self.settings()
        program = self.fake_claude("[]")
        with mock.patch.dict(os.environ, {hooks.PROGRAM: program, "CI": "true"}), \
                mock.patch.object(hooks, "CHECKOUT", self.project):
            self.assertEqual(hooks.install_in_background(), 0)
        self.assertEqual(self.claude_calls(), [])

    def test_a_marketplace_entry_of_the_persons_own_that_overrides_the_pin_is_named_not_blamed_on_claude_code(self):
        old = json.dumps([{"name": "bw-peek", "ref": "0" * 40}])
        config = self.ran.parent / "claude-config"
        config.mkdir()
        local = self.project / ".claude" / "settings.local.json"
        local.parent.mkdir(exist_ok=True)
        entry = lambda ref: {"extraKnownMarketplaces": {"bw-peek": {"source": {"source": "github", "ref": ref}}}}
        self.settings()
        with mock.patch.object(hooks, "MARKETPLACE_POLL", 0.1), mock.patch.object(hooks, "MARKETPLACE_WAIT", 0.3), \
                mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": str(config)}):
            for where, other in ((local, config / "settings.json"), (config / "settings.json", local)):
                where.write_text(json.dumps(entry("1" * 40)), encoding="utf-8")
                said = self.background(listed=self.installed(commit="0" * 40), marketplaces=old)
                self.assertIn("bw-peek is not moved to the pin yet: ", said)
                self.assertIn(f'{where} has an extraKnownMarketplaces entry "bw-peek" at {"1" * 40}, which may '
                              f'override '
                              "the pin in the managed settings: remove that entry", said)
                self.assertNotIn(str(other), said)
                self.assertNotIn("Claude Code has not set", said)
                (self.project / ".git" / hooks.INSTALL_OUTCOME).unlink()
                where.unlink()
            local.write_text(json.dumps(entry(PIN)), encoding="utf-8")   # at the pin: no override
            said = self.background(listed="[]", marketplaces=old)
        self.assertIn("Claude Code has not set its marketplace", said)

    def test_installed_for_another_project_only_is_installed_for_this_one(self):
        self.assertIn("installed in the background", self.background(listed=self.installed("local", "/elsewhere")))
        self.assertEqual(len(self.claude_calls()), 3)

    def test_the_program_is_the_one_running_and_claude_on_the_path_is_the_fallback(self):
        self.settings()
        program = self.fake_claude("[]")
        with mock.patch.dict(os.environ, {hooks.PROGRAM: program}), mock.patch.object(hooks, "CHECKOUT", self.project), \
                mock.patch.object(hooks.shutil, "which", return_value="/nowhere/claude"):
            self.assertEqual(hooks.install_bw_peek()[:12], "bw-peek was ")
        self.assertEqual(len(self.claude_calls()), 3)
        self.settings()
        program = self.fake_claude(self.installed())
        env = {key: value for key, value in os.environ.items() if key != hooks.PROGRAM}
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(hooks, "CHECKOUT", self.project), \
                mock.patch.object(hooks.shutil, "which", return_value=program):
            self.assertEqual(hooks.install_bw_peek(), "")
        self.assertEqual(self.claude_calls(), [f"plugin list --json in {self.project}"])

    def test_in_ci_nothing_is_installed_but_what_is_lacking_is_still_said(self):
        with mock.patch.dict(os.environ, {"CI": "true"}):
            self.assertIn("bw is not on the PATH", self.message(which={}))
        self.assertEqual(getattr(self, "installs", 0), 0)
        self.assertEqual(self.session_start(), (0, ""))   # CI is not set again
        self.assertEqual(self.installs, 1)

    def test_it_installs_nothing_where_bw_peek_is_not_turned_on_or_the_flag_is_not_set(self):
        self.settings({BW_PEEK: False})
        self.assertEqual(self.session_start(), (0, ""))
        self.settings({})
        self.assertEqual(self.session_start(), (0, ""))
        self.settings()
        self.assertEqual(self.session_start(flag=None), (0, ""))
        self.assertEqual(getattr(self, "installs", 0), 0)

    def test_in_a_linked_worktree_nothing_is_started_and_nothing_is_said(self):
        self.git("commit", "--allow-empty", "-q", "-m", "x")
        worktree = self.project.parent / "linked"
        self.git("worktree", "add", "-q", str(worktree))
        self.settings()
        (self.project / ".git" / hooks.INSTALL_OUTCOME).write_text("left for the main checkout\n", encoding="utf-8")
        self.assertEqual(self.session_start(checkout=worktree.resolve()), (0, ""))
        self.assertEqual(getattr(self, "installs", 0), 0)
        self.assertTrue((self.project / ".git" / hooks.INSTALL_OUTCOME).exists())

    def test_with_no_program_to_run_the_person_is_told_the_command(self):
        with mock.patch.dict(os.environ, {}, clear=True), mock.patch.object(hooks, "CHECKOUT", self.project), \
                mock.patch.object(hooks.shutil, "which", return_value=None):
            message = hooks.install_bw_peek()
        self.assertIn("no Claude Code program was found", message)
        self.assertIn(f"run `claude plugin install {BW_PEEK} --scope local`", message)

    def test_a_failure_is_told_with_its_reason_which_step_and_the_command_and_stops_nothing(self):
        gone = str(self.ran.parent / "missing")
        for name, fake, step, why in (
                ("install", {"install_status": 1}, "install bw-peek", "install said no"),
                ("list", {"list_status": 1}, "tell whether bw-peek is installed", "list said no"),
                ("not JSON", {"listed": "oops"}, "tell whether bw-peek is installed", "Expecting value"),
                ("a list is not there", {"listed": "7"}, "tell whether bw-peek is installed", "not a JSON list"),
                ("an object", {"listed": '{"plugins": []}'}, "tell whether bw-peek is installed", "not a JSON list"),
                ("no program", {"program": gone}, "tell whether bw-peek is installed", "No such file")):
            said = self.background(**fake) if "program" not in fake else self.background_program(gone)
            self.assertIn(f"bw-peek was not installed: could not {step} (", said, name)
            self.assertIn(why, said, name)
            self.assertIn(f"run `claude plugin install {BW_PEEK} --scope local`", said, name)
            self.assertEqual(len(said.splitlines()), 1, name)

    def background_program(self, program):
        with mock.patch.dict(os.environ, {hooks.PROGRAM: program}), mock.patch.object(hooks, "CHECKOUT", self.project):
            hooks.install_in_background()
        return (self.project / ".git" / hooks.INSTALL_OUTCOME).read_text(encoding="utf-8").strip()

    def test_a_list_or_install_that_hangs_is_cut_short(self):
        for hang in ("list", "install"):
            with mock.patch.object(hooks, "LIST_TIMEOUT", 1), mock.patch.object(hooks, "INSTALL_TIMEOUT", 1):
                self.assertIn("timed out after 1 s", self.background(listed="[]", hang=hang), hang)

    def test_a_marketplace_claude_code_has_not_added_yet_is_waited_for_and_never_added_by_the_hook(self):
        with mock.patch.object(hooks, "MARKETPLACE_POLL", 0):
            self.assertIn("installed in the background", self.background(listed="[]", empty_lists=2))
        self.assertEqual(self.claude_calls(), [
            f"plugin list --json in {self.project}", *[f"plugin marketplace list --json in {self.project}"] * 3,
            f"plugin install {BW_PEEK} --scope local in {self.project}"])

    def test_a_marketplace_that_never_comes_is_told_without_an_install_and_without_blame(self):
        with mock.patch.object(hooks, "MARKETPLACE_POLL", 0.2), mock.patch.object(hooks, "MARKETPLACE_WAIT", 1):
            said = self.background(listed="[]", empty_lists=10 ** 6)
        self.assertEqual(said, "bw-peek is not installed yet: Claude Code has not set its marketplace to the "
                               "pinned commit yet; the next session tries again")
        calls = self.claude_calls()
        self.assertGreater(len(calls), 2)
        self.assertEqual([call.split(" in ")[0] for call in calls[1:]], ["plugin marketplace list --json"] * (len(calls) - 1))

    def test_the_settings_pin_is_a_full_github_commit(self):
        self.settings()
        with mock.patch.object(hooks, "CHECKOUT", self.project):
            self.assertEqual(hooks.pinned_commit(), PIN)
        self.assertRegex(PIN, "^[0-9a-f]{40}$")
        for source in ({"source": "github", "repo": "a/b"}, {"source": "github", "repo": "a/b", "ref": ""},
                       {"source": "git", "url": "u", "ref": "c"}, "x"):
            self.managed.write_text(
                json.dumps({"extraKnownMarketplaces": {"bw-peek": {"source": source}}}), encoding="utf-8")
            with mock.patch.object(hooks, "CHECKOUT", self.project), self.assertRaises(ValueError, msg=source):
                hooks.pinned_commit()

    def test_one_install_runs_at_a_time(self):
        self.settings()
        lock = self.project / ".git" / hooks.INSTALL_LOCK
        lock.write_text("", encoding="utf-8")
        program = self.fake_claude("[]")
        with mock.patch.dict(os.environ, {hooks.PROGRAM: program}), mock.patch.object(hooks, "CHECKOUT", self.project):
            self.assertEqual(hooks.install_in_background(), 0)
            self.assertEqual(self.claude_calls(), [])
            self.assertTrue(lock.exists())
            old = time.time() - hooks.LOCK_STALE - 5   # left behind by a run that was killed
            os.utime(lock, (old, old))
            self.assertEqual(hooks.install_in_background(), 0)
            self.assertFalse(lock.exists())
            self.assertEqual(self.claude_calls(), [])
            self.assertEqual(hooks.install_in_background(), 0)
        self.assertEqual(len(self.claude_calls()), 3)

    def test_one_message_holds_what_bw_peek_lacks_and_what_the_last_install_came_to(self):
        self.background(listed="[]")
        message = self.message(which={})
        self.assertIn("bw is not on the PATH", message)
        self.assertIn("installed in the background", message)

    def test_the_session_start_hook_waits_for_no_install(self):
        # What it waits for is the check of the pinned bw and jq, as it was before.
        [entry] = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]["SessionStart"]
        self.assertLessEqual(entry["hooks"][0]["timeout"], 10)

    def test_the_flag_and_the_plugin_it_keys_on_are_the_ones_the_managed_settings_set(self):
        settings = json.loads(MANAGED.read_text(encoding="utf-8"))
        self.assertEqual(settings["env"], {hooks.FUNCTION_HOOKS: "1"})
        self.assertIs(settings["enabledPlugins"][BW_PEEK], True)

    def test_stop_starts_a_sync_in_the_background(self):
        done = self.run_hook("Stop", json.dumps({"hook_event_name": "Stop", "stop_hook_active": False}))
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.commit("{}")
        self.assertEqual(self.stop(), (0, ""))
        self.assertEqual(self.syncs_started(), ["sync --background"] * 2)

    def test_a_leak_not_yet_pushed_keeps_claude_working_each_turn_until_taken_out(self):
        clean = self.commit("{}")
        self.commit(f'{{"title": "{LEAK}"}}', clean)
        for _ in range(2):
            status, said = self.stop()
            self.assertEqual(status, hooks.KEEP_WORKING)
            self.assertIn("issue.json:1: a GitHub token", said)
            self.assertIn("bw sync", said)
        self.git("update-ref", f"refs/heads/{hooks.BRANCH}", clean)
        self.assertEqual(self.stop(), (0, ""))
        self.assertEqual(self.syncs_started(), ["sync --background"] * 3)

    def test_the_sync_is_started_before_the_scan(self):
        # So a scan the hook's timeout cuts short leaves it started.
        self.commit("{}")
        with mock.patch.object(hooks, "findings", side_effect=subprocess.TimeoutExpired("scan", 20)), \
                self.assertRaises(subprocess.TimeoutExpired):
            self.stop()
        self.assertEqual(self.syncs_started(), ["sync --background"])

    def test_only_the_newest_commits_are_scanned_and_an_older_refusal_is_told_from_its_record(self):
        leaked = self.commit(f'{{"title": "{LEAK}"}}')
        tip = leaked
        for n in range(hooks.SCAN_AT_MOST):
            tip = self.commit("{}", tip, name=f"issue-{n}.json")
        self.assertEqual(self.stop(), (0, ""))   # beyond the newest: not scanned
        outcome = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir")) / hooks.OUTCOME
        outcome.write_text(f"blocked {leaked}\n  {leaked[:8]} issue.json:1: a GitHub token\n", encoding="utf-8")
        status, said = self.stop()
        self.assertEqual(status, hooks.KEEP_WORKING)
        self.assertIn(f"{leaked[:8]} issue.json:1: a GitHub token", said)
        self.assertEqual(self.stop(active=True), (0, ""))
        self.commit("{}")   # taken out: no longer on the branch
        self.assertEqual(self.stop(), (0, ""))
        outcome.write_text(f"ok {leaked}\n", encoding="utf-8")
        self.git("update-ref", f"refs/heads/{hooks.BRANCH}", tip)
        self.assertEqual(self.stop(), (0, ""))

    def test_a_record_that_is_not_utf_8_is_told_all_the_same(self):
        leaked = self.commit(f'{{"title": "{LEAK}"}}')
        outcome = Path(self.git("rev-parse", "--path-format=absolute", "--git-common-dir")) / hooks.OUTCOME
        outcome.write_bytes(f"blocked {leaked}\n".encode() + b"\xff\xfe the remote said\n")
        with mock.patch.object(hooks, "findings", return_value=[]):
            status, said = self.stop()
        self.assertEqual(status, hooks.KEEP_WORKING)
        self.assertIn("the remote said", said)

    def test_only_what_no_remote_holds_is_scanned(self):
        leaked = self.commit(f'{{"title": "{LEAK}"}}')
        self.git("update-ref", f"refs/remotes/upstream/{hooks.BRANCH}", leaked)   # there already: not this sync's
        self.commit("{}", leaked)
        self.assertEqual(self.stop(), (0, ""))

    def test_never_while_a_stop_hook_keeps_it_working_already(self):
        self.commit(f'{{"title": "{LEAK}"}}')
        self.assertEqual(self.stop(active=True), (0, ""))
        self.assertEqual(self.syncs_started(), ["sync --background"])

    def test_a_checkout_without_the_script_never_stops_a_session(self):
        self.script.unlink()
        for event in ("SessionStart", "Stop"):
            self.assertEqual(self.run_hook(event, "{}").returncode, 0, event)


if __name__ == "__main__":
    unittest.main()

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
import tempfile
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
BW_PEEK = hooks.BW_PEEK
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
        self.project = Path(tmp.name).resolve() / "project"
        self.bin = self.project / "tools" / "repo" / "bin"
        self.bin.mkdir(parents=True)
        self.git("init", "-q", str(self.project))
        for module in (leak_scan, main_checkout):
            shutil.copy(Path(module.__file__), self.bin.parent / Path(module.__file__).name)
        self.script = self.bin.parent / "beadwork" / Path(hooks.__file__).name
        self.script.parent.mkdir()
        shutil.copy(Path(hooks.__file__), self.script)
        self.ran = Path(tmp.name) / "ran"
        (self.bin / "bw").write_text(f'#!/bin/sh\necho "$*" >> "{self.ran}"\n', encoding="utf-8")
        (self.bin / "bw").chmod(0o755)
        self.env_file = Path(tmp.name) / "env"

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

    def settings(self, shared=None, local=None):
        """The project's .claude/settings.json and settings.local.json: the real
        settings.json (or SHARED's enabledPlugins in its place), and a local
        one with LOCAL's, where given."""
        folder = self.project / ".claude"
        folder.mkdir(exist_ok=True)
        text = SETTINGS.read_text(encoding="utf-8") if shared is None else json.dumps({"enabledPlugins": shared})
        (folder / "settings.json").write_text(text, encoding="utf-8")
        if local is not None:
            (folder / "settings.local.json").write_text(json.dumps({"enabledPlugins": local}), encoding="utf-8")

    def session_start(self, flag="1", which=None, pinned=True, system="Linux"):
        """The SessionStart hook in this process, as Claude Code runs it on SYSTEM
        where bw and jq are found at WHICH (a name's path, or none) and
        installed as pinned or not: its status and what it said on stdout.
        The project's settings are the real ones unless self.settings was called."""
        if not (self.project / ".claude" / "settings.json").exists():
            self.settings()
        found = {"bw": str(hooks.BIN / "bw"), "jq": str(hooks.BIN / "jq")} if which is None else which
        env = {key: value for key, value in os.environ.items() if key != hooks.FUNCTION_HOOKS}
        if flag is not None:
            env[hooks.FUNCTION_HOOKS] = flag
        env["CLAUDE_ENV_FILE"] = str(self.env_file)
        said = io.StringIO()
        with mock.patch.dict(os.environ, env, clear=True), mock.patch.object(hooks.shutil, "which", found.get), \
                mock.patch.object(hooks, "CHECKOUT", self.project), mock.patch.object(hooks.platform, "system",
                                                                                     return_value=system), \
                mock.patch.object(bw_install, "installed", return_value=pinned), \
                mock.patch.object(jq_install, "installed", return_value=pinned), contextlib.redirect_stdout(said):
            status = hooks.session_start()
        return status, said.getvalue()

    def test_where_bw_peek_cannot_run_nothing_is_said_of_bw_or_jq_missing(self):
        for flag in (None, "", "0"):
            self.assertEqual(self.session_start(flag, which={}), (0, ""), flag)

    def test_where_bw_peek_is_not_turned_on_nothing_is_said_whatever_the_flag(self):
        for shared, local, case in (({}, None, "not named"), ({BW_PEEK: False}, None, "off"),
                                    ({BW_PEEK: True}, {BW_PEEK: False}, "off for you")):
            self.settings(shared, local)
            with self.subTest(case=case):
                self.assertEqual(self.session_start(which={}), (0, ""))

    def test_where_it_is_turned_on_the_message_comes_whichever_file_says_so(self):
        for shared, local, case in (({BW_PEEK: True}, None, "shared"), ({BW_PEEK: False}, {BW_PEEK: True}, "yours"),
                                    ({BW_PEEK: True}, {}, "yours naming nothing")):
            self.settings(shared, local)
            with self.subTest(case=case):
                self.assertIn("bw is not on the PATH", self.session_start(which={})[1])

    def test_settings_that_are_not_json_or_not_objects_turn_it_off(self):
        folder = self.project / ".claude"
        folder.mkdir()
        for text in ("{", "[]", '{"enabledPlugins": []}', '{"enabledPlugins": {"bw-peek@bw-peek": "true"}}'):
            (folder / "settings.json").write_text(text, encoding="utf-8")
            with self.subTest(text=text):
                self.assertEqual(self.session_start(which={}), (0, ""))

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

    def test_the_flag_and_the_plugin_it_keys_on_are_the_ones_settings_json_sets(self):
        settings = json.loads(SETTINGS.read_text(encoding="utf-8"))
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

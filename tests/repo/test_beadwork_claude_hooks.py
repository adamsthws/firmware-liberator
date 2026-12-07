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
from tools.repo.beadwork import claude_hooks as hooks
from tools.repo import leak_scan, main_checkout

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / ".claude" / "settings.json"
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
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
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

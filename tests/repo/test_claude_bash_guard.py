"""Claude Code's hook on its Bash tool (tools/repo/claude_bash_guard.py, set
in .claude/settings.json): run as Claude Code runs it, with the hook's JSON
on stdin - a command whose pgrep -f finds itself refused (exit 2, why on
stderr), any other let through, and the hook never stopping work when it
cannot check."""

import json
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

from tests.repo.test_self_matching import FINE, SELF_MATCHING

ROOT = Path(__file__).resolve().parents[2]
SETTINGS = ROOT / ".claude" / "settings.json"


def hook_command() -> str:
    [entry] = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
    [hook] = entry["hooks"]
    return hook["command"]


def run_hook(stdin: str, project: Path = ROOT) -> subprocess.CompletedProcess:
    """The hook as Claude Code runs it: its command in a shell, the project's
    folder in CLAUDE_PROJECT_DIR."""
    return subprocess.run(["sh", "-c", hook_command()], input=stdin, capture_output=True, text=True,
                          env=dict(os.environ, CLAUDE_PROJECT_DIR=str(project)), timeout=30)


def hook_input(command: str) -> str:
    return json.dumps({"session_id": "abc123", "hook_event_name": "PreToolUse", "tool_name": "Bash",
                       "tool_input": {"command": command, "description": "x"}})


@unittest.skipIf(shutil.which("sh") is None, "no sh")
class GuardTests(unittest.TestCase):
    def test_settings_hook_the_bash_tool_alone(self):
        [entry] = json.loads(SETTINGS.read_text(encoding="utf-8"))["hooks"]["PreToolUse"]
        self.assertEqual(entry["matcher"], "Bash")
        self.assertEqual(entry["hooks"][0]["type"], "command")
        self.assertIn("$CLAUDE_PROJECT_DIR/tools/repo/claude_bash_guard.py", hook_command())

    def test_a_self_matching_command_is_refused_saying_why(self):
        for command in SELF_MATCHING:
            with self.subTest(command=command):
                done = run_hook(hook_input(command))
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertIn("wait_until.py", done.stderr)

    def test_any_other_is_let_through(self):
        for command in FINE:
            with self.subTest(command=command):
                done = run_hook(hook_input(command))
                self.assertEqual((done.returncode, done.stderr), (0, ""))

    def test_input_it_cannot_read_lets_the_command_run(self):
        # Claude Code takes any status but 2 as not refused.
        for stdin in ("", "not json", json.dumps({"tool_input": {}})):
            with self.subTest(stdin=stdin):
                self.assertEqual(run_hook(stdin).returncode, 1)

    def test_a_checkout_without_the_guard_lets_every_command_run(self):
        # A worktree of an older commit: python3 on a missing file would exit
        # 2, which Claude Code takes as refusing every command.
        with tempfile.TemporaryDirectory() as tmp:
            done = run_hook(hook_input(SELF_MATCHING[0]), project=Path(tmp))
        self.assertEqual(done.returncode, 0, done.stderr)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root reads any file")
    def test_a_guard_it_cannot_read_lets_every_command_run(self):
        # python3 on a file it cannot open exits 2 too.
        with tempfile.TemporaryDirectory() as tmp:
            guard = Path(tmp, "tools", "repo", "claude_bash_guard.py")
            guard.parent.mkdir(parents=True)
            shutil.copy(ROOT / "tools" / "repo" / "claude_bash_guard.py", guard)
            guard.chmod(0)
            done = run_hook(hook_input(SELF_MATCHING[0]), project=Path(tmp))
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_a_check_that_breaks_never_refuses(self):
        # A module that will not load, or a bug in it: exit 1, the command run.
        for broken in ("raise RuntimeError('broken')\n", "def found_in(command):\n    raise ValueError(command)\n",
                       "this is no Python\n"):
            with self.subTest(broken=broken), tempfile.TemporaryDirectory() as tmp:
                repo = Path(tmp, "tools", "repo")
                repo.mkdir(parents=True)
                for name in ("__init__.py", "repo/__init__.py"):
                    Path(tmp, "tools", name).write_text("", encoding="utf-8")
                shutil.copy(ROOT / "tools" / "repo" / "claude_bash_guard.py", repo)
                (repo / "self_matching.py").write_text(broken, encoding="utf-8")
                done = run_hook(hook_input(SELF_MATCHING[0]), project=Path(tmp))
                self.assertEqual(done.returncode, 1, done.stderr)
                self.assertIn("Traceback", done.stderr)

    def test_a_pattern_that_backtracks_without_end_is_told_in_time(self):
        # Claude Code gives the hook 10 s; past them the command runs unchecked.
        began = time.monotonic()
        done = run_hook(hook_input("echo " + "a" * 5000 + "! ; until ! pgrep -f '(a+)+$'; do sleep 1; done"))
        self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(done.returncode, 2, done.stderr)

    def test_a_long_command_is_told_in_time(self):
        # 100 KB, its pgrep at the end: refused, not let through unchecked by
        # Claude Code's 10 s running out.
        for command in ("a=1 " * 25000 + "; until ! pgrep -f tests/run.py; do sleep 5; done",
                        "echo " + "a" * 5000 + "! ; " + "; ".join(["pgrep -f '(a+)+$'"] * 30)):
            with self.subTest(command=command[:20]):
                began = time.monotonic()
                done = run_hook(hook_input(command))
                self.assertLess(time.monotonic() - began, 6)
                self.assertEqual(done.returncode, 2, done.stderr)

    def test_past_the_budget_a_pattern_it_cannot_read_is_refused(self):
        # Patterns that spend the check's budget first, then one that is no
        # row of single characters, which matches the echo: refused, never
        # searched as its own text.
        command = ("echo " + "a" * 5000 + " ; " + "; ".join(["pgrep -f '(a+)+'\"b\""] * 8)
                   + " ; pgrep -f x'|'y ; echo x")
        done = run_hook(hook_input(command))
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("x|y", done.stderr)

    def test_a_pattern_python_cannot_compile_is_refused(self):
        # Nested too deep (RecursionError), too large a count (OverflowError):
        # each once ended the hook with 1, letting the command run.
        for command in ("pgrep -f 'a" + "(" * 1000 + "'", "pgrep -f 'a{99999999999}' ; pgrep -f tests/run.py"):
            with self.subTest(command=command[:20]):
                done = run_hook(hook_input(command))
                self.assertEqual(done.returncode, 2, done.stderr)

    def test_a_file_named_as_a_standard_module_beside_it_is_never_imported(self):
        # Python puts a script's own folder first on sys.path: a shlex.py
        # there would be imported in the standard one's place.
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp, "tools", "repo")
            repo.mkdir(parents=True)
            for name in ("__init__.py", "repo/__init__.py"):
                Path(tmp, "tools", name).write_text("", encoding="utf-8")
            for name in ("claude_bash_guard.py", "self_matching.py", "wait_until.py"):
                shutil.copy(ROOT / "tools" / "repo" / name, repo)
            for module in ("shlex", "ast", "bisect"):
                (repo / f"{module}.py").write_text("raise RuntimeError('shadowed')\n", encoding="utf-8")
            done = run_hook(hook_input(SELF_MATCHING[0]), project=Path(tmp))
        self.assertEqual(done.returncode, 2, done.stderr)

    def test_git_tracks_the_settings_and_never_the_local_ones(self):
        if shutil.which("git") is None or not (ROOT / ".git").exists():
            self.skipTest("not a git checkout")
        ignored = subprocess.run(["git", "check-ignore", "--no-index", ".claude/settings.local.json",
                                  ".claude/worktrees/x", ".claude/settings.json"], cwd=ROOT,
                                 capture_output=True, text=True).stdout.split()
        self.assertEqual(ignored, [".claude/settings.local.json", ".claude/worktrees/x"])


if __name__ == "__main__":
    unittest.main()

"""The tests' git acts on nothing but the repository it is run in (tests/no_inherited_git.py)."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
# A test that makes a repository of its own - git init, config, commit - in a
# temporary directory, as the ones that wrote in the real repository did.
MAKES_A_REPOSITORY = ("tests.repo.test_cloudflare_settings.WrittenFilesTests."
                      "test_what_was_written_is_committed_alone_with_what_it_is")


@unittest.skipIf(shutil.which("git") is None, "no git")
class NoInheritedGitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.sentinel = Path(tmp.name, "sentinel")
        self.git("init", "-q", "-b", "main", str(self.sentinel))
        self.git("-C", str(self.sentinel), "-c", "user.name=s", "-c", "user.email=s@example.com",
                 "commit", "-q", "--allow-empty", "-m", "sentinel")

    @staticmethod
    def git(*args):
        return subprocess.run(["git", *args], check=True, capture_output=True, text=True).stdout

    def state(self):
        """What a test's git writing in the sentinel would change."""
        dot_git = self.sentinel / ".git"
        return {"config": (dot_git / "config").read_text(encoding="utf-8"),
                "refs": self.git("-C", str(self.sentinel), "for-each-ref", "--format=%(refname) %(objectname)"),
                "head": self.git("-C", str(self.sentinel), "rev-parse", "HEAD"),
                "worktrees": sorted(path.name for path in (dot_git / "worktrees").glob("*")),
                "index": (dot_git / "index").read_bytes() if (dot_git / "index").exists() else None}

    def test_a_test_run_with_another_repositorys_git_variables_leaves_that_repository_alone(self):
        # As git runs a hook or `git rebase --exec`: its variables name the repository, whatever the directory.
        dot_git = self.sentinel / ".git"
        env = os.environ | {"GIT_DIR": str(dot_git), "GIT_WORK_TREE": str(self.sentinel),
                            "GIT_INDEX_FILE": str(dot_git / "index"), "GIT_COMMON_DIR": str(dot_git)}
        before = self.state()
        done = subprocess.run([sys.executable, "-m", "unittest", MAKES_A_REPOSITORY], cwd=ROOT, env=env,
                              capture_output=True, text=True, timeout=120)
        self.assertEqual(self.state(), before, "the test wrote in the repository its git variables name")
        self.assertEqual(done.returncode, 0, done.stderr)


if __name__ == "__main__":
    unittest.main()

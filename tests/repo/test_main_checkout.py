"""The main checkout, found from it and from a linked worktree
(tools/repo/main_checkout.py), also where its git dir is kept elsewhere."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.repo.main_checkout import main_checkout


@unittest.skipUnless(shutil.which("git"), "needs git")
class MainCheckoutTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        env = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")}
        # Nothing above the folder counts as a repository it is in.
        env.update(HOME=str(self.top / "home"), GIT_CONFIG_NOSYSTEM="1", GIT_CEILING_DIRECTORIES=str(self.top),
                   GIT_AUTHOR_NAME="a", GIT_AUTHOR_EMAIL="a@example.com", GIT_COMMITTER_NAME="a",
                   GIT_COMMITTER_EMAIL="a@example.com")
        patch = mock.patch.dict(os.environ, env, clear=True)   # main_checkout's git runs in it
        patch.start()
        self.addCleanup(patch.stop)

    def git(self, *args):
        subprocess.run(["git", *args], cwd=self.top, check=True, capture_output=True)

    def repository(self, *init):
        main = self.top / "main"
        self.git("init", "-q", *init, str(main))
        self.git("-C", str(main), "commit", "-q", "--allow-empty", "-m", "start")
        return main

    def test_from_the_main_checkout_and_a_linked_worktree(self):
        main = self.repository()
        self.git("-C", str(main), "worktree", "add", "-q", "--detach", str(self.top / "worktree"))
        self.assertEqual(main_checkout(main), main)
        self.assertEqual(main_checkout(self.top / "worktree"), main)

    def test_its_git_dir_kept_elsewhere(self):
        main = self.repository("--separate-git-dir", str(self.top / "store.git"))
        self.git("-C", str(main), "worktree", "add", "-q", "--detach", str(self.top / "worktree"))
        self.assertEqual(main_checkout(main), main)
        self.assertIsNone(main_checkout(self.top / "worktree"))   # git keeps no record of where main is

    def test_a_submodule(self):
        sub = self.repository()
        self.git("init", "-q", "outer")
        self.git("-C", "outer", "-c", "protocol.file.allow=always", "submodule", "add", "-q", str(sub), "sub")
        self.assertEqual(main_checkout(self.top / "outer" / "sub"), self.top / "outer" / "sub")

    def test_none_in_a_bare_repository_or_outside_git(self):
        self.git("init", "-q", "--bare", "bare.git")
        self.assertIsNone(main_checkout(self.top / "bare.git"))
        (self.top / "none").mkdir()
        self.assertIsNone(main_checkout(self.top / "none"))


if __name__ == "__main__":
    unittest.main()

"""The main checkout, found from it and from a linked worktree
(tools/repo/main_checkout.py), also where its git dir is kept elsewhere."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tools.repo.main_checkout import checkouts, main_checkout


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

    def test_the_checkouts_the_leak_scan_reads(self):
        # The checkout it runs in, the checkout of the git dir git uses, then
        # the main checkout, once each.
        main = self.repository()
        worktree = self.top / "worktree"
        self.git("-C", str(main), "worktree", "add", "-q", "--detach", str(worktree))
        self.assertEqual(checkouts(main), [main])
        self.assertEqual(checkouts(worktree), [worktree, main])
        # A hook's, or the sync's: GIT_DIR names the git dir, wherever it runs.
        with mock.patch.dict(os.environ, GIT_DIR=str(main / ".git" / "worktrees" / "worktree")):
            self.assertEqual(checkouts(self.top), [worktree, main])
            self.assertEqual(checkouts(main), [main, worktree])
        # The main checkout's git dir, named from a worktree: bw sync run in
        # the main checkout by a worktree's tools/repo/bin/bw.
        with mock.patch.dict(os.environ, GIT_DIR=str(main / ".git")):
            self.assertEqual(checkouts(worktree), [worktree, main])
        self.assertEqual(checkouts(self.top), [])

    def test_a_worktree_moved_without_git(self):
        # Its git dir still names where it was; it is found where it runs.
        main = self.repository()
        self.git("-C", str(main), "worktree", "add", "-q", "--detach", str(self.top / "worktree"))
        (self.top / "worktree").rename(self.top / "moved")
        moved = self.top / "moved"
        self.assertEqual(checkouts(moved), [moved, main])
        with mock.patch.dict(os.environ, GIT_DIR=str(main / ".git" / "worktrees" / "worktree")):   # its hooks'
            self.assertEqual(checkouts(moved), [moved, main])

    def test_a_checkout_of_another_repository_is_not_read(self):
        # Where GIT_DIR names another repository's git dir - a test's, run by
        # this checkout's scan - this checkout is none of its.
        main = self.repository()
        self.git("init", "-q", "other")
        with mock.patch.dict(os.environ, GIT_DIR=str(self.top / "other" / ".git")):
            self.assertEqual(checkouts(main), [self.top / "other"])

    def test_git_is_asked_once_on_each_scan(self):
        # Each scan asks it, before it starts: once where nothing names the
        # git dir (a main checkout's hooks, the Stop hook), twice where GIT_DIR
        # does (a linked worktree's hooks, given it by git).
        main = self.repository()
        worktree = self.top / "worktree"
        self.git("-C", str(main), "worktree", "add", "-q", "--detach", str(worktree))
        hooks = {worktree: {"GIT_DIR": str(main / ".git" / "worktrees" / "worktree")}}
        for where, asked in ((main, 1), (worktree, 1), (worktree, 2)):
            with mock.patch.dict(os.environ, hooks[where] if asked == 2 else {}), \
                    mock.patch("tools.repo.main_checkout.subprocess.run", wraps=subprocess.run) as run:
                checkouts(where)
            self.assertEqual(run.call_count, asked, where)

    def test_a_main_checkout_whose_git_dir_is_kept_elsewhere_named_by_git_work_tree(self):
        # As the sync tells its scan, run by another checkout's leak_scan.py:
        # GIT_DIR alone does not say where such a checkout is.
        main = self.repository("--separate-git-dir", str(self.top / "store.git"))
        other = self.top / "other"
        self.git("-C", str(main), "worktree", "add", "-q", "--detach", str(other))
        with mock.patch.dict(os.environ, GIT_DIR=str(self.top / "store.git"), GIT_WORK_TREE=str(main)):
            self.assertIn(main, checkouts(other))

    def test_a_worktree_named_relative_to_its_git_dir(self):
        main = self.repository()
        self.git("-C", str(main), "worktree", "add", "-q", "--detach", str(self.top / "worktree"))
        # As worktree.useRelativePaths (git 2.48) has git write it: relative to the folder it is in.
        record = main / ".git" / "worktrees" / "worktree" / "gitdir"
        record.write_text("../../../../worktree/.git\n", encoding="utf-8")
        self.assertEqual(checkouts(self.top / "worktree"), [self.top / "worktree", main])


if __name__ == "__main__":
    unittest.main()

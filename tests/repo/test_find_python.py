"""The Python the repository's sh scripts run its Python with
(tools/repo/find_python.sh): a .venv's, else the first python3, python or
py -3 that runs Python 3.10 or newer, else none, saying so."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "tools" / "repo" / "find_python.sh"
GIT_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")} | {
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}
# As the Microsoft Store's python3 and python do where Python is not installed.
STORE_STAND_IN = "echo 'Python was not found; run without arguments to install from the Microsoft Store' >&2\nexit 9009\n"
PYTHON = f'exec "{sys.executable}" "$@"\n'
HOOK = "pre-commit"


def script(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\n" + text, encoding="utf-8")
    path.chmod(0o755)


@unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "needs git and sh")
class FindPythonTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        # A PATH holding git and the stand-ins each test makes, and no Python.
        self.bin = self.top / "bin"
        self.bin.mkdir()
        (self.bin / "git").symlink_to(shutil.which("git"))

    def find(self, *args, function="find_python"):
        # Sourced, as a hook does: $0 is the hook's name.
        return subprocess.run([shutil.which("sh"), "-c", f'. "$1" && shift && {function} "$@"', HOOK, HELPER,
                               *map(str, args)], env=dict(GIT_ENV, PATH=str(self.bin)), capture_output=True,
                              text=True, timeout=30)

    def found(self, *args, function="find_python"):
        done = self.find(*args, function=function)
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        return done.stdout.rstrip("\n")

    def checkout(self):
        """A git checkout with no .venv."""
        self.git(self.top, "init", "-q", "checkout")
        return self.top / "checkout"

    def git_stand_in(self, text):
        """git, replaced by a stand-in running TEXT."""
        (self.bin / "git").unlink()
        script(self.bin / "git", text)

    def git(self, cwd, *args):
        subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", *args], cwd=cwd, env=GIT_ENV,
                       check=True, capture_output=True)

    def test_a_checkouts_own_venv_then_the_main_checkouts(self):
        main, worktree = self.top / "main", self.top / "worktree"
        self.git(self.top, "init", "-q", str(main))
        self.git(main, "commit", "-q", "--allow-empty", "-m", "start")
        self.git(main, "worktree", "add", "-q", "--detach", str(worktree))
        for layout in (("bin", "python"), ("Scripts", "python.exe")):
            with self.subTest(layout=layout):
                shutil.rmtree(main / ".venv", ignore_errors=True)
                shutil.rmtree(worktree / ".venv", ignore_errors=True)
                script(main.joinpath(".venv", *layout), "")
                self.assertEqual(self.found(worktree), str(main.joinpath(".venv", *layout)))
                self.assertEqual(self.found(main), str(main.joinpath(".venv", *layout)))
                script(worktree.joinpath(".venv", *layout), "")
                self.assertEqual(self.found(worktree), str(worktree.joinpath(".venv", *layout)))

    def test_a_venv_found_without_running_git_and_a_main_checkout_given_used(self):
        main, other, ran = self.top / "main", self.top / "other", self.top / "ran"
        self.git_stand_in(f'echo "$*" >> "{ran}"\nexit 1\n')
        script(other / ".venv" / "bin" / "python", "")
        self.assertEqual(self.found(other), str(other / ".venv" / "bin" / "python"))
        script(main / ".venv" / "bin" / "python", "")
        self.assertEqual(self.found(self.top, main), str(main / ".venv" / "bin" / "python"))
        self.assertFalse(ran.exists(), "git was run")

    def test_the_main_checkout_where_the_shared_git_dir_is_named_git(self):
        for common, main in (("/x/main/.git", "/x/main"), ("C:/x/main/.git", "C:/x/main"),
                             ("/x/store.git", str(self.top)), ("C:/x/store.git", str(self.top))):
            with self.subTest(common=common):
                self.git_stand_in(f"echo '{common}'\n")
                self.assertEqual(self.found(self.top, function="main_checkout"), main)

    def test_a_git_older_than_2_31_is_refused_saying_so(self):
        # Such a git echoes the --path-format it does not know.
        for said in (("--path-format=absolute", "/x/main/.git"), ("x/main/.git",)):
            with self.subTest(said=said):
                self.git_stand_in("printf '%s\\n'" + "".join(f" '{line}'" for line in said) + "\n")
                done = self.find(self.top)
                self.assertEqual((done.returncode, done.stdout), (1, ""))
                self.assertRegex(done.stderr, f"^{HOOK}: .*git 2.31 or newer")

    def test_without_a_venv_the_first_python_that_runs_one_new_enough(self):
        # Python 3.9 at /old/python, as find_python's code sees it.
        too_old = (f'exec "{sys.executable}" -c "import sys; sys.version_info = (3, 9, 0); '
                   'sys.executable = \'/old/python\'; exec(sys.argv[2])" "$@"\n')
        py = f'[ "$1" = -3 ] || exit 1\nshift\n{PYTHON}'
        checkout = self.checkout()
        for python3, python, launcher in ((PYTHON, STORE_STAND_IN, None), (STORE_STAND_IN, PYTHON, None),
                                          (too_old, PYTHON, None), (STORE_STAND_IN, STORE_STAND_IN, py),
                                          (None, None, py)):
            with self.subTest(python3=python3, python=python, py=launcher):
                for name, text in (("python3", python3), ("python", python), ("py", launcher)):
                    (self.bin / name).unlink(missing_ok=True)
                    if text:
                        script(self.bin / name, text)
                self.assertEqual(self.found(checkout), sys.executable)

    def test_with_none_it_says_so_and_fails(self):
        for name in ("python3", "python"):
            script(self.bin / name, STORE_STAND_IN)
        done = self.find(self.checkout())
        self.assertEqual((done.returncode, done.stdout), (1, ""))
        self.assertEqual(len(done.stderr.splitlines()), 1, done.stderr)
        self.assertRegex(done.stderr, f"^{HOOK}: no Python .*tools/repo/setup-dev")


if __name__ == "__main__":
    unittest.main()

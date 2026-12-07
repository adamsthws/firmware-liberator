"""tools/repo/setup-dev: the .venv made with the Python
tools/repo/find_python.sh finds, then filled with the venv's own Python, and
each program pinned to a release (tools/repo/pinned/) installed with it, in
Linux's and macOS's layout (bin/) or Windows' (Scripts/)."""

import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path

from tests.repo.test_find_python import STORE_STAND_IN, script

ROOT = Path(__file__).resolve().parents[2]
SETUP_DEV = ROOT / "tools" / "repo" / "setup-dev"
FIND_PYTHON = ROOT / "tools" / "repo" / "find_python.sh"
REQUIREMENTS = ("ci.txt", "lint.txt", "dev.txt")
PINNED = ("beadwork", "jq")
LAYOUTS = (("bin", "python"), ("Scripts", "python.exe"))


@unittest.skipUnless(shutil.which("sh"), "needs sh")
class SetupDevTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.top = Path(tmp.name).resolve()
        self.root, self.ran = self.top / "checkout", self.top / "ran"
        for path in (SETUP_DEV, FIND_PYTHON):
            (self.root / path.relative_to(ROOT)).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(path, self.root / path.relative_to(ROOT))
        # A PATH with what setup-dev and the stand-ins run besides Python, and no Python.
        self.bin = self.top / "bin"
        self.bin.mkdir()
        for name in ("dirname", "mkdir", "chmod", "rm"):
            (self.bin / name).symlink_to(shutil.which(name))
        # A pin for each program: setup-dev runs the installer beside it.
        (self.root / "tools" / "repo" / "pinned").mkdir(parents=True)
        for name in PINNED:
            (self.root / "tools" / "repo" / "pinned" / f"{name}.json").touch()

    def python3(self, layout, path=None, venv_then="", fails_on=None):
        """python3 (or PATH), a stand-in for one 3.10 or newer that makes a
        .venv in LAYOUT, whose Python notes how it is run (and exits 7 where
        run with FAILS_ON), then runs VENV_THEN."""
        fail = f'case "$*" in *{fails_on}*) exit 7 ;; esac\\n' if fails_on else ""
        venv_python = "/".join(layout)
        script(path or self.bin / "python3", f'''case $1 in
-c) printf '%s' "$0" ;;
-m) mkdir -p "$3/{layout[0]}" && printf '#!/bin/sh\\necho "$0 $*" >> "{self.ran}"\\n{fail}' > "$3/{venv_python}" &&
    chmod +x "$3/{venv_python}" && {venv_then or ":"} ;;
*) exit 2 ;;
esac
''')

    def setup_dev(self, **env):
        return subprocess.run([shutil.which("sh"), str(self.root / "tools" / "repo" / "setup-dev")], cwd=self.root,
                              env={key: value for key, value in os.environ.items() if key != "PYTHON"}
                              | {"PATH": str(self.bin)} | env, capture_output=True, text=True, timeout=30)

    def installs(self, python):
        """What setup-dev ran with PYTHON: the requirements, then each pinned program's installer."""
        return [f"{python} -m pip install --require-hashes --no-deps "
                + " ".join(f"-r {self.root}/requirements/{name}" for name in REQUIREMENTS),
                *(f"{python} {self.root}/tools/repo/pinned/{name}.py" for name in PINNED)]

    def test_it_makes_the_venv_then_installs_with_its_python_in_either_layout(self):
        for layout in LAYOUTS:
            with self.subTest(layout=layout):
                shutil.rmtree(self.root / ".venv", ignore_errors=True)
                self.ran.unlink(missing_ok=True)
                self.python3(layout)
                done = self.setup_dev()
                self.assertEqual(done.returncode, 0, done.stderr)
                python = self.root.joinpath(".venv", *layout)
                self.assertEqual(self.ran.read_text(encoding="utf-8").splitlines(), self.installs(python))
                # Again: the .venv there is used as it is.
                (self.bin / "python3").unlink()
                self.assertEqual(self.setup_dev().returncode, 0)
                self.assertEqual(self.ran.read_text(encoding="utf-8").splitlines(), 2 * self.installs(python))

    def test_it_names_the_programs_it_found_pins_for(self):
        (self.root / "tools" / "repo" / "pinned" / "another.json").touch()
        self.python3(LAYOUTS[0])
        done = self.setup_dev()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(done.stdout.splitlines()[-1],
                         f"setup-dev: done - the tests, ruff/shellcheck/actionlint/zizmor, zig cc, another, "
                         f"{', '.join(PINNED)} are in {self.root / '.venv'}")

    def test_a_failing_installer_is_named_and_the_ones_after_it_are_not_run(self):
        self.python3(LAYOUTS[0], fails_on=f"{PINNED[0]}.py")
        done = self.setup_dev()
        self.assertEqual(done.returncode, 7)
        self.assertEqual(done.stderr, f"setup-dev: installing {PINNED[0]} failed\n")
        self.assertNotIn("done", done.stdout)
        ran = self.ran.read_text(encoding="utf-8").splitlines()
        self.assertEqual(ran, self.installs(self.root.joinpath(".venv", *LAYOUTS[0]))[:2])

    def test_without_a_python_it_says_so(self):
        for name in ("python3", "python"):
            script(self.bin / name, STORE_STAND_IN)
        done = self.setup_dev()
        self.assertNotEqual(done.returncode, 0)
        self.assertRegex(done.stderr, "^setup-dev: no Python 3.10 or newer")
        self.assertFalse((self.root / ".venv").exists())

    def test_the_venv_is_made_with_the_python_python_names(self):
        # One not on PATH, as python3.12 or a Python of your own build may be.
        python = self.top / "elsewhere" / "python3.12"
        self.python3(LAYOUTS[0], path=python)
        done = self.setup_dev(PYTHON=str(python))
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(self.ran.read_text(encoding="utf-8").splitlines(),
                         self.installs(self.root.joinpath(".venv", *LAYOUTS[0])))

    def test_a_venv_made_with_no_python_or_by_a_failing_venv_is_removed_saying_so(self):
        for case, layout, venv_then in (("no Python in it", ("lib", "python"), ""),
                                        ("venv failing, as without ensurepip", LAYOUTS[0], "exit 1")):
            with self.subTest(case=case):
                self.python3(layout, venv_then=venv_then)
                done = self.setup_dev()
                self.assertEqual(done.returncode, 1)
                self.assertRegex(done.stderr, r"\Asetup-dev: no \.venv made with \S+python3: [^\n]*\n\Z")
                self.assertFalse((self.root / ".venv").exists())
                self.assertFalse(self.ran.exists())

    def test_a_venv_there_before_with_no_python_is_kept_when_venv_fails(self):
        # As bw's, installed in .venv/beadwork/.
        kept = self.root / ".venv" / "beadwork" / "bw"
        kept.parent.mkdir(parents=True)
        kept.touch()
        self.python3(LAYOUTS[0], venv_then="exit 1")
        self.assertEqual(self.setup_dev().returncode, 1)
        self.assertTrue(kept.exists())


if __name__ == "__main__":
    unittest.main()

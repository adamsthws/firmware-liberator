"""A linked worktree lints with the main checkout's .venv (tools/repo/lint.py, .githooks/)."""

import fnmatch
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tools.repo import lint

HOOKS = Path(__file__).resolve().parents[2] / ".githooks"
# Git as it would be on a computer of its own: none of this one's settings
# (signing, hooks) and none of a hook's GIT_DIR, if the tests run inside one.
GIT_ENV = {key: value for key, value in os.environ.items() if not key.startswith("GIT_")} | {
    "GIT_CONFIG_GLOBAL": os.devnull, "GIT_CONFIG_NOSYSTEM": "1"}


@unittest.skipIf(shutil.which("git") is None, "no git")
class WorktreeVenvTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.main = Path(tmp.name, "main").resolve()
        self.worktree = Path(tmp.name, "worktree").resolve()
        self.main.mkdir()
        self.git(self.main, "init", "-q")
        self.git(self.main, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                 "commit", "-q", "--allow-empty", "-m", "init")
        self.git(self.main, "worktree", "add", "-q", "--detach", str(self.worktree))
        self.env = mock.patch.dict(os.environ, GIT_ENV, clear=True)
        self.env.start()
        self.addCleanup(self.env.stop)

    def git(self, cwd, *args):
        subprocess.run(["git", *args], cwd=cwd, env=GIT_ENV, check=True, capture_output=True)

    def fake_python(self, path):
        """A python that says which it is instead of running the script."""
        path.parent.mkdir(parents=True)
        path.write_text(f'#!/bin/sh\necho "{path}"\n', encoding="utf-8")
        path.chmod(0o755)

    def hook(self, name, cwd):
        return subprocess.run(["sh", str(HOOKS / name)], cwd=cwd, env=GIT_ENV, check=True, input="",
                              capture_output=True, text=True).stdout.splitlines()

    def test_lint_finds_the_main_checkouts_venv_from_a_worktree(self):
        for root in (self.worktree, self.main):
            with mock.patch.object(lint, "ROOT", root):
                self.assertEqual(lint.shared_venv_dirs(),
                                 [self.main / ".venv" / "bin", self.main / ".venv" / "Scripts"])

    def test_lint_outside_git_finds_none(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(lint, "ROOT", Path(tmp)):
            self.assertEqual(lint.shared_venv_dirs(), [])

    def test_the_hooks_in_a_worktree_use_the_main_checkouts_venv(self):
        python = self.main / ".venv" / "bin" / "python"
        self.fake_python(python)
        self.assertEqual(self.hook("pre-commit", self.worktree), [str(python)] * 2)   # leak scan, lint
        self.assertEqual(self.hook("pre-push", self.worktree), [str(python)] * 2)   # changelog, leak scan

    def test_the_helper_cores_c_tests_run_where_its_source_is_staged(self):
        python = self.main / ".venv" / "bin" / "python"
        self.fake_python(python)
        for staged, runs in (("docs/a.md", 2), ("firmware/helper/core/a.c", 3), ("tests/repo/helper_core/a.c", 3),
                             ("devices/shared-esphome/base.yaml", 2), ("devices/shared-esphome/ef40.h", 3),
                             ("tools/beken/ef40.py", 3)):
            with self.subTest(staged=staged):
                path = self.worktree / staged
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text("x\n", encoding="utf-8")
                self.git(self.worktree, "add", staged)
                # leak scan, the C tests where they run, lint
                self.assertEqual(self.hook("pre-commit", self.worktree), [str(python)] * runs)
                self.git(self.worktree, "rm", "-q", "--cached", staged)

    def test_the_helper_cores_c_tests_run_on_what_is_staged_not_the_working_tree(self):
        # Seen by review: they ran on the working tree, which may hold changes
        # not being committed.
        python = self.main / ".venv" / "bin" / "python"
        python.parent.mkdir(parents=True)
        python.write_text('#!/bin/sh\n[ "$1" = -m ] && { pwd; cat firmware/helper/core/a.c; }\nexit 0\n',
                          encoding="utf-8")
        python.chmod(0o755)
        source = self.worktree / "firmware/helper/core/a.c"
        source.parent.mkdir(parents=True)
        source.write_text("staged\n", encoding="utf-8")
        self.git(self.worktree, "add", "firmware/helper/core/a.c")
        source.write_text("not staged\n", encoding="utf-8")
        ran = self.hook("pre-commit", self.worktree)
        self.assertEqual(ran[1:], ["staged"])
        self.assertNotEqual(Path(ran[0]).resolve(), self.worktree)
        self.assertFalse(Path(ran[0]).exists(), "its folder removed after")

    def website_tools(self, npm):
        """A Node that runs the website's tests and an npm that runs `npm`'s
        script here instead of them, on a PATH of their own; what each run
        writes goes to the file returned."""
        tools = Path(self.worktree.parent, "node-bin")
        tools.mkdir()
        for name, script in (("node", "exit 0\n"), ("npm", npm)):
            (tools / name).write_text("#!/bin/sh\n" + script, encoding="utf-8")
            (tools / name).chmod(0o755)
        os.environ["PATH"] = f"{tools}{os.pathsep}{os.environ['PATH']}"
        os.environ["RAN"] = str(tools / "ran")
        self.fake_python(self.main / ".venv" / "bin" / "python")
        self.stage("website/package.json", "{}\n")
        self.commit("the website")
        return tools / "ran"

    def commit(self, message):
        self.git(self.worktree, "-c", "user.name=t", "-c", "user.email=t@example.invalid",
                 "commit", "-q", "--no-verify", "-m", message)

    def stage(self, path, text="x\n"):
        file = self.worktree / path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text, encoding="utf-8")
        self.git(self.worktree, "add", path)

    def commit_hook(self):
        return subprocess.run(["sh", str(HOOKS / "pre-commit")], cwd=self.worktree, env=dict(os.environ),
                              input="", capture_output=True, text=True)

    def test_the_website_tests_run_where_the_website_or_what_they_run_is_staged(self):
        ran = self.website_tools('echo "$*" >> "$RAN"\n')
        for staged, runs in (("docs/a.md", False), ("tools/autoflash/flash.py", False),
                             ("website/src/a.mjs", True), ("tools/autoflash/readout_new.py", True),
                             ("tools/autoflash/report_data.py", True), ("tools/repo/report_schema.py", True),
                             ("tools/ewelink/stub_cloud/a.py", True), ("liberate.sh", True)):
            with self.subTest(staged=staged):
                self.stage(staged)
                done = self.commit_hook()
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(ran.read_text(encoding="utf-8") if ran.exists() else "", "test\n" if runs else "")
                ran.unlink(missing_ok=True)
                self.git(self.worktree, "rm", "-q", "--cached", staged)

    def test_the_website_tests_run_where_a_markdown_file_is_removed(self):
        # The site makes a page of each, which its tests list.
        ran = self.website_tools('echo "$*" >> "$RAN"\n')
        self.stage("docs/a.md")
        self.commit("a")
        self.git(self.worktree, "rm", "-q", "--cached", "docs/a.md")
        self.assertEqual(self.commit_hook().returncode, 0)
        self.assertEqual(ran.read_text(encoding="utf-8"), "test\n")

    def test_the_website_tests_run_on_what_is_staged_with_gits_view_of_it(self):
        ran = self.website_tools('{ pwd; cat a.mjs; git ls-files; } >> "$RAN"\n')
        self.stage("website/a.mjs", "staged\n")
        (self.worktree / "website/a.mjs").write_text("not staged\n", encoding="utf-8")
        (self.worktree / "website/b.mjs").write_text("not staged\n", encoding="utf-8")
        self.assertEqual(self.commit_hook().returncode, 0)
        folder, *seen = ran.read_text(encoding="utf-8").splitlines()
        self.assertEqual(seen, ["staged", "a.mjs", "package.json"])   # b.mjs not staged
        self.assertNotEqual(Path(folder).resolve(), (self.worktree / "website").resolve())
        self.assertFalse(Path(folder).exists(), "its folder removed after")

    def test_a_website_test_failing_stops_the_commit_and_says_why(self):
        self.website_tools('echo "not ok 1 - a test"\nexit 1\n')
        self.stage("website/a.mjs")
        done = self.commit_hook()
        self.assertEqual(done.returncode, 1)
        self.assertIn("not ok 1 - a test", done.stdout)
        self.assertIn("website tests: failed", done.stderr)
        self.assertNotIn("lint.py", done.stdout)   # stopped before the lint

    def test_without_a_node_new_enough_the_website_tests_are_skipped_saying_how(self):
        tools = self.website_tools('echo "$*" >> "$RAN"\n').parent
        # As one not there: node -e fails (here, as an old Node's check would).
        (tools / "node").write_text('#!/bin/sh\n[ "$1" = --version ] && { echo v18.20.0; exit 0; }\nexit 1\n', encoding="utf-8")
        self.stage("website/a.mjs")
        done = self.commit_hook()
        self.assertEqual(done.returncode, 0)
        self.assertIn("website tests: skipped - they need Node 22.13 or newer and npm (https://nodejs.org)",
                      done.stderr)
        self.assertIn("found v18.20.0", done.stderr)
        self.assertFalse((tools / "ran").exists())
        self.assertNotIn("website tests: failed", done.stderr)
        self.assertEqual(done.stdout.splitlines()[-1], str(self.main / ".venv" / "bin" / "python"))   # linted

    @unittest.skipIf(shutil.which("node") is None, "no node")
    def test_the_website_tests_need_node_22_13_which_has_node_sqlite_unflagged(self):
        # Node 22.5 added node:sqlite behind --experimental-sqlite; 22.13 took the flag away.
        node = shutil.which("node")   # before the fake one is first on PATH
        ran = self.website_tools('echo "$*" >> "$RAN"\n')
        tools = ran.parent
        self.stage("website/a.mjs")
        for version, runs in (("21.9.0", False), ("22.12.0", False), ("22.13.0", True), ("23.0.0", True)):
            with self.subTest(version=version):
                (tools / "version.cjs").write_text(
                    "Object.defineProperty(process, 'versions', "
                    f"{{value: {{...process.versions, node: '{version}'}}}});\n", encoding="utf-8")
                (tools / "node").write_text(f'#!/bin/sh\nexec "{node}" --require '
                                            f'"{tools / "version.cjs"}" "$@"\n', encoding="utf-8")
                done = self.commit_hook()
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(ran.exists(), runs)
                self.assertEqual("website tests: skipped" in done.stderr, not runs)
                ran.unlink(missing_ok=True)

    def test_a_hook_stopped_while_testing_ends_130_and_leaves_no_folder(self):
        # Stopped as Ctrl-C would, while npm runs: npm says where, then waits to be let go.
        ran = self.website_tools('pwd >> "$RAN"\nwhile [ ! -e "$RAN.go" ]; do sleep 0.05; done\n')
        self.stage("website/a.mjs")
        hook = subprocess.Popen(["sh", str(HOOKS / "pre-commit")], cwd=self.worktree, env=dict(os.environ),
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.addCleanup(hook.kill)
        deadline = time.monotonic() + 30
        while not ran.exists() and time.monotonic() < deadline:
            time.sleep(0.05)
        hook.send_signal(signal.SIGTERM)
        Path(f"{ran}.go").touch()
        hook.communicate(timeout=30)
        self.assertEqual(hook.returncode, 130)
        folder = Path(ran.read_text(encoding="utf-8").strip())
        self.assertFalse(folder.parent.parent.exists(), "its folder removed")   # .../tree/website

    def test_the_hooks_prefer_the_worktrees_own_venv(self):
        self.fake_python(self.main / ".venv" / "bin" / "python")
        own = self.worktree / ".venv" / "bin" / "python"
        self.fake_python(own)
        self.assertEqual(self.hook("pre-push", self.worktree), [str(own)] * 2)

    def test_the_hooks_find_a_windows_venv(self):
        python = self.main / ".venv" / "Scripts" / "python.exe"
        self.fake_python(python)
        self.assertEqual(self.hook("pre-push", self.worktree), [str(python)] * 2)   # changelog, leak scan


def module_file(root, dotted):
    """The file of a module, x/y.py, or the folder of a package, x/y."""
    path = root / dotted.replace(".", "/")
    return path.with_suffix(".py") if path.with_suffix(".py").exists() else path


def named_in(text, root):
    """Each file of the repository, outside website/, that a website test's
    text imports, runs or reads: `from tools... import`, `import tools...`,
    `-m tools...`, a "tools/....py" path, a file read at ../../."""
    found = set()
    for package, names in re.findall(r"^[ \t]*from ((?:tools|tests)[\w.]*) import ([\w, ]+?)[ \t]*$",
                                     text, re.MULTILINE):
        for name in (each.split(" as ")[0].strip() for each in names.split(",")):
            module = module_file(root, f"{package}.{name}")
            found.add(module if module.exists() else module_file(root, package))   # a name in the module
    for modules in re.findall(r"^[ \t]*import ((?:tools|tests)\.[\w., ]+?)[ \t]*$", text, re.MULTILINE):
        found.update(module_file(root, each.split(" as ")[0].strip()) for each in modules.split(","))
    for dotted in re.findall(r"""-m["'`]?\s*,?\s*["'`]?((?:tools|tests)\.[\w.]+)""", text):
        found.add(module_file(root, dotted))
    for path in re.findall(r"""["'`]((?:tools|tests)/[\w./-]+\.py)["'`]""", text):
        found.add(root / path)
    for read in re.findall(r"""new URL\(["'`]\.\./\.\./([^"'`$]+)["'`]""", text):
        found.add(root / read)
    for names in re.findall(r"\[\s*((?:\"[\w.]+\",?\s*)+)\]\.map\(\(name\) =>\s*readFileSync\(new URL\(`\.\./\.\./\$\{name\}`",
                            text):
        found.update(root / name for name in re.findall(r'"([\w.]+)"', names))
    return {path.relative_to(root).as_posix() for path in found}


class WebsiteTestPathsTests(unittest.TestCase):
    """The pre-commit hook's list of what the website's tests run or read,
    beside the website itself, against what they import and read."""

    ROOT = HOOKS.parent

    def listed(self):
        hook = (HOOKS / "pre-commit").read_text(encoding="utf-8")
        return re.search(r"^website_paths='\n(.*?)^'$", hook, re.MULTILINE | re.DOTALL).group(1).split()

    def covered(self, path):
        return any(path == entry or path.startswith(entry + "/") or fnmatch.fnmatchcase(path, entry)
                   for entry in self.listed())

    def used(self):
        """Each file of the repository the website's tests import or read, outside website/."""
        found = set()
        for test in sorted((self.ROOT / "website" / "test").glob("*.mjs")):
            found |= named_in(test.read_text(encoding="utf-8"), self.ROOT)
        return found

    def test_from_import_names_each_module_or_its_package(self):
        self.assertEqual(named_in("    from tools.autoflash import readout, report_upload as upload\n"
                                  "from tools.autoflash.report_data import device_hash\n", self.ROOT),
                         {"tools/autoflash/readout.py", "tools/autoflash/report_upload.py",
                          "tools/autoflash/report_data.py"})

    def test_import_names_the_module_with_or_without_as(self):
        self.assertEqual(named_in("import tools.autoflash.readout\nimport tools.autoflash.runs as runs, "
                                  "tools.ewelink.stub_cloud\n", self.ROOT),
                         {"tools/autoflash/readout.py", "tools/autoflash/runs.py", "tools/ewelink/stub_cloud"})

    def test_a_module_run_with_dash_m_is_named(self):
        self.assertEqual(named_in('spawnSync(PYTHON, ["-m", "tools.repo.report_schema", "check"]);\n'
                                  "run(`python3 -m tools.autoflash.readout`);\n", self.ROOT),
                         {"tools/repo/report_schema.py", "tools/autoflash/readout.py"})

    def test_a_path_in_a_string_is_named(self):
        self.assertEqual(named_in('spawn(PYTHON, ["tools/repo/report_schema.py"]); const at = '
                                  "'tests/espressif/test_esp8266_scrub.py';\n", self.ROOT),
                         {"tools/repo/report_schema.py", "tests/espressif/test_esp8266_scrub.py"})

    def test_a_file_read_by_its_address_is_named(self):
        self.assertEqual(named_in('readFileSync(new URL("../../NOTICES.md", import.meta.url));\n'
                                  '["liberate.sh", "liberate.ps1"].map((name) =>\n'
                                  "    readFileSync(new URL(`../../${name}`, import.meta.url)))\n", self.ROOT),
                         {"NOTICES.md", "liberate.sh", "liberate.ps1"})

    def test_what_they_import_and_read_is_listed(self):
        used = self.used()
        self.assertGreater(len(used), 20)   # the search still finds them
        self.assertIn("tools/autoflash/readout_espressif.py", used)
        self.assertIn("liberate.ps1", used)
        self.assertEqual([path for path in sorted(used) if not self.covered(path)], [])

    def test_each_listed_is_there(self):
        tracked = subprocess.run(["git", "ls-files"], cwd=self.ROOT, capture_output=True, text=True,
                                 check=True).stdout.splitlines()
        for entry in self.listed():
            with self.subTest(entry=entry):
                self.assertTrue(any(path == entry or path.startswith(entry + "/") or fnmatch.fnmatchcase(path, entry)
                                    for path in tracked))

    def test_what_writes_the_report_schema_is_listed(self):
        # The schema the Worker holds reports to is made from it (website/api/report-schema.json).
        self.assertTrue(self.covered("tools/repo/report_schema.py"))
        self.assertTrue(self.covered("tools/autoflash/report_data.py"))


class CompileTests(unittest.TestCase):
    def compiled(self, source):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "module.py")
            path.write_text(source, encoding="utf-8")
            linter = next(each for each in lint.LINTERS if each.name == "compile")
            return subprocess.run(linter.command([str(path)]), capture_output=True, text=True)

    def test_what_parses_yet_will_not_compile_is_found(self):
        # Not the 21 context managers in one `with` that led to this check:
        # Python 3.13 compiles those, so on it the test would pass nothing.
        done = self.compiled("def f():\n    x = 1\n    global x\n")
        self.assertEqual(done.returncode, 1)
        self.assertIn("assigned to before global declaration", done.stdout)

    def test_compile_alone_runs_only_the_compile_check_on_every_tracked_file(self):
        with mock.patch.object(lint, "tracked", return_value=["a.py"]), \
             mock.patch.object(lint, "run", return_value=0) as run:
            self.assertEqual(lint.main(["compile"]), 0)
        run.assert_called_once_with(["a.py"], strict=True, only="compile")

    def test_only_one_linter_runs_when_one_is_named(self):
        ran = []
        with mock.patch.object(lint.subprocess, "run",
                               side_effect=lambda command, **_: ran.append(command) or
                               subprocess.CompletedProcess(command, 0, "")), \
             mock.patch.object(lint.shutil, "which", return_value="/bin/true"):
            self.assertEqual(lint.run(["tools/repo/lint.py", "tools/espressif/emulator/emu.sh"], strict=True,
                                      only="compile"), 0)
        linted = [command[:2] for command in ran if command[0] != "git"]   # git finds the venv
        self.assertEqual(linted, [[sys.executable, "-c"]])   # shellcheck left out

    def test_what_compiles_passes_and_nothing_is_written(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder, "module.py")
            path.write_text("x = 1\n", encoding="utf-8")
            linter = next(each for each in lint.LINTERS if each.name == "compile")
            self.assertEqual(subprocess.run(linter.command([str(path)])).returncode, 0)
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ["module.py"])

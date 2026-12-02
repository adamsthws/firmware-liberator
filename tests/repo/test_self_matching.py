"""A pgrep -f or pkill -f that finds itself (tools/repo/self_matching.py):
what is found, what is not, and every tracked script and Python file held to
it through the linter."""

import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

from tools.repo import lint, self_matching

ROOT = Path(__file__).resolve().parents[2]

# Seen on shared test machines: each left running for hours.
SELF_MATCHING = [
    """ssh vm 'until ! pgrep -f "tree/.venv/bin/python tests/run.py" >/dev/null; do sleep 15; done; grep x log'""",
    """until ! pgrep -f "remote_tree.py vm. prep egr espressif" >/dev/null; do sleep 20; done""",
    # The same, written otherwise.
    "ssh vm \"while pgrep -f 'tests/run.py' >/dev/null; do sleep 5; done\"",
    "ssh vm 'while pgrep -f tests/run.py >/dev/null; do sleep 5; done'",
    "while /usr/bin/pgrep --full tests/run.py; do sleep 5; done",
    "while pgrep -f -- 'tests/run.py'; do sleep 5; done",
    "while pgrep -u build -f 'run.py'; do sleep 5; done",
    "timeout 60 pgrep -if 'SUITE'",
    "pgrep -af 'fault_suite'",
    "echo $(pgrep -f 'fault_suite')",
    "pkill -9 -f the-tool",
    "pkill -INT -f -- 'the-tool'",
    "ssh vm 'bash -c \"until ! pgrep -f deep-marker; do sleep 1; done\"'",
    # Bracketed, but the command line holds what it matches elsewhere.
    "cd t && nohup .venv/bin/python tests/run.py & until ! pgrep -f '[t]ests/run.py'; do sleep 5; done",
    # Each command line a program runs, however it is given.
    r"ssh -p 22 -o BatchMode=yes vm until ! pgrep -f tests/run.py \; do sleep 5 \; done",
    "sudo -u build bash -c 'while pgrep -f tests/run.py; do sleep 5; done'",
    "docker exec box sh -lc 'while pgrep -f tests/run.py; do sleep 5; done'",
    "su build -c 'while pgrep -f tests/run.py; do sleep 5; done'",
    "watch -n 5 pgrep -f tests/run.py",
    "eval 'while pgrep -f tests/run.py; do sleep 5; done'",
    'echo "$(pgrep -f fault_suite)"',
    r"""ssh vm 'ssh inner "bash -c \"until ! pgrep -f very-deep; do sleep 1; done\""'""",
    # A here-document a shell here reads: the command line Claude Code runs
    # it in holds it.
    "bash -s <<'EOF'\nuntil ! pgrep -f tests/run.py; do sleep 5; done\nEOF",
    # One handed to ssh, holding a command line a shell there runs.
    "ssh vm <<'EOF'\nbash -c 'until ! pgrep -f tests/run.py; do sleep 5; done'\nEOF",
    # Data, but the $(...) in it is run.
    "cat > f <<EOF\nseen: $(pgrep -f tests/run.py)\nEOF",
    # A comment ends where its line does.
    "echo start # wait\nuntil ! pgrep -f tests/run.py; do sleep 5; done",
    # Arithmetic, not a here-document: what follows is still a command.
    "echo $((1<<2))\nuntil ! pgrep -f tests/run.py; do sleep 5; done\n2",
    # The pattern in a variable set beside it, or echoed.
    'PAT=tests/run.py; until ! pgrep -f "$PAT"; do sleep 5; done',
    """ssh vm 'PAT=tests/run.py; until ! pgrep -f "${PAT}"; do sleep 5; done'""",
    'until ! pgrep -f "$(echo tests/run.py)"; do sleep 5; done',
    # Text a shell here reads, held in the command line feeding it: a
    # here-string, echo or printf piped into it, cat's here-document too.
    "bash <<< 'until ! pgrep -f tests/run.py; do sleep 5; done'",
    "echo 'until ! pgrep -f tests/run.py; do sleep 5; done' | bash",
    "echo 'pgrep -f tests/run.py' | sh",
    "echo 'pgrep -f tests/run.py' | bash -s",
    "echo 'pgrep -f tests/run.py' | sudo bash",
    "printf '%s\\n' 'pgrep -f tests/run.py' | bash",
    "cat <<'EOF' | bash\npgrep -f tests/run.py\nEOF",
    # A shell's options with values before its -c.
    "bash --rcfile /dev/null -c 'until ! pgrep -f tests/run.py; do sleep 5; done'",
    "bash --init-file /dev/null -c 'pgrep -f tests/run.py'",
    # Python's -c: its strings handed to a shell, its lists run by it, its
    # own command line holding them.
    """python3 -c 'import subprocess; subprocess.run(["pgrep", "-f", "tests/run.py"])'""",
    """python3 -c 'import os; os.system("until ! pgrep -f tests/run.py; do sleep 5; done")'""",
    """python3 -c 'import subprocess; subprocess.run("pgrep -f tests/run.py", shell=True)'""",
    """python3 -c 'import os; C = "pgrep -f tests/run.py"; os.system(C)'""",
    """python3 -c 'import subprocess; subprocess.run(["ssh", "vm", "pgrep -f tests/run.py"])'""",
    """python3 -c 'import os; os.execlp("sh", "sh", "-c", "pgrep -f tests/run.py")'""",
    # Arithmetic's << is no here-document, however it is spaced.
    "for i in 1 2; do echo $(( 1 << i )); done\nuntil ! pgrep -f tests/run.py; do sleep 5; done",
    "echo $((1<<n))\npkill -f the-tool",
    "(( x = 1 << n ))\npkill -f the-tool",
    # A line continued: one command line.
    "until ! pgrep \\\n  -f tests/run.py; do sleep 5; done",
    "ssh vm 'until ! pgrep \\\n  -f tests/run.py; do sleep 5; done'",
    "ssh vm \"until ! pgrep \\\n  -f tests/run.py; do sleep 5; done\"",
    # ANSI-C quoting, its \' escaped quote.
    "bash -c $'until ! pgrep -f tests/run.py; do sleep 5; done'",
    "bash -c $'echo \\'a\\'; until ! pgrep -f tests/run.py; do sleep 5; done'",
    # Programs that run a command here, after words of their own, or given
    # one for a shell.
    "nice -n 5 ionice -c3 pgrep -f tests/run.py",
    "doas pgrep -f tests/run.py",
    "sudo -- pgrep -f tests/run.py",
    "taskset -c 0 pgrep -f tests/run.py",
    "taskset 0x3 pgrep -f tests/run.py",
    "chrt -f 1 pgrep -f tests/run.py",
    "strace -f -o /dev/null pgrep -f tests/run.py",
    "timeout -s INT 60 pgrep -f tests/run.py",
    "flock /tmp/x.lock pgrep -f tests/run.py",
    "flock /tmp/x.lock -c 'until ! pgrep -f tests/run.py; do sleep 5; done'",
    "script -qc 'until ! pgrep -f tests/run.py; do sleep 5; done' /dev/null",
    "find . -name x -exec sh -c 'until ! pgrep -f tests/run.py; do sleep 5; done' \\;",
    "find . -name x -exec pgrep -f tests/run.py \\;",
    "sg docker -c 'pgrep -f tests/run.py'",
    "sg docker 'pgrep -f tests/run.py'",
    "env -S 'pgrep -f tests/run.py'",
    "coproc bash -c 'pgrep -f tests/run.py'",
    "builtin eval 'pgrep -f tests/run.py'",
    "busybox sh -c 'pgrep -f tests/run.py'",
    "su - build -c 'pgrep -f tests/run.py'",
    # Nested deeper than followed: the pattern searched in the text left.
    "bash -c " + shlex.quote("bash -c " + shlex.quote("bash -c " + shlex.quote("bash -c " + shlex.quote(
        "bash -c " + shlex.quote("bash -c " + shlex.quote("bash -c " + shlex.quote("bash -c " + shlex.quote(
            "bash -c " + shlex.quote("until ! pgrep -f tests/run.py; do sleep 1; done"))))))))),
]

FINE = [
    """ssh vm 'until ! pgrep -f "[t]ree/.venv/bin/python tests/run.py" >/dev/null; do sleep 15; done'""",
    "pgrep -af '[s]uite'",
    "docker ps; ssh vm \"pgrep -af '[s]uite'\"",
    "pgrep -x python3",
    "pgrep python3",
    "pkill -x qemu-system-xtensa",
    "pgrep -fA 'tests/run.py'",           # procps leaves out its ancestors
    "pgrep -fx 'python3 tests/run.py'",   # the whole command line, exactly
    'pgrep -f "$PATTERN"',
    "pkill -f \"wpa_supplicant.*$IFACE\"",
    "ls -la; grep -rn pgrep tools/",
    'git commit -m "Waits: never a pgrep -f loop"',
    "python3 tools/repo/wait_until.py --timeout 60 gone --match 'tests/run.py'",
    "kill $(cat run.pid)",
    "echo 'unclosed quote",
    # Text no shell runs: a message, a body, an echo, a here-document written
    # to a file or read by a program but a shell.
    'git commit -m "Waits: one tool\n\npgrep -f tests/run.py is how we waited"',
    'gh pr create --title x --body "Refuses\n  pgrep -f tests/run.py loops"',
    'echo "pgrep -f tests/run.py"',
    "cat > f <<'EOF'\n    pgrep -f tests/run.py\nEOF\necho done",
    "cat > f <<-EOF\n\tuntil ! pgrep -f tests/run.py; do sleep 5; done\n\tEOF",
    "git commit -F - <<'EOF'\nuntil ! pgrep -f tests/run.py; do sleep 5; done\nEOF",
    "git commit -m \"$(cat <<'EOF'\nuntil ! pgrep -f tests/run.py; do sleep 5; done\nEOF\n)\"",
    "python3 - <<'EOF'\nprint('pgrep -f tests/run.py')\nEOF",
    "echo '$(pgrep -f tests/run.py)'",
    "# until ! pgrep -f tests/run.py\nls",
    # Read on stdin by the shell ssh starts: no command line holds it.
    "ssh vm bash -s <<'EOF'\nuntil ! pgrep -f tests/run.py; do sleep 5; done\nEOF",
    # A pattern from elsewhere: not known here.
    'until ! pgrep -f "$(cat pattern)"; do sleep 5; done',
    # Read by a program but a shell, or by a shell elsewhere.
    "cat <<< 'until ! pgrep -f tests/run.py; do sleep 5; done'",
    "ssh vm bash -s <<< 'until ! pgrep -f tests/run.py; do sleep 5; done'",
    "echo 'pgrep -f tests/run.py' | ssh vm bash -s",
    "echo 'pgrep -f tests/run.py' | grep pgrep",
    # A shell, ssh or Python named as an argument: data.
    "echo bash -c 'pgrep -f tests/run.py'",
    "echo ssh vm 'pgrep -f tests/run.py'",
    "echo python3 -c 'pgrep -f tests/run.py'",
    """python3 -c 'import subprocess; subprocess.run(["pgrep", "-f", "[t]ests/run.py"])'""",
    # Python's strings are data but where a process is started with them.
    """python3 -c 'import subprocess; subprocess.run(["git", "commit", "-m", "pgrep -f x is banned"])'""",
    """python3 -c 'print("pgrep -f tests/run.py")'""",
    """python3 -c 'import subprocess; subprocess.run("pgrep -f tests/run.py")'""",   # a program's name
    # A keyword is one only where a command starts.
    "echo time pgrep -f tests/run.py",
    "echo do pgrep -f tests/run.py",
    # A pgrep in a container does not find this machine's shell.
    "docker exec box pgrep -f tests/run.py",
    "kubectl exec pod -- pgrep -f tests/run.py",
    # Shifts, not here-documents; continued lines that are data.
    "echo $(( 1 << 2 )) $((x<<y))",
    "git commit -m 'pgrep \\\n -f x'",
    # Their options' values are no command.
    "sudo -u pgrep id",
    "flock -c 'make test' /tmp/x.lock",
    "script -qc 'make test' /dev/null",
    "find . -name '*.py' -exec grep -l 'pgrep -f x' {} +",
]

# Self-matching, but not caught: what runs is made when it runs
# (self_matching's docstring). Here so that a change to that is seen.
NOT_CAUGHT = [
    'eval "$(echo \'pgrep -f tests/run.py\')"',
    "printf 'pgrep -f tests/run.py\\n' > w.sh; bash w.sh",
    'CMD="pgrep -f tests/run.py"; printf %s "$CMD" | bash',
    "python3 - <<'EOF'\nimport subprocess\nsubprocess.run(['pgrep', '-f', 'tests/run.py'])\nEOF",
    # ANSI-C quoting's escapes but \' (a letter as \x70) are left as written.
    "bash -c $'\\x70grep -f tests/run.py'",
    # Programs whose way of taking a command is their own.
    "parallel -j2 'until ! pgrep -f tests/run.py; do sleep 5; done' ::: a",
    # A Python string handed to a function of the code's own.
    """python3 -c 'import lib; lib.remote("vm", "until ! pgrep -f tests/run.py; do sleep 5; done")'""",
]


class FoundTests(unittest.TestCase):
    def test_a_pattern_matching_its_own_command_line_is_found(self):
        for command in SELF_MATCHING:
            with self.subTest(command=command):
                self.assertTrue(self_matching.found_in(command), command)

    def test_a_pattern_that_cannot_match_itself_is_not(self):
        for command in FINE:
            with self.subTest(command=command):
                self.assertEqual(self_matching.found_in(command), [], command)

    def test_what_is_found_names_the_program_and_its_pattern(self):
        [found] = self_matching.found_in(SELF_MATCHING[0])
        self.assertEqual((found.program, found.pattern), ("pgrep", "tree/.venv/bin/python tests/run.py"))

    def test_a_script_is_held_to_it_only_in_its_quoted_command_lines(self):
        # A script's process is `bash script.sh`, which holds none of its lines.
        self.assertEqual(self_matching.found_in("while pgrep -f tests/run.py; do sleep 5; done", False), [])
        self.assertTrue(self_matching.found_in("ssh vm 'while pgrep -f tests/run.py; do sleep 5; done'", False))
        self.assertEqual(self_matching.found_in("x=$(pgrep -f tests/run.py)", False), [])

    def test_the_advice_brackets_the_pattern_and_names_the_wait_tool(self):
        [found] = self_matching.found_in("pgrep -af 'fault_suite'")
        said = self_matching.advice(found)
        self.assertIn("'[f]ault_suite'", said)
        self.assertIn("tools/repo/wait_until.py", said)
        self.assertEqual(self_matching.bracketed("/tree/x"), "/[t]ree/x")

    def test_what_runs_only_once_made_is_not_caught(self):
        for command in NOT_CAUGHT:
            with self.subTest(command=command):
                self.assertEqual(self_matching.found_in(command), [], command)

    def test_a_long_command_line_is_walked_in_time(self):
        # Each word looked at once: a command line of 100 KB is no slower to
        # walk than its length, refused or not.
        long = {"refused": "echo hi; " * 11000 + "until ! pgrep -f tests/run.py; do sleep 5; done",
                "assigned, refused": "a=1 " * 25000 + "; pgrep -f tests/run.py",
                "data": "echo pgrep -f tests/run.py; " * 3800,
                "assigned, data": "a=1 " * 25000 + "; echo pgrep -f tests/run.py"}
        for name, command in long.items():
            with self.subTest(name):
                self.assertGreater(len(command), 99_000)
                began = time.monotonic()
                found = self_matching.found_in(command)
                self.assertLess(time.monotonic() - began, 2)
                self.assertEqual(bool(found), "refused" in name)

    def test_command_lines_nested_without_end_are_followed_only_so_deep(self):
        # ssh's command is a command line, which may be ssh's again: each word
        # one deeper. Past DEPTH the pattern is searched in the text left.
        for command in ("ssh " * 30000 + "pgrep -f x", "eval " * 30000 + "pgrep -f x"):
            with self.subTest(command=command[:10]):
                began = time.monotonic()
                self.assertEqual([each.pattern for each in self_matching.found_in(command)], ["x"])
                self.assertLess(time.monotonic() - began, 5)
        self.assertEqual(self_matching.found_in("eval " * 30000 + "pgrep -f '[t]ests/run.py'"), [])

    def test_a_word_of_a_megabyte_is_walked_in_time(self):
        # shlex takes time growing as the square of a word's length: cut.
        for name, command in (("refused", "echo " + "a" * 1_000_000 + "; pgrep -f tests/run.py"),
                              ("refused, quoted", "echo '" + "a " * 500_000 + "'; pgrep -f tests/run.py"),
                              ("data", "echo " + "a" * 1_000_000 + " pgrep -f tests/run.py")):
            with self.subTest(name):
                began = time.monotonic()
                found = self_matching.found_in(command)
                self.assertLess(time.monotonic() - began, 5)
                self.assertEqual(bool(found), "refused" in name)

    def test_an_unclosed_quote_is_read_as_if_closed_and_said(self):
        [found] = self_matching.found_in("ssh vm 'until ! pgrep -f tests/run.py; do sleep 5; done")
        self.assertIn("never closes", self_matching.advice(found))
        [found] = self_matching.found_in("ssh vm 'until ! pgrep -f tests/run.py; do sleep 5; done'")
        self.assertNotIn("never closes", self_matching.advice(found))

    def test_a_continued_line_keeps_the_lines_after_it_where_they_were(self):
        self.assertEqual(self_matching.joined("a \\\nb\nc\n"), "a b\n\nc\n")
        self.assertEqual(self_matching.joined("'a \\\nb'"), "'a \\\nb'")
        [found] = self_matching.found_in("echo a \\\n  b\npgrep -f x")
        self.assertEqual(found.line_no, 3)

    def test_every_pattern_together_is_given_a_few_seconds(self):
        # Each backtracking without end: one deadline for them all, past which
        # each is searched as plain text - well before the hook's 10 s.
        command = "echo " + "a" * 5000 + "! ; " + "; ".join(["pgrep -f '(a+)+$'"] * 30)
        began = time.monotonic()
        found = self_matching.found_in(command)
        self.assertLess(time.monotonic() - began, self_matching.CHECK_SECONDS + 1.5)
        self.assertEqual(len(found), 30)

    def test_a_pattern_that_backtracks_without_end_is_searched_as_plain_text(self):
        # (a+)+$ on a long run of a's ending otherwise takes for ever as a
        # regular expression; its text is in the command line, so it is found.
        began = time.monotonic()
        found = self_matching.found_in("echo " + "a" * 5000 + "! ; pgrep -f '(a+)+$'")
        self.assertLess(time.monotonic() - began, 5)
        self.assertEqual([each.pattern for each in found], ["(a+)+$"])

    def test_a_bracketed_pattern_really_does_not_match_itself(self):
        # As pgrep sees it: a shell whose command line holds the pattern.
        line = "until ! pgrep -f '[t]ree/x'; do sleep 1; done"
        self.assertEqual(self_matching.found_in(line), [])
        self.assertTrue(self_matching.found_in(line.replace("[t]", "t")))


class FileTests(unittest.TestCase):
    def check(self, name, text):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, name)
            path.write_text(text, encoding="utf-8")
            return self_matching.check_file(path, name)

    def test_a_python_string_is_a_command_line_run_as_given(self):
        said = self.check("x.py", 'import subprocess\nsubprocess.run(["ssh", "vm", "until ! pgrep -f run.py; '
                          'do sleep 1; done"])\n')
        self.assertEqual(len(said), 1)
        self.assertTrue(said[0].startswith("x.py:2: pgrep -f run.py"), said)

    def test_a_python_list_and_a_docstring_are_not(self):
        self.assertEqual(self.check("x.py", '"""Never pgrep -f "x" in a loop."""\n'
                                    'import subprocess\nsubprocess.run(["pgrep", "-f", "x"])\n'), [])

    def test_a_script_names_the_line(self):
        said = self.check("x.sh", "#!/bin/sh\nset -eu\nssh vm 'while pgrep -f run.py; do sleep 1; done'\n")
        self.assertEqual([each.split(": ", 1)[0] for each in said], ["x.sh:3"])

    def test_the_line_named_is_the_pgreps_own(self):
        # Its pattern earlier in the file, and its command line as the shell
        # reads it unlike the file's text: the line still is its own.
        said = self.check("x.sh", '#!/bin/sh\necho run.py\nssh vm "cd x &&\n'
                          '  while pgrep -f \\"run.py\\"; do sleep 1; done"\n')
        self.assertEqual([each.split(": ", 1)[0] for each in said], ["x.sh:4"])
        said = self.check("x.py", 'import os\nos.system("""ssh vm \'cd x\n  while pgrep -f run.py; do sleep 1; done\'""")\n')
        self.assertEqual([each.split(": ", 1)[0] for each in said], ["x.py:3"])

    def test_a_python_string_counts_where_a_process_is_started_with_it(self):
        said = self.check("x.py", 'import os, subprocess\nWAIT = "until ! pgrep -f run.py; do sleep 1; done"\n'
                          'os.system(WAIT)\nsubprocess.run(f"ssh {HOST} \'pgrep -f run.py\'", shell=True)\n'
                          'os.execv("/bin/bash", ["bash", "-c", "pgrep -f run.py"])\n')
        self.assertEqual([each.split(": ", 1)[0] for each in said], ["x.py:2", "x.py:4", "x.py:5"])
        self.assertEqual(self.check("x.py", 'import subprocess\nNOTE = "pgrep -f run.py is refused"\n'
                                    'print(NOTE)\nsubprocess.run(["git", "commit", "-m", NOTE])\n'), [])

    def test_the_command_line_exits_1_on_a_finding_and_2_with_no_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "x.sh")
            path.write_text("ssh vm 'while pgrep -f run.py; do sleep 1; done'\n", encoding="utf-8")
            done = subprocess.run([sys.executable, "-m", "tools.repo.self_matching", str(path)], cwd=ROOT,
                                  capture_output=True, text=True)
            self.assertEqual(done.returncode, 1, done.stderr)
            self.assertIn("pgrep -f run.py", done.stdout)
        done = subprocess.run([sys.executable, "-m", "tools.repo.self_matching"], cwd=ROOT, capture_output=True)
        self.assertEqual(done.returncode, 2)


@unittest.skipIf(shutil.which("git") is None or not (ROOT / ".git").exists(), "not a git checkout")
class RepositoryTests(unittest.TestCase):
    def test_lint_runs_it_on_scripts_and_python(self):
        linter = next(linter for linter in lint.LINTERS if linter.name == "self-matching")
        self.assertTrue(linter.wants(Path("tools/repo/wait_until.py")))
        self.assertTrue(linter.wants(Path("tools/espressif/emulator/emu.sh")))
        self.assertFalse(linter.wants(Path("docs/testing.md")))

    def test_no_tracked_script_or_python_file_finds_itself(self):
        names = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, check=True, capture_output=True,
                               text=True).stdout.split("\0")
        found = []
        for name in names:
            if name and name not in self_matching.EXAMPLES and (ROOT / name).is_file() and (
                    lint.python(Path(name)) or lint.shell(Path(name))):
                found += self_matching.check_file(ROOT / name, name)
        self.assertEqual(found, [])

    def test_each_example_file_is_there(self):
        for name in self_matching.EXAMPLES:
            self.assertTrue((ROOT / name).exists(), f"{name}: in EXAMPLES, but gone")


if __name__ == "__main__":
    unittest.main()

"""A pgrep -f or pkill -f that finds itself (tools/repo/self_matching.py):
what is found, what is not, and every tracked script and Python file held to
it through the linter."""

import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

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
    # Its escapes decoded as bash does: a letter as \x70, a dot as \x2e.
    "bash -c $'\\x70grep -f tests/run.py'",
    "pgrep -f $'a\\x2eb' ; echo axb",
    # In double quotes, \$ is $ to bash.
    'pgrep -f "x\\$" ; echo x',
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
    # $'...' read to its closing quote as bash finds it, \c and \400 too
    # (\400 a NUL, ending it: an empty pattern, matching everything).
    "echo $'\\c' ; pgrep -f tests/run.py",
    "echo $'\\c\\\\' ; pgrep -f tests/run.py",
    "pgrep -f $'\\400' ; echo x",
    # $"..." is "..."; an unquoted \; a plain ;, as is a quoted one.
    '$"pgrep" -f tests/run.py ; echo x',
    "pgrep -f \\; ; echo ;",
    "pgrep -f ';'",
    # Unquoted backticks run what they hold, as $(...) does.
    "x=`pgrep -f tests/run.py`",
    "echo a`pgrep -f tests/run.py`b",
    # Patterns Python cannot compile, which pgrep's may: what they match is
    # not known, so refused.
    "pgrep -f 'a{99999999999}'",
    "pgrep -f \"sle\"'+*p 4321'",
    # GNU's word anchor, which Python's re reads as <.
    "pgrep -f '\\<tests'",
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
    # GNU's word anchors where no word starts or ends.
    "pgrep -f 'te\\<sts'",
    "pgrep -f 'te\\>sts'",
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
        self.assertEqual(self_matching.bracketed("\\d+ z"), "\\d+ [z]")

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
                self.assertEqual(bool(self.walked(command, 2)), "refused" in name)

    def test_command_lines_nested_without_end_are_followed_only_so_deep(self):
        # ssh's command is a command line, which may be ssh's again: each word
        # one deeper. Past DEPTH the pattern is searched in the text left.
        for command in ("ssh " * 30000 + "pgrep -f x", "eval " * 30000 + "pgrep -f x"):
            with self.subTest(command=command[:10]):
                self.assertEqual([each.pattern for each in self.walked(command, 5)], ["x"])
        self.assertEqual(self.walked("eval " * 30000 + "pgrep -f '[t]ests/run.py'", 5), [])

    def test_a_word_of_a_megabyte_is_walked_in_time(self):
        # shlex takes time growing as the square of a word's length: cut.
        for name, command in (("refused", "echo " + "a" * 1_000_000 + "; pgrep -f tests/run.py"),
                              ("refused, quoted", "echo '" + "a " * 500_000 + "'; pgrep -f tests/run.py"),
                              ("data", "echo " + "a" * 1_000_000 + " pgrep -f tests/run.py")):
            with self.subTest(name):
                self.assertEqual(bool(self.walked(command, 5)), "refused" in name)

    def walked(self, command, seconds):
        """What found_in finds in `command`, held to `seconds` of the
        processor's time, which other programs do not add to as they do to
        the clock's: the walk's own work. Its clock (CHECK_SECONDS, then
        WALK_SPARE) is set far off, as on a computer busy enough it ends the
        walk unfinished, by design (test_the_walk_stops_by_the_clock); seen,
        two runs of the tests at once on four cores, 32 workers. The time of
        the Python wait_until.searched starts where it has no timer signal
        (off the main thread, Windows) is counted on Linux and macOS, as the
        children's in os.times; on Windows, which has none, it is not."""
        def used() -> float:
            spent = os.times()
            return spent.user + spent.system + spent.children_user + spent.children_system
        began = used()
        found = self_matching.found_in(command, seconds=600)
        self.assertLess(used() - began, seconds)
        return found

    def test_the_walk_stops_by_the_clock(self):
        # WALK_SPARE past the regular expressions' time: what is left of the
        # command runs unchecked, the hook's own time limit never reached.
        command = "echo hi; " * 11000 + "pgrep -f tests/run.py"
        with mock.patch.object(self_matching, "WALK_SPARE", 600):
            self.assertTrue(self_matching.found_in(command, seconds=0))
        with mock.patch.object(self_matching, "WALK_SPARE", 0):
            self.assertEqual(self_matching.found_in(command, seconds=0), [])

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
        # each is searched in its linear form - well before the hook's 10 s.
        command = "echo " + "a" * 5000 + "! ; " + "; ".join(["pgrep -f '(a+)+$'"] * 30)
        began = time.monotonic()
        found = self_matching.found_in(command)
        self.assertLess(time.monotonic() - began, self_matching.CHECK_SECONDS + 1.5)
        self.assertEqual(len(found), 30)

    def test_a_pattern_that_backtracks_without_end_is_searched_as_its_own_text(self):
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

    def test_past_the_deadline_a_pattern_is_read_for_what_it_matches(self):
        # With no time left each pattern is searched in its linear form: the
        # bracket trick's '[t]' as 't', never as its own text, which it cannot
        # match; a pattern that is more than a row of single characters as its
        # own text, as never to let one through. Seen: the recommended form
        # refused on a busy computer.
        found = lambda command: [each.pattern for each in self_matching.found_in(command, seconds=0)]
        self.assertEqual(found("until ! pgrep -f '[t]ests/run.py'; do sleep 1; done"), [])
        self.assertEqual(found("bash -c \"until ! pgrep -f '[t]ests/run.py'; do sleep 1; done\""), [])
        self.assertEqual(found("pgrep -f '[t]ests/run.py' ; echo tests/run.py"), ["[t]ests/run.py"])
        self.assertEqual(found("pgrep -f 'te[s]t\\.py'"), [])
        self.assertEqual(found("pgrep -if '[T]ESTS' # tests"), ["[T]ESTS"])
        self.assertEqual(found("until ! pgrep -f tests/run.py; do sleep 1; done"), ["tests/run.py"])
        self.assertEqual(found("pgrep -f 'a\\.b'"), [])
        self.assertEqual(found("pgrep -f 'a\\.b' # a.b"), ["a\\.b"])
        # Each of these matches its own command line, as a regular expression.
        for command in ("until ! pgrep -f '(wait_until|[t]ests/run.py)'; do sleep 1; done",
                        "pgrep -f '^[p]grep -f'",
                        "pgrep -f '[t]?ests/run.py'", "pgrep -f '[t]*ests/run.py'", "pgrep -f '[t]{0}ests/run.py'",
                        "pgrep -f '[ab]c' # ac",
                        "bash -c \"pgrep -f 'bash\\w*'\"", "bash -c \"pgrep -f 'bash\\d*'\"",
                        "bash -c \"pgrep -f 'bash\\s-c'\"",
                        "pgrep -f '[-t]ests' # tests", "pgrep -f '[]]x' # ]x", "pgrep -f '[t]ests\\b' # tests",
                        "pgrep -f '[t].sts' # tests"):
            with self.subTest(command=command):
                self.assertTrue(self_matching.found_in(command, seconds=600), command)
                self.assertTrue(found(command), command)

    def test_past_the_deadline_a_pattern_more_than_a_row_is_refused(self):
        # What it matches cannot be told without the regular expression: its
        # own text is not enough, as each of these matches text elsewhere.
        for command in ("pgrep -f x'|'y ; echo x", "pgrep -f '('t')ests' ; echo tests", "pgrep -f '[ab]'c ; echo ac",
                        "pgrep -f 'a.c'\"|x\" ; echo abc", "pgrep -f 'ab'\"*\" ; echo abbbb",
                        "pgrep -f 'x'\"+\" ; echo xx", "pgrep -f '\\w'\"+\" ; echo xx", "pgrep -f 'x'\"{2}\" ; echo xx",
                        "pgrep -f 'a'\"(b)c\" ; echo abc", "pgrep -f \"x\"'$' ; echo x",
                        "pgrep -f '(?i)'tests ; echo TESTS", "pgrep -f 'zz(q|r)' ; echo nothing it matches"):
            with self.subTest(command=command):
                self.assertTrue(self_matching.found_in(command, seconds=600) or "nothing" in command, command)
                self.assertTrue(self_matching.found_in(command, seconds=0), command)

    def test_a_pattern_nested_too_deep_to_compile_is_refused(self):
        # re.compile's RecursionError, which once ended the hook with 1,
        # letting the command run.
        for pattern in ("(" * 1000 + "a" + ")" * 1000, "a" + "(" * 1000):
            with self.subTest(pattern=pattern[:5]):
                self.assertTrue(self_matching.searched(pattern, "nothing", False, time.monotonic() + 5))
                self.assertTrue(self_matching.searched(pattern, "nothing", False, time.monotonic() - 1))
                self.assertTrue(self_matching.found_in(f"pgrep -f '{pattern}'; echo"))
                self.assertTrue(self_matching.found_in(f"pgrep -f '{pattern}'; echo", seconds=0))

    def test_a_pattern_python_cannot_compile_or_search_is_refused(self):
        # pgrep's regular expressions are not Python's: one Python rejects
        # (re.error), or cannot hold (OverflowError), may match all the same.
        for pattern in ("a(", "sle+*p", "a{99999999999}", "x{2,1}"):
            with self.subTest(pattern=pattern):
                self.assertTrue(self_matching.searched(pattern, "nothing", False, time.monotonic() + 5))

    def test_gnus_word_anchors_are_read_as_such(self):
        self.assertEqual(self_matching.gnu_anchors("\\<a\\>"), "\\b(?=\\w)a\\b(?<=\\w)")
        self.assertEqual(self_matching.gnu_anchors("\\\\<"), "\\\\<")   # a backslash, then <
        self.assertIsNone(self_matching.linear("\\<a"))

    def test_a_possible_nested_set_says_nothing(self):
        # Python's FutureWarning, which would reach the hook's stderr.
        with warnings.catch_warnings():
            warnings.simplefilter("error")
            self.assertFalse(self_matching.searched("[[]x", "nothing", False, time.monotonic() + 5))

    def test_the_linear_form_is_a_row_of_single_characters_or_none(self):
        for pattern, linear in (("[t]ests/run.py", "tests/run.py"), ("x[.]y", "x\\.y"), ("x[\\]]y", "x\\]y"),
                                ("a\\.b", "a\\.b"), ("[t].sts", "t.sts"), ("(a+)+$", None), ("[x", None),
                                ("[ab]c", None), ("[^a]", None), ("\\d+", None), ("[t]?x", None), ("x$", None)):
            with self.subTest(pattern=pattern):
                self.assertEqual(self_matching.linear(pattern), linear)

    def test_shell_words_are_read_as_bash_reads_them(self):
        for written, word in (('"x\\$"', "x$"), ('"a\\`b"', "a`b"), ('"a\\"b"', 'a"b'), ('"a\\\\b"', "a\\b"),
                              ('"a\\qb"', "a\\qb"), ("$'a\\x2eb'", "a.b"), ("$'\\x70grep'", "pgrep"),
                              ("$'\\160'", "p"), ("$'\\u00e9'", "\u00e9"), ("$'it\\'s'", "it's"), ("$'a\\tb'", "a\tb"),
                              ("$'a\\nb'", "a\\nb"), ("$'\\cA'", "\x01"), ("$'a\\0b'", "a"), ("$'a\\qb'", "a\\qb"),
                              ("$'\\c'", "\\c"), ("$'\\c\\\\'", "\x1c"), ("$'\\400x'", ""), ("$'\\777'", "\xff"),
                              ('$"a b"', "a b"), ("\\;", ";"), ("\\'", "'"), ("\\$x", "$x"), ("a\\ b", "a b")):
            with self.subTest(written=written):
                self.assertEqual(self_matching.tokens(self_matching.joined(written)).words, [word])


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

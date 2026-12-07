"""A shell script checks out with LF line ends on every computer
(.gitattributes): on Windows, with core.autocrlf set, one with CRLF has a
#! line ending in \\r, and sh or Git Bash cannot run it."""

import itertools
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
SHELLS = {"sh", "bash"}


def tracked() -> list[str]:
    listed = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True).stdout
    return [path for path in listed.decode("utf-8").split("\0") if path and (ROOT / path).is_file()]


def shell_script(path: str) -> bool:
    """Whether PATH's #! line names sh or bash, itself or through env (with
    env's options, such as -S, before it)."""
    with open(ROOT / path, "rb") as file:
        return names_a_shell(file.readline())


def names_a_shell(line: bytes) -> bool:
    if not line.startswith(b"#!"):
        return False
    words = [Path(word).name for word in line[2:].decode("utf-8", "replace").split()]
    if words[:1] == ["env"]:
        words = list(itertools.dropwhile(lambda word: word.startswith("-"), words[1:]))
    return bool(words) and words[0] in SHELLS


def line_ends(paths: list[str]) -> dict[str, str]:
    """The eol attribute .gitattributes gives each of PATHS."""
    told = subprocess.run(["git", "check-attr", "-z", "--stdin", "eol"], cwd=ROOT, capture_output=True, check=True,
                          input="\0".join(paths).encode("utf-8") + b"\0").stdout.decode("utf-8").split("\0")
    return {told[i]: told[i + 2] for i in range(0, len(told) - 2, 3)}


class ShellScriptTests(unittest.TestCase):
    def test_a_shell_is_named_itself_or_through_env(self):
        for line in (b"#!/bin/sh\n", b"#!/usr/bin/env bash\n", b"#!/usr/bin/env -S bash -e\n",
                     b"#!/usr/bin/env -S sh\n"):
            with self.subTest(line=line):
                self.assertTrue(names_a_shell(line))
        for line in (b"#!/usr/bin/env python3\n", b"#!/usr/bin/env -S python3 -I\n", b"#!/usr/bin/env -S\n",
                     b"# sh\n"):
            with self.subTest(line=line):
                self.assertFalse(names_a_shell(line))


@unittest.skipIf(shutil.which("git") is None or not (ROOT / ".git").exists(), "not a git checkout")
class LineEndTests(unittest.TestCase):
    def test_every_shell_script_checks_out_with_lf(self):
        scripts = [path for path in tracked() if shell_script(path)]
        for name in ("bw", "jq"):
            self.assertIn(f"tools/repo/bin/{name}", scripts)
        wrong = sorted(path for path, eol in line_ends(scripts).items() if eol != "lf")
        self.assertEqual(wrong, [], "give each `text eol=lf` in .gitattributes")

    def test_the_files_the_wrappers_source_check_out_with_lf_too(self):
        # No #! line: they are sourced.
        sourced = ["tools/repo/find_python.sh", "tools/repo/pinned/program.sh"]
        self.assertEqual(line_ends(sourced), dict.fromkeys(sourced, "lf"))


if __name__ == "__main__":
    unittest.main()

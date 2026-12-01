#!/usr/bin/env python3
"""What a shell script run on your computer - an emulator's, the tool's start -
may not use, so that it runs on macOS as on Linux: macOS has bash 3.2, and
BSD's sed, find, xargs and mktemp rather than GNU's. No CI runs on macOS, so
this is what keeps the scripts to what both have.

    python3 -m tools.repo.portable_shell FILE...    (tools/repo/lint.py runs it)

It knows only what is listed in RULES: bash 4's additions, an array expanded
where it may be empty (bash before 4.4 calls an empty one unset, and set -u
stops the script), and the GNU tools' options and the Linux commands easy to
reach for out of habit. tests/repo/test_portable_shell.py runs each script's
help and its functions that need no Docker under bash 3.2 too. A line that
uses one only where it is there - behind a check that it is, say - says so
with a comment holding ALLOWED.

Scripts that only ever run on Linux - in an emulator's container, or for the
Windows emulator, which needs Linux's KVM - are LINUX_ONLY, and not held to it.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

ALLOWED = "portable-shell: ok"
# macOS's bash, in its official image, which the tests run the scripts under.
BASH_3_2 = "bash:3.2.57@sha256:2556c2da19c32c1614d318645c73a7bf64d38be21cf69e98e3ca51f053983719"

# Each script, or folder of scripts, that runs on Linux alone, and why.
LINUX_ONLY = {
    "archive/": "kept for its reasoning, never run",
    "tools/espressif/emulator/container/": "runs in the emulator's container (Ubuntu)",
    "tools/repo/device-net.sh": "runs in an emulated device's container (Ubuntu)",
    "tools/beken/emulator/computer.sh": "runs in the Beken computer's container (Ubuntu)",
    "tools/beken/emulator/computer/": "runs in the Beken computer's container (Ubuntu)",
    "tools/espressif/emulator/windows-test.sh": "the Windows emulator needs Linux's KVM",
    "tools/espressif/emulator/windows-ssh.sh": "reaches the Windows emulator, which needs Linux's KVM",
    "tools/espressif/emulator/windows/": "runs in the Windows emulator's container (Ubuntu)",
    "tools/espressif/emulator/wsl-setup.sh": "sets up WSL's Ubuntu",
    "tools/espressif/check_ota_firewall.sh": "checks a Linux computer's own firewall rules (ip, iptables)",
}


def host_side(path: Path | str) -> bool:
    """Whether the script at PATH (from the checkout's top) may run on macOS."""
    name = Path(path).as_posix()
    return not any(name == only or (only.endswith("/") and name.startswith(only)) for only in LINUX_ONLY)


# A command's name where a command starts: at the line's start, or after |, ;, &,
# (, {, $(, a backquote, or then/do/else/exec/!.
COMMAND = r"(?:^|[|;&({`]|\$\(|\b(?:then|do|else|exec|time)\s|!\s)\s*"
# One command's own words: up to where the next starts.
WORDS = r"[^|;&)]*"

RULES: list[tuple[str, str]] = [
    (r"\b(?:mapfile|readarray)\b", "mapfile is bash 4's: read a line at a time (while IFS= read -r line)"),
    (r"\b(?:declare|local|typeset)\s+-[a-zA-Z]*A", "associative arrays are bash 4's"),
    (r"\b(?:declare|local|typeset)\s+-[a-zA-Z]*n\b", "namerefs are bash 4.3's"),
    (r"\$\{[#!]?\w+(?:\[[^]]*\])?(?:,|\^)", "${var,,} and ${var^^} are bash 4's: tr '[:upper:]' '[:lower:]'"),
    (r"\$\{\w+(?:\[[^]]*\])?@[QEPAaKkUuL]\}", "${var@Q} and the like are bash 4.4's"),
    (r"\$\{\w+\[-\d+\]\}", "a negative subscript is bash 4.3's"),
    (r"\bwait\s+-n\b", "wait -n is bash 4.3's"),
    (r"\$\{?(?:EPOCHSECONDS|EPOCHREALTIME|BASHPID)\b", "EPOCHSECONDS, EPOCHREALTIME and BASHPID are bash 4 and 5's"),
    (r"\bcoproc\b|\|&|&>>|;;&", "coproc, |&, &>> and ;;& are bash 4's"),
    (r"\{\w+\}[<>]", "a redirection to {name} is bash 4.1's"),
    (r"\bshopt\s+-s\s+(?:globstar|lastpipe|inherit_errexit|direxpand|globasciiranges)\b", "that shopt is bash 4's"),
    (r"\bprintf\b.*%\([^)]*\)T", "printf's %(...)T is bash 4.2's: date"),
    (r"\[\[?\s+-v\s", "[[ -v ]] is bash 4.2's: ${var+set}"),
    (r"\bread\b[^|;]*\s-t\s*\d*\.\d", "a fractional read -t is bash 4's"),
    (COMMAND + r"sed\s+(?:-[a-zA-Z]*\s+)*-[a-zA-Z]*[zri]\b|\bsed\s+--", "sed -z, -r, -i and long options are GNU's"),
    (COMMAND + r"sed\b" + WORDS + r"[/{;][ \t]*[pdqnNhHgGx]\}", "BSD sed needs a ; before a block's }: {/x/p;}"),
    (COMMAND + r"sed\b" + WORDS + r"\\[+?]", "\\+ and \\? in a sed expression are GNU's: sed -E with + and ?"),
    (COMMAND + r"grep\s+(?:-[a-zA-Z]*\s+)*-[a-zA-Z]*P", "grep -P is GNU's: grep -E"),
    (COMMAND + r"find\b" + WORDS + r"\s-(?:printf|fprintf|regextype)\b", "find -printf is GNU's"),
    (COMMAND + r"xargs\b" + WORDS + r"\s(?:-[a-zA-Z0-9]*r[a-zA-Z0-9]*\b|--no-run-if-empty)",
     "xargs -r is GNU's: BSD's xargs runs nothing on empty input anyway"),
    (COMMAND + r"stat\b" + WORDS + r"\s(?:-c|--format|--printf)\b", "stat -c is GNU's: BSD's is stat -f"),
    (COMMAND + r"date\b" + WORDS + r"(?:\s-d\b|\s--date\b|%N)", "date -d and %N are GNU's"),
    (COMMAND + r"realpath\s+-", "realpath's options are GNU's: python3's os.path.realpath"),
    (COMMAND + r"readlink\s+-[a-zA-Z]*[me]", "readlink -m and -e are GNU's"),
    (COMMAND + r"mktemp\b" + WORDS + r"(?:X{3,}[^X\s\"')][^\s\"')]*|\s--suffix|\s--tmpdir|\s-p\b)",
     "BSD mktemp replaces only trailing Xs: name.part.XXXXXX, not name.XXXXXX.part"),
    (COMMAND + r"cp\b" + WORDS + r"\s(?:--parents|--reflink|--target-directory|--no-target-directory|-[a-zA-Z]*[tTu]\b)",
     "that cp option is GNU's"),
    (COMMAND + r"ln\b" + WORDS + r"\s(?:-[a-zA-Z]*r[a-zA-Z]*\b|--relative)", "ln -r is GNU's"),
    (COMMAND + r"install\b" + WORDS + r"\s-[a-zA-Z]*D", "install -D is GNU's: mkdir -p first"),
    (COMMAND + r"head\s+-[nc]\s*-\d", "a negative head count is GNU's"),
    (COMMAND + r"(?:du\s+-[a-zA-Z]*b|df\b" + WORDS + r"(?:--output|\s-B))", "du -b and df -B are GNU's"),
    (r"--ignore-failed-read|--transform\b|--owner=|--sort=name", "GNU tar's: macOS's tar is bsdtar"),
    (r"--ignore-missing-args|--mkpath|--files-from|--from0|--info=", "an rsync 3 option: macOS's rsync is older, or openrsync"),
    (COMMAND + r"(?:sha\d+sum|md5sum)\b", "macOS may lack sha256sum: shasum -a 256 where it does"),
    (COMMAND + r"(?:truncate|timeout|tac|shuf|numfmt|setsid|stdbuf|flock|nproc|getent|ionice|taskset)\b",
     "not on macOS: a GNU or Linux command"),
    (COMMAND + r"(?:ip|iptables|ufw|nmcli|systemctl|systemd-inhibit|udevadm)\b", "not on macOS: Linux's own"),
    (r"/proc/", "macOS has no /proc"),
]
RULES_COMPILED = [(re.compile(pattern), why) for pattern, why in RULES]

# An array expanded whole: bash before 4.4, under set -u, stops on an empty
# one. ${a[@]+"${a[@]}"} expands it only where it is set, and is the same
# everywhere else; ${#a[@]} and ${a[*]-} are safe as they are.
GUARDED = re.compile(r"\$\{(\w+)\[([@*])\]\+\"\$\{\1\[\2\]\}\"\}")
ARRAY = re.compile(r"\$\{!?\w+\[[@*]\](?![-+]|:-)")
EMPTY_ARRAY = "an array that may be empty, under set -u, stops bash before 4.4: ${a[@]+\"${a[@]}\"}"

HEREDOC = re.compile(r"<<-?\s*(['\"])(\w+)\1")


def code_of(line: str) -> str:
    """LINE without its comment: from a # that starts a word, outside quotes."""
    quote = None
    for at, char in enumerate(line):
        if quote:
            if char == quote:
                quote = None
            elif char == "\\" and quote == '"':
                continue
        elif char in "'\"":
            quote = char
        elif char == "#" and (at == 0 or line[at - 1] in " \t;"):
            return line[:at]
    return line


def found_in(text: str) -> list[tuple[int, str]]:
    """Each line that uses what macOS lacks: (its number, why)."""
    found = []
    ends = None   # a quoted here-document's end: its text is data, not shell
    for number, line in enumerate(text.splitlines(), 1):
        if ends:
            if line.strip() == ends:
                ends = None
            continue
        heredoc = HEREDOC.search(line)
        if heredoc:
            ends = heredoc.group(2)
        if ALLOWED in line:
            continue
        code = code_of(line)
        for pattern, why in RULES_COMPILED:
            if pattern.search(code):
                found.append((number, why))
        if ARRAY.search(GUARDED.sub("", code)):
            found.append((number, EMPTY_ARRAY))
    return found


def main(argv: list[str]) -> int:
    failed = 0
    for name in argv:
        for number, why in found_in(Path(name).read_text(encoding="utf-8")):
            print(f"{name}:{number}: {why}")
            failed = 1
    return failed


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

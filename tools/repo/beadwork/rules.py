#!/usr/bin/env python3
"""The types and labels an issue may have here, held by tools/repo/bin/bw
before bw is run (README.md#writing-an-issue, beside this file):

    rules.py ARGUMENT...   bw's arguments checked: on stdout, quoted for sh's eval, the
                           arguments to run bw with; or, where they break a rule, one
                           line on stderr saying what is allowed, and exit status 2

`bw create` needs a type (-t/--type) from rules.json's `types` and at least
one label from its `areas`, given with --label NAME as often as needed (or bw's
own -l/--labels A,B): all of them go to bw as one --labels, each once. A type
given to `bw update`, and a label `bw label` adds, must be in the lists too.
`bw create` and `bw update` take only the flags listed here, each with its
value as the next word: one a later bw adds could take the word after it as
its value and so hide a type or label from this check. A flag is a word
starting with --, or a dash and one letter (-x); any other word, "-5 dB
gain" or "-" say, is a title or other word of the command's own, as bw takes
it. Any other command is left as it is.
"""

from __future__ import annotations

import json
import os
import re
import shlex
import sys
from pathlib import Path

RULES = Path(__file__).with_name("rules.json")
GUIDE = "tools/repo/beadwork/README.md#writing-an-issue"
REFUSED = 2

# How bw 0.13.3 reads its arguments (cmd/bw/main.go, helpers.go, create.go and
# update.go in jallum/beadwork): -C and its value taken out first, wherever
# they are; the first word left is the command; from the rest, these flags
# taken out, in this order, each wherever it is; then the command's own flags
# read, each short one as its long one, a value flag taking the word after it
# whatever that is (and nothing at the end), and the last of a flag given
# twice counting; any other word starting with -- is refused, and every other
# word is the command's own. `bw update`'s first word is the issue's ID,
# never a flag.
# tests/repo/test_beadwork_rules.py tries each of these on the pinned bw.
DIRECTORY = "-C"
TAKEN_OUT = (("--x-raw", False), ("--x-render-as", True), ("--no-color", False), ("--dry-run", False))
HELP = ("--help", "-h")
SHORT = {"-p": "--priority", "-t": "--type", "-a": "--assignee", "-d": "--description", "-s": "--status",
         "-l": "--labels", "-g": "--grep", "-y": "--yes", "-r": "--recursive"}
VALUE_FLAGS = {
    "create": {"--priority", "--type", "--description", "--defer", "--due", "--labels", "--parent", "--id"},
    "update": {"--title", "--description", "--priority", "--assignee", "--type", "--status", "--defer", "--due",
               "--parent"},
}
BOOL_FLAGS = {"create": {"--json", "--silent"}, "update": {"--json"}}
# A word bw reads as its command's own unless SHORT lists it, but taken here
# as a flag: a short flag a later bw adds looks so.
SHORT_FORM = re.compile(r"-[A-Za-z]")
# This repository's, taken out before bw sees it: bw has only --labels A,B.
LABEL = "--label"


class Refused(Exception):
    """A rule broken: what to tell the person."""


def load_rules(path: Path = RULES) -> dict[str, list[str]]:
    return json.loads(path.read_text(encoding="utf-8"))


def command_words(argv: list[str]) -> tuple[int | None, list[int]]:
    """Where bw's command is in ARGV, and where the words it reads after it
    are: None and nothing where there is no command."""
    kept, i = [], 0
    while i < len(argv):
        if argv[i] == DIRECTORY:
            i += 2
        else:
            kept.append(i)
            i += 1
    if not kept:
        return None, []
    rest = kept[1:]
    for flag, takes_value in TAKEN_OUT:
        left, j = [], 0
        while j < len(rest):
            if argv[rest[j]] == flag and (not takes_value or j + 1 < len(rest)):
                j += 2 if takes_value else 1
            else:
                left.append(rest[j])
                j += 1
        rest = left
    return kept[0], rest


def read_flags(argv: list[str], words: list[int], command: str) -> tuple[dict[str, str], list[tuple[int, int]]]:
    """The value each of COMMAND's value flags was last given, and where in ARGV
    each --label, -l or --labels and its value are; Refused where a word that is
    a flag (starting with --, or SHORT_FORM) is no flag of COMMAND's, or a label
    flag ends the arguments."""
    value_flags = VALUE_FLAGS[command] | ({LABEL} if command == "create" else set())
    values, labels, j = {}, [], 0
    while j < len(words):
        word = argv[words[j]]
        flag = SHORT.get(word, word)
        if flag in value_flags:
            if j + 1 == len(words):
                if flag in ("--labels", LABEL):
                    raise Refused(f"{word} needs a label after it")
                break   # bw sets nothing for it
            values[flag] = argv[words[j + 1]]
            if flag in ("--labels", LABEL):
                labels.append((words[j], words[j + 1]))
            j += 2
        elif flag in BOOL_FLAGS[command] or not (word.startswith("--") or SHORT_FORM.fullmatch(word)):
            j += 1
        else:
            raise Refused(unknown_flag(command, word, value_flags | BOOL_FLAGS[command]))
    return values, labels


def unknown_flag(command: str, word: str, flags: set[str]) -> str:
    """What to say of WORD, no flag of COMMAND's FLAGS."""
    name, equals, _ = word.partition("=")
    if equals and name in flags:
        return f"give {name} and its value as two words, not {word!r}"
    return f"bw {command} takes no flag {word!r} here"


def label_names(value: str) -> list[str]:
    """The labels in one --labels value, as bw splits it."""
    return [name.strip() for name in value.split(",") if name.strip()]


def check_type(kind: str | None, rules: dict[str, list[str]]) -> None:
    if kind is None:
        raise Refused(f"an issue needs a type: -t one of {', '.join(rules['types'])}")
    if kind not in rules["types"]:
        raise Refused(f"no type {kind!r} here: -t one of {', '.join(rules['types'])}")


def check_labels(names: list[str], rules: dict[str, list[str]]) -> None:
    for name in names:
        if name not in rules["areas"] + rules["cross_cutting"]:
            raise Refused(f"no label {name!r} here: an area ({', '.join(rules['areas'])}) "
                          f"or {', '.join(rules['cross_cutting'])}")


def checked(argv: list[str], rules: dict[str, list[str]]) -> list[str]:
    """The arguments to run bw with, ARGV's own unless --label needs turning
    into bw's --labels; Refused where they break a rule."""
    at, words = command_words(argv)
    command = argv[at] if at is not None else None
    if command not in ("create", "update", "label") or any(argv[i] in HELP for i in words):
        return argv
    if command == "label":
        # bw label <id> +add -remove add, and --json: only what is added is checked.
        check_labels([argv[i].removeprefix("+") for i in words[1:] if not argv[i].startswith("-")], rules)
        return argv
    if command == "update":
        values, _ = read_flags(argv, words[1:], command)   # words[0] is the ID
        if "--type" in values:
            check_type(values["--type"], rules)
        return argv
    values, labels = read_flags(argv, words, command)
    check_type(values.get("--type"), rules)
    names = list(dict.fromkeys(name for _, value in labels for name in label_names(argv[value])))
    check_labels(names, rules)
    if not set(names) & set(rules["areas"]):
        raise Refused(f"an issue needs an area: --label one of {', '.join(rules['areas'])}")
    dropped = {i for place in labels for i in place}
    kept = [i for i in range(len(argv)) if i not in dropped]
    # Right after the command, where no flag before it can take it as its value.
    return ([argv[i] for i in kept if i <= at] + ["--labels", ",".join(names)]
            + [argv[i] for i in kept if i > at])


def main(argv: list[str]) -> int:
    try:
        words = checked(argv, load_rules())
    except Refused as refused:
        print(f"bw: {refused} ({GUIDE})", file=sys.stderr)
        return REFUSED
    # Bytes, never a line end: Windows' Python would make one \r\n.
    sys.stdout.buffer.write(os.fsencode(" ".join(shlex.quote(word) for word in words)))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

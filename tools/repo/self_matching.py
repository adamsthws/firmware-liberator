#!/usr/bin/env python3
"""A `pgrep -f` or `pkill -f` that finds itself: its pattern matches the
command line of the shell running it, so a wait on it never ends and a kill
takes out its own shell.

    python3 -m tools.repo.self_matching FILE...    (tools/repo/lint.py runs it)

pgrep and pkill leave out only their own process (on Linux; BSD's leave out
their ancestors too). A command handed to a shell as an argument -
`ssh HOST 'until ! pgrep -f "tests/run.py"; do sleep 5; done'`, `bash -c`,
the shell an AI assistant's tool runs each command in - is that shell's
command line, so a pattern written in it as plain text matches the shell
too. Seen: waits like that left running for many hours on shared test
machines. A pattern that cannot match its own text cannot do that: the
bracket trick (`pgrep -f "[t]ests/run.py"`, which matches "tests/run.py" but
not itself), or better, no pattern at all: tools/repo/wait_until.py waits on
a PID, a file or a line, and its own --match leaves out itself and its
ancestors.

What is checked: each pgrep or pkill with -f (and without -A, procps's "leave
out my ancestors", or -x), at a command's start in a command line and in each
command line it really runs - ssh's command, the argument of `bash -c` (sh,
zsh...; its options with values, such as --rcfile, passed over), `eval`,
`watch`, a here-document or here-string fed to a shell (`bash -s`, `ssh
HOST`), `echo` or `printf` piped into one (`echo '...' | bash`, `| sudo sh`),
the command lines and lists of words Python's -c starts processes with
(os.system, subprocess, os.exec*), and `$(...)` - however deep. A command
starts after a separator, a shell keyword, or a program that runs one here
(LOCAL: sudo, nice, timeout, flock FILE, find's -exec...) past its options
and words of its own; the command line some of them give a shell (`su -c`,
`flock FILE -c`, `script -qc`, `sg GROUP`, `env -S`) is followed too. One in
a container (`docker exec BOX pgrep -f ...`) is not checked: it does not see
this machine's shells; a shell or ssh there is. Quoted text that is only data
(a commit message, an echo, a here-document written to a file, `cat <<<
'...'`, a Python string no process is started with) is not, nor a shell named
as an argument (`echo bash -c '...'`). Lines continued with a backslash are
one, `$'...'` is read as bash decodes it, and `<<` in arithmetic is a shift. Its
pattern, as a regular expression, is searched in each command line that
holds it: the line itself where a shell has it as its command line (bash
-c's, the remote shell ssh starts), and the lines around it run in the same
machine. `NAME=value` set in the same command line is put in for `$NAME`,
and `$(echo WORDS)` for its WORDS; another variable is left as it is.

Never hanging, as a hook must not: a regular expression that takes too long
(one that backtracks without end), and every one once the whole check has
taken CHECK_SECONDS, is read in a form that cannot backtrack (linear) where
it is a row of single characters - the bracket trick's `[t]` as `t`, never
its own text - and is otherwise taken as found: what it would match is not
known in time, so it is refused rather than let through. So is one Python
cannot compile or search at all (one it rejects, which pgrep's regular
expressions may take; one nested too deep): what it matches is not known
either. GNU's `\\<` and `\\>` are read as the word anchors they are. The
walk through a command line is linear in its length (a word's stretch of
plain text past LONGEST cut short, shlex being slower), and stops
WALK_SPARE seconds later still. Command lines nested deeper than DEPTH are
not taken apart: a pattern there is searched in the text left. A quote
never closed is read as if closed at the end of its line, and what is
found said to be in such a command.

- In a command line run as given, an assistant's command (claude_bash_guard):
  from the outermost line inwards.
- In a shell script, only within the command lines it hands to another shell
  (`ssh HOST '...'`): the script's own process is `bash script.sh`, which
  holds none of its lines.
- In a Python file, only in the command lines and lists of words it starts
  processes with, as for -c: its other strings are data.

Not caught (tests/repo/test_self_matching.py's NOT_CAUGHT): text a command
makes and then runs - `eval "$(echo '...')"`, `printf %s "$CMD" | bash`
(a variable is put in for a pattern, never for what is run), another program
than echo or printf piped into a shell (`curl ... | bash`), a script written
to a file and then run, a Python script read from stdin (`python3 - <<EOF`), a
Python string handed to a function of its own (`remote(host, '...')`) -
since what it runs is not known until it runs; and programs that take a
command their own way, such as `parallel`.

EXAMPLES are files left out, and why.
"""

from __future__ import annotations

import ast
import bisect
import re
import shlex
import sys
import time
import warnings
from dataclasses import dataclass
from pathlib import Path

from tools.repo import wait_until

# Files whose self-matching commands are meant: examples of what is found.
EXAMPLES = {
    "tests/repo/test_self_matching.py": "its examples are what the check finds",
    "tests/repo/test_claude_bash_guard.py": "its examples are what the hook refuses",
}

# What separates one command from the next, in shlex's tokens.
SEPARATORS = set(";&|()<>\n`")


@dataclass(frozen=True)
class Runner:
    """A word that runs a command of this machine given in its words: after
    its options (those in `valued` taking the next word as their value) and
    `positional` words of its own (flock's file, timeout's seconds), when it
    is a `prefix`; as the value of one of its `commands` options, a command
    line a shell runs (`flock FILE -c '...'`), or with `string` its first word
    after its own when it has none (`sg GROUP '...'`); or after one of its
    `starts` options (`find ... -exec CMD ... ;`)."""
    valued: frozenset = frozenset()
    positional: int = 0
    commands: frozenset = frozenset()
    where: str = "own"      # where a -c command line runs: own (a shell holds it), same (this shell)
    prefix: bool = True
    string: bool = False
    starts: frozenset = frozenset()


def runner(valued: str = "", positional: int = 0, commands: str = "", where: str = "own", prefix: bool = True,
           string: bool = False, starts: str = "") -> Runner:
    return Runner(frozenset(valued.split()), positional, frozenset(commands.split()), where, prefix, string,
                  frozenset(starts.split()))


# Shell keywords, and programs that run a command here; each one's options
# taking a value, and the words of its own before the command.
LOCAL = {
    **{word: runner() for word in ("!", "if", "then", "else", "elif", "do", "while", "until", "{", "coproc",
                                   "builtin", "command", "nohup", "setsid", "busybox")},
    "exec": runner("-a"),
    "time": runner("-o -f --output --format"),
    "sudo": runner("-u -g -h -p -C -D -R -T -U -r -t --user --group --host --prompt --close-from --chdir "
                   "--chroot --command-timeout --other-user --role --type"),
    "doas": runner("-u -C"),
    "env": runner("-u -C --unset --chdir", commands="-S --split-string", where="same"),
    "nice": runner("-n --adjustment"),
    "ionice": runner("-c -n -p -P -u --class --classdata --pid --pgid --uid"),
    "taskset": runner(positional=1),
    "chrt": runner("-T -P -D --sched-runtime --sched-period --sched-deadline", positional=1),
    "strace": runner("-o -e -p -s -u -E -a -I -X -P -b -O -S --output --signal --user --env"),
    "timeout": runner("-s -k --signal --kill-after", positional=1),
    "stdbuf": runner("-i -o -e --input --output --error"),
    "xargs": runner("-I -L -n -P -s -d -E -a --max-args --max-procs --max-lines --delimiter --arg-file"),
    "watch": runner("-n --interval"),
    "chroot": runner("--userspec --groups", positional=1),
    "flock": runner("-w -E --timeout --conflict-exit-code", positional=1, commands="-c --command"),
    "sg": runner(positional=1, commands="-c", string=True),
    "su": runner("-s -g -G -w --shell --group --supp-group --whitelist-environment", positional=1,
                 commands="-c --command", prefix=False),
    "runuser": runner("-s -g -G -u -w --shell --group --supp-group --user --whitelist-environment",
                      positional=1, commands="-c --command", prefix=False),
    "script": runner("-E -T -I -O -B --echo --timing --log-in --log-out --log-io", commands="-c --command",
                     prefix=False),
    "find": runner(prefix=False, starts="-exec -execdir -ok -okdir"),
}
# Words after which a command starts.
KEYWORDS = {name for name, each in LOCAL.items() if each.prefix}
# Programs that run a command given further on in their words, elsewhere -
# in a container, another namespace (`docker exec BOX sh -c ...`): a pgrep
# there does not find this machine's shell, but a shell or ssh there runs
# its command line.
CONTAINERS = {"docker", "podman", "nerdctl", "kubectl", "lxc", "incus", "nsenter", "unshare", "systemd-run",
              "sshpass"}
PROGRAMS = {"pgrep", "pkill"}
MENTIONED = re.compile(r"\bp(?:grep|kill)\b")
# A word a command's start may be preceded by: an option, a number (timeout's
# seconds), a variable set.
LEADING = re.compile(r"-.*|\d+[smhd]?|\w+=.*", re.S)
ASSIGNED = re.compile(r"[A-Za-z_]\w*=.*", re.S)
# pgrep's and pkill's options that take a value (procps, and BSD's).
VALUED_SHORT = set("dgGPstuUFrcLMNT")
VALUED_LONG = {"--delimiter", "--pgroup", "--group", "--parent", "--session", "--terminal", "--euid",
               "--uid", "--pidfile", "--runstates", "--ns", "--nslist", "--signal", "--env", "--cgroup"}
# Shells, which run the argument of -c, or with -s or no script what they
# read; their long options that take a value.
SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "ash", "mksh"}
SHELL_VALUED_LONG = {"--rcfile", "--init-file"}
# Python, which runs the argument of -c; its options that take a value.
PYTHON = re.compile(r"python[\d.]*")
PYTHON_VALUED = {"-W", "-X", "-m"}
# Python's calls that start a process: with a command line a shell runs
# (os.system, subprocess's with shell=True), or a list of words.
PYTHON_SHELL = {"system", "popen", "getoutput", "getstatusoutput", "create_subprocess_shell"}
PYTHON_PROCESS = {"run", "call", "check_call", "check_output", "Popen"}
PYTHON_EXEC = re.compile(r"(?:exec|spawn)[lv]p?e?|create_subprocess_exec")
# ssh's options that take a value.
SSH_VALUED = set("BbcDEeFIiJLlmOoPpQRSWw")
# Words that set a variable for what follows them.
DECLARING = {"export", "local", "declare", "readonly", "typeset"}
# A pattern may take SEARCH_SECONDS on one command line, and all of them
# together CHECK_SECONDS; past either it is searched in its linear form. The
# hook has 10 s for the whole command, which runs unchecked past them.
SEARCH_SECONDS = 0.5
CHECK_SECONDS = 3.0
# The walk itself stops this long past CHECK_SECONDS, what is left of the
# command running unchecked.
WALK_SPARE = 3.0
# How deep command lines run by command lines are followed: `ssh a ssh b
# ...` or `eval eval ...` nest one in another for each word, and no command
# written to be run goes so deep. Deeper, a pattern is searched in the text
# left as it is.
DEPTH = 8
# A stretch of a word longer than this, with nothing in it a shell reads but
# as text, is cut to its first and last half of it: no pattern is so long,
# and shlex takes time growing as its square on one word.
LONGEST = 65536
LONG_RUN = re.compile(r"[^\n'\"\\$`;&|()<>]{%d,}" % (LONGEST + 1))
# How much of a here-document's line before its << is read for the command
# it is fed to.
OWNER_CHARS = 4096
# A here-document's <<, and its delimiter: quoted, or not (its $(...) run);
# not a number, as in $((1<<2)).
HEREDOC = re.compile(r"<<(-?)[ \t]*(?:'([^'\n]*)'|\"([^\"\n]*)\"|(\\?)(?!\d+\b)([^\s;&|()<>'\"]+))")


@dataclass
class Found:
    program: str      # pgrep or pkill
    pattern: str      # as checked: the variables set beside it put in
    line: str         # the command line it matches
    line_no: int = 1  # the line of the text checked it is on, from 1
    unclosed: bool = False  # in a command line with a quote never closed


@dataclass
class Heredoc:
    owner: str        # its line up to the <<: the command it is fed to
    tail: str         # its line after its delimiter: a pipe it goes on through
    body: str
    line_no: int      # the line its body starts on, from 1
    expanded: bool    # its delimiter unquoted: the $(...) in it are run


@dataclass
class Words:
    """A command line's shell words and separators, quotes taken off as the
    shell would, and the line each starts on (from 1), and whether it began
    with a single quote (so that the $(...) in it are not run)."""
    words: list[str]
    lines: list[int]
    literal: list[bool]
    unclosed: bool = False


def line_numbers(text: str):
    newlines = [at for at, char in enumerate(text) if char == "\n"]
    return lambda at: bisect.bisect_left(newlines, at) + 1


def unheredoc(text: str) -> tuple[str, list[Heredoc]]:
    """`text` with its comments and here-documents' bodies blanked, every
    newline kept so that each line stays where it was, and the
    here-documents."""
    out, docs, pending = list(text), [], []
    line_of = line_numbers(text)
    quote, line_start, at = None, 0, 0
    line_end = text.find("\n")

    def blank(begin: int, end: int) -> None:
        for index in range(begin, end):
            if out[index] != "\n":
                out[index] = " "
    while at < len(text):
        char = text[at]
        if quote == "'":
            quote = None if char == "'" else quote
        elif char == "\\":
            at += 2
            continue
        elif quote == '"':
            quote = None if char == '"' else quote
        elif char in "'\"":
            quote = char
        elif text.startswith("((", at) and (at == 0 or text[at - 1] in "$ \t\n;&|("):
            # Arithmetic, $((...)) or ((...)): its << is a shift.
            at = closing(text, at)
            continue
        elif char == "#" and (at == 0 or text[at - 1] in " \t\n;&|()"):
            end = text.find("\n", at)
            end = len(text) if end < 0 else end
            blank(at, end)
            at = end
            continue
        elif text.startswith("<<", at) and not text.startswith("<<<", at) and text[at - 1:at] != "<" and (
                heredoc := HEREDOC.match(text, at)):
            delimiter = next(group for group in heredoc.group(2, 3, 5) if group is not None)
            expanded = heredoc.group(5) is not None and not heredoc.group(4)
            stop = len(text) if line_end < 0 else line_end
            pending.append((text[max(line_start, at - OWNER_CHARS):at],
                            text[heredoc.end():min(stop, heredoc.end() + OWNER_CHARS)], delimiter,
                            heredoc.group(1) == "-", expanded))
            at = heredoc.end()
            continue
        elif char == "\n":
            at += 1
            for owner, tail, delimiter, tabs, expanded in pending:
                begin = at
                while at < len(text):
                    end = text.find("\n", at)
                    end = len(text) if end < 0 else end
                    ended = (text[at:end].lstrip("\t") if tabs else text[at:end]) == delimiter
                    if ended:
                        docs.append(Heredoc(owner, tail, text[begin:at], line_of(begin), expanded))
                    at = end + 1
                    if ended:
                        break
                else:
                    docs.append(Heredoc(owner, tail, text[begin:], line_of(begin), expanded))
                blank(begin, min(at, len(text)))
            pending, line_start = [], at
            line_end = text.find("\n", at)
            continue
        at += 1
    return "".join(out), docs


def closing(text: str, at: int) -> int:
    """Where the parenthesis opened at text[at] is closed, just after it; the
    end of `text` if it never is."""
    depth = 0
    for index in range(at, len(text)):
        depth += {"(": 1, ")": -1}.get(text[index], 0)
        if not depth:
            return index + 1
    return len(text)


def joined(text: str) -> str:
    """`text` with each backslash-newline but in single quotes taken out, as
    the shell does: the lines it joins one. The newlines taken out are put
    back at the end of the line they joined, so that each line after it
    stays where it was. In double quotes, \\$ and \\` as $ and ` (shlex
    keeps their backslash, bash does not); out of quotes, a backslash and
    a punctuation mark as that mark quoted (shlex would take \\; for a
    separator). Each $"..." as "...", and each $'...' as '...', its
    escapes decoded as bash decodes them (ansi_c)."""
    out, quote, held, at = [], None, 0, 0
    while at < len(text):
        char = text[at]
        if quote == "'":
            quote = None if char == "'" else quote
        elif char == "\\":
            if text.startswith("\n", at + 1):
                held += 1
            elif quote == '"' and text[at + 1:at + 2] in ("$", "`"):
                out.append(f"\"'{text[at + 1]}'\"")   # out of the double quotes for it, then back in
            elif quote is None and at + 1 < len(text) and not text[at + 1].isalnum():
                # \; is a plain ;, never a separator: quoted, as "" first, so
                # the word is still one whose $(...) are run.
                out.append("\"'\"" if text[at + 1] == "'" else f"\"\"'{text[at + 1]}'")
            else:
                out.append(text[at:at + 2])
            at += 2
            continue
        elif quote is None and text.startswith("$'", at):
            at = ansi_c(text, at + 2, out)
            continue
        elif quote is None and text.startswith('$"', at):
            at += 1   # $"..." is "...", translated where a locale has it
            continue
        elif char == '"' or char == "'" and quote is None:
            quote = None if quote == char else char
        if char == "\n" and held:
            out.append("\n" * held)
            held = 0
        out.append(char)
        at += 1
    out.append("\n" * held)
    return "".join(out)


# $'...''s escapes of one letter, and what each stands for.
ANSI_C = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r", "t": "\t",
          "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}
# Those of a number: octal (1-3 digits), \xHH, \uHHHH, \UHHHHHHHH.
ANSI_C_NUMBER = re.compile(r"([0-7]{1,3})|x([0-9A-Fa-f]{1,2})|u([0-9A-Fa-f]{1,4})|U([0-9A-Fa-f]{1,8})")


def ansi_c(text: str, at: int, out: list[str]) -> int:
    """The $'...' whose text starts at text[at] put on `out` as '...', its
    escapes decoded as bash does (\\x2e as ., \\047 as ', \\cA as ^A...),
    an unknown one kept whole; where it ends, just after its closing quote,
    found first as bash finds it (a backslash taking the next character
    with it). A newline it stands for is put as \\n, so each line stays
    where it was: the same character to a regular expression. What follows
    a NUL is dropped, as bash drops it."""
    end = at
    while end < len(text) and text[end] != "'":
        end += 2 if text[end] == "\\" else 1
    body = text[at:min(end, len(text))]
    out.append("'")
    index = 0
    while index < len(body):
        char, index = body[index], index + 1
        escaped = char == "\\" and index < len(body)
        if escaped:
            if body[index] in ANSI_C:
                char, index = ANSI_C[body[index]], index + 1
            elif body[index] == "c" and index + 1 < len(body):
                control, index = body[index + 1], index + 2
                if control == "\\" and body[index:index + 1] == "\\":
                    index += 1   # \c\\ is ^\, its backslash escaped
                char = chr(ord(control) & 0x1f)
            elif number := ANSI_C_NUMBER.match(body, index):
                octal, *hexes = number.groups()
                if octal:
                    value = int(octal, 8) & 0xFF   # \400 is \000, as in bash
                else:
                    value = int(next(each for each in hexes if each), 16)
                char, index = (chr(value) if value <= 0x10FFFF else "\ufffd"), number.end()
            else:
                char = "\\"
        if char == "\0":
            break
        out.append("'\\''" if char == "'" else "\\n" if char == "\n" and escaped else char)
    out.append("'")
    return end + 1


def shortened(text: str) -> str:
    """`text` with each stretch longer than LONGEST of what a shell reads
    only as text cut to its first and last LONGEST / 2 characters."""
    half = LONGEST // 2
    return LONG_RUN.sub(lambda run: run.group()[:half] + run.group()[-half:], text)


class Quoted(str):
    """A shell word written quoted: never a separator, whatever it holds
    (`pgrep -f ';'`)."""


def tokens(text: str) -> Words:
    """The shell words and separators of `text` (comments and here-documents
    taken out); a line shlex cannot read (an unclosed quote) split on
    spaces."""
    line_of = line_numbers(text)
    found = Words([], [], [])

    def lex(part: str, offset: int) -> None:
        lexer = shlex.shlex(part, posix=True, punctuation_chars="".join(SEPARATORS))
        lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
        while True:
            at = lexer.instream.tell() - len(lexer._pushback_chars)
            word = lexer.get_token()
            if word is None:
                return
            while at < len(part) and part[at] in " \t\r":
                at += 1
            found.words.append(Quoted(word) if part[at:at + 1] in ("'", '"') else word)
            found.lines.append(line_of(offset + at))
            found.literal.append(part[at:at + 1] == "'")
    try:
        lex(text, 0)
        return found
    except ValueError:
        pass
    found = Words([], [], [], unclosed=True)
    offset = 0
    for line in text.split("\n"):
        try:
            lex(line, offset)
        except ValueError:
            for word in re.split(r"([;&|()\s])", line):
                if word.strip():
                    found.words.append(word.strip("'\""))
                    found.lines.append(line_of(offset))
                    found.literal.append(False)
        found.words.append("\n")
        found.lines.append(line_of(offset))
        found.literal.append(False)
        offset += len(line) + 1
    return found


def separator(word: str) -> bool:
    return bool(word) and not isinstance(word, Quoted) and set(word) <= SEPARATORS


def cuts(word: str) -> bool:
    """Whether `word` ends one command and starts another: a separator, but
    no redirection (`>`, `2>&1`, `<<<`)."""
    return separator(word) and not set(word) & set("<>")


def name_of(word: str) -> str:
    return word.rsplit("/", 1)[-1]


@dataclass
class Layout:
    """Where each word of a command line stands, worked out once, front to
    back: whether a command starts there (after a separator or a word that
    runs what follows it, and the options and values it takes), whether a
    runner (docker exec...) is ahead of it in its command, where its simple
    command ends (the next separator), and where the next command does (the
    next separator but a redirection)."""
    starts: list[bool]
    runner: list[bool]
    ends: list[int]
    cut_after: list[int]


def takes_value(spec: Runner, word: str) -> bool:
    """Whether the option `word` of a runner takes the next word as its
    value: -u, -c (a command line), or the last of short ones run together."""
    takes = spec.valued | spec.commands
    if word.startswith("--"):
        return "=" not in word and word in takes
    for index, letter in enumerate(word[1:], 1):
        if f"-{letter}" in takes:
            return index == len(word) - 1
    return False


def layout(words: list[str]) -> Layout:
    starts, runner_ahead = [], []
    at_start, spec, left, value, within, since = True, None, 0, False, None, False
    for word in words:
        starts.append(at_start)
        if separator(word):
            at_start, spec, left, value, within, since = True, None, 0, False, None, False
            runner_ahead.append(False)
            continue
        runner_ahead.append(since)
        if not at_start:
            if within is not None and word in within.starts:
                at_start, spec, left = True, None, 0     # find -exec: a command after it
            continue
        if value:                       # an option's value: sudo -u build
            value = False
        elif ASSIGNED.fullmatch(word):  # a variable set for the command
            pass
        elif spec is not None and word.startswith("-"):
            value = word != "--" and takes_value(spec, word)
        elif spec is not None and left:
            left -= 1
        elif (named := LOCAL.get(name_of(word))) is not None and named.prefix:
            spec, left = named, named.positional
        else:                           # a command: the words after it are its own
            at_start, spec, within = False, None, named
            since = name_of(word) in CONTAINERS
    ends, cut_after = [0] * len(words), [0] * len(words)
    end = cut = len(words)
    for at in range(len(words) - 1, -1, -1):
        if separator(words[at]):
            end = at
        if cuts(words[at]):
            cut = at
        ends[at], cut_after[at] = end, cut
    return Layout(starts, runner_ahead, ends, cut_after)


def pattern_of(words: list[str], start: int = 0) -> tuple[str | None, set[str]]:
    """The pattern a pgrep or pkill is given, from the words after its name
    (words[start:]), and the options of interest it has: f (whole command
    line), A (not its ancestors), x (exact), i (any case)."""
    flags: set[str] = set()
    skip = False
    for at in range(start, len(words)):
        word = words[at]
        if separator(word):
            return None, flags
        if skip:
            skip = False
            continue
        if word == "--":
            return (words[at + 1] if at + 1 < len(words) and not separator(words[at + 1]) else None), flags
        if word.startswith("--"):
            name = word.split("=", 1)[0]
            flags |= {"--full": {"f"}, "--ignore-ancestors": {"A"}, "--exact": {"x"},
                      "--ignore-case": {"i"}}.get(name, set())
            skip = name in VALUED_LONG and "=" not in word
            continue
        if word.startswith("-") and len(word) > 1:
            if word[1].isdigit() or word[1].isupper() and word[1:].isalpha() and len(word) > 2:
                continue    # pkill's signal: -9, -HUP
            for index, letter in enumerate(word[1:], 1):
                if letter in VALUED_SHORT:
                    skip = index == len(word) - 1
                    break
                flags.add(letter)
            continue
        return word, flags
    return None, flags


def assignments(words: list[str], starts: list[bool]) -> dict[str, str]:
    """The variables a command line sets as `NAME=value`, as a command or
    before one, or after export and the like."""
    found = {}
    for at, word in enumerate(words):
        if "=" not in word:
            continue
        assigned = re.fullmatch(r"([A-Za-z_]\w*)=(.*)", word, re.S)
        if assigned and (starts[at] or at and words[at - 1] in DECLARING):
            found[assigned.group(1)] = assigned.group(2)
    return found


def expanded(pattern: str, variables: dict[str, str]) -> str:
    """`pattern` with the `variables` in it put in, and `$(echo WORDS)` (or
    printf) as its WORDS; anything else left as it is."""
    def put(match: re.Match) -> str:
        inner = match.group(1) if match.group(1) is not None else match.group(2)
        if inner is not None:
            words = tokens(inner).words
            if words and words[0] == "echo":
                return " ".join(word for word in words[1:] if word not in ("-n", "-e", "-E"))
            if words and words[0] == "printf" and len(words) > 1:
                return words[1]
            return match.group(0)
        name = match.group(3) or match.group(4)
        return variables.get(name, match.group(0))
    return re.sub(r"\$\(([^()]*)\)|`([^`]*)`|\$\{([A-Za-z_]\w*)\}|\$([A-Za-z_]\w*)", put, pattern)


# A class of one character, `[t]` or `[\.]`: the character it matches.
ONE_CHARACTER = re.compile(r"\[(?:([^\\^\]])|\\([^0-9A-Za-z]))\]")
# What makes a pattern more than a row of single characters.
OPERATORS = set("|()?*+{}^$")


def linear(pattern: str) -> str | None:
    """A regular expression for `pattern` that cannot backtrack, for when
    time has run out: where `pattern` is only a row of single characters -
    plain ones, `.`, a class of one (`[t]`, the bracket trick) and escaped
    punctuation (`\\.`), none repeated - that row, matching just what
    `pattern` does. None for anything else (an operator of OPERATORS, a
    wider class such as `[ab]`, an escape such as `\\w`): what it matches
    cannot be told without the regular expression itself."""
    row, at = [], 0
    while at < len(pattern):
        char = pattern[at]
        if char == "\\" and at + 1 < len(pattern) and not pattern[at + 1].isalnum() and pattern[at + 1] not in "<>":
            row.append(re.escape(pattern[at + 1]))
            at += 2
        elif char == "[" and (one := ONE_CHARACTER.match(pattern, at)):
            row.append(re.escape(one.group(1) or one.group(2)))
            at = one.end()
        elif char in OPERATORS or char in "\\[":
            return None
        else:
            row.append(char if char == "." else re.escape(char))
            at += 1
    return "".join(row)


def searched(pattern: str, line: str, any_case: bool, deadline: float) -> bool:
    """Whether `pattern` is found in `line`, as a regular expression. Where
    that takes too long to tell, or the check's `deadline` (time.monotonic)
    has passed, a row of single characters is searched in its linear form -
    the bracket trick's `[t]ests` as "tests", never its own text, which it
    cannot match - and any other pattern is taken as found, refused rather
    than let through unknown. So is one Python cannot compile or search
    (re.error, RecursionError, OverflowError...): pgrep's own regular
    expressions may well take it. GNU's word anchors are read as such
    (gnu_anchors)."""
    flags = re.IGNORECASE if any_case else 0
    left = min(SEARCH_SECONDS, deadline - time.monotonic())
    if left >= 0.001:
        try:
            with warnings.catch_warnings():
                # "Possible nested set" and the like: never on the hook's stderr.
                warnings.simplefilter("ignore", FutureWarning)
                compiled = re.compile(gnu_anchors(pattern), flags)
            return wait_until.searched(compiled, line, left)
        except wait_until.TooSlow:
            pass
        except Exception:   # re.error, RecursionError, OverflowError...: not known, so refused
            return True
    row = linear(pattern)
    return row is None or re.search(row, line, flags) is not None


# GNU's word anchors, which pgrep's regular expressions have and Python's
# read as < and >, in Python's words.
GNU_ANCHORS = {"\\<": r"\b(?=\w)", "\\>": r"\b(?<=\w)"}


def gnu_anchors(pattern: str) -> str:
    """`pattern` with each `\\<` and `\\>` (not `\\\\<`) as GNU_ANCHORS has it."""
    return re.sub(r"\\.", lambda escape: GNU_ANCHORS.get(escape.group(), escape.group()), pattern, flags=re.S)


def substitutions(word: str) -> list[tuple[str, int]]:
    """Each `$(...)` and `...` in `word`, and the line of `word` it starts
    on (from 1); not $((...)), which is arithmetic."""
    found, at = [], 0
    while at < len(word):
        if word.startswith("$(", at) and not word.startswith("$((", at):
            depth, end, quote = 1, at + 2, None
            while end < len(word) and depth:
                char = word[end]
                if quote:
                    quote = None if char == quote else quote
                elif char in "'\"":
                    quote = char
                elif char == "(":
                    depth += 1
                elif char == ")":
                    depth -= 1
                end += 1
            found.append((word[at + 2:end - 1 if not depth else end], word.count("\n", 0, at) + 1))
            at = end
        elif word[at] == "`" and (end := word.find("`", at + 1)) > 0:
            found.append((word[at + 1:end], word.count("\n", 0, at) + 1))
            at = end + 1
        else:
            at += 1
    return found


def ssh_command(words: list[str], at: int, end: int) -> int | None:
    """Where the command ssh (words[at]) is given starts, after its options
    and host, its simple command ending at `end`; None if it is given none."""
    index = at + 1
    while index < end:
        word = words[index]
        if word == "--":
            index += 1
            break
        if not (word.startswith("-") and len(word) > 1):
            break
        valued = next((position for position, letter in enumerate(word[1:], 1) if letter in SSH_VALUED), None)
        index += 2 if valued == len(word) - 1 else 1
    return index + 1 if index + 1 < end else None


def shell_reads(words: list[str], at: int, end: int) -> tuple[str, int | None]:
    """What the shell words[at] runs: ("c", index of its command) with -c,
    ("stdin", None) when it reads its input, ("script", None) otherwise."""
    index = at + 1
    while index < end and words[index][:1] in "-+" and len(words[index]) > 1 and words[index] != "--":
        word = words[index]
        if word in ("-o", "+o", "-O", "+O") or word in SHELL_VALUED_LONG:
            index += 2
            continue
        if not word.startswith("--") and "c" in word[1:]:
            return ("c", index + 1) if index + 1 < end else ("script", None)
        if not word.startswith("--") and "s" in word[1:]:
            return "stdin", None
        index += 1
    return ("stdin", None) if index >= end or words[index] == "--" else ("script", None)


def python_code(words: list[str], at: int, end: int) -> int | None:
    """The index of the code Python (words[at]) is given with -c; None
    without."""
    index = at + 1
    while index < end and words[index].startswith("-") and len(words[index]) > 1 and words[index] != "--":
        word = words[index]
        if word in PYTHON_VALUED:
            index += 2
            continue
        if not word.startswith("--") and "c" in word[1:]:
            return index + 1 if index + 1 < end else None
        index += 1
    return None


def command_string(words: list[str], at: int, end: int, spec: Runner) -> int | None:
    """The index of the command line the runner words[at] gives a shell:
    its -c option's value (`flock FILE -c '...'`, `script -qc '...'`), or
    with spec.string the first word after its own (`sg GROUP '...'`); None
    if it gives none."""
    index, left = at + 1, spec.positional
    while index < end:
        word = words[index]
        if word.startswith("-") and word != "--":
            if word in spec.commands or not word.startswith("--") and f"-{word[-1]}" in spec.commands:
                return index + 1 if index + 1 < end else None
            index += 2 if takes_value(spec, word) else 1
        elif left:
            left, index = left - 1, index + 1
        else:
            break
    return index if spec.string and index < end and words[index] != "--" else None


def runs(words: list[str], at: int, places: Layout) -> tuple[str, int, int, str] | None:
    """The command line words[at] runs, if it is a program that runs one: it,
    the index of its first word, the index after its last, and where it runs:
    "remote" (a shell elsewhere has it as its command line), "own" (a shell
    here does), "same" (this shell runs it), "python" (Python's -c here)."""
    name = name_of(words[at])
    if not (places.starts[at] or places.runner[at] and name not in ("eval", "watch")):
        return None
    spec = LOCAL.get(name)
    if not (name in SHELLS or name in ("ssh", "eval", "watch") or PYTHON.fullmatch(name)
            or spec is not None and spec.commands):
        return None
    end = places.ends[at]
    if name == "ssh":
        first = ssh_command(words, at, end)
        return (" ".join(words[first:end]), first, end, "remote") if first is not None else None
    if name in SHELLS:
        how, index = shell_reads(words, at, end)
        return (words[index], index, index + 1, "own") if how == "c" else None
    if name == "eval":
        return (" ".join(words[at + 1:end]), at + 1, end, "same") if at + 1 < end else None
    if name == "watch":
        index = at + 1
        while index < end and words[index].startswith("-"):
            index += 2 if words[index] in ("-n", "--interval") else 1
        return (" ".join(words[index:end]), index, end, "own") if index < end else None
    if spec is not None:
        index = command_string(words, at, end, spec)
        return (words[index], index, index + 1, spec.where) if index is not None else None
    index = python_code(words, at, end)
    return (words[index], index, index + 1, "python") if index is not None else None


def reader(command: list[str]) -> str | None:
    """Where a command (its words, redirections in them) runs what it reads
    as commands: "local" (a shell here reads it), "remote" (ssh's), or None
    (it is data)."""
    words, skip = [], False
    for word in command:
        if skip:
            skip = False
        elif separator(word):     # a redirection, and what it names
            skip = True
            if words and words[-1].isdigit():
                words.pop()
        else:
            words.append(word)
    for index, word in enumerate(words):
        name = name_of(word)
        if name in SHELLS:
            return "local" if shell_reads(words, index, len(words))[0] == "stdin" else None
        if name == "ssh":
            first = ssh_command(words, index, len(words))
            if first is None:
                return "remote"
            if name_of(words[first]) in SHELLS and shell_reads(words, first, len(words))[0] == "stdin":
                return "remote"
            return None
        if not (word in KEYWORDS or LEADING.fullmatch(word)
                or index and words[index - 1].startswith("-") and words[index - 1][1:2].isalpha()):
            return None
    return None


def fed_to(owner: str) -> str | None:
    """Where a here-document whose line up to its << is `owner` is run as
    commands: "local", "remote" or None (reader)."""
    words = tokens(owner).words
    cut = max((index for index, word in enumerate(words) if cuts(word)), default=-1)
    return reader(words[cut + 1:])


def copies_input(owner: str) -> bool:
    """Whether the command a here-document's line up to its << is `owner`
    writes out what it reads: `cat`, `cat -`."""
    words = tokens(owner).words
    cut = max((index for index, word in enumerate(words) if cuts(word)), default=-1)
    command = [word for word in words[cut + 1:] if word not in KEYWORDS]
    return bool(command) and name_of(command[0]) == "cat" and all(word.startswith("-") for word in command[1:])


def piped_to(tail: str) -> str | None:
    """Where what a command writes goes on to be run as commands, its line
    after it being `tail`: through a pipe into a reader."""
    words = tokens(tail).words
    at = next((index for index, word in enumerate(words) if cuts(word)), None)
    if at is None or words[at] not in ("|", "|&"):
        return None
    after = next((index for index in range(at + 1, len(words)) if cuts(words[index])), len(words))
    return reader(words[at + 1:after])


def output_of(command: list[str]) -> str | None:
    """What a command (its words) writes, where that is known from its
    words: echo's, printf's."""
    at = 0
    while at < len(command) and (command[at] in KEYWORDS or LEADING.fullmatch(command[at])):
        at += 1
    if at >= len(command) or name_of(command[at]) not in ("echo", "printf"):
        return None
    name, args = name_of(command[at]), []
    for word in command[at + 1:]:
        if separator(word):     # a redirection: what follows is no output
            if args and args[-1].isdigit():
                args.pop()
            break
        args.append(word)
    if name == "echo":
        while args and args[0] in ("-n", "-e", "-E", "-ne", "-en"):
            args.pop(0)
        return " ".join(args)
    return "\n".join(args[1:]) if len(args) > 1 else (args[0] if args else None)


def python_commands(tree: ast.AST) -> list[tuple[int, str, str]]:
    """What Python code starts processes with, and the line of each: ("shell",
    a command line a shell runs) for os.system, os.popen, subprocess's with
    shell=True; ("words", the words, quoted as a command line) for a list
    given subprocess's, os.exec* or os.spawn*. A string, or a list, may be
    given by a name it is assigned to; a value not known is {}."""
    assigned: dict[str, list[ast.AST]] = {}
    for node in ast.walk(tree):
        targets = node.targets if isinstance(node, ast.Assign) else (
            [node.target] if isinstance(node, ast.AnnAssign) and node.value is not None else [])
        for target in targets:
            if isinstance(target, ast.Name):
                assigned.setdefault(target.id, []).append(node.value)

    def strings(node: ast.AST, depth: int = 0) -> list[tuple[int, str]]:
        """The strings `node` may be, and the line each is written on."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return [(node.lineno, node.value)]
        if isinstance(node, ast.JoinedStr):
            return [(node.lineno, "".join(part.value if isinstance(part, ast.Constant) else "{}"
                                          for part in node.values))]
        if isinstance(node, ast.Name) and depth < 4:
            return [each for value in assigned.get(node.id, []) for each in strings(value, depth + 1)]
        return []

    def word(node: ast.AST) -> str:
        return next((text for _, text in strings(node)), "{}")

    def lists(node: ast.AST, depth: int = 0) -> list[list[str]]:
        if isinstance(node, (ast.List, ast.Tuple)) and node.elts:
            return [[word(each) for each in node.elts]]
        if isinstance(node, ast.Name) and depth < 4:
            return [words for value in assigned.get(node.id, []) for words in lists(value, depth + 1)]
        return []
    found = []
    for node in ast.walk(tree):
        if not (isinstance(node, ast.Call) and node.args):
            continue
        name = node.func.attr if isinstance(node.func, ast.Attribute) else getattr(node.func, "id", "")
        shell = next((keyword.value for keyword in node.keywords if keyword.arg == "shell"), None)
        shell = shell is not None and not (isinstance(shell, ast.Constant) and not shell.value)
        first, line = node.args[0], node.args[0].lineno
        if name in PYTHON_SHELL or name in PYTHON_PROCESS and shell:
            found += [(at, "shell", text) for at, text in strings(first)]
        elif name in PYTHON_PROCESS:
            found += [(line, "words", shlex.join(words)) for words in lists(first)]
        elif PYTHON_EXEC.fullmatch(name):
            args = node.args[1:] if name.startswith("spawn") else node.args
            if name == "create_subprocess_exec":
                found.append((line, "words", shlex.join(word(each) for each in args)))
            elif "v" in name.removeprefix("spawn").removeprefix("exec")[:1]:
                found += [(line, "words", shlex.join(words)) for words in lists(args[1])] if len(args) > 1 else []
            elif len(args) > 1:
                found.append((line, "words", shlex.join(word(each) for each in args[1:])))
    return found


def python_found(code: str, holders: list[str], line: int, deadline: float, depth: int) -> list[Found]:
    """The pgreps and pkills -f in the processes Python `code` starts
    (python_commands): in its command lines run by a shell, and its lists of
    words run as they are; `holders` the command lines holding them - for
    Python's -c, its own among them. Its other strings are data."""
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []   # Python would not run it either
    found = []
    for offset, how, command in python_commands(tree):
        found += walk(command, [*holders, command] if how == "shell" else holders, line + offset - 1, deadline,
                      depth + 1)
    return found


def matching(words: list[str], at: int, variables: dict[str, str], holders: list[str],
             deadline: float) -> tuple[str, str] | None:
    """The pattern of the pgrep or pkill words[at], and the first of
    `holders` it matches; None where it has no -f pattern or matches none."""
    pattern, flags = pattern_of(words, at + 1)
    if pattern is None or "f" not in flags or flags & {"A", "x"}:
        return None
    pattern = expanded(pattern, variables)
    holder = next((holder for holder in holders if searched(pattern, holder, "i" in flags, deadline)), None)
    return (pattern, holder) if holder is not None else None


def found_in(text: str, run_as_given: bool = True, seconds: float = CHECK_SECONDS) -> list[Found]:
    """Each pgrep or pkill -f in `text` whose pattern matches a command line
    holding it: `text` itself where `run_as_given`, and every command line it
    runs; its regular expressions given `seconds` in all."""
    return walk(text, [text] if run_as_given else [], 1, time.monotonic() + seconds)


def walk(text: str, holders: list[str], first_line: int, deadline: float, depth: int = 0) -> list[Found]:
    """The pgreps and pkills -f in `text`, a command line run where each of
    `holders` is a command line, that match one of them; `text` starts on
    line `first_line` of what is checked. Each word is looked at once, each
    simple command's extent and start worked out once (layout); command
    lines in it followed DEPTH deep, past which each pgrep or pkill -f in
    the text left is searched for in that text; stopped WALK_SPARE seconds
    past the `deadline` of the regular expressions."""
    if not MENTIONED.search(text) and not ("$'" in text and MENTIONED.search(joined(text))):
        return []   # but a $'...' may spell it: $'\x70grep'
    text = shortened(text)
    if depth > DEPTH:
        return too_deep(text, first_line, deadline)
    plain, docs = unheredoc(text)
    lexed = tokens(joined(plain))
    words = lexed.words
    places = layout(words)
    variables = assignments(words, places.starts)
    found: list[Found] = []
    done, cut = 0, -1

    def line_of(index: int) -> int:
        return first_line + lexed.lines[index] - 1
    for at, word in enumerate(words):
        if not at % 1024 and time.monotonic() > deadline + WALK_SPARE:
            break
        # words[cut + 1:at]: the command so far, up to this word.
        if at < done:
            cut = at if cuts(word) else cut
            continue
        here = line_of(at)
        if word == "<<<" and at + 1 < len(words) and not separator(words[at + 1]):
            # A here-string: what the command it is fed to reads.
            where = reader(words[cut + 1:at])
            if where:
                found += walk(words[at + 1], holders if where == "local" else [], line_of(at + 1), deadline,
                              depth + 1)
                done = at + 2 if where == "local" else done
        elif word in ("|", "|&") and MENTIONED.search(" ".join(words[cut + 1:at])):
            # A pipe into a shell: what the command before it writes.
            where = reader(words[at + 1:places.cut_after[at + 1] if at + 1 < len(words) else at + 1])
            written = output_of(words[cut + 1:at]) if where else None
            if written:
                found += walk(written, holders if where == "local" else [], here, deadline, depth + 1)
        if separator(word):
            cut = at if cuts(word) else cut
            continue
        if name_of(word) in PROGRAMS and places.starts[at]:
            if hit := matching(words, at, variables, holders, deadline):
                found.append(Found(name_of(word), *hit, here))
        elif run := runs(words, at, places):
            command, begin, done, where = run
            if where == "python":
                found += python_found(command, [*holders, command], line_of(begin), deadline, depth)
            else:
                inner = {"remote": [command], "own": [*holders, command], "same": holders}[where]
                found += walk(command, inner, line_of(begin), deadline, depth + 1)
        elif not lexed.literal[at] and MENTIONED.search(word):
            # Quoted text is data, but for the $(...) in it, which the shell
            # holding it runs.
            for inner, line in substitutions(word):
                found += walk(inner, holders, here + line - 1, deadline, depth + 1)
    for doc in docs:
        if not MENTIONED.search(doc.body):
            continue
        where = fed_to(doc.owner)
        if where is None and copies_input(doc.owner):
            where = piped_to(doc.tail)
        line = first_line + doc.line_no - 1
        if where == "local":
            found += walk(doc.body, holders, line, deadline, depth + 1)
        elif where == "remote":
            found += walk(doc.body, [], line, deadline, depth + 1)
        if where != "local" and doc.expanded:
            for inner, offset in substitutions(doc.body):
                found += walk(inner, holders, line + offset - 1, deadline, depth + 1)
    if lexed.unclosed:
        for each in found:
            each.unclosed = True
    return found


def too_deep(text: str, first_line: int, deadline: float) -> list[Found]:
    """Each pgrep or pkill -f anywhere in `text`, a command line nested
    deeper than DEPTH, whose pattern is found in `text` itself: its words
    split at every space, quote and separator, however deep it is quoted."""
    line_of = line_numbers(text)
    found = []
    for match in MENTIONED.finditer(text):
        words = [match.group()] + re.split(r"[\s'\"`;&|()\\]+", text[match.end():match.end() + 4096].strip())
        if hit := matching(words, 0, {}, [text], deadline):
            found.append(Found(match.group(), *hit, first_line + line_of(match.start()) - 1))
    return found


def advice(found: Found) -> str:
    return (f"{found.program} -f {shlex.quote(found.pattern)} matches the command line of the shell running "
            f"it, so it finds itself: a wait on it never ends, a kill takes out its own shell. Wait with "
            f"tools/repo/wait_until.py instead (gone --pid, gone --match, line, exists), or write the "
            f"pattern so its own text cannot match it - the bracket trick, as {shlex.quote(bracketed(found.pattern))} "
            f"- where nothing else in the command line holds what it matches."
            + (" (The command has a quote it never closes, so the shell would run none of it from that quote "
               "on: it was read as if closed.)" if found.unclosed else ""))


def bracketed(pattern: str) -> str:
    """`pattern` with its first letter in brackets: the same matches, but
    not its own text."""
    return re.sub(r"(?<!\\)[A-Za-z0-9]", lambda letter: f"[{letter.group()}]", pattern, count=1)


def check_file(path: Path, name: str) -> list[str]:
    text = path.read_text(encoding="utf-8", errors="replace")
    if path.suffix == ".py":
        # The script's own process is `python3 FILE`, holding none of it.
        found = python_found(text, [], 1, time.monotonic() + CHECK_SECONDS, 0)
    else:
        found = found_in(text, run_as_given=False)
    return [f"{name}:{each.line_no}: {advice(each)}" for each in found]


def main(argv: list[str]) -> int:
    if not argv:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    said = []
    for name in argv:
        if Path(name).as_posix() in EXAMPLES:
            continue
        said += check_file(Path(name), name)
    print("\n".join(said), end="\n" if said else "")
    return 1 if said else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

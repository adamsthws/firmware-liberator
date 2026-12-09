#!/usr/bin/env python3
"""A tree of this repository on another machine, for running its suites there:
sent from a branch here, its own devices and saved starts made once, a
command run in it on emulator instances no other suite there holds, its
results brought back, and the tree removed - never another's tree borrowed,
nor the only good copy of a device's backup lost.

    tools/repo/remote_tree.py HOST send NAME [REF]
    tools/repo/remote_tree.py HOST devices NAME --from DIR MAC...
    tools/repo/remote_tree.py HOST prep NAME espressif|beken|esp8266 [--device MAC|KEY] [--first-instance N] [--again]
    tools/repo/remote_tree.py HOST run NAME [--emulators N --family F] [--detach] -- COMMAND...
    tools/repo/remote_tree.py HOST stop NAME
    tools/repo/remote_tree.py HOST fetch NAME
    tools/repo/remote_tree.py HOST remove NAME [--no-fetch]

HOST is as ssh takes it, from your own ssh config or --ssh-config FILE. The
trees are in ~/autoflash-trees/ there, beside one repository of their own
(.repo.git) that each send adds to: a send bundles only what that repository
lacks. Each send makes the tree REF's exactly, whatever one cut off part way
left: a tree that is no whole checkout is made anew, unless it holds
captures/ or a device's backup, when send says to remove it first. A send
makes the tree's .venv with tools/repo/setup-dev, again only when that or
requirements/ changed, or it was left unfinished: python3 there needs its
venv module.

`devices` copies the named devices' folders from DIR, a captures/devices
folder on that machine, into the tree's, each backup's files as hard links:
the backup is not copied twice nor ever written, and removing the tree
leaves it where it was. `prep` makes the family's fault-suite starting
devices for each device, those not ready only (every one after --again: the
suite's `starts`, which `prep-update`'s are part of), on the first free emulator
instance or N, where others are kept clear of. `run` starts COMMAND in the tree, `{first}` in it
the first of N free emulator instances (emulator_instances), and waits for
it unless --detach; its output is in ~/autoflash-trees/NAME.runs/ there.
`stop` ends what `run` started there: TERM to its process group (the command
and what it runs there; a batch passes it on to its runs' own groups), then
KILL to what is left of its whole session after a minute. Docker's containers
are not in it: stop ends no emulator itself. A command that
starts some ends them when it is told TERM, or they are left, to stop by their
exact names. Never `docker stop` a batch's emulators under it.

`fetch` copies back to captures/emulation/kept/HOST-NAME/ (scenario_times.KEPT),
in the main checkout's captures/ when run from a linked worktree, what the
runs left worth keeping, laid out as the tree's captures/emulation/ (FETCHED:
the suites' results and logs, each emulator's own logs and the tool's runs in
it), and the commands' output beside it in runs/; not the backups, images and
saved starts the next prep makes again. `remove` fetches first (--no-fetch
for a tree with nothing worth keeping), then deletes the tree and its ref,
and moves what was fetched to HOST-NAME-<when removed>/. Backups the emulators
made (captures/emulation/, test copies) are deleted with it, copied nowhere.
So is a real device's backup there - one of a device neither emulated nor a
test copy (device.json's test_copy_of), wherever it is in the tree (BACKUPS):
a duplicate made for testing, whose original is this computer's
captures/devices/<mac>/ (AGENTS.md). But first, before anything is fetched or
deleted, each such backup's files are checked against that original's, by
their SHA-256 (unmatched): where the original is missing or differs, the copy
there may be the only good one, and the removal stops, naming what is
missing. Only a machine other than this one is ever touched (Remote): nothing
here deletes on this one."""

from __future__ import annotations

import argparse
import hashlib
import os
import shlex
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from tools.autoflash import kinds, records  # noqa: E402
from tools.beken.emulator import folders  # noqa: E402
from tools.repo import emulator_instances, main_checkout, process_group, scenario_times  # noqa: E402

# Where the trees are kept on the other machine, apart from anything else
# there: one folder each, a repository they all fetch into, and each tree's
# runs' output beside it.
TREES = "autoflash-trees"
REPO = f"{TREES}/.repo.git"

# Each family's fault-suite making of a device's saved starts (`starts`), with
# its first instance: what a batch there starts from, all of a device's made
# where not ready, which `prep-update`'s are too. The Espressif suite's on the
# stub, needing no eWeLink account, of the device by its MAC; the Beken suite has
# no account to need, and runs the device by its kind's key, the S61 from its
# public dump unless another is given, any other from the flash
# tools/repo/emulator_check.py rebuilds for it there (BEKEN_REBUILT). The
# ESP8266 suite's by its kind's key too, the S20 unless another is given, its
# test flash built from published files.
PREP = {
    "espressif": "tools/espressif/emulator/fault_suite.py --device {device} --stub-cloud "
                 "--first-instance {first} starts{again}",
    "beken": "AUTOFLASH_BEKEN_EMU_FLASH_DEVICE={device} {flash}"
             "tools/beken/emulator/fault_suite.py starts --first-instance {first}{again}",
    "esp8266": "AUTOFLASH_ESP8266_EMU_FLASH_DEVICE={device} "
               "tools/espressif/emulator/esp8266/fault_suite.py starts --first-instance {first}{again}",
}
ESP8266_DEVICE = kinds.SONOFF_S20
BEKEN_PUBLIC_DUMP = kinds.SONOFF_S61
BEKEN_REBUILT = f"{folders.REBUILT.relative_to(folders.ROOT)}/{{device}}.bin"
# How many emulators each prep runs at once.
PREP_EMULATORS = {"espressif": 1, "beken": 1, "esp8266": 1}


def prep_command(family: str, device: str, first: int, again: bool = False) -> str:
    """The making of `family`'s `device`'s saved starts on instances from `first` (PREP)."""
    flash = "" if device == BEKEN_PUBLIC_DUMP.key else f"AUTOFLASH_BEKEN_EMU_FLASH={BEKEN_REBUILT.format(device=device)} "
    return PREP[family].format(device=device, first=first, flash=flash, again=" --again" if again else "")


# What a fetch brings back of the tree's captures/emulation/, laid out as it
# is there (rsync's filter, the first rule a path matches deciding): every
# suite's results and logs, the emulator check's and the attended suite's,
# and of each emulator's state its own logs (serial, stub, router), what the
# API beside it kept, and its computer's captures/, which hold the tool's
# runs (run.log, events.jsonl, outcomes.jsonl) and screens. Never a backup, a
# firmware image or a key, nor anything the next prep or check makes again:
# a device's flash, a computer's copy of the checkout, the saved starts, the
# earlier releases' trees, the public dumps, the build caches and the copies
# fetched before (KEPT).
FETCHED = (
    *(f"--exclude={name}" for name in ("sonoff-backup/", "*.bin", "*.rbl", "*.elf", "*.fota", "*.ota", "*.tar",
                                        "*.key", "__pycache__/", "esphome-build/", "firmware-build/",
                                        "openbeken-build/", "public-copies/")),
    *(f"--exclude=/{name}/" for name in (scenario_times.KEPT, "saved*", "legacy", "public-dumps", "cache",
                                         "stub-cloud*", "beken/saved", "beken/legacy", "beken/firmwares",
                                         "beken/rebuilt", "esp8266/saved", "esp8266/stub-cloud",
                                         "esp8266/firmwares")),
    *(rule for state in ("/state*", "/beken/state*", "/esp8266/state*")
      for rule in (f"--include={state}/work/captures/***", f"--exclude={state}/work/*")),
)

# Run there: which of tree $1's folders a fetch copies from are there.
FETCHABLE = 'for d in "$1/captures/emulation" "$1.runs"; do [ -d "$d" ] && echo "$d"; done; :'


def tree(name: str) -> str:
    """NAME's folder on the other machine, refused where it would be anything
    but one folder under TREES."""
    if not name or name.startswith((".", "-")) or "/" in name or name != name.strip():
        raise SystemExit(f"{name!r} is not a tree's name: one word, as a folder name")
    return f"{TREES}/{name}"


def probes(commits: list[str]) -> list[str]:
    """The commits of a branch's history (newest first) to ask the other
    machine about: the newest, then ever further back, so few are asked
    and the newest it has is found near enough."""
    picked, step = [], 1
    index = 0
    while index < len(commits):
        picked.append(commits[index])
        index += step
        step *= 2
    if commits and commits[-1] not in picked:
        picked.append(commits[-1])
    return picked


def bundle_range(ref: str, probed: list[str], present: set[str]) -> list[str]:
    """What to bundle of `ref` (a ref's name: a bundle carries refs, not
    commits alone): from the newest probed commit the other machine has,
    else the whole of it. Never from `ref`'s own commit, the first probed: a
    bundle of no commit holds no ref."""
    for commit in probed[1:]:
        if commit in present:
            return [f"{commit}..{ref}"]
    return [ref]


def first_instance(command: list[str], first: int | None) -> list[str]:
    """COMMAND with {first} replaced by the first instance, refused where it
    names {first} with none chosen (--emulators)."""
    if first is None:
        if any("{first}" in word for word in command):
            raise SystemExit("the command names {first}: give --emulators N (and --family) to choose them")
        return command
    return [word.replace("{first}", str(first)) for word in command]


# Run there in a tree: the first of N instances of a family free of every
# running emulator and every suite's claim (emulator_instances), from
# emulator_instances.FIRST_SHARED on.
FREE = ("import sys; from tools.repo import emulator_instances as e; "
        "f, n = sys.argv[1], int(sys.argv[2]); "
        "print(e.first_free(e.running(f) | e.claimed_elsewhere(f), n, e.FIRST_SHARED) or '')")

# Run there in tree $1: its .venv made as a contributor makes theirs
# (tools/repo/setup-dev, CONTRIBUTING.md "Setting up"), which the Espressif
# emulator and the linters run from. Made again only when what it is made
# from changed since; pip's own cache there keeps the wheels between trees.
# Prints what it did; setup-dev's output goes to stderr, shown if it fails:
# where its Python has no venv module (python3-venv on Debian and Ubuntu),
# venv's own message says what to install.
VENV = r"""set -eu
cd "$1"
[ -x tools/repo/setup-dev ] || { echo "no .venv (no tools/repo/setup-dev at this commit)"; exit 0; }
made=$(cat tools/repo/setup-dev requirements/*.txt | cksum)
[ "$(cat .venv/.made-from 2>/dev/null)" = "$made" ] && { echo ".venv as it was"; exit 0; }
# One never finished (.made-from is written last) may lack its pip, which
# setup-dev, finding its python, would not make again.
[ -f .venv/.made-from ] || rm -rf .venv
tools/repo/setup-dev >&2
printf '%s\n' "$made" > .venv/.made-from
echo ".venv made"
"""


# Run there: tree $1 checked out at commit $2, made a clone of the trees'
# repository where it is none. The clone is made beside it and moved into
# place whole, so that a send cut off while cloning leaves no half of one
# where the tree is. A tree that is no whole checkout anyway - its .git
# missing or not its own, or lacking the commit, left so by a send from
# before or by hand - is made anew, but only where it holds nothing a send
# did not put there: one with captures/ or a device's backup (sonoff-backup,
# as REMOVE finds them) is left as it is, and remove ($3 the host, for what
# it says) told of, which keeps such a backup. The checkout is forced: what a
# checkout cut off part way wrote is put right, as is a tracked file edited
# in the tree.
CHECKOUT = r"""set -eu
tree=$1 commit=$2 repo=${1%/*}/.repo.git new=${1%/*}/.${1##*/}.new
whole() {
    [ "$(git -C "$tree" rev-parse --git-dir 2>/dev/null)" = .git ] &&
        git -C "$tree" remote get-url origin >/dev/null 2>&1 &&
        git -C "$tree" cat-file -e "$commit^{commit}" 2>/dev/null
}
if ! whole; then
    if [ -e "$tree" ]; then
        if [ -e "$tree/captures" ] || find "$tree" -name sonoff-backup | grep -q .; then
            echo "$tree is no whole git checkout, and holds captures/ or a device's backup: remove it" \
                 "(tools/repo/remote_tree.py $3 remove ${tree##*/}), which first checks this computer holds" \
                 "the original of any real device's backup in it, then send again" >&2
            exit 1
        fi
        echo "$tree was no whole git checkout: made anew"
        rm -rf "$tree"
    fi
    rm -rf "$new"
    git clone -q --shared --no-checkout "$repo" "$new"
    mv "$new" "$tree"
fi
git -C "$tree" fetch -q origin "+refs/tags/*:refs/tags/*"
git -C "$tree" checkout -q -f --detach "$commit"
"""

# Shell, for the scripts below: starttime PID, the start time of process PID
# (field 22 of /proc/PID/stat, counted from where the command's name ends: it
# may hold spaces); and running LOG, whether the command whose log is LOG is
# still running - any process of its session (START) alive, the process groups
# a batch runs its runs as (process_group) included, and, where its leader is
# still there, the leader the one that started (its start time kept in
# LOG.start; a live leader with none kept counts as the command's): a pid left
# by a command that is gone may be another process's now, after a reboot or as
# pids come round. Members of the session that outlive the leader are the
# command's still, as a pid in use as a session is never given to another
# process. A zombie leader (its parent not yet reaped it) keeps its session
# running until it is. Needs /proc, as the machines the suites run on have, and
# pgrep (START refuses a machine without it); a pgrep that fails is said, and
# ends the script.
RUNNING = r"""starttime() { sed 's/.*) //' "/proc/$1/stat" 2>/dev/null | cut -d' ' -f20; }
running() {
    leader=$(cat "$1.pid" 2>/dev/null) && [ -n "$leader" ] || return 1
    if [ -d "/proc/$leader" ] && [ -s "$1.start" ]; then
        [ "$(starttime "$leader")" = "$(cat "$1.start")" ] || return 1
    fi
    if [ ! -s "$1.start" ] && kill -s 0 "$leader" 2>/dev/null; then return 0; fi   # no start time kept: the pid alone
    pgrep -s "$leader" >/dev/null && return 0
    [ $? -eq 1 ] || { echo "pgrep failed: whether session $leader runs is not known" >&2; exit 2; }
    return 1
}
"""


# Run there: tree $1 deleted, and its ref in the repository the trees share.
# The ref gone, its commits are left to git gc, run when enough has gathered
# (--auto), as git itself would. Fails where anything is left.
REMOVE = "set -u\n" + RUNNING + r"""tree=$1 repo=${1%/*}/.repo.git
rm -rf "${tree%/*}/.${tree##*/}.new"  # a clone a send was cut off making (CHECKOUT)
unref() {
    [ -d "$repo" ] || return 0
    git -C "$repo" update-ref -d "refs/trees/${tree##*/}" 2>/dev/null || :
    git -C "$repo" gc --auto --quiet 2>/dev/null || :
}
[ -d "$tree" ] || { echo "no $tree"; unref; exit 0; }
for pid in "$tree".runs/*.pid; do
    if [ -f "$pid" ] && running "${pid%.pid}"; then
        echo "$tree is still running $(cat "$pid") (${pid%.pid}): stop it first" >&2; exit 1
    fi
done
# A command START began and could not record (it wrote no pid in time): left running, unknown.
for command in "$tree".runs/*.command; do
    if [ -f "$command" ] && [ ! -s "${command%.command}.pid" ]; then
        echo "$tree: ${command%.command} was started and recorded no pid: find what it left, and delete $command" \
            "(it may still have started) to clear this, then remove again" >&2
        exit 1
    fi
done
find "$tree" -xdev \( -type f -o -type l \) -delete 2>/dev/null
find "$tree" -xdev -depth -type d -empty -delete 2>/dev/null
rm -rf "$tree.runs"
left=$(find "$tree" ! -type d 2>/dev/null | wc -l)
unref
if [ "$left" -gt 0 ]; then
    echo "$tree: $left files could not be deleted:" >&2; find "$tree" ! -type d | head -n 5 >&2; exit 1
fi
echo "$tree removed"
"""


# Run there: the files of the sonoff-backup* and partial-backup* folders of
# tree $1 that belong to a real device, a line each: its folder, its SHA-256
# and its path in the folder, tab-separated. All but those in an emulator's
# own folders (captures/emulation/: the backups the tool takes there are of
# the device the emulator runs, saved starts too) and those of the test
# devices the emulator's tooling makes from public dumps or as copies
# (device.json's test_copy_of: public_dump.py, copy_device.py).
BACKUPS = r"""set -u
tree=$1
[ -d "$tree" ] || exit 0
sha() { sha256sum 2>/dev/null || shasum -a 256; }
find "$tree" -xdev -type d \( -name 'sonoff-backup*' -o -name 'partial-backup*' \) \
        ! -path "$tree/captures/emulation/*" 2>/dev/null |
while IFS= read -r folder; do
    grep -qs '"test_copy_of": *"[^"]' "${folder%/*}/device.json" && continue
    find "$folder" -type f | while IFS= read -r file; do
        printf '%s\t%s\t%s\n' "$folder" "$(sha < "$file" | cut -d' ' -f1)" "${file#"$folder"/}"
    done
done
"""


def original(folder: str) -> Path | None:
    """The original on this computer of the real device's backup in `folder`
    there: captures/devices/<mac>/sonoff-backup (or partial-backup), the
    device's MAC being the folder's parent's name. None where it names no
    device."""
    there = Path(folder)
    if not records.MAC_RE.match(there.parent.name):
        return None
    kind = records.PARTIAL if there.name.startswith(records.PARTIAL) else records.BACKUP
    return captures() / "devices" / records.folder_name(there.parent.name) / kind


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def unmatched(listing: str) -> tuple[list[str], int]:
    """What BACKUPS listed there that this computer's originals do not hold
    byte for byte, a line each; and how many backup folders were listed."""
    folders: dict[str, list[tuple[str, str]]] = {}
    for line in listing.splitlines():
        if line:
            folder, digest, name = line.split("\t", 2)
            folders.setdefault(folder, []).append((name, digest))
    missing = []
    for folder, files in folders.items():
        here = original(folder)
        if here is None:
            missing.append(f"{folder}: in no device's folder, so with no original here to match")
            continue
        for name, digest in files:
            path = here / name
            if not path.is_file():
                missing.append(f"{folder}/{name}: no {path} here")
            elif sha256(path) != digest:
                missing.append(f"{folder}/{name}: {path} here differs")
    return missing, len(folders)


# Run there: device $3's folder from $1, a captures/devices folder, copied
# into tree $2's; its backup's files hard links, so neither copied twice nor
# written, and kept where they were when the tree goes. One already there is
# left as it is.
DEVICES = r"""set -eu
src=$(cd "$1/$3" 2>/dev/null && pwd) || { echo "no $1/$3" >&2; exit 1; }
dst=$HOME/$2/captures/devices/$3
[ -e "$dst" ] && { echo "$dst already there: left as it is"; exit 0; }
mkdir -p "$dst"
rsync -a --exclude=/sonoff-backup "$src/" "$dst/"
[ -d "$src/sonoff-backup" ] && cp -al "$src/sonoff-backup" "$dst/sonoff-backup"
echo "$dst from $src (backup linked)"
"""


# Run there: command $2 started in tree $1, apart from the ssh connection;
# prints its log's path, with the command, its pid, its start time and its
# exit status beside it. It runs as a session of its own: setsid makes the
# shell that runs it a session (and process group) leader whatever it was
# started from, so the $$ it writes to the pid file is its session's and its
# group's id, which STOP signals, where a signal to the shell that started it
# would leave the command running. The log
# is named for when it started and by this shell's pid, as two runs started in
# the same second (a prep of each family, say) must not write one log, nor
# read each other's exit.
START = r"""set -eu
# Without setsid the command would share this shell's session, which stop
# could not end without ending the shell; without pgrep and pkill, stop and run
# could not find or end what is left of it: refused here, before anything is started.
for tool in setsid pgrep pkill; do
    command -v "$tool" >/dev/null 2>&1 || {
        echo "$tool is not installed here: a command cannot be started as a session of its own" \
            "that stop finds and ends. Install it (util-linux has setsid, procps pgrep and pkill)," \
            "or run the command on a machine that has it" >&2
        exit 1
    }
done
cd "$1"; runs=$HOME/$1.runs; mkdir -p "$runs"
log=$runs/$(date +%Y%m%dT%H%M%S)-$$.log
printf '%s\n' "$2" > "$log.command"
export PYTHONUNBUFFERED=1  # the log followed as it is written
# The start time first, then the pid, which says the command is under way.
setsid nohup sh -c "sed 's/.*) //' /proc/\$\$/stat | cut -d' ' -f20 > '$log.start'; \
echo \$\$ > '$log.pid'; $2; echo \$? > '$log.exit'" > "$log" 2>&1 < /dev/null &
for _ in $(seq 100); do [ -s "$log.pid" ] && break; sleep 0.1; done
[ -s "$log.pid" ] || {
    echo "the command wrote no pid in 10 seconds: it may still start, and stop cannot end it, which" \
        "knows a command by its pid: find it with ps and end it yourself, then delete $log.command" >&2
    exit 1
}
echo "$log"
"""


# Run there: every command started in tree $1 and still running ended - TERM
# to its process group (the command and what it runs there: a batch passes it on
# to the groups of its own its runs are, batch_workers), then, all waiting
# together for up to $2 seconds, KILL to what is left of its whole session (those
# groups too, where the batch did not stop them: killed, say), and KILL_WAIT
# seconds for it to go (process_group's policy) - and nothing else touched. A command ended has its exit written (143 after TERM, 137 after
# KILL) where it wrote none, so that `run` waiting for it returns; so has one
# whose session a member survived KILL (LOG.survivor marks it, which WAIT gives up
# at). Fails, saying which, where a session is left.
STOP = "set -u\n" + RUNNING + r"""runs=$HOME/$1.runs; left=0; live=""
for pidfile in "$runs"/*.pid; do
    [ -f "$pidfile" ] || continue
    log=${pidfile%.pid}; running "$log" || continue
    echo "stopping $log (group $(cat "$pidfile"))"
    kill -s TERM -- "-$(cat "$pidfile")" 2>/dev/null || :
    live="$live $log"
done
for _ in $(seq "$2"); do
    still=""
    for log in $live; do ! running "$log" || still="$still $log"; done
    [ -n "$still" ] || break
    sleep 1
done
for log in $live; do
    code=143
    if running "$log"; then
        pid=$(cat "$log.pid"); code=137
        pkill -KILL -s "$pid" 2>/dev/null || :; sleep """ + str(process_group.KILL_WAIT) + r"""
        # A member that survives KILL (stuck in the kernel) must not keep a `run` waiting for
        # ever: its exit is written all the same, with a mark WAIT gives up at.
        ! running "$log" || { echo "session $pid is still running: its exit is written, and run stops waiting for it" >&2
                              : > "$log.survivor"; left=1; }
    fi
    [ -s "$log.exit" ] || echo "$code" > "$log.exit"
done
exit "$left"
"""

# Run there: `run` waiting for the command whose log is $1: its output shown
# as it is written (once a second), until its session is gone (not only the shell that
# started it: STOP ends the session, and a batch it was running, or a run's
# group the batch left, may outlive its shell), then, for at most 10 seconds, until its exit is written (by the
# command's shell, or by STOP where it ended it). It has no bound of its own,
# by design: `run` is waited for as long as the command runs - and as long as
# any process of its session does, a stray background one (`cmd &`) included -
# unless STOP reported a member surviving KILL, which it gives up at.
WAIT = "set -u\n" + RUNNING + r"""log=$1; shown=0
# What the log holds beyond what was shown, shown, up to the size seen now: the
# whole of it, whatever was written just before the command ended.
show() {
    size=$(wc -c < "$log")
    [ "$size" -gt "$shown" ] || return 0
    tail -c +$((shown + 1)) "$log" | head -c $((size - shown))
    shown=$size
}
while running "$log" && [ ! -e "$log.survivor" ]; do show; sleep 1; done
[ ! -e "$log.survivor" ] || echo "a process of the command's session survived stop's KILL: no longer waited for" >&2
for _ in $(seq 100); do [ -s "$log.exit" ] && break; sleep 0.1; done
show
exit 0
"""

# How many seconds a command ended with TERM has to stop before it is killed: a
# batch's own stop (batch_workers) is within it.
STOP_WAIT = 60
# How many seconds more stop's ssh call is given, for the KILL and the machine's own answer.
STOP_MARGIN = 30

# How many of the last lines a command that failed there printed are shown.
SHOWN = 20


def is_this_machine(host: str) -> bool:
    """Whether `host` (as ssh takes it) names the machine this runs on, by its
    name: localhost, a loopback address, or its own host name."""
    name = host.rpartition("@")[2].strip("[]").lower()
    own = {socket.gethostname().lower(), socket.getfqdn().lower()}
    own |= {each.split(".")[0] for each in own}
    return name in {"", "localhost", "::1", *own} or name.startswith("127.") or name.split(".")[0] in own


class Remote:
    """Another machine, reached by ssh: the only place anything here is ever
    deleted. This machine - the one the work is done from, and its captures/ -
    is refused, by name here and by what the machine answers as in remove()."""

    def __init__(self, host: str, config: str | None):
        if is_this_machine(host):
            raise SystemExit(f"{host} is this machine: trees are removed only on another")
        self.host = host
        self.ssh = ["ssh", *(["-F", config] if config else []), host]
        self.rsh = shlex.join(self.ssh[:-1])

    def run(self, script: str, *args: str, stdin: bytes | None = None, check: bool = True,
            capture: bool = True, doing: str = "", timeout: float | None = None) -> subprocess.CompletedProcess:
        """`script` run by sh in the home folder there, with `args` as $1...
        (`stdin` given, it reads that instead of the script's text). Where it
        fails (`check`), the end of what it printed is shown, and what it was
        `doing`. With a `timeout`, a machine that does not answer in time is
        an error saying so: what ran there is then not known to have ended."""
        command = f"sh -c {shlex.quote(script)} - {shlex.join(args)}" if args else f"sh -c {shlex.quote(script)}"
        try:
            done = subprocess.run([*self.ssh, command], input=stdin, capture_output=capture, check=False,
                                  timeout=timeout)
        except subprocess.TimeoutExpired:
            raise SystemExit(f"{self.host}: {doing + ': ' if doing else ''}no answer in {timeout:g} s; what it "
                             "was doing there may still be going on") from None
        if check and done.returncode:
            for said in (done.stdout, done.stderr):
                lines = (said or b"").decode(errors="replace").splitlines()
                sys.stderr.write("".join(f"{line}\n" for line in lines[-SHOWN:]))
            raise SystemExit(f"{self.host}: {doing + ': ' if doing else ''}failed ({done.returncode})")
        return done

    def text(self, script: str, *args: str, doing: str = "", timeout: float | None = None) -> str:
        return self.run(script, *args, doing=doing, timeout=timeout).stdout.decode()


def git(*args: str) -> str:
    return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True, check=True).stdout


def send(remote: Remote, name: str, ref: str) -> None:
    where = tree(name)
    commit = git("rev-parse", "--verify", f"{ref}^{{commit}}").strip()
    # The trees' repository made again where a send was cut off making it.
    remote.run(f'mkdir -p {TREES} && {{ [ "$(git -C {REPO} rev-parse --is-bare-repository 2>/dev/null)" = true ] '
               f'|| git init -q --bare {REPO}; }}', doing="making the trees' repository")
    probed = probes(git("rev-list", "--first-parent", "--max-count=4096", commit).split())
    have = remote.text(f'for c in "$@"; do git -C {REPO} cat-file -e "$c^{{commit}}" 2>/dev/null && echo "$c" || :; done',
                       *probed, doing="asking which commits it has")
    # The tags too: a suite's prep-update builds the release before from its
    # tag (git archive), in either family.
    bundle = subprocess.run(["git", "bundle", "create", "-", *bundle_range(ref, probed, set(have.split())), "--tags"],
                            cwd=ROOT, capture_output=True, check=True).stdout
    remote.run(f'cat > {TREES}/.incoming.bundle && git -C {REPO} fetch -q "$HOME/{TREES}/.incoming.bundle" '
               f'"+{ref}:refs/trees/{name}" "+refs/tags/*:refs/tags/*" && rm -f {TREES}/.incoming.bundle', stdin=bundle,
               doing="fetching what was sent")
    # A bundle leaves out a lightweight tag (each release's) on a commit the
    # other machine had already: each is set there by hand.
    tags = git("for-each-ref", "--format=%(objectname) %(refname)", "refs/tags/")
    remote.run(f'while read -r sha ref; do git -C {REPO} cat-file -e "$sha" 2>/dev/null '
               f'&& git -C {REPO} update-ref "$ref" "$sha" || :; done', stdin=tags.encode(), doing="setting the tags")
    made = remote.text(CHECKOUT, where, commit, remote.host, doing=f"checking out ~/{where}").strip()
    if made:
        print(made)
    venv = remote.text(VENV, where, doing="making its .venv").strip()
    print(f"{remote.host}:~/{where} at {commit[:12]} ({len(bundle) // 1024} kB sent), {venv}")


def devices(remote: Remote, name: str, source: str, macs: list[str]) -> None:
    """Each device's folder from `source`, copied, its backup linked."""
    where = tree(name)
    for mac in macs:
        folder = mac.lower().replace(":", "-")
        print(remote.text(DEVICES, source.rstrip("/"), where, folder).strip())


def free(remote: Remote, name: str, family: str, count: int) -> int:
    found = remote.text(f'cd {tree(name)} && python3 -c {shlex.quote(FREE)} "$@"', family, str(count)).strip()
    if not found:
        raise SystemExit(f"{remote.host}: no {count} {family} emulator instances in a row free")
    return int(found)


def run(remote: Remote, name: str, line: str, detach: bool) -> int:
    """The shell command `line` started in the tree, apart from this ssh
    connection so that losing it stops nothing; waited for, its output
    shown, unless `detach`. Its exit status, or 255 where none was written."""
    started = remote.text(START, tree(name), line).strip()
    print(f"{remote.host}: {line}\n  output: {started}", flush=True)
    if detach:
        return 0
    remote.run(WAIT, started, capture=False, check=False)
    code = remote.text('cat "$1.exit" 2>/dev/null || echo 255', started).strip()
    return int(code) if code.isdigit() else 255


def stop(remote: Remote, name: str) -> None:
    """Every command run started in the tree ended, whole (STOP)."""
    print(remote.text(STOP, tree(name), str(STOP_WAIT), doing=f"stopping the commands of {name}",
                      timeout=STOP_WAIT + STOP_MARGIN).strip()
          or f"{remote.host}: nothing of {name} running")


def captures() -> Path:
    """This computer's captures/: the main checkout's, also from a linked
    worktree, whose own goes when the worktree does; AUTOFLASH_CAPTURES's
    where that is set, as records has it."""
    if os.environ.get("AUTOFLASH_CAPTURES"):
        return records.CAPTURES
    base = main_checkout.main_checkout(ROOT)
    return records.CAPTURES if base is None else base / "captures"


def kept(host: str, name: str) -> Path:
    """Where a fetch of HOST's tree NAME puts what it brings back."""
    return captures() / "emulation" / scenario_times.KEPT / f"{host}-{name}"


def fetch(remote: Remote, name: str) -> Path | None:
    """What the tree's runs left that is worth keeping (FETCHED), and its
    commands' output, copied here; None where it has nothing of either."""
    where = tree(name)
    there = remote.text(FETCHABLE, where).split()
    if not there:
        print(f"{remote.host}:~/{where}: nothing to fetch")
        return None
    folder = kept(remote.host, name)
    folder.mkdir(parents=True, exist_ok=True)
    rsync = ["rsync", "-az", "-e", remote.rsh, "--prune-empty-dirs"]
    if f"{where}/captures/emulation" in there:
        subprocess.run([*rsync, *FETCHED, f"{remote.host}:{where}/captures/emulation/", f"{folder}/"], check=True)
    if f"{where}.runs" in there:
        subprocess.run([*rsync, f"{remote.host}:{where}.runs/", f"{folder}/runs/"], check=True)
    if not any(folder.iterdir()):
        folder.rmdir()
        print(f"{remote.host}:~/{where}: nothing worth keeping")
        return None
    print(f"results in {folder}")
    return folder


def remove(remote: Remote, name: str, fetch_first: bool) -> None:
    """The tree fetched (unless not `fetch_first`), then deleted there, its
    ref too; what was fetched of it moved to a folder named for when it was
    removed, so that a tree of the same name later starts a folder of its own."""
    if remote.text("hostname").strip().lower() == socket.gethostname().lower():
        raise SystemExit(f"{remote.host} answers as this machine: trees are removed only on another")
    listing = remote.text(BACKUPS, tree(name), doing="looking for a real device's backup")
    missing, copies = unmatched(listing)
    if missing:
        listed = "".join(f"\n  {remote.host}:{line}" for line in missing)
        raise SystemExit(f"{remote.host}:~/{tree(name)} holds a real device's backup whose original is not here "
                         f"as it is there, so it may be the only good copy:{listed}\n"
                         f"copy it home (rsync) and file it as {captures()}/devices/<mac>/, or delete it "
                         "yourself, then remove again: nothing was fetched or deleted")
    if copies:
        print(f"{copies} real device's backup{'s' if copies != 1 else ''} there, each a copy of the original here: "
              "deleted with the tree")
    if fetch_first:
        fetch(remote, name)
    when = time.strftime("%Y%m%dT%H%M%S")
    print(remote.text(REMOVE, tree(name)).strip())
    folder = kept(remote.host, name)
    if folder.is_dir():
        done = folder.with_name(f"{folder.name}-{when}")
        folder.rename(done)
        print(f"what was fetched of it is in {done}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--ssh-config", help="an ssh config file to read HOST from (default: your own)")
    parser.add_argument("host")
    commands = parser.add_subparsers(dest="command", required=True)
    one = commands.add_parser("send", help="the tree made or moved to REF")
    one.add_argument("name")
    one.add_argument("ref", nargs="?", default="HEAD")
    one = commands.add_parser("devices", help="devices' folders copied in, their backups linked")
    one.add_argument("name")
    one.add_argument("--from", dest="source", required=True, help="a captures/devices folder there")
    one.add_argument("macs", nargs="+")
    one = commands.add_parser("prep", help="the family's saved starts, made where not ready")
    one.add_argument("name")
    one.add_argument("family", choices=sorted(PREP))
    one.add_argument("--device", help="espressif: the device's MAC, in the tree's captures/devices; beken and "
                                      f"esp8266: its kind's key ({BEKEN_PUBLIC_DUMP.key}, {ESP8266_DEVICE.key} by "
                                      "default)")
    one.add_argument("--first-instance", type=int, metavar="N",
                     help="the emulator instance it runs on, not the first free one: clear of those another "
                          "session there uses (the suite refuses one in use)")
    one.add_argument("--again", action="store_true", help="every one made anew, though ready")
    one = commands.add_parser("run", help="a command in the tree")
    one.add_argument("name")
    one.add_argument("--family", choices=sorted(PREP), help="the emulators' family, for {first}")
    one.add_argument("--emulators", type=int, help="how many emulators the command runs, for {first}")
    one.add_argument("--first-instance", type=int, metavar="N",
                     help="what {first} is, not the first free instance from "
                          f"{emulator_instances.FIRST_SHARED} on")
    one.add_argument("--detach", action="store_true", help="started, not waited for")
    one = commands.add_parser("stop", help="the tree's running commands ended: TERM to each one's process "
                                           "group, then KILL to its whole session (Docker's containers are not "
                                           "in it: a command that starts some ends them when told TERM)")
    one.add_argument("name")
    one = commands.add_parser("fetch", help="the results brought back")
    one.add_argument("name")
    one = commands.add_parser("remove", help="the tree fetched, then deleted, unless it holds a real "
                                             "device's backup whose original is not here")
    one.add_argument("name")
    one.add_argument("--no-fetch", dest="fetch", action="store_false",
                     help="not fetched first: a tree whose runs left nothing worth keeping")
    argv = sys.argv[1:] if argv is None else argv
    # run's command is everything after "--", whatever options it takes.
    cmd = argv[argv.index("--") + 1:] if "--" in argv else []
    args = parser.parse_args(argv[:argv.index("--")] if "--" in argv else argv)
    remote = Remote(args.host, args.ssh_config)
    if args.command == "send":
        send(remote, args.name, args.ref)
    elif args.command == "devices":
        devices(remote, args.name, args.source, args.macs)
    elif args.command == "prep":
        if args.family == "espressif" and not args.device:
            parser.error("prep espressif needs --device MAC")
        if args.family == "beken":
            args.device = args.device or BEKEN_PUBLIC_DUMP.key
            if getattr(kinds.find(args.device), "family", None) != "beken":
                parser.error(f"prep beken's --device is a Beken device's kind's key, not {args.device}")
        if args.family == "esp8266":
            args.device = args.device or ESP8266_DEVICE.key
            if getattr(kinds.find(args.device), "family", None) != "esp8266":
                parser.error(f"prep esp8266's --device is an ESP8266 device's kind's key, not {args.device}")
        first = args.first_instance or free(remote, args.name, args.family, PREP_EMULATORS[args.family])
        return run(remote, args.name, prep_command(args.family, args.device, first, args.again), detach=False)
    elif args.command == "run":
        if not cmd:
            parser.error("run needs a command, after --")
        first = None
        if args.emulators:
            if not args.family:
                parser.error("--emulators needs --family")
            first = args.first_instance or free(remote, args.name, args.family, args.emulators)
        elif args.first_instance:
            first = args.first_instance
        command = first_instance(cmd, first)
        return run(remote, args.name, shlex.join(command), args.detach)
    elif args.command == "stop":
        stop(remote, args.name)
    elif args.command == "fetch":
        fetch(remote, args.name)
    elif args.command == "remove":
        remove(remote, args.name, args.fetch)
    return 0


if __name__ == "__main__":
    sys.exit(main())

# Programs pinned to a release

The programs this repository runs that it takes from GitHub releases, each the
one release it pins, the same on every computer:

- [bw (beadwork)](https://github.com/jallum/beadwork), the issue tracker
  ([how it runs here](../beadwork/README.md));
- [jq](https://github.com/jqlang/jq), which bw-peek, the Claude Code plugin
  that draws bw's tickets, runs on bw's output.

Each has the same files here: `<name>.json`, its pin, `<name>.py`, its
installer, and `tools/repo/bin/<name>`, the wrapper that runs it, as a Claude
Code session finds it on its PATH. What the two share is `release.py`: checking
a download and the program in it against the pin, the atomic install, choosing
the newest release `SETTLE_DAYS` old, and moving the pin on.

The wrappers share `program.sh`: where a program is installed (with `.exe` where it
is Windows' program, the rule `release.binary_path` has in Python) and what they
say where it is not.

```sh
python3 tools/repo/pinned/beadwork.py            # install it, unless it is there already
python3 tools/repo/pinned/jq.py --update         # pin the newest release SETTLE_DAYS old, if newer
python3 tools/repo/pinned/jq.py --checklist OLD NEW   # the lines of the pull request moving the pin
```

`tools/repo/setup-dev` installs each. A program goes in the main checkout's
`.venv/<name>/`, a folder of its own, so a linked worktree uses the same one
and putting it on the PATH puts nothing else there. The wrapper runs it, saying
how to install it where it is not there.

A release's files are checked before anything is installed, and a program
already there is kept only where it is the pinned one, by its SHA-256, not by
what it says it is. bw's release is an archive of the program, so its pin holds
the SHA-256 of each archive and of the bw in it. jq's releases are the programs
themselves, one for each system and machine (macOS ones are named `macos`), so
the pin holds the SHA-256 of each file, and that is the program's. Windows on
arm64 first came in jq 1.8.2, so an older release cannot be pinned.

## Moving a pin

Each week the `<name>-update` workflow (beadwork-update.yml at 06:00 UTC on
Mondays, jq-update.yml a quarter of an hour later) calls `pin-update.yml`,
which opens a pull request moving the pin to the newest release out
`SETTLE_DAYS`. The pull request has the installer's `--checklist` lines for a
maintainer to tick off, and each check in `tools/repo/upstream_integration/`
whose fix the release holds ([how](../upstream_integration/README.md)). A
maintainer merges it: never a workflow. A release whose pull request is closed
unmerged is not offered again; reopen the pull request to take it after all.

A pull request moves one program: a bad release of one never holds the other
back.

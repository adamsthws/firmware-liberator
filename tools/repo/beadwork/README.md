# bw, the issue tracker

Work on the project itself - what is planned, under way, or found along the
way - is tracked with [bw (beadwork)](https://github.com/jallum/beadwork),
which keeps its issues in Git, on a branch of their own, `beadwork`, pushed to
this repository like any other. A bug in the tool is reported in GitHub
Issues as before. The branch is public, so an issue or a comment is held to
the same rule as a commit: made-up identifiers only.

This folder holds what runs bw here, beside [`../pinned/`](../pinned/README.md),
which installs it (`beadwork.py`) and pins its release (`beadwork.json`):

- `sync.sh` is `bw sync`, and `no-push/git` the `git` it gives bw;
- `claude_hooks.py` is Claude Code's hooks for bw;
- `rules.py` checks an issue's type and labels against `rules.json`.

## Installing and running it

Install the release `../pinned/beadwork.json` pins, checked against its SHA-256,
into the main checkout's `.venv/beadwork/`:

```sh
python3 tools/repo/pinned/beadwork.py
```

`tools/repo/setup-dev` runs it, and jq's.

Run it as `tools/repo/bin/bw`, which sits in a folder of only the pinned
programs' wrappers (`bw` and `jq`), so it can go on your PATH alone; Claude
Code's sessions get it there from the `SessionStart` hook in
`.claude/settings.json`. It is bw, but for `bw sync`, `bw upgrade` and the
checks in [Writing an issue](#writing-an-issue). `bw sync` runs `sync.sh`
(below), and `bw upgrade` is refused: each week the beadwork-update workflow
opens a pull request moving the pin to the newest release out `SETTLE_DAYS`
(`../pinned/release.py`), whose checks run the sync's and the rules' tests on
it, and once it is merged `pinned/beadwork.py` installs it. The pull
request also lists each check in `tools/repo/upstream_integration/` whose
fix the release holds ([how](../upstream_integration/README.md)). A
release whose pull request is closed unmerged is not offered again; reopen the
pull request to take it after all. `bw upgrade repo`, which moves the issues to
a new layout, is passed on to bw. bw itself opens an issue, labelled
`beadwork-upgrade`, when it sees a newer release: close it once the pull
request is merged.

## Writing an issue

bw itself takes any type and any label. Here `tools/repo/bin/bw` holds each
issue to the lists in `rules.json`, read by `rules.py`:

- `bw create` needs a type, `-t`, from `types`, and at least one label for
  the part of the project the issue is about, from `areas`. Give each label
  with `--label NAME`, as often as needed. bw's own `-l`/`--labels A,B` is
  taken too, as often as given: all the labels go to bw together, each once,
  where bw alone would keep only the last `--labels`.
- A label is one of `areas`, or one of `cross_cutting`, which say what an
  issue is besides. `bw label <id> +NAME` adds one later.
- `bw update -t` changes the type to another from `types`.

Anything else is refused with one line naming what is allowed, and bw is
not run. So is a flag `rules.py` does not list for `bw create` or
`bw update`, and a flag and its value given as one word (`--type=bug`), which
bw does not take either: a flag `rules.py` did not know could take the word
after it and hide a type or label from it. A flag here is a word starting
with `--`, or a dash and one letter (`-x`), which bw would take as a title
where it lists no such short flag. Any other word, `-5 dB gain` say, is a
title, as bw takes it. `tests/repo/test_beadwork_rules.py` tries each flag
`rules.py` lists on the pinned bw, and fails where bw reads one differently. Taking a
label off is never refused. bw makes its own
`beadwork-upgrade` issue without the wrapper, so the lists never touch it.

The priority, `-p`, is not checked; it means:

- **P0**: broken for people now, or it blocks a release;
- **P1**: next;
- **P2**: the default;
- **P3**: some day;
- **P4**: an idea.

And so that whoever picks an issue up knows what to do:

- The title says the outcome. The description ends with "Done when: ...".
- Link the GitHub issue or pull request it comes from, or the check in
  `tools/repo/upstream_integration/` it waits on.
- Work that waits on an upstream release is deferred (`bw defer`), or
  depends on the issue that tracks the release (`bw dep add`).
- A bug someone finds in the tool stays a GitHub issue
  ([Reporting](../../../CONTRIBUTING.md#reporting)).
- Issues are public:
  [made-up identifiers](../../../CONTRIBUTING.md#keeping-private-things-out)
  only.

## How the sync works

bw writes its commits straight into Git's object store, so no Git hook sees
them, and its own sync pushes with `--no-verify`, past the pre-push hook: a
token pasted into an issue would go public unchecked. So
`sync.sh` does not rely on the hook, which a clone may not have: it
runs the leak scan itself on exactly the commits a push would send, then
pushes the commit it scanned, only while the remote's branch is still where
it was when it looked (a commit bw makes meanwhile waits for the next sync).
It syncs with the remote bw would choose (`choose_remote` in the script says
how) and, where the two differ:

- **the remote's is ahead**: moves your branch on to it;
- **yours is ahead**: scans what the remote does not have, then pushes;
- **the remote has none**: scans your branch's whole history, then pushes;
- **both have moved on**: runs bw's own sync to merge the two, or replay your
  changes on the remote's, with a `git` on its PATH that refuses to push
  (`no-push/git`), then scans and pushes the result itself.

One sync runs at a time. One still running keeps its turn, however long, as
each network step it takes gives up rather than waits: a stalled connection is
dropped (the script's `LOW_SPEED_SECONDS` and `CONNECT_SECONDS`), and one in
the background asks for no password or passphrase. Its lock,
`refs/beadwork-sync/lock`, names the process holding it, the computer it runs
on and when it started (a mirror push, `git push --mirror`, carries it too). A
lock left by a sync that crashed is taken over where it names your computer by
the name it has now (`uname -n`). One naming any other is never taken over,
whether another computer sharing the repository holds it or yours under a name
it had before: until it is let go of, syncs in the background do nothing.
`bw sync` waits `LOCK_WAIT` seconds for a lock held, then names its holder and
the command that lets go of it, for where that sync runs no more. A sync that
fails is tried again after `RETRY_AFTER` seconds: the repacking a fetch starts
can take objects from under bw for a moment
([beadwork#149](https://github.com/jallum/beadwork/issues/149)), and a remote
may be out of reach. The git dir's `beadwork-sync.outcome` says how the last
one went; one that failed before its leak scan passed leaves a refusal by the
scan on record there while the commit refused is still on your branch.

After each commit (`.githooks/post-commit`) and each of Claude Code's turns
(the `Stop` hook), a sync starts in the background where your branch has
commits no remote is known to have, so the hook waits for nothing. Run
`bw sync` to sync at once, and to bring in what others pushed. Never run
`.venv/beadwork/bw sync`, bw's own: it pushes unscanned.

The sync relies on bw pushing with the `git` program it finds on its PATH.
`tests/repo/test_beadwork_sync.py` holds bw to that, with a `git` that notes
how bw ran it: it fails, saying so, where bw no longer pushes with it (the
sync could no longer stop bw's push) or pushes without `--no-verify` (bw runs
the hooks itself, and the sync may no longer be needed).

The `leak-scan` workflow also scans the whole `beadwork` branch on GitHub
each day, in case something got there another way.

## When the leak scan refuses a sync

Nothing is pushed, and the sync says where the finding is and what kind.
The hooks do not try the same commit again. The `Stop` hook scans the newest
commits not yet pushed itself (`SCAN_AT_MOST` of them, in
`claude_hooks.py`, so a turn's end waits about two seconds
at most), and reads what the last sync came to: it tells Claude Code of a
finding, or of a refusal whose commit is still on the branch, at the end of
each turn until the finding is out. The finding is in a commit already made,
so changing the issue is not enough. `bw sync` ends its refusal with the
commands for your branch and remote: one listing the changes not yet pushed,
one putting your branch back to the remote's, which drops them all (or, where
the remote has no branch yet, starting yours again with `bw init`). Run them,
then make the changes again without the finding.

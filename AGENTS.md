# For AI assistants working on this repository

[CONTRIBUTING.md](CONTRIBUTING.md) holds the rules for everyone, and
[where things go](CONTRIBUTING.md#where-things-go); follow it. This page adds
only what an assistant needs besides.

## Private things

- **Never read or change `.env`.** **`captures/` is private.**
- **Examples use made-up identifiers**, never a real device's, network's or
  account's: [which](CONTRIBUTING.md#keeping-private-things-out).
- **A device's original Sonoff backup cannot be made again**: the first the
  tool took, filed in `captures/devices/<mac>/sonoff-backup/`, and the copies
  kept to safeguard it (`captures/flash-readout/`, a sealed copy elsewhere):
  never overwrite, move or delete one. Copies made for testing - on test
  machines, in emulators' folders, in `captures/emulation/` - are deleted when
  done, once the original is checked whole: the same SHA-256 as the copy, or
  as the original's recorded checksums.

## Real devices and the emulator

- **Ask before doing anything to a real device**: a conversion is not undone
  by running it again.
- **Wait for a long run with `tools/repo/wait_until.py`**, never a `pgrep -f`
  loop: in a command handed to ssh or a shell its pattern matches that
  shell, so it never ends. The hook in `.claude/settings.json` refuses such a
  command ([more](docs/testing.md#waiting-for-a-run-on-another-machine)).
- **Stop each emulator** (`docker stop`) when a test batch ends, and run no
  more at once than there are cores, counting other sessions', or they fail
  falsely ([more](docs/emulator.md)). Stop only your own, by its exact name
  or PID, never by a pattern: other sessions' runs share the machines.
- **Check each test run's exit status on its own**: never pipe a run into
  another command, which hides it.
- **Each emulator image's tag hashes** (`image.sh tag`)
  `tools/espressif/emulator/`'s `container/`, `patches/`, `emu.Dockerfile` and
  `UPSTREAM`, and `tools/bekensim/`'s `UPSTREAM`, `patches/` and
  `bekensim-emu.Dockerfile` (the ESP8266 and Beken emulators' image): any
  change, a comment included, means a new image everywhere. Change them only for the emulator's sake;
  `tests/repo/test_emulator_images.py` says what else goes with the next.

## Git

- **Commits are signed**, rewritten ones too.
- **Stage only what you changed**, file by file - never `git add -A` or
  `git commit -a`: someone may be editing the same checkout. Never
  `git stash` either: every worktree shares one stash.
- **Work in a worktree of your own** (`git worktree add`) and land on `main`
  with `git merge --ff-only`: other sessions commit in the main checkout.
- **Test each commit in a throwaway `git worktree add --detach`**, from a
  clean shell, never under `git rebase --exec` or with `GIT_DIR`,
  `GIT_WORK_TREE` or `GIT_INDEX_FILE` set: git hands those to the tests, which
  can then write into the real repository
  ([more](docs/testing.md#side-by-side-in-any-order)). If one has, stop and
  say so rather than repairing it.
- **Before rewriting history**, make a backup branch
  (`backup/<branch>-before-<what>-<date>`); afterwards `git diff <old tip>
  <new tip>` is empty unless a change was meant.
- **No attribution** (`Co-Authored-By`, `Generated with`, ...) in a commit,
  pull request or comment.
- **Never push or force-push unasked.** Pushing `main` with a new version in
  `tools/autoflash/__init__.py` is a release. The one push made unasked is
  bw's (`bw sync` and the hooks' syncs), of the `beadwork` branch alone.

## GitHub

- **The repository is `adamsthws/firmware-liberator`**: always pass
  `-R adamsthws/firmware-liberator` to `gh`. Moving it:
  [.github/moving-the-repository.md](.github/moving-the-repository.md).
- **Its settings** are set with `tools/repo/github_settings.py`, never by
  hand. Renaming a job a required check names: `apply`, push, `apply`.
- **A pull request or issue opened in another project** goes into
  `docs/upstream-contributions.md` in the same change, unasked:
  [how](CONTRIBUTING.md#elsewhere).
- **Editing anything already posted** keeps what it replaces: `~~old~~`
  then the new, new parts marked **Added:**, and an **Edit:** note saying
  what changed and why.

## Work tracking: bw

This project tracks its own work with `bw` (beadwork), which persists to git:
plans, progress and decisions survive compaction, session boundaries and
context loss. Bug reports from people using the tool stay in GitHub Issues.

- **Only the session the user talks to uses bw.** It runs `bw prime` before
  starting work (the workflow, what is in progress, and repo hygiene
  warnings), and it alone writes to bw. An agent it starts for one job - a
  plan, a build, a review, a proof - runs no `bw prime` and writes nothing to
  bw: it may read its issue (`bw show <id>`), and it reports back to the
  session that started it, which records what matters.
- **Planned work lives only in bw**: queued work, follow-ups, review findings
  left open, and the plan for an issue (attached to it with `bw attach`), never
  notes or scratch files.
- **Where `bw prime` says otherwise, this page wins**: no one is asked how
  work lands (each change is made in a worktree and landed with
  `git merge --ff-only`, as [Git](#git) says), and an agent started for a job
  neither starts nor closes its issue: the session that started it does.
- **Committing, closing issues and syncing are part of completing a task**,
  not separate actions needing more permission.
- **`bw` is `tools/repo/bin/bw`** (`jq`, for its plugin, is `tools/repo/bin/jq`), which the session's hooks put on PATH:
  its `bw sync` pushes only what the leak scan passes, as bw's own does not;
  never run `.venv/beadwork/bw` itself, nor `bw upgrade`
  ([how it works](tools/repo/beadwork/README.md)).
- **Each new issue has a type and an area label**, from the lists the
  wrapper checks it against; it refuses any other, saying which it takes.
  What a priority means and what an issue says:
  [Writing an issue](tools/repo/beadwork/README.md#writing-an-issue).
- **Issues and comments are public** (the `beadwork` branch is pushed to
  GitHub): [made-up identifiers](CONTRIBUTING.md#keeping-private-things-out)
  only. When the leak scan finds something in them, the Stop hook says so
  each turn: [take it out](tools/repo/beadwork/README.md#when-the-leak-scan-refuses-a-sync).

## Releases

A release is its `CHANGELOG.md` section, then the version in
`tools/autoflash/__init__.py`; the release workflow tags it once tests pass
on `main`. A published version never changes and is never redone: fix
forward.

## Findings

Record what research or a test shows as you go, unasked:
[how](CONTRIBUTING.md#recording-what-you-find).

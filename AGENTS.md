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
  more at once than there are cores, or they fail falsely ([more](docs/emulator.md)).
- **Each emulator image's tag hashes** (`image.sh tag`)
  `tools/espressif/emulator/`'s `container/`, `patches/`, `emu.Dockerfile` and
  `UPSTREAM`, and `tools/bekensim/`'s `UPSTREAM`, `patches/` and
  `bekensim-emu.Dockerfile` (the ESP8266 and Beken emulators' image): any
  change, a comment included, means a new image everywhere. Change them only for the emulator's sake;
  `tests/repo/test_emulator_images.py` says what else goes with the next.

## Git

- **Commits are signed**, rewritten ones too.
- **Stage only what you changed**, file by file - never `git add -A` or
  `git commit -a`: someone may be editing the same checkout.
- **Work in a worktree of your own** (`git worktree add`) and land on `main`
  with `git merge --ff-only`: other sessions commit in the main checkout.
- **Before rewriting history**, make a backup branch
  (`backup/<branch>-before-<what>-<date>`); afterwards `git diff <old tip>
  <new tip>` is empty unless a change was meant.
- **No attribution** (`Co-Authored-By`, `Generated with`, ...) in a commit,
  pull request or comment.
- **Never push or force-push unasked.** Pushing `main` with a new version in
  `tools/autoflash/__init__.py` is a release.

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

## Releases

A release is its `CHANGELOG.md` section, then the version in
`tools/autoflash/__init__.py`; the release workflow tags it once tests pass
on `main`. A published version never changes and is never redone: fix
forward.

## Findings

Record what research or a test shows as you go, unasked:
[how](CONTRIBUTING.md#recording-what-you-find).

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

## bw-peek

[bw-peek](https://github.com/iautom8things/bw-peek) is a Claude Code plugin
that draws bw's tickets, with their children, in the panel and the terminal.
It works in the dev container ([how it is set up](../../../docs/technical-details.md#the-dev-container)):
the image holds Claude Code's managed settings,
`.devcontainer/claude-managed-settings.json`, as `/etc/claude-code/managed-settings.json`
(root's, mode 0644), and they turn it on (`enabledPlugins`). Claude Code on Linux reads
that path, and managed settings outrank every other, so in the container
`.claude/settings.local.json` cannot turn it off. A session on your computer
does not load it: `.claude/settings.json` does not name it, and your computer has
no such file. What the container's own install of it writes on your computer
(the container mounts `~/.claude`, if your computer has one, and the checkout):
bw-peek's files, the marketplace's copy, the plugin cache and the install record
(`plugins/installed_plugins.json`), in your `~/.claude/plugins`, or, if your computer
has no `~/.claude`, in a private folder in `.git/devcontainer-host/` of the checkout,
and nothing in your home folder; and the
`enabledPlugins` entry the install puts in the checkout's
`.claude/settings.local.json`, which the SessionStart hook removes again, so a
session on your computer does not turn bw-peek on. Nothing else on your computer
changes. The install and the removal were tried with a real Claude Code 2.1.339
in a scratch container (the plugin stayed installed, enabled by the managed
settings and not without them); not yet seen working in a signed-in session.
Its marketplace is
pinned to one full commit (`extraKnownMarketplaces`, `ref`), and the plugin is
in that repository, so the commit holds the plugin's code too. `enabledPlugins`
cannot name a version, so the commit is the pin. Claude Code's settings schema
(as of 2.1.337) says a full commit id in `ref` holds the marketplace at that
commit, and refreshes and auto-updates do not move it; bw-peek's plugin source
is the marketplace itself. An older Claude Code may not take a commit there. The setting `CLAUDE_CODE_ENABLE_FUNCTION_HOOKS` in the
file's `env`, which lets a plugin run hooks, is what makes it draw: tried on
Claude Code 2.1.337 (set in the project's settings then), it draws in the VS Code panel and in the terminal with the
flag set there, and not without. It turns on function hooks for every plugin
you have, in the container.

bw-peek runs `bw`, and `jq` ([pinned like bw](../pinned/README.md)), from the
PATH Claude Code started with: `tools/repo/bin/bw` and `tools/repo/bin/jq`
where that holds `tools/repo/bin` (or the same folder of another checkout of
this repository, a linked worktree's or the main checkout's), as a shell you
put it on does. It reads a ticket's children and every board's ticket ids with
jq. Without jq it still draws, reading the children as whole JSON rows, which
can pass its output cap, and the ids from the plain listing. Where bw-peek is
on (the managed settings at `/etc/claude-code/managed-settings.json`; the check
reads no other settings) and the flag is set, and a
session starts with no `bw` or no `jq` on its
PATH, or one that is not this repository's, or the pinned one not installed,
Claude Code shows a message saying which, and the fix for each: `tools/repo/bin`
first on the PATH Claude Code starts with for the first two,
`tools/repo/setup-dev` for the last; the session goes on. On Windows, where an
extensionless sh script cannot be run by name, bw-peek cannot run them by name
(not tried there): the message says so, and to run Claude Code under WSL
instead.

Turning a plugin on in the project's `.claude/settings.json` did not install it: tried on
Claude Code 2.1.339 (with the settings there then), from the VS Code panel, bw-peek was not installed until
`claude plugin install bw-peek@bw-peek --scope local` was run; an interactive
terminal start added the marketplace and installed nothing either. So, where
bw-peek is on, the flag is set, `CI` is not, and the session's project is the main checkout (as in the dev container; a
linked worktree is another project path to Claude Code, so the hook starts no
install there, though it still says what bw and jq lack), the SessionStart hook
(`claude_hooks.py`) starts an install in the background and goes on at once. The
install, one at a time (a lock file in the git dir), asks Claude Code which
plugins are installed (`plugin list --json`):

- Not installed for you or for this project's path: it waits for Claude Code to
  know bw-peek's marketplace (`plugin marketplace list --json`, every 3 s, up to 2
  minutes of the computer being awake: Claude Code adds it from
  `extraKnownMarketplaces` itself, a moment after the SessionStart hooks have run, so a first install is possible only then), then
  runs `plugin install bw-peek@bw-peek --scope local`. The hook adds no marketplace
  with any scope: one added with `plugin marketplace add` is kept at the commit it
  was added at, in `.claude/settings.local.json` or your user settings, and
  overrides a later move of the pin in the project's `.claude/settings.json` (tried on 2.1.339; whether it
  overrides the managed settings' has not been tried).
  Where the marketplace does not appear at the pin in time, the next session says
  so, and tries again; if a marketplace entry for bw-peek in this project's
  `.claude/settings.local.json` or in your user settings (`settings.json` in
  Claude Code's config folder) is at another commit, the message names that file
  and the entry to remove instead.
- Installed for this project with local scope (the hook's own install): it reads
  the commit the install came from (`gitCommitSha` in `installed_plugins.json`,
  beside the plugin cache; `plugin list --json` gives none) and, if it is not the
  commit the managed settings pin in `ref`, waits for the marketplace as
  above, then runs `plugin uninstall bw-peek@bw-peek --scope local --keep-data`
  and `plugin install bw-peek@bw-peek --scope local`, and checks the commit
  again (`--keep-data` keeps bw-peek's own data folder in Claude Code's plugin
  data, which an uninstall deletes without it; it is one folder for the plugin, not
  one a scope). Tried on 2.1.339: `plugin update` does not move it when the new commit
  has the same version (it says "already at the latest version" and leaves the
  commit), and the uninstall and install does (installed at one commit, pin moved
  to another with the same version, the hook moved it).
- Installed for you (user scope) or for the project (project scope), not by the
  hook: left alone, whatever its commit. If it is at another commit than the pin,
  the next session says which commit it is at, which the repository pins, and the
  uninstall and install commands to run for that scope if you want it moved.

It finds Claude Code's program in `CLAUDE_CODE_EXECPATH` (the VS Code
extension's bundled binary, where `claude` is on no PATH, as in the dev container;
the variable's name is in the binary, and the hook uses it ahead of `claude` on
the PATH), else `claude` on the PATH. The background run is detached from the hook
(`start_new_session` on POSIX; `DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP` on
Windows, not tried there). The run's waits are bounded (about 2 minutes awake for the marketplace, 15 s a listing,
60 s an install); the hook waits for none of it, so its 10 s timeout
covers only the check of bw and jq (well under a second, measured).

What the run records is told once, in the next session's start: that bw-peek
was installed, or moved to a new commit, and is on in the sessions started from
then on (on Windows it says instead that bw-peek is installed but cannot run bw
and jq by name, as the session message does); that Claude Code had not added the marketplace yet, or an entry of
your own overrides it; that an install of your own is at another commit; or that a
step failed, with the reason the program gave and the command to run by hand (where
the uninstall worked and the install did not, it says bw-peek is not installed now,
and that the next session installs it again). A
failed run is tried again by the next session, but the same words are not told
twice running (a file in the git dir keeps the last). Where bw-peek is installed at
the pin, nothing is kept or said.

What a local-scope install writes, as tried on 2.1.339 with scratch `HOME` and
`CLAUDE_CONFIG_DIR` folders: Claude Code's own records in its config folder (the
plugin, with this project's path, in `plugins/installed_plugins.json`, and its
cache); in the project, `.claude/settings.local.json` (git-ignored), holding
`enabledPlugins`, which the hook takes out again (it keeps the rest of the file,
and removes the file if the install made it and it is then empty; the install
record still lists the local install, which is what the hook checks, and the
managed settings turn the plugin on). If the entry cannot be taken out, the next
session says so. The tracked files are not written. A linked
worktree gets its own record only if bw-peek is installed from it.

Move the marketplace's pin by hand: read what changed in bw-peek's repository
since the commit, then put the newer commit in `ref` in `.devcontainer/claude-managed-settings.json`, which
changes the image: rebuild the container to have it. The next session in the
main checkout moves the hook's own install to it. The weekly issue of
upstream fixes ([how](../upstream_integration/README.md)) says when bw-peek's
default branch is past it.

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
- **the remote's was made again** (its history rewritten, with no commit in
  common with yours): moves your branch on to it where yours has nothing
  beyond the remote's as last fetched; else changes nothing and says how to
  put yours to the remote's, as bw's merge would replay every commit of yours
  on it.

bw makes every commit as `beadwork <beadwork@localhost>`, unsigned. So before
it scans, the sync makes the commits it is about to push again as yours: by
your `user.name` and `user.email`, and signed where `commit.gpgSign` is on,
with your signing key, as `git commit` would; their changes, messages and
dates stay as they were. It moves your branch to them only while bw has not
written since; where bw has, bw makes its write again on top of them, and the
sync is tried again. Commits already pushed are never made again. Where
`user.name` or `user.email` is not set, they are pushed as bw made them.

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

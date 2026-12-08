# Upstream integration

Some code in this repository works around a bug in another project, until
the fix sent there reaches the version this repository uses. Each check here
says when that has happened, so the workaround is not carried for ever.
Something new that a release brings, which the repository takes up rather
than works around, has no check here: `update_firmware.py follow-ups` opens
an issue for it.

## A check

One file per pull request upstream, named `<project>_<pull>_<topic>.py`: the
project is a key of `PROJECTS` in [`judge.py`](judge.py), spelled out, which
says the project's repository and how to read the versions this repository
uses. A check is data only:

- its docstring: a first paragraph, the bug, which is the check's title; then
  what this repository does meanwhile;
- `PULL`: the pull request's number;
- `WHERE`: the files, from the repository's root, that carry the workaround;
- `THEN`: Markdown saying what to drop or weigh once the fix is in, and which
  docs to correct;
- `PROBE`, optional: text looked for in the project's program, where
  `PROJECTS` gives the project one, so that a fix taken in another form is
  found too. A program's strings can run together, so choose text that only
  the fix brings.

Each file in `WHERE` names its check in a comment beside the workaround,
unless it is a `.patch`: a patch is an input of a build, which any change
makes new, so for a patch only the check names the file.

## What it says

`python3 tools/repo/upstream_integration/judge.py` gives each check one of
four states:

- **in the version this repository uses**: do what its `THEN` says. Where the
  repository uses more than one version of a project (a Tasmota for each
  chip, say), this needs the fix in every one;
- **merged upstream, not yet in that version**: nothing yet, unless the pin
  moves only by hand. That is so where no workflow moves it (`PROJECTS`), and
  where the workaround is a patch an update applies, as that update fails
  once the pin holds the fix. Then move the pin and drop the workaround in
  one change;
- **closed upstream without being merged**: see whether it was fixed another
  way;
- **still open upstream**: nothing yet.

You need not run it to hear of one. The pull request each update workflow
opens lists the checks whose fix is in the version it pins. Each week the
upstream-integration workflow
(`.github/workflows/upstream-integration.yml`) keeps one issue, labelled
`upstream-integration`, listing each check that needs acting on: it adds a
comment when the list changes, and closes the issue when nothing needs
acting on. Any other merged fix is left to its update workflow's pull
request. A fix taken into a release in some other way than its merge shows
only as merged, so check those by hand. The same issue lists a pin held by hand
that has fallen behind: a Claude Code plugin's marketplace pinned to a commit in
`.devcontainer/claude-managed-settings.json` (bw-peek's), whose repository's default branch has
gone past it.

## When it is done

Delete the check, and the comments naming it, in the change that drops the
workaround, or once you decide to keep the workaround. The tests in
`tests/repo/test_upstream_integration.py` fail while a comment names a check
that is gone, or a check's files no longer name it.

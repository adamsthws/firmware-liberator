# Contributing

Thank you for helping. A report of how a conversion went is as useful as
code: what worked, what did not, and on which device and computer.

## Reporting

- **How a conversion went** - clean, stopped part way, or only the read-only
  checks: [Conversions In The Wild](https://github.com/adamsthws/firmware-liberator/discussions/1).
- **A conversion that went wrong**: an [issue](https://github.com/adamsthws/firmware-liberator/issues/new/choose)
  with the run's log attached. The log already writes your account, network
  and device as `<email>`, `<wifi-name>` and so on, so it is safe to share,
  but its folder is named after the device's MAC address: attach the file
  rather than pasting its path. [docs/troubleshooting.md](docs/troubleshooting.md)
  covers what has gone wrong before.
- **A device or stock firmware version the compatibility list lacks**: if
  you got the tool working on one, say what the device was and what the
  conversion took - the addresses, config and wiring it needed, and anything
  that differed from a listed one - so the list keeps growing. A report alone
  is welcome, and a pull request adding the support more so; the notes behind
  it are what this project most wants.
- **A security problem**: privately, never as an issue - see [SECURITY.md](SECURITY.md).

## Setting up

The tool needs only Python 3.10 or newer. Working on it also needs git 2.31
or newer, which the Git hooks and `bw` need to find the main checkout, and
the test helpers, the linters and a C compiler for the helper's host tests
(zig's, used where the system has none), which go in a virtual environment
in the checkout, never into the system's Python:

```sh
tools/repo/setup-dev                       # creates .venv, installs the files below, bw and jq
python3 tools/repo/leak_scan.py install
```

`tools/repo/setup-dev` makes the `.venv` with the Python `PYTHON` names,
else the first of `python3`, `python` and `py -3` that runs Python 3.10 or
newer, then installs with the venv's own Python, much as:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install --require-hashes --no-deps -r requirements/ci.txt -r requirements/lint.txt \
    -r requirements/dev.txt
```

and then installs bw, the issue tracker (Where things go), and jq, which its
Claude Code plugin runs, each the release this repository pins
(`tools/repo/pinned/beadwork.py` and `tools/repo/pinned/jq.py` do one alone).

On Windows, in Git Bash, the venv's Python is `.venv/Scripts/python.exe`
instead, and `python3` may be the Microsoft Store's stand-in, which only says
how to install Python: type `py -3` where this page says `python3`.

[uv](https://docs.astral.sh/uv/) works too, faster, from the same files:
`uv venv` and `uv pip install --require-hashes -r ...`.

Instead of all this, open the main checkout in the dev container
(`.devcontainer/`), which sets it up, and make worktrees from that window
([more](docs/technical-details.md#the-dev-container)).

The leak-scan line points Git at the hooks in `.githooks/`. Before each
commit they scan what is staged for secrets and real identifiers, run the
host C tests of the helper's core and of the stock store's reader where their
source is staged, run the website's
tests where it or the tool's code they run is staged, and lint it; before
each push they scan every commit it sends; after each commit they start a
sync of bw's issues where there may be one to do. A linked worktree
reuses the main checkout's `.venv`, so run `tools/repo/setup-dev` there once -
and in the worktree too when its branch changes `requirements/`, or it lints
with the main checkout's versions.

Docker (for the ESPHome configs' check and the emulator), PowerShell 7.4.6
or newer (`pwsh`, with `Install-Module PSScriptAnalyzer`, for the PowerShell
scripts) and [Node](https://nodejs.org) 22.13 or newer (for the website's tests)
are optional. Without them a commit still goes through: the hook
says what it skipped, and the workflows run everything.

## Testing

```sh
python3 tests/run.py          # the unit tests, about 11 s
python3 tools/repo/lint.py all     # every linter on every file
python3 tools/repo/oldest_python.py  # before a push: the unit tests on the oldest Python (Docker)
```

Before each commit, run the unit tests and lint what you changed
(`python3 tools/repo/lint.py FILE...`), and after a change to the website
its tests (`npm test` in `website/`), which the hook runs where the website
or what they run is staged ([more](docs/testing.md#the-websites-tests));
before a push, run the unit tests on the oldest Python too.

Every fix comes with a test that fails without it, its failure paths
included, and a test takes its values from the code's own constants rather
than writing them out again. A failing test or
hook is fixed at its cause, never skipped, loosened or deleted. A test of
one module mirrors its path; a test across modules is named for what it
holds ([where a test goes](docs/testing.md#where-a-test-goes)). The tests
run side by side and in any order, so each leaves nothing behind, keeps hold
of any port it picked, and touches nothing computer-wide
([more](docs/testing.md#side-by-side-in-any-order)). Coverage and mutation
testing show where the tests are thin - a guide, not a target
([more](docs/testing.md#how-much-they-test)). Whole conversions are tested in
the emulators, a virtual device of each chip family running Sonoff's own
firmware ([docs/emulator.md](docs/emulator.md)). Never try a change on a
device you cannot afford to lose.

## Keeping private things out

The repository is public, and the tool handles people's Wi-Fi passwords,
eWeLink accounts and devices' identities.

- **`.env` and `captures/`** - passwords for unattended runs, and each
  device's backup and runs - are never committed; Git ignores both.
- **Examples use made-up identifiers**: the MAC `12:34:56:ab:cd:ef`, and
  addresses that are nobody's, never your device's, network's or account's -
  a test's address could be a real device wherever it runs. Tests, the
  archive and internal defaults use `192.0.2.x`, reserved for examples. What
  people read - prompts, help text, docs, screenshots - uses `192.168.99.x`,
  which looks like a home network, with `192.168.99.50` the device. An
  address a program really uses stays, such as the Beken emulator's built-in
  network. `tests/repo/test_example_addresses.py` holds every file to this
  and lists the addresses that stay.
- **If the leak scan stops a commit**, take the finding out; a new made-up
  example goes in `tools/repo/leak-scan-allow`. Nothing real is let through
  with `--no-verify`
  ([more](docs/technical-details.md#keeping-secrets-out-of-git)).
- **No third party's proprietary firmware** - Sonoff's stock images, a
  device's dump, anything else this project has no right to publish - is
  committed, put on a release or built into a published image. That is why
  Git ignores `*.bin`; the exceptions in `.gitignore` are open-source
  firmware this project ships. Tooling that needs such an image, as the
  emulators' tests do, fetches it at run time from wherever its owner or
  another project publishes it, as `tools/beken/emulator/beken-emu.sh dump`
  does.

## Commits and pull requests

- **One cohesive change per commit**, its message saying what changed and
  why. While a branch is unpushed, fold a fix, test or doc change to its work
  into the commit it belongs to; an unrelated bug found along the way gets a
  commit of its own.
- **A pull request** is squashed into one commit when merged, once the
  required checks pass: the unit tests on Python 3.12 and 3.10, the
  emulator, the lint, the leak scan and the website's build. None needs a
  secret, so a pull request from a fork runs them all, once a maintainer has
  let a first-time contributor's workflows run. The form a new pull request
  opens with lists what to check.
- **Written with an AI assistant?** That's fine, and you need not say so: as
  with the Linux kernel, whoever submits a change answers for it - its
  correctness, its tests and its licence - however it was written.
- **A change people will notice** gets a line in `CHANGELOG.md`; the
  maintainer sets the version and releases. The pre-push hook
  (`tools/repo/changelog_check.py`) warns of, but never stops, a push that
  changes `tools/autoflash/` without the changelog; a commit that changes
  nothing a person sees says so with a `Changelog: none` trailer.

## Code

- **Python's standard library only**, on Python 3.10 or newer. Open text
  files with `encoding=`.
- **Take the idiomatic design**: the usual way of the language and the code
  around it, over a clever one.
- **One job each**: a module, class or function has one well-defined role,
  in the layer it belongs to, with a clear interface and name. Leave no dead
  code, and no hook for the tests in what the tool does.
- **The tool recovers by itself**: it retries and starts again wherever that
  is safe; asking the person is the last resort.
- **`artifacts/`** - its firmware, `firmware.json` and `SHA256SUMS` - changes
  only through `tools/repo/update_firmware.py`, most often run by the weekly
  firmware-update workflow ([docs/updating-firmware.md](docs/updating-firmware.md)).
- **A script in `tools/` run from the command line** has a shebang and is
  executable (`git update-index --chmod=+x`); a module only imported has
  neither (`tests/repo/test_executables.py` holds this).
- **Workflows pin every action to a commit**, its version beside it;
  Dependabot moves them on a week after a release. CI stays fast, on Linux
  runners only.

The chip families behave alike. A feature or fix for one family's route
(Espressif, Beken, or any added later) is made for every family it applies
to, in the same way: the same sources tried in the same order, the same
questions asked, the same things checked, logged and reported, and parallel
code named and laid out alike. Where a family cannot do the same, a comment
beside the difference says why.

The suites hold this. An attended scenario is tried in every cell - a
conversion and a readout on each family - through the situation it names
(`covers`), unless `NOT_EVERYWHERE` says which cells it is for and why; the
unit tests fail on a cell left out ([more](docs/testing.md#attended-runs)).
A fault the fault suites try is held the same way, with
`tools/repo/fault_coverage.py` listing each cell not yet tried
([more](docs/testing.md#the-fault-suites)). One module,
`tools/repo/suite_coverage.py`, checks both.

What is the same for both families, or for a conversion and a readout, is
written once, so the two cannot drift apart: one helper both call, not one
each. Look for an existing helper before writing one. Examples are `esphome_safe_mode` in `routes/source.py`, the wait for
ESPHome's safe mode on either family; `fault_verdicts.keep_dhcp_log` for both
fault suites; `unattended_run.screen_problems`, the one judge of a screen;
and `suite_coverage`, the one check of every suite's cells. Text is the same:
a question, hint or message the tool shows is named once and used wherever
it is needed, and a test checks it through that name rather than a copy of
its words (the attended scenarios' common answers are `SHARED_ANSWERS`).
Keep two only where they truly differ, and say why beside them.

The devices behave alike too. What one device's firmware offers that others
could - a relay's power-on state and countdown, a meter's energy totals and
overload - is given to every device it applies to, in the same change, from
one shared place. For ESPHome that is a file in `devices/shared-esphome/`
that each device's config includes ([its README](devices/shared-esphome/README.md));
for Tasmota and OpenBeken it is the route's code, with only the device's own
data (its template, its pins) in `tools/autoflash/kinds.py` or its driver
table. A device a feature does not apply to says why beside its includes, as
the POWCT's does for overload: its clamp measures a circuit of its own.
`tests/repo/test_esphome_shared.py` fails on a device config that keeps a
copy of what is shared.

## Where things go

- `tools/autoflash/` is the conversion tool (`python3 -m tools.autoflash`
  runs it); `tools/repo/` is the repository's own plumbing.
- `tools/espressif/` and `tools/beken/` hold each chip family's tooling, its
  emulator in `emulator/` (the ESP8266's in `tools/espressif/emulator/esp8266/`).
- `tools/bekensim/` is the emulator the ESP8266's and the Beken one are
  built on: its pin, this project's patches and its image
  (`autoflash-bekensim-emu`), kept apart from both families as both use it.
- `tools/ewelink/` talks to eWeLink whatever the chip; its `stub_cloud/` is
  the stand-in both emulators use.
- `tools/checks/` is what a run checks of a device whatever its firmware -
  its relay and meter, and the wait for it to answer - kept apart from
  `tools/autoflash/` and `tools/ewelink/`, as both use it.
- `devices/<device>/` holds what is one device's alone: its sheet, ESPHome
  configs and modules. A config's path is the `package_import_url` converted
  devices give Home Assistant, so moving one means a new image.
- `firmware/helper/` is the source of the helper the tool installs on every
  chip: its shared `core/`, and `espidf/` and `libretiny/`, each family's
  layer and build. `tools/repo/update_firmware.py` builds it into
  `artifacts/`.
- `tests/` mirrors `tools/` (`tests/autoflash/`, `tests/repo/`,
  `tests/ewelink/`, `tests/checks/`, `tests/espressif/`, `tests/beken/`);
  `tests/run.py <directory>` runs one of them.
- `docs/` is prose only, for the people who use the tool and those who work
  on its code; `.github/` holds the maintainer's own pages, which the website
  leaves out ([what goes where](#what-goes-in-docs-and-what-in-github)).
- `.devcontainer/` sets a checkout up in a dev container
  ([how](docs/technical-details.md#the-dev-container)).
- `website/` is the site built from the rest.
- `archive/` is work that got the project here and is no longer used, kept
  for its reasoning and linted like the rest.
- Work on the project itself - plans, tasks, what is found along the way -
  is tracked with bw, on the `beadwork` branch, run as `tools/repo/bin/bw`
  ([how](tools/repo/beadwork/README.md)); a bug in the tool
  is a GitHub issue ([Reporting](#reporting)).

## Recording what you find

What you learn while working - how a device's firmware behaves, why
something failed, an answer to an open question - goes into the docs in the
change it comes from: not later, and not only into a commit message or a
conversation. Put it where someone would look for it: the device's own page,
the chip family's research notes
([docs/espressif-research.md](docs/espressif-research.md),
[docs/beken-research.md](docs/beken-research.md)), the emulator's README, or
the page on the part of the tool it concerns.

- **Correct what it makes stale, then and there.** When research or a test
  shows a page or a guess was wrong, fix that page in the same change.
- **Claim no more than the code does.** A page or message that says more
  than the code does is wrong, however soon the code will catch up.
- **Say how sure it is.** Mark what was seen, and where and how, apart from
  what is inferred, so the next person knows what to check.
- **Close open questions.** An answer found moves out of "Questions still
  open" into the section it belongs to; a new question goes in.
- **Write the method down too** where it would help someone repeat it: how a
  firmware was read, how a run was watched.

## Writing docs

Docs, comments and commit messages match the existing ones: plain, compact
sentences saying what something does and why, for someone who was not
there. Comments are as sparing as the code around them.

Write for the person reading the page, not from the side of whoever built
the tool: they may not know how the project works, or why it was made this
way.

- **Say "you" and "your device"**, and tell readers what they do and what
  happens to them. Call the software "the tool" or "this project", or name
  the program, such as "the stub"; avoid "we", "our" and "ours".
- **Say "device", not "plug"**, in docs, code and what the tool prints: the
  project began with one smart plug and now converts switches, relays and
  panels too. "Plug" stays only where it is someone else's word:
  "smart plug" as a product's description, a product's or firmware's own
  name, a name already published (the `emulator-public-plugs` release), and names
  earlier releases gave things the tool still reads (`captures/plugs/`).
  `tests/repo/test_device_wording.py` holds every file to this.
- **Use words the reader already has.** On pages for device owners, say
  "firmware" rather than "image", and leave out terms such as "pushed" or
  "pinned" where only the result matters; pages for people working on the
  code can use them.
- **Say where**: "from this project" or "on your computer", not "from here".
- **Write full sentences**, so no one has to read one twice to find out what
  it is about.
- **Say what is known, and how it was shown**: "seen in the emulator",
  "checked on hardware by the template's author". Leave out what has not
  been tried yet: such a line goes stale the day someone tries it, and
  nothing tells you. A device's status says how far it has been tested.
- **Keep to any computer.** The tool, its tests and its emulators run on
  many kinds of computer, so describe a finding as it applies to any of them
  ("a firewall that turns the emulators' network away", "a 6-core
  computer"), never the machine it was found on: no computer, virtual
  machine or user names, home folders or a contributor's own setup.

For example:

| Instead of | Write |
|---|---|
| so one you add changes nothing of ours | The project's config does not use substitutions, so you cannot change its settings with them |
| The tool then leaves the device to the builder | From then on you update the device from the builder |
| Your config then fetches nothing from here | The builder then downloads nothing from this project |
| ESPHome takes it for a new item and refuses it | ESPHome treats it as a new item and shows an error |

Released sections of `CHANGELOG.md` are history and stay as they were.
`tests/repo/test_docs_voice.py` fails on "we", "our", "ours", "us" and "from
here" in the docs, and on a line saying something is not yet tried on a real
device there, in the tools' READMEs or in `.github/`.
[docs/home-assistant-adoption.md](docs/home-assistant-adoption.md) is a good
page to copy the style from.

### What goes in `docs/`, and what in `.github/`

`docs/` is published on the website, for the people who use the tool and
those who work on its code. A page there says what its reader does and sees,
and why, and links to the code for how.

What only the maintainer needs goes in a page in `.github/`, which the
website leaves out: how the project's servers and API work (proof of work,
rate limits, storage, retention), the accounts and tokens behind them, and
how to look after what they hold. Such a page says at its start that it is
for the maintainer, and links to the `docs/` page its reader would otherwise
look for, as [.github/readouts.md](.github/readouts.md), the maintainer's
side of [docs/readouts.md](docs/readouts.md), does.

### Specifics live in the code

A doc that copies a detail from the code goes stale the day the code
changes, and nothing tells you. So each specific - a limit, timeout, count,
version, permission, list of names, or which file does what - is written
once, in the code, with a comment beside it saying why. A page says what
happens and why, and names where to look for the rest.

- **Name the constant or file, not its value**: "`TOKENS` in
  `tools/repo/cloudflare_settings.py` lists each token and what it may do",
  not the list itself; "at most `READOUT_LIMIT` a minute", not "two a
  minute"; "the Workers", not "the three Workers".
- **Have the tool say it.** Where someone needs the details to act, the code
  prints them from what it holds - in `--help`, or in the message saying
  what is left to do - rather than a page repeating them. Run without its
  token, `tools/repo/cloudflare_tokens.py` says how to make one, from
  `ROTATE_PERMISSIONS`.
- **A page that must give a value** - a port to open in a firewall, say - has
  a test holding it to the code's.
- **Comments sit beside what they explain**, so a change to one is made with
  the other in view.
- **Write so the next change needs no edit elsewhere.** Where a comment, a
  test's name or a page speaks of a group - devices on one firmware, kinds
  of one family, steps the suites share - say what its members have in
  common, or name what lists them, rather than counting or listing them:
  then adding or changing a member leaves the rest true. Where two things
  must stay alike, keep them in one place, or have a test hold them
  together, so they cannot drift apart unnoticed.

The most common way a page goes stale is a rename, so
`tests/repo/test_layout.py` fails when a page names, in backticks, a path
under the project's own folders that is not there, or when a maintainer's or
contributor's page names an `UPPER_CASE` constant no code holds.

## Elsewhere

A bug found in another project - Tasmota, ESPHome, ESP-IDF, OpenBeken, the
emulator's QEMU - is reported there. Every pull request or issue opened
because of work on this project gets an entry in
[docs/upstream-contributions.md](docs/upstream-contributions.md) in the same
change, in that document's style: a row in its topic's table (or a new topic
with a short introduction) giving the project, a link, one line on what it
fixes, and how the fix was proven. Open the pull request first, so the link
is real. Where this project works around the bug until the fix reaches the
version it uses, add a check to `tools/repo/upstream_integration/`
([how](tools/repo/upstream_integration/README.md)).

AI assistants working here: [AGENTS.md](AGENTS.md).

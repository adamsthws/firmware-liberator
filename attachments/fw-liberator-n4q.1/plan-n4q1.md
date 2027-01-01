# Plan: fw-liberator-n4q.1 - one command line for every fault suite, held by a parity test

Read against main 1655c523d (fw-liberator-goj landed). For a builder who has
seen none of the study behind it. Nothing here touches an emulator image's
hashed files (`tools/espressif/emulator/container/`, `patches/`,
`emu.Dockerfile`, `UPSTREAM`; `tools/bekensim/`'s): only Python under
`tools/repo/`, the three `fault_suite.py`, tests and docs.

The three suites:

| Called here | File | Its main today |
|---|---|---|
| Espressif | `tools/espressif/emulator/fault_suite.py` | `main()`: one flat argparse, `parse_intermixed_args`, module globals set from `--device`, `--stub-cloud` |
| Beken | `tools/beken/emulator/fault_suite.py` | `main(argv, suite=None)`: "the runner"; a parser per command, after `fault_batch.command_first` |
| ESP8266 | `tools/espressif/emulator/esp8266/fault_suite.py` | `main(argv)`: `runner.main(argv, THIS)`, one line (a test holds it to that) |

## 1. What the issue asks that is already done, or no longer so

Done by fw-liberator-goj (1655c523d):

- The batch's exit status: one meaning on all three (`fault_batch.ALL_DONE`,
  `NOT_ALL_DONE`, `USAGE`; 130 and 143 from `batch_workers`), in
  `docs/testing.md#the-fault-suites`, held per suite by
  `tests/repo/test_fault_batch.py` (`EverySuite`, run through each suite's own
  main).
- Option order for the commands both had: `command_first` moves the command
  ahead of options given before it, so Beken takes `--first-instance 81 batch
  FILE`. Espressif already took options anywhere.
- An ids file none of whose ids the suite has: refused, exit 2, for `batch`.
- stdin (DEVNULL) and the Docker naming: other issues, landed or in flight
  (fw-liberator-4e3, fw-liberator-34s). Not this work.

Not done, and this plan's work:

- There is no shared parser. Each main still builds its own: Beken's
  `add_options` + `WITH_OPTIONS` + a parser per command, Espressif's
  `add_options` + one flat parser. `command_first` is a patch over that: it
  needs every option listed a second time to tell a value from a command, and
  cannot find the command after a `nargs="+"` option (`--devices A B spread`).
- "One stated exit-status meaning for each command": only `batch`'s is
  stated. The others differ today (section 2).
- No test compares the suites' parsers. `test_fault_batch.py` runs the same
  cases on each, so it catches a drift only in a case someone wrote.

Wrong or stale in the issue text:

- "`list`, `batch FILE`, `prep`, `prep-update`, `check`" as the common
  commands: `check` is the runner's alone (Espressif's check is
  `tools/repo/emulator_check.py`), the ESP8266 has no `prep-update`, and the
  list leaves out `starts`, `status`, `share`, `found`, `report`, `spread`.
- "Espressif always exits 0": no longer.

## 2. Every command and option today

Statuses seen by running each suite's harmless paths at 1655c523d (no
emulator), the rest read from the code. "Runner" = Beken and ESP8266.

### Commands

| Command line | Espressif | Runner | Differ? | Decision |
|---|---|---|---|---|
| (none) | argparse error, 2, short | whole docstring on stdout, 2 | yes | **Same: argparse's short error, 2.** A wrong line's message is not buried under 80-160 lines. |
| `--help`, `-h` | argparse help (options), 0 | docstring, **2** | yes | **Same: the suite's docstring then the options, 0.** Asking for help is not an error. |
| `COMMAND --help` | whole help, 0 | that command's parser's help, 0; `list --help` 2; `report --help` **prints the report**, 0 | yes | **Same: as `--help`, 0.** One flat parser has one help; each option's help names its commands. |
| unknown command | argparse "invalid choice", 2 | docstring, 2 | yes | **Same: argparse's, 2**, naming the suite's commands. |
| `prep` | needs `--device`; instances from `--first-instance`; returns None (0); a refusal is SystemExit(text) = 1 | `suite.prep(first)`; 0, or 1 the same way | status same | Kept two bodies (phase C). Status stated: 0 made, 1 not (saying why). |
| `prep-update` | as `prep` | Beken as `prep`; ESP8266: **no such command** (docstring, 2), as its `STARTS` names no start `prep-update` makes | yes | **Kept**, declared with its reason (`without`, section 3); its refusal becomes argparse's "invalid choice", 2. |
| `starts [FILE]` with `--again --check --only --groups --pack --unpack` | `saved_starts.starts`; claims no instance itself | runner's `starts` claims instances, then `saved_starts.starts` | status same: 0; 1 for `--check` with one not ready, a making that failed, `--unpack` refused; 2 for two of check/groups/pack/unpack or `--again` with one that makes nothing | Kept two bodies. Leftovers (section 6): ids left out unsaid, missing file a traceback. |
| `batch [FILE]` with `--no-prep` | `batch(file, prep)` | `batch(file, first, prep, suite=)` | no (goj) | Kept. Missing file: section 6. |
| `list` | `id kind` a line (kind: cloud, stub or any), 0 | `id` a line, 0 | output | **Kept**, as a per-suite line maker: only Espressif has a real cloud, and `read_ids` takes a line's first word on both. |
| `list quick` | 0 | 0 | no | |
| `list gate [small]` | 0 | 0 | no | |
| `list NAME` | none | Beken: `openbeken` (`NAMED_LISTS`); ESP8266 none | yes | **Kept**: a suite's named lists are its own data (`lists`). |
| `list bogus`, `list quick extra` | 2, "list takes quick, gate or gate small" | 2, "list takes openbeken, quick or gate" | wording | **Same**: one message built from the suite's lists. |
| `list gate bogus` | 2 | **1** (SystemExit text from `fault_gate.listed`) | yes | **Same: 2.** It is a wrong command line. |
| `report` | verdict counts, then each not passed | every scenario with its latest verdict; ESP8266 adds its brick windows | output | **Kept** as each suite's handler: what a report says is not the command line (phase C pairs them). |
| `report extra`, `found extra` | taken, ignored, 0 | taken, ignored, 0 | no, both wrong | **Same: 2.** Words a command does not take are refused. |
| `found` | `fault_yield.found(rows(*suite_roots()))` | the same | no, written twice | **Shared handler.** |
| `status [PATH ...] [--ids FILE]` | `fault_status.main(argv, scenarios(), EMU)`, before `--device` is read: always the S60's scenarios; `--device` is an error | `fault_status.main(argv, suite.scenarios(), suite.suite_roots()[0])`; the device is the environment's | partly | **Shared handler** on `roots()[0]` (Espressif's `suite_roots()[0]` is `EMU`). The device: question Q3. |
| `share FILE N... [--times-from DIR]` | hand-checked words; returns before `--device` is read: always the S60's scenarios | own parser, `type=int` | wording; device | **Shared handler**, one message. The device: Q3. |
| `share` with an id the suite has not | 2 ("not scenarios of this suite") | 2 | no | Kept strict, unlike `batch`: a share that names scenarios the machine will not run ends early, and the shares no longer end together. Say so beside it. |
| `check [--instances N,M]` | none | the emulator check's ways; 0 all passed, 1 one failed, 2 bad `--instances` | yes | **Kept, runner's own**: `emulator_check.py` is the one check command for every family and starts this for a bekensim device (`check_beken`); an Espressif device's check needs no suite. |
| `spread [quick] --devices MAC ...` | each device's list written; 0; 2 for bad words or a device twice | none | yes | **Kept, Espressif's own**: only Espressif runs several backed-up devices of one chip whose lists overlap (`share_key`); a bekensim suite's device is one kind's public flash. |

### Options

| Option | Espressif | Runner | Differ? | Decision |
|---|---|---|---|---|
| `--first-instance N` (default 1) | on the one parser: taken by any command, **ignored** by `list`, `report`, `share`... | `prep`, `prep-update`, `starts`, `batch` only; else 2 | yes | **Same: the runner's.** An option the command does not use is refused (what `saved_starts.check_options` already says of `--no-prep`). |
| `--no-prep` | `batch`; else 2 | `batch`; else 2 | no | |
| `--again --check --only --groups --pack --unpack` | `starts`; else 2 | `starts`; else 2 | no | |
| `--ids FILE` | `status` (its own parser) | `status` | no | |
| `--times-from DIR` (repeatable) | `share`, `spread`; ignored elsewhere | `share`; else 2 | yes | **Same: refused elsewhere.** |
| `--instances N,M` | none | `check` | yes | Kept with `check`. |
| `--device MAC` | needed by `prep`, `prep-update`, `starts`, `batch`; taken by `list`, `report`, `found`; not read by `share`, `status` | none: the device is `AUTOFLASH_BEKEN_EMU_FLASH_DEVICE` / `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE` (a kind's key) | yes | **Kept, Espressif's own**: its device is a person's backed-up device, found by MAC in `captures/devices`; a bekensim suite's is a kind, built from published files, and `fault_gate.Run` and `emulator_check.py` already hand it over in the environment. Making these one is phase C's (it changes `remote_tree.py`, the gate and the workflows). |
| `--kind KEY` | `list` only, in place of `--device` | none | yes | **Kept, Espressif's own**: the gate lists a kind with no device's record read. The runner's counterpart is the environment setting above. |
| `--stub-cloud` | any command (chooses the results folder too) | none | yes | **Kept, Espressif's own**: only its devices have a real cloud to choose against. |
| `--devices MAC MAC ...` | `spread`; `nargs="+"`, so it swallows a command after it | none | yes | Kept with `spread`; its shape: section 6 and Q1. |

Also differing, not the command line, left alone: `emulator_stats.mark`
("check" for the runner's `check`, else "fault": the shared main does it once,
the same way); the runner's `migrate()` lines and `NOT_YET` note on stderr
(its own tables; they go in its `ready` hook).

## 3. The shared design

All in `tools/repo/fault_batch.py`, whose docstring already claims "how its
command line is read". No new module: phase C's `fault_core.main()` takes it
over from one place. One flat argparse parser for every suite, read with
`parse_intermixed_args`, as Espressif's is today. That alone gives options
before, between or after the command and its words, `--` before a file, and
an option's value that is spelt like a command (`--ids status status kept`).
Checked with a prototype on Python 3.12 for every line `test_fault_batch.py`
tries. So:

- **`command_first`, `_Finder`, Beken's `WITH_OPTIONS`, `ON_EMULATORS` and
  both `add_options` are deleted**, with `CommandFirstTests`.

### What `fault_batch` gains

```python
# Each command every suite has: what may follow it, and the shared options it takes.
COMMANDS = {
    "prep": Command(words="", options=("first_instance",)),
    "prep-update": Command(words="", options=("first_instance",)),
    "starts": Command(words="[FILE]", options=("first_instance", "again", "check", "only", "groups", "pack", "unpack")),
    "batch": Command(words="[FILE]", options=("first_instance", "prep")),
    "list": Command(words="[quick | gate [small] | NAME]"),
    "report": Command(words=""), "found": Command(words=""),
    "status": Command(words="[PATH ...]", options=("ids",)),
    "share": Command(words="FILE N ...", options=("times_from",)),
}

@dataclasses.dataclass(frozen=True)
class Own:
    """A command or an option one suite alone has, and why no other does."""
    name: str                        # "check", or "--device"
    why: str
    commands: tuple[str, ...] = ()   # an option's: the commands that take it
    options: tuple[str, ...] = ()    # a command's: the shared options it takes too (spread: times_from)
    argument: Mapping[str, Any] = {} # an option's add_argument keywords

@dataclasses.dataclass(frozen=True)
class Line:
    """What a fault suite gives main: its command line."""
    doc: str                                   # the suite's docstring: --help
    scenarios: Callable[..., Iterable[dict]]   # (quick=False)
    roots: Callable[[], list[Path]]            # suite_roots
    gate: Callable[[list[str]], Iterable[dict]]   # list gate [small]: fault_gate.listed over its GATE and device
    run: Mapping[str, Callable[[argparse.Namespace], int | None]]
                                               # prep, prep-update (where it has one), starts, batch, report, and its own commands
    own: tuple[Own, ...] = ()
    without: Mapping[str, str] = {}            # a shared command it has not, and why
    lists: Mapping[str, list[str]] = {}        # list NAME
    listed: Callable[[dict], str] = ...        # list's line for a scenario: its id (Espressif: and how it is run)
    ready: Callable[[argparse.Namespace, argparse.ArgumentParser], None] = ...
                                               # before any command runs: Espressif's device and folders; the runner's migrate and NOT_YET note

def parser(line: Line) -> argparse.ArgumentParser   # command (choices), words (nargs="*"), every shared option, each Own
def parse(line: Line, argv: list[str]) -> argparse.Namespace
def main(argv: list[str], line: Line) -> int
```

(Names and field shapes are the builder's to settle; the parts are not.)

- `parser`: `description=line.doc` with `RawDescriptionHelpFormatter`. The
  shared options are added once, by the adders that exist
  (`emulator_instances.add_first_instance`, `fault_status.add_options`) and
  the `starts`/`batch` ones, which **move here from `saved_starts`**
  (`add_options`, `check_options`, `given`, `STARTS_ONLY`, `STARTS_ONE_OF`,
  `MAKE_NONE`; `claims_none` has no caller but its test: delete it with that
  test). They are command-line reading, and `saved_starts` must import
  `fault_batch` (section 6), so `fault_batch` cannot import it. Check after:
  `python -c "import tools.repo.saved_starts, tools.repo.fault_batch"`.
- `parse`: `parse_intermixed_args`, then, all by `parser.error` (exit 2):
  - an option given (its value is not its default) to a command that does
    not take it: "`--first-instance` is for prep, prep-update, starts,
    batch". One generic rule over `COMMANDS` and each `Own.commands`, in
    place of the "is for" half of `check_options`; its other half (two of
    check/groups/pack/unpack, `--again` with one that makes nothing) stays;
  - the words by the command's shape: none; at most one FILE; `list`'s
    (`[]`, `quick`, `gate`, `gate small`, a name in `line.lists`; the
    message names what this suite takes); `share`'s FILE and whole numbers;
    an own command's as its `Own` says;
  - a FILE (`batch`, `starts`, `share`) or `--ids FILE` that cannot be read
    (section 6).
- `main`: `emulator_stats.mark`, `parse`, `line.ready(args, parser)`, then
  the command: `list`, `share`, `status`, `found` here, written once (today
  each is written twice); every other through `line.run[command](args)`.
  Returns its status, `ALL_DONE` for None. `fault_status.main` loses its own
  parser: it takes the paths, the ids file and the parser for its two errors
  (`tests/repo/test_fault_status.py` follows).
- A suite cannot add to the parser any other way: no `fault_suite.py` names
  `argparse` or `add_argument` after this (the parity test reads for it).

### Each suite's side

- **Beken** (`line(suite)`, built at each call, as tests patch the suite's
  names): `run` = `prep`, `prep-update` only where `suite.STARTS` names it
  (else `without={"prep-update": "none of its STARTS is made by prep-update"}`),
  `starts`, `batch`, `report`, `check`; `own` = `check` and `--instances`
  with section 2's reason; `lists=suite.NAMED_LISTS`; `ready` prints
  `suite.migrate()` and, for `list` and `batch`, `fault_gate.left_out`.
  `main(argv, suite=None)` becomes `return fault_batch.main(argv, line(suite or THIS))`.
- **ESP8266**: unchanged (`runner.main(argv, THIS)`).
- **Espressif**: `run` = `prep`, `prep-update`, `starts`, `batch`, `report`,
  `spread`; `own` = `--device`, `--kind`, `--stub-cloud`, `--devices`,
  `spread`, each with section 2's reason; `listed` adds `kind_of`; `ready`
  is today's middle of `main` unchanged in order (STUB_CLOUD, OUT/RESULTS/LOGS,
  the `--device is needed` and `--kind` errors, MAC, DEVICE, TUNER, ROUTES,
  FIRST). `main(argv=None)` reads `sys.argv[1:]` when given none: eleven
  tests in `tests/espressif/emulator/test_fault_suite.py`, and one in
  `test_saved_starts.py`, call `main()` under a patched `sys.argv`.
- Each docstring's usage block stays hand-written (its descriptions are the
  suite's), with `--help` printing it; the parity test holds each command a
  suite has to a `fault_suite.py ... COMMAND` line in it. Espressif's
  gains `share`, which it has and does not list; options are shown in one
  position style on all three (`fault_suite.py COMMAND [FILE] [--option]`),
  with one sentence that they go anywhere.

### Exit statuses, stated once

In `fault_batch`'s docstring and `docs/testing.md#the-fault-suites`, for every
command: 0 it did what was asked; 1 it did not, and says why (a batch: some
scenario not done; `starts --check`: a start not ready; `check`: a way
failed; any command that stopped itself with a message); 2 the command line
was wrong, and nothing was started; 130, 143 stopped. The constants stay
`ALL_DONE`, `NOT_ALL_DONE`, `USAGE`; their comments gain the other commands'
reading. No new constant unless a test needs a name.

### What phase C takes over

`Line` is the suite's whole face to the command line: fw-liberator-n4q.3
moves `batch`, `starts` and `report` out of `run` into the core one at a
time, and `ready` shrinks as the device becomes one notion. Nothing here
needs undoing for it.

## 4. Callers

Go on working unchanged (each checked against the new rules):

| Caller | Line | Note |
|---|---|---|
| `tools/repo/remote_tree.py` `PREP` | `--device D --stub-cloud --first-instance N starts[ --again]`, plus ` --groups`, ` --only S`, ` --pack F`, ` --unpack F` appended; Beken/ESP8266 `starts --first-instance N...` | fine |
| `remote_tree.py run` (docs) | `--stub-cloud --first-instance {first} batch all.txt.2` | fine; reads the `.exit` status |
| `tools/repo/fault_gate.py lists` | `SUITE [--kind KEY] list gate [small]`, environment for the runner | fine; output must stay byte for byte (proof, section 8) |
| `tools/repo/emulator_check.py check_beken` | `tools/beken/emulator/fault_suite.py check [--instances N,M]` | fine |
| `.github/workflows/firmware-update.yml` | `prep`; `list openbeken > f`; `batch f` piped to `tee` under `pipefail` | fine |
| `tools/repo/update_firmware.py`, `public_devices.py` | messages naming `prep` | fine |
| `docs/testing.md`, `docs/emulator.md`, `docs/updating-firmware.md`, `docs/cloud-stub.md`, the two emulator READMEs | every example line read | fine but one: below |
| `tests/repo/test_fault_gate.py`, `tests/beken/emulator/test_fault_suite.py`, `tests/espressif/emulator/esp8266/test_fault_suite.py` | `main([...])` with `list`, `prep-update`, `batch`, `status`, `share`, `check`, `found` | statuses kept; see tests |

Change with it:

- `docs/testing.md#the-fault-suites`: the statuses of every command (section
  3), "options go anywhere, and one given to a command that does not take it
  is refused", `--help`. Its `spread` example if Q1 is taken.
- `docs/emulator.md` line about `list gate` keeps; nothing else.
- The three docstrings (usage).
- Anyone's habit the new rules refuse: `--first-instance` or `--times-from`
  on an Espressif command that ignored it; words after `report`/`found`;
  `--help` as a way to get exit 2. None is written in the docs, workflows or
  tools. No fallback for older checkouts' habits is wanted in test tooling.
- Tests that read the mains' source or shape:
  `tests/repo/test_emulator_instances.py` (looks for
  `emulator_instances.add_first_instance(parser` in both suites: now in
  `fault_batch.py`, and the suites hold no `add_argument`);
  `tests/repo/test_saved_starts.py` `OptionTests` (moves to
  `test_fault_batch.py` with the options; the clash test through each main
  stays); `test_fault_batch.py` `test_status_takes_its_own_before_it_too`
  (patches `fault_status.main`); the made-up suite in
  `tests/beken/emulator/test_fault_suite.py` (around its `NAMED_LISTS={}`)
  gains whatever `line(suite)` reads; `tests/repo/test_fault_status.py`.

## 5. The parity test

In `tests/repo/test_fault_batch.py`, beside `EverySuite`. Three parts.

1. **The surface.** For each suite, `fault_batch.parser(line)` is read
   through argparse's own actions: each command with its words' shape, each
   option with its flags, dest, default, type, action, nargs and the
   commands that take it. Asserted:
   - with each suite's `own` and `without` taken out, the three surfaces are
     equal, and equal `fault_batch.COMMANDS` and the shared options;
   - every `Own` and `without` has a reason, and the set of them is the one
     **written in the test** (Espressif: `--device`, `--kind`,
     `--stub-cloud`, `--devices`, `spread`; runner: `check`, `--instances`;
     ESP8266 without `prep-update`; Beken's list `openbeken`). A new own
     option is then a change to the parity test, seen in review;
   - no own option has the flags or dest of a shared one;
   - no option takes more than one value (nargs None or 0): what lets the
     command stand anywhere (this is what fails today on `--devices`);
   - no `fault_suite.py` under `tools/` holds `argparse`, `add_argument`,
     `parse_args` or `sys.argv[` outside its `main`/`__main__` lines (read
     as text, as `test_emulator_instances` does now);
   - each command a suite has is in its docstring's usage, and none it has
     not.
2. **The exit paths.** One table of `(words, what is set up, status)`, each
   row run through each suite's own main by the `Batch` classes that exist
   (Espressif's rows get its `--stub-cloud --device` as now), asserting the
   table's status **and** that the three agree: no command; unknown command;
   `--help` (0); unknown option; each shared option on a command that does
   not take it; words after `report`, `found`, `prep`; `list`, `list quick`,
   `list gate small` (0), `list bogus`, `list gate bogus` (2); `share` with
   no numbers, a word for a number, an id the suite has not (2), good (0);
   `status` with no results (2), good (0); a missing FILE for `batch`,
   `starts`, `share`, `--ids` (2, nothing started); `starts` with ids the
   suite has not, some (0, said) and all (2); `starts --check` with a start
   not ready (1); a handler that raises SystemExit with text (1); the batch
   rows that exist. Each row also in two other word orders (options first,
   options last), generated, not typed.
3. **Shown to fail.** The builder tries each of these in a scratch worktree,
   commits none, and reports the failing test for each: an `add_argument` in
   one suite; an `Own` with no reason; an `Own` not in the test's list; an
   own option named `--first-instance` with another default; a command added
   to one suite's `run`; one suite's handler returning 3 where the others
   return 1; a `nargs="+"` option; a command dropped from one docstring.

What it cannot see, said in its docstring: a difference inside a handler that
is not a status (what `report` prints), which is phase C's, by
`fault_compare`.

## 6. The leftovers from the comments

- **`starts FILE` drops ids the suite has not, unsaid.**
  `saved_starts.starts` filters them silently. It calls
  `fault_batch.asked(ids_file, every, command="starts")` instead (`asked`
  gains the word its lines begin with): said and left out; a file of only
  such ids refused, exit 2, before an instance is claimed. The runner's
  `starts` claims its instances before it calls `saved_starts.starts`: ask
  first (move the `asked` call, or the claim), so "nothing started" is true.
- **An ids file that does not exist ends in a traceback** (`batch`,
  `starts`, `share`, `status --ids`: all through `scenario_times.read_ids`).
  `parse` reads the file once for these four and gives `parser.error`
  ("FILE: cannot be read: <why>", `OSError` and `UnicodeDecodeError`): exit
  2, nothing started, one rule. `skip.txt`'s reader keeps its own quiet one.
- **`spread --devices A B` cannot have its command after it.** With one flat
  parser the cause is only `nargs="+"`. Recommended (Q1): `--devices
  MAC,MAC,...`, one value, as `check --instances N,M` is. Then no option on
  any suite takes more than one value, which the parity test holds.
  `docs/testing.md`'s example and the two tests at
  `tests/espressif/emulator/test_fault_suite.py` (`spread` cases) follow.

Found while reading, not in the comments:

- Espressif's `share` and `status` run before `--device` is read, so they
  use the S60's scenarios whatever device the list is for: `share` of
  another device's list can refuse ids as "not scenarios of this suite", and
  `status` with no `--ids` counts against the S60's. Q3.
- `saved_starts.claims_none` is dead but for its test.
- Espressif's docstring does not list `share`.

## 7. Commits, in order

Each alone passes `tests/run.py` and `tools/repo/lint.py` (as
`docs/testing.md` says to run them), tested in a throwaway detached worktree
from a clean shell, its exit status read on its own. Work in a worktree of
your own; signed; no attribution lines; stage file by file.

1. **The bekensim suites read their command line through `fault_batch.main`.**
   `Command`, `Own`, `Line`, `parser`, `parse`, `main` and the `list`,
   `share`, `status`, `found` handlers; the `starts`/`batch` options moved
   from `saved_starts`; `fault_status.main` without a parser; Beken's
   `line()`; its `add_options`, `WITH_OPTIONS`, per-command parsers gone.
   Behaviour changed (Beken, ESP8266): `--help` 0, no/unknown command a short
   error, `list gate bogus` 2, words after `report`/`found` 2. Tests: the
   surface part for the two runner suites, unit tests of `parse` on a
   made-up `Line`, the moved `OptionTests`. Docs: the statuses paragraph.
2. **Espressif reads its through it too; `command_first` goes.** Its
   `line()`, `ready` from the old main's middle; `--first-instance`,
   `--times-from` refused where not used. The full parity test (parts 1 and
   2 over three suites). Docs: "options go anywhere", the docstrings.
3. **An ids file that cannot be read is a wrong command line, and `starts`
   says the ids it leaves out.** Section 6, first two.
4. **`spread --devices` takes its devices as one word** (if Q1 is agreed),
   with the "no option takes more than one value" assertion switched on
   (until then that assertion names `--devices` as its one exception, with
   this issue's id).
5. **Espressif's `share` and `status` are of the device asked for** (if Q3
   is agreed): both listed among `--device`'s commands, `ready` before them.

Net size: the two mains, both `add_options`, `command_first` and the
duplicated `share`/`status`/`found`/`list` blocks (about 230 lines) against
about 150 in `fault_batch` and two `line()` of 20-25 lines. The builder
reports the real before/after counts (tools only, and tests apart).

## 8. Proof

- **Unit:** section 5, and the whole suite at each commit.
- **Lists, no emulator, before and after, byte for byte:** `list`, `list
  quick`, `list gate`, `list gate small` on each suite, `list openbeken` on
  Beken, `--kind sonoff-pow-elite list gate` on Espressif (the gate's sample
  kind's key as `kinds.py` has it), and `fault_gate.py lists` into a scratch
  folder: stdout and the `NOT_YET` stderr line equal. Line counts at
  1655c523d for a first glance: Espressif 1377 / 1250 / 1300 / 114; Beken
  767 / 652 / 707 / 62; ESP8266 918 / 738 / 820 / 101.
- **Emulator, short, needed.** Reason: Espressif's `ready` moves the code
  that picks the device, the results folder and the first instance, and the
  unit tests mock those; a batch writing to the wrong folder or instance
  would pass them. On a test machine, the stub only, a few minutes a suite,
  instances clear of other sessions', each run's status read on its own,
  each emulator stopped after by its exact name:
  - each suite: `starts --check` (0 or 1, no traceback); a batch of one
    quick scenario with the options before the command, then one with them
    after and a made-up id in the file: 0, the left-out line, the rows in
    the folder the same command wrote to before the change (Espressif:
    `suite-stub`, and a non-S60 device's own folder);
  - each suite: `batch no-such-file` and a file of only made-up ids: 2, and
    `docker ps` shows nothing started;
  - Beken: `check --instances N,M` started from `emulator_check.py` for one
    Beken device (its first way is enough to see the instances taken);
  - `remote_tree.py HOST prep NAME FAMILY` once a family (it appends
    `--groups`, `--pack`, `--unpack`): the starts command still parses.
  No verdict can move: nothing inside a scenario changes. So no gate run
  (`fault_compare`) is asked; say so when closing.

## 9. Risks

- **`parse_intermixed_args` across Python versions.** Its handling of `--`
  changed between 3.12 and 3.13. Espressif already depends on it and
  `test_a_file_after_two_dashes_is_the_file` holds it, so run the unit suite
  on the oldest and newest Python the test machines and workflows have
  before landing.
- **"Given" is "not the default".** `--first-instance 1 list` passes
  unrefused. Harmless; say it beside the rule rather than add
  `argparse.SUPPRESS` defaults.
- **Espressif's `ready` order.** Keep today's statements in today's order;
  the emulator proof is for this.
- **Tests that patch module names late.** `line(suite)` must read the suite's
  names at call time (lambdas or built per call), or
  `mock.patch.multiple(suite, scenarios=...)` stops working.
- **Import cycle** `saved_starts` <-> `fault_batch`: avoided by moving the
  options (section 3). If another cycle shows, the fallback is the two
  callers of `saved_starts.starts` passing the ids already asked.
- **Other branches in flight** (fw-liberator-34s on Docker failures and the
  watches, fw-liberator-qml on the meter) edit the same two big files
  elsewhere: this touches only their last 100 lines, `starts`' first lines
  in the runner, and the docstrings' usage blocks. Rebase, do not merge.
- **Help length.** `--help` prints a 80-160 line docstring then the options.
  Accepted: it is what the runner printed for any mistake until now.

## 10. Questions for the maintainer

- **Q1. `spread`'s devices.** (a) `--devices MAC,MAC,...`, one word, as
  `--instances N,M`; (b) `--device MAC` repeated, as `--only` and
  `--times-from` are; (c) leave `nargs="+"` and say the command goes before
  it. **Recommended: (a)**: the smallest change to what is typed, and it
  makes "no option takes more than one value" true of every suite, which is
  the rule that lets options stand anywhere.
- **Q2. `--help` and a wrong command.** Help exits 0 and prints the
  docstring with the options; a wrong or missing command gets argparse's
  short error, not the docstring. **Recommended: yes** (section 2). The
  other way (the runner's: the docstring and 2 for all three) keeps a habit
  but hides the error.
- **Q3. Espressif's `share` and `status` by device.** Take `--device` /
  `--kind` so they use that device's scenarios, in a commit of its own.
  **Recommended: yes, for `--device` and `--kind` both**; it falls out of
  `ready` running before every command, and today's answer for a non-S60
  list is wrong or refused.
- **Q4. `share` stays strict about ids the suite has not** (exit 2), while
  `batch` and `starts` leave them out and say so. **Recommended: keep**, with
  the reason beside it (section 2); making it lenient is a one-line change
  if the spread lists of several devices are ever shared by one suite call.
- **Q5. The device as an option on the bekensim suites** (`--kind KEY` in
  place of the environment setting). **Recommended: not here.** It changes
  `remote_tree.py`, the gate's `Run` and the workflows, and phase C settles
  what a suite's device is. It is recorded in the test's list of kept
  differences, so it is not forgotten.

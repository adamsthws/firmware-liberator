# How the tool is tested

Three layers, each catching what the one before cannot:

1. **Unit tests** - fast, with no device: each piece on its own.
2. **The emulators** - a virtual device running its real Sonoff firmware
   ([emulator.md](emulator.md)): whole conversions, and every fault the
   suites below put in their way.
3. **Real devices** - what no emulator shows: real flash, real radios, real
   timings.

## Unit tests

```sh
python3 tests/run.py
```

This runs the tests side by side, in about 11 seconds on six cores, where one
after another (`python3 -m unittest discover -b -s tests`) they take a minute,
mostly waiting. Only what fails is shown, with what the test printed: `-b`
does the same for unittest, whose tests otherwise print the tool's own lines
among its dots.
`python3 tests/run.py autoflash.test_output` runs one module (or a class, or
a test), `python3 tests/run.py espressif` one directory's tests, and
`--shuffle` all of them in a random order, to find a test that passes only
after another.

The unit suite and the linters have been run in the dev container; its
emulators claim their instance numbers and cores in the lock folder it shares
with your computer ([more](technical-details.md#the-dev-container)).

They cover the tool's decisions (which route, what to ask, when to try
again, what counts as done), with the device and the network stood in for,
and the parts that must be exact: the plans the device carries out, the
update protocols, image checks and pins, what is kept and what never is.

The helper's core, its C code the same for every chip, is tested here too:
`tests/repo/test_helper_core.py` compiles it with your C compiler (`cc`,
`gcc` or `clang`) against a made-up device in `tests/repo/helper_core/` and
runs its C tests, under the address and undefined-behaviour sanitizers where
they build: `core_tests.c` with an Espressif chip's layout and the ESP-IDF
layout rules it is built with, once for each place an Espressif bootloader may
be and once as a platform short of room would build it (`SMALL_PLATFORM`);
`beken_tests.c` with the BK7238's layout as the helper is built with it
(`firmware/helper/libretiny/src/layout_libretiny.c`), a made-up bootloader's
FAL table striped where the S61's has it; and `http_tests.c`, the core's own
HTTP server over your computer's loopback, its timeouts shortened.
`tests/repo/test_stock_store_reader.py` does the same for the reader of Sonoff's
Beken store (`devices/shared-esphome/ef40.h`), which the helper, OpenBeken's
driver and ESPHome are built with: on stores made up by `tools/beken/ef40.py`,
it must find what that finds. `tests/repo/test_openbeken_first_start.py` starts
OpenBeken's driver, with each device's table, against a stand-in for OpenBeken
(`tests/repo/openbeken_driver/`): over every combination of the settings, Sonoff's
store and the installer's record a device may have, and with the power cut at each
write. `tests/repo/test_two_pin_relay.py` runs the steps
OpenBeken's driver works a relay two pins drive in
(`tools/beken/openbeken/autoflash_relay.h`), held to Sonoff's by the emulator check's
own judge of such pins (`pull_in_problem`). Where there
is no compiler they are skipped; on GitHub's runners, which have one, a missing
compiler fails. Two runs at once from two checkouts were seen to hang their
zig builds, zig waiting in a futex for hours; the cause is not proven. What
holds whatever it is, is the stop: a build still running after
`BUILD_TIMEOUT` (in `tests/repo/test_helper_core.py`), all its tries
together, is stopped with everything it started, failing its test by name,
and nothing a run starts outlives it (`tests/subprocesses.py`) - a run ended
by SIGTERM or SIGHUP (an ssh session dropped) included, as by Ctrl-C; only
SIGKILL skips that, and on Windows only the build's own tree is stopped.
zig's builds go into a cache of the checkout's own, `.cache/zig-tests/`,
kept between runs (unless you set `ZIG_GLOBAL_CACHE_DIR`), rather than the
one zig shares across the computer: two checkouts share nothing, but two
runs at once in the same checkout share that cache. zig's first build in an
empty cache makes its own libraries too, which on a busy machine takes longer
than `BUILD_TIMEOUT`: so `tools/repo/remote_tree.py`'s `send` has a tree on
another machine build once before any test is run there
(`tests/fill_zig_cache.py`).

A test of the core is a C function in `core_tests.c` or
`beken_tests.c`, named in its `TESTS`; it reaches the core's own functions and
state, the core being included whole, and what both share is `harness.h`.
Every bug the tests or the fault suites have found has a test that fails
without its fix.

The `emulator-check` workflow runs them on Python 3.12.10, the portable Python
the start scripts install and most conversions run on, and on 3.10, the
oldest the tool runs on: a Mac's own Python may be older than 3.12, as may one
already installed where the portable one cannot be had.

A newer Python passes code the oldest cannot run, and CI's run on the oldest
says so only after a push. Before one, run them on it yourself:

```sh
python3 tools/repo/oldest_python.py
```

It tests what `HEAD` holds, in a clone of its own, in the official image of
the oldest Python with the packages CI installs, so it needs Docker. The tests
run side by side there too: about a minute in all, once the image is pulled.
The `newer python` linter finds the commonest of it at each commit.

### Where a test goes

`tests/` mirrors `tools/`: a module's tests sit where it would be, named for
it:

| Under test | Its tests |
|---|---|
| `tools/autoflash/runner.py` | `tests/autoflash/test_runner.py` |
| `tools/autoflash/routes/espressif/onward.py` | `tests/autoflash/routes/espressif/test_onward.py` |
| a package's own `__init__.py` | `test_<package>.py`, inside the package's tests |
| a script, such as `emu.sh` | its whole name with `-` and `.` as `_`: `test_emu_sh.py` |

A test across several modules, or of the whole repository, is named for what
it holds instead: in `tests/repo/`, or listed in `NOT_MIRRORED` in
`tests/repo/test_layout.py` with the reason. That test fails on a test module
that is neither mirrored nor listed.

### Side by side, in any order

`tests/run.py` runs each test in its own turn on one of many processes (two a
core, or as many as the memory free then holds at `WORKER_MEMORY` each, if
fewer; or `-j N`), in an order unittest never uses, so a test must pass
whatever ran before it in its process and beside it in the others. A test
still running after 60 seconds (`--timeout`; the longest takes about 10) is
stopped, reported with where each of its threads was, and fails the run. A
process that ends under its test - the system kills one when short of memory -
ends the run, which names the test and what ended it.

2,000 runs in a row passed, each in a new random order, on Python 3.10, 3.12
and 3.14 and on 2 to 64 processes. The rules below come from what the first
runs found. The time limit is there for a hang like the one in a test
server's `shutdown()` that once waited for ever: seen only once, its cause is
not known, and the limit would now show where it was.

When you write a test, keep it safe to run this way:

- **Leave nothing behind** in a module, a class or the environment: patch for
  the test (`mock.patch...start()` with `addCleanup`), and put back what the
  code under test keeps for a process's life. A bundle's recovery image left
  in memory, or a question left unanswered for the next test's
  `output.start()`, each broke a test that ran after.
- **Write nothing in captures/.** Each process's tests have a folder of their
  own in its place, `AUTOFLASH_CAPTURES`, which `records.CAPTURES` and every
  path into it are made from, so a test never touches your devices' records.
  A test that leaves anything there fails with LEFT IN CAPTURES, naming it:
  write in a temporary directory of the test's own, or remove what it makes.
  `tests/repo/test_captures_root.py` fails on a path into captures/ made any
  other way.
- **Keep a port** you picked as free. A server given one is started again on
  another if it cannot bind it, and a check that nobody answers keeps the
  socket bound but not listening, so a connection is refused at once and no
  other test can take the port meanwhile.
- **Share nothing across the whole computer** - its sleep inhibitors, a fixed
  port, a file outside the test's own temporary directory - unless the tests
  sharing it are in `TOGETHER`, with the reason.
- **Reach nothing beyond this computer**: stub what the code under test asks
  of a device, eWeLink or anything else on the network. A made-up private
  address can be a real device where the tests run, so any connection beyond
  loopback fails the test that made it, naming the address, even where the
  code catches the error (`tests/no_network.py`, switched on in each test
  package's `__init__.py`).
- **Write in no repository but the test's own**: git's own variables, which
  it hands a hook or `git rebase --exec`, name a repository whatever the
  directory, so a test's `git init`, `git config` and `git commit` once wrote
  in the real one. None the tests start with is kept, and neither your git
  config nor the system's is read (`tests/no_inherited_git.py`, switched on
  beside `tests/no_network.py`).
- **A test of a public dump fetched** reads it where the emulator fetched it
  into your `captures/` and skips without it; under `tests/run.py`, whose
  tests have a captures/ of their own, it always skips. Run it alone once
  the dump is fetched: for Sonoff's boot.bin being the boot_v1.7 the probe
  was tried on, `esp8266-emu.sh flash`, then
  `.venv/bin/python -m unittest tests.espressif.test_esp8266_boot`.

To soak them again after a change to how tests share anything:

```sh
for i in $(seq 200); do python3 tests/run.py --shuffle -j 24 > soak.txt 2>&1 || { grep -m1 seed soak.txt; break; }; done
```

The loop stops at the first failure and prints its seed; `--seed N` with the
same `-j` runs that order again.

### How much they test

Neither measure below is a gate or a target: a test written to raise one
tends to test the stand-ins, not the tool. They point to a decision no test
takes both ways, or a check whose reason no test asks about, for you to judge
what is worth a test there; what only the emulator or a device can show is
tested there.

**Coverage** says what the tests run. The `emulator-check` workflow writes it
into its summary by file; on your computer, with what each file misses:

```sh
.venv/bin/python -m coverage run --branch --source=tools -m unittest discover -b -s tests
.venv/bin/python -m coverage report --sort=cover -m
```

`--branch` counts each way an `if` can go; without it, a line run once counts
however its condition went.

**Mutation testing** says whether the tests would notice a mistake. A tool
([mutmut](https://mutmut.readthedocs.io/)) changes the code one small way at
a time - `>` to `>=`, `or` to `and`, an error's message to `None` - and runs
the tests on each change; one they all still pass is a mistake nobody would
see. It takes minutes and asks for judgement, so run it by hand, never in a
hook, on a module that decides something costly once its tests are written.
It runs in a copy of the checkout with its own virtual environment (mutmut
needs pytest, which runs unittest's tests as they are):

```sh
work=$(mktemp -d)
git ls-files -z | tar --null -T - -c | tar -x -C "$work"   # not git archive: it leaves out tests/ (.gitattributes)
python3 -m venv "$work/.venv"
"$work/.venv/bin/pip" install mutmut==3.8.0 "pytest<9"   # 3.8.0 reads a pytest 8 attribute
cat > "$work/pyproject.toml" <<EOF
[tool.mutmut]
source_paths = ["tools"]
only_mutate = ["tools/autoflash/plans.py"]
pytest_add_cli_args_test_selection = ["tests/autoflash/test_plans.py", "tests/autoflash/routes/espressif/test_helper.py",
                                      "tests/autoflash/routes/espressif/test_tasmota.py"]
also_copy = [$(git ls-files | cut -d/ -f1 | sort -u | grep -vx -e tools -e tests | sed 's/.*/"&"/' | paste -sd, -)]
EOF
cd "$work" && .venv/bin/mutmut run && .venv/bin/mutmut results
```

`only_mutate` is the module, and the tests every file that uses it (`grep -l`
its name in `tests/`): leave one out and mutmut reports the code only that
file reaches as "no tests". `mutmut results` lists each change that survived,
and `mutmut show NAME` what it changed.

mutmut names a mutant by its file's path (`tools.autoflash.plans...`) and
matches it to what the tests import. So a module the tests import by bare
name (the Beken tools in `tools/beken` and its emulator's in
`tools/beken/emulator`, which `tests/beken/test_wifi_migrate.py` and
`tests/beken/emulator/` put on `sys.path`) is mutated from a copy at
`src/<name>.py` in the work copy, the test's path changed to `src`.

Some changes can never be caught, as they change nothing: in `Plan.check`,
`length <= 0` and `length <= 1` never differ, every length being whole
sectors. Say so in the commit that adds the tests, so the next run's reader
need not work it out again.

**A fake clock that starts at 0 hides a mistake.** With `start` at 0,
`time.monotonic() - start` and `time.monotonic() + start` give the same
answer, so a test whose fake clock starts there never sees the sign go
wrong. Start one at a value other than 0. A mutation run over
`tools/autoflash/` on 10 November 2026 (every module with a mirrored test,
each against that test, then against every test covering the line) found
this in several tests; they were fixed where found, and others may share it.
Of its 6,759 changes, 1,679 survived; the tests then added caught 770 of
those, and no bug was found. The rest were judged to change nothing, or only
on-screen wording or a timing constant, so a later run can leave those kinds
out. Modules without a mirrored test, and everything outside
`tools/autoflash/`, were not mutated.

`plans.py` shows what the two measures tell apart: with 92% of its lines
covered, 144 of 634 changes survived, 31 in `Plan.check`, whose refusals were
tested only as some `PlanError`, and its limits only past them. With each
refusal's reason and each limit now tested from both sides, 117 survive,
mostly in the plans it builds, which the emulator runs whole.

### Waiting for a run on another machine

A suite on another machine - the unit tests, or a fault suite in a tree
`tools/repo/remote_tree.py` sent there - runs for minutes or hours. Wait for
it with `tools/repo/wait_until.py`, never a `pgrep -f` loop: the shell ssh
runs a quoted command in has that command as its own command line, so
`ssh HOST 'until ! pgrep -f "tests/run.py"; do sleep 15; done'` finds its own
shell and waits until someone kills it. `wait_until.py` waits on what the run
leaves - the `.exit` file `remote_tree.py run --detach` writes when its command
ends, a line in its log, a PID - for at most `--timeout` seconds:

```sh
tools/repo/remote_tree.py HOST run try --detach -- .venv/bin/python tests/run.py -j 2
    # output: ~/autoflash-trees/try.runs/WHEN-PID.log
ssh HOST 'python3 ~/autoflash-trees/try/tools/repo/wait_until.py --timeout 1800 \
    exists ~/autoflash-trees/try.runs/WHEN-PID.log.exit && cat ~/autoflash-trees/try.runs/WHEN-PID.log.exit'
```

Its `gone --match REGEX` leaves out itself, the shells it runs in and other
waits, so it can name a process by its command line safely (another shell
holding REGEX still counts, such as the one another wait was started in);
`line FILE REGEX` prints the
line it waited for. `--help` lists the rest, and the exit statuses: 1 is a
time-out, which says what it was still waiting for. The `self-matching`
linter finds such a loop in the repository's scripts, and the Claude Code
hook in `.claude/settings.json` (`tools/repo/claude_bash_guard.py`) refuses an
assistant's command holding one, saying what to do instead.

## The website's tests

```sh
cd website && npm test
```

They test the site and the API and admin Workers
([website/README.md](../website/README.md)), and run some of the tool's own
code against the API: the readouts and offers it sends (`readout*.py`), the
reports it makes (`report_data.py`, from which `tools/repo/report_schema.py`
writes the schema the API holds them to). They need Node 22.13 or newer,
the first with `node:sqlite` without a flag (the website workflow uses the
newest 22), and no packages installed beforehand.

The pre-commit hook runs them where what is staged touches the website, a
file of the tool they import or read, or `report_schema.py`, or removes or
renames a Markdown file, of which the site makes a page: the list is
`website_paths` in `.githooks/pre-commit`, which `tests/repo/test_lint.py`
holds to what the tests import and read. Like the helper core's C tests,
they run on what is staged, and a failure stops the commit; without Node
they are skipped, saying so. What those modules import in turn is left to
the website workflow: its `build` job runs them on every pull request, a
check `main` requires.

## Linters

```sh
tools/repo/setup-dev               # once: creates .venv, installs the linters (and test helpers)
python3 tools/repo/lint.py all
```

The linters find what is likely wrong in the code before the tests run it:
the pre-commit hook on the files a commit changes, and the `lint` workflow on
every file.

| Linter | On | Looks for |
|---|---|---|
| compile | Python | what parses yet will not compile, which no linter sees: more than 20 blocks nested in one function, say (CPython's limit before 3.13); CI also runs it alone on Python 3.10 (`lint.py compile`) |
| newer python | Python | what came in a Python newer than the oldest the tool runs on and is easy to use out of habit - `TestCase.enterContext`, `tomllib`, `typing.Self`, `except*` - which a newer Python runs without a word; the list is in `tools/repo/newer_python.py` |
| [ruff](https://docs.astral.sh/ruff/) | Python (`.ruff.toml`) | undefined or unused names, likely bugs, a text file opened without `encoding=`, syntax newer than Python 3.10 |
| [shellcheck](https://www.shellcheck.net/) | shell scripts | unquoted expansions, mistakes in tests and traps, what `sh` does not have |
| portable shell | the shell scripts that run on your computer, not only in a container or on Linux | what macOS's bash 3.2 and BSD tools do not have, which Linux runs without a word: `mapfile`, an array that may be empty expanded under `set -u`, GNU `sed -z`, `find -printf`, `rsync --ignore-missing-args`, `sha256sum`; the list, and the scripts left out, are in `tools/repo/portable_shell.py`. `tests/repo/test_portable_shell.py` runs the scripts' help, argument checks and shared functions under bash 3.2 (Docker) |
| self-matching | shell scripts and Python | a `pgrep -f` or `pkill -f` whose pattern matches the command line of the shell running it - one in a command handed to `ssh` or `bash -c` - so that it finds itself: a wait on it never ends ([more](#waiting-for-a-run-on-another-machine)); `tools/repo/self_matching.py` |
| [actionlint](https://github.com/rhysd/actionlint) | the workflows | wrong keys, expressions and types; shellcheck on each `run:` script |
| [zizmor](https://docs.zizmor.sh/) | the workflows, `dependabot.yml` | what an attacker could use: write access a job does not need, a value expanded into a script, a token left in the checkout; with `GH_TOKEN` set (the workflow sets it), a pinned commit that is not the action's own, or a version with an advisory |
| [PSScriptAnalyzer](https://learn.microsoft.com/powershell/utility-modules/psscriptanalyzer/overview) | PowerShell (`PSScriptAnalyzerSettings.psd1`) | syntax Windows PowerShell 5.1 does not have, which every Windows runs `tools/windows-start.ps1` with; likely mistakes |
| `esphome config` | the ESPHome configs `firmware.json` builds, and the examples in [home-assistant-adoption.md](home-assistant-adoption.md) | what ESPHome would refuse to build, checked by the ESPHome image the next build uses (Docker) |

`compile`, `newer python`, `portable shell` and `self-matching` need only Python; ruff, shellcheck, actionlint and
zizmor come from `requirements/lint.txt`, pinned with their hashes.
The other two are installed apart ([setting up](../CONTRIBUTING.md#setting-up)):
PSScriptAnalyzer with
`pwsh -Command Install-Module PSScriptAnalyzer -Scope CurrentUser`, and
Docker for `esphome config`, which pulls its image the first time. Without
one, the hook skips it and the workflow runs it, but `lint.py all` fails.
`git commit --no-verify` skips them all. `archive/` is linted like the rest.

## The emulators

Each chip family's emulator runs a conversion with nobody at the keyboard
([unattended.md](unattended.md)) on an emulated device of its own, set up as
[emulator.md](emulator.md) says.

Nothing a run in an emulator says reaches the project's website: its report,
readouts, offers and sign-up are no one's. Each emulator's image sets
`AUTOFLASH_EMULATED`, so a run there is marked however it was started; a
Windows computer is marked while `windows_link.py` links it to one
(`EMULATOR_LINKED` in `tools/autoflash/hostsys.py`). A marked run sends only
to a server a test names (`AUTOFLASH_REPORTS_URL`, `AUTOFLASH_READOUT_URL`),
never the website: `hostsys.urlopen` refuses the website's address from it,
whoever asks. What each run came to goes to the admin view's own figures
instead ([Emulator stats](#emulator-stats)).

An emulator that stops by itself - on something it does not have, or a crash -
is started again by its device's supervisor, which looks to a run like the
device switched off and on. No suite or check passes with one: each reads the
device's serial output for it, through `tools/repo/emulator_stops.py`, and
says the line it stopped with - a fault suite's scenario and an attended one as
EMULATOR-STOPPED ([below](#reading-its-results-espressif)), a way of the emulator
check, a group of a helper check and the Home Assistant check as a failure, and
a starting device it happened to is not saved. The Espressif helper check's QEMU
has no supervisor: ended, it answers no more, and the check fails by that.

### The Espressif emulator

```sh
tools/espressif/emulator/unattended-test.sh --fresh --device=MAC -- --firmware esphome
```

`--instance=N` (1-99) runs several side by side, their eWeLink stages (up to
C2) taking turns on the real cloud ([below](#running-it-espressif)). Every direction is
tested from a device the tool converted, kept with what your computer
recorded about it (`--save`) and started from again (`--from`):

```sh
tools/espressif/emulator/unattended-test.sh --fresh --device=MAC --save=on-tasmota -- --firmware tasmota
tools/espressif/emulator/unattended-test.sh --from=on-tasmota --device=MAC -- --firmware esphome
```

The installer's own checks of what it is asked to write - a range read and
hashed, a write and an erase, each refusal by the status it answers with
(over itself, for another partition table, below the table unless the
bootloader or the table whole, past the flash, a request badly formed, bytes
spoilt or cut off on the way, a refusal before a 64 KiB body is read), where
`/info` says the bootloader is, and that part of an app in the other slot is
never chosen to start while a whole one is - are tried on each chip's
published build, started on its own in the emulator's QEMU with no cloud and
nothing of Sonoff's, and started again on the same flash where a check needs
it switched off and on. Its exit status is 0 only when every check passed:

```sh
.venv/bin/python tools/espressif/emulator/helper_check.py
```

The BK7238's are tried the same way in the Beken emulator, on its published
build staged in the public S61 dump's download slot and installed by the stock
bootloader: those every chip's helper passes (`tools/repo/helper_checks.py`,
shared with the Espressif check), then the layout's own (only the download
slot written: the bootloader, its FAL table's sector, the app and the device's
stores refused), the free heap with 64 KiB writes in flight, the whole flash
hashed with no watchdog restart and nothing changed outside the slot and the
app partition; ESPHome written into the slot as a plan writes it, the run's
record left as it is by `POST /restart` and by the bootloader installing
ESPHome; what the bootloader does with an image whose CRCs pass and whose hash
does not; Wi-Fi details given that do not join, are refused, join and are
heard, or join unheard; and with no Wi-Fi of Sonoff's, its own network, its
page and details given there, from a computer on the device's Wi-Fi. It runs
on emulator instance 81 unless given another (`--instance`), `--only GROUP`
for one group, in about half an hour:

```sh
.venv/bin/python tools/beken/emulator/helper_check.py
```

The ESP8266's are tried in the ESP8266 emulator, on the build a run sends (the
published one, or one of yours, `AUTOFLASH_ESP8266_HELPER_BUILD`), sent
a test device on Sonoff's firmware as eWeLink sends an update, so it starts as a
run's does, on the home Wi-Fi Sonoff's firmware saved. Three groups, `--only
GROUP` for one. `retry`, about seventeen minutes: with the home network's router off, the
helper raises its own network and the station on it, standing in for your
computer, joins; no try of the home network comes while it stays joined,
over at least one whole retry period of the chip's own time; once the
station leaves, half way between two tries, the next comes on its period,
finds the home network still gone and raises the helper's own again; with
the router back, the try after joins it, having surveyed its one access
point once (`helper_checks.own_network_retry_checks`, shared, so another
chip's check can run it). The tries are judged by the chip's own time, its
log's stamps, which an emulator may run slower than the computer's clock.
The router and the station are driven through `tools/repo/access_point.py`,
the one interface each emulator's engine is to offer for them ("One access
point, two engines"): bekensim's control port here and in the Beken
emulator; QEMU's, in the Espressif emulator, offers none yet. How a group of
checks is run and said is `helper_checks`' too (`group_main`), as the Beken
helper's checks run.

`layout`, a few minutes, on the POW R2's flash, laid out for 4 MB: the
helper finds the SDK's parameters at its end and chooses Sonoff's firmware
again there, the 4 MB is read whole and hashed, and the device is back online
on Sonoff's firmware after a restart; then, started by eboot as the way back
starts it, it refuses every write until it is told the layout, and writes past
1 MB and at the parameters once it is; and with a boot.bin that names another
map in sector 0, it writes nothing but the right one over it. `record`, a few minutes, on the B1's,
which keeps Sonoff's earlier record: the helper joins the network the record
names and Sonoff's firmware comes back online; and with the record's word
spoilt it raises its own network.

```sh
.venv/bin/python tools/espressif/emulator/esp8266/helper_check.py
```

### The Beken emulator

```sh
tools/beken/emulator/beken-emu.sh --fresh device
tools/beken/emulator/beken-emu.sh computer tools/autoflash/cli.py run --unattended --env-file captures/tool.env --firmware esphome
```

The tool runs in the device's own copy of this checkout (`work/`), so the env
file is that copy's `captures/tool.env`, a made-up eWeLink account for the
local stub ([more](emulator.md#using-it-beken); the fault suite writes one there).
`--instance N`, given to both commands, runs several side by side with
nothing shared. A device keeps its flash from run to run until `--fresh`, and
the fault suite's `prep` keeps devices on each firmware to start from
([below](#the-beken-fault-suite)).

### The ESP8266 emulator

```sh
AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=sonoff-s20 tools/espressif/emulator/esp8266/esp8266-emu.sh flash
AUTOFLASH_ESP8266_EMU_FLASH_DEVICE=sonoff-s20 tools/espressif/emulator/esp8266/esp8266-emu.sh --fresh device
tools/espressif/emulator/esp8266/esp8266-emu.sh computer tools/autoflash/cli.py run --unattended --env-file captures/tool.env --firmware tasmota
```

As the Beken emulator's: the computer is the same, its env file the copy's
`captures/tool.env`, and `--instance N` to every command runs several side by
side. The device the setting names, given to both of the first two commands,
decides the Sonoff app the first writes over the test flash's, the one
published for its model, and the product its account at the stub names
([why](emulator.md#using-it-esp8266)). Its fault suite is
[below](#the-esp8266-fault-suite); its check, `tools/repo/emulator_check.py
DEVICE`, runs the Beken suite's `check` on it
(`tools/espressif/emulator/esp8266/check.py`), its logs in
`captures/emulation/device-check/DEVICE/`, every device's app, the S20's
too, from published files.

## The fault suites

Each emulator has a fault suite, which puts every fault in the way of every
step, in every direction. The two work alike, and are laid out alike.

A scenario converts a saved device and brings its fault at a point of the
step under test ([where a fault lands](#where-a-fault-lands)). The tool is
then run again as a person would, switching the device off and on or joining
its own network where the run says to, until the device is converted or four
runs have failed. A fault that never happened is NOT-FIRED, never a pass; one
whose point never came is NOT-REACHED.

### Where a fault lands

Every fault lands at a point found by what the run and the device say as they
go, never by the time since its step began: a slower emulator, a busier
computer or a faster chip moves nothing. Both suites follow their points with
`tools/repo/fault_points.py`. A point is marks, each looked for after the one
before it:

- **The run's events** (`events.jsonl`, below): a step begun or done, a point
  inside it (`phase`), and `moved`, a share of a transfer gone between the
  computer and the device, told in steps of `output.MOVED_STEP` percent by
  every upload, download the device fetches, flash read and block-by-block
  write (`output.MovedShare`).
- **The device's serial output**: Tasmota's own lines as its settings are
  reset and it restarts, the helper's lines as each write begins, as each sector of the bootloader or
  the partition table is erased, and as it is done
  (`firmware/helper/core/helper_core.c`), and Sonoff's firmware starting.
  It is not all text: seen in the emulator, ESPHome's commands to the Dual
  R3's and the POWCT's CSE7761 meter come out in the serial log too, bytes
  that are not UTF-8. The suites read it one character a byte
  (`fault_points.Stream`), so where a point began is the byte it began at.
- **The run's log**, for a run of an earlier release, which writes no events.
- **The backup's stop and its read on** (`backup-stopped`, `backup-resumed`),
  and the installer given the Wi-Fi on its own network (`give-wifi`,
  `given-joined`), by which the suite judges the backup cut part way and
  follows the own-network faults.

A run's end-of-run check of the relay has a point of its own on every
firmware's check, once the device has answered its first ask and before the
switches (`fault_points.end_check`, the `end-check` phase): both suites use it
for the same faults, so a device gone part way through the check is waited
for there ([below](#what-it-covers-espressif)). So has a conversion's read of
Sonoff's settings (`fault_points.settings_point`), over in a second or less.

So a fault "at 40%" of a step that moves data lands once 40% of it has moved;
one in a step that moves none, a wait for a firmware to start or a check of
it, lands as the step begins; and the moments in between that matter have
names of their own (`@named`, `@inside`). A step that ends before its point
came, its fault not brought, is **NOT-REACHED**: a finding of its own, the
scenario's notes saying what it waited for. The tool is run again all the same,
with no other fault brought, and a device not converted after four runs is a
failure as any is. Where what never came is the kill that sets a scenario up
(`installer>sonoff`, Tasmota put back), nothing under test was tried: that is
said after its one run, whatever the device ended on, unless it cannot start or
the run crashed. A scenario that runs again keeps its earlier attempts' records,
so the batch runs it again, as any not passed.

From outside the emulator a fault takes hold up to a second and a half after
its point, too late for a short step, or a write of a few milliseconds. So the
Espressif suite follows its points inside the emulator, the same file run there
by its own Python, which brings the fault's first moment the moment its point
is reached (`fault_points.FIRST_MOMENT`): the power cut, the router off, the
computer off the network, its network weak, or a signal to the run (sparing
itself, whose own command line names what it signals). The suite does the rest,
and ends it. Where the watch's answer is lost, or says its action failed,
whatever it may have done is undone and the fault noted as not applied
(`Scenario.undo`): NOT-FIRED. A watch whose answer was lost may still go: it is
told to stop first, which it looks for before each thing it does, and the
Espressif suite waits for it to be gone, so that nothing comes on once that is
over (the Beken suite does not wait: a watch between its look and what it does,
milliseconds, may still do it). Begun by the suite still are a
second run, the account signed in to again, the full disk and the seven
restarts, at points with seconds to spare, and a changed packet, chosen from the
transfer under way. The Beken suite, and the ESP8266's on its runner, follow
their points from outside, but for a write cut's, which arms bekensim's cut
there, on the device's control port, the moment its mark comes (`cut-at`), and
the end-of-run check's.

A fault takes hold a moment after its point, and a short step may be over by
then. Every suite takes the time it took hold (`fault_points.Landing`), kept in
its row's notes (`took_hold`, the epoch of each of its faults), and one after
its step's end, or its run's, is MISTIMED, run again. The Beken and ESP8266
suites do so in `bring`: by the results kept, some three in ten power cuts at
90% of a Beken update (`esphome>openbeken:E1@90`, `outdated>esphome:U1@90`),
which is done half a second after that point. The Espressif suite does in
`hold` and `note_landed`, by the events of the run the fault came in: a power
cut or a crash at one of the helper's writes is held to that write, by the next
one's event, and by the helper's own lines as it came: one meant during a write
that was done by then is too late, though the next has not begun; a second run
is held by when it was refused, and one never refused is the tool's failure,
whatever the step. A fault that never says it took hold is NOT-FIRED. The few
not held so are named, each with what shows it instead, in its `NOT_HELD`: a
changed packet by when it was found changed; the device's new address, which
comes after its step by design; and what is the run's own option, or the
device's state before the run. The kill that sets a scenario up
(`installer>sonoff`, and Tasmota put back) is held to its own step too, its
time the first in `took_hold`: one that came late left the device elsewhere
than where the scenario starts, so it is MISTIMED though the fault under test
landed.

What stays timed is what a fault itself lasts - an outage of 30 s, the
computer asleep for 10 minutes, a weak network for a minute - from its point,
and the limits a suite gives up after, such as how long a run of the tool may
take. Each suite has its own: an Espressif run (a scenario's, or a prep's) an
hour (`RUN_LIMIT` in its `fault_suite.py`), a Beken run 1500 seconds (its own
`RUN_LIMIT`; the run is in a container, the computer's, killed once it is over).
An Espressif run is a process group of its own (`tools/repo/process_group.py`),
which holds what it starts, unless a process leaves the group itself; Docker's
containers are not in it. Over its limit, the group is told TERM, then KILL
after `TERM_WAIT` seconds, and is given `KILL_WAIT` seconds more to go; the
run's log names the limit and says whether processes of the group were left.
What a run leaves in its group when it ends is stopped the same way. Being
outside the batch's own group, a run is stopped by the batch when the batch is
told to stop with TERM ([below](#running-it-espressif)) or Ctrl-C. In either
suite, no run is started after either: a scenario does not try again.

A result row says its fault came at a point (`fault_verdicts.POINTS`); a pass
from before, its fault timed by a share of the step's usual length, is read
but not taken as done (`fault_verdicts.done`), and a batch runs it again.

Both suites take a device as converted when the last run says so: its
report's result is Converted (or Updated), or it found nothing to convert
(`fault_verdicts.run_result`, `converted`). That is the run's own word, given
only once every step of its route is done, so a suite need not know each
route's steps, nor put together the records of runs that each did some of
them - a run started afresh part way, one switched to the other firmware. Where
the device ended is judged apart, by asking it.

**Tried alike everywhere.** Each kind of fault, and each way a readout ends
without reading the device whole, is to be tried in every cell - a
conversion and a readout, in each family's suite - as the attended
scenarios are. `tools/repo/fault_coverage.py` holds the fault suites'
reasons: its `NOT_EVERYWHERE` gives the cells a fault can only be for, and
why (a Tasmota's safeboot, an ESP32's alone), its
`NOT_IN` a single cell one cannot be tried in (a fallback network in an S61's
readout, where nothing raises one), and its `NOT_YET` every cell a fault
could be tried in and is not yet, each group naming the issue that fills it
(an ESP8266's readout faults, fw-liberator-5z2). Both suites are checked by one module,
`tools/repo/suite_coverage.py`, and `tests/repo/test_suite_coverage.py` fails
on a cell missing from all of them, so a fault added to one suite asks for
the others, and on one tried since, so the list only gets shorter. It prints
the cells each situation is tried in, the attended scenarios' and the fault
suites', and the gaps:

```sh
tools/repo/suite_coverage.py
```

A run is followed by its events, not its words: `events.jsonl` beside its
`run.log`, a line as each step begins and ends, at points inside a step a
fault lands at, as each tenth and twentieth of a transfer goes, and as the person is asked to join a network, go back to
their own Wi-Fi, or switch the device off and on (`EVENTS` in
`tools/autoflash/output.py` lists them). Rewording a message cannot move a
fault or leave the stand-in person waiting. A run of an earlier release,
which writes none, is followed by its words.

Both suites run a batch the same way:

- `list` writes every scenario's id, for `batch` or `share`; `list quick` a
  routine run's, with outages only of the shortest and longest length
  (`QUICK_OUTAGES`). The other lengths have found bugs these did not, so run
  them all before a release:

  ```sh
  tools/espressif/emulator/fault_suite.py list quick > quick.txt
  tools/beken/emulator/fault_suite.py list quick > beken-quick.txt
  ```

  `list gate [small]` is the [parity gate's](emulator.md#the-parity-gate): a
  cover chosen by what each scenario tries (`tools/repo/fault_gate.py`).

- `batch` runs what has not passed yet, longest first so as not to end on a
  long one started last, by how long each last took (from the suite's
  results in `captures/emulation/*/`, and those kept from other machines);
  one never run counts as a typical one plus its fault's length.
- `batch` first makes the starting devices its scenarios begin from that
  are not ready: missing, made with other firmware than your checkout
  installs (each carries a `firmware.json` saying what it was made with; one
  with none is made again), or made from another starting device that is
  being made again, or has been since (`made-from.sha256` records that one's
  flash). Without them every scenario from a missing device would fail or be
  `NOT-FIRED`. Both suites do it through one module,
  `tools/repo/saved_starts.py`: the suite's `prep`, then `prep-update`, for
  those not ready only, each made under another name and put in place whole
  (a kill in between is put right by the next making of that device's), so
  one that fails leaves the device that was ready. A maker's runs are
  chains, each from a fresh device or a start saved already
  (`saved_starts.make_chains`): each chain runs on an emulator instance of
  its own, the batch's, as many at once as it has, a chain made from
  another's start once that one is made, each holding its slot only while
  it runs and waiting for room no more than `ADMIT_WAIT`. A chain that
  fails is said at once, naming its start; the others carry on, and the
  making ends naming each that failed and why. It takes a lock the tree keeps for
  each device's starting devices (`saved/.making-<device>.lock`). A batch
  holds it for as long as it runs, so a device is never made again under a
  batch reading it: a making waits up to `MAKE_WAIT` for the batches to end,
  and a batch up to `MAKER_WAIT` for a making, then refuses. A second batch
  of the device that finds the first making what it needs waits for it and
  uses what it made. `prep` and `prep-update` on their own take the same
  lock. What cannot be made here is refused at once, naming the command to
  run where it can; `batch --no-prep` refuses instead of making anything,
  naming each device, why, and the command that makes it, without waiting
  for a run making them. `starts [FILE]` makes them without running a batch,
  its chains on as many instances at once as the computer has cores for
  (the suite's workers setting where it is set), from `--first-instance`
  on (`--check` only says what is not ready; `--again` makes every one anew;
  `--only START` makes that one, and those it is made from, alone; `--groups`
  says them in the groups made apart; `--pack FILE` and `--unpack FILE` take
  ready ones from one tree to another, below); `--no-prep` is for `batch`,
  and the rest for `starts`. `prep` on its own runs its chains the same way.
  What differs between the families: [Espressif](#running-it-espressif),
  [Beken](#running-it-beken).
- A running batch leaves out each scenario named in `skip.txt` in its
  suite's folder (`scenario_times.SKIP`), one a line, from when the file
  names it: one found stuck, say, or moved to another machine.
- `share` splits a list between machines by the same times, so that they end
  together. After the list it takes each machine's number of emulators, and
  `--times-from` for each other machine's suite folders copied here (each
  machine keeps its own). It writes `all.txt.1`, `all.txt.2`, ..., one per
  machine to `batch`, with about how long each takes:

  ```sh
  tools/espressif/emulator/fault_suite.py share all.txt 4 4 6 --times-from second/ --times-from third/
  tools/beken/emulator/fault_suite.py share beken.txt 2 2 2
  ```

  Its estimate adds up each scenario's own time, so what passes between
  scenarios on a busy machine - waiting for room (`cpu_load`), emulators
  starting - is not in it: a full run on loaded machines took about 40%
  longer. `status` says how long is left by the pace each machine has kept.
- `status` says where a batch has got to, from the results files you give
  it, one a machine (a `results.jsonl`, or its folder: copied here, or on a
  mounted share), or with none the one written here last: each verdict's
  count, the scenarios not passed, and how many of the batch's (`--ids`
  the list it runs; every scenario without) are neither done nor run in its
  latest batch, with about how long they take at the machines' pace together
  over their last hour (`tools/repo/fault_status.py`):

  ```sh
  tools/beken/emulator/fault_suite.py status first/suite second/suite --ids beken.txt
  ```

- Before a machine that ran a batch is wiped, copy its results back to
  `captures/emulation/kept/NAME/` (`scenario_times.KEPT`), one folder a
  machine, laid out as its `captures/emulation/` is. `batch` and `share` take
  their times from it too, and `found` what it found. A tree
  `tools/repo/remote_tree.py` made there is fetched with more than its
  results ([Running it](#running-it-espressif)); a machine of your own, so:

  ```sh
  mkdir -p captures/emulation/kept
  rsync -a --prune-empty-dirs --exclude=/kept/ --include='*/' --include=results.jsonl --exclude='*' \
      HOST:REPO/captures/emulation/ captures/emulation/kept/NAME/
  ```

- A machine that tests from copies of this repository fills up with them,
  each holding gigabytes of emulator devices, and with the images earlier
  checkouts ran on. `prep` says so in one line where old checkouts beside its
  own, those images and `captures/` hold `HINT_AT` or more that can be made
  again. `tools/repo/prune_captures.py` lists them, and `--delete` clears
  them:

  ```sh
  python3 tools/repo/prune_captures.py --trees ~ --images            # what would go
  python3 tools/repo/prune_captures.py --trees ~ --images --delete
  ```

  A checkout unchanged for `TREE_DAYS` is cleared down to its backups, its
  suites' `results.jsonl` (for `batch`'s times and `found`), its devices'
  records, its readouts (`captures/flash-readout/`), its `.env` and its git
  repository. A backup goes only where it is a copy of a device's original in
  this checkout's `captures/devices/<mac>/`, every file the same by its
  SHA-256, as in `captures/`. One an emulator runs from, one a
  suite claims instances for, and one where git shows changes not committed
  are left alone. So is every git worktree (a checkout made with `git worktree
  add`): its repository keeps a record of it, so clearing its folder would
  leave every file in it showing as deleted, and someone may still be working
  in it. Those that look finished (old, nothing to commit, on `main`, no
  backup in them) are listed with the `git worktree remove` that takes one
  away, for whoever owns it to run. An emulator image goes when no container uses it and it was
  built from neither family's files in this checkout or one in use.

- `found` says, for each fault and length, how many scenarios have run it
  here and in what is kept, and which of them ever failed with the fault
  landed (`tools/repo/fault_yield.py`): a length that never finds what the
  others do not can go, as the 60 s outage did.

- The next scenario waits, up to half an hour, while this computer's load is
  over 1.5 a core (`tools/repo/cpu_load.py`), and says so: unit tests run
  beside a batch once took a 6-core computer's load to 28, and fresh devices
  never reached eWeLink. Run the unit tests elsewhere or between batches
  anyway.
- No more emulators run at once than the computer has cores for, whichever
  suite or check starts them (`tools/repo/emulator_cap.py`). The limit is the
  cores this process may use - its CPU affinity - counted as
  `cpu_load.EMULATOR_CORES` does: an ESP32-C3, an ESP8266 or a Beken device
  one, a classic ESP32 two, so "one emulator a core" holds across every suite
  and checkout. A computer limited some other way, by a container's CPU quota
  say, sets `AUTOFLASH_EMULATOR_CORES` to the cores it has: that lowers the
  limit and never raises it, and a value that is no whole number of one or more
  stops the run at its start.
  - Each scenario of both fault suites and the attended suite takes a slot
    before its emulator starts and keeps it until the emulator is stopped, a
    restart inside it included. A check holds its slots, all in one step, for
    as long as it runs (a process holds once); a maker of saved starts (`prep`,
    `prep-update`) takes each emulator's for as long as that runs, waiting for
    room no more than `ADMIT_WAIT` (`saved_starts.admitted`); and a helper check
    holds one for as long as each emulator it runs, from its start to its stop
    (`emulator_cap.admit`, `hold`; a slot is as wide as its chip, so the caller
    names the chip). Slots are lock files, kept with the claims in one folder
    for every user (`/run/lock/autoflash-emu`, in memory; see
    [emulator.md](emulator.md#several-at-once)), and those of a killed run are
    removed once found. A scenario that would take the computer past its
    limit waits until a slot frees, however long (or its batch is halted),
    saying what for and what to do about it, and again every ten minutes - but
    not for Docker: one that does not answer for ten minutes stops the run with
    a message saying so (`emulator_cap.DOCKER_SILENT_LIMIT`) - in a fault suite's
    batch, the scenario that waited is a HARNESS-ERROR row (`admission` in its
    notes: no slot was taken, nothing started) and the batch stops, saying why,
    since every later wait would fail the same; those
    waiting go in the order they came, so a wide emulator is not passed by
    narrow ones.
  - Emulators already running are never stopped. One running with no slot
    (another checkout's older suite, one started by hand, one a killed run left
    behind) counts as wide as the widest chip its family runs - two cores for an
    Espressif one, as its container does not say which chip it is - and the wait
    names it, with the `docker stop` that ends it. The API and the computer
    beside an emulator do not count: the one-emulator-a-core rule is measured
    with them alongside. A `test` subcommand's container of `beken-emu.sh`
    or `esp8266-emu.sh` does count, as it uses the CPU too. What is wider than
    the limit (one classic ESP32 on one core, or a check of several emulators)
    runs alone. The same instance asked
    for twice is a mistake and stops with an error.
  - What does not wait: `emu.sh`, `beken-emu.sh`, `esp8266-emu.sh`,
    `unattended-test.sh` and `windows-test.sh`, run by hand, start at once
    (they are counted once running, and make the suites wait). Docker not
    answering holds the next scenario back, saying so, for up to ten minutes,
    and stops an instance from being taken as free; a slow answer is asked for
    again before that.
- As each scenario ends, a batch prints one line, both suites alike
  (`fault_verdicts.batch_line`): the time, the emulator instance in
  brackets, the verdict and the scenario, such as
  `14:05:09 [81] PASS             sonoff>esphome:J2:cancel-new`.
- The next scenario waits too while the disk holding the results is short of
  space (`tools/repo/disk_space.py`, `FLOOR`), and says so; if it stays short
  for `LONGEST`, the batch stops, saying how much is free. A worker that dies
  of an error no scenario caught (a full disk, say) stops the batch as well
  (`tools/repo/batch_workers.py`): the others finish the scenario they have
  and take no other, and the batch exits non-zero saying why. Run the batch
  again once the cause is gone: it carries on from the scenarios not yet
  passed. A results row is written whole or not at all
  (`fault_verdicts.append_row`).
- A result's notes say how short of memory the computer was, and a failure
  while it was starved, when connections can fail with nothing wrong, is
  marked "memory-starved".
- A result's notes name the explained waits its runs went through (`waits`:
  the "wait" events `output.working` writes), such as `stopped-step`, a
  device still busy with a step a stopped run left: which scenarios reach a
  wait seldom met.

### The Espressif fault suite

`tools/espressif/emulator/fault_suite.py` has 1,377 scenarios on an S60,
1,361 on the copy whose helper starts in `ota_1` and so never moves
(`helper_moves`).

#### What it covers (Espressif)

**Directions.** The six conversions between Sonoff's firmware, Tasmota and
ESPHome (`sonoff>tasmota`, `sonoff>esphome`, `tasmota>esphome`,
`tasmota>sonoff`, `esphome>tasmota`, `esphome>sonoff`); `installer>sonoff`,
back to Sonoff's firmware from a device left on the installer (below);
`update>tasmota`,
official Tasmota updated from the release before; `update>esphome`, this
project's ESPHome updated from as an earlier release of the tool installed
it; and `nobackup>sonoff`, Tasmota to Sonoff on a computer with no backup,
which puts Sonoff's firmware together with the identity the device kept and
is faulted where it differs, at R1 and R2. A device whose identity only its
backup holds (a BASICR4: `Kind.ais_sdk`) has no `nobackup>sonoff`: there the
tool stops before anything is written, as it should, so R1 never comes
(`fault_suite.routes_out`). U6 is faulted only on a device whose meter
Tasmota calibrates there (`fault_suite.step_applies`): on any other it is
over as it begins, U5 having seen the new release rejoin, so a fault "in" it
lands on the run's report.

**Steps.** Each step that writes to or waits on the device, held to the
tool's own by a unit test.

**Faults at one moment of a step**, named as in scenario ids:

| Fault | What happens |
|---|---|
| `outage` | the network gone (the router off) for 5, 15, 30, 120 or 180 s |
| `weak` | a weak network: one packet in ten lost for a minute |
| `deviceoff` | the device's power off for 1, 5, 30 or 180 s; at F2 and L2 also kept off (`deviceoff-600`) through the run's wait for its upload's answer and its look after, until the run, finding the device answering as nothing, asks for it to be switched off and on (its "switch" event, `resend.Taker.restart`) - then switched on as asked - or 600 s have gone by: the run must ask, and convert the device itself (FAIL-NOT-REVIVED, by the rule every suite shares: `fault_verdicts.revive_problem`, `UNSEEN_OFF`) |
| `crash` | the tool and what it serves killed outright, as in a crash, and started again 1 or 180 s later; also 60 s at C2 and where the device raises a network of its own |
| `sleep` | the computer asleep for 10 minutes; also for 2 at the riskiest steps, at C2, and where the device raises a network of its own |
| `pcoff` | the computer off for 30 s or 2 minutes, then its run started again |
| `ctrlc-once` | Ctrl-C once, which must not stop the run (FAIL-STOPPED) |
| `cancel` | Ctrl-C twice, then carrying on (`continue`), starting again from the beginning (`new`, the tool's `--new`), or choosing the other firmware (`switch`); as after a `crash`, a device converted by the run it came in had none (NOT-FIRED: a stage ended between the two, which answered the first), unless that run obeyed neither (FAIL-NOT-STOPPED, though a later run converted the device) |
| `hangup` | the terminal window closed: the run must stop (FAIL-NOT-STOPPED), and the next must say why the last one stopped (FAIL-NO-NOTE), unless the window closed once the run had ended - its log says it was complete, or its report Converted - and the next finds nothing to convert |
| `corrupt` | a packet changed on its way, its checksum made good, so only the tool's and the device's own checks can tell; not at R2 (which only sees that Sonoff's firmware takes a connection) or U2 (which asks ESPHome its version and waits), as neither sends anything to change |
| `diskfull` | the disk filling during the backup (C3), the run's files held to 100 KB until it says one did not fit (NOT-FIRED if it never does): the run must never go on without all of it (FAIL-BAD-BACKUP) |
| `fallback` | the device falls back to its own setup network and the person joins it unasked: the run must find it there and carry on |
| `token-login` | at C2, the eWeLink account signed in to again beside the run: each login ends the one before |
| `badimage-once` | at S1, the helper's copy of itself sent spoilt where it moves first (`--simulate-bad-image S1`), which it refuses whole, and the run sends it again, whole (`helper.upload_helper`); else, at S1 and I1, a block of Safeboot or ESPHome sent spoilt, which the helper refuses by its hash and the run sends again at once; at X3 and L2, the helper as a move sends it, which ESPHome's update or Tasmota's safeboot refuses whole, and at F2 official Tasmota, which its safeboot refuses whole, the run sending either again itself, the safeboot restarted first (`resend.until_taken`). At each, the first run must convert the device (FAIL-NOT-SENT-AGAIN) (NOT-FIRED if it was never sent spoilt) |

A device that loses the home network raises its own at C3, S1, X3 and L2
(the installer, after 45 s; at X3 and L2 as it starts, sent from ESPHome or
Tasmota) and at I2 (ESPHome, after 1.5 to 2 minutes). From Sonoff's firmware, D5 and I1 or S1 are
written by the installer (the helper), so they go through its own network
just as C3 does: `ownnet-cut` and `ownnet-dropupload` at C3 take the run
there, the network joined unasked, and cut it off as the helper's writes
begin (its plan's first step's event, `WRITES_BEGIN`), or this computer back
on the home network once `DROPPED_AT`% of them has gone. `ownnet-given` keeps
the home network off until the run, asked to join the installer's own
network, gives the installer the Wi-Fi there (`installer.give_installer_wifi`,
its `give-wifi` event): the installer must join with what it is given and the
run carry on over it (its `given-joined` event): given the Wi-Fi and never joined with it is
FAIL-NOT-JOINED, and a run that never got as far as giving it NOT-FIRED. Where the home network stays off longer, as in
the 120 and 180 s outages, the installer does not join with what it is
given, says why, and the run carries on through its own network.
`ownnet-restart`, to Tasmota, cuts the run off as the helper, its writes
done through its own network, restarts into Safeboot, which cannot join the
home network yet and raises its own under the installer's name: the run
carried on must take it for S1 done (`helper.on_tasmota_safeboot`), never for
an earlier release's Tasmota part way.

The tool's own handling is the same at every step, so it is tried only at
the riskiest steps and C2 (`OWN_HANDLING_STEPS`), where each firmware is
first written from: `second-run`, a second run started while the first works, must be
refused (FAIL-NOT-REFUSED) without disturbing the first (FAIL-DISTURBED);
`ctrlc-apart`, Ctrl-C twice, apart, must not stop the run (FAIL-STOPPED;
both in its log, else NOT-FIRED); and
`ctrlc-countdown`, Ctrl-C at the run's question, must stop it at once
(FAIL-NOT-STOPPED).

**When** ([where a fault lands](#where-a-fault-lands), `point` and
`NAMED_POINTS`). Once 40% of the step's data has moved; in a step that moves
none (H1, I2, R2, U2, U6) as it begins; in F4 at the reset of Tasmota's
settings; and in D5 as it begins (`D5@start`, `AS_IT_BEGINS`), where the
helper is found and the device's record written, as D5 is done a moment after
its data has moved ([seen](#what-whole-runs-have-shown-espressif)). At the
riskiest steps (`CRITICAL`: where a firmware is replaced,
or a layout or firmware written) a 1 s power cut, a 30 s
outage and a crash also at 10% and 90% of the data (F4: as it starts, and as
it sends the template, `@start` and `@template`), and a power cut or an
outage followed by a second one in the same run as soon as the step's data
moves again (`double`, `second_cut`), as in the Beken suite: once the device
is back and being written to, or has been sent the data again. Only the
transfer the first fault landed in counts, and only data the tool reports
as moving a little after the device is back (`fault_points.moving_again`,
`output.MOVED_POLL`). F4 moves no data, so its second fault comes as the
tool sends Tasmota its template (`AGAIN_AT`), after a power cut. Not after an
outage, which leaves the device on: Tasmota takes its template at the save
it restarts into during the outage, and F4 only reads it back once the
outage is over, so there is no second moment to cut (`DOUBLE_NOT_AT`; seen:
NOT-FIRED 6 of 6, F4 done 2 s after the outage). If the step or the run ends
first, the next run brings the second fault at the scenario's point. A
double whose second fault never came has tested only one fault, so it is
NOT-FIRED in both suites, unless the run failed in some other way, which
then stands (`fault_verdicts.one_fault_of_two`). A changed packet
(`corrupt`) is one of what the step moves, its data under way and of its own
packets alone (`fault_verdicts.corrupt_filters`: 512 bytes or more, to the
device, or from it for the backup and a readout's read), so an answer beside
the transfer is never taken for it; in a step that moves nothing, or a few
sectors (`FEW_PACKETS`), one from the step's start. Where the device fetches
the transfer, only packets from the port it is served from are changed
(`output.MovedShare`'s `port`). The fault lasts until one has been changed or
the step is done, and the result's notes say what was, and what it was chosen
from (`corrupted`): where a step moves more than one thing, the first (at
`esphome>tasmota:S1`, the installer's copy of itself, not Tasmota's safeboot).
One found changed only once the step was done may be the next one's:
MISTIMED. None changed is NOT-FIRED at a step that moved data, which went by
before the filters were on, and NO-TRAFFIC only at one that moved none and
sent no packet long enough to change. That a fault was never tried is said
last, of a scenario nothing else failed, in every suite
(`fault_verdicts.untried`): a device not converted, or unable to start, is
FAIL or BRICK, whatever became of its fault. At the critical steps too, and
in a readout's read, the router gives the device another address once the step
is done (`readdress`, as the Beken suite's: `wifi-root readdress`): the device
takes it when it next starts, and the tool must find it there by its MAC. It is
NOT-FIRED unless the device moved; the suite's own checks follow it to its
lease, and its turns at the real cloud shut it off at every address it may be
at (both suites find it through `fault_verdicts.device_address`). Not after F4
or U5: nothing after them starts the device again (`READDRESS_NOT_AT`).

**Faults that take two things at once** (`composite_scenarios()`):

- The installer's own network, above (`ownnet-cut`, `ownnet-dropupload`,
  `ownnet-given`).
- The device switched off and on 7 times, which erases a Tasmota's settings,
  at F4 (`seven-times`).
- F4's Berry driver refused, so that F4 falls back to two restarts
  (`nohook-run`); a power cut or crash at F4's reset (step `F4rs`), as
  Tasmota's serial output says it: its settings erased (`@erased`), the
  device's name and template put in before the save (`@named`), and the
  restart (`@restarting`); and that fallback cut off by a second's power cut
  as the template is sent (`@sent`), once Tasmota has taken it (`@taken`)
  and as it restarts to save it (`@restarting`), which can leave it without
  one (`nohook-cut`, step `F4tp`).

**The helper's own writes** (`HELPER_WRITES`), from Sonoff's firmware: to
ESPHome the bootloader's write (`D5w`), the identity's (written first in
I1: `I1id`), ESPHome's first sector, written last of it (`I1hd`), and the
boot selection's set to ESPHome (`I1sel`);
to Tasmota the bootloader's, the helper's copy of itself where it moves to
`ota_1` first (`S1self`, on a device whose Sonoff firmware ran from
`ota_1`, as the S60's test copy did), the identity's (`S1id`), Safeboot's
(`S1sb`), Tasmota's settings' (`S1nvs`) and Tasmota's table's (`S1tb`); and
back to Sonoff's firmware from the installer (`installer>sonoff`: a
conversion to Tasmota from the saved start past D5 killed once S1 has
written Tasmota's settings over Sonoff's, `BACK_FROM`, then the tool run to
Sonoff's firmware with `--new`), R1's: the helper's move out of Sonoff's
slot (`R1self`, where it moves), the app's first sector cleared (`R1hc`), the
two halves of the rest of it (`R1app`, `R1rest`: `R1rest@after` is after the
app's last block), its settings (`R1set`), PHY data (`R1phy`), a BASICR4's
`fctry` and table at 0xC000 (`R1fc`, `R1tb`), the app's first sector,
written last (`R1hd`), and the boot selection (`R1sel`); a clearing, which the
helper says nothing of on its serial port, is cut only before and after it
(`erases`). Back on Sonoff's firmware, all of it but its settings, which it
writes to as soon as it runs, must be as the backup has it
(`sonoff_regions`), or the scenario is FAIL-NOT-WHOLE: the rule every plan keeps, its app made whole
last (`tools/autoflash/plans.py`). Each
starts at its plan step's own event (`<plan>-<what it writes>`, as
`esphome-identity`, `tasmota-safeboot`), and its points are where in the
write the helper says it is (`HELPER_POINTS`): a power cut before it begins
(`@before`), during it (`@during`), and after it (`@after`), and a crash
during it. The device must start the helper again, or ESPHome once
selected, or Safeboot once Tasmota's table is written, and the next run
carry on.

The tool asks the device what it has before each write, and sends nothing that
is there already, so there is a moment during a write only where there is
something to write. Where a route comes to a write and never makes it, no fault
during it is planned, only before and after it: `NEVER_MADE` in the suite names
each, with why, and `rest_untouched` the devices it is so of where that turns on
Sonoff's firmware. The same writes are cut on the routes that make them. A
`@during` that is MISTIMED each time it is run is first to be looked at for this:
its phase, in the run's events, with no `writing` line of the helper's for it.

**On the moves** from Tasmota (`tasmota>esphome`, `tasmota>sonoff`: the
helper in Tasmota's `app0`, `plans.onto_sonoff_layout`), I1's and R1's writes
by the event each begins with (`ONTO_SONOFF_POINTS`): in the first plan the
identity (`I1tid`), the app's first sector cleared (`thc`) and the first half
of the rest (`tap`); in the second the rest (`trs`), the settings from
Tasmota's safeboot's first sector on, the first write over Tasmota's boot
selection (`tsf`), then in front of it (`tfr`), PHY data (`tph`, cleared for
ESPHome), a BASICR4's `fctry` and table at 0xC000 (`R1tfc`, `R1tot`), the
app's first sector (`thd`), the boot selection (`tsel`) and Sonoff's table
(`ttb`). A cut after the selection is the table's `@before`, judged there by
the flash, so none is made after it (`BEFORE_THE_TABLE`). From ESPHome, the
helper beside it, S1's and R1's writes are cut as from Sonoff's firmware.
Tasmota put back where Sonoff's firmware cannot be put together
(`put_back_scenarios`): the way back from Tasmota with no backup cut first
(`PUT_BACK_FROM`), then run again with no identity to be had
(`--simulate-no-identity`) - handed back to Tasmota's safeboot (T2, as it
begins and as the helper restarts into it), or, Sonoff's settings over the
safeboot already, its safeboot and settings written again
(`plans.tasmota_under_helper`, cut at each write: `PUT_BACK_WRITES`). Carried on from another computer, a BASICR4's move
to Sonoff's firmware must stop, asking (`elsewhere_end`): its identity is in
its backup on the first computer alone, and no firmware is switched for the
person. It is judged as a converted device is - by whether the device starts,
its runs, what they left and whether its fault was tried - and one that did
not ask is FAIL-NOT-ASKED. A move from ESPHome cut before R1 is the
exception, as the tool's `sonoff.put_back` has it: ESPHome is still whole
beside the installer, and the run must restart into it.

A cut inside the bootloader's few sectors, or inside Tasmota's table's one
sector, is a moment no order of writes can make safe: there the cut during
the write is `@inside`, once the helper says a sector of it is erased, and
the power is cut inside the emulator the moment it does. A sector is written
in less time than a look takes, so from the write's start the emulated
device is run a moment at a time, held while the watch looks
(`fault_points.Slowed`), for every `@during` and `@inside` alike. The device
must then be unable to start: **EXPECTED-BRICK**, and only where the cut is
shown to have landed inside the write, and was meant to - by the flash itself,
read as the write's point begins and once the power is cut (`cut_in_flash`: the
table's first entry, written last, not there yet; the bootloader not yet the
one `firmware.json` pins), as the serial output's last line can be a moment
behind. The bootloader's `@before` is as D5 begins: its write follows its own
plan step's event by a request or two, sooner than a cut can come. Every power
cut at the helper's writes is held to where it landed (`fault_points.where_cut`,
and the flash for the bootloader and the table): one that came elsewhere than
its point is MISTIMED if the device was converted, and any other brick is
BRICK, one inside such a write that was meant for before it included. A cut
after any other write is after it by its point alone, the next step's event:
the next write may have begun in the same moment.

**D5's record failing** (`D5:recordfail-once`, both routes from Sonoff's
firmware, `--simulate-record-failure`): D5's first write of the device's
record, saying Sonoff's firmware is written over, fails. D5 must write
nothing until it is there, tried again by itself: its bootloader written by
the same try is FAIL-WROTE-FIRST (`record_first`), and the run must convert.

**The network gone inside the end-of-run check** (`end:outage-30` and
`end:outage-120`, on `tasmota>esphome` and `esphome>tasmota`,
`fault_points.END_CHECK_ROUTES`; a full run's alone, as neither is a routine
run's length; `END_CHECK_FAULTS` says why both): the router off once the device
has answered the check's first ask, so the switches after it find the device
gone. The check must wait for it to answer again (`report.answer_wait`) and
pass: ESPHome's check, through its web API, and Tasmota's, through its
commands, which OpenBeken's shares (the Beken suite's routes there). It is
brought from inside the emulator as the point comes, on every family's
(`FIRST_MOMENT`): the check of a device with no meter is over in 0.2 s,
before a router switched off from outside is (seen on a BASICR4: NOT-FIRED,
both ways). None is listed for a device whose check switches no relay: one
with none, or that drives a motor.
FAIL-CHECKS if it says the relay could not be checked or did not switch.
A run back to Sonoff's firmware checks through eWeLink, waiting for the
device to show online first, and is not faulted there. The ESP8266 suite's
has the device itself off there too (`END_CHECK_FAMILY_FAULTS`), not tried
on the others yet (fw-liberator-er0). A check that
passed though no run waited for the device once it was under way (the run's
`answered` event, after its `end-check`) was over before its fault came:
NOT-FIRED, in every suite (`fault_verdicts.end_check_missed`). A device slow
to answer the check's first ask is waited for before that, which counts for
nothing.

**The backup cut off part way** (`C3:outage-120` at 25 and 75%,
`BACKUP_CUTS`), on both routes from Sonoff's firmware: the router off long
enough for the helper's tries at a range to run out, and for it to raise its
own network, which the run reads on through. The backup must go on from the
range it stopped at; one that came through all the same is NOT-FIRED. Every
scenario's run is held to it: a backup that stopped part way and was read
again from its start is FAIL-BACKUP-RESTARTED.

**The read of Sonoff's settings cut off** (`C3@settings-read`, on
`sonoff>tasmota`, `fault_points.settings_scenarios`): a conversion carries
inching, interlock and a motor's setup as the device has them now, read off it at
its backup step whenever its backup was taken (`sonoff_kept.hold`). So each of
these begins on a device read out first, and given a setting in the app since
(`go_settings`, through the stub, so none is for the real cloud). The faults are
those every suite tries at each of its steps (`SETTINGS_FAULTS`), brought as the run
tells the read (its `settings-read` phase), a second or less of it. And
`C3@settings-kept:crash-1-then-changed`, to each firmware: the tool killed once the
settings are read and in the device's record, the device switched off and on, which
starts Sonoff's firmware, still whole, and the setting changed once more there before
the run is carried on. However it went, a converted device must have the setting it was
given last, asked of its new firmware: its backup's, or none, is FAIL-OLD-SETTINGS, said
though the fault was never tried; and each file of its backup must be as the readout
left it, or it is FAIL-BAD-BACKUP (`fault_verdicts.settings_verdict`). One that could
not be read out or given its setting tried nothing, and is NOT-FIRED, the notes saying
why (`set_up`). None is listed for a device with no inching to set, or one that drives a
motor.

**A conversion carried on from another computer** (`crash-1-then-elsewhere`,
at each step the helper runs: `C3`, `D5` and `I1` to ESPHome; `C3`, `D5`,
`S1self` and `S1` to Tasmota, `ELSEWHERE_STEPS`): the tool killed once 40%
of the step's data has moved, then this computer's records of the device's runs, its
`device.json` and any backup a run took, taken away, as on another computer -
each copied beside the scenario's log first, into `first-computer/`, every
file checked against its SHA-256, and none left behind
(`fault_verdicts.as_on_another_computer`, which a readout's
`sonoff-elsewhere` uses too), the firewall rules the runs left open closed
first as their own computer's next run would (`fault_verdicts.go_elsewhere`,
both families' suites) - and the tool run again with no firmware given.
The device's own record of its run (`tools/autoflash/run_record.py`) must
carry it on: asked which firmware is FAIL-ASKED-FIRMWARE, not carried on by
the record FAIL-NOT-CARRIED, ending on another firmware than the run began
for FAIL-WRONG-FIRMWARE, and with no backup taken by the runs after
FAIL-NO-BACKUP (`fault_verdicts.elsewhere_problem`): a whole one where
Sonoff's firmware was still whole at the cut - at C3, or the device's record
saying so (as it does cut in D5 before D5's own record) - else one of what
was still Sonoff's will do. Past these steps the device runs the
firmware it went to, which says what it is. `S1self`, the helper moving to
`ota_1` with its record, is left out on a copy whose helper starts there (the
`ota0` copy, the classic ESP32s'), as are the cuts in its move: by the slot
the device starts Sonoff's firmware from, the helper going beside it
(`helper_moves`) - a public dump's test copy's recipe, made or not, or else the
device's backup, never a start a batch makes, so a batch lists the same
scenarios before its copy and starts are made as after.

**The helper's writes riding out the network by themselves** (`blips-3`,
`lossy-phase`, at S1, I1 and R1, `BLIP_STEPS`): two 3 s outages, at 10% and
at 90% of the plan's data - at S1 and I1 of the helper's plan (`BLIP_PLAN`),
not its move into its other slot that may come first - or one packet in ten
lost from 10% until the step is done.
The step must not be tried again: a plan started over from its first block
is FAIL-RETRIED here - of a phase the blips or the loss came in, the first blip
alone included: ones never brought are NOT-REACHED or NOT-FIRED, however many
runs the conversion took.

**Converted devices left as a user's device once was**, then run to each of
the three firmwares:

- **On Tasmota's own safeboot** (`lostapp-factory`). An ESPHome factory image
  (bootloader, partition table and app, for a serial flasher) is uploaded
  through Tasmota's page, as a person who once asked about it had done.
  Tasmota switches to its safeboot for a file that big, the safeboot writes
  it over Tasmota, and the device starts the safeboot from then on. Run to
  Tasmota, the tool must put Tasmota back (FAIL-NOT-PUT-BACK); run to ESPHome
  or Sonoff's firmware, it sends its installer through the safeboot as from
  any Tasmota, and must convert the device. The suite writes the image over
  Tasmota itself, with the emulator off, as a real safeboot would: the one
  in the emulator was seen to say the upload worked and write nothing. In
  `lostapp-switched` the device
  is only switched to its safeboot, Tasmota unharmed, and must be started
  again, never written over (FAIL-REPLACED).
- **Without its template** (`notemplate-generic`). The saved Tasmota is given
  the generic template and an MQTT host, as a person might, so it switches
  nothing. The tool must recognise it (FAIL-NOT-UNTEMPLATED), never
  take it for ESPHome and send it an ESPHome update, which no Tasmota takes
  (FAIL-ESPHOME-UPDATE-TO-TASMOTA), and, staying on Tasmota, give it the
  template alone, keeping the MQTT host (FAIL-SETTINGS-LOST).
- **In a boot loop** (`bootloop-fallback`, to Tasmota only). Tasmota started a
  sixth time in a row within 10 s of the last start goes over to its fallback
  module (Generic, unless the device's template is set there) and switches
  nothing. The suite sets that module as Tasmota would, as the emulator loses
  Tasmota's count of starts at every restart; the device must end on its
  template (BAD-TEMPLATE). Restarting it for real would cost its settings
  too: Tasmota counts each start ending before 8 s as a quick power cycle, and
  at the seventh erases everything, its Wi-Fi included.
- **In ESPHome's safe mode** (`safemode-ten`). The saved ESPHome is switched
  off as soon as it answers until it starts in safe mode, as it does after
  ten starts in a row each stopped within a minute (a count kept in flash, so
  the emulator keeps it too). Safe mode, like an earlier release's mover,
  has only Wi-Fi and the update service, for five minutes. The tool must
  recognise it and wait (FAIL-TAKEN-FOR-PART-WAY), never take it for a device
  left part way by an earlier release.
- **On a build of its own** (`ownbuild-replaced`, to ESPHome). The saved
  ESPHome is given a build of its own through its update service, as an
  ESPHome builder that adopted it installs one: the published build with its
  build time an hour later (`tools/repo/own_build.py`), which is how the tool
  tells one, with no toolchain needed. A run must say it is the device's own
  and leave it be (FAIL-NOT-REFUSED, FAIL-REPLACED-UNASKED); a run with
  `--replace-own-build` must put the published build back
  (FAIL-NOT-REPLACED), its calibration kept (FAIL-CALIBRATION-LOST).

**Runs left by an earlier release** (`legacy`, on an S60 only, the one device
those releases knew), run from another tree with `unattended-test.sh
--code=DIR`. Such a release keeps its records in `captures/plugs/`, which
your checkout's tool renames to `captures/devices/` as it carries the run on;
the suite reads either.

- `legacy-v1.2.0`, `legacy-v2.0.2`, `legacy-v3.2.0` (`LEGACY_STARTS`):
  that release's tagged files (1.2.0's with only
  `tools/espressif/emulator/legacy/v1.2.0.patch` on top, to point them at
  the cloud stub) convert a device fresh from Sonoff, and your checkout's
  tool runs over the same captures, as after an update. At step `start`, the
  device that release converted is taken to the other firmware or back to
  Sonoff (OLD-RUN-FAILED if the release did not convert it). 1.2.0 is the
  last release before 2.0.0's renames and installed only Tasmota; 2.0.2 the
  last before the firmware the tool installs changed; 3.2.0 the latest.
- A run such a release left part way is not carried on: the tool stops
  before writing anything and says to finish it with the release that began
  it (`EARLIER_PART_WAY` in `tools/autoflash/routes/espressif/source.py`), so
  the suite starts no earlier release's run part way.
- The run that takes such a device on ends on your checkout's Tasmota or
  ESPHome, updated in the same run: FAIL-NOT-LATEST if the device ends on
  another (its ESPHome release asked of its API).

**Readouts** (`sonoff>readout`, `tasmota>readout`), timed from the points in
`readout`'s events, as it takes no step of the tool's:

- A device fresh from Sonoff's firmware read out unattended, found as for a
  person who does not know its address; also with the device switched off for
  a second or the network gone for 30 s, once 40% of the flash is read, and
  in putting Sonoff's firmware back as it starts, by its serial output.
- The computer crashing mid-read, also with the tool then run, the bridge
  still running, before the device is switched off and on: to Sonoff's
  firmware, to a readout, or to Sonoff's firmware without this computer's
  records of the device's runs, as on another computer
  (`fault_verdicts.as_on_another_computer`, as a conversion's
  `crash-1-then-elsewhere`). None may be taken for an unfinished conversion
  (FAIL-TAKEN-FOR-CONVERSION): a readout writes no record of its run on the
  device.
- In the read, each kind of fault a conversion's step has, as the fault
  suites try every kind in a readout too (`READOUT_MORE_FAULTS`): Ctrl-C once,
  twice apart, or twice then carried on or started anew; the window closed;
  a second run beside it, which asks eWeLink for the device before it is
  refused; the computer asleep for 2
  minutes or off for 30 s; a weak network, a changed packet, the disk full;
  two power cuts or outages running; the home network gone long enough for
  the bridge to raise its own, joined unasked; and the eWeLink account signed
  in to again. Each is judged as at a conversion's step (FAIL-STOPPED,
  FAIL-NOT-STOPPED, FAIL-NOT-REFUSED, FAIL-DISTURBED, NO-TRAFFIC), but for
  why a closed window stopped the last run, which is said as an unfinished
  conversion is offered back, and a readout never is. Not Ctrl-C at its
  countdown: a readout asks about a Ctrl-C at its next question, not at a
  stage's end, and an unattended one asks none.
- The reader sent spoilt (`start:badimage-once`, the tool's
  `--simulate-bad-image readout`): Sonoff's updater refuses it, the run
  stops, and the next sends it whole.
- After each, the readout is run again as a person would, and **passes** when
  a run kept `readout.tar`, unsent (the suite gives it no API, `--no-api`), holding every file
  [readouts.md](readouts.md#what-is-in-one) lists for an Espressif device,
  the whole flash matching its own hash check (FAIL-READOUT), and the device
  ends answering as Sonoff's firmware (FAIL-NOT-SONOFF, or BRICK if its serial
  output ends as a device that cannot start does).
- The readout with no fault (`sonoff>readout:start:none-unattended`) is sent
  to the API beside the emulator instead, and judged by what the API was
  asked and kept, as a readout of every device's runs are, below
  (`fault_verdicts.readout_api_problems`): asked `/wanted`, sent, and kept
  whole in the API's store (FAIL-NOT-ASKED, FAIL-NOT-SENT, FAIL-NOT-STORED,
  FAIL-READOUT), nothing kept unsent (FAIL-KEPT-UNSENT). What the API was
  asked and kept is copied beside the scenario's log (`...-api/`).
- A readout of a device on Tasmota, given its address, must keep its first
  stage alone - the firmware eWeLink offers, its manifest naming Tasmota and
  its memory not read (FAIL-READOUT) - end with no failure (FAIL-EXIT), send
  the device nothing (FAIL-SENT), and leave its Tasmota and template as they
  were (FAIL-DISTURBED).

**A readout of every device** (`sonoff>readout-all`, on the stub only):
`readout --all` unattended on a device fresh from Sonoff's firmware, among
made-up devices the stub lists beside it (`AUTOFLASH_EMU_STUB_OTHERS`), which,
not emulated, get only the first stage. Readouts go to the API Worker's own
code ([as `unattended-test.sh` sends them](unattended.md#in-the-emulator)) in
its own container beside the emulated computer, so nothing of the suite's
computer, such as its Node or firewall, comes into it. The accounts:

| Account | Beside the device | Tests |
|---|---|---|
| `mixed` | two other devices | the plain case; also the device switched off for a second, or the computer crashing, once 40% of the device's flash is read, which comes last, stopping the run there; it is run again, as a person would, until one finishes |
| `alike` | three alike in product, firmware model and version, and one not | the API keeps one of the three from one sender |
| `enough` | two others, with the device's product and one other's in the API's `ENOUGH` | those are thanked and not kept |
| `many` | seven | enough first stages to reach the API's limit, lowered to one readout a minute however slowly they come (NOT-FIRED if no run was answered 429) |

Each run is judged by what the API answered and kept, never by its rules,
from its `requests.log` and store, copied beside the scenario's log
(`...-api-N/`) before the next run starts it afresh. It **passes** when, in
every run:

- each device read out, and in a finished run every device in the account, was
  asked `/wanted` once (FAIL-NOT-ASKED);
- every one answered wanted was sent until answered 201, a 429 sent again -
  all but the device a stopped run stopped on (FAIL-NOT-SENT);
- none answered not wanted was sent (FAIL-SENT-UNWANTED);
- each readout answered 201 is in the API's store (FAIL-NOT-STORED), the
  device's holding every file of a whole readout (FAIL-READOUT);
- no readout was kept unsent (FAIL-KEPT-UNSENT);

and the last run finished (FAIL-NOT-FINISHED), and the device answers as
Sonoff's firmware at the end (FAIL-NOT-SONOFF).

**Another device.** A test copy of another device, from its public dump
([adding a device](adding-a-device.md)), runs the suite too, the device taken
from the copy's record and its results in a folder of their own
(`suite-stub-sonoff-th-elite`, say), with the device's own step lengths.
On any device but the S60,
the runs of earlier releases and `update>esphome` are left out, and
`update>tasmota` too until `firmware.json` pins a Tasmota release before the
current one for its chip (`fault_suite.routes_out`). The TH Elite has 1,256
scenarios, its helper starting in `ota_1`; the BASICR4, its helper starting
there too, with its fctry and its table at 0xC000 to write back and no
`nobackup>sonoff`, 1,221.

**One list across devices.** Devices of a chip list many of the same
scenarios - the four classic ESP32s ready now list the same 1,256 - and most
of those run the same code of the tool's on the same flash on each, so give
the same verdict on each. `spread` makes each device's list with every
scenario they share in one list alone, dealt out longest first to the device
with least to do, and the rest left with their device:

```sh
tools/espressif/emulator/fault_suite.py --stub-cloud spread \
    --devices 12:34:56:e3:2d:01 12:34:56:e3:2d:03 12:34:56:e3:2d:02 12:34:56:e3:2d:07
tools/espressif/emulator/fault_suite.py --device=12:34:56:e3:2d:01 --stub-cloud \
    batch suite-stub-sonoff-pow-elite.txt   # and each other device its own file
```

It writes one file a device in the current folder, named for the device's
results folder (`suite-stub-sonoff-pow-elite.txt`), and says how many of the
device's scenarios are in it and how many are its own alone; `spread quick`
does the same for a routine run's. Each scenario's length is as long as it
took here, and in each other machine's suite folders copied here that
`--times-from` names, as for `share`. A scenario run on one device is in that
device's results only. What a scenario turns on decides whether it is shared
(`fault_suite.share_classes`): it is the device's own unless its step and its
fault are both named as shared, so a scenario added later runs on every
device until it is named, and a unit test holds every scenario to one class
alone:

- **The device's own**, in every device's list: wherever its Sonoff firmware
  has a part - eWeLink's send and the backup (C2, C3), a readout, Sonoff's
  firmware starting again (R2), or put together with no backup
  (`nobackup>sonoff`, and the way back to it carried on on another computer,
  `-then-elsewhere`) - as each device's firmware is its own; and what a
  person does to the firmware it went to, its own ESPHome build or Tasmota
  template (`lostapp`, `notemplate`, `bootloop`, `safemode`, `ownbuild`).
  Each device's end-of-run checks, of its relays and meter, are held on
  these: the 307 a classic ESP32 keeps convert it to every firmware and back.
- **Its layout**, shared by devices with the same partition table and the
  helper starting in the same slot, which each device's start past D5 says
  (`spread` refuses a device with none saved for the cloud it is run for, so
  `prep` each first): the helper's writes, the backup's and
  each firmware's place in the flash - D5, S1, I1, I2, L2, X3, R1, T2, U1 and
  U2. The POW Elite and the POWCT share these; the TH Elite's table is its
  own. On a route from Sonoff's firmware, a cut at D5, or in S1 or I1 before
  Sonoff's firmware is written over, leaves that firmware the next start: it
  starts, and is sent the installer again through eWeLink, as at C3fb. Each
  device's own C3fb scenarios hold that part of its Sonoff firmware's, so
  these are shared all the same.
- **Tasmota's layout**, which S1 writes alike on every device of the chip,
  Tasmota being the chip's own: F2, F4, H1, U5 and U6 on a route that ends on
  Tasmota. A switch refused at one of them (`cancel-switch`) is shared by the
  device's layout instead: run again with `--new` to ESPHome, it moves onto
  the device's own layout (`plans.onto_sonoff_layout`).

Those last two are shared only where the tool takes the same path for each
device (`fault_suite.device_path`): the same chip, and alike in keeping its
Sonoff identity in its backup alone (`Kind.ais_sdk`), in having a motor
mode, which the tool asks of every Tasmota and ESPHome a run finds
(`Kind.motor_mode`, `motor.note_running`), and in its meter calibrated as
the S60's, by Tasmota at F4 and U6 and given to ESPHome at I2
(`Kind.calibrated_as_s60`); and a DualR3's test copy set up to drive a motor
(`public_dump.MOTOR_COPIES`) takes a path of its own, the motor carried
across. Every other field of `Kind` says why it changes nothing of the path
(`fault_suite.OFF_THE_PATH`), and a unit test fails on a field in neither.
So the DualR3 shares nothing and runs all of its list, in relay mode or
driving a motor, and the S60 and the BASICR4 share nothing either: 1,361
and 1,221, of which 333 and 271 are their own. Spread across the POW Elite,
POWCT, TH Elite and DualR3, the four lists of 1,256 come to about 783, 785,
1,073 and 1,256 (the dealing goes by each scenario's length): 3,897 runs
instead of 5,024, and with the DualR3's motor copy beside them, 5,141
instead of 6,268.

The Beken suite runs one device, the S61 (`check` runs the Basic Gen5 apart),
so it has no list to spread.

**Which slot Sonoff's firmware runs from** shapes the routes. On the S60's
public dump (`public_dump.DUMPS`, its test copy `12:34:56:e3:2d:f0`) it runs
from `ota_1`, its boot selection at its second sequence, as after an update
from Sonoff: the installer goes into `ota_0` and ESPHome into `ota_1`; to
Tasmota the installer moves itself into `ota_1` first (`S1self`). The classic
ESP32s' test copies run Sonoff's firmware from `ota_0`, as a device fresh from
the box does, so there the installer starts in `ota_1` and does not move.

A second S60 copy, `12:34:56:e3:2d:f1` (`public_dump.COPIES`, made with
`public_dump.py --copy ota0 sonoff-s60`), runs Sonoff's firmware from `ota_0`:
the dump's two apps swap slots and `ota_0` is selected, so the installer goes
into `ota_1` and never moves (its `S1self` scenarios are left out). The dump's
`ota_0` holds an earlier release of Sonoff's firmware (built October 2023,
reporting 1.1.1), which verifies and, selected, starts on the later
release's settings and comes online on the stub. The copy runs the later
release all the same, as the first copy does, so the two differ only in the
slot; each keeps the other release in its other slot, as an updated device
does, and the update at C2 writes the installer over it.

Run the suite on either copy by its MAC. Its results are kept apart, in a
folder named for the copy (`suite-stub-ota0`, from `test_copy` in its
`device.json`), and its saved starting devices too, as every device's are
(`@sonoff-s60-2df1`, [below](#running-it-espressif)):

```sh
python3 tools/espressif/emulator/public_dump.py --copy ota0 sonoff-s60
tools/espressif/emulator/fault_suite.py --device=12:34:56:e3:2d:f1 --stub-cloud prep
tools/espressif/emulator/fault_suite.py --device=12:34:56:e3:2d:f1 --stub-cloud batch all.txt
tools/espressif/emulator/fault_suite.py --device=12:34:56:e3:2d:f1 --stub-cloud report
```

`--device=12:34:56:e3:2d:f0` runs the first copy, into `suite-stub`.

#### Running it (Espressif)

```sh
tools/espressif/emulator/fault_suite.py --device=MAC prep           # the starting devices (eWeLink)
tools/espressif/emulator/fault_suite.py --device=MAC starts all.txt  # those a file's scenarios begin from, where not ready
tools/espressif/emulator/fault_suite.py list > all.txt            # every scenario: cloud, stub or any
AUTOFLASH_EMU_ANY_WORKERS=3 \
    tools/espressif/emulator/fault_suite.py --device=MAC batch all.txt   # what has not passed yet
tools/espressif/emulator/fault_suite.py report
```

**A batch makes the starting devices it needs**, as both suites do
([how](#the-fault-suites)). Here they are each route's own, the one past the
cloud, the converted device a fault such as `lostapp` or `safemode` acts on
(`needed_starts`), and every device one of them is made from: the one past D5
from its stock device, the one with no backup and the update's Tasmota one
from the converted Tasmota one. A device's `firmware.json` holds the firmware
the tool installs in a converted one (not the earlier Tasmota pin an update
looks for), the helper's pin in a stock one or one past D5, and the earlier
Tasmota release or the earlier tool release (`EARLIER_RELEASE`) in an
update's. A stub device that no longer trusts the stub's CA (below) is made
again too. Without them a scenario begun from a missing device is
`NOT-FIRED`: every `update>` one was, in a tree that had run `prep` alone. On
the real cloud the making signs in with your eWeLink account, as `prep`
does; with no `.env` holding it, or with `AUTOFLASH_EMU_NO_CLOUD=1`, it makes
only the devices copied on your computer from another (the one with no
backup, the update's Tasmota one), which sign in nowhere, and with
`AUTOFLASH_EMU_NO_CLOUD=1` not `suite-tasmota-earlier` either, which is
fetched from Tasmota's releases. What it cannot make it refuses at once,
naming the command to run on a computer that can (`--first-instance N` is
yours to choose). A `--device` that is one of the
public dumps' test copies (`tools/espressif/emulator/public_dump.py`) needs no
copy to list or to be refused: it is made once a making or a batch has passed
its refusals and a run needs its files, from a fetch (not with
`AUTOFLASH_EMU_NO_CLOUD=1`, which says to make it elsewhere), under a name of
its own and put in place whole, so a second make at the same time, or one
that stops, leaves no half copy (one killed leaves a folder the next make
clears). `list gate` takes the kind by `--kind KEY` for the same reason.

**Each device's own starting devices.** `prep` saves each starting device in
`captures/emulation/saved/` under a name of the device's own: the start, then
`@`, the device's kind and its MAC's last four digits
(`stub-suite-tasmota@sonoff-dualr3-2d07`). The Beken suite names its own the
same way, the MAC read from the flash the device starts from
(`openbeken@sonoff-s61-cdef`); both take the name from
`tools/repo/saved_starts.py`, which also tells each suite the kind of the
device it runs (`device_kind`): by its record's product model, or for a Beken
device the key `AUTOFLASH_BEKEN_EMU_FLASH_DEVICE` gives. A device whose record
names no model the tools know is refused, never run as an S60 or an S61. So
devices of other kinds, and other test copies of one kind, can be prepared
and run in one tree, side by side, each from its own. A starting device saved
under a name before (`stub-suite-tasmota`, with the MAC's last four digits
after it, or the Beken suite's for the kind alone) is never used: that name was the one two devices' preps could
both take, so what it holds may be another device's. The device's own is not
there, so `batch` makes it.

`prep-update` makes the devices the update scenarios (`update>tasmota`,
`update>esphome`) start from, which no run can, as the tool installs only the
current release. For Tasmota it puts the previous release that `firmware.json`
pins, fetched from Tasmota's releases, in the app slot of the device `prep`
saved on Tasmota. For ESPHome it converts a device with the tool as an
earlier release of this project shipped it. It makes only the devices of the
update routes your device lists, and says why it skips each other.

**On another MAC.** To see names made from the MAC follow it, run the suite
on a test copy of a backed-up device with another MAC, given to `--device`,
with saved starting devices of its own (named for its MAC, as every
device's are). A copy runs against the stub only: the real eWeLink drops a copy as
soon as it registers with a MAC eWeLink's record lacks, so it is never seen
online.

```sh
python -I tools/espressif/emulator/copy_device.py --from MAC --to 12:34:56:ab:cd:ef
python -I tools/espressif/emulator/copy_device.py --remove 12:34:56:ab:cd:ef
```

**On the stub.** `--stub-cloud` on `prep` and `batch` gives each emulator its
own local eWeLink stub instead of the shared real cloud: no account, no
turns, every scenario in parallel
([its workers and folders](cloud-stub.md#running-it)).

```sh
AUTOFLASH_EMU_STUB_WORKERS=3 tools/espressif/emulator/fault_suite.py --device=MAC --stub-cloud prep
AUTOFLASH_EMU_STUB_WORKERS=3 tools/espressif/emulator/fault_suite.py --device=MAC --stub-cloud batch all.txt
```

`--first-instance N` numbers the emulators from N, to keep clear of another
run on the same computer ([several at once](emulator.md#several-at-once)).

A stub device's Sonoff firmware, on it and in its backup, trusts the stub's
CA as it was when `prep` made it. `batch` makes again one that does not trust the
CA the stub serves it now (`captures/emulation/stub-cloud*/`, made again only
if gone), as it would turn the stub down, never come online and fail its
checks.

**On the real cloud.** `list` marks each scenario `cloud`, `stub` or `any`. A
real-cloud batch runs only the 70 `cloud` ones, which test eWeLink's own
behaviour: the send through it at C2 at every length of each fault, sending
it again at C3fb, a power cut at C3 that leaves the device back on
Sonoff's firmware, and a run of an old release killed at C2. The other 139
that need a cloud (`stub`) are readouts, whose send through eWeLink is C2's,
or have their fault after the device has left Sonoff's firmware, where the
stub serves as well. The batch says how many it left out, for
`--stub-cloud batch` to run.

The cloud scenarios run on six emulators (`AUTOFLASH_EMU_CLOUD_WORKERS`; as
many as a computer with fewer cores holds, by `cpu_load.EMULATOR_CORES`), with the rest's `AUTOFLASH_EMU_ANY_WORKERS`
on top. Eight took as long as six over the 75, their turns at eWeLink coming
one at a time. Use fewer where memory is mostly taken: there, four had their
memory swapped out, and their connections to eWeLink timed out with nothing
wrong.

*One device at a time.* Every emulated device is the same device to eWeLink
([why](cloud-stub.md#why-a-stub)), and each login ends the one before, so:

- A device's way to the internet is shut, its connections reset at both ends
  so eWeLink lets go at once, and opened only for its turn.
- A turn starts when the run is about to need the cloud (the eWeLink steps,
  or the installer sent again). The run waits for a turn of its own before
  it signs in, and before it sends the device anything through eWeLink,
  saying which (`AUTOFLASH_EMULATOR_CLOUD_TURN`, set by the suite;
  `get_device_key.wait_for_turn`, and the suite's `TURNS_FOR`): "sign-in";
  "send", every upgrade command, the first and each sent again; and
  "command", every other - the relay switched and the meter read at the end
  of a run back on Sonoff's firmware, whether the device answers as a run
  waits for it back (`relay.answers`). Anything sent goes once the run's own
  device is back on eWeLink. Without that wait, a run took the device whose
  turn it was for its own and sent it the installer; and a run whose turn had
  ended sent its command again a few seconds after "the device" came back on
  eWeLink - the next turn's device, which closed its session to fetch an
  installer no one served it, and then stayed off eWeLink for about five
  minutes until Sonoff's firmware restarted itself (the turn NOT-FIRED, or
  failing).
- A group of commands takes one turn (`get_device_key.cloud_turn`): a run
  back on Sonoff's firmware waits for eWeLink to show its device online and
  switches its relay over and back, reading the meter after each, in one, and
  a look at whether the device is back on eWeLink and answers is one turn
  for the list and the asking alike, as the device is online there only in
  its turn. The turn ends once the run says it is done with it (a
  `cloud-turn.done` file beside the turn file) and has not asked again within
  `COMMAND_AGAIN`, with the run, or after `COMMAND_TURN_AT_MOST`, longer than
  a run holds one: a run waiting for its device back looks every 10 s, and
  the look as its device came back found it not yet online, each look after
  waiting a minute in a turn of its own for the device to be back again.
  While a command's device is not back, its run sends nothing
  (`TURN_ABSENT_FILE`): let go on, a run whose device never came back (its
  Sonoff firmware restarting over and over) had eWeLink answer its asking,
  and its first switch, as though from it - down the session of the device
  whose turn was before, shut but not yet let go of by eWeLink.
  An update sent outside a turn in the suite is refused
  (`relay.send_update`), so a new sender that misses the turn fails there,
  never reaching another run's device. Reading the account's device list
  alone, or asking eWeLink what it offers (`query_ota`), reaches no device and
  takes no turn.
- A send's turn lasts until the device has downloaded the installer and
  started it, typically 30-60 s, as Sonoff's firmware gives up a download when
  it loses eWeLink part way. It also ends with the run, or once the device has
  fetched nothing for a minute since its command went out (`TURN_IDLE`), as
  eWeLink does not pass a lost command on again; the run's sender, still
  waiting, asks for another turn to send it again, and a later run asks
  again too. A run killed part way (`crash`) writes no end: its turn ends
  once the next run starts, which asks for turns of its own. Seen before,
  a turn held a minute on for a run killed at C2, until its device had
  fetched nothing for `TURN_IDLE`.
- Time a run spends waiting for a turn is not taken from its waits for the
  device (`get_device_key.own_time`): Sonoff's firmware back
  (`arrival.SONOFF_WAIT`), eWeLink showing it online, the readout's wait for
  it, the report's before the relay check. Seen before: runs back on Sonoff's
  firmware queued 50-280 s behind other runs' turns, all of it out of their
  wait, so a reversion could fail from queuing alone. A normal run takes no
  turns, and its waits are as they were.
- Turns go by how long the run can wait: finding the device in eWeLink,
  then a device back on Sonoff's firmware part way (and a send or a command),
  then the rest, and last a C2 scenario's device, whose turn starts before
  its run.
- Runs of an old release (`legacy`) cannot be changed, and ask for no turn:
  what they send goes whenever they send it. They hold a turn from the start
  of their first run, and the real-cloud ones are killed within C2, so the
  one command they send falls within it. The other `legacy` scenarios, run
  on through C2 by the old release, could send the installer again outside a
  turn after a fallback (the suite answers its "sent again" with a turn, but
  only once said); they are stub-only, and holding the cloud for a whole old
  run would keep every other run waiting for minutes.
- The Beken fault suite and the attended suite run every emulator on a stub
  of its own, never the real cloud: they take no turns.
- Between two devices' turns there is a 5 s pause
  (`AUTOFLASH_EMU_CLOUD_COOL_DOWN`) while eWeLink lets go of the last one.
- A run signs in only once its device has held a connection to the internet
  for 15 s, waiting a minute at most, as eWeLink can still count the last
  turn's connection as the device and pass a command down it to no one.
- A fresh device not back within that minute, with nothing yet sent to it, is
  switched off and on once, as a person would, and waited for again
  (`fresh_device_restarted`): such devices stayed off eWeLink, and their
  runs stopped at A1 to ask before the fault came (mostly another run's
  command, before every command waited for its run's turn).
- The suite sees a device's connections through its emulator's firewall:
  `/proc/net/nf_conntrack`, or on a kernel built without it (Ubuntu's) the
  same table read over netlink (`tools/espressif/emulator/conntrack.py`, run
  by the emulator's own Python). Where neither can be read, the turn says
  so, and switches no device off and on and frees no turn for fetching
  nothing: blind, every fresh device had been switched off and on, and every
  turn freed a minute after its command.

The suite can feel out how many the cloud allows, one more while the cloud
scenarios pass (`AUTOFLASH_EMU_CLOUD_MOST`) or one fewer at each trouble
(`AUTOFLASH_EMU_CLOUD_BACK_OFF`), and lengthen the pause when eWeLink is the
trouble (`AUTOFLASH_EMU_CLOUD_PAUSE_UP`).

*Sessions that close within seconds.* `connections.log` showing a device's
session to eWeLink closing about 10 s after it opens, and the device then
away about five minutes, was taken for eWeLink limiting a device that
reconnects every minute or two for hours. Looked into, it was another
emulator's run sending its update command again into the turn, which every
command now waits for its own turn to stop (`errno 119` in its serial log
is only the start of every connection, kept or not); no limit of eWeLink's
has been seen.
A batch run again carries on with what has not passed.

**How many at once.** No more emulators than the computer has cores for, a
classic ESP32's taking two (`cpu_load.EMULATOR_CORES`,
[why](emulator.md#several-at-once)); a batch asked for more says so. A batch started with
`AUTOFLASH_EMU_MOST_WORKERS` above its workers can be scaled while it runs:
only the number written in `workers` in its results directory take a
scenario, so raising it starts more, and lowering it stops the last ones once
their scenario ends.

**Several machines.** Scenarios that need no eWeLink (every step after D5:
`AFTER_CLOUD`)
run on any machine with Docker, given the repository, the saved devices
(`captures/emulation/saved/`), its part of the list (`share`, above) and
`AUTOFLASH_EMU_NO_CLOUD=1`. Only one machine may let its devices reach
eWeLink.

`tools/repo/remote_tree.py` does this for you over ssh, in a tree of its
own on the other machine (in `~/autoflash-trees/`), so two of you testing
there never share a checkout. HOST is as ssh takes it, from your ssh config
or `--ssh-config FILE`:

```sh
tools/repo/remote_tree.py HOST send try                  # this branch, only what it lacks sent
tools/repo/remote_tree.py HOST devices try --from SOMEWHERE/captures/devices 12:34:56:ab:cd:ef
tools/repo/remote_tree.py HOST prep try espressif --device 12:34:56:ab:cd:ef   # a device's starts, where not ready
tools/repo/remote_tree.py HOST prep try beken --device sonoff-basic-1gs   # a Beken device by its kind's key
    # (--first-instance N: on N, not the first free one, clear of another session's)
tools/repo/remote_tree.py HOST run try --family espressif --emulators 4 -- \
    tools/espressif/emulator/fault_suite.py --stub-cloud --first-instance {first} batch all.txt.2
tools/repo/remote_tree.py HOST stop try                  # a batch under way ended, whole
tools/repo/remote_tree.py HOST fetch try                 # to captures/emulation/kept/HOST-try/
tools/repo/remote_tree.py HOST remove try                # fetched first, then deleted there
```

`prep` runs the suite's `starts` (`prep` and `prep-update`'s devices, those not
ready only, so asking again costs a look at each device's flash and record, and on the stub
at a Sonoff flash's CA; `--again` makes every one anew); a batch there makes any it needs itself too.
It runs as many emulators at once as the suite's prep does there: one a
core for the ESP8266 and Beken suites, given as their workers' count, the
Espressif suite's `stub_workers` on the stub (one on eWeLink), on that many
free instances in a row.

**Spread over machines.** An ESP8266, Beken or Espressif (on the stub) prep
can share its starts out between machines, each making some, then put each machine's in every other
tree, so each tree has all of them and no machine makes them all:

```sh
tools/repo/remote_tree.py HOST prep try esp8266 --with HOST2 --with HOST3
```

The trees must be at one commit (`send` the same to each first). The starts
are shared out by the groups they are made apart in (`starts --groups`: a
start and those made from it or with it, one group), in turn; each machine
runs `starts --only` for its share, all at once; then each machine's ready
starts are packed (`starts --pack`) and unpacked into every other tree
(`--unpack`), each under the device's lock, a group at a time, whole or not
at all: a group is packed only where every start of it is ready (a machine
whose share's later start failed sends none of that group), and taken only
where every copy of it is. A pack holds the commit it was
packed at, and a tree at another refuses it. Each copy is unpacked beside
its place, every file and folder with its time in the pack (a device's
runs are ordered by theirs), and checked there as one made there would
be, before it takes anything's place: its `firmware.json` against that
tree's recipe, its
`made-from.sha256` against the start it was made from there, and an ESP8266
start's route journals, which go with it (`kept_with`), walked against the
table. Only a group whose copies are all ready is put in place, each copy
whole, as a making puts one (`saved_starts.put_in_place`), with its
journals, under its seal: every one sealed, then all of them at once (one
file renamed into place), before any is swapped. So an unpack stopped part
way, even between two seals, is finished whole by the next making there,
or removed whole, and a start left part way through its swap is used by no
batch until a making's lock finishes it. A group with a copy that is not ready
is removed, the group's starts there are left as they were, and the unpack
exits 1 naming the group and why; so is one whose taking would leave a
start of it there that is ready not ready (a start made from one of the
group that the pack does not hold). So neither a copy cut off part way nor one
this tree would make again is taken for a start, nor is a start there left
unready by another's copy. The journals are packed from under
`captures/emulation/`: a suite folder set elsewhere
(`AUTOFLASH_ESP8266_EMU_SUITE_DIR`) refuses a pack, saying so. What a start
holds of the machine it was made on:

- **ESP8266**: nothing of an instance (the suite's instances are one chip,
  `AUTOFLASH_ESP8266_EMU_CHIP`, so its MAC and backup are the same on every
  machine), but its Sonoff firmware, in the backup the way back writes,
  trusts the stub CA of the tree it was made in
  (`captures/emulation/esp8266/stub-cloud/`, made once a tree). So the spread
  gives every tree the same CA before anything is made (the one most trees
  have, the first listed of those on a tie, else one made in the first), a
  tree that has another included: the CA is test material, made per tree,
  and the spread says so of each tree whose CA it replaces. It replaces one
  only where no command runs in that tree, whose emulators started after
  would trust another CA than the starts its batch restores: such a tree
  keeps its CA, is said as failed, with the `stop` that ends its command,
  and the spread goes on without it. The CA is replaced under the lock
  `make_ca.py` takes, its `ca.crt` removed first, so one cut off part way
  leaves the tree no CA, which the next spread gives it, never a pair that
  is not one. Each start's `firmware.json` holds its CA's SHA-256,
  so a start made trusting another CA is not ready, and is made again there;
  so is each start saved before the recipe held the CA, once, on each
  machine.
- **Beken**: no CA (each boot trusts its own instance's) and nothing of an
  instance. Its name holds the MAC of the device's flash, so a tree whose
  flash has another MAC refuses it when unpacked, and its recipe holds the
  firmware it was made with; nothing else is compared, the flash's content
  included. So spread only where every tree runs the same flash: the public
  dump is the same everywhere, but a flash rebuilt otherwise under the same
  MAC would be taken.
- **Espressif**: on the stub (`--stub-cloud`, as `prep` always runs it), a
  start holds a Sonoff firmware trusting the tree's stub CA, which emu.sh
  makes once a tree, in one of two folders: `stub-cloud/` (EC) and
  `stub-cloud-rsa/`, for a firmware that trusts eWeLink's RSA CA. So the
  spread gives every tree the same of both first, as for the ESP8266, and
  each start's `firmware.json` holds the SHA-256 of the one its device
  trusts. Starts on the stub saved before the recipe held the CA are made
  again once, on each machine, by its next batch, prep or `starts`. The CAs
  are mounted into the emulator when it runs, not built into its image,
  whose tag is the same. `prep` makes no starts on the real eWeLink cloud,
  so none is spread: only one machine may reach eWeLink.

A machine whose making fails is said, with its starts, and the exit is 1;
the starts the others made are put in place all the same, and what a tree
still lacks its next batch or prep makes. So is a machine that cannot be
reached, stops answering or is too slow: every step there is bounded (ssh
gives up on a connection that stops answering in about a minute, a prep
is waited for as long as a batch waits for a maker, three hours, a pack or
unpack 15 minutes), a prep given up on is stopped there by its own process
id, and the failure is said against that machine; the others' starts are
gathered all the same, and the last line names every machine that failed.
A machine whose prep may still be running (it could not be stopped, or its
start had no answer) takes no one's starts, and gives none; one whose prep
was refused before anything started (a tool missing there) is said as not
started, and still takes the others'. A Ctrl-C stops each prep started and
still running, by its own process id, naming each.

A wait for a command there (`run`, and `prep` without `--with`) whose
connection ends reaches the machine again every 15 seconds and goes on
showing the output from where it was; a wait that prints nothing for hours
is no problem, as ssh's keep-alive is answered by the machine itself. It
ends with the command's own exit status, or, after 15 minutes with no
contact, with 255 and a line naming the command's process id there, which
may still be running: stop it with `stop`; one past a spread's own limit is
said as still running after it (or as maybe running, where its end was not
seen at the last try). A command whose start is cut off (the connection
ended, or no answer came) is said as one that may have started, never as
one that did not: `run`, `prep` and the spread say it may have started all
the same, with the `stop` command that ends it, and exit 1 (the spread
names its machine with those that failed).

`run` and `remove` go by every process in the command's session, not only its
shell, an Espressif run's own group included: a stray background process in a command (`cmd &`) keeps `run` waiting,
and `remove` refusing, until it ends or `stop` ends it. A process that
survives `stop`'s KILL (stuck in the kernel) is said, the exit is written all
the same (137), and `run` stops waiting for it. On a machine whose PID 1 does
not reap orphans (a container without an init, say), the session's leader can end
and stay a zombie that nothing collects: `run` then waits for it as if it were
running, and `stop` cannot end it either: after its KILL it says the same
`session N is still running: its exit is written, and run stops waiting for it`
as for a process stuck in the kernel (it does not tell the two apart), writes the
exit (137), and fails.

A command is started as a session (and process group) of its own with `setsid`,
and found and ended with `pgrep` and `pkill`: a machine that lacks one of them says
so (and starts nothing).

Stop a batch with `stop`, which tells its process group - the command and
what runs in it - TERM, then, after a minute, KILLs what is left of its whole
session, and gives it `KILL_WAIT` seconds to go (all the commands wait
together; `KILL_WAIT` is `tools/repo/process_group.py`'s, which an Espressif
run's group is stopped by too). An Espressif run is a group of its own in the
batch's session, outside the batch's group, which the batch stops itself
(below), or the KILL does where the batch did not (killed, say); a `run`
waiting for it then returns its exit, 143 after TERM. Only the fault suites (a batch, or a `prep`) end their emulators on
TERM: a check, or any other command run, does not. What a fault suite tries
when told to stop with TERM, and exits (143) once every one is found and stopped, or
at a deadline of 40 seconds (the grace of 30 and 10 more), which is a try and not a
promise: a Docker that does not answer outlasts it, and the exit comes all the same. A
result being written at that moment is waited for, and the stops and the exit with it if the
write is stuck on the disk: the deadline holds against Docker, not against that lock. Saying `batch: stopping on TERM`
(before the stops) and flushing the output (before the exit) can block on a full pipe
like any write, and then the deadline does not hold either. Its main thread, to
the end of the batch or of a `prep`, reports nothing and raises no SystemExit
once TERM came: the thread that stops the containers exits the process, which
it could not do if the main thread had ended it first:
- it says `batch: stopping on TERM`, takes no more scenarios, starts no more
  emulators and records no more results;
- it stops every emulator container it has registered as started or about to
  be and not stopped since (a stop that confirmed a container gone releases its
  name, so an idle worker's long-stopped emulator is not waited for; they are
  Docker's, not in the group), and the API beside it, all together, and from 5 seconds later, once a second to the deadline, those for
  which no stop has found a container (one being started as TERM came) or whose
  stop failed: never one whose stop is still going, and none once found. A name
  that has no container ever keeps it waiting to the deadline (an API is
  registered only where a run starts one, so a normal TERM does not wait for
  one); a stop that fails is said once and tried again. A start whose container appears later than the
  deadline is left;
- with them, it stops the process group of each Espressif run under way: TERM,
  then KILL after `TERM_WAIT` (10) seconds, inside the deadline;
- it exits. A scenario under way has no result and runs again with the next
  batch. A Beken instance's Docker network is left, and a Beken `prep-update`,
  which runs an earlier release's prep, is not covered. A batch with no container
  registered exits at once, without the 5 seconds' wait before the second stop.

A Ctrl-C is taken as TERM is, wherever the batch or `prep` is (`SIGNALS` in
`tools/repo/batch_workers.py`): it says `batch: stopping on Ctrl-C`, makes the
same stops, and exits 130. A second TERM or Ctrl-C is not acted on, but a second
Ctrl-C typed at the terminal also ends the stops' own `docker` calls under way:
they are tried again, and the exit may then wait for the deadline.

A scenario's emulator is stopped inside its slot, before the slot goes to another
scenario, however the scenario ended (a result, an error, the batch told to stop).
A stop there that Docker does not confirm is said and stops the batch, saying why
(the result, if there is one, is kept): the emulator may be up yet, and the next
scenario on that instance would collide with it.

A call to Docker the suites make about an emulator's container (stops and
removals, reads of its files, the connections and addresses of its device, its
way to the internet) is given 60 seconds, and 10 seconds (`emulator_harness.QUICK`) in a clean-up, whose reads are
one try each; a stop, its removal, the look at a scenario's end (its container's id and start time) and any other read of a file in it are tried three times, two seconds apart; one stop (of the
emulator and its API together) is given its grace for each container and two
Docker timeouts besides, in all, with its tries and polls. A Docker that does not
answer outlasts the 40 seconds: the batch exits all the same and the containers
whose stop was not finished are left. So they are after a KILL: stop each by its exact name. Never
`docker stop` a batch's emulators under it. The Beken suite's calls that bring
a fault on the computer's container (its network disconnects,
pauses, kills, `pkill`, commands run in the computer) go through the same bounded
call, and an answer that never comes is a Docker failure in a step of the scenario's
own. A scenario that ended with a HARNESS-ERROR whose cause is Docker's or the emulator's (an answer
that never came, an emulator never up or seen at its end, a router log unread, a slot never taken)
says nothing of the cloud: the Espressif cloud tuner takes it, as it takes the
emulator verdicts (EMULATOR-RESTARTED, EMULATOR-LOST-AGAIN, EMULATOR-STOPPED), for neither a pass nor trouble. A HARNESS-ERROR
from a bug of the suite's own is counted as any failure is, and so are OOM-KILLED and OOM-CAP-TOO-LOW, whatever the log says: a
machine short of memory fails all sorts of ways. A `docker` call a suite makes outside the harness's calls (the Espressif suite's
`sh()`, its own `docker exec` steps) that runs out of time is judged the same way (a
HARNESS-ERROR, not the Beken suite's ERROR); any error of the person's helper thread (a join or home Docker
never delivered, the device switched), in both suites, ends the helper at the first and the
scenario raises it at its end, after its clean-up, never a device judged with no join asked
for: a Docker failure is a HARNESS-ERROR, any other error (a bug in the helper) the Beken
suite's ERROR and the Espressif suite's HARNESS-ERROR, which has no ERROR verdict (one that is
no Exception, a SystemExit say, is kept as a RuntimeError with it as the cause, so the batch
writes that row and does not lose a worker to it). One exception, in the Beken suite: the person's own `beken-emu.sh` calls (it
power cycles the device through that script) failing or running out of time
(`CalledProcessError`, `TimeoutExpired`) are a HARNESS-ERROR too, as a Docker failure is, since
a power cycle that the harness's script did not make is no verdict on the device. A person (either
suite) still at a call five minutes (`PERSON_ENDS`) after the scenario ended is a HARNESS-ERROR too, and
the scenario is not recorded before the person is waited for: the one row is the HARNESS-ERROR,
never a device's verdict and then another. Both suites start the person inside `Silence.helping()`,
so every way out of the scenario's work (an error, or a failure to start the memory watch) ends it
and waits for it, bounded; where the work raised, the work's error is the one the scenario is judged
by and the person's own is not lost: it is said in the scenario's log and kept in its notes
(`helper_error`). Only the first error of the helper decides the verdict: a Docker failure that
follows a first error that was none (a bug in the helper) does not make the scenario a HARNESS-ERROR,
but is kept in its notes (`helper_later_error`); the first being a Docker failure, the scenario is
a HARNESS-ERROR whatever follows. The Espressif cloud's turn, kept while it is not known whether the
device fetches (Docker not saying), is kept for `TURN_IDLE` (a minute) of that in a row, then
taken for idle and freed, the batch's log saying so (not where the device's connections cannot
be read at all: such a turn is never freed for fetching nothing, and ends at its longest, `HOLD_AT_MOST`);
the turn's loop reads quickly (one
try of each read, 10 seconds each, `emulator_harness.QUICK`: the connections' two - the file, then the
netlink dump - and the addresses' two, so a look takes 40 seconds at most, the addresses left unread
where the connections were not), so Docker not answering does not hold a look for minutes.

A Docker failure ends a scenario in one of three ways: before
its emulator starts (a stop or a removal of the last one's that cannot be told),
and in a step of its own (stopping the emulator for LOSTAPP, where the device is,
the memory events), it is a HARNESS-ERROR that the worker's catch-all records
before any result is written; in the read that judges it, it is unknown and the
scenario a HARNESS-ERROR too; and in a clean-up after the result is written or
at the end of a step (a stop, a removal, the device's way to the internet shut,
the cloud's turn given back) it is said and goes no further, each step of the
clean-up made whatever the one before did.

A Beken `beken-emu.sh device` that fails or runs out of time as a scenario starts its emulator is
a HARNESS-ERROR, with the script's words in the row's `error` note, never a verdict on the device.
A stop that fails in `lostapp-factory`, before the suite's own start, says so in that error
(`LOSTAPP: the emulator could not be stopped`), not as a start never seen.

A scenario whose emulator is started again from outside has lost its router's DHCP
record and is given `EMULATOR-RESTARTED`, not a verdict on the device. Its
container is looked at by name with the type said (`emulator_harness.INSPECT_CONTAINER`):
a Beken instance's network has its device container's name, and once the
container is gone a bare `docker inspect` finds the network, whose answer says
nothing of the container (seen: the scenario ran on, unjudged).

Not every path obeys that yet: the Espressif suite's injector and `when_marked`
threads still make raw `ex()` and `sh()` calls, the Beken `ApplyCut` thread (which cuts
the device's power as an apply goes) ends on a failing power cut with no `Silence` to keep the
error for the scenario, the Beken
`inject()` handles a failing `beken-emu.sh` as it did, and the `DeviceMonitor`
retries whatever fails for ever. A Docker failure there is not yet a HARNESS-ERROR
by the rule above.

A Beken `prep` takes the device by its kind's key, the S61 from its public
dump when none is given; another kind starts from the flash
`tools/repo/emulator_check.py KEY` rebuilds in the tree (`BEKEN_REBUILT` in
`remote_tree.py`), so run its check there first.

`remove` first looks at every `sonoff-backup*` and `partial-backup*` folder
the tree holds. The emulators' (`captures/emulation/`) and test copies'
(`device.json`'s `test_copy_of`) are deleted with the tree and copied nowhere.
So is a real device's, a copy made for testing, but only once each of its
files has the same SHA-256 as the original's on your computer, in
`captures/devices/<mac>/`. Where the original is missing or differs, the copy
there may be the only good one: the removal stops before anything is fetched
or deleted, naming what is missing, and you decide what becomes of it.
It works on another machine only: a host that is this one, by name or by
what it answers, is refused.

`send` also makes the tree's `.venv` with `tools/repo/setup-dev`, as you make
your own ([Setting up](../CONTRIBUTING.md#setting-up)), for the Espressif
emulator and the linters; it is made again only when `setup-dev` or
`requirements/` changed, and pip's cache there keeps the packages between
trees. The Python `setup-dev` makes it with there needs its venv module
(`python3-venv` on Debian and Ubuntu); where it is missing, `send` stops
with venv's own message saying what to install.

Each `send` makes the tree that commit's exactly, a change to a file it
tracks made in the tree undone, and finishes what a send cut off part way
left: a tree that is no whole git checkout is made anew, and a `.venv` never
finished made again. A tree that is no whole checkout but holds `captures/`
or a device's backup is left as it is, and `send` says to `remove` it first,
which checks any real device's backup in it as above. A command that fails there shows
the end of what it printed, and what it was doing.

`devices` links each device's backup from where it is kept there rather than
copying it, so nothing in the tree is ever the only copy of yours. `run`
gives `{first}` the first of `--emulators` instances no emulator or suite
there holds (`emulator_instances.py`), runs the command apart from the ssh
connection, and waits for it unless `--detach`; its output is kept beside
the tree.

`fetch` brings back what the runs left worth keeping, laid out as the
tree's `captures/emulation/`, where `batch`, `share` and `found` read a
machine's copy: every suite's results and logs, the emulator check's and the
attended suite's, and of each emulator's state its own logs, what the API
beside it kept and the tool's runs on its computer (`run.log`,
`events.jsonl`, `outcomes.jsonl`), with the commands' output in `runs/`.
What the next prep or check makes again stays behind: backups, firmware
images, the devices' flash, the computers' copies of the checkout, saved
starts and public dumps (`remote_tree.FETCHED` lists it). It is sent
compressed and kept as it came, in the main checkout's `captures/` even when
you run it from a linked worktree, whose own `captures/` goes with it.

`remove` fetches first, and deletes nothing if that fails; `--no-fetch` skips
it for a tree with nothing worth keeping. It then deletes the tree, its
commands' output and its ref in the trees' repository (whose commits `git gc`
then prunes when enough has gathered), and moves what was fetched to
`kept/HOST-try-<when>/`, so a later tree of the same name starts a folder of
its own. Anything it cannot delete it names, and fails.

#### Reading its results (Espressif)

Everything is kept in `captures/emulation/suite/`: the results
(`results.jsonl`, a row a scenario run, its verdict under `verdict` as both
suites write it; a Beken row from before 2026-11-19 has it under `result`,
which every reader still takes: `fault_verdicts.verdict`; a Beken row
also says the engine and image it ran on, `engine` and `image`), and in `logs/` a folder for each scenario, laid out as the
Beken suite's (`fault_verdicts.scenario_folder`):

- `tool.log`: what the suite did and each run's last screen;
- `run-N.log` and `run-N.events.jsonl`: each run's own log and events, of
  every scenario, passed or not;
- `run-N.raw`: each run's screen recording, all it drew where `tool.log` has
  only its last screen (`cat` it in a terminal, or feed it to
  `unattended_run.Screen`);
- `serial.log`: the device's serial output, up to `SERIAL_KEPT` of it;
- `stub.log`: what the eWeLink stub logged in the scenario, with
  `--stub-cloud` (the emulator's own is added to by the next scenario, so a
  stub that closed its connection is read here; `fault_verdicts.keep_log`,
  as both suites keep it);
- `dhcp.log`: every address the emulator's router gave the device, and any
  it gave back, as both suites keep it (`fault_verdicts.keep_dhcp_log`);
- `evidence/`: what a failure leaves, its run records whole but the
  backup's firmware images (`fault_verdicts.keep_evidence`).

A scenario run again keeps its earlier attempts, numbered in order:
`<scenario>.1` is its first.

On the real cloud, `connections.log` has every device's connections opening
and closing, with times, looked at every 2 s (`AUTOFLASH_EMU_CONNECTION_LOG`,
0 for none), showing whether two devices were on eWeLink at once, or a
session dropped with no other device about.

A scenario **passes** when the device ends up converted and checked
(Tasmota read back against the official files, ESPHome answering and
confirmed, Sonoff's firmware back on the network) and none of these, which
any conversion can have, applies (others are given with their scenarios,
above):

| Verdict | Means |
|---|---|
| NOT-REACHED | the point the fault was to land at never came in its step (the step ended first), so the fault was not brought: a finding, the notes saying what it waited for |
| MISTIMED | the fault landed elsewhere than its point, as the device's output shows: a cut in one of the helper's writes that came before or after it, or inside the bootloader's for one meant before it, say; or it took hold only once its step was done ([where a fault lands](#where-a-fault-lands)), a changed packet by when it was found |
| NOT-FIRED | the fault never happened, or came too late for what it was for (a packet to change, the step's data gone by), so converting proves nothing: given only where nothing failed |
| NO-INTERNET | it never happened because this computer could not reach eWeLink (its name not found, its network down), a readout's too; of a device not converted, only where its last run stopped so: a batch runs it again, not blaming the cloud |
| NO-TRAFFIC | a packet was to be changed, in a step that moves no data, and it sent none that could be: a batch does not run it again |
| FAIL | the device was not converted after four runs |
| BRICK | not converted, and its serial output ends as a device that cannot start does: said before any other verdict on the tool, whatever its runs came to |
| EXPECTED-BRICK | a BRICK from a power cut its flash shows landed inside the bootloader's or the partition table's write, and was meant to (`@inside`): the moment no order of writes can make safe, and a device then unable to start is right; a batch takes it as done, as a pass |
| NEEDS-JOIN | not converted, the run asking for the device's own network to be joined: right only where the device really is on it, so each is looked at |
| FAIL-UNEXPECTED | a run stopped with "something unexpected went wrong", or whose own outcome classes its stop a crash: an error the tool did not foresee and so a bug whatever the fault, even if the next run converts the device, and whatever else the scenario came to, an EXPECTED-BRICK too: only BRICK is said before it |
| FAIL-CHECKS | the converting run's report says its end-of-run checks failed (below) |
| BAD-TEMPLATE | a device converted to Tasmota lacks its template, so switches nothing |
| BAD-NAME | the device went by a name it never should ([made from its MAC](device-names.md)), at home or as a network of its own; where a run went through the installer and the device was shown to run it, as the run recorded its route (`fault_verdicts.reached_installer`, asked alike in both families' suites), never asked DHCP under the installer's interim name; or did not end under its converted name (or under none); what was wrong is kept with the result, and every name it had |
| FAIL-SCREEN | a run of your checkout's tool left on screen what a stage should have taken away (below) |
| FAIL-ASKED-AGAIN | a run asked for the go-ahead twice, as a step that retried itself once did |
| FAIL-BACKUP-LINE | a run from a converted device reported no Sonoff backup though its converting run took one, or reported one on a computer without; a run that read the device for one once Sonoff's firmware was written over (carried on elsewhere, or begun again with `--new` on a computer without) must report Partial |
| FAIL-OLD-SETTINGS | a device converted with its read of Sonoff's settings cut off, or a setting changed after it, has not the inching last set there: its backup's, or none, whatever became of its fault (`fault_verdicts.settings_verdict`) |
| FAIL-IDENTITY | a run back to Sonoff with no backup did not report the identity as the device's own |
| LEFTOVER | converted, but the run left a firewall rule, a helper or the tool itself running |
| OOM-KILLED | (Espressif suite only) the kernel killed a process of the emulator's for its memory cap (`emu.sh`), as its container's memory events count it, or QEMU was killed with no power cut, as the board says on its serial port: whatever followed proves nothing of the fault, so a batch runs it again; the verdict it would have had is in its notes. An Espressif emulator at its cap is not one killed: page cache fills the cap too, and the kernel takes it back first. On Docker with cgroup v1 the container has no memory events, so a kill is seen only where QEMU was killed in a container started again, from its serial output; a batch says so once, and each scenario's notes say `memory_events` unread |
| OOM-CAP-TOO-LOW | OOM-KILLED a second time: the cap is too low for this scenario, so a batch takes it as done rather than run it into the cap every time. Raise `memory` in `emu.sh` for its chip, or set `AUTOFLASH_EMU_MEMORY` for a batch, and take its rows out of `results.jsonl` for a batch to run it again |
| EMULATOR-RESTARTED | the scenario's emulator container was started again by anything but the suite (a `docker stop` of it from outside, say), or is gone - whether something removed it from outside or the emulator itself crashed (a Beken device's supervisor ending its container), which a look cannot tell apart: the router's DHCP record (`dnsmasq.log`, in the container's `/run`) went with the container, so the names the device asked for are only partly known, and the fault may have met the restart. A batch runs it again; the verdict it would have had is in its notes (`verdict_before_restart`). The Espressif suite's OOM-KILLED comes first, since a memory-cap kill restarts QEMU too. Both suites alike but for the look in the middle of a run, which only the Espressif suite makes (its runs may start the emulator again; the Beken suite starts its device once, in its own step, and looks at the end); the suite's own restarts (a run started with `--from` or `--fresh`, `lostapp-factory` stopping its emulator) are not counted - the first new container after the suite's own start is its own (a run is looked at every 2 seconds), and any after it is outside, an outside `docker restart` in the middle of a run included - and they keep the log of what was asked before them. A look that Docker does not answer in time is not a restart; the look at the scenario's end, which judges it, is tried three times, two seconds apart (as the reads of the router's log are), and a look in the middle of a run or before a start is one try - and where the end's three get no answer it leaves the emulator unknown: a HARNESS-ERROR (`emulator_end_unseen`), whatever the verdict was, a PASS included; a docker restart, which keeps the container's id, is seen by the time it started. The Beken suite looks at the device's container alone (not its computer's), at its start, before each run and at its end. Both suites look before each run of the tool, one try (`EmulatorStarts.before_run`), and first before what a person does between runs (`recover`: the device switched off and on where the run said to, and the Beken suite's wait for it to come up, up to 300 s; and the Beken suite's wait for the installer before a run carried on elsewhere): a scenario whose emulator this look, or any before it, found started again from outside, or gone, ends there, without the runs it had left, nor that switch or wait, and is judged so, its logs kept as any scenario's (`fault_verdicts.lost_verdict`) and an error its person met kept in its notes (`helper_error`), not raised, as where any scenario's work raised; one Docker did not answer runs on. A container that never came up is not a restart: the scenario is a HARNESS-ERROR (`emulator_never_up` in its notes), to run again (a plain run that was to start the emulator and started none is this: its tool refusing and its start failing are not told apart) - where the look at its end was answered; a scenario that raised an error that is not Docker's (a bug of the suite's own) before any emulator came up keeps its own verdict, and says nothing of one never up; where Docker did not answer it, it is `emulator_end_unseen`, and nothing is said of whether one came up. Nor is a start the suite was making (`lostapp-factory`'s, a run's `--from` or `--fresh`) that the look at the scenario's end never saw: a HARNESS-ERROR too, never EMULATOR-RESTARTED and then EMULATOR-LOST-AGAIN, which a batch takes as done. Where no container is there (an `emu.sh` that failed in `lostapp-factory`, after its stop), it is `emulator_start_unseen`; where the container stands as it was (a run with `--from` or `--fresh` whose tool refused before it stopped the emulator: a `--from` kept for another, a missing `.env`), the run never reached its start, `emulator_run_never_started`. Both, once said, stay said for the scenario: a later look finding a container does not clear them (it only drops the start the suite was expecting, so that no later restart is taken for it). So is a stop of the suite's own that Docker did not confirm - `lostapp-factory`'s, or the Beken suite's as it resets a scenario's device, both through one method (`EmulatorStarts.stopped_by_suite`): the container may be gone because of it, or never have come up, and is never taken for an outside restart nor for one never up (`emulator_stop_unconfirmed`, which comes before `emulator_never_up`). A router log that Docker would not give (after a few tries, or a container stopped) is not an empty one either: the scenario is a HARNESS-ERROR (`dhcp_log_unread` in its notes; it stays so for the scenario once set, though a later read would get the log). A poll of a run for restarts that itself failed leaves them unknown: a HARNESS-ERROR too (`emulator_watch_failed` in its notes) |
| EMULATOR-LOST-AGAIN | EMULATOR-RESTARTED a second time in a row: an emulator that crashes (a Beken device's supervisor ending its container) is lost every time, so a batch takes it as done rather than run it again and again, and says nothing of the device (`verdict_before_restart` in its notes has what it would have had). Find why the emulator was lost, and take its rows out of `results.jsonl` for a batch to run it again; a batch says so as it starts, in one line naming those it leaves out for this (both suites alike, `fault_verdicts.say_lost_again`) |
| EMULATOR-STOPPED | the emulator stopped by itself on the way - on something it does not have, an access to no memory, or a crash of its own - and its supervisor started it again, as if the device had been switched off and on: neither the fault's doing nor a person's (`tools/repo/emulator_stops.py`, which says how each emulator's stop is told from a planned power cut). The batch's line and the result's notes (`emulator_stops`) give the line it stopped with. That line does not say whose doing it was: the emulator may lack something the firmware rightly used, or the firmware, this project's image among them, may have crashed as it would on a device. So it counts neither against the tool nor as done: a batch runs it again, however often it comes, until you find its cause; the verdict it would have had is in its notes (`verdict_before_stop`). A BRICK and a FAIL-UNEXPECTED stand, as do the harness's own verdicts, the stop noted beside them |
| HARNESS-ERROR | the suite itself failed: its error is kept with the result; or the emulator came up but was not ready in time in one of the runs, so its tool never started (`emulator_not_ready` in its notes) - but where a run before it showed a device that cannot start, or a tool that did wrong by itself, that stands (`SHOWN` in the suite lists each verdict) |

**FAIL-CHECKS.** `Checks: False` in the report means the relay did not switch
or never answered, as on every run back to Sonoff's firmware when it asked
eWeLink to switch the relay before the device had got there; the result keeps
the check's own `Relay` line. On Tasmota and ESPHome the check needs only the
firmware, so `Checks: Not run` fails there too. Back on Sonoff's firmware the
relay is switched, and the meter read, through eWeLink by the device id the
device's record keeps, so `Not run`, for a device with none kept, is no
failure. A run with no report, of a device already on the firmware asked for,
has nothing to judge (`tools/repo/fault_verdicts.py`). Each is read from the
run's own outcome, its line in the run folder's `outcomes.jsonl`, as the run
judged its checks; from the report's words in its log only for a run that
kept none there, an earlier release's.

The emulated board draws a load through the relay, so on Tasmota and ESPHome
the check of a device with a meter must also say the meter confirms the
switch: `Power meter: No readings`, or readings that do not change, fail it.
The POWCT's clamp reads the load whatever its relay does, so it must only have
readings. What each kind is held to is `fault_verdicts.meter_demand`, shared
by every suite and the final-firmware check of both chip families, back on
Sonoff's firmware too, where the meter is read through the stub's eWeLink:
the kinds left out there, and why, are `fault_verdicts.SONOFF_METER_LEFT_OUT`.
The ESP8266 emulator gives a firmware no meter to read
(`fault_verdicts.meter_emulated`), so nothing is asked of such a device's on
any firmware, and its check says so in a `NOTE` line: a pass there says
nothing of how a firmware reads that meter.
On a real device none of this is a failure: with nothing plugged in, a meter
reads 0 W.

**FAIL-SCREEN.** Each run is recorded on a terminal of its own, and the
screen it ended on is read back. A stage that passed should leave one line,
its outcome, with only what it kept under it; a stage that stopped should
leave what it showed above its line, as that says why. Every suite - this
one, the Beken one and the attended runs - judges a screen with the one
judge, `unattended_run.screen_problems`, so a rule added there holds for
both chip families, conversions and readouts alike
(`tests/repo/test_screen_judges.py` keeps each suite to it). A run fails on what
[unattended.md](unattended.md#the-recording) lists (an outcome shown twice,
an "Underway" line left), on two blank rows in a row, on the same row twice,
one under the other, on how it ended (its report lined up, a readout's
counts agreeing with the devices it lists, the way to open an issue or the
links to support the project under it); the result's notes name each. The
unit tests find most of these first, without the emulator:

| Test | Checks |
|---|---|
| `tests/autoflash/test_route_screens.py` | every route through the run's own loop, to its report and the links under it, at the shortest window it goes on in and at a wide one |
| `tests/autoflash/test_end_screens.py` | every way a run ends (a conversion finished, failed or crashed, in each chip family; a readout that read devices, none, or failed), at 60 to 160 columns, checked as every suite checks a screen; each way a readout of one device ends run through the readout's own code from its first stage, in every chip family, only the network, eWeLink and the website stood in for (`test_readout.readout_world`, shared with the readout's own tests) - every outcome a readout can end as drawn so, or said there not to be and why; each at 100 columns kept in `tests/autoflash/end_screens/`, so a change shows as a difference there |
| `tests/autoflash/test_prompts.py` | every kind of question, asked on a real terminal and answered as a person would, wrongly first, and with keys pressed by accident before it and while it is asked; the same on Windows' console through a stand-in for `msvcrt` (`FakeConsole`), its keys with no character as the console gives them |
| `tests/repo/test_screen_text.py` | each section of text keeps to half the shortest window |
| `tests/repo/test_report_answers.py` | the longest report, read back with the suites' own patterns |
| `tests/autoflash/test_cli.py` | the run-again menu names the stage its line showed |

#### What it cannot show (Espressif)

- **Timings.** The emulated device is slower than a real one, and its flash
  never wears or fails. A power cut inside the bootloader's or the partition
  table's write (well under a second on a device) is brought on purpose, at
  the helper's own word, but how long a device spends there is a real chip's.
- **Radio.** Its Wi-Fi is a network cable under a Wi-Fi driver: a weak signal
  is lost packets, not a device at the edge of range.

Every network a device raises of its own (Tasmota's, ESPHome's and the
installer's) can be joined from the emulated computer, as from a
person's laptop or phone ([emulator.md](emulator.md)). As on a real computer,
its list of networks keeps one the device put out for a minute after it has
gone or been renamed (the emulator's `nmcli`; a number of seconds in
`/run/autoflash-emu/scan-cache` in the container changes it, 0 for only what
is on air now), so a run sees what a person would: the installer's network
still listed as Tasmota starts, or `ESP_` and the access-point MAC for a
moment as Tasmota names its own.

#### What whole runs have shown (Espressif)

With every fault at its point ([where a fault lands](#where-a-fault-lands)),
on the stub, a sample rather than the whole suite: a scenario for each
point and kind of fault on the S60's first copy, every scenario that had been
MISTIMED, NOT-FIRED or a BRICK when faults were timed (the helper's writes,
the helper's move, the updates, the changed packets), the bootloader's
and the table's points on both S60 copies and the TH Elite, and a sample of
each step of the TH Elite's routes from Sonoff's firmware - 289 scenarios.
Every one passed or, at `@inside`, was an EXPECTED-BRICK, the device's
flash showing the cut inside the bootloader's or the table's write, on both
chips; none was MISTIMED or NOT-REACHED once the faults below were fixed.
Before the helper's own lines and the device held between looks, a cut
meant inside the table landed after it was written, and one meant before
the bootloader landed after it. The points found faults that timing had
missed: the helper's move into its other slot cut by two short outages
(below, "The helper may take an upload whose answer is lost").

**Faults meant during a write that is never made came in the next one**: on an
S60's first copy the eight during the identity's on `tasmota>esphome` (`I1tid`)
and `esphome>tasmota` (`S1id`), the PHY data's on `esphome>sonoff` (`R1phy`) and
the second half of Sonoff's app on `installer>sonoff` (`R1rest`). The watch took
the next `writing` line, 0.1 to 0.5 s into the phase, for theirs, so each was
MISTIMED every time, 16 of 16, however busy the computer; the other 74 scenarios
of a fault during a write all landed in it. Until faults were held to their step
these eight passed, and showed the fault in the next write. None is planned now
(`NEVER_MADE`). The helper's lines kept from other runs show none of the four
written on a POW Elite's copy on 1.0.0, nor on a BASICR4's `R1phy`, `R1rest`, its
`fctry` on any way back (131 runs) and its table on `esphome>sonoff` (9). On the
S60's copy in `ota_0` the second half of the app is written each time (40 of 40):
Tasmota's safeboot reaches into it there.

**A kill during a one-sector write came once it was done**, and passed, until
it was held to the helper's own lines too: by the helper's own clock a write of
one sector takes 30 ms (the median of 1,851; 10 at the least) and one of 16
sectors 320 ms, and the device was not held between looks.

**D5's faults tried the step after it** until they came as it begins. They
came once 40% of its data had moved, but D5 tells one share, all of it, as the
bootloader's block is written: in the 2,904 D5s kept with no fault in them it
was done 0.05 s later. Of 182 outages, weak networks, signals and computers
off or asleep brought there, 55 began after D5 was done by the log's whole
seconds, and the other 127 within 1.5 s of it, before or after it the log does
not say: 162 of the 182 were passes, which show those faults at the first
moment of S1, I1 or R1. Kills there did land in D5 (92 of 92). At every other
step the kept logs show none that came after it.

When faults were timed, with the helper on the stub from the S60's public
dump, nine power cuts and crashes at the helper's writes of under a second
(`D5w`, `I1id`, `I1sel`) were MISTIMED. On the classic ESP32s, `D5w@50` was a
BRICK, as a cut inside the bootloader's write should be.

Before the helper, the code passed the whole suite: all 1,520 scenarios on the stub,
each that did not pass at first passing when run again, and 72 of the 73 cloud
ones against the real eWeLink. Every cloud scenario that failed or was
NOT-FIRED on the way had the device stay off eWeLink for its whole turn,
another run's command having reached it; each passed on a later try but one,
whose device was never online in its turn in four tries over five hours.
Once every command waited for its run's own turn, the 13 cloud scenarios
that had failed or been NOT-FIRED that way, run again three at once on a
kernel without `/proc/net/nf_conntrack`, all passed at the first try; nine
times a run waited for a turn of its own to send its command. Run across
several computers, with the Beken suite and the attended runs beside it, that
took about twelve hours.

An emulated device that seemed to restart with nothing on its serial
output, while the tool looked for it on its own network, had not
restarted at all: the kernel killed QEMU, the emulator's container over
its cap, as the tool swept a network for the device, a ping for each
address at once. The supervisor took QEMU's end for the device's own
restart. The serial log now says so (`board: QEMU was killed by
SIGKILL`), and the sweep starts no process an address (`SWEEP_BATCH` in
`tools/autoflash/hostsys.py`). Measured since, page cache aside, an S60
found on its own network held at most 216 MB under its 256 MB cap; a
MINIR4, read out found on its own network, 372 MB uncapped, at the edge of
its 350 MB cap. Most of that was transparent huge pages, which the test
computers set to `always`: with QEMU kept off them (`board.py`) the same
readout held 234 to 272 MB, and an S60's 207 MB. The caps and the room an
emulator waits for are set from that (`memory` and `room` in
`tools/espressif/emulator/emu.sh`), not yet measured through a whole
conversion.

The sweep is one path on every system. On Windows, in the [Windows
emulator](emulator.md#windows-from-linux), with ARP captured on Windows' side
of the link, a datagram an address set off the same three asks, about a second
apart, as a ping had; the device showed in `arp -a`, and `join.DeviceFinder`
found it from a stale address. A /24 took 2.75 s sent 32 at a time (now
about 3.2 s, below), against 7-8 s with a ping each, most of it spent starting
the pings. macOS is not tested: what it does was read from its kernel's source (the comment above `SWEEP_BATCH`).

A sweep sent too fast misses a device. Sent 32 addresses at a time, 3,200 a
second, the Beken fault suite's readouts lost their device once its Sonoff
firmware was back (`sonoff>readout:back@10:deviceoff-1` and `outage-30`): an
emulated S61 at .51, swept from its computer with the cache emptied each time,
was found by 4 sweeps of 8, against 8 of 8 with a ping each, 8 of 8 with the
addresses taken highest first, and 8 of 8 at 4 at a time (400 a second) or
slower. Each address's three asks come a second apart, so each falls in the
same place in a burst, and the emulator keeps only the newest 64 frames waiting
for the firmware (`wifimac.py`'s `_rx_flush`): an early address loses all
three. A real network carries a broadcast about a millisecond at Wi-Fi's basic
rate, so the sweep now goes no faster than that (`SWEEP_BATCH`).

#### Still open (Espressif)

- **An update command ignored.** Now and then the stock device, back on
  eWeLink after a send cut off part way and a restart, ignores the next
  update command (the run says "the device never connected"), and the run
  after goes through; once, two in a row did. Every such scenario passed when
  run again.
- **A download of the installer that stalls.** Twice, after a short outage
  in the first send to ESPHome, every later download of the installer stalled
  part way. Both passed when run again; it is unexplained.
- **More emulators than the computer has cores for** slows the emulated device enough to
  fail with nothing wrong, once losing the tool until it restarted. It
  happened once at one per core too, on a virtual machine whose host was
  busy: after one fault, the device's own requests to the tool stalled
  for four runs, while it still answered. Run again, it passed.

#### What it has found (Espressif)

Each fault the suite has found is fixed, with a unit test that fails without
the fix, and its scenario was run again; the [changelog](../CHANGELOG.md)
lists them. They were of a few kinds: a power cut or a stopped run leaving
the flash half written, or the next run unable to carry on; an upload that
stalled and was waited on for good; a device taken for something it was not,
as it restarted or was too busy to answer; the network gone just before a
phase began, or as a firmware first started; trouble reported as something
else ("something unexpected went wrong", or the firewall blamed); and a
stopped run leaving a firewall rule or a safety lock behind.

What they showed about the firmware, which any change must still allow for:

- **The installer must start whatever Sonoff left.** A power cut while
  Sonoff's slot is written over, or a run stopped there, can leave it half
  written and unbootable; an installer that would not start then left the device on no network, for a
  serial cable to recover. The installer starts regardless, and the run finds
  the device on it.
- **ESPHome sent as an update confirms itself only after a minute running.**
  A power cut before then takes the device back to the firmware before.
- **Tasmota keeps an upload the network cut off.** The next upload hangs
  silently until the device restarts, so the tool restarts it first, also
  before an upload sent again within a step.
- **Just restarted, or busy, Tasmota is not yet itself.** For a moment it
  puts out a network that looks like its setup network (as `ESP_` and its
  access-point MAC, [device-names.md](device-names.md)), cannot yet say which
  slot it runs from, and may not say its template in time. The tool gives a
  device a minute after a restart, or after it is switched on, before
  judging it.
- **Official Tasmota cut off just after F4's reset** is on its own network
  with no Wi-Fi, and is set up through that network.
- **Tasmota keeps Wi-Fi details from a cut-off try.** Sent through the
  installer's own network, it joined the home Wi-Fi by itself with what an
  earlier try had left, and raised no setup network.
- **Sonoff's firmware, written back, tries its network only as it starts.** If
  the network is gone then, it stays off the Wi-Fi until switched off and on,
  which the run asks for when nothing has answered for two minutes.
- **A device whose installer send was stopped part way stays away from
  eWeLink** for a while; the run waits for it, then asks for the device to be
  switched off and on.
- **The helper may take an upload whose answer is lost.** Its move into its
  other slot cut twice (`S1@10:blips-3`), the second outage came as it
  answered: it had taken itself and restarted there, and the run, waiting
  two minutes for the answer, did S1 again (FAIL-RETRIED). Sent again, the
  upload would have moved it back where it was. So an upload cut off is sent
  again only once the helper, asked, says it did not take it
  (`helper.upload_taken`).
- **Whatever app in its other slot verifies, the helper falls back to.**
  Found by review, and tried since (`I1hd`, `installer>sonoff`): ESPHome
  written whole before the identity, or Sonoff's firmware written back whole
  before its settings, would have been started by a power cut with what it
  needs missing; so every plan makes an app whole last, and the computer
  restarts the helper into Sonoff's firmware only where it is Sonoff's own
  and as its backup has it (`helper.sonoff_by_restart`).

### The Beken fault suite

`tools/beken/emulator/fault_suite.py` does the same for the Beken devices, on
emulated ones started from the public S61s dump
(`beken-emu.sh --instance N device`,
[its README](../tools/beken/emulator/README.md)), each on a home Wi-Fi of its
own with the local eWeLink stub, so nothing reaches the internet and every
scenario can run side by side. `fault_suite.py list` lists its scenarios.

Its runner is shared with any other emulator whose devices run on bekensim:
another module of the same names (the list is `fault_suite.suite_of`'s) -
its own scenarios, routes, points, saved starts (`STARTS`, and the `prep`
that makes them), folders and gate - runs through this one's batch, starts,
record, report and command line (`main(argv, suite)`), its devices'
`Instance` naming it, so every scenario's body reads its suite's tables. What a run is given and how
it is judged stay this module's for every suite: the runs after a fault
(`RECOVERY_RUNS`), how a fault is brought, the person, and every verdict in
`tools/repo/fault_verdicts.py`. `prep-update` and `list openbeken` are the
Beken suite's own. A suite may also say why a scenario's start was not what
its route means (`start_held`): what would count as done - a pass, or an
EXPECTED-BRICK - is then NOT-FIRED, and a failure stands.

**A power cut at a flash write** (a write cut) is a scenario kind of this
runner for any suite on bekensim, the Beken suite naming none yet. A scenario
with a `part` - its `write` the part's class, which the gate samples, and
`part` where it is, as `step` and `at` say (`fault_gate.NOT_VARIANT`) - asks
its suite what to cut on the device as it is then (`cut_of`): bekensim's
`cut-at KIND:ADDRESS[:N]`, an erase cut once done (the sector all 0xFF) or a
program half way, at the Nth change covering ADDRESS from the arming; the
part's addresses; the run's event its write begins with, if it has one; and
an address nothing later writes. The cut is armed at the scenario's mark, the
event before the write's own, inside the device's container the moment the
mark comes (`fault_points`' `cut-at` action on the device's control port),
and once its step is done without it, armed again at
the address nothing later writes, as bekensim has no disarm. The suite reads
the device's serial output for bekensim's `power cut at KIND 0x...` line,
with no clock: the cut landed where its address is in the part's and the
run's last `phase` then is the part's own (for a write with no event of its
own, its step begun and not done), and is MISTIMED otherwise, a cut that
fires late included, if the device was converted all the same; one that never
came is NOT-FIRED. The device starts again by itself 5 s after the cut
(`[device] halted (exit status 1)`), so the run must convert it within the runs a person tries, as after any `deviceoff`. A
device that cannot start after the cut (`bricked`) has no runs after,
wherever the cut was - its run ended as soon as that is seen, and its
container, where the device's supervisor stops with it (an ESP8266 whose
loader refuses its flash), taken for the device's own end, not an outside
restart (`EmulatorStarts.ended_by_device`) - and is EXPECTED-BRICK where its
part is in a brick window (`window_of`), and BRICK anywhere else, a cut that
landed elsewhere included. One in a brick window that converted passes
with a note that the window recovered. Any other scenario's device that
cannot start (`bricked_now`, asked before each run and once its runs are
done), and that of a write cut that never came, is BRICK, whatever its fault,
as the Espressif suite judges it, and has no runs after; its container gone with
it is its own end as well. Each run's waits, for the cut and for the device
bricked, end at its RUN_LIMIT, the run then ended. A cut kept off
(`deviceoff-600`) is a revive: the device
switched off as the cut comes, inside the supervisor's 5 s, and on again when
the run asks, or unasked after 600 s or at the run's end, judged by the rule
the Espressif suite's revive uses. Each such scenario keeps the device's flash
journal (`flash.journal`) beside its log.

#### What it covers (Beken)

**Directions.** Every direction between Sonoff's firmware, OpenBeken and
ESPHome, from Sonoff's through the installer; from the installer, where a run
to ESPHome left a device, to each (`installer>...`); and an earlier release's
OpenBeken and ESPHome updated (`outdated>...`).

**Faults.** At each step that writes to or waits on the device, once 40% of
its data has moved, or as it begins where it moves none (N1, K1, K2, K3, U2,
U4: `STILL_STEPS`), as the Espressif suite's ([where a fault
lands](#where-a-fault-lands), `point`): the
device switched off for 1 or 30 s (`deviceoff`), the network gone - the
router off - for 5, 15, 30, 120 or 180 s, as in the Espressif suite
(`outage`), the tool killed and run again after 1 or 180 s (`crash`), and
Ctrl-C (`ctrlc`). Where ESPHome raises its own network when it cannot join
(K2), the router alone off for 150 s from as ESPHome starts, by its serial
output (`fallback`, `FAULT_POINTS`): the run sends ESPHome the
Wi-Fi details through that network, a stand-in person joining it as the run
says to and going back after, as the Espressif suite's does. At the steps that write, also a power
cut and a kill at 10% and at 90% of the data, a power cut or an outage and
another in the same run as soon as the step's data moves again after it -
the device back and written to, or fetching what the tool sent it again, or
fetching on (`double`, `second_cut`): not as the tool sends again, which a
step riding the first out may never do, nor after a time. Only a share of
the transfer the first fault landed in counts, and only data the tool
reports as moving a little after the device is back
(`fault_points.moving_again`, `output.MOVED_POLL`): the tool checks
OpenBeken's fetch at intervals and reports what moved at its next check,
so a share reported sooner may be of data that moved before the cut. If
the step or the run ends first, the next run brings the second fault at the
scenario's point, as in the Espressif suite, and a double whose second
fault never came is NOT-FIRED in both, unless the run failed in some other
way (`fault_verdicts.one_fault_of_two`). And the router giving the device a new
address once the step is done (`readdress`).

**The tool's own handling, and the network spoilt**, as the Espressif suite
tries them, at the steps that write (`OWN_HANDLING`, `NETWORK`): Ctrl-C twice,
then the run carried on (`cancel-continue`), started afresh (`cancel-new`) or
to the other firmware (`cancel-switch`); Ctrl-C twice apart, which must not
stop it (FAIL-STOPPED, as Ctrl-C once must not either), and at the countdown
it asks after one, which must (FAIL-NOT-STOPPED); the window closed, which
must stop it, the next run saying why (FAIL-NO-NOTE); a second run beside it,
which must be refused (FAIL-NOT-REFUSED) and leave it be (FAIL-DISTURBED);
the computer asleep for 10 minutes (`sleep`, its container paused and off the
Wi-Fi), or off the Wi-Fi for 30 s or 2 minutes (`pcoff`); one packet in ten
lost for a minute (`weak`), a packet of what the step moves changed with its
checksum made good (`corrupt`, its notes saying which, judged as on the
Espressif suite where none was), and a power cut or an outage and another as the
step's data moves again (`double`, above). The signals go to the tool itself,
not the recorder around it. And at B2, the eWeLink account signed in to again
beside the run (`token-login`); at B4, the backup, the run's files held to
100 KB as a disk filling, until the run says one did not fit (`diskfull`,
NOT-FIRED if it never does): the run must never go on without the whole
backup, every file as its manifest says (FAIL-BAD-BACKUP).

**A conversion carried on from another computer**, as the Espressif suite's
(`crash-1-then-elsewhere`, at N1, B4 and N2 to ESPHome, and N1, B4 and N3 to
OpenBeken, while the installer runs: `ELSEWHERE_STEPS`), judged alike: the
record N1 writes on the installer as it first answers must carry the run on,
nothing asked, and B4 take its own backup, a whole one, as a Beken record
always says Sonoff's firmware is whole. Each run's computer is a container of
its own, its firewall rules gone with it. The run elsewhere waits for the
installer to be up first, as its serial output says (`INSTALLER_UP`, for
`ELSEWHERE_WAIT` at most): cut off in N1, the device may not have started it
yet, and a run then finds Sonoff's firmware, which it must be told the
firmware for, as any run from it. The moves between converted firmwares run
no installer, so keep no record to carry them on elsewhere.

**The network gone inside the end-of-run check** (`end:outage-30` and
`end:outage-120` on `openbeken>esphome` and `esphome>openbeken`,
`fault_points.END_CHECK_ROUTES`), as the Espressif suite's: its run followed
from the route's last step, and its fault at the same point
(`fault_points.end_check`).

**The read of Sonoff's settings cut off** (`B4@settings-read`, on
`sonoff>esphome`), as the Espressif suite's (`settings_scenario`, which the ESP8266
suite's run too). The power and the router go from inside the emulator, as in the
end-of-run check; the tool is killed or signalled from outside it, as anywhere, so
may land once the settings are read and before the step ends. No setting is changed
between two runs here: the installer replaced the device's Sonoff firmware, so a power
cut starts the installer again (`fault_coverage.NOT_IN`).

**A stale record of a run** (`installer>esphome:start:stale-complete` and
`stale-running`: `STALE_SAID`). A Beken device's record outlasts its run, at
the download slot's end, which Sonoff's updater keeps for a later run's
installer to find; an Espressif helper's is erased as the next one is
installed. On a device on the installer, this computer's records of it taken
away as above, a record is written through the installer's `POST /write` in
the place its `/info` names (`plant_record`): an earlier run's of this device,
complete, to ESPHome; or another run's under way, to OpenBeken, saying a backup
was taken and Sonoff's firmware written over. Then the tool to ESPHome, given
`--firmware` but not `--new`, which would leave any record out by itself:
only its being over keeps the complete one, a run's history, from being
carried on, and only `--firmware` naming another firmware the one under way,
as `run_record.to_carry_on` has it (the same firmware would carry it on, as
`crash-1-then-elsewhere` does).
Carried on is FAIL-STALE-CARRIED, and left out without the run saying why
FAIL-STALE-UNSAID. The device must then hold the run's own record, read from
the emulator's flash: one of its runs' ids, complete, to ESPHome, saying the
backup was taken and Sonoff's firmware whole, as every Beken record does,
nothing of the planted one merged in (`Record.merged`; FAIL-STALE-MERGED).
And the run must take its own whole backup (FAIL-NO-BACKUP). A record that
could not be planted is NOT-FIRED.

**The installer's writes** (N2, N3, N4), as the Espressif suite's helper
writes are cut: before, during and after each of their parts - the download
slot's header cleared, the body, and the header written last - by the event
each begins with (`WRITE_PARTS`, `write_point`), a power cut at each and a
kill during the body and the header. A cut before the header is whole must
start the installer again, and the run write only what is not there yet; one
after it, the new firmware.

**The installer's own network** at N1, as the Espressif suite's at C3: the
router off as the installer starts, until the run gives it the Wi-Fi there
(`ownnet-given`, NOT-FIRED where it never does), the stand-in person joining
its network as the run says to. Not the router off for 150 s alone, as at K2:
that ends before N1 has looked for the installer on the home network, and the
installer, back on it, is never looked for on its own.

**The bootloader's write.** Each route also has the device switched off 10,
50 and 90% of the way through its bootloader writing the new firmware in
(step `apply`), by the bootloader's own output of how far it has got: the moment a real device
is likeliest to be left unable to start.

**An image the bootloader refuses** (`badimage`). Each step that sends an
image the stock bootloader installs - Sonoff's firmware's (B2), the
installer's writes (N2, N3, N4) and OpenBeken's fetch of ESPHome (O1) - is
given one spoilt once (`--simulate-bad-image STEP`): at B2 and O1 one byte of
its body changed, fetched whole but failing the bootloader's CRC check; from
the installer, which checks every image on your computer first, its header's
hash of the firmware changed and its CRCs made good, so that only the
bootloader, hashing the firmware before it writes anything, refuses it
(`images.as_written`). The device starts the firmware it had again - Sonoff's,
the installer, OpenBeken - and the tool must see that and send the image
again by itself. Where the device refusing it is on firmware the tool can
restart - OpenBeken at O1, the installer at N2, N3 and N4 - it is also spoilt
once more than the run sends it again (`badimage-restart`), and the run must
then restart the device, as a person switching it off and on would, and send
it afresh: OpenBeken by its own command, the installer by `POST
/restart?again=1`, after which the bootloader tries the image again, refuses
it again, and starts the installer, and the run sends the image again, whole.

**In ESPHome's safe mode** (`safemode-ten`, to OpenBeken and to Sonoff's
firmware), as the Espressif suite's: the saved ESPHome is switched off as
soon as its update service answers after each start, until it starts in safe
mode, that service alone on LibreTiny's port 8892 and no page. The tool, run
then, must know it for ESPHome in safe mode and wait for it to start as
itself, never take it for a device on Sonoff's firmware
(FAIL-TAKEN-FOR-SONOFF). Safe mode lasts five minutes, in the emulator as on a
device ([docs/beken-research.md](beken-research.md#esphome-in-safe-mode)): a run
that found ESPHome started as itself again came too late (MISTIMED).

**On a build of its own** (`ownbuild-replaced`), as the Espressif suite's:
the saved ESPHome given a build of its own through its update service, as a
builder that adopted it would, then the tool to ESPHome, which must leave it
be, and with `--replace-own-build` put the published build back, judged then
as an update (`outdated>esphome`'s steps).

**Its names.** At the end of every scenario, whatever its outcome, as in
the Espressif suite (`fault_verdicts.names_judged`), the names the device
asked its router's DHCP for and the networks it put out are kept with the
result and judged: each must be one made from its MAC, read from its
flash's factory record (`fault_verdicts.name_problems`, from
`tools/autoflash/names.py`): `wlan0`, Sonoff's own, before (or its
kind's own, an Orb Socket's `sonoffws01-123456abcdef`);
`autoflash-recovery-CDEF` on the installer, which must be among the
hostnames where a run went through it - as the run recorded its route, the
way the runner settles it (`routes.run_through_installer`: its firmware
from `routes.route_source`'s source, a route with a step whose transfers go
through the installer, the family's `OWN_NETWORK_STEPS`; here those with
N1), and shown to have run it (`fault_verdicts.reached_installer`: it began
from the installer, the step that sends it - the family's `INSTALLER_SENDERS` - is
done, or a step on it began, by its "began" event; a run stopped while sending it,
or failed after writing, is not shown to have, so no interim name is asked of it:
a deliberate under-approximation, its blind spot a send that did boot the installer
and was stopped with no step on it in a later run), asked of the Espressif suite's runs alike; and a converted device's
firmware's own at the end, `openbeken-abcdef`, `esphome-abcdef` or Sonoff's
own back on Sonoff's firmware. Where nothing else failed and the device was
converted, or read out, a wrong one is BAD-NAME, with what was wrong kept
with the result; so is a device whose MAC could not be read, as nothing
could be judged. The networks are each one the station heard since the
emulator started - Sonoff's firmware's too, which in the emulator has its
home Wi-Fi from the start and puts out none - kept in the state's
`air/networks_put_out` as the device's loop looks at the air every half
second (`device_state.follow_air`, `access_point.NetworksPutOut`): bekensim's
station hears a network for 3 s after its last beacon, so one up only for a
moment is kept too, where `air/network`, the one on the air now, is gone by
the run's end; each look comes before the loop asks why the boot would end,
so the last before a boot is switched off or stopped hears what came up
since the one before. The station keeps one network at a time, taking
another's beacon for a new one, so of two put out at once it may hear only
one; none of this project's firmware puts out two. The Espressif suite's
come from its QEMU's serial log, a line each time the fork's station joins
one; either engine's could feed the same record.

**Readouts** (`sonoff>readout`, `openbeken>readout`): the Espressif suite's,
for a Beken device, found by its hardware address as every device is.

- A device fresh from Sonoff's firmware read out unattended; also with the
  device switched off for a second or this computer off its Wi-Fi for 30 s,
  once 40% of the flash is read, and once 10% of Sonoff's firmware has been
  fetched as it is put back (the readout OpenBeken fetching it, the part only
  the readout has); and with the tool killed mid-read. In the read,
  too, what a conversion's steps that write are tried with - the tool's own
  handling, but Ctrl-C at the countdown, which a readout never asks, and the
  network spoilt - and Ctrl-C once, the account signed in to
  again, the device given a new address as the read ends, and the disk
  filling as the read ends, as the readout is written. And the readout
  OpenBeken sent spoilt (`--simulate-bad-image readout`), as a conversion's
  image is at B2: the bootloader refuses it, the device starts Sonoff's
  firmware again, and the readout run again must read it whole.
- After each, as a person would: the device is switched off and on where the
  run says to, Sonoff's firmware put back with the tool
  (`run --firmware sonoff`) where the device was left on OpenBeken, and
  otherwise the readout run again. It passes when a run kept `readout.tar`,
  unsent (the suite gives it no API, `--no-api`), holding every file [readouts.md](readouts.md#what-is-in-one) lists
  for a Beken device and the whole 4 MB flash (FAIL-READOUT), and the device,
  switched off and on, starts Sonoff's firmware and is back in eWeLink
  (FAIL-NOT-SONOFF).
- The readout with no fault is sent to the API beside the emulator instead,
  and judged by what the API was asked and kept, as the Espressif suite's is
  (FAIL-NOT-ASKED, FAIL-NOT-SENT, FAIL-NOT-STORED, FAIL-READOUT,
  FAIL-KEPT-UNSENT), copied beside the scenario's log (`...-api/`).
- **A readout of every device** (`sonoff>readout-all`), the same scenarios as
  the Espressif suite's - each made-up account of
  `tools/ewelink/stub_cloud/accounts.py`, listed by the S61's stub beside it,
  and the mixed one with the device switched off or the computer crashing in
  the S61's read, run again until a run finishes - each run judged as that
  suite judges one, by the part of the API's `requests.log` it made (the API
  goes on beside the device between runs), copied beside the scenario's log
  (`...-api-N/`). `tests/beken/emulator/test_fault_suite.py` holds the two
  suites' lists of them to one another.
- A readout of a device on OpenBeken must keep its first stage alone, as the
  Espressif suite's of a device on Tasmota (FAIL-READOUT, FAIL-EXIT), serving
  the device nothing (FAIL-SENT), which must still answer on OpenBeken
  (FAIL-DISTURBED).

#### Running it (Beken)

```sh
tools/beken/emulator/fault_suite.py prep      # the starting devices: on the installer, OpenBeken, ESPHome
tools/beken/emulator/fault_suite.py prep-update   # and on an earlier release's OpenBeken and ESPHome
tools/beken/emulator/fault_suite.py starts beken.txt   # those the scenarios in a file begin from, where not ready
tools/beken/emulator/fault_suite.py list > beken.txt
AUTOFLASH_BEKEN_EMU_WORKERS=2 tools/beken/emulator/fault_suite.py batch beken.txt   # what has not passed yet
tools/beken/emulator/fault_suite.py report
```

`--first-instance N` on `prep`, `prep-update` and `batch` numbers the
emulators from N, as on the Espressif suite, to keep clear of another run on the same computer
([several at once](emulator.md#several-at-once)).

`prep` runs two chains (`PREP_CHAINS`), each from a fresh device on its own
instance, side by side where it has two: the run stopped on the installer,
and the conversion to OpenBeken then ESPHome. `prep-update` is one run of the
earlier release's prep.

`prep` saves the starting devices in `captures/emulation/beken/saved/`, each
named for the device's kind and MAC (`esphome@sonoff-s61-cdef`), as the
Espressif suite's are ([each device's own](#running-it-espressif)); one under
a name before (`esphome`, `esphome@sonoff-s61`) is never used. Another kind's
results and prep logs go beside the S61's, in `suite-<its key>/`, unless
`AUTOFLASH_BEKEN_EMU_SUITE_DIR` says where.

**A batch makes the starting devices it needs**, as both suites do
([how](#the-fault-suites)). Here an `outdated>` scenario begins from
`outdated-openbeken` or `outdated-esphome`, which `prep-update` makes, and the
others from what `prep` makes. A device's `firmware.json` holds the OpenBeken
or ESPHome pin of a converted one, the helper's pin of the one on the
installer, and the earlier release of an update's. Without them a scenario
would fail on every one beginning from the missing device, an `ERROR` for
each. The names the devices are kept under are read from the public dump,
which is fetched (`beken-emu.sh dump`, within `FETCH_LIMIT`; a failure stops
the run) only once a making is to be done: `batch --no-prep` and `starts
--check` refuse without fetching or reading it, and with
`AUTOFLASH_EMU_NO_CLOUD=1` a making that would fetch it refuses at once.

`prep-update` makes the update scenarios' devices through the earlier
release's own suite, which takes no `--first-instance`: its prep is made to
start on the instance given (`earlier_on`), in a tree of the device's own
(`captures/emulation/beken/legacy/<release>-<device>/`), so two devices' are
made side by side, within `EARLIER_PREP_LIMIT`, its log in
`prep-update.log`; a batch told to stop while it runs stops it and its
emulator too. `list openbeken` gives the four scenarios a new OpenBeken
build must pass ([updating-firmware.md](updating-firmware.md#5-test)).
`check` runs each final firmware with no faults, installed from Sonoff's
firmware, then each taken to the other and back to Sonoff's, and holds each way to the
end-of-run checks too, on each firmware to its button switching the relay
([how long it is held](../tools/beken/emulator/README.md#the-devices-board-boardpy)), to
a relay two pins work being worked in Sonoff's steps, on OpenBeken to what its driver
sets up, and to the inching set in Sonoff's firmware last, after a readout where the way
begins with one ([what is looked for](emulator.md#buttons-and-wall-switches)),
on the two emulators `--instances` names, else on the first two free on your
computer, which it claims while it runs. It is what `tools/repo/emulator_check.py DEVICE` runs for each Beken
device: the S61 from its public dump, the Basic Gen5 from a flash rebuilt
from that dump and the Basic Gen5's official file, the Orb Socket the same
from your copy of its file (`AUTOFLASH_BEKEN_EMU_OFFICIAL`), each with its logs in
`captures/emulation/device-check/DEVICE/`. A device the tool only reads out
is read out instead, and a conversion of it turned down (`READ_OUT_WAYS`),
each then to switch its relay by its button on Sonoff's firmware. Checks started at once on one
computer each take their own emulators. The ESP8266 emulator's device is
checked by the same `check`, given its own (`check_way`'s `suite`):
`tools/espressif/emulator/esp8266/check.py`, which `emulator_check.py
sonoff-s20` runs.

Each emulated S61 takes a core, so two workers suit a laptop. Sonoff's
firmware restarts by itself once it has its update, in the emulator as on a
device, so the tool asks for a switch off and on only after a fault.

#### Reading its results (Beken)

Results are in `captures/emulation/beken/suite/`
(`AUTOFLASH_BEKEN_EMU_SUITE_DIR` names another folder), each scenario's
folder in `logs/` laid out as the Espressif suite's, `dhcp.log` among it:
every address the router gave the device (`fault_verdicts.keep_dhcp_log`, as
both suites keep it); and `serial.log` and `stub.log`, the device's serial
output and the eWeLink stub's log, which its emulator begins again with the
next scenario (`fault_verdicts.keep_log`). A scenario passes
when the device is converted, as both suites judge it (FAIL otherwise, as
for the installer, above), and none of these applies:

| Verdict | Means |
|---|---|
| FAIL-CHECKS | the report's end-of-run checks did not pass, as on the Espressif suite. The relay pin drives the emulated meter's load, so the check of a device with a meter (the S61) must also say the meter confirms the switch, and one of a device without (the Basic Gen5) only that the relay switched, as its kind in the run's record says (`fault_verdicts.meter_demand`, back on Sonoff's firmware too) |
| FAIL-HANDSHAKE-SLOW | the device's quickest finished TLS handshake with the stub, in the device's own time, took over `HANDSHAKE_FAIL`, or the run failed and every handshake it ended took `HANDSHAKE_FAIL` or more (a device never online, a CPU too slow the cause) - unless the scenario's fault holds up the network (`NETWORK_STALLS`), which could have ended them: the run then stays a plain FAIL, and the notes say why. Over `HANDSHAKE_WARN`, or a try ended after `HANDSHAKE_FAIL` or more though another finished or ended sooner, the notes say so (`handshake_warning`). Both lines, and why each is where it is, are in `tools/repo/fault_verdicts.py`, against the 20 s connect timeout Sonoff's firmware gives its connection, handshake included. A handshake the stub could only time by the wall's clock is noted (`handshake_wall`), never judged. Each handshake's time is in the scenario's `stub.log`, and the notes keep the quickest and slowest (`handshakes`). Judged by the quickest: the emulated CPU's speed slows every handshake alike, where a fault slows only those it falls on. The Espressif suite has no such check: its devices' handshakes run on QEMU, timed by the wall |
| FAIL-SCREEN | as on the Espressif suite, each run recorded through `tools/repo/unattended_run.py` |
| FAIL-NOT-LATEST | a device converted to OpenBeken or ESPHome, updated from an earlier release's or not, does not run your checkout's release of it |
| FAIL-SPOILT-FIRMWARE | a device converted to Tasmota on an ESP8266 does not hold the pinned Tasmota byte for byte, or a packet was changed in what its Tasmota fetched as its own update and Tasmota refused none of it (`spoilt_firmware`) |
| FAIL-OLD-SETTINGS | as on the Espressif suite: a device converted with its read of Sonoff's settings cut off has not the inching last set there, whatever became of its fault |
| FAIL-OTA-URL | after a Tasmota's own update given up, on an ESP8266 (`ownupdate`): Tasmota's update address is not the one it had, or it was asked for something meanwhile |
| FAIL-UNEXPECTED | as on the Espressif suite: a run stopped by an error the tool did not see coming, even if the next run converts the device, and whatever else the scenario came to, an EXPECTED-BRICK too: only BRICK is said before it - by its words, or by the run's own outcome classing its stop a crash (`tools/repo/fault_verdicts.py`, both suites') |
| NOT-REACHED, NOT-FIRED | as on the Espressif suite |
| EMULATOR-RESTARTED, EMULATOR-LOST-AGAIN, EMULATOR-STOPPED | as on the Espressif suite, bekensim in place of QEMU |
| MISTIMED | the fault took hold only once its step was done (`bring`: the device seen off, the router or computer off, the signal given; not an ESP8266's cut [after a commit](#the-esp8266-fault-suite) that came before the new firmware started), or a packet was found changed only then; or in safe mode, ESPHome started as itself again before the run came (it lasts five minutes) |
| NOT-READY | the emulated device could not be started for the scenario |

#### What it cannot show (Beken)

- **Timings.** The emulator runs the real firmware far slower than a chip, so
  a step's length, and the moment of risk as the bootloader writes the new
  firmware in, are its own, not a real device's.
- **Radio.** The device's Wi-Fi is a TAP device bridged onto a Docker
  network: a fault takes the computer off it, with no signal to weaken.
- **The wiring.** Only the meter is wired, with no relay or button, so a pass
  says the firmware reads a meter on the pins its config names, not that
  those are the device's ([emulator.md](emulator.md#known-gaps-beken)).

#### What whole runs have shown (Beken)

With every fault at its point, a sample: a scenario for each point and
kind of fault, each step of every route, and the runs carried on elsewhere,
74 scenarios. All passed but a power cut as K2 begins, on both routes
through the interim firmware the routes then went through, which left its
settings in the flash; the installer, which keeps none, took its place.

Before, the code passed every scenario, every direction end to end in the
emulator, faults and all, from the public dump of a real S61: a whole run of
all 582, each that did not pass at first passing when run again.

#### Still open (Beken)

- **A real device.** Real S61s have been converted, as their runs' reports
  showed, but whether one answers as the emulator does (OpenBeken's
  `/api/flash` returning its raw flash, and Sonoff's checks of a rebuilt
  image) is not known
  ([Beken research](beken-research.md#questions-still-open)).

#### What it has found (Beken)

Each fault found is fixed, and its case is in the suite. What they showed
about the firmware and the emulator:

- **ESPHome holds an update cut off part way for up to 105 s,** its update
  service taking nothing else meanwhile, so a run started again in that time
  times out. The tool waits that out once, then sends the update again
  (`outdated>esphome:U1@10:crash-1`).
- **An OpenBeken just restarted cannot be told restarting again by its
  uptime against the one before alone.** Restarted by the stock bootloader
  refusing ESPHome, it has been up for less than it takes to start again
  (`sonoff>esphome:J2:badimage-restart`). Its restart is told as Tasmota's and
  the helper's are (`restart.restart_openbeken`): by its uptime gone back, or
  shorter than the time since it was asked, never by looks missed on the same
  start, which a Wi-Fi blip loses too. Its uptime is also set against
  the time since the device was asked (`step_esphome_check` in
  `tools/autoflash/routes/beken/arrived.py`), which held only once the
  emulated device's time was held to the wall's: running free, it outgrew the
  time the tool counts. This is apart from the firmware's own clock falling
  slightly behind the emulated device's time
  ([the emulator's README](../tools/beken/emulator/README.md)).

### The ESP8266 fault suite

`tools/espressif/emulator/esp8266/fault_suite.py` puts the Beken suite's
faults in the way of every ESP8266 route, on emulated S20s
(`esp8266-emu.sh`, [its README](../tools/espressif/emulator/esp8266/README.md)),
and cuts the power at each flash write a conversion makes. It runs through
the Beken suite's runner ([above](#the-beken-fault-suite)): the module holds
only the ESP8266's tables - routes, steps, starts, the write table, the
brick windows, its gate - and what it judges otherwise. Its command line is
the Beken suite's, less `prep-update` and `list openbeken`.

#### What it covers (ESP8266)

**Directions.** From Sonoff's firmware to Tasmota and to ESPHome, and each
back to Sonoff's firmware (`ROUTES`). No move between Tasmota and ESPHome
is built on an ESP8266, so none is tried. Besides the test flash every
scenario starts from (`sonoff`: Sonoff's app in user1, boot.bin one the
probe was run on), three starts have a premise of their own, each built
fresh (`FRESH`, `esp8266-emu.sh flash`'s `--unprobed` and `--user2`):
`unprobed`, whose boot.bin the probe has not seen, so the run goes by option
A and, to Tasmota, by way of lite (W2); and `sonoff2` and `unprobed2`, with
Sonoff's firmware in user2 as after its own update. A run from one that did
not go as the start means (`start_held`: option A, lite, the installer never
moved into user1, R1 writing Sonoff's firmware back into user2) is
NOT-FIRED, whatever else it did. The routes from those starts other than
`unprobed` carry write cuts alone (`CUT_ROUTES`).

**Back from where a stopped conversion left the installer.** Eight more
starts are the installer where a run to Tasmota stopped part way leaves it,
each a route back to Sonoff's firmware run anew from there (`routes/esp8266`'s
`installer` source: A5, B4, R1, R2) whose R1 writes are cut (`CUT_ROUTES`).
Six are saved by `prep` (`STOPPED`), each a run from a fresh device whose
computer is killed at a point of its own, as the Beken suite's `installer`
start is made: `stopped-user1` (L1's high link begun, the installer in
user1), `stopped-high` (L1 done), `stopped-user2` (from `unprobed`, by
option A, W1 part written: started again, its installer can read no Wi-Fi
from Sonoff's settings and raises its own network, where the run begun anew
finds it, as it names the device: prep's run from there is given
`--device-mac`, as a person's unattended run must be to carry on from
there (`NAMED_STARTS`, the runner's `named`, which every scenario from
another start leaves off, as a person's run usually does). Its writes are
cut on another route, so one scenario starts there,
`stopped-user2>sonoff:start:unnamed-stop`: its first run names none, which
must stop, nothing filed under the device, then a second, named, converts
it, the installer given the Wi-Fi on its own network first:
FAIL-NOT-STOPPED where the first went on. Until its installer joins the
home network, it asks DHCP for no name, so its network's name is judged as
its interim one then, `own_network_start`), and from Sonoff's firmware in user2 `stopped2-user1`,
`stopped2-high` and `stopped2-user2` (W1's move into user2 done). Two are
made live as each scenario begins, the installer left running (`LIVE`,
`make_live`): `written-high` and `written-user2`, W1 written whole and never
restarted, eboot in sector 0 under the installer - a run begun anew on the
saved `stopped-high` device, or on a fresh `unprobed` one, with
`--simulate-lost-restart W1`, stopped as W2 begins (not the saved run
carried on: that looks for the device where it last was, and started again
it may have another address) - a layout no saved device keeps, since
started again eboot starts what W1 wrote. Each is held to the layout it leaves
(`start_held`, `LEFT_BY`): R1's result says what it read and the stages it
ran (`sonoff.back_stages`), and one that read any other layout - but one
R1's own stages lead to after a cut - is NOT-FIRED.

**Faults.** At every step of each route, the Beken suite's core faults; at
each step that writes (`routes/esp8266`'s `DESTRUCTIVE_STEPS`), its timing,
handling and network faults, `readdress-new` (but at F4, the last step,
after which nothing asks the router again: `READDRESS_NOT_AT`) and, on the routes to
Tasmota or ESPHome, `cancel-switch` at B2, L1, and W1 or I1: past B2 the
device runs the installer, from which a run begun anew goes on to either
firmware (`routes/esp8266`'s `installer` source), and past W1 or I1 the
firmware it went to, with no move built between Tasmota and ESPHome
(`fault_verdicts.switch_offered`, from the routes' own tables, as for every
family); `token-login` at B2,
`diskfull-once` at B4, `ownnet-given` at N1, the end-of-run check faulted
at the end of each conversion to Tasmota and to ESPHome
(`fault_points.END_CHECK_ROUTES`: its outages, and the device itself off for
30 s, `deviceoff-30`), the read of Sonoff's settings cut off at B4 to Tasmota, and the
setting changed after it to each firmware (`fault_points.settings_scenarios`),
and a bad image at B2, W1, I1, R1, L2 and W2
(`BAD_IMAGE_STEPS`). The steps that move no
data are faulted as they begin (`STILL_STEPS`, and `STILL_ON` by route: W2
on the direct route, L1 by option A); a double's second fault there comes
as the step goes on to its own next work (`AGAIN_AT`: F4's template, sent
by commands; L1's installer sent again once a power cut put Sonoff's
firmware back; at W2 on the direct route, which only waits, the full
Tasmota joining the Wi-Fi, by its serial output), never as the transfer
before it moves again, and where a step has none the double is left out,
with why (`DOUBLE_NOT_AT`: L1 by option A, after an outage, only reads where
the installer runs and keeps the record). A bad
image at W1, I1 or R1 is refused by the installer block by block and sent
again by the run's own write, within the step (`sent_again`: the
installer's refusal in its serial output and a write after it, the step
begun once, and the run that spoilt it converting), where B2's is sent again
as the Beken suite's are. At L2 and W2, which have Tasmota fetch the image as
its own update, it is judged by Tasmota refusing a send, as the run records it,
and the image served again in the same run, and a packet changed on its way
(`corrupt-once`) by the refusal too: never by the device living, which one that
took a spoilt installer has been seen to.

That update given up is this suite's own fault, `ownupdate`
(`own_update_scenario`), at the same two steps: the image spoilt every time it
is sent (`ownupdate-spoilt`), or the device kept from the computer's ports as
the step begins (`ownupdate-unreachable`); and at L2 that too, with Ctrl-C
twice while Tasmota still tries to reach it (`ownupdate-stopped`), when the
address must wait for its restart. The run must stop
(FAIL-NOT-STOPPED), Tasmota answering with the update address it had; the tool
run again, with nothing in its way, converts the device. On `tasmota>sonoff`
that address is set first to one inside the emulator that writes down what asks
there (`owners_address`), and it must never be asked (FAIL-OTA-URL): Tasmota
reads its address afresh for each try, so one put back before it has restarted
is fetched from, and installed unchecked.

A readout of a fresh device, sent to the API beside
the emulator, is the one readout scenario; the check reads out a device and
starts its kept copy too. Not here, each with its reason
beside `BAD_IMAGE_STEPS` in the module, and its cell in
`tools/repo/fault_coverage.py`: a bad image at X3, which ESPHome on an
ESP8266 takes; `badimage-restart`, the Beken bootloader's;
the update routes (fw-liberator-jve) and an earlier release's run taken up;
the shared families fw-liberator-yvi is for; faults inside a readout
(fw-liberator-5z2); the way back with no backup on the computer
(fw-liberator-5aj); ESPHome's own network at I2 (`fallback`), seen on the
emulated ESP8266 since by the attended suite (`s20-to-esphome-own-network`),
its fault scenario not written yet; and a stale record of a run: an
ESP8266's outlasts the way back, which keeps it (`sonoff.restore_ranges`),
so a later run's installer finds it, as a Beken device's - its scenarios
are not written yet. The
scenarios that cannot pass yet are left out of the list until their issues
are fixed, each naming its issue (`NOT_YET`, by id), and `list`, a batch and
the gate say how many, by issue: the end-of-run check's outages, all four,
and `sonoff>tasmota:F4:outage-5` (fw-liberator-f41: in the emulator, a
joined device, whatever firmware it runs, never joins the Wi-Fi again once
the access point was off).

**A power cut at each write** (the write table, `sequences` and
`ROUTE_WRITES`). Every write a fault-free conversion makes is a part of a
sequence: the routes' own plans, made by their own makers
(`helper.link_plan`, `link_start_plan`, `tasmota.tasmota_plan`,
`esphome.esphome_plan`, `sonoff.restore_plan`, `boot_bin_plan`) with the
pinned images and the test flash's layout, and what the routes write
besides: Sonoff's updater at B2, the installer's pins of its own link, the
run's record, the staged uploads of L2, W2 and X3 and eboot's copies of
them. No address is typed. Each part is cut where its outcome can differ:
erased (`@erased`: bekensim's `erase:ADDRESS:N`, the sector all 0xFF),
half written (`@during`: `program:ADDRESS:N`, a sector's middle, or the
start of a write that is one short program; of a longer write, the middle one
of the sectors the route's fault-free run writes, by its kept journal, as the
installer leaves a sector already right: `cut_address`), and a sector written whole
with its first bytes last - sector 0, the flag - at those bytes (`@last`).
A part that decides nothing by itself (a body, a Wi-Fi sector, settings, a
parameter copy, a clear) has one cut. Each sequence is cut once, on the
first route that makes it, so the installer's links are cut on the way to
Tasmota and not again to ESPHome. Ids are
`ROUTE:STEP<part>@KIND:deviceoff-5`, the part named as its event names it
(`sonoff>tasmota:L1user1_start-parameter_flag@erased:deviceoff-5`); the
address goes in the result's notes (`cut_at`), never the id.

A cut is armed inside the emulator as its write's own event comes, or as
its step begins for a write with none (the updater's, the record's, the
staged uploads and eboot's copies), counting the changes at the same
address before it in the step (`cut_of`, `n_of`). A parameter copy's address
is chosen as the cut is armed, from the device's flag then
(`fault_points.chosen_cut`): the copy the flag does not name, at its first
byte, which every write of it covers - Sonoff's SDK programs only its
parameters' 1180 bytes there. A write one route's run makes and another's
finds right already is cut on a route whose run makes it (`CUT_ON`). Where it
landed, MISTIMED, NOT-FIRED, the revive and EXPECTED-BRICK are the runner's
([above](#the-beken-fault-suite)).

**The brick windows** (`WINDOWS`): sector 0 from its erase to its first
bytes (eboot over boot.bin at W1 and I1, boot.bin back over eboot at R1),
and eboot's copy of a staged update (L2, W2, X3), its command in RTC
memory. A device that cannot start after a cut there (`bricked`: its
flash refused, or no loader's or firmware's line over its next boots since
it last lost its power) is EXPECTED-BRICK; one
that converts passes, noted "in the window, recovered", which says the
window is smaller than the table has it. A device that never lost its power
is never judged bricked, but for one whose flash its loader refuses
(`invalid ESP image magic`): a software brick, its own firmware having
written a sector 0 that cannot start. The supervisor's `bekensim refused
how it was started` alone is not one: it says so of any option bekensim
refuses. `report` lists each window's cuts
with their verdicts, their spans, and the cuts beside them
(`window_report`).

**After each commit**, the new firmware about to start: the power cut as its
restart begins (`AFTER_COMMIT`, `...:L1@high-restart:deviceoff-5`). W1 and I1
are over a moment after that restart is asked for, sooner than a cut takes
hold, so one that came after its step is judged by the device
(`after_commit_scenario`): it counts where the serial output shows the
installer restarting, then the power lost, and nothing started between, not even
eboot handing over to it (`~ld`); else it is MISTIMED.

**The revive**: the staged uploads at L2 and W2 cut and kept off
(`deviceoff-600`) until the run asks for the device to be switched off and
on.

**The table held to what is written.** `prep` runs each route once with no
fault, keeps its run's flash journal (`suite/journals/`) and walks it
against the table (`walk`): each change must be of the part being written,
or of the next in order (past one that may not come: the helper writes only
what is not right yet), or what the firmware then running writes of its own
(`OWN_WRITES`: Sonoff's stores and SDK parameters, Tasmota's settings,
ESPHome's preferences, the installer's record and Wi-Fi sector), and every
part must come, and every part cut on that route too, with the erase or the
program each of its cuts waits for, so no cut waits for a write its route
never makes. Where one does not, that run's chain fails naming the
change or the part: the table is stale there. A saved start whose routes' kept journals
the table no longer holds is not ready (`start_problem`), so `starts
--check` and a batch say so too. A write cut from a fresh device begins from
no saved start, so a batch with one needs the start whose prep walks its
route (`walked_by`) all the same: no cut runs against a stale table.

**Its handshakes** with the stub are noted, never judged
(`HANDSHAKES_JUDGED`): the Beken suite's margin is its firmware's 20 s,
and what an ESP8266's firmware allows is not known.

#### Running it (ESP8266)

```sh
tools/espressif/emulator/esp8266/fault_suite.py prep        # the saved starts, each route's journal walked
tools/espressif/emulator/esp8266/fault_suite.py list quick > esp8266.txt
AUTOFLASH_ESP8266_EMU_WORKERS=4 tools/espressif/emulator/esp8266/fault_suite.py batch esp8266.txt --first-instance 61
tools/espressif/emulator/esp8266/fault_suite.py report
```

`prep` (and a batch's making) saves `tasmota`, `esphome` and `tasmota2` (on
Tasmota from Sonoff's firmware in user2), and the five `STOPPED` starts, in
`captures/emulation/esp8266/saved/`, each with the backup its run took,
which the way back writes, and the run it stopped; it then runs each
stopped start, and each live one, back to Sonoff's firmware with no fault,
its journal walked. Every other start is built fresh for
each scenario, or made live as it begins. `list` has 786 scenarios, `list
quick` 630, `list gate` 693 and `list gate small` 91, 196 of them cuts at a
write or after a commit (29 December 2026). Its instances are one chip
(`AUTOFLASH_ESP8266_EMU_CHIP`, `CHIP`), so a saved device, its backup held to
its chip, starts on any of them. `prep`
runs its 14 chains (`prep_chains`: each a start's run from a fresh device,
and the runs from it, or from the start it saves, back) on an instance each,
as many at once as `AUTOFLASH_ESP8266_EMU_WORKERS` says or the computer has
cores, from `--first-instance` on; the one from `written-high` once
`stopped-high` is saved. A start's `firmware.json` holds the stub CA its
Sonoff firmware trusts besides (`stub_ca`), and the SHA-256 of the
installer's links and of the ESPHome image (`recipe_of`), so a start made
before either was built again, under the same version too, is not ready. On another machine,
`tools/repo/remote_tree.py HOST prep NAME esp8266` makes the starts in a
tree, and `--with` shares them out between machines and gathers them into
each ([spread](#running-it-espressif)). Results are in `captures/emulation/esp8266/suite/`
(`AUTOFLASH_ESP8266_EMU_SUITE_DIR`), laid out as the Beken suite's; a write
cut keeps the device's `flash.journal` beside its log.

#### What runs have shown (ESP8266)

The first scenarios of its new kinds, each once, on test machines (9
December 2026), before the whole list ran (11 December 2026).

- **`prep` side by side** (10 December 2026): the whole of it on one test
  machine of 8 cores, 8 chains at once, took 16 minutes (970 s), where one
  instance had taken 75-90; every one of its 17 journals held the table.
  Spread over three (8, 8 and 4 cores, `--with`), each making three starts
  at once, it took 12.6 minutes (755 s) with the gathering, the longest
  machine's making 12 minutes; each tree then had all nine starts and 17
  journals, and `starts --check` found them ready in each. On the 4-core
  one, `batch --no-prep` (which refuses a start not ready) then passed
  `tasmota>sonoff:L2:outage-15` and `stopped-high>sonoff:R1sonoff-backup@during:deviceoff-5`,
  from starts made on another machine, and `sonoff>tasmota:B4:outage-15`. The Beken
  suite's `prep`, its two chains at once, took 5.3 minutes.
- **`prep`**: every route run with no fault, each run's journal walked:
  the table held for all nine once it had what the first walks named - the
  installer's pins (the flag alone from user2, a parameter copy too from the
  high link, none once W1 had moved it into user2 itself), the parameter a
  move to user1 or user2 needs being Sonoff's own copy already (only the
  flag written), the run's record at W1 only where B4 kept none, the
  installer under eboot running from its e9 image's sectors alone, its
  Wi-Fi sector past them cleared as it restarts, and ESPHome taking the
  installer compressed (staged at 0xC6000-0xFB000, eboot copying it in from
  0x1000, where Tasmota's copy starts at 0x0).
- **Arming in time**: L1's probe flag cut erased and half written, each
  armed in the emulator at its own event, landed in it (`power cut at erase
  0x0ff000`, `program 0x0ff800`); the device started user1 again 5 s later
  by itself, and the same run converted it. The installer's pin at B2, the
  second change of the flag after the SDK's, landed at its first word.
- **Brick windows**: W1's sector 0 cut erased left a flash bekensim's loader
  refuses (`invalid ESP image magic`), its supervisor stopping with it;
  X3's eboot copy cut as it erased 0x1000 left eboot printing its error
  over and over. Both EXPECTED-BRICK.
- **Staged uploads**: L2's cut half way through Tasmota's staging of the
  installer passed, and so did the revive: kept off, the run asked for the
  switch, and converted in that run. W2's, lite's staging of the full
  build, passed on the second run (below).
- **Sonoff's firmware in user2**: B2's flag cut erased passed from
  `sonoff2`, and `prep` converted `sonoff2` to Tasmota and back.
- **A network seen as Tasmota starts**: on the via-lite route, W2 took the
  network an ESP8266's SDK puts out for a moment at every start (its
  default, ESP_E38E00) for the full build's own, in every run that day,
  `prep`'s and an attended run's alike, though the full build had joined
  the Wi-Fi within 5 s (its serial output: `WIF: Connected`): it set the
  device up through a network already gone, and `prep`, unattended, waited
  there until its run's time was out. W2 now gives the device a minute to
  answer before taking a network for its own
  (`routes/esp8266/tasmota.py`, `OWN_NETWORK_SETTLE`).
- **A spoilt installer at B2** (`sonoff>tasmota:B2:badimage-once`,
  `sonoff>esphome:B2:badimage-once`): Sonoff's 3.8.2 updater fetched both
  spoilt files whole, then dropped off its Wi-Fi and joined again on its own
  firmware, never switching slots; N1 found it back there about 90 s later
  and had B2 send the installer again, whole, which it took ("reboot to
  use2"), and both runs converted. Both PASS.

- **A run stopped and begun anew** (10 December 2026): all 23
  `cancel-new` and `cancel-switch` scenarios from `sonoff` and `unprobed`
  passed, on to Tasmota or ESPHome from the installer (L1 finding where it
  was) or from Tasmota without its template (W2, F4).
- **The way back from where a stopped run left the installer**: `prep`
  made the stopped starts and walked each way back's journal; what the
  first walks named went into the table (a move's body the same already,
  Sonoff's parameter copy written on one way back and not another, the
  restore cut where the stopped run wrote). Cuts at commits, bodies, pins
  and after commits on each layout passed; boot.bin's first bytes cut as
  they went back from W1 written and never restarted were EXPECTED-BRICK.

- **The first whole list** (11 December 2026, 773 scenarios over three test
  machines): 698 passed, 33 EXPECTED-BRICK, 3 NO-TRAFFIC, and 39 failed
  twice, whose causes were these.
  - **`readdress-new`, every one NOT-FIRED**: the router gives a device the
    address its MAC hashes to in its pool (dnsmasq), .57 for the emulated
    S20's; the readdress started the pool again from .50, which still held
    .57, so the device was given it back. Once moved out of the pool, every
    readdress passed but F4's: after F4, the last step, only the end-of-run
    check's commands come, and Tasmota asks its router nothing, so it is
    left out (`READDRESS_NOT_AT`). The pool now leaves the address
    out (`new_pool`, the router's FIRST and LAST); a Beken device, at .50,
    had always been moved to .55 up.
  - **Doubles at a step that moves no data, NOT-FIRED**: the second waited
    for the last transfer before the first to move again - B4's backup at
    L1, nothing at all at F4 and W2 - which never did. Now `AGAIN_AT`, or
    left out (`DOUBLE_NOT_AT`).
  - **Parameter copy cuts, NOT-FIRED**: Sonoff's SDK programs only its
    parameters' 1180 bytes, from the copy's first byte, so B2's cut half way
    into the sector never came; and on `stopped2-user1>sonoff` R1 writes no
    copy at all, the one there already right, only the flag. Now cut at the
    copy's first byte, and on `stopped2-high>sonoff`, whose run writes it.
  - **A bad image at W1, I1 and R1, FAIL though handled**: in each, the
    installer refused the spoilt block by its SHA-256 (`The bytes arrived
    as ..., not .... Nothing was written.`), the same address was written
    whole next, and the run converted the device in that run; the runner
    looked only for an "again" event, which a step sent back to tells, and
    a block sent again within the step does not. Judged now by the refusal
    (`sent_again`).
  - **The end-of-run check's outages** (`sonoff>tasmota:end:outage-30`,
    `-120`, and ESPHome's) **and `sonoff>tasmota:F4:outage-5`, FAIL**: a
    Tasmota or ESPHome joined and running never joined again once the
    emulated access point had been off, though a real one does: after 30 s
    or more its SDK joined again and the access point finished the
    handshake, yet Tasmota timed out ("Connect failed with AP timeout"), no
    DHCP request came, and from the next try on it answered no first
    message of the handshake; after 5 s it never noticed and never joined
    again. A device restarting through the outage joins as it starts. Other
    outages passed only because something else started the device again, so
    they do not show it riding them out, whichever firmware it was on:
    - switched off and on by the person, as the run asked while it waited or
      as it stopped (its result's `switched`, or `power_cycles`):
      - B2, to Tasmota and to ESPHome, on Sonoff's firmware: every length and
        `double-outage-30`, two or three switches each. (At B2 every fault
        that cuts the send off ends so, a power cut's too; after an outage
        the serial output shows Sonoff's firmware trying to join over and over,
        the access point back, until it was switched off.)
      - `tasmota>sonoff:L2`: `outage-15`, `-30` and the double
      - `esphome>sonoff:X3`: `outage-5`, `-180` and the double
      - `unprobed>tasmota:W2`: `outage-5`, `-15`, `-120` and the double
      - `sonoff>tasmota:W1:outage-120`, `unprobed>tasmota:W1:outage-180`,
        `tasmota>sonoff:R1:outage-30` and `-180`
    - restarted by Tasmota itself some 20 minutes on, in the tool's fourth
      run: `sonoff>tasmota:F4`, `outage-15` to `-180` and the double.

    The emulator's (its station's state across the access point's return), not
    the tool's: still open, below (fw-liberator-f41), the five left out of
    the list till then (`NOT_YET`).
  - **`tasmota>sonoff:L2:corrupt-once`, FAIL**: one packet of the
    installer's upload to Tasmota changed, its checksum made good, and
    Tasmota took it whole (`UPL: Successful`); eboot copied it over Tasmota
    and the installer it started restarted by its watchdog over and over,
    answering nothing - a device only a serial cable brings back. Tasmota's
    upload page on an ESP8266 checks no digest of what it takes (its
    `HandleUploadLoop` never calls `Update.setMD5`), and eboot copies
    without a check. Tasmota has fetched it as its own update since, held to
    its MD5 (below).
- **`unprobed>tasmota:W2:corrupt-once`** (24 December 2026) had passed with
  its packet changed at the step's start, before the upload: an answer of
  Tasmota's uptime. Changed in the upload (one packet of `tasmota.bin.gz`),
  lite took it whole (`UPL: Successful`), eboot inflated and copied it, and
  the full Tasmota it left had one byte of its app wrong, at 0xBB85, yet
  ran and passed every check a run makes: the scenario passed again. In
  another run the same fault left 35 bytes wrong, and a Tasmota that stopped
  as it started, every time, which only a serial cable brings back. A
  converted Tasmota is now held to the pinned one byte for byte
  (FAIL-SPOILT-FIRMWARE).
- **Tasmota's own update, held to its MD5** (24 December 2026):
  `corrupt-once` and `badimage-once` at `tasmota>sonoff:L2` and
  `unprobed>tasmota:W2` each had one send refused, the image served again and
  the device converted in that run. Given up (`ownupdate`), spoilt three times
  or never fetched, each run stopped with Tasmota's update address as it was
  and nothing asked for at it, and the next converted the device.
  Each check was broken to see them fail. With no MD5 sent, L2's spoilt
  installer started and converted the device, `badimage-once` FAIL,
  `corrupt-once` FAIL-SPOILT-FIRMWARE and `ownupdate-spoilt` FAIL-NOT-STOPPED;
  W2's left a device eboot could not start. With the address put back before
  Tasmota had restarted, `ownupdate-stopped` was FAIL-OTA-URL: Tasmota asked
  there four times, though the address read as it was.
- **A run stopped at L2 or W2 and begun anew at once** (24 December 2026):
  Tasmota, its transfer cut, answered nothing for several minutes more. At L2
  the second run said the device already runs Sonoff's own firmware, and the
  scenario ended on the wrong device name (BAD-NAME); at W2 four runs looked
  for it in eWeLink and failed. The second run now waits for it (about two and
  a half minutes more, after the first run's own wait) and converts it, and a
  run killed there and carried on converts in its second run, where it took
  four.
- **Cuts after W1's and I1's commits, MISTIMED most times** (11 to 29
  December 2026: `sonoff>tasmota:W1@tasmota-restart:deviceoff-5` and
  `sonoff>esphome:I1@esphome-restart:deviceoff-5`): the step ended 0.12 to
  0.14 s after its restart was asked for, before the power was off, yet in
  every such run kept, but two whose cut was delayed on purpose, the installer
  had said it was restarting and nothing had started: the cut had come where it
  was meant to. Judged by the device now (`after_commit_scenario`).

#### Still open (ESP8266)

- **A joined device never joins again after the access point was off, in the
  emulator**, whatever firmware it runs (above): the end-of-run check's
  outages and F4's 5 s one fail on it, and the outages named above that pass
  show only that the run ends well once the device is started again, so they
  are to be run again with the fix. The check's wait is tried meanwhile by the device
  itself off (`end:deviceoff-30`). Its fix is bekensim's, a new
  emulator image: fw-liberator-f41, the five left out of the list till then
  (`NOT_YET`).

- **The firewall prompt on the way back from Tasmota**, where L2 opens a port
  for Tasmota to fetch the installer from: the emulated S20's computer has no
  firewall, so no attended scenario meets it, though each would answer it
  (`SHARED_ANSWERS`).
- **The whole list** ran on 11 December 2026 (above), the gate's lists in
  it. What was put right after it was run again on its own, not the whole
  list again: every scenario has passed since, or ended as its list
  expects, but those now in `NOT_YET`, those dropped as they cannot apply,
  and flakes, which passed when run again.
- **The way back from a stopped conversion with no backup on the
  computer**: every scenario's first run takes a backup before L1, so B4's
  guard on a run begun on the installer, R1's way back with what it puts
  together in the backup's place from each layout, and F4's look in the
  last run for the identity are held by unit tests alone; their scenarios
  are fw-liberator-5aj's (starts with no backup on the computer).
- **W2's cut** (`unprobed>tasmota:W2stage@during`): after lite took the
  full build again, the full Tasmota did not join the Wi-Fi, and the run
  stopped as the emulator's computer did not join its own network
  (ESP_E38E00) in 15 minutes; the next run found it on the Wi-Fi and
  converted. Whether a person's computer would have joined, and why the
  full build did not join at first, is not known yet. The network it was
  set up through was ESP_E38E00, the SDK's default, which an ESP8266 puts
  out for a moment at every start: W2 took that for Tasmota's own on every
  via-lite run with no fault too, until it gave the device its start's
  time first (below). This cut has passed since (11 December 2026:
  `deviceoff-5` twice, `deviceoff-600` once).

### Attended runs

The fault suites run the tool unattended, never seeing its questions. The
attended runs answer each as a scenario says, often wrongly first where a
wrong answer can be given, and judge the screen at every answer and at the
end.

```sh
tools/repo/attended_suite.py list
tools/repo/attended_suite.py run [NAME ...] [--workers 3] [--first-instance 61] --device MAC
```

A batch is run, resumed and shared out as the fault suites' batches are
([above](#the-fault-suites)), through the same helpers
(`tools/repo/scenario_times.py`):

- Its results go to a folder of its own, `captures/emulation/attended/<time>/`,
  or the one `--results DIR` names. Run again with the same `--results`, it
  runs only what has not passed there, longest first by how long each took
  last (in any batch's folder here, and those kept from other machines in
  `captures/emulation/kept/NAME/attended/`).
- As it runs, it leaves out each scenario named in `skip.txt` in its folder.
- Unlike the fault suites' batches, a batch of the attended runs has no handler for
  TERM: killed with TERM or KILL, it ends at once and leaves its emulators running
  (a scenario running has no row then). Stop each by its exact
  name (`docker stop`), never by a pattern.
- Each scenario waits for room on the disk holding its folder, and the batch
  stops if there is none, as the fault suites' do (`tools/repo/disk_space.py`).
- `share` splits a list of scenarios between machines, so that they end
  together, by those times; `run --file` takes a machine's share:

  ```sh
  tools/repo/attended_suite.py list > attended.txt
  tools/repo/attended_suite.py share attended.txt 4 8 8 --times-from second/attended/
  tools/repo/attended_suite.py run --file attended.txt.1 --results captures/emulation/attended/full \
      --workers 4 --device MAC
  ```

A scenario is a file in `tools/espressif/emulator/attended/` (an S60's),
`tools/beken/emulator/attended/` (an S61's) or
`tools/espressif/emulator/esp8266/attended/` (an S20's), saying where the
device starts, what is done to it first (a Tasmota web password, an ESPHome with a web login
and encrypted updates, a Tasmota's table resized as Tasmota's Partition Wizard
does, its filesystem over the Sonoff identity's sector:
`tools/espressif/emulator/partition_wizard.py`; sudo remembering no
password), the run's options, the
answers, and how the run should end, with a second run after one stopped
part way (`again`), as you would start it again, in every chip family. The
eWeLink sign-in is typed at its questions, in each. An answer can say what
must be on the screen as it is typed (`"shows"`), and what must not
(`"never"`): why the answer before it was not taken, say, which is gone again
by the end, or a list a key was pressed to clear. The scenario's `expect`
can name lines that may show as the run goes but must be gone from the
screen it ends on (`"gone"`), such as a first Ctrl-C's notice. An answer
can also switch
the device off (`"power": "off"`), as if unplugged part way, switch the home
Wi-Fi's router (`"router": "off"`, or on an S61's `"on NEW-PASSWORD"`, its
password changed), take the computer onto the device's own network and back
as the run asks (`"wifi": "join"`, `"home"`; `"after": SECONDS` waits that
long once its text shows, as a person waits for a network to come up), or
signal the
run (`"signal": "TERM"`, or `"HUP"` for its window closed) as it waits at a
question. Before typing, an answer can fill in the helper's own page, the
computer on the helper's network, and send it as a browser does (`"page":
{"ssid": ..., "password": ...}`, `tools/repo/page_form.py`): the form read
from the page as served, its fields' defaults and hidden fields kept, sent
by its `method` to its `action` in the charset the page or form names - so
a page cut off before its form, or one that no longer says UTF-8, fails the
answer (FAIL-ANSWER) - once the page says each of `"page_shows"`. The
Wi-Fi is then typed on the page, not by the run, as a person does who
answers no to typing it there. An S61's scenario can name its home Wi-Fi
(`"home_wifi"`, a UTF-8 name too); the S60's is its emulator's own. A scenario can be a readout (`"command": "readout"`), and have the
API beside the emulator hold enough of the device's product already
(`"api_enough": true`), so its readout is not needed, or have nothing
answering where its readout goes (`"api_down": true`), so it cannot be sent
and is kept, or have that API take offers' links in place of their files
(`"api_links": true`), so the offer the run sends beside it goes ahead of
the person's own readout of the device (that API holds the readout's
`/v1/wanted` for it, up to `WANTED_AFTER_OFFER` in `attended_suite.py`: the
tool itself sends the two in either order), or hold the wait as its report
is put together, as it begins, until a Ctrl-C comes (`"hold_report": true`,
`report.HOLD_REPORT`, which the tool takes only in an emulator,
`hostsys.emulator_hook`), which is otherwise over before a key typed at it
lands: so a Ctrl-C typed there lands in it, and its notice is seen drawn
under the wait and gone from the screen the run ends on
(`ctrl-c-at-report`, in every cell); and a second Ctrl-C typed under that
notice cuts the wait short, the run still ending as it worked, its report
made and never said to be stopped (`ctrl-c-twice-at-report`, in every
cell). Or it can be a readout in a made-up
account the stub lists beside the device (`"account"`, one of
`tools/ewelink/stub_cloud/accounts.py`'s): of every device (`"args":
["--all"]`), or of the one chosen at the menu of the account's devices
(`attended_suite.reads_every_device` tells which). An S61's starts fresh from the dump
or from a device the Beken fault suite's `prep` saved (`"start"`). An S20's
starts from a test flash built afresh for its instance, its Sonoff release
offered at its stub (`"fresh"`, or `"unprobed"` under a boot.bin the probe
was not run on, which takes the via-lite route), or from a device the ESP8266
fault suite's `prep` saved, on its one chip (`"tasmota"`, `"esphome"`), or
the saved `"tasmota"` without the backup of its Sonoff firmware
(`"tasmota-nobackup"`, for the way back with none on the computer): so the
ESP8266 fault suite's `prep` is run on the machine first
([below](#the-esp8266-fault-suite)), as the Beken one's is for an S61's.

**Tried alike everywhere.** Each scenario names the situations it tries
(`"covers"`): a window too short, a question stopped at with Ctrl-C, the
device switched off part way, a readout not sent, and so on. Each one is
to be tried in every cell - a conversion and a readout, on an S60, an S61
and an S20 - and `tests/repo/test_suite_coverage.py` fails on a cell without it,
unless `NOT_EVERYWHERE` in `attended_suite.py` names the cells it is for and
says why (an update is a conversion's alone), or `NOT_IN` the one
cell it cannot be tried in (an S61's readout has no helper whose page could
be filled in; only the bekensim emulators' router can change the Wi-Fi's
password), or `NOT_YET` that it is still to come (an S20's update, which
the tool does not have yet). A situation added in
one cell so asks to be added in the others. Every scenario key is taken by
every family's engine, through one `run_environment`, but those some engines
name as their own, with why the others do not (`OWN_KEYS`: `home_wifi`, the
S61's); each `prep` action is the engines' that name it alone, with why the
others have none (`PREPS`: a Tasmota web password on an S60 or an S20, a
locked ESPHome on an S60, an OpenBeken web password on an S61); one every
family names is refused. A run's terminal and how long it may take are
`100x40` and 30 minutes (`SIZE` and `MINUTES` in
`tools/repo/attended_common.py`) for both, unless its scenario says
(`"size"`, `"minutes"`); an `"again"` says its own `"minutes"`.

**One harness, an engine a family.** `tools/repo/attended_suite.py` is the
harness: the scenarios' format, the shared answers, the judging, the batch
and its results, the same for every family. How a family's emulator starts
the device and runs the tool on it is that family's engine,
`attended_engine.py` beside the family's fault suite
(`tools/espressif/emulator/`, `tools/beken/emulator/`,
`tools/espressif/emulator/esp8266/`) and its scenarios: the few
things `attended_suite.Engine` asks of one (its device and product, where its
state is, a run and a run again, stopping it), and what only its emulator
does (its `prep` actions, an S61's device left running for `again`). A
device on bekensim runs through one engine for all of them,
`tools/repo/attended_bekensim.py`, made of the family's fault suite (its
`Instance`: the emulator's script, its containers and its state folder; its
device; its saved starts): the device started afresh or from a saved one,
waited for and made ready, the tool run on the computer on its Wi-Fi, the
`again` on the device as the first run left it, the emulator stopped after.
The S61's engine is that one with what is its own: its fresh start, its
wait and its `prep` actions. So is the S20's: its fresh start builds the
instance's test flash as the ESP8266 fault suite builds a fresh one and
offers its Sonoff release at its stub; it waits for the device every time,
on the firmware its start runs, as `esp8266-emu.sh device` returns as the
device starts; it starts every instance on the fault suite's one chip, so a
saved device's backup, sealed for its chip, starts anywhere; its
`tasmota-nobackup` is the saved `tasmota` copied without its backup; and its
`prep` sets Tasmota's web password, then sees Tasmota refuse a command
without it. What every engine
uses to run a scenario - its answers file, its time and terminal, its
`again`, its log, stopping a container - is `tools/repo/attended_common.py`,
which imports none of them. A family added is an `attended_engine.py`
beside its fault suite and its `attended/` folder,
registered under the family's name in `ENGINES` in `attended_suite.py`, in
`suite_coverage.FAMILIES` (its cells) and in `routes.FAMILIES` (its stages),
with the `NOT_EVERYWHERE` or `NOT_IN` reasons for what its emulator
cannot try. `tests/repo/test_attended_suite.py` fails on a family left out of
the first three, or a scenarios' folder no engine in `ENGINES` runs;
`tests/repo/test_suite_coverage.py` on a cell left untried with no reason.

**Answers every run gives.** The device chosen, the computer's password, the
go-ahead word, the eWeLink sign-in and the questions as a run ends are
answered in every scenario alike, by `SHARED_ANSWERS` in `attended_suite.py`,
so a scenario holds only the answers that make it what it is. A question
reworded is changed there once. A scenario that answers one of those
questions itself, by the same `"when"`, is answered its own way alone: the
shared answer is left out, so its own count or checks hold.

**Stages by their step.** An answer waiting for a conversion's stage names it
by its step, as `"Stage +{stage:H1} - .* +- Underway"`: the suite gives it the
number the tool's stage line shows for that step (`attended_suite.stage_of`),
the same on every route from the firmware the scenario starts on that takes
it, so an answer stays with its stage when a route gains or loses steps. One
that waited for stage 15 by its number went unused once the route to
Tasmota came down to 12 stages.

A run is made to fail
as a refused image fails it, for its failed ending to be seen, with the
run's option `--simulate-bad-image STEP[:N]`: the image step STEP sends,
spoilt the first N times - an S61's at B2, J2 or O1, refused by its
bootloader; an S60's at S1 or I1, each write of Safeboot, Tasmota's layout or
ESPHome refused by the installer, and at X3 or L2 the installer itself,
refused by ESPHome or Tasmota's safeboot, which the run sends again itself,
up to `resend.SENDS` times. The installer refuses a spoilt
write and it is sent again at once, up to three times, and the stage is tried
three times, so a run sent fewer than nine spoilt goes on and converts: to
fail, a scenario spoils more than a run sends (`S1:99`), and to fail then
convert when tried again, exactly as many (`I1:9`). Only where the installer
moves itself first (Sonoff's firmware in `ota_1`) is its copy of itself at S1
refused whole, failing the run at once, so no scenario counts on that move.
On an ESP8266 the option takes W1, I1 and R1, each write refused by the
installer as an S60's is, L2 and W2, where Tasmota is given the good image's
MD5 with the spoilt one and refuses it whole, and B2, whose two files are served spoilt while
the update names the good files' SHA-256: Sonoff's 3.8.2 updater, as read
from its binary, checks the slot it wrote against that digest and stays on
Sonoff's firmware on a mismatch - as seen in the ESP8266 emulator, where it
fetched them whole and stayed on Sonoff's firmware - and the run then sends
the installer again from N1, as it does when a device goes back to Sonoff's
firmware (`installer.resend_if_gone_back`).
And `--simulate-lost-restart STEP` sends the installer no restart at STEP
once it has written its last, the run going on as after an answer lost
(`helper_steps.restart_helper`): the installer runs on past a write no stop
from outside can time, as a run stopped between that write and its restart
leaves it. The ESP8266 fault suite makes its `written-` starts so.
Each runs on an emulator of its own, `--workers` at once, the longest first,
an S61's beside an S60's (no more than the computer has cores for, as for every suite,
`cpu_load.EMULATOR_CORES`).
Each family's instances are numbered from `--first-instance` (61), one per
worker, and reused, each scenario starting its device afresh: a
run keeps clear of the instances it was not given.

A run passes when it ends as the scenario says with every answer used;
otherwise it is:

| Verdict | Means |
|---|---|
| FAIL-RESULT | it ended with another exit code, or its report another Result (as the run's log has it: `result.txt`) |
| FAIL-UNANSWERED | it stopped, or its timeout stopped it, at a question no answer covers: new, or reworded |
| FAIL-UNUSED | an answer was never typed: its question is no longer asked |
| FAIL-ANSWER | an answer that switches the device or the router, moves the computer's Wi-Fi, or fills in the helper's page, failed to: the network not on the air to join, say, or a page with no form, not saying what `page_shows` wants, or its form refused |
| FAIL-QUESTION | something was wrong as a question was answered: no "(q to quit)" on it, a row the terminal wrapped itself, or a question shown twice (an earlier try left on the screen) |
| FAIL-SCREEN | the screen it ended on, as the fault suites' FAIL-SCREEN (`unattended_run.screen_problems`), and what the run put on the clipboard: the report ID and what was copied as a failed run says them and nowhere else, no question left unanswered above what came after it - a row the terminal wrapped itself, or a line the scenario's `expect.shows` wants not there, or one its `expect.never` wants nowhere (at any answer or at the end: a key pressed by accident, echoed); or, as an answer was typed, a line its `shows` wants not on the screen, or one its `never` does not want on it |
| FAIL-NOT-ASKED, FAIL-NOT-SENT, FAIL-SENT-UNWANTED, FAIL-NOT-STORED, FAIL-READOUT, FAIL-KEPT-UNSENT | a readout's other side: what the API beside the emulator was asked and kept, as the fault suites judge a readout sent to it (`fault_verdicts.readout_api_problems`), copied into the scenario's results (`api/`, `again-api/`); an `api_down` scenario's FAIL-READOUT: the readout kept for later is not whole, or none was kept |
| FAIL-OFFER, FAIL-NOT-WANTED | an `api_links` scenario's offer, as the API beside the emulator answered and kept it (`fault_verdicts.own_offer_problems`): never sent or taken, not in its store, or a file it or the readout names not fetched on first sight and held as the file its SHA-256 names; or the readout, after its sender's own offer, not wanted |
| NOT-FIRED | an `api_links` scenario's offer sent only after the readout asked `/v1/wanted` (the offer came later than the API holds `/v1/wanted` for it): the case not tried, so neither a pass nor a failure, as the fault suites' NOT-FIRED, whatever else the run shows |
| EMULATOR-STOPPED | its emulator stopped by itself on the way and was started again, as the fault suites' EMULATOR-STOPPED, whatever else was found; the device's serial output is kept (`serial.log`) |
| HARNESS | it could not be run - the device not prepared, say: its `harness.log` says why |

Results and recordings go to the batch's folder: a line in `results.jsonl`
as each scenario ends, and in `results.txt` each scenario's last result there
as the batch does, beside a folder for each scenario with its recordings and
`verdict.txt`.
`tests/repo/test_attended_suite.py` checks every answer still
matches a question the tool asks, so a reworded question fails in the unit
tests first.

### Home Assistant

What [home-assistant-adoption.md](home-assistant-adoption.md) and each
device's `esphome.md` say you find in Home Assistant, checked on the emulator
before a release, one family at a time:

```sh
.venv/bin/python -I tools/repo/home_assistant_check.py espressif --instance 57
.venv/bin/python -I tools/repo/home_assistant_check.py beken --instance 57
```

It starts the device on this project's ESPHome from the fault suite's saved
start, then a throwaway Home Assistant, onboarded with a made-up user, and an
ESPHome builder on the device's Wi-Fi. On an S60 they run on the emulator's
computer, whose Wi-Fi it is; on an S61 they join the device's network. Its
docstring lists the steps, each printed PASS or FAIL as it ends: Home
Assistant finds the device and adds it with no key, and the power reading
follows the relay switched from there; the builder offers to adopt an S60,
and not an S61 (`NOT_OFFERED` says why, and the step fails if one is ever
offered, so the page is corrected); adopting it writes the config
`devices/sonoff-s61/esphome.md` shows, at the release the device's config
names; the builder builds it and installs it
over the air; the tool then leaves the device alone, as a build of its own,
and `--replace-own-build` puts this project's back. Home Assistant has to
carry on with the device after each install. It stops at the first FAIL, and
keeps what it saw, the builder's job and both containers' logs, in
`captures/emulation/home-assistant/<family>-<N>/`.

Home Assistant's release is pinned in `HOME_ASSISTANT`; the builder is the
ESPHome image the device's published build came from (`firmware.json`). Its
first build fetches the toolchain, so allow half an hour; a few minutes after
that. It is not in CI: it pulls Home Assistant and builds firmware. The
logic it reads Home Assistant and the builder with is unit-tested in
`tests/repo/test_home_assistant_check.py`.

### Emulator stats

Every suite - fault, attended and the final-firmware check, of every chip
family - sends what each scenario's run came to to the admin view
(`website/admin/emulator.js`): the device, the scenario, its fault and the
fault's length or argument, its verdict, whether it is a first try or a
re-run, how many runs of the tool it took and how long, why each run that
stopped did, as the run itself classed it in its report (the
`outcomes.jsonl` each run adds a line to in its folder,
`tools/repo/fault_verdicts.py` `run_outcomes`), the
version of the tool, the commit it ran from and the emulator image's tag, the
firmware the checkout installs on the device, whether the computer was short
of memory, and, on a run the suite could not judge, its own error by
exception class alone. As a batch begins it sends how many
scenarios its suite has for the device and how many it runs. No log, report or
recording leaves the machine.

**Runs you start by hand** go there too, as the suite `manual`: a conversion
in `emu.sh`'s terminal, one `unattended-test.sh` runs on its own, and one on a
Beken `beken-emu.sh computer`. Every suite marks the tool's runs it starts
(`AUTOFLASH_EMU_SUITE`, `emulator_stats.py` `mark`), and the tool keeps the
mark in its outcome line (`report_upload.SUITE_MARK`); a line with none is a
run by hand. Each script sends those as it ends - `emu.sh` and `beken-emu.sh
computer` once their container stops - and as it starts, for a run whose
emulator was stopped part way (`emulator_stats.py manual STATE`, called by
`emulator-room.sh`'s `emulator_stats_manual`). Each is sent once, its verdict
the run's own result: converted, updated or put back a pass, failed a FAIL,
crashed a CRASH, and stopped by you CANCELLED, neither a pass nor a failure.
Its device is the run's own record of it, its scenario its route
(`manual:sonoff>esphome`), its cloud the emulator's. The runs and a record of
those taken are kept beside the emulators' state folders
(`captures/emulation/`, `captures/emulation/beken/`), so a device kept with
`--save` and started from in another instance is not sent again. An admin
view deployed before it took `manual` refuses them for their suite alone
(`NEWER_SUITE`): they are kept, and sent once it is deployed again. A readout
keeps no outcome line, nor does a run on Windows, a run of an earlier release
(`--code`), or of a checkout from before the mark: none of them is sent.

The view takes each verdict as an outcome: a pass, a failure, or
inconclusive - a run the suite could not judge, such as a fault that never
landed or a device that did not start (`INCONCLUSIVE` in
`website/api/emulator.js`). Pass rates are of first tries the suite could
judge, as a batch runs only what has not passed yet and its re-runs would
read as a worse rate; a run by hand is no suite's first try, so a rate across
suites leaves it out, and it has rates of its own by device. The view shows runs a day; pass rates and new failures
(a scenario that passed on the commit before) by commit; each device, version by
version of the tool, with the share of its suite's scenarios passed on that
version - each version on its own, as a change may break what passed on the
one before - and the firmware it ran; failures by step and fault; what each
fault found at each length (a failure, or a pass that needed a run again after
one stopped: what `fault_suite.py found` says of one machine's results, for
every machine's); why runs stopped, by step - a bug a pass hides shows there;
first tries by emulator image; how many tries a conversion took; the test
rig's own trouble (the inconclusive runs) apart from the
tool's; flaky scenarios; real-cloud failures by the hour into a batch; and the
latest runs that did not pass, each of which you mark with what it came from
and the commit or issue that fixed it or follows it - "tool" counts as a bug
found, once a commit or issue. Days before today are counted each night;
`?live=1` has the view load itself again every minute. The public
[figures](https://firmwareliberator.com/stats) show each device's share of
scenarios passed on the newest version and on each before it, from checkouts
with no changes alone: how far a device in testing has got.

`tools/repo/emulator_stats.py` keeps each run beside the suite's results and
sends it as soon as it finishes, beside the suite, so the view fills as runs
end and a machine thrown away part way through a batch has sent what it ran.
The batch sends whatever is left as it ends; a run that could not be sent
goes with the next, or with `emulator_stats.py send DIR`. Sending needs the
suites' service token, in `~/.config/firmware-liberator/emulator.env` - one
file a machine, which every checkout and worktree on it reads.
`tools/repo/cloudflare_settings.py apply` writes it, sets it as the
repository's secrets for the final-firmware check on `main` (a pull request's
check sends nothing), and copies it to each machine `EMULATOR_STATS_HOSTS` in
`tools/repo/.env.infra` names (`website/README.md`, The admin view);
`emulator_stats.py push HOST...` copies it to another, and
`emulator_stats.py check` says whether a machine's runs are taken. Without
it nothing is sent: the first batch says so as it begins, so that you copy it
there before the machine is thrown away, and each batch again as it ends. The view takes at most
`DAILY_RUNS` runs a day, so a token that leaked could add only so many.
`AUTOFLASH_EMU_NO_STATS=1` keeps and sends none, as every unit test has it.
A suite of a new chip family calls the same functions (`began`, `fault_run`,
`attended_run`, `check_run`, `send`); `tests/repo/test_emulator_stats.py`
checks that every `tools/*/emulator/fault_suite.py`, and each family's
final-firmware check, does, and that each suite marks its runs and each way
it starts the tool in an emulator passes the mark on.

## Real devices

The S60 is the only device tested for real here; the other
[Supported](../devices/README.md) devices are so from real ones their owners
converted and reported, and every other is tested in the emulator alone
([what is still open on Beken](#still-open-beken)). A real device under test is powered through a
second smart plug, so its power can be cut on purpose. Tasmota to ESPHome and
back has run on a real S60TPG: every write read back, the final check of the
device on Tasmota matching all four regions, and the relay and power meter
checked through each firmware.

A Dual R3 that drives a motor has a checklist for its owner, to run once it
is converted: [checking it on your motor](../devices/sonoff-dualr3/README.md#checking-it-on-your-motor).

## Related

[Fixes sent upstream](upstream-contributions.md): the bugs this testing found
in other projects (Tasmota, arduino-esp32, ESP-IDF and others), and the fixes
sent.

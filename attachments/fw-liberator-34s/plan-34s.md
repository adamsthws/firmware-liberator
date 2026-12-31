# Plan: fw-liberator-34s - the older emulator paths fail the way the fault suites do

Written against `main` f99a16349. The issue is of 2026-12-08; its line numbers
are stale, and part of it is done (section 1). Function names below are the
anchor; line numbers are "near".

Read first: `AGENTS.md`, `CONTRIBUTING.md`, `tools/repo/emulator_harness.py`
(whole, 600 lines), and in `docs/testing.md` the paragraphs from "A call to
Docker the suites make about an emulator's container" to "A Docker failure
ends a scenario in one of three ways" (near line 1963-2018), which this
change rewrites in part.

## 0. Limits

- Nothing hashed into an emulator image changes: nothing under
  `tools/espressif/emulator/container/`, `patches/`, `emu.Dockerfile`,
  `UPSTREAM`, nor `tools/bekensim/`'s `UPSTREAM`, `patches/`,
  `bekensim-emu.Dockerfile`. No shell script needs to change at all.
- Out, each another issue's: the attended runs' TERM handling (kgh); batch
  exit statuses and both suites' `main()`, `batch`/`work` functions and
  catch-alls (goj, being changed now: do not edit those functions); the
  corrupt fault's `tc` commands (f4m); the meter (qml).
- `tools/repo/fault_points.py` is read into the containers at run time, not
  built into the image, but nothing in this plan needs it changed.
- Work in a worktree of your own; commits signed; stage file by file; test
  each commit in a throwaway detached worktree (`python3 tests/run.py`,
  `python3 tools/repo/lint.py all`), reading the exit status on its own.

## 1. What the issue names, against the code now

| Issue's path | Now | Left to do |
|---|---|---|
| `attended_common` wraps Docker itself | Done before the issue (73a4c5675): `docker()` is `emulator_harness.answered()`, `stop()` is `stopped_if_it_can()` | Nothing; check its silent and missing tests exist |
| `prune_captures` wraps Docker itself | Done (same commit): `docker()` is `emulator_harness.docker()`, None where silent or missing | Nothing; check its tests |
| `home_assistant_check` | Takes `INSPECT_CONTAINER`, `cleaned_up`, `docker` for two reads; its own `docker()` (near 415) still calls `subprocess.run` | Commit 5 |
| `folders` "takes `not_there`" | Not so: `mounted()` (near 83) calls `docker ps`/`inspect` itself, bounded (60 s), None where silent or failing, `[]` where Docker is not installed, no text matched. It is standalone by design (`python3 -I folders.py migrate`, run by `beken-emu.sh` with no repository on its path), and says so | Stays; tests for `mounted()` itself (commit 5) |
| Beken `Instance.start()` | Done (db2a0b9e1): a failing or slow `beken-emu.sh device` is kept as `start_failed` and raised as `DockerSilent` by `run_scenario` | Shares its wording helper (commit 3) |
| Beken `inject()` | `router` failures are `not_applied`; `power` failures (`cut_power`) raise `CalledProcessError`, the suite's ERROR; a `TimeoutExpired` of the script is ERROR too (its command is not `docker`) | Commit 3 |
| Beken `ApplyCut` | Its thread dies unseen on any error; `fired` stays None, so NOT-FIRED, or FAIL where the run did not convert: a verdict on the device from a harness failure | Commit 3 |
| Espressif injector and `when_marked` threads | `ex()` is bounded already (60 s default), `sh()` only where a timeout is passed. Not noted: an error in `fault()` is `not_applied` only; one outside it (in `watch()`, `second_cut()`, `when_marked`'s `act`) ends the thread unseen | Commit 2 |
| The DeviceMonitor | `watch()` (near 2083) retries for ever | Commit 4 |
| Text matches | `NOT_THERE`/`not_there()` (harness, 91-104), used in `remove()`, `container_file()`, `container_identity()`; "already in progress" in `remove()`; **also** cat's "No such file or directory" in `container_file()` (not in the issue's list); Espressif `not_up()` (near 1610: `not_there` or "is not running"), used by `conntrack()` and `Scenario.watch()` | Commit 1 |

No other text match on Docker's words is in `tools/` (Python or shell); the
Beken and ESP8266 suites have none of their own.

Note for the tests' wording: Beken's `power` and `router` call no Docker.
`beken-emu.sh power|router` writes a file in the state folder
(`emulator-room.sh` `device_switch`), after `folders.py migrate`, which asks
Docker only where old folders are left. "Docker missing" does not apply to
them: their cases are the script failing, running out of time, and not being
runnable (OSError).

## 2. Docker's answers, as checked (Docker 29.10.2, read-only, nothing started)

| Question | Answer | Status |
|---|---|---|
| `ps -a --filter name=^N$ --format '{{.State}}'`, no container N (a network N exists) | empty | 0 |
| same, N exited | `exited` | 0 |
| same, a name that is a prefix of a container's | empty (anchors hold) | 0 |
| `inspect -f '{{.Id}} {{.State.StartedAt}}' N`, only a network N | "template parsing error ... map has no entry for key State" | 1 |
| `inspect --type container ...` / `container inspect ...`, no container N | "Error response from daemon: No such container: N" | 1 |
| `container inspect -f '{{json .State}}'`, exited | JSON, `"Status":"exited"` | 0 |
| `exec N true`, no container | "No such container" | 1 |
| `exec N true`, N exited | "container <id> is not running" | 1 |

So the exit status alone never tells "not there" from "not running" from "the
daemon failed": all are 1. The second, structured question is a listing:
status 0 with empty output is the only "not there". Not checked live (it
needs a container started): the `removing` state while a removal is in
progress; the unit test feeds it, and the proof may confirm it on a throwaway
container of its own.

`{{.State}}` in `docker ps --format` needs Docker 20.10 or later. An older
one fails the template (status not 0): the answer is then "not known", a
HARNESS-ERROR, never a wrong "gone".

## 3. The structured questions (all in `tools/repo/emulator_harness.py`)

Add (names are a proposal; keep them if nothing better fits):

```python
def container_state(name, timeout=DOCKER_TIMEOUT, until=None) -> str | None:
    """How Docker lists the container `name`: the state its API names
    (running, exited, created, paused, restarting, removing, dead); GONE
    where it lists none; None where it did not say (no answer, or the
    listing failed)."""
    # docker ps -a --filter name=^NAME$ --format {{.State}}
    # one docker() call; with `until`, docker_tried(..., until=until)
    # None if no answer or returncode != 0; else stdout.strip() or GONE

NO_FILE = 44   # not a status Docker gives itself (1; 125 to 127) nor cat's (1)
CAT_IF_THERE = '[ -e "$1" ] || exit 44; exec cat -- "$1"'   # built from NO_FILE

def file_read(container, path, timeout) -> subprocess.CompletedProcess | None:
    # docker("exec", container, "sh", "-c", CAT_IF_THERE, "sh", path, timeout=timeout)

def fed(container, source, *command) -> subprocess.Popen:
    """`docker exec -i CONTAINER COMMAND` started, the file `source` its
    input, its output piped as text: a watch that lasts as long as a run,
    which its caller bounds. Docker not installed is raised as it is."""
```

`docker()` (and `_run`) gain `input: str | None = None`, for the conntrack
netlink read (commit 1). `GONE` moves above its first use. `NOT_THERE` and
`not_there()` are deleted; `INSPECT_CONTAINER` stays.

Each text match, and what replaces it:

1. **`container_identity(name)`**: inspect as now (one call in the usual
   case). Status 0: the identity. Else `container_state(name)`: GONE where it
   lists none; None otherwise.
   - Race, a container started between the two calls: the listing says
     `running`, the answer is None ("not known"): a poll leaves the last seen
     standing and the next poll sees it; the look at a scenario's end is tried
     TRIES times already (`EmulatorStarts.seen`).
   - A network of the same name: neither call can see it (`--type container`,
     and `ps` lists containers only).
   - The daemon failing: the listing fails too, None.
2. **`container_file(container, path, quick)`**: `file_read`; 0: the text;
   NO_FILE: "" (the file is not there, in a running container); any other
   status: `container_state`: GONE gives ""; `running` or None: tried again
   (the container came up between the two calls, or Docker did not say);
   any other state (exited, created, paused, removing, dead): None, as a
   stopped container's file is unknown, not empty. Not quick: up to TRIES
   passes, PAUSE apart (write the loop here; `docker_tried` no longer fits).
   Quick: one pass, each call QUICK seconds, so up to 2 x QUICK where the read
   failed.
   - Race, the container gone between the two calls: listed as none, "": it
     is gone, and `container_identity` says so to the judge.
   - A file absent in a running container: NO_FILE, no words read. A `cat`
     that fails otherwise (status 1) in a running container: tried again,
     then None.
3. **`remove(name)`**: `rm -f` as now. Status not 0:
   `container_state(name, until=until)`: None raises DockerSilent ("did not
   say whether NAME is gone"); GONE or `removing` returns (a removal in
   progress counts as removed, as now); any other raises DockerSilent with
   Docker's words in the message, which are reported, never decided on.
   - Changed: a failing `rm -f` of a container not there now costs the
     listing too (two calls, where the old text match made one).
4. **Espressif `conntrack(container, timeout)`** (`not_up` deleted):
   `file_read(container, "/proc/net/nf_conntrack", timeout)`; None: None;
   0: the text; NO_FILE: the netlink read, as now, through
   `emulator_harness.docker("exec", "-i", container, "python3", "-",
   input=..., timeout=timeout)` (keep `except OSError: return None`); any
   other status: `container_state(container, timeout)`: None gives None; not
   `running` gives "" (an emulator still starting, or gone, has no
   connections); `running` goes to the netlink read (as a failed `cat` did).
5. **Espressif `Scenario.watch()`** (near 2586), the loop that waits for the
   run's emulator. Before each exec, `container_state(name(self.n))`:
   - `running`: start the watch (`emulator_harness.fed`), follow it as now.
     If its last output line parses as JSON, it answered: leave the loop.
     Else ask the state once more: still `running`, or None: leave the loop
     (the answer is lost in a running emulator, handled as now: "its answer
     was lost", `end_watch`, undo, `not_applied`); not running: go on waiting.
   - not running (GONE or another state), or None: wait, as now
     (`stop.wait(2)`, at most EMULATOR_UP_WITHIN in all), then ask again.
   Why both looks: a watch that failed in a running emulator must never be
   run twice (it may have brought its fault's first moment before it died);
   the look before is what lets the look after mean "it went down under the
   watch". Cost: one `docker ps` before each watch (tens of ms).

`stop()` already decides by exit status and a listing; it does not change.

After this commit a test (section 8) holds that the harness, the three
suites and the four wrappers hold none of Docker's phrases.

## 4. The commits, in order

Each leaves `tests/run.py` and `lint.py all` passing, with its tests and its
part of `docs/testing.md`. None touches `tools/autoflash/`.

### Commit 1 - No Docker answer is judged by its words

Files: `tools/repo/emulator_harness.py`,
`tools/espressif/emulator/fault_suite.py` (`not_up`, `conntrack`,
`Scenario.watch`), `tools/beken/emulator/fault_suite.py`
(`Instance.in_emulator` starts its watch with `emulator_harness.fed`; its
`except OSError` to DockerSilent stays around it), their tests, and
`docs/testing.md`.

Section 3 in full. One commit, as `not_up` uses `not_there`.

Docs: the turn's quick look is no longer "40 seconds at most": the worst
case where Docker answers each call slowly is the connections' three (the
file, the listing, the netlink read) and the addresses' two files of two
calls each, 7 x QUICK; a Docker that gives no answer still ends the look at
the first call. Fix `device_fetching`'s and `cloud_connections`' docstrings
and the docs sentence alike. Add one sentence: no call is judged by Docker's
words, only by exit statuses, a status of the harness's own (NO_FILE) and
listings.

| Path | Docker silent | Docker missing | Docker slow |
|---|---|---|---|
| `container_identity` | None (unchanged) | FileNotFoundError (unchanged) | one or two calls of 60 s |
| `container_file` | None after TRIES; quick: after one | FileNotFoundError | as above per pass |
| `remove` | DockerSilent within STOP_EXTRA (unchanged) | FileNotFoundError | within STOP_EXTRA |
| `conntrack` | None | None for the netlink read (unchanged); FileNotFoundError from the first read (unchanged) | up to 3 calls |
| `watch` | waits to EMULATOR_UP_WITHIN or the run's end, then "answer lost" (today: the same, by the exec hanging) | FileNotFoundError in the injector's thread (kept from commit 2 on) | one more `ps` |

### Commit 2 - The Espressif suite's helper threads keep what they meet

File: `tools/espressif/emulator/fault_suite.py`, its tests, docs.

1. `Scenario.ex()` (near 2471) becomes
   `emulator_harness.answered("exec", *user, name(self.n), *args,
   timeout=timeout)`: DockerSilent where it had `TimeoutExpired`. The two
   handlers that catch the old kinds take DockerSilent too: in `watch()`
   (`except (OSError, subprocess.SubprocessError)`, near 2618) and
   `end_watch()` (near 2655). Grep every `except` around `ex`, `must`,
   `signal` for others.
2. The second run (near 3003, `sh("docker", "exec", ...)`) becomes
   `emulator_harness.answered(..., timeout=200)`. `sh()` stays for `emu.sh`
   (near 3638), which is not Docker.
3. One starter for every helper thread of a scenario:
   ```python
   def helper(self, work, *args) -> threading.Thread:
       """A thread of the scenario's own (an injector, a when_marked): any
       error it meets is kept (Silence.watching) and raised at the
       scenario's end, as the person's is."""
       return threading.Thread(target=lambda: self.silence.watching(lambda: work(*args)), daemon=True)
   ```
   Used for each `threading.Thread(target=self.inject ...)`, `first_cut` and
   `self.when_marked` (near 3043, 3061, 3316, 3368, 3419, 3432, 3460, 3473,
   3899, 3931, 3971, 4277). Not the person (already under `Silence`), not
   prep's `stopped_after` (near 5202: prep judges its own run, and says NOT
   MADE).
4. `bring()` (near 2736): its catch-all keeps `not_applied` and `undo` as
   now, and adds `if emulator_harness.docker_failure(exc):
   self.silence.note(exc)`. Any other error in `fault()` stays `not_applied`
   only, as now.

What then happens: `end_person()` (before `keep()` writes a row) and
`helping()` (at `go()`'s end) raise the first error kept, so the worker's
catch-all writes one HARNESS-ERROR row, `docker_failure` in its notes where
it was Docker's. The fault is still said as not applied and undone first.

Not changed, and said in the docs: a helper still at a call when the
scenario's row is written cannot change that row; every call it makes is
bounded (60 s unless it says more), so it ends.

| Path | Silent | Missing | Now -> then |
|---|---|---|---|
| `ex()` on the scenario's thread | DockerSilent at 60 s | FileNotFoundError | HARNESS-ERROR both ways -> the same |
| `fault()` in an injector | DockerSilent | FileNotFoundError | `not_applied` and a device verdict or NOT-FIRED -> `not_applied`, undone, HARNESS-ERROR |
| `watch()`, `second_cut()`, `when_marked`'s `act` | as above | as above | the thread dies unseen -> kept, HARNESS-ERROR |
| the second run | DockerSilent at 200 s | FileNotFoundError | `not_applied` -> HARNESS-ERROR |

### Commit 3 - A Beken script step that fails is the harness's, wherever it is made

Files: `tools/beken/emulator/fault_suite.py`, `tools/repo/emulator_harness.py`
(one word), tests, docs. The ESP8266 suite gets all of it unchanged: its
`Instance` (in `esp8266/check.py`) overrides only `command()`, and its suite
runs on this runner.

1. In `Instance`:
   ```python
   def step(self, *args, timeout=60) -> subprocess.CompletedProcess:
       """`beken-emu.sh ARGS` as a scenario's own step. Raises DockerSilent
       (a HARNESS-ERROR) where it fails, runs out of time or cannot be run:
       a switch the harness's script did not make is no verdict on a device."""
   ```
   catching `CalledProcessError`, `TimeoutExpired`, `OSError`, the message
   made by one small function that `start()` uses for `start_failed` too
   ("beken-emu.sh ARGS failed: ERROR, its last 300 characters"). `power()`
   and `router()` call `step()`.
2. `inject()` (near 1461): the four `except subprocess.CalledProcessError:
   not_applied(...)` around `router` go; the error propagates. `cut_power()`
   needs no change.
3. `ApplyCut` (near 1620): a `self.silence = emulator_harness.Silence()`;
   `run()` is `self.silence.watching(self.follow)` with today's body as
   `follow()`. `apply_scenario()` (near 2205) replaces `cut.start()` and its
   `try/finally` with
   `with cut.silence.helping(cut, cut.done, notes, lambda text: say_in(log, text)):`
   around the runs: the work's error stands and the cut's goes to the notes;
   else the cut's first error is raised after it is joined, before any
   verdict is returned.
4. `Silence._waited_for`'s message says "a helper", not "the person" (it now
   speaks for the cut too); fix the docstrings and the tests that match it.
5. `Person.run()` drops `also=(TimeoutExpired, CalledProcessError)`: `power`
   raises DockerSilent itself now. `Silence`'s `also` parameter stays (it is
   general, and tested).
6. `CutWatch` needs no change: it keeps its error for the scenario, which is
   now a DockerSilent where it was a `CalledProcessError`.

| Path | Script fails | Out of time | Cannot run | Now -> then |
|---|---|---|---|---|
| `inject()` router (outage, fallback, ownnet) | `not_applied` -> HARNESS-ERROR | ERROR -> HARNESS-ERROR | ERROR -> HARNESS-ERROR | |
| `cut_power()` (deviceoff, `recover`, checks) | ERROR -> HARNESS-ERROR | ERROR -> HARNESS-ERROR | the same | |
| `ApplyCut` | NOT-FIRED or FAIL -> HARNESS-ERROR | the same | the same | |
| `CutWatch` (revive) | ERROR -> HARNESS-ERROR | the same | the same | |
| `Person` | HARNESS-ERROR (unchanged) | | | |
| `start()` | HARNESS-ERROR (unchanged) | | | |

Docs: the "One exception, in the Beken suite: the person's own
`beken-emu.sh` calls" sentence becomes the rule for every `beken-emu.sh`
step of a scenario (the ESP8266 suite's too), and names `ApplyCut`.

A difference that stays, said beside `step()` and `Scenario.ex()`: the
Espressif device is switched by a command in its container (a Docker call,
`ex`), the bekensim one by a file its script writes (no Docker call); both
end as DockerSilent.

### Commit 4 - The cloud's watcher gives up, and says so

File: `tools/espressif/emulator/fault_suite.py` (`DeviceMonitor`), tests,
docs. (The Beken and ESP8266 suites have no such watcher: their cloud is
always the stub. Say so beside the constant.)

- `MONITOR_GIVES_UP = 300.0`, beside `COMMAND_TURN_AT_MOST`: how long the
  watcher may do nothing but fail.
- `watching()` stamps `self.alive_at = time.time()` at each pass of its loop
  (after `device_internet(self.n, False)`), and `hold()` at each pass of its
  own (a turn lasts up to 15 minutes inside one pass of `watching`).
- `watch()`: on an error, a streak begins unless one is going (`failing`,
  cleared where `alive_at` is later than its start). `self.shut()` as now.
  Where `now - failing >= MONITOR_GIVES_UP`: give up, else as now (said
  once while the error is the same, wait 1 s, again).
- Giving up: say `CLOUD: watcher gave up after N s of errors, the last
  ERROR: no turn is given from here on, the device's way out stays shut`;
  keep it for the scenario with `self.sc.silence.note(...)`: a DockerSilent
  with that message where `docker_failure(exc)`, else a RuntimeError, `exc`
  its cause; return.
- How long: 300 s of failures and no pass between, plus the try in hand. A
  bug that raises at once: about 300 s. Docker silent: a try is two reads
  of three 60 s tries each (about 6 minutes), so about 12 minutes.
- The verdict: the scenario's end raises it (`end_person`, before any row):
  HARNESS-ERROR, with `docker_failure` where it was Docker's, so the cloud
  tuner takes it for no information. The runs under way are not ended early:
  each ends by itself, within RUN_LIMIT.
- prep's own monitor (near 5196) says the line in prep's log; prep is judged
  as now, by whether its start was made (NOT MADE names the log).

### Commit 5 - home_assistant_check asks Docker through the harness

File: `tools/repo/home_assistant_check.py`, tests; `tests/beken/emulator/`
for `folders.mounted()`.

- `docker()` (near 415) becomes `emulator_harness.answered(*args,
  timeout=timeout)`, then its `check` and `.stdout.strip()` as now. A call
  out of time is a DockerSilent (a RuntimeError, which `main` already
  reports as it does a failed Docker command) where it was an uncaught
  `TimeoutExpired`; Docker missing is the FileNotFoundError it was.
- `folders.py`: no code change (section 1). Its comment already says why it
  is standalone; add that this is why it does not use `emulator_harness`.

## 5. Left out, and why

None of these matches Docker's words; each calls `docker` itself, several
with no timeout (every `docker stop` in `emulator_check.py`, for one):

- The device checks: `tools/repo/emulator_check.py`, `helper_checks.py`,
  `tools/espressif/emulator/update_check.py`, `public_devices.py`,
  `helper_check.py`, `board.py`, `tools/beken/emulator/helper_check.py`,
  `pin_trace.py`, `esp8266/check.py` and `esp8266/update_check.py`'s
  `instance.sh(...)`. They are not fault suites and write no verdict rows:
  THE RULE's HARNESS-ERROR row has no meaning there, and the issue names
  none. They need a rule of their own (bounded, and "could not be checked"
  told from "failed"): a follow-up issue.
- `tools/repo/emulator_instances.py` (`docker ps`, bounded, tried, None where
  silent or missing): standalone like `folders.py`; right as it is.
- `emulator_cap.py`: only looks for the `docker` binary.
- Not harness: `lint.py`, `oldest_python.py`, `private_backup.py`,
  `publish_emulator_image.py`, `update_firmware.py` (image builds and
  registry work; confirmed by reading their calls' purpose only).
- `Scenario.watch()` and `Instance.in_emulator()` stay two loops over one
  starter (`fed`): they end their watch differently (a `docker exec touch`
  of a file the watch is also found by, against a file in the mounted state
  folder), and phase C of the epic puts both under one Engine. Say so
  beside each.
- Ending a scenario's runs early once a helper has failed (a look at
  `silence` before each run): worth having, not needed for the rule.

## 6. Unit tests

All with Docker faked (`mock.patch.object(emulator_harness.subprocess,
"run", ...)`, as now). For each, the change that must make it fail is named:
make that change, see the test fail, undo it, and list them in the hand-back.

`tests/repo/test_emulator_harness.py`:
- A fake Docker for the wording tests: it answers by arguments (a `ps`
  listing: its stdout; `container inspect`, `exec`, `rm`: status 1) and
  takes the stderr to give as a parameter. Wordings fed, each as a subTest:
  "Error: No such object: x", "error: no such object: x" (Docker 29),
  "Error response from daemon: No such container: x", the same-named
  network's "template parsing error ... map has no entry for key State",
  "container x is not running", "Container x is not running", and a
  wording Docker has never used ("x: not found"). Replaces `NotThereTests`.
- `container_identity`: listing empty gives GONE under every wording;
  listing `running` gives None; listing silent or failing gives None.
  Fails if: the answer is taken from stderr again; the listing is skipped
  (GONE returned on status 1 alone, which a daemon failure would also give).
- `container_file`: status NO_FILE gives "" with no second call; status 1
  and listing empty gives "" under every wording; status 1 and `exited`
  gives None; status 1 and `running` is tried again (TRIES passes) then
  None; quick is one pass at QUICK; silent every time gives None after
  TRIES. Fails if: cat's words are read; `exited` is taken for empty; the
  retry is dropped.
- `remove`: status 0, one call; status 1 with listing empty or `removing`
  returns, under every wording including "already in progress" and without
  it; `exited`/`dead` raises; listing silent raises; the time budget test
  stays. Fails if: "already in progress" is matched again; `removing` is
  taken for still there.
- `container_state`: its exact command; None on status not 0 (an old
  Docker's template error); GONE on empty.
- Docker missing: `container_state`, `file_read`, `fed` raise the
  FileNotFoundError (extend
  `test_docker_not_installed_is_raised_by_every_call...`).
- No phrase left: a test that parses (ast) `emulator_harness.py`, the three
  `fault_suite.py`, `attended_common.py`, `prune_captures.py`,
  `home_assistant_check.py`, `folders.py` and finds no string constant
  outside docstrings holding "no such", "is not running", "already in
  progress" (any case). Fails if: any match is put back.
- `Silence`: the reworded "a helper" message.

`tests/espressif/emulator/test_fault_suite.py`:
- `conntrack` (the test near 3745): NO_FILE goes to the netlink read; status
  1 with listing empty or `exited` gives "" under every wording, the netlink
  read not made; status 1 and `running` goes to the netlink read; silent
  gives None; listing silent gives None.
- `watch` (`test_a_watch_begun_with_the_run_waits_for_its_emulator`, near
  2267): listing empty, then `running`: one exec, "reached"; `running`,
  an exec with no answer, then listing empty, then `running`: a second
  exec; `running`, no answer, listing `running`: one exec only, "failed"
  (fails if a failed watch in a running emulator is run twice); same under
  each wording in the exec's stderr.
- `ex()`: silent raises DockerSilent at its timeout; missing raises
  FileNotFoundError; `end_watch` and `watch` still go on where a `touch`
  is not answered.
- `helper()`: a thread whose work raises a DockerSilent, a
  `TimeoutExpired("docker")`, a `FileNotFoundError("docker")` or a
  ValueError leaves it in `sc.silence`, and `end_person()` raises it (fails
  if the thread is a bare `Thread`).
- `bring()`: `fault()` raising DockerSilent notes `not_applied`, undoes, and
  `sc.silence.error` is a DockerSilent; raising ValueError notes
  `not_applied` and leaves `silence` empty.
- The second run silent: DockerSilent, `second_refused` not noted.
- DeviceMonitor (`CloudTurnTests`), time faked: `watching` raising for less
  than MONITOR_GIVES_UP goes on; for longer with no pass, gives up: `watch`
  returns, the line is said once, `sc.silence.note` got a DockerSilent for a
  Docker error and a RuntimeError for another; a pass between two streaks
  starts the count again (fails if the stamp is dropped); `hold()` stamps.

`tests/beken/emulator/test_fault_suite.py`:
- `Instance.step`: the script failing (status 1, its stderr in the
  message), out of time, and not runnable (OSError) each raise DockerSilent;
  `power` and `router` go through it. The same three through the ESP8266
  `Instance` (one parametrised test over both classes).
- `inject`: outage, fallback, ownnet with `router` raising: DockerSilent out,
  no `not_applied` (fails if an `except` is left); deviceoff with `power`
  raising: DockerSilent.
- `ApplyCut` and `apply_scenario`: `power` raising: `apply_scenario` raises
  DockerSilent, returns no verdict; the work raising first: its error
  stands and `notes["helper_error"]` holds the cut's.
- `in_emulator`: started through `emulator_harness.fed`; Docker missing is
  still a DockerSilent.
- `BoundedDockerTests` stay as they are.

`tests/repo/test_home_assistant_check.py`: `docker()` silent raises
DockerSilent at its timeout; missing raises FileNotFoundError; the timeouts
tests stay. `tests/beken/emulator/test_folders.py`: `mounted()` with `ps`
silent, `inspect` silent (None each), Docker not installed (`[]`), a
failing status (None).

`attended_common` and `prune_captures`: check a silent and a missing test
exist for each (`tests/repo/test_attended_common.py`,
`test_prune_captures.py`); add only what is missing.

## 7. The proof in the emulators

After review, on the test machines, as `docs/testing.md` and `AGENTS.md`
say (one emulator a core counting other sessions', each run's exit status
read on its own, `wait_until.py` to wait, each emulator stopped by exact
name when done).

1. **Nothing moved**: the parity gate (`docs/emulator.md`, "The parity
   gate"), small lists, before (f99a16349) and after, compared with
   `tools/repo/fault_compare.py`, each difference run twice more: the S60's
   (Espressif, 114 scenarios), the S61's (Beken, 62), the ESP8266 gate
   device's (101). Every Beken scenario removes a container beside a
   network of its name, so the same-named-network answers are proved there.
2. **A hung `docker exec`, without touching Docker or the image**: a
   `docker` shim first on the suite's PATH, kept outside the repository:
   ```sh
   #!/bin/sh
   # hangs the calls whose arguments match the patterns in $HANG, passes the rest on
   if [ -s "$HANG" ] && printf '%s\n' "$*" | grep -Eq -f "$HANG"; then exec sleep 100000; fi
   exec /usr/bin/docker "$@"
   ```
   The pattern names one instance's one command, so nothing else on the
   machine is touched. One scenario a run, on an instance of the prover's
   own:
   - Espressif `tasmota>esphome:L2:outage-5`, pattern
     `^exec autoflash-emu-N .*device router on` (the router goes off inside
     the emulator, by the watch; its coming back is the injector's own
     call): expect HARNESS-ERROR, one row, `docker_failure` and
     `not_applied` in its notes, the call given up 60 s after it was made
     (and the undo's own try 60 s after that, said as a clean-up).
   - Espressif `sonoff>tasmota:C3:ownnet-cut` (stub cloud), pattern
     `^exec autoflash-emu-N pkill -KILL`: the `when_marked` thread's call:
     HARNESS-ERROR.
   - Espressif `tasmota>esphome:L2:second-run`, pattern matching the second
     run's `timeout 150`: HARNESS-ERROR after 200 s.
   - Beken `sonoff>openbeken:B2:weak-60`, pattern
     one matching `^exec -u 0 autoflash-beken-emu-computer-N sh -c` and its `tc` commands: HARNESS-ERROR (an
     existing path, as the control).
3. **A script step that fails** (Beken and ESP8266 have no Docker call to
   hang there): make the switch's file unwritable in the instance's state
   folder as the step begins (`chmod a-w` on its `router` or `power` file):
   - Beken `openbeken>sonoff:O2:outage-5` (`router`): HARNESS-ERROR, where
     it was a `not_applied` row.
   - Beken `sonoff>openbeken:apply@50:deviceoff-1` (`power`, ApplyCut):
     HARNESS-ERROR, where it was NOT-FIRED or FAIL.
   - ESP8266 `sonoff>tasmota:B2:deviceoff-1` (`power`): HARNESS-ERROR.
4. **An emulator taken away under its scenario** (`docker stop` of the
   prover's own instance, by its exact name, mid-run), one on each engine:
   Espressif `tasmota>esphome:I1:deviceoff-30`, Beken
   `sonoff>openbeken:B2:deviceoff-1`: EMULATOR-RESTARTED as before, the end
   seen as gone, not `emulator_end_unseen`.
5. The DeviceMonitor runs only against the real cloud: section 9, question 3.

## 8. Risks

- **A status of 44 from something else.** A shell or `cat` in the container
  would have to exit 44 by itself; Docker's own statuses are 1 and 125-127.
  If the container has no `sh`, the status is 126 or 127: the listing is
  asked, and a running container gives None (not known), never "empty".
  Both images run `sh -c` from the suites already.
- **More Docker calls where a container is gone**: each look at a gone
  container is two calls (the poll during the suite's own restarts, every 2
  s). Small beside a restart.
- **The watch starts a `docker ps` later** (tens of ms): a fault's first
  moment is brought inside the emulator at its mark, so the delay is in
  starting to look, not in acting; the gate compares `fired` and the
  landings.
- **A healthy scenario that relied on a thread dying unseen** (commit 2)
  would turn into a HARNESS-ERROR. The gate shows it; each is a real bug to
  fix or to report, not to hide again.
- **goj edits the same two files** (`main`, the batch functions, the
  catch-alls). This plan edits none of those functions: rebase before
  landing and run the unit tests again.
- **`removing` not seen live**; a container being auto-removed may also be
  listed already gone. Both count as removed.
- **Docker before 20.10** has no `{{.State}}` in `ps`: every "is it gone"
  becomes "not known" (HARNESS-ERROR). The test machines' and CI's Docker
  are newer; say the floor in `docs/testing.md`.

## 9. Questions that are the maintainer's, with a recommendation

1. **A Beken script step that exits with an error: HARNESS-ERROR, or
   `not_applied` as a refused Docker command is?** Recommended:
   HARNESS-ERROR, in every place (commit 3). `start()` and the person
   already say so; `inject()`'s router then changes from `not_applied`.
   One answer where there were four.
2. **An Espressif helper thread's error that is not Docker's and escapes
   `inject()`** (today: the thread ends unseen, the scenario is judged
   without its fault): kept and raised, a HARNESS-ERROR (the Espressif suite
   has no ERROR)? Recommended: yes; inside `fault()` it stays `not_applied`
   as now, so only what was invisible changes.
3. **The watcher's bound, 300 s of nothing but failures**, runs not ended
   early, and proof by unit tests only unless a real-cloud run is wanted
   (one scenario, `sonoff>tasmota:C2:weak-60`, with the shim hanging
   `^exec autoflash-emu-N sh -c .*iptables`). Recommended: 300 s, unit
   tests, and the one real-cloud run only if the account is free.
4. **The device checks' Docker calls** (section 5): a follow-up issue of
   their own, P3, rather than part of this one. Recommended: yes.
5. **`watch()` and `in_emulator()` as two loops** until phase C.
   Recommended: yes; only the starter and the state question are shared now.

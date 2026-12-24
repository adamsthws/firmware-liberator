# Plan: the Espressif fault suite holds every fault to its step

Part of fw-liberator-grh, under the epic fw-liberator-n4q. It closes B1 of
review round 14, and takes round 15's two should-fix and six nits.

How this was made: by reading the code, the docs, both reviews and the epic,
and by reading the kept results with small read-only snippets (each
scenario's `FAULT` line against its run's events). No test, lint, suite or
emulator was run.

## 1. What the kept results say

4,802 kept Espressif runs have a point-format `FAULT` line and their events.
1,865 of them have a fault brought from outside the emulator.

**D5 is the whole of it, and it is worse than a third.**

| D5, fault from outside | runs | began after `done` D5 | within 1.5 s of it, not told apart | PASS |
|---|---|---|---|---|
| outage | 59 | 19 | 40 | 40 |
| cancel | 37 | 13 | 24 | 37 |
| pcoff | 28 | 6 | 22 | 28 |
| sleep | 16 | 4 | 12 | 15 |
| ctrlc | 14 | 6 | 8 | 14 |
| hangup | 14 | 4 | 10 | 14 |
| weak | 14 | 3 | 11 | 14 |
| **all** | **182** | **55** | **127** | **162** |

The 127 are not told apart only because the log line has whole seconds. They
were late too: in 2,904 traversals of D5 with no fault in it, D5 was done
0.05 s after its point, every time. D5's "40% of its data" is its one
`moved` event, at 100%, told as the bootloader's block is written. The step
begins 5.3 s before that (finding the helper, the device's record written,
the plan) and ends 0.05 s after. Nothing brought with a command lands in
0.05 s, from outside or inside. No run's D5 was made longer by its fault,
which says the same. **So no kept pass of these seven faults at D5 tried D5.
Each tried the first moment of the step after it (S1, I1 or R1).**

Round 14 also named D4: 32 runs, 4 late, 10 not told apart. D4 is a step of
an earlier route table, in no list now.

**The other faults at D5.**

- Power cut at D5@40 (61 runs, all PASS): every run told D5 `done` all the
  same. The cut came as the write ended or after. Nothing in the results says
  which. At best these are what `D5w@after:deviceoff-1` tries, which is
  judged by the flash.
- Kill at D5@40 (27 runs, and 65 carried on elsewhere): no run told D5
  `done`. All 92 landed in D5. A kill from inside the emulator is quick
  enough for 0.05 s. These passes stand.
- Changed packet: its point is D5's start already, and it is judged by the
  time of its own look. Sound.

**Every other step.** For outage, pcoff, sleep, weak, cancel, hangup and
Ctrl-C once or apart, the log bounds when the fault took hold: the `FAULT
done` line, less the fault's length, is all the fault's own commands took,
on and off. With that bound and a second for rounding, none of 1,225 runs
could have landed after its step. The nearest was 1.9 s inside (Ctrl-C at
U6), then 3.0 s (H1). For the faults the log cannot bound (second run, token,
diskfull, fallback, own network, blips, lossy, the countdown's Ctrl-C: 320
runs) the step ended at least 9.5 s after the `FAULT` line. A double's second
fault (275 runs) was at least 10.8 s inside. Nothing there is in doubt.

How long each point leaves, from traversals with no fault in the step:

| point | to the step's end, 1st percentile (least) |
|---|---|
| D5@40 | 0.05 s (0.05) |
| D5 from its start | 2.2 s (5.3 s typical) |
| U6 start | 2.2 s on a device with a calibrated meter |
| I2 start | 0.19 s (0.15); 6.4 s at the 5th percentile |
| R2 start | 0.54 s (0.40); 10.4 s at the 5th |
| H1 start | 3.2 s |
| S1@90 | 1.7 s (1.1) |
| U1@40 | 2.7 s |
| every other point | 5.6 s or more |

## 2. The shape

Four parts, in this order. Soundness comes with the second. The third only
lowers how often a scenario is run again.

1. **One shared judge of landing**, in `tools/repo/fault_points.py`, used by
   the Beken runner's `bring` and the Espressif suite alike.
2. **D5's faults come as D5 begins**, where its work is, under ids that say
   so. Then **every Espressif fault is held to its step** by that judge.
3. **Each fault's first moment comes inside the emulator**, by the watch that
   follows its point, which also says when it took hold.
4. Round 15's findings.

No emulator image changes.

### The simpler shape, and what it loses

Parts 1, 2 and 4 alone: D5's point moved, and every fault timed by the suite
from outside, as `bring` does. That ends every false pass. It is about 60% of
the code.

What it loses: a fault from outside takes hold 0.3 s (a router, a signal) to
about 1.5 s (the computer off or asleep: five firewall rules, each a Docker
call) after its point. At U6, D5 from its start where it writes nothing,
S1@90, U1@40, and the fast I2 and R2, that is some to most of what is left.
Those scenarios would be MISTIMED often on a loaded machine, and run again:
about 200 scenarios of an S60's list sit at such points.

Recommendation: all four. Part 3 is about 150 lines, needs no image, and
names its actions as phase B's Engine will. The commits are ordered so that
the simpler shape is whole on its own after commit 3.

## 3. Each fault: how it is brought, what shows it landed, what changes

"Inside" is the watch `fault_points.in_emulator`, run in the emulator's
container by its own Python, acting the moment the point comes. The Espressif
emulator holds the device, the router and the computer in one container, so
every first moment below can be reached from there.

| fault | brought today | shows it landed, today | change |
|---|---|---|---|
| deviceoff (every length, the revive's, `nohook-cut`, a double's first and second) | inside: `power-off` | at a helper's write, the serial output and the flash; elsewhere nothing | the watch says when (`acted_at`); held by it, but at a helper's write, which keeps its stricter proof |
| crash, legacy | inside: `kill` | nothing (in practice it lands) | held by `acted_at`. A legacy run writes no events: no end is told, so it counts as in its step, as now |
| outage in the end-of-run check | inside: `router-off` | the check waited for somebody | unchanged; `acted_at` noted |
| outage (every length, a double's) | outside: one Docker call | nothing | inside: `router-off`; the suite keeps it off for its length, then on |
| blips | outside, both | nothing | both inside, each held |
| fallback, ownnet (cut, dropupload, restart, given) | outside: router off | its fired note | first moment inside: `router-off`; the rest (the join, the cut of the run) as now |
| pcoff | outside: five firewall rules, a call each | nothing | inside: the rules as `commands` |
| sleep | outside: the rules, then STOP by four `pkill` calls | nothing | inside: the rules, then `signal` STOP; took hold once stopped |
| weak, lossy | outside: two `tc` calls | nothing | inside: `commands` |
| cancel, ctrlc once, apart, countdown | outside: `pkill -INT` | the run's log has the Ctrl-C | inside: `signal` INT for the first press. The second press is the suite's, 1 s or 11 s later, or at the countdown: it is after the point by design, and only the first is held |
| hangup | outside: `pkill -HUP` | nothing | inside: `signal` HUP |
| corrupt | outside: filters, from the step's start | the time of its own look | unchanged |
| readdress | outside, once the step is done | the address moved | unchanged: it is after its step by design |
| second | outside: a second run started | it was refused | stays outside (below); held by the time it came back refused |
| token | outside: a sign-in beside the run | its note | stays outside; held by the time the sign-in returned |
| diskfull | outside: the file limit set | the run said a file did not fit | stays outside; held by the time the limit was set |
| seven-times | outside: `device cycle 7` | its note | stays outside; held by the time it was started |
| badimage, recordfail, lostapp, notemplate, bootloop, safemode, ownbuild, nohook | the run's own option, or the start | each its own note | not point faults: unchanged |

**Cannot be brought from inside, and why.**

- *second*: a real second run of the tool. It is refused when it reaches the
  lock, seconds after it starts, wherever it is started from. It is tried
  only at C2 and the riskiest steps at 40%, where at least 5.6 s is left.
  The time taken is when it came back, so it can only be called late
  wrongly, never in time wrongly. This also answers round 14's N1 for this
  suite.
- *token*, *diskfull*: each needs something of the run first (the account;
  the tool's process id). They are at C2, C3 and a readout's read, with 11 s
  or more left.
- *corrupt*: its filters are chosen from the transfer under way. It has its
  own proof.
- A press or a join that waits for the run's words (the countdown's second
  Ctrl-C, the person's join): after the point by design.

## 4. Shared code, now

All in `tools/repo/fault_points.py`, flat, as the epic's decision M7 has it
so far. None of it is a third way: `bring` loses its own lines to it.

**`Landing`**: what `bring` does today, taken out of the Beken runner.

- It is the `held` callback the Beken `inject` already takes: called as a
  fault takes hold, it keeps the time.
- `took(epoch)`: a time taken inside the emulator (`acted_at`).
- `note(notes, events, end, fault)`: writes `took_hold` (the epoch, to the
  millisecond) and, where `over_by` says the step or the run had ended by
  then, `mistimed`, in the words `bring` uses now.
- `bring` becomes: make one, give it to `inject`, call `note`. Its tests pass
  unchanged. Rows of all three suites gain `took_hold`, so the next question
  of this kind is answered from `results.jsonl`.

**`in_emulator`**, for every caller:

- Its answer gains `acted_at`: the epoch once its action took hold, taken
  inside, on the clock the run's events are told by.
- `signal`: `kill` made general. A signal by name to every process the
  patterns match, sparing the watch. `kill` is `signal` KILL. It answers
  `error` where it reached none.
- `commands`: lists of arguments, run in order, stopped at the first that
  fails, the answer saying which. `{device}` in one is the device's address,
  read from the router's leases as the point comes, as `chosen_cut` fills
  `{at}`.
- `action` may be a list, done in order (sleep: `commands`, then `signal`).
- `router-off`, `power-off`, `switch-off` and `cut-at` are as they are.

**`FIRST_MOMENT`**: each fault's first moment by an engine-neutral name
(`router-off`, `power-off`, `signal`, `computer-off`, `weak`).
`END_CHECK_ACTIONS` becomes two entries of it. Each engine says how it does
each name, or that it cannot from where its watch runs. `router-off` and
`power-off` are the Engine protocol's `router` and `power`. The computer's
are not in the protocol: they belong to phase D's stand-ins, and the table
says so beside them.

**The weak network's `tc` commands** are built once (`fault_verdicts`, beside
`corrupt_filters`), given the interface, for both runners. They are written
twice today.

**Left for phase C**, said beside each: `inject` and `fault` stay two
functions. This piece makes their signatures alike (`held`, `end`, `ended`),
which is what `fault_core.inject` over an Engine needs.

**Left out, for an issue of its own**: the Beken and ESP8266 runner bringing
`deviceoff` by `switch-off` from inside. It would end the three MISTIMED in
ten at `E1@90` and `U1@90`. `FIRST_MOMENT` makes it a few lines, but it
changes that runner's timing, so it needs both its gates run again.

## 5. Scenarios that still cannot land

**D5.** Its one-moment faults (the 20 or 21 a route has) move from "40% of
its data" to "as it begins": `NAMED_POINTS[("D5", "start")] = []`, as F4 and
T2 name theirs. Ids become `route:D5@start:fault-arg`. There a fault meets
D5's real work: the helper found, the record written, the bootloader's plan.

- The crash carried on elsewhere stays at D5@40. It needs the record written
  first, a kill lands there (92 of 92), and the new check holds it.
- The bootloader's write keeps its own cuts (`D5w` before, inside, after).
- `D5@start:deviceoff-1` is the same cut as `D5w@before:deviceoff-1` on the
  two routes from Sonoff's firmware. The `D5w` one stays, judged by the
  flash, and the other is left out of those two routes.
- The old `D5:` ids leave the list. No row of theirs is read as a pass of
  the new scenario, so nothing has to mark or migrate old results.

**Steps that are sometimes over at once** (I2 in 0.15 s, R2 in 0.4 s, in
about one traversal in a hundred): from inside, a signal takes hold within
one look (20 ms), the router within a command, the rules within five. They
land. The rare one that does not is MISTIMED, and the batch runs it again.

**Faults that stay outside** are only at points with 5.6 s or more left.

**Kept from becoming a list of MISTIMED**: the proof (section 9) counts
MISTIMED by step and fault. The bar is under 2% of rows, and no scenario
twice running. One over the bar gets a point of its own, as D5 did, not a
retry.

## 6. The emulator image

Nothing here changes an image.

- `fault_points.py` is given to the container on standard input each time,
  and is not among the files an image's tag hashes.
- The signal is Python's own `os.kill`.
- The rules and `tc` are commands the image has, and the suite runs them
  there today.
- The router goes off by the `device router off` the end-of-run check's
  watch already runs.

If a change were ever wanted (a `device offline` command, say), it would
mean a new tag: the image built again on every machine and published, and
what `tests/repo/test_emulator_images.py` asks for. It is not needed.

## 7. Verdicts, as the other two suites have them

- **MISTIMED**: the fault took hold once its step's end was told, or its
  run's (but for a fault done to the run itself: `OF_THE_RUN`). Said last,
  through `fault_verdicts.untried`, of a converted device nothing else
  failed. A device not converted is FAIL or BRICK, as round 14 made it.
- **NOT-REACHED**: the point never came in its step.
- **NOT-FIRED**: the fault was not applied. The action answered an error
  (a signal that reached no process; a command that failed), or its answer
  was lost. Then whatever it may have left on is put off again: router on,
  rules removed, `tc` removed, CONT. Round 14's S4 did this for the router.
- A cut at a helper's write keeps its own MISTIMED, by where the flash and
  the serial output say it landed. The time is not asked there: "after" a
  write may be the step's end itself.
- A changed packet keeps its own (`note_corrupted`).
- The events asked are those of the run the fault came in, from its `since`
  on. Never the saved device's earlier runs: a device saved on Tasmota has a
  `done` D5 from the run that made it, which would make every move's D5
  fault MISTIMED.
- The `FAULT` line says when the fault took hold, to the millisecond.

## 8. Round 15's findings

- **S1**: a run that stopped before its fault's point, the device not
  converted, goes on to `again()` (a readout to its own loop), with no
  second fault brought. `finish` is given the untried verdict after those
  runs. So NOT-REACHED where a later run converts, and FAIL only after four,
  as the docs say and the Beken runner does. A readout's last look waits as
  `readout_done` does. A run in which the tool never started (the emulator
  not ready in its 120 s) is HARNESS-ERROR, known by the words
  `unattended-test.sh` says, held in one constant that a test reads from the
  script.
- **S2**: `finish_readout` asks `no_internet` before FAIL-READOUT, as
  `finish` does.
- **N1**: `note_ctrl_c_ignored` looks between the two presses for the
  heading written as the first is forgotten ("You pressed Ctrl-C"), not the
  later "not confirmed". "was not removed (Ctrl-C)" joins `CTRL_C_TAKEN`.
- **N2**: the presses are judged in the fault's own run, not the last one,
  and whatever the count of runs. Both suites.
- **N3**: "and was meant to" at the three places in `docs/testing.md`, the
  comment over the helper writes' faults, and `brick_verdict`'s docstring.
- **N4**: `finish` asks `bricked()` before NO-INTERNET and FAIL-UNEXPECTED.
- **N5**: the list of faults not held goes with the paragraph it is in
  (section 10). The paragraphs named are wrapped.
- **N6**: tests for `finish`'s own NO-INTERNET; a readout of every device
  whose fault was never brought, on both suites; `until_refused`'s limit in
  time; the Beken router on again where the computer has no address.

## 9. Past passes that cannot be trusted, and running them again

**Not to be trusted**: at D5, on every device and list, every pass of
outage (5, 15, 30, 120, 180), pcoff (30, 120), sleep-600, weak-60, cancel
(continue, new, switch), ctrlc-once and hangup-continue. That is 82
scenarios of an S60's full list (64 of its quick list), and D5's share of
each other device's list (24 ids across four other kinds in what is kept).
162 kept passes. What they did show is those faults at the first moment of
S1, I1 and R1.

**Unproven**: a power cut at D5@40, 24 scenarios (61 kept passes).

**Stand**: kills at D5; a changed packet at D5; every other step (section 1).

**What to run**: the new `D5@start` ids, which no machine has passed:

- An S60's full list: about 122 scenarios. By the kept medians, 8.8
  emulator-hours; about 12 with what passes between scenarios on a loaded
  machine.
- The other kinds' shares: about 2.5 emulator-hours more.
- The three machines hold about 18 emulators of an ESP32-C3 at one a core
  (4, 8, and about 6 on the one with 4 GB, by memory), and 9 of a classic
  ESP32 at two cores each. So about **45 minutes to an hour**. The longest
  single scenario, sleep-600, is 13 minutes.
- Their saved starts made first where not ready.

Not asked for: every list again. An S60's full list is about 94
emulator-hours by the kept medians, 7 to 8 hours on these machines. The
evidence does not call for it (question 2).

## 10. Tests

### Unit tests, and how each is shown to fail

`tests/repo/test_fault_points.py`:

- `acted_at` is taken after the action. The action writes its own time to a
  file, and the test compares. *Broken by*: taking the time before acting.
- `signal` reaches a child process started by the test, and not the watch.
  It answers an error where nothing matched. *Broken by*: leaving the call
  out; sparing nothing.
- `commands` run in order and stop at the first failure, naming it.
  `{device}` is filled from a leases file. A list of actions is done in
  order.
- `Landing.note`, by a table as `over_by`'s test has: before the end, at it,
  after it; the run's end; a fault of the run itself; no time taken.
  *Broken by*: turning the comparison round.

`tests/espressif/emulator/test_fault_suite.py`:

- **Every fault the lists yield has a landing rule.** One test walks every
  list's fault kinds. Each must be in `FIRST_MOMENT`, among those timed from
  outside, or among those not held, with its reason. *Broken by*: taking any
  fault out of its table, or adding a fault with none. The test names it.
- For each fault with a first moment: the watch is given its action, and the
  suite sends no first command of its own.
- For each fault, inside or outside: a step done before it took hold is
  MISTIMED for a converted device, and FAIL for one not converted. Done
  after, PASS. *Broken by*: removing the `note` call from `inject`.
- A `done` of the same step in the saved device's earlier run is not taken
  for this run's.
- A lost answer undoes each action: router on, rules gone, `tc` gone, CONT.
  Each is noted as not applied.
- A Ctrl-C logged before the watch's answer comes back still counts: the
  count before is taken from the saved device's logs, not at the answer.
  *Broken by*: taking it at the answer, as now.
- D5: no one-moment fault at 40 but the crash carried on elsewhere;
  `point("D5", "start")` is its `began` and its `done`.
- Round 15: S1's three cases, S2, N4's order, N6's four.

`tests/beken/emulator/test_fault_suite.py`: `bring`'s three MISTIMED tests
pass unchanged; a row has `took_hold`.

`tests/repo/test_fault_verdicts.py`: N1 (a second press after the heading is
a first again; one before it is not obeyed) and N2 (not obeyed in the fault's
run, converted by a later one, is FAIL-NOT-STOPPED).

The list, gate and coverage tests that name D5 ids are changed with the
list. Deterministic lists under two hash seeds stay as they are.

### Emulator runs, on the stand-in cloud only

On the test machines, one emulator a core, each run's exit status read on
its own.

1. **The gate, before and after.** `list gate small` of the Espressif
   family, at `main` and at the branch, compared by `fault_compare.py`. Bar:
   the same verdicts, but for D5's ids gone and come. The Beken and
   ESP8266 `list gate small` once at the branch, against what was kept at
   their landing: commit 1 touches their `bring`.
2. **D5 from its start**: all of them on an S60, and a classic ESP32's
   share. Each row has `took_hold` before D5's `done`.
3. **The short points**: every scenario at U6, I2, R2, H1, U1, and S1@90.
   About 196 on an S60, 12 emulator-hours. Counted: MISTIMED by step and
   fault, against section 5's bar.
4. **Each check shown to fail**, in a throwaway worktree, never committed,
   about ten scenarios each:
   - the watch made to wait 8 s before it acts: one scenario of each first
     moment at `D5@start` and U6 (outage-5, pcoff-30, sleep, weak-60,
     cancel-continue, ctrlc-once, hangup, deviceoff-1, crash-1) must be
     MISTIMED, none PASS;
   - the action left out: each must be NOT-FIRED;
   - D5's point put back to 40% with its faults from outside: MISTIMED, as
     B1 says it should have been.
5. Round 15's S1, where the stand-in cloud can show it: the
   `nobackup>sonoff` scenarios whose device the tool refuses. FAIL after four
   runs, not after one. S2 cannot happen on the stand-in: unit tests only.

Together: about 35 to 40 emulator-hours, 2.5 to 3 hours on the three
machines, and the starts.

## 11. Commits, in order, each whole with its tests

1. **Fault points: one judge of whether a fault landed in its step.**
   `Landing`; `bring` on it; `took_hold` in the notes. No verdict changes.
2. **Espressif fault suite: D5's faults come as it begins.** The list, the
   named point, the tests that name ids, the docs' D5 lines and counts.
3. **Espressif fault suite: every fault is held to its step.** `acted_at`
   from the watch; `held` through `fault`; second, token, diskfull and
   seven-times timed; the run's own events; the `FAULT` line's time;
   "Where a fault lands" and the module docstrings say so.
   *The simpler shape is whole here.*
4. **Fault suites: a fault's first moment comes inside the emulator.**
   `signal`, `commands`, action lists, `FIRST_MOMENT`; the undo on a lost
   answer; the Ctrl-C count; the weak network's commands built once.
5. **Espressif fault suite: a run that stopped before its fault is run
   again, and one that never started is the harness's.** S1, S2, N4.
6. **Fault suites: Ctrl-C twice is judged in its own run.** N1, N2.
7. **Fault suites: the words for a brick meant for its window, and tests for
   four things none failed on.** N3, N5, N6.

Commits 5 to 7 do not depend on 1 to 4, and may land first.

## 12. Docs

- `docs/testing.md`, "Where a fault lands": the two paragraphs on what is
  brought inside and what is held. All three suites hold every fault; which
  first moments come inside on each; the faults not held, each with its
  reason. The sentence that the Espressif suite does not check goes.
- The same page, "What whole runs have shown (Espressif)": the finding of
  section 1, with its numbers, and that D5's faults now come as it begins.
- "What it covers (Espressif)": D5's points; the suite's counts, if they
  move.
- "Reading its results": `took_hold`; FAIL "after four runs" is true again.
- Docstrings: `fault_points` (the actions, `Landing`), the Espressif suite's
  module docstring (the sentence on what is not held goes), `bring`.
- No changelog line: nothing of the tool changes.

## 13. Risks

- **A signal sent inside reaches what `pkill -f` reached.** The patterns stay
  the same. The watch spares itself, as `kill` does: its own command line
  names them.
- **STOP, rules or `tc` left on by a lost answer** would hang a run to its
  limit. The undo is in commit 4, with a test for each.
- **The Ctrl-C count** (above): without it every cancel and ctrlc would be
  NOT-FIRED.
- **A double's second fault, its run just ended**: the rule for a power cut
  made inside ("the fault then ends it") covers the router too. Its test is
  widened.
- **Events of earlier runs** (section 7).
- **Equal times** count as over: a fault is called late wrongly, never in
  time wrongly.
- **The gate's lists change** with D5's ids. The comparison is by id, and
  the difference is explained once.
- **`fault_suite.py` is 5,000 lines that other work edits.** Each commit is
  rebased and tested alone, and landed fast-forward.
- **The container's Python** runs `fault_points.py`: standard library only,
  as now.

## 14. Questions for the maintainer

1. **D5's ids.** The plan gives D5's faults new ids (`D5@start`), so the old
   passes fall out of every list by themselves. The other way keeps the ids
   and calls "as it begins" 40, as H1 and I2 do, and then needs a mark on
   each row to make old passes run again. *Recommended: new ids.*
2. **Old passes at other steps.** The kept logs bound them: none of 1,225
   could have been late, and the rest had 9.5 s or more. The plan runs none
   of them again. The other way is a row mark, as `points` was, which sends
   every list of every suite round again: about 94 emulator-hours for an
   S60's alone. *Recommended: do not; a full list is run before a release
   in any case, and every row from now on carries `took_hold`.*

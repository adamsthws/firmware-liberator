# fw-liberator-grh: review round 14

What was reviewed: the changes since round 13 (`git range-diff
44c4c0d0e..4835e4c15 3d13c1e0c..ee6db084b`) and all of the last commit,
ee6db084b. By reading, by small read-only Python snippets, and by reading the
results, events and logs kept from earlier emulator runs. No tests, lint or
emulators were run. Lines are those of ee6db084b.

**1 bug, 5 should-fix, 6 nits.** Round 13's findings are all fixed, but its
S5 (NOT-FIRED hiding a failure) has relatives left: S1 and S2 below.

## Bug

### B1. On the Espressif suite, a fault brought from outside still passes when it landed after its step

`tools/espressif/emulator/fault_suite.py:2482` (`inject`), `:2644` (`fault`)

The claim: the last commit's title says a fault with nothing to show that it
landed in its step is no pass. The time a fault took hold is compared with
the step's end only in the Beken runner (`bring`), which the ESP8266 suite
uses too. The Espressif suite has no such comparison. There, only a power
cut, a kill and the end check's outage come from inside the emulator, and only
a changed packet is judged by time. `outage`, `pcoff`, `sleep`, `weak`,
`cancel`, `ctrlc`, `hangup`, `second`, `token` and `blips` come from outside,
and are taken to be in the step.

It happens, and passes. In the kept Espressif results, 202 runs with such a
fault at D4 or D5 have both the suite's `FAULT` line and the step's `done`
event. In 59 of them the fault began after the step was done, and 53 of those
are PASS: 49 at D5, 4 at D4. That is a lower bound, as the `FAULT` line has
whole seconds only and was rounded down. No other step had one. One example,
`sonoff>tasmota:D5:pcoff-120`, PASS in one run:

- 01:55:10.991 `done` D5; 01:55:10.993 `began` S1
- 01:55:11 `FAULT pcoff 120 at D5@40`

It tried S1. D5's `cancel`, `ctrlc`, `outage`, `pcoff`, `hangup`, `sleep` and
`weak` all have such passes. D5 can be over within a few hundredths of a
second of its point.

Shown: `grep -n "took_hold\|over_by" tools/espressif/emulator/fault_suite.py`
finds nothing. For the runs: in each scenario's folder, compare the time of
`FAULT` in `tool.log` with `done` of its step in `run-1.events.jsonl`.

Fix: take the time each fault took hold in `fault` too, and judge it by
`fault_points.over_by` with `end_mark(step)`, as `bring` does. That alone
makes D5 MISTIMED about one time in three, so also bring these from inside
the emulator as the point comes: `router-off` exists already, and a signal is
the `kill` action with another signal.

## Should-fix

### S1. MISTIMED still hides a device that was not converted, or is bricked

`tools/espressif/emulator/fault_suite.py:4075`;
`tools/beken/emulator/fault_suite.py:2613` (`write_cut_verdict`)

`docs/testing.md` says that a fault never tried "is said last, of a scenario
nothing else failed, in every suite". Two places do not do so:

- Espressif `finish`: `if not special and not converted and nothing ==
  "MISTIMED": special = nothing`. A device that did not convert after every
  run, or cannot start, is MISTIMED. The checks for an unexpected error, a bad
  backup and a brick are all skipped.
- `write_cut_verdict` returns MISTIMED before it looks at `done` or
  `bricked()`. `judged` then keeps it, as the device is not converted.

A cut in the wrong place that bricks the device is a finding: it is a brick
outside any known window. Both lines are older than this branch, but the
rule, and the docs' claim, are this branch's.

Shown:

```python
from tools.beken.emulator import fault_suite as b
b.write_cut_verdict(True, "elsewhere", False, None, lambda: True, False, {}, 1)  # 'MISTIMED'
```

The one test (`test_a_fault_never_tried_hides_no_failure`) tries a device not
converted for `corrupt` with no packet changed only, not with `mistimed`.

Fix: MISTIMED only of a converted device; else BRICK or FAIL, `mistimed` kept
in the notes. A cut's EXPECTED-BRICK must stay for one inside its window.

### S2. A run that ignores Ctrl-C twice is NOT-FIRED, not a failure

`tools/repo/fault_verdicts.py:1861-1864` (`ENDS_THE_RUN`), `:1885`

`cancel` is Ctrl-C twice, a second apart, which must stop the run
(`interrupt.GRACE`). If that run converts the device all the same, the verdict
is always NOT-FIRED. That is right in the cases kept: 11 Espressif `cancel`
passes took one run (the commit says one). In the five read, the first Ctrl-C
came as a stage ended, the unattended run answered it there by itself
("Carrying on after K1: Ctrl-C was not confirmed"), and the second counted as
a first again. So `cancel` does not end its run "whatever it does", as the
comment says.

It is wrong where both came within one stage and the run went on. The tool
then no longer stops when told to, and the verdict says to run it again. The
same after a closed window is FAIL-NOT-STOPPED.

Shown:

```python
from tools.repo import fault_verdicts as v
sc = {"fault": "cancel", "arg": "continue", "step": "B2"}
v.untried(sc, {"ctrlc_seen": True}, {"cancel": "ctrlc_seen"}, list, 1)  # 'NOT-FIRED'
v.handling_problem("hangup", "continue", {}, True, 1, False, list)      # 'FAIL-NOT-STOPPED'
```

Fix: by the run's log, two Ctrl-C with no "Carrying on after" between them, in
a run that went on to convert, is FAIL-NOT-STOPPED. Otherwise NOT-FIRED, as
now. Correct the comment.

### S3. The Espressif suite's diskfull is not held to having refused anything

`tools/espressif/emulator/fault_suite.py:2784-2792`, `:2227` (`FIRED_NOTE`)

The Beken runner now holds files to 100 KB until the run says one did not
fit, and is NOT-FIRED otherwise. The Espressif suite, which has `diskfull` at
C3 and in a readout's read, still holds them to 1 MB for 60 s and asks for no
sign. A run whose file is written after the minute passes with nothing
refused: the fault this commit found on the Beken side.

It has not been seen there: every kept pass of it took two runs, the first
ending 11 to 15 s after its point. So the margin is about 45 s of wall time,
on a machine that may be slow. That is luck, not proof.

Shown: `grep -n "fsize=1000000\|diskfull" tools/espressif/emulator/fault_suite.py`,
and no `diskfull` in its `FIRED_NOTE`.

Fix: share the limit, the words looked for ("File too large") and the wait,
and note `disk_filled` in both.

### S4. The router can be left off if the watch that switched it off says nothing

`tools/espressif/emulator/fault_suite.py:2470-2480` (`watch`);
`tools/beken/emulator/fault_suite.py:2478` (`step_scenario`, the end check);
`tools/repo/fault_points.py:463` (`router_off`)

The end check's outage is now begun by the watch inside the emulator, and
ended by the suite's own `fault`/`inject`. If the watch's answer is lost, or
`router_off` raises (its `subprocess.run` has a 30 s timeout that nothing
catches), the state is "failed", the fault is not brought, and nothing
switches the router on again. The check then waits for a device that cannot
come back, and a good run is FAIL-CHECKS. For `power-off` the Espressif
`watch` has just this case handled, with a comment saying why; the new action
was not added to it. The Beken runner has no such step. A slow, loaded
machine is where it would happen.

By reading: no kept run shows it.

Fix: on "failed" with `router-off`, the router on again, in both suites. Catch
`TimeoutExpired` in `router_off` and answer "error: ...". Look at the answer
(`armed`) too: both suites drop it.

### S5. A power cut at 90% of a Beken update lands after its step in some three runs of ten

`tools/beken/emulator/fault_suite.py:1153` (`at_point`), `:1206`
(`cut_power`); `docs/testing.md:514`

`bring` now says so, which is right: it was a false PASS before. But the
commit gives the margin for the ESP8266 only ("no ESP8266 step ended less
than 4 s after its point"). In the kept Beken results,
`esphome>openbeken:E1@90:deviceoff-1` and `outdated>esphome:U1@90:deviceoff-1`
have ten runs. In three, the step was done about 0.5 s after its point, with
the send complete, and the device went off after that. Each of those will be
MISTIMED, and run again. `at_point`'s docstring and `docs/testing.md` still
say nothing in a Beken step is that short.

Fix: cut from inside the emulator, by the `switch-off` action this branch
adds, wherever the fault is `deviceoff`; then the two sentences are to be
corrected. If not now, an issue, and the sentences.

## Nits

- **N1.** `tools/beken/emulator/fault_suite.py:1453` (`second`): `held()` is
  called before the second run is started, which takes seconds. At
  `esphome>openbeken:E1` the step is over 2.7 s after its point, so the second
  run is likely to come in the next step, and `bring` cannot say so. It is
  still refused while the first works, so the tool's handling is tried; the
  step named is not. Say so in `bring`'s docstring, or time the refusal.
- **N2.** `tools/repo/fault_points.py:178` (`over_by`): a run that ended
  without its step's `done` never ends the step. A fault that came after such
  a run is taken as in the step. Take the run's `ended` event as an end too.
- **N3.** `tools/espressif/emulator/fault_suite.py:2612` (`ctrl_c_seen`) has no
  test: every test of that suite sets `ctrl_c_lines` or the note itself, so
  asking for two of `apart` could be lost unseen. On the Beken side
  `test_a_fault_that_took_hold_once_its_step_was_over_is_mistimed` leaves out
  `deviceoff`, whose time is taken in a place of its own (`cut_power`).
- **N4.** A readout whose point never came is NOT-REACHED on the Beken suite
  whatever the readout came to (`readout_scenario` returns before
  `problems_now()`). `judged` then says it of a device it never looked at,
  against its own docstring. The Espressif suite looks.
- **N5.** Edited paragraphs in `docs/testing.md` were not wrapped again
  (`:894`, `:2294`, `:2705`, `:2960`), nor the comment over `DONE` in
  `fault_verdicts.py` and two docstrings (`untried`; the ESP8266's
  `spoilt_firmware`).
- **N6.** Older than this branch, seen in passing: in the Espressif suite's
  `second` fault a comment in mid-line swallows the `AUTOFLASH_EMULATOR_URL`
  setting that follows it on the same line, so the second run is not given
  it. It is refused all the same.

## The questions

- **Can a scenario still pass with its fault missing its step?** Yes, on the
  Espressif suite: B1. By kind:
  - *Power cut, kill, end-check faults*: from inside at the point on the
    Espressif suite; the end check's from inside on all three. Sound.
  - *Changed packet*: sound on all three, by the time of the look inside.
  - *Outage, computer off or asleep, weak network, signals*: sound on the
    Beken and ESP8266 suites, not on the Espressif one (B1).
  - *Second run*: N1. *Disk full*: sound on Beken and ESP8266, S3 for the
    third. *Double*: the second is judged as the first is, so B1 again.
- **The clocks.** The step's end is written by the run in a container, the
  fault's time by the suite, on the same machine: one clock. The suite takes
  its time after the fault took hold, so the error is one way: a fault may be
  called late that was just in time, never the reverse (but N1). For an
  outage the time is after two Docker calls, which can take seconds on a
  loaded machine. A step that ends between them is MISTIMED, and run again.
  With no time taken, the fault is noted as not applied. With no end told, it
  counts as in the step: right for a step cut off, not for a run that had
  ended (N2).
- **Can the new verdicts fail a good run?** Only as MISTIMED or NOT-FIRED,
  which a batch runs again, except S4. All are of wall time on both sides, so
  slow emulated time does not matter. **Can they hide a bad one?** Yes: S1,
  S2 and N4. For a converted device all else is asked first, on all three.
- **The tool.** `answered` and `port` go only to `events.jsonl`, the test
  suites' file. No word on screen, report line, schema or older record
  changes, and nothing but the suites reads the file. A write that fails is
  passed over, so neither can fail a conversion. `port` is right at both
  places that serve a file to the device. The other transfers are the
  computer's own uploads or reads, and need none.
- **Faults from inside.** The watch has a limit and a stop file, the look at
  the filters is half a second at a time, and all of it is in the emulator's
  own network, so no neighbour is touched. What a killed suite leaves on goes
  with its container. S4 is the one gap. No file that makes an emulator
  image's tag changed.
- **No relay, or a motor.** True for each. `end_of_run_checks` skips the relay
  for a kind with `has_relay` false, and `check_motor` returns before
  `end_check_begun()`. The one kind with a motor mode loses them only for a
  copy set up to drive a motor. The gate's other devices keep theirs.
- **diskfull.** On the Beken and ESP8266 suites, yes: the kept runs stop at
  the backup's first large file ("this computer has no room to save what the
  run needs"), and in a readout as it is saved. A person's full disk would
  refuse the smaller files and the log as well; this does not try that.
- **Round 13.** B1, S1 to S6 and N1 to N4 are fixed. `end_check_missed` now
  counts only a wait after the check's own event. S5 is fixed where the
  device converted.
- **Rules.** All 11 commits are signed, with no attribution. No machine of
  ours is named.

## Landing

Not as it is. B1 is the thing this work is for, on the suite with the most
devices, and its false passes are in the kept results. S1 to S3 are a few
lines each, and should go in with it. S4 is small too. S5 may be an issue, once
its two sentences are corrected.

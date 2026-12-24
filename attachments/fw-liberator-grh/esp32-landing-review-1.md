# fw-liberator-grh: review of the Espressif suite holding every fault to its step

What was reviewed: the seven commits 6334ed809 to 0ca347d4d, against their plan
and the findings of rounds 14 and 15. By reading, by reading events and results
kept from earlier emulator runs, and by running the suite's own judging
(`Scenario.finish`, through the unit tests' stand-ins) on a test machine for
B1, S1, S2 and S3. No emulator was run. Lines are those of 0ca347d4d.

**1 bug, 4 should-fix, 5 nits.** B1 must be fixed before landing.

## Bug

### B1. A move carried on elsewhere that must stop and ask is a PASS wherever its fault came, and even of a bricked device

`tools/espressif/emulator/fault_suite.py:3196` (`go_watched`), `:4228` and
`:4233` (`finish`)

The claim: on a device whose identity only its backup holds (`Kind.ais_sdk`),
`tasmota>sonoff:D5`, `tasmota>sonoff:R1` and `esphome>sonoff:R1`
`:crash-1-then-elsewhere` give `finish` the verdict "PASS" once the right words
are on the screen. `finish` judges only where `special` is empty, or is one of
a fault never tried, or `ran` is set. For "PASS" none is so. The landing is
taken and noted (`mistimed`, `not_applied`), then ignored. So are a brick, an
unexpected error, and all else `finish` looks for.

Shown, by `finish` with that `special`:

- a fault that took hold after its step's `done`: `PASS`, with
  `mistimed: crash took hold only once its step was over` in its notes;
- a device that cannot start: `PASS`.

At D5 the kill has 0.05 s to land in, so it is where a loaded machine would do
it. The line is older than this branch, but the branch says every fault is
held, and this is one that is not. No test asks `finish` for it.

Fix: do not hand "PASS" in. Give `finish` what the scenario must end as (it
asked, as it should), and let a device in that state go through the same
questions a converted one does: brick, unexpected error, leftovers, then
`untried`. At the least: a "PASS" becomes BRICK where the device is bricked,
FAIL-UNEXPECTED where a run crashed, else `untried(results) or "PASS"`. A test
for each.

Hold up the landing: yes.

## Should-fix

### S1. Blips or loss that were never brought are FAIL-RETRIED

`tools/espressif/emulator/fault_suite.py:4245`

Every other question about how the run handled its fault is asked only where
`nothing` is empty. This one is not: `fault in ("blips", "lossy") and converted
and runs > 1`. Since c4e2ba4ca, a run that stopped before its fault's point is
run again. So when the next run converts the device, the verdict is
FAIL-RETRIED, "the phase did not ride it out by itself", of a phase nothing was
done to. The page and that commit say NOT-REACHED or NOT-FIRED. A lost answer
from the watch, which a loaded machine makes likelier, ends the same way.

Shown: `finish` with `special` NOT-REACHED, and then NOT-FIRED, `ran` set, two
runs, converted: FAIL-RETRIED both times.

Fix: `and not nothing`. A row for it in the test of verdicts.

Hold up the landing: no, but it is one line, and new with this branch.

### S2. An emulator not ready in a later run hides a brick, or a tool that disobeyed, in an earlier one

`tools/espressif/emulator/fault_suite.py:4380` (`keep`), `:2474` (`run_tool`)

`never_started`, once set by any run, turns every verdict into HARNESS-ERROR.
That is right where no run came to anything. But if the first run's fault
bricked the device, or that run ignored both Ctrl-C (FAIL-NOT-STOPPED) or
stopped on an unexpected error, a second run not ready in 120 s hides it. The
old verdict is in the notes, but nobody reads those of a row to be run again.

Shown: a bricked device with `never_started` set is HARNESS-ERROR, with
`verdict_before_not_ready: BRICK`.

Fix: keep a verdict that stands on what an earlier run did (BRICK,
FAIL-UNEXPECTED, FAIL-NOT-STOPPED, FAIL-WROTE-FIRST), and say HARNESS-ERROR of
the rest (FAIL above all, which the lost run may have caused).

Hold up the landing: no. It is run again, and needs both at once.

### S3. NO-INTERNET is said if any one of up to four runs was offline, before the tool's own error is asked about

`tools/espressif/emulator/fault_suite.py:4228` (`finish`), `:3959`
(`finish_readout`), `:4475` (`cut_off`)

`cut_off` looks at every run's result. Until this branch there was only one run
to look at when the fault never came. Now there are up to four. One offline
run, then three in which the tool refuses the device or crashes, is
NO-INTERNET: a batch runs it again and does not count it as trouble.
FAIL-UNEXPECTED is asked only after it, though such a crash is "a bug whatever
the fault".

Shown: `cut_off([offline, "Stopped: x", "Stopped: x", "Stopped: x"])` is True;
`finish` of an offline run with an unexpected error as well is NO-INTERNET (a
test pins that order).

Fix: ask of the last run alone, and after `unexpected()`. It needs the real
cloud, so no run on the stand-in shows it.

Hold up the landing: no.

### S4. A set-up cut that never came is still judged after one run

`tools/espressif/emulator/fault_suite.py:3223` (`go_back_to_sonoff`), `:3265`
(`go_putback`)

Round 15's S1, in the two places it was not fixed. Both routes begin with a
conversion killed at a point of its own. Where that kill does not come, they go
straight to `finish`. If the device is not converted that is FAIL after one
run. Two ways to get there with nothing wrong: the run stopped early for a
passing reason; or the kill did land and the watch's answer was lost, which is
now "not applied". `docs/testing.md:509` says "The tool is run again all the
same", and that FAIL is after four runs.

By reading. The lines are not changed by the branch.

Fix: where the set-up cut was not applied or not reached, say that verdict
whatever the device ended on (nothing under test was tried yet), unless it is
bricked or a run stopped on an unexpected error. Or make the set-up again.

Hold up the landing: no.

## Nits

- **N1.** `fault_suite.py:2636` (`bring`): the set-up kill of those same two
  routes is held to its step too. So its time comes first in `took_hold`, and a
  late one makes the whole scenario MISTIMED, though the fault under test
  landed. For the put-back (`R1thc`, "before") the room is one sector's
  clearing, 0.13 s in the kept events. The page speaks only of the scenario's
  own faults. Say so there, or leave the set-up's out.
- **N2.** `fault_suite.py:2998` (`online`): it asks for the device's address
  before it removes anything, and `address` raises where Docker does not say.
  Then no rule goes, not even the one on `eth0`, which needs no address. `bring`
  tries once more through `undo`; `undo` after a lost answer tries once. Take
  the `eth0` rule off first, and fall back to `DEVICE_IP`.
- **N3.** `fault_points.py:565` (`act`): the stop file is looked at only while
  the watch waits. One whose `docker exec` died as it began its commands goes
  on adding rules, up to 30 s, while the suite undoes them. A look at the stop
  file before each command would close it. Very unlikely, and not seen.
- **N4.** No scenario brings `legacy` at a point: `go_legacy` never calls
  `inject`. Its entries in `FIRST_MOMENT`, `SIGNALS` and `SIGNALLED`,
  `LEGACY_TOOLS`, and the case in `inject` are dead, and `NOT_HELD` rightly
  says it is no point fault. One test keeps them alive.
- **N5.** Words. `in_emulator` says `acted_at` is when the action took hold; for
  `cut-at` it is when the cut was armed. Three paragraphs edited in
  `docs/testing.md` are not wrapped again (`:1010`, `:1020`, `:2096`).

## The questions

- **Can a scenario still pass with its fault outside its step?** Only by B1.
  Otherwise no, by kind of fault:
  - *Begun inside* (power, kill, router, computer off or asleep, weak network,
    signals): held by a time taken after the action, on the clock the events
    are told by. Late if anything.
  - *Begun outside* (second run, sign-in, full disk, seven restarts): held by a
    time after the thing was done. A second run never refused is timed by its
    start, so that it stays the tool's failure.
  - *Doubles and blips*: each is held by itself, to the same step; one late is
    enough. A second one left to the next run is held by that run's events.
  - *Helper's writes*: held to the next write's event as well as by the flash or
    the serial output. A clearing, held by nothing before, is held now.
  - *Changed packet, new address*: as before, and named in `NOT_HELD`.

  An earlier run's events are left out by the time the fault's run began. No
  time taken is NOT-FIRED. No end told counts as in the step, which is right
  for a run cut off, and the run's own end is asked too. Carried on elsewhere,
  the landing is judged before the records go, but B1 then ignores it.
- **Can a good run be MISTIMED, NOT-FIRED or FAIL?** MISTIMED and NOT-FIRED on
  a loaded machine, rarely, and honestly. The tightest are the kill at D5's 40%
  (0.05 s) and faults before a clearing (0.13 s; 133 kept cuts there came at
  most 0.023 s after their point). FAIL: S1 and S4. Nothing is run again
  without end: four runs, one watch a point with a limit, and a batch gives each
  scenario one go.
- **The first moment inside.** Right device and run: the container is the
  instance's own, the events are from the run's start on. The signal goes to the
  processes `pkill` reached, sparing the watch. It cannot act before its point,
  nor twice. Undone when the answer is lost, times out or says an error, and
  when the rest of the fault raises, but for N2 and N3. It cannot undo a
  neighbour's: nothing is undone once the scenario is over. It undoes no fault
  that should still hold: each undo is where that fault is then not brought.
- **Reach of `fault_points.py`.** For the Beken and ESP8266 suites: one more
  field in the answer (`acted_at`), which they do not read. `cut-at`,
  `switch-off` and `router-off` act and answer as before. The weak network's
  commands are the same, word for word. `took_hold` in their rows and the new
  rule for two Ctrl-C are both stated. No other verdict of theirs changes.
- **Round 15.** S1: fixed for the fault under test, not for a set-up cut (S4),
  and it brought S1 above. S2: fixed, but see S3 above. N1, N2, N3, N4 and N6:
  fixed. N5: fixed, with new lines not wrapped (N5 above).
- **`D5@start`.** It tests what D5's faults were for, and for the first time:
  the helper found, the record written, the plan. Old passes fall away wherever
  results are kept by id: the batch, its lists, the gate and its comparison. In
  the emulator stats, old D5 rows stay in the totals, as history, and new ones
  have no point (`at` is a number there), as F4's `@start` has none.
- **The gate.** Nothing is lost. The one gone is a power cut for a second as D5
  begins from Sonoff's firmware, which `D5w@before:deviceoff-1` is, at the same
  mark and judged more strictly. It is in the quick list, so in the gate. The
  moves, which have no `D5w`, keep `D5@start:deviceoff-1`.
- **Size and shape.** One judge of time, `Landing`, used by all three suites.
  What differs is only which events and which end it is given (`held_to`). The
  flash and serial check, and the changed packet's, are separate because they
  prove something else. The test that walks every listed fault, early and late,
  fails on a fault added with no rule. Untested: B1 and S1. Dead code: N4. All
  seven commits are signed, with no attribution, and no machine of ours is
  named. The docs claim more than the code does at S1, S4 and B1.

## Landing

Not before B1. S1 is one line and should go with it. S2 to S4 can follow.
Then it can go to its proof, which besides the plan's list should run:

1. The three B1 scenarios on a device whose identity only its backup holds
   (neither gate device is one), once with the kill made late: not a PASS.
2. Every cut and crash at the helper's writes, `@before` a clearing above all,
   on a machine as loaded as a batch makes it. The time is asked there for the
   first time, and the plan counts MISTIMED only at the short steps.
3. `installer>sonoff` and the put-backs, for S4 and N1.
4. `blips-3` and `lossy-phase`, with the watch's answer lost: NOT-FIRED, not
   FAIL-RETRIED.
5. The watch's `docker exec` killed as each first moment comes. Afterwards: no
   rule, no `tc`, the router and the device on, nothing stopped.

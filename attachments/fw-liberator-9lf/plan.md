# Plan: fw-liberator-9lf - power lost inside S1 is carried on by the same run

Planned from `main` at d55bdb1ef. Nothing was run: every statement about
behaviour below is from reading the code, and the emulator runs in
"Proof" are what confirms it.

## 1. The cause, confirmed in the code

The issue's cause is right in outline. Three details differ, and they
decide the fix.

**How the installer comes to be in ota_0.** It only happens on a device
whose Sonoff firmware ran from ota_1 (an updated device; the S60's first
test copy). There C2 puts the installer in ota_0, and S1 moves it first:

- `tools/autoflash/routes/espressif/helper.py:955-957` (`step_tasmota_layout`):
  `copied = tasmota is None and running_slot(helper, layout) == 0`, then
  `into_other_slot(...)` (`helper.py:826-855`), which uploads the installer
  into ota_1 and restarts there. ota_0 still holds the first copy, whole.
- As the copy in ota_1 starts, it selects its peer slot for the next power
  cycle whenever that slot's image verifies, whatever it is:
  `firmware/helper/espidf/main/platform_espidf.c:1123`
  (`esp_ota_set_boot_partition(s_peer)`). The peer is ota_0, the installer's
  own earlier copy. Its serial line "power-cycle fallback selected: ota_0" is
  what the issue read as "its power-cycle fallback being ota_0"; `/info`
  says `fallback slot: none` there (`fallback_slot`, `platform_espidf.c:251-259`,
  leaves out a slot holding the helper again).
- Before a write the installer pins itself as the next start only where
  another firmware would start: `pin_self`, `platform_espidf.c:429-437`,
  returns without pinning where the selected slot holds "this helper again".
  Its comment says the bootloader then goes on to this helper; with a copy
  that verifies, the bootloader starts the copy.

So from the end of the move until the plan's first write into ota_0 lands
(`plans.py:310`, `Write("safeboot", other, start, SECTOR)`, which leaves no
app in ota_0), a power cut starts the installer in ota_0. On a device whose
Sonoff firmware ran from ota_0 the installer starts in ota_1, never moves,
and a cut starts it in ota_1 again: no fault.

**Nothing sends the plan "again".** The plan under way is simply carried on
by the per-request retries, which do not know the installer restarted:

- `tools/autoflash/helper_protocol.py:356-376` (`Helper._request`) and
  `:497-515` (`Helper.write`): a request with no answer is tried again after
  5 s, up to 3 times, at the same address. After a 1 s cut the installer is
  back within those tries, now in ota_0.
- `Helper.run` (`helper_protocol.py:558-621`) goes on: the identity is
  written or found there (the "1 of 208 blocks"), then the write at 0x20000
  is refused 409 by `writable` (`firmware/helper/core/helper_core.c:792`,
  "reaches this helper's own image").
- `tools/autoflash/routes/helper_steps.py:293-298` (`run_plan`): a `Refused`
  becomes `Abort("the installer refused ...")`. An `Abort` that is not
  `errors.Transient` is not tried again (`runner.py:318-324`,
  `worth_another_go`), so the run stops, and `failures.py:111` classes it
  "unexpected-layout".

**What the next run does that works.** It runs the same `step_tasmota_layout`
from its top: `reach`, then `running_slot(...) == 0`, so `into_other_slot`
moves the installer into ota_1 again, then a new plan. Nothing else. The
same run can do exactly that by doing the step again.

## 2. The design: one rule for "the installer restarted under a plan"

The question "is what answers still the start of the installer this plan
was made for?" has two answers today:

1. on an ESP8266, `helper_steps.forgot_layout` (`helper_steps.py:267-274`):
   after a refusal, ask whether the installer lost the layout it was told,
   and if so raise `errors.CutOff(RESTARTED)`, so the runner does the step
   again and the step plans anew;
2. on an ESP32, nothing asks: the installer's own-image refusal is the
   accidental answer, and it stops the run.

Make it one, asked the way every restart of the helper is already told
(`restart.py`, `device.Booted`): by `/info`'s `boot id`
(`helper_core.c:671-692`, in the shared core, so every chip says it).

**`tools/autoflash/helper_protocol.py`**

- `Helper` remembers the start it first answered `/info` as (its boot id,
  kept by `info()` the first time it is read; every decision a step makes
  about where the installer runs comes from an `info()` read, so the first
  one precedes them all).
- New `Helper.restarted() -> bool`: one `/info` now, true where its boot id
  is another than the one remembered. False where the helper names no boot
  id, or where nothing was remembered. A `Refused` from `/info` is "no
  helper answers": false, the refusal stands (as `forgot_layout` has it).

**`tools/autoflash/routes/helper_steps.py`**

- `run_plan`: in `except helper_protocol.Refused`, replace
  `if forgot_layout(helper)` with `if helper.restarted()`, raising
  `errors.CutOff` with one family-neutral text that keeps the refusal, for
  the log and for the run's end should every try meet it:
  "the transfer to the installer stopped part way: it restarted while
  {plan.title} was written, and what was planned no longer fits it
  ({refusal})". `RESTARTED` is reworded to that sense, or split into this and
  the ESP8266's own "told again" text for `esp8266/helper.py:206`; one name
  each, used by the tests through the name.
- `forgot_layout` stays for its other caller, `esp8266/helper.py:88`
  (`keep_record`), which asks a different question (must the layout be told
  again before the record is written). Its docstring and `run_plan`'s are
  brought up to date. If the builder finds `keep_record` can ask
  `restarted()` too, `forgot_layout` goes; not required.

**Nothing changes in `routes/espressif/helper.py`.** The step's own opening
stays the single place that decides where the installer runs and moves it
(`running_slot` and `into_other_slot`). No second "move" path is added.

Why not act on every restart, refusal or not: a restart into the same slot
is ridden through today inside the plan, costing no try of the step
(writes are safe to send again, and only what is not right yet is sent).
Only a restart followed by a refusal shows the plan no longer fits.

Why not the firmware (pin where the peer is the helper's own copy, or never
select it): it would not close the gap between the copy's start and its
first write, it needs every ESP32 helper rebuilt and proven, and the tool
must handle the restart anyway. See open question 3.

## 3. Every step that writes a plan, checked against the rule

All go through `run_plan` (`espressif/helper.py:714`, `:778`;
`helper_steps.install`; the ESP8266's callers), so one change covers all.
Each step is in `RETRY_STEPS` (`routes/espressif/__init__.py:257`) and
decides where the installer runs as it begins:

| Step | Can the installer come back in the other slot? | Done again, it... |
|---|---|---|
| S1 to Tasmota, from Sonoff (`tasmota_beside_helper`) | Yes, after S1's move, until ota_0's first sector is written | moves again (`helper.py:955-957`), plans anew |
| S1 from ESPHome (`esphome>tasmota`) | Yes, the same: the installer went into ESPHome's other slot at X3 and moves where that is ota_0 | the same |
| S1 on Tasmota's table (`tasmota_under_helper`) | No: one app slot, `s_peer == NULL` | - |
| I1 to ESPHome (`esphome_beside_helper`) | Only after an earlier move in the same device's run (S1 or R1 moved it, then the person chose ESPHome with `--new`): the cut before ESPHome's slot is cleared starts the copy there | plans for the slot it now runs beside (`helper.py:804`, `slot = 1 - running`): no move needed |
| R1 back to Sonoff (`back_to_sonoff`) | Yes, after R1's own move out of Sonoff's slot (`helper.py:1069-1071`), until that slot's first sector is cleared | `sonoff_plans` is None again, so it moves again, plans anew |
| I1 and R1 from Tasmota's layout (`onto_sonoff_layout`) | No: the installer is in Tasmota's app0, the only app | - |
| D5 (`plans.bootloader`) | It can restart in the other slot, but writes nothing in a slot, so nothing is refused | - |
| Updates: U1, U5 | No plan: ESPHome's and Tasmota's own updates | - |
| Updates through the installer (X3 or L2, D5, then I1 or T2) | As I1 and D5 above | as above |

**Classic ESP32 devices** run the same code and the same helper source
(`platform_espidf.c`), so they meet it on the same condition: Sonoff's
firmware in ota_1. Their test copies all run it from ota_0, which is why it
is only seen on the S60's first copy.

**ESP8266**: it can meet the restart, not the failure. Its helper forgets
the layout at every restart and refuses every write until told again
(`helper_protocol.layout_not_told`), and `run_plan` already turns that
refusal into a step done again; each step works out the link it runs from
as it begins (`esp8266/sonoff.py:696-779`, `tasmota.py:174`,
`esphome.py:183`). Under the one rule it is told by the boot id instead,
with the same result. The ESP8266 route and the boot id are both in no
released version (the boot id's commit fbc6800d1 is in no tag), so no
installer in use lacks it; the builder confirms the pinned ESP8266 helper
says `boot id`.

**Beken**: it cannot. Its helper runs from one fixed place
(`layout_libretiny.c:301`, "running slot: app"), writes the download slot
alone, and has no other slot to start from (`routes/beken/helper.py:12-17`).
A restart starts it where it was and the plan fits as before. The rule
still applies there harmlessly: a refusal after a restart is tried again,
and one that is real is refused again without a restart and stops the run
as today.

## 4. Limits, the screen, the report

- **Bounded.** The step is tried `runner.ATTEMPTS` (3) times in a run. A
  device that loses power in the window every time stops the run after the
  third, and the next run carries on, as now. Each try that moves rewrites
  the installer's copy once: at most three a run. No new loop is added.
- **Never worse than today.** The second try is, call for call, what the
  next run does today. A real refusal (no restart) still stops at once with
  today's words. A real refusal that happens to follow a restart is tried
  again, refused again with no restart, and stops with today's words.
- **Screen.** The failed try and "trying again" are taken off the screen
  as for any step tried again (`runner.py:329-335`); the stage keeps one
  line. On a device that moves, "It runs where Tasmota's safeboot goes: the
  installer moves itself..." is shown by the try that succeeds. The log
  keeps everything. If all three tries meet it, the run ends "FAILED: the
  transfer to the installer stopped part way: it restarted while ... was
  written ...", classed "upload-cut" (`failures.py:120`), no longer "the
  installer refused" with "Fix the cause". `runner.cut_off_hint` then speaks
  of the router; see open question 4.
- **Report.** `S1.attempts` is 2 (`runner.py:322`), which the report shows
  as the stage's tries (`report_data.py:253-257`, `report.py:233`).
  `copied_itself` is true, as on a second run today. No new field: see open
  question 5.

## 5. Unit tests (each fails without the change)

`tests/autoflash/test_helper_protocol.py`, on the stand-in helper:

- `restarted()` is false while the boot id is the one first read, true
  once the stand-in's boot id changes, false for a helper that names none,
  and false where `/info` is refused.
- The first `info()` is the one remembered: a later read of another boot id
  does not replace it.

`tests/autoflash/routes/espressif/test_helper.py`, beside
`test_a_refusal_part_way_says_what_was_written` (`:287-292`):

- a plan refused by a helper whose boot id changed under it raises
  `errors.CutOff` naming the plan and keeping the refusal's words (checked
  through the text's name);
- the same refusal with the boot id unchanged still raises the plain
  `Abort("the installer refused ...")` with the blocks written: the existing
  tests, kept;
- S1 end to end on the stand-in: the helper starts in ota_1 beside its
  copy, restarts into ota_0 at the identity write, refuses 0x20000; the step
  run through `runner.execute_with_retries` moves it again and ends done,
  `S1.attempts == 2`, one move per try;
- the same where the stand-in restarts into ota_0 on every try: the run
  stops after `runner.ATTEMPTS`, with the cut-off text, having sent nothing
  to ota_0.
- R1 after its move, and I1 after an earlier move: the refusal after a
  restart is a `CutOff`, and the step done again plans for the slot the
  installer now runs from.

`tests/autoflash/routes/esp8266/` (`test_helper.py`, `test_sonoff.py:209`
on): the restart under a plan is still a step done again, now told by the
boot id; the stand-ins give one. `tests/autoflash/routes/beken/`: a refusal
with no restart still stops the run.

Shown to fail: each new test is run once with the `run_plan` change
reverted in a throwaway worktree (the S1 test then stops on "the installer
refused"), and the result quoted in the hand-back.

## 6. The fault suite: one run required

**How a second run is allowed today.** `Scenario.again`
(`tools/espressif/emulator/fault_suite.py:4220-4250`) runs the tool again,
as a person would, until the device is converted or `MAX_RUNS` (4,
`:275`). The verdict is PASS for a converted device however many runs it
took, unless a rule in `Scenario.handling_problem` (`:4514-4538`) or
`fault_verdicts.handling_problem` says that fault must be ridden out by its
own run (`badimage-once`: FAIL-NOT-SENT-AGAIN; `deviceoff-600` at F2 and L2:
FAIL-NOT-REVIVED). No rule covers a power cut at one of the helper's writes,
so `sonoff>tasmota:S1id@during:deviceoff-1` passes on its second run.

**What changes.**

- `tools/repo/fault_verdicts.py`: a shared judge beside `revive_problem`,
  `carried_on_problem(done, runs)`: a device converted only by a later run
  is `FAIL-SECOND-RUN`. Shared so the other suites can hold their own
  writes to it (open question 2).
- `tools/espressif/emulator/fault_suite.py`:
  - `ONE_RUN_WRITES`: the helper's writes whose `@during` power cut the run
    itself must carry on, with the reason beside it. To start: S1's, from
    `HELPER_WRITES` (`S1id`, `S1sb`, `S1nvs`; `S1tb`'s is `@inside`, the
    table's unsafe moment, judged by the flash).
  - `Scenario.handling_problem`: `fault == "deviceoff"`, `at == "during"`
    and the step in `ONE_RUN_WRITES` returns
    `fault_verdicts.carried_on_problem(done, ran)`.
  - the module's text on the helper's writes (`:532-542`, and `scenarios`'
    docstring `:1255`) says so.
- `tests/espressif/emulator/test_fault_suite.py`, beside `:2569`: converted
  in two runs is FAIL-SECOND-RUN for each S1 `@during` cut, PASS in one;
  `@before`, `@after`, a crash and other steps are not held to it.
  `tests/repo/test_fault_verdicts.py`: the judge itself.
- A verdict name is free text in both suites (FAIL-NOT-SENT-AGAIN is
  registered nowhere else), so nothing else lists it; it is not one of
  `SHOWN`.

**Scenario ids** (S60 first copy `12:34:56:e3:2d:f0`, where the installer
moves):

Held to one run by the new rule:

- `sonoff>tasmota:S1id@during:deviceoff-1`
- `sonoff>tasmota:S1sb@during:deviceoff-1`
- `sonoff>tasmota:S1nvs@during:deviceoff-1`
- `esphome>tasmota:S1sb@during:deviceoff-1`
- `esphome>tasmota:S1nvs@during:deviceoff-1`

(`esphome>tasmota:S1id@during` is never made: `NEVER_MADE`.)

In the same window, run as proof and their run counts reported, not yet
held to one run (open question 1):

- `sonoff>tasmota:S1self@after:deviceoff-1`, `sonoff>tasmota:S1id@before:deviceoff-1`,
  `sonoff>tasmota:S1id@after:deviceoff-1`, `sonoff>tasmota:S1sb@before:deviceoff-1`
- `esphome>tasmota:S1self@after:deviceoff-1`, `esphome>tasmota:S1id@before:deviceoff-1`,
  `esphome>tasmota:S1sb@before:deviceoff-1`
- `installer>sonoff:R1self@after:deviceoff-1`, `installer>sonoff:R1hc@before:deviceoff-1`
- bounds: `sonoff>tasmota:S1@10:double-deviceoff-1` and
  `sonoff>tasmota:S1@90:double-deviceoff-1` must still end converted, in
  any number of runs.

Regression, the installer never moving (S60 `ota0` copy
`12:34:56:e3:2d:f1`): the three `sonoff>tasmota` ids held to one run.

**Device copies.**

- S60 first copy and `ota0` copy: exist (`public_dump.py sonoff-s60`,
  `--copy ota0 sonoff-s60`).
- A classic ESP32 whose Sonoff firmware runs from ota_1, so its installer
  moves: none exists. Add `COPIES["sonoff-pow-elite"]["ota1"]` in
  `tools/espressif/emulator/public_dump.py` (`dataclasses.replace(DUMPS[...],
  number=<a free one>, runs_from=1)`), made with
  `public_dump.py --copy ota1 sonoff-pow-elite`. `running_from`
  (`public_dump.py:471-484`) refuses a dump with no boot selection; the
  builder checks the POW Elite's and, if it has none, takes "none" as ota_0,
  as `sonoff_slot` (`:487-492`) and the bootloader do. `helper_moves()` is
  then true for it and its `S1self` scenarios are listed. The copy's test
  in `tests/espressif/emulator/` and the sentence in docs/emulator.md
  ("`--copy COPY`...") go with it. `public_dump.py` is not among the files
  an emulator image's tag hashes: no new image.

**Commands**, on a test machine, from a tree copied there, one emulator a
core at most, each emulator stopped by its exact name when the batch ends,
each run's exit status read on its own, a long run waited for with
`tools/repo/wait_until.py`:

```sh
python3 tests/run.py
python3 tools/repo/lint.py <each changed file>

python3 tools/espressif/emulator/public_dump.py --copy ota1 sonoff-pow-elite
# ids.txt: the ids above, one a line
tools/espressif/emulator/fault_suite.py --device=12:34:56:e3:2d:f0 --stub-cloud starts ids.txt
tools/espressif/emulator/fault_suite.py --device=12:34:56:e3:2d:f0 --stub-cloud batch ids.txt
tools/espressif/emulator/fault_suite.py --device=12:34:56:e3:2d:f0 --stub-cloud report
# the same three for --device=12:34:56:e3:2d:f1 and for the new copy's MAC
```

A batch runs only what has not passed yet, and these ids have passed: each
round below is run into a results folder of its own (the suite's own
option for that; the builder names it in the hand-back).

**Shown to fail first, then pass.** The `@during` cut lands by timing, so
each id is run 3 times a round:

1. Round A, a throwaway worktree with the suite's rule and without the
   tool's change: the five held ids on the first copy. Expected:
   FAIL-SECOND-RUN wherever the cut started the installer in ota_0, with
   "the installer refused Tasmota's safeboot and layout" in the first run's
   log (the issue saw 3 of 3 at `S1id`). An id that passes in one run here
   proves nothing of the change; it is said so.
2. Round B, the whole change: the same ids PASS in one run, 3 of 3, the
   run's log showing the step tried again and the installer moved twice,
   and the report's S1 tries 2. Then the window ids, the bounds, the `ota0`
   copy and the classic ESP32 copy.
3. Any id MISTIMED or NOT-FIRED is run again, not counted.

Copies of device backups made on test machines for these runs are deleted
when done; no original backup is touched.

## 7. Docs and changelog

- `CHANGELOG.md`, 4.0.0 (unreleased): "A device that loses power just as
  Tasmota's safeboot begins to be written (stage 9 of 12) is now carried on
  by the same run. Before, on a device whose Sonoff firmware had been
  updated, the run could stop with 'the installer refused Tasmota's safeboot
  and layout ... Fix the cause', though nothing was wrong and running it
  again finished it. The same holds on the way back to Sonoff's firmware."
- `docs/testing.md`: "The helper's own writes" (about line 1035-1066): the
  S1 `@during` cuts must be carried on by their own run (FAIL-SECOND-RUN),
  and why a cut after the installer's move starts its first copy; the
  faults table's `deviceoff` row (line 926) names the verdict; "Which slot
  Sonoff's firmware runs from" (about 1453-1470) gains the classic ESP32
  `ota1` copy and the scenario counts that change with it.
- `docs/emulator.md`, "Classic ESP32 devices": the `ota1` copy beside `ota0`.
- `docs/troubleshooting.md`, "Slots and restarts": only if it quotes the
  old failure; nothing is added about what no longer happens.
- `firmware/helper/README.md` or `docs/espressif-research.md`, as a finding:
  after its move the installer selects its own earlier copy for the next
  power cycle, and a cut before the first write into that slot starts the
  copy (seen on the serial port, read in `platform_espidf.c`). No firmware
  source is changed.

## 8. Other sessions' branches

Against `main`, neither `fw-liberator-jve/esp8266-update` nor
`fw-liberator-r9f/beken-saved-wifi` touches `helper_protocol.py`,
`helper_steps.py`, `fault_verdicts.py`, the Espressif `fault_suite.py` or
their tests. Both change `CHANGELOG.md` and `docs/testing.md` (likely
conflicts: keep the changelog line apart from theirs, and edit only the
paragraphs named above); r9f also changes `docs/emulator.md` and
`docs/troubleshooting.md` by a few lines. jve changes the ESP8266 and Beken
fault suites, which this plan leaves alone for that reason (open question
2). The ESP8266 route's behaviour under `run_plan` changes how a restart is
told: the jve session should hear of it before it lands.

## 9. Risks

- A helper object used across a restart the step itself asked for would
  read as restarted. Each such place reaches the helper anew
  (`into_other_slot` returns `reach(ctx)`); the builder checks the ESP8266's
  moves do too. The effect would only be a refusal tried again.
- The boot id is made at the helper's first `/info` (`helper_core.c:679`):
  two starts can never share one, and one start never changes it.
- The stand-in helpers in the tests must say a boot id, or the ESP8266
  tests of a restart under a plan stop passing for the wrong reason.
- A cut on every try uses the step's three tries on moves; the run then
  stops where it stops today after one.
- The new copy changes the classic ESP32 lists (`spread` shares by the slot
  the helper starts in), so it is a device of its own in the counts.

## 10. Open questions for the maintainer

1. **Hold more cuts to one run?** The window also covers `S1self@after`,
   `S1id@before/@after`, `S1sb@before`, and R1's after its move. Recommended:
   land the rule for S1's `@during` (the done-when), report the run counts
   of the others from round B, and widen `ONE_RUN_WRITES` in the same change
   only for those that take one run 3 of 3; a cut before a step's first
   write on a device still on Sonoff's firmware legitimately goes back
   through eWeLink and may need its own look.
2. **The Beken and ESP8266 suites.** Recommended: the judge is shared now,
   and their own write cuts are held to it in a follow-up issue once the
   ESP8266 branch has landed, to keep out of its files.
3. **The firmware.** After its move the installer selects its own first
   copy for the next power cycle, and `pin_self`'s comment says otherwise.
   Recommended: leave the firmware as it is (a change means every ESP32
   helper rebuilt and proven, and does not remove the need for this fix);
   record the behaviour as a finding, and file a low-priority issue for the
   comment and whether the copy should be selected at all.
4. **The hint at the run's end** after three such restarts speaks of the
   router (`cut_off_hint`), as the ESP8266's does today. Recommended: keep
   it for this change; the failure text itself names the restart.
5. **A report field of its own.** Recommended: none; the stage's tries
   already record it, as for every step tried again.
6. **The classic ESP32 `ota1` copy.** Recommended: add it; without it the
   done-when's "every ESP32 family" rests on the unit tests alone, as no
   classic copy's installer moves.

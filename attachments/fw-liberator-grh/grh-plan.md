# Plan: fw-liberator-grh - the ESP8266 fault suite on the shared machinery, counted by the gate

Second round, revised for the maintainer's decisions of 2026-12-09: a cut at
every write now, fw-liberator-i1t.1 as the first commit, the S20 as the gate
device though not ready, and `esp8266` in `suite_coverage.FAMILIES`.

Read against main at 0bfb98d3c. Nothing here was run on an emulator, a test
machine or a device: every statement about behaviour is from the code, the
docs and the maintainers' driver scripts, and is marked "to verify" where the
build must confirm it. Sizes and times are estimates until `list` and
`scenario_times` give the real ones.

## 1. Summary

- A new module `tools/espressif/emulator/esp8266/fault_suite.py` holds only
  the ESP8266's tables (routes, steps, points, writes, starts, gate
  declaration) and what really differs. It runs through the Beken suite's
  runner, as `esp8266/check.py` already runs through
  `fault_suite.check(instances, suite=...)`.
- The Beken module's runner takes a suite, defaulting to itself, so nothing
  changes for the S61.
- **Every write is cut** (section 4): one table of writes, made from the
  routes' own plans (`plans.Plan.regions()`) and `images.LAYOUTS`, one list
  per distinct write sequence, each sequence cut once. About 110 scenarios.
  A cut in a brick window ends `EXPECTED-BRICK` (the verdict exists); every
  other cut must end converted. The report gives each window's size.
- The S20's test copy is built from the public app (i1t.1, the first
  commit): no setting, no refusal, nothing private on a test machine.
- The gate: `GATE = fault_gate.Declared(family="esp8266", wide=kinds.SONOFF_S20, ...)`,
  `NOT_GATED` emptied in the same commit, and the READY rule changed by one
  branch (section 7).
- `suite_coverage.FAMILIES` gains `esp8266` in the same commit as the suite:
  every fault situation has an ESP8266 cell or a reason (section 8).
- Size: about 700 scenarios in the full list (580 before the write cuts),
  about 570 in `list quick`, about 90 in `list gate small`; the one full run
  about 120 emulator-hours (section 10).

## 2. What the code says that the plan rests on

1. **`EXPECTED-BRICK` exists** (`fault_verdicts.DONE`, `VERDICT_ORDER`,
   `fault_compare.BRICKED`). The Espressif suite gives it for a cut its flash
   shows landed inside the bootloader's or table's write and that left the
   device unable to start, `BRICK` for a device that cannot start after any
   other cut, `MISTIMED` for a cut that landed elsewhere. The ESP8266 suite
   uses the same three, the same way. No new verdict.
2. **Every write the tool makes is a step of a `plans.Plan`**:
   `esp8266_link` (a helper link: Wi-Fi sector, first sector cleared, body,
   first sector), `esp8266_selecting` (the parameter copy, then the flag),
   `esp8266_eboot_image` (clears, 0x1000 cleared, body, settings, 0x1000,
   sector 0), `esp8266_restore` (first sector cleared, the backup's ranges,
   first sector), `esp8266_boot_bin` (sector 0). `Plan.regions()` gives each
   step's addresses, and `helper_steps.phase(plan, step)` the event each step
   begins with (`<plan>-<blob>`, `<plan>-erase`). So the write lists are the
   routes' own, with events to judge by.
3. **Some writes are no plan's**: Sonoff's updater at B2 (the installer into
   the other slot, then the SDK's parameter copy and flag), the helper's own
   pin of its link before a write (`plat_before_write`: parameter copy and
   flag, only where they do not say so already), the run's record
   (`keep_record`, event `run-record`), the Wi-Fi sector cleared at a
   restart, Tasmota's and ESPHome's staging of an upload, and eboot's copy.
   Their addresses still come from the layout and the pinned sizes (4.2).
4. **bekensim cuts two ways**: `erase:ADDRESS[:N]` once the erase is done
   (the sector all 0xFF) and `program:ADDRESS[:N]` half way through the
   program (its first half written), at the Nth such change covering the
   address since arming. There is no cut "before an operation" (4.4).
5. **The helper writes sector 0 whole, its first 8 bytes last**
   (`plat_write_last`), and the flag's first word last: the commits.
6. **Each device's flash journal is always kept**
   (`state-N/flash.journal`, each erase and program in order): a fault-free
   run's journal is the list of what was really written (4.3).
7. **The emulator restarts a cut device by itself**, 5 s later
   (`device_bekensim.run_once`, "halted"), unless the state's `power` says
   off. No restart loop is needed.
8. **The test flash holds Sonoff's app in user1** (`flash.built`), so B2
   puts the installer in user2 and the way back is the two-stage one. The
   one-stage way back, the helper's move into user2 on a boot.bin not
   probed, and the flag's other direction happen only where Sonoff's
   firmware is in user2 (4.5).
9. **The gate test holds gate devices to `kinds.READY`**; no ESP8266 kind is
   ready (section 7).
10. **Only `check.py` still asks for the private app**
    (`APP_SETTING`, `NO_APP`, `app_given`); `flash.py --device sonoff-s20`
    already builds on FlashDumps' file, pinned by SHA-256 (section 6).
11. **Saved starts do not travel between instances today**: each instance's
    chip has its own OTP MAC, and the way back holds the backup to the chip
    (`sonoff.seal_refusal`). Section 9 fixes this.
12. **Bad images**: B2 applies (Sonoff's updater checks the digest) but the
    tool has no hook; the installer's writes (W1, I1, R1) apply but the
    ESP8266 routes build their `Helper` without `as_sent`; X3 does not
    apply (ESPHome takes a spoilt installer); L2 and W2 are unproven.
13. **Only Tasmota has a restart to ask for** (`resend.Taker.restart`), so
    the revive is at L2 and W2.

## 3. Design: the runner and the shared pieces

### 3.1 One runner, a suite as its parameter

A "suite" is a module with the same names as the Beken module.

- Entry points take `suite=None` (default: the Beken module): the
  `scenarios` generator, `batch`, `starts`, `needs`, `prep`, `save`,
  `record`, `all_passed`, `report`, `main`.
- `batch` makes `suite.Instance(n, workers)`. The Instance carries its suite
  (`instance.suite`), so the scenario bodies gain no parameter: each
  module-global read that differs by family becomes `instance.suite.X`.
- What a suite provides (one list, in the docstring `check_way` has now):
  `Instance`, `DEVICE`, `STATS_DEVICE`, `OUT`, `RESULTS`, `SAVED`, `ROUTES`,
  `STILL_STEPS`, the fault tables, `scenario_point`, `start_of`, `STARTS`,
  `recipe_of`, makers, `BUILT_HERE`, `latest`, `release_of`, `OTHER`,
  `meter_demand`, `copy_problem`, `start_held`, `bricked`, `window_of`,
  `suite_roots`, the workers setting's name, `RUN_LIMIT`.
- What stays the Beken module's for every suite: `RECOVERY_RUNS`,
  `converted`, `inject`, `cut_power`, `Person`, `at_point`, the batch worker
  loop, every `fault_verdicts` judge.
- `main(argv, suite=None)`: the ESP8266 module's `main` is one call. Its
  command line is the Beken one: `prep`, `starts [FILE] [--first-instance N]
  [--again] [--check]`, `list [quick | gate [small]]`, `batch [FILE]
  [--first-instance N] [--no-prep]`, `report`, `status`, `found`, `share`,
  `check`. `prep-update` and `list openbeken` come from the suite's tables,
  so the ESP8266 has neither.

This is the smallest step toward the epic's `fault_core.py`: the functions
keep their place, and that phase later moves them without changing callers.

### 3.2 A power cut at a flash write (shared)

- `Instance.cut_at(spec)` on the base Instance (`control cut-at SPEC`), so
  the Beken suite can use it later. No emulator file changes: nothing under
  the paths the image tags hash.
- **Arming** is at a mark of the run (`fault_points`), with N counted from
  there: the event before the write's own (the plan's step before it, or
  the route step's `began` for a plan's first write), N being 1 plus the
  changes the table lists at that address between the two. Before the run
  where the write is the run's first at that address (the staged uploads of
  L2 and X3: the proven way). Where the mark and the write are milliseconds
  apart, the arming is done inside the emulator at the mark
  (`fault_points.ACTIONS` gains `cut-at`, as its power cut inside a short
  write is done there), not from the suite.
- **Which parameter copy** a cut is at depends on the flag as the device has
  it then: read from the instance's flash file at arming, by the route's own
  `esp8266_boot.other_params`.
- **Where it landed, with no clock**: the suite watches the serial log for
  bekensim's `power cut at KIND 0x...` line. Landed: the address is the
  part's, the run's last `phase` event is the part's own (for a write with
  no event of its own, the step begun and not done, and the journal's line
  before the cut the one the table lists before it). Otherwise `MISTIMED`.
  Never fired by the scenario's end: `NOT-FIRED`.
- **After the cut** the supervisor starts the device again 5 s later: every
  write cut is a `deviceoff-5`. The run must convert the device, in this
  run or the person's next (`RECOVERY_RUNS`), as every `deviceoff` scenario,
  unless the part is in a brick window (4.6).
- An armed cut that never fires in its part must not fire in a later step.
  bekensim has no disarm, and adding one would change the image. As read,
  `FlashStore::cut_at` keeps one armed cut and a second call replaces it:
  once the part's step is done the suite arms a `program:` cut at an
  address the table shows no later step writes. To verify in the first
  pass; a cut that fires late all the same is MISTIMED, never a pass.

### 3.3 The revive (shared rule)

- The same staged-upload cut, kept off: `...:L2stage@during:deviceoff-600`
  and `...:W2stage@during:deviceoff-600` (`REVIVE_STEPS = {"L2", "W2"}`).
- Body: once the cut line is seen, `instance.power("off")` (inside the
  supervisor's 5 s). The `Person` switches it off and on when the run asks.
  Not asked within 600 s, or by the run's end: switched on unasked, for the
  runs after.
- Verdict `FAIL-NOT-REVIVED` where the run never asked, or the device was
  converted only by a later run. The rule moves to `fault_verdicts` as one
  function, and the Espressif suite's two lines in `handling_problem` call
  it; the 600 becomes one shared constant. Its existing tests stay.

### 3.4 Starts whose premise is checked

- Pseudo-sources, as the Beken suite has `installer>` and `outdated>`:
  `unprobed>` (a boot.bin the probe has not seen: sector 0's last padding
  byte, 0xFFF, changed from 0xFF to 0x00, refused where 0xFF0-0xFFF is not
  all 0xFF), and the user2 starts of 4.5. The byte change and the user2
  build are functions in `esp8266/flash.py`, not suite code.
- `suite.start_held(instance, sc)`: after the runs, the run's record must
  say the route went as the start means (`tasmota.ROUTE` is `via-lite`;
  `esphome.ROOM`'s route is `user2`; `helper.BOOT`'s plan is `option-a`; the
  way back's `stock_in`). Where it does not, `NOT-FIRED` with the reason in
  the notes. The Beken default returns nothing.

### 3.5 Routes and steps

```
sonoff>tasmota     B2 N1 B4 L1 W1 W2 F4
sonoff>esphome     B2 N1 B4 L1 I1 I2
unprobed>tasmota   L1 W1 W2
unprobed>esphome   L1 I1
tasmota>sonoff     L2 R1 R2
esphome>sonoff     X3 R1 R2
```

- A unit test holds each route's steps to `routes/esp8266`'s `steps_for`
  (less the read-only ones) and the destructive ones to
  `DESTRUCTIVE_STEPS`, so a step added there asks for its scenarios.
- `STILL_STEPS`: read from a fault-free run's `events.jsonl` of each route,
  not guessed. Expected: N1, L1 on an unprobed boot.bin, F4, I2, R2, and W2
  on the direct route.
- No `tasmota>esphome` or `esphome>tasmota` (`MOVE_NOT_BUILT`).
- The user2 routes of 4.5 carry write cuts only.

## 4. A cut at every write

### 4.1 One list per distinct write sequence

A write sequence is one plan as one of the routes' functions makes it, or
one of the writes of finding 3, told apart by what decides its outcome:

    (the plan's name, the link it is written from, the loader in sector 0,
     and for a selecting plan the flag's direction)

Each sequence is cut once, on the first route in the table's order that has
it. So R1's plans are cut from Tasmota and not again from ESPHome, the high
link's plan is cut on `sonoff>tasmota` and not again on `sonoff>esphome`,
and the generator's other faults are not multiplied by parts. A unit test
holds that no sequence is listed twice and that every plan a route step
makes is in the table.

### 4.2 Where the addresses come from

- **The tool's plans**: the suite calls the routes' own makers with the
  pinned images (`images.build(LAYOUTS[kind.layout])`, `tasmota.official`,
  `espressif_images.published_image`, the test flash as the backup) and
  reads `Plan.regions()`. Where a step function builds its plan inline
  today (`helper.move`, `tasmota.step_write`, `esphome.step_write`,
  `sonoff.step_sonoff_back`), the plan's making moves to a function of its
  own that the step and the suite both call, with no change in what is
  written (commit 5).
- **Not the tool's plans**, from the same sources:
  - B2: the slot Sonoff's firmware is not in (`Layout.user2` or
    `esp8266_boot.USER1`), the installer's link's length, `Layout.params`.
  - The helper's pin and every selecting plan: `Layout.params`,
    `esp8266_boot.other_params`.
  - The run's record and the Wi-Fi sectors: `images.RECORD_AT`,
    `helper.wifi_sector_at`.
  - L2 and W2 staging: a new `esp8266_tasmota.upload_span(app_size,
    upload_size)` beside `upload_room`, from the same `UPLOAD_ROUND` and
    `UPLOAD_GAP`. X3: a new `esphome.update_span(flash_size, upload_size)`
    beside `update_room`. To verify: the driver scripts' proven addresses
    (0xE0000 in L2, 0xF0000 in W2 and X3) lie inside the spans; a unit test
    holds that.
  - eboot's copy: from 0x0 to the copied image's end, by the pinned size.
- A multi-sector part is cut at one sector: its middle one, down to a
  sector. The address is never in a scenario's id (it moves with a pinned
  image's size); it goes in the notes (`cut_at: program:0x...`).

### 4.3 The table held to what is really written

`prep` converts a fresh device each way with no fault (it must, for the
saved starts). Each of those runs' journals is then walked against the
table: every erase and program between a step's `began` and `done` must
belong to a part the table lists for that step, in the table's order, and
every part must be seen. One that does not, or a part never written, stops
`prep` (and `starts --check`) naming the change: the table is stale. This
is how the writes of finding 3 are kept complete without being typed from
memory, and how many programs sector 0 takes ("each of its pages") is
known: one cut per program the journal shows covering it.

Not cut, said beside the table: what Tasmota, ESPHome and Sonoff's firmware
save of their own settings once they run (F4, I2, R2 and after). They are
no write of the conversion's, land at no fixed moment, and the timed
`deviceoff` scenarios at those steps cover them.

### 4.4 Cut kinds

| Kind | bekensim | Used for |
|---|---|---|
| `@erased` | `erase:ADDRESS:N` | sector all 0xFF, nothing of the new written: every erase step, and every commit sector |
| `@during` | `program:ADDRESS:N` | first half written: every program |
| before the operation | none | not a cut of its own, see below |

Kinds per part, only where the outcome can differ:

- A sector that decides nothing by itself (body, Wi-Fi sector, settings,
  parameter copy, record, a clear): one cut. `@during`, or `@erased` for an
  erase step. Erased or half written, the same firmware starts.
- A commit sector (a link's or app's first sector, the flag, sector 0):
  `@erased` and `@during`, and for sector 0 one `@during` per program.
- "Before the operation" leaves the sector untouched and everything before
  it whole. After an erase that is `@erased` of that erase. After a program
  that commits nothing it differs from that program's `@during` only by a
  sector that decides nothing. After a commit it is the new firmware about
  to be started: brought as `deviceoff-5` at the restart's own event
  (`user1-restart`, `high-restart`, `user2-restart`, `tasmota-restart`,
  `esphome-restart`, `sonoff-restart`), through `fault_points` as any timed
  cut. About 8 scenarios (`...:L1@high-restart:deviceoff-5`).

### 4.5 Sonoff's firmware in user2: three more starts

The cut table in `docs/espressif-research.md` has rows only a device with
Sonoff's firmware in user2 reaches, and so have the routes: the installer
landing in user1 (B2), the high link's selecting with the flag the other
way, the helper's move into user2 before W1 or I1 on a boot.bin not probed
(`into_user2`), and the one-stage way back (boot.bin last). FlashDumps
publishes the user2 file too, pinned already (`flash.PSA_USER2`).

- `flash.py` gains the user2 build (the user2 file at `Layout.user2`, the
  boot parameter naming user2 through `esp8266_boot.normal`).
- Starts: `sonoff2` and `unprobed2` (built fresh), `tasmota2` (saved: a
  `sonoff2` device converted to Tasmota, with its backup).
- Routes, write cuts only: `sonoff2>tasmota` (B2, L1), `unprobed2>tasmota`
  (W1's move into user2), `tasmota2>sonoff` (R1 in one stage).
  `start_held` checks each premise (`stock_in` is user2; `option-a`).

### 4.6 The table, by step

Ids are `ROUTE:STEP<plan>-<part>@KIND:deviceoff-5`, the part named as its
event names it (`sonoff>tasmota:L1user1_start-parameter_flag@erased:deviceoff-5`).
Counts are from the plans as read; 4.3 settles them.

| Step, start | Sequence | Cuts | Must end |
|---|---|---|---|
| B2, `sonoff` | Sonoff's updater into user2: a body block, the parameter copy, the flag erased, the flag word | 4 | Sonoff's firmware, or the installer; converted |
| B2, `sonoff2` | the same into user1, the flag the other way | 4 | as above |
| L1, `sonoff` | `user1` link from user2: Wi-Fi sector, first sector cleared, body, first sector | 4 | the installer in user2; converted |
| | `user1_start`: parameter copy, flag erased, flag word | 3 | user2 or user1, each whole; converted |
| | `high` link from user1: 4 parts | 4 | the installer in user1; converted |
| | `high_start` (probe): 3 parts | 3 | user1 or the high link; converted |
| | the run's record | 1 | converted |
| L1, `sonoff2` | `high_start`, the flag the other way | 3 | as above |
| W1, `sonoff` | `tasmota` (full) from the high link: 0x1000 cleared, body, settings, 0x1000, the record | 5 | the installer; converted |
| | its sector 0: erased, body, first 8 bytes | 3 | **EXPECTED-BRICK** |
| W1, `unprobed` | `tasmota` (lite) from user2: the same parts | 5 + 3 | converted; **EXPECTED-BRICK** |
| W1, `unprobed2` | `user2` link from user1 and `user2_start`, on boot.bin | 7 | the installer; converted |
| W2, `unprobed` | lite's staging (`stage`) | 1 | lite; converted |
| | eboot's copy of the full build: sector 0 erased, sector 0, 0x1000, the last sector | 4 | **EXPECTED-BRICK** |
| I1, `sonoff` | `esphome` from the high link: parts, then sector 0 | 4 + 3 | converted; **EXPECTED-BRICK** |
| I1, `unprobed` | `esphome` from user2 | 4 + 3 | converted; **EXPECTED-BRICK** |
| L2, `tasmota` | Tasmota's staging (`stage`) | 1 | Tasmota; converted |
| | eboot's copy of the installer: 4 cuts | 4 | **EXPECTED-BRICK** |
| X3, `esphome` | ESPHome's staging (`stage`); eboot's copy | 1 + 4 | ESPHome; **EXPECTED-BRICK** |
| R1, `tasmota` (two stages) | `user2` link from user1 under eboot; `user2_start` | 4 + 3 | the installer under eboot; converted |
| | `boot_bin`: erased, body, first 8 bytes | 3 | **EXPECTED-BRICK** |
| | `sonoff` (the backup) from user2: first sector cleared, a block of each range, first sector | 5 | the installer in user2; converted |
| | `sonoff_start`: parameter copy, flag erased, flag word; the record | 4 | the installer, or Sonoff's firmware whole; converted |
| R1, `tasmota2` (one stage) | `sonoff` and `sonoff_start` from user1 under eboot | 8 | the installer under eboot; converted |
| | `boot_bin` last; the record after it | 3 + 1 | **EXPECTED-BRICK**; Sonoff's firmware |

About 110 write cuts (the three staged-upload cuts among them), about 33
of them in a brick window, and about 8 after-commit cuts (4.4).

**Each row of the research table** has a scenario here; the table gains a
column naming it, and rows for what it lacks today (B2's updater, the
helper's pin, the record, eboot's copy of the installer from ESPHome). A
unit test reads the document: every part of the suite's table is named in
it, and every row names a part.

### 4.7 The brick windows, measured

- `WINDOWS`: the parts no order of writes makes safe: sector 0 from its
  erase to its first 8 bytes (W1, I1, R1's `boot_bin`), and eboot's copy
  from its first erase to its last sector (W2, L2, X3: its command is in
  RTC memory, lost with the power).
- Judged as the Espressif suite judges: converted is `PASS`; not converted,
  the cut landed in a window part, and `suite.bricked(instance)` true, is
  `EXPECTED-BRICK`; not converted and bricked anywhere else is `BRICK`,
  never accepted. `bricked` reads the serial log over the supervisor's next
  boots: nothing starts (no boot.bin or eboot line, no app). The patterns
  are taken from the first window cut of the proof, with a unit test on
  those samples.
- An `EXPECTED-BRICK` scenario ends there: no further runs, as nothing can
  recover it. It is in `fault_verdicts.DONE` already.
- `report` gains a section per window: its writes and bytes from the table
  (for eboot's copy, the sectors of the copied image), each cut's verdict,
  and the verdicts of the write before it and the first after. A window
  part that converted is said there ("in the window, recovered"), to be
  recorded: the window is smaller than the table says. The sizes go into
  the research table.

### 4.8 Lists

- **Full**: every write cut and after-commit cut.
- **`list quick`**: the cuts at commits and window edges only: each flag
  (`@erased`, `@during`), each first sector, each window's first and last
  cut, the three `stage` cuts, the after-commit cuts. About 60. Left for the
  full list: bodies, Wi-Fi sectors, settings, parameter copies, records,
  clears, a window's middle cuts.
- **The gate**: a write cut's scenario has `write` (the part's class:
  `link-body`, `flag`, `sector0`, `copy`, `stage`, ...) and `part` (its own
  name). `fault_gate.NOT_VARIANT` gains `part`: it says where, as `step`
  and `at` do. So `list gate small` takes one cut of each class at each
  step and of each kind, not one of each part: about 35 of its about 90
  (the Beken small gate has 61). The wide gate is `list quick` and a cover
  of the rest by class: about 35 more.

## 5. Scenario families and expected verdicts

Every scenario also gets the shared end judgement (`judged`): names
(BAD-NAME), end-of-run checks with `run_meter_demand` (FAIL-CHECKS), the
screen (FAIL-SCREEN), unexpected errors (FAIL-UNEXPECTED), ESPHome's release
(FAIL-NOT-LATEST; `BUILT_HERE = ("esphome",)`).

| Family | Scenarios | Passes when | Other verdicts |
|---|---|---|---|
| Core, every step of the six routes | `deviceoff-1`, `deviceoff-30`, `outage-5/15/30/120/180` (quick: 5 and 180), `crash-1`, `crash-180`, `ctrlc-once`, at 40% of the step's data or as a still step begins | converted within `RECOVERY_RUNS` runs | NOT-REACHED, NOT-FIRED, FAIL |
| Timing, destructive steps | `deviceoff-1`, `crash-1` at 10% and 90% | as above | as above |
| Double faults, destructive steps | `double-deviceoff-1`, `double-outage-30` | converted; both faults brought | NOT-FIRED |
| Handling and network, destructive steps | the shared `OWN_HANDLING` and `NETWORK` lists, `readdress-new`, `cancel-switch` on `sonoff>` routes | as the Beken suite's | FAIL-STOPPED, FAIL-NOT-STOPPED, FAIL-NO-NOTE, FAIL-NOT-REFUSED, FAIL-DISTURBED, NO-TRAFFIC |
| Write cuts (section 4) | about 110 | converted; or EXPECTED-BRICK in a window | MISTIMED, NOT-FIRED, BRICK |
| After a commit (4.4) | about 8 | converted | NOT-REACHED |
| Revive | `L2stage`, `W2stage` `@during:deviceoff-600` | the run asked for the switch and converted in that run | FAIL-NOT-REVIVED |
| Start premises | every scenario of an `unprobed`, `sonoff2`, `unprobed2`, `tasmota2` route | the record says the route its start means | NOT-FIRED |
| Own network | `N1:ownnet-given`; `I2:fallback-150` if this project's ESP8266 ESPHome raises its own network (to verify) | as the Beken suite's | NOT-FIRED |
| Account and disk | `B2:token-login`, `sonoff>tasmota:B4:diskfull-once` | converted; never on without the whole backup | FAIL-BAD-BACKUP |
| End-of-run check | `fault_points.END_CHECK_ROUTES["esp8266"] = ("sonoff>tasmota", "sonoff>esphome")`, `outage-30`, `outage-120` | the check waits the device out and passes | NOT-REACHED, FAIL-CHECKS |
| Bad image at B2 | `sonoff>tasmota:B2:badimage-once`, `sonoff>esphome:B2:badimage-once` | Sonoff's firmware still running, the run sends the installer again and converts | FAIL |
| Bad image at the installer's writes | `W1`, `I1`, `R1` `badimage-once` | the installer refuses the block, the run sends it again, converted | FAIL |
| Readout | `sonoff>readout:start:none-unattended`, then the kept copy started on the chip it is sealed for (`suite.copy_problem`) | a whole readout kept, Sonoff's firmware working after, the copy starts | FAIL-READOUT, FAIL-NOT-SONOFF |

Not in this change, each with its reason beside the table in the module and
its cell in section 8:

- **Bad image at X3**: ESPHome on an ESP8266 takes a spoilt installer; not a
  scenario the tool can pass. Bytes spoilt in transit are `corrupt-once`.
- **Bad image at L2 and W2**: what Tasmota checks of an upload on an
  ESP8266 is not known. Research first.
- **`badimage-restart`, `stale`, `apply`, `outdated>` routes**: Beken's
  bootloader and record, or an earlier release.
- **`safemode-ten`, `ownbuild-replaced`, `crash-then-elsewhere`**: the
  shared bodies name Beken ports and records.
- **Faults inside a readout, and the boot-choice scenario**:
  fw-liberator-5z2.

## 6. The Sonoff app (fw-liberator-i1t.1, the first commit)

- `check.py`: `APP_SETTING`, `NO_APP` and `app_given` go; `Instance.reset`
  runs `flash` with `AUTOFLASH_ESP8266_EMU_FLASH_DEVICE` alone, the public
  file fetched and checked by its pinned SHA-256; `main` no longer stops for
  a missing file. `flash.py`'s own `--app` option stays (a hand tool's, no
  setting).
- Every sentence that says the S20's app is not published, or names the
  setting, goes: `check.py`'s docstring, `tools/repo/emulator_check.py`'s
  usage, `docs/emulator.md` (the check's command and the ESP8266 known
  gap), `docs/testing.md`, `tools/espressif/emulator/esp8266/README.md`,
  `devices/sonoff-s20/research.md`. The builder greps for the setting's
  name and for "published" to find any left.
- Tests: `test_check.py`'s app cases become "the S20 needs no app given",
  as every other device's.
- The suite inherits that reset. It has no refusal case; the gate's plan
  kept one for this setting, and that sentence goes with it.
- For the session: the issue texts of grh, uab and 5z2 that tell of copying
  the private file are the session's to correct in bw, and i1t.1 is closed
  by this commit.

## 7. The gate and the READY rule

- `GATE = fault_gate.Declared("esp8266", kinds.SONOFF_S20, gate_run)`,
  `gate_run(kind)` giving `((), {})` for the S20 and
  `{DEVICE_SETTING: kind.key}` for another kind. No samples: the family's
  other kinds are the same chip.
- `fault_gate.NOT_GATED` becomes empty in the same commit (the table and
  its test stay, for the next family).
- **The READY rule**, the smallest honest change, in
  `test_every_family_of_kinds_has_a_suite_that_gates_each_of_its_ready_chips_or_a_reason`:
  where a family has ready kinds, nothing changes (the gate's chips are the
  ready chips, every gate device ready). Where it has none, one branch: the
  gate's devices are kinds of that family, from `kinds.EVERY`. No table of
  exceptions and no name in the test: the day any ESP8266 kind is ready the
  old rule holds the family again, and fails until the gate device is a
  ready one. A second test makes that so: with a made-up ready kind of the
  family patched into `kinds.READY`, the rule refuses a gate whose device is
  not ready. A comment at `GATE` and a line in `docs/emulator.md` say the
  S20 is gated in the emulator only, not yet a device the tool converts for
  people.
- The other tests of `test_fault_gate.py`: `DeclaredTests` gains
  `esp8266: SONOFF_S20`; `ListsTests` expects `esp8266-sonoff-s20.txt` and
  four lists; `GateTests.suites()` gains the S20, so the small gate's and
  wide gate's properties are held for the ESP8266's list too.
- Running it: `remote_tree.py` gains the family (`PREP`, `PREP_EMULATORS`,
  the `prep` parser's device check). `record` writes the family's engine
  and image through `suite.DEVICE.family`.

## 8. Coverage: `esp8266` in `suite_coverage.FAMILIES`

`FAMILIES = ("espressif", "beken", "esp8266")`: six cells. No change to the
model: a situation two families of three can have is narrowed to its
command and the third family ruled out in `NOT_IN`.
`fault_coverage.suites()` gains the ESP8266 suite's scenarios. A write cut
is a `deviceoff`, so it adds no situation.

**Every reason that narrows to `espressif` is read again**, since the
narrowing now rules the ESP8266 out without a word. `TASMOTA` ("only the
S60 runs Tasmota") is no longer true and is reworded for the ESP32.

| Situation | ESP8266 conversion | ESP8266 readout |
|---|---|---|
| `badimage-once`, `cancel-continue`, `cancel-new`, `corrupt-once`, `crash`, `ctrlc-apart`, `ctrlc-once`, `deviceoff`, `diskfull-once`, `double-deviceoff`, `double-outage`, `hangup-continue`, `outage`, `pcoff`, `readdress-new`, `second-run`, `sleep`, `token-login`, `weak` | tried | NOT_YET: fw-liberator-5z2 |
| `cancel-switch`, `ctrlc-countdown` | tried | conversion only |
| `ownnet-given` | tried (N1) | NOT_YET: 5z2 |
| `fallback` | tried at I2, or NOT_IN with why (to verify: whether this ESPHome raises its own network) | NOT_YET: 5z2 |
| `none-unattended` | readout only | tried |
| `none-alike`, `none-enough`, `none-first-stage`, `none-many`, `none-mixed` | readout only | NOT_YET: 5z2 |
| `legacy` | NOT_IN: no release has converted an ESP8266, so no earlier run exists to take up | conversion only |
| `ownnet-cut`, `ownnet-dropupload` | NOT_YET (as Beken's) | conversion only |
| `safemode-ten`, `ownbuild-replaced` | NOT_YET: the shared bodies name Beken's ports | conversion only |
| `blips`, `lossy-phase` | widened to `("conversion",)`, Beken ruled out in NOT_IN with today's reason; ESP8266 NOT_YET: its helper writes blocks the same way | - |
| `seven-times` | widened the same way; NOT_YET: Tasmota on an ESP8266 counts power cycles too | - |
| `notemplate-generic` | to verify what F4 sets on an S20: NOT_YET, or the reason reworded | - |
| `recordfail-once` | to verify against L1's `keep_record`: NOT_YET, or the reason reworded | - |
| `bootloop-fallback`, `lostapp-factory`, `lostapp-switched`, `ownnet-restart` | stays `espressif`: Tasmota's safeboot, an ESP32's; reason reworded | - |
| `nohook-cut`, `nohook-run` | stays `espressif`: Berry, an ESP32's | - |
| `badimage-restart` | stays `beken`: no ESP8266 step raises `errors.GoBack` (checked); the reason gains that clause | - |
| `stale-complete`, `stale-running` | stays `beken` if no later ESP8266 helper reads an earlier run's record at `images.RECORD_AT` (to verify; else widened and NOT_YET) | - |

`NOT_YET` has no reason field: each group of ESP8266 cells there gets a
comment naming the issue that fills it, as its entries have today. The
follow-ups are in section 13.

**The attended suite** has no ESP8266 engine
(`tools/espressif/emulator/esp8266/` has no `attended_engine.py`), so none
of its 37 situations can have an ESP8266 cell in this change. Proposed:
`suite_coverage.Suite` gains `no_engine: dict[family, why]`;
`attended_suite.SUITE` names `esp8266` there with the reason and the
follow-up issue; `gaps` leaves that family's cells out; a test fails once
`attended_suite.ENGINES` has the family while `no_engine` still names it,
and where the reason is empty. One reason for the family, not 60 cells
listed one by one. This is the one open question (section 14).

Tests: `test_suite_coverage.py`'s `cells_for()` is six cells; its made-up
suite gains an ESP8266 case; the `no_engine` rule.

## 9. Saved starts

- **Starts**: `STARTS = {"tasmota": "prep", "esphome": "prep", "tasmota2":
  "prep"}`. `prep` converts a fresh device for each and saves it with the
  captures its run left (the backup the way back needs). `sonoff`,
  `sonoff2`, `unprobed`, `unprobed2` are built fresh each scenario.
- **Recipes** (`saved_starts.write_recipe`): the pinned Tasmota version, this
  checkout's ESPHome version, the installer's pin, the Sonoff release
  (`flash.release`), the slot Sonoff's app is in.
- **Wiring**, taken from Beken as it is: `needs()` returns
  `saved_starts.Needs` with the `{start: maker}` table and
  `needed_starts(todo)`; `batch` calls `saved_starts.ensure` before any
  scenario; `starts` calls `saved_starts.starts`. Folders:
  `captures/emulation/esp8266/saved/`, results in `.../esp8266/suite/`.
- **The journal check** (4.3) runs in the makers, on the runs they make
  anyway, and once more for the routes no start needs (`unprobed`,
  `sonoff2`, `unprobed2`), which `prep` converts once for it.
- **One chip for the suite's instances** (finding 11): a setting,
  `AUTOFLASH_ESP8266_EMU_CHIP=N`, read by `esp8266-emu.sh` where it now uses
  the instance number for the chip (`otp_mac`, `flash.py --instance`,
  `--stub-device`); default the instance's own, so the check and hand runs
  are as now. The suite sets one value for all its instances, so a saved
  device is the same chip wherever it starts. Each instance keeps its own
  network, stub and state. Identifiers stay the made-up ones `flash.py`
  makes (12:34:56:ab:cd:ef in every example).

## 10. Size, machines and run time

| List | Scenarios | Emulator-hours |
|---|---|---|
| full | about 700 (580 before; 110 write cuts, 8 after-commit) | about 120 |
| `list quick` | about 570 (510 before; 60 cuts) | about 95 |
| `list gate` (wide) | about 600 | about 100 |
| `list gate small` | about 90 | about 14 |

- A write cut costs about 9 minutes (a conversion to the cut, the restart,
  the rest); a cut on the way back about 10, from its saved start; an
  EXPECTED-BRICK about 5, as it ends at the judgement. So the write cuts
  are about 17 emulator-hours of the 120.
- The one full run (the done-when): about 5 hours on 24 emulators, about 10
  on 12. Plus `prep` once a tree (three saved starts and three journal
  runs, about 45 minutes on 3 emulators) and the Beken small gate twice.
- What keeps it sane: each sequence cut once, not once a route (without
  that, about 190 cuts); one sector of a multi-sector part; one kind where
  the kinds cannot differ; `list quick` with commits and window edges only;
  the gate by class.
- **Rules**: at most one emulator a core on each machine, other sessions'
  included: `docker ps` first, instance numbers clear of theirs,
  `emulator_cap` admits no more than the cores. Shares dealt with
  `fault_suite.py share`. Waits with `tools/repo/wait_until.py`. Each run's
  exit status read on its own. Emulators stopped by exact name when a batch
  ends. Nothing private goes to the machines.
- `RUN_LIMIT` (1500 s) is the Beken suite's. To verify on the first
  via-lite run; it is a suite value if not enough.

## 11. Commits, in order

Each is whole, with its tests, and tested alone in a throwaway detached
worktree.

1. **The S20's emulator copy uses the public app** (i1t.1, section 6).
   `check.py`, its tests, the docs. Tested: unit tests; the ESP8266 check
   (`emulator_check.py sonoff-s20`) with no setting.
2. **The tool's two bad-image hooks on the ESP8266**: B2 serves other bytes
   than the digest names (`--simulate-bad-image B2`, once a run, as
   `espressif_images.as_sent` counts it; `routes/esp8266/stock.py`,
   `tools/ewelink/ota_push.py`); the ESP8266 routes' `Helper` built with
   `as_sent`. Tested: unit tests in `tests/autoflash/`, `tests/ewelink/`.
3. **The fault runner takes a suite; the revive rule shared.** No change in
   behaviour for Beken or Espressif. Tested: every existing test unchanged,
   new ones with a made-up suite; the Beken small gate compared on both
   sides (proof 1).
4. **A power cut at a flash write as a fault point** (3.2, 4.7's shared
   part): `Instance.cut_at`, `fault_points`' `cut-at` action, the landing
   watch, the keep-off, the `bricked` and `window_of` hooks (Beken's say
   nothing), `fault_gate.NOT_VARIANT`'s `part`. Tested: unit tests with a
   made-up suite and a made-up journal and serial log; the Beken lists
   unchanged (`list`, `list gate small` equal before and after).
5. **The ESP8266 routes' plans each made by a function of its own; the
   spans of a staged upload** (4.2): no change in what is written. Tested:
   `tests/autoflash/test_plans.py` and the routes' tests unchanged, new
   ones for `upload_span`, `update_span` and each maker.
6. **The ESP8266 test flash: a boot.bin not probed, Sonoff's firmware in
   user2, one chip for several instances** (`flash.py`, `esp8266-emu.sh`).
   Tested: `test_flash.py`, `test_esp8266_emu_sh.py`; by hand in the proof,
   two instances on one chip, each online at its own stub.
7. **The ESP8266 fault suite, its gate and its coverage**: the module, the
   write table, `GATE`, `NOT_GATED` emptied, the READY rule,
   `END_CHECK_ROUTES`, `remote_tree`, `suite_coverage` and
   `fault_coverage`, the docs (`docs/testing.md` "The ESP8266 fault suite"
   with the other suites' sub-sections; `docs/emulator.md`; the READMEs;
   the research table with its scenarios, window sizes and what the proof
   found; `devices/sonoff-s20/research.md`). What the proof finds is folded
   into this commit before it lands; a bug it finds in the tool is its own
   commit before this one.

## 12. Tests

### Unit tests

- `tests/espressif/emulator/esp8266/test_fault_suite.py` (new): routes match
  `steps_for` and `DESTRUCTIVE_STEPS`; ids unique and stable; the write
  table has every plan each step's makers give, no sequence twice, every
  address inside `Plan.regions()` or its derived span, none typed; kinds
  per part class; the windows are sector 0 and eboot's copy; quick keeps
  commits and window edges; arming marks and N; the journal walk (a made-up
  journal with a write no part lists, a part never written, both refused);
  `bricked` on kept serial samples; `start_held` for each start;
  `reset("unprobed")` changes one byte and refuses a sector 0 with no
  padding; starts and recipes; `GATE`; `list gate` and `list gate small`;
  the usage text names every command; every part is named in
  `docs/espressif-research.md` and every row of its table names a part.
- `tests/beken/emulator/test_fault_suite.py`: the runner with a made-up
  suite; with none, every existing test unchanged; the landing watch gives
  MISTIMED before the part's event and after the next, NOT-FIRED with no
  line; a window part bricked is EXPECTED-BRICK, another bricked is BRICK,
  a window part converted is PASS with its note; the keep-off switches on
  unasked at the limit.
- `tests/repo/test_fault_verdicts.py`: the revive rule.
- `tests/repo/test_fault_points.py`: the `cut-at` action; the ESP8266's
  end-check routes.
- `tests/repo/test_fault_gate.py`: section 7; `part` is no variant.
- `tests/repo/test_suite_coverage.py`, `test_fault_coverage.py`,
  `test_attended_suite.py`: section 8.
- `tests/espressif/test_esp8266_tasmota.py`, the routes' tests: the spans
  agree with `upload_room`, `update_room`; each plan maker gives the plan
  its step gave before.
- `tests/espressif/emulator/esp8266/test_flash.py`,
  `test_esp8266_emu_sh.py`, `test_check.py`: `unprobed`, user2, the chip
  setting, the app setting gone.
- `tests/autoflash/`, `tests/ewelink/`: the two bad-image hooks.
- `tests/repo/test_remote_tree.py`: the ESP8266 `prep` command.

### Emulator proof

1. **Beken unchanged**: the Beken small gate on main and on the branch, the
   same number of emulators, compared with `fault_compare.py`.
2. **The ESP8266 check**, on the public app, after commits 1, 3 and 6.
3. **`prep`**: the saved starts made and the journal walk passing for each
   route. The table is corrected from what it names until it does.
4. **First pass, one of each family and of each write class** (about 45
   scenarios): one core scenario a route, a cut of each class and kind, one
   cut in each window and the cut before it, both revives, one of each
   start, one double, one end-check, both bad images, the readout. Wrong
   tables, late arming and the `bricked` patterns show here.
5. **The full list in one run** (the done-when), then `report` with the
   window sizes, and `status`.
6. **The gate lists**: `fault_gate.py lists DIR` and `--small` name the
   S20's, and `list gate small` run once.

### Each new kind of check shown to fail

Each in a throwaway worktree with one deliberate break, never committed, one
scenario each unless said:

| Check | Break | Must give |
|---|---|---|
| Cut landing | the part's address moved to one nothing writes | NOT-FIRED |
| Cut landing | the cut armed for a part of an earlier step | MISTIMED |
| The table against the journal | a part taken out of the table | `prep` stops, naming the write |
| The table against the journal | a part added that nothing writes | `prep` stops, naming the part |
| Brick window | sector 0 taken out of `WINDOWS` | BRICK |
| Brick window's edge | the cut before a window (0x1000 half written) | PASS: shown once, unbroken, beside the window's EXPECTED-BRICK |
| `bricked` | its patterns emptied | FAIL, not EXPECTED-BRICK |
| Revive | the tool's `Taker.restart` made to ask nobody | FAIL-NOT-REVIVED |
| Start premise | `unprobed` made to change nothing; the user2 build made to write user1 | NOT-FIRED |
| Bad image at B2 | the hook made to serve the good file | FAIL (`sent_again` false) |
| Bad image at a write | the hook made to send the good block | FAIL |
| Kept copy | shown for 83f360b1c; once more through this suite's readout scenario with the seal broken | FAIL-READOUT |
| Gate | the `esp8266` entry put back in `NOT_GATED`; a made-up ready ESP8266 kind | the unit tests fail |
| Coverage | an ESP8266 NOT_YET cell taken out; the research table's row taken out | the unit tests fail |

## 13. Risks

- **Arming comes too late** for a write that follows its mark at once (a
  flag after a parameter copy). Never a false pass: NOT-FIRED or MISTIMED.
  Answers, in order: arm inside the emulator at the mark (3.2); arm one
  mark earlier with N from the table.
- **Counting N at the parameter sectors is not exact**: the SDK saves its
  own settings in the same three sectors, when it likes. Arming at the
  event just before keeps the count short; a cut that lands on the SDK's
  write and not the plan's is MISTIMED by the journal line before it.
- **The journal walk is too strict**: a run that sends a block twice, or a
  firmware's settings save inside a step, is not in the table. The walk
  takes a repeat of the part it is in and the settings sectors of 4.3 as
  known; anything else stops `prep`, which is the point.
- **`bricked` on bekensim**: what the serial log shows with sector 0 erased
  is not known until the first window cut (the ROM's loader, patch 0006).
  If nothing at all is printed, the judgement is "no line of any loader or
  app over three boots".
- **A window part that recovers** is a PASS with a note, as the Espressif
  suite's; it is a finding for the research table, not a failure.
- **The user2 starts** rest on a flash built with the user2 file and the
  parameter naming user2, never run yet. Shown early (proof 3). If Sonoff's
  firmware will not start so, the three user2 routes (about 30 cuts) leave
  this change for an issue of their own, their research rows named there.
- **The refactor moves a Beken verdict.** Kept small by defaulting to the
  Beken module and by the unit tests passing unchanged; shown by the small
  gate on both sides.
- **One chip for all instances** has a side effect not seen in the code.
  Shown early: two instances on one chip number, each online at its stub.
- **B2's refused digest is unproven** (error 0x199, no slot switch, read
  from the binary). The scenario settles it; another behaviour is a finding
  and possibly a tool change.
- **The TLS handshake margin** (`FAIL-HANDSHAKE-SLOW`) is the Beken
  firmware's 20 s. The ESP8266 suite notes the handshakes and gives no
  verdict on them, saying why, as the Espressif suite does.
- **`STILL_STEPS` guessed wrong** gives NOT-REACHED, which the first pass
  shows.
- **Size**: about 120 emulator-hours on shared machines for the done-when
  run, and a small gate half as large again as Beken's.

## 14. For the session and the maintainer

Follow-up issues the session files or links (none is built here): the
attended suite's ESP8266 engine; bad images at L2 and W2 (what Tasmota
checks); `blips` and `lossy-phase`, `seven-times`, `safemode-ten`,
`ownbuild-replaced`, `ownnet-cut` and `ownnet-dropupload` on the ESP8266;
readout faults stay fw-liberator-5z2.

One question for the maintainer:

- **The attended suite's ESP8266 cells.** It has no ESP8266 engine, so no
  attended situation can be tried there in this change. Recommended: one
  stated reason for the family (`no_engine`, section 8), a test that fails
  when an engine appears while the reason stands, and a follow-up issue for
  the engine. The alternative is building the attended engine inside this
  change, which is a second piece of work as large as the first.

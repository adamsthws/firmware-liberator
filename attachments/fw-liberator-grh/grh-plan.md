# Plan: fw-liberator-grh - the ESP8266 fault suite on the shared machinery, counted by the gate

Third round, revised for the maintainer's decisions of 2026-12-09: a cut at
every write now, fw-liberator-i1t.1 as the first commit, the S20 as the gate
device though not ready, `esp8266` in `suite_coverage.FAMILIES`, and **the
attended suite's ESP8266 engine built in this change** (section 9): each of
the 37 attended situations has an ESP8266 cell, or its own reason.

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
- **The attended engine** (section 9): the Beken engine's running of a
  scenario becomes one engine for a device on bekensim, which the S61's and
  the ESP8266's engines each give their emulator; 44 S20 scenarios; 33 of the
  37 situations tried on the ESP8266, 4 not, each for its own reason.
- `suite_coverage.FAMILIES` gains `esp8266` in the last commit, with the
  attended engine: every situation of both suites has an ESP8266 cell or a
  reason (sections 8 and 9).
- Size: about 700 fault scenarios in the full list, about 570 in
  `list quick`, about 90 in `list gate small`, and 44 attended scenarios;
  the done-when runs about 127 emulator-hours (section 11).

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
    (`sonoff.seal_refusal`). Section 10 fixes this.
12. **Bad images**: B2 applies (Sonoff's updater checks the digest) but the
    tool has no hook; the installer's writes (W1, I1, R1) apply but the
    ESP8266 routes build their `Helper` without `as_sent`; X3 does not
    apply (ESPHome takes a spoilt installer); L2 and W2 are unproven
    (fw-liberator-tem).
13. **Only Tasmota has a restart to ask for** (`resend.Taker.restart`), so
    the revive is at L2 and W2.
14. **The ESP8266 emulator's computer, API and switches are the Beken
    emulator's**: `esp8266-emu.sh computer` runs the same `computer.sh` in
    the same image, set up by the same `emulated_computer`
    (`tools/repo/emulator-room.sh`: the API beside the device, the power and
    router switches, the station's joins, the report's hold). So an attended
    run is started the same way on both (section 9).
15. **What the ESP8266 emulator's script lacks beside the Beken one's**: its
    `device` does not take the account's other devices
    (`AUTOFLASH_EMU_STUB_OTHERS`), though its stub reads the same
    `stub-others.json` (`tools/repo/device-net.sh`); and it returns as the
    device starts, not once it is in the account.
16. **The attended suite holds its engines to `suite_coverage.FAMILIES`**
    (`test_attended_suite.py`: the two sets equal), so the family joins the
    coverage and gets its engine in one commit.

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
  ESP8266 is not known: fw-liberator-tem.
- **`blips`, `lossy-phase`, `seven-times`, `safemode-ten`,
  `ownbuild-replaced`, `ownnet-cut`, `ownnet-dropupload`**:
  fw-liberator-yvi.
- **`badimage-restart`, `stale`, `apply`, `outdated>` routes,
  `crash-then-elsewhere`**: Beken's bootloader and record, or an earlier
  release.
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
is a `deviceoff`, so it adds no situation. This section is the fault
suites' cells; the attended suite's are in section 9. Both land in the last
commit (finding 16).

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
| `badimage-once` at L2 and W2 | the situation is tried (B2, W1, I1, R1); these two steps are fw-liberator-tem's, said beside the table | - |
| `ownnet-cut`, `ownnet-dropupload` | NOT_YET: fw-liberator-yvi | conversion only |
| `safemode-ten`, `ownbuild-replaced` | NOT_YET: fw-liberator-yvi | conversion only |
| `blips`, `lossy-phase` | widened to `("conversion",)`, Beken ruled out in NOT_IN with today's reason; ESP8266 NOT_YET: fw-liberator-yvi | - |
| `seven-times` | widened the same way; NOT_YET: fw-liberator-yvi | - |
| `notemplate-generic` | to verify what F4 sets on an S20: NOT_YET, or the reason reworded | - |
| `recordfail-once` | to verify against L1's `keep_record`: NOT_YET, or the reason reworded | - |
| `bootloop-fallback`, `lostapp-factory`, `lostapp-switched`, `ownnet-restart` | stays `espressif`: Tasmota's safeboot, an ESP32's; reason reworded | - |
| `nohook-cut`, `nohook-run` | stays `espressif`: Berry, an ESP32's | - |
| `badimage-restart` | stays `beken`: no ESP8266 step raises `errors.GoBack` (checked); the reason gains that clause | - |
| `stale-complete`, `stale-running` | stays `beken` if no later ESP8266 helper reads an earlier run's record at `images.RECORD_AT` (to verify; else widened and NOT_YET) | - |

`NOT_YET` has no reason field: each group of ESP8266 cells there gets a
comment naming the issue that fills it (fw-liberator-5z2, fw-liberator-yvi),
as its entries have today.

Tests: `test_suite_coverage.py`'s `cells_for()` is six cells; its made-up
suite gains an ESP8266 case.

## 9. The attended engine

The attended suite (`tools/repo/attended_suite.py`) is one harness and an
engine a family. The harness owns the scenarios' format, the answers, the
judging and the batch; an engine owns how its emulator starts a device and
runs the tool on it. The ESP8266 gets the third engine, as thin as the
emulators allow: finding 14 says the ESP8266 emulator's computer, API and
switches are the Beken emulator's own.

### 9.1 One engine for a device on bekensim (commit 8)

`tools/repo/attended_bekensim.py`: the Beken engine's `run`, `run_again`,
`computer`, `stop`, `state`, `device`, `product` and `saved_start`, moved
there as they are, with what names the emulator made a parameter. It
imports `attended_common` alone, as an engine does.

- An engine is made of: the family's fault suite (for its `Instance`:
  the script's command, the containers' stem, the state folder, the lease;
  its `STATS_DEVICE`; its `saved()`), and three functions of the family's
  own: `fresh` (a new device started), `up` (the device waited for) and
  `prepare` (its `prep` actions).
- What is then the same for both, in one place:
  - a saved start: the emulator stopped, its state cleared, the saved
    device copied in, `device` started;
  - the tool run on the computer on the device's Wi-Fi:
    `SCRIPT --instance N [--no-api] computer tools/repo/unattended_run.py
    --size ... --timeout ... --attended --answers ... --save ...
    [--command readout] -- [--new] ARGS`, the answers copied into the
    state's `work/captures/`;
  - `again`: no `--new`, the device as the run left it, the API beside it
    removed first only where `api_enough` differs;
  - the device and its API stopped by name (`STEM-N`, `STEM-N-api`), after
    a run with no `again`, after the `again`, and where a `prep` fails;
  - `API_KEPT_BETWEEN_RUNS = True`, `NEEDS_DEVICE = False`.
- `tools/beken/emulator/attended_engine.py` keeps what is an S61's: its
  scenarios' folder, `OWN_KEYS` (`home_wifi`), `KEY_VARIABLES`, `PREPS`
  and `prepare` (`openbeken password`), its `fresh` (`beken-emu.sh --fresh
  device`, which returns once the device is in the account) and its `up`
  (the stub's CA made and a lease, asked only of a saved start or before a
  `prep`, as now). The names the harness asks of an engine stay the
  module's own, bound from the engine it makes, so `ENGINES` still holds
  modules and `test_every_engine_offers_what_the_harness_asks_of_one`
  holds as it is.
- No change in what an S61's scenario runs: the same commands, in the same
  order.

### 9.2 The ESP8266 engine: what is its own (commit 9)

`tools/espressif/emulator/esp8266/attended_engine.py`, its scenarios in
`tools/espressif/emulator/esp8266/attended/`, registered as `"esp8266"` in
`ENGINES`. About 80 lines, all of them one of these:

| Its own | Why it differs from the S61's |
|---|---|
| `fresh`: the instance's test flash built (`esp8266-emu.sh flash`), the device's Sonoff release offered at its stub (`check.offer`), then `device` | an S61 starts from one published dump; an ESP8266 test flash is built for its instance's chip, and its stub must offer the firmware the tool asks eWeLink for. This is the fault suite's `Instance.reset("sonoff")`, called, not copied |
| `up`: always waited for, on Sonoff's firmware until it is online at its stub (`Instance.online`), on Tasmota or ESPHome until it answers (`Instance.ready`) | `esp8266-emu.sh device` returns as the device starts (finding 15) |
| the suite's one chip (section 10) on every instance it starts | a saved device's backup is sealed for its chip; the fault suite sets it, and the engine starts its devices through that suite's `Instance`, so it is set once |
| `start: "tasmota-nobackup"`: the saved `tasmota` with the backup of its Sonoff firmware taken out of the copy | the two `back-to-sonoff-refused` scenarios need a device with no backup on the computer; the Espressif suite saves such a start, and here it is derived from the saved one at no run's cost. A test copy's backup, never an original |
| `PREPS`: `tasmota password` (Tasmota's `WebPassword` set at the device's lease, then seen refusing without it, as the S61's `openbeken password` is) | an S20 runs Tasmota; see 9.3 for the action's name |
| `OWN_KEYS`: none | its home Wi-Fi's name is in its test flash (`public_dump.HOME_WIFI`), not a setting |
| `device()`: the ESP8266 suite's `STATS_DEVICE` (the S20) | - |

Not its own, though it looks so: the Wi-Fi name and password a scenario
types are the scenario's answers (the emulator's made-up home Wi-Fi), held
to `public_dump.HOME_WIFI` by a unit test.

### 9.3 What changes outside the engine

- **`esp8266-emu.sh device` takes `AUTOFLASH_EMU_STUB_OTHERS`**:
  `beken-emu.sh`'s `stub_others` moves to `tools/repo/emulator-room.sh`
  and both scripts call it. Needed by the readouts of every device and of
  one chosen from the account. Neither file is among those an image's tag
  hashes.
- **A `prep` two families do.** `attended_suite.prep_actions` refuses one
  claimed by two engines; `tasmota password` is now an S60's and an S20's.
  The rule becomes: a `prep` is its engines' alone, refused where every
  family claims it (then it is no engine's own), each engine saying why
  the families without it have none ("no Beken device runs Tasmota"). The
  same for `OWN_KEYS`, through the one function both use (`_each_ones`).
  The Espressif engine's reasons that say "only an S60 runs Tasmota" are
  reworded.
- **Where an engine is.** The test holds an engine to
  `tools.<family>.emulator.attended_engine`; the ESP8266's emulator is
  `tools/espressif/emulator/esp8266/`. The rule becomes: an engine is the
  `attended_engine` beside its family's fault suite (the module whose
  `GATE` names the family), which holds for all three.
- **The harness's words**: "both families", "an S60's or an S61's" in
  `attended_suite.py`'s docstring, `--device`'s help and
  `docs/testing.md` become three. `run_environment`, `readout_verdicts`,
  `stage_of`, `run_all` and the stats take a family by name already
  (`routes.FAMILIES`, `emulator_instances.PREFIX`,
  `fault_verdicts.readout_problems` each have `esp8266`): no change, to be
  confirmed by the first run.
- **`attended_suite.SUITE` gains a `not_yet`** (it has none today), for
  the one cell of 9.4 that waits on the tool.

### 9.4 The 37 situations on the ESP8266

33 are tried, 4 are not. C is the conversion cell, R the readout cell; a
dash is a cell the situation never has (its `NOT_EVERYWHERE` command).

| Situation | ESP8266 | The S20's scenario, and how it runs |
|---|---|---|
| `accepted` | R | every readout sent to the API beside the emulator |
| `address-typed` | C | `s20-address-typed`: from the saved `tasmota`, told it is on Sonoff's firmware, an address typed twice, quit |
| `answer-retyped` | C, R | `s20-address-typed`, `s20-declined-at-go-ahead`, `s20-tasmota-password-to-sonoff`; `s20-readout-every-device-chosen`, `s20-readout-stray-keys` |
| `back-to-sonoff` | C | `s20-tasmota-password-to-sonoff` (L2, R1, R2), `s20-stopped-then-carried-on`, the two refused ones |
| `back-to-sonoff-refused` | C | `s20-no-identity-nothing-written` (`--simulate-no-identity`), `s20-sonoff-unavailable-nothing-written` (`--simulate-no-sonoff-firmware`), both from `tasmota-nobackup`: stopped before anything is written. **Widened**: today's reason says the two switches act on the S60's route alone, but the ESP8266 routes read both |
| `chosen-from-the-account` | R | `s20-readout-one-device-chosen`, `s20-readout-every-device-chosen` (`account`) |
| `ctrl-c-at-report`, `ctrl-c-twice-at-report` | C, R | from the saved `esphome` back to Sonoff's firmware (X3, R1, R2), `hold_report`; and a readout |
| `ctrl-c-carried-on` | C, R | Ctrl-C as R1 writes, carried on at the countdown; and in a readout |
| `declined-at-go-ahead` | C, R | `s20-declined-at-go-ahead`, `s20-readout-declined` |
| `device-password` | C | `s20-tasmota-password-to-sonoff`: `prep` `tasmota password`, typed wrongly first |
| `device-switched-off` | C, R | `s20-device-off-and-on`: off as W1 writes Tasmota, on when the run asks; `s20-readout-device-off-and-on` |
| `every-device` | R | `s20-readout-every-device` (`--all`), `-chosen` |
| `failed-then-tried-again` | C, R | `s20-esphome-failed-then-tried-again` (`--simulate-bad-image I1:9`, the hook of commit 2); `s20-readout-not-sent-read-again` |
| `from-converted` | C, R | every scenario from `tasmota` or `esphome`; `s20-readout-of-converted` |
| `from-sonoff` | C, R | `s20-to-tasmota`, `s20-to-tasmota-by-lite` (start `unprobed`, the via-lite route's screen), the ESPHome ones; the readouts |
| `helper-page` | C, R | `s20-to-esphome-wifi-on-its-page`: the router off as the backup begins, the installer's own network joined, its page filled in; `s20-readout-wifi-on-its-page` (an ESP8266 is read out through the helper, so it has the page; only the S61's readout has none) |
| `home-wifi-changed`, `own-network` | C | `s20-to-esphome-own-network`: `router: "on NEW-PASSWORD"` as I2 begins, ESPHome's own network joined, the new details given. **Widened**: today's reason says only the Beken emulator's router can change the password; the ESP8266's is the same router. The Espressif cell goes to `NOT_IN` with that reason |
| `own-network-joined-early` | C | `s20-to-esphome-joined-early`, as the S61's |
| `image-refused` | C | `s20-esphome-failed-then-tried-again` |
| `kept-as-it-is` | C | `s20-tasmota-as-it-is-then-another`. **Widened**: an S20 runs Tasmota, and the choice is every family's (`routes.settle_route`). The Beken cell goes to `NOT_IN`: no Beken device runs Tasmota |
| `narrow-window` | C, R | `s20-device-off-and-on`, `s20-stray-keys` (80 wide); `s20-readout-stray-keys` |
| `not-needed` | R | `s20-readout-then-not-needed` (`api_enough`) |
| `not-sent` | R | `s20-readout-not-sent`, `-read-again` (`api_down`) |
| `own-offer-first` | R | `s20-readout-after-own-offer` (`api_links`: the stub's offer of the S20's release, fetched from the stub's plain port) |
| `short-window` | C, R | `s20-short-window`, `s20-readout-short-window` |
| `stopped-at-question-closed`, `-ctrl-c`, `-term` | C, R | three and three, as the others' |
| `stopped-then-run-again` | C, R | `s20-stopped-then-carried-on`: Ctrl-C as L2 uploads the installer, `q` at the countdown, the `again` offered it back and carried on; `s20-readout-stopped-then-run-again` |
| `stray-keys` | C, R | `s20-stray-keys`, `s20-readout-stray-keys` |
| `what-next-another` | C, R | `s20-tasmota-as-it-is-then-another`, `s20-readout-what-next-another` |
| `repartitioned` | **not**: stays `("conversion", "espressif")` | Tasmota's Partition Wizard resizes an ESP32's partition table; an ESP8266 has no table to resize. Reason reworded (it says "only an S60 runs Tasmota") |
| `sudo-asked-again` | **not**: stays `("espressif",)` | the ESP8266 emulator's computer is the Beken emulator's image, which has no sudo. Reason reworded to name both |
| `wifi-typed` | **not**: stays `("conversion", "espressif")` | the situation is the Wi-Fi typed in place of read off the device; `context.wifi` reads it off an ESP32 alone, so an ESP8266's, as an S61's, is typed in every run and `--wifi` changes nothing. Reason reworded to name both |
| `update` | **not yet**: C in `NOT_YET` | the tool has no update for an ESP8266 device: `routes/esp8266` has no `"outdated"` source and no update steps. Not the suite's to fill until the tool has it (section 15) |

**One situation more, the ESP8266's alone**: `move-not-built`,
`("conversion", "esp8266")`: `s20-move-not-built`, from the saved
`tasmota`, ESPHome chosen, stopped at M0 with nothing written and the way
round said. No suite tries it today, and it is what a person with a
converted S20 meets first. 38 situations then.

**Reasons held to the code.** Each reason above that rests on a fact of
the code has a unit test of that fact, so the reason cannot outlive it:
`"outdated"` is not in the ESP8266's `SOURCES`; `context.wifi` reads the
details off the `espressif` family alone; the bekensim image installs no
sudo; the ESP8266's `sonoff.py` reads both simulate switches.

Also reworded, as it names two emulators: `address-typed`'s reason ("which
neither emulator can arrange").

### 9.5 The scenarios

44, named `s20-...` as the S61's are `s61-...`:

- 23 conversions: `to-tasmota`, `to-tasmota-by-lite`,
  `to-esphome-wifi-on-its-page`, `to-esphome-own-network`,
  `to-esphome-joined-early`, `esphome-failed-then-tried-again`,
  `device-off-and-on`, `declined-at-go-ahead`, `stray-keys`,
  `short-window`, `stopped-at-question-closed`, `-ctrl-c`, `-term`,
  `ctrl-c-at-report`, `ctrl-c-carried-on`, `ctrl-c-twice-at-report`,
  `stopped-then-carried-on`, `tasmota-password-to-sonoff`,
  `no-identity-nothing-written`, `sonoff-unavailable-nothing-written`,
  `address-typed`, `tasmota-as-it-is-then-another`, `move-not-built`.
- 21 readouts, the Espressif engine's 22 less `readout-sudo-forgets`:
  `readout-after-own-offer`, `-ctrl-c-at-report`,
  `-ctrl-c-carried-on`, `-ctrl-c-twice-at-report`, `-declined`,
  `-device-off-and-on`, `-every-device`, `-every-device-chosen`,
  `-not-sent`, `-not-sent-read-again`, `-of-converted`,
  `-one-device-chosen`, `-short-window`, `-stopped-at-question-closed`,
  `-ctrl-c`, `-term`, `-stopped-then-run-again`, `-stray-keys`,
  `-then-not-needed`, `-what-next-another`, `-wifi-on-its-page`.
- Each is the S60's or S61's scenario of that name, with the S20's stages
  named by step (`{stage:W1}`), its firmware choices as an ESP8266's menu
  numbers them, and its starts `fresh`, `unprobed`, `tasmota`, `esphome` or
  `tasmota-nobackup`. Between Tasmota and ESPHome no move is built, so what
  the S60's scenarios do on a move from Tasmota to ESPHome is done here on
  the way back to Sonoff's firmware.
- Written from the code, corrected from the first runs (proof 8): what an
  attended S20 run asks, where, was never recorded.

### 9.6 What it rests on, to verify in the first runs

- The Wi-Fi details are asked wherever an ESP8266 step needs them
  (`ctx.wifi`: seen in the way back's L2, X3 and R1; the routes from
  Sonoff's firmware write them into ESPHome at I1 and set them at F4), as
  nothing gives them in advance to an attended run.
- L2's upload carries Tasmota's web password once it is typed.
- The helper's own page on an ESP8266 has the form `page_form.fill` fills
  in, at `setup_network.SETUP_HOST`.
- This project's ESPHome on the emulated ESP8266 raises its own network
  with the home Wi-Fi's password changed (`ap:` and `captive_portal:` are
  in the shared ESPHome config; Tasmota lite's and the helper's own
  networks are seen on bekensim, ESPHome's not yet).
- The API beside the emulator takes an ESP8266 readout, and an offer's
  links for the S20's release.
- What `Tasmota, as it is` does on a device with no meter.

## 10. Saved starts

- **Starts**: `STARTS = {"tasmota": "prep", "esphome": "prep", "tasmota2":
  "prep"}`. `prep` converts a fresh device for each and saves it with the
  captures its run left (the backup the way back needs). `sonoff`,
  `sonoff2`, `unprobed`, `unprobed2` are built fresh each scenario. The
  attended scenarios start from `tasmota` and `esphome` too (section 9), so
  they need this suite's `prep` on the machine first, as an S61's need the
  Beken suite's.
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

## 11. Size, machines and run time

| List | Scenarios | Emulator-hours |
|---|---|---|
| fault suite, full | about 700 (110 write cuts, 8 after-commit) | about 120 |
| fault suite, `list quick` | about 570 (60 cuts) | about 95 |
| fault suite, `list gate` (wide) | about 600 | about 100 |
| fault suite, `list gate small` | about 90 | about 14 |
| attended, the S20's | 44 | about 7 |
| **the done-when runs** (fault full, attended once) | **about 745** | **about 127** |

- A write cut costs about 9 minutes (a conversion to the cut, the restart,
  the rest); a cut on the way back about 10, from its saved start; an
  EXPECTED-BRICK about 5, as it ends at the judgement. So the write cuts
  are about 17 emulator-hours of the 120.
- The one full run (the done-when): about 5 hours on 24 emulators, about 10
  on 12. Plus `prep` once a tree (three saved starts and three journal
  runs, about 45 minutes on 3 emulators) and the Beken small gate twice.
- The attended scenarios: a conversion about 12 minutes, a readout about 8,
  the ones that stop at a question or before anything is written 2 to 5, the
  own-network ones up to 25: about 7 emulator-hours, a little over an hour
  on 6 emulators, bounded below by the longest scenario. Beside them the
  S61's 48 attended scenarios once on the branch (the engine they run
  through is the shared one after commit 8; their time is
  `scenario_times`'), and about 10 runs for the breaks of section 13.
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

## 12. Commits, in order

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
7. **The ESP8266 fault suite and its gate**: the module, the write table,
   `GATE`, `NOT_GATED` emptied, the READY rule, `END_CHECK_ROUTES`,
   `remote_tree`, the docs (`docs/testing.md` "The ESP8266 fault suite"
   with the other suites' sub-sections; `docs/emulator.md`; the READMEs;
   the research table with its scenarios, window sizes and what the proof
   found; `devices/sonoff-s20/research.md`). Not yet in
   `suite_coverage`: that takes the family's attended engine in the same
   commit (finding 16), so it is commit 9. What the proof finds is folded
   into this commit before it lands; a bug it finds in the tool is its own
   commit before this one.
8. **The attended suite's engine for a device on bekensim, shared** (9.1):
   `tools/repo/attended_bekensim.py`, and the Beken engine made of it. No
   change in what an S61's scenario runs. Tested: the Beken engine's tests
   unchanged where they test what it does, new ones for the shared engine
   with a made-up emulator; the S61's attended scenarios once on the branch
   (proof 7).
9. **The ESP8266 attended engine, its scenarios, and `esp8266` in the
   suites' coverage** (9.2 to 9.6, section 8): the engine and its 44
   scenarios, `ENGINES`, `esp8266-emu.sh device` taking the account's other
   devices, the `prep` two families do, `suite_coverage.FAMILIES`, both
   suites' cells and reworded reasons, `fault_coverage.suites()`, the docs
   ("Attended runs" in `docs/testing.md`: three engines, where the
   ESP8266's is, what its scenarios start from; `docs/emulator.md`; the
   ESP8266 emulator's README). Tested: unit tests; the 44 scenarios in one
   run (proof 8). A bug in the tool an attended run finds is its own commit
   before this one.

## 13. Tests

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
- `tests/repo/test_suite_coverage.py`, `test_fault_coverage.py`: section 8.
- `tests/repo/test_attended_bekensim.py` (new): the shared engine with a
  made-up emulator: a fresh start, a saved one, a derived one; the run's
  environment reaches the device's start and the computer's; the device
  waited for before the tool runs, and the run not started (125) where it
  never comes up or a `prep` cannot be done; `again` on the device as left,
  the API started again only where `api_enough` differs; the emulator
  stopped after, whatever happened.
- `tests/beken/emulator/test_attended_engine.py`: unchanged where it holds
  what an S61's run does; the commands it expects are the same.
- `tests/espressif/emulator/esp8266/test_attended_engine.py` (new): the
  fresh start builds the instance's flash and offers the release before the
  device starts; `tasmota-nobackup` is the saved `tasmota` less its backup,
  and refused where no backup was there to take out; the `tasmota password`
  prep; the suite's one chip set on every instance; the Wi-Fi the scenarios
  type is `public_dump.HOME_WIFI`.
- `tests/repo/test_attended_suite.py`: three engines, each beside its
  family's fault suite; a `prep` two families do is theirs alone and a
  third family's scenario naming it is refused; the scenario files' own
  tests run over the S20's as over the others' (they loop over `ENGINES`:
  keys, answers the tool can ask, stages by step); the cells of section 9.4
  and one test for each reason that rests on the code (9.4).
- `tests/espressif/emulator/esp8266/test_esp8266_emu_sh.py`: `device` takes
  `AUTOFLASH_EMU_STUB_OTHERS`, and clears an earlier start's.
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
7. **The S61's attended scenarios unchanged** (after commit 8): all 48 once
   on the branch, each PASS, or its verdict the one main gives.
8. **The S20's attended scenarios**: first one of each kind of start and
   answer (a fresh conversion, a way back from each saved start, a readout,
   the page, the own network, the account's devices: about 8), from which
   the scenarios' answers and expected lines are corrected; then all 44 in
   one run, each PASS (the done-when's attended part).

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
| Attended: the device waited for | the engine's wait made to return at once | HARNESS or FAIL-RESULT on a fresh scenario (the tool finds no device online), never PASS |
| Attended: the `tasmota password` prep | the prep made to set nothing | the prep fails (it must see Tasmota refuse without the password): exit 125, no run |
| Attended: the password typed | the prep left out of the scenario | FAIL-UNUSED (the password never asked for) |
| Attended: `tasmota-nobackup` | the backup left in | FAIL-RESULT (the run goes on to write) |
| Attended: the account's other devices | `esp8266-emu.sh device` made not to copy them | FAIL-UNUSED on the every-device scenario (no menu of devices) |
| Attended: the own network | the router's password left unchanged | FAIL-UNUSED (never asked to join) |
| Attended: the image refused | the `as_sent` hook of commit 2 taken out | FAIL-UNUSED (no "What next" to try again from) |
| Attended coverage | an S20 scenario's `covers` emptied; `"outdated"` added to the ESP8266's `SOURCES` | the unit tests fail, naming the cell or the reason |

## 14. Risks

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
  this change for an issue of their own, their research rows named there
  (approved by the maintainer).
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
- **Size**: about 127 emulator-hours on shared machines for the done-when
  runs, and a small gate half as large again as Beken's.
- **An attended run asks what was never seen asked on an ESP8266.** No
  attended run of an S20 exists, so the scenarios' answers are written from
  the code and corrected from the first runs (proof 8): a question with no
  answer is FAIL-UNANSWERED, an answer never asked for FAIL-UNUSED, so a
  wrong guess cannot pass.
- **ESPHome's own network on the emulated ESP8266** is not seen yet
  (Tasmota lite's and the helper's are). If bekensim does not carry it, the
  three own-network cells go to NOT_YET with an issue for the emulator, and
  their two scenarios leave this change.
- **The attended readouts meet what fw-liberator-5z2 is for** (a readout
  stopped or cut part way on an ESP8266, the boot choice). A small bug is
  its own commit; one that is 5z2's work moves that scenario's cell to
  NOT_YET naming 5z2, said to the session.
- **`Tasmota, as it is` on an S20** has no meter to check; what the run
  then does and reports is not read through. If it is wrong, that is a bug
  in the tool, fixed in its own commit, or an issue where it is not small.
- **The Beken engine's refactor changes an S61's run.** Kept small: the
  shared engine is the Beken engine's code with its emulator's script,
  names and start as parameters; shown by its tests and proof 7.

## 15. For the session and the maintainer

Follow-up issues, none built here:

- **fw-liberator-tem**: bad images at L2 and W2.
- **fw-liberator-yvi**: `blips`, `lossy-phase`, `seven-times`,
  `safemode-ten`, `ownbuild-replaced`, `ownnet-cut`, `ownnet-dropupload` on
  the ESP8266; their cells are NOT_YET naming it.
- **fw-liberator-5z2**: faults inside a readout, the boot choice.
- **The user2 starts**, only if Sonoff's firmware will not start from user2
  in the emulator: an issue of their own (approved).

For the session to file, found while planning:

- **The way back with no backup on the computer** (Sonoff's firmware as
  eWeLink offers it and the identity the device kept: `sonoff.official_app`)
  writes another image than the backup's, and has no fault scenario and no
  write cut here: the suite's starts all carry their backup. The attended
  scenarios meet only its two refusals. A new issue: a `tasmota-nobackup`
  start in the fault suite, its way back and its cuts.

One question for the maintainer:

- **An ESP8266 device on an earlier release.** As read, and to be
  confirmed by a unit test before anything else: `routes.settle_route`
  calls a converted device `outdated` whenever `update.outdated` says so,
  and `update.tasmota_release` takes an ESP8266's official Tasmota
  (`release-tasmota`) for one of the tool's; but `routes/esp8266` has no
  `outdated` source, so `steps_for` would raise ("no route from outdated")
  on an S20 running an official Tasmota older than the pinned one. No
  released version converts an ESP8266, so nobody meets it yet.
  Recommended: in this change, one small commit of its own so a family
  with no update route never calls a device outdated (the device is then
  offered what any converted one is), with its unit test; and a new issue
  for the update itself on an ESP8266, which the attended `update` cell
  names in `NOT_YET`. The alternative is to build the ESP8266 update here,
  which is a route of its own (on 1 MB, Tasmota's own update goes by way
  of a smaller build) and not this issue's work.

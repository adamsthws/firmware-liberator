# Plan: fw-liberator-grh - the ESP8266 fault suite on the shared machinery, counted by the gate

Read against main at 311fe1de0. Nothing here was run on an emulator, a test
machine or a device: every statement about behaviour is from the code, the
docs and the maintainers' driver scripts, and is marked "to verify" where the
build must confirm it.

## 1. Summary

- A new module `tools/espressif/emulator/esp8266/fault_suite.py` holds only
  the ESP8266's tables (routes, steps, points, starts, gate declaration) and
  what really differs. It runs through the Beken suite's runner, as
  `esp8266/check.py` already runs through `fault_suite.check_way(suite=...)`.
- The Beken module's runner is taught to take a suite (the same `suite`
  idea `check` and `check_way` have today), defaulting to itself, so nothing
  changes for the S61.
- New shared pieces, each small: a power cut at a flash write as a point
  (bekensim `cut-at`), the device kept off until the run asks (the revive),
  and a start whose premise is checked (the via-lite route).
- The gate: `GATE = fault_gate.Declared(family="esp8266", wide=kinds.SONOFF_S20, ...)`,
  the `esp8266` entry off `fault_gate.NOT_GATED` in the same commit, saved
  starts through `saved_starts.ensure`, the same `starts` sub-command.

## 2. Things found that change the issue's assumptions

1. **`EXPECTED-BRICK` already exists** (`fault_verdicts.DONE`, `VERDICT_ORDER`,
   `fault_compare.BRICKED`; the Espressif suite gives it for a cut its flash
   shows landed inside the bootloader's or table's write, and `MISTIMED` for
   a cut that landed elsewhere). The issue comment proposes a new
   `BRICKED-EXPECTED` and says no such verdict exists. Reuse `EXPECTED-BRICK`.
2. **The gate test holds gate devices to `kinds.READY`**
   (`tests/repo/test_fault_gate.py`,
   `test_every_family_of_kinds_has_a_suite_that_gates_each_of_its_ready_chips_or_a_reason`).
   No ESP8266 kind is ready (S20, S26, SV all not ready), so declaring the
   S20 fails that test as written. The test must change (open question 3).
3. **The S20's app is already built from the public file**: `flash.py --device
   sonoff-s20` writes FlashDumps' S26R1/SV 3.8.2 (`PSA_USER1`, pinned by
   SHA-256). Only `check.py` still asks for `AUTOFLASH_ESP8266_EMU_APP`
   (`APP_SETTING`, `NO_APP`, `app_given`). The suite needs no refusal case.
4. **The emulator restarts a cut device by itself**: `device_bekensim.run_once`
   takes a cut as "halted" and starts the next boot 5 s later, unless the
   state's `power` says off. The driver scripts' restart loop is not needed.
5. **The revive needs almost no new machinery**: the Beken suite's `Person`
   already switches the device off and on when the run asks
   (`fault_verdicts.Switching`, "switch" event with `now`). The scenario only
   has to switch the power off once the cut is seen, and judge.
6. **Saved starts do not travel between instances today**: each instance's
   chip has its own OTP MAC (`flash.otp_mac(n)`), Tasmota and ESPHome take
   their MAC from the chip, and the way back holds the backup to the chip
   (`sonoff.seal_refusal`). A device saved on instance 61 and started on 62
   is another chip. Section 6 fixes this.
7. **Bad images**: on an ESP8266, X3 does not apply (ESPHome takes a spoilt
   installer: `devices/sonoff-s20/research.md`), L2 and W2 are unproven
   (what Tasmota checks of an upload is not known). B2 applies (Sonoff's
   updater checks the digest) but the tool has no hook: `ota_push.deliver`
   makes the digest from the bytes it serves. The installer's writes (W1, I1,
   R1) apply, but the ESP8266 routes build their `Helper` without `as_sent`.
8. **Only Tasmota has a restart to ask for** (`resend.Taker.restart`): the
   run asks for a switch off and on at L2 and W2. ESPHome's taker has none,
   so X3 has no revive.

## 3. Design

### 3.1 One runner, a suite as its parameter

A "suite" is a module with the same names as the Beken module, as
`check_way`'s docstring already says for the check. Extend that:

- Entry points take `suite=None` (default: the Beken module): `scenarios`
  generator, `batch`, `starts`, `needs`, `prep`, `save`, `record`,
  `all_passed`, `report`, `main`.
- `batch` makes `suite.Instance(n, workers)`. The Instance carries its suite
  (`instance.suite`), as it carries `kind` today, so the scenario bodies
  (`run_scenario`, `judged`, `step_scenario`, `bad_image_scenario`,
  `second_cut`, `readout_scenario`, `recover`, `Person`) gain no parameter:
  each module-global read that differs by family becomes `instance.suite.X`.
- What a suite provides (one list, in the docstring that `check_way` has
  now): `Instance`, `DEVICE`, `STATS_DEVICE`, `OUT`, `RESULTS`, `SAVED`,
  `ROUTES`, `STILL_STEPS`, `END_CHECK` family key, the fault tables,
  `scenario_point`, `start_of`, `STARTS`, `recipe_of`, makers, `BUILT_HERE`,
  `latest`, `release_of`, `OTHER`, `meter_demand`, `copy_problem`,
  `start_held`, `suite_roots`, the workers setting's name, `RUN_LIMIT`.
- What stays the Beken module's for every suite: `RECOVERY_RUNS`,
  `converted`, `inject`, `cut_power`, `Person`, `at_point`, the batch worker
  loop, every `fault_verdicts` judge.
- `main(argv, suite=None)`: the ESP8266 module's `main` is one call. Its
  command line is the Beken one: `prep`, `starts [FILE] [--first-instance N]
  [--again] [--check]`, `list [quick | gate [small]]`, `batch [FILE]
  [--first-instance N] [--no-prep]`, `report`, `status`, `found`, `share`,
  `check`. `prep-update` and `list openbeken` come from the suite's tables,
  so the ESP8266 has neither (it has no earlier release and no OpenBeken).

This is the smallest step toward the epic's `fault_core.py` (phase C): the
functions keep their place, and phase C later moves them without changing
callers.

### 3.2 A power cut at a flash write (shared, bekensim)

- New point kind in the suite's write table, named as the Beken installer
  writes are (`N2tap@during`): step plus part, and when. For the staged
  uploads: part `stage`, when `during` (bekensim cuts a program half way).
  Ids: `tasmota>sonoff:L2stage@during:deviceoff-5`,
  `unprobed>tasmota:W2stage@during:deviceoff-5`,
  `esphome>sonoff:X3stage@during:deviceoff-5`. The address is not in the id
  (it moves when a pinned image's size moves): it goes in the notes
  (`cut_at: program:0x...`).
- The address is derived, never typed:
  - L2 and W2 (an upload to Tasmota's page, staged from the app's end up):
    a new `esp8266_tasmota.upload_span(app_size, upload_size)` beside
    `upload_room`, from the same `UPLOAD_ROUND` and `UPLOAD_GAP`.
  - X3 (ESPHome stages in front of `esphome.UPDATE_END`): a new
    `esphome.update_span(flash_size, upload_size)` beside `update_room`.
  - Flash size from `images.LAYOUTS[kind.layout]`; sizes from the pinned
    files (`tasmota.official`, `sonoff.pinned_installer_upload_size`,
    `espressif_images.published_image`).
  - The cut is at 90% of the span, down to a sector. To verify: the driver
    scripts' proven addresses (0xE0000 in L2, 0xF0000 in W2 and X3) lie
    inside the derived spans; a unit test holds that.
- Arming (`esp8266-emu.sh control cut-at program:ADDRESS`): before the run
  starts where the step is the route's first that writes (L2, X3: the proven
  way); as the step's `began` event comes where it is not (W2: lite must
  start and `until_update_safe` pass before the upload, so there is time).
  Not at the `installer-upload` phase, which came too late.
- Judging where it landed, with no clock: the suite watches the serial log
  for bekensim's `power cut at program 0x...` line; at that moment the step
  must have begun and not be done (the run's events). Otherwise `MISTIMED`.
  Never fired by the scenario's end: `NOT-FIRED`. Both verdicts exist.
- After the cut the supervisor starts the device again 5 s later (finding 4):
  that is `deviceoff-5`. The run must convert the device, in this run or the
  person's next (`RECOVERY_RUNS`), as every `deviceoff` scenario.
- `Instance.cut_at(spec)` on the base Instance (`sh("control", "cut-at", spec)`),
  so the Beken suite can use it later (bekensim's Beken backend has cut-at
  since patch 0023/0030). No emulator file changes: nothing under the paths
  the image tags hash.

### 3.3 The revive (shared rule)

- Scenarios: the same cut, kept off: `tasmota>sonoff:L2stage@during:deviceoff-600`
  and `unprobed>tasmota:W2stage@during:deviceoff-600` (`REVIVE_STEPS = {"L2",
  "W2"}`, finding 8).
- Body: once the cut line is seen, `instance.power("off")` (inside the
  supervisor's 5 s). The `Person` switches it off and on when the run asks.
  Not asked within 600 s, or by the run's end: switched on unasked, for the
  runs after.
- Verdict `FAIL-NOT-REVIVED` where the run never asked, or the device was
  converted only by a later run. The rule moves to `fault_verdicts` as one
  function (asked since the fault, converted in that run), and the Espressif
  suite's two lines in `handling_problem` call it; the 600 becomes one shared
  constant. Its existing tests stay.

### 3.4 The via-lite route, and a start whose premise is checked

- A pseudo-source, as the Beken suite has `installer>` and `outdated>`:
  `unprobed>tasmota` and `unprobed>esphome`. `reset("unprobed")` builds the
  test flash, then changes sector 0's last padding byte (0xFFF, 0xFF to
  0x00), refusing where 0xFF0-0xFFF is not all 0xFF. The byte change is a
  function in `esp8266/flash.py` (`unprobed`), not suite code.
- `suite.start_held(instance, sc)`: after the runs, the run's record must say
  the route went as the start means (`tasmota.ROUTE` is `via-lite`;
  `esphome.ROOM`'s route is `user2`; `helper.BOOT`'s plan is `option-a`).
  Where it does not, `NOT-FIRED` with the reason in the notes. The Beken
  default returns nothing.
- The unprobed routes list only the steps that differ from the probed ones:
  `unprobed>tasmota: (L1, W1, W2)`, `unprobed>esphome: (L1, I1)`.

### 3.5 Routes, steps and tables (the ESP8266 module)

```
sonoff>tasmota     B2 N1 B4 L1 W1 W2 F4
sonoff>esphome     B2 N1 B4 L1 I1 I2
unprobed>tasmota   L1 W1 W2
unprobed>esphome   L1 I1
tasmota>sonoff     L2 R1 R2
esphome>sonoff     X3 R1 R2
```

- Derived from `routes/esp8266/__init__.py`: a unit test holds each route's
  steps to `steps_for` (minus the read-only ones) and the destructive ones
  to `DESTRUCTIVE_STEPS`, so a step added there asks for its scenarios.
- `STILL_STEPS` (faulted as they begin, no data moved): to be read from a
  fault-free run's `events.jsonl` of each route, not guessed. Expected: N1,
  L1, F4, I2, R2, and W2 on the direct route.
- No `tasmota>esphome` or `esphome>tasmota` (not built: `MOVE_NOT_BUILT`).

## 4. Scenario families and expected verdicts

Every scenario also gets the shared end judgement (`judged`): names through
`names_judged` (BAD-NAME), end-of-run checks with `run_meter_demand`
(FAIL-CHECKS), the screen (FAIL-SCREEN), unexpected errors (FAIL-UNEXPECTED),
ESPHome's release (FAIL-NOT-LATEST; Tasmota is the official pinned build, so
`BUILT_HERE = ("esphome",)`).

| Family | Scenarios | Passes when | Other verdicts |
|---|---|---|---|
| Core, every step of every route | `deviceoff-1`, `deviceoff-30`, `outage-5/15/30/120/180` (quick: 5 and 180), `crash-1`, `crash-180`, `ctrlc-once`, at 40% of the step's data or as a still step begins | converted within `RECOVERY_RUNS` runs, the person switching it where asked | NOT-REACHED, NOT-FIRED, FAIL |
| Timing, destructive steps | `deviceoff-1`, `crash-1` at 10% and 90% | as above | as above |
| Double faults, destructive steps | `double-deviceoff-1`, `double-outage-30` (`second_cut`) | converted; both faults brought | NOT-FIRED where only one came |
| The tool's handling and the network, destructive steps | the shared `OWN_HANDLING` and `NETWORK` lists, `readdress-new`, `cancel-switch` on `sonoff>` routes | as the Beken suite's | FAIL-STOPPED, FAIL-NOT-STOPPED, FAIL-NO-NOTE, FAIL-NOT-REFUSED, FAIL-DISTURBED, NO-TRAFFIC |
| Address cuts | `L2stage`, `W2stage`, `X3stage` `@during:deviceoff-5` | the cut landed inside the step; converted | MISTIMED, NOT-FIRED |
| Revive | `L2stage`, `W2stage` `@during:deviceoff-600` | the run asked for the switch and converted in that run | FAIL-NOT-REVIVED |
| Via-lite | every scenario of `unprobed>tasmota` (and `unprobed>esphome`) | converted, and the record says via-lite (user2) | NOT-FIRED where it went direct |
| Own network | `N1:ownnet-given`; `I2:fallback-150` if this project's ESP8266 ESPHome raises its own network (to verify in its config) | as the Beken suite's | NOT-FIRED |
| Account and disk | `B2:token-login`, `sonoff>tasmota:B4:diskfull-once` | converted; never on without the whole backup | FAIL-BAD-BACKUP |
| End-of-run check | `fault_points.END_CHECK_ROUTES["esp8266"] = ("sonoff>tasmota", "sonoff>esphome")` with `outage-30`, `outage-120` | the check waits the device out and passes | NOT-REACHED, FAIL-CHECKS |
| Bad image at B2 | `sonoff>tasmota:B2:badimage-once`, `sonoff>esphome:B2:badimage-once`: the file served spoilt, the command's digest the good file's | Sonoff's firmware still running, the run sends the installer again itself and converts (`sent_again`) | FAIL; anything else is a finding to record |
| Bad image at the installer's writes | `W1`, `I1`, `R1` `badimage-once` on each route that has the step | the installer refuses the block, the run sends it again, converted | FAIL |
| Readout | `sonoff>readout:start:none-unattended`, then the kept copy started on the chip it is sealed for (`suite.copy_problem`, from 83f360b1c) with the device off | a whole readout kept, Sonoff's firmware working after, the copy starts | FAIL-READOUT, FAIL-NOT-SONOFF |

Not in this change, each with its reason beside the table in the module:

- **Bad image at X3**: ESPHome on an ESP8266 checks only the upload's MD5 and
  first byte, so it would take the spoilt installer and eboot would copy it.
  Not a scenario the tool can pass. Bytes spoilt in transit are the shared
  `corrupt-once`.
- **Bad image at L2 and W2**: what Tasmota checks of an upload on an ESP8266
  is not known. Research first (a follow-up issue).
- **`badimage-restart`, `stale`, `apply`, `outdated>` routes**: Beken's
  bootloader and record, or an earlier release, none of which the ESP8266
  has.
- **`safemode-ten`, `ownbuild-replaced`, `crash-then-elsewhere`**: the
  shared bodies name Beken ports and records. Follow-up issues; they are the
  same for any family once phase C makes the bodies family-neutral.
- **Faults inside a readout, and the boot-choice scenario**: fw-liberator-5z2
  owns them and adds them to this suite's list.
- **Sonoff's firmware in user2 at the start** (the one-stage way back): the
  test flash has it in user1. A follow-up.

### The brick-window verdict and per-write cut kinds: recommendation

Build the mechanism now (3.2), and the three staged-upload cuts the issue's
done-when names. Put "every write of the ESP8266 plans cut, the brick windows
measured" in a follow-up issue, because it needs three things this change
does not: a table of each plan's writes derived from `plans.py` (parameter
copies, the flag, 0x1000, sector 0 and its pages, both directions), a judge
of "nothing starts" on bekensim's serial output, and Nth-write counting for
eboot's copy (the same address is programmed more than once in a run). When
it is built: `EXPECTED-BRICK` for a cut the journal shows inside sector 0's
window, `MISTIMED` elsewhere, parts named as in 3.2 (`W1s0@erased`,
`W1s0@during`), `erase:` cuts for "erased" and `program:` cuts for "during".
bekensim has no cut "before an operation": that kind is a cut at the write
before it.

## 5. The Sonoff app: recommendation

Do fw-liberator-i1t.1 first, as its own commit: drop `APP_SETTING`, `NO_APP`
and `app_given` from `check.py`, so `Instance.reset` runs `flash` with
`AUTOFLASH_ESP8266_EMU_FLASH_DEVICE` alone and the public file is fetched and
checked by its pinned SHA-256, as every other public start is. The suite
inherits that reset and has no refusal case. Nothing private is copied to a
test machine. If i1t.1 is to stay separate, the suite still builds from the
public file by not inheriting the `--app` branch; the check keeps its setting
until i1t.1.

## 6. Saved starts and the gate

- **Starts**: `STARTS = {"tasmota": "prep", "esphome": "prep"}`. `prep`
  converts a fresh device to Tasmota and saves it, then a fresh device to
  ESPHome and saves it (no move between them exists), each with the captures
  its run left (the backup the way back needs). `sonoff` and `unprobed` are
  built fresh each scenario and saved by none.
- **Recipes** (`saved_starts.write_recipe`): the pinned Tasmota version, this
  checkout's ESPHome version, the installer's pin, and the Sonoff release
  (`flash.release`), so a start made with other firmware is made again.
- **Wiring**, taken from Beken as it is: `needs()` returns
  `saved_starts.Needs` with the `{start: maker}` table and
  `needed_starts(todo)`; `batch` calls `saved_starts.ensure` before any
  scenario; `starts` calls `saved_starts.starts`. Folders:
  `captures/emulation/esp8266/saved/`, results in `.../esp8266/suite/`
  (`suite-<key>/` for another kind, `saved_starts.results`).
- **One chip for the suite's instances** (finding 6): a setting,
  `AUTOFLASH_ESP8266_EMU_CHIP=N`, read by `esp8266-emu.sh` where it now uses
  the instance number for the chip (`otp_mac`, `flash.py --instance`,
  `--stub-device`); default the instance's own, so the check and hand runs
  are as now. The suite sets one value for all its instances, so a saved
  device is the same chip wherever it starts, as every Beken instance is the
  one public dump's device. Each instance keeps its own network, stub and
  state. `Instance.mac()` gives that chip's MAC. Alternative, more code: the
  chip kept in the state folder and carried with a saved start.
- **Gate**: `gate_run(kind)` gives `((), {})` for the S20 and
  `{DEVICE_SETTING: kind.key}` for another kind. No samples: the S26 and SV
  are the same chip. `fault_gate.NOT_GATED` loses `esp8266` in the same
  commit. `tests/repo/test_fault_gate.py`: the declared-families test gains
  `esp8266: SONOFF_S20`, and the ready-chips test changes as open question 3
  decides.
- **Running the gate**: `remote_tree.py` gains the family (`PREP`,
  `PREP_EMULATORS`, the `prep` parser's device check). `record` writes the
  family's engine and image through `suite.DEVICE.family`
  (`emulator_stats.IMAGE_SH` already has `esp8266`).

## 7. File by file

| File | Change |
|---|---|
| `tools/espressif/emulator/esp8266/fault_suite.py` (new) | Tables, `scenarios`, `scenario_point`, `Instance(check.Instance)` with `reset` for `sonoff`, `unprobed` and saved starts, `start_held`, `prep`, `needs`, `GATE`, `main` |
| `tools/beken/emulator/fault_suite.py` | The runner takes a suite (3.1); `Instance.cut_at`; the cut-landing watch and keep-off (3.2, 3.3); `start_held` hook; `readout_scenario` calls `suite.copy_problem` with the device off; `main(argv, suite)` |
| `tools/espressif/emulator/esp8266/check.py` | i1t.1 (section 5); shares `Instance` with the suite |
| `tools/espressif/emulator/esp8266/flash.py` | `unprobed(flash)`; the chip setting's number |
| `tools/espressif/emulator/esp8266/esp8266-emu.sh` | `AUTOFLASH_ESP8266_EMU_CHIP` |
| `tools/espressif/esp8266_tasmota.py` | `upload_span` |
| `tools/autoflash/routes/esp8266/esphome.py` | `update_span` |
| `tools/autoflash/routes/esp8266/stock.py`, `tools/ewelink/ota_push.py` | B2's test hook: serve other bytes than the digest names (`--simulate-bad-image B2`), spoilt once a run as `espressif_images.as_sent` counts it |
| `tools/autoflash/routes/helper_steps.py` (or the ESP8266 routes' `reach`) | The installer's writes sent spoilt where asked (`Helper(as_sent=...)`), as the Espressif route's |
| `tools/repo/fault_points.py` | `END_CHECK_ROUTES["esp8266"]` |
| `tools/repo/fault_verdicts.py` | The revive rule and its 600 s, shared |
| `tools/espressif/emulator/fault_suite.py` | Calls the shared revive rule (two lines) |
| `tools/repo/fault_gate.py` | `NOT_GATED` emptied of `esp8266`; docstring |
| `tools/repo/remote_tree.py` | The `esp8266` family for `prep` and `run` |
| `docs/testing.md` | "The ESP8266 fault suite" with the same sub-sections as the other two (covers, running, reading, cannot show, whole runs, still open, found); "There is no ESP8266 fault suite yet" goes |
| `docs/emulator.md` | The parity gate's devices; the ESP8266 known gaps; the chip setting |
| `tools/espressif/emulator/esp8266/README.md`, `tools/bekensim/README.md` | cut-at as the suite uses it; the check's app |
| `devices/sonoff-s20/research.md`, `docs/espressif-research.md` | What the proof finds: B2's refused digest, each cut, in the cut table |

Reused, not rewritten: `Instance`, `Person`, `inject`, `cut_power`,
`second_cut`, `step_scenario`, `bad_image_scenario`, `readout_scenario`,
`judged`, `batch`, `saved_starts`, `fault_gate`, `fault_points.Watch` and
`end_check_scenarios`, `fault_verdicts` (names, checks, verdicts, stats),
`check.copy_problem`, `relay_problem`, `meter_demand`, `emulator_cap`,
`scenario_times`, `fault_status`, `fault_yield`, `fault_compare`.

Suggested commits, each whole and tested alone: (1) i1t.1; (2) the tool's two
bad-image hooks; (3) the runner takes a suite, the shared revive rule, no
behaviour change; (4) the chip setting and `unprobed`; (5) the suite, its
gate declaration, `NOT_GATED`, `remote_tree`, docs; findings from the proof
folded into (5) before it lands.

## 8. Tests

### Unit tests

- `tests/espressif/emulator/esp8266/test_fault_suite.py` (new): the routes
  match `steps_for` and `DESTRUCTIVE_STEPS`; ids are unique and stable; the
  quick list is the full one less the middle outages; each cut address lies
  inside its derived span and holds the proven addresses' spans; arming is
  before the run for L2 and X3 and at `began` for W2; `reset("unprobed")`
  changes one byte and refuses a sector 0 with no padding; `start_held` for
  via-lite, direct, user2; the starts table and recipes; `GATE`; `list gate`
  and `list gate small` give lists; the usage text names every command.
- `tests/beken/emulator/test_fault_suite.py`: the runner with a made-up
  suite module goes through that suite's tables; with none, every existing
  test passes unchanged (the evidence that nothing moved for Beken); the cut
  watch gives MISTIMED before `began` and after `done`, NOT-FIRED with no
  line; the keep-off switches on unasked at the limit.
- `tests/repo/test_fault_verdicts.py`: the revive rule (asked and converted
  in the run; never asked; converted by a later run).
- `tests/repo/test_fault_gate.py`: the S20 declared; `NOT_GATED` and a suite
  cannot both stand (exists); the ready-chips rule as decided.
- `tests/repo/test_fault_points.py`: the ESP8266's end-check routes.
- `tests/espressif/test_esp8266_tasmota.py`, the ESPHome route's tests:
  `upload_span`, `update_span` agree with `upload_room`, `update_room`.
- `tests/espressif/emulator/esp8266/test_flash.py`, `test_esp8266_emu_sh.py`,
  `test_check.py`: `unprobed`; the chip setting; the app setting gone.
- `tests/autoflash/` and `tests/ewelink/`: the B2 hook serves spoilt bytes
  under the good digest once a run; the installer's writes spoilt once.
- `tests/repo/test_remote_tree.py`: the ESP8266 `prep` command.

### Emulator proof

1. **Beken unchanged**: the Beken small gate (`list gate small`, 61
   scenarios) on main and on the branch, the same number of emulators,
   compared with `fault_compare.py`, as the parity gate asks of a change to
   the suites' shared code. A kept main-side run from after b9b812696 on the
   same machines can serve as the main side.
2. **The ESP8266 check** (`emulator_check.py sonoff-s20`), unchanged by the
   refactor and now on the public app.
3. **First pass, one of each family** (about 20 scenarios), to find wrong
   tables before the long run: one core scenario a route, the three cuts,
   both revives, one via-lite, one double, one end-check, both bad images,
   the readout.
4. **The full list in one run** (the done-when), then `report` and `status`.
5. **The gate lists**: `fault_gate.py lists DIR` and `--small` name the S20's.

### Each new kind of check shown to fail

Each in a throwaway worktree with one deliberate break, never committed, one
scenario each:

| Check | Break | Must give |
|---|---|---|
| Cut landing | the address moved to one nothing writes | NOT-FIRED |
| Cut landing | the cut armed at an address an earlier step writes | MISTIMED |
| Revive | the tool's `Taker.restart` made to ask nobody | FAIL-NOT-REVIVED |
| Via-lite premise | `unprobed` made to change nothing | NOT-FIRED (went direct) |
| Bad image at B2 | the hook made to serve the good file | FAIL (`sent_again` false) |
| Bad image at a write | the hook made to send the good block | FAIL |
| Kept copy | already shown for 83f360b1c (a broken seal caught); run once more through the suite's readout scenario | FAIL-READOUT |
| Gate | the `esp8266` entry put back in `NOT_GATED` | the unit test fails |

## 9. Machines, load and run time

- **Size** (an estimate from the tables above): about 580 scenarios in the
  full list, about 510 in `list quick`. The Beken suite has 757 and 645.
- **Time a scenario**: the check converts and takes back in about 14 minutes
  for both ways side by side, so a fault-free conversion is about 5 to 7
  minutes. With a fault and the runs after it, about 10 minutes on average
  is a fair first guess; via-lite scenarios longer. To be replaced by
  `scenario_times` after the first run.
- **Whole suite**: about 100 emulator-hours. On 24 emulators, about 4 to 5
  hours; on 12, about 9. Plus `prep` once a tree (two conversions, about 15
  minutes) and the Beken small gate twice.
- **Rules**: at most one emulator a core on each machine, other sessions'
  included: `docker ps` first, instance numbers clear of theirs,
  `emulator_cap` admits no more than the cores. Shares dealt with
  `fault_suite.py share`. Waits with `tools/repo/wait_until.py`. Each run's
  exit status read on its own. Emulators stopped by exact name when a batch
  ends. Nothing private goes to the machines once section 5 is done.
- `RUN_LIMIT` (1500 s) is the Beken suite's. To verify on the first via-lite
  run that it is enough; it is a suite value if not.

## 10. Risks

- **The refactor moves a Beken verdict.** Kept small by defaulting to the
  Beken module and by the unit tests passing unchanged; shown by the small
  gate on both sides.
- **One chip for all instances** has a side effect not seen in the code. To
  verify early: two instances side by side on the same chip number, each
  online at its own stub.
- **Arming at `began` for W2 is too late** on a loaded machine. The verdict
  is then NOT-FIRED or MISTIMED, never a false pass. If it happens: arm
  before the run with the Nth write (`program:ADDRESS:N`).
- **An armed cut that never fires in its step fires later** (R1 writes the
  whole backup): judged MISTIMED, the device starts again, the scenario ends
  as any. bekensim has no disarm; adding one would change the image, so not
  now.
- **B2's refused digest is unproven** (error 0x199, no slot switch, read from
  the binary). The scenario settles it. If Sonoff's firmware does something
  else, that is a finding and possibly a tool change, which may delay the
  done-when for that one scenario.
- **The TLS handshake margin** (`FAIL-HANDSHAKE-SLOW`) is the Beken
  firmware's 20 s. Sonoff's ESP8266 limit is not known: the ESP8266 suite
  notes the handshakes and gives no verdict on them, saying why beside it,
  as the Espressif suite does.
- **Which steps move data** (`STILL_STEPS`) guessed wrong gives NOT-REACHED,
  which the first pass shows.
- **`suite_coverage` knows two families.** The ESP8266's scenarios are not in
  its table after this change (open question 5).
- **Size**: about 100 emulator-hours on shared machines for the done-when
  run.

## 11. Open questions for the user

1. **Per-write cuts and the brick window**: now, or a follow-up issue?
   Recommended: a follow-up; this change builds the mechanism and the three
   staged-upload cuts. When built, reuse `EXPECTED-BRICK` and `MISTIMED`
   rather than add `BRICKED-EXPECTED`.
2. **The Sonoff app**: fold fw-liberator-i1t.1 into this work as its first
   commit, so the suite fetches the public app and never refuses?
   Recommended: yes.
3. **The gate test and a family with no ready device**: let a family whose
   kinds are all not ready yet declare one of them (the S20, emulator only),
   holding the gate to ready kinds again as soon as the family has one?
   Recommended: yes; the alternative is no ESP8266 gate until the S20 is
   ready, which is against the issue.
4. **How wide the first list is**: the shared generator over the ESP8266's
   tables (about 580 scenarios, about 100 emulator-hours for the one full
   run), or only the issue's families (core, cuts, revive, via-lite, doubles,
   end-check, bad images: about 300)? Recommended: the shared generator, so
   the families stay alike, with `list quick` for routine runs.
5. **The coverage table** (`suite_coverage.FAMILIES`): add `esp8266` as a
   third family now, which asks every situation of both the fault and the
   attended suites for an ESP8266 cell or a reason, or in a follow-up?
   Recommended: a follow-up issue.
6. **Readout faults**: this change has one clean readout with the kept-copy
   step; the faults and the boot-choice scenario stay with fw-liberator-5z2.
   Recommended: yes.

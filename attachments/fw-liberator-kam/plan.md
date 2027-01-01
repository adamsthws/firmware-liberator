# Plan: fw-liberator-kam - a run begun anew carries on the run that stopped as the firmware was set up

Written 2027-01-01 from the tree of fw-liberator-gw7 (branch
`fw-liberator-gw7/template-from-start`), which lands first. Everything here was
**read, not run**: section 10 lists what must be seen run. Examples use the
made-up MAC `12:34:56:ab:cd:ef`: `autoflash-recovery-CDEF` is its name part way,
`tasmota-abcdef` its name converted, `tasmota-ABCDEF-1234` Tasmota's own.

This is the second design. The first, which gives an ESP32's Tasmota its name
last, is kept whole in `plan-name-last.md` and in short in section 8.

## 0. The short answer

- This computer keeps the record of the run that stopped. That record holds all
  the stopped run knew: where the device came from, Sonoff's settings as it read
  them, what it noted of a firmware it left, its bundle.
- Where a run begun anew finds its device running the firmware that run was
  installing, and all that run has left to do is its arrival steps (F4 and H1,
  I2, K1, K2, U2, U6), the new run **hands over to it**: the stopped run is
  carried on, as if "Continue" had been chosen. Its arrival step is done again
  whole, which every such step is built for.
- One mechanism for Tasmota, ESPHome and OpenBeken on every chip. No name is
  moved, no restart added, nothing of F4 is rewritten, and the existing F4
  fault scenarios stay as they are.
- One guard, for settings changed since the stop: a relay that already has an
  inching time other than the one to be given keeps it, and the end of the run
  says so.
- Not covered: another computer, or the runs' folder gone. There the device
  looks converted and nothing tells otherwise, on an ESP32's Tasmota, on
  ESPHome and on OpenBeken. On an ESP8266's Tasmota gw7's name mark covers it.
- The issue's done-when asks for "a test [that] fails where the name is given
  before them". This design does not move the name, so that line must change
  (question 1).

## 1. What happens today

### 1.1 F4 on an ESP32, and a stop at each point

`step_configure` in `routes/espressif/tasmota.py`:

| # | What |
|---|---|
| a | `on_the_wifi`: found on the Wi-Fi, or given it through its own network |
| b | still on the safeboot: official Tasmota sent again |
| c | `template_in_place(template, tasmota-abcdef)`: d-f skipped |
| d | the save hook (`Hostname tasmota-abcdef`, `DeviceName`, `SetOption127 1`, `Template`, `Module2 0`, `Module 0`), then `Reset 4` |
| e | hook taken: named and templated in the reset's one restart |
| f | hook not taken: `give_template`, a second restart |
| g | `give_kind_settings` (no ESP32 kind has any) |
| h | `motor.set_up_tasmota` (Dual R3) |
| i | `dry_contact.set_up_tasmota` (TH Elite) |
| j | `inching.set_up_tasmota` (every ESP32 kind) |
| k | `interlock.set_up_tasmota` (no ESP32 kind: interlock is the ESP8266 kinds' alone) |
| l | `calibrate_tasmota_meter` (S60) |
| m | `scan_at_start`: SetOption56 |

| Stop | The device |
|---|---|
| A: in a-c, or in d before the reset | S1's record: `autoflash-recovery-CDEF`, no template, the Wi-Fi |
| B: power cut after the reset, before its save | Tasmota's defaults, no Wi-Fi: its own network `tasmota-ABCDEF-1234` |
| C: the save without the hook, before f's restart | `tasmota-ABCDEF-1234`, the Wi-Fi, no template |
| D: after e or f, in g-m, or in H1 | `tasmota-abcdef`, the template, some of g-m |

The routes into F4 from Sonoff's firmware, from the installer and from ESPHome
all pass S1, which writes the same record: the device is the same at each stop
by every route. What differs is what the stopped run knew.

### 1.2 Why a run begun anew does not carry the stopped one on

It is decided in two places, neither of which knows the other's answer:

1. **Which run** (`cli.resolve_run_name`), before any device is looked for. A
   new run is made by `--new`; by "Start a new conversion" or "Remove an
   unfinished run" at the attended menu; unattended, by a `--device-ip` other
   than the unfinished run's; and where this computer has no such run. With
   nothing given, an unattended run carries the latest unfinished run on, and
   F4 is then done again whole: sound today.
2. **What the device runs** (`routes.settle_route`, then
   `source.find_current_firmware`), in the new run. Only
   `routes/espressif/source.past_the_commit` asks this computer's records, and
   only for a device that does **not** look converted ("midway",
   "untemplated"): it makes the source "committed", whose route is F2, F4, H1.
   A device that looks converted is believed.

So at stop D the new run finds "tasmota". With Tasmota asked for
(`--firmware tasmota`, or chosen at A3), `routes.nothing_to_convert` ends it:
"there is nothing to convert", then `runner.rerun_on_tasmota` gives the motor's
setup and the meter. Inching, the dry contact's rule, SetOption56 and H1 are
left out, nothing is said, exit 0. Attended and unattended are alike here.

At stops A and C on the same computer the new run is "committed" and does F4
whole, but as a new run it does not know where the device came from
(`inching.came_from` is None for "committed"): inching is not given. It is said
at the end only where the device's first backup has some set.

At stop B nothing answers on the Wi-Fi; the run stops, saying where its last run
left the device (`source.refuse_silent`). Not followed further.

The same on the other firmwares, by reading: I2 (`routes/espressif/arrived.py`,
the ESP8266's too), K1 and K2 (`routes/beken/arrived.py`) give the meter's
calibration, a motor's travel times and switch mode, inching and interlock
**after** the firmware answers as converted, which it does from its first start.
A run begun anew ends "nothing to convert"; there is no `rerun_on_tasmota` for
them, so all of it is left out. A Dual R3's outputs are still safe on ESPHome:
the motor's build is chosen at I1.

The smallest change is at place 2: where the device's answer and this computer's
record disagree about "converted", the record is right.

## 2. The change

### 2.1 The rule

After the device is found and before anything is sent to it, a run that is not
itself carried on asks `source.stopped_at_arrival(ctx, running)`: this
computer's latest run of the device (`source.device_runs`, newest first) that

- is one this release can carry on and that left its device part way: the same
  tests the menu uses (`cli.run_is_complete`, `cli.superseded`,
  `source.leaves_part_way`);
- was installing the firmware the device now answers as (for "committed" and
  "untemplated": Tasmota);
- has nothing left to do but its family's arrival steps (2.2), so carrying it on
  writes no firmware;
- and whose device still runs the release that run installed (the version the
  device says against the run's bundle or pin). A device updated or built anew
  since is not handed over.

The first run that wrote to the device decides: one that fails any test ends the
search, as a later run that wrote other firmware does.

Where there is one, and the new run is to **stay on that firmware**, it hands
over:

| Found as | Today | With the change |
|---|---|---|
| "tasmota", "esphome", "openbeken", that firmware asked for | "nothing to convert" | hand over |
| "committed" (ESP32, stops A and C) | F2, F4, H1 in a new run that knows nothing | hand over |
| "untemplated" under the part-way name (ESP8266, gw7) | F4 in a new run, told what `stopped_run` finds | hand over; gw7's path stays for where no run can be carried on |
| another firmware asked for | a move from what runs | unchanged (section 7) |

Handing over: the new run records what it found (as `nothing_to_convert` does,
so it is finished and never offered back), says one line, and the tool carries
the stopped run on in the same invocation:

> Carrying on the run of 2026-12-30, which stopped as Tasmota was being set up.

The stopped run then goes as any run carried on: held to its device by its MAC
(`routes.hold_to_its_device`), its bundle checked (`RESUME_CHECK`), its arrival
step done again, its end-of-run checks and its report its own.

### 2.2 What each family keeps as data

`ARRIVAL_STEPS`, one set per family, beside `RETRY_STEPS`:

| Family | Steps |
|---|---|
| `routes/espressif` | F2, F4, H1, I2, U2, U6 |
| `routes/esp8266` | F4, I2, U2, U6 |
| `routes/beken` | K1, K2, and its updates' last steps |

F2 is there for "committed": it finds official Tasmota on the device and sends
nothing (`official_already`), or finds the safeboot and sends it, which is what
the "committed" route does today. Each set is held by a test to steps in
`RETRY_STEPS`, so every one is safe to do again.

### 2.3 Settings changed since the stop

The arrival steps, done again on a device that has been in use:

| Step part | Done again |
|---|---|
| F4's reset | **never made on a run handed over from a device found converted** (below): `template_in_place` (c) is not enough to go by |
| motor | left where every setting is in force; else given again, and the end says how it is set up |
| dry contact | left where its rule is in force; never written over a rule of the owner's |
| inching | **given to every relay, none too: this would write over a PulseTime set since** |
| interlock | given where Sonoff's had it on; the end says so |
| meter | one calibrated is left |
| SetOption56 | turned on where Tasmota's own scan finds the network; in the log only |
| H1 | reads; repairs a missing template or fallback module |
| I2, K1, K2 | the same inching and interlock; ESPHome's calibration only where it has none |

The guard: on a run handed over, `inching.set_up` first reads what the firmware
has (each firmware's reader is there: `tasmota_running`, `esphome_running`,
`openbeken_running`). A relay with a time set that is not the one to be given
keeps it, and the end of the run says both values and what to type. A relay with
none set is given Sonoff's, and the end says so, as every run does. So nothing
of the owner's is written over without a word; an owner who had cleared a time
on purpose gets Sonoff's back, and is told.

**No reset.** `template_in_place` also answers no where the owner has renamed
the device, set another fallback module or `SaveData`, or changed the template,
and where one answer is late or lost. F4 would then make its `Reset 4`, and the
owner's MQTT, rules and names would be gone. So on a run handed over from a
device found as "tasmota" (stop D), F4 makes no reset: a name, template or
setting the owner changed is kept, a missing one is given by command without
the reset, as for a Tasmota in use, and no answer stops the step, safe to do
again. Only a device not found as converted (stops A and C) is reset. Unit
tests: stop D with the device renamed, with another fallback module, and with a
lost answer, each asserting that no `Reset` is sent; and an emulator scenario,
stop D then a new name and an MQTT host set by hand, both there at the end.
A run carried on by "Continue" has the same hazard today: the builder gives it
the same rule, if the device's answer tells stop D there too.

SetOption56 on a handed-over run is left as it is where F4 had got past its
template before (the step's record says it was begun): one line, so an owner who
turned it off keeps it off.

### 2.4 Files

| File | Change |
|---|---|
| `routes/source.py` | `stopped_at_arrival` (2.1), about 30 lines; it uses `device_runs` |
| `routes/__init__.py` | `HandOver(Finished)`; raised from `nothing_to_convert` and where `settle_route` gets "committed" or a part-way "untemplated" |
| `cli.py` | `run_is_complete`, `superseded` shared with `source.py`; after a run that ended in `HandOver`, the named run is carried on (the loop that today offers "what next"), its log opened as any run's |
| `runner.py` | `HandOver` caught where `NothingToDo` is, before `rerun_on_tasmota` |
| `routes/espressif/__init__.py`, `esp8266/__init__.py`, `beken/__init__.py` | `ARRIVAL_STEPS` |
| `inching.py` | the guard (2.3), about 20 lines |
| `routes/espressif/tasmota.py` | `set_up_device`: SetOption56 left on a handed-over run (2.3) |
| `report_data.py`, `tools/repo/report_schema.py`, `website/api/*` | one field (section 6) |

Nothing in `detect.py`, nothing of F4's order, no move of code between modules.
No emulator image changes.

Size, rough: about 100 new lines in `tools/autoflash/`, none moved, none
deleted. Tests about 250. Fault suites about 200. Docs and report about 80.

The first design: about 300 lines moved, 90 new, 110 gone; tests about 350;
fault suites about 200 plus the existing F4 scenarios read again against new
screen lines; one more restart in every ESP32 conversion to Tasmota.

## 3. Does it meet the done-when

| Done-when | Same computer | Another computer, or the runs' folder gone |
|---|---|---|
| stopped at any point of F4 and begun anew, it ends with the settings an unbroken run gives | A, C, D: yes, the stopped run itself finishes. B: no better than today: nothing answers on the Wi-Fi and the run stops saying so; the stopped run, carried on by the person, sets it up through its own network | **no**: A and C are not found as a converted device and the run stops; D ends "nothing to convert" |
| or the end of the run says which it did not get | yes, by the stopped run's own end | **no** |
| a test fails where the name is given before them | **not as written** (question 1). Offered instead: a test fails where a run begun anew on a device whose run here stopped in its arrival step ends "nothing to convert" | |
| a fault scenario stops a run there on a device with inching, seen to fail today | yes (section 5) | |
| a Tasmota in use keeps what its owner set | yes: no run of this computer's stopped on it, so no hand-over; and 2.3 for one that did | yes |

ESPHome and OpenBeken are closed in the same change, on the same computer.

## 4. When it is wrong

| Case | What happens | Told from the good case by |
|---|---|---|
| The person changed settings since the stop | the arrival step is done again; 2.3's guard keeps a changed inching time and says so; the rest is idempotent or said at the end | the device itself, setting by setting. Not by age: a stop and an hour's use look the same as a stop and a year's |
| Converted again on another computer, same firmware and release | handed over; the step finds everything in place; inching that differs is kept and said | not told apart; harmless by 2.3 |
| Converted again elsewhere to another firmware, or updated, or an ESPHome build of the owner's | not handed over: the firmware or its release is not the run's | the device's firmware and version (2.1) |
| A later run on this computer wrote to the device | not handed over (`superseded`) | this computer's records |
| The record is from a released version (3.3.0 and before) | handed over where this release carries such a run on, exactly as "Continue" at the menu does today; else not, and the device stays as it is, nothing said | `run_is_complete`. Whether 4.0.0 carries a 3.x run on at F4 was not read |
| The runs' folder is gone; another computer | no record, no hand-over: as today | nothing. On an ESP8266's Tasmota, gw7's part-way name |
| The person said `--new`, or chose "Start a new conversion" | handed over all the same: the device they named is that run's, on that run's firmware, and a new conversion to the firmware it runs is nothing. The line in 2.1 says it | question 2 |

A hand-over does nothing that "Continue" at the menu does not already do. What
is new is that it is done unasked.

## 5. Tests

### 5.1 Unit, and how each fails today

| Test | Fails today because |
|---|---|
| a run begun anew on a Tasmota whose run here stopped in F4 hands over to it (`test_source.py`, `test_routes`) | ends `NothingToDo` |
| the same on ESPHome (I2), on a Beken's OpenBeken (K1) and ESPHome (K2), one table over the families | `NothingToDo` |
| "committed" hands over where the run can be carried on | a new run does F4, inching not given |
| no hand-over: another firmware asked for; a later run wrote; the run finished; the run still has a writing step to do; the device's release is not the run's; no run | guards; pass today by doing nothing |
| every family's `ARRIVAL_STEPS` is within its `RETRY_STEPS` and holds no step that sends firmware but F2 | new |
| handed over, a relay with another time set keeps it and the end says both (`test_inching.py`), on Tasmota, ESPHome, OpenBeken | written over |
| handed over, a relay with none set is given Sonoff's | guard |
| handed over past the template, SetOption56 is not asked | turned on |
| the tool, after a run that ends in a hand-over, carries the named run on and the first is left finished (`test_cli.py`) | new |
| the report field and its alert | new |

### 5.2 Emulator scenarios

One new point in each suite's F4 and arrival steps: "settings", at the event
told as the template is seen in place (`phase: template`, there today) and, for
I2, K1 and K2, as the firmware is first seen answering.

| # | Device | Scenario | Today | With the change |
|---|---|---|---|---|
| 1 | S60 (ESP32-C3), inching set in the app as the settings scenarios set it | `sonoff>tasmota`, F4, cancel-new at "settings" | converted by name, no PulseTime (`settings_wrong`): **FAIL, to be seen** | PASS |
| 2 | the same | deviceoff-1 at "settings", then `--new` | FAIL | PASS |
| 3 | TH Elite (ESP32, dry contact) | F4, cancel-new at "settings" | the contact does not follow: FAIL expected | PASS |
| 4 | Dual R3, its "calibrated" motor copy | F4, cancel-new at "settings" | expected to pass (`rerun_on_tasmota`); the guard for the new path | PASS |
| 5 | Dual R2 (ESP8266, interlock; not ready yet) with interlock set | ESP8266 suite, F4, cancel-new at "settings" and at "name" | passes on gw7 | PASS, by hand-over |
| 6 | S60 | `sonoff>esphome`, I2, cancel-new at "settings", inching set | no inching, no calibration: FAIL expected | PASS |
| 7 | S61 or another Beken kind with inching | K1 and K2, cancel-new at "settings" | FAIL expected | PASS |
| 8 | S60 | as 1, then the "person" sets another PulseTime before the `--new` run | - | that time kept; the end says both |
| 9 | S60 | `notemplate-generic`, widened: a PulseTime, a rule, `SetOption56 0` and a device name set beside the MQTT host | expected to pass | each as set: the in-use guard |
| 10 | S60 | the existing F4 set (F4rs, F4tp, nohook, seven-times, doubles, CORE) | pass | pass, untouched |

No ESP32 kind has interlock: scenario 5 is the interlock case.

The suites' verdicts take the converting run for the last one: with a hand-over
it is the stopped run, carried on. The screen check (one line a stage) and the
report check are to be read for that.

### 5.3 Why the suites did not catch this

1. Almost every fault's next run carries the run on, and F4 is then done whole.
   Only cancel-new and readdress-new begin anew.
2. cancel-new at F4 fires at 40 % of the step, which is the event
   `settings-reset`: before the name. The hook names the device, the `--new`
   run ends "nothing to convert", and the scenario passes.
3. F4's other points end at the template. The comment at `AGAIN_AT` says "a
   first cut after the save leaves nothing of F4 to cut": true before g-m were
   added after it.
4. Nothing looks at what g-m give. No test copy has inching set
   (`OFF_THE_PATH["inching"]`); `settings_wrong` is asked only by the settings
   scenarios, whose fault is at C3. SetOption56 is judged nowhere.
5. F4's scenarios are shared between devices of a chip (`share_key`): the dry
   contact and inching are not among the fields that keep one a device's own,
   so a TH Elite's may run on another ESP32 device. The new ones are each
   device's own, and `OFF_THE_PATH`'s two lines change.

## 6. Docs, changelog, report

- `docs/technical-details.md`: the rule of 2.1 and the table of section 4.
- `docs/espressif-research.md`, `docs/beken-research.md`: the finding, dated,
  and the emulator's results once run.
- `docs/testing.md`: the new point, the scenarios, 5.3 in short.
- `docs/troubleshooting.md` or the README's part on a run that stopped: on
  another computer a device stopped in its set-up looks converted; carry the
  run on where it began.
- `docs/what-the-tool-sends.md`, `website/README.md`: the report field.
- `CHANGELOG.md`, 4.0.0: "A conversion stopped while the new firmware was being
  set up (the computer slept, the power went, Ctrl-C), then started afresh
  instead of carried on, ended 'nothing to convert': inching, interlock, a TH
  Elite's dry contact, a motor's travel times on ESPHome and the meter's
  calibration there were never set, and nothing said so. The tool now carries
  the stopped run on by itself. It can only do so on the computer that began
  it."
- Report: `handed_over`, on the run carried on: unset, or how long ago it had
  stopped, in whole days. A column in the pending migration
  (`0007_reports_of_4_0_0.sql`), the schema, a nightly count.

## 7. Risks and overlaps

- **Another computer, or no records**: not covered (section 3). The first
  design covers an ESP32's Tasmota there, and gives what needs no record (the
  dry contact's rule, SetOption56); for inching it can only say what to set.
- **A move off a device stopped in its arrival step** (begun anew, another
  firmware chosen): unchanged. The move carries what the half-set firmware has:
  no inching. A hand-over first, then the move, would cover it; it makes two
  runs of one command, so it is left out and named in the new issue below.
- **H1 on a device whose Tasmota the owner updated since**: H1 would stop at
  files that differ. 2.1's last test keeps such a device from a hand-over; it is
  the test most in need of being seen run.
- **The hand-over in `cli.py`**: the loop that makes the next context was read
  in part only.
- **gw7**: found by reading its ESP8266 F4, for its own review: a stopped move
  from ESPHome, begun anew, is given this run's note of the part-way Tasmota's
  inching (none) in place of the stopped run's; and a Tasmota that lost its
  settings in F4 gets its template under Tasmota's own name, which `detect`
  takes for converted. The hand-over covers both where the run can be carried
  on.
- **fw-liberator-pfr**: no shared function. It changes the write-over steps;
  none is an arrival step. Both touch `routes/*/__init__.py`'s tables.
- **fw-liberator-bip**: both touch the suites' checks and
  `tools/repo/emulator_check.py`, in different functions. Scenario 5's relay
  check meets bip's interlock allowance: run after bip, or read with its plan.

## 8. Not taken: the name last on an ESP32 (`plan-name-last.md`)

F4's reset saves the part-way name with the template, and the converted name is
given by command after g-m, so `detect` itself says "not set up yet" on any
computer. F4 becomes one module for both chip families.

Not taken as the first step because it costs one more restart in every ESP32
conversion, rewrites F4 and the screen lines its fault scenarios judge by, does
nothing for ESPHome or OpenBeken, and on another computer still cannot give
inching, only say what to set. It stays the way to cover an ESP32's Tasmota
with no record, and makes the two families alike; worth its own issue if that
case matters (question 3).

## 9. Commits, in order

1. **A run begun anew on a device whose run stopped as its firmware was set up
   carries that run on.** 2.1, 2.2, 2.4 but the guard; unit tests; docs;
   changelog; report field.
2. **A run carried on so leaves an inching time set since, and says so.** 2.3.
3. **Fault suites: a run stopped as the firmware is set up, and begun anew.**
   5.2, 5.3's tables.

Scenarios 1, 3, 6 and 7 are run on the tree before commit 1 first, to see them
fail.

## 10. Not seen run

1. Every "today" in 1.2 and 5.2: derived from the code. Stop B was not followed
   past `refuse_silent`.
2. That ESPHome and OpenBeken begun anew end "nothing to convert".
3. That a run of 3.3.0 stopped in F4 is one 4.0.0 carries on.
4. `cli.py`'s loop between runs, for the hand-over.
5. That each firmware says a release the run's bundle or pin can be held to.
6. That the suites' verdicts follow a hand-over to the run carried on.

## 11. Questions for the maintainer

1. **The done-when's test.** This design leaves the name where it is, so "a
   test fails where the name is given before them" cannot hold. **Recommended:**
   reword to "a test fails where a run begun anew on a device whose run on this
   computer stopped in its arrival step ends with nothing to convert".
2. **Unasked, after `--new` or "Start a new conversion".** The tool carries the
   stopped run on and says so in one line. **Recommended: yes**, as it does what
   "Continue" does and the device looks finished otherwise. The other way is to
   ask, attended, and stop an unattended run with the advice.
3. **Another computer, or no records, is not covered** on an ESP32's Tasmota,
   ESPHome or OpenBeken. **Recommended: accept it here, say it in the docs**,
   and open one issue for a mark the firmware itself keeps (the name last on an
   ESP32, and what ESPHome and OpenBeken could carry).
4. **No limit by age.** A run stopped a year ago is carried on like one stopped
   a minute ago; 2.3 protects what was changed since. **Recommended: no limit.**

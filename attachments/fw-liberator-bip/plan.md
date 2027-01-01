# Plan: the emulator checks ask the meter's power to follow the relay (pou), and press every button (bip)

One plan for fw-liberator-pou and fw-liberator-bip. Both change only what the
emulator suites judge a device by; the tool's own end-of-run check keeps its
verdict. Nothing under `tools/espressif/emulator/container`, `patches`,
`emu.Dockerfile`, `UPSTREAM`, nor `tools/bekensim/`'s `UPSTREAM`, `patches` or
`bekensim-emu.Dockerfile` changes: no image gets a new tag.

What is marked **(read)** was read in the code and not seen run for this plan;
**(seen)** is what the repository's pages record as seen in an emulator.

## 0. The issues' references against today's code

- pou: `meter_check.shows_switch` is as the issue says (`tools/checks/meter_check.py`).
  Its one caller is `report.describe_hardware` (`tools/autoflash/report.py`),
  the tool's own verdict, for Tasmota, ESPHome, OpenBeken and, through
  `tools/ewelink/relay`, Sonoff's firmware. The emulator suites do not call it:
  they read the run's verdict back through `fault_verdicts.checks_problem`
  with `fault_verdicts.meter_demand` (`CONFIRMS` / `READS`). That is where the
  stricter rule belongs, not in `shows_switch`.
- bip: `Device.inputs_problem` (`tools/repo/emulator_check.py`) builds its steps
  from `pins["buttons"][:1]`, as the issue says; `SonoffDevice.inputs_problem`
  has the same `[:1]` for its extra first press. `relay_problem`
  (`tools/espressif/emulator/esp8266/check.py`) presses one button
  (`sonoff_button`) and reads one pin (`relay_pin`). The issue's "ESPHome and
  Tasmota" leaves out OpenBeken, which the same `Device` serves.
- Every caller of the button check: `emulator_check.espressif_inputs_problem`
  (from `check_public_dump`, and `public_devices.py`'s public-device check);
  Beken `fault_suite.inputs_problem` (from `check_way`, through
  `suite.inputs_problem`); ESP8266 `check.inputs_problem` (the same `check_way`,
  and `no_backup.py`), which goes to `relay_problem` on Sonoff's firmware and to
  the Beken one otherwise. `MotorDevice.inputs_problem` is a check of its own
  and is not touched.
- Every caller of the checks verdict: `public_devices.checks_problem` (so
  `emulator_check.py`'s ways, `--back` and `--motor`), the Espressif fault
  suite, the Beken fault suite's scenarios and its `check_way` (the ESP8266's
  too). All four pass `meter_demand(kind, firmware)`.

## 1. What changes, and where

### pou: one rule, in `fault_verdicts.checks_problem`

Today `CONFIRMS` asks only that the run's Relay line was `report.METER_CONFIRMS`,
which the voltage alone earns. New: under `CONFIRMS` the run's Power meter line
must also show **a load drawn with the relay on and nothing drawn with it off**.

- `tools/checks/meter_check.py`: split the rule so both verdicts share its
  thresholds. A new `shows_load(on, off)` is the power half (`p_on and p_off`,
  `LOAD_WATTS` / `IDLE_WATTS`); `shows_switch` becomes "the voltage half, or
  `shows_load`" and answers exactly as today. No threshold is written twice.
- `tools/repo/fault_verdicts.py`:
  - a small reader of the Power meter line beside `POWER_METER` and
    `has_readings`: "on: 230.08 V, 99.99 W; off: 0 V, 0 W" back into two
    `{"Voltage", "Power"}` readings, whatever its case (a run's outcome keeps
    the line as the report has it, an earlier release's log capitalised it).
    It reads text rather than a new field in the outcome so that earlier
    releases' runs, which the suites also judge, are held to the same rule and
    the tool gains nothing for the tests' sake. A unit test holds it to
    `report.describe_hardware`'s own words (round trip), so the two cannot
    drift.
  - in `checks_problem`, where `meter == CONFIRMS`: after today's test, fail
    with "the meter's power did not follow the relay; Relay: ...; Power meter:
    ..." (the `miss` line after it, as today) unless
    `meter_check.shows_load` of the two readings holds. A line with no power
    in it fails the same way.
  - the comment at `CONFIRMS, READS` says why: the emulated boards always draw
    `LOAD` through the relay, so power is there to ask for; a real device may
    have nothing plugged in.
- Nothing else: `meter_demand` already says, as data, which kinds are held to it
  (see 2), and every suite already passes it.

What differs per family stays data that exists: `espressif_board.CLAMPS` (a
clamp: `READS`), `meter_emulated` (the ESP8266's emulator is no meter: no
demand), `SONOFF_METER_LEFT_OUT` (the Dual R3 back on Sonoff's). No new
per-family code.

Also proposed, as a commit of its own (open question 1):
`meter_check.settled` takes a reading with the relay off as showing the switch
when it reads nothing drawn **or** no voltage. Where a firmware zeroes the
voltage at once but its power lags (Sonoff's S61 firmware keeps 100 W for about
5 s in the emulator (seen); whether its voltage falls first is not known), the
first reading would end the wait with the old power in it, and the stricter
rule would fail a good device. Change: once a load has been seen drawn in the
check, only nothing drawn shows the switch off; the voltage still does where no
load was seen. A real run's verdict does not change (`shows_switch` is as
before); it may ask a stale meter again, within `READING_MOST`.

### bip: one rule, in `Device.inputs_problem`

- `tools/repo/emulator_check.py`, `Device.inputs_problem`:
  - steps for **every** button in `pins["buttons"]`, button n for relay n,
    pressed twice each, before the wall switches' and push buttons' steps as
    today.
  - each step reads, before and after, every relay any step names (the
    "watched" relays: no new data needed); the step's own relay must toggle as
    today, and **no other watched relay may change**. The others are read after
    the step's `BETWEEN_PRESSES` wait, which is already slept, so a late
    wrong switch is seen and a check gets no slower than its added presses.
  - one allowance, as data: on a kind with `Kind.interlock`, another relay may
    go off as the step's own comes on (an `--interlock` check runs this with
    interlock set; ESPHome's `interlock:` and Tasmota's `Interlock` do that).
    Passed in by the callers from the kind; a comment says why.
  - words: a device with one button keeps "its button pressed"; with more,
    "button N pressed". New: "relay M switched with button N pressed (GPIOx)".
  - `SonoffDevice.inputs_problem`'s extra first press stays on the first
    button alone (the quirk it is for is one device's first press after start).
- `tools/espressif/emulator/board.py` `inputs()` (not part of the image: it
  runs from the checkout): a fan kind (`Kind.fan_speeds`) gives its first button
  only, with a comment: its later buttons set the fan's speed, several relays
  at once, which `fan_problem` checks through the firmware's page. Today the
  `[:1]` in the check hides this; it becomes the board's data.
- `tools/espressif/emulator/esp8266/check.py`: `relay_problem`'s own loop goes.
  In its place a small `Device` whose `relay(n)` reads relay n's pin
  (`fault_suite.output_levels`, `low_while_on`, `relay_pins`, all existing) and
  which is put through the same `Device.inputs_problem`. Its timings are already
  the same numbers (`RELAY_FOLLOWS_WITHIN`/`RELAY_LOOK_EVERY` are
  `SHOWS_WITHIN`/`LOOK_EVERY`; `PRESS_HELD` is `HELD["sonoff"]`), so those three
  constants go too. `SONOFF_BUTTON` (`{"PSF-B04-GL": 0}`) grows into the
  firmware's own map, which the Dual R2's research page records **(seen)**:
  PSF-B04-GL's build switches GPIO12, 5, 4, 15 from GPIO0, 9, 10, 14 on every
  device. On Sonoff's firmware the buttons pressed are, in relay order, those
  of that map whose output is one of the kind's relays (the Dual R2: GPIO0 and
  GPIO9; its case's GPIO10, which drives GPIO4 where it has no relay, is left
  out, as today); for any other stock model, the template's buttons.
- Callers pass the kind's interlock: `espressif_inputs_problem`,
  Beken `fault_suite.inputs_problem` (which the ESP8266's calls).
- The run's printed line ("follows its button": "each press switched its
  relay") says "each button its own relay" where there are several.

## 2. The kinds (from `kinds.py` and each board's `inputs()` / `relay_pins()`)

Meters. In both emulators the board measures the voltage on the supply side and
the load (230 V, 100 W) only while the relay's pin is on; on Tasmota, ESPHome
and OpenBeken a pass already rests on the power there. The gap pou closes is
Sonoff's firmware, which reports what it likes: the POW Elite's reported 0 V
with the relay off (seen).

| Kind | Chip | Meter, demand today | Relay the load is on |
|---|---|---|---|
| S60 | ESP32-C3 | CSE7766, confirms (Sonoff's too) | GPIO4 |
| POW Elite, POWR316 | ESP32 | CSE7766, confirms (Sonoff's too) | GPIO13 |
| POW Elite 20A | ESP32 | CSE7766, confirms | latching, on coil GPIO2 (off GPIO4), held by `Latch` |
| Dual R3 | ESP32 | CSE7761, confirms; left out on Sonoff's (`SONOFF_METER_LEFT_OUT`); not switched in motor mode | channel A GPIO27, B GPIO14; the check reads relay 1's |
| POWCT | ESP32 | CSE7761 clamp: has readings only | none (not in the relay's line) |
| S61, Orb Socket (both types) | BK7238 | BL0937, confirms (Sonoff's too) | P26 |
| POW, POWR2, POWR3 | ESP8266 | not emulated: no demand | - |

Several buttons or relays:

| Kind | Buttons (in order) | Relays 1.. | Notes |
|---|---|---|---|
| M5 2C | GPIO4, 15 | GPIO23, 19 | ESP32; check ends on Tasmota and ESPHome |
| M5 3C | GPIO4, 0, 15 | GPIO23, 19, 22 | as above |
| TX 2-gang | GPIO0, 9 | GPIO12, 5 | ESP8266; ends on Tasmota, ESPHome, Sonoff's; interlock |
| TX 3-gang | GPIO0, 9, 10 | GPIO12, 5, 4 | as above |
| 4CH, 4CH R3, 4CH Pro R2/R3 | GPIO0, 9, 10, 14 | GPIO12, 5, 4, 15 | as above |
| Dual R2 | GPIO10 (case); push buttons GPIO0, 9 | GPIO12, 5 | push buttons already pressed each on Tasmota/ESPHome; on Sonoff's only GPIO0 today |
| Dual R3 | GPIO0; wall switches GPIO32, 33 | GPIO27, 14 | already each its own relay; gains "no other" |
| iFan02 | GPIO0 (+ 9, 10, 14: speeds) | light 1; fan 2-4 | first button only, by the board's data |
| iFan04 | GPIO0 | light; fan 2-4 | unchanged |
| TH Elite 16A, TH Elite | GPIO0 | relay + dry contact / latching pair | one button: nothing watched but relay 1, so the contact following it is no failure; `ContactDevice` judges that |
| NSPanel | GPIO14, 27 | GPIO22, 19 | not among `CHECKED`: no check runs |

Each multi-gang ESPHome config names its relays "Relay", "Relay 2"..., which
`Device.relay(n)` asks for, and toggles `relay_N` from `button_N` on these
pins (read). Every Beken kind has one button and one relay.

What the emulator cannot do today: nothing found that needs an image change.
- Pressing: the `buttons` file takes any pin in both emulators. On the ESP8266
  GPIO0, 9, 10 and 14 have been pressed by hand on all three firmwares (seen:
  the TX 3-gang's, 4CH's and Dual R2's research pages); the Dual R3's GPIO32/33
  in the check (seen). The M5's GPIO15 and GPIO0 as later buttons: (read) only;
  `Qmp.set_pin` sets any `gpioN`.
- Reading: Tasmota/OpenBeken `PowerN`, ESPHome's `Relay N`, the ESP8266's pins
  on Sonoff's firmware (`output_levels` gives every pin; inverted relays by
  `low_while_on`), a Beken device's outlets from its stub. (read)
- Not covered, and left so: a fan's speed buttons; Sonoff's firmware on a fan
  kind beyond its first button (`FAN_FIRMWARES`' comment says so already); an
  Espressif multi-gang kind on Sonoff's firmware (no Espressif check ends
  there with a button pressed).

## 3. Tests

Unit tests, each run first on today's code to see it fail:

pou
- `tests/repo/test_fault_verdicts.py`: a run whose Relay line is
  `METER_CONFIRMS` and whose meter read live volts and 0 W on, 0 V and 0 W off
  (the POW Elite's case), under `CONFIRMS`, on every firmware, "sonoff"
  included: a problem naming the power. **Today: None.** Both ways the verdict
  is read: the outcome's `checks` and an earlier release's log lines.
- the same with 100 W on and 100 W off under dead volts; with no power in the
  line; and `READS` (a clamp) and a motor unchanged.
- round trip: `report.describe_hardware`'s Power meter line, from readings
  built of `meter_check`'s constants, read back by the new reader.
- `tests/checks/test_meter_check.py`: `shows_load`; and `shows_switch` of live
  volts/0 W on, dead off stays True (the line there today is the guard that
  real runs keep their rule; `tests/autoflash/test_report.py` keeps
  `METER_CONFIRMS` for it).
- if open question 1 is taken: `settled` with dead volts and the old load's
  power first, then 0 W, returns the second (today: the first).
- Fixtures to update: the `CONFIRMS` cases in `test_fault_verdicts.py` that pass
  with no Power meter line get one, built by `describe_hardware`.

bip
- `tests/repo/test_emulator_check.py` `InputsCheckTests` (its `Board` fake,
  extended so one pin can toggle several relays):
  - a two-gang whose second button drives relay 1: fails, "relay 2 stayed off
    with button 2 pressed". **Today: None** (never pressed).
  - a second button that switches relay 2 and relay 1: fails on "relay 1
    switched". A first button that also switches relay 2: fails (today: None).
  - rightly wired two-, three- and four-gang pass on tasmota, openbeken,
    esphome; an interlock kind whose other relay goes off as this one comes on
    passes, and one whose other comes on fails.
- `tests/espressif/emulator/esp8266/test_check.py` `RelayTests`: on Sonoff's
  firmware a TX 2-gang whose GPIO9 press moves GPIO12 fails (**today: passes**);
  the Dual R2 is pressed at GPIO0 and GPIO9, never GPIO10; the existing
  low-while-on and "stayed off" cases through the shared rule.
- `tests/espressif/emulator/test_board.py`: a fan kind's `inputs()` gives one
  button; every other kind all of its template's.
- A guard (passes today, holds the issue's "button order matches relay order"):
  for every kind with several buttons, its `esphome.yaml`'s n-th button is on
  `inputs()`'s n-th pin and toggles the relay on `relay_pins()`'s n-th pin.
  Look in `tests/repo/test_esphome_shared.py` for a reader of the configs to
  reuse first.
- `tests/repo/test_suite` / docstring checks that name `relay_problem` or the
  removed constants follow the rename (`test_layout.py` will say).

Emulator scenarios (for the proving stage; none run for this plan):

pou
- Must fail: the POW Elite's 1.2.0 copy on a board that holds only GPIO23 low
  (in a throwaway worktree, `board_pins` of the POW Elite cut to GPIO23,
  uncommitted), `emulator_check.py sonoff-pow-elite --back`: Tasmota passes,
  the run back to Sonoff's must now fail on the power. The same worktree on
  today's verdict passes, which is the bug as recorded. (That the conversion
  still goes on with GPIO21 high in the emulator is from the tracker's notes,
  not seen here.)
- Must pass: `emulator_check.py` and `--back` for the S60 and the POW Elite;
  the checks of the POW Elite 20A, POWR316, Dual R3, POWCT (clamp), S61 and
  Orb Socket (their ways end on Sonoff's); a slice of each fault suite whose
  runs end on Sonoff's.

bip
- Must pass: `emulator_check.py` for each multi-gang kind: M5 2C, M5 3C, TX
  2-gang, TX 3-gang, 4CH, 4CH R3, 4CH Pro R2, 4CH Pro R3, Dual R2, Dual R3;
  `--interlock` on a TX and a 4CH kind and the Dual R2; and, unchanged, one of
  each shape: S60, S20, iFan02, iFan04, TH Elite 16A, MINIR4, S61, Basic 1GS.
- Must fail: the Dual R2 on Sonoff's firmware with the firmware's button map
  taken out in a throwaway worktree (its Button1, GPIO10, then stands for
  relay 1 and switches no relay).

## 4. What might start to fail

pou
- Sonoff's firmware with a lagging power (S61, Orb Socket; 0 W about 5 s
  after the switch, first read at 6 s): a limit of the emulator's timing, not
  the tool. Open question 1 is the guard; without it expect an occasional
  false failure under load.
- The Dual R3 on Tasmota when the CSE7761 probe is missed: fails today too,
  with `CSE7761_MISSED` beside it; unchanged.
- An earlier release's run whose Power meter line has another shape than
  today's would fail as "no power": (read) not checked against each release
  the suites run; the proving stage should run one such release.
- The POW Elite 20A's latching relay and the S60 on the real cloud: expected to
  pass (99.99 W on, 0 W off seen through eWeLink); a failure there would be a
  finding.
- A failure on Tasmota, ESPHome or OpenBeken cannot be new: the voltage never
  falls on the emulated boards, so those already pass by power alone.

bip
- M5 2C/3C later buttons (GPIO15, GPIO0) on Tasmota or ESPHome: never pressed
  in an emulator. A failure is either a wrong template/config (a real bug, the
  kind is not released) or a pin the emulated board does not drive as a button.
- 4CH family, button 4 / relay 4 (GPIO14 / GPIO15) on Tasmota and ESPHome:
  pressed by hand on Sonoff's only (seen); a failure would be a real wiring
  fault in a template or config.
- TX touch panels on Sonoff's firmware switch as the pin is let go (seen): the
  wait after a press covers it.
- Interlock kinds with a relay on at the start: covered by the allowance; if
  Sonoff's firmware on these does something else with interlock set (both
  off?), the `--interlock` run will say, and it is the check's rule to fit.
- Slower checks: two presses more for each added button, on each firmware a
  way ends on (a four-gang: about six presses more, each a few seconds).

## 5. Docs, commits, risks, overlaps, questions

Docs (each in the commit it belongs to)
- `docs/emulator.md`: "Buttons and wall switches" (every button, its own relay
  and no other; the fan and interlock exceptions by name of the data), and the
  meter paragraphs of each family (the check asks the power, on Sonoff's too).
- `tools/espressif/emulator/README.md` ("The load"), `tools/beken/emulator/README.md`
  (the meter bullet), `tools/espressif/emulator/esp8266/README.md` and
  `check.py`'s and `emulator_check.py`'s docstrings (they name `relay_problem`
  and "relay 1").
- `devices/sonoff-pow-elite/README.md`: the latching-board paragraph ("still
  passed it") gains what the check does now.
- `devices/sonoff-tx2c/research.md` ("presses the first button alone") and
  `devices/sonoff-4ch/research.md` ("had the first pressed alone"): corrected
  once the runs are seen, with what was seen.
- `docs/testing.md` only if it describes either check (look; two other
  branches touch it).
- `CHANGELOG.md`: nothing; each commit carries `Changelog: none`.

Commits, in order (each with its tests and docs)
1. `meter_check`: the power half named (`shows_load`); no behaviour change.
2. (if question 1: yes) `meter_check.settled`: a load once seen, only nothing
   drawn shows the switch off.
3. Emulator checks: a meter in the relay's line must show the power follow the
   relay (`fault_verdicts`), docs. Closes pou once the scenarios are seen.
4. Emulator check: every button pressed, its own relay and no other
   (`Device.inputs_problem`, the board's fan data, callers), docs.
5. ESP8266 check on Sonoff's firmware through the same rule (`relay_problem`
   replaced, the firmware's button map). Closes bip once each multi-gang kind
   passes.
6. Findings from the runs (research pages), folded into 3-5 while unpushed.
pou (1-3) and bip (4-5) share no lines and can be built side by side.

Risks
- The riskiest part is 5 together with the interlock allowance: Sonoff's
  four-channel build is the least seen, and the check must fit what it does
  rather than what is assumed. Prove it on the Dual R2 and one TX kind first.
- False failures from meter timing (4, first item).
- `fault_verdicts` reading the report's words: held by the round-trip test.

Overlap with `fw-liberator-gw7/template-from-start` (by `--stat` only): it
changes `tools/espressif/emulator/esp8266/check.py`,
`tools/beken/emulator/fault_suite.py`, `tools/espressif/emulator/fault_suite.py`,
`tests/beken/emulator/test_fault_suite.py`, `tools/autoflash/report.py` (two
lines), `docs/testing.md` and `docs/espressif-research.md`. Commits 4-5 meet it
in `esp8266/check.py` and the Beken `fault_suite.py`; commit 3 touches neither.
Land whichever is ready first and rebase the other; build 4-5 after it lands
if it is near.

Open questions for the maintainer
1. Change `settled` so a lagging power is asked again (commit 2)? It alters how
   long a real run may wait, not its verdict. **Recommended: yes**, as without
   it the stricter rule can fail a good S61 under load.
2. Read the power from the report's words, or add the two readings to the
   run's outcome? **Recommended: the words**, so earlier releases' runs are
   held too and the tool gains no field for the tests.
3. On an interlock kind, allow another relay to go off whenever the kind has
   interlock, or only where the firmware says it is set? **Recommended: by the
   kind**: one rule on every firmware, Sonoff's included, which has no page to
   ask; the wrong-wiring cases are still caught.
4. A fan kind's speed buttons: leave to `fan_problem` through the page, as now?
   **Recommended: yes**, with a follow-up issue if they should be pressed.
5. Should an Espressif check press buttons back on Sonoff's firmware (`--back`
   ends there)? Out of both issues' done-when. **Recommended: a follow-up
   issue**, not this work.
6. The NSPanel has two buttons and no check (`CHECKED` leaves it out).
   **Recommended: nothing now**; it gains the rule the day it is checked.

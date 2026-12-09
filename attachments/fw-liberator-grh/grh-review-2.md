# Review round 2: branch esp8266-fault-suite (main..7dc70661b, 14 commits)

Read-only review of the whole branch. Nothing was run on an emulator. The
commands below are greps or short `python -c` calls from the repository root,
run with the checkout's `.venv/bin/python`.

Counts: 0 bugs, 3 should-fix, 3 nits.

The round-1 bugs are fixed. A write cut that bricks the device ends BRICK,
EXPECTED-BRICK or MISTIMED, and never EMULATOR-LOST-AGAIN. `keep_cut_off`,
`end_if_bricked` and `finish` share one deadline. The revive's kept-off device
is not asked about a brick until `CutWatch.settled` is set, which happens after
it is switched on. The checks below found no unbounded wait in the new code.
They found no change in behaviour for the S61 or ESP32 suites beyond what the
commits state: the Beken list order, the S61's failed fresh start now ending
125, and the shared revive rule, which gives the same verdict as before.

---

## Should-fix

### S1. A brick outside a write cut is never judged BRICK; with sector 0 refused it ends as done

- **Where:**
  - `tools/beken/emulator/fault_suite.py:2347`: `write_cut_verdict`, the only place the runner says BRICK.
  - `tools/beken/emulator/fault_suite.py:2526`: the only call of `ended_by_device`, in `write_cut_scenario`.
  - `tools/repo/emulator_harness.py:483`.
- **Claim:** In the shared runner, only a scenario with a `part` checks for a
  bricked device. Every other ESP8266 scenario does not: timed deviceoff at
  10/40/90, the AFTER_COMMIT cuts, double faults, outages and the end-check.
  - Suppose one of them leaves sector 0 invalid. bekensim refuses the flash,
    the supervisor exits and the container goes.
  - The next `recover()` then runs `before_run()`, which sees GONE with
    `device_ended` unset. It sets `outside` and raises EmulatorLost.
  - The verdict becomes HARNESS-ERROR, then EMULATOR-RESTARTED. On the re-run
    it is EMULATOR-LOST-AGAIN, which is in `fault_verdicts.DONE`.
  - A brick that leaves the container standing (eboot looping) ends as a plain
    FAIL. It is not BRICK, which `fault_verdicts.NEVER_ACCEPTED` and the
    parity gate rely on.
- **Parity:** The Espressif suite judges BRICK on any scenario
  (`tools/espressif/emulator/fault_suite.py:4165`, `bricked = not converted
  and self.bricked()`).
- **Reachability:** With today's timings this is unlikely. Sector 0 is written
  last at W1, I1 and R1, and eboot copies only after L2, W2 and X3. But the
  rule "a cut that bricks must never pass or be counted as done" holds only for
  write cuts.
- **Shows it:**

  ```
  grep -n '"BRICK"\|ended_by_device()' tools/beken/emulator/fault_suite.py
  grep -n 'bricked = not converted and self.bricked()' tools/espressif/emulator/fault_suite.py
  ```

- **Fix:** Move the brick judgement out of `write_cut_scenario` into
  `run_scenario` or `judged`:
  1. For any scenario not converted, ask `suite.bricked(instance)`.
  2. Call `instance.starts.ended_by_device()` before the next `recover()` or
     `before_run`.
  3. Give BRICK, or EXPECTED-BRICK only for a write cut in a window.

  The Beken `bricked` stays False. Add a test: a timed deviceoff whose device
  is bricked and whose container has gone is BRICK, not EMULATOR-RESTARTED.

### S2. `start_held` demotes only PASS, so an EXPECTED-BRICK on a start that did not hold stays done

- **Where:** `tools/beken/emulator/fault_suite.py:1748-1752`.
- **Claim:**
  - When `suite.start_held` gives a reason, only `PASS` becomes NOT-FIRED.
    EXPECTED-BRICK is in `fault_verdicts.DONE`, and it stands.
  - The write cuts on the premise routes include brick-window parts:
    - `unprobed>tasmota:W1tasmota-eboot@*` and `W2copy-*`;
    - `unprobed>esphome:I1esphome-eboot@*`;
    - `tasmota2>sonoff:R1boot_bin-boot_bin@*`.
  - These parts have the same event name and span as the direct route's
    (`tasmota-eboot`, 0x0-0x1000, in both `tasmota-direct-from-high` and
    `tasmota-lite-from-user2`). So a run that went direct still "lands" the
    cut, bricks, and is EXPECTED-BRICK.
  - The scenario is then counted done, and the via-lite sequence it stands
    for is never measured.
  - The docs say "A run from one that did not go as the start means ... is
    NOT-FIRED, whatever else it did". That is not what the code does.
- **Shows it:**

  ```
  sed -n 1745,1753p tools/beken/emulator/fault_suite.py
  .venv/bin/python -c "from tools.espressif.emulator.esp8266 import fault_suite as f; t=f.sequences(); print([(p.name,p.event,p.span) for k in ('tasmota-direct-from-high','tasmota-lite-from-user2') for p in t[k][1] if p.window])"
  ```

- **Fix:** Demote every verdict in `fault_verdicts.DONE`, or at least PASS
  and EXPECTED-BRICK, to NOT-FIRED when the start did not hold. Keep failures
  as they are. Extend `OtherSuiteTests.test_a_scenario_is_kept_and_judged_where_its_suite_says`
  with an EXPECTED-BRICK outcome.

### S3. The ESP8266 attended engine ignores a failed `device` start on a fresh device; the Beken engine refuses it

- **Where:** `tools/espressif/emulator/esp8266/attended_engine.py:85`
  (`self.call(n, log, environment, "device")`, then `return True`).
  Compare `tools/beken/emulator/attended_engine.py:51`.
- **Claim:**
  - Commit 7dc70661b made the S61's fresh start that never came up a harness
    result: `fresh` returns False, and the run ends 125 with no scenario.
  - The S20's `fresh` checks only the flash build. If `esp8266-emu.sh device`
    exits non-zero, `fresh` still returns True.
  - `Bekensim.run` (`tools/repo/attended_bekensim.py:124`) then only logs
    "did not come up" and runs the tool. The harness failure is judged as the
    scenario's own result.
  - This is one harness with two engines, but a different exit meaning for
    the same failure.
- **Shows it:**

  ```
  sed -n 67,86p tools/espressif/emulator/esp8266/attended_engine.py
  sed -n 47,51p tools/beken/emulator/attended_engine.py
  ```

  `tests/espressif/emulator/esp8266/test_attended_engine.py` tests only a
  failed build (`test_a_build_that_failed_starts_no_device_and_is_the_harnesss`).
- **Fix:** Return `self.call(n, log, environment, "device") == 0`. Add a test
  next to the build-failure test.

---

## Nits

### N1. The reason given for KEEP_OFF is false, and its test cannot catch it

- **Where:**
  - `tools/espressif/emulator/esp8266/fault_suite.py:652-656`.
  - `tests/espressif/emulator/esp8266/test_fault_suite.py:341-346`, with
    `made_up_journal` at line 211.
- **Claim:**
  - The comment says KEEP_OFF (`program:0x0fc800:1`) is "a sector ... which no
    conversion writes - the walk holds every run's writes to the table, which
    has none there".
  - The table does have a part there. R1's `sonoff-backup` part spans
    0xF7000-0xFD000 in both `back-sonoff-user1` and `back-sonoff-user2`, because
    `restore_ranges` runs to `params[0]`. So the walk would pass a restore
    write at 0xFC800.
  - Today the installer skips sectors that are already right
    (`helper_core.c:858`), and nothing changes the init data, so the cut most
    likely never fires. But if it did, a cut kept off at L2 or X3 would land
    inside R1's restore: an extra power cut, judged MISTIMED.
  - The test builds its journal without optional parts and with only the
    first sectors of a long part, so it cannot see this.
- **Shows it:**

  ```
  .venv/bin/python -c "from tools.espressif.emulator.esp8266 import fault_suite as f; a=int(f.KEEP_OFF.split(':')[1],16); print([(k,p.name,hex(p.span[0]),hex(p.span[1])) for k,(s,ps) in f.sequences().items() for p in ps if p.span[0]<=a<p.span[1]])"
  ```

- **Fix:** Pick an address outside every part's span and every `OWN_WRITES`
  span, or correct the comment to say why the restore never writes it. Test
  the choice against `sequences()` spans, optional parts included, not against
  a made-up journal.

### N2. The runner's `prep(suite=...)` and its PREP-chain generality are used by no real suite

- **Where:** `tools/beken/emulator/fault_suite.py:2979-3040` (`PREP`, `prep`).
- **Claim:**
  - The ESP8266 suite defines its own `prep` with a `PREP` of another shape (a
    dict), and the runner calls `suite.prep(...)`.
  - So `runner.prep` is only ever run for the Beken suite. Its `suite`
    parameter and the chain table exist for a caller that does not exist; only
    `OtherSuiteTests` uses them, through a made-up suite.
  - Also, `runner.save(instance, saved_as, None, THIS)`
    (`tools/espressif/emulator/esp8266/fault_suite.py:1076`) passes the suite
    that `suite_of(instance)` already gives.
- **Shows it:**

  ```
  grep -rn "prep(.*suite=\|suite.PREP" tools tests
  ```

- **Fix:** Either keep `runner.prep` Beken-only (drop `suite`, keep the
  straight-line body), or have the ESP8266 prep use it. Drop the redundant
  `THIS` argument.

### N3. The OWN_NETWORK_SETTLE wait repeats on every look while the network stays listed

- **Where:** `tools/autoflash/routes/esp8266/tasmota.py:291-311` (`running.runs`).
- **Claim:**
  - Each call to `runs()` that finds the watch's network blocks for
    OWN_NETWORK_SETTLE (60 s), plus `find_ssid`'s 10 s.
  - If the fresh scan does not find the network, `runs` returns None. The next
    call does the whole 70 s again if `watch.up` still reports the network.
  - `resend.looked_for`'s own deadline therefore overruns by up to about 70 s,
    and its prompts and checks only run between these blocks.
  - This is bounded, but it is coarse.
- **Shows it:**

  ```
  sed -n 291,311p tools/autoflash/routes/esp8266/tasmota.py
  ```

- **Fix:** Settle once per watch, for example by remembering that the settle
  already ran. Or fold the settle into the caller's deadline instead of
  sleeping inside `runs`.

---

## Checked and found sound (no finding)

- **Revive (`off_until_asked`, `end_if_bricked`, recovery loop):** the device
  kept off is never asked about a brick before it is switched on. The ask-race
  at the end of a run is covered by the run's 30 s wait (`SWITCH_TAKES`).
- **`write_cut_verdict`:** NOT-FIRED, MISTIMED, BRICK and FAIL are never done.
  EXPECTED-BRICK is given only in a window.
- **Shared code across suites:** `revive_problem` gives the same result in the
  Espressif suite as before. `HANDSHAKES_JUDGED` keeps the S61 judged.
  `route_after`, `wait_for_step`, `finish` and `at_point` keep the Beken
  defaults. `fault_gate.NOT_VARIANT` gaining `part` touches no Beken or
  Espressif scenario, since none has a `part`.
- **Routes fix:** an ESP8266 is never called "outdated"; the Espressif and
  Beken families still have "outdated" in `SOURCES`.
- **Gate:** the S20 is declared, `esp8266` is off `NOT_GATED`, and `esp8266`
  is in `suite_coverage.FAMILIES`.
- **Scenario list:** 724 scenarios with unique ids; 588 in the quick list.
- **Commits:** all signed, with no attribution.
- **Privacy:** the docs and commit messages hold only made-up identifiers
  (`ESP_E38E00` comes from the made-up OTP MAC `12:34:56:e3:8e:00`).
